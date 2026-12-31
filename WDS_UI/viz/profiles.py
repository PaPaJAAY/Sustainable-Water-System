"""Interactive Plotly longitudinal WDS HGL and Module B trunk sewer profile figures."""
from __future__ import annotations

from typing import Any, Dict, Optional

import plotly.graph_objects as go


def build_wds_hgl_plotly_figure(profile: Dict[str, Any], municipality: str = "") -> Optional[go.Figure]:
    """Build interactive Plotly Longitudinal WDS Critical-Path HGL & Service Envelope chart."""
    stations = profile.get("stations") or []
    if not stations:
        return None
    xs = [s["distance_m"] for s in stations]
    zg = [s["ground_elev_m"] for s in stations]
    h_pk = [s["peak_hgl_m"] for s in stations]
    h_st = [s["static_hgl_m"] for s in stations]
    env_lo = [s["service_min_hgl_m"] for s in stations]
    env_hi = [s["service_max_hgl_m"] for s in stations]
    nids = [s["node_id"] for s in stations]

    fig = go.Figure()
    # Shaded allowable service envelope [z + P_min, z + P_max]
    fig.add_trace(go.Scatter(
        x=xs, y=env_hi, mode="lines",
        line={"color": "#DC2626", "width": 1.3, "dash": "dot"},
        name=f"Max Service Envelope (z + {profile['p_max_m']:.0f} m)",
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=env_lo, mode="lines",
        fill="tonexty", fillcolor="rgba(34,197,94,0.18)",
        line={"color": "#16A34A", "width": 1.3, "dash": "dot"},
        name=f"Min Service Envelope (z + {profile['p_min_m']:.0f} m)",
    ))
    # Ground profile z(x)
    fig.add_trace(go.Scatter(
        x=xs, y=zg, mode="lines+markers",
        fill="tozeroy", fillcolor="rgba(180,145,105,0.22)",
        line={"color": "#78350F", "width": 2.2},
        marker={"size": 6},
        text=[f"{nid} (z={z:.2f} m)" for nid, z in zip(nids, zg)],
        hovertemplate="<b>%{text}</b><br>Station: %{x:.1f} m<extra></extra>",
        name="Ground Elevation z(x)",
    ))
    # Static HGL & Peak-Hour HGL
    fig.add_trace(go.Scatter(
        x=xs, y=h_st, mode="lines+markers",
        line={"color": "#1E3A8A", "width": 2.0, "dash": "dash"},
        marker={"size": 6, "symbol": "triangle-up"},
        name="Static / Min-Demand HGL (H_w,max)",
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=h_pk, mode="lines+markers",
        line={"color": "#0284C7", "width": 2.8},
        marker={"size": 7},
        text=[f"{s['node_id']} | Peak P={s['peak_pressure_m']:.2f} m" for s in stations],
        hovertemplate="<b>%{text}</b><br>Station: %{x:.1f} m<br>Peak HGL: %{y:.2f} m<extra></extra>",
        name="Peak-Hour Piezometric HGL H(x)",
    ))
    for step in profile.get("prv_steps") or []:
        fig.add_vline(x=step["distance_m"], line_width=1.5, line_dash="dashdot", line_color="#D97706")
        fig.add_annotation(
            x=step["distance_m"],
            y=0.5 * (step["upstream_hgl_m"] + step["downstream_hgl_m"]),
            text=f"{step['prv_id']}: -{step['head_drop_m']:.1f} m",
            showarrow=True,
            arrowhead=2,
            ax=36,
            ay=-18,
            font={"size": 11, "color": "#B45309"},
            bgcolor="rgba(254,243,199,0.92)",
        )
    fig.update_layout(
        title={"text": f"{municipality} — WDS Critical-Path Longitudinal HGL ({profile['root_node']} -> {profile['critical_target_node']})", "font": {"size": 14}},
        xaxis_title="Cumulative Distance Along Critical Path (m)",
        yaxis_title="Elevation / Piezometric Head (m a.s.l.)",
        yaxis={"range": [min(zg) - 6.0, max(max(env_hi), max(h_st)) + 5.0]},
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.28, "x": 0},
        margin={"l": 55, "r": 25, "t": 45, "b": 85},
        height=390,
        template="plotly_white",
    )
    return fig


