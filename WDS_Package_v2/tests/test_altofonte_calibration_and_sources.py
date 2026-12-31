"""Comprehensive verification tests for Altofonte calibration & SOURCES_FILES methodology."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from altofonte import (
    ALTOFONTE_DIURNAL_PATTERN_24H,
    ALTOFONTE_EXE3_SUBCATCHMENTS,
    ALTOFONTE_METADATA,
    build_altofonte_drainage_config,
    build_altofonte_transmission_config,
    build_altofonte_wds_config,
    resolve_altofonte_assets,
)
from drainage import (
    compare_circular_vs_egg_dwf,
    fit_idf_ev1_ln2,
    generate_design_hyetograph,
    run_drainage_swmm_verification,
    solve_collector_network,
    solve_partial_flow_conduit,
    validate_drainage_pipe_catalog,
)
from hydraulics.demographics import compute_prga_sicilia_demand_audit
from hydraulics.sizing import (
    compute_conti_fire_flow_lps,
    compute_iwa_leakage_pressure_audit,
    size_reservoir_appurtenances,
)
from hydraulics.transmission import analyze_gravity_transmission_pipeline, size_spring_box
from solvers.epanet_backend import EpanetBackend
from solvers.provenance import locate_external_sources, parse_epanet_sources
from spatial.standards import BUILTIN_REGULATORY_STANDARDS, PRESET_ALTOFONTE_SICILY


def test_altofonte_metadata_and_regulatory_preset() -> None:
    assert ALTOFONTE_METADATA["istat_code"] == "082005"
    assert ALTOFONTE_METADATA["ato"] == "ATO 1 Palermo"
    assert ALTOFONTE_METADATA["crs_epsg"] == "EPSG:32632"
    assert len(ALTOFONTE_DIURNAL_PATTERN_24H) == 24
    assert abs(sum(ALTOFONTE_DIURNAL_PATTERN_24H) / 24.0 - 1.0) < 1e-3

    preset = next((r for r in BUILTIN_REGULATORY_STANDARDS if r["name"] == PRESET_ALTOFONTE_SICILY), None)
    assert preset is not None
    assert preset["p_min_m"] == 15.0
    assert preset["p_max_m"] == 50.0


def test_prga_sicilia_rd1775_wfd_and_all02_scenarios() -> None:
    # Project design scenario: P=9,742, q=260 L/p/d -> Q_avg = 29.3162 L/s, Q_g ≈ 42.62 L/s
    audit_proj = compute_prga_sicilia_demand_audit(
        resident_population=9742,
        resident_per_capita_lpd=260.0,
        daily_peak_factor=45.5 / 31.3,
    )
    assert abs(audit_proj["q_res_lps"] - 29.3162) < 0.01
    assert abs(audit_proj["q_g_max_day_lps"] - 42.62) < 0.05
    assert audit_proj["rd1775_is_large_derivation"] is False
    assert audit_proj["wfd_monitoring_freq_per_yr"] == 4

    # PRGA Sicilia 2008 All.02 p.22 table row: P=10,031, q=270 implied -> Q_med=31.35 L/s, Q_g=45.5 L/s
    audit_all02 = compute_prga_sicilia_demand_audit(
        resident_population=10031,
        resident_per_capita_lpd=270.0,
        daily_peak_factor=45.5 / 31.3,
    )
    assert abs(audit_all02["q_res_lps"] - 31.347) < 0.02
    assert abs(audit_all02["q_g_max_day_lps"] - 45.57) < 0.1
    assert audit_all02["wfd_monitoring_freq_per_yr"] == 8  # 10,000 - 30,000 band

    # Conti fire flow, reservoir appurtenances & IWA pressure-leakage UARL
    assert abs(compute_conti_fire_flow_lps(9742) - 6.0 * math.sqrt(9.742)) < 0.05
    appurt = size_reservoir_appurtenances(
        compartment_area_m2=150.0,
        h_max_m=4.0,
        q_in_lps=29.32,
        compartments=2,
        q_h_max_lps=42.92,
    )
    assert appurt["drain_dn_mm"] >= 100
    assert appurt["overflow_dn_mm"] >= 100
    assert appurt["overflow_shutoff_valve_allowed"] is False
    assert appurt["chlorination_contact_pass"] is True

    leak = compute_iwa_leakage_pressure_audit(
        baseline_mean_p_m=75.0,
        remediated_mean_p_m=32.0,
        total_pipe_len_m=8000.0,
        population=9742,
    )
    assert leak["pressure_leakage_reduction_pct"] > 50.0


def test_exe1_spring_box_and_epanet_transmission(tmp_path: Path) -> None:
    sb = size_spring_box(q_g_lps=42.62)
    assert sb["overall_pass"] is True
    assert sb["overflow"]["shutoff_valve_allowed"] is False
    assert sb["protection_zones_dlgs152_art94_m"] == {
        "tutela_assoluta_m": 10.0,
        "rispetto_m": 200.0,
        "protezione_m": 1000.0,
    }

    assets = resolve_altofonte_assets(REPO_ROOT)
    if assets["exe1_siphon_inp"] is None:
        pytest.skip("Official Exe1_Gravity_Pipeline_Siphon.inp not found.")

    trans_cfg = build_altofonte_transmission_config(scenario="project_design", workspace_root=REPO_ROOT)
    ext_root = locate_external_sources(None)
    ep_prov = parse_epanet_sources(ext_root)
    ep_backend = EpanetBackend(ep_prov)

    res = analyze_gravity_transmission_pipeline(
        trans_cfg,
        epanet_backend=ep_backend,
        work_dir=tmp_path / "exe1_trans",
    )
    assert len(res["profile_stations"]) >= 270
    assert res["hydraulics"]["total_length_m"] > 5000.0
    assert res["siphon_audit"]["cavitation_node_count"] > 0
    assert res["water_hammer"]["governing_surge_m"] > 0.0
    assert res["appurtenances"]["air_release_valve_count"] > 0
    assert res["appurtenances"]["scour_valve_count"] > 0
    assert res["epanet_results"]["Exe1_Lowered_Clean"]["negative_pressure_nodes"] == 0
    assert res["epanet_results"]["Exe1_Lowered_Rough"]["negative_pressure_nodes"] == 0
    assert res["epanet_results"]["Exe1_Lowered_Clean"]["pn_compliant"] is True
    assert res["epanet_results"]["Exe1_Lowered_Rough"]["pn_compliant"] is True
    assert res["overall_pass"] is True


def test_exe2_altofonte_wds_pipeline_converges(tmp_path: Path) -> None:
    assets = resolve_altofonte_assets(REPO_ROOT)
    if assets["exe2_baseline_inp"] is None:
        pytest.skip("Official Exe2_Altofonte_Baseline.inp not found.")

    import wds_engine

    cfg = build_altofonte_wds_config(scenario="project_design", workspace_root=REPO_ROOT)
    # Run core WDS pipeline directly (without duplicating Exe 1)
    qa_res = wds_engine.execute_pipeline(
        cfg=cfg,
        out_dir=tmp_path / "exe2_wds",
        auto_calibrate=True,
        auto_upsize=True,
    )
    qa = qa_res["qa"]
    assert qa["calibration_status"] == "CONVERGED"
    assert qa["bypass_audit_passed"] is True
    assert qa["remediated_peak_violations"] == 0
    assert qa["remediated_min_violations"] == 0
    assert qa["eps_recovery_pass"] is True
    assert qa["swmm_continuity_pass"] is True
    assert "iwa_leakage_audit" in qa
    assert qa["iwa_leakage_audit"]["pressure_leakage_reduction_pct"] > 0.0


def test_exe3_egg_cross_section_dwf_and_swmm(tmp_path: Path) -> None:
    assert len(ALTOFONTE_EXE3_SUBCATCHMENTS) == 10

    # Verify EGG catalog validation & partial-flow shear stress
    cat = validate_drainage_pipe_catalog([
        {"label": "EGG_1000x1500", "shape": "egg", "height_mm": 1500.0, "manning_n": 0.0125, "material": "RC"},
    ])
    assert cat[0]["shape"] == "egg"
    assert abs(cat[0]["width_mm"] - 1000.0) < 0.5
    sol = solve_partial_flow_conduit(cat[0], q_design_lps=400.0, slope=0.005, max_filling_ratio=0.70)
    assert sol is not None
    assert sol["shear_stress_pa"] > 0.0

    # Compare Circular vs Egg DWF self-cleansing on Altofonte Exe 3
    cfg_egg = build_altofonte_drainage_config(scenario="exe3_combined_egg")
    cmp_res = compare_circular_vs_egg_dwf(cfg_egg)
    assert cmp_res["egg"]["avg_dwf_velocity_mps"] > cmp_res["circular"]["avg_dwf_velocity_mps"]

    # Triangular hyetograph matches total depth 37.2 mm (Exe 3 TIMESERIES)
    hyeto = generate_design_hyetograph(
        cfg_egg["hydrology"],
        duration_min=20.0,
        dt_min=2.0,
        shape="triangular",
        peak_ratio_r=0.50,
        total_depth_override_mm=37.2,
    )
    assert len(hyeto) == 11
    assert abs(hyeto[-1]["cumulative_mm"] - 37.2) < 0.05
    assert abs(hyeto[5]["cumulative_mm"] - 18.6) < 0.1

    # EV1 / LN2 IDF fitting utility
    fit = fit_idf_ev1_ln2(
        {
            1.0: [22.0, 26.5, 31.0, 35.2, 29.0, 41.0, 24.5, 33.8],
            3.0: [38.0, 44.0, 51.0, 58.0, 47.0, 66.0, 42.0, 54.0],
            6.0: [52.0, 59.0, 68.0, 79.0, 62.0, 88.0, 55.0, 71.0],
        },
        return_period_yr=10.0,
    )
    assert fit["preferred_distribution"] in {"EV1", "LN2"}
    assert fit["ev1_gumbel"]["r2_log_log"] > 0.95

    # Native EPA SWMM 5.2 execution with EGG + RAINGAGES + TIMESERIES + CURVE_NUMBER + DWF
    solved = solve_collector_network(cfg_egg)
    swmm_res = run_drainage_swmm_verification(cfg_egg, solved, swmm_dir=tmp_path / "exe3_swmm")
    inp_txt = Path(swmm_res["inp_path"]).read_text(encoding="utf-8")
    assert "EGG " in inp_txt
    assert "[RAINGAGES]" in inp_txt
    assert "[TIMESERIES]" in inp_txt
    assert "[SUBCATCHMENTS]" in inp_txt
    assert "[DWF]" in inp_txt
    assert swmm_res["continuity_pass"] is True
    assert swmm_res["zero_flooding_pass"] is True
    assert swmm_res["overall_pass"] is True


def test_textbook_equations_becciu_twort_butler() -> None:
    from drainage import (
        BECCIU_TABELLA_9_2_RUNOFF_RANGES,
        ackers_manning_n_from_ks,
        compute_becciu_probabilistic_rational_k_phi,
        compute_becciu_runoff_phi,
        compute_italian_storage_method_peak,
        compute_rainfall_intensity_mm_hr,
    )
    from hydraulics.demographics import (
        compute_textbook_peaking_factors,
        resolve_demographic_demands,
    )
    from hydraulics.sizing import (
        _compute_clean_friction_loss_m,
        water_kinematic_viscosity_m2s,
    )

    # 1. Becciu & Paoletti p. 250 Eq. (6) Gibbs/Gifft vs Butler Table 9.4 (Babbitt, Harman, Fair-Geyer)
    pf = compute_textbook_peaking_factors(10000.0)
    assert abs(pf["gibbs_gifft_qmax_pf"] - (5.0 / (10.0 ** (1.0 / 6.0)))) < 1e-3
    assert abs(pf["gibbs_qmin_pf"] - (0.2 / (10.0 ** (1.0 / 6.0)))) < 1e-3
    assert abs(pf["babbitt_pf"] - (5.0 / (10.0 ** 0.2))) < 1e-3
    assert abs(pf["harman_pf"] - (1.0 + 14.0 / (4.0 + math.sqrt(10.0)))) < 1e-3
    assert abs(pf["fair_geyer_pf"] - ((18.0 + math.sqrt(10.0)) / (4.0 + math.sqrt(10.0)))) < 1e-3
    assert pf["prga_class_id"] == 2
    assert "Gibbs" in pf["references"]

    # 2. peak_factor_basis = "relative_to_q_max_day" (Q_p = C_p * C_g * Q_m)
    demo_base = {
        "resident_population": 10000,
        "floating_population": 0,
        "resident_per_capita_lpd": 250.0,
        "peak_hourly_factor": 1.6,
        "min_hourly_factor": 0.4,
        "daily_peak_factor": 1.4,
    }
    r_avg = resolve_demographic_demands({**demo_base, "peak_factor_basis": "relative_to_q_avg"})
    r_day = resolve_demographic_demands({**demo_base, "peak_factor_basis": "relative_to_q_max_day"})
    assert r_avg["peak_factor_basis"] == "relative_to_q_avg"
    assert r_day["peak_factor_basis"] == "relative_to_q_max_day"
    assert abs(r_day["q_h_max_lps"] / r_avg["q_h_max_lps"] - 1.4) < 1e-3

    with pytest.raises(ValueError, match="daily_peak_factor"):
        resolve_demographic_demands({
            "resident_population": 10000,
            "floating_population": 0,
            "resident_per_capita_lpd": 250.0,
            "peak_hourly_factor": 1.6,
            "min_hourly_factor": 0.4,
            "peak_factor_basis": "relative_to_q_max_day",
        })

    # 3. Twort Ch. 12 viscosity vs temperature & Chezy-Manning ("C-M") headloss
    assert abs(water_kinematic_viscosity_m2s(10.0) - 1.307e-6) < 1e-9
    assert abs(water_kinematic_viscosity_m2s(20.0) - 1.004e-6) < 1e-9
    dh_10 = _compute_clean_friction_loss_m(0.05, 0.25, 1000.0, "D-W", 0.1, temp_c=10.0)
    dh_20 = _compute_clean_friction_loss_m(0.05, 0.25, 1000.0, "D-W", 0.1, temp_c=20.0)
    assert dh_10 > dh_20 > 0.0
    dh_cm = _compute_clean_friction_loss_m(0.05, 0.25, 1000.0, "C-M", 0.013)
    v_chk = 0.05 / (math.pi * 0.25 * 0.25 / 4.0)
    expected_cm = 1000.0 * ((v_chk * 0.013) ** 2) / ((0.25 / 4.0) ** (4.0 / 3.0))
    assert abs(dh_cm - expected_cm) < 1e-4

    # 4. Twort Ch. 1 p. 18 linear UARL/ILI & IWA Water Loss Task Force FAVAD attribution
    leak_lin = compute_iwa_leakage_pressure_audit(
        baseline_mean_p_m=70.0,
        remediated_mean_p_m=35.0,
        total_pipe_len_m=8000.0,
        population=9742,
        n1_exponent=1.0,
    )
    assert "Twort 6th Ed. Ch. 1 p. 18" in leak_lin["method"]
    assert "FAVAD" not in leak_lin["method"]

    leak_pe = compute_iwa_leakage_pressure_audit(
        baseline_mean_p_m=70.0,
        remediated_mean_p_m=35.0,
        total_pipe_len_m=8000.0,
        population=9742,
        n1_exponent=1.5,
        carl_m3_per_d=500.0,
    )
    assert leak_pe["n1_exponent"] == 1.5
    assert leak_pe["favad_leakage_reduction_pct"] > leak_pe["pressure_leakage_reduction_pct"]
    assert leak_pe["ili_baseline"] is not None
    assert leak_pe["ili_remediated"] is not None
    assert leak_pe["ili_band"] in {"<=2 Well-managed", "2-8 Reduction potential", ">8 Urgent"}
    assert "IWA Water Loss Task Force FAVAD" in leak_pe["method"]

    # 5. Becciu & Paoletti runoff phi (p. 328 Eq. 12 + p. 324 Tabella 9.2), Eq. 11 K_phi, Eq. 17 D(n) & Eq. 18 URBIS
    assert abs(compute_becciu_runoff_phi(0.0) - 0.08) < 1e-6
    assert abs(compute_becciu_runoff_phi(1.0) - 0.57) < 1e-6
    assert abs(compute_becciu_runoff_phi(0.6) - (0.08 + 0.49 * 0.6)) < 1e-6

    assert set(BECCIU_TABELLA_9_2_RUNOFF_RANGES.keys()) == {"T_le_2", "T_2_to_10", "T_gt_10"}
    assert abs(compute_becciu_runoff_phi(1.0, method="tabella_9_2", return_period_yr=2.0, bound="low") - 0.60) < 1e-6
    assert abs(compute_becciu_runoff_phi(0.0, method="tabella_9_2", return_period_yr=2.0, bound="high") - 0.15) < 1e-6
    assert abs(compute_becciu_runoff_phi(0.5, method="tabella_9_2", return_period_yr=5.0, bound="mid") - (0.725 * 0.5 + 0.175 * 0.5)) < 1e-6
    assert abs(compute_becciu_runoff_phi(1.0, method="tabella_9_2", return_period_yr=20.0, bound="high") - 0.90) < 1e-6
    assert abs(compute_becciu_runoff_phi(0.0, method="tabella_9_2", return_period_yr=20.0, bound="low") - 0.15) < 1e-6

    kphi = compute_becciu_probabilistic_rational_k_phi(5.0, cv_phi=0.40, cv_imax=0.35)
    assert 1.10 < kphi["k_phi"] < 1.25
    assert "Eq. (11)" in kphi["reference"]

    inv = compute_italian_storage_method_peak(
        area_ha=25.0,
        phi=0.55,
        idf_a=45.0,
        idf_n=0.35,
        w0_m3_per_ha=50.0,
        network_vol_m3=500.0,
    )
    assert inv["q_peak_lps"] > 0.0
    assert inv["specific_storage_m3_per_ha"] == pytest.approx(70.0, abs=1e-3)
    assert 0.63 <= inv["D_n"] <= 0.70
    assert inv["attenuation_u"] == inv["D_n"]
    assert inv["k_method"] == "italian_storage_eq19"

    urb = compute_italian_storage_method_peak(
        area_ha=25.0,
        phi=0.55,
        idf_a=45.0,
        idf_n=0.35,
        tc_min=20.0,
        use_urbis_k=True,
    )
    assert urb["q_peak_lps"] > 0.0
    assert urb["reservoir_constant_k_min"] == pytest.approx(14.0, abs=1e-3)
    assert urb["k_method"] == "urbis_0.7_tc"
    assert urb["D_n"] == inv["D_n"]

    # 6. Butler climate_change_factor (CCA)
    h_base = {"idf_mode": "power_law", "power_law": {"a_mm_hr_pow": 40.0, "n_exponent": 0.35}}
    i_1 = compute_rainfall_intensity_mm_hr(h_base, 30.0)
    i_cca = compute_rainfall_intensity_mm_hr({**h_base, "climate_change_factor": 1.25}, 30.0)
    assert i_cca["climate_change_factor"] == 1.25
    assert abs(i_cca["intensity_mm_hr"] / i_1["intensity_mm_hr"] - 1.25) < 1e-3

    # 7. Butler Ackers n(ks) & open-channel Colebrook-White vs Manning
    n_ack = ackers_manning_n_from_ks(1.5)
    assert abs(n_ack - 0.012 * (1.5 ** (1.0 / 6.0))) < 1e-6
    cat_cw = validate_drainage_pipe_catalog([
        {"label": "DN600", "shape": "circular", "di_mm": 600.0, "manning_n": n_ack, "material": "RC"},
        {"label": "EGG_800x1200", "shape": "egg", "height_mm": 1200.0, "manning_n": n_ack, "material": "RC"},
    ])
    for cond in cat_cw:
        s_ms = solve_partial_flow_conduit(cond, 250.0, 0.006, 0.75, hydraulic_formula="manning_strickler")
        s_cw = solve_partial_flow_conduit(cond, 250.0, 0.006, 0.75, hydraulic_formula="colebrook_white")
        assert s_ms is not None and s_cw is not None
        assert abs(s_cw["filling_ratio"] - s_ms["filling_ratio"]) < 0.12

    # 8. max_slope drop manhole enforcement in solve_collector_network (real steep terrain)
    cfg_steep = build_altofonte_drainage_config(scenario="exe3_combined_egg")
    cfg_steep["criteria"]["max_slope"] = 0.020
    first_rid = cfg_steep["network"]["reaches"][0]["id"]
    cfg_steep["network"]["reaches"][0].pop("slope_m_per_m", None)
    cfg_steep["network"]["nodes"][0]["ground_elev_m"] = float(cfg_steep["network"]["nodes"][1]["ground_elev_m"]) + 18.0
    solved_steep = solve_collector_network(cfg_steep)
    first_reach = next(r for r in solved_steep["reaches"] if r["reach_id"] == first_rid)
    assert first_reach["slope_m_per_m"] <= 0.020 + 1e-6
    assert any(dm.get("reason") == "max_slope_exceeded_drop" for dm in solved_steep["drop_manholes"])


def test_siptas_code_parser_ed50_reprojection_and_geojson_export() -> None:
    from spatial.siptas import (
        SIPTAS_BDA_TABLES,
        SIPTAS_BDG_LAYERS,
        SIPTAS_CRS_EPSG,
        build_siptas_compatible_geojson,
        normalize_siptas_record,
        parse_siptas_code,
        reproject_crs_to_siptas_ed50,
        reproject_siptas_ed50_to_crs,
    )

    assert SIPTAS_CRS_EPSG == "EPSG:23033"
    assert len(SIPTAS_BDG_LAYERS["sitas_dir"]) == 10
    assert len(SIPTAS_BDG_LAYERS["common_cbase_dir"]) == 9
    assert len(SIPTAS_BDG_LAYERS["arcims_services"]) == 8
    assert "T_Gestori" in SIPTAS_BDA_TABLES["reference_tables"]

    cases = [
        ("R19004", "hydrographic_basin", "004", None),
        ("R 19 039", "hydrographic_basin", "039", None),
        ("R19CC", "hydrogeological_basin", "CC", None),
        ("R19MP", "hydrogeological_basin", "MP", None),
        ("R19033LA001", "artificial_reservoir", "033", "001"),
        ("R19078LN001", "natural_lake", "078", "001"),
        ("R19026CA001", "surface_watercourse", "026", "001"),
        ("R19011AT001", "transitional_water", "011", "001"),
        ("R19AC001", "coastal_water", None, "001"),
        ("R19CCCS01", "groundwater_body", "CC", "01"),
    ]
    for code, expected_type, expected_basin, expected_seq in cases:
        parsed = parse_siptas_code(code)
        assert parsed["valid"] is True, f"Expected valid SIPTAS code for {code}"
        assert parsed["region_code"] == "R19"
        assert parsed["entity_type"] == expected_type
        assert parsed["basin_code"] == expected_basin
        assert parsed["sequence_code"] == expected_seq

    bad = parse_siptas_code("INVALID_999")
    assert bad["valid"] is False
    assert bad["entity_type"] is None

    # Altofonte profile metadata SIPTAS codes parse cleanly
    sip_ref = ALTOFONTE_METADATA["siptas_reference"]
    assert parse_siptas_code(sip_ref["hydrographic_basin_code"])["entity_type"] == "hydrographic_basin"
    assert parse_siptas_code(sip_ref["hydrogeological_basin_code"])["entity_type"] == "hydrogeological_basin"

    # Round-trip ED50 / UTM 33N (EPSG:23033) <-> EPSG:32632 (Altofonte) and EPSG:32633
    x_ed50, y_ed50 = 380585.0, 4200457.0  # Invaso Rosamarina example from ALL.21.4 p.11
    for target_epsg in ("EPSG:32632", "EPSG:32633"):
        x_t, y_t = reproject_siptas_ed50_to_crs(x_ed50, y_ed50, target_epsg)
        x_rt, y_rt = reproject_crs_to_siptas_ed50(x_t, y_t, target_epsg)
        assert abs(x_rt - x_ed50) < 0.05
        assert abs(y_rt - y_ed50) < 0.05

    norm = normalize_siptas_record(
        {
            "Denominazione": "Invaso Rosamarina",
            "CODICE": "R19033LA001",
            "Coord. X": x_ed50,
            "Coord. Y": y_ed50,
            "Volume d'invaso (m3)": 130000000.0,
            "Custom_Note": "ok",
        },
        target_epsg="EPSG:32632",
    )
    assert norm["name"] == "Invaso Rosamarina"
    assert norm["code_parsed"]["entity_type"] == "artificial_reservoir"
    assert norm["storage_volume_m3"] == 130000000.0
    assert norm["extra_attributes"] == {"Custom_Note": "ok"}
    assert norm["target_epsg"] == "EPSG:32632"
    assert "x_projected" in norm and "y_projected" in norm

    fc = build_siptas_compatible_geojson(
        [{"name": "Altofonte Tank", "code": "R19039", "type": "Serbatoio", "x": 883000.0, "y": 4219000.0, "area_m2": 660.0}],
        source_epsg="EPSG:32632",
        layer_name="Corpi idrici",
        reproject_to_ed50=True,
    )
    assert fc["type"] == "FeatureCollection"
    assert fc["siptas_metadata"]["output_epsg"] == "EPSG:23033"
    props = fc["features"][0]["properties"]
    assert props["NOME"] == "Altofonte Tank"
    assert props["CODICE"] == "R19039"
    assert props["TIPO"] == "Serbatoio"
    assert props["AREA"] == 660.0
    assert props["Datum"] == "UTM ED50"
    assert props["Fuso"] == 33


def test_sii_governance_audit_grounded_in_anea_2007() -> None:
    from hydraulics.demographics import build_sii_governance_audit

    partial = build_sii_governance_audit(
        has_transmission=False,
        has_distribution=True,
        has_drainage=False,
    )
    assert partial["is_full_integrated_sii"] is False
    assert partial["covered_segment_count"] == 1
    assert partial["numerical_kpi_thresholds_defined_in_source"] is False
    assert len(partial["legge_galli_objectives"]) == 4
    assert partial["governance_checklist"]["tariff_revision_cycle_years"] == 3

    full = build_sii_governance_audit(
        has_transmission=True,
        has_distribution=True,
        has_drainage=True,
        ato_name="ATO 1 Palermo",
        operator_name="Gestore Unico",
        has_piano_di_ambito=True,
        has_convenzione=True,
    )
    assert full["is_full_integrated_sii"] is True
    assert full["covered_segment_count"] == 3
    assert full["governance_checklist"]["ato_name"] == "ATO 1 Palermo"
    assert full["governance_checklist"]["piano_di_ambito_present"] is True
    assert full["governance_checklist"]["convenzione_affidamento_present"] is True
    assert full["numerical_kpi_thresholds_defined_in_source"] is False
