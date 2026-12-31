# 02 — Exhaustive Function, Class, UI Section & Asset Catalog

> **Phase 1 Static Audit Deliverable** | Exhaustive two-axis inventory across `WDS_Package_v2/` and `WDS_UI/`, strictly synchronized with [code_catalog.csv](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/codebase_audit/code_catalog.csv).

---

## Summary Counts

- Python Modules: **20** (`30,294` lines total)
- Classes: **6**
- Top-Level Functions: **290**
- Procedural UI Sections: **16** (`4,736` lines in `WDS_UI/app.py` L2542–L7277)
- Runtime Assets: **25**
- Total Cataloged Entries: **357** (`Core Engine`: **197**, `UI Studio`: **160**)

---

## 1. Core Engine — Module A: Pressurized WDS, Solvers, QA/QC, Reporting & Tests

Module A implements the location-agnostic pressurized Water Distribution System pipeline across 9 Python files (`12,960` lines total: `4` classes, `125` top-level functions) and `17` runtime assets (EPANET 2.2 / EPA SWMM 5.2 DLLs, C headers, provenance JSON, YAML config template, requirements, README).

### `WDS_Package_v2/hydraulics_sizing.py` (5516 lines | 49 symbols)
- **Domain / Layer:** `Hydraulic Sizing, Tank Geometry & Network Synthesis` / `Core Engine`
- **Notes:** MONOLITH (5516L, 49 funcs); overlaps data_acquisition.py

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `resolve_dem_vertical_uncertainty_m` | `function` | L58–L134 | 77 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Provenance-aware DEM sigma_DEM resolver |
| `resolve_demographic_demands` | `function` | L137–L276 | 140 | Demographics, Demand Allocation & Diurnal Patterns | `Core Engine` | Resident + floating population demand validator |
| `_allocate_resident_and_floating_peak_demands` | `function` | L279–L323 | 45 | Demographics, Demand Allocation & Diurnal Patterns | `Core Engine` | Mass-conserving peak demand allocator |
| `compute_reservoir_siting_window` | `function` | L326–L499 | 174 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | 6-step reservoir elevation window & siting advisor |
| `_polyline_len_2d` | `function` | L506–L507 | 2 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | 2D polyline Euclidean length helper |
| `_interpolate_polyline_point` | `function` | L510–L529 | 20 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Arc-length polyline point interpolation |
| `_split_polyline_at_fractions` | `function` | L532–L577 | 46 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Exact length-preserving polyline splitter |
| `discretize_and_simplify_network` | `function` | L580–L998 | 419 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Core topological graph discretizer (419L); wrapped by data_acquisition |
| `is_discretization_enabled` | `function` | L1001–L1013 | 13 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Discretization config gate predicate |
| `discretize_epanet_model` | `function` | L1016–L1135 | 120 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | EPANET dict discretization preserving protected nodes |
| `validate_projected_metric_crs` | `function` | L1138–L1167 | 30 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Metric CRS validator rejecting geographic CRSs |
| `wgs84_to_utm` | `function` | L1170–L1223 | 54 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | DUPLICATE_CANDIDATE: overlaps project_wgs84_to_epsg in data_acquisition.py |
| `_is_finite_number` | `function` | L1226–L1232 | 7 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | DUPLICATE_HELPER: duplicated in drainage_hydrology.py and data_acquisition.py |
| `apply_gis_overlays` | `function` | L1235–L1280 | 46 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CSV GIS elevation & pipe length override loader |
| `colebrook_white_f` | `function` | L1283–L1298 | 16 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Iterative Colebrook-White Darcy friction solver |
| `detect_source_and_primary_feed` | `function` | L1301–L1326 | 26 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Primary source & feed pipe resolver |
| `validate_pipe_catalog` | `function` | L1329–L1414 | 86 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Commercial pipe catalog physical validator |
| `validate_project_inputs` | `function` | L1417–L1612 | 196 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Zero-assumption project config validation gate |
| `compute_engineering_sizing` | `function` | L1615–L1882 | 268 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Demand rescaling, tank sizing, feed sizing & aging check |
| `compute_tank_geometry` | `function` | L1885–L1962 | 78 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Structural circular/rectangular tank geometry |
| `_compute_clean_friction_loss_m` | `function` | L1965–L1986 | 22 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | H-W / D-W clean pipe head-loss calculator |
| `analyze_pipe_catalog_multi_constraint` | `function` | L1989–L2201 | 213 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | 5-constraint commercial pipe catalog analyzer |
| `size_feed_pipe` | `function` | L2204–L2346 | 143 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Gravity vs pumped transmission main sizer |
| `size_adduction_pipeline` | `function` | L2349–L2582 | 234 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Spring Tank -> Adduction -> Municipal Head Tank sizer |
| `_resolve_gis_path` | `function` | L2589–L2597 | 9 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | Relative/absolute GIS file path resolver |
| `_looks_like_wgs84_coords` | `function` | L2600–L2612 | 13 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Heuristic geographic vs planar coordinate detector |
| `_maybe_project_xy` | `function` | L2615–L2623 | 9 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Conditional WGS84-to-UTM coordinate projector |
| `_parse_wkt_linestring` | `function` | L2626–L2642 | 17 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | WKT LINESTRING / JSON coordinate parser |
| `_extract_kml_bytes` | `function` | L2645–L2653 | 9 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | KML/KMZ XML payload extractor |
| `_parse_kml_coord_text` | `function` | L2656–L2664 | 9 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | KML coordinate string parser |
| `load_gis_nodes` | `function` | L2667–L2809 | 143 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CSV/GeoJSON/KML/KMZ candidate node loader |
| `load_gis_links` | `function` | L2812–L2971 | 160 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CSV/GeoJSON/KML/KMZ street/pipe alignment loader |
| `_bilinear_sample_grid` | `function` | L2974–L2998 | 25 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | DUPLICATE_CANDIDATE: overlaps _bilinear_grid in data_acquisition.py |
| `_sample_geotiff_elevations` | `function` | L3001–L3134 | 134 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | DUPLICATE_CANDIDATE: overlaps _sample_geotiff_raw_with_crs in data_acquisition.py |
| `_interpolate_dem_points` | `function` | L3137–L3192 | 56 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | Delaunay TIN DEM point cloud interpolator |
| `sample_dem_elevations` | `function` | L3195–L3292 | 98 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | DUPLICATE_CANDIDATE: overlaps sample_dem_with_provenance in data_acquisition.py |
| `size_initial_network_pipes` | `function` | L3295–L3434 | 140 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | Spanning-tree continuity pipe sizer (D_init) |
| `synthesize_network_from_gis` | `function` | L3437–L4092 | 656 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `Core Engine` | End-to-end GIS-to-EPANET network synthesizer (656L) |
| `_get_node_boundary_flags` | `function` | L4099–L4105 | 7 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | Boundary-clipped & external-loop flag reader |
| `_build_active_undirected_links` | `function` | L4108–L4146 | 39 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | Undirected active link adjacency builder |
| `_tarjan_find_bridges` | `function` | L4149–L4186 | 38 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | Iterative Tarjan bridge-finding with multi-edges |
| `_bfs_reachable` | `function` | L4189–L4198 | 10 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | BFS reachability utility |
| `_estimate_topological_pipe_flows` | `function` | L4201–L4254 | 54 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | Resistance shortest-path flow estimator |
| `identify_critical_break_candidates` | `function` | L4257–L4471 | 215 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | SPOF bridge vs looped arterial break ranker |
| `design_isolation_valve_plan` | `function` | L4474–L4764 | 291 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | N/N-1 isolation valve placement planner |
| `_solve_pda_python_fallback` | `function` | L4767–L4993 | 227 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | Pure-Python Wagner PDA contingency solver |
| `run_n_minus_1_reliability_audit` | `function` | L4996–L5409 | 414 | Network Topology, N-1 Reliability & Isolation Valves | `Core Engine` | Full N-1 pipe breakage PDA & Todini IR audit (414L) |
| `extract_run_benchmark_metrics` | `function` | L5412–L5445 | 34 | QA/QC Auditing & Multi-Format Technical Reporting | `Core Engine` | Scalar benchmark metric extractor from qa_qc_summary |
| `build_baseline_comparison_table` | `function` | L5448–L5516 | 69 | QA/QC Auditing & Multi-Format Technical Reporting | `Core Engine` | Baseline vs current scenario delta builder |

