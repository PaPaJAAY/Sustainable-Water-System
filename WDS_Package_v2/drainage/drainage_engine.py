#!/usr/bin/env python3
"""
drainage_engine.py
==================
100% Location-Agnostic Stormwater & Sanitary Collector Design Engine (Module B).

Standalone sibling engine alongside WDS_Package_v2/ and WDS_UI/. Supports:
  - Standalone execution:
      python drainage_engine.py --config my_drainage.yaml --output drainage_out
  - Optional WDS sanitary return-flow bridge:
      python drainage_engine.py --config my_drainage.yaml --output drainage_out --wds-summary path/to/qa_qc_summary.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Union

import yaml

ENGINE_DIR = Path(__file__).resolve().parent
PKG_PARENT = str(ENGINE_DIR.parent)
if PKG_PARENT not in sys.path:
    sys.path.insert(0, PKG_PARENT)
from project_config import DrainageConfiguration, normalize_drainage_config
if not __package__:
    if str(ENGINE_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINE_DIR))
    from collector_network import load_wds_sanitary_bridge, solve_collector_network
    from drainage_report import generate_drainage_excel_audit, generate_drainage_markdown_report
    from swmm_drainage_runner import run_drainage_swmm_verification
else:
    from .collector_network import load_wds_sanitary_bridge, solve_collector_network
    from .drainage_report import generate_drainage_excel_audit, generate_drainage_markdown_report
    from .swmm_drainage_runner import run_drainage_swmm_verification


def execute_drainage_pipeline(
    cfg: Union[DrainageConfiguration, Mapping[str, Any]],
    out_dir: Path,
    wds_summary_path: Optional[Path] = None,
    external_sources_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run full drainage hydrology, DAG collector sizing, EPA SWMM 5.2 verification & report export."""
    cfg = normalize_drainage_config(cfg)
    out_dir = Path(out_dir).resolve()
    swmm_dir = out_dir / "01_SWMM_Model"
    rep_dir = out_dir / "02_Report"
    swmm_dir.mkdir(parents=True, exist_ok=True)
    rep_dir.mkdir(parents=True, exist_ok=True)

    # Optional WDS sanitary return-flow bridge (zero-assumption explicit f_return in (0, 1])
    wds_bridge: Optional[Dict[str, Any]] = None
    san_cfg = cfg.get("sanitary") or {}
    bridge_path = wds_summary_path or (Path(san_cfg["wds_summary_json"]) if san_cfg.get("wds_summary_json") else None)
    if bridge_path is not None:
        wds_bridge = load_wds_sanitary_bridge(
            bridge_path,
            return_factor=san_cfg.get("wds_return_factor"),
            sanitary_peak_factor=float(san_cfg.get("peak_factor", 1.50)),
        )

    print("[1/3] Solving branched DAG hydrology, sanitary accumulation, conduit sizing & drop manholes...")
    solved = solve_collector_network(cfg, wds_bridge=wds_bridge)

    print("[2/3] Running native EPA SWMM 5.2 free-surface Dynamic-Wave verification...")
    swmm_res = run_drainage_swmm_verification(
        cfg,
        solved,
        swmm_dir=swmm_dir,
        external_sources_dir=external_sources_dir,
    )

    print("[3/3] Compiling Drainage_Audit.xlsx, Drainage_Report.md, longitudinal profile PNG & drainage_summary.json...")
    pkg_parent = str(ENGINE_DIR.parent)
    if pkg_parent not in sys.path:
        sys.path.insert(0, pkg_parent)
    from reporting import build_drainage_trunk_profile, plot_drainage_trunk_profile

    trunk_profile = build_drainage_trunk_profile(solved, swmm_res)
    trunk_png = rep_dir / "01_trunk_sewer_longitudinal_profile.png"
    if trunk_profile.get("stations"):
        plot_drainage_trunk_profile(trunk_profile, cfg, trunk_png)

    xlsx_path = generate_drainage_excel_audit(cfg, solved, swmm_res, rep_dir / "Drainage_Audit.xlsx")
    md_path = generate_drainage_markdown_report(cfg, solved, swmm_res, rep_dir / "Drainage_Report.md")

    summary = {
        "project": cfg["project"],
        "system_type": solved["system_type"],
        "wds_bridge": solved["wds_bridge"],
        "discretization_audit": solved.get("discretization_audit"),
        "trunk_sewer_profile": trunk_profile,
        "solved": solved,
        "swmm_verification": swmm_res,
        "data_provenance": cfg.get("data_provenance") or {},
        "deliverables": {
            "swmm_inp": swmm_res["inp_path"],
            "swmm_rpt": swmm_res["rpt_path"],
            "excel_audit": str(xlsx_path),
            "markdown_report": str(md_path),
            "trunk_profile_png": str(trunk_png) if trunk_png.exists() else None,
        },
    }
    (rep_dir / "drainage_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n=== DRAINAGE ENGINE COMPLETE ===")
    print(f"Output Root          : {out_dir}")
    print(f"System Type          : {solved['system_type']} (WDS bridge={solved['wds_bridge'].get('enabled', False)})")
    print(f"Reaches Sized        : {len(solved['reaches'])} | Drop Manholes: {len(solved['drop_manholes'])}")
    print(f"Filling / v_max PASS : {solved['all_filling_pass']} / {solved['all_vmax_pass']}")
    print(f"SWMM 5.2 Continuity  : {swmm_res['continuity_error_pct']}% (PASS={swmm_res['continuity_pass']}, backend={swmm_res['backend']})")
    print(f"SWMM 5.2 Flooding    : {len(swmm_res['flooded_nodes'])} flooded node(s) (PASS={swmm_res['zero_flooding_pass']})")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Location-Agnostic Stormwater & Sanitary Collector Engine (Module B)")
    parser.add_argument("--config", type=str, required=True, help="Path to drainage YAML configuration file")
    parser.add_argument("--output", type=str, default="drainage_output", help="Isolated output directory")
    parser.add_argument("--wds-summary", type=str, default=None, help="Optional path to WDS qa_qc_summary.json for sanitary return-flow bridge")
    parser.add_argument("--external-sources", type=str, default=None, help="Optional path to local external_sources/ directory")
    args = parser.parse_args()

    cfg_path = Path(args.config).resolve()
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    wds_p = Path(args.wds_summary).resolve() if args.wds_summary else None
    ext_p = Path(args.external_sources).resolve() if args.external_sources else None
    execute_drainage_pipeline(cfg, out_dir=Path(args.output), wds_summary_path=wds_p, external_sources_dir=ext_p)


if __name__ == "__main__":
    main()
