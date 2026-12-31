"""Core hydraulic input, commercial pipe catalog, primary feed & numeric validation gates."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from project_config.models import WdsConfiguration, normalize_wds_config
from spatial._common import _is_finite_number
from spatial.crs import validate_projected_metric_crs

VALID_HEADLOSS_FORMULAS = {"H-W", "D-W"}
VALID_SIZING_BASES = {"internal_bore", "nominal_bore"}
VALID_OVERFLOW_POLICIES = {"error", "warn"}
VALID_TANK_SHAPES = {"circular", "rectangular"}
VALID_ASPECT_RATIO_MODES = {"optimal_wall", "explicit"}
VALID_DEMAND_ALLOCATION_METHODS = {"proportional_weights", "incident_pipe_length", "uniform"}
VALID_FLOATING_ALLOCATION_MODES = {"uniform_proportional", "commercial_tourist_zone", "manual_nodal"}
VALID_N_MINUS_1_DEMAND_BASES = {"Q_g_max", "Q_avg", "Q_h_max"}
PN_BAR_TO_METERS = 10.197


def resolve_source_and_primary_feed(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    starter_model: Mapping[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Non-mutating resolver returning (resolved_cfg, {'source_reservoir_id', 'primary_feed_pipe_id'})."""
    cfg_copy = normalize_wds_config(cfg)
    ids = detect_source_and_primary_feed(cfg_copy, starter_model)
    return cfg_copy, ids


def detect_source_and_primary_feed(cfg: Dict[str, Any], starter_model: Dict[str, Any]) -> Dict[str, str]:
    """Resolve primary source ID and primary feed pipe ID from config or starter network."""
    topo = cfg.setdefault("topology", {})
    res_id = topo.get("source_reservoir_id")
    if not res_id or (res_id not in starter_model.get("reservoirs", {}) and res_id not in starter_model.get("tanks", {})):
        if starter_model.get("reservoirs"):
            res_id = next(iter(starter_model["reservoirs"]))
        elif starter_model.get("tanks"):
            res_id = next(iter(starter_model["tanks"]))
        else:
            raise ValueError("Starter .inp file must contain at least one [RESERVOIRS] or [TANKS] source node.")
        topo["source_reservoir_id"] = res_id

    p1_id = topo.get("primary_feed_pipe_id")
    if not p1_id or p1_id not in starter_model.get("pipes", {}):
        for pname, p in starter_model.get("pipes", {}).items():
            if p["node1"] == res_id or p["node2"] == res_id:
                p1_id = pname
                break
        if not p1_id and starter_model.get("pipes"):
            p1_id = next(iter(starter_model["pipes"]))
        topo["primary_feed_pipe_id"] = p1_id

    topo.setdefault("tank_id", "T1")
    topo.setdefault("inflow_node_id", "INFLOW_NODE")
    return {"source_reservoir_id": res_id, "primary_feed_pipe_id": p1_id}


