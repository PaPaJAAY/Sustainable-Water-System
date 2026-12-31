# Spec: Headless Spatial Intake Workflow, Acyclic Hydrology Schema & WDS Reporting Bundle

> **Status:** Local technical specification (`ready-for-agent` equivalent; saved locally because no external issue tracker is configured)  
> **Scope:** Consolidate **Candidate #5 (`SpatialIntakeWorkflow` & `HttpAdapter`)**, **Candidate #6 (Drainage Hydrology Schema & Cycle Break)**, and **Candidate #8 (`WdsRunBundle` & Legacy Shim Retirement)** into `WDS_Package_v2/` while thinning `WDS_UI/`, preserving all existing Streamlit widget keys, keeping `WDS_Package_v2/` 100% headless with zero new dependencies, maintaining all `104+` passing tests via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`, leaving `WDS_UI/requirements_locked.txt` untouched, and keeping zero stray `__pycache__`/`.pyc` artifacts inside `WDS_Package_v2/`.

---

## Problem Statement

While execution orchestration, run archiving, reservoir siting, solver reliability, and **Readiness Evaluation** now live inside cohesive headless seams in `WDS_Package_v2/`, spatial intake orchestration, hydrology IDF validation, and WDS reporting pipelines remain unnecessarily coupled and duplicated:

1. **UI-Locked Spatial Intake Orchestration & Discarded Double DEM Sampling (`Candidate #5`):** The GIS & DEM Intake tab embeds ~380 lines of inline orchestration across online OSM/DEM acquisition, local GeoTIFF resampling, and built-in benchmark town loading. Inside the GeoTIFF resample path, the handler invokes cached DEM sampling, immediately discards its return value, and calls `resample_network_elevations_from_geotiff` right afterward—performing a full redundant GeoTIFF sampling pass. Node/link preview table generation, provenance merging, tank initial-head derivation, and upstream source offset calculations are repeated verbatim across all three acquisition handlers, blocking headless reuse and in-process unit testing.
2. **Untestable Direct HTTP Transport Calls (`Candidate #5`):** External HTTP requests to Overpass mirrors, Nominatim geocoding, Geofabrik regional PBF downloads, and remote DEM elevation failover endpoints (Copernicus/SRTM/Open-Meteo/OpenTopoData/Open-Elevation) are issued directly through module-global `requests` calls across seven sites. Unit tests cannot inject deterministic fake transports without monkeypatching global module state.
3. **Package Import Cycle & Two Fake `hydro_cfg` Shims (`Candidate #6`):** The spatial parser performs a deferred circular import into the drainage hydrology module while the drainage collector builder imports spatial discretization, creating a bidirectional `spatial <-> drainage` package cycle. Furthermore, to validate Bonaccorso/Morbidelli power-law and GEV simple-scaling IDF files, the spatial parser fabricates two fake hydrology configuration dictionaries injected with dummy `"runoff_mode": "rational_phi"` and `"entry_time_min": 5.0` keys purely to satisfy full drainage hydrology validation.
4. **Overlapping Reporting Parameter Clumps & Duplicate HGL Profile Computation (`Candidate #8`):** WDS reporting functions accept overlapping 10-to-16-parameter clumps across 300 DPI figure generation, multi-sheet Excel audit compilation, Word technical reports, and Markdown reports. During every WDS run, `build_wds_hgl_profile` is computed twice—once inside `generate_figures` and a second time immediately afterward in the core WDS runner.
5. **Internal Dead Imports & Pass-Through Routing (`Candidate #8`):** Core pipeline orchestrators and adapters still route calls through internal backwards-compatibility pass-through wrappers or carry unused imports instead of importing canonical subpackage modules cleanly.

---

## Solution

Extract headless spatial intake orchestration behind an injectable HTTP transport boundary, isolate standalone IDF schema validation to break the `spatial <-> drainage` import cycle, bundle shared reporting inputs behind a frozen `WdsRunBundle` with single-pass HGL profile calculation, and clean up internal dead imports and pass-through shims without breaking top-level legacy facade parity:

