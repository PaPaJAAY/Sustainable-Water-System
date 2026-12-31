"""Direct interface tests for Project Configuration, lossless YAML round-trip & Readiness Evaluation."""
from __future__ import annotations

import copy
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def _load_wds_template_dict() -> Dict[str, Any]:
    return yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))


def _load_drainage_template_dict() -> Dict[str, Any]:
    return yaml.safe_load((ENGINE_DIR / "drainage" / "drainage_config_template.yaml").read_text(encoding="utf-8"))


def _write_synthetic_gis_inputs(tmp_path: Path, municipality: str = "SyntheticCity") -> Dict[str, Any]:
    streets = tmp_path / "streets.geojson"
    streets.write_text(
        '{"type":"FeatureCollection","features":['
        '{"type":"Feature","properties":{"id":"P1"},"geometry":{"type":"LineString","coordinates":[[500000,4200000],[500200,4200000]]}},'
        '{"type":"Feature","properties":{"id":"P2"},"geometry":{"type":"LineString","coordinates":[[500200,4200000],[500400,4200000]]}}'
        "]}",
        encoding="utf-8",
    )
    dem_csv = tmp_path / "dem.csv"
    dem_csv.write_text(
        "x,y,elevation_m\n499800,4199800,130.0\n500600,4199800,110.0\n500600,4200200,110.0\n499800,4200200,130.0\n",
        encoding="utf-8",
    )

    cfg = _load_wds_template_dict()
    cfg["project"]["municipality"] = municipality
    cfg["demographics"].update({"resident_population": 2000, "population": 2000})
    cfg["topology"]["gis_synthesis"].update({
        "links_file": str(streets),
        "dem_file": str(dem_csv),
        "sources": [{"id": "R1", "x": 499950.0, "y": 4200000.0, "min_head_m": 148.0, "max_head_m": 149.0}],
        "tank_site": {"id": "T1", "x": 499980.0, "y": 4200000.0, "z_min_m": None},
    })
    cfg["source_and_storage"].update({
        "spring_inflow_lps": round(2000 * 250.0 / 86400.0, 4),
        "tank_bottom_elev_m": 999.0,
        "tank_h_min_head_m": 148.0,
        "tank_h_max_head_m": 149.0,
    })
    return cfg


def test_wds_configuration_lossless_yaml_round_trip_with_n1_sigma_tank_and_extra() -> None:
    from project_config import WdsConfiguration, dump_wds_config_yaml, load_wds_config_yaml

    raw = _load_wds_template_dict()
    raw["zoning"]["dem_vertical_uncertainty_m"] = 0.75
    raw["zoning"]["custom_zoning_note"] = "slope-aware"
    raw["tank"] = {
        "geometry": {"shape": "rectangular", "compartments": 2, "aspect_ratio_mode": "explicit", "length_to_width_ratio": 1.8},
        "custom_tank_tag": "vaulted-rc",
    }
    raw["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 6.0,
        "p_min_crit_m": 13.5,
        "n_minus_1_demand_basis": "Q_avg",
        "max_segment_length_m": 325.0,
        "top_k": 5,
        "critical_node_ids": ["J_HOSP", "J_SCHOOL"],
        "custom_n1_note": "redundancy-audit",
    }
    raw["baseline_snapshot"] = {"qa": {"remediated_peak_p_min_m": 21.4}}
    raw["data_provenance"] = {"dem": {"source": "User_GeoTIFF", "vertical_uncertainty_m": 0.75}}
    raw["custom_top_extension"] = {"study_code": "MUNI-42"}

    cfg = WdsConfiguration.from_dict(raw)
    dumped_yaml = dump_wds_config_yaml(cfg)
    reloaded = load_wds_config_yaml(dumped_yaml)

    assert reloaded == cfg
    reloaded_dict = reloaded.to_dict()
    assert reloaded_dict["zoning"]["dem_vertical_uncertainty_m"] == 0.75
    assert reloaded_dict["zoning"]["custom_zoning_note"] == "slope-aware"
    assert reloaded_dict["tank"]["custom_tank_tag"] == "vaulted-rc"
    assert reloaded_dict["n_minus_1"] == raw["n_minus_1"]
    assert reloaded_dict["baseline_snapshot"] == {"qa": {"remediated_peak_p_min_m": 21.4}}
    assert reloaded_dict["data_provenance"] == raw["data_provenance"]
    assert reloaded_dict["custom_top_extension"] == {"study_code": "MUNI-42"}


