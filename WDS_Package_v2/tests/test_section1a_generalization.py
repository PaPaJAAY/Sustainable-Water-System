"""
test_section1a_generalization.py
================================
Comprehensive pytest suite verifying all Section 1A generalization requirements:
1. Complete removal of Altofonte-specific N-1 contingency functionality.
2. Data-driven elevation zoning (flat terrain -> 0 PRVs, zero unexplained margins,
   unreachable junction rejection, full zoning audit log).
3. Topology validation & multi-hop cross-zone bypass detection across [PIPES],
   [PUMPS], and [VALVES].
4. Auditable PRV calibration convergence, infeasibility detection, rollback,
   and CalibrationConvergenceError / best_candidate policies.
5. Physically safe pipe catalog validation (Di = De - 2s > 0), sizing basis
   (internal_bore vs nominal_bore), catalog_overflow_policy, and usable tank
   operating depth h_usable = h_max - h_min.
"""

from __future__ import annotations

import copy
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict

import json
import numpy as np
from PIL import Image, TiffImagePlugin
import pytest
import yaml

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from hydraulics_sizing import (
    analyze_pipe_catalog_multi_constraint,
    compute_engineering_sizing,
    compute_reservoir_siting_window,
    compute_tank_geometry,
    resolve_demographic_demands,
    size_feed_pipe,
    size_initial_network_pipes,
    synthesize_network_from_gis,
    validate_pipe_catalog,
    validate_projected_metric_crs,
    validate_project_inputs,
    wgs84_to_utm,
)
from network_remediator import (
    CalibrationConvergenceError,
    auto_cluster_zones_and_prvs,
    build_epanet_scenario_model,
    remediate_and_calibrate,
    validate_network_topology,
    verify_zero_parallel_bypass,
)
from solver_backends import EpanetBackend, locate_external_sources, parse_epanet_sources
from wds_engine import execute_pipeline


# ==============================================================================
# Fixtures: Purely Synthetic Generic Networks
# ==============================================================================

def _make_base_cfg() -> Dict[str, Any]:
    return {
        "project": {
            "title": "Synthetic Test City",
            "municipality": "Test City",
            "crs_epsg": "EPSG:32618",
            "author": "pytest",
        },
        "demographics": {
            "population": 5000,
            "per_capita_demand_lpd": 200.0,
            "peak_hourly_factor": 1.5,
            "min_hourly_factor": 0.5,
            "hourly_pattern_24h": [
                0.6, 0.55, 0.5, 0.55, 0.6, 0.7,
                0.9, 1.1, 1.2, 1.25, 1.3, 1.4,
                1.5, 1.35, 1.25, 1.2, 1.15, 1.15,
                1.2, 1.25, 1.05, 0.9, 0.8, 0.65,
            ],
        },
        "topology": {
            "starter_inp": "synthetic.inp",
            "source_reservoir_id": "SRC1",
            "tank_id": "TK1",
            "inflow_node_id": "IN1",
            "primary_feed_pipe_id": "L1",
        },
        "source_and_storage": {
            "spring_inflow_lps": round((5000 * 200.0) / 86400.0, 4),
            "source_yield_basis": "measured_spring_gauge",
            "eps_convert_reservoir_to_tank": True,
            "tank_bottom_elev_m": 130.0,
            "tank_h_min_m": 0.5,
            "tank_h_max_m": 4.0,
            "tank_init_level_m": 2.25,
            "initial_level_basis": "operational_midnight_setpoint",
            "tank_h_min_head_m": 133.0,
            "tank_h_max_head_m": 134.0,
            "firefighting": {
                "n_hydrants": 2,
                "flow_per_hydrant_lps": 10.0,
                "combined_flow": False,
                "duration_hours": 2.0,
            },
            "emergency_reserve_hours": 8.0,
        },
        "pipes": {
            "headloss_formula": "H-W",
            "baseline_roughness": 100.0,
            "remediated_roughness": 120.0,
            "aging_roughness_mm": 1.5,
            "design_velocity_mps": 1.2,
            "sizing_basis": "internal_bore",
            "catalog_overflow_policy": "error",
            "material_table": [
                {"dn": 100, "de_mm": 110.0, "s_mm": 5.0, "material": "HDPE"},
                {"dn": 150, "de_mm": 160.0, "s_mm": 6.0, "material": "HDPE"},
                {"dn": 200, "de_mm": 219.1, "s_mm": 4.0, "material": "Steel"},
                {"dn": 250, "de_mm": 273.0, "s_mm": 4.0, "material": "Steel"},
            ],
            "pipe_upgrades": {},
        },
        "criteria": {
            "p_min_m": 15.0,
            "p_max_m": 50.0,
            "delta_h_max_m": 15.0,
            "v_max_mps": 2.0,
            "u_sc_mps": 0.23,
            "eps_recovery_tol_m": 0.02,
            "swmm_continuity_tol_pct": 1.0,
        },
        "zoning": {
            "mode": "auto",
            "headloss_margin_m": 0.0,
            "pressure_buffer_m": 0.0,
            "zones": [],
            "prvs": [],
        },
        "calibration": {
            "max_iterations": 10,
            "stagnation_limit": 3,
            "non_convergence_policy": "error",
        },
    }


