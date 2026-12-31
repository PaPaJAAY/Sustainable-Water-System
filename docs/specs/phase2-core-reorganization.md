# Spec: Phase 2 Core Engine & WDS Studio Modular Reorganization

> **Status:** Local technical specification (`ready-for-agent` equivalent; external issue tracker skipped by user request)  
> **Scope:** 100% location-agnostic modular reorganization of the Core Engineering Engine (`WDS_Package_v2/`) and WDS Studio (`WDS_UI/`) — zero Altofonte or city-specific simulations executed.

---

## Problem Statement

The Phase 1 static codebase audit (`docs/codebase_audit/`) identified severe structural debt, boundary violations, and active runtime defects across the 20 Python modules (`30,294` lines) that power Module A (Pressurized WDS), Module B (Drainage Collector), and WDS Studio:

1. **Extreme Monolith Concentration:** Engineering and UI logic is concentrated in five oversized modules—the Streamlit studio entry script (`7,277` lines, including `4,736` lines of procedural top-level UI code), core hydraulics sizing (`5,516` lines, `49` functions), UI spatial data acquisition (`4,944` lines, `57` functions), report builder (`1,512` lines), and network remediator (`1,356` lines).
2. **Blurred Headless Core Isolation:** `55` of `57` functions inside the UI spatial data acquisition module have zero Streamlit dependencies—implementing CRS/UTM projection, Overpass/Geofabrik OSM extraction, windowed GeoTIFF DEM clipping/sampling, population allocation, network discretization wrappers, structured CSV/XLSX/JSON/YAML parsing, and regulatory standards management—while overlapping core hydraulics sizing functions (`wgs84_to_utm` vs. `project_wgs84_to_epsg`, GeoTIFF DEM sampling, bilinear grid interpolation, and discretization).
3. **Critical Broken Import & Missing KMZ Exporter:** Both the Streamlit studio and two UI integration tests unconditionally import a missing city-named Google Earth KMZ exporter (`export_altofonte_kmz`), breaking studio startup and KMZ export tests.
4. **Naming Collision & Structural Clutter:** The solver backends Python module shares its exact stem with the auto-generated C-API stubs directory (`solver_backends`), creating fragile Python module shadowing risk; an unused helper (`_all_node_ids`) remains in network remediation; and duplicate Windows batch launchers exist at both the workspace root and UI directory.
5. **Missing Rollback Checkpoint:** No `.git` repository exists yet in the workspace (`git.exe` is also absent from host `PATH`), leaving multi-file refactoring unprotected without an explicit Gate 0 safety checkpoint.

---

## Solution

Execute a gated, 100% location-agnostic **Phase 2 modular reorganization** across the core engineering engine and the Streamlit graphical studio:

1. **Gate 0 Rollback Safety Checkpoint:** Initialize a local `.git` repository with verified ignore rules and a baseline commit (with a verified timestamped archive snapshot fallback if `git` is not yet installed on the host) before touching any code.
2. **Resolve All Phase 1 Audit Anomalies:**
   - Implement a clean, 100% location-agnostic Google Earth KMZ exporter inside the core engine (with a thin `export_altofonte_kmz` compatibility shim for existing callers/tests) and wire Tab 6 KMZ downloads and unified bundle exports cleanly.
   - Eliminate the `solver_backends` module-versus-directory collision by splitting solver backends into a clean solvers subpackage and relocating auto-generated C-API stubs and provenance metadata inside it.
   - Remove the dead `_all_node_ids` helper, share finite-number and solver-locator helpers across Module A and Module B, and standardize on the single canonical root Windows launcher.
3. **Consolidate Non-UI Spatial, GIS, DEM, CRS, OSM & Parser Logic:** Move all `55` non-UI spatial/parser/standards functions from the UI acquisition module—and overlapping spatial functions from core hydraulics sizing—into a pure headless spatial subpackage inside the core engine with zero Streamlit or UI path coupling.
4. **Decompose Monoliths Behind Backwards-Compatible Facades:** Split remaining Module A monoliths (hydraulics, remediation, QA/QC, reporting) and the Streamlit studio monolith (`43` helper functions + `16` procedural UI sections) into focused domain/UI submodules while retaining thin re-export facades at all legacy module paths so existing CLI commands, tests, and external imports continue working without mass call-site breakage.
5. **Verify Strictly via Locked Interpreter & High-Level Seams:** Run all checks via `WDS_UI\.venv\Scripts\python.exe -B`, verify full `pytest` pass, verify live headless Streamlit `/_stcore/health`, and enforce zero stray `__pycache__` or `.pyc` files inside `WDS_Package_v2/`—with zero Altofonte or city-specific simulations run.

