"""
WDS_UI/app.py
=============
Thin Streamlit composition entrypoint for WDS Studio (Module A + Module B).
Preserves `sys.dont_write_bytecode = True` before importing `../WDS_Package_v2`
and delegates state, visualization, services, and tabs to modular subpackages.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# Keep WDS_Package_v2 completely pure (prevent .pyc/__pycache__ generation inside core engine)
sys.dont_write_bytecode = True

UI_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = UI_DIR.parent
ENGINE_DIR = (WORKSPACE_ROOT / "WDS_Package_v2").resolve()

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "wds_mplconfig"))

import streamlit as st

from services import (
    EXECUTION_MODES,
    MODE_DRAINAGE_ONLY,
    MODE_FULL_CYCLE,
    MODE_WDS_ONLY,
    WORKSPACE_RUNS_DIR,
    probe_local_solver_sources,
)
from state import (
    LiveWorkspaceSnapshot,
    _apply_pending_state_updates,
    build_live_workspace_snapshot,
    compute_live_demand_summary,
    init_session_state,
    load_altofonte_workspace_to_state,
    restore_conditional_widget_state,
    snapshot_conditional_widget_state,
)
from tabs import (
    render_sidebar,
    render_tab1_gis_intake,
    render_tab2_demographics,
    render_tab3_tank_catalog,
    render_tab4_drainage,
    render_tab5_criteria_run,
    render_tab6_results_exports,
    render_tab_exe1_transmission,
)

st.set_page_config(
    page_title="WDS Studio — Water distribution & urban drainage designer",
    page_icon=":material/water_drop:",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_session_state()
pending_prof = st.session_state.pop("_pending_profile_load", None)
if pending_prof == "altofonte_project":
    load_altofonte_workspace_to_state(scenario="project_design")
elif pending_prof == "altofonte_prga_2008":
    load_altofonte_workspace_to_state(scenario="prga_2008_all02")
elif pending_prof == "custom_city":
    init_session_state(force_reset=True, profile="custom_city")
restore_conditional_widget_state()
_apply_pending_state_updates()
WORKSPACE_RUNS_DIR.mkdir(parents=True, exist_ok=True)
solver_probe = probe_local_solver_sources()

with st.container(border=True):
    hcol1, hcol2 = st.columns([1.15, 1.45], vertical_alignment="center")
    with hcol1:
        st.title("WDS Studio")
        st.caption(
            "Zero-assumption pressurized WDS (EPANET 2.2) & urban drainage (EPA SWMM 5.2) studio calibrated to "
            "Becciu & Paoletti, Twort 6th Ed., Butler & Italian regulations — with 1-click Altofonte calibration preset."
        )
    with hcol2:
        st.segmented_control(
            "Execution workflow mode",
            options=EXECUTION_MODES,
            key="execution_mode",
            label_visibility="collapsed",
            width="stretch",
        )
    active_mode = st.session_state.get("execution_mode") or MODE_FULL_CYCLE

    snapshot: LiveWorkspaceSnapshot = build_live_workspace_snapshot(active_mode)
    st.session_state["_wds_cfg_dirty_this_rerun"] = False
    st.session_state["_drain_cfg_dirty_this_rerun"] = False
    live_state_global = snapshot.live_state
    readiness_stages = snapshot.stages
    st.session_state["global_readiness_stages"] = readiness_stages

    with st.container(horizontal=True, vertical_alignment="center"):
        for stg in readiness_stages:
            badge_col = "green" if stg["ready"] else "orange"
            badge_ico = ":material/check_circle:" if stg["ready"] else ":material/warning:"
            st.badge(stg["title"], icon=badge_ico, color=badge_col)
    next_actions = [f"**{s['title']}:** {s['detail']}" for s in readiness_stages if not s["ready"] and s["stage"] < 5]
    if next_actions:
        st.caption(f"Next action needed — {' | '.join(next_actions[:2])}")
    else:
        st.caption(f"All readiness gates passed for **{active_mode}** — run in **Criteria & run**.")

with st.sidebar:
    render_sidebar(solver_probe, active_mode=active_mode, snapshot=snapshot)

demand_live = compute_live_demand_summary()
q_avg_lps = demand_live["q_avg_lps"]
q_h_max_lps = demand_live["q_h_max_lps"]
q_h_min_lps = demand_live["q_h_min_lps"]

tab_specs = [("gis", ":material/map: Project & GIS setup")]
if active_mode in {MODE_FULL_CYCLE, MODE_WDS_ONLY}:
    tab_specs.append(("demo", ":material/groups: Population & demand"))
    tab_specs.append(("exe1", ":material/waves: Transmission (Exe #1)"))
    tab_specs.append(("tank", ":material/water_damage: Source, tank & catalog"))
if active_mode in {MODE_FULL_CYCLE, MODE_DRAINAGE_ONLY}:
    tab_specs.append(("drain", ":material/water: Drainage collector"))
tab_specs.append(("run", ":material/play_circle: Criteria & run"))
tab_specs.append(("results", ":material/analytics: Results & exports"))

tab_widgets = st.tabs([lbl for _, lbl in tab_specs])
live_state = live_state_global

for (tab_id, _), tab_box in zip(tab_specs, tab_widgets):
    with tab_box:
        if tab_id == "gis":
            live_state = render_tab1_gis_intake(live_state_global, snapshot=snapshot)
        elif tab_id == "demo":
            q_avg_lps, q_h_max_lps, q_h_min_lps = render_tab2_demographics(active_mode)
        elif tab_id == "exe1":
            render_tab_exe1_transmission()
        elif tab_id == "tank":
            render_tab3_tank_catalog(live_state, q_avg_lps, q_h_max_lps, q_h_min_lps, snapshot=snapshot)
        elif tab_id == "drain":
            render_tab4_drainage(active_mode, live_state, q_avg_lps, snapshot=snapshot)
        elif tab_id == "run":
            render_tab5_criteria_run(active_mode, live_state, snapshot=snapshot)
        elif tab_id == "results":
            render_tab6_results_exports(active_mode)

snapshot_conditional_widget_state()
