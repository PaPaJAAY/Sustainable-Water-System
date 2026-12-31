# Spec: Project Configuration & Readiness Evaluation Seam

> **Status:** Local technical specification (`ready-for-agent` equivalent; external issue tracker skipped by user request)  
> **Scope:** Deepen **Project Configuration** (**WDS Configuration** + **Drainage Configuration**), non-mutating **Baseline Network** synthesis, and **Readiness Evaluation** across the headless core engine and WDS Studio seam — preserving `WDS_UI\.venv\Scripts\python.exe`, zero stray caches inside `WDS_Package_v2/`, and all `83` existing tests passing.

---

## Problem Statement

Today, defining, validating, and verifying a municipal water study is fragmented across four shallow UI state modules, 322 untyped session-state string keys, and mutating core engine interfaces—creating silent data loss, redundant computation, and brittle testability:

1. **Silent YAML Round-Trip Data Loss:** Exporting a **WDS Configuration** writes the N-1 reliability block (`enabled`, emergency/critical pressure thresholds, demand basis, maximum segment length, top-k bridges, critical node IDs) and the DEM vertical uncertainty override, yet importing that exact YAML back silently drops all of those fields. Meanwhile, **Drainage Configuration** YAML files cannot be imported or exported from the studio sidebar at all.
2. **Untyped Global Key Sprawl & Widget-GC Tax:** Four shallow UI modules read and write overlapping subsets of 322 untyped string keys—requiring 102 shadow-preserved conditional widget keys, mirror synchronization callbacks, and 39 deferred mutation dictionaries—so changing a single engineering parameter forces edits across multiple modules.
3. **In-Place Mutation & Freezing Stale Configurations:** Core GIS **Baseline Network** synthesis mutates the caller's configuration dictionary in place (injecting DEM-sampled tank and source elevations). Consequently, UI callers defensively deep-copy inputs, and workflow runs write an *un-mutated* YAML copy to disk while the pipeline runs against a separate mutated copy.
4. **Coarse Validation Forcing Placeholder Hacks & Duplicated Logic:** Because core input validation requires a populated **Baseline Network** dictionary, UI **Readiness Evaluation** fabricates a synthetic placeholder network just to validate scalar fields—and duplicates threshold checks (`tank_h_min_m`, `tank_h_max_m`, `tank_init_level_m`, `spring_inflow_lps`, `p_min_m < p_max_m`, `u_sc_mps < v_max_mps`, and `wds_return_factor`) across the UI seam.
5. **Triple GIS Synthesis Per Rerun:** On every Streamlit rerun and run click, the UI re-compiles the configuration dictionary up to 10 times and executes full GIS **Baseline Network** synthesis up to 3 times (during global header readiness, inside tabs, and inside the simulation pipeline) because no single-pass snapshot seam exists.

---

## Solution

Consolidate **Project Configuration** and **Readiness Evaluation** into one deep, headless core module inside `WDS_Package_v2/` behind a narrow interface, and collapse the four shallow UI state modules into one thin Streamlit **adapter** at the outer **seam**:

1. **Canonical Typed Project Configuration in Headless Core:** Define stdlib frozen dataclass models for **Project Configuration** (**WDS Configuration** + **Drainage Configuration**) inside the headless core engine with explicit dictionary serialization/deserialization, lossless YAML round-tripping for both formats, and pass-through retention of unrecognized extension keys.
2. **Non-Mutating Baseline Network Synthesis & Pre-Built Pipeline Seam:** Refactor GIS **Baseline Network** synthesis to return a resolved configuration alongside the synthesized network and audit without mutating caller inputs, and allow the Module A pipeline orchestrator to accept a pre-built baseline bundle so runs execute once and freeze the resolved configuration.
3. **Headless Readiness Evaluation & Pure Config Validation:** Split pure scalar/structural configuration validation (requiring zero placeholder networks) from model-level validation, and implement **Readiness Evaluation** inside the headless core module with explicit inputs (`active_mode`, `auto_select_tank_site`, optional pre-parsed legacy network) so CLI pre-flight and UI cross the same **seam**.
4. **Thin Single-Module Streamlit Adapter & Single-Pass Rerun Snapshot:** Collapse the four shallow UI state modules into one thin Streamlit **adapter** that preserves every existing widget key string, auto-detects **WDS Configuration** vs. **Drainage Configuration** in the single sidebar uploader, adds conditional Drainage YAML export, and evaluates one shared live snapshot once per rerun.

