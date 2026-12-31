"""Headless GEM-15 v1.1 (15 m bare-earth DTM + surface DSM) acquisition & building-height analysis."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urljoin

import numpy as np

from ._common import USER_AGENT, _utc_now_iso
from .crs import validate_projected_metric_crs
from .http_adapter import HttpAdapter, RequestsHttpAdapter, resolve_http_adapter

GEM15_BASE_URL: str = "https://storage.googleapis.com/climate-and-sustainability/gem-15_v1.1.0/"
GEM15_STAC_CATALOG_URL: str = f"{GEM15_BASE_URL}stac/catalog.json"
GEM15_STAC_ITEMS_URL: str = f"{GEM15_BASE_URL}stac/items.ndjson"
GEM15_EE_ASSET_ID: str = "projects/climate-and-sustainability/assets/gem-15_v1_1"

GEM15_DATASET_KEY: str = "gem15_v1_1"
GEM15_DISPLAY_LABEL: str = "GEM-15 v1.1 (15m DTM + DSM)"
GEM15_SOURCE_NAME: str = "GEM15_v1_1_DTM_DSM"
GEM15_RESOLUTION_M: float = 15.0
GEM15_SIGMA_DEM_M: float = 2.2
GEM15_VERTICAL_DATUM: str = "EGM2008"
GEM15_ROOF_PRESSURE_MARGIN_M: float = 5.0
GEM15_ATTRIBUTION: str = "GEM-15 © Google, CC-BY 4.0"

_GEM15_DATASET_ALIASES = frozenset({
    "gem15",
    "gem-15",
    "gem15_v1_1",
    "gem15_v1.1",
    "gem-15_v1.1",
    "gem-15_v1.1.0",
    "gem-15_v1_1",
    "gem-15 v1.1 (15m dtm + dsm)",
})


def is_gem15_dataset(dem_dataset: Optional[str]) -> bool:
    """Return True when dem_dataset selects GEM-15 v1.1 (DTM + DSM)."""
    norm = str(dem_dataset or "").strip().lower()
    return norm in _GEM15_DATASET_ALIASES or norm.startswith("gem-15") or norm.startswith("gem15")


def _normalize_target_epsg(crs_epsg: Union[int, str]) -> str:
    """Normalize EPSG integer/string to 'EPSG:<code>' and validate it as a projected metric CRS."""
    raw = str(crs_epsg or "").strip().upper()
    if raw.isdigit():
        raw = f"EPSG:{raw}"
    validate_projected_metric_crs(raw)
    return raw


def _validate_bbox_wgs84(bbox_wgs84: Sequence[float]) -> Tuple[float, float, float, float]:
    """Validate and return (south, west, north, east) WGS84 bounding box."""
    if len(bbox_wgs84) != 4:
        raise ValueError(f"bbox_wgs84 must have 4 elements (south, west, north, east); got {bbox_wgs84!r}.")
    south, west, north, east = [float(v) for v in bbox_wgs84]
    if not all(math.isfinite(v) for v in (south, west, north, east)):
        raise ValueError(f"bbox_wgs84 contains non-finite values: {bbox_wgs84!r}.")
    if not (south < north and west < east):
        raise ValueError(
            f"Invalid WGS84 bounding box (south={south}, west={west}, north={north}, east={east})."
        )
    if not (-90.0 <= south <= 90.0 and -90.0 <= north <= 90.0 and -180.0 <= west <= 180.0 and -180.0 <= east <= 180.0):
        raise ValueError(f"WGS84 bounding box out of geographic bounds: {bbox_wgs84!r}.")
    return south, west, north, east


def _resolve_href(base_url: str, href: str) -> str:
    """Resolve relative or gs:// STAC hrefs to HTTPS URLs."""
    clean = str(href or "").strip()
    if clean.startswith("gs://"):
        return "https://storage.googleapis.com/" + clean[len("gs://"):].lstrip("/")
    if clean.startswith("http://") or clean.startswith("https://"):
        return clean
    return urljoin(base_url, clean)


def _bboxes_overlap_wsen(
    item_bbox_wsen: Optional[Sequence[float]],
    query_wsen: Tuple[float, float, float, float],
) -> bool:
    """Return True when two RFC 7946 [west, south, east, north] bounding boxes overlap."""
    if not item_bbox_wsen or len(item_bbox_wsen) < 4:
        return True
    try:
        iw, is_, ie, in_ = [float(item_bbox_wsen[0]), float(item_bbox_wsen[1]), float(item_bbox_wsen[2]), float(item_bbox_wsen[3])]
    except (TypeError, ValueError):
        return True
    qw, qs, qe, qn = query_wsen
    return not (ie <= qw or iw >= qe or in_ <= qs or is_ >= qn)


def _format_signed_deg(val: int, width: int = 0) -> str:
    prefix = "p" if val >= 0 else "m"
    mag = abs(int(val))
    return f"{prefix}{mag:0{width}d}" if width > 0 else f"{prefix}{mag}"


def _candidate_1deg_cells(bbox_wgs84: Tuple[float, float, float, float]) -> List[Tuple[str, str]]:
    """Compute candidate (10-deg block, 1-deg cell) STAC keys covering bbox_wgs84."""
    south, west, north, east = bbox_wgs84
    lat_start = int(math.floor(south))
    lat_end = int(math.floor(max(south, north - 1e-9)))
    lon_start = int(math.floor(west))
    lon_end = int(math.floor(max(west, east - 1e-9)))

    cells: List[Tuple[str, str]] = []
    for lat_i in range(lat_start, lat_end + 1):
        lat10 = int(math.floor(lat_i / 10.0) * 10)
        for lon_i in range(lon_start, lon_end + 1):
            lon10 = int(math.floor(lon_i / 10.0) * 10)
            block_id = f"{_format_signed_deg(lat10)}_{_format_signed_deg(lon10)}"
            cell_id = f"{_format_signed_deg(lat_i)}_{_format_signed_deg(lon_i)}"
            cells.append((block_id, cell_id))
    return cells


def _extract_assets_from_stac_item(
    item: Mapping[str, Any],
    item_url: str,
) -> Optional[Dict[str, str]]:
    """Extract DTM / DSM / combined COG URLs from a STAC Feature/Item."""
    assets = item.get("assets")
    if not isinstance(assets, Mapping) or not assets:
        return None

    hrefs: Dict[str, str] = {}
    for key, meta in assets.items():
        if isinstance(meta, Mapping) and meta.get("href"):
            hrefs[str(key).strip().lower()] = _resolve_href(item_url, str(meta["href"]))
    if not hrefs:
        return None

    dtm_url = hrefs.get("dtm") or hrefs.get("bare_earth") or hrefs.get("dem")
    dsm_url = hrefs.get("dsm") or hrefs.get("surface")
    p95_url = hrefs.get("dsm_percentile_95") or hrefs.get("dsm_p95")
    combined_url = hrefs.get("data") or hrefs.get("elevation") or hrefs.get("gem15") or hrefs.get("cog")

    if dtm_url and dsm_url:
        out: Dict[str, str] = {"dtm": dtm_url, "dsm": dsm_url}
        if p95_url:
            out["dsm_percentile_95"] = p95_url
        return out
    if combined_url:
        return {"combined": combined_url}
    if len(hrefs) == 1:
        only_url = next(iter(hrefs.values()))
        return {"combined": only_url}
    return None


