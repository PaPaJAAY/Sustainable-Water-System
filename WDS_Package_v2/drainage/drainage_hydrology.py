"""
drainage_hydrology.py
=====================
100% location-agnostic urban stormwater & sanitary drainage hydrology module.

Implements:
- Strict missing-data & physical-bounds validation (zero hardcoded regional rainfall
  exponents, curve numbers, or runoff coefficients).
- Dual-mode Intensity-Duration-Frequency (IDF) engine:
    1. "power_law"         : i(t_c, T) = a(T) * t_c^(n(T) - 1) with optional sub-hourly scaling
                             beta = beta_1 * P60_med^beta_2 (applied continuously for t_c < 60 min)
                             and opt-in Bonaccorso et al. (2020) / Morbidelli et al. (2017) presets/SAF.
    2. "gev_simple_scaling": 4-parameter GEV simple-scaling DDF model (Bonaccorso et al. 2020 Eqs. 8-9)
                             computing h(1h, T) from (mu_1h_mm, sigma_1h_mm, xi_1h, return_period_yr)
                             with smooth xi -> 0 Gumbel limit and scale-invariant duration scaling.
    3. "direct_idf"        : Log-log or linear interpolation over user-supplied (duration_min, intensity_mm_hr) table.
- Dual-mode infiltration / runoff engine:
    1. "scs_cn"       : Direct SCS Curve Number CN in (0, 100] with configurable initial abstraction lambda (default 0.20).
    2. "rational_phi" : Direct runoff coefficient phi in (0, 1], plus exact closed-form SCS CN back-derivation from (phi, P).
- Dynamic time of concentration t_c = t_entry + sum(L_k / (60 * c_w * v_k)) accumulated along longest upstream path.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_PARENT_PKG_DIR = Path(__file__).resolve().parent.parent
if str(_PARENT_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PARENT_PKG_DIR))
from hydrology_schema import (
    BONACCORSO_2020_SICILY_SUBREGIONS,
    BONACCORSO_VALID_DURATION_MIN_RANGE,
    BONACCORSO_VALID_P60_MED_MM_RANGE,
    MORBIDELLI_2017_SAF_1H_PRESETS,
    MORBIDELLI_2017_SAF_TABLE,
    VALID_IDF_INTERP,
    VALID_IDF_MODES,
    VALID_OUT_OF_RANGE_POLICIES,
    VALID_SAF_PRESETS,
    _is_finite_number,
    _make_advisory,
    _resolve_gev_scaling_exponent,
    collect_idf_validation_issues,
    compute_gev_1h_quantile_mm,
    resolve_sampling_adjustment,
    resolve_subhourly_scaling_params,
    validate_idf_parameters,
)


VALID_RUNOFF_MODES = {"scs_cn", "rational_phi"}
VALID_HSG_GROUPS = {"A", "B", "C", "D"}


def validate_hydrology_config(hydro_cfg: Dict[str, Any]) -> None:
    """Validate all required hydrology parameters strictly with zero silent regional defaults."""
    if not isinstance(hydro_cfg, dict):
        raise ValueError("Config must contain a 'hydrology' mapping.")

    issues = collect_idf_validation_issues(hydro_cfg)

    runoff_mode = str(hydro_cfg.get("runoff_mode") or "").strip().lower()
    if runoff_mode not in VALID_RUNOFF_MODES:
        issues.append(f"hydrology.runoff_mode must be one of {sorted(VALID_RUNOFF_MODES)} (got {runoff_mode!r}).")

    lam_ia = hydro_cfg.get("scs_lambda_ia", 0.20)
    if not _is_finite_number(lam_ia) or float(lam_ia) < 0.0:
        issues.append(f"hydrology.scs_lambda_ia must be finite and >= 0 (got {lam_ia!r}).")

    t_entry = hydro_cfg.get("entry_time_min")
    if not _is_finite_number(t_entry) or float(t_entry) <= 0.0:
        issues.append(f"hydrology.entry_time_min must be explicitly configured, finite, and > 0 (got {t_entry!r}).")

    if issues:
        raise ValueError("INVALID DRAINAGE HYDROLOGY CONFIGURATION:\n  - " + "\n  - ".join(issues))


def compute_rainfall_intensity_mm_hr(
    hydro_cfg: Dict[str, Any],
    tc_min: float,
) -> Dict[str, Any]:
    """Evaluate design rainfall intensity i(t_c, T) [mm/h] and rainfall depth P(t_c) [mm]."""
    if not _is_finite_number(tc_min) or float(tc_min) <= 0.0:
        raise ValueError(f"Time of concentration tc_min must be finite and > 0 (got {tc_min!r}).")

    tc = float(tc_min)
    t_hr = tc / 60.0
    raw_cca = hydro_cfg.get("climate_change_factor", 1.0)
    if raw_cca is None:
        cca = 1.0
    elif not _is_finite_number(raw_cca) or float(raw_cca) <= 0.0:
        raise ValueError(f"hydrology.climate_change_factor must be finite and > 0 (got {raw_cca!r}).")
    else:
        cca = float(raw_cca)
    idf_mode = str(hydro_cfg["idf_mode"]).strip().lower()
    dur_lo, dur_hi = BONACCORSO_VALID_DURATION_MIN_RANGE

    if idf_mode == "power_law":
        pl = hydro_cfg["power_law"]
        a_raw = float(pl["a_mm_hr_pow"])
        n = float(pl["n_exponent"])
        saf_cfg = pl.get("sampling_adjustment") if pl.get("sampling_adjustment") is not None else hydro_cfg.get("sampling_adjustment")
        saf_res = resolve_sampling_adjustment(saf_cfg)
        saf_factor = saf_res["factor"]
        a_adj = a_raw * saf_factor

        sub = pl.get("subhourly_scaling")
        sub_beta: Optional[float] = None
        regional_preset: Optional[str] = None
        p60_raw: Optional[float] = None
        p60_adj: Optional[float] = None
        p60_src: Optional[str] = None
        advisories: List[Dict[str, Any]] = []
        effective_exp = n
        method = "power_law_standard"

        if isinstance(sub, dict) and sub.get("enabled", False) and tc < 60.0:
            sub_res = resolve_subhourly_scaling_params(
                sub,
                saf_factor=saf_factor,
                apply_saf_to_p60_med=saf_res["apply_saf_to_p60_med"],
            )
            sub_beta = sub_res["beta"]
            regional_preset = sub_res["regional_preset"]
            p60_raw = sub_res["p60_med_raw_mm"]
            p60_adj = sub_res["p60_med_adjusted_mm"]
            p60_src = sub_res["p60_med_source"]
            advisories.extend(sub_res["advisories"])
            effective_exp = sub_beta
            method = "power_law_subhourly_beta"
            if tc < dur_lo:
                advisories.append(
                    _make_advisory(
                        code="SUBHOURLY_TC_BELOW_VALID_MIN",
                        severity="warning",
                        metric="tc_min",
                        observed=round(tc, 4),
                        valid_range=f"[{dur_lo:.0f}, {dur_hi:.0f}] min",
                        message=(
                            f"Sub-hourly scaling applied at tc={tc:.2f} min, below Bonaccorso et al. (2020) "
                            f"Chow-validated range [{dur_lo:.0f}, {dur_hi:.0f}] min."
                        ),
                    )
                )

        # i(t_c, T) = a_adj(T) * t_hr^(effective_exp - 1) -> continuous at t_hr = 1.0 h (i = a_adj)
        i_mm_hr = a_adj * (t_hr ** (effective_exp - 1.0)) * cca
        p_mm = i_mm_hr * t_hr
        return {
            "idf_mode": "power_law",
            "method": method,
            "tc_min": round(tc, 4),
            "tc_hr": round(t_hr, 6),
            "intensity_mm_hr": round(i_mm_hr, 4),
            "rainfall_depth_mm": round(p_mm, 4),
            "climate_change_factor": round(cca, 4),
            "effective_exponent": round(effective_exp, 6),
            "subhourly_beta": round(sub_beta, 6) if sub_beta is not None else None,
            "regional_preset": regional_preset,
            "saf_applied": round(saf_factor, 6),
            "saf_preset": saf_res["preset"],
            "h_1h_raw_mm": round(a_raw, 4),
            "h_1h_adjusted_mm": round(a_adj, 4),
            "p60_med_raw_mm": round(p60_raw, 4) if p60_raw is not None else None,
            "p60_med_adjusted_mm": round(p60_adj, 4) if p60_adj is not None else None,
            "p60_med_source": p60_src,
            "advisories": advisories,
        }

    if idf_mode == "gev_simple_scaling":
        gev = hydro_cfg["gev_simple_scaling"]
        h_1h_raw = compute_gev_1h_quantile_mm(
            gev["mu_1h_mm"],
            gev["sigma_1h_mm"],
            gev["xi_1h"],
            gev["return_period_yr"],
        )
        saf_cfg = gev.get("sampling_adjustment") if gev.get("sampling_adjustment") is not None else hydro_cfg.get("sampling_adjustment")
        saf_res = resolve_sampling_adjustment(saf_cfg)
        saf_factor = saf_res["factor"]
        h_1h_adj = h_1h_raw * saf_factor

        exp_info = _resolve_gev_scaling_exponent(
            gev,
            saf_factor=saf_factor,
            apply_saf_to_p60_med=saf_res["apply_saf_to_p60_med"],
        )
        sub_beta = exp_info["beta"]
        sub_res = exp_info["sub_res"]
        advisories = list(sub_res["advisories"]) if sub_res is not None else []
        regional_preset = sub_res["regional_preset"] if sub_res is not None else None
        p60_raw = sub_res["p60_med_raw_mm"] if sub_res is not None else None
        p60_adj = sub_res["p60_med_adjusted_mm"] if sub_res is not None else None
        p60_src = sub_res["p60_med_source"] if sub_res is not None else "direct_scaling_exponent_n"

        n_long = gev.get("n_long_duration_exponent")
        if tc <= dur_hi:
            effective_exp = sub_beta
            method = (
                "gev_simple_scaling_subhourly"
                if exp_info["source"] == "subhourly_scaling"
                else "gev_simple_scaling_direct_n"
            )
            if tc < dur_lo:
                advisories.append(
                    _make_advisory(
                        code="SUBHOURLY_TC_BELOW_VALID_MIN",
                        severity="warning",
                        metric="tc_min",
                        observed=round(tc, 4),
                        valid_range=f"[{dur_lo:.0f}, {dur_hi:.0f}] min",
                        message=(
                            f"GEV simple-scaling applied at tc={tc:.2f} min, below Bonaccorso et al. (2020) "
                            f"Chow-validated range [{dur_lo:.0f}, {dur_hi:.0f}] min."
                        ),
                    )
                )
        else:
            if n_long is not None:
                effective_exp = float(n_long)
                method = "gev_simple_scaling_long_duration"
            else:
                effective_exp = sub_beta
                method = (
                    "gev_simple_scaling_subhourly"
                    if exp_info["source"] == "subhourly_scaling"
                    else "gev_simple_scaling_direct_n"
                )
                advisories.append(
                    _make_advisory(
                        code="GEV_LONG_DURATION_EXTRAPOLATION",
                        severity="warning",
                        metric="tc_min",
                        observed=round(tc, 4),
                        valid_range=f"[{dur_lo:.0f}, {dur_hi:.0f}] min",
                        message=(
                            f"GEV sub-hourly exponent beta={sub_beta:.4f} extrapolated above 60 min "
                            f"(tc={tc:.2f} min) without an explicit n_long_duration_exponent."
                        ),
                    )
                )

        i_mm_hr = h_1h_adj * (t_hr ** (effective_exp - 1.0)) * cca
        p_mm = i_mm_hr * t_hr
        return {
            "idf_mode": "gev_simple_scaling",
            "method": method,
            "tc_min": round(tc, 4),
            "tc_hr": round(t_hr, 6),
            "intensity_mm_hr": round(i_mm_hr, 4),
            "rainfall_depth_mm": round(p_mm, 4),
            "climate_change_factor": round(cca, 4),
            "effective_exponent": round(effective_exp, 6),
            "subhourly_beta": round(sub_beta, 6),
            "regional_preset": regional_preset,
            "saf_applied": round(saf_factor, 6),
            "saf_preset": saf_res["preset"],
            "h_1h_raw_mm": round(h_1h_raw, 4),
            "h_1h_adjusted_mm": round(h_1h_adj, 4),
            "p60_med_raw_mm": round(p60_raw, 4) if p60_raw is not None else None,
            "p60_med_adjusted_mm": round(p60_adj, 4) if p60_adj is not None else None,
            "p60_med_source": p60_src,
            "advisories": advisories,
        }

    # Direct IDF table interpolation
    tbl = sorted(
        [(float(r["duration_min"]), float(r["intensity_mm_hr"])) for r in hydro_cfg["direct_idf_table"]],
        key=lambda x: x[0],
    )
    interp = str(hydro_cfg.get("idf_interpolation") or "log_log").strip().lower()
    oor_policy = str(hydro_cfg.get("idf_out_of_range_policy") or "error").strip().lower()

    d_min, d_max = tbl[0][0], tbl[-1][0]
    if tc < d_min or tc > d_max:
        if oor_policy == "error":
            raise ValueError(
                f"Time of concentration t_c={tc:.2f} min lies outside direct_idf_table range [{d_min}, {d_max}] min. "
                "Extend direct_idf_table or explicitly set idf_out_of_range_policy: 'clamp'."
            )
        tc_eval = min(max(tc, d_min), d_max)
        clamped = True
    else:
        tc_eval = tc
        clamped = False

    i_mm_hr = tbl[-1][1]
    for idx in range(len(tbl) - 1):
        d0, i0 = tbl[idx]
        d1, i1 = tbl[idx + 1]
        if d0 <= tc_eval <= d1:
            if math.isclose(tc_eval, d0):
                i_mm_hr = i0
            elif math.isclose(tc_eval, d1):
                i_mm_hr = i1
            elif interp == "log_log":
                w = (math.log(tc_eval) - math.log(d0)) / (math.log(d1) - math.log(d0))
                i_mm_hr = math.exp(math.log(i0) + w * (math.log(i1) - math.log(i0)))
            else:
                w = (tc_eval - d0) / (d1 - d0)
                i_mm_hr = i0 + w * (i1 - i0)
            break

    i_mm_hr = i_mm_hr * cca
    p_mm = i_mm_hr * t_hr
    return {
        "idf_mode": "direct_idf",
        "method": f"direct_idf_{interp}" + ("_clamped" if clamped else ""),
        "tc_min": round(tc, 4),
        "tc_hr": round(t_hr, 6),
        "intensity_mm_hr": round(i_mm_hr, 4),
        "rainfall_depth_mm": round(p_mm, 4),
        "climate_change_factor": round(cca, 4),
        "effective_exponent": None,
        "subhourly_beta": None,
        "regional_preset": None,
        "saf_applied": 1.0,
        "saf_preset": "none",
        "h_1h_raw_mm": None,
        "h_1h_adjusted_mm": None,
        "p60_med_raw_mm": None,
        "p60_med_adjusted_mm": None,
        "p60_med_source": None,
        "advisories": [],
    }


# Becciu & Paoletti (2a ed., Cap. 9 p. 324 Tabella 9.2) return-period runoff coefficients
BECCIU_TABELLA_9_2_RUNOFF_RANGES: Dict[str, Dict[str, Any]] = {
    "T_le_2": {
        "return_period_label": "T <= 2 yr",
        "phi_imp_range": (0.60, 0.75),
        "phi_perm_range": (0.00, 0.15),
    },
    "T_2_to_10": {
        "return_period_label": "2 < T <= 10 yr",
        "phi_imp_range": (0.65, 0.80),
        "phi_perm_range": (0.10, 0.25),
    },
    "T_gt_10": {
        "return_period_label": "T > 10 yr",
        "phi_imp_range": (0.70, 0.90),
        "phi_perm_range": (0.15, 0.30),
    },
}


def compute_becciu_runoff_phi(
    impervious_fraction: float,
    *,
    method: str = "empirical_mean_eq12",
    return_period_yr: Optional[float] = None,
    phi_imp: Optional[float] = None,
    phi_perm: Optional[float] = None,
    bound: str = "mid",
) -> float:
    """Compute Becciu & Paoletti (2a ed., Cap. 9) runoff coefficient phi.

    Methods:
      - "empirical_mean_eq12" (default, p. 328 Eq. 12, Becciu & Paoletti 1997):
            mu_phi = 0.08 + 0.49 * IMP  (= 0.57 * IMP + 0.08 * (1 - IMP))
      - "tabella_9_2" (p. 323 Eq. 2 + p. 324 Tabella 9.2, return-period dependent):
            phi = phi_IMP * IMP + phi_PERM * (1 - IMP)
    """
    imp = min(max(float(impervious_fraction), 0.0), 1.0)
    m = str(method or "empirical_mean_eq12").strip().lower()
    if m == "empirical_mean_eq12":
        return round(0.08 + 0.49 * imp, 6)
    if m == "tabella_9_2":
        if return_period_yr is not None and float(return_period_yr) <= 2.0:
            band = BECCIU_TABELLA_9_2_RUNOFF_RANGES["T_le_2"]
        elif return_period_yr is not None and float(return_period_yr) > 10.0:
            band = BECCIU_TABELLA_9_2_RUNOFF_RANGES["T_gt_10"]
        else:
            band = BECCIU_TABELLA_9_2_RUNOFF_RANGES["T_2_to_10"]

        b = str(bound or "mid").strip().lower()
        if b == "low":
            idx_fn = lambda r: r[0]
        elif b == "mid":
            idx_fn = lambda r: 0.5 * (r[0] + r[1])
        elif b == "high":
            idx_fn = lambda r: r[1]
        else:
            raise ValueError(f"Unsupported bound '{bound}' (expected 'low', 'mid', or 'high').")

        p_imp = float(phi_imp) if phi_imp is not None else idx_fn(band["phi_imp_range"])
        p_perm = float(phi_perm) if phi_perm is not None else idx_fn(band["phi_perm_range"])
        return round(p_imp * imp + p_perm * (1.0 - imp), 6)
    raise ValueError(f"Unsupported method '{method}' (expected 'empirical_mean_eq12' or 'tabella_9_2').")


def compute_becciu_probabilistic_rational_k_phi(
    return_period_yr: float,
    *,
    cv_phi: float = 0.40,
    cv_imax: float = 0.35,
) -> Dict[str, Any]:
    """Compute Becciu & Paoletti (2000) probabilistic Rational correction factor K_phi (2a ed. p. 328 Eq. 11)."""
    t_yr = float(return_period_yr)
    cv_p = float(cv_phi)
    cv_i = float(cv_imax)
    if t_yr <= 1.0:
        raise ValueError(f"return_period_yr must be > 1.0 (got {return_period_yr!r}).")
    if cv_p < 0.0:
        raise ValueError(f"cv_phi must be >= 0 (got {cv_phi!r}).")
    if cv_i < 0.0:
        raise ValueError(f"cv_imax must be >= 0 (got {cv_imax!r}).")

    k_t = -0.45 - 0.78 * math.log(-math.log(1.0 - 1.0 / t_yr))
    num = 1.0 + k_t * math.sqrt(cv_p * cv_p + cv_i * cv_i + (cv_i * cv_i) * (cv_p * cv_p))
    den = 1.0 + k_t * cv_i
    k_phi = num / den
    return {
        "return_period_yr": round(t_yr, 3),
        "k_t_gumbel": round(k_t, 4),
        "cv_phi": round(cv_p, 4),
        "cv_imax": round(cv_i, 4),
        "k_phi": round(k_phi, 4),
        "reference": "Becciu & Paoletti (2000), 2a ed. Cap. 9 p. 328 Eq. (11)",
    }


def compute_italian_storage_method_peak(
    area_ha: float,
    phi: float,
    idf_a: float,
    idf_n: float,
    *,
    w0_m3_per_ha: float = 50.0,
    network_vol_m3: float = 0.0,
    tc_min: Optional[float] = None,
    use_urbis_k: bool = False,
) -> Dict[str, Any]:
    """Compute peak discharge via Metodo dell'Invaso Italiano (Becciu & Paoletti 2a ed. Cap. 9 pp. 332-333).

    Supports:
      - Default Italian Storage Method (Eqs. 10b, 15-17, 19): W = k*Q with w = w0 + network_vol_m3 / area_ha [m^3/ha]
      - Metodo URBIS (Eq. 18, Mignosa & Paoletti 1986): k = 0.7 * T_c when use_urbis_k=True and tc_min > 0
    """
    a_ha = float(area_ha)
    phi_v = float(phi)
    a_idf = float(idf_a)
    n_exp = float(idf_n)
    if a_ha <= 0.0:
        raise ValueError(f"area_ha must be > 0 (got {area_ha!r}).")
    if not (0.0 < phi_v <= 1.0):
        raise ValueError(f"phi must be in (0, 1] (got {phi!r}).")
    if a_idf <= 0.0:
        raise ValueError(f"idf_a must be > 0 (got {idf_a!r}).")
    if not (0.0 < n_exp < 1.0):
        raise ValueError(f"idf_n must be in (0, 1) (got {idf_n!r}).")

    # Solve (1 - n)*(1 - e^-C) - C*e^-C = 0 for optimal dimensionless storm duration C(n) = theta_c / k (Eq. 15-16)
    lo, hi = 1e-6, 15.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if (1.0 - n_exp) * (1.0 - math.exp(-mid)) - mid * math.exp(-mid) < 0.0:
            lo = mid
        else:
            hi = mid
    x_star = 0.5 * (lo + hi)
    att_1_minus_exp = 1.0 - math.exp(-x_star)
    # Exact Becciu & Paoletti Eq. (17), p. 332: D(n) = C^(n - 1) * (1 - exp(-C))
    d_n = (x_star ** (n_exp - 1.0)) * att_1_minus_exp

    if use_urbis_k:
        if tc_min is None or float(tc_min) <= 0.0:
            raise ValueError("tc_min (> 0) is required when use_urbis_k=True (Metodo URBIS Eq. 18: k = 0.7 * T_c).")
        k_hr = 0.7 * (float(tc_min) / 60.0)
        u_peak_lps_ha = (10.0 / 3.6) * d_n * phi_v * a_idf * (k_hr ** (n_exp - 1.0))
        q_peak_lps = u_peak_lps_ha * a_ha
        w_spec_m3_ha = k_hr * (u_peak_lps_ha * 3.6)
        theta_crit_min = x_star * k_hr * 60.0
        k_method = "urbis_0.7_tc"
        method_label = "Metodo dell'Invaso Lineare — URBIS k=0.7*Tc (Becciu & Paoletti 2a ed. pp. 332-333 Eqs. 10b, 17, 18)"
    else:
        w_spec_m3_ha = max(float(w0_m3_per_ha), 0.0) + max(float(network_vol_m3), 0.0) / a_ha
        if w_spec_m3_ha <= 0.0:
            raise ValueError("Total specific storage w0 + network_vol_m3/area_ha must be > 0.")
        eta = d_n ** (1.0 / n_exp)
        q_spec_m3_h_ha = ((10.0 * phi_v * a_idf) ** (1.0 / n_exp)) * eta * (w_spec_m3_ha ** (-(1.0 - n_exp) / n_exp))
        u_peak_lps_ha = q_spec_m3_h_ha / 3.6
        q_peak_lps = u_peak_lps_ha * a_ha
        k_hr = w_spec_m3_ha / q_spec_m3_h_ha
        theta_crit_min = x_star * k_hr * 60.0
        k_method = "italian_storage_eq19"
        method_label = "Metodo dell'Invaso Italiano (Becciu & Paoletti 2a ed. pp. 332-333 Eqs. 10b, 15-17, 19)"

    return {
        "q_peak_lps": round(q_peak_lps, 3),
        "u_peak_lps_per_ha": round(u_peak_lps_ha, 3),
        "specific_storage_m3_per_ha": round(w_spec_m3_ha, 3),
        "reservoir_constant_k_min": round(k_hr * 60.0, 3),
        "critical_duration_min": round(theta_crit_min, 3),
        "C_n": round(x_star, 4),
        "x_star": round(x_star, 4),
        "D_n": round(d_n, 4),
        "attenuation_u": round(d_n, 4),
        "attenuation_1_minus_exp_minus_C": round(att_1_minus_exp, 4),
        "k_method": k_method,
        "method": method_label,
    }


def derive_scs_cn_from_phi(
    phi: float,
    p_design_mm: float,
    lambda_ia: float = 0.20,
) -> float:
    """Invert the SCS runoff equation P_e / P = phi to derive the equivalent Curve Number CN in (0, 100]."""
    if not _is_finite_number(phi) or not (0.0 < float(phi) <= 1.0):
        raise ValueError(f"Runoff coefficient phi must be finite and in (0, 1] (got {phi!r}).")
    if not _is_finite_number(p_design_mm) or float(p_design_mm) <= 0.0:
        raise ValueError(f"Design rainfall depth p_design_mm must be finite and > 0 (got {p_design_mm!r}).")
    if not _is_finite_number(lambda_ia) or float(lambda_ia) < 0.0:
        raise ValueError(f"lambda_ia must be finite and >= 0 (got {lambda_ia!r}).")

    phi_f = float(phi)
    p = float(p_design_mm)
    lam = float(lambda_ia)

    if math.isclose(phi_f, 1.0, abs_tol=1e-9):
        return 100.0

    q_e = phi_f * p
    if lam == 0.0:
        s_mm = p * (1.0 - phi_f) / phi_f
    else:
        a_q = lam * lam
        b_q = 2.0 * lam * p + (1.0 - lam) * q_e
        c_q = p * p * (1.0 - phi_f)
        disc = max(0.0, b_q * b_q - 4.0 * a_q * c_q)
        s_mm = (b_q - math.sqrt(disc)) / (2.0 * a_q)

    cn = 1000.0 / (10.0 + s_mm / 25.4)
    return round(min(max(cn, 1e-3), 100.0), 4)


def compute_composite_runoff_from_gis_landuse(
    landuse_segments: Any,
    lookup_table: Any,
    lookup_citation: Any,
    runoff_mode: str,
) -> Dict[str, Any]:
    """Compute area-weighted composite CN or phi strictly from verifiable GIS land-use + HSG data & cited lookup table."""
    mode = str(runoff_mode or "").strip().lower()
    if mode not in VALID_RUNOFF_MODES:
        raise ValueError(f"Unsupported runoff_mode '{runoff_mode}'.")

    citation = str(lookup_citation or "").strip()
    if not citation:
        raise ValueError(
            "Zero-assumption runoff guard: GIS composite CN/phi derivation requires a documented "
            "lookup table citation (hydrology.runoff_lookup_citation)."
        )
    if not isinstance(lookup_table, dict) or not lookup_table:
        raise ValueError(
            "Zero-assumption runoff guard: GIS composite CN/phi derivation requires an explicit "
            "hydrology.runoff_lookup_table mapping land_use -> {HSG: value}."
        )
    if not isinstance(landuse_segments, list) or len(landuse_segments) == 0:
        raise ValueError("Catchment landuse_hsg must be a non-empty list of {land_use, hsg, area_ha} entries.")

    total_area = 0.0
    weighted_sum = 0.0
    breakdown: List[Dict[str, Any]] = []
    for idx, seg in enumerate(landuse_segments):
        if not isinstance(seg, dict):
            raise ValueError(f"landuse_hsg[{idx}] must be a mapping.")
        lu = str(seg.get("land_use") or "").strip()
        hsg = str(seg.get("hsg") or "").strip().upper()
        area = seg.get("area_ha")
        if not lu:
            raise ValueError(f"landuse_hsg[{idx}].land_use is required.")
        if hsg not in VALID_HSG_GROUPS:
            raise ValueError(f"landuse_hsg[{idx}].hsg must be one of {sorted(VALID_HSG_GROUPS)} (got {hsg!r}).")
        if not _is_finite_number(area) or float(area) <= 0.0:
            raise ValueError(f"landuse_hsg[{idx}].area_ha must be finite and > 0 (got {area!r}).")

        lu_row = lookup_table.get(lu)
        if not isinstance(lu_row, dict) or hsg not in lu_row or not _is_finite_number(lu_row[hsg]):
            raise ValueError(
                f"Unverified GIS land-use/soil pair ({lu!r}, HSG={hsg!r}) missing from cited lookup table ({citation})."
            )
        val = float(lu_row[hsg])
        if mode == "scs_cn" and not (0.0 < val <= 100.0):
            raise ValueError(f"Lookup CN for ({lu}, {hsg}) must be in (0, 100] (got {val}).")
        if mode == "rational_phi" and not (0.0 < val <= 1.0):
            raise ValueError(f"Lookup phi for ({lu}, {hsg}) must be in (0, 1] (got {val}).")

        a_f = float(area)
        total_area += a_f
        weighted_sum += val * a_f
        breakdown.append({"land_use": lu, "hsg": hsg, "area_ha": round(a_f, 4), "value": round(val, 4)})

    composite = weighted_sum / total_area
    return {
        "runoff_mode": mode,
        "composite_value": round(composite, 4),
        "total_area_ha": round(total_area, 4),
        "lookup_citation": citation,
        "source": "verified_gis_landuse_hsg",
        "breakdown": breakdown,
    }


def compute_effective_runoff(
    hydro_cfg: Dict[str, Any],
    rainfall_depth_mm: float,
    cn: Optional[float] = None,
    phi: Optional[float] = None,
    landuse_hsg: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Compute effective runoff P_e (mm) & phi_eff strictly from verified GIS land-use+HSG or explicit manual CN/phi."""
    if not _is_finite_number(rainfall_depth_mm) or float(rainfall_depth_mm) < 0.0:
        raise ValueError(f"rainfall_depth_mm must be finite and >= 0 (got {rainfall_depth_mm!r}).")

    p = float(rainfall_depth_mm)
    mode = str(hydro_cfg["runoff_mode"]).strip().lower()
    lam = float(hydro_cfg.get("scs_lambda_ia", 0.20))

    runoff_source = "explicit_manual_entry"
    lookup_citation: Optional[str] = None

    if mode == "scs_cn":
        if landuse_hsg is not None:
            comp = compute_composite_runoff_from_gis_landuse(
                landuse_hsg,
                hydro_cfg.get("runoff_lookup_table"),
                hydro_cfg.get("runoff_lookup_citation"),
                "scs_cn",
            )
            cn_val: Any = comp["composite_value"]
            runoff_source = comp["source"]
            lookup_citation = comp["lookup_citation"]
        else:
            cn_val = cn
        if not _is_finite_number(cn_val) or not (0.0 < float(cn_val) <= 100.0):
            raise ValueError(
                "Zero-assumption runoff guard: runoff_mode='scs_cn' requires either verifiable GIS "
                "landuse_hsg + cited lookup table OR explicit manual CN in (0, 100] per subcatchment "
                f"(refusing to guess default CN; got {cn_val!r})."
            )
        cn_f = float(cn_val)
        if math.isclose(cn_f, 100.0, abs_tol=1e-9):
            s_mm = 0.0
            ia_mm = 0.0
            pe_mm = p
        else:
            s_mm = 25.4 * (1000.0 / cn_f - 10.0)
            ia_mm = lam * s_mm
            pe_mm = 0.0 if p <= ia_mm else ((p - ia_mm) ** 2) / (p - ia_mm + s_mm)
        phi_eff = (pe_mm / p) if p > 0.0 else 0.0
        return {
            "runoff_mode": "scs_cn",
            "runoff_source": runoff_source,
            "lookup_citation": lookup_citation,
            "cn": round(cn_f, 4),
            "lambda_ia": round(lam, 4),
            "retention_S_mm": round(s_mm, 4),
            "initial_abstraction_Ia_mm": round(ia_mm, 4),
            "rainfall_depth_mm": round(p, 4),
            "effective_runoff_mm": round(pe_mm, 4),
            "phi_eff": round(phi_eff, 6),
        }

    # Mode == "rational_phi"
    if landuse_hsg is not None:
        comp = compute_composite_runoff_from_gis_landuse(
            landuse_hsg,
            hydro_cfg.get("runoff_lookup_table"),
            hydro_cfg.get("runoff_lookup_citation"),
            "rational_phi",
        )
        phi_val: Any = comp["composite_value"]
        runoff_source = comp["source"]
        lookup_citation = comp["lookup_citation"]
    else:
        phi_val = phi
    if not _is_finite_number(phi_val) or not (0.0 < float(phi_val) <= 1.0):
        raise ValueError(
            "Zero-assumption runoff guard: runoff_mode='rational_phi' requires either verifiable GIS "
            "landuse_hsg + cited lookup table OR explicit manual phi in (0, 1] per subcatchment "
            f"(refusing to guess default phi; got {phi_val!r})."
        )
    phi_f = float(phi_val)
    pe_mm = phi_f * p
    derived_cn = (
        derive_scs_cn_from_phi(phi_f, p, lam)
        if (hydro_cfg.get("derive_cn_from_phi", False) and p > 0.0)
        else None
    )
    return {
        "runoff_mode": "rational_phi",
        "runoff_source": runoff_source,
        "lookup_citation": lookup_citation,
        "cn": derived_cn,
        "lambda_ia": round(lam, 4),
        "retention_S_mm": None,
        "initial_abstraction_Ia_mm": None,
        "rainfall_depth_mm": round(p, 4),
        "effective_runoff_mm": round(pe_mm, 4),
        "phi_eff": round(phi_f, 6),
    }