def validate_pipe_catalog(material_table: Any) -> List[Dict[str, Any]]:
    """Validate commercial pipe catalog entries for physical consistency and return sorted rows."""
    if not isinstance(material_table, list) or len(material_table) == 0:
        raise ValueError("pipes.material_table must be a non-empty list of commercial pipe entries.")

    errors: List[str] = []
    parsed_rows: List[Dict[str, Any]] = []
    seen_dn: set = set()

    for idx, row in enumerate(material_table):
        if not isinstance(row, dict):
            errors.append(f"material_table[{idx}] must be a mapping.")
            continue
        dn = row.get("dn")
        de = row.get("de_mm")
        s = row.get("s_mm")
        mat = str(row.get("material") or "").strip()

        if not _is_finite_number(dn) or float(dn) <= 0:
            errors.append(f"material_table[{idx}].dn must be finite and > 0 (got {dn!r}).")
            continue
        if not _is_finite_number(de) or float(de) <= 0:
            errors.append(f"material_table[{idx}].de_mm must be finite and > 0 (got {de!r}).")
            continue
        if not _is_finite_number(s) or float(s) < 0:
            errors.append(f"material_table[{idx}].s_mm must be finite and >= 0 (got {s!r}).")
            continue
        if not mat:
            errors.append(f"material_table[{idx}].material must be a non-empty string.")
            continue

        dn_f, de_f, s_f = float(dn), float(de), float(s)
        di_f = de_f - 2.0 * s_f
        if di_f <= 0.0:
            errors.append(
                f"material_table[{idx}] (DN{dn_f:g}): physically invalid internal bore "
                f"Di = De - 2*s = {de_f} - 2*{s_f} = {di_f:.3f} mm <= 0."
            )
            continue
        if dn_f in seen_dn:
            errors.append(f"material_table[{idx}]: duplicate nominal diameter DN{dn_f:g}.")
            continue
        seen_dn.add(dn_f)
        pn_raw = row.get("pn_bar")
        pn_val: Optional[float] = None
        if pn_raw is not None:
            if not _is_finite_number(pn_raw) or float(pn_raw) <= 0.0:
                errors.append(f"material_table[{idx}] (DN{dn_f:g}): pn_bar must be finite and > 0 when specified (got {pn_raw!r}).")
                continue
            pn_val = float(pn_raw)

        r_raw = row.get("roughness")
        r_val: Optional[float] = None
        if r_raw is not None:
            if not _is_finite_number(r_raw) or float(r_raw) <= 0.0:
                errors.append(f"material_table[{idx}] (DN{dn_f:g}): roughness must be finite and > 0 when specified (got {r_raw!r}).")
                continue
            r_val = float(r_raw)

        parsed_rows.append({
            "dn": dn_f,
            "de_mm": de_f,
            "s_mm": s_f,
            "di_mm": round(di_f, 4),
            "material": mat,
            "pn_bar": pn_val,
            "roughness": r_val,
        })

    parsed_rows.sort(key=lambda r: r["dn"])
    for i in range(1, len(parsed_rows)):
        prev_r, cur_r = parsed_rows[i - 1], parsed_rows[i]
        if cur_r["de_mm"] < prev_r["de_mm"]:
            errors.append(
                f"material_table inconsistency: DN{cur_r['dn']:g} has De={cur_r['de_mm']} mm "
                f"< DN{prev_r['dn']:g} De={prev_r['de_mm']} mm."
            )
        if cur_r["di_mm"] <= prev_r["di_mm"]:
            errors.append(
                f"material_table inconsistency: DN{cur_r['dn']:g} has Di={cur_r['di_mm']} mm "
                f"<= DN{prev_r['dn']:g} Di={prev_r['di_mm']} mm."
            )

    if errors:
        raise ValueError("INVALID PIPE MATERIAL CATALOG:\n  - " + "\n  - ".join(errors))
    return parsed_rows


