# Spec: Bonaccorso, Brigandì & Aronica (2020) Sub-Hourly DDF/IDF Upgrade for Module B Drainage & WDS Studio

> **Status:** Local technical specification (`ready-for-agent` equivalent; external issue tracker skipped by user request)  
> **Scope:** 100% location-agnostic upgrade of Module B drainage hydrology, collector travel-time coupling, reporting, and WDS Studio Tab 4 UI — zero city-specific simulations executed.

---

## Problem Statement

Urban stormwater collector design in small, fast-responding catchments requires sub-hourly ($< 60\text{ min}$) design rainfall depths and intensities. Currently, the Module B drainage hydrology engine and WDS Studio Tab 4 provide only a simplified sub-hourly scaling hook (`beta = beta_1 * mu_1h^beta_2`) inside `power_law` mode, which falls short of the full published methodology by Bonaccorso, Brigandì & Aronica (2020) (*Regional sub-hourly extreme rainfall estimates in Sicily under a scale invariance framework*, *Water Resources Management*, DOI `10.1007/s11269-020-02667-5`) in five concrete ways:

1. **Wrong Proxy Statistic (`mu_1h_mm` vs. $P_{60,\text{med}}$):** The current interface requests `mu_1h_mm` (suggesting the *mean* 1-hour annual maximum rainfall depth), whereas Bonaccorso et al. (2020) calibrated their sub-regional scaling regressions exclusively on the *median* 1-hour annual maximum rainfall depth ($P_{60,\text{med}}$). Using the mean instead of the median on right-skewed extreme rainfall series introduces systematic bias into the scaling exponent $\beta$.
2. **Missing Explicit Opt-In Sub-Region Presets & Lecture-Slide Confusion Risk:** The three homogeneous Sicilian scaling sub-regions (`n >= 0.50`, `0.40 <= n < 0.50`, `0.30 <= n < 0.40`) are not exposed as documented opt-in presets. Engineers translating course slides risk misapplying them—either by confusing the $> 1\text{ h}$ IDF duration exponent $n$ (or $|n - 1|$) with geographic sub-region membership, or by hitting the typographical inversion (`if n < 0.5`) printed in lecture material.
3. **No 4-Parameter GEV Simple-Scaling 1-h Quantile Mode:** Engineers who possess 1-hour Generalized Extreme Value (GEV) L-moment parameters ($\mu_{1\text{h}}, \sigma_{1\text{h}}, \xi_{1\text{h}}$) must externally pre-compute $h(1\text{ h}, T)$ for each return period $T$ and supply it manually as $a(T)$, rather than letting the engine evaluate the published 4-parameter GEV simple-scaling DDF equation directly across any return period.
4. **No Sampling Adjustment Factor (SAF) Support:** Fixed-interval rain-gauge records (such as 60-minute non-automatic WOS gauges or 10-minute automatic SIAS gauges) systematically underestimate true moving-window annual maxima. Without opt-in Morbidelli et al. (2017) SAF scaling (e.g., `1.114` for 60-min fixed-interval gauges, `1.010` for 10-min gauges), raw gauge inputs underpredict both $h(1\text{ h}, T)$ and $P_{60,\text{med}}$.
5. **Incomplete Physical Bounds, Missing Extrapolation Advisories & Rigid Travel-Time Celerity:** The sub-hourly validator currently only checks $\beta > 0$ without enforcing the physical upper bound $\beta \le 1$, emits no non-fatal advisories when evaluating outside the validated calibration domain ($20 \le t_c \le 60\text{ min}$ and $P_{60,\text{med}} \in [20, 45]\text{ mm}$), and fixes conduit travel-time computation to mean flow velocity (`1.0 * v`) without supporting the Becciu et al. (1997) flood-wave celerity multiplier (`1.5 * v`) taught alongside the Italian kinematic method.

---

## Solution

Upgrade Module B drainage hydrology, collector travel-time coupling, audit reporting, and WDS Studio Tab 4 to implement the complete, publication-faithful Bonaccorso, Brigandì & Aronica (2020) methodology while preserving 100% location-agnostic design (zero silent regional defaults) and full backwards compatibility:

1. **Canonical `p60_med_mm` Median Proxy & Compatibility Alias:** Adopt `p60_med_mm` as the canonical median 1-hour annual maximum rainfall proxy across hydrology validation, configuration templates, IDF file parsers, and Tab 4 UI, while continuing to accept `mu_1h_mm` as a backwards-compatible alias (emitting an informational advisory and rejecting conflicting values if both are supplied).
2. **Explicit Opt-In Regional Preset Registry (`BONACCORSO_2020_SICILY_SUBREGIONS`):** Provide a documented, non-default lookup table of the three Sicilian homogeneous sub-regions (`sicily_ne_se`, `sicily_ce_w`, `sicily_cw`) selectable only via explicit opt-in in configuration or Tab 4 UI, keeping the default strictly custom/location-agnostic.
3. **4-Parameter GEV Simple-Scaling 1-h Quantile Mode (`gev_simple_scaling`, Eqs. 8–9):** Add a dedicated IDF mode accepting `{mu_1h_mm, sigma_1h_mm, xi_1h, return_period_yr}` (with smooth $\xi \to 0$ Gumbel limiting behavior) to compute $h(1\text{ h}, T)$ directly and scale it continuously for sub-hourly durations (and optionally for $> 60\text{ min}$ via an explicit long-duration exponent).
4. **Opt-In Morbidelli et al. (2017) Sampling Adjustment Factor (SAF):** Support opt-in SAF scaling (`1.0` default, documented presets `1.114` for WOS 60-min fixed gauges and `1.010` for SIAS 10-min moving gauges, or custom finite SAF $> 0$) applied consistently with full raw-vs-adjusted provenance reporting.
5. **Physical Bounds, Structured Domain Advisories & Configurable Wave Celerity:** Enforce $0 < \beta \le 1.0$, emit structured non-fatal advisories when $t_c < 20\text{ min}$, $P_{60,\text{med}} \notin [20, 45]\text{ mm}$, or computed $\beta$ falls outside a selected preset's nominal band, surface those advisories in solver summaries, Markdown/Excel reports, and Tab 4 UI, and add configurable `wave_celerity_factor` (default `1.0`, optional `1.5` for Becciu et al. kinematic routing).

---

## User Stories

