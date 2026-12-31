"""Vector GIS loaders (CSV, GeoJSON, KML/KMZ), overlays, point-in-polygon & population allocation."""
from __future__ import annotations

import csv
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np

from ._common import _is_finite_number
from .crs import _looks_like_wgs84_coords, _maybe_project_xy


def _resolve_gis_path(p_val: Any, config_base_dir: Optional[Path] = None) -> Optional[Path]:
    if not p_val:
        return None
    p = Path(str(p_val))
    if p.exists():
        return p.resolve()
    if config_base_dir and (config_base_dir / p).exists():
        return (config_base_dir / p).resolve()
    raise FileNotFoundError(f"Configured GIS input file not found: {p_val}")


def _parse_wkt_linestring(raw: str) -> List[Tuple[float, float]]:
    """Parse WKT LINESTRING(...) or JSON [[x, y], ...] coordinate sequences."""
    txt = (raw or "").strip()
    if not txt:
        return []
    if txt.startswith("["):
        parsed = json.loads(txt)
        return [(float(pt[0]), float(pt[1])) for pt in parsed if len(pt) >= 2]
    m = re.search(r"LINESTRING\s*(?:Z|M|ZM)?\s*\(([^)]+)\)", txt, re.I)
    if not m:
        raise ValueError(f"Unsupported link geometry format: {txt[:80]!r}")
    pts: List[Tuple[float, float]] = []
    for token in m.group(1).split(","):
        parts = token.strip().split()
        if len(parts) >= 2:
            pts.append((float(parts[0]), float(parts[1])))
    return pts


def _extract_kml_bytes(path: Path) -> bytes:
    if path.suffix.lower() == ".kmz":
        with zipfile.ZipFile(path, "r") as zf:
            kml_names = [n for n in zf.namelist() if n.lower().endswith(".kml")]
            if not kml_names:
                raise ValueError(f"KMZ archive '{path.name}' contains no .kml file.")
            preferred = next((n for n in kml_names if Path(n).name.lower() == "doc.kml"), kml_names[0])
            return zf.read(preferred)
    return path.read_bytes()


def _parse_kml_coord_text(text: str) -> List[Tuple[float, float, Optional[float]]]:
    pts: List[Tuple[float, float, Optional[float]]] = []
    for tok in (text or "").strip().split():
        parts = tok.split(",")
        if len(parts) >= 2:
            lon, lat = float(parts[0]), float(parts[1])
            alt = float(parts[2]) if len(parts) >= 3 and parts[2] != "" else None
            pts.append((lon, lat, alt))
    return pts


