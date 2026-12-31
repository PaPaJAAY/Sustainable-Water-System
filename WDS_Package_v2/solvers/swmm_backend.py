"""Source-validated EPA SWMM 5.2 C-DLL / PySWMM dynamic-wave cross-verification backend."""
from __future__ import annotations

import contextlib
import csv
import ctypes
import math
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional

from .provenance import EngineSourceProvenance

_SWMM_CORE_DLL_DIR_HANDLES: Dict[str, Any] = {}
_SWMM_CORE_LOADED_DLLS: Dict[str, ctypes.CDLL] = {}
_SWMM_CALL_LOCK = threading.RLock()


def _configure_swmm_dll(lib: ctypes.CDLL) -> None:
    """Declare explicit ctypes signatures for invoked EPA SWMM 5.2 C-API symbols."""
    sigs = {
        "swmm_getVersion": ([], ctypes.c_int),
        "swmm_run": ([ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p], ctypes.c_int),
        "swmm_open": ([ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p], ctypes.c_int),
        "swmm_start": ([ctypes.c_int], ctypes.c_int),
        "swmm_step": ([ctypes.POINTER(ctypes.c_double)], ctypes.c_int),
        "swmm_stride": ([ctypes.c_int, ctypes.POINTER(ctypes.c_double)], ctypes.c_int),
        "swmm_end": ([], ctypes.c_int),
        "swmm_report": ([], ctypes.c_int),
        "swmm_close": ([], ctypes.c_int),
        "swmm_getIndex": ([ctypes.c_int, ctypes.c_char_p], ctypes.c_int),
        "swmm_getValue": ([ctypes.c_int, ctypes.c_int], ctypes.c_double),
        "swmm_getMassBalErr": (
            [ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)],
            ctypes.c_int,
        ),
        "swmm_getError": ([ctypes.c_char_p, ctypes.c_int], ctypes.c_int),
    }
    for fn_name, (argtypes, restype) in sigs.items():
        if hasattr(lib, fn_name):
            fn = getattr(lib, fn_name)
            fn.argtypes = argtypes
            fn.restype = restype


def parse_swmm_rpt(rpt_path: Path) -> Dict[str, Any]:
    """Parse EPA SWMM 5.2 .rpt for flow-routing continuity, errors, flooding & link flow summary."""
    text = Path(rpt_path).read_text(encoding="utf-8", errors="ignore")

    m_routing_blk = re.search(
        r"Flow Routing Continuity[^\n]*\n\s*\*+[^\n]*\n(.*?)(?:\n\s*\n|\Z)",
        text,
        re.S,
    )
    m_cont = (
        re.search(r"Continuity Error\s*\(%\)\s*\.+\s*([+-]?\d+(?:\.\d+)?)", m_routing_blk.group(1))
        if m_routing_blk is not None
        else None
    )
    if m_cont is not None:
        cont_val = float(m_cont.group(1))
        if math.isfinite(cont_val):
            continuity_found = True
            continuity_error_pct: Optional[float] = round(cont_val, 4)
        else:
            continuity_found = False
            continuity_error_pct = None
    else:
        continuity_found = False
        continuity_error_pct = None

    errors = [ln.strip() for ln in text.splitlines() if re.search(r"\bERROR\s+\d+:", ln)]

    flooded_nodes: List[Dict[str, Any]] = []
    if "No nodes were flooded." not in text:
        m_fl = re.search(r"Node Flooding Summary\s*\*+\s*(.*?)(?:\n\s*\n\s*\*+|\Z)", text, re.S)
        if m_fl:
            for ln in m_fl.group(1).splitlines():
                parts = ln.split()
                if len(parts) >= 5 and parts[0] not in {"Node", "Hours", "----"} and not parts[0].startswith("-"):
                    try:
                        hrs = float(parts[1])
                        max_rate = float(parts[2])
                        if hrs > 0.0 or max_rate > 0.0:
                            flooded_nodes.append({
                                "node_id": parts[0],
                                "hours_flooded": hrs,
                                "max_rate_lps": max_rate,
                            })
                    except ValueError:
                        pass

    link_summary: List[Dict[str, Any]] = []
    m_lf = re.search(r"Link Flow Summary\s*\*+\s*(.*?)(?:\n\s*\n\s*\*+|\Z)", text, re.S)
    if m_lf:
        for ln in m_lf.group(1).splitlines():
            parts = ln.split()
            if len(parts) >= 8 and parts[1] in {"CONDUIT", "PUMP", "ORIFICE", "WEIR"}:
                try:
                    link_summary.append({
                        "link_id": parts[0],
                        "type": parts[1],
                        "max_flow_lps": float(parts[2]),
                        "max_velocity_mps": float(parts[5]),
                        "max_over_full_flow": float(parts[6]),
                        "max_over_full_depth": float(parts[7]),
                    })
                except ValueError:
                    pass

    return {
        "continuity_error_pct": continuity_error_pct,
        "continuity_found": continuity_found,
        "errors": errors,
        "flooded_nodes": flooded_nodes,
        "link_summary": link_summary,
    }


