"""
WDS_UI/tests/test_ui_and_acquisition.py
=======================================
Isolated pytest suite covering:
1. Deterministic WGS84 UTM Zone detection & pyproj verification (North/South + override + rejection).
2. Local User_GeoTIFF DEM provenance tagging & coverage failure checks.
3. Verified Census Polygon GeoJSON & Gridded Raster population allocation with exact mass conservation.
4. Structured file parsers (.csv, .xlsx, .json, .yaml) for diurnal patterns & design criteria.
5. Streamlit AppTest verification of zero-assumption controls, UTM detector, and dual upload/manual workflows.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import openpyxl
from PIL import Image, TiffImagePlugin
import pytest
import yaml

sys.dont_write_bytecode = True

UI_DIR = Path(__file__).resolve().parent.parent
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))

import data_acquisition


def _write_test_geotiff(tif_path: Path, arr: np.ndarray, xmin: float, ymax: float, dx: float, dy: float) -> None:
    img = Image.fromarray(arr.astype(np.float32), mode="F")
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    ifd[33550] = (float(dx), float(dy), 0.0)
    ifd[33922] = (0.0, 0.0, 0.0, float(xmin), float(ymax), 0.0)
    img.save(tif_path, format="TIFF", tiffinfo=ifd)


# ==============================================================================
# 1. Deterministic WGS84 UTM Zone Detector & PyProj Verification
# ==============================================================================

def test_deterministic_utm_zone_detector_north_south_and_override() -> None:
    # Northern hemisphere: lon=15.0 E, lat=38.0 N -> floor((15+180)/6)+1 = 33 -> EPSG:32633
    res_n = data_acquisition.detect_utm_crs_from_wgs84(15.0, 38.0)
    assert res_n["source"] == "WGS84_UTM_Formula"
    assert res_n["epsg"] == "EPSG:32633"
    assert res_n["utm_zone"] == 33
    assert res_n["hemisphere"] == "N"
    assert res_n["pyproj_verified"] is True
    assert res_n["manual_override"] is False

    # Southern hemisphere: Sao Paulo lon=-46.63, lat=-23.55 -> floor((-46.63+180)/6)+1 = 23 -> EPSG:32723
    res_s = data_acquisition.detect_utm_crs_from_wgs84(-46.63, -23.55)
    assert res_s["epsg"] == "EPSG:32723"
    assert res_s["utm_zone"] == 23
    assert res_s["hemisphere"] == "S"
    assert res_s["pyproj_verified"] is True

    # Manual override to valid projected EPSG
    res_ov = data_acquisition.detect_utm_crs_from_wgs84(15.0, 38.0, manual_epsg_override="EPSG:32618")
    assert res_ov["epsg"] == "EPSG:32618"
    assert res_ov["computed_epsg"] == "EPSG:32633"
    assert res_ov["manual_override"] is True
    assert res_ov["pyproj_verified"] is True

    # Geographic degree EPSG:4326 override must be rejected
    with pytest.raises(ValueError, match="geographic degree CRS"):
        data_acquisition.detect_utm_crs_from_wgs84(15.0, 38.0, manual_epsg_override="EPSG:4326")


# ==============================================================================
# 2. Provenance-Tagged DEM Sampler (User_GeoTIFF & Coverage Failure)
# ==============================================================================

def test_user_geotiff_dem_sampler_provenance_and_coverage_failure(tmp_path: Path) -> None:
    dem_arr = np.full((4, 4), 145.5, dtype=np.float32)
    tif_path = tmp_path / "local_dem.tif"
    _write_test_geotiff(tif_path, dem_arr, xmin=500000.0, ymax=4200800.0, dx=200.0, dy=200.0)

    nodes_ok = {"J1": (500200.0, 4200600.0), "J2": (500500.0, 4200300.0)}
    out_csv = tmp_path / "sampled.csv"
    res = data_acquisition.sample_dem_with_provenance(
        node_coords_utm=nodes_ok,
        target_epsg="EPSG:32633",
        local_geotiff_path=tif_path,
        out_csv_path=out_csv,
    )
    assert res["provenance"]["source"] == "User_GeoTIFF"
    assert res["elevations"]["J1"] == pytest.approx(145.5, abs=0.05)
    assert out_csv.exists()

    # Node outside GeoTIFF extent must halt cleanly
    with pytest.raises(ValueError, match="DEM COVERAGE FAILURE"):
        data_acquisition.sample_dem_with_provenance(
            node_coords_utm={"J_OUT": (505000.0, 4200500.0)},
            target_epsg="EPSG:32633",
            local_geotiff_path=tif_path,
        )


# ==============================================================================
# 3. Verified Population Spatial Allocation (Exact Mass Conservation sum P_j == P)
# ==============================================================================

def test_population_spatial_allocation_census_polygons_and_raster_mass_conservation(tmp_path: Path) -> None:
    nodes_utm = {
        "J1": (500100.0, 4200100.0),
        "J2": (500200.0, 4200100.0),
        "J3": (500600.0, 4200100.0),
    }

    # A. Official Census Polygons GeoJSON (Priority 1)
    census_geojson = tmp_path / "census.geojson"
    census_geojson.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"population": 3000},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[500000.0, 4200000.0], [500400.0, 4200000.0], [500400.0, 4200300.0], [500000.0, 4200300.0], [500000.0, 4200000.0]]],
                    },
                },
                {
                    "type": "Feature",
                    "properties": {"population": 7000},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[500400.0, 4200000.0], [500800.0, 4200000.0], [500800.0, 4200300.0], [500400.0, 4200300.0], [500400.0, 4200000.0]]],
                    },
                },
            ],
        }),
        encoding="utf-8",
    )
    res_poly = data_acquisition.allocate_population_with_provenance(
        total_population=12500,
        node_coords_utm=nodes_utm,
        target_epsg="EPSG:32633",
        census_polygons_geojson=census_geojson,
        dataset_citation="National Census 2021 Tracts",
    )
    assert res_poly["provenance"]["source"] == "Verified_Census"
    assert res_poly["provenance"]["dataset_citation"] == "National Census 2021 Tracts"
    assert res_poly["mass_conservation_error"] < 1e-4
    assert sum(res_poly["nodal_population"].values()) == pytest.approx(12500.0, abs=1e-3)
    # J1 and J2 share polygon 1 (30% -> 15% each = 1875), J3 gets polygon 2 (70% = 8750)
    assert res_poly["nodal_population"]["J1"] == pytest.approx(1875.0, abs=0.1)
    assert res_poly["nodal_population"]["J3"] == pytest.approx(8750.0, abs=0.1)

    # B. WorldPop/GHSL Population GeoTIFF Raster (Priority 2)
    pop_grid = np.array(
        [
            [10.0, 10.0, 40.0, 40.0],
            [10.0, 10.0, 40.0, 40.0],
            [10.0, 10.0, 40.0, 40.0],
            [10.0, 10.0, 40.0, 40.0],
        ],
        dtype=np.float32,
    )
    pop_tif = tmp_path / "worldpop.tif"
    _write_test_geotiff(pop_tif, pop_grid, xmin=500000.0, ymax=4200800.0, dx=200.0, dy=200.0)
    res_ras = data_acquisition.allocate_population_with_provenance(
        total_population=10000,
        node_coords_utm=nodes_utm,
        target_epsg="EPSG:32633",
        pop_raster_tif=pop_tif,
        dataset_citation="WorldPop 2020 100m",
    )
    assert res_ras["provenance"]["source"] == "WorldPop"
    assert res_ras["mass_conservation_error"] < 1e-4
    assert res_ras["nodal_population"]["J3"] > res_ras["nodal_population"]["J1"]

    # C. Refusal to guess when neither source is provided
    with pytest.raises(ValueError, match="refusing to guess"):
        data_acquisition.allocate_population_with_provenance(
            total_population=10000,
            node_coords_utm=nodes_utm,
            target_epsg="EPSG:32633",
        )


# ==============================================================================
# 4. Structured File Parsers (.csv, .xlsx, .json, .yaml) for Dual Workflows
# ==============================================================================

def test_structured_parsers_diurnal_and_design_criteria() -> None:
    vals_24 = [0.6, 0.55, 0.52, 0.54, 0.55, 0.65, 0.85, 1.08, 1.22, 1.23, 1.24, 1.38,
               1.45, 1.34, 1.25, 1.22, 1.20, 1.21, 1.23, 1.25, 1.08, 0.91, 0.82, 0.63]

    # CSV diurnal
    csv_bytes = ("Hour,Multiplier\n" + "\n".join(f"{h:02d}:00,{v}" for h, v in enumerate(vals_24))).encode("utf-8")
    p_csv = data_acquisition.parse_diurnal_pattern_file("curve.csv", csv_bytes)
    assert len(p_csv["multipliers"]) == 24
    assert p_csv["mean_is_unit"] is True

    # XLSX diurnal
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Hour", "Multiplier"])
    for h, v in enumerate(vals_24):
        ws.append([f"{h:02d}:00", v])
    xb = io.BytesIO()
    wb.save(xb)
    p_xlsx = data_acquisition.parse_diurnal_pattern_file("curve.xlsx", xb.getvalue())
    assert p_xlsx["multipliers"] == p_csv["multipliers"]

    # JSON & YAML diurnal
    p_json = data_acquisition.parse_diurnal_pattern_file("curve.json", json.dumps({"hourly_pattern_24h": vals_24}).encode())
    p_yaml = data_acquisition.parse_diurnal_pattern_file("curve.yaml", yaml.safe_dump({"hourly_pattern_24h": vals_24}).encode())
    assert p_json["multipliers"] == vals_24
    assert p_yaml["multipliers"] == vals_24

    # Invalid 12-hour file rejected
    with pytest.raises(ValueError, match="exactly 24"):
        data_acquisition.parse_diurnal_pattern_file("bad.json", json.dumps(vals_24[:12]).encode())

    # Design criteria parsers (.csv, .xlsx, .json, .yaml)
    crit_dict = {
        "p_min_m": 20.0,
        "p_max_m": 60.0,
        "delta_h_max_m": 18.0,
        "v_max_mps": 2.5,
        "u_sc_mps": 0.30,
    }
    c_csv = ("parameter,value\n" + "\n".join(f"{k},{v}" for k, v in crit_dict.items())).encode()
    res_c_csv = data_acquisition.parse_design_criteria_file("code.csv", c_csv)
    assert res_c_csv["criteria"]["p_min_m"] == 20.0
    assert res_c_csv["criteria"]["p_max_m"] == 60.0

    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["parameter", "value"])
    for k, v in crit_dict.items():
        ws2.append([k, v])
    xb2 = io.BytesIO()
    wb2.save(xb2)
    res_c_xlsx = data_acquisition.parse_design_criteria_file("code.xlsx", xb2.getvalue())
    assert res_c_xlsx["criteria"]["v_max_mps"] == 2.5

    res_c_json = data_acquisition.parse_design_criteria_file("code.json", json.dumps({"criteria": crit_dict}).encode())
    res_c_yaml = data_acquisition.parse_design_criteria_file("code.yaml", yaml.safe_dump({"criteria": crit_dict}).encode())
    assert res_c_json["criteria"]["u_sc_mps"] == 0.30
    assert res_c_yaml["criteria"]["delta_h_max_m"] == 18.0

    # Invalid p_min >= p_max rejected
    bad_crit = dict(crit_dict, p_min_m=65.0, p_max_m=60.0)
    with pytest.raises(ValueError, match="0 <= p_min_m < p_max_m"):
        data_acquisition.parse_design_criteria_file("bad_code.json", json.dumps(bad_crit).encode())

    # Drainage IDF & Catchment structured parsers (.csv, .json, .yaml)
    idf_csv = b"duration_min,intensity_mm_hr\n5,120\n15,75\n30,50\n60,32\n"
    p_idf = data_acquisition.parse_drainage_idf_file("idf.csv", idf_csv)
    assert p_idf["idf_mode"] == "direct_idf"
    assert len(p_idf["direct_idf_table"]) == 4

    p_pl = data_acquisition.parse_drainage_idf_file("pl.json", json.dumps({"a_mm_hr_pow": 45.0, "n_exponent": 0.35}).encode())
    assert p_pl["idf_mode"] == "power_law"
    assert p_pl["power_law"]["a_mm_hr_pow"] == 45.0

    catch_yaml = yaml.safe_dump({
        "nodes": [
            {"id": "M1", "type": "manhole", "ground_elev_m": 110.0, "catchment": {"area_ha": 1.5, "cn": 85.0, "population": 300}},
            {"id": "O1", "type": "outfall", "ground_elev_m": 106.0},
        ],
        "reaches": [{"id": "R1", "node_from": "M1", "node_to": "O1", "length_m": 180.0}],
    }).encode()
    p_catch = data_acquisition.parse_drainage_catchment_file("drain.yaml", catch_yaml)
    assert len(p_catch["nodes"]) == 2
    assert len(p_catch["reaches"]) == 1


# ==============================================================================
# 5. Streamlit AppTest: 3 Modes, Dual Controls & Continuous Module A -> B Run
# ==============================================================================

def test_streamlit_app_full_integrated_urban_water_cycle_end_to_end(tmp_path: Path) -> None:
    from streamlit.testing.v1 import AppTest

    # Prepare synthetic raw GIS inputs for Module A (zero pre-built .inp file!)
    nodes_csv = tmp_path / "city_nodes.csv"
    nodes_csv.write_text(
        "id,x,y,population\n"
        "J1,500200.0,4200500.0,1500\n"
        "J2,500450.0,4200500.0,2000\n"
        "J3,500700.0,4200500.0,1500\n",
        encoding="utf-8",
    )
    streets_geojson = tmp_path / "city_streets.geojson"
    streets_geojson.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"link_id": "P1", "from_node": "R1", "to_node": "J1"},
                    "geometry": {"type": "LineString", "coordinates": [[500000.0, 4200500.0], [500200.0, 4200500.0]]},
                },
                {
                    "type": "Feature",
                    "properties": {"link_id": "P2", "from_node": "J1", "to_node": "J2"},
                    "geometry": {"type": "LineString", "coordinates": [[500200.0, 4200500.0], [500450.0, 4200500.0]]},
                },
                {
                    "type": "Feature",
                    "properties": {"link_id": "P3", "from_node": "J2", "to_node": "J3"},
                    "geometry": {"type": "LineString", "coordinates": [[500450.0, 4200500.0], [500700.0, 4200500.0]]},
                },
            ],
        }),
        encoding="utf-8",
    )
    dem_csv = tmp_path / "dem_points.csv"
    dem_csv.write_text(
        "x,y,z\n"
        "499900.0,4200300.0,132.0\n"
        "499900.0,4200700.0,132.0\n"
        "500200.0,4200300.0,105.0\n"
        "500200.0,4200700.0,105.0\n"
        "500450.0,4200300.0,95.0\n"
        "500450.0,4200700.0,95.0\n"
        "500800.0,4200300.0,45.0\n"
        "500800.0,4200700.0,45.0\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception, f"App raised exceptions on startup: {at.exception}"

    # Verify zero-assumption explicit state keys & locked dual controls at startup
    assert at.session_state["spring_inflow_val"] >= 0.0
    assert bool(str(at.session_state["source_yield_basis"]).strip())
    assert at.session_state["tank_init_val"] >= 0.0
    assert bool(str(at.session_state["initial_level_basis"]).strip())
    assert at.session_state["diurnal_manual_unlocked"] is False
    assert at.session_state["criteria_manual_unlocked"] is False
    assert at.session_state["drain_idf_manual_unlocked"] is False
    assert at.session_state["drain_net_manual_unlocked"] is False

    # 1. Switch to Manual GIS mode to reveal Cards 1-3, then click UTM Zone Detector
    from services import SPATIAL_MODE_AUTO, SPATIAL_MODE_MANUAL

    at.radio(key="spatial_acq_mode").set_value(SPATIAL_MODE_MANUAL).run()
    at.number_input(key="wgs84_lon").set_value(15.0)
    at.number_input(key="wgs84_lat").set_value(38.0)
    at.button(key="btn_detect_utm").click().run()
    assert not at.exception
    assert at.session_state["proj_crs_epsg"] == "EPSG:32633"
    assert at.session_state["data_provenance"]["crs"]["source"] == "WGS84_UTM_Formula"
    at.radio(key="spatial_acq_mode").set_value(SPATIAL_MODE_AUTO).run()

    # 2. Verify all 4 dual manual-unlock buttons unlock cleanly without requiring any file
    at.button(key="btn_unlock_diurnal_manual").click().run()
    assert at.session_state["diurnal_manual_unlocked"] is True
    at.button(key="btn_unlock_criteria_manual").click().run()
    assert at.session_state["criteria_manual_unlocked"] is True
    at.button(key="btn_unlock_drain_idf_manual").click().run()
    assert at.session_state["drain_idf_manual_unlocked"] is True
    at.button(key="btn_unlock_drain_net_manual").click().run()
    assert at.session_state["drain_net_manual_unlocked"] is True

    # 3. Configure complete synthetic city in Mode 1 (Full Integrated Urban Water Cycle: Module A -> Module B)
    import pandas as pd

    out_dir = tmp_path / "integrated_run"
    at.session_state["proj_municipality"] = "Integrated Cycle Test City"
    at.session_state["output_dir_str"] = str(out_dir)
    at.session_state["gis_nodes_path"] = str(nodes_csv)
    at.session_state["gis_nodes_name"] = nodes_csv.name
    at.session_state["gis_links_path"] = str(streets_geojson)
    at.session_state["gis_links_name"] = streets_geojson.name
    at.session_state["gis_dem_path"] = str(dem_csv)
    at.session_state["gis_dem_name"] = dem_csv.name
    at.session_state["gis_sources_df"] = pd.DataFrame([
        {"id": "R1", "x": 500000.0, "y": 4200500.0, "elev_m": float("nan"), "min_head_m": 135.3, "max_head_m": 136.0}
    ])
    at.session_state["gis_tank_x"] = 500000.0
    at.session_state["gis_tank_y"] = 4200500.0
    at.session_state["gis_tank_z_from_dem"] = False
    at.session_state["demo_population"] = 5000
    at.session_state["demo_q_cap"] = 200.0
    at.session_state["demo_no_floating"] = False
    at.session_state["demo_floating_pop"] = 1000
    at.session_state["demo_floating_same_unit"] = False
    at.session_state["demo_floating_q_cap"] = 150.0
    at.session_state["spring_inflow_val"] = round((5000 * 200.0 + 1000 * 150.0) / 86400.0, 4)
    at.session_state["source_yield_basis"] = "measured_spring_gauge"
    at.session_state["tank_z_min"] = 132.0
    at.session_state["tank_h_min"] = 0.5
    at.session_state["tank_h_max"] = 4.0
    at.session_state["tank_init_val"] = 2.25
    at.session_state["initial_level_basis"] = "operational_midnight_setpoint"
    at.session_state["tank_h_min_head"] = 135.3
    at.session_state["tank_h_max_head"] = 136.0
    at.session_state["drain_wds_return_factor"] = 0.80
    at.run()
    assert not at.exception

    # Execute full continuous Mode 1 pipeline (Module A -> Sanitary Bridge -> Module B)
    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception, f"Integrated run raised exception: {at.exception}"

    master_p = out_dir / "master_summary.json"
    assert master_p.exists(), f"master_summary.json missing! last_run_error={at.session_state['last_run_error']}"
    master = json.loads(master_p.read_text(encoding="utf-8"))
    assert master["execution_mode"] == "Mode 1: Full Integrated Water Cycle (A -> B)"
    assert master["module_a"]["enabled"] is True
    assert master["module_a"]["overall_pass"] is True
    assert master["module_b"]["enabled"] is True
    assert master["module_b"]["wds_bridge_enabled"] is True
    assert master["module_b"]["overall_pass"] is True
    assert master["overall_pass"] is True
    assert master["data_provenance"]["crs"]["source"] == "WGS84_UTM_Formula"

    # Confirm floating population + reservoir siting window propagated into Module A summary & Module B sanitary bridge
    wds_qa = json.loads((out_dir / "Module_A_WDS" / "04_Report" / "qa_qc_summary.json").read_text(encoding="utf-8"))
    assert wds_qa["sizing"]["resident_population"] == 5000.0
    assert wds_qa["sizing"]["floating_population"] == 1000.0
    assert wds_qa["sizing"]["total_population"] == 6000.0
    assert wds_qa["sizing"]["q_avg_float_lps"] > 0.0
    assert wds_qa["sizing"]["reservoir_siting_window"] is not None
    assert wds_qa["sizing"]["reservoir_siting_window"]["multi_zone_prv_mandatory"] is True  # 60 m relief triggers PRVs!
    drain_sum = json.loads((out_dir / "Module_B_Drainage" / "02_Report" / "drainage_summary.json").read_text(encoding="utf-8"))
    assert drain_sum["wds_bridge"]["wds_total_population"] == 6000.0
    assert drain_sum["wds_bridge"]["wds_floating_population"] == 1000.0

    # Confirm both Module A and Module B deliverables were produced on disk
    assert (out_dir / "Module_A_WDS" / "04_Report" / "WDS_Technical_Report.docx").exists()
    assert (out_dir / "Module_A_WDS" / "04_Report" / "WDS_Hydraulic_Audit.xlsx").exists()
    assert (out_dir / "Module_A_WDS" / "04_Report" / "WDS_Technical_Report.md").exists()
    assert (out_dir / "Module_B_Drainage" / "02_Report" / "Drainage_Report.md").exists()
    assert (out_dir / "Module_B_Drainage" / "02_Report" / "Drainage_Audit.xlsx").exists()
    assert (out_dir / "Module_B_Drainage" / "01_SWMM_Model" / "Drainage_SWMM.inp").exists()


# ==============================================================================
# 7. GIS/OSM GeoJSON Discretization Wrapper & Tab 1 UI Discretization Controls
# ==============================================================================

def test_data_acquisition_discretize_geojson_street_network(tmp_path: Path) -> None:
    raw_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"link_id": "S_STUB"},
                "geometry": {"type": "LineString", "coordinates": [[500000.0, 4200000.0], [500005.0, 4200000.0]]},
            },
            {
                "type": "Feature",
                "properties": {"link_id": "S_MAIN"},
                "geometry": {"type": "LineString", "coordinates": [[500005.0, 4200000.0], [500605.0, 4200000.0]]},
            },
        ],
    }
    in_path = tmp_path / "raw_streets.geojson"
    out_path = tmp_path / "disc_streets.geojson"
    in_path.write_text(json.dumps(raw_fc), encoding="utf-8")

    # Sloped terrain sampler so elevation-break & length splitting both resolve exact DEM z
    sampler = lambda x, y: 120.0 - 0.01 * (x - 500000.0)
    res = data_acquisition.discretize_geojson_street_network(
        in_path,
        max_reach_length_m=200.0,
        max_elevation_step_m=15.0,
        min_reach_length_m=10.0,
        dem_sampler=sampler,
        protected_coords=[(500000.0, 4200000.0)],
        out_geojson_path=out_path,
    )
    audit = res["discretization_audit"]
    assert out_path.exists()
    assert audit["nodes_merged_micro"] == 1
    assert audit["links_split_count"] == 1
    assert len(res["geojson"]["features"]) == 4  # 605 m / 200 m -> ceil = 4 sub-reaches
    assert all(nd["elev"] <= 120.0 + 1e-6 and nd["elev"] >= 113.0 for nd in res["nodes"].values())


def test_streamlit_ui_discretization_controls_and_live_summary() -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Default state: discretization disabled with explicit template thresholds
    assert at.session_state["disc_enabled"] is False
    assert at.session_state["disc_l_max"] == 200.0
    assert at.session_state["disc_dz_max"] == 10.0
    assert at.session_state["disc_l_min"] == 10.0

    # Enable discretization in Tab 1 with L_max=100 m -> live drainage DAG (reaches 180/220/200 m) immediately discretizes!
    at.toggle(key="disc_enabled").set_value(True).run()
    assert not at.exception
    at.number_input(key="disc_l_max").set_value(100.0).run()
    assert not at.exception
    assert at.session_state["disc_enabled"] is True
    assert at.session_state["disc_l_max"] == 100.0

    # Confirm the live optimization metric displays discretized drainage nodes/reaches ("4 -> 8 nodes")
    metric_vals = [str(m.value) for m in at.metric]
    assert any("->" in v and "nodes" in v for v in metric_vals), f"Expected live discretized node metric, got {metric_vals}"


# ==============================================================================
# 8. Automatic Online Acquisition (Mocked APIs) & Tab 3 Candidate Tank Auto-Fill
# ==============================================================================

class _MockResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return self._payload


def _install_mock_online_apis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock Nominatim, Overpass, and OpenTopoData APIs deterministically for Messina, Italy (UTM 33N)."""
    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, **kwargs: Any) -> _MockResponse:
        if "nominatim.openstreetmap.org" in url:
            return _MockResponse([{
                "display_name": "Messina, Sicily, Italy",
                "boundingbox": ["38.1850", "38.1980", "15.5450", "15.5600"],
            }])
        if "api.opentopodata.org" in url:
            locs = str((params or {}).get("locations") or "").split("|")
            results = []
            for loc in locs:
                lat_s, lon_s = loc.split(",")
                lat_v, lon_v = float(lat_s), float(lon_s)
                # Smooth realistic terrain slope (92 m - 105 m) based on lat/lon
                elev_v = round(95.0 + (lat_v - 38.1900) * 800.0 + (lon_v - 15.5500) * 200.0, 2)
                results.append({"elevation": elev_v, "location": {"lat": lat_v, "lng": lon_v}})
            return _MockResponse({"results": results, "status": "OK"})
        raise AssertionError(f"Unexpected GET url in mock: {url}")

    def fake_post(url: str, **kwargs: Any) -> _MockResponse:
        if "overpass-api.de" in url:
            # ~550 m main avenue + ~200 m cross street inside Messina WGS84 bbox
            return _MockResponse({
                "elements": [
                    {"type": "node", "id": 1, "lat": 38.1900, "lon": 15.5500},
                    {"type": "node", "id": 2, "lat": 38.1900, "lon": 15.5562},
                    {"type": "node", "id": 3, "lat": 38.1920, "lon": 15.5562},
                    {"type": "way", "id": 101, "nodes": [1, 2], "tags": {"highway": "residential", "name": "Via Roma"}},
                    {"type": "way", "id": 102, "nodes": [2, 3], "tags": {"highway": "tertiary", "name": "Via Nord"}},
                ]
            })
        raise AssertionError(f"Unexpected POST url in mock: {url}")

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post)


