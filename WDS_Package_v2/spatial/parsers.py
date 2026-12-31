"""Structured CSV/XLSX/JSON/YAML parsers for facilities, diurnal curves, criteria, IDF & drainage DAGs."""
from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl
import yaml

from ._common import _is_finite, _utc_now_iso
from .crs import project_wgs84_to_epsg
from .osm_acquisition import snap_critical_facilities_to_nodes


def parse_critical_facilities_file(
    filename: str,
    data_bytes: bytes,
    target_epsg: str,
    nodes_utm: Dict[str, Any],
) -> Dict[str, Any]:
    """Parse uploaded manual Critical Facilities CSV or GeoJSON, reproject if WGS84, and snap to nearest nodes."""
    suf = Path(filename).suffix.lower()
    raw_facs: List[Dict[str, Any]] = []

    if suf == ".csv":
        text = data_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        fmap = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
        name_c = fmap.get("name") or fmap.get("facility_name") or fmap.get("id")
        type_c = fmap.get("facility_type") or fmap.get("amenity_type") or fmap.get("amenity") or fmap.get("type")
        x_c = fmap.get("x_utm") or fmap.get("easting") or fmap.get("x") or fmap.get("lon") or fmap.get("longitude")
        y_c = fmap.get("y_utm") or fmap.get("northing") or fmap.get("y") or fmap.get("lat") or fmap.get("latitude")
        if not x_c or not y_c:
            raise ValueError(
                f"Critical Facilities CSV '{filename}' must contain coordinate columns "
                "(x_utm/easting/x or lon/longitude, and y_utm/northing/y or lat/latitude)."
            )
        is_lonlat_col = x_c.strip().lower() in {"lon", "longitude"} or y_c.strip().lower() in {"lat", "latitude"}
        for idx, row in enumerate(reader, start=1):
            xv_raw, yv_raw = row.get(x_c), row.get(y_c)
            if not _is_finite(xv_raw) or not _is_finite(yv_raw):
                raise ValueError(f"Critical Facilities CSV '{filename}' row {idx}: invalid coordinates ({xv_raw!r}, {yv_raw!r}).")
            xv, yv = float(xv_raw), float(yv_raw)
            if is_lonlat_col or (-180.0 <= xv <= 180.0 and -90.0 <= yv <= 90.0):
                xu, yu = project_wgs84_to_epsg(xv, yv, target_epsg)
            else:
                xu, yu = xv, yv
            raw_facs.append({
                "name": str(row.get(name_c, "") if name_c else "").strip() or f"Facility_{idx}",
                "amenity_type": str(row.get(type_c, "") if type_c else "").strip().lower() or "critical_facility",
                "x_utm": round(xu, 3),
                "y_utm": round(yu, 3),
            })
    elif suf in {".geojson", ".json"}:
        data = json.loads(data_bytes.decode("utf-8-sig"))
        for idx, feat in enumerate(data.get("features") or [], start=1):
            geom = feat.get("geometry") or {}
            props = feat.get("properties") or {}
            gtype = geom.get("type")
            coords = geom.get("coordinates")
            xv: Optional[float] = None
            yv: Optional[float] = None
            if gtype == "Point" and isinstance(coords, list) and len(coords) >= 2:
                xv, yv = float(coords[0]), float(coords[1])
            elif gtype == "Polygon" and isinstance(coords, list) and coords and coords[0]:
                ring = coords[0]
                xv = sum(float(p[0]) for p in ring) / len(ring)
                yv = sum(float(p[1]) for p in ring) / len(ring)
            elif gtype == "MultiPolygon" and isinstance(coords, list) and coords and coords[0] and coords[0][0]:
                ring = coords[0][0]
                xv = sum(float(p[0]) for p in ring) / len(ring)
                yv = sum(float(p[1]) for p in ring) / len(ring)
            if xv is None or yv is None:
                continue
            if -180.0 <= xv <= 180.0 and -90.0 <= yv <= 90.0:
                xu, yu = project_wgs84_to_epsg(xv, yv, target_epsg)
            else:
                xu, yu = xv, yv
            raw_facs.append({
                "name": str(props.get("name") or props.get("facility_name") or props.get("id") or f"Facility_{idx}").strip(),
                "amenity_type": str(props.get("facility_type") or props.get("amenity_type") or props.get("amenity") or props.get("type") or "critical_facility").strip().lower(),
                "x_utm": round(xu, 3),
                "y_utm": round(yu, 3),
            })
    else:
        raise ValueError(f"Unsupported critical facilities file format '{suf}'. Upload .csv or .geojson.")

    snapped, crit_node_ids, prov = snap_critical_facilities_to_nodes(
        raw_facs, nodes_utm, source_label="User_Uploaded_Critical_Facilities"
    )
    prov["file"] = filename
    return {
        "critical_facilities": snapped,
        "critical_node_ids": crit_node_ids,
        "provenance": prov,
    }


