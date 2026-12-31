# Spec: Unified Water Cycle Runner, Run Archive & Reservoir Siting / Drainage Sync

> **Status:** Local technical specification (`ready-for-agent` equivalent; saved locally because no external issue tracker is configured)  
> **Scope:** Consolidate **Candidate #3 (`WaterCycleRunner` & `RunArchive`)** and **Candidate #7 (Unified Reservoir Siting, Tank Mass Balance & WDS→Drainage Sync)** into the headless core package (`WDS_Package_v2/`) while thinning the Studio UI layer (`WDS_UI/`), preserving all existing Streamlit widget keys, keeping `WDS_Package_v2/` 100% headless with zero new dependencies, maintaining all `98+` passing tests via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`, and preserving zero stray `__pycache__`/`.pyc` artifacts inside `WDS_Package_v2/`.

---

## Problem Statement

While **Project Configuration**, **Readiness Evaluation**, and solver reliability have already been hardened inside the headless core engine, execution orchestration, run-archive loading, reservoir siting, tank mass-balance previews, and WDS-to-drainage synchronization remain duplicated or locked inside the Studio UI layer:

1. **UI-Locked Mode 1/2/3 Execution & Duplicated Compliance Verdicts:** Executing Mode 1 (Full Integrated Cycle A → B), Mode 2 (Pressurized WDS Only), and Mode 3 (Drainage Collector Only)—freezing resolved configurations, invoking Module A and Module B pipelines, passing verified `Q_avg` across the sanitary return-flow bridge, evaluating pass/fail compliance gates, and persisting the master run summary—currently lives inline inside the UI execution tab. Headless CLI workflows cannot execute unified Mode 1/2/3 studies, and the 8-clause Module A and 4-clause Module B compliance predicates are duplicated between the execution tab and the results scorecard tab.
2. **Fragmented Run Archive Discovery & 7-vs-8 Tuple Unpacking Bug:** Discovering completed runs, loading master/Module A/Module B artifacts, and packaging deliverable bundles (reports, EPANET/SWMM models, 300 DPI figures, Google Earth `.kmz`, and unified `.zip` archives) are split across workspace I/O, the results tab, and the core KMZ exporter. The results artifact loader declares a 7-element tuple return annotation while returning 8 values—exposing a fragile positional contract instead of a typed archive record.
3. **Shallow UI KMZ Wrapper:** A 16-line UI service module exists solely to wrap the canonical core KMZ generator in a Streamlit cache decorator, creating unnecessary indirection around run-archive export.
4. **Divergent Reservoir Siting Windows & Unclamped Boundary Heads:** The GIS intake terrain map evaluates the 6-step reservoir siting window without propagating DEM vertical uncertainty (`sigma_DEM`), data provenance, or the configured tank site, causing the GIS map preview to display a wider, un-buffered feasibility window that disagrees with the Tank Setup screen. Optimal high-ground candidate selection and steady boundary-head clamping (`[H_min, H_max]` inside `[z_min + h_min, z_min + h_max]`) are also stranded in UI helpers rather than exposed from the headless core engine.
5. **Inline UI Tank Mass Balance & WDS-to-Drainage Sync Math:** The Tank Setup screen re-implements 60 lines of diurnal balancing curve, firefighting/emergency reserve volume, usable-depth swing, and feasible initial-level window math inline (omitting the multi-source tank-outflow rule used in core sizing), while the Drainage Setup screen embeds 50 lines of junction-to-manhole elevation sorting, catchment area heuristics, demand-proportional population apportionment, and collector DAG reach construction directly inside a button handler—making both untestable without Streamlit and unavailable to CLI workflows.

---

## Solution

Move unified Mode 1/2/3 orchestration, compliance verdicts, run-archive discovery/loading, deliverables packaging, reservoir siting + boundary-head clamping, tank storage mass balance, and WDS-to-drainage collector synchronization into cohesive headless core interfaces inside `WDS_Package_v2/`, and thin the Studio tabs and workspace services down to pure presentation and state wiring:

