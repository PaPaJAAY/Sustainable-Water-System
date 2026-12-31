"""300 DPI Matplotlib engineering charts for WDS and drainage profiles."""
from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from .bundle import WdsRunBundle
from .profiles import build_wds_hgl_profile

logger = logging.getLogger(__name__)


def _get_pyplot() -> Optional[Any]:
    """Lazily import matplotlib.pyplot with the Agg backend; return None if blocked."""
    os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "wds_mplconfig"))
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.backends.backend_agg  # noqa: F401
    except (ImportError, OSError) as exc:
        logger.warning(
            "Matplotlib unavailable (%s); skipping PNG figure rendering.",
            exc,
        )
        return None
    return plt


def plot_wds_hgl_profile(
    profile: Dict[str, Any],
    cfg: Dict[str, Any],
    out_png: Path,
) -> Path:
    """Export 300 DPI PNG longitudinal HGL profile along the WDS critical path."""
    stations = profile.get("stations") or []
    if not stations:
        return out_png
    plt = _get_pyplot()
    if plt is None:
        return out_png

    xs = [s["distance_m"] for s in stations]
    zg = [s["ground_elev_m"] for s in stations]
    h_pk = [s["peak_hgl_m"] for s in stations]
    h_st = [s["static_hgl_m"] for s in stations]
    env_lo = [s["service_min_hgl_m"] for s in stations]
    env_hi = [s["service_max_hgl_m"] for s in stations]

    fig, ax = plt.subplots(figsize=(11.5, 5.8), dpi=300)
    z_floor = min(zg) - max(5.0, 0.1 * (max(env_hi) - min(zg)))
    ax.fill_between(xs, z_floor, zg, color="#d7c4a3", alpha=0.55, label="Terrain Ground Profile z(x)")
    ax.plot(xs, zg, color="#6d4c41", linewidth=2.0, zorder=3)

    ax.fill_between(xs, env_lo, env_hi, color="#c8e6c9", alpha=0.40, label=f"Allowable Service Band [z+{profile['p_min_m']:.0f} m, z+{profile['p_max_m']:.0f} m]")
    ax.plot(xs, env_lo, linestyle=":", color="#2e7d32", linewidth=1.2, label=f"Min Service HGL (z + {profile['p_min_m']:.0f} m)")
    ax.plot(xs, env_hi, linestyle=":", color="#c62828", linewidth=1.2, label=f"Max Service HGL (z + {profile['p_max_m']:.0f} m)")

    ax.plot(xs, h_st, linestyle="--", color="#1e3a8a", linewidth=1.8, marker="^", markersize=4.5, label="Static / Min-Demand HGL (H_w,max)")
    ax.plot(xs, h_pk, linestyle="-", color="#0284c7", linewidth=2.4, marker="o", markersize=5.0, label="Peak-Hour Piezometric HGL H(x)")

    for step in profile.get("prv_steps") or []:
        dx = step["distance_m"]
        ax.axvline(dx, color="#d97706", linestyle="-.", linewidth=1.4, alpha=0.85)
        ax.annotate(
            f"{step['prv_id']}\n(-{step['head_drop_m']:.1f} m)",
            xy=(dx, step["downstream_hgl_m"]),
            xytext=(dx + max(xs[-1] * 0.02, 8.0), 0.5 * (step["upstream_hgl_m"] + step["downstream_hgl_m"])),
            fontsize=8,
            fontweight="bold",
            color="#b45309",
            arrowprops={"arrowstyle": "->", "color": "#b45309", "lw": 1.1},
        )

    # Label key stations (avoid overcrowding on dense discretized paths)
    label_stride = max(1, len(stations) // 10)
    for i, st_row in enumerate(stations):
        if i == 0 or i == len(stations) - 1 or i % label_stride == 0 or st_row["node_role"] in {"source", "tank", "prv_outlet"}:
            ax.annotate(
                st_row["node_id"],
                (st_row["distance_m"], st_row["ground_elev_m"]),
                xytext=(0, -13),
                textcoords="offset points",
                ha="center",
                fontsize=7.2,
                color="#3e2723",
                fontweight="bold",
            )

    ax.set_xlabel("Cumulative Distance Along Critical Path (m)")
    ax.set_ylabel("Elevation / Hydraulic Grade Head (m a.s.l.)")
    ax.set_title(
        f"{cfg['project']['municipality']} — Longitudinal WDS Hydraulic Grade Line ({profile['root_node']} -> {profile['critical_target_node']})",
        fontsize=12,
        fontweight="bold",
    )
    ax.grid(True, linestyle=":", alpha=0.45)
    ax.legend(loc="best", fontsize=8, framealpha=0.92)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_png, dpi=300)
    plt.close(fig)
    return out_png