### `WDS_Package_v2/network_remediator.py` (1356 lines | 12 symbols)
- **Domain / Layer:** `Elevation Zoning, Remediation & PRV Calibration` / `Core Engine`
- **Notes:** MONOLITH (1356L); split into remediation/

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `CalibrationConvergenceError` | `class` | L32–L37 | 6 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | PRV calibration non-convergence exception |
| `_all_node_ids` | `function` | L44–L49 | 6 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | UNUSED_SYMBOL: 0 callers across WDS_Package_v2 and WDS_UI |
| `_source_ids` | `function` | L52–L53 | 2 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Source reservoir/tank ID set |
| `_build_directed_hydraulic_graph` | `function` | L56–L109 | 54 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Directed open-flow graph across PIPES/PUMPS/VALVES |
| `validate_network_topology` | `function` | L112–L194 | 83 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Topology endpoint, loop, length & reachability validator |
| `verify_zero_parallel_bypass` | `function` | L197–L267 | 71 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Multi-hop cross-zone bypass path auditor |
| `_estimate_source_head_bounds` | `function` | L274–L306 | 33 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Min/max head bounds per source/pump |
| `auto_cluster_zones_and_prvs` | `function` | L309–L739 | 431 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Data-driven elevation zoning & series _V PRV insertion (431L) |
| `build_epanet_scenario_model` | `function` | L746–L983 | 238 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Scenario builder (Baseline, Peak, Min, EPS) |
| `_run_model` | `function` | L990–L995 | 6 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Candidate EPANET simulation wrapper |
| `_evaluate_candidate` | `function` | L998–L1038 | 41 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Violation counter & magnitude scorer |
| `remediate_and_calibrate` | `function` | L1041–L1356 | 316 | Elevation Zoning, Remediation & PRV Calibration | `Core Engine` | Closed-loop PRV calibration with rollback & upsizing (316L) |

### `WDS_Package_v2/solver_backends.py` (1139 lines | 12 symbols)
- **Domain / Layer:** `Solver Backends, C-API Bindings & Dual-Engine Verification` / `External Adapter / I/O`
- **Notes:** NAMING_COLLISION with WDS_Package_v2/solver_backends/ dir

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `EngineSourceProvenance` | `class` | L45–L59 | 15 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | NAMING_COLLISION: module vs solver_backends/ dir |
| `detect_compiler_toolchain` | `function` | L62–L67 | 6 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Checks gcc/cl/cmake on PATH for EPANET/SWMM provenance |
| `locate_external_sources` | `function` | L70–L89 | 20 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | DUPLICATE_HELPER: overlaps locate_external_sources in swmm_drainage_runner.py |
| `_find_matching_subdir` | `function` | L92–L100 | 9 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Engine C source directory finder |
| `parse_epanet_sources` | `function` | L103–L191 | 89 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | EPANET 2.2 C-header parser |
| `parse_swmm_sources` | `function` | L194–L295 | 102 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | EPA SWMM 5.2 C-header parser |
| `write_backend_stubs_and_metadata` | `function` | L298–L372 | 75 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Stub & source_provenance.json writer |
| `parse_epanet_inp` | `function` | L379–L472 | 94 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Native EPANET 2.2 .inp parser |
| `write_epanet_inp` | `function` | L475–L554 | 80 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Native EPANET 2.2 .inp writer |
| `EpanetBackend` | `class` | L561–L676 | 116 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Source-validated epanet22.dll ctypes wrapper |
| `SwmmBackend` | `class` | L687–L1125 | 439 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Source-validated swmm5.dll Dynamic-Wave converter & runner (439L) |
| `initialize_solver_backends` | `function` | L1128–L1139 | 12 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Solver discovery, header parse & DLL binding initializer |

### `WDS_Package_v2/solver_backends/epanet_c_api_stub.py` (250 lines | 0 symbols)
- **Domain / Layer:** `Solver Backends, C-API Bindings & Dual-Engine Verification` / `Runtime Asset`
- **Notes:** Auto-generated EPANET C-API stub; move out of colliding dir

*(Module contains auto-generated constant definitions only; zero top-level classes or functions.)*

### `WDS_Package_v2/solver_backends/swmm_c_api_stub.py` (231 lines | 0 symbols)
- **Domain / Layer:** `Solver Backends, C-API Bindings & Dual-Engine Verification` / `Runtime Asset`
- **Notes:** Auto-generated SWMM C-API stub; move out of colliding dir

*(Module contains auto-generated constant definitions only; zero top-level classes or functions.)*

### `WDS_Package_v2/qa_qc_auditor.py` (238 lines | 3 symbols)
- **Domain / Layer:** `QA/QC Auditing & Multi-Format Technical Reporting` / `Core Engine`
- **Notes:** Split into reporting/qa_qc.py

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `parse_epanet_rpt` | `function` | L19–L87 | 69 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | EPANET 2.2 .rpt parser |
| `parse_swmm_rpt_continuity` | `function` | L90–L96 | 7 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | SWMM .rpt continuity & fatal error parser |
| `run_qa_qc_audit` | `function` | L99–L238 | 140 | QA/QC Auditing & Multi-Format Technical Reporting | `Core Engine` | 4-scenario + SWMM compliance gate |

### `WDS_Package_v2/report_builder.py` (1512 lines | 8 symbols)
- **Domain / Layer:** `QA/QC Auditing & Multi-Format Technical Reporting` / `External Adapter / I/O`
- **Notes:** MONOLITH (1512L); split into reporting/

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `build_wds_hgl_profile` | `function` | L28–L201 | 174 | QA/QC Auditing & Multi-Format Technical Reporting | `Core Engine` | Critical-path WDS longitudinal HGL builder |
| `plot_wds_hgl_profile` | `function` | L204–L274 | 71 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | 300 DPI PNG WDS HGL exporter |
| `build_drainage_trunk_profile` | `function` | L277–L389 | 113 | Module B Drainage Collector | `Core Engine` | Longest drainage trunk longitudinal profile builder |
| `plot_drainage_trunk_profile` | `function` | L392–L437 | 46 | Module B Drainage Collector | `External Adapter / I/O` | 300 DPI PNG drainage trunk exporter |
| `generate_figures` | `function` | L440–L632 | 193 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | 4-chart 300 DPI PNG suite generator |
| `generate_excel_audit` | `function` | L635–L900 | 266 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | Multi-sheet openpyxl audit workbook compiler |
| `generate_word_report` | `function` | L903–L1180 | 278 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | python-docx technical report compiler |
| `generate_markdown_report` | `function` | L1183–L1512 | 330 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | Markdown technical report compiler |

