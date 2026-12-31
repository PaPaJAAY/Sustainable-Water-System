"""WDS_Package_v2/solvers — Headless EPANET 2.2 & EPA SWMM 5.2 solver backends and C-header provenance."""
from __future__ import annotations

from .epanet_backend import EpanetBackend
from .hydraulic_graph import HydraulicGraph, is_link_closed, resolve_status_overrides
from .inp_io import parse_epanet_inp, parse_epanet_rpt, write_epanet_inp
from .provenance import (
    EngineSourceProvenance,
    _find_matching_subdir,
    detect_compiler_toolchain,
    initialize_solver_backends,
    locate_external_sources,
    parse_epanet_sources,
    parse_swmm_sources,
    write_backend_stubs_and_metadata,
)
from .swmm_backend import SwmmBackend, is_swmm_continuity_within_tol, parse_swmm_rpt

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
