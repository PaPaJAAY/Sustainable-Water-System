"""WDS_Package_v2/reporting — QA/QC compliance auditing, profiles, figures, Excel & doc reports."""
from __future__ import annotations

import importlib
from typing import Any

from .bundle import WdsRunBundle
from .doc_reports import generate_markdown_report, generate_word_report
from .excel_report import generate_excel_audit
from .profiles import build_drainage_trunk_profile, build_wds_hgl_profile
from .qa_qc import (
    build_baseline_comparison_table,
    extract_run_benchmark_metrics,
    parse_epanet_rpt,
    parse_swmm_rpt_continuity,
    run_qa_qc_audit,
)

_LAZY_FIGURE_EXPORTS = frozenset({
    "generate_figures",
    "plot_drainage_trunk_profile",
    "plot_transmission_profile",
    "plot_wds_hgl_profile",
})

__all__ = [
    "WdsRunBundle",
    "build_baseline_comparison_table",
    "build_drainage_trunk_profile",
    "build_wds_hgl_profile",
    "extract_run_benchmark_metrics",
    "generate_excel_audit",
    "generate_figures",
    "generate_markdown_report",
    "generate_word_report",
    "parse_epanet_rpt",
    "parse_swmm_rpt_continuity",
    "plot_drainage_trunk_profile",
    "plot_transmission_profile",
    "plot_wds_hgl_profile",
    "run_qa_qc_audit",
]


def __getattr__(name: str) -> Any:
    """Lazily load Matplotlib-backed figure functions on first access."""
    if name in _LAZY_FIGURE_EXPORTS:
        figures_mod = importlib.import_module(".figures", __name__)
        value = getattr(figures_mod, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _LAZY_FIGURE_EXPORTS)
