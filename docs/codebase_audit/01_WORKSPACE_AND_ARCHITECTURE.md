# 01 — Workspace Map, Architecture, Dependency Graph & Health Audit

> **Phase 1 Static Audit Deliverable** | Generated strictly via static AST & filesystem inspection (`WDS_UI\.venv\Scripts\python.exe -B`), zero source mutations, zero `__pycache__` in `WDS_Package_v2/`, no `pytest` execution.

---

## 1. Taxonomy & Software Layer Legend

Every module, class, top-level function, procedural UI section, and supporting runtime asset in [code_catalog.csv](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/codebase_audit/code_catalog.csv) is classified along two axes:

1. **Engineering Domain / Capability** (Primary Axis):
   - `Spatial Acquisition, CRS/UTM & DEM Terrain`
   - `Demographics, Demand Allocation & Diurnal Patterns`
   - `Hydraulic Sizing, Tank Geometry & Network Synthesis`
   - `Network Topology, N-1 Reliability & Isolation Valves`
   - `Elevation Zoning, Remediation & PRV Calibration`
   - `Solver Backends, C-API Bindings & Dual-Engine Verification`
   - `Module B Drainage Collector`
   - `QA/QC Auditing & Multi-Format Technical Reporting`
   - `UI Session State, Configuration Builders & Readiness Gates`
   - `UI Visualization, Interactive Maps & Studio Tabs`
   - `CLI Entry Points, Launchers & Utilities`
   - `Automated Verification & Test Suites`
2. **Software Architecture Layer** (Secondary Tag):
   - `Core Engine` — Pure headless hydraulic, hydrological, topological, or sizing computation
   - `External Adapter / I/O` — DLL bindings, GIS/DEM/OSM readers, file parsers, report writers, `.inp`/`.rpt` I/O
   - `Orchestrator / CLI` — End-to-end pipeline drivers, interactive CLI wizard, utility CLIs
   - `UI Presentation` — Streamlit widgets, session state sync, Plotly/Altair figures, workspace tabs
   - `Test` — Automated `pytest` verification suites
   - `Runtime Asset` — Solver DLLs, C headers, YAML templates, JSON standards, requirement pins, launchers

---

## 2. Top-Level Workspace Map

The workspace at `C:\Users\javad\Desktop\Messina Materials\Sustainable_Water_System` contains both active codebases (`WDS_Package_v2/`, `WDS_UI/`) alongside engineering reference projects, bundled solver C source trees, lecture presentations, caches, and simulation outputs:

| Path | Category | Files | Size (MB) | Purpose & Retention / Git Guidance |
| :--- | :--- | ---: | ---: | :--- |
| `WDS_Package_v2/` | **Active Core Engine** | 34 | 2.08 | Location-agnostic headless engineering engine (Module A Pressurized WDS, Module B `drainage/`, solver bindings & `bin/` DLLs, tests). **Track in Git; keep 100% free of Streamlit imports and `__pycache__/`.** |
| `WDS_UI/` *(source + config + tests)* | **Active UI Studio** | 10 | 0.78 | Streamlit graphical studio (`app.py`, `data_acquisition.py`, `clip_dem_cli.py`, `custom_standards.json`, `.streamlit/config.toml`, `requirements_*.txt`, `Launch_WDS_Studio.bat`, `tests/`). **Track in Git.** |
| `WDS_UI/.venv/` | Local Virtualenv | 22,972 | 849.77 | Isolated Python runtime (`WDS_UI\.venv\Scripts\python.exe`). **Ignored in `.gitignore`; never modify or commit.** |
| `WDS_UI/workspace_runs/` | Runtime Outputs | 687 | 260.69 | Ephemeral simulation run folders and `_uploads/session_*` directories (incl. 80 MB GeoTIFF copies). **Ignored in `.gitignore`; prune periodically.** |
| `WDS_UI/.osm_cache/` | Spatial Cache | 2 | 207.07 | Cached Overpass JSON (`altofonte_*.json`) and Geofabrik extract (`geofabrik/isole-latest.osm.pbf`, ~207 MB). **Ignored in `.gitignore`.** |
| `WDS_UI/.streamlit/` | UI Config | 1 | <0.01 | `config.toml` Streamlit server/theme settings. **Track in Git.** |
| `WDS_UI/tests/` | UI Tests | 1 | 0.11 | `test_ui_and_acquisition.py` integration & spatial acquisition tests. **Track in Git.** |
| `external_sources/` | Third-Party Solver Trees | 634 | 291.84 | Upstream `EPANET/EPANET2.2-2.2.0` and `EPA SWMM/swmm524_*` C source trees read at runtime for C-header provenance—**plus** a stray `270 MB` `VSCodeUserSetup-x64-1.149.0.exe` installer inside `external_sources/EPA SWMM/`. Remove/exclude installer before VCS init. |
| `Project files/` | Engineering Reference Data | 43 | 100.57 | Altofonte case-study `.inp`/`.rpt` models (`Exe1/`, `Exe2/`, `Exe3/`, `LOC_Altofonte/`), GeoTIFF DEM (`w42085_s10/`), technical `.docx`/`.pdf`/`.md` reports, and `All.02_Caratt_fabb.pdf`. Keep separate from code; consider Git LFS or archive outside code repo. |
| `Presentations/` | Course / Reference Slides | 15 | 71.08 | Lecture PDFs (`Introduction.pdf`, `Lesson #1..#12.pdf`, `Exercise n.1..n.3.pdf`). Reference-only; exclude from code commits. |
| `.agents/` | Agent Skills | 1 | 0.01 | Workspace-local skill `water-network-designer/SKILL.md`. **Track in Git.** |
| `docs/` | Specifications & Audit | 1+ | 0.02+ | Phase 1 spec (`docs/specs/codebase-reorganization.md`) and audit deliverables (`docs/codebase_audit/`). **Track in Git.** |
| `.scratch/` | Workflow Working Files | 7+ | 0.01+ | Phase 1 ticket queue (`.scratch/codebase-reorganization/issues/`) and verification scripts. Ephemeral scratch area. |
| `GEMINI.md` | Agent Rule | 1 | <0.01 | Enforces `WDS_UI\.venv\Scripts\python.exe` and locked `requirements_locked.txt`. **Track in Git.** |
| `.gitignore` | VCS Ignore Rules | 1 | <0.01 | Already authored (ignores `__pycache__/`, `*.py[cod]`, `.venv/`, `.osm_cache/`, `workspace_runs/`), though **no `.git/` repository is initialized yet**. |
| `launch_wds_studio.bat` | Root Launcher | 1 | <0.01 | Root Streamlit launcher on port `8501` (`-B` flag). Duplicates `WDS_UI/Launch_WDS_Studio.bat`. |

---

## 3. Verified Aggregate Metrics

All counts below are computed statically from [code_catalog.csv](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/codebase_audit/code_catalog.csv) and match [02_FUNCTION_AND_UI_CATALOG.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/codebase_audit/02_FUNCTION_AND_UI_CATALOG.md):

- Python Modules: **20** (`30,294` total lines across `WDS_Package_v2/` and `WDS_UI/`)
- Classes: **6**
- Top-Level Functions: **290**
- Procedural UI Sections: **16** (`4,736` lines in `WDS_UI/app.py` L2542–L7277)
- Runtime Assets: **25**
- Total Cataloged Entries: **357** (`Core Engine`: **197**, `UI Studio`: **160**)

### Breakdown by Software Layer & Engineering Domain

