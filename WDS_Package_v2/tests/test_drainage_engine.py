"""
test_drainage_engine.py
=======================
Comprehensive pytest suite for Drainage_Engine (Module B):
1. Dual-mode IDF curves: power_law (with sub-hourly beta = beta_1 * mu_1h^beta_2) vs. direct_idf table interpolation.
2. Dual-mode infiltration: direct SCS Curve Number (CN) vs. Rational phi (and exact CN back-derivation).
3. Branched converging DAG topological traversal, longest upstream t_c accumulation, and cycle/orphan rejection.
4. Open-channel partially full circular & rectangular box Manning/Strickler sizing + automatic drop-manhole insertion.
5. Standalone execution vs. WDS sanitary return-flow bridge (--wds-summary) + native EPA SWMM 5.2 verification
   (continuity error <= 1.0%, zero node flooding, Excel & Markdown report generation).
"""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

WDS_ROOT = Path(__file__).resolve().parent.parent
if str(WDS_ROOT) not in sys.path:
    sys.path.insert(0, str(WDS_ROOT))

from drainage.collector_network import (
    load_wds_sanitary_bridge,
    solve_collector_network,
    solve_partial_flow_conduit,
    validate_collector_network,
    validate_drainage_pipe_catalog,
)
from drainage.drainage_engine import execute_drainage_pipeline
from drainage.drainage_hydrology import (
    BONACCORSO_2020_SICILY_SUBREGIONS,
    MORBIDELLI_2017_SAF_TABLE,
    compute_composite_runoff_from_gis_landuse,
    compute_effective_runoff,
    compute_gev_1h_quantile_mm,
    compute_rainfall_intensity_mm_hr,
    compute_reach_tc_min,
    derive_scs_cn_from_phi,
    resolve_sampling_adjustment,
    resolve_subhourly_scaling_params,
    validate_hydrology_config,
)
from spatial.parsers import parse_drainage_idf_file


def _make_base_drainage_cfg() -> Dict[str, Any]:
    return {
        "project": {
            "title": "Synthetic Urban Drainage Verification",
            "municipality": "Generic Test Basin",
            "crs_epsg": "EPSG:32618",
            "author": "pytest",
        },
        "system_type": "stormwater",
        "hydrology": {
            "idf_mode": "power_law",
            "power_law": {
                "a_mm_hr_pow": 40.0,
                "n_exponent": 0.35,
                "subhourly_scaling": {
                    "enabled": False,
                    "beta_1": 0.40,
                    "beta_2": 0.05,
                    "mu_1h_mm": 30.0,
                },
            },
            "direct_idf_table": [
                {"duration_min": 5.0, "intensity_mm_hr": 120.0},
                {"duration_min": 15.0, "intensity_mm_hr": 75.0},
                {"duration_min": 30.0, "intensity_mm_hr": 50.0},
                {"duration_min": 60.0, "intensity_mm_hr": 32.0},
            ],
            "idf_interpolation": "log_log",
            "idf_out_of_range_policy": "error",
            "runoff_mode": "rational_phi",
            "scs_lambda_ia": 0.20,
            "derive_cn_from_phi": False,
            "entry_time_min": 6.0,
        },
        "sanitary": {
            "wds_summary_json": None,
            "wds_return_factor": 0.80,
            "peak_factor": 1.50,
        },
        "criteria": {
            "max_filling_ratio": 0.75,
            "v_min_mps": 0.50,
            "v_max_mps": 4.00,
            "min_cover_m": 1.20,
            "max_trench_depth_m": 5.00,
            "max_invert_drop_m": 0.60,
            "min_slope": 0.002,
            "swmm_continuity_tol_pct": 1.0,
            "allow_node_flooding": False,
        },
        "pipe_catalog": [
            {"label": "DN300", "shape": "circular", "dn_mm": 300, "di_mm": 280.0, "wall_thickness_mm": 10.0, "manning_n": 0.011, "material": "HDPE"},
            {"label": "DN400", "shape": "circular", "dn_mm": 400, "di_mm": 380.0, "wall_thickness_mm": 10.0, "manning_n": 0.011, "material": "HDPE"},
            {"label": "DN500", "shape": "circular", "dn_mm": 500, "di_mm": 480.0, "wall_thickness_mm": 10.0, "manning_n": 0.012, "material": "HDPE"},
            {"label": "DN600", "shape": "circular", "dn_mm": 600, "di_mm": 600.0, "wall_thickness_mm": 50.0, "strickler_ks": 75.0, "material": "Concrete"},
            {"label": "DN800", "shape": "circular", "dn_mm": 800, "di_mm": 800.0, "wall_thickness_mm": 70.0, "strickler_ks": 75.0, "material": "Concrete"},
            {"label": "BOX_1200x900", "shape": "box", "width_mm": 1200.0, "height_mm": 900.0, "wall_thickness_mm": 120.0, "manning_n": 0.013, "material": "Box Concrete"},
        ],
        "network": {
            "nodes": [
                {"id": "A1", "type": "manhole", "ground_elev_m": 110.0, "catchment": {"area_ha": 1.2, "cn": 88.0, "phi": 0.70, "population": 300}},
                {"id": "B1", "type": "manhole", "ground_elev_m": 112.0, "catchment": {"area_ha": 1.5, "cn": 84.0, "phi": 0.60, "population": 400}},
                {"id": "B2", "type": "manhole", "ground_elev_m": 109.0, "catchment": {"area_ha": 0.8, "cn": 84.0, "phi": 0.60, "population": 200}},
                {"id": "J_CONV", "type": "manhole", "ground_elev_m": 106.0, "catchment": {"area_ha": 1.0, "cn": 86.0, "phi": 0.65, "population": 300}},
                {"id": "OUT1", "type": "outfall", "ground_elev_m": 103.5},
            ],
            "reaches": [
                {"id": "R_A1", "node_from": "A1", "node_to": "J_CONV", "length_m": 150.0},
                {"id": "R_B1", "node_from": "B1", "node_to": "B2", "length_m": 250.0},
                {"id": "R_B2", "node_from": "B2", "node_to": "J_CONV", "length_m": 250.0},
                {"id": "R_TRUNK", "node_from": "J_CONV", "node_to": "OUT1", "length_m": 200.0},
            ],
        },
    }


