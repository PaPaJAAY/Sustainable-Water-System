# Sustainable Water System — Dual-Solver Municipal Water Cycle Engine & WDS Studio

![Python](https://img.shields.io/badge/Python-3.11%2B-0B1F3A?style=flat-square&logo=python&logoColor=white)
![EPANET 2.2](https://img.shields.io/badge/EPANET-2.2%20C--API-0D9488?style=flat-square)
![EPA SWMM 5.2.4](https://img.shields.io/badge/EPA%20SWMM-5.2.4%20C--API-0369A1?style=flat-square)
![Streamlit 1.68](https://img.shields.io/badge/Streamlit-1.68-1E3A5F?style=flat-square&logo=streamlit&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-139%2B%20pytest%20%2F%20AppTest-14B8A6?style=flat-square)
![Core](https://img.shields.io/badge/Architecture-Headless%20Core-0B1F3A?style=flat-square)
[![ORCID](https://img.shields.io/badge/ORCID-0009--0003--0113--4959-A6CE39?style=flat-square&logo=orcid&logoColor=white)](https://orcid.org/0009-0003-0113-4959)

**A location-agnostic, end-to-end computational hydraulics engine (`WDS_Package_v2`) and interactive Streamlit engineering studio (`WDS_UI`) that transforms raw terrain (`DEM`/`DSM`), OpenStreetMap street networks, and rainfall statistics into regulator-ready EPANET 2.2 and EPA SWMM 5.2.4 municipal water cycle designs.**

Developed by **Javad Golestani Nasab** (MSc in *Sustainable Engineering for Water-related Risks*, University of Messina · Erasmus+ Exchange at *Università degli Studi di Napoli Federico II*).

---

## System Architecture

![WDS_Package_v2 Headless Core Architecture](docs/linkedin_assets/slide_02.png)

- **`WDS_Package_v2/` (Headless Core Engine):** Pure Python — strictly zero Streamlit or Plotly imports (enforced by automated architecture tests).
  - `spatial/` — OpenStreetMap (`osmium`/Overpass) routing, `TINITALY 10 m DEM` bilinear sampling, **Google GEM-15 v1.1** (`15 m` bare-earth DTM + surface DSM via STAC), **Sicily PTA/SIPTAS (`EPSG:23033`)** compatibility, CRS/UTM metric projection.
  - `hydraulics/` — Module 0 spring-capture sizing (sedimentation basin, Thomson V-notch weir, Art. 94 protection zones, Joukowsky/Allievi-Michaud water hammer), 6-step `σ_DEM`-buffered reservoir siting, diurnal + firefighting + emergency storage mass balance, Tarjan SPOF bridge detection, and Pressure-Driven Analysis (PDA) N-1 reliability.
  - `remediation/` — Automated elevation zoning, closed-loop PRV calibration, multi-hop cross-zone bypass auditing, and bottleneck upsizing.
  - `drainage/` — Module B free-surface urban drainage with **Bonaccorso, Brigandì & Aronica (2020)** 4-parameter GEV simple-scaling (`P60_med`), **Morbidelli et al. (2017)** Sampling Adjustment Factor (SAF), **Becciu et al. (1997)** flood-wave celerity (`1.5×v`), and egg-shaped (*ovoidale*) self-cleansing collector sizing verified in EPA SWMM 5.2 `DYNWAVE`.
  - `solvers/` — Thread-safe `ctypes` bindings to local `epanet22.dll` and `swmm5.dll`, C-header version-provenance checks (`VERSION 52004`), unified `EpanetBackend.solve_model()`, shared status-aware `HydraulicGraph` (excludes all `CLOSED` links), and fail-closed canonical `.rpt` continuity parsing.
  - `water_cycle/` & `reporting/` — Unified Mode 1 (`A→B`), Mode 2 (`WDS-Only`), and Mode 3 (`Drainage-Only`) `WaterCycleRunner`, typed `RunArchive` discovery, Google Earth `.kmz`, Excel QA/QC workbooks, Word/Markdown reports, 300-DPI figures, and unified `.zip` deliverables.
- **`WDS_UI/` (Interactive Engineering Studio):** Native Streamlit 1.68 workspace featuring mode-aware workflow tabs, a 5-stage pre-flight readiness gate, interactive terrain tank siting, live C-solver execution feedback, and top-pinned `.kmz`/`.zip` exports.

![WDS Studio Live UI](docs/linkedin_assets/slide_03.png)

---

## Verified Case Study Benchmarks — Comune di Altofonte (Palermo, Sicily)

| Module | Engineering Problem | Verified Solver Outcome |
| :--- | :--- | :--- |
| **Module 0** *(Gravity Main, Exe #1)* | `5.27 km` DN200 steel main, `313 m` gross drop, crest `8.91 m` above spring | Siphon cavitation risk (**`-9.36 m`**) eliminated via invert lowering (**`+2.60 m`**) + 3 break-pressure PRVs; clean (`ε=0.1 mm`) & aged (`ε=1.0 mm`) pass with **`0` warnings**. |
| **Module A** *(95-Node Looped Run)* | Steep terrain across automated municipal OSM/DEM graph | **`21.58–67.48 m`** · **`0` violations** · `18 PRVs · 8 zones` · `EPS |Δh| = 0.0 m` · SWMM continuity **`-0.72%`**. |
| **Module A** *(Exe #2, 23-Node)* | Baseline unzoned pressure reaches `123.72 m` (`21/23` failing `≤ 50 m`) | **`23/23 PASS`** (`15.95–48.94 m`, `ΔH ≤ 3.82 m`), 4 zones / 6 PRVs, `2,023.5 m³` two-compartment tank (`0.72 m` 24-hr EPS swing). |
| **Module B** *(Urban Drainage)* | Branched collector DAG with drop manholes & sub-hourly extreme rainfall | `94` reaches / `66` drop manholes verified in EPA SWMM 5.2 `DYNWAVE` (`-0.066%` continuity, `0` flooded nodes); Exe #3 egg-shaped collectors (`0.55–0.80 m/s` DWF). |

![Module A PRV Zoning & Longitudinal HGL](docs/linkedin_assets/slide_04.png)

![Module B Urban Drainage & GEV Scaling](docs/linkedin_assets/slide_06.png)

---

## Quickstart & Verification

```powershell
# Clone WITH forked EPANET 2.2 & EPA SWMM 5.2 upstream solver submodules
git clone --recurse-submodules https://github.com/PaPaJAAY/Sustainable-Water-System.git
cd Sustainable-Water-System

# Launch WDS Studio (Streamlit)
WDS_UI\.venv\Scripts\python.exe -B -m streamlit run WDS_UI/app.py

# Run full automated core + UI test suite (zero bytecode inside WDS_Package_v2/)
WDS_UI\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider WDS_Package_v2/tests WDS_UI/tests
```

## Forked Upstream Solver Repositories (Git Submodules)

This repository binds directly to local compiled C libraries (`epanet22.dll`, `swmm5.dll`) and verifies C-header version provenance (`epanet2*.h`, `consts.h`). The official upstream repositories are forked and linked as Git submodules inside `upstream_solvers/`:

| Solver | Forked Repository (Linked Submodule) | Original Upstream | Local Path |
| :--- | :--- | :--- | :--- |
| **EPANET 2.2** | [`PaPaJAAY/EPANET2.2`](https://github.com/PaPaJAAY/EPANET2.2) | [`USEPA/EPANET2.2`](https://github.com/USEPA/EPANET2.2) | `upstream_solvers/EPANET2.2` |
| **EPA SWMM 5.2** | [`PaPaJAAY/Stormwater-Management-Model`](https://github.com/PaPaJAAY/Stormwater-Management-Model) | [`USEPA/Stormwater-Management-Model`](https://github.com/USEPA/Stormwater-Management-Model) | `upstream_solvers/SWMM5.2` |

---

## Scientific & Regulatory References

- **Bonaccorso, B., Brigandì, G., & Aronica, G. T. (2020).** *Regional sub-hourly extreme rainfall estimates in Sicily under a scale invariance framework.* Water Resources Management, DOI [`10.1007/s11269-020-02667-5`](https://doi.org/10.1007/s11269-020-02667-5).
- **Morbidelli, R., et al. (2017).** *Effect of temporal aggregation on the estimate of annual maximum rainfall depths.* Journal of Hydrology, 554:710–720.
- **Becciu, G., & Paoletti, A.** *Costruzioni Idrauliche* (flood-wave celerity `1.5×v` kinematic routing).
- **Regulatory Framework:** EU Water Framework Directive (`2000/60/CE`), Italian `D.Lgs. 152/2006` (Art. 94 & 121), `R.D. 1775/1933`, `PRGA Sicilia 2010` (`All.02`), `PTA/SIPTAS` (`EPSG:23033`).

---

## Public Release & Zenodo DOI Checklist

Before pushing to a public GitHub repository:
1. Confirm `.gitignore` excludes `Presentations/`, `SOURCES_FILES/`, `external_sources/`, `WDS_UI/.venv/`, `WDS_UI/workspace_runs/`, and raw GeoTIFF/PBF files.
2. Confirm your chosen license (placeholder: `MIT` in `CITATION.cff`).
3. Create a GitHub Release (`v2.0.0`), enable the repo in [Zenodo](https://zenodo.org/) to mint a permanent **citable DOI**, and add the DOI + your ORCID to `CITATION.cff` and LinkedIn **Publications**.
4. Enable **GitHub Pages** serving `docs/portfolio/` to publish the permanent free engineering portfolio (`index.html`).

## Citation & Contact

Machine-readable citation metadata is provided in [`CITATION.cff`](CITATION.cff).

- **Author:** Javad Golestani Nasab
- **ORCID:** [0009-0003-0113-4959](https://orcid.org/0009-0003-0113-4959)
- **GitHub:** [github.com/PaPaJAAY/Sustainable-Water-System](https://github.com/PaPaJAAY/Sustainable-Water-System)
- **Live Portfolio:** [papajaay.github.io](https://papajaay.github.io/)
- **LinkedIn:** [linkedin.com/in/javad-golestani-nasab](https://www.linkedin.com/in/javad-golestani-nasab/)
- **Email:** `javad.golestani5@gmail.com`
