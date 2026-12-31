"""Cached GeoTIFF clipping, DEM sampling & active study UTM bbox helpers."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from spatial.crs import detect_utm_crs_from_wgs84, project_wgs84_to_epsg, validate_projected_metric_crs
from spatial.dem import (
    DEM_CLIP_BUFFER_M,
    clip_geotiff_to_bbox,
    compute_fast_file_hash,
    extract_dem_points_and_bbox,
    sample_dem_preview_points_windowed,
    sample_geotiff_with_crs_and_fallback,
)
from spatial.gis_io import load_gis_links, load_gis_nodes
from .workspace_io import WORKSPACE_RUNS_DIR


def _extract_candidate_nodes_utm(
    cfg: Dict[str, Any],
    include_sources_and_tank: bool = True,
) -> Dict[str, Tuple[float, float]]:
    """Extract candidate junction (and optional source/tank) UTM coordinates for DEM sampling or population allocation."""
    topo = cfg.get("topology", {})
    gis = topo.get("gis_synthesis") or {}
    crs_info = validate_projected_metric_crs(cfg["project"]["crs_epsg"])
    epsg_code = crs_info["epsg_code"]
    snap_tol = float(gis.get("snap_tolerance_m", 2.0))
    coords: Dict[str, Tuple[float, float]] = {}

    if include_sources_and_tank:
        for s in gis.get("sources") or []:
            sid = str(s.get("id") or "").strip()
            if sid and s.get("x") is not None and s.get("y") is not None:
                coords[sid] = (float(s["x"]), float(s["y"]))
        tk = gis.get("tank_site") or {}
        tid = str(tk.get("id") or topo.get("tank_id") or "T1").strip()
        if tid and tk.get("x") is not None and tk.get("y") is not None:
            coords[tid] = (float(tk["x"]), float(tk["y"]))

    nodes_file = gis.get("nodes_file")
    if nodes_file and Path(str(nodes_file)).exists():
        for n in load_gis_nodes(str(nodes_file), epsg_code):
            coords[str(n["id"])] = (float(n["x"]), float(n["y"]))
        return coords

    links_file = gis.get("links_file")
    if links_file and Path(str(links_file)).exists():
        raw_links = load_gis_links(str(links_file), epsg_code)
        j_seq = 1
        for lk in raw_links:
            pts = lk.get("coords") or []
            for pt in (pts[0], pts[-1]) if len(pts) >= 2 else []:
                px, py = float(pt[0]), float(pt[1])
                matched = any(math.hypot(px - nx, py - ny) <= snap_tol for nx, ny in coords.values())
                if not matched:
                    while f"J{j_seq}" in coords:
                        j_seq += 1
                    coords[f"J{j_seq}"] = (px, py)
                    j_seq += 1
    return coords


@st.cache_data(max_entries=32, show_spinner=False)
def _cached_clip_dem_to_study_bbox(
    src_tif_path: str,
    file_hash: str,
    bbox_utm_key: Tuple[float, float, float, float],
    target_epsg: str,
    out_dir_str: str,
    buffer_m: float = DEM_CLIP_BUFFER_M,
) -> Dict[str, Any]:
    """Cached windowed GeoTIFF sub-raster clipper keyed by (file_hash, bbox_utm, target_epsg)."""
    _ = file_hash
    return clip_geotiff_to_bbox(
        src_tif_path=Path(src_tif_path),
        bbox_utm=bbox_utm_key,
        target_epsg=target_epsg,
        out_dir=Path(out_dir_str),
        buffer_m=float(buffer_m),
    )


@st.cache_data(max_entries=32, show_spinner=False)
def _cached_sample_dem_elevations(
    tif_path: str,
    file_hash: str,
    bbox_utm_key: Tuple[float, float, float, float],
    target_epsg: str,
    node_coords_items: Tuple[Tuple[str, float, float], ...],
    fallback_api_dataset: Optional[str],
    hull_node_ids_sorted: Tuple[str, ...],
) -> Dict[str, Any]:
    """Cached windowed DEM elevation sampler keyed by (file_hash, bbox_utm, node coordinates)."""
    _ = (file_hash, bbox_utm_key)
    coords_dict = {nid: (float(x), float(y)) for nid, x, y in node_coords_items}
    return sample_geotiff_with_crs_and_fallback(
        tif_path=Path(tif_path),
        node_coords_utm=coords_dict,
        target_epsg=target_epsg,
        fallback_api_dataset=fallback_api_dataset,
        hull_node_ids=set(hull_node_ids_sorted),
    )


@st.cache_data(max_entries=32, show_spinner=False)
def _cached_dem_preview_data(
    dem_path_str: str,
    file_hash: str,
    bbox_utm_key: Optional[Tuple[float, float, float, float]],
    crs_epsg: str,
) -> Tuple[List[Dict[str, Any]], Optional[Tuple[float, float, float, float]]]:
    """Cached lightweight DEM preview points & UTM bounds keyed by (file_hash, bbox_utm, crs_epsg)."""
    _ = file_hash
    dp = Path(dem_path_str)
    if not dp.exists():
        return [], None
    suf = dp.suffix.lower()
    if suf == ".csv":
        dem_pts: List[Dict[str, Any]] = []
        xs_c: List[float] = []
        ys_c: List[float] = []
        try:
            dem_df_tmp = pd.read_csv(dp)
            col_l = {c.strip().lower(): c for c in dem_df_tmp.columns}
            idc = col_l.get("id") or col_l.get("node_id")
            xc = col_l.get("x") or col_l.get("easting")
            yc = col_l.get("y") or col_l.get("northing")
            zc = col_l.get("z") or col_l.get("elev") or col_l.get("elevation_m")
            if xc and yc and zc:
                for idx_r, r_d in dem_df_tmp.head(400).iterrows():
                    if pd.notna(r_d[xc]) and pd.notna(r_d[yc]) and pd.notna(r_d[zc]):
                        xv, yv, zv = float(r_d[xc]), float(r_d[yc]), float(r_d[zc])
                        pt_id = str(r_d[idc]).strip() if (idc and pd.notna(r_d[idc])) else f"DEM_{idx_r + 1}"
                        dem_pts.append({"id": pt_id, "x": xv, "y": yv, "elev_m": zv})
                        xs_c.append(xv)
                        ys_c.append(yv)
        except Exception:
            return [], None
        bb_c = (min(xs_c), min(ys_c), max(xs_c), max(ys_c)) if (xs_c and ys_c) else None
        return dem_pts, bb_c
    if suf in {".tif", ".tiff"}:
        try:
            return sample_dem_preview_points_windowed(
                tif_path=dp,
                bbox_utm=bbox_utm_key,
                target_epsg=crs_epsg,
                max_grid_dim=14,
                buffer_m=250.0,
            )
        except Exception:
            return [], None
    return [], None


def _active_dem_cache_dir() -> Path:
    """Return the active workspace run folder where dem_clipped_cache.tif (~200 KB) is cached."""
    raw_out = str(st.session_state.get("output_dir_str") or "").strip()
    base_dir = Path(raw_out) if raw_out else (WORKSPACE_RUNS_DIR / str(st.session_state.get("session_tag") or "active_run"))
    base_dir.mkdir(parents=True, exist_ok=True)
    return base_dir


def _resolve_active_study_bbox_utm(
    live_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Tuple[float, float, float, float]], str]:
    """Infer the active study area UTM bounding box (min_x, min_y, max_x, max_y) and target EPSG."""
    target_epsg = str(st.session_state.get("proj_crs_epsg") or "EPSG:32633").strip()
    xs: List[float] = []
    ys: List[float] = []

    for nd in (st.session_state.get("auto_acq_nodes") or {}).values():
        if isinstance(nd, dict) and nd.get("x") is not None and nd.get("y") is not None:
            xs.append(float(nd["x"]))
            ys.append(float(nd["y"]))

    if not xs and isinstance(live_state, dict) and isinstance(live_state.get("model"), dict):
        for xy in (live_state["model"].get("coordinates") or {}).values():
            if xy is not None and len(xy) >= 2 and math.isfinite(float(xy[0])) and math.isfinite(float(xy[1])):
                xs.append(float(xy[0]))
                ys.append(float(xy[1]))

    if not xs and isinstance(st.session_state.get("auto_acq_result"), dict):
        for pt in st.session_state["auto_acq_result"].get("nodes_preview") or []:
            if pt.get("x") is not None and pt.get("y") is not None:
                xs.append(float(pt["x"]))
                ys.append(float(pt["y"]))

    if xs and ys:
        return (round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)), target_epsg

    # Fallback to explicit WGS84 bbox inputs if provided in Tab 1
    try:
        s_lat = float(st.session_state.get("auto_bbox_min_lat", 0.0))
        w_lon = float(st.session_state.get("auto_bbox_min_lon", 0.0))
        n_lat = float(st.session_state.get("auto_bbox_max_lat", 0.0))
        e_lon = float(st.session_state.get("auto_bbox_max_lon", 0.0))
        if s_lat < n_lat and w_lon < e_lon:
            utm_det = detect_utm_crs_from_wgs84(0.5 * (w_lon + e_lon), 0.5 * (s_lat + n_lat))
            epsg_use = str(utm_det["epsg"])
            corners = [
                project_wgs84_to_epsg(w_lon, s_lat, epsg_use),
                project_wgs84_to_epsg(e_lon, s_lat, epsg_use),
                project_wgs84_to_epsg(w_lon, n_lat, epsg_use),
                project_wgs84_to_epsg(e_lon, n_lat, epsg_use),
            ]
            cxs = [c[0] for c in corners]
            cys = [c[1] for c in corners]
            return (round(min(cxs), 1), round(min(cys), 1), round(max(cxs), 1), round(max(cys), 1)), epsg_use
    except Exception:
        pass

    return None, target_epsg


def _preclip_geotiff_for_active_study(
    src_tif_path: Path,
    live_state: Optional[Dict[str, Any]] = None,
) -> Tuple[Path, Optional[Dict[str, Any]], float]:
    """Pre-clip a GeoTIFF to active study area + 1,000 m buffer -> dem_clipped_cache.tif if bbox is known."""
    bbox_utm, target_epsg = _resolve_active_study_bbox_utm(live_state)
    if bbox_utm is None or not src_tif_path.exists():
        return src_tif_path, None, 0.0
    t0 = time.perf_counter()
    fhash = compute_fast_file_hash(src_tif_path)
    out_dir = _active_dem_cache_dir()
    clip_res = _cached_clip_dem_to_study_bbox(
        src_tif_path=str(src_tif_path.resolve()),
        file_hash=fhash,
        bbox_utm_key=bbox_utm,
        target_epsg=target_epsg,
        out_dir_str=str(out_dir.resolve()),
        buffer_m=DEM_CLIP_BUFFER_M,
    )
    elapsed_s = round(time.perf_counter() - t0, 3)
    return Path(clip_res["clipped_tif_path"]), clip_res, elapsed_s


def _extract_dem_points_and_bbox(
    model: Optional[Dict[str, Any]] = None,
    dem_path_str: Optional[str] = None,
    auto_acq_result: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], Optional[Tuple[float, float, float, float]]]:
    """Extract cached DEM preview points and overall projected UTM bounding box (never full-reads large GeoTIFFs)."""
    crs_epsg_now = str(st.session_state.get("proj_crs_epsg") or st.session_state.get("crs_epsg") or "").strip()
    return extract_dem_points_and_bbox(
        model=model,
        dem_path_str=dem_path_str,
        auto_acq_result=auto_acq_result,
        crs_epsg=crs_epsg_now,
        preview_loader=_cached_dem_preview_data,
    )