def plot_drainage_trunk_profile(
    profile: Dict[str, Any],
    cfg: Dict[str, Any],
    out_png: Path,
) -> Path:
    """Export 300 DPI PNG longitudinal trunk sewer profile (ground, invert/crown, drop manholes, SWMM HGL)."""
    stations = profile.get("stations") or []
    manholes = profile.get("manholes") or []
    if not stations:
        return out_png
    plt = _get_pyplot()
    if plt is None:
        return out_png

    xs = [s["distance_m"] for s in stations]
    zg = [s["ground_elev_m"] for s in stations]
    inv = [s["invert_elev_m"] for s in stations]
    crn = [s["crown_elev_m"] for s in stations]
    sw_hgl = [s["swmm_hgl_m"] for s in stations]

    fig, ax = plt.subplots(figsize=(11.5, 5.6), dpi=300)
    ax.plot(xs, zg, color="#5d4037", linewidth=2.2, label="Ground Surface Elevation (m a.s.l.)")
    ax.fill_between(xs, inv, crn, color="#90a4ae", alpha=0.55, label="Collector Conduit (Invert to Crown)")
    ax.plot(xs, inv, color="#263238", linewidth=1.6, label="Pipe Invert Profile")
    ax.plot(xs, crn, color="#455a64", linewidth=1.2, linestyle="--", label="Pipe Crown Profile")
    ax.plot(xs, sw_hgl, color="#0284c7", linewidth=2.2, label="SWMM 5.2 Peak Water Surface (HGL)")

    for mh in manholes:
        mx = mh["distance_m"]
        col = "#dc2626" if mh["is_drop_manhole"] else "#334155"
        lw = 2.4 if mh["is_drop_manhole"] else 1.1
        ax.plot([mx, mx], [mh["invert_elev_m"], mh["ground_elev_m"]], color=col, linewidth=lw, alpha=0.85)
        lbl = f"{mh['node_id']}\n(DROP {mh['drop_height_m']:.2f}m)" if mh["is_drop_manhole"] else mh["node_id"]
        ax.annotate(lbl, (mx, mh["ground_elev_m"]), xytext=(0, 6), textcoords="offset points", ha="center", fontsize=7.5, fontweight="bold", color=col)

    ax.set_xlabel("Cumulative Distance Along Main Trunk Collector (m)")
    ax.set_ylabel("Elevation (m a.s.l.)")
    ax.set_title(
        f"{cfg['project']['municipality']} — Main Trunk Sewer Longitudinal Profile (to Outfall {profile['outfall_id']})",
        fontsize=12,
        fontweight="bold",
    )
    ax.grid(True, linestyle=":", alpha=0.45)
    ax.legend(loc="best", fontsize=8, framealpha=0.92)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_png, dpi=300)
    plt.close(fig)
    return out_png


