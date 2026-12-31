"""Tab 3 renderer — Source inflow, pump/transmission, balancing tank, pipe catalog & 6-step siting."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
import streamlit as st

import data_acquisition
import hydraulics_sizing
from services import _extract_dem_points_and_bbox
from state import (
    LiveWorkspaceSnapshot,
    _sync_auto_tank_from_tab3,
    _sync_tank_xy_from_tab3,
    build_config_from_state,
    data_editor_has_edits,
    select_optimal_tank_site_from_siting,
    validate_manual_tank_coordinates,
)
from viz import render_interactive_terrain_picker


def render_tab3_tank_catalog(
    live_state: Dict[str, Any],
    q_avg_lps: float,
    q_h_max_lps: float,
    q_h_min_lps: float,
    snapshot: Optional[LiveWorkspaceSnapshot] = None,
) -> None:
    st.header("Source, storage tank & pipe catalog", icon=":material/water_damage:", anchor=False)

    # Pre-evaluate 6-Step Reservoir Elevation Window & Optimal Tank Site Auto-Selection
    dem_cand_pts, utm_domain_bbox = _extract_dem_points_and_bbox(
        model=live_state.get("model"),
        dem_path_str=st.session_state.get("gis_dem_path") or "",
        auto_acq_result=st.session_state.get("auto_acq_result"),
    )
    has_live_juncs = bool(live_state.get("model") and live_state["model"].get("junctions"))
    h_min_pre = float(st.session_state["tank_h_min"])
    h_max_pre = float(st.session_state["tank_h_max"])
    t3_sigma_override = (
        float(st.session_state["dem_sigma_override_m"])
        if st.session_state.get("dem_sigma_override_enabled")
        else None
    )
    siting_res = hydraulics_sizing.evaluate_reservoir_siting(
        model=live_state.get("model"),
        candidate_dem_points=dem_cand_pts,
        h_min_service_m=float(st.session_state["crit_p_min"]),
        h_max_service_m=float(st.session_state["crit_p_max"]),
        tank_h_min_m=h_min_pre,
        tank_h_max_m=h_max_pre,
        delta_hf_max_m=float(st.session_state["siting_dhf_max"]),
        tank_z_min_m=float(st.session_state["tank_z_min"]),
        dem_vertical_uncertainty_m=t3_sigma_override,
        data_provenance=st.session_state.get("data_provenance"),
        preview_z_bounds=(
            float(st.session_state["siting_preview_zmin"]),
            float(st.session_state["siting_preview_zmax"]),
        ),
    )

    optimal_tank_site = select_optimal_tank_site_from_siting(siting_res, model=live_state.get("model"))
    if st.session_state.get("auto_select_tank_site", True) and optimal_tank_site is not None:
        opt_sig = (
            f"{optimal_tank_site['node_id']}:{optimal_tank_site['x']:.3f}:"
            f"{optimal_tank_site['y']:.3f}:{optimal_tank_site['elev_m']:.3f}"
        )
        coords_differ = (
            abs(float(st.session_state["gis_tank_x"]) - optimal_tank_site["x"]) > 1e-2
            or abs(float(st.session_state["gis_tank_y"]) - optimal_tank_site["y"]) > 1e-2
            or abs(float(st.session_state["tab3_tank_x"]) - optimal_tank_site["x"]) > 1e-2
            or abs(float(st.session_state["tab3_tank_y"]) - optimal_tank_site["y"]) > 1e-2
            or abs(float(st.session_state["tank_z_min"]) - optimal_tank_site["elev_m"]) > 1e-2
        )
        if coords_differ or st.session_state.get("auto_tank_applied_sig") != opt_sig:
            prov_copy = dict(st.session_state["data_provenance"])
            prov_copy["tank_site"] = {
                "source": "Auto_Siting_Advisor_DEM",
                "node_id": optimal_tank_site["node_id"],
                "x": optimal_tank_site["x"],
                "y": optimal_tank_site["y"],
                "z_min_m": optimal_tank_site["elev_m"],
                "selection_basis": optimal_tank_site["selection_basis"],
                "timestamp_utc": data_acquisition._utc_now_iso(),
            }
            upd_opt: Dict[str, Any] = {
                "gis_tank_x": float(optimal_tank_site["x"]),
                "gis_tank_y": float(optimal_tank_site["y"]),
                "tab3_tank_x": float(optimal_tank_site["x"]),
                "tab3_tank_y": float(optimal_tank_site["y"]),
                "tank_z_min": float(optimal_tank_site["elev_m"]),
                "gis_tank_z_from_dem": False,
                "auto_tank_applied_sig": opt_sig,
                "auto_tank_selection": optimal_tank_site,
                "data_provenance": prov_copy,
            }
            # Keep steady Peak/Min boundary heads physically inside [z_min + h_min, z_min + h_max] if shifted
            cur_hmin_hd = float(st.session_state["tank_h_min_head"])
            cur_hmax_hd = float(st.session_state["tank_h_max_head"])
            clamped_lo, clamped_hi = hydraulics_sizing.clamp_steady_tank_heads(
                float(optimal_tank_site["elev_m"]),
                h_min_pre,
                h_max_pre,
                cur_hmin_hd,
                cur_hmax_hd,
            )
            if clamped_lo != cur_hmin_hd or clamped_hi != cur_hmax_hd:
                upd_opt["tank_h_min_head"] = clamped_lo
                upd_opt["tank_h_max_head"] = clamped_hi
            st.session_state["_pending_state_updates"] = upd_opt
            st.rerun()

    scol1, scol2 = st.columns([1.05, 1.0], gap="large")

    with scol1:
        st.subheader("Upstream source inflow & transmission", anchor=False)
        st.number_input(
            "Explicit source inflow Q_g (L/s — 0.0 for batch/intermittent or measured yield > 0) *",
            min_value=0.0,
            step=0.5,
            format="%.4f",
            key="spring_inflow_val",
            help="Zero-assumption guard: Q_g is never silently derived from Q_avg. Enter 0.0 for batch/intermittent supply or a measured continuous yield > 0.",
        )
        st.text_input(
            "Source yield provenance *",
            key="source_yield_basis",
            placeholder="e.g., measured_spring_gauge, treatment_plant_telemetry, batch_intermittent_zero_inflow",
            help="Stored in source_and_storage.source_yield_basis.",
        )
        effective_q_in = float(st.session_state["spring_inflow_val"])
        if not str(st.session_state.get("source_yield_basis") or "").strip():
            st.error("Zero-assumption guard: `source_yield_basis` provenance string cannot be blank.")
        elif effective_q_in == 0.0:
            st.warning("Explicit `spring_inflow_lps: 0.0` L/s (batch / intermittent supply — tank drawdown only).")
        else:
            st.caption(f":material/check_circle: Explicit `spring_inflow_lps: {effective_q_in:.4f}` L/s (`{st.session_state['source_yield_basis']}`).")

        if effective_q_in > 0.0 and q_avg_lps > 0.0:
            rel_diff = (effective_q_in - q_avg_lps) / q_avg_lps
            if abs(rel_diff) > 0.01:
                st.warning(
                    f"Configured `Q_g = {effective_q_in:.4f} L/s` differs from Tab 2 `Q_avg = {q_avg_lps:.4f} L/s` "
                    f"by **{rel_diff * 100.0:+.1f}%**. Unless you entered a measured spring/aqueduct yield, "
                    "sync `Q_g = Q_avg` for closed 24-hour balancing.",
                    title="Source inflow Q_g differs from Tab 2 Q_avg",
                    icon=":material/warning:",
                )
                if st.button(
                    f"Set Q_g = Q_avg ({q_avg_lps:.4f} L/s)",
                    icon=":material/balance:",
                    key="btn_sync_qg_to_qavg",
                    width="content",
                ):
                    st.session_state["_pending_state_updates"] = {
                        "spring_inflow_val": round(q_avg_lps, 4),
                        "source_yield_basis": "design_continuous_inflow_equal_Qavg",
                    }
                    st.rerun()

        with st.expander("Transmission head, pump efficiency & EPS reservoir options", icon=":material/tune:", expanded=False):
            st.checkbox("Convert primary reservoir to balancing tank during 24h EPS", key="eps_convert_tank", help="Configures source_and_storage.eps_convert_reservoir_to_tank.")
            tr1, tr2 = st.columns(2)
            with tr1:
                st.checkbox("Explicit upstream source head H_source override", key="source_head_override")
                if st.session_state["source_head_override"]:
                    st.number_input("Source head H_source (m a.s.l.)", step=1.0, format="%.2f", key="source_head_val")
            with tr2:
                st.number_input("Pump efficiency eta (0 < eta <= 1)", min_value=0.05, max_value=1.0, step=0.05, format="%.2f", key="pump_efficiency")

        with st.container(border=True):
            st.checkbox(
                "Enable two-tank supply chain (Spring Tank -> Adduction Pipe -> Head Tank)",
                key="two_tank_enabled",
                help="Models the upstream Spring Collection Tank, terrain-aligned Transmission Adduction Pipeline (sized for Q_g with gravity vs. pumped verification), and downstream Municipal Head Tank separately.",
            )
            with st.expander("Two-tank adduction pipeline & spring tank settings", icon=":material/route:", expanded=bool(st.session_state.get("two_tank_enabled", False))):
                if st.session_state.get("two_tank_enabled", False):
                    tt_id1, tt_id2, tt_id3 = st.columns(3)
                    with tt_id1:
                        st.text_input("Spring Tank ID", key="two_tank_spring_id")
                    with tt_id2:
                        st.text_input("Adduction Pipe ID", key="two_tank_pipe_id")
                    with tt_id3:
                        st.text_input("Head Tank ID", key="two_tank_head_id")

                    tt_c1, tt_c2, tt_c3 = st.columns(3)
                    with tt_c1:
                        st.number_input("Spring Easting X (m)", step=10.0, format="%.2f", key="two_tank_spring_x")
                    with tt_c2:
                        st.number_input("Spring Northing Y (m)", step=10.0, format="%.2f", key="two_tank_spring_y")
                    with tt_c3:
                        st.number_input("Spring DEM z_spring (m a.s.l.)", step=1.0, format="%.2f", key="two_tank_spring_elev")

                    tt_p1, tt_p2, tt_p3 = st.columns(3)
                    with tt_p1:
                        st.number_input("Spring depth h_sp (m)", min_value=0.0, step=0.1, format="%.2f", key="two_tank_spring_depth")
                    with tt_p2:
                        st.number_input("Target adduction v (m/s)", min_value=0.2, max_value=2.5, step=0.05, format="%.2f", key="two_tank_v_target")
                    with tt_p3:
                        st.number_input("Adduction minor K", min_value=0.0, step=0.5, format="%.1f", key="two_tank_minor_k")

                    active_dem_for_sp = (
                        st.session_state.get("auto_geotiff_override_path")
                        or st.session_state.get("gis_dem_path")
                        or ""
                    )
                    if active_dem_for_sp and Path(active_dem_for_sp).exists():
                        if st.button(
                            "Sample spring ground elevation from active DEM",
                            icon=":material/terrain:",
                            key="btn_sample_spring_dem",
                        ):
                            try:
                                sx_q = float(st.session_state["two_tank_spring_x"])
                                sy_q = float(st.session_state["two_tank_spring_y"])
                                crs_q = str(st.session_state.get("proj_crs_epsg") or "EPSG:32633")
                                epsg_num = int(str(crs_q).upper().replace("EPSG:", "").strip())
                                if str(active_dem_for_sp).lower().endswith((".tif", ".tiff")):
                                    res_s = data_acquisition.sample_geotiff_with_crs_and_fallback(
                                        Path(active_dem_for_sp),
                                        {"SPRING": (sx_q, sy_q)},
                                        target_epsg=crs_q,
                                        fallback_api_dataset=None,
                                    )
                                    z_sp_val = float(res_s["elevations"]["SPRING"])
                                else:
                                    z_map_s, _ = hydraulics_sizing.sample_dem_elevations(
                                        active_dem_for_sp,
                                        {"SPRING": (sx_q, sy_q)},
                                        epsg_code=epsg_num,
                                    )
                                    z_sp_val = float(z_map_s["SPRING"])
                                st.session_state["_pending_state_updates"] = {
                                    "two_tank_spring_elev": round(z_sp_val, 2)
                                }
                                st.rerun()
                            except Exception as exc_sp:
                                st.error(f"Could not sample spring elevation from DEM: {exc_sp}")

                    try:
                        if snapshot is not None and not st.session_state.get("_wds_cfg_dirty_this_rerun", False):
                            cfg_tt_prev = snapshot.wds_cfg
                        else:
                            cfg_tt_prev, _ = build_config_from_state()
                        add_prev = hydraulics_sizing.size_adduction_pipeline(
                            cfg=cfg_tt_prev,
                            starter_model=live_state.get("model"),
                            q_in_lps=effective_q_in,
                        )
                        if add_prev.get("enabled"):
                            tm1, tm2, tm3, tm4 = st.columns(4)
                            tm1.metric(
                                "Adduction L_add",
                                f"{add_prev['adduction_length_m']:.1f} m",
                                f"H_sp={add_prev['spring_head_m']:.2f} m",
                                border=True,
                                height="stretch",
                            )
                            tm2.metric(
                                f"{add_prev['adduction_pipe_id']}",
                                f"DN{int(add_prev['dn_mm'])}",
                                f"Di={add_prev['di_mm']:.1f} mm | v={add_prev['v_di_mps']:.2f} m/s",
                                border=True,
                                height="stretch",
                            )
                            tm3.metric(
                                "Headloss (Clean/Aged)",
                                f"{add_prev['dh_total_clean_m']:.2f} / {add_prev['dh_total_aged_m']:.2f} m",
                                f"{add_prev['headloss_formula']} + K={add_prev['minor_loss_k']:.1f}",
                                border=True,
                                height="stretch",
                            )
                            if add_prev["gravity_adduction_feasible"]:
                                tm4.metric(
                                    "Adduction Mode",
                                    "GRAVITY",
                                    f"Margin +{add_prev['gravity_head_margin_clean_m']:.2f} m",
                                    border=True,
                                    height="stretch",
                                )
                            else:
                                tm4.metric(
                                    "Adduction Mode",
                                    "PUMPED",
                                    f"H_p={add_prev['pump_head_m']:.2f} m ({add_prev['pump_power_kw']:.2f} kW)",
                                    border=True,
                                    height="stretch",
                                )
                    except Exception as exc_tt:
                        st.warning(f"Two-tank adduction preview incomplete: {exc_tt}")
                else:
                    st.caption("Check the toggle above to configure an upstream spring collection tank and adduction pipeline.")

        st.subheader("Balancing storage tank siting & depth", anchor=False)

        # Auto-Select Optimal High-Ground Tank Site Toggle + 1-Click Candidate Hill Selector
        st.checkbox(
            "Auto-select optimal high-ground tank site from Reservoir Siting Advisor",
            key="auto_select_tank_site",
            on_change=_sync_auto_tank_from_tab3,
            help=(
                "Synced with Project & GIS setup. Selects the highest-scoring feasible node inside [H_w,max,req, H_w,max,allow] "
                "(or highest Zone-1 perimeter node on steep terrain requiring PRVs) and logs provenance 'Auto_Siting_Advisor_DEM'."
            ),
        )
        if st.session_state["auto_select_tank_site"]:
            if optimal_tank_site is not None:
                basis_lbl = (
                    "Optimal single-zone window site"
                    if optimal_tank_site["selection_basis"] == "feasible_elevation_window_optimal"
                    else "Steep terrain — Zone-1 perimeter high point (PRVs required)"
                )
                st.success(
                    f"**Auto-Selected Tank Site:** `{optimal_tank_site['node_id']}` | "
                    f"UTM `({optimal_tank_site['x']:.2f}, {optimal_tank_site['y']:.2f})` m | "
                    f"DEM $z_{{\\min}}$ = **{optimal_tank_site['elev_m']:.2f} m a.s.l.** | "
                    f"`provenance: \"{optimal_tank_site['provenance']}\"` ({basis_lbl})",
                    icon=":material/my_location:",
                )
            else:
                st.caption("Auto-selection armed — load a GIS/OSM network and DEM to select the optimal high-ground tank site.")

        # 1-Click Candidate Tank Site Override when feasible high-ground nodes exist inside [H_w,max,req, H_w,max,allow]
        feasible_cands = [
            c for c in ((siting_res or {}).get("candidate_nodes") or [])
            if c.get("x") is not None and c.get("y") is not None
        ] if (siting_res and siting_res.get("single_zone_feasible")) else []
        if feasible_cands:
            cand_map_t3 = {
                f"{c['node_id']} — z={c['elev_m']:.2f} m (X={c['x']:.1f}, Y={c['y']:.1f})": c
                for c in feasible_cands
            }
            with st.container(border=True):
                st.caption(
                    f"Siting Advisor found **{len(feasible_cands)} feasible candidate hill node(s)** inside "
                    f"[{siting_res['h_w_max_req_m']:.2f}, {siting_res['h_w_max_allow_m']:.2f}] m:"
                )
                cf1, cf2 = st.columns([1.45, 0.85], vertical_alignment="bottom")
                with cf1:
                    sel_hill_lbl = st.selectbox(
                        "Select candidate hill node",
                        options=list(cand_map_t3.keys()),
                        key="tab3_candidate_hill_select",
                    )
                with cf2:
                    if st.button(
                        "Use selected candidate site",
                        icon=":material/location_on:",
                        key="btn_use_selected_candidate_site",
                        type="primary",
                        width="stretch",
                    ):
                        chosen_hill = cand_map_t3[sel_hill_lbl]
                        prov_copy = dict(st.session_state["data_provenance"])
                        prov_copy["tank_site"] = {
                            "source": "Selected_Candidate_Siting_Advisor",
                            "node_id": chosen_hill["node_id"],
                            "x": float(chosen_hill["x"]),
                            "y": float(chosen_hill["y"]),
                            "z_min_m": float(chosen_hill["elev_m"]),
                            "timestamp_utc": data_acquisition._utc_now_iso(),
                        }
                        upd_hill: Dict[str, Any] = {
                            "auto_select_tank_site": False,
                            "gis_tank_x": float(chosen_hill["x"]),
                            "gis_tank_y": float(chosen_hill["y"]),
                            "tab3_tank_x": float(chosen_hill["x"]),
                            "tab3_tank_y": float(chosen_hill["y"]),
                            "tank_z_min": float(chosen_hill["elev_m"]),
                            "gis_tank_z_from_dem": False,
                            "data_provenance": prov_copy,
                        }
                        hill_lo, hill_hi = hydraulics_sizing.clamp_steady_tank_heads(
                            float(chosen_hill["elev_m"]),
                            h_min_pre,
                            h_max_pre,
                            float(st.session_state["tank_h_min_head"]),
                            float(st.session_state["tank_h_max_head"]),
                        )
                        if hill_lo != float(st.session_state["tank_h_min_head"]) or hill_hi != float(st.session_state["tank_h_max_head"]):
                            upd_hill["tank_h_min_head"] = hill_lo
                            upd_hill["tank_h_max_head"] = hill_hi
                        st.session_state["_pending_state_updates"] = upd_hill
                        st.rerun()

        tank_xy_locked = bool(st.session_state["auto_select_tank_site"]) and (optimal_tank_site is not None)
        tx_col1, tx_col2 = st.columns(2)
        with tx_col1:
            st.number_input(
                "Tank Easting X (m)",
                step=10.0,
                format="%.2f",
                key="tab3_tank_x",
                on_change=_sync_tank_xy_from_tab3,
                disabled=tank_xy_locked,
                help="Populated automatically when Auto-select is checked; uncheck above to enter custom projected UTM Easting manually.",
            )
        with tx_col2:
            st.number_input(
                "Tank Northing Y (m)",
                step=10.0,
                format="%.2f",
                key="tab3_tank_y",
                on_change=_sync_tank_xy_from_tab3,
                disabled=tank_xy_locked,
                help="Populated automatically when Auto-select is checked; uncheck above to enter custom projected UTM Northing manually.",
            )
        if not st.session_state["auto_select_tank_site"]:
            manual_tank_check = validate_manual_tank_coordinates(
                st.session_state["gis_tank_x"],
                st.session_state["gis_tank_y"],
                model=live_state.get("model"),
                dem_path_str=st.session_state.get("gis_dem_path") or "",
                auto_acq_result=st.session_state.get("auto_acq_result"),
            )
            if not manual_tank_check["valid"]:
                st.error(manual_tank_check["error"], title="Manual tank site coordinate validation", icon=":material/error:")
            elif manual_tank_check["bbox"] is not None:
                st.caption("Manual UTM coordinates validated inside the active network/DEM bounding box.")

        tc1, tc2, tc3 = st.columns(3)
        with tc1:
            st.number_input("Invert elevation z_min (m a.s.l.)", step=1.0, format="%.2f", key="tank_z_min")
        with tc2:
            st.number_input("Dead floor h_min (m, >= 0)", min_value=0.0, step=0.1, format="%.2f", key="tank_h_min")
        with tc3:
            st.number_input("Max operating h_max (m, > h_min)", min_value=0.05, step=0.1, format="%.2f", key="tank_h_max")

        il1, il2 = st.columns([0.9, 1.1])
        with il1:
            st.number_input(
                "Explicit initial level h_0 (m) *",
                min_value=0.0,
                step=0.1,
                format="%.3f",
                key="tank_init_val",
                help="Zero-assumption guard: initial operating level h_0 in [h_min, h_max] is never silently defaulted to the midpoint.",
            )
        with il2:
            st.text_input(
                "Initial level provenance *",
                key="initial_level_basis",
                placeholder="e.g., operational_midnight_setpoint, scada_start_of_day",
                help="Stored in source_and_storage.initial_level_basis.",
            )
        if not str(st.session_state.get("initial_level_basis") or "").strip():
            st.error("Zero-assumption guard: `initial_level_basis` provenance string cannot be blank.")

        with st.expander("Structural plan geometry & steady boundary heads", icon=":material/architecture:", expanded=False):
            hc1, hc2 = st.columns(2)
            with hc1:
                st.number_input("Steady peak head H_min (m a.s.l.)", step=0.5, format="%.2f", key="tank_h_min_head")
            with hc2:
                st.number_input("Steady min head H_max (m a.s.l.)", step=0.5, format="%.2f", key="tank_h_max_head")

            tg1, tg2, tg3 = st.columns(3)
            with tg1:
                st.selectbox("Tank shape", options=["circular", "rectangular"], key="tank_geom_shape")
            with tg2:
                st.number_input("Compartments n", min_value=1, max_value=12, step=1, key="tank_geom_compartments")
            with tg3:
                if st.session_state["tank_geom_shape"] == "rectangular":
                    st.selectbox("Aspect ratio mode", options=["optimal_wall", "explicit"], key="tank_geom_ar_mode")
                else:
                    st.caption("Circular diameters computed automatically.")
            if st.session_state["tank_geom_shape"] == "rectangular" and st.session_state["tank_geom_ar_mode"] == "explicit":
                st.number_input("Explicit length-to-width ratio (L / l)", min_value=0.1, step=0.1, format="%.2f", key="tank_geom_lw_ratio")

        h_min_v = float(st.session_state["tank_h_min"])
        h_max_v = float(st.session_state["tank_h_max"])
        h_usable_v = h_max_v - h_min_v

        with st.expander("Firefighting & emergency outage reserves", icon=":material/local_fire_department:", expanded=False):
            ff_m1, ff_m2 = st.columns([1.0, 1.4], vertical_alignment="center")
            with ff_m1:
                st.selectbox(
                    "Firefighting sizing formula",
                    options=["fixed", "conti"],
                    format_func=lambda m: "Formula di Conti: 6·√(P/1000)" if m == "conti" else "Fixed hydrant flow",
                    key="ff_mode",
                )
            with ff_m2:
                p_tot_ff = float(st.session_state.get("demo_population", 9742)) + (
                    0.0 if st.session_state.get("demo_no_floating", True) else float(st.session_state.get("demo_floating_pop", 0))
                )
                q_conti_prev = hydraulics_sizing.compute_conti_fire_flow_lps(p_tot_ff)
                st.caption(f"Formula di Conti reference for P={p_tot_ff:,.0f}: **Q_f = {q_conti_prev:.2f} L/s**")
            fc1, fc2, fc3, fc4 = st.columns(4)
            with fc1:
                st.number_input("Hydrants n_f", min_value=0, step=1, key="ff_n_hydrants")
            with fc2:
                st.number_input("Flow Q_f (L/s)", min_value=0.0, step=1.0, format="%.1f", key="ff_flow_lps")
            with fc3:
                st.number_input("Fire dur. t_f (h)", min_value=0.0, step=0.5, format="%.1f", key="ff_duration_h")
            with fc4:
                st.number_input("Reserve t_r (h)", min_value=0.0, step=1.0, format="%.1f", key="emergency_reserve_h")
            st.checkbox("Q_f is combined total hydrant flow (do not multiply by n_f)", key="ff_combined_flow", help="Sets source_and_storage.firefighting.combined_flow.")

        st.subheader("Live usable-depth tank preview", anchor=False)
        if h_usable_v <= 0:
            st.error(f"Invalid tank levels: h_max ({h_max_v:.2f} m) must be strictly greater than h_min ({h_min_v:.2f} m).")
        elif float(st.session_state["tank_h_min_head"]) > float(st.session_state["tank_h_max_head"]):
            st.error("Steady peak head H_min must be <= steady min head H_max.")
        else:
            pat_vals = [float(v) if pd.notna(v) else 0.0 for v in st.session_state["pattern_df"]["Multiplier"].tolist()]
            m_live = live_state.get("model") or {}
            n_srcs_prev = len(m_live.get("reservoirs") or {}) + len(m_live.get("tanks") or {})
            h0_v = float(st.session_state["tank_init_val"])
            mb = hydraulics_sizing.compute_tank_storage_mass_balance(
                pattern_24h=pat_vals,
                q_avg_lps=q_avg_lps,
                q_in_lps=effective_q_in,
                h_min_m=h_min_v,
                h_max_m=h_max_v,
                firefighting={
                    "mode": str(st.session_state.get("ff_mode", "fixed")),
                    "n_hydrants": int(st.session_state["ff_n_hydrants"]),
                    "flow_per_hydrant_lps": float(st.session_state["ff_flow_lps"]),
                    "combined_flow": bool(st.session_state["ff_combined_flow"]),
                    "duration_hours": float(st.session_state["ff_duration_h"]),
                },
                emergency_reserve_hours=float(st.session_state["emergency_reserve_h"]),
                tank_geometry_cfg={
                    "shape": st.session_state["tank_geom_shape"],
                    "compartments": int(st.session_state["tank_geom_compartments"]),
                    "aspect_ratio_mode": st.session_state["tank_geom_ar_mode"],
                    "length_to_width_ratio": float(st.session_state["tank_geom_lw_ratio"]),
                },
                n_sources=max(n_srcs_prev, 1),
                tank_init_level_m=h0_v,
                allow_zero_area=True,
            )
            v_bal = mb["v_bal_m3"]
            v_f = mb["v_f_m3"]
            v_r = mb["v_r_m3"]
            v_tot = mb["v_tot_m3"]
            geom_prev = mb["tank_geometry"]
            dead_vol = mb["dead_storage_m3"]
            swing_m = mb["eps_swing_m"]

            tk1, tk2, tk3, tk4 = st.columns(4)
            tk1.metric("Usable depth", f"{h_usable_v:.2f} m", f"[{h_min_v:.2f}, {h_max_v:.2f}] m", border=True, height="stretch")
            tk2.metric("Active V_tot", f"{v_tot:,.1f} m³", f"Bal {v_bal:.0f} | Fire {v_f:.0f} | Res {v_r:.0f}", border=True, height="stretch")
            if geom_prev["shape"] == "rectangular":
                tk3.metric(
                    f"Rect. plan (n={geom_prev['compartments']})",
                    f"{geom_prev['width_l_m']:.2f} × {geom_prev['length_L_m']:.2f} m",
                    f"L/l={geom_prev['length_to_width_ratio']:.2f} | Eq D={geom_prev['equivalent_diam_m']:.2f} m",
                    border=True,
                    height="stretch",
                )
            else:
                tk3.metric(
                    f"Circular D (n={geom_prev['compartments']})",
                    f"{geom_prev['equivalent_diam_m']:.2f} m",
                    f"Dead [0,h_min]: {dead_vol:,.1f} m³",
                    border=True,
                    height="stretch",
                )
            tk4.metric("24h EPS swing", f"{swing_m:.3f} m", f"Limit <= {h_usable_v:.2f} m", border=True, height="stretch")

            # Twort 6th ed. storage duration & Becciu Cap. 5 appurtenances preview
            add_hours = (v_tot / (max(q_avg_lps, 1e-6) * 3.6)) if q_avg_lps > 0 else 0.0
            twort_ok = 18.0 <= add_hours <= 24.0
            with st.container(horizontal=True):
                st.badge(
                    f"Twort storage: {add_hours:.1f} h ADD (target 18–24 h)",
                    icon=":material/schedule:",
                    color="green" if twort_ok else ("blue" if add_hours >= 12.0 else "orange"),
                )
                n_comp = max(int(geom_prev.get("compartments", 2)), 1)
                comp_area = max(float(mb["gross_tank_vol_m3"]) / max(h_max_v * n_comp, 0.1), 1.0)
                appurt = hydraulics_sizing.size_reservoir_appurtenances(
                    compartment_area_m2=comp_area,
                    h_max_m=h_max_v,
                    q_in_lps=max(effective_q_in, 1.0),
                    compartments=n_comp,
                    q_h_max_lps=max(q_h_max_lps, 1.0),
                )
                st.badge(
                    f"Appurtenances: Drain DN{appurt['drain_dn_mm']} · Ov DN{appurt['overflow_dn_mm']} (valveless)",
                    icon=":material/plumbing:",
                    color="blue",
                )
                if appurt.get("chlorination_contact_min") is not None:
                    st.badge(
                        f"Becciu contact: {appurt['chlorination_contact_min']:.0f} min (≥20 min)",
                        icon=":material/science:",
                        color="green" if appurt.get("chlorination_contact_pass") else "orange",
                    )

            if mb["swing_exceeds_usable"]:
                st.error(f"24h EPS balancing swing ({swing_m:.3f} m) exceeds usable depth h_usable ({h_usable_v:.3f} m).")
            else:
                feas_lo = mb["feasible_init_low"]
                feas_hi = mb["feasible_init_high"]
                if not mb["init_level_in_bounds"]:
                    st.error(f"Initial level h_0 ({h0_v:.3f} m) must lie inside [h_min={h_min_v:.2f}, h_max={h_max_v:.2f}] m.")
                elif not mb["init_level_in_feasible_window"]:
                    st.warning(
                        f"Initial level h_0 ({h0_v:.3f} m) falls outside 24h non-emptying/non-overflow window "
                        f"[{feas_lo:.3f}, {feas_hi:.3f}] m."
                    )

    with scol2:
        st.subheader("Head-loss law & commercial pipe catalog", anchor=False)
        pc1, pc2 = st.columns(2)
        with pc1:
            st.selectbox("Head-loss formula", options=["H-W", "D-W"], key="pipe_headloss")
            st.number_input("Baseline roughness (C or eps mm)", min_value=0.001, step=5.0, format="%.3f", key="pipe_base_rough")
        with pc2:
            st.number_input("Design velocity v_design (m/s)", min_value=0.05, step=0.05, format="%.2f", key="pipe_v_design")
            st.number_input("Remediated roughness (C or eps mm)", min_value=0.001, step=5.0, format="%.3f", key="pipe_rem_rough")

        with st.expander("Sizing basis, aging & minor loss parameters", icon=":material/tune:", expanded=False):
            pa1, pa2, pa3 = st.columns(3)
            with pa1:
                st.selectbox(
                    "Sizing basis",
                    options=["internal_bore", "nominal_bore"],
                    key="pipe_sizing_basis",
                    help="internal_bore matches D_calc against physical bore Di = De - 2s; nominal_bore matches against DN.",
                )
            with pa2:
                st.number_input("Rough-pipe aging eps (mm)", min_value=0.001, step=0.1, format="%.3f", key="pipe_aging_eps")
            with pa3:
                st.number_input("Feed main minor loss sum K", min_value=0.0, step=0.5, format="%.2f", key="pipe_minor_k", help="Stored in pipes.minor_loss_k.")

        st.markdown("**Editable commercial pipe catalog**")
        st.caption(
            "Evaluated live across velocity, nighttime self-cleansing, pressure class PN, and aged head loss."
        )
        edited_cat_df = st.data_editor(
            st.session_state["catalog_df"],
            width="stretch",
            num_rows="dynamic",
            hide_index=True,
            alt="Editable commercial pipe catalog with nominal diameter, external diameter, wall thickness, nominal pressure rating PN, roughness, and material",
            column_config={
                "dn": st.column_config.NumberColumn("DN (mm)", min_value=1.0, step=10.0, format="%.1f"),
                "de_mm": st.column_config.NumberColumn("De (mm)", min_value=1.0, step=1.0, format="%.1f"),
                "s_mm": st.column_config.NumberColumn("Wall s (mm)", min_value=0.0, step=0.1, format="%.2f"),
                "pn_bar": st.column_config.NumberColumn("PN (bar, opt.)", min_value=1.0, step=2.0, format="%.1f"),
                "roughness": st.column_config.NumberColumn("Roughness", min_value=0.001, step=5.0, format="%.2f"),
                "material": st.column_config.TextColumn("Material"),
            },
            key="catalog_editor_widget",
        )
        st.session_state["catalog_df"] = edited_cat_df
        if data_editor_has_edits("catalog_editor_widget"):
            st.session_state["_wds_cfg_dirty_this_rerun"] = True

        if snapshot is not None and not st.session_state.get("_wds_cfg_dirty_this_rerun", False):
            cfg_t3 = snapshot.wds_cfg
        else:
            cfg_t3, _ = build_config_from_state()
        try:
            validated_rows = hydraulics_sizing.validate_pipe_catalog(cfg_t3["pipes"]["material_table"])
            cfg_mc_preview = copy.deepcopy(cfg_t3)
            cfg_mc_preview["pipes"]["catalog_overflow_policy"] = "warn"
            mc_prev = hydraulics_sizing.analyze_pipe_catalog_multi_constraint(
                cfg=cfg_mc_preview,
                q_peak_lps=q_h_max_lps,
                pipe_length_m=100.0,
                pipe_id="P_FEED_PREVIEW",
                q_min_lps=q_h_min_lps,
                static_max_pressure_m=float(st.session_state["crit_p_max"]),
            )
            di_preview_df = pd.DataFrame([
                {
                    "DN (mm)": e["dn"],
                    "Di (mm)": e["di_mm"],
                    "PN (bar)": e["pn_bar"],
                    "PN Rating (m)": e["pn_rating_m"],
                    "Peak v(Di) m/s": e["v_di_mps"],
                    "Min v(Di) m/s": e["v_min_mps"],
                    "Self-Cleansing": "PASS" if e["self_cleansing_pass"] else "FLUSH",
                    "PN Check": e["pn_status"],
                    "Aged dh/100m (m)": e["dh_p1_rough_m"],
                    "Material": e["material"],
                }
                for e in mc_prev["candidate_evaluations"]
            ])
            st.caption(f":material/check_circle: Pipe catalog valid ({len(validated_rows)} sizes; all Di = De - 2s > 0).")
            if mc_prev["feasible"]:
                sel_mc = mc_prev["selected"]
                st.caption(
                    f"Feed pipe preview (D_calc = {mc_prev['d_calc_mm']:.2f} mm, {mc_prev['sizing_basis']}): "
                    f"**DN{sel_mc['dn']:g}** (Di = {sel_mc['di_mm']:.2f} mm, v_peak = {sel_mc['v_di_mps']} m/s, "
                    f"v_min = {sel_mc['v_min_mps']} m/s, PN = {sel_mc['pn_status']}, {sel_mc['material']})."
                )
                if mc_prev["flushing_advisory"]:
                    st.warning(
                        f"Nighttime self-cleansing advisory: v_min ({sel_mc['v_min_mps']} m/s) < u_sc ({st.session_state['crit_u_sc']} m/s); schedule blow-off flushing."
                    )
            else:
                st.warning(
                    f"Multi-constraint catalog bottleneck(s): `{', '.join(mc_prev['bottlenecks'])}` — {mc_prev['overflow_msg']}",
                    title="Catalog infeasibility preview",
                )
            with st.expander("View live multi-constraint catalog evaluation table", icon=":material/table_chart:", expanded=False):
                st.dataframe(
                    di_preview_df,
                    width="stretch",
                    hide_index=True,
                    alt="Multi-constraint commercial pipe catalog evaluation showing internal bore, nominal pressure rating, peak and minimum velocities, self-cleansing status, and aged head loss per 100 meters",
                )
        except Exception as exc:
            st.error(str(exc), title="Pipe catalog validation error", icon=":material/error:")

        with st.expander("Manual pipe upgrades JSON", icon=":material/code:", expanded=False):
            st.text_area("JSON mapping { \"pipe_id\": dn_mm }", key="pipe_upgrades_json", height=90, help="Stored in pipes.pipe_upgrades.")

    # ---- 6-Step Reservoir Elevation Window & Map Siting Advisor ----
    with st.container(border=True):
        st.subheader("6-step reservoir elevation window & siting advisor", anchor=False)
        if siting_res is not None:
            sk1, sk2, sk3, sk4, sk5 = st.columns(5)
            sk1.metric("Terrain z_min / z_max", f"{siting_res['z_min_m']:.1f} / {siting_res['z_max_m']:.1f} m", f"Relief {siting_res['terrain_relief_m']:.1f} m | sigma={siting_res['dem_vertical_uncertainty_m']:.1f} m", border=True, height="stretch")
            sk2.metric("Max allow H_w,max,allow", f"{siting_res['h_w_max_allow_m']:.2f} m", f"z_min + {siting_res['h_max_service_m']:.1f} - {siting_res['dem_vertical_uncertainty_m']:.1f}", border=True, height="stretch")
            sk3.metric("Min req H_w,min,req", f"{siting_res['h_w_min_req_m']:.2f} m", f"z_max + {siting_res['h_min_service_m']:.1f} + {siting_res['delta_hf_max_m']:.1f} + {siting_res['dem_vertical_uncertainty_m']:.1f}", border=True, height="stretch")
            sk4.metric("Req top H_w,max,req", f"{siting_res['h_w_max_req_m']:.2f} m", f"+ Delta_h={siting_res['delta_h_tank_m']:.2f} m", border=True, height="stretch")
            if siting_res["single_zone_feasible"]:
                sk5.metric("Valid window margin", f"+{siting_res['window_margin_m']:.2f} m", "Single-zone FEASIBLE", border=True, height="stretch")
                st.success(siting_res["recommendation"], title="Single-zone reservoir siting window", icon=":material/check_circle:")
            else:
                sk5.metric("Excess relief deficit", f"{siting_res['excess_relief_deficit_m']:.2f} m", "PRV zoning mandatory", border=True, height="stretch")
                st.warning(siting_res["recommendation"], title="Multi-zone pressure partitioning (PRVs) required", icon=":material/warning:")
        else:
            st.warning("Configure valid usable tank depth (h_max > h_min) and design pressure limits (P_max > P_min) to evaluate the 6-step siting window.")

        with st.expander("Siting friction margin, DEM uncertainty override & interactive siting map", icon=":material/terrain:", expanded=False):
            sw_in1, sw_in2, sw_in3 = st.columns([1.0, 1.0, 1.0])
            with sw_in1:
                st.number_input(
                    "Estimated peak friction head loss Delta_hf,max (m)",
                    min_value=0.0,
                    step=0.5,
                    format="%.2f",
                    key="siting_dhf_max",
                )

            if has_live_juncs:
                with sw_in2:
                    t3_bc_live = int(st.session_state.get("boundary_clipped_node_count", 0))
                    n_juncs_live = len((live_state.get("model") or {}).get("junctions") or {})
                    st.caption(
                        f"Terrain source: live network / DEM ({n_juncs_live} junctions, {t3_bc_live} boundary-clipped). "
                        f"Active sigma_DEM = **{(siting_res or {}).get('dem_vertical_uncertainty_m', 0.0):.2f} m** "
                        f"(`{(siting_res or {}).get('dem_uncertainty_basis', 'none_specified')}`)."
                    )
                with sw_in3:
                    st.checkbox("Override DEM sigma_DEM (m)", key="dem_sigma_override_enabled")
                    if st.session_state["dem_sigma_override_enabled"]:
                        st.number_input(
                            "Explicit sigma_DEM (m)",
                            min_value=0.0,
                            max_value=20.0,
                            step=0.5,
                            format="%.2f",
                            key="dem_sigma_override_m",
                        )
            else:
                with sw_in2:
                    st.number_input("Preview lowest ground elev z_min (m)", step=2.0, format="%.2f", key="siting_preview_zmin")
                with sw_in3:
                    st.number_input("Preview highest ground elev z_max (m)", step=2.0, format="%.2f", key="siting_preview_zmax")

            if siting_res is not None:
                c_chk = siting_res.get("current_site_check")
                if c_chk:
                    if c_chk["single_zone_compliant"]:
                        st.caption(
                            f"Configured tank site (`z_min={c_chk['tank_z_min_m']} m`, operating HWL "
                            f"`[{c_chk['configured_hw_min_m']}, {c_chk['configured_hw_max_m']}] m`) satisfies single-zone bounds."
                        )
                    else:
                        st.caption(
                            f"Configured tank site (`z_min={c_chk['tank_z_min_m']} m`, HWL "
                            f"`[{c_chk['configured_hw_min_m']}, {c_chk['configured_hw_max_m']}] m`): "
                            f"peak_head_pass=`{c_chk['peak_head_pass']}`, static_pressure_pass=`{c_chk['static_pressure_pass']}`."
                        )

                pts_with_xy = [r for r in siting_res["node_assessments"] if r["x"] is not None and r["y"] is not None]
                if pts_with_xy:
                    render_interactive_terrain_picker(
                        panel_id="tab3",
                        model=live_state.get("model"),
                        siting_res=siting_res,
                        dem_cand_pts=dem_cand_pts,
                        crs_epsg=st.session_state["proj_crs_epsg"],
                        auto_acq_result=st.session_state.get("auto_acq_result"),
                    )

                    if siting_res["single_zone_feasible"] and siting_res["candidate_nodes"]:
                        cand_opts = {
                            f"{c['node_id']} (z={c['elev_m']:.2f} m, X={c['x']:.1f}, Y={c['y']:.1f})": c
                            for c in siting_res["candidate_nodes"]
                        }
                        cs1, cs2 = st.columns([1.4, 0.8], vertical_alignment="bottom")
                        with cs1:
                            chosen_lbl = st.selectbox("Select optimal candidate node from valid window", options=list(cand_opts.keys()), key="siting_cand_select")
                        with cs2:
                            if st.button("Apply candidate as tank site", icon=":material/location_on:", key="btn_apply_candidate_tank_site", width="stretch"):
                                sel_c = cand_opts[chosen_lbl]
                                upd_cand: Dict[str, Any] = {
                                    "auto_select_tank_site": False,
                                    "gis_tank_x": float(sel_c["x"]),
                                    "gis_tank_y": float(sel_c["y"]),
                                    "tab3_tank_x": float(sel_c["x"]),
                                    "tab3_tank_y": float(sel_c["y"]),
                                    "tank_z_min": float(sel_c["elev_m"]),
                                    "gis_tank_z_from_dem": False,
                                }
                                cl_lo, cl_hi = hydraulics_sizing.clamp_steady_tank_heads(
                                    float(sel_c["elev_m"]),
                                    h_min_pre,
                                    h_max_pre,
                                    float(st.session_state["tank_h_min_head"]),
                                    float(st.session_state["tank_h_max_head"]),
                                )
                                if cl_lo != float(st.session_state["tank_h_min_head"]) or cl_hi != float(st.session_state["tank_h_max_head"]):
                                    upd_cand["tank_h_min_head"] = cl_lo
                                    upd_cand["tank_h_max_head"] = cl_hi
                                st.session_state["_pending_state_updates"] = upd_cand
                                st.rerun()
