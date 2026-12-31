"""Authoritative Altofonte (PA, Sicily) calibration configs grounded in SOURCES_FILES & course exercises."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, List, Optional

from spatial.standards import PRESET_ALTOFONTE_SICILY

_PACKAGE_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_WORKSPACE_ROOT = _PACKAGE_DIR.parent

# Official territorial & regulatory metadata (PRGA Sicilia 2010, PTA Sicilia, R.D. 1775/1933, D.Lgs. 152/2006)
ALTOFONTE_METADATA: Dict[str, Any] = {
    "municipality": "Altofonte",
    "province": "Palermo",
    "region": "Sicilia",
    "istat_code": "082005",
    "ato": "ATO 1 Palermo",
    "crs_epsg": "EPSG:32632",
    "crs_description": "WGS 84 / UTM Zone 32N (TINITALY 10 m DEM & official project models)",
    "aqueducts": [
        {
            "code": "19PA00AQ0005",
            "name": "Acquedotto di Altofonte",
            "scope": "Comunale",
            "system_id": "1182",
            "sovrambito_linked": False,
        },
        {
            "code": "19PA00AQ0085",
            "name": "Acquedotto Consortile Biviere",
            "scope": "Intercomunale",
            "system_id": "1184",
            "sovrambito_linked": False,
        },
    ],
    "hydrographic_basin": "Oreto (R 19 039)",
    "hydrogeological_basin": "Monti di Palermo (R19MP)",
    "siptas_reference": {
        "siptas_crs_epsg": "EPSG:23033",
        "hydrographic_basin_code": "R19039",
        "hydrogeological_basin_code": "R19MP",
        "t_gestori_ato": "ATO 1 Palermo",
        "source_docs": [
            "PTA Sicilia ALL.21.4 (SIPTAS Manuale Utente, 2007)",
            "PTA Sicilia ALL.21.6 (SIPTAS Modello dei Dati, 2007)",
        ],
    },
    "protection_zones_dlgs152_art94_m": {
        "tutela_assoluta_m": 10.0,
        "rispetto_m": 200.0,
        "protezione_m": 1000.0,
    },
    "rd_1775_1933_tribunal": "Tribunale Regionale delle Acque Pubbliche di Palermo (Art. 138)",
    "prga_class": "Class 2 (5,000-10,000 inh.; All.02 2008: 10,031 inh., Q_med=31.3 L/s, Q_g=45.5 L/s, 987,077 m3/yr)",
    "dem_reference": "TINITALY 10 m DTM (w42085_s10.tif, EPSG:32632)",
}

# Exact 24-hour diurnal multipliers alpha_h from Project files/Reports/1Hourly_Time_Pattern_alpha_h.xlsx
# and Exercise n.2.pdf Slide 5 (mean = 1.00004, min = 0.520 at h03, max = 1.464 at h13).
ALTOFONTE_DIURNAL_PATTERN_24H: List[float] = [
    0.620, 0.550, 0.520, 0.540, 0.540, 0.620,
    0.850, 1.075, 1.225, 1.225, 1.235, 1.409,
    1.464, 1.337, 1.250, 1.225, 1.210, 1.210,
    1.225, 1.250, 1.075, 0.900, 0.825, 0.620,
]

# Exact 10-reach combined sewer subcatchment parameters from Project files/Reports/Exe3/Exe3_Combined_Sewer.inp
# Ground elevation = SWMM invert + 3.50 m cover/depth; slope = 0.005 m/m; Manning n = 0.0125 (Ks = 80 m^(1/3)/s).
ALTOFONTE_EXE3_SUBCATCHMENTS: List[Dict[str, Any]] = [
    {"id": "N1", "invert_m": 275.000, "ground_elev_m": 278.500, "area_ha": 4.30, "pct_imperv": 80.0, "width_m": 286.7, "slope_pct": 0.50, "cn": 95.0, "phi": 0.78, "dwf_lps": 4.20, "length_to_next_m": 300.0},
    {"id": "N2", "invert_m": 273.500, "ground_elev_m": 277.000, "area_ha": 3.80, "pct_imperv": 78.0, "width_m": 249.2, "slope_pct": 0.50, "cn": 95.0, "phi": 0.77, "dwf_lps": 3.70, "length_to_next_m": 305.0},
    {"id": "N3", "invert_m": 271.975, "ground_elev_m": 275.475, "area_ha": 1.10, "pct_imperv": 75.0, "width_m": 73.8, "slope_pct": 0.50, "cn": 94.0, "phi": 0.75, "dwf_lps": 1.00, "length_to_next_m": 298.0},
    {"id": "N4", "invert_m": 270.485, "ground_elev_m": 273.985, "area_ha": 1.20, "pct_imperv": 98.0, "width_m": 222.2, "slope_pct": 0.50, "cn": 98.0, "phi": 0.89, "dwf_lps": 1.20, "length_to_next_m": 108.0},
    {"id": "N5", "invert_m": 269.945, "ground_elev_m": 273.445, "area_ha": 4.80, "pct_imperv": 73.0, "width_m": 417.4, "slope_pct": 0.50, "cn": 94.0, "phi": 0.74, "dwf_lps": 4.60, "length_to_next_m": 230.0},
    {"id": "N6", "invert_m": 268.795, "ground_elev_m": 272.295, "area_ha": 0.90, "pct_imperv": 79.0, "width_m": 64.7, "slope_pct": 0.50, "cn": 95.0, "phi": 0.77, "dwf_lps": 0.80, "length_to_next_m": 278.0},
    {"id": "N7", "invert_m": 267.405, "ground_elev_m": 270.905, "area_ha": 0.80, "pct_imperv": 77.0, "width_m": 78.8, "slope_pct": 0.50, "cn": 95.0, "phi": 0.76, "dwf_lps": 0.80, "length_to_next_m": 203.0},
    {"id": "N8", "invert_m": 266.390, "ground_elev_m": 269.890, "area_ha": 2.20, "pct_imperv": 90.0, "width_m": 117.3, "slope_pct": 0.50, "cn": 97.0, "phi": 0.84, "dwf_lps": 2.10, "length_to_next_m": 375.0},
    {"id": "N9", "invert_m": 264.515, "ground_elev_m": 268.015, "area_ha": 3.50, "pct_imperv": 72.0, "width_m": 209.0, "slope_pct": 0.50, "cn": 94.0, "phi": 0.73, "dwf_lps": 3.40, "length_to_next_m": 335.0},
    {"id": "N10", "invert_m": 262.840, "ground_elev_m": 266.340, "area_ha": 1.40, "pct_imperv": 81.0, "width_m": 96.6, "slope_pct": 0.50, "cn": 96.0, "phi": 0.79, "dwf_lps": 1.40, "length_to_next_m": 290.0},
]

_ALTOFONTE_EXE3_OUTFALL = {
    "id": "N11",
    "invert_m": 261.390,
    "ground_elev_m": 264.890,
}

_ALTOFONTE_PIPE_CATALOG = [
    {"dn": 80, "de_mm": 90.0, "s_mm": 4.5, "pn_bar": 16.0, "material": "HDPE PE100"},
    {"dn": 100, "de_mm": 110.0, "s_mm": 5.0, "pn_bar": 16.0, "material": "HDPE PE100"},
    {"dn": 125, "de_mm": 140.0, "s_mm": 5.5, "pn_bar": 16.0, "material": "HDPE PE100"},
    {"dn": 150, "de_mm": 160.0, "s_mm": 6.2, "pn_bar": 16.0, "material": "HDPE PE100"},
    {"dn": 200, "de_mm": 219.1, "s_mm": 4.0, "pn_bar": 16.0, "material": "Steel/DI Series A"},
    {"dn": 250, "de_mm": 273.0, "s_mm": 4.0, "pn_bar": 16.0, "material": "Steel/DI Series A"},
    {"dn": 300, "de_mm": 323.9, "s_mm": 4.5, "pn_bar": 16.0, "material": "Steel/DI Series A"},
]


def _opt_path(path: Path) -> Optional[Path]:
    return path.resolve() if path.exists() else None


def resolve_altofonte_assets(workspace_root: Optional[Path] = None) -> Dict[str, Optional[Path]]:
    """Locate authoritative Altofonte project files under Project files/."""
    root = Path(workspace_root).resolve() if workspace_root is not None else _DEFAULT_WORKSPACE_ROOT
    pf = root / "Project files"
    rep = pf / "Reports"
    return {
        "dem_tinitaly_tif": _opt_path(pf / "w42085_s10" / "w42085_s10" / "w42085_s10.tif"),
        "exe1_siphon_inp": _opt_path(rep / "Exe1" / "Exe1_Gravity_Pipeline_Siphon.inp"),
        "exe1_lowered_inp": _opt_path(rep / "Exe1" / "Exe1_Gravity_Pipeline_Lowered.inp"),
        "exe1_wss_kmz": _opt_path(rep / "LOC_Altofonte" / "wss.kmz"),
        "exe2_baseline_inp": _opt_path(rep / "Exe2" / "Exe2_Altofonte_Baseline.inp"),
        "exe2_network_geojson": _opt_path(rep / "LOC_Altofonte" / "Altofonte_network.geojson"),
        "exe3_sewer_inp": _opt_path(rep / "Exe3" / "Exe3_Combined_Sewer.inp"),
        "diurnal_xlsx": _opt_path(rep / "1Hourly_Time_Pattern_alpha_h.xlsx"),
    }


def build_altofonte_transmission_config(
    scenario: str = "project_design",
    workspace_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build calibrated Exercise #1 Spring Box & Gravity Transmission Pipeline configuration for Altofonte."""
    assets = resolve_altofonte_assets(workspace_root)
    if scenario == "prga_2008_all02":
        q_g_lps = 45.50
        yield_basis = "PRGA Sicilia 2010 All.02 p.22 Altofonte Q_max,day = 45.50 L/s (ISTAT 10,031 inh.)"
    elif scenario == "project_design":
        q_g_lps = 42.62
        yield_basis = "Altofonte Project Design Q_g = alpha_g * Q_avg = 1.453674 * 29.3162 = 42.62 L/s"
    else:
        raise ValueError(f"Unsupported Altofonte scenario '{scenario}'. Use 'project_design' or 'prga_2008_all02'.")

    return {
        "enabled": True,
        "scenario": scenario,
        "municipality": "Altofonte",
        "crs_epsg": "EPSG:32632",
        "q_g_lps": q_g_lps,
        "yield_basis": yield_basis,
        "spring_head_m": 798.00,
        "head_tank_elev_m": 485.00,
        "profile_inp_path": str(assets["exe1_siphon_inp"]) if assets["exe1_siphon_inp"] else None,
        "pipe_dn_mm": 200.0,
        "pipe_de_mm": 219.1,
        "pipe_s_mm": 4.0,
        "pipe_di_mm": 211.1,
        "pipe_pn_bar": 16.0,
        "roughness_clean_mm": 0.10,
        "roughness_aged_mm": 1.00,
        "trench_lower_max_elev_m": 794.00,
        "min_crest_pressure_m": 5.0,
        "water_hammer_celerity_mps": 1200.0,
        "valve_closure_time_s": 30.0,
        "prv_stations": [
            {"id": "PRV_MID1", "node": "N150", "setting_m": 30.0},
            {"id": "PRV_MID2", "node": "N210", "setting_m": 30.0},
            {"id": "PRV_END", "node": "N268", "setting_m": 10.0},
        ],
        "fcv_flow_lps": q_g_lps,
        "spring_box": {
            "sed_width_m": 1.0,
            "sed_depth_m": 0.30,
            "sed_length_m": 2.0,
            "particle_diam_mm": 0.20,
            "weir_h0_m": 0.20,
            "weir_p_m": 0.30,
            "weir_half_angle_deg": 62.0,
            "weir_mu": 0.60,
            "overflow_h0_m": 0.15,
            "overflow_hb_m": 0.25,
            "drain_length_m": 1.0,
            "drain_width_m": 1.0,
            "drain_h_max_m": 1.0,
            "drain_h_min_m": 0.05,
            "drain_time_min": 10.0,
            "drain_mu": 0.60,
        },
        "protection_zones_dlgs152_art94_m": copy.deepcopy(
            ALTOFONTE_METADATA["protection_zones_dlgs152_art94_m"]
        ),
    }