def build_drainage_trunk_plotly_figure(profile: Dict[str, Any], municipality: str = "") -> Optional[go.Figure]:
    """Build interactive Plotly Main Trunk Sewer Longitudinal Profile (ground, invert/crown, drop manholes, SWMM HGL)."""
    stations = profile.get("stations") or []
    manholes = profile.get("manholes") or []
    if not stations:
        return None
    xs = [s["distance_m"] for s in stations]
    zg = [s["ground_elev_m"] for s in stations]
    inv = [s["invert_elev_m"] for s in stations]
    crn = [s["crown_elev_m"] for s in stations]
    sw_hgl = [s["swmm_hgl_m"] for s in stations]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=xs, y=zg, mode="lines+markers",
        line={"color": "#78350F", "width": 2.3},
        name="Ground Surface Elevation",
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=crn, mode="lines",
        line={"color": "#475569", "width": 1.3, "dash": "dash"},
        name="Pipe Crown Profile",
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=inv, mode="lines",
        fill="tonexty", fillcolor="rgba(148,163,184,0.40)",
        line={"color": "#1E293B", "width": 2.0},
        text=[f"{s['reach_id']} ({s['conduit_label']})" for s in stations],
        hovertemplate="<b>%{text}</b><br>Station: %{x:.1f} m<br>Invert: %{y:.2f} m<extra></extra>",
        name="Pipe Invert Profile",
    ))
    fig.add_trace(go.Scatter(
        x=xs, y=sw_hgl, mode="lines+markers",
        line={"color": "#0284C7", "width": 2.6},
        marker={"size": 6},
        name="EPA SWMM 5.2 Peak HGL",
    ))

    # Vertical manhole & drop-manhole shafts
    mh_x, mh_y, dm_x, dm_y = [], [], [], []
    for mh in manholes:
        if mh["is_drop_manhole"]:
            dm_x.extend([mh["distance_m"], mh["distance_m"], None])
            dm_y.extend([mh["invert_elev_m"], mh["ground_elev_m"], None])
            fig.add_annotation(
                x=mh["distance_m"],
                y=mh["ground_elev_m"],
                text=f"{mh['node_id']} (DROP {mh['drop_height_m']:.2f}m)",
                showarrow=True,
                arrowhead=2,
                ax=0,
                ay=-24,
                font={"size": 10, "color": "#DC2626"},
                bgcolor="rgba(254,226,226,0.92)",
            )
        else:
            mh_x.extend([mh["distance_m"], mh["distance_m"], None])
            mh_y.extend([mh["invert_elev_m"], mh["ground_elev_m"], None])
    if mh_x:
        fig.add_trace(go.Scatter(x=mh_x, y=mh_y, mode="lines", line={"color": "#334155", "width": 1.4}, name="Manhole Shafts"))
    if dm_x:
        fig.add_trace(go.Scatter(x=dm_x, y=dm_y, mode="lines", line={"color": "#DC2626", "width": 2.8}, name="Drop Manholes"))

    fig.update_layout(
        title={"text": f"{municipality} — Main Trunk Sewer Longitudinal Profile (to Outfall {profile['outfall_id']})", "font": {"size": 14}},
        xaxis_title="Cumulative Distance Along Main Trunk Collector (m)",
        yaxis_title="Elevation (m a.s.l.)",
        legend={"orientation": "h", "yanchor": "bottom", "y": -0.28, "x": 0},
        margin={"l": 55, "r": 25, "t": 45, "b": 85},
        height=390,
        template="plotly_white",
    )
    return fig
