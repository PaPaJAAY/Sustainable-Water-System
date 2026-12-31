#!/usr/bin/env python3
"""
wds_engine.py
=============
100% Location-Agnostic Water Distribution System (WDS) Engineering Automation CLI.

Modular pipeline orchestrating:
  - solver_backends.py     : Local external_sources/ C-header parser + EPANET 2.2 / EPA SWMM 5.2 C-DLL wrappers
  - hydraulics_sizing.py   : Input validation, usable-depth tank sizing, Di vs DN & Darcy-Weisbach aging checks
  - network_remediator.py  : Data-driven elevation zoning, multi-hop bypass audit, auditable PRV calibration
  - qa_qc_auditor.py       : Programmatic .rpt parser & compliance gate (4 general scenarios)
  - report_builder.py      : 300 DPI matplotlib figures, openpyxl audit workbook, Word & Markdown reports

Usage:
  python wds_engine.py                                         # Interactive 6-stage wizard
  python wds_engine.py --config project_config.yaml --output ./WDS_Output
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import replace
import json
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple, Union

import yaml

ENGINE_DIR = Path(__file__).resolve().parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from hydraulics import (
    compute_engineering_sizing,
    run_n_minus_1_reliability_audit,
    synthesize_baseline_network,
    validate_project_inputs,
)
from project_config import WdsConfiguration, normalize_wds_config
from remediation import (
    auto_cluster_zones_and_prvs,
    build_epanet_scenario_model,
    remediate_and_calibrate,
)
from reporting import (
    WdsRunBundle,
    build_baseline_comparison_table,
    generate_excel_audit,
    generate_figures,
    generate_markdown_report,
    generate_word_report,
    run_qa_qc_audit,
)
from solvers import initialize_solver_backends, parse_epanet_inp
from spatial import (
    apply_gis_overlays,
    discretize_epanet_model,
    is_discretization_enabled,
)


# ==============================================================================
# 1. Interactive 6-Stage Location-Agnostic CLI Wizard (No Silent City Defaults)
# ==============================================================================

def _ask_required(prompt: str) -> str:
    while True:
        raw = input(f"  {prompt}: ").strip()
        if raw != "":
            return raw
        print("    -> Required input (no silent default permitted). Please enter a value.")


def _ask_optional(prompt: str, default_label: str = "") -> str:
    suffix = f" [{default_label}]" if default_label else " [leave blank for none]"
    return input(f"  {prompt}{suffix}: ").strip()


def run_interactive_wizard(default_output: Path) -> Tuple[Dict[str, Any], Path]:
    """Run the 6-stage interactive CLI intake wizard requiring explicit project inputs."""
    print("\n" + "=" * 74)
    print("  WDS ENGINEERING AUTOMATION — 6-STAGE INTERACTIVE INTAKE WIZARD")
    print("=" * 74)

    # Stage 1: Project & Demographics
    print("\n[Stage 1/6] Project & Demographics")
    title = _ask_required("Project title")
    municipality = _ask_required("City / Municipality name")
    crs_epsg = _ask_required("Target UTM CRS (e.g. EPSG:32633 or EPSG:32618)")
    out_raw = _ask_optional("Output root folder path", str(default_output))
    out_dir = Path(out_raw or str(default_output)).resolve()
    pop_res = int(_ask_required("Resident design population P_res (inhabitants)"))
    q_res = float(_ask_required("Resident per-capita daily demand q_res (L/person/day)"))
    pop_float = int(_ask_required("Floating / seasonal population P_f (inhabitants; enter 0 if none)"))
    same_q_f = True
    q_float = q_res
    if pop_float > 0:
        same_ans = (_ask_optional("Use same unit demand as residents for P_f? ('y'/'n')", "y") or "y").lower()
        same_q_f = same_ans.startswith("y")
        if not same_q_f:
            q_float = float(_ask_required("Floating per-capita daily demand q_f (L/person/day)"))
    alpha_h = float(_ask_required("Peak hourly factor alpha_h"))
    alpha_min = float(_ask_required("Minimum hourly factor alpha_min"))
    while True:
        pat_raw = _ask_required("24-hour diurnal multipliers (24 comma-separated values)")
        pattern = [float(v.strip()) for v in pat_raw.split(",") if v.strip()]
        if len(pattern) == 24:
            break
        print(f"    -> Expected exactly 24 values, got {len(pattern)}. Please re-enter.")

    # Stage 2: Raw GIS Spatial Inputs (Primary) or Optional Legacy .inp
    print("\n[Stage 2/6] Network Geometry & Raw GIS Inputs")
    topo_mode = (_ask_optional("Input mode ('gis_synthesis' or 'legacy_inp')", "gis_synthesis") or "gis_synthesis").lower()
    gis_cfg: Optional[Dict[str, Any]] = None
    starter_inp_resolved: Optional[str] = None
    dem_csv: Optional[str] = None
    osm_csv: Optional[str] = None
    res_id: Optional[str] = None

    if topo_mode == "legacy_inp":
        starter_inp_str = _ask_required("Path to legacy starter EPANET network file (.inp)")
        dem_csv = _ask_optional("Optional DEM ground elevation CSV") or None
        osm_csv = _ask_optional("Optional OSM road-aligned lengths CSV") or None
        starter_path = Path(starter_inp_str)
        if not starter_path.exists():
            sys.exit(f"ERROR: Starter network file not found: {starter_path}")
        starter_inp_resolved = str(starter_path.resolve())
        tmp_model = parse_epanet_inp(starter_path)
        res_id = next(iter(tmp_model.get("reservoirs", {})), "") or next(iter(tmp_model.get("tanks", {})), "")
    else:
        topo_mode = "gis_synthesis"
        links_file = _ask_required("Street / pipe alignment file (.geojson, osm_edges.csv, .kml, .kmz)")
        nodes_file = _ask_optional("Demand nodes file (.csv/.geojson/.kml/.kmz; blank = auto-extract street intersections)") or None
        dem_file = _ask_required("DEM topography file (.tif/.tiff GeoTIFF or dem_points.csv / node elevations CSV)")
        src_id = _ask_optional("Primary source / reservoir ID", "R1") or "R1"
        src_x = float(_ask_required(f"Source '{src_id}' Easting X (m in {crs_epsg})"))
        src_y = float(_ask_required(f"Source '{src_id}' Northing Y (m in {crs_epsg})"))
        tank_x = float(_ask_optional("Tank site Easting X (m)", str(src_x)) or str(src_x))
        tank_y = float(_ask_optional("Tank site Northing Y (m)", str(src_y)) or str(src_y))
        sinuosity = float(_ask_optional("Straight-segment sinuosity factor (>= 1.0)", "1.0") or "1.0")
        alloc_method = _ask_optional(
            "Demand allocation ('proportional_weights', 'incident_pipe_length', 'uniform')",
            "proportional_weights" if nodes_file else "incident_pipe_length",
        ) or ("proportional_weights" if nodes_file else "incident_pipe_length")
        res_id = src_id
        gis_cfg = {
            "nodes_file": nodes_file,
            "links_file": links_file,
            "dem_file": dem_file,
            "sources": [{"id": src_id, "x": src_x, "y": src_y, "elev_m": None, "min_head_m": None, "max_head_m": None}],
            "tank_site": {"id": "T1", "x": tank_x, "y": tank_y, "z_min_m": None},
            "snap_tolerance_m": 2.0,
            "use_3d_length": True,
            "sinuosity_factor": sinuosity,
            "demand_allocation_method": alloc_method,
        }

    # Stage 3: Source & Storage Tank Rules (Zero-Assumption Explicit Inputs)
    print("\n[Stage 3/6] Source & Storage Tank Rules")
    q_in = float(_ask_required("Upstream transmission/spring inflow Q_g (L/s; enter 0.0 for batch/intermittent supply)"))
    q_in_basis = _ask_required("Source yield provenance (source_yield_basis, e.g., measured_spring_gauge)")
    z_min = float(_ask_required("Tank invert elevation z_min (m a.s.l.)"))
    h_min = float(_ask_required("Tank minimum operating depth h_min (m, dead storage floor)"))
    h_max = float(_ask_required("Tank maximum operating depth h_max (m)"))
    h_init = float(_ask_required(f"Explicit initial tank water level h_0 (m within [{h_min}, {h_max}])"))
    h_init_basis = _ask_required("Initial tank level provenance (initial_level_basis, e.g., operational_midnight_setpoint)")
    h_min_head = float(_ask_required("Steady Peak boundary head H_min (m a.s.l.)"))
    h_max_head = float(_ask_required("Steady Min boundary head H_max (m a.s.l.)"))
    n_hyd = int(_ask_required("Simultaneous firefighting hydrants n_f"))
    q_fire = float(_ask_required("Firefighting flow per hydrant Q_f (L/s)"))
    t_fire = float(_ask_required("Firefighting duration t_f (hours)"))
    t_res = float(_ask_required("Emergency outage reserve duration t_r (hours)"))

    # Stage 4: Pipe Material Catalog & Head-Loss Law
    print("\n[Stage 4/6] Pipe Material Catalog & Head-Loss Law")
    hl_form = _ask_required("Head-loss formula ('H-W' or 'D-W')").upper()
    base_rough = float(_ask_required("Baseline roughness (C for H-W, eps mm for D-W)"))
    rem_rough = float(_ask_required("Remediated roughness (C for H-W, eps mm for D-W)"))
    v_des = float(_ask_required("Primary feed design velocity V_design (m/s)"))
    eps_age = float(_ask_required("Darcy-Weisbach rough-pipe aging roughness eps (mm)"))
    sizing_basis = _ask_optional("Primary feed sizing basis ('internal_bore' or 'nominal_bore')", "internal_bore") or "internal_bore"
    overflow_policy = _ask_optional("Catalog overflow policy ('error' or 'warn')", "error") or "error"

    print("  Enter commercial pipe catalog rows as 'DN,De_mm,s_mm,Material' (blank line to finish):")
    mat_table = []
    while True:
        row_str = input("    Pipe row (e.g. 200,219.1,4.0,Steel): ").strip()
        if not row_str:
            if mat_table:
                break
            print("    -> At least one pipe catalog entry is required.")
            continue
        parts = [p.strip() for p in row_str.split(",")]
        if len(parts) != 4:
            print("    -> Format must be: DN,De_mm,s_mm,Material")
            continue
        mat_table.append({"dn": float(parts[0]), "de_mm": float(parts[1]), "s_mm": float(parts[2]), "material": parts[3]})

    # Stage 5: Hydraulic Design Criteria
    print("\n[Stage 5/6] Hydraulic Design Criteria")
    p_min = float(_ask_required("Minimum allowable pressure P_min (m)"))
    p_max = float(_ask_required("Maximum allowable pressure P_max (m)"))
    dh_max = float(_ask_required("Maximum diurnal pressure swing Delta_H_max (m)"))
    v_max = float(_ask_required("Maximum allowable velocity v_max (m/s)"))
    u_sc = float(_ask_required("Minimum self-cleansing velocity u_sc (m/s)"))

    # Stage 6: Data-Driven Zoning & Calibration Policy
    print("\n[Stage 6/6] Zoning & Calibration Rules")
    hl_margin = float(_ask_optional("Optional zoning headloss_margin_m", "0.0") or "0.0")
    p_buf = float(_ask_optional("Optional zoning pressure_buffer_m", "0.0") or "0.0")
    non_conv = _ask_optional("Calibration non_convergence_policy ('error' or 'best_candidate')", "error") or "error"

    cfg: Dict[str, Any] = {
        "project": {"title": title, "municipality": municipality, "crs_epsg": crs_epsg, "author": "WDS Engineering Automation Framework"},
        "assumptions": ["Parameters explicitly supplied via interactive 6-stage CLI wizard."],
        "demographics": {
            "resident_population": pop_res,
            "resident_per_capita_lpd": q_res,
            "floating_population": pop_float,
            "floating_same_unit_demand": same_q_f,
            "floating_per_capita_lpd": q_float,
            "floating_allocation_mode": "uniform_proportional",
            "population": pop_res + pop_float,
            "per_capita_demand_lpd": q_res,
            "peak_hourly_factor": alpha_h,
            "min_hourly_factor": alpha_min,
            "hourly_pattern_24h": pattern,
        },
        "topology": {
            "input_mode": topo_mode,
            "gis_synthesis": gis_cfg,
            "starter_inp": starter_inp_resolved,
            "dem_elevations_csv": dem_csv,
            "osm_lengths_csv": osm_csv,
            "source_reservoir_id": res_id,
            "tank_id": "T1",
            "inflow_node_id": "INFLOW_NODE",
            "primary_feed_pipe_id": None,
        },
        "source_and_storage": {
            "spring_inflow_lps": q_in,
            "source_yield_basis": q_in_basis,
            "eps_convert_reservoir_to_tank": True,
            "tank_bottom_elev_m": z_min,
            "tank_h_min_m": h_min,
            "tank_h_max_m": h_max,
            "tank_init_level_m": h_init,
            "initial_level_basis": h_init_basis,
            "tank_h_min_head_m": h_min_head,
            "tank_h_max_head_m": h_max_head,
            "firefighting": {
                "n_hydrants": n_hyd,
                "flow_per_hydrant_lps": q_fire,
                "combined_flow": False,
                "duration_hours": t_fire,
            },
            "emergency_reserve_hours": t_res,
        },
        "pipes": {
            "headloss_formula": hl_form,
            "baseline_roughness": base_rough,
            "remediated_roughness": rem_rough,
            "aging_roughness_mm": eps_age,
            "design_velocity_mps": v_des,
            "sizing_basis": sizing_basis,
            "catalog_overflow_policy": overflow_policy,
            "material_table": mat_table,
            "pipe_upgrades": {},
        },
        "criteria": {
            "p_min_m": p_min,
            "p_max_m": p_max,
            "delta_h_max_m": dh_max,
            "v_max_mps": v_max,
            "u_sc_mps": u_sc,
            "eps_recovery_tol_m": 0.02,
            "swmm_continuity_tol_pct": 1.0,
        },
        "zoning": {
            "mode": "auto",
            "headloss_margin_m": hl_margin,
            "pressure_buffer_m": p_buf,
            "zones": [],
            "prvs": [],
        },
        "calibration": {
            "max_iterations": 20,
            "stagnation_limit": 3,
            "non_convergence_policy": non_conv,
        },
    }

    if gis_cfg is not None:
        gis_cfg["sources"][0]["min_head_m"] = h_min_head
        gis_cfg["sources"][0]["max_head_m"] = h_max_head
        gis_cfg["tank_site"]["z_min_m"] = z_min

    starter_model, _ = build_or_load_baseline_network(cfg)
    zones, prvs, _ = auto_cluster_zones_and_prvs(cfg, starter_model)
    print(f"  -> Clustered {len(starter_model['junctions'])} junctions into {len(zones)} elevation zone(s) with {len(prvs)} series PRV(s).")

    cfg_out = out_dir / "00_Engine_and_Config" / "project_config.yaml"
    cfg_out.parent.mkdir(parents=True, exist_ok=True)
    with open(cfg_out, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
    print(f"\n  Saved generated configuration to: {cfg_out}")
    return cfg, out_dir


# ==============================================================================
# 2. End-to-End Orchestrator (Locked 4-Stage Engineering Sequence)
# ==============================================================================

def resolve_topology_mode(cfg: Union[WdsConfiguration, Mapping[str, Any]]) -> str:
    """Resolve whether to build the network from raw GIS inputs or import a legacy .inp."""
    cfg_dict = normalize_wds_config(cfg)
    topo = cfg_dict.get("topology", {})
    explicit = str(topo.get("input_mode") or "").strip().lower()
    if explicit in {"gis_synthesis", "legacy_inp"}:
        return explicit
    if explicit:
        raise ValueError(f"Unsupported topology.input_mode '{explicit}'. Use 'gis_synthesis' or 'legacy_inp'.")
    gis = topo.get("gis_synthesis")
    if isinstance(gis, dict) and (gis.get("links_file") or gis.get("links")):
        return "gis_synthesis"
    if topo.get("starter_inp"):
        return "legacy_inp"
    raise ValueError(
        "Missing network topology inputs: configure `topology.gis_synthesis` (raw GIS links/DEM/sources/tank) "
        "or explicitly set `topology.input_mode: legacy_inp` with `topology.starter_inp`."
    )


def _resolve_starter_inp(cfg: Dict[str, Any], cfg_path: Optional[Path]) -> Path:
    raw_val = cfg.get("topology", {}).get("starter_inp")
    if not raw_val:
        raise FileNotFoundError("Legacy .inp mode selected, but topology.starter_inp is empty.")
    raw = Path(str(raw_val))
    if raw.exists():
        return raw.resolve()
    search_bases = [Path.cwd(), ENGINE_DIR, ENGINE_DIR.parent, ENGINE_DIR.parent.parent]
    if cfg_path:
        search_bases.insert(0, cfg_path.resolve().parent)
    for base in search_bases:
        cand = base / raw
        if cand.exists():
            return cand.resolve()
    raise FileNotFoundError(f"Starter network .inp file not found: {raw}")


def build_baseline_network_bundle(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    cfg_path: Optional[Path] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Execute Steps 1-3 non-mutatingly and return (resolved_cfg, baseline_network, synthesis_audit, discretization_audit)."""
    cfg_work = normalize_wds_config(cfg)
    mode = resolve_topology_mode(cfg_work)
    base_dir = cfg_path.resolve().parent if cfg_path else None

    if mode == "gis_synthesis":
        resolved_cfg, model, synthesis_audit = synthesize_baseline_network(cfg_work, config_base_dir=base_dir)
        validate_project_inputs(resolved_cfg, model)
        disc_audit = (synthesis_audit or {}).get("discretization_audit")
        return resolved_cfg, model, synthesis_audit, disc_audit

    # Optional secondary mode: legacy pre-built EPANET .inp import
    starter_inp = _resolve_starter_inp(cfg_work, cfg_path)
    starter_model = parse_epanet_inp(starter_inp)
    apply_gis_overlays(cfg_work, starter_model, config_base_dir=base_dir)
    disc_cfg = (cfg_work.get("topology") or {}).get("discretization")
    disc_audit: Optional[Dict[str, Any]] = None
    if is_discretization_enabled(disc_cfg):
        starter_model, disc_audit = discretize_epanet_model(starter_model, cfg_work)
    validate_project_inputs(cfg_work, starter_model)
    return cfg_work, starter_model, None, disc_audit