---

## User Stories

1. As a Municipal Water Engineer, I want importing an exported `project_config.yaml` to restore every field losslessly—including N-1 reliability parameters and DEM vertical uncertainty overrides—so that saved study designs never lose configuration fidelity.
2. As a Drainage Engineer, I want to import and export a `drainage_config.yaml` directly from the studio sidebar alongside `project_config.yaml`, so that standalone Module B and integrated studies share one reproducible configuration workflow.
3. As a Studio User, I want the existing sidebar YAML uploader to automatically detect whether an uploaded file is a **WDS Configuration** or a **Drainage Configuration** and hydrate the matching half of **Project Configuration**, so that my sidebar stays uncluttered without a second upload control.
4. As a Drainage Engineer working in Full Cycle or Drainage-Only mode, I want a dedicated `Export current drainage_config.yaml` download button in the sidebar when Module B is active, so that I can extract a standalone CLI-ready drainage YAML from my studio session.
5. As a Hydraulic Modeler, I want GIS **Baseline Network** synthesis to leave my input configuration unmodified and return the resolved configuration with DEM-sampled elevations explicitly, so that running readiness previews never mutates upstream state silently.
6. As a QA/Audit Reviewer, I want simulation runs triggered from the studio to persist the exact resolved `project_config.yaml` that entered hydraulic sizing and calibration, so that archived run directories match executed inputs identically.
7. As a Studio User, I want each UI rerun to construct **Project Configuration** and evaluate **Baseline Network** synthesis at most once via a shared live snapshot, so that interactive edits remain responsive even on large municipal street networks.
8. As a Hydraulic Modeler, I want pure scalar and catalog validation of **WDS Configuration** and **Drainage Configuration** to execute without building a **Baseline Network** or fabricating placeholder nodes, so that invalid pressures, velocities, or missing provenance fail fast and cleanly.
9. As a CLI User, I want to invoke core **Readiness Evaluation** directly from headless Python without Streamlit or Plotly installed, so that automated pre-flight checks use the exact same pass/fail rules as the graphical studio.
10. As a Studio User, I want the 5-stage header readiness badges to reflect the authoritative core **Readiness Evaluation** across Full Cycle, WDS-Only, and Drainage-Only modes without duplicate threshold math drifting between UI and engine.
11. As a Developer, I want unrecognized or extension YAML keys (such as baseline comparison snapshots or custom provenance metadata) preserved during configuration round-tripping, so that evolving metadata is never stripped on load/save.
12. As an Existing Workflow Maintainer, I want top-level core engine entry points to accept either a typed configuration dataclass or a raw dictionary, so that existing CLI scripts, YAML pipelines, and all `54` core engine tests keep working without disruption.
13. As a Lead Maintainer, I want core **Project Configuration** and **Readiness Evaluation** to use only Python standard-library frozen dataclasses and existing locked packages, so that `WDS_UI/requirements_locked.txt` remains untouched.
14. As a QA/Audit Reviewer, I want every existing Streamlit widget key preserved at the UI **adapter** **seam**, so that all `17` existing `AppTest` end-to-end UI integration scenarios continue passing without rewriting test fixtures.
15. As a Developer, I want fast in-process tests targeting the deepened **Project Configuration** and **Readiness Evaluation** **interface** directly without booting Streamlit, so that schema drift, YAML round-trip regressions, and readiness gate edge cases are caught in milliseconds.
16. As a Maintainer, I want the four shallow UI state modules collapsed into one thin Streamlit **adapter** module (deleting the redundant splits with zero hypothetical pass-through shims), so that **locality** improves and parameter additions no longer require editing four separate files.
17. As a Hydraulic Modeler, I want legacy `.inp` mode readiness evaluation to accept an already-parsed network explicitly across the **seam** rather than reaching into global session state implicitly, so that **Readiness Evaluation** stays pure and deterministic.
18. As a Hydraulic Modeler, I want callers expecting the historical two-element `(baseline_network, synthesis_audit)` return shape from GIS synthesis to remain supported through a narrow compatibility **adapter** while new callers consume the non-mutating three-element resolved bundle, so that backwards compatibility is preserved cleanly.
19. As a Studio User, I want conditional widget values across mode switches and hidden expanders to stay preserved seamlessly across reruns inside the single Streamlit **adapter**, so that switching tabs or execution modes never resets my entered inputs.
20. As a Lead Maintainer, I want `WDS_Package_v2/` to remain 100% free of Streamlit/Plotly imports and `__pycache__`/`.pyc` bytecode artifacts across all test and runtime invocations via `WDS_UI\.venv\Scripts\python.exe -B`.

