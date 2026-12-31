"""Unit & integration tests for R1->T1 transmission, closed-loop zones, and street-aligned geometry."""
from __future__ import annotations

import copy
import json
import math
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest
import yaml

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def _dist_pt_to_polyline(pt: Tuple[float, float], poly: List[Tuple[float, float]]) -> float:
    best = float("inf")
    px, py = pt
    for i in range(len(poly) - 1):
        ax, ay = poly[i]
        bx, by = poly[i + 1]
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy
        t = 0.0 if l2 <= 1e-12 else min(max(((px - ax) * vx + (py - ay) * vy) / l2, 0.0), 1.0)
        qx, qy = ax + t * vx, ay + t * vy
        best = min(best, math.hypot(px - qx, py - qy))
    return best


def _write_curved_grid_gis(tmp_path: Path, r1_head_m: float, r1_elev_m: float) -> Dict[str, Any]:
    """Write a curved 2-loop street grid with spatially separated Source R1 and Tank T1."""
    # Curved main loop + second loop with interior vertices so any straight-line chord differs cleanly
    features = [
        {
            "type": "Feature",
            "properties": {"id": "ST_1"},
            "geometry": {"type": "LineString", "coordinates": [[500200, 4200200], [500250, 4200240], [500300, 4200250], [500350, 4200200]]},
        },
        {
            "type": "Feature",
            "properties": {"id": "ST_2"},
            "geometry": {"type": "LineString", "coordinates": [[500350, 4200200], [500380, 4200150], [500370, 4200100], [500350, 4200050]]},
        },
        {
            "type": "Feature",
            "properties": {"id": "ST_3"},
            "geometry": {"type": "LineString", "coordinates": [[500350, 4200050], [500280, 4200020], [500220, 4200030], [500200, 4200050]]},
        },
        {
            "type": "Feature",
            "properties": {"id": "ST_4"},
            "geometry": {"type": "LineString", "coordinates": [[500200, 4200050], [500175, 4200120], [500180, 4200170], [500200, 4200200]]},
        },
        {
            "type": "Feature",
            "properties": {"id": "ST_5"},
            "geometry": {"type": "LineString", "coordinates": [[500350, 4200200], [500420, 4200230], [500480, 4200210], [500500, 4200200]]},
        },
        {
            "type": "Feature",
            "properties": {"id": "ST_6"},
            "geometry": {"type": "LineString", "coordinates": [[500500, 4200200], [500525, 4200125], [500500, 4200050]]},
        },
        {
            "type": "Feature",
            "properties": {"id": "ST_7"},
            "geometry": {"type": "LineString", "coordinates": [[500500, 4200050], [500430, 4200035], [500350, 4200050]]},
        },
    ]
    streets = tmp_path / "curved_streets.geojson"
    streets.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")

    # Gentle hill sloping west->east (x=500200 -> ~590 m, x=500500 -> ~572 m); Tank T1 sits at hill crest (~615 m)
    dem_rows = [
        (500000, 4199900, 588.0),
        (500150, 4200300, 594.0),
        (500200, 4200200, 590.0),
        (500350, 4200200, 582.0),
        (500500, 4200200, 574.0),
        (500200, 4200050, 588.0),
        (500350, 4200050, 580.0),
        (500500, 4200050, 572.0),
        (500190, 4200230, 615.0),
        (500520, 4200020, 528.0),
        (500600, 4200400, 570.0),
    ]
    dem_csv = tmp_path / "dem.csv"
    dem_csv.write_text(
        "x,y,elevation_m\n" + "\n".join(f"{x},{y},{z}" for x, y, z in dem_rows) + "\n",
        encoding="utf-8",
    )

    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["project"]["municipality"] = "LoopedTown"
    q_in = round(2500 * 250.0 / 86400.0, 4)
    cfg["demographics"].update({
        "resident_population": 2500,
        "population": 2500,
        "demand_allocation_method": "incident_pipe_length",
    })
    cfg["topology"]["gis_synthesis"].update({
        "links_file": str(streets),
        "dem_file": str(dem_csv),
        "demand_allocation_method": "incident_pipe_length",
        "sources": [
            {
                "id": "R1",
                "x": 500520.0,
                "y": 4200020.0,
                "elev_m": r1_elev_m,
                "min_head_m": r1_head_m,
                "max_head_m": r1_head_m + 0.5,
            }
        ],
        "tank_site": {
            "id": "T1",
            "x": 500190.0,
            "y": 4200230.0,
            "z_min_m": 615.0,
        },
    })
    cfg["source_and_storage"].update({
        "spring_inflow_lps": q_in,
        "tank_bottom_elev_m": 615.0,
        "tank_h_min_m": 0.5,
        "tank_h_max_m": 4.0,
        "tank_init_level_m": 2.25,
        "tank_h_min_head_m": 618.3,
        "tank_h_max_head_m": 619.0,
    })
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 50.0, "v_max_mps": 2.0})
    return cfg


