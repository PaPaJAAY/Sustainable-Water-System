"""Tab 1 renderer — Project identity, CRS/UTM, GIS/OSM/DEM ingestion, discretization & D_init."""
from __future__ import annotations

import copy
import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import altair as alt
import pandas as pd
import streamlit as st

import data_acquisition
import drainage
import hydraulics_sizing
import network_remediator
import solver_backends
from services import (
    DEM_LIBRARY_DIR,
    ENGINE_DIR,
    MODE_FULL_CYCLE,
    SPATIAL_MODE_AUTO,
    SPATIAL_MODE_MANUAL,
    UPLOADS_DIR,
    WORKSPACE_RUNS_DIR,
    _active_dem_cache_dir,
    _extract_candidate_nodes_utm,
    _extract_dem_points_and_bbox,
    _is_inside_dir,
    _preclip_geotiff_for_active_study,
    _slugify,
    parse_uploaded_network,
    save_uploaded_bytes,
)
from spatial.gis_io import _natural_node_sort_key
from spatial.intake_workflow import SpatialIntakeResult, SpatialIntakeWorkflow
from state import (
    LiveWorkspaceSnapshot,
    _default_sources_df,
    _sync_auto_tank_from_tab1,
    _sync_edited_critical_facilities_df,
    _sync_tank_xy_from_tab1,
    build_config_from_state,
    build_drainage_config_from_state,
    compute_wds_drainage_sync_sig,
    data_editor_has_edits,
    evaluate_crs_metric_status,
    evaluate_live_network_construction,
    sync_output_dir_for_municipality,
)
from viz import render_interactive_terrain_picker