def test_drainage_configuration_lossless_yaml_round_trip_with_gev_saf_and_extra() -> None:
    from project_config import DrainageConfiguration, dump_drainage_config_yaml, load_drainage_config_yaml

    raw = _load_drainage_template_dict()
    raw["hydrology"]["idf_mode"] = "gev_simple_scaling"
    raw["hydrology"]["wave_celerity_factor"] = 1.5
    raw["hydrology"]["gev_simple_scaling"] = {
        "mu_1h_mm": 28.0,
        "sigma_1h_mm": 8.5,
        "xi_1h": 0.10,
        "return_period_yr": 20.0,
        "subhourly_scaling": {
            "enabled": True,
            "regional_preset": "sicily_cw",
            "beta_1": 0.31,
            "beta_2": 0.037,
            "p60_med_mm": 28.0,
        },
        "sampling_adjustment": {
            "preset": "wos_60min_fixed",
            "factor": 1.114,
            "apply_saf_to_p60_med": True,
        },
    }
    raw["custom_drainage_meta"] = {"basin": "North"}

    cfg = DrainageConfiguration.from_dict(raw)
    dumped_yaml = dump_drainage_config_yaml(cfg)
    reloaded = load_drainage_config_yaml(dumped_yaml)

    assert reloaded == cfg
    reloaded_dict = reloaded.to_dict()
    assert reloaded_dict["hydrology"]["idf_mode"] == "gev_simple_scaling"
    assert reloaded_dict["hydrology"]["wave_celerity_factor"] == 1.5
    assert reloaded_dict["hydrology"]["gev_simple_scaling"]["subhourly_scaling"]["regional_preset"] == "sicily_cw"
    assert reloaded_dict["hydrology"]["gev_simple_scaling"]["sampling_adjustment"]["factor"] == 1.114
    assert reloaded_dict["custom_drainage_meta"] == {"basin": "North"}


def test_detect_config_format_and_parse_config_yaml() -> None:
    from project_config import (
        DrainageConfiguration,
        WdsConfiguration,
        detect_config_format,
        parse_config_yaml,
    )

    wds_raw = _load_wds_template_dict()
    drain_raw = _load_drainage_template_dict()

    assert detect_config_format(wds_raw) == "wds"
    assert detect_config_format(drain_raw) == "drainage"
    assert detect_config_format({"unrelated": 1}) == "unknown"

    kind_a, obj_a = parse_config_yaml(yaml.safe_dump(wds_raw, sort_keys=False))
    kind_b, obj_b = parse_config_yaml(yaml.safe_dump(drain_raw, sort_keys=False))
    assert kind_a == "wds" and isinstance(obj_a, WdsConfiguration)
    assert kind_b == "drainage" and isinstance(obj_b, DrainageConfiguration)

    with pytest.raises(ValueError):
        parse_config_yaml("unrelated: 1\n")