def build_altofonte_wds_config(
    scenario: str = "project_design",
    workspace_root: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build authoritative Altofonte WDS (Module A / Exercise #2) configuration."""
    assets = resolve_altofonte_assets(workspace_root)
    alpha_g = 45.5 / 31.3  # 1.4536741... from PRGA All.02 p.22

    if scenario == "project_design":
        p_res = 9742
        q_res = 260.0
        q_avg = round((p_res * q_res) / 86400.0, 4)  # 29.3162 L/s
        q_fire = 18.73  # Conti: 6 * sqrt(9.742) = 18.727 L/s
        title = "Altofonte (PA, Sicily) — Integrated Urban Water Cycle Design (P=9,742)"
        inflow_basis = (
            "Altofonte continuous balancing inflow Q_avg = 29.3162 L/s (Exe 2 24h EPS); "
            "external aqueduct sized at Q_g = 42.62 L/s"
        )
        dem_note = "Design population P_r = 9,742 inh., PRGA All.02 Appendice A Class 2 dotazione q_r = 260 L/(inh·d)."
    elif scenario == "prga_2008_all02":
        p_res = 10031
        q_res = 270.0  # Implied by All.02 p.22 table: 10,031 * 270 / 86,400 = 31.347 ≈ 31.3 L/s (App. A prints 260)
        q_avg = round((p_res * q_res) / 86400.0, 4)  # 31.3469 L/s
        q_fire = 19.00  # Conti: 6 * sqrt(10.031) = 19.003 L/s
        title = "Altofonte (PA, Sicily) — PRGA Sicilia 2010 All.02 Benchmark (P=10,031)"
        inflow_basis = (
            "PRGA Sicilia 2010 All.02 p.22 table row for Altofonte (ISTAT 01/01/2008): "
            "Q_med = 31.3 L/s (987,077 m3/yr), Q_max,day = 45.5 L/s (implied 270 L/ab/g; Appendice A prints 260)"
        )
        dem_note = (
            "PRGA Sicilia 2010 All.02 p.22: P_r = 10,031 inh., Q_med = 31.3 L/s (implied 270 L/ab/g); "
            "Appendice A p.40 prints 260 L/ab/g (+10 L/ab/g table discrepancy flagged)."
        )
    else:
        raise ValueError(f"Unsupported Altofonte scenario '{scenario}'. Use 'project_design' or 'prga_2008_all02'.")

    return {
        "project": {
            "title": title,
            "municipality": "Altofonte",
            "crs_epsg": "EPSG:32632",
            "author": "Sustainable Water Systems — Altofonte Calibration",
        },
        "assumptions": [
            "Calibrated explicitly for Comune di Altofonte (PA, Sicily) — ISTAT 082005, ATO 1 Palermo, Acquedotto 19PA00AQ0005.",
            dem_note,
            "CRS EPSG:32632 (WGS 84 / UTM Zone 32N) matching TINITALY 10 m DEM (w42085_s10.tif) and official Exe 1/2 models.",
            "PRGA Sicilia 2010 (DPCM 04/03/1996): 170 L/ab/g domestic + 35 L/ab/g non-domestic (Class 2) + 20% losses; R.D. 1775/1933 Art. 6 piccola derivazione (<= 100 L/s).",
            "D.Lgs. 152/2006 Art. 94 source protection zones: 10 m tutela assoluta, 200 m rispetto, 1,000 m protezione.",
            "Service pressure band [15.0, 50.0] m, max diurnal swing 15.0 m, v <= 2.0 m/s (ARERA RQTI Del. 917/2017/R/idr & D.Lgs. 18/2023 PSA).",
        ],
        "demographics": {
            "resident_population": p_res,
            "resident_per_capita_lpd": q_res,
            "floating_population": 0,
            "floating_same_unit_demand": True,
            "floating_per_capita_lpd": q_res,
            "floating_allocation_mode": "uniform_proportional",
            "floating_zone_nodes": [],
            "floating_manual_weights": {},
            "population": p_res,
            "per_capita_demand_lpd": q_res,
            "daily_peak_factor": round(alpha_g, 6),
            "peak_hourly_factor": 1.464,
            "min_hourly_factor": 0.520,
            "allow_uniform_demand_fallback": False,
            "hourly_pattern_24h": list(ALTOFONTE_DIURNAL_PATTERN_24H),
        },
        "topology": {
            "input_mode": "legacy_inp",
            "gis_synthesis": {
                "nodes_file": None,
                "links_file": str(assets["exe2_network_geojson"]) if assets["exe2_network_geojson"] else None,
                "dem_file": str(assets["dem_tinitaly_tif"]) if assets["dem_tinitaly_tif"] else None,
                "sources": [
                    {
                        "id": "R1",
                        "x": 877582.99,
                        "y": 4219221.30,
                        "elev_m": 481.79,
                        "min_head_m": 484.00,
                        "max_head_m": 484.70,
                    }
                ],
                "tank_site": {
                    "id": "T1",
                    "x": 877582.99,
                    "y": 4219221.30,
                    "z_min_m": 480.70,
                },
                "snap_tolerance_m": 2.0,
                "use_3d_length": True,
                "sinuosity_factor": 1.0,
                "demand_allocation_method": "proportional_weights",
            },
            "discretization": {
                "enabled": False,
                "max_reach_length_m": 200.0,
                "max_elevation_step_m": 10.0,
                "min_reach_length_m": 10.0,
            },
            "starter_inp": str(assets["exe2_baseline_inp"]) if assets["exe2_baseline_inp"] else None,
            "dem_elevations_csv": None,
            "osm_lengths_csv": None,
            "source_reservoir_id": "R1",
            "tank_id": "T1",
            "inflow_node_id": "INFLOW_NODE",
            "primary_feed_pipe_id": "P1",
        },
        "source_and_storage": {
            "spring_inflow_lps": q_avg,
            "source_yield_basis": inflow_basis,
            "source_head_m": None,
            "pump_efficiency": 0.75,
            "eps_convert_reservoir_to_tank": True,
            "tank_bottom_elev_m": 480.70,
            "tank_h_min_m": 0.50,
            "tank_h_max_m": 4.00,
            "tank_init_level_m": 3.39,
            "initial_level_basis": "Altofonte Exe 2 periodic 24h EPS closure setpoint (484.09 m a.s.l.)",
            "tank_h_min_head_m": 484.00,
            "tank_h_max_head_m": 484.70,
            "two_tank_supply": {
                "enabled": False,
                "spring_tank_id": "T_SPRING",
                "head_tank_id": "T_HEAD",
                "adduction_pipe_id": "P_ADDUCTION",
                "spring_x": 878680.00,
                "spring_y": 4217747.70,
                "spring_elev_m": 798.00,
                "spring_water_depth_m": 1.50,
                "adduction_target_velocity_mps": 1.38,
                "adduction_minor_loss_k": 2.0,
            },
            "firefighting": {
                "mode": "conti",
                "n_hydrants": 2,
                "flow_per_hydrant_lps": q_fire,
                "combined_flow": False,
                "duration_hours": 3.0,
            },
            "emergency_reserve_hours": 12.0,
        },
        "tank": {
            "geometry": {
                "shape": "rectangular",
                "compartments": 2,
                "aspect_ratio_mode": "optimal_wall",
                "length_to_width_ratio": None,
            }
        },
        "pipes": {
            "headloss_formula": "H-W",
            "baseline_roughness": 100.0,
            "remediated_roughness": 120.0,
            "aging_roughness_mm": 1.5,
            "minor_loss_k": 0.0,
            "design_velocity_mps": 1.25,
            "sizing_basis": "internal_bore",
            "catalog_overflow_policy": "error",
            "material_table": copy.deepcopy(_ALTOFONTE_PIPE_CATALOG),
            "pipe_upgrades": {},
        },
        "criteria": {
            "p_min_m": 15.0,
            "p_max_m": 50.0,
            "delta_h_max_m": 15.0,
            "v_max_mps": 2.0,
            "u_sc_mps": 0.23,
            "eps_recovery_tol_m": 0.02,
            "swmm_continuity_tol_pct": 1.0,
        },
        "zoning": {
            "mode": "auto",
            "headloss_margin_m": 0.0,
            "pressure_buffer_m": 0.0,
            "dem_vertical_uncertainty_m": 0.0,
            "zones": [],
            "prvs": [],
        },
        "n_minus_1": {
            "enabled": True,
            "p_min_emerg_m": 5.0,
            "p_min_crit_m": 12.0,
            "n_minus_1_demand_basis": "Q_g_max",
            "max_segment_length_m": 400.0,
            "top_k": 8,
            "critical_node_ids": [],
        },
        "calibration": {
            "max_iterations": 20,
            "stagnation_limit": 5,
            "non_convergence_policy": "error",
        },
        "transmission": build_altofonte_transmission_config(scenario=scenario, workspace_root=workspace_root),
        "data_provenance": {
            "regulatory_standard": PRESET_ALTOFONTE_SICILY,
            "altofonte_metadata": copy.deepcopy(ALTOFONTE_METADATA),
            "dem": {
                "source": "TINITALY_10m_w42085_s10",
                "epsg": "EPSG:32632",
                "resolution_m": 10.0,
                "sigma_dem_m": 0.5,
            },
            "diurnal_pattern": {
                "source": "Project files/Reports/1Hourly_Time_Pattern_alpha_h.xlsx",
            },
            "design_criteria": {
                "source": "Altofonte_Sicily_PRGA_DPCM1996_ARERA",
            },
            "critical_facilities": {
                "source": "No_Critical_Facilities_In_Study_Area",
                "count": 0,
                "snapped_node_ids": [],
            },
        },
    }


def build_altofonte_drainage_config(scenario: str = "exe3_combined_egg") -> Dict[str, Any]:
    """Build calibrated Altofonte Exercise #3 combined sewerage configuration (Egg-Shaped or Circular)."""
    if scenario not in {"exe3_combined_egg", "exe3_combined_circular"}:
        raise ValueError(
            f"Unsupported Altofonte drainage scenario '{scenario}'. "
            "Use 'exe3_combined_egg' or 'exe3_combined_circular'."
        )

    egg_catalog = [
        {"label": "EGG_600x900", "shape": "egg", "width_mm": 600.0, "height_mm": 900.0, "wall_thickness_mm": 75.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_800x1200", "shape": "egg", "width_mm": 800.0, "height_mm": 1200.0, "wall_thickness_mm": 95.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_1000x1500", "shape": "egg", "width_mm": 1000.0, "height_mm": 1500.0, "wall_thickness_mm": 115.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_1200x1800", "shape": "egg", "width_mm": 1200.0, "height_mm": 1800.0, "wall_thickness_mm": 135.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_1400x2100", "shape": "egg", "width_mm": 1400.0, "height_mm": 2100.0, "wall_thickness_mm": 155.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_1600x2400", "shape": "egg", "width_mm": 1600.0, "height_mm": 2400.0, "wall_thickness_mm": 175.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_1800x2700", "shape": "egg", "width_mm": 1800.0, "height_mm": 2700.0, "wall_thickness_mm": 195.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
        {"label": "EGG_2000x3000", "shape": "egg", "width_mm": 2000.0, "height_mm": 3000.0, "wall_thickness_mm": 215.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete (Ovoidale)"},
    ]
    circular_catalog = [
        {"label": "DN800", "shape": "circular", "dn_mm": 800.0, "di_mm": 800.0, "wall_thickness_mm": 75.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN1000", "shape": "circular", "dn_mm": 1000.0, "di_mm": 1000.0, "wall_thickness_mm": 95.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN1200", "shape": "circular", "dn_mm": 1200.0, "di_mm": 1200.0, "wall_thickness_mm": 115.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN1400", "shape": "circular", "dn_mm": 1400.0, "di_mm": 1400.0, "wall_thickness_mm": 135.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN1600", "shape": "circular", "dn_mm": 1600.0, "di_mm": 1600.0, "wall_thickness_mm": 150.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN1800", "shape": "circular", "dn_mm": 1800.0, "di_mm": 1800.0, "wall_thickness_mm": 170.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN2000", "shape": "circular", "dn_mm": 2000.0, "di_mm": 2000.0, "wall_thickness_mm": 185.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN2200", "shape": "circular", "dn_mm": 2200.0, "di_mm": 2200.0, "wall_thickness_mm": 200.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
        {"label": "DN2400", "shape": "circular", "dn_mm": 2400.0, "di_mm": 2400.0, "wall_thickness_mm": 220.0, "strickler_ks": 80.0, "manning_n": 0.0125, "material": "Reinforced Concrete"},
    ]

    nodes: List[Dict[str, Any]] = []
    reaches: List[Dict[str, Any]] = []
    for idx, sc in enumerate(ALTOFONTE_EXE3_SUBCATCHMENTS):
        nodes.append({
            "id": sc["id"],
            "type": "manhole",
            "ground_elev_m": sc["ground_elev_m"],
            "catchment": {
                "area_ha": sc["area_ha"],
                "cn": sc["cn"],
                "phi": sc["phi"],
                "population": round(sc["dwf_lps"] * 86400.0 / (3.0 * 280.0 * 0.80), 0),
                "sanitary_base_lps": sc["dwf_lps"],
                "pct_imperv": sc["pct_imperv"],
                "width_m": sc["width_m"],
                "slope_pct": sc["slope_pct"],
            },
        })
        nxt_id = ALTOFONTE_EXE3_SUBCATCHMENTS[idx + 1]["id"] if idx + 1 < len(ALTOFONTE_EXE3_SUBCATCHMENTS) else _ALTOFONTE_EXE3_OUTFALL["id"]
        reaches.append({
            "id": f"C{idx + 1}",
            "node_from": sc["id"],
            "node_to": nxt_id,
            "length_m": sc["length_to_next_m"],
            "slope_m_per_m": 0.005,
        })

    nodes.append({
        "id": _ALTOFONTE_EXE3_OUTFALL["id"],
        "type": "outfall",
        "ground_elev_m": _ALTOFONTE_EXE3_OUTFALL["ground_elev_m"],
        "outfall_invert_m": _ALTOFONTE_EXE3_OUTFALL["invert_m"],
    })

    return {
        "project": {
            "title": "Altofonte Exercise 3 — Combined Sewerage Collector (Sicily IDF & SWMM 5.2)",
            "municipality": "Altofonte",
            "crs_epsg": "EPSG:32632",
            "author": "Sustainable Water Systems — Altofonte Calibration",
        },
        "system_type": "combined",
        "hydrology": {
            "idf_mode": "power_law",
            "power_law": {
                "a_mm_hr_pow": 68.72,
                "n_exponent": 0.361,
                "subhourly_scaling": {
                    "enabled": True,
                    "regional_preset": "sicily_cw",
                    "beta_1": 0.31,
                    "beta_2": 0.037,
                    "p60_med_mm": 30.8,
                },
                "sampling_adjustment": {
                    "preset": "none",
                    "factor": 1.0,
                    "apply_saf_to_p60_med": False,
                },
            },
            "direct_idf_table": [
                {"duration_min": 5.0, "intensity_mm_hr": 165.0},
                {"duration_min": 15.0, "intensity_mm_hr": 112.0},
                {"duration_min": 30.0, "intensity_mm_hr": 84.0},
                {"duration_min": 60.0, "intensity_mm_hr": 68.72},
            ],
            "idf_interpolation": "log_log",
            "idf_out_of_range_policy": "clamp",
            "runoff_mode": "scs_cn",
            "scs_lambda_ia": 0.20,
            "runoff_lookup_citation": None,
            "runoff_lookup_table": {},
            "derive_cn_from_phi": False,
            "entry_time_min": 5.0,
            "wave_celerity_factor": 1.5,
            "design_storm": {
                "enabled": True,
                "shape": "triangular",
                "duration_min": 20.0,
                "dt_min": 2.0,
                "peak_ratio_r": 0.50,
                "total_depth_mm": 37.2,
            },
            "swmm_storm_mode": "hyetograph_subcatchments",
        },
        "sanitary": {
            "wds_summary_json": None,
            "wds_return_factor": 0.80,
            "peak_factor": 3.0,
            "per_capita_return_lpd": 224.0,
        },
        "criteria": {
            "max_filling_ratio": 0.70,
            "v_min_mps": 0.50,
            "v_dwf_min_mps": 0.50,
            "v_max_mps": 5.00,
            "min_cover_m": 1.20,
            "max_trench_depth_m": 5.00,
            "max_invert_drop_m": 0.60,
            "min_slope": 0.005,
            "prefer_dwf_self_cleansing": True,
            "swmm_continuity_tol_pct": 1.0,
            "allow_node_flooding": False,
        },
        "discretization": {
            "enabled": False,
            "max_reach_length_m": 350.0,
            "max_elevation_step_m": 10.0,
            "min_reach_length_m": 10.0,
        },
        "pipe_catalog": egg_catalog if scenario == "exe3_combined_egg" else circular_catalog,
        "network": {
            "nodes": nodes,
            "reaches": reaches,
        },
        "data_provenance": {
            "drainage_idf": {
                "source": "Altofonte_Exe3_56yr_LN2_Bonaccorso2020_sicily_cw",
                "a_mm_hr_pow": 68.72,
                "n_exponent": 0.361,
            },
            "altofonte_metadata": copy.deepcopy(ALTOFONTE_METADATA),
        },
    }