def _http_get_json(adapter: HttpAdapter, url: str, timeout_s: int) -> Any:
    resp = adapter.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout_s)
    resp.raise_for_status()
    return resp.json()


def _http_get_bytes(adapter: HttpAdapter, url: str, timeout_s: int) -> bytes:
    resp = adapter.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout_s)
    resp.raise_for_status()
    raw = getattr(resp, "content", None)
    if isinstance(raw, (bytes, bytearray)) and len(raw) > 0:
        return bytes(raw)
    text = getattr(resp, "text", None)
    if isinstance(text, str) and text:
        return text.encode("utf-8")
    raise ValueError(f"Empty HTTP response body from '{url}'.")


def _walk_stac_catalog_for_tiles(
    catalog_url: str,
    query_wsen: Tuple[float, float, float, float],
    adapter: HttpAdapter,
    timeout_s: int,
    max_nodes: int = 32,
) -> List[Dict[str, str]]:
    """Traverse STAC catalog/collection/items.ndjson to collect overlapping tile asset specs."""
    tiles: List[Dict[str, str]] = []
    seen_urls: set[str] = set()
    queue: List[str] = [catalog_url]

    while queue and len(seen_urls) < max_nodes:
        cur_url = queue.pop(0)
        if cur_url in seen_urls:
            continue
        seen_urls.add(cur_url)

        payload = _http_get_json(adapter, cur_url, timeout_s)
        if not isinstance(payload, Mapping):
            continue

        # Direct STAC FeatureCollection
        if payload.get("type") == "FeatureCollection" and isinstance(payload.get("features"), list):
            for feat in payload["features"]:
                if isinstance(feat, Mapping) and _bboxes_overlap_wsen(feat.get("bbox"), query_wsen):
                    asset_spec = _extract_assets_from_stac_item(feat, cur_url)
                    if asset_spec:
                        tiles.append(asset_spec)
            continue

        # Direct STAC Item
        if payload.get("type") == "Feature" or "assets" in payload:
            if _bboxes_overlap_wsen(payload.get("bbox"), query_wsen):
                asset_spec = _extract_assets_from_stac_item(payload, cur_url)
                if asset_spec:
                    tiles.append(asset_spec)
            continue

        # STAC Catalog / Collection links
        links = payload.get("links") or []
        for lk in links:
            if not isinstance(lk, Mapping) or not lk.get("href"):
                continue
            rel = str(lk.get("rel") or "").strip().lower()
            href_abs = _resolve_href(cur_url, str(lk["href"]))
            if rel == "item":
                if _bboxes_overlap_wsen(lk.get("bbox"), query_wsen):
                    queue.append(href_abs)
            elif rel == "child":
                if _bboxes_overlap_wsen(lk.get("bbox"), query_wsen):
                    queue.append(href_abs)
            elif rel in {"items", "data"} and href_abs.lower().endswith(".ndjson"):
                ndjson_bytes = _http_get_bytes(adapter, href_abs, timeout_s)
                for line in ndjson_bytes.decode("utf-8", errors="replace").splitlines():
                    line_s = line.strip()
                    if not line_s:
                        continue
                    try:
                        item_obj = json.loads(line_s)
                    except Exception:
                        continue
                    if isinstance(item_obj, Mapping) and _bboxes_overlap_wsen(item_obj.get("bbox"), query_wsen):
                        asset_spec = _extract_assets_from_stac_item(item_obj, href_abs)
                        if asset_spec:
                            tiles.append(asset_spec)

    return tiles


def _discover_gem15_tile_assets(
    bbox_wgs84: Tuple[float, float, float, float],
    adapter: HttpAdapter,
    timeout_s: int,
) -> Tuple[List[Dict[str, str]], List[str]]:
    """Discover overlapping GEM-15 v1.1 COG asset dictionaries via STAC catalog, items.ndjson, or cell paths."""
    south, west, north, east = bbox_wgs84
    query_wsen = (west, south, east, north)
    discovery_notes: List[str] = []

    # 1. Try root STAC catalog.json
    try:
        tiles = _walk_stac_catalog_for_tiles(GEM15_STAC_CATALOG_URL, query_wsen, adapter, timeout_s)
        if tiles:
            return tiles, discovery_notes
    except Exception as exc:
        discovery_notes.append(f"STAC catalog ({GEM15_STAC_CATALOG_URL}): {exc}")

    # 2. Try root stac/items.ndjson
    try:
        ndjson_bytes = _http_get_bytes(adapter, GEM15_STAC_ITEMS_URL, timeout_s)
        tiles_nd: List[Dict[str, str]] = []
        for line in ndjson_bytes.decode("utf-8", errors="replace").splitlines():
            line_s = line.strip()
            if not line_s:
                continue
            try:
                item_obj = json.loads(line_s)
            except Exception:
                continue
            if isinstance(item_obj, Mapping) and _bboxes_overlap_wsen(item_obj.get("bbox"), query_wsen):
                asset_spec = _extract_assets_from_stac_item(item_obj, GEM15_STAC_ITEMS_URL)
                if asset_spec:
                    tiles_nd.append(asset_spec)
        if tiles_nd:
            return tiles_nd, discovery_notes
    except Exception as exc:
        discovery_notes.append(f"STAC items.ndjson ({GEM15_STAC_ITEMS_URL}): {exc}")

    # 3. Deterministic 1-degree cell STAC item or direct COG mosaic paths
    cells = _candidate_1deg_cells(bbox_wgs84)
    tiles_cell: List[Dict[str, str]] = []
    for block_id, cell_id in cells:
        item_url = f"{GEM15_BASE_URL}stac/gem-15/{block_id}/{cell_id}/{cell_id}.json"
        try:
            item_obj = _http_get_json(adapter, item_url, timeout_s)
            if isinstance(item_obj, Mapping):
                asset_spec = _extract_assets_from_stac_item(item_obj, item_url)
                if asset_spec:
                    tiles_cell.append(asset_spec)
                    continue
        except Exception as exc:
            discovery_notes.append(f"Cell STAC ({item_url}): {exc}")

        dtm_fallback = f"{GEM15_BASE_URL}{block_id}/{cell_id}/dtm/zall/mosaic.tif"
        dsm_fallback = f"{GEM15_BASE_URL}{block_id}/{cell_id}/dsm/zall/mosaic.tif"
        tiles_cell.append({"dtm": dtm_fallback, "dsm": dsm_fallback})

    return tiles_cell, discovery_notes