| Software Layer | Count | | Engineering Domain Category | Count |
| :--- | ---: | :--- | :--- | ---: |
| `Core Engine` | 98 | | `Automated Verification & Test Suites` | 80 |
| `Test` | 80 | | `Spatial Acquisition, CRS/UTM & DEM Terrain` | 68 |
| `External Adapter / I/O` | 76 | | `UI Session State, Configuration Builders & Readiness Gates` | 39 |
| `UI Presentation` | 61 | | `Module B Drainage Collector` | 35 |
| `Runtime Asset` | 27 | | `Solver Backends, C-API Bindings & Dual-Engine Verification` | 30 |
| `Orchestrator / CLI` | 15 | | `UI Visualization, Interactive Maps & Studio Tabs` | 23 |
| | | | `CLI Entry Points, Launchers & Utilities` | 21 |
| | | | `QA/QC Auditing & Multi-Format Technical Reporting` | 20 |
| | | | `Hydraulic Sizing, Tank Geometry & Network Synthesis` | 15 |
| | | | `Elevation Zoning, Remediation & PRV Calibration` | 13 |
| | | | `Network Topology, N-1 Reliability & Isolation Valves` | 9 |
| | | | `Demographics, Demand Allocation & Diurnal Patterns` | 4 |

---

## 4. System Architecture & Dependency Graph

```mermaid
flowchart LR
    subgraph UI["WDS_UI (Streamlit Studio)"]
        APP["WDS_UI/app.py (7277L)"]
        ACQ["WDS_UI/data_acquisition.py (4944L)"]
        CLIP["WDS_UI/clip_dem_cli.py"]
        KMZ["export_altofonte_kmz (MISSING)"]
    end

    subgraph ENGINE["WDS_Package_v2 (Headless Core Engine)"]
        CLI["wds_engine.py (CLI)"]
        HYD["hydraulics_sizing.py (5516L)"]
        REM["network_remediator.py (1356L)"]
        SOL["solver_backends.py (1139L)"]
        QA["qa_qc_auditor.py"]
        REP["report_builder.py (1512L)"]
        subgraph MODB["drainage/ (Module B)"]
            DE["drainage_engine.py"]
            DH["drainage_hydrology.py"]
            DC["collector_network.py"]
            DS["swmm_drainage_runner.py"]
            DR["drainage_report.py"]
        end
    end

    subgraph BIN["Runtime Solver Binaries & Headers"]
        EPADLL["bin/EPANET/epanet22.dll + headers"]
        SWMMDLL["bin/EPA_SWMM/swmm5.dll + headers"]
        EXT["external_sources/ (EPANET 2.2 & SWMM 5.2 C trees)"]
    end

    APP --> ACQ
    APP --> CLI
    APP --> HYD
    APP --> REM
    APP --> SOL
    APP --> QA
    APP --> REP
    APP --> MODB
    APP -. "broken import L66" .-> KMZ
    CLIP --> ACQ
    ACQ --> HYD

    CLI --> HYD
    CLI --> REM
    CLI --> SOL
    CLI --> QA
    CLI --> REP

    HYD --> SOL
    HYD --> QA
    REM --> HYD
    REM --> SOL
    REM --> QA

    DC --> DH
    DC --> HYD
    DE --> DC
    DE --> DS
    DE --> DR
    DE --> REP

    SOL --> EPADLL
    SOL --> SWMMDLL
    SOL -. "provenance fallback" .-> EXT
    DS --> SWMMDLL
```

