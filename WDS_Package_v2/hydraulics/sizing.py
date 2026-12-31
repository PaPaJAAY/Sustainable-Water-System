"""Colebrook-White friction, tank sizing & geometry, feed/adduction & GIS network synthesis."""
from __future__ import annotations

import copy
import heapq
import math
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple, Union

from project_config.models import WdsConfiguration, normalize_wds_config
from spatial._common import _is_finite_number
from spatial.crs import _looks_like_wgs84_coords, validate_projected_metric_crs, wgs84_to_utm
from spatial.dem import resolve_dem_vertical_uncertainty_m, sample_dem_elevations
from spatial.discretization import (
    _polyline_len_2d,
    discretize_and_simplify_network,
    is_discretization_enabled,
    orient_pipe_vertices,
    route_polyline_along_street_graph,
)
from spatial.gis_io import load_gis_links, load_gis_nodes
from .demographics import _allocate_resident_and_floating_peak_demands, resolve_demographic_demands
from .validation import (
    PN_BAR_TO_METERS,
    VALID_ASPECT_RATIO_MODES,
    VALID_DEMAND_ALLOCATION_METHODS,
    VALID_HEADLOSS_FORMULAS,
    VALID_OVERFLOW_POLICIES,
    VALID_SIZING_BASES,
    VALID_TANK_SHAPES,
    detect_source_and_primary_feed,
    validate_pipe_catalog,
)