### `WDS_Package_v2/wds_engine.py` (607 lines | 8 symbols)
- **Domain / Layer:** `CLI Entry Points, Launchers & Utilities` / `Orchestrator / CLI`
- **Notes:** Canonical Module A CLI orchestrator

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_ask_required` | `function` | L68–L73 | 6 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | CLI interactive prompt helper |
| `_ask_optional` | `function` | L76–L78 | 3 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | CLI interactive optional prompt helper |
| `run_interactive_wizard` | `function` | L81–L309 | 229 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | 6-stage interactive CLI intake wizard |
| `resolve_topology_mode` | `function` | L316–L332 | 17 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | GIS synthesis vs starter .inp mode resolver |
| `_resolve_starter_inp` | `function` | L335–L349 | 15 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | Starter .inp path resolver |
| `build_or_load_baseline_network` | `function` | L352–L374 | 23 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | Steps 1-3 orchestration (GIS/DEM/initial sizing) |
| `execute_pipeline` | `function` | L377–L572 | 196 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | Full 4-stage Module A pipeline orchestrator |
| `main` | `function` | L575–L603 | 29 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | CLI entrypoint (__main__) |

### `WDS_Package_v2/tests/test_section1a_generalization.py` (1848 lines | 37 symbols)
- **Domain / Layer:** `Automated Verification & Test Suites` / `Test`
- **Notes:** Module A unit & end-to-end test suite (1848L)

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_make_base_cfg` | `function` | L66–L149 | 84 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `_make_flat_model` | `function` | L152–L176 | 25 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_no_n1_contingency_references_in_codebase_or_configs` | `function` | L183–L197 | 15 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_n1_scenario_rejected_by_model_builder` | `function` | L200–L205 | 6 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_tank_sizing_strictly_uses_usable_depth_hmax_minus_hmin` | `function` | L212–L224 | 13 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_tank_invalid_depths_and_init_level_rejected` | `function` | L227–L239 | 13 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_pipe_catalog_rejects_invalid_internal_bore_and_overflow` | `function` | L242–L267 | 26 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_sizing_basis_internal_bore_vs_nominal_bore` | `function` | L270–L286 | 17 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_flat_terrain_produces_single_zone_and_zero_prvs` | `function` | L293–L300 | 8 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_disconnected_junction_raises_clear_error` | `function` | L303–L311 | 9 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_multihop_cross_zone_bypass_via_unzoned_node_and_tcv_detected` | `function` | L318–L338 | 21 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_infeasible_single_zone_raises_calibration_error_or_returns_best_candidate` | `function` | L345–L374 | 30 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `_write_test_geotiff` | `function` | L381–L387 | 7 | Automated Verification & Test Suites | `Test` | DUPLICATE_HELPER: _write_test_geotiff also in test_ui_and_acquisition.py |
| `test_projected_metric_crs_rejects_geographic_epsg4326` | `function` | L390–L401 | 12 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_gis_synthesis_from_geojson_and_geotiff_with_3d_lengths_and_initial_sizing` | `function` | L404–L505 | 102 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_gis_synthesis_auto_extracts_osm_intersections_and_applies_sinuosity` | `function` | L508–L586 | 79 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_gis_synthesis_halts_on_out_of_dem_coverage_disconnected_and_duplicates` | `function` | L589–L662 | 74 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_gis_synthesis_full_end_to_end_pipeline_epanet_and_swmm` | `function` | L665–L755 | 91 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_feed_pipe_gravity_mode_vs_pumped_mode_tdh_and_power` | `function` | L762–L807 | 46 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_structural_tank_geometry_circular_and_rectangular_compartments` | `function` | L810–L839 | 30 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_zero_assumption_guards_source_inflow_and_tank_init_level` | `function` | L846–L883 | 38 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_multi_constraint_pipe_catalog_analyzer_pn_self_cleansing_and_bottlenecks` | `function` | L886–L972 | 87 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_floating_population_demand_model_and_sanitary_bridge_propagation` | `function` | L979–L1052 | 74 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_reservoir_siting_window_six_step_feasible_and_steep_prv_trigger` | `function` | L1055–L1117 | 63 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_self_contained_solver_binaries_and_drainage_subpackage_inside_wds_package` | `function` | L1120–L1150 | 31 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_discretize_reach_length_splitting_and_mass_conservation` | `function` | L1157–L1207 | 51 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_discretize_elevation_break_and_hill_crest_detection` | `function` | L1210–L1253 | 44 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_discretize_micro_segment_merging_preserves_protected_boundaries` | `function` | L1256–L1320 | 65 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_discretize_gis_synthesis_end_to_end_pipeline_and_reports` | `function` | L1323–L1425 | 103 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `_make_looped_n1_network` | `function` | L1433–L1473 | 41 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_n_minus_1_zero_assumption_guards_halt_on_missing_inputs` | `function` | L1476–L1504 | 29 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_tarjan_bridge_classification_internal_spof_vs_border_clipped_stub_and_looped_hci` | `function` | L1507–L1533 | 27 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_isolation_valve_plan_d_minus_1_d_full_and_max_segment_length_splitting` | `function` | L1536–L1566 | 31 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_n_minus_1_pda_simulation_adf_todini_ir_and_bottleneck_dn_next_end_to_end` | `function` | L1569–L1668 | 100 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_provenance_aware_dem_vertical_uncertainty_siting_and_zoning` | `function` | L1671–L1706 | 36 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_graph_aware_minimax_peeling_handles_valley_saddles_and_flags_infeasible_climbs` | `function` | L1709–L1768 | 60 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |
| `test_two_tank_supply_chain_gravity_and_pumped_eps_and_reports` | `function` | L1771–L1846 | 76 | Automated Verification & Test Suites | `Test` | Module A pytest fixture/case |

### Runtime Assets & Configuration Templates

| Asset Path | Label | Domain Category | Software Layer | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `WDS_Package_v2/config_template.yaml` | Module A YAML Configuration Template | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | Location-agnostic project YAML schema |
| `WDS_Package_v2/requirements.txt` | Core Engine Python Dependencies | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | Engine package requirements |
| `WDS_Package_v2/README.md` | Core Engine Architecture README | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | Engine documentation |
| `WDS_Package_v2/solver_backends/source_provenance.json` | Solver C-Header Provenance Metadata | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Generated provenance metadata; relocate with stubs |
| `WDS_Package_v2/bin/EPANET/epanet2.h` | EPANET 2.2 Legacy Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C header |
| `WDS_Package_v2/bin/EPANET/epanet22.dll` | EPANET 2.2 Windows DLL | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled compiled solver DLL |
| `WDS_Package_v2/bin/EPANET/epanet2_2.h` | EPANET 2.2 Modern Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C header |
| `WDS_Package_v2/bin/EPANET/epanet2_enums.h` | EPANET 2.2 Enumerations Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C enum header |
| `WDS_Package_v2/bin/EPANET/errors.dat` | EPANET 2.2 Error Messages Table | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled error code text table |
| `WDS_Package_v2/bin/EPANET/types.h` | EPANET 2.2 Internal Types Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C types header |
| `WDS_Package_v2/bin/EPA_SWMM/consts.h` | EPA SWMM 5.2 Constants Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C header |
| `WDS_Package_v2/bin/EPA_SWMM/enums.h` | EPA SWMM 5.2 Enumerations Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C enum header |
| `WDS_Package_v2/bin/EPA_SWMM/error.h` | EPA SWMM 5.2 Error Codes Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C error header |
| `WDS_Package_v2/bin/EPA_SWMM/forcmain.c` | EPA SWMM 5.2 Force Main Source | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C source reference |
| `WDS_Package_v2/bin/EPA_SWMM/swmm5.dll` | EPA SWMM 5.2 Windows DLL | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled compiled SWMM solver DLL |
| `WDS_Package_v2/bin/EPA_SWMM/swmm5.h` | EPA SWMM 5.2 Public API Header | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled C header |
| `WDS_Package_v2/bin/EPA_SWMM/vcomp140.dll` | OpenMP Runtime Dependency DLL | Solver Backends, C-API Bindings & Dual-Engine Verification | `Runtime Asset` | Bundled VC++ OpenMP runtime DLL for swmm5.dll |

### Slice Findings & Structural Notes
- **Naming Collision (`NAMING_COLLISION`):** `WDS_Package_v2/solver_backends.py` shares its module stem with the directory `WDS_Package_v2/solver_backends/`. Today Python imports `solver_backends.py` only because `solver_backends/` has no `__init__.py`; creating an `__init__.py` or packaging tool change would shadow `solver_backends.py`.
- **Monolith Concentration:** `WDS_Package_v2/hydraulics_sizing.py` (`5,516` lines, `49` functions) spans 5 distinct domains (Spatial/DEM/GIS, Demographics, Hydraulic Sizing, N-1 Reliability, and Reporting Benchmark Deltas).
- **Unused Symbol:** `_all_node_ids` (`WDS_Package_v2/network_remediator.py:44-49`) has zero callers across either `WDS_Package_v2/` or `WDS_UI/`.

---

## 2. Core Engine — Module B: Drainage Collector & Tests

Module B implements the Stormwater & Sanitary Collector design engine across 7 Python files (`2,842` lines total: `1` class, `33` top-level functions) and `1` YAML config template.

### `WDS_Package_v2/drainage/__init__.py` (60 lines | 0 symbols)
- **Domain / Layer:** `Module B Drainage Collector` / `Core Engine`
- **Notes:** Module B subpackage public API exports

*(Module contains auto-generated constant definitions only; zero top-level classes or functions.)*

### `WDS_Package_v2/drainage/drainage_engine.py` (133 lines | 2 symbols)
- **Domain / Layer:** `Module B Drainage Collector` / `Orchestrator / CLI`
- **Notes:** Module B pipeline orchestrator & CLI

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `execute_drainage_pipeline` | `function` | L37–L112 | 76 | Module B Drainage Collector | `Orchestrator / CLI` | End-to-end hydrology, collector DAG, SWMM 5.2 & report pipeline |
| `main` | `function` | L115–L129 | 15 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | Module B CLI entrypoint (__main__) |

### `WDS_Package_v2/drainage/drainage_hydrology.py` (409 lines | 7 symbols)
- **Domain / Layer:** `Module B Drainage Collector` / `Core Engine`
- **Notes:** IDF intensity, SCS-CN / Rational runoff & Tc hydrology

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_is_finite_number` | `function` | L32–L38 | 7 | Module B Drainage Collector | `Core Engine` | DUPLICATE_HELPER: identical to hydraulics_sizing._is_finite_number |
| `validate_hydrology_config` | `function` | L41–L104 | 64 | Module B Drainage Collector | `Core Engine` | Zero-assumption hydrology config gate |
| `compute_rainfall_intensity_mm_hr` | `function` | L107–L200 | 94 | Module B Drainage Collector | `Core Engine` | Power-law / direct-table IDF rainfall intensity |
| `derive_scs_cn_from_phi` | `function` | L203–L234 | 32 | Module B Drainage Collector | `Core Engine` | SCS Curve Number inversion from Rational phi |
| `compute_composite_runoff_from_gis_landuse` | `function` | L237–L302 | 66 | Module B Drainage Collector | `Core Engine` | Area-weighted composite CN/phi from GIS landuse + HSG |
| `compute_effective_runoff` | `function` | L305–L402 | 98 | Module B Drainage Collector | `Core Engine` | Effective runoff Pe & phi_eff calculator |
| `compute_reach_tc_min` | `function` | L405–L409 | 5 | Module B Drainage Collector | `Core Engine` | Cumulative reach time-of-concentration calculator |

