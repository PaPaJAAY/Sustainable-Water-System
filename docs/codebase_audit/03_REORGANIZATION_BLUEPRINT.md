# 03 — Phase 2 Reorganization Blueprint & Migration Roadmap

> **Phase 1 Static Audit Deliverable** | Target sibling architecture, symbol-by-symbol monolith decomposition tables, non-UI GIS/DEM/parser consolidation plan, backwards-compatible facade design, and safe Phase 2 migration roadmap.  
> **Gate Status:** Proposed blueprint only — **zero files in `WDS_Package_v2/` or `WDS_UI/` have been moved or edited in Phase 1**. Execute Phase 2 only after user approval.

---

## 1. Target Sibling Directory Architecture & Headless Core Invariant

The target layout preserves **`WDS_Package_v2/`** (headless core engineering engine) and **`WDS_UI/`** (Streamlit graphical studio) as **two independent sibling folders**, enforcing two invariants:
1. **Strict Headless Core Invariant:** `WDS_Package_v2/` has **zero** imports from `streamlit`, `plotly`, or `WDS_UI/`. Every CLI workflow (`wds_engine.py`, `drainage_engine.py`) and automated batch run operates without UI dependencies, and `sys.dont_write_bytecode = True` keeps `WDS_Package_v2/` free of `__pycache__/`.
2. **Single Source of Truth for Non-UI Spatial/DEM/Parser Logic:** The 55 non-UI functions currently inside `WDS_UI/data_acquisition.py` (CRS/UTM detection, Overpass/Geofabrik OSM extraction, GeoTIFF windowed DEM sampling, population allocation, structured YAML/CSV/XLSX parsers, and regulatory standards CRUD) consolidate into `WDS_Package_v2/spatial/` and `WDS_Package_v2/hydraulics/`.

```text
Sustainable_Water_System/
├── launch_wds_studio.bat                  # Canonical Windows launcher (-B flag, port 8501)
├── GEMINI.md                              # Locked interpreter & purity rule
├── .gitignore                             # Ignores .venv/, workspace_runs/, .osm_cache/, __pycache__/
├── docs/
│   ├── specs/codebase-reorganization.md
│   └── codebase_audit/                    # Phase 1 audit suite & code_catalog.csv
│
├── WDS_Package_v2/                        # PURE HEADLESS CORE ENGINE (zero Streamlit imports)
│   ├── wds_engine.py                      # Module A CLI orchestrator & 6-stage wizard
│   ├── config_template.yaml
│   ├── requirements.txt
│   ├── README.md
│   │
│   ├── spatial/                           # NEW: Consolidated non-UI GIS, DEM, CRS, OSM & Parsers
│   │   ├── __init__.py
│   │   ├── crs.py                         # Metric CRS validation, UTM detection & pyproj transforms
│   │   ├── dem.py                         # Windowed GeoTIFF clipping/sampling, TIN, spike filter, sigma_DEM
│   │   ├── gis_io.py                      # CSV/GeoJSON/KML/KMZ loaders, point-in-polygon, natural sort
│   │   ├── osm_acquisition.py             # Overpass API + Geofabrik .osm.pbf + halo clip + benchmark town
│   │   ├── discretization.py              # Polyline splitting & topological graph simplification
│   │   ├── parsers.py                     # Structured CSV/XLSX/JSON/YAML file parsers (diurnal, criteria, IDF, DAG)
│   │   └── standards.py                   # Built-in + custom_standards.json CRUD & provenance labels
│   │
│   ├── hydraulics/                        # NEW: Split from hydraulics_sizing.py
│   │   ├── __init__.py
│   │   ├── demographics.py                # Resident/floating peak demand & spatial census/raster allocation
│   │   ├── validation.py                  # Project config, pipe catalog, primary feed & finite-number guards
│   │   ├── sizing.py                      # Colebrook-White, tank sizing/geometry, adduction, GIS synthesis
│   │   └── reliability.py                 # Tarjan bridges, isolation valves, Wagner PDA & N-1 audit
│   │
│   ├── remediation/                       # NEW: Split from network_remediator.py
│   │   ├── __init__.py
│   │   ├── topology.py                    # Directed hydraulic graph, reachability & multi-hop bypass audit
│   │   ├── zoning.py                      # Data-driven elevation clustering, series _V PRVs & scenarios
│   │   └── calibration.py                 # Closed-loop PRV calibration, rollback & CalibrationConvergenceError
│   │
│   ├── solvers/                           # NEW: Resolves solver_backends.py vs solver_backends/ collision
│   │   ├── __init__.py
│   │   ├── provenance.py                  # C-header parsers, bin/ & external_sources/ discovery, stub writer
│   │   ├── inp_io.py                      # Native EPANET 2.2 .inp parser & writer
│   │   ├── epanet_backend.py              # Source-validated epanet22.dll ctypes wrapper
│   │   ├── swmm_backend.py                # Source-validated swmm5.dll Dynamic-Wave converter & runner
│   │   └── stubs/                         # Relocated from WDS_Package_v2/solver_backends/
│   │       ├── epanet_c_api_stub.py
│   │       ├── swmm_c_api_stub.py
│   │       └── source_provenance.json
│   │
│   ├── reporting/                         # NEW: Split from qa_qc_auditor.py & report_builder.py
│   │   ├── __init__.py
│   │   ├── qa_qc.py                       # .rpt parsers, 4-scenario gate & baseline delta metrics
│   │   ├── profiles.py                    # Critical-path WDS HGL & drainage trunk profile builders
│   │   ├── figures.py                     # 300 DPI Matplotlib charts
│   │   ├── excel_report.py                # Multi-sheet openpyxl audit workbook
│   │   └── doc_reports.py                 # python-docx & Markdown report compilers
│   │
│   ├── drainage/                          # Module B (Stormwater & Sanitary Collector)
│   │   ├── __init__.py
│   │   ├── drainage_engine.py
│   │   ├── drainage_hydrology.py          # Imports shared finite guard from hydraulics/validation.py
│   │   ├── collector_network.py           # Imports shared discretizer from spatial/discretization.py
│   │   ├── swmm_drainage_runner.py        # Imports shared locator from solvers/provenance.py
│   │   ├── drainage_report.py
│   │   └── drainage_config_template.yaml
│   │
│   ├── bin/                               # Bundled EPANET 2.2 & EPA SWMM 5.2 DLLs + C headers
│   ├── tests/
│   │   ├── test_section1a_generalization.py
│   │   └── test_drainage_engine.py
│   │
│   ├── hydraulics_sizing.py               # THIN FACADE re-exporting from spatial/, hydraulics/, reporting/
│   ├── network_remediator.py              # THIN FACADE re-exporting from remediation/
│   ├── solver_backends.py                 # THIN FACADE re-exporting from solvers/
│   ├── qa_qc_auditor.py                   # THIN FACADE re-exporting from reporting/qa_qc.py
│   └── report_builder.py                  # THIN FACADE re-exporting from reporting/
│
└── WDS_UI/                                # STREAMLIT GRAPHICAL STUDIO
    ├── app.py                             # Thin Streamlit entrypoint (<250 lines composing state/, viz/, tabs/)
    ├── clip_dem_cli.py                    # Standalone GeoTIFF bbox clipping CLI
    ├── custom_standards.json
    ├── requirements_locked.txt            # Pinned environment (never upgrade)
    ├── requirements_ui.txt
    ├── .streamlit/config.toml
    ├── .gitignore
    │
    ├── state/                             # NEW: Session state, YAML sync, config builders & readiness
    │   ├── __init__.py
    │   ├── session_state.py               # init_session_state, widget callbacks, default DataFrames
    │   ├── yaml_sync.py                   # apply_loaded_yaml_to_state
    │   ├── config_builders.py             # build_config_from_state, build_drainage_config_from_state, CRS check
    │   ├── readiness.py                   # evaluate_live_network_construction, live drainage, global readiness
    │   └── tank_siting_helpers.py         # select_optimal_tank_site_from_siting, manual tank validation, R1 offset
    │
    ├── viz/                               # NEW: Offline Plotly maps, longitudinal charts & click picker
    │   ├── __init__.py
    │   ├── terrain_map.py                 # build_interactive_terrain_plotly_figure
    │   ├── profiles.py                    # build_wds_hgl_plotly_figure, build_drainage_trunk_plotly_figure
    │   └── map_picker.py                  # render_interactive_terrain_picker, apply_map_click_selection, resolve_map_click_pick
    │
    ├── tabs/                              # NEW: Modular render_*() tab modules extracted from app.py L2601-L7277
    │   ├── __init__.py
    │   ├── sidebar.py
    │   ├── tab1_gis_intake.py
    │   ├── tab2_demographics.py
    │   ├── tab3_tank_catalog.py
    │   ├── tab4_drainage.py
    │   ├── tab5_criteria_run.py
    │   └── tab6_results_exports.py
    │
    ├── services/                          # NEW: UI workspace I/O, st.cache_data DEM wrappers & KMZ export
    │   ├── __init__.py
    │   ├── workspace_io.py                # Upload persistence, ASCII .inp check, run listing, YAML template loaders
    │   ├── dem_cache.py                   # st.cache_data wrappers & active run dem_clipped_cache.tif helpers
    │   └── kmz_export.py                  # Restored / guarded KMZ exporter replacing missing export_altofonte_kmz
    │
    ├── data_acquisition.py                # THIN FACADE re-exporting WDS_Package_v2.spatial.* + UI click/table helpers
    └── tests/
        └── test_ui_and_acquisition.py
```

