"""
WDS_Package_v2/kmz_exporter.py
==============================
100% location-agnostic Google Earth (.kmz) exporter for completed WDS Studio /
WDS_Package_v2 simulation run directories (Module A Pressurized WDS + Module B
Drainage Collectors).

Reads CRS, coordinates, municipality metadata, single-tank or two-tank supply
topologies, PRVs, pressure zones, distribution pipes, critical facilities, and
Module B drainage reaches dynamically from any completed run directory and
reprojects coordinates to WGS84 (EPSG:4326) for Google Earth visualization.
"""

from __future__ import annotations

import html
import io
import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from pyproj import Transformer

from solvers import parse_epanet_inp
from spatial.discretization import _polyline_len_2d, orient_pipe_vertices, route_polyline_along_street_graph

KML_NS = "http://www.opengis.net/kml/2.2"

_DN_BUCKETS: Tuple[Tuple[float, str, str], ...] = (
    (85.0, "DN80 (<= 85 mm)", "pipe_dn80"),
    (115.0, "DN100 (86-115 mm)", "pipe_dn100"),
    (145.0, "DN125 (116-145 mm)", "pipe_dn125"),
    (185.0, "DN150 (146-185 mm)", "pipe_dn150"),
    (float("inf"), "DN200+ (> 185 mm)", "pipe_dn200"),
)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "Urban_Water").strip()).strip("_")
    return slug or "Urban_Water"


def _load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _resolve_run_file(run_path: Path, *rel_candidates: str) -> Optional[Path]:
    for rel in rel_candidates:
        candidate = run_path / rel
        if candidate.exists():
            return candidate
    return None


def _find_epanet_inp(run_dir: Path) -> Optional[Path]:
    for rel_dir in ("Module_A_WDS/01_EPANET_Models", "01_EPANET_Models"):
        models_dir = run_dir / rel_dir
        if not models_dir.exists():
            continue
        for candidate in ("Remediated_Peak.inp", "Remediated_EPS.inp", "Remediated_Min.inp", "Baseline.inp"):
            p = models_dir / candidate
            if p.exists():
                return p
    return None


def _build_styles_kml(max_zones: int) -> str:
    zone_colors = [
        "ff3b82f6",  # Zone 1
        "ff10b981",  # Zone 2
        "fff59e0b",  # Zone 3
        "ffef4444",  # Zone 4
        "ff8b5cf6",  # Zone 5
        "ff06b6d4",  # Zone 6
        "ffec4899",  # Zone 7
    ]
    lines: List[str] = [
        '    <Style id="style_source"><IconStyle><color>ff00ccff</color><scale>1.25</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/water.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_tank"><IconStyle><color>ff0099ff</color><scale>1.3</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/square.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_pump"><IconStyle><color>ffff00ff</color><scale>1.2</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/triangle.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_prv"><IconStyle><color>ff0000ff</color><scale>1.1</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/triangle.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_critical_poi"><IconStyle><color>ff00ff00</color><scale>1.15</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/star.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_drop_mh"><IconStyle><color>ff0066cc</color><scale>1.0</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/target.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_outfall"><IconStyle><color>ffaa00aa</color><scale>1.2</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/arrow.png</href></Icon></IconStyle></Style>',
        '    <Style id="style_zone_unassigned"><IconStyle><color>ff999999</color><scale>0.8</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon></IconStyle></Style>',
        '    <Style id="pipe_dn80"><LineStyle><color>ffeedd88</color><width>2.0</width></LineStyle></Style>',
        '    <Style id="pipe_dn100"><LineStyle><color>ffffaa33</color><width>2.6</width></LineStyle></Style>',
        '    <Style id="pipe_dn125"><LineStyle><color>ff33ccff</color><width>3.2</width></LineStyle></Style>',
        '    <Style id="pipe_dn150"><LineStyle><color>ff3388ff</color><width>3.8</width></LineStyle></Style>',
        '    <Style id="pipe_dn200"><LineStyle><color>ff2222ee</color><width>4.5</width></LineStyle></Style>',
        '    <Style id="style_adduction_pipe"><LineStyle><color>ffff00aa</color><width>5.0</width></LineStyle></Style>',
        '    <Style id="style_drain_pipe"><LineStyle><color>ffaa8800</color><width>2.4</width></LineStyle></Style>',
        '    <Style id="style_drain_box"><LineStyle><color>ff664400</color><width>3.5</width></LineStyle></Style>',
    ]
    for z in range(1, max(7, max_zones) + 1):
        col = zone_colors[(z - 1) % len(zone_colors)]
        lines.append(
            f'    <Style id="style_zone_{z}"><IconStyle><color>{col}</color><scale>0.85</scale>'
            f'<Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon></IconStyle></Style>'
        )
    return "\n".join(lines)


def _html_card(title: str, rows: List[Tuple[str, str]]) -> str:
    body = "".join(
        f"<tr><td style='padding:2px 8px 2px 0;font-weight:600;color:#334155'>{html.escape(k)}</td>"
        f"<td style='padding:2px 0;color:#0f172a'>{html.escape(v)}</td></tr>"
        for k, v in rows
    )
    return (
        "<div style='font-family:Segoe UI,Arial,sans-serif;font-size:12px;min-width:260px;"
        "max-width:380px;background:#FFFFFF;color:#0F172A;padding:8px;border-radius:6px'>"
        f"<div style='font-weight:700;font-size:13px;margin-bottom:6px;color:#1E3A8A'>{html.escape(title)}</div>"
        f"<table style='border-collapse:collapse'>{body}</table></div>"
    )


def _pm_point(name: str, style_id: str, lon: float, lat: float, desc_html: str) -> str:
    return (
        "      <Placemark>\n"
        f"        <name>{html.escape(name)}</name>\n"
        f"        <description><![CDATA[{desc_html}]]></description>\n"
        f"        <styleUrl>#{style_id}</styleUrl>\n"
        f"        <Point><coordinates>{lon:.7f},{lat:.7f},0</coordinates></Point>\n"
        "      </Placemark>"
    )