def compute_reach_tc_min(
    upstream_tc_min: float,
    length_m: float,
    velocity_mps: float,
    wave_celerity_factor: float = 1.0,
) -> float:
    """Compute cumulative time of concentration t_c = t_c,up + L / (60 * c_w * v) [minutes]."""
    if not _is_finite_number(velocity_mps) or float(velocity_mps) <= 0.0:
        raise ValueError(f"Conduit flow velocity must be > 0 to compute travel time (got {velocity_mps}).")
    if not _is_finite_number(wave_celerity_factor) or float(wave_celerity_factor) <= 0.0:
        raise ValueError(
            f"wave_celerity_factor must be finite and > 0 (got {wave_celerity_factor!r})."
        )
    return float(upstream_tc_min) + float(length_m) / (
        60.0 * float(wave_celerity_factor) * float(velocity_mps)
    )


def fit_idf_ev1_ln2(
    annual_maxima_by_duration_hr: Dict[float, List[float]],
    return_period_yr: float = 10.0,
) -> Dict[str, Any]:
    """Fit EV1 (Gumbel) and LN2 (2-param Lognormal) quantiles & power-law DDF h = a * t^n."""
    if not annual_maxima_by_duration_hr:
        raise ValueError("annual_maxima_by_duration_hr must be non-empty.")
    t_yr = float(return_period_yr)
    if t_yr <= 1.0:
        raise ValueError(f"return_period_yr must be > 1 (got {t_yr}).")

    # Standard normal inverse CDF via Beasley-Springer-Moro / math.erfinv approximation (pure stdlib)
    def _norm_ppf(p: float) -> float:
        # Rational approximation (Abramowitz & Stegun 26.2.23) accurate to ~4.5e-4
        if p <= 0.0 or p >= 1.0:
            raise ValueError(f"Probability must be in (0, 1), got {p}.")
        sign = -1.0 if p < 0.5 else 1.0
        q = p if p < 0.5 else 1.0 - p
        t = math.sqrt(-2.0 * math.log(q))
        c0, c1, c2 = 2.515517, 0.802853, 0.010328
        d1, d2, d3 = 1.432788, 0.189269, 0.001308
        z = t - (c0 + c1 * t + c2 * t * t) / (1.0 + d1 * t + d2 * t * t + d3 * t * t * t)
        return sign * z

    p_exc = 1.0 - 1.0 / t_yr
    y_gumbel = -math.log(-math.log(p_exc))
    z_ln2 = _norm_ppf(p_exc)
    euler_gamma = 0.5772156649

    durs = sorted(float(d) for d in annual_maxima_by_duration_hr.keys() if float(d) > 0.0)
    ev1_q: List[float] = []
    ln2_q: List[float] = []
    per_duration: List[Dict[str, Any]] = []

    for d_hr in durs:
        vals = [float(x) for x in annual_maxima_by_duration_hr[d_hr] if float(x) > 0.0]
        n_s = len(vals)
        if n_s < 2:
            raise ValueError(f"Duration {d_hr} hr requires at least 2 positive observations.")
        mean_x = sum(vals) / n_s
        var_x = sum((x - mean_x) ** 2 for x in vals) / (n_s - 1)
        std_x = math.sqrt(var_x)

        # EV1 (Gumbel) method of moments
        alpha_g = (math.sqrt(6.0) / math.pi) * std_x
        u_g = mean_x - euler_gamma * alpha_g
        h_ev1 = u_g + alpha_g * y_gumbel

        # LN2 (Lognormal) method of moments on ln(x)
        logs = [math.log(x) for x in vals]
        mu_ln = sum(logs) / n_s
        var_ln = sum((lx - mu_ln) ** 2 for lx in logs) / (n_s - 1)
        sig_ln = math.sqrt(var_ln)
        h_ln2 = math.exp(mu_ln + z_ln2 * sig_ln)

        ev1_q.append(h_ev1)
        ln2_q.append(h_ln2)
        per_duration.append({
            "duration_hr": d_hr,
            "n_years": n_s,
            "ev1_depth_mm": round(h_ev1, 3),
            "ln2_depth_mm": round(h_ln2, 3),
        })

    def _fit_power_law(xs: List[float], ys: List[float]) -> Dict[str, float]:
        lx = [math.log(x) for x in xs]
        ly = [math.log(y) for y in ys]
        mx = sum(lx) / len(lx)
        my = sum(ly) / len(ly)
        denom = sum((a - mx) ** 2 for a in lx)
        n_exp = sum((a - mx) * (b - my) for a, b in zip(lx, ly)) / denom if denom > 0 else 0.0
        ln_a = my - n_exp * mx
        a_coef = math.exp(ln_a)
        ss_tot = sum((b - my) ** 2 for b in ly)
        ss_res = sum((b - (ln_a + n_exp * a)) ** 2 for a, b in zip(lx, ly))
        r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 1.0
        return {"a_mm_hr_pow": round(a_coef, 4), "n_exponent": round(n_exp, 5), "r2_log_log": round(r2, 5)}

    fit_ev1 = _fit_power_law(durs, ev1_q)
    fit_ln2 = _fit_power_law(durs, ln2_q)
    preferred = "LN2" if fit_ln2["r2_log_log"] >= fit_ev1["r2_log_log"] else "EV1"
    return {
        "return_period_yr": t_yr,
        "ev1_gumbel": fit_ev1,
        "ln2_lognormal": fit_ln2,
        "preferred_distribution": preferred,
        "quantiles": per_duration,
    }


