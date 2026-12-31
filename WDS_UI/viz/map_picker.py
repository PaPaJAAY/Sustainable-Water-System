"""Interactive Plotly terrain map click-to-pick target selection & DEM elevation resolver."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

import data_acquisition
from services.workspace_io import MAP_CLICK_TARGETS
from spatial._common import _is_finite, _utc_now_iso
from .terrain_map import build_interactive_terrain_plotly_figure


def resolve_map_click_pick(
    selection_event: Any,
    click_target: str,
    current_state: Dict[str, Any],
    model: Optional[Dict[str, Any]] = None,
    dem_path_str: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Resolve a Plotly on_select point click into UTM coordinate, DEM elevation & provenance updates.

    Supports click_target in:
      - 'Set Head Tank (T1)'
      - 'Set Spring / Water Source'
      - 'Set Drainage Outfall'
    """
    if not selection_event:
        return None
    sel = selection_event.get("selection") if isinstance(selection_event, dict) else getattr(selection_event, "selection", None)
    if not sel:
        return None
    pts = sel.get("points") if isinstance(sel, dict) else getattr(sel, "points", None)
    if not pts:
        return None

    pt = pts[0]
    cd = pt.get("customdata") if isinstance(pt, dict) else getattr(pt, "customdata", None)
    if isinstance(cd, (list, tuple)) and len(cd) >= 4:
        picked_id = str(cd[0])
        px, py = float(cd[1]), float(cd[2])
        pz: Optional[float] = float(cd[3]) if cd[3] is not None and _is_finite(cd[3]) else None
    else:
        raw_x = pt.get("x") if isinstance(pt, dict) else getattr(pt, "x", None)
        raw_y = pt.get("y") if isinstance(pt, dict) else getattr(pt, "y", None)
        if not (_is_finite(raw_x) and _is_finite(raw_y)):
            return None
        px, py = float(raw_x), float(raw_y)
        picked_id = f"MAP_({px:.0f},{py:.0f})"
        pz = None

    if dem_path_str and Path(dem_path_str).exists():
        try:
            pkg_dir = Path(__file__).resolve().parent.parent.parent / "WDS_Package_v2"
            if str(pkg_dir) not in sys.path:
                sys.path.insert(0, str(pkg_dir))
            import hydraulics_sizing

            crs_info = hydraulics_sizing.validate_projected_metric_crs(current_state.get("proj_crs_epsg", "EPSG:32633"))
            dem_res, _ = hydraulics_sizing.sample_dem_elevations(
                dem_path_str,
                {"__MAP_PICK__": (px, py)},
                epsg_code=crs_info["epsg_code"],
            )
            pz = round(float(dem_res["__MAP_PICK__"]), 3)
        except Exception:
            pass
    if pz is None and model and picked_id in (model.get("junctions") or {}):
        pz = round(float(model["junctions"][picked_id]["elev"]), 3)
    if pz is None:
        pz = round(float(current_state.get("tank_z_min", 100.0)), 3)

    px, py, pz = round(px, 3), round(py, 3), round(pz, 3)
    click_sig = f"{click_target}:{picked_id}:{px:.2f}:{py:.2f}:{pz:.2f}"
    if click_sig == current_state.get("last_map_click_sig"):
        return None

    import copy as _copy
    import pandas as _pd

    ts = _utc_now_iso()
    prov_copy = _copy.deepcopy(current_state.get("data_provenance") or {})
    updates: Dict[str, Any] = {"last_map_click_sig": click_sig}

    if click_target == "Set Head Tank (T1)":
        h_min_v = float(current_state.get("tank_h_min", 0.5))
        h_max_v = float(current_state.get("tank_h_max", 4.0))
        h_min_hd = float(current_state.get("tank_h_min_head", pz + max(h_max_v - 0.7, h_min_v)))
        h_max_hd = float(current_state.get("tank_h_max_head", pz + h_max_v))
        if not (pz + h_min_v - 1e-4 <= h_min_hd <= h_max_hd <= pz + h_max_v + 1e-4):
            h_min_hd = round(pz + max(h_max_v - 0.7, h_min_v), 2)
            h_max_hd = round(pz + h_max_v, 2)
        prov_copy["tank_site"] = {
            "source": "Interactive_Map_Pick_DEM",
            "node_id": picked_id,
            "x": px,
            "y": py,
            "z_min_m": pz,
            "timestamp_utc": ts,
        }
        updates.update({
            "auto_select_tank_site": False,
            "tab1_auto_select_tank_site": False,
            "gis_tank_x": px,
            "gis_tank_y": py,
            "tab3_tank_x": px,
            "tab3_tank_y": py,
            "tank_z_min": pz,
            "gis_tank_z_from_dem": False,
            "tank_h_min_head": h_min_hd,
            "tank_h_max_head": h_max_hd,
            "data_provenance": prov_copy,
        })
    elif click_target == "Set Spring / Water Source":
        src_df = current_state.get("gis_sources_df")
        if isinstance(src_df, _pd.DataFrame) and not src_df.empty:
            src_copy = src_df.copy()
            src_copy.loc[src_copy.index[0], "x"] = px
            src_copy.loc[src_copy.index[0], "y"] = py
            src_copy.loc[src_copy.index[0], "elev_m"] = pz
        else:
            src_copy = _pd.DataFrame([{"id": "R1", "x": px, "y": py, "elev_m": pz, "min_head_m": pz + 3.3, "max_head_m": pz + 4.0}])
        prov_copy["source_site"] = {
            "source": "Interactive_Map_Pick_DEM",
            "node_id": picked_id,
            "x": px,
            "y": py,
            "elev_m": pz,
            "timestamp_utc": ts,
        }
        updates.update({
            "gis_sources_df": src_copy,
            "data_provenance": prov_copy,
        })
    elif click_target == "Set Drainage Outfall":
        dn_df = current_state.get("drain_nodes_df")
        if isinstance(dn_df, _pd.DataFrame) and not dn_df.empty:
            dn_copy = dn_df.copy()
            out_mask = dn_copy["type"].astype(str).str.lower() == "outfall"
            if out_mask.any():
                dn_copy.loc[dn_copy[out_mask].index[0], "ground_elev_m"] = pz
            updates["drain_nodes_df"] = dn_copy
        prov_copy["drainage_outfall"] = {
            "source": "Interactive_Map_Pick_DEM",
            "node_id": picked_id,
            "x": px,
            "y": py,
            "ground_elev_m": pz,
            "timestamp_utc": ts,
        }
        updates.update({
            "drain_outfall_x": px,
            "drain_outfall_y": py,
            "drain_outfall_elev": pz,
            "data_provenance": prov_copy,
        })
    return updates