def plot_transmission_profile(
    trans_result: Dict[str, Any],
    out_png: Path,
) -> Path:
    """Export 300 DPI PNG longitudinal Exercise #1 gravity transmission profile (raw/lowered ground & HGL)."""
    stations = trans_result.get("profile_stations") or []
    if not stations:
        return out_png
    plt = _get_pyplot()
    if plt is None:
        return out_png

    xs = [float(s["distance_m"]) / 1000.0 for s in stations]
    z_raw = [float(s["ground_raw_m"]) for s in stations]
    z_low = [float(s["ground_lowered_m"]) for s in stations]
    h_clean = [float(s["hgl_clean_m"]) for s in stations]
    h_rough = [float(s["hgl_rough_m"]) for s in stations]

    fig, ax = plt.subplots(figsize=(11.5, 5.6), dpi=300)
    z_floor = min(z_low) - 20.0
    ax.fill_between(xs, z_floor, z_low, color="#d7c4a3", alpha=0.50, label="Lowered Trench Profile z_low(x)")
    ax.plot(xs, z_raw, color="#a1887f", linewidth=1.4, linestyle=":", label="Raw DEM Profile z_raw(x) (Siphon Risk)")
    ax.plot(xs, z_low, color="#5d4037", linewidth=2.0, label="Lowered Pipe Alignment")
    ax.plot(xs, h_clean, color="#0284c7", linewidth=2.2, label="Clean HGL (eps = 0.1 mm)")
    ax.plot(xs, h_rough, color="#dc2626", linewidth=2.0, linestyle="--", label="Aged HGL (eps = 1.0 mm)")

    st_by_id = {s["node_id"]: s for s in stations}
    for prv in trans_result.get("prv_stations") or []:
        nid = prv.get("node")
        if nid in st_by_id:
            px = float(st_by_id[nid]["distance_m"]) / 1000.0
            ax.axvline(px, color="#d97706", linestyle="-.", linewidth=1.2, alpha=0.8)
            ax.annotate(
                f"{prv.get('id')}\n({prv.get('setting_m')} m)",
                xy=(px, float(st_by_id[nid]["ground_lowered_m"])),
                xytext=(px + 0.08, float(st_by_id[nid]["ground_lowered_m"]) + 35.0),
                fontsize=7.5,
                fontweight="bold",
                color="#b45309",
                arrowprops={"arrowstyle": "->", "color": "#b45309", "lw": 1.0},
            )

    hyd = trans_result.get("hydraulics") or {}
    ax.set_xlabel("Chainage Along Transmission Main (km)")
    ax.set_ylabel("Elevation / Hydraulic Grade Head (m a.s.l.)")
    ax.set_title(
        f"{trans_result.get('municipality', 'Altofonte')} — Gravity Transmission Main Profile "
        f"(DN{int(hyd.get('dn_mm', 200))}, Q_g={trans_result.get('q_g_lps', 0):.2f} L/s)",
        fontsize=12,
        fontweight="bold",
    )
    ax.grid(True, linestyle=":", alpha=0.45)
    ax.legend(loc="best", fontsize=8, framealpha=0.92)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_png, dpi=300)
    plt.close(fig)
    return out_png