---

## Implementation Decisions

1. **Deep Headless Core Module for Project Configuration:**
   - Create a canonical, zero-UI **Project Configuration** module inside the core engineering package containing immutable standard-library frozen dataclass models for **WDS Configuration**, **Drainage Configuration**, and their composite **Project Configuration** container.
   - Support bidirectional serialization (`from_dict` / `to_dict` and YAML load/dump helpers) for both standalone `project_config.yaml` (Module A) and standalone `drainage_config.yaml` (Module B) schemas, guaranteeing lossless round-trip fidelity (`from_dict(to_dict(cfg)) == cfg`) across all documented fields—explicitly including N-1 reliability settings (`enabled`, `p_min_emerg_m`, `p_min_crit_m`, `n_minus_1_demand_basis`, `max_segment_length_m`, `top_k`, `critical_node_ids`), DEM vertical uncertainty overrides (`zoning.dem_vertical_uncertainty_m`), two-tank supply fields, rectangular tank geometry, discretization settings, Bonaccorso 2020 sub-hourly presets, GEV simple-scaling, Morbidelli 2017 SAF, and `wave_celerity_factor`.
   - Retain unrecognized or extension keys on configuration sections inside an explicit pass-through mapping on the frozen dataclasses so unknown fields (including baseline comparison snapshots and extended provenance payloads) survive serialization round-trips intact.
   - Expose a format-detection helper on the configuration **interface** to classify an arbitrary YAML mapping as **WDS Configuration**, **Drainage Configuration**, or invalid/unrecognized based on canonical top-level keys.

2. **Top-Level `TypedConfig | dict` Normalization Seam:**
   - Normalize incoming configuration inputs (`WdsConfig | Mapping` for Module A, `DrainageConfig | Mapping` for Module B) once at the public core entry **seam** (pure config validation, **Baseline Network** assembly, Module A pipeline execution, and Module B drainage pipeline execution).
   - Provide clean dictionary projection internally so existing dictionary-indexing core implementations and raw-YAML CLI invocations continue functioning identically without requiring a simultaneous rewrite of every internal hydraulic or drainage helper.

3. **Pure Config Validation & Non-Mutating Baseline Network Synthesis:**
   - Separate pure configuration validation (checking CRS syntax/metric projection, zero-assumption demographics and source/storage parameters, pipe catalog validity, criteria ordering `p_min_m < p_max_m` and `u_sc_mps < v_max_mps`, N-1 guards, and sanitary return-factor bounds without needing any network graph) from **Baseline Network** validation (which checks synthesized or imported junctions, pipes, sources, and demand totals).
   - Refactor GIS **Baseline Network** synthesis and source/primary-feed resolution to operate non-mutatingly on deep-copied or newly constructed resolved configuration objects, returning a three-part synthesis outcome (`resolved_cfg`, `baseline_network`, `synthesis_audit`) so caller inputs are never modified in place.
   - Preserve backwards compatibility for existing core callers expecting `(baseline_network, synthesis_audit)` via a thin compatibility **adapter** or explicit non-mutating variant, and allow the Module A pipeline orchestrator to accept an already-evaluated `(resolved_cfg, baseline_network, synthesis_audit, discretization_audit)` bundle so simulation runs neither re-synthesize the network nor freeze stale un-resolved YAML.