---

## User Stories

1. As a Lead Maintainer, I want a mandatory Gate 0 rollback safety checkpoint (local Git repository initialization and baseline commit when Git is available, or a verified snapshot archive fallback) before any source edits occur, so that any Phase 2 regression can be rolled back cleanly.
2. As a Lead Maintainer, I want existing ignore rules verified before creating the baseline checkpoint, so that virtual environments, bytecode caches, large PBF extracts, and ephemeral simulation run directories are never tracked in version control.
3. As a Water Systems Engineer, I want a 100% location-agnostic Google Earth KMZ exporter inside the core engine, so that any projected metric UTM municipality run can export layered KMZ networks without city-specific code.
4. As a Water Systems Engineer, I want the location-agnostic KMZ exporter to dynamically support both single-tank municipal networks and two-tank spring-adduction-head-tank networks along with PRVs, pressure zones, critical facilities, and Module B drainage collectors, so that every Mode 1–3 output renders accurately in Google Earth.
5. As a UI Developer, I want Tab 6 KMZ download and unified deliverable ZIP bundling wired cleanly to the new location-agnostic KMZ exporter, so that studio startup and Tab 6 downloads never fail with missing-module errors.
6. As a QA/Audit Reviewer, I want a thin backwards-compatible legacy KMZ shim delegating to the location-agnostic exporter, so that existing integration tests verifying archived KMZ outputs pass without modification or re-running historical simulations.
7. As a Software Architect, I want the solver backends module-versus-directory naming collision eliminated by moving generated C-API stubs and provenance metadata into a dedicated subpackage directory, so that Python module resolution is deterministic and safe for packaging tools.
8. As a Software Architect, I want the solver source discovery helper shared between Module A solver backends and Module B drainage SWMM runner, so that EPANET 2.2 and EPA SWMM 5.2 binary/header discovery has a single source of truth.
9. As a Lead Maintainer, I want the unused `_all_node_ids` helper removed from network remediation, so that dead code is not carried forward into modularized submodules.
10. As a Lead Maintainer, I want the duplicate Windows studio launcher in the UI subfolder deprecated or consolidated onto the single canonical root launcher, so that engineers have one unambiguous entry point running with bytecode suppression.
11. As a Water Systems Engineer, I want all 55 non-UI spatial, GIS, CRS/UTM, Overpass/Geofabrik OSM, GeoTIFF DEM, discretization, structured file-parsing, and regulatory-standards functions consolidated into the headless core engine, so that CLI workflows and the UI studio share one identical spatial pipeline.
12. As a Software Architect, I want duplicated WGS84-to-UTM projection, bilinear grid interpolation, GeoTIFF DEM sampling, and network discretization wrappers merged into single canonical core spatial implementations, so that spatial behavior cannot drift between CLI and UI runs.
13. As a Software Architect, I want the consolidated core spatial modules to parameterize cache and regulatory-standards file paths with zero Streamlit imports, so that the headless core engine remains 100% decoupled from the UI directory and GUI libraries.
14. As a UI Developer, I want UI-specific map-click coordinate picking and Tab 1 editable critical-facilities DataFrame reconciliation kept inside the UI studio, so that presentation-layer state logic stays cleanly separated from core GIS computation.
15. As a Hydraulic Modeler, I want the hydraulics sizing monolith split into focused submodules for demographics, input/catalog validation, pipe/tank sizing, and N-1 reliability/isolation valves, so that each engineering concern is easy to read, test, and maintain.
16. As a Hydraulic Modeler, I want the shared finite-number guard unified across Module A sizing, Module B hydrology, and spatial validation, so that numeric sanity checks behave identically everywhere.
17. As a Hydraulic Modeler, I want the network remediator monolith split into topology validation/bypass audit, data-driven elevation zoning, and closed-loop PRV calibration submodules, so that graph checks and calibration logic are cleanly decoupled.
18. As a QA/Audit Reviewer, I want QA/QC auditing and report generation split into focused submodules for `.rpt` compliance auditing, longitudinal HGL/trunk profiles, 300 DPI Matplotlib figures, Excel workbooks, and Word/Markdown reports, so that report formatting changes never risk altering hydraulic calculations.
19. As a UI Developer, I want the 43 helper functions in the Streamlit studio entry script extracted into dedicated subpackages for session state, YAML sync, config builders, readiness evaluation, tank siting helpers, offline Plotly visualizations, and workspace/DEM-cache/KMZ services, so that UI business logic is cleanly modularized.
20. As a UI Developer, I want the 16 procedural top-level UI sections (sidebar and Tabs 1 through 6) extracted into modular render functions, so that the main Streamlit entry script becomes a clean, readable composition shell.
21. As a Hydraulic Modeler, I want thin backwards-compatible re-export facades retained at every legacy core engine and UI module path, so that existing CLI commands, YAML workflows, tests, and external automation scripts keep working unchanged.
22. As a Software Architect, I want circular cross-module imports inside the core engine minimized through clean subpackage boundaries (spatial -> hydraulics/remediation/solvers -> reporting -> CLI orchestrators), so that modules can be imported independently without fragile lazy-import workarounds.
23. As a Lead Maintainer, I want every Phase 2 stage executed and verified strictly through the isolated UI virtual environment interpreter with bytecode writing disabled, so that locked dependencies remain untouched and zero stray bytecode caches ever appear inside the core engine folder.
24. As a QA/Audit Reviewer, I want backwards-compatible facade parity verified across all legacy module imports alongside a strict headless core import check confirming zero Streamlit dependencies inside the core engine, so that architectural boundaries are enforced automatically.
25. As a QA/Audit Reviewer, I want a location-agnostic KMZ exporter test on a synthetic projected-UTM run directory plus the full existing `pytest` suites passing after reorganization, so that both old and new contracts are proven green without executing any city-specific simulation.
26. As a UI Developer, I want a live headless Streamlit boot and `/_stcore/health` HTTP verification check after UI modularization, so that the running WDS Studio web server is proven healthy end-to-end.

