# Spec: WDS Studio UI/UX Redesign

> **Status:** Local technical specification (`ready-for-agent` equivalent; external issue tracker skipped by user request)  
> **Scope:** UI/UX redesign of WDS Studio (`WDS_UI/`) using native Streamlit `1.68` capabilities — zero edits inside `WDS_Package_v2/` and 100% preservation of all `74` existing tests (`48` core engine + `26` UI tests).

---

## Problem Statement

While WDS Studio already connects the full Module A (Pressurized WDS) and Module B (Urban Drainage Collector) engineering pipeline, an engineer starting a new project currently faces high cognitive load and visual clutter across every screen:

1. **Heavy Persistent Top Chrome:** Every view is pushed down by stacked bordered header containers (large subtitle, three status badges, a 5-column readiness wall, and a full-width workflow mode selector), while the sidebar repeats solver version status in a tall green banner.
2. **Mode-Blind Tab Navigation:** All six workflow tabs always render regardless of whether the engineer chose integrated full-cycle mode, WDS-only mode, or Drainage-only mode, forcing users to encounter irrelevant tabs and "switch mode" info banners.
3. **Severe Form Density & Flat Hierarchy:** Essential engineering parameters sit alongside cache settings, low-level overrides, citation builders, diagnostic previews, and schema jargon at the same top visual level—most acutely in project & GIS intake (over 60 input widgets and 35 alert banners) and source/tank/catalog setup (over 50 input widgets and 22 alerts).
4. **Duplicated Controls & Repetitive Validation Noise:** Tank siting controls and manual coordinates are duplicated across GIS intake and tank setup, readiness checks repeat across the header strip, inline tab banners, and the pre-flight gate, and `st.info` / `st.warning` callouts clutter calm reading flow.
5. **Developer Jargon in Engineering Copy:** Section headings, widget labels, and buttons expose internal YAML field keys, underscore names, and verbose Title Case strings rather than clear municipal engineering language with optional tooltips.
6. **Overwhelming Results Scroll:** Finished simulation results present nearly a thousand lines of linear tables, wide compliance matrices, nested expanders, and dual charts—burying primary deliverables (Google Earth `.kmz` and complete deliverables `.zip`) at the very bottom.

---

## Solution

Transform WDS Studio into a calm, executive-grade native Streamlit engineering workspace while keeping the single-page app architecture and `WDS_Package_v2/` completely untouched:

1. **Compact Single-Row Chrome & Purposeful Sidebar:** Replace the stacked header containers with a crisp single-row studio header containing the workflow mode control and compact inline readiness pills, and turn the sidebar into a focused project & workspace utility panel (compact solver status badge, YAML configuration upload & download, completed run selector, and template reset).
2. **Streamlined, Mode-Aware Top Tabs:** Keep fast 1-click top tabs with short sentence-case labels and Material Symbols icons, dynamically hiding WDS-only tabs in Drainage-only mode and hiding the Drainage tab in WDS-only mode so engineers see only the steps relevant to their chosen workflow.
3. **Consistent Progressive Disclosure Across Intake & Design:** Elevate the primary engineer workflow (quick-start online/demo/GIS intake, interactive terrain picker, resident/floating demand summary, single-tank supply & tank siting, IDF & collector DAG intake, regulatory preset & pre-flight Run trigger) while tucking secondary knobs (citation builders, Geofabrik/OSM cache settings, discretization tolerances, legacy `.inp` import, two-tank adduction, fire/emergency reserves, boundary heads, catalog diagnostics, custom standards CRUD, and N-1 advanced tuning) into clean collapsed expanders.
4. **Plain Sentence-Case Engineering Language & Calm Visual Hierarchy:** Rewrite shouty or jargon-heavy labels into concise sentence case with internal schema references placed in tooltips, enforce balanced `st.columns` / `st.grid` cards with equal-height bordered `st.metric` tiles, replace heavy `st.info` clutter with `st.caption` and `st.toast`, and add descriptive `alt` text on all charts and tables using native `.streamlit/config.toml` styling (zero custom CSS).
5. **Executive Results & Top-Pinned Exports:** Reorganize the results screen into a top executive compliance banner, equal-height KPI metric summary, top-pinned primary downloads (`.kmz` and complete `.zip`), and focused mode-aware sub-tabs (`Overview & scorecard`, `Hydraulics & profiles`, `Reliability (N-1)`, `Drainage (Module B)`, and `All exports & models`).

