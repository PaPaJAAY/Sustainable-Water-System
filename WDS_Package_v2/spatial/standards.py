"""Municipal regulatory standards presets, custom standards JSON CRUD & citation provenance."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ._common import _is_finite, _utc_now_iso

CUSTOM_STANDARDS_PATH = Path.cwd() / "custom_standards.json"
PRESET_MANUAL_SPEC = "Manual / Custom Utility Specification (User-Entered Values)"
PRESET_ALTOFONTE_SICILY = "Altofonte (PA, Sicily) Calibrated Standard — PRGA Sicilia 2010 + DPCM 04/03/1996 + R.D. 1775/1933 + D.Lgs. 152/2006 + ARERA RQTI"
PRESET_ITALY_NATIONAL = "Italian National Municipal Standard — DPCM 04/03/1996 + UNI EN 805:2002 + D.Lgs. 18/2023 (PSA)"
PRESET_SICILY_COASTAL = "Sicily Regional & Steep Coastal Standard — PRGA Sicilia + ARERA RQTI (Del. 917/2017)"
PRESET_EU_EN805 = "European General — EN 805:2002 Baseline"
PRESET_DRAINAGE_UNIFIED = "Stormwater & Unified Urban Drainage Standard — D.Lgs. 152/2006 + UNI EN 752 + Metodo Cinematico"

BUILTIN_REGULATORY_STANDARDS: List[Dict[str, Any]] = [
    {
        "name": PRESET_MANUAL_SPEC,
        "read_only": True,
        "scope": "manual",
        "p_min_m": None,
        "p_max_m": None,
        "delta_h_max_m": None,
        "v_min_mps": None,
        "v_max_mps": None,
        "p_min_emerg_m": None,
        "p_min_crit_m": None,
        "n_minus_1_demand_basis": None,
        "citation_rationale": (
            "Manual / Custom Utility Specification: all normal hydraulic bounds, N-1 emergency thresholds, "
            "and design citations are supplied explicitly by the engineer for the specific municipal concession."
        ),
        "citation_lines": [
            "Hydraulic design criteria explicitly supplied under custom municipal utility specification (zero silent defaults).",
        ],
    },
    {
        "name": PRESET_ALTOFONTE_SICILY,
        "read_only": True,
        "scope": "wds",
        "p_min_m": 15.0,
        "p_max_m": 50.0,
        "delta_h_max_m": 15.0,
        "v_min_mps": 0.23,
        "v_max_mps": 2.00,
        "p_min_emerg_m": 5.0,
        "p_min_crit_m": 12.0,
        "n_minus_1_demand_basis": "Q_g_max",
        "citation_rationale": (
            "Altofonte (PA, Sicily — ISTAT 082005, ATO 1 Palermo, Acquedotto 19PA00AQ0005) calibrated regulatory basis: "
            "PRGA Sicilia 2010 (Class 2 dotazione 260 L/ab/g gross = 170 domestic + 35 non-domestic + 20% DPCM 04/03/1996 losses), "
            "R.D. 1775/1933 Art. 6 piccola derivazione (<= 100 L/s, max 30 yr), D.Lgs. 152/2006 Art. 94 protection zones "
            "(10 m tutela assoluta, 200 m rispetto, 1,000 m protezione), Direttiva 2000/60/CE monitoring & leakage tracking, "
            "ARERA RQTI Del. 917/2017/R/idr & D.Lgs. 18/2023 PSA (P = 15.0-50.0 m via multi-zone PRVs, dH <= 15.0 m, v <= 2.0 m/s)."
        ),
        "citation_lines": [
            "Altofonte Calibrated Basis: ISTAT 082005, ATO 1 Palermo, Acquedotto 19PA00AQ0005, Oreto basin (R 19 039) & Monti di Palermo (R19MP).",
            "PRGA Sicilia 2010 & DPCM 04/03/1996: Class 2 dotazione 260 L/(inh·d) gross (incl. 20% losses); P_min = 15.0 m, P_max = 50.0 m, Delta_H <= 15.0 m.",
            "R.D. 1775/1933 Art. 6 (piccola derivazione <= 100 L/s) & D.Lgs. 152/2006 Art. 94 protection zones (10 / 200 / 1,000 m).",
            "D.Lgs. 18/2023 PSA & ARERA RQTI Del. 917/2017/R/idr: N-1 PDA under Q_g,max (P_min,emerg = 5.0 m, P_min,crit = 12.0 m).",
        ],
    },
    {
        "name": PRESET_ITALY_NATIONAL,
        "read_only": True,
        "scope": "wds",
        "p_min_m": 15.0,
        "p_max_m": 70.0,
        "delta_h_max_m": 15.0,
        "v_min_mps": 0.30,
        "v_max_mps": 2.00,
        "p_min_emerg_m": 5.0,
        "p_min_crit_m": 12.0,
        "n_minus_1_demand_basis": "Q_g_max",
        "citation_rationale": (
            "Italian National Municipal WDS Framework: DPCM 04/03/1996 (minimum service head >= 5 m above roof eaves, "
            "typically P_min = 15.0 m at street level; P_max <= 70.0 m static limit), UNI EN 805:2002 (design velocities "
            "0.30-2.00 m/s, looped redundancy & isolation valving), and D.Lgs. 18/2023 Piano di Sicurezza dell'Acqua (PSA) "
            "requiring N-1 pipe-break contingency continuity (P_min,emerg = 5.0 m general, P_min,crit = 12.0 m hospitals/schools/fire stations under Q_g,max)."
        ),
        "citation_lines": [
            "WDS Normal Service Bounds: DPCM 04/03/1996 & UNI EN 805:2002 (P_min = 15.0 m, P_max = 70.0 m, v = 0.30-2.00 m/s).",
            "WDS N-1 Resilience & PSA Safety Plan: D.Lgs. 18/2023 (PDA contingency under Q_g,max; P_min,emerg = 5.0 m, P_min,crit = 12.0 m for critical facilities).",
        ],
    },
    {
        "name": PRESET_SICILY_COASTAL,
        "read_only": True,
        "scope": "wds",
        "p_min_m": 15.0,
        "p_max_m": 50.0,
        "delta_h_max_m": 15.0,
        "v_min_mps": 0.30,
        "v_max_mps": 2.00,
        "p_min_emerg_m": 5.0,
        "p_min_crit_m": 15.0,
        "n_minus_1_demand_basis": "Q_g_max",
        "citation_rationale": (
            "Sicily Regional & Steep Coastal Municipal Standard: PRGA Sicilia (Piano Regolatore Generale degli Acquedotti) "
            "and ARERA RQTI (Delibera 917/2017/R/idr) pressure management targeting leakage reduction on steep coastal relief "
            "(P_min = 15.0 m, P_max = 50.0 m via multi-zone PRV partitioning, v = 0.30-2.00 m/s, N-1 contingency under Q_g,max "
            "with P_min,emerg = 5.0 m and P_min,crit = 15.0 m for critical municipal facilities)."
        ),
        "citation_lines": [
            "WDS Regional Pressure Management: PRGA Sicilia & ARERA RQTI Del. 917/2017/R/idr (P_min = 15.0 m, P_max = 50.0 m steep-terrain leakage cap, v = 0.30-2.00 m/s).",
            "WDS N-1 Contingency Continuity: ARERA RQTI M1/M2 & D.Lgs. 18/2023 (PDA under Q_g,max; P_min,emerg = 5.0 m general, P_min,crit = 15.0 m critical facilities).",
        ],
    },
    {
        "name": PRESET_EU_EN805,
        "read_only": True,
        "scope": "wds",
        "p_min_m": 15.0,
        "p_max_m": 60.0,
        "delta_h_max_m": 15.0,
        "v_min_mps": 0.30,
        "v_max_mps": 2.50,
        "p_min_emerg_m": 5.0,
        "p_min_crit_m": 12.0,
        "n_minus_1_demand_basis": "Q_g_max",
        "citation_rationale": (
            "European General Water Supply Standard — EN 805:2002 Baseline: normal operating pressure window P = 15.0-60.0 m "
            "(recommended residential upper envelope to limit background leakage and fitting fatigue), velocity envelope "
            "0.30-2.50 m/s, and N-1 pipe-outage serviceability under Q_g,max (P_min,emerg = 5.0 m, P_min,crit = 12.0 m)."
        ),
        "citation_lines": [
            "WDS European Baseline: EN 805:2002 (P_min = 15.0 m, P_max = 60.0 m, v = 0.30-2.50 m/s).",
            "WDS N-1 Outage Resilience: EN 805:2002 contingency serviceability under Q_g,max (P_min,emerg = 5.0 m, P_min,crit = 12.0 m critical nodes).",
        ],
    },
    {
        "name": PRESET_DRAINAGE_UNIFIED,
        "read_only": True,
        "scope": "drainage",
        "p_min_m": None,
        "p_max_m": None,
        "delta_h_max_m": None,
        "v_min_mps": None,
        "v_max_mps": None,
        "p_min_emerg_m": None,
        "p_min_crit_m": None,
        "n_minus_1_demand_basis": None,
        "drain_return_period_urban_yr": "5-10",
        "drain_return_period_trunk_yr": "20-50",
        "drain_v_min_mps": 0.60,
        "drain_v_max_mps": 4.50,
        "citation_rationale": (
            "Stormwater & Unified Urban Drainage Standard — D.Lgs. 152/2006 + UNI EN 752 + Metodo Cinematico: "
            "return period T = 5-10 yr for urban collector networks and T = 20-50 yr for primary trunk sewers; "
            "self-cleansing minimum velocity v_min = 0.60 m/s, maximum non-scouring velocity v_max = 4.00-5.00 m/s, "
            "rational runoff coefficient phi / SCS-CN infiltration derived strictly from catchment land use and soil HSG."
        ),
        "citation_lines": [
            "Urban Drainage & Sewerage Code: D.Lgs. 152/2006, UNI EN 752 & Metodo Cinematico (T = 5-10 yr urban collectors, T = 20-50 yr trunk sewers).",
            "Collector Hydraulic Limits: self-cleansing v_min = 0.60 m/s, non-scouring v_max = 4.00-5.00 m/s, explicit land-use runoff coefficient phi / SCS-CN.",
        ],
    },
]

_BUILTIN_STANDARD_NAMES: Set[str] = {s["name"] for s in BUILTIN_REGULATORY_STANDARDS}


def load_regulatory_standards(standards_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Load merged built-in read-only templates plus user-saved custom regulatory standards from JSON."""
    path = Path(standards_path) if standards_path is not None else CUSTOM_STANDARDS_PATH
    out: Dict[str, Dict[str, Any]] = {}
    for item in BUILTIN_REGULATORY_STANDARDS:
        out[item["name"]] = dict(item)

    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            custom_list = raw.get("custom_standards") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            for entry in custom_list:
                if not isinstance(entry, dict):
                    continue
                nm = str(entry.get("name") or "").strip()
                if not nm or nm in _BUILTIN_STANDARD_NAMES:
                    continue
                rec = dict(entry)
                rec["name"] = nm
                rec["read_only"] = False
                rec.setdefault("scope", "wds")
                rec.setdefault("citation_lines", [rec.get("citation_rationale") or f"Custom regulatory standard: {nm}"])
                out[nm] = rec
        except Exception:
            pass
    return out


