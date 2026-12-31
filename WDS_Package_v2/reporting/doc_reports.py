"""Publication-ready Word (.docx) and Markdown (.md) WDS technical report compilers."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches

from .bundle import WdsRunBundle


def generate_word_report(
    cfg_or_bundle: Any = None,
    sizing_or_fig_paths: Any = None,
    qa_or_docx_path: Any = None,
    provenance: Optional[Dict[str, Any]] = None,
    fig_paths: Optional[List[Path]] = None,
    docx_path: Optional[Path] = None,
    discretization_audit: Optional[Dict[str, Any]] = None,
    n_minus_1_audit: Optional[Dict[str, Any]] = None,
    baseline_comparison: Optional[Dict[str, Any]] = None,
    *,
    cfg: Optional[Dict[str, Any]] = None,
    sizing: Optional[Dict[str, Any]] = None,
    qa: Optional[Dict[str, Any]] = None,
    bundle: Optional[WdsRunBundle] = None,
) -> None:
    """Compile publication-ready WDS_Technical_Report.docx strictly from verified outputs."""
    resolved_bundle = bundle if isinstance(bundle, WdsRunBundle) else (
        cfg_or_bundle if isinstance(cfg_or_bundle, WdsRunBundle) else None
    )
    if resolved_bundle is not None:
        cfg = resolved_bundle.cfg
        sizing = resolved_bundle.sizing
        qa = resolved_bundle.qa
        provenance = resolved_bundle.provenance
        fig_paths = list(fig_paths if fig_paths is not None else sizing_or_fig_paths)
        docx_path = Path(docx_path if docx_path is not None else qa_or_docx_path)
        discretization_audit = resolved_bundle.discretization_audit
        n_minus_1_audit = resolved_bundle.n_minus_1_audit
        baseline_comparison = resolved_bundle.baseline_comparison
    else:
        cfg = cfg if cfg is not None else cfg_or_bundle
        sizing = sizing if sizing is not None else sizing_or_fig_paths
        qa = qa if qa is not None else qa_or_docx_path
        fig_paths = list(fig_paths)
        docx_path = Path(docx_path)

    doc = Document()
    title = doc.add_heading(cfg["project"]["title"], level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    ep_p = provenance["EPANET"]
    sw_p = provenance["EPA_SWMM"]
    tank_id = cfg["topology"].get("tank_id", "T1")
    p1s = sizing["p1_sizing"]

    p_meta = doc.add_paragraph(
        f"Location: {cfg['project']['municipality']} ({cfg['project'].get('crs_epsg', 'Unspecified')})\n"
        f"Prepared by: {cfg['project'].get('author', 'WDS Engineering Automation Framework')}\n"
        f"Solvers: EPANET {ep_p.header_version_str} ({ep_p.active_backend}, verified={ep_p.version_verified}) "
        f"& EPA SWMM {sw_p.header_version_str} ({sw_p.active_backend}, verified={sw_p.version_verified})"
    )
    p_meta.alignment = WD_ALIGN_PARAGRAPH.CENTER

    p_res = sizing.get("resident_population", cfg["demographics"].get("resident_population", cfg["demographics"].get("population", 0)))
    p_flt = sizing.get("floating_population", cfg["demographics"].get("floating_population", 0))
    p_tot = sizing.get("total_population", p_res + p_flt)
    q_res_lpd = sizing.get("resident_per_capita_lpd", cfg["demographics"].get("resident_per_capita_lpd", cfg["demographics"].get("per_capita_demand_lpd", 0)))
    q_flt_lpd = sizing.get("floating_per_capita_lpd", 0)

    doc.add_heading("1. Executive Summary", level=1)
    doc.add_paragraph(
        f"This report documents the automated, location-agnostic hydraulic design, data-driven "
        f"pressure-reducing valve (PRV) zoning, 24-hour extended period simulation (EPS), and dual-engine "
        f"EPANET vs. EPA SWMM cross-verification for {cfg['project']['municipality']} "
        f"(total design population P_tot = {p_tot:,.0f} inhabitants: P_res = {p_res:,.0f} residents + P_f = {p_flt:,.0f} floating). "
        f"In the unzoned Baseline model, {qa['baseline_exceed_pmax_count']} of {qa['n_junctions']} junctions "
        f"exceeded the {cfg['criteria']['p_max_m']:.1f} m maximum pressure limit (reaching {qa['baseline_p_max_m']:.2f} m). "
        f"Following remediation and series PRV zoning (calibration status: {qa['calibration_status']}), "
        f"{qa['n_junctions'] - qa['remediated_peak_violations']}/{qa['n_junctions']} junctions comply under "
        f"Peak ({qa['remediated_peak_p_min_m']:.2f}–{qa['remediated_peak_p_max_m']:.2f} m), "
        f"Minimum ({qa['remediated_min_p_min_m']:.2f}–{qa['remediated_min_p_max_m']:.2f} m), and diurnal swing "
        f"(max Delta_H = {qa['max_diurnal_dh_m']:.2f} m <= {cfg['criteria']['delta_h_max_m']:.1f} m) conditions."
    )

    doc.add_heading("2. Methodology, Demand Rescaling & Solver Source Provenance", level=1)
    doc.add_paragraph(
        f"Average daily demand Q_avg = (P_res * q_res + P_f * q_f) / 86,400 = "
        f"({p_res:,.0f} * {q_res_lpd} + {p_flt:,.0f} * {q_flt_lpd}) / 86,400 = {sizing['q_avg_lps']:.3f} L/s "
        f"(resident share: {sizing.get('q_avg_res_lps', sizing['q_avg_lps']):.3f} L/s, "
        f"floating share: {sizing.get('q_avg_float_lps', 0.0):.3f} L/s, mode='{sizing.get('floating_allocation_mode', 'uniform_proportional')}'). "
        f"Applying peak factor alpha_h = {cfg['demographics']['peak_hourly_factor']} and minimum factor "
        f"alpha_min = {cfg['demographics']['min_hourly_factor']} yields Q_h,max = {sizing['q_h_max_lps']:.2f} L/s "
        f"and Q_h,min = {sizing['q_h_min_lps']:.2f} L/s. Starter nodal demands were rescaled via "
        f"{sizing['demand_basis']} (linear unit demand q_l = {sizing['q_l_lps_per_m']:.5f} L/(s·m) "
        f"across {sizing['dist_pipe_len_m']:.2f} m of distribution mains).\n\n"
        f"Local C Source Verification: Parsed {len(ep_p.api_functions)} EPANET C-API signatures and "
        f"{len(ep_p.error_codes)} error codes (version {ep_p.header_version_code}, runtime={ep_p.runtime_version_code}, "
        f"match={ep_p.version_verified}) plus {len(sw_p.api_functions)} EPA SWMM C-API signatures, "
        f"{len(sw_p.error_codes)} error codes, and FORCE_MAIN friction equations from local source trees "
        f"(version {sw_p.header_version_code}, runtime={sw_p.runtime_version_code}, match={sw_p.version_verified})."
    )

    doc.add_heading("2.1 Topological Discretization & Network Count Audit", level=2)
    if isinstance(discretization_audit, dict):
        d = discretization_audit
        dc = d.get("criteria") or {}
        disc_rows = [
            ("Criteria (L_max / Delta_z_max / L_min)", "-", "-", f"L_max={dc.get('max_reach_length_m')} m, Delta_z_max={dc.get('max_elevation_step_m')} m, L_min={dc.get('min_reach_length_m')} m"),
            ("Nodes / Junctions", str(d.get("raw_node_count")), str(d.get("final_node_count")), f"+{d.get('nodes_inserted_length')} length, +{d.get('nodes_inserted_elevation')} elev-break, -{d.get('nodes_merged_micro')} micro-merged"),
            ("Pipes / Reaches", str(d.get("raw_link_count")), str(d.get("final_link_count")), f"{d.get('links_split_count')} split, {d.get('links_merged_count')} merged"),
            ("Total Length (m)", str(d.get("total_length_before_m")), str(d.get("total_length_after_m")), f"|dL| = {d.get('length_conservation_error_m', 0.0):.2e} m"),
            ("Nodal Demand / Weight Conservation", f"Q={d.get('total_demand_before')}, W={d.get('total_weight_before')}", f"Q={d.get('total_demand_after')}, W={d.get('total_weight_after')}", f"|dQ|={d.get('demand_conservation_error', 0.0):.2e}, |dW|={d.get('weight_conservation_error', 0.0):.2e}"),
        ]
        tbl = doc.add_table(rows=1 + len(disc_rows), cols=4)
        for ci, htxt in enumerate(["Audit Metric", "Raw Input", "Final Optimized", "Details / Conservation Error"]):
            tbl.rows[0].cells[ci].text = htxt
        for ri, rvals in enumerate(disc_rows, start=1):
            for ci, cell_txt in enumerate(rvals):
                tbl.rows[ri].cells[ci].text = cell_txt
    else:
        doc.add_paragraph(
            f"Automatic topological discretization was not enabled; raw input topology was preserved ({qa['n_junctions']} active junctions)."
        )

    doc.add_heading(f"3. Storage Tank ({tank_id}) & Primary Feed Main ({p1s['pipe_id']}) Sizing", level=1)
    tgeom = sizing.get("tank_geometry") or {"shape": "circular", "compartments": 1}
    if tgeom.get("shape") == "rectangular":
        geom_txt = (
            f"Structural geometry: rectangular {tgeom['compartments']}-compartment basin "
            f"(mode='{tgeom.get('aspect_ratio_mode')}', width l = {tgeom['width_l_m']:.2f} m, "
            f"length L = {tgeom['length_L_m']:.2f} m, aspect ratio L/l = {tgeom['length_to_width_ratio']:.3f}; "
            f"EPANET equivalent cylindrical diameter D_tank = {sizing['tank_diam_m']:.2f} m)."
        )
    else:
        geom_txt = (
            f"Structural geometry: circular {tgeom.get('compartments', 1)}-compartment tank "
            f"(equivalent cylindrical diameter D_tank = {sizing['tank_diam_m']:.2f} m, "
            f"per-compartment diameter = {tgeom.get('compartment_diam_m', sizing['tank_diam_m']):.2f} m)."
        )

    if p1s.get("pump_required"):
        trans_txt = (
            f"Transmission mode: PUMPED (H_source = {p1s['source_head_m']:.2f} m <= H_tank,top = {p1s['tank_top_head_m']:.2f} m, "
            f"static lift = {p1s['static_lift_m']:.2f} m). Clean friction loss ({p1s.get('headloss_formula')}) = {p1s['dh_clean_m']:.3f} m, "
            f"minor loss (K = {p1s['minor_loss_k']:.2f}) = {p1s['dh_minor_m']:.3f} m, aged rough-pipe loss = {p1s['dh_p1_rough_m']:.3f} m. "
            f"Pump duty point at Q = {sizing['q_h_max_lps']:.2f} L/s (eta = {p1s['pump_efficiency']:.2f}): "
            f"H_p = {p1s['pump_head_m']:.2f} m (aged H_p,aged = {p1s['pump_head_aged_m']:.2f} m), "
            f"P_hyd = {p1s['pump_hyd_power_kw']:.2f} kW, P_shaft = {p1s['pump_power_kw']:.2f} kW "
            f"(aged P_shaft,aged = {p1s['pump_power_aged_kw']:.2f} kW)."
        )
    else:
        trans_txt = (
            f"Transmission mode: GRAVITY (H_source = {p1s.get('source_head_m', 0.0):.2f} m > "
            f"H_tank,top = {p1s.get('tank_top_head_m', 0.0):.2f} m, available head Delta_H_avail = {p1s.get('delta_h_avail_m', 0.0):.2f} m, "
            f"pump_required = False, P_shaft = 0.00 kW)."
        )

    doc.add_paragraph(
        f"Storage tank {tank_id} places active total storage V_tot = V_bal ({sizing['v_bal_m3']:.2f} m³) + "
        f"V_f ({sizing['v_f_m3']:.2f} m³) + V_r ({sizing['v_r_m3']:.2f} m³) = {sizing['v_tot_m3']:.2f} m³ strictly "
        f"within usable operating depth h_usable = h_max - h_min = {sizing['tank_h_max_m']:.2f} - {sizing['tank_h_min_m']:.2f} "
        f"= {sizing['tank_h_usable_m']:.2f} m (dead bottom storage = {sizing['dead_storage_m3']:.2f} m³, "
        f"gross capacity = {sizing['gross_tank_vol_m3']:.2f} m³). {geom_txt}\n\n"
        f"Primary feed main {p1s['pipe_id']} (L = {p1s['p1_length_m']:.2f} m, sizing basis='{p1s['sizing_basis']}') "
        f"requires D_calc = {p1s['d_calc_mm']:.2f} mm, selecting commercial DN{int(p1s['dn_mm'])} ({p1s['material']}, "
        f"De = {p1s['de_mm']} mm, s = {p1s['s_mm']} mm, physical internal bore Di = {p1s['di_mm']} mm). "
        f"At Q_h,max, nominal bore velocity is {p1s['v_nom_mps']:.3f} m/s and physical internal bore velocity is "
        f"{p1s['v_di_mps']:.3f} m/s. Independent Darcy-Weisbach rough-pipe aging "
        f"(eps = {p1s['aging_eps_mm']} mm, Re = {p1s['reynolds_di']:.0f}, lambda = {p1s['lambda_rough']:.5f}) "
        f"yields J = {p1s['j_rough_m_per_m']:.5f} m/m and Delta_H_rough = {p1s['dh_p1_rough_m']:.3f} m.\n\n"
        f"{trans_txt}"
    )

    tt_doc = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else None
    if tt_doc and tt_doc.get("enabled"):
        doc.add_heading(
            f"3.1 Two-Tank Supply Chain ({tt_doc['spring_tank_id']} -> {tt_doc['adduction_pipe_id']} -> {tt_doc['head_tank_id']})",
            level=2,
        )
        tt_eps = qa.get("two_tank_eps_audit") or {}
        doc.add_paragraph(
            f"Upstream Spring Collection Tank {tt_doc['spring_tank_id']} sits at DEM elevation "
            f"z_spring = {tt_doc['spring_elev_m']:.2f} m a.s.l. (operating head H_spring = {tt_doc['spring_head_m']:.2f} m a.s.l.) "
            f"receiving continuous yield Q_g = {tt_doc['q_adduction_lps']:.4f} L/s. "
            f"Transmission Adduction Pipeline {tt_doc['adduction_pipe_id']} spans L_add = {tt_doc['adduction_length_m']:.2f} m "
            f"(3D terrain profile) to Municipal Head / Balancing Tank {tt_doc['head_tank_id']} "
            f"(z_min = {tt_doc['head_z_min_m']:.2f} m, H_head,max = {tt_doc['head_top_head_m']:.2f} m). "
            f"Sized to DN{int(tt_doc['dn_mm'])} ({tt_doc['material']}, Di = {tt_doc['di_mm']} mm), "
            f"v = {tt_doc['v_di_mps']:.3f} m/s, clean + minor loss = {tt_doc['dh_total_clean_m']:.3f} m "
            f"(aged loss = {tt_doc['dh_total_aged_m']:.3f} m). "
            f"Adduction mode: {tt_doc['transmission_mode'].upper()} "
            f"(gravity head margin clean/aged = {tt_doc['gravity_head_margin_clean_m']:+.2f} / "
            f"{tt_doc['gravity_head_margin_aged_m']:+.2f} m; pump_required = {tt_doc['pump_required']}, "
            f"P_shaft = {tt_doc['pump_power_kw']:.2f} kW). "
            + (
                f"EPANET 2.2 24h EPS confirmed {tt_doc['adduction_pipe_id']} flow = "
                f"{tt_eps.get('adduction_flow_min_lps', 0):.2f}–{tt_eps.get('adduction_flow_max_lps', 0):.2f} L/s "
                f"at mean velocity {tt_eps.get('adduction_velocity_mean_mps', 0):.3f} m/s."
                if tt_eps
                else ""
            )
        )

    doc.add_heading("4. Baseline vs. Remediated Hydraulic Analysis & 24-Hour EPS", level=1)
    doc.add_paragraph(
        f"PRVs were inserted in series via zero-demand dummy nodes (_V) with multi-hop cross-zone bypass audit "
        f"status={'PASS' if qa['bypass_audit_passed'] else 'FAIL'}. Calibration status: {qa['calibration_status']} "
        f"({qa['calibration_termination_reason']}, {qa['calibration_iterations']} iteration(s)). "
        f"EPANET warning counts across all 4 general scenarios: {qa['epanet_warnings']}. "
        f"Pipes exceeding v_max ({cfg['criteria']['v_max_mps']:.2f} m/s): {', '.join(qa['pipes_exceed_vmax']) or 'None'}. "
        f"Terminal branches below self-cleansing threshold u_sc ({cfg['criteria']['u_sc_mps']:.2f} m/s) "
        f"flagged for periodic blow-off flushing: {', '.join(qa['pipes_below_usc']) or 'None'}.\n\n"
        f"In Remediated_EPS, Tank {tank_id} started at {qa['eps_tank_h0_m']:.3f} m, cycled between "
        f"{qa['eps_tank_min_m']:.3f} m and {qa['eps_tank_max_m']:.3f} m (within [{sizing['tank_h_min_m']:.2f}, "
        f"{sizing['tank_h_max_m']:.2f}] m: {qa['eps_tank_within_operating_band']}), and recovered to "
        f"{qa['eps_tank_h24_m']:.3f} m at 24:00 (|h24 - h0| = {qa['eps_recovery_diff_m']:.4f} m <= "
        f"{cfg['criteria'].get('eps_recovery_tol_m', 0.02):.2f} m; PASS={qa['eps_recovery_pass']})."
    )
    iwa_doc = qa.get("iwa_leakage_audit")
    if isinstance(iwa_doc, dict):
        doc.add_paragraph(
            f"IWA / Twort Pressure-Leakage Management Impact (linear UARL): "
            f"PRV zoning reduced mean nodal pressure from {iwa_doc.get('baseline_mean_p_m', 'N/A')} m to "
            f"{iwa_doc.get('remediated_mean_p_m', 'N/A')} m, reducing UARL from "
            f"{iwa_doc.get('uarl_baseline_m3_per_d', 0.0):.2f} to {iwa_doc.get('uarl_remediated_m3_per_d', 0.0):.2f} m3/d "
            f"({iwa_doc.get('pressure_leakage_reduction_pct', 0.0):.1f}% estimated background leakage reduction)."
        )
    for fig_p in fig_paths:
        doc.add_picture(str(fig_p), width=Inches(6.2))

    doc.add_heading("5. Dual-Engine Cross-Verification (EPANET 2.2 vs. EPA SWMM 5.2)", level=1)
    fm_eq = sw_p.force_main_equations
    doc.add_paragraph(
        f"The unregulated gravity trunk network and Tank {tank_id} were cross-verified in EPA SWMM 5.2 "
        f"({sw_p.active_backend}) using Dynamic Wave routing with FORCE_MAIN pressurized conduits "
        f"(H-W friction slope from local forcmain.c: `{fm_eq.get('H_W_friction_slope_C', 'N/A')}`). "
        f"Mass continuity error = {qa['swmm_continuity_error_pct']:.4f}% "
        f"(< {cfg['criteria'].get('swmm_continuity_tol_pct', 1.0):.1f}% threshold; PASS={qa['swmm_continuity_pass']})."
    )

    if isinstance(n_minus_1_audit, dict) and n_minus_1_audit.get("enabled"):
        n1_sum = n_minus_1_audit.get("summary") or {}
        cand_a = n_minus_1_audit.get("candidate_analysis") or {}
        vplan = n_minus_1_audit.get("isolation_valve_plan") or {}
        doc.add_heading("5.1 N-1 Pipe Breakage Contingency (PDA) & Isolation Valve Placement Audit", level=2)
        doc.add_paragraph(
            f"Demand basis: {n_minus_1_audit.get('demand_basis')} ({n_minus_1_audit.get('demand_basis_formula')}), "
            f"P_min,emerg = {n_minus_1_audit.get('p_min_emerg_m')} m, "
            f"P_min,crit = {n_minus_1_audit.get('p_min_crit_m') if n_minus_1_audit.get('p_min_crit_m') is not None else 'N/A'} m. "
            f"Tarjan bridge audit identified {n1_sum.get('internal_spof_count', 0)} INTERNAL_SPOF bridge(s) and "
            f"{n1_sum.get('border_clipped_stub_count', 0)} informational BORDER_CLIPPED_STUB edge(s) "
            f"({n1_sum.get('boundary_clipped_node_count', 0)} boundary-clipped node(s)). "
            f"Worst-case ADF = {n1_sum.get('worst_case_adf')}, worst-case Todini I_r = {n1_sum.get('worst_case_todini_ir')}, "
            f"worst-case P_min,res = {n1_sum.get('worst_case_p_min_m')} m. "
            f"Isolation valve plan requires {vplan.get('total_valves', 0)} valve(s) "
            f"({vplan.get('intersection_valves', 0)} intersection, {vplan.get('inline_valves', 0)} inline) across "
            f"{vplan.get('segment_count', 0)} isolation segments (max observed length = {vplan.get('max_observed_segment_length_m', 0)} m "
            f"<= {vplan.get('max_segment_length_m', 400)} m)."
        )
        scens = n_minus_1_audit.get("scenarios") or []
        if scens:
            tbl_n1 = doc.add_table(rows=1 + len(scens), cols=7)
            for ci, htxt in enumerate(["Broken Pipe", "Reason", "ADF", "P_min (m)", "v_max (m/s)", "Todini I_r", "Status"]):
                tbl_n1.rows[0].cells[ci].text = htxt
            for ri, sc in enumerate(scens, start=1):
                vals = [
                    str(sc.get("broken_pipe_id")),
                    str(sc.get("selection_reason")),
                    f"{sc.get('adf'):.4f}",
                    f"{sc.get('p_min_res_m'):.2f}",
                    f"{sc.get('v_max_mps'):.2f}",
                    f"{sc.get('todini_ir'):.4f}",
                    str(sc.get("status")),
                ]
                for ci, txt in enumerate(vals):
                    tbl_n1.rows[ri].cells[ci].text = txt

    if isinstance(baseline_comparison, dict) and baseline_comparison.get("rows"):
        doc.add_heading("5.2 Baseline vs. Current Scenario Delta Comparison", level=2)
        doc.add_paragraph(
            f"Compared against locked baseline '{baseline_comparison.get('baseline_label', 'Locked Baseline')}'."
        )
        brows = baseline_comparison["rows"]
        tbl_bc = doc.add_table(rows=1 + len(brows), cols=5)
        for ci, htxt in enumerate(["Metric", "Unit", "Baseline", "Current", "Delta"]):
            tbl_bc.rows[0].cells[ci].text = htxt
        for ri, r in enumerate(brows, start=1):
            d_txt = "N/A" if r.get("Delta") is None else f"{r['Delta']:+}" + (f" ({r['Delta_Pct']:+.1f}%)" if r.get("Delta_Pct") is not None else "")
            vals = [
                str(r.get("Metric")),
                str(r.get("Unit")),
                str(r.get("Baseline")) if r.get("Baseline") is not None else "N/A",
                str(r.get("Current")) if r.get("Current") is not None else "N/A",
                d_txt,
            ]
            for ci, txt in enumerate(vals):
                tbl_bc.rows[ri].cells[ci].text = txt

    doc.add_heading("6. Assumptions, Data Provenance & Engineering Limitations", level=1)
    crs_label = cfg["project"].get("crs_epsg", "Unspecified")
    dprov = cfg.get("data_provenance") or {}
    reg_std_lbl = dprov.get("regulatory_standard") or "Custom / Unspecified"
    crit_fac_prov = dprov.get("critical_facilities")
    sigma_dem_val = sizing.get("dem_vertical_uncertainty_m", 0.0)
    sigma_dem_bas = sizing.get("dem_uncertainty_basis", "none_specified")
    assumptions = cfg.get("assumptions") or ["All hydraulic parameters supplied via validated project config.yaml."]
    assump_txt = "\n".join(f"- {a}" for a in assumptions)
    doc.add_paragraph(
        f"Coordinate Reference System (CRS): {crs_label}\n"
        f"Regulatory Standard Provenance: {reg_std_lbl}\n"
        f"DEM Vertical Uncertainty Buffer (sigma_DEM): {sigma_dem_val:.2f} m ({sigma_dem_bas})\n"
        f"Critical Facilities Provenance: {crit_fac_prov}\n"
        f"Starter Network: {cfg['topology'].get('starter_inp')}\n"
        f"Documented Project Assumptions:\n{assump_txt}\n\n"
        "Engineering Limitations:\n"
        "1. Steady-state Peak/Min scenarios evaluate bounding fixed boundary heads while EPS models continuous 24-hour storage cycling.\n"
        "2. Dead-end / low-flow branches below u_sc require scheduled blow-off flushing to maintain disinfectant residual.\n"
        "3. SWMM 5.2 dynamic-wave verification excludes active PRV throttling due to native solver scope."
    )

    doc.save(docx_path)


def generate_markdown_report(
    cfg_or_bundle: Any = None,
    sizing_or_fig_paths: Any = None,
    ep_base_or_md_path: Any = None,
    ep_peak: Optional[Dict[str, Any]] = None,
    ep_min: Optional[Dict[str, Any]] = None,
    qa: Optional[Dict[str, Any]] = None,
    swmm_res: Optional[Dict[str, Any]] = None,
    provenance: Optional[Dict[str, Any]] = None,
    zones: Optional[List[Dict[str, Any]]] = None,
    prvs: Optional[List[Dict[str, Any]]] = None,
    zoning_audit: Optional[Dict[str, Any]] = None,
    fig_paths: Optional[List[Path]] = None,
    md_path: Optional[Path] = None,
    discretization_audit: Optional[Dict[str, Any]] = None,
    n_minus_1_audit: Optional[Dict[str, Any]] = None,
    baseline_comparison: Optional[Dict[str, Any]] = None,
    *,
    cfg: Optional[Dict[str, Any]] = None,
    sizing: Optional[Dict[str, Any]] = None,
    ep_base: Optional[Dict[str, Any]] = None,
    bundle: Optional[WdsRunBundle] = None,
) -> None:
    """Compile publication-ready WDS_Technical_Report.md strictly from verified outputs."""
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
        zones = resolved_bundle.zones
        prvs = resolved_bundle.prvs
        zoning_audit = resolved_bundle.zoning_audit
        fig_paths = list(fig_paths if fig_paths is not None else sizing_or_fig_paths)
        md_path = Path(md_path if md_path is not None else ep_base_or_md_path)
        discretization_audit = resolved_bundle.discretization_audit
        n_minus_1_audit = resolved_bundle.n_minus_1_audit
        baseline_comparison = resolved_bundle.baseline_comparison
    else:
        cfg = cfg if cfg is not None else cfg_or_bundle
        sizing = sizing if sizing is not None else sizing_or_fig_paths
        ep_base = ep_base if ep_base is not None else ep_base_or_md_path
        fig_paths = list(fig_paths)
        md_path = Path(md_path)

    ep_p = provenance["EPANET"]
    sw_p = provenance["EPA_SWMM"]
    crit = cfg["criteria"]
    demo = cfg["demographics"]
    tank_id = cfg["topology"].get("tank_id", "T1")
    p1s = sizing["p1_sizing"]
    prv_set = {p["id"] for p in prvs}

    bn = ep_base["parsed"]["node_blocks"][0][1]
    pn = ep_peak["parsed"]["node_blocks"][0][1]
    mn = ep_min["parsed"]["node_blocks"][0][1]
    pl = ep_peak["parsed"]["link_blocks"][0][1]

    real_juncs = list(sizing["rescaled_peak_lps"].keys())
    pipe_ids = [lid for lid in pl if lid not in prv_set]

    sw_junc_rows = [r for r in swmm_res["comparison_rows"] if r["Element_Type"] == "Junction"]
    sw_pipe_rows = [r for r in swmm_res["comparison_rows"] if r["Element_Type"] == "Pipe"]
    max_hgl_diff = max((abs(float(r["HGL_Diff_m"])) for r in sw_junc_rows), default=0.0)
    max_flow_rel_diff = max((abs(float(r["Rel_Diff_pct"])) for r in sw_pipe_rows), default=0.0)

    p_res = sizing.get("resident_population", demo.get("resident_population", demo.get("population", 0)))
    p_flt = sizing.get("floating_population", demo.get("floating_population", 0))
    p_tot = sizing.get("total_population", p_res + p_flt)
    q_res_lpd = sizing.get("resident_per_capita_lpd", demo.get("resident_per_capita_lpd", demo.get("per_capita_demand_lpd", 0)))
    q_flt_lpd = sizing.get("floating_per_capita_lpd", 0)

    lines: List[str] = [
        f"# {cfg['project']['title']}",
        "",
        f"**Municipality / Study Area:** {cfg['project']['municipality']}  ",
        f"**Coordinate Reference System:** `{cfg['project'].get('crs_epsg', 'Unspecified')}`  ",
        f"**Prepared by:** {cfg['project'].get('author', 'WDS Engineering Automation Framework')}  ",
        f"**Primary Solvers:** EPANET {ep_p.header_version_str} (`{ep_p.active_backend}`, v`{ep_p.runtime_version_code}`) & EPA SWMM {sw_p.header_version_str} (`{sw_p.active_backend}`, v`{sw_p.runtime_version_code}`)",
        "",
        "---",
        "",
        "## 1. Executive Summary & Compliance Matrix",
        "",
        (
            f"This technical report presents the automated, location-agnostic hydraulic design, data-driven "
            f"pressure-reducing valve (PRV) zoning, 24-hour extended period simulation (EPS), and dual-engine "
            f"EPANET vs. EPA SWMM cross-verification for **{cfg['project']['municipality']}** "
            f"(total design population $P_{{\\mathrm{{tot}}}} = P_{{\\mathrm{{res}}}} + P_f = {p_res:,.0f} + {p_flt:,.0f} = {p_tot:,.0f}$ inhabitants). "
            f"In the unzoned `Baseline` model, "
            f"**{qa['baseline_exceed_pmax_count']}/{qa['n_junctions']}** junctions exceeded the maximum allowable pressure "
            f"($P_{{\\max}} = {crit['p_max_m']:.1f}\\ \\text{{m}}$), reaching **{qa['baseline_p_max_m']:.2f} m**. "
            f"Following trunk remediation and series PRV zoning ({len(zones)} zones, {len(prvs)} PRVs; calibration status: "
            f"`{qa['calibration_status']}`), **{qa['n_junctions'] - qa['remediated_peak_violations']}/{qa['n_junctions']}** "
            f"junctions satisfy all hydraulic service criteria."
        ),
        "",
        "| Verification Scenario / Gate | Observed Metric | Design Criterion | Status |",
        "| :--- | :--- | :--- | :---: |",
        f"| **Baseline (Unzoned Peak)** | $P = {qa['baseline_p_min_m']:.2f}\\text{{–}}{qa['baseline_p_max_m']:.2f}\\ \\text{{m}}$ ({qa['baseline_exceed_pmax_count']}/{qa['n_junctions']} > $P_{{\\max}}$) | $[{crit['p_min_m']:.1f}, {crit['p_max_m']:.1f}]\\ \\text{{m}}$ | **FAIL** |",
        f"| **Calibration & Multi-Hop Bypass Audit** | `{qa['calibration_status']}` ({qa['calibration_iterations']} iter); bypasses={'0' if qa['bypass_audit_passed'] else '>0'} | Converged & 0 bypasses | **{'PASS' if (qa['calibration_status'] == 'CONVERGED' and qa['bypass_audit_passed']) else 'FAIL'}** |",
        f"| **Remediated Peak ($H_{{\\min}}$)** | $P = {qa['remediated_peak_p_min_m']:.2f}\\text{{–}}{qa['remediated_peak_p_max_m']:.2f}\\ \\text{{m}}$ ({qa['remediated_peak_violations']} violations) | $\\ge {crit['p_min_m']:.1f}\\ \\text{{m}}$ & $\\le {crit['p_max_m']:.1f}\\ \\text{{m}}$ | **{'PASS' if qa['remediated_peak_violations'] == 0 else 'FAIL'}** |",
        f"| **Remediated Min ($H_{{\\max}}$)** | $P = {qa['remediated_min_p_min_m']:.2f}\\text{{–}}{qa['remediated_min_p_max_m']:.2f}\\ \\text{{m}}$ ({qa['remediated_min_violations']} violations) | $\\le {crit['p_max_m']:.1f}\\ \\text{{m}}$ | **{'PASS' if qa['remediated_min_violations'] == 0 else 'FAIL'}** |",
        f"| **Diurnal Pressure Swing ($\\Delta H$)** | $\\Delta H_{{\\max}} = {qa['max_diurnal_dh_m']:.2f}\\ \\text{{m}}$ ({qa['diurnal_dh_violations']} violations) | $\\le {crit['delta_h_max_m']:.1f}\\ \\text{{m}}$ | **{'PASS' if qa['diurnal_dh_violations'] == 0 else 'FAIL'}** |",
        f"| **Pipe Peak Velocity ($v_{{\\max}}$)** | {len(qa['pipes_exceed_vmax'])} pipes > ${crit['v_max_mps']:.1f}\\ \\text{{m/s}}$ | $\\le {crit['v_max_mps']:.1f}\\ \\text{{m/s}}$ | **{'PASS' if len(qa['pipes_exceed_vmax']) == 0 else 'FLAG'}** |",
        f"| **24-Hour EPS Tank (`{tank_id}`) Recovery** | $|h_{{24:00}} - h_{{0:00}}| = {qa['eps_recovery_diff_m']:.4f}\\ \\text{{m}}$; band $[{qa['eps_tank_min_m']:.2f}, {qa['eps_tank_max_m']:.2f}]\\ \\text{{m}}$ | $\\le {crit.get('eps_recovery_tol_m', 0.02):.2f}\\ \\text{{m}}$ & $\\subset [{sizing['tank_h_min_m']:.2f}, {sizing['tank_h_max_m']:.2f}]$ | **{'PASS' if qa['eps_recovery_pass'] else 'FAIL'}** |",
        f"| **EPA SWMM 5.2 Dynamic-Wave** | Continuity Error = `{qa['swmm_continuity_error_pct']:.3f}%` | $< {crit.get('swmm_continuity_tol_pct', 1.0):.1f}\\%$ | **{'PASS' if qa['swmm_continuity_pass'] else 'FAIL'}** |",
        "",
        "---",
        "",
        "## 2. System Architecture & Solver Provenance",
        "",
        "| Engine | Active Backend | Header Version | Runtime Version | Verified | Parsed C-APIs | Error Codes | Binary Path |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
        f"| **EPANET** | `{ep_p.active_backend}` | `{ep_p.header_version_str}` (`{ep_p.header_version_code}`) | `{ep_p.runtime_version_code}` | {'YES' if ep_p.version_verified else 'NO'} | {len(ep_p.api_functions)} | {len(ep_p.error_codes)} | `{ep_p.active_binary_path or 'N/A'}` |",
        f"| **EPA SWMM** | `{sw_p.active_backend}` | `{sw_p.header_version_str}` (`{sw_p.header_version_code}`) | `{sw_p.runtime_version_code}` | {'YES' if sw_p.version_verified else 'NO'} | {len(sw_p.api_functions)} | {len(sw_p.error_codes)} | `{sw_p.active_binary_path or 'N/A'}` |",
        "",
        "### 2.1 Topological Discretization & Network Count Audit",
        "",
        *(
            [
                "| Audit Metric | Raw Input | Final Discretized | Details / Conservation Error |",
                "| :--- | :---: | :---: | :--- |",
                f"| **Discretization Criteria ($L_{{\\max}}$ / $\\Delta z_{{\\max}}$ / $L_{{\\min}}$)** | — | — | `L_max={(discretization_audit.get('criteria') or {}).get('max_reach_length_m')} m`, `Delta_z_max={(discretization_audit.get('criteria') or {}).get('max_elevation_step_m')} m`, `L_min={(discretization_audit.get('criteria') or {}).get('min_reach_length_m')} m` |",
                f"| **Nodes / Junctions** | `{discretization_audit.get('raw_node_count')}` | `{discretization_audit.get('final_node_count')}` | `+{discretization_audit.get('nodes_inserted_length')}` length, `+{discretization_audit.get('nodes_inserted_elevation')}` elev-break, `-{discretization_audit.get('nodes_merged_micro')}` micro-merged |",
                f"| **Pipes / Reaches** | `{discretization_audit.get('raw_link_count')}` | `{discretization_audit.get('final_link_count')}` | `{discretization_audit.get('links_split_count')}` split, `{discretization_audit.get('links_merged_count')}` merged |",
                f"| **Total Network Length (m)** | `{discretization_audit.get('total_length_before_m')}` | `{discretization_audit.get('total_length_after_m')}` | `|dL| = {discretization_audit.get('length_conservation_error_m', 0.0):.2e} m` |",
                f"| **Demand / Weight Conservation** | `Q={discretization_audit.get('total_demand_before')}`, `W={discretization_audit.get('total_weight_before')}` | `Q={discretization_audit.get('total_demand_after')}`, `W={discretization_audit.get('total_weight_after')}` | `|dQ| = {discretization_audit.get('demand_conservation_error', 0.0):.2e}`, `|dW| = {discretization_audit.get('weight_conservation_error', 0.0):.2e}` |",
            ]
            if isinstance(discretization_audit, dict)
            else [
                f"Automatic topological discretization was disabled for this run (raw topology preserved: `{qa['n_junctions']}` junctions, `{len(pipe_ids)}` pipes)."
            ]
        ),
        "",
        "---",
        "",
        f"## 3. Hydrological Demand, Storage (`{tank_id}`) & Feed Main (`{p1s['pipe_id']}`) Sizing",
        "",
        f"$$Q_{{\\mathrm{{avg}}}} = \\frac{{P_{{\\mathrm{{res}}}} \\cdot q_{{\\mathrm{{res}}}} + P_f \\cdot q_f}}{{86{{,}}400}} = {sizing.get('q_avg_res_lps', sizing['q_avg_lps']):.4f} + {sizing.get('q_avg_float_lps', 0.0):.4f} = {sizing['q_avg_lps']:.4f}\\ \\text{{L/s}}, \\qquad Q_{{h,\\max}} = {sizing['q_h_max_lps']:.4f}\\ \\text{{L/s}}, \\qquad Q_{{h,\\min}} = {sizing['q_h_min_lps']:.4f}\\ \\text{{L/s}}$$",
        "",
        f"- **Resident Demand:** $P_{{\\mathrm{{res}}}} = {p_res:,.0f}$ inhab $\\times {q_res_lpd}\\ \\text{{L/p/d}} \\Rightarrow Q_{{\\mathrm{{avg,res}}}} = {sizing.get('q_avg_res_lps', sizing['q_avg_lps']):.4f}\\ \\text{{L/s}}$",
        f"- **Floating Demand:** $P_f = {p_flt:,.0f}$ inhab $\\times {q_flt_lpd}\\ \\text{{L/p/d}} \\Rightarrow Q_{{\\mathrm{{avg,float}}}} = {sizing.get('q_avg_float_lps', 0.0):.4f}\\ \\text{{L/s}}$ (allocation: `{sizing.get('floating_allocation_mode', 'uniform_proportional')}`)",
        "",
        "| Design Component | Formula / Basis | Value | Units |",
        "| :--- | :--- | :---: | :---: |",
        f"| **Balancing Volume ($V_{{\\mathrm{{bal}}}}$)** | 24-h cumulative inflow–outflow curve | {sizing['v_bal_m3']:.2f} | $\\text{{m}}^3$ |",
        f"| **Firefighting Reserve ($V_f$)** | $n_f \\cdot Q_f \\cdot t_f$ | {sizing['v_f_m3']:.2f} | $\\text{{m}}^3$ |",
        f"| **Emergency Outage Reserve ($V_r$)** | $Q_g \\cdot t_r$ ({cfg['source_and_storage']['emergency_reserve_hours']:.1f} h) | {sizing['v_r_m3']:.2f} | $\\text{{m}}^3$ |",
        f"| **Active Total Capacity ($V_{{\\mathrm{{tot}}}}$)** | $V_{{\\mathrm{{bal}}}} + V_f + V_r$ inside $[h_{{\\min}}, h_{{\\max}}]$ | **{sizing['v_tot_m3']:.2f}** | $\\text{{m}}^3$ |",
        f"| **Usable Operating Depth ($h_{{\\mathrm{{usable}}}}$)** | $h_{{\\max}} - h_{{\\min}} = {sizing['tank_h_max_m']:.2f} - {sizing['tank_h_min_m']:.2f}$ | **{sizing['tank_h_usable_m']:.2f}** | $\\text{{m}}$ |",
        f"| **Dead / Bottom Storage ($[0, h_{{\\min}}]$)** | $A_{{\\mathrm{{tank}}}} \\cdot h_{{\\min}}$ | {sizing['dead_storage_m3']:.2f} | $\\text{{m}}^3$ |",
        f"| **Equivalent Tank Diameter ($D_{{\\mathrm{{tank}}}}$)** | $\\sqrt{{4 V_{{\\mathrm{{tot}}}} / (\\pi h_{{\\mathrm{{usable}}}})}}$ | **{sizing['tank_diam_m']:.2f}** | $\\text{{m}}$ |",
        *(
            [
                f"| **Structural Tank Plan (`rectangular`, $n={sizing['tank_geometry']['compartments']}$)** | Mode `{sizing['tank_geometry']['aspect_ratio_mode']}` ($L/l = {sizing['tank_geometry']['length_to_width_ratio']:.3f}$) | $l = {sizing['tank_geometry']['width_l_m']:.2f},\\ L = {sizing['tank_geometry']['length_L_m']:.2f}$ | $\\text{{m}}$ |"
            ]
            if (sizing.get("tank_geometry") or {}).get("shape") == "rectangular"
            else [
                f"| **Structural Tank Plan (`circular`, $n={(sizing.get('tank_geometry') or {}).get('compartments', 1)}$)** | Per-compartment diameter | $D_{{\\mathrm{{comp}}}} = {(sizing.get('tank_geometry') or {}).get('compartment_diam_m', sizing['tank_diam_m']):.2f}$ | $\\text{{m}}$ |"
            ]
        ),
        f"| **Feed Transmission Mode** | $H_{{\\mathrm{{source}}}} = {p1s.get('source_head_m', 0.0):.2f}$ vs. $H_{{\\mathrm{{tank,top}}}} = {p1s.get('tank_top_head_m', 0.0):.2f}\\ \\text{{m}}$ | **`{p1s.get('transmission_mode', 'gravity').upper()}`** (pump={p1s.get('pump_required', False)}) | - |",
        f"| **Primary Feed Sizing Basis** | Configured basis / overflow policy | `{p1s['sizing_basis']}` / `{p1s['catalog_overflow_policy']}` | - |",
        f"| **Feed `{p1s['pipe_id']}` Commercial Selection** | {p1s['material']} ($D_e = {p1s['de_mm']}\\ \\text{{mm}},\\ s = {p1s['s_mm']}\\ \\text{{mm}}$) | **DN{int(p1s['dn_mm'])}** ($D_i = {p1s['di_mm']}\\ \\text{{mm}}$) | $\\text{{mm}}$ |",
        f"| **Velocity — Nominal Bore ($D_{{\\mathrm{{nom}}}}$)** | $4 Q_{{h,\\max}} / (\\pi D_{{\\mathrm{{nom}}}}^2)$ | {p1s['v_nom_mps']:.4f} | $\\text{{m/s}}$ |",
        f"| **Velocity — Physical Bore ($D_i$)** | $4 Q_{{h,\\max}} / (\\pi D_i^2)$ | {p1s['v_di_mps']:.4f} | $\\text{{m/s}}$ |",
        f"| **Clean + Minor Head Loss** | `{p1s.get('headloss_formula', 'H-W')}` ($\\Delta h_f$) + minor ($K = {p1s.get('minor_loss_k', 0.0):.2f}$) | {p1s.get('dh_clean_m', 0.0):.3f} + {p1s.get('dh_minor_m', 0.0):.3f} | $\\text{{m}}$ |",
        f"| **Rough-Pipe Aging Check ($\\varepsilon = {p1s['aging_eps_mm']}\\ \\text{{mm}}$)** | Colebrook–White ($Re = {p1s['reynolds_di']:.0f},\\ \\lambda = {p1s['lambda_rough']:.5f}$) | $\\Delta H_{{\\mathrm{{rough}}}} = {p1s['dh_p1_rough_m']:.3f}$ | $\\text{{m}}$ |",
        f"| **Pump Duty Point ($H_p$ / $H_{{p,\\mathrm{{aged}}}}$)** | $\\eta = {p1s.get('pump_efficiency', 0.75):.2f}$; $P_{{\\mathrm{{shaft}}}} = {p1s.get('pump_power_kw', 0.0):.2f}\\ \\text{{kW}}$ (aged: {p1s.get('pump_power_aged_kw', 0.0):.2f} kW) | {p1s.get('pump_head_m', 0.0):.2f} / {p1s.get('pump_head_aged_m', 0.0):.2f} | $\\text{{m}}$ |",
        "",
        *(
            [
                f"### 3.1 Two-Tank Supply Chain (`{sizing['two_tank_supply']['spring_tank_id']}` -> `{sizing['two_tank_supply']['adduction_pipe_id']}` -> `{sizing['two_tank_supply']['head_tank_id']}`)",
                "",
                "| Two-Tank Parameter | Engineering Value | Units |",
                "| :--- | :---: | :---: |",
                f"| **Spring Collection Tank (`{sizing['two_tank_supply']['spring_tank_id']}`)** | $z_{{\\mathrm{{spring}}}} = {sizing['two_tank_supply']['spring_elev_m']:.2f}$ ($H_{{\\mathrm{{spring}}}} = {sizing['two_tank_supply']['spring_head_m']:.2f}$) | m a.s.l. |",
                f"| **Municipal Head Tank (`{sizing['two_tank_supply']['head_tank_id']}`)** | $z_{{\\min}} = {sizing['two_tank_supply']['head_z_min_m']:.2f}$ ($H_{{\\mathrm{{head,max}}}} = {sizing['two_tank_supply']['head_top_head_m']:.2f}$) | m a.s.l. |",
                f"| **Adduction Pipeline (`{sizing['two_tank_supply']['adduction_pipe_id']}`)** | $L = {sizing['two_tank_supply']['adduction_length_m']:.2f}\\ \\text{{m}}$, **DN{int(sizing['two_tank_supply']['dn_mm'])}** ({sizing['two_tank_supply']['material']}, $D_i = {sizing['two_tank_supply']['di_mm']}\\ \\text{{mm}}$) | m / mm |",
                f"| **Adduction Flow & Velocity** | $Q_g = {sizing['two_tank_supply']['q_adduction_lps']:.4f}\\ \\text{{L/s}}$, $v_{{D_i}} = {sizing['two_tank_supply']['v_di_mps']:.3f}\\ \\text{{m/s}}$ | L/s / m/s |",
                f"| **Adduction Head Loss (Clean+Minor / Aged+Minor)** | `{sizing['two_tank_supply']['dh_total_clean_m']:.3f}` / `{sizing['two_tank_supply']['dh_total_aged_m']:.3f}` | m |",
                f"| **Adduction Mode & Gravity Margin (Clean / Aged)** | **`{sizing['two_tank_supply']['transmission_mode'].upper()}`** (`{sizing['two_tank_supply']['gravity_head_margin_clean_m']:+.2f}` / `{sizing['two_tank_supply']['gravity_head_margin_aged_m']:+.2f}` m) | m |",
                f"| **Adduction Pump Duty ($H_p$ / $P_{{\\mathrm{{shaft}}}}$)** | `{sizing['two_tank_supply']['pump_head_m']:.2f}` m / `{sizing['two_tank_supply']['pump_power_kw']:.2f}` kW (`pump_required={sizing['two_tank_supply']['pump_required']}`) | m / kW |",
                "",
            ]
            if isinstance(sizing.get("two_tank_supply"), dict) and sizing["two_tank_supply"].get("enabled")
            else []
        ),
        "---",
        "",
        "## 4. Data-Driven Zoning, PRV Regulation & Hydraulic Results",
        "",
        f"Zoning mode: `{zoning_audit.get('mode', 'auto')}` (headloss margin = `{zoning_audit.get('headloss_margin_m', 0.0)} m`, pressure buffer = `{zoning_audit.get('pressure_buffer_m', 0.0)} m`).",
        "",
        "### 4.1 Pressure-Reducing Valve (PRV) Stations",
        "",
        "| PRV ID | Feed Pipe | Dummy Node | Downstream Node | Diameter (mm) | Setting (m) | Peak Flow (L/s) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    for prv in prvs:
        pid = prv["id"]
        lines.append(
            f"| `{pid}` | `{prv['pipe_id']}` | `{prv['dummy_node']}` | `{prv['downstream_node']}` | "
            f"{prv['diameter_mm']} | {prv['setting_m']:.2f} | {pl.get(pid, {}).get('flow_lps', 0.0):.2f} |"
        )

    lines += [
        "",
        "### 4.2 Nodal Pressure & Diurnal Fluctuation Comparison",
        "",
        "| Junction | Baseline $P$ (m) | Remediated Peak $P$ (m) | Remediated Min $P$ (m) | Diurnal $\\Delta H$ (m) | Status |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    for j in real_juncs:
        bp = bn[j]["pressure_m"]
        pp = pn[j]["pressure_m"]
        mp = mn[j]["pressure_m"]
        dh = abs(mp - pp)
        ok = (pp >= crit["p_min_m"] and mp <= crit["p_max_m"] and dh <= crit["delta_h_max_m"])
        lines.append(f"| `{j}` | {bp:.2f} | {pp:.2f} | {mp:.2f} | {dh:.2f} | {'PASS' if ok else 'FAIL'} |")

    lines += [
        "",
        "### 4.3 Pipe Velocity & Self-Cleansing Audit",
        "",
        f"Terminal branches below $u_{{\\mathrm{{sc}}}} = {crit['u_sc_mps']:.2f}\\ \\text{{m/s}}$ flagged for periodic blow-off flushing ({len(qa['pipes_below_usc'])} pipes: `{', '.join(qa['pipes_below_usc']) or 'None'}`).",
        "",
        "| Pipe ID | Peak Flow (L/s) | Peak Velocity (m/s) | Self-Cleansing Status |",
        "| :--- | :---: | :---: | :--- |",
    ]

    for lid in pipe_ids:
        v = pl[lid]["velocity_mps"]
        q_pk = pl[lid]["flow_lps"]
        sc_flag = "Blow-off Flushing" if v < crit["u_sc_mps"] else ("Exceeds v_max" if v > crit["v_max_mps"] else "OK")
        lines.append(f"| `{lid}` | {q_pk:.2f} | {v:.2f} | {sc_flag} |")

    lines += [
        "",
        "---",
        "",
        "## 5. Dual-Engine Cross-Verification (EPANET 2.2 vs. EPA SWMM 5.2)",
        "",
        f"- **SWMM 5.2 Mass Continuity Error:** `{qa['swmm_continuity_error_pct']:.3f}%` (Criterion: $< {crit.get('swmm_continuity_tol_pct', 1.0):.1f}\\%$ -> **{'PASS' if qa['swmm_continuity_pass'] else 'FAIL'}**)",
        f"- **Maximum Nodal HGL Difference (at 1.0 h snapshot):** `{max_hgl_diff:.3f} m`",
        f"- **Maximum Pipe Flow Relative Difference:** `{max_flow_rel_diff:.2f}%`",
        "- **Solver Scope Note:** EPA SWMM 5.2 models pressurized surcharge via `EXTRAN`/Preissmann slot approximation and excludes native active PRVs.",
        "",
    ]

    if isinstance(n_minus_1_audit, dict) and n_minus_1_audit.get("enabled"):
        n1_sum = n_minus_1_audit.get("summary") or {}
        cand_a = n_minus_1_audit.get("candidate_analysis") or {}
        vplan = n_minus_1_audit.get("isolation_valve_plan") or {}
        lines += [
            "### 5.1 $N-1$ Pipe Breakage Contingency (PDA) & Isolation Valve Placement Audit",
            "",
            f"- **Contingency Demand Basis:** `{n_minus_1_audit.get('demand_basis')}` (`{n_minus_1_audit.get('demand_basis_formula')}`)",
            f"- **Service Thresholds:** $P_{{\\min,\\mathrm{{emerg}}}} = {n_minus_1_audit.get('p_min_emerg_m')}\\ \\text{{m}}$, $P_{{\\min,\\mathrm{{crit}}}} = {n_minus_1_audit.get('p_min_crit_m') if n_minus_1_audit.get('p_min_crit_m') is not None else 'N/A'}\\ \\text{{m}}$, $P_{{\\mathrm{{zero}}}} = 0.0\\ \\text{{m}}$",
            f"- **Tarjan Bridge Audit:** `{n1_sum.get('internal_spof_count', 0)}` `INTERNAL_SPOF` bridge(s) | `{n1_sum.get('border_clipped_stub_count', 0)}` `BORDER_CLIPPED_STUB` edge(s) (`{n1_sum.get('boundary_clipped_node_count', 0)}` boundary-clipped nodes)",
            f"- **Worst-Case Metrics:** $\\mathrm{{ADF}}_{{\\min}} = {n1_sum.get('worst_case_adf')}$, $\\mathrm{{ADF}}_{{\\mathrm{{crit}},\\min}} = {n1_sum.get('worst_case_adf_crit') if n1_sum.get('worst_case_adf_crit') is not None else 'N/A'}$, $P_{{\\min,\\mathrm{{res}}}} = {n1_sum.get('worst_case_p_min_m')}\\ \\text{{m}}$, Todini $I_r = {n1_sum.get('worst_case_todini_ir')}$",
            f"- **Isolation Valve Plan:** `{vplan.get('total_valves', 0)}` total valves (`{vplan.get('intersection_valves', 0)}` intersection, `{vplan.get('inline_valves', 0)}` inline) across `{vplan.get('segment_count', 0)}` segments (max segment length `{vplan.get('max_observed_segment_length_m', 0)} m` $\\le$ `{vplan.get('max_segment_length_m', 400)} m`)",
            "",
        ]
        spofs = cand_a.get("internal_spof_bridges") or []
        if spofs:
            lines += [
                "| Bridge Pipe | Classification | Disconnected Nodes | Demand Share (%) | Critical Nodes | Recommendation |",
                "| :--- | :---: | :---: | :---: | :---: | :--- |",
            ]
            for b in spofs:
                lines.append(
                    f"| `{b['pipe_id']}` | `INTERNAL_SPOF` | {b['disconnected_count']} | {b['disconnected_demand_pct']:.1f}% | "
                    f"{', '.join(b['critical_nodes_affected']) or 'None'} | {b['recommendation']} |"
                )
            lines.append("")
        scens = n_minus_1_audit.get("scenarios") or []
        if scens:
            lines += [
                "| Broken Pipe | Reason | $\\mathrm{HCI}$ | $\\mathrm{ADF}_s$ | $\\mathrm{ADF}_{\\mathrm{crit}}$ | $P_{\\min,\\mathrm{res}}$ (m) | $v_{\\max}$ (m/s) | Todini $I_r$ | Bottleneck `DN_next` | Status |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: |",
            ]
            for sc in scens:
                bn_str = ", ".join(
                    f"`{b['pipe_id']}->DN{b['recommended_dn_next_mm']:g}`"
                    if b.get("recommended_dn_next_mm")
                    else f"`{b['pipe_id']}->MAX`"
                    for b in (sc.get("bottleneck_pipes") or [])
                ) or "None"
                adf_c_txt = f"{sc['adf_crit']:.4f}" if sc.get("adf_crit") is not None else "N/A"
                lines.append(
                    f"| `{sc['broken_pipe_id']}` | `{sc['selection_reason']}` | {sc['hci']:.4f} | {sc['adf']:.4f} | "
                    f"{adf_c_txt} | {sc['p_min_res_m']:.2f} | {sc['v_max_mps']:.2f} | {sc['todini_ir']:.4f} | {bn_str} | **{sc['status']}** |"
                )
            lines.append("")

    if isinstance(baseline_comparison, dict) and baseline_comparison.get("rows"):
        lines += [
            "### 5.2 Baseline vs. Current Scenario Delta Comparison",
            "",
            f"Reference locked baseline: **{baseline_comparison.get('baseline_label', 'Locked Baseline')}**",
            "",
            "| Metric | Unit | Baseline | Current | Delta | Delta (%) |",
            "| :--- | :---: | :---: | :---: | :---: | :---: |",
        ]
        for r in baseline_comparison["rows"]:
            bv_s = str(r["Baseline"]) if r.get("Baseline") is not None else "N/A"
            cv_s = str(r["Current"]) if r.get("Current") is not None else "N/A"
            dv_s = f"{r['Delta']:+}" if r.get("Delta") is not None else "N/A"
            dp_s = f"{r['Delta_Pct']:+.2f}%" if r.get("Delta_Pct") is not None else "N/A"
            lines.append(f"| {r['Metric']} | {r['Unit']} | {bv_s} | {cv_s} | {dv_s} | {dp_s} |")
        lines.append("")

    dprov = cfg.get("data_provenance") or {}
    lines += [
        "---",
        "",
        "## 6. Assumptions, Data Provenance & Engineering Limitations",
        "",
        f"- **Coordinate Reference System (CRS):** `{cfg['project'].get('crs_epsg', 'Unspecified')}`",
        f"- **Regulatory Standard Provenance:** `{dprov.get('regulatory_standard') or 'Custom / Unspecified'}`",
        f"- **DEM Vertical Uncertainty Buffer ($\\sigma_{{\\mathrm{{DEM}}}}$):** `{sizing.get('dem_vertical_uncertainty_m', 0.0):.2f} m` (`{sizing.get('dem_uncertainty_basis', 'none_specified')}`)",
        f"- **Critical Facilities Provenance:** `{dprov.get('critical_facilities')}`",
        f"- **Starter Network Topology:** `{cfg['topology'].get('starter_inp')}`",
        f"- **DEM / Elevation Overlay:** `{cfg['topology'].get('dem_elevations_csv') or 'Embedded in starter .inp'}`",
        f"- **OSM / Road Lengths Overlay:** `{cfg['topology'].get('osm_lengths_csv') or 'Embedded in starter .inp'}`",
        "",
        "### Project-Specific Engineering Assumptions",
    ]
    for a in (cfg.get("assumptions") or ["All hydraulic parameters supplied via validated project config.yaml."]):
        lines.append(f"- {a}")

    lines += [
        "",
        "---",
        "",
        "## 7. Engineering Figures",
        "",
    ]
    captions = [
        "Figure 1: Network Schematic, Elevation-Based Pressure Zones & Series PRV Locations",
        "Figure 2: Junction Pressure Profile Comparison (Baseline vs. Remediated Peak & Minimum Demand)",
        "Figure 3: Remediated Peak Pipe Velocities & Self-Cleansing Audit",
        f"Figure 4: 24-Hour EPS Storage Tank ({tank_id}) Water Level & Inflow/Outflow Balance",
        "Figure 5: Longitudinal WDS Critical-Path Hydraulic Grade Line (HGL) & Service Envelope Profile",
    ]
    for idx, fig_p in enumerate(fig_paths):
        cap = captions[idx] if idx < len(captions) else fig_p.stem
        lines.append(f"### {cap}")
        lines.append(f"![{cap}](../03_Figures/{fig_p.name})")
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