def is_swmm_continuity_within_tol(parsed_rpt: Mapping[str, Any], tol_pct: float) -> bool:
    """Return True iff Flow Routing Continuity was parsed, finite, and within tol_pct (fail-closed)."""
    err = parsed_rpt.get("continuity_error_pct")
    return bool(
        parsed_rpt.get("continuity_found")
        and err is not None
        and math.isfinite(float(err))
        and abs(float(err)) <= float(tol_pct)
    )


class SwmmBackend:
    """Source-validated EPA SWMM 5.2 Dynamic-Wave solver via local swmm5.dll or PySWMM."""

    def __init__(self, prov: EngineSourceProvenance) -> None:
        self.prov = prov
        self._dll: Optional[ctypes.CDLL] = None
        self._bind_binary()

    @property
    def dll_handle(self) -> Optional[ctypes.CDLL]:
        """Expose the bound native swmm5 library handle (None when using PySWMM fallback)."""
        return self._dll

    def _bind_binary(self) -> None:
        dll_candidates: List[Path] = []
        if self.prov.root_dir:
            dll_candidates.extend(Path(self.prov.root_dir).rglob("swmm5.dll"))
        bundled_bin = Path(__file__).resolve().parents[1] / "bin"
        if bundled_bin.exists():
            for hit in bundled_bin.rglob("swmm5.dll"):
                if hit not in dll_candidates:
                    dll_candidates.append(hit)

        with _SWMM_CALL_LOCK:
            for dll_path in dll_candidates:
                key = str(dll_path.resolve())
                try:
                    parent_key = str(dll_path.parent.resolve())
                    if os.name == "nt" and hasattr(os, "add_dll_directory") and parent_key not in _SWMM_CORE_DLL_DIR_HANDLES:
                        _SWMM_CORE_DLL_DIR_HANDLES[parent_key] = os.add_dll_directory(parent_key)
                    if key in _SWMM_CORE_LOADED_DLLS:
                        lib = _SWMM_CORE_LOADED_DLLS[key]
                    else:
                        lib = ctypes.WinDLL(key) if os.name == "nt" else ctypes.CDLL(key)
                        _configure_swmm_dll(lib)
                        _SWMM_CORE_LOADED_DLLS[key] = lib
                    ver = int(lib.swmm_getVersion())
                    self._dll = lib
                    self.prov.active_backend = "ctypes_local_swmm5_dll"
                    self.prov.active_binary_path = str(dll_path)
                    self.prov.runtime_version_code = ver
                    self.prov.version_verified = (
                        self.prov.header_version_code is not None
                        and ver == int(self.prov.header_version_code)
                    )
                    return
                except OSError:
                    continue

            import pyswmm  # noqa: F401
            self.prov.active_backend = "pyswmm_toolkit"
            self.prov.active_binary_path = "pyswmm (swmm-toolkit)"
            self.prov.runtime_version_code = None
            self.prov.version_verified = False

    @staticmethod
    def _decode_dll_error(lib: ctypes.CDLL) -> str:
        buf = ctypes.create_string_buffer(256)
        if hasattr(lib, "swmm_getError"):
            lib.swmm_getError(buf, 256)
        return buf.value.decode("utf-8", errors="ignore")

    def _check_dll_err(self, lib: ctypes.CDLL, err: int, step_name: str, inp_name: str) -> None:
        if err != 0:
            raise RuntimeError(
                f"EPA SWMM 5.2 {step_name} failed with error {err} on {inp_name}: {self._decode_dll_error(lib)}"
            )

    @contextlib.contextmanager
    def _open_dll_session(self, inp_path: Path, rpt_path: Path, out_path: Path) -> Iterator[ctypes.CDLL]:
        assert self._dll is not None
        lib = self._dll
        with _SWMM_CALL_LOCK:
            err = int(
                lib.swmm_open(
                    str(inp_path).encode("utf-8"),
                    str(rpt_path).encode("utf-8"),
                    str(out_path).encode("utf-8"),
                )
            )
            if err != 0:
                detail = self._decode_dll_error(lib)
                lib.swmm_close()
                raise RuntimeError(f"EPA SWMM 5.2 swmm_open failed with error {err} on {inp_path.name}: {detail}")
            try:
                self._check_dll_err(lib, int(lib.swmm_start(1)), "swmm_start", inp_path.name)
                yield lib
            finally:
                lib.swmm_close()

    def run_inp(self, inp_path: Path, rpt_path: Path, out_path: Path) -> None:
        """Execute an existing EPA SWMM 5.2 .inp model cleanly via local swmm5.dll or PySWMM."""
        if self._dll is not None:
            with self._open_dll_session(inp_path, rpt_path, out_path) as lib:
                elapsed_days = ctypes.c_double(0.0)
                while True:
                    self._check_dll_err(
                        lib, int(lib.swmm_step(ctypes.byref(elapsed_days))), "swmm_step", inp_path.name
                    )
                    if elapsed_days.value <= 0.0:
                        break
                self._check_dll_err(lib, int(lib.swmm_end()), "swmm_end", inp_path.name)
                self._check_dll_err(lib, int(lib.swmm_report()), "swmm_report", inp_path.name)
            return

        from pyswmm import Simulation

        with _SWMM_CALL_LOCK:
            with Simulation(str(inp_path), reportfile=str(rpt_path), outputfile=str(out_path)) as sim:
                for _ in sim:
                    pass

    def build_and_run_verification(
        self,
        cfg: Dict[str, Any],
        sizing: Dict[str, Any],
        m_base: Dict[str, Any],
        epanet_base_parsed: Dict[str, Any],
        swmm_dir: Path,
    ) -> Dict[str, Any]:
        """Translate unregulated gravity/trunk system + tank into SWMM 5.2 FORCE_MAIN DYNWAVE."""
        swmm_inp = swmm_dir / "SWMM_Verification.inp"
        swmm_rpt = swmm_dir / "SWMM_Verification.rpt"
        swmm_out = swmm_dir / "SWMM_Verification.out"

        src = cfg["source_and_storage"]
        topo = cfg["topology"]
        res_id = topo["source_reservoir_id"]
        convert_res = bool(src.get("eps_convert_reservoir_to_tank", True))
        tank_id = topo.get("tank_id", "T1") if convert_res else res_id
        t_floor = float(src["tank_bottom_elev_m"])
        init_depth = float(src["tank_h_max_m"])
        tank_area = float(sizing["tank_area_m2"])
        base_rough = float(cfg["pipes"]["baseline_roughness"])
        hw_or_dw = "H-W" if cfg["pipes"].get("headloss_formula", "H-W") == "H-W" else "D-W"

        ep_nodes = epanet_base_parsed["node_blocks"][0][1]
        ep_links = epanet_base_parsed["link_blocks"][0][1]

        swmm_t1_inflow = max(float(sizing["q_in_lps"]), round(float(sizing["q_h_max_lps"]) * 0.90, 3))
        min_elev = min(j["elev"] for j in m_base["junctions"].values())

        # For large pressurized networks, extend SWMM duration to 72h when the one-time t=0
        # EXTRAN FORCE_MAIN pipe-fill volume exceeds 0.7% of 48h throughput.
        est_pipe_vol_m3 = sum(
            float(p["length"]) * math.pi * ((float(p["diameter"]) / 1000.0) ** 2) / 4.0
            for p in m_base["pipes"].values()
        )
        est_48h_denom_m3 = swmm_t1_inflow * 3.6 * 48.0 + tank_area * init_depth
        end_date_str = (
            "01/04/2026"
            if (est_48h_denom_m3 > 0 and (est_pipe_vol_m3 / est_48h_denom_m3) > 0.007)
            else "01/03/2026"
        )

        def _map_node(nid: str) -> str:
            return tank_id if (convert_res and nid == res_id) else nid

        lines: List[str] = [
            "[TITLE]",
            f"{cfg['project']['title']} - EPA SWMM 5.2 Dynamic-Wave Cross-Verification",
            "",
            "[OPTIONS]",
            "FLOW_UNITS           LPS",
            "INFILTRATION         HORTON",
            "FLOW_ROUTING         DYNWAVE",
            f"FORCE_MAIN_EQUATION  {hw_or_dw}",
            "SURCHARGE_METHOD     EXTRAN",
            "LINK_OFFSETS         DEPTH",
            "MIN_SLOPE            0",
            "ALLOW_PONDING        NO",
            "START_DATE           01/01/2026",
            "START_TIME           00:00:00",
            "REPORT_START_DATE    01/01/2026",
            "REPORT_START_TIME    00:00:00",
            f"END_DATE             {end_date_str}",
            "END_TIME             00:00:00",
            "SWEEP_START          01/01/2026",
            "SWEEP_END            12/31/2026",
            "DRY_DAYS             0",
            "REPORT_STEP          00:15:00",
            "WET_STEP             00:05:00",
            "DRY_STEP             00:05:00",
            "ROUTING_STEP         00:00:01",
            "VARIABLE_STEP        0.50",
            "INERTIAL_DAMPING     PARTIAL",
            "NORMAL_FLOW_LIMITED  BOTH",
            "MIN_SURFAREA         0.01",
            "MAX_TRIALS           20",
            "HEAD_TOLERANCE       0.0005",
            "",
            "[JUNCTIONS]",
            ";Name            Elevation  MaxDepth   InitDepth  SurDepth   Aponded",
        ]

        for jname, j in m_base["junctions"].items():
            init_p = max(0.0, float(ep_nodes.get(jname, {}).get("pressure_m", 0.0)))
            sur_d = max(200.0, init_p + 50.0)
            lines.append(f"{jname:<16} {j['elev']:<10.2f} 1.00       {init_p:<10.2f} {sur_d:<10.2f} 0")

        lines += [
            "",
            "[STORAGE]",
            ";Name            Elev       MaxDepth   InitDepth  Shape      CurveName/Params            N/A      Fevap",
        ]
        extra_res_inflows: Dict[str, float] = {}
        for rid, r in m_base["reservoirs"].items():
            if convert_res and rid == res_id:
                lines.append(
                    f"{tank_id:<16} {t_floor:<10.2f} {src['tank_h_max_m']:<10.2f} {init_depth:<10.2f} "
                    f"FUNCTIONAL 0          0        {tank_area:<10.2f} 0        0"
                )
            else:
                r_floor = float(r["head"]) - 5.0
                lines.append(
                    f"{rid:<16} {r_floor:<10.2f} 10.00      5.00       "
                    f"FUNCTIONAL 0          0        5000.00    0        0"
                )
                extra_res_inflows[rid] = max(0.0, -float(ep_nodes.get(rid, {}).get("demand_lps", 0.0)))

        for tid, t in m_base.get("tanks", {}).items():
            t_area = math.pi * (float(t["diameter"]) / 2.0) ** 2
            lines.append(
                f"{tid:<16} {t['elev']:<10.2f} {t['max_level']:<10.2f} {t['init_level']:<10.2f} "
                f"FUNCTIONAL 0          0        {t_area:<10.2f} 0        0"
            )

        lines += [
            "",
            "[OUTFALLS]",
            ";Name            Elevation  Type       Stage Data       Gated    Route To",
            f"SWMM_OUTFALL     {min_elev - 50.0:<10.2f} FREE                        NO",
            "",
            "[CONDUITS]",
            ";Name            From Node        To Node          Length     Roughness  InOffset   OutOffset  InitFlow   MaxFlow",
        ]

        for pname, p in m_base["pipes"].items():
            n1 = _map_node(p["node1"])
            n2 = _map_node(p["node2"])
            init_q = float(ep_links.get(pname, {}).get("flow_lps", 0.0))
            lines.append(f"{pname:<16} {n1:<16} {n2:<16} {p['length']:<10.2f} 0.012      0          0          {init_q:<10.3f} 0")

        lines += ["", "[XSECTIONS]", ";Link            Shape        Geom1            Geom2      Geom3      Geom4      Barrels"]
        for pname, p in m_base["pipes"].items():
            diam_m = float(p["diameter"]) / 1000.0
            lines.append(f"{pname:<16} FORCE_MAIN   {diam_m:<16.3f} {base_rough:<10.1f} 0          0          1")

        if m_base.get("pumps"):
            lines += ["", "[PUMPS]", ";Name            From Node        To Node          Pump Curve       Status   Startup  Shutoff"]
            for pmp_id, pmp in m_base["pumps"].items():
                n1 = _map_node(pmp["node1"])
                n2 = _map_node(pmp["node2"])
                m_head = re.search(r"HEAD\s+(\S+)", pmp["params"], re.I)
                cid = m_head.group(1) if m_head else next(iter(m_base.get("curves", {})), "*")
                lines.append(f"{pmp_id:<16} {n1:<16} {n2:<16} {cid:<16} ON       0        0")

        if m_base.get("curves"):
            lines += ["", "[CURVES]", ";Name            Type       X-Value    Y-Value"]
            for cid, pts in m_base["curves"].items():
                for idx_pt, (xv, yv) in enumerate(pts):
                    ctype = "PUMP3" if idx_pt == 0 else ""
                    lines.append(f"{cid:<16} {ctype:<10} {xv:<10.3f} {yv:<10.3f}")

        lines += ["", "[INFLOWS]", ";Node            Constituent      TimeSeries       Type     Mfactor  Sfactor  Baseline"]
        if convert_res and res_id in m_base["reservoirs"]:
            lines.append(f"{tank_id:<16} FLOW             \"\"               FLOW     1.0      1.0      {swmm_t1_inflow:.4f}")
        for rid, rq in extra_res_inflows.items():
            lines.append(f"{rid:<16} FLOW             \"\"               FLOW     1.0      1.0      {rq:.4f}")
        for jname, q_lps in sizing["rescaled_peak_lps"].items():
            lines.append(f"{jname:<16} FLOW             \"\"               FLOW     1.0      1.0      {-q_lps:.4f}")

        first_j = next(iter(sizing["rescaled_peak_lps"]))
        lines += [
            "",
            "[OUTLETS]",
            ";Name            From Node        To Node          Offset     Type            QTable/Qcoeff    Qexpon",
            f"DUMMY_OUTLET     {first_j:<16} SWMM_OUTFALL     0          FUNCTIONAL/HEAD 0.0              0.5",
            "",
            "[REPORT]",
            "INPUT      NO",
            "CONTROLS   NO",
            "SUBCATCHMENTS ALL",
            "NODES ALL",
            "LINKS ALL",
            "",
            "[COORDINATES]",
        ]
        for nname, (x, y) in m_base["coordinates"].items():
            nid = _map_node(nname)
            lines.append(f"{nid:<16} {x:<14.2f} {y:<14.2f}")

        swmm_inp.write_text("\n".join(lines), encoding="utf-8")

        swmm_node_heads: Dict[str, float] = {}
        swmm_node_depths: Dict[str, float] = {}
        swmm_link_flows: Dict[str, float] = {}
        swmm_link_vels: Dict[str, float] = {}
        tank_drain_series: List[Dict[str, float]] = []

        if self._dll is not None:
            continuity_err_pct = self._run_via_local_dll(
                swmm_inp, swmm_rpt, swmm_out, tank_id, t_floor, sizing, m_base,
                swmm_node_heads, swmm_node_depths, swmm_link_flows, swmm_link_vels, tank_drain_series
            )
        else:
            continuity_err_pct = self._run_via_pyswmm(
                swmm_inp, swmm_rpt, tank_id, t_floor, sizing, m_base,
                swmm_node_heads, swmm_node_depths, swmm_link_flows, swmm_link_vels, tank_drain_series
            )

        comp_rows: List[Dict[str, Any]] = []
        for jname in sizing["rescaled_peak_lps"]:
            ep_h = float(ep_nodes[jname]["head_m"])
            ep_p = float(ep_nodes[jname]["pressure_m"])
            sw_h = swmm_node_heads.get(jname, float("nan"))
            sw_p = swmm_node_depths.get(jname, float("nan"))
            diff_h = sw_h - ep_h
            rel = (diff_h / ep_h * 100.0) if ep_h else 0.0
            comp_rows.append({
                "Element_Type": "Junction",
                "Element_ID": jname,
                "EPANET_HGL_m": round(ep_h, 3),
                "SWMM_HGL_m": round(sw_h, 3),
                "HGL_Diff_m": round(diff_h, 3),
                "EPANET_Val": round(ep_p, 3),
                "SWMM_Val": round(sw_p, 3),
                "Metric": "Pressure_Head_m",
                "Rel_Diff_pct": round(rel, 3),
                "Notes": f"{self.prov.active_backend}; EXTRAN surcharge/Preissmann scope; no active PRVs",
            })

        for pname in m_base["pipes"]:
            ep_q = float(ep_links[pname]["flow_lps"])
            ep_v = float(ep_links[pname]["velocity_mps"])
            sw_q = swmm_link_flows.get(pname, float("nan"))
            sw_v = swmm_link_vels.get(pname, float("nan"))
            rel_q = ((abs(sw_q) - abs(ep_q)) / max(abs(ep_q), 1e-6)) * 100.0
            comp_rows.append({
                "Element_Type": "Pipe",
                "Element_ID": pname,
                "EPANET_HGL_m": "",
                "SWMM_HGL_m": "",
                "HGL_Diff_m": "",
                "EPANET_Val": round(ep_q, 3),
                "SWMM_Val": round(sw_q, 3),
                "Metric": f"Flow_LPS (v_EP={ep_v:.2f}, v_SW={sw_v:.2f} m/s)",
                "Rel_Diff_pct": round(rel_q, 2),
                "Notes": f"SWMM 5.2 Dynamic Wave FORCE_MAIN ({hw_or_dw})",
            })

        csv_path = swmm_dir / "epanet_vs_swmm_comparison.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(comp_rows[0].keys()))
            writer.writeheader()
            writer.writerows(comp_rows)

        return {
            "inp_path": swmm_inp,
            "rpt_path": swmm_rpt,
            "csv_path": csv_path,
            "continuity_error_pct": continuity_err_pct,
            "comparison_rows": comp_rows,
            "tank_drain_series": tank_drain_series,
            "backend": self.prov.active_backend,
        }

    def _run_via_local_dll(
        self,
        swmm_inp: Path,
        swmm_rpt: Path,
        swmm_out: Path,
        tank_id: str,
        t_floor: float,
        sizing: Dict[str, Any],
        m_base: Dict[str, Any],
        swmm_node_heads: Dict[str, float],
        swmm_node_depths: Dict[str, float],
        swmm_link_flows: Dict[str, float],
        swmm_link_vels: Dict[str, float],
        tank_drain_series: List[Dict[str, float]],
    ) -> float:
        SWMM_NODE = 2
        SWMM_LINK = 3
        NODE_DEPTH = 303
        NODE_HEAD = 304
        LINK_FLOW = 410
        LINK_VEL = 412

        with self._open_dll_session(swmm_inp, swmm_rpt, swmm_out) as lib:
            tank_idx = lib.swmm_getIndex(SWMM_NODE, tank_id.encode("utf-8"))
            j_idx = {j: lib.swmm_getIndex(SWMM_NODE, j.encode("utf-8")) for j in sizing["rescaled_peak_lps"]}
            p_idx = {p: lib.swmm_getIndex(SWMM_LINK, p.encode("utf-8")) for p in m_base["pipes"]}

            elapsed_days = ctypes.c_double(0.0)
            snapshot_taken = False
            last_hr = -1
            while True:
                self._check_dll_err(
                    lib, int(lib.swmm_stride(300, ctypes.byref(elapsed_days))), "swmm_stride", swmm_inp.name
                )
                elapsed_h = elapsed_days.value * 24.0
                hr_int = int(round(elapsed_h))
                if abs(elapsed_h - hr_int) < 0.05 and hr_int != last_hr:
                    last_hr = hr_int
                    td = float(lib.swmm_getValue(NODE_DEPTH, tank_idx))
                    tank_drain_series.append({
                        "hour": float(hr_int),
                        "tank_depth_m": round(td, 4),
                        "tank_head_m": round(t_floor + td, 4),
                    })
                if not snapshot_taken and elapsed_h >= 1.0:
                    snapshot_taken = True
                    for jname, idx in j_idx.items():
                        swmm_node_heads[jname] = float(lib.swmm_getValue(NODE_HEAD, idx))
                        swmm_node_depths[jname] = float(lib.swmm_getValue(NODE_DEPTH, idx))
                    for pname, idx in p_idx.items():
                        q = float(lib.swmm_getValue(LINK_FLOW, idx))
                        swmm_link_flows[pname] = q
                        v = float(lib.swmm_getValue(LINK_VEL, idx))
                        if v <= 0.0:
                            diam_m = float(m_base["pipes"][pname]["diameter"]) / 1000.0
                            v = abs(q / 1000.0) / (math.pi * diam_m * diam_m / 4.0)
                        swmm_link_vels[pname] = v
                if elapsed_days.value <= 0.0:
                    break

            self._check_dll_err(lib, int(lib.swmm_end()), "swmm_end", swmm_inp.name)
            runoff_err = ctypes.c_float(0.0)
            flow_err = ctypes.c_float(0.0)
            qual_err = ctypes.c_float(0.0)
            lib.swmm_getMassBalErr(ctypes.byref(runoff_err), ctypes.byref(flow_err), ctypes.byref(qual_err))
            self._check_dll_err(lib, int(lib.swmm_report()), "swmm_report", swmm_inp.name)
            return round(float(flow_err.value), 4)

    def _run_via_pyswmm(
        self,
        swmm_inp: Path,
        swmm_rpt: Path,
        tank_id: str,
        t_floor: float,
        sizing: Dict[str, Any],
        m_base: Dict[str, Any],
        swmm_node_heads: Dict[str, float],
        swmm_node_depths: Dict[str, float],
        swmm_link_flows: Dict[str, float],
        swmm_link_vels: Dict[str, float],
        tank_drain_series: List[Dict[str, float]],
    ) -> float:
        from pyswmm import Links, Nodes, Simulation

        with _SWMM_CALL_LOCK:
            with Simulation(str(swmm_inp), str(swmm_rpt)) as sim:
                nodes = Nodes(sim)
                links = Links(sim)
                t_start = sim.start_time
                snapshot_taken = False
                last_hr = -1
                for _ in sim:
                    elapsed_h = (sim.current_time - t_start).total_seconds() / 3600.0
                    hr_int = int(round(elapsed_h))
                    if abs(elapsed_h - hr_int) < 0.02 and hr_int != last_hr:
                        last_hr = hr_int
                        td = float(nodes[tank_id].depth)
                        tank_drain_series.append({
                            "hour": float(hr_int),
                            "tank_depth_m": round(td, 4),
                            "tank_head_m": round(t_floor + td, 4),
                        })
                    if not snapshot_taken and elapsed_h >= 1.0:
                        snapshot_taken = True
                        for jname in sizing["rescaled_peak_lps"]:
                            swmm_node_heads[jname] = float(nodes[jname].head)
                            swmm_node_depths[jname] = float(nodes[jname].depth)
                        for pname, p in m_base["pipes"].items():
                            q = float(links[pname].flow)
                            swmm_link_flows[pname] = q
                            diam_m = float(p["diameter"]) / 1000.0
                            swmm_link_vels[pname] = abs(q / 1000.0) / (math.pi * diam_m * diam_m / 4.0)

        parsed = parse_swmm_rpt(swmm_rpt)
        if not parsed["continuity_found"] or parsed["continuity_error_pct"] is None:
            return float("nan")
        return float(parsed["continuity_error_pct"])