def _make_flat_model() -> Dict[str, Any]:
    return {
        "title": "Flat Network",
        "junctions": {
            "A1": {"elev": 100.0, "demand": 5.0, "pattern": ""},
            "A2": {"elev": 100.0, "demand": 5.0, "pattern": ""},
            "A3": {"elev": 100.0, "demand": 5.0, "pattern": ""},
        },
        "reservoirs": {"SRC1": {"head": 133.5, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "L1": {"node1": "SRC1", "node2": "A1", "length": 200.0, "diameter": 200.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "L2": {"node1": "A1", "node2": "A2", "length": 200.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "L3": {"node1": "A2", "node2": "A3", "length": 200.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "curves": {},
        "controls": [],
        "patterns": {},
        "times": {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
        "coordinates": {"SRC1": (0.0, 0.0), "A1": (100.0, 0.0), "A2": (200.0, 0.0), "A3": (300.0, 0.0)},
        "vertices": {},
    }


# ==============================================================================
# 1. N-1 Contingency Removal Verification
# ==============================================================================

def test_no_n1_contingency_references_in_codebase_or_configs() -> None:
    pattern = re.compile(r"N1_Contingency|n1_closed_pipe|n1_standby_prv|select_default_n1_contingency|zoning_and_contingency", re.I)
    targets = (
        list(ENGINE_DIR.glob("*.py"))
        + list(ENGINE_DIR.glob("*.yaml"))
        + list(ENGINE_DIR.glob("*.md"))
    )
    hits = []
    for fpath in targets:
        if fpath.name == Path(__file__).name:
            continue
        txt = fpath.read_text(encoding="utf-8", errors="ignore")
        if pattern.search(txt):
            hits.append(str(fpath))
    assert hits == [], f"Found residual N-1 contingency references in: {hits}"


def test_n1_scenario_rejected_by_model_builder() -> None:
    cfg = _make_base_cfg()
    model = _make_flat_model()
    sizing = compute_engineering_sizing(cfg, model)
    with pytest.raises(ValueError, match="Unsupported scenario"):
        build_epanet_scenario_model(cfg, sizing, model, "N1_Contingency", [], {})


# ==============================================================================
# 2. Tank Usable Operating Depth & Pipe Catalog Physical Validation
# ==============================================================================

def test_tank_sizing_strictly_uses_usable_depth_hmax_minus_hmin() -> None:
    cfg = _make_base_cfg()
    model = _make_flat_model()
    validate_project_inputs(cfg, model)
    sizing = compute_engineering_sizing(cfg, model)

    h_usable = cfg["source_and_storage"]["tank_h_max_m"] - cfg["source_and_storage"]["tank_h_min_m"]
    assert sizing["tank_h_usable_m"] == pytest.approx(h_usable, rel=1e-4)
    expected_area = sizing["v_tot_m3"] / h_usable
    assert sizing["tank_area_m2"] == pytest.approx(expected_area, abs=0.05)
    assert sizing["dead_storage_m3"] == pytest.approx(expected_area * cfg["source_and_storage"]["tank_h_min_m"], abs=0.1)
    assert sizing["gross_tank_vol_m3"] == pytest.approx(sizing["v_tot_m3"] + sizing["dead_storage_m3"], abs=0.1)
    assert cfg["source_and_storage"]["tank_h_min_m"] <= sizing["tank_init_level_m"] <= cfg["source_and_storage"]["tank_h_max_m"]


def test_tank_invalid_depths_and_init_level_rejected() -> None:
    cfg = _make_base_cfg()
    model = _make_flat_model()
    cfg["source_and_storage"]["tank_h_min_m"] = 4.0
    cfg["source_and_storage"]["tank_h_max_m"] = 4.0
    with pytest.raises(ValueError, match="strictly greater"):
        validate_project_inputs(cfg, model)

    cfg2 = _make_base_cfg()
    cfg2["source_and_storage"]["tank_init_level_m"] = 3.99  # causes EPS overflow above 4.0 m
    validate_project_inputs(cfg2, model)
    with pytest.raises(ValueError, match="non-emptying / non-overflow"):
        compute_engineering_sizing(cfg2, model)


def test_pipe_catalog_rejects_invalid_internal_bore_and_overflow() -> None:
    # Di = De - 2*s <= 0
    bad_cat = [{"dn": 100, "de_mm": 100.0, "s_mm": 50.0, "material": "BadPipe"}]
    with pytest.raises(ValueError, match="physically invalid internal bore"):
        validate_pipe_catalog(bad_cat)

    # Duplicate DN
    dup_cat = [
        {"dn": 100, "de_mm": 110.0, "s_mm": 5.0, "material": "HDPE"},
        {"dn": 100, "de_mm": 115.0, "s_mm": 5.0, "material": "Steel"},
    ]
    with pytest.raises(ValueError, match="duplicate nominal diameter"):
        validate_pipe_catalog(dup_cat)

    # Catalog overflow: tiny catalog vs large demand -> error by default, warn when configured
    cfg = _make_base_cfg()
    cfg["demographics"]["population"] = 50000
    cfg["source_and_storage"]["spring_inflow_lps"] = round((50000 * 200.0) / 86400.0, 4)
    cfg["pipes"]["material_table"] = [{"dn": 100, "de_mm": 110.0, "s_mm": 5.0, "material": "HDPE"}]
    model = _make_flat_model()
    with pytest.raises(ValueError, match="Pipe catalog overflow"):
        compute_engineering_sizing(cfg, model)

    cfg["pipes"]["catalog_overflow_policy"] = "warn"
    sizing_warn = compute_engineering_sizing(cfg, model)
    assert sizing_warn["p1_sizing"]["catalog_overflow"] is True


def test_sizing_basis_internal_bore_vs_nominal_bore() -> None:
    cfg = _make_base_cfg()
    # Set flow so D_calc sits between Di(DN150)=148.0 mm and DN=150.0 mm
    # D_calc = 149.0 mm at V_design=1.2 -> Q_peak = 1.2 * pi * (0.149)^2 / 4 = 0.02092 m3/s = 20.92 L/s
    cfg["demographics"]["population"] = 6025
    cfg["demographics"]["per_capita_demand_lpd"] = 200.0
    cfg["demographics"]["peak_hourly_factor"] = 1.5
    cfg["source_and_storage"]["spring_inflow_lps"] = round((6025 * 200.0) / 86400.0, 4)
    model = _make_flat_model()

    cfg["pipes"]["sizing_basis"] = "internal_bore"
    s_di = compute_engineering_sizing(cfg, model)
    assert s_di["p1_sizing"]["dn_mm"] == 200.0  # Di(150)=148 < 149 -> must pick DN200!

    cfg["pipes"]["sizing_basis"] = "nominal_bore"
    s_dn = compute_engineering_sizing(cfg, model)
    assert s_dn["p1_sizing"]["dn_mm"] == 150.0  # DN(150)=150 >= 149 -> picks DN150


# ==============================================================================
# 3. Data-Driven Zoning, Flat Terrain & Disconnected Component Rejection
# ==============================================================================

def test_flat_terrain_produces_single_zone_and_zero_prvs() -> None:
    cfg = _make_base_cfg()
    model = _make_flat_model()
    zones, prvs, audit = auto_cluster_zones_and_prvs(cfg, model)
    assert len(zones) == 1
    assert len(prvs) == 0
    assert audit["headloss_margin_m"] == 0.0
    assert audit["pressure_buffer_m"] == 0.0


def test_disconnected_junction_raises_clear_error() -> None:
    cfg = _make_base_cfg()
    model = _make_flat_model()
    model["junctions"]["ISLAND"] = {"elev": 95.0, "demand": 1.0, "pattern": ""}
    topo = validate_network_topology(model)
    assert topo["valid"] is False
    assert "ISLAND" in topo["disconnected_junctions"]
    with pytest.raises(ValueError, match="ISLAND"):
        auto_cluster_zones_and_prvs(cfg, model)


# ==============================================================================
# 4. Multi-Hop Cross-Zone Bypass Detection Across [PIPES], [PUMPS], [VALVES]
# ==============================================================================

def test_multihop_cross_zone_bypass_via_unzoned_node_and_tcv_detected() -> None:
    model = _make_flat_model()
    # Zone 1: A1; Zone 2: A3; A2 is unzoned intermediate node with a TCV valve into A3
    model["valves"]["V_BYP"] = {
        "node1": "A2",
        "node2": "A3",
        "diameter": 150.0,
        "type": "TCV",
        "setting": 0.0,
        "minor_loss": 0.0,
    }
    del model["pipes"]["L3"]  # No direct pipe A2->A3; only through TCV valve!
    zones = [
        {"name": "Zone 1", "junctions": ["A1"]},
        {"name": "Zone 2", "junctions": ["A3"]},
    ]
    audit = verify_zero_parallel_bypass(model, zones)
    assert audit["passed"] is False
    assert len(audit["bypass_paths"]) == 1
    assert audit["bypass_paths"][0]["nodes"] == ["A1", "A2", "A3"]
    assert len(audit["unverifiable_links"]) == 1


# ==============================================================================
# 5. Calibration Infeasibility, Convergence Error & Best-Candidate Rollback
# ==============================================================================

def test_infeasible_single_zone_raises_calibration_error_or_returns_best_candidate(tmp_path: Path) -> None:
    cfg = _make_base_cfg()
    # Two nodes in the SAME manual zone with 60 m elevation difference > (50 - 15 = 35 m) -> physically impossible
    model = _make_flat_model()
    model["junctions"]["A1"]["elev"] = 120.0
    model["junctions"]["A2"]["elev"] = 100.0
    model["junctions"]["A3"]["elev"] = 60.0
    model["reservoirs"]["SRC1"]["head"] = 160.0
    cfg["source_and_storage"]["tank_bottom_elev_m"] = 156.0
    cfg["source_and_storage"]["tank_h_min_head_m"] = 160.0
    cfg["source_and_storage"]["tank_h_max_head_m"] = 160.5
    cfg["zoning"] = {
        "mode": "manual",
        "zones": [{"name": "Zone 1", "target_hgl_m": 140.0, "junctions": ["A1", "A2", "A3"]}],
        "prvs": [{"id": "PRV1", "pipe_id": "L1", "upstream_node": "SRC1", "downstream_node": "A1", "dummy_node": "L1_V", "diameter_mm": 200, "setting_m": 20.0}],
    }
    sizing = compute_engineering_sizing(cfg, model)
    ep_prov = parse_epanet_sources(locate_external_sources())
    ep_backend = EpanetBackend(ep_prov)

    # Default policy ("error") must raise CalibrationConvergenceError
    cfg["calibration"]["non_convergence_policy"] = "error"
    with pytest.raises(CalibrationConvergenceError):
        remediate_and_calibrate(cfg, sizing, model, ep_backend, tmp_path, auto_calibrate=True)

    # Explicit "best_candidate" policy must return CONVERGENCE_FAILED with diagnostics
    cfg["calibration"]["non_convergence_policy"] = "best_candidate"
    res = remediate_and_calibrate(cfg, sizing, model, ep_backend, tmp_path, auto_calibrate=True)
    assert res["calibration_summary"]["convergence_status"] == "CONVERGENCE_FAILED"
    assert res["calibration_summary"]["final_violations"] > 0


# ==============================================================================
# 6. Raw GIS Network Synthesis, DEM Sampling & Mathematical Initial Pipe Sizing
# ==============================================================================

def _write_test_geotiff(tif_path: Path, arr: np.ndarray, xmin: float, ymax: float, dx: float, dy: float) -> None:
    """Write a standard north-up float32 GeoTIFF with ModelPixelScaleTag (33550) & ModelTiepointTag (33922)."""
    img = Image.fromarray(arr.astype(np.float32), mode="F")
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    ifd[33550] = (float(dx), float(dy), 0.0)
    ifd[33922] = (0.0, 0.0, 0.0, float(xmin), float(ymax), 0.0)
    img.save(tif_path, format="TIFF", tiffinfo=ifd)


def test_projected_metric_crs_rejects_geographic_epsg4326() -> None:
    with pytest.raises(ValueError, match="geographic lat/lon CRS"):
        validate_projected_metric_crs("EPSG:4326")
    info = validate_projected_metric_crs("EPSG:32633")
    assert info["is_utm"] is True
    assert info["utm_zone"] == 33
    assert info["hemisphere"] == "N"

    # WGS84 (15.0 E, 0.0 N) lies on UTM 33N central meridian -> Easting == 500,000 m, Northing == 0 m
    e, n = wgs84_to_utm(15.0, 0.0, 32633)
    assert abs(e - 500_000.0) < 0.05
    assert abs(n - 0.0) < 0.05


def test_gis_synthesis_from_geojson_and_geotiff_with_3d_lengths_and_initial_sizing(tmp_path: Path) -> None:
    # Create a 5x5 GeoTIFF DEM covering X=[500000, 501000], Y=[4200000, 4201000] (dx=dy=200 m)
    # Linear planar slope: z(x) drops smoothly eastward from 120 m down to 60 m
    cols = np.arange(5, dtype=np.float32)
    # Pixel centers at x = 500100, 500300, 500500, 500700, 500900
    elev_row = 120.0 - 0.06 * (cols * 200.0 + 100.0)
    dem_grid = np.tile(elev_row, (5, 1))
    tif_path = tmp_path / "dem.tif"
    _write_test_geotiff(tif_path, dem_grid, xmin=500000.0, ymax=4201000.0, dx=200.0, dy=200.0)

    # Write explicit demand nodes CSV with spatial weights
    nodes_csv = tmp_path / "nodes.csv"
    nodes_csv.write_text(
        "node_id,easting,northing,weight\n"
        "J1,500300.0,4200500.0,100\n"
        "J2,500500.0,4200500.0,200\n"
        "J3,500700.0,4200500.0,300\n",
        encoding="utf-8",
    )

    # Write GeoJSON street polylines (P2 has an L-shaped detour adding real polyline length!)
    streets_geojson = tmp_path / "streets.geojson"
    streets_geojson.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"link_id": "P_FEED", "from_node": "R1", "to_node": "J1"},
                    "geometry": {"type": "LineString", "coordinates": [[500100.0, 4200500.0], [500300.0, 4200500.0]]},
                },
                {
                    "type": "Feature",
                    "properties": {"link_id": "P2", "from_node": "J1", "to_node": "J2"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[500300.0, 4200500.0], [500400.0, 4200600.0], [500500.0, 4200500.0]],
                    },
                },
                {
                    "type": "Feature",
                    "properties": {"link_id": "P3", "from_node": "J2", "to_node": "J3"},
                    "geometry": {"type": "LineString", "coordinates": [[500500.0, 4200500.0], [500700.0, 4200500.0]]},
                },
            ],
        }),
        encoding="utf-8",
    )

    cfg = _make_base_cfg()
    cfg["project"]["crs_epsg"] = "EPSG:32633"
    cfg["demographics"]["population"] = 6000
    cfg["demographics"]["per_capita_demand_lpd"] = 200.0
    cfg["demographics"]["peak_hourly_factor"] = 1.5  # Q_h,max = 20.8333 L/s
    cfg["pipes"]["design_velocity_mps"] = 1.2
    cfg["pipes"]["sizing_basis"] = "internal_bore"
    cfg["source_and_storage"]["tank_h_min_head_m"] = 135.0
    cfg["source_and_storage"]["tank_h_max_head_m"] = 136.0
    cfg["topology"] = {
        "input_mode": "gis_synthesis",
        "gis_synthesis": {
            "nodes_file": str(nodes_csv),
            "links_file": str(streets_geojson),
            "dem_file": str(tif_path),
            "sources": [{"id": "R1", "x": 500100.0, "y": 4200500.0, "elev_m": None, "min_head_m": 135.0, "max_head_m": 136.0}],
            "tank_site": {"id": "T1", "x": 500100.0, "y": 4200500.0, "z_min_m": None},
            "snap_tolerance_m": 2.0,
            "use_3d_length": True,
            "sinuosity_factor": 1.0,
            "demand_allocation_method": "proportional_weights",
        },
        "tank_id": "T1",
        "inflow_node_id": "INFLOW_NODE",
    }

    model, audit = synthesize_network_from_gis(cfg)

    # 1. Exact GeoTIFF bilinear elevations verified
    assert abs(model["junctions"]["J1"]["elev"] - (120.0 - 0.06 * 300.0)) < 0.05
    assert abs(model["junctions"]["J2"]["elev"] - (120.0 - 0.06 * 500.0)) < 0.05
    assert abs(model["junctions"]["J3"]["elev"] - (120.0 - 0.06 * 700.0)) < 0.05
    assert abs(audit["tank_site"]["z_min_m"] - (120.0 - 0.06 * 100.0)) < 0.05

    # 2. Polyline 3D length on P2 (two diagonal legs of sqrt(100^2+100^2) each = 282.84 m + 12 m drop -> ~283.10 m)
    expected_p2_2d = 2.0 * math.hypot(100.0, 100.0)
    expected_p2_3d = math.hypot(expected_p2_2d, 12.0)
    assert abs(model["pipes"]["P2"]["length"] - expected_p2_3d) < 0.1
    assert len(model["vertices"]["P2"]) == 1  # Preserved intermediate street vertex

    # 3. Mathematical proportional demand sum == Q_h,max
    q_h_max = (6000 * 200.0 / 86400.0) * 1.5
    assert abs(sum(j["demand"] for j in model["junctions"].values()) - q_h_max) < 1e-3

    # 4. Spanning-tree cumulative flow & continuity equation D_calc = sqrt(4*Q / (pi*v_design))
    by_pid = {r["pipe_id"]: r for r in audit["initial_pipe_sizing"]["pipes"]}
    assert abs(by_pid["P_FEED"]["design_flow_lps"] - q_h_max) < 0.01
    assert abs(by_pid["P3"]["design_flow_lps"] - (q_h_max * 300.0 / 600.0)) < 0.01
    # P_FEED carries full Q_h,max (~20.833 L/s) -> D_calc = 148.67 mm -> Di(DN150)=148 < 148.67 -> picks DN200 (Di=211.1 mm)
    assert by_pid["P_FEED"]["dn_mm"] == 200.0
    assert by_pid["P_FEED"]["modeled_diameter_mm"] == 211.1
    # P3 carries half flow (~10.417 L/s) -> D_calc = 105.13 mm -> Di(DN150)=148 >= 105.13 > Di(DN100)=100 -> picks DN150
    assert by_pid["P3"]["dn_mm"] == 150.0


