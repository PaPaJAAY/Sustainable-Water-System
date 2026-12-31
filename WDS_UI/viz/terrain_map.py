"""Offline Plotly projected-UTM terrain, network, PRV & critical-facility map builder."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import plotly.graph_objects as go


def build_interactive_terrain_plotly_figure(
    model: Optional[Dict[str, Any]],
    siting_res: Optional[Dict[str, Any]],
    dem_cand_pts: List[Dict[str, Any]],
    crs_epsg: str,
    tank_xy_z: Optional[Tuple[float, float, float]] = None,
    sources_list: Optional[List[Dict[str, Any]]] = None,
    outfall_xy_z: Optional[Tuple[float, float, float]] = None,
    auto_acq_result: Optional[Dict[str, Any]] = None,
    title: str = "Interactive UTM Network & DEM Terrain Map (Click Any Node to Pick)",
) -> Optional[go.Figure]:
    """Build a 100% offline Plotly projected-UTM terrain map with clickable junctions, DEM candidates, and asset markers."""
    fig = go.Figure()
    has_any_point = False

    # 1. Pipe / street centerlines
    pipe_x: List[Optional[float]] = []
    pipe_y: List[Optional[float]] = []
    if model and model.get("pipes") and model.get("coordinates"):
        coords = model["coordinates"]
        verts = model.get("vertices") or {}
        for pid, p in model["pipes"].items():
            n1, n2 = str(p["node1"]), str(p["node2"])
            if n1 in coords and n2 in coords:
                c1, c2 = coords[n1], coords[n2]
                mid_v = verts.get(pid) or []
                for pt in [c1] + list(mid_v) + [c2]:
                    pipe_x.append(float(pt[0]))
                    pipe_y.append(float(pt[1]))
                pipe_x.append(None)
                pipe_y.append(None)
    elif isinstance(auto_acq_result, dict) and auto_acq_result.get("links_preview"):
        for lk in auto_acq_result["links_preview"]:
            pts = lk.get("coords")
            if isinstance(pts, list) and len(pts) >= 2:
                for pt in pts:
                    pipe_x.append(float(pt[0]))
                    pipe_y.append(float(pt[1]))
                pipe_x.append(None)
                pipe_y.append(None)
            else:
                pipe_x.extend([float(lk["x1"]), float(lk["x2"]), None])
                pipe_y.extend([float(lk["y1"]), float(lk["y2"]), None])

    if pipe_x:
        fig.add_trace(go.Scatter(
            x=pipe_x,
            y=pipe_y,
            mode="lines",
            line={"color": "#64748B", "width": 2.0},
            name="Network Pipes / Streets",
            hoverinfo="skip",
        ))

    # 2. Discretized network junctions colored by DEM ground elevation z_j
    j_x: List[float] = []
    j_y: List[float] = []
    j_z: List[float] = []
    j_cd: List[List[Any]] = []
    j_txt: List[str] = []
    if model and model.get("junctions") and model.get("coordinates"):
        coords = model["coordinates"]
        for jid, jd in model["junctions"].items():
            if jid in coords:
                xv, yv = float(coords[jid][0]), float(coords[jid][1])
                zv = float(jd["elev"])
                j_x.append(xv)
                j_y.append(yv)
                j_z.append(zv)
                j_cd.append([jid, xv, yv, zv, "junction"])
                j_txt.append(f"<b>{jid}</b><br>Elev z: {zv:.2f} m<br>X: {xv:.1f} m, Y: {yv:.1f} m")
    elif isinstance(auto_acq_result, dict) and auto_acq_result.get("nodes_preview"):
        for nd in auto_acq_result["nodes_preview"]:
            xv, yv, zv = float(nd["x"]), float(nd["y"]), float(nd["elev_m"])
            nid = str(nd["node_id"])
            j_x.append(xv)
            j_y.append(yv)
            j_z.append(zv)
            j_cd.append([nid, xv, yv, zv, "junction"])
            j_txt.append(f"<b>{nid}</b><br>Elev z: {zv:.2f} m<br>X: {xv:.1f} m, Y: {yv:.1f} m")

    if j_x:
        has_any_point = True
        fig.add_trace(go.Scatter(
            x=j_x,
            y=j_y,
            mode="markers",
            name="Network Junctions (DEM z)",
            customdata=j_cd,
            text=j_txt,
            hovertemplate="%{text}<extra></extra>",
            marker={
                "size": 10,
                "color": j_z,
                "colorscale": "Viridis",
                "colorbar": {"title": "Elev z (m)", "thickness": 14, "len": 0.78},
                "line": {"width": 1.0, "color": "#0F172A"},
            },
        ))

    # 3. Valid Reservoir Siting Window Candidates & extra DEM terrain points
    cand_ids = {str(c["node_id"]) for c in ((siting_res or {}).get("candidate_nodes") or [])}
    cand_x, cand_y, cand_cd, cand_txt = [], [], [], []
    dem_x, dem_y, dem_cd, dem_txt = [], [], [], []
    seen_xy: set[Tuple[float, float]] = {(round(a, 1), round(b, 1)) for a, b in zip(j_x, j_y)}

    for c in ((siting_res or {}).get("candidate_nodes") or []):
        if c.get("x") is not None and c.get("y") is not None:
            xv, yv, zv = float(c["x"]), float(c["y"]), float(c["elev_m"])
            nid = str(c["node_id"])
            cand_x.append(xv)
            cand_y.append(yv)
            cand_cd.append([nid, xv, yv, zv, "siting_candidate"])
            cand_txt.append(f"<b>Candidate: {nid}</b><br>DEM z: {zv:.2f} m (Inside Window)<br>X: {xv:.1f}, Y: {yv:.1f}")
            seen_xy.add((round(xv, 1), round(yv, 1)))

    for dp in dem_cand_pts:
        xv, yv, zv = float(dp["x"]), float(dp["y"]), float(dp["elev_m"])
        nid = str(dp["id"])
        if nid in cand_ids or (round(xv, 1), round(yv, 1)) in seen_xy:
            continue
        dem_x.append(xv)
        dem_y.append(yv)
        dem_cd.append([nid, xv, yv, zv, "dem_point"])
        dem_txt.append(f"<b>DEM Point: {nid}</b><br>DEM z: {zv:.2f} m<br>X: {xv:.1f}, Y: {yv:.1f}")

    if dem_x:
        has_any_point = True
        fig.add_trace(go.Scatter(
            x=dem_x,
            y=dem_y,
            mode="markers",
            name="DEM Terrain Samples",
            customdata=dem_cd,
            text=dem_txt,
            hovertemplate="%{text}<extra></extra>",
            marker={"size": 7, "color": "#94A3B8", "symbol": "circle-open", "line": {"width": 1.2, "color": "#475569"}},
        ))

    if cand_x:
        has_any_point = True
        fig.add_trace(go.Scatter(
            x=cand_x,
            y=cand_y,
            mode="markers",
            name="Feasible Siting Window Candidates",
            customdata=cand_cd,
            text=cand_txt,
            hovertemplate="%{text}<extra></extra>",
            marker={"size": 13, "color": "#16A34A", "symbol": "star", "line": {"width": 1.2, "color": "#052E16"}},
        ))

    if not has_any_point:
        return None

    # 4. Existing Asset Markers: Spring / Source, Head Tank (T1), Drainage Outfall
    if sources_list:
        sx, sy, scd, stxt = [], [], [], []
        for s in sources_list:
            if s.get("x") is not None and s.get("y") is not None and not (abs(float(s["x"])) < 1e-6 and abs(float(s["y"])) < 1e-6):
                xv, yv = float(s["x"]), float(s["y"])
                zv = float(s["elev_m"]) if s.get("elev_m") is not None and math.isfinite(float(s["elev_m"])) else 0.0
                sid = str(s.get("id") or "R1")
                sx.append(xv)
                sy.append(yv)
                scd.append([sid, xv, yv, zv, "source"])
                stxt.append(f"<b>Spring / Source ({sid})</b><br>X: {xv:.1f}, Y: {yv:.1f}<br>Elev: {zv:.2f} m")
        if sx:
            fig.add_trace(go.Scatter(
                x=sx,
                y=sy,
                mode="markers",
                name="Spring / Water Source",
                customdata=scd,
                text=stxt,
                hovertemplate="%{text}<extra></extra>",
                marker={"size": 14, "color": "#1D4ED8", "symbol": "square", "line": {"width": 1.5, "color": "#FFFFFF"}},
            ))

    if tank_xy_z is not None and not (abs(tank_xy_z[0]) < 1e-6 and abs(tank_xy_z[1]) < 1e-6):
        tx, ty, tz = float(tank_xy_z[0]), float(tank_xy_z[1]), float(tank_xy_z[2])
        fig.add_trace(go.Scatter(
            x=[tx],
            y=[ty],
            mode="markers",
            name="Head Tank (T1)",
            customdata=[["T1", tx, ty, tz, "tank"]],
            text=[f"<b>Head Tank (T1)</b><br>X: {tx:.1f}, Y: {ty:.1f}<br>z_min: {tz:.2f} m"],
            hovertemplate="%{text}<extra></extra>",
            marker={"size": 16, "color": "#FACC15", "symbol": "diamond", "line": {"width": 1.8, "color": "#0F172A"}},
        ))

    if outfall_xy_z is not None:
        ox, oy, oz = float(outfall_xy_z[0]), float(outfall_xy_z[1]), float(outfall_xy_z[2])
        fig.add_trace(go.Scatter(
            x=[ox],
            y=[oy],
            mode="markers",
            name="Drainage Outfall",
            customdata=[["OUT1", ox, oy, oz, "outfall"]],
            text=[f"<b>Drainage Outfall</b><br>X: {ox:.1f}, Y: {oy:.1f}<br>Elev z: {oz:.2f} m"],
            hovertemplate="%{text}<extra></extra>",
            marker={"size": 15, "color": "#9333EA", "symbol": "triangle-down", "line": {"width": 1.5, "color": "#FFFFFF"}},
        ))

    fig.update_layout(
        title={"text": title, "font": {"size": 14}},
        xaxis={"title": f"Easting X (m, {crs_epsg})", "showgrid": True, "gridcolor": "rgba(148,163,184,0.25)"},
        yaxis={"title": "Northing Y (m)", "showgrid": True, "gridcolor": "rgba(148,163,184,0.25)", "scaleanchor": "x", "scaleratio": 1},
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.26, "xanchor": "left", "x": 0},
        margin={"l": 55, "r": 25, "t": 45, "b": 75},
        height=390,
        clickmode="event+select",
        hovermode="closest",
        template="plotly_white",
    )
    return fig