def _build_pending_intake_updates(
    res: SpatialIntakeResult,
    existing_sources_df: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """Map a headless SpatialIntakeResult onto common Tab 1 session_state updates."""
    if not res.sources and isinstance(existing_sources_df, pd.DataFrame):
        sources_df = existing_sources_df.copy()
    else:
        sources_df = _default_sources_df(res.sources)
    gem15_stats: Optional[Dict[str, Any]] = None
    if res.max_building_height_m is not None:
        gem15_stats = {
            "dtm_geotiff_path": res.dtm_geotiff_path,
            "dsm_geotiff_path": res.dsm_geotiff_path,
            "meta_json_path": res.gem15_meta_json_path,
            "saved_dir": res.gem15_saved_dir or (str(Path(res.dsm_geotiff_path).parent) if res.dsm_geotiff_path else None),
            "cache_hit": bool(res.gem15_cache_hit),
            "attribution": res.gem15_attribution or data_acquisition.GEM15_ATTRIBUTION,
            "max_building_height_m": float(res.max_building_height_m),
            "p95_building_height_m": float(res.p95_building_height_m) if res.p95_building_height_m is not None else float(res.max_building_height_m),
            "max_roof_elevation_m": float(res.max_roof_elevation_m) if res.max_roof_elevation_m is not None else float(res.elevation_max_m),
            "corridor_p95_building_height_m": getattr(res, "corridor_p95_building_height_m", None),
            "corridor_pixel_count": getattr(res, "corridor_pixel_count", None),
            "advisory_building_height_m": getattr(res, "advisory_building_height_m", None),
            "p_min_basis": getattr(res, "p_min_basis", None),
            "suggested_p_min_m": float(res.suggested_p_min_m) if res.suggested_p_min_m is not None else round(float(res.max_building_height_m) + 5.0, 3),
        }
    return {
        "gis_links_path": res.geojson_path,
        "gis_links_name": Path(res.geojson_path).name if res.geojson_path else "",
        "gis_nodes_path": res.nodes_csv_path,
        "gis_nodes_name": Path(res.nodes_csv_path).name if res.nodes_csv_path else "",
        "gis_dem_path": res.dem_csv_path,
        "gis_dem_name": Path(res.dem_csv_path).name if res.dem_csv_path else "",
        "pop_alloc_preview": None,
        "auto_acq_nodes": res.nodes,
        "auto_acq_links": res.links,
        "tank_z_min": res.tank_z_min,
        "gis_tank_z_from_dem": False,
        "tank_h_min_head": res.tank_h_min_head,
        "tank_h_max_head": res.tank_h_max_head,
        "gis_sources_df": sources_df,
        "data_provenance": res.provenance,
        "auto_acq_error": "",
        "auto_acq_result": res.summary_result,
        "gem15_building_stats": gem15_stats,
    }


def render_tab1_gis_intake(
    live_state_global: Dict[str, Any],
    snapshot: Optional[LiveWorkspaceSnapshot] = None,
) -> Dict[str, Any]:
    st.header("Project & GIS setup", icon=":material/map:", anchor=False)

    if str(st.session_state.get("proj_municipality") or "").strip().lower() == "altofonte":
        with st.container(border=True):
            st.markdown("**Altofonte (PA, Sicily) — Official Territorial & Regulatory Identity**")
            with st.container(horizontal=True):
                st.badge("ISTAT 082005", icon=":material/badge:", color="blue")
                st.badge("ATO 1 Palermo", icon=":material/account_balance:", color="blue")
                st.badge("Aqueduct 19PA00AQ0005 / 19PA00AQ0085", icon=":material/water_drop:", color="green")
                st.badge("EPSG:32632 (TINITALY 10 m)", icon=":material/map:", color="green")
                st.badge("D.Lgs. 152/2006 Art. 94: 10 / 200 / 1,000 m", icon=":material/shield:", color="orange")
            st.caption(
                "Basins: **Oreto (R 19 039)** & **Monti di Palermo (R19MP)** · "
                "Tribunale Regionale delle Acque Pubbliche di Palermo (R.D. 1775/1933 Art. 138)."
            )

    # ---- STEP 1: CRS/UTM & Raw GIS Ingestion ----
    with st.container(border=True):
        st.subheader("Step 1 — Identity, projected CRS & spatial intake", anchor=False)
        col_meta, col_gis = st.columns([1.0, 1.15], gap="large")

        with col_meta:
            st.text_input("Project title", key="proj_title")
            c_m1, c_m2 = st.columns(2)
            with c_m1:
                st.text_input(
                    "Municipality / city name *",
                    key="proj_municipality",
                    on_change=sync_output_dir_for_municipality,
                )
            with c_m2:
                st.text_input("Author / engineering team", key="proj_author")

            st.text_input(
                "Target projected CRS / UTM EPSG *",
                key="proj_crs_epsg",
                help="Planar metric CRS required (e.g., EPSG:32633 UTM 33N or EPSG:32618 UTM 18N). Geographic degree CRSs like EPSG:4326 are rejected.",
            )

            out_path_check = Path(st.session_state["output_dir_str"]).resolve() if st.session_state["output_dir_str"].strip() else WORKSPACE_RUNS_DIR
            if _is_inside_dir(out_path_check, ENGINE_DIR):
                st.error(
                    "Output directory cannot be placed inside `WDS_Package_v2/`. "
                    "Choose a folder inside `WDS_UI/workspace_runs/` or another external path.",
                    title="Engine isolation rule violation",
                )

            with st.expander("Output folder, regulatory citations & assumptions", icon=":material/description:", expanded=False):
                st.text_input(
                    "Output run directory (isolated outside WDS_Package_v2/)",
                    key="output_dir_str",
                    help="Generated models, SWMM verification, 300 DPI figures, and reports are written here.",
                )

                # Quick Multi-Standard Regulatory Citation Preset Inserter right above Documented project assumptions
                reg_lib_t1 = data_acquisition.load_regulatory_standards()
                cit_preset_map: Dict[str, List[str]] = {}
                for sname, sentry in reg_lib_t1.items():
                    if sentry.get("scope") != "manual":
                        cit_preset_map[sname] = list(sentry.get("citation_lines") or [sentry.get("citation_rationale", "")])
                cit_opts = list(cit_preset_map.keys())
                cur_cit_sel = st.session_state.get("tab1_citation_presets_multiselect")
                if not isinstance(cur_cit_sel, list):
                    st.session_state["tab1_citation_presets_multiselect"] = [cit_opts[0]] if cit_opts else []
                else:
                    valid_sel = [nm for nm in cur_cit_sel if nm in cit_opts]
                    if len(valid_sel) != len(cur_cit_sel):
                        st.session_state["tab1_citation_presets_multiselect"] = valid_sel
                cp1, cp2 = st.columns([1.05, 1.0], vertical_alignment="bottom")
                with cp1:
                    sel_cit_presets = st.multiselect(
                        "Select regulatory citation presets to reference",
                        options=cit_opts,
                        key="tab1_citation_presets_multiselect",
                        help="Select one or more WDS, drainage, or custom standards to merge into Documented project assumptions without duplicates.",
                    )
                with cp2:
                    if st.button(
                        "Insert selected citations",
                        icon=":material/library_add:",
                        key="btn_insert_preset_citations",
                        width="stretch",
                        disabled=len(sel_cit_presets) == 0,
                    ):
                        combined_cit_lines: List[str] = []
                        for preset_nm in sel_cit_presets:
                            combined_cit_lines.extend(cit_preset_map.get(preset_nm, []))
                        merged_assump = data_acquisition.merge_citations_without_duplicates(
                            st.session_state.get("proj_assumptions", ""),
                            combined_cit_lines,
                        )
                        st.session_state["_pending_state_updates"] = {"proj_assumptions": merged_assump}
                        st.rerun()

                st.text_area("Documented project assumptions (one per line)", key="proj_assumptions", height=95)

            st.markdown("**Tank site coordinates (projected UTM)**")
            st.checkbox(
                "Auto-select optimal high-ground tank site from Reservoir Siting Advisor",
                key="tab1_auto_select_tank_site",
                on_change=_sync_auto_tank_from_tab1,
                help="Synced with Source, tank & catalog. Hides placeholder coordinates until spatial layers load, then populates optimal Tank X, Y, and DEM z_min.",
            )
            auto_tk_enabled = bool(st.session_state.get("auto_select_tank_site", True))
            auto_tk_sel = st.session_state.get("auto_tank_selection")
            has_spatial_loaded = bool(
                (st.session_state.get("gis_links_path") and st.session_state.get("gis_dem_path"))
                or st.session_state.get("auto_acq_result")
                or st.session_state.get("starter_model_raw")
            )
            if auto_tk_enabled and not has_spatial_loaded:
                st.text_input("Tank ID", key="topo_tank_id")
                st.caption(
                    "Auto-select armed — tank coordinates and DEM $z_{\\min}$ will populate automatically once spatial layers load."
                )
            else:
                if auto_tk_enabled and isinstance(auto_tk_sel, dict):
                    st.success(
                        f"**Auto-Selected Tank Site:** `{auto_tk_sel['node_id']}` | "
                        f"UTM `({auto_tk_sel['x']:.2f}, {auto_tk_sel['y']:.2f})` m | "
                        f"$z_{{\\min}}$ = **{auto_tk_sel['elev_m']:.2f} m** (`{auto_tk_sel['provenance']}`)",
                        icon=":material/my_location:",
                    )
                tk1, tk2, tk3 = st.columns([1, 1, 1])
                with tk1:
                    st.text_input("Tank ID", key="topo_tank_id")
                with tk2:
                    st.number_input("Tank Easting X (m)", step=10.0, format="%.2f", key="gis_tank_x", on_change=_sync_tank_xy_from_tab1, disabled=auto_tk_enabled)
                with tk3:
                    st.number_input("Tank Northing Y (m)", step=10.0, format="%.2f", key="gis_tank_y", on_change=_sync_tank_xy_from_tab1, disabled=auto_tk_enabled)
            st.checkbox(
                "Sample tank invert elevation z_min from DEM at (X, Y) automatically",
                key="gis_tank_z_from_dem",
            )

        with col_gis:
            st.markdown("**Raw spatial layers (primary GIS synthesis mode)**")
            st.radio(
                "Spatial data acquisition mode",
                options=[SPATIAL_MODE_AUTO, SPATIAL_MODE_MANUAL],
                horizontal=True,
                key="spatial_acq_mode",
            )

            if st.session_state["spatial_acq_mode"] == SPATIAL_MODE_AUTO:
                with st.container(border=True):
                    st.caption(
                        "Geocode a municipality or enter a WGS84 bounding box to auto-detect UTM EPSG, fetch OpenStreetMap road centerlines, "
                        "discretize reaches (L_max, Delta_z_max, L_min), and sample Copernicus GLO-30 / SRTMGL1 elevations."
                    )
                    ao1, ao2, ao3 = st.columns([1.3, 1.0, 0.7])
                    with ao1:
                        st.text_input(
                            "Study Area Place Name",
                            key="auto_place_name",
                            placeholder="Leave blank to use Municipality name (e.g., Messina, Italy)",
                            help="Geocoded via Nominatim. If left blank, automatically uses 'Municipality / city name *' on the left.",
                        )
                    with ao2:
                        st.selectbox(
                            "Open Global DEM Dataset",
                            options=[
                                "copernicus_glo30",
                                "srtmgl1",
                                "GEM-15 v1.1 (15m DTM + DSM)",
                            ],
                            format_func=lambda x: (
                                "Copernicus GLO-30 (with Open-Meteo failover)"
                                if x == "copernicus_glo30"
                                else (
                                    "SRTMGL1 (with Open-Meteo failover)"
                                    if x == "srtmgl1"
                                    else "GEM-15 v1.1 (15m DTM + DSM)"
                                )
                            ),
                            key="auto_dem_dataset",
                        )
                    with ao3:
                        st.number_input(
                            "Urban core (km)",
                            min_value=0.5,
                            max_value=8.0,
                            step=0.5,
                            format="%.1f",
                            key="auto_urban_core_km",
                            help="Cities > 4 km across are automatically clipped to this urban-core box around the town center so Overpass responds quickly.",
                        )

                    ee_installed = importlib.util.find_spec("ee") is not None
                    if data_acquisition.is_gem15_dataset(st.session_state.get("auto_dem_dataset")):
                        gee1, gee2 = st.columns([0.85, 1.35], vertical_alignment="bottom")
                        with gee1:
                            st.checkbox(
                                "Use Earth Engine API (optional)",
                                key="auto_gem15_use_ee",
                                disabled=not ee_installed,
                                help="Default uses zero-auth GCS COG/STAC tiles. Check to use initialized earthengine-api when installed.",
                            )
                        with gee2:
                            st.text_input(
                                "Optional GEE Cloud Project ID",
                                key="auto_gem15_ee_project",
                                disabled=not ee_installed,
                                placeholder="Leave blank for zero-auth GCS COG/STAC",
                                help="Optional Google Earth Engine Cloud Project ID (sets use_ee=True when entered).",
                            )
                        if not ee_installed:
                            st.caption(
                                "`earthengine-api` is not installed in this environment — zero-auth GCS COG/STAC tiles are used automatically."
                            )

                    st.caption("OR enter an explicit WGS84 Bounding Box (takes priority when min_lat < max_lat and min_lon < max_lon):")
                    ab1, ab2, ab3, ab4 = st.columns(4)
                    with ab1:
                        st.number_input("min_lat (S)", step=0.005, format="%.5f", key="auto_bbox_min_lat")
                    with ab2:
                        st.number_input("min_lon (W)", step=0.005, format="%.5f", key="auto_bbox_min_lon")
                    with ab3:
                        st.number_input("max_lat (N)", step=0.005, format="%.5f", key="auto_bbox_max_lat")
                    with ab4:
                        st.number_input("max_lon (E)", step=0.005, format="%.5f", key="auto_bbox_max_lon")

                    with st.expander("Advanced OSM clipping, DEM spike filter & cache options", icon=":material/tune:", expanded=False):
                        sg1, sg2, sg3 = st.columns(3)
                        with sg1:
                            st.checkbox(
                                "Clip to Nominatim administrative polygon",
                                key="auto_use_admin_polygon",
                                help="Uses Nominatim municipal administrative boundary polygon when available to keep neighborhood loops intact (with 250 m halo loop check).",
                            )
                        with sg2:
                            st.checkbox(
                                "Apply 3-point DEM spike filter (> 5 m)",
                                key="auto_apply_spike_filter",
                                help="Suppresses isolated single-pixel building/canopy DEM spikes > 5 m while preserving monotonic slopes.",
                            )
                        with sg3:
                            st.checkbox(
                                "Bypass cache (force fresh OSM query)",
                                key="auto_bypass_osm_cache",
                                help="Successful Overpass responses are cached in WDS_UI/.osm_cache/ for instant reloads. Check to force a fresh online query.",
                            )

                    up_auto_tif = st.file_uploader(
                        "Optional: Override Open DEM with Local GeoTIFF (.tif)",
                        type=["tif", "tiff"],
                        key="auto_local_geotiff_uploader",
                        help=(
                            "Window-reads only the study area (+1,000 m buffer) via rasterio.windows.from_bounds & transform_bounds, "
                            "caches dem_clipped_cache.tif (~200 KB), sets sigma_DEM = 0.50 m (<= 5 m LiDAR) or 1.50 m (> 5 m), "
                            "and falls back to Open DEM only for out-of-bounds pixels."
                        ),
                    )
                    if up_auto_tif is not None:
                        up_tif_sig = f"{up_auto_tif.name}:{up_auto_tif.size}"
                        if st.session_state.get("auto_geotiff_upload_sig") != up_tif_sig:
                            saved_auto_tif = save_uploaded_bytes(
                                up_auto_tif.name, up_auto_tif.getvalue(), st.session_state["session_tag"]
                            )
                            st.session_state["auto_geotiff_upload_sig"] = up_tif_sig
                            st.session_state["auto_geotiff_source_path"] = str(saved_auto_tif)
                            st.session_state["auto_geotiff_override_name"] = up_auto_tif.name
                            st.session_state["auto_geotiff_error"] = ""
                            try:
                                eff_tif_p, clip_meta_u, _ = _preclip_geotiff_for_active_study(saved_auto_tif, live_state_global)
                                st.session_state["auto_geotiff_override_path"] = str(eff_tif_p)
                                st.session_state["auto_geotiff_clip_info"] = clip_meta_u
                            except Exception:
                                st.session_state["auto_geotiff_override_path"] = str(saved_auto_tif)
                                st.session_state["auto_geotiff_clip_info"] = None

                    tif_disk_c1, tif_disk_c2 = st.columns([1.55, 0.75], vertical_alignment="bottom")
                    with tif_disk_c1:
                        auto_tif_disk_str = st.text_input(
                            "Or enter local GeoTIFF DEM (.tif) path on disk (instant windowed pre-clip, < 1 s)",
                            value=str(st.session_state.get("auto_geotiff_source_path") or st.session_state.get("auto_geotiff_override_path") or ""),
                            key="auto_local_geotiff_disk_input",
                            placeholder=r"e.g., C:\data\Sicily_DEM_2m.tif",
                            help="Avoids browser upload of large ~80+ MB rasters: reads only study area + 1,000 m buffer and caches dem_clipped_cache.tif.",
                        )
                    with tif_disk_c2:
                        if st.button(
                            "Pre-clip & Use DEM",
                            icon=":material/content_cut:",
                            key="btn_use_local_geotiff_path",
                            width="stretch",
                        ):
                            cand_tif_p = Path((auto_tif_disk_str or "").strip().strip('"'))
                            if not cand_tif_p.exists() or not cand_tif_p.is_file() or cand_tif_p.suffix.lower() not in {".tif", ".tiff"}:
                                st.session_state["auto_geotiff_error"] = f"Valid GeoTIFF (.tif/.tiff) not found at '{cand_tif_p}'."
                            else:
                                try:
                                    with st.spinner("Window-clipping DEM sub-raster (+1,000 m buffer)..."):
                                        eff_tif_p, clip_meta_d, clip_dt = _preclip_geotiff_for_active_study(cand_tif_p, live_state_global)
                                    st.session_state["_pending_state_updates"] = {
                                        "auto_geotiff_source_path": str(cand_tif_p.resolve()),
                                        "auto_geotiff_override_path": str(eff_tif_p.resolve()),
                                        "auto_geotiff_override_name": cand_tif_p.name,
                                        "auto_geotiff_clip_info": {**clip_meta_d, "elapsed_s": clip_dt} if clip_meta_d else None,
                                        "auto_geotiff_error": "",
                                    }
                                    st.rerun()
                                except Exception as exc_clip:
                                    st.session_state["auto_geotiff_error"] = str(exc_clip)

                    if st.session_state.get("auto_geotiff_error"):
                        st.error(str(st.session_state["auto_geotiff_error"]), title="Local GeoTIFF DEM error")
                    elif st.session_state.get("auto_geotiff_override_name"):
                        ci_dem = st.session_state.get("auto_geotiff_clip_info")
                        if isinstance(ci_dem, dict) and ci_dem.get("clipped_size_kb") is not None:
                            dt_lbl = f" in {ci_dem['elapsed_s']:.2f} s" if ci_dem.get("elapsed_s") is not None else ""
                            st.caption(
                                f"Active Local GeoTIFF DEM: `{st.session_state['auto_geotiff_override_name']}` "
                                f"-> cached `{Path(ci_dem['clipped_tif_path']).name}` "
                                f"({ci_dem['source_size_kb'] / 1024.0:.2f} MB -> **{ci_dem['clipped_size_kb']:.1f} KB**, "
                                f"+{int(ci_dem.get('buffer_m', 1000))} m buffer{dt_lbl})."
                            )
                        else:
                            st.caption(
                                f"Active Local GeoTIFF DEM override: `{st.session_state['auto_geotiff_override_name']}` "
                                "(will auto-clip to study area + 1,000 m buffer on Fetch or Re-sample)."
                            )

                    with st.expander(
                        "Optional: Local .osm.pbf / Regional Geofabrik OSM Extract (Overpass-Free)",
                        expanded=False,
                    ):
                        st.caption(
                            "Select or download a regional Geofabrik `.osm.pbf` extract into `WDS_UI/.osm_cache/geofabrik/` "
                            "so repeated fetches run 100% locally without touching public Overpass API mirrors."
                        )
                        cached_pbf_paths = data_acquisition.list_cached_geofabrik_pbfs()
                        cached_pbf_map = {p.name: str(p) for p in cached_pbf_paths}
                        auto_pbf_sentinel = "(Auto: Overpass mirrors -> Geofabrik PBF fallback)"
                        pbf_select_opts = [auto_pbf_sentinel] + list(cached_pbf_map.keys())
                        cur_pbf_nm = str(st.session_state.get("auto_local_pbf_name") or "")
                        if cur_pbf_nm and cur_pbf_nm not in cached_pbf_map and st.session_state.get("auto_local_pbf_path"):
                            if Path(str(st.session_state["auto_local_pbf_path"])).exists():
                                cached_pbf_map[cur_pbf_nm] = str(st.session_state["auto_local_pbf_path"])
                                pbf_select_opts.append(cur_pbf_nm)
                        if st.session_state.get("auto_cached_pbf_select") not in pbf_select_opts:
                            st.session_state["auto_cached_pbf_select"] = (
                                cur_pbf_nm if cur_pbf_nm in cached_pbf_map else auto_pbf_sentinel
                            )

                        pbf_c1, pbf_c2 = st.columns([1.05, 1.15], vertical_alignment="bottom")
                        with pbf_c1:
                            chosen_pbf_opt = st.selectbox(
                                "Active local .osm.pbf extract",
                                options=pbf_select_opts,
                                key="auto_cached_pbf_select",
                                help="Choose a cached .osm.pbf file to bypass Overpass API completely, or leave on Auto for automatic fallback.",
                            )
                            if chosen_pbf_opt == auto_pbf_sentinel:
                                st.session_state["auto_local_pbf_path"] = ""
                                st.session_state["auto_local_pbf_name"] = ""
                            elif chosen_pbf_opt in cached_pbf_map:
                                st.session_state["auto_local_pbf_path"] = cached_pbf_map[chosen_pbf_opt]
                                st.session_state["auto_local_pbf_name"] = chosen_pbf_opt
                        with pbf_c2:
                            seed_sicily_clicked = st.button(
                                "Download / Use Regional Sicily OSM Extract (Geofabrik .osm.pbf)",
                                icon=":material/map:",
                                key="btn_seed_geofabrik_sicily",
                                width="stretch",
                            )

                        up_auto_pbf = st.file_uploader(
                            "Or upload a local .osm.pbf file (any country or region)",
                            type=["pbf"],
                            key="auto_local_pbf_uploader",
                            help="Saved into WDS_UI/.osm_cache/geofabrik/ so street centerlines and critical facilities clip locally via osmium.",
                        )
                        if up_auto_pbf is not None:
                            data_acquisition.GEOFABRIK_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                            dest_up_pbf = data_acquisition.GEOFABRIK_CACHE_DIR / Path(up_auto_pbf.name).name
                            raw_pbf_bytes = up_auto_pbf.getvalue()
                            if not dest_up_pbf.exists() or dest_up_pbf.stat().st_size != len(raw_pbf_bytes):
                                dest_up_pbf.write_bytes(raw_pbf_bytes)
                            if st.session_state.get("auto_local_pbf_path") != str(dest_up_pbf):
                                st.session_state["_pending_state_updates"] = {
                                    "auto_local_pbf_path": str(dest_up_pbf),
                                    "auto_local_pbf_name": dest_up_pbf.name,
                                    "auto_cached_pbf_select": dest_up_pbf.name,
                                    "auto_pbf_status": f"Loaded local PBF extract `{dest_up_pbf.name}` ({len(raw_pbf_bytes) / (1024.0 * 1024.0):.2f} MB).",
                                    "auto_pbf_error": "",
                                }
                                st.rerun()

                        pbf_path_c1, pbf_path_c2 = st.columns([1.6, 0.6], vertical_alignment="bottom")
                        with pbf_path_c1:
                            pbf_disk_path_str = st.text_input(
                                "Or enter local .osm.pbf file path on disk (supports > 200 MB extracts)",
                                value=str(st.session_state.get("auto_local_pbf_path") or ""),
                                key="auto_local_pbf_disk_input",
                                placeholder=r"e.g., C:\data\italy-latest.osm.pbf",
                                help="Point directly to a large regional or national .osm.pbf extract already stored on disk without browser upload.",
                            )
                        with pbf_path_c2:
                            if st.button(
                                "Use local path",
                                icon=":material/folder_open:",
                                key="btn_use_local_pbf_path",
                                width="stretch",
                            ):
                                cand_disk_pbf = Path((pbf_disk_path_str or "").strip().strip('"'))
                                if not cand_disk_pbf.exists() or not cand_disk_pbf.is_file() or not cand_disk_pbf.name.lower().endswith(".pbf"):
                                    st.session_state["auto_pbf_error"] = (
                                        f"Valid .osm.pbf file not found at '{cand_disk_pbf}'."
                                    )
                                else:
                                    st.session_state["_pending_state_updates"] = {
                                        "auto_local_pbf_path": str(cand_disk_pbf.resolve()),
                                        "auto_local_pbf_name": cand_disk_pbf.name,
                                        "auto_cached_pbf_select": cand_disk_pbf.name,
                                        "auto_pbf_status": f"Using local disk extract `{cand_disk_pbf.name}` ({cand_disk_pbf.stat().st_size / (1024.0 * 1024.0):.2f} MB) — Fetch runs 100% locally.",
                                        "auto_pbf_error": "",
                                    }
                                    st.rerun()

                        if seed_sicily_clicked:
                            try:
                                with st.spinner("Checking / downloading Regional Sicily & Sardinia Geofabrik extract (isole-latest.osm.pbf)..."):
                                    dl_pbf = data_acquisition.download_geofabrik_extract(region_key="italy_isole")
                                tag_dl = "already cached locally" if dl_pbf["cached"] else f"downloaded ({dl_pbf['size_mb']:.1f} MB)"
                                st.session_state["_pending_state_updates"] = {
                                    "auto_local_pbf_path": dl_pbf["pbf_path"],
                                    "auto_local_pbf_name": dl_pbf["filename"],
                                    "auto_cached_pbf_select": dl_pbf["filename"],
                                    "auto_pbf_status": f"Regional Sicily extract `{dl_pbf['filename']}` ready ({tag_dl}) — Fetch now executes 100% locally.",
                                    "auto_pbf_error": "",
                                }
                                st.rerun()
                            except Exception as exc:
                                st.session_state["auto_pbf_error"] = str(exc)

                        if st.session_state.get("auto_pbf_error"):
                            st.error(str(st.session_state["auto_pbf_error"]), title="Geofabrik .osm.pbf download error")
                        elif st.session_state.get("auto_pbf_status"):
                            st.success(str(st.session_state["auto_pbf_status"]), icon=":material/check_circle:")

                        if st.session_state.get("auto_local_pbf_path"):
                            if st.button(
                                "Clear active .osm.pbf (return to Overpass + auto fallback)",
                                icon=":material/close:",
                                key="btn_clear_local_pbf",
                                width="content",
                            ):
                                st.session_state["_pending_state_updates"] = {
                                    "auto_local_pbf_path": "",
                                    "auto_local_pbf_name": "",
                                    "auto_cached_pbf_select": auto_pbf_sentinel,
                                    "auto_pbf_status": "",
                                    "auto_pbf_error": "",
                                }
                                st.rerun()

                    if st.session_state.get("auto_local_pbf_name"):
                        st.caption(
                            f"Active Local OSM PBF extract: `{st.session_state['auto_local_pbf_name']}` "
                            "(Fetch clips streets & critical facilities 100% locally without Overpass API)."
                        )

                    btn_c1, btn_c2 = st.columns([1.15, 1.0])
                    with btn_c1:
                        fetch_online_clicked = st.button(
                            "Fetch Network & Elevations Automatically",
                            icon=":material/cloud_download:",
                            key="btn_auto_acquire_online",
                            type="primary",
                            width="stretch",
                        )
                    with btn_c2:
                        load_demo_clicked = st.button(
                            "Load Built-in Demo Town (No Internet Required)",
                            icon=":material/bolt:",
                            key="btn_load_builtin_demo",
                            width="stretch",
                        )

                    has_cached_net_for_resample = bool(
                        st.session_state.get("auto_acq_nodes") and st.session_state.get("auto_acq_links")
                    )
                    resample_tif_clicked = False
                    if st.session_state.get("auto_geotiff_override_path") and has_cached_net_for_resample:
                        resample_tif_clicked = st.button(
                            "Re-sample Current Network Elevations from Uploaded .tif",
                            icon=":material/terrain:",
                            key="btn_resample_geotiff_override",
                            width="stretch",
                        )

                    if resample_tif_clicked:
                        try:
                            acq_dir = _active_dem_cache_dir()
                            cur_src_df = st.session_state.get("gis_sources_df")
                            existing_src_rows = (
                                cur_src_df.to_dict("records")
                                if isinstance(cur_src_df, pd.DataFrame) and not cur_src_df.empty
                                else []
                            )
                            cur_tk_xy = (
                                (float(st.session_state["gis_tank_x"]), float(st.session_state["gis_tank_y"]))
                                if (float(st.session_state.get("gis_tank_x", 0.0)) != 0.0 or float(st.session_state.get("gis_tank_y", 0.0)) != 0.0)
                                else None
                            )
                            raw_tif_resamp = Path(
                                st.session_state.get("auto_geotiff_override_path")
                                or st.session_state.get("auto_geotiff_source_path")
                                or ""
                            )
                            eff_tif_resamp, clip_meta_r, clip_dt_r = _preclip_geotiff_for_active_study(raw_tif_resamp, live_state_global)
                            res = SpatialIntakeWorkflow().resample_geotiff(
                                tif_path=eff_tif_resamp,
                                nodes=st.session_state["auto_acq_nodes"],
                                links=st.session_state["auto_acq_links"],
                                target_epsg=st.session_state["proj_crs_epsg"],
                                tank_xy=cur_tk_xy,
                                existing_sources=existing_src_rows,
                                fallback_api_dataset=st.session_state["auto_dem_dataset"],
                                apply_spike_filter=False,
                                snap_tolerance_m=float(st.session_state["gis_snap_tol"]),
                                out_dir=acq_dir,
                                tank_h_max_m=float(st.session_state.get("tank_h_max", 4.0)),
                                existing_provenance=st.session_state["data_provenance"],
                                existing_summary_result=st.session_state.get("auto_acq_result"),
                                clip_meta=clip_meta_r,
                                clip_elapsed_s=clip_dt_r,
                            )
                            if res.clip_info is not None:
                                st.session_state["auto_geotiff_clip_info"] = res.clip_info
                            pending_resamp = _build_pending_intake_updates(res, existing_sources_df=cur_src_df)
                            pending_resamp["dem_sigma_override_enabled"] = False
                            st.session_state["_pending_state_updates"] = pending_resamp
                            st.rerun()
                        except Exception as exc:
                            st.session_state["auto_acq_error"] = str(exc)

                    if fetch_online_clicked:
                        try:
                            has_auto_bbox = (
                                float(st.session_state["auto_bbox_min_lat"]) < float(st.session_state["auto_bbox_max_lat"])
                                and float(st.session_state["auto_bbox_min_lon"]) < float(st.session_state["auto_bbox_max_lon"])
                            )
                            bbox_arg = (
                                (
                                    float(st.session_state["auto_bbox_min_lat"]),
                                    float(st.session_state["auto_bbox_min_lon"]),
                                    float(st.session_state["auto_bbox_max_lat"]),
                                    float(st.session_state["auto_bbox_max_lon"]),
                                )
                                if has_auto_bbox
                                else None
                            )
                            acq_dir = _active_dem_cache_dir()
                            src_tif_for_fetch = (
                                st.session_state.get("auto_geotiff_source_path")
                                if (st.session_state.get("auto_geotiff_source_path") and Path(str(st.session_state.get("auto_geotiff_source_path"))).exists())
                                else (st.session_state.get("auto_geotiff_override_path") or None)
                            )
                            gfab_override = (
                                data_acquisition.GEOFABRIK_CACHE_DIR
                                if data_acquisition.GEOFABRIK_CACHE_DIR != data_acquisition._DEFAULT_GEOFABRIK_DIR
                                else None
                            )
                            ee_proj_val = (
                                str(st.session_state.get("auto_gem15_ee_project") or "").strip() or None
                                if ee_installed
                                else None
                            )
                            use_ee_val = ee_installed and (
                                bool(st.session_state.get("auto_gem15_use_ee", False)) or bool(ee_proj_val)
                            )
                            gem15_slug = _slugify(
                                str(st.session_state.get("auto_place_name") or st.session_state.get("proj_municipality") or "study_area")
                            )
                            res = SpatialIntakeWorkflow().acquire_online(
                                place_name=st.session_state.get("auto_place_name"),
                                municipality_fallback=st.session_state.get("proj_municipality"),
                                bbox_wgs84=bbox_arg,
                                dem_dataset=st.session_state["auto_dem_dataset"],
                                local_geotiff_path=src_tif_for_fetch,
                                local_pbf_path=st.session_state.get("auto_local_pbf_path") or None,
                                geofabrik_cache_dir=gfab_override,
                                osm_cache_dir=data_acquisition.OSM_CACHE_DIR,
                                discretize=False,
                                max_reach_length_m=float(st.session_state["disc_l_max"]),
                                max_elevation_step_m=float(st.session_state["disc_dz_max"]),
                                min_reach_length_m=float(st.session_state["disc_l_min"]),
                                snap_tolerance_m=float(st.session_state["gis_snap_tol"]),
                                urban_core_km=float(st.session_state.get("auto_urban_core_km", 2.5)),
                                use_admin_polygon=bool(st.session_state.get("auto_use_admin_polygon", False)),
                                halo_buffer_m=250.0,
                                apply_spike_filter=bool(st.session_state.get("auto_apply_spike_filter", True)),
                                spike_threshold_m=5.0,
                                fetch_critical_facilities=True,
                                bypass_osm_cache=bool(st.session_state.get("auto_bypass_osm_cache", False)),
                                out_dir=acq_dir,
                                use_ee=use_ee_val,
                                ee_project=ee_proj_val,
                                persistent_dir=DEM_LIBRARY_DIR / gem15_slug,
                                project_slug=gem15_slug,
                                tank_h_max_m=float(st.session_state.get("tank_h_max", 4.0)),
                                existing_provenance=st.session_state["data_provenance"],
                            )
                            pending_acq = _build_pending_intake_updates(res)
                            pending_acq.update({
                                "proj_crs_epsg": res.epsg,
                                "utm_detection_result": res.utm_info,
                                "gis_alloc_method": res.alloc_method,
                                "gis_tank_x": res.tank_x,
                                "gis_tank_y": res.tank_y,
                                "tab3_tank_x": res.tank_x,
                                "tab3_tank_y": res.tank_y,
                                "dem_sigma_override_enabled": False,
                                "critical_facilities": res.critical_facilities,
                                "n1_critical_node_ids": res.critical_node_ids,
                                "boundary_clipped_node_count": res.boundary_clipped_node_count,
                                "spike_filter_audit": res.spike_filter_audit,
                                "_auto_sync_drainage_pending": st.session_state.get("execution_mode") == MODE_FULL_CYCLE,
                            })
                            if res.place_name:
                                pending_acq["proj_municipality"] = res.place_name
                                pending_acq["auto_place_name"] = res.place_name
                            if res.clip_info is not None:
                                pending_acq["auto_geotiff_override_path"] = res.clipped_dem_override_path
                                pending_acq["auto_geotiff_clip_info"] = res.clip_info
                            st.session_state["_pending_state_updates"] = pending_acq
                            st.rerun()
                        except Exception as exc:
                            st.session_state["auto_acq_error"] = str(exc)

                    if load_demo_clicked:
                        try:
                            demo_dir = UPLOADS_DIR / st.session_state["session_tag"] / "builtin_benchmark_town"
                            res = SpatialIntakeWorkflow().load_builtin_benchmark(
                                out_dir=demo_dir,
                                discretize=bool(st.session_state.get("disc_enabled", False)),
                                max_reach_length_m=float(st.session_state["disc_l_max"]),
                                max_elevation_step_m=float(st.session_state["disc_dz_max"]),
                                min_reach_length_m=float(st.session_state["disc_l_min"]),
                                existing_provenance=st.session_state["data_provenance"],
                            )
                            rec = res.recommended_demographics or {}
                            pending_demo = _build_pending_intake_updates(res)
                            pending_demo.update({
                                "proj_municipality": res.place_name,
                                "auto_place_name": res.place_name,
                                "proj_crs_epsg": res.epsg,
                                "utm_detection_result": res.utm_info,
                                "gis_alloc_method": res.alloc_method,
                                "gis_tank_x": res.tank_x,
                                "gis_tank_y": res.tank_y,
                                "tab3_tank_x": res.tank_x,
                                "tab3_tank_y": res.tank_y,
                                "demo_population": int(rec["resident_population"]),
                                "demo_q_cap": float(rec["resident_per_capita_lpd"]),
                                "demo_no_floating": False,
                                "demo_floating_pop": int(rec["floating_population"]),
                                "demo_floating_same_unit": False,
                                "demo_floating_q_cap": float(rec["floating_per_capita_lpd"]),
                                "spring_inflow_val": float(rec["spring_inflow_lps"]),
                                "source_yield_basis": str(rec["source_yield_basis"]),
                                "initial_level_basis": str(rec["initial_level_basis"]),
                                "critical_facilities": [],
                                "n1_critical_node_ids": [],
                            })
                            st.session_state["_pending_state_updates"] = pending_demo
                            st.rerun()
                        except Exception as exc:
                            st.session_state["auto_acq_error"] = str(exc)

                    if st.session_state.get("auto_acq_error"):
                        st.error(
                            f"{st.session_state['auto_acq_error']}\n\n"
                            "Tip: Switch the mode above to **Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)** "
                            "to continue offline with local GIS files.",
                            title="Online acquisition unavailable / rate-limited",
                            icon=":material/wifi_off:",
                        )

                    if st.session_state.get("auto_acq_result"):
                        ares = st.session_state["auto_acq_result"]
                        if ares.get("cache_hit"):
                            osm_src_tag = " | OSM: `local disk cache`"
                        elif str(ares.get("street_source") or "").startswith("Geofabrik_"):
                            pbf_nm = ares.get("pbf_file") or "regional.osm.pbf"
                            osm_src_tag = f" | OSM: `{ares['street_source']}` (`{pbf_nm}`)"
                        else:
                            osm_src_tag = ""
                        st.success(
                            f"Acquired **{ares['node_count']} junctions** and **{ares['link_count']} reaches** "
                            f"in `{ares['epsg']}` (DEM: `{ares['dem_source']}`, z = {ares['elevation_min_m']:.1f}–{ares['elevation_max_m']:.1f} m{osm_src_tag}).",
                            icon=":material/check_circle:",
                        )
                        gem15_stats_t1 = st.session_state.get("gem15_building_stats")
                        if isinstance(gem15_stats_t1, dict) and gem15_stats_t1.get("max_building_height_m") is not None:
                            h_bldg = float(gem15_stats_t1["max_building_height_m"])
                            p95_bldg = float(gem15_stats_t1.get("p95_building_height_m", h_bldg))
                            corr_p95 = gem15_stats_t1.get("corridor_p95_building_height_m")
                            adv_bldg = float(corr_p95) if corr_p95 is not None else p95_bldg
                            adv_lbl = "Corridor P95 H_bldg" if corr_p95 is not None else "Tile P95 H_bldg"
                            peak_roof = float(gem15_stats_t1.get("max_roof_elevation_m", 0.0))
                            sug_pmin = float(gem15_stats_t1.get("suggested_p_min_m", adv_bldg + 5.0))
                            cur_pmin = float(st.session_state.get("crit_p_min", 15.0))
                            with st.container(border=True):
                                st.markdown("**Building Height & Roof Elevation (GEM-15 v1.1 DSM − DTM)**")
                                bm1, bm2, bm3 = st.columns(3)
                                bm1.metric(
                                    adv_lbl,
                                    f"{adv_bldg:.1f} m",
                                    f"Tile max outlier: {h_bldg:.1f} m",
                                    border=True,
                                    height="stretch",
                                )
                                bm2.metric(
                                    "Peak roof elevation",
                                    f"{peak_roof:.1f} m",
                                    "DSM p95 (EGM2008)",
                                    border=True,
                                    height="stretch",
                                )
                                bm3.metric(
                                    "Suggested P_min",
                                    f"{sug_pmin:.1f} m",
                                    f"Current Tab 5: {cur_pmin:.1f} m",
                                    border=True,
                                    height="stretch",
                                )
                                st.caption(
                                    "Based on 95th-percentile height within the 50 m street corridor (+5 m roof margin). "
                                    "Isolated towers or steep cliffs above municipal norms rely on private booster pumps (*autoclavi*)."
                                )
                                saved_dir_t1 = str(
                                    gem15_stats_t1.get("saved_dir")
                                    or (Path(str(gem15_stats_t1["dsm_geotiff_path"])).parent if gem15_stats_t1.get("dsm_geotiff_path") else "")
                                    or ""
                                )
                                dtm_file_t1 = str(gem15_stats_t1.get("dtm_geotiff_path") or "")
                                dsm_file_t1 = str(gem15_stats_t1.get("dsm_geotiff_path") or "")
                                meta_file_t1 = str(gem15_stats_t1.get("meta_json_path") or "")
                                cache_badge = (
                                    "Loaded offline from local DEM library"
                                    if gem15_stats_t1.get("cache_hit")
                                    else "Saved locally for offline reuse"
                                )
                                attr_t1 = str(gem15_stats_t1.get("attribution") or data_acquisition.GEM15_ATTRIBUTION)
                                file_items: List[str] = []
                                for fp_str in (dtm_file_t1, dsm_file_t1, meta_file_t1):
                                    if fp_str:
                                        fp_obj = Path(fp_str)
                                        if fp_obj.exists():
                                            sz_kb = fp_obj.stat().st_size / 1024.0
                                            file_items.append(f"`{fp_obj.name}` ({sz_kb:.1f} KB)")
                                        else:
                                            file_items.append(f"`{fp_obj.name}`")
                                if saved_dir_t1 or file_items:
                                    st.caption(
                                        f"{cache_badge} · Attribution: {attr_t1}\n\n"
                                        + (f"Saved folder: `{saved_dir_t1}`  \n" if saved_dir_t1 else "")
                                        + (f"Files: {', '.join(file_items)}" if file_items else "")
                                    )
                                act1, act2 = st.columns(2)
                                with act1:
                                    if st.button(
                                        "Open folder in Explorer",
                                        icon=":material/folder_open:",
                                        key="btn_open_gem15_folder",
                                        width="stretch",
                                        disabled=not (saved_dir_t1 and Path(saved_dir_t1).exists()),
                                    ):
                                        try:
                                            if sys.platform.startswith("win") and hasattr(os, "startfile"):
                                                os.startfile(saved_dir_t1)
                                            else:
                                                st.info(f"Saved raster folder: `{saved_dir_t1}`")
                                        except Exception as exc_open:
                                            st.warning(f"Could not open folder `{saved_dir_t1}`: {exc_open}")
                                with act2:
                                    if st.button(
                                        "Reuse saved DTM locally (offline)",
                                        icon=":material/offline_pin:",
                                        key="btn_reuse_gem15_dtm_local",
                                        width="stretch",
                                        disabled=not (dtm_file_t1 and Path(dtm_file_t1).exists()),
                                    ):
                                        dtm_p_obj = Path(dtm_file_t1).resolve()
                                        st.session_state["_pending_state_updates"] = {
                                            "auto_geotiff_source_path": str(dtm_p_obj),
                                            "auto_geotiff_override_path": str(dtm_p_obj),
                                            "auto_geotiff_override_name": dtm_p_obj.name,
                                            "auto_geotiff_error": "",
                                        }
                                        st.rerun()
                                if st.button(
                                    f"Apply suggested P_min = {sug_pmin:.1f} m to Hydraulic Criteria (Tab 5)",
                                    icon=":material/vertical_align_top:",
                                    key="btn_apply_gem15_p_min_tab1",
                                    width="stretch",
                                ):
                                    prov_pmin = dict(st.session_state.get("data_provenance") or {})
                                    prov_pmin["design_criteria"] = {
                                        "source": "GEM15_v1_1_Building_Height_Criteria",
                                        "max_building_height_m": h_bldg,
                                        "suggested_p_min_m": round(sug_pmin, 1),
                                        "timestamp_utc": data_acquisition._utc_now_iso(),
                                    }
                                    st.session_state["_pending_state_updates"] = {
                                        "crit_p_min": round(sug_pmin, 1),
                                        "criteria_manual_unlocked": True,
                                        "criteria_source_label": f"GEM-15 v1.1 roof-height criterion (H_bldg {h_bldg:.1f} m + 5.0 m)",
                                        "data_provenance": prov_pmin,
                                    }
                                    st.rerun()
                        if ares.get("nodes_preview"):
                            nd_prev_df = pd.DataFrame(ares["nodes_preview"])
                            lk_prev_df = pd.DataFrame(ares["links_preview"]) if ares.get("links_preview") else pd.DataFrame()
                            pts_chart = (
                                alt.Chart(nd_prev_df)
                                .mark_circle(size=70, stroke="black", strokeWidth=0.6)
                                .encode(
                                    x=alt.X("x:Q", title=f"Easting X (m, {ares['epsg']})", scale=alt.Scale(zero=False)),
                                    y=alt.Y("y:Q", title="Northing Y (m)", scale=alt.Scale(zero=False)),
                                    color=alt.Color("elev_m:Q", scale=alt.Scale(scheme="viridis"), title="Ground Elev z (m)"),
                                    tooltip=["node_id", "elev_m", "x", "y"],
                                )
                            )
                            if not lk_prev_df.empty:
                                seg_chart = (
                                    alt.Chart(lk_prev_df)
                                    .mark_rule(color="#64748B", strokeWidth=1.5, opacity=0.75)
                                    .encode(x="x1:Q", y="y1:Q", x2="x2:Q", y2="y2:Q", tooltip=["link_id", "length_m"])
                                )
                                preview_map = (seg_chart + pts_chart).properties(height=230, title="Live acquired OSM network & open DEM elevation preview")
                            else:
                                preview_map = pts_chart.properties(height=230, title="Live acquired OSM junctions & open DEM elevation preview")
                            st.altair_chart(
                                preview_map,
                                width="stretch",
                                alt="Live map preview of automatically acquired OpenStreetMap street reaches and junction ground elevations in projected UTM coordinates",
                            )
            else:
                up_links = st.file_uploader(
                    "Street / pipe alignments * (streets.geojson, osm_edges.csv, KML/KMZ)",
                    type=["geojson", "json", "csv", "kml", "kmz"],
                    key="gis_links_uploader",
                    help="Candidate pipe segments defining network connectivity and polyline street geometry.",
                )
                if up_links is not None:
                    saved_links = save_uploaded_bytes(up_links.name, up_links.getvalue(), st.session_state["session_tag"])
                    st.session_state["gis_links_path"] = str(saved_links)
                    st.session_state["gis_links_name"] = up_links.name
                    st.session_state["data_provenance"]["streets"] = {
                        "source": "Local_Uploaded_Streets",
                        "file": up_links.name,
                        "epsg": st.session_state["proj_crs_epsg"],
                    }

                if st.session_state.get("gis_links_name"):
                    st.caption(f"Active street/link alignment: `{st.session_state['gis_links_name']}`")

                up_dem_raw = st.file_uploader(
                    "DEM Raster (.tif) or DEM CSV * (dem.tif GeoTIFF or dem_points.csv / node elevations CSV)",
                    type=["tif", "tiff", "csv"],
                    key="gis_dem_uploader",
                    help="Ground elevation raster or point cloud in target UTM CRS; large GeoTIFFs are window-clipped (+1,000 m buffer) to dem_clipped_cache.tif.",
                )
                if up_dem_raw is not None:
                    up_dem_sig = f"{up_dem_raw.name}:{up_dem_raw.size}"
                    if st.session_state.get("gis_dem_upload_sig") != up_dem_sig:
                        saved_dem = save_uploaded_bytes(up_dem_raw.name, up_dem_raw.getvalue(), st.session_state["session_tag"])
                        st.session_state["gis_dem_upload_sig"] = up_dem_sig
                        suf_dem = Path(up_dem_raw.name).suffix.lower()
                        eff_dem_p = saved_dem
                        clip_meta_m = None
                        if suf_dem in {".tif", ".tiff"}:
                            try:
                                eff_dem_p, clip_meta_m, _ = _preclip_geotiff_for_active_study(saved_dem, live_state_global)
                            except Exception:
                                eff_dem_p = saved_dem
                                clip_meta_m = None
                        st.session_state["gis_dem_path"] = str(eff_dem_p)
                        st.session_state["gis_dem_name"] = up_dem_raw.name
                        st.session_state["gis_dem_clip_info"] = clip_meta_m
                        st.session_state["data_provenance"]["dem"] = {
                            "source": "User_GeoTIFF" if suf_dem in {".tif", ".tiff"} else "User_DEM_CSV",
                            "file": up_dem_raw.name,
                            "epsg": st.session_state["proj_crs_epsg"],
                            **({"clipped_dem_cache_path": clip_meta_m["clipped_tif_path"], "clipped_dem_size_kb": clip_meta_m["clipped_size_kb"]} if clip_meta_m else {}),
                        }

                mdem_c1, mdem_c2 = st.columns([1.55, 0.75], vertical_alignment="bottom")
                with mdem_c1:
                    manual_tif_disk_str = st.text_input(
                        "Or enter local GeoTIFF DEM (.tif) path on disk (instant windowed pre-clip)",
                        value=str(st.session_state.get("gis_dem_path") or "") if str(st.session_state.get("gis_dem_path") or "").lower().endswith((".tif", ".tiff")) else "",
                        key="manual_local_geotiff_disk_input",
                        placeholder=r"e.g., C:\data\Sicily_DEM_2m.tif",
                        help="Points directly to a large regional GeoTIFF without browser upload and clips only the active network extent (+1,000 m buffer).",
                    )
                with mdem_c2:
                    if st.button(
                        "Pre-clip & Use DEM",
                        icon=":material/content_cut:",
                        key="btn_use_manual_geotiff_path",
                        width="stretch",
                    ):
                        cand_mtif = Path((manual_tif_disk_str or "").strip().strip('"'))
                        if not cand_mtif.exists() or not cand_mtif.is_file() or cand_mtif.suffix.lower() not in {".tif", ".tiff"}:
                            st.session_state["gis_dem_disk_error"] = f"Valid GeoTIFF (.tif/.tiff) not found at '{cand_mtif}'."
                        else:
                            try:
                                with st.spinner("Window-clipping DEM sub-raster (+1,000 m buffer)..."):
                                    eff_mtif, clip_meta_md, clip_dt_md = _preclip_geotiff_for_active_study(cand_mtif, live_state_global)
                                prov_m_upd = dict(st.session_state["data_provenance"])
                                prov_m_upd["dem"] = {
                                    "source": clip_meta_md["classified_source"] if clip_meta_md else "User_GeoTIFF",
                                    "file": cand_mtif.name,
                                    "epsg": st.session_state["proj_crs_epsg"],
                                    **({"clipped_dem_cache_path": clip_meta_md["clipped_tif_path"], "clipped_dem_size_kb": clip_meta_md["clipped_size_kb"], "dem_vertical_uncertainty_m": clip_meta_md["dem_vertical_uncertainty_m"]} if clip_meta_md else {}),
                                }
                                st.session_state["_pending_state_updates"] = {
                                    "gis_dem_path": str(eff_mtif.resolve()),
                                    "gis_dem_name": cand_mtif.name,
                                    "gis_dem_clip_info": {**clip_meta_md, "elapsed_s": clip_dt_md} if clip_meta_md else None,
                                    "gis_dem_disk_error": "",
                                    "data_provenance": prov_m_upd,
                                }
                                st.rerun()
                            except Exception as exc_mc:
                                st.session_state["gis_dem_disk_error"] = str(exc_mc)

                if st.session_state.get("gis_dem_disk_error"):
                    st.error(str(st.session_state["gis_dem_disk_error"]), title="Manual GeoTIFF DEM error")

                if st.session_state.get("gis_dem_name"):
                    ci_md = st.session_state.get("gis_dem_clip_info")
                    if isinstance(ci_md, dict) and ci_md.get("clipped_size_kb") is not None:
                        st.caption(
                            f"Active DEM source: `{st.session_state['gis_dem_name']}` "
                            f"(clipped cache `{Path(ci_md['clipped_tif_path']).name}`: **{ci_md['clipped_size_kb']:.1f} KB**, +{int(ci_md.get('buffer_m', 1000))} m buffer)"
                        )
                    else:
                        st.caption(f"Active DEM source: `{st.session_state['gis_dem_name']}`")

                up_nodes = st.file_uploader(
                    "Demand nodes / junctions (optional — nodes.csv, GeoJSON, KML/KMZ; auto-extracted from streets if omitted)",
                    type=["csv", "geojson", "json", "kml", "kmz"],
                    key="gis_nodes_uploader",
                    help="Columns: id, x/easting, y/northing, optional weight/population/demand_share.",
                )
                if up_nodes is not None:
                    saved_nodes = save_uploaded_bytes(up_nodes.name, up_nodes.getvalue(), st.session_state["session_tag"])
                    st.session_state["gis_nodes_path"] = str(saved_nodes)
                    st.session_state["gis_nodes_name"] = up_nodes.name

                if st.session_state.get("gis_nodes_name"):
                    st.caption(f"Active demand nodes layer: `{st.session_state['gis_nodes_name']}`")
                else:
                    st.caption("No explicit nodes file uploaded — intersections will be auto-extracted from street alignments.")

                up_pop_layer = st.file_uploader(
                    "Population / Census layer (optional — Census polygons .geojson or WorldPop raster .tif)",
                    type=["geojson", "json", "tif", "tiff"],
                    key="manual_pop_layer_uploader",
                    help="Allocates verified municipal population P across candidate junctions with exact mass conservation.",
                )
                if up_pop_layer is not None:
                    if st.button("Apply uploaded Population / Census layer", icon=":material/groups:", key="btn_apply_manual_pop_layer"):
                        try:
                            cfg_now_m, _ = build_config_from_state()
                            j_coords_m = _extract_candidate_nodes_utm(cfg_now_m, include_sources_and_tank=False)
                            if not j_coords_m:
                                raise ValueError("Upload street alignments first so candidate junctions exist.")
                            saved_pop = save_uploaded_bytes(up_pop_layer.name, up_pop_layer.getvalue(), st.session_state["session_tag"])
                            is_tif_pop = saved_pop.suffix.lower() in {".tif", ".tiff"}
                            pop_res_m = data_acquisition.allocate_population_with_provenance(
                                total_population=float(st.session_state["demo_population"]),
                                node_coords_utm=j_coords_m,
                                target_epsg=st.session_state["proj_crs_epsg"],
                                census_polygons_geojson=None if is_tif_pop else saved_pop,
                                pop_raster_tif=saved_pop if is_tif_pop else None,
                                dataset_citation=st.session_state.get("pop_dataset_citation") or up_pop_layer.name,
                            )
                            out_nodes_csv = UPLOADS_DIR / st.session_state["session_tag"] / "nodes_population_allocated.csv"
                            out_nodes_csv.parent.mkdir(parents=True, exist_ok=True)
                            with open(out_nodes_csv, "w", encoding="utf-8", newline="") as nf:
                                nf.write("id,x,y,population\n")
                                for jid, (jx, jy) in j_coords_m.items():
                                    nf.write(f"{jid},{jx:.3f},{jy:.3f},{pop_res_m['nodal_population'][jid]:.4f}\n")
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["population"] = pop_res_m["provenance"]
                            st.session_state["_pending_state_updates"] = {
                                "gis_nodes_path": str(out_nodes_csv.resolve()),
                                "gis_nodes_name": out_nodes_csv.name,
                                "gis_alloc_method": "proportional_weights",
                                "pop_alloc_preview": pop_res_m,
                                "data_provenance": prov_copy,
                            }
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="Population / Census layer error")

                up_crit_fac = st.file_uploader(
                    "Critical Facilities GIS/CSV (optional — hospitals, fire stations, schools .csv / .geojson)",
                    type=["csv", "geojson", "json"],
                    key="manual_crit_fac_uploader",
                    help="Columns/properties: name, facility_type, x_utm/lon, y_utm/lat. Snapped to nearest network junction with provenance 'User_Uploaded_Critical_Facilities'.",
                )
                if up_crit_fac is not None:
                    if st.button("Apply uploaded Critical Facilities", icon=":material/local_hospital:", key="btn_apply_manual_crit_fac"):
                        try:
                            cfg_now_cf, _ = build_config_from_state()
                            j_coords_cf = _extract_candidate_nodes_utm(cfg_now_cf, include_sources_and_tank=False)
                            if not j_coords_cf:
                                raise ValueError("Upload or acquire street alignments first so network junctions exist for facility snapping.")
                            parsed_cf = data_acquisition.parse_critical_facilities_file(
                                up_crit_fac.name,
                                up_crit_fac.getvalue(),
                                target_epsg=st.session_state["proj_crs_epsg"],
                                nodes_utm=j_coords_cf,
                            )
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["critical_facilities"] = parsed_cf["provenance"]
                            st.session_state["_pending_state_updates"] = {
                                "critical_facilities": parsed_cf["critical_facilities"],
                                "n1_critical_node_ids": parsed_cf["critical_node_ids"],
                                "data_provenance": prov_copy,
                            }
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="Critical facilities upload error")

            # Live Stage 1 Safeguards & Critical Facilities Status Strip (sigma_DEM, boundary_clipped, facilities)
            t1_sigma_override = (
                float(st.session_state["dem_sigma_override_m"])
                if st.session_state.get("dem_sigma_override_enabled")
                else None
            )
            t1_sigma_m, t1_sigma_basis = hydraulics_sizing.resolve_dem_vertical_uncertainty_m(
                data_provenance=st.session_state.get("data_provenance"),
                explicit_override_m=t1_sigma_override,
            )
            t1_crit_facs_prev = list(st.session_state.get("critical_facilities") or [])
            t1_crit_base = list(st.session_state.get("critical_facilities_base") or [])
            if t1_crit_facs_prev and not t1_crit_base and not st.session_state.get("crit_fac_editor"):
                t1_crit_base = copy.deepcopy(t1_crit_facs_prev)
                st.session_state["critical_facilities_base"] = t1_crit_base

            valid_crit_juncs_map: Dict[str, Tuple[float, float]] = {}
            if live_state_global.get("has_model") and isinstance(live_state_global.get("model"), dict):
                coords_g = live_state_global["model"].get("coordinates") or {}
                for jid in (live_state_global["model"].get("junctions") or {}).keys():
                    xy = coords_g.get(jid)
                    valid_crit_juncs_map[str(jid)] = (
                        (float(xy[0]), float(xy[1])) if (xy is not None and len(xy) >= 2) else (0.0, 0.0)
                    )
            for nid_a, nd_a in (st.session_state.get("auto_acq_nodes") or {}).items():
                if isinstance(nd_a, dict) and "x" in nd_a and "y" in nd_a and str(nid_a) not in valid_crit_juncs_map:
                    valid_crit_juncs_map[str(nid_a)] = (float(nd_a["x"]), float(nd_a["y"]))

            valid_junc_options = sorted(
                set(valid_crit_juncs_map.keys())
                | {str(r.get("node_id") or "").strip() for r in t1_crit_base if str(r.get("node_id") or "").strip()},
                key=_natural_node_sort_key,
            )
            amenity_type_options = list(data_acquisition.CRITICAL_AMENITY_OPTIONS) + ["critical_facility"]
            for r_cf in t1_crit_base:
                at_cf = str(r_cf.get("amenity_type") or "").strip().lower()
                if at_cf and at_cf not in amenity_type_options:
                    amenity_type_options.append(at_cf)

            t1_bc_cnt = int(st.session_state.get("boundary_clipped_node_count", 0))
            sf_c1, sf_c2, sf_c3 = st.columns(3)
            sf_c1.metric("Active DEM sigma_DEM", f"{t1_sigma_m:.2f} m", t1_sigma_basis[:28], border=True, height="stretch")
            sf_c2.metric("Boundary-clipped nodes", str(t1_bc_cnt), "250 m halo check", border=True, height="stretch")
            crit_metric_slot = sf_c3.empty()

            _ed_st_pre = st.session_state.get("crit_fac_editor")
            if isinstance(_ed_st_pre, dict) and (_ed_st_pre.get("added_rows") or _ed_st_pre.get("deleted_rows")):
                t1_crit_exp_cnt = max(
                    0,
                    len(t1_crit_base)
                    + len(_ed_st_pre.get("added_rows") or [])
                    - len(_ed_st_pre.get("deleted_rows") or []),
                )
            else:
                t1_crit_exp_cnt = len(t1_crit_facs_prev)

            t1_crit_synced = list(t1_crit_facs_prev)
            with st.expander(f"Snapped critical facilities ({t1_crit_exp_cnt} asset(s))", expanded=False):
                if valid_junc_options or t1_crit_base:
                    st.caption(
                        "Add, rename, reassign, or delete critical municipal assets below. "
                        "All verified assets immediately sync with the Critical facilities metric and N-1 resilience audit."
                    )
                    if t1_crit_base:
                        cf_base_df = pd.DataFrame([
                            {
                                "name": str(r.get("name") or ""),
                                "amenity_type": str(r.get("amenity_type") or "school"),
                                "node_id": str(r.get("node_id") or ""),
                                "distance_m": float(r.get("distance_m", 0.0) or 0.0),
                                "source": str(r.get("source") or "OSM_Overpass_Amenity_GIS"),
                            }
                            for r in t1_crit_base
                        ])
                    else:
                        cf_base_df = pd.DataFrame({
                            "name": pd.Series(dtype="string"),
                            "amenity_type": pd.Series(dtype="string"),
                            "node_id": pd.Series(dtype="string"),
                            "distance_m": pd.Series(dtype="float64"),
                            "source": pd.Series(dtype="string"),
                        })

                    node_id_col_cfg = (
                        st.column_config.SelectboxColumn(
                            "Snapped junction (node_id)",
                            options=valid_junc_options,
                            required=True,
                            help="Choose a valid network junction ID to audit in N-1 pipe-breakage scenarios.",
                        )
                        if valid_junc_options
                        else st.column_config.TextColumn("Snapped junction (node_id)", required=True)
                    )
                    edited_cf_df = st.data_editor(
                        cf_base_df,
                        width="stretch",
                        num_rows="dynamic",
                        hide_index=True,
                        key="crit_fac_editor",
                        alt="Editable table of critical municipal facilities snapped to water network junctions for N-1 resilience auditing",
                        column_config={
                            "name": st.column_config.TextColumn("Facility name", width="medium", required=True),
                            "amenity_type": st.column_config.SelectboxColumn(
                                "Amenity type",
                                options=amenity_type_options,
                                default="school",
                                required=True,
                            ),
                            "node_id": node_id_col_cfg,
                            "distance_m": st.column_config.NumberColumn(
                                "Snap dist (m)",
                                format="%.1f",
                                default=0.0,
                                disabled=True,
                            ),
                            "source": st.column_config.TextColumn(
                                "Provenance source",
                                default="User_Verified_Critical_Facilities",
                                disabled=True,
                            ),
                        },
                    )
                    ed_cf_state = st.session_state.get("crit_fac_editor")
                    has_cf_edits = bool(
                        isinstance(ed_cf_state, dict)
                        and (ed_cf_state.get("edited_rows") or ed_cf_state.get("added_rows") or ed_cf_state.get("deleted_rows"))
                    )
                    existing_cf_src = str(
                        (st.session_state.get("data_provenance") or {})
                        .get("critical_facilities", {})
                        .get("source", "No_Critical_Facilities_In_Study_Area")
                    )
                    t1_crit_synced, synced_crit_nids, synced_crit_prov = _sync_edited_critical_facilities_df(
                        edited_cf_df,
                        base_rows=t1_crit_base,
                        valid_juncs_map=valid_crit_juncs_map,
                        has_user_edits=has_cf_edits,
                        existing_source_label=existing_cf_src,
                    )
                    if has_cf_edits or t1_crit_synced != t1_crit_facs_prev:
                        st.session_state["critical_facilities"] = t1_crit_synced
                        st.session_state["n1_critical_node_ids"] = synced_crit_nids
                        prov_cf_upd = dict(st.session_state.get("data_provenance") or {})
                        prov_cf_upd["critical_facilities"] = synced_crit_prov
                        st.session_state["data_provenance"] = prov_cf_upd
                        st.session_state["_wds_cfg_dirty_this_rerun"] = True
                else:
                    st.caption(
                        "Acquire an online street network or upload GIS alignments above to populate valid network "
                        "junctions and add or edit critical facilities."
                    )

            crit_src_display = str(
                (st.session_state.get("data_provenance") or {})
                .get("critical_facilities", {})
                .get("source", "No_Critical_Facilities_In_Study_Area")
            )
            crit_metric_slot.metric(
                "Critical facilities",
                str(len(t1_crit_synced)),
                crit_src_display[:28],
                border=True,
                height="stretch",
            )

            st.markdown("**Source / reservoir coordinates & heads (projected UTM)**")
            edited_sources = st.data_editor(
                st.session_state["gis_sources_df"],
                width="stretch",
                num_rows="dynamic",
                hide_index=True,
                alt="Editable table of water source coordinates, optional ground elevations, and minimum and maximum hydraulic heads",
                column_config={
                    "id": st.column_config.TextColumn("Source ID"),
                    "x": st.column_config.NumberColumn("Easting X (m)", format="%.2f"),
                    "y": st.column_config.NumberColumn("Northing Y (m)", format="%.2f"),
                    "elev_m": st.column_config.NumberColumn("Elev z (blank=DEM)", format="%.2f"),
                    "min_head_m": st.column_config.NumberColumn("Min head (m)", format="%.2f"),
                    "max_head_m": st.column_config.NumberColumn("Max head (m)", format="%.2f"),
                },
                key="gis_sources_editor",
            )
            st.session_state["gis_sources_df"] = edited_sources
            if data_editor_has_edits("gis_sources_editor"):
                st.session_state["_wds_cfg_dirty_this_rerun"] = True

            gp1, gp2, gp3 = st.columns(3)
            with gp1:
                st.number_input("Snap tolerance (m)", min_value=0.0, step=0.5, format="%.2f", key="gis_snap_tol")
            with gp2:
                st.number_input(
                    "Sinuosity factor (straight pairs)",
                    min_value=1.0,
                    step=0.05,
                    format="%.2f",
                    key="gis_sinuosity",
                    help="Multiplier >= 1.0 applied only to node-pair links without intermediate polyline vertices.",
                )
            with gp3:
                st.selectbox(
                    "Demand allocation method",
                    options=["proportional_weights", "incident_pipe_length", "uniform"],
                    key="gis_alloc_method",
                )
            st.checkbox("Use 3D path length including vertical ΔZ slope (`use_3d_length`)", key="gis_use_3d_len")

        # Optional secondary legacy .inp mode tucked inside expander
        with st.expander("Optional secondary mode: import a pre-built legacy EPANET .inp / .net file", expanded=st.session_state["use_legacy_inp_mode"]):
            st.toggle(
                "Switch to legacy pre-built EPANET `.inp` mode instead of raw GIS synthesis",
                key="use_legacy_inp_mode",
            )
            if st.session_state["use_legacy_inp_mode"]:
                up_inp = st.file_uploader(
                    "Upload legacy starter EPANET network (.inp or .net)",
                    type=["inp", "net"],
                    key="legacy_inp_uploader",
                )
                if up_inp is not None:
                    saved_inp = save_uploaded_bytes(up_inp.name, up_inp.getvalue(), st.session_state["session_tag"])
                    model, err = parse_uploaded_network(saved_inp)
                    st.session_state["starter_inp_path"] = str(saved_inp)
                    st.session_state["starter_inp_name"] = up_inp.name
                    st.session_state["starter_model_raw"] = model
                    st.session_state["starter_parse_error"] = err

                lc1, lc2 = st.columns(2)
                with lc1:
                    up_ldem = st.file_uploader("Optional legacy DEM overlay CSV", type=["csv"], key="legacy_dem_up")
                    if up_ldem is not None:
                        st.session_state["legacy_dem_csv_path"] = str(
                            save_uploaded_bytes(up_ldem.name, up_ldem.getvalue(), st.session_state["session_tag"])
                        )
                with lc2:
                    up_losm = st.file_uploader("Optional legacy OSM lengths overlay CSV", type=["csv"], key="legacy_osm_up")
                    if up_losm is not None:
                        st.session_state["legacy_osm_csv_path"] = str(
                            save_uploaded_bytes(up_losm.name, up_losm.getvalue(), st.session_state["session_tag"])
                        )

                if st.session_state.get("starter_parse_error"):
                    st.error(st.session_state["starter_parse_error"])
                elif st.session_state.get("starter_model_raw"):
                    st.success(f"Loaded legacy starter network: `{st.session_state['starter_inp_name']}`")

    # ---- Source-Verified Spatial & GIS Auto-Acquisition Layer ----
    manual_spatial_mode = st.session_state.get("spatial_acq_mode") == SPATIAL_MODE_MANUAL
    acq_expander_title = (
        "Source-verified spatial & GIS auto-acquisition (UTM zone detector, OSM streets, global DEM, census/WorldPop allocation)"
        if manual_spatial_mode
        else "Optional census/WorldPop population allocation & active data provenance"
    )
    with st.expander(acq_expander_title, expanded=False):
        st.caption(
            "Every automated spatial layer records explicit source metadata, dataset citation, and UTC timestamp into "
            "`data_provenance` (persisted in `qa_qc_summary.json`)."
        )
        if manual_spatial_mode:
            acq_c1, acq_c2 = st.columns(2, gap="large")
            with acq_c1:
                with st.container(border=True):
                    st.markdown("**1. Deterministic WGS84 UTM zone detector (`pyproj` verified)**")
                    u1, u2 = st.columns(2)
                    with u1:
                        st.number_input("Site longitude (WGS84 °E)", min_value=-180.0, max_value=180.0, step=0.1, format="%.5f", key="wgs84_lon")
                    with u2:
                        st.number_input("Site latitude (WGS84 °N)", min_value=-80.0, max_value=84.0, step=0.1, format="%.5f", key="wgs84_lat")
                    st.text_input(
                        "Optional manual EPSG override (leave blank for deterministic UTM)",
                        key="manual_epsg_override",
                        placeholder="e.g., EPSG:32633",
                    )
                    if st.button("Detect UTM zone & verify via pyproj", icon=":material/my_location:", key="btn_detect_utm", width="stretch"):
                        try:
                            utm_res = data_acquisition.detect_utm_crs_from_wgs84(
                                st.session_state["wgs84_lon"],
                                st.session_state["wgs84_lat"],
                                manual_epsg_override=st.session_state["manual_epsg_override"] or None,
                            )
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["crs"] = utm_res
                            st.session_state["_pending_state_updates"] = {
                                "proj_crs_epsg": utm_res["epsg"],
                                "utm_detection_result": utm_res,
                                "data_provenance": prov_copy,
                            }
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="UTM detection error")

                    if st.session_state.get("utm_detection_result"):
                        ures = st.session_state["utm_detection_result"]
                        st.success(
                            f"**{ures['epsg']}** — {ures['crs_name']} | Datum: {ures['datum']} | "
                            f"Unit: {ures['axis_unit']} | pyproj verified: `{ures['pyproj_verified']}`",
                            icon=":material/public:",
                        )

                with st.container(border=True):
                    st.markdown("**2. OpenStreetMap street graph & metric length extractor**")
                    st.text_input(
                        "City / municipality geocoding query (optional if bbox supplied)",
                        key="osm_city_query",
                        placeholder="e.g., Messina, Italy",
                    )
                    b1, b2, b3, b4 = st.columns(4)
                    with b1:
                        st.number_input("South lat", step=0.01, format="%.5f", key="osm_bbox_south")
                    with b2:
                        st.number_input("West lon", step=0.01, format="%.5f", key="osm_bbox_west")
                    with b3:
                        st.number_input("North lat", step=0.01, format="%.5f", key="osm_bbox_north")
                    with b4:
                        st.number_input("East lon", step=0.01, format="%.5f", key="osm_bbox_east")
                    if st.button("Fetch OSM street alignments (Overpass API)", icon=":material/alt_route:", key="btn_fetch_osm", width="stretch"):
                        try:
                            has_bbox = (
                                st.session_state["osm_bbox_south"] < st.session_state["osm_bbox_north"]
                                and st.session_state["osm_bbox_west"] < st.session_state["osm_bbox_east"]
                            )
                            bbox_arg = (
                                (
                                    float(st.session_state["osm_bbox_south"]),
                                    float(st.session_state["osm_bbox_west"]),
                                    float(st.session_state["osm_bbox_north"]),
                                    float(st.session_state["osm_bbox_east"]),
                                )
                                if has_bbox
                                else None
                            )
                            out_osm = UPLOADS_DIR / st.session_state["session_tag"] / "osm_streets_utm.geojson"
                            local_fb = Path(st.session_state["gis_links_path"]) if st.session_state.get("gis_links_path") else None
                            osm_res = data_acquisition.extract_osm_street_network(
                                target_epsg=st.session_state["proj_crs_epsg"],
                                bbox_wgs84=bbox_arg,
                                city_name=(st.session_state["osm_city_query"] or "").strip() or None,
                                local_fallback_path=local_fb,
                                out_geojson_path=out_osm,
                                discretize=bool(st.session_state.get("disc_enabled", False)),
                                max_reach_length_m=float(st.session_state.get("disc_l_max", 200.0)),
                                max_elevation_step_m=float(st.session_state.get("disc_dz_max", 10.0)),
                                min_reach_length_m=float(st.session_state.get("disc_l_min", 10.0)),
                            )
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["streets"] = osm_res["provenance"]
                            st.session_state["_pending_state_updates"] = {
                                "gis_links_path": osm_res["geojson_path"],
                                "gis_links_name": Path(osm_res["geojson_path"]).name,
                                "data_provenance": prov_copy,
                            }
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="OSM extraction note")

            with acq_c2:
                with st.container(border=True):
                    st.markdown("**3. Provenance-tagged open global DEM elevation sampler**")
                    st.selectbox(
                        "Open global DEM dataset",
                        options=["copernicus_glo30", "srtmgl1"],
                        format_func=lambda x: "Copernicus GLO-30 (30 m, EGM2008)" if x == "copernicus_glo30" else "SRTMGL1 (30 m, EGM96)",
                        key="dem_api_dataset",
                    )
                    if st.button("Sample global DEM for candidate nodes", icon=":material/terrain:", key="btn_sample_dem", width="stretch"):
                        try:
                            cfg_now, _ = build_config_from_state()
                            node_coords = _extract_candidate_nodes_utm(cfg_now, include_sources_and_tank=True)
                            if not node_coords:
                                raise ValueError("Upload or fetch street alignments first so candidate node coordinates exist.")
                            out_dem_csv = UPLOADS_DIR / st.session_state["session_tag"] / f"dem_{st.session_state['dem_api_dataset']}.csv"
                            dem_res = data_acquisition.sample_dem_with_provenance(
                                node_coords_utm=node_coords,
                                target_epsg=st.session_state["proj_crs_epsg"],
                                api_dataset=st.session_state["dem_api_dataset"],
                                out_csv_path=out_dem_csv,
                            )
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["dem"] = dem_res["provenance"]
                            st.session_state["_pending_state_updates"] = {
                                "gis_dem_path": dem_res["csv_path"],
                                "gis_dem_name": Path(dem_res["csv_path"]).name,
                                "data_provenance": prov_copy,
                            }
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="Global DEM sampling error")

                card4_container = st.container(border=True)
        else:
            card4_container = st.container(border=True)

        with card4_container:
            st.markdown("**4. Verified population spatial allocation (exact mass conservation)**")
            up_census = st.file_uploader(
                "Priority 1: Official census / municipal polygons (.geojson)",
                type=["geojson", "json"],
                key="census_geojson_uploader",
            )
            up_pop_tif = st.file_uploader(
                "Priority 2: WorldPop / GHSL gridded population raster (.tif)",
                type=["tif", "tiff"],
                key="pop_raster_uploader",
            )
            st.text_input(
                "Dataset citation (logged to qa_qc_summary.json)",
                key="pop_dataset_citation",
                placeholder="e.g., National Census 2021 / WorldPop 100m",
            )
            if st.button("Allocate verified population P across junctions", icon=":material/groups:", key="btn_alloc_pop", width="stretch"):
                try:
                    cfg_now, _ = build_config_from_state()
                    junc_coords = _extract_candidate_nodes_utm(cfg_now, include_sources_and_tank=False)
                    if not junc_coords:
                        raise ValueError("Upload or fetch street alignments first to extract candidate demand junctions.")
                    census_path = None
                    pop_tif_path = None
                    if up_census is not None:
                        census_path = save_uploaded_bytes(up_census.name, up_census.getvalue(), st.session_state["session_tag"])
                    elif up_pop_tif is not None:
                        pop_tif_path = save_uploaded_bytes(up_pop_tif.name, up_pop_tif.getvalue(), st.session_state["session_tag"])
                    pop_res = data_acquisition.allocate_population_with_provenance(
                        total_population=float(st.session_state["demo_population"]),
                        node_coords_utm=junc_coords,
                        target_epsg=st.session_state["proj_crs_epsg"],
                        census_polygons_geojson=census_path,
                        pop_raster_tif=pop_tif_path,
                        dataset_citation=st.session_state["pop_dataset_citation"],
                    )
                    out_nodes_csv = UPLOADS_DIR / st.session_state["session_tag"] / "nodes_population_allocated.csv"
                    out_nodes_csv.parent.mkdir(parents=True, exist_ok=True)
                    with open(out_nodes_csv, "w", encoding="utf-8", newline="") as nf:
                        nf.write("id,x,y,population\n")
                        for jid, (jx, jy) in junc_coords.items():
                            nf.write(f"{jid},{jx:.3f},{jy:.3f},{pop_res['nodal_population'][jid]:.4f}\n")
                    prov_copy = dict(st.session_state["data_provenance"])
                    prov_copy["population"] = pop_res["provenance"]
                    st.session_state["_pending_state_updates"] = {
                        "gis_nodes_path": str(out_nodes_csv.resolve()),
                        "gis_nodes_name": out_nodes_csv.name,
                        "gis_alloc_method": "proportional_weights",
                        "pop_alloc_preview": pop_res,
                        "data_provenance": prov_copy,
                    }
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc), title="Population allocation error")

            if st.session_state.get("pop_alloc_preview"):
                pp = st.session_state["pop_alloc_preview"]
                st.success(
                    f"Allocated {pp['allocated_sum']:,.2f} / {pp['total_population']:,.2f} inhab "
                    f"(mass error: {pp['mass_conservation_error']:.6f}; source: `{pp['provenance']['source']}`).",
                    icon=":material/check_circle:",
                )

        if st.session_state.get("data_provenance"):
            st.markdown("**Active data provenance ledger (synced to `qa_qc_summary.json`)**")
            st.json(st.session_state["data_provenance"])

    # Evaluate Steps 1-3 live using the core engine (reusing single-pass snapshot when unchanged)
    if snapshot is not None and not st.session_state.get("_wds_cfg_dirty_this_rerun", False):
        cfg_t1 = snapshot.wds_cfg
        live_state = snapshot.live_state
        crs_eval = snapshot.crs_status
    else:
        cfg_t1, _ = build_config_from_state()
        live_state = evaluate_live_network_construction(cfg_t1)
        crs_eval = evaluate_crs_metric_status(st.session_state["proj_crs_epsg"], live_state["model"])

    if st.session_state.pop("_auto_sync_drainage_pending", False):
        if (
            st.session_state.get("execution_mode") == MODE_FULL_CYCLE
            and live_state.get("model") is not None
            and (
                str(st.session_state.get("drain_net_source_label") or "").startswith("Template baseline")
                or bool(st.session_state.get("drain_synced_wds_sig"))
            )
        ):
            p_tot_sync = float(st.session_state["demo_population"]) + (
                0.0 if st.session_state.get("demo_no_floating", True) else float(st.session_state.get("demo_floating_pop", 0))
            )
            sync_res_auto = drainage.sync_wds_junctions_to_drainage_network(live_state["model"], p_tot_sync)
            if sync_res_auto is not None:
                sync_nodes_auto = [
                    {
                        **{k: v for k, v in nd.items() if k not in {"x", "y"}},
                        "cn": float("nan") if nd["cn"] is None else float(nd["cn"]),
                        "phi": float("nan") if nd["phi"] is None else float(nd["phi"]),
                    }
                    for nd in sync_res_auto["nodes"]
                ]
                sync_reaches_auto = [
                    {k: v for k, v in rc.items() if k != "coords"}
                    for rc in sync_res_auto["reaches"]
                ]
                node_extras_auto = {
                    str(nd["id"]): {"node": {k: nd[k] for k in ("x", "y") if k in nd}}
                    for nd in sync_res_auto["nodes"]
                    if "x" in nd and "y" in nd
                }
                reach_extras_auto = {
                    str(rc["id"]): {"coords": rc["coords"]}
                    for rc in sync_res_auto["reaches"]
                    if rc.get("coords")
                }
                st.session_state["_pending_state_updates"] = {
                    "drain_nodes_df": pd.DataFrame(sync_nodes_auto),
                    "drain_reaches_df": pd.DataFrame(sync_reaches_auto),
                    "_drainage_node_extras": node_extras_auto,
                    "_drainage_reach_extras": reach_extras_auto,
                    "drain_net_source_label": sync_res_auto["source_label"],
                    "drain_synced_wds_sig": compute_wds_drainage_sync_sig(live_state["model"], p_tot_sync),
                }
                st.rerun()

    # Pre-evaluate 6-step siting preview for Tab 1 interactive Click-to-Pick terrain map
    dem_pts_t1, _ = _extract_dem_points_and_bbox(
        model=live_state.get("model"),
        dem_path_str=st.session_state.get("gis_dem_path") or "",
        auto_acq_result=st.session_state.get("auto_acq_result"),
    )
    t1_sigma_override = (
        float(st.session_state["dem_sigma_override_m"])
        if st.session_state.get("dem_sigma_override_enabled")
        else None
    )
    siting_t1_prev = hydraulics_sizing.evaluate_reservoir_siting(
        model=live_state.get("model"),
        candidate_dem_points=dem_pts_t1,
        h_min_service_m=float(st.session_state["crit_p_min"]),
        h_max_service_m=float(st.session_state["crit_p_max"]),
        tank_h_min_m=float(st.session_state["tank_h_min"]),
        tank_h_max_m=float(st.session_state["tank_h_max"]),
        delta_hf_max_m=float(st.session_state["siting_dhf_max"]),
        tank_z_min_m=float(st.session_state["tank_z_min"]),
        dem_vertical_uncertainty_m=t1_sigma_override,
        data_provenance=st.session_state.get("data_provenance"),
        preview_z_bounds=None,
    )

    render_interactive_terrain_picker(
        panel_id="tab1",
        model=live_state.get("model"),
        siting_res=siting_t1_prev,
        dem_cand_pts=dem_pts_t1,
        crs_epsg=st.session_state["proj_crs_epsg"],
        auto_acq_result=st.session_state.get("auto_acq_result"),
    )

    if crs_eval["level"] == "success":
        st.caption(f":material/public: {crs_eval['headline']}" + (f" — {crs_eval['details'][0]}" if crs_eval["details"] else ""))
    elif crs_eval["level"] == "warning":
        st.warning(crs_eval["headline"], title="CRS metric note", icon=":material/warning:")
    elif crs_eval["level"] == "info":
        st.caption(f":material/public: {crs_eval['headline']}")
    else:
        st.error(crs_eval["headline"], title="Invalid projected CRS", icon=":material/error:")

    # ---- Automatic Topological Graph Discretization & Simplification Controls ----
    with st.expander(
        "Topological discretization & simplification rules (L_max, Delta_z_max, L_min)",
        icon=":material/tune:",
        expanded=bool(st.session_state.get("disc_enabled", False)),
    ):
        st.caption(
            "Splits long reaches (> L_max) and elevation steps (> Delta_z_max) with exact (< 1e-9) length, demand, and area conservation; "
            "optional L_min micro-stub merging collapses tiny geometric stubs and may introduce a small stub-collapse length delta."
        )
        st.toggle(
            "Enable automatic topological discretization & simplification",
            key="disc_enabled",
            help="Splits long reaches (> L_max), inserts elevation-break nodes (> Delta_z_max), and merges zero-demand micro-stubs (< L_min).",
        )
        dc1, dc2, dc3 = st.columns(3)
        with dc1:
            st.number_input(
                "Max reach length L_max (m)",
                min_value=5.0,
                step=10.0,
                format="%.1f",
                key="disc_l_max",
                disabled=not st.session_state["disc_enabled"],
                help="Any pipe or collector reach longer than L_max is split into ceil(L / L_max) equal sub-reaches.",
            )
        with dc2:
            st.number_input(
                "Max elevation step Delta_z_max (m)",
                min_value=1.0,
                step=1.0,
                format="%.1f",
                key="disc_dz_max",
                disabled=not st.session_state["disc_enabled"],
                help="Insert intermediate break-in-grade nodes where relief or DEM crests/valleys exceed Delta_z_max.",
            )
        with dc3:
            st.number_input(
                "Min micro-segment length L_min (m)",
                min_value=0.0,
                step=1.0,
                format="%.1f",
                key="disc_l_min",
                disabled=not st.session_state["disc_enabled"],
                help="Collapse redundant zero-demand stubs shorter than L_min (protecting reservoirs, tanks, pumps, PRVs, and outfalls).",
            )
        if st.session_state["disc_enabled"] and st.session_state["disc_l_min"] >= st.session_state["disc_l_max"]:
            st.error("L_min must be strictly smaller than L_max.", icon=":material/error:")

    # Live Topological Optimization & Auto-Detection Summary (WDS + Zones/PRVs + Drainage)
    with st.container(border=True):
        st.markdown("**Live network count & topological optimization summary**")
        disc_wds = live_state.get("discretization_audit")
        live_zones_lbl = "Pending network"
        live_zones_delta = "Auto-clustering ready"
        if live_state["model"] is not None and live_state["topology_ok"]:
            try:
                z_live, prv_live, _ = network_remediator.auto_cluster_zones_and_prvs(cfg_t1, live_state["model"])
                live_zones_lbl = f"{len(z_live)} zone(s) / {len(prv_live)} PRV(s)"
                live_zones_delta = "Auto-detected from DEM elevations"
            except Exception as exc_z:
                live_zones_lbl = "Check criteria"
                live_zones_delta = str(exc_z)[:48]

        drain_mh_lbl = "Invalid DAG"
        drain_mh_delta = "Check Drainage collector"
        drain_drop_lbl = "—"
        drain_drop_delta = ""
        drain_disc_live = None
        try:
            d_cfg_live = snapshot.drainage_cfg if snapshot is not None else build_drainage_config_from_state()[0]
            d_sol_live = drainage.solve_collector_network(d_cfg_live)
            drain_disc_live = d_sol_live.get("discretization_audit")
            n_mh_fin = sum(1 for nd in d_sol_live["nodes"].values() if nd["type"] != "outfall")
            n_rc_fin = len(d_sol_live["reaches"])
            if drain_disc_live:
                drain_mh_lbl = f"{drain_disc_live['raw_node_count']} -> {drain_disc_live['final_node_count']} nodes"
                drain_mh_delta = f"{drain_disc_live['raw_link_count']} -> {n_rc_fin} reaches ({n_mh_fin} manholes)"
            else:
                drain_mh_lbl = f"{n_mh_fin} manholes / {n_rc_fin} reaches"
                drain_mh_delta = "Raw drainage DAG"
            drain_drop_lbl = f"{len(d_sol_live['drop_manholes'])} drop MH"
            drain_drop_delta = "Auto-inserted for slope/trench limits"
        except Exception as exc_d:
            err_msg_d = str(exc_d)
            if "catalog" in err_msg_d.lower() or "exhaust" in err_msg_d.lower():
                drain_mh_lbl = "Catalog exhausted"
            drain_mh_delta = err_msg_d[:52]

        if disc_wds:
            wds_nodes_lbl = f"{disc_wds['raw_node_count']} -> {disc_wds['final_node_count']}"
            wds_nodes_delta = f"+{disc_wds['nodes_inserted_length']} L, +{disc_wds['nodes_inserted_elevation']} dZ, -{disc_wds['nodes_merged_micro']} merge"
            wds_links_lbl = f"{disc_wds['raw_link_count']} -> {disc_wds['final_link_count']}"
            wds_links_delta = f"|dL|={disc_wds['length_conservation_error_m']:.2e} m"
        elif live_state["model"] is not None:
            wds_nodes_lbl = f"{len(live_state['model']['junctions'])} junctions"
            wds_nodes_delta = "Discretization off (raw)"
            wds_links_lbl = f"{len(live_state['model']['pipes'])} pipes"
            wds_links_delta = "Raw street/pipe reaches"
        else:
            wds_nodes_lbl = "Awaiting GIS/INP"
            wds_nodes_delta = "Fetch or upload links & DEM above"
            wds_links_lbl = "—"
            wds_links_delta = "—"

        opt1, opt2, opt3, opt4, opt5 = st.columns(5)
        opt1.metric("WDS raw -> final nodes", wds_nodes_lbl, wds_nodes_delta, border=True, height="stretch")
        opt2.metric("WDS raw -> final reaches", wds_links_lbl, wds_links_delta, border=True, height="stretch")
        opt3.metric("Auto pressure zones / PRVs", live_zones_lbl, live_zones_delta, border=True, height="stretch")
        opt4.metric("Drainage manholes & reaches", drain_mh_lbl, drain_mh_delta, border=True, height="stretch")
        opt5.metric("Drainage drop manholes", drain_drop_lbl, drain_drop_delta, border=True, height="stretch")

    if live_state["mode"] == "gis_synthesis" and live_state["synthesis_error"]:
        st.warning(
            live_state["synthesis_error"],
            title="Awaiting complete raw GIS inputs or resolving GIS gate",
            icon=":material/info:",
        )

    # ---- STEP 2 & 3 Diagnostics (Collapsed by default to keep intake uncluttered) ----
    with st.expander("Step 2 & Step 3 live length/DEM refinement, initial pipe sizing & baseline .inp", icon=":material/table_view:", expanded=False):
        st.subheader("Length & DEM elevation refinement", anchor=False)
        if live_state["mode"] == "gis_synthesis":
            if not live_state["synthesis_error"] and live_state.get("synthesis_audit"):
                sa = live_state["synthesis_audit"]
                k1, k2, k3, k4, k5 = st.columns(5)
                k1.metric("Junctions", sa["junction_count"], sa["node_extraction_mode"].replace("_", " "), border=True, height="stretch")
                k2.metric("Refined pipes", sa["pipe_count"], f"{sa['total_refined_length_m']:,.1f} m", border=True, height="stretch")
                k3.metric("Elevation min / max", f"{sa['elevation_min_m']}–{sa['elevation_max_m']} m", f"Span {sa['elevation_span_m']} m", border=True, height="stretch")
                k4.metric("DEM sampler", sa["dem_audit"]["dem_method"], border=True, height="stretch")
                k5.metric("Tank invert z_min", f"{sa['tank_site']['z_min_m']} m", f"DEM {sa['tank_site']['dem_elev_m']} m", border=True, height="stretch")

                if sa["synthesized_feed_links"]:
                    st.caption(
                        "Synthesized source transmission feed link(s): "
                        + ", ".join(f"{f['pipe_id']} ({f['source_id']} -> {f['connected_junction']})" for f in sa["synthesized_feed_links"])
                    )
                st.dataframe(
                    pd.DataFrame(sa["pipe_refinement"]),
                    width="stretch",
                    hide_index=True,
                    alt="Summary table of refined pipe lengths, polyline vertex counts, elevation differences, and length computation methods",
                )
        else:
            if live_state["model"] is not None:
                m_leg = live_state["model"]
                j_elevs = [float(j["elev"]) for j in m_leg["junctions"].values()]
                p_lens = [float(p["length"]) for p in m_leg["pipes"].values()]
                lk1, lk2, lk3, lk4 = st.columns(4)
                lk1.metric("Junctions", len(m_leg["junctions"]), border=True, height="stretch")
                lk2.metric("Pipes", len(m_leg["pipes"]), border=True, height="stretch")
                lk3.metric("Elevation range", f"{min(j_elevs):.1f}–{max(j_elevs):.1f} m", border=True, height="stretch")
                lk4.metric("Total pipe length", f"{sum(p_lens):,.1f} m", border=True, height="stretch")
            else:
                st.caption("Upload a legacy `.inp` file inside the legacy import expander above to inspect topology.")

        st.subheader("Mathematical demand allocation & initial continuity sizing", anchor=False)
        if live_state["mode"] == "gis_synthesis" and live_state["synthesis_audit"] is not None:
            sa = live_state["synthesis_audit"]
            ips = sa["initial_pipe_sizing"]
            s1, s2, s3, s4 = st.columns(4)
            s1.metric("Average / peak flow", f"{sa['q_avg_lps']} / {sa['q_h_max_lps']} L/s", sa["demand_allocation_method"], border=True, height="stretch")
            s2.metric("Sizing basis", ips["sizing_basis"], f"v_design = {ips['design_velocity_mps']} m/s", border=True, height="stretch")
            s3.metric("Commercial pipes sized", len(ips["pipes"]), f"Overflow count: {ips['overflow_count']}", border=True, height="stretch")
            s4.metric("Input & topology gates", "PASS" if (live_state["inputs_ok"] and live_state["topology_ok"]) else "CHECK", border=True, height="stretch")

            st.dataframe(
                pd.DataFrame(ips["pipes"]),
                width="stretch",
                hide_index=True,
                alt="Mathematically sized commercial pipe catalog assignments showing cumulative flow, theoretical continuity diameter, nominal and internal bore diameters, and velocities",
            )

            tmp_inp_buf = tempfile.NamedTemporaryFile(suffix=".inp", delete=False)
            tmp_inp_path = Path(tmp_inp_buf.name)
            tmp_inp_buf.close()
            try:
                solver_backends.write_epanet_inp(live_state["model"], tmp_inp_path)
                synth_inp_bytes = tmp_inp_path.read_bytes()
            finally:
                tmp_inp_path.unlink(missing_ok=True)
            st.download_button(
                "Download synthesized baseline .inp",
                icon=":material/download:",
                data=synth_inp_bytes,
                file_name=f"{_slugify(st.session_state['proj_municipality'])}_synthesized_baseline.inp",
                mime="text/plain",
                width="content",
            )
        elif live_state["mode"] == "legacy_inp" and live_state["model"] is not None:
            st.caption("Legacy `.inp` mode retains original `.inp` pipe diameters while rescaling nodal demands.")
        else:
            st.caption("Complete Step 1 raw GIS inputs to preview demand allocation and continuity-based initial pipe sizing.")

    # Live Core Validator Status (only show heavy error/warning blocks when an action is needed)
    if live_state["inputs_ok"] and live_state["topology_ok"]:
        st.caption(":material/check_circle: Configured inputs and network graph topology passed pre-flight validation.")
        for w in live_state["topology_warnings"]:
            st.warning(w, icon=":material/warning:")
    else:
        vcol1, vcol2 = st.columns(2)
        with vcol1:
            if live_state["inputs_ok"]:
                st.success("All configured parameters pass input validation.", icon=":material/check_circle:")
            else:
                st.error(live_state["inputs_error"], title="Core input validation gate", icon=":material/error:")
        with vcol2:
            if live_state["topology_ok"]:
                st.success("Network graph connectivity passed.", icon=":material/check_circle:")
                for w in live_state["topology_warnings"]:
                    st.warning(w, icon=":material/warning:")
            else:
                st.warning(live_state["topology_error"], title="Topology gate status", icon=":material/warning:")
    return live_state
