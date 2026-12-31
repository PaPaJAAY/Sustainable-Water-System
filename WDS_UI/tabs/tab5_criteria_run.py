"""Tab 5 renderer — Hydraulic criteria, regulatory standards, zoning, N-1 & unified execution gate."""
from __future__ import annotations

import io
import json
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import streamlit as st

import data_acquisition
import network_remediator
import water_cycle
from services import (
    ENGINE_DIR,
    MODE_DRAINAGE_ONLY,
    MODE_FULL_CYCLE,
    MODE_WDS_ONLY,
    WORKSPACE_RUNS_DIR,
    _is_inside_dir,
    _slugify,
)
from state import (
    LiveWorkspaceSnapshot,
    build_config_from_state,
    build_drainage_config_from_state,
    build_transmission_config_from_state,
    evaluate_crs_metric_status,
    evaluate_live_drainage_validation,
    evaluate_live_network_construction,
    validate_manual_tank_coordinates,
)


def render_tab5_criteria_run(
    active_mode: str,
    live_state: Dict[str, Any],
    snapshot: Optional[LiveWorkspaceSnapshot] = None,
) -> None:
    st.header("Criteria, governance & workflow execution", icon=":material/play_circle:", anchor=False)
    st.caption(f"Selected workflow: **{active_mode}**")

    ccol1, ccol2 = st.columns(2, gap="large")

    with ccol1:
        with st.container(border=True):
            st.subheader("Allowable hydraulic limits & standards", anchor=False)
            reg_lib = data_acquisition.load_regulatory_standards()
            reg_names = list(reg_lib.keys())
            if st.session_state.get("reg_standard_select") not in reg_names:
                st.session_state["reg_standard_select"] = data_acquisition.PRESET_MANUAL_SPEC

            rs1, rs2 = st.columns([1.45, 0.85], vertical_alignment="bottom")
            with rs1:
                sel_reg_name = st.selectbox(
                    "Regulatory standard preset",
                    options=reg_names,
                    key="reg_standard_select",
                )
            with rs2:
                if st.button(
                    "Apply standard",
                    icon=":material/gavel:",
                    key="btn_apply_reg_standard",
                    type="primary",
                    width="stretch",
                ):
                    chosen_std = reg_lib[sel_reg_name]
                    prov_copy = dict(st.session_state["data_provenance"])
                    prov_copy["regulatory_standard"] = sel_reg_name
                    upd_std: Dict[str, Any] = {
                        "reg_loaded_preset_name": sel_reg_name,
                        "reg_citation_rationale": str(chosen_std.get("citation_rationale") or ""),
                        "criteria_manual_unlocked": True,
                        "criteria_source_label": f"Regulatory standard: {sel_reg_name}",
                        "data_provenance": prov_copy,
                    }
                    if chosen_std.get("scope") != "manual":
                        cit_lines = list(chosen_std.get("citation_lines") or [chosen_std.get("citation_rationale", "")])
                        upd_std["proj_assumptions"] = data_acquisition.merge_citations_without_duplicates(
                            st.session_state.get("proj_assumptions", ""),
                            cit_lines,
                        )
                    if chosen_std.get("p_min_m") is not None:
                        upd_std["crit_p_min"] = float(chosen_std["p_min_m"])
                    if chosen_std.get("p_max_m") is not None:
                        upd_std["crit_p_max"] = float(chosen_std["p_max_m"])
                    if chosen_std.get("delta_h_max_m") is not None:
                        upd_std["crit_dh_max"] = float(chosen_std["delta_h_max_m"])
                    if chosen_std.get("v_min_mps") is not None:
                        upd_std["crit_u_sc"] = float(chosen_std["v_min_mps"])
                    if chosen_std.get("v_max_mps") is not None:
                        upd_std["crit_v_max"] = float(chosen_std["v_max_mps"])
                    if chosen_std.get("p_min_emerg_m") is not None:
                        upd_std["n1_p_min_emerg"] = float(chosen_std["p_min_emerg_m"])
                    if chosen_std.get("p_min_crit_m") is not None:
                        upd_std["n1_p_min_crit"] = float(chosen_std["p_min_crit_m"])
                    if chosen_std.get("n_minus_1_demand_basis"):
                        upd_std["n1_demand_basis"] = str(chosen_std["n_minus_1_demand_basis"])
                        upd_std["n1_enabled"] = True
                    if chosen_std.get("scope") == "drainage":
                        if chosen_std.get("drain_v_min_mps") is not None:
                            upd_std["drain_v_min"] = float(chosen_std["drain_v_min_mps"])
                        if chosen_std.get("drain_v_max_mps") is not None:
                            upd_std["drain_v_max"] = float(chosen_std["drain_v_max_mps"])
                    st.session_state["_pending_state_updates"] = upd_std
                    st.rerun()

            live_reg_lbl, live_reg_det = data_acquisition.compute_regulatory_provenance_label(
                str(st.session_state.get("reg_loaded_preset_name") or data_acquisition.PRESET_MANUAL_SPEC),
                {
                    "p_min_m": float(st.session_state["crit_p_min"]),
                    "p_max_m": float(st.session_state["crit_p_max"]),
                    "v_min_mps": float(st.session_state["crit_u_sc"]),
                    "v_max_mps": float(st.session_state["crit_v_max"]),
                    "p_min_emerg_m": float(st.session_state.get("n1_p_min_emerg", 5.0)),
                    "p_min_crit_m": float(st.session_state.get("n1_p_min_crit", 12.0)),
                    "n_minus_1_demand_basis": str(st.session_state.get("n1_demand_basis") or ""),
                },
                reg_lib,
            )
            mod_note = f" (modified: `{', '.join(live_reg_det['modified_parameters'].keys())}`)" if live_reg_det.get("modified") else ""
            st.caption(f"Active standard provenance: **{live_reg_lbl}**{mod_note} | {st.session_state['criteria_source_label']}")
            if (
                str(st.session_state.get("criteria_source_label") or "").startswith("Template baseline")
                and str(st.session_state.get("reg_loaded_preset_name") or "") == data_acquisition.PRESET_MANUAL_SPEC
            ):
                st.warning(
                    "Hydraulic limits are still on generic template values. Select a regional preset and click **Apply standard**, "
                    "or upload/edit a custom specification under **Upload criteria file, manual edit unlock, tolerances & rationale**.",
                    title="Hydraulic criteria are still on template baseline",
                    icon=":material/warning:",
                )

            crit_locked = not bool(st.session_state["criteria_manual_unlocked"])
            r1a, r1b = st.columns(2)
            with r1a:
                st.number_input("Min pressure P_min (m)", min_value=0.0, step=1.0, format="%.1f", key="crit_p_min", disabled=crit_locked)
                st.number_input("Max velocity v_max (m/s)", min_value=0.1, step=0.1, format="%.2f", key="crit_v_max", disabled=crit_locked)
            with r1b:
                st.number_input("Max pressure P_max (m)", min_value=1.0, step=1.0, format="%.1f", key="crit_p_max", disabled=crit_locked)
                st.number_input("Self-cleansing u_sc (m/s)", min_value=0.0, step=0.01, format="%.2f", key="crit_u_sc", disabled=crit_locked)
            st.number_input("Max diurnal pressure swing Delta_H_max (m)", min_value=0.5, step=1.0, format="%.1f", key="crit_dh_max", disabled=crit_locked)

            gem15_stats_t5 = st.session_state.get("gem15_building_stats")
            if isinstance(gem15_stats_t5, dict) and gem15_stats_t5.get("max_building_height_m") is not None:
                h_bldg_t5 = float(gem15_stats_t5["max_building_height_m"])
                p95_bldg_t5 = float(gem15_stats_t5.get("p95_building_height_m", h_bldg_t5))
                corr_p95_t5 = gem15_stats_t5.get("corridor_p95_building_height_m")
                adv_h_t5 = float(corr_p95_t5) if corr_p95_t5 is not None else p95_bldg_t5
                adv_tag_t5 = "Corridor P95" if corr_p95_t5 is not None else "Tile P95"
                peak_roof_t5 = float(gem15_stats_t5.get("max_roof_elevation_m", 0.0))
                sug_pmin_t5 = float(gem15_stats_t5.get("suggested_p_min_m", adv_h_t5 + 5.0))
                with st.container(border=True):
                    st.markdown("**GEM-15 v1.1 Building Height & Roof Elevation Advisory**")
                    if sug_pmin_t5 > 25.0:
                        st.warning(
                            f"GEM-15 steep-hill nDSM outlier detected (suggested P_min = **{sug_pmin_t5:.1f} m** > 25 m). "
                            "On hillside municipalities like Altofonte, verify against EPSG:32632 TINITALY 10 m DEM "
                            "before overriding regulatory P_min (15.0 m).",
                            icon=":material/warning:",
                        )
                    st.caption(
                        f"{adv_tag_t5} $H_{{\\text{{bldg}}}}$ = **{adv_h_t5:.1f} m** (tile max outlier: {h_bldg_t5:.1f} m) | "
                        f"Peak roof = **{peak_roof_t5:.1f} m** | "
                        f"Suggested $P_{{\\min}} = H_{{\\text{{P95}}}} + 5\\text{{ m}}$ = **{sug_pmin_t5:.1f} m** "
                        "(isolated tall towers rely on private booster pumps / *autoclavi*)"
                    )
                    if st.button(
                        f"Apply GEM-15 suggested P_min = {sug_pmin_t5:.1f} m",
                        icon=":material/vertical_align_top:",
                        key="btn_apply_gem15_p_min_tab5",
                        width="stretch",
                    ):
                        prov_t5 = dict(st.session_state.get("data_provenance") or {})
                        prov_t5["design_criteria"] = {
                            "source": "GEM15_v1_1_Building_Height_Criteria",
                            "max_building_height_m": h_bldg_t5,
                            "suggested_p_min_m": round(sug_pmin_t5, 1),
                            "timestamp_utc": data_acquisition._utc_now_iso(),
                        }
                        st.session_state["_pending_state_updates"] = {
                            "crit_p_min": round(sug_pmin_t5, 1),
                            "criteria_manual_unlocked": True,
                            "criteria_source_label": f"GEM-15 v1.1 roof-height criterion (H_bldg {h_bldg_t5:.1f} m + 5.0 m)",
                            "data_provenance": prov_t5,
                        }
                        st.rerun()

            with st.expander("Upload criteria file, manual edit unlock, tolerances & rationale", icon=":material/upload_file:", expanded=False):
                up_crit = st.file_uploader(
                    "Upload regional design-code criteria (.csv, .xlsx, .json, .yaml)",
                    type=["csv", "xlsx", "json", "yaml", "yml"],
                    key="criteria_file_uploader",
                    help="Required fields: p_min_m, p_max_m, delta_h_max_m, v_max_mps, u_sc_mps (optional: eps_recovery_tol_m, swmm_continuity_tol_pct, firefighting fields).",
                )
                cb1, cb2 = st.columns(2)
                with cb1:
                    if up_crit is not None:
                        if st.button("Load & validate criteria file", icon=":material/upload_file:", key="btn_apply_criteria_file", type="primary", width="stretch"):
                            try:
                                parsed_c = data_acquisition.parse_design_criteria_file(up_crit.name, up_crit.getvalue())
                                cvals = parsed_c["criteria"]
                                prov_copy = dict(st.session_state["data_provenance"])
                                prov_copy["design_criteria"] = parsed_c["provenance"]
                                updates: Dict[str, Any] = {
                                    "crit_p_min": float(cvals["p_min_m"]),
                                    "crit_p_max": float(cvals["p_max_m"]),
                                    "crit_dh_max": float(cvals["delta_h_max_m"]),
                                    "crit_v_max": float(cvals["v_max_mps"]),
                                    "crit_u_sc": float(cvals["u_sc_mps"]),
                                    "criteria_source_label": f"Uploaded file `{up_crit.name}`",
                                    "criteria_manual_unlocked": False,
                                    "data_provenance": prov_copy,
                                }
                                if "eps_recovery_tol_m" in cvals:
                                    updates["crit_eps_tol"] = float(cvals["eps_recovery_tol_m"])
                                if "swmm_continuity_tol_pct" in cvals:
                                    updates["crit_swmm_tol"] = float(cvals["swmm_continuity_tol_pct"])
                                if "n_hydrants" in cvals:
                                    updates["ff_n_hydrants"] = int(cvals["n_hydrants"])
                                if "flow_per_hydrant_lps" in cvals:
                                    updates["ff_flow_lps"] = float(cvals["flow_per_hydrant_lps"])
                                if "duration_hours" in cvals:
                                    updates["ff_duration_h"] = float(cvals["duration_hours"])
                                if "emergency_reserve_hours" in cvals:
                                    updates["emergency_reserve_h"] = float(cvals["emergency_reserve_hours"])
                                st.session_state["_pending_state_updates"] = updates
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc), title="Design criteria file validation error")
                with cb2:
                    if not st.session_state["criteria_manual_unlocked"]:
                        if st.button("Enter / edit manually", icon=":material/edit:", key="btn_unlock_criteria_manual", width="stretch"):
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["design_criteria"] = {
                                "source": "Manual_User_Entry",
                                "timestamp_utc": data_acquisition._utc_now_iso(),
                            }
                            st.session_state["_pending_state_updates"] = {
                                "criteria_manual_unlocked": True,
                                "criteria_source_label": "Manual interactive entry (unlocked)",
                                "data_provenance": prov_copy,
                            }
                            st.rerun()
                    else:
                        if st.button("Lock criteria inputs", icon=":material/lock:", key="btn_lock_criteria_manual", width="stretch"):
                            st.session_state["_pending_state_updates"] = {"criteria_manual_unlocked": False}
                            st.rerun()

                tol1, tol2 = st.columns(2)
                with tol1:
                    st.number_input("EPS tank recovery tol. (m)", min_value=0.001, step=0.005, format="%.3f", key="crit_eps_tol", disabled=crit_locked)
                with tol2:
                    st.number_input("SWMM continuity tol. (%)", min_value=0.05, step=0.1, format="%.2f", key="crit_swmm_tol", disabled=crit_locked)

                st.text_area(
                    "Regulatory citation & rationale (editable)",
                    key="reg_citation_rationale",
                    height=80,
                )

            with st.expander("Save or delete custom standards", icon=":material/bookmark_add:", expanded=False):
                st.text_input(
                    "New or updated custom standard name",
                    key="custom_std_name",
                    placeholder="e.g., Municipal Concession 2026",
                )
                if st.button(
                    "Save current parameters as custom standard",
                    icon=":material/bookmark_add:",
                    key="btn_save_custom_standard",
                    width="stretch",
                ):
                    try:
                        saved_rec = data_acquisition.save_custom_regulatory_standard(
                            st.session_state["custom_std_name"],
                            {
                                "p_min_m": float(st.session_state["crit_p_min"]),
                                "p_max_m": float(st.session_state["crit_p_max"]),
                                "delta_h_max_m": float(st.session_state["crit_dh_max"]),
                                "v_min_mps": float(st.session_state["crit_u_sc"]),
                                "v_max_mps": float(st.session_state["crit_v_max"]),
                                "p_min_emerg_m": float(st.session_state["n1_p_min_emerg"]),
                                "p_min_crit_m": float(st.session_state["n1_p_min_crit"]),
                                "n_minus_1_demand_basis": str(st.session_state["n1_demand_basis"]),
                                "citation_rationale": str(st.session_state["reg_citation_rationale"]),
                            },
                        )
                        st.session_state["_pending_state_updates"] = {
                            "reg_standard_select": saved_rec["name"],
                            "reg_loaded_preset_name": saved_rec["name"],
                            "custom_std_name": "",
                        }
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc), title="Could not save custom standard")

                user_custom_names = [k for k, v in reg_lib.items() if not v.get("read_only", True)]
                if user_custom_names:
                    dc1, dc2 = st.columns([1.4, 0.8], vertical_alignment="bottom")
                    with dc1:
                        del_target = st.selectbox(
                            "User-saved custom standards",
                            options=user_custom_names,
                            key="delete_custom_std_select",
                        )
                    with dc2:
                        if st.button(
                            "Delete custom standard",
                            icon=":material/delete:",
                            key="btn_delete_custom_standard",
                            width="stretch",
                        ):
                            try:
                                data_acquisition.delete_custom_regulatory_standard(del_target)
                                upd_del: Dict[str, Any] = {}
                                if st.session_state.get("reg_standard_select") == del_target:
                                    upd_del["reg_standard_select"] = data_acquisition.PRESET_MANUAL_SPEC
                                if st.session_state.get("reg_loaded_preset_name") == del_target:
                                    upd_del["reg_loaded_preset_name"] = data_acquisition.PRESET_MANUAL_SPEC
                                st.session_state["_pending_state_updates"] = upd_del
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc), title="Could not delete custom standard")

    with ccol2:
        with st.container(border=True):
            st.subheader("Automation & reliability controls", anchor=False)
            rc1, rc2 = st.columns(2)
            with rc1:
                st.checkbox("Enable closed-loop PRV calibration", key="run_auto_calibrate")
            with rc2:
                st.checkbox("Enable automatic pipe upsizing", key="run_auto_upsize", help="Automatically upsizes bottleneck pipes during remediation.")

            st.toggle(
                "Enable N-1 pipe breakage contingency (PDA) & isolation valve audit",
                key="n1_enabled",
                help="Evaluates Tarjan bridges, top-K looped arterials, Wagner PDA, and isolation valve spacing.",
            )

            with st.expander("Advanced zoning, calibration & overflow policies", icon=":material/tune:", expanded=False):
                z1a, z1b = st.columns(2)
                with z1a:
                    st.selectbox("Zoning mode", options=["auto", "manual"], key="zoning_mode", help="Configures zoning.mode.")
                    st.number_input(
                        "Optional head-loss margin (m)",
                        min_value=0.0,
                        step=0.5,
                        format="%.2f",
                        key="zoning_hl_margin",
                        help="Defaults to 0.0 (data-driven elevation zoning without hidden margins).",
                    )
                    st.selectbox(
                        "Catalog overflow policy",
                        options=["error", "warn"],
                        key="pipe_overflow_policy",
                        help="Configures pipes.catalog_overflow_policy.",
                    )
                with z1b:
                    st.selectbox(
                        "Non-convergence policy",
                        options=["error", "best_candidate"],
                        key="cal_non_conv_policy",
                        help="Configures calibration.non_convergence_policy.",
                    )
                    st.number_input(
                        "Optional pressure buffer (m)",
                        min_value=0.0,
                        step=0.5,
                        format="%.2f",
                        key="zoning_p_buffer",
                        help="Defaults to 0.0 (exact midpoint of feasible HGL window).",
                    )
                    st.number_input("Calibration max iterations", min_value=1, max_value=100, step=1, key="cal_max_iter")

                st.number_input("Calibration stagnation limit", min_value=1, max_value=20, step=1, key="cal_stag_lim")

                if st.session_state["zoning_mode"] == "manual":
                    mc1, mc2 = st.columns(2)
                    with mc1:
                        st.text_area("Manual zones (YAML list)", key="zoning_manual_zones_yaml", height=140, help="Sets zoning.zones.")
                    with mc2:
                        st.text_area("Manual PRVs (YAML list)", key="zoning_manual_prvs_yaml", height=140, help="Sets zoning.prvs.")

            with st.expander("N-1 contingency thresholds & critical facility junctions", icon=":material/shield:", expanded=False):
                n1_c1, n1_c2, n1_c3 = st.columns(3)
                with n1_c1:
                    st.number_input(
                        "Emergency P_min,emerg (m) *",
                        min_value=0.0,
                        step=0.5,
                        format="%.1f",
                        key="n1_p_min_emerg",
                        help="Zero-assumption guard: must be > 0 m when N-1 audit is enabled.",
                    )
                with n1_c2:
                    st.number_input(
                        "Critical P_min,crit (m) *",
                        min_value=0.0,
                        step=0.5,
                        format="%.1f",
                        key="n1_p_min_crit",
                        help="Required (> 0 m) whenever critical facility nodes are selected.",
                    )
                with n1_c3:
                    st.selectbox(
                        "N-1 demand basis *",
                        options=["Q_g_max", "Q_avg", "Q_h_max"],
                        key="n1_demand_basis",
                        help="Explicit municipal contingency demand loading basis.",
                    )
                n1_c4, n1_c5 = st.columns(2)
                with n1_c4:
                    st.number_input(
                        "Max isolation segment (m)",
                        min_value=25.0,
                        step=50.0,
                        format="%.1f",
                        key="n1_max_segment_len",
                        help="Maximum pipe segment length between isolation valves (default 400 m).",
                    )
                with n1_c5:
                    st.number_input(
                        "Top-K looped arterials",
                        min_value=1,
                        max_value=30,
                        step=1,
                        key="n1_top_k",
                    )

                avail_crit_juncs = sorted(
                    set((live_state.get("model") or {}).get("junctions", {}).keys())
                    | set(st.session_state.get("n1_critical_node_ids") or [])
                )
                st.multiselect(
                    "Critical facility junctions (pre-populated from GIS intake; editable)",
                    options=avail_crit_juncs,
                    key="n1_critical_node_ids",
                    help="Remains empty when zero hospitals, clinics, fire stations, or schools exist unless explicitly selected.",
                )

    st.subheader("Pre-flight gate & execution", anchor=False)
    if snapshot is not None and not st.session_state.get("_wds_cfg_dirty_this_rerun", False):
        cfg_run = snapshot.wds_cfg
        cfg_parse_warns = snapshot.wds_parse_warnings
        preflight = snapshot.live_state
        crs_run = snapshot.crs_status
    else:
        cfg_run, cfg_parse_warns = build_config_from_state()
        preflight = evaluate_live_network_construction(cfg_run)
        crs_run = evaluate_crs_metric_status(cfg_run["project"]["crs_epsg"], preflight["model"])

    if snapshot is not None and not st.session_state.get("_drain_cfg_dirty_this_rerun", False):
        drain_cfg_run = snapshot.drainage_cfg
        drain_parse_warns = snapshot.drainage_parse_warnings
        drain_preflight = snapshot.drainage_state
    else:
        drain_cfg_run, drain_parse_warns = build_drainage_config_from_state()
        drain_preflight = evaluate_live_drainage_validation(drain_cfg_run, active_mode)

    if active_mode == MODE_FULL_CYCLE:
        pf1, pf2, pf3, pf4, pf5 = st.columns(5)
        pf1.metric("Module A Network", "READY" if preflight["has_model"] else "PENDING", preflight["mode"], border=True, height="stretch")
        pf2.metric("Module A Gates", "PASS" if (preflight["inputs_ok"] and preflight["topology_ok"] and preflight["catalog_ok"]) else "CHECK", border=True, height="stretch")
        pf3.metric("Sanitary Bridge", f"f={st.session_state['drain_wds_return_factor']:.2f}", "PASS" if drain_preflight["return_factor_ok"] else "FAIL", border=True, height="stretch")
        pf4.metric("Module B DAG", "PASS" if drain_preflight["ok"] else "FAIL", f"{drain_preflight['reach_count']} reaches", border=True, height="stretch")
        pf5.metric("Projected CRS", "PASS" if crs_run["level"] != "error" else "FAIL", cfg_run["project"]["crs_epsg"], border=True, height="stretch")
    elif active_mode == MODE_WDS_ONLY:
        pf1, pf2, pf3, pf4 = st.columns(4)
        pf1.metric("Steps 1–3 Network", "READY" if preflight["has_model"] else "PENDING", preflight["mode"], border=True, height="stretch")
        pf2.metric("Input gate", "PASS" if preflight["inputs_ok"] else "FAIL", border=True, height="stretch")
        pf3.metric("Topology gate", "PASS" if preflight["topology_ok"] else "FAIL", border=True, height="stretch")
        pf4.metric("Pipe catalog", "PASS" if preflight["catalog_ok"] else "FAIL", border=True, height="stretch")
    else:
        pf1, pf2, pf3 = st.columns(3)
        pf1.metric("Module B DAG & Runoff", "PASS" if drain_preflight["ok"] else "FAIL", f"{drain_preflight['node_count']} nodes", border=True, height="stretch")
        pf2.metric("Collector Reaches", drain_preflight["reach_count"], drain_cfg_run["system_type"], border=True, height="stretch")
        pf3.metric("Projected CRS", "PASS" if crs_run["level"] != "error" else "FAIL", cfg_run["project"]["crs_epsg"], border=True, height="stretch")

    for pw in cfg_parse_warns + drain_parse_warns:
        st.warning(pw)
    if active_mode in {MODE_FULL_CYCLE, MODE_WDS_ONLY} and preflight["synthesis_error"]:
        st.warning(preflight["synthesis_error"], title="Module A network synthesis / loading gate")
    manual_tank_preflight = {"valid": True, "error": "", "bbox": None}
    if (
        active_mode in {MODE_FULL_CYCLE, MODE_WDS_ONLY}
        and cfg_run["topology"]["input_mode"] == "gis_synthesis"
        and not bool(st.session_state.get("auto_select_tank_site", True))
    ):
        manual_tank_preflight = validate_manual_tank_coordinates(
            st.session_state["gis_tank_x"],
            st.session_state["gis_tank_y"],
            model=preflight.get("model"),
            dem_path_str=st.session_state.get("gis_dem_path") or "",
            auto_acq_result=st.session_state.get("auto_acq_result"),
        )
        if not manual_tank_preflight["valid"]:
            st.error(manual_tank_preflight["error"], title="Manual tank site coordinate gate", icon=":material/error:")
    if active_mode in {MODE_FULL_CYCLE, MODE_DRAINAGE_ONLY} and not drain_preflight["ok"]:
        st.error(drain_preflight["error"], title="Module B validation gate")
    if crs_run["level"] == "error":
        st.error(crs_run["headline"], title="CRS error")
    elif crs_run["level"] == "warning":
        st.warning(crs_run["headline"], title="CRS warning")

    out_dir_candidate = Path(st.session_state["output_dir_str"]).resolve() if st.session_state["output_dir_str"].strip() else (
        WORKSPACE_RUNS_DIR / f"{_slugify(cfg_run['project']['municipality'])}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )
    isolation_blocked = _is_inside_dir(out_dir_candidate, ENGINE_DIR)
    if isolation_blocked:
        st.error("Output directory points inside `WDS_Package_v2/`. Change the output folder in Tab 1 before running.")

    run_btn_label = {
        MODE_FULL_CYCLE: "Validate & run Full Integrated Water Cycle (Module A -> Module B)",
        MODE_WDS_ONLY: "Validate & run Pressurized WDS Only (Module A)",
        MODE_DRAINAGE_ONLY: "Validate & run Drainage Collector Only (Module B)",
    }[active_mode]
    run_clicked = st.button(
        run_btn_label,
        icon=":material/play_arrow:",
        type="primary",
        width="stretch",
        disabled=isolation_blocked,
        key="btn_execute_workflow",
    )

    if run_clicked:
        st.session_state["last_run_error"] = None
        st.session_state["last_run_diagnostics"] = None
        st.session_state["last_run_stdout"] = ""

        if crs_run["level"] == "error":
            st.error(f"Cannot execute workflow due to invalid CRS: {crs_run['headline']}")
        elif not manual_tank_preflight["valid"]:
            st.session_state["last_run_error"] = manual_tank_preflight["error"]
            st.error(manual_tank_preflight["error"], title="Cannot execute — invalid manual tank coordinates")
        else:
            with st.status(f"Executing {active_mode}...", expanded=True) as status_box:
                buf = io.StringIO()
                try:
                    prebuilt_bundle = (
                        {
                            "resolved_cfg": preflight["resolved_cfg"],
                            "model": preflight["model"],
                            "synthesis_audit": preflight.get("synthesis_audit"),
                            "discretization_audit": preflight.get("discretization_audit"),
                        }
                        if (preflight.get("has_model") and preflight.get("model") is not None and preflight.get("resolved_cfg") is not None)
                        else None
                    )
                    run_result = water_cycle.run_water_cycle(
                        (cfg_run, drain_cfg_run),
                        active_mode=active_mode,
                        out_dir=out_dir_candidate,
                        auto_calibrate=bool(st.session_state["run_auto_calibrate"]),
                        auto_upsize=bool(st.session_state["run_auto_upsize"]),
                        baseline_snapshot=st.session_state.get("baseline_snapshot"),
                        data_provenance=st.session_state.get("data_provenance") or {},
                        prebuilt_baseline=prebuilt_bundle,
                        transmission_cfg=build_transmission_config_from_state(),
                        progress_callback=status_box.write,
                        stdout_buffer=buf,
                    )

                    st.session_state["active_run_dir"] = str(run_result.out_dir)
                    st.session_state["last_run_stdout"] = run_result.stdout_log
                    status_box.write("Unified run complete — Master Scorecard, charts, and downloads loaded into Tab 6.")
                    status_box.update(label=f"{active_mode} complete", state="complete", expanded=False)

                    if run_result.overall_pass:
                        st.toast("Workflow complete — open Results & exports for deliverables.", icon=":material/check_circle:")
                        st.success(
                            "Workflow converged and passed all active Module A / Module B verification gates. Open Results & exports for the Master Scorecard and downloads.",
                            icon=":material/check_circle:",
                        )
                    else:
                        st.toast("Workflow finished — open Results & exports to inspect gates.", icon=":material/warning:")
                        st.warning(
                            "Workflow finished with one or more verification gates requiring review. Open Results & exports to inspect diagnostics."
                        )

                except network_remediator.CalibrationConvergenceError as exc:
                    st.session_state["last_run_stdout"] = buf.getvalue()
                    st.session_state["last_run_error"] = f"Calibration Convergence Failure:\n{exc}"
                    st.session_state["last_run_diagnostics"] = exc.diagnostics
                    status_box.update(label="PRV calibration failed to converge", state="error", expanded=True)
                    st.error(str(exc), title="PRV calibration convergence failure")
                    if exc.diagnostics:
                        st.json(exc.diagnostics)

                except ValueError as exc:
                    st.session_state["last_run_stdout"] = buf.getvalue()
                    st.session_state["last_run_error"] = str(exc)
                    status_box.update(label="Validation or engineering gate halted", state="error", expanded=True)
                    st.error(str(exc), title="Validation / engineering gate error")

                except Exception as exc:
                    st.session_state["last_run_stdout"] = buf.getvalue()
                    st.session_state["last_run_error"] = f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}"
                    status_box.update(label="Workflow execution error", state="error", expanded=True)
                    st.error(f"Unexpected error ({type(exc).__name__}): {exc}")
                    with st.expander("Traceback & console log"):
                        st.code(st.session_state["last_run_error"])

    if st.session_state.get("last_run_stdout"):
        with st.expander("Last run engine console log", expanded=False):
            st.code(st.session_state["last_run_stdout"], language="text")
