"""Headless GIS/DEM spatial intake orchestration across online fetch, GeoTIFF resample, and benchmark town."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .dem import (
    DEM_CLIP_BUFFER_M,
    _sample_geotiff_raw_with_crs,
    resample_network_elevations_from_geotiff,
)
from .http_adapter import HttpAdapter, resolve_http_adapter
from .osm_acquisition import acquire_online_network_and_dem, load_builtin_benchmark_town


def compute_initial_tank_heads(tank_z_min_m: float, tank_h_max_m: float = 4.0) -> Tuple[float, float]:
    """Compute steady Peak/Min boundary heads [H_min, H_max] inside [z_min + h_min, z_min + h_max]."""
    z_min = float(tank_z_min_m)
    h_max = float(tank_h_max_m)
    h_min_head = round(z_min + max(h_max - 0.7, 0.5), 2)
    h_max_head = round(z_min + h_max, 2)
    return h_min_head, h_max_head


def compute_upstream_source_offset(
    hi_node: Mapping[str, Any],
    nodes_dict: Optional[Mapping[str, Mapping[str, Any]]],
    offset_m: float = 20.0,
    dem_tif_path: Optional[Union[Path, str]] = None,
    target_epsg: Optional[str] = None,
) -> Tuple[float, float, float]:
    """Offset reservoir R1 along the outward bearing from the highest junction so L(P_FEED) > 0."""
    hx = float(hi_node["x"])
    hy = float(hi_node["y"])
    hz = float(hi_node["elev_m"])
    xs_n = [float(nd["x"]) for nd in (nodes_dict or {}).values() if isinstance(nd, Mapping) and nd.get("x") is not None]
    ys_n = [float(nd["y"]) for nd in (nodes_dict or {}).values() if isinstance(nd, Mapping) and nd.get("y") is not None]
    if xs_n and ys_n:
        cx = sum(xs_n) / len(xs_n)
        cy = sum(ys_n) / len(ys_n)
        dx, dy = hx - cx, hy - cy
        mag = math.hypot(dx, dy)
        ux, uy = (dx / mag, dy / mag) if mag > 1e-3 else (0.0, 1.0)
    else:
        ux, uy = (0.0, 1.0)
    rx = round(hx + float(offset_m) * ux, 3)
    ry = round(hy + float(offset_m) * uy, 3)
    rz = hz
    if dem_tif_path and Path(dem_tif_path).exists() and Path(dem_tif_path).suffix.lower() in {".tif", ".tiff"}:
        try:
            el_map, _, _ = _sample_geotiff_raw_with_crs(
                Path(dem_tif_path), {"R1": (rx, ry)}, target_epsg=target_epsg
            )
            if "R1" in el_map:
                rz = round(float(el_map["R1"]), 3)
        except Exception:
            pass
    return rx, ry, rz


def build_network_preview_rows(
    nodes: Mapping[str, Mapping[str, Any]],
    links: Sequence[Mapping[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build rounded node and link preview records from reconciled UTM Baseline Network dicts."""
    nodes_preview = [
        {
            "node_id": nid,
            "x": round(float(nd["x"]), 2),
            "y": round(float(nd["y"]), 2),
            "elev_m": round(float(nd["elev"]), 2),
        }
        for nid, nd in nodes.items()
    ]
    links_preview: List[Dict[str, Any]] = []
    for lk in links:
        if lk.get("from_node") not in nodes or lk.get("to_node") not in nodes:
            continue
        row: Dict[str, Any] = {
            "link_id": lk["id"],
            "x1": round(float(nodes[lk["from_node"]]["x"]), 2),
            "y1": round(float(nodes[lk["from_node"]]["y"]), 2),
            "x2": round(float(nodes[lk["to_node"]]["x"]), 2),
            "y2": round(float(nodes[lk["to_node"]]["y"]), 2),
            "length_m": round(float(lk["length_m"]), 2),
        }
        pts = lk.get("coords")
        if pts and len(pts) >= 2:
            row["coords"] = [[round(float(pt[0]), 2), round(float(pt[1]), 2)] for pt in pts]
        links_preview.append(row)
    return nodes_preview, links_preview