---

## 2. Non-UI Spatial / GIS / DEM / Parser Consolidation Plan

1. **Eliminate Duplicated Core vs. UI Implementations:**
   - Merge `hydraulics_sizing.wgs84_to_utm` and `data_acquisition.project_wgs84_to_epsg` into `WDS_Package_v2/spatial/crs.py` (keeping both function names exported via compatibility facades).
   - Merge `hydraulics_sizing._bilinear_sample_grid` + `_sample_geotiff_elevations` + `sample_dem_elevations` with `data_acquisition._bilinear_grid` + `_sample_geotiff_raw_with_crs` + `clip_geotiff_to_bbox` + `sample_dem_with_provenance` into `WDS_Package_v2/spatial/dem.py`.
   - Move `data_acquisition.discretize_geojson_street_network` alongside `hydraulics_sizing.discretize_and_simplify_network` inside `WDS_Package_v2/spatial/discretization.py`, deleting the dynamic `_import_core_discretizer` bridge.
   - Move `fetch_osm_streets`, Overpass/Geofabrik `.osm.pbf` extraction, halo clipping, atomic node/link reconciliation, `acquire_online_network_and_dem`, and `load_builtin_benchmark_town` into `WDS_Package_v2/spatial/osm_acquisition.py` (parameterizing cache/output directories so `WDS_Package_v2` never hardcodes `WDS_UI/.osm_cache/`).
   - Move `parse_diurnal_pattern_file`, `parse_design_criteria_file`, `parse_drainage_idf_file`, `parse_drainage_catchment_file`, and `parse_critical_facilities_file` into `WDS_Package_v2/spatial/parsers.py`.
   - Move `load_regulatory_standards`, `save_custom_regulatory_standard`, `delete_custom_regulatory_standard`, `compute_regulatory_provenance_label`, and `merge_citations_without_duplicates` into `WDS_Package_v2/spatial/standards.py` (accepting explicit `standards_path` with UI default passed from `WDS_UI/`).
   - Keep `resolve_map_click_pick` in `WDS_UI/viz/map_picker.py` and `reconcile_edited_critical_facilities` in `WDS_UI/state/session_state.py`.

---

## 3. Backwards-Compatibility Facade Design

During Phase 2, every legacy top-level module remains in place as a **thin re-export facade** (preserving `__all__` and direct `from module import symbol` semantics) so CLI entry points, external YAML scripts, and all 3 `pytest` suites remain green throughout incremental refactoring:

| Legacy Import Path | Facade Re-Exports From | Special Preservation Notes |
| :--- | :--- | :--- |
| `WDS_Package_v2/hydraulics_sizing.py` | `spatial.{crs,dem,gis_io,discretization}`, `hydraulics.{demographics,validation,sizing,reliability}`, `reporting.qa_qc` | Preserves private helpers imported by tests (e.g., `_allocate_resident_and_floating_peak_demands`, `_solve_pda_python_fallback`). |
| `WDS_Package_v2/network_remediator.py` | `remediation.{topology,zoning,calibration}` | Preserves `CalibrationConvergenceError`, `remediate_and_calibrate`, `auto_cluster_zones_and_prvs`, etc. (drops or deprecates unused `_all_node_ids`). |
| `WDS_Package_v2/solver_backends.py` | `solvers.{provenance,inp_io,epanet_backend,swmm_backend}` | Eliminates directory collision once `solver_backends/` is relocated to `solvers/stubs/`. |
| `WDS_Package_v2/qa_qc_auditor.py` | `reporting.qa_qc` | Preserves `parse_epanet_rpt`, `parse_swmm_rpt_continuity`, `run_qa_qc_audit`. |
| `WDS_Package_v2/report_builder.py` | `reporting.{profiles,figures,excel_report,doc_reports}` | Preserves all 8 report/figure functions. |
| `WDS_UI/data_acquisition.py` | `WDS_Package_v2.spatial.*`, `WDS_Package_v2.hydraulics.demographics`, `WDS_UI.viz.map_picker`, `WDS_UI.state.session_state` | Keeps `WDS_UI/clip_dem_cli.py` and `WDS_UI/tests/test_ui_and_acquisition.py` imports intact without mass-rewriting tests on Day 1. |