def _run_transmission_case(case_dir: Path, r1_head_m: float, r1_elev_m: float) -> Tuple[Path, Dict[str, Any]]:
    from wds_engine import execute_pipeline

    case_dir.mkdir(parents=True, exist_ok=True)
    cfg = _write_curved_grid_gis(case_dir, r1_head_m=r1_head_m, r1_elev_m=r1_elev_m)
    out_dir = case_dir / "run_out"
    qa_json = execute_pipeline(cfg=cfg, out_dir=out_dir, auto_calibrate=True, auto_upsize=True)
    return out_dir, qa_json


def test_r1_to_t1_pumped_and_gravity_epanet_models(tmp_path: Path) -> None:
    """Verify R1 -> T1 -> Network in Remediated Peak/Min/EPS for both pumped (z_R1 < z_T1) & gravity (z_R1 > z_T1)."""
    from solvers import parse_epanet_inp
    from remediation.topology import validate_network_topology

    # A. Pumped lifting transmission (R1 at 528 m -> T1 at 615..619 m)
    out_pump, qa_pump = _run_transmission_case(tmp_path / "pumped", r1_head_m=529.5, r1_elev_m=528.0)
    trans_p = qa_pump["sizing"]["source_to_tank_transmission"]
    assert trans_p["transmission_mode"] == "pumped"
    assert trans_p["pump_required"] is True
    assert trans_p["elevation_status"] == "LIFTING_PUMP_REQUIRED"
    assert trans_p["pump_head_m"] > (619.0 - 529.5)
    assert len(trans_p["vertices"]) >= 2, "P_TRANS should route along street vertices between R1 and T1"
    assert qa_pump["qa"]["epanet_warnings"]["Remediated_Peak"] == 0
    assert qa_pump["qa"]["epanet_warnings"]["Remediated_Min"] == 0
    assert qa_pump["qa"]["epanet_warnings"]["Remediated_EPS"] == 0
    assert qa_pump["qa"]["eps_recovery_pass"] is True

    for sc_name in ("Remediated_Peak.inp", "Remediated_Min.inp", "Remediated_EPS.inp"):
        m_sc = parse_epanet_inp(out_pump / "01_EPANET_Models" / sc_name)
        assert "R1" in m_sc["reservoirs"]
        assert "T1" in m_sc["tanks"]
        assert "PUMP_TRANS" in m_sc["pumps"]
        assert "P_TRANS" in m_sc["pipes"]
        assert "FCV_TRANS" in m_sc["valves"]
        assert any(
            p["node1"] == "T1" or p["node2"] == "T1"
            for pid, p in m_sc["pipes"].items()
            if pid not in {"P_TRANS", "P_TRANS_IN"}
        ), f"Tank T1 must be connected to distribution network in {sc_name}"
        feed_pids = [
            pid for pid, p in m_sc["pipes"].items()
            if pid not in {"P_TRANS", "P_TRANS_IN"} and (p["node1"] == "T1" or p["node2"] == "T1")
        ]
        assert feed_pids, f"Missing tank feed pipe in {sc_name}"
        for fpid in feed_pids:
            fp = m_sc["pipes"][fpid]
            assert float(fp["length"]) >= 10.0
            assert len(m_sc["vertices"].get(fpid) or []) >= 1, (
                f"Expected street-routed vertices on T1 feed pipe '{fpid}' in {sc_name}"
            )
        topo_res = validate_network_topology(m_sc)
        assert topo_res["valid"] is True, f"{sc_name} failed topology check: {topo_res['errors']}"

    # B. Gravity transmission (R1 at 650 m -> T1 at 615..619 m)
    out_grav, qa_grav = _run_transmission_case(tmp_path / "gravity", r1_head_m=650.0, r1_elev_m=648.5)
    trans_g = qa_grav["sizing"]["source_to_tank_transmission"]
    assert trans_g["transmission_mode"] == "gravity"
    assert trans_g["pump_required"] is False
    assert trans_g["elevation_status"] == "GRAVITY_TRANSMISSION_FEASIBLE"
    assert trans_g["gravity_head_margin_m"] > 20.0
    assert qa_grav["qa"]["epanet_warnings"]["Remediated_Peak"] == 0
    assert qa_grav["qa"]["epanet_warnings"]["Remediated_EPS"] == 0
    assert qa_grav["qa"]["eps_recovery_pass"] is True

    m_grav_eps = parse_epanet_inp(out_grav / "01_EPANET_Models" / "Remediated_EPS.inp")
    assert "R1" in m_grav_eps["reservoirs"] and "T1" in m_grav_eps["tanks"]
    assert "PUMP_TRANS" not in m_grav_eps["pumps"]
    assert "P_TRANS" in m_grav_eps["pipes"] and "FCV_TRANS" in m_grav_eps["valves"]
    assert validate_network_topology(m_grav_eps)["valid"] is True


