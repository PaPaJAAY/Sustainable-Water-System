"""Direct headless interface tests for WaterCycleRunner, RunArchive, siting sync & isolation."""
from __future__ import annotations

import ast
import copy
import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def _load_wds_template() -> Dict[str, Any]:
    return yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))


def _load_drainage_template() -> Dict[str, Any]:
    return yaml.safe_load((ENGINE_DIR / "drainage" / "drainage_config_template.yaml").read_text(encoding="utf-8"))


def _build_synthetic_wds_cfg(tmp_path: Path, municipality: str = "CycleCity") -> Dict[str, Any]:
    streets = tmp_path / "streets.geojson"
    streets.write_text(
        '{"type":"FeatureCollection","features":['
        '{"type":"Feature","properties":{"id":"P1"},"geometry":{"type":"LineString","coordinates":[[500000,4200000],[500150,4200000]]}},'
        '{"type":"Feature","properties":{"id":"P2"},"geometry":{"type":"LineString","coordinates":[[500150,4200000],[500300,4200000]]}}'
        "]}",
        encoding="utf-8",
    )
    dem_csv = tmp_path / "dem.csv"
    dem_csv.write_text(
        "x,y,elevation_m\n499800,4199800,130.0\n500500,4199800,115.0\n500500,4200200,115.0\n499800,4200200,130.0\n",
        encoding="utf-8",
    )
    cfg = _load_wds_template()
    cfg["project"]["municipality"] = municipality
    cfg["demographics"].update({"resident_population": 1500, "population": 1500})
    cfg["topology"]["gis_synthesis"].update({
        "links_file": str(streets),
        "dem_file": str(dem_csv),
        "sources": [{"id": "R1", "x": 499960.0, "y": 4200000.0, "min_head_m": 148.0, "max_head_m": 149.0}],
        "tank_site": {"id": "T1", "x": 499985.0, "y": 4200000.0, "z_min_m": None},
    })
    cfg["source_and_storage"].update({
        "spring_inflow_lps": round(1500 * 250.0 / 86400.0, 4),
        "tank_h_min_head_m": 148.0,
        "tank_h_max_head_m": 149.0,
    })
    return cfg


