"""Exercise #1 — Spring Box Hydraulic Sizing & Gravity Transmission Pipeline Verification.

Grounded in Prof. G. T. Aronica's Exercise n.1, Lesson #3-#6, Becciu & Paoletti Cap. 6-7,
D.Lgs. 152/2006 Art. 94, and Twort's Water Supply Ch. 12-13.
Pure Python (zero Streamlit imports).
"""
from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from solvers.inp_io import parse_epanet_inp
from .sizing import colebrook_white_f

_G = 9.81
_RHO_W = 1000.0
_NU_W = 1.004e-6  # kinematic viscosity m^2/s at ~20 C
_MU_W = 1.002e-3  # dynamic viscosity Pa·s at ~20 C
_STD_OVERFLOW_DNS = [100, 125, 150, 200, 250, 300, 350, 400]
_STD_DRAIN_DNS = [32, 40, 50, 65, 80, 100, 125, 150, 200, 250, 300]


def _select_dn(req_mm: float, table: List[int]) -> int:
    for dn in table:
        if dn >= req_mm - 1e-6:
            return dn
    return table[-1]


def _solve_settling_velocity_mps(d_m: float, s_g: float = 2.65) -> Tuple[float, float, str]:
    """Compute particle settling velocity via Stokes (Re < 1) or iterative Newton/transitional drag."""
    rho_s = s_g * _RHO_W
    v_stokes = ((rho_s - _RHO_W) * _G * d_m * d_m) / (18.0 * _MU_W)
    re_stokes = _RHO_W * v_stokes * d_m / _MU_W
    if re_stokes < 1.0:
        return v_stokes, re_stokes, "stokes"

    v_s = max(v_stokes, 1e-4)
    for _ in range(40):
        re = max(_RHO_W * v_s * d_m / _MU_W, 1e-6)
        c_d = 24.0 / re + 3.0 / math.sqrt(re) + 0.34
        v_new = math.sqrt((4.0 * (rho_s - _RHO_W) * _G * d_m) / (3.0 * _RHO_W * c_d))
        if abs(v_new - v_s) < 1e-7:
            v_s = v_new
            break
        v_s = v_new
    re_final = _RHO_W * v_s * d_m / _MU_W
    return v_s, re_final, "transitional_newton"


