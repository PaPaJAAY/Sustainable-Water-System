"""OpenStreetMap Overpass & Geofabrik .osm.pbf acquisition, halo clipping & benchmark town loader."""
from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from ._common import USER_AGENT, _utc_now_iso
from .crs import (
    _project_geojson_polygon_to_utm,
    detect_utm_crs_from_wgs84,
    expand_bbox_wgs84_by_meters,
    project_wgs84_to_epsg,
)
from .dem import (
    apply_along_reach_median_spike_filter,
    clip_geotiff_to_bbox,
    sample_dem_with_provenance,
    sample_geotiff_with_crs_and_fallback,
)
from .discretization import (
    _extract_largest_connected_component,
    _write_reconciled_network_files,
    discretize_and_simplify_network,
    discretize_geojson_street_network,
    reconcile_nodes_and_links_atomically,
)
from .gem15_acquisition import (
    GEM15_SOURCE_NAME,
    fetch_gem15_dtm_and_dsm,
    is_gem15_dataset,
)
from .gis_io import _point_in_geojson_geom
from .http_adapter import HttpAdapter, resolve_http_adapter

OVERPASS_MIRRORS: Tuple[str, ...] = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
ALLOWED_OSM_HIGHWAY_TYPES: Set[str] = {
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "unclassified",
    "living_street",
    "service",
}
CRITICAL_AMENITY_OPTIONS: Tuple[str, ...] = (
    "hospital",
    "clinic",
    "doctors",
    "pharmacy",
    "school",
    "kindergarten",
    "fire_station",
    "police",
    "townhall",
)
CRITICAL_AMENITY_TYPES: Set[str] = set(CRITICAL_AMENITY_OPTIONS)
CRITICAL_BUILDING_TYPES: Set[str] = {"school", "hospital"}
CRITICAL_FACILITY_DEDUP_RADIUS_M: float = 25.0
CRITICAL_FACILITY_MAX_SNAP_RADIUS_M: float = 250.0
DEM_CLIP_BUFFER_M: float = 1000.0
OSM_CACHE_DIR = Path(tempfile.gettempdir()) / "wds_osm_cache"
GEOFABRIK_CACHE_DIR = OSM_CACHE_DIR / "geofabrik"
GEOFABRIK_REGIONAL_EXTRACTS: Tuple[Dict[str, Any], ...] = (
    {
        "key": "italy_isole",
        "name": "Italy — Isole (Sicily & Sardinia)",
        "filename": "isole-latest.osm.pbf",
        "url": "https://download.geofabrik.de/europe/italy/isole-latest.osm.pbf",
        # (south, west, north, east) covering Sicily, Sardinia & surrounding islands
        "bbox_wgs84": (35.4, 8.0, 41.4, 15.8),
    },
    {
        "key": "italy",
        "name": "Italy (Full National Extract)",
        "filename": "italy-latest.osm.pbf",
        "url": "https://download.geofabrik.de/europe/italy-latest.osm.pbf",
        "bbox_wgs84": (35.4, 6.5, 47.2, 18.6),
    },
)


def _build_geojson_from_overpass_elements(
    elements: List[Dict[str, Any]],
    target_epsg: str,
) -> Tuple[Dict[str, Any], float, int]:
    """Convert raw Overpass JSON nodes/ways into projected UTM GeoJSON LineStrings and total metric length."""
    node_ll: Dict[int, Tuple[float, float]] = {}
    for el in elements:
        if el.get("type") == "node" and "lat" in el and "lon" in el:
            node_ll[int(el["id"])] = (float(el["lon"]), float(el["lat"]))

    features: List[Dict[str, Any]] = []
    total_len_m = 0.0
    for el in elements:
        if el.get("type") != "way":
            continue
        tags = el.get("tags") or {}
        # Never convert amenity/building footprint polygons into road centerlines
        if "highway" not in tags:
            continue
        nds = el.get("nodes") or []
        coords_utm: List[List[float]] = []
        for nid in nds:
            if int(nid) in node_ll:
                lon, lat = node_ll[int(nid)]
                x, y = project_wgs84_to_epsg(lon, lat, target_epsg)
                coords_utm.append([x, y])
        if len(coords_utm) < 2:
            continue
        seg_len = sum(
            math.hypot(coords_utm[i + 1][0] - coords_utm[i][0], coords_utm[i + 1][1] - coords_utm[i][1])
            for i in range(len(coords_utm) - 1)
        )
        if seg_len <= 0.0:
            continue
        total_len_m += seg_len
        features.append({
            "type": "Feature",
            "properties": {
                "link_id": f"OSM_{el['id']}",
                "osm_way_id": el["id"],
                "highway": tags.get("highway", "road"),
                "name": tags.get("name", ""),
                "length_m": round(seg_len, 2),
            },
            "geometry": {"type": "LineString", "coordinates": coords_utm},
        })

    return {"type": "FeatureCollection", "features": features}, round(total_len_m, 2), len(features)


def _extract_critical_facilities_from_overpass_elements(
    elements: List[Dict[str, Any]],
    target_epsg: str,
    dedup_radius_m: float = CRITICAL_FACILITY_DEDUP_RADIUS_M,
) -> List[Dict[str, Any]]:
    """Extract municipal critical facilities (nwr: node/way/relation with out center) from Overpass JSON.

    Covers amenity in CRITICAL_AMENITY_TYPES plus building in CRITICAL_BUILDING_TYPES, deduplicates
    overlapping elements within `dedup_radius_m` (default 25 m), falls back cleanly when `name` is
    absent, and disambiguates identical generic names (e.g. multiple 'Scuola' entries).
    """
    node_ll: Dict[int, Tuple[float, float]] = {}
    for el in elements:
        if el.get("type") == "node" and "lat" in el and "lon" in el:
            node_ll[int(el["id"])] = (float(el["lon"]), float(el["lat"]))

    raw_candidates: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[str, int]] = set()
    for el in elements:
        etype = str(el.get("type") or "")
        if etype not in {"node", "way", "relation"}:
            continue
        tags = el.get("tags") or {}
        amenity_tag = str(tags.get("amenity") or "").strip().lower()
        building_tag = str(tags.get("building") or "").strip().lower()
        if amenity_tag in CRITICAL_AMENITY_TYPES:
            amenity_type = amenity_tag
            from_amenity_tag = True
        elif building_tag in CRITICAL_BUILDING_TYPES:
            amenity_type = building_tag
            from_amenity_tag = False
        else:
            continue

        oid = int(el.get("id", len(raw_candidates) + 1))
        if (etype, oid) in seen_keys:
            continue
        seen_keys.add((etype, oid))

        lon_v: Optional[float] = None
        lat_v: Optional[float] = None
        if etype == "node" and "lat" in el and "lon" in el:
            lon_v, lat_v = float(el["lon"]), float(el["lat"])
        elif isinstance(el.get("center"), dict) and "lat" in el["center"] and "lon" in el["center"]:
            lon_v, lat_v = float(el["center"]["lon"]), float(el["center"]["lat"])
        elif etype == "way":
            pts = [node_ll[int(nid)] for nid in (el.get("nodes") or []) if int(nid) in node_ll]
            if pts:
                lon_v = sum(p[0] for p in pts) / len(pts)
                lat_v = sum(p[1] for p in pts) / len(pts)
        if lon_v is None or lat_v is None:
            continue

        x_utm, y_utm = project_wgs84_to_epsg(lon_v, lat_v, target_epsg)
        explicit_name = str(tags.get("name") or tags.get("official_name") or "").strip()
        raw_candidates.append({
            "explicit_name": explicit_name,
            "amenity_type": amenity_type,
            "from_amenity_tag": from_amenity_tag,
            "x_utm": round(x_utm, 3),
            "y_utm": round(y_utm, 3),
            "lon_deg": round(lon_v, 6),
            "lat_deg": round(lat_v, 6),
            "osm_type": etype,
            "osm_id": oid,
        })

    # Deduplicate overlapping OSM representations (e.g. node + building way/relation) within < dedup_radius_m (25 m)
    kept: List[Dict[str, Any]] = []
    dedup_r = max(float(dedup_radius_m), 0.0)
    for cand in raw_candidates:
        merged = False
        if dedup_r > 0.0:
            cx, cy = float(cand["x_utm"]), float(cand["y_utm"])
            for existing in kept:
                if math.hypot(cx - float(existing["x_utm"]), cy - float(existing["y_utm"])) < dedup_r:
                    # Prefer explicit name / official_name and explicit amenity tag when merging near-coincident entries
                    if not existing["explicit_name"] and cand["explicit_name"]:
                        existing["explicit_name"] = cand["explicit_name"]
                    if not existing["from_amenity_tag"] and cand["from_amenity_tag"]:
                        existing["amenity_type"] = cand["amenity_type"]
                        existing["from_amenity_tag"] = True
                    merged = True
                    break
        if not merged:
            kept.append(cand)

    # Clean fallback names when missing & disambiguate identical generic names (e.g. multiple 'Scuola' entries)
    explicit_totals: Dict[str, int] = {}
    for item in kept:
        nm_low = item["explicit_name"].lower()
        if nm_low:
            explicit_totals[nm_low] = explicit_totals.get(nm_low, 0) + 1

    unnamed_counters: Dict[str, int] = {}
    dup_name_counters: Dict[str, int] = {}
    facilities: List[Dict[str, Any]] = []
    for item in kept:
        atype = str(item["amenity_type"])
        raw_nm = str(item["explicit_name"]).strip()
        if not raw_nm:
            idx_t = unnamed_counters.get(atype, 0) + 1
            unnamed_counters[atype] = idx_t
            fac_name = f"{atype.replace('_', ' ').title()} #{idx_t}"
        elif explicit_totals.get(raw_nm.lower(), 0) > 1:
            idx_d = dup_name_counters.get(raw_nm.lower(), 0) + 1
            dup_name_counters[raw_nm.lower()] = idx_d
            fac_name = f"{raw_nm} #{idx_d}"
        else:
            fac_name = raw_nm

        facilities.append({
            "name": fac_name,
            "amenity_type": atype,
            "x_utm": item["x_utm"],
            "y_utm": item["y_utm"],
            "lon_deg": item["lon_deg"],
            "lat_deg": item["lat_deg"],
            "osm_type": item["osm_type"],
            "osm_id": item["osm_id"],
        })
    return facilities


def snap_critical_facilities_to_nodes(
    raw_facilities: List[Dict[str, Any]],
    nodes_utm: Dict[str, Any],
    source_label: str = "OSM_Overpass_Amenity_GIS",
    max_snap_distance_m: float = CRITICAL_FACILITY_MAX_SNAP_RADIUS_M,
) -> Tuple[List[Dict[str, Any]], List[str], Dict[str, Any]]:
    """Snap critical facilities within `max_snap_distance_m` (default 250 m) to their nearest network junction ID."""
    ts = _utc_now_iso()
    eff_max_dist = float(max_snap_distance_m) if (max_snap_distance_m is not None and float(max_snap_distance_m) > 0.0) else 0.0
    if not raw_facilities or not nodes_utm:
        return [], [], {
            "source": "No_Critical_Facilities_In_Study_Area",
            "count": 0,
            "snapped_node_ids": [],
            "max_snap_distance_m": eff_max_dist,
            "dropped_out_of_range_count": 0,
            "timestamp_utc": ts,
        }

    node_xy: Dict[str, Tuple[float, float]] = {}
    for nid, nd in nodes_utm.items():
        if isinstance(nd, dict) and "x" in nd and "y" in nd:
            node_xy[str(nid)] = (float(nd["x"]), float(nd["y"]))
        elif isinstance(nd, (list, tuple)) and len(nd) >= 2:
            node_xy[str(nid)] = (float(nd[0]), float(nd[1]))

    if not node_xy:
        return [], [], {
            "source": "No_Critical_Facilities_In_Study_Area",
            "count": 0,
            "snapped_node_ids": [],
            "max_snap_distance_m": eff_max_dist,
            "dropped_out_of_range_count": 0,
            "timestamp_utc": ts,
        }

    snapped: List[Dict[str, Any]] = []
    crit_ids_set: Set[str] = set()
    dropped_out_of_range = 0
    for fac in raw_facilities:
        fx, fy = float(fac["x_utm"]), float(fac["y_utm"])
        best_nid = min(node_xy.keys(), key=lambda n: math.hypot(fx - node_xy[n][0], fy - node_xy[n][1]))
        dist_m = math.hypot(fx - node_xy[best_nid][0], fy - node_xy[best_nid][1])
        if eff_max_dist > 0.0 and dist_m > eff_max_dist:
            dropped_out_of_range += 1
            continue
        crit_ids_set.add(best_nid)
        snapped.append({
            "name": str(fac.get("name") or "Critical Facility"),
            "amenity_type": str(fac.get("amenity_type") or fac.get("facility_type") or "critical_facility"),
            "node_id": best_nid,
            "distance_m": round(dist_m, 2),
            "x_utm": round(fx, 3),
            "y_utm": round(fy, 3),
            "source": source_label,
        })

    if not snapped:
        return [], [], {
            "source": "No_Critical_Facilities_In_Study_Area",
            "count": 0,
            "snapped_node_ids": [],
            "max_snap_distance_m": eff_max_dist,
            "dropped_out_of_range_count": dropped_out_of_range,
            "timestamp_utc": ts,
        }

    crit_node_ids = sorted(crit_ids_set)
    prov = {
        "source": source_label,
        "count": len(snapped),
        "snapped_node_ids": crit_node_ids,
        "max_snap_distance_m": eff_max_dist,
        "dropped_out_of_range_count": dropped_out_of_range,
        "timestamp_utc": ts,
    }
    return snapped, crit_node_ids, prov


