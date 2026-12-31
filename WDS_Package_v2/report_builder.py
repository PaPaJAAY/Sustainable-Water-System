"""
report_builder.py
=================
Thin backwards-compatible facade delegating profile builders, Matplotlib figures,
Excel audit compilation, and Word/Markdown reports to `WDS_Package_v2/reporting/`.
"""

from __future__ import annotations

from typing import Any

import reporting
from reporting import (
    WdsRunBundle,
    build_drainage_trunk_profile,
    build_wds_hgl_profile,
    generate_excel_audit,
    generate_markdown_report,
    generate_word_report,
)

_LAZY_FIGURE_EXPORTS = frozenset({
    "generate_figures",
    "plot_drainage_trunk_profile",
    "plot_wds_hgl_profile",
})

__all__ = [
    "WdsRunBundle",
    "build_wds_hgl_profile", "plot_wds_hgl_profile",
    "build_drainage_trunk_profile", "plot_drainage_trunk_profile",
    "generate_figures", "generate_excel_audit",
    "generate_word_report", "generate_markdown_report",
]


def __getattr__(name: str) -> Any:
    """Defer figure exports to reporting.__getattr__ so Matplotlib stays lazy."""
    if name in _LAZY_FIGURE_EXPORTS:
        value = getattr(reporting, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _LAZY_FIGURE_EXPORTS)
