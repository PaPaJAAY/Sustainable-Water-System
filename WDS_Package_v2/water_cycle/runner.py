"""Headless Mode 1/2/3 water-cycle orchestrator and authoritative compliance scorecard."""
from __future__ import annotations

import copy
import io
import json
import shutil
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Union

import yaml

from project_config import (
    MODE_DRAINAGE_ONLY,
    MODE_FULL_CYCLE,
    MODE_WDS_ONLY,
    DrainageConfiguration,
    ProjectConfiguration,
    WdsConfiguration,
    detect_config_format,
    normalize_drainage_config,
    normalize_wds_config,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _archive_gis_input_rasters(out_path: Path, prov_payload: Mapping[str, Any]) -> List[str]:
    """Copy active GEM-15 DTM/DSM GeoTIFFs and metadata JSON into `<run_dir>/gis_inputs/`."""
    dem_prov = prov_payload.get("dem")
    if not isinstance(dem_prov, Mapping):
        return []
    archived: List[str] = []
    seen_names: set[str] = set()
    gis_dir = out_path / "gis_inputs"
    for key in ("dtm_geotiff_path", "dsm_geotiff_path", "meta_json_path"):
        raw_p = dem_prov.get(key)
        if not raw_p or not str(raw_p).strip():
            continue
        src = Path(str(raw_p))
        if not (src.exists() and src.is_file()):
            continue
        if src.name in seen_names:
            continue
        seen_names.add(src.name)
        gis_dir.mkdir(parents=True, exist_ok=True)
        dest = gis_dir / src.name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        archived.append(f"gis_inputs/{dest.name}")
    return archived


def evaluate_module_a_compliance(qa_data: Optional[Mapping[str, Any]]) -> bool:
    """Return True when Module A QA/QC summary passes all hydraulic, calibration & SWMM gates."""
    if not qa_data:
        return True
    qa = qa_data.get("qa") or {}
    return bool(
        qa.get("calibration_status") == "CONVERGED"
        and qa.get("bypass_audit_passed", False)
        and qa.get("remediated_peak_violations", 1) == 0
        and qa.get("remediated_min_violations", 1) == 0
        and qa.get("diurnal_dh_violations", 1) == 0
        and len(qa.get("pipes_exceed_vmax", [])) == 0
        and qa.get("eps_recovery_pass", False)
        and qa.get("swmm_continuity_pass", False)
    )


def evaluate_module_b_compliance(drain_data: Optional[Mapping[str, Any]]) -> bool:
    """Return True when Module B drainage summary passes partial-flow, cover & SWMM gates."""
    if not drain_data:
        return True
    d_sol = drain_data.get("solved") or {}
    d_sw = drain_data.get("swmm_verification") or {}
    return bool(
        d_sol.get("all_filling_pass")
        and d_sol.get("all_vmax_pass")
        and d_sol.get("all_cover_pass")
        and d_sw.get("overall_pass")
    )


def build_master_scorecard(
    qa_data: Optional[Mapping[str, Any]],
    drain_data: Optional[Mapping[str, Any]],
    transmission_data: Optional[Mapping[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], bool, bool]:
    """Build unified QA/QC scorecard rows and module compliance verdicts across Module 0, A and B."""
    master_rows: List[Dict[str, Any]] = []
    mod_a_pass = evaluate_module_a_compliance(qa_data)
    mod_b_pass = evaluate_module_b_compliance(drain_data)

    if transmission_data and transmission_data.get("enabled"):
        hyd = transmission_data.get("hydraulics") or {}
        sb = transmission_data.get("spring_box") or {}
        wh = transmission_data.get("water_hammer") or {}
        master_rows.append({
            "Module": "Module 0 (Transmission Exe #1)",
            "Verification Gate": "Spring Box, Siphon-Free Alignment, PN16 & Water Hammer",
            "Observed": (
                f"Q_g={transmission_data.get('q_g_lps')} L/s | v={hyd.get('velocity_mps')} m/s | "
                f"dH_aged={hyd.get('dh_aged_m')} m | Surge={wh.get('governing_surge_m')} m | "
                f"SpringBox={'PASS' if sb.get('overall_pass') else 'FAIL'}"
            ),
            "Status": "PASS" if transmission_data.get("overall_pass") else "FAIL",
        })

    if qa_data:
        qa = qa_data["qa"]
        pipes_vmax = qa.get("pipes_exceed_vmax") or []
        master_rows.extend([
            {
                "Module": "Module A (WDS)",
                "Verification Gate": "PRV Calibration & Cross-Zone Bypass Audit",
                "Observed": f"{qa.get('calibration_status')} ({qa.get('calibration_iterations')} iter) | bypass_pass={qa.get('bypass_audit_passed')}",
                "Status": "PASS" if (qa.get("calibration_status") == "CONVERGED" and qa.get("bypass_audit_passed")) else "FAIL",
            },
            {
                "Module": "Module A (WDS)",
                "Verification Gate": "Remediated Peak / Min Pressures & Swing",
                "Observed": f"Peak {qa['remediated_peak_p_min_m']}–{qa['remediated_peak_p_max_m']} m ({qa['remediated_peak_violations']} viol) | Min {qa['remediated_min_p_min_m']}–{qa['remediated_min_p_max_m']} m ({qa['remediated_min_violations']} viol)",
                "Status": "PASS" if (qa["remediated_peak_violations"] == 0 and qa["remediated_min_violations"] == 0 and qa["diurnal_dh_violations"] == 0) else "FAIL",
            },
            {
                "Module": "Module A (WDS)",
                "Verification Gate": "Maximum Velocity Limit (v_max)",
                "Observed": f"{len(pipes_vmax)} pipe(s) exceeding v_max",
                "Status": "PASS" if len(pipes_vmax) == 0 else "FAIL",
            },
            {
                "Module": "Module A (WDS)",
                "Verification Gate": "24h EPS Tank Balance & SWMM 5.2 Continuity",
                "Observed": f"|h24-h0|={qa['eps_recovery_diff_m']} m | SWMM={qa['swmm_continuity_error_pct']}%",
                "Status": "PASS" if (qa["eps_recovery_pass"] and qa["swmm_continuity_pass"]) else "FAIL",
            },
        ])

    if drain_data:
        d_sol = drain_data["solved"]
        d_sw = drain_data["swmm_verification"]
        d_br = drain_data.get("wds_bridge") or {}
        if d_br.get("enabled"):
            master_rows.append({
                "Module": "Bridge (A -> B)",
                "Verification Gate": "Automated Sanitary Return-Flow Bridge",
                "Observed": f"Q_avg={d_br['wds_q_avg_lps']} L/s × f={d_br['return_factor']} -> Q_san,avg={d_br['q_san_avg_lps']} L/s (Peak {d_br['q_san_peak_lps']} L/s)",
                "Status": "LINKED",
            })
        master_rows.extend([
            {
                "Module": "Module B (Drainage)",
                "Verification Gate": "Collector Partial-Flow (y/D), v_max & Min Cover",
                "Observed": f"{len(d_sol['reaches'])} reaches | {len(d_sol['drop_manholes'])} drop manholes",
                "Status": "PASS" if (d_sol["all_filling_pass"] and d_sol["all_vmax_pass"] and d_sol["all_cover_pass"]) else "FAIL",
            },
            {
                "Module": "Module B (Drainage)",
                "Verification Gate": "EPA SWMM 5.2 Dynamic-Wave Continuity & Flooding",
                "Observed": f"Continuity {d_sw['continuity_error_pct']}% | Flooded nodes: {len(d_sw['flooded_nodes'])}",
                "Status": "PASS" if d_sw["overall_pass"] else "FAIL",
            },
        ])

    return master_rows, mod_a_pass, mod_b_pass


@dataclass(frozen=True)
class WaterCycleRunRequest:
    """Typed request payload for headless Mode 1/2/3 water-cycle execution."""

    project_cfg: Union[
        ProjectConfiguration,
        WdsConfiguration,
        DrainageConfiguration,
        Mapping[str, Any],
        Tuple[Optional[Union[WdsConfiguration, Mapping[str, Any]]], Optional[Union[DrainageConfiguration, Mapping[str, Any]]]],
    ]
    active_mode: str = MODE_FULL_CYCLE
    out_dir: Union[str, Path] = Path(".")
    auto_calibrate: bool = True
    auto_upsize: bool = True
    baseline_snapshot: Optional[Dict[str, Any]] = None
    data_provenance: Optional[Mapping[str, Any]] = None
    prebuilt_baseline: Optional[Mapping[str, Any]] = None
    external_sources_dir: Optional[Path] = None
    transmission_cfg: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class WaterCycleRunResult:
    """Structured result returned by headless Mode 1/2/3 water-cycle execution."""

    execution_mode: str
    out_dir: Path
    master_summary_path: Path
    master_summary: Dict[str, Any]
    qa_result: Optional[Dict[str, Any]]
    drainage_result: Optional[Dict[str, Any]]
    wds_run_dir: Optional[Path]
    drainage_run_dir: Optional[Path]
    module_a_pass: bool
    module_b_pass: bool
    overall_pass: bool
    stdout_log: str
    transmission_result: Optional[Dict[str, Any]] = None
    transmission_run_dir: Optional[Path] = None


def _unpack_project_cfg(
    project_cfg: Union[
        ProjectConfiguration,
        WdsConfiguration,
        DrainageConfiguration,
        Mapping[str, Any],
        Tuple[Optional[Union[WdsConfiguration, Mapping[str, Any]]], Optional[Union[DrainageConfiguration, Mapping[str, Any]]]],
    ],
    active_mode: str,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    if isinstance(project_cfg, ProjectConfiguration):
        wds_raw = project_cfg.wds
        drain_raw = project_cfg.drainage
    elif isinstance(project_cfg, WdsConfiguration):
        wds_raw, drain_raw = project_cfg, None
    elif isinstance(project_cfg, DrainageConfiguration):
        wds_raw, drain_raw = None, project_cfg
    elif isinstance(project_cfg, Mapping):
        kind = detect_config_format(project_cfg)
        if kind == "wds":
            wds_raw, drain_raw = project_cfg, None
        elif kind == "drainage":
            wds_raw, drain_raw = None, project_cfg
        elif active_mode == MODE_WDS_ONLY:
            wds_raw, drain_raw = project_cfg, None
        elif active_mode == MODE_DRAINAGE_ONLY:
            wds_raw, drain_raw = None, project_cfg
        else:
            raise ValueError("Cannot infer WDS vs Drainage Configuration from mapping in Full Integrated Cycle mode.")
    else:
        wds_raw, drain_raw = project_cfg
    wds_dict = normalize_wds_config(wds_raw) if wds_raw is not None else None
    drain_dict = normalize_drainage_config(drain_raw) if drain_raw is not None else None
    return wds_dict, drain_dict


def run_water_cycle(
    project_cfg: Union[
        WaterCycleRunRequest,
        ProjectConfiguration,
        WdsConfiguration,
        DrainageConfiguration,
        Mapping[str, Any],
        Tuple[Optional[Union[WdsConfiguration, Mapping[str, Any]]], Optional[Union[DrainageConfiguration, Mapping[str, Any]]]],
    ],
    *,
    active_mode: str = MODE_FULL_CYCLE,
    out_dir: Optional[Union[str, Path]] = None,
    auto_calibrate: bool = True,
    auto_upsize: bool = True,
    baseline_snapshot: Optional[Dict[str, Any]] = None,
    data_provenance: Optional[Mapping[str, Any]] = None,
    prebuilt_baseline: Optional[Mapping[str, Any]] = None,
    external_sources_dir: Optional[Path] = None,
    transmission_cfg: Optional[Mapping[str, Any]] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
    stdout_buffer: Optional[io.StringIO] = None,
) -> WaterCycleRunResult:
    """Execute Module 0 (optional Exe #1), Module A, Module B, or integrated pipeline and persist master_summary.json."""
    if isinstance(project_cfg, WaterCycleRunRequest):
        req = project_cfg
        active_mode = req.active_mode
        out_dir = req.out_dir
        auto_calibrate = req.auto_calibrate
        auto_upsize = req.auto_upsize
        baseline_snapshot = req.baseline_snapshot
        data_provenance = req.data_provenance
        prebuilt_baseline = req.prebuilt_baseline
        external_sources_dir = req.external_sources_dir
        transmission_cfg = req.transmission_cfg
        cfg_source = req.project_cfg
    else:
        if out_dir is None:
            raise ValueError("out_dir is required when calling run_water_cycle without WaterCycleRunRequest.")
        cfg_source = project_cfg

    if active_mode not in {MODE_FULL_CYCLE, MODE_WDS_ONLY, MODE_DRAINAGE_ONLY}:
        raise ValueError(f"Unsupported execution mode: {active_mode!r}")

    import drainage
    import remediation
    import wds_engine

    wds_cfg, drain_cfg = _unpack_project_cfg(cfg_source, active_mode)
    mod_a_on = active_mode in {MODE_FULL_CYCLE, MODE_WDS_ONLY}
    mod_b_on = active_mode in {MODE_FULL_CYCLE, MODE_DRAINAGE_ONLY}
    if mod_a_on and not wds_cfg:
        raise ValueError(f"WDS Configuration is required for {active_mode}.")
    if mod_b_on and not drain_cfg:
        raise ValueError(f"Drainage Configuration is required for {active_mode}.")

    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    buf = stdout_buffer if stdout_buffer is not None else io.StringIO()

    def _emit(msg: str) -> None:
        if progress_callback is not None:
            progress_callback(msg)

    qa_json_res: Optional[Dict[str, Any]] = None
    drain_res: Optional[Dict[str, Any]] = None
    trans_res: Optional[Dict[str, Any]] = None
    wds_sub_dir: Optional[Path] = None
    drain_sub_dir: Optional[Path] = None
    trans_sub_dir: Optional[Path] = None

    effective_trans_cfg = transmission_cfg if transmission_cfg is not None else ((wds_cfg or {}).get("transmission") if mod_a_on else None)
    if isinstance(effective_trans_cfg, Mapping) and effective_trans_cfg.get("enabled"):
        trans_sub_dir = out_path / "Module_0_Transmission_Exe1"
        trans_sub_dir.mkdir(parents=True, exist_ok=True)
        _emit(
            "Module 0 (Exercise #1): Sizing Spring Box & verifying Gravity Transmission Main "
            "via native EPANET 2.2 (Siphon, Lowered Clean, Lowered Rough)..."
        )
        from hydraulics.transmission import analyze_gravity_transmission_pipeline
        from solvers.epanet_backend import EpanetBackend
        from solvers.provenance import locate_external_sources, parse_epanet_sources

        ep_backend: Optional[Any] = None
        if effective_trans_cfg.get("profile_inp_path"):
            ext_root = locate_external_sources(external_sources_dir)
            ep_prov = parse_epanet_sources(ext_root)
            ep_backend = EpanetBackend(ep_prov)
        with redirect_stdout(buf):
            trans_res = analyze_gravity_transmission_pipeline(
                effective_trans_cfg,
                epanet_backend=ep_backend,
                work_dir=trans_sub_dir,
            )
        trans_png = trans_sub_dir / "01_transmission_profile.png"
        try:
            from reporting.figures import plot_transmission_profile
            plot_transmission_profile(trans_res, trans_png)
            if trans_png.exists():
                trans_res["profile_png_path"] = str(trans_png)
        except Exception:
            pass
        (trans_sub_dir / "transmission_summary.json").write_text(
            json.dumps(trans_res, indent=2),
            encoding="utf-8",
        )

    if mod_a_on and wds_cfg is not None:
        wds_sub_dir = (out_path / "Module_A_WDS") if active_mode == MODE_FULL_CYCLE else out_path
        _emit(
            "Stage 1–2 (Module A): Validating CRS/UTM, synthesizing GIS network, "
            "sizing transmission/tank/pipes, running EPANET 2.2 + PRV calibration + EPA SWMM 5.2..."
        )
        if isinstance(prebuilt_baseline, Mapping) and prebuilt_baseline.get("model") is not None and prebuilt_baseline.get("resolved_cfg") is not None:
            resolved_cfg_exec = copy.deepcopy(dict(prebuilt_baseline["resolved_cfg"]))
            model_built = copy.deepcopy(prebuilt_baseline["model"])
            synth_audit_exec = copy.deepcopy(prebuilt_baseline.get("synthesis_audit"))
            disc_audit_exec = copy.deepcopy(prebuilt_baseline.get("discretization_audit"))
        else:
            resolved_cfg_exec, model_built, synth_audit_exec, disc_audit_exec = wds_engine.build_baseline_network_bundle(
                wds_cfg
            )
        remediation.validate_network_topology(model_built)

        wds_sub_dir.mkdir(parents=True, exist_ok=True)
        cfg_save_dir = wds_sub_dir / "00_Engine_and_Config"
        cfg_save_dir.mkdir(parents=True, exist_ok=True)
        frozen_cfg_path = cfg_save_dir / "project_config.yaml"
        frozen_cfg_path.write_text(yaml.safe_dump(resolved_cfg_exec, sort_keys=False), encoding="utf-8")

        with redirect_stdout(buf):
            qa_json_res = wds_engine.execute_pipeline(
                cfg=resolved_cfg_exec,
                out_dir=wds_sub_dir,
                cfg_path=frozen_cfg_path,
                external_sources_dir=external_sources_dir,
                auto_calibrate=bool(auto_calibrate),
                auto_upsize=bool(auto_upsize),
                baseline_snapshot=baseline_snapshot,
                prebuilt_baseline={
                    "resolved_cfg": resolved_cfg_exec,
                    "model": model_built,
                    "synthesis_audit": synth_audit_exec,
                    "discretization_audit": disc_audit_exec,
                },
            )

    if mod_b_on and drain_cfg is not None:
        drain_sub_dir = (out_path / "Module_B_Drainage") if active_mode == MODE_FULL_CYCLE else out_path
        drain_sub_dir.mkdir(parents=True, exist_ok=True)
        wds_bridge_path = (
            (wds_sub_dir / "04_Report" / "qa_qc_summary.json")
            if (active_mode == MODE_FULL_CYCLE and wds_sub_dir is not None)
            else None
        )
        if wds_bridge_path is not None and qa_json_res is not None:
            _emit(
                f"Stage 3–4 (Bridge -> Module B): Passing verified Q_avg ({qa_json_res['sizing']['q_avg_lps']} L/s) "
                f"with f_return={drain_cfg['sanitary']['wds_return_factor']:.2f} into WDS_Package_v2/drainage + EPA SWMM 5.2..."
            )
        else:
            _emit(
                "Module B (Standalone): Solving branched DAG hydrology, collector sizing, "
                "drop manholes & EPA SWMM 5.2 verification..."
            )

        d_cfg_exec = copy.deepcopy(drain_cfg)
        (drain_sub_dir / "drainage_config.yaml").write_text(yaml.safe_dump(d_cfg_exec, sort_keys=False), encoding="utf-8")
        with redirect_stdout(buf):
            drain_res = drainage.execute_drainage_pipeline(
                cfg=d_cfg_exec,
                out_dir=drain_sub_dir,
                wds_summary_path=wds_bridge_path,
                external_sources_dir=external_sources_dir,
            )

    mod_0_pass = bool(trans_res.get("overall_pass", False)) if trans_res is not None else True
    mod_a_pass = evaluate_module_a_compliance(qa_json_res)
    mod_b_pass = evaluate_module_b_compliance(drain_res)
    overall_pass = bool(mod_0_pass and mod_a_pass and mod_b_pass)

    project_meta = copy.deepcopy(
        (wds_cfg or {}).get("project")
        or (drain_cfg or {}).get("project")
        or {}
    )
    prov_payload = copy.deepcopy(dict(data_provenance)) if data_provenance is not None else copy.deepcopy(
        (wds_cfg or {}).get("data_provenance")
        or (drain_cfg or {}).get("data_provenance")
        or {}
    )
    archived_gis_inputs = _archive_gis_input_rasters(out_path, prov_payload)
    master_summary: Dict[str, Any] = {
        "execution_mode": active_mode,
        "timestamp_utc": _utc_now_iso(),
        "project": project_meta,
        "data_provenance": prov_payload,
        "gis_inputs": archived_gis_inputs,
        "module_0_transmission": {
            "enabled": trans_res is not None,
            "run_dir": str(trans_sub_dir) if trans_sub_dir else None,
            "transmission_summary_path": str(trans_sub_dir / "transmission_summary.json") if trans_sub_dir else None,
            "overall_pass": mod_0_pass if trans_res is not None else None,
        },
        "module_a": {
            "enabled": qa_json_res is not None,
            "run_dir": str(wds_sub_dir) if wds_sub_dir else None,
            "qa_qc_summary_path": str(wds_sub_dir / "04_Report" / "qa_qc_summary.json") if wds_sub_dir else None,
            "overall_pass": mod_a_pass if qa_json_res is not None else None,
        },
        "module_b": {
            "enabled": drain_res is not None,
            "run_dir": str(drain_sub_dir) if drain_sub_dir else None,
            "drainage_summary_path": str(drain_sub_dir / "02_Report" / "drainage_summary.json") if drain_sub_dir else None,
            "wds_bridge_enabled": bool((drain_res.get("wds_bridge") or {}).get("enabled", False)) if drain_res else False,
            "overall_pass": mod_b_pass if drain_res is not None else None,
        },
        "overall_pass": overall_pass,
    }
    master_path = out_path / "master_summary.json"
    master_path.write_text(json.dumps(master_summary, indent=2), encoding="utf-8")

    return WaterCycleRunResult(
        execution_mode=active_mode,
        out_dir=out_path,
        master_summary_path=master_path,
        master_summary=master_summary,
        qa_result=qa_json_res,
        drainage_result=drain_res,
        wds_run_dir=wds_sub_dir,
        drainage_run_dir=drain_sub_dir,
        module_a_pass=mod_a_pass,
        module_b_pass=mod_b_pass,
        overall_pass=overall_pass,
        stdout_log=buf.getvalue(),
        transmission_result=trans_res,
        transmission_run_dir=trans_sub_dir,
    )