def apply_map_click_selection(
    selection_event: Any,
    click_target: str,
    current_state: Dict[str, Any],
    model: Optional[Dict[str, Any]] = None,
    dem_path_str: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Delegate Plotly on_select point click handling to data_acquisition.resolve_map_click_pick."""
    return data_acquisition.resolve_map_click_pick(
        selection_event=selection_event,
        click_target=click_target,
        current_state=current_state,
        model=model,
        dem_path_str=dem_path_str,
    )


def render_interactive_terrain_picker(
    panel_id: str,
    model: Optional[Dict[str, Any]],
    siting_res: Optional[Dict[str, Any]],
    dem_cand_pts: List[Dict[str, Any]],
    crs_epsg: str,
    auto_acq_result: Optional[Dict[str, Any]] = None,
) -> None:
    """Render an offline-capable interactive Plotly UTM terrain map with Click-to-Pick targeting."""
    target_key = f"map_click_target_{panel_id}"
    chart_key = f"interactive_terrain_map_{panel_id}"
    src_df = st.session_state.get("gis_sources_df")
    srcs_list = src_df.to_dict("records") if isinstance(src_df, pd.DataFrame) else []
    tank_xyz = (
        float(st.session_state["gis_tank_x"]),
        float(st.session_state["gis_tank_y"]),
        float(st.session_state["tank_z_min"]),
    )
    outfall_xyz = (
        (
            float(st.session_state["drain_outfall_x"]),
            float(st.session_state["drain_outfall_y"]),
            float(st.session_state.get("drain_outfall_elev") or 0.0),
        )
        if st.session_state.get("drain_outfall_x") is not None and st.session_state.get("drain_outfall_y") is not None
        else None
    )

    fig = build_interactive_terrain_plotly_figure(
        model=model,
        siting_res=siting_res,
        dem_cand_pts=dem_cand_pts,
        crs_epsg=crs_epsg,
        tank_xy_z=tank_xyz,
        sources_list=srcs_list,
        outfall_xy_z=outfall_xyz,
        auto_acq_result=auto_acq_result,
    )
    if fig is None:
        return

    with st.container(border=True):
        st.markdown("**Interactive Click-to-Pick UTM Terrain Map (100% Offline Plotly)**")
        st.radio(
            "Map Click Target",
            options=MAP_CLICK_TARGETS,
            horizontal=True,
            key=target_key,
            help="Select the engineering asset, then click any junction or DEM terrain point on the map to update its UTM coordinates & DEM elevation immediately.",
        )
        sel_evt = st.plotly_chart(
            fig,
            width="stretch",
            key=chart_key,
            on_select="rerun",
            selection_mode="points",
            alt="Interactive projected UTM network and DEM terrain elevation map supporting click-to-pick placement of the Head Tank, Spring Source, and Drainage Outfall",
        )
        upd = apply_map_click_selection(
            sel_evt,
            click_target=st.session_state[target_key],
            current_state=dict(st.session_state),
            model=model,
            dem_path_str=st.session_state.get("gis_dem_path") or "",
        )
        if upd is not None:
            st.session_state["_pending_state_updates"] = upd
            st.rerun()