def _band_index_by_name(src: Any, candidate_names: Sequence[str]) -> Optional[int]:
    """Locate 1-based band index from rasterio descriptions or band tags."""
    descs = list(getattr(src, "descriptions", None) or [])
    targets = {c.lower() for c in candidate_names}
    for idx in range(1, int(src.count) + 1):
        desc = str(descs[idx - 1] or "").strip().lower() if idx - 1 < len(descs) else ""
        if desc in targets:
            return idx
        try:
            btags = {str(k).lower(): str(v).lower() for k, v in (src.tags(idx) or {}).items()}
        except Exception:
            btags = {}
        for tk in ("name", "band_name", "description", "layer"):
            if btags.get(tk) in targets:
                return idx
    return None


def _read_window_arrays_from_src(
    src: Any,
    bbox_wgs84: Tuple[float, float, float, float],
    role: str,
) -> Tuple[Dict[str, np.ndarray], Any, Any, Optional[float]]:
    """Window-read requested GEM-15 bands for bbox_wgs84 from an open rasterio dataset."""
    from rasterio.warp import transform_bounds as rio_transform_bounds  # type: ignore
    from rasterio.windows import Window, from_bounds as rio_window_from_bounds  # type: ignore

    south, west, north, east = bbox_wgs84
    if src.crs is not None:
        rl, rb, rr, rt = rio_transform_bounds("EPSG:4326", src.crs, west, south, east, north, densify_pts=21)
    else:
        rl, rb, rr, rt = west, south, east, north

    b = src.bounds
    cl_l = max(float(b.left), float(rl))
    cl_b = max(float(b.bottom), float(rb))
    cl_r = min(float(b.right), float(rr))
    cl_t = min(float(b.top), float(rt))
    if cl_l >= cl_r or cl_b >= cl_t:
        raise ValueError("GEM-15 raster tile does not overlap requested bounding box.")

    raw_win = rio_window_from_bounds(cl_l, cl_b, cl_r, cl_t, transform=src.transform)
    c0 = max(0, int(math.floor(raw_win.col_off)) - 1)
    r0 = max(0, int(math.floor(raw_win.row_off)) - 1)
    c1 = min(int(src.width), int(math.ceil(raw_win.col_off + raw_win.width)) + 1)
    r1 = min(int(src.height), int(math.ceil(raw_win.row_off + raw_win.height)) + 1)
    win = Window(c0, r0, max(1, c1 - c0), max(1, r1 - r0))
    win_tf = src.window_transform(win)
    nodata = float(src.nodata) if src.nodata is not None else None

    def _read_band(band_idx: int) -> np.ndarray:
        arr = src.read(band_idx, window=win).astype(np.float32)
        if nodata is not None and math.isfinite(nodata):
            arr = np.where(np.isclose(arr, nodata, rtol=1e-6, atol=1e-6), np.nan, arr)
        return arr

    out: Dict[str, np.ndarray] = {}
    if role == "dtm":
        dtm_idx = _band_index_by_name(src, ("dtm", "bare_earth", "dem")) or 1
        out["dtm"] = _read_band(dtm_idx)
    elif role == "dsm":
        dsm_idx = _band_index_by_name(src, ("dsm", "surface")) or 1
        p95_idx = _band_index_by_name(src, ("dsm_percentile_95", "dsm_p95", "p95"))
        if p95_idx is None:
            if int(src.count) >= 4:
                p95_idx = 4
            elif int(src.count) == 2:
                p95_idx = 2
        dsm_arr = _read_band(dsm_idx)
        out["dsm"] = dsm_arr
        out["dsm_percentile_95"] = _read_band(p95_idx) if p95_idx is not None else dsm_arr.copy()
    elif role == "dsm_percentile_95":
        p95_idx = _band_index_by_name(src, ("dsm_percentile_95", "dsm_p95", "p95")) or 1
        out["dsm_percentile_95"] = _read_band(p95_idx)
    else:  # combined multi-band COG
        dtm_idx = _band_index_by_name(src, ("dtm", "bare_earth", "dem"))
        dsm_idx = _band_index_by_name(src, ("dsm", "surface"))
        p95_idx = _band_index_by_name(src, ("dsm_percentile_95", "dsm_p95", "p95"))
        if dtm_idx is None:
            dtm_idx = 1
        if dsm_idx is None:
            dsm_idx = 2 if int(src.count) >= 2 else 1
        if p95_idx is None:
            if int(src.count) >= 3 and _band_index_by_name(src, ("dtm", "bare_earth", "dem")) is None:
                p95_idx = 3
            elif int(src.count) >= 5:
                p95_idx = 5
            else:
                p95_idx = dsm_idx
        out["dtm"] = _read_band(dtm_idx)
        out["dsm"] = _read_band(dsm_idx)
        out["dsm_percentile_95"] = _read_band(p95_idx)

    return out, win_tf, src.crs, nodata


def _read_cog_window(
    url: str,
    bbox_wgs84: Tuple[float, float, float, float],
    role: str,
    adapter: HttpAdapter,
    prefer_vsicurl: bool,
    timeout_s: int,
) -> Tuple[Dict[str, np.ndarray], Any, Any, Optional[float]]:
    """Read windowed GEM-15 bands via /vsicurl/ (live) or HttpAdapter + MemoryFile."""
    import rasterio  # type: ignore
    from rasterio.io import MemoryFile  # type: ignore

    if prefer_vsicurl:
        try:
            env_opts = {
                "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
                "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff",
                "AWS_NO_SIGN_REQUEST": "YES",
            }
            with rasterio.Env(**env_opts):
                with rasterio.open(f"/vsicurl/{url}") as src:
                    return _read_window_arrays_from_src(src, bbox_wgs84, role)
        except Exception:
            pass

    raw_bytes = _http_get_bytes(adapter, url, timeout_s)
    with MemoryFile(raw_bytes) as memfile:
        with memfile.open() as src:
            return _read_window_arrays_from_src(src, bbox_wgs84, role)