---

## 4. Anomaly Resolution Plan

1. **Missing `export_altofonte_kmz` (`WDS_UI/app.py:66,81,7221` & `test_ui_and_acquisition.py:2332,2394`):** Implement clean `WDS_UI/services/kmz_export.py` (with compatibility shim `export_altofonte_kmz.py` if KMZ export is restored from external archive, OR wrap `import export_altofonte_kmz` in an optional `try/except ImportError` guard and mark the two KMZ tests accordingly—confirm choice with user before Stage 4).
2. **`solver_backends.py` vs. `solver_backends/` Collision:** Update `write_backend_stubs_and_metadata` in `WDS_Package_v2/solvers/provenance.py` to write `epanet_c_api_stub.py`, `swmm_c_api_stub.py`, and `source_provenance.json` into `WDS_Package_v2/solvers/stubs/`, then remove the empty `WDS_Package_v2/solver_backends/` directory.
3. **Duplicate Launchers:** Keep `launch_wds_studio.bat` at the workspace root as the single canonical launcher; replace `WDS_UI/Launch_WDS_Studio.bat` with a 1-line delegate to `..\launch_wds_studio.bat` or remove it after user confirmation.
4. **Unused Symbol `_all_node_ids` (`network_remediator.py:44`):** Remove during `remediation/topology.py` extraction.
5. **Runtime Clutter & Installer Cleanup:** Remove `external_sources/EPA SWMM/VSCodeUserSetup-x64-1.149.0.exe` (~270 MB), archive/prune old `WDS_UI/workspace_runs/` folders, and verify `.gitignore` excludes `WDS_UI/.venv/`, `WDS_UI/workspace_runs/`, `WDS_UI/.osm_cache/`, and `__pycache__/`.

---

## 5. Symbol-by-Symbol Monolith Decomposition Tables

Every class, function, and procedural UI section across the 6 monolith/colliding modules maps 1-to-1 with [code_catalog.csv](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/codebase_audit/code_catalog.csv):


### 5.1 Core Hydraulics Sizing Monolith (`WDS_Package_v2/hydraulics_sizing.py` — 49 items)

**Target distribution:** `WDS_Package_v2/hydraulics/demographics.py` (2), `WDS_Package_v2/hydraulics/reliability.py` (9), `WDS_Package_v2/hydraulics/sizing.py` (10), `WDS_Package_v2/hydraulics/validation.py` (4), `WDS_Package_v2/reporting/qa_qc.py` (2), `WDS_Package_v2/spatial/crs.py` (4), `WDS_Package_v2/spatial/dem.py` (5), `WDS_Package_v2/spatial/discretization.py` (6), `WDS_Package_v2/spatial/gis_io.py` (7)

| Symbol / UI Section | Kind | Lines | Current Domain | Proposed Target Submodule | Notes / Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `resolve_dem_vertical_uncertainty_m` | `function` | L58–L134 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | Provenance-aware DEM sigma_DEM resolver |
| `resolve_demographic_demands` | `function` | L137–L276 | Demographics, Demand Allocation & Diurnal Patterns | `WDS_Package_v2/hydraulics/demographics.py` | Resident + floating population demand validator |
| `_allocate_resident_and_floating_peak_demands` | `function` | L279–L323 | Demographics, Demand Allocation & Diurnal Patterns | `WDS_Package_v2/hydraulics/demographics.py` | Mass-conserving peak demand allocator |
| `compute_reservoir_siting_window` | `function` | L326–L499 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | 6-step reservoir elevation window & siting advisor |
| `_polyline_len_2d` | `function` | L506–L507 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | 2D polyline Euclidean length helper |
| `_interpolate_polyline_point` | `function` | L510–L529 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | Arc-length polyline point interpolation |
| `_split_polyline_at_fractions` | `function` | L532–L577 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | Exact length-preserving polyline splitter |
| `discretize_and_simplify_network` | `function` | L580–L998 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | Core topological graph discretizer (419L); wrapped by data_acquisition |
| `is_discretization_enabled` | `function` | L1001–L1013 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | Discretization config gate predicate |
| `discretize_epanet_model` | `function` | L1016–L1135 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | EPANET dict discretization preserving protected nodes |
| `validate_projected_metric_crs` | `function` | L1138–L1167 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | Metric CRS validator rejecting geographic CRSs |
| `wgs84_to_utm` | `function` | L1170–L1223 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | DUPLICATE_CANDIDATE: overlaps project_wgs84_to_epsg in data_acquisition.py |
| `_is_finite_number` | `function` | L1226–L1232 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/validation.py` | DUPLICATE_HELPER: duplicated in drainage_hydrology.py and data_acquisition.py |
| `apply_gis_overlays` | `function` | L1235–L1280 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | CSV GIS elevation & pipe length override loader |
| `colebrook_white_f` | `function` | L1283–L1298 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | Iterative Colebrook-White Darcy friction solver |
| `detect_source_and_primary_feed` | `function` | L1301–L1326 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/validation.py` | Primary source & feed pipe resolver |
| `validate_pipe_catalog` | `function` | L1329–L1414 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/validation.py` | Commercial pipe catalog physical validator |
| `validate_project_inputs` | `function` | L1417–L1612 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/validation.py` | Zero-assumption project config validation gate |
| `compute_engineering_sizing` | `function` | L1615–L1882 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | Demand rescaling, tank sizing, feed sizing & aging check |
| `compute_tank_geometry` | `function` | L1885–L1962 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | Structural circular/rectangular tank geometry |
| `_compute_clean_friction_loss_m` | `function` | L1965–L1986 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | H-W / D-W clean pipe head-loss calculator |
| `analyze_pipe_catalog_multi_constraint` | `function` | L1989–L2201 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | 5-constraint commercial pipe catalog analyzer |
| `size_feed_pipe` | `function` | L2204–L2346 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | Gravity vs pumped transmission main sizer |
| `size_adduction_pipeline` | `function` | L2349–L2582 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | Spring Tank -> Adduction -> Municipal Head Tank sizer |
| `_resolve_gis_path` | `function` | L2589–L2597 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | Relative/absolute GIS file path resolver |
| `_looks_like_wgs84_coords` | `function` | L2600–L2612 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | Heuristic geographic vs planar coordinate detector |
| `_maybe_project_xy` | `function` | L2615–L2623 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | Conditional WGS84-to-UTM coordinate projector |
| `_parse_wkt_linestring` | `function` | L2626–L2642 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | WKT LINESTRING / JSON coordinate parser |
| `_extract_kml_bytes` | `function` | L2645–L2653 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | KML/KMZ XML payload extractor |
| `_parse_kml_coord_text` | `function` | L2656–L2664 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | KML coordinate string parser |
| `load_gis_nodes` | `function` | L2667–L2809 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | CSV/GeoJSON/KML/KMZ candidate node loader |
| `load_gis_links` | `function` | L2812–L2971 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | CSV/GeoJSON/KML/KMZ street/pipe alignment loader |
| `_bilinear_sample_grid` | `function` | L2974–L2998 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | DUPLICATE_CANDIDATE: overlaps _bilinear_grid in data_acquisition.py |
| `_sample_geotiff_elevations` | `function` | L3001–L3134 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | DUPLICATE_CANDIDATE: overlaps _sample_geotiff_raw_with_crs in data_acquisition.py |
| `_interpolate_dem_points` | `function` | L3137–L3192 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | Delaunay TIN DEM point cloud interpolator |
| `sample_dem_elevations` | `function` | L3195–L3292 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | DUPLICATE_CANDIDATE: overlaps sample_dem_with_provenance in data_acquisition.py |
| `size_initial_network_pipes` | `function` | L3295–L3434 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | Spanning-tree continuity pipe sizer (D_init) |
| `synthesize_network_from_gis` | `function` | L3437–L4092 | Hydraulic Sizing, Tank Geometry & Network Synthesis | `WDS_Package_v2/hydraulics/sizing.py` | End-to-end GIS-to-EPANET network synthesizer (656L) |
| `_get_node_boundary_flags` | `function` | L4099–L4105 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | Boundary-clipped & external-loop flag reader |
| `_build_active_undirected_links` | `function` | L4108–L4146 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | Undirected active link adjacency builder |
| `_tarjan_find_bridges` | `function` | L4149–L4186 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | Iterative Tarjan bridge-finding with multi-edges |
| `_bfs_reachable` | `function` | L4189–L4198 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | BFS reachability utility |
| `_estimate_topological_pipe_flows` | `function` | L4201–L4254 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | Resistance shortest-path flow estimator |
| `identify_critical_break_candidates` | `function` | L4257–L4471 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | SPOF bridge vs looped arterial break ranker |
| `design_isolation_valve_plan` | `function` | L4474–L4764 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | N/N-1 isolation valve placement planner |
| `_solve_pda_python_fallback` | `function` | L4767–L4993 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | Pure-Python Wagner PDA contingency solver |
| `run_n_minus_1_reliability_audit` | `function` | L4996–L5409 | Network Topology, N-1 Reliability & Isolation Valves | `WDS_Package_v2/hydraulics/reliability.py` | Full N-1 pipe breakage PDA & Todini IR audit (414L) |
| `extract_run_benchmark_metrics` | `function` | L5412–L5445 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/qa_qc.py` | Scalar benchmark metric extractor from qa_qc_summary |
| `build_baseline_comparison_table` | `function` | L5448–L5516 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/qa_qc.py` | Baseline vs current scenario delta builder |