# ==============================================================================
# 1. Dual-Mode IDF Curves (Power-Law + Sub-Hourly Beta vs. Direct IDF Table)
# ==============================================================================

def test_dual_mode_idf_power_law_and_direct_table() -> None:
    cfg = _make_base_drainage_cfg()
    hydro = cfg["hydrology"]

    # Power-law at t_c = 30 min (0.5 h): i = 40 * (0.5)^(0.35 - 1) = 40 * 0.5^(-0.65)
    r_pl = compute_rainfall_intensity_mm_hr(hydro, 30.0)
    expected_pl = 40.0 * (0.5 ** (0.35 - 1.0))
    assert abs(r_pl["intensity_mm_hr"] - expected_pl) < 0.01
    assert r_pl["subhourly_beta"] is None

    # Enable sub-hourly scaling beta = beta_1 * mu_1h^beta_2
    hydro_sub = copy.deepcopy(hydro)
    hydro_sub["power_law"]["subhourly_scaling"]["enabled"] = True
    r_sub = compute_rainfall_intensity_mm_hr(hydro_sub, 30.0)
    exp_beta = 0.40 * (30.0 ** 0.05)
    expected_sub = 40.0 * (0.5 ** (exp_beta - 1.0))
    assert abs(r_sub["subhourly_beta"] - exp_beta) < 1e-4
    assert abs(r_sub["intensity_mm_hr"] - expected_sub) < 0.01
    # Continuity at 60 min (1 h): both yield exact a(T) = 40.0 mm/h
    assert abs(compute_rainfall_intensity_mm_hr(hydro_sub, 60.0)["intensity_mm_hr"] - 40.0) < 1e-4

    # Direct IDF table interpolation (log-log & linear) + out-of-range error
    hydro_dir = copy.deepcopy(hydro)
    hydro_dir["idf_mode"] = "direct_idf"
    r_exact = compute_rainfall_intensity_mm_hr(hydro_dir, 15.0)
    assert r_exact["intensity_mm_hr"] == 75.0
    r_mid = compute_rainfall_intensity_mm_hr(hydro_dir, 22.5)
    assert 50.0 < r_mid["intensity_mm_hr"] < 75.0
    with pytest.raises(ValueError, match="outside direct_idf_table range"):
        compute_rainfall_intensity_mm_hr(hydro_dir, 120.0)


# ==============================================================================
# 2. Dual-Mode Infiltration (Direct SCS-CN vs. Rational Phi & Inverse CN)
# ==============================================================================

def test_dual_mode_infiltration_scs_cn_vs_rational_phi() -> None:
    cfg = _make_base_drainage_cfg()
    hydro = cfg["hydrology"]

    # Direct SCS-CN with CN = 80, P = 50 mm, lambda = 0.20
    hydro["runoff_mode"] = "scs_cn"
    ro_scs = compute_effective_runoff(hydro, rainfall_depth_mm=50.0, cn=80.0)
    s_exp = 25.4 * (1000.0 / 80.0 - 10.0)
    ia_exp = 0.20 * s_exp
    pe_exp = ((50.0 - ia_exp) ** 2) / (50.0 - ia_exp + s_exp)
    assert abs(ro_scs["effective_runoff_mm"] - pe_exp) < 1e-3
    assert abs(ro_scs["phi_eff"] - pe_exp / 50.0) < 1e-4

    # Exact inverse CN derivation from (phi, P)
    derived_cn = derive_scs_cn_from_phi(ro_scs["phi_eff"], 50.0, lambda_ia=0.20)
    assert abs(derived_cn - 80.0) < 0.05

    # Direct Rational phi with derive_cn_from_phi enabled
    hydro["runoff_mode"] = "rational_phi"
    hydro["derive_cn_from_phi"] = True
    ro_rat = compute_effective_runoff(hydro, rainfall_depth_mm=50.0, phi=0.65)
    assert ro_rat["phi_eff"] == 0.65
    assert abs(ro_rat["effective_runoff_mm"] - 32.5) < 1e-4
    assert ro_rat["cn"] is not None and 0.0 < ro_rat["cn"] <= 100.0