1. **Headless `SpatialIntakeWorkflow` & `HttpAdapter` (`Candidate #5`):**
   - Introduce a cohesive spatial intake service inside the core spatial package supporting all three workflows—online OSM/DEM acquisition, local GeoTIFF elevation resampling, and built-in benchmark town loading—and returning a structured `SpatialIntakeResult` containing reconciled nodes and links, preview node/link summaries, elevation extrema, highest node, derived tank head bounds, upstream source rows, merged data provenance, GeoTIFF clip metadata, critical facilities, and discretization/spike-filter audits.
   - Eliminate the discarded double DEM sampling pass in the GeoTIFF resample workflow so the GeoTIFF/raster source is sampled and reconciled exactly once per action.
   - Define an explicit `HttpAdapter` protocol (`get`/`post`) with a default `RequestsHttpAdapter` backed by `requests` (preserving backwards compatibility with existing `requests`-monkeypatching tests), and thread `http_adapter` through spatial acquisition and DEM helpers cleanly.
   - Thin the Studio GIS Intake tab down to session-state input marshaling, calling `SpatialIntakeWorkflow`, applying the resulting structured payload onto pending state updates, and triggering reruns—without changing any existing widget keys.

2. **Standalone IDF Hydrology Schema Validation & Acyclic Package Layering (`Candidate #6`):**
   - Extract standalone IDF / Bonaccorso et al. (2020) / Morbidelli et al. (2017) / GEV simple-scaling validation and parameter resolution (`validate_idf_parameters`, sampling adjustment resolution, sub-hourly scaling resolution, GEV 1h quantile computation) into a pure, cycle-free hydrology schema seam that validates IDF sections directly without requiring `runoff_mode`, `entry_time_min`, or catchment routing fields.
   - Permanently break the `spatial <-> drainage` circular dependency: remove the deferred import of `drainage.drainage_hydrology` from `spatial`, eliminate both fake `hydro_cfg` shims, and keep `spatial` strictly free of any dependency on `drainage` while preserving shared IDF schema validation semantics identically between spatial/drainage config parsing and drainage execution.

3. **`WdsRunBundle`, Single-Pass HGL Profile & Internal Shim Cleanup (`Candidate #8`):**
   - Introduce a frozen `WdsRunBundle` dataclass in the core reporting package unifying the **WDS Configuration**, sizing metrics, EPANET scenario outputs (`base`, `peak`, `min`, `eps`), QA/QC audit, SWMM cross-verification summary, solver provenance, pressure zones, PRVs, zoning audit, optional audit metadata (`discretization_audit`, `n_minus_1_audit`, `baseline_comparison`), and an optionally precomputed `wds_hgl_profile`.
   - Compute `build_wds_hgl_profile` once per report generation cycle via `WdsRunBundle` so figure generation and downstream summary/report exports share the same longitudinal HGL profile without recomputation.
   - Update `generate_figures`, `generate_excel_audit`, `generate_word_report`, and `generate_markdown_report` to accept `WdsRunBundle` as their primary bundle contract while preserving clean backwards-compatible support for existing positional/keyword callers and unit tests.
   - Retire internal dead imports, fake shims, and redundant internal pass-through routing inside core pipelines by importing canonical subpackage APIs directly, while explicitly retaining documented top-level legacy compatibility facades checked by existing symbol-parity tests.

---

## User Stories