---

## Implementation Decisions

1. **Gate 0 Safety Checkpoint Contract:**
   - Before any file move, split, or edit occurs, establish a verified rollback baseline at the workspace root.
   - When `git` is available on the host, initialize a local Git repository, verify existing ignore rules exclude virtual environments, bytecode caches, cached OSM extracts, and ephemeral simulation run outputs, and create a clean baseline commit.
   - Because `git` is not currently installed on the host `PATH`, Gate 0 explicitly permits creating a verified timestamped backup archive excluding ignored runtime folders as an immediate pre-refactor checkpoint if `git` has not yet been installed, followed by Git initialization once available.

2. **Strict Sibling Architecture & Headless Core Invariant:**
   - Preserve the core engineering engine and the Streamlit graphical studio as two distinct sibling top-level areas.
   - Enforce a strict headless invariant inside the core engine: zero imports from Streamlit, Plotly, or UI studio modules anywhere in the core engine.
   - Parameterize cache directories and regulatory-standards file paths in consolidated core spatial modules so the core engine never hardcodes UI-specific directories.

3. **Location-Agnostic KMZ Exporter & Compatibility Shim Contract:**
   - Implement a clean, location-agnostic Google Earth KMZ exporter inside the core engine exposing two public entry points: an in-memory builder returning `(kmz_bytes, filename, summary)` for UI caching and ZIP bundling, and an archive writer returning `(saved_path, summary)` for CLI and test callers.
   - Derive CRS, municipality slug/name, center coordinates, sources, single-tank or two-tank (spring tank, adduction pipeline, head tank) topologies, PRVs, pressure zones, junctions, distribution pipes, critical facilities, and Module B drainage reaches dynamically from any completed run directory.
   - Provide a thin legacy compatibility shim module delegating to the core location-agnostic KMZ exporter so historical callers and existing UI archive tests continue working cleanly without re-running any city-specific simulation.
   - Wire Tab 6 KMZ download and unified ZIP bundle generation in the UI studio directly to the new exporter with clean error handling.