### `WDS_Package_v2/drainage/collector_network.py` (1125 lines | 8 symbols)
- **Domain / Layer:** `Module B Drainage Collector` / `Core Engine`
- **Notes:** Collector DAG validation, partial-flow sizing & WDS A->B sanitary bridge

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `load_wds_sanitary_bridge` | `function` | L64–L114 | 51 | Module B Drainage Collector | `External Adapter / I/O` | INTERFACE_A_TO_B: imports Q_avg & nodal demands from WDS qa_qc_summary.json |
| `validate_drainage_pipe_catalog` | `function` | L121–L208 | 88 | Module B Drainage Collector | `Core Engine` | Circular/box conduit catalog validator |
| `_conduit_hydraulics_at_ratio` | `function` | L211–L238 | 28 | Module B Drainage Collector | `Core Engine` | Manning/Strickler partial-flow hydraulics at filling ratio |
| `solve_partial_flow_conduit` | `function` | L241–L296 | 56 | Module B Drainage Collector | `Core Engine` | Normal depth y/D bisection solver |
| `_max_velocity_compliant_slope` | `function` | L299–L322 | 24 | Module B Drainage Collector | `Core Engine` | Maximum velocity & filling-ratio slope solver |
| `validate_collector_network` | `function` | L329–L522 | 194 | Module B Drainage Collector | `Core Engine` | Branched DAG cycle/orphan/outfall validator |
| `discretize_drainage_network` | `function` | L525–L649 | 125 | Module B Drainage Collector | `Core Engine` | Topological reach discretization for branched drainage DAG |
| `solve_collector_network` | `function` | L652–L1125 | 474 | Module B Drainage Collector | `Core Engine` | Upstream-to-downstream DAG sizing & drop-manhole designer (474L) |

### `WDS_Package_v2/drainage/swmm_drainage_runner.py` (386 lines | 6 symbols)
- **Domain / Layer:** `Module B Drainage Collector` / `External Adapter / I/O`
- **Notes:** Free-surface EPA SWMM 5.2 dynamic-wave runner

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `locate_external_sources` | `function` | L23–L43 | 21 | Module B Drainage Collector | `External Adapter / I/O` | DUPLICATE_HELPER: overlaps solver_backends.locate_external_sources |
| `_parse_swmm_header_version` | `function` | L46–L75 | 30 | Module B Drainage Collector | `External Adapter / I/O` | SWMM header version extractor |
| `LocalSwmmDrainageBackend` | `class` | L82–L145 | 64 | Module B Drainage Collector | `External Adapter / I/O` | ctypes swmm5.dll wrapper with pyswmm fallback |
| `build_drainage_swmm_inp` | `function` | L148–L287 | 140 | Module B Drainage Collector | `External Adapter / I/O` | Native free-surface EPA SWMM 5.2 .inp writer |
| `parse_drainage_swmm_rpt` | `function` | L290–L343 | 54 | Module B Drainage Collector | `External Adapter / I/O` | SWMM 5.2 .rpt continuity/flooding/link parser |
| `run_drainage_swmm_verification` | `function` | L346–L386 | 41 | Module B Drainage Collector | `External Adapter / I/O` | Build, run & verify free-surface SWMM 5.2 model |