### Module-to-Module Import & Runtime Wiring Notes
1. **Runtime Path & Bytecode Isolation (`WDS_UI/app.py:41-54`):** `app.py` sets `sys.dont_write_bytecode = True` before inserting `WDS_Package_v2` onto `sys.path`, preventing `.pyc`/`__pycache__` creation inside the core engine when launched via Streamlit.
2. **Module A Internal Coupling:** `wds_engine.py` orchestrates `hydraulics_sizing`, `network_remediator`, `solver_backends`, `qa_qc_auditor`, and `report_builder`. However, `hydraulics_sizing.py` imports `solver_backends` and `qa_qc_auditor`, and `network_remediator.py` imports `hydraulics_sizing`, `solver_backends`, and `qa_qc_auditor`—creating cross-module coupling across monoliths.
3. **Module A → Module B Handoff:** `WDS_Package_v2/drainage/collector_network.py` imports `hydraulics_sizing` (for reach discretization) and reads Module A's `qa_qc_summary.json` in `load_wds_sanitary_bridge` (`L64–L114`). `drainage/drainage_engine.py` imports `report_builder` (`build_drainage_trunk_profile`, `plot_drainage_trunk_profile`).
4. **Source-Bound Solver Provenance Chain:** `solver_backends.py` resolves `WDS_Package_v2/bin/EPANET/` and `WDS_Package_v2/bin/EPA_SWMM/` first (with fallback to `external_sources/`), parses C headers (`epanet2*.h`, `types.h`, `errors.dat`, `swmm5.h`, `enums.h`, `error.h`, `consts.h`, `forcmain.c`), loads `epanet22.dll` and `swmm5.dll` via `ctypes`, and emits `solver_backends/epanet_c_api_stub.py`, `solver_backends/swmm_c_api_stub.py`, and `solver_backends/source_provenance.json`.

---

## 5. Side-by-Side Duplication Matrix

| Capability | Core Engine Location | UI Studio / Secondary Location | Duplication Nature & Consolidation Target |
| :--- | :--- | :--- | :--- |
| **WGS84 → UTM Projection** | `WDS_Package_v2/hydraulics_sizing.py:1170` (`wgs84_to_utm`) | `WDS_UI/data_acquisition.py:198` (`project_wgs84_to_epsg`) | Parallel `pyproj` coordinate projection helpers; consolidate into `WDS_Package_v2/spatial/crs.py`. |
| **Bilinear Grid Interpolation** | `WDS_Package_v2/hydraulics_sizing.py:2974` (`_bilinear_sample_grid`) | `WDS_UI/data_acquisition.py:1611` (`_bilinear_grid`) | Near-identical 2D raster bilinear interpolation; consolidate into `WDS_Package_v2/spatial/dem.py`. |
| **GeoTIFF DEM Sampling** | `WDS_Package_v2/hydraulics_sizing.py:3001,3195` (`_sample_geotiff_elevations`, `sample_dem_elevations`) | `WDS_UI/data_acquisition.py:1947,2213` (`_sample_geotiff_raw_with_crs`, `sample_dem_with_provenance`) | Overlapping `rasterio`/Pillow GeoTIFF sampling & fallback logic; consolidate into `WDS_Package_v2/spatial/dem.py`. |
| **Network Discretization Bridge** | `WDS_Package_v2/hydraulics_sizing.py:580` (`discretize_and_simplify_network`) | `WDS_UI/data_acquisition.py:2958,2967` (`_import_core_discretizer`, `discretize_and_simplify_network`) | UI module dynamically imports and re-wraps core discretizer; eliminate wrapper once `WDS_Package_v2/spatial/discretization.py` is extracted. |
| **Finite Number Guard** | `WDS_Package_v2/hydraulics_sizing.py:1226` (`_is_finite_number`) | `WDS_Package_v2/drainage/drainage_hydrology.py:32` (`_is_finite_number`) & `WDS_UI/data_acquisition.py:107` (`_is_finite`) | Three identical finite-float predicates; share one helper in `WDS_Package_v2/hydraulics/validation.py`. |
| **Natural Node Sorting** | `WDS_UI/data_acquisition.py:574` (`_natural_node_sort_key`) | `WDS_UI/app.py:339` (`_natural_node_sort_key`) | Exact duplicate natural-sort key helper across UI modules; share in `WDS_Package_v2/spatial/gis_io.py`. |
| **Solver Source Locator** | `WDS_Package_v2/solver_backends.py:70` (`locate_external_sources`) | `WDS_Package_v2/drainage/swmm_drainage_runner.py:23` (`locate_external_sources`) | Parallel `bin/` + `external_sources/` discovery helpers; consolidate in `WDS_Package_v2/solvers/provenance.py`. |
| **Test GeoTIFF Fixture Writer** | `WDS_Package_v2/tests/test_section1a_generalization.py:381` (`_write_test_geotiff`) | `WDS_UI/tests/test_ui_and_acquisition.py:35` (`_write_test_geotiff`) | Identical synthetic GeoTIFF test fixture generator in both test suites. |

