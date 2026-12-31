"""Projected metric CRS validation, deterministic UTM zone detection & pyproj transforms."""
from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from ._common import _is_finite, _is_finite_number, _utc_now_iso

GEOGRAPHIC_NON_METRIC_EPSG = {4326, 4269, 4267, 4258, 4230, 4283, 4674, 4322}


def validate_projected_metric_crs(crs_epsg: Any) -> Dict[str, Any]:
    """Validate that crs_epsg is a projected metric CRS (rejecting geographic degree CRSs)."""
    crs = str(crs_epsg or "").strip().upper()
    m = re.fullmatch(r"EPSG:(\d{4,6})", crs)
    if not m:
        raise ValueError(
            f"project.crs_epsg must use format 'EPSG:<code>' (e.g., 'EPSG:32633' or 'EPSG:32618'); got {crs_epsg!r}."
        )
    code = int(m.group(1))
    if code in GEOGRAPHIC_NON_METRIC_EPSG:
        raise ValueError(
            f"project.crs_epsg '{crs}' is a geographic lat/lon CRS (degrees), not a projected metric UTM CRS. "
            "Supply a planar metric EPSG code (e.g., EPSG:32601-32660 North or EPSG:32701-32760 South)."
        )
    is_utm_n = 32601 <= code <= 32660
    is_utm_s = 32701 <= code <= 32760
    zone = (code - 32600) if is_utm_n else ((code - 32700) if is_utm_s else None)
    hemisphere = "N" if is_utm_n else ("S" if is_utm_s else None)
    return {
        "crs_epsg": crs,
        "epsg_code": code,
        "is_utm": is_utm_n or is_utm_s,
        "utm_zone": zone,
        "hemisphere": hemisphere,
        "warning": (
            f"{crs} (Web Mercator) distorts lengths with latitude; prefer local UTM (EPSG:326xx/327xx)."
            if code == 3857
            else None
        ),
    }


def wgs84_to_utm(lon_deg: float, lat_deg: float, epsg_code: int) -> Tuple[float, float]:
    """Project WGS84 (longitude, latitude) degrees to UTM (Easting, Northing) meters."""
    if not (32601 <= epsg_code <= 32660 or 32701 <= epsg_code <= 32760):
        raise ValueError(
            f"Automatic WGS84 (lon, lat) -> planar projection requires a UTM EPSG code "
            f"(32601-32660 or 32701-32760); got EPSG:{epsg_code}. Reproject input GIS files to EPSG:{epsg_code} first."
        )
    return project_wgs84_to_epsg(lon_deg, lat_deg, f"EPSG:{epsg_code}", decimals=4)


def _looks_like_wgs84_coords(coords: List[Tuple[float, float]]) -> bool:
    """Detect geographic (lon, lat) degrees vs planar projected metric coordinates."""
    if not coords:
        return False
    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    if not all(-180.0 <= x <= 180.0 and -90.0 <= y <= 90.0 for x, y in coords):
        return False
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    max_abs = max(max(abs(x) for x in xs), max(abs(y) for y in ys))
    # Geographic municipal extents sit at |lat/lon| > 1 deg with small degree span (< 2 deg)
    return max_abs > 1.0 and max(span_x, span_y) < 2.0


def _maybe_project_xy(
    x: float,
    y: float,
    epsg_code: int,
    treat_as_wgs84: bool,
) -> Tuple[float, float]:
    if treat_as_wgs84:
        return wgs84_to_utm(x, y, epsg_code)
    return float(x), float(y)