# ==============================================================================
# 3. Branched Converging DAG Longest-tc Traversal, Cycle & Orphan Rejection
# ==============================================================================

def test_branched_dag_longest_tc_and_cycle_orphan_rejection() -> None:
    cfg = _make_base_drainage_cfg()
    solved = solve_collector_network(cfg)

    # Total area at OUT1 must equal 1.2 + 1.5 + 0.8 + 1.0 = 4.5 ha
    assert abs(solved["outfall_summary"]["OUT1"]["area_cum_ha"] - 4.5) < 1e-3

    # Branch B (B1->B2->J_CONV, 500 m total) has longer travel time than Branch A (A1->J_CONV, 150 m)
    j_conv = solved["nodes"]["J_CONV"]
    assert j_conv["longest_upstream_path"] == ["B1", "B2", "J_CONV"]
    by_r = {r["reach_id"]: r for r in solved["reaches"]}
    assert abs(by_r["R_TRUNK"]["tc_in_min"] - by_r["R_B2"]["tc_out_min"]) < 0.01
    assert by_r["R_TRUNK"]["tc_in_min"] > by_r["R_A1"]["tc_out_min"]

    # Cycle rejection
    cfg_cyc = copy.deepcopy(cfg)
    cfg_cyc["network"]["reaches"].append({"id": "R_CYC", "node_from": "J_CONV", "node_to": "B1", "length_m": 100.0})
    with pytest.raises(ValueError, match="Cycle detected"):
        validate_collector_network(cfg_cyc)

    # Orphan node rejection
    cfg_orp = copy.deepcopy(cfg)
    cfg_orp["network"]["nodes"].append({"id": "ORPHAN", "type": "manhole", "ground_elev_m": 115.0})
    with pytest.raises(ValueError, match="Orphan/disconnected"):
        validate_collector_network(cfg_orp)


# ==============================================================================
# 4. Partial-Flow Circular & Box Sizing + Automatic Drop-Manhole Insertion
# ==============================================================================

def test_partial_flow_circular_box_and_automatic_drop_manhole() -> None:
    cfg = _make_base_drainage_cfg()
    cat = validate_drainage_pipe_catalog(cfg["pipe_catalog"])

    # Verify box conduit partial-flow normal depth solver directly
    box = next(c for c in cat if c["shape"] == "box")
    sol_box = solve_partial_flow_conduit(box, q_design_lps=600.0, slope=0.005, max_filling_ratio=0.75)
    assert sol_box is not None
    assert 0.0 < sol_box["filling_ratio"] <= 0.75
    assert sol_box["velocity_mps"] > 0.5

    # Steep hill reach (20 m drop over 100 m -> 20% ground slope!) with v_max = 3.5 m/s
    # Must cap conduit slope so v <= 3.5 m/s AND insert an automatic drop manhole at MH2!
    cfg_steep = copy.deepcopy(cfg)
    cfg_steep["criteria"]["v_max_mps"] = 3.50
    cfg_steep["criteria"]["max_invert_drop_m"] = 0.50
    cfg_steep["network"] = {
        "nodes": [
            {"id": "MH1", "type": "manhole", "ground_elev_m": 150.0, "catchment": {"area_ha": 2.0, "phi": 0.70}},
            {"id": "MH2", "type": "manhole", "ground_elev_m": 130.0, "catchment": {"area_ha": 1.0, "phi": 0.70}},
            {"id": "OUT1", "type": "outfall", "ground_elev_m": 128.0},
        ],
        "reaches": [
            {"id": "R_STEEP", "node_from": "MH1", "node_to": "MH2", "length_m": 100.0},
            {"id": "R_FLAT", "node_from": "MH2", "node_to": "OUT1", "length_m": 150.0},
        ],
    }
    solved_steep = solve_collector_network(cfg_steep)
    r_steep = next(r for r in solved_steep["reaches"] if r["reach_id"] == "R_STEEP")
    assert r_steep["velocity_mps"] <= 3.50 + 1e-4
    assert r_steep["filling_ratio"] <= 0.75 + 1e-4
    assert r_steep["drop_manhole_inserted"] is True
    assert r_steep["drop_height_m"] > 0.50
    assert r_steep["cover_pass"] is True
    assert solved_steep["all_cover_pass"] is True
    assert any(dm["node_id"] == "MH2" and dm["reason"] == "steep_slope_velocity_cap_drop" for dm in solved_steep["drop_manholes"])