def parse_diurnal_pattern_file(filename: str, data_bytes: bytes) -> Dict[str, Any]:
    """Parse and validate a 24-hour diurnal multiplier curve from .csv, .xlsx, .json, or .yaml."""
    suf = Path(filename).suffix.lower()
    values: List[float] = []

    if suf == ".csv":
        text = data_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        fmap = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
        m_col = fmap.get("multiplier") or fmap.get("factor") or fmap.get("value") or fmap.get("coeff")
        if m_col:
            for row in reader:
                if _is_finite(row.get(m_col)):
                    values.append(float(row[m_col]))
        else:
            # Headerless or positional CSV (col 1 or col 0)
            for row in csv.reader(io.StringIO(text)):
                nums = [float(c.strip()) for c in row if _is_finite(c.strip())]
                if len(nums) >= 2:
                    values.append(nums[1])
                elif len(nums) == 1:
                    values.append(nums[0])

    elif suf in {".xlsx", ".xlsm"}:
        wb = openpyxl.load_workbook(io.BytesIO(data_bytes), data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            raise ValueError("Uploaded Excel workbook is empty.")
        headers = [str(c or "").strip().lower() for c in rows[0]]
        m_idx = next((i for i, h in enumerate(headers) if h in {"multiplier", "factor", "value", "coeff"}), None)
        if m_idx is not None:
            for r in rows[1:]:
                if m_idx < len(r) and _is_finite(r[m_idx]):
                    values.append(float(r[m_idx]))
        else:
            for r in rows:
                nums = [float(c) for c in r if _is_finite(c)]
                if len(nums) >= 2:
                    values.append(nums[1])
                elif len(nums) == 1:
                    values.append(nums[0])

    elif suf == ".json":
        obj = json.loads(data_bytes.decode("utf-8"))
        if isinstance(obj, list):
            values = [float(x["multiplier"] if isinstance(x, dict) else x) for x in obj]
        elif isinstance(obj, dict):
            seq = obj.get("hourly_pattern_24h") or obj.get("multipliers") or obj.get("pattern")
            if isinstance(seq, list):
                values = [float(x) for x in seq]
    elif suf in {".yaml", ".yml"}:
        obj = yaml.safe_load(data_bytes.decode("utf-8"))
        if isinstance(obj, list):
            values = [float(x["multiplier"] if isinstance(x, dict) else x) for x in obj]
        elif isinstance(obj, dict):
            seq = (
                obj.get("hourly_pattern_24h")
                or (obj.get("demographics") or {}).get("hourly_pattern_24h")
                or obj.get("multipliers")
            )
            if isinstance(seq, list):
                values = [float(x) for x in seq]
    else:
        raise ValueError(f"Unsupported diurnal pattern file type '{suf}'. Use .csv, .xlsx, .json, or .yaml.")

    if len(values) != 24:
        raise ValueError(f"Diurnal pattern file '{filename}' must contain exactly 24 hourly multipliers (found {len(values)}).")
    if any(not math.isfinite(v) or v < 0.0 for v in values) or sum(values) <= 0.0:
        raise ValueError("All 24 diurnal multipliers must be finite, >= 0, and have positive sum.")

    raw_mean = sum(values) / 24.0
    is_normalized = abs(raw_mean - 1.0) <= 1e-3
    return {
        "multipliers": [round(v, 4) for v in values],
        "raw_mean": round(raw_mean, 4),
        "mean_is_unit": is_normalized,
        "provenance": {
            "source": "Uploaded_Diurnal_File",
            "file": filename,
            "raw_mean": round(raw_mean, 4),
            "timestamp_utc": _utc_now_iso(),
        },
    }


def parse_design_criteria_file(filename: str, data_bytes: bytes) -> Dict[str, Any]:
    """Parse and validate regional design code criteria from .csv, .xlsx, .json, or .yaml."""
    suf = Path(filename).suffix.lower()
    raw_map: Dict[str, Any] = {}

    if suf == ".csv":
        text = data_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        fmap = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
        p_col = fmap.get("parameter") or fmap.get("key") or fmap.get("criterion")
        v_col = fmap.get("value") or fmap.get("limit")
        if p_col and v_col:
            for row in reader:
                k = str(row.get(p_col) or "").strip()
                if k:
                    raw_map[k] = row.get(v_col)
        else:
            # Single-row wide CSV
            rows = list(csv.DictReader(io.StringIO(text)))
            if rows:
                raw_map.update(rows[0])

    elif suf in {".xlsx", ".xlsm"}:
        wb = openpyxl.load_workbook(io.BytesIO(data_bytes), data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            raise ValueError("Uploaded criteria Excel workbook is empty.")
        headers = [str(c or "").strip().lower() for c in rows[0]]
        if len(headers) >= 2 and headers[0] in {"parameter", "key", "criterion"}:
            for r in rows[1:]:
                if r and r[0] is not None:
                    raw_map[str(r[0]).strip()] = r[1]
        elif len(rows) >= 2:
            for h, val in zip(rows[0], rows[1]):
                if h is not None:
                    raw_map[str(h).strip()] = val

    elif suf == ".json":
        obj = json.loads(data_bytes.decode("utf-8"))
        if isinstance(obj, dict):
            raw_map = dict(obj.get("criteria") or obj)
            for fk in ("n_hydrants", "flow_per_hydrant_lps", "duration_hours", "emergency_reserve_hours"):
                if fk in obj:
                    raw_map[fk] = obj[fk]
                if isinstance(obj.get("firefighting"), dict) and fk in obj["firefighting"]:
                    raw_map[fk] = obj["firefighting"][fk]
    elif suf in {".yaml", ".yml"}:
        obj = yaml.safe_load(data_bytes.decode("utf-8"))
        if isinstance(obj, dict):
            raw_map = dict(obj.get("criteria") or obj)
            src_b = obj.get("source_and_storage") or {}
            ff_b = obj.get("firefighting") or src_b.get("firefighting") or {}
            for fk in ("n_hydrants", "flow_per_hydrant_lps", "duration_hours"):
                if fk in ff_b:
                    raw_map[fk] = ff_b[fk]
            if "emergency_reserve_hours" in src_b:
                raw_map["emergency_reserve_hours"] = src_b["emergency_reserve_hours"]
            elif "emergency_reserve_hours" in obj:
                raw_map["emergency_reserve_hours"] = obj["emergency_reserve_hours"]
    else:
        raise ValueError(f"Unsupported design criteria file type '{suf}'. Use .csv, .xlsx, .json, or .yaml.")

    # Normalize key aliases
    norm = {k.strip().lower(): v for k, v in raw_map.items()}
    required_keys = ("p_min_m", "p_max_m", "delta_h_max_m", "v_max_mps", "u_sc_mps")
    criteria: Dict[str, float] = {}
    missing = []
    for rk in required_keys:
        if rk not in norm or not _is_finite(norm[rk]):
            missing.append(rk)
        else:
            criteria[rk] = float(norm[rk])

    if missing:
        raise ValueError(f"Design criteria file '{filename}' missing required numeric fields: {missing}")

    if not (0.0 <= criteria["p_min_m"] < criteria["p_max_m"]):
        raise ValueError(f"Invalid pressure band in '{filename}': must satisfy 0 <= p_min_m < p_max_m.")
    if criteria["delta_h_max_m"] <= 0.0:
        raise ValueError(f"delta_h_max_m must be > 0 in '{filename}'.")
    if not (0.0 <= criteria["u_sc_mps"] < criteria["v_max_mps"]):
        raise ValueError(f"Invalid velocity criteria in '{filename}': must satisfy 0 <= u_sc_mps < v_max_mps.")

    for opt_k in ("eps_recovery_tol_m", "swmm_continuity_tol_pct", "n_hydrants", "flow_per_hydrant_lps", "duration_hours", "emergency_reserve_hours"):
        if opt_k in norm and _is_finite(norm[opt_k]):
            criteria[opt_k] = float(norm[opt_k])

    return {
        "criteria": criteria,
        "provenance": {
            "source": "Uploaded_Design_Code_File",
            "file": filename,
            "fields_loaded": sorted(criteria.keys()),
            "timestamp_utc": _utc_now_iso(),
        },
    }


def parse_drainage_idf_file(filename: str, data_bytes: bytes) -> Dict[str, Any]:
    """Parse drainage IDF data (direct_idf table OR power_law parameters) from .csv, .xlsx, .json, or .yaml."""
    suf = Path(filename).suffix.lower()
    idf_table: List[Dict[str, float]] = []
    power_law: Optional[Dict[str, Any]] = None
    explicit_mode = ""
    gev_cfg: Optional[Dict[str, Any]] = None
    top_sub: Optional[Dict[str, Any]] = None
    top_saf: Optional[Dict[str, Any]] = None
    has_wave_cel = False
    raw_wave_cel: Any = None
    wave_cel: Optional[float] = None

    if suf == ".csv":
        text = data_bytes.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        fmap = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
        d_col = fmap.get("duration_min") or fmap.get("duration") or fmap.get("t_min")
        i_col = fmap.get("intensity_mm_hr") or fmap.get("intensity") or fmap.get("i_mm_hr")
        if d_col and i_col:
            for row in reader:
                if _is_finite(row.get(d_col)) and _is_finite(row.get(i_col)):
                    idf_table.append({"duration_min": float(row[d_col]), "intensity_mm_hr": float(row[i_col])})
        else:
            p_col = fmap.get("parameter") or fmap.get("key")
            v_col = fmap.get("value")
            if p_col and v_col:
                kv = {str(r[p_col]).strip().lower(): r[v_col] for r in reader if r.get(p_col)}
                if _is_finite(kv.get("a_mm_hr_pow")) and _is_finite(kv.get("n_exponent")):
                    power_law = {
                        "a_mm_hr_pow": float(kv["a_mm_hr_pow"]),
                        "n_exponent": float(kv["n_exponent"]),
                    }
    elif suf in {".xlsx", ".xlsm"}:
        wb = openpyxl.load_workbook(io.BytesIO(data_bytes), data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            raise ValueError("Uploaded drainage IDF Excel workbook is empty.")
        headers = [str(c or "").strip().lower() for c in rows[0]]
        d_idx = next((i for i, h in enumerate(headers) if h in {"duration_min", "duration", "t_min"}), None)
        i_idx = next((i for i, h in enumerate(headers) if h in {"intensity_mm_hr", "intensity", "i_mm_hr"}), None)
        if d_idx is not None and i_idx is not None:
            for r in rows[1:]:
                if d_idx < len(r) and i_idx < len(r) and _is_finite(r[d_idx]) and _is_finite(r[i_idx]):
                    idf_table.append({"duration_min": float(r[d_idx]), "intensity_mm_hr": float(r[i_idx])})
    elif suf in {".json", ".yaml", ".yml"}:
        obj = json.loads(data_bytes.decode("utf-8")) if suf == ".json" else yaml.safe_load(data_bytes.decode("utf-8"))
        if isinstance(obj, list):
            for r in obj:
                if isinstance(r, dict) and _is_finite(r.get("duration_min")) and _is_finite(r.get("intensity_mm_hr")):
                    idf_table.append({"duration_min": float(r["duration_min"]), "intensity_mm_hr": float(r["intensity_mm_hr"])})
        elif isinstance(obj, dict):
            h_blk = obj.get("hydrology") if isinstance(obj.get("hydrology"), dict) else obj
            explicit_mode = str(h_blk.get("idf_mode") or "").strip().lower()
            if isinstance(h_blk.get("direct_idf_table"), list):
                for r in h_blk["direct_idf_table"]:
                    if isinstance(r, dict) and _is_finite(r.get("duration_min")) and _is_finite(r.get("intensity_mm_hr")):
                        idf_table.append({"duration_min": float(r["duration_min"]), "intensity_mm_hr": float(r["intensity_mm_hr"])})
            if isinstance(h_blk.get("power_law"), dict):
                pl = h_blk["power_law"]
                if _is_finite(pl.get("a_mm_hr_pow")) and _is_finite(pl.get("n_exponent")):
                    power_law = {
                        "a_mm_hr_pow": float(pl["a_mm_hr_pow"]),
                        "n_exponent": float(pl["n_exponent"]),
                    }
                    if isinstance(pl.get("subhourly_scaling"), dict):
                        power_law["subhourly_scaling"] = dict(pl["subhourly_scaling"])
                    if isinstance(pl.get("sampling_adjustment"), dict):
                        power_law["sampling_adjustment"] = dict(pl["sampling_adjustment"])
            elif _is_finite(h_blk.get("a_mm_hr_pow")) and _is_finite(h_blk.get("n_exponent")):
                power_law = {
                    "a_mm_hr_pow": float(h_blk["a_mm_hr_pow"]),
                    "n_exponent": float(h_blk["n_exponent"]),
                }

            gev_cfg: Optional[Dict[str, Any]] = None
            if isinstance(h_blk.get("gev_simple_scaling"), dict):
                gev_cfg = dict(h_blk["gev_simple_scaling"])
            elif (
                _is_finite(h_blk.get("mu_1h_mm"))
                and _is_finite(h_blk.get("sigma_1h_mm"))
                and _is_finite(h_blk.get("xi_1h"))
                and _is_finite(h_blk.get("return_period_yr"))
            ):
                gev_cfg = {
                    "mu_1h_mm": float(h_blk["mu_1h_mm"]),
                    "sigma_1h_mm": float(h_blk["sigma_1h_mm"]),
                    "xi_1h": float(h_blk["xi_1h"]),
                    "return_period_yr": float(h_blk["return_period_yr"]),
                }
                if _is_finite(h_blk.get("scaling_exponent_n")):
                    gev_cfg["scaling_exponent_n"] = float(h_blk["scaling_exponent_n"])
                if _is_finite(h_blk.get("n_long_duration_exponent")):
                    gev_cfg["n_long_duration_exponent"] = float(h_blk["n_long_duration_exponent"])
                if isinstance(h_blk.get("subhourly_scaling"), dict):
                    gev_cfg["subhourly_scaling"] = dict(h_blk["subhourly_scaling"])
                if isinstance(h_blk.get("sampling_adjustment"), dict):
                    gev_cfg["sampling_adjustment"] = dict(h_blk["sampling_adjustment"])

            top_sub = h_blk.get("subhourly_scaling") if isinstance(h_blk.get("subhourly_scaling"), dict) else None
            top_saf = h_blk.get("sampling_adjustment") if isinstance(h_blk.get("sampling_adjustment"), dict) else None
            has_wave_cel = "wave_celerity_factor" in h_blk
            raw_wave_cel = h_blk.get("wave_celerity_factor")
            wave_cel = float(raw_wave_cel) if _is_finite(raw_wave_cel) else None
            if power_law is not None:
                if top_sub is not None and "subhourly_scaling" not in power_law:
                    power_law["subhourly_scaling"] = dict(top_sub)
                if top_saf is not None and "sampling_adjustment" not in power_law:
                    power_law["sampling_adjustment"] = dict(top_saf)
            if gev_cfg is not None:
                if top_sub is not None and "subhourly_scaling" not in gev_cfg:
                    gev_cfg["subhourly_scaling"] = dict(top_sub)
                if top_saf is not None and "sampling_adjustment" not in gev_cfg:
                    gev_cfg["sampling_adjustment"] = dict(top_saf)
    else:
        raise ValueError(f"Unsupported drainage IDF file type '{suf}'. Use .csv, .xlsx, .json, or .yaml.")

    if suf not in {".json", ".yaml", ".yml"}:
        explicit_mode = ""
        gev_cfg = None
        top_sub = None
        top_saf = None
        has_wave_cel = False
        raw_wave_cel = None
        wave_cel = None

    try:
        from ..hydrology_schema import validate_idf_parameters
    except ImportError:
        from hydrology_schema import validate_idf_parameters

    if explicit_mode == "gev_simple_scaling" or (not idf_table and power_law is None and gev_cfg is not None):
        if gev_cfg is None:
            raise ValueError(f"IDF file '{filename}' declares idf_mode='gev_simple_scaling' without GEV parameters.")
        idf_payload: Dict[str, Any] = {
            "idf_mode": "gev_simple_scaling",
            "gev_simple_scaling": gev_cfg,
        }
        if has_wave_cel:
            idf_payload["wave_celerity_factor"] = raw_wave_cel
        validate_idf_parameters(idf_payload)
        mode = "gev_simple_scaling"
    elif explicit_mode == "direct_idf" or (idf_table and explicit_mode != "power_law"):
        idf_table.sort(key=lambda r: r["duration_min"])
        idf_payload = {
            "idf_mode": "direct_idf",
            "direct_idf_table": idf_table,
        }
        if has_wave_cel:
            idf_payload["wave_celerity_factor"] = raw_wave_cel
        validate_idf_parameters(idf_payload)
        mode = "direct_idf"
    elif power_law is not None:
        idf_payload = {
            "idf_mode": "power_law",
            "power_law": power_law,
        }
        if has_wave_cel:
            idf_payload["wave_celerity_factor"] = raw_wave_cel
        validate_idf_parameters(idf_payload)
        mode = "power_law"
    else:
        raise ValueError(
            f"Could not extract valid direct_idf_table, power_law, or gev_simple_scaling parameters from '{filename}'."
        )

    sub_out = (
        gev_cfg.get("subhourly_scaling") if (mode == "gev_simple_scaling" and gev_cfg)
        else (power_law.get("subhourly_scaling") if power_law else top_sub)
    )
    saf_out = (
        gev_cfg.get("sampling_adjustment") if (mode == "gev_simple_scaling" and gev_cfg)
        else (power_law.get("sampling_adjustment") if power_law else top_saf)
    )

    return {
        "idf_mode": mode,
        "direct_idf_table": idf_table if idf_table else None,
        "power_law": power_law,
        "gev_simple_scaling": gev_cfg,
        "subhourly_scaling": sub_out,
        "sampling_adjustment": saf_out,
        "wave_celerity_factor": wave_cel,
        "provenance": {
            "source": "Uploaded_Drainage_IDF_File",
            "file": filename,
            "idf_mode": mode,
            "timestamp_utc": _utc_now_iso(),
        },
    }


def parse_drainage_catchment_file(filename: str, data_bytes: bytes) -> Dict[str, Any]:
    """Parse drainage nodes/catchments (and optional reaches) from .csv, .xlsx, .json, or .yaml."""
    suf = Path(filename).suffix.lower()
    nodes: List[Dict[str, Any]] = []
    reaches: List[Dict[str, Any]] = []

    def _norm_node_row(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        low = {str(k).strip().lower(): v for k, v in raw.items()}
        nid = str(low.get("id") or low.get("node_id") or "").strip()
        if not nid or not _is_finite(low.get("ground_elev_m") if "ground_elev_m" in low else low.get("elev_m")):
            return None
        z_g = float(low["ground_elev_m"] if "ground_elev_m" in low else low["elev_m"])
        ntype = str(low.get("type") or "manhole").strip().lower()
        catch = raw.get("catchment") if isinstance(raw.get("catchment"), dict) else {}
        area = catch.get("area_ha", low.get("area_ha", 0.0))
        cn = catch.get("cn", low.get("cn"))
        phi = catch.get("phi", low.get("phi"))
        pop = catch.get("population", low.get("population", 0.0))
        san_b = catch.get("sanitary_base_lps", low.get("sanitary_base_lps", 0.0))
        return {
            "id": nid,
            "type": ntype if ntype in {"manhole", "outfall"} else "manhole",
            "ground_elev_m": round(z_g, 3),
            "area_ha": float(area) if _is_finite(area) else 0.0,
            "cn": float(cn) if _is_finite(cn) else float("nan"),
            "phi": float(phi) if _is_finite(phi) else float("nan"),
            "population": float(pop) if _is_finite(pop) else 0.0,
            "sanitary_base_lps": float(san_b) if _is_finite(san_b) else 0.0,
        }

    def _norm_reach_row(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        low = {str(k).strip().lower(): v for k, v in raw.items()}
        rid = str(low.get("id") or low.get("reach_id") or "").strip()
        nf = str(low.get("node_from") or low.get("from_node") or "").strip()
        nt = str(low.get("node_to") or low.get("to_node") or "").strip()
        ln = low.get("length_m") if "length_m" in low else low.get("length")
        if not (rid and nf and nt and _is_finite(ln) and float(ln) > 0.0):
            return None
        return {"id": rid, "node_from": nf, "node_to": nt, "length_m": float(ln)}

    if suf == ".csv":
        text = data_bytes.decode("utf-8-sig")
        for row in csv.DictReader(io.StringIO(text)):
            nr = _norm_node_row(row)
            if nr:
                nodes.append(nr)
    elif suf in {".xlsx", ".xlsm"}:
        wb = openpyxl.load_workbook(io.BytesIO(data_bytes), data_only=True)
        for sname in wb.sheetnames:
            ws = wb[sname]
            rows = list(ws.iter_rows(values_only=True))
            if len(rows) < 2:
                continue
            hdrs = [str(c or "").strip() for c in rows[0]]
            hlow = {h.lower() for h in hdrs}
            if {"node_from", "node_to"}.issubset(hlow) or {"from_node", "to_node"}.issubset(hlow):
                for r in rows[1:]:
                    rr = _norm_reach_row(dict(zip(hdrs, r)))
                    if rr:
                        reaches.append(rr)
            elif "ground_elev_m" in hlow or "elev_m" in hlow:
                for r in rows[1:]:
                    nr = _norm_node_row(dict(zip(hdrs, r)))
                    if nr:
                        nodes.append(nr)
    elif suf in {".json", ".yaml", ".yml"}:
        obj = json.loads(data_bytes.decode("utf-8")) if suf == ".json" else yaml.safe_load(data_bytes.decode("utf-8"))
        if isinstance(obj, list):
            for row in obj:
                if isinstance(row, dict):
                    nr = _norm_node_row(row)
                    if nr:
                        nodes.append(nr)
        elif isinstance(obj, dict):
            net = obj.get("network") if isinstance(obj.get("network"), dict) else obj
            for row in net.get("nodes") or []:
                if isinstance(row, dict):
                    nr = _norm_node_row(row)
                    if nr:
                        nodes.append(nr)
            for row in net.get("reaches") or []:
                if isinstance(row, dict):
                    rr = _norm_reach_row(row)
                    if rr:
                        reaches.append(rr)
    else:
        raise ValueError(f"Unsupported drainage catchment file type '{suf}'. Use .csv, .xlsx, .json, or .yaml.")

    if not nodes:
        raise ValueError(f"Drainage catchment file '{filename}' yielded zero valid nodes (require id and ground_elev_m).")

    return {
        "nodes": nodes,
        "reaches": reaches if reaches else None,
        "provenance": {
            "source": "Uploaded_Drainage_Catchment_File",
            "file": filename,
            "node_count": len(nodes),
            "reach_count": len(reaches),
            "timestamp_utc": _utc_now_iso(),
        },
    }