---

## User Stories

1. As a Municipal Water Engineer, I want a compact studio header with the execution mode selector and subtle inline readiness badges, so that primary engineering inputs start near the top of my screen without scrolling past heavy chrome.
2. As a Municipal Water Engineer, I want irrelevant tabs hidden automatically when I choose WDS-only or Drainage-only mode, so that I never waste time clicking into inactive modules or reading mode-mismatch banners.
3. As a Drainage Engineer running standalone Drainage mode, I want Module B hydrology, collector DAG, hydraulic criteria, and results tabs to work seamlessly even when WDS tabs are hidden, so that my workflow is short and uninterrupted.
4. As a First-Time User, I want configuration YAML import/export, reopening previous simulation runs, compact C-solver readiness status, and template reset organized cleanly in the workspace sidebar, so that setup and project switching stay in one predictable place.
5. As a Project Lead, I want concise, non-repetitive 5-stage readiness status feedback in the top bar that names only the exact next action when a gate needs attention, so that I am not bombarded by identical red and orange banners across multiple sections.
6. As a Hydraulic Modeler, I want Project & GIS setup split cleanly into essential identity/projection inputs, source-data intake (Online fetch, Built-in demo, or Local GIS uploads), and an unobstructed interactive terrain picker, so that initial network assembly takes minutes instead of hunting across dozens of fields.
7. As a Hydraulic Modeler, I want OSM Overpass mirrors, Geofabrik PBF seeding, cache directories, urban-core clipping ratios, regulatory citation preset merging, discretization parameters, legacy `.inp` import, critical facilities review, and synthesis diagnostics neatly tucked inside collapsed expanders by default, so that the default view stays calm while every power-user control remains one click away.
8. As a Hydraulic Modeler, I want DEM uncertainty (`sigma_DEM`) clearly displayed via a concise metric card when switching or overriding local GeoTIFF elevation sources, so that terrain vertical accuracy is immediately auditable without extra clutter.
9. As a Hydraulic Modeler, I want Critical Facilities review to show a concise count metric upfront and reveal the full editable snapped-facilities table inside its expander, so that hospital/school/clinic snapping stays visible without bloating GIS intake.
10. As a Water Demand Analyst, I want the Population & Demand screen to keep essential resident inputs upfront, reveal floating population and spatial allocation fields only when applicable, show equal-height KPI metric cards, and pair the editable 24-hour diurnal table beside clean interactive charts, so that daily demand mass balance is effortless to verify.
11. As a Water Systems Engineer, I want the Source, Tank & Pipe Catalog screen to highlight explicit source yield `Q_g`, transmission mode, tank coordinates & usable-depth preview, and the commercial pipe catalog upfront while grouping two-tank adduction details, fire/emergency reserves, steady boundary heads, 6-step siting hill/advisor details, catalog diagnostics, and manual pipe upgrades inside progressive expanders, so that typical single-tank projects remain scannable.
12. As a Water Systems Engineer, I want Auto-Selected Tank Site confirmation and clear manual coordinate bounds validation feedback to synchronize cleanly between GIS intake and Tank Setup, so that I always trust where `T1` is sited and immediately catch invalid zero or out-of-bounds coordinates.
13. As a Drainage Engineer, I want the Module B Drainage tab to present system type, sanitary return factor bridge KPIs, IDF rainfall curve setup, and catchment/reach DAG tables cleanly side-by-side while placing optional land-use/HSG lookup overrides and detailed conduit limits inside collapsed expanders, so that free-surface sizing stays focused.
14. As a Hydraulic Modeler, I want the Criteria & Run tab to lead with regulatory standard selection, core allowable hydraulic bounds, and a clear Pre-flight Gate + primary Run workflow button, while tucking custom-standard save/delete management, criteria file upload, advanced calibration iteration/stagnation tuning, manual zoning YAML, and detailed N-1 contingency thresholds into well-labeled expanders.
15. As a Project Engineer, I want clicking "Validate & run" to stream clean multi-step execution progress in an expandable status container and surface toast/banner confirmation when finished, so that I know what EPANET 2.2 and EPA SWMM 5.2 are doing at every moment.
16. As an Engineering Reviewer, I want the Results & Exports tab to pin the primary Google Earth `.kmz` and complete deliverables `.zip` download buttons at the very top alongside an executive KPI metric strip and overall Pass/Review banner, so that key outputs are available in one click without scrolling 900 lines.
17. As an Engineering Reviewer, I want Results & Exports organized into focused sub-tabs (`Overview & scorecard`, `Hydraulics & profiles`, `Reliability (N-1)`, `Drainage (Module B)`, and `All exports & models`) with only relevant module sub-tabs displayed, so that each audit artifact has room to breathe without vertical overwhelm.
18. As an Engineering Reviewer, I want Baseline Benchmark locking, scenario delta comparisons, data provenance audit ledger, 300 DPI Matplotlib galleries, longitudinal HGL/trunk Plotly profiles, Tarjan bridge / isolation valve tables, and Excel/Word/Markdown downloads cleanly grouped inside their respective Results sub-tabs, so that technical deep dives remain complete and fast to navigate.
19. As an Accessibility-Conscious User, I want clear sentence-case labels on every control, descriptive Material Symbols icons instead of clutter, high-contrast native theming, aligned rows across adjacent inputs and buttons, and meaningful `alt` descriptions on every chart and data table, so that the interface feels coherent and readable at any viewport width.
20. As a Lead Maintainer, I want all UI improvements built strictly with native Streamlit features and theme configuration (with zero custom CSS hacks, zero `use_container_width` deprecations, and zero edits inside `WDS_Package_v2/`), so that the studio stays maintainable across Streamlit upgrades and preserves core engine isolation.
21. As a QA/Audit Reviewer, I want all `74` existing engine and UI `AppTest` integration tests to pass alongside new tests covering mode-aware tabs, progressive disclosure, and Mode 2/3 flows, so that zero engineering regressions are introduced during the UI overhaul.