### 5.2 UI Spatial Acquisition Monolith (`WDS_UI/data_acquisition.py` — 57 items)

**Target distribution:** `WDS_Package_v2/hydraulics/demographics.py` (1), `WDS_Package_v2/hydraulics/validation.py` (1), `WDS_Package_v2/spatial/crs.py` (6), `WDS_Package_v2/spatial/dem.py` (12), `WDS_Package_v2/spatial/discretization.py` (3), `WDS_Package_v2/spatial/gis_io.py` (3), `WDS_Package_v2/spatial/osm_acquisition.py` (19), `WDS_Package_v2/spatial/parsers.py` (5), `WDS_Package_v2/spatial/standards.py` (5), `WDS_UI/state/session_state.py` (1), `WDS_UI/viz/map_picker.py` (1)

| Symbol / UI Section | Kind | Lines | Current Domain | Proposed Target Submodule | Notes / Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `_utc_now_iso` | `function` | L103–L104 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: UTC timestamp helper |
| `_is_finite` | `function` | L107–L113 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/hydraulics/validation.py` | CONSOLIDATE_TO_ENGINE; DUPLICATE_HELPER of _is_finite_number |
| `detect_utm_crs_from_wgs84` | `function` | L120–L189 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | CONSOLIDATE_TO_ENGINE: deterministic UTM EPSG detector |
| `_get_pyproj_transformer` | `function` | L193–L195 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | CONSOLIDATE_TO_ENGINE: cached pyproj transformer |
| `project_wgs84_to_epsg` | `function` | L198–L202 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of hydraulics_sizing.wgs84_to_utm |
| `unproject_epsg_to_wgs84` | `function` | L205–L209 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | CONSOLIDATE_TO_ENGINE: inverse UTM->WGS84 projector |
| `_build_geojson_from_overpass_elements` | `function` | L216–L263 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: Overpass JSON -> projected GeoJSON converter |
| `_extract_critical_facilities_from_overpass_elements` | `function` | L266–L387 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: NWR critical facilities extractor |
| `expand_bbox_wgs84_by_meters` | `function` | L390–L408 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | CONSOLIDATE_TO_ENGINE: metric bbox expander |
| `snap_critical_facilities_to_nodes` | `function` | L411–L487 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: 250m critical facility node snapper |
| `parse_critical_facilities_file` | `function` | L490–L571 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/parsers.py` | CONSOLIDATE_TO_ENGINE: CSV/GeoJSON critical facilities parser |
| `_natural_node_sort_key` | `function` | L574–L577 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | CONSOLIDATE_TO_ENGINE; DUPLICATE_HELPER also in app.py:339 |
| `reconcile_edited_critical_facilities` | `function` | L580–L659 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | KEEP_IN_UI: reconciles Tab 1 edited facilities DataFrame |
| `apply_along_reach_median_spike_filter` | `function` | L662–L732 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: 3-point DEM spike filter |
| `_project_geojson_polygon_to_utm` | `function` | L735–L757 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/crs.py` | CONSOLIDATE_TO_ENGINE: GeoJSON polygon UTM projector |
| `clip_and_tag_halo_streets` | `function` | L760–L927 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: 250m halo clipper & border stub tagger |
| `clip_bbox_to_urban_core` | `function` | L930–L977 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: large municipal polygon urban-core clipper |
| `fetch_osm_streets` | `function` | L980–L1065 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: Overpass API street & amenity fetcher |
| `_bbox_inside_region` | `function` | L1068–L1076 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: Geofabrik region bbox containment predicate |
| `list_cached_geofabrik_pbfs` | `function` | L1079–L1087 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: local .osm.pbf cache lister |
| `select_geofabrik_extract_for_bbox` | `function` | L1090–L1149 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: Geofabrik regional extract selector |
| `download_geofabrik_extract` | `function` | L1152–L1221 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: Geofabrik .osm.pbf downloader |
| `extract_osm_from_pbf` | `function` | L1224–L1446 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: local .osm.pbf highway & facility extractor |
| `extract_osm_street_network` | `function` | L1449–L1604 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: Overpass multi-mirror + PBF fallback orchestrator |
| `_bilinear_grid` | `function` | L1611–L1624 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of _bilinear_sample_grid |
| `compute_fast_file_hash` | `function` | L1627–L1639 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: fast content+stat SHA-256 fingerprint |
| `_inspect_raster_resolution_m` | `function` | L1642–L1673 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: GeoTIFF resolution, CRS & sigma_DEM inspector |
| `clip_geotiff_to_bbox` | `function` | L1676–L1861 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: windowed GeoTIFF pre-clipper |
| `sample_dem_preview_points_windowed` | `function` | L1864–L1944 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: windowed coarse DEM preview grid sampler |
| `_sample_geotiff_raw_with_crs` | `function` | L1947–L2095 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of _sample_geotiff_elevations |
| `_sample_local_geotiff` | `function` | L2098–L2120 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: local GeoTIFF sampling helper |
| `sample_geotiff_with_crs_and_fallback` | `function` | L2123–L2210 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: GeoTIFF CRS-reprojected sampler with fallback |
| `sample_dem_with_provenance` | `function` | L2213–L2398 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE; DUPLICATE_CANDIDATE of sample_dem_elevations |
| `_point_in_ring` | `function` | L2405–L2422 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | CONSOLIDATE_TO_ENGINE: ray-casting point-in-polygon helper |
| `_point_in_geojson_geom` | `function` | L2425–L2439 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/gis_io.py` | CONSOLIDATE_TO_ENGINE: GeoJSON geometry containment predicate |
| `allocate_population_with_provenance` | `function` | L2442–L2562 | Demographics, Demand Allocation & Diurnal Patterns | `WDS_Package_v2/hydraulics/demographics.py` | CONSOLIDATE_TO_ENGINE: census polygon & raster population allocator |
| `parse_diurnal_pattern_file` | `function` | L2569–L2652 | Demographics, Demand Allocation & Diurnal Patterns | `WDS_Package_v2/spatial/parsers.py` | CONSOLIDATE_TO_ENGINE: 24h diurnal curve CSV/XLSX/JSON/YAML parser |
| `parse_design_criteria_file` | `function` | L2655–L2751 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/spatial/parsers.py` | CONSOLIDATE_TO_ENGINE: regulatory design criteria file parser |
| `parse_drainage_idf_file` | `function` | L2754–L2847 | Module B Drainage Collector | `WDS_Package_v2/spatial/parsers.py` | CONSOLIDATE_TO_ENGINE: drainage IDF table/power-law file parser |
| `parse_drainage_catchment_file` | `function` | L2850–L2951 | Module B Drainage Collector | `WDS_Package_v2/spatial/parsers.py` | CONSOLIDATE_TO_ENGINE: drainage catchment/manhole file parser |
| `_import_core_discretizer` | `function` | L2958–L2964 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | CONSOLIDATE_TO_ENGINE: dynamic bridge wrapper to hydraulics_sizing (obsolete once consolidated) |
| `discretize_and_simplify_network` | `function` | L2967–L2970 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | DUPLICATE_WRAPPER: thin forwarder to hydraulics_sizing.discretize_and_simplify_network |
| `_make_geotiff_point_sampler` | `function` | L2973–L3094 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: windowed GeoTIFF point sampler closure |
| `discretize_geojson_street_network` | `function` | L3097–L3252 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/discretization.py` | CONSOLIDATE_TO_ENGINE: GeoJSON street discretization pre-pass |
| `_extract_largest_connected_component` | `function` | L3255–L3290 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: connected component filter for clipped streets |
| `reconcile_nodes_and_links_atomically` | `function` | L3293–L3408 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: atomic node/link referential integrity gate |
| `_build_osm_cache_path` | `function` | L3411–L3432 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: deterministic .osm_cache path builder |
| `_write_reconciled_network_files` | `function` | L3435–L3494 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: atomic GeoJSON + node/DEM CSV writer |
| `resample_network_elevations_from_geotiff` | `function` | L3497–L3636 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/dem.py` | CONSOLIDATE_TO_ENGINE: 1-click GeoTIFF node elevation resampler |
| `acquire_online_network_and_dem` | `function` | L3639–L4286 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: end-to-end OSM + DEM acquisition pipeline (648L) |
| `load_builtin_benchmark_town` | `function` | L4293–L4464 | Spatial Acquisition, CRS/UTM & DEM Terrain | `WDS_Package_v2/spatial/osm_acquisition.py` | CONSOLIDATE_TO_ENGINE: offline provenance-tagged benchmark town loader |
| `resolve_map_click_pick` | `function` | L4467–L4610 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/viz/map_picker.py` | KEEP_IN_UI: Plotly on_select click coordinate & DEM resolver |
| `load_regulatory_standards` | `function` | L4744–L4769 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/spatial/standards.py` | CONSOLIDATE_TO_ENGINE: built-in + custom regulatory standards loader |
| `save_custom_regulatory_standard` | `function` | L4772–L4850 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/spatial/standards.py` | CONSOLIDATE_TO_ENGINE: custom regulatory standard JSON writer |
| `delete_custom_regulatory_standard` | `function` | L4853–L4876 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/spatial/standards.py` | CONSOLIDATE_TO_ENGINE: custom regulatory standard deleter |
| `compute_regulatory_provenance_label` | `function` | L4879–L4928 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/spatial/standards.py` | CONSOLIDATE_TO_ENGINE: regulatory provenance label formatter |
| `merge_citations_without_duplicates` | `function` | L4931–L4944 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/spatial/standards.py` | CONSOLIDATE_TO_ENGINE: assumption citation deduplicator |

### 5.3 Streamlit Studio Application Monolith (Helpers + Procedural UI Sections) (`WDS_UI/app.py` — 59 items)

**Target distribution:** `WDS_Package_v2/spatial/gis_io.py` (1), `WDS_UI/app.py` (2), `WDS_UI/services/dem_cache.py` (8), `WDS_UI/services/kmz_export.py` (1), `WDS_UI/services/workspace_io.py` (8), `WDS_UI/state/config_builders.py` (3), `WDS_UI/state/readiness.py` (3), `WDS_UI/state/session_state.py` (10), `WDS_UI/state/tank_siting_helpers.py` (3), `WDS_UI/state/yaml_sync.py` (1), `WDS_UI/tabs/sidebar.py` (1), `WDS_UI/tabs/tab1_gis_intake.py` (4), `WDS_UI/tabs/tab2_demographics.py` (1), `WDS_UI/tabs/tab3_tank_catalog.py` (1), `WDS_UI/tabs/tab4_drainage.py` (1), `WDS_UI/tabs/tab5_criteria_run.py` (1), `WDS_UI/tabs/tab6_results_exports.py` (5), `WDS_UI/viz/map_picker.py` (2), `WDS_UI/viz/profiles.py` (2), `WDS_UI/viz/terrain_map.py` (1)

| Symbol / UI Section | Kind | Lines | Current Domain | Proposed Target Submodule | Notes / Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `_cached_build_run_kmz` | `function` | L78–L81 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/services/kmz_export.py` | BROKEN_IMPORT: calls missing export_altofonte_kmz.build_run_kmz_bytes |
| `_slugify` | `function` | L109–L111 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Filename slug helper |
| `_is_inside_dir` | `function` | L114–L119 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Directory containment path-safety check |
| `load_engine_config_template` | `function` | L123–L126 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Loads WDS_Package_v2/config_template.yaml |
| `load_drainage_config_template` | `function` | L130–L133 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Loads WDS_Package_v2/drainage/drainage_config_template.yaml |
| `probe_local_solver_sources` | `function` | L137–L165 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_UI/services/workspace_io.py` | Read-only probe of external_sources/ headers |
| `evaluate_crs_metric_status` | `function` | L168–L213 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/config_builders.py` | Metric CRS badge status wrapper |
| `list_completed_runs` | `function` | L216–L230 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Lists completed runs in WDS_UI/workspace_runs/ |
| `save_uploaded_bytes` | `function` | L233–L239 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Persists Streamlit uploaded files to session dir |
| `parse_uploaded_network` | `function` | L242–L260 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/workspace_io.py` | Parses ASCII .inp/.net; rejects binary .net |
| `_default_catalog_df` | `function` | L267–L278 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Default commercial pipe catalog DataFrame |
| `_extract_candidate_nodes_utm` | `function` | L281–L323 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | Extracts candidate junction/source UTM coords for DEM sampling |
| `_apply_pending_state_updates` | `function` | L326–L336 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Applies deferred session_state mutations pre-widget render |
| `_natural_node_sort_key` | `function` | L339–L342 | UI Session State, Configuration Builders & Readiness Gates | `WDS_Package_v2/spatial/gis_io.py` | DUPLICATE_HELPER: identical to data_acquisition._natural_node_sort_key |
| `_sync_edited_critical_facilities_df` | `function` | L345–L360 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Syncs Tab 1 edited critical facilities table |
| `_sync_auto_tank_from_tab1` | `function` | L363–L365 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Widget callback syncing Tab 1 -> Tab 3 auto-tank flag |
| `_sync_auto_tank_from_tab3` | `function` | L368–L370 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Widget callback syncing Tab 3 -> Tab 1 auto-tank flag |
| `_sync_tank_xy_from_tab1` | `function` | L373–L376 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Widget callback syncing Tab 1 -> Tab 3 tank XY |
| `_sync_tank_xy_from_tab3` | `function` | L379–L382 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Widget callback syncing Tab 3 -> Tab 1 tank XY |
| `_cached_clip_dem_to_study_bbox` | `function` | L386–L402 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | st.cache_data wrapper around clip_geotiff_to_bbox |
| `_cached_sample_dem_elevations` | `function` | L406–L424 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | st.cache_data wrapper around DEM sampling |
| `_cached_dem_preview_data` | `function` | L428–L474 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | st.cache_data wrapper for coarse DEM preview points |
| `_active_dem_cache_dir` | `function` | L477–L482 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | Resolves active run DEM cache directory |
| `_resolve_active_study_bbox_utm` | `function` | L485–L534 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | Infers active study UTM bounding box |
| `_preclip_geotiff_for_active_study` | `function` | L537–L557 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | Pre-clips GeoTIFF to dem_clipped_cache.tif |
| `_extract_dem_points_and_bbox` | `function` | L560–L612 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/services/dem_cache.py` | Extracts cached DEM preview points & UTM bounds |
| `select_optimal_tank_site_from_siting` | `function` | L615–L703 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/tank_siting_helpers.py` | Selects highest-scoring tank site from 6-step siting |
| `validate_manual_tank_coordinates` | `function` | L706–L761 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/tank_siting_helpers.py` | Validates manual UTM tank coordinates |
| `_default_pattern_df` | `function` | L764–L769 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Default 24h diurnal curve DataFrame |
| `_default_sources_df` | `function` | L772–L783 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Default upstream sources DataFrame |
| `_compute_upstream_source_offset` | `function` | L786–L819 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/tank_siting_helpers.py` | Offsets upstream reservoir R1 along outward bearing |
| `init_session_state` | `function` | L822–L1149 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/session_state.py` | Initializes all Streamlit session_state keys (328L) |
| `apply_loaded_yaml_to_state` | `function` | L1152–L1399 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/yaml_sync.py` | Hydrates session_state from loaded config YAML (248L) |
| `build_config_from_state` | `function` | L1402–L1681 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/config_builders.py` | Compiles Module A config dict from session_state (280L) |
| `evaluate_live_network_construction` | `function` | L1684–L1773 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/readiness.py` | Live Steps 1-3 construction & validation evaluator |
| `build_drainage_config_from_state` | `function` | L1776–L1929 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/config_builders.py` | Compiles Module B drainage config dict from session_state (154L) |
| `evaluate_live_drainage_validation` | `function` | L1932–L1948 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/readiness.py` | Live Module B DAG & runoff validation evaluator |
| `evaluate_global_readiness_strip` | `function` | L1962–L2091 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/state/readiness.py` | 5-stage pre-flight readiness strip evaluator |
| `build_interactive_terrain_plotly_figure` | `function` | L2094–L2302 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/viz/terrain_map.py` | Offline Plotly projected-UTM terrain map builder (209L) |
| `apply_map_click_selection` | `function` | L2305–L2319 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/viz/map_picker.py` | Handles Plotly on_select click coordinate pick |
| `build_wds_hgl_plotly_figure` | `function` | L2322–L2396 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/viz/profiles.py` | Interactive Plotly WDS HGL profile chart |
| `build_drainage_trunk_plotly_figure` | `function` | L2399–L2471 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/viz/profiles.py` | Interactive Plotly drainage trunk sewer profile chart |
| `render_interactive_terrain_picker` | `function` | L2474–L2541 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/viz/map_picker.py` | Renders Plotly click-to-pick UTM terrain map widget |
| `Section 4: State Initialization & Studio Page Header` | `ui_section` | L2542–L2600 | UI Session State, Configuration Builders & Readiness Gates | `WDS_UI/app.py` | Applies pending state, initializes session_state, renders title & readiness strip |
| `Sidebar: Engine Status, Completed Run Loader & YAML Config Actions` | `ui_section` | L2601–L2644 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/sidebar.py` | Solver provenance status, saved run loader & YAML import/export |
| `Section 5: Six-Tab Unified Engineering Workspace Declaration` | `ui_section` | L2645–L2661 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/app.py` | Declares tab1..tab6 Streamlit workspace layout |
| `Tab 1 (Step 1): CRS/UTM, Online/Manual GIS Ingestion, Critical Facilities & Terrain Picker` | `ui_section` | L2662–L4192 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab1_gis_intake.py` | Largest UI block (1531L): CRS, Overpass/PBF/manual GIS, GeoTIFF pre-clip & click map |
| `Tab 1 (Discretization): Topological Discretization & Simplification Controls` | `ui_section` | L4193–L4351 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab1_gis_intake.py` | L_max, Delta_z_max, L_min discretization toggles & live preview |
| `Tab 1 (Step 2): Automated OSM/Polyline Length & DEM Elevation Refinement` | `ui_section` | L4352–L4394 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab1_gis_intake.py` | Step 2 DEM/length refinement diagnostics |
| `Tab 1 (Step 3): Demand Allocation & Continuity Initial Pipe Sizing` | `ui_section` | L4395–L4453 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab1_gis_intake.py` | Step 3 continuity D_init live evaluation |
| `Tab 2: Resident & Floating Population Mass Balance & 24h Diurnal Curve` | `ui_section` | L4454–L4704 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab2_demographics.py` | P_res/P_f sliders, diurnal upload/editor & live curve |
| `Tab 3: Source Inflow, Pump/Transmission, Balancing Tank, Pipe Catalog & Siting` | `ui_section` | L4705–L5418 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab3_tank_catalog.py` | Q_g, TDH/pump, tank geometry, pipe catalog editor & 6-step siting |
| `Tab 4: Module B Stormwater & Sanitary Collector Design` | `ui_section` | L5419–L5764 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab4_drainage.py` | System type, Module A->B sanitary bridge, IDF & catchment DAG inputs |
| `Tab 5: Hydraulic Criteria, Regulatory Standards, Zoning, N-1 & Execution Gate` | `ui_section` | L5765–L6345 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab5_criteria_run.py` | Standards CRUD, zoning/N-1 policy & unified A/B execution runner |
| `Tab 6 (Overview): Master Urban Water Cycle QA/QC Scorecard & Baseline Snapshot` | `ui_section` | L6346–L6540 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab6_results_exports.py` | Master QA/QC scorecard & baseline delta comparison table |
| `Tab 6 (Module A): WDS Diagnostics, EPANET/SWMM Charts & N-1 / Valve Audit` | `ui_section` | L6541–L6954 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab6_results_exports.py` | EPANET vs SWMM diagnostics, 300 DPI figures, N-1 PDA & valve tables |
| `Tab 6 (Module B): Drainage Collector Sizing & EPA SWMM 5.2 Verification` | `ui_section` | L6955–L7076 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab6_results_exports.py` | Collector sizing tables & free-surface SWMM continuity results |
| `Tab 6 (Profiles): Interactive Longitudinal WDS HGL & Trunk Sewer Profiles` | `ui_section` | L7077–L7131 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab6_results_exports.py` | Plotly critical-path HGL & longest trunk sewer profile viewers |
| `Tab 6 (Exports): One-Click Reports, Workbooks, Models, KMZ & Bundle Downloads` | `ui_section` | L7132–L7277 | UI Visualization, Interactive Maps & Studio Tabs | `WDS_UI/tabs/tab6_results_exports.py` | DOCX/MD/XLSX/ZIP downloads + BROKEN_IMPORT _cached_build_run_kmz call at L7221 |

### 5.4 Network Remediator Monolith (`WDS_Package_v2/network_remediator.py` — 12 items)

**Target distribution:** `WDS_Package_v2/remediation/calibration.py` (4), `WDS_Package_v2/remediation/topology.py` (5), `WDS_Package_v2/remediation/zoning.py` (3)

| Symbol / UI Section | Kind | Lines | Current Domain | Proposed Target Submodule | Notes / Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CalibrationConvergenceError` | `class` | L32–L37 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/calibration.py` | PRV calibration non-convergence exception |
| `_all_node_ids` | `function` | L44–L49 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/topology.py` | UNUSED_SYMBOL: 0 callers across WDS_Package_v2 and WDS_UI |
| `_source_ids` | `function` | L52–L53 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/topology.py` | Source reservoir/tank ID set |
| `_build_directed_hydraulic_graph` | `function` | L56–L109 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/topology.py` | Directed open-flow graph across PIPES/PUMPS/VALVES |
| `validate_network_topology` | `function` | L112–L194 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/topology.py` | Topology endpoint, loop, length & reachability validator |
| `verify_zero_parallel_bypass` | `function` | L197–L267 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/topology.py` | Multi-hop cross-zone bypass path auditor |
| `_estimate_source_head_bounds` | `function` | L274–L306 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/zoning.py` | Min/max head bounds per source/pump |
| `auto_cluster_zones_and_prvs` | `function` | L309–L739 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/zoning.py` | Data-driven elevation zoning & series _V PRV insertion (431L) |
| `build_epanet_scenario_model` | `function` | L746–L983 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/zoning.py` | Scenario builder (Baseline, Peak, Min, EPS) |
| `_run_model` | `function` | L990–L995 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/calibration.py` | Candidate EPANET simulation wrapper |
| `_evaluate_candidate` | `function` | L998–L1038 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/calibration.py` | Violation counter & magnitude scorer |
| `remediate_and_calibrate` | `function` | L1041–L1356 | Elevation Zoning, Remediation & PRV Calibration | `WDS_Package_v2/remediation/calibration.py` | Closed-loop PRV calibration with rollback & upsizing (316L) |

### 5.5 Report Builder Monolith (`WDS_Package_v2/report_builder.py` — 8 items)

**Target distribution:** `WDS_Package_v2/reporting/doc_reports.py` (2), `WDS_Package_v2/reporting/excel_report.py` (1), `WDS_Package_v2/reporting/figures.py` (3), `WDS_Package_v2/reporting/profiles.py` (2)

| Symbol / UI Section | Kind | Lines | Current Domain | Proposed Target Submodule | Notes / Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `build_wds_hgl_profile` | `function` | L28–L201 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/profiles.py` | Critical-path WDS longitudinal HGL builder |
| `plot_wds_hgl_profile` | `function` | L204–L274 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/figures.py` | 300 DPI PNG WDS HGL exporter |
| `build_drainage_trunk_profile` | `function` | L277–L389 | Module B Drainage Collector | `WDS_Package_v2/reporting/profiles.py` | Longest drainage trunk longitudinal profile builder |
| `plot_drainage_trunk_profile` | `function` | L392–L437 | Module B Drainage Collector | `WDS_Package_v2/reporting/figures.py` | 300 DPI PNG drainage trunk exporter |
| `generate_figures` | `function` | L440–L632 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/figures.py` | 4-chart 300 DPI PNG suite generator |
| `generate_excel_audit` | `function` | L635–L900 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/excel_report.py` | Multi-sheet openpyxl audit workbook compiler |
| `generate_word_report` | `function` | L903–L1180 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/doc_reports.py` | python-docx technical report compiler |
| `generate_markdown_report` | `function` | L1183–L1512 | QA/QC Auditing & Multi-Format Technical Reporting | `WDS_Package_v2/reporting/doc_reports.py` | Markdown technical report compiler |