def load_gis_nodes(
    nodes_source: Any,
    epsg_code: int,
    config_base_dir: Optional[Path] = None,
    input_coords_are_wgs84: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """Load candidate demand nodes from CSV, GeoJSON, KML/KMZ, or an inline list."""
    if nodes_source is None:
        return []

    raw_nodes: List[Dict[str, Any]] = []
    explicit_wgs84: Optional[bool] = input_coords_are_wgs84

    if isinstance(nodes_source, list):
        for idx, item in enumerate(nodes_source):
            if not isinstance(item, dict):
                raise ValueError(f"Inline GIS node entry [{idx}] must be a mapping.")
            nid = str(item.get("id") or item.get("node_id") or f"J{idx + 1}").strip()
            x = item.get("x", item.get("easting", item.get("lon")))
            y = item.get("y", item.get("northing", item.get("lat")))
            if not _is_finite_number(x) or not _is_finite_number(y):
                raise ValueError(f"Node '{nid}' has missing or non-finite coordinates ({x!r}, {y!r}).")
            w_raw = item.get("weight", item.get("population", item.get("demand_share", item.get("demand", 0.0))))
            w_val = float(w_raw) if _is_finite_number(w_raw) else 0.0
            raw_nodes.append({
                "id": nid,
                "x": float(x),
                "y": float(y),
                "weight": w_val,
                "elev_m": float(item["elev_m"]) if _is_finite_number(item.get("elev_m")) else None,
            })
    else:
        path = _resolve_gis_path(nodes_source, config_base_dir)
        assert path is not None
        suf = path.suffix.lower()

        if suf == ".csv":
            with open(path, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                field_map = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
                id_col = field_map.get("node_id") or field_map.get("id") or field_map.get("name")
                x_col = field_map.get("x") or field_map.get("easting") or field_map.get("lon") or field_map.get("longitude")
                y_col = field_map.get("y") or field_map.get("northing") or field_map.get("lat") or field_map.get("latitude")
                if not x_col or not y_col:
                    raise ValueError(
                        f"Nodes CSV '{path.name}' must include coordinate columns (x/easting/lon and y/northing/lat)."
                    )
                if explicit_wgs84 is None and x_col.strip().lower() in {"lon", "longitude"}:
                    explicit_wgs84 = True
                w_col = (
                    field_map.get("weight")
                    or field_map.get("population")
                    or field_map.get("demand_share")
                    or field_map.get("demand")
                    or field_map.get("area")
                )
                z_col = field_map.get("elevation_m") or field_map.get("elev") or field_map.get("z")
                bc_col = field_map.get("boundary_clipped")
                ext_col = field_map.get("external_loop_connected")
                for idx, row in enumerate(reader):
                    nid = str(row.get(id_col, "") if id_col else "").strip() or f"J{idx + 1}"
                    xv, yv = row.get(x_col), row.get(y_col)
                    if not _is_finite_number(xv) or not _is_finite_number(yv):
                        raise ValueError(f"Nodes CSV '{path.name}': invalid coordinates on node '{nid}'.")
                    wv = float(row[w_col]) if (w_col and _is_finite_number(row.get(w_col))) else 0.0
                    zv = float(row[z_col]) if (z_col and _is_finite_number(row.get(z_col))) else None
                    bc_v = str(row.get(bc_col, "")).strip().lower() in {"true", "1", "yes"} if bc_col else False
                    ext_v = str(row.get(ext_col, "")).strip().lower() in {"true", "1", "yes"} if ext_col else False
                    raw_nodes.append({
                        "id": nid, "x": float(xv), "y": float(yv), "weight": wv, "elev_m": zv,
                        "boundary_clipped": bc_v, "external_loop_connected": ext_v,
                    })

        elif suf in {".geojson", ".json"}:
            data = json.loads(path.read_text(encoding="utf-8"))
            feats = data.get("features", [])
            for idx, feat in enumerate(feats):
                geom = feat.get("geometry") or {}
                if geom.get("type") != "Point":
                    continue
                coords = geom.get("coordinates") or []
                if len(coords) < 2:
                    continue
                props = feat.get("properties") or {}
                nid = str(props.get("id") or props.get("node_id") or props.get("name") or f"J{idx + 1}").strip()
                w_raw = props.get("weight", props.get("population", props.get("demand_share", props.get("demand", 0.0))))
                wv = float(w_raw) if _is_finite_number(w_raw) else 0.0
                zv = float(coords[2]) if len(coords) >= 3 and _is_finite_number(coords[2]) else (
                    float(props["elevation_m"]) if _is_finite_number(props.get("elevation_m")) else None
                )
                raw_nodes.append({"id": nid, "x": float(coords[0]), "y": float(coords[1]), "weight": wv, "elev_m": zv})

        elif suf in {".kml", ".kmz"}:
            explicit_wgs84 = True
            root = ET.fromstring(_extract_kml_bytes(path))
            idx = 0
            for pm in root.iter():
                if not pm.tag.endswith("Placemark"):
                    continue
                pt_el = next((el for el in pm.iter() if el.tag.endswith("Point")), None)
                if pt_el is None:
                    continue
                coord_el = next((el for el in pt_el.iter() if el.tag.endswith("coordinates")), None)
                if coord_el is None or not (coord_el.text or "").strip():
                    continue
                pts = _parse_kml_coord_text(coord_el.text)
                if not pts:
                    continue
                idx += 1
                name_el = next((el for el in pm if el.tag.endswith("name")), None)
                nid = (name_el.text.strip() if name_el is not None and name_el.text else "") or f"J{idx}"
                lon, lat, alt = pts[0]
                raw_nodes.append({"id": nid, "x": lon, "y": lat, "weight": 0.0, "elev_m": alt})
        else:
            raise ValueError(f"Unsupported GIS nodes file format '{suf}'. Use .csv, .geojson, .kml, or .kmz.")

    if not raw_nodes:
        return []

    treat_wgs84 = (
        explicit_wgs84
        if explicit_wgs84 is not None
        else _looks_like_wgs84_coords([(n["x"], n["y"]) for n in raw_nodes])
    )
    projected: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    for n in raw_nodes:
        if n["id"] in seen_ids:
            raise ValueError(f"Duplicate node ID '{n['id']}' in GIS nodes input.")
        if n["weight"] < 0:
            raise ValueError(f"Negative demand weight ({n['weight']}) on GIS node '{n['id']}'.")
        seen_ids.add(n["id"])
        px, py = _maybe_project_xy(n["x"], n["y"], epsg_code, treat_wgs84)
        projected.append({
            "id": n["id"],
            "x": px,
            "y": py,
            "weight": n["weight"],
            "elev_m": n["elev_m"],
            "boundary_clipped": bool(n.get("boundary_clipped", False)),
            "external_loop_connected": bool(n.get("external_loop_connected", False)),
        })
    return projected


def load_gis_links(
    links_source: Any,
    epsg_code: int,
    config_base_dir: Optional[Path] = None,
    input_coords_are_wgs84: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """Load candidate street / pipe alignments from GeoJSON, CSV, KML/KMZ, or an inline list."""
    if links_source is None:
        return []

    raw_links: List[Dict[str, Any]] = []
    explicit_wgs84: Optional[bool] = input_coords_are_wgs84

    if isinstance(links_source, list):
        for idx, item in enumerate(links_source):
            if not isinstance(item, dict):
                raise ValueError(f"Inline GIS link entry [{idx}] must be a mapping.")
            lid = str(item.get("id") or item.get("link_id") or item.get("pipe_id") or f"P{idx + 1}").strip()
            coords_raw = item.get("coords") or item.get("geometry") or []
            if isinstance(coords_raw, str):
                coords = _parse_wkt_linestring(coords_raw)
            else:
                coords = [(float(pt[0]), float(pt[1])) for pt in coords_raw if len(pt) >= 2]
            raw_links.append({
                "id": lid,
                "from_node": str(item.get("from_node") or item.get("node1") or "").strip() or None,
                "to_node": str(item.get("to_node") or item.get("node2") or "").strip() or None,
                "coords": coords,
                "material": str(item.get("material") or "").strip() or None,
                "roughness": float(item["roughness"]) if _is_finite_number(item.get("roughness")) else None,
            })
    else:
        path = _resolve_gis_path(links_source, config_base_dir)
        assert path is not None
        suf = path.suffix.lower()

        if suf == ".csv":
            with open(path, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                fmap = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
                id_c = fmap.get("link_id") or fmap.get("pipe_id") or fmap.get("id")
                u_c = fmap.get("from_node") or fmap.get("node1") or fmap.get("u") or fmap.get("start_node")
                v_c = fmap.get("to_node") or fmap.get("node2") or fmap.get("v") or fmap.get("end_node")
                g_c = fmap.get("geometry") or fmap.get("wkt") or fmap.get("coords")
                m_c = fmap.get("material")
                r_c = fmap.get("roughness")
                if not g_c and (not u_c or not v_c):
                    raise ValueError(
                        f"Links CSV '{path.name}' must provide (from_node, to_node) columns and/or a WKT/JSON geometry column."
                    )
                for idx, row in enumerate(reader):
                    lid = str(row.get(id_c, "") if id_c else "").strip() or f"P{idx + 1}"
                    u_id = str(row.get(u_c, "") if u_c else "").strip() or None
                    v_id = str(row.get(v_c, "") if v_c else "").strip() or None
                    coords = _parse_wkt_linestring(row.get(g_c, "")) if g_c else []
                    raw_links.append({
                        "id": lid,
                        "from_node": u_id,
                        "to_node": v_id,
                        "coords": coords,
                        "material": str(row.get(m_c, "")).strip() if m_c and row.get(m_c) else None,
                        "roughness": float(row[r_c]) if (r_c and _is_finite_number(row.get(r_c))) else None,
                    })

        elif suf in {".geojson", ".json"}:
            data = json.loads(path.read_text(encoding="utf-8"))
            feats = data.get("features", [])
            seq = 0
            for feat in feats:
                geom = feat.get("geometry") or {}
                gtype = geom.get("type")
                props = feat.get("properties") or {}
                base_id = str(props.get("link_id") or props.get("pipe_id") or props.get("id") or props.get("name") or "").strip()
                u_id = str(props.get("from_node") or props.get("node1") or "").strip() or None
                v_id = str(props.get("to_node") or props.get("node2") or "").strip() or None
                mat = str(props.get("material") or "").strip() or None
                rough = float(props["roughness"]) if _is_finite_number(props.get("roughness")) else None
                lines: List[List[Any]] = []
                if gtype == "LineString":
                    lines = [geom.get("coordinates") or []]
                elif gtype == "MultiLineString":
                    lines = list(geom.get("coordinates") or [])
                for sub_idx, line in enumerate(lines):
                    pts = [(float(pt[0]), float(pt[1])) for pt in line if len(pt) >= 2]
                    if len(pts) < 2:
                        continue
                    seq += 1
                    lid = f"{base_id}_{sub_idx + 1}" if (base_id and len(lines) > 1) else (base_id or f"P{seq}")
                    raw_links.append({
                        "id": lid,
                        "from_node": u_id if len(lines) == 1 else None,
                        "to_node": v_id if len(lines) == 1 else None,
                        "coords": pts,
                        "material": mat,
                        "roughness": rough,
                        "from_boundary_clipped": bool(props.get("from_boundary_clipped", False)),
                        "to_boundary_clipped": bool(props.get("to_boundary_clipped", False)),
                        "from_external_loop_connected": bool(props.get("from_external_loop_connected", False)),
                        "to_external_loop_connected": bool(props.get("to_external_loop_connected", False)),
                    })

        elif suf in {".kml", ".kmz"}:
            explicit_wgs84 = True
            root = ET.fromstring(_extract_kml_bytes(path))
            seq = 0
            for pm in root.iter():
                if not pm.tag.endswith("Placemark"):
                    continue
                name_el = next((el for el in pm if el.tag.endswith("name")), None)
                base_id = (name_el.text.strip() if name_el is not None and name_el.text else "")
                line_els = [el for el in pm.iter() if el.tag.endswith("LineString")]
                for sub_idx, l_el in enumerate(line_els):
                    coord_el = next((el for el in l_el.iter() if el.tag.endswith("coordinates")), None)
                    if coord_el is None or not (coord_el.text or "").strip():
                        continue
                    pts3 = _parse_kml_coord_text(coord_el.text)
                    if len(pts3) < 2:
                        continue
                    seq += 1
                    lid = f"{base_id}_{sub_idx + 1}" if (base_id and len(line_els) > 1) else (base_id or f"P{seq}")
                    raw_links.append({
                        "id": lid,
                        "from_node": None,
                        "to_node": None,
                        "coords": [(p[0], p[1]) for p in pts3],
                        "material": None,
                        "roughness": None,
                    })
        else:
            raise ValueError(f"Unsupported GIS links file format '{suf}'. Use .geojson, .csv, .kml, or .kmz.")

    if not raw_links:
        return []

    all_pts = [pt for lk in raw_links for pt in lk["coords"]]
    treat_wgs84 = (
        explicit_wgs84
        if explicit_wgs84 is not None
        else _looks_like_wgs84_coords(all_pts)
    )
    out: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    for lk in raw_links:
        if lk["id"] in seen_ids:
            raise ValueError(f"Duplicate link ID '{lk['id']}' in GIS street/link alignment input.")
        seen_ids.add(lk["id"])
        proj_coords = [_maybe_project_xy(x, y, epsg_code, treat_wgs84) for x, y in lk["coords"]]
        out.append({
            "id": lk["id"],
            "from_node": lk["from_node"],
            "to_node": lk["to_node"],
            "coords": proj_coords,
            "material": lk["material"],
            "roughness": lk["roughness"],
            "from_boundary_clipped": bool(lk.get("from_boundary_clipped", False)),
            "to_boundary_clipped": bool(lk.get("to_boundary_clipped", False)),
            "from_external_loop_connected": bool(lk.get("from_external_loop_connected", False)),
            "to_external_loop_connected": bool(lk.get("to_external_loop_connected", False)),
        })
    return out


def apply_gis_overlays(
    cfg: Dict[str, Any],
    model: Dict[str, Any],
    config_base_dir: Optional[Path] = None,
) -> Dict[str, int]:
    """Optionally override junction elevations and pipe lengths from GIS/OSM CSV tables."""
    topo = cfg.get("topology", {})
    counts = {"elevations_updated": 0, "lengths_updated": 0}

    def _resolve(p_str: Optional[str]) -> Optional[Path]:
        if not p_str:
            return None
        p = Path(p_str)
        if p.exists():
            return p
        if config_base_dir and (config_base_dir / p).exists():
            return config_base_dir / p
        raise FileNotFoundError(f"Configured GIS overlay CSV not found: {p_str}")

    elev_csv = _resolve(topo.get("dem_elevations_csv"))
    if elev_csv:
        with open(elev_csv, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                nid = (row.get("node_id") or row.get("ID") or row.get("id") or "").strip()
                val = row.get("elevation_m") or row.get("elev") or row.get("Elevation")
                if nid in model["junctions"] and val is not None:
                    fval = float(val)
                    if not math.isfinite(fval):
                        raise ValueError(f"Non-finite elevation for node '{nid}' in {elev_csv}")
                    model["junctions"][nid]["elev"] = fval
                    counts["elevations_updated"] += 1

    len_csv = _resolve(topo.get("osm_lengths_csv"))
    if len_csv:
        with open(len_csv, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                pid = (row.get("pipe_id") or row.get("ID") or row.get("id") or "").strip()
                val = row.get("length_m") or row.get("length") or row.get("Length")
                if pid in model["pipes"] and val is not None:
                    fval = float(val)
                    if not math.isfinite(fval) or fval <= 0:
                        raise ValueError(f"Invalid non-positive length '{val}' for pipe '{pid}' in {len_csv}")
                    model["pipes"][pid]["length"] = fval
                    counts["lengths_updated"] += 1

    return counts


def _point_in_ring(x: float, y: float, ring: List[List[float]]) -> bool:
    """Exact ray-casting point-in-polygon ring check (zero external geometry deps required)."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        # Boundary inclusion check
        if abs((xj - xi) * (y - yi) - (yj - yi) * (x - xi)) < 1e-6:
            if min(xi, xj) - 1e-6 <= x <= max(xi, xj) + 1e-6 and min(yi, yj) - 1e-6 <= y <= max(yi, yj) + 1e-6:
                return True
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-18) + xi):
            inside = not inside
        j = i
    return inside


def _point_in_geojson_geom(x: float, y: float, geom: Dict[str, Any]) -> bool:
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Polygon":
        if not coords or not _point_in_ring(x, y, coords[0]):
            return False
        for hole in coords[1:]:
            if _point_in_ring(x, y, hole):
                return False
        return True
    if gtype == "MultiPolygon":
        for poly in coords:
            if poly and _point_in_ring(x, y, poly[0]) and not any(_point_in_ring(x, y, h) for h in poly[1:]):
                return True
    return False


def _natural_node_sort_key(nid: str) -> Tuple[str, int, str]:
    m = re.search(r"(\d+)", nid)
    prefix = re.sub(r"\d+", "", nid)
    return (prefix, int(m.group(1)) if m else 0, nid)


def __getattr__(name: str) -> Any:
    if name == "allocate_population_with_provenance":
        from hydraulics.demographics import allocate_population_with_provenance
        return allocate_population_with_provenance
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
