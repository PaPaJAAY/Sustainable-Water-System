# Sustainable Water System

Location-agnostic engineering design and verification of municipal pressurized water distribution systems (Module A) and free-surface urban drainage collectors (Module B).

## Language

**Project Configuration**:
The complete, explicit set of engineering inputs governing a municipal water study, composed of a **WDS Configuration**, a **Drainage Configuration**, or both.
_Avoid_: Settings, project params, workspace config, app state

**WDS Configuration**:
The explicit engineering specification for a pressurized water distribution study (Module A), covering project identity and projected coordinate system, demographics and diurnal demand, network topology, source yield and storage rules, commercial pipe catalog, hydraulic criteria, elevation zoning, calibration policy, and N-1 reliability thresholds.
_Avoid_: Engine config, WDS params, Module A settings

**Drainage Configuration**:
The explicit engineering specification for a free-surface stormwater or sanitary collector study (Module B), covering system type, rainfall hydrology and runoff rules, sanitary return-flow bridge parameters, conduit catalog, hydraulic criteria, and branched collector topology.
_Avoid_: Drainage params, Module B settings

**Baseline Network**:
The initial hydraulic network assembled from raw spatial layers or an imported network definition prior to elevation zoning, PRV calibration, or bottleneck remediation.
_Avoid_: Starter model, live model, raw network

**Readiness Evaluation**:
The pre-flight verification of a **Project Configuration** and its **Baseline Network** against coordinate system, catalog, zero-assumption input, network topology, and collector graph gates prior to simulation.
_Avoid_: Pre-flight check, validation strip, live state

**Altofonte Calibration Profile**:
The authoritative primary workspace preset for Comune di Altofonte (Palermo, Sicily; ISTAT `082005`, ATO 1 Palermo, Aqueducts `19PA00AQ0005` / `19PA00AQ0085`, `EPSG:32632` TINITALY 10 m DEM) grounded in PRGA Sicilia 2010 (`All.02`), R.D. 1775/1933, D.Lgs. 152/2006 Art. 94, EU WFD 2000/60/CE, and Prof. G. T. Aronica Exercises #1–#3.

**Spring Box & Gravity Transmission (Module 0 / Exe #1)**:
The upstream spring-capture chamber (sedimentation basin, Thomson V-notch weir, valveless overflow, bottom drain, and Art. 94 protection zones) and Darcy-Weisbach gravity transmission main verified across unlowered siphon, lowered clean, and lowered aged EPANET 2.2 scenarios plus Joukowsky/Allievi-Michaud water hammer and air/scour valve schedules.

**Egg-Shaped Collector (*Ovoidale*)**:
An EPA SWMM 5.2 `EGG` cross-section conduit (`wMax = 2/3 yFull`, `aFull = 0.5105 yFull²`, `rFull = 0.1931 yFull`) sized to satisfy storm peak capacity (`y/D ≤ 0.70`) while concentrating low dry-weather flow (DWF) to maintain self-cleansing velocity and boundary shear stress `τ₀ = ρ g R S₀`.