def test_acquire_online_network_and_dem_mocked_and_offline_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_mock_online_apis(monkeypatch)

    out_dir = tmp_path / "online_messina"
    cache_dir = tmp_path / ".osm_cache"
    res = data_acquisition.acquire_online_network_and_dem(
        place_name="Messina, Italy",
        dem_dataset="copernicus_glo30",
        discretize=True,
        max_reach_length_m=200.0,
        max_elevation_step_m=10.0,
        min_reach_length_m=10.0,
        osm_cache_dir=cache_dir,
        out_dir=out_dir,
    )

    assert res["epsg"] == "EPSG:32633"
    assert res["utm_info"]["pyproj_verified"] is True
    assert res["provenance"]["crs"]["source"] == "WGS84_UTM_Formula"
    assert res["provenance"]["streets"]["source"] == "OpenStreetMap_Overpass"
    assert res["provenance"]["dem"]["source"] == "Copernicus_GLO30"
    # ~543 m Via Roma split into 3 reaches + ~222 m Via Nord split into 2 reaches = 5 reaches, 6 nodes
    assert res["discretization_audit"] is not None
    assert res["discretization_audit"]["final_link_count"] >= 4
    assert res["discretization_audit"]["final_node_count"] > res["discretization_audit"]["raw_node_count"]
    assert all(nid in res["elevations"] for nid in res["nodes"])
    assert Path(res["geojson_path"]).exists()
    assert Path(res["dem_csv_path"]).exists()
    assert Path(res["nodes_csv_path"]).exists()

    # Offline / Overpass rate-limit fallback message must clearly guide user to Manual GIS File Upload
    def fail_post(url: str, **kwargs: Any) -> Any:
        raise RuntimeError("HTTP 429 Too Many Requests")

    monkeypatch.setattr(data_acquisition.requests, "post", fail_post)
    with pytest.raises(RuntimeError, match="Manual GIS File Upload"):
        data_acquisition.acquire_online_network_and_dem(
            place_name="Messina, Italy",
            bypass_osm_cache=True,
            osm_cache_dir=cache_dir,
        )


def test_streamlit_ui_online_acquisition_switch_and_tab3_candidate_tank_autofill(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from streamlit.testing.v1 import AppTest

    _install_mock_online_apis(monkeypatch)
    monkeypatch.setattr(data_acquisition, "OSM_CACHE_DIR", tmp_path / ".osm_cache")

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # 1. Verify Automatic vs Manual radio switch exists in Tab 1
    radio_widget = at.radio(key="spatial_acq_mode")
    assert "Automatic Online Acquisition (OpenStreetMap + Open DEM)" in radio_widget.options
    assert "Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)" in radio_widget.options

    # 2. Run Automatic Online Acquisition button flow for "Messina, Italy"
    at.text_input(key="auto_place_name").set_value("Messina, Italy").run()
    at.button(key="btn_auto_acquire_online").click().run()
    assert not at.exception, f"Automatic acquisition raised exception: {at.exception}"

    assert at.session_state["proj_crs_epsg"] == "EPSG:32633"
    assert at.session_state["proj_municipality"] == "Messina, Italy"
    assert at.session_state["auto_acq_result"] is not None
    assert at.session_state["auto_acq_result"]["dem_source"] == "Copernicus_GLO30"
    assert at.session_state["auto_acq_result"]["node_count"] == 3
    assert at.session_state["data_provenance"]["streets"]["source"] == "OpenStreetMap_Overpass"
    assert at.session_state["data_provenance"]["dem"]["source"] == "Copernicus_GLO30"
    assert "discretization" not in at.session_state["data_provenance"]

    # Confirm switching to Manual Upload renders cleanly without errors
    at.radio(key="spatial_acq_mode").set_value("Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)").run()
    assert not at.exception

    # 3. Verify 1-Click Candidate Tank Site Auto-Fill in Tab 3 (plus manual override preservation)
    # Prepare a feasible single-zone terrain (users 90-100 m) + candidate hill point HILL_NORTH at z=128 m inside [123.5, 140.0] m
    streets_p = tmp_path / "flat_town.geojson"
    streets_p.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"link_id": "P1"}, "geometry": {"type": "LineString", "coordinates": [[500000.0, 4200000.0], [500200.0, 4200000.0]]}},
                {"type": "Feature", "properties": {"link_id": "P2"}, "geometry": {"type": "LineString", "coordinates": [[500200.0, 4200000.0], [500400.0, 4200000.0]]}},
            ],
        }),
        encoding="utf-8",
    )
    dem_p = tmp_path / "dem_with_hill.csv"
    dem_p.write_text(
        "id,x,y,z\n"
        "SW,499900.0,4199900.0,90.0\n"
        "SE,500500.0,4199900.0,100.0\n"
        "NW,499900.0,4200800.0,95.0\n"
        "NE,500500.0,4200800.0,100.0\n"
        "HILL_NORTH,500150.0,4200650.0,128.0\n",
        encoding="utf-8",
    )
    import pandas as pd

    at.session_state["gis_links_path"] = str(streets_p)
    at.session_state["gis_links_name"] = streets_p.name
    at.session_state["gis_dem_path"] = str(dem_p)
    at.session_state["gis_dem_name"] = dem_p.name
    at.session_state["data_provenance"] = {
        **dict(at.session_state["data_provenance"]),
        "dem": {"source": "Local_LiDAR_Survey_DEM", "file": dem_p.name},
    }
    at.session_state["gis_nodes_path"] = ""
    at.session_state["gis_alloc_method"] = "incident_pipe_length"
    at.session_state["gis_sources_df"] = pd.DataFrame([
        {"id": "R1", "x": 500000.0, "y": 4200000.0, "elev_m": float("nan"), "min_head_m": 130.0, "max_head_m": 131.0}
    ])
    at.session_state["gis_tank_x"] = 500000.0
    at.session_state["gis_tank_y"] = 4200000.0
    at.session_state["tab3_tank_x"] = 500000.0
    at.session_state["tab3_tank_y"] = 4200000.0
    at.session_state["tank_h_min"] = 0.5
    at.session_state["tank_h_max"] = 4.0
    at.session_state["siting_dhf_max"] = 5.0
    at.run()
    assert not at.exception

    # Dropdown 'Select Candidate Hill Node' must list HILL_NORTH and clicking 'Use Selected Candidate Site' must auto-fill X & Y
    hill_select = at.selectbox(key="tab3_candidate_hill_select")
    hill_opt = next((opt for opt in hill_select.options if "HILL_NORTH" in opt), None)
    assert hill_opt is not None, f"Expected HILL_NORTH in candidate hill options, got {hill_select.options}"
    hill_select.set_value(hill_opt).run()
    at.button(key="btn_use_selected_candidate_site").click().run()
    assert not at.exception

    assert at.session_state["gis_tank_x"] == pytest.approx(500150.0, abs=1e-2)
    assert at.session_state["gis_tank_y"] == pytest.approx(4200650.0, abs=1e-2)
    assert at.session_state["tab3_tank_x"] == pytest.approx(500150.0, abs=1e-2)
    assert at.session_state["tab3_tank_y"] == pytest.approx(4200650.0, abs=1e-2)
    assert at.session_state["tank_z_min"] == pytest.approx(128.0, abs=1e-2)

    # Confirm user can still type custom coordinates manually into Tab 3 Tank X / Y at any time
    at.number_input(key="tab3_tank_x").set_value(500222.5).run()
    assert not at.exception
    assert at.session_state["tab3_tank_x"] == pytest.approx(500222.5, abs=1e-2)
    assert at.session_state["gis_tank_x"] == pytest.approx(500222.5, abs=1e-2)


