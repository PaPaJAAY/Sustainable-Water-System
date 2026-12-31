"""EPANET/SWMM .rpt parsers, 4-scenario compliance gate & baseline delta metrics."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from solvers import is_swmm_continuity_within_tol, parse_epanet_rpt, parse_swmm_rpt


def parse_swmm_rpt_continuity(rpt_path: Path) -> Dict[str, Any]:
    """Parse EPA SWMM 5.2 .rpt continuity error and fatal errors via canonical parser."""
    parsed = parse_swmm_rpt(rpt_path)
    return {
        "continuity_error_pct": parsed["continuity_error_pct"],
        "continuity_found": parsed["continuity_found"],
        "errors": parsed["errors"],
    }


def run_qa_qc_audit(
    cfg: Dict[str, Any],
    sizing: Dict[str, Any],
    ep_base: Dict[str, Any],
    ep_peak: Dict[str, Any],
    ep_min: Dict[str, Any],
    ep_eps: Dict[str, Any],
    swmm_res: Dict[str, Any],
    prv_ids: List[str],
    bypass_audit: Optional[Dict[str, Any]] = None,
    calibration_summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Audit all 4 general EPANET .rpt files and SWMM .rpt against engineering criteria."""
    crit = cfg["criteria"]
    src = cfg["source_and_storage"]
    p_min_lim = float(crit["p_min_m"])
    p_max_lim = float(crit["p_max_m"])
    dh_max_lim = float(crit["delta_h_max_m"])
    v_max_lim = float(crit["v_max_mps"])
    u_sc_lim = float(crit["u_sc_mps"])
    eps_tol = float(crit.get("eps_recovery_tol_m", 0.02))
    swmm_tol = float(crit.get("swmm_continuity_tol_pct", 1.0))

    real_juncs = list(sizing["rescaled_peak_lps"].keys())
    b_nodes = ep_base["parsed"]["node_blocks"][0][1]
    p_nodes = ep_peak["parsed"]["node_blocks"][0][1]
    m_nodes = ep_min["parsed"]["node_blocks"][0][1]
    p_links = ep_peak["parsed"]["link_blocks"][0][1]
    prv_set = set(prv_ids)

    base_high = [j for j in real_juncs if b_nodes[j]["pressure_m"] > p_max_lim]
    base_low = [j for j in real_juncs if b_nodes[j]["pressure_m"] < p_min_lim]

    peak_low = [j for j in real_juncs if p_nodes[j]["pressure_m"] < p_min_lim]
    peak_high = [j for j in real_juncs if p_nodes[j]["pressure_m"] > p_max_lim]
    min_high = [j for j in real_juncs if m_nodes[j]["pressure_m"] > p_max_lim]
    min_low = [j for j in real_juncs if m_nodes[j]["pressure_m"] < p_min_lim]
    dh_viol = [j for j in real_juncs if abs(m_nodes[j]["pressure_m"] - p_nodes[j]["pressure_m"]) > dh_max_lim]

    non_dist_links = (
        prv_set
        | set((ep_peak["parsed"].get("valves") or {}).keys())
        | {"FCV_TRANS", "PUMP_TRANS", "P_TRANS_IN", "P_ADDUCTION_IN"}
        | {f"FCV_{pid}" for pid in p_links if pid.startswith("FCV_")}
    )
    pipe_ids = [
        lid for lid in p_links
        if lid not in non_dist_links and not lid.startswith("FCV_") and not lid.startswith("PUMP_") and not lid.endswith("_V_STUB")
    ]
    vmax_viol = [lid for lid in pipe_ids if p_links[lid]["velocity_mps"] > v_max_lim]
    low_sc_pipes = [lid for lid in pipe_ids if p_links[lid]["velocity_mps"] < u_sc_lim]

    tt_sizing = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else None
    tank_id = (
        str(tt_sizing["head_tank_id"])
        if (tt_sizing and tt_sizing.get("enabled") and tt_sizing.get("head_tank_id"))
        else cfg["topology"].get("tank_id", "T1")
    )
    eps_series = []
    for t_lbl, nd_map in ep_eps["parsed"]["node_blocks"]:
        if tank_id in nd_map:
            eps_series.append({
                "time": t_lbl,
                "head_m": nd_map[tank_id]["head_m"],
                "level_m": nd_map[tank_id]["pressure_m"],
                "net_inflow_lps": -nd_map[tank_id]["demand_lps"],
            })

    two_tank_eps_audit: Optional[Dict[str, Any]] = None
    if tt_sizing and tt_sizing.get("enabled"):
        add_pid = str(tt_sizing["adduction_pipe_id"])
        add_flows: List[float] = []
        add_vels: List[float] = []
        add_hls: List[float] = []
        for _, lk_map in ep_eps["parsed"]["link_blocks"]:
            if add_pid in lk_map:
                add_flows.append(abs(float(lk_map[add_pid]["flow_lps"])))
                add_vels.append(abs(float(lk_map[add_pid]["velocity_mps"])))
                add_hls.append(abs(float(lk_map[add_pid]["headloss_m_per_km"])))
        add_len_km = float(tt_sizing.get("adduction_length_m", 0.0)) / 1000.0
        mean_hl_km = (sum(add_hls) / len(add_hls)) if add_hls else 0.0
        two_tank_eps_audit = {
            "spring_tank_id": tt_sizing["spring_tank_id"],
            "adduction_pipe_id": add_pid,
            "head_tank_id": tank_id,
            "transmission_mode": tt_sizing["transmission_mode"],
            "eps_steps_observed": len(add_flows),
            "adduction_flow_min_lps": round(min(add_flows), 3) if add_flows else 0.0,
            "adduction_flow_max_lps": round(max(add_flows), 3) if add_flows else 0.0,
            "adduction_velocity_mean_mps": round(sum(add_vels) / len(add_vels), 3) if add_vels else 0.0,
            "adduction_headloss_m_per_km": round(mean_hl_km, 3),
            "adduction_total_headloss_m": round(mean_hl_km * add_len_km, 3),
        }
    h0 = eps_series[0]["level_m"] if eps_series else 0.0
    h24 = eps_series[-1]["level_m"] if eps_series else 0.0
    h_min_obs = min(r["level_m"] for r in eps_series) if eps_series else 0.0
    h_max_obs = max(r["level_m"] for r in eps_series) if eps_series else 0.0
    eps_recovery_diff = abs(h24 - h0)
    h_min_cfg = float(src["tank_h_min_m"])
    h_max_cfg = float(src["tank_h_max_m"])
    eps_within_bounds = (h_min_obs >= h_min_cfg - 1e-3) and (h_max_obs <= h_max_cfg + 1e-3)

    swmm_rpt_check = parse_swmm_rpt_continuity(swmm_res["rpt_path"])
    swmm_err = swmm_rpt_check["continuity_error_pct"]
    swmm_found = bool(swmm_rpt_check.get("continuity_found", False))
    swmm_cont_pass = bool(
        is_swmm_continuity_within_tol(swmm_rpt_check, swmm_tol)
        and len(swmm_rpt_check["errors"]) == 0
    )

    cal = calibration_summary or {}
    byp = bypass_audit or {}

    base_mean_p = sum(b_nodes[j]["pressure_m"] for j in real_juncs) / max(len(real_juncs), 1)
    rem_mean_p = sum(p_nodes[j]["pressure_m"] for j in real_juncs) / max(len(real_juncs), 1)
    from hydraulics.sizing import compute_iwa_leakage_pressure_audit

    iwa_leakage_audit = compute_iwa_leakage_pressure_audit(
        baseline_mean_p_m=base_mean_p,
        remediated_mean_p_m=rem_mean_p,
        total_pipe_len_m=float(sizing.get("total_pipe_len_m", 0.0)),
        population=float(sizing.get("total_population", 0.0)),
    )

    return {
        "n_junctions": len(real_juncs),
        "baseline_p_min_m": round(min(b_nodes[j]["pressure_m"] for j in real_juncs), 2),
        "baseline_p_max_m": round(max(b_nodes[j]["pressure_m"] for j in real_juncs), 2),
        "baseline_p_mean_m": round(base_mean_p, 2),
        "baseline_exceed_pmax_count": len(base_high),
        "baseline_below_pmin_count": len(base_low),
        "remediated_peak_p_min_m": round(min(p_nodes[j]["pressure_m"] for j in real_juncs), 2),
        "remediated_peak_p_max_m": round(max(p_nodes[j]["pressure_m"] for j in real_juncs), 2),
        "remediated_peak_p_mean_m": round(rem_mean_p, 2),
        "iwa_leakage_audit": iwa_leakage_audit,
        "remediated_peak_violations": len(peak_low) + len(peak_high),
        "remediated_min_p_min_m": round(min(m_nodes[j]["pressure_m"] for j in real_juncs), 2),
        "remediated_min_p_max_m": round(max(m_nodes[j]["pressure_m"] for j in real_juncs), 2),
        "remediated_min_violations": len(min_low) + len(min_high),
        "max_diurnal_dh_m": round(max(abs(m_nodes[j]["pressure_m"] - p_nodes[j]["pressure_m"]) for j in real_juncs), 2),
        "diurnal_dh_violations": len(dh_viol),
        "pipes_exceed_vmax": vmax_viol,
        "pipes_below_usc": low_sc_pipes,
        "eps_tank_h0_m": round(h0, 3),
        "eps_tank_h24_m": round(h24, 3),
        "eps_tank_min_m": round(h_min_obs, 3),
        "eps_tank_max_m": round(h_max_obs, 3),
        "eps_tank_within_operating_band": eps_within_bounds,
        "eps_recovery_diff_m": round(eps_recovery_diff, 4),
        "eps_recovery_pass": (eps_recovery_diff <= eps_tol) and eps_within_bounds,
        "eps_series": eps_series,
        "two_tank_eps_audit": two_tank_eps_audit,
        "bypass_audit_passed": bool(byp.get("passed", True)),
        "calibration_status": cal.get("convergence_status", "UNKNOWN"),
        "calibration_termination_reason": cal.get("termination_reason", ""),
        "calibration_iterations": cal.get("iterations_run", 0),
        "calibration_rolled_back": bool(cal.get("rolled_back_to_best", False)),
        "catalog_overflow_pipes": cal.get("catalog_overflow_pipes", []),
        "swmm_continuity_error_pct": round(float(swmm_err), 4) if (swmm_found and swmm_err is not None) else None,
        "swmm_continuity_found": swmm_found,
        "swmm_continuity_pass": swmm_cont_pass,
        "swmm_rpt_errors": swmm_rpt_check["errors"],
        "epanet_warnings": {
            "Baseline": len(ep_base["parsed"]["warnings"]),
            "Remediated_Peak": len(ep_peak["parsed"]["warnings"]),
            "Remediated_Min": len(ep_min["parsed"]["warnings"]),
            "Remediated_EPS": len(ep_eps["parsed"]["warnings"]),
        },
    }