def test_water_cycle_runner_modes_1_2_3_and_scorecard_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hydraulics.sizing as sizing_mod
    import wds_engine
    from project_config import (
        MODE_DRAINAGE_ONLY,
        MODE_FULL_CYCLE,
        MODE_WDS_ONLY,
        DrainageConfiguration,
        ProjectConfiguration,
        WdsConfiguration,
    )
    from water_cycle import (
        WaterCycleRunRequest,
        build_master_scorecard,
        evaluate_module_a_compliance,
        evaluate_module_b_compliance,
        run_water_cycle,
    )

    wds_cfg = _build_synthetic_wds_cfg(tmp_path, municipality="RunnerTown")
    drain_cfg = _load_drainage_template()
    drain_cfg["project"]["municipality"] = "RunnerTown"
    proj_cfg = ProjectConfiguration(
        wds=WdsConfiguration.from_dict(wds_cfg),
        drainage=DrainageConfiguration.from_dict(drain_cfg),
    )

    # Mode 1: Full Integrated Cycle (A -> B)
    progress_msgs: List[str] = []
    m1_dir = tmp_path / "runs" / "run_mode1"
    res_m1 = run_water_cycle(
        proj_cfg,
        active_mode=MODE_FULL_CYCLE,
        out_dir=m1_dir,
        progress_callback=progress_msgs.append,
    )
    assert len(progress_msgs) == 2
    assert res_m1.master_summary_path.exists()
    assert (m1_dir / "Module_A_WDS" / "00_Engine_and_Config" / "project_config.yaml").exists()
    assert (m1_dir / "Module_B_Drainage" / "drainage_config.yaml").exists()
    assert res_m1.master_summary["module_a"]["enabled"] is True
    assert res_m1.master_summary["module_b"]["enabled"] is True
    assert res_m1.master_summary["module_b"]["wds_bridge_enabled"] is True

    rows, mod_a_ok, mod_b_ok = build_master_scorecard(res_m1.qa_result, res_m1.drainage_result)
    assert mod_a_ok is res_m1.module_a_pass is evaluate_module_a_compliance(res_m1.qa_result)
    assert mod_b_ok is res_m1.module_b_pass is evaluate_module_b_compliance(res_m1.drainage_result)
    assert any(r["Module"] == "Bridge (A -> B)" and r["Status"] == "LINKED" for r in rows)
    assert any(r["Verification Gate"] == "Maximum Velocity Limit (v_max)" and r["Status"] == "PASS" for r in rows)

    # Velocity violation must fail both evaluate_module_a_compliance and the v_max scorecard row
    qa_bad_v = copy.deepcopy(res_m1.qa_result)
    qa_bad_v["qa"]["pipes_exceed_vmax"] = ["P1"]
    bad_rows, bad_a_ok, _ = build_master_scorecard(qa_bad_v, None)
    assert bad_a_ok is False
    assert any(r["Verification Gate"] == "Maximum Velocity Limit (v_max)" and r["Status"] == "FAIL" for r in bad_rows)

    # Mode 2: WDS Only via typed WaterCycleRunRequest & single WdsConfiguration with prebuilt_baseline
    resolved_cfg, model, synth_audit, disc_audit = wds_engine.build_baseline_network_bundle(wds_cfg)
    synth_calls = {"count": 0}
    orig_synth = sizing_mod.synthesize_baseline_network

    def _spy_synth(*args: Any, **kwargs: Any) -> Any:
        synth_calls["count"] += 1
        return orig_synth(*args, **kwargs)

    monkeypatch.setattr(sizing_mod, "synthesize_baseline_network", _spy_synth)
    m2_dir = tmp_path / "runs" / "run_mode2"
    res_m2 = run_water_cycle(
        WaterCycleRunRequest(
            project_cfg=WdsConfiguration.from_dict(resolved_cfg),
            active_mode=MODE_WDS_ONLY,
            out_dir=m2_dir,
            prebuilt_baseline={
                "resolved_cfg": resolved_cfg,
                "model": model,
                "synthesis_audit": synth_audit,
                "discretization_audit": disc_audit,
            },
        )
    )
    assert synth_calls["count"] == 0
    assert res_m2.master_summary["module_a"]["enabled"] is True
    assert res_m2.master_summary["module_b"]["enabled"] is False
    assert (m2_dir / "04_Report" / "qa_qc_summary.json").exists()

    # Mode 3: Drainage Only (standalone flat layout)
    m3_dir = tmp_path / "runs" / "run_mode3"
    res_m3 = run_water_cycle(
        ProjectConfiguration(wds=None, drainage=DrainageConfiguration.from_dict(drain_cfg)),
        active_mode=MODE_DRAINAGE_ONLY,
        out_dir=m3_dir,
    )
    assert res_m3.master_summary["module_a"]["enabled"] is False
    assert res_m3.master_summary["module_b"]["enabled"] is True
    assert res_m3.master_summary["module_b"]["wds_bridge_enabled"] is False
    assert (m3_dir / "02_Report" / "drainage_summary.json").exists()


def test_run_archive_discovery_loading_and_deliverables_packaging(tmp_path: Path) -> None:
    from project_config import MODE_DRAINAGE_ONLY, MODE_FULL_CYCLE, DrainageConfiguration, ProjectConfiguration
    from water_cycle import (
        RunArchive,
        collect_run_deliverables,
        discover_completed_runs,
        load_run_archive,
        run_water_cycle,
    )

    assert not (REPO_ROOT / "WDS_UI" / "services" / "kmz_export.py").exists()

    runs_root = tmp_path / "workspace_runs"
    (runs_root / "_uploads").mkdir(parents=True)
    wds_cfg = _build_synthetic_wds_cfg(tmp_path, municipality="ArchiveCity")
    drain_cfg = _load_drainage_template()
    drain_cfg["project"]["municipality"] = "ArchiveCity"

    run_water_cycle(
        (wds_cfg, drain_cfg),
        active_mode=MODE_FULL_CYCLE,
        out_dir=runs_root / "older_m1",
    )
    time.sleep(0.05)
    run_water_cycle(
        ProjectConfiguration(wds=None, drainage=DrainageConfiguration.from_dict(drain_cfg)),
        active_mode=MODE_DRAINAGE_ONLY,
        out_dir=runs_root / "newer_m3",
    )

    discovered = discover_completed_runs(runs_root)
    assert [p.name for p in discovered] == ["newer_m3", "older_m1"]

    arch_m1 = load_run_archive(runs_root / "older_m1")
    assert isinstance(arch_m1, RunArchive)
    assert arch_m1.has_results is True
    assert arch_m1.execution_mode == MODE_FULL_CYCLE
    assert arch_m1.project_info["municipality"] == "ArchiveCity"

    deliv = collect_run_deliverables(arch_m1)
    assert deliv["kmz_bytes"] is not None
    assert deliv["zip_bytes"] is not None
    assert any(k == "dl_a_WDS_Hydraulic_Audit.xlsx" for k, _, _, _ in deliv["mod_a_downloads"])
    assert any(k == "dl_b_Drainage_Audit.xlsx" for k, _, _, _ in deliv["mod_b_downloads"])
    for _, _, _, kind_tag in deliv["mod_a_downloads"] + deliv["mod_b_downloads"]:
        assert ":material/" not in kind_tag

    with zipfile.ZipFile(io.BytesIO(deliv["zip_bytes"]), "r") as zf:
        names = set(zf.namelist())
    assert "master_summary.json" in names
    assert deliv["kmz_filename"] in names

    arch_m3 = load_run_archive(runs_root / "newer_m3")
    assert arch_m3.qa_data is None and arch_m3.drain_data is not None
    assert arch_m3.execution_mode == MODE_DRAINAGE_ONLY
    assert load_run_archive(None).has_results is False


