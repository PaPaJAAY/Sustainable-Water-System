"""
solver_backends.py
==================
Thin backwards-compatible facade preserving all historical `solver_backends`
imports while delegating implementation to `WDS_Package_v2/solvers/`.
"""

from __future__ import annotations

from solvers import (
    EngineSourceProvenance,
    EpanetBackend,
    HydraulicGraph,
    SwmmBackend,
    _find_matching_subdir,
    detect_compiler_toolchain,
    initialize_solver_backends,
    is_link_closed,
    is_swmm_continuity_within_tol,
    locate_external_sources,
    parse_epanet_inp,
    parse_epanet_rpt,
    parse_epanet_sources,
    parse_swmm_rpt,
    parse_swmm_sources,
    resolve_status_overrides,
    write_backend_stubs_and_metadata,
    write_epanet_inp,
)

__all__ = [
    "EngineSourceProvenance",
    "EpanetBackend",
    "HydraulicGraph",
    "SwmmBackend",
    "detect_compiler_toolchain",
    "is_link_closed",
    "is_swmm_continuity_within_tol",
    "locate_external_sources",
    "_find_matching_subdir",
    "parse_epanet_sources",
    "parse_swmm_sources",
    "write_backend_stubs_and_metadata",
    "parse_epanet_inp",
    "parse_epanet_rpt",
    "parse_swmm_rpt",
    "resolve_status_overrides",
    "write_epanet_inp",
    "initialize_solver_backends",
]