### 5.6 Solver Backends Module (Collision Resolution) (`WDS_Package_v2/solver_backends.py` — 12 items)

**Target distribution:** `WDS_Package_v2/solvers/epanet_backend.py` (1), `WDS_Package_v2/solvers/inp_io.py` (2), `WDS_Package_v2/solvers/provenance.py` (8), `WDS_Package_v2/solvers/swmm_backend.py` (1)

| Symbol / UI Section | Kind | Lines | Current Domain | Proposed Target Submodule | Notes / Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `EngineSourceProvenance` | `class` | L45–L59 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | NAMING_COLLISION: module vs solver_backends/ dir |
| `detect_compiler_toolchain` | `function` | L62–L67 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | Checks gcc/cl/cmake on PATH for EPANET/SWMM provenance |
| `locate_external_sources` | `function` | L70–L89 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | DUPLICATE_HELPER: overlaps locate_external_sources in swmm_drainage_runner.py |
| `_find_matching_subdir` | `function` | L92–L100 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | Engine C source directory finder |
| `parse_epanet_sources` | `function` | L103–L191 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | EPANET 2.2 C-header parser |
| `parse_swmm_sources` | `function` | L194–L295 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | EPA SWMM 5.2 C-header parser |
| `write_backend_stubs_and_metadata` | `function` | L298–L372 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | Stub & source_provenance.json writer |
| `parse_epanet_inp` | `function` | L379–L472 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/inp_io.py` | Native EPANET 2.2 .inp parser |
| `write_epanet_inp` | `function` | L475–L554 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/inp_io.py` | Native EPANET 2.2 .inp writer |
| `EpanetBackend` | `class` | L561–L676 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/epanet_backend.py` | Source-validated epanet22.dll ctypes wrapper |
| `SwmmBackend` | `class` | L687–L1125 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/swmm_backend.py` | Source-validated swmm5.dll Dynamic-Wave converter & runner (439L) |
| `initialize_solver_backends` | `function` | L1128–L1139 | Solver Backends, C-API Bindings & Dual-Engine Verification | `WDS_Package_v2/solvers/provenance.py` | Solver discovery, header parse & DLL binding initializer |