---

## Implementation Decisions

1. **Preserve Single-Page Mode-Aware Tab Architecture:**
   - Retain the single-page Streamlit entrypoint driving modular tab, state, visualization, and service layers so engineers keep instant 1-click tab switching and all existing single-app headless UI tests remain compatible.
   - Compute active workflow tabs dynamically from the selected execution mode:
     - **Full Integrated Cycle (`Mode 1`):** Show all six engineering & results workflow tabs (`Project & GIS`, `Demographics & curve`, `Source, tank & pipes`, `Drainage (Module B)`, `Criteria & run`, `Results & exports`).
     - **WDS Only (`Mode 2`):** Omit the Drainage collector tab.
     - **Drainage Only (`Mode 3`):** Omit Demographics and Source, tank & pipe catalog tabs while keeping Project & GIS (CRS/project identity and output folder), Drainage, Criteria & run, and Results.
   - Refactor tab render signatures cleanly so inter-tab demand summary values (`q_avg`, peak demand, minimum hourly demand) are calculated directly in a pure UI state helper rather than depending on the Demographics tab executing on every rerun.

2. **Minimal Header Chrome, Inline Readiness Strip & Focused Sidebar:**
   - Consolidate the top area into one compact header row pairing the studio title/subtitle with the execution workflow mode segmented control, followed by a slim horizontal readiness bar backed by the existing 5-stage readiness evaluation contract (`GIS & Network`, `Demand & Curves`, `Source & Tank`, `Standards & Drainage`, `Ready to Simulate`).
   - Display only compact Material Symbols status badges (`READY` / `ACTION NEEDED`) with concise next-action tooltips/captions, avoiding stacked bordered walls and removing redundant solver version badges from the header.
   - Streamline the sidebar into four clean groups: workspace project summary, a compact single-line C-solver bundle status indicator (keeping full header version metadata accessible via tooltip or warning when missing), configuration actions (upload YAML to pre-fill state, download active YAML, reset to template), and a selector to reopen completed runs.

