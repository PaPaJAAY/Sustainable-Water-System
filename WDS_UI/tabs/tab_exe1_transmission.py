"""Exercise #1 tab — Spring Box sizing & Altofonte gravity transmission pipeline (EPANET 2.2)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from altofonte.profile import ALTOFONTE_METADATA, build_altofonte_transmission_config
from hydraulics.transmission import analyze_gravity_transmission_pipeline, size_spring_box
from services import WORKSPACE_RUNS_DIR
from solvers.epanet_backend import EpanetBackend
from solvers.provenance import locate_external_sources, parse_epanet_sources


def _build_transmission_plotly(trans_res: Dict[str, Any]) -> go.Figure:
    """Build interactive longitudinal profile (raw DEM crest, lowered trench, clean & aged HGL)."""
    stations: List[Dict[str, Any]] = list(trans_res.get("profile_stations") or [])
    xs = [float(s["distance_m"]) / 1000.0 for s in stations]
    z_raw = [float(s["ground_raw_m"]) for s in stations]
    z_low = [float(s["ground_lowered_m"]) for s in stations]
    h_clean = [float(s["hgl_clean_m"]) for s in stations]
    h_rough = [float(s["hgl_rough_m"]) for s in stations]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=z_raw,
            mode="lines",
            name="Raw DEM crest (siphon risk)",
            line={"color": "#a1887f", "width": 1.6, "dash": "dot"},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=z_low,
            mode="lines",
            name="Lowered trench alignment",
            fill="tozeroy",
            fillcolor="rgba(215, 196, 163, 0.30)",
            line={"color": "#5d4037", "width": 2.2},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=h_clean,
            mode="lines",
            name="Clean HGL (eps = 0.1 mm)",
            line={"color": "#0284c7", "width": 2.4},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=h_rough,
            mode="lines",
            name="Aged HGL (eps = 1.0 mm)",
            line={"color": "#dc2626", "width": 2.0, "dash": "dash"},
        )
    )

    st_by_id = {s["node_id"]: s for s in stations}
    for prv in trans_res.get("prv_stations") or []:
        nid = prv.get("node")
        if nid in st_by_id:
            px = float(st_by_id[nid]["distance_m"]) / 1000.0
            fig.add_vline(
                x=px,
                line_width=1.3,
                line_dash="dashdot",
                line_color="#d97706",
                annotation_text=f"{prv.get('id')} ({prv.get('setting_m')} m)",
                annotation_position="top",
            )

    hyd = trans_res.get("hydraulics") or {}
    fig.update_layout(
        title=(
            f"Gravity transmission longitudinal profile — DN{int(hyd.get('dn_mm', 200))} "
            f"(Q_g = {trans_res.get('q_g_lps', 0):.2f} L/s)"
        ),
        xaxis_title="Chainage (km)",
        yaxis_title="Elevation / hydraulic grade head (m a.s.l.)",
        height=430,
        margin={"l": 50, "r": 25, "t": 50, "b": 45},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0.0},
    )
    return fig


def render_tab_exe1_transmission() -> None:
    st.header("Spring box & gravity transmission (Exe #1)", icon=":material/waves:", anchor=False)
    st.caption(
        "Spring box sizing (sedimentation, Thomson V-notch weir, Bazin/orifice overflow, bottom drain), "
        "Darcy–Weisbach clean/aged transmission profile, siphon cavitation scan, water hammer & EPANET 2.2 3-scenario check "
        "(Becciu & Paoletti Cap. 6–7, Twort Ch. 12, R.D. 1775/1933 Art. 6 & D.Lgs. 152/2006 Art. 94)."
    )

    t_cfg: Dict[str, Any] = dict(st.session_state.get("transmission_cfg") or {})
    if not t_cfg.get("profile_inp_path"):
        st.info(
            "Free workspace mode: Spring Box sizing runs directly from your design yield `Q_g` below. "
            "Load the calibrated Altofonte Exercise #1 alignment for the full gravity transmission profile & EPANET 2.2 3-scenario verification.",
            icon=":material/info:",
        )
        if st.button(
            "Load Altofonte Exe #1 profile",
            icon=":material/location_city:",
            key="btn_load_altofonte_exe1",
        ):
            scenario = str(st.session_state.get("altofonte_scenario") or "project_design")
            st.session_state["transmission_cfg"] = build_altofonte_transmission_config(scenario=scenario)
            st.session_state.pop("exe1_last_result", None)
            st.rerun()

    with st.container(border=True):
        st.subheader("Transmission design parameters", anchor=False)
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            q_g_val = st.number_input(
                "Design yield Q_g (L/s)",
                min_value=1.0,
                value=float(t_cfg.get("q_g_lps", 42.62)),
                step=0.5,
                format="%.2f",
                key="exe1_q_g_lps",
            )
        with c2:
            h_spring = st.number_input(
                "Spring head H_spring (m a.s.l.)",
                value=float(t_cfg.get("spring_head_m", 798.0)),
                step=1.0,
                format="%.2f",
                key="exe1_spring_head_m",
            )
        with c3:
            h_tank = st.number_input(
                "Head tank elev (m a.s.l.)",
                value=float(t_cfg.get("head_tank_elev_m", 485.0)),
                step=1.0,
                format="%.2f",
                key="exe1_head_tank_m",
            )
        with c4:
            lower_cap = st.number_input(
                "Trench crest cap (m a.s.l.)",
                value=float(t_cfg.get("trench_lower_max_elev_m", 794.0)),
                step=0.5,
                format="%.2f",
                key="exe1_lower_cap_m",
            )

        c5, c6, c7, c8 = st.columns(4)
        with c5:
            eps_clean = st.number_input(
                "Clean roughness eps (mm)",
                min_value=0.01,
                value=float(t_cfg.get("roughness_clean_mm", 0.10)),
                step=0.05,
                format="%.2f",
                key="exe1_eps_clean",
            )
        with c6:
            eps_aged = st.number_input(
                "Aged roughness eps (mm)",
                min_value=0.05,
                value=float(t_cfg.get("roughness_aged_mm", 1.00)),
                step=0.10,
                format="%.2f",
                key="exe1_eps_aged",
            )
        with c7:
            celerity = st.number_input(
                "Wave celerity c (m/s)",
                min_value=200.0,
                value=float(t_cfg.get("water_hammer_celerity_mps", 1200.0)),
                step=50.0,
                format="%.0f",
                key="exe1_celerity",
            )
        with c8:
            t_close = st.number_input(
                "Valve closure time T_c (s)",
                min_value=1.0,
                value=float(t_cfg.get("valve_closure_time_s", 30.0)),
                step=1.0,
                format="%.1f",
                key="exe1_t_close",
            )

        t_cfg_live = {
            **t_cfg,
            "q_g_lps": float(q_g_val),
            "fcv_flow_lps": float(q_g_val),
            "spring_head_m": float(h_spring),
            "head_tank_elev_m": float(h_tank),
            "trench_lower_max_elev_m": float(lower_cap),
            "roughness_clean_mm": float(eps_clean),
            "roughness_aged_mm": float(eps_aged),
            "water_hammer_celerity_mps": float(celerity),
            "valve_closure_time_s": float(t_close),
        }
        st.session_state["transmission_cfg"] = t_cfg_live

        b1, b2 = st.columns([1.2, 1.0])
        with b1:
            run_epanet_btn = st.button(
                "Run native EPANET 2.2 3-scenario verification",
                icon=":material/play_arrow:",
                type="primary",
                width="stretch",
                key="btn_run_exe1_epanet",
                disabled=not bool(t_cfg.get("profile_inp_path")),
            )
        with b2:
            if t_cfg.get("profile_inp_path"):
                st.caption(f"Profile source: `{Path(str(t_cfg['profile_inp_path'])).name}`")
            else:
                st.caption("No transmission `.inp` profile loaded — click **Load Altofonte Exe #1 profile** above to enable EPANET 2.2 verification.")

    if run_epanet_btn and t_cfg_live.get("profile_inp_path"):
        try:
            with st.spinner("Running EPANET 2.2 (Siphon, Lowered Clean, Lowered Rough)..."):
                ext_root = locate_external_sources(None)
                ep_prov = parse_epanet_sources(ext_root)
                ep_backend = EpanetBackend(ep_prov)
                work_dir = WORKSPACE_RUNS_DIR / "exe1_transmission_live"
                res_exe1 = analyze_gravity_transmission_pipeline(
                    t_cfg_live,
                    epanet_backend=ep_backend,
                    work_dir=work_dir,
                )
                st.session_state["exe1_last_result"] = res_exe1
            st.success("EPANET 2.2 3-scenario verification complete.", icon=":material/check_circle:")
        except Exception as exc:
            st.error(f"Exercise #1 EPANET verification failed: {exc}")

    # Live analytical preview (without re-running EPANET on every keystroke)
    last_res: Optional[Dict[str, Any]] = st.session_state.get("exe1_last_result")
    preview_res: Optional[Dict[str, Any]] = last_res
    if preview_res is None and t_cfg_live.get("profile_inp_path") and Path(str(t_cfg_live["profile_inp_path"])).exists():
        try:
            preview_res = analyze_gravity_transmission_pipeline(t_cfg_live)
        except Exception:
            preview_res = None

    sb = (preview_res or {}).get("spring_box") or size_spring_box(float(q_g_val))
    sed = sb["sedimentation"]
    weir = sb["thomson_weir"]
    ov = sb["overflow"]
    dr = sb["bottom_drain"]
    pz = sb.get("protection_zones_dlgs152_art94_m") or ALTOFONTE_METADATA["protection_zones_dlgs152_art94_m"]

    with st.container(border=True):
        st.subheader("Spring capture box sizing & D.Lgs. 152/2006 Art. 94 zones", anchor=False)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(
            "Sedimentation basin",
            f"L1_min {sed['min_length_m']:.2f} m",
            f"u={sed['horizontal_velocity_mps']:.3f} m/s · {'PASS' if sed['pass'] else 'REVIEW'}",
            border=True,
            height="stretch",
        )
        m2.metric(
            "Thomson V-notch weir",
            f"Q_cap {weir['q_capacity_lps']:.1f} L/s",
            f"h0={weir['h0_m']:.2f} m · {'PASS' if weir['pass'] else 'REVIEW'}",
            border=True,
            height="stretch",
        )
        m3.metric(
            "Overflow (no valve)",
            f"DN{ov['selected_dn_mm']}",
            f"Bazin {ov['bazin_weir_d_mm']:.0f} / Orif {ov['orifice_d_mm']:.0f} mm",
            border=True,
            height="stretch",
        )
        m4.metric(
            "Bottom drain",
            f"DN{dr['selected_dn_mm']}",
            f"T_act={dr['actual_time_min']:.1f} min <= {dr['target_time_min']:.0f} min",
            border=True,
            height="stretch",
        )
        with st.container(horizontal=True):
            st.badge(f"Tutela assoluta: {pz['tutela_assoluta_m']:.0f} m", icon=":material/shield:", color="red")
            st.badge(f"Rispetto: {pz['rispetto_m']:.0f} m", icon=":material/policy:", color="orange")
            st.badge(f"Protezione: {pz['protezione_m']:.0f} m", icon=":material/terrain:", color="blue")
            concession_lbl = "Piccola derivazione (<= 100 L/s)" if q_g_val <= 100.0 else "Grande derivazione (> 100 L/s)"
            st.badge(f"R.D. 1775/1933 Art. 6: {concession_lbl}", icon=":material/gavel:", color="green")

    if preview_res is not None:
        hyd = preview_res["hydraulics"]
        wh = preview_res["water_hammer"]
        siph = preview_res["siphon_audit"]
        apps = preview_res["appurtenances"]

        k1, k2, k3, k4 = st.columns(4)
        k1.metric(
            "Pipe DN / internal bore",
            f"DN{int(hyd['dn_mm'])} ({hyd['di_mm']:.1f} mm)",
            f"v = {hyd['velocity_mps']:.2f} m/s · L = {hyd['total_length_m']/1000:.2f} km",
            border=True,
            height="stretch",
        )
        k2.metric(
            "Headloss clean / aged",
            f"{hyd['dh_clean_m']:.1f} / {hyd['dh_aged_m']:.1f} m",
            f"dH_avail = {hyd['available_head_m']:.1f} m",
            border=True,
            height="stretch",
        )
        k3.metric(
            "Siphon crest excess",
            f"+{siph['excess_above_spring_m']:.1f} m",
            f"{siph['cavitation_node_count']} raw cavitation nodes",
            border=True,
            height="stretch",
        )
        k4.metric(
            "Water hammer surge",
            f"{wh['governing_surge_m']:.1f} m",
            f"{wh['closure_regime']} (2L/c={wh['critical_time_2l_over_c_s']:.1f} s)",
            border=True,
            height="stretch",
        )

        st.plotly_chart(_build_transmission_plotly(preview_res), width="stretch")

        ep_res = preview_res.get("epanet_results") or {}
        if ep_res:
            ep_rows = [
                {
                    "Scenario": sc_name,
                    "Min P (m)": sc["p_min_m"],
                    "Max P (m)": sc["p_max_m"],
                    "Negative P nodes": sc["negative_pressure_nodes"],
                    "Delivered Q (L/s)": sc["delivered_flow_lps"],
                    "PN16 compliant": sc["pn_compliant"],
                    "Warnings": sc["warning_count"],
                }
                for sc_name, sc in ep_res.items()
            ]
            st.subheader("Native EPANET 2.2 scenario verification", anchor=False)
            st.dataframe(
                pd.DataFrame(ep_rows),
                width="stretch",
                hide_index=True,
                alt="Comparison of EPANET 2.2 pressures, negative pressure nodes, and PN16 compliance across Siphon, Lowered Clean, and Lowered Rough transmission scenarios",
            )

        with st.expander("Air-release (sfiatatoi) & scour valve (scarichi di fondo) schedule", icon=":material/build:", expanded=False):
            st.caption(
                f"Detected **{apps['air_release_valve_count']}** air-release / vacuum summit valves and "
                f"**{apps['scour_valve_count']}** scour / washout trough valves (relief >= 3.0 m)."
            )
            a_col1, a_col2 = st.columns(2)
            with a_col1:
                if apps["air_release_valves"]:
                    st.dataframe(
                        pd.DataFrame(apps["air_release_valves"]),
                        width="stretch",
                        hide_index=True,
                        alt="Detected summit air-release and vacuum valve locations along gravity transmission main",
                    )
            with a_col2:
                if apps["scour_valves"]:
                    st.dataframe(
                        pd.DataFrame(apps["scour_valves"]),
                        width="stretch",
                        hide_index=True,
                        alt="Detected trough scour and washout valve locations along gravity transmission main",
                    )