---

## 6. Code Health & Structural Anomaly Audit

| Severity | Anomaly / Finding | Grounded On-Disk Evidence | Impact & Recommended Phase 2 Action |
| :--- | :--- | :--- | :--- |
| **CRITICAL** | **Missing `export_altofonte_kmz` Module** | Imported unconditionally at `WDS_UI/app.py:66` (`import export_altofonte_kmz`), called at `L81` (`_cached_build_run_kmz`) & `L7221` (Tab 6 Exports), and tested in `WDS_UI/tests/test_ui_and_acquisition.py:2332,2394`—yet no `export_altofonte_kmz.py` exists in the workspace. | `WDS_UI/app.py` raises `ModuleNotFoundError` at import time unless resolved. Restore `WDS_UI/services/kmz_export.py` (with compatibility alias if needed) or make import optional/guarded in `app.py`. |
| **HIGH** | **Module vs. Directory Naming Collision (`solver_backends`)** | `WDS_Package_v2/solver_backends.py` (`1,139` lines) shares its exact name with directory `WDS_Package_v2/solver_backends/` (`epanet_c_api_stub.py`, `swmm_c_api_stub.py`, `source_provenance.json`). | Works today only because `solver_backends/` has no `__init__.py`; adding `__init__.py` or packaging tools would silently shadow `solver_backends.py`. Relocate stubs into `WDS_Package_v2/solvers/stubs/`. |
| **HIGH** | **Extreme Monolith Concentration** | `WDS_UI/app.py` (`7,277` lines, incl. `4,736` procedural UI lines), `WDS_Package_v2/hydraulics_sizing.py` (`5,516` lines, `49` funcs), `WDS_UI/data_acquisition.py` (`4,944` lines, `57` funcs), `report_builder.py` (`1,512` lines), `network_remediator.py` (`1,356` lines). | High merge-conflict and cognitive load; violates headless separation (`55` non-UI functions live inside `WDS_UI/data_acquisition.py`). Split behind thin compatibility facades. |
| **MEDIUM** | **Duplicate Studio Launchers** | Workspace-root `launch_wds_studio.bat` (`27` lines) and `WDS_UI/Launch_WDS_Studio.bat` (`29` lines) duplicate port-8501 process cleanup and `streamlit run -B` startup. | Confusing dual entry points; keep `launch_wds_studio.bat` at root and deprecate/forward `WDS_UI/Launch_WDS_Studio.bat`. |
| **LOW** | **Dead / Unreferenced Top-Level Symbol** | Static AST load-reference scan across all 20 `.py` files shows `_all_node_ids` (`WDS_Package_v2/network_remediator.py:44-49`) has **0 callers** anywhere in `WDS_Package_v2/` or `WDS_UI/`. | Safe candidate for removal (or deprecation) during `network_remediator.py` decomposition. |
| **MEDIUM** | **Runtime Clutter & Missing Git Repo** | `WDS_UI/workspace_runs/` holds `687` files (`260.69 MB`), `WDS_UI/.osm_cache/` holds `207.07 MB` (mostly `geofabrik/isole-latest.osm.pbf`), `external_sources/EPA SWMM/` contains a `270 MB` installer `VSCodeUserSetup-x64-1.149.0.exe`, and `.git/` is not initialized despite `.gitignore` existing at root. | Prune installer & old runs, keep `.gitignore` active, and initialize Git as **Gate 0** before any Phase 2 file moves. |