# ==============================================================================
# 5. Standalone vs. WDS Sanitary Bridge & EPA SWMM 5.2 Free-Surface Verification
# ==============================================================================

def test_standalone_vs_wds_bridge_and_swmm_52_verification(tmp_path: Path) -> None:
    # A. Standalone stormwater execution + EPA SWMM 5.2 verification + reports
    cfg_storm = _make_base_drainage_cfg()
    cfg_storm["hydrology"]["runoff_mode"] = "scs_cn"
    out_storm = tmp_path / "standalone_storm"
    res_storm = execute_drainage_pipeline(cfg_storm, out_dir=out_storm)

    assert res_storm["wds_bridge"]["enabled"] is False
    assert res_storm["swmm_verification"]["version_verified"] is True
    assert res_storm["swmm_verification"]["continuity_pass"] is True
    assert abs(res_storm["swmm_verification"]["continuity_error_pct"]) <= 1.0
    assert res_storm["swmm_verification"]["zero_flooding_pass"] is True
    assert (out_storm / "01_SWMM_Model" / "Drainage_SWMM.inp").exists()
    assert (out_storm / "02_Report" / "Drainage_Audit.xlsx").exists()
    assert (out_storm / "02_Report" / "Drainage_Report.md").exists()

    # B. Combined collector bridged to a WDS_Package_v2 qa_qc_summary.json (Q_san = f_return * Q_avg)
    mock_wds_summary = tmp_path / "qa_qc_summary.json"
    mock_wds_summary.write_text(
        json.dumps({
            "project": {"municipality": "Bridged Test City"},
            "sizing": {"q_avg_lps": 25.0},
        }),
        encoding="utf-8",
    )
    bridge = load_wds_sanitary_bridge(mock_wds_summary, return_factor=0.80, sanitary_peak_factor=1.50)
    assert abs(bridge["q_san_avg_lps"] - 20.0) < 1e-4
    assert abs(bridge["q_san_peak_lps"] - 30.0) < 1e-4

    cfg_comb = copy.deepcopy(cfg_storm)
    cfg_comb["system_type"] = "combined"
    out_comb = tmp_path / "bridged_combined"
    res_comb = execute_drainage_pipeline(cfg_comb, out_dir=out_comb, wds_summary_path=mock_wds_summary)

    assert res_comb["wds_bridge"]["enabled"] is True
    assert abs(res_comb["wds_bridge"]["q_san_avg_lps"] - 20.0) < 1e-4
    # Outfall peak discharge in combined bridged mode must exceed standalone stormwater by ~30 L/s sanitary peak
    q_out_storm = res_storm["solved"]["outfall_summary"]["OUT1"]["peak_discharge_lps"]
    q_out_comb = res_comb["solved"]["outfall_summary"]["OUT1"]["peak_discharge_lps"]
    assert q_out_comb > q_out_storm + 25.0
    assert res_comb["swmm_verification"]["overall_pass"] is True


# ==============================================================================
# 6. Zero-Assumption Runoff Guards & Verified GIS Land-Use + HSG Derivation
# ==============================================================================

