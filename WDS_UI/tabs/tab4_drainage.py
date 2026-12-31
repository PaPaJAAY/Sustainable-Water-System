"""Tab 4 renderer — Module B Stormwater & sanitary collector design."""
from __future__ import annotations

from typing import Any, Dict, Optional

import pandas as pd
import streamlit as st

import data_acquisition
import drainage
from drainage.drainage_hydrology import (
    BONACCORSO_2020_SICILY_SUBREGIONS,
    MORBIDELLI_2017_SAF_1H_PRESETS,
    compute_gev_1h_quantile_mm,
    resolve_sampling_adjustment,
    resolve_subhourly_scaling_params,
)
from services import MODE_DRAINAGE_ONLY, MODE_FULL_CYCLE
from state import (
    LiveWorkspaceSnapshot,
    build_drainage_config_from_state,
    compute_wds_drainage_sync_sig,
    data_editor_has_edits,
    evaluate_live_drainage_validation,
)


def _on_drain_preset_change() -> None:
    """Sync beta_1 and beta_2 immediately when a Sicily opt-in preset is selected."""
    preset = str(st.session_state.get("drain_sub_preset") or "custom").strip().lower()
    if preset in BONACCORSO_2020_SICILY_SUBREGIONS:
        meta = BONACCORSO_2020_SICILY_SUBREGIONS[preset]
        st.session_state["drain_beta1"] = float(meta["beta_1"])
        st.session_state["drain_beta2"] = float(meta["beta_2"])


def _on_drain_saf_preset_change() -> None:
    """Sync SAF factor and P60_med toggle when a Morbidelli (2017) SAF preset is selected."""
    preset = str(st.session_state.get("drain_saf_preset") or "none").strip().lower()
    if preset in MORBIDELLI_2017_SAF_1H_PRESETS:
        factor = float(MORBIDELLI_2017_SAF_1H_PRESETS[preset])
        st.session_state["drain_saf_factor"] = factor
        st.session_state["drain_saf_apply_p60"] = abs(factor - 1.0) > 1e-9


def _format_sicily_preset(key: str) -> str:
    if key == "custom":
        return "Custom (location-agnostic)"
    return str(BONACCORSO_2020_SICILY_SUBREGIONS[key]["label"])


def _format_saf_preset(key: str) -> str:
    labels = {
        "none": "None (1.000 — already adjusted)",
        "wos_60min_fixed": "WOS 60-min fixed gauge (1.114)",
        "sias_10min_moving": "SIAS 10-min moving window (1.010)",
        "custom": "Custom SAF factor",
    }
    return labels.get(key, key)


