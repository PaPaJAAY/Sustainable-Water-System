"""Sidebar renderer — Workspace status, YAML config import/export & completed run loader."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import streamlit as st
import yaml

from services import (
    ENGINE_DIR,
    MODE_DRAINAGE_ONLY,
    MODE_FULL_CYCLE,
    UI_DIR,
    WORKSPACE_RUNS_DIR,
    _slugify,
    list_completed_runs,
)
from state import (
    LiveWorkspaceSnapshot,
    apply_loaded_yaml_to_state,
    build_config_from_state,
    build_drainage_config_from_state,
    init_session_state,
    load_altofonte_workspace_to_state,
)


def render_sidebar(
    solver_probe: Dict[str, Any],
    active_mode: str = MODE_FULL_CYCLE,
    snapshot: Optional[LiveWorkspaceSnapshot] = None,
) -> None:
    st.subheader("Workspace profile", anchor=False)
    profile_opts = {
        "custom_city": "Custom / free workspace (default)",
        "altofonte_project": "Altofonte — Project Design (P=9,742)",
        "altofonte_prga_2008": "Altofonte — PRGA Sicilia 2008 (P=10,031)",
    }
    cur_prof = str(st.session_state.get("workspace_profile") or "custom_city")
    if cur_prof not in profile_opts:
        cur_prof = "custom_city"
    sel_prof = st.selectbox(
        "Calibrated workspace",
        options=list(profile_opts.keys()),
        format_func=lambda k: profile_opts[k],
        index=list(profile_opts.keys()).index(cur_prof),
        key="sidebar_profile_select",
    )
    if st.button("Load selected profile", icon=":material/location_city:", width="stretch", key="btn_apply_profile"):
        st.session_state["_pending_profile_load"] = sel_prof
        st.rerun()

    muni = str(st.session_state.get("proj_municipality") or "New project").strip() or "New project"
    crs = str(st.session_state.get("proj_crs_epsg") or "").strip() or "CRS unset"
    st.caption(f"Project: **{muni}** ({crs})")
    if muni.lower() == "altofonte":
        st.badge(
            "ISTAT 082005 · ATO 1 Palermo · 19PA00AQ0005",
            icon=":material/location_on:",
            color="blue",
        )

    if solver_probe["found"]:
        st.badge(
            f"EPANET v{solver_probe['epanet_header_version']} · SWMM v{solver_probe['swmm_header_version']}",
            icon=":material/verified_user:",
            color="green",
        )
        st.caption(
            f"Core engine `{ENGINE_DIR.name}/` verified from `{Path(solver_probe['external_sources']).name}/`; "
            f"runs saved in `{UI_DIR.name}/workspace_runs/`."
        )
    else:
        st.warning(str(solver_probe["error"]), title="Local solver bundle note", icon=":material/warning:")

    st.subheader("Reopen completed run", anchor=False)
    completed_runs = list_completed_runs()
    if completed_runs:
        run_labels = ["(Current session)"] + [p.name for p in completed_runs]
        selected_run_lbl = st.selectbox("Inspect previous run in Results", run_labels, index=0)
        if selected_run_lbl != "(Current session)":
            st.session_state["active_run_dir"] = str(WORKSPACE_RUNS_DIR / selected_run_lbl)
    else:
        st.caption("No completed runs saved yet.")

    st.subheader("Configuration", anchor=False)
    with st.expander("Load config.yaml", icon=":material/upload_file:", expanded=False):
        up_yaml = st.file_uploader("Upload YAML configuration file", type=["yaml", "yml"], key="yaml_uploader")
        if up_yaml is not None:
            raw_yaml_bytes = up_yaml.getvalue()
            sig = f"{up_yaml.name}:{len(raw_yaml_bytes)}:{hash(raw_yaml_bytes)}"
            if st.button("Apply uploaded config.yaml", icon=":material/upload_file:", type="primary", width="stretch"):
                try:
                    loaded_cfg = yaml.safe_load(raw_yaml_bytes.decode("utf-8"))
                    if not isinstance(loaded_cfg, dict):
                        st.error("Uploaded YAML must contain a mapping at the root level.")
                    else:
                        cfg_kind = apply_loaded_yaml_to_state(loaded_cfg)
                        st.session_state["applied_yaml_sig"] = sig
                        kind_lbl = "WDS Configuration" if cfg_kind == "wds" else "Drainage Configuration"
                        st.success(f"Loaded {kind_lbl} from `{up_yaml.name}`.")
                        st.rerun()
                except Exception as exc:
                    st.error(f"Could not parse YAML file: {exc}")

    cfg_preview_sidebar = snapshot.wds_cfg if snapshot is not None else build_config_from_state()[0]
    yaml_bytes = yaml.safe_dump(cfg_preview_sidebar, sort_keys=False).encode("utf-8")
    st.download_button(
        label="Export current config.yaml",
        icon=":material/download:",
        data=yaml_bytes,
        file_name=f"{_slugify(st.session_state['proj_municipality'])}_config.yaml",
        mime="text/yaml",
        width="stretch",
    )
    if active_mode in {MODE_FULL_CYCLE, MODE_DRAINAGE_ONLY}:
        drain_preview_sidebar = (
            snapshot.drainage_cfg if snapshot is not None else build_drainage_config_from_state()[0]
        )
        drain_yaml_bytes = yaml.safe_dump(drain_preview_sidebar, sort_keys=False).encode("utf-8")
        st.download_button(
            label="Export current drainage_config.yaml",
            icon=":material/download:",
            data=drain_yaml_bytes,
            file_name=f"{_slugify(st.session_state['proj_municipality'])}_drainage_config.yaml",
            mime="text/yaml",
            width="stretch",
            key="dl_export_drainage_yaml",
        )
    if st.button("Reset fields to template", icon=":material/refresh:", width="stretch"):
        st.session_state["_pending_profile_load"] = "custom_city"
        st.rerun()
