---
name: water-network-designer
description: >-
  100% location-agnostic, end-to-end Water Distribution System (WDS) engineering
  automation skill powered by local EPANET 2.2 and EPA SWMM 5.2 C source trees.
  Use when the user asks to design, size, zone (PRV), simulate, cross-verify,
  audit, or generate technical reports for any municipal water distribution network.
---

# Water Network Designer (`water-network-designer` v2)

This skill orchestrates a completely location-agnostic, modular Water Distribution System (WDS) design, remediation, dual-engine simulation, and reporting workflow powered by `WDS_Package_v2/wds_engine.py` and local EPANET / EPA SWMM source bindings in `external_sources/`.

## Altofonte Calibration Mode (Primary Project Profile)

The engine and `WDS_UI/` default to the authoritative **Altofonte (PA, Sicily)** calibration profile (`WDS_Package_v2/altofonte/profile.py`) while retaining modular multi-city support (`profile="custom_city"`):

- **Identity**: Comune di Altofonte, ISTAT `082005`, ATO 1 Palermo, Aqueducts `19PA00AQ0005` & `19PA00AQ0085`, `EPSG:32632` (TINITALY 10 m DEM `w42085_s10.tif`).
- **Regulations**: PRGA Sicilia 2010 (`All.02`), R.D. 11/12/1933 n. 1775 Art. 6 (`≤ 100 L/s` *piccola derivazione*) & Art. 138 (Palermo Water Tribunal), D.Lgs. 152/2006 Art. 94 (`10 / 200 / 1,000 m`), EU WFD 2000/60/CE Art. 7 (`4/yr` for `<10k`, `8/yr` for `10k–30k`), ARERA RQTI (`[15, 50]` m, `v ≤ 2.0 m/s`).
- **Module 0 (`hydraulics/transmission.py`)**: Exercise #1 Spring Box sizing & native EPANET 2.2 gravity transmission verification (`Exe1_Siphon`, `Exe1_Lowered_Clean`, `Exe1_Lowered_Rough`), Joukowsky/Allievi-Michaud water hammer, and air/scour valves.
- **Module A (`hydraulics/demographics.py`, `sizing.py`)**: PRGA Sicilia dotazione audit, Formula di Conti fire flow (`6√(P/1000)`), Twort 18–24 h storage check, Becciu Cap. 5 appurtenances & chlorination contact volume, and IWA pressure-leakage (`N1 = 1.15`).
- **Module B (`drainage/`)**: Exact EPA SWMM 5.2 `EGG` cross-sections (`aFull=0.5105 y²`, `rFull=0.1931 y`), DWF self-cleansing & boundary shear stress (`τ₀ = ρ g R S₀`), `compare_circular_vs_egg_dwf`, `fit_idf_ev1_ln2`, `generate_design_hyetograph`, and `swmm_storm_mode="hyetograph_subcatchments"`.

## Modular Engine Components (`WDS_Package_v2/`)

- `wds_engine.py` — Main CLI entry point & 6-stage interactive wizard (no silent city defaults)
- `solver_backends.py` — Auto-discovers local `external_sources/` (EPANET & EPA SWMM), parses C headers (`epanet2*.h`, `types.h`, `errors.dat`, `swmm5.h`, `enums.h`, `error.h`, `consts.h`, `forcmain.c`), loads version-validated C DLLs via `ctypes`, and writes provenance/stubs to `solver_backends/`
- `hydraulics_sizing.py` — Strict input/CRS/catalog validation, usable-depth tank sizing ($h_{\mathrm{usable}} = h_{\max} - h_{\min}$), explicit `sizing_basis` ($D_i$ vs. $D_{\mathrm{nom}}$), `catalog_overflow_policy`, and Colebrook–White rough-pipe aging check
- `network_remediator.py` — Directed hydraulic topology validation, multi-hop cross-zone bypass audit across `[PIPES]`/`[PUMPS]`/`[VALVES]`, purely data-driven elevation zoning (`headloss_margin_m`/`pressure_buffer_m` default `0.0`), series `_V` PRV insertion, bottleneck upsizing, and auditable closed-loop PRV calibration with rollback & convergence detection
- `qa_qc_auditor.py` — Programmatic `.rpt` parser & compliance gate across the 4 general scenarios (`Baseline`, `Remediated_Peak`, `Remediated_Min`, `Remediated_EPS`)
- `report_builder.py` — 300 DPI Matplotlib figures, multi-sheet `openpyxl` audit workbook, `python-docx`, and Markdown report compilers

---

## Step 1: 6-Stage Location-Agnostic User Intake Questionnaire

When triggered on a new city/town without a pre-filled YAML configuration, collect the following 6 structured stages (using `config_template.yaml` as reference):

1. **Project & Demographics**
   - Project title, municipality/location name, **target UTM CRS (`project.crs_epsg`, e.g., `EPSG:32633` or `EPSG:32618`)**, and isolated output folder path (`<output_dir>`, kept separate from the code-only `WDS_Package_v2/` engine folder)
   - Design population $P$ (inhabitants), per-capita demand $q_{\mathrm{cap}}$ (L/person/day)
   - Peak hourly factor $\alpha_h$, minimum hourly factor $\alpha_{\min}$, and 24-hour diurnal multiplier array (24 values; auto-normalized to mean $= 1.0$)
   - **Strict Missing-Data Gate**: `wds_engine.py` halts if `crs_epsg`, demographics, tank/source parameters, pipe catalog, or topology fields are missing—never silently assume another city's defaults.