# ==============================================================================
# 9. Auto-Select Optimal Tank Site vs. Manual Coordinate Bounds Validation
# ==============================================================================

def test_auto_select_tank_site_and_manual_zero_coordinate_rejection(tmp_path: Path) -> None:
    import pandas as pd
    from streamlit.testing.v1 import AppTest

    streets_p = tmp_path / "auto_site_town.geojson"
    streets_p.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"link_id": "P1"}, "geometry": {"type": "LineString", "coordinates": [[500000.0, 4200000.0], [500200.0, 4200000.0]]}},
                {"type": "Feature", "properties": {"link_id": "P2"}, "geometry": {"type": "LineString", "coordinates": [[500200.0, 4200000.0], [500400.0, 4200000.0]]}},
            ],
        }),
        encoding="utf-8",
    )
    dem_p = tmp_path / "dem_candidates.csv"
    dem_p.write_text(
        "id,x,y,z\n"
        "SW,499900.0,4199900.0,90.0\n"
        "SE,500500.0,4199900.0,100.0\n"
        "NW,499900.0,4200800.0,95.0\n"
        "NE,500500.0,4200800.0,100.0\n"
        "HILL_EDGE,500100.0,4200600.0,124.5\n"
        "HILL_BEST,500150.0,4200650.0,131.5\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception
    assert at.session_state["auto_select_tank_site"] is True

    # 1. Even starting from placeholder (0.00, 0.00), Auto-Select rescues and populates valid non-zero (X, Y) & DEM z_min!
    at.session_state["gis_links_path"] = str(streets_p)
    at.session_state["gis_links_name"] = streets_p.name
    at.session_state["gis_dem_path"] = str(dem_p)
    at.session_state["gis_dem_name"] = dem_p.name
    at.session_state["data_provenance"] = {
        **dict(at.session_state["data_provenance"]),
        "dem": {"source": "Local_LiDAR_Survey_DEM", "file": dem_p.name},
    }
    at.session_state["gis_nodes_path"] = ""
    at.session_state["gis_alloc_method"] = "incident_pipe_length"
    at.session_state["gis_sources_df"] = pd.DataFrame([
        {"id": "R1", "x": 500000.0, "y": 4200000.0, "elev_m": float("nan"), "min_head_m": 133.0, "max_head_m": 134.0}
    ])
    at.session_state["gis_tank_x"] = 0.0
    at.session_state["gis_tank_y"] = 0.0
    at.session_state["tab3_tank_x"] = 0.0
    at.session_state["tab3_tank_y"] = 0.0
    at.session_state["tank_h_min"] = 0.5
    at.session_state["tank_h_max"] = 4.0
    at.session_state["siting_dhf_max"] = 5.0
    at.run()
    assert not at.exception

    # Window is [123.5, 140.0] m -> midpoint 131.75 m -> HILL_BEST (131.5 m) is the highest-scoring optimal site!
    assert at.session_state["gis_tank_x"] == pytest.approx(500150.0, abs=1e-2)
    assert at.session_state["gis_tank_y"] == pytest.approx(4200650.0, abs=1e-2)
    assert at.session_state["tab3_tank_x"] == pytest.approx(500150.0, abs=1e-2)
    assert at.session_state["tab3_tank_y"] == pytest.approx(4200650.0, abs=1e-2)
    assert at.session_state["tank_z_min"] == pytest.approx(131.5, abs=1e-2)
    assert at.session_state["data_provenance"]["tank_site"]["source"] == "Auto_Siting_Advisor_DEM"
    assert at.session_state["data_provenance"]["tank_site"]["node_id"] == "HILL_BEST"
    assert any("Auto_Siting_Advisor_DEM" in str(s.value) and "HILL_BEST" in str(s.value) for s in at.success)

    # 2. Uncheck auto-select -> manual mode unlocks inputs & rejects placeholder (0.00, 0.00) with clear error + halts run
    at.checkbox(key="auto_select_tank_site").set_value(False).run()
    assert not at.exception
    assert at.session_state["auto_select_tank_site"] is False

    at.number_input(key="tab3_tank_x").set_value(0.0).run()
    at.number_input(key="tab3_tank_y").set_value(0.0).run()
    assert not at.exception
    assert any("0.00" in str(e.value) and "manual tank" in str(e.value).lower() for e in at.error)

    # Clicking execute in Tab 5 must halt cleanly with clear guidance message rather than running EPANET
    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception
    assert at.session_state["last_run_error"] is not None
    assert "0.00" in at.session_state["last_run_error"]

    # Out-of-UTM-bbox manual coordinates must also be rejected with exact bounds guidance
    at.number_input(key="tab3_tank_x").set_value(999999.0).run()
    at.number_input(key="tab3_tank_y").set_value(4200500.0).run()
    assert not at.exception
    assert any("outside the projected utm network/dem bounding box" in str(e.value).lower() for e in at.error)

    # 3. Steep terrain multi-zone fallback selects highest-elevation Zone-1 perimeter node automatically
    steep_dem = tmp_path / "dem_steep.csv"
    steep_dem.write_text(
        "id,x,y,z\n"
        "VALLEY_SW,499900.0,4199900.0,30.0\n"
        "VALLEY_SE,500500.0,4199900.0,35.0\n"
        "RIDGE_NW,499900.0,4200800.0,155.0\n"
        "RIDGE_NE,500500.0,4200800.0,140.0\n",
        encoding="utf-8",
    )
    at.session_state["gis_dem_path"] = str(steep_dem)
    at.session_state["gis_dem_name"] = steep_dem.name
    at.checkbox(key="auto_select_tank_site").set_value(True).run()
    assert not at.exception
    assert at.session_state["gis_tank_x"] == pytest.approx(499900.0, abs=1e-2)
    assert at.session_state["gis_tank_y"] == pytest.approx(4200800.0, abs=1e-2)
    assert at.session_state["tank_z_min"] == pytest.approx(155.0, abs=1e-2)
    assert at.session_state["data_provenance"]["tank_site"]["source"] == "Auto_Siting_Advisor_DEM"
    assert at.session_state["data_provenance"]["tank_site"]["selection_basis"] == "steep_terrain_zone1_perimeter_high_point"


# ==============================================================================
# 10. Multi-Mirror Overpass Failover, Urban-Core Clipping, Open-Meteo DEM Failover,
#     Municipality Fallback, Built-in Demo Town & Tab 1 Auto-Tank Sync
# ==============================================================================

def test_overpass_mirror_failover_urban_core_clipping_and_dem_failover(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    seen_post_urls = []
    seen_headers = []
    seen_timeouts = []

    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None, timeout: int = 60, **kwargs: Any) -> _MockResponse:
        if "nominatim.openstreetmap.org" in url:
            # Large ~16 km x 16 km rural municipality polygon (> 4 km -> must clip to 2.5 km x 2.5 km around center!)
            return _MockResponse([{
                "display_name": "Large Regional Town, Italy",
                "lat": "38.0500",
                "lon": "13.3000",
                "boundingbox": ["37.9800", "38.1200", "13.2100", "13.3900"],
            }])
        if "api.opentopodata.org" in url:
            # Force Tier-1 OpenTopoData outage so Tier-2 Open-Meteo Elevation API failover activates
            raise RuntimeError("OpenTopoData 503 Service Unavailable")
        if "api.open-meteo.com/v1/elevation" in url:
            lats = [float(x) for x in str((params or {}).get("latitude") or "").split(",")]
            lons = [float(x) for x in str((params or {}).get("longitude") or "").split(",")]
            elevs = [round(110.0 + (la - 38.05) * 600.0 + (lo - 13.30) * 150.0, 2) for la, lo in zip(lats, lons)]
            return _MockResponse({"elevation": elevs})
        raise AssertionError(f"Unexpected GET url: {url}")

    def fake_post(url: str, headers: Optional[Dict[str, str]] = None, timeout: Any = 25, **kwargs: Any) -> _MockResponse:
        seen_post_urls.append(url)
        seen_headers.append((headers or {}).get("User-Agent", ""))
        seen_timeouts.append(timeout)
        if any(m in url for m in ("overpass-api.de", "overpass.private.coffee", "overpass.kumi.systems")):
            raise TimeoutError(f"HTTPSConnectionPool(host='{url}'): Read timed out.")
        if "maps.mail.ru" in url:
            return _MockResponse({
                "elements": [
                    {"type": "node", "id": 10, "lat": 38.0490, "lon": 13.2980},
                    {"type": "node", "id": 11, "lat": 38.0490, "lon": 13.3025},
                    {"type": "node", "id": 12, "lat": 38.0510, "lon": 13.3025},
                    {"type": "way", "id": 201, "nodes": [10, 11], "tags": {"highway": "residential"}},
                    {"type": "way", "id": 202, "nodes": [11, 12], "tags": {"highway": "tertiary"}},
                ]
            })
        raise AssertionError(f"Unexpected POST url: {url}")

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post)

    res = data_acquisition.acquire_online_network_and_dem(
        place_name="Large Regional Town, Italy",
        dem_dataset="copernicus_glo30",
        urban_core_km=2.5,
        osm_cache_dir=tmp_path / ".osm_cache",
        out_dir=tmp_path / "failover_town",
    )

    # 1. Primary + intermediate global mirrors timed out -> seamlessly failed over to 4th global mirror (no CH-only osm.ch)
    assert "https://overpass.osm.ch/api/interpreter" not in data_acquisition.OVERPASS_MIRRORS
    assert seen_post_urls == [
        "https://overpass-api.de/api/interpreter",
        "https://overpass.private.coffee/api/interpreter",
        "https://overpass.kumi.systems/api/interpreter",
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    ]
    assert all("UrbanWaterCycleStudio/2.0" in ua for ua in seen_headers)
    assert all(isinstance(t, tuple) and t[0] <= 10.0 and t[1] <= 25.0 for t in seen_timeouts)
    assert res["provenance"]["streets"]["api_endpoint"] == "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
    assert len(res["provenance"]["streets"]["mirror_failover_errors"]) == 3

    # 2. Large administrative polygon (> 4 km) automatically clipped to ~2.5 km x 2.5 km urban core
    assert res["bbox_clipping"]["clipped"] is True
    assert res["bbox_clipping"]["clipped_core_km"] == 2.5
    assert max(res["bbox_clipping"]["final_span_km"]) <= 2.6

    # 3. OpenTopoData failure seamlessly failed over to Open-Meteo Elevation API with exact provenance
    assert res["provenance"]["dem"]["source"] == "OpenMeteo_Elevation_API"
    assert res["provenance"]["dem"]["api_endpoint"] == "https://api.open-meteo.com/v1/elevation"
    assert all(nid in res["elevations"] for nid in res["nodes"])


def test_streamlit_municipality_fallback_demo_town_and_tab1_auto_tank_sync(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from streamlit.testing.v1 import AppTest

    # Offline benchmark preset works cleanly with zero network
    bench = data_acquisition.load_builtin_benchmark_town(out_dir=tmp_path / "direct_bench")
    assert bench["epsg"] == "EPSG:32633"
    assert bench["provenance"]["streets"]["source"] == "BuiltIn_Benchmark_Town"
    assert Path(bench["geojson_path"]).exists()
    assert Path(bench["dem_csv_path"]).exists()
    assert Path(bench["nodes_csv_path"]).exists()

    # Install mock where Overpass primary times out and secondary mirror succeeds
    monkeypatch.setattr(data_acquisition, "OSM_CACHE_DIR", tmp_path / ".osm_cache")
    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, **kwargs: Any) -> _MockResponse:
        if "nominatim.openstreetmap.org" in url:
            assert "Messina" in str((params or {}).get("q") or "")
            return _MockResponse([{
                "display_name": "Messina, Sicily, Italy",
                "lat": "38.1910",
                "lon": "15.5530",
                "boundingbox": ["38.1850", "38.1980", "15.5450", "15.5600"],
            }])
        if "api.opentopodata.org" in url:
            locs = str((params or {}).get("locations") or "").split("|")
            return _MockResponse({
                "results": [{"elevation": 98.0 + i * 2.0} for i in range(len(locs))],
                "status": "OK",
            })
        raise AssertionError(f"Unexpected GET: {url}")

    def fake_post(url: str, **kwargs: Any) -> _MockResponse:
        if "overpass-api.de" in url:
            raise TimeoutError("Read timed out")
        if "overpass.kumi.systems" in url:
            return _MockResponse({
                "elements": [
                    {"type": "node", "id": 1, "lat": 38.1900, "lon": 15.5500},
                    {"type": "node", "id": 2, "lat": 38.1900, "lon": 15.5550},
                    {"type": "node", "id": 3, "lat": 38.1920, "lon": 15.5550},
                    {"type": "way", "id": 101, "nodes": [1, 2], "tags": {"highway": "residential"}},
                    {"type": "way", "id": 102, "nodes": [2, 3], "tags": {"highway": "tertiary"}},
                ]
            })
        raise AssertionError(f"Unexpected POST: {url}")

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post)

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # 1. At startup (auto-select checked, no spatial layers loaded), placeholder Tab 1 gis_tank_x/y are hidden
    assert at.session_state["tab1_auto_select_tank_site"] is True
    assert at.session_state["auto_select_tank_site"] is True
    num_keys_initial = [w.key for w in at.number_input]
    assert "gis_tank_x" not in num_keys_initial
    assert "gis_tank_y" not in num_keys_initial

    # 2. Leave Study Area Place Name BLANK and set Municipality field -> clicking Fetch automatically falls back to Municipality!
    at.text_input(key="proj_municipality").set_value("Messina, Italy").run()
    assert at.session_state["auto_place_name"] == ""
    at.button(key="btn_auto_acquire_online").click().run()
    assert not at.exception, f"Fetch with Municipality fallback failed: {at.exception}"

    assert at.session_state["auto_place_name"] == "Messina, Italy"
    assert at.session_state["proj_crs_epsg"] == "EPSG:32633"
    assert at.session_state["data_provenance"]["streets"]["api_endpoint"] == "https://overpass.kumi.systems/api/interpreter"
    # Tab 1 Tank Easting X & Northing Y auto-populated immediately (no longer 500000 / 4200000 placeholder!)
    assert at.session_state["gis_tank_x"] > 540000.0
    assert at.session_state["gis_tank_y"] > 4220000.0
    assert at.session_state["gis_tank_x"] == pytest.approx(at.session_state["tab3_tank_x"], abs=1e-2)
    assert at.session_state["data_provenance"]["tank_site"]["source"] == "Auto_Siting_Advisor_DEM"

    # 3. Click 'Load Built-in Demo Town (No Internet Required)' -> instant offline dataset + Tab 1 Tank X/Y populated
    at.button(key="btn_load_builtin_demo").click().run()
    assert not at.exception, f"Demo town load raised exception: {at.exception}"
    assert at.session_state["proj_municipality"] == "Hillside Benchmark Town"
    assert at.session_state["data_provenance"]["streets"]["source"] == "BuiltIn_Benchmark_Town"
    assert at.session_state["gis_tank_x"] == pytest.approx(500220.0, abs=1e-2)
    assert at.session_state["gis_tank_y"] == pytest.approx(4200780.0, abs=1e-2)
    assert at.session_state["tank_z_min"] == pytest.approx(136.0, abs=1e-2)

    # 4. Unchecking Tab 1 auto-select checkbox syncs with Tab 3 and unlocks Tab 1 manual coordinates
    at.checkbox(key="tab1_auto_select_tank_site").set_value(False).run()
    assert not at.exception
    assert at.session_state["auto_select_tank_site"] is False
    at.number_input(key="gis_tank_x").set_value(500250.0).run()
    assert at.session_state["gis_tank_x"] == pytest.approx(500250.0, abs=1e-2)
    assert at.session_state["tab3_tank_x"] == pytest.approx(500250.0, abs=1e-2)


# ==============================================================================
# 11. 5-Stage Readiness Strip, Click-to-Pick Map Handler & Longitudinal Profiles
# ==============================================================================