1. **Headless `WaterCycleRunner` & Single Authoritative Compliance Verdict:** Introduce a headless core water-cycle orchestrator accepting a **Project Configuration** (or raw mappings), execution mode (Mode 1/2/3), output directory, optional pre-built **Baseline Network** bundle, optional baseline comparison snapshot, data provenance, and an optional progress callback. It runs Module A and/or Module B, bridges verified `Q_avg` into Module B when active, evaluates one authoritative compliance verdict (`evaluate_module_a_compliance`, `evaluate_module_b_compliance`, and master scorecard rows), persists `master_summary.json`, and returns a structured run result shared identically by CLI scripts and the UI execution tab.
2. **Typed `RunArchive` & Canonical KMZ / Deliverables Packaging:** Introduce a headless `RunArchive` discovery and artifact-loading interface in the core engine that lists completed runs, resolves single-module or integrated run layouts into a single frozen dataclass (eliminating the 7-vs-8 tuple mismatch), computes the master compliance scorecard from the same authoritative predicates used during execution, and builds both Google Earth `.kmz` and complete deliverables `.zip` archives directly from the canonical core generator. Remove the shallow UI KMZ service module while keeping thin Streamlit caching and download button keys intact in the UI layer.
3. **Unified Headless Reservoir Siting & Tank Mass Balance Preview:** Expose a single headless reservoir siting advisor helper (accepting **Baseline Network** elevations/coordinates, candidate DEM points, **WDS Configuration** bounds/uncertainty inputs, data provenance, and preview fallback elevations) plus core optimal candidate selection and steady boundary-head clamping so GIS intake and Tank Setup always produce identical `sigma_DEM`-buffered windows and valid head bounds. Extract a pure headless tank storage mass-balance function invoked by both full core sizing and the live Tank Setup preview so UI previews match EPANET EPS sizing identically (including multi-source outflow rules and feasible `h_0` windows).
4. **Headless WDS-to-Drainage Collector Sync Helper:** Extract the WDS junction-to-drainage manhole/outfall DAG builder (descending ground-elevation sorting, bounding-box catchment area sizing, demand-proportional population allocation, and Euclidean collector reach generation) into a pure headless core helper shared by CLI workflows and the Drainage Setup sync button.

---

## User Stories