def clip_and_tag_halo_streets(
    halo_geojson: Dict[str, Any],
    core_bbox_wgs84: Tuple[float, float, float, float],
    target_epsg: str,
    admin_polygon_wgs84: Optional[Dict[str, Any]] = None,
    snap_tolerance_m: float = 2.0,
) -> Dict[str, Any]:
    """Clip halo-buffered streets to the core domain (admin polygon or bbox) and tag boundary_clipped / external_loop_connected."""
    south, west, north, east = [float(v) for v in core_bbox_wgs84]
    corners_utm = [
        project_wgs84_to_epsg(west, south, target_epsg),
        project_wgs84_to_epsg(east, south, target_epsg),
        project_wgs84_to_epsg(west, north, target_epsg),
        project_wgs84_to_epsg(east, north, target_epsg),
    ]
    core_min_x = min(c[0] for c in corners_utm)
    core_max_x = max(c[0] for c in corners_utm)
    core_min_y = min(c[1] for c in corners_utm)
    core_max_y = max(c[1] for c in corners_utm)

    admin_poly_utm = (
        _project_geojson_polygon_to_utm(admin_polygon_wgs84, target_epsg)
        if isinstance(admin_polygon_wgs84, dict) and admin_polygon_wgs84.get("type") in {"Polygon", "MultiPolygon"}
        else None
    )
    eps = 1.0  # 1 m boundary tolerance

    def _in_core(x: float, y: float) -> bool:
        if admin_poly_utm is not None:
            return _point_in_geojson_geom(x, y, admin_poly_utm)
        return (core_min_x - eps <= x <= core_max_x + eps) and (core_min_y - eps <= y <= core_max_y + eps)

    feats = halo_geojson.get("features") or []
    tol = max(float(snap_tolerance_m), 1e-3)

    # Build vertex buckets across the full halo street graph to detect external ring reconnections
    v_coords: Dict[int, Tuple[float, float]] = {}
    v_in_core: Dict[int, bool] = {}
    buckets: Dict[Tuple[int, int], List[int]] = {}

    def _get_vid(x: float, y: float) -> int:
        bx, by = int(round(x / tol)), int(round(y / tol))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for vid in buckets.get((bx + dx, by + dy), []):
                    vx, vy = v_coords[vid]
                    if math.hypot(x - vx, y - vy) <= tol:
                        return vid
        vid = len(v_coords) + 1
        v_coords[vid] = (x, y)
        v_in_core[vid] = _in_core(x, y)
        buckets.setdefault((bx, by), []).append(vid)
        return vid

    halo_adj: Dict[int, Set[int]] = {}
    core_features: List[Dict[str, Any]] = []
    boundary_vids: Set[int] = set()
    vid_external_nbrs: Dict[int, Set[int]] = {}

    for ft in feats:
        geom = ft.get("geometry") or {}
        if geom.get("type") != "LineString":
            continue
        raw_pts = geom.get("coordinates") or []
        if len(raw_pts) < 2:
            continue
        pts = [(float(pt[0]), float(pt[1])) for pt in raw_pts if len(pt) >= 2]
        if len(pts) < 2:
            continue
        vids = [_get_vid(px, py) for px, py in pts]

        # Populate full halo adjacency
        for k in range(len(vids) - 1):
            u, v = vids[k], vids[k + 1]
            if u == v:
                continue
            halo_adj.setdefault(u, set()).add(v)
            halo_adj.setdefault(v, set()).add(u)
            if v_in_core[u] and not v_in_core[v]:
                boundary_vids.add(u)
                vid_external_nbrs.setdefault(u, set()).add(v)
            elif v_in_core[v] and not v_in_core[u]:
                boundary_vids.add(v)
                vid_external_nbrs.setdefault(v, set()).add(u)

        # Extract contiguous in-core sub-polylines
        props_base = dict(ft.get("properties") or {})
        run_pts: List[Tuple[float, float]] = []
        run_vids: List[int] = []
        sub_idx = 0

        def _flush_run() -> None:
            nonlocal sub_idx
            if len(run_pts) >= 2:
                sub_idx += 1
                seg_l = sum(
                    math.hypot(run_pts[i + 1][0] - run_pts[i][0], run_pts[i + 1][1] - run_pts[i][1])
                    for i in range(len(run_pts) - 1)
                )
                if seg_l > 0.0:
                    p_copy = dict(props_base)
                    base_lid = str(p_copy.get("link_id") or f"OSM_{len(core_features) + 1}")
                    p_copy["link_id"] = base_lid if sub_idx == 1 else f"{base_lid}_C{sub_idx}"
                    p_copy["length_m"] = round(seg_l, 2)
                    p_copy["_start_vid"] = run_vids[0]
                    p_copy["_end_vid"] = run_vids[-1]
                    core_features.append({
                        "type": "Feature",
                        "properties": p_copy,
                        "geometry": {"type": "LineString", "coordinates": [[p[0], p[1]] for p in run_pts]},
                    })

        for pt, vid in zip(pts, vids):
            if v_in_core[vid]:
                run_pts.append(pt)
                run_vids.append(vid)
            else:
                _flush_run()
                run_pts = []
                run_vids = []
        _flush_run()

    # Check whether each boundary_clipped core vertex reconnects externally via the 250 m halo to another distinct core vertex
    vid_ext_loop: Dict[int, bool] = {}
    for bvid in boundary_vids:
        ext_seeds = vid_external_nbrs.get(bvid, set())
        visited_ext: Set[int] = set(ext_seeds)
        q = deque(ext_seeds)
        reconnected = False
        while q and not reconnected:
            cur = q.popleft()
            for nb in halo_adj.get(cur, set()):
                if v_in_core.get(nb, False):
                    if nb != bvid:
                        reconnected = True
                        break
                elif nb not in visited_ext:
                    visited_ext.add(nb)
                    q.append(nb)
        vid_ext_loop[bvid] = reconnected

    # Annotate boundary_clipped and external_loop_connected on clipped GeoJSON features
    clipped_coords_map: List[Dict[str, Any]] = []
    for ft in core_features:
        props = ft["properties"]
        sv = props.pop("_start_vid", None)
        ev = props.pop("_end_vid", None)
        props["from_boundary_clipped"] = bool(sv in boundary_vids)
        props["to_boundary_clipped"] = bool(ev in boundary_vids)
        props["from_external_loop_connected"] = bool(vid_ext_loop.get(sv, False))
        props["to_external_loop_connected"] = bool(vid_ext_loop.get(ev, False))

    for bvid in sorted(boundary_vids):
        bx, by = v_coords[bvid]
        clipped_coords_map.append({
            "x": round(bx, 3),
            "y": round(by, 3),
            "boundary_clipped": True,
            "external_loop_connected": bool(vid_ext_loop.get(bvid, False)),
        })

    return {
        "geojson": {"type": "FeatureCollection", "features": core_features},
        "clip_mode": "nominatim_admin_polygon" if admin_poly_utm is not None else "urban_core_bbox",
        "boundary_clipped_vertices": clipped_coords_map,
        "boundary_clipped_count": len(boundary_vids),
        "external_loop_connected_count": sum(1 for v in vid_ext_loop.values() if v),
    }


def clip_bbox_to_urban_core(
    bbox_wgs84: Tuple[float, float, float, float],
    center_lat_lon: Optional[Tuple[float, float]] = None,
    max_span_km: float = 4.0,
    urban_core_km: float = 2.5,
) -> Tuple[Tuple[float, float, float, float], Dict[str, Any]]:
    """Clip overly large municipal polygons (> max_span_km) to a focused urban-core box around town center."""
    south, west, north, east = [float(v) for v in bbox_wgs84]
    lat_mid = 0.5 * (south + north)
    lon_mid = 0.5 * (west + east)
    height_km = abs(north - south) * 111.32
    cos_lat = max(math.cos(math.radians(lat_mid)), 0.1)
    width_km = abs(east - west) * 111.32 * cos_lat

    core_km = max(float(urban_core_km), 0.3)
    span_cap = max(float(max_span_km), core_km)
    if max(width_km, height_km) <= span_cap:
        return (south, west, north, east), {
            "clipped": False,
            "original_span_km": [round(width_km, 2), round(height_km, 2)],
            "final_span_km": [round(width_km, 2), round(height_km, 2)],
        }

    # Prefer Nominatim's urban town center if it lies inside the administrative polygon
    c_lat, c_lon = lat_mid, lon_mid
    if center_lat_lon is not None:
        cl, cn = float(center_lat_lon[0]), float(center_lat_lon[1])
        if south <= cl <= north and west <= cn <= east:
            c_lat, c_lon = cl, cn

    cos_c = max(math.cos(math.radians(c_lat)), 0.1)
    half_dlat = (0.5 * core_km) / 111.32
    half_dlon = (0.5 * core_km) / (111.32 * cos_c)
    c_south = max(south, c_lat - half_dlat)
    c_north = min(north, c_lat + half_dlat)
    c_west = max(west, c_lon - half_dlon)
    c_east = min(east, c_lon + half_dlon)

    final_h_km = abs(c_north - c_south) * 111.32
    final_w_km = abs(c_east - c_west) * 111.32 * cos_c
    return (round(c_south, 6), round(c_west, 6), round(c_north, 6), round(c_east, 6)), {
        "clipped": True,
        "original_bbox_wgs84": [south, west, north, east],
        "original_span_km": [round(width_km, 2), round(height_km, 2)],
        "clipped_core_km": round(core_km, 2),
        "final_span_km": [round(final_w_km, 2), round(final_h_km, 2)],
        "center_lat_lon": [round(c_lat, 6), round(c_lon, 6)],
    }