def _fetch_via_earth_engine(
    bbox_wgs84: Tuple[float, float, float, float],
    target_epsg: str,
    adapter: HttpAdapter,
    ee_project: Optional[str],
    timeout_s: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Any]:
    """Optional Google Earth Engine fallback/accelerator via getDownloadURL."""
    import ee  # type: ignore
    from rasterio.io import MemoryFile  # type: ignore

    init_kwargs: Dict[str, Any] = {}
    if ee_project and str(ee_project).strip():
        init_kwargs["project"] = str(ee_project).strip()
    try:
        ee.Initialize(**init_kwargs)
    except TypeError:
        ee.Initialize()

    south, west, north, east = bbox_wgs84
    region = ee.Geometry.Rectangle([west, south, east, north])
    try:
        img = ee.ImageCollection(GEM15_EE_ASSET_ID).filterBounds(region).mosaic()
    except Exception:
        img = ee.Image(GEM15_EE_ASSET_ID)
    img_sel = img.select(["dtm", "dsm", "dsm_percentile_95"])
    dl_url = img_sel.getDownloadURL({
        "region": region,
        "scale": GEM15_RESOLUTION_M,
        "crs": target_epsg,
        "format": "GEO_TIFF",
    })
    raw_bytes = _http_get_bytes(adapter, str(dl_url), timeout_s)
    with MemoryFile(raw_bytes) as memfile:
        with memfile.open() as src:
            bands, win_tf, _, _ = _read_window_arrays_from_src(src, bbox_wgs84, role="combined")
            return bands["dtm"], bands["dsm"], bands["dsm_percentile_95"], win_tf


def _reproject_and_mosaic_tiles(
    tile_observations: List[Tuple[Dict[str, np.ndarray], Any, Any]],
    bbox_wgs84: Tuple[float, float, float, float],
    target_epsg: str,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Any]:
    """Reproject and mosaic windowed tile arrays onto a single 15 m target_epsg grid."""
    import rasterio  # type: ignore
    from rasterio.enums import Resampling  # type: ignore
    from rasterio.transform import from_origin  # type: ignore
    from rasterio.warp import reproject as rio_reproject, transform_bounds as rio_transform_bounds  # type: ignore

    t_crs = rasterio.crs.CRS.from_string(target_epsg)
    if len(tile_observations) == 1:
        b_map, tf0, crs0 = tile_observations[0]
        if crs0 is not None and crs0 == t_crs:
            return b_map["dtm"], b_map["dsm"], b_map["dsm_percentile_95"], tf0

    south, west, north, east = bbox_wgs84
    min_x, min_y, max_x, max_y = rio_transform_bounds("EPSG:4326", t_crs, west, south, east, north, densify_pts=21)
    width = max(1, int(math.ceil((max_x - min_x) / GEM15_RESOLUTION_M)))
    height = max(1, int(math.ceil((max_y - min_y) / GEM15_RESOLUTION_M)))
    dst_tf = from_origin(min_x, max_y, GEM15_RESOLUTION_M, GEM15_RESOLUTION_M)

    out_bands: Dict[str, np.ndarray] = {}
    for bname in ("dtm", "dsm", "dsm_percentile_95"):
        dst_arr = np.full((height, width), np.nan, dtype=np.float32)
        for b_map, src_tf, src_crs in tile_observations:
            tmp_arr = np.full((height, width), np.nan, dtype=np.float32)
            rio_reproject(
                source=b_map[bname],
                destination=tmp_arr,
                src_transform=src_tf,
                src_crs=src_crs if src_crs is not None else t_crs,
                dst_transform=dst_tf,
                dst_crs=t_crs,
                resampling=Resampling.bilinear,
                src_nodata=np.nan,
                dst_nodata=np.nan,
            )
            fill_mask = np.isnan(dst_arr) & np.isfinite(tmp_arr)
            dst_arr[fill_mask] = tmp_arr[fill_mask]
        out_bands[bname] = dst_arr

    return out_bands["dtm"], out_bands["dsm"], out_bands["dsm_percentile_95"], dst_tf


def _write_geotiff_bands(
    out_path: Path,
    arrays: Sequence[np.ndarray],
    descriptions: Sequence[str],
    transform: Any,
    target_epsg: str,
) -> Path:
    """Write a projected float32 GeoTIFF with explicit band descriptions."""
    import rasterio  # type: ignore

    h, w = arrays[0].shape
    profile = {
        "driver": "GTiff",
        "height": int(h),
        "width": int(w),
        "count": len(arrays),
        "dtype": "float32",
        "crs": target_epsg,
        "transform": transform,
        "nodata": float("nan"),
        "compress": "deflate",
    }
    if h >= 16 and w >= 16:
        profile.update({"tiled": True, "blockxsize": 16, "blockysize": 16})

    tmp_path = out_path.with_suffix(".tif.tmp")
    with rasterio.open(tmp_path, "w", **profile) as dst:
        for idx, (arr, desc) in enumerate(zip(arrays, descriptions), start=1):
            dst.write(arr.astype(np.float32), idx)
            dst.set_band_description(idx, desc)
    tmp_path.replace(out_path)
    return out_path


def _sanitize_project_slug(project_slug: Optional[str]) -> str:
    """Normalize an optional project slug into a clean filename prefix."""
    raw = str(project_slug or "").strip().lower()
    if not raw:
        return ""
    return re.sub(r"[^a-z0-9_-]+", "_", raw).strip("_")


def _gem15_filenames(project_slug: Optional[str]) -> Tuple[str, str, str]:
    """Return human-readable (dtm_filename, dsm_filename, meta_filename) for persistent storage."""
    slug = _sanitize_project_slug(project_slug)
    prefix = f"{slug}_" if slug else ""
    return (
        f"{prefix}gem15_v1_1_dtm.tif",
        f"{prefix}gem15_v1_1_dsm.tif",
        f"{prefix}gem15_v1_1_meta.json",
    )


def _build_corridor_mask(
    shape: Tuple[int, int],
    grid_transform: Any,
    corridor_points_utm: Sequence[Tuple[float, float]],
    buffer_m: float = 50.0,
) -> np.ndarray:
    """Build a boolean raster mask covering pixels within `buffer_m` of projected corridor points."""
    h, w = int(shape[0]), int(shape[1])
    mask = np.zeros((h, w), dtype=bool)
    if h <= 0 or w <= 0 or grid_transform is None or not corridor_points_utm:
        return mask

    inv_tf = ~grid_transform
    px_w = max(abs(float(grid_transform.a)), 1e-6)
    px_h = max(abs(float(grid_transform.e)), 1e-6)
    rad_r = max(0, int(math.ceil(float(buffer_m) / px_h)))
    rad_c = max(0, int(math.ceil(float(buffer_m) / px_w)))
    offsets = [
        (dr, dc)
        for dr in range(-rad_r, rad_r + 1)
        for dc in range(-rad_c, rad_c + 1)
        if (dr * px_h) ** 2 + (dc * px_w) ** 2 <= float(buffer_m) ** 2
    ]
    if not offsets:
        offsets = [(0, 0)]

    for pt in corridor_points_utm:
        if len(pt) < 2:
            continue
        x_val, y_val = float(pt[0]), float(pt[1])
        if not (math.isfinite(x_val) and math.isfinite(y_val)):
            continue
        col_f, row_f = inv_tf @ (x_val, y_val)
        r0 = int(round(row_f))
        c0 = int(round(col_f))
        for dr, dc in offsets:
            rr = r0 + dr
            cc = c0 + dc
            if 0 <= rr < h and 0 <= cc < w:
                mask[rr, cc] = True
    return mask