def save_custom_regulatory_standard(
    name: str,
    spec: Dict[str, Any],
    standards_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate and persist a new or updated user-created regulatory standard into custom_standards.json."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Custom regulatory standard name cannot be blank.")
    if clean_name in _BUILTIN_STANDARD_NAMES:
        raise ValueError(
            f"Built-in regulatory template '{clean_name}' is read-only. "
            "Save under a distinct custom name to add it to your library."
        )

    p_min = float(spec["p_min_m"])
    p_max = float(spec["p_max_m"])
    v_min = float(spec.get("v_min_mps", spec.get("u_sc_mps", 0.30)))
    v_max = float(spec["v_max_mps"])
    dh_max = float(spec.get("delta_h_max_m", 15.0))
    p_emerg = float(spec["p_min_emerg_m"])
    p_crit = float(spec["p_min_crit_m"])
    basis = str(spec.get("n_minus_1_demand_basis") or "").strip()

    if not (0.0 <= p_min < p_max):
        raise ValueError(f"Custom standard '{clean_name}': require 0 <= p_min_m < p_max_m (got [{p_min}, {p_max}]).")
    if not (0.0 <= v_min < v_max):
        raise ValueError(f"Custom standard '{clean_name}': require 0 <= v_min_mps < v_max_mps (got [{v_min}, {v_max}]).")
    if p_emerg <= 0.0 or p_crit <= 0.0:
        raise ValueError(f"Custom standard '{clean_name}': p_min_emerg_m and p_min_crit_m must be > 0.")
    if basis not in {"Q_g_max", "Q_avg", "Q_h_max"}:
        raise ValueError(f"Custom standard '{clean_name}': n_minus_1_demand_basis must be one of Q_g_max, Q_avg, Q_h_max.")

    citation = str(spec.get("citation_rationale") or "").strip()
    if not citation:
        citation = (
            f"{clean_name}: P=[{p_min:.1f}, {p_max:.1f}] m, v=[{v_min:.2f}, {v_max:.2f}] m/s, "
            f"N-1 ({basis}) P_min,emerg={p_emerg:.1f} m, P_min,crit={p_crit:.1f} m."
        )
    cit_lines = spec.get("citation_lines")
    if not isinstance(cit_lines, list) or not cit_lines:
        cit_lines = [ln.strip() for ln in citation.splitlines() if ln.strip()]

    record: Dict[str, Any] = {
        "name": clean_name,
        "read_only": False,
        "scope": str(spec.get("scope") or "wds"),
        "p_min_m": round(p_min, 2),
        "p_max_m": round(p_max, 2),
        "delta_h_max_m": round(dh_max, 2),
        "v_min_mps": round(v_min, 3),
        "v_max_mps": round(v_max, 3),
        "p_min_emerg_m": round(p_emerg, 2),
        "p_min_crit_m": round(p_crit, 2),
        "n_minus_1_demand_basis": basis,
        "citation_rationale": citation,
        "citation_lines": cit_lines,
        "saved_timestamp_utc": _utc_now_iso(),
    }

    path = Path(standards_path) if standards_path is not None else CUSTOM_STANDARDS_PATH
    existing: List[Dict[str, Any]] = []
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            existing = list(raw.get("custom_standards") or []) if isinstance(raw, dict) else []
        except Exception:
            existing = []

    updated = [e for e in existing if isinstance(e, dict) and str(e.get("name") or "").strip() != clean_name]
    updated.append(record)
    payload = {
        "schema_version": "1.0",
        "description": "User-saved custom municipal regulatory standards and engineering citation presets for Urban Water Cycle Studio.",
        "custom_standards": updated,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return record


def delete_custom_regulatory_standard(
    name: str,
    standards_path: Optional[Path] = None,
) -> bool:
    """Delete a user-created regulatory standard from custom_standards.json (refuses built-in templates)."""
    clean_name = str(name or "").strip()
    if clean_name in _BUILTIN_STANDARD_NAMES:
        raise ValueError(f"Built-in regulatory template '{clean_name}' is read-only and cannot be deleted.")

    path = Path(standards_path) if standards_path is not None else CUSTOM_STANDARDS_PATH
    if not path.exists():
        return False
    raw = json.loads(path.read_text(encoding="utf-8"))
    existing = list(raw.get("custom_standards") or []) if isinstance(raw, dict) else []
    kept = [e for e in existing if isinstance(e, dict) and str(e.get("name") or "").strip() != clean_name]
    if len(kept) == len(existing):
        return False
    payload = {
        "schema_version": "1.0",
        "description": "User-saved custom municipal regulatory standards and engineering citation presets for Urban Water Cycle Studio.",
        "custom_standards": kept,
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


def compute_regulatory_provenance_label(
    selected_preset_name: str,
    current_values: Dict[str, Any],
    standards_lib: Dict[str, Dict[str, Any]],
) -> Tuple[str, Dict[str, Any]]:
    """Determine exact regulatory_standard provenance label ('<Preset>' vs 'Custom / Modified from <Preset>')."""
    preset = standards_lib.get(selected_preset_name)
    if not preset or preset.get("scope") == "manual":
        return PRESET_MANUAL_SPEC, {
            "standard_name": PRESET_MANUAL_SPEC,
            "modified": False,
            "modified_parameters": {},
        }

    check_keys = (
        ("p_min_m", 1e-3),
        ("p_max_m", 1e-3),
        ("v_min_mps", 1e-3),
        ("v_max_mps", 1e-3),
        ("p_min_emerg_m", 1e-3),
        ("p_min_crit_m", 1e-3),
        ("n_minus_1_demand_basis", None),
    )
    diffs: Dict[str, Dict[str, Any]] = {}
    for k, tol in check_keys:
        pv = preset.get(k)
        cv = current_values.get(k)
        if pv is None:
            continue
        if tol is None:
            if str(cv or "").strip() != str(pv).strip():
                diffs[k] = {"preset": pv, "current": cv}
        else:
            if cv is None or not _is_finite(cv) or abs(float(cv) - float(pv)) > tol:
                diffs[k] = {"preset": float(pv), "current": float(cv) if _is_finite(cv) else cv}

    if not diffs:
        return selected_preset_name, {
            "standard_name": selected_preset_name,
            "modified": False,
            "modified_parameters": {},
        }

    mod_label = f"Custom / Modified from {selected_preset_name}"
    return mod_label, {
        "standard_name": mod_label,
        "base_preset": selected_preset_name,
        "modified": True,
        "modified_parameters": diffs,
    }


def merge_citations_without_duplicates(existing_text: str, new_lines: List[str]) -> str:
    """Append regulatory citation lines to existing project assumptions without duplicating or overwriting user notes."""
    existing_lines = [ln.rstrip() for ln in (existing_text or "").splitlines() if ln.strip()]
    seen_norm = {" ".join(ln.strip().lower().split()) for ln in existing_lines}
    merged = list(existing_lines)
    for raw_ln in new_lines:
        clean = str(raw_ln or "").strip()
        if not clean:
            continue
        norm = " ".join(clean.lower().split())
        if norm not in seen_norm:
            merged.append(clean)
            seen_norm.add(norm)
    return "\n".join(merged)
