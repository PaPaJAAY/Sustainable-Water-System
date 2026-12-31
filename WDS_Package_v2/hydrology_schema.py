"""Standalone acyclic IDF / Bonaccorso (2020) / Morbidelli (2017) / GEV schema validation."""
from __future__ import annotations

import math
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Tuple


VALID_IDF_MODES = {"power_law", "direct_idf", "gev_simple_scaling"}
VALID_IDF_INTERP = {"log_log", "linear"}
VALID_OUT_OF_RANGE_POLICIES = {"error", "clamp"}
VALID_SAF_PRESETS = {"none", "wos_60min_fixed", "sias_10min_moving", "custom"}

BONACCORSO_VALID_DURATION_MIN_RANGE: Tuple[float, float] = (20.0, 60.0)
BONACCORSO_VALID_P60_MED_MM_RANGE: Tuple[float, float] = (20.0, 45.0)

# Strictly opt-in Sicilian homogeneous scaling sub-regions (Bonaccorso, Brigandi & Aronica 2020, Figs. 4-5).
# Never applied silently; caller must explicitly pass regional_preset in subhourly_scaling.
BONACCORSO_2020_SICILY_SUBREGIONS = MappingProxyType({
    "sicily_ne_se": MappingProxyType({
        "label": "North-Eastern & South-Eastern Sicily (n >= 0.50; Messina, Peloritani, Mt. Etna N/E, Syracuse-Augusta)",
        "beta_1": 0.29,
        "beta_2": 0.177,
        "r_corr": 0.968,
        "n_bounds": (0.50, 1.00),
        "n_upper_inclusive": True,
        "p60_med_valid_mm": BONACCORSO_VALID_P60_MED_MM_RANGE,
        "citation": "Bonaccorso, Brigandi & Aronica (2020), Water Resour. Manag., Figs. 4-5",
    }),
    "sicily_ce_w": MappingProxyType({
        "label": "Central-Eastern & Western Sicily (0.40 <= n < 0.50; Trapani, Enna, Catania plain, inland Hyblean)",
        "beta_1": 0.34,
        "beta_2": 0.079,
        "r_corr": 0.910,
        "n_bounds": (0.40, 0.50),
        "n_upper_inclusive": False,
        "p60_med_valid_mm": BONACCORSO_VALID_P60_MED_MM_RANGE,
        "citation": "Bonaccorso, Brigandi & Aronica (2020), Water Resour. Manag., Figs. 4-5",
    }),
    "sicily_cw": MappingProxyType({
        "label": "Central-Western Sicily (0.30 <= n < 0.40; Palermo, Altofonte, Agrigento, Licata, Gela)",
        "beta_1": 0.31,
        "beta_2": 0.037,
        "r_corr": 0.905,
        "n_bounds": (0.30, 0.40),
        "n_upper_inclusive": False,
        "p60_med_valid_mm": BONACCORSO_VALID_P60_MED_MM_RANGE,
        "citation": "Bonaccorso, Brigandi & Aronica (2020), Water Resour. Manag., Figs. 4-5",
    }),
})

# Morbidelli et al. (2017) Sampling Adjustment Factors (reproduced in Bonaccorso et al. 2020 Table 2): (t_a_min, d_min) -> SAF
MORBIDELLI_2017_SAF_TABLE = MappingProxyType({
    (10, 20): 1.045,
    (10, 30): 1.027,
    (10, 40): 1.016,
    (10, 50): 1.012,
    (10, 60): 1.010,
    (10, 180): 1.003,
    (10, 360): 1.002,
    (10, 720): 1.001,
    (10, 1440): 1.000,
    (60, 60): 1.114,
})

MORBIDELLI_2017_SAF_1H_PRESETS = MappingProxyType({
    "none": 1.0,
    "wos_60min_fixed": 1.114,
    "sias_10min_moving": 1.010,
})


def _is_finite_number(val: Any) -> bool:
    """Return True if *val* is a non-boolean finite real number."""
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def _make_advisory(
    code: str,
    severity: str,
    metric: str,
    observed: Any,
    valid_range: str,
    message: str,
) -> Dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "metric": metric,
        "observed": observed,
        "valid_range": valid_range,
        "message": message,
    }