4. **Solver Backends Collision Resolution & Modularization:**
   - Eliminate the module-versus-directory collision by splitting the solver backends module into a clean solvers subpackage containing four focused modules: provenance & C-header parsing, EPANET `.inp` I/O, EPANET ctypes backend, and EPA SWMM dynamic-wave backend.
   - Relocate auto-generated EPANET and SWMM C-API reference stubs and provenance JSON metadata into a dedicated stubs subfolder inside the solvers subpackage, updating stub-writer output paths and removing the legacy colliding stub directory.
   - Share the solver binary/header discovery helper with Module B's SWMM drainage runner, and retain a thin top-level solver backends compatibility facade.

5. **Non-UI Spatial Consolidation & Deduplication:**
   - Create a dedicated spatial subpackage inside the core engine with seven focused modules: CRS/UTM transforms, GeoTIFF DEM clipping/sampling & uncertainty, vector GIS I/O & point-in-polygon helpers, Overpass/Geofabrik OSM acquisition & benchmark-town loading, topological polyline/graph discretization, structured file parsers (diurnal curves, design criteria, IDF tables, catchments, critical facilities), and regulatory standards CRUD & citation provenance.
   - Migrate all `55` non-UI functions from the UI data acquisition module into this spatial subpackage (and demographics spatial allocation into core hydraulics demographics), merging duplicated projection, bilinear grid interpolation, GeoTIFF sampling, and discretization wrappers into single canonical implementations.
   - Keep UI-only map-click resolution and Tab 1 editable critical-facilities table reconciliation inside the UI studio, and convert the legacy UI data acquisition module into a thin re-export facade.

6. **Core Engine Module A Decomposition & Cleanup:**
   - Split core hydraulics sizing into four focused modules inside a hydraulics subpackage: demographics, input/catalog/finite-number validation, pipe/tank/adduction/GIS sizing, and N-1 reliability & isolation valve planning (moving run benchmark delta helpers to reporting QA/QC).
   - Split network remediation into a remediation subpackage covering directed topology & bypass auditing, data-driven elevation zoning & scenario construction, and closed-loop PRV calibration; remove the unused `_all_node_ids` helper.
   - Split QA/QC auditing and report generation into a reporting subpackage covering `.rpt` compliance auditing & benchmark metrics, longitudinal HGL/trunk profiles, 300 DPI Matplotlib figures, multi-sheet Excel workbooks, and Word/Markdown technical reports.
   - Share the canonical finite-number guard across Module A validation and Module B drainage hydrology.

7. **Streamlit Studio Decomposition:**
   - Extract helper functions from the monolithic studio entry script into three focused UI subpackages:
     - State & Configuration (`session_state`, `yaml_sync`, `config_builders`, `readiness`, `tank_siting_helpers`)
     - Visualization (`terrain_map`, `profiles`, `map_picker` including `resolve_map_click_pick`)
     - UI Services (`workspace_io`, `dem_cache`, `kmz_export`)
   - Extract the `16` procedural UI sections into modular render functions under a dedicated tabs subpackage (sidebar + Tabs 1 through 6), shrinking the main studio entry script to a thin composition shell that retains bytecode suppression and path setup.

8. **Backwards-Compatibility Facade Strategy:**
   - Retain thin re-export facades with explicit `__all__` exports at every legacy top-level module path in both the core engine and the UI studio (covering hydraulics sizing, network remediation, solver backends, QA/QC auditor, report builder, and UI data acquisition, plus the legacy KMZ shim) so existing CLI invocations, tests, and external imports work seamlessly across all stages.

9. **Launcher Consolidation & Runtime Hygiene:**
   - Standardize on the single canonical root Windows launcher (running the isolated virtual environment interpreter with `-B` on port `8501`), and retire or replace the duplicate UI-local launcher with a thin delegating forwarder.
   - Strictly preserve locked package pins and zero stray bytecode caches in the core engine across every execution step.

---

## Testing Decisions

