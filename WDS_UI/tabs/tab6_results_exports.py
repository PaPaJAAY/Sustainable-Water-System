"""Tab 6 renderer — Executive Results Dashboard, mode-aware diagnostics & deliverables."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import altair as alt
import pandas as pd
import streamlit as st

import data_acquisition
import hydraulics_sizing
import report_builder
import water_cycle
from hydraulics.demographics import build_sii_governance_audit
from services import MODE_DRAINAGE_ONLY, MODE_FULL_CYCLE, MODE_WDS_ONLY, _cached_build_run_kmz
from spatial.siptas import build_siptas_compatible_geojson
from viz import build_drainage_trunk_plotly_figure, build_wds_hgl_plotly_figure


def _render_executive_summary_header(
    proj_info: Dict[str, Any],
    run_mode_lbl: str,
    active_run_dir: Optional[Path],
    mod_a_pass: bool,
    mod_b_pass: bool,
    qa_data: Optional[Dict[str, Any]],
    drain_data: Optional[Dict[str, Any]],
    deliverables: Dict[str, Any],
) -> None:
    """Render project caption, overall compliance banner, 4-column KPI strip, and primary download bar."""
    st.caption(
        f"Project: **{proj_info.get('municipality', '')}** ({proj_info.get('crs_epsg', '')}) · "
        f"Workflow: `{run_mode_lbl}` · Run folder: `{active_run_dir}`"
    )

    if mod_a_pass and mod_b_pass:
        st.success(
            "All active Module A and/or Module B hydraulic, bridge, and EPA SWMM 5.2 verification gates passed.",
            title="Master compliance: PASS",
            icon=":material/verified:",
        )
    else:
        st.warning(
            "One or more verification gates require engineering review.",
            title="Master compliance: REVIEW",
            icon=":material/warning:",
        )

    k1, k2, k3, k4 = st.columns(4)
    if qa_data and drain_data:
        qa = qa_data["qa"]
        zones_n = len(qa_data.get("zoning_summary", {}).get("zones", []))
        prvs_n = len(qa_data.get("zoning_summary", {}).get("prvs", []))
        d_sol = drain_data["solved"]
        d_sw = drain_data["swmm_verification"]
        max_yd = max((r["filling_ratio"] for r in d_sol["reaches"]), default=0.0)
        k1.metric(
            "Peak pressure range",
            f"{qa['remediated_peak_p_min_m']}–{qa['remediated_peak_p_max_m']} m",
            f"{qa['remediated_peak_violations']} violations",
            border=True,
            height="stretch",
        )
        k2.metric(
            "PRVs & pressure zones",
            f"{prvs_n} PRVs · {zones_n} zones",
            f"Bypass {'PASS' if qa.get('bypass_audit_passed') else 'FAIL'}",
            border=True,
            height="stretch",
        )
        k3.metric(
            "Drainage reaches",
            f"{len(d_sol['reaches'])} reaches",
            f"Max y/D {max_yd:.2f} · {len(d_sw['flooded_nodes'])} flooded",
            border=True,
            height="stretch",
        )
        k4.metric(
            "SWMM 5.2 continuity",
            f"{qa['swmm_continuity_error_pct']}% / {d_sw['continuity_error_pct']}%",
            f"EPS |Δh| = {qa['eps_recovery_diff_m']} m",
            border=True,
            height="stretch",
        )
    elif qa_data:
        qa = qa_data["qa"]
        zones_n = len(qa_data.get("zoning_summary", {}).get("zones", []))
        prvs_n = len(qa_data.get("zoning_summary", {}).get("prvs", []))
        k1.metric(
            "Peak pressure range",
            f"{qa['remediated_peak_p_min_m']}–{qa['remediated_peak_p_max_m']} m",
            f"{qa['remediated_peak_violations']} violations",
            border=True,
            height="stretch",
        )
        k2.metric(
            "PRVs & pressure zones",
            f"{prvs_n} PRVs · {zones_n} zones",
            f"Calibration {qa.get('calibration_status', 'N/A')}",
            border=True,
            height="stretch",
        )
        k3.metric(
            "24h EPS tank recovery",
            f"{qa['eps_recovery_diff_m']} m",
            "PASS" if qa["eps_recovery_pass"] else "FAIL",
            border=True,
            height="stretch",
        )
        k4.metric(
            "SWMM 5.2 continuity",
            f"{qa['swmm_continuity_error_pct']}%",
            "PASS" if qa["swmm_continuity_pass"] else "FAIL",
            border=True,
            height="stretch",
        )
    elif drain_data:
        d_sol = drain_data["solved"]
        d_sw = drain_data["swmm_verification"]
        max_yd = max((r["filling_ratio"] for r in d_sol["reaches"]), default=0.0)
        max_v = max((r["velocity_mps"] for r in d_sol["reaches"]), default=0.0)
        k1.metric(
            "Drainage system",
            d_sol["system_type"].upper(),
            "Bridged" if (drain_data.get("wds_bridge") or {}).get("enabled") else "Standalone",
            border=True,
            height="stretch",
        )
        k2.metric(
            "Reaches sized",
            f"{len(d_sol['reaches'])} reaches",
            f"{len(d_sol['drop_manholes'])} drop manholes",
            border=True,
            height="stretch",
        )
        k3.metric(
            "Peak filling & velocity",
            f"y/D {max_yd:.3f}",
            f"v_max {max_v:.2f} m/s",
            border=True,
            height="stretch",
        )
        k4.metric(
            "SWMM 5.2 continuity",
            f"{d_sw['continuity_error_pct']}%",
            f"{len(d_sw['flooded_nodes'])} flooded nodes",
            border=True,
            height="stretch",
        )

    if deliverables["zip_bytes"] is not None:
        b_col1, b_col2 = st.columns(2)
        with b_col1:
            if deliverables["kmz_bytes"] is not None:
                st.download_button(
                    "Download Google Earth (.kmz)",
                    icon=":material/public:",
                    data=deliverables["kmz_bytes"],
                    file_name=deliverables["kmz_filename"],
                    mime="application/vnd.google-earth.kmz",
                    width="stretch",
                    key="dl_google_earth_kmz",
                )
            else:
                st.button(
                    "Download Google Earth (.kmz)",
                    icon=":material/public:",
                    disabled=True,
                    width="stretch",
                    key="dl_google_earth_kmz_disabled",
                )
        with b_col2:
            st.download_button(
                "Download all deliverables (.zip)",
                icon=":material/folder_zip:",
                data=deliverables["zip_bytes"],
                file_name=deliverables["zip_filename"],
                mime="application/zip",
                type="primary",
                width="stretch",
                key="dl_unified_zip",
            )

        kmz_summary = deliverables["kmz_summary"]
        if kmz_summary is not None:
            kc = kmz_summary["counts"]
            st.caption(
                f"Google Earth KMZ (`{deliverables['kmz_filename']}`, {kmz_summary['size_bytes'] / 1024:.1f} KB, "
                f"{kmz_summary['source_crs']} -> WGS84): "
                f"{kc['sources']} source(s), {kc['tanks']} tank(s), {kc['prvs']} PRV(s), "
                f"{kc['zones']} zone(s) / {kc['junctions']} junctions, {kc['pipes']} pipes, "
                f"{kc['critical_facilities']} critical POI(s)"
                + (f", {kc['drainage_reaches']} drainage reaches" if kc.get("drainage_reaches") else "")
                + "."
            )
        elif deliverables["kmz_error"]:
            st.caption(f"Google Earth KMZ unavailable for this run: {deliverables['kmz_error']}")


def _render_overview_subtab(
    master_rows: List[Dict[str, Any]],
    qa_data: Optional[Dict[str, Any]],
    drain_data: Optional[Dict[str, Any]],
    master_data: Optional[Dict[str, Any]],
    proj_info: Dict[str, Any],
    active_run_dir: Optional[Path],
    wds_run_dir: Optional[Path],
) -> None:
    """Render master QA/QC scorecard, baseline lock & delta comparison, and provenance audit."""
    st.subheader("Master urban water cycle QA/QC compliance scorecard", anchor=False)
    st.dataframe(
        pd.DataFrame(master_rows),
        width="stretch",
        hide_index=True,
        alt="Unified master QA/QC compliance matrix summarizing Module A pressurized WDS, automated sanitary bridge, and Module B drainage verification gates",
    )

    if qa_data:
        with st.container(border=True):
            st.subheader("Baseline benchmark snapshot & scenario delta comparison", anchor=False)
            bl_c1, bl_c2, bl_c3 = st.columns([1.25, 0.75, 1.4], vertical_alignment="center")
            with bl_c1:
                if st.button(
                    "Lock Current Run as Baseline Benchmark",
                    icon=":material/lock:",
                    key="btn_lock_baseline",
                    type="primary",
                    width="stretch",
                ):
                    snap_lbl = f"{proj_info.get('municipality', 'Baseline')} ({datetime.now().strftime('%H:%M:%S')})"
                    snap_payload = {
                        "label": snap_lbl,
                        "locked_timestamp_utc": data_acquisition._utc_now_iso(),
                        "run_dir": str(active_run_dir) if active_run_dir else "",
                        "metrics": hydraulics_sizing.extract_run_benchmark_metrics(qa_data, label=snap_lbl),
                    }
                    if active_run_dir and active_run_dir.exists():
                        (active_run_dir / "baseline_snapshot.json").write_text(
                            json.dumps(snap_payload, indent=2), encoding="utf-8"
                        )
                    if wds_run_dir and wds_run_dir.exists() and wds_run_dir != active_run_dir:
                        (wds_run_dir / "baseline_snapshot.json").write_text(
                            json.dumps(snap_payload, indent=2), encoding="utf-8"
                        )
                    st.session_state["_pending_state_updates"] = {"baseline_snapshot": snap_payload}
                    st.rerun()
            with bl_c2:
                if st.button(
                    "Clear Baseline",
                    icon=":material/lock_open:",
                    key="btn_clear_baseline",
                    width="stretch",
                    disabled=st.session_state.get("baseline_snapshot") is None,
                ):
                    st.session_state["_pending_state_updates"] = {"baseline_snapshot": None}
                    st.rerun()
            with bl_c3:
                cur_snap = st.session_state.get("baseline_snapshot")
                if isinstance(cur_snap, dict):
                    st.success(
                        f"Locked baseline: **{cur_snap.get('label', 'Baseline')}**",
                        icon=":material/bookmark_added:",
                    )
                else:
                    st.caption("Lock this run before modifying floating population, PRVs, or N-1 contingencies to compare deltas side by side.")

            active_delta_cmp = None
            if isinstance(st.session_state.get("baseline_snapshot"), dict):
                active_delta_cmp = hydraulics_sizing.build_baseline_comparison_table(
                    st.session_state["baseline_snapshot"], qa_data
                )
            elif isinstance(qa_data.get("baseline_comparison"), dict):
                active_delta_cmp = qa_data["baseline_comparison"]

            if active_delta_cmp and active_delta_cmp.get("rows"):
                st.markdown(f"**Baseline vs. Current Scenario Delta Table** (`{active_delta_cmp.get('baseline_label', 'Locked Baseline')}`)")
                delta_disp_rows = [
                    {
                        "Metric": r["Metric"],
                        "Unit": r["Unit"],
                        "Baseline": "N/A" if r["Baseline"] is None else r["Baseline"],
                        "Current": "N/A" if r["Current"] is None else r["Current"],
                        "Delta": "N/A" if r["Delta"] is None else f"{r['Delta']:+}",
                        "Delta (%)": "N/A" if r["Delta_Pct"] is None else f"{r['Delta_Pct']:+.2f}%",
                    }
                    for r in active_delta_cmp["rows"]
                ]
                st.dataframe(
                    pd.DataFrame(delta_disp_rows),
                    width="stretch",
                    hide_index=True,
                    alt="Side-by-side Baseline vs Current Scenario Delta comparison of municipal demand, storage volume, PRV zones, pressures, network geometry, and N-1 resilience",
                )

    unified_prov = (
        (master_data or {}).get("data_provenance")
        or (qa_data or {}).get("data_provenance")
        or (drain_data or {}).get("data_provenance")
    )
    if unified_prov:
        with st.expander("Data & GIS provenance audit ledger", icon=":material/fact_check:", expanded=False):
            st.json(unified_prov)


def _render_hydraulics_subtab(qa_data: Dict[str, Any], wds_run_dir: Path, proj_info: Dict[str, Any]) -> None:
    """Render Module A hydraulic diagnostics, longitudinal HGL profile, zoning, charts, and figures."""
    qa = qa_data["qa"]
    sizing = qa_data["sizing"]
    synthesis_audit = qa_data.get("synthesis_audit")
    zoning_audit = qa_data.get("zoning_audit", {})
    cal_sum = qa_data.get("calibration_summary", {})
    zones_list = qa_data.get("zoning_summary", {}).get("zones", [])
    prvs_list = qa_data.get("zoning_summary", {}).get("prvs", [])

    s1, s2, s3, s4, s5, s6 = st.columns(6)
    s1.metric("Calibration", qa.get("calibration_status", "N/A"), f"{qa.get('calibration_iterations', 0)} iter", border=True, height="stretch")
    s2.metric("Bypass audit", "PASS" if qa.get("bypass_audit_passed") else "FAIL", border=True, height="stretch")
    s3.metric("Peak pressure", f"{qa['remediated_peak_p_min_m']}–{qa['remediated_peak_p_max_m']} m", f"{qa['remediated_peak_violations']} viol.", border=True, height="stretch")
    s4.metric("Min pressure", f"{qa['remediated_min_p_min_m']}–{qa['remediated_min_p_max_m']} m", f"{qa['remediated_min_violations']} viol.", border=True, height="stretch")
    s5.metric("24h EPS recovery", f"{qa['eps_recovery_diff_m']} m", "PASS" if qa["eps_recovery_pass"] else "FAIL", border=True, height="stretch")
    s6.metric("SWMM continuity", f"{qa['swmm_continuity_error_pct']}%", "PASS" if qa["swmm_continuity_pass"] else "FAIL", border=True, height="stretch")

    mod_a_sigma = float(sizing.get("dem_vertical_uncertainty_m", 0.0))
    mod_a_sigma_basis = str(sizing.get("dem_uncertainty_basis", "none_specified"))
    mod_a_bc_cnt = int(
        (synthesis_audit or {}).get("boundary_clipped_node_count", st.session_state.get("boundary_clipped_node_count", 0))
    )
    mod_a_reg_std = str((qa_data.get("data_provenance") or {}).get("regulatory_standard") or "Custom / Unspecified")
    st.caption(
        f"Active DEM uncertainty sigma_DEM: **{mod_a_sigma:.2f} m** (`{mod_a_sigma_basis}`) · "
        f"Boundary-clipped nodes: **{mod_a_bc_cnt}** · "
        f"Regulatory standard provenance: **{mod_a_reg_std}**"
    )

    iwa_leak = qa.get("iwa_leakage_audit")
    if isinstance(iwa_leak, dict):
        with st.container(border=True):
            st.markdown("**IWA / Twort Pressure–Leakage Management Impact (UARL, N1 = 1.0)**")
            lk1, lk2, lk3 = st.columns(3)
            lk1.metric(
                "Mean pressure (base -> PRV)",
                f"{iwa_leak.get('baseline_mean_p_m', qa.get('baseline_p_mean_m', 'N/A'))} → {iwa_leak.get('remediated_mean_p_m', qa.get('remediated_peak_p_mean_m', 'N/A'))} m",
                "PRV zoning effect",
                border=True,
                height="stretch",
            )
            lk2.metric(
                "Estimated leakage reduction",
                f"{iwa_leak.get('pressure_leakage_reduction_pct', 0.0):.1f}%",
                f"Post-PRV loss ~{iwa_leak.get('estimated_post_prv_loss_pct', 20.0):.1f}%",
                border=True,
                height="stretch",
            )
            lk3.metric(
                "UARL (base -> PRV)",
                f"{iwa_leak.get('uarl_baseline_m3_per_d', 0.0):.1f} → {iwa_leak.get('uarl_remediated_m3_per_d', 0.0):.1f} m³/d",
                f"{iwa_leak.get('mains_length_km', 0.0):.2f} km mains",
                border=True,
                height="stretch",
            )

    with st.expander(
        "Italian SII governance (Legge Galli / ANEA 2007/01) & SIPTAS GIS export (optional)",
        icon=":material/account_balance:",
        expanded=False,
    ):
        alt_meta = st.session_state.get("altofonte_metadata") if isinstance(st.session_state.get("altofonte_metadata"), dict) else {}
        siptas_ref = alt_meta.get("siptas_reference") if isinstance(alt_meta.get("siptas_reference"), dict) else {}
        active_exec_mode = str(st.session_state.get("execution_mode") or "")
        sii_audit = build_sii_governance_audit(
            has_transmission=bool(st.session_state.get("exe1_last_result") or (st.session_state.get("transmission_cfg") or {}).get("enabled")),
            has_distribution=True,
            has_drainage=active_exec_mode == MODE_FULL_CYCLE,
            ato_name=alt_meta.get("ato"),
        )
        with st.container(horizontal=True):
            for seg_key, seg_label in (
                ("captazione_e_adduzione", "Captazione & adduzione"),
                ("distribuzione_acqua_potabile", "Distribuzione"),
                ("raccolta_e_smaltimento_acque_reflue", "Raccolta & smaltimento reflue"),
            ):
                covered = bool(sii_audit["sii_segments"][seg_key])
                st.badge(
                    seg_label,
                    icon=":material/check_circle:" if covered else ":material/radio_button_unchecked:",
                    color="green" if covered else "gray",
                )
        st.caption(
            f"**{sii_audit['source']}** — "
            f"Tariff revision cycle: **{sii_audit['governance_checklist']['tariff_revision_cycle_years']} years** · "
            f"Full integrated SII: **{'Yes' if sii_audit['is_full_integrated_sii'] else 'Partial'}**. "
            f"{sii_audit['notes']}"
        )

        proj_crs = str(proj_info.get("crs_epsg") or st.session_state.get("proj_crs_epsg") or "").strip()
        siptas_features: List[Dict[str, Any]] = []
        tank_x = st.session_state.get("gis_tank_x")
        tank_y = st.session_state.get("gis_tank_y")
        if tank_x is not None and tank_y is not None:
            try:
                tx_f, ty_f = float(tank_x), float(tank_y)
                if tx_f != 0.0 or ty_f != 0.0:
                    siptas_features.append({
                        "name": f"{proj_info.get('municipality', 'Project')} Head Tank",
                        "code": str(siptas_ref.get("hydrographic_basin_code") or ""),
                        "type": "Serbatoio",
                        "x": tx_f,
                        "y": ty_f,
                    })
            except (TypeError, ValueError):
                pass
        src_df = st.session_state.get("gis_sources_df")
        if isinstance(src_df, pd.DataFrame) and not src_df.empty:
            for _, row in src_df.iterrows():
                if pd.notna(row.get("x")) and pd.notna(row.get("y")):
                    siptas_features.append({
                        "name": str(row.get("id") or "Source"),
                        "code": str(siptas_ref.get("hydrogeological_basin_code") or ""),
                        "type": "Sorgente / Captazione",
                        "x": float(row["x"]),
                        "y": float(row["y"]),
                    })

        if proj_crs and siptas_features:
            try:
                siptas_fc = build_siptas_compatible_geojson(
                    siptas_features,
                    source_epsg=proj_crs,
                    layer_name="Corpi idrici",
                    reproject_to_ed50=True,
                )
                siptas_bytes = json.dumps(siptas_fc, indent=2, ensure_ascii=False).encode("utf-8")
                muni_slug = str(proj_info.get("municipality") or "project").strip().lower().replace(" ", "_")
                st.download_button(
                    label="Export SIPTAS-compatible GeoJSON (ED50 / EPSG:23033)",
                    icon=":material/download:",
                    data=siptas_bytes,
                    file_name=f"{muni_slug}_siptas_ed50.geojson",
                    mime="application/geo+json",
                    width="content",
                    key="dl_siptas_geojson",
                )
            except Exception as exc:
                st.caption(f"SIPTAS GeoJSON export unavailable for CRS `{proj_crs}`: {exc}")
        else:
            st.caption("Configure a projected metric CRS and at least one geolocated tank/source point to enable SIPTAS ED50 GeoJSON export.")

    tt_rep = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else None
    if tt_rep and tt_rep.get("enabled"):
        tt_eps_rep = qa.get("two_tank_eps_audit") or {}
        with st.container(border=True):
            st.markdown(
                f"**Two-Tank Supply Chain (`{tt_rep['spring_tank_id']} -> {tt_rep['adduction_pipe_id']} -> {tt_rep['head_tank_id']}`)**"
            )
            tr_c1, tr_c2, tr_c3, tr_c4 = st.columns(4)
            tr_c1.metric(
                f"Spring Tank ({tt_rep['spring_tank_id']})",
                f"z={tt_rep['spring_elev_m']:.2f} m",
                f"H={tt_rep['spring_head_m']:.2f} m | Q_g={tt_rep['q_adduction_lps']:.2f} L/s",
                border=True,
                height="stretch",
            )
            tr_c2.metric(
                f"Adduction ({tt_rep['adduction_pipe_id']})",
                f"DN{int(tt_rep['dn_mm'])} ({tt_rep['adduction_length_m']:.1f} m)",
                f"Di={tt_rep['di_mm']:.1f} mm | v={tt_rep['v_di_mps']:.3f} m/s",
                border=True,
                height="stretch",
            )
            tr_c3.metric(
                "Adduction Mode & Loss",
                tt_rep["transmission_mode"].upper(),
                f"Δhf={tt_rep['dh_total_clean_m']:.2f}/{tt_rep['dh_total_aged_m']:.2f} m | Margin {tt_rep['gravity_head_margin_clean_m']:+.2f} m",
                border=True,
                height="stretch",
            )
            tr_c4.metric(
                f"Head Tank ({tt_rep['head_tank_id']})",
                f"z_min={tt_rep['head_z_min_m']:.2f} m",
                f"EPS Q={tt_eps_rep.get('adduction_flow_max_lps', tt_rep['q_adduction_lps']):.2f} L/s | h={qa.get('eps_tank_min_m', 0):.2f}–{qa.get('eps_tank_max_m', 0):.2f} m",
                border=True,
                height="stretch",
            )

    if isinstance(qa_data.get("wds_hgl_profile"), dict) and qa_data["wds_hgl_profile"].get("stations"):
        hgl_prof = qa_data["wds_hgl_profile"]
        st.markdown(
            f"**WDS Critical-Path Hydraulic Grade Line** "
            f"(`{' -> '.join(hgl_prof['path_nodes'])}`, total length `{hgl_prof['total_distance_m']} m`, `{len(hgl_prof.get('prv_steps') or [])}` PRV step-down(s))"
        )
        hgl_fig = build_wds_hgl_plotly_figure(hgl_prof, municipality=proj_info.get("municipality", ""))
        if hgl_fig is not None:
            st.plotly_chart(
                hgl_fig,
                width="stretch",
                key="plotly_wds_longitudinal_hgl",
                alt="Interactive longitudinal hydraulic grade line showing ground elevation, allowable pressure envelope, static HGL, peak-hour piezometric HGL, and PRV step-downs along the WDS critical path",
            )

    zc1, zc2 = st.columns(2, gap="large")
    with zc1:
        st.markdown("**Pressure zones audit**")
        zone_rows = zoning_audit.get("zones") or [
            {
                "zone_index": idx + 1,
                "name": z.get("name"),
                "junction_count": len(z.get("junctions", [])),
                "elevation_min_m": z.get("elevation_min_m"),
                "elevation_max_m": z.get("elevation_max_m"),
                "target_hgl_m": z.get("target_hgl_m"),
            }
            for idx, z in enumerate(zones_list)
        ]
        if zone_rows:
            st.dataframe(
                pd.DataFrame(zone_rows),
                width="stretch",
                hide_index=True,
                alt="Elevation pressure zones showing junction counts, elevation spans, and target hydraulic grade lines",
            )
        else:
            st.info("Single unzoned elevation band.")

    with zc2:
        st.markdown("**Series PRV station schedule**")
        if prvs_list:
            prv_df = pd.DataFrame([
                {
                    "PRV ID": p.get("id"),
                    "Pipe": p.get("pipe_id"),
                    "Upstream": p.get("upstream_node"),
                    "Dummy Node": p.get("dummy_node"),
                    "Downstream": p.get("downstream_node"),
                    "DN (mm)": p.get("diameter_mm"),
                    "Setting (m)": p.get("setting_m"),
                    "Zone #": (p.get("zone_index", 0) + 1) if p.get("zone_index") is not None else "-",
                }
                for p in prvs_list
            ])
            st.dataframe(
                prv_df,
                width="stretch",
                hide_index=True,
                alt="Inserted series pressure reducing valve station locations, diameters, and calibrated downstream settings",
            )
        else:
            st.success("Zero PRV stations required — static pressures satisfy allowable bounds.")

    swmm_csv_path = wds_run_dir / "02_SWMM_Verification" / "epanet_vs_swmm_comparison.csv"
    ic1, ic2 = st.columns(2, gap="large")
    with ic1:
        st.markdown("**EPANET vs. EPA SWMM nodal head comparison**")
        if swmm_csv_path.exists():
            swmm_df = pd.read_csv(swmm_csv_path)
            ep_col = next((c for c in swmm_df.columns if "epanet" in c.lower() and "head" in c.lower()), None)
            sw_col = next((c for c in swmm_df.columns if "swmm" in c.lower() and "head" in c.lower()), None)
            node_col = swmm_df.columns[0]
            if ep_col and sw_col:
                melted = swmm_df[[node_col, ep_col, sw_col]].melt(id_vars=[node_col], var_name="Solver", value_name="Head (m)")
                sw_chart = (
                    alt.Chart(melted)
                    .mark_line(point=True)
                    .encode(
                        x=alt.X(f"{node_col}:N", sort=None, title="Node ID"),
                        y=alt.Y("Head (m):Q", scale=alt.Scale(zero=False)),
                        color="Solver:N",
                        tooltip=[node_col, "Solver", "Head (m)"],
                    )
                    .properties(height=250)
                )
                st.altair_chart(
                    sw_chart,
                    width="stretch",
                    alt="Comparison of nodal hydraulic heads simulated by EPANET 2.2 and EPA SWMM 5.2 across junctions",
                )
    with ic2:
        st.markdown("**Interactive 24-hour EPS tank level profile**")
        eps_series = qa.get("eps_series", [])
        if eps_series:
            eps_df = pd.DataFrame(eps_series)
            eps_chart = (
                alt.Chart(eps_df)
                .mark_line(point=True, strokeWidth=2.5, color="#1F4E79")
                .encode(
                    x=alt.X("time:N", sort=None, title="Simulation time (hrs)"),
                    y=alt.Y("level_m:Q", title="Tank water depth (m)", scale=alt.Scale(zero=False)),
                    tooltip=["time", "level_m", "head_m", "net_inflow_lps"],
                )
                .properties(height=250)
            )
            hmin_rule = alt.Chart(pd.DataFrame({"y": [sizing.get("tank_h_min_m", 0.0)]})).mark_rule(strokeDash=[4, 4], color="#DC2626").encode(y="y:Q")
            hmax_rule = alt.Chart(pd.DataFrame({"y": [sizing.get("tank_h_max_m", 4.0)]})).mark_rule(strokeDash=[4, 4], color="#16A34A").encode(y="y:Q")
            st.altair_chart(
                eps_chart + hmin_rule + hmax_rule,
                width="stretch",
                alt="24-hour extended period simulation tank water depth remaining between minimum and maximum operating levels",
            )

    with st.expander("Tank sizing, structural geometry, pump duty & calibration history", icon=":material/water_damage:", expanded=False):
        p1s = sizing.get("p1_sizing", {})
        tgeom = sizing.get("tank_geometry") or {"shape": "circular", "compartments": 1, "equivalent_diam_m": sizing.get("tank_diam_m")}
        sz_col1, sz_col2 = st.columns(2)
        with sz_col1:
            st.markdown("**Storage tank, structural geometry & demand mass balance**")
            geom_summary = (
                f"Rectangular (n={tgeom['compartments']}, {tgeom['aspect_ratio_mode']}): "
                f"l = {tgeom['width_l_m']} m × L = {tgeom['length_L_m']} m (L/l = {tgeom['length_to_width_ratio']})"
                if tgeom.get("shape") == "rectangular"
                else f"Circular (n={tgeom.get('compartments', 1)}): D_eq = {sizing.get('tank_diam_m')} m (D_comp = {tgeom.get('compartment_diam_m', sizing.get('tank_diam_m'))} m)"
            )
            st.dataframe(
                pd.DataFrame([
                    {"Metric": "Population P_res / P_f / P_tot (inhab)", "Value": f"{sizing.get('resident_population', '')} / {sizing.get('floating_population', 0)} / {sizing.get('total_population', '')}"},
                    {"Metric": "Q_avg Res / Float / Total (L/s)", "Value": f"{sizing.get('q_avg_res_lps', sizing.get('q_avg_lps'))} / {sizing.get('q_avg_float_lps', 0.0)} / {sizing.get('q_avg_lps')}"},
                    {"Metric": "Q_h,max / Q_h,min (L/s)", "Value": f"{sizing.get('q_h_max_lps')} / {sizing.get('q_h_min_lps')}"},
                    {"Metric": "Upstream Inflow Q_g (L/s)", "Value": f"{sizing.get('q_in_lps')} ({sizing.get('source_yield_basis') or sizing.get('inflow_basis')})"},
                    {"Metric": "V_bal / V_f / V_r (m³)", "Value": f"{sizing.get('v_bal_m3')} / {sizing.get('v_f_m3')} / {sizing.get('v_r_m3')}"},
                    {"Metric": "Active Total Volume V_tot (m³)", "Value": f"{sizing.get('v_tot_m3')} m³ in h_usable = {sizing.get('tank_h_usable_m')} m"},
                    {"Metric": "Dead / Gross Volume (m³)", "Value": f"{sizing.get('dead_storage_m3')} / {sizing.get('gross_tank_vol_m3')}"},
                    {"Metric": "Structural Tank Plan", "Value": geom_summary},
                    {"Metric": "EPANET Equivalent D / Init Level", "Value": f"D = {sizing.get('tank_diam_m')} m | h0 = {sizing.get('tank_init_level_m')} m ({sizing.get('initial_level_basis', '')})"},
                    *(
                        [{
                            "Metric": "6-Step Siting Window",
                            "Value": (
                                f"FEASIBLE {sizing['reservoir_siting_window']['valid_window_m']} m (margin +{sizing['reservoir_siting_window']['window_margin_m']} m)"
                                if sizing["reservoir_siting_window"]["single_zone_feasible"]
                                else f"MULTI-ZONE PRV REQUIRED (excess deficit {sizing['reservoir_siting_window']['excess_relief_deficit_m']} m)"
                            ),
                        }]
                        if sizing.get("reservoir_siting_window")
                        else []
                    ),
                ]),
                width="stretch",
                hide_index=True,
                alt="Storage tank balancing, firefighting, emergency, dead, gross volumes and structural tank plan dimensions",
            )
        with sz_col2:
            st.markdown(f"**Primary feed sizing (`{p1s.get('pipe_id', 'P1')}`) & pump duty**")
            st.dataframe(
                pd.DataFrame([
                    {"Metric": "Transmission Mode", "Value": f"{str(p1s.get('transmission_mode', 'gravity')).upper()} (pump_required={p1s.get('pump_required', False)})"},
                    {"Metric": "Source vs. Tank Top Head", "Value": f"H_source={p1s.get('source_head_m')} m vs H_tank,top={p1s.get('tank_top_head_m')} m"},
                    {"Metric": "Sizing Basis / Required D_calc", "Value": f"{p1s.get('sizing_basis')} | D_calc = {p1s.get('d_calc_mm')} mm"},
                    {"Metric": "Selected Pipe", "Value": f"DN{p1s.get('dn_mm'):g} (De={p1s.get('de_mm')} mm, s={p1s.get('s_mm')} mm, Di={p1s.get('di_mm')} mm, {p1s.get('material')})"},
                    {"Metric": "Velocity (Di / Nominal DN)", "Value": f"{p1s.get('v_di_mps')} m/s (Di) | {p1s.get('v_nom_mps')} m/s (DN)"},
                    {"Metric": "Nighttime Self-Cleansing", "Value": f"v_min = {p1s.get('v_min_mps', 'N/A')} m/s | pass={p1s.get('self_cleansing_pass', True)} (flushing={p1s.get('flushing_advisory', False)})"},
                    {"Metric": "Nominal Pressure Class (PN)", "Value": f"PN{p1s.get('pn_bar')} ({p1s.get('pn_rating_m')} m) — {p1s.get('pn_status', 'not_specified')}" if p1s.get("pn_bar") is not None else f"{p1s.get('pn_status', 'not_specified')}"},
                    {"Metric": "Clean / Minor / Aged Headloss", "Value": f"{p1s.get('dh_clean_m', 0.0)} m / {p1s.get('dh_minor_m', 0.0)} m (K={p1s.get('minor_loss_k', 0.0)}) / {p1s.get('dh_p1_rough_m')} m"},
                    {"Metric": "Pump Duty Point (TDH Clean / Aged)", "Value": f"Q={sizing.get('q_h_max_lps')} L/s | H_p={p1s.get('pump_head_m', 0.0)} m | H_p,aged={p1s.get('pump_head_aged_m', 0.0)} m"},
                    {"Metric": "Pump Shaft Power (Clean / Aged)", "Value": f"{p1s.get('pump_power_kw', 0.0)} kW / {p1s.get('pump_power_aged_kw', 0.0)} kW (eta={p1s.get('pump_efficiency', 0.75)})"},
                ]),
                width="stretch",
                hide_index=True,
                alt="Primary feed transmission mode, pipe bore selection, head losses, and pump duty head and shaft power",
            )
        if cal_sum.get("history"):
            st.markdown("**PRV calibration iteration history**")
            st.dataframe(
                pd.DataFrame(cal_sum["history"]),
                width="stretch",
                hide_index=True,
                alt="Iteration-by-iteration PRV calibration history showing pressure violation counts and magnitudes",
            )

    if synthesis_audit:
        with st.expander("Raw GIS synthesis & initial pipe sizing audit", icon=":material/architecture:", expanded=False):
            st.dataframe(
                pd.DataFrame(synthesis_audit["initial_pipe_sizing"]["pipes"]),
                width="stretch",
                hide_index=True,
                alt="Initial mathematically sized commercial pipe schedule produced from raw GIS synthesis",
            )

    wds_disc_rep = qa_data.get("discretization_audit") or (synthesis_audit or {}).get("discretization_audit")
    if isinstance(wds_disc_rep, dict):
        dc_rep = wds_disc_rep.get("criteria") or {}
        with st.expander("Topological discretization audit (Module A)", icon=":material/account_tree:", expanded=False):
            st.dataframe(
                pd.DataFrame([
                    {"Audit Metric": "Criteria (L_max / Delta_z_max / L_min)", "Raw Input": "—", "Final Discretized": "Active", "Details": f"L_max={dc_rep.get('max_reach_length_m')} m, Delta_z_max={dc_rep.get('max_elevation_step_m')} m, L_min={dc_rep.get('min_reach_length_m')} m"},
                    {"Audit Metric": "Nodes / Junctions", "Raw Input": str(wds_disc_rep.get("raw_node_count")), "Final Discretized": str(wds_disc_rep.get("final_node_count")), "Details": f"+{wds_disc_rep.get('nodes_inserted_length')} length, +{wds_disc_rep.get('nodes_inserted_elevation')} elev-break, -{wds_disc_rep.get('nodes_merged_micro')} micro-merged"},
                    {"Audit Metric": "Pipes / Reaches", "Raw Input": str(wds_disc_rep.get("raw_link_count")), "Final Discretized": str(wds_disc_rep.get("final_link_count")), "Details": f"{wds_disc_rep.get('links_split_count')} split, {wds_disc_rep.get('links_merged_count')} merged"},
                    {"Audit Metric": "Total Network Length (m)", "Raw Input": str(wds_disc_rep.get("total_length_before_m")), "Final Discretized": str(wds_disc_rep.get("total_length_after_m")), "Details": f"|dL| = {wds_disc_rep.get('length_conservation_error_m', 0.0):.2e} m"},
                    {"Audit Metric": "Demand / Weight Conservation", "Raw Input": f"Q={wds_disc_rep.get('total_demand_before')}, W={wds_disc_rep.get('total_weight_before')}", "Final Discretized": f"Q={wds_disc_rep.get('total_demand_after')}, W={wds_disc_rep.get('total_weight_after')}", "Details": f"|dQ|={wds_disc_rep.get('demand_conservation_error', 0.0):.2e}, |dW|={wds_disc_rep.get('weight_conservation_error', 0.0):.2e}"},
                ]),
                width="stretch",
                hide_index=True,
                alt="Topological discretization audit table comparing raw input and final optimized WDS node and pipe counts with conservation errors",
            )

    fig_dir = wds_run_dir / "03_Figures"
    fig_specs = [
        ("01_network_zones_prv.png", "Figure 1 — Network schematic & PRV pressure zones", "Spatial schematic of junctions colored by elevation pressure zone with PRV station locations"),
        ("02_pressure_profile_comparison.png", "Figure 2 — Junction pressure profile comparison", "Baseline versus remediated peak and minimum nodal pressures within allowable pressure limits"),
        ("03_pipe_velocity_profile.png", "Figure 3 — Remediated peak pipe velocities & self-cleansing audit", "Peak pipe velocities compared against maximum velocity and self-cleansing thresholds"),
        ("04_eps_tank_balance.png", "Figure 4 — 24-hour EPS storage tank level & flow balance", "24-hour storage tank hydraulic grade and inflow versus outflow balance"),
        ("05_wds_longitudinal_hgl_profile.png", "Figure 5 — Longitudinal WDS Critical-Path HGL & Service Envelope", "Longitudinal ground profile, static and peak hydraulic grade lines, service envelope, and PRV drops along the WDS critical path"),
    ]
    with st.expander("Generated 300 DPI Module A engineering figures", icon=":material/image:", expanded=False):
        f_row1 = st.columns(2, gap="medium")
        f_row2 = st.columns(2, gap="medium")
        for slot, (fname, caption, alt_text) in zip([f_row1[0], f_row1[1], f_row2[0], f_row2[1]], fig_specs[:4]):
            fpath = fig_dir / fname
            with slot:
                if fpath.exists():
                    st.image(str(fpath), caption=caption, alt=alt_text, width="stretch")
        p5_path = fig_dir / fig_specs[4][0]
        if p5_path.exists():
            st.image(str(p5_path), caption=fig_specs[4][1], alt=fig_specs[4][2], width="stretch")


def _render_reliability_subtab(n1_rep: Dict[str, Any]) -> None:
    """Render N-1 pipe breakage contingency scenarios and isolation valve schedules."""
    n1_sum = n1_rep.get("summary") or {}
    n1_cand = n1_rep.get("candidate_analysis") or {}
    n1_vplan = n1_rep.get("isolation_valve_plan") or {}

    st.caption(
        f"Demand basis: `{n1_rep.get('demand_basis')}` ({n1_rep.get('demand_basis_formula')}) · "
        f"P_min,emerg = **{n1_rep.get('p_min_emerg_m')} m** · "
        f"P_min,crit = **{n1_rep.get('p_min_crit_m') if n1_rep.get('p_min_crit_m') is not None else 'N/A'} m** · "
        f"Critical nodes: `{', '.join(n1_rep.get('critical_node_ids') or []) or 'None'}`"
    )
    nk1, nk2, nk3, nk4, nk5, nk6 = st.columns(6)
    nk1.metric("Worst-case ADF", f"{n1_sum.get('worst_case_adf', 0.0):.4f}", f"{n1_sum.get('scenarios_passed', 0)}/{n1_sum.get('scenarios_evaluated', 0)} pass", border=True, height="stretch")
    nk2.metric("Critical ADF_crit", f"{n1_sum['worst_case_adf_crit']:.4f}" if n1_sum.get("worst_case_adf_crit") is not None else "N/A", "Critical nodes", border=True, height="stretch")
    nk3.metric("Worst P_min,res", f"{n1_sum.get('worst_case_p_min_m', 0.0):.2f} m", f"Limit >= {n1_rep.get('p_min_emerg_m')} m", border=True, height="stretch")
    nk4.metric("Todini resilience I_r", f"{n1_sum.get('worst_case_todini_ir', 0.0):.4f}", "Worst scenario", border=True, height="stretch")
    nk5.metric("INTERNAL_SPOF bridges", str(n1_sum.get("internal_spof_count", 0)), f"{n1_sum.get('border_clipped_stub_count', 0)} border stubs", border=True, height="stretch")
    nk6.metric("Isolation valves", str(n1_vplan.get("total_valves", 0)), f"{n1_vplan.get('segment_count', 0)} segs <= {n1_vplan.get('max_segment_length_m', 400)} m", border=True, height="stretch")

    spof_rows = n1_cand.get("internal_spof_bridges") or []
    if spof_rows:
        st.error(
            f"Detected **{len(spof_rows)} INTERNAL_SPOF single-point-of-failure bridge(s)** requiring parallel loop / twin-main reinforcement.",
            title="Internal single-point-of-failure bridge alert",
            icon=":material/warning:",
        )
        st.dataframe(
            pd.DataFrame([
                {
                    "Bridge Pipe": b["pipe_id"],
                    "Classification": b["classification"],
                    "Disconnected Nodes": b["disconnected_count"],
                    "Demand Share (%)": b["disconnected_demand_pct"],
                    "Critical Nodes Affected": ", ".join(b["critical_nodes_affected"]) or "None",
                    "Recommendation": b["recommendation"],
                }
                for b in spof_rows
            ]),
            width="stretch",
            hide_index=True,
            alt="Internal single-point-of-failure bridge pipes requiring redundancy reinforcement",
        )
    else:
        st.success("Zero INTERNAL_SPOF bridges detected — internal distribution network is looped.", icon=":material/check_circle:")

    stub_rows = n1_cand.get("border_clipped_stubs") or []
    if stub_rows:
        with st.expander(
            f"Boundary-clipped stub edges ({len(stub_rows)} BORDER_CLIPPED_STUB — informational)",
            icon=":material/info:",
            expanded=False,
        ):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Pipe": b["pipe_id"],
                        "Classification": b["classification"],
                        "Boundary Nodes": ", ".join(b["disconnected_nodes"]),
                        "External Loop Connected": b["external_loop_connected"],
                        "Note": b["note"],
                    }
                    for b in stub_rows
                ]),
                width="stretch",
                hide_index=True,
                alt="Informational boundary-clipped street stubs excluded from internal single-point-of-failure alarms",
            )

    scen_rows = n1_rep.get("scenarios") or []
    if scen_rows:
        st.markdown("**N-1 PDA pipe breakage contingency scenarios**")
        st.dataframe(
            pd.DataFrame([
                {
                    "Broken Pipe": s["broken_pipe_id"],
                    "Selection Reason": s["selection_reason"],
                    "HCI": s["hci"],
                    "ADF": s["adf"],
                    "ADF_crit": s["adf_crit"] if s["adf_crit"] is not None else "N/A",
                    "P_min,res (m)": s["p_min_res_m"],
                    "v_max (m/s)": s["v_max_mps"],
                    "Todini I_r": s["todini_ir"],
                    "Bottleneck DN_next": ", ".join(
                        f"{b['pipe_id']}->DN{b['recommended_dn_next_mm']:g}"
                        if b.get("recommended_dn_next_mm")
                        else f"{b['pipe_id']}->MAX"
                        for b in (s.get("bottleneck_pipes") or [])
                    ) or "None",
                    "Status": s["status"],
                }
                for s in scen_rows
            ]),
            width="stretch",
            hide_index=True,
            alt="N-1 pipe breakage pressure-driven demand contingency scenarios showing ADF, critical serviceability, minimum residual pressure, Todini resilience index, and bottleneck diameter upgrades",
        )

    with st.expander(
        f"Isolation valve schedule ({n1_vplan.get('total_valves', 0)} valves) & {n1_vplan.get('segment_count', 0)} isolation segments",
        icon=":material/tune:",
        expanded=False,
    ):
        iv_col1, iv_col2 = st.columns(2, gap="medium")
        with iv_col1:
            st.markdown("**Isolation valve placement schedule**")
            if n1_vplan.get("valves"):
                st.dataframe(
                    pd.DataFrame(n1_vplan["valves"]),
                    width="stretch",
                    hide_index=True,
                    alt="Schedule of intersection and inline isolation valves with diameters, locations, and placement rules",
                )
        with iv_col2:
            st.markdown("**Isolation segments breakdown**")
            if n1_vplan.get("isolation_segments"):
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Segment": sg["segment_id"],
                            "Pipes": ", ".join(sg["pipes"]),
                            "Length (m)": sg["total_length_m"],
                            "Valve Boundaries": sg["valve_boundaries"],
                            "Demand (L/s)": sg["demand_lps"],
                            "Critical Node": sg["contains_critical_node"],
                        }
                        for sg in n1_vplan["isolation_segments"]
                    ]),
                    width="stretch",
                    hide_index=True,
                    alt="Valve-bounded isolation segments listing enclosed pipes, total segment length, valve count, and demand",
                )


def _render_drainage_subtab(drain_data: Dict[str, Any], drain_run_dir: Path, proj_info: Dict[str, Any]) -> None:
    """Render Module B stormwater/sanitary collector sizing, trunk sewer profile, and SWMM charts."""
    d_sol = drain_data["solved"]
    d_sw = drain_data["swmm_verification"]
    d_br = drain_data.get("wds_bridge") or {}

    dm1, dm2, dm3, dm4, dm5, dm6 = st.columns(6)
    dm1.metric("System type", d_sol["system_type"].upper(), "Bridged" if d_br.get("enabled") else "Standalone", border=True, height="stretch")
    dm2.metric("Reaches sized", len(d_sol["reaches"]), f"{len(d_sol['drop_manholes'])} drop MH", border=True, height="stretch")
    dm3.metric("Max y/D", f"{max((r['filling_ratio'] for r in d_sol['reaches']), default=0.0):.3f}", "PASS" if d_sol["all_filling_pass"] else "FAIL", border=True, height="stretch")
    dm4.metric("Max velocity", f"{max((r['velocity_mps'] for r in d_sol['reaches']), default=0.0):.2f} m/s", "PASS" if d_sol["all_vmax_pass"] else "FAIL", border=True, height="stretch")
    dm5.metric("SWMM continuity", f"{d_sw['continuity_error_pct']}%", "PASS" if d_sw["continuity_pass"] else "FAIL", border=True, height="stretch")
    dm6.metric("Flooded nodes", len(d_sw["flooded_nodes"]), "PASS" if d_sw["zero_flooding_pass"] else "FAIL", border=True, height="stretch")

    dwf_vels = [float(r["dwf_velocity_mps"]) for r in d_sol["reaches"] if r.get("dwf_velocity_mps") is not None]
    dwf_sh = [float(r["dwf_shear_stress_pa"]) for r in d_sol["reaches"] if r.get("dwf_shear_stress_pa") is not None]
    if dwf_vels:
        st.caption(
            f"DWF self-cleansing check: min v_DWF = **{min(dwf_vels):.3f} m/s**, "
            f"avg v_DWF = **{sum(dwf_vels)/len(dwf_vels):.3f} m/s**, "
            f"avg τ₀ = **{sum(dwf_sh)/len(dwf_sh):.2f} Pa** "
            f"({'PASS' if d_sol.get('all_dwf_self_cleansing_pass', True) else 'ADVISORY'})"
        )

    if d_br.get("enabled"):
        st.success(
            f"Automated Sanitary Bridge: Module A `{d_br['wds_municipality']}` Q_avg = **{d_br['wds_q_avg_lps']} L/s** × "
            f"f_return = **{d_br['return_factor']}** -> Q_san,avg = **{d_br['q_san_avg_lps']} L/s** "
            f"(Peak Q_san = **{d_br['q_san_peak_lps']} L/s** at k={d_br['sanitary_peak_factor']}).",
            icon=":material/link:",
        )

    hyd_advs = d_sol.get("hydrology_advisories") or []
    if hyd_advs:
        adv_lines = "\n".join(
            f"- **{adv.get('code')}** ({adv.get('metric')}={adv.get('observed')}, domain {adv.get('valid_range')}): {adv.get('message')}"
            for adv in hyd_advs
        )
        st.warning(adv_lines, title="Hydrology domain advisories", icon=":material/warning:")

    trunk_prof = drain_data.get("trunk_sewer_profile") or report_builder.build_drainage_trunk_profile(
        d_sol, drain_data.get("swmm_verification")
    )
    if isinstance(trunk_prof, dict) and trunk_prof.get("stations"):
        st.markdown(
            f"**Main Trunk Sewer Longitudinal Profile** "
            f"(`{' -> '.join(trunk_prof['path_nodes'])}`, total length `{trunk_prof['total_distance_m']} m`, `{len(trunk_prof.get('drop_manholes') or [])}` drop manhole(s))"
        )
        trunk_fig = build_drainage_trunk_plotly_figure(trunk_prof, municipality=proj_info.get("municipality", ""))
        if trunk_fig is not None:
            st.plotly_chart(
                trunk_fig,
                width="stretch",
                key="plotly_drainage_trunk_profile",
                alt="Interactive main trunk sewer longitudinal profile showing ground surface, conduit invert and crown, manhole and drop-manhole vertical drops, and EPA SWMM 5.2 peak HGL",
            )
        d_png = drain_run_dir / "02_Report" / "01_trunk_sewer_longitudinal_profile.png"
        if d_png.exists():
            with st.expander("Exported 300 DPI Trunk Sewer Profile PNG", icon=":material/image:", expanded=False):
                st.image(
                    str(d_png),
                    caption="Figure B1 — Main Trunk Sewer Longitudinal Profile (300 DPI)",
                    alt="High-resolution exported trunk sewer longitudinal profile showing ground surface, pipe invert and crown, drop manholes, and SWMM 5.2 HGL",
                    width="stretch",
                )

    dc_tbl1, dc_tbl2 = st.columns(2, gap="large")
    with dc_tbl1:
        st.markdown("**Outfall hydrological accumulation summary**")
        outfall_df = pd.DataFrame([
            {
                "Outfall": oid,
                "Area Cum (ha)": od["area_cum_ha"],
                "Longest tc (min)": od["tc_max_min"],
                "Peak Q (L/s)": od["peak_discharge_lps"],
                "Critical Path": " -> ".join(od["longest_path"]),
            }
            for oid, od in d_sol["outfall_summary"].items()
        ])
        st.dataframe(
            outfall_df,
            width="stretch",
            hide_index=True,
            alt="Drainage outfall cumulative area, longest time of concentration, peak discharge, and critical upstream path",
        )
    with dc_tbl2:
        st.markdown("**Automatic drop-manhole schedule**")
        if d_sol["drop_manholes"]:
            st.dataframe(
                pd.DataFrame(d_sol["drop_manholes"]),
                width="stretch",
                hide_index=True,
                alt="Automatically inserted drop manholes with upstream and downstream invert elevations, drop heights, and reasons",
            )
        else:
            st.info("Zero drop manholes required for current ground slopes and velocity caps.")

    reaches_df_out = pd.DataFrame(d_sol["reaches"])
    st.markdown("**Sized collector reaches (Manning / Strickler partial-flow hydraulics)**")
    st.dataframe(
        reaches_df_out[[
            "reach_id", "node_from", "node_to", "length_m", "area_cum_ha",
            "tc_in_min", "q_storm_lps", "q_san_peak_lps", "q_design_lps",
            "conduit_label", "slope_m_per_m", "filling_ratio", "velocity_mps",
            "invert_up_m", "invert_dn_m", "cover_dn_m", "drop_manhole_inserted",
        ]],
        width="stretch",
        hide_index=True,
        alt="Sized collector reaches showing design flow, commercial conduit label, invert slope, filling ratio, velocity, and cover depth",
    )

    ch_b1, ch_b2 = st.columns(2, gap="large")
    with ch_b1:
        fill_chart = (
            alt.Chart(reaches_df_out)
            .mark_bar(color="#0284C7")
            .encode(
                x=alt.X("reach_id:N", sort=None, title="Reach ID"),
                y=alt.Y("filling_ratio:Q", title="Filling ratio (y/D)", scale=alt.Scale(domain=[0, 1.0])),
                tooltip=["reach_id", "conduit_label", "filling_ratio", "q_design_lps"],
            )
            .properties(height=240, title="Collector partial-flow filling ratio (y/D)")
        )
        st.altair_chart(
            fill_chart,
            width="stretch",
            alt="Bar chart of open-channel filling ratio y over D across all sized drainage collector reaches",
        )
    with ch_b2:
        vel_chart = (
            alt.Chart(reaches_df_out)
            .mark_bar(color="#16A34A")
            .encode(
                x=alt.X("reach_id:N", sort=None, title="Reach ID"),
                y=alt.Y("velocity_mps:Q", title="Flow velocity (m/s)"),
                tooltip=["reach_id", "conduit_label", "velocity_mps", "slope_m_per_m"],
            )
            .properties(height=240, title="Collector design flow velocity (m/s)")
        )
        st.altair_chart(
            vel_chart,
            width="stretch",
            alt="Bar chart of open-channel design flow velocity in meters per second across all sized drainage collector reaches",
        )

    d_disc_rep = d_sol.get("discretization_audit")
    if isinstance(d_disc_rep, dict):
        dc_d = d_disc_rep.get("criteria") or {}
        with st.expander("Topological discretization audit (Module B)", icon=":material/account_tree:", expanded=False):
            st.dataframe(
                pd.DataFrame([
                    {"Audit Metric": "Criteria (L_max / Delta_z_max / L_min)", "Raw Input": "—", "Final Discretized": "Active", "Details": f"L_max={dc_d.get('max_reach_length_m')} m, Delta_z_max={dc_d.get('max_elevation_step_m')} m, L_min={dc_d.get('min_reach_length_m')} m"},
                    {"Audit Metric": "Manholes & Outfalls", "Raw Input": str(d_disc_rep.get("raw_node_count")), "Final Discretized": str(d_disc_rep.get("final_node_count")), "Details": f"+{d_disc_rep.get('nodes_inserted_length')} length, +{d_disc_rep.get('nodes_inserted_elevation')} elev-break, -{d_disc_rep.get('nodes_merged_micro')} micro-merged"},
                    {"Audit Metric": "Collector Reaches", "Raw Input": str(d_disc_rep.get("raw_link_count")), "Final Discretized": str(d_disc_rep.get("final_link_count")), "Details": f"{d_disc_rep.get('links_split_count')} split, {d_disc_rep.get('links_merged_count')} merged"},
                    {"Audit Metric": "Total Collector Length (m)", "Raw Input": str(d_disc_rep.get("total_length_before_m")), "Final Discretized": str(d_disc_rep.get("total_length_after_m")), "Details": f"|dL| = {d_disc_rep.get('length_conservation_error_m', 0.0):.2e} m"},
                    {"Audit Metric": "Catchment Area Conservation (ha)", "Raw Input": str(d_disc_rep.get("total_area_before_ha")), "Final Discretized": str(d_disc_rep.get("total_area_after_ha")), "Details": f"|dA| = {d_disc_rep.get('area_conservation_error_ha', 0.0):.2e} ha"},
                ]),
                width="stretch",
                hide_index=True,
                alt="Drainage topological discretization audit comparing raw and discretized manhole counts, collector reaches, length, and catchment area conservation",
            )


_ARTIFACT_KIND_ICONS = {
    "docx": ":material/description:",
    "markdown": ":material/article:",
    "excel": ":material/table_chart:",
    "json": ":material/data_object:",
    "inp": ":material/download:",
}


def _render_download_grid(title: str, items: List[Tuple[str, Path, str, str]]) -> None:
    """Render up to 4 individual artifact download buttons in a uniform row."""
    if not items:
        return
    st.markdown(f"**{title}**")
    cols = st.columns(4)
    for col_w, (wkey, fpath, mime_w, artifact_kind) in zip(cols, items):
        icon_w = artifact_kind if str(artifact_kind).startswith(":material/") else _ARTIFACT_KIND_ICONS.get(artifact_kind, ":material/download:")
        with col_w:
            st.download_button(
                fpath.name,
                icon=icon_w,
                data=fpath.read_bytes(),
                file_name=fpath.name,
                mime=mime_w,
                width="stretch",
                key=wkey,
            )


def render_tab6_results_exports(active_mode: str) -> None:
    st.header("Results & exports", icon=":material/analytics:", anchor=False)

    active_run_str = st.session_state.get("active_run_dir") or ""
    active_run_dir = Path(active_run_str) if active_run_str else None
    archive = water_cycle.load_run_archive(active_run_dir)

    if not archive.has_results:
        st.info(
            "No simulation results loaded yet. Select an execution mode in the header, configure inputs across the workflow tabs, "
            "and click **Validate & run** in Criteria & run, or reopen a completed run from the sidebar."
        )
        return

    master_data = archive.master_data
    qa_data = archive.qa_data
    wds_run_dir = archive.wds_run_dir
    drain_data = archive.drain_data
    drain_run_dir = archive.drain_run_dir
    proj_info = archive.project_info
    run_mode_lbl = archive.execution_mode
    trans_data: Optional[Dict[str, Any]] = None
    mod0 = (master_data or {}).get("module_0_transmission") if isinstance(master_data, dict) else None
    if isinstance(mod0, dict) and mod0.get("transmission_summary_path"):
        t_path = Path(str(mod0["transmission_summary_path"]))
        if t_path.exists():
            try:
                trans_data = json.loads(t_path.read_text(encoding="utf-8"))
            except Exception:
                trans_data = None
    master_rows, mod_a_pass, mod_b_pass = water_cycle.build_master_scorecard(
        qa_data,
        drain_data,
        transmission_data=trans_data,
    )
    deliverables = water_cycle.collect_run_deliverables(
        archive,
        kmz_builder=lambda p, stamp: _cached_build_run_kmz(str(p), stamp),
    )

    _render_executive_summary_header(
        proj_info=proj_info,
        run_mode_lbl=run_mode_lbl,
        active_run_dir=active_run_dir,
        mod_a_pass=mod_a_pass,
        mod_b_pass=mod_b_pass,
        qa_data=qa_data,
        drain_data=drain_data,
        deliverables=deliverables,
    )

    n1_rep = qa_data.get("n_minus_1_audit") if qa_data else None
    has_n1 = isinstance(n1_rep, dict) and bool(n1_rep.get("enabled"))

    sub_defs: List[Tuple[str, str]] = [("overview", ":material/fact_check: Overview & scorecard")]
    if qa_data and wds_run_dir:
        sub_defs.append(("hydraulics", ":material/water_drop: Hydraulics & profiles"))
    if has_n1:
        sub_defs.append(("reliability", ":material/shield: Reliability (N-1)"))
    if drain_data and drain_run_dir:
        sub_defs.append(("drainage", ":material/waves: Drainage (Module B)"))
    sub_defs.append(("exports", ":material/folder_zip: All exports & models"))

    sub_tabs = st.tabs([label for _, label in sub_defs])
    sub_map = dict(zip([sid for sid, _ in sub_defs], sub_tabs))

    with sub_map["overview"]:
        _render_overview_subtab(
            master_rows=master_rows,
            qa_data=qa_data,
            drain_data=drain_data,
            master_data=master_data,
            proj_info=proj_info,
            active_run_dir=active_run_dir,
            wds_run_dir=wds_run_dir,
        )

    if "hydraulics" in sub_map and qa_data and wds_run_dir:
        with sub_map["hydraulics"]:
            _render_hydraulics_subtab(qa_data=qa_data, wds_run_dir=wds_run_dir, proj_info=proj_info)

    if "reliability" in sub_map and isinstance(n1_rep, dict):
        with sub_map["reliability"]:
            _render_reliability_subtab(n1_rep)

    if "drainage" in sub_map and drain_data and drain_run_dir:
        with sub_map["drainage"]:
            _render_drainage_subtab(drain_data=drain_data, drain_run_dir=drain_run_dir, proj_info=proj_info)

    with sub_map["exports"]:
        st.caption(
            "Google Earth KMZ and the complete deliverables archive (.zip) are pinned in the top action bar above. "
            "Individual reports, workbooks, models, and JSON summaries are available below."
        )
        _render_download_grid("Module A (Pressurized WDS) deliverables", deliverables["mod_a_downloads"])
        _render_download_grid("Module B (Stormwater & Sanitary Drainage) deliverables", deliverables["mod_b_downloads"])
