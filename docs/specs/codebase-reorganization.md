# Spec: Phase 1 Codebase Analysis, Categorization & Reorganization Blueprint

> **Status:** Local specification (`ready-for-agent` equivalent; external issue tracker skipped by user request)  
> **Scope:** Integrated Urban Water Cycle System — Core Engineering Engine (Module A Pressurized WDS & Module B Drainage Collector) and WDS Studio UI

---

## Problem Statement

The integrated urban water cycle system has grown rapidly across two major sibling codebases totaling roughly 28,700 lines of Python: the location-agnostic core engineering engine (`WDS_Package_v2`, ~13,900 lines across Module A Pressurized Water Distribution Systems and Module B Stormwater/Sanitary Drainage Collectors) and the interactive Streamlit graphical studio (`WDS_UI`, ~14,800 lines).

As engineering capabilities expanded—covering CRS/UTM validation, GeoTIFF DEM elevation sampling, OpenStreetMap street extraction, population demand allocation, continuous pipe sizing, N-1 reliability and isolation valve planning, data-driven elevation zoning, closed-loop PRV calibration, EPANET 2.2 and EPA SWMM 5.2 dynamic-wave cross-verification, QA/QC compliance gating, and multi-format technical reporting—code organization did not keep pace:

1. **Severe Monolith Concentration:** Core logic is concentrated in oversized single-file monoliths: the hydraulics sizing module (~5,517 lines, 49 top-level functions), the Streamlit studio entry script (~7,278 lines, including ~4,700 lines of top-level procedural UI code beyond its 43 helper functions), and the spatial data acquisition module (~4,945 lines, 57 top-level functions).
2. **Blurred Headless-Engine Isolation Boundary:** Although the UI studio was designed to keep the core engine strictly headless and pure, substantial non-UI spatial/GIS, GeoTIFF DEM sampling, CRS/UTM transformation, network discretization, and structured file-parsing logic lives inside the UI acquisition module and partially duplicates logic in the core hydraulics sizing module.
3. **Accumulated Structural Anomalies & Hygiene Risks:** Several defects and structural ambiguities exist across the workspace, including a broken top-level UI import for a missing Google Earth KMZ exporter, a module-versus-directory naming collision in the solver backends, duplicate studio batch launchers, potential dead or orphaned symbols, and large runtime session/cache artifacts stored alongside UI code.
4. **No Version-Control Safety Net:** No Git repository is currently initialized in the workspace. Without a complete symbol-level inventory, dependency map, health audit, and backwards-compatible reorganization blueprint, any ad-hoc refactoring risks breaking CLI workflows, Streamlit studio tabs, solver C-API bindings, or test suites.

---

## Solution

Execute a **read-only Phase 1 codebase analysis, categorization, and reorganization blueprint** prior to modifying, splitting, or moving any existing source files:

1. **Complete Codebase Inventory & Workspace Map:** Survey the entire workspace at the top level to distinguish active engine and UI code from surrounding reference materials, presentations, external EPANET/SWMM C source trees, agent skills, cached OSM extracts, and runtime run directories, while performing exhaustive static AST analysis across all engine and UI files.
2. **Two-Axis Domain & Layer Categorization:** Categorize every Python module, class, top-level function, and procedural Streamlit UI section primarily by **engineering domain / capability** (Spatial & GIS/DEM, Demographics & Demand, Hydraulic Sizing & Synthesis, N-1 Reliability & Isolation, Topology & PRV Remediation, Solver Backends, Module B Drainage Collector, QA/QC & Reporting, UI State/Config, UI Visualization & Views, Tooling & Launchers, Verification & Tests) and tag every unit with its **software architecture layer** (`Core Engine`, `External Adapter / I/O`, `Orchestrator / CLI`, `UI Presentation`, `Test`, `Runtime Asset`).
3. **Health & Anomaly Audit + Dependency Graph:** Map internal and cross-folder dependencies (including runtime path injection, UI-to-engine entry points, and C-header/DLL solver provenance bindings) and document every duplication, broken import, naming collision, duplicate launcher, dead symbol, and runtime clutter hazard.
4. **Reviewable Phase 2 Reorganization Blueprint:** Propose a clean target directory structure that preserves the core headless engine and the Streamlit UI studio as separate sibling folders, consolidates non-UI GIS/DEM/parser capabilities into the core engine with zero UI dependencies, defines thin backwards-compatible re-export facades at legacy module paths so existing imports continue working, and establishes a safe Git/backup checkpoint before any Phase 2 file edits occur.

---

## User Stories