def generate_design_hyetograph(
    hydro_cfg: Dict[str, Any],
    *,
    duration_min: float = 20.0,
    dt_min: float = 2.0,
    shape: str = "triangular",
    peak_ratio_r: float = 0.50,
    total_depth_override_mm: Optional[float] = None,
) -> List[Dict[str, float]]:
    """Generate cumulative & incremental design storm hyetograph ('triangular' or 'chicago')."""
    dur = float(duration_min)
    dt = float(dt_min)
    if dur <= 0.0 or dt <= 0.0:
        raise ValueError("duration_min and dt_min must be > 0.")
    r_pk = min(max(float(peak_ratio_r), 0.1), 0.9)
    n_steps = max(1, int(round(dur / dt)))
    dt_eff = dur / n_steps
    mode = str(shape or "triangular").strip().lower()

    if total_depth_override_mm is not None and float(total_depth_override_mm) > 0.0:
        p_tot_mm = float(total_depth_override_mm)
    else:
        idf_tot = compute_rainfall_intensity_mm_hr(hydro_cfg, dur)
        p_tot_mm = float(idf_tot["rainfall_depth_mm"])

    rows: List[Dict[str, float]] = []
    if mode == "triangular":
        t_pk = r_pk * dur
        cum_mm = 0.0
        rows.append({
            "time_min": 0.0,
            "incremental_mm": 0.0,
            "cumulative_mm": 0.0,
            "intensity_mm_hr": 0.0,
        })
        for k in range(1, n_steps + 1):
            t_cur = k * dt_eff
            # Exact dimensionless cumulative integral of triangular hyetograph with peak at t_pk
            if t_cur <= t_pk:
                f_cum = (t_cur * t_cur) / (dur * t_pk)
            else:
                rem = dur - t_cur
                f_cum = 1.0 - (rem * rem) / (dur * (dur - t_pk))
            new_cum = round(p_tot_mm * f_cum, 3)
            inc = max(0.0, round(new_cum - cum_mm, 3))
            inten = round(inc / (dt_eff / 60.0), 3)
            cum_mm = new_cum
            rows.append({
                "time_min": round(t_cur, 2),
                "incremental_mm": inc,
                "cumulative_mm": round(cum_mm, 3),
                "intensity_mm_hr": inten,
            })
        return rows

    if mode == "chicago":
        # Alternating-block / Chicago discrete hyetograph preserving IDF depths at every k * dt
        inc_blocks: List[float] = []
        prev_d = 0.0
        for k in range(1, n_steps + 1):
            d_cur = float(compute_rainfall_intensity_mm_hr(hydro_cfg, k * dt_eff)["rainfall_depth_mm"])
            inc_blocks.append(max(0.0, d_cur - prev_d))
            prev_d = d_cur
        # Scale blocks to total_depth_override_mm if requested
        if total_depth_override_mm is not None and prev_d > 0.0:
            scale = p_tot_mm / prev_d
            inc_blocks = [b * scale for b in inc_blocks]
        # Place blocks alternating around peak index int(round(r_pk * (n_steps - 1)))
        arranged = [0.0] * n_steps
        pk_idx = min(max(int(round(r_pk * (n_steps - 1))), 0), n_steps - 1)
        arranged[pk_idx] = inc_blocks[0]
        left, right = pk_idx - 1, pk_idx + 1
        toggle_right = True
        for blk in inc_blocks[1:]:
            if toggle_right and right < n_steps:
                arranged[right] = blk
                right += 1
            elif left >= 0:
                arranged[left] = blk
                left -= 1
            elif right < n_steps:
                arranged[right] = blk
                right += 1
            toggle_right = not toggle_right

        cum_mm = 0.0
        rows.append({
            "time_min": 0.0,
            "incremental_mm": 0.0,
            "cumulative_mm": 0.0,
            "intensity_mm_hr": 0.0,
        })
        for k, inc in enumerate(arranged, start=1):
            cum_mm += inc
            rows.append({
                "time_min": round(k * dt_eff, 2),
                "incremental_mm": round(inc, 3),
                "cumulative_mm": round(cum_mm, 3),
                "intensity_mm_hr": round(inc / (dt_eff / 60.0), 3),
            })
        return rows

    raise ValueError(f"Unsupported hyetograph shape '{shape}'. Use 'triangular' or 'chicago'.")
