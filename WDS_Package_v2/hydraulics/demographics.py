"""Resident & floating population demand mass balance and spatial demand allocation."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from spatial._common import _is_finite_number, _utc_now_iso
from spatial.crs import project_wgs84_to_epsg
from spatial.dem import _sample_local_geotiff
from spatial.gis_io import _point_in_geojson_geom
from .validation import VALID_FLOATING_ALLOCATION_MODES


# PRGA Sicilia 2010 Relazione Generale (Ch. 12, Tab. 12.3.1, 12.3.3, 12.4.1 & DPCM 04/03/1996 20% losses)
PRGA_SICILIA_DOTAZIONE_CLASSES: Dict[int, Dict[str, Any]] = {
    1: {
        "class_id": 1,
        "label": "Class 1 (< 5,000 inh.)",
        "pop_min": 0,
        "pop_max": 4999,
        "domestic_net_lpd": 170.0,
        "non_domestic_net_lpd": 28.0,
        "non_domestic_share_pct": 14.0,
        "dpcm1996_losses_pct": 20.0,
        "dpcm1996_losses_lpd": 50.0,
        "gross_dotazione_lpd": 250.0,
        "c_m": 1.30,
        "c_g": 1.15,
        "alpha_g_ref": 1.50,
    },
    2: {
        "class_id": 2,
        "label": "Class 2 (5,000–10,000 inh. — Altofonte)",
        "pop_min": 5000,
        "pop_max": 10000,
        "domestic_net_lpd": 170.0,
        "non_domestic_net_lpd": 35.0,
        "non_domestic_share_pct": 17.0,
        "dpcm1996_losses_pct": 20.0,
        "dpcm1996_losses_lpd": 51.0,
        "gross_dotazione_lpd": 260.0,
        "c_m": 1.25,
        "c_g": 1.15,
        "alpha_g_ref": 1.44,
    },
    3: {
        "class_id": 3,
        "label": "Class 3 (10,001–50,000 inh.)",
        "pop_min": 10001,
        "pop_max": 50000,
        "domestic_net_lpd": 170.0,
        "non_domestic_net_lpd": 45.0,
        "non_domestic_share_pct": 21.0,
        "dpcm1996_losses_pct": 20.0,
        "dpcm1996_losses_lpd": 54.0,
        "gross_dotazione_lpd": 270.0,
        "c_m": 1.20,
        "c_g": 1.15,
        "alpha_g_ref": 1.38,
    },
    4: {
        "class_id": 4,
        "label": "Class 4 (50,001–100,000 inh.)",
        "pop_min": 50001,
        "pop_max": 100000,
        "domestic_net_lpd": 170.0,
        "non_domestic_net_lpd": 60.0,
        "non_domestic_share_pct": 26.0,
        "dpcm1996_losses_pct": 20.0,
        "dpcm1996_losses_lpd": 58.0,
        "gross_dotazione_lpd": 290.0,
        "c_m": 1.15,
        "c_g": 1.12,
        "alpha_g_ref": 1.29,
    },
    5: {
        "class_id": 5,
        "label": "Class 5 (> 100,000 inh.)",
        "pop_min": 100001,
        "pop_max": 10_000_000,
        "domestic_net_lpd": 170.0,
        "non_domestic_net_lpd": 73.0,
        "non_domestic_share_pct": 30.0,
        "dpcm1996_losses_pct": 20.0,
        "dpcm1996_losses_lpd": 61.0,
        "gross_dotazione_lpd": 310.0,
        "c_m": 1.12,
        "c_g": 1.10,
        "alpha_g_ref": 1.23,
    },
}


def compute_textbook_peaking_factors(population: float) -> Dict[str, Any]:
    """Compute classical textbook hourly/daily peaking factors (Becciu & Paoletti Cap. 7.4; Butler Table 9.4)."""
    p = max(float(population), 1.0)
    p_k = p / 1000.0
    if p < 5000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[1]
    elif p <= 10000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[2]
    elif p <= 50000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[3]
    elif p <= 100000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[4]
    else:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[5]
    babbitt_pf = 5.0 / (p_k ** 0.2)
    gibbs_gifft_qmax_pf = 5.0 / (p_k ** (1.0 / 6.0))
    gibbs_qmin_pf = 0.2 / (p_k ** (1.0 / 6.0))
    harman_pf = 1.0 + 14.0 / (4.0 + math.sqrt(p_k))
    fair_geyer_pf = (18.0 + math.sqrt(p_k)) / (4.0 + math.sqrt(p_k))
    return {
        "population": round(p, 1),
        "p_thousands": round(p_k, 4),
        "gibbs_gifft_qmax_pf": round(gibbs_gifft_qmax_pf, 4),
        "gibbs_qmin_pf": round(gibbs_qmin_pf, 4),
        "babbitt_pf": round(babbitt_pf, 4),
        "harman_pf": round(harman_pf, 4),
        "fair_geyer_pf": round(fair_geyer_pf, 4),
        "prga_class_id": cls_info["class_id"],
        "prga_class_alpha_g": float(cls_info["alpha_g_ref"]),
        "references": (
            "Becciu & Paoletti 2a ed. Cap. 7.4 p. 250 Eq. (6) [Gibbs]; "
            "Butler et al. Urban Drainage Table 9.4 [Harman, Gifft, Babbitt, Fair-Geyer]; "
            "PRGA Sicilia 2010"
        ),
    }


def compute_prga_sicilia_demand_audit(
    resident_population: float,
    resident_per_capita_lpd: float,
    *,
    stable_non_residents: float = 0.0,
    daily_commuters: float = 0.0,
    floating_population: float = 0.0,
    daily_peak_factor: Optional[float] = None,
    economic_addon_pct: float = 0.0,
) -> Dict[str, Any]:
    """Compute PRGA Sicilia 2010 demand breakdown, R.D. 1775/1933 class & EU WFD monitoring frequency."""
    p_res = max(float(resident_population), 0.0)
    q_res = max(float(resident_per_capita_lpd), 0.0)
    p_stab = max(float(stable_non_residents), 0.0)
    p_comm = max(float(daily_commuters), 0.0)
    p_flt = max(float(floating_population), 0.0)

    if p_res < 5000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[1]
    elif p_res <= 10000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[2]
    elif p_res <= 50000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[3]
    elif p_res <= 100000:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[4]
    else:
        cls_info = PRGA_SICILIA_DOTAZIONE_CLASSES[5]

    econ_addon = min(max(float(economic_addon_pct), 0.0), 10.0)
    dom_net = cls_info["domestic_net_lpd"]
    nondom_net = cls_info["non_domestic_net_lpd"] * (1.0 + econ_addon / 100.0)
    net_total = dom_net + nondom_net
    gross_recommended = net_total / 0.80  # DPCM 04/03/1996 20% network losses
    losses_20pct = gross_recommended - net_total

    q_res_lps = (p_res * q_res) / 86400.0
    q_stab_lps = (p_stab * (5.0 / 7.0) * q_res) / 86400.0
    q_comm_lps = (p_comm * 100.0) / 86400.0
    q_pres_lps = q_res_lps + q_stab_lps + q_comm_lps
    q_flutt_summer_lps = (p_flt * 250.0) / 86400.0
    q_med_annua_lps = q_pres_lps + 0.25 * q_flutt_summer_lps
    annual_vol_m3 = q_med_annua_lps * 31536.0

    alpha_g = (
        float(daily_peak_factor)
        if (_is_finite_number(daily_peak_factor) and float(daily_peak_factor) > 0.0)
        else float(cls_info["alpha_g_ref"])
    )
    q_g_max_day_lps = alpha_g * q_pres_lps + (cls_info["c_g"] * q_flutt_summer_lps)

    # R.D. 11/12/1933 n. 1775 Art. 6 & Art. 21: potable water threshold = 100 L/s
    is_large_deriv = q_g_max_day_lps > 100.0
    rd1775_class = (
        "Grande Derivazione (> 100 L/s, max 70 yr, Royal/Ministerial concession)"
        if is_large_deriv
        else "Piccola Derivazione (<= 100 L/s, max 30 yr)"
    )

    # Direttiva 2000/60/CE (WFD) Annex V §1.3.5 surface-water drinking abstraction monitoring frequency
    total_served = p_res + p_flt
    if total_served < 10000:
        wfd_freq = 4
    elif total_served <= 30000:
        wfd_freq = 8
    else:
        wfd_freq = 12

    return {
        "demographic_class": cls_info["class_id"],
        "demographic_class_label": cls_info["label"],
        "domestic_net_lpd": round(dom_net, 2),
        "non_domestic_net_lpd": round(nondom_net, 2),
        "economic_addon_pct": round(econ_addon, 2),
        "dpcm1996_losses_20pct_lpd": round(losses_20pct, 2),
        "prga_recommended_gross_lpd": round(gross_recommended, 2),
        "configured_gross_lpd": round(q_res, 2),
        "c_m": cls_info["c_m"],
        "c_g": cls_info["c_g"],
        "alpha_g": round(alpha_g, 6),
        "q_res_lps": round(q_res_lps, 4),
        "q_stab_lps": round(q_stab_lps, 4),
        "q_commuter_lps": round(q_comm_lps, 4),
        "q_pres_lps": round(q_pres_lps, 4),
        "q_flutt_summer_lps": round(q_flutt_summer_lps, 4),
        "q_med_annua_lps": round(q_med_annua_lps, 4),
        "annual_volume_m3": round(annual_vol_m3, 1),
        "q_g_max_day_lps": round(q_g_max_day_lps, 4),
        "rd1775_concession_class": rd1775_class,
        "rd1775_is_large_derivation": is_large_deriv,
        "wfd_monitoring_freq_per_yr": wfd_freq,
        "dlgs152_art94_zones_m": {
            "tutela_assoluta_m": 10.0,
            "rispetto_m": 200.0,
            "protezione_m": 1000.0,
        },
    }


def build_sii_governance_audit(
    *,
    has_transmission: bool = False,
    has_distribution: bool = True,
    has_drainage: bool = False,
    ato_name: Optional[str] = None,
    operator_name: Optional[str] = None,
    has_piano_di_ambito: Optional[bool] = None,
    has_convenzione: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build an institutional SII governance checklist grounded in ANEA Note Tecniche n. 2007/01.

    References L. 36/1994 (Legge Galli) and D.Lgs. 152/2006 as analyzed by Danesi & Peruzzi (Dec 2007).
    Explicitly avoids inventing numerical KPI thresholds not present in the source document.
    """
    segments = {
        "captazione_e_adduzione": bool(has_transmission),
        "distribuzione_acqua_potabile": bool(has_distribution),
        "raccolta_e_smaltimento_acque_reflue": bool(has_drainage),
    }
    return {
        "source": "ANEA Note Tecniche sulla regolazione n. 2007/01 (Danesi & Peruzzi, Dicembre 2007)",
        "legal_framework": [
            "Legge 5 gennaio 1994, n. 36 (Legge Galli)",
            "D.Lgs. 3 aprile 2006, n. 152",
        ],
        "sii_segments": segments,
        "covered_segment_count": sum(1 for covered in segments.values() if covered),
        "is_full_integrated_sii": all(segments.values()),
        "legge_galli_objectives": [
            "miglioramento dell'efficienza produttiva",
            "miglioramento della qualità del servizio e della tutela dell'utente",
            "autosufficienza finanziaria del settore",
            "salvaguardia della risorsa",
        ],
        "regulatory_model_traits": [
            "regolazione_per_contratto",
            "price_cap_incentivante",
            "regolazione_locale_aato",
        ],
        "governance_checklist": {
            "ato_name": (ato_name or "").strip() or None,
            "operator_name": (operator_name or "").strip() or None,
            "piano_di_ambito_present": has_piano_di_ambito,
            "convenzione_affidamento_present": has_convenzione,
            "tariff_revision_cycle_years": 3,
        },
        "numerical_kpi_thresholds_defined_in_source": False,
        "notes": (
            "ANEA Note Tecniche 2007/01 defines the institutional and contractual architecture of the "
            "Servizio Idrico Integrato (SII) only; it contains no numerical water-loss, continuity, or "
            "pressure KPI thresholds. Operational service standards are defined locally in each ATO's "
            "Convenzione di affidamento."
        ),
    }