### `WDS_Package_v2/drainage/drainage_report.py` (292 lines | 2 symbols)
- **Domain / Layer:** `Module B Drainage Collector` / `External Adapter / I/O`
- **Notes:** Drainage Excel & Markdown report builders

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `generate_drainage_excel_audit` | `function` | L18–L136 | 119 | Module B Drainage Collector | `External Adapter / I/O` | Multi-sheet Drainage_Audit.xlsx compiler |
| `generate_drainage_markdown_report` | `function` | L139–L292 | 154 | Module B Drainage Collector | `External Adapter / I/O` | Markdown Drainage_Report.md compiler |

### `WDS_Package_v2/tests/test_drainage_engine.py` (437 lines | 9 symbols)
- **Domain / Layer:** `Automated Verification & Test Suites` / `Test`
- **Notes:** Module B drainage test suite (437L)

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_make_base_drainage_cfg` | `function` | L44–L117 | 74 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_dual_mode_idf_power_law_and_direct_table` | `function` | L124–L153 | 30 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_dual_mode_infiltration_scs_cn_vs_rational_phi` | `function` | L160–L183 | 24 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_branched_dag_longest_tc_and_cycle_orphan_rejection` | `function` | L190–L214 | 25 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_partial_flow_circular_box_and_automatic_drop_manhole` | `function` | L221–L256 | 36 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_standalone_vs_wds_bridge_and_swmm_52_verification` | `function` | L263–L303 | 41 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_zero_assumption_runoff_guards_and_gis_landuse_hsg_derivation` | `function` | L310–L365 | 56 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_zero_assumption_sanitary_return_factor_guard` | `function` | L368–L386 | 19 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |
| `test_drainage_dag_discretization_conserves_area_population_and_runs_swmm` | `function` | L393–L437 | 45 | Automated Verification & Test Suites | `Test` | Module B drainage pytest fixture/case |

### Runtime Assets & Configuration Templates

| Asset Path | Label | Domain Category | Software Layer | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `WDS_Package_v2/drainage/drainage_config_template.yaml` | Module B Drainage YAML Template | Module B Drainage Collector | `Runtime Asset` | Drainage hydrology, collector & SWMM YAML schema |

### Slice Findings & Structural Notes
- **Module A → Module B Interface:** `load_wds_sanitary_bridge` (`WDS_Package_v2/drainage/collector_network.py:64-114`) consumes Module A's `qa_qc_summary.json` (`Q_avg` and nodal demand weights) with explicit sanitary return factor `f_return`.
- **Minor Duplications:** `_is_finite_number` (`drainage_hydrology.py:32-38`) duplicates `hydraulics_sizing.py:1226-1232`; `locate_external_sources` (`swmm_drainage_runner.py:23-43`) overlaps `solver_backends.py:70-89`.

---

## 3. WDS Studio — Spatial Acquisition, Utilities, Launchers & UI Tests

Spatial data acquisition, structured file parsers, regulatory standards CRUD, DEM CLI utility, studio launchers, and UI integration tests (`7,478` Python lines across 3 files: `1` class, `89` top-level functions) plus `7` runtime/configuration assets.

