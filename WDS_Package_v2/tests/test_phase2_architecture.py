"""Phase 2 architectural & location-agnostic contract verification tests."""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import yaml

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def test_location_agnostic_kmz_exporter_on_synthetic_utm_run(tmp_path: Path) -> None:
    import kmz_exporter

    run_dir = tmp_path / "testville_run"
    cfg_dir = run_dir / "Module_A_WDS" / "00_Engine_and_Config"
    mod_dir = run_dir / "Module_A_WDS" / "01_EPANET_Models"
    rep_dir = run_dir / "Module_A_WDS" / "04_Report"
    cfg_dir.mkdir(parents=True)
    mod_dir.mkdir(parents=True)
    rep_dir.mkdir(parents=True)

    (run_dir / "master_summary.json").write_text(
        json.dumps({"project": {"municipality": "Testville", "crs_epsg": "EPSG:32618"}}),
        encoding="utf-8",
    )
    (rep_dir / "qa_qc_summary.json").write_text(
        json.dumps(
            {
                "project": {"municipality": "Testville", "crs_epsg": "EPSG:32618"},
                "sizing": {"gross_tank_vol_m3": 450.0, "tank_h_min_m": 0.5},
                "zoning_summary": {
                    "zones": [{"name": "Zone 1 (100-120 m)", "junctions": ["J1", "J2"]}],
                    "prvs": [
                        {
                            "id": "PRV_1",
                            "pipe_id": "P2",
                            "upstream_node": "J1",
                            "downstream_node": "J2",
                            "dummy_node": "P2_V",
                            "diameter_mm": 100,
                            "setting_m": 25.0,
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    (cfg_dir / "project_config.yaml").write_text(
        yaml.safe_dump({"project": {"municipality": "Testville", "crs_epsg": "EPSG:32618"}}),
        encoding="utf-8",
    )
    (cfg_dir / "gis_synthesis_audit.json").write_text(
        json.dumps(
            {
                "sources": [{"id": "R1", "x": 583960.0, "y": 4507523.0, "ground_elev_m": 150.0}],
                "tank_site": {"id": "T1", "x": 584010.0, "y": 4507500.0, "z_min_m": 140.0},
            }
        ),
        encoding="utf-8",
    )
    (mod_dir / "Remediated_Peak.inp").write_text(
        "[TITLE]\nTestville\n"
        "[JUNCTIONS]\nJ1 115.0 1.2\nJ2 102.0 1.5\nP2_V 115.0 0.0\n"
        "[RESERVOIRS]\nR1 150.0\n"
        "[PIPES]\nP1 T1 J1 120.0 150.0 120 0 Open\nP2 J1 P2_V 200.0 100.0 120 0 Open\n"
        "[VALVES]\nPRV_1 P2_V J2 100.0 PRV 25.0 0\n"
        "[COORDINATES]\nR1 583960.0 4507523.0\nT1 584010.0 4507500.0\nJ1 584100.0 4507400.0\nP2_V 584150.0 4507350.0\nJ2 584200.0 4507300.0\n"
        "[END]\n",
        encoding="utf-8",
    )

    out_path, summary = kmz_exporter.export_run_to_kmz(run_dir)
    assert out_path.name == "Testville_WDS_Network.kmz"
    assert out_path.exists()
    assert summary["source_crs"] == "EPSG:32618"
    assert summary["target_crs"] == "EPSG:4326"
    lat_c, lon_c = summary["center_wgs84"]
    assert 40.5 <= lat_c <= 40.9 and -74.2 <= lon_c <= -73.8
    assert summary["counts"]["sources"] == 1
    assert summary["counts"]["tanks"] == 1
    assert summary["counts"]["prvs"] == 1
    assert summary["counts"]["junctions"] == 2
    assert summary["counts"]["pipes"] == 2

    with zipfile.ZipFile(out_path, "r") as zf:
        kml = zf.read("doc.kml").decode("utf-8")
    root = ET.fromstring(kml)
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    assert "Testville" in (root.findtext("k:Document/k:name", "", ns))


def test_solver_backends_collision_resolved_and_dead_symbol_removed() -> None:
    import network_remediator
    import solver_backends
    import solvers

    assert not (ENGINE_DIR / "solver_backends").exists(), "Colliding solver_backends/ dir must be removed"
    assert (ENGINE_DIR / "solvers" / "stubs" / "source_provenance.json").exists()
    assert (ENGINE_DIR / "solvers" / "stubs" / "epanet_c_api_stub.py").exists()
    assert (ENGINE_DIR / "solvers" / "stubs" / "swmm_c_api_stub.py").exists()
    assert not hasattr(network_remediator, "_all_node_ids")
    for sym in solvers.__all__:
        assert getattr(solver_backends, sym) is getattr(solvers, sym)


def test_spatial_package_headless_and_data_acquisition_facade_parity() -> None:
    import subprocess

    # 1. Headless core import check: spatial package imports cleanly with streamlit blocked
    code = (
        "import sys; sys.dont_write_bytecode = True; "
        "sys.modules['streamlit'] = None; sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "import spatial; from spatial import crs, dem, gis_io, discretization, osm_acquisition, parsers, standards; "
        "assert hasattr(spatial, 'detect_utm_crs_from_wgs84') and hasattr(spatial, 'acquire_online_network_and_dem')"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Headless spatial import failed: {proc.stderr}"

    # 2. Facade parity: WDS_UI/data_acquisition re-exports core spatial symbols
    ui_dir = ENGINE_DIR.parent / "WDS_UI"
    if str(ui_dir) not in sys.path:
        sys.path.insert(0, str(ui_dir))
    import data_acquisition
    import hydraulics_sizing
    import spatial

    for sym in ("detect_utm_crs_from_wgs84", "sample_dem_with_provenance", "parse_diurnal_pattern_file", "discretize_geojson_street_network"):
        assert getattr(data_acquisition, sym) is getattr(spatial, sym)
    for sym in ("validate_projected_metric_crs", "wgs84_to_utm", "load_gis_nodes", "load_gis_links", "sample_dem_elevations", "discretize_and_simplify_network"):
        assert getattr(hydraulics_sizing, sym) is getattr(spatial, sym)


def test_core_module_a_facades_and_headless_isolation() -> None:
    import subprocess
    import hydraulics
    import hydraulics_sizing
    import network_remediator
    import qa_qc_auditor
    import remediation
    import report_builder
    import reporting

    # 1. Headless isolation across all core subpackages and facades
    code = (
        "import sys; sys.dont_write_bytecode = True; "
        "sys.modules['streamlit'] = None; sys.modules['plotly'] = None; "
        f"sys.path.insert(0, {str(ENGINE_DIR)!r}); "
        "import spatial, hydraulics, remediation, solvers, reporting, drainage, kmz_exporter; "
        "import hydraulics_sizing, network_remediator, solver_backends, qa_qc_auditor, report_builder, wds_engine"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Headless core import failed: {proc.stderr}"

    # 2. Facade parity across Module A facades
    for sym in ("compute_engineering_sizing", "compute_tank_geometry", "run_n_minus_1_reliability_audit", "validate_project_inputs"):
        assert getattr(hydraulics_sizing, sym) is getattr(hydraulics, sym)
    for sym in ("CalibrationConvergenceError", "validate_network_topology", "auto_cluster_zones_and_prvs", "remediate_and_calibrate"):
        assert getattr(network_remediator, sym) is getattr(remediation, sym)
    for sym in ("parse_epanet_rpt", "parse_swmm_rpt_continuity", "run_qa_qc_audit"):
        assert getattr(qa_qc_auditor, sym) is getattr(reporting, sym)
    for sym in ("build_wds_hgl_profile", "generate_figures", "generate_excel_audit", "generate_markdown_report"):
        assert getattr(report_builder, sym) is getattr(reporting, sym)


def test_mode2_drainage_only_kmz_exporter(tmp_path: Path) -> None:
    import kmz_exporter

    run_dir = tmp_path / "drainage_only_run"
    rep_dir = run_dir / "02_Report"
    rep_dir.mkdir(parents=True)

    (run_dir / "master_summary.json").write_text(
        json.dumps(
            {
                "execution_mode": "Mode 2: Drainage Collectors Only",
                "project": {"municipality": "Drainville", "crs_epsg": "EPSG:32618"},
            }
        ),
        encoding="utf-8",
    )
    (rep_dir / "drainage_summary.json").write_text(
        json.dumps(
            {
                "project": {"municipality": "Drainville", "crs_epsg": "EPSG:32618"},
                "solved": {
                    "nodes": {
                        "MH1": {"x": 584000.0, "y": 4507500.0},
                        "OF1": {"x": 584200.0, "y": 4507400.0},
                    },
                    "reaches": [
                        {
                            "reach_id": "C1",
                            "node_from": "MH1",
                            "node_to": "OF1",
                            "conduit_label": "DN500",
                            "shape": "circular",
                            "q_design_lps": 145.2,
                        }
                    ],
                    "drop_manholes": [{"node_id": "MH1", "drop_height_m": 1.35}],
                    "outfall_summary": {"OF1": {"peak_discharge_lps": 145.2}},
                },
            }
        ),
        encoding="utf-8",
    )

    out_path, summary = kmz_exporter.export_run_to_kmz(run_dir)
    assert out_path.name == "Drainville_Drainage_Network.kmz"
    assert out_path.exists()
    assert summary["counts"]["sources"] == 0
    assert summary["counts"]["pipes"] == 0
    assert summary["counts"]["drainage_reaches"] == 1
    assert summary["counts"]["drainage_drop_manholes"] == 1
    lat_c, lon_c = summary["center_wgs84"]
    assert 40.5 <= lat_c <= 40.9 and -74.2 <= lon_c <= -73.8

    with zipfile.ZipFile(out_path, "r") as zf:
        kml = zf.read("doc.kml").decode("utf-8")
    root = ET.fromstring(kml)
    assert "Drainville" in kml
    assert "Drainage Collectors" in kml
    assert "C1 (DN500)" in kml
    assert "Drop MH MH1" in kml
    assert root.tag.endswith("kml")


def test_full_legacy_facade_symbol_parity(tmp_path: Path) -> None:
    repo_root = ENGINE_DIR.parent
    ui_dir = repo_root / "WDS_UI"
    for p_str in (str(repo_root), str(ui_dir)):
        if p_str not in sys.path:
            sys.path.insert(0, p_str)

    import data_acquisition
    import export_altofonte_kmz
    import hydraulics
    import hydraulics_sizing
    import kmz_exporter
    import network_remediator
    import qa_qc_auditor
    import remediation
    import report_builder
    import reporting
    import solver_backends
    import solvers
    import spatial
    from state.critical_facilities import reconcile_edited_critical_facilities
    from viz.map_picker import resolve_map_click_pick

    # 1. Core facades: 100% __all__ parity
    assert hasattr(solver_backends, "__all__") and set(solver_backends.__all__) == set(solvers.__all__)
    for sym in solver_backends.__all__:
        assert getattr(solver_backends, sym) is getattr(solvers, sym)

    for sym in hydraulics_sizing.__all__:
        canonical = (
            getattr(hydraulics, sym, None)
            or getattr(spatial, sym, None)
            or getattr(reporting.qa_qc, sym, None)
        )
        assert canonical is not None, f"Missing canonical target for hydraulics_sizing.{sym}"
        assert getattr(hydraulics_sizing, sym) is canonical

    for sym in network_remediator.__all__:
        assert getattr(network_remediator, sym) is getattr(remediation, sym)

    for sym in qa_qc_auditor.__all__:
        assert getattr(qa_qc_auditor, sym) is getattr(reporting, sym)
    assert qa_qc_auditor.parse_epanet_rpt is solvers.parse_epanet_rpt

    for sym in report_builder.__all__:
        assert getattr(report_builder, sym) is getattr(reporting, sym)

    # 2. Legacy KMZ shim parity
    assert hasattr(export_altofonte_kmz, "__all__") and set(export_altofonte_kmz.__all__) == {
        "build_run_kmz_bytes",
        "export_run_to_kmz",
    }
    for sym in export_altofonte_kmz.__all__:
        assert getattr(export_altofonte_kmz, sym) is getattr(kmz_exporter, sym)

    # 3. UI data_acquisition facade __all__, direct re-export parity, and _build_osm_cache_path forwarding
    assert hasattr(data_acquisition, "__all__") and len(data_acquisition.__all__) > 40
    wrapped_or_constants = {
        "requests",
        "UI_DIR",
        "CUSTOM_STANDARDS_PATH",
        "OSM_CACHE_DIR",
        "GEOFABRIK_CACHE_DIR",
        "_build_osm_cache_path",
        "list_cached_geofabrik_pbfs",
        "select_geofabrik_extract_for_bbox",
        "download_geofabrik_extract",
        "acquire_online_network_and_dem",
        "acquire_osm_and_dem",
        "load_regulatory_standards",
        "save_custom_regulatory_standard",
        "delete_custom_regulatory_standard",
        "reconcile_edited_critical_facilities",
        "resolve_map_click_pick",
        "allocate_population_with_provenance",
    }
    for sym in data_acquisition.__all__:
        assert hasattr(data_acquisition, sym), f"Missing attribute on data_acquisition: {sym}"
        if sym not in wrapped_or_constants:
            assert getattr(data_acquisition, sym) is getattr(spatial, sym)

    assert data_acquisition.allocate_population_with_provenance is hydraulics.allocate_population_with_provenance
    assert data_acquisition.reconcile_edited_critical_facilities is reconcile_edited_critical_facilities
    assert data_acquisition.resolve_map_click_pick is resolve_map_click_pick

    p_osm_kw = data_acquisition._build_osm_cache_path(
        osm_cache_dir=tmp_path,
        place_name="Test Town",
        bbox_wgs84=None,
        urban_core_km=2.5,
        use_admin_polygon=False,
        halo_buffer_m=250.0,
    )
    p_cache_kw = data_acquisition._build_osm_cache_path(
        cache_dir=tmp_path,
        place_name="Test Town",
        bbox_wgs84=None,
        urban_core_km=2.5,
        use_admin_polygon=False,
        halo_buffer_m=250.0,
    )
    p_pos = data_acquisition._build_osm_cache_path(tmp_path, "Test Town", None, 2.5, False, 250.0)
    p_default = data_acquisition._build_osm_cache_path(
        place_name="Test Town",
        bbox_wgs84=None,
        urban_core_km=2.5,
        use_admin_polygon=False,
        halo_buffer_m=250.0,
    )
    assert p_osm_kw == p_cache_kw == p_pos
    assert p_osm_kw.parent == tmp_path
    assert p_default.parent == data_acquisition.OSM_CACHE_DIR


def test_spatial_dedup_layer_order_and_stub_writer(tmp_path: Path) -> None:
    import ast
    import hydraulics
    import pytest
    import solvers
    import spatial

    # 1. Deduplicated spatial helpers & moved demographics allocator
    assert spatial._common._is_finite is spatial._common._is_finite_number
    assert spatial.dem._bilinear_grid is spatial.dem._bilinear_sample_grid
    assert not hasattr(spatial.discretization, "_import_core_discretizer")
    assert hydraulics.demographics.allocate_population_with_provenance.__module__ == "hydraulics.demographics"
    assert spatial.crs.wgs84_to_utm(15.0, 0.0, 32633) == (500000.0, 0.0)
    with pytest.raises(ValueError, match="Automatic WGS84"):
        spatial.crs.wgs84_to_utm(15.0, 0.0, 3857)

    # 2. Stub writer always writes under solvers/stubs (never solver_backends/)
    ep_prov = solvers.EngineSourceProvenance(engine="EPANET")
    sw_prov = solvers.EngineSourceProvenance(engine="EPA_SWMM")
    stub_dir = solvers.write_backend_stubs_and_metadata(tmp_path, ep_prov, sw_prov)
    assert stub_dir == tmp_path / "solvers" / "stubs"
    assert (stub_dir / "source_provenance.json").exists()
    assert (stub_dir / "epanet_c_api_stub.py").exists()
    assert (stub_dir / "swmm_c_api_stub.py").exists()
    assert not (tmp_path / "solver_backends").exists()

    # 3. Clean layer imports inside core modules (no qa_qc_auditor or solver_backends imports)
    for rel_path in (
        "hydraulics/reliability.py",
        "remediation/calibration.py",
        "kmz_exporter.py",
    ):
        tree = ast.parse((ENGINE_DIR / rel_path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            else:
                continue
            for mod in mods:
                top = mod.split(".")[0]
                assert top not in {"qa_qc_auditor", "solver_backends"}, f"{rel_path} still imports {mod}"


def test_shared_downstream_prv_inserts_stub_and_avoids_epanet_error_220(tmp_path: Path) -> None:
    import remediation
    import solvers

    cfg = {
        "project": {"title": "Shared Downstream PRV Test"},
        "topology": {"source_reservoir_id": "R1"},
        "source_and_storage": {
            "eps_convert_reservoir_to_tank": True,
            "tank_h_min_head_m": 210.0,
            "tank_h_max_head_m": 212.0,
        },
        "pipes": {"headloss_formula": "H-W", "baseline_roughness": 100.0, "remediated_roughness": 120.0},
    }
    sizing = {
        "rescaled_peak_lps": {"J1": 2.0, "J2": 2.0, "J3": 3.0},
        "rescaled_min_lps": {"J1": 0.5, "J2": 0.5, "J3": 1.0},
        "rescaled_avg_lps": {"J1": 1.2, "J2": 1.2, "J3": 1.8},
    }
    starter_model = {
        "junctions": {
            "J1": {"elev": 170.0, "demand": 2.0, "pattern": ""},
            "J2": {"elev": 168.0, "demand": 2.0, "pattern": ""},
            "J3": {"elev": 100.0, "demand": 3.0, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 210.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P_FEED_1": {"node1": "R1", "node2": "J1", "length": 100.0, "diameter": 200.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_FEED_2": {"node1": "R1", "node2": "J2", "length": 110.0, "diameter": 200.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_A": {"node1": "J1", "node2": "J3", "length": 120.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_B": {"node1": "J2", "node2": "J3", "length": 120.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "curves": {},
        "patterns": {"1": [1.0] * 24},
        "times": {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
        "coordinates": {
            "R1": (500000.0, 4200000.0),
            "J1": (500100.0, 4200000.0),
            "J2": (500000.0, 4200100.0),
            "J3": (500150.0, 4200150.0),
        },
    }
    zones = [
        {"name": "Zone 1", "junctions": ["J1", "J2"]},
        {"name": "Zone 2", "junctions": ["J3"]},
    ]
    prvs = [
        {
            "id": "PRV_Z2A",
            "pipe_id": "P_A",
            "upstream_node": "J1",
            "downstream_node": "J3",
            "dummy_node": "P_A_V",
            "diameter_mm": 150,
            "setting_m": 40.0,
            "zone_index": 1,
        },
        {
            "id": "PRV_Z2B",
            "pipe_id": "P_B",
            "upstream_node": "J2",
            "downstream_node": "J3",
            "dummy_node": "P_B_V",
            "diameter_mm": 150,
            "setting_m": 40.0,
            "zone_index": 1,
        },
    ]

    rem = remediation.build_epanet_scenario_model(cfg, sizing, starter_model, "Remediated_Peak", prvs, {})

    # First PRV uses J3 directly; second PRV creates P_B_DS_V + P_B_V_STUB so no two valves share a node
    assert "P_B_DS_V" in rem["junctions"]
    assert rem["junctions"]["P_B_DS_V"]["demand"] == 0.0
    assert "P_B_V_STUB" in rem["pipes"]
    valve_nodes = []
    for v in rem["valves"].values():
        valve_nodes.extend([v["node1"], v["node2"]])
    assert len(valve_nodes) == len(set(valve_nodes)), f"Valves share a node: {rem['valves']}"

    topo = remediation.validate_network_topology(rem)
    assert topo["valid"], topo["errors"]
    byp = remediation.verify_zero_parallel_bypass(rem, zones)
    assert byp["passed"], byp

    backend = solvers.EpanetBackend(solvers.EngineSourceProvenance(engine="EPANET"))
    inp_path = tmp_path / "shared_ds_prv.inp"
    rpt_path = tmp_path / "shared_ds_prv.rpt"
    solvers.write_epanet_inp(rem, inp_path)
    backend.run_inp(inp_path, rpt_path)
    rpt_txt = rpt_path.read_text(encoding="utf-8", errors="ignore")
    assert "Error 220" not in rpt_txt
    parsed = solvers.parse_epanet_rpt(rpt_path)
    j3_p = parsed["node_blocks"][0][1]["J3"]["pressure_m"]
    assert 39.0 <= j3_p <= 41.0