def compute_reservoir_siting_window(
    node_elevations: Dict[str, float],
    h_min_service_m: float,
    h_max_service_m: float,
    delta_h_tank_m: float,
    delta_hf_max_m: float = 0.0,
    node_coords: Optional[Dict[str, Tuple[float, float]]] = None,
    current_tank_site: Optional[Dict[str, float]] = None,
    candidate_dem_points: Optional[List[Dict[str, Any]]] = None,
    dem_vertical_uncertainty_m: Optional[float] = None,
    data_provenance: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """6-Step Reservoir Elevation Window & Map Siting Advisor (with provenance-aware sigma_DEM buffer).

    Steps:
      1. Extract lowest & highest junction ground elevations (z_min, z_max).
      2. Validate service pressure head bounds (H_min, H_max), usable tank depth Delta_h_tank = h_max - h_min,
         estimated peak friction head loss Delta_hf_max, and DEM vertical uncertainty sigma_DEM >= 0.
      3. Maximum Allowable Reservoir Water Level (static check at lowest user):
            H_{w,max,allow} = z_min + H_max - sigma_DEM
      4. Minimum Required Reservoir Water Level (peak-demand check at highest user):
            H_{w,min,req} = z_max + H_min + Delta_hf_max + sigma_DEM
            H_{w,max,req} = H_{w,min,req} + Delta_h_tank
      5. Single-zone feasibility evaluation (H_{w,max,req} <= H_{w,max,allow}):
            - If feasible: returns valid window [H_{w,max,req}, H_{w,max,allow}] and highlights all
              candidate network/DEM nodes whose ground elevation lies within that window.
            - If infeasible: returns exact excess relief deficit Delta_Z_excess = H_{w,max,req} - H_{w,max,allow}
              and flags multi_zone_prv_mandatory = True.
      6. Optional verification of a configured tank site (z_min_m, h_min_m, h_max_m).
    """
    if not isinstance(node_elevations, dict) or not node_elevations:
        raise ValueError("node_elevations must be a non-empty {node_id: elev_m} mapping.")
    clean_elevs: Dict[str, float] = {}
    for nid, zv in node_elevations.items():
        if not _is_finite_number(zv):
            raise ValueError(f"Non-finite elevation on node '{nid}': {zv!r}")
        clean_elevs[str(nid)] = float(zv)

    if not _is_finite_number(h_min_service_m) or float(h_min_service_m) < 0.0:
        raise ValueError(f"h_min_service_m must be finite and >= 0 (got {h_min_service_m!r}).")
    if not _is_finite_number(h_max_service_m) or float(h_max_service_m) <= float(h_min_service_m):
        raise ValueError(f"h_max_service_m ({h_max_service_m}) must be > h_min_service_m ({h_min_service_m}).")
    if not _is_finite_number(delta_h_tank_m) or float(delta_h_tank_m) <= 0.0:
        raise ValueError(f"delta_h_tank_m (h_max - h_min) must be finite and > 0 (got {delta_h_tank_m!r}).")
    if not _is_finite_number(delta_hf_max_m) or float(delta_hf_max_m) < 0.0:
        raise ValueError(f"delta_hf_max_m must be finite and >= 0 (got {delta_hf_max_m!r}).")

    sigma_dem, sigma_basis = resolve_dem_vertical_uncertainty_m(
        data_provenance=data_provenance,
        explicit_override_m=dem_vertical_uncertainty_m,
    )

    h_min_s = float(h_min_service_m)
    h_max_s = float(h_max_service_m)
    dh_tank = float(delta_h_tank_m)
    dh_f = float(delta_hf_max_m)

    # Step 1
    z_min_node = min(clean_elevs, key=lambda k: clean_elevs[k])
    z_max_node = max(clean_elevs, key=lambda k: clean_elevs[k])
    z_min = clean_elevs[z_min_node]
    z_max = clean_elevs[z_max_node]
    terrain_relief = z_max - z_min

    # Step 3 (with provenance-aware DEM vertical uncertainty buffer)
    h_w_max_allow = z_min + h_max_s - sigma_dem

    # Step 4 (with provenance-aware DEM vertical uncertainty buffer)
    h_w_min_req = z_max + h_min_s + dh_f + sigma_dem
    h_w_max_req = h_w_min_req + dh_tank

    # Step 5
    margin_m = h_w_max_allow - h_w_max_req
    feasible = margin_m >= -1e-9
    excess_deficit_m = 0.0 if feasible else abs(margin_m)
    window_mid = 0.5 * (h_w_max_req + h_w_max_allow)

    node_assessments: List[Dict[str, Any]] = []
    candidate_nodes: List[Dict[str, Any]] = []
    coords_map = node_coords or {}
    junction_xys: List[Tuple[float, float]] = [
        (float(xy[0]), float(xy[1])) for xy in coords_map.values() if xy is not None
    ]
    all_screen_points: List[Tuple[str, float, Optional[float], Optional[float], str]] = []
    for nid, zv in sorted(clean_elevs.items()):
        xy = coords_map.get(nid)
        all_screen_points.append((nid, zv, float(xy[0]) if xy is not None else None, float(xy[1]) if xy is not None else None, "network_junction"))
    for idx_d, dp in enumerate(candidate_dem_points or []):
        if isinstance(dp, dict) and _is_finite_number(dp.get("elev_m")):
            all_screen_points.append((
                str(dp.get("id") or f"DEM_SITE_{idx_d + 1}"),
                float(dp["elev_m"]),
                float(dp["x"]) if _is_finite_number(dp.get("x")) else None,
                float(dp["y"]) if _is_finite_number(dp.get("y")) else None,
                "dem_candidate",
            ))

    for nid, zv, px, py, ptype in all_screen_points:
        if feasible and (h_w_max_req - 1e-6 <= zv <= h_w_max_allow + 1e-6):
            status = "Candidate Site (Inside Window)"
        elif zv < h_w_max_req - 1e-6:
            status = "Below Required Window"
        else:
            status = "Above Allowable Window"
        if ptype == "network_junction":
            dist_to_street: Optional[float] = 0.0 if (px is not None and py is not None) else None
        elif px is not None and py is not None and junction_xys:
            dist_to_street = min(math.hypot(px - jx, py - jy) for jx, jy in junction_xys)
        else:
            dist_to_street = None
        rec = {
            "node_id": nid,
            "point_type": ptype,
            "elev_m": round(zv, 3),
            "x": round(px, 3) if px is not None else None,
            "y": round(py, 3) if py is not None else None,
            "dist_to_nearest_street_m": round(dist_to_street, 2) if dist_to_street is not None else None,
            "in_valid_window": status == "Candidate Site (Inside Window)",
            "status": status,
            "dist_to_window_mid_m": round(abs(zv - window_mid), 3),
        }
        node_assessments.append(rec)
        if rec["in_valid_window"]:
            candidate_nodes.append(rec)
    candidate_nodes.sort(
        key=lambda r: (
            0 if (r["dist_to_nearest_street_m"] is None or r["dist_to_nearest_street_m"] <= 150.0) else 1,
            r["dist_to_window_mid_m"],
        )
    )

    # Step 6: Optional verification of currently configured tank site
    current_site_check: Optional[Dict[str, Any]] = None
    if isinstance(current_tank_site, dict) and _is_finite_number(current_tank_site.get("z_min_m")):
        tz = float(current_tank_site["z_min_m"])
        th_min = float(current_tank_site.get("h_min_m", 0.0))
        th_max = float(current_tank_site.get("h_max_m", dh_tank))
        cfg_hw_min = tz + th_min
        cfg_hw_max = tz + th_max
        peak_ok = cfg_hw_min >= h_w_min_req - 1e-6
        static_ok = cfg_hw_max <= h_w_max_allow + 1e-6
        current_site_check = {
            "tank_z_min_m": round(tz, 3),
            "configured_hw_min_m": round(cfg_hw_min, 3),
            "configured_hw_max_m": round(cfg_hw_max, 3),
            "peak_head_pass": peak_ok,
            "static_pressure_pass": static_ok,
            "single_zone_compliant": peak_ok and static_ok,
        }

    if feasible:
        recommendation = (
            f"Single-zone gravity siting is FEASIBLE. Valid reservoir top water-level window: "
            f"[{h_w_max_req:.2f}, {h_w_max_allow:.2f}] m a.s.l. (margin = {margin_m:.2f} m; "
            f"{len(candidate_nodes)} network/DEM node(s) fall directly inside the window)."
        )
    else:
        recommendation = (
            f"Single-zone gravity siting is PHYSICALLY INFEASIBLE (excess relief deficit "
            f"Delta_Z_excess = {excess_deficit_m:.2f} m: required top level {h_w_max_req:.2f} m > "
            f"max allowable {h_w_max_allow:.2f} m). Multi-zone pressure partitioning (series PRVs or "
            f"separate elevation subnetworks) is physically mandatory and handled automatically by the auto-zoning solver."
        )

    return {
        "z_min_m": round(z_min, 3),
        "z_min_node": z_min_node,
        "z_max_m": round(z_max, 3),
        "z_max_node": z_max_node,
        "terrain_relief_m": round(terrain_relief, 3),
        "h_min_service_m": round(h_min_s, 3),
        "h_max_service_m": round(h_max_s, 3),
        "delta_h_tank_m": round(dh_tank, 3),
        "delta_hf_max_m": round(dh_f, 3),
        "dem_vertical_uncertainty_m": round(sigma_dem, 3),
        "dem_uncertainty_basis": sigma_basis,
        "h_w_max_allow_m": round(h_w_max_allow, 3),
        "h_w_min_req_m": round(h_w_min_req, 3),
        "h_w_max_req_m": round(h_w_max_req, 3),
        "single_zone_feasible": feasible,
        "multi_zone_prv_mandatory": not feasible,
        "window_margin_m": round(margin_m, 3),
        "excess_relief_deficit_m": round(excess_deficit_m, 3),
        "valid_window_m": [round(h_w_max_req, 3), round(h_w_max_allow, 3)] if feasible else None,
        "candidate_nodes": candidate_nodes,
        "node_assessments": node_assessments,
        "current_site_check": current_site_check,
        "recommendation": recommendation,
    }


def evaluate_reservoir_siting(
    *,
    model: Optional[Mapping[str, Any]] = None,
    candidate_dem_points: Optional[List[Dict[str, Any]]] = None,
    h_min_service_m: float,
    h_max_service_m: float,
    tank_h_min_m: float,
    tank_h_max_m: float,
    delta_hf_max_m: float = 0.0,
    tank_z_min_m: Optional[float] = None,
    dem_vertical_uncertainty_m: Optional[float] = None,
    data_provenance: Optional[Dict[str, Any]] = None,
    preview_z_bounds: Optional[Tuple[float, float]] = None,
) -> Optional[Dict[str, Any]]:
    """Evaluate 6-step reservoir siting window uniformly from Baseline Network, DEM points, or preview bounds."""
    h_usable = float(tank_h_max_m) - float(tank_h_min_m)
    if h_usable <= 0.0 or float(h_max_service_m) <= float(h_min_service_m):
        return None

    has_live_juncs = bool(model and model.get("junctions"))
    extra_dem_pts = candidate_dem_points
    if has_live_juncs:
        siting_elevs = {str(jid): float(jd["elev"]) for jid, jd in model["junctions"].items()}  # type: ignore[index]
        siting_coords = dict(model.get("coordinates") or {})  # type: ignore[union-attr]
    elif candidate_dem_points and len(candidate_dem_points) >= 2:
        siting_elevs = {str(p["id"]): float(p["elev_m"]) for p in candidate_dem_points}
        siting_coords = {
            str(p["id"]): (float(p["x"]), float(p["y"]))
            for p in candidate_dem_points
            if _is_finite_number(p.get("x")) and _is_finite_number(p.get("y"))
        }
        extra_dem_pts = None
    elif preview_z_bounds is not None and len(preview_z_bounds) == 2:
        siting_elevs = {
            "LOW_USER": float(preview_z_bounds[0]),
            "HIGH_USER": float(preview_z_bounds[1]),
        }
        siting_coords = {}
    else:
        return None

    current_site = (
        {
            "z_min_m": float(tank_z_min_m),
            "h_min_m": float(tank_h_min_m),
            "h_max_m": float(tank_h_max_m),
        }
        if tank_z_min_m is not None and _is_finite_number(tank_z_min_m)
        else None
    )
    return compute_reservoir_siting_window(
        node_elevations=siting_elevs,
        h_min_service_m=float(h_min_service_m),
        h_max_service_m=float(h_max_service_m),
        delta_h_tank_m=h_usable,
        delta_hf_max_m=float(delta_hf_max_m),
        node_coords=siting_coords,
        current_tank_site=current_site,
        candidate_dem_points=extra_dem_pts,
        dem_vertical_uncertainty_m=dem_vertical_uncertainty_m,
        data_provenance=data_provenance,
    )


def select_optimal_tank_site_from_siting(
    siting_res: Optional[Dict[str, Any]],
    model: Optional[Mapping[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Select the highest-scoring optimal high-ground tank site from the 6-Step Reservoir Elevation Window Advisor."""
    if not isinstance(siting_res, dict):
        return None

    if siting_res.get("single_zone_feasible"):
        cands = [
            c for c in (siting_res.get("candidate_nodes") or [])
            if c.get("x") is not None and c.get("y") is not None
            and math.isfinite(float(c["x"])) and math.isfinite(float(c["y"]))
            and not (abs(float(c["x"])) < 1e-6 and abs(float(c["y"])) < 1e-6)
        ]
        if cands:
            w_lo = float(siting_res["h_w_max_req_m"])
            w_hi = float(siting_res["h_w_max_allow_m"])
            w_mid = 0.5 * (w_lo + w_hi)
            best = min(
                cands,
                key=lambda c: (abs(float(c["elev_m"]) - w_mid), -float(c["elev_m"]), str(c["node_id"])),
            )
            return {
                "node_id": str(best["node_id"]),
                "x": round(float(best["x"]), 3),
                "y": round(float(best["y"]), 3),
                "elev_m": round(float(best["elev_m"]), 3),
                "selection_basis": "feasible_elevation_window_optimal",
                "provenance": "Auto_Siting_Advisor_DEM",
                "window_m": [round(w_lo, 2), round(w_hi, 2)],
            }

    spatial_pts = [
        p for p in (siting_res.get("node_assessments") or [])
        if p.get("x") is not None and p.get("y") is not None
        and math.isfinite(float(p["x"])) and math.isfinite(float(p["y"]))
        and not (abs(float(p["x"])) < 1e-6 and abs(float(p["y"])) < 1e-6)
    ]
    if not spatial_pts:
        return None

    deg_map: Dict[str, int] = {}
    if model and isinstance(model.get("pipes"), Mapping):
        for p in model["pipes"].values():
            n1, n2 = str(p["node1"]), str(p["node2"])
            deg_map[n1] = deg_map.get(n1, 0) + 1
            deg_map[n2] = deg_map.get(n2, 0) + 1

    max_elev = max(float(p["elev_m"]) for p in spatial_pts)
    xs_sp = [float(p["x"]) for p in spatial_pts]
    ys_sp = [float(p["y"]) for p in spatial_pts]
    min_x, max_x, min_y, max_y = min(xs_sp), max(xs_sp), min(ys_sp), max(ys_sp)

    def _is_perimeter(pt: Dict[str, Any]) -> bool:
        nid = str(pt["node_id"])
        if nid in deg_map and deg_map[nid] <= 1:
            return True
        xv, yv = float(pt["x"]), float(pt["y"])
        return (
            abs(xv - min_x) <= 1.0 or abs(xv - max_x) <= 1.0
            or abs(yv - min_y) <= 1.0 or abs(yv - max_y) <= 1.0
        )

    top_band = [p for p in spatial_pts if float(p["elev_m"]) >= max_elev - 1.0]
    perim_top = [p for p in top_band if _is_perimeter(p)]
    pool = perim_top if perim_top else top_band
    best = max(pool, key=lambda p: (float(p["elev_m"]), -abs(float(p["x"])), str(p["node_id"])))
    return {
        "node_id": str(best["node_id"]),
        "x": round(float(best["x"]), 3),
        "y": round(float(best["y"]), 3),
        "elev_m": round(float(best["elev_m"]), 3),
        "selection_basis": "steep_terrain_zone1_perimeter_high_point",
        "provenance": "Auto_Siting_Advisor_DEM",
        "window_m": None,
    }


def clamp_steady_tank_heads(
    tank_z_min_m: float,
    tank_h_min_m: float,
    tank_h_max_m: float,
    cur_h_min_head_m: float,
    cur_h_max_head_m: float,
) -> Tuple[float, float]:
    """Keep steady Peak/Min boundary heads inside [z_min + h_min, z_min + h_max] when site elevation shifts."""
    new_z = float(tank_z_min_m)
    h_min = float(tank_h_min_m)
    h_max = float(tank_h_max_m)
    cur_lo = float(cur_h_min_head_m)
    cur_hi = float(cur_h_max_head_m)
    if new_z + h_min - 1e-4 <= cur_lo <= cur_hi <= new_z + h_max + 1e-4:
        return cur_lo, cur_hi
    return (
        round(new_z + max(h_max - 0.7, h_min), 2),
        round(new_z + h_max, 2),
    )


def compute_conti_fire_flow_lps(population: float) -> float:
    """Compute Italian Formula di Conti fire flow Q_f = 6 * sqrt(P / 1000) [L/s]."""
    return 6.0 * math.sqrt(max(float(population), 0.0) / 1000.0)


def size_reservoir_appurtenances(
    compartment_area_m2: float,
    h_max_m: float,
    q_in_lps: float,
    *,
    compartments: int = 2,
    drain_time_hours: float = 2.0,
    drain_mu: float = 0.60,
    overflow_h0_m: float = 0.10,
    overflow_hb_m: float = 0.10,
    q_h_max_lps: Optional[float] = None,
) -> Dict[str, Any]:
    """Size reservoir bottom drain, Bazin/orifice overflow (no shut-off valve) & chlorination contact time."""
    n = max(int(compartments), 1)
    omega = max(float(compartment_area_m2), 1e-6)
    h_m = max(float(h_max_m), 0.1)
    t_s = max(float(drain_time_hours), 0.25) * 3600.0
    g = 9.81
    std_dns = [50, 65, 80, 100, 125, 150, 200, 250, 300, 350, 400, 500]

    def _pick_dn(req_mm: float) -> int:
        return next((d for d in std_dns if d >= req_mm - 1e-6), std_dns[-1])

    # Bottom drain per compartment (full drawdown h_max -> 0 in drain_time_hours)
    num_d = 8.0 * omega * math.sqrt(h_m)
    den_d = t_s * float(drain_mu) * math.pi * math.sqrt(2.0 * g)
    d_drain_calc_mm = math.sqrt(num_d / den_d) * 1000.0
    drain_dn_mm = _pick_dn(d_drain_calc_mm)
    d_act_m = drain_dn_mm / 1000.0
    t_actual_h = (num_d / (d_act_m * d_act_m * float(drain_mu) * math.pi * math.sqrt(2.0 * g))) / 3600.0

    # Overflow per compartment (inflow split across n compartments; NO shut-off valve!)
    q_comp_m3s = (max(float(q_in_lps), 0.0) / float(n)) / 1000.0
    d_bazin_mm = (q_comp_m3s / (0.415 * math.pi * (float(overflow_h0_m) ** 1.5) * math.sqrt(2.0 * g))) * 1000.0 if q_comp_m3s > 0 else 0.0
    d_orif_mm = math.sqrt((4.0 * q_comp_m3s) / (0.60 * math.pi * math.sqrt(float(overflow_hb_m)) * math.sqrt(2.0 * g))) * 1000.0 if q_comp_m3s > 0 else 0.0
    ov_dn_mm = _pick_dn(max(d_bazin_mm, d_orif_mm)) if q_comp_m3s > 0 else 0

    # Becciu & Paoletti Cap. 5 chlorination contact time check (>= 20 min at peak flow)
    v_tot_m3 = omega * float(n) * h_m
    contact_min: Optional[float] = None
    contact_pass: Optional[bool] = None
    if q_h_max_lps is not None and float(q_h_max_lps) > 0.0:
        contact_min = v_tot_m3 / (float(q_h_max_lps) * 0.06)
        contact_pass = contact_min >= 20.0

    return {
        "compartments": n,
        "compartment_area_m2": round(omega, 2),
        "drain_target_hours": float(drain_time_hours),
        "drain_d_calc_mm": round(d_drain_calc_mm, 2),
        "drain_dn_mm": drain_dn_mm,
        "drain_actual_hours": round(t_actual_h, 2),
        "overflow_q_per_comp_lps": round(q_comp_m3s * 1000.0, 3),
        "overflow_bazin_d_mm": round(d_bazin_mm, 2),
        "overflow_orifice_d_mm": round(d_orif_mm, 2),
        "overflow_dn_mm": ov_dn_mm,
        "overflow_shutoff_valve_allowed": False,
        "chlorination_contact_min": round(contact_min, 1) if contact_min is not None else None,
        "chlorination_contact_pass": contact_pass,
    }


def water_kinematic_viscosity_m2s(temp_c: float = 20.0) -> float:
    """Return water kinematic viscosity nu [m^2/s] as a function of temperature (Twort 6th Ed. Ch. 12)."""
    table = (
        (0.0, 1.787e-6),
        (5.0, 1.519e-6),
        (10.0, 1.307e-6),
        (15.0, 1.140e-6),
        (20.0, 1.004e-6),
        (25.0, 0.893e-6),
        (30.0, 0.801e-6),
        (40.0, 0.658e-6),
    )
    t = float(temp_c)
    if t <= table[0][0]:
        return table[0][1]
    if t >= table[-1][0]:
        return table[-1][1]
    for (t0, nu0), (t1, nu1) in zip(table, table[1:]):
        if t0 <= t <= t1:
            w = (t - t0) / (t1 - t0)
            return nu0 + w * (nu1 - nu0)
    return 1.004e-6


def compute_iwa_leakage_pressure_audit(
    baseline_mean_p_m: float,
    remediated_mean_p_m: float,
    total_pipe_len_m: float,
    population: float,
    *,
    n_connections: Optional[float] = None,
    baseline_loss_pct: float = 20.0,
    n1_exponent: float = 1.0,
    carl_m3_per_d: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute IWA UARL, ILI & FAVAD pressure-leakage reduction from PRV zoning (Twort 6th Ed. Ch. 1, 14, 16)."""
    l_km = max(float(total_pipe_len_m), 0.0) / 1000.0
    n_c = float(n_connections) if (n_connections is not None and float(n_connections) > 0) else max(float(population) / 2.6, 1.0)
    p_base = max(float(baseline_mean_p_m), 0.0)
    p_rem = max(float(remediated_mean_p_m), 0.0)
    n1 = max(float(n1_exponent), 0.0)
    # Twort Eq. (UARL) [L/d] = (18 * L_m + 0.80 * N_c) * P (ignoring private underground length L_p)
    uarl_base_m3d = ((18.0 * l_km + 0.80 * n_c) * p_base) / 1000.0
    uarl_rem_m3d = ((18.0 * l_km + 0.80 * n_c) * p_rem) / 1000.0
    p_ratio = (p_rem / p_base) if p_base > 1e-6 else 1.0
    reduction_pct = ((1.0 - p_ratio) * 100.0) if p_base > 1e-6 else 0.0
    favad_reduction_pct = ((1.0 - (p_ratio ** n1)) * 100.0) if p_base > 1e-6 else 0.0
    est_loss_base_pct = max(float(baseline_loss_pct), 0.0)
    est_loss_rem_pct = est_loss_base_pct * (p_ratio ** n1) if p_base > 1e-6 else est_loss_base_pct

    ili_base: Optional[float] = None
    ili_rem: Optional[float] = None
    ili_band: Optional[str] = None
    if carl_m3_per_d is not None and float(carl_m3_per_d) >= 0.0:
        carl = float(carl_m3_per_d)
        if uarl_base_m3d > 1e-6:
            ili_base = round(carl / uarl_base_m3d, 2)
            if ili_base <= 2.0:
                ili_band = "<=2 Well-managed"
            elif ili_base <= 8.0:
                ili_band = "2-8 Reduction potential"
            else:
                ili_band = ">8 Urgent"
        if uarl_rem_m3d > 1e-6:
            carl_rem = carl * (p_ratio ** n1)
            ili_rem = round(carl_rem / uarl_rem_m3d, 2)

    method_str = (
        "IWA UARL (18*Lm + 0.80*Nc)*P & ILI bands (Twort 6th Ed. Ch. 1 p. 18, linear N1=1.0)"
        if abs(n1 - 1.0) < 1e-6
        else f"IWA UARL & ILI bands (Twort 6th Ed. Ch. 1 p. 18) + IWA Water Loss Task Force FAVAD power-law (N1={n1:.2f})"
    )

    return {
        "mains_length_km": round(l_km, 3),
        "estimated_connections": round(n_c, 0),
        "baseline_mean_p_m": round(p_base, 2),
        "remediated_mean_p_m": round(p_rem, 2),
        "uarl_baseline_m3_per_d": round(uarl_base_m3d, 2),
        "uarl_remediated_m3_per_d": round(uarl_rem_m3d, 2),
        "pressure_leakage_reduction_pct": round(reduction_pct, 2),
        "n1_exponent": round(n1, 3),
        "favad_leakage_reduction_pct": round(favad_reduction_pct, 2),
        "ili_baseline": ili_base,
        "ili_remediated": ili_rem,
        "ili_band": ili_band,
        "dpcm1996_baseline_loss_pct": round(est_loss_base_pct, 1),
        "estimated_post_prv_loss_pct": round(est_loss_rem_pct, 1),
        "method": method_str,
    }


def compute_tank_storage_mass_balance(
    pattern_24h: List[float],
    q_avg_lps: float,
    q_in_lps: float,
    h_min_m: float,
    h_max_m: float,
    firefighting: Mapping[str, Any],
    emergency_reserve_hours: float,
    *,
    tank_geometry_cfg: Optional[Mapping[str, Any]] = None,
    n_sources: int = 1,
    tank_init_level_m: Optional[float] = None,
    allow_zero_area: bool = True,
    population: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute 24h diurnal balancing volume, reserves, geometry, EPS swing & feasible h_0 window."""
    h_min = float(h_min_m)
    h_max = float(h_max_m)
    h_usable = h_max - h_min
    if h_usable <= 0.0:
        raise ValueError(f"Usable tank operating depth h_max - h_min must be > 0 (got {h_usable}).")

    raw_pat = [float(x) for x in pattern_24h] if len(pattern_24h) == 24 else [1.0] * 24
    pat_mean = sum(raw_pat) / 24.0 if len(raw_pat) == 24 else 0.0
    if pat_mean <= 0.0:
        pattern = [1.0] * 24
    elif abs(pat_mean - 1.0) > 1e-4:
        pattern = [round(m / pat_mean, 4) for m in raw_pat]
    else:
        pattern = raw_pat

    q_avg = float(q_avg_lps)
    q_in = float(q_in_lps)
    q_tank_out_avg = q_in if (int(n_sources) > 1 and q_in > 0.0) else q_avg

    cum_curve_m3: List[float] = [0.0]
    hourly_balance: List[Dict[str, float]] = []
    for hr, mult in enumerate(pattern):
        q_out_hr = q_tank_out_avg * mult
        dv_m3 = (q_in - q_out_hr) * 3.6
        cum_next = cum_curve_m3[-1] + dv_m3
        cum_curve_m3.append(cum_next)
        hourly_balance.append({
            "hour": float(hr),
            "multiplier": mult,
            "inflow_lps": round(q_in, 4),
            "outflow_lps": round(q_out_hr, 4),
            "net_m3": round(dv_m3, 3),
            "cum_m3": round(cum_next, 3),
        })

    v_bal_m3 = max(cum_curve_m3) - min(cum_curve_m3)
    if str(firefighting.get("mode") or "").strip().lower() == "conti" and population is not None and float(population) > 0.0:
        q_f_hyd = compute_conti_fire_flow_lps(float(population))
    else:
        q_f_hyd = float(firefighting["flow_per_hydrant_lps"])
    q_f_lps = q_f_hyd
    if not firefighting.get("combined_flow", False):
        q_f_lps *= float(firefighting["n_hydrants"])
    t_f_h = float(firefighting["duration_hours"])
    v_f_m3 = q_f_lps * t_f_h * 3.6
    v_r_m3 = q_avg * float(emergency_reserve_hours) * 3.6
    absorb_fire = bool(firefighting.get("absorb_in_emergency_reserve", False))
    v_tot_m3 = (v_bal_m3 + max(v_f_m3, v_r_m3)) if absorb_fire else (v_bal_m3 + v_f_m3 + v_r_m3)
    twort_storage_hours_add = v_tot_m3 / max(q_avg * 3.6, 1e-6) if q_avg > 0.0 else 0.0

    tank_area_m2 = v_tot_m3 / h_usable if v_tot_m3 > 0.0 else 0.0
    geom_area = max(tank_area_m2, 1e-6) if allow_zero_area else tank_area_m2
    tank_geometry = compute_tank_geometry(geom_area, dict(tank_geometry_cfg) if tank_geometry_cfg is not None else None)
    dead_storage_m3 = tank_area_m2 * h_min
    gross_tank_vol_m3 = tank_area_m2 * h_max

    max_rise_m = max(cum_curve_m3) / tank_area_m2 if tank_area_m2 > 0.0 else 0.0
    min_drop_m = abs(min(cum_curve_m3)) / tank_area_m2 if tank_area_m2 > 0.0 else 0.0
    eps_swing_m = max_rise_m + min_drop_m
    swing_exceeds_usable = eps_swing_m > h_usable + 1e-6

    feasible_init_low = h_min + min_drop_m
    feasible_init_high = h_max - max_rise_m
    init_in_bounds: Optional[bool] = None
    init_in_window: Optional[bool] = None
    if tank_init_level_m is not None:
        h0 = float(tank_init_level_m)
        init_in_bounds = h_min <= h0 <= h_max
        init_in_window = bool(init_in_bounds and (feasible_init_low - 1e-3 <= h0 <= feasible_init_high + 1e-3))

    return {
        "pattern_24h_normalized": pattern,
        "cum_curve_m3": cum_curve_m3,
        "hourly_balance": hourly_balance,
        "v_bal_m3": v_bal_m3,
        "q_f_lps": q_f_lps,
        "v_f_m3": v_f_m3,
        "v_r_m3": v_r_m3,
        "v_tot_m3": v_tot_m3,
        "fire_absorbed_in_reserve": absorb_fire,
        "twort_storage_hours_add": round(twort_storage_hours_add, 2),
        "twort_storage_adequate_18_24h": twort_storage_hours_add >= 18.0,
        "h_usable_m": h_usable,
        "tank_area_m2": tank_area_m2,
        "tank_geometry": tank_geometry,
        "dead_storage_m3": dead_storage_m3,
        "gross_tank_vol_m3": gross_tank_vol_m3,
        "max_rise_m": max_rise_m,
        "min_drop_m": min_drop_m,
        "eps_swing_m": eps_swing_m,
        "swing_exceeds_usable": swing_exceeds_usable,
        "feasible_init_low": feasible_init_low,
        "feasible_init_high": feasible_init_high,
        "init_level_in_bounds": init_in_bounds,
        "init_level_in_feasible_window": init_in_window,
    }


def colebrook_white_f(reynolds: float, rel_roughness: float) -> float:
    """Solve the implicit Colebrook-White equation iteratively for Darcy friction factor lambda."""
    if not math.isfinite(reynolds) or reynolds <= 0.0:
        raise ValueError(f"Reynolds number must be finite and positive; got {reynolds}")
    if not math.isfinite(rel_roughness) or rel_roughness < 0.0:
        raise ValueError(f"Relative roughness must be finite and non-negative; got {rel_roughness}")
    if reynolds <= 2000.0:
        return 64.0 / reynolds
    f = 0.02
    for _ in range(50):
        rhs = -2.0 * math.log10(rel_roughness / 3.7 + 2.51 / (reynolds * math.sqrt(f)))
        f_new = 1.0 / (rhs * rhs)
        if abs(f_new - f) < 1e-9:
            return f_new
        f = f_new
    return f


def compute_engineering_sizing(cfg: Dict[str, Any], starter_model: Dict[str, Any]) -> Dict[str, Any]:
    """Compute demand rescaling, usable-depth tank sizing, primary feed sizing, and aging check."""
    detect_source_and_primary_feed(cfg, starter_model)
    demo = cfg["demographics"]
    src = cfg["source_and_storage"]
    pipes_cfg = cfg["pipes"]
    crit = cfg["criteria"]
    p1_id = cfg["topology"]["primary_feed_pipe_id"]

    demo_res = resolve_demographic_demands(demo)
    alpha_h = demo_res["alpha_h"]
    alpha_min = demo_res["alpha_min"]
    pattern = [float(x) for x in demo["hourly_pattern_24h"]]

    pat_mean = sum(pattern) / 24.0
    if abs(pat_mean - 1.0) > 1e-4:
        pattern = [round(m / pat_mean, 4) for m in pattern]

    q_avg_lps = demo_res["q_avg_lps"]
    if src.get("spring_inflow_lps") is None or not _is_finite_number(src.get("spring_inflow_lps")):
        raise ValueError(
            "Zero-assumption guard: source_and_storage.spring_inflow_lps must be explicitly provided "
            "(0.0 for intermittent/batch supply or measured yield Q_g > 0; no silent Q_g = Q_avg fallback)."
        )
    q_in_lps = float(src["spring_inflow_lps"])
    if q_in_lps < 0.0:
        raise ValueError(f"source_and_storage.spring_inflow_lps must be >= 0 (got {q_in_lps}).")
    inflow_basis = str(src.get("source_yield_basis") or "").strip()
    if not inflow_basis:
        raise ValueError("Zero-assumption guard: source_and_storage.source_yield_basis provenance string is required.")

    q_h_max_lps = demo_res["q_h_max_lps"]
    q_h_min_lps = demo_res["q_h_min_lps"]

    # Proportional demand rescaling preserving resident & optional floating population spatial allocation
    raw_demands = {jname: float(j["demand"]) for jname, j in starter_model["junctions"].items()}
    raw_sum = sum(raw_demands.values())
    if raw_sum <= 0.0:
        if not demo.get("allow_uniform_demand_fallback", False):
            raise ValueError(
                "Starter network has zero total nodal demand (sum <= 0). Provide spatial demand weights in the "
                "starter .inp or explicitly set demographics.allow_uniform_demand_fallback: true."
            )
        base_weights = {j: 1.0 for j in raw_demands}
        demand_basis = "explicit_uniform_fallback"
    else:
        base_weights = raw_demands
        demand_basis = "proportional_spatial_rescaling"

    rescaled_peak = _allocate_resident_and_floating_peak_demands(demo_res, base_weights, demo)

    rescaled_min = {j: round(q * (q_h_min_lps / q_h_max_lps), 4) for j, q in rescaled_peak.items()}
    rescaled_avg = {j: round(q * (q_avg_lps / q_h_max_lps), 4) for j, q in rescaled_peak.items()}
    avg_res = round(q_avg_lps - sum(rescaled_avg.values()), 4)
    if rescaled_avg and abs(avg_res) > 0:
        max_j = max(rescaled_avg, key=lambda k: rescaled_avg[k])
        rescaled_avg[max_j] = round(rescaled_avg[max_j] + avg_res, 4)

    # Network lengths & uniform linear unit demand
    total_pipe_len_m = sum(float(p["length"]) for p in starter_model["pipes"].values())
    dist_pipe_len_m = sum(float(p["length"]) for pname, p in starter_model["pipes"].items() if pname != p1_id)
    q_l_lps_per_m = q_h_max_lps / max(dist_pipe_len_m, 1e-6)

    # 24-hour cumulative balancing curve, reserves & usable-depth tank sizing via pure core helper
    n_sources = len(starter_model.get("reservoirs", {})) + len(starter_model.get("tanks", {}))
    h_max_m = float(src["tank_h_max_m"])
    h_min_m = float(src["tank_h_min_m"])
    if src.get("tank_init_level_m") is None or not _is_finite_number(src.get("tank_init_level_m")):
        raise ValueError(
            "Zero-assumption guard: source_and_storage.tank_init_level_m must be explicitly provided "
            "within [h_min, h_max] (no silent midpoint assumption)."
        )
    init_level_basis = str(src.get("initial_level_basis") or "").strip()
    if not init_level_basis:
        raise ValueError("Zero-assumption guard: source_and_storage.initial_level_basis provenance string is required.")
    init_level = float(src["tank_init_level_m"])

    tank_geom_cfg = (cfg.get("tank") or {}).get("geometry") or src.get("tank_geometry")
    mb = compute_tank_storage_mass_balance(
        pattern_24h=pattern,
        q_avg_lps=q_avg_lps,
        q_in_lps=q_in_lps,
        h_min_m=h_min_m,
        h_max_m=h_max_m,
        firefighting=src["firefighting"],
        emergency_reserve_hours=float(src["emergency_reserve_hours"]),
        tank_geometry_cfg=tank_geom_cfg,
        n_sources=n_sources,
        tank_init_level_m=init_level,
        allow_zero_area=False,
        population=demo_res["total_population"],
    )
    reservoir_appurtenances = size_reservoir_appurtenances(
        compartment_area_m2=mb["tank_geometry"]["compartment_area_m2"],
        h_max_m=h_max_m,
        q_in_lps=q_in_lps,
        compartments=mb["tank_geometry"]["compartments"],
        q_h_max_lps=q_h_max_lps,
    )
    pattern = mb["pattern_24h_normalized"]
    hourly_balance = mb["hourly_balance"]
    v_bal_m3 = mb["v_bal_m3"]
    v_f_m3 = mb["v_f_m3"]
    v_r_m3 = mb["v_r_m3"]
    v_tot_m3 = mb["v_tot_m3"]
    h_usable_m = mb["h_usable_m"]
    tank_area_m2 = mb["tank_area_m2"]
    tank_geometry = mb["tank_geometry"]
    tank_diam_m = tank_geometry["equivalent_diam_m"]
    dead_storage_m3 = mb["dead_storage_m3"]
    gross_tank_vol_m3 = mb["gross_tank_vol_m3"]
    max_rise_m = mb["max_rise_m"]
    min_drop_m = mb["min_drop_m"]
    eps_swing_m = mb["eps_swing_m"]
    if mb["swing_exceeds_usable"]:
        raise ValueError(
            f"24-hour EPS balancing swing ({eps_swing_m:.3f} m) exceeds usable tank depth "
            f"h_usable = h_max - h_min ({h_usable_m:.3f} m)."
        )

    feasible_init_low = mb["feasible_init_low"]
    feasible_init_high = mb["feasible_init_high"]
    if not mb["init_level_in_bounds"]:
        raise ValueError(
            f"Configured tank_init_level_m ({init_level:.3f} m) must lie within [h_min={h_min_m}, h_max={h_max_m}]."
        )
    if not mb["init_level_in_feasible_window"]:
        raise ValueError(
            f"Configured tank_init_level_m ({init_level:.3f} m) violates 24-hour non-emptying / "
            f"non-overflow bounds [{feasible_init_low:.3f}, {feasible_init_high:.3f}] m "
            f"(h_min={h_min_m}, h_max={h_max_m}, drop={min_drop_m:.3f}, rise={max_rise_m:.3f})."
        )

    # Two-tank supply chain adduction sizing (T_SPRING -> P_ADDUCTION -> T_HEAD) if enabled
    h_tank_top_m = float(src["tank_bottom_elev_m"]) + h_max_m
    two_tank_res: Optional[Dict[str, Any]] = None
    trans_res: Optional[Dict[str, Any]] = None
    tt_cfg_now = src.get("two_tank_supply")
    if isinstance(tt_cfg_now, dict) and bool(tt_cfg_now.get("enabled", False)):
        two_tank_res = size_adduction_pipeline(
            cfg=cfg,
            starter_model=starter_model,
            q_in_lps=q_in_lps,
            h_tank_top_m=h_tank_top_m,
        )
    else:
        gis_now = (cfg.get("topology") or {}).get("gis_synthesis")
        if (
            isinstance(gis_now, dict)
            and isinstance(gis_now.get("sources"), list)
            and gis_now["sources"]
            and isinstance(gis_now.get("tank_site"), dict)
            and bool(src.get("eps_convert_reservoir_to_tank", True))
        ):
            s0 = dict(gis_now["sources"][0])
            t0 = dict(gis_now["tank_site"])
            if _is_finite_number(s0.get("x")) and _is_finite_number(s0.get("y")) and _is_finite_number(t0.get("x")) and _is_finite_number(t0.get("y")):
                m_coords = starter_model.get("coordinates") or {}
                m_verts = starter_model.get("vertices") or {}
                j_coords = {
                    nid: (float(xy[0]), float(xy[1]))
                    for nid, xy in m_coords.items()
                    if nid in (starter_model.get("junctions") or {})
                }
                street_links_m = [
                    {
                        "id": pid,
                        "from_node": p["node1"],
                        "to_node": p["node2"],
                        "vertices": m_verts.get(pid) or [],
                    }
                    for pid, p in (starter_model.get("pipes") or {}).items()
                    if p.get("node1") in j_coords and p.get("node2") in j_coords
                ]
                if t0.get("z_min_m") is None:
                    t0["z_min_m"] = float(src["tank_bottom_elev_m"])
                trans_res = size_source_to_tank_transmission(
                    cfg=cfg,
                    source_info=s0,
                    tank_info=t0,
                    q_in_lps=q_in_lps,
                    street_nodes_xy=j_coords,
                    street_links=street_links_m,
                )

    # Primary feed main sizing (generalized for both Gravity and Pumped transmission)
    p1_len = float(starter_model["pipes"][p1_id]["length"])
    res_id = cfg["topology"]["source_reservoir_id"]
    if two_tank_res is not None:
        h_source_m = float(two_tank_res["spring_head_m"])
    elif src.get("source_head_m") is not None:
        h_source_m = float(src["source_head_m"])
    elif res_id in starter_model.get("reservoirs", {}):
        h_source_m = float(starter_model["reservoirs"][res_id]["head"])
    elif res_id in starter_model.get("tanks", {}):
        tk_s = starter_model["tanks"][res_id]
        h_source_m = float(tk_s["elev"]) + float(tk_s.get("max_level", tk_s.get("init_level", 0.0)))
    else:
        h_source_m = float(src["tank_h_max_head_m"])

    p1_sizing = size_feed_pipe(
        cfg=cfg,
        q_design_lps=q_h_max_lps,
        pipe_length_m=p1_len,
        pipe_id=p1_id,
        source_head_m=h_source_m,
        tank_top_head_m=h_tank_top_m,
    )

    # 6-Step Reservoir Elevation Window & Siting Audit (with provenance-aware sigma_DEM)
    zcfg_sizing = cfg.get("zoning") or {}
    sigma_override = zcfg_sizing.get("dem_vertical_uncertainty_m")
    if sigma_override is None:
        sigma_override = crit.get("dem_vertical_uncertainty_m")
    sigma_dem_m, sigma_dem_basis = resolve_dem_vertical_uncertainty_m(
        data_provenance=cfg.get("data_provenance"),
        explicit_override_m=sigma_override,
    )
    weighted_mean_diam_mm = (
        sum(float(p["length"]) * float(p["diameter"]) for p in starter_model.get("pipes", {}).values())
        / max(total_pipe_len_m, 1e-6)
        if starter_model.get("pipes")
        else 0.0
    )

    junc_elevs = {jid: float(jd["elev"]) for jid, jd in starter_model.get("junctions", {}).items()}
    siting_window = (
        compute_reservoir_siting_window(
            node_elevations=junc_elevs,
            h_min_service_m=float(crit["p_min_m"]),
            h_max_service_m=float(crit["p_max_m"]),
            delta_h_tank_m=h_usable_m,
            delta_hf_max_m=float(p1_sizing.get("dh_p1_rough_m", 0.0)),
            node_coords=starter_model.get("coordinates"),
            current_tank_site={
                "z_min_m": float(src["tank_bottom_elev_m"]),
                "h_min_m": h_min_m,
                "h_max_m": h_max_m,
            },
            dem_vertical_uncertainty_m=sigma_override,
            data_provenance=cfg.get("data_provenance"),
        )
        if junc_elevs
        else None
    )

    return {
        "resident_population": demo_res["resident_population"],
        "floating_population": demo_res["floating_population"],
        "total_population": demo_res["total_population"],
        "resident_per_capita_lpd": demo_res["resident_per_capita_lpd"],
        "floating_per_capita_lpd": demo_res["floating_per_capita_lpd"],
        "floating_same_unit_demand": demo_res["floating_same_unit_demand"],
        "floating_allocation_mode": demo_res["floating_allocation_mode"],
        "q_avg_res_lps": demo_res["q_avg_res_lps"],
        "q_avg_float_lps": demo_res["q_avg_float_lps"],
        "q_avg_lps": round(q_avg_lps, 4),
        "q_in_lps": round(q_in_lps, 4),
        "inflow_basis": inflow_basis,
        "source_yield_basis": inflow_basis,
        "initial_level_basis": init_level_basis,
        "demand_basis": demand_basis,
        "q_h_max_lps": round(q_h_max_lps, 4),
        "q_h_min_lps": round(q_h_min_lps, 4),
        "total_pipe_len_m": round(total_pipe_len_m, 2),
        "dist_pipe_len_m": round(dist_pipe_len_m, 2),
        "weighted_mean_diam_mm": round(weighted_mean_diam_mm, 2),
        "q_l_lps_per_m": round(q_l_lps_per_m, 6),
        "rescaled_peak_lps": rescaled_peak,
        "rescaled_min_lps": rescaled_min,
        "rescaled_avg_lps": rescaled_avg,
        "pattern_24h_normalized": pattern,
        "v_bal_m3": round(v_bal_m3, 2),
        "v_f_m3": round(v_f_m3, 2),
        "v_r_m3": round(v_r_m3, 2),
        "v_tot_m3": round(v_tot_m3, 2),
        "dead_storage_m3": round(dead_storage_m3, 2),
        "gross_tank_vol_m3": round(gross_tank_vol_m3, 2),
        "tank_h_usable_m": round(h_usable_m, 3),
        "tank_eps_swing_m": round(eps_swing_m, 3),
        "tank_area_m2": round(tank_area_m2, 2),
        "tank_diam_m": round(tank_diam_m, 2),
        "tank_geometry": tank_geometry,
        "reservoir_appurtenances": reservoir_appurtenances,
        "twort_storage_hours_add": mb["twort_storage_hours_add"],
        "twort_storage_adequate_18_24h": mb["twort_storage_adequate_18_24h"],
        "tank_h_min_m": h_min_m,
        "tank_h_max_m": h_max_m,
        "tank_init_level_m": round(init_level, 3),
        "dem_vertical_uncertainty_m": round(sigma_dem_m, 3),
        "dem_uncertainty_basis": sigma_dem_basis,
        "hourly_balance": hourly_balance,
        "p1_sizing": p1_sizing,
        "source_to_tank_transmission": trans_res,
        "two_tank_supply": two_tank_res,
        "reservoir_siting_window": siting_window,
    }


def compute_tank_geometry(
    tank_area_m2: float,
    tank_geometry_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute structural tank plan dimensions from required usable-depth plan area A = V_tot / (h_max - h_min).

    Supports:
      - shape='circular' (default): equivalent single-tank diameter D_tank and per-compartment diameter.
      - shape='rectangular': width l and length L across n >= 1 compartments, using
        L / l = 2n / (n + 1) when aspect_ratio_mode='optimal_wall' (safely yielding L/l = 1.0 for n = 1)
        or explicit length_to_width_ratio > 0 when aspect_ratio_mode='explicit'.
    """
    if not _is_finite_number(tank_area_m2) or float(tank_area_m2) <= 0.0:
        raise ValueError(f"tank_area_m2 must be finite and > 0 (got {tank_area_m2!r}).")

    area = float(tank_area_m2)
    gcfg = tank_geometry_cfg if isinstance(tank_geometry_cfg, dict) else {}
    shape = str(gcfg.get("shape") or "circular").strip().lower()
    if shape not in VALID_TANK_SHAPES:
        raise ValueError(f"tank.geometry.shape must be one of {sorted(VALID_TANK_SHAPES)} (got {shape!r}).")

    raw_n = gcfg.get("compartments", 1)
    if isinstance(raw_n, bool) or not _is_finite_number(raw_n) or float(raw_n) < 1 or float(raw_n) != int(float(raw_n)):
        raise ValueError(f"tank.geometry.compartments must be an integer >= 1 (got {raw_n!r}).")
    n = int(float(raw_n))

    d_eq = math.sqrt(4.0 * area / math.pi)
    comp_area = area / float(n)

    if shape == "circular":
        d_comp = math.sqrt(4.0 * comp_area / math.pi)
        return {
            "shape": "circular",
            "compartments": n,
            "aspect_ratio_mode": "circular",
            "total_area_m2": round(area, 2),
            "compartment_area_m2": round(comp_area, 2),
            "equivalent_diam_m": round(d_eq, 3),
            "compartment_diam_m": round(d_comp, 3),
            "width_l_m": None,
            "length_L_m": None,
            "compartment_length_m": None,
            "length_to_width_ratio": None,
        }

    ar_mode = str(gcfg.get("aspect_ratio_mode") or "optimal_wall").strip().lower()
    if ar_mode not in VALID_ASPECT_RATIO_MODES:
        raise ValueError(
            f"tank.geometry.aspect_ratio_mode must be one of {sorted(VALID_ASPECT_RATIO_MODES)} (got {ar_mode!r})."
        )

    if ar_mode == "optimal_wall":
        # Safe for all integers n >= 1 (for n=1 -> ratio = 2/2 = 1.0, square plan; for n=2 -> 4/3)
        ratio = (2.0 * float(n)) / (float(n) + 1.0)
    else:
        raw_ratio = gcfg.get("length_to_width_ratio")
        if not _is_finite_number(raw_ratio) or float(raw_ratio) <= 0.0:
            raise ValueError(
                f"tank.geometry.length_to_width_ratio must be finite and > 0 when aspect_ratio_mode='explicit' (got {raw_ratio!r})."
            )
        ratio = float(raw_ratio)

    width_l = math.sqrt(area / ratio)
    length_L = ratio * width_l
    comp_length = length_L / float(n)
    return {
        "shape": "rectangular",
        "compartments": n,
        "aspect_ratio_mode": ar_mode,
        "total_area_m2": round(area, 2),
        "compartment_area_m2": round(comp_area, 2),
        "equivalent_diam_m": round(d_eq, 3),
        "compartment_diam_m": None,
        "width_l_m": round(width_l, 3),
        "length_L_m": round(length_L, 3),
        "compartment_length_m": round(comp_length, 3),
        "length_to_width_ratio": round(ratio, 4),
    }


def _compute_clean_friction_loss_m(
    q_m3s: float,
    diam_m: float,
    length_m: float,
    headloss_formula: str,
    roughness: float,
    temp_c: float = 20.0,
) -> float:
    """Compute clean-pipe friction head loss (m) matching configured H-W, D-W, or C-M head-loss formula."""
    if q_m3s <= 0.0 or length_m <= 0.0:
        return 0.0
    v = q_m3s / (math.pi * diam_m * diam_m / 4.0)
    hl = headloss_formula.upper()
    if hl == "H-W":
        # Hazen-Williams SI: dh = 10.67 * L * Q^1.852 / (C^1.852 * D^4.8704)
        return 10.67 * length_m * (q_m3s ** 1.852) / ((roughness ** 1.852) * (diam_m ** 4.8704))
    if hl == "D-W":
        nu_m2s = water_kinematic_viscosity_m2s(temp_c)
        re = v * diam_m / nu_m2s
        rel_eps = (roughness / 1000.0) / diam_m
        lam = colebrook_white_f(re, rel_eps)
        return lam * (length_m / diam_m) * (v ** 2) / (2.0 * 9.81)
    if hl == "C-M":
        # Chezy-Manning / Gauckler-Strickler SI: dh = L * (v * n)^2 / R^(4/3), R = D / 4
        r_h = diam_m / 4.0
        return length_m * ((v * roughness) ** 2) / (r_h ** (4.0 / 3.0))
    raise ValueError(f"Unsupported headloss_formula '{headloss_formula}'.")


def analyze_pipe_catalog_multi_constraint(
    cfg: Dict[str, Any],
    q_peak_lps: float,
    pipe_length_m: float,
    pipe_id: str = "P1",
    q_min_lps: Optional[float] = None,
    static_max_pressure_m: Optional[float] = None,
    available_headloss_m: Optional[float] = None,
    upstream_head_m: Optional[float] = None,
    downstream_elev_m: Optional[float] = None,
    minor_loss_k: Optional[float] = None,
    strict_self_cleansing: bool = False,
) -> Dict[str, Any]:
    """Evaluate every commercial pipe in material_table simultaneously across 5 coupled engineering constraints.

    Constraints evaluated per candidate (DN, De, s, Di, roughness, PN_bar):
      1. Peak velocity cap        : v_peak <= v_max (plus design_velocity_mps preference)
      2. Nighttime self-cleansing : v_min >= u_sc at Q_h,min (reported per reach; advisory unless strict_self_cleansing=True)
      3. Residual pressure window : P_min <= P_j <= P_max (when upstream_head_m & downstream_elev_m are supplied)
      4. Nominal pressure class   : PN_bar * 10.197 >= P_static,max (when pn_bar is provided in catalog & P_static,max is known)
      5. End-of-life aged roughness head-loss check (Colebrook-White eps_aged against available_headloss_m / P_min)

    If no candidate passes all hard constraints, explicitly identifies physical bottlenecks:
      'velocity_cap', 'pressure_class_pn', 'headloss_envelope', 'catalog_ceiling', or 'self_cleansing'.
    """
    pipes_cfg = cfg["pipes"]
    crit = cfg["criteria"]
    demo = cfg.get("demographics", {})
    src = cfg.get("source_and_storage", {})

    if not _is_finite_number(q_peak_lps) or float(q_peak_lps) < 0.0:
        raise ValueError(f"q_peak_lps must be finite and >= 0 (got {q_peak_lps!r}).")
    if not _is_finite_number(pipe_length_m) or float(pipe_length_m) <= 0.0:
        raise ValueError(f"pipe_length_m must be finite and > 0 (got {pipe_length_m!r}).")

    v_design = float(pipes_cfg["design_velocity_mps"])
    v_max_lim = float(crit["v_max_mps"])
    u_sc_lim = float(crit["u_sc_mps"])
    p_min_lim = float(crit["p_min_m"])
    p_max_lim = float(crit["p_max_m"])
    sizing_basis = str(pipes_cfg.get("sizing_basis", "internal_bore"))
    overflow_policy = str(pipes_cfg.get("catalog_overflow_policy", "error"))
    hl_formula = str(pipes_cfg.get("headloss_formula", "H-W")).upper()
    default_clean_rough = float(pipes_cfg["remediated_roughness"])
    eps_mm = float(pipes_cfg["aging_roughness_mm"])
    k_minor = float(minor_loss_k if minor_loss_k is not None else pipes_cfg.get("minor_loss_k", src.get("minor_loss_k", 0.0)))

    q_pk = float(q_peak_lps)
    if q_min_lps is not None:
        q_mn = max(float(q_min_lps), 0.0)
    else:
        a_h = float(demo.get("peak_hourly_factor", 1.5))
        a_min = float(demo.get("min_hourly_factor", 0.5))
        q_mn = q_pk * (a_min / a_h) if a_h > 0.0 else 0.0

    q_pk_m3s = q_pk / 1000.0
    q_mn_m3s = q_mn / 1000.0
    p_len = float(pipe_length_m)
    d_calc_mm = math.sqrt(4.0 * q_pk_m3s / (math.pi * v_design)) * 1000.0 if q_pk_m3s > 0.0 else 0.0

    mat_table = validate_pipe_catalog(pipes_cfg["material_table"])
    basis_key = "di_mm" if sizing_basis == "internal_bore" else "dn"
    nu_m2s = 1.004e-6

    evaluations: List[Dict[str, Any]] = []
    for row in mat_table:
        dn_f = float(row["dn"])
        de_f = float(row["de_mm"])
        s_f = float(row["s_mm"])
        di_f = float(row["di_mm"])
        di_m = di_f / 1000.0
        pn_bar = row.get("pn_bar")
        pipe_rough = float(row["roughness"]) if row.get("roughness") is not None else default_clean_rough

        area_di = math.pi * (di_m ** 2) / 4.0
        area_dn = math.pi * ((dn_f / 1000.0) ** 2) / 4.0
        v_di_pk = (q_pk_m3s / area_di) if q_pk_m3s > 0.0 else 0.0
        v_dn_pk = (q_pk_m3s / area_dn) if q_pk_m3s > 0.0 else 0.0
        v_gov_pk = v_di_pk if sizing_basis == "internal_bore" else v_dn_pk
        v_di_min = (q_mn_m3s / area_di) if q_mn_m3s > 0.0 else 0.0

        # 1. Peak velocity cap & design-velocity bore check
        vel_cap_pass = v_gov_pk <= v_max_lim + 1e-9
        design_vel_pass = row[basis_key] >= d_calc_mm - 1e-9

        # 2. Nighttime / low-flow self-cleansing check
        self_clean_pass = (v_di_min >= u_sc_lim - 1e-9) or (q_mn_m3s == 0.0)

        # 5. Clean + minor + end-of-life aged roughness head loss
        dh_clean = _compute_clean_friction_loss_m(q_pk_m3s, di_m, p_len, hl_formula, pipe_rough)
        dh_minor = k_minor * (v_di_pk ** 2) / (2.0 * 9.81)
        if q_pk_m3s > 0.0:
            re_di = v_di_pk * di_m / nu_m2s
            lam_aged = colebrook_white_f(re_di, eps_mm / di_f)
            j_aged = lam_aged * (v_di_pk ** 2) / (2.0 * 9.81 * di_m)
            dh_aged = j_aged * p_len
        else:
            re_di, lam_aged, j_aged, dh_aged = 0.0, 0.0, 0.0, 0.0

        # 3. Residual pressure & aged head-loss envelope check
        headloss_env_pass = True
        residual_p_aged: Optional[float] = None
        residual_p_envelope_pass: Optional[bool] = None
        overpressure_prv_required = False
        effective_static_p = static_max_pressure_m
        if effective_static_p is None and upstream_head_m is not None and downstream_elev_m is not None:
            effective_static_p = max(0.0, float(upstream_head_m) - float(downstream_elev_m))
        if available_headloss_m is not None:
            headloss_env_pass = (dh_aged + dh_minor) <= float(available_headloss_m) + 1e-6
        if upstream_head_m is not None and downstream_elev_m is not None:
            residual_p_aged = float(upstream_head_m) - (dh_aged + dh_minor) - float(downstream_elev_m)
            overpressure_prv_required = residual_p_aged > p_max_lim + 1e-6
            residual_p_envelope_pass = (p_min_lim - 1e-6 <= residual_p_aged <= p_max_lim + 1e-6)
            if residual_p_aged < p_min_lim - 1e-6:
                headloss_env_pass = False

        # 4. Nominal pressure class PN check (PN_bar * 10.197 >= P_static,max)
        pn_rating_m: Optional[float] = round(float(pn_bar) * PN_BAR_TO_METERS, 3) if pn_bar is not None else None
        if pn_bar is not None and effective_static_p is not None:
            pn_pass = pn_rating_m >= float(effective_static_p) - 1e-6
            pn_status = "PASS" if pn_pass else "FAIL"
        elif pn_bar is None:
            pn_pass = True
            pn_status = "not_specified"
        else:
            pn_pass = True
            pn_status = "no_static_pressure_given"

        hard_pass = vel_cap_pass and design_vel_pass and pn_pass and headloss_env_pass and (self_clean_pass if strict_self_cleansing else True)
        evaluations.append({
            "dn": dn_f,
            "de_mm": de_f,
            "s_mm": s_f,
            "di_mm": round(di_f, 2),
            "material": row["material"],
            "pn_bar": pn_bar,
            "pn_rating_m": pn_rating_m,
            "roughness": pipe_rough,
            "v_nom_mps": round(v_dn_pk, 4),
            "v_di_mps": round(v_di_pk, 4),
            "v_min_mps": round(v_di_min, 4),
            "dh_clean_m": round(dh_clean, 3),
            "dh_minor_m": round(dh_minor, 3),
            "reynolds_di": round(re_di, 0),
            "lambda_rough": round(lam_aged, 5),
            "j_rough_m_per_m": round(j_aged, 5),
            "dh_p1_rough_m": round(dh_aged, 3),
            "residual_p_aged_m": round(residual_p_aged, 3) if residual_p_aged is not None else None,
            "residual_p_envelope_pass": residual_p_envelope_pass,
            "overpressure_prv_required": overpressure_prv_required,
            "velocity_cap_pass": vel_cap_pass,
            "design_velocity_pass": design_vel_pass,
            "self_cleansing_pass": self_clean_pass,
            "headloss_envelope_pass": headloss_env_pass,
            "pn_class_pass": pn_pass,
            "pn_status": pn_status,
            "all_hard_pass": hard_pass,
        })

    feasible_cands = [e for e in evaluations if e["all_hard_pass"]]
    bottlenecks: List[str] = []
    if feasible_cands:
        # Prefer smallest commercial pipe that also satisfies nighttime self-cleansing (if any does)
        sc_feasible = [e for e in feasible_cands if e["self_cleansing_pass"]]
        selected = sc_feasible[0] if sc_feasible else feasible_cands[0]
        feasible = True
        overflow_msg = ""
    else:
        feasible = False
        if not any(e["design_velocity_pass"] for e in evaluations):
            bottlenecks.append("catalog_ceiling")
        if not any(e["velocity_cap_pass"] for e in evaluations):
            bottlenecks.append("velocity_cap")
        if not any(e["pn_class_pass"] for e in evaluations):
            bottlenecks.append("pressure_class_pn")
        if not any(e["headloss_envelope_pass"] for e in evaluations):
            bottlenecks.append("headloss_envelope")
        if strict_self_cleansing and not any(e["self_cleansing_pass"] for e in evaluations):
            bottlenecks.append("self_cleansing")
        if not bottlenecks:
            # Coupled infeasibility (e.g., pipes passing PN fail velocity/headloss, and vice versa)
            if not any(e["velocity_cap_pass"] and e["pn_class_pass"] for e in evaluations):
                bottlenecks.append("pressure_class_pn")
            if not any(e["velocity_cap_pass"] and e["headloss_envelope_pass"] for e in evaluations):
                bottlenecks.append("headloss_envelope")
            if not bottlenecks:
                bottlenecks.append("catalog_ceiling")

        # Fallback candidate if policy == "warn": largest catalog entry (or largest PN-passing entry)
        pn_ok_list = [e for e in evaluations if e["pn_class_pass"]]
        selected = pn_ok_list[-1] if pn_ok_list else evaluations[-1]
        overflow_msg = (
            f"Pipe catalog overflow / multi-constraint infeasibility on '{pipe_id}' "
            f"(Q_peak={q_pk:.3f} L/s, D_calc={d_calc_mm:.2f} mm, basis='{sizing_basis}'): "
            f"bottleneck(s)={bottlenecks}; largest catalog pipe DN{evaluations[-1]['dn']:g} "
            f"(Di={evaluations[-1]['di_mm']:.2f} mm, PN={evaluations[-1]['pn_bar']}) could not satisfy all coupled constraints."
        )
        if overflow_policy == "error":
            raise ValueError(overflow_msg)

    return {
        "pipe_id": pipe_id,
        "feasible": feasible,
        "bottlenecks": bottlenecks,
        "overflow_msg": overflow_msg,
        "d_calc_mm": round(d_calc_mm, 2),
        "sizing_basis": sizing_basis,
        "catalog_overflow_policy": overflow_policy,
        "selected": selected,
        "self_cleansing_pass": selected["self_cleansing_pass"],
        "flushing_advisory": not selected["self_cleansing_pass"],
        "candidate_evaluations": evaluations,
    }


def size_feed_pipe(
    cfg: Dict[str, Any],
    q_design_lps: float,
    pipe_length_m: float,
    pipe_id: str = "P1",
    source_head_m: Optional[float] = None,
    tank_top_head_m: Optional[float] = None,
    static_max_pressure_m: Optional[float] = None,
) -> Dict[str, Any]:
    """Size a primary feed / transmission main for Gravity (H_source > H_tank_top) or Pumped (H_source <= H_tank_top) mode using multi-constraint catalog analysis."""
    src = cfg["source_and_storage"]
    pipes_cfg = cfg["pipes"]

    if not _is_finite_number(q_design_lps) or float(q_design_lps) <= 0.0:
        raise ValueError(f"q_design_lps must be finite and > 0 (got {q_design_lps!r}).")
    if not _is_finite_number(pipe_length_m) or float(pipe_length_m) <= 0.0:
        raise ValueError(f"pipe_length_m must be finite and > 0 (got {pipe_length_m!r}).")

    h_tank_top = (
        float(tank_top_head_m)
        if tank_top_head_m is not None
        else float(src["tank_bottom_elev_m"]) + float(src["tank_h_max_m"])
    )
    if source_head_m is not None:
        h_source = float(source_head_m)
    elif src.get("source_head_m") is not None:
        h_source = float(src["source_head_m"])
    else:
        h_source = float(src["tank_h_max_head_m"])

    k_minor = float(pipes_cfg.get("minor_loss_k", src.get("minor_loss_k", 0.0)))
    if not math.isfinite(k_minor) or k_minor < 0.0:
        raise ValueError(f"minor_loss_k must be finite and >= 0 (got {k_minor!r}).")

    pump_eff = float(src.get("pump_efficiency", pipes_cfg.get("pump_efficiency", 0.75)))
    if not math.isfinite(pump_eff) or not (0.0 < pump_eff <= 1.0):
        raise ValueError(f"pump_efficiency must be finite and in (0, 1] (got {pump_eff!r}).")

    hl_formula = str(pipes_cfg.get("headloss_formula", "H-W")).upper()
    eps_mm = float(pipes_cfg["aging_roughness_mm"])
    q_m3s = float(q_design_lps) / 1000.0
    p_len = float(pipe_length_m)

    # Evaluate multi-constraint commercial catalog (peak velocity, nighttime self-cleansing, PN rating, aged headloss)
    grav_avail_m = (h_source - h_tank_top) if h_source > h_tank_top else None
    mc = analyze_pipe_catalog_multi_constraint(
        cfg=cfg,
        q_peak_lps=q_design_lps,
        pipe_length_m=p_len,
        pipe_id=pipe_id,
        static_max_pressure_m=static_max_pressure_m,
        available_headloss_m=grav_avail_m,
        minor_loss_k=k_minor,
    )
    sel = mc["selected"]
    dn_sel = float(sel["dn"])
    de_sel = float(sel["de_mm"])
    s_sel = float(sel["s_mm"])
    di_sel = float(sel["di_mm"])
    v_nom_mps = float(sel["v_nom_mps"])
    v_di_mps = float(sel["v_di_mps"])
    dh_clean_m = float(sel["dh_clean_m"])
    dh_minor_m = float(sel["dh_minor_m"])
    re_di = float(sel["reynolds_di"])
    lam_rough = float(sel["lambda_rough"])
    j_rough = float(sel["j_rough_m_per_m"])
    dh_rough_m = float(sel["dh_p1_rough_m"])

    # Gravity vs. Pumped determination based strictly on H_source vs H_tank_top = z_min + h_max
    if h_source > h_tank_top:
        transmission_mode = "gravity"
        pump_required = False
        delta_h_avail = h_source - h_tank_top
        static_lift_m = 0.0
        pump_head_m = 0.0
        pump_head_aged_m = 0.0
        pump_hyd_kw = 0.0
        pump_shaft_kw = 0.0
        pump_hyd_aged_kw = 0.0
        pump_shaft_aged_kw = 0.0
        grav_margin_clean = delta_h_avail - (dh_clean_m + dh_minor_m)
        grav_margin_aged = delta_h_avail - (dh_rough_m + dh_minor_m)
    else:
        transmission_mode = "pumped"
        pump_required = True
        delta_h_avail = h_source - h_tank_top
        static_lift_m = h_tank_top - h_source
        pump_head_m = static_lift_m + dh_clean_m + dh_minor_m
        pump_head_aged_m = static_lift_m + dh_rough_m + dh_minor_m
        rho_g = 1000.0 * 9.81
        pump_hyd_kw = (rho_g * q_m3s * pump_head_m) / 1000.0
        pump_shaft_kw = pump_hyd_kw / pump_eff
        pump_hyd_aged_kw = (rho_g * q_m3s * pump_head_aged_m) / 1000.0
        pump_shaft_aged_kw = pump_hyd_aged_kw / pump_eff
        grav_margin_clean = None
        grav_margin_aged = None

    return {
        "pipe_id": pipe_id,
        "transmission_mode": transmission_mode,
        "pump_required": pump_required,
        "source_head_m": round(h_source, 3),
        "tank_top_head_m": round(h_tank_top, 3),
        "delta_h_avail_m": round(delta_h_avail, 3),
        "static_lift_m": round(static_lift_m, 3),
        "sizing_basis": mc["sizing_basis"],
        "catalog_overflow_policy": mc["catalog_overflow_policy"],
        "catalog_overflow": not mc["feasible"],
        "catalog_overflow_msg": mc["overflow_msg"],
        "bottlenecks": mc["bottlenecks"],
        "d_calc_mm": mc["d_calc_mm"],
        "dn_mm": dn_sel,
        "de_mm": de_sel,
        "s_mm": s_sel,
        "di_mm": round(di_sel, 2),
        "material": sel["material"],
        "pn_bar": sel["pn_bar"],
        "pn_status": sel["pn_status"],
        "v_nom_mps": round(v_nom_mps, 4),
        "v_di_mps": round(v_di_mps, 4),
        "v_min_mps": round(float(sel["v_min_mps"]), 4),
        "self_cleansing_pass": mc["self_cleansing_pass"],
        "flushing_advisory": mc["flushing_advisory"],
        "headloss_formula": hl_formula,
        "minor_loss_k": round(k_minor, 4),
        "dh_clean_m": round(dh_clean_m, 3),
        "dh_minor_m": round(dh_minor_m, 3),
        "aging_eps_mm": eps_mm,
        "reynolds_di": round(re_di, 0),
        "lambda_rough": round(lam_rough, 5),
        "j_rough_m_per_m": round(j_rough, 5),
        "p1_length_m": round(p_len, 2),
        "dh_p1_rough_m": round(dh_rough_m, 3),
        "gravity_head_margin_clean_m": round(grav_margin_clean, 3) if grav_margin_clean is not None else None,
        "gravity_head_margin_aged_m": round(grav_margin_aged, 3) if grav_margin_aged is not None else None,
        "pump_efficiency": round(pump_eff, 4),
        "pump_head_m": round(pump_head_m, 3),
        "pump_head_aged_m": round(pump_head_aged_m, 3),
        "pump_hyd_power_kw": round(pump_hyd_kw, 3),
        "pump_power_kw": round(pump_shaft_kw, 3),
        "pump_hyd_power_aged_kw": round(pump_hyd_aged_kw, 3),
        "pump_power_aged_kw": round(pump_shaft_aged_kw, 3),
    }


def size_adduction_pipeline(
    cfg: Dict[str, Any],
    starter_model: Optional[Dict[str, Any]],
    q_in_lps: float,
    h_tank_top_m: Optional[float] = None,
) -> Dict[str, Any]:
    """Size and verify the upstream Spring Tank -> Adduction Pipeline -> Municipal Head Tank supply chain.

    Zero-assumption physics:
      - Sizes P_ADDUCTION from pipes.material_table for continuous spring yield Q_g at target velocity
        (typically 0.8-1.2 m/s), respecting sizing_basis ('internal_bore' vs 'nominal_bore') and v_max.
      - Computes clean friction loss (Hazen-Williams / Darcy-Weisbach), minor loss K*v^2/(2g),
        and end-of-life Colebrook-White rough-pipe aged friction loss (eps = aging_roughness_mm).
      - Explicitly verifies gravity adduction feasibility:
            H_spring - dh_f,add - dh_m,add >= H_head,max
        If unsatisfied, flags transmission_mode='pumped' and computes exact pump TDH and shaft power.
    """
    src = cfg["source_and_storage"]
    pipes_cfg = cfg["pipes"]
    crit = cfg.get("criteria") or {}
    topo = cfg.get("topology") or {}
    gis = topo.get("gis_synthesis") or {}
    tt = src.get("two_tank_supply") or {}

    if not bool(tt.get("enabled", False)):
        return {"enabled": False}

    spring_id = str(tt.get("spring_tank_id") or "T_SPRING").strip()
    head_id = str(tt.get("head_tank_id") or topo.get("tank_id") or "T_HEAD").strip()
    pipe_id = str(tt.get("adduction_pipe_id") or "P_ADDUCTION").strip()

    if not _is_finite_number(tt.get("spring_x")) or not _is_finite_number(tt.get("spring_y")):
        raise ValueError("two_tank_supply.spring_x and spring_y must be finite projected coordinates.")
    if not _is_finite_number(tt.get("spring_elev_m")):
        raise ValueError("two_tank_supply.spring_elev_m must be finite (supplied explicitly or sampled from DEM).")

    sx, sy = float(tt["spring_x"]), float(tt["spring_y"])
    z_spring = float(tt["spring_elev_m"])
    h_spring_depth = float(tt.get("spring_water_depth_m", 1.5))
    if h_spring_depth < 0.0:
        raise ValueError(f"two_tank_supply.spring_water_depth_m must be >= 0 (got {h_spring_depth}).")
    h_spring = z_spring + h_spring_depth

    # Resolve Head Tank coordinates & top water elevation
    tk_site = gis.get("tank_site") if isinstance(gis.get("tank_site"), dict) else {}
    res_id = topo.get("source_reservoir_id")
    if _is_finite_number(tk_site.get("x")) and _is_finite_number(tk_site.get("y")):
        hx, hy = float(tk_site["x"]), float(tk_site["y"])
    elif starter_model and res_id and res_id in (starter_model.get("coordinates") or {}):
        hx, hy = starter_model["coordinates"][res_id]
        hx, hy = float(hx), float(hy)
    else:
        hx, hy = sx, sy

    z_head_min = float(src["tank_bottom_elev_m"])
    h_head_max = float(h_tank_top_m) if h_tank_top_m is not None else (z_head_min + float(src["tank_h_max_m"]))

    # Compute 3D terrain-following length along adduction alignment
    raw_verts = tt.get("adduction_vertices") or []
    verts_xy: List[Tuple[float, float]] = [
        (float(pt[0]), float(pt[1])) for pt in raw_verts if isinstance(pt, (list, tuple)) and len(pt) >= 2
    ]
    raw_prof = tt.get("adduction_profile_xyz") or []
    if tt.get("adduction_length_m") is not None and _is_finite_number(tt.get("adduction_length_m")):
        l_add_m = float(tt["adduction_length_m"])
        pts_2d = [(sx, sy)] + verts_xy + [(hx, hy)]
        plan_l_m = sum(math.hypot(pts_2d[i + 1][0] - pts_2d[i][0], pts_2d[i + 1][1] - pts_2d[i][1]) for i in range(len(pts_2d) - 1))
    elif isinstance(raw_prof, list) and len(raw_prof) >= 2:
        plan_l_m = 0.0
        l_add_m = 0.0
        for i in range(len(raw_prof) - 1):
            p0, p1 = raw_prof[i], raw_prof[i + 1]
            d2 = math.hypot(float(p1[0]) - float(p0[0]), float(p1[1]) - float(p0[1]))
            dz_seg = float(p1[2]) - float(p0[2])
            plan_l_m += d2
            l_add_m += math.hypot(d2, dz_seg)
    else:
        pts_2d = [(sx, sy)] + verts_xy + [(hx, hy)]
        plan_l_m = sum(math.hypot(pts_2d[i + 1][0] - pts_2d[i][0], pts_2d[i + 1][1] - pts_2d[i][1]) for i in range(len(pts_2d) - 1))
        l_add_m = math.hypot(plan_l_m, z_spring - z_head_min)

    if l_add_m <= 0.0:
        raise ValueError(
            f"Two-tank adduction pipeline '{pipe_id}' has zero length: Spring Tank '{spring_id}' "
            f"({sx:.2f}, {sy:.2f}) must be spatially distinct from Head Tank '{head_id}' ({hx:.2f}, {hy:.2f})."
        )

    v_target = float(tt.get("adduction_target_velocity_mps", 1.0))
    if v_target <= 0.0:
        raise ValueError(f"adduction_target_velocity_mps must be > 0 (got {v_target}).")
    k_minor = float(tt.get("adduction_minor_loss_k", 2.0))
    if k_minor < 0.0:
        raise ValueError(f"adduction_minor_loss_k must be >= 0 (got {k_minor}).")

    hl_formula = str(pipes_cfg.get("headloss_formula", "H-W")).upper()
    rough_add = float(tt["adduction_roughness"]) if _is_finite_number(tt.get("adduction_roughness")) else float(pipes_cfg["remediated_roughness"])
    eps_mm = float(pipes_cfg["aging_roughness_mm"])
    sizing_basis = str(pipes_cfg.get("sizing_basis", "internal_bore"))
    v_max_lim = float(crit.get("v_max_mps", 2.5))
    u_sc_lim = float(crit.get("u_sc_mps", 0.23))
    pump_eff = float(src.get("pump_efficiency", 0.75))

    mat_table = validate_pipe_catalog(pipes_cfg["material_table"])
    q_add = max(float(q_in_lps), 0.0)
    q_m3s = q_add / 1000.0
    d_calc_mm = math.sqrt(4.0 * q_m3s / (math.pi * v_target)) * 1000.0 if q_m3s > 0.0 else float(mat_table[0]["dn"])

    # Pick smallest catalog pipe whose basis diameter >= d_calc_mm (and v_di <= v_max_lim)
    sel_row = None
    for row in mat_table:
        basis_d = float(row["di_mm"]) if sizing_basis == "internal_bore" else float(row["dn"])
        di_m_c = float(row["di_mm"]) / 1000.0
        v_c = q_m3s / (math.pi * di_m_c * di_m_c / 4.0) if q_m3s > 0.0 else 0.0
        if basis_d >= d_calc_mm - 1e-6 and v_c <= v_max_lim + 1e-6:
            sel_row = row
            break
    if sel_row is None:
        sel_row = mat_table[-1]

    dn_sel = float(sel_row["dn"])
    de_sel = float(sel_row["de_mm"])
    s_sel = float(sel_row["s_mm"])
    di_sel = float(sel_row["di_mm"])
    di_m = di_sel / 1000.0
    dn_m = dn_sel / 1000.0

    v_di_mps = q_m3s / (math.pi * di_m * di_m / 4.0) if q_m3s > 0.0 else 0.0
    v_nom_mps = q_m3s / (math.pi * dn_m * dn_m / 4.0) if q_m3s > 0.0 else 0.0

    dh_clean_m = _compute_clean_friction_loss_m(q_m3s, di_m, l_add_m, hl_formula, rough_add)
    dh_minor_m = k_minor * (v_di_mps ** 2) / (2.0 * 9.81) if v_di_mps > 0.0 else 0.0

    if q_m3s > 0.0:
        nu_m2s = 1.004e-6
        re_di = v_di_mps * di_m / nu_m2s
        rel_eps = (eps_mm / 1000.0) / di_m
        lam_rough = colebrook_white_f(re_di, rel_eps)
        j_rough = lam_rough * (v_di_mps ** 2) / (2.0 * 9.81 * di_m)
        dh_aged_m = j_rough * l_add_m
    else:
        re_di = 0.0
        lam_rough = 0.0
        j_rough = 0.0
        dh_aged_m = 0.0

    j_clean_m_per_km = (dh_clean_m / l_add_m) * 1000.0 if l_add_m > 0.0 else 0.0
    j_aged_m_per_km = j_rough * 1000.0

    delta_h_avail = h_spring - h_head_max
    margin_clean = delta_h_avail - (dh_clean_m + dh_minor_m)
    margin_aged = delta_h_avail - (dh_aged_m + dh_minor_m)
    gravity_clean_ok = margin_clean >= 0.0
    gravity_aged_ok = margin_aged >= 0.0

    if gravity_clean_ok:
        transmission_mode = "gravity"
        pump_required = False
        static_lift_m = 0.0
        pump_head_m = 0.0
        pump_head_aged_m = max(0.0, -margin_aged)
        pump_hyd_kw = 0.0
        pump_shaft_kw = 0.0
        pump_shaft_aged_kw = ((1000.0 * 9.81 * q_m3s * pump_head_aged_m) / 1000.0 / pump_eff) if pump_head_aged_m > 0.0 else 0.0
        inlet_fcv_dissipation_m = margin_clean
    else:
        transmission_mode = "pumped"
        pump_required = True
        static_lift_m = max(0.0, h_head_max - h_spring)
        pump_head_m = max(0.0, -margin_clean)
        pump_head_aged_m = max(0.0, -margin_aged)
        rho_g = 1000.0 * 9.81
        pump_hyd_kw = (rho_g * q_m3s * pump_head_m) / 1000.0
        pump_shaft_kw = pump_hyd_kw / pump_eff
        pump_shaft_aged_kw = ((rho_g * q_m3s * pump_head_aged_m) / 1000.0) / pump_eff
        inlet_fcv_dissipation_m = 0.0

    return {
        "enabled": True,
        "spring_tank_id": spring_id,
        "head_tank_id": head_id,
        "adduction_pipe_id": pipe_id,
        "spring_x": round(sx, 3),
        "spring_y": round(sy, 3),
        "spring_elev_m": round(z_spring, 3),
        "spring_water_depth_m": round(h_spring_depth, 3),
        "spring_head_m": round(h_spring, 3),
        "head_x": round(hx, 3),
        "head_y": round(hy, 3),
        "head_z_min_m": round(z_head_min, 3),
        "head_top_head_m": round(h_head_max, 3),
        "q_adduction_lps": round(q_add, 4),
        "adduction_plan_length_m": round(plan_l_m, 2),
        "adduction_length_m": round(l_add_m, 2),
        "adduction_vertices": [[round(px, 3), round(py, 3)] for px, py in verts_xy],
        "adduction_target_velocity_mps": round(v_target, 3),
        "d_calc_mm": round(d_calc_mm, 2),
        "dn_mm": dn_sel,
        "de_mm": de_sel,
        "s_mm": s_sel,
        "di_mm": round(di_sel, 2),
        "material": sel_row["material"],
        "pn_bar": sel_row.get("pn_bar"),
        "headloss_formula": hl_formula,
        "roughness": round(rough_add, 3),
        "minor_loss_k": round(k_minor, 3),
        "v_di_mps": round(v_di_mps, 4),
        "v_nom_mps": round(v_nom_mps, 4),
        "self_cleansing_pass": v_di_mps >= u_sc_lim - 1e-6 or q_add == 0.0,
        "dh_clean_m": round(dh_clean_m, 3),
        "dh_minor_m": round(dh_minor_m, 3),
        "dh_total_clean_m": round(dh_clean_m + dh_minor_m, 3),
        "j_clean_m_per_km": round(j_clean_m_per_km, 3),
        "aging_eps_mm": eps_mm,
        "reynolds_di": round(re_di, 0),
        "lambda_rough": round(lam_rough, 5),
        "dh_aged_m": round(dh_aged_m, 3),
        "dh_total_aged_m": round(dh_aged_m + dh_minor_m, 3),
        "j_aged_m_per_km": round(j_aged_m_per_km, 3),
        "delta_h_avail_m": round(delta_h_avail, 3),
        "gravity_head_margin_clean_m": round(margin_clean, 3),
        "gravity_head_margin_aged_m": round(margin_aged, 3),
        "gravity_adduction_feasible": gravity_clean_ok,
        "gravity_aged_feasible": gravity_aged_ok,
        "inlet_fcv_dissipation_m": round(inlet_fcv_dissipation_m, 3),
        "transmission_mode": transmission_mode,
        "pump_required": pump_required,
        "static_lift_m": round(static_lift_m, 3),
        "pump_efficiency": round(pump_eff, 4),
        "pump_head_m": round(pump_head_m, 3),
        "pump_head_aged_m": round(pump_head_aged_m, 3),
        "pump_hyd_power_kw": round(pump_hyd_kw, 3),
        "pump_power_kw": round(pump_shaft_kw, 3),
        "pump_power_aged_kw": round(pump_shaft_aged_kw, 3),
    }


def size_source_to_tank_transmission(
    cfg: Dict[str, Any],
    source_info: Mapping[str, Any],
    tank_info: Mapping[str, Any],
    q_in_lps: float,
    street_nodes_xy: Optional[Mapping[str, Tuple[float, float]]] = None,
    street_links: Optional[Any] = None,
) -> Dict[str, Any]:
    """Size and validate the Source R1 -> Tank T1 transmission line along OSM street alignment.

    Checks physical elevation relation (z_R1 vs z_T1 + h_max):
      - When H_source >= H_tank_top + h_f + h_m: GRAVITY_TRANSMISSION_FEASIBLE
      - When H_source < H_tank_top + h_f + h_m (e.g. z_R1 < z_T1): LIFTING_PUMP_REQUIRED
        with explicit required pumping head H_pump = (H_tank_top - H_source) + h_f + h_m.
    """
    topo = cfg.get("topology") or {}
    src = cfg["source_and_storage"]
    pipes_cfg = cfg["pipes"]
    crit = cfg.get("criteria") or {}
    proj_epsg = str((cfg.get("project") or {}).get("crs_epsg") or "")

    source_id = str(source_info.get("id") or topo.get("source_reservoir_id") or "R1").strip()
    tank_id = str(tank_info.get("id") or topo.get("tank_id") or "T1").strip()
    sx, sy = float(source_info["x"]), float(source_info["y"])
    tx, ty = float(tank_info["x"]), float(tank_info["y"])
    if proj_epsg and _looks_like_wgs84_coords([(sx, sy)]):
        sx, sy = wgs84_to_utm(sx, sy, proj_epsg)
    if proj_epsg and _looks_like_wgs84_coords([(tx, ty)]):
        tx, ty = wgs84_to_utm(tx, ty, proj_epsg)

    z_t1 = float(tank_info["z_min_m"]) if _is_finite_number(tank_info.get("z_min_m")) else float(src["tank_bottom_elev_m"])
    h_t1_top = z_t1 + float(src["tank_h_max_m"])

    if _is_finite_number(source_info.get("ground_elev_m")):
        z_r1 = float(source_info["ground_elev_m"])
    elif _is_finite_number(source_info.get("elev_m")):
        z_r1 = float(source_info["elev_m"])
    elif _is_finite_number(source_info.get("min_head_m")):
        z_r1 = float(source_info["min_head_m"])
    else:
        z_r1 = z_t1

    if src.get("source_head_m") is not None and _is_finite_number(src.get("source_head_m")):
        h_source_m = float(src["source_head_m"])
    elif _is_finite_number(source_info.get("min_head_m")):
        h_source_m = float(source_info["min_head_m"])
    else:
        h_source_m = z_r1 + 1.5

    sep_m = math.hypot(tx - sx, ty - sy)
    if sep_m <= 1.0:
        eff_sx, eff_sy = round(sx - 20.0, 3), round(sy, 3)
        poly_pts = [(eff_sx, eff_sy), (round(tx, 3), round(ty, 3))]
    else:
        eff_sx, eff_sy = round(sx, 3), round(sy, 3)
        if street_nodes_xy and street_links:
            poly_pts = route_polyline_along_street_graph(
                (eff_sx, eff_sy),
                (round(tx, 3), round(ty, 3)),
                street_nodes_xy,
                street_links,
            )
        else:
            poly_pts = [(eff_sx, eff_sy), (round(tx, 3), round(ty, 3))]

    plan_len_m = max(_polyline_len_2d(poly_pts), 20.0)
    length_3d_m = max(math.hypot(plan_len_m, z_t1 - z_r1), 20.0)
    verts = [[round(pt[0], 3), round(pt[1], 3)] for pt in poly_pts[1:-1]]

    v_design = min(float(pipes_cfg.get("design_velocity_mps", 1.25)), float(crit.get("v_max_mps", 2.0)))
    v_max_lim = float(crit.get("v_max_mps", 2.5))
    sizing_basis = str(pipes_cfg.get("sizing_basis", "internal_bore"))
    hl_formula = str(pipes_cfg.get("headloss_formula", "H-W")).upper()
    rough = float(pipes_cfg.get("remediated_roughness", 120.0))
    eps_mm = float(pipes_cfg.get("aging_roughness_mm", 1.5))
    k_minor = max(float(pipes_cfg.get("minor_loss_k", 0.0)), 1.0)
    pump_eff = float(src.get("pump_efficiency", 0.75))

    mat_table = validate_pipe_catalog(pipes_cfg["material_table"])
    q_add = max(float(q_in_lps), 0.0)
    q_m3s = q_add / 1000.0
    d_calc_mm = math.sqrt(4.0 * q_m3s / (math.pi * max(v_design, 0.3))) * 1000.0 if q_m3s > 0.0 else float(mat_table[0]["dn"])

    sel_row = None
    for row in mat_table:
        basis_d = float(row["di_mm"]) if sizing_basis == "internal_bore" else float(row["dn"])
        di_m_c = float(row["di_mm"]) / 1000.0
        v_c = q_m3s / (math.pi * di_m_c * di_m_c / 4.0) if q_m3s > 0.0 else 0.0
        if basis_d >= d_calc_mm - 1e-6 and v_c <= v_max_lim + 1e-6:
            sel_row = row
            break
    if sel_row is None:
        sel_row = mat_table[-1]

    dn_sel = float(sel_row["dn"])
    di_sel = float(sel_row["di_mm"])
    di_m = di_sel / 1000.0
    v_di_mps = q_m3s / (math.pi * di_m * di_m / 4.0) if q_m3s > 0.0 else 0.0
    dh_clean_m = _compute_clean_friction_loss_m(q_m3s, di_m, length_3d_m, hl_formula, rough)
    dh_minor_m = k_minor * (v_di_mps ** 2) / (2.0 * 9.81) if v_di_mps > 0.0 else 0.0

    if q_m3s > 0.0:
        re_di = v_di_mps * di_m / 1.004e-6
        lam_rough = colebrook_white_f(re_di, (eps_mm / 1000.0) / di_m)
        dh_aged_m = lam_rough * (length_3d_m / di_m) * (v_di_mps ** 2) / (2.0 * 9.81)
    else:
        dh_aged_m = 0.0

    delta_h_avail = h_source_m - h_t1_top
    margin_clean = delta_h_avail - (dh_clean_m + dh_minor_m)
    margin_aged = delta_h_avail - (dh_aged_m + dh_minor_m)

    if margin_clean >= 0.0 or q_add <= 0.0:
        transmission_mode = "gravity"
        pump_required = False
        static_lift_m = 0.0
        pump_head_m = 0.0
        pump_head_aged_m = max(0.0, -margin_aged) if q_add > 0.0 else 0.0
        pump_power_kw = 0.0
        gravity_margin_m: Optional[float] = round(margin_clean, 3)
        elev_status = "GRAVITY_TRANSMISSION_FEASIBLE"
    else:
        transmission_mode = "pumped"
        pump_required = True
        static_lift_m = max(0.0, h_t1_top - h_source_m)
        pump_head_m = max(0.0, -margin_clean)
        pump_head_aged_m = max(0.0, -margin_aged)
        pump_power_kw = (1000.0 * 9.81 * q_m3s * pump_head_m) / 1000.0 / pump_eff
        gravity_margin_m = None
        elev_status = "LIFTING_PUMP_REQUIRED"

    return {
        "source_id": source_id,
        "tank_id": tank_id,
        "pipe_id": "P_TRANS",
        "source_xy": [eff_sx, eff_sy],
        "tank_xy": [round(tx, 3), round(ty, 3)],
        "source_elev_m": round(z_r1, 3),
        "source_head_m": round(h_source_m, 3),
        "tank_elev_m": round(z_t1, 3),
        "tank_top_head_m": round(h_t1_top, 3),
        "q_in_lps": round(q_add, 4),
        "plan_length_m": round(plan_len_m, 2),
        "length_m": round(length_3d_m, 2),
        "vertices": verts,
        "dn_mm": dn_sel,
        "di_mm": round(di_sel, 2),
        "material": sel_row["material"],
        "roughness": round(rough, 3),
        "minor_loss_k": round(k_minor, 3),
        "v_di_mps": round(v_di_mps, 4),
        "dh_clean_m": round(dh_clean_m, 3),
        "dh_minor_m": round(dh_minor_m, 3),
        "dh_aged_m": round(dh_aged_m, 3),
        "delta_h_avail_m": round(delta_h_avail, 3),
        "gravity_head_margin_m": gravity_margin_m,
        "transmission_mode": transmission_mode,
        "pump_required": pump_required,
        "static_lift_m": round(static_lift_m, 3),
        "pump_head_m": round(pump_head_m, 3),
        "pump_head_aged_m": round(pump_head_aged_m, 3),
        "pump_power_kw": round(pump_power_kw, 3),
        "elevation_status": elev_status,
    }


def size_initial_network_pipes(
    cfg: Dict[str, Any],
    model: Dict[str, Any],
    peak_demands_lps: Dict[str, float],
) -> Dict[str, Any]:
    """Mathematically size every pipe via spanning-tree flow accumulation & continuity D_calc = sqrt(4Q/(pi*v_design))."""
    pipes_cfg = cfg["pipes"]
    crit = cfg["criteria"]
    v_design = float(pipes_cfg["design_velocity_mps"])
    v_max_lim = float(crit["v_max_mps"])
    sizing_basis = str(pipes_cfg.get("sizing_basis", "internal_bore"))
    overflow_policy = str(pipes_cfg.get("catalog_overflow_policy", "error"))
    mat_table = validate_pipe_catalog(pipes_cfg["material_table"])
    basis_key = "di_mm" if sizing_basis == "internal_bore" else "dn"

    sources = list(model.get("reservoirs", {}).keys()) + list(model.get("tanks", {}).keys())
    if not sources:
        raise ValueError("Cannot perform mathematical initial pipe sizing: model has zero source nodes.")

    # Build weighted undirected adjacency (weight = refined pipe length)
    adj: Dict[str, List[Tuple[str, str, float]]] = {}
    for pid, p in model["pipes"].items():
        if str(p.get("status", "Open")).strip().upper() == "CLOSED":
            continue
        u, v = p["node1"], p["node2"]
        length = float(p["length"])
        adj.setdefault(u, []).append((v, pid, length))
        adj.setdefault(v, []).append((u, pid, length))

    # Multi-source Dijkstra shortest-path spanning tree
    dist: Dict[str, float] = {s: 0.0 for s in sources}
    parent: Dict[str, Optional[Tuple[str, str]]] = {s: None for s in sources}
    pq: List[Tuple[float, str]] = [(0.0, s) for s in sources]
    heapq.heapify(pq)
    while pq:
        d_cur, u = heapq.heappop(pq)
        if d_cur > dist.get(u, float("inf")):
            continue
        for v, pid, w in adj.get(u, []):
            nd = d_cur + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                parent[v] = (u, pid)
                heapq.heappush(pq, (nd, v))

    unreachable = sorted(j for j in model["junctions"] if j not in dist)
    if unreachable:
        raise ValueError(f"Disconnected subgraph detected during initial pipe sizing; unreachable junctions: {unreachable}")

    # Bottom-up cumulative subtree demand accumulation (leaves -> sources)
    order_desc = sorted(dist.keys(), key=lambda n: dist[n], reverse=True)
    subtree_q_lps: Dict[str, float] = {n: float(peak_demands_lps.get(n, 0.0)) for n in dist}
    tree_pipe_flow: Dict[str, float] = {}
    for n in order_desc:
        p_info = parent.get(n)
        if p_info is not None:
            p_node, pid = p_info
            tree_pipe_flow[pid] = subtree_q_lps[n]
            subtree_q_lps[p_node] = subtree_q_lps.get(p_node, 0.0) + subtree_q_lps[n]

    sizing_rows: List[Dict[str, Any]] = []
    overflow_pipes: List[Dict[str, Any]] = []
    # Reference zone static head envelope for nominal PN pressure class verification
    max_src_head = max(
        [float(r["head"]) for r in model.get("reservoirs", {}).values()]
        + [float(t["elev"]) + float(t.get("max_level", 0.0)) for t in model.get("tanks", {}).values()],
        default=None,
    )
    p_max_zone_cap = float(crit["p_max_m"])

    for pid, p in model["pipes"].items():
        if pid in tree_pipe_flow:
            q_k_lps = tree_pipe_flow[pid]
            flow_role = "spanning_tree"
        else:
            u, v = p["node1"], p["node2"]
            q_sub_min = min(subtree_q_lps.get(u, 0.0), subtree_q_lps.get(v, 0.0))
            q_adj_max = max(float(peak_demands_lps.get(u, 0.0)), float(peak_demands_lps.get(v, 0.0)))
            q_k_lps = max(0.5 * q_sub_min, q_adj_max)
            flow_role = "loop_chord"

        # Bounded static pressure in regulated pressure zone for PN rating check
        elev_u = float(model["junctions"][p["node1"]]["elev"]) if p["node1"] in model["junctions"] else None
        elev_v = float(model["junctions"][p["node2"]]["elev"]) if p["node2"] in model["junctions"] else None
        reach_min_z = min([z for z in (elev_u, elev_v) if z is not None], default=None)
        if max_src_head is not None and reach_min_z is not None:
            # Regulated pressure zone caps operating static pressure at min(H_src - z, P_max)
            p_static_zone = min(max(0.0, max_src_head - reach_min_z), p_max_zone_cap)
        else:
            p_static_zone = p_max_zone_cap

        mc = analyze_pipe_catalog_multi_constraint(
            cfg=cfg,
            q_peak_lps=q_k_lps,
            pipe_length_m=float(p["length"]),
            pipe_id=pid,
            static_max_pressure_m=p_static_zone,
        )
        sel = mc["selected"]
        dn_sel = float(sel["dn"])
        di_sel = float(sel["di_mm"])
        modeled_d_mm = round(di_sel, 2) if sizing_basis == "internal_bore" else round(dn_sel, 2)
        p["diameter"] = modeled_d_mm

        row = {
            "pipe_id": pid,
            "from_node": p["node1"],
            "to_node": p["node2"],
            "length_m": round(float(p["length"]), 2),
            "flow_role": flow_role,
            "design_flow_lps": round(q_k_lps, 4),
            "d_calc_mm": mc["d_calc_mm"],
            "dn_mm": dn_sel,
            "de_mm": float(sel["de_mm"]),
            "s_mm": float(sel["s_mm"]),
            "di_mm": round(di_sel, 2),
            "modeled_diameter_mm": modeled_d_mm,
            "material": sel["material"],
            "pn_bar": sel["pn_bar"],
            "pn_status": sel["pn_status"],
            "v_di_mps": sel["v_di_mps"],
            "v_nom_mps": sel["v_nom_mps"],
            "v_min_mps": sel["v_min_mps"],
            "self_cleansing_pass": mc["self_cleansing_pass"],
            "dh_aged_m": sel["dh_p1_rough_m"],
            "bottlenecks": mc["bottlenecks"],
            "catalog_overflow": not mc["feasible"],
            "catalog_overflow_msg": mc["overflow_msg"],
        }
        sizing_rows.append(row)
        if not mc["feasible"]:
            overflow_pipes.append(row)

    return {
        "sizing_basis": sizing_basis,
        "design_velocity_mps": v_design,
        "catalog_overflow_policy": overflow_policy,
        "overflow_count": len(overflow_pipes),
        "pipes": sizing_rows,
    }


def synthesize_baseline_network(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    config_base_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Construct a DEM-elevated, length-refined, sized Baseline Network without mutating caller cfg.

    Returns ``(resolved_cfg, baseline_network, synthesis_audit)`` where ``resolved_cfg`` holds any
    DEM-sampled tank/source elevations and auto-resolved source/feed IDs.
    """
    cfg_work = normalize_wds_config(cfg)
    issues: List[str] = []

    # ---- Step 1: Strict Missing-Data & CRS Gate ----
    proj = cfg_work.get("project", {})
    if not str(proj.get("municipality") or "").strip():
        issues.append("project.municipality is required.")
    crs_info: Optional[Dict[str, Any]] = None
    try:
        crs_info = validate_projected_metric_crs(proj.get("crs_epsg"))
    except ValueError as exc:
        issues.append(str(exc))

    topo = cfg_work.get("topology", {})
    gis = topo.get("gis_synthesis")
    if not isinstance(gis, dict):
        issues.append("topology.gis_synthesis block is required for raw GIS network synthesis.")
        gis = {}

    sources_cfg = gis.get("sources")
    if not isinstance(sources_cfg, list) or len(sources_cfg) == 0:
        issues.append("topology.gis_synthesis.sources must contain at least one source/reservoir with (id, x, y).")
    else:
        seen_src: Set[str] = set()
        for idx, s in enumerate(sources_cfg):
            if not isinstance(s, dict):
                issues.append(f"gis_synthesis.sources[{idx}] must be a mapping.")
                continue
            sid = str(s.get("id") or "").strip()
            if not sid:
                issues.append(f"gis_synthesis.sources[{idx}].id is required.")
            elif sid in seen_src:
                issues.append(f"Duplicate source ID '{sid}' in gis_synthesis.sources.")
            seen_src.add(sid)
            if not (_is_finite_number(s.get("x")) and _is_finite_number(s.get("y"))):
                issues.append(f"gis_synthesis.sources[{idx}] ('{sid}') requires finite UTM coordinates (x, y).")
            if s.get("min_head_m") is not None and not _is_finite_number(s.get("min_head_m")):
                issues.append(f"gis_synthesis.sources[{idx}] ('{sid}').min_head_m must be finite.")
            if s.get("max_head_m") is not None and not _is_finite_number(s.get("max_head_m")):
                issues.append(f"gis_synthesis.sources[{idx}] ('{sid}').max_head_m must be finite.")

    tank_site = gis.get("tank_site")
    if not isinstance(tank_site, dict):
        issues.append("topology.gis_synthesis.tank_site with finite UTM coordinates (x, y) is required.")
    else:
        if not (_is_finite_number(tank_site.get("x")) and _is_finite_number(tank_site.get("y"))):
            issues.append("topology.gis_synthesis.tank_site requires finite UTM coordinates (x, y).")
        if tank_site.get("z_min_m") is not None and not _is_finite_number(tank_site.get("z_min_m")):
            issues.append("topology.gis_synthesis.tank_site.z_min_m must be finite when specified.")

    links_src = gis.get("links") if gis.get("links") is not None else gis.get("links_file")
    if not links_src:
        issues.append("Street/pipe alignment input (gis_synthesis.links_file or gis_synthesis.links) is required.")

    dem_src = (
        gis.get("dem_node_elevations")
        if gis.get("dem_node_elevations") is not None
        else (gis.get("dem_points") if gis.get("dem_points") is not None else gis.get("dem_file"))
    )
    if not dem_src:
        issues.append("DEM elevation input (gis_synthesis.dem_file, dem_points, or dem_node_elevations) is required.")

    snap_tol = float(gis.get("snap_tolerance_m", 2.0))
    if not math.isfinite(snap_tol) or snap_tol < 0.0:
        issues.append(f"gis_synthesis.snap_tolerance_m must be finite and >= 0 (got {snap_tol!r}).")

    sinuosity = float(gis.get("sinuosity_factor", 1.0))
    if not math.isfinite(sinuosity) or sinuosity < 1.0:
        issues.append(f"gis_synthesis.sinuosity_factor must be finite and >= 1.0 (got {sinuosity!r}).")

    alloc_method = str(gis.get("demand_allocation_method", "proportional_weights"))
    if alloc_method not in VALID_DEMAND_ALLOCATION_METHODS:
        issues.append(
            f"gis_synthesis.demand_allocation_method must be one of {sorted(VALID_DEMAND_ALLOCATION_METHODS)} (got {alloc_method!r})."
        )

    # Validate demographics, pipes catalog & criteria early before heavy GIS work
    demo = cfg_work.get("demographics", {})
    try:
        resolve_demographic_demands(demo)
    except ValueError as exc:
        issues.append(str(exc))
    try:
        validate_pipe_catalog(cfg_work.get("pipes", {}).get("material_table"))
    except ValueError as exc:
        issues.append(str(exc))

    if issues:
        raise ValueError(
            "MISSING OR INVALID RAW GIS SYNTHESIS INPUTS — Halting before network synthesis:\n  - "
            + "\n  - ".join(issues)
        )

    assert crs_info is not None
    epsg_code = crs_info["epsg_code"]
    use_3d_length = bool(gis.get("use_3d_length", True))
    wgs84_hint = gis.get("input_coords_are_wgs84")
    max_dem_dist = gis.get("max_dem_interp_distance_m")
    src_storage = cfg_work.get("source_and_storage", {})

    # Parse raw GIS links and optional explicit demand nodes
    raw_links = load_gis_links(links_src, epsg_code, config_base_dir=config_base_dir, input_coords_are_wgs84=wgs84_hint)
    if not raw_links:
        raise ValueError("Street/pipe alignment input yielded 0 valid link segments.")

    nodes_src = gis.get("nodes") if gis.get("nodes") is not None else gis.get("nodes_file")
    explicit_nodes = load_gis_nodes(nodes_src, epsg_code, config_base_dir=config_base_dir, input_coords_are_wgs84=wgs84_hint) if nodes_src else []

    # ---- Step 2: Snapping, Topology Reconciliation, DEM Elevation Sampling & Length Refinement ----
    # Register authoritative source coordinate anchors (keeping raw source coords for R1->T1 transmission
    # while anchoring single-tank GIS network feed at Tank T1 when T1 is spatially distinct from R1).
    src_map: Dict[str, Dict[str, Any]] = {}
    raw_source_coords: Dict[str, Tuple[float, float]] = {}
    all_coords: Dict[str, Tuple[float, float]] = {}
    primary_src_cfg_id = str(topo.get("source_reservoir_id") or sources_cfg[0]["id"]).strip()
    tx, ty = float(tank_site["x"]), float(tank_site["y"])
    if wgs84_hint is True or (wgs84_hint is None and _looks_like_wgs84_coords([(tx, ty)])):
        tx, ty = wgs84_to_utm(tx, ty, epsg_code)
    tank_id_cfg = str(tank_site.get("id") or topo.get("tank_id") or "T1").strip()
    tt_cfg_check = src_storage.get("two_tank_supply") if isinstance(src_storage.get("two_tank_supply"), dict) else None
    use_two_tank_early = bool(tt_cfg_check and tt_cfg_check.get("enabled", False))
    convert_res_flag = bool(src_storage.get("eps_convert_reservoir_to_tank", True))

    for s in sources_cfg:
        sid = str(s["id"]).strip()
        sx, sy = float(s["x"]), float(s["y"])
        if wgs84_hint is True or (wgs84_hint is None and _looks_like_wgs84_coords([(sx, sy)])):
            sx, sy = wgs84_to_utm(sx, sy, epsg_code)
        raw_source_coords[sid] = (sx, sy)
        src_map[sid] = {
            "id": sid,
            "x": sx,
            "y": sy,
            "elev_m": float(s["elev_m"]) if _is_finite_number(s.get("elev_m")) else None,
            "min_head_m": float(s["min_head_m"]) if _is_finite_number(s.get("min_head_m")) else float(src_storage["tank_h_min_head_m"]),
            "max_head_m": float(s["max_head_m"]) if _is_finite_number(s.get("max_head_m")) else float(src_storage["tank_h_max_head_m"]),
        }
        if (
            not use_two_tank_early
            and convert_res_flag
            and sid == primary_src_cfg_id
            and math.hypot(tx - sx, ty - sy) > snap_tol
        ):
            all_coords[sid] = (tx, ty)
        else:
            all_coords[sid] = (sx, sy)

    # Register explicit demand junctions (if provided) or auto-extract street intersection nodes
    junc_weights: Dict[str, float] = {}
    node_extraction_mode = "explicit_nodes" if explicit_nodes else "auto_extracted_street_intersections"

    if explicit_nodes:
        for n in explicit_nodes:
            if n["id"] in src_map:
                continue
            all_coords[n["id"]] = (n["x"], n["y"])
            junc_weights[n["id"]] = float(n["weight"])
    else:
        # Auto-extract intersection / endpoint vertices from street polylines (with T-junction splitting)
        def _pt_bucket(px: float, py: float) -> Tuple[int, int]:
            cell = max(snap_tol, 1e-3)
            return (int(round(px / cell)), int(round(py / cell)))

        # Count vertex occurrences & detect endpoints so interior shared vertices split cleanly
        vertex_degree: Dict[Tuple[int, int], int] = {}
        endpoint_buckets: Set[Tuple[int, int]] = set()
        for sid, (sx, sy) in all_coords.items():
            endpoint_buckets.add(_pt_bucket(sx, sy))
        for lk in raw_links:
            pts = lk["coords"]
            if len(pts) < 2:
                raise ValueError(
                    f"Link '{lk['id']}' has no polyline coordinates and no explicit nodes file was supplied."
                )
            endpoint_buckets.add(_pt_bucket(*pts[0]))
            endpoint_buckets.add(_pt_bucket(*pts[-1]))
            seen_in_line: Set[Tuple[int, int]] = set()
            for pt in pts:
                b = _pt_bucket(*pt)
                if b not in seen_in_line:
                    vertex_degree[b] = vertex_degree.get(b, 0) + 1
                    seen_in_line.add(b)

        # Split polylines at interior T-junction / shared intersection vertices
        split_links: List[Dict[str, Any]] = []
        for lk in raw_links:
            pts = lk["coords"]
            split_indices = [0]
            for i in range(1, len(pts) - 1):
                b = _pt_bucket(*pts[i])
                if vertex_degree.get(b, 0) >= 2 or b in endpoint_buckets:
                    split_indices.append(i)
            split_indices.append(len(pts) - 1)
            if len(split_indices) == 2:
                split_links.append(lk)
            else:
                for seg_idx in range(len(split_indices) - 1):
                    i0, i1 = split_indices[seg_idx], split_indices[seg_idx + 1]
                    split_links.append({
                        **lk,
                        "id": f"{lk['id']}_{seg_idx + 1}",
                        "from_node": None,
                        "to_node": None,
                        "coords": pts[i0 : i1 + 1],
                    })
        raw_links = split_links

    def _find_nearest_node(px: float, py: float, tol: float) -> Optional[str]:
        best_id: Optional[str] = None
        best_d = float("inf")
        for nid, (nx, ny) in all_coords.items():
            d = math.hypot(px - nx, py - ny)
            if d <= tol and d < best_d:
                best_d = d
                best_id = nid
        return best_id

    auto_j_seq = 1
    snapped_links: List[Dict[str, Any]] = []
    for lk in raw_links:
        u_id = lk["from_node"]
        v_id = lk["to_node"]
        pts = list(lk["coords"])

        if u_id is not None and u_id not in all_coords:
            if explicit_nodes or len(pts) < 2:
                raise ValueError(f"Link '{lk['id']}' references unknown from_node '{u_id}'.")
            snapped_u = _find_nearest_node(pts[0][0], pts[0][1], snap_tol)
            if snapped_u is not None:
                u_id = snapped_u
            else:
                all_coords[u_id] = pts[0]
                junc_weights[u_id] = 0.0
        if v_id is not None and v_id not in all_coords:
            if explicit_nodes or len(pts) < 2:
                raise ValueError(f"Link '{lk['id']}' references unknown to_node '{v_id}'.")
            snapped_v = _find_nearest_node(pts[-1][0], pts[-1][1], snap_tol)
            if snapped_v is not None:
                v_id = snapped_v
            else:
                all_coords[v_id] = pts[-1]
                junc_weights[v_id] = 0.0

        if u_id is None:
            if len(pts) < 2:
                raise ValueError(f"Link '{lk['id']}' missing from_node and polyline geometry.")
            u_id = _find_nearest_node(pts[0][0], pts[0][1], snap_tol)
            if u_id is None:
                if explicit_nodes:
                    raise ValueError(
                        f"Link '{lk['id']}' start point {pts[0]} does not snap to any configured node within {snap_tol} m."
                    )
                while f"J{auto_j_seq}" in all_coords:
                    auto_j_seq += 1
                u_id = f"J{auto_j_seq}"
                auto_j_seq += 1
                all_coords[u_id] = pts[0]
                junc_weights[u_id] = 0.0

        if v_id is None:
            if len(pts) < 2:
                raise ValueError(f"Link '{lk['id']}' missing to_node and polyline geometry.")
            v_id = _find_nearest_node(pts[-1][0], pts[-1][1], snap_tol)
            if v_id is None:
                if explicit_nodes:
                    raise ValueError(
                        f"Link '{lk['id']}' end point {pts[-1]} does not snap to any configured node within {snap_tol} m."
                    )
                while f"J{auto_j_seq}" in all_coords:
                    auto_j_seq += 1
                v_id = f"J{auto_j_seq}"
                auto_j_seq += 1
                all_coords[v_id] = pts[-1]
                junc_weights[v_id] = 0.0

        if u_id == v_id:
            raise ValueError(f"Self-loop detected after snapping on link '{lk['id']}' (node '{u_id}').")

        snapped_links.append({
            **lk,
            "from_node": u_id,
            "to_node": v_id,
            "coords": pts,
        })

    if not junc_weights:
        raise ValueError("GIS network synthesis yielded 0 demand junctions.")

    # Auto-synthesize transmission feed link if any configured source has zero incident street links
    incident_nodes: Set[str] = {lk["from_node"] for lk in snapped_links} | {lk["to_node"] for lk in snapped_links}
    synthesized_feeds: List[Dict[str, Any]] = []
    existing_link_ids: Set[str] = {lk["id"] for lk in snapped_links}
    for sid, sinfo in src_map.items():
        if sid not in incident_nodes:
            # Connect source to nearest demand junction
            nearest_j = min(
                junc_weights.keys(),
                key=lambda jid: math.hypot(sinfo["x"] - all_coords[jid][0], sinfo["y"] - all_coords[jid][1]),
            )
            base_pid = str(topo.get("primary_feed_pipe_id") or ("P_FEED" if len(src_map) == 1 else f"P_FEED_{sid}"))
            feed_pid = base_pid if base_pid not in existing_link_ids else f"P_FEED_{sid}"
            existing_link_ids.add(feed_pid)
            snapped_links.insert(0, {
                "id": feed_pid,
                "from_node": sid,
                "to_node": nearest_j,
                "coords": [],
                "material": None,
                "roughness": None,
            })
            synthesized_feeds.append({"pipe_id": feed_pid, "source_id": sid, "connected_junction": nearest_j})

    # Detect duplicate identical-geometry segments between same unordered node pair
    pair_records: Dict[Tuple[str, str], List[Tuple[str, Tuple[float, float], float]]] = {}
    parallel_loop_links: List[Dict[str, Any]] = []
    for lk in snapped_links:
        u_id, v_id = lk["from_node"], lk["to_node"]
        pair_key = (min(u_id, v_id), max(u_id, v_id))
        pts = lk["coords"]
        if len(pts) >= 2:
            mid = pts[len(pts) // 2]
            plan_l = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
        else:
            c1, c2 = all_coords[u_id], all_coords[v_id]
            mid = (0.5 * (c1[0] + c2[0]), 0.5 * (c1[1] + c2[1]))
            plan_l = math.hypot(c2[0] - c1[0], c2[1] - c1[1])
        for prev_id, prev_mid, prev_l in pair_records.get(pair_key, []):
            if math.hypot(mid[0] - prev_mid[0], mid[1] - prev_mid[1]) <= max(snap_tol, 0.5) and abs(plan_l - prev_l) <= 0.1:
                raise ValueError(
                    f"Duplicate street/pipe segment detected between '{u_id}' and '{v_id}': "
                    f"links '{prev_id}' and '{lk['id']}' share identical alignment (L={plan_l:.2f} m)."
                )
            parallel_loop_links.append({"link_a": prev_id, "link_b": lk["id"], "nodes": [u_id, v_id]})
        pair_records.setdefault(pair_key, []).append((lk["id"], mid, plan_l))

    # Connectivity / disconnected subgraph check from all sources
    adj_chk: Dict[str, List[str]] = {}
    for lk in snapped_links:
        adj_chk.setdefault(lk["from_node"], []).append(lk["to_node"])
        adj_chk.setdefault(lk["to_node"], []).append(lk["from_node"])
    visited: Set[str] = set(src_map.keys())
    q_bfs = deque(src_map.keys())
    while q_bfs:
        cur = q_bfs.popleft()
        for nxt in adj_chk.get(cur, []):
            if nxt not in visited:
                visited.add(nxt)
                q_bfs.append(nxt)
    disconnected_nodes = sorted(nid for nid in all_coords if nid not in visited)
    if disconnected_nodes:
        raise ValueError(
            f"Disconnected subgraph detected in GIS street/pipe alignment — node(s) unreachable from any source: {disconnected_nodes}"
        )

    # Sample / interpolate DEM ground elevations for EVERY source, tank site, spring tank, and junction
    dem_query_coords = dict(all_coords)
    raw_src_query_keys: Dict[str, str] = {}
    for sid, r_xy in raw_source_coords.items():
        rk = f"__SOURCE_RAW__{sid}"
        raw_src_query_keys[sid] = rk
        dem_query_coords[rk] = r_xy
    tank_query_key = f"__TANK_SITE__{tank_id_cfg}"
    dem_query_coords[tank_query_key] = (tx, ty)

    tt_gis = src_storage.get("two_tank_supply") if isinstance(src_storage.get("two_tank_supply"), dict) else None
    spring_query_key: Optional[str] = None
    add_vert_keys: List[Tuple[str, float, float]] = []
    if tt_gis and bool(tt_gis.get("enabled", False)):
        if _is_finite_number(tt_gis.get("spring_x")) and _is_finite_number(tt_gis.get("spring_y")):
            sp_x, sp_y = float(tt_gis["spring_x"]), float(tt_gis["spring_y"])
            if wgs84_hint is True or (wgs84_hint is None and _looks_like_wgs84_coords([(sp_x, sp_y)])):
                sp_x, sp_y = wgs84_to_utm(sp_x, sp_y, epsg_code)
                tt_gis["spring_x"] = round(sp_x, 3)
                tt_gis["spring_y"] = round(sp_y, 3)
            if not _is_finite_number(tt_gis.get("spring_elev_m")):
                spring_query_key = "__SPRING_TANK__"
                dem_query_coords[spring_query_key] = (sp_x, sp_y)
            for vi, pt in enumerate(tt_gis.get("adduction_vertices") or []):
                if isinstance(pt, (list, tuple)) and len(pt) >= 2 and _is_finite_number(pt[0]) and _is_finite_number(pt[1]):
                    vx, vy = float(pt[0]), float(pt[1])
                    vk = f"__ADD_VERT_{vi}__"
                    dem_query_coords[vk] = (vx, vy)
                    add_vert_keys.append((vk, vx, vy))

    sampled_elevs, dem_meta = sample_dem_elevations(
        dem_src,
        dem_query_coords,
        epsg_code=epsg_code,
        config_base_dir=config_base_dir,
        max_interp_distance_m=max_dem_dist,
        input_coords_are_wgs84=wgs84_hint,
    )

    for idx_s, s in enumerate(gis["sources"]):
        sid = str(s["id"]).strip()
        sinfo = src_map[sid]
        g_el = sampled_elevs.get(raw_src_query_keys.get(sid, ""), sampled_elevs.get(sid))
        sinfo["ground_elev_m"] = g_el
        if s.get("elev_m") is None and g_el is not None:
            s["elev_m"] = round(float(g_el), 3)

    tank_z_dem = sampled_elevs[tank_query_key]
    tank_z_final = float(tank_site["z_min_m"]) if _is_finite_number(tank_site.get("z_min_m")) else tank_z_dem
    cfg_work.setdefault("source_and_storage", {})["tank_bottom_elev_m"] = round(tank_z_final, 3)

    if tt_gis and bool(tt_gis.get("enabled", False)):
        if spring_query_key and spring_query_key in sampled_elevs:
            tt_gis["spring_elev_m"] = round(float(sampled_elevs[spring_query_key]), 3)
        if add_vert_keys and _is_finite_number(tt_gis.get("spring_x")) and _is_finite_number(tt_gis.get("spring_elev_m")):
            prof_xyz = [(float(tt_gis["spring_x"]), float(tt_gis["spring_y"]), float(tt_gis["spring_elev_m"]))]
            for vk, vx, vy in add_vert_keys:
                prof_xyz.append((vx, vy, float(sampled_elevs[vk])))
            prof_xyz.append((tx, ty, float(tank_z_final)))
            tt_gis["adduction_profile_xyz"] = prof_xyz

    # Optional Automatic Topological Graph Discretization & Simplification (L_max, Delta_z_max, L_min)
    disc_cfg = gis.get("discretization") if isinstance(gis.get("discretization"), dict) else topo.get("discretization")
    discretization_audit: Optional[Dict[str, Any]] = None
    if is_discretization_enabled(disc_cfg):
        assert isinstance(disc_cfg, dict)
        def _gis_dem_point_sampler(px: float, py: float) -> float:
            res_pt, _ = sample_dem_elevations(
                dem_src,
                {"__PT__": (px, py)},
                epsg_code=epsg_code,
                config_base_dir=config_base_dir,
                max_interp_distance_m=max_dem_dist,
                input_coords_are_wgs84=wgs84_hint,
            )
            return float(res_pt["__PT__"])

        disc_nodes_in: Dict[str, Dict[str, Any]] = {}
        for nid, (nx, ny) in all_coords.items():
            disc_nodes_in[nid] = {
                "x": nx,
                "y": ny,
                "elev": sampled_elevs[nid],
                "weight": float(junc_weights.get(nid, 0.0)),
                "demand": 0.0,
            }
        prot_src_nodes = set(src_map.keys())
        prot_src_links = {
            str(lk["id"]) for lk in snapped_links
            if lk["from_node"] in prot_src_nodes or lk["to_node"] in prot_src_nodes
        }
        out_dn, out_dl, discretization_audit = discretize_and_simplify_network(
            nodes=disc_nodes_in,
            links=snapped_links,
            max_reach_length_m=disc_cfg.get("max_reach_length_m"),
            max_elevation_step_m=disc_cfg.get("max_elevation_step_m"),
            min_reach_length_m=disc_cfg.get("min_reach_length_m"),
            dem_sampler=_gis_dem_point_sampler,
            protected_node_ids=prot_src_nodes,
            protected_link_ids=prot_src_links,
            is_directed=False,
        )
        all_coords = {nid: (float(nd["x"]), float(nd["y"])) for nid, nd in out_dn.items()}
        old_raw_src_z = {k: sampled_elevs[k] for k in raw_src_query_keys.values() if k in sampled_elevs}
        sampled_elevs = {nid: round(float(nd["elev"]), 3) for nid, nd in out_dn.items()}
        sampled_elevs.update(old_raw_src_z)
        sampled_elevs[tank_query_key] = tank_z_dem
        junc_weights = {nid: float(nd.get("weight", 0.0)) for nid, nd in out_dn.items() if nid not in src_map}
        snapped_links = out_dl

    # Refine every pipe length mathematically (polyline 2D/3D vs Euclidean x sinuosity)
    base_rough = float(cfg["pipes"]["baseline_roughness"])
    synthesized_feed_ids: Set[str] = {str(f["pipe_id"]) for f in synthesized_feeds}
    pipes_dict: Dict[str, Dict[str, Any]] = {}
    vertices_dict: Dict[str, List[Tuple[float, float]]] = {}
    pipe_refinement_rows: List[Dict[str, Any]] = []

    for lk in snapped_links:
        pid = lk["id"]
        u_id, v_id = lk["from_node"], lk["to_node"]
        zu, zv = sampled_elevs[u_id], sampled_elevs[v_id]
        dz = zv - zu
        pts = lk["coords"]

        if len(pts) >= 2:
            plan_len = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
            if plan_len <= 0.0:
                raise ValueError(f"Zero-length polyline detected on link '{pid}' ({u_id} -> {v_id}).")
            if use_3d_length:
                refined_len = math.hypot(plan_len, dz)
                method = "polyline_3d"
            else:
                refined_len = plan_len
                method = "polyline_2d"
            if len(pts) > 2:
                vertices_dict[pid] = [(round(pt[0], 3), round(pt[1], 3)) for pt in pts[1:-1]]
        else:
            c1, c2 = all_coords[u_id], all_coords[v_id]
            plan_len = math.hypot(c2[0] - c1[0], c2[1] - c1[1])
            if plan_len <= 0.5 and str(pid) in synthesized_feed_ids:
                plan_len = max(plan_len, 10.0)
            if plan_len <= 0.0:
                raise ValueError(f"Coincident endpoints produce zero length on link '{pid}' ({u_id} -> {v_id}).")
            base_len = math.hypot(plan_len, dz) if use_3d_length else plan_len
            refined_len = base_len * sinuosity
            method = "euclidean_3d_x_sinuosity" if use_3d_length else "euclidean_2d_x_sinuosity"

        pipes_dict[pid] = {
            "node1": u_id,
            "node2": v_id,
            "length": round(refined_len, 2),
            "diameter": 100.0,  # Replaced mathematically in Step 3 below
            "roughness": float(lk["roughness"]) if lk["roughness"] is not None else base_rough,
            "minor_loss": 0.0,
            "status": "Open",
        }
        pipe_refinement_rows.append({
            "pipe_id": pid,
            "from_node": u_id,
            "to_node": v_id,
            "vertex_count": len(pts),
            "plan_length_m": round(plan_len, 2),
            "delta_z_m": round(dz, 2),
            "sinuosity_applied": 1.0 if len(pts) >= 2 else sinuosity,
            "refined_length_m": round(refined_len, 2),
            "length_method": method,
        })

    # ---- Step 3: Mathematical Demand Allocation & Continuity Initial Pipe Sizing ----
    demo_res = resolve_demographic_demands(demo)
    q_avg_lps = demo_res["q_avg_lps"]
    q_h_max_lps = demo_res["q_h_max_lps"]
    q_h_min_lps = demo_res["q_h_min_lps"]

    # Compute effective demand weights per configured allocation method
    eff_weights: Dict[str, float] = {}
    actual_alloc_method = alloc_method
    if alloc_method == "proportional_weights":
        if sum(junc_weights.values()) > 0.0:
            eff_weights = dict(junc_weights)
        elif node_extraction_mode == "auto_extracted_street_intersections":
            # Auto-extracted street nodes have no census weights; use incident street frontage length
            actual_alloc_method = "incident_pipe_length"
        elif demo.get("allow_uniform_demand_fallback", False):
            actual_alloc_method = "uniform"
        else:
            raise ValueError(
                "GIS demand allocation ('proportional_weights') received zero total nodal weights. "
                "Supply non-zero weights in nodes input, set demand_allocation_method to "
                "'incident_pipe_length' or 'uniform', or enable demographics.allow_uniform_demand_fallback."
            )

    if actual_alloc_method == "incident_pipe_length":
        eff_weights = {jid: 0.0 for jid in junc_weights}
        for pid, p in pipes_dict.items():
            # Exclude source transmission feeds from residential frontage share when possible
            if p["node1"] in src_map or p["node2"] in src_map:
                continue
            half_l = 0.5 * float(p["length"])
            if p["node1"] in eff_weights:
                eff_weights[p["node1"]] += half_l
            if p["node2"] in eff_weights:
                eff_weights[p["node2"]] += half_l
        if sum(eff_weights.values()) <= 0.0:
            for p in pipes_dict.values():
                half_l = 0.5 * float(p["length"])
                if p["node1"] in eff_weights:
                    eff_weights[p["node1"]] += half_l
                if p["node2"] in eff_weights:
                    eff_weights[p["node2"]] += half_l
    elif actual_alloc_method == "uniform":
        eff_weights = {jid: 1.0 for jid in junc_weights}

    peak_demands = _allocate_resident_and_floating_peak_demands(demo_res, eff_weights, demo)

    # Assemble EPANET model dict (preserving boundary_clipped & external_loop_connected metadata)
    node_boundary_flags: Dict[str, Dict[str, bool]] = {}
    for n in explicit_nodes:
        if n.get("boundary_clipped") or n.get("external_loop_connected"):
            node_boundary_flags[n["id"]] = {
                "boundary_clipped": bool(n.get("boundary_clipped", False)),
                "external_loop_connected": bool(n.get("external_loop_connected", False)),
            }
    for lk in snapped_links:
        u_id, v_id = lk["from_node"], lk["to_node"]
        if lk.get("from_boundary_clipped") or lk.get("from_external_loop_connected"):
            cur = node_boundary_flags.setdefault(u_id, {"boundary_clipped": False, "external_loop_connected": False})
            cur["boundary_clipped"] = cur["boundary_clipped"] or bool(lk.get("from_boundary_clipped", False))
            cur["external_loop_connected"] = cur["external_loop_connected"] or bool(lk.get("from_external_loop_connected", False))
        if lk.get("to_boundary_clipped") or lk.get("to_external_loop_connected"):
            cur = node_boundary_flags.setdefault(v_id, {"boundary_clipped": False, "external_loop_connected": False})
            cur["boundary_clipped"] = cur["boundary_clipped"] or bool(lk.get("to_boundary_clipped", False))
            cur["external_loop_connected"] = cur["external_loop_connected"] or bool(lk.get("to_external_loop_connected", False))

    junctions_dict = {}
    boundary_clipped_nodes: List[str] = []
    for jid in sorted(junc_weights.keys()):
        jrec: Dict[str, Any] = {"elev": sampled_elevs[jid], "demand": peak_demands[jid], "pattern": ""}
        bflags = node_boundary_flags.get(jid)
        if bflags:
            jrec["boundary_clipped"] = bool(bflags["boundary_clipped"])
            jrec["external_loop_connected"] = bool(bflags["external_loop_connected"])
            if bflags["boundary_clipped"]:
                boundary_clipped_nodes.append(jid)
        junctions_dict[jid] = jrec
    reservoirs_dict = {
        sid: {"head": round(sinfo["min_head_m"], 3), "pattern": ""}
        for sid, sinfo in src_map.items()
    }
    model: Dict[str, Any] = {
        "title": f"{proj.get('title', 'WDS')} — Synthesized from Raw GIS",
        "junctions": junctions_dict,
        "reservoirs": reservoirs_dict,
        "tanks": {},
        "pipes": pipes_dict,
        "pumps": {},
        "valves": {},
        "curves": {},
        "controls": [],
        "patterns": {},
        "times": {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"},
        "options": {"UNITS": "LPS", "HEADLOSS": str(cfg_work["pipes"]["headloss_formula"]).upper()},
        "coordinates": {nid: (round(c[0], 3), round(c[1], 3)) for nid, c in all_coords.items()},
        "vertices": vertices_dict,
    }

    # Mathematically size every pipe via cumulative flow & continuity equation
    init_pipe_sizing = size_initial_network_pipes(cfg_work, model, peak_demands)

    # Set authoritative primary source and primary feed pipe (highest flow pipe attached to primary source)
    primary_src_id = topo.get("source_reservoir_id") or next(iter(src_map.keys()))
    topo["source_reservoir_id"] = primary_src_id
    topo["tank_id"] = tank_id_cfg
    src_attached = [r for r in init_pipe_sizing["pipes"] if r["from_node"] == primary_src_id or r["to_node"] == primary_src_id]
    if src_attached and not topo.get("primary_feed_pipe_id"):
        src_attached.sort(key=lambda r: r["design_flow_lps"], reverse=True)
        topo["primary_feed_pipe_id"] = src_attached[0]["pipe_id"]
    detect_source_and_primary_feed(cfg_work, model)

    j_elevs = [j["elev"] for j in junctions_dict.values()]
    trans_audit: Optional[Dict[str, Any]] = None
    if not use_two_tank_early and convert_res_flag and primary_src_id in src_map:
        q_trans_in = float(src_storage.get("spring_inflow_lps") or q_avg_lps)
        j_xy_map = {jid: all_coords[jid] for jid in junctions_dict if jid in all_coords}
        st_links_route = [
            {
                "id": pid,
                "from_node": p["node1"],
                "to_node": p["node2"],
                "vertices": vertices_dict.get(pid) or [],
            }
            for pid, p in pipes_dict.items()
            if p["node1"] in j_xy_map and p["node2"] in j_xy_map
        ]
        trans_audit = size_source_to_tank_transmission(
            cfg=cfg_work,
            source_info=src_map[primary_src_id],
            tank_info={"id": tank_id_cfg, "x": tx, "y": ty, "z_min_m": round(tank_z_final, 3)},
            q_in_lps=q_trans_in,
            street_nodes_xy=j_xy_map,
            street_links=st_links_route,
        )

    synthesis_audit: Dict[str, Any] = {
        "mode": "gis_synthesis",
        "crs": crs_info,
        "node_extraction_mode": node_extraction_mode,
        "demand_allocation_method": actual_alloc_method,
        "dem_audit": dem_meta,
        "sources": [
            {
                "id": sid,
                "x": round(sinfo["x"], 3),
                "y": round(sinfo["y"], 3),
                "ground_elev_m": sinfo.get("ground_elev_m", sampled_elevs.get(sid)),
                "min_head_m": sinfo["min_head_m"],
                "max_head_m": sinfo["max_head_m"],
            }
            for sid, sinfo in src_map.items()
        ],
        "tank_site": {
            "id": tank_id_cfg,
            "x": round(tx, 3),
            "y": round(ty, 3),
            "dem_elev_m": tank_z_dem,
            "z_min_m": round(tank_z_final, 3),
        },
        "source_to_tank_transmission": trans_audit,
        "junction_count": len(junctions_dict),
        "pipe_count": len(pipes_dict),
        "boundary_clipped_node_count": len(boundary_clipped_nodes),
        "boundary_clipped_nodes": boundary_clipped_nodes,
        "discretization_audit": discretization_audit,
        "elevation_min_m": round(min(j_elevs), 2),
        "elevation_max_m": round(max(j_elevs), 2),
        "elevation_span_m": round(max(j_elevs) - min(j_elevs), 2),
        "total_refined_length_m": round(sum(r["refined_length_m"] for r in pipe_refinement_rows), 2),
        "synthesized_feed_links": synthesized_feeds,
        "parallel_loop_links": parallel_loop_links,
        "q_avg_lps": round(q_avg_lps, 4),
        "q_h_max_lps": round(q_h_max_lps, 4),
        "q_h_min_lps": round(q_h_min_lps, 4),
        "nodal_demands_peak_lps": peak_demands,
        "pipe_refinement": pipe_refinement_rows,
        "initial_pipe_sizing": init_pipe_sizing,
    }
    return cfg_work, model, synthesis_audit


def synthesize_network_from_gis(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    config_base_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Backwards-compatible 2-tuple adapter over non-mutating ``synthesize_baseline_network``."""
    _resolved_cfg, model, synthesis_audit = synthesize_baseline_network(cfg, config_base_dir=config_base_dir)
    return model, synthesis_audit