1. As a Municipal Water Engineer, I want to execute Mode 1 (Full Cycle), Mode 2 (WDS Only), and Mode 3 (Drainage Only) studies from either headless Python or WDS Studio through one shared `WaterCycleRunner`, so that CLI runs and Studio runs produce identical folder layouts, frozen configs, and verification summaries.
2. As a Project Engineer running a workflow from the Studio Execution tab, I want `WaterCycleRunner` to stream stage-by-stage progress messages through a callback into the Streamlit status box, so that I retain live EPANET 2.2 and EPA SWMM 5.2 execution feedback without keeping orchestration logic inside the UI layer.
3. As a QA/Audit Reviewer, I want the execution pass/review verdict written to `master_summary.json`, the execution banner, and the Results Master Scorecard to evaluate the exact same authoritative Module A and Module B compliance functions, so that compliance status can never drift between run time and post-run inspection.
4. As an Engineering Reviewer reopening completed runs from the sidebar or Results tab, I want `RunArchive` discovery and loading to return a typed archive record supporting Mode 1 nested layouts and Mode 2/3 flat layouts cleanly, so that missing/optional artifacts never trigger tuple-unpacking errors.
5. As a Reviewer downloading deliverables from Results & Exports, I want the complete `.zip` bundle and Google Earth `.kmz` archive assembled directly by one canonical core packager (with no redundant UI KMZ wrapper module), so that exported archives are identical whether generated from the Studio or from automated pipelines.
6. As a Maintainer, I want all existing Tab 6 download widget keys (`dl_google_earth_kmz`, `dl_google_earth_kmz_disabled`, `dl_unified_zip`, `dl_a_*`, `dl_b_*`) preserved unchanged while removing the shallow UI KMZ service file, so that existing `AppTest` verification scenarios remain 100% green.
7. As a Hydraulic Modeler inspecting the Project & GIS terrain map, I want the map preview to compute the 6-step reservoir siting window using the same `sigma_DEM` vertical uncertainty, data provenance, and configured tank site check as Tank Setup, so that feasible candidate nodes on the map never contradict the siting advisor panel.
8. As a Water Systems Engineer using auto-selection or picking a candidate node from the 6-step siting advisor, I want the core engine to select the optimal high-ground tank site (window-midpoint optimum in single-zone terrain or perimeter high point in steep terrain) and clamp steady Peak/Min boundary heads `[H_min, H_max]` inside `[z_min + h_min, z_min + h_max]` deterministically, so that tank head bounds never violate physical depth constraints on site updates.
9. As a Water Systems Engineer configuring tank depth, firefighting reserves, and emergency reserves, I want the live usable-depth tank preview to call the exact same core mass-balance function as `compute_engineering_sizing`, so that balancing volume `V_bal`, total active volume `V_tot`, 24-hour EPS level swing, rectangular/circular dimensions, and feasible `h_0` warning bounds match simulation results identically.
10. As a Water Systems Engineer modeling multi-source networks, I want the live Tank Setup preview to respect the core multi-source balancing outflow rule when multiple reservoirs/tanks exist, so that live preview metrics do not falsely flag EPS swing overflow on multi-source studies.
11. As a Drainage Engineer working in Mode 1 (Full Cycle), I want clicking the WDS-to-drainage sync button to invoke a deterministic headless core DAG-sync helper that sorts WDS junctions from highest to lowest elevation, designates the lowest junction as the outfall, apportions total population proportionally to nodal demand, and generates connected collector reaches, so that Module B topologies are reproducible outside Streamlit.
12. As a CLI Developer, I want to invoke WDS-to-drainage collector synchronization, reservoir siting evaluation, and `RunArchive` inspection directly from headless Python without importing Streamlit or Plotly, so that scripted engineering pipelines enjoy the same capabilities as WDS Studio.
13. As a Developer maintaining workspace I/O services, I want completed-run listing to delegate to the core `RunArchive` discovery function rather than duplicating summary-file probing logic in the UI layer, so that new run artifact conventions only need to be updated in one place.
14. As a Legacy Integration Maintainer, I want the root KMZ compatibility shim (`export_altofonte_kmz`) to continue delegating cleanly to the canonical core KMZ exporter, so that historical callers and tests keep working uninterrupted.
15. As a QA/Audit Reviewer, I want fast, deterministic in-process unit tests covering `WaterCycleRunner` (Modes 1–3), compliance verdict parity, `RunArchive` discovery/loading/ZIP/KMZ packaging, unified `sigma_DEM` siting + head clamping, tank mass-balance preview parity, and WDS-to-drainage sync without booting Streamlit, so that regressions fail fast in milliseconds.
16. As a Lead Maintainer, I want `WDS_Package_v2/` to stay 100% free of `streamlit`, `plotly`, and `WDS_UI` imports, zero new third-party dependencies added to `WDS_UI/requirements_locked.txt`, and zero stray `__pycache__`/`.pyc` artifacts inside `WDS_Package_v2/`, so that core engine isolation and locked environment reproducibility remain intact.
17. As a QA/Audit Reviewer, I want all `98+` existing core engine and UI `AppTest` integration scenarios plus the new interface tests to pass via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`, confirming zero regressions across the entire workspace.

---

## Implementation Decisions

1. **Headless `WaterCycleRunner` & Authoritative Compliance Predicates:**
   - Create a cohesive headless orchestration module inside the core engine that exposes a single `run_water_cycle` entry point (and typed request/result records) handling Mode 1 (Full Integrated Cycle A → B), Mode 2 (Pressurized WDS Only), and Mode 3 (Drainage Collector Only).
   - Accept either typed **Project Configuration** (`WdsConfiguration` / `DrainageConfiguration`) or raw dictionaries, output directory, optional pre-built **Baseline Network** bundle (to avoid redundant GIS re-synthesis), baseline comparison snapshot, data provenance mapping, auto-calibration/auto-upsize flags, and an optional progress callback invoked at each execution stage.
   - Preserve the exact on-disk output layout (`Module_A_WDS/` and `Module_B_Drainage/` subdirectories in Mode 1; flat output directory in Modes 2–3), freeze executed `project_config.yaml` and `drainage_config.yaml` files alongside outputs, wire the Module A `qa_qc_summary.json` path into Module B in Mode 1, and persist `master_summary.json`.
   - Define single authoritative compliance verdict evaluators (`evaluate_module_a_compliance` and `evaluate_module_b_compliance`) and master QA/QC scorecard row builders in the core reporting/runner layer so execution verdicts and post-run scorecards use identical logic.
   - Refactor the Studio Execution tab to delegate workflow execution directly to `run_water_cycle`, forwarding progress messages into `st.status(...)` and surfacing existing `st.toast` / `st.success` / `st.warning` / `st.error` states cleanly without changing widget keys.

2. **Typed `RunArchive`, Discovery & Canonical Deliverables Packaging:**
   - Implement a frozen `RunArchive` dataclass and `load_run_archive` / `discover_completed_runs` helpers inside the core engine, replacing the 8-value positional tuple and fixing its 7-element return type mismatch cleanly.
   - Support both Mode 1 nested layouts and Mode 2/3 flat layouts transparently, exposing loaded `master_summary`, `qa_qc_summary`, `drainage_summary`, resolved run directories, and project metadata as named fields.
   - Move complete deliverables bundle collection and `.zip` archive assembly (including Module A/B reports, Excel audits, EPANET/SWMM `.inp` models, 300 DPI PNG galleries, `master_summary.json`, and embedded Google Earth `.kmz` bytes from the canonical core KMZ generator) into the core archive/KMZ layer.
   - Remove the shallow UI KMZ service wrapper module and eliminate its re-export from the UI services package; keep a thin `@st.cache_data` wrapper directly alongside the Results download view (or workspace service) calling the canonical core KMZ builder while preserving all existing download widget keys (`dl_google_earth_kmz`, `dl_google_earth_kmz_disabled`, `dl_unified_zip`, etc.).
   - Delegate completed-run discovery in the UI workspace service directly to the core `discover_completed_runs` helper, and preserve the root legacy KMZ compatibility shim unchanged.

3. **Unified Reservoir Siting Evaluation, Optimal Selection & Boundary-Head Clamping:**
   - Add a unified headless siting evaluation helper inside the core hydraulics package that resolves elevation points from a **Baseline Network** when present, falls back to candidate DEM points or explicit preview `[z_min, z_max]` bounds otherwise, propagates `dem_vertical_uncertainty_m` (`sigma_DEM`) and `data_provenance`, and optionally evaluates `current_tank_site` compliance via `compute_reservoir_siting_window`.
   - Move `select_optimal_tank_site_from_siting` (supporting both single-zone elevation-window midpoint optimization and steep-terrain perimeter high-ground fallback) and steady boundary-head clamping (`clamp_steady_tank_heads` ensuring `[H_min, H_max]` stays inside `[z_min + h_min, z_min + h_max]`) into the headless core hydraulics package, retaining thin re-exports in UI state helpers only where existing UI tests import them directly.
   - Wire both the GIS intake terrain preview and the Tank Setup siting advisor to call the exact same headless siting evaluation helper (with `sigma_DEM` override and provenance passed consistently), eliminating window-feasibility divergence between screens.

4. **Pure Core Tank Mass-Balance Helper:**
   - Extract the 24-hour diurnal cumulative balancing curve, firefighting reserve `V_f`, emergency outage reserve `V_r`, total active volume `V_tot`, usable-depth tank area and structural geometry, dead storage volume, 24-hour EPS level swing `eps_swing_m`, and feasible initial-level bounds `[h_min + min_drop, h_max - max_rise]` into a standalone pure function (`compute_tank_storage_mass_balance`) inside the core hydraulics package.
   - Call this pure helper from both full `compute_engineering_sizing` (guaranteeing identical multi-source outflow scaling and volume equations) and the live usable-depth preview in Tank Setup, eliminating 60 lines of duplicated UI math while preserving all existing preview metric labels, error messages, and warning thresholds.

5. **Headless WDS-to-Drainage Collector Sync Helper:**
   - Extract WDS junction-to-drainage collector DAG synthesis into a pure headless function inside the core drainage package accepting a **Baseline Network** dictionary and total resident + floating population.
   - Preserve exact deterministic behavior: sort WDS junctions descending by ground elevation, assign the lowest junction as the terminal `outfall` and remaining junctions as `manhole` nodes, compute bounding-box-scaled catchment area per manhole clamped to `[0.15, 2.5]` ha (defaulting to `1.0` ha when coordinates are sparse), apportion population proportionally to junction demand, and generate sequential collector reaches with Euclidean lengths floored at `25.0 m` (default `150.0 m` when coordinates are absent).
   - Reduce the Drainage tab sync button handler to calling this core helper and applying the resulting node/reach DataFrames to pending session state.

6. **Glossary Alignment, Widget-Key Stability & Headless Purity Invariants:**
   - Use canonical `GLOSSARY.md` terms (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) across all new core docstrings, data structures, and thin UI adapter/tab calls.
   - Preserve every existing Streamlit widget `key` string across Tabs 1–6 and sidebar controls without altering visual hierarchy or CSS rules.
   - Maintain strict core package isolation: zero `streamlit`, `plotly`, or UI imports anywhere inside `WDS_Package_v2/`, zero new third-party dependencies, and zero edits to `WDS_UI/requirements_locked.txt`.

---

## Testing Decisions

### Core Testing Principle
Verify **external observable behavior across the deepest public seams** (headless `WaterCycleRunner`, `RunArchive` & deliverables packaging, unified reservoir siting & head clamping, tank mass-balance parity, WDS-to-drainage sync, and full end-to-end UI `AppTest` workflows), rather than testing private helper internals or visual layout details.

### Approved High-Level Verification Seams

1. **Primary Seam 1 — Fast Headless Core Interface Tests (`WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`):**
   - **Unified `WaterCycleRunner` & Verdict Parity:** Execute Mode 1 (Full Cycle with sanitary bridge), Mode 2 (WDS Only), and Mode 3 (Drainage Only) in-process via `run_water_cycle`, asserting `master_summary.json` schema, on-disk folder structure, progress callback events, pre-built **Baseline Network** reuse, and 100% parity between runner verdicts and `build_master_scorecard` verdicts.
   - **Typed `RunArchive`, Discovery & Packaging:** Verify `discover_completed_runs` and `load_run_archive` across Mode 1 nested and Mode 2/3 flat run directories (confirming typed attributes eliminate positional unpacking errors), and verify `.kmz` and `.zip` deliverables packaging directly through the canonical core generator.
   - **Unified Reservoir Siting & Head Clamping:** Verify the shared siting helper produces identical `sigma_DEM`-buffered windows under both GIS-preview and Tank-Setup call patterns, verify `select_optimal_tank_site_from_siting` deterministic selection (single-zone midpoint and steep-terrain perimeter), and verify steady boundary-head clamping when site elevation shifts.
   - **Tank Mass-Balance Parity:** Verify `compute_tank_storage_mass_balance` matches `compute_engineering_sizing` storage outputs (`v_bal_m3`, `v_f_m3`, `v_r_m3`, `v_tot_m3`, `eps_swing_m`, `feasible_init_low`, `feasible_init_high`, multi-source scaling, and overflow error conditions).
   - **WDS-to-Drainage Collector Sync:** Verify descending elevation ordering, terminal outfall creation, mass-conserving demand-proportional population apportionment, catchment area clamping, and minimum reach lengths from a **Baseline Network**.
   - **Headless Core Isolation:** Run a fresh Python subprocess with `streamlit` and `plotly` blocked (`sys.modules[...] = None`) plus an AST import scan confirming zero forbidden UI imports anywhere in `WDS_Package_v2/`.

2. **Primary Seam 2 — Full Unified Regression Suite, Live Runtime & Hygiene Gate:**
   - Run the complete test suite across `WDS_Package_v2/tests` and `WDS_UI/tests` via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider WDS_Package_v2/tests WDS_UI/tests`, verifying all `98+` existing core engine and `AppTest` UI scenarios (including Tab 1/3/4/5/6 flows, KMZ/ZIP downloads, Mode 1–3 execution, and legacy facade parity) pass with zero regressions.
   - Verify live headless Streamlit `/_stcore/health` returns `200 ok` with zero tracebacks or deprecation warnings, `WDS_UI/requirements_locked.txt` remains untouched, and zero `__pycache__` directories or `.pyc` files exist anywhere inside `WDS_Package_v2/`.