### Core Testing Principle
Verify **external observable behavior and module/facade contracts**, never private internal implementation details of split helper functions.

### Approved High-Level Verification Seams

1. **Primary Seam — Unified `pytest` Suite + Contract Extensions (`WDS_UI\.venv\Scripts\python.exe -B -m pytest`):**
   - Run the existing Module A generalization suite (`WDS_Package_v2/tests/test_section1a_generalization.py`), Module B drainage suite (`WDS_Package_v2/tests/test_drainage_engine.py`), and UI/acquisition suite (`WDS_UI/tests/test_ui_and_acquisition.py`, including Streamlit `AppTest` end-to-end checks) incrementally at each stage and in full at completion.
   - Extend verification minimally at the same high-level seam:
     - **Facade Parity:** Assert every historical public/test-imported symbol resolves cleanly from its legacy facade module and matches the canonical submodule object.
     - **Headless Core Isolation:** Assert all core engine subpackages import cleanly in a fresh Python process with zero `streamlit`/`plotly` dependencies and zero `solver_backends` directory collision.
     - **Location-Agnostic KMZ Export:** Test the new core KMZ exporter directly against a synthetic projected-UTM run fixture (covering generic municipality naming, coordinates, KML folders, and archive structure) in addition to existing archive/Tab 6 `AppTest` checks—without running any new Altofonte or city-specific simulation.

2. **Secondary Seam — Live Headless Streamlit Health & Workspace Hygiene Gate:**
   - Start `WDS_UI/app.py` via `WDS_UI\.venv\Scripts\python.exe -B -m streamlit run`, probe `/_stcore/health` in the same command to confirm HTTP `200 ok` with zero startup exceptions, and stop cleanly.
   - Assert workspace hygiene invariants after the final test run: zero `__pycache__` directories or `.pyc` files inside `WDS_Package_v2/`, zero modifications to `WDS_UI\requirements_locked.txt`, removal of the colliding legacy stub directory and `_all_node_ids`, and single canonical root launcher behavior.

### Prior Art in the Codebase
- `WDS_Package_v2/tests/test_section1a_generalization.py` (1,848 lines, 37 tests)
- `WDS_Package_v2/tests/test_drainage_engine.py` (437 lines, 9 tests)
- `WDS_UI/tests/test_ui_and_acquisition.py` (2,429 lines, 30 tests using `pytest` + `streamlit.testing.v1.AppTest`)

---

## Out of Scope

- **Executing any Altofonte or city-specific hydraulic/drainage simulation** or modifying historical run directories under `WDS_UI/workspace_runs/`.
- **Modifying global Python** or upgrading/modifying pinned dependencies in `WDS_UI\requirements_locked.txt`.
- **Altering hydraulic or hydrological engineering equations**, EPANET 2.2 / EPA SWMM 5.2 solver physics, PRV calibration logic, or UI functional design beyond modular reorganization and anomaly fixes.
- **Deleting user reference materials** (`Project files/`, `Presentations/`, `external_sources/` C source trees). *(Note: removing the stray 270 MB installer in `external_sources/EPA SWMM/` is flagged from Phase 1 and remains optional unless explicitly requested.)*
- **Publishing specs or tickets to an external issue tracker.**

---

## Further Notes

- **Locked Interpreter & Purity Constraint (`GEMINI.md`):** Every Python invocation (verification, `pytest`, CLI checks, Streamlit launch) must use `WDS_UI\.venv\Scripts\python.exe -B`, leaving global Python and `WDS_UI\requirements_locked.txt` untouched and keeping `WDS_Package_v2/` 100% free of `__pycache__` or `.pyc` artifacts.
- **Host Git Status:** Static probing confirmed `git.exe` is not currently installed on host `PATH` and no Python Git library exists in `WDS_UI\.venv`; Gate 0 handles both native `git init` + commit (when Git is available/installed) and a verified timestamped ZIP snapshot fallback so Phase 2 remains safely rollback-protected either way.
- **Archived KMZ Test Data Note:** The two existing KMZ integration tests in `WDS_UI/tests/test_ui_and_acquisition.py` inspect already-saved outputs in `WDS_UI/workspace_runs/` statically without executing any simulation.