def test_zero_assumption_runoff_guards_and_gis_landuse_hsg_derivation() -> None:
    # 1. Contributing node missing both explicit phi/cn and GIS landuse_hsg must be REJECTED
    cfg_missing = _make_base_drainage_cfg()
    del cfg_missing["network"]["nodes"][0]["catchment"]["phi"]
    del cfg_missing["network"]["nodes"][0]["catchment"]["cn"]
    with pytest.raises(ValueError, match="missing verified GIS landuse_hsg or explicit manual"):
        validate_collector_network(cfg_missing)

    with pytest.raises(ValueError, match="(?i)zero-assumption|missing verified GIS|explicit manual"):
        compute_effective_runoff(cfg_missing["hydrology"], rainfall_depth_mm=50.0)

    # 2. GIS landuse_hsg without documented lookup_citation must be REJECTED
    lookup_cn = {
        "residential_medium": {"A": 61.0, "B": 75.0, "C": 83.0, "D": 87.0},
        "commercial": {"A": 89.0, "B": 92.0, "C": 94.0, "D": 95.0},
    }
    gis_segs = [
        {"land_use": "residential_medium", "hsg": "B", "area_ha": 1.0},
        {"land_use": "commercial", "hsg": "C", "area_ha": 1.0},
    ]
    with pytest.raises(ValueError, match="lookup_citation"):
        compute_composite_runoff_from_gis_landuse(gis_segs, lookup_cn, lookup_citation="", runoff_mode="scs_cn")

    # 3. Invalid HSG group must be REJECTED
    with pytest.raises(ValueError, match="hsg must be one of"):
        compute_composite_runoff_from_gis_landuse(
            [{"land_use": "residential_medium", "hsg": "Z", "area_ha": 1.0}],
            lookup_cn,
            lookup_citation="USDA NRCS TR-55 Table 2-2a",
            runoff_mode="scs_cn",
        )

    # 4. Verified GIS landuse_hsg + documented lookup table computes exact area-weighted composite CN = (75+94)/2 = 84.5
    comp = compute_composite_runoff_from_gis_landuse(
        gis_segs,
        lookup_cn,
        lookup_citation="USDA NRCS TR-55 Table 2-2a",
        runoff_mode="scs_cn",
    )
    assert comp["composite_value"] == pytest.approx(84.5, abs=1e-4)
    assert comp["source"] == "verified_gis_landuse_hsg"
    assert comp["lookup_citation"] == "USDA NRCS TR-55 Table 2-2a"

    # 5. End-to-end collector solver with GIS landuse_hsg on node A1 (no manual cn/phi on A1)
    cfg_gis = _make_base_drainage_cfg()
    cfg_gis["hydrology"]["runoff_mode"] = "scs_cn"
    cfg_gis["hydrology"]["runoff_lookup_citation"] = "USDA NRCS TR-55 Table 2-2a"
    cfg_gis["hydrology"]["runoff_lookup_table"] = lookup_cn
    cfg_gis["network"]["nodes"][0]["catchment"] = {
        "area_ha": 2.0,
        "landuse_hsg": gis_segs,
        "population": 300,
    }
    validate_collector_network(cfg_gis)
    solved_gis = solve_collector_network(cfg_gis)
    assert solved_gis["outfall_summary"]["OUT1"]["area_cum_ha"] == pytest.approx(5.3, abs=1e-3)


def test_zero_assumption_sanitary_return_factor_guard(tmp_path: Path) -> None:
    wds_json = tmp_path / "qa_qc_summary.json"
    wds_json.write_text(
        json.dumps({"project": {"municipality": "Bridge City"}, "sizing": {"q_avg_lps": 20.0}}),
        encoding="utf-8",
    )
    # Omitted (None) or non-positive or > 1.0 return factor must be rejected
    with pytest.raises(ValueError, match="Zero-assumption sanitary bridge guard"):
        load_wds_sanitary_bridge(wds_json, return_factor=None)
    with pytest.raises(ValueError, match="Zero-assumption sanitary bridge guard"):
        load_wds_sanitary_bridge(wds_json, return_factor=0.0)
    with pytest.raises(ValueError, match="Zero-assumption sanitary bridge guard"):
        load_wds_sanitary_bridge(wds_json, return_factor=1.2)

    # Omitting wds_return_factor inside execute_drainage_pipeline with wds_summary_path must halt cleanly
    cfg = _make_base_drainage_cfg()
    cfg["sanitary"]["wds_return_factor"] = None
    with pytest.raises(ValueError, match="Zero-assumption sanitary bridge guard"):
        execute_drainage_pipeline(cfg, out_dir=tmp_path / "out_bad_fret", wds_summary_path=wds_json)


# ==============================================================================
# 7. Drainage DAG Topological Discretization & Exact Catchment Conservation
# ==============================================================================

def test_drainage_dag_discretization_conserves_area_population_and_runs_swmm(tmp_path: Path) -> None:
    import openpyxl

    cfg = _make_base_drainage_cfg()
    cfg["hydrology"]["runoff_mode"] = "scs_cn"
    cfg["network"] = {
        "nodes": [
            {"id": "MH_STUB", "type": "manhole", "ground_elev_m": 120.1, "catchment": {"area_ha": 0.0, "cn": 85.0, "population": 0}},
            {"id": "MH1", "type": "manhole", "ground_elev_m": 120.0, "catchment": {"area_ha": 3.0, "cn": 85.0, "population": 600}},
            {"id": "MH2", "type": "manhole", "ground_elev_m": 114.0, "catchment": {"area_ha": 2.4, "cn": 82.0, "population": 450}},
            {"id": "OUT1", "type": "outfall", "ground_elev_m": 108.0},
        ],
        "reaches": [
            {"id": "R_STUB", "node_from": "MH_STUB", "node_to": "MH1", "length_m": 5.0},
            {"id": "R1", "node_from": "MH1", "node_to": "MH2", "length_m": 600.0},
            {"id": "R2", "node_from": "MH2", "node_to": "OUT1", "length_m": 400.0},
        ],
    }
    cfg["discretization"] = {
        "enabled": True,
        "max_reach_length_m": 200.0,
        "max_elevation_step_m": 10.0,
        "min_reach_length_m": 10.0,
    }

    out_dir = tmp_path / "drainage_disc"
    res = execute_drainage_pipeline(cfg, out_dir=out_dir)

    da = res["discretization_audit"]
    assert da is not None
    assert da["nodes_merged_micro"] == 1
    assert da["nodes_inserted_length"] == 3  # 2 inside R1 (600/200=3) + 1 inside R2 (400/200=2)
    assert da["final_link_count"] == 5       # 3 + 2 sub-reaches
    assert da["area_conservation_error_ha"] < 1e-9
    assert abs(da["total_area_after_ha"] - 5.4) < 1e-9
    assert abs(da["total_population_after"] - 1050.0) < 1e-9
    assert "OUT1" in res["solved"]["nodes"]
    assert res["solved"]["outfall_summary"]["OUT1"]["area_cum_ha"] == pytest.approx(5.4, abs=1e-3)
    assert res["swmm_verification"]["overall_pass"] is True

    # Confirm discretization audit is persisted in Drainage_Audit.xlsx and Drainage_Report.md
    wb = openpyxl.load_workbook(out_dir / "02_Report" / "Drainage_Audit.xlsx")
    assert "Discretization_Audit" in wb.sheetnames
    md_txt = (out_dir / "02_Report" / "Drainage_Report.md").read_text(encoding="utf-8")
    assert "Topological Discretization & Network Count Audit" in md_txt


