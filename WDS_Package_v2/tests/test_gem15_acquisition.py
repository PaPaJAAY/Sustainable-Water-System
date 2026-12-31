"""Headless GEM-15 v1.1 acquisition, nDSM building-height analysis & SpatialIntakeWorkflow tests."""
from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


class _FakeHttpResponse:
    def __init__(self, payload: Any = None, content: bytes = b"", status_code: int = 200) -> None:
        self._payload = payload
        self.content = content
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return self._payload


def _build_synthetic_geotiff_bytes(
    bands: List[np.ndarray],
    descriptions: List[str],
    *,
    xmin: float = 547000.0,
    ymax: float = 4229000.0,
    res_m: float = 15.0,
    epsg: str = "EPSG:32633",
) -> bytes:
    from rasterio.io import MemoryFile

    h, w = bands[0].shape
    transform = from_origin(xmin, ymax, res_m, res_m)
    with MemoryFile() as mem:
        with mem.open(
            driver="GTiff",
            height=h,
            width=w,
            count=len(bands),
            dtype="float32",
            crs=epsg,
            transform=transform,
            nodata=float("nan"),
        ) as dst:
            for idx, (arr, desc) in enumerate(zip(bands, descriptions), start=1):
                dst.write(arr.astype(np.float32), idx)
                if desc:
                    dst.set_band_description(idx, desc)
        return mem.read()