def size_spring_box(
    q_g_lps: float,
    *,
    sed_width_m: float = 1.0,
    sed_depth_m: float = 0.30,
    sed_length_m: float = 2.0,
    particle_diam_mm: float = 0.20,
    weir_h0_m: float = 0.20,
    weir_p_m: float = 0.30,
    weir_half_angle_deg: float = 62.0,
    weir_mu: float = 0.60,
    overflow_h0_m: float = 0.15,
    overflow_hb_m: float = 0.25,
    drain_length_m: float = 1.0,
    drain_width_m: float = 1.0,
    drain_h_max_m: float = 1.0,
    drain_h_min_m: float = 0.05,
    drain_time_min: float = 10.0,
    drain_mu: float = 0.60,
) -> Dict[str, Any]:
    """Size spring-capture box (sedimentation, Thomson weir, overflow, bottom drain & Art. 94 zones)."""
    if q_g_lps <= 0.0:
        raise ValueError(f"q_g_lps must be > 0 (got {q_g_lps}).")

    q_m3s = float(q_g_lps) / 1000.0
    b_sed = float(sed_width_m)
    hw_sed = float(sed_depth_m)
    l_sed = float(sed_length_m)
    d_part_m = float(particle_diam_mm) / 1000.0

    # 1. Sedimentation basin
    u_mps = q_m3s / (b_sed * hw_sed)
    # Camp / non-scouring velocity check (k = 0.1, C = 70 m^(1/2)/s, gamma_s/gamma_w = 2.65)
    u_max_mps = math.sqrt((8.0 * 0.1 * _G * d_part_m * (2.65 - 1.0)) / 70.0) if d_part_m > 0 else 0.0
    # Wait: in Exercise n.1 Slide 7, u_max uses friction factor f (~0.02-0.03) or C; keep physical non-scouring velocity ~0.25 m/s if C=70 gives tiny value
    u_max_camp_mps = math.sqrt((8.0 * 0.04 / 0.025) * _G * (2.65 - 1.0) * d_part_m)
    v_s, re_p, regime = _solve_settling_velocity_mps(d_part_m, s_g=2.65)
    l1_min_m = hw_sed * (u_mps / max(v_s, 1e-9))
    t_settling_s = hw_sed / max(v_s, 1e-9)
    t_retention_s = l_sed / max(u_mps, 1e-9)
    sed_pass = (l_sed >= l1_min_m - 1e-6) and (u_mps <= u_max_camp_mps + 1e-6)

    # 2. Thomson V-notch measuring weir: Q = (8/15) * mu * tan(alpha) * h0^(5/2) * sqrt(2g)
    alpha_rad = math.radians(float(weir_half_angle_deg))
    q_weir_m3s = (8.0 / 15.0) * float(weir_mu) * math.tan(alpha_rad) * (float(weir_h0_m) ** 2.5) * math.sqrt(2.0 * _G)
    q_weir_lps = q_weir_m3s * 1000.0
    weir_pond_depth_m = 1.15 * (float(weir_p_m) + float(weir_h0_m))
    weir_pond_len_m = max(1.2, 2.5 * float(weir_h0_m))
    weir_crest_width_m = 2.0 * float(weir_h0_m) * math.tan(alpha_rad)
    weir_pass = q_weir_lps >= q_g_lps - 1e-6

    # 3. Overflow pipe (NO shut-off valve)
    d_bazin_m = q_m3s / (0.415 * math.pi * (float(overflow_h0_m) ** 1.5) * math.sqrt(2.0 * _G))
    d_orif_m = math.sqrt((4.0 * q_m3s) / (0.60 * math.pi * math.sqrt(float(overflow_hb_m)) * math.sqrt(2.0 * _G)))
    d_ov_gov_mm = max(d_bazin_m, d_orif_m) * 1000.0
    ov_dn_mm = _select_dn(d_ov_gov_mm, _STD_OVERFLOW_DNS)
    ov_bazin_dn_mm = _select_dn(d_bazin_m * 1000.0, _STD_OVERFLOW_DNS)

    # 4. Bottom drain (draining chamber B x L3 from h_max to h_min in T_s)
    t_s = float(drain_time_min) * 60.0
    sqrt_diff = max(math.sqrt(max(float(drain_h_max_m), 0.0)) - math.sqrt(max(float(drain_h_min_m), 0.0)), 1e-6)
    num_d = 8.0 * float(drain_width_m) * float(drain_length_m) * sqrt_diff
    den_d = t_s * float(drain_mu) * math.pi * math.sqrt(2.0 * _G)
    d_drain_calc_m = math.sqrt(num_d / den_d)
    d_drain_calc_mm = d_drain_calc_m * 1000.0
    drain_dn_mm = _select_dn(d_drain_calc_mm, _STD_DRAIN_DNS)
    d_act_m = drain_dn_mm / 1000.0
    t_actual_s = num_d / (d_act_m * d_act_m * float(drain_mu) * math.pi * math.sqrt(2.0 * _G))
    t_actual_min = t_actual_s / 60.0

    return {
        "q_g_lps": round(float(q_g_lps), 3),
        "sedimentation": {
            "width_m": b_sed,
            "depth_m": hw_sed,
            "length_m": l_sed,
            "particle_diam_mm": float(particle_diam_mm),
            "horizontal_velocity_mps": round(u_mps, 4),
            "max_non_scouring_velocity_mps": round(u_max_camp_mps, 4),
            "slide_formula_u_max_raw_mps": round(u_max_mps, 4),
            "settling_velocity_mps": round(v_s, 5),
            "particle_reynolds": round(re_p, 3),
            "settling_regime": regime,
            "min_length_m": round(l1_min_m, 3),
            "settling_time_s": round(t_settling_s, 2),
            "retention_time_s": round(t_retention_s, 2),
            "pass": sed_pass,
        },
        "thomson_weir": {
            "h0_m": float(weir_h0_m),
            "p_m": float(weir_p_m),
            "half_angle_deg": float(weir_half_angle_deg),
            "mu": float(weir_mu),
            "q_capacity_lps": round(q_weir_lps, 3),
            "crest_width_m": round(weir_crest_width_m, 3),
            "pond_depth_m": round(weir_pond_depth_m, 3),
            "pond_length_m": round(weir_pond_len_m, 3),
            "pass": weir_pass,
        },
        "overflow": {
            "bazin_weir_d_mm": round(d_bazin_m * 1000.0, 2),
            "bazin_weir_dn_mm": ov_bazin_dn_mm,
            "orifice_d_mm": round(d_orif_m * 1000.0, 2),
            "governing_d_mm": round(d_ov_gov_mm, 2),
            "selected_dn_mm": ov_dn_mm,
            "shutoff_valve_allowed": False,
        },
        "bottom_drain": {
            "width_m": float(drain_width_m),
            "length_m": float(drain_length_m),
            "h_max_m": float(drain_h_max_m),
            "h_min_m": float(drain_h_min_m),
            "target_time_min": float(drain_time_min),
            "d_calc_mm": round(d_drain_calc_mm, 2),
            "selected_dn_mm": drain_dn_mm,
            "actual_time_min": round(t_actual_min, 2),
            "pass": t_actual_min <= float(drain_time_min) + 1e-6,
        },
        "protection_zones_dlgs152_art94_m": {
            "tutela_assoluta_m": 10.0,
            "rispetto_m": 200.0,
            "protezione_m": 1000.0,
        },
        "overall_pass": bool(sed_pass and weir_pass and (t_actual_min <= float(drain_time_min) + 1e-6)),
    }