def test_unified_reservoir_siting_sigma_dem_optimal_selection_and_head_clamping() -> None:
    from hydraulics.sizing import (
        clamp_steady_tank_heads,
        evaluate_reservoir_siting,
        select_optimal_tank_site_from_siting,
    )

    dem_pts = [
        {"id": "D_LOW", "x": 500000.0, "y": 4200000.0, "elev_m": 100.0},
        {"id": "D_MID", "x": 500150.0, "y": 4200000.0, "elev_m": 136.0},
        {"id": "D_HI", "x": 500300.0, "y": 4200000.0, "elev_m": 110.0},
    ]
    prov = {"dem": {"source": "Local_LiDAR_Survey_DEM"}}

    res_t1 = evaluate_reservoir_siting(
        model=None,
        candidate_dem_points=dem_pts,
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        tank_h_min_m=0.5,
        tank_h_max_m=4.5,
        delta_hf_max_m=5.0,
        tank_z_min_m=136.0,
        dem_vertical_uncertainty_m=None,
        data_provenance=prov,
        preview_z_bounds=None,
    )
    res_t3 = evaluate_reservoir_siting(
        model=None,
        candidate_dem_points=dem_pts,
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        tank_h_min_m=0.5,
        tank_h_max_m=4.5,
        delta_hf_max_m=5.0,
        tank_z_min_m=136.0,
        dem_vertical_uncertainty_m=None,
        data_provenance=prov,
        preview_z_bounds=(85.0, 105.0),
    )
    assert res_t1 == res_t3
    assert res_t1 is not None
    assert res_t1["dem_vertical_uncertainty_m"] == 0.5
    assert len(res_t1["node_assessments"]) == len(dem_pts)

    # Preview fallback when neither model nor >=2 DEM points exist
    res_prev = evaluate_reservoir_siting(
        model=None,
        candidate_dem_points=[],
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        tank_h_min_m=0.5,
        tank_h_max_m=4.5,
        preview_z_bounds=(85.0, 105.0),
    )
    assert res_prev is not None and res_prev["z_min_m"] == 85.0 and res_prev["z_max_m"] == 105.0

    # Optimal selection: single-zone candidate & steep-terrain perimeter fallback
    flat_model = {
        "junctions": {"J_LOW": {"elev": 100.0}, "J_HI": {"elev": 110.0}},
        "coordinates": {"J_LOW": (500000.0, 4200000.0), "J_HI": (500200.0, 4200000.0)},
    }
    res_single = evaluate_reservoir_siting(
        model=flat_model,
        candidate_dem_points=[{"id": "D_HILL", "x": 500150.0, "y": 4200000.0, "elev_m": 142.0}],
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        tank_h_min_m=0.5,
        tank_h_max_m=4.5,
        delta_hf_max_m=5.0,
        dem_vertical_uncertainty_m=None,
        data_provenance=prov,
    )
    opt = select_optimal_tank_site_from_siting(res_single, model=flat_model)
    assert opt is not None and opt["node_id"] == "D_HILL"
    assert opt["selection_basis"] == "feasible_elevation_window_optimal"

    steep_model = {
        "junctions": {
            "J_LOW": {"elev": 50.0},
            "J_MID": {"elev": 95.0},
            "J_PEAK": {"elev": 160.0},
        },
        "pipes": {
            "P1": {"node1": "J_LOW", "node2": "J_MID"},
            "P2": {"node1": "J_MID", "node2": "J_PEAK"},
        },
        "coordinates": {
            "J_LOW": (500000.0, 4200000.0),
            "J_MID": (500100.0, 4200000.0),
            "J_PEAK": (500200.0, 4200000.0),
        },
    }
    res_steep = evaluate_reservoir_siting(
        model=steep_model,
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        tank_h_min_m=0.5,
        tank_h_max_m=4.5,
    )
    assert res_steep is not None and res_steep["single_zone_feasible"] is False
    opt_steep = select_optimal_tank_site_from_siting(res_steep, model=steep_model)
    assert opt_steep is not None and opt_steep["node_id"] == "J_PEAK"
    assert opt_steep["selection_basis"] == "steep_terrain_zone1_perimeter_high_point"

    # Clamping steady boundary heads when shifted vs preserving valid heads
    assert clamp_steady_tank_heads(130.0, 0.5, 4.5, 132.0, 134.0) == (132.0, 134.0)
    assert clamp_steady_tank_heads(150.0, 0.5, 4.5, 132.0, 134.0) == (153.8, 154.5)


