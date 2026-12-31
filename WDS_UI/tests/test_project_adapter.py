"""UI adapter & Streamlit regression tests for Candidate #1 (Project Configuration & Readiness)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = REPO_ROOT / "WDS_Package_v2"
UI_DIR = REPO_ROOT / "WDS_UI"
for p in (str(ENGINE_DIR), str(UI_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load_wds_template_dict() -> Dict[str, Any]:
    return yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))


def _load_drainage_template_dict() -> Dict[str, Any]:
    return yaml.safe_load((ENGINE_DIR / "drainage" / "drainage_config_template.yaml").read_text(encoding="utf-8"))


def test_streamlit_adapter_lossless_yaml_round_trips_zero_session_bleed_and_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hydraulics.sizing as sizing_mod
    from project_config import MODE_FULL_CYCLE
    from state.project_adapter import (
        apply_loaded_yaml_to_state,
        build_config_from_state,
        build_drainage_config_from_state,
        build_live_workspace_snapshot,
        init_session_state,
        restore_conditional_widget_state,
        snapshot_conditional_widget_state,
    )

    state: Dict[str, Any] = {}
    init_session_state(state=state)

    # 1. Lossless WDS YAML hydration + rebuild via plain dict state
    wds_in = _load_wds_template_dict()
    wds_in["project"]["municipality"] = "AdapterVille"
    wds_in["project"]["custom_proj_meta"] = "sector-A"
    wds_in["demographics"]["floating_population"] = 450
    wds_in["topology"]["discretization"] = {
        "enabled": True,
        "max_reach_length_m": 150.0,
        "max_elevation_step_m": 8.0,
        "min_reach_length_m": 12.0,
    }
    wds_in["source_and_storage"]["source_head_m"] = 250.0
    wds_in["pipes"]["pipe_upgrades"] = {"P1": 200}
    wds_in["zoning"]["dem_vertical_uncertainty_m"] = 0.85
    wds_in["zoning"]["custom_zoning_extra"] = "ridge-buffer"
    wds_in["tank"] = {
        "geometry": {"shape": "rectangular", "compartments": 2, "aspect_ratio_mode": "explicit", "length_to_width_ratio": 1.6},
        "vault_note": "buried-rc",
    }
    wds_in["source_and_storage"]["two_tank_supply"] = {
        "enabled": True,
        "spring_tank_id": "T_SP",
        "head_tank_id": "T_HD",
        "adduction_pipe_id": "P_ADD",
        "spring_x": 500000.0,
        "spring_y": 4200000.0,
        "spring_elev_m": 210.0,
        "spring_water_depth_m": 2.0,
        "adduction_target_velocity_mps": 1.1,
        "adduction_length_m": 350.0,
        "adduction_vertices": [[500000.0, 4200000.0], [500200.0, 4200150.0]],
        "adduction_minor_loss_k": 1.8,
        "adduction_roughness": 130.0,
        "custom_tt_note": "gravity-main",
    }
    wds_in["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 6.5,
        "p_min_crit_m": 14.0,
        "n_minus_1_demand_basis": "Q_avg",
        "max_segment_length_m": 310.0,
        "top_k": 4,
        "critical_node_ids": ["J_HOSP"],
        "custom_n1_field": "valve-audit",
    }
    wds_in["baseline_snapshot"] = {"qa": {"remediated_peak_p_min_m": 22.1}}
    wds_in["data_provenance"] = {"regulatory_standard": "Uploaded Custom Standard v2"}
    wds_in["custom_wds_tag"] = "preserved-wds"
    assert apply_loaded_yaml_to_state(wds_in, state=state) == "wds"

    wds_out, wds_warns = build_config_from_state(state=state)
    assert not wds_warns
    assert wds_out["project"]["custom_proj_meta"] == "sector-A"
    assert wds_out["zoning"]["dem_vertical_uncertainty_m"] == 0.85
    assert wds_out["zoning"]["custom_zoning_extra"] == "ridge-buffer"
    assert wds_out["tank"]["vault_note"] == "buried-rc"
    tt_out = wds_out["source_and_storage"]["two_tank_supply"]
    assert tt_out["adduction_length_m"] == 350.0
    assert tt_out["adduction_vertices"] == [[500000.0, 4200000.0], [500200.0, 4200150.0]]
    assert tt_out["adduction_roughness"] == 130.0
    assert tt_out["custom_tt_note"] == "gravity-main"
    assert wds_out["n_minus_1"] == wds_in["n_minus_1"]
    assert wds_out["baseline_snapshot"] == {"qa": {"remediated_peak_p_min_m": 22.1}}
    assert wds_out["data_provenance"]["regulatory_standard"] == "Uploaded Custom Standard v2"
    assert wds_out["custom_wds_tag"] == "preserved-wds"

    # 2. Zero session bleed when subsequent minimal WDS YAML omits optional blocks
    wds_minimal = _load_wds_template_dict()
    wds_minimal.pop("n_minus_1", None)
    wds_minimal.pop("baseline_snapshot", None)
    wds_minimal.pop("tank", None)
    wds_minimal["demographics"].pop("floating_population", None)
    wds_minimal["topology"].pop("discretization", None)
    (wds_minimal["topology"].get("gis_synthesis") or {}).pop("discretization", None)
    wds_minimal["source_and_storage"].pop("source_head_m", None)
    wds_minimal["pipes"].pop("pipe_upgrades", None)
    wds_minimal["zoning"].pop("dem_vertical_uncertainty_m", None)
    wds_minimal["source_and_storage"].pop("two_tank_supply", None)
    assert apply_loaded_yaml_to_state(wds_minimal, state=state) == "wds"
    assert state["n1_enabled"] is False
    assert state["n1_critical_node_ids"] == []
    assert state["dem_sigma_override_enabled"] is False
    assert state["baseline_snapshot"] is None
    assert state["two_tank_enabled"] is False
    assert state["source_head_override"] is False
    assert state["tank_geom_shape"] == "circular"
    assert state["demo_floating_pop"] == 0
    assert state["demo_no_floating"] is True
    assert state["disc_enabled"] is False
    wds_min_out, _ = build_config_from_state(state=state)
    assert wds_min_out["n_minus_1"]["enabled"] is False
    assert wds_min_out["zoning"]["dem_vertical_uncertainty_m"] is None
    assert "baseline_snapshot" not in wds_min_out
    assert wds_min_out["source_and_storage"]["two_tank_supply"]["enabled"] is False
    assert wds_min_out["source_and_storage"]["source_head_m"] is None
    assert wds_min_out["tank"]["geometry"]["shape"] == "circular"
    assert wds_min_out["pipes"]["pipe_upgrades"] == {}
    assert wds_min_out["demographics"]["floating_population"] == 0
    assert wds_min_out["topology"]["discretization"]["enabled"] is False

    # 3. Lossless Drainage YAML hydration + custom SAF factor without preset + node/reach/wds_summary extras
    drain_in = _load_drainage_template_dict()
    drain_in["system_type"] = "stormwater"
    drain_in["hydrology"]["idf_mode"] = "gev_simple_scaling"
    drain_in["hydrology"]["wave_celerity_factor"] = 1.5
    drain_in["hydrology"]["gev_simple_scaling"] = {
        "mu_1h_mm": 29.0,
        "sigma_1h_mm": 9.0,
        "xi_1h": 0.12,
        "return_period_yr": 25.0,
        "subhourly_scaling": {
            "enabled": True,
            "regional_preset": "sicily_cw",
            "beta_1": 0.31,
            "beta_2": 0.037,
            "p60_med_mm": 29.0,
        },
        "sampling_adjustment": {
            "factor": 1.18,
            "apply_saf_to_p60_med": True,
        },
        "gev_custom_note": "extra-gev",
    }
    drain_in["sanitary"]["wds_summary_json"] = "run_01/qa_qc_summary.json"
    drain_in["network"]["nodes"][0]["x"] = 500100.0
    drain_in["network"]["nodes"][0]["y"] = 4200100.0
    drain_in["network"]["nodes"][0]["catchment"]["landuse_hsg"] = {"urban": "C"}
    drain_in["network"]["nodes"][-1]["outfall_invert_m"] = 84.5
    drain_in["network"]["reaches"][0]["shape"] = "box"
    drain_in["network"]["reaches"][0]["slope_m_per_m"] = 0.012
    drain_in["network"]["reaches"][0]["coords"] = [[500100.0, 4200100.0], [500250.0, 4200050.0]]
    drain_in["custom_drain_tag"] = "preserved-drain"
    assert apply_loaded_yaml_to_state(drain_in, state=state) == "drainage"
    assert state["drain_saf_preset"] == "custom"

    drain_out, drain_warns = build_drainage_config_from_state(state=state)
    assert not drain_warns
    assert drain_out["system_type"] == "stormwater"
    assert drain_out["hydrology"]["idf_mode"] == "gev_simple_scaling"
    assert drain_out["hydrology"]["wave_celerity_factor"] == 1.5
    assert drain_out["hydrology"]["gev_simple_scaling"]["subhourly_scaling"]["regional_preset"] == "sicily_cw"
    assert drain_out["hydrology"]["gev_simple_scaling"]["sampling_adjustment"]["factor"] == 1.18
    assert drain_out["hydrology"]["gev_simple_scaling"]["gev_custom_note"] == "extra-gev"
    assert drain_out["sanitary"]["wds_summary_json"] == "run_01/qa_qc_summary.json"
    assert drain_out["network"]["nodes"][0]["x"] == 500100.0
    assert drain_out["network"]["nodes"][0]["catchment"]["landuse_hsg"] == {"urban": "C"}
    assert drain_out["network"]["nodes"][-1]["outfall_invert_m"] == 84.5
    assert drain_out["network"]["reaches"][0]["shape"] == "box"
    assert drain_out["network"]["reaches"][0]["slope_m_per_m"] == 0.012
    assert drain_out["network"]["reaches"][0]["coords"] == [[500100.0, 4200100.0], [500250.0, 4200050.0]]
    assert drain_out["custom_drain_tag"] == "preserved-drain"

    # 3b. Zero session bleed when minimal Drainage YAML omits optional blocks
    drain_minimal = _load_drainage_template_dict()
    drain_minimal.pop("discretization", None)
    drain_minimal["hydrology"].pop("gev_simple_scaling", None)
    (drain_minimal["hydrology"].get("power_law") or {}).pop("subhourly_scaling", None)
    (drain_minimal["hydrology"].get("power_law") or {}).pop("sampling_adjustment", None)
    drain_minimal["hydrology"].pop("sampling_adjustment", None)
    drain_minimal["hydrology"].pop("runoff_lookup_citation", None)
    drain_minimal["hydrology"].pop("runoff_lookup_table", None)
    assert apply_loaded_yaml_to_state(drain_minimal, state=state) == "drainage"
    assert state["drain_saf_preset"] == "none"
    assert state["drain_saf_factor"] == 1.0
    assert state["drain_saf_apply_p60"] is False
    assert state["drain_sub_enabled"] is False
    assert state["drain_sub_preset"] == "custom"
    assert state["drain_lookup_citation"] == ""
    assert state["drain_lookup_json"] == "{}"
    assert state["disc_enabled"] is False

    # 4. Conditional widget shadow snapshot/restore survives simulated hidden-tab GC
    state["demo_population"] = 7777
    snapshot_conditional_widget_state(state=state)
    del state["demo_population"]
    restore_conditional_widget_state(state=state)
    assert state["demo_population"] == 7777

    # 5. Single-pass build_live_workspace_snapshot calls GIS synthesis at most once
    streets = tmp_path / "streets.geojson"
    streets.write_text(
        '{"type":"FeatureCollection","features":['
        '{"type":"Feature","properties":{"id":"P1"},"geometry":{"type":"LineString","coordinates":[[500000,4200000],[500200,4200000]]}}'
        "]}",
        encoding="utf-8",
    )
    dem_csv = tmp_path / "dem.csv"
    dem_csv.write_text(
        "x,y,elevation_m\n499800,4199800,130.0\n500600,4199800,110.0\n500600,4200200,110.0\n499800,4200200,130.0\n",
        encoding="utf-8",
    )
    state["gis_links_path"] = str(streets)
    state["gis_dem_path"] = str(dem_csv)
    state["gis_tank_x"] = 500000.0
    state["gis_tank_y"] = 4200000.0

    synth_calls = {"count": 0}
    orig_synth = sizing_mod.synthesize_baseline_network

    def _spy_synth_snap(*args: Any, **kwargs: Any) -> Any:
        synth_calls["count"] += 1
        return orig_synth(*args, **kwargs)

    monkeypatch.setattr(sizing_mod, "synthesize_baseline_network", _spy_synth_snap)

    snap = build_live_workspace_snapshot(MODE_FULL_CYCLE, state=state)
    assert synth_calls["count"] == 1
    assert snap.live_state["has_model"] is True
    assert len(snap.stages) == 5


def test_single_pass_snapshot_avoids_redundant_config_rebuilds_across_tabs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from streamlit.testing.v1 import AppTest
    import state.project_adapter as adapter_mod

    counts = {"wds": 0, "drain": 0}
    orig_wds = adapter_mod.build_wds_configuration_from_state
    orig_drain = adapter_mod.build_drainage_configuration_from_state

    def _spy_wds(*args: Any, **kwargs: Any) -> Any:
        counts["wds"] += 1
        return orig_wds(*args, **kwargs)

    def _spy_drain(*args: Any, **kwargs: Any) -> Any:
        counts["drain"] += 1
        return orig_drain(*args, **kwargs)

    monkeypatch.setattr(adapter_mod, "build_wds_configuration_from_state", _spy_wds)
    monkeypatch.setattr(adapter_mod, "build_drainage_configuration_from_state", _spy_drain)

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception
    assert counts["wds"] == 1, f"Expected 1 WDS config build per clean rerun, got {counts['wds']}"
    assert counts["drain"] == 1, f"Expected 1 Drainage config build per clean rerun, got {counts['drain']}"