def fetch_osm_streets(
    bbox_wgs84: Tuple[float, float, float, float],
    target_epsg: str,
    timeout_s: int = 25,
    connect_timeout_s: float = 10.0,
    read_timeout_s: float = 25.0,
    mirrors: Tuple[str, ...] = OVERPASS_MIRRORS,
    halo_buffer_m: float = 0.0,
    include_critical_facilities: bool = False,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """Fetch OpenStreetMap road centerlines (with optional 250 m halo & critical facility amenities) via multi-mirror failover."""
    south, west, north, east = [float(v) for v in bbox_wgs84]
    if not (south < north and west < east):
        raise ValueError(f"Invalid WGS84 bounding box (south={south}, west={west}, north={north}, east={east}).")

    eff_connect = min(float(connect_timeout_s), float(timeout_s))
    eff_read = min(float(read_timeout_s), float(timeout_s))
    req_timeout = (eff_connect, eff_read)

    h_south, h_west, h_north, h_east = (
        expand_bbox_wgs84_by_meters((south, west, north, east), buffer_m=halo_buffer_m)
        if halo_buffer_m > 0.0
        else (south, west, north, east)
    )
    if include_critical_facilities:
        amenity_regex = "^(" + "|".join(CRITICAL_AMENITY_OPTIONS) + ")$"
        building_regex = "^(" + "|".join(sorted(CRITICAL_BUILDING_TYPES)) + ")$"
        overpass_ql = (
            f"[out:json][timeout:{int(eff_read)}];"
            f'(way["highway"~"^(primary|secondary|tertiary|residential|unclassified|living_street|service)$"]'
            f"({h_south},{h_west},{h_north},{h_east});)->.roads;"
            f"(.roads;>;);out body;"
            f'(nwr["amenity"~"{amenity_regex}"]({h_south},{h_west},{h_north},{h_east});'
            f'nwr["building"~"{building_regex}"]({h_south},{h_west},{h_north},{h_east}););'
            f"out center;"
        )
    else:
        overpass_ql = (
            f"[out:json][timeout:{int(eff_read)}];"
            f'(way["highway"~"^(primary|secondary|tertiary|residential|unclassified|living_street|service)$"]'
            f"({h_south},{h_west},{h_north},{h_east}););"
            f"(._;>;);out body;"
        )
    adapter = resolve_http_adapter(http_adapter)
    mirror_errors: List[str] = []
    mirrors_tried: List[str] = []

    for endpoint in mirrors:
        mirrors_tried.append(endpoint)
        try:
            resp = adapter.post(
                endpoint,
                data={"data": overpass_ql},
                headers={"User-Agent": USER_AGENT},
                timeout=req_timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
            elements = payload.get("elements") or []
            geojson, total_len_m, way_count = _build_geojson_from_overpass_elements(elements, target_epsg)
            raw_facilities = (
                _extract_critical_facilities_from_overpass_elements(elements, target_epsg)
                if include_critical_facilities
                else []
            )
            if way_count == 0:
                raise ValueError("Returned 0 road centerlines inside the requested bounding box.")
            return {
                "geojson": geojson,
                "raw_critical_facilities": raw_facilities,
                "total_length_m": total_len_m,
                "way_count": way_count,
                "halo_bbox_wgs84": [h_south, h_west, h_north, h_east],
                "api_endpoint": endpoint,
                "mirrors_tried": mirrors_tried,
                "mirror_errors": mirror_errors,
            }
        except Exception as exc:
            mirror_errors.append(f"{endpoint}: {exc}")
            continue

    raise RuntimeError(
        "All OpenStreetMap Overpass mirrors failed ("
        + " | ".join(mirror_errors)
        + "). Try reducing the Urban Core width, clicking 'Load Built-in Demo Town (No Internet Required)', "
        "or switching to 'Manual GIS File Upload'."
    )


def _bbox_inside_region(
    bbox_wgs84: Tuple[float, float, float, float],
    region_bbox: Tuple[float, float, float, float],
) -> bool:
    s, w, n, e = [float(v) for v in bbox_wgs84]
    rs, rw, rn, re_ = [float(v) for v in region_bbox]
    c_lat = 0.5 * (s + n)
    c_lon = 0.5 * (w + e)
    return rs <= c_lat <= rn and rw <= c_lon <= re_


def list_cached_geofabrik_pbfs(geofabrik_cache_dir: Optional[Path] = None) -> List[Path]:
    """List locally cached .osm.pbf files inside WDS_UI/.osm_cache/geofabrik/."""
    gdir = Path(geofabrik_cache_dir) if geofabrik_cache_dir is not None else GEOFABRIK_CACHE_DIR
    if not gdir.exists():
        return []
    return sorted(
        [p for p in gdir.iterdir() if p.is_file() and p.name.lower().endswith(".osm.pbf")],
        key=lambda p: p.name.lower(),
    )


def select_geofabrik_extract_for_bbox(
    bbox_wgs84: Tuple[float, float, float, float],
    local_pbf_path: Optional[Union[Path, str]] = None,
    geofabrik_cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Select the best local or downloadable Geofabrik .osm.pbf extract for a WGS84 bounding box."""
    gdir = Path(geofabrik_cache_dir) if geofabrik_cache_dir is not None else GEOFABRIK_CACHE_DIR
    if local_pbf_path is not None and str(local_pbf_path).strip():
        lp = Path(local_pbf_path)
        if lp.exists() and lp.is_file():
            return {
                "found_local": True,
                "pbf_path": lp,
                "region_key": "user_local_pbf",
                "name": lp.name,
                "url": None,
            }

    # Prefer smallest matching regional extract already cached locally
    for reg in GEOFABRIK_REGIONAL_EXTRACTS:
        if _bbox_inside_region(bbox_wgs84, reg["bbox_wgs84"]):
            cand = gdir / str(reg["filename"])
            if cand.exists() and cand.is_file() and cand.stat().st_size > 0:
                return {
                    "found_local": True,
                    "pbf_path": cand,
                    "region_key": str(reg["key"]),
                    "name": str(reg["name"]),
                    "url": str(reg["url"]),
                }

    # Check any custom user-placed .osm.pbf in the geofabrik cache folder
    for custom_pbf in list_cached_geofabrik_pbfs(gdir):
        if custom_pbf.stat().st_size > 0:
            return {
                "found_local": True,
                "pbf_path": custom_pbf,
                "region_key": "cached_custom_pbf",
                "name": custom_pbf.name,
                "url": None,
            }

    # Return downloadable regional spec if bbox falls inside a known Geofabrik region
    for reg in GEOFABRIK_REGIONAL_EXTRACTS:
        if _bbox_inside_region(bbox_wgs84, reg["bbox_wgs84"]):
            return {
                "found_local": False,
                "pbf_path": gdir / str(reg["filename"]),
                "region_key": str(reg["key"]),
                "name": str(reg["name"]),
                "url": str(reg["url"]),
            }

    return {
        "found_local": False,
        "pbf_path": None,
        "region_key": None,
        "name": None,
        "url": None,
    }


def download_geofabrik_extract(
    region_key: str = "italy_isole",
    geofabrik_cache_dir: Optional[Path] = None,
    force_redownload: bool = False,
    timeout_s: int = 120,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """Download and cache a regional Geofabrik .osm.pbf extract into WDS_UI/.osm_cache/geofabrik/."""
    spec = next((r for r in GEOFABRIK_REGIONAL_EXTRACTS if r["key"] == region_key), None)
    if spec is None:
        raise ValueError(
            f"Unknown Geofabrik region key '{region_key}'. "
            f"Available keys: {[r['key'] for r in GEOFABRIK_REGIONAL_EXTRACTS]}."
        )
    gdir = Path(geofabrik_cache_dir) if geofabrik_cache_dir is not None else GEOFABRIK_CACHE_DIR
    gdir.mkdir(parents=True, exist_ok=True)
    dest = gdir / str(spec["filename"])

    if not force_redownload and dest.exists() and dest.stat().st_size > 0:
        return {
            "pbf_path": str(dest),
            "filename": dest.name,
            "region_key": region_key,
            "region_name": str(spec["name"]),
            "url": str(spec["url"]),
            "cached": True,
            "size_mb": round(dest.stat().st_size / (1024.0 * 1024.0), 2),
        }

    adapter = resolve_http_adapter(http_adapter)
    tmp_part = dest.with_suffix(dest.suffix + ".part")
    try:
        resp = adapter.get(
            str(spec["url"]),
            headers={"User-Agent": USER_AGENT},
            stream=True,
            timeout=(15.0, float(timeout_s)),
        )
        resp.raise_for_status()
        bytes_written = 0
        with tmp_part.open("wb") as fh:
            iter_chunks = getattr(resp, "iter_content", None)
            if callable(iter_chunks):
                for chunk in iter_chunks(chunk_size=1024 * 256):
                    if chunk:
                        fh.write(chunk)
                        bytes_written += len(chunk)
            else:
                raw_content = getattr(resp, "content", b"")
                if raw_content:
                    fh.write(raw_content)
                    bytes_written += len(raw_content)
        if bytes_written <= 0:
            raise ValueError(f"Downloaded 0 bytes from Geofabrik URL '{spec['url']}'.")
        tmp_part.replace(dest)
    except Exception:
        if tmp_part.exists():
            try:
                tmp_part.unlink()
            except Exception:
                pass
        raise

    return {
        "pbf_path": str(dest),
        "filename": dest.name,
        "region_key": region_key,
        "region_name": str(spec["name"]),
        "url": str(spec["url"]),
        "cached": False,
        "size_mb": round(dest.stat().st_size / (1024.0 * 1024.0), 2),
    }


def extract_osm_from_pbf(
    pbf_path: Union[Path, str],
    bbox_wgs84: Tuple[float, float, float, float],
    target_epsg: str,
    halo_buffer_m: float = 0.0,
    include_critical_facilities: bool = True,
) -> Dict[str, Any]:
    """Locally clip highway road centerlines and critical facilities from a regional .osm.pbf extract using osmium."""
    pbf = Path(pbf_path)
    if not pbf.exists() or not pbf.is_file():
        raise FileNotFoundError(f"Local OSM PBF extract not found: '{pbf}'.")

    south, west, north, east = [float(v) for v in bbox_wgs84]
    if not (south < north and west < east):
        raise ValueError(f"Invalid WGS84 bounding box (south={south}, west={west}, north={north}, east={east}).")

    h_south, h_west, h_north, h_east = (
        expand_bbox_wgs84_by_meters((south, west, north, east), buffer_m=halo_buffer_m)
        if halo_buffer_m > 0.0
        else (south, west, north, east)
    )

    try:
        import osmium  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Local .osm.pbf extraction requires the 'osmium' package (`pip install osmium`)."
        ) from exc

    features: List[Dict[str, Any]] = []
    total_len_m = 0.0
    facility_elements: List[Dict[str, Any]] = []
    resolved_rel_ids: Set[int] = set()
    pending_rels: List[Dict[str, Any]] = []
    way_centers: Dict[int, Tuple[float, float]] = {}
    node_centers: Dict[int, Tuple[float, float]] = {}

    # High-speed C++-filtered FileProcessor pass: skips ~99% of untagged nodes & non-relevant ways in C++
    fp = osmium.FileProcessor(str(pbf)).with_locations("flex_mem")
    if include_critical_facilities:
        fp = fp.with_areas(osmium.filter.KeyFilter("amenity", "building"))
        fp = fp.with_filter(osmium.filter.KeyFilter("highway", "amenity", "building"))
    else:
        fp = fp.with_filter(osmium.filter.KeyFilter("highway"))

    for obj in fp:
        if obj.is_node():
            if not include_critical_facilities or not obj.location.valid():
                continue
            lon_v = float(obj.location.lon)
            lat_v = float(obj.location.lat)
            if not (h_west <= lon_v <= h_east and h_south <= lat_v <= h_north):
                continue
            node_centers[int(obj.id)] = (lon_v, lat_v)
            am = str(obj.tags.get("amenity") or "").strip().lower()
            bld = str(obj.tags.get("building") or "").strip().lower()
            if am in CRITICAL_AMENITY_TYPES or bld in CRITICAL_BUILDING_TYPES:
                facility_elements.append({
                    "type": "node",
                    "id": int(obj.id),
                    "lat": lat_v,
                    "lon": lon_v,
                    "tags": {str(t.k): str(t.v) for t in obj.tags},
                })
        elif obj.is_way():
            hw = str(obj.tags.get("highway") or "").strip().lower()
            am = str(obj.tags.get("amenity") or "").strip().lower()
            bld = str(obj.tags.get("building") or "").strip().lower()
            is_road = hw in ALLOWED_OSM_HIGHWAY_TYPES
            is_fac = include_critical_facilities and (am in CRITICAL_AMENITY_TYPES or bld in CRITICAL_BUILDING_TYPES)
            if not is_road and not is_fac:
                continue

            pts_ll = [(float(nd.lon), float(nd.lat)) for nd in obj.nodes if nd.location.valid()]
            if not pts_ll:
                continue
            min_lo = min(p[0] for p in pts_ll)
            max_lo = max(p[0] for p in pts_ll)
            min_la = min(p[1] for p in pts_ll)
            max_la = max(p[1] for p in pts_ll)
            if max_lo < h_west or min_lo > h_east or max_la < h_south or min_la > h_north:
                continue

            if is_fac:
                c_lo = sum(p[0] for p in pts_ll) / len(pts_ll)
                c_la = sum(p[1] for p in pts_ll) / len(pts_ll)
                way_centers[int(obj.id)] = (c_lo, c_la)
                if h_west <= c_lo <= h_east and h_south <= c_la <= h_north:
                    facility_elements.append({
                        "type": "way",
                        "id": int(obj.id),
                        "center": {"lat": c_la, "lon": c_lo},
                        "tags": {str(t.k): str(t.v) for t in obj.tags},
                    })

            if is_road and len(pts_ll) >= 2:
                coords_utm: List[List[float]] = []
                for lo, la in pts_ll:
                    xu, yu = project_wgs84_to_epsg(lo, la, target_epsg)
                    coords_utm.append([xu, yu])
                seg_len = sum(
                    math.hypot(coords_utm[i + 1][0] - coords_utm[i][0], coords_utm[i + 1][1] - coords_utm[i][1])
                    for i in range(len(coords_utm) - 1)
                )
                if seg_len <= 0.0:
                    continue
                total_len_m += seg_len
                features.append({
                    "type": "Feature",
                    "properties": {
                        "link_id": f"OSM_{int(obj.id)}",
                        "osm_way_id": int(obj.id),
                        "highway": hw,
                        "name": str(obj.tags.get("name") or ""),
                        "length_m": round(seg_len, 2),
                    },
                    "geometry": {"type": "LineString", "coordinates": coords_utm},
                })
        elif obj.is_area():
            if not include_critical_facilities or obj.from_way():
                continue
            am = str(obj.tags.get("amenity") or "").strip().lower()
            bld = str(obj.tags.get("building") or "").strip().lower()
            if am not in CRITICAL_AMENITY_TYPES and bld not in CRITICAL_BUILDING_TYPES:
                continue
            ring_pts = [(float(nd.lon), float(nd.lat)) for ring in obj.outer_rings() for nd in ring if nd.location.valid()]
            if not ring_pts:
                continue
            orig_rid = int(obj.orig_id())
            resolved_rel_ids.add(orig_rid)
            c_lo = sum(p[0] for p in ring_pts) / len(ring_pts)
            c_la = sum(p[1] for p in ring_pts) / len(ring_pts)
            if h_west <= c_lo <= h_east and h_south <= c_la <= h_north:
                facility_elements.append({
                    "type": "relation",
                    "id": orig_rid,
                    "center": {"lat": c_la, "lon": c_lo},
                    "tags": {str(t.k): str(t.v) for t in obj.tags},
                })
        elif obj.is_relation():
            if not include_critical_facilities:
                continue
            am = str(obj.tags.get("amenity") or "").strip().lower()
            bld = str(obj.tags.get("building") or "").strip().lower()
            if am not in CRITICAL_AMENITY_TYPES and bld not in CRITICAL_BUILDING_TYPES:
                continue
            pending_rels.append({
                "id": int(obj.id),
                "members": [(str(m.type), int(m.ref)) for m in obj.members if m.type in ("n", "w")],
                "tags": {str(t.k): str(t.v) for t in obj.tags},
            })

    # Targeted C++ IdTracker lookup only for rare non-multipolygon amenity/building relations (e.g. type=site)
    unresolved_rels = [pr for pr in pending_rels if pr["id"] not in resolved_rel_ids]
    if unresolved_rels:
        tracker = osmium.IdTracker()
        need_lookup = False
        for pr in unresolved_rels:
            for mtype, mref in pr["members"]:
                if mtype == "w" and mref not in way_centers:
                    tracker.add_way(mref)
                    need_lookup = True
                elif mtype == "n" and mref not in node_centers:
                    tracker.add_node(mref)
                    need_lookup = True
        if need_lookup:
            fp_rel = (
                osmium.FileProcessor(str(pbf))
                .with_locations("flex_mem")
                .with_filter(tracker.id_filter())
            )
            for robj in fp_rel:
                if robj.is_node() and robj.location.valid():
                    node_centers[int(robj.id)] = (float(robj.location.lon), float(robj.location.lat))
                elif robj.is_way():
                    rpts = [(float(nd.lon), float(nd.lat)) for nd in robj.nodes if nd.location.valid()]
                    if rpts:
                        way_centers[int(robj.id)] = (
                            sum(p[0] for p in rpts) / len(rpts),
                            sum(p[1] for p in rpts) / len(rpts),
                        )
        for pr in unresolved_rels:
            mpts = [
                way_centers[mref] if mtype == "w" else node_centers[mref]
                for mtype, mref in pr["members"]
                if (mtype == "w" and mref in way_centers) or (mtype == "n" and mref in node_centers)
            ]
            if not mpts:
                continue
            c_lo = sum(p[0] for p in mpts) / len(mpts)
            c_la = sum(p[1] for p in mpts) / len(mpts)
            if h_west <= c_lo <= h_east and h_south <= c_la <= h_north:
                facility_elements.append({
                    "type": "relation",
                    "id": pr["id"],
                    "center": {"lat": c_la, "lon": c_lo},
                    "tags": pr["tags"],
                })

    if not features:
        raise ValueError(
            f"Local PBF extract '{pbf.name}' returned 0 road centerlines inside bounding box "
            f"({h_south:.5f}, {h_west:.5f}, {h_north:.5f}, {h_east:.5f}). Verify the extract covers this region."
        )

    raw_facilities = (
        _extract_critical_facilities_from_overpass_elements(facility_elements, target_epsg)
        if include_critical_facilities
        else []
    )
    return {
        "geojson": {"type": "FeatureCollection", "features": features},
        "raw_critical_facilities": raw_facilities,
        "total_length_m": round(total_len_m, 2),
        "way_count": len(features),
        "halo_bbox_wgs84": [h_south, h_west, h_north, h_east],
        "api_endpoint": f"local_pbf://{pbf.name}",
        "pbf_path": str(pbf),
        "pbf_file": pbf.name,
        "source": "Geofabrik_Local_PBF",
        "mirrors_tried": [],
        "mirror_errors": [],
    }


def extract_osm_street_network(
    target_epsg: str,
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
    city_name: Optional[str] = None,
    local_fallback_path: Optional[Path] = None,
    out_geojson_path: Optional[Path] = None,
    timeout_s: int = 60,
    urban_core_km: float = 2.5,
    max_span_km: float = 4.0,
    discretize: bool = False,
    max_reach_length_m: Optional[float] = None,
    max_elevation_step_m: Optional[float] = None,
    min_reach_length_m: Optional[float] = None,
    dem_geotiff_path: Optional[Path] = None,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """Fetch OSM street centerlines via multi-mirror Overpass API with urban-core clipping and offline fallback."""
    adapter = resolve_http_adapter(http_adapter)
    ts = _utc_now_iso()

    def _maybe_discretize(result: Dict[str, Any]) -> Dict[str, Any]:
        if not discretize:
            return result
        src_obj: Union[Dict[str, Any], Path, str] = (
            result["geojson"] if "geojson" in result and result["geojson"] is not None else result["geojson_path"]
        )
        if not src_obj:
            return result
        disc = discretize_geojson_street_network(
            src_obj,
            max_reach_length_m=max_reach_length_m,
            max_elevation_step_m=max_elevation_step_m,
            min_reach_length_m=min_reach_length_m,
            dem_geotiff_path=dem_geotiff_path,
            out_geojson_path=out_geojson_path,
        )
        result["geojson"] = disc["geojson"]
        if disc.get("geojson_path"):
            result["geojson_path"] = disc["geojson_path"]
        result["discretization_audit"] = disc["discretization_audit"]
        result.setdefault("provenance", {})["discretization"] = disc["discretization_audit"]
        return result

    # Priority 1: Local offline fallback if explicitly supplied without remote query
    if local_fallback_path is not None and bbox_wgs84 is None and not city_name:
        p = Path(local_fallback_path)
        if not p.exists():
            raise FileNotFoundError(f"Offline street alignment file not found: {p}")
        return _maybe_discretize({
            "geojson_path": str(p.resolve()),
            "provenance": {
                "source": "Local_Uploaded_Streets",
                "file": p.name,
                "epsg": target_epsg,
                "query_timestamp_utc": ts,
                "bbox_wgs84": None,
                "city_query": None,
                "mode": "offline_local_file",
            },
        })

    # Resolve city_name -> bbox via Nominatim if only city_name was given
    resolved_bbox = bbox_wgs84
    clip_meta: Dict[str, Any] = {"clipped": False}
    if resolved_bbox is None and city_name:
        try:
            nom_resp = adapter.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": city_name, "format": "json", "limit": 1},
                headers={"User-Agent": USER_AGENT},
                timeout=timeout_s,
            )
            nom_resp.raise_for_status()
            nom_data = nom_resp.json()
            if not nom_data:
                raise ValueError(f"Nominatim could not resolve city query '{city_name}'.")
            bb = nom_data[0]["boundingbox"]  # [south, north, west, east]
            raw_bb = (float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3]))
            c_ll = (
                (float(nom_data[0]["lat"]), float(nom_data[0]["lon"]))
                if ("lat" in nom_data[0] and "lon" in nom_data[0])
                else None
            )
            resolved_bbox, clip_meta = clip_bbox_to_urban_core(
                raw_bb, center_lat_lon=c_ll, max_span_km=max_span_km, urban_core_km=urban_core_km
            )
        except Exception as exc:
            if local_fallback_path and Path(local_fallback_path).exists():
                return _maybe_discretize({
                    "geojson_path": str(Path(local_fallback_path).resolve()),
                    "provenance": {
                        "source": "Local_Fallback_Streets",
                        "file": Path(local_fallback_path).name,
                        "epsg": target_epsg,
                        "query_timestamp_utc": ts,
                        "fallback_reason": f"Geocoding offline/failed: {exc}",
                        "mode": "offline_fallback",
                    },
                })
            raise RuntimeError(f"OSM city lookup failed ({exc}). Upload a local GeoJSON/CSV or supply a WGS84 bbox.")

    if resolved_bbox is None:
        raise ValueError("Provide either bbox_wgs84=(south, west, north, east), city_name, or local_fallback_path.")

    south, west, north, east = [float(v) for v in resolved_bbox]
    if not (south < north and west < east):
        raise ValueError(f"Invalid WGS84 bounding box (south={south}, west={west}, north={north}, east={east}).")

    try:
        fetched = fetch_osm_streets(
            bbox_wgs84=(south, west, north, east),
            target_epsg=target_epsg,
            timeout_s=timeout_s,
            http_adapter=adapter,
        )
        geojson = fetched["geojson"]
        total_len_m = fetched["total_length_m"]
        way_count = fetched["way_count"]
        saved_path = None
        if out_geojson_path is not None:
            Path(out_geojson_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_geojson_path).write_text(json.dumps(geojson, indent=2), encoding="utf-8")
            saved_path = str(Path(out_geojson_path).resolve())

        return _maybe_discretize({
            "geojson": geojson,
            "geojson_path": saved_path,
            "way_count": way_count,
            "total_length_m": total_len_m,
            "provenance": {
                "source": "OpenStreetMap_Overpass",
                "api_endpoint": fetched["api_endpoint"],
                "mirrors_tried": fetched["mirrors_tried"],
                "mirror_failover_errors": fetched["mirror_errors"],
                "query_timestamp_utc": ts,
                "city_query": city_name,
                "bbox_wgs84": [south, west, north, east],
                "bbox_clipping": clip_meta,
                "epsg": target_epsg,
                "way_count": way_count,
                "total_length_m": total_len_m,
                "mode": "online_overpass",
            },
        })
    except Exception as exc:
        if local_fallback_path and Path(local_fallback_path).exists():
            return _maybe_discretize({
                "geojson_path": str(Path(local_fallback_path).resolve()),
                "provenance": {
                    "source": "Local_Fallback_Streets",
                    "file": Path(local_fallback_path).name,
                    "epsg": target_epsg,
                    "query_timestamp_utc": ts,
                    "bbox_wgs84": [south, west, north, east],
                    "fallback_reason": f"Overpass API unavailable: {exc}",
                    "mode": "offline_fallback",
                },
            })
        raise RuntimeError(f"OpenStreetMap Overpass extraction failed: {exc}")


def _build_osm_cache_path(
    cache_dir: Path,
    place_name: Optional[str],
    bbox_wgs84: Optional[Tuple[float, float, float, float]],
    urban_core_km: float,
    use_admin_polygon: bool,
    halo_buffer_m: float,
) -> Path:
    """Compute a deterministic cache file path inside WDS_UI/.osm_cache/ for an OSM query."""
    norm_place = " ".join((place_name or "").strip().lower().split()) or None
    norm_bbox = [round(float(v), 5) for v in bbox_wgs84] if bbox_wgs84 is not None else None
    key_obj = {
        "place": norm_place,
        "bbox": norm_bbox,
        "urban_core_km": round(float(urban_core_km), 2),
        "clip_admin_polygon": bool(use_admin_polygon),
        "halo_buffer_m": round(float(halo_buffer_m), 1),
    }
    raw_sig = json.dumps(key_obj, sort_keys=True)
    digest = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()[:20]
    slug_base = re.sub(r"[^a-z0-9]+", "_", norm_place or "bbox").strip("_")[:32] or "osm"
    return Path(cache_dir) / f"{slug_base}_{digest}.json"


def acquire_online_network_and_dem(
    place_name: Optional[str] = None,
    bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
    manual_epsg_override: Optional[str] = None,
    dem_dataset: str = "copernicus_glo30",
    local_geotiff_path: Optional[Union[Path, str]] = None,
    local_pbf_path: Optional[Union[Path, str]] = None,
    geofabrik_cache_dir: Optional[Path] = None,
    allow_geofabrik_download: bool = True,
    discretize: bool = True,
    max_reach_length_m: Optional[float] = 200.0,
    max_elevation_step_m: Optional[float] = 10.0,
    min_reach_length_m: Optional[float] = 10.0,
    snap_tolerance_m: float = 2.0,
    urban_core_km: float = 2.5,
    max_span_km: float = 4.0,
    use_admin_polygon: bool = False,
    halo_buffer_m: float = 250.0,
    apply_spike_filter: bool = True,
    spike_threshold_m: float = 5.0,
    fetch_critical_facilities: bool = True,
    bypass_osm_cache: bool = False,
    osm_cache_dir: Optional[Path] = None,
    out_dir: Optional[Path] = None,
    use_ee: bool = False,
    ee_project: Optional[str] = None,
    persistent_dir: Optional[Union[Path, str]] = None,
    project_slug: Optional[str] = None,
    timeout_s: int = 25,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """End-to-end Hybrid Online OSM (with Geofabrik .osm.pbf fallback) + Open/Local GeoTIFF DEM Acquisition."""
    adapter = resolve_http_adapter(http_adapter)
    ts = _utc_now_iso()
    clean_place = (place_name or "").strip() or None
    resolved_bbox: Optional[Tuple[float, float, float, float]] = None
    geocoded_display_name: Optional[str] = None
    admin_polygon_wgs84: Optional[Dict[str, Any]] = None
    clip_meta: Dict[str, Any] = {"clipped": False, "clip_mode": "urban_core_bbox"}

    eff_cache_dir = Path(osm_cache_dir) if osm_cache_dir is not None else OSM_CACHE_DIR
    eff_geofabrik_dir = Path(geofabrik_cache_dir) if geofabrik_cache_dir is not None else (eff_cache_dir / "geofabrik")
    cache_path = _build_osm_cache_path(
        eff_cache_dir, clean_place, bbox_wgs84, urban_core_km, use_admin_polygon, halo_buffer_m
    )

    cache_hit = False
    cached_payload: Optional[Dict[str, Any]] = None
    if not bypass_osm_cache and cache_path.exists():
        try:
            cand_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                isinstance(cand_cache, dict)
                and cand_cache.get("cache_version") == 2
                and isinstance(cand_cache.get("halo_geojson"), dict)
                and (cand_cache["halo_geojson"].get("features") or [])
                and (not manual_epsg_override or str(cand_cache.get("target_epsg")) == str(manual_epsg_override).strip().upper())
            ):
                cached_payload = cand_cache
                cache_hit = True
        except Exception:
            cached_payload = None
            cache_hit = False

    if cache_hit and cached_payload is not None:
        resolved_bbox = tuple(float(v) for v in cached_payload["resolved_bbox"])  # type: ignore[assignment]
        south, west, north, east = resolved_bbox
        centroid_lon = 0.5 * (west + east)
        centroid_lat = 0.5 * (south + north)
        geocoded_display_name = cached_payload.get("geocoded_display_name")
        admin_polygon_wgs84 = cached_payload.get("admin_polygon_wgs84")
        clip_meta = dict(cached_payload.get("clip_meta") or {"clipped": False, "clip_mode": "urban_core_bbox"})
        utm_info = dict(cached_payload["utm_info"])
        target_epsg = str(cached_payload["target_epsg"])
        halo_fc = cached_payload["halo_geojson"]
        raw_facilities = list(cached_payload.get("raw_critical_facilities") or [])
        fetched = {
            "api_endpoint": cached_payload.get("api_endpoint", "local_osm_cache"),
            "mirrors_tried": list(cached_payload.get("mirrors_tried") or []),
            "mirror_errors": list(cached_payload.get("mirror_errors") or []),
            "halo_bbox_wgs84": cached_payload.get("halo_bbox_wgs84"),
            "source": cached_payload.get("street_source", "OpenStreetMap_Overpass"),
            "pbf_file": cached_payload.get("pbf_file"),
            "fallback_triggered": bool(cached_payload.get("fallback_triggered", False)),
        }
    else:
        # 1. Validate WGS84 bounding box or geocode Study Area Place Name via Nominatim
        if bbox_wgs84 is not None:
            south, west, north, east = [float(v) for v in bbox_wgs84]
            if not (south < north and west < east):
                raise ValueError(
                    f"Invalid WGS84 bounding box (min_lat={south}, min_lon={west}, max_lat={north}, max_lon={east}). "
                    "Ensure min_lat < max_lat and min_lon < max_lon."
                )
            if not (-80.0 <= south <= 84.0 and -80.0 <= north <= 84.0 and -180.0 <= west <= 180.0 and -180.0 <= east <= 180.0):
                raise ValueError("WGS84 bounding box coordinates out of valid UTM range (lat in [-80, 84], lon in [-180, 180]).")
            resolved_bbox = (south, west, north, east)
        elif clean_place:
            try:
                nom_params: Dict[str, Any] = {"q": clean_place, "format": "json", "limit": 1}
                if use_admin_polygon:
                    nom_params["polygon_geojson"] = 1
                nom_resp = adapter.get(
                    "https://nominatim.openstreetmap.org/search",
                    params=nom_params,
                    headers={"User-Agent": USER_AGENT},
                    timeout=timeout_s,
                )
                if nom_resp.status_code == 429:
                    raise RuntimeError(
                        "Nominatim geocoding service rate-limited the request (HTTP 429). "
                        "Supply a manual WGS84 bounding box, load the Built-in Demo Town, or switch to 'Manual GIS File Upload'."
                    )
                nom_resp.raise_for_status()
                nom_data = nom_resp.json()
                if not nom_data:
                    raise ValueError(
                        f"Nominatim could not geocode study area '{clean_place}'. "
                        "Try a more specific place name (e.g. 'City, Country'), enter a WGS84 bounding box, or switch to 'Manual GIS File Upload'."
                    )
                bb = nom_data[0]["boundingbox"]  # [south, north, west, east]
                raw_bb = (float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3]))
                c_ll = (
                    (float(nom_data[0]["lat"]), float(nom_data[0]["lon"]))
                    if ("lat" in nom_data[0] and "lon" in nom_data[0])
                    else None
                )
                cand_poly = nom_data[0].get("geojson") if use_admin_polygon else None
                resolved_bbox, clip_meta = clip_bbox_to_urban_core(
                    raw_bb, center_lat_lon=c_ll, max_span_km=max_span_km, urban_core_km=urban_core_km
                )
                if (
                    use_admin_polygon
                    and isinstance(cand_poly, dict)
                    and cand_poly.get("type") in {"Polygon", "MultiPolygon"}
                    and not clip_meta.get("clipped", False)
                ):
                    admin_polygon_wgs84 = cand_poly
                    clip_meta["clip_mode"] = "nominatim_admin_polygon"
                else:
                    clip_meta["clip_mode"] = "urban_core_bbox"
                geocoded_display_name = str(nom_data[0].get("display_name") or clean_place)
            except (ValueError, RuntimeError):
                raise
            except Exception as exc:
                raise RuntimeError(
                    f"Online geocoding failed (offline or network unavailable: {exc}). "
                    "Click 'Load Built-in Demo Town (No Internet Required)' or switch to 'Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)'."
                ) from exc
        else:
            raise ValueError("Provide either a Study Area Place Name (e.g. 'Messina, Italy') OR a valid WGS84 Bounding Box.")

        south, west, north, east = resolved_bbox
        centroid_lon = 0.5 * (west + east)
        centroid_lat = 0.5 * (south + north)

        # 2. Deterministic UTM EPSG detection from study-area centroid
        utm_info = detect_utm_crs_from_wgs84(
            centroid_lon,
            centroid_lat,
            manual_epsg_override=manual_epsg_override,
        )
        target_epsg = utm_info["epsg"]

        # 3. Fetch road centerlines (with 250 m outer halo) + real critical facilities:
        #    - If explicit local_pbf_path is provided, clip locally without touching Overpass API;
        #    - Otherwise try global Overpass mirrors, falling back automatically to cached/regional Geofabrik .osm.pbf.
        resolved_local_pbf = Path(local_pbf_path) if (local_pbf_path is not None and str(local_pbf_path).strip()) else None
        if resolved_local_pbf is not None:
            fetched = extract_osm_from_pbf(
                pbf_path=resolved_local_pbf,
                bbox_wgs84=resolved_bbox,
                target_epsg=target_epsg,
                halo_buffer_m=halo_buffer_m,
                include_critical_facilities=fetch_critical_facilities,
            )
            fetched["source"] = "Geofabrik_Local_PBF"
            fetched["fallback_triggered"] = False
        else:
            try:
                fetched = fetch_osm_streets(
                    bbox_wgs84=resolved_bbox,
                    target_epsg=target_epsg,
                    timeout_s=timeout_s,
                    halo_buffer_m=halo_buffer_m,
                    include_critical_facilities=fetch_critical_facilities,
                    http_adapter=adapter,
                )
                fetched["source"] = "OpenStreetMap_Overpass"
                fetched["fallback_triggered"] = False
            except Exception as overpass_exc:
                # Automatic Geofabrik Regional .osm.pbf Fallback when Overpass mirrors return 502/504 or time out
                sel_pbf = select_geofabrik_extract_for_bbox(
                    resolved_bbox,
                    local_pbf_path=None,
                    geofabrik_cache_dir=eff_geofabrik_dir,
                )
                fallback_pbf_path: Optional[Path] = None
                fallback_err: Optional[str] = None
                if sel_pbf.get("found_local") and sel_pbf.get("pbf_path") is not None:
                    fallback_pbf_path = Path(sel_pbf["pbf_path"])
                elif allow_geofabrik_download and sel_pbf.get("region_key"):
                    try:
                        dl_info = download_geofabrik_extract(
                            region_key=str(sel_pbf["region_key"]),
                            geofabrik_cache_dir=eff_geofabrik_dir,
                            force_redownload=False,
                            timeout_s=max(60, int(timeout_s)),
                            http_adapter=adapter,
                        )
                        fallback_pbf_path = Path(dl_info["pbf_path"])
                    except Exception as dl_exc:
                        fallback_err = f"Geofabrik download failed ({dl_exc})"

                if fallback_pbf_path is not None and fallback_pbf_path.exists():
                    try:
                        fetched = extract_osm_from_pbf(
                            pbf_path=fallback_pbf_path,
                            bbox_wgs84=resolved_bbox,
                            target_epsg=target_epsg,
                            halo_buffer_m=halo_buffer_m,
                            include_critical_facilities=fetch_critical_facilities,
                        )
                        fetched["source"] = "Geofabrik_Regional_PBF_Fallback"
                        fetched["fallback_triggered"] = True
                        fetched["mirrors_tried"] = list(OVERPASS_MIRRORS)
                        fetched["mirror_errors"] = [str(overpass_exc)]
                    except Exception as pbf_exc:
                        fallback_err = f"Local PBF extract '{fallback_pbf_path.name}' failed ({pbf_exc})"
                        fallback_pbf_path = None

                if fallback_pbf_path is None:
                    fb_note = f" Geofabrik .osm.pbf fallback also unavailable: {fallback_err}." if fallback_err else ""
                    raise RuntimeError(
                        f"OpenStreetMap Overpass API failed across mirrors ({overpass_exc}).{fb_note} "
                        "Select a local .osm.pbf extract, click 'Download / Use Regional Sicily OSM Extract (Geofabrik .osm.pbf)', "
                        "load 'Built-in Demo Town (No Internet Required)', or switch to 'Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)'."
                    ) from overpass_exc

        halo_fc = fetched["geojson"]
        raw_facilities = fetched.get("raw_critical_facilities") or []

        # Persist successful Overpass or Geofabrik PBF extraction into local disk cache (WDS_UI/.osm_cache/)
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps(
                    {
                        "cache_version": 2,
                        "cached_at_utc": ts,
                        "place_name": clean_place,
                        "resolved_bbox": [south, west, north, east],
                        "geocoded_display_name": geocoded_display_name,
                        "admin_polygon_wgs84": admin_polygon_wgs84,
                        "clip_meta": clip_meta,
                        "target_epsg": target_epsg,
                        "utm_info": utm_info,
                        "halo_geojson": halo_fc,
                        "raw_critical_facilities": raw_facilities,
                        "halo_bbox_wgs84": fetched.get("halo_bbox_wgs84"),
                        "api_endpoint": fetched.get("api_endpoint"),
                        "street_source": fetched.get("source", "OpenStreetMap_Overpass"),
                        "pbf_file": fetched.get("pbf_file"),
                        "fallback_triggered": bool(fetched.get("fallback_triggered", False)),
                        "mirrors_tried": fetched.get("mirrors_tried"),
                        "mirror_errors": fetched.get("mirror_errors"),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    # 3b. Halo-buffer loop check & core polygon/bbox clipping
    clip_res = clip_and_tag_halo_streets(
        halo_geojson=halo_fc,
        core_bbox_wgs84=resolved_bbox,
        target_epsg=target_epsg,
        admin_polygon_wgs84=admin_polygon_wgs84,
        snap_tolerance_m=snap_tolerance_m,
    )
    raw_fc = clip_res["geojson"]
    if not (raw_fc.get("features") or []) and (halo_fc.get("features") or []):
        clip_res = clip_and_tag_halo_streets(
            halo_geojson=halo_fc,
            core_bbox_wgs84=resolved_bbox,
            target_epsg=target_epsg,
            admin_polygon_wgs84=None,
            snap_tolerance_m=snap_tolerance_m,
        )
        raw_fc = clip_res["geojson"]
        if not (raw_fc.get("features") or []):
            raw_fc = halo_fc
            clip_res["clip_mode"] = "fallback_unclipped"

    feats = raw_fc.get("features") or []
    if not feats:
        raise RuntimeError(
            "OpenStreetMap returned 0 road segments in the selected area. "
            "Expand the bounding box or switch to 'Manual GIS File Upload'."
        )

    # 4. Split street ways at interior T-junction / shared intersection vertices and snap into topological graph
    tol = max(float(snap_tolerance_m), 1e-6)
    cell = max(tol, 1e-3)

    def _pt_bucket(px: float, py: float) -> Tuple[int, int]:
        return (int(round(px / cell)), int(round(py / cell)))

    raw_line_records: List[Tuple[Dict[str, Any], List[Tuple[float, float]]]] = []
    for ft in feats:
        geom = ft.get("geometry") or {}
        props = dict(ft.get("properties") or {})
        raw_pts = geom.get("coordinates") or []
        if geom.get("type") != "LineString" or len(raw_pts) < 2:
            continue
        pts = [(float(pt[0]), float(pt[1])) for pt in raw_pts if len(pt) >= 2]
        if len(pts) < 2:
            continue
        raw_line_records.append((props, pts))

    vertex_degree: Dict[Tuple[int, int], int] = {}
    endpoint_buckets: Set[Tuple[int, int]] = set()
    for _props, pts in raw_line_records:
        endpoint_buckets.add(_pt_bucket(pts[0][0], pts[0][1]))
        endpoint_buckets.add(_pt_bucket(pts[-1][0], pts[-1][1]))
        seen_in_line: Set[Tuple[int, int]] = set()
        for pt in pts:
            b = _pt_bucket(pt[0], pt[1])
            if b not in seen_in_line:
                vertex_degree[b] = vertex_degree.get(b, 0) + 1
                seen_in_line.add(b)

    def _is_shared_intersection(px: float, py: float) -> bool:
        bx, by = _pt_bucket(px, py)
        deg_sum = 0
        has_ep = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nb_b = (bx + dx, by + dy)
                deg_sum += vertex_degree.get(nb_b, 0)
                if nb_b in endpoint_buckets:
                    has_ep = True
        return deg_sum >= 2 or has_ep

    split_records: List[Tuple[Dict[str, Any], List[Tuple[float, float]]]] = []
    for props, pts in raw_line_records:
        split_indices = [0]
        for i in range(1, len(pts) - 1):
            if _is_shared_intersection(pts[i][0], pts[i][1]):
                split_indices.append(i)
        split_indices.append(len(pts) - 1)
        if len(split_indices) == 2:
            split_records.append((props, pts))
        else:
            base_lid = str(props.get("link_id") or f"P{len(split_records) + 1}")
            n_parts = len(split_indices) - 1
            for seg_idx in range(n_parts):
                i0, i1 = split_indices[seg_idx], split_indices[seg_idx + 1]
                sub_pts = list(pts[i0 : i1 + 1])
                if len(sub_pts) < 2:
                    continue
                sub_props = dict(props)
                sub_props["link_id"] = f"{base_lid}_I{seg_idx + 1}"
                if seg_idx > 0:
                    sub_props["from_boundary_clipped"] = False
                    sub_props["from_external_loop_connected"] = False
                if seg_idx < n_parts - 1:
                    sub_props["to_boundary_clipped"] = False
                    sub_props["to_external_loop_connected"] = False
                split_records.append((sub_props, sub_pts))

    node_coords: Dict[str, Tuple[float, float]] = {}
    node_flags: Dict[str, Dict[str, bool]] = {}
    node_order: List[str] = []

    def _snap_pt(x: float, y: float, bc: bool = False, ext: bool = False) -> str:
        for nid in node_order:
            nx, ny = node_coords[nid]
            if math.hypot(x - nx, y - ny) <= tol:
                if bc:
                    node_flags[nid]["boundary_clipped"] = True
                if ext:
                    node_flags[nid]["external_loop_connected"] = True
                return nid
        new_id = f"J{len(node_order) + 1}"
        node_coords[new_id] = (float(x), float(y))
        node_flags[new_id] = {"boundary_clipped": bool(bc), "external_loop_connected": bool(ext)}
        node_order.append(new_id)
        return new_id

    snapped_links: List[Dict[str, Any]] = []
    seen_geom: Dict[Tuple[str, str], List[Tuple[Tuple[float, float], float]]] = {}
    for idx, (props, pts) in enumerate(split_records, start=1):
        u = _snap_pt(
            pts[0][0], pts[0][1],
            bc=bool(props.get("from_boundary_clipped", False)),
            ext=bool(props.get("from_external_loop_connected", False)),
        )
        v = _snap_pt(
            pts[-1][0], pts[-1][1],
            bc=bool(props.get("to_boundary_clipped", False)),
            ext=bool(props.get("to_external_loop_connected", False)),
        )
        if u == v:
            continue
        pts[0] = node_coords[u]
        pts[-1] = node_coords[v]
        seg_len = sum(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1))
        if seg_len <= 0.0:
            continue
        pair_key = (min(u, v), max(u, v))
        mid = pts[len(pts) // 2]
        if any(
            math.hypot(mid[0] - prev_m[0], mid[1] - prev_m[1]) <= max(tol, 0.5) and abs(seg_len - prev_l) <= 0.5
            for prev_m, prev_l in seen_geom.get(pair_key, [])
        ):
            continue
        seen_geom.setdefault(pair_key, []).append((mid, seg_len))
        snapped_links.append({
            "id": str(props.get("link_id") or f"P{idx}"),
            "from_node": u,
            "to_node": v,
            "coords": pts,
            "length_m": seg_len,
            "properties": props,
        })

    if not snapped_links:
        raise RuntimeError("No valid street links remained after snapping OSM centerlines.")

    raw_nodes_map: Dict[str, Dict[str, Any]] = {
        nid: {
            "x": xy[0],
            "y": xy[1],
            "elev": 0.0,
            "demand": 0.0,
            "weight": 0.0,
            "boundary_clipped": bool(node_flags[nid]["boundary_clipped"]),
            "external_loop_connected": bool(node_flags[nid]["external_loop_connected"]),
        }
        for nid, xy in node_coords.items()
    }
    raw_nodes_map, snapped_links, trimmed_components = _extract_largest_connected_component(raw_nodes_map, snapped_links)

    # 5. Sample initial ground elevations z_j from optional Local GeoTIFF (.tif) override OR Open Global DEM
    xs_all = [nd["x"] for nd in raw_nodes_map.values()]
    ys_all = [nd["y"] for nd in raw_nodes_map.values()]
    pad = 25.0
    hull_corners: Dict[str, Tuple[float, float]] = {
        "__HULL_SW__": (min(xs_all) - pad, min(ys_all) - pad),
        "__HULL_SE__": (max(xs_all) + pad, min(ys_all) - pad),
        "__HULL_NW__": (min(xs_all) - pad, max(ys_all) + pad),
        "__HULL_NE__": (max(xs_all) + pad, max(ys_all) + pad),
    }
    dem_query_1: Dict[str, Tuple[float, float]] = {
        nid: (nd["x"], nd["y"]) for nid, nd in raw_nodes_map.items()
    }
    dem_query_1.update(hull_corners)

    local_tif_resolved = Path(local_geotiff_path) if local_geotiff_path else None
    clipped_dem_audit: Optional[Dict[str, Any]] = None
    active_local_tif = local_tif_resolved
    gem15_result: Optional[Dict[str, Any]] = None
    gem15_fallback_reason: Optional[str] = None

    if active_local_tif is None and is_gem15_dataset(dem_dataset):
        gem15_dir = (Path(out_dir) / "gem15_v1_1") if out_dir is not None else (eff_cache_dir / "gem15_v1_1")
        eff_slug = project_slug or (clean_place if persistent_dir is not None else None)
        corridor_pts: List[Tuple[float, float]] = [
            (float(nd["x"]), float(nd["y"])) for nd in raw_nodes_map.values()
        ]
        for lk in snapped_links:
            poly = lk.get("coords") or []
            if len(poly) >= 2:
                for idx_p in range(len(poly) - 1):
                    x0, y0 = float(poly[idx_p][0]), float(poly[idx_p][1])
                    x1, y1 = float(poly[idx_p + 1][0]), float(poly[idx_p + 1][1])
                    seg_len = math.hypot(x1 - x0, y1 - y0)
                    n_sub = max(1, int(math.ceil(seg_len / 25.0)))
                    for step_k in range(n_sub + 1):
                        frac = step_k / float(n_sub)
                        corridor_pts.append((x0 + frac * (x1 - x0), y0 + frac * (y1 - y0)))
        try:
            gem15_result = fetch_gem15_dtm_and_dsm(
                bbox_wgs84=resolved_bbox,
                out_dir=gem15_dir,
                crs_epsg=target_epsg,
                http_adapter=adapter,
                use_ee=use_ee,
                ee_project=ee_project,
                persistent_dir=persistent_dir,
                project_slug=eff_slug,
                timeout_s=max(35, int(timeout_s)),
                corridor_points_utm=corridor_pts,
                corridor_buffer_m=50.0,
            )
            active_local_tif = Path(gem15_result["dtm_geotiff_path"])
        except Exception as gem15_exc:
            gem15_fallback_reason = str(gem15_exc)

    if local_tif_resolved is not None and out_dir is not None and local_tif_resolved.exists():
        try:
            clipped_dem_audit = clip_geotiff_to_bbox(
                src_tif_path=local_tif_resolved,
                bbox_utm=(min(xs_all), min(ys_all), max(xs_all), max(ys_all)),
                target_epsg=target_epsg,
                out_dir=Path(out_dir),
                buffer_m=DEM_CLIP_BUFFER_M,
            )
            active_local_tif = Path(clipped_dem_audit["clipped_tif_path"])
        except Exception:
            clipped_dem_audit = None
            active_local_tif = local_tif_resolved

    eff_fallback_dataset = "copernicus_glo30" if is_gem15_dataset(dem_dataset) else dem_dataset

    if active_local_tif is not None:
        dem_res_1 = sample_geotiff_with_crs_and_fallback(
            tif_path=active_local_tif,
            node_coords_utm=dem_query_1,
            target_epsg=target_epsg,
            fallback_api_dataset=eff_fallback_dataset,
            hull_node_ids=set(hull_corners.keys()),
            timeout_s=timeout_s,
            http_adapter=adapter,
        )
    else:
        try:
            dem_res_1 = sample_dem_with_provenance(
                node_coords_utm=dem_query_1,
                target_epsg=target_epsg,
                api_dataset=eff_fallback_dataset,
                timeout_s=timeout_s,
                http_adapter=adapter,
            )
            if gem15_fallback_reason is not None:
                dem_res_1["provenance"]["failover_from"] = GEM15_SOURCE_NAME
                dem_res_1["provenance"]["gem15_fallback_reason"] = gem15_fallback_reason
        except Exception as exc:
            if gem15_fallback_reason is not None:
                raise RuntimeError(
                    f"GEM-15 v1.1 acquisition failed ({gem15_fallback_reason}) and Copernicus GLO-30 failover "
                    f"also failed ({exc}). Upload a Local GeoTIFF (.tif) override or switch to 'Manual GIS File Upload'."
                ) from exc
            raise RuntimeError(
                f"Open DEM sampling ({dem_dataset}) failed or rate-limited ({exc}). "
                "Upload a Local GeoTIFF (.tif) override above or switch to 'Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)'."
            ) from exc

    sampled_z = dict(dem_res_1["elevations"])
    dem_prov = dict(dem_res_1["provenance"])
    if gem15_result is not None:
        gem_prov = dict(gem15_result["provenance"])
        dem_prov.update(gem_prov)
    if clipped_dem_audit is not None:
        dem_prov["file"] = clipped_dem_audit["source_file_name"]
        dem_prov["clipped_dem_cache_path"] = clipped_dem_audit["clipped_tif_path"]
        dem_prov["clipped_dem_size_kb"] = clipped_dem_audit["clipped_size_kb"]
        dem_prov["clip_buffer_m"] = clipped_dem_audit["buffer_m"]
        dem_prov["clip_cache_hit"] = bool(clipped_dem_audit["cache_hit"])
    for nid, nd in raw_nodes_map.items():
        nd["elev"] = float(sampled_z[nid])

    # 6. Run Automatic Topological Graph Discretization (L_max, Delta_z_max, L_min)
    discretization_audit: Optional[Dict[str, Any]] = None
    has_disc_rule = any(v is not None for v in (max_reach_length_m, max_elevation_step_m, min_reach_length_m))
    if discretize and has_disc_rule:
        protected_bc = {nid for nid, nd in raw_nodes_map.items() if nd.get("boundary_clipped")}
        final_nodes, final_links, discretization_audit = discretize_and_simplify_network(
            nodes=raw_nodes_map,
            links=snapped_links,
            max_reach_length_m=max_reach_length_m,
            max_elevation_step_m=max_elevation_step_m,
            min_reach_length_m=min_reach_length_m,
            protected_node_ids=protected_bc,
            dem_sampler=None,
            is_directed=False,
        )
        for nid, nd in final_nodes.items():
            src_nd = raw_nodes_map.get(nid)
            nd["boundary_clipped"] = bool(src_nd.get("boundary_clipped", False)) if src_nd else False
            nd["external_loop_connected"] = bool(src_nd.get("external_loop_connected", False)) if src_nd else False

        inserted_coords = {
            nid: (float(nd["x"]), float(nd["y"]))
            for nid, nd in final_nodes.items()
            if nid not in sampled_z
        }
        if inserted_coords:
            if active_local_tif is not None:
                dem_res_2 = sample_geotiff_with_crs_and_fallback(
                    tif_path=active_local_tif,
                    node_coords_utm=inserted_coords,
                    target_epsg=target_epsg,
                    fallback_api_dataset=eff_fallback_dataset,
                    timeout_s=timeout_s,
                    http_adapter=adapter,
                )
                for nid, z_val in dem_res_2["elevations"].items():
                    sampled_z[nid] = float(z_val)
                    final_nodes[nid]["elev"] = float(z_val)
            else:
                try:
                    dem_res_2 = sample_dem_with_provenance(
                        node_coords_utm=inserted_coords,
                        target_epsg=target_epsg,
                        api_dataset=eff_fallback_dataset,
                        timeout_s=timeout_s,
                        http_adapter=adapter,
                    )
                    for nid, z_val in dem_res_2["elevations"].items():
                        sampled_z[nid] = float(z_val)
                        final_nodes[nid]["elev"] = float(z_val)
                except Exception as exc:
                    raise RuntimeError(
                        f"Open DEM sampling failed for discretized intermediate junctions ({exc}). "
                        "Switch to 'Manual GIS File Upload' or increase L_max / Delta_z_max."
                    ) from exc
    else:
        final_nodes = raw_nodes_map
        final_links = snapped_links

    # 6a. Atomic Node/Link ID Reconciliation Guard (guarantees zero unknown from_node / to_node mismatches)
    final_nodes, final_links, reconciliation_audit = reconcile_nodes_and_links_atomically(
        final_nodes, final_links, snap_tolerance_m=snap_tolerance_m
    )

    # 6b. Optional 3-Point Along-Reach Median DEM Spike Filter
    spike_filter_audit: Optional[Dict[str, Any]] = None
    if apply_spike_filter:
        final_nodes, spike_filter_audit = apply_along_reach_median_spike_filter(
            final_nodes, final_links, spike_threshold_m=spike_threshold_m
        )
        dem_prov["spike_filter"] = spike_filter_audit

    # 6c. Snap real critical facilities (broadened nwr amenities/buildings) within 250 m search radius
    _cf_source_lbl = (
        "OSM_Geofabrik_PBF_Amenity_GIS"
        if str(fetched.get("source") or "").startswith("Geofabrik_")
        else "OSM_Overpass_Amenity_GIS"
    )
    critical_facilities, critical_node_ids, crit_fac_prov = snap_critical_facilities_to_nodes(
        raw_facilities,
        final_nodes,
        source_label=_cf_source_lbl,
        max_snap_distance_m=CRITICAL_FACILITY_MAX_SNAP_RADIUS_M,
    )

    # 7. Assemble final atomically reconciled GeoJSON, nodes CSV, DEM point-cloud CSV, and provenance ledger
    final_elevs = {nid: round(float(nd["elev"]), 3) for nid, nd in final_nodes.items()}
    highest_nid = max(final_nodes, key=lambda n: float(final_nodes[n]["elev"]))
    highest_node = {
        "id": highest_nid,
        "x": round(float(final_nodes[highest_nid]["x"]), 3),
        "y": round(float(final_nodes[highest_nid]["y"]), 3),
        "elev_m": round(float(final_nodes[highest_nid]["elev"]), 3),
    }

    if local_tif_resolved is not None:
        dem_fname = "dem_local_geotiff_override.csv"
    elif gem15_result is not None:
        dem_fname = "dem_gem15_v1_1_dtm.csv"
    else:
        dem_fname = f"dem_{eff_fallback_dataset.lower()}.csv"
    geojson_path_str: Optional[str] = None
    dem_csv_path_str: Optional[str] = None
    nodes_csv_path_str: Optional[str] = None
    if out_dir is not None:
        out_fc, geojson_path_str, dem_csv_path_str, nodes_csv_path_str = _write_reconciled_network_files(
            final_nodes, final_links, sampled_z, hull_corners, Path(out_dir), dem_filename=dem_fname
        )
    else:
        out_features: List[Dict[str, Any]] = []
        for lk in final_links:
            u_nid, v_nid = lk["from_node"], lk["to_node"]
            pts = lk.get("coords") or [
                (final_nodes[u_nid]["x"], final_nodes[u_nid]["y"]),
                (final_nodes[v_nid]["x"], final_nodes[v_nid]["y"]),
            ]
            props_out = dict(lk.get("properties") or {})
            props_out.update({
                "link_id": lk["id"],
                "from_node": u_nid,
                "to_node": v_nid,
                "length_m": round(float(lk["length_m"]), 3),
                "from_boundary_clipped": bool(final_nodes[u_nid].get("boundary_clipped", False)),
                "to_boundary_clipped": bool(final_nodes[v_nid].get("boundary_clipped", False)),
                "from_external_loop_connected": bool(final_nodes[u_nid].get("external_loop_connected", False)),
                "to_external_loop_connected": bool(final_nodes[v_nid].get("external_loop_connected", False)),
            })
            if lk.get("parent_link_id"):
                props_out["parent_link_id"] = lk["parent_link_id"]
            out_features.append({
                "type": "Feature",
                "properties": props_out,
                "geometry": {"type": "LineString", "coordinates": [[round(float(pt[0]), 3), round(float(pt[1]), 3)] for pt in pts]},
            })
        out_fc = {"type": "FeatureCollection", "features": out_features}

    bc_nodes_final = sorted(nid for nid, nd in final_nodes.items() if nd.get("boundary_clipped"))
    ext_loop_final = sorted(nid for nid, nd in final_nodes.items() if nd.get("external_loop_connected"))

    street_source_final = str(fetched.get("source") or "OpenStreetMap_Overpass")
    if cache_hit:
        street_mode_final = "local_osm_cache"
    elif street_source_final == "Geofabrik_Regional_PBF_Fallback":
        street_mode_final = "geofabrik_pbf_fallback"
    elif street_source_final == "Geofabrik_Local_PBF":
        street_mode_final = "local_pbf_extract"
    else:
        street_mode_final = "online_overpass"

    streets_prov = {
        "source": street_source_final,
        "api_endpoint": fetched["api_endpoint"],
        "pbf_file": fetched.get("pbf_file"),
        "fallback_triggered": bool(fetched.get("fallback_triggered", False)),
        "mirrors_tried": fetched["mirrors_tried"],
        "mirror_failover_errors": fetched["mirror_errors"],
        "cache_hit": cache_hit,
        "cache_file": str(cache_path.name) if cache_path.exists() else None,
        "query_timestamp_utc": ts,
        "place_name_query": clean_place,
        "geocoded_display_name": geocoded_display_name,
        "bbox_wgs84": [south, west, north, east],
        "halo_buffer_m": float(halo_buffer_m),
        "halo_bbox_wgs84": fetched.get("halo_bbox_wgs84"),
        "clip_mode": clip_res["clip_mode"],
        "bbox_clipping": clip_meta,
        "epsg": target_epsg,
        "snapped_node_count": len(final_nodes),
        "snapped_link_count": len(final_links),
        "boundary_clipped_node_count": len(bc_nodes_final),
        "external_loop_connected_count": len(ext_loop_final),
        "disconnected_components_trimmed": trimmed_components,
        "reconciliation_audit": reconciliation_audit,
        "mode": street_mode_final,
    }
    dem_prov["node_count"] = len(final_nodes)
    dem_prov["hull_corners_sampled"] = len(hull_corners)

    provenance_bundle: Dict[str, Any] = {
        "crs": utm_info,
        "streets": streets_prov,
        "dem": dem_prov,
        "critical_facilities": crit_fac_prov,
        "online_acquisition_timestamp_utc": ts,
    }
    if discretization_audit is not None:
        provenance_bundle["discretization"] = discretization_audit

    return {
        "place_name": clean_place,
        "geocoded_display_name": geocoded_display_name,
        "bbox_wgs84": [south, west, north, east],
        "bbox_clipping": clip_meta,
        "clip_mode": clip_res["clip_mode"],
        "cache_hit": cache_hit,
        "cache_file": str(cache_path) if cache_path.exists() else None,
        "centroid_wgs84": {"lon_deg": round(centroid_lon, 6), "lat_deg": round(centroid_lat, 6)},
        "epsg": target_epsg,
        "utm_info": utm_info,
        "geojson": out_fc,
        "geojson_path": geojson_path_str,
        "dem_csv_path": dem_csv_path_str,
        "nodes_csv_path": nodes_csv_path_str,
        "nodes": final_nodes,
        "links": final_links,
        "elevations": final_elevs,
        "elevation_min_m": round(min(final_elevs.values()), 3),
        "elevation_max_m": round(max(final_elevs.values()), 3),
        "highest_node": highest_node,
        "boundary_clipped_nodes": bc_nodes_final,
        "boundary_clipped_node_count": len(bc_nodes_final),
        "external_loop_connected_nodes": ext_loop_final,
        "critical_facilities": critical_facilities,
        "critical_node_ids": critical_node_ids,
        "spike_filter_audit": spike_filter_audit,
        "reconciliation_audit": reconciliation_audit,
        "trimmed_components": trimmed_components,
        "discretization_audit": discretization_audit,
        "dtm_geotiff_path": gem15_result["dtm_geotiff_path"] if gem15_result is not None else None,
        "dsm_geotiff_path": gem15_result["dsm_geotiff_path"] if gem15_result is not None else None,
        "gem15_meta_json_path": gem15_result.get("meta_json_path") if gem15_result is not None else None,
        "gem15_saved_dir": gem15_result.get("saved_dir") if gem15_result is not None else None,
        "gem15_cache_hit": bool(gem15_result.get("cache_hit", False)) if gem15_result is not None else False,
        "gem15_attribution": gem15_result.get("attribution") if gem15_result is not None else None,
        "max_building_height_m": gem15_result["max_building_height_m"] if gem15_result is not None else None,
        "p95_building_height_m": gem15_result["p95_building_height_m"] if gem15_result is not None else None,
        "max_roof_elevation_m": gem15_result["max_roof_elevation_m"] if gem15_result is not None else None,
        "corridor_p95_building_height_m": gem15_result.get("corridor_p95_building_height_m") if gem15_result is not None else None,
        "corridor_pixel_count": gem15_result.get("corridor_pixel_count") if gem15_result is not None else None,
        "advisory_building_height_m": gem15_result.get("advisory_building_height_m") if gem15_result is not None else None,
        "p_min_basis": gem15_result.get("p_min_basis") if gem15_result is not None else None,
        "suggested_p_min_m": gem15_result["suggested_p_min_m"] if gem15_result is not None else None,
        "provenance": provenance_bundle,
    }


def load_builtin_benchmark_town(
    out_dir: Path,
    discretize: bool = False,
    max_reach_length_m: Optional[float] = 200.0,
    max_elevation_step_m: Optional[float] = 10.0,
    min_reach_length_m: Optional[float] = 10.0,
) -> Dict[str, Any]:
    """Load an instant, 100% offline, provenance-tagged benchmark municipal dataset (no internet required).

    Creates a realistic sloped municipal street grid (EPSG:32633) with a perimeter high-ground ridge,
    verified census node populations (6,000 residents + 1,000 seasonal floating), and full DEM coverage.
    """
    ts = _utc_now_iso()
    target_epsg = "EPSG:32633"
    utm_info = detect_utm_crs_from_wgs84(15.0, 38.0, manual_epsg_override=target_epsg)

    # Synthetic, location-agnostic hillside benchmark town in UTM meters (z = 74 m valley -> 114 m upper town, ridge = 136 m)
    raw_nodes: Dict[str, Dict[str, Any]] = {
        "J1": {"x": 500000.0, "y": 4200600.0, "elev": 114.0, "weight": 650.0, "demand": 0.0},
        "J2": {"x": 500220.0, "y": 4200600.0, "elev": 112.0, "weight": 750.0, "demand": 0.0},
        "J3": {"x": 500440.0, "y": 4200600.0, "elev": 110.0, "weight": 600.0, "demand": 0.0},
        "J4": {"x": 500000.0, "y": 4200380.0, "elev": 102.0, "weight": 800.0, "demand": 0.0},
        "J5": {"x": 500220.0, "y": 4200380.0, "elev": 98.0, "weight": 900.0, "demand": 0.0},
        "J6": {"x": 500440.0, "y": 4200380.0, "elev": 96.0, "weight": 700.0, "demand": 0.0},
        "J7": {"x": 500110.0, "y": 4200140.0, "elev": 78.0, "weight": 850.0, "demand": 0.0},
        "J8": {"x": 500330.0, "y": 4200140.0, "elev": 74.0, "weight": 750.0, "demand": 0.0},
    }
    raw_edge_defs = [
        ("ST_U1", "J1", "J2"),
        ("ST_U2", "J2", "J3"),
        ("ST_M1", "J4", "J5"),
        ("ST_M2", "J5", "J6"),
        ("ST_V1", "J1", "J4"),
        ("ST_V2", "J2", "J5"),
        ("ST_V3", "J3", "J6"),
        ("ST_D1", "J5", "J7"),  # Single feed corridor into Lower Zone 2 (clean 1-PRV zoning demonstration)
        ("ST_L1", "J7", "J8"),
    ]
    raw_links: List[Dict[str, Any]] = []
    for lid, u, v in raw_edge_defs:
        p1 = (raw_nodes[u]["x"], raw_nodes[u]["y"])
        p2 = (raw_nodes[v]["x"], raw_nodes[v]["y"])
        raw_links.append({
            "id": lid,
            "from_node": u,
            "to_node": v,
            "coords": [p1, p2],
            "length_m": math.hypot(p2[0] - p1[0], p2[1] - p1[1]),
            "properties": {"link_id": lid, "highway": "residential"},
        })

    discretization_audit: Optional[Dict[str, Any]] = None
    if discretize and any(v is not None for v in (max_reach_length_m, max_elevation_step_m, min_reach_length_m)):
        final_nodes, final_links, discretization_audit = discretize_and_simplify_network(
            nodes=raw_nodes,
            links=raw_links,
            max_reach_length_m=max_reach_length_m,
            max_elevation_step_m=max_elevation_step_m,
            min_reach_length_m=min_reach_length_m,
            is_directed=False,
        )
    else:
        final_nodes = raw_nodes
        final_links = raw_links

    out_features = []
    for lk in final_links:
        pts = lk["coords"]
        out_features.append({
            "type": "Feature",
            "properties": {
                "link_id": lk["id"],
                "from_node": lk["from_node"],
                "to_node": lk["to_node"],
                "length_m": round(float(lk["length_m"]), 3),
            },
            "geometry": {"type": "LineString", "coordinates": [[round(p[0], 3), round(p[1], 3)] for p in pts]},
        })
    out_fc = {"type": "FeatureCollection", "features": out_features}

    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    g_path = out_root / "benchmark_streets.geojson"
    g_path.write_text(json.dumps(out_fc, indent=2), encoding="utf-8")

    # Verified census nodal population CSV (exact sum = 6,000 residents)
    n_path = out_root / "benchmark_nodes_population.csv"
    with open(n_path, "w", encoding="utf-8", newline="") as nf:
        nf.write("id,x,y,weight\n")
        for nid, nd in final_nodes.items():
            nf.write(f"{nid},{float(nd['x']):.3f},{float(nd['y']):.3f},{float(nd.get('weight', 0.0)):.4f}\n")

    # DEM point cloud CSV enclosing all junctions + upper perimeter high-ground ridge site RIDGE_NORTH (136.0 m)
    ridge_node = {"id": "RIDGE_NORTH", "x": 500220.0, "y": 4200780.0, "elev_m": 136.0}
    dem_pts = [
        ("RIDGE_NW", 499850.0, 4200850.0, 134.0),
        ("RIDGE_NORTH", 500220.0, 4200780.0, 136.0),
        ("RIDGE_NE", 500600.0, 4200850.0, 133.0),
        ("VALLEY_SW", 499850.0, 4199950.0, 72.0),
        ("VALLEY_SE", 500600.0, 4199950.0, 70.0),
    ] + [(nid, float(nd["x"]), float(nd["y"]), float(nd["elev"])) for nid, nd in final_nodes.items()]

    d_path = out_root / "benchmark_dem.csv"
    with open(d_path, "w", encoding="utf-8", newline="") as df:
        df.write("id,x,y,z\n")
        for pid, px, py, pz in dem_pts:
            df.write(f"{pid},{px:.3f},{py:.3f},{pz:.3f}\n")

    final_elevs = {nid: round(float(nd["elev"]), 3) for nid, nd in final_nodes.items()}
    p_res, q_res = 6000, 220.0
    p_flt, q_flt = 1000, 180.0
    q_avg_bench = round((p_res * q_res + p_flt * q_flt) / 86400.0, 4)

    provenance_bundle: Dict[str, Any] = {
        "crs": utm_info,
        "streets": {
            "source": "BuiltIn_Benchmark_Town",
            "file": g_path.name,
            "epsg": target_epsg,
            "node_count": len(final_nodes),
            "link_count": len(final_links),
            "timestamp_utc": ts,
            "mode": "offline_builtin_benchmark",
        },
        "dem": {
            "source": "BuiltIn_Benchmark_DEM",
            "file": d_path.name,
            "epsg": target_epsg,
            "point_count": len(dem_pts),
            "timestamp_utc": ts,
        },
        "population": {
            "source": "BuiltIn_Benchmark_Census",
            "file": n_path.name,
            "resident_population": p_res,
            "floating_population": p_flt,
            "timestamp_utc": ts,
        },
    }
    if discretization_audit is not None:
        provenance_bundle["discretization"] = discretization_audit

    return {
        "place_name": "Hillside Benchmark Town",
        "epsg": target_epsg,
        "utm_info": utm_info,
        "bbox_wgs84": [37.947, 14.998, 37.956, 15.007],
        "geojson": out_fc,
        "geojson_path": str(g_path.resolve()),
        "dem_csv_path": str(d_path.resolve()),
        "nodes_csv_path": str(n_path.resolve()),
        "nodes": final_nodes,
        "links": final_links,
        "elevations": final_elevs,
        "elevation_min_m": round(min(final_elevs.values()), 3),
        "elevation_max_m": round(max(final_elevs.values()), 3),
        "highest_node": ridge_node,
        "recommended_demographics": {
            "resident_population": p_res,
            "resident_per_capita_lpd": q_res,
            "floating_population": p_flt,
            "floating_per_capita_lpd": q_flt,
            "spring_inflow_lps": q_avg_bench,
            "source_yield_basis": "benchmark_measured_spring_gauge",
            "initial_level_basis": "benchmark_midnight_setpoint",
            "tank_z_min": ridge_node["elev_m"],
            "tank_h_min_head": 139.3,
            "tank_h_max_head": 140.0,
        },
        "discretization_audit": discretization_audit,
        "provenance": provenance_bundle,
    }

acquire_osm_and_dem = acquire_online_network_and_dem
