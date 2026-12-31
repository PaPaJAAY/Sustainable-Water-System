"""
WDS_Package_v2.drainage
=======================
Module B — Location-Agnostic Stormwater & Sanitary Collector Design Subpackage.
Dynamically verified via local EPA SWMM 5.2 (external_sources/swmm5.dll).
"""

from __future__ import annotations

from .collector_network import (
    ackers_manning_n_from_ks,
    compare_circular_vs_egg_dwf,
    discretize_drainage_network,
    load_wds_sanitary_bridge,
    solve_collector_network,
    solve_partial_flow_conduit,
    sync_wds_junctions_to_drainage_network,
    validate_collector_network,
    validate_drainage_pipe_catalog,
)
from .drainage_engine import execute_drainage_pipeline
from .drainage_hydrology import (
    BECCIU_TABELLA_9_2_RUNOFF_RANGES,
    BONACCORSO_2020_SICILY_SUBREGIONS,
    MORBIDELLI_2017_SAF_1H_PRESETS,
    MORBIDELLI_2017_SAF_TABLE,
    compute_becciu_probabilistic_rational_k_phi,
    compute_becciu_runoff_phi,
    compute_composite_runoff_from_gis_landuse,
    compute_effective_runoff,
    compute_gev_1h_quantile_mm,
    compute_italian_storage_method_peak,
    compute_rainfall_intensity_mm_hr,
    compute_reach_tc_min,
    derive_scs_cn_from_phi,
    fit_idf_ev1_ln2,
    generate_design_hyetograph,
    resolve_sampling_adjustment,
    resolve_subhourly_scaling_params,
    validate_hydrology_config,
    validate_idf_parameters,
)
from .drainage_report import (
    generate_drainage_excel_audit,
    generate_drainage_markdown_report,
)
from .swmm_drainage_runner import (
    LocalSwmmDrainageBackend,
    build_drainage_swmm_inp,
    locate_external_sources,
    parse_drainage_swmm_rpt,
    run_drainage_swmm_verification,
)

__all__ = [
    "BECCIU_TABELLA_9_2_RUNOFF_RANGES",
    "BONACCORSO_2020_SICILY_SUBREGIONS",
    "MORBIDELLI_2017_SAF_1H_PRESETS",
    "MORBIDELLI_2017_SAF_TABLE",
    "LocalSwmmDrainageBackend",
    "ackers_manning_n_from_ks",
    "build_drainage_swmm_inp",
    "compare_circular_vs_egg_dwf",
    "compute_becciu_probabilistic_rational_k_phi",
    "compute_becciu_runoff_phi",
    "compute_composite_runoff_from_gis_landuse",
    "compute_effective_runoff",
    "compute_gev_1h_quantile_mm",
    "compute_italian_storage_method_peak",
    "compute_rainfall_intensity_mm_hr",
    "compute_reach_tc_min",
    "derive_scs_cn_from_phi",
    "discretize_drainage_network",
    "execute_drainage_pipeline",
    "fit_idf_ev1_ln2",
    "generate_design_hyetograph",
    "generate_drainage_excel_audit",
    "generate_drainage_markdown_report",
    "load_wds_sanitary_bridge",
    "locate_external_sources",
    "parse_drainage_swmm_rpt",
    "resolve_sampling_adjustment",
    "resolve_subhourly_scaling_params",
    "run_drainage_swmm_verification",
    "solve_collector_network",
    "solve_partial_flow_conduit",
    "sync_wds_junctions_to_drainage_network",
    "validate_collector_network",
    "validate_drainage_pipe_catalog",
    "validate_hydrology_config",
    "validate_idf_parameters",
]