def test_gis_synthesis_auto_extracts_osm_intersections_and_applies_sinuosity(tmp_path: Path) -> None:
    # A. Street-only GeoJSON with T-junction (no nodes_file!) -> auto-extract intersections & split T-junction
    streets_geojson = tmp_path / "osm_t.geojson"
    streets_geojson.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"id": "MAIN_ST"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[500000.0, 4200000.0], [500200.0, 4200000.0], [500400.0, 4200000.0]],
                    },
                },
                {
                    "type": "Feature",
                    "properties": {"id": "SIDE_ST"},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[500200.0, 4200000.0], [500200.0, 4200200.0]],
                    },
                },
            ],
        }),
        encoding="utf-8",
    )

    dem_pts = [
        (499800.0, 4199800.0, 100.0),
        (500600.0, 4199800.0, 100.0),
        (500600.0, 4200400.0, 100.0),
        (499800.0, 4200400.0, 100.0),
    ]
    cfg = _make_base_cfg()
    cfg["project"]["crs_epsg"] = "EPSG:32633"
    cfg["topology"] = {
        "input_mode": "gis_synthesis",
        "gis_synthesis": {
            "nodes_file": None,  # Auto-extract street intersections!
            "links_file": str(streets_geojson),
            "dem_points": dem_pts,
            "sources": [{"id": "SRC1", "x": 499900.0, "y": 4200000.0, "min_head_m": 133.5, "max_head_m": 134.0}],
            "tank_site": {"id": "TK1", "x": 499900.0, "y": 4200000.0, "z_min_m": 130.0},
            "snap_tolerance_m": 2.0,
            "use_3d_length": True,
            "sinuosity_factor": 1.0,
            "demand_allocation_method": "proportional_weights",
        },
        "tank_id": "TK1",
        "inflow_node_id": "IN1",
    }

    model, audit = synthesize_network_from_gis(cfg)
    assert audit["node_extraction_mode"] == "auto_extracted_street_intersections"
    assert audit["demand_allocation_method"] == "incident_pipe_length"
    # MAIN_ST split into 2 segments at T-junction + SIDE_ST + 1 auto-synthesized feed pipe = 4 pipes, 4 junctions
    assert audit["junction_count"] == 4
    assert audit["pipe_count"] == 4
    assert len(audit["synthesized_feed_links"]) == 1

    # B. Straight node-pair edges CSV with explicit sinuosity_factor = 1.15
    edges_csv = tmp_path / "osm_edges.csv"
    edges_csv.write_text("link_id,from_node,to_node\nE1,SRC1,N1\nE2,N1,N2\n", encoding="utf-8")
    cfg2 = copy.deepcopy(cfg)
    cfg2["topology"]["gis_synthesis"].update({
        "nodes": [
            {"id": "N1", "x": 500000.0, "y": 4200000.0, "weight": 1.0},
            {"id": "N2", "x": 500200.0, "y": 4200000.0, "weight": 1.0},
        ],
        "links_file": str(edges_csv),
        "sinuosity_factor": 1.15,
    })
    model2, audit2 = synthesize_network_from_gis(cfg2)
    # Straight Euclidean distance N1->N2 is 200.0 m -> with sinuosity 1.15 must equal 230.0 m
    assert abs(model2["pipes"]["E2"]["length"] - 230.0) < 0.05
    ref_e2 = next(r for r in audit2["pipe_refinement"] if r["pipe_id"] == "E2")
    assert ref_e2["sinuosity_applied"] == 1.15
    assert ref_e2["length_method"] == "euclidean_3d_x_sinuosity"


def test_gis_synthesis_halts_on_out_of_dem_coverage_disconnected_and_duplicates() -> None:
    dem_pts = [
        (500000.0, 4200000.0, 100.0),
        (500500.0, 4200000.0, 100.0),
        (500500.0, 4200500.0, 100.0),
        (500000.0, 4200500.0, 100.0),
    ]
    base_cfg = _make_base_cfg()
    base_cfg["project"]["crs_epsg"] = "EPSG:32633"
    base_cfg["topology"] = {
        "input_mode": "gis_synthesis",
        "gis_synthesis": {
            "nodes": [
                {"id": "J1", "x": 500200.0, "y": 4200200.0, "weight": 1.0},
                {"id": "J_OUT", "x": 501500.0, "y": 4200200.0, "weight": 1.0},  # Outside DEM!
            ],
            "links": [
                {"id": "P1", "from_node": "SRC1", "to_node": "J1"},
                {"id": "P2", "from_node": "J1", "to_node": "J_OUT"},
            ],
            "dem_points": dem_pts,
            "sources": [{"id": "SRC1", "x": 500100.0, "y": 4200200.0, "min_head_m": 133.5, "max_head_m": 134.0}],
            "tank_site": {"id": "TK1", "x": 500100.0, "y": 4200200.0, "z_min_m": 130.0},
        },
        "tank_id": "TK1",
        "inflow_node_id": "IN1",
    }

    # 1. Node outside DEM convex hull must halt clearly
    with pytest.raises(ValueError, match="DEM ELEVATION COVERAGE FAILURE"):
        synthesize_network_from_gis(copy.deepcopy(base_cfg))

    # 2. Disconnected subgraph must halt clearly
    cfg_disc = copy.deepcopy(base_cfg)
    cfg_disc["topology"]["gis_synthesis"]["nodes"] = [
        {"id": "J1", "x": 500200.0, "y": 4200200.0, "weight": 1.0},
        {"id": "J_ISO", "x": 500400.0, "y": 4200400.0, "weight": 1.0},
    ]
    cfg_disc["topology"]["gis_synthesis"]["links"] = [
        {"id": "P1", "from_node": "SRC1", "to_node": "J1"},
    ]
    with pytest.raises(ValueError, match="Disconnected subgraph"):
        synthesize_network_from_gis(cfg_disc)

    # 3. Duplicate identical alignment segments must halt clearly
    cfg_dup = copy.deepcopy(base_cfg)
    cfg_dup["topology"]["gis_synthesis"]["nodes"] = [
        {"id": "J1", "x": 500200.0, "y": 4200200.0, "weight": 1.0},
        {"id": "J2", "x": 500350.0, "y": 4200200.0, "weight": 1.0},
    ]
    cfg_dup["topology"]["gis_synthesis"]["links"] = [
        {"id": "P1", "from_node": "SRC1", "to_node": "J1"},
        {"id": "P2A", "from_node": "J1", "to_node": "J2"},
        {"id": "P2B", "from_node": "J2", "to_node": "J1"},
    ]
    with pytest.raises(ValueError, match="Duplicate street/pipe segment"):
        synthesize_network_from_gis(cfg_dup)

    # 4. Catalog overflow during mathematical initial sizing must halt under 'error' and warn under 'warn'
    cfg_ovf = copy.deepcopy(base_cfg)
    cfg_ovf["topology"]["gis_synthesis"]["nodes"] = [
        {"id": "J1", "x": 500200.0, "y": 4200200.0, "weight": 1.0},
    ]
    cfg_ovf["topology"]["gis_synthesis"]["links"] = [
        {"id": "P1", "from_node": "SRC1", "to_node": "J1"},
    ]
    cfg_ovf["demographics"]["population"] = 250000
    cfg_ovf["pipes"]["catalog_overflow_policy"] = "error"
    with pytest.raises(ValueError, match="Pipe catalog overflow"):
        synthesize_network_from_gis(copy.deepcopy(cfg_ovf))

    cfg_ovf["pipes"]["catalog_overflow_policy"] = "warn"
    _, ovf_audit = synthesize_network_from_gis(cfg_ovf)
    assert ovf_audit["initial_pipe_sizing"]["overflow_count"] == 1


def test_gis_synthesis_full_end_to_end_pipeline_epanet_and_swmm(tmp_path: Path) -> None:
    """Verify full 4-stage pipeline from raw GIS (ZERO .inp file) through EPANET 2.2, PRV calibration & EPA SWMM 5.2."""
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
                    "geometry": {"type": "LineString", "coordinates": [[500200.0, 4200500.0], [500325.0, 4200540.0], [500450.0, 4200500.0]]},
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

    cfg = _make_base_cfg()
    cfg["project"]["municipality"] = "Raw GIS Verification City"
    cfg["project"]["crs_epsg"] = "EPSG:32633"
    cfg["data_provenance"] = {"crs": {"epsg": "EPSG:32633", "source": "pyproj_verified"}}
    cfg["source_and_storage"]["tank_bottom_elev_m"] = 132.0
    cfg["source_and_storage"]["tank_h_min_head_m"] = 135.3
    cfg["source_and_storage"]["tank_h_max_head_m"] = 136.0
    cfg["topology"] = {
        "input_mode": "gis_synthesis",
        "gis_synthesis": {
            "nodes_file": str(nodes_csv),
            "links_file": str(streets_geojson),
            "dem_file": str(dem_csv),
            "sources": [{"id": "R1", "x": 500000.0, "y": 4200500.0, "min_head_m": 135.3, "max_head_m": 136.0}],
            "tank_site": {"id": "T1", "x": 500000.0, "y": 4200500.0, "z_min_m": 132.0},
            "snap_tolerance_m": 2.0,
            "use_3d_length": True,
            "sinuosity_factor": 1.0,
            "demand_allocation_method": "proportional_weights",
        },
        "tank_id": "T1",
        "inflow_node_id": "INFLOW_NODE",
    }

    out_dir = tmp_path / "gis_e2e_run"
    qa_json = execute_pipeline(cfg, out_dir=out_dir, auto_calibrate=True, auto_upsize=True)

    assert qa_json["topology_mode"] == "gis_synthesis"
    assert qa_json["synthesis_audit"] is not None
    assert qa_json["qa"]["calibration_status"] == "CONVERGED"
    assert qa_json["qa"]["bypass_audit_passed"] is True
    assert qa_json["qa"]["remediated_peak_violations"] == 0
    assert qa_json["qa"]["remediated_min_violations"] == 0
    assert qa_json["qa"]["eps_recovery_pass"] is True
    assert qa_json["qa"]["swmm_continuity_pass"] is True
    assert qa_json["data_provenance"]["crs"]["epsg"] == "EPSG:32633"
    assert (out_dir / "00_Engine_and_Config" / "gis_synthesis_audit.json").exists()
    assert (out_dir / "04_Report" / "WDS_Technical_Report.md").exists()
    assert (out_dir / "04_Report" / "WDS_Technical_Report.docx").exists()
    assert (out_dir / "04_Report" / "WDS_Technical_Report.xlsx" if False else (out_dir / "04_Report" / "WDS_Hydraulic_Audit.xlsx")).exists()
    assert len(list((out_dir / "03_Figures").glob("*.png"))) == 5
    assert (out_dir / "03_Figures" / "05_wds_longitudinal_hgl_profile.png").exists()
    assert len(qa_json["wds_hgl_profile"]["stations"]) >= 2


# ==============================================================================
# 7. Gravity vs. Pumped Transmission & Structural Tank Geometry (Part 1)
# ==============================================================================