def generate_figures(
    cfg_or_bundle: Any = None,
    sizing_or_fig_dir: Any = None,
    m_peak: Optional[Dict[str, Any]] = None,
    zones: Optional[List[Dict[str, Any]]] = None,
    prv_list: Optional[List[Dict[str, Any]]] = None,
    ep_base: Optional[Dict[str, Any]] = None,
    ep_peak: Optional[Dict[str, Any]] = None,
    ep_min: Optional[Dict[str, Any]] = None,
    qa: Optional[Dict[str, Any]] = None,
    fig_dir: Optional[Path] = None,
    *,
    cfg: Optional[Dict[str, Any]] = None,
    sizing: Optional[Dict[str, Any]] = None,
    bundle: Optional[WdsRunBundle] = None,
    wds_hgl_profile: Optional[Dict[str, Any]] = None,
) -> List[Path]:
    """Generate the 5 high-resolution (300 DPI) PNG engineering charts."""
    plt = _get_pyplot()
    if plt is None:
        return []

    resolved_bundle = bundle if isinstance(bundle, WdsRunBundle) else (
        cfg_or_bundle if isinstance(cfg_or_bundle, WdsRunBundle) else None
    )
    if resolved_bundle is not None:
        out_fig_dir = Path(fig_dir if fig_dir is not None else sizing_or_fig_dir)
        bundle_mat = (
            resolved_bundle
            if resolved_bundle.wds_hgl_profile is not None
            else (
                replace(resolved_bundle, wds_hgl_profile=wds_hgl_profile)
                if wds_hgl_profile is not None
                else resolved_bundle.with_hgl_profile()
            )
        )
        cfg = bundle_mat.cfg
        sizing = bundle_mat.sizing
        m_peak = bundle_mat.m_peak
        zones = bundle_mat.zones
        prv_list = bundle_mat.prvs
        ep_base = bundle_mat.ep_base
        ep_peak = bundle_mat.ep_peak
        ep_min = bundle_mat.ep_min
        qa = bundle_mat.qa
        hgl_prof = bundle_mat.wds_hgl_profile
    else:
        cfg = cfg if cfg is not None else cfg_or_bundle
        sizing = sizing if sizing is not None else sizing_or_fig_dir
        out_fig_dir = Path(fig_dir)
        hgl_prof = wds_hgl_profile

    fig_dir = out_fig_dir
    fig_dir.mkdir(parents=True, exist_ok=True)
    fig_paths: List[Path] = []
    crit = cfg["criteria"]
    p_min = float(crit["p_min_m"])
    p_max = float(crit["p_max_m"])
    v_max = float(crit["v_max_mps"])
    u_sc = float(crit["u_sc_mps"])
    real_juncs = list(sizing["rescaled_peak_lps"].keys())
    coords = m_peak["coordinates"]
    verts = m_peak.get("vertices", {})
    prv_ids = {prv["id"] for prv in prv_list}

    # 1. Network Schematic & Pressure Zones with PRVs
    fig, ax = plt.subplots(figsize=(10, 7), dpi=300)
    for pname, p in m_peak["pipes"].items():
        if p["node1"] not in coords or p["node2"] not in coords:
            continue
        c1, c2 = coords[p["node1"]], coords[p["node2"]]
        pts = verts.get(pname, [])
        xs = [c1[0]] + [v[0] for v in pts] + [c2[0]]
        ys = [c1[1]] + [v[1] for v in pts] + [c2[1]]
        lw = 2.6 if float(p["diameter"]) >= 150.0 else 1.5
        ax.plot(xs, ys, color="#556677", linewidth=lw, alpha=0.85, zorder=1)

    palette = ["#d62728", "#ff7f0e", "#2ca02c", "#1f77b4", "#9467bd", "#8c564b"]
    node_zone_color, node_zone_label = {}, {}
    for idx, z in enumerate(zones):
        for j in z["junctions"]:
            node_zone_color[j] = palette[idx % len(palette)]
            node_zone_label[j] = z["name"]

    plotted_labels = set()
    for jname in real_juncs:
        if jname not in coords:
            continue
        x, y = coords[jname]
        c = node_zone_color.get(jname, "#1f77b4")
        lbl = node_zone_label.get(jname, "Network Junction")
        use_lbl = lbl if lbl not in plotted_labels else None
        plotted_labels.add(lbl)
        ax.scatter(x, y, c=c, s=75, edgecolors="k", zorder=3, label=use_lbl)
        ax.annotate(jname, (x, y), xytext=(4, 4), textcoords="offset points", fontsize=7.5, fontweight="bold")

    tank_id = cfg["topology"].get("tank_id", "T1")
    tt_fig = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else None
    if tt_fig and tt_fig.get("enabled"):
        sx_f, sy_f = float(tt_fig["spring_x"]), float(tt_fig["spring_y"])
        hx_f, hy_f = float(tt_fig["head_x"]), float(tt_fig["head_y"])
        add_vs = tt_fig.get("adduction_vertices") or []
        ax_xs = [sx_f] + [float(pt[0]) for pt in add_vs] + [hx_f]
        ax_ys = [sy_f] + [float(pt[1]) for pt in add_vs] + [hy_f]
        ax.plot(
            ax_xs, ax_ys, color="#ff6f00", linewidth=3.4, linestyle="-", zorder=3,
            label=f"Adduction ({tt_fig['adduction_pipe_id']}, DN{int(tt_fig['dn_mm'])})",
        )
        ax.scatter(sx_f, sy_f, c="#00bcd4", marker="o", s=160, edgecolors="k", zorder=5, label=f"Spring Tank ({tt_fig['spring_tank_id']})")
        ax.annotate(tt_fig["spring_tank_id"], (sx_f, sy_f), xytext=(6, 6), textcoords="offset points", fontsize=8, fontweight="bold", color="#006064")
        ax.scatter(hx_f, hy_f, c="navy", marker="s", s=155, edgecolors="k", zorder=5, label=f"Head Tank ({tt_fig['head_tank_id']})")
        ax.annotate(tt_fig["head_tank_id"], (hx_f, hy_f), xytext=(6, -12), textcoords="offset points", fontsize=8, fontweight="bold", color="navy")
    else:
        trans_fig = sizing.get("source_to_tank_transmission") if isinstance(sizing.get("source_to_tank_transmission"), dict) else None
        if trans_fig and trans_fig.get("source_xy") and trans_fig.get("tank_xy"):
            sx_t, sy_t = float(trans_fig["source_xy"][0]), float(trans_fig["source_xy"][1])
            tx_t, ty_t = float(trans_fig["tank_xy"][0]), float(trans_fig["tank_xy"][1])
            t_vs = trans_fig.get("vertices") or []
            txs = [sx_t] + [float(pt[0]) for pt in t_vs] + [tx_t]
            tys = [sy_t] + [float(pt[1]) for pt in t_vs] + [ty_t]
            tmode_f = "PUMPED" if trans_fig.get("pump_required") else "GRAVITY"
            ax.plot(
                txs, tys, color="#ff6f00", linewidth=3.2, linestyle="-", zorder=3,
                label=f"Transmission ({trans_fig.get('pipe_id', 'P_TRANS')}, DN{int(trans_fig['dn_mm'])}, {tmode_f})",
            )
            ax.scatter(sx_t, sy_t, c="#00bcd4", marker="o", s=145, edgecolors="k", zorder=5, label=f"Source ({trans_fig.get('source_id', 'R1')})")
            ax.scatter(tx_t, ty_t, c="teal", marker="s", s=145, edgecolors="k", zorder=5, label=f"Head Tank ({trans_fig.get('tank_id', tank_id)})")
        else:
            for rid in m_peak.get("reservoirs", {}):
                if rid in coords:
                    rx, ry = coords[rid]
                    ax.scatter(rx, ry, c="navy", marker="s", s=140, edgecolors="k", zorder=4, label=f"Source ({rid})")
            for tid in m_peak.get("tanks", {}):
                if tid in coords:
                    tx, ty = coords[tid]
                    ax.scatter(tx, ty, c="teal", marker="s", s=140, edgecolors="k", zorder=4, label=f"Tank ({tid})")
    for pmp_id, pmp in m_peak.get("pumps", {}).items():
        if pmp["node1"] in coords and pmp["node2"] in coords:
            c1, c2 = coords[pmp["node1"]], coords[pmp["node2"]]
            ax.plot([c1[0], c2[0]], [c1[1], c2[1]], color="purple", linewidth=2.5, zorder=2)
            ax.scatter(0.5 * (c1[0] + c2[0]), 0.5 * (c1[1] + c2[1]), c="magenta", marker="^", s=110, edgecolors="k", zorder=5, label=f"Pump ({pmp_id})")

    for idx, prv in enumerate(prv_list):
        if prv["downstream_node"] not in coords or prv["dummy_node"] not in coords:
            continue
        ds_c = coords[prv["downstream_node"]]
        dm_c = coords[prv["dummy_node"]]
        mx, my = 0.5 * (ds_c[0] + dm_c[0]), 0.5 * (ds_c[1] + dm_c[1])
        ax.scatter(mx, my, c="gold", marker="D", s=95, edgecolors="black", zorder=5, label="PRV Station" if idx == 0 else None)
        ax.annotate(prv["id"], (mx, my), xytext=(-10, -11), textcoords="offset points", fontsize=7, color="darkred", fontweight="bold")

    crs_label = cfg["project"].get("crs_epsg", "Local Grid")
    ax.set_title(f"{cfg['project']['municipality']} — Network Schematic & PRV Pressure Zones ({crs_label})", fontsize=12, fontweight="bold")
    ax.set_xlabel(f"Easting (m, {crs_label})")
    ax.set_ylabel(f"Northing (m, {crs_label})")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="best", fontsize=8, framealpha=0.9)
    ax.set_aspect("equal", adjustable="datalim")
    p1_fig = fig_dir / "01_network_zones_prv.png"
    fig.tight_layout()
    fig.savefig(p1_fig, dpi=300)
    plt.close(fig)
    fig_paths.append(p1_fig)

    # 2. Junction Pressure Profile Comparison
    b_nodes = ep_base["parsed"]["node_blocks"][0][1]
    p_nodes = ep_peak["parsed"]["node_blocks"][0][1]
    m_nodes = ep_min["parsed"]["node_blocks"][0][1]

    x = np.arange(len(real_juncs))
    pb = [b_nodes[j]["pressure_m"] for j in real_juncs]
    pp = [p_nodes[j]["pressure_m"] for j in real_juncs]
    pm = [m_nodes[j]["pressure_m"] for j in real_juncs]

    fig, ax = plt.subplots(figsize=(11, 5.5), dpi=300)
    ax.axhspan(p_min, p_max, color="#d4edda", alpha=0.55, label=f"Allowable Band [{p_min:.1f}, {p_max:.1f} m]")
    ax.axhline(p_min, color="green", linestyle="--", linewidth=1.2)
    ax.axhline(p_max, color="red", linestyle="--", linewidth=1.2)
    ax.plot(x, pb, "o--", color="#d62728", linewidth=1.6, markersize=5, label="Baseline (Unzoned)")
    ax.plot(x, pp, "s-", color="#1f77b4", linewidth=2.0, markersize=5, label="Remediated Peak (H_min)")
    ax.plot(x, pm, "^-", color="#2ca02c", linewidth=1.8, markersize=5, label="Remediated Min (H_max)")
    ax.set_xticks(x)
    ax.set_xticklabels(real_juncs, rotation=45, ha="right", fontsize=8.5)
    ax.set_ylabel("Pressure Head (m)")
    ax.set_title(f"{cfg['project']['municipality']} — Junction Pressure Profile Comparison", fontsize=12, fontweight="bold")
    ax.grid(True, linestyle=":", alpha=0.5)
    ax.legend(loc="upper left", fontsize=8.5)
    p2_fig = fig_dir / "02_pressure_profile_comparison.png"
    fig.tight_layout()
    fig.savefig(p2_fig, dpi=300)
    plt.close(fig)
    fig_paths.append(p2_fig)

    # 3. Pipe Peak Velocity Profile
    p_links = ep_peak["parsed"]["link_blocks"][0][1]
    pipe_ids = [lid for lid in p_links if lid not in prv_ids]
    vels = [p_links[lid]["velocity_mps"] for lid in pipe_ids]
    colors = ["#d62728" if v > v_max else ("#ff9800" if v < u_sc else "#1f77b4") for v in vels]

    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=300)
    xp = np.arange(len(pipe_ids))
    ax.bar(xp, vels, color=colors, edgecolor="k", linewidth=0.6)
    ax.axhline(v_max, color="red", linestyle="--", linewidth=1.4, label=f"Max Allowable Velocity (v_max = {v_max:.2f} m/s)")
    ax.axhline(u_sc, color="darkorange", linestyle="-.", linewidth=1.4, label=f"Self-Cleansing Threshold (u_sc = {u_sc:.2f} m/s)")
    ax.set_xticks(xp)
    ax.set_xticklabels(pipe_ids, rotation=45, ha="right", fontsize=8.5)
    ax.set_ylabel("Peak Flow Velocity (m/s)")
    ax.set_title(f"{cfg['project']['municipality']} — Remediated Peak Pipe Velocities & Self-Cleansing Audit", fontsize=12, fontweight="bold")
    ax.grid(True, axis="y", linestyle=":", alpha=0.5)
    ax.legend(loc="upper right", fontsize=8.5)
    p3_fig = fig_dir / "03_pipe_velocity_profile.png"
    fig.tight_layout()
    fig.savefig(p3_fig, dpi=300)
    plt.close(fig)
    fig_paths.append(p3_fig)

    # 4. 24-Hour EPS Storage Tank Level & Inflow/Outflow Balance
    eps_series = qa["eps_series"]
    hrs = list(range(len(eps_series)))
    heads = [r["head_m"] for r in eps_series]
    q_in = [sizing["q_in_lps"]] * len(hrs)
    q_out = [sizing["q_in_lps"] - r["net_inflow_lps"] for r in eps_series]

    fig, ax1 = plt.subplots(figsize=(10.5, 5.2), dpi=300)
    ax2 = ax1.twinx()
    l1 = ax1.plot(hrs, heads, "o-", color="#1f77b4", linewidth=2.2, label=f"Tank {tank_id} Water Surface Elev (m a.s.l.)")
    l2 = ax2.plot(hrs, q_in, "--", color="#2ca02c", linewidth=1.6, label="Constant Upstream Inflow (L/s)")
    l3 = ax2.plot(hrs, q_out, "s:", color="#d62728", linewidth=1.6, label="Network Outflow Demand (L/s)")
    ax1.set_xlabel("Time (hours)")
    ax1.set_ylabel(f"Tank {tank_id} Hydraulic Grade (m a.s.l.)", color="#1f77b4")
    ax2.set_ylabel("Flow Rate (L/s)", color="#333333")
    ax1.set_xticks(hrs[::2] if len(hrs) > 1 else [0])
    ax1.set_title(f"{cfg['project']['municipality']} — 24-Hour EPS Tank ({tank_id}) Level & Flow Balance", fontsize=12, fontweight="bold")
    ax1.grid(True, linestyle=":", alpha=0.5)
    lines_all = l1 + l2 + l3
    ax1.legend(lines_all, [l.get_label() for l in lines_all], loc="upper right", fontsize=8.5)
    p4_fig = fig_dir / "04_eps_tank_balance.png"
    fig.tight_layout()
    fig.savefig(p4_fig, dpi=300)
    plt.close(fig)
    fig_paths.append(p4_fig)

    # 5. Longitudinal WDS Critical-Path Hydraulic Grade Line (HGL) Profile
    if hgl_prof is None:
        hgl_prof = build_wds_hgl_profile(cfg, sizing, m_peak, prv_list, ep_peak, ep_min)
    if hgl_prof.get("stations"):
        p5_fig = plot_wds_hgl_profile(hgl_prof, cfg, fig_dir / "05_wds_longitudinal_hgl_profile.png")
        if p5_fig.exists():
            fig_paths.append(p5_fig)

    return fig_paths