4. **Headless Core Readiness Evaluation Module:**
   - Implement **Readiness Evaluation** inside the headless core package behind a pure, side-effect-free **interface** accepting an explicit **Project Configuration**, execution mode, `auto_select_tank_site` flag, optional `auto_acq_result`, and optional pre-parsed legacy **Baseline Network**.
   - Execute pure config validation, non-mutating **Baseline Network** assembly/overlay/discretization, network topology validation, and Module B DAG validation in one cohesive pass, returning a structured `ReadinessReport` containing:
     - `live_network_state` (resolved config, synthesized/parsed **Baseline Network**, synthesis/discretization audits, overlay counts, and per-gate errors/warnings),
     - `drainage_state` (node/reach counts, sanitary bridge validity, and DAG error), and
     - ordered 5-stage readiness gate records (`stage`, `title`, `ready`, `detail`) matching the existing stage contract for Full Cycle, WDS-Only, and Drainage-Only modes.
   - Eliminate all synthetic placeholder network fabrication (`_PLACEHOLDER`) and eliminate duplicate threshold/sanity checks inside the UI.

5. **Single-Module Thin Streamlit Adapter & Single-Pass Rerun Snapshot:**
   - Collapse the four shallow UI state modules (session-state initialization & shadow restore, config dictionary builders, YAML-to-state hydration, and readiness checks) into one cohesive Streamlit **adapter** module inside the UI state subpackage, and delete the four redundant shallow files cleanly (leaving critical-facilities reconciliation and tank-siting helpers untouched).
   - Preserve every existing Streamlit widget `key` string (`proj_*`, `demo_*`, `gis_*`, `tab1_*`, `tab3_*`, `two_tank_*`, `tank_*`, `ff_*`, `pipe_*`, `crit_*`, `zoning_*`, `n1_*`, `cal_*`, `drain_*`, `disc_*`, `yaml_uploader`, etc.), conditional widget shadow snapshot/restore behavior, mirror coordinate sync callbacks, and `_pending_state_updates` flushing so existing user flows and `AppTest` suites operate identically.
   - Hydrate session state from either **WDS Configuration** or **Drainage Configuration** via the core typed configuration models and core format detector inside the single sidebar YAML uploader, and surface a conditional `Export current drainage_config.yaml` download button in the sidebar whenever Module B is active.
   - Compute a single `LiveWorkspaceSnapshot` once at the top of each Streamlit rerun (holding the compiled `ProjectConfiguration` and `ReadinessReport` from core **Readiness Evaluation**), pass that snapshot down into tabs and into pipeline execution on run click, and invalidate/recompute only if a tab handler explicitly mutates configuration mid-rerun—eliminating redundant 10&times; config builds and 3&times; GIS syntheses per rerun.

6. **Glossary Alignment & Strict Headless Invariant:**
   - Enforce the canonical terminology established in `GLOSSARY.md` (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) across all new core and UI adapter docstrings and interfaces.
   - Preserve strict core isolation: zero imports of `streamlit`, `plotly`, or UI modules anywhere in `WDS_Package_v2/`.

---

## Testing Decisions