def test_feed_pipe_gravity_mode_vs_pumped_mode_tdh_and_power() -> None:
    cfg = _make_base_cfg()
    cfg["pipes"]["headloss_formula"] = "H-W"
    cfg["pipes"]["remediated_roughness"] = 120.0
    cfg["pipes"]["aging_roughness_mm"] = 1.5
    cfg["pipes"]["minor_loss_k"] = 2.5
    cfg["source_and_storage"]["pump_efficiency"] = 0.75
    cfg["source_and_storage"]["tank_bottom_elev_m"] = 130.0
    cfg["source_and_storage"]["tank_h_max_m"] = 4.0  # H_tank,top = 134.0 m

    q_lps = 20.0
    pipe_len_m = 500.0

    # A. Gravity Mode: H_source (160.0 m) > H_tank,top (134.0 m)
    g_res = size_feed_pipe(cfg, q_design_lps=q_lps, pipe_length_m=pipe_len_m, pipe_id="P_GRAV", source_head_m=160.0)
    assert g_res["transmission_mode"] == "gravity"
    assert g_res["pump_required"] is False
    assert g_res["pump_head_m"] == 0.0
    assert g_res["pump_power_kw"] == 0.0
    assert g_res["delta_h_avail_m"] == 26.0
    assert g_res["dh_p1_rough_m"] > 0.0
    assert g_res["gravity_head_margin_aged_m"] is not None

    # B. Pumped Mode: H_source (100.0 m) <= H_tank,top (134.0 m) -> static lift = 34.0 m
    p_res = size_feed_pipe(cfg, q_design_lps=q_lps, pipe_length_m=pipe_len_m, pipe_id="P_PUMP", source_head_m=100.0)
    assert p_res["transmission_mode"] == "pumped"
    assert p_res["pump_required"] is True
    assert p_res["static_lift_m"] == 34.0
    assert p_res["dh_clean_m"] > 0.0
    assert p_res["dh_minor_m"] > 0.0
    assert p_res["dh_p1_rough_m"] > p_res["dh_clean_m"]
    assert abs(p_res["pump_head_m"] - (34.0 + p_res["dh_clean_m"] + p_res["dh_minor_m"])) < 0.01
    assert abs(p_res["pump_head_aged_m"] - (34.0 + p_res["dh_p1_rough_m"] + p_res["dh_minor_m"])) < 0.01

    expected_hyd_kw = (1000.0 * 9.81 * (q_lps / 1000.0) * p_res["pump_head_m"]) / 1000.0
    expected_shaft_kw = expected_hyd_kw / 0.75
    assert abs(p_res["pump_hyd_power_kw"] - expected_hyd_kw) < 0.02
    assert abs(p_res["pump_power_kw"] - expected_shaft_kw) < 0.02
    assert p_res["pump_power_aged_kw"] > p_res["pump_power_kw"]

    # Boundary case H_source == H_tank,top must also trigger pumped mode (zero static lift + friction/minor TDH)
    eq_res = size_feed_pipe(cfg, q_design_lps=q_lps, pipe_length_m=pipe_len_m, pipe_id="P_EQ", source_head_m=134.0)
    assert eq_res["transmission_mode"] == "pumped"
    assert eq_res["pump_required"] is True
    assert eq_res["static_lift_m"] == 0.0
    assert eq_res["pump_head_m"] > 0.0


def test_structural_tank_geometry_circular_and_rectangular_compartments() -> None:
    area = 120.0

    # 1. Default circular (n=1)
    g_circ = compute_tank_geometry(area)
    assert g_circ["shape"] == "circular"
    assert g_circ["compartments"] == 1
    assert abs(g_circ["equivalent_diam_m"] - math.sqrt(4.0 * area / math.pi)) < 1e-2

    # 2. Rectangular optimal_wall with n=1 (safely handles n=1 -> L/l = 2*1/(1+1) = 1.0 square)
    g_rect1 = compute_tank_geometry(area, {"shape": "rectangular", "compartments": 1, "aspect_ratio_mode": "optimal_wall"})
    assert g_rect1["shape"] == "rectangular"
    assert g_rect1["length_to_width_ratio"] == 1.0
    assert abs(g_rect1["width_l_m"] - math.sqrt(area)) < 1e-2
    assert abs(g_rect1["length_L_m"] - math.sqrt(area)) < 1e-2
    assert abs(g_rect1["width_l_m"] * g_rect1["length_L_m"] - area) < 0.05

    # 3. Rectangular optimal_wall with n=2 -> L/l = 2*2/(2+1) = 4/3
    g_rect2 = compute_tank_geometry(area, {"shape": "rectangular", "compartments": 2, "aspect_ratio_mode": "optimal_wall"})
    assert abs(g_rect2["length_to_width_ratio"] - (4.0 / 3.0)) < 1e-3
    assert abs((g_rect2["length_L_m"] / g_rect2["width_l_m"]) - (4.0 / 3.0)) < 1e-2
    assert abs(g_rect2["width_l_m"] * g_rect2["length_L_m"] - area) < 0.05

    # 4. Rectangular explicit aspect ratio & integration through compute_engineering_sizing
    cfg = _make_base_cfg()
    cfg["tank"] = {"geometry": {"shape": "rectangular", "compartments": 2, "aspect_ratio_mode": "explicit", "length_to_width_ratio": 2.0}}
    sizing = compute_engineering_sizing(cfg, _make_flat_model())
    assert sizing["tank_geometry"]["shape"] == "rectangular"
    assert sizing["tank_geometry"]["length_to_width_ratio"] == 2.0
    assert abs(sizing["tank_geometry"]["width_l_m"] * sizing["tank_geometry"]["length_L_m"] - sizing["tank_area_m2"]) < 0.2


# ==============================================================================
# 8. Zero-Assumption Engineering Guards & Multi-Constraint Pipe Catalog Analyzer
# ==============================================================================

def test_zero_assumption_guards_source_inflow_and_tank_init_level() -> None:
    model = _make_flat_model()

    # 1. Missing spring_inflow_lps must halt clearly (no silent Q_g = Q_avg fallback)
    cfg_no_qg = _make_base_cfg()
    cfg_no_qg["source_and_storage"]["spring_inflow_lps"] = None
    with pytest.raises(ValueError, match="spring_inflow_lps.*zero-assumption guard"):
        validate_project_inputs(cfg_no_qg, model)

    # 2. Missing source_yield_basis provenance must halt clearly
    cfg_no_qbasis = _make_base_cfg()
    cfg_no_qbasis["source_and_storage"]["source_yield_basis"] = ""
    with pytest.raises(ValueError, match="source_yield_basis"):
        validate_project_inputs(cfg_no_qbasis, model)

    # 3. Missing tank_init_level_m must halt clearly (no silent midpoint fallback)
    cfg_no_h0 = _make_base_cfg()
    cfg_no_h0["source_and_storage"]["tank_init_level_m"] = None
    with pytest.raises(ValueError, match="tank_init_level_m.*zero-assumption guard"):
        validate_project_inputs(cfg_no_h0, model)

    # 4. Missing initial_level_basis provenance must halt clearly
    cfg_no_hbasis = _make_base_cfg()
    cfg_no_hbasis["source_and_storage"]["initial_level_basis"] = "   "
    with pytest.raises(ValueError, match="initial_level_basis"):
        validate_project_inputs(cfg_no_hbasis, model)

    # 5. Explicit 0.0 L/s (batch / intermittent supply) with provenance & high starting level succeeds cleanly
    cfg_batch = _make_base_cfg()
    cfg_batch["source_and_storage"]["spring_inflow_lps"] = 0.0
    cfg_batch["source_and_storage"]["source_yield_basis"] = "batch_intermittent_zero_inflow"
    cfg_batch["source_and_storage"]["tank_init_level_m"] = 3.95
    cfg_batch["source_and_storage"]["initial_level_basis"] = "full_batch_start_of_day"
    validate_project_inputs(cfg_batch, model)
    sizing_batch = compute_engineering_sizing(cfg_batch, model)
    assert sizing_batch["q_in_lps"] == 0.0
    assert sizing_batch["source_yield_basis"] == "batch_intermittent_zero_inflow"
    assert sizing_batch["initial_level_basis"] == "full_batch_start_of_day"


def test_multi_constraint_pipe_catalog_analyzer_pn_self_cleansing_and_bottlenecks() -> None:
    # A. PN pressure class upgrade: DN150 is PN10 (101.97 m < 120 m), DN200 is PN16 (163.15 m >= 120 m)
    cfg = _make_base_cfg()
    cfg["pipes"]["material_table"] = [
        {"dn": 100, "de_mm": 110.0, "s_mm": 5.0, "pn_bar": 10.0, "material": "HDPE PN10"},
        {"dn": 150, "de_mm": 160.0, "s_mm": 6.0, "pn_bar": 10.0, "material": "HDPE PN10"},
        {"dn": 200, "de_mm": 219.1, "s_mm": 4.0, "pn_bar": 16.0, "material": "Steel PN16"},
    ]
    res_pn = analyze_pipe_catalog_multi_constraint(
        cfg=cfg,
        q_peak_lps=12.0,
        q_min_lps=4.0,
        pipe_length_m=300.0,
        pipe_id="P_PN_TEST",
        static_max_pressure_m=120.0,
    )
    assert res_pn["feasible"] is True
    assert res_pn["selected"]["dn"] == 200.0
    assert res_pn["selected"]["pn_status"] == "PASS"
    assert res_pn["selected"]["pn_rating_m"] == pytest.approx(16.0 * 10.197, abs=0.05)

    # B. PN pressure class bottleneck when all catalog pipes are rated PN6 (61.18 m < 120 m)
    cfg_pn_fail = copy.deepcopy(cfg)
    for row in cfg_pn_fail["pipes"]["material_table"]:
        row["pn_bar"] = 6.0
    with pytest.raises(ValueError, match="pressure_class_pn"):
        analyze_pipe_catalog_multi_constraint(
            cfg=cfg_pn_fail,
            q_peak_lps=12.0,
            pipe_length_m=300.0,
            static_max_pressure_m=120.0,
        )
    cfg_pn_fail["pipes"]["catalog_overflow_policy"] = "warn"
    res_pn_warn = analyze_pipe_catalog_multi_constraint(
        cfg=cfg_pn_fail,
        q_peak_lps=12.0,
        pipe_length_m=300.0,
        static_max_pressure_m=120.0,
    )
    assert res_pn_warn["feasible"] is False
    assert "pressure_class_pn" in res_pn_warn["bottlenecks"]

    # C. Nighttime self-cleansing advisory vs strict_self_cleansing bottleneck
    res_sc = analyze_pipe_catalog_multi_constraint(
        cfg=cfg,
        q_peak_lps=3.0,
        q_min_lps=0.5,
        pipe_length_m=200.0,
    )
    assert res_sc["self_cleansing_pass"] is False
    assert res_sc["flushing_advisory"] is True
    assert res_sc["selected"]["v_min_mps"] < cfg["criteria"]["u_sc_mps"]

    cfg_sc_warn = copy.deepcopy(cfg)
    cfg_sc_warn["pipes"]["catalog_overflow_policy"] = "warn"
    res_sc_strict = analyze_pipe_catalog_multi_constraint(
        cfg=cfg_sc_warn,
        q_peak_lps=3.0,
        q_min_lps=0.5,
        pipe_length_m=200.0,
        strict_self_cleansing=True,
    )
    assert res_sc_strict["feasible"] is False
    assert "self_cleansing" in res_sc_strict["bottlenecks"]

    # D. End-of-life aged roughness headloss_envelope bottleneck
    cfg_hl = copy.deepcopy(cfg)
    cfg_hl["pipes"]["catalog_overflow_policy"] = "warn"
    res_hl = analyze_pipe_catalog_multi_constraint(
        cfg=cfg_hl,
        q_peak_lps=35.0,
        pipe_length_m=1000.0,
        available_headloss_m=0.05,
    )
    assert res_hl["feasible"] is False
    assert "headloss_envelope" in res_hl["bottlenecks"]

    # E. Omitting pn_bar cleanly skips PN failure and tags pn_status == "not_specified"
    cfg_no_pn = _make_base_cfg()
    res_no_pn = analyze_pipe_catalog_multi_constraint(
        cfg=cfg_no_pn,
        q_peak_lps=12.0,
        pipe_length_m=200.0,
        static_max_pressure_m=120.0,
    )
    assert res_no_pn["feasible"] is True
    assert res_no_pn["selected"]["pn_status"] == "not_specified"


# ==============================================================================
# 9. Floating Population (P_f), 6-Step Reservoir Siting Window & Self-Contained Binaries
# ==============================================================================

