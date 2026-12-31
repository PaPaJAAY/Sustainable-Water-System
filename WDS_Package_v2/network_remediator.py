"""
network_remediator.py
=====================
Thin backwards-compatible facade preserving all historical `network_remediator`
imports while delegating implementation to `WDS_Package_v2/remediation/`.
"""

from __future__ import annotations

from remediation import (
    NON_PRV_VALVE_TYPES,
    VALID_NON_CONVERGENCE_POLICIES,
    CalibrationConvergenceError,
    _build_directed_hydraulic_graph,
    _estimate_source_head_bounds,
    _evaluate_candidate,
    _run_model,
    _source_ids,
    auto_cluster_zones_and_prvs,
    build_epanet_scenario_model,
    remediate_and_calibrate,
    validate_network_topology,
    verify_zero_parallel_bypass,
)

__all__ = [
    "VALID_NON_CONVERGENCE_POLICIES", "NON_PRV_VALVE_TYPES",
    "CalibrationConvergenceError", "_source_ids", "_build_directed_hydraulic_graph",
    "validate_network_topology", "verify_zero_parallel_bypass",
    "_estimate_source_head_bounds", "auto_cluster_zones_and_prvs",
    "build_epanet_scenario_model", "_run_model", "_evaluate_candidate",
    "remediate_and_calibrate",
]