### `WDS_UI/data_acquisition.py` (4944 lines | 57 symbols)
- **Domain / Layer:** `Spatial Acquisition, CRS/UTM & DEM Terrain` / `External Adapter / I/O`
- **Notes:** MONOLITH (4944L, 57 funcs); 45+ non-UI funcs to consolidate into WDS_Package_v2/spatial/

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_utc_now_iso` | `function` | L103–L104 | 2 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: UTC timestamp helper |
| `_is_finite` | `function` | L107–L113 | 7 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE; DUPLICATE_HELPER of _is_finite_number |
| `detect_utm_crs_from_wgs84` | `function` | L120–L189 | 70 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: deterministic UTM EPSG detector |
| `_get_pyproj_transformer` | `function` | L193–L195 | 3 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: cached pyproj transformer |
| `project_wgs84_to_epsg` | `function` | L198–L202 | 5 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of hydraulics_sizing.wgs84_to_utm |
| `unproject_epsg_to_wgs84` | `function` | L205–L209 | 5 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: inverse UTM->WGS84 projector |
| `_build_geojson_from_overpass_elements` | `function` | L216–L263 | 48 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: Overpass JSON -> projected GeoJSON converter |
| `_extract_critical_facilities_from_overpass_elements` | `function` | L266–L387 | 122 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: NWR critical facilities extractor |
| `expand_bbox_wgs84_by_meters` | `function` | L390–L408 | 19 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: metric bbox expander |
| `snap_critical_facilities_to_nodes` | `function` | L411–L487 | 77 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: 250m critical facility node snapper |
| `parse_critical_facilities_file` | `function` | L490–L571 | 82 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: CSV/GeoJSON critical facilities parser |
| `_natural_node_sort_key` | `function` | L574–L577 | 4 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE; DUPLICATE_HELPER also in app.py:339 |
| `reconcile_edited_critical_facilities` | `function` | L580–L659 | 80 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | KEEP_IN_UI: reconciles Tab 1 edited facilities DataFrame |
| `apply_along_reach_median_spike_filter` | `function` | L662–L732 | 71 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: 3-point DEM spike filter |
| `_project_geojson_polygon_to_utm` | `function` | L735–L757 | 23 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: GeoJSON polygon UTM projector |
| `clip_and_tag_halo_streets` | `function` | L760–L927 | 168 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: 250m halo clipper & border stub tagger |
| `clip_bbox_to_urban_core` | `function` | L930–L977 | 48 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: large municipal polygon urban-core clipper |
| `fetch_osm_streets` | `function` | L980–L1065 | 86 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: Overpass API street & amenity fetcher |
| `_bbox_inside_region` | `function` | L1068–L1076 | 9 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: Geofabrik region bbox containment predicate |
| `list_cached_geofabrik_pbfs` | `function` | L1079–L1087 | 9 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: local .osm.pbf cache lister |
| `select_geofabrik_extract_for_bbox` | `function` | L1090–L1149 | 60 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: Geofabrik regional extract selector |
| `download_geofabrik_extract` | `function` | L1152–L1221 | 70 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: Geofabrik .osm.pbf downloader |
| `extract_osm_from_pbf` | `function` | L1224–L1446 | 223 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: local .osm.pbf highway & facility extractor |
| `extract_osm_street_network` | `function` | L1449–L1604 | 156 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: Overpass multi-mirror + PBF fallback orchestrator |
| `_bilinear_grid` | `function` | L1611–L1624 | 14 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of _bilinear_sample_grid |
| `compute_fast_file_hash` | `function` | L1627–L1639 | 13 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: fast content+stat SHA-256 fingerprint |
| `_inspect_raster_resolution_m` | `function` | L1642–L1673 | 32 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: GeoTIFF resolution, CRS & sigma_DEM inspector |
| `clip_geotiff_to_bbox` | `function` | L1676–L1861 | 186 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: windowed GeoTIFF pre-clipper |
| `sample_dem_preview_points_windowed` | `function` | L1864–L1944 | 81 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: windowed coarse DEM preview grid sampler |
| `_sample_geotiff_raw_with_crs` | `function` | L1947–L2095 | 149 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of _sample_geotiff_elevations |
| `_sample_local_geotiff` | `function` | L2098–L2120 | 23 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: local GeoTIFF sampling helper |
| `sample_geotiff_with_crs_and_fallback` | `function` | L2123–L2210 | 88 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: GeoTIFF CRS-reprojected sampler with fallback |
| `sample_dem_with_provenance` | `function` | L2213–L2398 | 186 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of sample_dem_elevations |
| `_point_in_ring` | `function` | L2405–L2422 | 18 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: ray-casting point-in-polygon helper |
| `_point_in_geojson_geom` | `function` | L2425–L2439 | 15 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: GeoJSON geometry containment predicate |
| `allocate_population_with_provenance` | `function` | L2442–L2562 | 121 | Demographics, Demand Allocation & Diurnal Patterns | `Core Engine` | CONSOLIDATE_TO_ENGINE: census polygon & raster population allocator |
| `parse_diurnal_pattern_file` | `function` | L2569–L2652 | 84 | Demographics, Demand Allocation & Diurnal Patterns | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: 24h diurnal curve CSV/XLSX/JSON/YAML parser |
| `parse_design_criteria_file` | `function` | L2655–L2751 | 97 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: regulatory design criteria file parser |
| `parse_drainage_idf_file` | `function` | L2754–L2847 | 94 | Module B Drainage Collector | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: drainage IDF table/power-law file parser |
| `parse_drainage_catchment_file` | `function` | L2850–L2951 | 102 | Module B Drainage Collector | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: drainage catchment/manhole file parser |
| `_import_core_discretizer` | `function` | L2958–L2964 | 7 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: dynamic bridge wrapper to hydraulics_sizing (obsolete once consolidated) |
| `discretize_and_simplify_network` | `function` | L2967–L2970 | 4 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | DUPLICATE_WRAPPER: thin forwarder to hydraulics_sizing.discretize_and_simplify_network |
| `_make_geotiff_point_sampler` | `function` | L2973–L3094 | 122 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: windowed GeoTIFF point sampler closure |
| `discretize_geojson_street_network` | `function` | L3097–L3252 | 156 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: GeoJSON street discretization pre-pass |
| `_extract_largest_connected_component` | `function` | L3255–L3290 | 36 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: connected component filter for clipped streets |
| `reconcile_nodes_and_links_atomically` | `function` | L3293–L3408 | 116 | Spatial Acquisition, CRS/UTM & DEM Terrain | `Core Engine` | CONSOLIDATE_TO_ENGINE: atomic node/link referential integrity gate |
| `_build_osm_cache_path` | `function` | L3411–L3432 | 22 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: deterministic .osm_cache path builder |
| `_write_reconciled_network_files` | `function` | L3435–L3494 | 60 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: atomic GeoJSON + node/DEM CSV writer |
| `resample_network_elevations_from_geotiff` | `function` | L3497–L3636 | 140 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: 1-click GeoTIFF node elevation resampler |
| `acquire_online_network_and_dem` | `function` | L3639–L4286 | 648 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: end-to-end OSM + DEM acquisition pipeline (648L) |
| `load_builtin_benchmark_town` | `function` | L4293–L4464 | 172 | Spatial Acquisition, CRS/UTM & DEM Terrain | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: offline provenance-tagged benchmark town loader |
| `resolve_map_click_pick` | `function` | L4467–L4610 | 144 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | KEEP_IN_UI: Plotly on_select click coordinate & DEM resolver |
| `load_regulatory_standards` | `function` | L4744–L4769 | 26 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: built-in + custom regulatory standards loader |
| `save_custom_regulatory_standard` | `function` | L4772–L4850 | 79 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: custom regulatory standard JSON writer |
| `delete_custom_regulatory_standard` | `function` | L4853–L4876 | 24 | QA/QC Auditing & Multi-Format Technical Reporting | `External Adapter / I/O` | CONSOLIDATE_TO_ENGINE: custom regulatory standard deleter |
| `compute_regulatory_provenance_label` | `function` | L4879–L4928 | 50 | QA/QC Auditing & Multi-Format Technical Reporting | `Core Engine` | CONSOLIDATE_TO_ENGINE: regulatory provenance label formatter |
| `merge_citations_without_duplicates` | `function` | L4931–L4944 | 14 | QA/QC Auditing & Multi-Format Technical Reporting | `Core Engine` | CONSOLIDATE_TO_ENGINE: assumption citation deduplicator |

### `WDS_UI/clip_dem_cli.py` (105 lines | 2 symbols)
- **Domain / Layer:** `CLI Entry Points, Launchers & Utilities` / `Orchestrator / CLI`
- **Notes:** Standalone CLI wrapper for clip_geotiff_to_bbox

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_bbox_from_geojson` | `function` | L37–L56 | 20 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | GeoJSON bbox extractor helper |
| `main` | `function` | L59–L101 | 43 | CLI Entry Points, Launchers & Utilities | `Orchestrator / CLI` | Standalone DEM clipping CLI entrypoint |

### `WDS_UI/tests/test_ui_and_acquisition.py` (2429 lines | 31 symbols)
- **Domain / Layer:** `Automated Verification & Test Suites` / `Test`
- **Notes:** UI & acquisition test suite (2429L); imports missing export_altofonte_kmz at L2332/L2394

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_write_test_geotiff` | `function` | L35–L40 | 6 | Automated Verification & Test Suites | `Test` | DUPLICATE_HELPER: _write_test_geotiff also in test_section1a_generalization.py |
| `test_deterministic_utm_zone_detector_north_south_and_override` | `function` | L47–L73 | 27 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_user_geotiff_dem_sampler_provenance_and_coverage_failure` | `function` | L80–L103 | 24 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_population_spatial_allocation_census_polygons_and_raster_mass_conservation` | `function` | L110–L187 | 78 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_structured_parsers_diurnal_and_design_criteria` | `function` | L194–L277 | 84 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_streamlit_app_full_integrated_urban_water_cycle_end_to_end` | `function` | L284–L437 | 154 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_data_acquisition_discretize_geojson_street_network` | `function` | L444–L480 | 37 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_streamlit_ui_discretization_controls_and_live_summary` | `function` | L483–L506 | 24 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `_MockResponse` | `class` | L513–L523 | 11 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `_install_mock_online_apis` | `function` | L526–L561 | 36 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_acquire_online_network_and_dem_mocked_and_offline_fallback` | `function` | L564–L607 | 44 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_streamlit_ui_online_acquisition_switch_and_tab3_candidate_tank_autofill` | `function` | L610–L712 | 103 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_auto_select_tank_site_and_manual_zero_coordinate_rejection` | `function` | L719–L825 | 107 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_overpass_mirror_failover_urban_core_clipping_and_dem_failover` | `function` | L833–L910 | 78 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_streamlit_municipality_fallback_demo_town_and_tab1_auto_tank_sync` | `function` | L913–L1005 | 93 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_map_click_selection_handler_updates_tank_spring_and_outfall` | `function` | L1012–L1061 | 50 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_readiness_strip_transitions_and_longitudinal_profiles_end_to_end` | `function` | L1064–L1126 | 63 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_stage1_critical_facilities_spike_smoothing_and_halo_boundary_clipping` | `function` | L1133–L1239 | 107 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_regulatory_standards_manager_crud_provenance_and_tab1_citation_dedup` | `function` | L1246–L1334 | 89 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_streamlit_baseline_snapshot_lock_n1_audit_and_delta_comparison` | `function` | L1341–L1416 | 76 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `_write_rasterio_geotiff` | `function` | L1423–L1451 | 29 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_hybrid_geotiff_dem_override_crs_transform_sigma_and_oob_fallback` | `function` | L1454–L1557 | 104 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_local_osm_cache_hit_offline_and_bypass_cache` | `function` | L1560–L1624 | 65 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_atomic_node_link_reconciliation_and_ui_geotiff_resample_topology_gate` | `function` | L1627–L1697 | 71 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_broadened_nwr_critical_facilities_dedup_naming_and_250m_snap` | `function` | L1704–L1837 | 134 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_tab1_editable_critical_facilities_sync_and_n1_audit` | `function` | L1840–L1941 | 102 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `_write_test_osm_pbf` | `function` | L1948–L1995 | 48 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_overpass_502_504_geofabrik_pbf_fallback_cache_geotiff_and_topology_gate` | `function` | L1998–L2181 | 184 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_windowed_large_geotiff_preclip_cache_under_1s_and_cli` | `function` | L2188–L2317 | 130 | Automated Verification & Test Suites | `Test` | UI / spatial acquisition pytest fixture/case |
| `test_kmz_exporter_layered_archive_and_tab6_download_button` | `function` | L2324–L2383 | 60 | Automated Verification & Test Suites | `Test` | BROKEN_IMPORT: imports missing export_altofonte_kmz |
| `test_two_tank_ui_controls_and_try2_kmz_layers` | `function` | L2386–L2427 | 42 | Automated Verification & Test Suites | `Test` | BROKEN_IMPORT: imports missing export_altofonte_kmz |