def test_floating_population_demand_model_and_sanitary_bridge_propagation(tmp_path: Path) -> None:
    from drainage.collector_network import load_wds_sanitary_bridge

    model = _make_flat_model()

    # 1. Zero-assumption guards: missing floating_population with resident_population, or missing q_f when P_f > 0
    cfg_missing_pf = _make_base_cfg()
    cfg_missing_pf["demographics"]["resident_population"] = 5000
    cfg_missing_pf["demographics"]["resident_per_capita_lpd"] = 200.0
    cfg_missing_pf["demographics"]["floating_population"] = None
    with pytest.raises(ValueError, match="floating_population is required"):
        resolve_demographic_demands(cfg_missing_pf["demographics"])

    cfg_missing_qf = _make_base_cfg()
    cfg_missing_qf["demographics"].update({
        "resident_population": 5000,
        "resident_per_capita_lpd": 200.0,
        "floating_population": 1500,
        "floating_same_unit_demand": False,
        "floating_per_capita_lpd": None,
    })
    with pytest.raises(ValueError, match="floating_per_capita_lpd"):
        resolve_demographic_demands(cfg_missing_qf["demographics"])

    # 2. Explicit P_f = 0 vs. P_f > 0 with distinct q_f and commercial/tourist zone allocation
    cfg_zero = _make_base_cfg()
    cfg_zero["demographics"].update({
        "resident_population": 5000,
        "resident_per_capita_lpd": 200.0,
        "floating_population": 0,
        "floating_same_unit_demand": True,
    })
    sz_zero = compute_engineering_sizing(cfg_zero, model)
    assert sz_zero["resident_population"] == 5000.0
    assert sz_zero["floating_population"] == 0.0
    assert sz_zero["total_population"] == 5000.0
    assert sz_zero["q_avg_float_lps"] == 0.0
    assert sz_zero["q_avg_lps"] == pytest.approx((5000 * 200.0) / 86400.0, abs=1e-3)

    # Distinct q_f = 150 L/p/d on P_f = 2000 tourists concentrated at tourist node A3
    q_expected_avg = (5000 * 200.0 + 2000 * 150.0) / 86400.0  # 15.0463 L/s
    cfg_flt = _make_base_cfg()
    cfg_flt["demographics"].update({
        "resident_population": 5000,
        "resident_per_capita_lpd": 200.0,
        "floating_population": 2000,
        "floating_same_unit_demand": False,
        "floating_per_capita_lpd": 150.0,
        "floating_allocation_mode": "commercial_tourist_zone",
        "floating_zone_nodes": ["A3"],
    })
    cfg_flt["source_and_storage"]["spring_inflow_lps"] = round(q_expected_avg, 4)
    validate_project_inputs(cfg_flt, model)
    sz_flt = compute_engineering_sizing(cfg_flt, model)
    assert sz_flt["total_population"] == 7000.0
    assert sz_flt["q_avg_res_lps"] == pytest.approx((5000 * 200.0) / 86400.0, abs=1e-3)
    assert sz_flt["q_avg_float_lps"] == pytest.approx((2000 * 150.0) / 86400.0, abs=1e-3)
    assert sz_flt["q_avg_lps"] == pytest.approx(q_expected_avg, abs=1e-3)
    # Tourist node A3 must carry strictly higher demand than identical resident nodes A1 and A2
    assert sz_flt["rescaled_peak_lps"]["A3"] > sz_flt["rescaled_peak_lps"]["A1"] + 4.5
    assert sum(sz_flt["rescaled_peak_lps"].values()) == pytest.approx(sz_flt["q_h_max_lps"], abs=1e-3)

    # 3. Verify propagation of P_tot and combined Q_avg into Module B's sanitary return-flow bridge
    wds_summary_p = tmp_path / "qa_qc_summary.json"
    wds_summary_p.write_text(
        json.dumps({"project": cfg_flt["project"], "sizing": {k: v for k, v in sz_flt.items() if k != "hourly_balance"}}),
        encoding="utf-8",
    )
    bridge = load_wds_sanitary_bridge(wds_summary_p, return_factor=0.80, sanitary_peak_factor=1.50)
    assert bridge["wds_total_population"] == 7000.0
    assert bridge["wds_resident_population"] == 5000.0
    assert bridge["wds_floating_population"] == 2000.0
    assert bridge["wds_q_avg_lps"] == pytest.approx(q_expected_avg, abs=1e-3)
    assert bridge["q_san_avg_lps"] == pytest.approx(0.80 * q_expected_avg, abs=1e-3)


def test_reservoir_siting_window_six_step_feasible_and_steep_prv_trigger() -> None:
    # A. Feasible single-zone window: z_min=90, z_max=100, H_min=15, H_max=50, delta_h_tank=3.5, delta_hf_max=5.0
    #    H_{w,max,allow} = 90 + 50 = 140.0 m
    #    H_{w,min,req}   = 100 + 15 + 5 = 120.0 m
    #    H_{w,max,req}   = 120 + 3.5 = 123.5 m  <= 140.0 m -> FEASIBLE (margin = +16.5 m)
    feas = compute_reservoir_siting_window(
        node_elevations={"LOW": 90.0, "MID": 96.0, "HIGH": 100.0, "HILL_SITE": 130.0},
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        delta_h_tank_m=3.5,
        delta_hf_max_m=5.0,
        node_coords={"LOW": (500000, 4200000), "MID": (500200, 4200000), "HIGH": (500400, 4200000), "HILL_SITE": (500600, 4200100)},
    )
    # Note: with HILL_SITE=130 as a user node, z_max becomes 130; test separately with user nodes only vs candidate elevation!
    feas_users = compute_reservoir_siting_window(
        node_elevations={"LOW": 90.0, "MID": 95.0, "HIGH": 100.0},
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        delta_h_tank_m=3.5,
        delta_hf_max_m=5.0,
    )
    assert feas_users["h_w_max_allow_m"] == 140.0
    assert feas_users["h_w_min_req_m"] == 120.0
    assert feas_users["h_w_max_req_m"] == 123.5
    assert feas_users["single_zone_feasible"] is True
    assert feas_users["multi_zone_prv_mandatory"] is False
    assert feas_users["window_margin_m"] == 16.5
    assert feas_users["excess_relief_deficit_m"] == 0.0
    assert feas_users["valid_window_m"] == [123.5, 140.0]

    # Verify DEM candidate hill site inside [123.5, 130.0] m is automatically highlighted as an optimal candidate!
    feas_cand = compute_reservoir_siting_window(
        node_elevations={"LOW": 80.0, "HIGH": 100.0},
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        delta_h_tank_m=3.5,
        delta_hf_max_m=5.0,
        current_tank_site={"z_min_m": 122.0, "h_min_m": 0.5, "h_max_m": 4.0},
        candidate_dem_points=[
            {"id": "HILL_OPTIMAL", "x": 500100.0, "y": 4200600.0, "elev_m": 126.5},
            {"id": "PEAK_TOO_HIGH", "x": 500050.0, "y": 4200800.0, "elev_m": 145.0},
        ],
    )
    assert feas_cand["single_zone_feasible"] is True
    assert feas_cand["valid_window_m"] == [123.5, 130.0]
    assert feas_cand["current_site_check"]["single_zone_compliant"] is True
    assert [c["node_id"] for c in feas_cand["candidate_nodes"]] == ["HILL_OPTIMAL"]

    # B. Steep-terrain multi-zone PRV trigger: z_min=40, z_max=100 -> H_w,max,allow=90 < H_w,max,req=123.5 -> deficit = 33.5 m
    steep = compute_reservoir_siting_window(
        node_elevations={"VALLEY": 40.0, "RIDGE": 100.0},
        h_min_service_m=15.0,
        h_max_service_m=50.0,
        delta_h_tank_m=3.5,
        delta_hf_max_m=5.0,
    )
    assert steep["h_w_max_allow_m"] == 90.0
    assert steep["h_w_min_req_m"] == 120.0
    assert steep["h_w_max_req_m"] == 123.5
    assert steep["single_zone_feasible"] is False
    assert steep["multi_zone_prv_mandatory"] is True
    assert steep["excess_relief_deficit_m"] == 33.5
    assert steep["valid_window_m"] is None


def test_self_contained_solver_binaries_and_drainage_subpackage_inside_wds_package() -> None:
    import drainage
    from drainage.swmm_drainage_runner import LocalSwmmDrainageBackend
    from solver_backends import SwmmBackend, parse_swmm_sources

    # 1. Bundled WDS_Package_v2/bin/ is prioritized over external root folders
    ext_root = locate_external_sources()
    assert ext_root is not None
    assert ext_root.resolve() == (ENGINE_DIR / "bin").resolve()

    # 2. EPANET 2.2 C-DLL loads directly from WDS_Package_v2/bin/EPANET/
    ep_prov = parse_epanet_sources(ext_root)
    ep_backend = EpanetBackend(ep_prov)
    assert ep_backend.prov.version_verified is True
    assert ep_backend.prov.runtime_version_code == 20200
    assert str((ENGINE_DIR / "bin").resolve()) in str(ep_backend.prov.active_binary_path)

    # 3. EPA SWMM 5.2.4 C-DLL loads directly from WDS_Package_v2/bin/EPA_SWMM/ for both Module A & Module B
    sw_prov = parse_swmm_sources(ext_root)
    sw_backend = SwmmBackend(sw_prov)
    assert sw_backend.prov.version_verified is True
    assert sw_backend.prov.runtime_version_code == 52004
    assert str((ENGINE_DIR / "bin").resolve()) in str(sw_backend.prov.active_binary_path)

    dr_backend = LocalSwmmDrainageBackend()
    assert dr_backend.version_verified is True
    assert dr_backend.runtime_version_code == 52004
    assert str((ENGINE_DIR / "bin").resolve()) in str(dr_backend.active_binary_path)

    # 4. Consolidated drainage subpackage lives inside WDS_Package_v2/drainage/
    assert Path(drainage.__file__).resolve().parent == (ENGINE_DIR / "drainage").resolve()


# ==============================================================================
# 10. Automatic Topological Graph Discretization & Simplification Engine
# ==============================================================================

def test_discretize_reach_length_splitting_and_mass_conservation() -> None:
    from hydraulics_sizing import discretize_and_simplify_network

    # 600 m bent polyline (300 m East + 300 m North = 600.0 m exact) with L_max = 200.0 m
    nodes = {
        "J1": {"x": 500000.0, "y": 4200000.0, "elev": 100.0, "demand": 6.0, "weight": 600.0},
        "J2": {"x": 500300.0, "y": 4200300.0, "elev": 100.0, "demand": 4.0, "weight": 400.0},
    }
    links = [
        {
            "id": "P_LONG",
            "from_node": "J1",
            "to_node": "J2",
            "length_m": 600.0,
            "coords": [(500000.0, 4200000.0), (500300.0, 4200000.0), (500300.0, 4200300.0)],
        }
    ]
    out_nodes, out_links, audit = discretize_and_simplify_network(
        nodes=nodes,
        links=links,
        max_reach_length_m=200.0,
        max_elevation_step_m=None,
        min_reach_length_m=None,
    )
    assert len(out_links) == 3
    assert len(out_nodes) == 4  # 2 original + 2 inserted intermediate nodes
    assert audit["nodes_inserted_length"] == 2
    assert audit["links_split_count"] == 1
    for lk in out_links:
        assert lk["length_m"] == pytest.approx(200.0, abs=1e-9)
    assert sum(lk["length_m"] for lk in out_links) == pytest.approx(600.0, abs=1e-9)
    assert audit["length_conservation_error_m"] < 1e-9
    assert sum(nd["demand"] for nd in out_nodes.values()) == pytest.approx(10.0, abs=1e-9)
    assert audit["demand_conservation_error"] < 1e-9
    assert sum(nd["weight"] for nd in out_nodes.values()) == pytest.approx(1000.0, abs=1e-9)
    assert audit["weight_conservation_error"] < 1e-9

    # Multi-reach chain splitting also conserves demand/length to < 1e-9
    nodes_chain = {
        "N1": {"x": 0.0, "y": 0.0, "elev": 50.0, "demand": 5.0},
        "N2": {"x": 450.0, "y": 0.0, "elev": 50.0, "demand": 7.5},
        "N3": {"x": 950.0, "y": 0.0, "elev": 50.0, "demand": 2.5},
    }
    links_chain = [
        {"id": "L1", "from_node": "N1", "to_node": "N2", "coords": [(0.0, 0.0), (450.0, 0.0)]},
        {"id": "L2", "from_node": "N2", "to_node": "N3", "coords": [(450.0, 0.0), (950.0, 0.0)]},
    ]
    cn, cl, ca = discretize_and_simplify_network(nodes_chain, links_chain, max_reach_length_m=200.0)
    assert len(cl) == 6  # ceil(450/200)=3 + ceil(500/200)=3
    assert ca["length_conservation_error_m"] < 1e-9
    assert abs(sum(n["demand"] for n in cn.values()) - 15.0) < 1e-9


