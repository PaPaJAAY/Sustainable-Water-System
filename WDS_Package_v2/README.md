# WDS Engineering Automation Framework (v2 — Location-Agnostic & Source-Bound)

A modular, 100% location-agnostic Water Distribution System (WDS) automation framework dynamically bound to local EPANET 2.2 and EPA SWMM 5.2 C source trees in `external_sources/`.

## Architecture (`WDS_Package_v2/`)

| Module / Path | Responsibility |
| :--- | :--- |
| `wds_engine.py` | Main CLI entry point & 6-stage interactive intake wizard (zero silent city defaults) |
| `solver_backends.py` | Dynamic `external_sources/` C-header parser, version-validated `ctypes` DLL bindings (`epanet22.dll` / `swmm5.dll`), native `.inp` I/O (including `[PUMPS]`, `[CURVES]`, `[CONTROLS]`), and SWMM 5.2 Dynamic-Wave cross-verification |
| `hydraulics_sizing.py` | Strict input/CRS/catalog validation, usable-depth tank sizing ($h_{\mathrm{usable}} = h_{\max} - h_{\min}$), explicit `sizing_basis` ($D_i$ vs. $D_{\mathrm{nom}}$), `catalog_overflow_policy`, and Darcy–Weisbach rough-pipe aging check |
| `network_remediator.py` | Directed hydraulic topology validation, multi-hop cross-zone bypass audit (`[PIPES]`, `[PUMPS]`, `[VALVES]`), data-driven elevation zoning, series `_V` PRV insertion, bottleneck upsizing, and auditable closed-loop PRV calibration with rollback & convergence detection |
| `qa_qc_auditor.py` | Programmatic EPANET `.rpt` & SWMM `.rpt` parser and compliance gate across the 4 general scenarios (`Baseline`, `Remediated_Peak`, `Remediated_Min`, `Remediated_EPS`) |
| `report_builder.py` | 300 DPI Matplotlib figures, multi-sheet `openpyxl` audit workbook, `python-docx` and Markdown technical report compilers |
| `config_template.yaml` | Generic YAML configuration template for any municipality (explicit resident + floating population, $Q_g$, $h_0$) |
| `bin/` | Self-contained runtime solver bundle (`EPANET/epanet22.dll` + C headers, `EPA_SWMM/swmm5.dll` + `vcomp140.dll` + C headers) resolved via `Path(__file__).resolve().parent` |
| `drainage/` | Consolidated Module B subpackage — Stormwater & Sanitary Collector Design Engine (`drainage_engine.py`, `drainage_hydrology.py`, `collector_network.py`, `swmm_drainage_runner.py`, `drainage_report.py`, `drainage_config_template.yaml`) |
| `solver_backends/` | Auto-generated C-API reference stubs (`epanet_c_api_stub.py`, `swmm_c_api_stub.py`) and `source_provenance.json` |
| `tests/` | Unified unit & regression test suite (`test_section1a_generalization.py` + `test_drainage_engine.py`) |

## Installation & Tests

```bash
pip install -r requirements.txt
pytest tests/
```

## CLI Usage

```bash
# Run with a project config file (writes outputs to an isolated directory)
python wds_engine.py --config <path/to/config.yaml> --output <path/to/output_dir> --auto-upsize

# Run interactively on any new city / network (no --config)
python wds_engine.py
```

## Generated Run Output Structure (`<output_dir>/`)

- `00_Engine_and_Config/` — Source provenance & C-API stubs
- `01_EPANET_Models/` — 4 converged general `.inp` and `.rpt` files (`Baseline`, `Remediated_Peak`, `Remediated_Min`, `Remediated_EPS`)
- `02_SWMM_Verification/` — Dynamic-wave EPA SWMM 5.2 model (`SWMM_Verification.inp`, `.rpt`) and `epanet_vs_swmm_comparison.csv`
- `03_Figures/` — 4 high-resolution (300 DPI) PNG charts
- `04_Report/` — `WDS_Technical_Report.md`, `WDS_Technical_Report.docx`, `WDS_Hydraulic_Audit.xlsx`, and `qa_qc_summary.json`