# ==============================================================================
# 8. Bonaccorso et al. (2020) Sub-Hourly Scaling, GEV 1-h, SAF, Advisories & Wave Celerity
# ==============================================================================

def test_bonaccorso_p60_med_alias_and_conflict_rejection() -> None:
    cfg = _make_base_drainage_cfg()
    hydro_p60 = copy.deepcopy(cfg["hydrology"])
    hydro_p60["power_law"]["subhourly_scaling"] = {
        "enabled": True,
        "beta_1": 0.31,
        "beta_2": 0.037,
        "p60_med_mm": 30.0,
    }
    res_p60 = compute_rainfall_intensity_mm_hr(hydro_p60, 30.0)
    assert res_p60["p60_med_source"] == "p60_med_mm"
    assert res_p60["p60_med_raw_mm"] == 30.0
    assert not any(a["code"] == "LEGACY_MU_1H_ALIAS_USED" for a in res_p60["advisories"])

    # Backwards-compatible legacy mu_1h_mm alias must produce identical intensity and emit advisory
    hydro_mu = copy.deepcopy(cfg["hydrology"])
    hydro_mu["power_law"]["subhourly_scaling"] = {
        "enabled": True,
        "beta_1": 0.31,
        "beta_2": 0.037,
        "mu_1h_mm": 30.0,
    }
    res_mu = compute_rainfall_intensity_mm_hr(hydro_mu, 30.0)
    assert res_mu["intensity_mm_hr"] == res_p60["intensity_mm_hr"]
    assert res_mu["p60_med_source"] == "legacy_mu_1h_mm"
    assert any(a["code"] == "LEGACY_MU_1H_ALIAS_USED" for a in res_mu["advisories"])

    # Conflicting p60_med_mm vs mu_1h_mm must fail loudly
    hydro_bad = copy.deepcopy(hydro_p60)
    hydro_bad["power_law"]["subhourly_scaling"]["mu_1h_mm"] = 35.0
    with pytest.raises(ValueError, match="Conflicting subhourly_scaling proxy values"):
        validate_hydrology_config(hydro_bad)


def test_bonaccorso_opt_in_sicily_presets_and_zero_silent_defaults() -> None:
    assert set(BONACCORSO_2020_SICILY_SUBREGIONS.keys()) == {"sicily_ne_se", "sicily_ce_w", "sicily_cw"}
    expected_betas = {
        "sicily_ne_se": 0.529479,
        "sicily_ce_w": 0.444807,
        "sicily_cw": 0.351573,
    }
    for preset_key, exp_beta in expected_betas.items():
        resolved = resolve_subhourly_scaling_params({"regional_preset": preset_key, "p60_med_mm": 30.0})
        assert resolved["regional_preset"] == preset_key
        assert abs(resolved["beta"] - exp_beta) < 1e-5

    # Custom mode requires explicit beta_1/beta_2 (zero silent regional defaults)
    with pytest.raises(ValueError, match="beta_1 must be finite and > 0"):
        resolve_subhourly_scaling_params({"regional_preset": None, "p60_med_mm": 30.0})

    # Unknown preset or conflicting custom override must fail
    with pytest.raises(ValueError, match="Unknown subhourly_scaling.regional_preset"):
        resolve_subhourly_scaling_params({"regional_preset": "unknown_zone", "p60_med_mm": 30.0})
    with pytest.raises(ValueError, match="Conflicting subhourly_scaling.beta_1"):
        resolve_subhourly_scaling_params({"regional_preset": "sicily_cw", "beta_1": 0.29, "p60_med_mm": 30.0})


