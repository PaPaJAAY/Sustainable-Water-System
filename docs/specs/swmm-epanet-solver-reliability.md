# Spec: EPA SWMM 5.2 & EPANET 2.2 Solver Reliability and Hydraulic Graph Consolidation

> **Status:** Local technical specification (`ready-for-agent` equivalent; saved locally because no external issue tracker is configured)  
> **Scope:** Harden the headless core solver runtime, provenance verification, report parsing, and active-link hydraulic graph layer inside `WDS_Package_v2/` (Candidates #2 and #4) while leaving `WDS_UI/` and `WDS_UI/requirements_locked.txt` completely untouched, preserving zero stray `__pycache__`/`.pyc` artifacts and all `94` existing tests via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`.

---

## Problem Statement

Running hydraulic verification across pressurized water distribution systems (Module A) and free-surface urban drainage collectors (Module B) currently suffers from duplicated solver wrappers, silently bypassed version verification, inconsistent report parsers, scattered solver file I/O, and an active-link graph bug that can corrupt longitudinal hydraulic grade line (HGL) profiles:

1. **Duplicated EPA SWMM 5.2 Runtime Wrappers & Missing Thread Safety:** Pressurized dynamic-wave cross-verification and free-surface drainage verification each maintain separate C-DLL discovery logic, separate module-level DLL handle caches, and separate PySWMM fallbacks. The core pressurized SWMM wrapper executes global-state native library calls without a mutex lock and leaves several native C function signatures untyped, while the drainage wrapper carries its own lock and separate `ctypes` setup.
2. **Broken `consts.h` Version Verification (False-Positive `version_verified`):** The drainage SWMM header parser looks exclusively for `MAJORVERSION`, `MINORVERSION`, and `RELEASE` macros, which do not exist in EPA SWMM 5.2's `consts.h` (which defines `#define VERSION 52004`). As a result, `header_version_code` is always `None` in drainage provenance, and both SWMM backends treat a missing header version or an unverified PySWMM fallback as `version_verified = True`—masking potential binary/header version mismatches.
3. **Three Fragmented SWMM Report Parsers with Silent `0.0%` Continuity Masking:** SWMM `.rpt` parsing is duplicated across the pressurized PySWMM fallback, the QA/QC continuity auditor, and the drainage report parser. One parser matches errors with a broad substring check prone to false positives, and all three silently default continuity error to `0.0%` when the continuity block is absent from a truncated or failed simulation report.
4. **HGL Profile Tracing Ignores `CLOSED` Links:** Longitudinal WDS HGL profile construction builds an unweighted-status adjacency graph over all pipes, valves, and pumps without checking whether a link is `CLOSED`. On zoned networks with closed inter-zone isolation pipes or N-1 contingency models with broken/closed pipes, the shortest-path tracer can route directly across a closed boundary link—bypassing pressure-reducing valves (PRVs) and generating physically impossible HGL profiles.
5. **Fragmented Hydraulic Graph Builders & Scattered EPANET `.inp`/`.rpt` I/O:** Three separate core modules construct open-link adjacency graphs with subtly inconsistent status filtering (for example, closed valves are filtered in N-1 reliability analysis, omitted in directed topology auditing, and completely ignored in HGL profiling). Likewise, four separate core call sites manually repeat `.inp` serialization, EPANET execution, `.rpt` parsing, and temporary artifact handling instead of calling one cohesive solve interface.

---

## Solution

Consolidate native EPA SWMM 5.2 execution, C-header version verification, and `.rpt` parsing into one thread-safe headless SWMM runtime module, and deepen the headless EPANET backend and hydraulic graph layer so every core workflow shares one `solve_model()` seam and one status-aware `HydraulicGraph` abstraction—with zero changes to `WDS_UI/`:

1. **Unified, Thread-Safe EPA SWMM 5.2 Solver & Honest Provenance Verification:** Unify native `swmm5.dll` binding, DLL caching, complete `ctypes` function signatures, process-wide call locking, and PySWMM fallback inside the core SWMM backend, exposing a reusable `run_inp()` entry point for both pressurized cross-verification and free-surface drainage runs. Keep the legacy drainage backend class as a thin compatibility adapter delegating to the unified core backend. Fix C-header parsing and runtime version verification so `version_verified` is `True` only when both the parsed `consts.h` `VERSION` macro and the bound runtime version code exist and match identically.
2. **Single Authoritative SWMM `.rpt` Parser:** Replace the three separate regex parsers with one canonical SWMM report parser in the core solvers layer that extracts flow-routing continuity error, explicit presence flags (never silently equating a missing continuity section to `0.0%`), structured `ERROR <code >:` diagnostics, node flooding summaries, and link flow summaries. Delegate existing QA/QC and drainage report parser entry points to this single implementation.
3. **Status-Aware Shared `HydraulicGraph` & `CLOSED`-Link HGL Fix:** Introduce a single reusable hydraulic graph abstraction inside the core engine that encodes active/open connectivity across pipes, pumps, and valves—strictly excluding `CLOSED` links (pipes, valves, pumps, and `[STATUS]` overrides), respecting check-valve (`CV`) and PRV directionality when directed mode is requested, and supporting optional PRV exclusion and single-link closure for bypass and N-1 contingency analyses. Wire longitudinal HGL profiling, topology/bypass auditing, and N-1 Tarjan/reachability analysis through this shared graph so HGL traces never traverse closed links.
4. **Cohesive `EpanetBackend.solve_model()` Seam:** Deepen the headless EPANET backend with a `solve_model()` interface that serializes an in-memory network dictionary to `.inp`, executes EPANET 2.2 (with `.bin` cleanup), parses the `.rpt` report, and returns the structured solve result (`parsed`, `inp_path`, `rpt_path`) in one call. Migrate pipeline orchestration, PRV calibration (including rollback), and N-1 contingency PDA execution onto `solve_model()`, while preserving the lower-level `run_inp()`, `write_epanet_inp()`, and `parse_epanet_rpt()` entry points for backwards compatibility.

---

## User Stories

1. As a Hydraulic Modeler running Module A and Module B sequentially or concurrently, I want all native EPA SWMM 5.2 calls to share one thread-safe library binding and call lock, so that global C library state is never corrupted by parallel or back-to-back invocations.
2. As a QA/Audit Reviewer inspecting solver provenance metadata, I want `version_verified` to be `True` only when the bound SWMM runtime version code matches the `VERSION` macro parsed from local `consts.h` (e.g., `52004`), so that missing headers or mismatched binaries never produce false-positive verification badges.
3. As a Drainage Engineer, I want drainage SWMM provenance to report the exact parsed header version code (`52004`) and human-readable version string (`5.2.4`) alongside the runtime DLL version, so that Module B audit trails match Module A provenance fidelity.
4. As a Developer maintaining the SWMM C binding, I want all invoked native `swmm5.dll` functions (`swmm_open`, `swmm_start`, `swmm_step`, `swmm_stride`, `swmm_end`, `swmm_report`, `swmm_close`, `swmm_getIndex`, `swmm_getValue`, `swmm_getMassBalErr`, `swmm_getVersion`, `swmm_getError`, `swmm_run`) to have explicit argument and return type declarations in one place, so that pointer truncation or ABI mismatches on 64-bit platforms cannot occur silently.
5. As a QA/Audit Reviewer, I want one canonical SWMM `.rpt` parser shared by pressurized cross-verification, QA/QC auditing, and drainage verification, so that continuity errors, fatal `ERROR <code >:` diagnostics, node flooding, and link flow summaries are interpreted identically across the entire engine.
6. As a Hydraulic Modeler, I want a truncated or crashed SWMM `.rpt` file missing its Flow Routing Continuity section to be flagged explicitly rather than silently reporting `0.0%` continuity error, so that failed SWMM runs can never pass continuity gates by accident.
7. As a QA/Audit Reviewer, I want SWMM error extraction to match structured `ERROR <digits>:` report lines rather than arbitrary `"ERROR "` substrings, so that legitimate notes or element identifiers containing the word `"error"` do not trigger spurious audit failures.
8. As a Municipal Water Engineer reviewing longitudinal WDS HGL profiles, I want HGL path tracing to ignore `CLOSED` pipes, `CLOSED` valves, and `CLOSED` pumps (including `[STATUS]` overrides), so that plotted grade lines follow the actual open hydraulic path through active PRVs rather than jumping across closed zone-boundary links.
9. As a Hydraulic Modeler running elevation zoning and multi-hop cross-zone bypass audits, I want directed topology validation and bypass checks to respect `CLOSED` status uniformly across pipes, pumps, and valves (not just pipes and pumps), so that intentionally closed isolation valves are never falsely flagged as open bypasses.
10. As a Reliability Engineer running N-1 pipe breakage contingency audits, I want Tarjan SPOF bridge detection, isolation valve planning, and broken-pipe reachability checks to use the exact same active-link graph rules as topology validation and HGL profiling, so that connectivity conclusions never diverge between modules.
11. As a Developer maintaining PRV calibration, pipeline orchestration, and N-1 PDA contingency sweeps, I want to invoke a single `solve_model()` method on the EPANET backend instead of manually writing `.inp` files, running the binary, cleaning `.bin` outputs, and parsing `.rpt` files at each call site, so that solver I/O error handling and artifact naming stay consistent everywhere.
12. As a Calibration Maintainer, I want PRV calibration rollback to re-materialize and verify the best candidate cleanly through `solve_model()`, so that archived `Remediated_Peak` and `Remediated_Min` reports are guaranteed to match the returned parsed results.
13. As a Reliability Engineer running N-1 PDA contingencies, I want EPANET PDA execution to delegate file serialization, execution, and parsing to `solve_model()` while preserving the pure-Python Wagner PDA fallback whenever no EPANET backend is supplied or a scenario fails to converge, so that contingency evaluation remains resilient and concise.
14. As an Existing Workflow Maintainer, I want legacy facade entry points (`solver_backends`, `qa_qc_auditor`, `drainage.LocalSwmmDrainageBackend`, `parse_swmm_rpt_continuity`, `parse_drainage_swmm_rpt`, `EpanetBackend.run_inp`, `write_epanet_inp`, `parse_epanet_rpt`) to remain backwards-compatible, so that existing CLI scripts, external callers, and all `94` existing tests keep passing without modification.
15. As a Lead Maintainer, I want `WDS_UI/` and `WDS_UI/requirements_locked.txt` to remain completely untouched, and `WDS_Package_v2/` to remain 100% headless with zero Streamlit/Plotly imports and zero `__pycache__`/`.pyc` artifacts, so that core reliability upgrades stay isolated behind the existing core–UI seam.
16. As a Developer, I want fast, deterministic in-process unit tests covering SWMM version verification (matching, mismatched, missing header, and PySWMM fallback), unified SWMM `.rpt` parsing (healthy, flooded, errored, and truncated missing-continuity reports), `CLOSED`-link exclusion in HGL profiling and topology/reliability graphs, and `EpanetBackend.solve_model()` round-trips, so that solver regressions are caught immediately.

---

## Implementation Decisions

1. **Unified Thread-Safe SWMM Runtime Interface & Honest Version Provenance:**
   - Consolidate native EPA SWMM 5.2 binary discovery, DLL directory registration, handle caching, complete `ctypes` ABI signature setup, and a process-wide reentrant/mutex call lock inside the core SWMM backend module.
   - Add a general-purpose `run_inp(inp_path, rpt_path, out_path)` method on the core SWMM backend supporting both native `swmm5.dll` step execution (under the call lock, checking non-zero return codes with decoded `swmm_getError` messages and always closing the handle in `finally`) and PySWMM fallback.
   - Guard pressurized cross-verification DLL execution (`swmm_open` through `swmm_close`) under the exact same process-wide SWMM call lock so Module A and Module B cannot interleave global C state.
   - Refactor the core SWMM source-provenance header parser to recognize `#define VERSION <int>` as the primary EPA SWMM 5.2 version macro (with secondary support for `MAJORVERSION`/`MINORVERSION`/`RELEASE` if present in another source tree) and decode five-digit version codes (such as `52004`) consistently into `"<major>.<minor>.<patch>"` (`"5.2.4"`).
   - Enforce strict version verification semantics in both SWMM and EPANET provenance binding: `version_verified` is `True` if and only if both `header_version_code` and `runtime_version_code` are known integers and equal (`int(runtime_version_code) == int(header_version_code)`). When local headers are absent (`header_version_code is None`) or when running via a fallback toolkit whose runtime C version cannot be queried and matched against `consts.h`, `version_verified` must be `False` (never rubber-stamped `True`).
   - Refactor the drainage SWMM backend class into a thin compatibility adapter that composes/delegates to the unified core SWMM backend and canonical provenance parser while preserving its historical attributes (`ext_root`, `meta`, `active_backend`, `active_binary_path`, `runtime_version_code`, `version_verified`) and `run_inp()` method signature.

2. **Canonical SWMM Report Parser:**
   - Implement a single authoritative SWMM `.rpt` parser in the core solvers package returning a structured dictionary with:
     - `continuity_error_pct`: parsed float when present, or `None` when the Flow Routing Continuity section is absent,
     - `continuity_found`: explicit boolean indicating whether the continuity block was actually found in the report,
     - `errors`: list of structured `ERROR <digits>:` diagnostic lines (using word-boundary regex matching rather than loose substring search),
     - `flooded_nodes`: structured list of flooded node records (`node_id`, `hours_flooded`, `max_rate_lps`), and
     - `link_summary`: structured list of link flow summary records (`link_id`, `type`, `max_flow_lps`, `max_velocity_mps`, `max_over_full_flow`, `max_over_full_depth`).
   - Route the pressurized PySWMM fallback, the QA/QC continuity auditor (`parse_swmm_rpt_continuity`), and the drainage report parser (`parse_drainage_swmm_rpt`) through this single parser.
   - Enforce fail-closed continuity gating in both Module A QA/QC auditing and Module B drainage verification: when `continuity_found` is `False` (or `continuity_error_pct` is `None` or non-finite), continuity pass must evaluate to `False` rather than silently defaulting to `0.0%` and passing. Preserve consistent boundary comparison (`abs(err) <= tol_pct` or documented strictness) and ensure `overall_pass` / `swmm_continuity_pass` never pass on missing continuity data or non-empty `errors`.

3. **Shared Status-Aware `HydraulicGraph` Abstraction & `CLOSED`-Link Fix:**
   - Introduce a cohesive, headless `HydraulicGraph` helper module inside the core engine (accessible without circular imports from remediation, hydraulics, and reporting) that builds normalized adjacency representations directly from an EPANET network dictionary (`pipes`, `pumps`, `valves`, and optional `status` overrides).
   - Establish one canonical active-link filter rule:
     - Resolve effective link status from both inline element attributes (`pipe["status"]`, `valve["status"]`, `"CLOSED"` token in `pump["params"]`) and any explicit `[STATUS]` section overrides in the model dictionary.
     - Exclude any pipe, pump, or valve whose effective status is `CLOSED`, plus any explicitly excluded link ID (`exclude_link_id` for N-1 contingency closure).
     - Support both directed mode (pipes bidirectional unless `CV`, pumps `node1 -> node2`, PRVs `node1 -> node2` unless `exclude_prvs=True`, directional non-PRV valves `PSV`/`PBV`/`FCV` forward-only, bidirectional `TCV`/`GPV`, while collecting non-PRV unverifiable links for bypass auditing) and undirected mode (with optional edge length weights for shortest-path HGL tracing and unweighted adjacency for Tarjan bridge detection / BFS reachability).
     - Provide reusable BFS reachability and Dijkstra weighted shortest-path helpers on the shared graph.
   - Wire three core consumers to this single `HydraulicGraph` seam:
     - **Longitudinal WDS HGL Profiling:** Replace its ad-hoc undirected graph with the shared active-link weighted graph so `CLOSED` pipes, valves, and pumps are never traversed when tracing Source/Tank -> PRVs -> critical user node. (Preserve PRV step detection and existing output schema identically.)
     - **Topology Validation & Multi-Hop Cross-Zone Bypass Auditing:** Delegate open-flow directed adjacency construction to the shared graph (fixing the gap where `CLOSED` valves were not previously filtered).
     - **N-1 Reliability Analysis:** Delegate active undirected link construction and BFS reachability to the shared graph.

4. **Cohesive `EpanetBackend.solve_model()` Seam:**
   - Add a high-level `solve_model(model, work_dir, stem, *, keep_files=True)` method to the core EPANET backend that:
     - ensures `work_dir` exists (or uses a managed temporary directory when `keep_files=False` / `work_dir is None`),
     - writes `<stem>.inp` via the core EPANET writer,
     - executes EPANET 2.2 via `run_inp()` (removing transient `.bin` artifacts),
     - parses `<stem>.rpt` via the core EPANET report parser, and
     - returns a standard dictionary payload `{"parsed": parsed_rpt, "inp_path": inp_path, "rpt_path": rpt_path}` (cleaning up temporary files when `keep_files=False`).
   - Protect native `ctypes` EPANET execution cleanly if needed (using the project-handle API `EN_createproject` / `EN_runproject` / `EN_deleteproject` where available, and serializing legacy global-handle `ENepanet` calls under a lock).
   - Migrate all core EPANET scenario callers onto `solve_model()`:
     - Module A pipeline orchestration (`Baseline` and `Remediated_EPS` runs),
     - Closed-loop PRV calibration (iteration runs and best-candidate rollback re-materialization, replacing the local `_run_model` helper and duplicate rollback `write_epanet_inp`/`run_inp` lines), and
     - N-1 reliability PDA contingency runs (replacing manual `write_epanet_inp` / `run_inp` / `parse_epanet_rpt` calls while preserving the Wagner PDA fallback on exception or empty blocks).
   - Keep `EpanetBackend.run_inp()`, `write_epanet_inp()`, `parse_epanet_rpt()`, and all historical facade re-exports intact for backwards compatibility.

5. **Strict Boundary & Purity Invariants:**
   - Zero edits to `WDS_UI/` or `WDS_UI/requirements_locked.txt`.
   - Zero new third-party dependencies (Python stdlib + existing locked binaries/packages only).
   - Zero circular imports among `solvers`, `hydraulics`, `remediation`, `drainage`, and `reporting`.

---

## Testing Decisions

### Core Testing Principle
Verify **observable external behavior across the deepest public seams** (unified SWMM runtime & provenance, canonical SWMM `.rpt` parser, shared `HydraulicGraph` / HGL profile tracing, and `EpanetBackend.solve_model()`), rather than testing private helper internals. Existing full-pipeline and architecture tests must continue passing unchanged.

### Approved Verification Seams

1. **Primary Seam — Direct Headless Engine Unit & Integration Tests (`WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`):**
   - **SWMM Version Provenance & Unified Runtime:**
     - Verify `parse_swmm_sources` extracts `header_version_code == 52004` and `header_version_str == "5.2.4"` from bundled `consts.h`.
     - Verify both core `SwmmBackend` and compatibility adapter `LocalSwmmDrainageBackend` report `header_version_code == 52004`, `runtime_version_code == 52004`, and `version_verified is True` against bundled `swmm5.dll`, share the same cached library binding, and execute `run_inp()` cleanly on a minimal SWMM model.
     - Verify honest failure semantics: when `header_version_code` is `None` or mismatches the runtime version code (e.g., mocked `52003` vs `52004`), `version_verified` is `False` (never rubber-stamped `True`).
   - **Canonical SWMM `.rpt` Parser & Fail-Closed Continuity:**
     - Verify healthy SWMM `.rpt` parsing extracts exact continuity error (`continuity_found is True`), flooded nodes, link flow summaries, and zero errors.
     - Verify structured `ERROR 200:` lines are captured while benign text containing the word `"error"` is ignored.
     - Verify truncated/corrupted `.rpt` files missing the Flow Routing Continuity block report `continuity_found is False`, `continuity_error_pct is None`, and fail continuity/overall QA gates (`swmm_continuity_pass is False`, `overall_pass is False`) rather than silently passing with `0.0%`.
   - **Status-Aware `HydraulicGraph` & `CLOSED`-Link HGL Profile Fix:**
     - Construct a looped/zoned network where a direct short pipe from source to a low-elevation junction is `CLOSED` while the open hydraulic path routes through a PRV on a longer branch: verify `build_wds_hgl_profile` traces ONLY along open links through the PRV and never traverses the `CLOSED` pipe (including when closed via `[STATUS]` override or `CLOSED` valve/pump).
     - Verify `validate_network_topology` / `verify_zero_parallel_bypass` treat a `CLOSED` cross-zone valve as closed (no false bypass) and still catch genuinely open multi-hop bypasses.
     - Verify N-1 Tarjan bridge detection and reachability produce identical connectivity results through the shared graph.
   - **`EpanetBackend.solve_model()` Seam:**
     - Verify `solve_model()` writes `.inp`, executes EPANET 2.2, removes transient `.bin`, returns parsed node/link blocks plus file paths, and cleans up temporary artifacts when `keep_files=False`.
     - Verify `remediate_and_calibrate` (including rollback path) and `run_n_minus_1_reliability_audit` (with EPANET backend) execute through `solve_model()` with identical hydraulic outputs.
   - **Full Regression Parity (`94` Existing Tests):**
     - Run the complete existing test suite across `WDS_Package_v2/tests` and `WDS_UI/tests` via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider WDS_Package_v2/tests WDS_UI/tests` with zero regressions.

2. **Secondary Seam — Headless Purity & Zero-Cache Gate:**
   - AST scan confirming zero `streamlit`, `plotly`, or `WDS_UI` imports in any production module inside `WDS_Package_v2/` and in the new solver reliability test module.
   - Filesystem check confirming zero `__pycache__` directories or `.pyc` files inside `WDS_Package_v2/` and zero modifications to `WDS_UI/` or `WDS_UI/requirements_locked.txt`.

### Prior Art in the Codebase
- `WDS_Package_v2/tests/test_phase2_architecture.py` (bundled solver binary checks, headless import isolation, legacy facade parity)
- `WDS_Package_v2/tests/test_section1a_generalization.py` (`test_self_contained_solver_binaries_and_drainage_subpackage_inside_wds_package`, PRV calibration convergence/rollback, N-1 Tarjan/PDA tests)
- `WDS_Package_v2/tests/test_drainage_engine.py` (native EPA SWMM 5.2 drainage runner & continuity/flooding gates)
- `WDS_Package_v2/tests/test_project_configuration_and_readiness.py` (fast in-process headless interface test style from Candidate #1)

---

## Out of Scope

- **Any changes to `WDS_UI/`** (tabs, adapter, visualization, or `WDS_UI/requirements_locked.txt`).
- **Other ranked architecture candidates (`#3`, `#5`, `#6`, `#7`, `#8`)**: `WaterCycleRunner & RunArchive` extraction from UI Tabs 5–6, `SpatialIntakeWorkflow` extraction from Tab 1, breaking the `spatial <-> drainage` parser cycle, consolidating reservoir siting / WDS-to-drainage sync, and retiring top-level legacy facade shims (`solver_backends.py`, `qa_qc_auditor.py`, etc.).
- **Replacing EPANET 2.2 or EPA SWMM 5.2 C binaries** or compiling new native DLLs.
- **Running city-specific or Altofonte simulations.**

---

## Further Notes

- **Canonical Domain Glossary:** Follow [GLOSSARY.md](file:///C:/Users/javad/Desktop/Messina%20Materials/Sustainable_Water_System/GLOSSARY.md) (**Project Configuration**, **WDS Configuration**, **Drainage Configuration**, **Baseline Network**, **Readiness Evaluation**) across all new docstrings and interfaces.
- **Locked Interpreter & Purity Rule (`GEMINI.md`):** Execute all tests strictly via `WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`, never modifying global Python or `WDS_UI/requirements_locked.txt`, and keeping `WDS_Package_v2/` free of `__pycache__` and `.pyc` files.
- **Issue Tracker Note:** Saved locally at `docs/specs/swmm-epanet-solver-reliability.md` (matching `docs/specs/project-configuration-readiness-seam.md`); no external issue tracker is configured in this workspace.
- **Suggested Next Step:** Review the proposed testing seams and run `/mattpocock-skills:to-tickets` to slice this specification into ordered vertical-slice tickets under `.scratch/swmm-epanet-solver-reliability/issues/`.