### Runtime Assets & Configuration Templates

| Asset Path | Label | Domain Category | Software Layer | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `WDS_UI/custom_standards.json` | Custom Regulatory Standards Store | QA/QC Auditing & Multi-Format Technical Reporting | `Runtime Asset` | User-saved hydraulic criteria presets |
| `WDS_UI/requirements_locked.txt` | Locked UI Virtualenv Pin Manifest | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | Locked package pins (never upgrade per GEMINI.md) |
| `WDS_UI/requirements_ui.txt` | Top-Level UI Requirements | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | Primary UI dependency list |
| `WDS_UI/.streamlit/config.toml` | Streamlit Theme & Server Config | UI Session State, Configuration Builders & Readiness Gates | `Runtime Asset` | Streamlit UI configuration |
| `WDS_UI/.gitignore` | UI Local Git Ignore Rules | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | UI-local ignore patterns |
| `WDS_UI/Launch_WDS_Studio.bat` | UI-Local Windows Launcher | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | DUPLICATE_LAUNCHER: duplicates root launch_wds_studio.bat |
| `launch_wds_studio.bat` | Workspace-Root Windows Launcher | CLI Entry Points, Launchers & Utilities | `Runtime Asset` | DUPLICATE_LAUNCHER: canonical root Streamlit launcher (-B flag) |

### Slice Findings & Structural Notes
- **Core-Engine Consolidation Candidates (`CONSOLIDATE_TO_ENGINE`):** 55 of 57 functions in `WDS_UI/data_acquisition.py` have zero Streamlit dependencies and handle deterministic UTM detection, Overpass/Geofabrik OSM fetching, GeoTIFF windowed clipping/sampling, population allocation, structured YAML/CSV/XLSX file parsing, and regulatory standards management. Only `resolve_map_click_pick` and `reconcile_edited_critical_facilities` are UI-specific.
- **Broken Import in UI Tests:** `WDS_UI/tests/test_ui_and_acquisition.py` imports missing `export_altofonte_kmz` at L2332 and L2394.
- **Duplicate Launchers:** `launch_wds_studio.bat` (root) and `WDS_UI/Launch_WDS_Studio.bat` perform identical port-8501 cleanup and `streamlit run -B` launch.

---

## 4. WDS Studio — Main Application (`WDS_UI/app.py`) Helpers & Procedural UI Sections

The main Streamlit application (`7,277` lines) combines `43` top-level helper functions (`L78–L2541`) with `4,736` lines of procedural top-level Streamlit UI script (`L2542–L7277`).

### `WDS_UI/app.py` (7277 lines | 43 symbols)
- **Domain / Layer:** `UI Visualization, Interactive Maps & Studio Tabs` / `UI Presentation`
- **Notes:** MONOLITH (7277L: 43 funcs + 4736L procedural UI); BROKEN_IMPORT export_altofonte_kmz at L66