1. As a Lead Maintainer, I want a clear top-level map of every directory in the workspace, so that I can immediately distinguish active source code from reference project files, external C source trees, presentations, agent skills, caches, and simulation outputs.
2. As a Lead Maintainer, I want Phase 1 to produce a full analysis and reorganization blueprint without modifying any existing engine or UI source code, so that I can review and approve the target architecture before any risky file moves occur.
3. As a Water Systems Engineer, I want every module, class, and function categorized first by engineering domain and capability, so that I can locate all hydraulics, zoning, PRV calibration, N-1 reliability, drainage, and reporting code by subject matter.
4. As a Software Architect, I want every cataloged code unit also tagged with its software architecture layer, so that I can separate pure domain computation from external I/O adapters, CLI orchestrators, UI presentation code, tests, and runtime binaries.
5. As a UI Developer, I want every major procedural section, tab, stage, sidebar panel, and visualization block inside the Streamlit studio script mapped with exact line ranges, so that I can see how the 4,700+ lines of top-level UI script are structured and where UI responsibilities belong.
6. As a Hydraulic Modeler, I want an exhaustive index of all 49 top-level functions in the hydraulics sizing monolith with line bounds and purpose summaries, so that I know which functions belong to demographics, tank sizing, pipe sizing, GIS loading, DEM sampling, discretization, or N-1 reliability.
7. As a Hydraulic Modeler, I want an exhaustive index of all 57 top-level functions in the spatial data acquisition monolith with line bounds and purpose summaries, so that I can separate online OSM/Geofabrik/DEM fetching and file parsing from UI-specific state helpers.
8. As a QA/Audit Reviewer, I want a sortable and filterable CSV catalog covering every module, class, top-level function, UI section, and supporting asset, so that I can audit coverage, filter by domain or layer, and verify symbol counts programmatically.
9. As a Software Architect, I want an explicit dependency graph showing how the Streamlit studio, CLI engine, Module A components, Module B drainage components, and solver DLL/C-header bindings import and call one another, so that Phase 2 module splits avoid circular imports.
10. As a Lead Maintainer, I want all duplicated spatial/GIS, GeoTIFF DEM sampling, CRS/UTM transformation, and network discretization functions across the UI acquisition module and the core hydraulics module explicitly identified side-by-side, so that Phase 2 can consolidate them into a single source of truth.
11. As a UI Developer, I want a clear diagnostic of the missing Google Earth KMZ exporter import inside the Streamlit app, so that I know whether to restore the module, relocate it, or cleanly guard/remove the broken import in Phase 2.
12. As a Software Architect, I want an explicit analysis of the naming collision between the solver backends Python module and the solver backends stub directory, so that Python module resolution ambiguity is cleanly resolved in the Phase 2 layout.
13. As a Lead Maintainer, I want duplicate studio launcher scripts and scattered utility scripts documented in the health audit, so that we can standardize on a single canonical entry point.
14. As a QA/Audit Reviewer, I want potentially dead, unused, or superseded top-level functions and orphaned artifacts flagged across both the core engine and UI codebases, so that Phase 2 does not carry dead weight into new submodules.
15. As a Lead Maintainer, I want an audit of runtime artifacts—accumulated simulation run folders, upload sessions, OSM JSON caches, and large regional Geofabrik PBF extracts—so that source directories can be kept clean and excluded from version control.
16. As a Software Architect, I want the Phase 2 blueprint to keep the core headless engine and the Streamlit UI studio as separate sibling packages, so that CLI/automated engineering runs never depend on Streamlit or browser libraries.
17. As a Water Systems Engineer, I want the Phase 2 blueprint to consolidate non-UI GIS, DEM sampling, OSM extraction, and structured file-parsing logic out of the UI layer into dedicated core-engine submodules, so that both CLI workflows and the UI studio share identical, tested spatial pipelines.
18. As a Future Refactoring Agent, I want an exact symbol-by-symbol split mapping for each oversized monolith (hydraulics sizing, spatial data acquisition, Streamlit studio app, report builder, network remediator), so that every function and UI section has an unambiguous target submodule destination.
19. As a Hydraulic Modeler, I want the Phase 2 blueprint to preserve thin backwards-compatible facades and re-exports at original top-level module paths, so that existing CLI commands, YAML workflows, external scripts, and test imports continue working without immediate breakage.
20. As a Lead Maintainer, I want a clear map of bundled EPANET 2.2 and EPA SWMM 5.2 runtime DLLs, C headers, provenance metadata, and auto-generated C-API stubs, so that solver version verification remains intact after reorganization.
21. As a Drainage Engineer, I want Module B (drainage hydrology, collector network design, SWMM drainage runner, drainage reporting, and drainage config template) cleanly categorized alongside Module A, so that integrated water cycle A-to-B interfaces are transparent.
22. As a QA/Audit Reviewer, I want all configuration templates, regulatory standards definitions, and test suites cataloged and mapped to the modules they govern or verify, so that no supporting asset is orphaned during Phase 2 restructuring.
23. As a Lead Maintainer, I want the Phase 2 migration roadmap to include a mandatory pre-refactor safety step (initializing Git with proper ignore rules or creating a verified snapshot backup), so that no code is moved without rollback protection.
24. As a Future Refactoring Agent, I want the Phase 2 migration roadmap ordered into incremental, independently verifiable milestones (safety checkpoint, GIS consolidation, core engine split, UI split, facade verification), so that regressions can be isolated immediately.
25. As a Lead Maintainer, I want all Phase 1 static AST inspection scripts and verification checks to run exclusively through the isolated UI virtual environment interpreter with bytecode writing disabled, so that the locked environment and the pure core engine directory remain completely unpolluted by stray cache files.
26. As a Lead Maintainer, I want Phase 1 to refrain from running existing pytest suites or modifying any locked dependency files, so that Phase 1 remains purely static, fast, and non-invasive.
27. As a QA/Audit Reviewer, I want every claim, line range, symbol count, and anomaly in the audit documents to be statically verifiable directly against the on-disk source tree, so that the blueprint can be trusted as an authoritative baseline for Phase 2.