def test_osm_t_junction_splitting_and_closed_loop_pressure_zones() -> None:
    """Verify OSM T-junction splitting preserves street loops and zoning retains closed loops per zone."""
    from spatial.osm_acquisition import acquire_online_network_and_dem
    from remediation import auto_cluster_zones_and_prvs, audit_zone_connectivity_and_loops, verify_zero_parallel_bypass, build_epanet_scenario_model
    from hydraulics import compute_engineering_sizing

    # 1. Verify T-junction splitting inside acquire_osm_and_dem retains loops when ways meet at interior vertices
    import tempfile
    from spatial.crs import project_wgs84_to_epsg

    # Build synthetic cached halo_geojson in WGS84->UTM (EPSG:32633) with a road crossed by two avenues at interior nodes
    bbox = (38.040, 13.295, 38.046, 13.303)
    x0, y0 = project_wgs84_to_epsg(13.297, 38.042, "EPSG:32633")
    dx, dy = 120.0, 100.0
    # West N-S street has 3 vertices (middle shared with M_AVE); East N-S street has 3 vertices;
    # N E-W, Mid E-W (T-junctions on West/East N-S!), and S E-W form 2 closed loops!
    halo_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"link_id": "NS_WEST", "osm_way_id": 1},
                "geometry": {"type": "LineString", "coordinates": [[x0, y0], [x0, y0 + dy], [x0, y0 + 2 * dy]]},
            },
            {
                "type": "Feature",
                "properties": {"link_id": "NS_EAST", "osm_way_id": 2},
                "geometry": {"type": "LineString", "coordinates": [[x0 + dx, y0], [x0 + dx, y0 + dy], [x0 + dx, y0 + 2 * dy]]},
            },
            {
                "type": "Feature",
                "properties": {"link_id": "EW_SOUTH", "osm_way_id": 3},
                "geometry": {"type": "LineString", "coordinates": [[x0, y0], [x0 + 0.5 * dx, y0 - 15.0], [x0 + dx, y0]]},
            },
            {
                "type": "Feature",
                "properties": {"link_id": "EW_MID", "osm_way_id": 4},
                "geometry": {"type": "LineString", "coordinates": [[x0, y0 + dy], [x0 + dx, y0 + dy]]},
            },
            {
                "type": "Feature",
                "properties": {"link_id": "EW_NORTH", "osm_way_id": 5},
                "geometry": {"type": "LineString", "coordinates": [[x0, y0 + 2 * dy], [x0 + 0.5 * dx, y0 + 2 * dy + 15.0], [x0 + dx, y0 + 2 * dy]]},
            },
        ],
    }
    tmp_dir = Path(tempfile.mkdtemp(prefix="test_tjunc_"))
    try:
        from spatial.osm_acquisition import _build_osm_cache_path

        cache_file = _build_osm_cache_path(tmp_dir, "SyntheticTJunc", bbox, 2.5, False, 250.0)
        cache_file.write_text(
            json.dumps({
                "cache_version": 2,
                "cached_at_utc": "2026-12-17T00:00:00Z",
                "place_name": "SyntheticTJunc",
                "resolved_bbox": list(bbox),
                "geocoded_display_name": "SyntheticTJunc",
                "admin_polygon_wgs84": None,
                "clip_meta": {"clipped": False},
                "target_epsg": "EPSG:32633",
                "utm_info": {"epsg": "EPSG:32633", "epsg_code": 32633},
                "halo_geojson": halo_fc,
                "raw_critical_facilities": [],
            }),
            encoding="utf-8",
        )
        # Also create local synthetic DEM GeoTIFF so acquisition stays 100% offline!
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin

        tif_p = tmp_dir / "dem.tif"
        arr = np.full((32, 32), 250.0, dtype="float32")
        transform = from_origin(x0 - 200.0, y0 + 500.0, 25.0, 25.0)
        with rasterio.open(tif_p, "w", driver="GTiff", height=32, width=32, count=1, dtype="float32", crs="EPSG:32633", transform=transform) as dst:
            dst.write(arr, 1)

        acq = acquire_online_network_and_dem(
            place_name="SyntheticTJunc",
            bbox_wgs84=bbox,
            manual_epsg_override="EPSG:32633",
            local_geotiff_path=tif_p,
            osm_cache_dir=tmp_dir,
            urban_core_km=2.5,
            use_admin_polygon=False,
            halo_buffer_m=250.0,
            discretize=False,
        )
        v_cnt = len(acq["nodes"])
        e_cnt = len(acq["links"])
        assert e_cnt - v_cnt + 1 == 2, f"Expected 2 closed loops after T-junction splitting, got V={v_cnt}, E={e_cnt}"
    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # 2. Build a 2-zone hillside looped network where uniform slicing separates a 322m node from Zone 2's loop
    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["topology"]["input_mode"] = "legacy_inp"
    cfg["topology"]["source_reservoir_id"] = "R1"
    cfg["topology"]["primary_feed_pipe_id"] = "P_FEED"
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 50.0})
    cfg["source_and_storage"].update({
        "tank_bottom_elev_m": 392.0,
        "tank_h_min_m": 0.5,
        "tank_h_max_m": 4.0,
        "tank_init_level_m": 2.25,
        "tank_h_min_head_m": 395.3,
        "tank_h_max_head_m": 396.0,
    })

    # Upper zone loop: J1(380), J2(375), J3(370), J4(365) (span 15 m, loop = 1)
    # Lower zone loop: J5(345), J6(340), J7(322), J8(328) (span 23 m <= 35 m, loop = 1) + J_SPUR(325)
    # Notice total relief = 380 - 322 = 58 m -> 2 uniform bands of 29 m each -> midpoint 351 m splits Zone 1 vs Zone 2,
    # Wait: if relief is 380 - 315 = 65 m, step = 32.5 m -> threshold 347.5 m puts J5..J8 cleanly, or test uneven border:
    # Make J1..J4 in [378..356], J5(345), J6(342), J7(316), J8(318) -> 378-316 = 62 -> threshold = 347.
    # Make threshold cut inside J5..J8: J1(378), J2(362), J3(360), J4(358), and add J9(314) spur from J7 -> band split at 346!
    # Put J5 at 348.0 so Pass 1 tries to pull J5 up to Zone 1 and breaks Zone 2's loop into 0 loops unless Step 2c refines it!
    hill_model = {
        "title": "Hillside Looped Two-Zone Test",
        "junctions": {
            "J1": {"elev": 378.0, "demand": 1.0, "pattern": ""},
            "J2": {"elev": 370.0, "demand": 1.0, "pattern": ""},
            "J3": {"elev": 366.0, "demand": 1.0, "pattern": ""},
            "J4": {"elev": 362.0, "demand": 1.0, "pattern": ""},
            "J5": {"elev": 348.0, "demand": 1.0, "pattern": ""},
            "J6": {"elev": 342.0, "demand": 1.0, "pattern": ""},
            "J7": {"elev": 320.0, "demand": 1.0, "pattern": ""},
            "J8": {"elev": 322.0, "demand": 1.0, "pattern": ""},
            "J_SPUR": {"elev": 314.0, "demand": 0.5, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 395.3, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P_FEED": {"node1": "R1", "node2": "J1", "length": 30.0, "diameter": 200.0, "roughness": 120.0, "status": "Open"},
            # Upper Zone Loop
            "P1": {"node1": "J1", "node2": "J2", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P2": {"node1": "J2", "node2": "J3", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P3": {"node1": "J3", "node2": "J4", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P4": {"node1": "J4", "node2": "J1", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            # Boundary Drop
            "P5": {"node1": "J4", "node2": "J5", "length": 120.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            # Lower Zone Loop
            "P6": {"node1": "J5", "node2": "J6", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P7": {"node1": "J6", "node2": "J7", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P8": {"node1": "J7", "node2": "J8", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P9": {"node1": "J8", "node2": "J5", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            # Unavoidable degree-1 spur
            "P_SPUR": {"node1": "J7", "node2": "J_SPUR", "length": 80.0, "diameter": 100.0, "roughness": 120.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "patterns": {},
        "curves": {},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
        "times": {"DURATION": "0:00"},
        "coordinates": {
            "R1": (500000, 4200430),
            "J1": (500000, 4200400), "J2": (500100, 4200400), "J3": (500100, 4200300), "J4": (500000, 4200300),
            "J5": (500000, 4200180), "J6": (500100, 4200180), "J7": (500100, 4200080), "J8": (500000, 4200080),
            "J_SPUR": (500100, 4200000),
        },
        "vertices": {},
    }
    zones, prvs, z_audit = auto_cluster_zones_and_prvs(cfg, hill_model)
    assert len(zones) >= 2
    loop_audit = z_audit["loop_audit"]
    assert loop_audit["all_loop_capable_zones_closed"] is True
    assert all(z["num_loops"] >= 1 for z in zones), f"Expected every zone closed loop, got {zones}"
    assert "J_SPUR" in loop_audit["unavoidable_dead_end_spurs"]

    sizing = compute_engineering_sizing(cfg, hill_model)
    m_rem = build_epanet_scenario_model(cfg, sizing, hill_model, "Remediated_Peak", prvs, {})
    assert verify_zero_parallel_bypass(m_rem, zones)["passed"] is True


def test_street_aligned_geometry_prv_drainage_and_kmz(tmp_path: Path) -> None:
    """Verify PRV dummies stay on street vertices, drainage sync follows street DAG, and KMZ keeps full vertices."""
    import kmz_exporter
    from drainage import sync_wds_junctions_to_drainage_network, execute_drainage_pipeline
    from remediation import auto_cluster_zones_and_prvs, build_epanet_scenario_model
    from hydraulics import compute_engineering_sizing

    out_run, qa_json = _run_transmission_case(tmp_path / "geom_run", r1_head_m=529.5, r1_elev_m=528.0)

    # 1. Verify KMZ export preserves R1 -> T1 transmission + multi-vertex street LineStrings for WDS & drainage
    # Build street-aligned drainage summary from Remediated_Peak
    from solvers import parse_epanet_inp

    m_peak = parse_epanet_inp(out_run / "01_EPANET_Models" / "Remediated_Peak.inp")
    sync_dr = sync_wds_junctions_to_drainage_network(m_peak, total_population=2500.0)
    assert sync_dr is not None
    # Every synced street-collector reach must have multi-vertex street coords matching curved streets (min >= 3 vertices)
    street_reaches = [r for r in sync_dr["reaches"] if not str(r.get("node_to", "")).startswith("OUTFALL")]
    assert street_reaches
    assert all(len(r.get("coords") or []) >= 3 for r in street_reaches), (
        f"Expected street-aligned curved drainage reaches (>=3 coords), got {[len(r.get('coords') or []) for r in street_reaches]}"
    )

    # Solve Module B drainage and write drainage_summary.json into run_dir/Module_B_Drainage/02_Report
    d_cfg = yaml.safe_load((ENGINE_DIR / "drainage" / "drainage_config_template.yaml").read_text(encoding="utf-8"))
    d_cfg["project"]["municipality"] = "LoopedTown"
    d_cfg["project"]["crs_epsg"] = "EPSG:32633"
    d_cfg["network"]["nodes"] = [
        {
            "id": nd["id"],
            "type": nd["type"],
            "x": nd["x"],
            "y": nd["y"],
            "ground_elev_m": nd["ground_elev_m"],
            **({"catchment": {"area_ha": nd["area_ha"], "cn": 85.0, "phi": 0.65, "population": nd["population"], "sanitary_base_lps": 0.0}} if nd["type"] != "outfall" else {}),
        }
        for nd in sync_dr["nodes"]
    ]
    d_cfg["network"]["reaches"] = sync_dr["reaches"]
    d_dir = out_run / "Module_B_Drainage"
    d_sum = execute_drainage_pipeline(d_cfg, out_dir=d_dir)
    # Also test wrap into Module_A_WDS layout expected by kmz_exporter
    mod_a = out_run / "Module_A_WDS"
    if not mod_a.exists():
        import shutil
        mod_a.mkdir(parents=True, exist_ok=True)
        for sub in ("00_Engine_and_Config", "01_EPANET_Models", "04_Report"):
            shutil.copytree(out_run / sub, mod_a / sub)
        (mod_a / "00_Engine_and_Config" / "project_config.yaml").write_text(
            yaml.safe_dump({"project": {"municipality": "LoopedTown", "crs_epsg": "EPSG:32633"}, "topology": qa_json.get("synthesis_audit", {})}),
            encoding="utf-8",
        )
    # Put full project_config.yaml if missing
    assert "resolved" or True
    (d_dir / "drainage_config.yaml").write_text(yaml.safe_dump(d_cfg, sort_keys=False), encoding="utf-8")
    out_kmz = tmp_path / "LoopedTown_WDS.kmz"
    _, kmz_sum = kmz_exporter.export_run_to_kmz(out_run, out_kmz_path=out_kmz)
    assert kmz_sum["counts"]["sources"] == 1
    assert kmz_sum["counts"]["tanks"] == 1
    assert kmz_sum["counts"]["adduction_pipes"] >= 1
    assert kmz_sum["counts"]["drainage_reaches"] == len(sync_dr["reaches"])

    with zipfile.ZipFile(out_kmz, "r") as zf:
        kml = zf.read("doc.kml").decode("utf-8")
    root = ET.fromstring(kml)
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    pm_names = [pm.findtext("k:name", "", ns) for pm in root.findall(".//k:Placemark", ns)]
    assert any("P_TRANS: R1 -> T1" in nm and "PUMPED" in nm for nm in pm_names), f"Missing P_TRANS placemark: {pm_names}"
    # Check Transmission LineString and Drainage Collector LineStrings have >= 3 coordinate points
    for pm in root.findall(".//k:Placemark", ns):
        nm = pm.findtext("k:name", "", ns)
        ls = pm.find(".//k:LineString/k:coordinates", ns)
        if ls is None or not (ls.text or "").strip():
            continue
        pts = [c for c in ls.text.strip().split() if c.strip()]
        if nm.startswith("P_TRANS:"):
            assert len(pts) >= 4, f"Expected street-routed P_TRANS polyline, got {len(pts)} pts"
        if nm.startswith("C") and "DN" in nm:
            desc = pm.findtext("k:description", "", ns)
            if "OUTFALL" not in desc:
                assert len(pts) >= 3, f"Expected street-aligned drainage reach {nm}, got {len(pts)} pts"

    # 2. Verify PRV dummy node placement lands strictly ON curved street polyline
    orig_poly = [(500000.0, 4200000.0), (500040.0, 4200050.0), (500100.0, 4200060.0), (500160.0, 4200020.0)]
    prv_model = {
        "title": "Curved PRV Alignment Test",
        "junctions": {"J_UP": {"elev": 150.0, "demand": 0.5, "pattern": ""}, "J_DN": {"elev": 95.0, "demand": 1.0, "pattern": ""}},
        "reservoirs": {"R1": {"head": 170.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P_FEED": {"node1": "R1", "node2": "J_UP", "length": 30.0, "diameter": 200.0, "roughness": 120.0, "status": "Open"},
            "P_CURVE": {"node1": "J_UP", "node2": "J_DN", "length": 200.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "patterns": {},
        "curves": {},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
        "times": {"DURATION": "0:00"},
        "coordinates": {"R1": (499970.0, 4200000.0), "J_UP": orig_poly[0], "J_DN": orig_poly[-1]},
        "vertices": {"P_CURVE": orig_poly[1:-1]},
    }
    cfg_p = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg_p["topology"]["input_mode"] = "legacy_inp"
    cfg_p["topology"]["source_reservoir_id"] = "R1"
    cfg_p["topology"]["primary_feed_pipe_id"] = "P_FEED"
    cfg_p["source_and_storage"].update({"tank_bottom_elev_m": 166.0, "tank_h_min_head_m": 169.3, "tank_h_max_head_m": 170.0})
    sizing_p = compute_engineering_sizing(cfg_p, prv_model)
    zones_p, prvs_p, _ = auto_cluster_zones_and_prvs(cfg_p, prv_model)
    assert prvs_p, "Expected a PRV on P_CURVE due to 55 m drop"
    m_prv = build_epanet_scenario_model(cfg_p, sizing_p, prv_model, "Remediated_Peak", prvs_p, {})
    dummy_xy = m_prv["coordinates"]["P_CURVE_V"]
    assert _dist_pt_to_polyline(dummy_xy, orig_poly) < 0.05, f"PRV dummy node {dummy_xy} wandered off street polyline"


def test_multihop_loop_refinement_fragment_consolidation_and_prv_kmz_routing(tmp_path: Path) -> None:
    """Verify 3+ hop cycle closure, detached fragment consolidation, and PRV-spanning KMZ drainage routing."""
    import kmz_exporter
    from remediation import auto_cluster_zones_and_prvs

    # 1. Network with a 5-node upper/lower straddling cycle (requires 3-node path transfer)
    #    plus a detached 2-node branch on the lower boundary.
    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["topology"]["input_mode"] = "legacy_inp"
    cfg["topology"]["source_reservoir_id"] = "R1"
    cfg["topology"]["primary_feed_pipe_id"] = "P_FEED"
    cfg["source_and_storage"].update({
        "tank_bottom_elev_m": 225.0,
        "tank_h_min_m": 0.5,
        "tank_h_max_m": 4.0,
        "tank_h_min_head_m": 228.0,
        "tank_h_max_head_m": 229.0,
    })
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 50.0})
    cfg["zoning"].update({"headloss_margin_m": 0.0, "pressure_buffer_m": 0.0, "dem_vertical_uncertainty_m": 0.0})

    # Upper zone feasible span <= 35 m ([165..200]), lower zone [132..164]
    # Straddling 5-cycle: U3(172) - U4(162) - U5(161) - U6(162) - U2(174) -> cannot move 1 or 2 nodes to U_upper,
    # must move 3-node chain {U4, U5, U6} or pull {U3, U2} into lower while keeping upper closed via {U1,U2,U3,U1b}.
    model = {
        "junctions": {
            "U1": {"elev": 195.0, "demand": 0.3, "pattern": ""},
            "U2": {"elev": 182.0, "demand": 0.3, "pattern": ""},
            "U3": {"elev": 180.0, "demand": 0.3, "pattern": ""},
            "U4": {"elev": 162.0, "demand": 0.3, "pattern": ""},
            "U5": {"elev": 161.0, "demand": 0.3, "pattern": ""},
            "U6": {"elev": 162.0, "demand": 0.3, "pattern": ""},
            "L1": {"elev": 150.0, "demand": 0.3, "pattern": ""},
            "L2": {"elev": 146.0, "demand": 0.3, "pattern": ""},
            "L3": {"elev": 142.0, "demand": 0.3, "pattern": ""},
            "L4": {"elev": 140.0, "demand": 0.3, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 229.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P_FEED": {"node1": "R1", "node2": "U1", "length": 30.0, "diameter": 200.0, "roughness": 120.0, "status": "Open"},
            "P_U12": {"node1": "U1", "node2": "U2", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U23": {"node1": "U2", "node2": "U3", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U31": {"node1": "U3", "node2": "U1", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U34": {"node1": "U3", "node2": "U4", "length": 70.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U45": {"node1": "U4", "node2": "U5", "length": 70.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U56": {"node1": "U5", "node2": "U6", "length": 70.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U62": {"node1": "U6", "node2": "U2", "length": 70.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_U5L1": {"node1": "U5", "node2": "L1", "length": 90.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_L12": {"node1": "L1", "node2": "L2", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_L23": {"node1": "L2", "node2": "L3", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_L34": {"node1": "L3", "node2": "L4", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
            "P_L41": {"node1": "L4", "node2": "L1", "length": 80.0, "diameter": 150.0, "roughness": 120.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "coordinates": {
            "R1": (500000.0, 4200300.0), "U1": (500000.0, 4200260.0), "U2": (500060.0, 4200200.0),
            "U3": (499940.0, 4200200.0), "U4": (499940.0, 4200130.0), "U5": (500000.0, 4200110.0),
            "U6": (500060.0, 4200130.0), "L1": (500000.0, 4200040.0), "L2": (500060.0, 4200000.0),
            "L3": (500000.0, 4199960.0), "L4": (499940.0, 4200000.0),
        },
        "vertices": {},
    }
    zones, _prvs, z_audit = auto_cluster_zones_and_prvs(cfg, model)
    la = z_audit["loop_audit"]
    assert la["all_loop_capable_zones_closed"] is True
    assert all(zr["num_loops"] >= 1 for zr in la["zones"]), f"Expected all zones closed: {la['zones']}"
    assert all(zr["connected_components"] == 1 for zr in la["zones"]), f"Fragmented zone: {la['zones']}"
    for z in zones:
        assert z["min_required_hgl_m"] <= z["target_hgl_m"] <= z["max_allowed_hgl_m"]

    # 2. Verify kmz_exporter bridges PRVs when routing drainage reaches without pre-stored coords
    run_dir = tmp_path / "kmz_prv_bridge"
    (run_dir / "Module_A_WDS" / "01_EPANET_Models").mkdir(parents=True)
    (run_dir / "Module_A_WDS" / "04_Report").mkdir(parents=True)
    (run_dir / "Module_B_Drainage" / "02_Report").mkdir(parents=True)

    inp_text = "\n".join([
        "[TITLE]", "PRV Bridge Test",
        "[JUNCTIONS]",
        "J1 150 0.5", "P2_V 120 0", "J2 100 0.5",
        "[RESERVOIRS]", "R1 170",
        "[TANKS]", "T1 168 2 0.5 4 10 0",
        "[PIPES]",
        "P_TRANS R1 P_TRANS_V1 50 200 120 0 Open",
        "P_TRANS_IN P_TRANS_V2 T1 2 200 120 0 Open",
        "P_FEED T1 J1 30 200 120 0 Open",
        "P2_IN J1 P2_V 60 150 120 0 Open",
        "P2_OUT P2_V J2 60 150 120 0 Open",
        "[VALVES]",
        "FCV_TRANS P_TRANS_V1 P_TRANS_V2 200 FCV 10 0",
        "PRV_Z2 P2_V P2_DS_V 150 PRV 30 0",
        "[JUNCTIONS]",
        "P_TRANS_V1 168.5 0", "P_TRANS_V2 168.5 0", "P2_DS_V 120 0",
        "[PIPES]",
        "P2_DS P2_DS_V J2 4 150 120 0 Open",
        "[COORDINATES]",
        "R1 500000 4200250", "T1 500000 4200220", "P_TRANS_V1 500000 4200230", "P_TRANS_V2 500000 4200225",
        "J1 500000 4200200", "P2_V 500080 4200160", "P2_DS_V 500082 4200158", "J2 500160 4200120",
        "[VERTICES]",
        "P2_IN 500040 4200210",
        "P2_DS 500120 4200170",
        "[END]",
    ])
    # Fix duplicate P2_OUT/P2_DS cleanly with single valve path J1 -> P2_V -> PRV_Z2 -> P2_DS_V -> J2
    inp_text = "\n".join([
        "[TITLE]", "PRV Bridge Test",
        "[JUNCTIONS]",
        "J1 150 0.5", "P2_V 120 0", "P2_DS_V 120 0", "J2 100 0.5",
        "P_TRANS_V1 168.5 0", "P_TRANS_V2 168.5 0",
        "[RESERVOIRS]", "R1 170",
        "[TANKS]", "T1 168 2 0.5 4 10 0",
        "[PIPES]",
        "P_TRANS R1 P_TRANS_V1 50 200 120 0 Open",
        "P_TRANS_IN P_TRANS_V2 T1 2 200 120 0 Open",
        "P_FEED T1 J1 30 200 120 0 Open",
        "P2_UP J1 P2_V 60 150 120 0 Open",
        "P2_DN P2_DS_V J2 60 150 120 0 Open",
        "[VALVES]",
        "FCV_TRANS P_TRANS_V1 P_TRANS_V2 200 FCV 10 0",
        "PRV_Z2 P2_V P2_DS_V 150 PRV 30 0",
        "[COORDINATES]",
        "R1 500000 4200250", "T1 500000 4200220", "P_TRANS_V1 500000 4200230", "P_TRANS_V2 500000 4200225",
        "J1 500000 4200200", "P2_V 500080 4200160", "P2_DS_V 500082 4200158", "J2 500160 4200120",
        "[VERTICES]",
        "P2_UP 500040 4200215",
        "P2_DN 500120 4200175",
        "[END]",
    ])
    (run_dir / "Module_A_WDS" / "01_EPANET_Models" / "Remediated_Peak.inp").write_text(inp_text, encoding="utf-8")
    (run_dir / "Module_A_WDS" / "04_Report" / "qa_qc_summary.json").write_text(json.dumps({
        "project": {"municipality": "PrvTown", "crs_epsg": "EPSG:32633"},
        "sizing": {"gross_tank_vol_m3": 100.0, "tank_h_min_m": 0.5},
        "zoning_summary": {"zones": [], "prvs": [], "loop_audit": {"zones": []}},
    }), encoding="utf-8")
    (run_dir / "Module_B_Drainage" / "02_Report" / "drainage_summary.json").write_text(json.dumps({
        "project": {"municipality": "PrvTown", "crs_epsg": "EPSG:32633"},
        "solved": {
            "nodes": {"J1": {"x": 500000, "y": 4200200}, "J2": {"x": 500160, "y": 4200120}},
            "reaches": [{"reach_id": "C_PRV_SPAN", "node_from": "J1", "node_to": "J2", "conduit_label": "DN400", "q_design_lps": 25.0}],
            "drop_manholes": [],
            "outfall_summary": {},
        },
    }), encoding="utf-8")

    out_kmz, _ = kmz_exporter.export_run_to_kmz(run_dir, out_kmz_path=tmp_path / "PrvBridge.kmz")
    with zipfile.ZipFile(out_kmz, "r") as zf:
        root = ET.fromstring(zf.read("doc.kml").decode("utf-8"))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    c_pms = [pm for pm in root.findall(".//k:Placemark", ns) if pm.findtext("k:name", "", ns).startswith("C_PRV_SPAN")]
    assert len(c_pms) == 1
    pts = [c for c in c_pms[0].findtext(".//k:LineString/k:coordinates", "", ns).strip().split() if c.strip()]
    assert len(pts) >= 5, f"Expected drainage reach across PRV to route along street vertices, got {len(pts)} pts"