1. As a Municipal Water Engineer resampling a **Baseline Network** against a local GeoTIFF in WDS Studio, I want GeoTIFF elevation resampling to run a single pass without executing a discarded preliminary DEM call, so that raster processing is faster and produces one clear provenance record.
2. As a Hydraulic Modeler acquiring study-area street networks and DEM data, I want online OSM/DEM fetching, GeoTIFF resampling, and built-in benchmark town loading to share one headless `SpatialIntakeWorkflow`, so that CLI scripts and WDS Studio produce identical **Baseline Network** node/link previews, tank elevations, and provenance metadata.
3. As a Water Systems Engineer configuring upstream reservoir coordinates automatically from spatial intake, I want source offsets, steady tank head bounds, and terrain elevation extrema computed inside the headless intake workflow rather than inline lambdas in UI handlers, so that automated setups are deterministic and testable.
4. As a Core Engine Developer writing automated acquisition tests, I want OSM Overpass mirrors, Nominatim geocoding, Geofabrik PBF downloads, and remote DEM APIs to accept an injectable `HttpAdapter`, so that failover, retry, and error handling can be tested offline without network access or global monkeypatching.
5. As a Maintainer supporting existing test suites, I want the default HTTP transport implementation to delegate to `requests` at call time, so that historical tests monkeypatching `requests.get`/`requests.post` continue passing unchanged.
6. As a Maintainer of WDS Studio, I want the GIS & DEM Intake tab thinned cleanly onto `SpatialIntakeWorkflow` while keeping every existing widget key (`auto_geotiff_resample`, `btn_fetch_osm_dem`, `btn_load_demo_town`, etc.) intact, so that all `AppTest` UI scenarios remain green.
7. As a Drainage Engineer validating standalone Bonaccorso/Morbidelli IDF or GEV simple-scaling parameter files, I want IDF schema validation to run directly without needing dummy `runoff_mode` or `entry_time_min` defaults, so that missing or invalid rainfall scaling parameters fail cleanly and accurately.
8. As a Software Architect auditing module dependencies, I want `spatial` and `drainage` packages to form a strict DAG with zero circular imports (no runtime or top-level import from `spatial` into `drainage`), so that package initialization order is deterministic and maintainable.
9. As a Drainage Modeler running full Module B simulations, I want drainage hydrology validation and standalone IDF file parsing to share the exact same IDF schema rules and bounds checks, so that an IDF configuration accepted by a parser never behaves differently at simulation time.
10. As a Water Systems Engineer generating WDS outputs, I want the longitudinal critical-path WDS HGL profile computed once per run and shared across charts and reports via `WdsRunBundle`, so that report generation avoids redundant EPANET/topology graph traversal.
11. As a Reporting Developer integrating new engineering audit charts or tables, I want `generate_figures`, `generate_excel_audit`, `generate_word_report`, and `generate_markdown_report` to accept a single frozen `WdsRunBundle`, so that I do not have to thread 12+ positional dictionaries through every reporting call site.
12. As a Legacy Pipeline Consumer calling historical reporting signatures in existing tests or scripts, I want existing call patterns for figure, Excel, Word, and Markdown generators to keep working identically through `WdsRunBundle` construction, so that migration is zero-breakage.
13. As a Core Engine Maintainer, I want internal pipelines and modules to import directly from canonical subpackages cleanly with dead imports and redundant internal shims removed, so that dependency graphs are transparent and shallow.
14. As a Compatibility Maintainer, I want top-level legacy compatibility facades verified by existing symbol-parity regression tests to stay intact, so that historical callers retain 100% symbol compatibility.
15. As a QA/Audit Reviewer, I want fast in-process tests verifying single-pass GeoTIFF resampling, fake-transport `HttpAdapter` injection, cycle-free IDF schema validation, and single-computation `WdsRunBundle` reporting, so that regressions fail fast in milliseconds without network or UI dependencies.
16. As a Lead Maintainer enforcing repository boundaries, I want `WDS_Package_v2/` to stay 100% free of `streamlit`, `plotly`, and `WDS_UI` imports, `WDS_UI/requirements_locked.txt` untouched, and zero `__pycache__`/`.pyc` artifacts inside `WDS_Package_v2/`.
17. As a QA/Audit Reviewer, I want all `104+` existing core and UI `AppTest` tests plus new interface tests and live Streamlit `/_stcore/health` verification to pass via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`, proving full backward compatibility.

---

## Implementation Decisions

1. **Headless `SpatialIntakeWorkflow` & Structured `SpatialIntakeResult`:**
   - Extract spatial intake orchestration into cohesive headless workflow entry points inside the core spatial package covering online OSM/DEM acquisition, local GeoTIFF elevation resampling, and built-in benchmark town loading.
   - Represent outputs via a structured `SpatialIntakeResult` (carrying resolved EPSG/UTM metadata, generated file paths, reconciled network nodes and links, rounded node/link preview summaries, elevation min/max extrema, highest node, tank head bounds derived from usable tank depth rules, upstream source coordinates computed cleanly via a named helper rather than inline lambdas, merged data provenance, GeoTIFF clip metadata, critical facilities, discretization audit, and spike-filter audit).
   - Remove the redundant preliminary DEM sampling pass from the GeoTIFF resample path so local/clipped GeoTIFF sampling runs exactly once and updates provenance/tank/source state consistently from that single pass.
   - Thin UI intake button handlers to prepare scalar options, invoke the headless spatial intake workflow, map `SpatialIntakeResult` fields into pending session state updates, and handle `auto_acq_error` without duplicating preview builders, source offset math, or head formulas in the UI layer.

2. **Injectable `HttpAdapter` Seam & `requests` Monkeypatch Compatibility:**
   - Define a minimal `HttpAdapter` protocol exposing `get(url, ...)` and `post(url, ...)` response semantics alongside a default `RequestsHttpAdapter` that resolves and invokes the active `requests` functions at call time.
   - Thread an optional `http_adapter` parameter cleanly across Overpass querying, Nominatim geocoding, Geofabrik PBF downloads, remote DEM endpoint failover, and `SpatialIntakeWorkflow` online acquisition so tests can supply deterministic fake/recording adapters without network I/O.
   - Preserve default behavior seamlessly: when no `http_adapter` is passed, `RequestsHttpAdapter` routes directly through the active `requests` binding so existing `monkeypatch.setattr(..., requests, ...)` tests require zero rewrites.

3. **Pure IDF Schema Validation & Acyclic `spatial` / `drainage` Layering:**
   - Isolate pure IDF parameter schema validation (`validate_idf_parameters`), Morbidelli sampling adjustment resolution, Bonaccorso sub-hourly scaling resolution, and GEV 1-hour quantile calculation into a clean non-cyclic schema module imported by both drainage hydrology and spatial/drainage config parsers.
   - Support validating `power_law`, `gev_simple_scaling`, and `direct_idf` sections independently of runoff/routing keys (`runoff_mode`, `entry_time_min`, `scs_lambda_ia`), enabling strict validation of standalone IDF files without fabricating fake hydrology dictionaries.
   - Remove the deferred cross-package import from spatial parsers into drainage hydrology and eliminate both dummy `hydro_cfg` shims, establishing a strict directed acyclic package graph in which spatial modules never import drainage modules.

4. **Frozen `WdsRunBundle` & Single-Pass HGL Profile Reporting:**
   - Define a frozen `WdsRunBundle` dataclass inside the core reporting package aggregating the **WDS Configuration**, engineering sizing dictionary, EPANET base/peak/min/EPS scenario results, QA/QC audit dictionary, SWMM comparison summary, solver provenance, zone/PRV topology metadata, optional discretization/N-1/baseline-comparison audits, and an optionally populated `wds_hgl_profile`.
   - Provide a builder/accessor helper (`with_hgl_profile` or bundle factory) that guarantees `build_wds_hgl_profile` is computed at most once when preparing a report set and stored on the bundle for downstream figure plotting and report export.
   - Refactor `generate_figures`, `generate_excel_audit`, `generate_word_report`, and `generate_markdown_report` to consume `WdsRunBundle` cleanly while preserving thin backwards-compatible parameter handling so legacy callers and existing unit tests continue functioning identically.

5. **Internal Dead-Import & Pass-Through Shim Retirement vs. Legacy Facade Boundary:**
   - Update internal core engine orchestrators and workers to import directly from canonical subpackage APIs instead of routing through historical pass-through shims, and remove unused imports and redundant internal helper aliases discovered during consolidation.
   - Keep public top-level backwards-compatibility facade modules intact wherever existing architecture symbol-parity regression tests assert their exported symbol lists, ensuring zero breakage for historical callers.

6. **Glossary Alignment, Widget-Key Stability & Headless Purity Invariants:**
   - Apply canonical domain vocabulary from the project glossary (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) across all new docstrings, data classes, and log/summary structures.
   - Preserve every Streamlit widget `key` string across all Studio tabs untouched, avoid custom CSS or `unsafe_allow_html`, keep `WDS_Package_v2/` 100% free of `streamlit`, `plotly`, and `WDS_UI` imports, and add zero third-party dependencies.

---

## Testing Decisions

### Core Testing Principle
Verify **external observable behavior across clean in-process interfaces** (single-pass GeoTIFF resampling and spatial workflow results, injected `HttpAdapter` transport behavior, acyclic standalone IDF validation, `WdsRunBundle` single-HGL reporting parity, and end-to-end `pytest` + Streamlit health verification) rather than asserting brittle internal implementation details or mocking away core domain contracts.

### Approved High-Level Verification Seams

1. **Primary Seam 1 — Fast Headless Core Interface & Acyclicity Tests (`WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`):**
   - **Single-Pass Spatial Intake & Preview Completeness:** Exercise `SpatialIntakeWorkflow` across GeoTIFF resampling, built-in benchmark loading, and online acquisition (using a deterministic fake `HttpAdapter`), asserting call counts prove GeoTIFF sampling runs strictly once per resample action and returned `SpatialIntakeResult` objects carry complete reconciled nodes/links, preview lists, tank head bounds, upstream source rows, and provenance.
   - **Injectable `HttpAdapter` & `requests` Backwards Compatibility:** Verify Overpass mirror failover, Nominatim geocoding, Geofabrik PBF handling, and remote DEM API fallback using an in-memory fake/recording `HttpAdapter`, and verify default `RequestsHttpAdapter` compatibility under `requests` monkeypatching.
   - **Pure IDF Validation & Zero-Cycle Package Graph:** Test standalone validation of `power_law` (with Bonaccorso/Morbidelli presets), `gev_simple_scaling`, and `direct_idf` inputs directly without `runoff_mode`/`entry_time_min` keys; assert missing/out-of-range inputs fail closed identically to `validate_hydrology_config`; and run an AST/module-dependency scan verifying no module in `WDS_Package_v2/spatial` imports from `drainage`.
   - **`WdsRunBundle` Single-Pass HGL & Reporting Parity:** Construct a `WdsRunBundle`, spy/count `build_wds_hgl_profile` invocations across `generate_figures` + summary reporting to confirm it executes at most once per report set, and assert figure/Excel/Word/Markdown artifacts match across `WdsRunBundle` and legacy invocation styles.
   - **Headless Isolation Check:** Confirm zero `streamlit`, `plotly`, or `WDS_UI` imports anywhere in `WDS_Package_v2/` via AST inspection and a clean Python subprocess with blocked UI modules.

2. **Primary Seam 2 — Full Unified Regression Suite, Live Runtime & Hygiene Gate:**
   - Execute `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider WDS_Package_v2\tests WDS_UI\tests`, verifying all `104+` existing engine tests, `AppTest` UI integration scenarios, and legacy facade parity tests pass with zero regressions.
   - Probe live headless Streamlit `/_stcore/health` returning `200 ok`, verify `WDS_UI/requirements_locked.txt` is untouched, and confirm zero `__pycache__` directories or `.pyc` files exist anywhere inside `WDS_Package_v2/`.

### Prior Art in the Codebase
- `WDS_Package_v2/tests/test_phase2_architecture.py` (headless isolation verification and top-level legacy facade `__all__` parity checks)
- `WDS_Package_v2/tests/test_drainage_engine.py` (Bonaccorso/Morbidelli IDF parsing and drainage hydrology validation tests)
- `WDS_Package_v2/tests/test_section1a_generalization.py` (end-to-end WDS reporting, figure, Excel, Word, and Markdown export tests)
- `WDS_UI/tests/test_ui_and_acquisition.py` (OSM/DEM acquisition monkeypatch tests and Tab 1 GIS intake `AppTest` scenarios)

---

## Out of Scope

- **Removing Public Legacy Facade Files Guarded by Symbol-Parity Tests:** Retaining top-level compatibility wrappers explicitly asserted by `test_full_legacy_facade_symbol_parity` (`solver_backends.py`, `hydraulics_sizing.py`, `network_remediator.py`, `qa_qc_auditor.py`, `report_builder.py`, `export_altofonte_kmz.py`, `WDS_UI/data_acquisition.py`).
- **Hydraulic/Hydrologic Equation Changes:** Altering EPANET sizing, PRV optimization, SWMM equations, or Bonaccorso/Morbidelli/GEV mathematical formulas.
- **UI Layout, CSS, or Widget Key Changes:** Modifying tab structure, introducing CSS/`unsafe_allow_html`, or altering any existing widget `key` attribute.
- **Environment Changes:** Modifying `WDS_UI/requirements_locked.txt` or installing new third-party libraries.

---

## Further Notes

- **Canonical Domain Glossary:** Enforce [GLOSSARY.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/GLOSSARY.md) (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) across all new core and UI interfaces.
- **Locked Interpreter & Hygiene Rule ([GEMINI.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/GEMINI.md)):** Always execute Python, `pytest`, and `streamlit` exclusively via `WDS_UI\.venv\Scripts\python.exe -B` (with `-p no:cacheprovider` for `pytest`), keep `WDS_UI/requirements_locked.txt` untouched, and maintain zero `__pycache__`/`.pyc` artifacts inside `WDS_Package_v2/`.
- **Legacy Facade Parity Boundary:** Retire internal dead imports, dummy shims, and redundant pass-through routing without breaking `test_full_legacy_facade_symbol_parity`.
- **Issue Tracker Note:** Saved locally at [spatial-intake-and-reporting-bundle.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/docs/specs/spatial-intake-and-reporting-bundle.md); no external issue tracker is configured in this workspace.
- **Suggested Next Step:** Review and confirm the proposed verification seams above, then run `/mattpocock-skills:to-tickets` to split this spec into ordered vertical-slice tickets under `.scratch/spatial-intake-and-reporting-bundle/issues/`.