def test_discretize_elevation_break_and_hill_crest_detection() -> None:
    from hydraulics_sizing import discretize_and_simplify_network

    # A. Monotonic steep reach: L = 180 m (< L_max=300 m), |z2 - z1| = 25 m > Delta_z_max = 10 m -> 3 sub-reaches
    nodes_steep = {
        "TOP": {"x": 0.0, "y": 0.0, "elev": 125.0, "demand": 3.0},
        "BOT": {"x": 180.0, "y": 0.0, "elev": 100.0, "demand": 3.0},
    }
    links_steep = [{"id": "STEEP", "from_node": "TOP", "to_node": "BOT", "coords": [(0.0, 0.0), (180.0, 0.0)]}]
    dem_linear = lambda x, y: 125.0 - 25.0 * (x / 180.0)
    sn, sl, sa = discretize_and_simplify_network(
        nodes_steep,
        links_steep,
        max_reach_length_m=300.0,
        max_elevation_step_m=10.0,
        dem_sampler=dem_linear,
    )
    assert len(sl) == 3
    assert sa["nodes_inserted_elevation"] == 2
    assert sa["length_conservation_error_m"] < 1e-9
    assert sa["demand_conservation_error"] < 1e-9
    elevs_sorted = sorted(nd["elev"] for nd in sn.values())
    assert elevs_sorted[1] == pytest.approx(108.333333, abs=1e-3)
    assert elevs_sorted[2] == pytest.approx(116.666667, abs=1e-3)

    # B. Interior hill crest detection: flat endpoints z=100 m with 122 m crest at x=100 m
    nodes_hill = {
        "A": {"x": 0.0, "y": 0.0, "elev": 100.0, "demand": 2.0},
        "B": {"x": 200.0, "y": 0.0, "elev": 100.0, "demand": 2.0},
    }
    links_hill = [{"id": "CREST", "from_node": "A", "to_node": "B", "coords": [(0.0, 0.0), (200.0, 0.0)]}]
    dem_hill = lambda x, y: 100.0 + 22.0 * math.sin(math.pi * (x / 200.0))
    hn, hl, ha = discretize_and_simplify_network(
        nodes_hill,
        links_hill,
        max_reach_length_m=300.0,
        max_elevation_step_m=10.0,
        dem_sampler=dem_hill,
    )
    assert len(hl) >= 4  # Crest resolved plus both flanks split <= 10 m
    assert ha["nodes_inserted_elevation"] >= 3
    assert max(nd["elev"] for nd in hn.values()) == pytest.approx(122.0, abs=0.5)
    assert ha["length_conservation_error_m"] < 1e-9
    assert ha["demand_conservation_error"] < 1e-9


def test_discretize_micro_segment_merging_preserves_protected_boundaries() -> None:
    from hydraulics_sizing import discretize_epanet_model

    model = {
        "title": "Micro-Merge Protection Test",
        "reservoirs": {"R1": {"head": 130.0, "pattern": ""}},
        "tanks": {"T1": {"elev": 120.0, "init_level": 2.0, "min_level": 0.5, "max_level": 4.0, "diameter": 15.0}},
        "junctions": {
            "J_SRC": {"elev": 118.0, "demand": 0.0, "pattern": ""},
            "J_MAIN": {"elev": 100.0, "demand": 5.0, "pattern": ""},
            "J_STUB": {"elev": 100.0, "demand": 0.0, "pattern": ""},  # Unprotected zero-demand 5 m stub -> must merge
            "J_END": {"elev": 100.0, "demand": 3.0, "pattern": ""},
            "J_PRV_U": {"elev": 95.0, "demand": 0.0, "pattern": ""},
            "J_PRV_D": {"elev": 60.0, "demand": 2.0, "pattern": ""},
        },
        "pipes": {
            "P_FEED": {"node1": "R1", "node2": "J_SRC", "length": 4.0, "diameter": 250.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_TK": {"node1": "T1", "node2": "J_MAIN", "length": 5.0, "diameter": 250.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_STUB": {"node1": "J_MAIN", "node2": "J_STUB", "length": 5.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_TRUNK": {"node1": "J_STUB", "node2": "J_END", "length": 600.0, "diameter": 200.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_PRV_IN": {"node1": "J_END", "node2": "J_PRV_U", "length": 4.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {"PMP1": {"node1": "J_SRC", "node2": "T1", "parameters": "HEAD C1"}},
        "valves": {"PRV1": {"node1": "J_PRV_U", "node2": "J_PRV_D", "diameter": 150.0, "type": "PRV", "setting": 35.0, "minor_loss": 0.0}},
        "coordinates": {
            "R1": (0.0, 0.0),
            "J_SRC": (4.0, 0.0),
            "T1": (10.0, 0.0),
            "J_MAIN": (15.0, 0.0),
            "J_STUB": (20.0, 0.0),
            "J_END": (620.0, 0.0),
            "J_PRV_U": (624.0, 0.0),
            "J_PRV_D": (630.0, 0.0),
        },
        "vertices": {},
    }
    cfg = {
        "topology": {
            "discretization": {
                "enabled": True,
                "max_reach_length_m": 200.0,
                "max_elevation_step_m": 20.0,
                "min_reach_length_m": 10.0,
            }
        }
    }
    new_model, audit = discretize_epanet_model(model, cfg)

    # Zero-demand micro-stub J_STUB collapsed cleanly
    assert "J_STUB" not in new_model["junctions"]
    assert audit["nodes_merged_micro"] == 1
    # All protected boundary assets (R1, T1, PMP1, PRV1 and their endpoints) are intact
    assert "R1" in new_model["reservoirs"]
    assert "T1" in new_model["tanks"]
    assert "PMP1" in new_model["pumps"]
    assert "PRV1" in new_model["valves"]
    for prot_j in ("J_SRC", "J_PRV_U", "J_PRV_D"):
        assert prot_j in new_model["junctions"]
    assert "P_FEED" in new_model["pipes"]
    assert "P_TK" in new_model["pipes"]
    assert "P_PRV_IN" in new_model["pipes"]
    # 600 m trunk (rewired to J_MAIN->J_END = 605 m) split cleanly into <= 200 m sub-reaches
    assert audit["links_split_count"] == 1
    assert audit["demand_conservation_error"] < 1e-9
    assert sum(j["demand"] for j in new_model["junctions"].values()) == pytest.approx(10.0, abs=1e-9)


def test_discretize_gis_synthesis_end_to_end_pipeline_and_reports(tmp_path: Path) -> None:
    import openpyxl
    from docx import Document

    streets_geojson = tmp_path / "streets_long.geojson"
    streets_geojson.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"link_id": "L1"},
                    "geometry": {"type": "LineString", "coordinates": [[500000.0, 4200000.0], [500600.0, 4200000.0]]},
                },
                {
                    "type": "Feature",
                    "properties": {"link_id": "L2"},
                    "geometry": {"type": "LineString", "coordinates": [[500600.0, 4200000.0], [500900.0, 4200000.0]]},
                },
            ],
        }),
        encoding="utf-8",
    )
    nodes_csv = tmp_path / "nodes_long.csv"
    nodes_csv.write_text(
        "id,x,y,weight\n"
        "J1,500000.0,4200000.0,100\n"
        "J2,500600.0,4200000.0,150\n"
        "J3,500900.0,4200000.0,150\n",
        encoding="utf-8",
    )
    dem_csv = tmp_path / "dem_long.csv"
    dem_csv.write_text(
        "x,y,z\n"
        "499900.0,4199900.0,120.0\n"
        "499900.0,4200100.0,120.0\n"
        "500300.0,4199900.0,115.0\n"
        "500300.0,4200100.0,115.0\n"
        "500600.0,4199900.0,110.0\n"
        "500600.0,4200100.0,110.0\n"
        "500950.0,4199900.0,105.0\n"
        "500950.0,4200100.0,105.0\n",
        encoding="utf-8",
    )

    cfg = _make_base_cfg()
    cfg["project"]["municipality"] = "Discretized GIS City"
    cfg["demographics"]["resident_population"] = 2000
    cfg["demographics"]["floating_population"] = 0
    cfg["demographics"]["population"] = 2000
    cfg["demographics"]["resident_per_capita_lpd"] = 200.0
    cfg["demographics"]["per_capita_demand_lpd"] = 200.0
    cfg["source_and_storage"]["spring_inflow_lps"] = round(2000 * 200.0 / 86400.0, 4)
    cfg["source_and_storage"]["tank_bottom_elev_m"] = 140.0
    cfg["source_and_storage"]["tank_h_min_head_m"] = 143.3
    cfg["source_and_storage"]["tank_h_max_head_m"] = 144.0
    cfg["topology"] = {
        "input_mode": "gis_synthesis",
        "gis_synthesis": {
            "nodes_file": str(nodes_csv),
            "links_file": str(streets_geojson),
            "dem_file": str(dem_csv),
            "sources": [{"id": "R1", "x": 499950.0, "y": 4200000.0, "elev_m": 140.0, "min_head_m": 143.3, "max_head_m": 144.0}],
            "tank_site": {"id": "T1", "x": 499950.0, "y": 4200000.0, "z_min_m": 140.0},
            "snap_tolerance_m": 2.0,
            "use_3d_length": False,
            "sinuosity_factor": 1.0,
            "demand_allocation_method": "proportional_weights",
        },
        "discretization": {
            "enabled": True,
            "max_reach_length_m": 200.0,
            "max_elevation_step_m": 15.0,
            "min_reach_length_m": 10.0,
        },
        "tank_id": "T1",
        "inflow_node_id": "INFLOW_NODE",
    }

    out_dir = tmp_path / "disc_run"
    qa_json = execute_pipeline(cfg, out_dir=out_dir)

    da = qa_json["discretization_audit"]
    assert da is not None
    assert da["final_node_count"] > da["raw_node_count"]
    assert da["final_link_count"] > da["raw_link_count"]
    assert da["length_conservation_error_m"] < 1e-9
    assert da["weight_conservation_error"] < 1e-9

    # Verify audit tables across qa_qc_summary.json, .md, .xlsx, and .docx
    rep_dir = out_dir / "04_Report"
    saved_qa = json.loads((rep_dir / "qa_qc_summary.json").read_text(encoding="utf-8"))
    assert saved_qa["discretization_audit"]["final_node_count"] == da["final_node_count"]

    md_txt = (rep_dir / "WDS_Technical_Report.md").read_text(encoding="utf-8")
    assert "Topological Discretization & Network Count Audit" in md_txt

    wb = openpyxl.load_workbook(rep_dir / "WDS_Hydraulic_Audit.xlsx")
    assert "Discretization_Audit" in wb.sheetnames

    doc = Document(rep_dir / "WDS_Technical_Report.docx")
    all_doc_txt = "\n".join(p.text for p in doc.paragraphs)
    assert "Topological Discretization & Network Count Audit" in all_doc_txt


# ==============================================================================
# 11. N-1 Pipe Breakage Contingency (PDA), Tarjan Bridges, Isolation Valves,
#     Provenance-Aware DEM Vertical Uncertainty & Baseline Delta Comparison
# ==============================================================================