def test_top_level_seams_accept_typed_configurations_and_headless_isolation() -> None:
    from drainage.collector_network import validate_collector_network
    from hydraulics.validation import validate_project_inputs
    from project_config import DrainageConfiguration, WdsConfiguration

    wds_cfg = WdsConfiguration.from_dict(_load_wds_template_dict())
    starter_model = {
        "junctions": {"J1": {"elev": 90.0, "demand": 1.0}},
        "pipes": {"P1": {"node1": "R1", "node2": "J1", "length": 100.0, "diameter": 150.0, "roughness": 120.0}},
        "reservoirs": {"R1": {"head": 104.0}},
        "tanks": {},
    }
    validate_project_inputs(wds_cfg, starter_model)

    drain_cfg = DrainageConfiguration.from_dict(_load_drainage_template_dict())
    dag = validate_collector_network(drain_cfg)
    assert len(dag["topo_nodes"]) == 4

    # Fresh subprocess blocking streamlit and plotly must import project_config cleanly
    code = (
        "import sys; sys.dont_write_bytecode = True; "
        "sys.modules['streamlit'] = None; sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "import project_config; "
        "assert hasattr(project_config, 'ProjectConfiguration')"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Headless import failed:\n{proc.stderr}"


def test_pure_validate_config_inputs_including_n_minus_1_and_zoning_uncertainty() -> None:
    from hydraulics.validation import validate_config_inputs

    valid_cfg = _load_wds_template_dict()
    valid_cfg["n_minus_1"] = {"enabled": False, "p_min_emerg_m": None}
    validate_config_inputs(valid_cfg)

    bad_cfg = copy.deepcopy(valid_cfg)
    bad_cfg["source_and_storage"]["spring_inflow_lps"] = None
    with pytest.raises(ValueError, match="spring_inflow_lps"):
        validate_config_inputs(bad_cfg)

    bad_sigma = copy.deepcopy(valid_cfg)
    bad_sigma["zoning"]["dem_vertical_uncertainty_m"] = -0.5
    with pytest.raises(ValueError, match="dem_vertical_uncertainty_m"):
        validate_config_inputs(bad_sigma)

    bad_n1_emerg = copy.deepcopy(valid_cfg)
    bad_n1_emerg["n_minus_1"] = {"enabled": True, "p_min_emerg_m": None, "n_minus_1_demand_basis": "Q_g_max"}
    with pytest.raises(ValueError, match="p_min_emerg_m"):
        validate_config_inputs(bad_n1_emerg)

    bad_n1_crit = copy.deepcopy(valid_cfg)
    bad_n1_crit["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 5.0,
        "p_min_crit_m": None,
        "n_minus_1_demand_basis": "Q_g_max",
        "critical_node_ids": ["J_HOSP"],
    }
    with pytest.raises(ValueError, match="p_min_crit_m"):
        validate_config_inputs(bad_n1_crit)

    bad_n1_basis = copy.deepcopy(valid_cfg)
    bad_n1_basis["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 5.0,
        "n_minus_1_demand_basis": "INVALID",
        "max_segment_length_m": 0.0,
        "top_k": 0,
    }
    with pytest.raises(ValueError, match="n_minus_1_demand_basis"):
        validate_config_inputs(bad_n1_basis)


def test_non_mutating_synthesize_baseline_network_and_prebuilt_execute_pipeline(tmp_path: Path) -> None:
    from hydraulics.sizing import synthesize_baseline_network
    from wds_engine import execute_pipeline

    cfg = _write_synthetic_gis_inputs(tmp_path, municipality="NonMutateCity")
    cfg_before = copy.deepcopy(cfg)

    resolved_cfg, model, audit = synthesize_baseline_network(cfg)
    assert cfg == cfg_before, "Caller cfg must not be mutated in place"
    assert resolved_cfg["source_and_storage"]["tank_bottom_elev_m"] != 999.0
    assert abs(resolved_cfg["source_and_storage"]["tank_bottom_elev_m"] - audit["tank_site"]["z_min_m"]) < 1e-6

    out_dir = tmp_path / "prebuilt_run"
    qa_json = execute_pipeline(
        cfg=resolved_cfg,
        out_dir=out_dir,
        prebuilt_baseline={
            "resolved_cfg": resolved_cfg,
            "model": model,
            "synthesis_audit": audit,
            "discretization_audit": audit.get("discretization_audit"),
        },
    )
    assert qa_json["project"]["municipality"] == "NonMutateCity"
    assert (out_dir / "00_Engine_and_Config" / "gis_synthesis_audit.json").exists()


def test_headless_evaluate_project_readiness_guards_and_domain_pure_copy(tmp_path: Path) -> None:
    from project_config import (
        MODE_DRAINAGE_ONLY,
        MODE_FULL_CYCLE,
        MODE_WDS_ONLY,
        DrainageConfiguration,
        ProjectConfiguration,
        WdsConfiguration,
        evaluate_live_network_construction,
        evaluate_project_readiness,
    )

    wds_dict = _load_wds_template_dict()
    drain_dict = _load_drainage_template_dict()
    wds_cfg = WdsConfiguration.from_dict(wds_dict)
    drain_cfg = DrainageConfiguration.from_dict(drain_dict)
    proj_cfg = ProjectConfiguration(wds=wds_cfg, drainage=drain_cfg)

    rep_m1 = evaluate_project_readiness(proj_cfg, active_mode=MODE_FULL_CYCLE)
    assert len(rep_m1.stages) == 5
    assert rep_m1.stages[0]["ready"] is False
    assert rep_m1.stages[1]["ready"] is True
    assert rep_m1.stages[4]["ready"] is False
    for st_i in rep_m1.stages:
        assert "Tab " not in st_i["detail"]

    rep_m2 = evaluate_project_readiness(proj_cfg, active_mode=MODE_WDS_ONLY)
    assert len(rep_m2.stages) == 5
    assert rep_m2.stages[3]["ready"] is True

    rep_m3 = evaluate_project_readiness(proj_cfg, active_mode=MODE_DRAINAGE_ONLY)
    assert len(rep_m3.stages) == 5
    assert all(s["ready"] for s in rep_m3.stages)
    assert "Tab " not in rep_m3.stages[4]["detail"]

    rep_m3_standalone = evaluate_project_readiness(
        ProjectConfiguration(wds=None, drainage=drain_cfg),
        active_mode=MODE_DRAINAGE_ONLY,
    )
    assert rep_m3_standalone.all_ready is True
    assert "None" not in rep_m3_standalone.stages[3]["detail"]

    # Rejection of None thresholds (no float(... or 0.0) silent coercion) & auto_acq_result bbox wiring
    cfg_none_crit = copy.deepcopy(wds_dict)
    cfg_none_crit["criteria"]["p_min_m"] = None
    rep_none_p = evaluate_project_readiness((cfg_none_crit, drain_dict), active_mode=MODE_WDS_ONLY)
    assert rep_none_p.stages[3]["ready"] is False
    assert rep_none_p.all_ready is False

    cfg_none_usc = copy.deepcopy(wds_dict)
    cfg_none_usc["criteria"]["u_sc_mps"] = None
    rep_none_u = evaluate_project_readiness((cfg_none_usc, drain_dict), active_mode=MODE_WDS_ONLY)
    assert rep_none_u.stages[3]["ready"] is False

    cfg_none_tank = copy.deepcopy(wds_dict)
    cfg_none_tank["source_and_storage"]["tank_h_min_m"] = None
    rep_none_t = evaluate_project_readiness((cfg_none_tank, drain_dict), active_mode=MODE_WDS_ONLY)
    assert rep_none_t.stages[2]["ready"] is False

    # inputs_ok=False must fail Stage 4 & Stage 5 even when Stages 1-3 otherwise look valid
    gis_cfg = _write_synthetic_gis_inputs(tmp_path, municipality="InputsGuardCity")
    gis_cfg["pipes"]["baseline_roughness"] = -10.0
    rep_bad_inputs = evaluate_project_readiness((gis_cfg, drain_dict), active_mode=MODE_WDS_ONLY)
    assert rep_bad_inputs.baseline_network_state["inputs_ok"] is False
    assert rep_bad_inputs.stages[3]["ready"] is False
    assert rep_bad_inputs.all_ready is False

    # auto_select_tank_site=False enforces tank_site validation even before GIS model built;
    # auto_acq_result provides fallback bbox for coordinate validation
    cfg_bad_tk = copy.deepcopy(wds_dict)
    cfg_bad_tk["topology"]["gis_synthesis"]["tank_site"] = {"id": "T1", "x": 0.0, "y": 0.0, "z_min_m": None}
    rep_manual_tk = evaluate_project_readiness(
        (cfg_bad_tk, drain_dict),
        active_mode=MODE_WDS_ONLY,
        auto_select_tank_site=False,
    )
    assert rep_manual_tk.stages[2]["ready"] is False

    cfg_out_src = copy.deepcopy(wds_dict)
    cfg_out_src["topology"]["gis_synthesis"]["sources"] = [{"id": "R1", "x": 510000.0, "y": 4200000.0, "min_head_m": 103.3, "max_head_m": 104.0}]
    rep_bbox_acq = evaluate_project_readiness(
        (cfg_out_src, drain_dict),
        active_mode=MODE_WDS_ONLY,
        auto_select_tank_site=True,
        auto_acq_result={"nodes_preview": [{"x": 500000.0, "y": 4200000.0}, {"x": 500500.0, "y": 4200500.0}]},
    )
    assert rep_bbox_acq.stages[2]["ready"] is False

    # Legacy .inp live evaluation resolves source_reservoir_id & primary_feed_pipe_id into resolved_cfg
    legacy_cfg = copy.deepcopy(wds_dict)
    legacy_cfg["topology"]["input_mode"] = "legacy_inp"
    legacy_cfg["topology"]["source_reservoir_id"] = None
    legacy_cfg["topology"]["primary_feed_pipe_id"] = None
    legacy_before = copy.deepcopy(legacy_cfg)
    legacy_model = {
        "junctions": {"J1": {"elev": 90.0, "demand": 1.0}},
        "pipes": {"P_FEED_1": {"node1": "RES_A", "node2": "J1", "length": 120.0, "diameter": 150.0, "roughness": 120.0}},
        "reservoirs": {"RES_A": {"head": 104.0}},
        "tanks": {},
        "coordinates": {"RES_A": (500000.0, 4200000.0), "J1": (500120.0, 4200000.0)},
    }
    legacy_state = evaluate_live_network_construction(legacy_cfg, imported_baseline_network=legacy_model)
    assert legacy_cfg == legacy_before
    assert legacy_state["resolved_cfg"]["topology"]["source_reservoir_id"] == "RES_A"
    assert legacy_state["resolved_cfg"]["topology"]["primary_feed_pipe_id"] == "P_FEED_1"

    # Fresh subprocess blocking streamlit and plotly must import & run evaluate_project_readiness cleanly
    code = (
        "import sys; sys.dont_write_bytecode = True; "
        "sys.modules['streamlit'] = None; sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "import yaml, project_config; "
        f"w = project_config.WdsConfiguration.from_dict(yaml.safe_load(open({str(ENGINE_DIR / 'config_template.yaml')!r}))); "
        f"d = project_config.DrainageConfiguration.from_dict(yaml.safe_load(open({str(ENGINE_DIR / 'drainage' / 'drainage_config_template.yaml')!r}))); "
        "r = project_config.evaluate_project_readiness(project_config.ProjectConfiguration(w, d), active_mode=project_config.MODE_DRAINAGE_ONLY); "
        "assert r.all_ready is True"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Headless readiness failed:\n{proc.stderr}"


def test_execute_pipeline_with_prebuilt_baseline_skips_gis_resynthesis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hydraulics.sizing as sizing_mod
    import wds_engine

    cfg = _write_synthetic_gis_inputs(tmp_path, municipality="SpySkipCity")
    resolved_cfg, model, audit = sizing_mod.synthesize_baseline_network(cfg)

    calls = {"count": 0}
    orig_synth = sizing_mod.synthesize_baseline_network

    def _spy_synth(*args: Any, **kwargs: Any) -> Any:
        calls["count"] += 1
        return orig_synth(*args, **kwargs)

    monkeypatch.setattr(wds_engine, "synthesize_baseline_network", _spy_synth)
    monkeypatch.setattr(sizing_mod, "synthesize_baseline_network", _spy_synth)

    wds_engine.execute_pipeline(
        cfg=resolved_cfg,
        out_dir=tmp_path / "run_prebuilt",
        prebuilt_baseline={
            "resolved_cfg": resolved_cfg,
            "model": model,
            "synthesis_audit": audit,
            "discretization_audit": audit.get("discretization_audit"),
        },
    )
    assert calls["count"] == 0, f"Expected 0 synthesis calls with prebuilt_baseline, got {calls['count']}"
