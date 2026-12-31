"""
collector_network.py
====================
100% location-agnostic branched DAG stormwater & sanitary collector sizing engine.

Implements:
- Strict DAG validation (cycle rejection via Kahn's sort, orphan/disconnect check,
  unique IDs, valid outfalls, external pipe catalog validation).
- Optional WDS sanitary return-flow bridge (`load_wds_sanitary_bridge`) reading
  Q_avg from a WDS_Package_v2 `qa_qc_summary.json` and applying Q_san = f_return * Q_avg.
- Topological upstream-to-downstream traversal supporting converging multi-branch
  networks with cumulative area A_cum, weighted runoff sum(phi_j * A_j), sanitary
  baseflow Q_san, and longest upstream hydraulic path time of concentration t_c,max.
- Open-channel partially full circular and rectangular box conduit hydraulics
  (Manning / Gauckler-Strickler) enforcing max filling ratio (y/D)_max, v_min,
  v_max, min cover depth h_cover,min, and automatic drop-manhole insertion when
  trench depth exceeds max_trench_depth_m or invert drop exceeds max_invert_drop_m.
"""

from __future__ import annotations

import copy
import heapq
import json
import math
import sys
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple, Union

_PARENT_PKG_DIR = Path(__file__).resolve().parent.parent
if str(_PARENT_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PARENT_PKG_DIR))
from project_config.models import DrainageConfiguration, normalize_drainage_config
from spatial.discretization import (
    _polyline_len_2d,
    discretize_and_simplify_network,
    is_discretization_enabled,
    orient_pipe_vertices,
)

if __package__:
    from .drainage_hydrology import (
        _is_finite_number,
        compute_composite_runoff_from_gis_landuse,
        compute_effective_runoff,
        compute_rainfall_intensity_mm_hr,
        compute_reach_tc_min,
        validate_hydrology_config,
    )
else:
    from drainage_hydrology import (
        _is_finite_number,
        compute_composite_runoff_from_gis_landuse,
        compute_effective_runoff,
        compute_rainfall_intensity_mm_hr,
        compute_reach_tc_min,
        validate_hydrology_config,
    )


VALID_SYSTEM_TYPES = {"stormwater", "sanitary", "combined"}
VALID_CONDUIT_SHAPES = {"circular", "box", "egg"}
CIRCULAR_MAX_Q_RATIO = 0.938

# Exact EPA SWMM 5.2 EGG cross-section lookup tables (xsect.dat / xsect.c)
EGG_AFULL_COEFF = 0.5105
EGG_RFULL_COEFF = 0.1931
EGG_MAX_Q_RATIO = 0.945
EGG_A_TABLE: Tuple[float, ...] = (
    0.0000, 0.0116, 0.0316, 0.0550, 0.0850, 0.1200, 0.1555, 0.1900, 0.2250,
    0.2750, 0.3200, 0.3700, 0.4200, 0.4700, 0.5150, 0.5700, 0.6200, 0.6800,
    0.7300, 0.7800, 0.8350, 0.8850, 0.9250, 0.9550, 0.9800, 1.0000,
)
EGG_R_TABLE: Tuple[float, ...] = (
    0.0100, 0.1300, 0.2440, 0.3020, 0.3860, 0.4650, 0.5360, 0.6110, 0.6760,
    0.7350, 0.7910, 0.8540, 0.9040, 0.9410, 1.0080, 1.0450, 1.0760, 1.1150,
    1.1460, 1.1620, 1.1860, 1.1930, 1.1860, 1.1620, 1.1070, 1.0000,
)


def _interp_table(table: Tuple[float, ...], ratio: float) -> float:
    """Linearly interpolate normalized EPA SWMM cross-section lookup table at ratio in [0, 1]."""
    r = min(max(float(ratio), 0.0), 1.0)
    n_seg = len(table) - 1
    pos = r * n_seg
    idx = min(int(pos), n_seg - 1)
    frac = pos - idx
    return table[idx] + frac * (table[idx + 1] - table[idx])


# ==============================================================================
# 1. Optional WDS Sanitary Return-Flow Bridge
# ==============================================================================

def load_wds_sanitary_bridge(
    wds_summary_path: Path,
    return_factor: Optional[float] = None,
    sanitary_peak_factor: float = 1.50,
) -> Dict[str, Any]:
    """Import Q_avg and nodal demand weights from a WDS_Package_v2 qa_qc_summary.json with explicit f_return in (0, 1]."""
    wds_summary_path = Path(wds_summary_path)
    if not wds_summary_path.exists():
        raise FileNotFoundError(f"WDS summary JSON not found: {wds_summary_path}")
    if return_factor is None or not _is_finite_number(return_factor) or not (0.0 < float(return_factor) <= 1.0):
        raise ValueError(
            "Zero-assumption sanitary bridge guard: sanitary.wds_return_factor (f_return) must be explicitly provided "
            f"in (0, 1] when bridging Module A -> Module B (got {return_factor!r}; no silent default)."
        )
    if not _is_finite_number(sanitary_peak_factor) or float(sanitary_peak_factor) < 1.0:
        raise ValueError(f"sanitary.peak_factor must be >= 1.0 (got {sanitary_peak_factor!r}).")

    data = json.loads(wds_summary_path.read_text(encoding="utf-8"))
    sizing = data.get("sizing") or {}
    q_avg_wds = sizing.get("q_avg_lps")
    if not _is_finite_number(q_avg_wds) or float(q_avg_wds) < 0.0:
        raise ValueError(f"WDS summary JSON '{wds_summary_path}' missing valid sizing.q_avg_lps.")

    q_avg_f = float(q_avg_wds)
    f_ret = float(return_factor)
    k_pk = float(sanitary_peak_factor)
    q_san_avg = f_ret * q_avg_f
    q_san_peak = k_pk * q_san_avg
    raw_nodal_avg = sizing.get("rescaled_avg_lps")
    nodal_weights: Dict[str, float] = (
        {str(k): float(v) for k, v in raw_nodal_avg.items() if _is_finite_number(v) and float(v) >= 0.0}
        if isinstance(raw_nodal_avg, dict)
        else {}
    )

    return {
        "enabled": True,
        "wds_summary_path": str(wds_summary_path.resolve()),
        "wds_municipality": (data.get("project") or {}).get("municipality", "Unknown"),
        "wds_resident_population": sizing.get("resident_population"),
        "wds_floating_population": sizing.get("floating_population", 0.0),
        "wds_total_population": sizing.get("total_population"),
        "wds_q_avg_res_lps": sizing.get("q_avg_res_lps"),
        "wds_q_avg_float_lps": sizing.get("q_avg_float_lps", 0.0),
        "wds_q_avg_lps": round(q_avg_f, 4),
        "return_factor": round(f_ret, 4),
        "sanitary_peak_factor": round(k_pk, 4),
        "q_san_avg_lps": round(q_san_avg, 4),
        "q_san_peak_lps": round(q_san_peak, 4),
        "wds_nodal_weights": nodal_weights,
    }


# ==============================================================================
# 2. Pipe Catalog & Open-Channel Partial-Flow Manning / Strickler Hydraulics
# ==============================================================================

def validate_drainage_pipe_catalog(catalog: Any) -> List[Dict[str, Any]]:
    """Validate external circular, box, or egg-shaped conduit catalog with Manning n or Strickler k_s."""
    if not isinstance(catalog, list) or len(catalog) == 0:
        raise ValueError("pipe_catalog must be a non-empty list of circular, box, or egg conduit entries.")

    errors: List[str] = []
    parsed: List[Dict[str, Any]] = []

    for idx, row in enumerate(catalog):
        if not isinstance(row, dict):
            errors.append(f"pipe_catalog[{idx}] must be a mapping.")
            continue
        shape = str(row.get("shape") or "circular").strip().lower()
        if shape not in VALID_CONDUIT_SHAPES:
            errors.append(f"pipe_catalog[{idx}].shape must be 'circular', 'box', or 'egg' (got {shape!r}).")
            continue

        mat = str(row.get("material") or "").strip()
        if not mat:
            errors.append(f"pipe_catalog[{idx}].material must be a non-empty string.")
            continue

        # Accept either manning_n OR strickler_ks (never hardcoded!)
        n_raw = row.get("manning_n")
        ks_raw = row.get("strickler_ks")
        if _is_finite_number(n_raw) and float(n_raw) > 0.0:
            manning_n = float(n_raw)
            strickler_ks = 1.0 / manning_n
        elif _is_finite_number(ks_raw) and float(ks_raw) > 0.0:
            strickler_ks = float(ks_raw)
            manning_n = 1.0 / strickler_ks
        else:
            errors.append(f"pipe_catalog[{idx}] must supply finite positive 'manning_n' or 'strickler_ks'.")
            continue

        if shape == "circular":
            di = row.get("di_mm")
            dn = row.get("dn_mm", di)
            if not _is_finite_number(di) or float(di) <= 0.0:
                errors.append(f"pipe_catalog[{idx}] circular entry requires finite di_mm > 0.")
                continue
            di_f = float(di)
            dn_f = float(dn) if _is_finite_number(dn) and float(dn) > 0.0 else di_f
            wall_mm = float(row.get("wall_thickness_mm", 0.0)) if _is_finite_number(row.get("wall_thickness_mm", 0.0)) else 0.0
            outer_h_m = (di_f + 2.0 * max(wall_mm, 0.0)) / 1000.0
            area_full_m2 = math.pi * ((di_f / 1000.0) ** 2) / 4.0
            parsed.append({
                "label": str(row.get("label") or f"DN{dn_f:g}"),
                "shape": "circular",
                "dn_mm": dn_f,
                "di_mm": di_f,
                "width_mm": di_f,
                "height_mm": di_f,
                "outer_height_m": outer_h_m,
                "area_full_m2": area_full_m2,
                "manning_n": round(manning_n, 6),
                "strickler_ks": round(strickler_ks, 3),
                "material": mat,
            })
        elif shape == "egg":
            h_mm = row.get("height_mm", row.get("di_mm", row.get("dn_mm")))
            if not _is_finite_number(h_mm) or float(h_mm) <= 0.0:
                errors.append(f"pipe_catalog[{idx}] egg entry requires finite positive height_mm (yFull).")
                continue
            hf = float(h_mm)
            wf_raw = row.get("width_mm")
            wf = float(wf_raw) if (_is_finite_number(wf_raw) and float(wf_raw) > 0.0) else round((2.0 / 3.0) * hf, 2)
            wall_mm = float(row.get("wall_thickness_mm", 0.0)) if _is_finite_number(row.get("wall_thickness_mm", 0.0)) else 0.0
            outer_h_m = (hf + 2.0 * max(wall_mm, 0.0)) / 1000.0
            area_full_m2 = EGG_AFULL_COEFF * ((hf / 1000.0) ** 2)
            parsed.append({
                "label": str(row.get("label") or f"EGG_{wf:g}x{hf:g}"),
                "shape": "egg",
                "dn_mm": hf,
                "di_mm": hf,
                "width_mm": wf,
                "height_mm": hf,
                "outer_height_m": outer_h_m,
                "area_full_m2": area_full_m2,
                "manning_n": round(manning_n, 6),
                "strickler_ks": round(strickler_ks, 3),
                "material": mat,
            })
        else:
            w_mm = row.get("width_mm")
            h_mm = row.get("height_mm")
            if not (_is_finite_number(w_mm) and float(w_mm) > 0.0 and _is_finite_number(h_mm) and float(h_mm) > 0.0):
                errors.append(f"pipe_catalog[{idx}] box entry requires finite positive width_mm and height_mm.")
                continue
            wf, hf = float(w_mm), float(h_mm)
            wall_mm = float(row.get("wall_thickness_mm", 0.0)) if _is_finite_number(row.get("wall_thickness_mm", 0.0)) else 0.0
            outer_h_m = (hf + 2.0 * max(wall_mm, 0.0)) / 1000.0
            area_full_m2 = (wf / 1000.0) * (hf / 1000.0)
            parsed.append({
                "label": str(row.get("label") or f"BOX_{wf:g}x{hf:g}"),
                "shape": "box",
                "dn_mm": hf,
                "di_mm": hf,
                "width_mm": wf,
                "height_mm": hf,
                "outer_height_m": outer_h_m,
                "area_full_m2": area_full_m2,
                "manning_n": round(manning_n, 6),
                "strickler_ks": round(strickler_ks, 3),
                "material": mat,
            })

    if errors:
        raise ValueError("INVALID DRAINAGE PIPE CATALOG:\n  - " + "\n  - ".join(errors))

    parsed.sort(key=lambda r: r["area_full_m2"])
    return parsed


