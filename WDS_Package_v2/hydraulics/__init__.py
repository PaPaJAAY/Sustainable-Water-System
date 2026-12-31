"""WDS_Package_v2/hydraulics — Headless Module A demographics, validation, sizing & reliability."""
from __future__ import annotations

from .demographics import (
    PRGA_SICILIA_DOTAZIONE_CLASSES,
    _allocate_resident_and_floating_peak_demands,
    allocate_population_with_provenance,
    build_sii_governance_audit,
    compute_prga_sicilia_demand_audit,
    compute_textbook_peaking_factors,
    resolve_demographic_demands,
)
from .reliability import (
    _bfs_reachable,
    _build_active_undirected_links,
    _estimate_topological_pipe_flows,
    _get_node_boundary_flags,
    _solve_pda_python_fallback,
    _tarjan_find_bridges,
    design_isolation_valve_plan,
    identify_critical_break_candidates,
    run_n_minus_1_reliability_audit,
)
from .sizing import (
    _compute_clean_friction_loss_m,
    analyze_pipe_catalog_multi_constraint,
    clamp_steady_tank_heads,
    colebrook_white_f,
    compute_conti_fire_flow_lps,
    compute_engineering_sizing,
    compute_iwa_leakage_pressure_audit,
    compute_reservoir_siting_window,
    compute_tank_geometry,
    compute_tank_storage_mass_balance,
    evaluate_reservoir_siting,
    select_optimal_tank_site_from_siting,
    size_adduction_pipeline,
    size_feed_pipe,
    size_initial_network_pipes,
    size_reservoir_appurtenances,
    size_source_to_tank_transmission,
    synthesize_baseline_network,
    synthesize_network_from_gis,
    water_kinematic_viscosity_m2s,
)
from .transmission import (
    analyze_gravity_transmission_pipeline,
    size_spring_box,
)
from .validation import (
    PN_BAR_TO_METERS,
    VALID_ASPECT_RATIO_MODES,
    VALID_DEMAND_ALLOCATION_METHODS,
    VALID_FLOATING_ALLOCATION_MODES,
    VALID_HEADLOSS_FORMULAS,
    VALID_N_MINUS_1_DEMAND_BASES,
    VALID_OVERFLOW_POLICIES,
    VALID_SIZING_BASES,
    VALID_TANK_SHAPES,
    _is_finite_number,
    detect_source_and_primary_feed,
    resolve_source_and_primary_feed,
    validate_config_inputs,
    validate_pipe_catalog,
    validate_project_inputs,
)