2. **Network Geometry & GIS Files**
   - Path to starter schematic network file (`.inp`)
   - Optional DEM ground elevation table (`.csv` with `node_id,elevation_m`) and road-aligned pipe lengths table (`.csv` with `pipe_id,length_m`) if not already embedded in the `.inp`
3. **Source & Storage Tank Rules**
   - Upstream transmission/spring inflow $Q_g$ (L/s)
   - Tank invert elevation $z_{\min}$ (m a.s.l.) and operating depths $[h_{\min}, h_{\max}]$ (`h_usable = h_max - h_min`, treating `[0, h_min]` strictly as dead storage)
   - Firefighting standard: simultaneous hydrants $n_f$, flow per hydrant $Q_f$ (L/s), duration $t_f$ (hours), and emergency outage reserve duration $t_r$ (hours)
4. **Pipe Material Catalog & Head-Loss Law**
   - Commercial pipe catalog mapping $DN$ (mm) to external diameter $D_e$ (mm) and wall thickness $s$ (mm), validated for $D_i = D_e - 2s > 0$ and monotonic consistency
   - Primary head-loss formula (`H-W` or `D-W`), `design_velocity_mps`, `aging_roughness_mm`, `sizing_basis` (`"internal_bore"` default or `"nominal_bore"`), and `catalog_overflow_policy` (`"error"` default or `"warn"`)
5. **Hydraulic Design Criteria**
   - Allowable pressure band $[P_{\min}, P_{\max}]$ ($0 \le P_{\min} < P_{\max}$)
   - Maximum diurnal pressure fluctuation $\Delta H_{\max}$ ($> 0$)
   - Maximum allowable velocity $v_{\max}$ and self-cleansing velocity $u_{\mathrm{sc}}$ ($0 \le u_{\mathrm{sc}} < v_{\max}$)
6. **Data-Driven Zoning & Calibration Policy**
   - Choose `zoning.mode: "auto"` (purely data-driven elevation clustering + series `_V` PRV insertion) or `"manual"`
   - Optional explicit `zoning.headloss_margin_m` and `zoning.pressure_buffer_m` (both default to `0.0`)
   - Choose `calibration.non_convergence_policy` (`"error"` default halt via `CalibrationConvergenceError`, or `"best_candidate"` rollback with explicit `CONVERGENCE_FAILED` reporting)

---

## Step 2: Execute `wds_engine.py`

Always write outputs to an isolated per-project folder outside the code-only `WDS_Package_v2/` directory:

```bash
# Config-driven execution
python WDS_Package_v2/wds_engine.py --config <config.yaml> --output <output_dir> --auto-upsize

# Interactive 6-stage terminal wizard (no config file needed)
python WDS_Package_v2/wds_engine.py
```

---

## Step 3: Automated Verification & Calibration Gate

Inspect `04_Report/qa_qc_summary.json`, `00_Engine_and_Config/solver_backends/source_provenance.json`, all 4 general EPANET `.rpt` files, and `02_SWMM_Verification/SWMM_Verification.rpt`:

1. **Solver Provenance**: Verify `version_verified == true` for both EPANET 2.2 and EPA SWMM 5.2 against local C headers in `external_sources/`.
2. **Topology, Multi-Hop Bypass & Calibration**: Verify `bypass_audit.passed == true` (zero cross-zone bypasses across `[PIPES]`/`[PUMPS]`/`[VALVES]`) and `calibration_summary.convergence_status == "CONVERGED"`.
3. **Pressure & Velocity Compliance**: Verify `0` violations across `Remediated_Peak`, `Remediated_Min`, diurnal swing $\Delta H \le \Delta H_{\max}$, and pipe velocities $\le v_{\max}$; confirm branches $< u_{\mathrm{sc}}$ are flagged for blow-off flushing.
4. **24-Hour EPS Storage Equilibrium**: Verify tank recovery $|h_{24:00} - h_{0:00}| \le 0.02\text{ m}$ and levels remain strictly within $[h_{\min}, h_{\max}]$.
5. **EPA SWMM 5.2 Cross-Verification**: Verify dynamic-wave continuity error $< 1.0\%$ and inspect `epanet_vs_swmm_comparison.csv`.

---

## Step 4: Output Package Deliverables

Verify every folder in `<output_dir>/`:
- `00_Engine_and_Config/` — Source provenance & C-API stubs (`solver_backends/`)
- `01_EPANET_Models/` — 4 converged general `.inp` and `.rpt` files (`Baseline`, `Remediated_Peak`, `Remediated_Min`, `Remediated_EPS`)
- `02_SWMM_Verification/` — `SWMM_Verification.inp`, `SWMM_Verification.rpt`, and `epanet_vs_swmm_comparison.csv`
- `03_Figures/` — 4 high-resolution (300 DPI) PNG charts
- `04_Report/` — `WDS_Technical_Report.md`, `WDS_Technical_Report.docx`, `WDS_Hydraulic_Audit.xlsx`, and `qa_qc_summary.json`