| Symbol | Kind | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `_cached_build_run_kmz` | `function` | L78–L81 | 4 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | BROKEN_IMPORT: calls missing export_altofonte_kmz.build_run_kmz_bytes |
| `_slugify` | `function` | L109–L111 | 3 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Filename slug helper |
| `_is_inside_dir` | `function` | L114–L119 | 6 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Directory containment path-safety check |
| `load_engine_config_template` | `function` | L123–L126 | 4 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Loads WDS_Package_v2/config_template.yaml |
| `load_drainage_config_template` | `function` | L130–L133 | 4 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Loads WDS_Package_v2/drainage/drainage_config_template.yaml |
| `probe_local_solver_sources` | `function` | L137–L165 | 29 | Solver Backends, C-API Bindings & Dual-Engine Verification | `External Adapter / I/O` | Read-only probe of external_sources/ headers |
| `evaluate_crs_metric_status` | `function` | L168–L213 | 46 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Metric CRS badge status wrapper |
| `list_completed_runs` | `function` | L216–L230 | 15 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Lists completed runs in WDS_UI/workspace_runs/ |
| `save_uploaded_bytes` | `function` | L233–L239 | 7 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Persists Streamlit uploaded files to session dir |
| `parse_uploaded_network` | `function` | L242–L260 | 19 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Parses ASCII .inp/.net; rejects binary .net |
| `_default_catalog_df` | `function` | L267–L278 | 12 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Default commercial pipe catalog DataFrame |
| `_extract_candidate_nodes_utm` | `function` | L281–L323 | 43 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Extracts candidate junction/source UTM coords for DEM sampling |
| `_apply_pending_state_updates` | `function` | L326–L336 | 11 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Applies deferred session_state mutations pre-widget render |
| `_natural_node_sort_key` | `function` | L339–L342 | 4 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | DUPLICATE_HELPER: identical to data_acquisition._natural_node_sort_key |
| `_sync_edited_critical_facilities_df` | `function` | L345–L360 | 16 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Syncs Tab 1 edited critical facilities table |
| `_sync_auto_tank_from_tab1` | `function` | L363–L365 | 3 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Widget callback syncing Tab 1 -> Tab 3 auto-tank flag |
| `_sync_auto_tank_from_tab3` | `function` | L368–L370 | 3 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Widget callback syncing Tab 3 -> Tab 1 auto-tank flag |
| `_sync_tank_xy_from_tab1` | `function` | L373–L376 | 4 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Widget callback syncing Tab 1 -> Tab 3 tank XY |
| `_sync_tank_xy_from_tab3` | `function` | L379–L382 | 4 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Widget callback syncing Tab 3 -> Tab 1 tank XY |
| `_cached_clip_dem_to_study_bbox` | `function` | L386–L402 | 17 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | st.cache_data wrapper around clip_geotiff_to_bbox |
| `_cached_sample_dem_elevations` | `function` | L406–L424 | 19 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | st.cache_data wrapper around DEM sampling |
| `_cached_dem_preview_data` | `function` | L428–L474 | 47 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | st.cache_data wrapper for coarse DEM preview points |
| `_active_dem_cache_dir` | `function` | L477–L482 | 6 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Resolves active run DEM cache directory |
| `_resolve_active_study_bbox_utm` | `function` | L485–L534 | 50 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Infers active study UTM bounding box |
| `_preclip_geotiff_for_active_study` | `function` | L537–L557 | 21 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Pre-clips GeoTIFF to dem_clipped_cache.tif |
| `_extract_dem_points_and_bbox` | `function` | L560–L612 | 53 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Extracts cached DEM preview points & UTM bounds |
| `select_optimal_tank_site_from_siting` | `function` | L615–L703 | 89 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Selects highest-scoring tank site from 6-step siting |
| `validate_manual_tank_coordinates` | `function` | L706–L761 | 56 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Validates manual UTM tank coordinates |
| `_default_pattern_df` | `function` | L764–L769 | 6 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Default 24h diurnal curve DataFrame |
| `_default_sources_df` | `function` | L772–L783 | 12 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Default upstream sources DataFrame |
| `_compute_upstream_source_offset` | `function` | L786–L819 | 34 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Offsets upstream reservoir R1 along outward bearing |
| `init_session_state` | `function` | L822–L1149 | 328 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Initializes all Streamlit session_state keys (328L) |
| `apply_loaded_yaml_to_state` | `function` | L1152–L1399 | 248 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Hydrates session_state from loaded config YAML (248L) |
| `build_config_from_state` | `function` | L1402–L1681 | 280 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Compiles Module A config dict from session_state (280L) |
| `evaluate_live_network_construction` | `function` | L1684–L1773 | 90 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Live Steps 1-3 construction & validation evaluator |
| `build_drainage_config_from_state` | `function` | L1776–L1929 | 154 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Compiles Module B drainage config dict from session_state (154L) |
| `evaluate_live_drainage_validation` | `function` | L1932–L1948 | 17 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Live Module B DAG & runoff validation evaluator |
| `evaluate_global_readiness_strip` | `function` | L1962–L2091 | 130 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | 5-stage pre-flight readiness strip evaluator |
| `build_interactive_terrain_plotly_figure` | `function` | L2094–L2302 | 209 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Offline Plotly projected-UTM terrain map builder (209L) |
| `apply_map_click_selection` | `function` | L2305–L2319 | 15 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Handles Plotly on_select click coordinate pick |
| `build_wds_hgl_plotly_figure` | `function` | L2322–L2396 | 75 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Interactive Plotly WDS HGL profile chart |
| `build_drainage_trunk_plotly_figure` | `function` | L2399–L2471 | 73 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Interactive Plotly drainage trunk sewer profile chart |
| `render_interactive_terrain_picker` | `function` | L2474–L2541 | 68 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Renders Plotly click-to-pick UTM terrain map widget |

### Slice Findings & Structural Notes
- **Runtime Wiring (`L40–L54`):** Sets `sys.dont_write_bytecode = True` (`L41`) before inserting `WDS_Package_v2` onto `sys.path` (`L49–L54`) so importing core modules never writes `__pycache__/` into `WDS_Package_v2/`.
- **Critical Broken Import (`BROKEN_IMPORT`):** `L66` executes `import export_altofonte_kmz` unconditionally, `_cached_build_run_kmz` (`L78–L81`) calls `export_altofonte_kmz.build_run_kmz_bytes`, and Tab 6 Exports (`L7221`) invokes it—yet `export_altofonte_kmz.py` is absent from the workspace.
- **Procedural UI Monolith:** `Tab 1` alone spans `1,792` lines (`L2662–L4453`), motivating extraction into focused `WDS_UI/tabs/` modules.

### Procedural Top-Level Streamlit UI Sections (`L2542–L7277`)

| UI Section | Lines | Span | Domain Category | Software Layer | Notes / Flags |
| :--- | :--- | ---: | :--- | :--- | :--- |
| Section 4: State Initialization & Studio Page Header | L2542–L2600 | 59 | UI Session State, Configuration Builders & Readiness Gates | `UI Presentation` | Applies pending state, initializes session_state, renders title & readiness strip |
| Sidebar: Engine Status, Completed Run Loader & YAML Config Actions | L2601–L2644 | 44 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Solver provenance status, saved run loader & YAML import/export |
| Section 5: Six-Tab Unified Engineering Workspace Declaration | L2645–L2661 | 17 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Declares tab1..tab6 Streamlit workspace layout |
| Tab 1 (Step 1): CRS/UTM, Online/Manual GIS Ingestion, Critical Facilities & Terrain Picker | L2662–L4192 | 1531 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Largest UI block (1531L): CRS, Overpass/PBF/manual GIS, GeoTIFF pre-clip & click map |
| Tab 1 (Discretization): Topological Discretization & Simplification Controls | L4193–L4351 | 159 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | L_max, Delta_z_max, L_min discretization toggles & live preview |
| Tab 1 (Step 2): Automated OSM/Polyline Length & DEM Elevation Refinement | L4352–L4394 | 43 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Step 2 DEM/length refinement diagnostics |
| Tab 1 (Step 3): Demand Allocation & Continuity Initial Pipe Sizing | L4395–L4453 | 59 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Step 3 continuity D_init live evaluation |
| Tab 2: Resident & Floating Population Mass Balance & 24h Diurnal Curve | L4454–L4704 | 251 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | P_res/P_f sliders, diurnal upload/editor & live curve |
| Tab 3: Source Inflow, Pump/Transmission, Balancing Tank, Pipe Catalog & Siting | L4705–L5418 | 714 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Q_g, TDH/pump, tank geometry, pipe catalog editor & 6-step siting |
| Tab 4: Module B Stormwater & Sanitary Collector Design | L5419–L5764 | 346 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | System type, Module A->B sanitary bridge, IDF & catchment DAG inputs |
| Tab 5: Hydraulic Criteria, Regulatory Standards, Zoning, N-1 & Execution Gate | L5765–L6345 | 581 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Standards CRUD, zoning/N-1 policy & unified A/B execution runner |
| Tab 6 (Overview): Master Urban Water Cycle QA/QC Scorecard & Baseline Snapshot | L6346–L6540 | 195 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Master QA/QC scorecard & baseline delta comparison table |
| Tab 6 (Module A): WDS Diagnostics, EPANET/SWMM Charts & N-1 / Valve Audit | L6541–L6954 | 414 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | EPANET vs SWMM diagnostics, 300 DPI figures, N-1 PDA & valve tables |
| Tab 6 (Module B): Drainage Collector Sizing & EPA SWMM 5.2 Verification | L6955–L7076 | 122 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Collector sizing tables & free-surface SWMM continuity results |
| Tab 6 (Profiles): Interactive Longitudinal WDS HGL & Trunk Sewer Profiles | L7077–L7131 | 55 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | Plotly critical-path HGL & longest trunk sewer profile viewers |
| Tab 6 (Exports): One-Click Reports, Workbooks, Models, KMZ & Bundle Downloads | L7132–L7277 | 146 | UI Visualization, Interactive Maps & Studio Tabs | `UI Presentation` | DOCX/MD/XLSX/ZIP downloads + BROKEN_IMPORT _cached_build_run_kmz call at L7221 |