def ackers_manning_n_from_ks(ks_mm: float) -> float:
    """Convert Colebrook-White roughness k_s [mm] to Manning n via Ackers approximation n = 0.012 * k_s^(1/6)."""
    ks = float(ks_mm)
    if ks <= 0.0:
        raise ValueError(f"Roughness ks_mm must be > 0 (got {ks_mm!r}).")
    return 0.012 * (ks ** (1.0 / 6.0))


def _water_nu_m2s(temp_c: float = 20.0) -> float:
    """Return kinematic viscosity [m^2/s] of water (Twort 6th Ed. Ch. 12; matches 1.307e-6 @ 10C, 1.004e-6 @ 20C)."""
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
            return nu0 + ((t - t0) / (t1 - t0)) * (nu1 - nu0)
    return 1.004e-6


def _conduit_hydraulics_at_ratio(
    conduit: Dict[str, Any],
    fill_ratio: float,
    slope: float,
    *,
    hydraulic_formula: str = "manning_strickler",
    temp_c: float = 20.0,
) -> Tuple[float, float, float, float]:
    """Return (Q_m3s, velocity_mps, area_m2, rh_m) for circular, box, or egg conduit at depth ratio r = y/D or y/H.

    Supports 'manning_strickler' (default) and 'colebrook_white' (Butler et al. Ch. 7 Eq. 7.8-7.9, Dh = 4*Rh).
    """
    r = min(max(float(fill_ratio), 1e-7), 1.0)
    ks = float(conduit["strickler_ks"])
    s_eff = max(float(slope), 1e-9)
    s_sqrt = math.sqrt(s_eff)

    if conduit["shape"] == "circular":
        d_m = float(conduit["di_mm"]) / 1000.0
        cos_arg = min(max(1.0 - 2.0 * r, -1.0), 1.0)
        theta = 2.0 * math.acos(cos_arg)
        area = (d_m * d_m / 8.0) * (theta - math.sin(theta))
        perim = 0.5 * d_m * theta
        rh = area / perim if perim > 0.0 else 0.0
    elif conduit["shape"] == "egg":
        h_m = float(conduit["height_mm"]) / 1000.0
        a_full = EGG_AFULL_COEFF * h_m * h_m
        r_full = EGG_RFULL_COEFF * h_m
        area = a_full * _interp_table(EGG_A_TABLE, r)
        rh = r_full * _interp_table(EGG_R_TABLE, r)
    else:
        b_m = float(conduit["width_mm"]) / 1000.0
        h_m = float(conduit["height_mm"]) / 1000.0
        y_m = r * h_m
        area = b_m * y_m
        perim = b_m + 2.0 * y_m
        rh = area / perim if perim > 0.0 else 0.0

    formula = str(hydraulic_formula or "manning_strickler").strip().lower()
    if rh <= 1e-12:
        v = 0.0
    elif formula == "colebrook_white":
        if conduit.get("ks_mm") is not None and float(conduit["ks_mm"]) > 0.0:
            ks_m = float(conduit["ks_mm"]) / 1000.0
        else:
            ks_mm_eq = (float(conduit["manning_n"]) / 0.012) ** 6.0
            ks_m = ks_mm_eq / 1000.0
        nu = _water_nu_m2s(temp_c)
        denom = math.sqrt(8.0 * 9.81 * rh * s_eff)
        arg = max(ks_m / (14.8 * rh) + (2.51 * nu) / (4.0 * rh * denom), 1e-12)
        v = max(-2.0 * denom * math.log10(arg), 0.0)
    else:
        v = ks * (rh ** (2.0 / 3.0)) * s_sqrt
    q = area * v
    return q, v, area, rh


def solve_partial_flow_conduit(
    conduit: Dict[str, Any],
    q_design_lps: float,
    slope: float,
    max_filling_ratio: float,
    *,
    hydraulic_formula: str = "manning_strickler",
    temp_c: float = 20.0,
) -> Optional[Dict[str, Any]]:
    """Solve exact open-channel normal depth ratio y/D (or y/H) for Q_design via bisection.

    Returns None if Q_design exceeds conduit capacity at max_filling_ratio.
    """
    q_target = max(float(q_design_lps), 0.0) / 1000.0
    r_cap = float(max_filling_ratio)
    if conduit["shape"] == "circular":
        r_search_hi = min(r_cap, CIRCULAR_MAX_Q_RATIO)
    elif conduit["shape"] == "egg":
        r_search_hi = min(r_cap, EGG_MAX_Q_RATIO)
    else:
        r_search_hi = min(r_cap, 1.0)

    q_full_m3s, v_full_mps, _, _ = _conduit_hydraulics_at_ratio(conduit, 1.0, slope, hydraulic_formula=hydraulic_formula, temp_c=temp_c)
    q_cap_m3s, v_cap_mps, _, _ = _conduit_hydraulics_at_ratio(conduit, r_search_hi, slope, hydraulic_formula=hydraulic_formula, temp_c=temp_c)

    if q_target == 0.0:
        return {
            "filling_ratio": 0.0,
            "depth_m": 0.0,
            "hydraulic_radius_m": 0.0,
            "shear_stress_pa": 0.0,
            "velocity_mps": 0.0,
            "q_full_lps": round(q_full_m3s * 1000.0, 3),
            "v_full_mps": round(v_full_mps, 4),
            "q_cap_lps": round(q_cap_m3s * 1000.0, 3),
        }

    if q_target > q_cap_m3s + 1e-9:
        return None

    lo, hi = 1e-7, r_search_hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        q_mid, _, _, _ = _conduit_hydraulics_at_ratio(conduit, mid, slope, hydraulic_formula=hydraulic_formula, temp_c=temp_c)
        if q_mid < q_target:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-7:
            break

    r_sol = 0.5 * (lo + hi)
    _, v_sol, _, rh_sol = _conduit_hydraulics_at_ratio(conduit, r_sol, slope, hydraulic_formula=hydraulic_formula, temp_c=temp_c)
    h_int_m = float(conduit["height_mm"]) / 1000.0
    shear_pa = 9810.0 * rh_sol * max(float(slope), 0.0)
    return {
        "filling_ratio": round(r_sol, 4),
        "depth_m": round(r_sol * h_int_m, 4),
        "hydraulic_radius_m": round(rh_sol, 5),
        "shear_stress_pa": round(shear_pa, 3),
        "velocity_mps": round(v_sol, 4),
        "q_full_lps": round(q_full_m3s * 1000.0, 3),
        "v_full_mps": round(v_full_mps, 4),
        "q_cap_lps": round(q_cap_m3s * 1000.0, 3),
    }


def _max_velocity_compliant_slope(
    conduit: Dict[str, Any],
    q_design_lps: float,
    v_max: float,
    max_filling_ratio: float,
    s_min: float,
    s_hi: float,
    *,
    hydraulic_formula: str = "manning_strickler",
    temp_c: float = 20.0,
) -> Optional[float]:
    """Find the steepest slope in [s_min, s_hi] where velocity <= v_max AND y/D <= max_filling_ratio."""
    sol_lo = solve_partial_flow_conduit(conduit, q_design_lps, s_min, max_filling_ratio, hydraulic_formula=hydraulic_formula, temp_c=temp_c)
    if sol_lo is None or sol_lo["velocity_mps"] > v_max + 1e-6:
        return None

    lo, hi = s_min, s_hi
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        sol = solve_partial_flow_conduit(conduit, q_design_lps, mid, max_filling_ratio, hydraulic_formula=hydraulic_formula, temp_c=temp_c)
        if sol is not None and sol["velocity_mps"] <= v_max:
            lo = mid
        else:
            hi = mid
        if (hi - lo) / max(lo, 1e-6) < 1e-4:
            break
    return lo


# ==============================================================================
# 3. Branched DAG Validation & Topological Solver
# ==============================================================================

