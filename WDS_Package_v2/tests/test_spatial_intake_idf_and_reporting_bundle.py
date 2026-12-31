"""Direct in-process tests for Candidates #5, #6, and #8 (SpatialIntakeWorkflow, IDF schema acyclicity & WdsRunBundle)."""
from __future__ import annotations

import ast
import builtins
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import openpyxl
import pytest
import rasterio
from rasterio.transform import from_origin

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


class _FakeHttpResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.content = b""

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return self._payload


def _write_synthetic_geotiff(path: Path, epsg: str = "EPSG:32633", elev_m: float = 245.5) -> Path:
    transform = from_origin(500000.0, 4230000.0, 5.0, 5.0)
    arr = np.full((60, 60), elev_m, dtype=np.float32)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=60,
        width=60,
        count=1,
        dtype="float32",
        crs=epsg,
        transform=transform,
    ) as dst:
        dst.write(arr, 1)
    return path


def _make_reporting_fixture(tmp_path: Path) -> Dict[str, Any]:
    from solvers import EngineSourceProvenance

    cfg = {
        "project": {
            "title": "Bundle Verification Town",
            "municipality": "BundleCity",
            "crs_epsg": "EPSG:32633",
            "author": "pytest",
        },
        "demographics": {
            "resident_population": 3000,
            "resident_per_capita_lpd": 200.0,
            "floating_population": 0,
            "floating_per_capita_lpd": 200.0,
            "peak_hourly_factor": 1.5,
            "min_hourly_factor": 0.5,
        },
        "topology": {
            "tank_id": "T1",
            "source_reservoir_id": "R1",
            "starter_inp": "synthetic.inp",
        },
        "source_and_storage": {
            "emergency_reserve_hours": 12.0,
        },
        "criteria": {
            "p_min_m": 15.0,
            "p_max_m": 50.0,
            "delta_h_max_m": 25.0,
            "v_max_mps": 2.0,
            "u_sc_mps": 0.4,
            "eps_recovery_tol_m": 0.02,
            "swmm_continuity_tol_pct": 1.0,
        },
    }
    sizing = {
        "resident_population": 3000,
        "floating_population": 0,
        "total_population": 3000,
        "resident_per_capita_lpd": 200.0,
        "floating_per_capita_lpd": 200.0,
        "floating_allocation_mode": "uniform_proportional",
        "q_avg_res_lps": 6.9444,
        "q_avg_float_lps": 0.0,
        "q_avg_lps": 6.9444,
        "q_h_max_lps": 10.4167,
        "q_h_min_lps": 3.4722,
        "q_in_lps": 6.9444,
        "q_l_lps_per_m": 0.02,
        "dist_pipe_len_m": 300.0,
        "demand_basis": "incident_pipe_length",
        "rescaled_peak_lps": {"J1": 5.2, "J2": 5.2},
        "v_bal_m3": 120.0,
        "v_f_m3": 60.0,
        "v_r_m3": 300.0,
        "v_tot_m3": 480.0,
        "tank_h_min_m": 0.5,
        "tank_h_max_m": 4.0,
        "tank_h_usable_m": 3.5,
        "dead_storage_m3": 68.57,
        "gross_tank_vol_m3": 548.57,
        "tank_diam_m": 13.22,
        "tank_geometry": {"shape": "circular", "compartments": 1, "compartment_diam_m": 13.22},
        "dem_vertical_uncertainty_m": 0.5,
        "dem_uncertainty_basis": "local_geotiff",
        "p1_sizing": {
            "pipe_id": "P1",
            "p1_length_m": 120.0,
            "sizing_basis": "internal_bore",
            "catalog_overflow_policy": "error",
            "d_calc_mm": 110.0,
            "dn_mm": 125.0,
            "de_mm": 140.0,
            "s_mm": 7.0,
            "di_mm": 126.0,
            "material": "HDPE",
            "v_nom_mps": 0.85,
            "v_di_mps": 0.84,
            "headloss_formula": "H-W",
            "dh_clean_m": 0.45,
            "minor_loss_k": 1.0,
            "dh_minor_m": 0.04,
            "aging_eps_mm": 0.3,
            "reynolds_di": 105000.0,
            "lambda_rough": 0.025,
            "j_rough_m_per_m": 0.004,
            "dh_p1_rough_m": 0.52,
            "transmission_mode": "gravity",
            "pump_required": False,
            "source_head_m": 160.0,
            "tank_top_head_m": 154.0,
            "delta_h_avail_m": 6.0,
            "pump_efficiency": 0.75,
            "pump_head_m": 0.0,
            "pump_head_aged_m": 0.0,
            "pump_hyd_power_kw": 0.0,
            "pump_power_kw": 0.0,
            "pump_power_aged_kw": 0.0,
        },
    }
    m_peak = {
        "junctions": {
            "J1": {"elev": 120.0, "demand": 5.2, "pattern": ""},
            "J2": {"elev": 110.0, "demand": 5.2, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 160.0, "pattern": ""}},
        "tanks": {},
        "pumps": {},
        "valves": {},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J1", "length": 120.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P2": {"node1": "J1", "node2": "J2", "length": 180.0, "diameter": 125.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "coordinates": {
            "R1": (500000.0, 4200000.0),
            "J1": (500120.0, 4200000.0),
            "J2": (500300.0, 4200000.0),
        },
        "vertices": {},
    }
    zones = [{"name": "Zone 1 (110-120 m)", "junctions": ["J1", "J2"]}]
    prvs: List[Dict[str, Any]] = []
    zoning_audit = {"mode": "auto", "headloss_margin_m": 0.0, "pressure_buffer_m": 0.0}

    def _ep(p1: float, p2: float, v1: float, v2: float) -> Dict[str, Any]:
        return {
            "parsed": {
                "node_blocks": [(
                    "0:00",
                    {
                        "J1": {"pressure_m": p1, "head_m": 120.0 + p1, "demand_lps": 5.2},
                        "J2": {"pressure_m": p2, "head_m": 110.0 + p2, "demand_lps": 5.2},
                    },
                )],
                "link_blocks": [(
                    "0:00",
                    {
                        "P1": {"flow_lps": 10.4, "velocity_mps": v1},
                        "P2": {"flow_lps": 5.2, "velocity_mps": v2},
                    },
                )],
            }
        }

    ep_base = _ep(52.0, 56.0, 0.85, 0.65)
    ep_peak = _ep(34.0, 42.0, 0.85, 0.65)
    ep_min = _ep(38.0, 46.0, 0.42, 0.35)
    ep_eps = {"parsed": {"node_blocks": [("0:00", {"T1": {"head_m": 152.25, "pressure_m": 2.25, "demand_lps": 0.0}})], "link_blocks": []}}
    qa = {
        "n_junctions": 2,
        "calibration_status": "CONVERGED",
        "calibration_termination_reason": "ALL_JUNCTIONS_COMPLIANT",
        "calibration_iterations": 1,
        "bypass_audit_passed": True,
        "baseline_p_min_m": 52.0,
        "baseline_p_max_m": 56.0,
        "baseline_exceed_pmax_count": 2,
        "remediated_peak_p_min_m": 34.0,
        "remediated_peak_p_max_m": 42.0,
        "remediated_peak_violations": 0,
        "remediated_min_p_min_m": 38.0,
        "remediated_min_p_max_m": 46.0,
        "remediated_min_violations": 0,
        "max_diurnal_dh_m": 4.0,
        "diurnal_dh_violations": 0,
        "epanet_warnings": 0,
        "pipes_exceed_vmax": [],
        "pipes_below_usc": [],
        "eps_tank_h0_m": 2.25,
        "eps_tank_min_m": 1.80,
        "eps_tank_max_m": 2.60,
        "eps_tank_h24_m": 2.25,
        "eps_tank_within_operating_band": True,
        "eps_recovery_diff_m": 0.0,
        "eps_recovery_pass": True,
        "swmm_continuity_error_pct": 0.05,
        "swmm_continuity_pass": True,
        "eps_series": [
            {"time": "0:00", "head_m": 152.25, "level_m": 2.25, "net_inflow_lps": 0.0},
            {"time": "1:00", "head_m": 152.10, "level_m": 2.10, "net_inflow_lps": -1.5},
            {"time": "24:00", "head_m": 152.25, "level_m": 2.25, "net_inflow_lps": 0.0},
        ],
    }
    swmm_res = {
        "comparison_rows": [
            {"Element_Type": "Junction", "Element_ID": "J1", "HGL_Diff_m": 0.02, "Rel_Diff_pct": 0.5},
            {"Element_Type": "Pipe", "Element_ID": "P1", "HGL_Diff_m": 0.0, "Rel_Diff_pct": 0.8},
        ]
    }
    provenance = {
        "EPANET": EngineSourceProvenance(
            engine="EPANET",
            active_backend="ctypes_dll",
            header_version_str="2.2.0",
            header_version_code="20200",
            runtime_version_code="20200",
            version_verified=True,
            api_functions=["ENopen"],
            error_codes={"0": "OK"},
            active_binary_path=str(tmp_path / "epanet2.dll"),
        ),
        "EPA_SWMM": EngineSourceProvenance(
            engine="EPA_SWMM",
            active_backend="ctypes_dll",
            header_version_str="5.2.4",
            header_version_code="52004",
            runtime_version_code="52004",
            version_verified=True,
            api_functions=["swmm_run"],
            error_codes={"0": "OK"},
            active_binary_path=str(tmp_path / "swmm5.dll"),
            force_main_equations={"H_W_friction_slope_C": "forcemain.c:forcmn_getCoeff"},
        ),
    }
    return {
        "cfg": cfg,
        "sizing": sizing,
        "m_peak": m_peak,
        "zones": zones,
        "prvs": prvs,
        "zoning_audit": zoning_audit,
        "ep_base": ep_base,
        "ep_peak": ep_peak,
        "ep_min": ep_min,
        "ep_eps": ep_eps,
        "qa": qa,
        "swmm_res": swmm_res,
        "provenance": provenance,
    }


def test_standalone_idf_validation_without_runoff_or_drainage_import() -> None:
    from drainage.drainage_hydrology import validate_hydrology_config
    from hydrology_schema import validate_idf_parameters
    from spatial.parsers import parse_drainage_idf_file

    # Power-law with Bonaccorso preset + Morbidelli SAF without runoff_mode or entry_time_min
    validate_idf_parameters({
        "idf_mode": "power_law",
        "power_law": {
            "a_mm_hr_pow": 36.0,
            "n_exponent": 0.35,
            "sampling_adjustment": {"preset": "sias_10min_moving"},
            "subhourly_scaling": {
                "enabled": True,
                "regional_preset": "sicily_cw",
                "p60_med_mm": 28.0,
            },
        },
        "wave_celerity_factor": 1.25,
    })

    # GEV simple scaling standalone IDF without dummy runoff fields
    validate_idf_parameters({
        "idf_mode": "gev_simple_scaling",
        "gev_simple_scaling": {
            "mu_1h_mm": 24.0,
            "sigma_1h_mm": 8.5,
            "xi_1h": 0.12,
            "return_period_yr": 10.0,
            "sampling_adjustment": {"preset": "wos_60min_fixed"},
            "subhourly_scaling": {
                "enabled": True,
                "regional_preset": "sicily_ne_se",
                "p60_med_mm": 26.0,
            },
        },
    })

    # Direct IDF table standalone validation
    validate_idf_parameters({
        "idf_mode": "direct_idf",
        "direct_idf_table": [
            {"duration_min": 5.0, "intensity_mm_hr": 120.0},
            {"duration_min": 60.0, "intensity_mm_hr": 38.0},
        ],
    })

    # Invalid cases match validate_hydrology_config behavior
    bad_pl = {
        "idf_mode": "power_law",
        "power_law": {
            "a_mm_hr_pow": -5.0,
            "n_exponent": 0.35,
            "subhourly_scaling": {
                "enabled": True,
                "beta_1": 0.31,
                "beta_2": 0.037,
                "p60_med_mm": 28.0,
                "mu_1h_mm": 35.0,
            },
        },
        "wave_celerity_factor": -1.0,
    }
    with pytest.raises(ValueError, match="Conflicting subhourly_scaling proxy values"):
        validate_idf_parameters(bad_pl)
    with pytest.raises(ValueError, match="Conflicting subhourly_scaling proxy values"):
        validate_hydrology_config({**bad_pl, "runoff_mode": "rational_phi", "entry_time_min": 5.0})

    # Explicit wave_celerity_factor=None fails closed identically in both validators
    bad_wave_none = {
        "idf_mode": "power_law",
        "power_law": {"a_mm_hr_pow": 36.0, "n_exponent": 0.35},
        "wave_celerity_factor": None,
    }
    with pytest.raises(ValueError, match="wave_celerity_factor"):
        validate_idf_parameters(bad_wave_none)
    with pytest.raises(ValueError, match="wave_celerity_factor"):
        validate_hydrology_config({**bad_wave_none, "runoff_mode": "rational_phi", "entry_time_min": 5.0})

    # Spatial IDF file parsing delegates direct_idf validation cleanly (rejects invalid wave_celerity_factor)
    with pytest.raises(ValueError, match="wave_celerity_factor"):
        parse_drainage_idf_file(
            "bad_direct.json",
            json.dumps({
                "idf_mode": "direct_idf",
                "direct_idf_table": [
                    {"duration_min": 5.0, "intensity_mm_hr": 120.0},
                    {"duration_min": 60.0, "intensity_mm_hr": 38.0},
                ],
                "wave_celerity_factor": -0.5,
            }).encode("utf-8"),
        )
    with pytest.raises(ValueError, match="wave_celerity_factor"):
        parse_drainage_idf_file(
            "none_direct.json",
            json.dumps({
                "idf_mode": "direct_idf",
                "direct_idf_table": [
                    {"duration_min": 5.0, "intensity_mm_hr": 120.0},
                    {"duration_min": 60.0, "intensity_mm_hr": 38.0},
                ],
                "wave_celerity_factor": None,
            }).encode("utf-8"),
        )

    # Spatial IDF file parsing succeeds cleanly for both GEV and power_law JSONs
    parsed_gev = parse_drainage_idf_file(
        "idf_gev.json",
        json.dumps({
            "idf_mode": "gev_simple_scaling",
            "gev_simple_scaling": {
                "mu_1h_mm": 24.0,
                "sigma_1h_mm": 8.0,
                "xi_1h": 0.1,
                "return_period_yr": 10.0,
                "scaling_exponent_n": 0.42,
            },
        }).encode("utf-8"),
    )
    assert parsed_gev["idf_mode"] == "gev_simple_scaling"

    parsed_pl = parse_drainage_idf_file(
        "idf_pl.json",
        json.dumps({
            "idf_mode": "power_law",
            "power_law": {
                "a_mm_hr_pow": 34.0,
                "n_exponent": 0.38,
                "sampling_adjustment": {"preset": "sias_10min_moving"},
                "subhourly_scaling": {"enabled": True, "regional_preset": "sicily_cw", "p60_med_mm": 27.0},
            },
        }).encode("utf-8"),
    )
    assert parsed_pl["idf_mode"] == "power_law"

    # AST acyclicity scan: NO module in WDS_Package_v2/spatial/ imports drainage
    for py_path in sorted((ENGINE_DIR / "spatial").rglob("*.py")):
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            else:
                continue
            for mod in mods:
                assert mod.split(".")[0] != "drainage", f"{py_path.name} unexpectedly imports {mod}"


def test_http_adapter_failover_and_requests_monkeypatch_compatibility(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import requests
    from spatial import (
        OVERPASS_MIRRORS,
        RequestsHttpAdapter,
        SpatialIntakeWorkflow,
        download_geofabrik_extract,
        fetch_osm_streets,
        sample_dem_with_provenance,
    )

    recorded: List[Tuple[str, str]] = []

    class _FakeHttpAdapter:
        def get(self, url: str, params: Any = None, **kwargs: Any) -> _FakeHttpResponse:
            recorded.append(("GET", url))
            if "nominatim.openstreetmap.org" in url:
                return _FakeHttpResponse([{
                    "display_name": "AdapterVille, Italy",
                    "boundingbox": ["38.188", "38.194", "15.548", "15.556"],
                }])
            if "api.opentopodata.org" in url:
                return _FakeHttpResponse({}, status_code=503)
            if "api.open-meteo.com" in url:
                lats = str((params or {}).get("latitude") or "").split(",")
                return _FakeHttpResponse({"elevation": [100.0 + i * 2.5 for i in range(len(lats))]})
            raise AssertionError(f"Unexpected GET URL: {url}")

        def post(self, url: str, **kwargs: Any) -> _FakeHttpResponse:
            recorded.append(("POST", url))
            if url == OVERPASS_MIRRORS[0]:
                return _FakeHttpResponse({}, status_code=502)
            return _FakeHttpResponse({
                "elements": [
                    {"type": "node", "id": 1, "lat": 38.1900, "lon": 15.5500},
                    {"type": "node", "id": 2, "lat": 38.1900, "lon": 15.5540},
                    {"type": "node", "id": 3, "lat": 38.1920, "lon": 15.5540},
                    {"type": "way", "id": 10, "nodes": [1, 2], "tags": {"highway": "residential"}},
                    {"type": "way", "id": 11, "nodes": [2, 3], "tags": {"highway": "residential"}},
                ]
            })

    adapter = _FakeHttpAdapter()

    # Overpass mirror 1 returns 502 -> fails over to mirror 2 via injected adapter
    osm_res = fetch_osm_streets(
        (38.189, 15.549, 38.193, 15.555),
        target_epsg="EPSG:32633",
        http_adapter=adapter,
    )
    assert osm_res["way_count"] == 2
    assert len(osm_res["mirrors_tried"]) >= 2

    # OpenTopoData returns 503 -> fails over to OpenMeteo via injected adapter
    dem_res = sample_dem_with_provenance(
        {"J1": (548150.0, 4227000.0), "J2": (548500.0, 4227100.0)},
        target_epsg="EPSG:32633",
        http_adapter=adapter,
    )
    assert dem_res["provenance"]["source"] == "OpenMeteo_Elevation_API"
    assert set(dem_res["elevations"].keys()) == {"J1", "J2"}

    # Full SpatialIntakeWorkflow.acquire_online offline via injected adapter
    recorded.clear()
    wf = SpatialIntakeWorkflow(http_adapter=adapter)
    intake = wf.acquire_online(
        place_name="AdapterVille",
        osm_cache_dir=tmp_path / "osm_cache",
        out_dir=tmp_path / "out_online",
        existing_provenance={"regulatory_standard": "Manual"},
    )
    assert intake.mode == "online"
    assert intake.epsg == "EPSG:32633"
    assert len(intake.nodes_preview) == len(intake.nodes)
    assert len(intake.links_preview) == len(intake.links)
    assert intake.sources[0]["id"] == "R1"
    assert intake.tank_h_max_head > intake.tank_h_min_head > intake.tank_z_min
    assert intake.provenance["regulatory_standard"] == "Manual"
    assert any(kind == "POST" for kind, _ in recorded) and any(kind == "GET" for kind, _ in recorded)

    # download_geofabrik_extract uses injected HttpAdapter and caches locally
    class _PbfHttpAdapter:
        def __init__(self) -> None:
            self.calls: List[str] = []

        def get(self, url: str, **kwargs: Any) -> Any:
            self.calls.append(url)
            resp = _FakeHttpResponse(None, status_code=200)
            resp.content = b"FAKE_OSM_PBF_PAYLOAD"
            return resp

        def post(self, url: str, **kwargs: Any) -> Any:
            raise AssertionError("POST unexpected during Geofabrik download")

    pbf_adapter = _PbfHttpAdapter()
    gfab_dir = tmp_path / "geofabrik_cache"
    dl_first = download_geofabrik_extract("italy_isole", geofabrik_cache_dir=gfab_dir, http_adapter=pbf_adapter)
    assert len(pbf_adapter.calls) == 1
    assert Path(dl_first["pbf_path"]).read_bytes() == b"FAKE_OSM_PBF_PAYLOAD"
    dl_second = download_geofabrik_extract("italy_isole", geofabrik_cache_dir=gfab_dir, http_adapter=pbf_adapter)
    assert dl_second["cached"] is True
    assert len(pbf_adapter.calls) == 1

    # RequestsHttpAdapter dynamically honors requests monkeypatching
    seen: List[str] = []
    monkeypatch.setattr(requests, "get", lambda url, **kw: (seen.append(f"GET:{url}"), _FakeHttpResponse({"ok": 1}))[1])
    monkeypatch.setattr(requests, "post", lambda url, **kw: (seen.append(f"POST:{url}"), _FakeHttpResponse({"ok": 2}))[1])
    req_adapter = RequestsHttpAdapter()
    assert req_adapter.get("https://example.test/g").json() == {"ok": 1}
    assert req_adapter.post("https://example.test/p").json() == {"ok": 2}
    assert seen == ["GET:https://example.test/g", "POST:https://example.test/p"]


def test_spatial_intake_workflow_single_pass_geotiff_resample_and_benchmark(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import spatial.dem as dem_mod
    from spatial import SpatialIntakeWorkflow

    tif_path = _write_synthetic_geotiff(tmp_path / "local_dem.tif", epsg="EPSG:32633", elev_m=245.5)
    nodes = {
        "J1": {"x": 500050.0, "y": 4229950.0, "elev": 100.0},
        "J2": {"x": 500150.0, "y": 4229900.0, "elev": 95.0},
    }
    links = [{
        "id": "L1",
        "from_node": "J1",
        "to_node": "J2",
        "coords": [(500050.0, 4229950.0), (500150.0, 4229900.0)],
        "length_m": 111.803,
        "properties": {},
    }]

    sample_calls = {"count": 0}
    orig_sample = dem_mod.sample_geotiff_with_crs_and_fallback

    def _counting_sample(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        sample_calls["count"] += 1
        return orig_sample(*args, **kwargs)

    monkeypatch.setattr(dem_mod, "sample_geotiff_with_crs_and_fallback", _counting_sample)

    res = SpatialIntakeWorkflow().resample_geotiff(
        tif_path=tif_path,
        nodes=nodes,
        links=links,
        target_epsg="EPSG:32633",
        tank_xy=(500050.0, 4229950.0),
        existing_sources=[{"id": "R1", "x": 500060.0, "y": 4229940.0, "elev_m": 100.0}],
        out_dir=tmp_path / "resamp_out",
        tank_h_max_m=4.0,
        existing_provenance={"streets": {"source": "OpenStreetMap_Overpass"}},
        existing_summary_result={"place_name": "SampleTown"},
    )
    assert sample_calls["count"] == 1
    assert res.mode == "resample_geotiff"
    assert res.elevation_min_m == pytest.approx(245.5, abs=0.05)
    assert res.tank_z_min == pytest.approx(245.5, abs=0.05)
    assert res.tank_h_max_head == pytest.approx(249.5, abs=0.05)
    assert res.sources[0]["elev_m"] == pytest.approx(245.5, abs=0.05)
    assert res.provenance["streets"]["source"] == "OpenStreetMap_Overpass"
    assert res.provenance["dem"]["source"] == "Local_LiDAR_Survey_DEM"
    assert res.clip_info is not None and res.clipped_dem_override_path is not None
    assert Path(res.clipped_dem_override_path).exists()

    bench_res = SpatialIntakeWorkflow().load_builtin_benchmark(out_dir=tmp_path / "bench_out")
    assert bench_res.mode == "benchmark"
    assert bench_res.epsg == "EPSG:32633"
    assert bench_res.recommended_demographics is not None
    assert len(bench_res.nodes_preview) == len(bench_res.nodes)
    assert bench_res.sources[0]["id"] == "R1"

    # Confirm Tab 1 no longer calls _cached_sample_dem_elevations anywhere
    tab1_txt = (REPO_ROOT / "WDS_UI" / "tabs" / "tab1_gis_intake.py").read_text(encoding="utf-8")
    assert "_cached_sample_dem_elevations" not in tab1_txt


def test_wds_run_bundle_single_hgl_pass_and_reporting_parity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import reporting.bundle as bundle_mod
    import reporting.figures as fig_mod
    import reporting.profiles as prof_mod
    from reporting import (
        WdsRunBundle,
        generate_excel_audit,
        generate_figures,
        generate_markdown_report,
        generate_word_report,
    )

    fix = _make_reporting_fixture(tmp_path)

    hgl_calls = {"count": 0}
    orig_hgl = prof_mod.build_wds_hgl_profile

    def _counting_hgl(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        hgl_calls["count"] += 1
        return orig_hgl(*args, **kwargs)

    monkeypatch.setattr(prof_mod, "build_wds_hgl_profile", _counting_hgl)
    monkeypatch.setattr(bundle_mod, "build_wds_hgl_profile", _counting_hgl)
    monkeypatch.setattr(fig_mod, "build_wds_hgl_profile", _counting_hgl)

    raw_bundle = WdsRunBundle(
        cfg=fix["cfg"],
        sizing=fix["sizing"],
        m_peak=fix["m_peak"],
        zones=fix["zones"],
        prvs=fix["prvs"],
        zoning_audit=fix["zoning_audit"],
        ep_base=fix["ep_base"],
        ep_peak=fix["ep_peak"],
        ep_min=fix["ep_min"],
        ep_eps=fix["ep_eps"],
        qa=fix["qa"],
        swmm_res=fix["swmm_res"],
        provenance=fix["provenance"],
    )
    assert raw_bundle.ep_eps is fix["ep_eps"]
    bundle = raw_bundle.with_hgl_profile()
    # Calling with_hgl_profile() again is a no-op
    assert bundle.with_hgl_profile() is bundle

    fig_dir_b = tmp_path / "figs_bundle"
    fig_dir_b.mkdir(parents=True, exist_ok=True)
    figs_bundle = generate_figures(bundle, fig_dir_b)
    assert hgl_calls["count"] == 1
    assert any(p.name == "05_wds_longitudinal_hgl_profile.png" for p in figs_bundle)
    assert all(p.exists() for p in figs_bundle)

    # Legacy 10-arg generate_figures produces the same 5 non-empty PNG chart filenames
    fig_dir_l = tmp_path / "figs_legacy"
    fig_dir_l.mkdir(parents=True, exist_ok=True)
    figs_legacy = generate_figures(
        fix["cfg"], fix["sizing"], fix["m_peak"], fix["zones"], fix["prvs"],
        fix["ep_base"], fix["ep_peak"], fix["ep_min"], fix["qa"], fig_dir_l,
    )
    assert [p.name for p in figs_bundle] == [p.name for p in figs_legacy]
    assert all(p.exists() and p.stat().st_size > 1000 for p in figs_legacy)
    assert hgl_calls["count"] == 2

    xlsx_b = tmp_path / "bundle_audit.xlsx"
    docx_b = tmp_path / "bundle_report.docx"
    md_b = tmp_path / "bundle_report.md"
    generate_excel_audit(bundle, xlsx_b)
    generate_word_report(bundle, figs_bundle, docx_b)
    generate_markdown_report(bundle, figs_bundle, md_b)

    xlsx_l = tmp_path / "legacy_audit.xlsx"
    docx_l = tmp_path / "legacy_report.docx"
    md_l = tmp_path / "legacy_report.md"
    generate_excel_audit(
        fix["cfg"], fix["sizing"], fix["ep_base"], fix["ep_peak"], fix["ep_min"],
        fix["qa"], fix["swmm_res"], fix["provenance"], [], xlsx_l,
    )
    generate_word_report(fix["cfg"], fix["sizing"], fix["qa"], fix["provenance"], figs_bundle, docx_l)
    generate_markdown_report(
        fix["cfg"], fix["sizing"], fix["ep_base"], fix["ep_peak"], fix["ep_min"],
        fix["qa"], fix["swmm_res"], fix["provenance"], fix["zones"], fix["prvs"],
        fix["zoning_audit"], figs_bundle, md_l,
    )

    assert md_b.read_text(encoding="utf-8") == md_l.read_text(encoding="utf-8")
    assert openpyxl.load_workbook(xlsx_b).sheetnames == openpyxl.load_workbook(xlsx_l).sheetnames
    assert docx_b.stat().st_size > 1000 and docx_l.stat().st_size > 1000

    # AST scan: internal pipelines no longer import historical top-level facades
    forbidden_facades = {"hydraulics_sizing", "network_remediator", "qa_qc_auditor", "report_builder", "solver_backends"}
    for rel_path in ("wds_engine.py", "drainage/drainage_engine.py"):
        tree = ast.parse((ENGINE_DIR / rel_path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            else:
                continue
            for mod in mods:
                assert mod.split(".")[0] not in forbidden_facades, f"{rel_path} still imports {mod}"


def test_core_package_remains_headless_without_ui_or_plotly() -> None:
    forbidden = {"streamlit", "plotly", "WDS_UI"}
    for py_path in sorted(ENGINE_DIR.rglob("*.py")):
        if "tests" in py_path.relative_to(ENGINE_DIR).parts:
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            else:
                continue
            for mod in mods:
                assert mod.split(".")[0] not in forbidden, f"{py_path} imports forbidden UI module {mod}"

    probe_code = (
        "import sys; "
        "sys.modules['streamlit'] = None; "
        "sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "import hydrology_schema, wds_engine; "
        "from spatial import HttpAdapter, RequestsHttpAdapter, SpatialIntakeWorkflow; "
        "from reporting import WdsRunBundle; "
        "from drainage import drainage_engine; "
        "print('HEADLESS_OK')"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe_code],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "HEADLESS_OK" in proc.stdout


def test_reporting_figures_graceful_skip_when_matplotlib_blocked(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    import reporting.figures as fig_mod
    from reporting import WdsRunBundle

    fix = _make_reporting_fixture(tmp_path)
    bundle = WdsRunBundle(
        cfg=fix["cfg"],
        sizing=fix["sizing"],
        m_peak=fix["m_peak"],
        zones=fix["zones"],
        prvs=fix["prvs"],
        zoning_audit=fix["zoning_audit"],
        ep_base=fix["ep_base"],
        ep_peak=fix["ep_peak"],
        ep_min=fix["ep_min"],
        ep_eps=fix["ep_eps"],
        qa=fix["qa"],
        swmm_res=fix["swmm_res"],
        provenance=fix["provenance"],
    ).with_hgl_profile()

    drain_profile = {
        "outfall_id": "OF1",
        "stations": [
            {
                "distance_m": 0.0,
                "ground_elev_m": 100.0,
                "invert_elev_m": 97.5,
                "crown_elev_m": 98.0,
                "swmm_hgl_m": 97.8,
            },
            {
                "distance_m": 50.0,
                "ground_elev_m": 99.0,
                "invert_elev_m": 96.5,
                "crown_elev_m": 97.0,
                "swmm_hgl_m": 96.8,
            },
        ],
        "manholes": [],
    }

    real_import = builtins.__import__

    def _make_blocking_import(exc_factory: Any) -> Any:
        def _blocked_import(name: str, globals: Any = None, locals: Any = None, fromlist: Any = (), level: int = 0) -> Any:
            if name == "matplotlib" or name.startswith("matplotlib."):
                raise exc_factory()
            return real_import(name, globals, locals, fromlist, level)

        return _blocked_import

    monkeypatch.setattr(
        builtins,
        "__import__",
        _make_blocking_import(
            lambda: ImportError(
                "DLL load failed while importing _path: An Application Control policy has blocked this file"
            )
        ),
    )

    with caplog.at_level(logging.WARNING, logger="reporting.figures"):
        assert fig_mod._get_pyplot() is None
        figs = fig_mod.generate_figures(bundle, tmp_path / "figs_blocked")
        assert figs == []

        hgl_png = tmp_path / "hgl_blocked.png"
        assert fig_mod.plot_wds_hgl_profile(bundle.wds_hgl_profile, fix["cfg"], hgl_png) == hgl_png
        assert not hgl_png.exists()

        drain_png = tmp_path / "drain_blocked.png"
        assert fig_mod.plot_drainage_trunk_profile(drain_profile, fix["cfg"], drain_png) == drain_png
        assert not drain_png.exists()

    assert any("skipping PNG figure rendering" in rec.message for rec in caplog.records)

    caplog.clear()
    monkeypatch.setattr(
        builtins,
        "__import__",
        _make_blocking_import(lambda: OSError("WinError 4551: Application Control policy")),
    )
    with caplog.at_level(logging.WARNING, logger="reporting.figures"):
        assert fig_mod._get_pyplot() is None
    assert any("skipping PNG figure rendering" in rec.message for rec in caplog.records)