### Prior Art in the Codebase
- `WDS_Package_v2/tests/test_phase2_architecture.py` (headless isolation checks, Mode 2/3 KMZ export test, and legacy facade parity)
- `WDS_Package_v2/tests/test_project_configuration_and_readiness.py` (Candidate #1 headless interface & pre-built baseline tests)
- `WDS_Package_v2/tests/test_solver_reliability_and_graph.py` (Candidates #2/#4 headless solver & graph unit tests)
- `WDS_Package_v2/tests/test_section1a_generalization.py` and `WDS_Package_v2/tests/test_drainage_engine.py` (Module A and Module B engineering pipeline tests)
- `WDS_UI/tests/test_project_adapter.py` and `WDS_UI/tests/test_ui_and_acquisition.py` (full `AppTest` UI integration scenarios)

---

## Out of Scope

- **Other Ranked Architecture Candidates (`#5`, `#6`, `#8`):** Extracting `SpatialIntakeWorkflow` from Tab 1, breaking the `spatial <-> drainage` parser cycle, or retiring top-level legacy facade shims (`solver_backends.py`, `qa_qc_auditor.py`, `hydraulics_sizing.py`, `data_acquisition.py`, `export_altofonte_kmz.py`).
- **UI Redesign, CSS Injection, or Widget Key Changes:** Altering Streamlit page layouts, adding custom CSS/`unsafe_allow_html`, or renaming any existing widget `key` string across Tabs 1–6.
- **Hydraulic/Hydrologic Equation Changes:** Modifying core EPANET/SWMM sizing equations, PRV calibration logic, or runoff hydrology beyond unifying Tab 3 preview with core sizing and propagating `sigma_DEM` to Tab 1's map preview.
- **Environment & Production Simulation Changes:** Modifying `WDS_UI/requirements_locked.txt`, upgrading global Python, or running city-specific/Altofonte production runs.

---

## Further Notes

- **Canonical Domain Glossary:** Enforce [GLOSSARY.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/GLOSSARY.md) (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) across all new core and UI interfaces.
- **Locked Interpreter & Purity Rule ([GEMINI.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/GEMINI.md)):** Always execute Python, `pytest`, and `streamlit` exclusively via `WDS_UI\.venv\Scripts\python.exe -B` (and `-p no:cacheprovider`), never modifying global Python or `WDS_UI/requirements_locked.txt`, and keeping `WDS_Package_v2/` completely free of `__pycache__` and `.pyc` files.
- **Issue Tracker Note:** Saved locally at [water-cycle-runner-and-siting-sync.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/specs/water-cycle-runner-and-siting-sync.md) (matching `docs/specs/project-configuration-readiness-seam.md` and `docs/specs/swmm-epanet-solver-reliability.md`); no external issue tracker is configured in this workspace.
- **Suggested Next Step:** Confirm the proposed testing seams and run `/mattpocock-skills:to-tickets` to break this specification into ordered vertical-slice tickets under `.scratch/water-cycle-runner-and-siting-sync/issues/`.
