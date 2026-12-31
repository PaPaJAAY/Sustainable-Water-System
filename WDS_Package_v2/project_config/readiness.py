"""Headless Readiness Evaluation, pure CRS/coordinate checks & demand summary."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from .models import (
    DrainageConfiguration,
    ProjectConfiguration,
    WdsConfiguration,
    normalize_drainage_config,
    normalize_wds_config,
)

MODE_FULL_CYCLE = "Mode 1: Full Integrated Water Cycle (A -> B)"
MODE_WDS_ONLY = "Mode 2: Pressurized WDS Only (Module A)"
MODE_DRAINAGE_ONLY = "Mode 3: Drainage Collector Only (Module B)"
EXECUTION_MODES = [MODE_FULL_CYCLE, MODE_WDS_ONLY, MODE_DRAINAGE_ONLY]


def _is_finite(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val))


def empty_baseline_network_state(cfg: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Return a clean empty Baseline Network evaluation payload."""
    cfg_dict = dict(cfg) if cfg is not None else {}
    return {
        "mode": (cfg_dict.get("topology") or {}).get("input_mode", "gis_synthesis"),
        "has_model": False,
        "model": None,
        "resolved_cfg": cfg_dict,
        "synthesis_audit": None,
        "discretization_audit": None,
        "synthesis_error": "",
        "gis_overlay_counts": {"elevations_updated": 0, "lengths_updated": 0},
        "inputs_ok": False,
        "inputs_error": "",
        "topology_ok": False,
        "topology_error": "",
        "topology_warnings": [],
        "catalog_ok": False,
        "catalog_error": "",
    }


def empty_drainage_validation_state() -> Dict[str, Any]:
    """Return a clean empty Drainage validation payload."""
    return {
        "ok": False,
        "error": "",
        "node_count": 0,
        "reach_count": 0,
        "return_factor_ok": True,
    }


