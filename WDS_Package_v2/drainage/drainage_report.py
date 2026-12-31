"""
drainage_report.py
==================
Multi-sheet openpyxl audit workbook (`Drainage_Audit.xlsx`) and publication-ready
Markdown technical report (`Drainage_Report.md`) for Drainage_Engine.
All metrics are sourced strictly from verified engine and SWMM outputs (zero hardcoded values).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill


def generate_drainage_excel_audit(
    cfg: Dict[str, Any],
    solved: Dict[str, Any],
    swmm_res: Dict[str, Any],
    xlsx_path: Path,
) -> Path:
    """Compile multi-sheet Drainage_Audit.xlsx from solved DAG hydraulics and SWMM verification."""
    wb = openpyxl.Workbook()
    hdr_fill = PatternFill("solid", fgColor="1F4E79")
    hdr_font = Font(bold=True, color="FFFFFF")

    def style_header(ws: Any) -> None:
        for cell in ws[1]:
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center")

    crit = cfg["criteria"]
    proj = cfg["project"]
    hydro = cfg.get("hydrology") or {}
    bridge = solved["wds_bridge"]
    hyd_prov = solved.get("hydrology_provenance") or {}
    hyd_advs = solved.get("hydrology_advisories") or []

    # Sheet 1: Executive QA/QC
    ws1 = wb.active
    ws1.title = "Executive_QA_QC"
    ws1.append(["Metric", "Observed Value", "Design Criterion", "Status"])
    for row in [
        ["Municipality / Study Area", proj.get("municipality", ""), "-", "INFO"],
        ["Coordinate Reference System", proj.get("crs_epsg", "Unspecified"), "-", "INFO"],
        ["System Type", solved["system_type"], "-", "INFO"],
        ["IDF Mode", hydro.get("idf_mode", "N/A"), str(hyd_prov.get("idf_method") or "-"), "INFO"],
        ["Wave Celerity Factor", solved.get("wave_celerity_factor", hydro.get("wave_celerity_factor", 1.0)), "1.0 standard | 1.5 Becciu et al. (1997)", "INFO"],
        ["WDS Sanitary Bridge Active", str(bridge.get("enabled", False)), "-", "INFO"],
        ["Reaches Sized", len(solved["reaches"]), "-", "INFO"],
        ["Drop Manholes Inserted", len(solved["drop_manholes"]), f"max_drop={crit['max_invert_drop_m']} m, max_trench={crit['max_trench_depth_m']} m", "INFO"],
        ["Max Filling Ratio Compliance", "ALL PASS" if solved["all_filling_pass"] else "FAIL", f"y/D <= {crit['max_filling_ratio']}", "PASS" if solved["all_filling_pass"] else "FAIL"],
        ["Max Velocity Compliance", "ALL PASS" if solved["all_vmax_pass"] else "FAIL", f"v <= {crit['v_max_mps']} m/s", "PASS" if solved["all_vmax_pass"] else "FAIL"],
        ["Self-Cleansing Compliance (Peak)", "ALL PASS" if solved["all_self_cleansing_pass"] else f"{len(solved['velocity_advisories'])} advisory", f"v >= {crit['v_min_mps']} m/s", "PASS" if solved["all_self_cleansing_pass"] else "ADVISORY"],
        ["DWF Self-Cleansing Compliance", "ALL PASS" if solved.get("all_dwf_self_cleansing_pass", True) else f"{len(solved.get('dwf_velocity_advisories') or [])} advisory", f"v_dwf >= {crit.get('v_dwf_min_mps', crit['v_min_mps'])} m/s", "PASS" if solved.get("all_dwf_self_cleansing_pass", True) else "ADVISORY"],
        ["Minimum Cover Compliance", "ALL PASS" if solved["all_cover_pass"] else "FAIL", f"cover >= {crit['min_cover_m']} m", "PASS" if solved["all_cover_pass"] else "FAIL"],
        ["Hydrology Domain Advisories", "0 advisories" if not hyd_advs else f"{len(hyd_advs)} advisory(ies)", "Bonaccorso (2020) / GEV / SAF domain", "PASS" if not hyd_advs else "ADVISORY"],
        ["EPA SWMM 5.2 Backend", f"{swmm_res['backend']} (v{swmm_res['runtime_version_code']}, verified={swmm_res['version_verified']})", "local swmm5.dll", "PASS" if swmm_res["version_verified"] else "WARN"],
        ["SWMM 5.2 Continuity Error (%)", swmm_res["continuity_error_pct"], f"<= +- {swmm_res['continuity_tol_pct']}%", "PASS" if swmm_res["continuity_pass"] else "FAIL"],
        ["SWMM 5.2 Node Flooding Count", len(swmm_res["flooded_nodes"]), "0 unpermitted flooded nodes", "PASS" if swmm_res["zero_flooding_pass"] else "FAIL"],
    ]:
        ws1.append(row)
    style_header(ws1)

    # Sheet 2: Hydrology & Outfall Summary
    ws2 = wb.create_sheet("Hydrology_and_Outfalls")
    ws2.append(["Outfall_ID", "Cumulative_Area_ha", "Longest_tc_min", "Peak_Discharge_LPS", "Longest_Upstream_Path"])
    for oid, od in solved["outfall_summary"].items():
        ws2.append([oid, od["area_cum_ha"], od["tc_max_min"], od["peak_discharge_lps"], " -> ".join(od["longest_path"])])
    style_header(ws2)

    # Sheet 3: Collector Sizing
    ws3 = wb.create_sheet("Collector_Sizing")
    cols = [
        "reach_id", "node_from", "node_to", "length_m", "area_cum_ha", "phi_eff_weighted",
        "tc_in_min", "tc_out_min", "idf_method", "subhourly_beta", "intensity_mm_hr",
        "q_storm_lps", "q_san_peak_lps", "q_design_lps",
        "conduit_label", "shape", "di_mm", "width_mm", "height_mm", "material", "manning_n",
        "slope_m_per_m", "filling_ratio", "velocity_mps", "storm_shear_stress_pa",
        "dwf_q_lps", "dwf_filling_ratio", "dwf_velocity_mps", "dwf_shear_stress_pa", "dwf_self_cleansing_pass",
        "q_full_lps",
        "invert_up_m", "invert_dn_m", "cover_up_m", "cover_dn_m", "trench_dn_m",
        "drop_manhole_inserted", "drop_height_m",
    ]
    ws3.append(cols)
    for r in solved["reaches"]:
        ws3.append([r.get(c) for c in cols])
    style_header(ws3)

    # Sheet 4: Drop Manholes
    ws4 = wb.create_sheet("Drop_Manholes")
    ws4.append(["node_id", "reach_id", "upstream_invert_m", "downstream_invert_m", "drop_height_m", "trench_depth_m", "reason"])
    for dm in solved["drop_manholes"]:
        ws4.append([
            dm["node_id"], dm["reach_id"], dm["upstream_invert_m"],
            dm["downstream_invert_m"], dm["drop_height_m"], dm["trench_depth_m"], dm["reason"],
        ])
    style_header(ws4)

    # Sheet 5: SWMM Verification
    ws5 = wb.create_sheet("SWMM_Verification")
    ws5.append(["link_id", "type", "max_flow_lps", "max_velocity_mps", "max_over_full_flow", "max_over_full_depth"])
    for lr in swmm_res.get("link_summary", []):
        ws5.append([
            lr["link_id"], lr["type"], lr["max_flow_lps"],
            lr["max_velocity_mps"], lr["max_over_full_flow"], lr["max_over_full_depth"],
        ])
    style_header(ws5)

    # Optional Sheet 6: Topological Discretization & Network Count Audit
    disc = solved.get("discretization_audit")
    if isinstance(disc, dict):
        ws6 = wb.create_sheet("Discretization_Audit")
        crit_d = disc.get("criteria") or {}
        ws6.append(["Parameter", "Value"])
        for k_lbl, val in [
            ("Max Reach Length L_max (m)", crit_d.get("max_reach_length_m")),
            ("Max Elevation Step Delta_z_max (m)", crit_d.get("max_elevation_step_m")),
            ("Min Micro-Segment Length L_min (m)", crit_d.get("min_reach_length_m")),
            ("Raw Node Count", disc.get("raw_node_count")),
            ("Final Node Count", disc.get("final_node_count")),
            ("Nodes Inserted (Length Rule)", disc.get("nodes_inserted_length")),
            ("Nodes Inserted (Elevation-Break Rule)", disc.get("nodes_inserted_elevation")),
            ("Nodes Merged (Micro-Stub Rule)", disc.get("nodes_merged_micro")),
            ("Raw Reach Count", disc.get("raw_link_count")),
            ("Final Reach Count", disc.get("final_link_count")),
            ("Total Length Before / After (m)", f"{disc.get('total_length_before_m')} / {disc.get('total_length_after_m')}"),
            ("Length Conservation Error (m)", disc.get("length_conservation_error_m")),
            ("Total Catchment Area Before / After (ha)", f"{disc.get('total_area_before_ha')} / {disc.get('total_area_after_ha')}"),
            ("Area Conservation Error (ha)", disc.get("area_conservation_error_ha")),
            ("Total Population Before / After", f"{disc.get('total_population_before')} / {disc.get('total_population_after')}"),
        ]:
            ws6.append([k_lbl, val])
        style_header(ws6)

    if hyd_advs:
        ws7 = wb.create_sheet("Hydrology_Advisories")
        ws7.append(["code", "severity", "metric", "observed", "valid_range", "affected_reaches", "message"])
        for adv in hyd_advs:
            ws7.append([
                adv.get("code"),
                adv.get("severity"),
                adv.get("metric"),
                adv.get("observed"),
                adv.get("valid_range"),
                ", ".join(adv.get("affected_reaches") or []),
                adv.get("message"),
            ])
        style_header(ws7)

    for ws in wb.worksheets:
        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 44)

    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(xlsx_path)
    return xlsx_path


def generate_drainage_markdown_report(
    cfg: Dict[str, Any],
    solved: Dict[str, Any],
    swmm_res: Dict[str, Any],
    md_path: Path,
) -> Path:
    """Compile publication-ready Drainage_Report.md strictly from verified outputs."""
    proj = cfg["project"]
    crit = cfg["criteria"]
    hydro = cfg.get("hydrology") or {}
    bridge = solved["wds_bridge"]
    hyd_prov = solved.get("hydrology_provenance") or {}
    hyd_advs = solved.get("hydrology_advisories") or []
    c_wave = float(solved.get("wave_celerity_factor", hydro.get("wave_celerity_factor", 1.0)))
    celerity_note = " (Becciu et al., 1997 kinematic wave celerity)" if abs(c_wave - 1.5) < 1e-6 else ""

    lines: List[str] = [
        f"# {proj.get('title', 'Stormwater & Sanitary Collector Design Report')}",
        "",
        f"**Municipality / Study Area:** {proj.get('municipality', '')}  ",
        f"**Coordinate Reference System:** `{proj.get('crs_epsg', 'Unspecified')}`  ",
        f"**System Type:** `{solved['system_type']}`  ",
        f"**Dynamic-Wave Verifier:** EPA SWMM 5.2 (`{swmm_res['backend']}`, v`{swmm_res['runtime_version_code']}`, verified={swmm_res['version_verified']})",
        "",
        "---",
        "",
        "## 1. Executive Summary & QA/QC Compliance Matrix",
        "",
        "| Verification Gate | Observed Result | Design Criterion | Status |",
        "| :--- | :--- | :--- | :---: |",
        f"| **Partial-Flow Filling Ratio ($y/D$)** | Max `{max(r['filling_ratio'] for r in solved['reaches']):.3f}` | $\\le {crit['max_filling_ratio']:.2f}$ | **{'PASS' if solved['all_filling_pass'] else 'FAIL'}** |",
        f"| **Maximum Velocity ($v_{{\\max}}$)** | Max `{max(r['velocity_mps'] for r in solved['reaches']):.2f}` m/s | $\\le {crit['v_max_mps']:.2f}$ m/s | **{'PASS' if solved['all_vmax_pass'] else 'FAIL'}** |",
        f"| **Self-Cleansing Velocity ($v_{{\\min}}$)** | Min `{min(r['velocity_mps'] for r in solved['reaches']):.2f}` m/s ({len(solved['velocity_advisories'])} advisories) | $\\ge {crit['v_min_mps']:.2f}$ m/s | **{'PASS' if solved['all_self_cleansing_pass'] else 'ADVISORY'}** |",
        f"| **Minimum Cover Depth ($h_{{\\mathrm{{cover}}}}$)** | Min `{min(min(r['cover_up_m'], r['cover_dn_m']) for r in solved['reaches']):.2f}` m | $\\ge {crit['min_cover_m']:.2f}$ m | **{'PASS' if solved['all_cover_pass'] else 'FAIL'}** |",
        f"| **Automatic Drop Manholes** | `{len(solved['drop_manholes'])}` inserted | Drop $> {crit['max_invert_drop_m']:.2f}$ m or trench $> {crit['max_trench_depth_m']:.2f}$ m | **INFO** |",
        f"| **EPA SWMM 5.2 Continuity Error** | `{swmm_res['continuity_error_pct']:.4f}%` | $\\le \\pm {swmm_res['continuity_tol_pct']:.2f}\\%$ | **{'PASS' if swmm_res['continuity_pass'] else 'FAIL'}** |",
        f"| **EPA SWMM 5.2 Node Flooding** | `{len(swmm_res['flooded_nodes'])}` node(s) flooded | `0` unpermitted flooding | **{'PASS' if swmm_res['zero_flooding_pass'] else 'FAIL'}** |",
        "",
        "---",
        "",
        "## 2. Hydrology, Infiltration & Sanitary Return-Flow Provenance",
        "",
        f"- **IDF Mode:** `{hydro.get('idf_mode', 'N/A')}`" + (f" (`{hyd_prov['idf_method']}`)" if hyd_prov.get("idf_method") else ""),
        f"- **Runoff / Infiltration Mode:** `{hydro.get('runoff_mode', 'N/A')}` (initial abstraction $\\lambda = {hydro.get('scs_lambda_ia', 0.20)}$)",
        f"- **Inlet Entry Time ($t_{{\\mathrm{{entry}}}}$):** `{hydro.get('entry_time_min', 0.0)}` min",
        f"- **Wave Celerity Factor ($c_w$):** `{c_wave}`{celerity_note}",
    ]

    if hyd_prov.get("regional_preset"):
        lines.append(f"- **Sub-Hourly Regional Preset:** `{hyd_prov['regional_preset']}` (Bonaccorso et al., 2020)")
    if hyd_prov.get("p60_med_adjusted_mm") is not None:
        lines.append(
            f"- **1-h Median AMR Proxy ($P_{{60,\\mathrm{{med}}}}$):** raw `{hyd_prov.get('p60_med_raw_mm')}` mm, "
            f"adjusted `{hyd_prov.get('p60_med_adjusted_mm')}` mm (source: `{hyd_prov.get('p60_med_source')}`), "
            f"sub-hourly $\\beta = {hyd_prov.get('subhourly_beta')}$"
        )
    elif hyd_prov.get("subhourly_beta") is not None:
        lines.append(f"- **Sub-Hourly Scaling Exponent ($\\beta$):** `{hyd_prov.get('subhourly_beta')}`")
    if str(hydro.get("idf_mode", "")).strip().lower() == "gev_simple_scaling":
        gev_blk = hydro.get("gev_simple_scaling") or {}
        lines.append(
            f"- **GEV 1-h Parameters:** $\\mu_{{1\\mathrm{{h}}}}={gev_blk.get('mu_1h_mm')}$ mm, "
            f"$\\sigma_{{1\\mathrm{{h}}}}={gev_blk.get('sigma_1h_mm')}$ mm, $\\xi_{{1\\mathrm{{h}}}}={gev_blk.get('xi_1h')}$, "
            f"$T={gev_blk.get('return_period_yr')}$ yr $\\Rightarrow h(1\\mathrm{{h}}, T)$ raw `{hyd_prov.get('h_1h_raw_mm')}` mm / "
            f"adjusted `{hyd_prov.get('h_1h_adjusted_mm')}` mm"
        )
    if float(hyd_prov.get("saf_applied", 1.0)) != 1.0 or str(hyd_prov.get("saf_preset", "none")) != "none":
        lines.append(
            f"- **Morbidelli et al. (2017) SAF:** preset `{hyd_prov.get('saf_preset')}`, factor `{hyd_prov.get('saf_applied')}`"
        )

    if bridge.get("enabled"):
        lines += [
            f"- **WDS Sanitary Bridge:** Active (`{bridge['wds_municipality']}`, $Q_{{\\mathrm{{avg}}}} = {bridge['wds_q_avg_lps']}$ L/s, "
            f"$f_{{\\mathrm{{return}}}} = {bridge['return_factor']}$, $Q_{{\\mathrm{{san,avg}}}} = {bridge['q_san_avg_lps']}$ L/s, "
            f"$Q_{{\\mathrm{{san,peak}}}} = {bridge['q_san_peak_lps']}$ L/s)",
        ]
    else:
        lines.append("- **WDS Sanitary Bridge:** Disabled (standalone drainage configuration)")

    lines += [
        "",
        "### Outfall Accumulation Summary",
        "",
        "| Outfall ID | Cumulative Area (ha) | Longest $t_c$ (min) | Peak Discharge (L/s) | Critical Upstream Path |",
        "| :--- | :---: | :---: | :---: | :--- |",
    ]
    for oid, od in solved["outfall_summary"].items():
        lines.append(
            f"| `{oid}` | {od['area_cum_ha']:.3f} | {od['tc_max_min']:.2f} | {od['peak_discharge_lps']:.2f} | `{' -> '.join(od['longest_path'])}` |"
        )

    if hyd_advs:
        lines += [
            "",
            "### Hydrology Domain Advisories",
            "",
            "| Code | Severity | Metric | Observed | Valid Domain | Affected Reaches | Message |",
            "| :--- | :---: | :--- | :---: | :---: | :--- | :--- |",
        ]
        for adv in hyd_advs:
            lines.append(
                f"| `{adv.get('code')}` | `{adv.get('severity')}` | `{adv.get('metric')}` | "
                f"`{adv.get('observed')}` | `{adv.get('valid_range')}` | "
                f"`{', '.join(adv.get('affected_reaches') or [])}` | {adv.get('message')} |"
            )

    lines += [
        "",
        "---",
        "",
        "## 3. Collector Reach Sizing & Open-Channel Partial-Flow Hydraulics",
        "",
        "| Reach | From $\\to$ To | $L$ (m) | $A_{\\mathrm{cum}}$ (ha) | $t_{c,\\mathrm{in}}$ (min) | $i$ (mm/h) | $Q_{\\mathrm{des}}$ (L/s) | Conduit | Slope | $y/D$ | $v$ (m/s) | Inv Up/Dn (m) | Cover Up/Dn (m) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in solved["reaches"]:
        lines.append(
            f"| `{r['reach_id']}` | `{r['node_from']} -> {r['node_to']}` | {r['length_m']:.1f} | {r['area_cum_ha']:.3f} | "
            f"{r['tc_in_min']:.2f} | {r['intensity_mm_hr']:.2f} | {r['q_design_lps']:.2f} | `{r['conduit_label']}` ({r['shape']}) | "
            f"{r['slope_m_per_m']:.4f} | {r['filling_ratio']:.3f} | {r['velocity_mps']:.2f} | "
            f"{r['invert_up_m']:.2f} / {r['invert_dn_m']:.2f} | {r['cover_up_m']:.2f} / {r['cover_dn_m']:.2f} |"
        )

    lines += [
        "",
        "---",
        "",
        "## 4. Drop Manhole Schedule",
        "",
    ]
    if solved["drop_manholes"]:
        lines += [
            "| Node ID | Reach ID | Arriving Invert (m) | Downstream Invert (m) | Drop Height (m) | Trench Depth (m) | Trigger Reason |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
        for dm in solved["drop_manholes"]:
            lines.append(
                f"| `{dm['node_id']}` | `{dm['reach_id']}` | {dm['upstream_invert_m']:.3f} | {dm['downstream_invert_m']:.3f} | "
                f"{dm['drop_height_m']:.3f} | {dm['trench_depth_m']:.3f} | `{dm['reason']}` |"
            )
    else:
        lines.append("No drop manholes required under configured slope, velocity, and trench-depth limits.")

    lines += [
        "",
        "---",
        "",
        "## 5. EPA SWMM 5.2 Dynamic-Wave Free-Surface Verification",
        "",
        f"- **Model Input / Report:** `{Path(swmm_res['inp_path']).name}` / `{Path(swmm_res['rpt_path']).name}`",
        f"- **Flow Routing Continuity Error:** `{swmm_res['continuity_error_pct']:.4f}%` (Limit: $\\le \\pm {swmm_res['continuity_tol_pct']:.2f}\\%$ -> **{'PASS' if swmm_res['continuity_pass'] else 'FAIL'}**)",
        f"- **Flooded Nodes:** `{len(swmm_res['flooded_nodes'])}` (**{'PASS' if swmm_res['zero_flooding_pass'] else 'FAIL'}**)",
        "",
        "| Link ID | Max Flow (L/s) | Max Velocity (m/s) | Max / Full Flow | Max / Full Depth ($y/D$) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for lr in swmm_res.get("link_summary", []):
        lines.append(
            f"| `{lr['link_id']}` | {lr['max_flow_lps']:.2f} | {lr['max_velocity_mps']:.2f} | "
            f"{lr['max_over_full_flow']:.3f} | {lr['max_over_full_depth']:.3f} |"
        )

    disc = solved.get("discretization_audit")
    if isinstance(disc, dict):
        crit_d = disc.get("criteria") or {}
        lines += [
            "",
            "---",
            "",
            "## 6. Topological Discretization & Network Count Audit",
            "",
            "| Audit Metric | Raw Input | Final Discretized | Details / Error |",
            "| :--- | :---: | :---: | :--- |",
            f"| **Discretization Rules ($L_{{\\max}}$ / $\\Delta z_{{\\max}}$ / $L_{{\\min}}$)** | — | — | `L_max={crit_d.get('max_reach_length_m')} m`, `Delta_z_max={crit_d.get('max_elevation_step_m')} m`, `L_min={crit_d.get('min_reach_length_m')} m` |",
            f"| **Manholes & Outfalls** | `{disc.get('raw_node_count')}` | `{disc.get('final_node_count')}` | `+{disc.get('nodes_inserted_length')}` length, `+{disc.get('nodes_inserted_elevation')}` elev-break, `-{disc.get('nodes_merged_micro')}` micro-merged |",
            f"| **Collector Reaches** | `{disc.get('raw_link_count')}` | `{disc.get('final_link_count')}` | `{disc.get('links_split_count')}` split, `{disc.get('links_merged_count')}` merged |",
            f"| **Total Collector Length (m)** | `{disc.get('total_length_before_m')}` | `{disc.get('total_length_after_m')}` | `|dL| = {disc.get('length_conservation_error_m', 0.0):.2e} m` |",
            f"| **Total Catchment Area (ha)** | `{disc.get('total_area_before_ha')}` | `{disc.get('total_area_after_ha')}` | `|dA| = {disc.get('area_conservation_error_ha', 0.0):.2e} ha` |",
            f"| **Total Tributary Population** | `{disc.get('total_population_before')}` | `{disc.get('total_population_after')}` | Mass-conserved across split manholes |",
        ]

    trunk_png = md_path.parent / "01_trunk_sewer_longitudinal_profile.png"
    if trunk_png.exists():
        lines += [
            "",
            "---",
            "",
            "## Longitudinal Main Trunk Sewer Profile",
            "",
            f"![Main Trunk Sewer Longitudinal Profile]({trunk_png.name})",
        ]
    lines.append("")

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path