def test_gev_simple_scaling_eq8_gumbel_limit_and_continuity() -> None:
    # Independent hand-verified Eq. (8) quantiles for mu=30, sigma=10, T=10 yr
    assert abs(compute_gev_1h_quantile_mm(30.0, 10.0, 0.15, 10.0) - 56.76779) < 1e-4
    assert abs(compute_gev_1h_quantile_mm(30.0, 10.0, -0.10, 10.0) - 50.15131) < 1e-4
    assert abs(compute_gev_1h_quantile_mm(30.0, 10.0, 0.0, 10.0) - 52.50367) < 1e-4
    assert abs(compute_gev_1h_quantile_mm(30.0, 10.0, 1e-9, 10.0) - 52.50367) < 1e-4

    with pytest.raises(ValueError, match="return_period_yr"):
        compute_gev_1h_quantile_mm(30.0, 10.0, 0.10, 1.0)
    with pytest.raises(ValueError, match="finite and > 0"):
        compute_gev_1h_quantile_mm(5.0, 30.0, 0.50, 1.1)

    cfg = _make_base_drainage_cfg()
    hydro_gev = copy.deepcopy(cfg["hydrology"])
    hydro_gev["idf_mode"] = "gev_simple_scaling"
    hydro_gev["gev_simple_scaling"] = {
        "mu_1h_mm": 30.0,
        "sigma_1h_mm": 10.0,
        "xi_1h": 0.0,
        "return_period_yr": 10.0,
        "subhourly_scaling": {
            "enabled": True,
            "regional_preset": "sicily_cw",
            "p60_med_mm": 30.0,
        },
    }
    validate_hydrology_config(hydro_gev)

    # Continuity at t_c = 60 min: intensity == depth == h(1h, T)
    at_60 = compute_rainfall_intensity_mm_hr(hydro_gev, 60.0)
    assert abs(at_60["intensity_mm_hr"] - 52.5037) < 1e-3
    assert abs(at_60["rainfall_depth_mm"] - 52.5037) < 1e-3
    assert at_60["advisories"] == []

    # At t_c = 30 min: h(30min) = 52.50367 * (0.5 ** 0.351573) = 41.1502 mm -> i = 82.3004 mm/h
    at_30 = compute_rainfall_intensity_mm_hr(hydro_gev, 30.0)
    assert abs(at_30["rainfall_depth_mm"] - 41.1502) < 0.01
    assert abs(at_30["intensity_mm_hr"] - 82.3004) < 0.02

    # Long duration (> 60 min): without n_long emits advisory, with n_long uses explicit exponent
    at_90_extrap = compute_rainfall_intensity_mm_hr(hydro_gev, 90.0)
    assert any(a["code"] == "GEV_LONG_DURATION_EXTRAPOLATION" for a in at_90_extrap["advisories"])
    hydro_gev_long = copy.deepcopy(hydro_gev)
    hydro_gev_long["gev_simple_scaling"]["n_long_duration_exponent"] = 0.25
    at_90_explicit = compute_rainfall_intensity_mm_hr(hydro_gev_long, 90.0)
    assert at_90_explicit["advisories"] == []
    assert abs(at_90_explicit["intensity_mm_hr"] - 52.50367 * (1.5 ** (0.25 - 1.0))) < 0.02


def test_morbidelli_2017_saf_scaling_and_provenance() -> None:
    assert MORBIDELLI_2017_SAF_TABLE[(60, 60)] == 1.114
    assert MORBIDELLI_2017_SAF_TABLE[(10, 60)] == 1.010
    assert resolve_sampling_adjustment(None)["factor"] == 1.0

    cfg = _make_base_drainage_cfg()
    hydro_wos = copy.deepcopy(cfg["hydrology"])
    hydro_wos["idf_mode"] = "gev_simple_scaling"
    hydro_wos["gev_simple_scaling"] = {
        "mu_1h_mm": 30.0,
        "sigma_1h_mm": 10.0,
        "xi_1h": 0.0,
        "return_period_yr": 10.0,
        "sampling_adjustment": {"preset": "wos_60min_fixed"},
        "subhourly_scaling": {
            "enabled": True,
            "regional_preset": "sicily_cw",
            "p60_med_mm": 25.0,
        },
    }
    res_wos = compute_rainfall_intensity_mm_hr(hydro_wos, 30.0)
    assert res_wos["saf_applied"] == 1.114
    assert abs(res_wos["h_1h_raw_mm"] - 52.5037) < 1e-3
    assert abs(res_wos["h_1h_adjusted_mm"] - 52.50367 * 1.114) < 0.01
    assert abs(res_wos["p60_med_raw_mm"] - 25.0) < 1e-4
    assert abs(res_wos["p60_med_adjusted_mm"] - 27.85) < 1e-3

    # apply_saf_to_p60_med=False keeps p60_med unchanged while still adjusting h_1h
    hydro_no_p60 = copy.deepcopy(hydro_wos)
    hydro_no_p60["gev_simple_scaling"]["sampling_adjustment"]["apply_saf_to_p60_med"] = False
    res_no_p60 = compute_rainfall_intensity_mm_hr(hydro_no_p60, 30.0)
    assert abs(res_no_p60["h_1h_adjusted_mm"] - 52.50367 * 1.114) < 0.01
    assert abs(res_no_p60["p60_med_adjusted_mm"] - 25.0) < 1e-4

    # SIAS 10-min preset + custom SAF on power_law
    hydro_pl_sias = copy.deepcopy(cfg["hydrology"])
    hydro_pl_sias["power_law"]["sampling_adjustment"] = {"preset": "sias_10min_moving"}
    res_sias = compute_rainfall_intensity_mm_hr(hydro_pl_sias, 60.0)
    assert abs(res_sias["intensity_mm_hr"] - 40.0 * 1.010) < 1e-3