def render_tab4_drainage(
    active_mode: str,
    live_state: Dict[str, Any],
    q_avg_lps: float,
    snapshot: Optional[LiveWorkspaceSnapshot] = None,
) -> None:
    st.header("Stormwater & sanitary collector design", icon=":material/water:", anchor=False)

    # ---- Automated Sanitary Return-Flow Bridge (Mode 1) vs Standalone Sanitary (Mode 3) ----
    with st.container(border=True):
        st.subheader("System type & sanitary return-flow bridge", anchor=False)
        sb1, sb2, sb3, sb4 = st.columns([1.0, 1.0, 1.0, 1.0])
        with sb1:
            st.selectbox(
                "Drainage system type",
                options=["combined", "stormwater", "sanitary"],
                key="drain_system_type",
            )
        with sb2:
            st.number_input(
                "Sanitary return factor f_return in (0, 1] *",
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                format="%.2f",
                key="drain_wds_return_factor",
                help="Zero-assumption bridge guard: explicit f_return in (0, 1] maps Module A Q_avg -> Q_san,avg = f_return * Q_avg.",
            )
        with sb3:
            st.number_input(
                "Sanitary peak factor k_san (>= 1.0)",
                min_value=1.0,
                step=0.1,
                format="%.2f",
                key="drain_san_peak_factor",
            )
        with sb4:
            if active_mode == MODE_DRAINAGE_ONLY:
                st.number_input(
                    "Standalone per-capita return (L/p/d)",
                    min_value=0.0,
                    step=10.0,
                    format="%.1f",
                    key="drain_per_capita_return_lpd",
                )
            else:
                q_san_avg_prev = float(st.session_state["drain_wds_return_factor"]) * q_avg_lps
                q_san_pk_prev = q_san_avg_prev * float(st.session_state["drain_san_peak_factor"])
                st.metric(
                    "Bridged Q_san (avg / peak)",
                    f"{q_san_avg_prev:.2f} / {q_san_pk_prev:.2f} L/s",
                    f"f_return={st.session_state['drain_wds_return_factor']:.2f}",
                    border=True,
                )

        if active_mode == MODE_FULL_CYCLE and not (0.0 < float(st.session_state["drain_wds_return_factor"]) <= 1.0):
            st.error(
                "Zero-assumption sanitary bridge guard: `f_return` must be strictly in `(0, 1]` when running Mode 1 (Module A -> Module B)."
            )

        if active_mode == MODE_FULL_CYCLE and live_state.get("model") is not None:
            p_tot_wds_live = float(st.session_state["demo_population"]) + (
                0.0 if st.session_state.get("demo_no_floating", True) else float(st.session_state.get("demo_floating_pop", 0))
            )
            cur_wds_sync_sig = compute_wds_drainage_sync_sig(live_state["model"], p_tot_wds_live)
            net_src_lbl = str(st.session_state.get("drain_net_source_label") or "")
            synced_sig = str(st.session_state.get("drain_synced_wds_sig") or "")
            if net_src_lbl.startswith("Template baseline"):
                st.warning(
                    "Drainage manholes are still using generic template placeholders. Click "
                    "**Sync WDS junction DEM elevations & populations into drainage manholes** below to populate your city's network.",
                    title="Drainage manholes are still on template placeholders",
                    icon=":material/warning:",
                )
            elif synced_sig and cur_wds_sync_sig and synced_sig != cur_wds_sync_sig:
                st.warning(
                    "Tab 1 WDS elevations or Tab 2 population changed since the last drainage sync. Click "
                    "**Sync WDS junction DEM elevations & populations into drainage manholes** below to refresh manholes.",
                    title="Drainage manholes are out of sync with latest WDS / population",
                    icon=":material/warning:",
                )
            if st.button(
                "Sync WDS junction DEM elevations & populations into drainage manholes",
                icon=":material/sync:",
                key="btn_sync_wds_to_drainage",
            ):
                sync_res = drainage.sync_wds_junctions_to_drainage_network(live_state["model"], p_tot_wds_live)
                if sync_res is not None:
                    sync_nodes = [
                        {
                            **{k: v for k, v in nd.items() if k not in {"x", "y"}},
                            "cn": float("nan") if nd["cn"] is None else float(nd["cn"]),
                            "phi": float("nan") if nd["phi"] is None else float(nd["phi"]),
                        }
                        for nd in sync_res["nodes"]
                    ]
                    sync_reaches = [
                        {k: v for k, v in rc.items() if k != "coords"}
                        for rc in sync_res["reaches"]
                    ]
                    node_extras_sync = {
                        str(nd["id"]): {"node": {k: nd[k] for k in ("x", "y") if k in nd}}
                        for nd in sync_res["nodes"]
                        if "x" in nd and "y" in nd
                    }
                    reach_extras_sync = {
                        str(rc["id"]): {"coords": rc["coords"]}
                        for rc in sync_res["reaches"]
                        if rc.get("coords")
                    }
                    st.session_state["_pending_state_updates"] = {
                        "drain_nodes_df": pd.DataFrame(sync_nodes),
                        "drain_reaches_df": pd.DataFrame(sync_reaches),
                        "_drainage_node_extras": node_extras_sync,
                        "_drainage_reach_extras": reach_extras_sync,
                        "drain_net_source_label": sync_res["source_label"],
                        "drain_synced_wds_sig": cur_wds_sync_sig,
                    }
                    st.rerun()

    # ---- Dual Upload + Manual-Button Workflow: IDF Rainfall & Runoff ----
    dcol1, dcol2 = st.columns([1.0, 1.15], gap="large")
    with dcol1:
        with st.container(border=True):
            st.subheader("IDF rainfall curve (file upload or manual entry)", anchor=False)
            st.caption(f"Active IDF source: **{st.session_state['drain_idf_source_label']}**")
            if str(st.session_state.get("drain_idf_source_label") or "").startswith("Template baseline"):
                st.warning(
                    "IDF rainfall parameters (`a(T)`, `n(T)`) are still on generic template values. Upload a local IDF file or click "
                    "**Enter / edit manually** to supply verified municipal rainfall parameters.",
                    title="IDF rainfall curve is still on template baseline",
                    icon=":material/warning:",
                )
            up_idf = st.file_uploader(
                "Upload drainage IDF curve (.csv, .xlsx, .json, .yaml)",
                type=["csv", "xlsx", "json", "yaml", "yml"],
                key="drain_idf_uploader",
            )
            ib1, ib2 = st.columns(2)
            with ib1:
                if up_idf is not None:
                    if st.button("Load & validate IDF file", icon=":material/upload_file:", key="btn_apply_drain_idf", type="primary", width="stretch"):
                        try:
                            parsed_idf = data_acquisition.parse_drainage_idf_file(up_idf.name, up_idf.getvalue())
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["drainage_idf"] = parsed_idf["provenance"]
                            upd_idf: Dict[str, Any] = {
                                "drain_idf_mode": parsed_idf["idf_mode"],
                                "drain_idf_manual_unlocked": False,
                                "drain_idf_source_label": f"Uploaded file `{up_idf.name}` ({parsed_idf['idf_mode']})",
                                "data_provenance": prov_copy,
                            }
                            if parsed_idf["direct_idf_table"]:
                                upd_idf["drain_idf_df"] = pd.DataFrame(parsed_idf["direct_idf_table"])
                            if parsed_idf["power_law"]:
                                upd_idf["drain_a_param"] = float(parsed_idf["power_law"]["a_mm_hr_pow"])
                                upd_idf["drain_n_exp"] = float(parsed_idf["power_law"]["n_exponent"])
                            if isinstance(parsed_idf.get("gev_simple_scaling"), dict):
                                gv = parsed_idf["gev_simple_scaling"]
                                upd_idf["drain_gev_mu1h"] = float(gv["mu_1h_mm"])
                                upd_idf["drain_gev_sigma1h"] = float(gv["sigma_1h_mm"])
                                upd_idf["drain_gev_xi1h"] = float(gv["xi_1h"])
                                upd_idf["drain_gev_return_period"] = float(gv["return_period_yr"])
                                if gv.get("scaling_exponent_n") is not None:
                                    upd_idf["drain_gev_use_direct_n"] = True
                                    upd_idf["drain_gev_direct_n"] = float(gv["scaling_exponent_n"])
                                else:
                                    upd_idf["drain_gev_use_direct_n"] = False
                                if gv.get("n_long_duration_exponent") is not None:
                                    upd_idf["drain_gev_use_n_long"] = True
                                    upd_idf["drain_gev_n_long"] = float(gv["n_long_duration_exponent"])
                            if isinstance(parsed_idf.get("subhourly_scaling"), dict):
                                sub_p = parsed_idf["subhourly_scaling"]
                                upd_idf["drain_sub_enabled"] = bool(sub_p.get("enabled", True))
                                pr_p = str(sub_p.get("regional_preset") or "custom").strip().lower()
                                upd_idf["drain_sub_preset"] = pr_p if pr_p in BONACCORSO_2020_SICILY_SUBREGIONS else "custom"
                                if sub_p.get("beta_1") is not None:
                                    upd_idf["drain_beta1"] = float(sub_p["beta_1"])
                                if sub_p.get("beta_2") is not None:
                                    upd_idf["drain_beta2"] = float(sub_p["beta_2"])
                                if sub_p.get("p60_med_mm") is not None or sub_p.get("mu_1h_mm") is not None:
                                    p60_p = float(sub_p.get("p60_med_mm", sub_p.get("mu_1h_mm")))
                                    upd_idf["drain_p60_med"] = p60_p
                                    upd_idf["drain_mu1h"] = p60_p
                            if isinstance(parsed_idf.get("sampling_adjustment"), dict):
                                saf_p = resolve_sampling_adjustment(parsed_idf["sampling_adjustment"])
                                upd_idf["drain_saf_preset"] = saf_p["preset"]
                                upd_idf["drain_saf_factor"] = float(saf_p["factor"])
                                upd_idf["drain_saf_apply_p60"] = bool(saf_p["apply_saf_to_p60_med"])
                            if parsed_idf.get("wave_celerity_factor") is not None:
                                upd_idf["drain_wave_celerity_factor"] = float(parsed_idf["wave_celerity_factor"])
                            st.session_state["_pending_state_updates"] = upd_idf
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="Drainage IDF file error")
            with ib2:
                if not st.session_state["drain_idf_manual_unlocked"]:
                    if st.button("Enter / edit manually", icon=":material/edit:", key="btn_unlock_drain_idf_manual", width="stretch"):
                        prov_copy = dict(st.session_state["data_provenance"])
                        prov_copy["drainage_idf"] = {"source": "Manual_User_Entry", "timestamp_utc": data_acquisition._utc_now_iso()}
                        st.session_state["_pending_state_updates"] = {
                            "drain_idf_manual_unlocked": True,
                            "drain_idf_source_label": "Manual interactive entry (unlocked)",
                            "data_provenance": prov_copy,
                        }
                        st.rerun()
                else:
                    if st.button("Lock IDF inputs", icon=":material/lock:", key="btn_lock_drain_idf_manual", width="stretch"):
                        st.session_state["_pending_state_updates"] = {"drain_idf_manual_unlocked": False}
                        st.rerun()

            idf_locked = not bool(st.session_state["drain_idf_manual_unlocked"])
            st.selectbox(
                "IDF mode",
                options=["power_law", "gev_simple_scaling", "direct_idf"],
                key="drain_idf_mode",
                disabled=idf_locked,
            )
            active_idf_mode = st.session_state["drain_idf_mode"]

            if active_idf_mode in {"power_law", "gev_simple_scaling"}:
                if active_idf_mode == "power_law":
                    pl1, pl2 = st.columns(2)
                    with pl1:
                        st.number_input("IDF scale a(T)", min_value=0.1, step=5.0, format="%.2f", key="drain_a_param", disabled=idf_locked)
                    with pl2:
                        st.number_input("IDF exponent n(T) in (0, 1]", min_value=0.05, max_value=1.0, step=0.05, format="%.3f", key="drain_n_exp", disabled=idf_locked)
                    st.checkbox("Enable sub-hourly scaling beta = beta_1 * P60_med^beta_2", key="drain_sub_enabled", disabled=idf_locked)
                    show_subhourly_panel = bool(st.session_state["drain_sub_enabled"])
                else:
                    g1, g2, g3, g4 = st.columns(4)
                    with g1:
                        st.number_input("GEV location mu_1h (mm)", min_value=0.1, step=1.0, format="%.2f", key="drain_gev_mu1h", disabled=idf_locked)
                    with g2:
                        st.number_input("GEV scale sigma_1h (mm)", min_value=0.1, step=0.5, format="%.2f", key="drain_gev_sigma1h", disabled=idf_locked)
                    with g3:
                        st.number_input(
                            "GEV shape xi_1h",
                            step=0.02,
                            format="%.3f",
                            key="drain_gev_xi1h",
                            disabled=idf_locked,
                            help="Hosking & Wallis (1993) sign convention in Bonaccorso et al. (2020) Eq. (8): xi > 0 heavy-tailed Frechet, xi = 0 Gumbel limit, xi < 0 bounded Weibull.",
                        )
                    with g4:
                        st.number_input("Return period T (yr)", min_value=1.01, step=1.0, format="%.1f", key="drain_gev_return_period", disabled=idf_locked)

                    gn1, gn2 = st.columns(2)
                    with gn1:
                        st.checkbox("Use direct gauged scaling exponent n", key="drain_gev_use_direct_n", disabled=idf_locked)
                        if st.session_state["drain_gev_use_direct_n"]:
                            st.number_input("Direct scaling exponent n in (0, 1]", min_value=0.05, max_value=1.0, step=0.02, format="%.3f", key="drain_gev_direct_n", disabled=idf_locked)
                    with gn2:
                        st.checkbox("Override exponent for t_c > 60 min", key="drain_gev_use_n_long", disabled=idf_locked)
                        if st.session_state["drain_gev_use_n_long"]:
                            st.number_input("Long-duration exponent n_long in (0, 1]", min_value=0.05, max_value=1.0, step=0.02, format="%.3f", key="drain_gev_n_long", disabled=idf_locked)
                    show_subhourly_panel = not bool(st.session_state["drain_gev_use_direct_n"])

                if show_subhourly_panel:
                    st.selectbox(
                        "Bonaccorso (2020) Sicily sub-region preset (opt-in)",
                        options=["custom", "sicily_ne_se", "sicily_ce_w", "sicily_cw"],
                        format_func=_format_sicily_preset,
                        key="drain_sub_preset",
                        on_change=_on_drain_preset_change,
                        disabled=idf_locked,
                        help="Select a Sicily Fig. 4 sub-region geographically, or keep Custom (location-agnostic).",
                    )
                    preset_active = str(st.session_state.get("drain_sub_preset") or "custom").strip().lower()
                    beta_fields_locked = idf_locked or (preset_active != "custom")
                    sh1, sh2, sh3 = st.columns(3)
                    with sh1:
                        st.number_input("beta_1", min_value=0.01, step=0.01, format="%.3f", key="drain_beta1", disabled=beta_fields_locked)
                    with sh2:
                        st.number_input("beta_2", step=0.005, format="%.3f", key="drain_beta2", disabled=beta_fields_locked)
                    with sh3:
                        st.number_input(
                            "P60_med (mm)",
                            min_value=1.0,
                            step=1.0,
                            format="%.1f",
                            key="drain_p60_med",
                            disabled=idf_locked,
                            help="Median (50th percentile) 1-hour annual maximum rainfall depth in mm (Bonaccorso et al., 2020 Fig. 5 domain: 20–45 mm).",
                        )

                saf_c1, saf_c2, saf_c3 = st.columns([1.4, 0.8, 0.9], vertical_alignment="bottom")
                with saf_c1:
                    st.selectbox(
                        "Morbidelli (2017) SAF gauge correction",
                        options=["none", "wos_60min_fixed", "sias_10min_moving", "custom"],
                        format_func=_format_saf_preset,
                        key="drain_saf_preset",
                        on_change=_on_drain_saf_preset_change,
                        disabled=idf_locked,
                    )
                saf_custom_locked = idf_locked or (st.session_state.get("drain_saf_preset") != "custom")
                with saf_c2:
                    st.number_input("SAF factor", min_value=0.5, step=0.01, format="%.3f", key="drain_saf_factor", disabled=saf_custom_locked)
                with saf_c3:
                    st.checkbox("Apply SAF to P60_med", key="drain_saf_apply_p60", disabled=idf_locked)

                # Live preview of h(1h, T) and sub-hourly beta + domain warnings
                try:
                    saf_prev = resolve_sampling_adjustment({
                        "preset": st.session_state["drain_saf_preset"],
                        "factor": st.session_state["drain_saf_factor"],
                        "apply_saf_to_p60_med": st.session_state["drain_saf_apply_p60"],
                    })
                    preview_parts = []
                    if active_idf_mode == "gev_simple_scaling":
                        h1_raw = compute_gev_1h_quantile_mm(
                            st.session_state["drain_gev_mu1h"],
                            st.session_state["drain_gev_sigma1h"],
                            st.session_state["drain_gev_xi1h"],
                            st.session_state["drain_gev_return_period"],
                        )
                        h1_adj = h1_raw * saf_prev["factor"]
                        preview_parts.append(f"h(1h, T={st.session_state['drain_gev_return_period']:.1f} yr) = {h1_adj:.2f} mm (raw {h1_raw:.2f} mm)")
                    if show_subhourly_panel:
                        pr_key = None if st.session_state["drain_sub_preset"] == "custom" else st.session_state["drain_sub_preset"]
                        sub_prev = resolve_subhourly_scaling_params(
                            {
                                "regional_preset": pr_key,
                                "beta_1": st.session_state["drain_beta1"] if pr_key is None else None,
                                "beta_2": st.session_state["drain_beta2"] if pr_key is None else None,
                                "p60_med_mm": st.session_state["drain_p60_med"],
                            },
                            saf_factor=saf_prev["factor"],
                            apply_saf_to_p60_med=saf_prev["apply_saf_to_p60_med"],
                        )
                        preview_parts.append(f"Computed beta = {sub_prev['beta']:.4f} (P60_med,eff = {sub_prev['p60_med_adjusted_mm']:.2f} mm)")
                        for adv in sub_prev["advisories"]:
                            if adv["severity"] == "warning":
                                st.warning(adv["message"], title="Sub-hourly calibration domain notice", icon=":material/warning:")
                    if preview_parts:
                        st.caption(" | ".join(preview_parts))
                except ValueError as exc:
                    st.warning(str(exc), title="Invalid IDF / scaling parameter", icon=":material/error:")
            else:
                if idf_locked:
                    st.dataframe(
                        st.session_state["drain_idf_df"],
                        width="stretch",
                        hide_index=True,
                        alt="Active direct IDF rainfall duration and intensity lookup table",
                    )
                else:
                    edited_idf = st.data_editor(
                        st.session_state["drain_idf_df"],
                        width="stretch",
                        num_rows="dynamic",
                        hide_index=True,
                        alt="Editable direct IDF rainfall duration and intensity table",
                        key="drain_idf_editor",
                    )
                    st.session_state["drain_idf_df"] = edited_idf
                    if data_editor_has_edits("drain_idf_editor"):
                        st.session_state["_drain_cfg_dirty_this_rerun"] = True
                di1, di2 = st.columns(2)
                with di1:
                    st.selectbox("Interpolation", options=["log_log", "linear"], key="drain_idf_interp", disabled=idf_locked)
                with di2:
                    st.selectbox("Out-of-range policy", options=["error", "clamp"], key="drain_idf_oor", disabled=idf_locked)

            st.markdown("**Runoff & infiltration method**")
            rm1, rm2, rm3, rm4 = st.columns(4)
            with rm1:
                st.selectbox("Runoff mode", options=["scs_cn", "rational_phi"], key="drain_runoff_mode")
            with rm2:
                st.number_input("Initial abstraction lambda", min_value=0.0, step=0.05, format="%.2f", key="drain_scs_lambda")
            with rm3:
                st.number_input("Entry time t_entry (min)", min_value=0.5, step=1.0, format="%.1f", key="drain_entry_time_min")
            with rm4:
                st.number_input(
                    "Wave celerity factor",
                    min_value=0.1,
                    step=0.1,
                    format="%.2f",
                    key="drain_wave_celerity_factor",
                    help="Conduit flood-wave celerity multiplier c_w in t_c = t_entry + sum(L / (60 * c_w * v)). Use 1.0 (standard mean velocity) or 1.5 (Becciu et al., 1997).",
                )
            st.checkbox("Derive equivalent SCS CN when using rational_phi", key="drain_derive_cn")

            with st.expander("Optional GIS land-use + HSG lookup table & citation", expanded=False):
                st.text_input("Documented lookup citation (required if using GIS landuse_hsg)", key="drain_lookup_citation")
                st.text_area("Lookup table JSON (`{land_use: {A: val, B: val, C: val, D: val}}`)", key="drain_lookup_json", height=80)

    with dcol2:
        with st.container(border=True):
            st.subheader("Catchment manholes & collector DAG (file upload or manual entry)", anchor=False)
            st.caption(f"Active drainage network source: **{st.session_state['drain_net_source_label']}**")
            up_dnet = st.file_uploader(
                "Upload drainage catchments & reaches (.csv, .xlsx, .json, .yaml)",
                type=["csv", "xlsx", "json", "yaml", "yml"],
                key="drain_net_uploader",
            )
            nb1, nb2 = st.columns(2)
            with nb1:
                if up_dnet is not None:
                    if st.button("Load & validate catchment file", icon=":material/upload_file:", key="btn_apply_drain_net", type="primary", width="stretch"):
                        try:
                            parsed_dn = data_acquisition.parse_drainage_catchment_file(up_dnet.name, up_dnet.getvalue())
                            prov_copy = dict(st.session_state["data_provenance"])
                            prov_copy["drainage_catchments"] = parsed_dn["provenance"]
                            upd_dn: Dict[str, Any] = {
                                "drain_nodes_df": pd.DataFrame(parsed_dn["nodes"]),
                                "drain_net_manual_unlocked": False,
                                "drain_net_source_label": f"Uploaded file `{up_dnet.name}`",
                                "data_provenance": prov_copy,
                            }
                            if parsed_dn["reaches"]:
                                upd_dn["drain_reaches_df"] = pd.DataFrame(parsed_dn["reaches"])
                            st.session_state["_pending_state_updates"] = upd_dn
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc), title="Drainage catchment file error")
            with nb2:
                if not st.session_state["drain_net_manual_unlocked"]:
                    if st.button("Enter / edit manually", icon=":material/edit:", key="btn_unlock_drain_net_manual", width="stretch"):
                        prov_copy = dict(st.session_state["data_provenance"])
                        prov_copy["drainage_catchments"] = {"source": "Manual_User_Entry", "timestamp_utc": data_acquisition._utc_now_iso()}
                        st.session_state["_pending_state_updates"] = {
                            "drain_net_manual_unlocked": True,
                            "drain_net_source_label": "Manual interactive entry (unlocked)",
                            "data_provenance": prov_copy,
                        }
                        st.rerun()
                else:
                    if st.button("Lock catchment tables", icon=":material/lock:", key="btn_lock_drain_net_manual", width="stretch"):
                        st.session_state["_pending_state_updates"] = {"drain_net_manual_unlocked": False}
                        st.rerun()

            net_locked = not bool(st.session_state["drain_net_manual_unlocked"])
            st.markdown("**Manholes, outfalls & subcatchment runoff parameters (explicit CN / phi)**")
            if net_locked:
                st.dataframe(
                    st.session_state["drain_nodes_df"],
                    width="stretch",
                    hide_index=True,
                    alt="Active drainage manholes, outfalls, ground elevations, catchment areas, explicit runoff values, and populations",
                )
            else:
                edited_dn = st.data_editor(
                    st.session_state["drain_nodes_df"],
                    width="stretch",
                    num_rows="dynamic",
                    hide_index=True,
                    alt="Editable drainage manholes, outfalls, ground elevations, catchment areas, explicit runoff values, and populations",
                    key="drain_nodes_editor",
                )
                st.session_state["drain_nodes_df"] = edited_dn
                if data_editor_has_edits("drain_nodes_editor"):
                    st.session_state["_drain_cfg_dirty_this_rerun"] = True

            st.markdown("**Collector reaches (branched converging DAG)**")
            if net_locked:
                st.dataframe(
                    st.session_state["drain_reaches_df"],
                    width="stretch",
                    hide_index=True,
                    alt="Active drainage collector reaches defining upstream to downstream flow topology and lengths",
                )
            else:
                edited_dr = st.data_editor(
                    st.session_state["drain_reaches_df"],
                    width="stretch",
                    num_rows="dynamic",
                    hide_index=True,
                    alt="Editable drainage collector reaches defining upstream to downstream flow topology and lengths",
                    key="drain_reaches_editor",
                )
                st.session_state["drain_reaches_df"] = edited_dr
                if data_editor_has_edits("drain_reaches_editor"):
                    st.session_state["_drain_cfg_dirty_this_rerun"] = True

    with st.expander("Drainage hydraulic limits & commercial circular / box / egg conduit catalog", expanded=False):
        dc1, dc2, dc3, dc4 = st.columns(4)
        with dc1:
            st.number_input("Max filling ratio (y/D)", min_value=0.1, max_value=1.0, step=0.05, format="%.2f", key="drain_max_fill")
            st.number_input("Min cover depth (m)", min_value=0.0, step=0.1, format="%.2f", key="drain_min_cover")
        with dc2:
            st.number_input("Min velocity v_min (m/s)", min_value=0.0, step=0.1, format="%.2f", key="drain_v_min")
            st.number_input("DWF self-cleansing v_dwf,min (m/s)", min_value=0.0, step=0.05, format="%.2f", key="drain_v_dwf_min")
        with dc3:
            st.number_input("Max velocity v_max (m/s)", min_value=0.5, step=0.5, format="%.2f", key="drain_v_max")
            st.number_input("Max trench depth (m)", min_value=0.5, step=0.5, format="%.2f", key="drain_max_trench")
        with dc4:
            st.number_input("Min conduit slope (m/m)", min_value=0.0005, step=0.0005, format="%.4f", key="drain_min_slope")
            st.number_input("Max invert drop (m)", min_value=0.1, step=0.1, format="%.2f", key="drain_max_drop")
        dsw1, dsw2, dsw3, dsw4, dsw5 = st.columns([1.0, 1.0, 1.0, 1.1, 0.9], vertical_alignment="bottom")
        with dsw1:
            st.number_input("SWMM continuity tol. (%)", min_value=0.05, step=0.1, format="%.2f", key="drain_swmm_tol")
        with dsw2:
            st.checkbox("Prefer DWF self-cleansing (egg-shaped)", key="drain_prefer_dwf")
        with dsw3:
            st.checkbox("Allow node flooding (default false)", key="drain_allow_flood")
        with dsw4:
            st.selectbox(
                "Drainage friction law",
                options=["manning_strickler", "colebrook_white"],
                format_func=lambda v: "Manning–Strickler" if v == "manning_strickler" else "Colebrook–White (Butler Ch. 7)",
                key="drain_hydraulic_formula",
            )
        with dsw5:
            st.number_input(
                "Climate change allowance CCA",
                min_value=0.50,
                max_value=2.50,
                step=0.05,
                format="%.2f",
                key="drain_climate_change_factor",
                help="Multiplier on design rainfall intensity/depth (1.00 = stationary IDF; Butler Ch. 4 & 10).",
            )

        st.markdown("**SWMM 5.2 storm input mode & design hyetograph (Exercise #3)**")
        sm1, sm2, sm3, sm4, sm5 = st.columns(5)
        with sm1:
            st.selectbox(
                "SWMM storm mode",
                options=["direct_inflow", "hyetograph_subcatchments"],
                key="drain_swmm_storm_mode",
            )
        with sm2:
            st.selectbox("Hyetograph shape", options=["triangular", "chicago"], key="drain_design_storm_shape")
        with sm3:
            st.number_input("Duration (min)", min_value=4.0, step=2.0, format="%.0f", key="drain_design_storm_dur_min")
        with sm4:
            st.number_input("Step dt (min)", min_value=1.0, step=1.0, format="%.0f", key="drain_design_storm_dt_min")
        with sm5:
            st.number_input("Total depth P (mm)", min_value=1.0, step=1.0, format="%.1f", key="drain_design_storm_depth_mm")

        edited_dcat = st.data_editor(
            st.session_state["drain_catalog_df"],
            width="stretch",
            num_rows="dynamic",
            hide_index=True,
            alt="Editable commercial circular, rectangular box, and egg-shaped drainage conduit catalog with Manning n or Strickler ks",
            key="drain_catalog_editor",
        )
        st.session_state["drain_catalog_df"] = edited_dcat
        if data_editor_has_edits("drain_catalog_editor"):
            st.session_state["_drain_cfg_dirty_this_rerun"] = True

    if snapshot is not None and not st.session_state.get("_drain_cfg_dirty_this_rerun", False):
        drain_cfg_live = snapshot.drainage_cfg
        drain_warns_live = snapshot.drainage_parse_warnings
        drain_val_live = snapshot.drainage_state
    else:
        drain_cfg_live, drain_warns_live = build_drainage_config_from_state()
        drain_val_live = evaluate_live_drainage_validation(drain_cfg_live, active_mode)
    for dw in drain_warns_live:
        st.warning(dw)
    if drain_val_live["ok"]:
        st.success(
            f"Module B DAG, zero-assumption runoff guard, and conduit catalog validated "
            f"({drain_val_live['node_count']} nodes, {drain_val_live['reach_count']} reaches).",
            icon=":material/check_circle:",
        )
        if st.button("Compare Circular vs. Egg-Shaped DWF self-cleansing", icon=":material/compare_arrows:", key="btn_cmp_circ_egg"):
            try:
                cmp_res = drainage.compare_circular_vs_egg_dwf(drain_cfg_live)
                cc1, cc2, cc3 = st.columns(3)
                cc1.metric(
                    "Circular avg DWF v",
                    f"{cmp_res['circular']['avg_dwf_velocity_mps']:.3f} m/s",
                    f"{cmp_res['circular']['dwf_pass_count']}/{cmp_res['circular']['reach_count']} pass",
                    border=True,
                )
                cc2.metric(
                    "Egg-shaped avg DWF v",
                    f"{cmp_res['egg']['avg_dwf_velocity_mps']:.3f} m/s",
                    f"{cmp_res['egg']['dwf_pass_count']}/{cmp_res['egg']['reach_count']} pass",
                    border=True,
                )
                cc3.metric(
                    "Egg hydraulic gain",
                    f"{cmp_res['egg_velocity_gain_mps']:+.3f} m/s",
                    f"τ₀ {cmp_res['egg_shear_gain_pa']:+.2f} Pa",
                    border=True,
                )
            except Exception as exc_cmp:
                st.warning(f"Circular vs Egg comparison unavailable: {exc_cmp}")
    else:
        st.error(drain_val_live["error"], title="Module B validation gate", icon=":material/error:")