def test_tank_storage_mass_balance_matches_engineering_sizing() -> None:
    from hydraulics.sizing import compute_engineering_sizing, compute_tank_storage_mass_balance

    cfg = _load_wds_template()
    cfg["demographics"].update({"resident_population": 2000, "population": 2000})
    q_avg = 2000 * 250.0 / 86400.0
    cfg["source_and_storage"].update({
        "spring_inflow_lps": round(q_avg, 4),
        "tank_bottom_elev_m": 120.0,
        "tank_h_min_m": 0.5,
        "tank_h_max_m": 4.5,
        "tank_init_level_m": 2.5,
        "tank_h_min_head_m": 123.5,
        "tank_h_max_head_m": 124.5,
    })
    baseline_network = {
        "junctions": {"J1": {"elev": 90.0, "demand": 1.0}, "J2": {"elev": 88.0, "demand": 1.0}},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J1", "length": 100.0, "diameter": 150.0, "roughness": 120.0},
            "P2": {"node1": "J1", "node2": "J2", "length": 120.0, "diameter": 150.0, "roughness": 120.0},
        },
        "reservoirs": {"R1": {"head": 124.5}},
        "tanks": {},
    }
    sizing = compute_engineering_sizing(cfg, baseline_network)
    mb = compute_tank_storage_mass_balance(
        pattern_24h=cfg["demographics"]["hourly_pattern_24h"],
        q_avg_lps=sizing["q_avg_lps"],
        q_in_lps=cfg["source_and_storage"]["spring_inflow_lps"],
        h_min_m=0.5,
        h_max_m=4.5,
        firefighting=cfg["source_and_storage"]["firefighting"],
        emergency_reserve_hours=cfg["source_and_storage"]["emergency_reserve_hours"],
        n_sources=1,
        tank_init_level_m=2.5,
    )
    assert round(mb["v_bal_m3"], 2) == sizing["v_bal_m3"]
    assert round(mb["v_f_m3"], 2) == sizing["v_f_m3"]
    assert round(mb["v_r_m3"], 2) == sizing["v_r_m3"]
    assert round(mb["v_tot_m3"], 2) == sizing["v_tot_m3"]
    assert round(mb["eps_swing_m"], 3) == sizing["tank_eps_swing_m"]
    assert mb["init_level_in_feasible_window"] is True

    # Multi-source outflow scaling reduces balancing volume vs single-source demand mismatch
    mb_single = compute_tank_storage_mass_balance(
        pattern_24h=cfg["demographics"]["hourly_pattern_24h"],
        q_avg_lps=50.0,
        q_in_lps=5.0,
        h_min_m=0.5,
        h_max_m=4.5,
        firefighting=cfg["source_and_storage"]["firefighting"],
        emergency_reserve_hours=0.0,
        n_sources=1,
    )
    mb_multi = compute_tank_storage_mass_balance(
        pattern_24h=cfg["demographics"]["hourly_pattern_24h"],
        q_avg_lps=50.0,
        q_in_lps=5.0,
        h_min_m=0.5,
        h_max_m=4.5,
        firefighting=cfg["source_and_storage"]["firefighting"],
        emergency_reserve_hours=0.0,
        n_sources=2,
    )
    assert mb_multi["v_bal_m3"] < mb_single["v_bal_m3"]

    # Initial level inside [h_min, h_max] but outside feasible [min_drop, h_max - max_rise] window is flagged
    mb_bad_h0 = compute_tank_storage_mass_balance(
        pattern_24h=cfg["demographics"]["hourly_pattern_24h"],
        q_avg_lps=20.0,
        q_in_lps=20.0,
        h_min_m=0.5,
        h_max_m=4.5,
        firefighting={"n_hydrants": 0, "flow_per_hydrant_lps": 0.0, "combined_flow": False, "duration_hours": 0.0},
        emergency_reserve_hours=0.0,
        n_sources=1,
        tank_init_level_m=0.5,
    )
    assert mb_bad_h0["init_level_in_bounds"] is True
    assert mb_bad_h0["init_level_in_feasible_window"] is False


