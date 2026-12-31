"""Multi-sheet openpyxl WDS hydraulic audit workbook compiler."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .bundle import WdsRunBundle


def generate_excel_audit(
    cfg_or_bundle: Any = None,
    sizing_or_xlsx_path: Any = None,
    ep_base: Optional[Dict[str, Any]] = None,
    ep_peak: Optional[Dict[str, Any]] = None,
    ep_min: Optional[Dict[str, Any]] = None,
    qa: Optional[Dict[str, Any]] = None,
    swmm_res: Optional[Dict[str, Any]] = None,
    provenance: Optional[Dict[str, Any]] = None,
    prv_ids: Optional[List[str]] = None,
    xlsx_path: Optional[Path] = None,
    discretization_audit: Optional[Dict[str, Any]] = None,
    n_minus_1_audit: Optional[Dict[str, Any]] = None,
    baseline_comparison: Optional[Dict[str, Any]] = None,
    *,
    cfg: Optional[Dict[str, Any]] = None,
    sizing: Optional[Dict[str, Any]] = None,
    bundle: Optional[WdsRunBundle] = None,
) -> None:
    """Create multi-sheet WDS_Hydraulic_Audit.xlsx populated strictly from verified outputs."""
    resolved_bundle = bundle if isinstance(bundle, WdsRunBundle) else (
        cfg_or_bundle if isinstance(cfg_or_bundle, WdsRunBundle) else None
    )
    if resolved_bundle is not None:
        cfg = resolved_bundle.cfg
        sizing = resolved_bundle.sizing
        ep_base = resolved_bundle.ep_base
        ep_peak = resolved_bundle.ep_peak
        ep_min = resolved_bundle.ep_min
        qa = resolved_bundle.qa
        swmm_res = resolved_bundle.swmm_res
        provenance = resolved_bundle.provenance
        prv_ids = resolved_bundle.prv_ids
        xlsx_path = Path(xlsx_path if xlsx_path is not None else sizing_or_xlsx_path)
        discretization_audit = resolved_bundle.discretization_audit
        n_minus_1_audit = resolved_bundle.n_minus_1_audit
        baseline_comparison = resolved_bundle.baseline_comparison
    else:
        cfg = cfg if cfg is not None else cfg_or_bundle
        sizing = sizing if sizing is not None else sizing_or_xlsx_path
        xlsx_path = Path(xlsx_path)

    wb = openpyxl.Workbook()
    hdr_fill = PatternFill("solid", fgColor="1F4E79")
    hdr_font = Font(bold=True, color="FFFFFF")

    def style_header(ws: Any) -> None:
        for cell in ws[1]:
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center")

    crit = cfg["criteria"]
    ws1 = wb.active
    ws1.title = "Executive_QA_QC"
    ws1.append(["Metric", "Value", "Criterion / Limit", "Status"])
    p_res = sizing.get("resident_population", cfg["demographics"].get("resident_population", cfg["demographics"].get("population", 0)))
    p_flt = sizing.get("floating_population", cfg["demographics"].get("floating_population", 0))
    p_tot = sizing.get("total_population", p_res + p_flt)
    q_res_lpd = sizing.get("resident_per_capita_lpd", cfg["demographics"].get("resident_per_capita_lpd", cfg["demographics"].get("per_capita_demand_lpd", 0)))
    q_flt_lpd = sizing.get("floating_per_capita_lpd", 0)
    for r in [
        ["Project Municipality", cfg["project"]["municipality"], "-", "INFO"],
        ["Coordinate Reference System", cfg["project"].get("crs_epsg", ""), "-", "INFO"],
        ["Resident Population P_res (inhab)", p_res, f"q_res = {q_res_lpd} L/p/d", "INFO"],
        ["Floating Population P_f (inhab)", p_flt, f"q_f = {q_flt_lpd} L/p/d ({sizing.get('floating_allocation_mode', 'uniform_proportional')})", "INFO"],
        ["Total Design Population P_tot (inhab)", p_tot, "P_res + P_f", "INFO"],
        ["Resident / Floating Q_avg (L/s)", f"{sizing.get('q_avg_res_lps', sizing['q_avg_lps'])} / {sizing.get('q_avg_float_lps', 0.0)}", "Q_avg,res / Q_avg,float", "INFO"],
        ["Average Daily Flow Q_avg (L/s)", sizing["q_avg_lps"], "-", "INFO"],
        ["Peak Hourly Flow Q_h,max (L/s)", sizing["q_h_max_lps"], "-", "INFO"],
        ["Min Hourly Flow Q_h,min (L/s)", sizing["q_h_min_lps"], "-", "INFO"],
        ["Calibration Convergence", qa["calibration_status"], "CONVERGED", qa["calibration_termination_reason"]],
        ["Multi-Hop Cross-Zone Bypass Audit", "0 bypass paths" if qa["bypass_audit_passed"] else "FAIL", "0 bypasses", "PASS" if qa["bypass_audit_passed"] else "FAIL"],
        ["Baseline Pressure Range (m)", f"{qa['baseline_p_min_m']} - {qa['baseline_p_max_m']}", f"{crit['p_min_m']} - {crit['p_max_m']} m", f"{qa['baseline_exceed_pmax_count']} FAIL"],
        ["Remediated Peak Pressure Range (m)", f"{qa['remediated_peak_p_min_m']} - {qa['remediated_peak_p_max_m']}", f"[{crit['p_min_m']}, {crit['p_max_m']}] m", "PASS" if qa["remediated_peak_violations"] == 0 else "FAIL"],
        ["Remediated Min Pressure Range (m)", f"{qa['remediated_min_p_min_m']} - {qa['remediated_min_p_max_m']}", f"<= {crit['p_max_m']} m", "PASS" if qa["remediated_min_violations"] == 0 else "FAIL"],
        ["Max Diurnal Fluctuation Delta_H (m)", qa["max_diurnal_dh_m"], f"<= {crit['delta_h_max_m']} m", "PASS" if qa["diurnal_dh_violations"] == 0 else "FAIL"],
        ["24h EPS Tank Recovery |h24 - h0| (m)", qa["eps_recovery_diff_m"], f"<= {crit.get('eps_recovery_tol_m', 0.02)} m & in [h_min, h_max]", "PASS" if qa["eps_recovery_pass"] else "FAIL"],
        ["Pipes > v_max", len(qa["pipes_exceed_vmax"]), f"<= {crit['v_max_mps']} m/s", "PASS" if len(qa["pipes_exceed_vmax"]) == 0 else ", ".join(qa["pipes_exceed_vmax"])],
        ["Pipes < u_sc [Blow-off Flushing]", len(qa["pipes_below_usc"]), f">= {crit['u_sc_mps']} m/s", ", ".join(qa["pipes_below_usc"]) or "None"],
        ["SWMM 5.2 Continuity Error (%)", qa["swmm_continuity_error_pct"], f"< {crit.get('swmm_continuity_tol_pct', 1.0)}%", "PASS" if qa["swmm_continuity_pass"] else "FAIL"],
    ]:
        ws1.append(r)
    iwa_xl = qa.get("iwa_leakage_audit")
    if isinstance(iwa_xl, dict):
        ws1.append([
            "IWA Pressure-Leakage Reduction (%)",
            iwa_xl.get("pressure_leakage_reduction_pct", 0.0),
            f"Mean P {iwa_xl.get('baseline_mean_p_m')} -> {iwa_xl.get('remediated_mean_p_m')} m | UARL {iwa_xl.get('uarl_baseline_m3_per_d')} -> {iwa_xl.get('uarl_remediated_m3_per_d')} m3/d",
            "INFO",
        ])
    style_header(ws1)

    ws2 = wb.create_sheet("Tank_and_Pipe_Sizing")
    ws2.append(["Parameter", "Value", "Units"])
    p1s = sizing["p1_sizing"]
    tgeom = sizing.get("tank_geometry") or {"shape": "circular", "compartments": 1, "equivalent_diam_m": sizing["tank_diam_m"]}
    tank_geom_rows = [
        ("Tank Structural Shape", tgeom.get("shape", "circular"), "-"),
        ("Tank Structural Compartments n", tgeom.get("compartments", 1), "-"),
        ("Tank Equivalent Diameter D_tank", sizing["tank_diam_m"], "m"),
    ]
    if tgeom.get("shape") == "rectangular":
        tank_geom_rows += [
            ("Tank Aspect Ratio Mode", tgeom.get("aspect_ratio_mode", "optimal_wall"), "-"),
            ("Tank Width l", tgeom.get("width_l_m"), "m"),
            ("Tank Length L", tgeom.get("length_L_m"), "m"),
            ("Tank Aspect Ratio L / l", tgeom.get("length_to_width_ratio"), "-"),
        ]
    else:
        tank_geom_rows.append(("Per-Compartment Circular Diameter", tgeom.get("compartment_diam_m", sizing["tank_diam_m"]), "m"))

    for k, v, u in [
        ("Balancing Volume V_bal", sizing["v_bal_m3"], "m3"),
        ("Firefighting Volume V_f", sizing["v_f_m3"], "m3"),
        ("Emergency Reserve Volume V_r", sizing["v_r_m3"], "m3"),
        ("Active Total Volume V_tot (in [h_min, h_max])", sizing["v_tot_m3"], "m3"),
        ("Usable Operating Depth h_usable = h_max - h_min", sizing["tank_h_usable_m"], "m"),
        ("Dead / Bottom Storage Volume [0, h_min]", sizing["dead_storage_m3"], "m3"),
        ("Gross Tank Volume [0, h_max]", sizing["gross_tank_vol_m3"], "m3"),
        *tank_geom_rows,
        ("Primary Feed Transmission Mode", p1s.get("transmission_mode", "gravity"), "-"),
        ("Pump Required", p1s.get("pump_required", False), "-"),
        ("Source Head H_source", p1s.get("source_head_m", ""), "m a.s.l."),
        ("Tank Top Water Level H_tank,top", p1s.get("tank_top_head_m", ""), "m a.s.l."),
        ("Primary Feed Sizing Basis", p1s["sizing_basis"], "-"),
        (f"Primary Feed ({p1s['pipe_id']}) Calculated D_calc", p1s["d_calc_mm"], "mm"),
        (f"Primary Feed ({p1s['pipe_id']}) Selected DN", p1s["dn_mm"], "mm"),
        (f"Primary Feed ({p1s['pipe_id']}) Physical Internal Bore Di", p1s["di_mm"], "mm"),
        (f"Primary Feed ({p1s['pipe_id']}) Velocity (Nominal DN)", p1s["v_nom_mps"], "m/s"),
        (f"Primary Feed ({p1s['pipe_id']}) Velocity (Physical Di)", p1s["v_di_mps"], "m/s"),
        (f"Primary Feed ({p1s['pipe_id']}) Clean Friction Headloss ({p1s.get('headloss_formula', 'H-W')})", p1s.get("dh_clean_m", 0.0), "m"),
        (f"Primary Feed ({p1s['pipe_id']}) Minor Headloss (K={p1s.get('minor_loss_k', 0.0)})", p1s.get("dh_minor_m", 0.0), "m"),
        (f"Primary Feed ({p1s['pipe_id']}) Rough-Pipe Aging Headloss (eps={p1s['aging_eps_mm']} mm)", p1s["dh_p1_rough_m"], "m"),
        ("Pump TDH (Clean) H_p", p1s.get("pump_head_m", 0.0), "m"),
        ("Pump TDH (Aged) H_p,aged", p1s.get("pump_head_aged_m", 0.0), "m"),
        ("Pump Efficiency eta", p1s.get("pump_efficiency", 0.75), "-"),
        ("Pump Hydraulic Power P_hyd", p1s.get("pump_hyd_power_kw", 0.0), "kW"),
        ("Pump Shaft Power P_shaft (Clean)", p1s.get("pump_power_kw", 0.0), "kW"),
        ("Pump Shaft Power P_shaft (Aged)", p1s.get("pump_power_aged_kw", 0.0), "kW"),
    ]:
        ws2.append([k, v, u])
    tt_xl = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else None
    if tt_xl and tt_xl.get("enabled"):
        for k, v, u in [
            ("Two-Tank Supply Chain", f"{tt_xl['spring_tank_id']} -> {tt_xl['adduction_pipe_id']} -> {tt_xl['head_tank_id']}", "-"),
            ("Spring Tank Ground Elevation (z_spring)", tt_xl["spring_elev_m"], "m a.s.l."),
            ("Spring Tank Water Level (H_spring)", tt_xl["spring_head_m"], "m a.s.l."),
            ("Head Tank Ground / Invert (z_head,min)", tt_xl["head_z_min_m"], "m a.s.l."),
            ("Head Tank Max Water Level (H_head,max)", tt_xl["head_top_head_m"], "m a.s.l."),
            ("Adduction 3D Length (L_add)", tt_xl["adduction_length_m"], "m"),
            ("Adduction Pipe Selection", f"DN{int(tt_xl['dn_mm'])} ({tt_xl['material']}, Di={tt_xl['di_mm']} mm)", "mm"),
            ("Adduction Continuous Flow (Q_g)", tt_xl["q_adduction_lps"], "L/s"),
            ("Adduction Velocity (v_Di)", tt_xl["v_di_mps"], "m/s"),
            ("Adduction Clean + Minor Loss", f"{tt_xl['dh_clean_m']} + {tt_xl['dh_minor_m']} = {tt_xl['dh_total_clean_m']}", "m"),
            ("Adduction Aged Loss (Colebrook-White)", tt_xl["dh_total_aged_m"], "m"),
            ("Adduction Transmission Mode", tt_xl["transmission_mode"].upper(), "-"),
            ("Adduction Gravity Head Margin (Clean / Aged)", f"{tt_xl['gravity_head_margin_clean_m']} / {tt_xl['gravity_head_margin_aged_m']}", "m"),
            ("Adduction Pump TDH / Shaft Power", f"{tt_xl['pump_head_m']} m / {tt_xl['pump_power_kw']} kW", "m / kW"),
        ]:
            ws2.append([k, v, u])
    style_header(ws2)

    ws3 = wb.create_sheet("Junction_Pressures")
    ws3.append(["Junction", "Baseline_P_m", "Rem_Peak_P_m", "Rem_Min_P_m", "Delta_H_m", "Compliance"])
    bn = ep_base["parsed"]["node_blocks"][0][1]
    pn = ep_peak["parsed"]["node_blocks"][0][1]
    mn = ep_min["parsed"]["node_blocks"][0][1]
    for j in sizing["rescaled_peak_lps"]:
        dh = abs(mn[j]["pressure_m"] - pn[j]["pressure_m"])
        ok = (pn[j]["pressure_m"] >= crit["p_min_m"] and mn[j]["pressure_m"] <= crit["p_max_m"] and dh <= crit["delta_h_max_m"])
        ws3.append([j, bn[j]["pressure_m"], pn[j]["pressure_m"], mn[j]["pressure_m"], round(dh, 2), "PASS" if ok else "FAIL"])
    style_header(ws3)

    ws4 = wb.create_sheet("Pipe_Velocities")
    ws4.append(["Link_ID", "Peak_Flow_LPS", "Peak_Velocity_mps", "Self_Cleansing_Flag"])
    pl = ep_peak["parsed"]["link_blocks"][0][1]
    prv_set = set(prv_ids)
    for lid, d in pl.items():
        flag = "Blow-off Flushing" if (lid not in prv_set and d["velocity_mps"] < crit["u_sc_mps"]) else "OK"
        ws4.append([lid, d["flow_lps"], d["velocity_mps"], flag])
    style_header(ws4)

    ws5 = wb.create_sheet("EPS_Tank_Balance")
    ws5.append(["Time", "Tank_Head_m", "Tank_Level_m", "Net_Inflow_LPS"])
    for r in qa["eps_series"]:
        ws5.append([r["time"], r["head_m"], r["level_m"], r["net_inflow_lps"]])
    style_header(ws5)

    ws6 = wb.create_sheet("EPANET_vs_SWMM")
    if swmm_res["comparison_rows"]:
        ws6.append(list(swmm_res["comparison_rows"][0].keys()))
        for r in swmm_res["comparison_rows"]:
            ws6.append(list(r.values()))
        style_header(ws6)

    ws7 = wb.create_sheet("Solver_Provenance")
    ws7.append(["Engine", "Active_Backend", "Header_Version", "Runtime_Version", "Version_Verified", "Parsed_APIs", "Parsed_Errors", "Binary_Path"])
    for eng_name, prov in provenance.items():
        ws7.append([
            eng_name,
            prov.active_backend,
            f"{prov.header_version_str} ({prov.header_version_code})",
            prov.runtime_version_code,
            "YES" if prov.version_verified else "NO",
            len(prov.api_functions),
            len(prov.error_codes),
            prov.active_binary_path or "",
        ])
    style_header(ws7)

    # Sheet 8: Topological Discretization & Network Count Audit
    ws8 = wb.create_sheet("Discretization_Audit")
    ws8.append(["Audit Parameter", "Raw Input", "Final Discretized", "Details / Error"])
    if isinstance(discretization_audit, dict):
        d = discretization_audit
        dc = d.get("criteria") or {}
        for row in [
            ["Status", "Enabled", "Active", f"L_max={dc.get('max_reach_length_m')} m, Delta_z_max={dc.get('max_elevation_step_m')} m, L_min={dc.get('min_reach_length_m')} m"],
            ["Node / Junction Count", d.get("raw_node_count"), d.get("final_node_count"), f"+{d.get('nodes_inserted_length')} length, +{d.get('nodes_inserted_elevation')} elev-break, -{d.get('nodes_merged_micro')} micro-merged"],
            ["Pipe / Reach Count", d.get("raw_link_count"), d.get("final_link_count"), f"{d.get('links_split_count')} split, {d.get('links_merged_count')} merged"],
            ["Total Network Length (m)", d.get("total_length_before_m"), d.get("total_length_after_m"), f"|dL| = {d.get('length_conservation_error_m', 0.0):.2e} m"],
            ["Total Nodal Demand (L/s)", d.get("total_demand_before"), d.get("total_demand_after"), f"|dQ| = {d.get('demand_conservation_error', 0.0):.2e}"],
            ["Total Demand Weight", d.get("total_weight_before"), d.get("total_weight_after"), f"|dW| = {d.get('weight_conservation_error', 0.0):.2e}"],
            ["Protected Boundary Elements", d.get("protected_nodes_count"), d.get("protected_links_count"), "Protected nodes / protected links preserved"],
        ]:
            ws8.append(row)
    else:
        ws8.append(["Status", "Disabled", "Raw topology preserved", f"Active junctions={qa.get('n_junctions', 0)}"])
    style_header(ws8)

    # Sheet 9: N-1 Pipe Breakage Contingency (PDA) & Bridge Classification
    if isinstance(n_minus_1_audit, dict) and n_minus_1_audit.get("enabled"):
        ws9 = wb.create_sheet("N_Minus_1_PDA_Audit")
        ws9.append([
            "Scenario", "Broken_Pipe", "Selection_Reason", "HCI", "Is_Bridge",
            "Disconnected_Nodes", "ADF", "ADF_Crit", "P_min_Res_m", "v_max_mps",
            "Todini_Ir", "Bottleneck_DN_Next", "Status",
        ])
        for sc in n_minus_1_audit.get("scenarios") or []:
            bn_str = "; ".join(
                f"{b['pipe_id']}->DN{b['recommended_dn_next_mm']:g}"
                if b.get("recommended_dn_next_mm")
                else f"{b['pipe_id']}->MAX"
                for b in (sc.get("bottleneck_pipes") or [])
            ) or "None"
            ws9.append([
                sc.get("scenario_index"),
                sc.get("broken_pipe_id"),
                sc.get("selection_reason"),
                sc.get("hci"),
                "YES" if sc.get("is_bridge") else "NO",
                ", ".join(sc.get("disconnected_nodes") or []) or "None",
                sc.get("adf"),
                sc.get("adf_crit") if sc.get("adf_crit") is not None else "N/A",
                sc.get("p_min_res_m"),
                sc.get("v_max_mps"),
                sc.get("todini_ir"),
                bn_str,
                sc.get("status"),
            ])
        style_header(ws9)

        # Sheet 10: Isolation Valve Placement Plan & Segments
        ws10 = wb.create_sheet("Isolation_Valve_Schedule")
        ws10.append(["Valve_ID", "Placement_Type", "Location_Node", "Pipe_ID", "Position_m", "Diameter_mm", "Rule"])
        vplan = n_minus_1_audit.get("isolation_valve_plan") or {}
        for vrec in vplan.get("valves") or []:
            ws10.append([
                vrec.get("valve_id"),
                vrec.get("placement_type"),
                vrec.get("location_node"),
                vrec.get("pipe_id"),
                vrec.get("position_m"),
                vrec.get("diameter_mm"),
                vrec.get("rule"),
            ])
        style_header(ws10)

    # Sheet 11: Baseline vs. Current Scenario Delta Comparison
    if isinstance(baseline_comparison, dict) and baseline_comparison.get("rows"):
        ws11 = wb.create_sheet("Baseline_Scenario_Delta")
        ws11.append(["Metric", "Unit", "Baseline", "Current", "Delta", "Delta_Pct"])
        for row in baseline_comparison["rows"]:
            ws11.append([
                row.get("Metric"),
                row.get("Unit"),
                row.get("Baseline") if row.get("Baseline") is not None else "N/A",
                row.get("Current") if row.get("Current") is not None else "N/A",
                row.get("Delta") if row.get("Delta") is not None else "N/A",
                f"{row['Delta_Pct']:+.2f}%" if row.get("Delta_Pct") is not None else "N/A",
            ])
        style_header(ws11)

    for ws in wb.worksheets:
        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 46)

    wb.save(xlsx_path)