---

## Implementation Decisions

1. **Phased Execution Gate:**
   - Work is divided into two strictly separated phases: **Phase 1 (Analysis, Categorization & Blueprint)** and **Phase 2 (Physical Refactoring & Verification)**.
   - Phase 1 is strictly read-only with respect to all existing engine and UI code, configuration templates, launchers, binaries, and tests. No existing source file may be edited, split, renamed, or moved until the user reviews and approves the Phase 2 blueprint.

2. **Workspace Coverage Boundary:**
   - **Deep Static Coverage:** Every source module, test suite, configuration template, regulatory standards store, launcher script, and bundled solver binary/header asset belonging to the core engineering engine (Module A Pressurized WDS, Module B Drainage Collector, solver backends) and the Streamlit UI studio.
   - **High-Level Contextual Map:** Top-level summary (purpose, contents category, size/role, retention or ignore guidance) for surrounding workspace directories covering project reference files and reports, external EPANET/SWMM C source trees, lecture presentations, agent skills, OSM caches, and historical simulation run directories.

3. **Two-Axis Categorization Taxonomy:**
   - Every code unit (module, class, top-level function, procedural UI section, and supporting asset) is classified primarily by **Engineering Domain / Capability**:
     - Spatial Acquisition, CRS/UTM & DEM Terrain
     - Demographics, Demand Allocation & Diurnal Patterns
     - Hydraulic Sizing, Tank Geometry & Network Synthesis
     - Network Topology, N-1 Reliability & Isolation Valves
     - Elevation Zoning, Remediation & PRV Calibration
     - Solver Backends, C-API Bindings & Dual-Engine Verification
     - Module B Drainage Collector (Hydrology, Sizing, SWMM Runner, Reporting)
     - QA/QC Auditing & Multi-Format Technical Reporting
     - UI Session State, Configuration Builders & Readiness Gates
     - UI Visualization, Interactive Maps & Studio Tabs
     - CLI Entry Points, Launchers & Utilities
     - Automated Verification & Test Suites
   - Every code unit is secondarily tagged with one **Software Architecture Layer**:
     - `Core Engine` (pure headless hydraulic, hydrological, topological, or sizing computation)
     - `External Adapter / I/O` (DLL bindings, GIS/DEM/OSM readers, file parsers, report writers, network I/O)
     - `Orchestrator / CLI` (end-to-end pipeline coordination, interactive intake wizards, CLI drivers)
     - `UI Presentation` (Streamlit widgets, session state synchronization, Plotly/Altair figures, layout tabs)
     - `Test` (unit, integration, and regression verification suites)
     - `Runtime Asset` (DLLs, C headers, configuration templates, standards metadata, launchers)