def _pm_line(name: str, style_id: str, coords_lonlat: List[Tuple[float, float]], desc_html: str) -> str:
    coord_str = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in coords_lonlat)
    return (
        "      <Placemark>\n"
        f"        <name>{html.escape(name)}</name>\n"
        f"        <description><![CDATA[{desc_html}]]></description>\n"
        f"        <styleUrl>#{style_id}</styleUrl>\n"
        f"        <LineString><tessellate>1</tessellate><coordinates>{coord_str}</coordinates></LineString>\n"
        "      </Placemark>"
    )


def _dn_bucket(diam_mm: float) -> Tuple[str, str]:
    for max_diam, label, style_id in _DN_BUCKETS:
        if diam_mm <= max_diam:
            return label, style_id
    _, label, style_id = _DN_BUCKETS[-1]
    return label, style_id


def build_run_kmz_bytes(run_dir: Path, filename_override: Optional[str] = None) -> Tuple[bytes, str, Dict[str, Any]]:
    """Build an in-memory Google Earth (.kmz) archive from any completed run directory (Mode 1, 2, or 3)."""
    run_path = Path(run_dir).resolve()
    if not run_path.exists():
        raise FileNotFoundError(f"Run directory not found: {run_path}")

    master = _load_json(run_path / "master_summary.json")
    qa_path = _resolve_run_file(
        run_path,
        "Module_A_WDS/04_Report/qa_qc_summary.json",
        "04_Report/qa_qc_summary.json",
    )
    qa = _load_json(qa_path) if qa_path is not None else {}

    cfg_path = _resolve_run_file(
        run_path,
        "Module_A_WDS/00_Engine_and_Config/project_config.yaml",
        "00_Engine_and_Config/project_config.yaml",
    )
    proj_cfg = _load_yaml(cfg_path) if cfg_path is not None else {}

    gis_path = _resolve_run_file(
        run_path,
        "Module_A_WDS/00_Engine_and_Config/gis_synthesis_audit.json",
        "00_Engine_and_Config/gis_synthesis_audit.json",
    )
    gis_audit = _load_json(gis_path) if gis_path is not None else {}

    drain_sum_path = _resolve_run_file(
        run_path,
        "Module_B_Drainage/02_Report/drainage_summary.json",
        "02_Report/drainage_summary.json",
    )
    drain_sum = _load_json(drain_sum_path) if drain_sum_path is not None else {}

    drain_cfg_path = _resolve_run_file(
        run_path,
        "Module_B_Drainage/drainage_config.yaml",
        "drainage_config.yaml",
    )
    drain_cfg = _load_yaml(drain_cfg_path) if drain_cfg_path is not None else {}

    inp_path = _find_epanet_inp(run_path)
    has_wds = inp_path is not None
    has_drainage = bool(drain_sum)
    if not has_wds and not has_drainage:
        raise FileNotFoundError(
            f"No EPANET .inp model or Module B drainage_summary.json found inside {run_path}"
        )
    inp = parse_epanet_inp(inp_path) if inp_path is not None else {}

    proj_meta = (
        qa.get("project")
        or master.get("project")
        or proj_cfg.get("project")
        or drain_sum.get("project")
        or drain_cfg.get("project")
        or {}
    )
    municipality = str(proj_meta.get("municipality") or "Urban Water Network").strip()
    source_crs = str(proj_meta.get("crs_epsg") or "").strip()
    if not source_crs:
        raise ValueError(f"Missing project.crs_epsg in run summaries for {run_path}")

    transformer = Transformer.from_crs(source_crs, "EPSG:4326", always_xy=True)

    def to_wgs84(x: float, y: float) -> Tuple[float, float]:
        lon, lat = transformer.transform(float(x), float(y))
        return float(lon), float(lat)

    coords_utm: Dict[str, Tuple[float, float]] = {
        nid: (float(xy[0]), float(xy[1]))
        for nid, xy in (inp.get("coordinates") or {}).items()
    }
    vertices_utm: Dict[str, List[Tuple[float, float]]] = {
        lid: [(float(pt[0]), float(pt[1])) for pt in pts]
        for lid, pts in (inp.get("vertices") or {}).items()
    }
    junctions = inp.get("junctions") or {}
    pipes = inp.get("pipes") or {}
    valves = inp.get("valves") or {}
    reservoirs = inp.get("reservoirs") or {}

    sizing = qa.get("sizing") or {}
    trans_meta = sizing.get("source_to_tank_transmission") if isinstance(sizing.get("source_to_tank_transmission"), dict) else (
        gis_audit.get("source_to_tank_transmission") if isinstance(gis_audit.get("source_to_tank_transmission"), dict) else {}
    )
    two_tank = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else {}
    two_tank_enabled = bool(two_tank.get("enabled"))
    gross_vol = float(sizing.get("gross_tank_vol_m3") or sizing.get("v_tot_m3") or 0.0)
    tank_h_min = float(sizing.get("tank_h_min_m") or 0.0)

    # Pre-index street distribution junctions and oriented pipes for street-aligned routing
    _aux_suffixes = ("_V", "_DS_V", "_V0", "_V1", "_V2")
    _trans_pipe_ids = {"P_TRANS", "P_TRANS_IN", "P_ADDUCTION", "P_ADDUCTION_IN", "P_IN"}
    _trans_vault_nodes = {"INFLOW_NODE", "P_TRANS_V0", "P_TRANS_V1", "P_TRANS_V2", "P_ADDUCTION_V0", "P_ADDUCTION_V1", "P_ADDUCTION_V2"}
    street_nodes_utm: Dict[str, Tuple[float, float]] = {
        nid: coords_utm[nid]
        for nid in junctions
        if nid in coords_utm and not str(nid).endswith(_aux_suffixes) and str(nid) != "INFLOW_NODE"
    }
    routing_nodes_utm: Dict[str, Tuple[float, float]] = {
        nid: coords_utm[nid]
        for nid in junctions
        if nid in coords_utm and str(nid) not in _trans_vault_nodes
    }
    routing_links_utm: List[Dict[str, Any]] = []
    direct_pipe_poly: Dict[Tuple[str, str], List[Tuple[float, float]]] = {}
    for pid, pmeta in pipes.items():
        if pid in _trans_pipe_ids:
            continue
        n1, n2 = str(pmeta.get("node1") or ""), str(pmeta.get("node2") or "")
        if n1 in routing_nodes_utm and n2 in routing_nodes_utm and n1 != n2:
            ov = orient_pipe_vertices(coords_utm[n1], coords_utm[n2], vertices_utm.get(pid) or [])
            poly_uv = [coords_utm[n1]] + ov + [coords_utm[n2]]
            routing_links_utm.append({
                "id": pid,
                "from_node": n1,
                "to_node": n2,
                "coords": poly_uv,
            })
            direct_pipe_poly[(n1, n2)] = poly_uv
            direct_pipe_poly[(n2, n1)] = list(reversed(poly_uv))
    for vid, vmeta in valves.items():
        if vid in {"FCV_TRANS", "FCV_ADDUCTION"}:
            continue
        vn1, vn2 = str(vmeta.get("node1") or ""), str(vmeta.get("node2") or "")
        if vn1 in routing_nodes_utm and vn2 in routing_nodes_utm and vn1 != vn2:
            routing_links_utm.append({
                "id": vid,
                "from_node": vn1,
                "to_node": vn2,
                "coords": [coords_utm[vn1], coords_utm[vn2]],
            })

    all_lons_lats: List[Tuple[float, float]] = []
    folders_kml: List[str] = []

    def track_ll(lon: float, lat: float) -> Tuple[float, float]:
        all_lons_lats.append((lon, lat))
        return lon, lat

    sources_count = 0
    tanks_count = 0
    adduction_count = 0
    prvs_count = 0
    zones_count = 0
    total_junctions_exported = 0
    pipes_exported = 0

    if has_wds:
        # ------------------------------------------------------------------
        # 1. Sources & Storage Tanks (Single-Tank vs Two-Tank Supply Chain)
        # ------------------------------------------------------------------
        if two_tank_enabled:
            sp_id = str(two_tank.get("spring_tank_id") or "T_SPRING")
            sp_x = float(two_tank.get("spring_x") or 0.0)
            sp_y = float(two_tank.get("spring_y") or 0.0)
            sp_z = float(two_tank.get("spring_elev_m") or 0.0)
            sp_q = float(two_tank.get("q_adduction_lps") or 0.0)
            sp_lon, sp_lat = track_ll(*to_wgs84(sp_x, sp_y))
            sp_pm = _pm_point(
                f"Spring Tank {sp_id} (z={sp_z:.2f} m, Q={sp_q:.2f} L/s)",
                "style_source",
                sp_lon,
                sp_lat,
                _html_card(
                    f"Spring Collection Tank {sp_id}",
                    [
                        ("Ground / Invert", f"{sp_z:.2f} m a.s.l."),
                        ("Spring Inflow", f"{sp_q:.2f} L/s"),
                        ("UTM Coordinates", f"({sp_x:.2f}, {sp_y:.2f})"),
                    ],
                ),
            )
            folders_kml.append(f"    <Folder>\n      <name>1. Spring Collection Tank (1)</name>\n{sp_pm}\n    </Folder>")
            sources_count = 1

            # 1b. Transmission Adduction Pipeline
            add_id = str(two_tank.get("adduction_pipe_id") or "P_ADDUCTION")
            hx = float(two_tank.get("head_x") or 0.0)
            hy = float(two_tank.get("head_y") or 0.0)
            dn_mm = float(two_tank.get("dn_mm") or 0.0)
            add_len = float(two_tank.get("adduction_length_m") or 0.0)
            tmode = str(two_tank.get("transmission_mode") or "gravity").upper()
            raw_verts = [(sp_x, sp_y)] + [
                (float(v[0]), float(v[1])) for v in (two_tank.get("adduction_vertices") or [])
            ] + [(hx, hy)]
            add_ll = [track_ll(*to_wgs84(vx, vy)) for vx, vy in raw_verts]
            add_pm = _pm_line(
                f"{add_id} (DN{dn_mm:.0f}, L={add_len:.0f} m, {tmode})",
                "style_adduction_pipe",
                add_ll,
                _html_card(
                    f"Transmission Adduction {add_id}",
                    [
                        ("Nominal Diameter", f"DN{dn_mm:.0f} ({two_tank.get('material', '')})"),
                        ("Length", f"{add_len:.1f} m"),
                        ("Mode", tmode),
                        ("Flow", f"{sp_q:.2f} L/s"),
                    ],
                ),
            )
            folders_kml.append(f"    <Folder>\n      <name>1b. Transmission Adduction Pipeline (1)</name>\n{add_pm}\n    </Folder>")
            adduction_count = 1

            # 2. Municipal Head / Balancing Tank
            hd_id = str(two_tank.get("head_tank_id") or "T_HEAD")
            hd_z = float(two_tank.get("head_z_min_m") or 0.0)
            hd_lon, hd_lat = track_ll(*to_wgs84(hx, hy))
            hd_pm = _pm_point(
                f"Tank {hd_id} (z_min={hd_z:.2f} m, V={gross_vol:,.0f} m\u00b3)",
                "style_tank",
                hd_lon,
                hd_lat,
                _html_card(
                    f"Municipal Head Tank {hd_id}",
                    [
                        ("Floor z_min", f"{hd_z:.2f} m a.s.l."),
                        ("Gross Volume", f"{gross_vol:,.1f} m\u00b3"),
                        ("Usable Depth h_min", f"{tank_h_min:.2f} m"),
                    ],
                ),
            )
            folders_kml.append(f"    <Folder>\n      <name>2. Municipal Head / Balancing Tank (1)</name>\n{hd_pm}\n    </Folder>")
            tanks_count = 1
        else:
            # Single-tank / standard mode
            src_list = list(gis_audit.get("sources") or [])
            if not src_list:
                for rid, rmeta in reservoirs.items():
                    if rid in coords_utm:
                        rx, ry = coords_utm[rid]
                        src_list.append({
                            "id": rid,
                            "x": rx,
                            "y": ry,
                            "ground_elev_m": float(rmeta.get("head") or 0.0),
                        })
            src_pms: List[str] = []
            for s_item in src_list:
                sid = str(s_item.get("id") or "R1")
                sx = float(s_item.get("x") if s_item.get("x") is not None else coords_utm.get(sid, (0.0, 0.0))[0])
                sy = float(s_item.get("y") if s_item.get("y") is not None else coords_utm.get(sid, (0.0, 0.0))[1])
                sz = float(s_item.get("ground_elev_m") if s_item.get("ground_elev_m") is not None else s_item.get("elev_m") or 0.0)
                lon, lat = track_ll(*to_wgs84(sx, sy))
                src_pms.append(
                    _pm_point(
                        f"Spring Tank / Source {sid} (z={sz:.2f} m)",
                        "style_source",
                        lon,
                        lat,
                        _html_card(
                            f"Spring Tank / Source {sid}",
                            [
                                ("Ground Elevation", f"{sz:.2f} m a.s.l."),
                                ("UTM Coordinates", f"({sx:.2f}, {sy:.2f})"),
                            ],
                        ),
                    )
                )
            sources_count = len(src_pms)
            folders_kml.append(
                f"    <Folder>\n      <name>1. Springs &amp; Sources ({sources_count})</name>\n" + "\n".join(src_pms) + "\n    </Folder>"
            )

            tank_site = gis_audit.get("tank_site") if isinstance(gis_audit.get("tank_site"), dict) else {}
            tank_pms: List[str] = []
            if tank_site and tank_site.get("x") is not None and tank_site.get("y") is not None:
                tid = str(tank_site.get("id") or "T1")
                tx, ty = float(tank_site["x"]), float(tank_site["y"])
                tz = float(tank_site.get("z_min_m") or tank_site.get("dem_elev_m") or 0.0)
                tlon, tlat = track_ll(*to_wgs84(tx, ty))
                tank_pms.append(
                    _pm_point(
                        f"Head / Balancing Tank {tid} (z_min={tz:.2f} m, V={gross_vol:,.0f} m\u00b3)",
                        "style_tank",
                        tlon,
                        tlat,
                        _html_card(
                            f"Head / Balancing Tank {tid}",
                            [
                                ("Floor z_min", f"{tz:.2f} m a.s.l."),
                                ("Gross Volume", f"{gross_vol:,.1f} m\u00b3"),
                                ("Dead Depth h_min", f"{tank_h_min:.2f} m"),
                            ],
                        ),
                    )
                )
            elif inp.get("tanks"):
                for tid, tmeta in (inp.get("tanks") or {}).items():
                    if tid in coords_utm:
                        tx, ty = coords_utm[tid]
                        tz = float(tmeta.get("elev") or 0.0)
                        tlon, tlat = track_ll(*to_wgs84(tx, ty))
                        tank_pms.append(
                            _pm_point(
                                f"Head / Balancing Tank {tid} (z_min={tz:.2f} m, V={gross_vol:,.0f} m\u00b3)",
                                "style_tank",
                                tlon,
                                tlat,
                                _html_card(f"Head / Balancing Tank {tid}", [("Floor z_min", f"{tz:.2f} m"), ("Gross Volume", f"{gross_vol:,.1f} m\u00b3")]),
                            )
                        )
            tanks_count = len(tank_pms)
            folders_kml.append(
                f"    <Folder>\n      <name>2. Balancing Tank ({tanks_count})</name>\n" + "\n".join(tank_pms) + "\n    </Folder>"
            )

            # 1b. Explicit Source R1 -> Head Tank T1 Transmission & Tank -> Network Feed (never leave T1 floating)
            trans_pms: List[str] = []
            if src_list and (tank_site or inp.get("tanks")):
                s0 = src_list[0]
                sid0 = str(s0.get("id") or "R1")
                sx0 = float(s0.get("x") if s0.get("x") is not None else coords_utm.get(sid0, (0.0, 0.0))[0])
                sy0 = float(s0.get("y") if s0.get("y") is not None else coords_utm.get(sid0, (0.0, 0.0))[1])
                sz0 = float(s0.get("ground_elev_m") if s0.get("ground_elev_m") is not None else s0.get("elev_m") or 0.0)
                if tank_site and tank_site.get("x") is not None and tank_site.get("y") is not None:
                    tid0 = str(tank_site.get("id") or "T1")
                    tx0, ty0 = float(tank_site["x"]), float(tank_site["y"])
                    tz0 = float(tank_site.get("z_min_m") or tank_site.get("dem_elev_m") or 0.0)
                else:
                    tid0, tmeta0 = next(iter((inp.get("tanks") or {}).items()))
                    tx0, ty0 = coords_utm.get(tid0, (sx0, sy0))
                    tz0 = float(tmeta0.get("elev") or 0.0)

                if "P_TRANS" in pipes:
                    pt_meta = pipes["P_TRANS"]
                    pn1, pn2 = str(pt_meta.get("node1") or ""), str(pt_meta.get("node2") or "")
                    if pn1 in coords_utm and pn2 in coords_utm:
                        ov_t = orient_pipe_vertices(coords_utm[pn1], coords_utm[pn2], vertices_utm.get("P_TRANS") or [])
                        poly_t = [(sx0, sy0)] + ov_t + [(tx0, ty0)] if pn1 != sid0 or pn2 != tid0 else [coords_utm[pn1]] + ov_t + [coords_utm[pn2]]
                    else:
                        poly_t = [(sx0, sy0), (tx0, ty0)]
                    dn_t = float(pt_meta.get("diameter") or (trans_meta.get("dn_mm") if trans_meta else 0.0) or 0.0)
                    len_t = float(pt_meta.get("length") or _polyline_len_2d(poly_t))
                elif trans_meta and trans_meta.get("source_xy") and trans_meta.get("tank_xy"):
                    t_vs = [(float(v[0]), float(v[1])) for v in (trans_meta.get("vertices") or [])]
                    if t_vs:
                        poly_t = [(sx0, sy0)] + orient_pipe_vertices((sx0, sy0), (tx0, ty0), t_vs) + [(tx0, ty0)]
                    elif routing_nodes_utm and routing_links_utm and math.hypot(tx0 - sx0, ty0 - sy0) > 1.0:
                        poly_t = route_polyline_along_street_graph((sx0, sy0), (tx0, ty0), routing_nodes_utm, routing_links_utm)
                    else:
                        poly_t = [(sx0, sy0), (tx0, ty0)]
                    dn_t = float(trans_meta.get("dn_mm") or 0.0)
                    len_t = float(trans_meta.get("length_m") or _polyline_len_2d(poly_t))
                else:
                    if routing_nodes_utm and routing_links_utm and math.hypot(tx0 - sx0, ty0 - sy0) > 1.0:
                        poly_t = route_polyline_along_street_graph((sx0, sy0), (tx0, ty0), routing_nodes_utm, routing_links_utm)
                    else:
                        poly_t = [(sx0, sy0), (tx0, ty0)]
                    p1_id_cfg = str((proj_cfg.get("topology") or {}).get("primary_feed_pipe_id") or "")
                    dn_t = float((pipes.get(p1_id_cfg) or {}).get("diameter") or 200.0)
                    len_t = math.hypot(_polyline_len_2d(poly_t), tz0 - sz0)

                if trans_meta and trans_meta.get("transmission_mode"):
                    tmode_lbl = str(trans_meta["transmission_mode"]).upper()
                    pump_req = bool(trans_meta.get("pump_required", False))
                    h_pump_val = float(trans_meta.get("pump_head_m") or 0.0)
                else:
                    h_t_top = tz0 + float((proj_cfg.get("source_and_storage") or {}).get("tank_h_max_m") or 4.0)
                    pump_req = ("PUMP_TRANS" in (inp.get("pumps") or {})) or (sz0 + 1.5 < h_t_top)
                    tmode_lbl = "PUMPED" if pump_req else "GRAVITY"
                    h_pump_val = max(0.0, round(h_t_top - (sz0 + 1.5), 2)) if pump_req else 0.0

                q_trans_val = float((trans_meta or {}).get("q_in_lps") or sizing.get("q_in_lps") or sizing.get("q_avg_lps") or 0.0)
                mode_tag = f"PUMPED H_pump={h_pump_val:.1f} m" if pump_req else "GRAVITY"
                trans_ll = [track_ll(*to_wgs84(vx, vy)) for vx, vy in poly_t]
                trans_pms.append(
                    _pm_line(
                        f"P_TRANS: {sid0} -> {tid0} (DN{dn_t:.0f}, L={len_t:.0f} m, {mode_tag})",
                        "style_adduction_pipe",
                        trans_ll,
                        _html_card(
                            f"Transmission Line {sid0} -> {tid0}",
                            [
                                ("Chain", f"Spring Tank ({sid0}) -> Head Tank ({tid0})"),
                                ("From / To", f"{sid0} (z={sz0:.2f} m) -> {tid0} (z_min={tz0:.2f} m)"),
                                ("Mode", tmode_lbl),
                                ("Required Pump Head", f"{h_pump_val:.2f} m" if pump_req else "0.00 m (Gravity)"),
                                ("Diameter", f"DN{dn_t:.0f}"),
                                ("Length", f"{len_t:.1f} m"),
                                ("Design Flow Q_g", f"{q_trans_val:.2f} L/s"),
                            ],
                        ),
                    )
                )
                if pump_req:
                    pmp_xy = poly_t[min(1, len(poly_t) - 1)] if len(poly_t) >= 2 else (sx0, sy0)
                    pmp_lon, pmp_lat = track_ll(*to_wgs84(pmp_xy[0], pmp_xy[1]))
                    trans_pms.append(
                        _pm_point(
                            f"PUMP_TRANS ({sid0} -> {tid0}, H={h_pump_val:.1f} m)",
                            "style_pump",
                            pmp_lon,
                            pmp_lat,
                            _html_card(
                                f"Lifting Pump Station ({sid0} -> {tid0})",
                                [
                                    ("Source z_R1", f"{sz0:.2f} m a.s.l."),
                                    ("Tank Floor z_T1", f"{tz0:.2f} m a.s.l."),
                                    ("Required Head H_pump", f"{h_pump_val:.2f} m"),
                                    ("Flow Q_g", f"{q_trans_val:.2f} L/s"),
                                ],
                            ),
                        )
                    )

                # Ensure Head Tank has an explicit connecting feed line into the street network even on archived runs
                tank_has_net_pipe = any(
                    (str(pm.get("node1")) == tid0 and str(pm.get("node2")) in street_nodes_utm)
                    or (str(pm.get("node2")) == tid0 and str(pm.get("node1")) in street_nodes_utm)
                    or (
                        str(pm.get("node1")) == tid0
                        and str(pm.get("node2", "")).endswith(_aux_suffixes)
                        and not str(pm.get("node2", "")).startswith("P_TRANS")
                    )
                    for pm in pipes.values()
                )
                if not tank_has_net_pipe and street_nodes_utm:
                    entry_j = min(
                        street_nodes_utm,
                        key=lambda n: math.hypot(street_nodes_utm[n][0] - tx0, street_nodes_utm[n][1] - ty0),
                    )
                    feed_poly = (
                        route_polyline_along_street_graph((tx0, ty0), street_nodes_utm[entry_j], routing_nodes_utm, routing_links_utm)
                        if routing_links_utm
                        else [(tx0, ty0), street_nodes_utm[entry_j]]
                    )
                    feed_ll = [track_ll(*to_wgs84(fx, fy)) for fx, fy in feed_poly]
                    feed_len = _polyline_len_2d(feed_poly)
                    trans_pms.append(
                        _pm_line(
                            f"P_FEED_TANK: {tid0} -> {entry_j} (L={feed_len:.0f} m)",
                            "pipe_dn200",
                            feed_ll,
                            _html_card(
                                f"Head Tank Feed {tid0} -> {entry_j}",
                                [
                                    ("Tank", tid0),
                                    ("Network Entry Junction", entry_j),
                                    ("Length", f"{feed_len:.1f} m"),
                                ],
                            ),
                        )
                    )

            adduction_count = len([pm for pm in trans_pms if "<LineString>" in pm])
            if trans_pms:
                folders_kml.append(
                    f"    <Folder>\n      <name>1b. Source -&gt; Head Tank Transmission Line ({adduction_count})</name>\n"
                    + "\n".join(trans_pms)
                    + "\n    </Folder>"
                )

        # ------------------------------------------------------------------
        # 3. Pressure Reducing Valves (PRVs)
        # ------------------------------------------------------------------
        zoning = qa.get("zoning_summary") or {}
        prvs_list = list(zoning.get("prvs") or [])
        prv_pms: List[str] = []
        for prv in prvs_list:
            pid = str(prv.get("id") or "PRV")
            pset = float(prv.get("setting_m") or 0.0)
            dummy_id = str(prv.get("dummy_node") or "")
            up_id = str(prv.get("upstream_node") or "")
            dn_id = str(prv.get("downstream_node") or "")
            if dummy_id in coords_utm:
                px, py = coords_utm[dummy_id]
            elif up_id in coords_utm and dn_id in coords_utm:
                px = 0.5 * (coords_utm[up_id][0] + coords_utm[dn_id][0])
                py = 0.5 * (coords_utm[up_id][1] + coords_utm[dn_id][1])
            elif dn_id in coords_utm:
                px, py = coords_utm[dn_id]
            else:
                continue
            lon, lat = track_ll(*to_wgs84(px, py))
            prv_pms.append(
                _pm_point(
                    f"{pid} (P_set={pset:.2f} m)",
                    "style_prv",
                    lon,
                    lat,
                    _html_card(
                        pid,
                        [
                            ("Setpoint", f"{pset:.2f} m"),
                            ("Pipe", str(prv.get("pipe_id") or "")),
                            ("Diameter", f"{prv.get('diameter_mm', '')} mm"),
                            ("Span", f"{up_id} -> {dn_id}"),
                        ],
                    ),
                )
            )
        prvs_count = len(prv_pms)
        folders_kml.append(
            f"    <Folder>\n      <name>3. Pressure Reducing Valves ({prvs_count} PRVs)</name>\n" + "\n".join(prv_pms) + "\n    </Folder>"
        )

        # ------------------------------------------------------------------
        # 4. Junctions by Pressure Zone
        # ------------------------------------------------------------------
        zones_list = list(zoning.get("zones") or [])
        loop_audit_raw = zoning.get("loop_audit") or (qa.get("zoning_audit") or {}).get("loop_audit") or {}
        loop_zones = {
            int(lz.get("zone_index", li)): lz
            for li, lz in enumerate(loop_audit_raw.get("zones") or [], 1)
        }
        zone_subfolders: List[str] = []
        assigned_juncs: set[str] = set()
        total_junctions_exported = 0

        for z_idx, zinfo in enumerate(zones_list, 1):
            zname = str(zinfo.get("name") or f"Zone {z_idx}")
            z_loops = loop_zones.get(z_idx, {}).get("num_loops")
            zjuncs = [
                j for j in (zinfo.get("junctions") or [])
                if j in coords_utm and not str(j).endswith(_aux_suffixes) and str(j) != "INFLOW_NODE"
            ]
            style_id = f"style_zone_{z_idx}"
            j_pms: List[str] = []
            for jid in zjuncs:
                assigned_juncs.add(jid)
                jx, jy = coords_utm[jid]
                jz = float((junctions.get(jid) or {}).get("elev") or 0.0)
                jdem = float((junctions.get(jid) or {}).get("demand") or 0.0)
                lon, lat = track_ll(*to_wgs84(jx, jy))
                card_rows = [
                    ("Zone", zname),
                    ("Elevation", f"{jz:.2f} m"),
                    ("Base Demand", f"{jdem:.4f} L/s"),
                ]
                if z_loops is not None:
                    card_rows.append(("Zone Closed Loops", str(int(z_loops))))
                j_pms.append(
                    _pm_point(
                        jid,
                        style_id,
                        lon,
                        lat,
                        _html_card(
                            f"Junction {jid}",
                            card_rows,
                        ),
                    )
                )
            total_junctions_exported += len(j_pms)
            loop_lbl = f", {int(z_loops)} loops" if z_loops is not None else ""
            zone_subfolders.append(
                f"      <Folder>\n        <name>{html.escape(zname)} ({len(j_pms)} junctions{loop_lbl})</name>\n"
                + "\n".join(j_pms)
                + "\n      </Folder>"
            )

        unassigned = [
            jid for jid in junctions
            if jid not in assigned_juncs and jid in coords_utm and not str(jid).endswith(_aux_suffixes) and str(jid) != "INFLOW_NODE"
        ]
        if unassigned or not zones_list:
            u_pms: List[str] = []
            for jid in unassigned:
                jx, jy = coords_utm[jid]
                jz = float((junctions.get(jid) or {}).get("elev") or 0.0)
                lon, lat = track_ll(*to_wgs84(jx, jy))
                u_pms.append(
                    _pm_point(
                        jid,
                        "style_zone_unassigned",
                        lon,
                        lat,
                        _html_card(f"Junction {jid}", [("Elevation", f"{jz:.2f} m")]),
                    )
                )
            total_junctions_exported += len(u_pms)
            if u_pms:
                zone_subfolders.append(
                    f"      <Folder>\n        <name>Unassigned ({len(u_pms)} junctions)</name>\n"
                    + "\n".join(u_pms)
                    + "\n      </Folder>"
                )

        zones_count = len(zones_list)
        folders_kml.append(
            f"    <Folder>\n      <name>4. Junctions by Pressure Zone ({zones_count} Zones, {total_junctions_exported} Nodes)</name>\n"
            + "\n".join(zone_subfolders)
            + "\n    </Folder>"
        )

        # ------------------------------------------------------------------
        # 5. Distribution Pipes (grouped by DN)
        # ------------------------------------------------------------------
        bucket_order = [label for _, label, _ in _DN_BUCKETS]
        pipe_buckets: Dict[str, List[str]] = {b: [] for b in bucket_order}
        pipes_exported = 0
        for pid, pmeta in pipes.items():
            if pid in _trans_pipe_ids:
                continue
            n1 = str(pmeta.get("node1") or "")
            n2 = str(pmeta.get("node2") or "")
            if n1 not in coords_utm or n2 not in coords_utm:
                continue
            ov_p = orient_pipe_vertices(coords_utm[n1], coords_utm[n2], vertices_utm.get(pid, []))
            pts_utm = [coords_utm[n1]] + ov_p + [coords_utm[n2]]
            pts_ll = [track_ll(*to_wgs84(px, py)) for px, py in pts_utm]
            diam = float(pmeta.get("diameter") or 0.0)
            plen = float(pmeta.get("length") or 0.0)
            b_label, b_style = _dn_bucket(diam)
            pipe_buckets[b_label].append(
                _pm_line(
                    f"{pid} (D={diam:.0f} mm, L={plen:.0f} m)",
                    b_style,
                    pts_ll,
                    _html_card(
                        f"Pipe {pid}",
                        [
                            ("Diameter", f"{diam:.1f} mm"),
                            ("Length", f"{plen:.1f} m"),
                            ("Nodes", f"{n1} -> {n2}"),
                        ],
                    ),
                )
            )
            pipes_exported += 1

        pipe_subfolders = [
            f"      <Folder>\n        <name>{html.escape(b_lbl)} ({len(pipe_buckets[b_lbl])} pipes)</name>\n"
            + "\n".join(pipe_buckets[b_lbl])
            + "\n      </Folder>"
            for b_lbl in bucket_order
            if pipe_buckets[b_lbl]
        ]
        folders_kml.append(
            f"    <Folder>\n      <name>5. Distribution Pipes ({pipes_exported} Pipes by Diameter)</name>\n"
            + "\n".join(pipe_subfolders)
            + "\n    </Folder>"
        )

    # ------------------------------------------------------------------
    # 6. Critical Facilities (POIs)
    # ------------------------------------------------------------------
    cf_prov = (master.get("data_provenance") or {}).get("critical_facilities") or {}
    cf_assets = list(cf_prov.get("assets") or (proj_cfg.get("network") or {}).get("critical_facilities") or [])
    cf_pms: List[str] = []
    for cf in cf_assets:
        cname = str(cf.get("name") or cf.get("amenity_type") or "Critical Facility")
        nid = str(cf.get("node_id") or "")
        cx = cf.get("x_utm") if cf.get("x_utm") is not None else cf.get("x")
        cy = cf.get("y_utm") if cf.get("y_utm") is not None else cf.get("y")
        if (cx is None or cy is None) and nid in coords_utm:
            cx, cy = coords_utm[nid]
        if cx is None or cy is None:
            continue
        lon, lat = track_ll(*to_wgs84(float(cx), float(cy)))
        label = f"{cname} [{nid}]" if nid else cname
        cf_pms.append(
            _pm_point(
                label,
                "style_critical_poi",
                lon,
                lat,
                _html_card(
                    cname,
                    [
                        ("Category", str(cf.get("amenity_type") or "critical")),
                        ("Snapped Node", nid or "N/A"),
                    ],
                ),
            )
        )
    cf_count = len(cf_pms)
    if cf_count > 0:
        folders_kml.append(
            f"    <Folder>\n      <name>6. Critical Facilities ({cf_count} POIs)</name>\n" + "\n".join(cf_pms) + "\n    </Folder>"
        )

    # ------------------------------------------------------------------
    # 7. Module B Drainage Collectors (Optional)
    # ------------------------------------------------------------------
    drain_reaches_count = 0
    drain_drop_count = 0
    if has_drainage:
        solved = drain_sum.get("solved") or {}
        d_nodes = solved.get("nodes") or {}
        d_reaches = list(solved.get("reaches") or [])
        d_drops = list(solved.get("drop_manholes") or [])
        d_outfalls = solved.get("outfall_summary") or {}

        def _node_xy(nid: str) -> Optional[Tuple[float, float]]:
            nmeta = d_nodes.get(nid) if isinstance(d_nodes, dict) else None
            if isinstance(nmeta, dict) and nmeta.get("x") is not None and nmeta.get("y") is not None:
                return float(nmeta["x"]), float(nmeta["y"])
            return coords_utm.get(nid)

        conduit_pms: List[str] = []
        for rch in d_reaches:
            rid = str(rch.get("reach_id") or "C")
            u_id = str(rch.get("node_from") or "")
            v_id = str(rch.get("node_to") or "")
            xy_u = _node_xy(u_id)
            xy_v = _node_xy(v_id)
            raw_rch_coords = rch.get("coords")
            if isinstance(raw_rch_coords, list) and len(raw_rch_coords) >= 2:
                pts_utm_r = [(float(pt[0]), float(pt[1])) for pt in raw_rch_coords]
            elif xy_u is None or xy_v is None:
                continue
            elif (u_id, v_id) in direct_pipe_poly:
                pts_utm_r = direct_pipe_poly[(u_id, v_id)]
            elif routing_nodes_utm and routing_links_utm:
                pts_utm_r = route_polyline_along_street_graph(xy_u, xy_v, routing_nodes_utm, routing_links_utm)
            else:
                pts_utm_r = [xy_u, xy_v]
            pts_ll = [track_ll(*to_wgs84(px, py)) for px, py in pts_utm_r]
            clabel = str(rch.get("conduit_label") or f"DN{float(rch.get('di_mm') or 0):.0f}")
            shape = str(rch.get("shape") or "circular").lower()
            cstyle = "style_drain_box" if "box" in shape or "rect" in shape else "style_drain_pipe"
            conduit_pms.append(
                _pm_line(
                    f"{rid} ({clabel})",
                    cstyle,
                    pts_ll,
                    _html_card(
                        f"Drainage Reach {rid}",
                        [
                            ("Conduit", clabel),
                            ("Flow Q_design", f"{float(rch.get('q_design_lps') or 0.0):.2f} L/s"),
                            ("Span", f"{u_id} -> {v_id}"),
                        ],
                    ),
                )
            )
        drain_reaches_count = len(conduit_pms)

        mh_pms: List[str] = []
        for dm in d_drops:
            nid = str(dm.get("node_id") or "")
            xy = _node_xy(nid)
            if xy is None:
                continue
            lon, lat = track_ll(*to_wgs84(*xy))
            mh_pms.append(
                _pm_point(
                    f"Drop MH {nid} (dh={float(dm.get('drop_height_m') or 0.0):.2f} m)",
                    "style_drop_mh",
                    lon,
                    lat,
                    _html_card(f"Drop Manhole {nid}", [("Drop Height", f"{float(dm.get('drop_height_m') or 0.0):.2f} m")]),
                )
            )
        drain_drop_count = len(mh_pms)

        for oid, ometa in d_outfalls.items():
            xy = _node_xy(oid)
            if xy is None:
                continue
            lon, lat = track_ll(*to_wgs84(*xy))
            mh_pms.append(
                _pm_point(
                    f"Outfall {oid} (Q={float(ometa.get('peak_discharge_lps') or 0.0):.1f} L/s)",
                    "style_outfall",
                    lon,
                    lat,
                    _html_card(f"Outfall {oid}", [("Peak Discharge", f"{float(ometa.get('peak_discharge_lps') or 0.0):.2f} L/s")]),
                )
            )

        if conduit_pms or mh_pms:
            d_subfolders = []
            if conduit_pms:
                d_subfolders.append(
                    f"      <Folder>\n        <name>Collector Conduits ({drain_reaches_count})</name>\n"
                    + "\n".join(conduit_pms)
                    + "\n      </Folder>"
                )
            if mh_pms:
                d_subfolders.append(
                    f"      <Folder>\n        <name>Outfall &amp; Drop Manholes ({len(mh_pms)})</name>\n"
                    + "\n".join(mh_pms)
                    + "\n      </Folder>"
                )
            folders_kml.append(
                f"    <Folder>\n      <name>7. Module B Drainage Collectors ({drain_reaches_count} Reaches, {drain_drop_count} Drop MHs)</name>\n"
                + "\n".join(d_subfolders)
                + "\n    </Folder>"
            )

    if all_lons_lats:
        center_lon = sum(pt[0] for pt in all_lons_lats) / len(all_lons_lats)
        center_lat = sum(pt[1] for pt in all_lons_lats) / len(all_lons_lats)
    else:
        center_lon, center_lat = 0.0, 0.0

    doc_title = (
        f"{municipality} — Pressurized WDS & Urban Water Network"
        if has_wds
        else f"{municipality} — Urban Drainage Collector Network"
    )
    kml_text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<kml xmlns="{KML_NS}">\n'
        "  <Document>\n"
        f"    <name>{html.escape(doc_title)}</name>\n"
        f"{_build_styles_kml(zones_count)}\n"
        + "\n".join(folders_kml)
        + "\n  </Document>\n"
        "</kml>\n"
    )

    default_name = (
        f"{_slugify(municipality)}_WDS_Network.kmz"
        if has_wds
        else f"{_slugify(municipality)}_Drainage_Network.kmz"
    )
    out_name = filename_override or default_name
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", kml_text.encode("utf-8"))
    kmz_bytes = buf.getvalue()

    summary: Dict[str, Any] = {
        "filename": out_name,
        "size_bytes": len(kmz_bytes),
        "source_crs": source_crs,
        "target_crs": "EPSG:4326",
        "center_wgs84": (round(center_lat, 7), round(center_lon, 7)),
        "counts": {
            "sources": sources_count,
            "tanks": tanks_count,
            "adduction_pipes": adduction_count,
            "prvs": prvs_count,
            "zones": zones_count,
            "junctions": total_junctions_exported,
            "pipes": pipes_exported,
            "critical_facilities": cf_count,
            "drainage_reaches": drain_reaches_count,
            "drainage_drop_manholes": drain_drop_count,
        },
    }
    return kmz_bytes, out_name, summary


def export_run_to_kmz(
    run_dir: Path,
    out_kmz_path: Optional[Path] = None,
) -> Tuple[Path, Dict[str, Any]]:
    """Export a completed run directory to a Google Earth (.kmz) file on disk."""
    run_path = Path(run_dir).resolve()
    filename_override = Path(out_kmz_path).name if out_kmz_path is not None else None
    kmz_bytes, out_name, summary = build_run_kmz_bytes(run_path, filename_override=filename_override)
    dest = Path(out_kmz_path).resolve() if out_kmz_path is not None else (run_path / out_name).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(kmz_bytes)
    return dest, summary