def extract_run_benchmark_metrics(qa_json: Dict[str, Any], label: str = "Snapshot") -> Dict[str, Any]:
    """Extract canonical scalar benchmark metrics from a completed WDS qa_qc_summary dict."""
    sizing = qa_json.get("sizing") or {}
    qa = qa_json.get("qa") or {}
    zoning = qa_json.get("zoning_summary") or {}
    n1 = qa_json.get("n_minus_1_audit") or {}
    n1_sum = n1.get("summary") or {}
    proj = qa_json.get("project") or {}

    return {
        "label": label,
        "municipality": proj.get("municipality", ""),
        "title": proj.get("title", ""),
        "q_avg_lps": round(float(sizing.get("q_avg_lps", 0.0)), 4),
        "q_h_max_lps": round(float(sizing.get("q_h_max_lps", 0.0)), 4),
        "v_tot_m3": round(float(sizing.get("v_tot_m3", 0.0)), 2),
        "zone_count": int(len(zoning.get("zones") or [])),
        "prv_count": int(len(zoning.get("prvs") or [])),
        "p_min_res_m": round(float(qa.get("remediated_peak_p_min_m", 0.0)), 2),
        "p_max_static_m": round(float(qa.get("remediated_min_p_max_m", 0.0)), 2),
        "total_pipe_len_m": round(float(sizing.get("total_pipe_len_m", 0.0)), 2),
        "weighted_mean_diam_mm": round(float(sizing.get("weighted_mean_diam_mm", 0.0)), 2),
        "worst_case_adf": (
            round(float(n1_sum["worst_case_adf"]), 4)
            if n1_sum.get("worst_case_adf") is not None
            else None
        ),
        "worst_case_todini_ir": (
            round(float(n1_sum["worst_case_todini_ir"]), 4)
            if n1_sum.get("worst_case_todini_ir") is not None
            else None
        ),
        "dem_vertical_uncertainty_m": round(float(sizing.get("dem_vertical_uncertainty_m", 0.0)), 3),
    }