def resolve_sampling_adjustment(saf_cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolve optional Morbidelli et al. (2017) Sampling Adjustment Factor configuration (defaults to 1.0)."""
    if saf_cfg is None:
        return {"preset": "none", "factor": 1.0, "apply_saf_to_p60_med": False}
    if not isinstance(saf_cfg, dict):
        raise ValueError("sampling_adjustment must be a mapping when provided.")
    if not saf_cfg:
        return {"preset": "none", "factor": 1.0, "apply_saf_to_p60_med": False}

    raw_preset = saf_cfg.get("preset")
    raw_factor = saf_cfg.get("factor")
    if raw_preset is None or str(raw_preset).strip() == "":
        preset = "custom" if raw_factor is not None else "none"
    else:
        preset = str(raw_preset).strip().lower()

    if preset not in VALID_SAF_PRESETS:
        raise ValueError(
            f"sampling_adjustment.preset must be one of {sorted(VALID_SAF_PRESETS)} (got {raw_preset!r})."
        )

    if preset in MORBIDELLI_2017_SAF_1H_PRESETS:
        factor = float(MORBIDELLI_2017_SAF_1H_PRESETS[preset])
        if raw_factor is not None:
            if not _is_finite_number(raw_factor) or float(raw_factor) <= 0.0:
                raise ValueError("sampling_adjustment.factor must be finite and > 0.")
            if abs(float(raw_factor) - factor) > 1e-6:
                raise ValueError(
                    f"Conflicting sampling_adjustment: preset '{preset}' defines factor={factor}, "
                    f"got factor={raw_factor}."
                )
    else:
        if not _is_finite_number(raw_factor) or float(raw_factor) <= 0.0:
            raise ValueError("sampling_adjustment.factor must be finite and > 0 for preset='custom'.")
        factor = float(raw_factor)

    raw_apply_p60 = saf_cfg.get("apply_saf_to_p60_med")
    if raw_apply_p60 is None:
        apply_saf_to_p60 = abs(factor - 1.0) > 1e-9
    elif isinstance(raw_apply_p60, bool):
        apply_saf_to_p60 = raw_apply_p60
    else:
        raise ValueError("sampling_adjustment.apply_saf_to_p60_med must be a boolean when provided.")

    return {
        "preset": preset,
        "factor": factor,
        "apply_saf_to_p60_med": apply_saf_to_p60,
    }


def resolve_subhourly_scaling_params(
    sub_cfg: Dict[str, Any],
    saf_factor: float = 1.0,
    apply_saf_to_p60_med: bool = False,
) -> Dict[str, Any]:
    """Validate and resolve Bonaccorso et al. (2020) sub-hourly scaling exponent beta = beta_1 * P60_med^beta_2."""
    if not isinstance(sub_cfg, dict):
        raise ValueError("subhourly_scaling must be a mapping.")
    if not _is_finite_number(saf_factor) or float(saf_factor) <= 0.0:
        raise ValueError(f"saf_factor must be finite and > 0 (got {saf_factor!r}).")

    raw_preset = sub_cfg.get("regional_preset")
    preset_norm = str(raw_preset).strip().lower() if raw_preset is not None else ""
    if preset_norm in {"", "none", "null", "custom"}:
        regional_preset: Optional[str] = None
    elif preset_norm in BONACCORSO_2020_SICILY_SUBREGIONS:
        regional_preset = preset_norm
    else:
        raise ValueError(
            f"Unknown subhourly_scaling.regional_preset {raw_preset!r}; expected one of "
            f"{sorted(BONACCORSO_2020_SICILY_SUBREGIONS)} or None/'custom'."
        )

    if regional_preset is not None:
        meta = BONACCORSO_2020_SICILY_SUBREGIONS[regional_preset]
        beta_1 = float(meta["beta_1"])
        beta_2 = float(meta["beta_2"])
        if sub_cfg.get("beta_1") is not None:
            if not _is_finite_number(sub_cfg.get("beta_1")):
                raise ValueError("subhourly_scaling.beta_1 must be finite.")
            if abs(float(sub_cfg["beta_1"]) - beta_1) > 1e-6:
                raise ValueError(
                    f"Conflicting subhourly_scaling.beta_1={sub_cfg['beta_1']} for regional_preset='{regional_preset}' "
                    f"(expected {beta_1})."
                )
        if sub_cfg.get("beta_2") is not None:
            if not _is_finite_number(sub_cfg.get("beta_2")):
                raise ValueError("subhourly_scaling.beta_2 must be finite.")
            if abs(float(sub_cfg["beta_2"]) - beta_2) > 1e-6:
                raise ValueError(
                    f"Conflicting subhourly_scaling.beta_2={sub_cfg['beta_2']} for regional_preset='{regional_preset}' "
                    f"(expected {beta_2})."
                )
    else:
        if not _is_finite_number(sub_cfg.get("beta_1")) or float(sub_cfg["beta_1"]) <= 0.0:
            raise ValueError("subhourly_scaling.beta_1 must be finite and > 0.")
        if not _is_finite_number(sub_cfg.get("beta_2")):
            raise ValueError("subhourly_scaling.beta_2 must be finite.")
        beta_1 = float(sub_cfg["beta_1"])
        beta_2 = float(sub_cfg["beta_2"])

    raw_p60 = sub_cfg.get("p60_med_mm")
    raw_mu = sub_cfg.get("mu_1h_mm")
    if raw_p60 is not None and raw_mu is not None:
        if not _is_finite_number(raw_p60) or float(raw_p60) <= 0.0:
            raise ValueError("subhourly_scaling.p60_med_mm must be finite and > 0.")
        if not _is_finite_number(raw_mu) or float(raw_mu) <= 0.0:
            raise ValueError("subhourly_scaling.mu_1h_mm must be finite and > 0.")
        if abs(float(raw_p60) - float(raw_mu)) > 1e-6:
            raise ValueError(
                f"Conflicting subhourly_scaling proxy values: p60_med_mm={raw_p60} vs. mu_1h_mm={raw_mu}."
            )
        p60_med_raw = float(raw_p60)
        p60_med_source = "p60_med_mm"
    elif raw_p60 is not None:
        if not _is_finite_number(raw_p60) or float(raw_p60) <= 0.0:
            raise ValueError("subhourly_scaling.p60_med_mm must be finite and > 0.")
        p60_med_raw = float(raw_p60)
        p60_med_source = "p60_med_mm"
    elif raw_mu is not None:
        if not _is_finite_number(raw_mu) or float(raw_mu) <= 0.0:
            raise ValueError("subhourly_scaling.mu_1h_mm must be finite and > 0.")
        p60_med_raw = float(raw_mu)
        p60_med_source = "legacy_mu_1h_mm"
    else:
        raise ValueError(
            "subhourly_scaling requires finite > 0 'p60_med_mm' (or backwards-compatible 'mu_1h_mm')."
        )

    saf_f = float(saf_factor)
    p60_med_adj = (p60_med_raw * saf_f) if (apply_saf_to_p60_med and abs(saf_f - 1.0) > 1e-9) else p60_med_raw
    beta = beta_1 * (p60_med_adj ** beta_2)
    if not math.isfinite(beta) or not (0.0 < beta <= 1.0):
        raise ValueError(
            f"Computed sub-hourly scaling exponent beta={beta:.6f} must be finite and in (0, 1] "
            "(beta > 1 is physically invalid because intensity must not decrease at shorter durations)."
        )

    advisories: List[Dict[str, Any]] = []
    if p60_med_source == "legacy_mu_1h_mm":
        advisories.append(
            _make_advisory(
                code="LEGACY_MU_1H_ALIAS_USED",
                severity="info",
                metric="p60_med_mm",
                observed=round(p60_med_raw, 4),
                valid_range="median P60_med [mm]",
                message=(
                    "Using legacy 'mu_1h_mm' alias for sub-hourly scaling; Bonaccorso et al. (2020) "
                    "calibrated regressions on the 1-h median AMR depth 'p60_med_mm', not the mean."
                ),
            )
        )

    p60_lo, p60_hi = BONACCORSO_VALID_P60_MED_MM_RANGE
    if p60_med_adj < p60_lo or p60_med_adj > p60_hi:
        advisories.append(
            _make_advisory(
                code="P60_MED_OUTSIDE_CALIBRATION_RANGE",
                severity="warning",
                metric="p60_med_mm",
                observed=round(p60_med_adj, 4),
                valid_range=f"[{p60_lo:.1f}, {p60_hi:.1f}] mm",
                message=(
                    f"1-h median AMR depth P60_med={p60_med_adj:.2f} mm lies outside Bonaccorso et al. (2020) "
                    f"Fig. 5 calibration domain [{p60_lo:.0f}, {p60_hi:.0f}] mm."
                ),
            )
        )

    if regional_preset is not None:
        meta = BONACCORSO_2020_SICILY_SUBREGIONS[regional_preset]
        lo_n, hi_n = meta["n_bounds"]
        in_band = (lo_n <= beta <= hi_n) if meta["n_upper_inclusive"] else (lo_n <= beta < hi_n)
        if not in_band:
            bracket = "]" if meta["n_upper_inclusive"] else ")"
            advisories.append(
                _make_advisory(
                    code="BONACCORSO_BETA_OUTSIDE_REGION_BAND",
                    severity="warning",
                    metric="subhourly_beta",
                    observed=round(beta, 6),
                    valid_range=f"[{lo_n:.2f}, {hi_n:.2f}{bracket}",
                    message=(
                        f"Computed beta={beta:.4f} for regional_preset='{regional_preset}' falls outside "
                        f"the nominal sub-region band [{lo_n:.2f}, {hi_n:.2f}{bracket}."
                    ),
                )
            )

    return {
        "regional_preset": regional_preset,
        "beta_1": beta_1,
        "beta_2": beta_2,
        "p60_med_raw_mm": p60_med_raw,
        "p60_med_adjusted_mm": p60_med_adj,
        "p60_med_source": p60_med_source,
        "beta": beta,
        "advisories": advisories,
    }


def compute_gev_1h_quantile_mm(
    mu_1h_mm: float,
    sigma_1h_mm: float,
    xi_1h: float,
    return_period_yr: float,
) -> float:
    """
    Compute T-year 1-hour rainfall depth h(1h, T) [mm] from GEV parameters using
    Bonaccorso, Brigandi & Aronica (2020) Eq. (8) (Hosking & Wallis 1993 sign convention:
    xi > 0 heavy-tailed Frechet, xi = 0 Gumbel limit, xi < 0 bounded Weibull).
    """
    if not _is_finite_number(mu_1h_mm) or float(mu_1h_mm) <= 0.0:
        raise ValueError(f"gev_simple_scaling.mu_1h_mm must be finite and > 0 (got {mu_1h_mm!r}).")
    if not _is_finite_number(sigma_1h_mm) or float(sigma_1h_mm) <= 0.0:
        raise ValueError(f"gev_simple_scaling.sigma_1h_mm must be finite and > 0 (got {sigma_1h_mm!r}).")
    if not _is_finite_number(xi_1h):
        raise ValueError(f"gev_simple_scaling.xi_1h must be finite (got {xi_1h!r}).")
    if not _is_finite_number(return_period_yr) or float(return_period_yr) <= 1.0:
        raise ValueError(f"gev_simple_scaling.return_period_yr must be finite and > 1 (got {return_period_yr!r}).")

    mu = float(mu_1h_mm)
    sigma = float(sigma_1h_mm)
    xi = float(xi_1h)
    ret_t = float(return_period_yr)

    y_t = -math.log(1.0 - 1.0 / ret_t)
    if abs(xi) <= 1e-8:
        h_1h = mu - sigma * math.log(y_t)
    else:
        h_1h = mu - (sigma / xi) * (1.0 - (y_t ** (-xi)))

    if not math.isfinite(h_1h) or h_1h <= 0.0:
        raise ValueError(
            f"Computed GEV 1-h quantile h(1h, T={ret_t})={h_1h:.4f} mm must be finite and > 0."
        )
    return h_1h


def _resolve_gev_scaling_exponent(
    gev_cfg: Dict[str, Any],
    saf_factor: float,
    apply_saf_to_p60_med: bool,
) -> Dict[str, Any]:
    """Resolve either regionalized subhourly_scaling or direct gauged scaling_exponent_n for gev_simple_scaling."""
    sub = gev_cfg.get("subhourly_scaling")
    sub_enabled = isinstance(sub, dict) and bool(sub.get("enabled", False))
    raw_direct_n = gev_cfg.get("scaling_exponent_n")

    sub_res: Optional[Dict[str, Any]] = None
    if sub_enabled:
        sub_res = resolve_subhourly_scaling_params(
            sub,
            saf_factor=saf_factor,
            apply_saf_to_p60_med=apply_saf_to_p60_med,
        )

    direct_n: Optional[float] = None
    if raw_direct_n is not None:
        if not _is_finite_number(raw_direct_n) or not (0.0 < float(raw_direct_n) <= 1.0):
            raise ValueError("gev_simple_scaling.scaling_exponent_n must be finite and in (0, 1].")
        direct_n = float(raw_direct_n)

    if sub_res is not None and direct_n is not None:
        if abs(sub_res["beta"] - direct_n) > 1e-6:
            raise ValueError(
                f"Conflicting GEV scaling exponents: subhourly_scaling gives beta={sub_res['beta']:.6f}, "
                f"while scaling_exponent_n={direct_n:.6f}."
            )
        return {
            "beta": sub_res["beta"],
            "source": "subhourly_scaling",
            "sub_res": sub_res,
        }
    if sub_res is not None:
        return {
            "beta": sub_res["beta"],
            "source": "subhourly_scaling",
            "sub_res": sub_res,
        }
    if direct_n is not None:
        return {
            "beta": direct_n,
            "source": "direct_n",
            "sub_res": None,
        }
    raise ValueError(
        "gev_simple_scaling requires either subhourly_scaling (with enabled=True) or explicit scaling_exponent_n in (0, 1]."
    )


def collect_idf_validation_issues(idf_cfg: Mapping[str, Any]) -> List[str]:
    """Collect validation errors for standalone IDF / Bonaccorso / Morbidelli / GEV parameters."""
    if not isinstance(idf_cfg, Mapping):
        return ["Config must contain a mapping for IDF parameters."]

    issues: List[str] = []
    idf_mode = str(idf_cfg.get("idf_mode") or "").strip().lower()
    if idf_mode not in VALID_IDF_MODES:
        issues.append(f"hydrology.idf_mode must be one of {sorted(VALID_IDF_MODES)} (got {idf_mode!r}).")
    elif idf_mode == "power_law":
        pl = idf_cfg.get("power_law") or {}
        if not _is_finite_number(pl.get("a_mm_hr_pow")) or float(pl["a_mm_hr_pow"]) <= 0.0:
            issues.append("hydrology.power_law.a_mm_hr_pow must be finite and > 0.")
        if not _is_finite_number(pl.get("n_exponent")) or not (0.0 < float(pl["n_exponent"]) <= 1.0):
            issues.append("hydrology.power_law.n_exponent must be finite and in (0, 1].")
        saf_cfg = pl.get("sampling_adjustment") if pl.get("sampling_adjustment") is not None else idf_cfg.get("sampling_adjustment")
        saf_res = {"factor": 1.0, "apply_saf_to_p60_med": False}
        if saf_cfg is not None:
            try:
                saf_res = resolve_sampling_adjustment(saf_cfg)
            except ValueError as exc:
                issues.append(str(exc))
        sub = pl.get("subhourly_scaling")
        if isinstance(sub, dict) and sub.get("enabled", False):
            try:
                resolve_subhourly_scaling_params(
                    sub,
                    saf_factor=saf_res["factor"],
                    apply_saf_to_p60_med=saf_res["apply_saf_to_p60_med"],
                )
            except ValueError as exc:
                issues.append(str(exc))
    elif idf_mode == "gev_simple_scaling":
        gev = idf_cfg.get("gev_simple_scaling") or {}
        if not isinstance(gev, dict) or not gev:
            issues.append("hydrology.gev_simple_scaling mapping is required when idf_mode='gev_simple_scaling'.")
        else:
            try:
                compute_gev_1h_quantile_mm(
                    gev.get("mu_1h_mm"),
                    gev.get("sigma_1h_mm"),
                    gev.get("xi_1h"),
                    gev.get("return_period_yr"),
                )
            except ValueError as exc:
                issues.append(str(exc))

            saf_cfg = gev.get("sampling_adjustment") if gev.get("sampling_adjustment") is not None else idf_cfg.get("sampling_adjustment")
            saf_res = {"factor": 1.0, "apply_saf_to_p60_med": False}
            if saf_cfg is not None:
                try:
                    saf_res = resolve_sampling_adjustment(saf_cfg)
                except ValueError as exc:
                    issues.append(str(exc))

            n_long = gev.get("n_long_duration_exponent")
            if n_long is not None:
                if not _is_finite_number(n_long) or not (0.0 < float(n_long) <= 1.0):
                    issues.append("gev_simple_scaling.n_long_duration_exponent must be finite and in (0, 1].")

            try:
                _resolve_gev_scaling_exponent(
                    gev,
                    saf_factor=saf_res["factor"],
                    apply_saf_to_p60_med=saf_res["apply_saf_to_p60_med"],
                )
            except ValueError as exc:
                issues.append(str(exc))
    elif idf_mode == "direct_idf":
        tbl = idf_cfg.get("direct_idf_table")
        if not isinstance(tbl, list) or len(tbl) < 2:
            issues.append("hydrology.direct_idf_table must contain at least 2 (duration_min, intensity_mm_hr) entries.")
        else:
            prev_d = 0.0
            for idx, row in enumerate(tbl):
                if not isinstance(row, dict):
                    issues.append(f"direct_idf_table[{idx}] must be a mapping.")
                    continue
                d_val, i_val = row.get("duration_min"), row.get("intensity_mm_hr")
                if not _is_finite_number(d_val) or float(d_val) <= 0.0:
                    issues.append(f"direct_idf_table[{idx}].duration_min must be > 0.")
                elif float(d_val) <= prev_d:
                    issues.append("direct_idf_table durations must be strictly increasing.")
                else:
                    prev_d = float(d_val)
                if not _is_finite_number(i_val) or float(i_val) <= 0.0:
                    issues.append(f"direct_idf_table[{idx}].intensity_mm_hr must be > 0.")
        interp = str(idf_cfg.get("idf_interpolation") or "log_log").strip().lower()
        if interp not in VALID_IDF_INTERP:
            issues.append(f"hydrology.idf_interpolation must be one of {sorted(VALID_IDF_INTERP)}.")
        oor = str(idf_cfg.get("idf_out_of_range_policy") or "error").strip().lower()
        if oor not in VALID_OUT_OF_RANGE_POLICIES:
            issues.append(f"hydrology.idf_out_of_range_policy must be one of {sorted(VALID_OUT_OF_RANGE_POLICIES)}.")

    if "wave_celerity_factor" in idf_cfg:
        c_wave = idf_cfg.get("wave_celerity_factor")
        if not _is_finite_number(c_wave) or float(c_wave) <= 0.0:
            issues.append(f"hydrology.wave_celerity_factor must be finite and > 0 (got {c_wave!r}).")

    return issues


def validate_idf_parameters(idf_cfg: Mapping[str, Any]) -> None:
    """Validate standalone IDF / Bonaccorso / Morbidelli / GEV parameters without requiring runoff keys."""
    issues = collect_idf_validation_issues(idf_cfg)
    if issues:
        raise ValueError("INVALID IDF CONFIGURATION:\n  - " + "\n  - ".join(issues))


__all__ = [
    "BONACCORSO_2020_SICILY_SUBREGIONS",
    "BONACCORSO_VALID_DURATION_MIN_RANGE",
    "BONACCORSO_VALID_P60_MED_MM_RANGE",
    "MORBIDELLI_2017_SAF_1H_PRESETS",
    "MORBIDELLI_2017_SAF_TABLE",
    "VALID_IDF_INTERP",
    "VALID_IDF_MODES",
    "VALID_OUT_OF_RANGE_POLICIES",
    "VALID_SAF_PRESETS",
    "_is_finite_number",
    "_make_advisory",
    "_resolve_gev_scaling_exponent",
    "collect_idf_validation_issues",
    "compute_gev_1h_quantile_mm",
    "resolve_sampling_adjustment",
    "resolve_subhourly_scaling_params",
    "validate_idf_parameters",
]