3. **Strict Progressive Disclosure Without Breaking Testable Controls:**
   - Keep primary day-to-day inputs directly visible inside clean bordered containers while placing optional, diagnostic, power-user, and override workflows inside collapsed `st.expander(..., expanded=False)` blocks across every intake and setup tab:
     - **Project & GIS:** Expose quick-start acquisition mode (`Online`, `Built-in demo`, `Local GIS`), municipality/CRS/output directory, interactive terrain map picker, and Step 1 topology summary upfront; move citation preset selector/merger & documented assumptions builder, OSM/Geofabrik cache & urban-core clipping knobs, topological discretization rules, legacy `.inp` upload toggle, snapped critical facilities data editor (keeping the count metric upfront), and Step 2/3 audit tables into collapsed expanders.
     - **Demographics & Curve:** Present equal-height KPI metric cards, resident demand inputs, conditional floating-population controls, and side-by-side diurnal curve editor + charts cleanly.
     - **Source, Tank & Catalog:** Highlight source yield `Q_g` & basis, transmission mode selector, tank site selector + coordinates & live usable-depth metrics, and editable commercial pipe catalog upfront; move two-tank spring/adduction fields (collapsed when two-tank is disabled), fire/emergency reserves, steady boundary heads, detailed 6-step siting hill selector/table, live multi-constraint catalog evaluation table, and manual pipe upgrade overrides JSON into collapsed expanders (auto-expanding relevant blocks when explicitly enabled by the user).
     - **Drainage Collector:** Keep system type, bridged sanitary metrics, IDF mode/parameters, and catchment/reach tables upfront; keep optional GIS land-use/HSG lookup overrides and detailed commercial culvert/box limits inside collapsed expanders.
     - **Criteria & Run:** Highlight regulatory preset selector + apply action, core pressure/velocity criteria summary, pre-flight readiness strip, execution options (`Auto-calibrate PRVs`, `Auto-upsize bottlenecks`, `Enable N-1 audit`), and the primary Run workflow button upfront; group custom standard save/delete forms, criteria file uploader, advanced calibration iteration/stagnation/policy knobs, manual zoning YAML, and granular N-1 tolerances inside collapsed expanders.
   - Preserve exact widget `key` identifiers and widget types (`st.number_input`, `st.text_input`, `st.checkbox`, `st.toggle`, `st.selectbox`, `st.multiselect`, `st.radio`, `st.button`, `st.segmented_control`) for every interactive control targeted by existing automated UI tests, ensuring all default-mode test keys stay mounted when Full Cycle mode is active.
   - Preserve all contract-critical confirmation strings, error substrings, and metric labels (`Auto_Siting_Advisor_DEM`, `Critical facilities` metric label, `0.50 m` DEM vertical uncertainty metric value, zero/out-of-bounds manual tank coordinate validation errors, and clean warning/error absence on GeoTIFF resampling and Geofabrik flows).

4. **Executive Results & Mode-Aware Sub-Tabs:**
   - Structure Results & Exports so engineers immediately see at the top: (a) active run project/CRS summary caption, (b) overall Master Compliance banner (`PASS` / `REVIEW`), (c) a 4-column equal-height executive KPI grid tailored to the run's active modules, and (d) top-pinned primary action downloads (`Download Google Earth (.kmz)` and `Download all deliverables (.zip)`).
   - Organize detailed diagnostics beneath that summary into mode-aware sub-tabs:
     - `Overview & scorecard`: Master QA/QC verification matrix, Baseline Benchmark Lock & scenario delta comparison, and collapsed Data Provenance Audit Ledger.
     - `Hydraulics & profiles` *(shown when Module A results exist)*: Interactive longitudinal WDS HGL Plotly profile, tank & pump calibration summary, raw GIS & discretization audits, and 300 DPI WDS figure gallery.
     - `Reliability (N-1)` *(shown when Module A N-1 results exist)*: Tarjan SPOF bridge & looped arterial KPIs, boundary-clipped stub note, bottleneck upsizing list, and isolation valve placement plan.
     - `Drainage (Module B)` *(shown when Module B results exist)*: Collector sizing & EPA SWMM 5.2 dynamic-wave scorecard, interactive trunk sewer Plotly profile, discretization audit, and drop manhole schedule.
     - `All exports & models`: Consolidated download grid for all EPANET `.inp`/`.rpt`, SWMM `.inp`/`.rpt`, Excel workbooks, Word/Markdown engineering reports, 300 DPI charts, and `.kmz`/`.zip` archives.