def test_wds_to_drainage_collector_sync_helper() -> None:
    from drainage import sync_wds_junctions_to_drainage_network

    assert sync_wds_junctions_to_drainage_network({"junctions": {"J1": {"elev": 100.0}}}, 500.0) is None

    model = {
        "junctions": {
            "J_LOW": {"elev": 80.0, "demand": 1.0},
            "J_HIGH": {"elev": 120.0, "demand": 3.0},
            "J_MID": {"elev": 100.0, "demand": 1.0},
        },
        "coordinates": {
            "J_LOW": (500000.0, 4200000.0),
            "J_HIGH": (500200.0, 4200200.0),
            "J_MID": (500100.0, 4200100.0),
        },
    }
    synced = sync_wds_junctions_to_drainage_network(model, 1000.0)
    assert synced is not None
    nodes = synced["nodes"]
    reaches = synced["reaches"]
    assert [n["id"] for n in nodes] == ["J_HIGH", "J_MID", "J_LOW"]
    assert nodes[0]["type"] == "manhole" and nodes[-1]["type"] == "outfall"
    assert nodes[-1]["cn"] is None and nodes[-1]["phi"] is None and nodes[-1]["population"] == 0.0
    assert nodes[0]["population"] == 750.0 and nodes[1]["population"] == 250.0
    assert round(sum(n["population"] for n in nodes), 1) == 1000.0
    assert 0.15 <= nodes[0]["area_ha"] <= 2.5
    assert [(r["id"], r["node_from"], r["node_to"]) for r in reaches] == [
        ("C1", "J_HIGH", "J_MID"),
        ("C2", "J_MID", "J_LOW"),
    ]
    assert all(r["length_m"] >= 25.0 for r in reaches)

    # Zero-demand Baseline Network distributes population evenly across contributing manholes
    zero_dem_model = {
        "junctions": {
            "J_LOW": {"elev": 80.0, "demand": 0.0},
            "J_HIGH": {"elev": 120.0, "demand": 0.0},
            "J_MID": {"elev": 100.0, "demand": 0.0},
        },
        "coordinates": model["coordinates"],
    }
    synced_zero = sync_wds_junctions_to_drainage_network(zero_dem_model, 1000.0)
    assert synced_zero is not None
    z_nodes = synced_zero["nodes"]
    assert z_nodes[0]["population"] == 500.0 and z_nodes[1]["population"] == 500.0 and z_nodes[2]["population"] == 0.0
    assert round(sum(n["population"] for n in z_nodes), 1) == 1000.0


def test_headless_core_ast_and_subprocess_isolation() -> None:
    forbidden = {"streamlit", "plotly", "WDS_UI"}
    hits: List[str] = []
    for py_file in sorted(ENGINE_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden:
                        hits.append(f"{py_file}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in forbidden:
                    hits.append(f"{py_file}: from {node.module}")
    assert not hits, f"Forbidden UI imports in WDS_Package_v2: {hits}"

    code = (
        "import sys; sys.dont_write_bytecode = True; "
        "sys.modules['streamlit'] = None; sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "import water_cycle, hydraulics, drainage; "
        "assert hasattr(water_cycle, 'run_water_cycle') and hasattr(water_cycle, 'load_run_archive')"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Headless subprocess import failed:\n{proc.stderr}"
