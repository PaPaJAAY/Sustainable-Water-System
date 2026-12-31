"""Headless Mode 1/2/3 water-cycle runner, compliance scorecard & RunArchive packaging."""
from __future__ import annotations

from .archive import (
    RunArchive,
    collect_run_deliverables,
    discover_completed_runs,
    load_run_archive,
    slugify_project_name,
)
from .runner import (
    WaterCycleRunRequest,
    WaterCycleRunResult,
    build_master_scorecard,
    evaluate_module_a_compliance,
    evaluate_module_b_compliance,
    run_water_cycle,
)

__all__ = [
    "RunArchive",
    "WaterCycleRunRequest",
    "WaterCycleRunResult",
    "build_master_scorecard",
    "collect_run_deliverables",
    "discover_completed_runs",
    "evaluate_module_a_compliance",
    "evaluate_module_b_compliance",
    "load_run_archive",
    "run_water_cycle",
    "slugify_project_name",
]