def test_map_click_selection_handler_updates_tank_spring_and_outfall(tmp_path: Path) -> None:
    import pandas as pd

    bench = data_acquisition.load_builtin_benchmark_town(out_dir=tmp_path / "pick_bench")
    base_state: Dict[str, Any] = {
        "proj_crs_epsg": "EPSG:32633",
        "tank_h_min": 0.5,
        "tank_h_max": 4.0,
        "tank_z_min": 100.0,
        "tank_h_min_head": 103.3,
        "tank_h_max_head": 104.0,
        "gis_sources_df": pd.DataFrame([{"id": "R1", "x": 500000.0, "y": 4200000.0, "elev_m": 100.0, "min_head_m": 103.3, "max_head_m": 104.0}]),
        "drain_nodes_df": pd.DataFrame([
            {"id": "MH1", "type": "manhole", "ground_elev_m": 110.0, "area_ha": 1.5, "cn": 85.0, "phi": 0.65, "population": 300.0, "sanitary_base_lps": 0.0},
            {"id": "OUT1", "type": "outfall", "ground_elev_m": 90.0, "area_ha": 0.0, "cn": float("nan"), "phi": float("nan"), "population": 0.0, "sanitary_base_lps": 0.0},
        ]),
        "data_provenance": {},
        "last_map_click_sig": "",
    }

    # 1. Pick Head Tank (T1) on RIDGE_NORTH (500220.0, 4200780.0) -> samples DEM z=136.0 m
    evt_tank = {"selection": {"points": [{"x": 500220.0, "y": 4200780.0, "customdata": ["RIDGE_NORTH", 500220.0, 4200780.0, 136.0, "dem_point"]}]}}
    upd_t = data_acquisition.resolve_map_click_pick(evt_tank, "Set Head Tank (T1)", base_state, dem_path_str=bench["dem_csv_path"])
    assert upd_t is not None
    assert upd_t["gis_tank_x"] == pytest.approx(500220.0, abs=1e-2)
    assert upd_t["gis_tank_y"] == pytest.approx(4200780.0, abs=1e-2)
    assert upd_t["tab3_tank_x"] == pytest.approx(500220.0, abs=1e-2)
    assert upd_t["tank_z_min"] == pytest.approx(136.0, abs=1e-2)
    assert upd_t["auto_select_tank_site"] is False
    assert upd_t["data_provenance"]["tank_site"]["source"] == "Interactive_Map_Pick_DEM"

    # 2. Pick Spring / Water Source on J1 (500000.0, 4200600.0) -> samples DEM z=114.0 m
    evt_src = {"selection": {"points": [{"x": 500000.0, "y": 4200600.0, "customdata": ["J1", 500000.0, 4200600.0, 114.0, "junction"]}]}}
    upd_s = data_acquisition.resolve_map_click_pick(evt_src, "Set Spring / Water Source", base_state, dem_path_str=bench["dem_csv_path"])
    assert upd_s is not None
    assert float(upd_s["gis_sources_df"].iloc[0]["x"]) == pytest.approx(500000.0, abs=1e-2)
    assert float(upd_s["gis_sources_df"].iloc[0]["y"]) == pytest.approx(4200600.0, abs=1e-2)
    assert float(upd_s["gis_sources_df"].iloc[0]["elev_m"]) == pytest.approx(114.0, abs=1e-2)
    assert upd_s["data_provenance"]["source_site"]["source"] == "Interactive_Map_Pick_DEM"

    # 3. Pick Drainage Outfall on J8 (500330.0, 4200140.0) -> samples DEM z=74.0 m & updates outfall row
    evt_out = {"selection": {"points": [{"x": 500330.0, "y": 4200140.0, "customdata": ["J8", 500330.0, 4200140.0, 74.0, "junction"]}]}}
    upd_o = data_acquisition.resolve_map_click_pick(evt_out, "Set Drainage Outfall", base_state, dem_path_str=bench["dem_csv_path"])
    assert upd_o is not None
    assert upd_o["drain_outfall_x"] == pytest.approx(500330.0, abs=1e-2)
    assert upd_o["drain_outfall_y"] == pytest.approx(4200140.0, abs=1e-2)
    assert upd_o["drain_outfall_elev"] == pytest.approx(74.0, abs=1e-2)
    out_row = upd_o["drain_nodes_df"].loc[upd_o["drain_nodes_df"]["type"] == "outfall"].iloc[0]
    assert float(out_row["ground_elev_m"]) == pytest.approx(74.0, abs=1e-2)
    assert upd_o["data_provenance"]["drainage_outfall"]["source"] == "Interactive_Map_Pick_DEM"


def test_readiness_strip_transitions_and_longitudinal_profiles_end_to_end(tmp_path: Path) -> None:
    from docx import Document
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # 1. Startup (no GIS loaded yet): Stage 1 & Stage 5 must be amber (ACTION NEEDED)
    stages_init = at.session_state["global_readiness_stages"]
    assert len(stages_init) == 5
    assert stages_init[0]["ready"] is False and stages_init[0]["status"] == "ACTION NEEDED"
    assert stages_init[4]["ready"] is False and stages_init[4]["status"] == "ACTION NEEDED"

    # 2. Load Built-in Demo Town -> all 5 stages transition cleanly to green (READY)!
    at.button(key="btn_load_builtin_demo").click().run()
    assert not at.exception
    stages_ready = at.session_state["global_readiness_stages"]
    assert all(s["ready"] is True and s["status"] == "READY" for s in stages_ready), f"Expected all READY, got {stages_ready}"

    # 3. Uncheck auto-tank & enter placeholder (0, 0) -> Stage 3 & Stage 5 drop back to ACTION NEEDED
    at.checkbox(key="tab1_auto_select_tank_site").set_value(False).run()
    at.number_input(key="gis_tank_x").set_value(0.0).run()
    at.number_input(key="gis_tank_y").set_value(0.0).run()
    stages_bad_tk = at.session_state["global_readiness_stages"]
    assert stages_bad_tk[2]["ready"] is False and stages_bad_tk[2]["status"] == "ACTION NEEDED"
    assert stages_bad_tk[4]["ready"] is False and stages_bad_tk[4]["status"] == "ACTION NEEDED"

    # 4. Restore auto-tank & execute full Mode 1 pipeline -> verify longitudinal HGL & trunk sewer profiles + PNG/DOCX exports!
    at.checkbox(key="tab1_auto_select_tank_site").set_value(True).run()
    out_dir = tmp_path / "profiles_full_run"
    at.session_state["output_dir_str"] = str(out_dir)
    at.run()
    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception, f"Full demo run raised exception: {at.exception}"

    # Check Module A longitudinal WDS HGL profile arrays, PNG figure, and DOCX embedding
    wds_qa = json.loads((out_dir / "Module_A_WDS" / "04_Report" / "qa_qc_summary.json").read_text(encoding="utf-8"))
    hgl_prof = wds_qa["wds_hgl_profile"]
    assert len(hgl_prof["stations"]) >= 3
    dists_a = [s["distance_m"] for s in hgl_prof["stations"]]
    assert dists_a == sorted(dists_a) and dists_a[-1] > 0.0
    for st_a in hgl_prof["stations"]:
        assert st_a["service_max_hgl_m"] > st_a["service_min_hgl_m"] > st_a["ground_elev_m"]
        assert st_a["peak_hgl_m"] > st_a["ground_elev_m"]
    assert len(hgl_prof["prv_steps"]) >= 1
    assert hgl_prof["prv_steps"][0]["head_drop_m"] > 0.0
    wds_hgl_png = out_dir / "Module_A_WDS" / "03_Figures" / "05_wds_longitudinal_hgl_profile.png"
    assert wds_hgl_png.exists() and wds_hgl_png.stat().st_size > 10_000
    doc = Document(out_dir / "Module_A_WDS" / "04_Report" / "WDS_Technical_Report.docx")
    assert len(doc.inline_shapes) >= 5  # Includes Figure 5 longitudinal HGL profile!

    # Check Module B longitudinal trunk sewer profile arrays & PNG export
    drain_sum = json.loads((out_dir / "Module_B_Drainage" / "02_Report" / "drainage_summary.json").read_text(encoding="utf-8"))
    trunk_prof = drain_sum["trunk_sewer_profile"]
    assert len(trunk_prof["stations"]) >= 2
    dists_b = [s["distance_m"] for s in trunk_prof["stations"]]
    assert dists_b == sorted(dists_b) and dists_b[-1] > 0.0
    for st_b in trunk_prof["stations"]:
        assert st_b["ground_elev_m"] > st_b["crown_elev_m"] > st_b["invert_elev_m"]
        assert st_b["swmm_hgl_m"] >= st_b["invert_elev_m"] - 1e-3
    trunk_png = out_dir / "Module_B_Drainage" / "02_Report" / "01_trunk_sewer_longitudinal_profile.png"
    assert trunk_png.exists() and trunk_png.stat().st_size > 10_000


# ==============================================================================
# 13. Stage 1 Critical Facilities, 3-Point Median DEM Spike Filter & Halo Clip
# ==============================================================================

def test_stage1_critical_facilities_spike_smoothing_and_halo_boundary_clipping(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # 1. 3-point along-reach median spike filter: preserves monotonic slopes & suppresses isolated >5 m spikes
    nodes_slope = {
        "N1": {"x": 0.0, "y": 0.0, "elev": 100.0},
        "N2": {"x": 100.0, "y": 0.0, "elev": 108.0},
        "N3": {"x": 200.0, "y": 0.0, "elev": 116.0},
        "N4": {"x": 300.0, "y": 0.0, "elev": 124.0},
    }
    links_slope = [
        {"id": "L1", "from_node": "N1", "to_node": "N2"},
        {"id": "L2", "from_node": "N2", "to_node": "N3"},
        {"id": "L3", "from_node": "N3", "to_node": "N4"},
    ]
    sm_slope, audit_slope = data_acquisition.apply_along_reach_median_spike_filter(
        nodes_slope, links_slope, spike_threshold_m=5.0
    )
    assert audit_slope["spikes_smoothed_count"] == 0
    assert [sm_slope[k]["elev"] for k in ("N1", "N2", "N3", "N4")] == [100.0, 108.0, 116.0, 124.0]

    # Inject a +14 m single-pixel canopy/building spike at N2 (100 -> 114 -> 102 -> 104)
    nodes_spike = {
        "N1": {"x": 0.0, "y": 0.0, "elev": 100.0},
        "N2": {"x": 100.0, "y": 0.0, "elev": 114.0},
        "N3": {"x": 200.0, "y": 0.0, "elev": 102.0},
        "N4": {"x": 300.0, "y": 0.0, "elev": 104.0},
    }
    sm_spike, audit_spike = data_acquisition.apply_along_reach_median_spike_filter(
        nodes_spike, links_slope, spike_threshold_m=5.0
    )
    assert audit_spike["spikes_smoothed_count"] == 1
    assert sm_spike["N2"]["elev"] == pytest.approx(102.0, abs=1e-3)
    assert audit_spike["raw_elev_max_m"] == 114.0
    assert audit_spike["smoothed_elev_max_m"] == 104.0

    # 2. Online acquisition with 250 m halo ring + OSM hospital/fire_station critical facility extraction
    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, **kwargs: Any) -> _MockResponse:
        if "nominatim.openstreetmap.org" in url:
            return _MockResponse([{
                "display_name": "Halo Test Town, Italy",
                "lat": "38.1910",
                "lon": "15.5530",
                "boundingbox": ["38.1890", "38.1930", "15.5490", "15.5570"],
            }])
        if "api.opentopodata.org" in url:
            locs = str((params or {}).get("locations") or "").split("|")
            results = []
            for loc in locs:
                la, lo = [float(v) for v in loc.split(",")]
                results.append({"elevation": round(100.0 + (la - 38.190) * 500.0, 2), "location": {"lat": la, "lng": lo}})
            return _MockResponse({"results": results, "status": "OK"})
        raise AssertionError(f"Unexpected GET: {url}")

    def fake_post(url: str, **kwargs: Any) -> _MockResponse:
        # Core streets (1-2-3) + external halo loop (2 -> 10 -> 11 -> 3) outside east bbox 15.5570 + Hospital & Fire Station
        return _MockResponse({
            "elements": [
                {"type": "node", "id": 1, "lat": 38.1905, "lon": 15.5510},
                {"type": "node", "id": 2, "lat": 38.1905, "lon": 15.5565},
                {"type": "node", "id": 3, "lat": 38.1920, "lon": 15.5565},
                {"type": "node", "id": 10, "lat": 38.1905, "lon": 15.5585},  # outside core bbox (> 15.5570)
                {"type": "node", "id": 11, "lat": 38.1920, "lon": 15.5585},  # outside core bbox (> 15.5570)
                {"type": "way", "id": 101, "nodes": [1, 2], "tags": {"highway": "residential"}},
                {"type": "way", "id": 102, "nodes": [2, 3], "tags": {"highway": "tertiary"}},
                {"type": "way", "id": 103, "nodes": [2, 10, 11, 3], "tags": {"highway": "residential"}},
                {"type": "node", "id": 501, "lat": 38.1906, "lon": 15.5512, "tags": {"amenity": "hospital", "name": "Ospedale Civico"}},
                {"type": "way", "id": 502, "center": {"lat": 38.1919, "lon": 15.5564}, "tags": {"amenity": "fire_station", "name": "Vigili del Fuoco"}},
            ]
        })

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post)

    res = data_acquisition.acquire_online_network_and_dem(
        place_name="Halo Test Town, Italy",
        dem_dataset="copernicus_glo30",
        discretize=False,
        halo_buffer_m=250.0,
        apply_spike_filter=True,
        osm_cache_dir=tmp_path / ".osm_cache",
        out_dir=tmp_path / "halo_acq",
    )
    assert res["provenance"]["critical_facilities"]["source"] == "OSM_Overpass_Amenity_GIS"
    assert len(res["critical_facilities"]) == 2
    assert {f["amenity_type"] for f in res["critical_facilities"]} == {"hospital", "fire_station"}
    assert len(res["critical_node_ids"]) >= 1
    assert res["boundary_clipped_node_count"] >= 2
    assert len(res["external_loop_connected_nodes"]) >= 2

    # 3. Manual Critical Facilities CSV upload snapping + zero-assumption empty case
    csv_bytes = (
        "name,facility_type,x_utm,y_utm\n"
        f"Municipal Clinic,clinic,{res['highest_node']['x']},{res['highest_node']['y']}\n"
    ).encode("utf-8")
    parsed_cf = data_acquisition.parse_critical_facilities_file(
        "critical_facilities.csv", csv_bytes, target_epsg=res["epsg"], nodes_utm=res["nodes"]
    )
    assert parsed_cf["provenance"]["source"] == "User_Uploaded_Critical_Facilities"
    assert len(parsed_cf["critical_facilities"]) == 1
    assert parsed_cf["critical_facilities"][0]["node_id"] == res["highest_node"]["id"]
    assert parsed_cf["critical_facilities"][0]["distance_m"] == pytest.approx(0.0, abs=0.05)

    empty_facs, empty_ids, empty_prov = data_acquisition.snap_critical_facilities_to_nodes([], res["nodes"])
    assert empty_facs == [] and empty_ids == []
    assert empty_prov["source"] == "No_Critical_Facilities_In_Study_Area"


# ==============================================================================
# 14. Customizable Regulatory Standards Library, Provenance Diff & Tab 1 Citations
# ==============================================================================