---

## 6. Ordered Phase 2 Migration & Verification Roadmap

Every Phase 2 stage is gated by the locked virtual environment interpreter (`WDS_UI\.venv\Scripts\python.exe -B`) and existing `pytest` suites—never modifying global Python or upgrading `WDS_UI\requirements_locked.txt`.

1. **Gate 0 — Pre-Refactor Safety Checkpoint (Mandatory First Step):**
   - Since no `.git` repository currently exists, run `git init` at the workspace root, verify `.gitignore` excludes `WDS_UI/.venv/`, `WDS_UI/workspace_runs/`, `WDS_UI/.osm_cache/`, `__pycache__/`, `*.py[cod]`, and large non-code binary assets (or create a verified ZIP snapshot backup), and commit a clean baseline checkpoint before touching any `.py` file.
   - Run baseline `pytest` sanity check (`WDS_UI\.venv\Scripts\python.exe -B -m pytest WDS_Package_v2/tests WDS_UI/tests`) to record pre-refactor status (especially noting the `export_altofonte_kmz` baseline state).
2. **Stage 1 — Resolve `solver_backends` Naming Collision & Build `WDS_Package_v2/solvers/`:**
   - Extract `provenance.py`, `inp_io.py`, `epanet_backend.py`, `swmm_backend.py`; relocate stubs to `solvers/stubs/`; convert `solver_backends.py` to a thin facade; point `drainage/swmm_drainage_runner.py` to shared `locate_external_sources`.
   - **Gate:** `WDS_UI\.venv\Scripts\python.exe -B -m pytest WDS_Package_v2/tests` passes + zero `__pycache__` in `WDS_Package_v2/`.
