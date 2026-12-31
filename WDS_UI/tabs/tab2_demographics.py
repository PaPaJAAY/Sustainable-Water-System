"""Tab 2 renderer — Resident & floating population demand mass balance & 24h diurnal curve."""
from __future__ import annotations

from typing import Tuple

import altair as alt
import pandas as pd
import streamlit as st

import data_acquisition
from hydraulics.demographics import (
    compute_prga_sicilia_demand_audit,
    compute_textbook_peaking_factors,
)
from state import (
    _default_pattern_df,
    compute_live_demand_summary,
    data_editor_has_edits,
    load_altofonte_workspace_to_state,
)


def render_tab2_demographics(active_mode: str) -> Tuple[float, float, float]:
    _ = active_mode
    st.header("Population demand & 24-hour diurnal curve", icon=":material/groups:", anchor=False)

    if str(st.session_state.get("proj_municipality") or "").strip().lower() == "altofonte":
        with st.container(border=True):
            ac1, ac2, ac3 = st.columns([1.4, 0.85, 0.85], vertical_alignment="center")
            with ac1:
                st.caption(
                    "**Altofonte PRGA Sicilia 2010 scenario** — Switch between Project Design "
                    "(P=9,742, q=260 L/p/d, Q_avg=29.32 L/s) and All.02 p.22 table (P=10,031, q=270 implied, Q_med=31.3 L/s)."
                )
            with ac2:
                if st.button("Project Design (9,742)", icon=":material/engineering:", width="stretch", key="btn_t2_alt_proj"):
                    st.session_state["_pending_profile_load"] = "altofonte_project"
                    st.rerun()
            with ac3:
                if st.button("PRGA 2008 All.02 (10,031)", icon=":material/policy:", width="stretch", key="btn_t2_alt_prga"):
                    st.session_state["_pending_profile_load"] = "altofonte_prga_2008"
                    st.rerun()

    with st.container(border=True):
        st.subheader("Resident population (P_res) & floating population (P_f)", anchor=False)
        dcol1, dcol2, dcol3, dcol4 = st.columns(4)
        with dcol1:
            st.number_input("Resident population P_res (inhab) *", min_value=1, step=500, key="demo_population")
        with dcol2:
            st.number_input("Resident unit demand q_res (L/p/d) *", min_value=1.0, step=10.0, format="%.1f", key="demo_q_cap")
        with dcol3:
            st.number_input("Peak hourly factor alpha_h", min_value=0.1, step=0.05, format="%.2f", key="demo_alpha_h")
        with dcol4:
            st.number_input("Minimum hourly factor alpha_min", min_value=0.05, step=0.05, format="%.2f", key="demo_alpha_min")

        fcol1, fcol2, fcol3 = st.columns([0.9, 1.0, 1.1])
        with fcol1:
            st.checkbox(
                "No floating population (explicit P_f = 0)",
                key="demo_no_floating",
                help="Zero-assumption guard: explicitly confirm P_f = 0, or uncheck to enter seasonal / tourist / commuter population P_f.",
            )
            if not st.session_state["demo_no_floating"]:
                st.number_input("Floating population P_f (inhab, >= 0) *", min_value=0, step=250, key="demo_floating_pop")
        with fcol2:
            eff_p_float = 0 if st.session_state["demo_no_floating"] else int(st.session_state["demo_floating_pop"])
            if eff_p_float > 0:
                st.checkbox(
                    "Same unit demand as residents (q_f = q_res)",
                    key="demo_floating_same_unit",
                )
                if not st.session_state["demo_floating_same_unit"]:
                    st.number_input(
                        "Floating unit demand q_f (L/p/d) *",
                        min_value=1.0,
                        step=10.0,
                        format="%.1f",
                        key="demo_floating_q_cap",
                    )
            else:
                st.caption("Floating population explicitly set to `0` inhabitants ($Q_{\\mathrm{avg,float}} = 0.0$ L/s).")
        with fcol3:
            if eff_p_float > 0:
                st.selectbox(
                    "Floating population spatial allocation",
                    options=["uniform_proportional", "commercial_tourist_zone", "manual_nodal"],
                    key="demo_floating_alloc_mode",
                )
                if st.session_state["demo_floating_alloc_mode"] == "commercial_tourist_zone":
                    st.text_input(
                        "Commercial / tourist zone node IDs (comma-separated)",
                        key="demo_floating_zone_nodes_str",
                        placeholder="e.g., J2, J3",
                    )
                elif st.session_state["demo_floating_alloc_mode"] == "manual_nodal":
                    st.text_area(
                        "Manual nodal floating weights JSON (`{\"J2\": 0.7, \"J3\": 0.3}`)",
                        key="demo_floating_manual_weights_json",
                        height=75,
                    )

    st.checkbox(
        "Allow uniform nodal demand fallback (`allow_uniform_demand_fallback`) when nodal weights are zero",
        key="demo_allow_uniform",
    )

    if st.session_state["demo_alpha_h"] < st.session_state["demo_alpha_min"]:
        st.error("Peak hourly factor alpha_h must be greater than or equal to minimum hourly factor alpha_min.")

    if float(st.session_state["demo_alpha_h"]) > 4.0 or float(st.session_state["demo_alpha_min"]) > 1.0:
        st.warning(
            f"`alpha_h` ({float(st.session_state['demo_alpha_h']):.2f}) and `alpha_min` "
            f"({float(st.session_state['demo_alpha_min']):.2f}) are **dimensionless multipliers**, not flow rates in L/s "
            "(typical municipal range: `alpha_h = 1.2–2.5`, `alpha_min = 0.2–0.7`).",
            title="Check dimensionless demand factors",
            icon=":material/warning:",
        )

    demand_summary = compute_live_demand_summary()
    p_res_live = demand_summary["p_res"]
    p_flt_live = demand_summary["p_flt"]
    p_tot_live = demand_summary["p_tot"]
    q_avg_res_lps = demand_summary["q_avg_res_lps"]
    q_avg_flt_lps = demand_summary["q_avg_flt_lps"]
    q_avg_lps = demand_summary["q_avg_lps"]
    q_h_max_lps = demand_summary["q_h_max_lps"]
    q_h_min_lps = demand_summary["q_h_min_lps"]
    q_daily_m3 = demand_summary["q_daily_m3"]

    m0, m1, m2, m3, m4 = st.columns(5)
    m0.metric("Total population P_tot", f"{p_tot_live:,.0f}", f"Res {p_res_live:,.0f} + Float {p_flt_live:,.0f}", border=True, height="stretch")
    m1.metric("Average flow Q_avg", f"{q_avg_lps:.3f} L/s", f"Res {q_avg_res_lps:.2f} + Float {q_avg_flt_lps:.2f} | {q_daily_m3:,.0f} m³/d", border=True, height="stretch")
    m2.metric("Peak hourly flow Q_h,max", f"{q_h_max_lps:.3f} L/s", f"× {st.session_state['demo_alpha_h']:.2f}", border=True, height="stretch")
    m3.metric("Min hourly flow Q_h,min", f"{q_h_min_lps:.3f} L/s", f"× {st.session_state['demo_alpha_min']:.2f}", border=True, height="stretch")

    tb_pf = compute_textbook_peaking_factors(p_tot_live)
    st.caption(
        f"**Textbook peaking references** for P={p_tot_live:,.0f}: "
        f"Becciu & Paoletti Eq. (6) Gibbs/Gifft Q_max/Q_a = **{tb_pf['gibbs_gifft_qmax_pf']:.2f}** "
        f"(Q_min/Q_a = **{tb_pf['gibbs_qmin_pf']:.2f}**) · "
        f"Butler Table 9.4: Babbitt = **{tb_pf['babbitt_pf']:.2f}**, "
        f"Harman = **{tb_pf['harman_pf']:.2f}**, "
        f"Fair–Geyer = **{tb_pf['fair_geyer_pf']:.2f}** · "
        f"PRGA Class {tb_pf['prga_class_id']} α_g,ref = **{tb_pf['prga_class_alpha_g']:.2f}**"
    )

    # PRGA Sicilia 2010, R.D. 1775/1933 & EU WFD 2000/60/CE compliance audit
    prga_audit = compute_prga_sicilia_demand_audit(
        resident_population=p_res_live,
        resident_per_capita_lpd=float(st.session_state.get("demo_q_cap", 260.0)),
        floating_population=p_flt_live,
        daily_peak_factor=float(st.session_state.get("demo_daily_peak_factor", 1.453674)),
    )
    with st.container(border=True):
        st.caption(
            f"**PRGA Sicilia 2010 ({prga_audit['demographic_class_label']})** · "
            f"Dotazione norm: **{prga_audit['prga_recommended_gross_lpd']:.0f} L/p/d** "
            f"(dom {prga_audit['domestic_net_lpd']:.0f} + non-dom {prga_audit['non_domestic_net_lpd']:.0f} + 20% losses) · "
            f"α_g = **{prga_audit['alpha_g']:.3f}** → Q_g = **{prga_audit['q_g_max_day_lps']:.2f} L/s** · "
            f"Annual volume = **{prga_audit['annual_volume_m3']:,.0f} m³/yr**"
        )
        with st.container(horizontal=True):
            st.badge(
                f"R.D. 1775/1933 Art. 6: {prga_audit['rd1775_concession_class']}",
                icon=":material/gavel:",
                color="orange" if prga_audit["rd1775_is_large_derivation"] else "green",
            )
            st.badge(
                f"WFD 2000/60/CE Art. 7: {prga_audit['wfd_monitoring_freq_per_yr']}/yr monitoring",
                icon=":material/science:",
                color="blue",
            )
            st.badge(
                f"Δq vs PRGA norm: {float(st.session_state.get('demo_q_cap', 260.0)) - prga_audit['prga_recommended_gross_lpd']:+.0f} L/p/d",
                icon=":material/balance:",
                color="blue",
            )

    with st.container(border=True):
        st.subheader("24-hour diurnal demand curve", anchor=False)
        st.caption(f"Active diurnal source: **{st.session_state['diurnal_source_label']}**")
        du1, du2 = st.columns([1.35, 0.85], gap="large")
        with du1:
            up_diurnal = st.file_uploader(
                "Upload structured 24-hour diurnal curve (.csv, .xlsx, .json, .yaml)",
                type=["csv", "xlsx", "json", "yaml", "yml"],
                key="diurnal_file_uploader",
                help="Must contain exactly 24 non-negative hourly multipliers (e.g., columns Hour, Multiplier or hourly_pattern_24h list).",
            )
            if up_diurnal is not None:
                if st.button("Load & validate uploaded diurnal curve", icon=":material/upload_file:", key="btn_apply_diurnal_file", type="primary"):
                    try:
                        parsed_d = data_acquisition.parse_diurnal_pattern_file(up_diurnal.name, up_diurnal.getvalue())
                        prov_copy = dict(st.session_state["data_provenance"])
                        prov_copy["diurnal_pattern"] = parsed_d["provenance"]
                        st.session_state["_pending_state_updates"] = {
                            "pattern_df": _default_pattern_df(parsed_d["multipliers"]),
                            "diurnal_source_label": f"Uploaded file `{up_diurnal.name}` (raw mean={parsed_d['raw_mean']:.4f})",
                            "diurnal_manual_unlocked": False,
                            "data_provenance": prov_copy,
                        }
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc), title="Diurnal pattern file validation error")
        with du2:
            st.markdown("**Direct interactive input (no file required)**")
            if not st.session_state["diurnal_manual_unlocked"]:
                if st.button(
                    "Enter / edit manually",
                    icon=":material/edit:",
                    key="btn_unlock_diurnal_manual",
                    width="stretch",
                ):
                    prov_copy = dict(st.session_state["data_provenance"])
                    prov_copy["diurnal_pattern"] = {
                        "source": "Manual_User_Entry",
                        "timestamp_utc": data_acquisition._utc_now_iso(),
                    }
                    st.session_state["_pending_state_updates"] = {
                        "diurnal_manual_unlocked": True,
                        "diurnal_source_label": "Manual interactive entry (unlocked)",
                        "data_provenance": prov_copy,
                    }
                    st.rerun()
            else:
                st.success("Manual editing unlocked — edit any hour below directly.", icon=":material/edit_note:")
                if st.button("Lock diurnal table", icon=":material/lock:", key="btn_lock_diurnal_manual", width="stretch"):
                    st.session_state["_pending_state_updates"] = {"diurnal_manual_unlocked": False}
                    st.rerun()

    pcol_tbl, pcol_chart = st.columns([0.95, 1.35], gap="large")

    with pcol_tbl:
        if st.session_state["diurnal_manual_unlocked"]:
            st.subheader("Editable 24-hour diurnal multiplier table", anchor=False)
            edited_pat_df = st.data_editor(
                st.session_state["pattern_df"],
                width="stretch",
                hide_index=True,
                height=420,
                disabled=["Hour"],
                alt="Editable 24-hour diurnal demand multiplier table by hour of day",
                column_config={
                    "Hour": st.column_config.TextColumn("Hour"),
                    "Multiplier": st.column_config.NumberColumn("Multiplier (-)", min_value=0.0, step=0.05, format="%.3f"),
                },
                key="pattern_editor_widget",
            )
            st.session_state["pattern_df"] = edited_pat_df
            if data_editor_has_edits("pattern_editor_widget"):
                st.session_state["_wds_cfg_dirty_this_rerun"] = True
        else:
            st.subheader("Active 24-hour diurnal multiplier table (preview)", anchor=False)
            st.caption("Upload a diurnal curve file or click **Enter / edit manually** above to modify hourly multipliers.")
            edited_pat_df = st.session_state["pattern_df"]
            st.dataframe(
                edited_pat_df,
                width="stretch",
                hide_index=True,
                height=420,
                alt="Preview of active 24-hour diurnal demand multipliers by hour of day",
            )

        raw_vals = [float(v) if pd.notna(v) else 0.0 for v in edited_pat_df["Multiplier"].tolist()]
        raw_mean = sum(raw_vals) / 24.0 if len(raw_vals) == 24 else 0.0
        if raw_mean <= 0:
            st.error("Diurnal multiplier sum must be > 0.")
        elif abs(raw_mean - 1.0) > 1e-4:
            st.info(f"Raw 24h mean = **{raw_mean:.4f}** (engine auto-normalizes to `1.0000`).")
            if st.button("Normalize multipliers to mean = 1.0000", icon=":material/balance:"):
                norm_vals = [round(v / raw_mean, 4) for v in raw_vals]
                st.session_state["pattern_df"] = _default_pattern_df(norm_vals)
                st.rerun()
        else:
            st.success(f"24-hour pattern mean = **{raw_mean:.4f}** (mass-conserving).")

    with pcol_chart:
        st.subheader("Live 24-hour diurnal curve & hourly demand", anchor=False)
        if raw_mean > 0 and len(raw_vals) == 24:
            norm_vals = [v / raw_mean for v in raw_vals]
            m4.metric("Normalized peak / min", f"{max(norm_vals):.2f} / {min(norm_vals):.2f}", "24h curve", border=True, height="stretch")
            chart_df = pd.DataFrame({
                "Hour": [f"{h:02d}:00" for h in range(24)],
                "Normalized Multiplier": [round(v, 4) for v in norm_vals],
                "Hourly Demand (L/s)": [round(v * q_avg_lps, 3) for v in norm_vals],
            })
            mult_chart = (
                alt.Chart(chart_df)
                .mark_line(point=True, strokeWidth=2.5, color="#1F4E79")
                .encode(
                    x=alt.X("Hour:N", sort=None, title="Hour of day"),
                    y=alt.Y("Normalized Multiplier:Q", title="Normalized multiplier (-)"),
                    tooltip=["Hour", "Normalized Multiplier", "Hourly Demand (L/s)"],
                )
                .properties(height=210, title="Normalized 24-hour diurnal multiplier curve")
            )
            mean_rule = alt.Chart(pd.DataFrame({"y": [1.0]})).mark_rule(strokeDash=[5, 4], color="#16A34A").encode(y="y:Q")
            st.altair_chart(
                mult_chart + mean_rule,
                width="stretch",
                alt="24-hour normalized diurnal demand multiplier curve peaking around midday relative to unit mean",
            )

            flow_chart = (
                alt.Chart(chart_df)
                .mark_area(
                    line={"color": "#0284C7", "strokeWidth": 2},
                    color=alt.Gradient(
                        gradient="linear",
                        stops=[
                            alt.GradientStop(color="rgba(2,132,199,0.35)", offset=0),
                            alt.GradientStop(color="rgba(2,132,199,0.03)", offset=1),
                        ],
                        x1=1, x2=1, y1=1, y2=0,
                    ),
                )
                .encode(
                    x=alt.X("Hour:N", sort=None, title="Hour of day"),
                    y=alt.Y("Hourly Demand (L/s):Q", title="System outflow demand (L/s)"),
                    tooltip=["Hour", "Hourly Demand (L/s)", "Normalized Multiplier"],
                )
                .properties(height=210, title="Hourly system demand profile Q(t)")
            )
            avg_rule = alt.Chart(pd.DataFrame({"y": [q_avg_lps]})).mark_rule(strokeDash=[5, 4], color="#DC2626").encode(y="y:Q")
            st.altair_chart(
                flow_chart + avg_rule,
                width="stretch",
                alt="Hourly system water demand flow in liters per second over 24 hours compared against average flow",
            )
        else:
            m4.metric("Normalized peak / min", "Invalid", border=True, height="stretch")
    return q_avg_lps, q_h_max_lps, q_h_min_lps