### Core Testing Principle
Verify **external observable behavior and deepened interface contracts** (replace, don't layer). Do not write tests targeting deleted shallow internal state helpers or private adapter internals; test the deepened **Project Configuration**, **Readiness Evaluation**, and Streamlit **adapter** seams directly alongside existing high-level `AppTest` checks.

### Approved High-Level Verification Seams

1. **Primary Seam — Direct Interface Tests & Unified `pytest` Suite (`WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`):**
   - **New fast in-process interface tests** (no `AppTest` startup overhead):
     - **Project Configuration Round-Trip & Pass-Through:** Verify lossless `from_dict` / `to_dict` and YAML round-tripping for both **WDS Configuration** (explicitly exercising `n_minus_1` and `zoning.dem_vertical_uncertainty_m`, two-tank supply, tank geometry, discretization, and unknown pass-through keys) and **Drainage Configuration** (explicitly exercising Bonaccorso 2020 sub-hourly presets, GEV simple-scaling, Morbidelli SAF, wave celerity, pipe catalog, and network DAG), plus format auto-detection.
     - **Pure Config Validation & Non-Mutating Synthesis:** Verify pure config validation catches invalid zero-assumption fields without constructing any **Baseline Network**; verify GIS synthesis leaves caller **WDS Configuration** unchanged while returning resolved DEM-sampled elevations; verify the Module A pipeline accepts a pre-built baseline without re-running synthesis.
     - **Headless Readiness Evaluation:** Verify 5-stage readiness gates across Full Cycle, WDS-Only, and Drainage-Only modes with explicit inputs, and verify in a fresh Python subprocess with `streamlit` and `plotly` blocked that all new core configuration and readiness modules import and execute cleanly.
     - **Streamlit Adapter Contract (In-Memory State Mapping):** Verify hydration of both WDS and Drainage YAMLs into widget keys, lossless export back to typed configuration, conditional widget shadow preservation, and single-pass `LiveWorkspaceSnapshot` evaluation per rerun using a plain `dict` standing in for `st.session_state`.
   - **Full Regression Parity (`83` existing tests):** Run the complete existing suite—Module A generalization (`WDS_Package_v2/tests/test_section1a_generalization.py`), Module B drainage (`WDS_Package_v2/tests/test_drainage_engine.py`), Phase 2 architecture (`WDS_Package_v2/tests/test_phase2_architecture.py`), and UI/acquisition `AppTest` suite (`WDS_UI/tests/test_ui_and_acquisition.py`)—extending sidebar YAML import tests to cover round-trip preservation of `n_minus_1` / `sigma_DEM` and `drainage_config.yaml` upload/export.

2. **Secondary Seam — Live Headless Streamlit Health & Workspace Purity Gate:**
   - Launch `WDS_UI/app.py` via `WDS_UI\.venv\Scripts\python.exe -B -m streamlit run`, probe `/_stcore/health` in the same command for HTTP `200 ok` with zero runtime tracebacks or deprecation warnings, and stop cleanly.
   - Verify zero `__pycache__` directories or `.pyc` files exist anywhere inside `WDS_Package_v2/`, zero edits occurred to `WDS_UI/requirements_locked.txt`, and global Python remains untouched.

### Prior Art in the Codebase
- `WDS_Package_v2/tests/test_phase2_architecture.py` (architecture contracts & headless core isolation checks)
- `WDS_Package_v2/tests/test_section1a_generalization.py` (Module A validation, synthesis, and pipeline contracts)
- `WDS_Package_v2/tests/test_drainage_engine.py` (Module B hydrology, DAG, and SWMM verification contracts)
- `WDS_UI/tests/test_ui_and_acquisition.py` (29 tests including 17 `streamlit.testing.v1.AppTest` end-to-end UI scenarios)

---

## Out of Scope

- **Other Ranked Architecture Candidates (`#2`–`#8`)**: Unifying `SwmmBackend` vs. `LocalSwmmDrainageBackend`, extracting `WaterCycleRunner & RunArchive` from Tabs 5–6, deepening `EpanetBackend.solve_model` / `HydraulicGraph`, extracting `SpatialIntakeWorkflow` from Tab 1, breaking the `spatial ↔ drainage` parser cycle, consolidating reservoir siting & WDS-to-drainage sync, and retiring `WdsRunBundle` / pass-through shims (`hydraulics_sizing.py`, `data_acquisition.py`, etc.).
- **Rewriting all 45 internal core modules** to replace internal dictionary lookups with attribute access beyond the top-level normalization **seam**.
- **Breaking or renaming Streamlit widget `key` strings** or altering the visual layout of Tabs 1–6.
- **Modifying `WDS_UI/requirements_locked.txt`**, upgrading global Python, or running any Altofonte or city-specific simulations.

---

## Further Notes

- **Canonical Domain Glossary:** Terms defined in `GLOSSARY.md` (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) govern all naming in this **module** cluster.
- **Locked Interpreter & Purity Rule (`GEMINI.md`):** Always run `pytest`, `pip` checks, and `streamlit` exclusively via `WDS_UI\.venv\Scripts\python.exe -B`, keeping `WDS_Package_v2/` free of `__pycache__` and `.pyc` artifacts.
- **Suggested Next Step:** Run `/mattpocock-skills:to-tickets` on this specification to slice implementation into ordered, test-verified tasks.