def _resolve_online_place_name(
    place_name: Optional[str],
    bbox_wgs84: Optional[Tuple[float, float, float, float]],
    municipality_fallback: Optional[str] = None,
) -> Optional[str]:
    """Resolve explicit place_name or fall back cleanly to municipality when no bbox is given."""
    resolved_place = (place_name or "").strip()
    if not resolved_place and bbox_wgs84 is None:
        muni_cand = (municipality_fallback or "").strip()
        if muni_cand and muni_cand.lower() != "target municipality":
            resolved_place = muni_cand
        else:
            raise ValueError(
                "Enter a city in 'Study Area Place Name' or 'Municipality / city name *', "
                "supply a valid WGS84 bounding box, or click 'Load Built-in Demo Town (No Internet Required)'."
            )
    return resolved_place or None


@dataclass(frozen=True)
class SpatialIntakeResult:
    """Structured headless output from online acquisition, GeoTIFF resample, or benchmark intake."""

    mode: str
    epsg: str
    place_name: Optional[str]
    utm_info: Optional[Dict[str, Any]]
    geojson_path: Optional[str]
    nodes_csv_path: Optional[str]
    dem_csv_path: Optional[str]
    nodes: Dict[str, Dict[str, Any]]
    links: List[Dict[str, Any]]
    nodes_preview: List[Dict[str, Any]]
    links_preview: List[Dict[str, Any]]
    elevation_min_m: float
    elevation_max_m: float
    highest_node: Dict[str, Any]
    tank_x: Optional[float]
    tank_y: Optional[float]
    tank_z_min: float
    tank_h_min_head: float
    tank_h_max_head: float
    sources: List[Dict[str, Any]]
    provenance: Dict[str, Any]
    clip_info: Optional[Dict[str, Any]] = None
    clipped_dem_override_path: Optional[str] = None
    critical_facilities: List[Dict[str, Any]] = field(default_factory=list)
    critical_node_ids: List[str] = field(default_factory=list)
    boundary_clipped_node_count: int = 0
    spike_filter_audit: Optional[Dict[str, Any]] = None
    discretization_audit: Optional[Dict[str, Any]] = None
    recommended_demographics: Optional[Dict[str, Any]] = None
    alloc_method: Optional[str] = None
    dtm_geotiff_path: Optional[str] = None
    dsm_geotiff_path: Optional[str] = None
    gem15_meta_json_path: Optional[str] = None
    gem15_saved_dir: Optional[str] = None
    gem15_cache_hit: bool = False
    gem15_attribution: Optional[str] = None
    max_building_height_m: Optional[float] = None
    p95_building_height_m: Optional[float] = None
    max_roof_elevation_m: Optional[float] = None
    corridor_p95_building_height_m: Optional[float] = None
    corridor_pixel_count: Optional[int] = None
    advisory_building_height_m: Optional[float] = None
    p_min_basis: Optional[str] = None
    suggested_p_min_m: Optional[float] = None
    summary_result: Dict[str, Any] = field(default_factory=dict)