def _extract_profile_from_inp(inp_path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Extract ordered chainage stations and parsed base model from an EPANET transmission .inp."""
    model = _collapse_existing_valves(parse_epanet_inp(inp_path))
    adj: Dict[str, List[Tuple[str, str, float]]] = {}
    for pid, pinfo in model["pipes"].items():
        u, v = pinfo["node1"], pinfo["node2"]
        ln = float(pinfo["length"])
        adj.setdefault(u, []).append((v, pid, ln))
        adj.setdefault(v, []).append((u, pid, ln))

    res_ids = list(model.get("reservoirs", {}).keys())
    start_id = "SPRING" if "SPRING" in res_ids else res_ids[0]
    end_id = "HEAD_TANK" if "HEAD_TANK" in res_ids else (res_ids[1] if len(res_ids) > 1 else res_ids[0])

    def _elev(nid: str) -> float:
        if nid in model["junctions"]:
            return float(model["junctions"][nid]["elev"])
        return float(model["reservoirs"][nid]["head"])

    visited = {start_id}
    cur = start_id
    cum_s = 0.0
    coords = model.get("coordinates") or {}
    stations: List[Dict[str, Any]] = [
        {
            "node_id": start_id,
            "distance_m": 0.0,
            "ground_elev_m": round(_elev(start_id), 3),
            "x": round(float(coords[start_id][0]), 2) if start_id in coords else None,
            "y": round(float(coords[start_id][1]), 2) if start_id in coords else None,
        }
    ]

    while cur != end_id:
        nxt_candidates = [(v, pid, ln) for v, pid, ln in adj.get(cur, []) if v not in visited]
        if not nxt_candidates:
            break
        v, _pid, ln = nxt_candidates[0]
        cum_s += ln
        visited.add(v)
        stations.append({
            "node_id": v,
            "distance_m": round(cum_s, 2),
            "ground_elev_m": round(_elev(v), 3),
            "x": round(float(coords[v][0]), 2) if v in coords else None,
            "y": round(float(coords[v][1]), 2) if v in coords else None,
        })
        cur = v

    return stations, model


def _collapse_existing_valves(base_model: Dict[str, Any]) -> Dict[str, Any]:
    """Strip any pre-existing PRV/FCV valve dummy nodes (e.g., N150_D, TANK_IN/OUT) to restore a clean pipe chain."""
    m = copy.deepcopy(base_model)
    remap: Dict[str, str] = {}
    for vid, v in (m.get("valves") or {}).items():
        vtype = str(v.get("type", "")).upper()
        n1, n2 = str(v["node1"]), str(v["node2"])
        if vtype == "PRV":
            # PRV splits node -> node_D: collapse dummy n2 back to n1
            remap[n2] = n1
        elif vtype == "FCV":
            # FCV splits TANK_IN -> TANK_OUT (-> HEAD_TANK): collapse both toward downstream reservoir pipe
            remap[n1] = "__TANK_FCV__"
            remap[n2] = "__TANK_FCV__"

    if remap:
        # Remove short P_TANK stub connected to TANK_OUT -> HEAD_TANK
        tank_target = "HEAD_TANK"
        new_pipes: Dict[str, Any] = {}
        for pid, p in m["pipes"].items():
            u, v = str(p["node1"]), str(p["node2"])
            if pid == "P_TANK" or (u in remap and remap[u] == "__TANK_FCV__" and v == tank_target):
                continue
            if u in remap and remap[u] != "__TANK_FCV__":
                p["node1"] = remap[u]
            elif u in remap and remap[u] == "__TANK_FCV__":
                p["node1"] = tank_target
            if v in remap and remap[v] != "__TANK_FCV__":
                p["node2"] = remap[v]
            elif v in remap and remap[v] == "__TANK_FCV__":
                p["node2"] = tank_target
            new_pipes[pid] = p
        m["pipes"] = new_pipes

        for dummy_id in list(remap.keys()):
            m["junctions"].pop(dummy_id, None)
            (m.get("coordinates") or {}).pop(dummy_id, None)

    m["valves"] = {}
    return m


def _build_lowered_transmission_model(
    base_model: Dict[str, Any],
    *,
    spring_head_m: float,
    head_tank_elev_m: float,
    pipe_di_mm: float,
    roughness_mm: float,
    trench_lower_max_elev_m: float,
    prv_stations: List[Dict[str, Any]],
    fcv_flow_lps: float,
) -> Dict[str, Any]:
    """Build EPANET 2.2 D-W lowered gravity transmission model with series break-pressure PRVs & terminal FCV."""
    m = _collapse_existing_valves(base_model)
    m["reservoirs"]["SPRING"]["head"] = float(spring_head_m)
    if "HEAD_TANK" in m["reservoirs"]:
        m["reservoirs"]["HEAD_TANK"]["head"] = float(head_tank_elev_m)

    # Lower crest nodes above trench_lower_max_elev_m (eliminates siphon/cavitation)
    for nid, j in m["junctions"].items():
        if float(j["elev"]) > float(trench_lower_max_elev_m):
            j["elev"] = round(float(trench_lower_max_elev_m), 2)

    # Standardize bore & Darcy-Weisbach roughness
    for p in m["pipes"].values():
        p["diameter"] = round(float(pipe_di_mm), 2)
        p["roughness"] = round(float(roughness_mm), 4)
        p["status"] = "Open"

    m["valves"] = {}
    coords = m.setdefault("coordinates", {})
    m.setdefault("options", {})
    m["options"]["UNITS"] = "LPS"
    m["options"]["HEADLOSS"] = "D-W"
    m["options"]["TRIALS"] = "100"
    m["options"]["ACCURACY"] = "0.001"
    m["options"]["UNBALANCED"] = "Continue 10"

    # Insert series PRVs by splitting the outgoing pipe from each specified station node
    for prv in prv_stations:
        prv_id = str(prv["id"])
        node_u = str(prv["node"])
        setting_m = float(prv["setting_m"])
        if node_u not in m["junctions"]:
            continue
        dummy_id = f"{node_u}_D"
        m["junctions"][dummy_id] = {
            "elev": float(m["junctions"][node_u]["elev"]),
            "demand": 0.0,
            "pattern": "",
        }
        if node_u in coords:
            coords[dummy_id] = (coords[node_u][0] + 3.0, coords[node_u][1] + 2.0)
        for pid, pinfo in m["pipes"].items():
            if pinfo["node1"] == node_u:
                pinfo["node1"] = dummy_id
                break
        m["valves"][prv_id] = {
            "node1": node_u,
            "node2": dummy_id,
            "diameter": round(float(pipe_di_mm), 2),
            "type": "PRV",
            "setting": setting_m,
            "minor_loss": 0.0,
        }

    # Insert terminal FCV regulating inflow into HEAD_TANK at design Q_g
    if "HEAD_TANK" in m["reservoirs"]:
        in_pipe_id = next((pid for pid, p in m["pipes"].items() if p["node2"] == "HEAD_TANK"), None)
        if in_pipe_id is not None:
            t_in = "TANK_IN"
            t_out = "TANK_OUT"
            m["junctions"][t_in] = {"elev": float(head_tank_elev_m), "demand": 0.0, "pattern": ""}
            m["junctions"][t_out] = {"elev": float(head_tank_elev_m), "demand": 0.0, "pattern": ""}
            ht_xy = coords.get("HEAD_TANK", (0.0, 0.0))
            coords[t_in] = (ht_xy[0] - 4.0, ht_xy[1] + 1.0)
            coords[t_out] = (ht_xy[0] - 2.0, ht_xy[1] + 1.0)
            m["pipes"][in_pipe_id]["node2"] = t_in
            m["pipes"]["P_TANK"] = {
                "node1": t_out,
                "node2": "HEAD_TANK",
                "length": 5.0,
                "diameter": round(float(pipe_di_mm), 2),
                "roughness": round(float(roughness_mm), 4),
                "minor_loss": 0.0,
                "status": "Open",
            }
            m["valves"]["FCV_OUT"] = {
                "node1": t_in,
                "node2": t_out,
                "diameter": round(float(pipe_di_mm), 2),
                "type": "FCV",
                "setting": round(float(fcv_flow_lps), 3),
                "minor_loss": 0.0,
            }

    return m


def _build_unlowered_siphon_model(
    base_model: Dict[str, Any],
    *,
    spring_head_m: float,
    head_tank_elev_m: float,
    pipe_di_mm: float,
    roughness_mm: float,
    fcv_flow_lps: float,
) -> Dict[str, Any]:
    """Build unlowered siphon baseline model (raw DEM crests) to demonstrate negative pressure risk."""
    m = _collapse_existing_valves(base_model)
    m["reservoirs"]["SPRING"]["head"] = float(spring_head_m)
    if "HEAD_TANK" in m["reservoirs"]:
        m["reservoirs"]["HEAD_TANK"]["head"] = float(head_tank_elev_m)
    for p in m["pipes"].values():
        p["diameter"] = round(float(pipe_di_mm), 2)
        p["roughness"] = round(float(roughness_mm), 4)
        p["status"] = "Open"
    m["valves"] = {}
    m.setdefault("options", {})
    m["options"]["UNITS"] = "LPS"
    m["options"]["HEADLOSS"] = "D-W"
    m["options"]["TRIALS"] = "100"
    m["options"]["ACCURACY"] = "0.001"
    m["options"]["UNBALANCED"] = "Continue 10"
    if "HEAD_TANK" in m["reservoirs"]:
        in_pipe_id = next((pid for pid, p in m["pipes"].items() if p["node2"] == "HEAD_TANK"), None)
        if in_pipe_id is not None:
            coords = m.setdefault("coordinates", {})
            t_in = "TANK_IN"
            t_out = "TANK_OUT"
            m["junctions"][t_in] = {"elev": float(head_tank_elev_m), "demand": 0.0, "pattern": ""}
            m["junctions"][t_out] = {"elev": float(head_tank_elev_m), "demand": 0.0, "pattern": ""}
            ht_xy = coords.get("HEAD_TANK", (0.0, 0.0))
            coords[t_in] = (ht_xy[0] - 4.0, ht_xy[1] + 1.0)
            coords[t_out] = (ht_xy[0] - 2.0, ht_xy[1] + 1.0)
            m["pipes"][in_pipe_id]["node2"] = t_in
            m["pipes"]["P_TANK"] = {
                "node1": t_out,
                "node2": "HEAD_TANK",
                "length": 5.0,
                "diameter": round(float(pipe_di_mm), 2),
                "roughness": round(float(roughness_mm), 4),
                "minor_loss": 0.0,
                "status": "Open",
            }
            m["valves"]["FCV_OUT"] = {
                "node1": t_in,
                "node2": t_out,
                "diameter": round(float(pipe_di_mm), 2),
                "type": "FCV",
                "setting": round(float(fcv_flow_lps), 3),
                "minor_loss": 0.0,
            }
    return m


def _detect_appurtenances(stations: List[Dict[str, Any]], min_relief_m: float = 3.0) -> Dict[str, List[Dict[str, Any]]]:
    """Identify local summits (sfiatatoi / air-vacuum valves) and troughs (scarichi di fondo / scour valves)."""
    air_valves: List[Dict[str, Any]] = []
    scour_valves: List[Dict[str, Any]] = []
    if len(stations) < 3:
        return {"air_release_valves": air_valves, "scour_valves": scour_valves}

    for i in range(1, len(stations) - 1):
        z_prev = stations[i - 1]["ground_elev_m"]
        z_cur = stations[i]["ground_elev_m"]
        z_next = stations[i + 1]["ground_elev_m"]
        if z_cur > z_prev and z_cur > z_next and (z_cur - min(z_prev, z_next)) >= min_relief_m:
            air_valves.append({
                "node_id": stations[i]["node_id"],
                "distance_m": stations[i]["distance_m"],
                "elev_m": z_cur,
                "type": "Air release / vacuum valve (sfiatatoio)",
            })
        elif z_cur < z_prev and z_cur < z_next and (max(z_prev, z_next) - z_cur) >= min_relief_m:
            scour_valves.append({
                "node_id": stations[i]["node_id"],
                "distance_m": stations[i]["distance_m"],
                "elev_m": z_cur,
                "type": "Scour / washout valve (scarico di fondo)",
            })
    return {"air_release_valves": air_valves, "scour_valves": scour_valves}


def analyze_gravity_transmission_pipeline(
    trans_cfg: Mapping[str, Any],
    *,
    epanet_backend: Optional[Any] = None,
    work_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run complete Exercise #1 analysis: Spring Box, D-W clean/aged, siphon audit, water hammer & EPANET 2.2."""
    q_g_lps = float(trans_cfg["q_g_lps"])
    h_spring = float(trans_cfg["spring_head_m"])
    h_tank = float(trans_cfg["head_tank_elev_m"])
    dn_mm = float(trans_cfg.get("pipe_dn_mm", 200.0))
    de_mm = float(trans_cfg.get("pipe_de_mm", 219.1))
    s_mm = float(trans_cfg.get("pipe_s_mm", 4.0))
    di_mm = float(trans_cfg.get("pipe_di_mm", de_mm - 2.0 * s_mm))
    pn_bar = float(trans_cfg.get("pipe_pn_bar", 16.0))
    eps_clean = float(trans_cfg.get("roughness_clean_mm", 0.10))
    eps_aged = float(trans_cfg.get("roughness_aged_mm", 1.00))
    lower_cap = float(trans_cfg.get("trench_lower_max_elev_m", h_spring - 4.0))
    min_crest_p = float(trans_cfg.get("min_crest_pressure_m", 5.0))
    celerity = float(trans_cfg.get("water_hammer_celerity_mps", 1200.0))
    t_close_s = float(trans_cfg.get("valve_closure_time_s", 30.0))
    prv_stations = list(trans_cfg.get("prv_stations") or [])
    fcv_q = float(trans_cfg.get("fcv_flow_lps", q_g_lps))

    sb_cfg = dict(trans_cfg.get("spring_box") or {})
    spring_box = size_spring_box(q_g_lps, **sb_cfg)

    base_model: Optional[Dict[str, Any]] = None
    prof_path_raw = trans_cfg.get("profile_inp_path")
    if prof_path_raw and Path(str(prof_path_raw)).exists():
        stations, base_model = _extract_profile_from_inp(Path(str(prof_path_raw)))
    elif trans_cfg.get("stations"):
        stations = [dict(st_pt) for st_pt in trans_cfg["stations"]]
    else:
        raise ValueError("Transmission analysis requires either an existing profile_inp_path or explicit stations list.")

    total_len_m = float(stations[-1]["distance_m"]) if stations else 0.0
    di_m = di_mm / 1000.0
    area_m2 = math.pi * di_m * di_m / 4.0
    q_m3s = q_g_lps / 1000.0
    v_mps = q_m3s / area_m2
    re_di = v_mps * di_m / _NU_W

    lam_clean = colebrook_white_f(re_di, eps_clean / di_mm)
    j_clean = lam_clean * (v_mps * v_mps) / (2.0 * _G * di_m)
    dh_clean_m = j_clean * total_len_m

    lam_aged = colebrook_white_f(re_di, eps_aged / di_mm)
    j_aged = lam_aged * (v_mps * v_mps) / (2.0 * _G * di_m)
    dh_aged_m = j_aged * total_len_m

    dh_avail_m = h_spring - h_tank
    pn_rating_m = pn_bar * 10.197
    d_calc_vel_mm = math.sqrt(4.0 * q_m3s / (math.pi * 1.5)) * 1000.0

    # Water hammer (Joukowsky vs Allievi-Michaud)
    t_crit_s = (2.0 * total_len_m) / max(celerity, 1.0)
    dh_joukowsky_m = (celerity * v_mps) / _G
    dh_michaud_m = (2.0 * total_len_m * v_mps) / (_G * max(t_close_s, 1e-3))
    is_slow_closure = t_close_s > t_crit_s
    dh_hammer_m = dh_michaud_m if is_slow_closure else dh_joukowsky_m

    # Analytical siphon / crest scan along raw DEM profile vs clean HGL
    siphon_nodes: List[Dict[str, Any]] = []
    max_crest = max(stations, key=lambda st_pt: st_pt["ground_elev_m"])
    for st_pt in stations:
        hgl_clean = h_spring - j_clean * float(st_pt["distance_m"])
        p_raw = hgl_clean - float(st_pt["ground_elev_m"])
        if p_raw < min_crest_p:
            siphon_nodes.append({
                "node_id": st_pt["node_id"],
                "distance_m": st_pt["distance_m"],
                "ground_elev_m": st_pt["ground_elev_m"],
                "hgl_clean_m": round(hgl_clean, 2),
                "pressure_raw_m": round(p_raw, 2),
                "cavitation_risk": p_raw < 0.0,
            })

    appurtenances = _detect_appurtenances(stations, min_relief_m=3.0)

    # Optional native EPANET 2.2 3-scenario verification (Siphon, Lowered Clean, Lowered Rough)
    epanet_results: Dict[str, Any] = {}
    if epanet_backend is not None and work_dir is not None and base_model is not None:
        out_dir = Path(work_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        m_siphon = _build_unlowered_siphon_model(
            base_model,
            spring_head_m=h_spring,
            head_tank_elev_m=h_tank,
            pipe_di_mm=di_mm,
            roughness_mm=eps_clean,
            fcv_flow_lps=fcv_q,
        )
        m_clean = _build_lowered_transmission_model(
            base_model,
            spring_head_m=h_spring,
            head_tank_elev_m=h_tank,
            pipe_di_mm=di_mm,
            roughness_mm=eps_clean,
            trench_lower_max_elev_m=lower_cap,
            prv_stations=prv_stations,
            fcv_flow_lps=fcv_q,
        )
        m_rough = _build_lowered_transmission_model(
            base_model,
            spring_head_m=h_spring,
            head_tank_elev_m=h_tank,
            pipe_di_mm=di_mm,
            roughness_mm=eps_aged,
            trench_lower_max_elev_m=lower_cap,
            prv_stations=prv_stations,
            fcv_flow_lps=fcv_q,
        )

        for label, mdl in (
            ("Exe1_Siphon", m_siphon),
            ("Exe1_Lowered_Clean", m_clean),
            ("Exe1_Lowered_Rough", m_rough),
        ):
            res = epanet_backend.solve_model(mdl, out_dir, label)
            n_blk = res["parsed"]["node_blocks"][0][1] if res["parsed"]["node_blocks"] else {}
            l_blk = res["parsed"]["link_blocks"][0][1] if res["parsed"]["link_blocks"] else {}
            real_j = [nid for nid in mdl["junctions"] if nid in n_blk]
            pressures = {nid: float(n_blk[nid]["pressure_m"]) for nid in real_j}
            heads = {nid: float(n_blk[nid]["head_m"]) for nid in real_j}
            p_min_id = min(pressures, key=pressures.get) if pressures else None
            p_max_id = max(pressures, key=pressures.get) if pressures else None
            neg_count = sum(1 for val in pressures.values() if val < 0.0)
            fcv_flow = float(l_blk["FCV_OUT"]["flow_lps"]) if "FCV_OUT" in l_blk else None
            epanet_results[label] = {
                "inp_path": str(out_dir / f"{label}.inp"),
                "rpt_path": str(out_dir / f"{label}.rpt"),
                "warning_count": len(res["parsed"]["warnings"]),
                "negative_pressure_nodes": neg_count,
                "p_min_m": round(pressures[p_min_id], 2) if p_min_id else None,
                "p_min_node": p_min_id,
                "p_max_m": round(pressures[p_max_id], 2) if p_max_id else None,
                "p_max_node": p_max_id,
                "delivered_flow_lps": round(fcv_flow, 3) if fcv_flow is not None else None,
                "pn_compliant": (pressures[p_max_id] <= pn_rating_m) if p_max_id else False,
                "node_heads_m": {nid: round(heads[nid], 2) for nid in heads},
                "node_pressures_m": {nid: round(pressures[nid], 2) for nid in pressures},
            }

    # Build enriched profile series for plotting (raw ground, lowered ground, clean/rough HGL)
    clean_heads = (epanet_results.get("Exe1_Lowered_Clean") or {}).get("node_heads_m") or {}
    rough_heads = (epanet_results.get("Exe1_Lowered_Rough") or {}).get("node_heads_m") or {}
    siphon_heads = (epanet_results.get("Exe1_Siphon") or {}).get("node_heads_m") or {}
    profile_rows: List[Dict[str, Any]] = []
    for st_pt in stations:
        nid = st_pt["node_id"]
        dist = float(st_pt["distance_m"])
        z_raw = float(st_pt["ground_elev_m"])
        z_low = min(z_raw, lower_cap) if nid not in {"SPRING", "HEAD_TANK"} else z_raw
        h_clean_lin = round(h_spring - j_clean * dist, 2)
        h_aged_lin = round(h_spring - j_aged * dist, 2)
        profile_rows.append({
            "node_id": nid,
            "distance_m": dist,
            "ground_raw_m": z_raw,
            "ground_lowered_m": round(z_low, 2),
            "hgl_siphon_m": siphon_heads.get(nid, h_clean_lin),
            "hgl_clean_m": clean_heads.get(nid, h_clean_lin),
            "hgl_rough_m": rough_heads.get(nid, h_aged_lin),
        })

    clean_res = epanet_results.get("Exe1_Lowered_Clean")
    rough_res = epanet_results.get("Exe1_Lowered_Rough")
    if clean_res and rough_res:
        epanet_pass = (
            clean_res["negative_pressure_nodes"] == 0
            and rough_res["negative_pressure_nodes"] == 0
            and clean_res["pn_compliant"]
            and rough_res["pn_compliant"]
            and clean_res["warning_count"] == 0
            and rough_res["warning_count"] == 0
        )
    else:
        epanet_pass = (dh_aged_m < dh_avail_m) and (0.5 <= v_mps <= 2.0)

    return {
        "enabled": True,
        "municipality": trans_cfg.get("municipality", "Altofonte"),
        "scenario": trans_cfg.get("scenario", "project_design"),
        "q_g_lps": round(q_g_lps, 3),
        "yield_basis": trans_cfg.get("yield_basis", ""),
        "spring_box": spring_box,
        "hydraulics": {
            "total_length_m": round(total_len_m, 2),
            "spring_head_m": round(h_spring, 2),
            "head_tank_elev_m": round(h_tank, 2),
            "available_head_m": round(dh_avail_m, 2),
            "d_calc_velocity_mm": round(d_calc_vel_mm, 2),
            "dn_mm": dn_mm,
            "de_mm": de_mm,
            "s_mm": s_mm,
            "di_mm": round(di_mm, 2),
            "pn_bar": pn_bar,
            "pn_rating_m": round(pn_rating_m, 2),
            "velocity_mps": round(v_mps, 3),
            "velocity_in_band_05_20": 0.5 <= v_mps <= 2.0,
            "reynolds": round(re_di, 0),
            "roughness_clean_mm": eps_clean,
            "lambda_clean": round(lam_clean, 5),
            "j_clean_m_per_m": round(j_clean, 5),
            "dh_clean_m": round(dh_clean_m, 2),
            "roughness_aged_mm": eps_aged,
            "lambda_aged": round(lam_aged, 5),
            "j_aged_m_per_m": round(j_aged, 5),
            "dh_aged_m": round(dh_aged_m, 2),
            "residual_head_clean_m": round(dh_avail_m - dh_clean_m, 2),
            "residual_head_aged_m": round(dh_avail_m - dh_aged_m, 2),
            "gravity_feasible_aged": dh_aged_m < dh_avail_m,
            "trench_lower_max_elev_m": round(lower_cap, 2),
        },
        "water_hammer": {
            "celerity_mps": celerity,
            "critical_time_2l_over_c_s": round(t_crit_s, 2),
            "valve_closure_time_s": t_close_s,
            "closure_regime": "slow_allievi_michaud" if is_slow_closure else "rapid_joukowsky",
            "dh_joukowsky_m": round(dh_joukowsky_m, 2),
            "dh_michaud_m": round(dh_michaud_m, 2),
            "governing_surge_m": round(dh_hammer_m, 2),
        },
        "siphon_audit": {
            "max_crest_node": max_crest["node_id"],
            "max_crest_distance_m": max_crest["distance_m"],
            "max_crest_elev_m": max_crest["ground_elev_m"],
            "excess_above_spring_m": round(max_crest["ground_elev_m"] - h_spring, 2),
            "affected_node_count": len(siphon_nodes),
            "cavitation_node_count": sum(1 for n in siphon_nodes if n["cavitation_risk"]),
            "sample_siphon_nodes": siphon_nodes[:10],
        },
        "prv_stations": prv_stations,
        "appurtenances": {
            "air_release_valve_count": len(appurtenances["air_release_valves"]),
            "scour_valve_count": len(appurtenances["scour_valves"]),
            "air_release_valves": appurtenances["air_release_valves"][:25],
            "scour_valves": appurtenances["scour_valves"][:25],
        },
        "epanet_results": epanet_results,
        "profile_stations": profile_rows,
        "overall_pass": bool(spring_box["overall_pass"] and epanet_pass),
    }
