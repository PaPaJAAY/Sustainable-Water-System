"""Sicily PTA / SIPTAS GIS schema reference, code parser, ED50 reprojection & GeoJSON mapper.

Strictly grounded in:
  - PTA Sicilia ALL.21.4 — SIPTAS Manuale Utente (SOGESID S.p.A., Dec 2007)
  - PTA Sicilia ALL.21.6 — SIPTAS Modello dei Dati (SOGESID S.p.A., Dec 2007)
  - D.Lgs. 152/2006 Art. 121; D.M. 18/09/2002; D.M. 19/08/2003

Pure headless module (zero Streamlit imports). Does not impose any Sicilian defaults on
generic workspaces; intended solely as an optional reference and import/export mapper.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ._common import _is_finite_number
from .crs import _get_pyproj_transformer, validate_projected_metric_crs

SIPTAS_CRS_EPSG = "EPSG:23033"
SIPTAS_DATUM_NAME = "UTM ED50"
SIPTAS_UTM_ZONE = 33

SIPTAS_METADATA: Dict[str, Any] = {
    "system_name": "SIPTAS",
    "full_name": "Sistema WEB-GIS per la fruizione delle informazioni del Piano di Tutela delle Acque in Sicilia",
    "crs_epsg": SIPTAS_CRS_EPSG,
    "datum": SIPTAS_DATUM_NAME,
    "utm_zone": SIPTAS_UTM_ZONE,
    "legal_basis": [
        "D.Lgs. 3 aprile 2006, n. 152, art. 121",
        "D.M. 18 settembre 2002",
        "D.M. 19 agosto 2003",
    ],
    "vector_format": "ESRI Shapefile (.shp, .shx, .dbf)",
    "raster_format": "GeoTIFF + world file (.tif, .tfw)",
    "base_cartography": ["IGM 1:25.000", "IGM 1:100.000"],
    "source_docs": [
        "PTA Sicilia ALL.21.4 (SIPTAS Manuale Utente, Dicembre 2007)",
        "PTA Sicilia ALL.21.6 (SIPTAS Modello dei Dati, Dicembre 2007)",
    ],
}

SIPTAS_BDG_LAYERS: Dict[str, Tuple[str, ...]] = {
    "sii_relevant_webgis_layers": (
        "Scarichi",
        "Collettori",
        "Aree Urbane",
        "Comuni",
        "Province",
        "Bacini Idrografici",
        "Invasi Artificiali",
        "Corsi d'acqua",
        "Stazioni di Monitoraggio",
    ),
    "sitas_dir": (
        "Aree irrigue",
        "Aree protette",
        "Aree sensibili",
        "Corpi idrici",
        "Geologia",
        "Idrologia",
        "Impatto antropico",
        "Monitoraggio sotterraneo",
        "Monitoraggio",
        "Uso suolo",
    ),
    "common_cbase_dir": (
        "Agglomerati",
        "Aree_Urbane",
        "Comuni",
        "Province",
        "Bacini_idrografici",
        "Fiumi",
        "Laghi",
        "Invasi_Artificiali",
        "Tratti_costa",
    ),
    "quadri_unione_dir": (
        "QuadroUnione100",
        "QuadroUnione25",
    ),
    "arcims_services": (
        "SIPTAS01_Corpi_idrici.axl",
        "SIPTAS0204_Geologia_UsoSuolo.axl",
        "SIPTAS03_Idrologia.axl",
        "SIPTAS0509_Protette_Sensibili.axl",
        "SIPTAS06_Aree_irrigue.axl",
        "SIPTAS0708_Impatto_Agglomerati.axl",
        "SIPTAS10_Monit_corpi_idrici.axl",
        "SIPTAS11_Monit_corpi_idrici_sott.axl",
    ),
}

SIPTAS_BDA_TABLES: Dict[str, Tuple[str, ...]] = {
    "main_tables": (
        "Bacini Idrografici",
        "Bacini Idrogeologici",
        "Stazioni di monitoraggio",
        "Acque Lacustri",
        "Acque Costiere",
        "Corsi di Superficie",
        "Invasi Artificiali",
        "Acque di transizione",
        "Acque Sotterranee",
    ),
    "reference_tables": (
        "T_Comuni",
        "T_Province",
        "T_Gestori",
        "T_Aree_Protette",
        "T_Aree_Protette_Tipi",
        "T_Transetti",
        "T_Utenti",
    ),
    "monitoring_suffixes": (
        "_Monitoraggio",
        "_Analisi",
        "_Classificazione",
        "_Biota",
        "_Saggi_Biologici",
        "_Organismi",
    ),
    "join_keys": (
        "Codice",
        "Cod_Bacino",
        "Cod_SottoBacino",
    ),
}

SIPTAS_FIELD_ALIASES: Dict[str, str] = {
    "NOME": "name",
    "CODICE": "code",
    "TIPO": "entity_type_label",
    "AREA": "area_m2",
    "Denominazione": "name",
    "Coord. X": "x",
    "Coord. Y": "y",
    "Quota (mslm)": "elev_m",
    "Portata Media Annua Derivata": "mean_annual_abstraction",
    "Utilizzo": "use_type",
    "Val. Medio Scaricato": "mean_discharged_value",
    "Val. Medio Restituito": "mean_returned_value",
    "Prelievo da Sorgenti per uso potabile (m3/s)": "spring_potable_abstraction_m3s",
    "Prelievo da pozzi per uso potabile (m3/s)": "well_potable_abstraction_m3s",
    "Profondità max (in m)": "max_depth_m",
    "Volume d'invaso (m3)": "storage_volume_m3",
    "Superficie (Km2)": "surface_area_km2",
}


def _canonical_alias_key(label: str) -> str:
    """Normalize punctuation/whitespace/case for tolerant SIPTAS attribute matching."""
    return re.sub(r"[^a-z0-9]+", "", str(label or "").strip().lower())


_CANONICAL_SIPTAS_ALIASES: Dict[str, str] = {
    _canonical_alias_key(k): v for k, v in SIPTAS_FIELD_ALIASES.items()
}
_CANONICAL_SIPTAS_ALIASES.update({
    "coordx": "x",
    "coordy": "y",
    "aream2": "area_m2",
    "profonditamaxinm": "max_depth_m",
    "volumedinvasom3": "storage_volume_m3",
})

_SIPTAS_CODE_PATTERNS: Tuple[Tuple[str, re.Pattern[str], bool, bool], ...] = (
    ("artificial_reservoir", re.compile(r"^R19(\d{3})LA(\d{3})$"), True, True),
    ("natural_lake", re.compile(r"^R19(\d{3})LN(\d{3})$"), True, True),
    ("surface_watercourse", re.compile(r"^R19(\d{3})CA(\d{3})$"), True, True),
    ("transitional_water", re.compile(r"^R19(\d{3})AT(\d{3})$"), True, True),
    ("coastal_water", re.compile(r"^R19AC(\d{3})$"), False, True),
    ("groundwater_body", re.compile(r"^R19([A-Z]{2})CS(\d{2})$"), True, True),
    ("hydrographic_basin", re.compile(r"^R19(\d{3})$"), True, False),
    ("hydrogeological_basin", re.compile(r"^R19([A-Z]{2})$"), True, False),
)


def parse_siptas_code(code: str) -> Dict[str, Any]:
    """Parse a Sicily PTA/SIPTAS entity code (e.g., 'R19033LA001', 'R 19 039', 'R19MP').

    Returns valid=False and entity_type=None for unrecognized strings rather than guessing.
    """
    raw = str(code or "")
    normalized = re.sub(r"\s+", "", raw).upper()

    for entity_type, pattern, has_basin, has_seq in _SIPTAS_CODE_PATTERNS:
        m = pattern.fullmatch(normalized)
        if m:
            groups = m.groups()
            basin_code = groups[0] if has_basin else None
            seq_code = (groups[1] if has_basin else groups[0]) if has_seq else None
            return {
                "raw_code": raw,
                "normalized_code": normalized,
                "valid": True,
                "region_code": "R19",
                "entity_type": entity_type,
                "basin_code": basin_code,
                "sequence_code": seq_code,
            }

    return {
        "raw_code": raw,
        "normalized_code": normalized,
        "valid": False,
        "region_code": "R19" if normalized.startswith("R19") else None,
        "entity_type": None,
        "basin_code": None,
        "sequence_code": None,
    }


def reproject_siptas_ed50_to_crs(
    x_ed50: float,
    y_ed50: float,
    target_epsg: str,
    *,
    decimals: int = 3,
) -> Tuple[float, float]:
    """Reproject planar coordinates from SIPTAS ED50 / UTM 33N (EPSG:23033) to a projected metric CRS."""
    target_info = validate_projected_metric_crs(target_epsg)
    tf = _get_pyproj_transformer(SIPTAS_CRS_EPSG, target_info["crs_epsg"])
    x_out, y_out = tf.transform(float(x_ed50), float(y_ed50))
    return round(float(x_out), decimals), round(float(y_out), decimals)


def reproject_crs_to_siptas_ed50(
    x_m: float,
    y_m: float,
    source_epsg: str,
    *,
    decimals: int = 3,
) -> Tuple[float, float]:
    """Reproject planar coordinates from a projected metric CRS to SIPTAS ED50 / UTM 33N (EPSG:23033)."""
    source_info = validate_projected_metric_crs(source_epsg)
    tf = _get_pyproj_transformer(source_info["crs_epsg"], SIPTAS_CRS_EPSG)
    x_out, y_out = tf.transform(float(x_m), float(y_m))
    return round(float(x_out), decimals), round(float(y_out), decimals)


def normalize_siptas_record(
    record: Mapping[str, Any],
    *,
    target_epsg: Optional[str] = None,
) -> Dict[str, Any]:
    """Map SIPTAS Italian attribute names to normalized snake_case keys and optionally reproject ED50 X/Y."""
    normalized: Dict[str, Any] = {}
    extra: Dict[str, Any] = {}

    for raw_k, raw_v in record.items():
        canon = _canonical_alias_key(str(raw_k))
        mapped = _CANONICAL_SIPTAS_ALIASES.get(canon)
        if mapped is not None:
            normalized[mapped] = raw_v
        else:
            extra[str(raw_k)] = raw_v

    if "code" in normalized and normalized["code"] is not None:
        normalized["code_parsed"] = parse_siptas_code(str(normalized["code"]))

    if target_epsg and _is_finite_number(normalized.get("x")) and _is_finite_number(normalized.get("y")):
        x_proj, y_proj = reproject_siptas_ed50_to_crs(
            float(normalized["x"]),
            float(normalized["y"]),
            target_epsg,
        )
        normalized["x_projected"] = x_proj
        normalized["y_projected"] = y_proj
        normalized["target_epsg"] = validate_projected_metric_crs(target_epsg)["crs_epsg"]

    normalized["extra_attributes"] = extra
    return normalized


def build_siptas_compatible_geojson(
    features: Sequence[Mapping[str, Any]],
    *,
    source_epsg: str,
    layer_name: str = "Corpi idrici",
    reproject_to_ed50: bool = True,
) -> Dict[str, Any]:
    """Export point features as a SIPTAS-compatible GeoJSON FeatureCollection."""
    src_info = validate_projected_metric_crs(source_epsg)
    out_epsg = SIPTAS_CRS_EPSG if reproject_to_ed50 else src_info["crs_epsg"]
    datum_lbl = SIPTAS_DATUM_NAME if reproject_to_ed50 else src_info["crs_epsg"]
    zone_val = SIPTAS_UTM_ZONE if reproject_to_ed50 else src_info["utm_zone"]

    geojson_features: List[Dict[str, Any]] = []
    for item in features:
        if not (_is_finite_number(item.get("x")) and _is_finite_number(item.get("y"))):
            continue
        x_src = float(item["x"])
        y_src = float(item["y"])
        if reproject_to_ed50:
            x_out, y_out = reproject_crs_to_siptas_ed50(x_src, y_src, src_info["crs_epsg"])
        else:
            x_out, y_out = round(x_src, 3), round(y_src, 3)

        props: Dict[str, Any] = {
            "NOME": str(item.get("name") or item.get("id") or ""),
            "CODICE": str(item.get("code") or ""),
            "TIPO": str(item.get("type") or item.get("entity_type_label") or layer_name),
            "AREA": float(item["area_m2"]) if _is_finite_number(item.get("area_m2")) else None,
            "Datum": datum_lbl,
            "Fuso": zone_val,
            "Coord_X": x_out,
            "Coord_Y": y_out,
        }
        for extra_k, extra_v in item.items():
            if extra_k not in {"name", "id", "code", "type", "entity_type_label", "area_m2", "x", "y"}:
                props[str(extra_k)] = extra_v

        geojson_features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [x_out, y_out],
            },
            "properties": props,
        })

    return {
        "type": "FeatureCollection",
        "name": layer_name,
        "crs": {
            "type": "name",
            "properties": {"name": out_epsg},
        },
        "siptas_metadata": {
            "layer_name": layer_name,
            "source_epsg": src_info["crs_epsg"],
            "output_epsg": out_epsg,
            "reprojected_to_ed50": bool(reproject_to_ed50),
            "datum": datum_lbl,
            "utm_zone": zone_val,
            "schema_source": "PTA Sicilia ALL.21.4 & ALL.21.6 (Dec 2007)",
        },
        "features": geojson_features,
    }