def test_regulatory_standards_manager_crud_provenance_and_tab1_citation_dedup(tmp_path: Path) -> None:
    from streamlit.testing.v1 import AppTest

    # 1. Pure CRUD + read-only built-in protection on isolated JSON file
    std_file = tmp_path / "custom_standards.json"
    lib0 = data_acquisition.load_regulatory_standards(std_file)
    assert data_acquisition.PRESET_MANUAL_SPEC in lib0
    assert data_acquisition.PRESET_ITALY_NATIONAL in lib0
    assert data_acquisition.PRESET_SICILY_COASTAL in lib0
    assert data_acquisition.PRESET_EU_EN805 in lib0
    assert data_acquisition.PRESET_DRAINAGE_UNIFIED in lib0

    # Built-in read-only templates cannot be overwritten or deleted
    with pytest.raises(ValueError, match="read-only"):
        data_acquisition.save_custom_regulatory_standard(
            data_acquisition.PRESET_ITALY_NATIONAL,
            {"p_min_m": 15.0, "p_max_m": 60.0, "v_min_mps": 0.3, "v_max_mps": 2.0, "p_min_emerg_m": 5.0, "p_min_crit_m": 12.0, "n_minus_1_demand_basis": "Q_g_max"},
            standards_path=std_file,
        )
    with pytest.raises(ValueError, match="read-only"):
        data_acquisition.delete_custom_regulatory_standard(data_acquisition.PRESET_SICILY_COASTAL, standards_path=std_file)

    # Save, reload, provenance-check (exact vs modified), and delete custom standard
    saved = data_acquisition.save_custom_regulatory_standard(
        "Messina Test Custom Code",
        {
            "p_min_m": 18.0, "p_max_m": 55.0, "v_min_mps": 0.35, "v_max_mps": 2.1,
            "p_min_emerg_m": 6.0, "p_min_crit_m": 14.0, "n_minus_1_demand_basis": "Q_g_max",
            "citation_rationale": "Custom Messina Concession Technical Annex 2026.",
        },
        standards_path=std_file,
    )
    lib1 = data_acquisition.load_regulatory_standards(std_file)
    assert saved["name"] in lib1 and lib1[saved["name"]]["read_only"] is False

    lbl_exact, det_exact = data_acquisition.compute_regulatory_provenance_label(
        saved["name"],
        {"p_min_m": 18.0, "p_max_m": 55.0, "v_min_mps": 0.35, "v_max_mps": 2.1, "p_min_emerg_m": 6.0, "p_min_crit_m": 14.0, "n_minus_1_demand_basis": "Q_g_max"},
        lib1,
    )
    assert lbl_exact == "Messina Test Custom Code" and det_exact["modified"] is False

    lbl_mod, det_mod = data_acquisition.compute_regulatory_provenance_label(
        saved["name"],
        {"p_min_m": 18.0, "p_max_m": 62.0, "v_min_mps": 0.35, "v_max_mps": 2.1, "p_min_emerg_m": 6.0, "p_min_crit_m": 14.0, "n_minus_1_demand_basis": "Q_g_max"},
        lib1,
    )
    assert lbl_mod == "Custom / Modified from Messina Test Custom Code"
    assert "p_max_m" in det_mod["modified_parameters"]

    assert data_acquisition.delete_custom_regulatory_standard("Messina Test Custom Code", standards_path=std_file) is True
    assert "Messina Test Custom Code" not in data_acquisition.load_regulatory_standards(std_file)

    # 2. Tab 1 citation preset insertion without duplicates + Tab 5 standard load & live edit provenance in Streamlit AppTest
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    at.session_state["proj_assumptions"] = "Custom client note: preserve historic fountain pressure."
    at.run()
    # Select 3 standards simultaneously (Sicily Regional + Italian National + Urban Drainage) and insert
    at.multiselect(key="tab1_citation_presets_multiselect").set_value([
        data_acquisition.PRESET_SICILY_COASTAL,
        data_acquisition.PRESET_ITALY_NATIONAL,
        data_acquisition.PRESET_DRAINAGE_UNIFIED,
    ]).run()
    at.button(key="btn_insert_preset_citations").click().run()
    first_assump = at.session_state["proj_assumptions"]
    assert "Custom client note: preserve historic fountain pressure." in first_assump
    assert "PRGA Sicilia" in first_assump
    assert "DPCM 04/03/1996" in first_assump
    assert "D.Lgs. 152/2006" in first_assump
    # Second click must produce ZERO duplicate lines
    at.button(key="btn_insert_preset_citations").click().run()
    assert at.session_state["proj_assumptions"] == first_assump

    # Load Sicily Regional standard in Tab 5 -> populates P_max=50, P_min_crit=15, keeps inputs unlocked
    at.selectbox(key="reg_standard_select").set_value(data_acquisition.PRESET_SICILY_COASTAL).run()
    at.button(key="btn_apply_reg_standard").click().run()
    assert not at.exception
    assert at.session_state["crit_p_max"] == 50.0
    assert at.session_state["n1_p_min_crit"] == 15.0
    assert at.session_state["criteria_manual_unlocked"] is True
    assert at.session_state["n1_enabled"] is True

    # Edit P_max -> provenance must dynamically transition to "Custom / Modified from Sicily Regional..."
    at.number_input(key="crit_p_max").set_value(58.0).run()
    assert not at.exception
    assert any("Custom / Modified from" in str(c.value) and "Sicily Regional" in str(c.value) for c in at.caption)


# ==============================================================================
# 15. One-Click "Lock as Baseline" Snapshot & Scenario Delta Comparison (Tab 6)
# ==============================================================================

def test_streamlit_baseline_snapshot_lock_n1_audit_and_delta_comparison(tmp_path: Path) -> None:
    import openpyxl
    from docx import Document
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception

    # 1. Load Built-in Demo Town (WDS-only mode for fast deterministic double-run) + apply Sicily standard (enables N-1)
    at.button(key="btn_load_builtin_demo").click().run()
    assert not at.exception
    at.session_state["execution_mode"] = "Mode 2: Pressurized WDS Only (Module A)"
    at.run()
    at.selectbox(key="reg_standard_select").set_value(data_acquisition.PRESET_SICILY_COASTAL).run()
    at.button(key="btn_apply_reg_standard").click().run()
    assert not at.exception

    run1_dir = tmp_path / "scenario_1_baseline"
    at.session_state["output_dir_str"] = str(run1_dir)
    at.run()
    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception, f"Scenario 1 failed: {at.exception}"

    qa1 = json.loads((run1_dir / "04_Report" / "qa_qc_summary.json").read_text(encoding="utf-8"))
    assert qa1["n_minus_1_audit"] is not None
    assert qa1["n_minus_1_audit"]["summary"]["scenarios_evaluated"] >= 1
    assert qa1["n_minus_1_audit"]["isolation_valve_plan"]["total_valves"] >= 1

    # 2. Click "Lock Current Run as Baseline Benchmark" in Tab 6 -> persists baseline_snapshot.json
    at.button(key="btn_lock_baseline").click().run()
    assert not at.exception
    assert at.session_state["baseline_snapshot"] is not None
    assert (run1_dir / "baseline_snapshot.json").exists()

    # 3. Increase floating population by +1,500 and execute Scenario 2 -> verify Baseline vs Current Delta!
    run2_dir = tmp_path / "scenario_2_high_floating"
    at.session_state["demo_floating_pop"] = int(at.session_state["demo_floating_pop"]) + 1500
    at.session_state["spring_inflow_val"] = round(
        (int(at.session_state["demo_population"]) * float(at.session_state["demo_q_cap"])
         + int(at.session_state["demo_floating_pop"]) * float(at.session_state["demo_floating_q_cap"])) / 86400.0,
        4,
    )
    at.session_state["output_dir_str"] = str(run2_dir)
    at.run()
    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception, f"Scenario 2 failed: {at.exception}"

    qa2 = json.loads((run2_dir / "04_Report" / "qa_qc_summary.json").read_text(encoding="utf-8"))
    bcmp = qa2["baseline_comparison"]
    assert bcmp is not None
    by_key = {r["Key"]: r for r in bcmp["rows"]}
    assert by_key["q_avg_lps"]["Current"] > by_key["q_avg_lps"]["Baseline"]
    assert by_key["q_avg_lps"]["Delta"] > 0.0
    assert by_key["q_h_max_lps"]["Delta"] > 0.0
    assert by_key["v_tot_m3"]["Delta"] > 0.0

    # Verify exported reports (.xlsx, .docx, .md) contain N-1 + Isolation Valves + Baseline Delta
    rep2 = run2_dir / "04_Report"
    wb = openpyxl.load_workbook(rep2 / "WDS_Hydraulic_Audit.xlsx")
    assert "N_Minus_1_PDA_Audit" in wb.sheetnames
    assert "Isolation_Valve_Schedule" in wb.sheetnames
    assert "Baseline_Scenario_Delta" in wb.sheetnames

    md_txt = (rep2 / "WDS_Technical_Report.md").read_text(encoding="utf-8")
    assert "Baseline vs. Current Scenario Delta Comparison" in md_txt
    assert "Isolation Valve Placement Audit" in md_txt

    doc = Document(rep2 / "WDS_Technical_Report.docx")
    doc_txt = "\n".join(p.text for p in doc.paragraphs)
    assert "Baseline vs. Current Scenario Delta Comparison" in doc_txt

    # 4. Clear Baseline button resets snapshot cleanly
    at.button(key="btn_clear_baseline").click().run()
    assert not at.exception
    assert at.session_state["baseline_snapshot"] is None


# ==============================================================================
# 16. Hybrid Online OSM + Local GeoTIFF DEM Override, OSM Cache & Atomic Guard
# ==============================================================================

def _write_rasterio_geotiff(
    tif_path: Path,
    crs_str: str,
    xmin: float,
    ymax: float,
    res_x: float,
    res_y: float,
    arr: np.ndarray,
    nodata: float = -9999.0,
) -> Path:
    import rasterio
    from rasterio.transform import from_origin

    h, w = arr.shape
    tf = from_origin(xmin, ymax, res_x, res_y)
    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=h,
        width=w,
        count=1,
        dtype="float32",
        crs=crs_str,
        transform=tf,
        nodata=nodata,
    ) as dst:
        dst.write(arr.astype(np.float32), 1)
    return tif_path


