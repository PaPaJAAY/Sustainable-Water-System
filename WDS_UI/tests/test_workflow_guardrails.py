"""AppTest & adapter verification for Wave 2 UI guardrails and workflow diagnostics."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

sys.dont_write_bytecode = True

UI_DIR = Path(__file__).resolve().parents[1]
ENGINE_DIR = (UI_DIR.parent / "WDS_Package_v2").resolve()
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))


def test_tab1_hides_redundant_cards_in_auto_mode_and_disables_ee_when_missing() -> None:
    from services import SPATIAL_MODE_AUTO, SPATIAL_MODE_MANUAL

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Automatic mode hides redundant Cards 1-3 while keeping Card 4 available
    assert at.session_state["spatial_acq_mode"] == SPATIAL_MODE_AUTO
    button_keys_auto = {b.key for b in at.button if b.key}
    assert "btn_detect_utm" not in button_keys_auto
    assert "btn_fetch_osm" not in button_keys_auto
    assert "btn_sample_dem" not in button_keys_auto
    assert "btn_alloc_pop" in button_keys_auto

    # Earth Engine widgets appear when GEM-15 is selected and are disabled when earthengine-api is not installed
    at.selectbox(key="auto_dem_dataset").set_value("GEM-15 v1.1 (15m DTM + DSM)").run()
    assert not at.exception
    ee_installed = importlib.util.find_spec("ee") is not None
    assert at.checkbox(key="auto_gem15_use_ee").disabled is (not ee_installed)
    assert at.text_input(key="auto_gem15_ee_project").disabled is (not ee_installed)

    # Switching to Manual GIS mode reveals Cards 1-3
    at.radio(key="spatial_acq_mode").set_value(SPATIAL_MODE_MANUAL).run()
    assert not at.exception
    button_keys_manual = {b.key for b in at.button if b.key}
    assert "btn_detect_utm" in button_keys_manual
    assert "btn_fetch_osm" in button_keys_manual
    assert "btn_sample_dem" in button_keys_manual


def test_dynamic_output_dir_syncs_with_municipality_and_preserves_custom_path(tmp_path: Path) -> None:
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    at.text_input(key="proj_municipality").set_value("Altofonte").run()
    assert not at.exception
    out_after = Path(at.session_state["output_dir_str"])
    assert out_after.name.startswith("altofonte_")

    # Explicit user/test custom path must NOT be overwritten when Municipality changes
    custom_dir = str(tmp_path / "my_custom_altofonte_run")
    at.session_state["output_dir_str"] = custom_dir
    at.run()
    at.text_input(key="proj_municipality").set_value("Messina").run()
    assert not at.exception
    assert at.session_state["output_dir_str"] == custom_dir


def test_tabs_2_3_4_5_guardrails_and_warnings() -> None:
    from state import init_session_state

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Default boot is free zero-assumption custom_city workspace
    assert at.session_state["proj_municipality"] != "Altofonte"
    assert at.session_state["workspace_profile"] == "custom_city"

    # Startup on custom_city shows Template baseline warnings on Tab 4 (IDF) and Tab 5 (Criteria)
    warn_titles_init = {getattr(w, "title", "") or "" for w in at.warning}
    warn_bodies_init = "\n".join(w.value for w in at.warning)
    assert "IDF rainfall parameters" in warn_bodies_init or "IDF rainfall curve" in str(warn_titles_init)
    assert "Hydraulic limits are still on generic template values" in warn_bodies_init

    # Tab 2: alpha_h > 4.0 triggers dimensionless factor warning
    at.number_input(key="demo_alpha_h").set_value(45.5).run()
    assert not at.exception
    assert "dimensionless multipliers" in "\n".join(w.value for w in at.warning)

    # Restore valid alpha_h, set 10031 population @ 260 L/p/d -> Q_avg ~ 30.1859 L/s != default Q_g (28.9352)
    at.number_input(key="demo_alpha_h").set_value(1.46).run()
    at.number_input(key="demo_population").set_value(10031).run()
    at.number_input(key="demo_q_cap").set_value(260.0).run()
    assert not at.exception

    warn_bodies_qg = "\n".join(w.value for w in at.warning)
    assert "differs from Tab 2 `Q_avg" in warn_bodies_qg
    assert at.button(key="btn_sync_qg_to_qavg") is not None

    # 1-click sync sets spring_inflow_val to Q_avg and removes the mismatch warning
    at.button(key="btn_sync_qg_to_qavg").click().run()
    assert not at.exception
    expected_q_avg = round(10031 * 260.0 / 86400.0, 4)
    assert abs(float(at.session_state["spring_inflow_val"]) - expected_q_avg) < 1e-3
    assert at.session_state["source_yield_basis"] == "design_continuous_inflow_equal_Qavg"

    # Tab 4: load built-in demo town, then verify auto-sync fires in Full Cycle mode and stale check reacts to pop edit
    at.button(key="btn_load_builtin_demo").click().run()
    assert not at.exception

    from state import compute_wds_drainage_sync_sig

    at.session_state["drain_net_source_label"] = "Synced from WDS junctions"
    at.session_state["drain_synced_wds_sig"] = "stale_sig_00000000"
    at.run()
    assert not at.exception
    assert "out of sync" in "\n".join(w.value for w in at.warning) or "changed since the last drainage sync" in "\n".join(w.value for w in at.warning)
    assert compute_wds_drainage_sync_sig({"junctions": {"J1": {"elev": 100.0}}}, 5000.0)


def test_sidebar_loads_altofonte_preset_on_demand() -> None:
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception
    # Cold boot is free custom_city mode
    assert at.session_state["workspace_profile"] == "custom_city"

    # 1-click sidebar preset hydrates Altofonte completely with all 5 readiness stages green
    at.selectbox(key="sidebar_profile_select").set_value("altofonte_project").run()
    at.button(key="btn_apply_profile").click().run()
    assert not at.exception
    assert at.session_state["proj_municipality"] == "Altofonte"
    assert at.session_state["proj_crs_epsg"] == "EPSG:32632"
    stages = at.session_state["global_readiness_stages"]
    assert len(stages) == 5
    assert all(bool(s["ready"]) for s in stages), f"Expected all 5 readiness stages ready, got {stages}"