def test_bonaccorso_physical_bounds_advisories_wave_celerity_and_reports(tmp_path: Path) -> None:
    import openpyxl

    # beta > 1.0 is physically invalid and must raise ValueError
    with pytest.raises(ValueError, match="beta="):
        resolve_subhourly_scaling_params({"beta_1": 0.90, "beta_2": 0.20, "p60_med_mm": 30.0})

    # Low t_c (< 20 min), out-of-band P60_med (< 20 mm), and out-of-band beta for sicily_ne_se must emit advisories
    cfg = _make_base_drainage_cfg()
    cfg["hydrology"]["entry_time_min"] = 6.0
    cfg["hydrology"]["idf_mode"] = "gev_simple_scaling"
    cfg["hydrology"]["gev_simple_scaling"] = {
        "mu_1h_mm": 28.0,
        "sigma_1h_mm": 8.0,
        "xi_1h": 0.10,
        "return_period_yr": 10.0,
        "subhourly_scaling": {
            "enabled": True,
            "regional_preset": "sicily_ne_se",
            "p60_med_mm": 15.0,  # 0.29 * 15^0.177 = 0.4684 < 0.50 AND < 20 mm
        },
    }
    solved_std = solve_collector_network(copy.deepcopy(cfg))
    adv_codes = {a["code"] for a in solved_std["hydrology_advisories"]}
    assert {
        "SUBHOURLY_TC_BELOW_VALID_MIN",
        "P60_MED_OUTSIDE_CALIBRATION_RANGE",
        "BONACCORSO_BETA_OUTSIDE_REGION_BAND",
    }.issubset(adv_codes)

    # Wave celerity factor 1.5 (Becciu et al. 1997) speeds up conduit routing -> shorter tc_max -> higher peak Q
    assert compute_reach_tc_min(10.0, 180.0, 1.5, wave_celerity_factor=1.5) == pytest.approx(10.0 + 180.0 / (60.0 * 1.5 * 1.5), rel=1e-6)
    cfg_cw = copy.deepcopy(cfg)
    cfg_cw["hydrology"]["wave_celerity_factor"] = 1.5
    out_dir = tmp_path / "bonaccorso_swmm"
    res_cw = execute_drainage_pipeline(cfg_cw, out_dir=out_dir)
    solved_cw = res_cw["solved"]
    assert solved_cw["wave_celerity_factor"] == 1.5
    assert solved_cw["outfall_summary"]["OUT1"]["tc_max_min"] < solved_std["outfall_summary"]["OUT1"]["tc_max_min"]
    assert solved_cw["outfall_summary"]["OUT1"]["peak_discharge_lps"] > solved_std["outfall_summary"]["OUT1"]["peak_discharge_lps"]
    assert res_cw["swmm_verification"]["overall_pass"] is True

    # Confirm Excel Hydrology_Advisories sheet and Markdown provenance + advisories section
    wb = openpyxl.load_workbook(out_dir / "02_Report" / "Drainage_Audit.xlsx")
    assert "Hydrology_Advisories" in wb.sheetnames
    md_txt = (out_dir / "02_Report" / "Drainage_Report.md").read_text(encoding="utf-8")
    assert "Becciu et al., 1997" in md_txt
    assert "Hydrology Domain Advisories" in md_txt
    assert "SUBHOURLY_TC_BELOW_VALID_MIN" in md_txt

    # JSON/YAML IDF file parser round-trip for gev_simple_scaling + preset + p60_med + SAF + wave_celerity_factor
    idf_json = json.dumps(cfg_cw["hydrology"]).encode("utf-8")
    parsed = parse_drainage_idf_file("regional_gev.json", idf_json)
    assert parsed["idf_mode"] == "gev_simple_scaling"
    assert parsed["subhourly_scaling"]["regional_preset"] == "sicily_ne_se"
    assert parsed["subhourly_scaling"]["p60_med_mm"] == 15.0
    assert parsed["wave_celerity_factor"] == 1.5