4. **Audit Deliverable Suite Structure:**
   - Phase 1 outputs are grouped in a dedicated codebase audit documentation set containing three focused Markdown documents plus one machine-readable CSV table:
     1. **Workspace & Architecture Audit:** Top-level workspace map, system architecture overview, internal/cross-folder dependency graph, and code-health & anomaly audit (duplications, missing imports, naming collisions, duplicate launchers, unused symbols, runtime clutter).
     2. **Exhaustive Function & UI Catalog:** Complete categorized inventory of every module, class, top-level function, procedural UI section, and supporting asset with exact line ranges, line counts, domain category, software layer, and concise responsibility description.
     3. **Phase 2 Reorganization Blueprint:** Proposed sibling directory hierarchy, symbol-by-symbol decomposition tables for every oversized monolith, plan for consolidating non-UI GIS/DEM/parser logic from the UI layer into the core engine, backwards-compatible facade design, and step-by-step safe migration roadmap (beginning with version-control/backup initialization).
     4. **Sortable Machine-Readable Catalog (CSV):** Flat tabular export indexing every cataloged symbol and UI section across the engine and UI codebases.

5. **CSV Catalog Schema Contract:**
   - Every row in the sortable CSV catalog must conform to a uniform schema containing:
     - `component_area` (Core Engine vs. UI Studio)
     - `module_name` (logical module identifier)
     - `symbol_or_section_name` (class name, function name, procedural UI section title, or asset label)
     - `kind` (`module`, `class`, `function`, `ui_section`, `asset`)
     - `start_line` (1-based integer start line, or zero/blank for non-line assets)
     - `end_line` (1-based integer end line)
     - `line_count` (integer span)
     - `domain_category` (one of the canonical engineering domain categories)
     - `software_layer` (one of the six canonical software layers)
     - `proposed_target_submodule` (target logical destination in the Phase 2 architecture)
     - `notes_and_flags` (duplication markers, dead-code suspects, anomaly tags, or facade notes)

6. **Target Architectural Boundary (Phase 2 Blueprint):**
   - Preserve the core engineering engine and the Streamlit graphical studio as **two distinct sibling top-level areas** rather than merging them into a single coupled package.
   - Enforce a strict **headless core invariant**: zero Streamlit or UI presentation imports anywhere inside the core engine, keeping CLI and automated batch workflows independent of GUI dependencies.
   - Propose **consolidating non-UI spatial, GIS, GeoTIFF DEM sampling, CRS/UTM transformation, OSM extraction, and structured file-parsing logic** currently housed in the UI acquisition module into dedicated core-engine spatial/adapter submodules, eliminating duplicated logic between the UI acquisition layer and core hydraulics sizing while keeping UI-only state/map-click selection adapters in the UI layer.

7. **Backwards-Compatibility Facade Strategy (Phase 2 Blueprint):**
   - When oversized modules are decomposed into focused submodules in Phase 2, retain **thin compatibility facade modules** at the original top-level import paths.
   - Each facade re-exports the historical public functions, classes, and constants from the new categorized submodules, preserving compatibility for existing CLI commands, UI imports, test suites, and external automation scripts during incremental migration.

8. **Static Analysis & Environment Hygiene Rules:**
   - Perform all AST inspection, symbol enumeration, import-graph extraction, and static contract checks using the isolated UI virtual environment Python interpreter.
   - Never modify global Python environments or upgrade pinned dependencies.
   - Invoke all Phase 1 analysis scripts with bytecode generation disabled (`dont_write_bytecode`) so that zero bytecode cache directories or compiled artifacts are written inside the pure core engine directory.
   - Do not execute test suites or hydraulic solvers during Phase 1.

9. **Pre-Refactor Safety Checkpoint (Phase 2 Blueprint):**
   - Because no version control repository currently exists in the workspace, the Phase 2 blueprint must place **Git repository initialization** (paired with explicit ignore patterns for virtual environments, bytecode caches, large regional PBF caches, and ephemeral simulation run folders) or an equivalent verified archive snapshot as the mandatory first gate before any Phase 2 file edit or move.

---

## Testing Decisions

### Core Testing Principle
Verification checks **only external observable artifacts and contracts** against the actual on-disk source tree—never internal helper details of the AST inspection scripts used to compile the audit.

### Approved High-Level Verification Seam (Phase 1)
Phase 1 uses **one single static verification seam**: **Generated Audit Deliverables vs. On-Disk Source Tree (Static Artifact Contract Verification)**, executed with the locked virtual environment interpreter in bytecode-free mode:

1. **AST Completeness & Line-Range Validity:**
   - Parse every Python source file in the core engine and UI studio via Python's AST and verify that 100% of modules, classes, and top-level functions appear in the machine-readable CSV catalog and the Exhaustive Catalog Markdown document with accurate `start_line`, `end_line`, `line_count`, `domain_category`, and `software_layer` values (zero omitted symbols, zero phantom symbols).
   - Verify that procedural top-level UI sections in the Streamlit studio script map cleanly to non-overlapping, valid line spans covering the script body.