def detect_utm_crs_from_wgs84(
    lon_deg: float,
    lat_deg: float,
    manual_epsg_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically compute UTM EPSG from WGS84 (lon, lat) and verify via pyproj."""
    if not (_is_finite(lon_deg) and _is_finite(lat_deg)):
        raise ValueError(f"WGS84 longitude and latitude must be finite numbers (got lon={lon_deg!r}, lat={lat_deg!r}).")
    lon = float(lon_deg)
    lat = float(lat_deg)
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"WGS84 longitude must be in [-180, 180] (got {lon}).")
    if not (-80.0 <= lat <= 84.0):
        raise ValueError(f"WGS84 latitude for UTM projection must be in [-80, 84] (got {lat}).")

    zone = int(math.floor((lon + 180.0) / 6.0)) + 1
    zone = min(max(zone, 1), 60)
    hemisphere = "N" if lat >= 0.0 else "S"
    computed_code = (32600 + zone) if hemisphere == "N" else (32700 + zone)
    computed_epsg = f"EPSG:{computed_code}"

    override_clean = (manual_epsg_override or "").strip().upper()
    final_epsg = override_clean if override_clean else computed_epsg
    is_override = bool(override_clean and override_clean != computed_epsg)

    m = re.fullmatch(r"EPSG:(\d{4,6})", final_epsg)
    if not m:
        raise ValueError(f"Invalid EPSG code format '{final_epsg}'. Expected 'EPSG:<code>'.")
    final_code = int(m.group(1))

    pyproj_verified = False
    crs_name = f"WGS 84 / UTM zone {zone}{hemisphere}" if not is_override else final_epsg
    datum_name = "World Geodetic System 1984"
    axis_unit = "metre"
    area_of_use = ""

    try:
        from pyproj import CRS
        crs_obj = CRS.from_user_input(final_epsg)
        if crs_obj.is_geographic:
            raise ValueError(
                f"{final_epsg} is a geographic degree CRS ({crs_obj.name}), not a projected metric CRS."
            )
        crs_name = crs_obj.name
        datum_name = crs_obj.datum.name if crs_obj.datum else "Projected Datum"
        axis_unit = crs_obj.axis_info[0].unit_name if crs_obj.axis_info else "metre"
        if crs_obj.area_of_use:
            area_of_use = crs_obj.area_of_use.name
        pyproj_verified = True
    except ImportError:
        if final_code in {4326, 4269, 4267, 4258}:
            raise ValueError(f"{final_epsg} is a geographic degree CRS, not a projected metric CRS.")

    return {
        "source": "Manual_EPSG_Override" if is_override else "WGS84_UTM_Formula",
        "formula": "WGS84_UTM_Formula",
        "epsg": final_epsg,
        "epsg_code": final_code,
        "computed_epsg": computed_epsg,
        "utm_zone": zone,
        "hemisphere": hemisphere,
        "manual_override": is_override,
        "crs_name": crs_name,
        "datum": datum_name,
        "axis_unit": axis_unit,
        "area_of_use": area_of_use,
        "pyproj_verified": pyproj_verified,
        "input_wgs84": {"lon_deg": round(lon, 6), "lat_deg": round(lat, 6)},
        "timestamp_utc": _utc_now_iso(),
    }


@lru_cache(maxsize=32)
def _get_pyproj_transformer(src_crs: str, dst_crs: str) -> Any:
    from pyproj import Transformer
    return Transformer.from_crs(src_crs, dst_crs, always_xy=True)


def project_wgs84_to_epsg(
    lon_deg: float,
    lat_deg: float,
    target_epsg: str,
    *,
    decimals: int = 3,
) -> Tuple[float, float]:
    """Project WGS84 (lon, lat) degrees into target projected metric CRS meters."""
    tf = _get_pyproj_transformer("EPSG:4326", str(target_epsg))
    x, y = tf.transform(float(lon_deg), float(lat_deg))
    return round(float(x), decimals), round(float(y), decimals)


def unproject_epsg_to_wgs84(x_m: float, y_m: float, source_epsg: str) -> Tuple[float, float]:
    """Inverse-project planar metric coordinates (x, y) back to WGS84 (lon, lat) degrees."""
    tf = _get_pyproj_transformer(str(source_epsg), "EPSG:4326")
    lon, lat = tf.transform(float(x_m), float(y_m))
    return round(float(lon), 6), round(float(lat), 6)


def expand_bbox_wgs84_by_meters(
    bbox_wgs84: Tuple[float, float, float, float],
    buffer_m: float = 250.0,
) -> Tuple[float, float, float, float]:
    """Expand a WGS84 bounding box (south, west, north, east) outward by `buffer_m` meters."""
    south, west, north, east = [float(v) for v in bbox_wgs84]
    buf_m = max(float(buffer_m), 0.0)
    if buf_m <= 0.0:
        return (south, west, north, east)
    lat_mid = 0.5 * (south + north)
    cos_lat = max(math.cos(math.radians(lat_mid)), 0.1)
    dlat = buf_m / 111320.0
    dlon = buf_m / (111320.0 * cos_lat)
    return (
        round(max(-80.0, south - dlat), 6),
        round(max(-180.0, west - dlon), 6),
        round(min(84.0, north + dlat), 6),
        round(min(180.0, east + dlon), 6),
    )


def _project_geojson_polygon_to_utm(
    poly_geom_wgs84: Dict[str, Any],
    target_epsg: str,
) -> Optional[Dict[str, Any]]:
    """Project a WGS84 GeoJSON Polygon/MultiPolygon into projected UTM coordinates."""
    gtype = poly_geom_wgs84.get("type")
    coords = poly_geom_wgs84.get("coordinates")
    if gtype == "Polygon" and isinstance(coords, list):
        utm_rings = [
            [list(project_wgs84_to_epsg(float(pt[0]), float(pt[1]), target_epsg)) for pt in ring if len(pt) >= 2]
            for ring in coords
        ]
        return {"type": "Polygon", "coordinates": utm_rings}
    if gtype == "MultiPolygon" and isinstance(coords, list):
        utm_polys = []
        for poly in coords:
            utm_rings = [
                [list(project_wgs84_to_epsg(float(pt[0]), float(pt[1]), target_epsg)) for pt in ring if len(pt) >= 2]
                for ring in poly
            ]
            utm_polys.append(utm_rings)
        return {"type": "MultiPolygon", "coordinates": utm_polys}
    return None