def evaluate_crs_metric_status(
    crs_epsg: str,
    model: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate projected metric CRS compliance using core CRS validator."""
    from spatial.crs import validate_projected_metric_crs

    result: Dict[str, Any] = {
        "valid_syntax": False,
        "is_projected_metric": False,
        "level": "error",
        "headline": "",
        "details": [],
    }
    try:
        info = validate_projected_metric_crs(crs_epsg)
    except ValueError as exc:
        result["headline"] = str(exc)
        return result

    result["valid_syntax"] = True
    if info["is_utm"]:
        result["is_projected_metric"] = True
        result["level"] = "success"
        result["headline"] = (
            f"{info['crs_epsg']} — WGS 84 / UTM Zone {info['utm_zone']}{info['hemisphere']} "
            "(projected metric meters)."
        )
    elif info.get("warning"):
        result["is_projected_metric"] = False
        result["level"] = "warning"
        result["headline"] = info["warning"]
    else:
        result["is_projected_metric"] = True
        result["level"] = "info"
        result["headline"] = f"{info['crs_epsg']} accepted — verify this EPSG uses projected metric meters."

    if model and model.get("coordinates"):
        xs = [c[0] for c in model["coordinates"].values()]
        ys = [c[1] for c in model["coordinates"].values()]
        if xs and ys:
            span_x = max(xs) - min(xs)
            span_y = max(ys) - min(ys)
            result["details"].append(
                f"Projected network extent: X=[{min(xs):.1f}, {max(xs):.1f}], "
                f"Y=[{min(ys):.1f}, {max(ys):.1f}] (span {span_x:.1f} m × {span_y:.1f} m)."
            )
    return result


def compute_live_demand_summary(demographics: Mapping[str, Any]) -> Dict[str, float]:
    """Compute resident + floating demand mass-balance scalars purely from demographics."""
    p_res = float(demographics.get("resident_population", demographics.get("population", 0.0)) or 0.0)
    q_res = float(demographics.get("resident_per_capita_lpd", demographics.get("per_capita_demand_lpd", 0.0)) or 0.0)
    p_flt = float(demographics.get("floating_population", 0.0) or 0.0)
    same_unit = bool(demographics.get("floating_same_unit_demand", True))
    raw_q_flt = demographics.get("floating_per_capita_lpd")
    q_flt = q_res if (same_unit or raw_q_flt is None) else float(raw_q_flt)
    alpha_h = float(demographics.get("peak_hourly_factor", 1.5) or 1.5)
    alpha_min = float(demographics.get("min_hourly_factor", 0.4) or 0.4)

    p_tot = p_res + p_flt
    q_avg_res_lps = (p_res * q_res) / 86400.0
    q_avg_flt_lps = (p_flt * q_flt) / 86400.0
    q_avg_lps = q_avg_res_lps + q_avg_flt_lps
    return {
        "p_res": p_res,
        "p_flt": p_flt,
        "p_tot": p_tot,
        "q_avg_res_lps": q_avg_res_lps,
        "q_avg_flt_lps": q_avg_flt_lps,
        "q_avg_lps": q_avg_lps,
        "q_h_max_lps": alpha_h * q_avg_lps,
        "q_h_min_lps": alpha_min * q_avg_lps,
        "q_daily_m3": q_avg_lps * 86.4,
    }


def validate_projected_site_coordinates(
    site_x: Any,
    site_y: Any,
    *,
    study_bbox: Optional[Tuple[float, float, float, float]] = None,
    bbox_tolerance_m: float = 5.0,
) -> Dict[str, Any]:
    """Validate manual UTM coordinates (finite, non-zero, and within optional study bounding box)."""
    try:
        xv = float(site_x)
        yv = float(site_y)
    except (TypeError, ValueError):
        return {
            "valid": False,
            "error": (
                "Manual tank coordinates must be finite projected UTM numbers (Easting X, Northing Y). "
                "Enter valid coordinates or enable 'Auto-select optimal high-ground tank site from Reservoir Siting Advisor'."
            ),
            "bbox": study_bbox,
        }

    if not (math.isfinite(xv) and math.isfinite(yv)):
        return {
            "valid": False,
            "error": "Manual tank coordinates contain NaN/Inf. Enter finite UTM coordinates or enable automatic site selection.",
            "bbox": study_bbox,
        }

    if (abs(xv) < 1e-6 and abs(yv) < 1e-6) or abs(xv) < 1e-6:
        return {
            "valid": False,
            "error": (
                f"Invalid placeholder manual tank coordinates ({xv:.2f}, {yv:.2f}). "
                "Enter valid non-zero projected UTM coordinates inside the study area, or enable "
                "'Auto-select optimal high-ground tank site from Reservoir Siting Advisor'."
            ),
            "bbox": study_bbox,
        }

    if study_bbox is not None:
        min_x, min_y, max_x, max_y = study_bbox
        tol = max(float(bbox_tolerance_m), 0.0)
        if not (min_x - tol <= xv <= max_x + tol and min_y - tol <= yv <= max_y + tol):
            return {
                "valid": False,
                "error": (
                    f"Manual tank site ({xv:.2f}, {yv:.2f}) falls outside the projected UTM network/DEM bounding box "
                    f"X=[{min_x:.1f}, {max_x:.1f}] m, Y=[{min_y:.1f}, {max_y:.1f}] m. "
                    "Enter coordinates within the DEM extent or enable 'Auto-select optimal high-ground tank site from Reservoir Siting Advisor'."
                ),
                "bbox": study_bbox,
            }

    return {"valid": True, "error": "", "bbox": study_bbox}


def _derive_study_bbox(
    model: Optional[Mapping[str, Any]],
    auto_acq_result: Optional[Mapping[str, Any]] = None,
) -> Optional[Tuple[float, float, float, float]]:
    xs: List[float] = []
    ys: List[float] = []
    if model:
        coords = model.get("coordinates")
        if isinstance(coords, Mapping):
            for c in coords.values():
                if isinstance(c, (list, tuple)) and len(c) >= 2 and _is_finite(c[0]) and _is_finite(c[1]):
                    xs.append(float(c[0]))
                    ys.append(float(c[1]))
    if isinstance(auto_acq_result, Mapping):
        for pt in auto_acq_result.get("nodes_preview") or []:
            if isinstance(pt, Mapping) and _is_finite(pt.get("x")) and _is_finite(pt.get("y")):
                xs.append(float(pt["x"]))
                ys.append(float(pt["y"]))
        if not (xs and ys):
            bb = auto_acq_result.get("bbox_utm")
            if isinstance(bb, (list, tuple)) and len(bb) == 4 and all(_is_finite(v) for v in bb):
                return (float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]))
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def evaluate_live_network_construction(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    *,
    imported_baseline_network: Optional[Mapping[str, Any]] = None,
    starter_model_raw: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute Steps 1-3 non-mutatingly (GIS synthesis or legacy .inp) and Readiness Evaluation gates."""
    from hydraulics.sizing import synthesize_baseline_network
    from hydraulics.validation import (
        resolve_source_and_primary_feed,
        validate_config_inputs,
        validate_pipe_catalog,
        validate_project_inputs,
    )
    from remediation.topology import validate_network_topology
    from spatial.discretization import discretize_epanet_model, is_discretization_enabled
    from spatial.gis_io import apply_gis_overlays

    imported_net = imported_baseline_network if imported_baseline_network is not None else starter_model_raw
    cfg_dict = normalize_wds_config(cfg)
    mode = (cfg_dict.get("topology") or {}).get("input_mode", "gis_synthesis")
    out = empty_baseline_network_state(cfg_dict)

    try:
        validate_pipe_catalog((cfg_dict.get("pipes") or {}).get("material_table"))
        out["catalog_ok"] = True
    except Exception as exc:
        out["catalog_error"] = str(exc)

    cfg_for_check = cfg_dict
    if mode == "gis_synthesis":
        try:
            resolved_cfg, model, synth_audit = synthesize_baseline_network(cfg_dict)
            out["model"] = model
            out["resolved_cfg"] = resolved_cfg
            out["synthesis_audit"] = synth_audit
            out["discretization_audit"] = (synth_audit or {}).get("discretization_audit")
            out["has_model"] = True
            cfg_for_check = resolved_cfg
        except Exception as exc:
            out["synthesis_error"] = str(exc)
            out["topology_error"] = str(exc)
    else:
        if imported_net is not None:
            model_copy = copy.deepcopy(dict(imported_net))
            try:
                out["gis_overlay_counts"] = apply_gis_overlays(cfg_dict, model_copy)
                disc_cfg_live = (cfg_dict.get("topology") or {}).get("discretization")
                if is_discretization_enabled(disc_cfg_live):
                    model_copy, disc_aud = discretize_epanet_model(model_copy, cfg_dict)
                    out["discretization_audit"] = disc_aud
                out["model"] = model_copy
                out["has_model"] = True
                try:
                    resolved_legacy_cfg, _ = resolve_source_and_primary_feed(cfg_dict, model_copy)
                    out["resolved_cfg"] = resolved_legacy_cfg
                    cfg_for_check = resolved_legacy_cfg
                except ValueError:
                    pass
            except Exception as exc:
                out["synthesis_error"] = str(exc)
        else:
            out["topology_error"] = "Legacy .inp mode is enabled — supply an EPANET .inp Baseline Network."

    if out["model"] is None:
        try:
            validate_config_inputs(cfg_for_check)
            out["inputs_ok"] = True
        except Exception as exc:
            out["inputs_error"] = str(exc)
        return out

    try:
        validate_project_inputs(cfg_for_check, out["model"])
        out["inputs_ok"] = True
    except Exception as exc:
        out["inputs_error"] = str(exc)

    try:
        topo_rep = validate_network_topology(out["model"])
        out["topology_ok"] = bool(topo_rep.get("valid", False))
        out["topology_warnings"] = topo_rep.get("warnings", [])
        if not out["topology_ok"]:
            out["topology_error"] = "; ".join(topo_rep.get("errors", []))
    except Exception as exc:
        out["topology_error"] = str(exc)

    return out


def evaluate_live_drainage_validation(
    drain_cfg: Union[DrainageConfiguration, Mapping[str, Any]],
    active_mode: str,
) -> Dict[str, Any]:
    """Run live Module B DAG, zero-assumption runoff, and sanitary return-factor validation."""
    from drainage.collector_network import validate_collector_network

    cfg_dict = normalize_drainage_config(drain_cfg)
    out = empty_drainage_validation_state()
    if active_mode == MODE_FULL_CYCLE:
        f_ret = (cfg_dict.get("sanitary") or {}).get("wds_return_factor")
        if f_ret is None or not _is_finite(f_ret) or not (0.0 < float(f_ret) <= 1.0):
            out["return_factor_ok"] = False
            out["error"] = "Zero-assumption sanitary bridge guard: wds_return_factor (f_return) must be strictly in (0, 1]."
            return out
    try:
        dag = validate_collector_network(cfg_dict)
        out["ok"] = True
        out["node_count"] = len(dag["topo_nodes"])
        out["reach_count"] = len(dag["topo_reaches"])
    except Exception as exc:
        out["error"] = str(exc)
    return out


@dataclass(frozen=True)
class ReadinessReport:
    """Structured headless 5-stage Readiness Evaluation outcome."""

    wds_config: Dict[str, Any]
    drainage_config: Dict[str, Any]
    baseline_network_state: Dict[str, Any]
    drainage_state: Dict[str, Any]
    crs_status: Dict[str, Any]
    stages: List[Dict[str, Any]]
    all_ready: bool

    @property
    def live_state(self) -> Dict[str, Any]:
        return self.baseline_network_state


def evaluate_project_readiness(
    project_cfg: Union[ProjectConfiguration, Tuple[Any, Any]],
    *,
    active_mode: str = MODE_FULL_CYCLE,
    auto_select_tank_site: bool = True,
    imported_baseline_network: Optional[Mapping[str, Any]] = None,
    starter_model_raw: Optional[Mapping[str, Any]] = None,
    auto_acq_result: Optional[Mapping[str, Any]] = None,
    study_bbox: Optional[Tuple[float, float, float, float]] = None,
    baseline_network_state: Optional[Dict[str, Any]] = None,
    live_state: Optional[Dict[str, Any]] = None,
    drainage_state: Optional[Dict[str, Any]] = None,
) -> ReadinessReport:
    """Evaluate 5-stage Readiness Evaluation across GIS, Demands, Source/Tank, Standards/Drainage & Run Gate."""
    from hydraulics.demographics import resolve_demographic_demands

    if isinstance(project_cfg, ProjectConfiguration):
        wds_raw = project_cfg.wds
        drain_raw = project_cfg.drainage
    else:
        wds_raw, drain_raw = project_cfg

    mod_a_on = active_mode in {MODE_FULL_CYCLE, MODE_WDS_ONLY}
    mod_b_on = active_mode in {MODE_FULL_CYCLE, MODE_DRAINAGE_ONLY}

    cfg = normalize_wds_config(wds_raw) if wds_raw is not None else {}
    drain_cfg = normalize_drainage_config(drain_raw) if drain_raw is not None else {}

    eff_imported = imported_baseline_network if imported_baseline_network is not None else starter_model_raw
    eff_baseline_state = baseline_network_state if baseline_network_state is not None else live_state
    if eff_baseline_state is None:
        if mod_a_on and wds_raw is not None:
            eff_baseline_state = evaluate_live_network_construction(cfg, imported_baseline_network=eff_imported)
        else:
            eff_baseline_state = empty_baseline_network_state(cfg)

    eff_drain_state = drainage_state
    if eff_drain_state is None:
        if mod_b_on and drain_raw is not None:
            eff_drain_state = evaluate_live_drainage_validation(drain_cfg, active_mode)
        else:
            eff_drain_state = empty_drainage_validation_state()

    proj_meta = cfg.get("project") if cfg.get("project") else (drain_cfg.get("project") or {})
    crs_epsg = str((proj_meta or {}).get("crs_epsg") or "")
    crs_eval = evaluate_crs_metric_status(crs_epsg, eff_baseline_state.get("model"))
    eff_bbox = (
        study_bbox
        if study_bbox is not None
        else _derive_study_bbox(eff_baseline_state.get("model"), auto_acq_result=auto_acq_result)
    )

    stages: List[Dict[str, Any]] = []

    # Stage 1: GIS & Network
    if crs_eval["level"] == "error":
        s1_ok, s1_detail = False, f"Invalid UTM CRS ({crs_epsg})"
    elif mod_a_on:
        if not eff_baseline_state.get("has_model"):
            s1_ok, s1_detail = False, "Load streets & DEM (or built-in demo network)"
        elif not eff_baseline_state.get("topology_ok"):
            s1_ok, s1_detail = False, (eff_baseline_state.get("topology_error") or "Fix disconnected network topology")[:68]
        else:
            m = eff_baseline_state["model"]
            s1_ok, s1_detail = True, f"{crs_epsg} · {len(m['junctions'])} nodes, {len(m['pipes'])} pipes"
    else:
        if eff_drain_state.get("ok"):
            s1_ok, s1_detail = True, f"{crs_epsg} · {eff_drain_state['node_count']} drainage nodes"
        else:
            s1_ok, s1_detail = False, "Fix drainage nodes and reaches"
    stages.append({"stage": 1, "title": "1. GIS & Network", "ready": s1_ok, "status": "READY" if s1_ok else "ACTION NEEDED", "detail": s1_detail})

    # Stage 2: Demand & Curves
    if not mod_a_on:
        s2_ok, s2_detail = True, "Bypassed (Module B standalone)"
    else:
        demo = cfg.get("demographics") or {}
        try:
            d_res = resolve_demographic_demands(demo)
            pat = demo.get("hourly_pattern_24h") or []
            if len(pat) != 24 or sum(float(v) for v in pat) <= 0.0:
                s2_ok, s2_detail = False, "Supply 24 positive hourly diurnal multipliers"
            else:
                s2_ok, s2_detail = True, f"P={d_res['total_population']:,.0f} · Q_avg={d_res['q_avg_lps']:.2f} L/s"
        except Exception as exc:
            s2_ok, s2_detail = False, str(exc).splitlines()[-1].lstrip("- ")[:68]
    stages.append({"stage": 2, "title": "2. Demand & Curves", "ready": s2_ok, "status": "READY" if s2_ok else "ACTION NEEDED", "detail": s2_detail})

    # Stage 3: Source & Tank
    s3_ok = True
    if not mod_a_on:
        s3_ok, s3_detail = True, "Bypassed (Module B standalone)"
    else:
        src = cfg.get("source_and_storage") or {}
        gis = (cfg.get("topology") or {}).get("gis_synthesis") or {}
        h_min_s = src.get("tank_h_min_m")
        h_max_s = src.get("tank_h_max_m")
        h0_s = src.get("tank_init_level_m")
        q_g_s = src.get("spring_inflow_lps")
        h_min_head = src.get("tank_h_min_head_m")
        h_max_head = src.get("tank_h_max_head_m")
        s3_err = ""
        if not _is_finite(q_g_s) or float(q_g_s) < 0.0 or not str(src.get("source_yield_basis") or "").strip():
            s3_err = "Set explicit source inflow Q_g & yield provenance"
        elif not _is_finite(h_min_s) or not _is_finite(h_max_s) or float(h_max_s) <= float(h_min_s) or float(h_min_s) < 0.0:
            s3_err = "Ensure positive usable tank depth (0 <= h_min < h_max)"
        elif not _is_finite(h0_s) or not (float(h_min_s) <= float(h0_s) <= float(h_max_s)) or not str(src.get("initial_level_basis") or "").strip():
            s3_err = "Set explicit initial tank level h_0 in [h_min, h_max]"
        elif not _is_finite(h_min_head) or not _is_finite(h_max_head) or float(h_min_head) > float(h_max_head):
            s3_err = "Ensure Steady Peak H_min <= Steady Min H_max"
        elif (cfg.get("topology") or {}).get("input_mode") == "gis_synthesis":
            should_check_tank_site = (not auto_select_tank_site) or bool(eff_baseline_state.get("has_model"))
            if should_check_tank_site:
                tk_site = gis.get("tank_site") or {}
                tk_chk = validate_projected_site_coordinates(
                    tk_site.get("x"),
                    tk_site.get("y"),
                    study_bbox=eff_bbox,
                )
                if not tk_chk["valid"]:
                    s3_err = "Set valid non-zero Tank UTM (X, Y) inside network/DEM bbox"
            if not s3_err:
                srcs_l = gis.get("sources") or []
                if not srcs_l:
                    s3_err = "Define at least one Spring / Water Source"
                else:
                    s0 = srcs_l[0]
                    src_chk = validate_projected_site_coordinates(
                        s0.get("x"),
                        s0.get("y"),
                        study_bbox=eff_bbox,
                        bbox_tolerance_m=2000.0,
                    )
                    if not src_chk["valid"]:
                        s3_err = "Set valid non-zero Source UTM (X, Y) inside DEM bbox"
        if s3_err:
            s3_ok, s3_detail = False, s3_err
        else:
            s3_ok, s3_detail = True, f"h_usable={float(h_max_s) - float(h_min_s):.2f} m · Q_g={float(q_g_s):.2f} L/s"
    stages.append({"stage": 3, "title": "3. Source & Tank", "ready": s3_ok, "status": "READY" if s3_ok else "ACTION NEEDED", "detail": s3_detail})

    # Stage 4: Standards & Drainage
    crit = cfg.get("criteria") or {}
    s4_err = ""
    if mod_a_on:
        p_min_c = crit.get("p_min_m")
        p_max_c = crit.get("p_max_m")
        u_sc_c = crit.get("u_sc_mps")
        v_max_c = crit.get("v_max_mps")
        if not _is_finite(p_min_c) or not _is_finite(p_max_c) or float(p_min_c) < 0.0 or float(p_min_c) >= float(p_max_c):
            s4_err = "Ensure 0 <= P_min < P_max"
        elif not _is_finite(u_sc_c) or not _is_finite(v_max_c) or float(u_sc_c) < 0.0 or float(u_sc_c) >= float(v_max_c):
            s4_err = "Ensure 0 <= u_sc < v_max"
        elif not eff_baseline_state.get("catalog_ok"):
            s4_err = "Fix commercial pipe catalog"
        elif s2_ok and s3_ok and not eff_baseline_state.get("inputs_ok"):
            err_lines = [ln.strip().lstrip("- ") for ln in str(eff_baseline_state.get("inputs_error") or "").splitlines() if ln.strip()]
            s4_err = (err_lines[-1] if err_lines else "Fix WDS Configuration input validation errors")[:68]
    if not s4_err and mod_b_on:
        if not eff_drain_state.get("return_factor_ok", True):
            s4_err = "Set sanitary return factor f_return in (0, 1]"
        elif not eff_drain_state.get("ok"):
            s4_err = f"Drainage setup incomplete: {(eff_drain_state.get('error') or 'Check Drainage Configuration')[:44]}"
    if s4_err:
        s4_ok, s4_detail = False, s4_err
    elif mod_a_on:
        lbl_b = f" · Drainage {eff_drain_state['reach_count']} reaches" if mod_b_on else ""
        s4_ok, s4_detail = True, f"P=[{crit.get('p_min_m')},{crit.get('p_max_m')}]m{lbl_b}"
    else:
        s4_ok, s4_detail = True, f"Drainage {eff_drain_state['reach_count']} reaches"
    stages.append({"stage": 4, "title": "4. Standards & Drainage", "ready": s4_ok, "status": "READY" if s4_ok else "ACTION NEEDED", "detail": s4_detail})

    # Stage 5: Ready to Simulate
    missing_nums = [str(st_i["stage"]) for st_i in stages if not st_i["ready"]]
    s5_ok = len(missing_nums) == 0 and (not mod_a_on or bool(eff_baseline_state.get("inputs_ok")))
    if s5_ok:
        s5_detail = "All readiness gates passed — ready to simulate"
    elif missing_nums:
        s5_detail = f"Complete Stage(s) {', '.join(missing_nums)}"
    else:
        s5_detail = "Fix WDS Configuration input validation errors"
    stages.append({"stage": 5, "title": "5. Ready to Simulate", "ready": s5_ok, "status": "READY" if s5_ok else "ACTION NEEDED", "detail": s5_detail})

    return ReadinessReport(
        wds_config=cfg,
        drainage_config=drain_cfg,
        baseline_network_state=eff_baseline_state,
        drainage_state=eff_drain_state,
        crs_status=crs_eval,
        stages=stages,
        all_ready=s5_ok,
    )