def validate_collector_network(cfg: Union[DrainageConfiguration, Mapping[str, Any]]) -> Dict[str, Any]:
    """Validate DAG topology (cycles, orphans, outfalls), hydrology, criteria, and catalog."""
    cfg = normalize_drainage_config(cfg)
    issues: List[str] = []

    proj = cfg.get("project") or {}
    if not str(proj.get("municipality") or "").strip():
        issues.append("project.municipality is required.")

    sys_type = str(cfg.get("system_type") or "stormwater").strip().lower()
    if sys_type not in VALID_SYSTEM_TYPES:
        issues.append(f"system_type must be one of {sorted(VALID_SYSTEM_TYPES)} (got {sys_type!r}).")

    if sys_type in {"stormwater", "combined"}:
        try:
            validate_hydrology_config(cfg.get("hydrology") or {})
        except ValueError as exc:
            issues.append(str(exc))

    try:
        catalog = validate_drainage_pipe_catalog(cfg.get("pipe_catalog"))
    except ValueError as exc:
        issues.append(str(exc))
        catalog = []

    crit = cfg.get("criteria") or {}
    req_crit = (
        "max_filling_ratio",
        "v_min_mps",
        "v_max_mps",
        "min_cover_m",
        "max_trench_depth_m",
        "max_invert_drop_m",
        "min_slope",
    )
    for k in req_crit:
        if not _is_finite_number(crit.get(k)):
            issues.append(f"criteria.{k} must be explicitly configured and finite.")
    if _is_finite_number(crit.get("max_filling_ratio")) and not (0.0 < float(crit["max_filling_ratio"]) <= 1.0):
        issues.append("criteria.max_filling_ratio must be in (0, 1].")
    if _is_finite_number(crit.get("v_min_mps")) and _is_finite_number(crit.get("v_max_mps")):
        if float(crit["v_min_mps"]) < 0.0 or float(crit["v_min_mps"]) >= float(crit["v_max_mps"]):
            issues.append("criteria must satisfy 0 <= v_min_mps < v_max_mps.")
    if _is_finite_number(crit.get("min_cover_m")) and float(crit["min_cover_m"]) < 0.0:
        issues.append("criteria.min_cover_m must be >= 0.")
    if _is_finite_number(crit.get("max_trench_depth_m")) and float(crit["max_trench_depth_m"]) <= 0.0:
        issues.append("criteria.max_trench_depth_m must be > 0.")
    if _is_finite_number(crit.get("max_invert_drop_m")) and float(crit["max_invert_drop_m"]) <= 0.0:
        issues.append("criteria.max_invert_drop_m must be > 0.")
    if _is_finite_number(crit.get("min_slope")) and float(crit["min_slope"]) <= 0.0:
        issues.append("criteria.min_slope must be > 0.")

    net = cfg.get("network") or {}
    nodes_raw = net.get("nodes") or []
    reaches_raw = net.get("reaches") or []
    if not nodes_raw:
        issues.append("network.nodes must contain at least 2 nodes.")
    if not reaches_raw:
        issues.append("network.reaches must contain at least 1 reach.")

    nodes_map: Dict[str, Dict[str, Any]] = {}
    outfalls: List[str] = []
    for idx, nd in enumerate(nodes_raw):
        nid = str(nd.get("id") or "").strip()
        if not nid:
            issues.append(f"network.nodes[{idx}].id is required.")
            continue
        if nid in nodes_map:
            issues.append(f"Duplicate node ID '{nid}'.")
            continue
        if not _is_finite_number(nd.get("ground_elev_m")):
            issues.append(f"Node '{nid}' requires finite ground_elev_m.")
            continue
        ntype = str(nd.get("type") or "manhole").strip().lower()
        if ntype not in {"manhole", "outfall"}:
            issues.append(f"Node '{nid}'.type must be 'manhole' or 'outfall' (got {ntype!r}).")
        if ntype == "outfall":
            outfalls.append(nid)
        # Zero-assumption runoff guard on contributing subcatchments in stormwater/combined systems
        catch_nd = nd.get("catchment") or {}
        if sys_type in {"stormwater", "combined"} and _is_finite_number(catch_nd.get("area_ha")) and float(catch_nd["area_ha"]) > 0.0:
            hydro_c = cfg.get("hydrology") or {}
            rmode = str(hydro_c.get("runoff_mode") or "").strip().lower()
            if catch_nd.get("landuse_hsg") is not None:
                try:
                    compute_composite_runoff_from_gis_landuse(
                        catch_nd["landuse_hsg"],
                        hydro_c.get("runoff_lookup_table"),
                        hydro_c.get("runoff_lookup_citation"),
                        rmode,
                    )
                except ValueError as exc:
                    issues.append(f"Node '{nid}' GIS runoff derivation failed: {exc}")
            elif rmode == "scs_cn":
                if not _is_finite_number(catch_nd.get("cn")) or not (0.0 < float(catch_nd["cn"]) <= 100.0):
                    issues.append(
                        f"Node '{nid}' (area={catch_nd['area_ha']} ha) missing verified GIS landuse_hsg or explicit manual 'cn' in (0, 100]."
                    )
            elif rmode == "rational_phi":
                if not _is_finite_number(catch_nd.get("phi")) or not (0.0 < float(catch_nd["phi"]) <= 1.0):
                    issues.append(
                        f"Node '{nid}' (area={catch_nd['area_ha']} ha) missing verified GIS landuse_hsg or explicit manual 'phi' in (0, 1]."
                    )
        nodes_map[nid] = nd

    if not outfalls:
        issues.append("network.nodes must define at least one node with type='outfall'.")

    reaches_map: Dict[str, Dict[str, Any]] = {}
    out_edges: Dict[str, List[str]] = {nid: [] for nid in nodes_map}
    in_edges: Dict[str, List[str]] = {nid: [] for nid in nodes_map}
    in_deg: Dict[str, int] = {nid: 0 for nid in nodes_map}

    for idx, rc in enumerate(reaches_raw):
        rid = str(rc.get("id") or "").strip()
        u = str(rc.get("node_from") or "").strip()
        v = str(rc.get("node_to") or "").strip()
        if not rid:
            issues.append(f"network.reaches[{idx}].id is required.")
            continue
        if rid in reaches_map:
            issues.append(f"Duplicate reach ID '{rid}'.")
            continue
        if u not in nodes_map:
            issues.append(f"Reach '{rid}' references unknown node_from '{u}'.")
            continue
        if v not in nodes_map:
            issues.append(f"Reach '{rid}' references unknown node_to '{v}'.")
            continue
        if u == v:
            issues.append(f"Self-loop detected on reach '{rid}' (node '{u}').")
            continue
        if not _is_finite_number(rc.get("length_m")) or float(rc["length_m"]) <= 0.0:
            issues.append(f"Reach '{rid}' requires finite length_m > 0.")
            continue
        reaches_map[rid] = rc
        out_edges[u].append(rid)
        in_edges[v].append(rid)
        in_deg[v] += 1

    # Branched DAG cycle check (Kahn's topological sort)
    topo_nodes: List[str] = []
    if not issues:
        q = deque(sorted(nid for nid, deg in in_deg.items() if deg == 0))
        deg_work = dict(in_deg)
        while q:
            u = q.popleft()
            topo_nodes.append(u)
            for rid in out_edges[u]:
                v = reaches_map[rid]["node_to"]
                deg_work[v] -= 1
                if deg_work[v] == 0:
                    q.append(v)
        if len(topo_nodes) != len(nodes_map):
            cyclic = sorted(nid for nid in nodes_map if nid not in set(topo_nodes))
            issues.append(f"Cycle detected in collector network DAG involving nodes: {cyclic}")

        # Outfall reachability (orphan check) via reverse BFS from outfalls
        rev_visited: Set[str] = set(outfalls)
        rq = deque(outfalls)
        while rq:
            cur = rq.popleft()
            for rid in in_edges[cur]:
                prev = reaches_map[rid]["node_from"]
                if prev not in rev_visited:
                    rev_visited.add(prev)
                    rq.append(prev)
        orphans = sorted(nid for nid in nodes_map if nid not in rev_visited)
        if orphans:
            issues.append(f"Orphan/disconnected node(s) do not drain to any outfall: {orphans}")

        # Ensure outfalls have no outgoing reaches
        bad_outfalls = [oid for oid in outfalls if out_edges[oid]]
        if bad_outfalls:
            issues.append(f"Outfall node(s) cannot have outgoing reaches: {bad_outfalls}")

    if issues:
        raise ValueError("INVALID COLLECTOR NETWORK CONFIGURATION:\n  - " + "\n  - ".join(issues))

    # Build topological reach order (upstream-to-downstream)
    topo_reaches: List[str] = []
    for nid in topo_nodes:
        for rid in out_edges[nid]:
            topo_reaches.append(rid)

    return {
        "nodes_map": nodes_map,
        "reaches_map": reaches_map,
        "out_edges": out_edges,
        "in_edges": in_edges,
        "outfalls": outfalls,
        "topo_nodes": topo_nodes,
        "topo_reaches": topo_reaches,
        "catalog": catalog,
    }