def collect_config_input_issues(cfg: Union[WdsConfiguration, Mapping[str, Any]]) -> List[str]:
    """Collect pure scalar, catalog, criteria, and CRS validation issues without a Baseline Network."""
    from .demographics import resolve_demographic_demands
    from .sizing import compute_tank_geometry

    cfg = normalize_wds_config(cfg)
    issues: List[str] = []

    # 1. Project & CRS
    proj = cfg.get("project", {})
    if not str(proj.get("municipality") or "").strip():
        issues.append("project.municipality is required.")
    try:
        validate_projected_metric_crs(proj.get("crs_epsg"))
    except ValueError as exc:
        issues.append(str(exc))

    # 2. Demographics (Resident + Explicit Floating Population)
    demo = cfg.get("demographics", {})
    try:
        resolve_demographic_demands(demo)
    except ValueError as exc:
        issues.append(str(exc))
    pat = demo.get("hourly_pattern_24h")
    if not isinstance(pat, list) or len(pat) != 24:
        issues.append("demographics.hourly_pattern_24h must be a list of exactly 24 hourly multipliers.")
    else:
        if any(not _is_finite_number(x) or float(x) < 0 for x in pat) or sum(float(x) for x in pat) <= 0:
            issues.append("demographics.hourly_pattern_24h values must be finite, >= 0, and have positive sum.")

    # 3. Source & storage
    src = cfg.get("source_and_storage", {})
    for k in ("tank_bottom_elev_m", "tank_h_min_m", "tank_h_max_m", "tank_h_min_head_m", "tank_h_max_head_m"):
        if not _is_finite_number(src.get(k)):
            issues.append(f"source_and_storage.{k} must be a finite number.")
    if _is_finite_number(src.get("tank_h_min_m")) and _is_finite_number(src.get("tank_h_max_m")):
        h_min, h_max = float(src["tank_h_min_m"]), float(src["tank_h_max_m"])
        if h_min < 0:
            issues.append(f"source_and_storage.tank_h_min_m must be >= 0 (got {h_min}).")
        if h_max <= h_min:
            issues.append(
                f"source_and_storage.tank_h_max_m ({h_max}) must be strictly greater than "
                f"tank_h_min_m ({h_min}) so usable operating depth h_usable > 0."
            )
        init_l = src.get("tank_init_level_m")
        if init_l is None:
            issues.append(
                "source_and_storage.tank_init_level_m is required (zero-assumption guard: "
                "explicit operational initial water level h_0 in [h_min, h_max] must be provided; no midpoint default)."
            )
        elif not _is_finite_number(init_l):
            issues.append(f"source_and_storage.tank_init_level_m must be finite (got {init_l!r}).")
        elif not (h_min <= float(init_l) <= h_max):
            issues.append(
                f"source_and_storage.tank_init_level_m ({float(init_l)}) must lie within "
                f"usable operating range [h_min={h_min}, h_max={h_max}]."
            )
    if not str(src.get("initial_level_basis") or "").strip():
        issues.append(
            "source_and_storage.initial_level_basis is required (document operational boundary provenance for h_0)."
        )
    if _is_finite_number(src.get("tank_h_min_head_m")) and _is_finite_number(src.get("tank_h_max_head_m")):
        if float(src["tank_h_min_head_m"]) > float(src["tank_h_max_head_m"]):
            issues.append("source_and_storage.tank_h_min_head_m must be <= tank_h_max_head_m.")

    if src.get("spring_inflow_lps") is None:
        issues.append(
            "source_and_storage.spring_inflow_lps is required (zero-assumption guard: explicitly supply "
            "0.0 for batch/intermittent supply or measured yield Q_g > 0; no silent Q_g = Q_avg fallback)."
        )
    elif not _is_finite_number(src["spring_inflow_lps"]) or float(src["spring_inflow_lps"]) < 0:
        issues.append("source_and_storage.spring_inflow_lps must be finite and >= 0.")
    if not str(src.get("source_yield_basis") or "").strip():
        issues.append(
            "source_and_storage.source_yield_basis is required (document yield provenance for Q_g)."
        )
    if src.get("source_head_m") is not None and not _is_finite_number(src["source_head_m"]):
        issues.append("source_and_storage.source_head_m must be finite when specified.")
    if src.get("pump_efficiency") is not None:
        if not _is_finite_number(src["pump_efficiency"]) or not (0.0 < float(src["pump_efficiency"]) <= 1.0):
            issues.append("source_and_storage.pump_efficiency must be finite and in (0, 1].")

    if not _is_finite_number(src.get("emergency_reserve_hours")) or float(src["emergency_reserve_hours"]) < 0:
        issues.append("source_and_storage.emergency_reserve_hours must be finite and >= 0.")
    ff = src.get("firefighting", {})
    for k in ("n_hydrants", "flow_per_hydrant_lps", "duration_hours"):
        if not _is_finite_number(ff.get(k)) or float(ff[k]) < 0:
            issues.append(f"source_and_storage.firefighting.{k} must be finite and >= 0.")

    # Optional explicit two-tank supply chain validation (T_SPRING -> P_ADDUCTION -> T_HEAD)
    tt_cfg = src.get("two_tank_supply")
    if isinstance(tt_cfg, dict) and bool(tt_cfg.get("enabled", False)):
        if not str(tt_cfg.get("spring_tank_id") or "").strip():
            issues.append("source_and_storage.two_tank_supply.spring_tank_id cannot be empty when enabled.")
        if not str(tt_cfg.get("adduction_pipe_id") or "").strip():
            issues.append("source_and_storage.two_tank_supply.adduction_pipe_id cannot be empty when enabled.")
        if not _is_finite_number(tt_cfg.get("spring_x")) or not _is_finite_number(tt_cfg.get("spring_y")):
            issues.append("source_and_storage.two_tank_supply.spring_x and spring_y must be finite projected coordinates.")
        if not _is_finite_number(tt_cfg.get("spring_elev_m")):
            issues.append("source_and_storage.two_tank_supply.spring_elev_m must be finite (supplied explicitly or sampled from DEM).")
        if not _is_finite_number(tt_cfg.get("spring_water_depth_m", 0.0)) or float(tt_cfg.get("spring_water_depth_m", 0.0)) < 0.0:
            issues.append("source_and_storage.two_tank_supply.spring_water_depth_m must be finite and >= 0.")
        if not _is_finite_number(tt_cfg.get("adduction_target_velocity_mps", 1.0)) or float(tt_cfg.get("adduction_target_velocity_mps", 1.0)) <= 0.0:
            issues.append("source_and_storage.two_tank_supply.adduction_target_velocity_mps must be finite and > 0.")
        if not _is_finite_number(tt_cfg.get("adduction_minor_loss_k", 0.0)) or float(tt_cfg.get("adduction_minor_loss_k", 0.0)) < 0.0:
            issues.append("source_and_storage.two_tank_supply.adduction_minor_loss_k must be finite and >= 0.")
        if tt_cfg.get("adduction_length_m") is not None:
            if not _is_finite_number(tt_cfg.get("adduction_length_m")) or float(tt_cfg["adduction_length_m"]) <= 0.0:
                issues.append("source_and_storage.two_tank_supply.adduction_length_m must be finite and > 0 when specified.")

    # Optional structural tank geometry validation
    tank_geom_cfg = (cfg.get("tank") or {}).get("geometry") or src.get("tank_geometry")
    if tank_geom_cfg is not None:
        try:
            compute_tank_geometry(100.0, tank_geom_cfg)
        except ValueError as exc:
            issues.append(str(exc))

    # 4. Pipes, hydraulic law & material catalog
    pipes_cfg = cfg.get("pipes", {})
    if pipes_cfg.get("minor_loss_k") is not None:
        if not _is_finite_number(pipes_cfg["minor_loss_k"]) or float(pipes_cfg["minor_loss_k"]) < 0:
            issues.append("pipes.minor_loss_k must be finite and >= 0.")
    hl = str(pipes_cfg.get("headloss_formula") or "").upper()
    if hl not in VALID_HEADLOSS_FORMULAS:
        issues.append(f"pipes.headloss_formula must be one of {sorted(VALID_HEADLOSS_FORMULAS)} (got {hl!r}).")
    for k in ("baseline_roughness", "remediated_roughness", "design_velocity_mps", "aging_roughness_mm"):
        v = pipes_cfg.get(k)
        if not _is_finite_number(v) or float(v) <= 0:
            issues.append(f"pipes.{k} must be explicitly configured, finite, and > 0 (got {v!r}).")

    sizing_basis = str(pipes_cfg.get("sizing_basis", "internal_bore"))
    if sizing_basis not in VALID_SIZING_BASES:
        issues.append(f"pipes.sizing_basis must be one of {sorted(VALID_SIZING_BASES)} (got {sizing_basis!r}).")

    overflow_policy = str(pipes_cfg.get("catalog_overflow_policy", "error"))
    if overflow_policy not in VALID_OVERFLOW_POLICIES:
        issues.append(f"pipes.catalog_overflow_policy must be one of {sorted(VALID_OVERFLOW_POLICIES)} (got {overflow_policy!r}).")

    try:
        validate_pipe_catalog(pipes_cfg.get("material_table"))
    except ValueError as exc:
        issues.append(str(exc))

    # 5. Hydraulic criteria
    crit = cfg.get("criteria", {})
    for k in ("p_min_m", "p_max_m", "delta_h_max_m", "v_max_mps", "u_sc_mps"):
        if not _is_finite_number(crit.get(k)):
            issues.append(f"criteria.{k} must be a finite number.")
    if _is_finite_number(crit.get("p_min_m")) and _is_finite_number(crit.get("p_max_m")):
        p_min_v, p_max_v = float(crit["p_min_m"]), float(crit["p_max_m"])
        if p_min_v < 0 or p_min_v >= p_max_v:
            issues.append(f"criteria must satisfy 0 <= p_min_m < p_max_m (got [{p_min_v}, {p_max_v}]).")
    if _is_finite_number(crit.get("delta_h_max_m")) and float(crit["delta_h_max_m"]) <= 0:
        issues.append("criteria.delta_h_max_m must be > 0.")
    if _is_finite_number(crit.get("v_max_mps")) and float(crit["v_max_mps"]) <= 0:
        issues.append("criteria.v_max_mps must be > 0.")
    if _is_finite_number(crit.get("u_sc_mps")) and _is_finite_number(crit.get("v_max_mps")):
        if float(crit["u_sc_mps"]) < 0 or float(crit["u_sc_mps"]) >= float(crit["v_max_mps"]):
            issues.append("criteria must satisfy 0 <= u_sc_mps < v_max_mps.")

    # Optional zoning margin & DEM uncertainty validation
    zcfg = cfg.get("zoning") or {}
    for mk in ("headloss_margin_m", "pressure_buffer_m", "dem_vertical_uncertainty_m"):
        if zcfg.get(mk) is not None and (not _is_finite_number(zcfg[mk]) or float(zcfg[mk]) < 0):
            issues.append(f"zoning.{mk} must be finite and >= 0 (got {zcfg[mk]!r}).")

    # Optional N-1 reliability bounds validation (only when enabled)
    n1_cfg = cfg.get("n_minus_1")
    if isinstance(n1_cfg, dict) and bool(n1_cfg.get("enabled", False)):
        p_emerg = n1_cfg.get("p_min_emerg_m")
        if p_emerg is None:
            p_emerg = crit.get("p_min_emerg_m")
        if not _is_finite_number(p_emerg) or float(p_emerg) <= 0.0:
            issues.append(f"n_minus_1.p_min_emerg_m must be finite and > 0 (got {p_emerg!r}).")

        crit_nodes = [str(x).strip() for x in (n1_cfg.get("critical_node_ids") or []) if str(x).strip()]
        p_crit = n1_cfg.get("p_min_crit_m")
        if p_crit is None:
            p_crit = crit.get("p_min_crit_m")
        if crit_nodes:
            if not _is_finite_number(p_crit) or float(p_crit) <= 0.0:
                issues.append(
                    f"n_minus_1.p_min_crit_m is required, finite, and > 0 when critical_node_ids is non-empty (got {p_crit!r})."
                )
        elif p_crit is not None and (not _is_finite_number(p_crit) or float(p_crit) <= 0.0):
            issues.append(f"n_minus_1.p_min_crit_m must be finite and > 0 when specified (got {p_crit!r}).")

        basis = str(n1_cfg.get("n_minus_1_demand_basis") or crit.get("n_minus_1_demand_basis") or "").strip()
        if basis not in VALID_N_MINUS_1_DEMAND_BASES:
            issues.append(
                f"n_minus_1.n_minus_1_demand_basis must be one of {sorted(VALID_N_MINUS_1_DEMAND_BASES)} (got {basis!r})."
            )

        max_seg_raw = n1_cfg.get("max_segment_length_m", 400.0)
        if not _is_finite_number(max_seg_raw) or float(max_seg_raw) <= 0.0:
            issues.append(f"n_minus_1.max_segment_length_m must be finite and > 0 (got {max_seg_raw!r}).")

        top_k_raw = n1_cfg.get("top_k", 8)
        if (
            isinstance(top_k_raw, bool)
            or not _is_finite_number(top_k_raw)
            or float(top_k_raw) != int(top_k_raw)
            or int(top_k_raw) < 1
        ):
            issues.append(f"n_minus_1.top_k must be an integer >= 1 (got {top_k_raw!r}).")

    return issues