def test_fetch_gem15_separate_and_combined_cogs(tmp_path: Path) -> None:
    from spatial import (
        GEM15_BASE_URL,
        GEM15_STAC_CATALOG_URL,
        fetch_gem15_dtm_and_dsm,
        resolve_dem_vertical_uncertainty_m,
    )

    dtm = np.full((40, 40), 42.0, dtype=np.float32)
    dsm = np.full((40, 40), 44.0, dtype=np.float32)
    p95 = np.full((40, 40), 46.0, dtype=np.float32)
    p5 = np.full((40, 40), 41.0, dtype=np.float32)
    p50 = np.full((40, 40), 43.0, dtype=np.float32)
    std = np.full((40, 40), 1.5, dtype=np.float32)
    dsm[15:18, 15:18] = 64.0
    p95[15:18, 15:18] = 70.0
    p95[1, 1] = 39.0  # negative nDSM clamped to 0

    dtm_bytes = _build_synthetic_geotiff_bytes([dtm], ["dtm"], xmin=547800.0, ymax=4227400.0)
    # 5-band GEM-15 DSM order without band descriptions to verify positional fallback too
    dsm_bytes = _build_synthetic_geotiff_bytes(
        [dsm, p5, p50, p95, std],
        ["", "", "", "", ""],
        xmin=547800.0,
        ymax=4227400.0,
    )

    catalog_url = GEM15_STAC_CATALOG_URL
    item_url = f"{GEM15_BASE_URL}stac/gem-15/p30_p10/p38_p15/p38_p15.json"
    dtm_url = f"{GEM15_BASE_URL}p30_p10/p38_p15/dtm/zall/mosaic.tif"
    dsm_url = f"{GEM15_BASE_URL}p30_p10/p38_p15/dsm/zall/mosaic.tif"

    class _FakeStacAdapter:
        def get(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            if url == catalog_url:
                return _FakeHttpResponse({
                    "type": "Catalog",
                    "links": [{"rel": "item", "href": item_url, "bbox": [15.0, 38.0, 16.0, 39.0]}],
                })
            if url == item_url:
                return _FakeHttpResponse({
                    "type": "Feature",
                    "bbox": [15.0, 38.0, 16.0, 39.0],
                    "assets": {
                        "dtm": {"href": dtm_url},
                        "dsm": {"href": dsm_url},
                    },
                })
            if url == dtm_url:
                return _FakeHttpResponse(content=dtm_bytes)
            if url == dsm_url:
                return _FakeHttpResponse(content=dsm_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            raise AssertionError(f"Unexpected POST: {url}")

    bbox_messina = (38.189, 15.549, 38.191, 15.552)
    res = fetch_gem15_dtm_and_dsm(
        bbox_wgs84=bbox_messina,
        out_dir=tmp_path / "sep",
        crs_epsg=32633,
        http_adapter=_FakeStacAdapter(),
    )
    assert res["epsg"] == "EPSG:32633"
    assert res["access_mode"] == "gcs_stac_cog"
    assert res["sigma_dem_m"] == pytest.approx(2.2, abs=1e-6)
    assert res["max_building_height_m"] == pytest.approx(28.0, abs=0.05)
    assert res["max_roof_elevation_m"] == pytest.approx(70.0, abs=0.05)
    assert res["p_min_basis"] == "tile_p95_plus_5m"
    assert res["suggested_p_min_m"] == pytest.approx(res["p95_building_height_m"] + 5.0, abs=0.05)
    assert res["p95_building_height_m"] >= 0.0
    assert Path(res["dtm_geotiff_path"]).exists()
    assert Path(res["dsm_geotiff_path"]).exists()

    with rasterio.open(res["dsm_geotiff_path"]) as src_dsm:
        ndsm_p95_band = src_dsm.read(3)
        assert float(np.nanmin(ndsm_p95_band)) >= 0.0

    sig_m, _ = resolve_dem_vertical_uncertainty_m({"dem": res["provenance"]})
    assert sig_m == pytest.approx(2.2, abs=1e-6)

    # Combined multi-band COG via items.ndjson fallback
    combined_bytes = _build_synthetic_geotiff_bytes(
        [dtm, dsm, p95],
        ["dtm", "dsm", "dsm_percentile_95"],
        xmin=547800.0,
        ymax=4227400.0,
    )
    combined_url = f"{GEM15_BASE_URL}combined_gem15.tif"

    class _CombinedAdapter:
        def get(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            if url == catalog_url:
                return _FakeHttpResponse({}, status_code=404)
            if url.endswith("items.ndjson"):
                import json
                line = json.dumps({
                    "type": "Feature",
                    "bbox": [15.0, 38.0, 16.0, 39.0],
                    "assets": {"data": {"href": combined_url}},
                })
                return _FakeHttpResponse(content=line.encode("utf-8"))
            if url == combined_url:
                return _FakeHttpResponse(content=combined_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            raise AssertionError(f"Unexpected POST: {url}")

    res_comb = fetch_gem15_dtm_and_dsm(
        bbox_wgs84=bbox_messina,
        out_dir=tmp_path / "comb",
        crs_epsg="EPSG:32633",
        http_adapter=_CombinedAdapter(),
    )
    assert res_comb["max_building_height_m"] == pytest.approx(28.0, abs=0.05)
    assert res_comb["suggested_p_min_m"] == pytest.approx(res_comb["p95_building_height_m"] + 5.0, abs=0.05)


def test_fetch_gem15_optional_earth_engine_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from spatial import GEM15_BASE_URL, GEM15_STAC_CATALOG_URL, fetch_gem15_dtm_and_dsm

    dtm = np.full((35, 35), 50.0, dtype=np.float32)
    dsm = np.full((35, 35), 55.0, dtype=np.float32)
    p95 = np.full((35, 35), 62.0, dtype=np.float32)
    p95[12:18, 12:18] = 85.0  # H_bldg = 35.0 -> suggested_p_min = 40.0
    ee_bytes = _build_synthetic_geotiff_bytes(
        [dtm, dsm, p95],
        ["dtm", "dsm", "dsm_percentile_95"],
        xmin=547800.0,
        ymax=4227400.0,
    )

    ee_calls: Dict[str, Any] = {}

    class _FakeEEImg:
        def select(self, bands: List[str]) -> "_FakeEEImg":
            ee_calls["bands"] = bands
            return self

        def getDownloadURL(self, params: Dict[str, Any]) -> str:
            ee_calls["params"] = params
            return "https://earthengine.test/download/gem15.tif"

    class _FakeEECollection:
        def __init__(self, asset_id: str) -> None:
            ee_calls["asset_id"] = asset_id

        def filterBounds(self, region: Any) -> "_FakeEECollection":
            return self

        def mosaic(self) -> _FakeEEImg:
            return _FakeEEImg()

    fake_ee = types.ModuleType("ee")
    fake_ee.Initialize = lambda **kw: ee_calls.setdefault("init_kw", kw)  # type: ignore[attr-defined]
    fake_ee.Geometry = types.SimpleNamespace(Rectangle=lambda coords: coords)  # type: ignore[attr-defined]
    fake_ee.ImageCollection = _FakeEECollection  # type: ignore[attr-defined]

    class _EEHttpAdapter:
        def get(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            if url == "https://earthengine.test/download/gem15.tif":
                return _FakeHttpResponse(content=ee_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            raise AssertionError(f"Unexpected POST: {url}")

    monkeypatch.setitem(sys.modules, "ee", fake_ee)
    res_ee = fetch_gem15_dtm_and_dsm(
        bbox_wgs84=(38.189, 15.549, 38.191, 15.552),
        out_dir=tmp_path / "ee_ok",
        crs_epsg=32633,
        http_adapter=_EEHttpAdapter(),
        use_ee=True,
        ee_project="my-gcp-proj",
    )
    assert res_ee["access_mode"] == "earth_engine"
    assert ee_calls["init_kw"] == {"project": "my-gcp-proj"}
    assert res_ee["max_building_height_m"] == pytest.approx(35.0, abs=0.05)
    assert res_ee["suggested_p_min_m"] == pytest.approx(res_ee["p95_building_height_m"] + 5.0, abs=0.05)

    # When ee fails to initialize, gracefully fall back to zero-auth GCS STAC COG
    def _fail_init(**kw: Any) -> None:
        raise RuntimeError("EE credentials not configured")

    fake_ee.Initialize = _fail_init  # type: ignore[attr-defined]
    stac_url = GEM15_STAC_CATALOG_URL
    cog_url = f"{GEM15_BASE_URL}combined.tif"

    class _FallbackStacAdapter:
        def get(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            if url == stac_url:
                return _FakeHttpResponse({
                    "type": "FeatureCollection",
                    "features": [{
                        "type": "Feature",
                        "bbox": [15.0, 38.0, 16.0, 39.0],
                        "assets": {"data": {"href": cog_url}},
                    }],
                })
            if url == cog_url:
                return _FakeHttpResponse(content=ee_bytes)
            raise AssertionError(f"Unexpected URL: {url}")

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            raise AssertionError(f"Unexpected POST: {url}")

    res_fb = fetch_gem15_dtm_and_dsm(
        bbox_wgs84=(38.189, 15.549, 38.191, 15.552),
        out_dir=tmp_path / "ee_fb",
        crs_epsg=32633,
        http_adapter=_FallbackStacAdapter(),
        use_ee=True,
    )
    assert res_fb["access_mode"] == "gcs_stac_cog"
    assert "EE credentials" in str(res_fb["provenance"]["ee_fallback_reason"])


def test_spatial_intake_workflow_gem15_dtm_only_resampling_and_offline_fallback(tmp_path: Path) -> None:
    from spatial import GEM15_BASE_URL, GEM15_STAC_CATALOG_URL, SpatialIntakeWorkflow

    # Bare-earth DTM is flat 42.0 m; DSM / p95 has tall buildings at 72.0 m (H_bldg = 30.0 m -> P_min = 35.0 m)
    dtm = np.full((60, 60), 42.0, dtype=np.float32)
    dsm = np.full((60, 60), 68.0, dtype=np.float32)
    p95 = np.full((60, 60), 72.0, dtype=np.float32)
    comb_bytes = _build_synthetic_geotiff_bytes(
        [dtm, dsm, p95],
        ["dtm", "dsm", "dsm_percentile_95"],
        xmin=547600.0,
        ymax=4227600.0,
    )
    comb_url = f"{GEM15_BASE_URL}messina_gem15.tif"

    class _OnlineGem15Adapter:
        def get(self, url: str, params: Any = None, **kwargs: Any) -> _FakeHttpResponse:
            if "nominatim.openstreetmap.org" in url:
                return _FakeHttpResponse([{
                    "display_name": "GemTown, Italy",
                    "boundingbox": ["38.188", "38.193", "15.548", "15.555"],
                }])
            if url == GEM15_STAC_CATALOG_URL:
                return _FakeHttpResponse({
                    "type": "FeatureCollection",
                    "features": [{
                        "type": "Feature",
                        "bbox": [15.0, 38.0, 16.0, 39.0],
                        "assets": {"data": {"href": comb_url}},
                    }],
                })
            if url == comb_url:
                return _FakeHttpResponse(content=comb_bytes)
            if "api.open-meteo.com" in url:
                lats = str((params or {}).get("latitude") or "").split(",")
                return _FakeHttpResponse({"elevation": [55.0 for _ in lats]})
            return _FakeHttpResponse({}, status_code=503)

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            return _FakeHttpResponse({
                "elements": [
                    {"type": "node", "id": 1, "lat": 38.1900, "lon": 15.5500},
                    {"type": "node", "id": 2, "lat": 38.1900, "lon": 15.5520},
                    {"type": "node", "id": 3, "lat": 38.1910, "lon": 15.5520},
                    {"type": "way", "id": 10, "nodes": [1, 2], "tags": {"highway": "residential"}},
                    {"type": "way", "id": 11, "nodes": [2, 3], "tags": {"highway": "residential"}},
                ]
            })

    wf = SpatialIntakeWorkflow(http_adapter=_OnlineGem15Adapter())
    intake = wf.acquire_online(
        place_name="GemTown",
        dem_dataset="GEM-15 v1.1 (15m DTM + DSM)",
        osm_cache_dir=tmp_path / "osm_cache",
        out_dir=tmp_path / "gem15_out",
    )
    # Ground elevations MUST come strictly from bare-earth DTM (42.0 m), NOT DSM (68/72 m)
    assert intake.elevation_min_m == pytest.approx(42.0, abs=0.05)
    assert intake.elevation_max_m == pytest.approx(42.0, abs=0.05)
    assert intake.max_building_height_m == pytest.approx(30.0, abs=0.05)
    assert intake.max_roof_elevation_m == pytest.approx(72.0, abs=0.05)
    assert intake.suggested_p_min_m == pytest.approx(35.0, abs=0.05)
    assert intake.dsm_geotiff_path is not None and Path(intake.dsm_geotiff_path).exists()
    assert intake.provenance["dem"]["source"] == "GEM15_v1_1_DTM_DSM"
    assert intake.provenance["dem"]["sigma_dem_m"] == pytest.approx(2.2, abs=1e-6)

    # Graceful offline failover to OpenMeteo when GEM-15 GCS/STAC returns 503
    class _Gem15OfflineFailoverAdapter(_OnlineGem15Adapter):
        def get(self, url: str, params: Any = None, **kwargs: Any) -> _FakeHttpResponse:
            if url == GEM15_STAC_CATALOG_URL or "storage.googleapis.com" in url:
                return _FakeHttpResponse({}, status_code=503)
            return super().get(url, params=params, **kwargs)

    wf_fb = SpatialIntakeWorkflow(http_adapter=_Gem15OfflineFailoverAdapter())
    intake_fb = wf_fb.acquire_online(
        place_name="GemTown",
        dem_dataset="GEM-15 v1.1 (15m DTM + DSM)",
        osm_cache_dir=tmp_path / "osm_cache_fb",
        out_dir=tmp_path / "gem15_fb_out",
    )
    assert intake_fb.provenance["dem"]["source"] == "OpenMeteo_Elevation_API"
    assert intake_fb.provenance["dem"]["failover_from"] == "GEM15_v1_1_DTM_DSM"
    assert intake_fb.max_building_height_m is None

    # Complete offline failure raises clear RuntimeError mentioning GEM-15 and failover
    class _CompletelyOfflineAdapter(_OnlineGem15Adapter):
        def get(self, url: str, params: Any = None, **kwargs: Any) -> _FakeHttpResponse:
            if "nominatim.openstreetmap.org" in url:
                return super().get(url, params=params, **kwargs)
            return _FakeHttpResponse({}, status_code=503)

    wf_dead = SpatialIntakeWorkflow(http_adapter=_CompletelyOfflineAdapter())
    with pytest.raises(RuntimeError, match="GEM-15 v1.1 acquisition failed"):
        wf_dead.acquire_online(
            place_name="GemTown",
            dem_dataset="GEM-15 v1.1 (15m DTM + DSM)",
            osm_cache_dir=tmp_path / "osm_cache_dead",
            out_dir=tmp_path / "gem15_dead_out",
        )


def test_gem15_persistent_dir_cache_first_offline_reuse(tmp_path: Path) -> None:
    import json
    from spatial import (
        GEM15_ATTRIBUTION,
        GEM15_BASE_URL,
        GEM15_STAC_CATALOG_URL,
        SpatialIntakeWorkflow,
        fetch_gem15_dtm_and_dsm,
    )

    dtm = np.full((60, 60), 42.0, dtype=np.float32)
    dsm = np.full((60, 60), 44.0, dtype=np.float32)
    p95 = np.full((60, 60), 46.0, dtype=np.float32)
    p95[34:39, 34:39] = 74.0  # H_bldg = 32.0 m inside central sub-bbox -> suggested_p_min = 37.0 m
    comb_bytes = _build_synthetic_geotiff_bytes(
        [dtm, dsm, p95],
        ["dtm", "dsm", "dsm_percentile_95"],
        xmin=547600.0,
        ymax=4227600.0,
    )
    comb_url = f"{GEM15_BASE_URL}messina_persistent.tif"
    http_calls: List[str] = []

    class _CountingGem15Adapter:
        def get(self, url: str, params: Any = None, **kwargs: Any) -> _FakeHttpResponse:
            http_calls.append(f"GET:{url}")
            if url == GEM15_STAC_CATALOG_URL:
                return _FakeHttpResponse({
                    "type": "FeatureCollection",
                    "features": [{
                        "type": "Feature",
                        "bbox": [15.0, 38.0, 16.0, 39.0],
                        "assets": {"data": {"href": comb_url}},
                    }],
                })
            if url == comb_url:
                return _FakeHttpResponse(content=comb_bytes)
            raise AssertionError(f"Unexpected GET URL: {url}")

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            http_calls.append(f"POST:{url}")
            raise AssertionError(f"Unexpected POST URL: {url}")

    pdir = tmp_path / "dem_library" / "messina_italy"
    bbox = (38.189, 15.549, 38.192, 15.553)
    res1 = fetch_gem15_dtm_and_dsm(
        bbox_wgs84=bbox,
        out_dir=tmp_path / "scratch",
        crs_epsg=32633,
        http_adapter=_CountingGem15Adapter(),
        persistent_dir=pdir,
        project_slug="messina_italy",
    )
    assert res1["cache_hit"] is False
    assert res1["attribution"] == GEM15_ATTRIBUTION
    assert Path(res1["dtm_geotiff_path"]).name == "messina_italy_gem15_v1_1_dtm.tif"
    assert Path(res1["dsm_geotiff_path"]).name == "messina_italy_gem15_v1_1_dsm.tif"
    assert Path(res1["meta_json_path"]).name == "messina_italy_gem15_v1_1_meta.json"
    assert Path(res1["dtm_geotiff_path"]).parent == pdir.resolve()
    meta_doc = json.loads(Path(res1["meta_json_path"]).read_text(encoding="utf-8"))
    assert meta_doc["attribution"] == GEM15_ATTRIBUTION
    assert meta_doc["vertical_datum"] == "EGM2008"
    assert meta_doc["epsg"] == "EPSG:32633"
    assert meta_doc["max_building_height_m"] == pytest.approx(32.0, abs=0.05)
    assert len(http_calls) == 2

    # Second fetch (exact and interior sub-bbox) with a strict zero-HTTP adapter -> 0 HTTP calls!
    class _ZeroHttpAdapter:
        def get(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            if "storage.googleapis.com" in url or "earthengine" in url:
                raise AssertionError(f"Network call unexpected on cached GEM-15 load: {url}")
            if "nominatim.openstreetmap.org" in url:
                return _FakeHttpResponse([{
                    "display_name": "Messina, Italy",
                    "boundingbox": ["38.189", "38.192", "15.549", "15.553"],
                }])
            return _FakeHttpResponse({}, status_code=503)

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            return _FakeHttpResponse({
                "elements": [
                    {"type": "node", "id": 1, "lat": 38.1900, "lon": 15.5500},
                    {"type": "node", "id": 2, "lat": 38.1900, "lon": 15.5520},
                    {"type": "node", "id": 3, "lat": 38.1910, "lon": 15.5520},
                    {"type": "way", "id": 10, "nodes": [1, 2], "tags": {"highway": "residential"}},
                    {"type": "way", "id": 11, "nodes": [2, 3], "tags": {"highway": "residential"}},
                ]
            })

    res2 = fetch_gem15_dtm_and_dsm(
        bbox_wgs84=(38.1895, 15.5495, 38.1915, 15.5525),
        out_dir=tmp_path / "scratch2",
        crs_epsg=32633,
        http_adapter=_ZeroHttpAdapter(),
        persistent_dir=pdir,
        project_slug="messina_italy",
    )
    assert res2["cache_hit"] is True
    assert res2["access_mode"] == "local_persistent_cache"
    assert res2["max_building_height_m"] == pytest.approx(32.0, abs=0.05)
    assert res2["suggested_p_min_m"] == pytest.approx(res2["p95_building_height_m"] + 5.0, abs=0.05)

    wf = SpatialIntakeWorkflow(http_adapter=_ZeroHttpAdapter())
    intake = wf.acquire_online(
        place_name="Messina, Italy",
        bbox_wgs84=bbox,
        dem_dataset="GEM-15 v1.1 (15m DTM + DSM)",
        osm_cache_dir=tmp_path / "osm_cache",
        out_dir=tmp_path / "wf_out",
        persistent_dir=pdir,
        project_slug="messina_italy",
    )
    assert intake.gem15_cache_hit is True
    assert intake.gem15_saved_dir == str(pdir.resolve())
    assert intake.elevation_min_m == pytest.approx(42.0, abs=0.05)
    assert intake.max_building_height_m == pytest.approx(32.0, abs=0.05)


def test_run_water_cycle_archives_gem15_gis_inputs_and_zip(tmp_path: Path) -> None:
    import io
    import zipfile
    import yaml
    from project_config import MODE_WDS_ONLY
    from water_cycle import collect_run_deliverables, load_run_archive, run_water_cycle

    streets = tmp_path / "streets.geojson"
    streets.write_text(
        '{"type":"FeatureCollection","features":['
        '{"type":"Feature","properties":{"id":"P1"},"geometry":{"type":"LineString","coordinates":[[500000,4200000],[500150,4200000]]}},'
        '{"type":"Feature","properties":{"id":"P2"},"geometry":{"type":"LineString","coordinates":[[500150,4200000],[500300,4200000]]}}'
        "]}",
        encoding="utf-8",
    )
    dem_csv = tmp_path / "dem.csv"
    dem_csv.write_text(
        "x,y,elevation_m\n499800,4199800,130.0\n500500,4199800,115.0\n500500,4200200,115.0\n499800,4200200,130.0\n",
        encoding="utf-8",
    )
    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["project"]["municipality"] = "ArchiveGemCity"
    cfg["demographics"].update({"resident_population": 1500, "population": 1500})
    cfg["topology"]["gis_synthesis"].update({
        "links_file": str(streets),
        "dem_file": str(dem_csv),
        "sources": [{"id": "R1", "x": 499960.0, "y": 4200000.0, "min_head_m": 148.0, "max_head_m": 149.0}],
        "tank_site": {"id": "T1", "x": 499985.0, "y": 4200000.0, "z_min_m": None},
    })
    cfg["source_and_storage"].update({
        "spring_inflow_lps": round(1500 * 250.0 / 86400.0, 4),
        "tank_h_min_head_m": 148.0,
        "tank_h_max_head_m": 149.0,
    })

    lib_dir = tmp_path / "dem_library" / "archivegemcity"
    lib_dir.mkdir(parents=True)
    dtm_file = lib_dir / "archivegemcity_gem15_v1_1_dtm.tif"
    dsm_file = lib_dir / "archivegemcity_gem15_v1_1_dsm.tif"
    meta_file = lib_dir / "archivegemcity_gem15_v1_1_meta.json"
    dtm_file.write_bytes(
        _build_synthetic_geotiff_bytes([np.full((8, 8), 120.0, dtype=np.float32)], ["dtm"], xmin=499800.0, ymax=4200200.0)
    )
    dsm_file.write_bytes(
        _build_synthetic_geotiff_bytes([np.full((8, 8), 135.0, dtype=np.float32)], ["dsm"], xmin=499800.0, ymax=4200200.0)
    )
    meta_file.write_text('{"attribution": "GEM-15 © Google, CC-BY 4.0"}', encoding="utf-8")

    prov = {
        "dem": {
            "source": "GEM15_v1_1_DTM_DSM",
            "dtm_geotiff_path": str(dtm_file),
            "dsm_geotiff_path": str(dsm_file),
            "meta_json_path": str(meta_file),
        }
    }
    run_dir = tmp_path / "run_archive_test"
    res = run_water_cycle(
        cfg,
        active_mode=MODE_WDS_ONLY,
        out_dir=run_dir,
        data_provenance=prov,
    )
    gis_inputs_dir = run_dir / "gis_inputs"
    assert (gis_inputs_dir / dtm_file.name).exists()
    assert (gis_inputs_dir / dsm_file.name).exists()
    assert (gis_inputs_dir / meta_file.name).exists()
    assert f"gis_inputs/{dtm_file.name}" in res.master_summary["gis_inputs"]
    assert f"gis_inputs/{dsm_file.name}" in res.master_summary["gis_inputs"]

    archive = load_run_archive(run_dir)
    deliv = collect_run_deliverables(archive)
    assert deliv["zip_bytes"] is not None
    with zipfile.ZipFile(io.BytesIO(deliv["zip_bytes"]), "r") as zf:
        names = set(zf.namelist())
        assert f"gis_inputs/{dtm_file.name}" in names
        assert f"gis_inputs/{dsm_file.name}" in names
        assert f"gis_inputs/{meta_file.name}" in names


def test_gem15_module_imports_headlessly_without_streamlit() -> None:
    code = (
        "import sys; sys.dont_write_bytecode = True; "
        "sys.modules['streamlit'] = None; sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "from spatial.gem15_acquisition import fetch_gem15_dtm_and_dsm, is_gem15_dataset; "
        "assert is_gem15_dataset('GEM-15 v1.1 (15m DTM + DSM)')"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Headless GEM-15 import failed: {proc.stderr}"


def test_gem15_corridor_mask_excludes_off_network_cliff_outliers(tmp_path: Path) -> None:
    from rasterio.transform import from_origin
    from spatial.gem15_acquisition import _compute_ndsm_and_stats

    dtm = np.full((40, 40), 100.0, dtype=np.float32)
    dsm = np.full((40, 40), 110.0, dtype=np.float32)
    p95 = np.full((40, 40), 112.0, dtype=np.float32)  # 12 m uniform urban height -> p95 = 12 -> P_min = 17 m
    # Tall 34 m mountain cliff outlier far outside the 50 m street corridor (pixel row 2, col 2)
    dsm[1:4, 1:4] = 132.0
    p95[1:4, 1:4] = 134.0

    # 15 m pixels starting at (547800, 4227400); street corridor runs near row 25..30 (y ~ 4227000)
    tf = from_origin(547800.0, 4227400.0, 15.0, 15.0)
    corridor_pts = [(547800.0 + c * 15.0, 4227400.0 - 28.0 * 15.0) for c in range(10, 32)]
    _, _, stats = _compute_ndsm_and_stats(
        dtm, dsm, p95, grid_transform=tf, corridor_points_utm=corridor_pts, corridor_buffer_m=50.0
    )
    assert stats["max_building_height_m"] == pytest.approx(34.0, abs=0.05)
    assert stats["corridor_pixel_count"] > 0
    assert stats["corridor_p95_building_height_m"] == pytest.approx(12.0, abs=0.05)
    assert stats["p_min_basis"] == "corridor_p95_plus_5m"
    assert stats["suggested_p_min_m"] == pytest.approx(17.0, abs=0.05)
