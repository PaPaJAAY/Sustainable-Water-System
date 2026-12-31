"""
swmm_drainage_runner.py
=======================
Standalone native EPA SWMM 5.2 free-surface dynamic-wave runner for Drainage_Engine.

Dynamically scans local `external_sources/` for EPA SWMM C headers and `swmm5.dll`,
loads `swmm5.dll` via `ctypes` (falling back to `pyswmm` only if local DLL cannot load),
builds a native free-surface `Drainage_SWMM.inp` (supporting CIRCULAR and RECT_CLOSED
box conduits, exact drop-manhole invert offsets, stormwater inflows, and DWF sanitary
baseflows), executes the simulation, and audits continuity error (<= +-1.0%) and
zero unpermitted node flooding.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if __package__:
    from .drainage_hydrology import generate_design_hyetograph
else:
    from drainage_hydrology import generate_design_hyetograph

try:
    from ..solvers.provenance import locate_external_sources, parse_swmm_sources
    from ..solvers.swmm_backend import SwmmBackend, is_swmm_continuity_within_tol, parse_swmm_rpt
except ImportError:
    from solvers.provenance import locate_external_sources, parse_swmm_sources
    from solvers.swmm_backend import SwmmBackend, is_swmm_continuity_within_tol, parse_swmm_rpt


class LocalSwmmDrainageBackend:
    """Thin compatibility adapter delegating local EPA SWMM 5.2 execution to core SwmmBackend."""

    def __init__(self, external_sources_dir: Optional[Path] = None) -> None:
        self.ext_root = locate_external_sources(external_sources_dir)
        self.prov = parse_swmm_sources(self.ext_root)
        self._backend = SwmmBackend(self.prov)
        self._dll = self._backend.dll_handle
        dll_candidates = (
            [str(p) for p in Path(self.prov.root_dir).rglob("swmm5.dll")]
            if self.prov.root_dir
            else []
        )
        self.meta: Dict[str, Any] = {
            "root_dir": self.prov.root_dir,
            "header_version_code": self.prov.header_version_code,
            "header_version_str": self.prov.header_version_str,
            "dll_candidates": dll_candidates,
        }
        self.active_backend = self.prov.active_backend
        self.active_binary_path = self.prov.active_binary_path or ""
        self.runtime_version_code = self.prov.runtime_version_code
        self.version_verified = self.prov.version_verified

    def run_inp(self, inp_path: Path, rpt_path: Path, out_path: Path) -> None:
        """Execute EPA SWMM 5.2 via unified thread-safe SwmmBackend."""
        self._backend.run_inp(inp_path, rpt_path, out_path)


def build_drainage_swmm_inp(
    cfg: Dict[str, Any],
    solved: Dict[str, Any],
    inp_path: Path,
) -> Path:
    """Write a native free-surface EPA SWMM 5.2 dynamic-wave model (`Drainage_SWMM.inp`)."""
    nodes = solved["nodes"]
    reaches = solved["reaches"]
    sys_type = solved["system_type"]
    hydro_cfg = cfg.get("hydrology") or {}
    storm_mode = str(hydro_cfg.get("swmm_storm_mode") or "direct_inflow").strip().lower()
    use_hyeto_subcatch = (
        storm_mode == "hyetograph_subcatchments"
        and sys_type in {"stormwater", "combined"}
        and bool((hydro_cfg.get("design_storm") or {}).get("enabled", True))
    )

    # Map original catchment metadata (pct_imperv, width_m, slope_pct, cn, area_ha) by node ID
    raw_node_map: Dict[str, Dict[str, Any]] = {
        str(nd.get("id")): nd for nd in ((cfg.get("network") or {}).get("nodes") or [])
    }

    # Compute local incremental stormwater inflow at each node (used in direct_inflow mode)
    in_reach_map: Dict[str, List[Dict[str, Any]]] = {nid: [] for nid in nodes}
    out_reach_map: Dict[str, List[Dict[str, Any]]] = {nid: [] for nid in nodes}
    for r in reaches:
        in_reach_map[r["node_to"]].append(r)
        out_reach_map[r["node_from"]].append(r)

    node_storm_inflow: Dict[str, float] = {}
    for nid, nd in nodes.items():
        if nd["type"] == "outfall":
            node_storm_inflow[nid] = 0.0
            continue
        q_out_storm = sum(r["q_storm_lps"] for r in out_reach_map[nid])
        q_in_storm = sum(r["q_storm_lps"] for r in in_reach_map[nid])
        node_storm_inflow[nid] = max(0.0, q_out_storm - q_in_storm)

    end_time_str = "02:00:00" if use_hyeto_subcatch else "04:00:00"
    lines: List[str] = [
        "[TITLE]",
        f"{cfg['project'].get('title', 'Drainage Collector Model')} - EPA SWMM 5.2 Free-Surface Verification",
        "",
        "[OPTIONS]",
        "FLOW_UNITS           LPS",
        "INFILTRATION         CURVE_NUMBER",
        "FLOW_ROUTING         DYNWAVE",
        "LINK_OFFSETS         ELEVATION",
        "MIN_SLOPE            0",
        "ALLOW_PONDING        NO",
        "START_DATE           01/01/2026",
        "START_TIME           00:00:00",
        "REPORT_START_DATE    01/01/2026",
        "REPORT_START_TIME    00:00:00",
        "END_DATE             01/01/2026",
        f"END_TIME             {end_time_str}",
        "SWEEP_START          01/01/2026",
        "SWEEP_END            12/31/2026",
        "DRY_DAYS             0",
        "REPORT_STEP          00:05:00",
        "WET_STEP             00:01:00",
        "DRY_STEP             00:05:00",
        "ROUTING_STEP         00:00:01",
        "VARIABLE_STEP        0.50",
        "INERTIAL_DAMPING     PARTIAL",
        "NORMAL_FLOW_LIMITED  BOTH",
        "MIN_SURFAREA         1.14",
        "MAX_TRIALS           20",
        "HEAD_TOLERANCE       0.0005",
        "THREADS              1",
        "",
    ]

    if use_hyeto_subcatch:
        ds_cfg = dict(hydro_cfg.get("design_storm") or {})
        dt_min = float(ds_cfg.get("dt_min", 2.0))
        dur_min = float(ds_cfg.get("duration_min", 20.0))
        shape_st = str(ds_cfg.get("shape", "triangular"))
        peak_r = float(ds_cfg.get("peak_ratio_r", 0.50))
        tot_ov = ds_cfg.get("total_depth_mm")
        hyeto = generate_design_hyetograph(
            hydro_cfg,
            duration_min=dur_min,
            dt_min=dt_min,
            shape=shape_st,
            peak_ratio_r=peak_r,
            total_depth_override_mm=float(tot_ov) if tot_ov is not None else None,
        )
        dt_int = max(1, int(round(dt_min)))
        lines += [
            "[RAINGAGES]",
            ";Name            Format     Interval   SCF   Source",
            f"RG1              CUMULATIVE 00:{dt_int:02d}:00   1.0   TIMESERIES TS_DESIGN",
            "",
            "[SUBCATCHMENTS]",
            ";Name            RainGage   Outlet           Area     %Imperv  Width      %Slope   CurbLen",
        ]
        sub_ids: List[Tuple[str, float, float]] = []
        for nid, nd in nodes.items():
            if nd["type"] == "outfall":
                continue
            raw_nd = raw_node_map.get(nid) or {}
            catch = raw_nd.get("catchment") or {}
            area_ha = float(catch.get("area_ha") or 0.0)
            if area_ha <= 0.0:
                continue
            pct_imp = float(catch.get("pct_imperv", 75.0))
            width_m = float(catch.get("width_m", max(20.0, (area_ha * 10000.0) ** 0.5 * 2.0)))
            slope_pct = float(catch.get("slope_pct", 0.50))
            cn_val = float(catch.get("cn", 90.0))
            sid = f"S_{nid}"
            sub_ids.append((sid, cn_val, area_ha))
            lines.append(f"{sid:<16} RG1        {nid:<16} {area_ha:<8.3f} {pct_imp:<8.1f} {width_m:<10.1f} {slope_pct:<8.2f} 0")

        lines += [
            "",
            "[SUBAREAS]",
            ";Subcatchment    N-Imperv   N-Perv     S-Imperv   S-Perv     PctZero  RouteTo",
        ]
        for sid, _, _ in sub_ids:
            lines.append(f"{sid:<16} 0.015      0.15       1.5        4.0        25       OUTLET")

        lines += [
            "",
            "[INFILTRATION]",
            ";Subcatchment    CurveNum   Conduct    DryTime",
        ]
        for sid, cn_val, _ in sub_ids:
            lines.append(f"{sid:<16} {cn_val:<10.1f} 0.5        7")

        lines += [
            "",
            "[TIMESERIES]",
            ";Name            Time       Value",
        ]
        for pt in hyeto:
            t_m = float(pt["time_min"])
            hh = int(t_m // 60)
            mm = int(round(t_m - 60 * hh))
            lines.append(f"TS_DESIGN        {hh:d}:{mm:02d}       {pt['cumulative_mm']:.3f}")
        lines.append("")

    lines += [
        "[JUNCTIONS]",
        ";Name            Elevation  MaxDepth   InitDepth  SurDepth   Aponded",
    ]

    for nid, nd in nodes.items():
        if nd["type"] == "outfall":
            continue
        max_d = max(0.5, float(nd["manhole_depth_m"]))
        lines.append(f"{nid:<16} {nd['invert_elev_m']:<10.3f} {max_d:<10.3f} 0.000      0.000      0")

    lines += [
        "",
        "[OUTFALLS]",
        ";Name            Elevation  Type       Stage Data       Gated    Route To",
    ]
    for nid, nd in nodes.items():
        if nd["type"] == "outfall":
            lines.append(f"{nid:<16} {nd['invert_elev_m']:<10.3f} FREE                        NO")

    lines += [
        "",
        "[CONDUITS]",
        ";Name            From Node        To Node          Length     Roughness  InOffset   OutOffset  InitFlow   MaxFlow",
    ]
    for r in reaches:
        # LINK_OFFSETS ELEVATION -> InOffset and OutOffset are absolute invert elevations (models drop manholes!)
        in_off = max(r["invert_up_m"], nodes[r["node_from"]]["invert_elev_m"])
        out_off = max(r["invert_dn_m"], nodes[r["node_to"]]["invert_elev_m"])
        lines.append(
            f"{r['reach_id']:<16} {r['node_from']:<16} {r['node_to']:<16} "
            f"{r['length_m']:<10.2f} {r['manning_n']:<10.5f} {in_off:<10.3f} {out_off:<10.3f} 0          0"
        )

    lines += [
        "",
        "[XSECTIONS]",
        ";Link            Shape        Geom1      Geom2      Geom3      Geom4      Barrels",
    ]
    for r in reaches:
        if r["shape"] == "box":
            h_m = float(r["height_mm"]) / 1000.0
            w_m = float(r["width_mm"]) / 1000.0
            lines.append(f"{r['reach_id']:<16} RECT_CLOSED  {h_m:<10.4f} {w_m:<10.4f} 0          0          1")
        elif r["shape"] == "egg":
            h_m = float(r["height_mm"]) / 1000.0
            lines.append(f"{r['reach_id']:<16} EGG          {h_m:<10.4f} 0          0          0          1")
        else:
            d_m = float(r["di_mm"]) / 1000.0
            lines.append(f"{r['reach_id']:<16} CIRCULAR     {d_m:<10.4f} 0          0          0          1")

    if not use_hyeto_subcatch:
        lines += [
            "",
            "[INFLOWS]",
            ";Node            Constituent      TimeSeries       Type     Mfactor  Sfactor  Baseline",
        ]
        for nid, q_st in node_storm_inflow.items():
            if q_st > 0.0:
                lines.append(f"{nid:<16} FLOW             \"\"               FLOW     1.0      1.0      {q_st:.4f}")

    if sys_type in {"sanitary", "combined"}:
        lines += [
            "",
            "[DWF]",
            ";Node            Constituent      Baseline   Patterns",
        ]
        for nid, nd in nodes.items():
            q_san = float(nd.get("local_san_avg_lps", 0.0) if use_hyeto_subcatch else nd.get("local_san_peak_lps", 0.0))
            if nd["type"] != "outfall" and q_san > 0.0:
                lines.append(f"{nid:<16} FLOW             {q_san:.4f}")

    lines += [
        "",
        "[REPORT]",
        "INPUT      NO",
        "CONTROLS   NO",
        "SUBCATCHMENTS NONE",
        "NODES ALL",
        "LINKS ALL",
        "",
    ]

    inp_path.parent.mkdir(parents=True, exist_ok=True)
    inp_path.write_text("\n".join(lines), encoding="utf-8")
    return inp_path


def parse_drainage_swmm_rpt(rpt_path: Path) -> Dict[str, Any]:
    """Parse SWMM 5.2 .rpt via canonical solver parser for continuity error, flooding, and link flow summary."""
    return parse_swmm_rpt(rpt_path)


def run_drainage_swmm_verification(
    cfg: Dict[str, Any],
    solved: Dict[str, Any],
    swmm_dir: Path,
    external_sources_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build, execute, and verify the native EPA SWMM 5.2 free-surface drainage model."""
    swmm_dir.mkdir(parents=True, exist_ok=True)
    inp_path = swmm_dir / "Drainage_SWMM.inp"
    rpt_path = swmm_dir / "Drainage_SWMM.rpt"
    out_path = swmm_dir / "Drainage_SWMM.out"

    backend = LocalSwmmDrainageBackend(external_sources_dir=external_sources_dir)
    build_drainage_swmm_inp(cfg, solved, inp_path)
    backend.run_inp(inp_path, rpt_path, out_path)
    parsed = parse_drainage_swmm_rpt(rpt_path)

    crit = cfg.get("criteria") or {}
    tol_pct = float(crit.get("swmm_continuity_tol_pct", 1.0))
    allow_flooding = bool(crit.get("allow_node_flooding", False))

    cont_found = bool(parsed.get("continuity_found", False))
    cont_err = parsed["continuity_error_pct"]
    cont_pass = is_swmm_continuity_within_tol(parsed, tol_pct)
    flood_pass = allow_flooding or (len(parsed["flooded_nodes"]) == 0)

    return {
        "backend": backend.active_backend,
        "binary_path": backend.active_binary_path,
        "header_version_code": backend.meta.get("header_version_code"),
        "header_version_str": backend.meta.get("header_version_str"),
        "runtime_version_code": backend.runtime_version_code,
        "version_verified": backend.version_verified,
        "inp_path": str(inp_path),
        "rpt_path": str(rpt_path),
        "continuity_error_pct": cont_err,
        "continuity_found": cont_found,
        "continuity_tol_pct": tol_pct,
        "continuity_pass": cont_pass,
        "flooded_nodes": parsed["flooded_nodes"],
        "zero_flooding_pass": flood_pass,
        "rpt_errors": parsed["errors"],
        "link_summary": parsed["link_summary"],
        "overall_pass": cont_pass and flood_pass and (len(parsed["errors"]) == 0),
    }
