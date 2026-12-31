"""WDS_Package_v2/remediation — Topology validation, elevation zoning & PRV calibration."""
from __future__ import annotations

from .calibration import (
    VALID_NON_CONVERGENCE_POLICIES,
    CalibrationConvergenceError,
    _evaluate_candidate,
    _run_model,
    remediate_and_calibrate,
)
from .topology import (
    NON_PRV_VALVE_TYPES,
    _build_directed_hydraulic_graph,
    _source_ids,
    validate_network_topology,
    verify_zero_parallel_bypass,
)
from .zoning import (
    _estimate_source_head_bounds,
    audit_zone_connectivity_and_loops,
    auto_cluster_zones_and_prvs,
    build_epanet_scenario_model,
)