3. **Stage 2 — Consolidate Non-UI GIS/DEM/CRS/OSM/Parsers into `WDS_Package_v2/spatial/`:**
   - Create `WDS_Package_v2/spatial/` modules; migrate 55 non-UI functions from `data_acquisition.py` and 22 spatial functions from `hydraulics_sizing.py`; convert `WDS_UI/data_acquisition.py` into a thin compatibility facade.
   - **Gate:** `WDS_UI\.venv\Scripts\python.exe -B -m pytest WDS_Package_v2/tests WDS_UI/tests` (excluding/mocking `export_altofonte_kmz` per Stage 4 decision) + headless import check verifying zero `streamlit` imports in `WDS_Package_v2/`.
4. **Stage 3 — Decompose Remaining Module A Monoliths Behind Facades:**
   - Split `hydraulics_sizing.py` → `hydraulics/`; split `network_remediator.py` → `remediation/`; split `qa_qc_auditor.py` & `report_builder.py` → `reporting/`. Keep thin facades at all original paths.
   - **Gate:** Full `WDS_Package_v2/tests` pass + CLI smoke check on `wds_engine.py --help` and `drainage_engine.py --help`.
5. **Stage 4 — Decompose `WDS_UI/app.py` into `state/`, `viz/`, `tabs/`, `services/` & Resolve KMZ Exporter:**
   - Extract 43 helper functions into `state/`, `viz/`, `services/` and 16 procedural UI sections into `tabs/`; shrink `WDS_UI/app.py` to a clean composition entrypoint; resolve `export_altofonte_kmz` via `WDS_UI/services/kmz_export.py` or guarded optional import; unify launcher onto `launch_wds_studio.bat`.
   - **Gate:** Full `WDS_UI\.venv\Scripts\python.exe -B -m pytest WDS_Package_v2/tests WDS_UI/tests` passes cleanly + Streamlit startup smoke test.
6. **Stage 5 — Final Hygiene & Optional Test Suite Modularization:**
   - Optionally split `test_section1a_generalization.py` and `test_ui_and_acquisition.py` per domain submodule and share `_write_test_geotiff` only if desired; confirm zero `__pycache__` in `WDS_Package_v2/` and commit clean Phase 2 state.