class SpatialIntakeWorkflow:
    """Headless orchestrator unifying online OSM/DEM acquisition, GeoTIFF resampling, and benchmark intake."""

    def __init__(self, http_adapter: Optional[HttpAdapter] = None) -> None:
        self.http_adapter: HttpAdapter = resolve_http_adapter(http_adapter)

    def acquire_online(
        self,
        *,
        place_name: Optional[str] = None,
        municipality_fallback: Optional[str] = None,
        bbox_wgs84: Optional[Tuple[float, float, float, float]] = None,
        dem_dataset: str = "copernicus_glo30",
        local_geotiff_path: Optional[Union[Path, str]] = None,
        local_pbf_path: Optional[Union[Path, str]] = None,
        geofabrik_cache_dir: Optional[Path] = None,
        osm_cache_dir: Optional[Path] = None,
        discretize: bool = True,
        max_reach_length_m: Optional[float] = 200.0,
        max_elevation_step_m: Optional[float] = 10.0,
        min_reach_length_m: Optional[float] = 10.0,
        snap_tolerance_m: float = 2.0,
        urban_core_km: float = 2.5,
        use_admin_polygon: bool = False,
        halo_buffer_m: float = 250.0,
        apply_spike_filter: bool = True,
        spike_threshold_m: float = 5.0,
        fetch_critical_facilities: bool = True,
        bypass_osm_cache: bool = False,
        out_dir: Optional[Path] = None,
        use_ee: bool = False,
        ee_project: Optional[str] = None,
        persistent_dir: Optional[Union[Path, str]] = None,
        project_slug: Optional[str] = None,
        tank_h_max_m: float = 4.0,
        existing_provenance: Optional[Mapping[str, Any]] = None,
    ) -> SpatialIntakeResult:
        """Acquire OSM road centerlines, critical facilities, and DEM elevations headlessly."""
        resolved_place = _resolve_online_place_name(place_name, bbox_wgs84, municipality_fallback)
        src_tif = str(local_geotiff_path) if local_geotiff_path else None
        acq = acquire_online_network_and_dem(
            place_name=resolved_place,
            bbox_wgs84=bbox_wgs84,
            dem_dataset=dem_dataset,
            local_geotiff_path=src_tif,
            local_pbf_path=local_pbf_path or None,
            geofabrik_cache_dir=geofabrik_cache_dir,
            osm_cache_dir=osm_cache_dir,
            discretize=discretize,
            max_reach_length_m=max_reach_length_m,
            max_elevation_step_m=max_elevation_step_m,
            min_reach_length_m=min_reach_length_m,
            snap_tolerance_m=snap_tolerance_m,
            urban_core_km=urban_core_km,
            use_admin_polygon=use_admin_polygon,
            halo_buffer_m=halo_buffer_m,
            apply_spike_filter=apply_spike_filter,
            spike_threshold_m=spike_threshold_m,
            fetch_critical_facilities=fetch_critical_facilities,
            bypass_osm_cache=bypass_osm_cache,
            out_dir=out_dir,
            use_ee=use_ee,
            ee_project=ee_project,
            persistent_dir=persistent_dir,
            project_slug=project_slug,
            http_adapter=self.http_adapter,
        )

        hi = acq["highest_node"]
        h_min_head, h_max_head = compute_initial_tank_heads(float(hi["elev_m"]), tank_h_max_m)
        prov_copy = dict(existing_provenance or {})
        prov_copy.update(acq["provenance"])

        dem_p_acq = acq["provenance"].get("dem") or {}
        clipped_path = dem_p_acq.get("clipped_dem_cache_path")
        clip_info: Optional[Dict[str, Any]] = None
        if clipped_path:
            src_size_kb = (
                round(Path(src_tif).stat().st_size / 1024.0, 2)
                if (src_tif and Path(src_tif).exists())
                else float(dem_p_acq.get("clipped_dem_size_kb", 0.0))
            )
            clip_info = {
                "clipped_tif_path": str(clipped_path),
                "source_size_kb": src_size_kb,
                "clipped_size_kb": float(dem_p_acq.get("clipped_dem_size_kb", 0.0)),
                "buffer_m": float(dem_p_acq.get("clip_buffer_m", DEM_CLIP_BUFFER_M)),
                "cache_hit": bool(dem_p_acq.get("clip_cache_hit", False)),
            }

        rx, ry, rz = compute_upstream_source_offset(
            hi,
            acq["nodes"],
            offset_m=20.0,
            dem_tif_path=clipped_path or acq.get("dtm_geotiff_path") or src_tif,
            target_epsg=acq["epsg"],
        )
        sources = [{
            "id": "R1",
            "x": rx,
            "y": ry,
            "elev_m": rz,
            "min_head_m": h_min_head,
            "max_head_m": h_max_head,
        }]
        nodes_preview, links_preview = build_network_preview_rows(acq["nodes"], acq["links"])
        crit_facs = list(acq.get("critical_facilities") or [])
        crit_nids = list(acq.get("critical_node_ids") or [])
        bc_count = int(acq.get("boundary_clipped_node_count", 0))

        summary_result: Dict[str, Any] = {
            "epsg": acq["epsg"],
            "place_name": acq["place_name"] or "Custom WGS84 BBox",
            "bbox_wgs84": acq["bbox_wgs84"],
            "bbox_clipping": acq.get("bbox_clipping"),
            "clip_mode": acq.get("clip_mode", "urban_core_bbox"),
            "cache_hit": bool(acq.get("cache_hit", False)),
            "node_count": len(acq["nodes"]),
            "link_count": len(acq["links"]),
            "boundary_clipped_node_count": bc_count,
            "critical_facilities_count": len(crit_facs),
            "elevation_min_m": acq["elevation_min_m"],
            "elevation_max_m": acq["elevation_max_m"],
            "dem_source": acq["provenance"]["dem"]["source"],
            "street_source": acq["provenance"]["streets"].get("source", "OpenStreetMap_Overpass"),
            "pbf_file": acq["provenance"]["streets"].get("pbf_file"),
            "overpass_mirror": acq["provenance"]["streets"].get("api_endpoint"),
            "highest_node": hi,
            "discretization_audit": acq["discretization_audit"],
            "nodes_preview": nodes_preview,
            "links_preview": links_preview,
        }
        if acq.get("max_building_height_m") is not None:
            summary_result.update({
                "dtm_geotiff_path": acq.get("dtm_geotiff_path"),
                "dsm_geotiff_path": acq.get("dsm_geotiff_path"),
                "gem15_meta_json_path": acq.get("gem15_meta_json_path"),
                "gem15_saved_dir": acq.get("gem15_saved_dir"),
                "gem15_cache_hit": bool(acq.get("gem15_cache_hit", False)),
                "gem15_attribution": acq.get("gem15_attribution"),
                "max_building_height_m": acq.get("max_building_height_m"),
                "p95_building_height_m": acq.get("p95_building_height_m"),
                "max_roof_elevation_m": acq.get("max_roof_elevation_m"),
                "corridor_p95_building_height_m": acq.get("corridor_p95_building_height_m"),
                "corridor_pixel_count": acq.get("corridor_pixel_count"),
                "advisory_building_height_m": acq.get("advisory_building_height_m"),
                "p_min_basis": acq.get("p_min_basis"),
                "suggested_p_min_m": acq.get("suggested_p_min_m"),
            })

        return SpatialIntakeResult(
            mode="online",
            epsg=acq["epsg"],
            place_name=acq.get("place_name"),
            utm_info=acq.get("utm_info"),
            geojson_path=acq.get("geojson_path"),
            nodes_csv_path=acq.get("nodes_csv_path"),
            dem_csv_path=acq.get("dem_csv_path"),
            nodes=acq["nodes"],
            links=acq["links"],
            nodes_preview=nodes_preview,
            links_preview=links_preview,
            elevation_min_m=float(acq["elevation_min_m"]),
            elevation_max_m=float(acq["elevation_max_m"]),
            highest_node=hi,
            tank_x=float(hi["x"]),
            tank_y=float(hi["y"]),
            tank_z_min=float(hi["elev_m"]),
            tank_h_min_head=h_min_head,
            tank_h_max_head=h_max_head,
            sources=sources,
            provenance=prov_copy,
            clip_info=clip_info,
            clipped_dem_override_path=str(clipped_path) if clipped_path else None,
            critical_facilities=crit_facs,
            critical_node_ids=crit_nids,
            boundary_clipped_node_count=bc_count,
            spike_filter_audit=acq.get("spike_filter_audit"),
            discretization_audit=acq.get("discretization_audit"),
            alloc_method="incident_pipe_length",
            dtm_geotiff_path=acq.get("dtm_geotiff_path"),
            dsm_geotiff_path=acq.get("dsm_geotiff_path"),
            gem15_meta_json_path=acq.get("gem15_meta_json_path"),
            gem15_saved_dir=acq.get("gem15_saved_dir"),
            gem15_cache_hit=bool(acq.get("gem15_cache_hit", False)),
            gem15_attribution=acq.get("gem15_attribution"),
            max_building_height_m=acq.get("max_building_height_m"),
            p95_building_height_m=acq.get("p95_building_height_m"),
            max_roof_elevation_m=acq.get("max_roof_elevation_m"),
            corridor_p95_building_height_m=acq.get("corridor_p95_building_height_m"),
            corridor_pixel_count=acq.get("corridor_pixel_count"),
            advisory_building_height_m=acq.get("advisory_building_height_m"),
            p_min_basis=acq.get("p_min_basis"),
            suggested_p_min_m=acq.get("suggested_p_min_m"),
            summary_result=summary_result,
        )

    def resample_geotiff(
        self,
        *,
        tif_path: Union[Path, str],
        nodes: Dict[str, Dict[str, Any]],
        links: List[Dict[str, Any]],
        target_epsg: str,
        tank_xy: Optional[Tuple[float, float]] = None,
        existing_sources: Optional[Sequence[Mapping[str, Any]]] = None,
        fallback_api_dataset: Optional[str] = "copernicus_glo30",
        apply_spike_filter: bool = False,
        spike_threshold_m: float = 5.0,
        snap_tolerance_m: float = 2.0,
        out_dir: Optional[Path] = None,
        tank_h_max_m: float = 4.0,
        existing_provenance: Optional[Mapping[str, Any]] = None,
        existing_summary_result: Optional[Mapping[str, Any]] = None,
        clip_meta: Optional[Mapping[str, Any]] = None,
        clip_elapsed_s: Optional[float] = None,
    ) -> SpatialIntakeResult:
        """Re-sample elevations once from a GeoTIFF onto an acquired network (zero redundant DEM pass)."""
        sources_list = [dict(row) for row in (existing_sources or [])]
        sources_xy_map: Dict[str, Tuple[float, float]] = {}
        for row in sources_list:
            sid = str(row.get("id") or "R1").strip()
            xv, yv = row.get("x"), row.get("y")
            if xv is not None and yv is not None:
                try:
                    xf, yf = float(xv), float(yv)
                    if math.isfinite(xf) and math.isfinite(yf):
                        sources_xy_map[sid] = (xf, yf)
                except (TypeError, ValueError):
                    pass

        resamp = resample_network_elevations_from_geotiff(
            tif_path=tif_path,
            nodes=nodes,
            links=links,
            target_epsg=target_epsg,
            tank_xy=tank_xy,
            sources_xy=sources_xy_map,
            fallback_api_dataset=fallback_api_dataset,
            apply_spike_filter=apply_spike_filter,
            spike_threshold_m=spike_threshold_m,
            snap_tolerance_m=snap_tolerance_m,
            out_dir=out_dir,
            http_adapter=self.http_adapter,
        )

        dem_prov = resamp["provenance"].get("dem") or {}
        clip_info: Optional[Dict[str, Any]] = None
        clipped_override: Optional[str] = None
        if clip_meta is not None:
            dem_prov["file"] = clip_meta["source_file_name"]
            dem_prov["clipped_dem_cache_path"] = clip_meta["clipped_tif_path"]
            dem_prov["clipped_dem_size_kb"] = clip_meta["clipped_size_kb"]
            clip_info = dict(clip_meta)
            if clip_elapsed_s is not None:
                clip_info["elapsed_s"] = clip_elapsed_s
            if clip_meta.get("clipped_tif_path"):
                clipped_override = str(clip_meta["clipped_tif_path"])
        elif dem_prov.get("clipped_dem_cache_path"):
            clipped_override = str(dem_prov["clipped_dem_cache_path"])
            src_tif_p = Path(tif_path)
            src_size_kb = (
                round(src_tif_p.stat().st_size / 1024.0, 2)
                if src_tif_p.exists()
                else float(dem_prov.get("clipped_dem_size_kb", 0.0))
            )
            clip_info = {
                "clipped_tif_path": clipped_override,
                "source_size_kb": src_size_kb,
                "clipped_size_kb": float(dem_prov.get("clipped_dem_size_kb", 0.0)),
                "buffer_m": float(dem_prov.get("clip_buffer_m", DEM_CLIP_BUFFER_M)),
                "cache_hit": bool(dem_prov.get("clip_cache_hit", False)),
            }

        hi = resamp["highest_node"]
        new_tk_z = float(resamp["tank_elev_m"]) if resamp.get("tank_elev_m") is not None else float(hi["elev_m"])
        h_min_hd, h_max_hd = compute_initial_tank_heads(new_tk_z, tank_h_max_m)

        prov_copy = dict(existing_provenance or {})
        prov_copy["dem"] = dem_prov

        updated_sources: List[Dict[str, Any]] = []
        for srow in sources_list:
            row_copy = dict(srow)
            sid = str(row_copy.get("id") or "R1").strip()
            if sid in resamp["source_elevs"]:
                sz_v = float(resamp["source_elevs"][sid])
                s_hmin, s_hmax = compute_initial_tank_heads(sz_v, tank_h_max_m)
                row_copy["elev_m"] = sz_v
                row_copy["min_head_m"] = s_hmin
                row_copy["max_head_m"] = s_hmax
            updated_sources.append(row_copy)

        nodes_preview, links_preview = build_network_preview_rows(resamp["nodes"], resamp["links"])
        summary_result = dict(existing_summary_result or {})
        summary_result.update({
            "epsg": resamp["epsg"],
            "node_count": len(resamp["nodes"]),
            "link_count": len(resamp["links"]),
            "elevation_min_m": resamp["elevation_min_m"],
            "elevation_max_m": resamp["elevation_max_m"],
            "dem_source": dem_prov["source"],
            "highest_node": hi,
            "nodes_preview": nodes_preview,
            "links_preview": links_preview,
        })

        return SpatialIntakeResult(
            mode="resample_geotiff",
            epsg=resamp["epsg"],
            place_name=summary_result.get("place_name"),
            utm_info=None,
            geojson_path=resamp.get("geojson_path"),
            nodes_csv_path=resamp.get("nodes_csv_path"),
            dem_csv_path=resamp.get("dem_csv_path"),
            nodes=resamp["nodes"],
            links=resamp["links"],
            nodes_preview=nodes_preview,
            links_preview=links_preview,
            elevation_min_m=float(resamp["elevation_min_m"]),
            elevation_max_m=float(resamp["elevation_max_m"]),
            highest_node=hi,
            tank_x=tank_xy[0] if tank_xy is not None else None,
            tank_y=tank_xy[1] if tank_xy is not None else None,
            tank_z_min=new_tk_z,
            tank_h_min_head=h_min_hd,
            tank_h_max_head=h_max_hd,
            sources=updated_sources,
            provenance=prov_copy,
            clip_info=clip_info,
            clipped_dem_override_path=clipped_override,
            spike_filter_audit=resamp.get("spike_filter_audit"),
            summary_result=summary_result,
        )

    def load_builtin_benchmark(
        self,
        *,
        out_dir: Path,
        discretize: bool = False,
        max_reach_length_m: Optional[float] = 200.0,
        max_elevation_step_m: Optional[float] = 10.0,
        min_reach_length_m: Optional[float] = 10.0,
        existing_provenance: Optional[Mapping[str, Any]] = None,
    ) -> SpatialIntakeResult:
        """Load the offline built-in benchmark municipal dataset headlessly."""
        bench = load_builtin_benchmark_town(
            out_dir=Path(out_dir),
            discretize=discretize,
            max_reach_length_m=max_reach_length_m,
            max_elevation_step_m=max_elevation_step_m,
            min_reach_length_m=min_reach_length_m,
        )
        hi = bench["highest_node"]
        rec = bench["recommended_demographics"]
        prov_copy = dict(existing_provenance or {})
        prov_copy.update(bench["provenance"])

        nodes_preview, links_preview = build_network_preview_rows(bench["nodes"], bench["links"])
        rx, ry, _ = compute_upstream_source_offset(hi, bench["nodes"], offset_m=20.0)
        sources = [{
            "id": "R1",
            "x": rx,
            "y": ry,
            "elev_m": float(rec["tank_z_min"]),
            "min_head_m": float(rec["tank_h_min_head"]),
            "max_head_m": float(rec["tank_h_max_head"]),
        }]

        summary_result: Dict[str, Any] = {
            "epsg": bench["epsg"],
            "place_name": bench["place_name"],
            "bbox_wgs84": bench["bbox_wgs84"],
            "node_count": len(bench["nodes"]),
            "link_count": len(bench["links"]),
            "elevation_min_m": bench["elevation_min_m"],
            "elevation_max_m": bench["elevation_max_m"],
            "dem_source": "BuiltIn_Benchmark_DEM",
            "highest_node": hi,
            "discretization_audit": bench["discretization_audit"],
            "nodes_preview": nodes_preview,
            "links_preview": links_preview,
        }

        return SpatialIntakeResult(
            mode="benchmark",
            epsg=bench["epsg"],
            place_name=bench["place_name"],
            utm_info=bench.get("utm_info"),
            geojson_path=bench.get("geojson_path"),
            nodes_csv_path=bench.get("nodes_csv_path"),
            dem_csv_path=bench.get("dem_csv_path"),
            nodes=bench["nodes"],
            links=bench["links"],
            nodes_preview=nodes_preview,
            links_preview=links_preview,
            elevation_min_m=float(bench["elevation_min_m"]),
            elevation_max_m=float(bench["elevation_max_m"]),
            highest_node=hi,
            tank_x=float(hi["x"]),
            tank_y=float(hi["y"]),
            tank_z_min=float(rec["tank_z_min"]),
            tank_h_min_head=float(rec["tank_h_min_head"]),
            tank_h_max_head=float(rec["tank_h_max_head"]),
            sources=sources,
            provenance=prov_copy,
            discretization_audit=bench.get("discretization_audit"),
            recommended_demographics=dict(rec),
            alloc_method="proportional_weights",
            summary_result=summary_result,
        )


__all__ = [
    "SpatialIntakeResult",
    "SpatialIntakeWorkflow",
    "build_network_preview_rows",
    "compute_initial_tank_heads",
    "compute_upstream_source_offset",
]