def validate_config_inputs(cfg: Union[WdsConfiguration, Mapping[str, Any]]) -> None:
    """Validate pure WDS Configuration inputs without requiring a Baseline Network."""
    issues = collect_config_input_issues(cfg)
    if issues:
        raise ValueError(
            "MISSING OR INVALID CITY INPUTS — Halting before simulation:\n  - "
            + "\n  - ".join(issues)
        )


def collect_baseline_network_issues(starter_model: Mapping[str, Any]) -> List[str]:
    """Collect completeness and physical validity issues on a Baseline Network."""
    issues: List[str] = []

    # 6. Starter network completeness & physical validity
    if not starter_model.get("junctions"):
        issues.append("starter_inp [JUNCTIONS] (at least 1 junction required).")
    else:
        bad_j = [
            jid for jid, j in starter_model["junctions"].items()
            if not _is_finite_number(j.get("elev")) or not _is_finite_number(j.get("demand", 0.0))
        ]
        if bad_j:
            issues.append(f"starter_inp [JUNCTIONS] non-finite elevation/demand on: {bad_j[:5]}")

    if not starter_model.get("pipes"):
        issues.append("starter_inp [PIPES] (at least 1 pipe required).")
    else:
        bad_p = [
            pid for pid, p in starter_model["pipes"].items()
            if (
                not _is_finite_number(p.get("length")) or float(p["length"]) <= 0
                or not _is_finite_number(p.get("diameter")) or float(p["diameter"]) <= 0
                or not _is_finite_number(p.get("roughness")) or float(p["roughness"]) <= 0
            )
        ]
        if bad_p:
            issues.append(f"starter_inp [PIPES] invalid length/diameter/roughness on: {bad_p[:5]}")

    if not starter_model.get("reservoirs") and not starter_model.get("tanks"):
        issues.append("starter_inp [RESERVOIRS] or [TANKS] (at least 1 source node required).")

    return issues


def validate_project_inputs(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    starter_model: Mapping[str, Any],
) -> None:
    """Strict missing-data, physical-bounds, catalog, CRS/UTM, and Baseline Network validation gate."""
    issues = collect_config_input_issues(cfg) + collect_baseline_network_issues(starter_model)
    if issues:
        raise ValueError(
            "MISSING OR INVALID CITY INPUTS — Halting before simulation:\n  - "
            + "\n  - ".join(issues)
        )