def discretize_drainage_network(
    cfg: Dict[str, Any],
    dem_sampler: Optional[Callable[[float, float], float]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Apply topological graph discretization (L_max, Delta_z_max, L_min) to a branched drainage DAG.

    Conserves total catchment area (area_ha), population, and sanitary baseflow to < 1e-9 while
    protecting outfalls and boundary outfall micro-stubs from collapse and propagating runoff
    attributes (cn / phi / landuse_hsg) onto inserted intermediate manholes.
    """
    disc_cfg = cfg.get("discretization") if isinstance(cfg.get("discretization"), dict) else (cfg.get("network") or {}).get("discretization") or {}
    l_max = disc_cfg.get("max_reach_length_m")
    dz_max = disc_cfg.get("max_elevation_step_m")
    l_min = disc_cfg.get("min_reach_length_m")

    net = cfg.get("network") or {}
    nodes_raw = net.get("nodes") or []
    reaches_raw = net.get("reaches") or []

    nodes_in: Dict[str, Dict[str, Any]] = {}
    outfall_ids: Set[str] = set()
    for nd in nodes_raw:
        nid = str(nd["id"])
        ntype = str(nd.get("type") or "manhole").strip().lower()
        if ntype == "outfall":
            outfall_ids.add(nid)
        catch = nd.get("catchment") or {}
        entry: Dict[str, Any] = {
            "type": ntype,
            "elev": float(nd["ground_elev_m"]),
            "ground_elev_m": float(nd["ground_elev_m"]),
            "area_ha": float(catch.get("area_ha", 0.0)) if _is_finite_number(catch.get("area_ha", 0.0)) else 0.0,
            "population": float(catch.get("population", 0.0)) if _is_finite_number(catch.get("population", 0.0)) else 0.0,
            "sanitary_base_lps": float(catch.get("sanitary_base_lps", 0.0)) if _is_finite_number(catch.get("sanitary_base_lps", 0.0)) else 0.0,
        }
        for opt_k in ("x", "y", "outfall_invert_m"):
            if _is_finite_number(nd.get(opt_k)):
                entry[opt_k] = float(nd[opt_k])
        for rk in ("cn", "phi"):
            if _is_finite_number(catch.get(rk)):
                entry[rk] = float(catch[rk])
        if catch.get("landuse_hsg") is not None:
            entry["landuse_hsg"] = copy.deepcopy(catch["landuse_hsg"])
        nodes_in[nid] = entry

    links_in: List[Dict[str, Any]] = []
    prot_links: Set[str] = set()
    l_min_f = float(l_min) if _is_finite_number(l_min) else None
    for rc in reaches_raw:
        rid = str(rc["id"])
        u, v = str(rc["node_from"]), str(rc["node_to"])
        ln = float(rc["length_m"])
        lk: Dict[str, Any] = {
            "id": rid,
            "from_node": u,
            "to_node": v,
            "length_m": ln,
        }
        if rc.get("coords"):
            lk["coords"] = [(float(p[0]), float(p[1])) for p in rc["coords"]]
        if rc.get("shape"):
            lk["shape"] = rc["shape"]
        if _is_finite_number(rc.get("slope_m_per_m")):
            lk["slope_m_per_m"] = float(rc["slope_m_per_m"])
        # Protect outfall-incident micro-stubs (< L_min) from collapsing while still allowing long outfall reaches (> L_max) to split
        if l_min_f is not None and ln < l_min_f and (u in outfall_ids or v in outfall_ids):
            prot_links.add(rid)
        links_in.append(lk)

    out_nodes, out_links, audit = discretize_and_simplify_network(
        nodes=nodes_in,
        links=links_in,
        max_reach_length_m=l_max,
        max_elevation_step_m=dz_max,
        min_reach_length_m=l_min,
        dem_sampler=dem_sampler,
        protected_node_ids=outfall_ids,
        protected_link_ids=prot_links,
        is_directed=True,
    )

    new_nodes_list: List[Dict[str, Any]] = []
    for nid, nd in out_nodes.items():
        ntype = str(nd.get("type") or "manhole").lower()
        nd_out: Dict[str, Any] = {
            "id": nid,
            "type": ntype,
            "ground_elev_m": round(float(nd.get("ground_elev_m", nd["elev"])), 4),
        }
        for opt_k in ("x", "y", "outfall_invert_m"):
            if _is_finite_number(nd.get(opt_k)):
                nd_out[opt_k] = float(nd[opt_k])
        if ntype != "outfall":
            catch_out: Dict[str, Any] = {
                "area_ha": float(nd.get("area_ha", 0.0)),
                "population": float(nd.get("population", 0.0)),
                "sanitary_base_lps": float(nd.get("sanitary_base_lps", 0.0)),
            }
            for rk in ("cn", "phi"):
                if _is_finite_number(nd.get(rk)):
                    catch_out[rk] = float(nd[rk])
            if nd.get("landuse_hsg") is not None:
                catch_out["landuse_hsg"] = copy.deepcopy(nd["landuse_hsg"])
            nd_out["catchment"] = catch_out
        new_nodes_list.append(nd_out)

    new_reaches_list: List[Dict[str, Any]] = []
    for lk in out_links:
        rc_out: Dict[str, Any] = {
            "id": str(lk["id"]),
            "node_from": str(lk["from_node"]),
            "node_to": str(lk["to_node"]),
            "length_m": float(lk["length_m"]),
        }
        if lk.get("shape"):
            rc_out["shape"] = lk["shape"]
        if _is_finite_number(lk.get("slope_m_per_m")):
            rc_out["slope_m_per_m"] = float(lk["slope_m_per_m"])
        if lk.get("coords"):
            rc_out["coords"] = list(lk["coords"])
        new_reaches_list.append(rc_out)

    new_cfg = copy.deepcopy(cfg)
    new_cfg["network"] = {**new_cfg.get("network", {}), "nodes": new_nodes_list, "reaches": new_reaches_list}
    return new_cfg, audit


def solve_collector_network(
    cfg: Union[DrainageConfiguration, Mapping[str, Any]],
    wds_bridge: Optional[Dict[str, Any]] = None,
    dem_sampler: Optional[Callable[[float, float], float]] = None,
) -> Dict[str, Any]:
    """Run upstream-to-downstream DAG hydrology, sanitary accumulation, conduit sizing & drop-manhole design."""
    cfg = normalize_drainage_config(cfg)
    dag = validate_collector_network(cfg)
    discretization_audit: Optional[Dict[str, Any]] = None
    disc_cfg = cfg.get("discretization") if isinstance(cfg.get("discretization"), dict) else (cfg.get("network") or {}).get("discretization")
    work_cfg = cfg
    if is_discretization_enabled(disc_cfg):
        work_cfg, discretization_audit = discretize_drainage_network(cfg, dem_sampler=dem_sampler)
        dag = validate_collector_network(work_cfg)
    nodes_map = dag["nodes_map"]
    reaches_map = dag["reaches_map"]
    in_edges = dag["in_edges"]
    out_edges = dag["out_edges"]
    topo_nodes = dag["topo_nodes"]
    topo_reaches = dag["topo_reaches"]
    catalog = dag["catalog"]

    sys_type = str(work_cfg.get("system_type") or "stormwater").strip().lower()
    hydro_cfg = work_cfg.get("hydrology") or {}
    crit = work_cfg["criteria"]
    san_cfg = work_cfg.get("sanitary") or {}

    max_fill = float(crit["max_filling_ratio"])
    v_min = float(crit["v_min_mps"])
    v_dwf_min = float(crit.get("v_dwf_min_mps", v_min))
    prefer_dwf = bool(crit.get("prefer_dwf_self_cleansing", False))
    v_max = float(crit["v_max_mps"])
    min_cover = float(crit["min_cover_m"])
    max_trench = float(crit["max_trench_depth_m"])
    max_drop = float(crit["max_invert_drop_m"])
    min_slope = float(crit["min_slope"])
    max_slope_raw = crit.get("max_slope")
    max_slope: Optional[float] = (
        float(max_slope_raw)
        if (max_slope_raw is not None and _is_finite_number(max_slope_raw) and float(max_slope_raw) > min_slope)
        else None
    )
    hydraulic_formula = str(crit.get("hydraulic_formula") or "manning_strickler").strip().lower()
    if hydraulic_formula not in {"manning_strickler", "colebrook_white"}:
        raise ValueError(
            f"criteria.hydraulic_formula must be 'manning_strickler' or 'colebrook_white' (got {hydraulic_formula!r})."
        )
    water_temp_c = float(crit.get("water_temp_c", 20.0)) if _is_finite_number(crit.get("water_temp_c", 20.0)) else 20.0
    t_entry = float(hydro_cfg.get("entry_time_min", 5.0)) if sys_type in {"stormwater", "combined"} else 0.0
    wave_celerity_factor = float(hydro_cfg.get("wave_celerity_factor", 1.0)) if sys_type in {"stormwater", "combined"} else 1.0
    san_peak_k = float(san_cfg.get("peak_factor", 1.50))

    # Allocate WDS bridged sanitary flow across contributing catchments if provided
    node_local_san_avg: Dict[str, float] = {}
    node_local_san_peak: Dict[str, float] = {}
    if wds_bridge and wds_bridge.get("enabled"):
        pop_weights = {
            nid: float((nd.get("catchment") or {}).get("population", 0.0))
            for nid, nd in nodes_map.items()
            if nd.get("type", "manhole").lower() != "outfall"
        }
        wds_nodal_w = wds_bridge.get("wds_nodal_weights") or {}
        matched_wds_w = {
            nid: float(wds_nodal_w.get(nid, 0.0))
            for nid in pop_weights
        }
        if sum(pop_weights.values()) > 0.0:
            w_map = pop_weights
        elif sum(matched_wds_w.values()) > 0.0:
            w_map = matched_wds_w
        else:
            area_weights = {
                nid: float((nd.get("catchment") or {}).get("area_ha", 0.0))
                for nid, nd in nodes_map.items()
                if nd.get("type", "manhole").lower() != "outfall"
            }
            w_map = area_weights if sum(area_weights.values()) > 0.0 else {nid: 1.0 for nid in pop_weights}
        w_tot = sum(w_map.values())
        for nid in nodes_map:
            if nid in w_map and w_tot > 0.0:
                share = w_map[nid] / w_tot
                node_local_san_avg[nid] = wds_bridge["q_san_avg_lps"] * share
                node_local_san_peak[nid] = wds_bridge["q_san_peak_lps"] * share
            else:
                node_local_san_avg[nid] = 0.0
                node_local_san_peak[nid] = 0.0
    else:
        for nid, nd in nodes_map.items():
            catch = nd.get("catchment") or {}
            q_loc = float(catch.get("sanitary_base_lps", 0.0))
            if q_loc == 0.0 and _is_finite_number(catch.get("population")) and _is_finite_number(san_cfg.get("per_capita_return_lpd")):
                q_loc = float(catch["population"]) * float(san_cfg["per_capita_return_lpd"]) / 86400.0
            node_local_san_avg[nid] = q_loc
            node_local_san_peak[nid] = q_loc * san_peak_k

    # Cumulative hydrological & hydraulic state per node
    # Each catchment's (area_ha, cn, phi) is carried downstream so SCS-CN / Rational phi is exact at every reach's t_c!
    node_catchments_cum: Dict[str, List[Dict[str, Any]]] = {}
    node_area_cum: Dict[str, float] = {}
    node_san_avg_cum: Dict[str, float] = {}
    node_san_peak_cum: Dict[str, float] = {}
    node_tc_in: Dict[str, float] = {}
    node_longest_path: Dict[str, List[str]] = {}
    node_invert_elev: Dict[str, float] = {}
    node_crown_elev: Dict[str, float] = {}

    reach_results: Dict[str, Dict[str, Any]] = {}
    drop_manholes: List[Dict[str, Any]] = []
    velocity_advisories: List[Dict[str, Any]] = []
    dwf_velocity_advisories: List[Dict[str, Any]] = []

    def _compute_storm_flow_at_tc(catch_list: List[Dict[str, Any]], tc_min: float) -> Tuple[float, Dict[str, Any], float, float]:
        idf = compute_rainfall_intensity_mm_hr(hydro_cfg, tc_min)
        p_mm = idf["rainfall_depth_mm"]
        i_mm_hr = idf["intensity_mm_hr"]
        sum_phi_a = 0.0
        sum_a = 0.0
        for c in catch_list:
            a_ha = float(c["area_ha"])
            if a_ha <= 0.0:
                continue
            ro = compute_effective_runoff(
                hydro_cfg,
                p_mm,
                cn=c.get("cn"),
                phi=c.get("phi"),
                landuse_hsg=c.get("landuse_hsg"),
            )
            sum_phi_a += ro["phi_eff"] * a_ha
            sum_a += a_ha
        phi_weighted = (sum_phi_a / sum_a) if sum_a > 0.0 else 0.0
        # Q_storm (L/s) = (sum(phi_j * A_j) * i_mm_hr / 360) * 1000
        q_storm_lps = (sum_phi_a * i_mm_hr / 360.0) * 1000.0
        return q_storm_lps, idf, sum_phi_a, phi_weighted

    # Process nodes and their outgoing reaches strictly in topological upstream -> downstream order
    for u in topo_nodes:
        nd = nodes_map[u]
        catch_u = nd.get("catchment") or {}
        local_list: List[Dict[str, Any]] = []
        if float(catch_u.get("area_ha", 0.0)) > 0.0:
            local_list.append({
                "node_id": u,
                "area_ha": float(catch_u["area_ha"]),
                "cn": catch_u.get("cn"),
                "phi": catch_u.get("phi"),
                "landuse_hsg": catch_u.get("landuse_hsg"),
            })

        # Accumulate from all upstream converging reaches into node u
        incoming_rids = in_edges[u]
        cum_list = list(local_list)
        san_avg = node_local_san_avg[u]
        san_peak = node_local_san_peak[u]
        tc_max = t_entry
        best_path = [u]

        for rid_in in incoming_rids:
            r_in = reach_results[rid_in]
            u_prev = reaches_map[rid_in]["node_from"]
            cum_list.extend(node_catchments_cum[u_prev])
            san_avg += r_in["q_san_avg_lps"]
            san_peak += r_in["q_san_peak_lps"]
            if r_in["tc_out_min"] > tc_max:
                tc_max = r_in["tc_out_min"]
                best_path = node_longest_path[u_prev] + [u]

        node_catchments_cum[u] = cum_list
        node_area_cum[u] = round(sum(c["area_ha"] for c in cum_list), 5)
        node_san_avg_cum[u] = san_avg
        node_san_peak_cum[u] = san_peak
        node_tc_in[u] = tc_max
        node_longest_path[u] = best_path

        # Determine outgoing crown/invert elevation floor at node u
        z_ground_u = float(nd["ground_elev_m"])
        if incoming_rids:
            # Lowest arriving conduit invert / crown determines non-backwater invert ceiling at node u
            arriving_invs = [reach_results[rid_in]["invert_dn_m"] for rid_in in incoming_rids]
            arriving_crowns = [reach_results[rid_in]["crown_dn_m"] for rid_in in incoming_rids]
            min_arr_inv = min(arriving_invs)
            min_arr_crown = min(arriving_crowns)

            # Check for converging-branch invert drops exceeding max_invert_drop_m
            for rid_in in incoming_rids:
                r_in = reach_results[rid_in]
                drop_diff = r_in["invert_dn_m"] - min_arr_inv
                if drop_diff > max_drop + 1e-6:
                    drop_manholes.append({
                        "node_id": u,
                        "reach_id": rid_in,
                        "upstream_invert_m": round(r_in["invert_dn_m"], 3),
                        "downstream_invert_m": round(min_arr_inv, 3),
                        "drop_height_m": round(drop_diff, 3),
                        "trench_depth_m": round(z_ground_u - min_arr_inv, 3),
                        "reason": "converging_branch_invert_drop",
                    })
            node_invert_elev[u] = min_arr_inv
            node_crown_elev[u] = min(min_arr_crown, z_ground_u - min_cover)
        else:
            # Headwater node: crown sits at minimum cover below ground
            node_crown_elev[u] = z_ground_u - min_cover
            node_invert_elev[u] = z_ground_u - min_cover - catalog[0]["outer_height_m"]

        # Size every outgoing reach from node u
        for rid in out_edges[u]:
            rc = reaches_map[rid]
            v_node = rc["node_to"]
            length_m = float(rc["length_m"])
            z_ground_v = float(nodes_map[v_node]["ground_elev_m"])
            req_shape = str(rc.get("shape") or "").strip().lower() or None
            eligible_cat = [c for c in catalog if (req_shape is None or c["shape"] == req_shape)]
            if not eligible_cat:
                raise ValueError(f"Reach '{rid}' requires shape='{req_shape}', which is absent from pipe_catalog.")

            # Fixed-point iteration over t_c_out -> i(t_c) -> Q_design -> conduit selection -> v_k
            tc_eval = tc_max
            selected: Optional[Dict[str, Any]] = None
            hyd_sol: Optional[Dict[str, Any]] = None
            idf_res: Dict[str, Any] = {}
            q_storm_lps = 0.0
            sum_phi_a = 0.0
            phi_w = 0.0
            slope_used = min_slope
            inv_up = node_invert_elev[u]
            inv_dn = inv_up - min_slope * length_m
            drop_at_dn = 0.0
            drop_reason: Optional[str] = None

            for _ in range(12):
                if sys_type in {"stormwater", "combined"}:
                    q_storm_lps, idf_res, sum_phi_a, phi_w = _compute_storm_flow_at_tc(cum_list, tc_eval)
                else:
                    q_storm_lps = 0.0
                    idf_res = {"intensity_mm_hr": 0.0, "rainfall_depth_mm": 0.0, "method": "sanitary_only"}
                    sum_phi_a, phi_w = 0.0, 0.0

                q_design_lps = q_storm_lps + (san_peak if sys_type in {"sanitary", "combined"} else 0.0)

                # Choose smallest catalog conduit & hydraulically compliant slope
                best_choice = None
                for cand in eligible_cat:
                    # Crown-matched upstream invert (never above lowest incoming invert or min cover)
                    cand_inv_up = min(
                        z_ground_u - min_cover - cand["outer_height_m"],
                        node_crown_elev[u] - cand["outer_height_m"],
                        node_invert_elev[u],
                    ) if incoming_rids else (z_ground_u - min_cover - cand["outer_height_m"])

                    outfall_inv_cfg = nodes_map[v_node].get("outfall_invert_m")
                    if _is_finite_number(outfall_inv_cfg):
                        target_inv_dn = float(outfall_inv_cfg)
                    else:
                        target_inv_dn = z_ground_v - min_cover - cand["outer_height_m"]

                    if _is_finite_number(rc.get("slope_m_per_m")):
                        s_nat = max(float(rc["slope_m_per_m"]), min_slope)
                    else:
                        s_nat = max((cand_inv_up - target_inv_dn) / length_m, min_slope)

                    cand_drop = 0.0
                    cand_drop_reason = None
                    if max_slope is not None and s_nat > max_slope + 1e-9:
                        s_nat = max_slope
                        cand_drop = max((cand_inv_up - s_nat * length_m) - target_inv_dn, 0.0)
                        if cand_drop > max_drop + 1e-6:
                            cand_drop_reason = "max_slope_exceeded_drop"

                    sol_nat = solve_partial_flow_conduit(
                        cand, q_design_lps, s_nat, max_fill,
                        hydraulic_formula=hydraulic_formula, temp_c=water_temp_c,
                    )
                    if sol_nat is None:
                        continue

                    s_final = s_nat
                    sol_final = sol_nat

                    # Steep terrain velocity cap -> flatten conduit slope and insert drop manhole at downstream node
                    if sol_nat["velocity_mps"] > v_max + 1e-6:
                        s_cap = _max_velocity_compliant_slope(
                            cand, q_design_lps, v_max, max_fill, min_slope, s_nat,
                            hydraulic_formula=hydraulic_formula, temp_c=water_temp_c,
                        )
                        if s_cap is None:
                            continue
                        s_final = s_cap
                        sol_final = solve_partial_flow_conduit(
                            cand, q_design_lps, s_final, max_fill,
                            hydraulic_formula=hydraulic_formula, temp_c=water_temp_c,
                        )
                        assert sol_final is not None
                        cand_inv_dn = cand_inv_up - s_final * length_m
                        if cand_inv_dn > target_inv_dn:
                            cand_drop = cand_inv_dn - target_inv_dn
                            if cand_drop > max_drop + 1e-6:
                                cand_drop_reason = "steep_slope_velocity_cap_drop"
                    else:
                        cand_inv_dn = cand_inv_up - s_final * length_m

                    # Enforce minimum cover at downstream node
                    if (z_ground_v - (cand_inv_dn + cand["outer_height_m"])) < min_cover - 1e-4:
                        # Steepen to respect minimum cover at downstream node if velocity & max_slope allow
                        s_cov = (cand_inv_up - (z_ground_v - min_cover - cand["outer_height_m"])) / length_m
                        if s_cov > s_final:
                            sol_cov = (
                                solve_partial_flow_conduit(
                                    cand, q_design_lps, s_cov, max_fill,
                                    hydraulic_formula=hydraulic_formula, temp_c=water_temp_c,
                                )
                                if (max_slope is None or s_cov <= max_slope + 1e-9)
                                else None
                            )
                            if sol_cov is not None and sol_cov["velocity_mps"] <= v_max + 1e-6:
                                s_final = s_cov
                                sol_final = sol_cov
                                cand_inv_dn = cand_inv_up - s_final * length_m
                            else:
                                # Steep slope / max_slope drop manhole: shift the vertical drop
                                # to the upstream shaft so the conduit remains buried (>= min_cover)
                                # along its full length at the compliant slope s_final.
                                dropped_inv_up = target_inv_dn + s_final * length_m
                                if dropped_inv_up < cand_inv_up:
                                    up_drop = cand_inv_up - dropped_inv_up
                                    cand_inv_up = dropped_inv_up
                                    cand_inv_dn = target_inv_dn
                                    cand_drop = max(cand_drop, up_drop)
                                    if up_drop > max_drop + 1e-6 and cand_drop_reason is None:
                                        cand_drop_reason = "steep_slope_velocity_cap_drop"
                                else:
                                    cand_inv_dn = cand_inv_up - s_final * length_m

                    # Check maximum trench depth threshold
                    trench_dn = z_ground_v - cand_inv_dn
                    if trench_dn > max_trench + 1e-6 and cand_drop_reason is None:
                        cand_drop_reason = "max_trench_depth_exceeded"
                        cand_drop = max(cand_drop, trench_dn - max_trench)

                    best_choice = (cand, sol_final, s_final, cand_inv_up, cand_inv_dn, cand_drop, cand_drop_reason)
                    break

                if best_choice is None:
                    raise ValueError(
                        f"Pipe catalog exhausted on reach '{rid}' (Q_design={q_design_lps:.2f} L/s): "
                        f"no catalog conduit satisfies y/D <= {max_fill} and v <= {v_max} m/s."
                    )

                selected, hyd_sol, slope_used, inv_up, inv_dn, drop_at_dn, drop_reason = best_choice
                if sys_type in {"stormwater", "combined"} and hyd_sol["velocity_mps"] > 0.0:
                    tc_next = compute_reach_tc_min(
                        tc_max,
                        length_m,
                        hyd_sol["velocity_mps"],
                        wave_celerity_factor=wave_celerity_factor,
                    )
                    # Use tc_max (inflow concentration time) to size this reach; pass tc_out downstream
                    # Standard Rational Method uses t_c at the point of design (upstream tc_max + optional reach routing)
                    # Here we evaluate at tc_max (entry + longest upstream path to node u) and compute tc_out for downstream!
                    tc_out = tc_next
                    break
                else:
                    tc_out = tc_max
                    break

            assert selected is not None and hyd_sol is not None
            crown_up = inv_up + selected["outer_height_m"]
            crown_dn = inv_dn + selected["outer_height_m"]
            cover_up = z_ground_u - crown_up
            cover_dn = z_ground_v - crown_dn
            trench_up = z_ground_u - inv_up
            trench_dn = z_ground_v - inv_dn

            # Update upstream headwater invert to match selected conduit
            if not incoming_rids:
                node_invert_elev[u] = inv_up

            # Record drop manhole if triggered by steep velocity cap or deep trench
            node_dn_out_inv = inv_dn
            if drop_reason in {"steep_slope_velocity_cap_drop", "max_slope_exceeded_drop"} and drop_at_dn > max_drop:
                # If the conduit already landed at/below target downstream cover via an upstream shaft drop,
                # keep node_dn_out_inv == inv_dn; otherwise apply the remaining vertical drop at v_node.
                target_dn_chk = z_ground_v - min_cover - selected["outer_height_m"]
                if inv_dn > target_dn_chk + 1e-4:
                    node_dn_out_inv = inv_dn - drop_at_dn
                    drop_up_inv = inv_dn
                    drop_dn_inv = node_dn_out_inv
                else:
                    drop_up_inv = inv_up + drop_at_dn
                    drop_dn_inv = inv_up
                drop_manholes.append({
                    "node_id": v_node,
                    "upstream_node_id": u,
                    "reach_id": rid,
                    "upstream_invert_m": round(drop_up_inv, 3),
                    "downstream_invert_m": round(drop_dn_inv, 3),
                    "drop_height_m": round(drop_at_dn, 3),
                    "trench_depth_m": round(z_ground_v - node_dn_out_inv, 3),
                    "reason": drop_reason,
                })
            elif drop_reason == "max_trench_depth_exceeded":
                drop_manholes.append({
                    "node_id": v_node,
                    "reach_id": rid,
                    "upstream_invert_m": round(inv_up, 3),
                    "downstream_invert_m": round(inv_dn, 3),
                    "drop_height_m": round(drop_at_dn, 3),
                    "trench_depth_m": round(trench_dn, 3),
                    "reason": drop_reason,
                })

            v_self_clean_ok = (hyd_sol["velocity_mps"] >= v_min - 1e-6) or (q_design_lps == 0.0)
            if not v_self_clean_ok:
                velocity_advisories.append({
                    "reach_id": rid,
                    "velocity_mps": hyd_sol["velocity_mps"],
                    "v_min_mps": v_min,
                    "note": "Velocity below v_min self-cleansing threshold; schedule flushing or steepen reach.",
                })

            # Dry-weather flow (DWF) self-cleansing & boundary shear check (Butler et al. / Becciu & Paoletti)
            dwf_q_lps = san_avg if sys_type in {"sanitary", "combined"} else 0.0
            dwf_sol = solve_partial_flow_conduit(selected, dwf_q_lps, slope_used, 1.0) if dwf_q_lps > 0.0 else None
            dwf_fill = dwf_sol["filling_ratio"] if dwf_sol is not None else 0.0
            dwf_depth_m = dwf_sol["depth_m"] if dwf_sol is not None else 0.0
            dwf_vel_mps = dwf_sol["velocity_mps"] if dwf_sol is not None else 0.0
            dwf_shear_pa = dwf_sol["shear_stress_pa"] if dwf_sol is not None else 0.0
            storm_shear_pa = float(hyd_sol.get("shear_stress_pa", 0.0))
            dwf_clean_ok = (dwf_q_lps == 0.0) or (dwf_vel_mps >= v_dwf_min - 1e-6)
            if not dwf_clean_ok:
                dwf_velocity_advisories.append({
                    "reach_id": rid,
                    "dwf_q_lps": round(dwf_q_lps, 3),
                    "dwf_velocity_mps": dwf_vel_mps,
                    "dwf_shear_stress_pa": dwf_shear_pa,
                    "v_dwf_min_mps": v_dwf_min,
                    "shape": selected["shape"],
                    "note": "DWF velocity below self-cleansing threshold; consider egg-shaped section or flushing.",
                })

            reach_results[rid] = {
                "reach_id": rid,
                "node_from": u,
                "node_to": v_node,
                "length_m": round(length_m, 2),
                "coords": (
                    [[round(float(pt[0]), 3), round(float(pt[1]), 3)] for pt in reaches_map[rid]["coords"]]
                    if reaches_map[rid].get("coords")
                    else None
                ),
                "area_cum_ha": round(node_area_cum[u], 4),
                "weighted_phi_area_ha": round(sum_phi_a, 4),
                "phi_eff_weighted": round(phi_w, 4),
                "tc_in_min": round(tc_max, 3),
                "tc_out_min": round(tc_out, 3),
                "intensity_mm_hr": round(idf_res.get("intensity_mm_hr", 0.0), 3),
                "rainfall_depth_mm": round(idf_res.get("rainfall_depth_mm", 0.0), 3),
                "idf_method": idf_res.get("method"),
                "subhourly_beta": idf_res.get("subhourly_beta"),
                "regional_preset": idf_res.get("regional_preset"),
                "saf_applied": idf_res.get("saf_applied", 1.0),
                "saf_preset": idf_res.get("saf_preset", "none"),
                "h_1h_raw_mm": idf_res.get("h_1h_raw_mm"),
                "h_1h_adjusted_mm": idf_res.get("h_1h_adjusted_mm"),
                "p60_med_raw_mm": idf_res.get("p60_med_raw_mm"),
                "p60_med_adjusted_mm": idf_res.get("p60_med_adjusted_mm"),
                "p60_med_source": idf_res.get("p60_med_source"),
                "hydrology_advisories": list(idf_res.get("advisories") or []),
                "q_storm_lps": round(q_storm_lps, 3),
                "q_san_avg_lps": round(san_avg, 3),
                "q_san_peak_lps": round(san_peak, 3),
                "q_design_lps": round(q_design_lps, 3),
                "conduit_label": selected["label"],
                "shape": selected["shape"],
                "di_mm": selected["di_mm"],
                "width_mm": selected["width_mm"],
                "height_mm": selected["height_mm"],
                "material": selected["material"],
                "manning_n": selected["manning_n"],
                "strickler_ks": selected["strickler_ks"],
                "slope_m_per_m": round(slope_used, 6),
                "filling_ratio": hyd_sol["filling_ratio"],
                "depth_m": hyd_sol["depth_m"],
                "velocity_mps": hyd_sol["velocity_mps"],
                "storm_shear_stress_pa": storm_shear_pa,
                "dwf_q_lps": round(dwf_q_lps, 3),
                "dwf_filling_ratio": dwf_fill,
                "dwf_depth_m": dwf_depth_m,
                "dwf_velocity_mps": dwf_vel_mps,
                "dwf_shear_stress_pa": dwf_shear_pa,
                "dwf_self_cleansing_pass": dwf_clean_ok,
                "q_full_lps": hyd_sol["q_full_lps"],
                "v_full_mps": hyd_sol["v_full_mps"],
                "invert_up_m": round(inv_up, 3),
                "invert_dn_m": round(inv_dn, 3),
                "node_dn_invert_m": round(node_dn_out_inv, 3),
                "crown_up_m": round(crown_up, 3),
                "crown_dn_m": round(crown_dn, 3),
                "cover_up_m": round(cover_up, 3),
                "cover_dn_m": round(cover_dn, 3),
                "trench_up_m": round(trench_up, 3),
                "trench_dn_m": round(trench_dn, 3),
                "drop_manhole_inserted": drop_reason is not None,
                "drop_height_m": round(drop_at_dn, 3) if drop_reason else 0.0,
                "self_cleansing_pass": v_self_clean_ok,
                "velocity_max_pass": hyd_sol["velocity_mps"] <= v_max + 1e-6,
                "filling_ratio_pass": hyd_sol["filling_ratio"] <= max_fill + 1e-6,
                "cover_pass": (cover_up >= min_cover - 1e-3) and (cover_dn >= min_cover - 1e-3),
            }

    # Finalize node summary table (accounting for drop manholes at downstream ends)
    node_summary: Dict[str, Dict[str, Any]] = {}
    for nid in topo_nodes:
        nd = nodes_map[nid]
        in_rids = in_edges[nid]
        if in_rids:
            final_inv = min(reach_results[r]["node_dn_invert_m"] for r in in_rids)
            if out_edges[nid]:
                final_inv = min(final_inv, min(reach_results[r]["invert_up_m"] for r in out_edges[nid]))
        else:
            final_inv = min(reach_results[r]["invert_up_m"] for r in out_edges[nid]) if out_edges[nid] else float(nd["ground_elev_m"]) - min_cover
        node_summary[nid] = {
            "id": nid,
            "type": str(nd.get("type") or "manhole").lower(),
            "x": round(float(nd["x"]), 3) if _is_finite_number(nd.get("x")) else None,
            "y": round(float(nd["y"]), 3) if _is_finite_number(nd.get("y")) else None,
            "ground_elev_m": round(float(nd["ground_elev_m"]), 3),
            "invert_elev_m": round(final_inv, 3),
            "manhole_depth_m": round(float(nd["ground_elev_m"]) - final_inv, 3),
            "area_cum_ha": round(node_area_cum[nid], 4),
            "tc_min": round(node_tc_in[nid], 3),
            "longest_upstream_path": node_longest_path[nid],
            "local_san_avg_lps": round(node_local_san_avg[nid], 4),
            "local_san_peak_lps": round(node_local_san_peak[nid], 4),
            "cum_san_peak_lps": round(node_san_peak_cum[nid], 4),
        }

    ordered_reaches = [reach_results[rid] for rid in topo_reaches]
    hyd_adv_map: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for r in ordered_reaches:
        for adv in r.get("hydrology_advisories") or []:
            key = (str(adv.get("code")), str(adv.get("metric")), str(adv.get("valid_range")))
            if key not in hyd_adv_map:
                entry = dict(adv)
                entry["affected_reaches"] = [r["reach_id"]]
                hyd_adv_map[key] = entry
            else:
                if r["reach_id"] not in hyd_adv_map[key]["affected_reaches"]:
                    hyd_adv_map[key]["affected_reaches"].append(r["reach_id"])
    hydrology_advisories = list(hyd_adv_map.values())

    first_storm_reach = next((r for r in ordered_reaches if r.get("idf_method") not in {None, "sanitary_only"}), None)
    hydrology_provenance: Dict[str, Any] = {
        "idf_mode": str(hydro_cfg.get("idf_mode") or "N/A"),
        "wave_celerity_factor": round(wave_celerity_factor, 4),
        "idf_method": first_storm_reach.get("idf_method") if first_storm_reach else None,
        "regional_preset": first_storm_reach.get("regional_preset") if first_storm_reach else None,
        "subhourly_beta": first_storm_reach.get("subhourly_beta") if first_storm_reach else None,
        "saf_preset": first_storm_reach.get("saf_preset", "none") if first_storm_reach else "none",
        "saf_applied": first_storm_reach.get("saf_applied", 1.0) if first_storm_reach else 1.0,
        "h_1h_raw_mm": first_storm_reach.get("h_1h_raw_mm") if first_storm_reach else None,
        "h_1h_adjusted_mm": first_storm_reach.get("h_1h_adjusted_mm") if first_storm_reach else None,
        "p60_med_raw_mm": first_storm_reach.get("p60_med_raw_mm") if first_storm_reach else None,
        "p60_med_adjusted_mm": first_storm_reach.get("p60_med_adjusted_mm") if first_storm_reach else None,
        "p60_med_source": first_storm_reach.get("p60_med_source") if first_storm_reach else None,
    }

    outfall_totals = {
        oid: {
            "area_cum_ha": node_summary[oid]["area_cum_ha"],
            "tc_max_min": node_summary[oid]["tc_min"],
            "longest_path": node_summary[oid]["longest_upstream_path"],
            "peak_discharge_lps": round(sum(reach_results[r]["q_design_lps"] for r in in_edges[oid]), 3),
        }
        for oid in dag["outfalls"]
    }

    return {
        "system_type": sys_type,
        "wds_bridge": wds_bridge or {"enabled": False},
        "discretization_audit": discretization_audit,
        "topological_node_order": topo_nodes,
        "topological_reach_order": topo_reaches,
        "nodes": node_summary,
        "reaches": ordered_reaches,
        "drop_manholes": drop_manholes,
        "velocity_advisories": velocity_advisories,
        "dwf_velocity_advisories": dwf_velocity_advisories,
        "hydrology_advisories": hydrology_advisories,
        "hydrology_provenance": hydrology_provenance,
        "wave_celerity_factor": round(wave_celerity_factor, 4),
        "outfall_summary": outfall_totals,
        "all_filling_pass": all(r["filling_ratio_pass"] for r in ordered_reaches),
        "all_vmax_pass": all(r["velocity_max_pass"] for r in ordered_reaches),
        "all_self_cleansing_pass": all(r["self_cleansing_pass"] for r in ordered_reaches),
        "all_dwf_self_cleansing_pass": all(r["dwf_self_cleansing_pass"] for r in ordered_reaches),
        "prefer_dwf_self_cleansing": prefer_dwf,
        "all_cover_pass": all(r["cover_pass"] for r in ordered_reaches),
    }


def compare_circular_vs_egg_dwf(cfg: Union[DrainageConfiguration, Mapping[str, Any]]) -> Dict[str, Any]:
    """Compare Circular vs Egg-Shaped (Ovoidale) collector hydraulics & DWF self-cleansing side by side."""
    base_cfg = normalize_drainage_config(cfg)
    raw_cat = list(base_cfg.get("pipe_catalog") or [])
    ks_default = 80.0
    n_default = 0.0125
    mat_circ = "Reinforced Concrete"
    mat_egg = "Reinforced Concrete (Ovoidale)"
    if raw_cat:
        ks_raw = raw_cat[0].get("strickler_ks")
        n_raw = raw_cat[0].get("manning_n")
        if _is_finite_number(ks_raw) and float(ks_raw) > 0.0:
            ks_default = float(ks_raw)
            n_default = 1.0 / ks_default
        elif _is_finite_number(n_raw) and float(n_raw) > 0.0:
            n_default = float(n_raw)
            ks_default = 1.0 / n_default

    circ_cat = [
        {"label": f"DN{d}", "shape": "circular", "dn_mm": float(d), "di_mm": float(d), "wall_thickness_mm": round(0.095 * d, 1), "strickler_ks": ks_default, "manning_n": n_default, "material": mat_circ}
        for d in (400, 500, 600, 800, 1000, 1200, 1400, 1600, 1800, 2000, 2200, 2400)
    ]
    egg_cat = [
        {"label": f"EGG_{w}x{h}", "shape": "egg", "width_mm": float(w), "height_mm": float(h), "wall_thickness_mm": round(0.075 * h, 1), "strickler_ks": ks_default, "manning_n": n_default, "material": mat_egg}
        for w, h in ((400, 600), (500, 750), (600, 900), (800, 1200), (1000, 1500), (1200, 1800), (1400, 2100), (1600, 2400), (1800, 2700))
    ]

    cfg_c = copy.deepcopy(base_cfg)
    cfg_c["pipe_catalog"] = circ_cat
    res_c = solve_collector_network(cfg_c)

    cfg_e = copy.deepcopy(base_cfg)
    cfg_e["pipe_catalog"] = egg_cat
    res_e = solve_collector_network(cfg_e)

    def _summarize(sol: Dict[str, Any]) -> Dict[str, Any]:
        reaches = sol["reaches"]
        n_r = len(reaches) or 1
        dwf_vels = [float(r.get("dwf_velocity_mps", 0.0)) for r in reaches]
        dwf_depths = [float(r.get("dwf_depth_m", 0.0)) for r in reaches]
        dwf_shears = [float(r.get("dwf_shear_stress_pa", 0.0)) for r in reaches]
        dwf_pass_n = sum(1 for r in reaches if r.get("dwf_self_cleansing_pass"))
        return {
            "reach_count": len(reaches),
            "dwf_pass_count": dwf_pass_n,
            "dwf_pass_ratio": round(dwf_pass_n / n_r, 3),
            "avg_dwf_velocity_mps": round(sum(dwf_vels) / n_r, 3),
            "min_dwf_velocity_mps": round(min(dwf_vels) if dwf_vels else 0.0, 3),
            "avg_dwf_depth_m": round(sum(dwf_depths) / n_r, 4),
            "avg_dwf_shear_stress_pa": round(sum(dwf_shears) / n_r, 3),
            "reaches": [
                {
                    "reach_id": r["reach_id"],
                    "conduit": r["conduit_label"],
                    "dwf_q_lps": r["dwf_q_lps"],
                    "dwf_depth_m": r["dwf_depth_m"],
                    "dwf_velocity_mps": r["dwf_velocity_mps"],
                    "dwf_shear_stress_pa": r["dwf_shear_stress_pa"],
                    "dwf_pass": r["dwf_self_cleansing_pass"],
                }
                for r in reaches
            ],
        }

    sum_c = _summarize(res_c)
    sum_e = _summarize(res_e)
    return {
        "circular": sum_c,
        "egg": sum_e,
        "egg_velocity_gain_mps": round(sum_e["avg_dwf_velocity_mps"] - sum_c["avg_dwf_velocity_mps"], 3),
        "egg_shear_gain_pa": round(sum_e["avg_dwf_shear_stress_pa"] - sum_c["avg_dwf_shear_stress_pa"], 3),
    }


def sync_wds_junctions_to_drainage_network(
    model: Mapping[str, Any],
    total_population: float,
) -> Optional[Dict[str, Any]]:
    """Derive street-aligned drainage manholes, terminal outfall & reaches from a Baseline Network."""
    raw_junctions = model.get("junctions") or {}
    if not isinstance(raw_junctions, Mapping):
        return None

    aux_suffixes = ("_V", "_DS_V", "_V0", "_V1", "_V2")
    junctions: Dict[str, Any] = {
        str(k): v
        for k, v in raw_junctions.items()
        if not str(k).endswith(aux_suffixes) and str(k) != "INFLOW_NODE"
    }
    if len(junctions) < 2:
        return None

    coords_wds = model.get("coordinates") or {}
    verts_wds = model.get("vertices") or {}
    pipes_wds = model.get("pipes") or {}

    # Try building a street-aligned downhill spanning tree directly on OSM street pipes
    street_adj: Dict[str, List[Tuple[str, float, List[Tuple[float, float]]]]] = {jid: [] for jid in junctions}
    if isinstance(pipes_wds, Mapping) and pipes_wds:
        for pid, p in pipes_wds.items():
            if str(p.get("status", "Open")).strip().upper() == "CLOSED":
                continue
            u, v = str(p.get("node1") or ""), str(p.get("node2") or "")
            if u not in junctions or v not in junctions or u == v:
                continue
            cu = coords_wds.get(u)
            cv = coords_wds.get(v)
            if cu is not None and cv is not None:
                c1 = (float(cu[0]), float(cu[1]))
                c2 = (float(cv[0]), float(cv[1]))
                ov = orient_pipe_vertices(c1, c2, verts_wds.get(pid) or [])
                poly_uv = [c1] + ov + [c2]
                seg_l = max(_polyline_len_2d(poly_uv), float(p.get("length") or 0.0), 1.0)
            else:
                poly_uv = []
                seg_l = max(float(p.get("length") or 100.0), 1.0)
            street_adj[u].append((v, seg_l, poly_uv))
            street_adj[v].append((u, seg_l, list(reversed(poly_uv)) if poly_uv else []))

    connected_juncs = {jid for jid, nbrs in street_adj.items() if nbrs}
    parent_edge: Dict[str, Tuple[str, float, List[Tuple[float, float]]]] = {}
    outfall_id: Optional[str] = None
    use_street_tree = False

    if len(connected_juncs) >= 2:
        # Restrict to largest connected street component so every manhole reaches the terminal outfall
        seen_c: Set[str] = set()
        comps: List[Set[str]] = []
        for jid in connected_juncs:
            if jid in seen_c:
                continue
            comp: Set[str] = set()
            st = [jid]
            seen_c.add(jid)
            while st:
                cur = st.pop()
                comp.add(cur)
                for nb, _, _ in street_adj[cur]:
                    if nb not in seen_c:
                        seen_c.add(nb)
                        st.append(nb)
            comps.append(comp)
        lcc = max(comps, key=len)
        if len(lcc) >= 2:
            outfall_id = min(lcc, key=lambda j: (float(junctions[j]["elev"]), j))
            # Downhill-preferring Dijkstra rooted at outfall_id so collectors follow streets & natural grade
            dist: Dict[str, float] = {outfall_id: 0.0}
            pq: List[Tuple[float, str]] = [(0.0, outfall_id)]
            while pq:
                d_cur, cur = heapq.heappop(pq)
                if d_cur > dist.get(cur, float("inf")) + 1e-9:
                    continue
                z_cur = float(junctions[cur]["elev"])
                for nb, seg_l, poly_cur_nb in street_adj[cur]:
                    if nb not in lcc:
                        continue
                    z_nb = float(junctions[nb]["elev"])
                    # Water flows nb -> cur: uphill flow against grade is strongly penalized
                    uphill_pen = 50.0 * max(0.0, z_cur - z_nb)
                    step_cost = seg_l + uphill_pen
                    nd_cost = d_cur + step_cost
                    if nd_cost < dist.get(nb, float("inf")) - 1e-9:
                        dist[nb] = nd_cost
                        poly_nb_cur = list(reversed(poly_cur_nb)) if poly_cur_nb else []
                        parent_edge[nb] = (cur, seg_l, poly_nb_cur)
                        heapq.heappush(pq, (nd_cost, nb))
            use_street_tree = len(parent_edge) == len(lcc) - 1
            if use_street_tree and len(lcc) < len(junctions):
                junctions = {jid: junctions[jid] for jid in lcc}

    add_terminal_outfall = False
    if use_street_tree and outfall_id is not None:
        j_items = sorted(junctions.items(), key=lambda kv: (-float(kv[1]["elev"]), str(kv[0])))
        out_in_deg = sum(1 for v_id, _, _ in parent_edge.values() if v_id == outfall_id)
        if out_in_deg > 1:
            # EPA SWMM 5.2 allows at most 1 conduit connected to an [OUTFALL] node;
            # keep all converging street junctions as manholes and discharge via one terminal OUTFALL reach.
            add_terminal_outfall = True
            term_id = "OUTFALL"
            while term_id in junctions:
                term_id = f"{term_id}_OUT"
            ox, oy = coords_wds.get(outfall_id, (0.0, 0.0))
            oz = float(junctions[outfall_id]["elev"]) - 0.5
            contrib_items = j_items
            ordered_items = contrib_items + [(term_id, {"elev": oz, "demand": 0.0})]
        else:
            contrib_items = [(k, v) for k, v in j_items if k != outfall_id]
            ordered_items = contrib_items + [(outfall_id, junctions[outfall_id])]
    else:
        ordered_items = sorted(junctions.items(), key=lambda kv: -float(kv[1]["elev"]))
        contrib_items = ordered_items[:-1]

    contrib_dems = [max(float(jd.get("demand", 0.0)), 0.0) for _, jd in contrib_items]
    total_contrib_dem = sum(contrib_dems)
    if total_contrib_dem > 0.0:
        weights = [d / total_contrib_dem for d in contrib_dems]
    else:
        weights = [1.0 / len(contrib_items)] * len(contrib_items)

    p_tot = max(float(total_population), 0.0)
    pop_shares = [round(p_tot * w, 1) for w in weights]
    if pop_shares and p_tot > 0.0:
        residual = round(p_tot - sum(pop_shares), 1)
        if abs(residual) > 0.0:
            max_idx = max(range(len(weights)), key=lambda i: weights[i])
            pop_shares[max_idx] = round(max(0.0, pop_shares[max_idx] + residual), 1)

    c_xs = [float(coords_wds[jid][0]) for jid, _ in ordered_items if jid in coords_wds]
    c_ys = [float(coords_wds[jid][1]) for jid, _ in ordered_items if jid in coords_wds]
    n_contrib = max(len(contrib_items), 1)
    if len(c_xs) >= 2 and len(c_ys) >= 2:
        span_area_ha = max(0.5, ((max(c_xs) - min(c_xs)) * (max(c_ys) - min(c_ys))) / 10000.0)
        area_per_mh = round(min(2.5, max(0.15, (0.65 * span_area_ha) / n_contrib)), 2)
    else:
        area_per_mh = 1.0

    new_nodes: List[Dict[str, Any]] = []
    for idx_j, (jid, jd) in enumerate(ordered_items):
        is_last = idx_j == len(ordered_items) - 1
        nd_rec: Dict[str, Any] = {
            "id": str(jid),
            "type": "outfall" if is_last else "manhole",
            "ground_elev_m": round(float(jd["elev"]), 2),
            "area_ha": 0.0 if is_last else area_per_mh,
            "cn": None if is_last else 85.0,
            "phi": None if is_last else 0.65,
            "population": 0.0 if is_last else pop_shares[idx_j],
            "sanitary_base_lps": 0.0,
        }
        if jid in coords_wds:
            nd_rec["x"] = round(float(coords_wds[jid][0]), 3)
            nd_rec["y"] = round(float(coords_wds[jid][1]), 3)
        elif add_terminal_outfall and is_last and outfall_id in coords_wds:
            ox, oy = coords_wds[outfall_id]
            nd_rec["x"] = round(float(ox) + 15.0, 3)
            nd_rec["y"] = round(float(oy) - 15.0, 3)
        new_nodes.append(nd_rec)

    new_reaches: List[Dict[str, Any]] = []
    if use_street_tree and outfall_id is not None:
        street_items = [(u_id, d_u) for u_id, d_u in contrib_items if u_id in parent_edge]
        for idx_r, (u_id, _) in enumerate(street_items, start=1):
            v_id, seg_l, poly_uv = parent_edge[u_id]
            rch_rec: Dict[str, Any] = {
                "id": f"C{idx_r}",
                "node_from": str(u_id),
                "node_to": str(v_id),
                "length_m": max(1.0, round(float(seg_l), 2)),
            }
            if poly_uv and len(poly_uv) >= 2:
                rch_rec["coords"] = [[round(float(pt[0]), 3), round(float(pt[1]), 3)] for pt in poly_uv]
            new_reaches.append(rch_rec)
        if add_terminal_outfall:
            term_nd = new_nodes[-1]
            ox, oy = coords_wds.get(outfall_id, (0.0, 0.0))
            tx_out = float(term_nd.get("x", float(ox) + 15.0))
            ty_out = float(term_nd.get("y", float(oy) - 15.0))
            out_len = max(15.0, round(math.hypot(tx_out - float(ox), ty_out - float(oy)), 2))
            new_reaches.append({
                "id": f"C{len(street_items) + 1}",
                "node_from": str(outfall_id),
                "node_to": str(term_nd["id"]),
                "length_m": out_len,
                "coords": [[round(float(ox), 3), round(float(oy), 3)], [round(tx_out, 3), round(ty_out, 3)]],
            })
        src_lbl = "Synced from Module A WDS junctions (street-aligned downhill DAG & population weights)"
    else:
        for idx_j in range(len(ordered_items) - 1):
            u_id = str(ordered_items[idx_j][0])
            v_id = str(ordered_items[idx_j + 1][0])
            if u_id in coords_wds and v_id in coords_wds:
                dist_m = max(
                    25.0,
                    round(
                        math.hypot(
                            float(coords_wds[v_id][0]) - float(coords_wds[u_id][0]),
                            float(coords_wds[v_id][1]) - float(coords_wds[u_id][1]),
                        ),
                        1,
                    ),
                )
            else:
                dist_m = 150.0
            new_reaches.append({"id": f"C{idx_j + 1}", "node_from": u_id, "node_to": v_id, "length_m": dist_m})
        src_lbl = "Synced from Module A WDS junctions (elevations & population weights)"

    return {
        "nodes": new_nodes,
        "reaches": new_reaches,
        "source_label": src_lbl,
    }