def test_hybrid_geotiff_dem_override_crs_transform_sigma_and_oob_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_mock_online_apis(monkeypatch)
    cache_dir = tmp_path / ".osm_cache"

    # Build a high-resolution (~2.0 m) LiDAR GeoTIFF in WGS84 EPSG:4326 covering the Messina test streets
    # 0.000018 deg ~ 2.0 m in latitude -> tests rasterio.warp.transform (EPSG:32633 -> EPSG:4326) & degree->meter resolution!
    res_deg = 0.000018
    lon_min, lat_max = 15.5480, 38.1945
    h_px, w_px = 320, 560
    # Smooth known elevation field: z ~ 225.0 m (clearly distinct from mocked OpenTopoData ~95-100 m!)
    yy, xx = np.meshgrid(np.arange(h_px, dtype=np.float32), np.arange(w_px, dtype=np.float32), indexing="ij")
    lidar_arr = 220.0 + 0.02 * yy + 0.01 * xx
    lidar_tif = _write_rasterio_geotiff(
        tmp_path / "messina_lidar_2m_wgs84.tif",
        crs_str="EPSG:4326",
        xmin=lon_min,
        ymax=lat_max,
        res_x=res_deg,
        res_y=res_deg,
        arr=lidar_arr,
    )

    res = data_acquisition.acquire_online_network_and_dem(
        place_name="Messina, Italy",
        dem_dataset="copernicus_glo30",
        local_geotiff_path=lidar_tif,
        discretize=True,
        max_reach_length_m=200.0,
        osm_cache_dir=cache_dir,
        out_dir=tmp_path / "hybrid_run",
    )
    dem_p = res["provenance"]["dem"]
    assert dem_p["source"] == "Local_LiDAR_Survey_DEM"
    assert dem_p["dem_vertical_uncertainty_m"] == pytest.approx(0.50, abs=1e-4)
    assert dem_p["resolution_m"] <= 5.0
    assert all(z > 215.0 for z in res["elevations"].values())

    # Verify core engine resolves exact sigma_DEM = 0.50 m from this provenance
    import hydraulics_sizing

    sig_lidar, _ = hydraulics_sizing.resolve_dem_vertical_uncertainty_m(res["provenance"])
    assert sig_lidar == pytest.approx(0.50, abs=1e-4)

    # Now test a coarser 10.0 m GeoTIFF in projected UTM EPSG:32633 -> must log Local_GeoTIFF_DEM with sigma_DEM = 1.50 m
    xs_n = [nd["x"] for nd in res["nodes"].values()]
    ys_n = [nd["y"] for nd in res["nodes"].values()]
    coarse_arr = np.full((80, 120), 310.5, dtype=np.float32)
    coarse_tif = _write_rasterio_geotiff(
        tmp_path / "messina_coarse_10m_utm.tif",
        crs_str="EPSG:32633",
        xmin=min(xs_n) - 100.0,
        ymax=max(ys_n) + 100.0,
        res_x=10.0,
        res_y=10.0,
        arr=coarse_arr,
    )

    # Re-sample WITHOUT any Overpass HTTP calls (verify requests.post is never invoked!)
    def forbid_overpass(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Overpass should not be queried during 1-click GeoTIFF resampling!")

    monkeypatch.setattr(data_acquisition.requests, "post", forbid_overpass)
    resamp = data_acquisition.resample_network_elevations_from_geotiff(
        tif_path=coarse_tif,
        nodes=res["nodes"],
        links=res["links"],
        target_epsg=res["epsg"],
        tank_xy=(res["highest_node"]["x"], res["highest_node"]["y"]),
        sources_xy={"R1": (res["highest_node"]["x"], res["highest_node"]["y"])},
        fallback_api_dataset="copernicus_glo30",
        out_dir=tmp_path / "resampled_coarse",
    )
    assert resamp["provenance"]["dem"]["source"] == "Local_GeoTIFF_DEM"
    assert resamp["dem_vertical_uncertainty_m"] == pytest.approx(1.50, abs=1e-4)
    assert all(z == pytest.approx(310.5, abs=0.05) for z in resamp["elevations"].values())
    assert resamp["tank_elev_m"] == pytest.approx(310.5, abs=0.05)
    assert resamp["source_elevs"]["R1"] == pytest.approx(310.5, abs=0.05)
    sig_coarse, _ = hydraulics_sizing.resolve_dem_vertical_uncertainty_m(resamp["provenance"])
    assert sig_coarse == pytest.approx(1.50, abs=1e-4)

    # Verify out-of-bounds fallback: center a tiny 80 m x 80 m raster on the first node so >=1 node is inside and distant nodes fall back to OpenTopoData
    first_nid, first_nd = next(iter(res["nodes"].items()))
    tiny_tif = _write_rasterio_geotiff(
        tmp_path / "partial_lidar.tif",
        crs_str="EPSG:32633",
        xmin=first_nd["x"] - 40.0,
        ymax=first_nd["y"] + 40.0,
        res_x=2.0,
        res_y=2.0,
        arr=np.full((40, 40), 250.0, dtype=np.float32),  # only covers 80 m x 80 m around first_nd
    )
    partial_res = data_acquisition.sample_geotiff_with_crs_and_fallback(
        tif_path=tiny_tif,
        node_coords_utm={nid: (nd["x"], nd["y"]) for nid, nd in res["nodes"].items()},
        target_epsg=res["epsg"],
        fallback_api_dataset="copernicus_glo30",
    )
    assert partial_res["provenance"]["geotiff_sampled_count"] >= 1
    assert partial_res["provenance"]["oob_fallback_count"] >= 1
    assert partial_res["elevations"][first_nid] == pytest.approx(250.0, abs=0.05)
    assert set(partial_res["elevations"].keys()) == set(res["nodes"].keys())


def test_local_osm_cache_hit_offline_and_bypass_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import time

    _install_mock_online_apis(monkeypatch)
    cache_dir = tmp_path / ".osm_cache"

    # First run populates WDS_UI/.osm_cache/ (isolated to tmp_path)
    res_live = data_acquisition.acquire_online_network_and_dem(
        place_name="Altofonte, Italy",
        dem_dataset="copernicus_glo30",
        discretize=True,
        max_reach_length_m=200.0,
        osm_cache_dir=cache_dir,
        out_dir=tmp_path / "run_live",
    )
    assert res_live["cache_hit"] is False
    assert res_live["cache_file"] is not None and Path(res_live["cache_file"]).exists()

    # Build a local GeoTIFF so the second run is 100% offline (BOTH Overpass AND Nominatim disabled!)
    xs_n = [nd["x"] for nd in res_live["nodes"].values()]
    ys_n = [nd["y"] for nd in res_live["nodes"].values()]
    offline_tif = _write_rasterio_geotiff(
        tmp_path / "offline_lidar.tif",
        crs_str="EPSG:32633",
        xmin=min(xs_n) - 100.0,
        ymax=max(ys_n) + 100.0,
        res_x=2.0,
        res_y=2.0,
        arr=np.full((400, 500), 180.0, dtype=np.float32),
    )

    def offline_fail(*args: Any, **kwargs: Any) -> Any:
        raise ConnectionError("Simulated offline environment — Overpass/Nominatim unreachable")

    monkeypatch.setattr(data_acquisition.requests, "post", offline_fail)
    monkeypatch.setattr(data_acquisition.requests, "get", offline_fail)

    t0 = time.perf_counter()
    res_cached = data_acquisition.acquire_online_network_and_dem(
        place_name="Altofonte, Italy",
        dem_dataset="copernicus_glo30",
        local_geotiff_path=offline_tif,
        discretize=True,
        max_reach_length_m=200.0,
        bypass_osm_cache=False,
        osm_cache_dir=cache_dir,
        out_dir=tmp_path / "run_cached",
    )
    elapsed_s = time.perf_counter() - t0
    assert res_cached["cache_hit"] is True
    assert res_cached["provenance"]["streets"]["cache_hit"] is True
    assert elapsed_s < 2.0
    assert sorted(res_cached["nodes"].keys()) == sorted(res_live["nodes"].keys())
    assert [lk["id"] for lk in res_cached["links"]] == [lk["id"] for lk in res_live["links"]]

    # Bypass cache while offline must attempt fresh OSM query and raise RuntimeError
    with pytest.raises(RuntimeError):
        data_acquisition.acquire_online_network_and_dem(
            place_name="Altofonte, Italy",
            bypass_osm_cache=True,
            osm_cache_dir=cache_dir,
        )


def test_atomic_node_link_reconciliation_and_ui_geotiff_resample_topology_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from streamlit.testing.v1 import AppTest

    # 1. Direct atomic reconciler unit check: remaps coordinate-snappable missing IDs, prunes ghosts/orphans
    dirty_nodes = {
        "J1": {"x": 500000.0, "y": 4200000.0, "elev": 100.0},
        "J2": {"x": 500150.0, "y": 4200000.0, "elev": 95.0},
        "J3": {"x": 500300.0, "y": 4200000.0, "elev": 90.0},
        "J_ORPHAN": {"x": 501500.0, "y": 4201500.0, "elev": 80.0},
    }
    dirty_links = [
        {"id": "OSM_1", "from_node": "J999_STALE", "to_node": "J2", "coords": [(500000.4, 4200000.0), (500150.0, 4200000.0)], "length_m": 150.0},
        {"id": "OSM_2", "from_node": "J2", "to_node": "J3", "coords": [(500150.0, 4200000.0), (500300.0, 4200000.0)], "length_m": 150.0},
        {"id": "OSM_GHOST", "from_node": "J3", "to_node": "J_MISSING", "coords": [(500300.0, 4200000.0), (509999.0, 4209999.0)], "length_m": 12000.0},
    ]
    c_nodes, c_links, recon = data_acquisition.reconcile_nodes_and_links_atomically(dirty_nodes, dirty_links, snap_tolerance_m=2.0)
    assert recon["referential_integrity_verified"] is True
    assert recon["remapped_endpoints_count"] == 1
    assert recon["pruned_orphan_links_count"] == 1
    assert recon["pruned_orphan_nodes_count"] == 1
    assert "J_ORPHAN" not in c_nodes
    assert all(lk["from_node"] in c_nodes and lk["to_node"] in c_nodes for lk in c_links)

    # 2. Streamlit UI end-to-end: Fetch OSM (mocked) -> Topology Gate PASSES with zero unknown from_node errors ->
    #    Upload 2 m LiDAR .tif -> 1-click Re-sample -> sigma_DEM updates to 0.50 m & Topology Gate stays PASS!
    _install_mock_online_apis(monkeypatch)
    monkeypatch.setattr(data_acquisition, "OSM_CACHE_DIR", tmp_path / ".osm_cache")

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    at.text_input(key="auto_place_name").set_value("Messina, Italy").run()
    at.button(key="btn_auto_acquire_online").click().run()
    assert not at.exception
    # Atomic reconciliation must populate BOTH gis_nodes_path and gis_links_path with matching node IDs
    assert at.session_state["gis_nodes_path"] != ""
    assert Path(at.session_state["gis_nodes_path"]).exists()
    assert Path(at.session_state["gis_links_path"]).exists()
    # Bottom Topology Gate must pass cleanly (zero 'unknown from_node' errors!)
    assert not any("unknown from_node" in str(w.value).lower() for w in at.warning)
    assert not any("unknown from_node" in str(e.value).lower() for e in at.error)

    # Now supply a 2.0 m LiDAR GeoTIFF covering the acquired nodes and trigger 1-click Re-sample
    acq_nodes = at.session_state["auto_acq_nodes"]
    xs_a = [float(nd["x"]) for nd in acq_nodes.values()]
    ys_a = [float(nd["y"]) for nd in acq_nodes.values()]
    ui_tif = _write_rasterio_geotiff(
        tmp_path / "ui_lidar_2m.tif",
        crs_str="EPSG:32633",
        xmin=min(xs_a) - 60.0,
        ymax=max(ys_a) + 60.0,
        res_x=2.0,
        res_y=2.0,
        arr=np.full((350, 450), 215.0, dtype=np.float32),
    )
    at.session_state["auto_geotiff_override_path"] = str(ui_tif)
    at.session_state["auto_geotiff_override_name"] = ui_tif.name
    at.run()
    assert not at.exception

    at.button(key="btn_resample_geotiff_override").click().run()
    assert not at.exception
    assert at.session_state["data_provenance"]["dem"]["source"] == "Local_LiDAR_Survey_DEM"
    assert at.session_state["data_provenance"]["dem"]["dem_vertical_uncertainty_m"] == pytest.approx(0.50, abs=1e-4)
    assert any("0.50 m" in str(m.value) for m in at.metric), f"Expected 0.50 m Active DEM sigma_DEM metric, got {[m.value for m in at.metric]}"
    assert not any("unknown from_node" in str(w.value).lower() for w in at.warning)
    assert not any("unknown from_node" in str(e.value).lower() for e in at.error)


# ==============================================================================
# 17. Broadened OSM nwr Critical Facilities, < 25 m Dedup, 250 m Snap & Tab 1 Editor
# ==============================================================================

def test_broadened_nwr_critical_facilities_dedup_naming_and_250m_snap(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured_ql: list[str] = []

    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, **kwargs: Any) -> _MockResponse:
        if "nominatim.openstreetmap.org" in url:
            return _MockResponse([{
                "display_name": "Altofonte, Sicily, Italy",
                "lat": "38.0460",
                "lon": "13.2970",
                "boundingbox": ["38.0440", "38.0480", "13.2940", "13.3000"],
            }])
        if "api.opentopodata.org" in url:
            locs = str((params or {}).get("locations") or "").split("|")
            results = []
            for loc in locs:
                la, lo = [float(v) for v in loc.split(",")]
                results.append({"elevation": round(340.0 + (la - 38.044) * 500.0, 2), "location": {"lat": la, "lng": lo}})
            return _MockResponse({"results": results, "status": "OK"})
        raise AssertionError(f"Unexpected GET: {url}")

    def fake_post(url: str, data: Optional[Dict[str, Any]] = None, **kwargs: Any) -> _MockResponse:
        if data and "data" in data:
            captured_ql.append(str(data["data"]))
        return _MockResponse({
            "elements": [
                # Road centerlines (3 nodes, 2 highway ways)
                {"type": "node", "id": 1, "lat": 38.0450, "lon": 13.2955},
                {"type": "node", "id": 2, "lat": 38.0450, "lon": 13.2975},
                {"type": "node", "id": 3, "lat": 38.0468, "lon": 13.2975},
                {"type": "way", "id": 101, "nodes": [1, 2], "tags": {"highway": "residential", "name": "Corso dei Mille"}},
                {"type": "way", "id": 102, "nodes": [2, 3], "tags": {"highway": "tertiary", "name": "Via Roma"}},
                # 1. Relation centroid: townhall with official_name (no 'name' tag)
                {
                    "type": "relation",
                    "id": 701,
                    "center": {"lat": 38.0451, "lon": 13.2956},
                    "tags": {"amenity": "townhall", "official_name": "Palazzo Municipale"},
                },
                # 2. Way centroid: clinic with explicit name
                {
                    "type": "way",
                    "id": 702,
                    "center": {"lat": 38.0451, "lon": 13.2974},
                    "tags": {"amenity": "clinic", "name": "Guardia Medica"},
                },
                # 2b. Duplicate overlapping node < 10 m from clinic way (must be deduplicated!)
                {
                    "type": "node",
                    "id": 7021,
                    "lat": 38.04514,
                    "lon": 13.29743,
                    "tags": {"amenity": "clinic"},
                },
                # 3. Unnamed building=school way centroid (must NOT become a road link; named 'School #1')
                {
                    "type": "way",
                    "id": 703,
                    "center": {"lat": 38.0467, "lon": 13.2974},
                    "tags": {"building": "school"},
                },
                # 4 & 5. Two distinct (> 100 m apart) schools literally named 'Scuola' -> 'Scuola #1' & 'Scuola #2'
                {
                    "type": "way",
                    "id": 704,
                    "center": {"lat": 38.0458, "lon": 13.2956},
                    "tags": {"amenity": "school", "name": "Scuola"},
                },
                {
                    "type": "relation",
                    "id": 705,
                    "center": {"lat": 38.0466, "lon": 13.2960},
                    "tags": {"amenity": "school", "name": "Scuola"},
                },
                # 6. Peripheral fire_station ~180 m east of node 2 (inside 250 m snap radius -> MUST keep)
                {
                    "type": "node",
                    "id": 706,
                    "lat": 38.0450,
                    "lon": 13.29955,
                    "tags": {"amenity": "fire_station", "name": "Distaccamento Est"},
                },
                # 7. Far-away police station ~480 m east of node 2 (> 250 m snap radius -> MUST drop)
                {
                    "type": "node",
                    "id": 707,
                    "lat": 38.0450,
                    "lon": 13.3030,
                    "tags": {"amenity": "police", "name": "Stazione Lontana"},
                },
            ]
        })

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post)

    res = data_acquisition.acquire_online_network_and_dem(
        place_name="Altofonte, Sicily, Italy",
        dem_dataset="copernicus_glo30",
        discretize=False,
        halo_buffer_m=250.0,
        osm_cache_dir=tmp_path / ".osm_cache",
        out_dir=tmp_path / "nwr_fac_run",
    )

    # Verify broadened Overpass QL query uses nwr + out center; + expanded amenities + building=school|hospital
    assert len(captured_ql) == 1
    ql = captured_ql[0]
    assert 'nwr["amenity"~"' in ql
    for am in ("hospital", "clinic", "doctors", "pharmacy", "school", "kindergarten", "fire_station", "police", "townhall"):
        assert am in ql
    assert 'nwr["building"~"' in ql
    assert "out center;" in ql

    # Verify building=school way was NEVER converted into a street link
    assert all(str(lk["id"]) != "OSM_703" for lk in res["links"])

    facs = res["critical_facilities"]
    by_name = {f["name"]: f for f in facs}
    assert len(facs) == 6, f"Expected 6 deduplicated in-range facilities, got {facs}"
    assert "Palazzo Municipale" in by_name and by_name["Palazzo Municipale"]["amenity_type"] == "townhall"
    assert "Guardia Medica" in by_name and by_name["Guardia Medica"]["amenity_type"] == "clinic"
    assert "School #1" in by_name and by_name["School #1"]["amenity_type"] == "school"
    assert "Scuola #1" in by_name and "Scuola #2" in by_name
    assert "Distaccamento Est" in by_name and 100.0 < by_name["Distaccamento Est"]["distance_m"] <= 250.0
    assert "Stazione Lontana" not in by_name

    # Every snapped facility must reference a valid network junction ID
    valid_nids = set(res["nodes"].keys())
    assert all(f["node_id"] in valid_nids for f in facs)
    assert res["provenance"]["critical_facilities"]["max_snap_distance_m"] == pytest.approx(250.0, abs=1e-4)
    assert res["provenance"]["critical_facilities"]["dropped_out_of_range_count"] == 1


def test_tab1_editable_critical_facilities_sync_and_n1_audit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from streamlit.testing.v1 import AppTest

    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, **kwargs: Any) -> _MockResponse:
        if "nominatim.openstreetmap.org" in url:
            return _MockResponse([{
                "display_name": "Altofonte, Sicily, Italy",
                "lat": "38.0460",
                "lon": "13.2970",
                "boundingbox": ["38.0440", "38.0480", "13.2940", "13.3000"],
            }])
        if "api.opentopodata.org" in url:
            locs = str((params or {}).get("locations") or "").split("|")
            results = []
            for loc in locs:
                la, lo = [float(v) for v in loc.split(",")]
                results.append({"elevation": round(340.0 + (la - 38.044) * 500.0, 2), "location": {"lat": la, "lng": lo}})
            return _MockResponse({"results": results, "status": "OK"})
        raise AssertionError(f"Unexpected GET: {url}")

    def fake_post(url: str, **kwargs: Any) -> _MockResponse:
        return _MockResponse({
            "elements": [
                {"type": "node", "id": 1, "lat": 38.0450, "lon": 13.2955},
                {"type": "node", "id": 2, "lat": 38.0450, "lon": 13.2975},
                {"type": "node", "id": 3, "lat": 38.0468, "lon": 13.2975},
                {"type": "way", "id": 101, "nodes": [1, 2], "tags": {"highway": "residential"}},
                {"type": "way", "id": 102, "nodes": [2, 3], "tags": {"highway": "tertiary"}},
                {"type": "relation", "id": 801, "center": {"lat": 38.0451, "lon": 13.2956}, "tags": {"amenity": "townhall", "name": "Municipio"}},
                {"type": "way", "id": 802, "center": {"lat": 38.0451, "lon": 13.2974}, "tags": {"amenity": "clinic", "name": "Ambulatorio"}},
                {"type": "way", "id": 803, "center": {"lat": 38.0467, "lon": 13.2974}, "tags": {"amenity": "school"}},
            ]
        })

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post)
    monkeypatch.setattr(data_acquisition, "OSM_CACHE_DIR", tmp_path / ".osm_cache")

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    at.text_input(key="auto_place_name").set_value("Altofonte, Sicily, Italy").run()
    at.button(key="btn_auto_acquire_online").click().run()
    assert not at.exception

    # All 3 nwr facilities (townhall relation, clinic way, unnamed school way -> 'School #1') must populate Tab 1 & N-1 state
    cf_list = list(at.session_state["critical_facilities"])
    assert len(cf_list) == 3
    assert {f["amenity_type"] for f in cf_list} == {"townhall", "clinic", "school"}
    assert any(f["name"] == "School #1" for f in cf_list)
    assert any(m.label == "Critical facilities" and str(m.value) == "3" for m in at.metric)
    assert set(at.session_state["n1_critical_node_ids"]) == {f["node_id"] for f in cf_list}

    # Verify reconciliation semantics for engineer edits: rename row 0, delete row 2, add a pharmacy at a valid junction
    valid_map = {nid: (float(nd["x"]), float(nd["y"])) for nid, nd in at.session_state["auto_acq_nodes"].items()}
    valid_nids = sorted(valid_map.keys())
    target_nid = valid_nids[-1]
    edited_rows = [
        {"name": "Municipio Verificato", "amenity_type": "townhall", "node_id": cf_list[0]["node_id"], "distance_m": cf_list[0]["distance_m"], "source": cf_list[0]["source"]},
        {"name": cf_list[1]["name"], "amenity_type": cf_list[1]["amenity_type"], "node_id": cf_list[1]["node_id"], "distance_m": cf_list[1]["distance_m"], "source": cf_list[1]["source"]},
        {"name": "Farmacia Centrale", "amenity_type": "pharmacy", "node_id": target_nid, "distance_m": 0.0, "source": "User_Verified_Critical_Facilities"},
        {"name": "Incomplete Draft Row", "amenity_type": "doctors", "node_id": None},  # blank node_id ignored cleanly
    ]
    synced_facs, synced_nids, synced_prov = data_acquisition.reconcile_edited_critical_facilities(
        edited_rows=edited_rows,
        base_rows=cf_list,
        valid_juncs_map=valid_map,
        has_user_edits=True,
        existing_source_label="OSM_Overpass_Amenity_GIS",
    )
    assert len(synced_facs) == 3
    assert {f["name"] for f in synced_facs} == {"Municipio Verificato", cf_list[1]["name"], "Farmacia Centrale"}
    assert synced_prov["source"] == "User_Verified_Critical_Facilities"
    assert synced_prov["count"] == 3
    assert set(synced_nids) == {cf_list[0]["node_id"], cf_list[1]["node_id"], target_nid}

    # Verify clearing all rows resets provenance cleanly to No_Critical_Facilities_In_Study_Area
    empty_facs, empty_nids, empty_prov = data_acquisition.reconcile_edited_critical_facilities(
        edited_rows=[],
        base_rows=cf_list,
        valid_juncs_map=valid_map,
        has_user_edits=True,
        existing_source_label="OSM_Overpass_Amenity_GIS",
    )
    assert empty_facs == [] and empty_nids == []
    assert empty_prov["source"] == "No_Critical_Facilities_In_Study_Area"

    # Push verified edited set back into Tab 1 state & verify metric card + N-1 multiselect stay 100% synced
    at.session_state["_pending_state_updates"] = {
        "critical_facilities": synced_facs,
        "n1_critical_node_ids": synced_nids,
        "data_provenance": {**dict(at.session_state["data_provenance"]), "critical_facilities": synced_prov},
    }
    at.run()
    assert not at.exception
    assert any(f["name"] == "Farmacia Centrale" for f in at.session_state["critical_facilities"])
    assert any(m.label == "Critical facilities" and str(m.value) == "3" for m in at.metric)
    assert set(at.session_state["n1_critical_node_ids"]) == set(synced_nids)


# ==============================================================================
# 18. Overpass 502/504 -> Geofabrik .osm.pbf Automatic Fallback, Cache, GeoTIFF & Topology Gate
# ==============================================================================