def build_baseline_comparison_table(
    baseline_snapshot: Dict[str, Any],
    current_qa_json: Dict[str, Any],
) -> Dict[str, Any]:
    """Build structured Baseline vs. Current Scenario Delta comparison metrics for UI & reports."""
    base_m = (
        baseline_snapshot["metrics"]
        if isinstance(baseline_snapshot.get("metrics"), dict)
        else (
            extract_run_benchmark_metrics(baseline_snapshot, label=str(baseline_snapshot.get("label", "Locked Baseline")))
            if "sizing" in baseline_snapshot or "qa" in baseline_snapshot
            else dict(baseline_snapshot)
        )
    )
    curr_m = (
        current_qa_json["metrics"]
        if isinstance(current_qa_json.get("metrics"), dict)
        else (
            extract_run_benchmark_metrics(current_qa_json, label="Current Scenario")
            if "sizing" in current_qa_json or "qa" in current_qa_json
            else dict(current_qa_json)
        )
    )

    spec = [
        ("Average Daily Demand (Q_avg)", "L/s", "q_avg_lps", 3),
        ("Peak Hourly Demand (Q_h,max)", "L/s", "q_h_max_lps", 3),
        ("Head Tank Active Volume (V_tank)", "m³", "v_tot_m3", 2),
        ("Pressure Zone Count", "zones", "zone_count", 0),
        ("PRV Station Count", "PRVs", "prv_count", 0),
        ("Min Residual Pressure (P_min,res)", "m", "p_min_res_m", 2),
        ("Max Static Pressure (P_max,static)", "m", "p_max_static_m", 2),
        ("Total Pipe Network Length", "m", "total_pipe_len_m", 2),
        ("Weighted Mean Pipe Diameter", "mm", "weighted_mean_diam_mm", 2),
        ("Worst-Case N-1 ADF (ADF_min)", "ratio", "worst_case_adf", 4),
        ("Worst-Case Todini Resilience (I_r)", "index", "worst_case_todini_ir", 4),
    ]

    rows: List[Dict[str, Any]] = []
    for name, unit, key, dec in spec:
        bv = base_m.get(key)
        cv = curr_m.get(key)
        if bv is None and cv is None:
            delta = None
            delta_pct = None
        elif bv is None or cv is None:
            delta = None
            delta_pct = None
        else:
            d_val = float(cv) - float(bv)
            delta = round(d_val, dec) if dec > 0 else int(round(d_val))
            delta_pct = round(100.0 * d_val / abs(float(bv)), 2) if abs(float(bv)) > 1e-9 else None
        rows.append({
            "Metric": name,
            "Unit": unit,
            "Key": key,
            "Baseline": bv,
            "Current": cv,
            "Delta": delta,
            "Delta_Pct": delta_pct,
        })

    return {
        "baseline_label": str(baseline_snapshot.get("label") or base_m.get("label") or "Locked Baseline"),
        "baseline_timestamp_utc": baseline_snapshot.get("locked_timestamp_utc"),
        "baseline_metrics": base_m,
        "current_metrics": curr_m,
        "rows": rows,
    }