def build_or_load_baseline_network(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    cfg_path: Optional[Path] = None,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Backwards-compatible Steps 1-3 wrapper returning (baseline_network, synthesis_audit)."""
    _resolved_cfg, model, synthesis_audit, disc_audit = build_baseline_network_bundle(cfg, cfg_path=cfg_path)
    if synthesis_audit is None and disc_audit is not None:
        model["_discretization_audit"] = disc_audit
    return model, synthesis_audit


def execute_pipeline(
    cfg: Union[WdsConfiguration, Mapping[str, Any]],
    out_dir: Path,
    cfg_path: Optional[Path] = None,
    external_sources_dir: Optional[Path] = None,
    auto_calibrate: bool = True,
    auto_upsize: bool = False,
    baseline_snapshot: Optional[Dict[str, Any]] = None,
    prebuilt_baseline: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute the full location-agnostic WDS automation pipeline in strict 4-stage engineering order."""
    cfg_input = normalize_wds_config(cfg)
    for sub in ("00_Engine_and_Config", "01_EPANET_Models", "02_SWMM_Verification", "03_Figures", "04_Report"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)

    epanet_dir = out_dir / "01_EPANET_Models"
    swmm_dir = out_dir / "02_SWMM_Verification"
    fig_dir = out_dir / "03_Figures"
    rep_dir = out_dir / "04_Report"

    print("[1/7] Initializing local EPANET & EPA SWMM source backends...")
    ep_backend, sw_backend, provenance, stub_dir = initialize_solver_backends(
        out_dir / "00_Engine_and_Config",
        external_sources_dir=external_sources_dir,
    )
    print(
        f"      EPANET: {provenance['EPANET'].active_backend} "
        f"(header={provenance['EPANET'].header_version_code}, runtime={provenance['EPANET'].runtime_version_code}, "
        f"verified={provenance['EPANET'].version_verified})"
    )
    print(
        f"      SWMM  : {provenance['EPA_SWMM'].active_backend} "
        f"(header={provenance['EPA_SWMM'].header_version_code}, runtime={provenance['EPA_SWMM'].runtime_version_code}, "
        f"verified={provenance['EPA_SWMM'].version_verified})"
    )

    topo_mode = resolve_topology_mode(cfg_input)
    print(f"[2/7] Executing Steps 1-3 ({topo_mode}): CRS/GIS ingestion, length/DEM refinement & mathematical initial sizing...")
    if isinstance(prebuilt_baseline, Mapping) and prebuilt_baseline.get("model") is not None:
        cfg_work = normalize_wds_config(prebuilt_baseline.get("resolved_cfg") or cfg_input)
        starter_model = copy.deepcopy(prebuilt_baseline["model"])
        synthesis_audit = copy.deepcopy(prebuilt_baseline.get("synthesis_audit"))
        discretization_audit = copy.deepcopy(
            prebuilt_baseline.get("discretization_audit")
            or (synthesis_audit or {}).get("discretization_audit")
            or starter_model.pop("_discretization_audit", None)
        )
        validate_project_inputs(cfg_work, starter_model)
    else:
        cfg_work, starter_model, synthesis_audit, discretization_audit = build_baseline_network_bundle(
            cfg_input, cfg_path=cfg_path
        )
    if synthesis_audit is not None:
        (out_dir / "00_Engine_and_Config" / "gis_synthesis_audit.json").write_text(
            json.dumps(synthesis_audit, indent=2), encoding="utf-8"
        )
        print(
            f"      Synthesized {synthesis_audit['junction_count']} junctions & {synthesis_audit['pipe_count']} pipes "
            f"(L={synthesis_audit['total_refined_length_m']} m, z={synthesis_audit['elevation_min_m']}-{synthesis_audit['elevation_max_m']} m)"
        )
    if discretization_audit is not None:
        print(
            f"      Discretization: {discretization_audit['raw_node_count']}->{discretization_audit['final_node_count']} nodes, "
            f"{discretization_audit['raw_link_count']}->{discretization_audit['final_link_count']} links "
            f"(L_splits=+{discretization_audit['nodes_inserted_length']}, dZ_splits=+{discretization_audit['nodes_inserted_elevation']}, "
            f"micro_merges=-{discretization_audit['nodes_merged_micro']})"
        )
    sizing = compute_engineering_sizing(cfg_work, starter_model)

    print("[3/7] Running EPANET 2.2 Baseline scenario...")
    m_base = build_epanet_scenario_model(cfg_work, sizing, starter_model, "Baseline", [], {})
    ep_base = ep_backend.solve_model(m_base, epanet_dir, "Baseline")

    print("[4/7] Running data-driven zoning, multi-hop bypass audit & PRV calibration (Peak & Min)...")
    rem = remediate_and_calibrate(
        cfg_work,
        sizing,
        starter_model,
        ep_backend,
        epanet_dir,
        auto_calibrate=auto_calibrate,
        auto_upsize=auto_upsize,
    )
    zones = rem["zones"]
    prvs = rem["prvs"]
    pipe_upgrades = rem["pipe_upgrades"]
    ep_peak = rem["ep_peak"]
    ep_min = rem["ep_min"]

    print("[5/7] Running EPANET 2.2 Remediated_EPS (24h)...")
    m_eps = build_epanet_scenario_model(cfg_work, sizing, starter_model, "Remediated_EPS", prvs, pipe_upgrades)
    ep_eps = ep_backend.solve_model(m_eps, epanet_dir, "Remediated_EPS")

    print("[6/7] Running EPA SWMM 5.2 Dynamic-Wave cross-verification...")
    swmm_res = sw_backend.build_and_run_verification(cfg_work, sizing, m_base, ep_base["parsed"], swmm_dir)

    # Update weighted mean diameter after remediated upgrades
    rem_pipes = (rem.get("m_peak") or {}).get("pipes") or {}
    if rem_pipes:
        tot_l_rem = sum(float(p["length"]) for p in rem_pipes.values())
        if tot_l_rem > 0.0:
            sizing["weighted_mean_diam_mm"] = round(
                sum(float(p["length"]) * float(p["diameter"]) for p in rem_pipes.values()) / tot_l_rem,
                2,
            )

    # Optional Stage 6b: Zero-Assumption N-1 Pipe Breakage Contingency (PDA) & Isolation Valve Audit
    n1_audit: Optional[Dict[str, Any]] = None
    n1_cfg = cfg_work.get("n_minus_1") if isinstance(cfg_work.get("n_minus_1"), dict) else {}
    if bool(n1_cfg.get("enabled", False)):
        print("[6b/7] Running N-1 pipe breakage contingency (EPANET 2.2 PDA) & isolation valve placement audit...")
        peak_flows_map = {
            lid: float(ld.get("flow_lps", 0.0))
            for lid, ld in (ep_peak["parsed"]["link_blocks"][0][1] if ep_peak["parsed"]["link_blocks"] else {}).items()
        }
        n1_audit = run_n_minus_1_reliability_audit(
            cfg=cfg_work,
            sizing=sizing,
            remediated_model=rem["m_peak"],
            ep_backend=ep_backend,
            work_dir=epanet_dir / "N_Minus_1_PDA",
            peak_link_flows=peak_flows_map,
        )

    print("[7/7] Running QA/QC gate, generating 300 DPI figures & compiling reports...")
    prv_ids = [p["id"] for p in prvs]
    qa = run_qa_qc_audit(
        cfg_work, sizing, ep_base, ep_peak, ep_min, ep_eps, swmm_res, prv_ids,
        bypass_audit=rem["bypass_audit"],
        calibration_summary=rem["calibration_summary"],
    )
    run_bundle = WdsRunBundle(
        cfg=cfg_work,
        sizing=sizing,
        m_peak=rem["m_peak"],
        zones=zones,
        prvs=prvs,
        zoning_audit=rem["zoning_audit"],
        ep_base=ep_base,
        ep_peak=ep_peak,
        ep_min=ep_min,
        ep_eps=ep_eps,
        qa=qa,
        swmm_res=swmm_res,
        provenance=provenance,
        discretization_audit=discretization_audit,
        n_minus_1_audit=n1_audit,
    ).with_hgl_profile()
    fig_paths = generate_figures(run_bundle, fig_dir)
    wds_hgl_profile = run_bundle.wds_hgl_profile

    qa_json: Dict[str, Any] = {
        "project": cfg_work["project"],
        "data_provenance": cfg_work.get("data_provenance") or {},
        "topology_mode": topo_mode,
        "synthesis_audit": synthesis_audit,
        "discretization_audit": discretization_audit,
        "wds_hgl_profile": wds_hgl_profile,
        "sizing": {k: v for k, v in sizing.items() if k != "hourly_balance"},
        "zoning_audit": rem["zoning_audit"],
        "bypass_audit": rem["bypass_audit"],
        "calibration_summary": rem["calibration_summary"],
        "zoning_summary": {"zones": zones, "prvs": prvs},
        "n_minus_1_audit": n1_audit,
        "qa": qa,
        "provenance_dir": str(stub_dir),
    }

    eff_baseline = baseline_snapshot if baseline_snapshot is not None else cfg_work.get("baseline_snapshot")
    baseline_comparison = (
        build_baseline_comparison_table(eff_baseline, qa_json)
        if isinstance(eff_baseline, dict) and eff_baseline
        else None
    )
    qa_json["baseline_comparison"] = baseline_comparison
    run_bundle = replace(run_bundle, baseline_comparison=baseline_comparison)

    generate_excel_audit(run_bundle, rep_dir / "WDS_Hydraulic_Audit.xlsx")
    generate_word_report(run_bundle, fig_paths, rep_dir / "WDS_Technical_Report.docx")
    generate_markdown_report(run_bundle, fig_paths, rep_dir / "WDS_Technical_Report.md")

    (rep_dir / "qa_qc_summary.json").write_text(json.dumps(qa_json, indent=2), encoding="utf-8")

    p1s = sizing["p1_sizing"]
    print("\n=== WDS AUTOMATION v2 COMPLETE ===")
    print(f"Output Root           : {out_dir}")
    print(
        f"Feed Transmission Mode: {p1s['transmission_mode'].upper()} "
        f"(pump_required={p1s['pump_required']}, H_p={p1s['pump_head_m']} m, P_shaft={p1s['pump_power_kw']} kW)"
    )
    print(f"Calibration Status    : {qa['calibration_status']} ({qa['calibration_termination_reason']}, {qa['calibration_iterations']} iter)")
    print(f"Multi-Hop Bypass Audit: {'PASS' if qa['bypass_audit_passed'] else 'FAIL'}")
    print(f"Baseline Exceedances  : {qa['baseline_exceed_pmax_count']}/{qa['n_junctions']} (P = {qa['baseline_p_min_m']}-{qa['baseline_p_max_m']} m)")
    print(f"Remediated Peak       : {qa['remediated_peak_p_min_m']}-{qa['remediated_peak_p_max_m']} m (Violations: {qa['remediated_peak_violations']})")
    print(f"Remediated Min        : {qa['remediated_min_p_min_m']}-{qa['remediated_min_p_max_m']} m (Violations: {qa['remediated_min_violations']})")
    print(f"Max Diurnal Delta_H   : {qa['max_diurnal_dh_m']} m (Violations: {qa['diurnal_dh_violations']})")
    print(f"24h EPS Tank Recovery : |h24 - h0| = {qa['eps_recovery_diff_m']} m (in_band={qa['eps_tank_within_operating_band']}, PASS={qa['eps_recovery_pass']})")
    print(f"Pipes > v_max         : {qa['pipes_exceed_vmax'] or 'None'}")
    print(f"SWMM Continuity Error : {qa['swmm_continuity_error_pct']}% (PASS={qa['swmm_continuity_pass']}, backend={swmm_res['backend']})")
    return qa_json


def main() -> None:
    parser = argparse.ArgumentParser(description="Location-Agnostic WDS Engineering Automation Framework (v2)")
    parser.add_argument("--config", type=str, default=None, help="Path to YAML configuration file")
    parser.add_argument("--output", type=str, default="wds_output", help="Root output directory")
    parser.add_argument("--external-sources", type=str, default=None, help="Path to local external_sources/ directory")
    parser.add_argument("--no-calibrate", action="store_true", help="Disable closed-loop PRV calibration")
    parser.add_argument("--auto-upsize", action="store_true", help="Automatically upsize pipes exceeding v_max")
    parser.add_argument("--interactive", action="store_true", help="Force interactive 6-stage CLI wizard")
    args = parser.parse_args()

    out_dir = Path(args.output).resolve()
    cfg_path: Optional[Path] = None

    if args.interactive or args.config is None:
        cfg, out_dir = run_interactive_wizard(out_dir)
    else:
        cfg_path = Path(args.config).resolve()
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)

    ext_dir = Path(args.external_sources).resolve() if args.external_sources else None
    execute_pipeline(
        cfg=cfg,
        out_dir=out_dir,
        cfg_path=cfg_path,
        external_sources_dir=ext_dir,
        auto_calibrate=not args.no_calibrate,
        auto_upsize=args.auto_upsize,
    )


if __name__ == "__main__":
    main()