def _write_test_osm_pbf(pbf_path: Path) -> Path:
    """Create a real binary .osm.pbf file (Altofonte roads + nwr critical facilities) using osmium.SimpleWriter."""
    import osmium

    if pbf_path.exists():
        pbf_path.unlink()
    w = osmium.SimpleWriter(str(pbf_path))
    # Road nodes forming a looped municipal street block in Altofonte (WGS84 lon, lat)
    w.add_node(osmium.osm.mutable.Node(id=1, location=(13.2955, 38.0450)))
    w.add_node(osmium.osm.mutable.Node(id=2, location=(13.2975, 38.0450)))
    w.add_node(osmium.osm.mutable.Node(id=3, location=(13.2975, 38.0466)))
    w.add_node(osmium.osm.mutable.Node(id=4, location=(13.2955, 38.0466)))
    # Critical facility 1: clinic node
    w.add_node(osmium.osm.mutable.Node(id=50, location=(13.2974, 38.0451), tags={"amenity": "clinic", "name": "Guardia Medica"}))
    # Critical facility 2: unnamed building=school way
    w.add_node(osmium.osm.mutable.Node(id=60, location=(13.2973, 38.0465)))
    w.add_node(osmium.osm.mutable.Node(id=61, location=(13.2974, 38.0465)))
    w.add_node(osmium.osm.mutable.Node(id=62, location=(13.2974, 38.0466)))
    # Critical facility 3: townhall relation referencing an untagged building outer way
    w.add_node(osmium.osm.mutable.Node(id=70, location=(13.2956, 38.0451)))
    w.add_node(osmium.osm.mutable.Node(id=71, location=(13.2957, 38.0451)))
    w.add_node(osmium.osm.mutable.Node(id=72, location=(13.2957, 38.0452)))
    w.add_node(osmium.osm.mutable.Node(id=75, location=(13.2965, 38.0458)))
    # Road centerlines (looped)
    w.add_way(osmium.osm.mutable.Way(id=101, nodes=[1, 2], tags={"highway": "residential", "name": "Corso dei Mille"}))
    w.add_way(osmium.osm.mutable.Way(id=102, nodes=[2, 3], tags={"highway": "tertiary", "name": "Via Roma"}))
    w.add_way(osmium.osm.mutable.Way(id=103, nodes=[3, 4], tags={"highway": "residential", "name": "Via Garibaldi"}))
    w.add_way(osmium.osm.mutable.Way(id=104, nodes=[4, 1], tags={"highway": "secondary", "name": "Viale della Regione"}))
    # Building/facility ways
    w.add_way(osmium.osm.mutable.Way(id=201, nodes=[60, 61, 62, 60], tags={"building": "school"}))
    w.add_way(osmium.osm.mutable.Way(id=202, nodes=[70, 71, 72, 70]))
    # Townhall multipolygon relation (resolved in C++ via with_areas()) + untyped pharmacy relation (resolved via IdTracker)
    w.add_relation(
        osmium.osm.mutable.Relation(
            id=301,
            members=[("w", 202, "outer")],
            tags={"type": "multipolygon", "amenity": "townhall", "official_name": "Municipio di Altofonte"},
        )
    )
    w.add_relation(
        osmium.osm.mutable.Relation(
            id=302,
            members=[("n", 75, "")],
            tags={"amenity": "pharmacy", "name": "Farmacia San Michele"},
        )
    )
    w.close()
    return pbf_path


def test_overpass_502_504_geofabrik_pbf_fallback_cache_geotiff_and_topology_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import time
    import requests as req_mod
    from streamlit.testing.v1 import AppTest

    # Build real binary .osm.pbf extract & 2.0 m WGS84 LiDAR GeoTIFF covering Altofonte
    source_pbf = _write_test_osm_pbf(tmp_path / "source_isole.osm.pbf")
    pbf_bytes = source_pbf.read_bytes()

    res_deg = 0.000018  # ~2.0 m LiDAR resolution
    yy, xx = np.meshgrid(np.arange(320, dtype=np.float32), np.arange(420, dtype=np.float32), indexing="ij")
    lidar_arr = 365.0 + 0.03 * yy + 0.01 * xx
    lidar_tif = _write_rasterio_geotiff(
        tmp_path / "altofonte_lidar_2m.tif",
        crs_str="EPSG:4326",
        xmin=13.2930,
        ymax=38.0490,
        res_x=res_deg,
        res_y=res_deg,
        arr=lidar_arr,
    )

    class _StreamBytesResponse:
        def __init__(self, content: bytes, status_code: int = 200) -> None:
            self.content = content
            self.status_code = status_code

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise req_mod.HTTPError(f"HTTP {self.status_code}")

        def iter_content(self, chunk_size: int = 65536):
            yield self.content

    seen_overpass_urls: list[str] = []
    seen_geofabrik_urls: list[str] = []

    def fake_get(url: str, params: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Any:
        if "nominatim.openstreetmap.org" in url:
            return _MockResponse([{
                "display_name": "Altofonte, Palermo, Sicily, Italy",
                "lat": "38.0458",
                "lon": "13.2965",
                "boundingbox": ["38.0442", "38.0474", "13.2945", "13.2985"],
            }])
        if "download.geofabrik.de/europe/italy/isole-latest.osm.pbf" in url:
            seen_geofabrik_urls.append(url)
            return _StreamBytesResponse(pbf_bytes, status_code=200)
        raise AssertionError(f"Unexpected GET: {url}")

    def fake_post_502_504(url: str, **kwargs: Any) -> Any:
        seen_overpass_urls.append(url)
        code = 502 if len(seen_overpass_urls) % 2 == 1 else 504
        return _MockResponse({}, status_code=code)

    monkeypatch.setattr(data_acquisition.requests, "get", fake_get)
    monkeypatch.setattr(data_acquisition.requests, "post", fake_post_502_504)

    cache_dir = tmp_path / ".osm_cache"
    geofabrik_dir = cache_dir / "geofabrik"

    # 1. All 4 global Overpass mirrors return 502/504 -> automatic Geofabrik isole-latest.osm.pbf fallback + Local GeoTIFF DEM!
    res = data_acquisition.acquire_osm_and_dem(
        place_name="Altofonte, Sicily, Italy",
        local_geotiff_path=lidar_tif,
        discretize=True,
        max_reach_length_m=200.0,
        osm_cache_dir=cache_dir,
        out_dir=tmp_path / "pbf_fallback_run",
    )

    assert "https://overpass.osm.ch/api/interpreter" not in data_acquisition.OVERPASS_MIRRORS
    assert seen_overpass_urls == list(data_acquisition.OVERPASS_MIRRORS)
    assert len(seen_geofabrik_urls) == 1
    assert (geofabrik_dir / "isole-latest.osm.pbf").exists()
    assert res["provenance"]["streets"]["source"] == "Geofabrik_Regional_PBF_Fallback"
    assert res["provenance"]["streets"]["fallback_triggered"] is True
    assert res["provenance"]["streets"]["pbf_file"] == "isole-latest.osm.pbf"
    assert res["cache_file"] is not None and Path(res["cache_file"]).exists()

    # Local GeoTIFF DEM override applied cleanly alongside PBF fallback (sigma_DEM = 0.50 m, z > 360 m)
    assert res["provenance"]["dem"]["source"] == "Local_LiDAR_Survey_DEM"
    assert res["provenance"]["dem"]["dem_vertical_uncertainty_m"] == pytest.approx(0.50, abs=1e-4)
    assert all(z > 360.0 for z in res["elevations"].values())

    # Critical facilities clipped from real .osm.pbf (node clinic + building=school way + multipolygon townhall + site relation pharmacy)
    cf_names = {f["name"] for f in res["critical_facilities"]}
    assert {"Guardia Medica", "School #1", "Municipio di Altofonte", "Farmacia San Michele"}.issubset(cf_names)

    # Core Engine Topology Gate check (zero unknown from_node / to_node errors!)
    import hydraulics_sizing
    import network_remediator

    tpl_cfg = yaml.safe_load((UI_DIR.parent / "WDS_Package_v2" / "config_template.yaml").read_text(encoding="utf-8"))
    hi = res["highest_node"]
    synth_cfg = dict(tpl_cfg)
    synth_cfg["project"] = {**dict(tpl_cfg["project"]), "municipality": "Altofonte", "crs_epsg": res["epsg"]}
    synth_cfg["topology"] = {
        **dict(tpl_cfg["topology"]),
        "input_mode": "gis_synthesis",
        "source_reservoir_id": "R1",
        "tank_id": "T1",
        "gis_synthesis": {
            "links_file": res["geojson_path"],
            "nodes_file": res["nodes_csv_path"],
            "dem_file": res["dem_csv_path"],
            "sources": [{"id": "R1", "x": hi["x"] + 15.0, "y": hi["y"] + 15.0, "elev_m": hi["elev_m"], "min_head_m": hi["elev_m"] + 3.0, "max_head_m": hi["elev_m"] + 4.0}],
            "tank_site": {"id": "T1", "x": hi["x"], "y": hi["y"], "z_min_m": hi["elev_m"]},
            "snap_tolerance_m": 2.0,
            "use_3d_length": True,
            "sinuosity_factor": 1.0,
            "demand_allocation_method": "incident_pipe_length",
        },
    }
    synth_model, _ = hydraulics_sizing.synthesize_network_from_gis(synth_cfg)
    topo_rep = network_remediator.validate_network_topology(synth_model)
    assert topo_rep["valid"] is True, f"Topology Gate failed: {topo_rep}"
    assert topo_rep["errors"] == []
    assert len(synth_model["junctions"]) >= 4
    assert len(synth_model["pipes"]) >= 4

    # 2. Second run hits WDS_UI/.osm_cache/ 100% offline in < 1 second
    def forbid_http(*args: Any, **kwargs: Any) -> Any:
        raise ConnectionError("Offline: HTTP disabled")

    monkeypatch.setattr(data_acquisition.requests, "get", forbid_http)
    monkeypatch.setattr(data_acquisition.requests, "post", forbid_http)

    t0 = time.perf_counter()
    res_cached = data_acquisition.acquire_osm_and_dem(
        place_name="Altofonte, Sicily, Italy",
        local_geotiff_path=lidar_tif,
        discretize=True,
        max_reach_length_m=200.0,
        osm_cache_dir=cache_dir,
        out_dir=tmp_path / "pbf_cached_run",
    )
    assert res_cached["cache_hit"] is True
    assert (time.perf_counter() - t0) < 1.5
    assert sorted(res_cached["nodes"].keys()) == sorted(res["nodes"].keys())

    # 3. Direct local_pbf_path + bbox_wgs84 (bypass_osm_cache=True) runs 100% offline in < 1 second without Overpass
    t1 = time.perf_counter()
    res_local_pbf = data_acquisition.acquire_osm_and_dem(
        bbox_wgs84=(38.0442, 13.2945, 38.0474, 13.2985),
        local_geotiff_path=lidar_tif,
        local_pbf_path=geofabrik_dir / "isole-latest.osm.pbf",
        bypass_osm_cache=True,
        discretize=True,
        max_reach_length_m=200.0,
        osm_cache_dir=cache_dir,
        out_dir=tmp_path / "pbf_direct_run",
    )
    assert (time.perf_counter() - t1) < 2.0
    assert res_local_pbf["provenance"]["streets"]["source"] == "Geofabrik_Local_PBF"
    assert len(res_local_pbf["nodes"]) >= 4

    # 4. Tab 1 UI check: 'Download / Use Regional Sicily OSM Extract (Geofabrik .osm.pbf)' activates cached PBF & runs offline!
    monkeypatch.setattr(data_acquisition, "OSM_CACHE_DIR", cache_dir)
    monkeypatch.setattr(data_acquisition, "GEOFABRIK_CACHE_DIR", geofabrik_dir)
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    at.button(key="btn_seed_geofabrik_sicily").click().run()
    assert not at.exception
    assert at.session_state["auto_local_pbf_name"] == "isole-latest.osm.pbf"
    assert Path(at.session_state["auto_local_pbf_path"]).exists()

    at.session_state["auto_geotiff_override_path"] = str(lidar_tif)
    at.session_state["auto_geotiff_override_name"] = lidar_tif.name
    at.number_input(key="auto_bbox_min_lat").set_value(38.0442)
    at.number_input(key="auto_bbox_min_lon").set_value(13.2945)
    at.number_input(key="auto_bbox_max_lat").set_value(38.0474)
    at.number_input(key="auto_bbox_max_lon").set_value(13.2985).run()
    at.button(key="btn_auto_acquire_online").click().run()
    assert not at.exception
    assert at.session_state["data_provenance"]["streets"]["source"] == "Geofabrik_Local_PBF"
    assert at.session_state["data_provenance"]["dem"]["source"] == "Local_LiDAR_Survey_DEM"
    assert not any("unknown from_node" in str(w.value).lower() for w in at.warning)
    assert not any("unknown from_node" in str(e.value).lower() for e in at.error)


# ==============================================================================
# 19. Windowed Large GeoTIFF Pre-Clipping (+1,000 m Buffer), Cache (< 1 s) & CLI
# ==============================================================================

def test_windowed_large_geotiff_preclip_cache_under_1s_and_cli(
    tmp_path: Path,
) -> None:
    import time
    import rasterio
    from rasterio.transform import from_origin
    from streamlit.testing.v1 import AppTest

    # Build a large tiled regional GeoTIFF (~64 MB uncompressed float32, 4096x4096 in EPSG:4326) covering ~80 km x 80 km around Sicily
    big_tif = tmp_path / "regional_sicily_64mb.tif"
    h_full, w_full = 4096, 4096
    res_deg = 0.00018  # ~20 m regional DEM
    lon0, lat_top = 13.0000, 38.4000
    tf_big = from_origin(lon0, lat_top, res_deg, res_deg)
    # Write tiled 256x256 float32 band cleanly in strips without giant temporary overhead
    row_base = np.linspace(450.0, 250.0, h_full, dtype=np.float32)[:, None]
    col_off = np.linspace(0.0, 40.0, w_full, dtype=np.float32)[None, :]
    big_arr = (row_base + col_off).astype(np.float32)
    with rasterio.open(
        big_tif,
        "w",
        driver="GTiff",
        height=h_full,
        width=w_full,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=tf_big,
        tiled=True,
        blockxsize=256,
        blockysize=256,
        nodata=-9999.0,
    ) as dst:
        dst.write(big_arr, 1)
    assert big_tif.stat().st_size > 60 * 1024 * 1024  # > 60 MB regional raster

    # Altofonte urban core UTM extent (~1 km x 1 km in EPSG:32633)
    x_sw, y_sw = data_acquisition.project_wgs84_to_epsg(13.2920, 38.0420, "EPSG:32633")
    x_ne, y_ne = data_acquisition.project_wgs84_to_epsg(13.3030, 38.0510, "EPSG:32633")
    study_bbox_utm = (x_sw, y_sw, x_ne, y_ne)
    run_dir = tmp_path / "altofonte_run"

    # 1. Windowed pre-clip (+1,000 m buffer + transform_bounds EPSG:32633 -> EPSG:4326) must finish in < 1.0 s!
    t0 = time.perf_counter()
    clip_res = data_acquisition.clip_geotiff_to_bbox(
        src_tif_path=big_tif,
        bbox_utm=study_bbox_utm,
        target_epsg="EPSG:32633",
        out_dir=run_dir,
        buffer_m=1000.0,
    )
    dt_clip = time.perf_counter() - t0
    assert dt_clip < 1.0, f"Expected windowed clip < 1.0 s, took {dt_clip:.3f} s"
    assert clip_res["cache_hit"] is False
    assert clip_res["full_shape"] == [h_full, w_full]
    assert clip_res["window_shape"][0] < 300 and clip_res["window_shape"][1] < 300
    clipped_path = Path(clip_res["clipped_tif_path"])
    assert clipped_path.name == "dem_clipped_cache.tif" and clipped_path.exists()
    assert clip_res["clipped_size_kb"] < 400.0  # tiny ~50-250 KB sub-raster vs >64,000 KB source!

    # 2. Second clip call hits the sidecar cache in < 0.05 s
    t1 = time.perf_counter()
    clip_hit = data_acquisition.clip_geotiff_to_bbox(
        src_tif_path=big_tif,
        bbox_utm=study_bbox_utm,
        target_epsg="EPSG:32633",
        out_dir=run_dir,
        buffer_m=1000.0,
    )
    assert clip_hit["cache_hit"] is True
    assert (time.perf_counter() - t1) < 0.1

    # 3. Direct windowed sampler on the 64 MB file matches the clipped sub-raster identically & reads tiny window
    test_pts = {
        "J1": (x_sw + 100.0, y_sw + 100.0),
        "J2": (0.5 * (x_sw + x_ne), 0.5 * (y_sw + y_ne)),
        "J3": (x_ne - 100.0, y_ne - 100.0),
    }
    t2 = time.perf_counter()
    elev_big, miss_big, meta_big = data_acquisition._sample_geotiff_raw_with_crs(big_tif, test_pts, target_epsg="EPSG:32633")
    dt_samp = time.perf_counter() - t2
    assert dt_samp < 0.5
    assert miss_big == []
    assert meta_big["reader"] == "rasterio_windowed"
    assert meta_big["window_shape"][0] < 150 and meta_big["window_shape"][1] < 150

    elev_clip, miss_clip, _ = data_acquisition._sample_geotiff_raw_with_crs(clipped_path, test_pts, target_epsg="EPSG:32633")
    assert miss_clip == []
    for k in test_pts:
        assert elev_clip[k] == pytest.approx(elev_big[k], abs=0.02)

    # 4. Windowed preview generator returns coarse terrain points rapidly without reading full raster
    t3 = time.perf_counter()
    prev_pts, prev_bb = data_acquisition.sample_dem_preview_points_windowed(
        big_tif, bbox_utm=study_bbox_utm, target_epsg="EPSG:32633", max_grid_dim=12
    )
    assert (time.perf_counter() - t3) < 0.5
    assert len(prev_pts) >= 25
    assert prev_bb is not None

    # 5. Standalone CLI helper clip_dem_cli.py produces dem_clipped_cache.tif cleanly
    import clip_dem_cli

    cli_out_dir = tmp_path / "cli_run"
    rc = clip_dem_cli.main([
        "--dem", str(big_tif),
        "--bbox", f"{x_sw},{y_sw},{x_ne},{y_ne}",
        "--epsg", "EPSG:32633",
        "--out-dir", str(cli_out_dir),
        "--buffer-m", "1000",
    ])
    assert rc == 0
    assert (cli_out_dir / "dem_clipped_cache.tif").exists()

    # 6. Tab 1 UI check: entering local GeoTIFF path & clicking 'Pre-clip & Use DEM' writes dem_clipped_cache.tif < 1 s
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception
    at.session_state["output_dir_str"] = str(tmp_path / "ui_run_dir")
    at.number_input(key="auto_bbox_min_lat").set_value(38.0420)
    at.number_input(key="auto_bbox_min_lon").set_value(13.2920)
    at.number_input(key="auto_bbox_max_lat").set_value(38.0510)
    at.number_input(key="auto_bbox_max_lon").set_value(13.3030)
    at.text_input(key="auto_local_geotiff_disk_input").set_value(str(big_tif)).run()
    at.button(key="btn_use_local_geotiff_path").click().run()
    assert not at.exception
    assert Path(at.session_state["auto_geotiff_override_path"]).name == "dem_clipped_cache.tif"
    assert Path(at.session_state["auto_geotiff_override_path"]).exists()
    assert at.session_state["auto_geotiff_clip_info"]["clipped_size_kb"] < 400.0
    assert at.session_state["auto_geotiff_clip_info"]["elapsed_s"] < 1.0


# ==============================================================================
# 20. Google Earth Layered KMZ Exporter & Tab 6 Download Integration
# ==============================================================================

def test_kmz_exporter_layered_archive_and_tab6_download_button(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET
    import zipfile
    from streamlit.testing.v1 import AppTest

    root_dir = UI_DIR.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))
    import export_altofonte_kmz

    altofonte_run = UI_DIR / "workspace_runs" / "altofonte_mode1_20261209_123254"
    assert altofonte_run.exists(), "Verified Altofonte Mode 1 run directory must exist"

    out_kmz = tmp_path / "Altofonte_WDS_Network.kmz"
    saved_path, summary = export_altofonte_kmz.export_run_to_kmz(altofonte_run, out_kmz_path=out_kmz)
    assert saved_path == out_kmz.resolve()
    assert out_kmz.exists() and out_kmz.stat().st_size > 10_000
    assert summary["filename"] == "Altofonte_WDS_Network.kmz"
    assert summary["source_crs"] == "EPSG:32633"
    assert summary["target_crs"] == "EPSG:4326"
    c = summary["counts"]
    assert c["sources"] == 1
    assert c["tanks"] == 1
    assert c["prvs"] == 14
    assert c["zones"] == 7
    assert c["junctions"] == 90
    assert c["pipes"] == 95
    assert c["critical_facilities"] == 6
    assert c["drainage_reaches"] == 89
    assert c["drainage_drop_manholes"] == 12

    # Parse doc.kml XML inside the zipped KMZ archive and verify valid WGS84 coordinates in Sicily
    with zipfile.ZipFile(out_kmz, "r") as zf:
        assert "doc.kml" in zf.namelist()
        kml_raw = zf.read("doc.kml").decode("utf-8")
    root = ET.fromstring(kml_raw)
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    doc = root.find("k:Document", ns)
    assert doc is not None
    folder_names = [f.findtext("k:name", "", ns) for f in doc.findall("k:Folder", ns)]
    assert any("Springs & Sources" in nm for nm in folder_names)
    assert any("Balancing Tank" in nm for nm in folder_names)
    assert any("Pressure Reducing Valves" in nm for nm in folder_names)
    assert any("Junctions by Pressure Zone" in nm for nm in folder_names)
    assert any("Distribution Pipes" in nm for nm in folder_names)
    assert any("Critical Facilities" in nm for nm in folder_names)
    assert any("Module B Drainage Collectors" in nm for nm in folder_names)
    assert "513.37" in kml_raw and "524.00" in kml_raw and "2,082.6" in kml_raw
    lat_c, lon_c = summary["center_wgs84"]
    assert 37.9 <= lat_c <= 38.2 and 13.1 <= lon_c <= 13.5

    # Verify Tab 6 renders 'Download Google Earth (.kmz)' cleanly when reopening the completed run
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception
    at.session_state["active_run_dir"] = str(altofonte_run)
    at.run()
    assert not at.exception
    kmz_captions = [str(cap.value) for cap in at.caption if "Altofonte_WDS_Network.kmz" in str(cap.value)]
    assert kmz_captions, "Tab 6 should display Google Earth KMZ export summary caption"


