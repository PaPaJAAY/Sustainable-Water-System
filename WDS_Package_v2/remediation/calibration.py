"""Closed-loop PRV pressure calibration, bottleneck upsizing & rollback governance."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from hydraulics.validation import validate_pipe_catalog
from solvers import EpanetBackend
from .topology import validate_network_topology, verify_zero_parallel_bypass
from .zoning import auto_cluster_zones_and_prvs, build_epanet_scenario_model

VALID_NON_CONVERGENCE_POLICIES = {"error", "best_candidate"}


class CalibrationConvergenceError(RuntimeError):
    """Raised when PRV calibration fails to satisfy configured hydraulic bounds."""

    def __init__(self, message: str, diagnostics: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics or {}


def _run_model(backend: EpanetBackend, model: Dict[str, Any], prefix: Path) -> Dict[str, Any]:
    return backend.solve_model(model, prefix.parent, prefix.name)


def _evaluate_candidate(
    real_juncs: List[str],
    p_nodes: Dict[str, Dict[str, Any]],
    m_nodes: Dict[str, Dict[str, Any]],
    p_links: Dict[str, Dict[str, Any]],
    prv_ids: Set[str],
    p_min: float,
    p_max: float,
    dh_max: float,
    v_max: float,
    enforce_velocity: bool,
) -> Dict[str, Any]:
    """Compute exact violation counts and violation magnitudes for candidate scoring."""
    peak_low_def = [p_min - p_nodes[j]["pressure_m"] for j in real_juncs if p_nodes[j]["pressure_m"] < p_min]
    peak_high_exc = [p_nodes[j]["pressure_m"] - p_max for j in real_juncs if p_nodes[j]["pressure_m"] > p_max]
    min_low_def = [p_min - m_nodes[j]["pressure_m"] for j in real_juncs if m_nodes[j]["pressure_m"] < p_min]
    min_high_exc = [m_nodes[j]["pressure_m"] - p_max for j in real_juncs if m_nodes[j]["pressure_m"] > p_max]
    dh_exc = [
        abs(m_nodes[j]["pressure_m"] - p_nodes[j]["pressure_m"]) - dh_max
        for j in real_juncs
        if abs(m_nodes[j]["pressure_m"] - p_nodes[j]["pressure_m"]) > dh_max
    ]
    vel_viol_pipes = [
        lid for lid, d in p_links.items()
        if lid not in prv_ids and d["velocity_mps"] > v_max
    ]

    p_viol_count = len(peak_low_def) + len(peak_high_exc) + len(min_low_def) + len(min_high_exc) + len(dh_exc)
    total_viol = p_viol_count + (len(vel_viol_pipes) if enforce_velocity else 0)
    max_mag = max(peak_low_def + peak_high_exc + min_low_def + min_high_exc + dh_exc + [0.0])

    return {
        "total_violations": total_viol,
        "pressure_violations": p_viol_count,
        "viol_low": len(peak_low_def) + len(min_low_def),
        "viol_high": len(peak_high_exc) + len(min_high_exc),
        "viol_dh": len(dh_exc),
        "vel_viol_pipes": vel_viol_pipes,
        "max_violation_m": round(max_mag, 4),
        "score": (total_viol, round(max_mag, 4)),
    }


def remediate_and_calibrate(
    cfg: Dict[str, Any],
    sizing: Dict[str, Any],
    starter_model: Dict[str, Any],
    epanet_backend: EpanetBackend,
    epanet_dir: Path,
    auto_calibrate: bool = True,
    auto_upsize: bool = False,
) -> Dict[str, Any]:
    """Execute zoning, multi-hop bypass audit, bottleneck upsizing, and auditable PRV calibration."""
    zcfg = cfg.get("zoning") or {}
    cal_cfg = cfg.get("calibration") or {}
    crit = cfg["criteria"]
    pipes_cfg = cfg["pipes"]

    p_min = float(crit["p_min_m"])
    p_max = float(crit["p_max_m"])
    dh_max = float(crit["delta_h_max_m"])
    v_max = float(crit["v_max_mps"])

    overflow_policy = str(pipes_cfg.get("catalog_overflow_policy", "error"))
    non_conv_policy = str(cal_cfg.get("non_convergence_policy", "error"))
    if non_conv_policy not in VALID_NON_CONVERGENCE_POLICIES:
        raise ValueError(
            f"calibration.non_convergence_policy must be one of {sorted(VALID_NON_CONVERGENCE_POLICIES)} "
            f"(got {non_conv_policy!r})."
        )
    max_iters = int(cal_cfg.get("max_iterations", 20))
    stagnation_limit = int(cal_cfg.get("stagnation_limit", 3))

    pipe_upgrades: Dict[str, float] = {k: float(v) for k, v in (pipes_cfg.get("pipe_upgrades") or {}).items()}
    mat_table = validate_pipe_catalog(pipes_cfg["material_table"])
    std_dns = [r["dn"] for r in mat_table]

    # Step 1: Establish zones and PRVs
    if zcfg.get("mode", "auto") == "auto" or (not zcfg.get("prvs") and not zcfg.get("zones")):
        zones, prv_list, zoning_audit = auto_cluster_zones_and_prvs(cfg, starter_model)
    else:
        topo_check = validate_network_topology(starter_model)
        if not topo_check["valid"]:
            raise ValueError("Starter network failed topology validation:\n  - " + "\n  - ".join(topo_check["errors"]))
        zones = copy.deepcopy(zcfg.get("zones", []))
        prv_list = copy.deepcopy(zcfg.get("prvs", []))
        zoning_audit = {
            "mode": "manual",
            "zone_count": len(zones),
            "prv_count": len(prv_list),
            "topology_validation": topo_check,
        }

    # Step 2: Verify multi-hop cross-zone bypass on the ACTUAL remediated graph
    m_initial = build_epanet_scenario_model(cfg, sizing, starter_model, "Remediated_Peak", prv_list, pipe_upgrades)
    bypass_audit = verify_zero_parallel_bypass(m_initial, zones)
    if not bypass_audit["passed"]:
        raise RuntimeError(
            f"Cross-zone bypass or topology validation failure detected in remediated model: "
            f"bypass_paths={bypass_audit['bypass_paths']}, "
            f"unverifiable_cross_zone_valves={bypass_audit['unverifiable_cross_zone_valves']}, "
            f"topology_errors={bypass_audit['topology_report']['errors']}"
        )

    real_juncs = list(sizing["rescaled_peak_lps"].keys())
    prv_ids = {p["id"] for p in prv_list}
    elevs = {j: float(d["elev"]) for j, d in starter_model["junctions"].items()}

    calibration_log: List[Dict[str, Any]] = []
    catalog_overflow_pipes: List[Dict[str, Any]] = []
    seen_states: Set[Tuple[Any, ...]] = set()
    best_state: Optional[Dict[str, Any]] = None
    no_improve_streak = 0
    convergence_status = "NOT_RUN"
    termination_reason = ""

    n_runs = max_iters if auto_calibrate else 1
    for it in range(n_runs):
        m_peak = build_epanet_scenario_model(cfg, sizing, starter_model, "Remediated_Peak", prv_list, pipe_upgrades)
        ep_peak = epanet_backend.solve_model(m_peak, epanet_dir, "Remediated_Peak")

        m_min = build_epanet_scenario_model(cfg, sizing, starter_model, "Remediated_Min", prv_list, pipe_upgrades)
        ep_min = epanet_backend.solve_model(m_min, epanet_dir, "Remediated_Min")

        p_nodes = ep_peak["parsed"]["node_blocks"][0][1]
        m_nodes = ep_min["parsed"]["node_blocks"][0][1]
        p_links = ep_peak["parsed"]["link_blocks"][0][1]

        missing_nodes = [j for j in real_juncs if j not in p_nodes or j not in m_nodes]
        if missing_nodes:
            termination_reason = f"epanet_missing_nodes: {missing_nodes[:5]}"
            convergence_status = "CONVERGENCE_FAILED"
            break

        non_dist_links = prv_ids | set((m_peak.get("valves") or {}).keys()) | set((m_peak.get("pumps") or {}).keys()) | {"P_TRANS_IN", "P_ADDUCTION_IN"}
        ev = _evaluate_candidate(
            real_juncs, p_nodes, m_nodes, p_links, non_dist_links,
            p_min, p_max, dh_max, v_max, enforce_velocity=auto_upsize,
        )

        calibration_log.append({
            "iteration": it,
            "total_violations": ev["total_violations"],
            "viol_low": ev["viol_low"],
            "viol_high": ev["viol_high"],
            "viol_dh": ev["viol_dh"],
            "vel_viol_count": len(ev["vel_viol_pipes"]),
            "max_violation_m": ev["max_violation_m"],
            "prv_settings": {p["id"]: p["setting_m"] for p in prv_list},
        })

        # Track best valid candidate for rollback safety
        if best_state is None or ev["score"] < best_state["score"]:
            best_state = {
                "score": ev["score"],
                "iteration": it,
                "prvs": copy.deepcopy(prv_list),
                "pipe_upgrades": copy.deepcopy(pipe_upgrades),
                "m_peak": m_peak,
                "ep_peak": ep_peak,
                "ep_min": ep_min,
                "eval": ev,
            }
            no_improve_streak = 0
        else:
            no_improve_streak += 1

        if ev["total_violations"] == 0:
            convergence_status = "CONVERGED"
            termination_reason = "all_criteria_satisfied"
            break

        if not auto_calibrate:
            convergence_status = "CONVERGENCE_FAILED"
            termination_reason = "calibration_disabled_with_violations"
            break

        # Detect oscillation (revisited PRV + pipe state)
        state_key = (
            tuple((p["id"], round(float(p["setting_m"]), 2)) for p in prv_list),
            tuple(sorted((k, round(float(v), 1)) for k, v in pipe_upgrades.items())),
        )
        if state_key in seen_states:
            convergence_status = "CONVERGENCE_FAILED"
            termination_reason = "oscillation_detected"
            break
        seen_states.add(state_key)

        # Detect stagnation
        if no_improve_streak >= stagnation_limit:
            convergence_status = "CONVERGENCE_FAILED"
            termination_reason = "stagnation_detected"
            break

        adjusted = False

        # A. Bottleneck velocity upsizing (respecting catalog_overflow_policy)
        if auto_upsize and ev["vel_viol_pipes"]:
            for pid in ev["vel_viol_pipes"]:
                if pid not in starter_model["pipes"]:
                    continue
                cur_dn = pipe_upgrades.get(pid, float(starter_model["pipes"][pid]["diameter"]))
                next_dn = next((d for d in std_dns if d > cur_dn), None)
                if next_dn is not None:
                    pipe_upgrades[pid] = next_dn
                    adjusted = True
                else:
                    entry = {
                        "pipe_id": pid,
                        "current_dn_mm": cur_dn,
                        "velocity_mps": p_links[pid]["velocity_mps"],
                        "v_max_mps": v_max,
                        "max_catalog_dn_mm": std_dns[-1],
                    }
                    if entry not in catalog_overflow_pipes:
                        catalog_overflow_pipes.append(entry)
                    if overflow_policy == "error":
                        raise ValueError(
                            f"Pipe catalog overflow during auto-upsizing: pipe '{pid}' velocity "
                            f"{p_links[pid]['velocity_mps']:.2f} m/s > v_max={v_max:.2f} m/s at "
                            f"maximum catalog diameter DN{std_dns[-1]:g}."
                        )

        def _upsize_zone_bottlenecks(zj_nodes: List[str], max_pipes: int = 3) -> bool:
            """Upsize up to top friction-bottleneck pipes touching a zone when auto_upsize is enabled."""
            if not auto_upsize:
                return False
            zj_set = set(zj_nodes)
            zone_pipes = [
                pid for pid, pinfo in starter_model["pipes"].items()
                if (pinfo["node1"] in zj_set or pinfo["node2"] in zj_set) and pid in p_links
            ]
            zone_pipes.sort(
                key=lambda pid: p_links[pid]["headloss_m_per_km"] * float(starter_model["pipes"][pid]["length"]) / 1000.0,
                reverse=True,
            )
            did_upsize = False
            upsized_count = 0
            for pid in zone_pipes:
                if upsized_count >= max_pipes:
                    break
                cur_dn = pipe_upgrades.get(pid, float(starter_model["pipes"][pid]["diameter"]))
                next_dn = next((d for d in std_dns if d > cur_dn), None)
                if next_dn is not None and p_links[pid]["headloss_m_per_km"] > 0.1:
                    pipe_upgrades[pid] = next_dn
                    did_upsize = True
                    upsized_count += 1
            return did_upsize

        # B. HGL-synchronized per-zone PRV calibration
        infeasible_zones: List[str] = []
        for z in zones:
            zj = [j for j in z["junctions"] if j in p_nodes]
            if not zj:
                continue
            z_min_p = min(min(p_nodes[j]["pressure_m"], m_nodes[j]["pressure_m"]) for j in zj)
            z_max_p = max(max(p_nodes[j]["pressure_m"], m_nodes[j]["pressure_m"]) for j in zj)
            z_max_dh = max(abs(m_nodes[j]["head_m"] - p_nodes[j]["head_m"]) for j in zj)
            zone_prvs = [p for p in prv_list if p["downstream_node"] in zj]
            zone_adjusted = False

            if not zone_prvs:
                if (z_min_p < p_min or z_max_dh > dh_max + 1e-6) and _upsize_zone_bottlenecks(zj):
                    adjusted = True
                    zone_adjusted = True
                elif z_max_dh > dh_max + 1e-6:
                    infeasible_zones.append(f"{z['name']} (Delta_H={z_max_dh:.2f} m > {dh_max} m and no pipes left to upsize)")
                continue

            if z_min_p < p_min and z_max_p > p_max:
                # Simultaneous low & high violation -> internal friction or elevation span exceeds band
                if _upsize_zone_bottlenecks(zj):
                    adjusted = True
                    zone_adjusted = True
                else:
                    infeasible_zones.append(
                        f"{z['name']} (min_P={z_min_p:.2f} m < {p_min}, max_P={z_max_p:.2f} m > {p_max})"
                    )
                continue

            delta_hgl = 0.0
            if z_min_p < p_min:
                deficit = p_min - z_min_p
                headroom_top = max(0.0, p_max - z_max_p)
                if headroom_top < deficit - 1e-6:
                    # Top headroom alone cannot cover deficit: upsize bottleneck pipes too
                    if _upsize_zone_bottlenecks(zj):
                        adjusted = True
                        zone_adjusted = True
                    if headroom_top >= 0.01:
                        delta_hgl = headroom_top
                    elif not zone_adjusted:
                        infeasible_zones.append(f"{z['name']} (zero top headroom to lift min_P={z_min_p:.2f} m)")
                        continue
                else:
                    delta_hgl = min(deficit + 0.5 * max(0.0, headroom_top - deficit), headroom_top)
            elif z_max_p > p_max:
                excess = z_max_p - p_max
                headroom_bot = max(0.0, z_min_p - p_min)
                if headroom_bot < excess - 1e-6:
                    # Bottom headroom alone cannot cover excess: upsize bottlenecks to lift z_min_p
                    if _upsize_zone_bottlenecks(zj):
                        adjusted = True
                        zone_adjusted = True
                    if headroom_bot >= 0.01:
                        delta_hgl = -headroom_bot
                    elif not zone_adjusted:
                        infeasible_zones.append(f"{z['name']} (zero bottom headroom to lower max_P={z_max_p:.2f} m)")
                        continue
                else:
                    delta_hgl = -min(excess + 0.5 * max(0.0, headroom_bot - excess), headroom_bot)

            if z_max_dh > dh_max + 1e-6:
                if _upsize_zone_bottlenecks(zj):
                    adjusted = True
                    zone_adjusted = True
                elif not zone_adjusted and abs(delta_hgl) < 0.01:
                    infeasible_zones.append(f"{z['name']} (Delta_H={z_max_dh:.2f} m > {dh_max} m and no pipes left to upsize)")

            if abs(delta_hgl) >= 0.01:
                # Synchronize all parallel PRVs in this zone to a unified new target HGL
                cur_zone_hgl = sum(p["setting_m"] + elevs[p["downstream_node"]] for p in zone_prvs) / len(zone_prvs)
                new_zone_hgl = cur_zone_hgl + delta_hgl
                for prv in zone_prvs:
                    new_set = round(new_zone_hgl - elevs[prv["downstream_node"]], 2)
                    if new_set < 0.0:
                        infeasible_zones.append(f"{prv['id']} requires negative setting ({new_set} m)")
                        continue
                    if abs(new_set - prv["setting_m"]) >= 0.01:
                        prv["setting_m"] = new_set
                        adjusted = True

        if not adjusted:
            convergence_status = "CONVERGENCE_FAILED"
            termination_reason = (
                f"hydraulically_infeasible: {'; '.join(infeasible_zones)}"
                if infeasible_zones
                else "no_feasible_prv_adjustment"
            )
            break
    else:
        if convergence_status != "CONVERGED":
            convergence_status = "CONVERGENCE_FAILED"
            termination_reason = f"max_iterations_reached ({max_iters})"

    # Rollback to best valid candidate so we never retain a degraded iteration
    assert best_state is not None
    rolled_back = best_state["iteration"] != (len(calibration_log) - 1)
    prv_list = best_state["prvs"]
    pipe_upgrades = best_state["pipe_upgrades"]
    m_peak = best_state["m_peak"]
    ep_peak = best_state["ep_peak"]
    ep_min = best_state["ep_min"]
    if rolled_back:
        ep_peak = epanet_backend.solve_model(m_peak, epanet_dir, "Remediated_Peak")
        m_min_best = build_epanet_scenario_model(cfg, sizing, starter_model, "Remediated_Min", prv_list, pipe_upgrades)
        ep_min = epanet_backend.solve_model(m_min_best, epanet_dir, "Remediated_Min")

    calibration_summary = {
        "convergence_status": convergence_status,
        "termination_reason": termination_reason,
        "iterations_run": len(calibration_log),
        "best_iteration": best_state["iteration"],
        "rolled_back_to_best": rolled_back,
        "final_violations": best_state["eval"]["total_violations"],
        "final_max_violation_m": best_state["eval"]["max_violation_m"],
        "catalog_overflow_pipes": catalog_overflow_pipes,
        "history": calibration_log,
    }

    if convergence_status != "CONVERGED" and non_conv_policy == "error":
        raise CalibrationConvergenceError(
            f"PRV calibration failed to converge ({termination_reason}): "
            f"best candidate at iteration {best_state['iteration']} still has "
            f"{best_state['eval']['total_violations']} violation(s) "
            f"(max magnitude={best_state['eval']['max_violation_m']} m).",
            diagnostics=calibration_summary,
        )

    return {
        "zones": zones,
        "prvs": prv_list,
        "pipe_upgrades": pipe_upgrades,
        "m_peak": m_peak,
        "ep_peak": ep_peak,
        "ep_min": ep_min,
        "zoning_audit": zoning_audit,
        "bypass_audit": bypass_audit,
        "calibration_summary": calibration_summary,
    }