def _make_looped_n1_network() -> Dict[str, Any]:
    """Synthetic looped municipal ring + 1 internal SPOF spur (hospital) + 1 border-clipped stub."""
    return {
        "title": "Looped N-1 Verification City",
        "junctions": {
            "J1": {"elev": 100.0, "demand": 2.0, "pattern": ""},
            "J2": {"elev": 98.0, "demand": 3.0, "pattern": ""},
            "J3": {"elev": 96.0, "demand": 3.0, "pattern": ""},
            "J4": {"elev": 98.0, "demand": 2.0, "pattern": ""},
            "J_HOSP": {"elev": 97.0, "demand": 2.5, "pattern": ""},
            "J_EDGE": {"elev": 95.0, "demand": 0.5, "pattern": "", "boundary_clipped": True, "external_loop_connected": True},
        },
        "reservoirs": {"SRC1": {"head": 135.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P_MAIN": {"node1": "SRC1", "node2": "J1", "length": 180.0, "diameter": 250.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_R1": {"node1": "J1", "node2": "J2", "length": 250.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_R2": {"node1": "J2", "node2": "J3", "length": 250.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_R3": {"node1": "J3", "node2": "J4", "length": 250.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_R4": {"node1": "J4", "node2": "J1", "length": 250.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_HOSP_SPUR": {"node1": "J2", "node2": "J_HOSP", "length": 150.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_BORDER_STUB": {"node1": "J3", "node2": "J_EDGE", "length": 120.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "curves": {},
        "controls": [],
        "patterns": {},
        "times": {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
        "coordinates": {
            "SRC1": (500000.0, 4200000.0),
            "J1": (500180.0, 4200000.0),
            "J2": (500430.0, 4200000.0),
            "J3": (500430.0, 4200250.0),
            "J4": (500180.0, 4200250.0),
            "J_HOSP": (500580.0, 4200000.0),
            "J_EDGE": (500550.0, 4200250.0),
        },
        "vertices": {},
    }


def test_n_minus_1_zero_assumption_guards_halt_on_missing_inputs() -> None:
    from hydraulics_sizing import run_n_minus_1_reliability_audit

    model = _make_looped_n1_network()
    cfg = _make_base_cfg()
    sizing = compute_engineering_sizing(cfg, model)

    # 1. Missing p_min_emerg_m must raise ValueError
    cfg_no_emerg = copy.deepcopy(cfg)
    cfg_no_emerg["n_minus_1"] = {"enabled": True, "n_minus_1_demand_basis": "Q_g_max"}
    with pytest.raises(ValueError, match="p_min_emerg_m"):
        run_n_minus_1_reliability_audit(cfg_no_emerg, sizing, model, ep_backend=None)

    # 2. Non-empty critical_node_ids with missing p_min_crit_m must raise ValueError
    cfg_no_crit = copy.deepcopy(cfg)
    cfg_no_crit["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 5.0,
        "n_minus_1_demand_basis": "Q_g_max",
        "critical_node_ids": ["J_HOSP"],
    }
    with pytest.raises(ValueError, match="p_min_crit_m"):
        run_n_minus_1_reliability_audit(cfg_no_crit, sizing, model, ep_backend=None)

    # 3. Missing or invalid n_minus_1_demand_basis must raise ValueError
    cfg_no_basis = copy.deepcopy(cfg)
    cfg_no_basis["n_minus_1"] = {"enabled": True, "p_min_emerg_m": 5.0, "p_min_crit_m": 12.0}
    with pytest.raises(ValueError, match="n_minus_1_demand_basis"):
        run_n_minus_1_reliability_audit(cfg_no_basis, sizing, model, ep_backend=None)


def test_tarjan_bridge_classification_internal_spof_vs_border_clipped_stub_and_looped_hci() -> None:
    from hydraulics_sizing import identify_critical_break_candidates

    model = _make_looped_n1_network()
    res = identify_critical_break_candidates(model, critical_node_ids=["J_HOSP"], top_k=4)

    spof_ids = {b["pipe_id"] for b in res["internal_spof_bridges"]}
    stub_ids = {b["pipe_id"] for b in res["border_clipped_stubs"]}
    looped_ids = {r["pipe_id"] for r in res["ranked_looped_arterials"]}

    # P_MAIN and P_HOSP_SPUR disconnect internal junctions -> INTERNAL_SPOF
    assert "P_HOSP_SPUR" in spof_ids
    assert "P_MAIN" in spof_ids
    hosp_bridge = next(b for b in res["internal_spof_bridges"] if b["pipe_id"] == "P_HOSP_SPUR")
    assert hosp_bridge["critical_nodes_affected"] == ["J_HOSP"]
    assert hosp_bridge["disconnected_demand_pct"] > 0.0

    # P_BORDER_STUB disconnects only boundary_clipped node J_EDGE -> BORDER_CLIPPED_STUB (NOT an INTERNAL_SPOF!)
    assert "P_BORDER_STUB" in stub_ids
    assert "P_BORDER_STUB" not in spof_ids
    stub = next(b for b in res["border_clipped_stubs"] if b["pipe_id"] == "P_BORDER_STUB")
    assert stub["external_loop_connected"] is True

    # All 4 ring pipes are looped (not bridges) and P_R1 (feeding J_HOSP) gets HCI w_crit=3.0 boost
    assert {"P_R1", "P_R2", "P_R3", "P_R4"}.issubset(looped_ids)
    assert res["ranked_looped_arterials"][0]["pipe_id"] == "P_R1"
    assert res["ranked_looped_arterials"][0]["d_crit_lps"] > 0.0


def test_isolation_valve_plan_d_minus_1_d_full_and_max_segment_length_splitting() -> None:
    from hydraulics_sizing import design_isolation_valve_plan

    model = _make_looped_n1_network()
    # Add a standard degree-3 intersection (all DN100, non-critical) + a 950 m long reach
    model["junctions"]["J_STD"] = {"elev": 95.0, "demand": 1.0, "pattern": ""}
    model["junctions"]["J_FAR"] = {"elev": 94.0, "demand": 1.0, "pattern": ""}
    model["pipes"]["P_S1"] = {"node1": "J4", "node2": "J_STD", "length": 150.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"}
    model["pipes"]["P_S2"] = {"node1": "J3", "node2": "J_STD", "length": 150.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"}
    model["pipes"]["P_LONG"] = {"node1": "J_STD", "node2": "J_FAR", "length": 950.0, "diameter": 100.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"}

    plan = design_isolation_valve_plan(model, max_segment_length_m=400.0, critical_node_ids=["J_HOSP"])
    sched = {r["junction_id"]: r for r in plan["junction_valve_schedule"]}

    # J_STD has degree 3, all DN100, not critical-adjacent -> (d - 1) = 2 valves
    assert sched["J_STD"]["degree"] == 3
    assert sched["J_STD"]["rule_applied"] == "d_minus_1_intersection"
    assert sched["J_STD"]["valve_count"] == 2

    # J1 has degree 3 and connects to DN250 trunk main P_MAIN -> d = 3 full isolation
    assert sched["J1"]["rule_applied"] == "d_full_isolation"
    assert sched["J1"]["valve_count"] == 3

    # J2 has degree 3 and is adjacent to critical facility J_HOSP -> d = 3 full isolation
    assert sched["J2"]["rule_applied"] == "d_full_isolation"
    assert sched["J2"]["valve_count"] == 3

    # 950 m reach exceeds 400 m -> inline isolation valves inserted and every segment <= 400 m
    assert plan["inline_valves"] >= 2
    assert plan["max_observed_segment_length_m"] <= 400.0 + 1e-3
    assert plan["all_segments_within_limit"] is True


def test_n_minus_1_pda_simulation_adf_todini_ir_and_bottleneck_dn_next_end_to_end(tmp_path: Path) -> None:
    import openpyxl
    from docx import Document
    from hydraulics_sizing import (
        build_baseline_comparison_table,
        extract_run_benchmark_metrics,
        run_n_minus_1_reliability_audit,
    )

    model = _make_looped_n1_network()
    # Tighten P_R3/P_R4 to DN100 with higher demand so breaking P_R1 creates a clear velocity bottleneck needing DN_next
    cfg = _make_base_cfg()
    cfg["demographics"]["population"] = 12000
    cfg["source_and_storage"]["spring_inflow_lps"] = round(12000 * 200.0 / 86400.0, 4)
    cfg["criteria"]["v_max_mps"] = 1.5
    cfg["n_minus_1"] = {
        "enabled": True,
        "p_min_emerg_m": 5.0,
        "p_min_crit_m": 12.0,
        "n_minus_1_demand_basis": "Q_g_max",
        "max_segment_length_m": 400.0,
        "top_k": 4,
        "critical_node_ids": ["J_HOSP"],
    }
    sizing = compute_engineering_sizing(cfg, model)

    # 1. Pure-Python Wagner PDA fallback
    audit_py = run_n_minus_1_reliability_audit(cfg, sizing, model, ep_backend=None)
    assert audit_py["enabled"] is True
    assert audit_py["summary"]["scenarios_evaluated"] >= 4
    sc_r1_py = next(s for s in audit_py["scenarios"] if s["broken_pipe_id"] == "P_R1")
    assert 0.0 <= sc_r1_py["adf"] <= 1.0
    assert 0.0 <= sc_r1_py["todini_ir"] <= 1.0
    assert sc_r1_py["adf_crit"] is not None
    assert len(sc_r1_py["bottleneck_pipes"]) >= 1
    assert sc_r1_py["bottleneck_pipes"][0]["recommended_dn_next_mm"] > sc_r1_py["bottleneck_pipes"][0]["current_dn_mm"]

    # 2. Native EPANET 2.2 PDA backend
    ext_root = locate_external_sources()
    ep_prov = parse_epanet_sources(ext_root)
    ep_backend = EpanetBackend(ep_prov)
    audit_ep = run_n_minus_1_reliability_audit(
        cfg, sizing, model, ep_backend=ep_backend, work_dir=tmp_path / "pda_epanet"
    )
    sc_r1_ep = next(s for s in audit_ep["scenarios"] if s["broken_pipe_id"] == "P_R1")
    assert sc_r1_ep["solver_backend"] == "epanet22_pda"
    assert 0.0 <= sc_r1_ep["adf"] <= 1.0
    assert 0.0 <= sc_r1_ep["todini_ir"] <= 1.0
    assert len(sc_r1_ep["bottleneck_pipes"]) >= 1
    assert sc_r1_ep["bottleneck_pipes"][0]["recommended_dn_next_mm"] > sc_r1_ep["bottleneck_pipes"][0]["current_dn_mm"]

    # 3. End-to-end execute_pipeline with N-1 + Baseline Snapshot Delta exported to .xlsx, .docx, .md
    inp_path = tmp_path / "looped_city.inp"
    from solver_backends import write_epanet_inp

    write_epanet_inp(model, inp_path)
    cfg_run1 = copy.deepcopy(cfg)
    cfg_run1["demographics"]["population"] = 5000
    cfg_run1["source_and_storage"]["spring_inflow_lps"] = round(5000 * 200.0 / 86400.0, 4)
    cfg_run1["criteria"]["v_max_mps"] = 2.5
    cfg_run1["topology"]["input_mode"] = "legacy_inp"
    cfg_run1["topology"]["starter_inp"] = str(inp_path)
    qa1 = execute_pipeline(cfg_run1, out_dir=tmp_path / "run_base", auto_calibrate=True, auto_upsize=True)
    assert qa1["n_minus_1_audit"] is not None
    assert qa1["n_minus_1_audit"]["summary"]["internal_spof_count"] >= 1

    # Lock Run 1 as Baseline Snapshot, then run Run 2 with +1500 floating population
    snap1 = {"label": "Baseline Run 1", "metrics": extract_run_benchmark_metrics(qa1, label="Baseline Run 1")}
    cfg_run2 = copy.deepcopy(cfg_run1)
    cfg_run2["demographics"]["resident_population"] = 5000
    cfg_run2["demographics"]["resident_per_capita_lpd"] = 200.0
    cfg_run2["demographics"]["floating_population"] = 1500
    cfg_run2["demographics"]["floating_same_unit_demand"] = True
    cfg_run2["demographics"]["floating_per_capita_lpd"] = 200.0
    cfg_run2["source_and_storage"]["spring_inflow_lps"] = round(6500 * 200.0 / 86400.0, 4)
    out2 = tmp_path / "run_floating"
    qa2 = execute_pipeline(cfg_run2, out_dir=out2, auto_calibrate=True, auto_upsize=True, baseline_snapshot=snap1)

    bcmp = qa2["baseline_comparison"]
    assert bcmp is not None
    by_key = {r["Key"]: r for r in bcmp["rows"]}
    assert by_key["q_avg_lps"]["Delta"] > 0.0
    assert by_key["q_h_max_lps"]["Delta"] > 0.0
    assert by_key["v_tot_m3"]["Delta"] > 0.0
    assert by_key["worst_case_adf"]["Current"] is not None
    assert by_key["worst_case_todini_ir"]["Current"] is not None

    rep2 = out2 / "04_Report"
    wb = openpyxl.load_workbook(rep2 / "WDS_Hydraulic_Audit.xlsx")
    assert "N_Minus_1_PDA_Audit" in wb.sheetnames
    assert "Isolation_Valve_Schedule" in wb.sheetnames
    assert "Baseline_Scenario_Delta" in wb.sheetnames

    md_txt = (rep2 / "WDS_Technical_Report.md").read_text(encoding="utf-8")
    assert "N-1" in md_txt and "Baseline vs. Current Scenario Delta Comparison" in md_txt

    doc = Document(rep2 / "WDS_Technical_Report.docx")
    doc_txt = "\n".join(p.text for p in doc.paragraphs)
    assert "N-1 Pipe Breakage Contingency" in doc_txt
    assert "Baseline vs. Current Scenario Delta Comparison" in doc_txt


def test_provenance_aware_dem_vertical_uncertainty_siting_and_zoning() -> None:
    from hydraulics_sizing import resolve_dem_vertical_uncertainty_m

    # Provenance mapping: Copernicus_GLO30 -> 3.5 m vs Local_LiDAR_Survey_DEM -> 0.5 m
    s_sat, _ = resolve_dem_vertical_uncertainty_m({"dem": {"source": "Copernicus_GLO30"}})
    s_lid, _ = resolve_dem_vertical_uncertainty_m({"dem": {"source": "Local_LiDAR_Survey_DEM"}})
    s_tif, _ = resolve_dem_vertical_uncertainty_m({"dem": {"source": "User_GeoTIFF", "resolution_m": 2.0}})
    assert s_sat == pytest.approx(3.5, abs=1e-4)
    assert s_lid == pytest.approx(0.5, abs=1e-4)
    assert s_tif == pytest.approx(0.5, abs=1e-4)

    elevs = {"J1": 90.0, "J2": 100.0}
    w_lid = compute_reservoir_siting_window(
        node_elevations=elevs, h_min_service_m=15.0, h_max_service_m=50.0,
        delta_h_tank_m=3.5, delta_hf_max_m=2.0,
        data_provenance={"dem": {"source": "Local_LiDAR_Survey_DEM"}},
    )
    w_sat = compute_reservoir_siting_window(
        node_elevations=elevs, h_min_service_m=15.0, h_max_service_m=50.0,
        delta_h_tank_m=3.5, delta_hf_max_m=2.0,
        data_provenance={"dem": {"source": "Copernicus_GLO30"}},
    )
    assert w_lid["dem_vertical_uncertainty_m"] == 0.5
    assert w_sat["dem_vertical_uncertainty_m"] == 3.5
    assert w_lid["h_w_min_req_m"] == pytest.approx(100.0 + 15.0 + 2.0 + 0.5, abs=1e-3)
    assert w_lid["h_w_max_allow_m"] == pytest.approx(90.0 + 50.0 - 0.5, abs=1e-3)
    assert w_sat["h_w_min_req_m"] == pytest.approx(100.0 + 15.0 + 2.0 + 3.5, abs=1e-3)
    assert w_sat["h_w_max_allow_m"] == pytest.approx(90.0 + 50.0 - 3.5, abs=1e-3)
    assert (w_lid["window_margin_m"] - w_sat["window_margin_m"]) == pytest.approx(6.0, abs=1e-3)

    # Zoning band shrinks by 2 * sigma_DEM for satellite DEM
    cfg_sat = _make_base_cfg()
    cfg_sat["data_provenance"] = {"dem": {"source": "Copernicus_GLO30"}}
    _, _, za_sat = auto_cluster_zones_and_prvs(cfg_sat, _make_flat_model())
    assert za_sat["dem_vertical_uncertainty_m"] == 3.5
    assert za_sat["usable_elevation_band_m"] == pytest.approx((50.0 - 15.0) - 2.0 * 3.5, abs=1e-2)


def test_graph_aware_minimax_peeling_handles_valley_saddles_and_flags_infeasible_climbs() -> None:
    """Verify Pass 2 graph-aware minimax peeling cleanly zones mountain valley-to-ridge saddles
    where uniform elevation slicing fails, and halts explicitly when a saddle is physically infeasible."""
    saddle_model = {
        "title": "Valley Saddle Mountain Town",
        "junctions": {
            "J_TOP": {"elev": 506.0, "demand": 1.0, "pattern": ""},
            "J_MID1": {"elev": 480.0, "demand": 1.0, "pattern": ""},
            "J_SADDLE": {"elev": 436.0, "demand": 1.0, "pattern": ""},
            "J_RIDGE": {"elev": 470.0, "demand": 1.0, "pattern": ""},
            "J_VAL": {"elev": 360.0, "demand": 1.0, "pattern": ""},
            "J_LOW": {"elev": 275.0, "demand": 1.0, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 528.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J_TOP", "length": 30.0, "diameter": 200.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P2": {"node1": "J_TOP", "node2": "J_MID1", "length": 150.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P3": {"node1": "J_MID1", "node2": "J_SADDLE", "length": 200.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P4": {"node1": "J_SADDLE", "node2": "J_RIDGE", "length": 180.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P5": {"node1": "J_SADDLE", "node2": "J_VAL", "length": 250.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P6": {"node1": "J_VAL", "node2": "J_LOW", "length": 250.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "patterns": {},
        "curves": {},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
        "times": {"DURATION": "0:00"},
        "coordinates": {
            "R1": (500000.0, 4200000.0),
            "J_TOP": (500030.0, 4200000.0),
            "J_MID1": (500180.0, 4200000.0),
            "J_SADDLE": (500380.0, 4200000.0),
            "J_RIDGE": (500560.0, 4200000.0),
            "J_VAL": (500380.0, 4200250.0),
            "J_LOW": (500380.0, 4200500.0),
        },
        "vertices": {},
    }

    # 1. With P_max = 70 m and sigma_DEM = 1.5 m (band = 52 m > 34 m saddle climb), Pass 2 succeeds with 0 bypasses
    cfg_ok = _make_base_cfg()
    cfg_ok["criteria"]["p_min_m"] = 15.0
    cfg_ok["criteria"]["p_max_m"] = 70.0
    cfg_ok["source_and_storage"]["tank_bottom_elev_m"] = 524.0
    cfg_ok["source_and_storage"]["tank_h_min_head_m"] = 527.3
    cfg_ok["source_and_storage"]["tank_h_max_head_m"] = 528.0
    cfg_ok["zoning"]["dem_vertical_uncertainty_m"] = 1.5
    zones, prvs, za = auto_cluster_zones_and_prvs(cfg_ok, saddle_model)
    assert za["strategy"] == "graph_aware_minimax_peeling"
    assert len(zones) >= 3
    assert len(prvs) >= 2
    assert all(z["min_required_hgl_m"] <= z["max_allowed_hgl_m"] + 1e-6 for z in zones)

    # 2. With P_max = 50 m and sigma_DEM = 1.5 m (band = 32 m < 34 m saddle climb J_SADDLE -> J_RIDGE), physically infeasible
    cfg_bad = copy.deepcopy(cfg_ok)
    cfg_bad["criteria"]["p_max_m"] = 50.0
    with pytest.raises(ValueError, match="physically infeasible for junction 'J_RIDGE'"):
        auto_cluster_zones_and_prvs(cfg_bad, saddle_model)


def test_two_tank_supply_chain_gravity_and_pumped_eps_and_reports(tmp_path: Path) -> None:
    """Verify two-tank hydraulic supply chain (T_SPRING -> P_ADDUCTION -> T_HEAD -> City):
    1) Gravity adduction mode runs cleanly in EPANET 2.2 24h EPS with FCV vault and zero warnings,
    2) Lower spring triggers explicit PUMPED adduction mode with positive TDH & shaft power,
    3) Missing spring coordinates trigger zero-assumption ValueError, and
    4) Excel/Word/MD/JSON deliverables record Spring Tank, Adduction Pipe, and Head Tank separately."""
    import openpyxl
    from docx import Document
    from hydraulics_sizing import size_adduction_pipeline

    model = _make_flat_model()
    cfg = _make_base_cfg()
    cfg["topology"]["tank_id"] = "T_HEAD"
    cfg["source_and_storage"]["two_tank_supply"] = {
        "enabled": True,
        "spring_tank_id": "T_SPRING",
        "head_tank_id": "T_HEAD",
        "adduction_pipe_id": "P_ADDUCTION",
        "spring_x": 500000.0,
        "spring_y": 4200300.0,
        "spring_elev_m": 165.0,  # +31 m above Head Tank top (134.0 m) -> pure gravity!
        "spring_water_depth_m": 1.5,
        "adduction_target_velocity_mps": 1.0,
        "adduction_minor_loss_k": 2.0,
    }
    # Place head tank at SRC1's coordinate (500000, 4200000) -> 300 m plan distance from spring
    model["coordinates"]["SRC1"] = (500000.0, 4200000.0)
    for idx_j, jid in enumerate(model["junctions"], start=1):
        model["coordinates"][jid] = (500000.0 + idx_j * 80.0, 4200000.0)

    # 1. Gravity adduction sizing & full end-to-end EPANET 2.2 EPS + reports
    inp_path = tmp_path / "flat_two_tank.inp"
    from solver_backends import write_epanet_inp
    write_epanet_inp(model, inp_path)
    cfg["topology"]["input_mode"] = "legacy_inp"
    cfg["topology"]["starter_inp"] = str(inp_path)

    out_dir = tmp_path / "two_tank_run"
    qa_json = execute_pipeline(cfg=copy.deepcopy(cfg), out_dir=out_dir, auto_calibrate=True)
    tt = qa_json["sizing"]["two_tank_supply"]
    assert tt["enabled"] is True
    assert tt["transmission_mode"] == "gravity"
    assert tt["pump_required"] is False
    assert tt["gravity_adduction_feasible"] is True
    assert tt["gravity_head_margin_clean_m"] > 20.0
    assert tt["adduction_length_m"] > 300.0
    assert qa_json["qa"]["epanet_warnings"]["Remediated_EPS"] == 0
    assert qa_json["qa"]["eps_recovery_pass"] is True
    tt_eps = qa_json["qa"]["two_tank_eps_audit"]
    assert tt_eps is not None and tt_eps["eps_steps_observed"] == 25
    assert abs(tt_eps["adduction_flow_max_lps"] - qa_json["sizing"]["q_in_lps"]) < 0.1

    # Verify deliverables include Two-Tank Supply Chain
    wb = openpyxl.load_workbook(out_dir / "04_Report" / "WDS_Hydraulic_Audit.xlsx", read_only=True)
    ws_txt = "\n".join(str(r[0]) for r in wb["Tank_and_Pipe_Sizing"].iter_rows(values_only=True))
    wb.close()
    assert "Two-Tank Supply Chain" in ws_txt
    md_txt = (out_dir / "04_Report" / "WDS_Technical_Report.md").read_text(encoding="utf-8")
    assert "Two-Tank Supply Chain" in md_txt and "P_ADDUCTION" in md_txt
    doc = Document(out_dir / "04_Report" / "WDS_Technical_Report.docx")
    assert any("Two-Tank Supply Chain" in p.text for p in doc.paragraphs)

    # 2. Lower spring elevation triggers PUMPED adduction mode with explicit TDH & shaft power
    cfg_pump = copy.deepcopy(cfg)
    cfg_pump["source_and_storage"]["two_tank_supply"]["spring_elev_m"] = 110.0
    add_pump = size_adduction_pipeline(cfg_pump, model, q_in_lps=qa_json["sizing"]["q_in_lps"])
    assert add_pump["transmission_mode"] == "pumped"
    assert add_pump["pump_required"] is True
    assert add_pump["pump_head_m"] > 20.0
    assert add_pump["pump_power_kw"] > 0.0

    # 3. Zero-assumption guard rejects missing spring_x / spring_elev_m when enabled
    cfg_missing = copy.deepcopy(cfg)
    cfg_missing["source_and_storage"]["two_tank_supply"]["spring_elev_m"] = None
    with pytest.raises(ValueError, match="spring_elev_m"):
        validate_project_inputs(cfg_missing, model)