def test_two_tank_ui_controls_and_try2_kmz_layers(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET
    import zipfile
    from streamlit.testing.v1 import AppTest

    root_dir = UI_DIR.parent
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))
    import export_altofonte_kmz

    # Verify Try 2 run KMZ has separate Spring Tank, Adduction Pipeline, Head Tank, and Distribution Pipes layers
    try2_candidates = sorted((UI_DIR / "workspace_runs").glob("altofonte_try2_mode1_*"))
    assert try2_candidates, "Completed Altofonte Try 2 run directory must exist"
    try2_run = try2_candidates[-1]

    out_kmz = tmp_path / "Altofonte_Try2_WDS.kmz"
    _, summary = export_altofonte_kmz.export_run_to_kmz(try2_run, out_kmz_path=out_kmz)
    assert summary["counts"]["sources"] == 1
    assert summary["counts"]["adduction_pipes"] == 1
    assert summary["counts"]["tanks"] == 1
    assert summary["counts"]["pipes"] == 95
    with zipfile.ZipFile(out_kmz, "r") as zf:
        kml_raw = zf.read("doc.kml").decode("utf-8")
    root = ET.fromstring(kml_raw)
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    folders = [f.findtext("k:name", "", ns) for f in root.find("k:Document", ns).findall("k:Folder", ns)]
    assert any("Spring Collection Tank" in nm for nm in folders)
    assert any("Transmission Adduction Pipeline" in nm for nm in folders)
    assert any("Municipal Head / Balancing Tank" in nm for nm in folders)
    assert any("Distribution Pipes" in nm for nm in folders)
    assert "T_SPRING" in kml_raw and "P_ADDUCTION" in kml_raw and "T_HEAD" in kml_raw

    # Verify Tab 3 two-tank controls and Tab 6 two-tank audit card render with zero exceptions
    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception
    at.checkbox(key="two_tank_enabled").set_value(True).run()
    assert not at.exception
    at.session_state["active_run_dir"] = str(try2_run)
    at.run()
    assert not at.exception
    assert any("Two-Tank Supply Chain" in str(m.value) for m in at.markdown)


# ==============================================================================
# 21. UI/UX Redesign: Mode-Aware Tabs, Drainage-Only Flow, Sidebar & Executive Results
# ==============================================================================

def test_ui_redesign_mode_aware_tabs_and_drainage_only_flow(tmp_path: Path) -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Default Mode 1 mounts all 7 top-level workflow tabs (incl. Transmission Exe #1) and 5 readiness stages
    assert len(at.tabs) == 7
    assert len(at.session_state["global_readiness_stages"]) == 5

    # Customize fields on conditionally hidden tabs, then cycle Modes 1 -> 2 -> 3 -> 1
    at.number_input(key="demo_population").set_value(6400).run()
    at.selectbox(key="drain_system_type").select("stormwater").run()
    assert not at.exception

    at.segmented_control(key="execution_mode").set_value("Mode 2: Pressurized WDS Only (Module A)").run()
    assert not at.exception
    assert len(at.tabs) == 6

    at.segmented_control(key="execution_mode").set_value("Mode 3: Drainage Collector Only (Module B)").run()
    assert not at.exception
    assert len(at.tabs) == 4

    at.segmented_control(key="execution_mode").set_value("Mode 1: Full Integrated Water Cycle (A -> B)").run()
    assert not at.exception
    assert len(at.tabs) == 7
    assert int(at.session_state["demo_population"]) == 6400
    assert at.session_state["drain_system_type"] == "stormwater"

    # Run a standalone Mode 3 Drainage-Only workflow into tmp_path and inspect executive Results sub-tabs
    mode3_dir = tmp_path / "mode3_run"
    at.segmented_control(key="execution_mode").set_value("Mode 3: Drainage Collector Only (Module B)").run()
    at.session_state["proj_municipality"] = "Drainage Redesign City"
    at.session_state["output_dir_str"] = str(mode3_dir)
    at.run()
    assert not at.exception

    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception, f"Mode 3 drainage execution raised: {at.exception}"
    assert (mode3_dir / "master_summary.json").exists(), f"Missing master_summary.json: {at.session_state['last_run_error']}"
    assert (mode3_dir / "02_Report" / "drainage_summary.json").exists()

    # Mode 3 mounts 4 top-level tabs + 3 Results sub-tabs (Overview, Drainage, All exports) = 7 tabs
    assert len(at.tabs) == 7
    dl_keys = {dl.key for dl in at.download_button}
    btn_keys = {b.key for b in at.button}
    assert "dl_unified_zip" in dl_keys
    assert ("dl_google_earth_kmz" in dl_keys) or ("dl_google_earth_kmz_disabled" in btn_keys)


def test_ui_redesign_sidebar_yaml_import_and_tab6_executive_subtabs() -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Sidebar uniquely owns the YAML uploader
    sidebar_uploader_keys = [u.key for u in at.sidebar.file_uploader]
    assert "yaml_uploader" in sidebar_uploader_keys
    main_uploader_keys = [u.key for u in at.main.file_uploader]
    assert "yaml_uploader" not in main_uploader_keys

    # Reopen verified Mode 1 run and inspect Executive Summary + 5 Results sub-tabs
    altofonte_run = UI_DIR / "workspace_runs" / "altofonte_mode1_20261209_123254"
    assert altofonte_run.exists(), "Verified Altofonte Mode 1 run directory must exist"
    at.session_state["active_run_dir"] = str(altofonte_run)
    at.run()
    assert not at.exception

    # 7 top-level tabs (incl. Transmission Exe #1) + 5 Results sub-tabs = 12
    assert len(at.tabs) == 12
    dl_keys = {dl.key for dl in at.download_button}
    assert "dl_google_earth_kmz" in dl_keys
    assert "dl_unified_zip" in dl_keys
    assert any("Altofonte_WDS_Network.kmz" in str(cap.value) for cap in at.caption)
    assert at.button(key="btn_lock_baseline") is not None


# ==============================================================================
# 22. Bonaccorso et al. (2020) Tab 4 UI Controls, GEV/SAF/Preset & Advisories
# ==============================================================================

def test_tab4_bonaccorso_gev_presets_saf_celerity_and_advisories(tmp_path: Path) -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Switch to Mode 3 (Drainage-Only) and confirm clean location-agnostic defaults
    at.segmented_control(key="execution_mode").set_value("Mode 3: Drainage Collector Only (Module B)").run()
    assert not at.exception
    shadow = at.session_state["_persisted_widget_shadow"]
    assert (at.session_state["drain_sub_preset"] if "drain_sub_preset" in at.session_state else shadow["drain_sub_preset"]) == "custom"
    assert (at.session_state["drain_saf_preset"] if "drain_saf_preset" in at.session_state else shadow["drain_saf_preset"]) == "none"
    assert abs(float(at.session_state["drain_wave_celerity_factor"]) - 1.0) < 1e-6

    # Unlock Tab 4 IDF inputs, switch to gev_simple_scaling, select sicily_cw preset, set P60_med=18 (triggers domain warning), WOS SAF, wave_celerity=1.5
    at.button(key="btn_unlock_drain_idf_manual").click().run()
    assert not at.exception
    at.selectbox(key="drain_idf_mode").select("gev_simple_scaling").run()
    assert not at.exception

    at.selectbox(key="drain_sub_preset").select("sicily_cw").run()
    assert not at.exception
    assert abs(float(at.session_state["drain_beta1"]) - 0.31) < 1e-6
    assert abs(float(at.session_state["drain_beta2"]) - 0.037) < 1e-6

    at.number_input(key="drain_p60_med").set_value(18.0).run()
    at.selectbox(key="drain_saf_preset").select("wos_60min_fixed").run()
    at.number_input(key="drain_wave_celerity_factor").set_value(1.5).run()
    assert not at.exception
    assert abs(float(at.session_state["drain_saf_factor"]) - 1.114) < 1e-6

    # Execute Mode 3 drainage workflow and confirm Tab 6 + drainage_summary.json reflect GEV/preset/SAF/celerity/advisories
    out_dir = tmp_path / "tab4_bonaccorso_run"
    at.session_state["proj_municipality"] = "Generic Bonaccorso Basin"
    at.session_state["output_dir_str"] = str(out_dir)
    at.run()
    assert not at.exception

    at.button(key="btn_execute_workflow").click().run()
    assert not at.exception, f"Bonaccorso Mode 3 execution failed: {at.exception}"

    summary_p = out_dir / "02_Report" / "drainage_summary.json"
    assert summary_p.exists(), f"Missing drainage_summary.json: {at.session_state['last_run_error']}"
    summary = json.loads(summary_p.read_text(encoding="utf-8"))
    solved = summary["solved"]
    assert solved["wave_celerity_factor"] == 1.5
    assert solved["hydrology_provenance"]["idf_mode"] == "gev_simple_scaling"
    assert solved["hydrology_provenance"]["regional_preset"] == "sicily_cw"
    assert abs(solved["hydrology_provenance"]["saf_applied"] - 1.114) < 1e-4
    assert any(a["code"] == "SUBHOURLY_TC_BELOW_VALID_MIN" for a in solved["hydrology_advisories"])
    assert any("Hydrology domain advisories" in str(w.title or "") for w in at.warning)


def test_sidebar_lossless_wds_and_drainage_yaml_round_trip_and_export_visibility() -> None:
    import yaml
    from streamlit.testing.v1 import AppTest
    from state import apply_loaded_yaml_to_state, build_config_from_state

    at = AppTest.from_file(str(UI_DIR / "app.py"), default_timeout=90)
    at.run()
    assert not at.exception

    # Mode 1 exposes Drainage YAML export alongside WDS YAML export
    dl_keys_m1 = {dl.key for dl in at.sidebar.download_button}
    assert "dl_export_drainage_yaml" in dl_keys_m1

    # Mode 2 (WDS Only) hides Drainage YAML export
    at.segmented_control(key="execution_mode").set_value("Mode 2: Pressurized WDS Only (Module A)").run()
    assert not at.exception
    dl_keys_m2 = {dl.key for dl in at.sidebar.download_button}
    assert "dl_export_drainage_yaml" not in dl_keys_m2

    # Mode 3 (Drainage Only) restores Drainage YAML export
    at.segmented_control(key="execution_mode").set_value("Mode 3: Drainage Collector Only (Module B)").run()
    assert not at.exception
    dl_keys_m3 = {dl.key for dl in at.sidebar.download_button}
    assert "dl_export_drainage_yaml" in dl_keys_m3

    engine_dir = UI_DIR.parent / "WDS_Package_v2"

    # Hydrate WDS YAML with n_minus_1 and zoning.dem_vertical_uncertainty_m -> verify lossless state & rebuild
    wds_tpl = yaml.safe_load((engine_dir / "config_template.yaml").read_text(encoding="utf-8"))
    wds_tpl["zoning"]["dem_vertical_uncertainty_m"] = 0.65
    wds_tpl["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 6.0,
        "p_min_crit_m": 13.0,
        "n_minus_1_demand_basis": "Q_avg",
        "max_segment_length_m": 350.0,
        "top_k": 6,
        "critical_node_ids": ["J10"],
    }
    kind_a = apply_loaded_yaml_to_state(wds_tpl, state=at.session_state)
    assert kind_a == "wds"
    rebuilt_wds, _ = build_config_from_state(state=at.session_state)
    assert rebuilt_wds["zoning"]["dem_vertical_uncertainty_m"] == 0.65
    assert rebuilt_wds["n_minus_1"] == wds_tpl["n_minus_1"]

    # Hydrate Drainage YAML and re-run AppTest cleanly
    drain_tpl = yaml.safe_load((engine_dir / "drainage" / "drainage_config_template.yaml").read_text(encoding="utf-8"))
    drain_tpl["hydrology"]["idf_mode"] = "gev_simple_scaling"
    drain_tpl["hydrology"]["wave_celerity_factor"] = 1.5
    drain_tpl["hydrology"]["gev_simple_scaling"] = {
        "mu_1h_mm": 28.0,
        "sigma_1h_mm": 8.5,
        "xi_1h": 0.10,
        "return_period_yr": 15.0,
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
    kind_b = apply_loaded_yaml_to_state(drain_tpl, state=at.session_state)
    assert kind_b == "drainage"
    at.run()
    assert not at.exception
    assert at.session_state["drain_idf_mode"] == "gev_simple_scaling"
    assert abs(float(at.session_state["drain_wave_celerity_factor"]) - 1.5) < 1e-6
    assert at.session_state["drain_sub_preset"] == "sicily_cw"