1. As an Urban Drainage Engineer, I want `p60_med_mm` (median 1-hour annual maximum rainfall depth in mm) to be the canonical input for sub-hourly scaling, so that my calculations match the exact proxy variable regressed in Bonaccorso et al. (2020).
2. As an Existing Workflow Maintainer, I want legacy configurations supplying `mu_1h_mm` instead of `p60_med_mm` to continue running without breaking, so that existing scripts and tests remain backwards-compatible.
3. As an Urban Drainage Engineer, I want the validator to reject a configuration that supplies both `p60_med_mm` and `mu_1h_mm` with different numerical values, so that contradictory rainfall proxy inputs never pass silently.
4. As an Urban Drainage Engineer, I want explicit opt-in access to the three Sicilian scaling sub-regions (`sicily_ne_se`, `sicily_ce_w`, `sicily_cw`) in configuration and UI, so that I do not have to hand-transcribe `beta_1` and `beta_2` coefficients from the paper.
5. As a Software Architect, I want the regional preset default to remain unset (`null` / custom) unless explicitly chosen by the engineer, so that the drainage engine stays 100% location-agnostic and never silently assumes Sicily parameters for other cities.
6. As an Urban Drainage Engineer, I want clear geographic labels on each Sicilian preset (e.g., Messina / NE & SE Sicily vs. Central-Eastern & Western Sicily vs. Central-Western Sicily / Palermo / Altofonte / Agrigento / Licata), so that I select the sub-region geographically rather than misapplying the $> 1\text{ h}$ IDF exponent $n$.
7. As an Urban Drainage Engineer, I want the validator to reject an unrecognized `regional_preset` key or a conflicting pair of `regional_preset` plus mismatched custom `beta_1`/`beta_2`, so that preset overrides cannot create inconsistent parameter provenance.
8. As a Hydrologic Modeler, I want a `gev_simple_scaling` IDF mode accepting 1-hour GEV L-moment parameters (`mu_1h_mm`, `sigma_1h_mm`, `xi_1h`) and `return_period_yr`, so that I can compute $T$-year design intensities directly from published GEV statistics without pre-solving $h(1\text{ h}, T)$ externally.
9. As a Hydrologic Modeler, I want the GEV quantile formula to handle the $\xi_{1\text{h}} \to 0$ Gumbel case smoothly without division-by-zero errors, so that EV1/Gumbel parameter sets work seamlessly inside `gev_simple_scaling`.
10. As a Hydrologic Modeler, I want the engine to document the Hosking–Wallis sign convention used in Bonaccorso et al. Eq. (8) and fail clearly if GEV inputs yield a non-positive 1-hour quantile $h(1\text{ h}, T) \le 0$, so that sign mistakes or invalid return periods ($T \le 1$) are caught immediately.
11. As a Hydrologic Modeler, I want `gev_simple_scaling` to accept either `subhourly_scaling` (regionalized $\beta$ from `p60_med_mm`) or an explicit site-gauged sub-hourly scaling exponent (`scaling_exponent_n`), so that both partially gauged and fully gauged sites are supported under Eqs. (8)–(9).
12. As an Urban Drainage Engineer, I want `gev_simple_scaling` to guarantee exact continuity at $t_c = 60\text{ min}$ ($i = h(1\text{ h}, T)\text{ mm/h}$) and accept an optional `n_long_duration_exponent` for $t_c > 60\text{ min}$ (emitting a clear advisory if sub-hourly scaling is extrapolated above 60 min), so that larger catchments remain mathematically well-behaved.
13. As a Hydrologic Modeler, I want opt-in Morbidelli et al. (2017) Sampling Adjustment Factor (SAF) support with documented presets (`none` = `1.0`, `wos_60min_fixed` = `1.114`, `sias_10min_moving` = `1.010`, or a custom positive finite multiplier), so that raw fixed-interval 1-hour gauge records can be bias-corrected reproducibly.
14. As an Existing Workflow Maintainer, I want the default SAF to be `1.0` when unconfigured, so that inputs derived from already-adjusted datasets or synthetic IDF parameters are not altered unexpectedly.
15. As a QA/Audit Reviewer, I want both raw and SAF-adjusted 1-hour quantiles and proxy values recorded in hydrology outputs and audit reports when SAF $\ne 1.0$, so that every intermediate transformation is fully traceable.
16. As an Urban Drainage Engineer, I want the hydrology validator to reject any computed sub-hourly scaling exponent $\beta \le 0$ or $\beta > 1.0$, so that unphysical IDF behavior (intensity decreasing at shorter durations) is prevented.
17. As an Urban Drainage Engineer, I want non-fatal structured advisories emitted whenever $t_c < 20\text{ min}$ (extrapolating below Bonaccorso et al.'s Chow-validated `20–60 min` range) or $P_{60,\text{med}} \notin [20, 45]\text{ mm}$ (outside the Fig. 5 calibration domain), so that I am alerted to extrapolation uncertainty without blocking valid urban micro-catchment designs.
18. As an Urban Drainage Engineer, I want an advisory emitted when a selected Sicily preset yields a computed $\beta$ outside that sub-region's nominal band (e.g., `[0.50, 1.00]`, `[0.40, 0.50)`, or `[0.30, 0.40)`), so that potential mismatch between the site's $P_{60,\text{med}}$ and chosen sub-region is flagged.
19. As a QA/Audit Reviewer, I want all hydrology domain advisories aggregated, deduplicated, and displayed in both the collector solver summary and the generated Markdown and Excel audit reports, so that engineering reviewers see every domain caveat alongside hydraulic pass/fail gates.
20. As an Urban Drainage Engineer, I want a configurable `wave_celerity_factor` (default `1.0`, optional `1.5` for Becciu et al. 1997 flood-wave celerity) applied to conduit travel-time accumulation $t_c = t_{\text{entry}} + \sum L_k / (60 \cdot c_w \cdot v_k)$, so that I can align collector routing directly with Italian kinematic drainage methodology and verify downstream impacts in EPA SWMM 5.2.
21. As a WDS Studio User, I want Tab 4 to expose the `gev_simple_scaling` mode, the opt-in Sicily sub-region preset dropdown (`Custom` default), the `P60_med (mm)` numeric input with a live computed $\beta$ preview, the opt-in SAF selector, and the `wave_celerity_factor` control, so that I can configure and audit the full Bonaccorso et al. (2020) workflow visually.
22. As a WDS Studio User, I want to upload JSON or YAML IDF files containing `gev_simple_scaling`, `regional_preset`, `p60_med_mm`, `sampling_adjustment`, or `wave_celerity_factor` settings, so that file-based workflows hydrate Tab 4 accurately without breaking existing CSV/XLSX table uploads.
23. As a WDS Studio User, I want Tab 4 results to highlight any emitted hydrology domain advisories clearly, so that domain extrapolation warnings are visible immediately after a drainage run.
24. As a Lead Maintainer, I want core drainage and spatial modules to remain 100% free of Streamlit or Plotly dependencies, all verification to run via the isolated virtual environment interpreter with bytecode writing disabled, locked dependencies untouched, zero stray bytecode caches inside the core package folder, and all 76 existing tests passing without regression.

---

## Implementation Decisions

1. **Canonical Median Proxy (`p60_med_mm`) and Backwards-Compatible Alias (`mu_1h_mm`):**
   - Treat `p60_med_mm` as the canonical field name inside the sub-hourly scaling configuration block (`hydrology.power_law.subhourly_scaling` and `hydrology.gev_simple_scaling.subhourly_scaling`).
   - Continue accepting `mu_1h_mm` as a backwards-compatible alias when `p60_med_mm` is omitted; emit a structured informational advisory (`LEGACY_MU_1H_ALIAS_USED`) noting that Bonaccorso et al. (2020) calibrated on the median 1-hour AMR depth rather than the mean.
   - If both `p60_med_mm` and `mu_1h_mm` are present and finite, validate that they agree within a tight tolerance (`1e-6` mm); reject mismatched pairs with a clear `ValueError`.
   - Record `p60_med_mm`, `p60_med_source` (`"p60_med_mm"` vs. `"legacy_mu_1h_mm"`), and `p60_med_raw_mm` in rainfall calculation results for full auditability.

2. **Explicit Opt-In Sicily Sub-Region Preset Registry (`BONACCORSO_2020_SICILY_SUBREGIONS`):**
   - Publish an immutable, cited lookup dictionary in the drainage hydrology module containing the three homogeneous scaling sub-regions from Bonaccorso, Brigandì & Aronica (2020) Fig. 4 and Fig. 5:

| Preset Key | Geographic Scope (Fig. 4) | Nominal $n$ Band | $\beta_1$ | $\beta_2$ | Fit $R$ | Valid $P_{60,\text{med}}$ (mm) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `sicily_ne_se` | North-Eastern & South-Eastern Sicily (e.g., Messina, Peloritani, Mt. Etna N/E, Syracuse–Augusta) | `[0.50, 1.00]` | `0.29` | `0.177` | `0.968` | `[20.0, 45.0]` |
| `sicily_ce_w` | Central-Eastern & Western Sicily (e.g., Trapani, Marsala, Enna, Catania plain, inland Hyblean) | `[0.40, 0.50)` | `0.34` | `0.079` | `0.910` | `[20.0, 45.0]` |
| `sicily_cw` | Central-Western Sicily (e.g., Palermo, Altofonte, Corleone, Agrigento, Caltanissetta-W, Licata, Gela) | `[0.30, 0.40)` | `0.31` | `0.037` | `0.905` | `[20.0, 45.0]` |

   - Enforce strict opt-in semantics: `regional_preset` defaults to `None` (custom parameters). Never infer a regional preset from municipality names, coordinates, or the $> 1\text{ h}$ IDF exponent $n$.
   - When `regional_preset` is specified: validate it against the known keys; if `beta_1` or `beta_2` are omitted, resolve them from the preset; if `beta_1` or `beta_2` are also explicitly supplied and differ from the preset beyond `1e-6`, raise a `ValueError` rather than silently overriding.
   - Surface a public helper returning resolved preset metadata and computed $\beta$ so both the collector solver and WDS Studio Tab 4 share one authoritative calculation path.

3. **4-Parameter GEV Simple-Scaling 1-h Quantile Mode (`gev_simple_scaling`):**
   - Extend the valid IDF mode enumeration to include `"gev_simple_scaling"` alongside `"power_law"` and `"direct_idf"`.
   - Accept a `gev_simple_scaling` configuration block containing:
     - `mu_1h_mm` (GEV location parameter $\mu_{D_0} > 0$ at $D_0 = 1\text{ h}$)
     - `sigma_1h_mm` (GEV scale parameter $\sigma_{D_0} > 0$ at $D_0 = 1\text{ h}$)
     - `xi_1h` (finite GEV shape parameter $\xi_{D_0}$ following the Hosking & Wallis 1993 sign convention used directly in Bonaccorso et al. Eq. 8)
     - `return_period_yr` (return period $T > 1.0\text{ yr}$)
     - Scaling exponent specification via either an active `subhourly_scaling` block (`regional_preset` or `beta_1`/`beta_2` + `p60_med_mm`) OR an explicit direct `scaling_exponent_n` in `(0, 1]` (covering gauged sites where $n$ is known directly without regional regression); require exactly one consistent active scaling source when `gev_simple_scaling` is selected.
     - Optional `n_long_duration_exponent` in `(0, 1]` for evaluating $t_c > 60\text{ min}$ (if omitted and $t_c > 60\text{ min}$, apply the sub-hourly exponent continuously and emit a non-fatal extrapolation advisory).
   - Compute the 1-hour quantile via Bonaccorso et al. Eq. (8), using $y_T = -\ln(1 - 1/T)$:
     - Standard branch ($|\xi_{D_0}| > 10^{-8}$): $h(1\text{ h}, T) = \mu_{D_0} - \frac{\sigma_{D_0}}{\xi_{D_0}} \left(1 - y_T^{-\xi_{D_0}}\right)$
     - Smooth Gumbel limiting branch ($|\xi_{D_0}| \le 10^{-8}$): $h(1\text{ h}, T) = \mu_{D_0} - \sigma_{D_0} \ln(y_T)$
     - Validate that the resulting $h(1\text{ h}, T) > 0$; otherwise raise a `ValueError` explaining the invalid GEV quantile.
   - Apply scaling continuously relative to $D_0 = 1\text{ h}$: $h(t_c, T) = h_{\text{eff}}(1\text{ h}, T) \cdot (t_c / 60)^{\beta}$ and $i(t_c, T) = h_{\text{eff}}(1\text{ h}, T) \cdot (t_c / 60)^{\beta - 1}$, guaranteeing exact continuity at $t_c = 60\text{ min}$.

4. **Optional Morbidelli et al. (2017) Sampling Adjustment Factor (`MORBIDELLI_2017_SAF_TABLE`):**
   - Publish the cited Morbidelli et al. (2017) Table 2 SAF lookup constants from Bonaccorso et al. (2020) alongside opt-in 1-hour gauge presets (`none`: `1.0`, `wos_60min_fixed`: `1.114`, `sias_10min_moving`: `1.010`).
   - Support an optional `sampling_adjustment` block on both `power_law` (applied to `a_mm_hr_pow` as the 1-hour intensity/depth) and `gev_simple_scaling` (linearly scaling $\mu_{D_0}$ and $\sigma_{D_0}$—equivalently $h(1\text{ h}, T)$—while leaving $\xi_{D_0}$ scale-invariant), accepting `preset` (`"none"`, `"wos_60min_fixed"`, `"sias_10min_moving"`, `"custom"`), `factor` (finite $> 0$, defaulting to `1.0`), and `apply_saf_to_p60_med` (boolean, defaulting to `True` whenever `factor != 1.0` so raw fixed-interval $P_{60,\text{med}}$ is bias-corrected consistently with $h_{1\text{h}}$, and configurable to `False` if the user already adjusted $P_{60,\text{med}}$).
   - Enforce zero silent adjustment: default `factor` is `1.0` when `sampling_adjustment` is omitted.
   - Return raw and SAF-adjusted values (`h_1h_raw_mm`, `h_1h_adjusted_mm`, `saf_applied`, `p60_med_raw_mm`, `p60_med_adjusted_mm`) in the rainfall intensity output dictionary.

5. **Physical Bounds, Structured Domain Advisories & Wave Celerity Factor:**
   - Tighten sub-hourly scaling exponent validation in both `power_law` and `gev_simple_scaling` modes from `beta > 0` to `0 < beta <= 1.0`, raising `ValueError` if $\beta \le 0$ or $\beta > 1.0$ (since $\beta > 1$ implies rainfall intensity decreases as duration shortens).
   - Emit structured, non-fatal advisory dictionaries (`code`, `severity`, `metric`, `observed`, `valid_range`, `message`) inside the rainfall intensity return payload whenever any of these domain conditions occur:
     - `SUBHOURLY_TC_BELOW_VALID_MIN`: sub-hourly scaling applied at $t_c < 20.0\text{ min}$ (below Bonaccorso et al.'s Chow-validated `20–60 min` domain).
     - `P60_MED_OUTSIDE_CALIBRATION_RANGE`: `p60_med_mm` (after any SAF adjustment) lies outside `[20.0, 45.0]` mm (Fig. 5 calibration envelope).
     - `BONACCORSO_BETA_OUTSIDE_REGION_BAND`: a Sicily preset is active and computed $\beta$ falls outside the preset's nominal $n$ band (`n_bounds`).
     - `GEV_LONG_DURATION_EXTRAPOLATION`: `gev_simple_scaling` evaluated at $t_c > 60\text{ min}$ without an explicit `n_long_duration_exponent`.
     - `LEGACY_MU_1H_ALIAS_USED`: legacy `mu_1h_mm` alias supplied instead of canonical `p60_med_mm`.
   - Aggregate and deduplicate emitted hydrology advisories across all reaches inside the collector network solver (storing `hydrology_advisories` at the network result level and `hydrology_advisories` / `subhourly_beta` / `idf_method` on each reach record), and render a dedicated hydrology provenance & domain-advisories subsection in both the Markdown audit report and Excel audit workbook.
   - Add `hydrology.wave_celerity_factor` (finite $> 0$, defaulting to `1.0` for backwards compatibility, supporting `1.5` for Becciu et al. 1997 flood-wave celerity) to the hydrology configuration schema, reach travel-time calculation $t_{c,\text{out}} = t_{c,\text{up}} + L / (60 \cdot c_w \cdot v)$, collector network iteration, and drainage audit reporting.

6. **WDS Studio Tab 4 UI, Session State, Config Builder & IDF File Parser:**
   - Extend the spatial IDF file parser so `.json` and `.yaml`/`.yml` uploads support `idf_mode: "gev_simple_scaling"`, `regional_preset`, `p60_med_mm` (plus `mu_1h_mm` fallback), `sampling_adjustment`, and `wave_celerity_factor`, while preserving full backwards compatibility with existing `.csv`, `.xlsx`, `direct_idf_table`, and two-parameter `power_law` files.
   - Extend UI session state defaults, YAML configuration builders, and the Tab 4 drainage view:
     - IDF mode selector offering `power_law`, `gev_simple_scaling`, and `direct_idf`.
     - Sub-hourly scaling sub-panel with explicit opt-in Sicily preset selector (default `"Custom (location-agnostic)"`), canonical `P60_med (mm)` label, auto-populated/locked `beta_1`/`beta_2` when a preset is chosen, and live computed $\beta$ preview (plus inline out-of-range warning when $\beta \notin (0, 1]$ or $P_{60,\text{med}} \notin [20, 45]\text{ mm}$).
     - GEV parameter inputs (`mu_1h_mm`, `sigma_1h_mm`, `xi_1h`, `return_period_yr`) with explicit Hosking–Wallis sign-convention help caption and optional `n_long_duration_exponent`.
     - Opt-in Morbidelli et al. (2017) SAF selector (`None (1.0)`, `WOS 60-min fixed (1.114)`, `SIAS 10-min moving (1.010)`, `Custom`).
     - `Wave celerity factor` control inside Runoff & Infiltration (`1.0` standard vs. `1.5` Becciu et al. kinematic celerity).
     - Tab 4 execution results callout surfacing any emitted `hydrology_advisories` alongside velocity and SWMM verification gates.
   - Update the drainage configuration template with documented, commented examples of the new optional fields while keeping its runnable baseline defaults 100% location-agnostic (`regional_preset: null`, `factor: 1.0`, `wave_celerity_factor: 1.0`).

7. **Headless Core, Location-Agnostic & Runtime Hygiene Contracts:**
   - Preserve strict separation between the headless core engine and UI studio: zero Streamlit or Plotly imports anywhere in the core drainage or spatial packages.
   - Run all builds, scripts, and tests through the isolated UI virtual environment Python interpreter with bytecode writing suppressed (`-B`), keeping locked packages untouched and the core engine folder completely free of bytecode caches.

---

## Testing Decisions

### Core Testing Principle
Verify **external observable behavior, mathematical contracts, UI state/config generation, and report deliverables**—never private helper internals.

### Approved High-Level Verification Seams

1. **Primary Seam — Core Drainage Hydrology & Collector Pipeline Contract (`WDS_UI\.venv\Scripts\python.exe -B -m pytest WDS_Package_v2/tests/test_drainage_engine.py`):**
   - Exercises the public headless API (`validate_hydrology_config`, `compute_rainfall_intensity_mm_hr`, `compute_reach_tc_min`, `solve_collector_network`, `execute_drainage_pipeline`, and `parse_drainage_idf_file`) on generic synthetic catchments (zero city-specific simulations).
   - Must verify:
     - `p60_med_mm` canonical evaluation, backwards-compatible `mu_1h_mm` alias (emitting `LEGACY_MU_1H_ALIAS_USED`), and rejection of mismatched dual inputs.
     - Explicit opt-in `BONACCORSO_2020_SICILY_SUBREGIONS` presets (`sicily_ne_se`, `sicily_ce_w`, `sicily_cw`) matching published coefficients, zero silent regional defaults when omitted, and rejection of invalid/conflicting presets.
     - `gev_simple_scaling` accuracy against hand-calculated Eqs. (8)–(9) for $\xi \ne 0$, exact smooth convergence for $|\xi| \le 10^{-8}$ (Gumbel), $d = 60\text{ min}$ continuity, and rejection of non-positive GEV quantiles or $T \le 1$.
     - Opt-in Morbidelli et al. (2017) SAF scaling (`1.0` default, `1.114` WOS, `1.010` SIAS, custom finite $> 0$) applied consistently to $h(1\text{ h}, T)$ and $P_{60,\text{med}}$ with raw-vs-adjusted provenance.
     - Rejection of $\beta \le 0$ or $\beta > 1.0$, non-fatal domain-extrapolation advisories ($t_c < 20\text{ min}$, $P_{60,\text{med}} \notin [20, 45]\text{ mm}$, out-of-band $\beta$) propagated to `solve_collector_network` and rendered in `Drainage_Report.md` / `Drainage_Audit.xlsx`, and `wave_celerity_factor` (`1.0` vs. `1.5`) altering downstream $t_c$, design intensity, and EPA SWMM 5.2 verification outputs.

2. **Secondary Seam — WDS Studio Tab 4 UI (`AppTest`), Full Regression & Workspace Hygiene Gate (`WDS_UI\.venv\Scripts\python.exe -B -m pytest WDS_Package_v2/tests WDS_UI/tests`):**
   - Extends the Streamlit `AppTest` suite in `WDS_UI/tests/test_ui_and_acquisition.py` to exercise Tab 4 mode switching (`gev_simple_scaling` vs. `power_law`), opt-in Sicily preset selection, `p60_med_mm`, SAF selection, `wave_celerity_factor`, config dictionary generation, and advisory visibility.
   - Runs the entire suite across `WDS_Package_v2/tests` and `WDS_UI/tests` via `WDS_UI\.venv\Scripts\python.exe -B`, proving all **76 existing tests** plus new coverage pass, `WDS_Package_v2/drainage/` has zero Streamlit/Plotly imports, `WDS_UI\requirements_locked.txt` is untouched, and `WDS_Package_v2/` contains zero `__pycache__` directories or `.pyc` files.

### Prior Art in the Codebase
- `WDS_Package_v2/tests/test_drainage_engine.py` (8 tests covering dual-mode IDF, SCS-CN/Rational runoff, branched DAG longest-$t_c$ routing, circular/box partial flow, drop manholes, WDS bridge, and EPA SWMM 5.2 verification)
- `WDS_Package_v2/tests/test_phase2_architecture.py` (7 tests covering headless core isolation, legacy facade parity, and location-agnostic KMZ exports)
- `WDS_Package_v2/tests/test_section1a_generalization.py` (33 tests covering Module A generalization and solver binaries)
- `WDS_UI/tests/test_ui_and_acquisition.py` (28 tests using `pytest` + `streamlit.testing.v1.AppTest`)

---

## Out of Scope

- **Executing Altofonte or any city-specific hydraulic/drainage simulations** or modifying archived simulation outputs under `WDS_UI/workspace_runs/`.
- **Automated geographic polygon / IDW spatial lookup** of Sicily sub-regions from catchment coordinates (sub-region selection remains an explicit user opt-in referencing Bonaccorso et al. Fig. 4).
- **Automated L-moment GEV parameter estimation** from raw historical rain-gauge time-series CSVs (the engine consumes user-supplied GEV parameters).
- **Modifying Module A pressurized WDS hydraulics**, EPANET 2.2 / EPA SWMM 5.2 C source trees, global Python, or pinned packages in `WDS_UI\requirements_locked.txt`.
- **Publishing specs or issues to an external issue tracker.**

---

## Further Notes

- **Primary Scientific & Course References:**
  - Bonaccorso, B., Brigandì, G., & Aronica, G. T. (2020), *Regional sub-hourly extreme rainfall estimates in Sicily under a scale invariance framework*, Water Resources Management, DOI `10.1007/s11269-020-02667-5` (workspace copy: `Presentations/WARM_2020 1.pdf`).
  - Morbidelli, R., et al. (2017), *Effect of temporal aggregation on the estimate of annual maximum rainfall depths for the design of hydraulic infrastructure systems*, Journal of Hydrology, 554:710–720 (Table 2 SAF values reproduced in Bonaccorso et al. 2020).
  - Becciu, G., et al. (1997) / Becciu & Paoletti (2010), flood-wave celerity multiplier `1.5 * V_u` for sewer network travel time (`Presentations/Lesson #11.pdf` p. 26, `Lesson #12.pdf` p. 17, `Exercise n.3.pdf` p. 11).
- **Reconciled Lecture-Slide & Exercise Errata (Preventing Regressions During Implementation):**
  - `Presentations/Lesson #11.pdf` (p. 17) prints `if n < 0.5` for the `0.29` branch; the true paper condition is `n >= 0.50` (NE & SE Sicily).
  - `Lesson #11.pdf` (p. 17) and `Exercise n.3.pdf` (pp. 9, 12) symbolize the 1-hour proxy as mean `mu_60` / `mu_1h`, whereas Bonaccorso et al. (2020) strictly use the median `P60_med`.
  - In Bonaccorso et al. (2020), the inequalities (`n >= 0.50`, `0.40 <= n < 0.50`, `0.30 <= n < 0.40`) label the three **geographic sub-regions on Fig. 4** (where `n` is the sub-hourly scaling exponent itself), not an algebraic test on the $> 1\text{ h}$ IDF exponent or $|n - 1|$. Implementers must never auto-select a Sicily branch from the $> 1\text{ h}$ IDF exponent.
- **Interpreter & Hygiene Rule (`GEMINI.md`):** Always run `WDS_UI\.venv\Scripts\python.exe -B` for `pytest`, `pip`, and `streamlit`, and verify zero `__pycache__` or `.pyc` artifacts inside `WDS_Package_v2/`.