def _compute_ndsm_and_stats(
    dtm_arr: np.ndarray,
    dsm_arr: np.ndarray,
    p95_arr: np.ndarray,
    grid_transform: Optional[Any] = None,
    corridor_points_utm: Optional[Sequence[Tuple[float, float]]] = None,
    corridor_buffer_m: float = 50.0,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Compute clamped nDSM arrays and building-height engineering statistics."""
    valid_mask = np.isfinite(dtm_arr) & np.isfinite(p95_arr)
    if not np.any(valid_mask):
        raise ValueError("GEM-15 v1.1 tiles contained zero finite DTM/DSM pixels inside the requested bounding box.")

    ndsm_p95 = np.where(valid_mask, np.maximum(p95_arr - dtm_arr, 0.0), np.nan).astype(np.float32)
    dsm_finite = np.where(np.isfinite(dsm_arr), dsm_arr, p95_arr)
    ndsm_mean = np.where(valid_mask, np.maximum(dsm_finite - dtm_arr, 0.0), np.nan).astype(np.float32)

    valid_ndsm_p95 = ndsm_p95[valid_mask]
    valid_ndsm_mean = ndsm_mean[valid_mask]
    valid_p95 = p95_arr[valid_mask]

    max_building_height_m = round(float(np.max(valid_ndsm_p95)), 3)
    p95_building_height_m = round(float(np.percentile(valid_ndsm_p95, 95)), 3)
    mean_building_height_m = round(float(np.mean(valid_ndsm_mean)), 3)
    max_mean_ndsm_m = round(float(np.max(valid_ndsm_mean)), 3)
    max_roof_elevation_m = round(float(np.max(valid_p95)), 3)

    corridor_p95_building_height_m: Optional[float] = None
    corridor_max_building_height_m: Optional[float] = None
    corridor_mean_building_height_m: Optional[float] = None
    corridor_max_roof_elevation_m: Optional[float] = None
    corridor_pixel_count = 0

    if corridor_points_utm and grid_transform is not None:
        c_mask = _build_corridor_mask(
            ndsm_p95.shape,
            grid_transform,
            corridor_points_utm,
            buffer_m=corridor_buffer_m,
        )
        corridor_valid = valid_mask & c_mask
        corridor_pixel_count = int(np.sum(corridor_valid))
        if corridor_pixel_count > 0:
            c_p95_vals = ndsm_p95[corridor_valid]
            c_mean_vals = ndsm_mean[corridor_valid]
            c_roof_vals = p95_arr[corridor_valid]
            corridor_p95_building_height_m = round(float(np.percentile(c_p95_vals, 95)), 3)
            corridor_max_building_height_m = round(float(np.max(c_p95_vals)), 3)
            corridor_mean_building_height_m = round(float(np.mean(c_mean_vals)), 3)
            corridor_max_roof_elevation_m = round(float(np.max(c_roof_vals)), 3)

    if corridor_p95_building_height_m is not None:
        advisory_building_height_m = corridor_p95_building_height_m
        p_min_basis = "corridor_p95_plus_5m"
    else:
        advisory_building_height_m = p95_building_height_m
        p_min_basis = "tile_p95_plus_5m"
    suggested_p_min_m = round(advisory_building_height_m + GEM15_ROOF_PRESSURE_MARGIN_M, 3)

    return ndsm_p95, ndsm_mean, {
        "max_building_height_m": max_building_height_m,
        "p95_building_height_m": p95_building_height_m,
        "mean_building_height_m": mean_building_height_m,
        "max_mean_ndsm_m": max_mean_ndsm_m,
        "max_roof_elevation_m": max_roof_elevation_m,
        "corridor_p95_building_height_m": corridor_p95_building_height_m,
        "corridor_max_building_height_m": corridor_max_building_height_m,
        "corridor_mean_building_height_m": corridor_mean_building_height_m,
        "corridor_max_roof_elevation_m": corridor_max_roof_elevation_m,
        "corridor_pixel_count": corridor_pixel_count,
        "advisory_building_height_m": advisory_building_height_m,
        "p_min_basis": p_min_basis,
        "suggested_p_min_m": suggested_p_min_m,
        "valid_pixel_count": int(np.sum(valid_mask)),
    }


def _try_load_cached_gem15(
    persistent_dir: Optional[Union[Path, str]],
    bbox_wgs84: Tuple[float, float, float, float],
    target_epsg: str,
    project_slug: Optional[str],
    corridor_points_utm: Optional[Sequence[Tuple[float, float]]] = None,
    corridor_buffer_m: float = 50.0,
) -> Optional[Dict[str, Any]]:
    """Return cached GEM-15 result from persistent_dir when matching DTM/DSM rasters cover bbox_wgs84."""
    if persistent_dir is None:
        return None
    pdir = Path(persistent_dir)
    if not pdir.exists() or not pdir.is_dir():
        return None

    import rasterio  # type: ignore
    from rasterio.warp import transform_bounds as rio_transform_bounds  # type: ignore

    south, west, north, east = bbox_wgs84
    t_crs = rasterio.crs.CRS.from_string(target_epsg)
    req_l, req_b, req_r, req_t = rio_transform_bounds("EPSG:4326", t_crs, west, south, east, north, densify_pts=21)

    dtm_pref, dsm_pref, meta_pref = _gem15_filenames(project_slug)
    candidates: List[Tuple[Path, Path, Path]] = [(pdir / dtm_pref, pdir / dsm_pref, pdir / meta_pref)]
    for cand_dtm in sorted(pdir.glob("*gem15_v1_1_dtm.tif")):
        stem_prefix = cand_dtm.name[: -len("gem15_v1_1_dtm.tif")]
        cand_dsm = pdir / f"{stem_prefix}gem15_v1_1_dsm.tif"
        cand_meta = pdir / f"{stem_prefix}gem15_v1_1_meta.json"
        if (cand_dtm, cand_dsm, cand_meta) not in candidates:
            candidates.append((cand_dtm, cand_dsm, cand_meta))

    for dtm_p, dsm_p, meta_p in candidates:
        if not (dtm_p.exists() and dtm_p.is_file() and dtm_p.stat().st_size > 0):
            continue
        if not (dsm_p.exists() and dsm_p.is_file() and dsm_p.stat().st_size > 0):
            continue

        meta_obj: Dict[str, Any] = {}
        if meta_p.exists() and meta_p.is_file():
            try:
                loaded_m = json.loads(meta_p.read_text(encoding="utf-8"))
                if isinstance(loaded_m, dict):
                    meta_obj = loaded_m
            except Exception:
                meta_obj = {}

        try:
            with rasterio.open(dtm_p) as src_dtm, rasterio.open(dsm_p) as src_dsm:
                if src_dtm.crs is None or src_dtm.crs != t_crs:
                    continue
                if src_dsm.crs is None or src_dsm.crs != t_crs:
                    continue
                b = src_dtm.bounds
                tol_m = max(GEM15_RESOLUTION_M, 1.0)
                raster_covers = (
                    float(b.left) <= req_l + tol_m
                    and float(b.bottom) <= req_b + tol_m
                    and float(b.right) >= req_r - tol_m
                    and float(b.top) >= req_t - tol_m
                )
                meta_bb = meta_obj.get("bbox_wgs84")
                meta_covers = False
                if (
                    isinstance(meta_bb, (list, tuple))
                    and len(meta_bb) == 4
                    and str(meta_obj.get("epsg") or "").upper() == target_epsg
                ):
                    ms, mw, mn, me = [float(v) for v in meta_bb]
                    meta_covers = (ms <= south + 1e-5 and mw <= west + 1e-5 and mn >= north - 1e-5 and me >= east - 1e-5)
                if not (raster_covers or meta_covers):
                    continue

                dtm_bands, dtm_win_tf, _, _ = _read_window_arrays_from_src(src_dtm, bbox_wgs84, role="dtm")
                dsm_bands, _, _, _ = _read_window_arrays_from_src(src_dsm, bbox_wgs84, role="dsm")
                dtm_w = dtm_bands["dtm"]
                dsm_w = dsm_bands["dsm"]
                p95_w = dsm_bands["dsm_percentile_95"]
                if dsm_w.shape != dtm_w.shape:
                    min_h = min(dtm_w.shape[0], dsm_w.shape[0])
                    min_w = min(dtm_w.shape[1], dsm_w.shape[1])
                    dtm_w = dtm_w[:min_h, :min_w]
                    dsm_w = dsm_w[:min_h, :min_w]
                    p95_w = p95_w[:min_h, :min_w]
                _, _, stats = _compute_ndsm_and_stats(
                    dtm_w,
                    dsm_w,
                    p95_w,
                    grid_transform=dtm_win_tf,
                    corridor_points_utm=corridor_points_utm,
                    corridor_buffer_m=corridor_buffer_m,
                )
        except Exception:
            continue

        ts = _utc_now_iso()
        saved_dir_str = str(pdir.resolve())
        dtm_abs = str(dtm_p.resolve())
        dsm_abs = str(dsm_p.resolve())
        meta_abs = str(meta_p.resolve()) if meta_p.exists() else None
        provenance: Dict[str, Any] = {
            "source": GEM15_SOURCE_NAME,
            "dataset": GEM15_DISPLAY_LABEL,
            "dataset_key": GEM15_DATASET_KEY,
            "attribution": GEM15_ATTRIBUTION,
            "access_mode": "local_persistent_cache",
            "cache_hit": True,
            "saved_dir": saved_dir_str,
            "meta_json_path": meta_abs,
            "project_slug": _sanitize_project_slug(project_slug) or meta_obj.get("project_slug"),
            "epsg": target_epsg,
            "resolution_m": GEM15_RESOLUTION_M,
            "vertical_datum": GEM15_VERTICAL_DATUM,
            "sigma_dem_m": GEM15_SIGMA_DEM_M,
            "dem_vertical_uncertainty_m": GEM15_SIGMA_DEM_M,
            "vertical_uncertainty_m": GEM15_SIGMA_DEM_M,
            "uncertainty_basis": "GEM-15 v1.1 LiDAR bare-earth DTM validation",
            "ground_elevation_band": "dtm",
            "dtm_geotiff_path": dtm_abs,
            "dsm_geotiff_path": dsm_abs,
            **stats,
            "timestamp_utc": ts,
        }
        return {
            "dtm_geotiff_path": dtm_abs,
            "dsm_geotiff_path": dsm_abs,
            "meta_json_path": meta_abs,
            "saved_dir": saved_dir_str,
            "cache_hit": True,
            "attribution": GEM15_ATTRIBUTION,
            "epsg": target_epsg,
            "bbox_wgs84": [south, west, north, east],
            "access_mode": "local_persistent_cache",
            "sigma_dem_m": GEM15_SIGMA_DEM_M,
            "max_building_height_m": stats["max_building_height_m"],
            "p95_building_height_m": stats["p95_building_height_m"],
            "mean_building_height_m": stats["mean_building_height_m"],
            "max_mean_ndsm_m": stats["max_mean_ndsm_m"],
            "max_roof_elevation_m": stats["max_roof_elevation_m"],
            "corridor_p95_building_height_m": stats["corridor_p95_building_height_m"],
            "corridor_pixel_count": stats["corridor_pixel_count"],
            "advisory_building_height_m": stats["advisory_building_height_m"],
            "p_min_basis": stats["p_min_basis"],
            "suggested_p_min_m": stats["suggested_p_min_m"],
            "provenance": provenance,
        }

    return None


def fetch_gem15_dtm_and_dsm(
    bbox_wgs84: Sequence[float],
    out_dir: Union[Path, str],
    crs_epsg: Union[int, str] = 32633,
    http_adapter: Optional[HttpAdapter] = None,
    use_ee: bool = False,
    ee_project: Optional[str] = None,
    persistent_dir: Optional[Union[Path, str]] = None,
    project_slug: Optional[str] = None,
    timeout_s: int = 35,
    corridor_points_utm: Optional[Sequence[Tuple[float, float]]] = None,
    corridor_buffer_m: float = 50.0,
) -> Dict[str, Any]:
    """Acquire GEM-15 v1.1 bare-earth DTM and surface DSM, compute nDSM building heights, and save GeoTIFFs.

    Supports:
      a) Cache-first offline reuse from `persistent_dir` when matching local DTM/DSM GeoTIFFs cover `bbox_wgs84`.
      b) Zero-auth GCS COG / STAC tile access from
         `https://storage.googleapis.com/climate-and-sustainability/gem-15_v1.1.0/`
         via `HttpAdapter` + `rasterio` windowed reads.
      c) Optional `earthengine-api` (`projects/climate-and-sustainability/assets/gem-15_v1_1`)
         via `getDownloadURL` when `use_ee=True` and `ee` is installed and initialized.
    """
    south, west, north, east = _validate_bbox_wgs84(bbox_wgs84)
    target_epsg = _normalize_target_epsg(crs_epsg)

    cached_hit = _try_load_cached_gem15(
        persistent_dir=persistent_dir,
        bbox_wgs84=(south, west, north, east),
        target_epsg=target_epsg,
        project_slug=project_slug,
        corridor_points_utm=corridor_points_utm,
        corridor_buffer_m=corridor_buffer_m,
    )
    if cached_hit is not None:
        return cached_hit

    save_root = Path(persistent_dir).resolve() if persistent_dir is not None else Path(out_dir).resolve()
    save_root.mkdir(parents=True, exist_ok=True)
    dtm_fname, dsm_fname, meta_fname = _gem15_filenames(project_slug)
    clean_slug = _sanitize_project_slug(project_slug)

    prefer_vsicurl = http_adapter is None
    adapter = resolve_http_adapter(http_adapter)
    ts = _utc_now_iso()

    access_mode = "gcs_stac_cog"
    ee_fallback_reason: Optional[str] = None
    tile_assets_used: List[Dict[str, str]] = []
    discovery_notes: List[str] = []

    dtm_arr: Optional[np.ndarray] = None
    dsm_arr: Optional[np.ndarray] = None
    p95_arr: Optional[np.ndarray] = None
    grid_tf: Any = None

    if use_ee:
        try:
            dtm_arr, dsm_arr, p95_arr, grid_tf = _fetch_via_earth_engine(
                bbox_wgs84=(south, west, north, east),
                target_epsg=target_epsg,
                adapter=adapter,
                ee_project=ee_project,
                timeout_s=timeout_s,
            )
            access_mode = "earth_engine"
        except Exception as exc:
            ee_fallback_reason = str(exc)

    if dtm_arr is None or dsm_arr is None or p95_arr is None:
        tiles, discovery_notes = _discover_gem15_tile_assets(
            bbox_wgs84=(south, west, north, east),
            adapter=adapter,
            timeout_s=timeout_s,
        )
        tile_observations: List[Tuple[Dict[str, np.ndarray], Any, Any]] = []
        tile_errors: List[str] = []

        for spec in tiles:
            try:
                if "combined" in spec:
                    b_map, tf_w, crs_w, _ = _read_cog_window(
                        spec["combined"],
                        (south, west, north, east),
                        role="combined",
                        adapter=adapter,
                        prefer_vsicurl=prefer_vsicurl,
                        timeout_s=timeout_s,
                    )
                    tile_observations.append((b_map, tf_w, crs_w))
                    tile_assets_used.append(spec)
                else:
                    dtm_map, tf_dtm, crs_dtm, _ = _read_cog_window(
                        spec["dtm"],
                        (south, west, north, east),
                        role="dtm",
                        adapter=adapter,
                        prefer_vsicurl=prefer_vsicurl,
                        timeout_s=timeout_s,
                    )
                    dsm_map, tf_dsm, crs_dsm, _ = _read_cog_window(
                        spec["dsm"],
                        (south, west, north, east),
                        role="dsm",
                        adapter=adapter,
                        prefer_vsicurl=prefer_vsicurl,
                        timeout_s=timeout_s,
                    )
                    if "dsm_percentile_95" in spec and spec["dsm_percentile_95"] != spec["dsm"]:
                        p95_map, tf_p95, crs_p95, _ = _read_cog_window(
                            spec["dsm_percentile_95"],
                            (south, west, north, east),
                            role="dsm_percentile_95",
                            adapter=adapter,
                            prefer_vsicurl=prefer_vsicurl,
                            timeout_s=timeout_s,
                        )
                        p95_band = p95_map["dsm_percentile_95"]
                        if p95_band.shape != dtm_map["dtm"].shape:
                            _, _, p95_band, _ = _reproject_and_mosaic_tiles(
                                [({"dtm": p95_band, "dsm": p95_band, "dsm_percentile_95": p95_band}, tf_p95, crs_p95)],
                                (south, west, north, east),
                                target_epsg,
                            )
                    else:
                        p95_band = dsm_map["dsm_percentile_95"]

                    dsm_band = dsm_map["dsm"]
                    if dsm_band.shape != dtm_map["dtm"].shape or tf_dsm != tf_dtm:
                        # Align DSM onto the DTM window grid
                        import rasterio  # type: ignore
                        from rasterio.enums import Resampling  # type: ignore
                        from rasterio.warp import reproject as rio_reproject  # type: ignore

                        aligned_dsm = np.full(dtm_map["dtm"].shape, np.nan, dtype=np.float32)
                        aligned_p95 = np.full(dtm_map["dtm"].shape, np.nan, dtype=np.float32)
                        rio_reproject(
                            source=dsm_band,
                            destination=aligned_dsm,
                            src_transform=tf_dsm,
                            src_crs=crs_dsm if crs_dsm is not None else target_epsg,
                            dst_transform=tf_dtm,
                            dst_crs=crs_dtm if crs_dtm is not None else target_epsg,
                            resampling=Resampling.bilinear,
                            src_nodata=np.nan,
                            dst_nodata=np.nan,
                        )
                        rio_reproject(
                            source=p95_band,
                            destination=aligned_p95,
                            src_transform=tf_dsm,
                            src_crs=crs_dsm if crs_dsm is not None else target_epsg,
                            dst_transform=tf_dtm,
                            dst_crs=crs_dtm if crs_dtm is not None else target_epsg,
                            resampling=Resampling.bilinear,
                            src_nodata=np.nan,
                            dst_nodata=np.nan,
                        )
                        dsm_band = aligned_dsm
                        p95_band = aligned_p95

                    tile_observations.append(
                        (
                            {
                                "dtm": dtm_map["dtm"],
                                "dsm": dsm_band,
                                "dsm_percentile_95": p95_band,
                            },
                            tf_dtm,
                            crs_dtm,
                        )
                    )
                    tile_assets_used.append(spec)
            except Exception as exc:
                tile_errors.append(f"{spec}: {exc}")

        if not tile_observations:
            detail = " | ".join(discovery_notes + tile_errors)
            raise RuntimeError(
                f"GEM-15 v1.1 acquisition failed for bbox ({south}, {west}, {north}, {east}): {detail}"
            )

        dtm_arr, dsm_arr, p95_arr, grid_tf = _reproject_and_mosaic_tiles(
            tile_observations,
            bbox_wgs84=(south, west, north, east),
            target_epsg=target_epsg,
        )

    ndsm_p95, ndsm_mean, stats = _compute_ndsm_and_stats(
        dtm_arr,
        dsm_arr,
        p95_arr,
        grid_transform=grid_tf,
        corridor_points_utm=corridor_points_utm,
        corridor_buffer_m=corridor_buffer_m,
    )
    max_building_height_m = stats["max_building_height_m"]
    p95_building_height_m = stats["p95_building_height_m"]
    mean_building_height_m = stats["mean_building_height_m"]
    max_mean_ndsm_m = stats["max_mean_ndsm_m"]
    max_roof_elevation_m = stats["max_roof_elevation_m"]
    corridor_p95_building_height_m = stats["corridor_p95_building_height_m"]
    corridor_pixel_count = stats["corridor_pixel_count"]
    advisory_building_height_m = stats["advisory_building_height_m"]
    p_min_basis = stats["p_min_basis"]
    suggested_p_min_m = stats["suggested_p_min_m"]

    dtm_path = _write_geotiff_bands(
        save_root / dtm_fname,
        [dtm_arr],
        ["dtm"],
        transform=grid_tf,
        target_epsg=target_epsg,
    )
    dsm_path = _write_geotiff_bands(
        save_root / dsm_fname,
        [dsm_arr, p95_arr, ndsm_p95, ndsm_mean],
        ["dsm", "dsm_percentile_95", "ndsm_p95", "ndsm_mean"],
        transform=grid_tf,
        target_epsg=target_epsg,
    )

    dtm_abs = str(dtm_path.resolve())
    dsm_abs = str(dsm_path.resolve())
    saved_dir_str = str(save_root.resolve())
    meta_path = save_root / meta_fname
    meta_payload: Dict[str, Any] = {
        "dataset": GEM15_DISPLAY_LABEL,
        "dataset_key": GEM15_DATASET_KEY,
        "attribution": GEM15_ATTRIBUTION,
        "project_slug": clean_slug or None,
        "bbox_wgs84": [south, west, north, east],
        "epsg": target_epsg,
        "vertical_datum": GEM15_VERTICAL_DATUM,
        "resolution_m": GEM15_RESOLUTION_M,
        "sigma_dem_m": GEM15_SIGMA_DEM_M,
        "access_mode": access_mode,
        "files": {
            "dtm": dtm_path.name,
            "dsm": dsm_path.name,
            "meta": meta_path.name,
        },
        "dtm_geotiff_path": dtm_abs,
        "dsm_geotiff_path": dsm_abs,
        "max_building_height_m": max_building_height_m,
        "p95_building_height_m": p95_building_height_m,
        "mean_building_height_m": mean_building_height_m,
        "max_mean_ndsm_m": max_mean_ndsm_m,
        "max_roof_elevation_m": max_roof_elevation_m,
        "corridor_p95_building_height_m": corridor_p95_building_height_m,
        "corridor_pixel_count": corridor_pixel_count,
        "advisory_building_height_m": advisory_building_height_m,
        "p_min_basis": p_min_basis,
        "suggested_p_min_m": suggested_p_min_m,
        "valid_pixel_count": stats["valid_pixel_count"],
        "timestamp_utc": ts,
    }
    meta_path.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
    meta_abs = str(meta_path.resolve())

    provenance: Dict[str, Any] = {
        "source": GEM15_SOURCE_NAME,
        "dataset": GEM15_DISPLAY_LABEL,
        "dataset_key": GEM15_DATASET_KEY,
        "attribution": GEM15_ATTRIBUTION,
        "access_mode": access_mode,
        "cache_hit": False,
        "saved_dir": saved_dir_str,
        "meta_json_path": meta_abs,
        "project_slug": clean_slug or None,
        "stac_catalog_url": GEM15_STAC_CATALOG_URL if access_mode == "gcs_stac_cog" else None,
        "ee_asset_id": GEM15_EE_ASSET_ID if access_mode == "earth_engine" else None,
        "ee_project": (str(ee_project).strip() or None) if use_ee else None,
        "ee_fallback_reason": ee_fallback_reason,
        "tile_assets": tile_assets_used,
        "epsg": target_epsg,
        "resolution_m": GEM15_RESOLUTION_M,
        "vertical_datum": GEM15_VERTICAL_DATUM,
        "sigma_dem_m": GEM15_SIGMA_DEM_M,
        "dem_vertical_uncertainty_m": GEM15_SIGMA_DEM_M,
        "vertical_uncertainty_m": GEM15_SIGMA_DEM_M,
        "uncertainty_basis": "GEM-15 v1.1 LiDAR bare-earth DTM validation",
        "ground_elevation_band": "dtm",
        "dtm_geotiff_path": dtm_abs,
        "dsm_geotiff_path": dsm_abs,
        "max_building_height_m": max_building_height_m,
        "p95_building_height_m": p95_building_height_m,
        "mean_building_height_m": mean_building_height_m,
        "max_mean_ndsm_m": max_mean_ndsm_m,
        "max_roof_elevation_m": max_roof_elevation_m,
        "corridor_p95_building_height_m": corridor_p95_building_height_m,
        "corridor_pixel_count": corridor_pixel_count,
        "advisory_building_height_m": advisory_building_height_m,
        "p_min_basis": p_min_basis,
        "suggested_p_min_m": suggested_p_min_m,
        "valid_pixel_count": stats["valid_pixel_count"],
        "timestamp_utc": ts,
    }

    return {
        "dtm_geotiff_path": dtm_abs,
        "dsm_geotiff_path": dsm_abs,
        "meta_json_path": meta_abs,
        "saved_dir": saved_dir_str,
        "cache_hit": False,
        "attribution": GEM15_ATTRIBUTION,
        "epsg": target_epsg,
        "bbox_wgs84": [south, west, north, east],
        "access_mode": access_mode,
        "sigma_dem_m": GEM15_SIGMA_DEM_M,
        "max_building_height_m": max_building_height_m,
        "p95_building_height_m": p95_building_height_m,
        "mean_building_height_m": mean_building_height_m,
        "max_mean_ndsm_m": max_mean_ndsm_m,
        "max_roof_elevation_m": max_roof_elevation_m,
        "corridor_p95_building_height_m": corridor_p95_building_height_m,
        "corridor_pixel_count": corridor_pixel_count,
        "advisory_building_height_m": advisory_building_height_m,
        "p_min_basis": p_min_basis,
        "suggested_p_min_m": suggested_p_min_m,
        "provenance": provenance,
    }


__all__ = [
    "GEM15_ATTRIBUTION",
    "GEM15_BASE_URL",
    "GEM15_DATASET_KEY",
    "GEM15_DISPLAY_LABEL",
    "GEM15_EE_ASSET_ID",
    "GEM15_RESOLUTION_M",
    "GEM15_ROOF_PRESSURE_MARGIN_M",
    "GEM15_SIGMA_DEM_M",
    "GEM15_SOURCE_NAME",
    "GEM15_STAC_CATALOG_URL",
    "GEM15_STAC_ITEMS_URL",
    "GEM15_VERTICAL_DATUM",
    "fetch_gem15_dtm_and_dsm",
    "is_gem15_dataset",
]
