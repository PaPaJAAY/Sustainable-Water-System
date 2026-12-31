"""AppTest verification of GEM-15 v1.1 selector, GEE input, building-height summary card & Tab 5 P_min button."""
from __future__ import annotations

import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

sys.dont_write_bytecode = True

UI_DIR = Path(__file__).resolve().parents[1]
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))


def test_gem15_tab1_and_tab5_ui_flow(tmp_path: Path) -> None:
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    dem_sel = at.selectbox(key="auto_dem_dataset")
    assert "Copernicus GLO-30 (with Open-Meteo failover)" in dem_sel.options
    assert "SRTMGL1 (with Open-Meteo failover)" in dem_sel.options
    assert "GEM-15 v1.1 (15m DTM + DSM)" in dem_sel.options

    # Selecting GEM-15 reveals optional Earth Engine checkbox and Cloud Project ID input
    dem_sel.set_value("GEM-15 v1.1 (15m DTM + DSM)").run()
    assert not at.exception
    assert at.checkbox(key="auto_gem15_use_ee") is not None
    assert at.text_input(key="auto_gem15_ee_project") is not None

    saved_dir = tmp_path / "dem_library" / "messina"
    saved_dir.mkdir(parents=True)
    dtm_p = saved_dir / "messina_gem15_v1_1_dtm.tif"
    dsm_p = saved_dir / "messina_gem15_v1_1_dsm.tif"
    meta_p = saved_dir / "messina_gem15_v1_1_meta.json"
    dtm_p.write_bytes(b"FAKE_DTM")
    dsm_p.write_bytes(b"FAKE_DSM")
    meta_p.write_text("{}", encoding="utf-8")

    # Populate acquired GEM-15 stats in session_state and verify Tab 1 card + saved folder + 1-click actions
    at.session_state["auto_acq_result"] = {
        "epsg": "EPSG:32633",
        "node_count": 8,
        "link_count": 9,
        "dem_source": "GEM15_v1_1_DTM_DSM",
        "elevation_min_m": 40.0,
        "elevation_max_m": 85.0,
    }
    at.session_state["gem15_building_stats"] = {
        "dtm_geotiff_path": str(dtm_p),
        "dsm_geotiff_path": str(dsm_p),
        "meta_json_path": str(meta_p),
        "saved_dir": str(saved_dir),
        "cache_hit": True,
        "attribution": "GEM-15 © Google, CC-BY 4.0",
        "max_building_height_m": 28.0,
        "p95_building_height_m": 18.5,
        "max_roof_elevation_m": 113.0,
        "suggested_p_min_m": 33.0,
    }
    at.run()
    assert not at.exception
    captions_text = "\n".join(c.value for c in at.caption)
    assert str(saved_dir) in captions_text
    assert "messina_gem15_v1_1_dtm.tif" in captions_text
    assert "messina_gem15_v1_1_dsm.tif" in captions_text
    assert "GEM-15 © Google, CC-BY 4.0" in captions_text
    assert at.button(key="btn_open_gem15_folder") is not None

    # Reuse saved DTM locally populates auto_geotiff_override_path
    at.button(key="btn_reuse_gem15_dtm_local").click().run()
    assert not at.exception
    assert at.session_state["auto_geotiff_override_path"] == str(dtm_p.resolve())
    assert at.session_state["auto_geotiff_override_name"] == dtm_p.name

    # Tab 1 button applies suggested P_min = 33.0 m to Tab 5 crit_p_min
    at.button(key="btn_apply_gem15_p_min_tab1").click().run()
    assert not at.exception
    assert float(at.session_state["crit_p_min"]) == 33.0
    assert at.session_state["criteria_manual_unlocked"] is True

    # Reset crit_p_min and verify Tab 5's own 1-click apply button
    at.session_state["gem15_building_stats"] = {
        "dtm_geotiff_path": str(dtm_p),
        "dsm_geotiff_path": str(dsm_p),
        "meta_json_path": str(meta_p),
        "saved_dir": str(saved_dir),
        "cache_hit": False,
        "attribution": "GEM-15 © Google, CC-BY 4.0",
        "max_building_height_m": 32.0,
        "p95_building_height_m": 21.0,
        "max_roof_elevation_m": 117.0,
        "suggested_p_min_m": 37.0,
    }
    at.run()
    at.button(key="btn_apply_gem15_p_min_tab5").click().run()
    assert not at.exception
    assert float(at.session_state["crit_p_min"]) == 37.0
