"""
WDS_UI/data_acquisition.py
==========================
Thin backwards-compatible facade preserving all historical `data_acquisition`
imports and monkeypatch targets (`requests`, `OSM_CACHE_DIR`,
`GEOFABRIK_CACHE_DIR`, `CUSTOM_STANDARDS_PATH`) while delegating non-UI spatial
logic to `WDS_Package_v2/spatial/` and UI helpers to `WDS_UI/state/` and `WDS_UI/viz/`.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Optional, Tuple

import requests  # Exposed for test monkeypatching

UI_DIR = Path(__file__).resolve().parent
_ENGINE_DIR = (UI_DIR.parent / "WDS_Package_v2").resolve()
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))

CUSTOM_STANDARDS_PATH = UI_DIR / "custom_standards.json"
OSM_CACHE_DIR = UI_DIR / ".osm_cache"
GEOFABRIK_CACHE_DIR = OSM_CACHE_DIR / "geofabrik"
_DEFAULT_GEOFABRIK_DIR = GEOFABRIK_CACHE_DIR

from hydraulics.demographics import allocate_population_with_provenance
from spatial import (
    ALLOWED_OSM_HIGHWAY_TYPES,
    BUILTIN_REGULATORY_STANDARDS,
    CRITICAL_AMENITY_OPTIONS,
    CRITICAL_AMENITY_TYPES,
    CRITICAL_BUILDING_TYPES,
    CRITICAL_FACILITY_DEDUP_RADIUS_M,
    CRITICAL_FACILITY_MAX_SNAP_RADIUS_M,
    DEM_CLIP_BUFFER_M,
    DEM_CLIPPED_CACHE_FILENAME,
    GEM15_ATTRIBUTION,
    GEM15_BASE_URL,
    GEM15_DATASET_KEY,
    GEM15_DISPLAY_LABEL,
    GEM15_EE_ASSET_ID,
    GEM15_RESOLUTION_M,
    GEM15_SIGMA_DEM_M,
    GEM15_SOURCE_NAME,
    GEOGRAPHIC_NON_METRIC_EPSG,
    GEOFABRIK_REGIONAL_EXTRACTS,
    OVERPASS_MIRRORS,
    PRESET_ALTOFONTE_SICILY,
    PRESET_DRAINAGE_UNIFIED,
    PRESET_EU_EN805,
    PRESET_ITALY_NATIONAL,
    PRESET_MANUAL_SPEC,
    PRESET_SICILY_COASTAL,
    USER_AGENT,
    _BUILTIN_STANDARD_NAMES,
    _bbox_inside_region,
    _bilinear_grid,
    _build_geojson_from_overpass_elements,
    _extract_critical_facilities_from_overpass_elements,
    _extract_largest_connected_component,
    _get_pyproj_transformer,
    _inspect_raster_resolution_m,
    _is_finite,
    _make_geotiff_point_sampler,
    _natural_node_sort_key,
    _point_in_geojson_geom,
    _point_in_ring,
    _project_geojson_polygon_to_utm,
    _sample_geotiff_raw_with_crs,
    _sample_local_geotiff,
    _utc_now_iso,
    _write_reconciled_network_files,
    apply_along_reach_median_spike_filter,
    clip_and_tag_halo_streets,
    clip_bbox_to_urban_core,
    clip_geotiff_to_bbox,
    compute_fast_file_hash,
    compute_regulatory_provenance_label,
    detect_utm_crs_from_wgs84,
    discretize_and_simplify_network,
    discretize_geojson_street_network,
    expand_bbox_wgs84_by_meters,
    extract_osm_from_pbf,
    extract_osm_street_network,
    fetch_gem15_dtm_and_dsm,
    fetch_osm_streets,
    is_gem15_dataset,
    load_builtin_benchmark_town,
    merge_citations_without_duplicates,
    parse_critical_facilities_file,
    parse_design_criteria_file,
    parse_diurnal_pattern_file,
    parse_drainage_catchment_file,
    parse_drainage_idf_file,
    project_wgs84_to_epsg,
    reconcile_nodes_and_links_atomically,
    resample_network_elevations_from_geotiff,
    sample_dem_preview_points_windowed,
    sample_dem_with_provenance,
    sample_geotiff_with_crs_and_fallback,
    snap_critical_facilities_to_nodes,
    unproject_epsg_to_wgs84,
)
from spatial.osm_acquisition import (
    _build_osm_cache_path as _core_build_osm_cache_path,
    acquire_online_network_and_dem as _core_acquire_online_network_and_dem,
    download_geofabrik_extract as _core_download_geofabrik_extract,
    list_cached_geofabrik_pbfs as _core_list_cached_geofabrik_pbfs,
    select_geofabrik_extract_for_bbox as _core_select_geofabrik_extract_for_bbox,
)
from spatial.standards import (
    delete_custom_regulatory_standard as _core_delete_custom_regulatory_standard,
    load_regulatory_standards as _core_load_regulatory_standards,
    save_custom_regulatory_standard as _core_save_custom_regulatory_standard,
)
from state.critical_facilities import reconcile_edited_critical_facilities
from viz.map_picker import resolve_map_click_pick


def _build_osm_cache_path(*args: Any, **kwargs: Any) -> Path:
    if "osm_cache_dir" in kwargs:
        osm_dir = kwargs.pop("osm_cache_dir")
        if not args and kwargs.get("cache_dir") is None:
            kwargs["cache_dir"] = osm_dir if osm_dir is not None else OSM_CACHE_DIR
    elif not args and kwargs.get("cache_dir") is None:
        kwargs["cache_dir"] = OSM_CACHE_DIR
    return _core_build_osm_cache_path(*args, **kwargs)


def list_cached_geofabrik_pbfs(*args: Any, **kwargs: Any):
    if not args and kwargs.get("geofabrik_cache_dir") is None:
        kwargs["geofabrik_cache_dir"] = GEOFABRIK_CACHE_DIR
    return _core_list_cached_geofabrik_pbfs(*args, **kwargs)


def select_geofabrik_extract_for_bbox(*args: Any, **kwargs: Any):
    if len(args) < 2 and kwargs.get("geofabrik_cache_dir") is None:
        kwargs["geofabrik_cache_dir"] = GEOFABRIK_CACHE_DIR
    return _core_select_geofabrik_extract_for_bbox(*args, **kwargs)


def download_geofabrik_extract(*args: Any, **kwargs: Any):
    if len(args) < 2 and kwargs.get("geofabrik_cache_dir") is None:
        kwargs["geofabrik_cache_dir"] = GEOFABRIK_CACHE_DIR
    return _core_download_geofabrik_extract(*args, **kwargs)


def acquire_online_network_and_dem(*args: Any, **kwargs: Any):
    if kwargs.get("osm_cache_dir") is None:
        kwargs["osm_cache_dir"] = OSM_CACHE_DIR
    if kwargs.get("geofabrik_cache_dir") is None and GEOFABRIK_CACHE_DIR != _DEFAULT_GEOFABRIK_DIR:
        kwargs["geofabrik_cache_dir"] = GEOFABRIK_CACHE_DIR
    return _core_acquire_online_network_and_dem(*args, **kwargs)


acquire_osm_and_dem = acquire_online_network_and_dem


def load_regulatory_standards(*args: Any, **kwargs: Any):
    if not args and kwargs.get("standards_path") is None:
        kwargs["standards_path"] = CUSTOM_STANDARDS_PATH
    return _core_load_regulatory_standards(*args, **kwargs)


def save_custom_regulatory_standard(*args: Any, **kwargs: Any):
    if kwargs.get("standards_path") is None:
        kwargs["standards_path"] = CUSTOM_STANDARDS_PATH
    return _core_save_custom_regulatory_standard(*args, **kwargs)


def delete_custom_regulatory_standard(*args: Any, **kwargs: Any):
    if len(args) < 2 and kwargs.get("standards_path") is None:
        kwargs["standards_path"] = CUSTOM_STANDARDS_PATH
    return _core_delete_custom_regulatory_standard(*args, **kwargs)


__all__ = [
    "requests",
    "UI_DIR",
    "CUSTOM_STANDARDS_PATH",
    "OSM_CACHE_DIR",
    "GEOFABRIK_CACHE_DIR",
    "ALLOWED_OSM_HIGHWAY_TYPES",
    "BUILTIN_REGULATORY_STANDARDS",
    "CRITICAL_AMENITY_OPTIONS",
    "CRITICAL_AMENITY_TYPES",
    "CRITICAL_BUILDING_TYPES",
    "CRITICAL_FACILITY_DEDUP_RADIUS_M",
    "CRITICAL_FACILITY_MAX_SNAP_RADIUS_M",
    "DEM_CLIP_BUFFER_M",
    "DEM_CLIPPED_CACHE_FILENAME",
    "GEM15_ATTRIBUTION",
    "GEM15_BASE_URL",
    "GEM15_DATASET_KEY",
    "GEM15_DISPLAY_LABEL",
    "GEM15_EE_ASSET_ID",
    "GEM15_RESOLUTION_M",
    "GEM15_SIGMA_DEM_M",
    "GEM15_SOURCE_NAME",
    "GEOGRAPHIC_NON_METRIC_EPSG",
    "GEOFABRIK_REGIONAL_EXTRACTS",
    "OVERPASS_MIRRORS",
    "PRESET_DRAINAGE_UNIFIED",
    "PRESET_EU_EN805",
    "PRESET_ITALY_NATIONAL",
    "PRESET_MANUAL_SPEC",
    "PRESET_SICILY_COASTAL",
    "USER_AGENT",
    "_BUILTIN_STANDARD_NAMES",
    "_bbox_inside_region",
    "_bilinear_grid",
    "_build_geojson_from_overpass_elements",
    "_build_osm_cache_path",
    "_extract_critical_facilities_from_overpass_elements",
    "_extract_largest_connected_component",
    "_get_pyproj_transformer",
    "_inspect_raster_resolution_m",
    "_is_finite",
    "_make_geotiff_point_sampler",
    "_natural_node_sort_key",
    "_point_in_geojson_geom",
    "_point_in_ring",
    "_project_geojson_polygon_to_utm",
    "_sample_geotiff_raw_with_crs",
    "_sample_local_geotiff",
    "_utc_now_iso",
    "_write_reconciled_network_files",
    "acquire_online_network_and_dem",
    "acquire_osm_and_dem",
    "allocate_population_with_provenance",
    "apply_along_reach_median_spike_filter",
    "clip_and_tag_halo_streets",
    "clip_bbox_to_urban_core",
    "clip_geotiff_to_bbox",
    "compute_fast_file_hash",
    "compute_regulatory_provenance_label",
    "delete_custom_regulatory_standard",
    "detect_utm_crs_from_wgs84",
    "discretize_and_simplify_network",
    "discretize_geojson_street_network",
    "download_geofabrik_extract",
    "expand_bbox_wgs84_by_meters",
    "extract_osm_from_pbf",
    "extract_osm_street_network",
    "fetch_gem15_dtm_and_dsm",
    "fetch_osm_streets",
    "is_gem15_dataset",
    "list_cached_geofabrik_pbfs",
    "load_builtin_benchmark_town",
    "load_regulatory_standards",
    "merge_citations_without_duplicates",
    "parse_critical_facilities_file",
    "parse_design_criteria_file",
    "parse_diurnal_pattern_file",
    "parse_drainage_catchment_file",
    "parse_drainage_idf_file",
    "project_wgs84_to_epsg",
    "reconcile_edited_critical_facilities",
    "reconcile_nodes_and_links_atomically",
    "resample_network_elevations_from_geotiff",
    "resolve_map_click_pick",
    "sample_dem_preview_points_windowed",
    "sample_dem_with_provenance",
    "sample_geotiff_with_crs_and_fallback",
    "save_custom_regulatory_standard",
    "select_geofabrik_extract_for_bbox",
    "snap_critical_facilities_to_nodes",
    "unproject_epsg_to_wgs84",
]