2. **Schema & Cross-Document Consistency:**
   - Parse the generated CSV catalog and assert that all required columns exist and contain valid non-empty classifications.
   - Verify that aggregate file counts, class counts, function counts, and UI section counts reported in the Architecture Audit and Catalog Markdown documents match the CSV catalog totals.
3. **Anomaly Grounding & Blueprint Completeness:**
   - Verify that every diagnostic finding documented in the Architecture Audit (missing KMZ exporter import, solver-backends module-versus-directory collision, duplicated spatial/DEM/CRS helpers, duplicate batch launchers, and runtime cache/run clutter) corresponds directly to verified on-disk evidence.
   - Verify that every symbol inside the oversized monoliths has an explicit `proposed_target_submodule` assignment and compatibility-facade mapping in the Phase 2 Reorganization Blueprint.
4. **Zero-Mutation, No-Pytest & Zero-Stray-Cache Invariants:**
   - Verify that zero files in `WDS_Package_v2/` or `WDS_UI/` were created, modified, renamed, or deleted during Phase 1.
   - Verify that zero `__pycache__` or `.pyc` artifacts exist inside `WDS_Package_v2/`.
   - Confirm no `pytest` suites were executed during Phase 1.

### Prior Art in the Codebase (Deferred to Phase 2)
The workspace already contains three substantial automated test suites:
- Module A generalization and hydraulic/remediation verification tests (`WDS_Package_v2/tests/test_section1a_generalization.py`, ~1,849 lines)
- Module B drainage engine tests (`WDS_Package_v2/tests/test_drainage_engine.py`, ~438 lines)
- UI studio and spatial acquisition integration tests (`WDS_UI/tests/test_ui_and_acquisition.py`, ~2,430 lines)

Per user direction, these suites are **not executed in Phase 1**; they represent the established prior art and primary behavioral regression seam for **Phase 2** once the approved reorganization blueprint is implemented.

---

## Out of Scope

- **Modifying, splitting, renaming, or moving** any existing source code, configuration templates, launchers, binaries, or tests inside `WDS_Package_v2/` or `WDS_UI/` (all physical code changes belong to Phase 2 after blueprint approval).
- **Running `pytest` suites** or executing live EPANET 2.2 / EPA SWMM 5.2 simulations during Phase 1.
- **Fixing discovered defects during Phase 1** (such as resolving the missing `export_altofonte_kmz` import, resolving the `solver_backends` naming collision, removing duplicate launchers, or cleaning up `workspace_runs/`); Phase 1 records and plans their remediation only.
- **Deep line-by-line or function-level auditing** of non-code reference directories (`Project files/`, `Presentations/`, `external_sources/`, `.agents/`, `workspace_runs/`, `.osm_cache/`), which receive a high-level top-level map only.
- **Modifying global Python installations or upgrading pinned packages** in locked requirement files.
- **Initializing Git or publishing to an external issue tracker** during Phase 1.

---

## Further Notes

- **Locked Interpreter & Purity Rules:** All Python invocations for Phase 1 inspection and verification—and for future Phase 2 testing—must strictly use `WDS_UI\.venv\Scripts\python.exe` (with `-B` / `sys.dont_write_bytecode = True` to guarantee zero stray `__pycache__` or `.pyc` clutter inside `WDS_Package_v2/`), and must never alter global Python or upgrade packages pinned in `WDS_UI\requirements_locked.txt`.
- **Domain Vocabulary:** Throughout the audit and blueprint, adhere to the project's established terminology: *Module A* (Pressurized WDS), *Module B* (Stormwater & Sanitary Drainage Collector), *Source-Bound C-API Bindings* (EPANET 2.2 and EPA SWMM 5.2 DLLs paired with local C headers), *4-Stage Engineering Sequence* (CRS/GIS Intake → OSM/DEM Refinement → Demand Allocation & Initial Sizing → EPANET/Zoning/PRV Calibration/SWMM Cross-Verification/QA-QC), and *WDS Studio* (the Streamlit UI).
- **Next Step:** Once this spec is reviewed, executing **Phase 1** will generate the `docs/codebase_audit/` deliverables (`01_WORKSPACE_AND_ARCHITECTURE.md`, `02_FUNCTION_AND_UI_CATALOG.md`, `03_REORGANIZATION_BLUEPRINT.md`, and `code_catalog.csv`) and verify them against the single static artifact contract seam.