def resolve_demographic_demands(demo: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and resolve Resident (P_res, q_res) + Floating (P_f, q_f) population demands.

    Zero-assumption rules:
      - When explicit 'resident_population' is supplied, 'floating_population' MUST be explicitly
        provided (>= 0; enter 0 if no floating population — never silently guessed).
      - Legacy configs providing only 'population' + 'per_capita_demand_lpd' remain supported with
        P_res = population and P_f = 0.0 (unless 'floating_population' is also present).
      - Whenever P_f > 0, either 'floating_same_unit_demand: true' (sets q_f = q_res) OR an explicit
        finite 'floating_per_capita_lpd' > 0 is mandatory.
    """
    if not isinstance(demo, dict):
        raise ValueError("Config must contain a 'demographics' mapping.")

    issues: List[str] = []
    explicit_res_schema = "resident_population" in demo

    if explicit_res_schema:
        raw_res = demo.get("resident_population")
        if not _is_finite_number(raw_res) or float(raw_res) <= 0.0:
            issues.append(f"demographics.resident_population must be finite and > 0 (got {raw_res!r}).")
        p_res = float(raw_res) if _is_finite_number(raw_res) else 0.0
        raw_float = demo.get("floating_population")
        if raw_float is None:
            issues.append(
                "demographics.floating_population is required when resident_population is configured "
                "(zero-assumption guard: explicitly set 0 for no floating population)."
            )
            p_float = 0.0
        elif not _is_finite_number(raw_float) or float(raw_float) < 0.0:
            issues.append(f"demographics.floating_population must be finite and >= 0 (got {raw_float!r}).")
            p_float = 0.0
        else:
            p_float = float(raw_float)
    else:
        raw_pop = demo.get("population")
        if not _is_finite_number(raw_pop) or float(raw_pop) <= 0.0:
            issues.append(f"demographics.population must be finite and > 0 (got {raw_pop!r}).")
        p_res = float(raw_pop) if _is_finite_number(raw_pop) else 0.0
        if "floating_population" in demo:
            raw_float = demo.get("floating_population")
            if raw_float is None or not _is_finite_number(raw_float) or float(raw_float) < 0.0:
                issues.append(f"demographics.floating_population must be finite and >= 0 (got {raw_float!r}).")
                p_float = 0.0
            else:
                p_float = float(raw_float)
        else:
            p_float = 0.0

    raw_q_res = demo.get("resident_per_capita_lpd") if demo.get("resident_per_capita_lpd") is not None else demo.get("per_capita_demand_lpd")
    if not _is_finite_number(raw_q_res) or float(raw_q_res) <= 0.0:
        issues.append(
            f"demographics.resident_per_capita_lpd (or per_capita_demand_lpd) must be finite and > 0 (got {raw_q_res!r})."
        )
        q_res = 0.0
    else:
        q_res = float(raw_q_res)

    same_unit = bool(demo.get("floating_same_unit_demand", False))
    raw_q_f = demo.get("floating_per_capita_lpd")
    if p_float > 0.0:
        if same_unit:
            q_float = q_res
        elif not _is_finite_number(raw_q_f) or float(raw_q_f) <= 0.0:
            issues.append(
                "demographics.floating_per_capita_lpd must be explicitly provided and > 0 when "
                "floating_population > 0 (unless floating_same_unit_demand is true)."
            )
            q_float = 0.0
        else:
            q_float = float(raw_q_f)
    else:
        q_float = q_res if same_unit else (float(raw_q_f) if _is_finite_number(raw_q_f) and float(raw_q_f) >= 0.0 else 0.0)

    alloc_mode = str(demo.get("floating_allocation_mode") or "uniform_proportional").strip().lower()
    if alloc_mode not in VALID_FLOATING_ALLOCATION_MODES:
        issues.append(
            f"demographics.floating_allocation_mode must be one of {sorted(VALID_FLOATING_ALLOCATION_MODES)} (got {alloc_mode!r})."
        )
    if p_float > 0.0 and alloc_mode == "commercial_tourist_zone":
        z_nodes = demo.get("floating_zone_nodes")
        if not isinstance(z_nodes, list) or not [str(x).strip() for x in z_nodes if str(x).strip()]:
            issues.append(
                "demographics.floating_zone_nodes must be a non-empty list of node IDs when "
                "floating_allocation_mode == 'commercial_tourist_zone' and floating_population > 0."
            )
    if p_float > 0.0 and alloc_mode == "manual_nodal":
        m_weights = demo.get("floating_manual_weights")
        if not isinstance(m_weights, dict) or not m_weights:
            issues.append(
                "demographics.floating_manual_weights must be a non-empty {node_id: weight} mapping when "
                "floating_allocation_mode == 'manual_nodal' and floating_population > 0."
            )
        else:
            w_vals = []
            for nk, nv in m_weights.items():
                if not _is_finite_number(nv) or float(nv) < 0.0:
                    issues.append(f"demographics.floating_manual_weights['{nk}'] must be finite and >= 0 (got {nv!r}).")
                else:
                    w_vals.append(float(nv))
            if sum(w_vals) <= 0.0:
                issues.append("demographics.floating_manual_weights must have positive total weight sum.")

    for k in ("peak_hourly_factor", "min_hourly_factor"):
        v = demo.get(k)
        if not _is_finite_number(v) or float(v) <= 0.0:
            issues.append(f"demographics.{k} must be finite and > 0 (got {v!r}).")
    if _is_finite_number(demo.get("peak_hourly_factor")) and _is_finite_number(demo.get("min_hourly_factor")):
        if float(demo["peak_hourly_factor"]) < float(demo["min_hourly_factor"]):
            issues.append("demographics.peak_hourly_factor must be >= demographics.min_hourly_factor.")

    if issues:
        raise ValueError("INVALID DEMOGRAPHICS CONFIGURATION:\n  - " + "\n  - ".join(issues))

    alpha_h = float(demo["peak_hourly_factor"])
    alpha_min = float(demo["min_hourly_factor"])
    peak_factor_basis = str(demo.get("peak_factor_basis") or "relative_to_q_avg").strip().lower()
    if peak_factor_basis not in {"relative_to_q_avg", "relative_to_q_max_day"}:
        raise ValueError(
            "demographics.peak_factor_basis must be 'relative_to_q_avg' or 'relative_to_q_max_day' "
            f"(got {peak_factor_basis!r})."
        )
    raw_alpha_g = demo.get("daily_peak_factor")
    alpha_g_opt: Optional[float] = None
    if raw_alpha_g is not None and _is_finite_number(raw_alpha_g) and float(raw_alpha_g) > 0.0:
        alpha_g_opt = float(raw_alpha_g)
    if peak_factor_basis == "relative_to_q_max_day" and alpha_g_opt is None:
        raise ValueError(
            "demographics.daily_peak_factor (> 0) is required when peak_factor_basis == 'relative_to_q_max_day' "
            "(Becciu & Paoletti Cap. 7.4: Q_p = C_p * C_g * Q_m)."
        )

    p_tot = p_res + p_float
    q_avg_res = (p_res * q_res) / 86400.0
    q_avg_float = (p_float * q_float) / 86400.0
    q_avg = q_avg_res + q_avg_float
    if peak_factor_basis == "relative_to_q_max_day":
        q_h_max = alpha_h * (float(alpha_g_opt) * q_avg)
    else:
        q_h_max = alpha_h * q_avg
    q_h_min = alpha_min * q_avg

    out: Dict[str, Any] = {
        "resident_population": round(p_res, 2),
        "floating_population": round(p_float, 2),
        "total_population": round(p_tot, 2),
        "resident_per_capita_lpd": round(q_res, 3),
        "floating_per_capita_lpd": round(q_float, 3),
        "floating_same_unit_demand": same_unit,
        "floating_allocation_mode": alloc_mode,
        "peak_factor_basis": peak_factor_basis,
        "q_avg_res_lps": round(q_avg_res, 4),
        "q_avg_float_lps": round(q_avg_float, 4),
        "q_avg_lps": round(q_avg, 4),
        "q_h_max_lps": round(q_h_max, 4),
        "q_h_min_lps": round(q_h_min, 4),
        "alpha_h": alpha_h,
        "alpha_min": alpha_min,
        "effective_blended_lpd": round((q_avg * 86400.0) / p_tot, 3) if p_tot > 0 else 0.0,
    }
    if alpha_g_opt is not None:
        out["daily_peak_factor"] = round(alpha_g_opt, 6)
        out["q_g_max_day_lps"] = round(alpha_g_opt * q_avg, 4)
        out["annual_volume_m3"] = round(q_avg * 31536.0, 1)
        out["prga_audit"] = compute_prga_sicilia_demand_audit(
            resident_population=p_res,
            resident_per_capita_lpd=q_res,
            floating_population=p_float,
            daily_peak_factor=alpha_g_opt,
        )
    return out


def _allocate_resident_and_floating_peak_demands(
    demo_res: Dict[str, Any],
    res_weights: Dict[str, float],
    demo_cfg: Dict[str, Any],
) -> Dict[str, float]:
    """Allocate resident peak demand and floating peak demand across network junctions with exact mass conservation."""
    q_h_max_total = float(demo_res["q_h_max_lps"])
    q_h_max_res = float(demo_res["alpha_h"]) * float(demo_res["q_avg_res_lps"])
    q_h_max_float = float(demo_res["alpha_h"]) * float(demo_res["q_avg_float_lps"])
    alloc_mode = str(demo_res["floating_allocation_mode"])
    jids = list(res_weights.keys())
    if not jids:
        return {}

    w_res_sum = sum(max(float(res_weights[j]), 0.0) for j in jids)
    if w_res_sum <= 0.0:
        raise ValueError("Resident nodal demand weight sum must be > 0.")

    if q_h_max_float <= 0.0 or alloc_mode == "uniform_proportional":
        peak = {j: round(q_h_max_total * (max(float(res_weights[j]), 0.0) / w_res_sum), 4) for j in jids}
    else:
        res_part = {j: q_h_max_res * (max(float(res_weights[j]), 0.0) / w_res_sum) for j in jids}
        if alloc_mode == "commercial_tourist_zone":
            zone_set = {str(x).strip() for x in (demo_cfg.get("floating_zone_nodes") or []) if str(x).strip()}
            matched = [j for j in jids if j in zone_set]
            if not matched:
                raise ValueError(
                    f"floating_zone_nodes {sorted(zone_set)} did not match any network junction IDs ({jids[:8]}...)."
                )
            w_f = {j: (max(float(res_weights[j]), 0.0) if j in matched else 0.0) for j in jids}
            if sum(w_f.values()) <= 0.0:
                w_f = {j: (1.0 if j in matched else 0.0) for j in jids}
        else:  # manual_nodal
            raw_mw = demo_cfg.get("floating_manual_weights") or {}
            w_f = {j: max(float(raw_mw.get(j, 0.0)), 0.0) for j in jids}
            if sum(w_f.values()) <= 0.0:
                raise ValueError("floating_manual_weights did not assign positive weight to any network junction.")
        w_f_sum = sum(w_f.values())
        peak = {j: round(res_part[j] + q_h_max_float * (w_f[j] / w_f_sum), 4) for j in jids}

    residual = round(q_h_max_total - sum(peak.values()), 4)
    if peak and abs(residual) > 0.0:
        max_j = max(peak, key=lambda k: peak[k])
        peak[max_j] = round(peak[max_j] + residual, 4)
    return peak


def allocate_population_with_provenance(
    total_population: float,
    node_coords_utm: Dict[str, Tuple[float, float]],
    target_epsg: str,
    census_polygons_geojson: Optional[Path] = None,
    pop_raster_tif: Optional[Path] = None,
    dataset_citation: Optional[str] = None,
) -> Dict[str, Any]:
    """Allocate user-verified municipal population P across junctions with exact mass conservation (sum P_j == P)."""
    if not _is_finite_number(total_population) or float(total_population) <= 0.0:
        raise ValueError(f"total_population must be finite and > 0 (got {total_population!r}).")
    if not node_coords_utm:
        raise ValueError("node_coords_utm must contain at least one junction.")

    p_tot = float(total_population)
    raw_weights: Dict[str, float] = {nid: 0.0 for nid in node_coords_utm}

    # Highest priority: uploaded official census / municipal GIS polygons
    if census_polygons_geojson is not None:
        geo_path = Path(census_polygons_geojson)
        data = json.loads(geo_path.read_text(encoding="utf-8"))
        feats = data.get("features") or []
        if not feats:
            raise ValueError(f"Census GeoJSON '{geo_path.name}' contains zero polygon features.")

        # Detect whether polygon coordinates are WGS84 lon/lat and project to UTM if needed
        sample_pts: List[Tuple[float, float]] = []
        for ft in feats[:3]:
            g = ft.get("geometry") or {}
            c = g.get("coordinates") or []
            if g.get("type") == "Polygon" and c and c[0]:
                sample_pts.extend((float(pt[0]), float(pt[1])) for pt in c[0][:5])
            elif g.get("type") == "MultiPolygon" and c and c[0] and c[0][0]:
                sample_pts.extend((float(pt[0]), float(pt[1])) for pt in c[0][0][:5])
        is_wgs84 = bool(sample_pts) and all(-180.0 <= a <= 180.0 and -90.0 <= b <= 90.0 for a, b in sample_pts) and (
            max(max(abs(a) for a, _ in sample_pts), max(abs(b) for _, b in sample_pts)) > 1.0
        )

        def _proj_ring(ring: List[List[float]]) -> List[List[float]]:
            if not is_wgs84:
                return ring
            return [list(project_wgs84_to_epsg(float(pt[0]), float(pt[1]), target_epsg)) for pt in ring]

        matched_polygons = 0
        for ft in feats:
            geom = ft.get("geometry") or {}
            props = ft.get("properties") or {}
            pop_val = next(
                (props[k] for k in ("population", "pop", "POP", "POPULATION", "inhabitants", "density") if k in props and _is_finite_number(props[k])),
                None,
            )
            if pop_val is None or float(pop_val) <= 0.0:
                continue
            if geom.get("type") == "Polygon":
                proj_geom = {"type": "Polygon", "coordinates": [_proj_ring(r) for r in geom.get("coordinates", [])]}
            elif geom.get("type") == "MultiPolygon":
                proj_geom = {
                    "type": "MultiPolygon",
                    "coordinates": [[_proj_ring(r) for r in poly] for poly in geom.get("coordinates", [])],
                }
            else:
                continue
            enclosed = [nid for nid, (nx, ny) in node_coords_utm.items() if _point_in_geojson_geom(nx, ny, proj_geom)]
            if enclosed:
                matched_polygons += 1
                share = float(pop_val) / len(enclosed)
                for nid in enclosed:
                    raw_weights[nid] += share

        if sum(raw_weights.values()) <= 0.0:
            raise ValueError(
                f"Census GeoJSON '{geo_path.name}' yielded zero positive population weights for network junctions "
                "(verify CRS alignment and 'population' attribute)."
            )
        source_tag = "Verified_Census"
        citation = (dataset_citation or "").strip() or f"Official municipal/census polygons ({geo_path.name})"
        extra_meta = {"file": geo_path.name, "matched_polygons": matched_polygons}

    # Priority 2: Verified WorldPop / GHSL gridded population GeoTIFF raster
    elif pop_raster_tif is not None:
        tif_p = Path(pop_raster_tif)
        sampled, tif_meta = _sample_local_geotiff(tif_p, node_coords_utm)
        for nid, val in sampled.items():
            raw_weights[nid] = max(0.0, float(val))
        if sum(raw_weights.values()) <= 0.0:
            raise ValueError(
                f"Gridded population raster '{tif_p.name}' returned zero positive population density at junction coordinates."
            )
        source_tag = "WorldPop"
        citation = (dataset_citation or "").strip() or f"Verified gridded population raster ({tif_p.name})"
        extra_meta = {"file": tif_p.name, "resolution_m": tif_meta.get("resolution_m")}

    else:
        raise ValueError(
            "Verified population spatial allocation requires either census_polygons_geojson OR pop_raster_tif (refusing to guess)."
        )

    # Exact mass conservation: sum(P_j) == P_tot
    w_sum = sum(raw_weights.values())
    allocated: Dict[str, float] = {nid: round(p_tot * (w / w_sum), 4) for nid, w in raw_weights.items()}
    residual = round(p_tot - sum(allocated.values()), 4)
    if abs(residual) > 0.0:
        max_nid = max(allocated, key=lambda k: allocated[k])
        allocated[max_nid] = round(allocated[max_nid] + residual, 4)

    mass_err = abs(sum(allocated.values()) - p_tot)
    return {
        "nodal_population": allocated,
        "total_population": round(p_tot, 4),
        "allocated_sum": round(sum(allocated.values()), 4),
        "mass_conservation_error": round(mass_err, 6),
        "provenance": {
            "source": source_tag,
            "dataset_citation": citation,
            "epsg": target_epsg,
            "total_population": round(p_tot, 4),
            "mass_conservation_error": round(mass_err, 6),
            "timestamp_utc": _utc_now_iso(),
            **extra_meta,
        },
    }