5. **Visual Polish, Native Streamlit `1.68` Conventions & Minor Bug Fix:**
   - Tune native theme configuration tokens (clean neutral surfaces, primary accent with accessible contrast for button text, crisp font hierarchy, `paddingTop` / `paddingBottom`, subtle borders, and consistent chart categorical colors) without injecting custom HTML `<style>` blocks or CSS selectors.
   - Replace deprecated `use_container_width` usage if any remains, prefer `st.container(horizontal=True)` for badge/button clusters, apply `vertical_alignment="bottom"` on mixed input + button rows and `height="stretch"` on sibling metric cards, remove heavy decorative `st.divider()` clutter where container spacing suffices, convert alert-heavy informational text into `st.caption` or transient `st.toast`, use consistent Material Symbols icons, adopt clear sentence casing across headings and labels (moving internal JSON/YAML paths into `help=` tooltips), and ensure every chart and dataframe carries an informative `alt=` description.
   - Fix the relative engine-directory path resolution inside the UI map-picker elevation fallback helper so it resolves the workspace root accurately without relying solely on inherited import paths.
   - Keep all logic strictly inside the UI layer; zero modifications are permitted inside the headless core engine package.

---

## Testing Decisions

- **Primary Verification Seam (Single Highest Seam):** Drive the complete live Streamlit application state and UI tree end-to-end through `streamlit.testing.v1.AppTest`, executed within the unified `pytest` suite (`WDS_Package_v2` tests + `WDS_UI` tests) and verified against a live headless Streamlit runtime instance (`/_stcore/health` and console log check).
- **What Makes a Good Test Here:**
  - Assert external user-visible behavior and state contracts rather than internal helper functions or styling specifics:
    1. **Mode-aware tab visibility:** Switching execution mode cleanly mounts/hides module-specific tabs while keeping Project & GIS, Criteria & run, and Results functional—specifically testing an end-to-end or state-driven Drainage-only workflow with Demographics and Tank tabs omitted.
    2. **Progressive disclosure & control accessibility:** Default Full Cycle startup mounts expected primary controls and readiness states cleanly, while collapsed expanders keep advanced overrides unobtrusive yet reachable and interactive via their stable widget keys.
    3. **Zero regressions across all 74 existing tests:** Every existing core engine test (`48`) and existing UI + acquisition `AppTest` scenario (`26`)—including demo load, online Overpass/Geofabrik acquisition, GeoTIFF windowed resampling, auto vs. manual tank siting, regulatory standard presets/CRUD, baseline snapshot lock & delta comparison, N-1 critical facilities sync, two-tank mode, and KMZ downloads—passes identically.
    4. **Live runtime & accessibility sanity:** Headless Streamlit startup returns `HTTP 200 ok` on health checks with zero runtime deprecation warnings (such as `use_container_width`) or Python tracebacks in server console output.
- **Prior Art:** Follow the established patterns in the UI test suite (driving the main app script with `AppTest.from_file`, inspecting `at.metric`, `at.dataframe`, `at.success`/`at.error`, and widget `key=` handles) and engine architectural contract tests.
- **Execution Discipline:** Always invoke Python and `pytest` via the locked UI virtual environment interpreter with `-B` (`-p no:cacheprovider`), never modify global Python or locked requirements, and confirm zero stray `__pycache__` or `.pyc` artifacts inside `WDS_Package_v2/`.

---

## Out of Scope

- Any edits, refactors, or file additions inside `WDS_Package_v2/`.
- Changes to hydraulic sizing, PRV zoning, calibration, Tarjan N-1 reliability, drainage hydrology/routing, or KMZ export math.
- Injecting custom HTML/CSS `<style>` overrides or adding third-party UI component dependencies not already in `requirements_locked.txt`.
- Upgrading Streamlit or modifying pinned packages in `WDS_UI/requirements_locked.txt` or global Python.
- Running Altofonte or any other city-specific production simulation runs.
- Multi-user authentication, cloud deployment configuration, or external database storage.

---

## Further Notes

- This specification is stored locally as requested (no external issue tracker is configured via `/setup-matt-pocock-skills`).
- Next step: run `/mattpocock-skills:to-tickets` to slice this specification into ordered, incremental UI implementation tickets verified against the `AppTest` and unified `pytest` seam after each step.
