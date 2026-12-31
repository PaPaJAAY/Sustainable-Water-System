"""Direct headless unit tests for SWMM/EPANET solver reliability, .rpt parsing & HydraulicGraph."""
from __future__ import annotations

import copy
import sys
import types
from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def test_swmm_runtime_unification_and_strict_version_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from drainage.swmm_drainage_runner import LocalSwmmDrainageBackend
    from solvers import (
        EngineSourceProvenance,
        EpanetBackend,
        SwmmBackend,
        locate_external_sources,
        parse_epanet_sources,
        parse_swmm_sources,
    )

    ext_root = locate_external_sources()
    assert ext_root is not None

    sw_prov = parse_swmm_sources(ext_root)
    assert sw_prov.header_version_code == 52004
    assert sw_prov.header_version_str == "5.2.4"

    sw_backend = SwmmBackend(sw_prov)
    dr_backend = LocalSwmmDrainageBackend()
    assert sw_backend.prov.version_verified is True
    assert sw_backend.prov.runtime_version_code == 52004
    assert dr_backend.version_verified is True
    assert dr_backend.runtime_version_code == 52004
    assert dr_backend.meta["header_version_code"] == 52004
    assert dr_backend.meta["header_version_str"] == "5.2.4"
    assert dr_backend._dll is sw_backend.dll_handle

    # Mismatched header version must fail verification honestly
    sw_mismatch = copy.deepcopy(sw_prov)
    sw_mismatch.header_version_code = 52003
    SwmmBackend(sw_mismatch)
    assert sw_mismatch.version_verified is False

    # Missing header version must fail verification honestly for both SWMM & EPANET
    sw_missing = EngineSourceProvenance(engine="EPA_SWMM", root_dir=sw_prov.root_dir, header_version_code=None)
    SwmmBackend(sw_missing)
    assert sw_missing.version_verified is False

    ep_prov = parse_epanet_sources(ext_root)
    ep_missing = EngineSourceProvenance(engine="EPANET", root_dir=ep_prov.root_dir, header_version_code=None)
    EpanetBackend(ep_missing)
    assert ep_missing.version_verified is False

    # Unverified PySWMM fallback must report version_verified=False and runtime_version_code=None
    sw_fallback = copy.deepcopy(sw_prov)
    monkeypatch.setitem(sys.modules, "pyswmm", types.SimpleNamespace())
    monkeypatch.setattr(Path, "rglob", lambda self, pat: [])
    SwmmBackend(sw_fallback)
    assert sw_fallback.active_backend == "pyswmm_toolkit"
    assert sw_fallback.runtime_version_code is None
    assert sw_fallback.version_verified is False
    monkeypatch.undo()

    # Unified SwmmBackend.run_inp executes a minimal drainage .inp cleanly
    inp_p = tmp_path / "min_swmm.inp"
    rpt_p = tmp_path / "min_swmm.rpt"
    out_p = tmp_path / "min_swmm.out"
    inp_p.write_text(
        "\n".join([
            "[TITLE]",
            "Minimal SWMM Check",
            "",
            "[OPTIONS]",
            "FLOW_UNITS LPS",
            "FLOW_ROUTING DYNWAVE",
            "START_DATE 01/01/2026",
            "START_TIME 00:00:00",
            "END_DATE 01/01/2026",
            "END_TIME 01:00:00",
            "REPORT_STEP 00:15:00",
            "WET_STEP 00:05:00",
            "DRY_STEP 00:05:00",
            "ROUTING_STEP 00:00:05",
            "",
            "[JUNCTIONS]",
            "J1 10.0 3.0 0 0 0",
            "",
            "[OUTFALLS]",
            "OUT1 9.0 FREE NO",
            "",
            "[CONDUITS]",
            "C1 J1 OUT1 100.0 0.013 0 0 0 0",
            "",
            "[XSECTIONS]",
            "C1 CIRCULAR 0.300 0 0 0 1",
            "",
            "[INFLOWS]",
            'J1 FLOW "" FLOW 1.0 1.0 5.0',
            "",
            "[REPORT]",
            "NODES ALL",
            "LINKS ALL",
        ]),
        encoding="utf-8",
    )
    sw_backend.run_inp(inp_p, rpt_p, out_p)
    assert rpt_p.exists() and rpt_p.stat().st_size > 0


def test_canonical_swmm_rpt_parser_and_fail_closed_continuity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from drainage.swmm_drainage_runner import parse_drainage_swmm_rpt, run_drainage_swmm_verification
    from reporting.qa_qc import parse_swmm_rpt_continuity, run_qa_qc_audit
    from solvers import is_swmm_continuity_within_tol, parse_swmm_rpt

    healthy_rpt = tmp_path / "healthy.rpt"
    healthy_rpt.write_text(
        "\n".join([
            "  EPA STORM WATER MANAGEMENT MODEL - VERSION 5.2 (Build 5.2.4)",
            "  Note: custom junction ERR_NODE_1 reported zero estimation error margin.",
            "",
            "  **************************        Volume         Volume",
            "  Flow Routing Continuity        hectare-m      10^6 ltr",
            "  **************************     ---------     ---------",
            "  External Inflow ..........         0.010         0.100",
            "  Outflow ..................         0.010         0.100",
            "  Continuity Error (%) .....        -0.025",
            "",
            "  No nodes were flooded.",
            "",
            "  Link Flow Summary",
            "  *****************",
            "  Link             Type         MaxFlow  Day  Hr:Min   MaxVel   Max/FullFlow  Max/FullDepth",
            "  C1               CONDUIT        12.50   0   00:15     1.42           0.45           0.47",
        ]),
        encoding="utf-8",
    )

    p_core = parse_swmm_rpt(healthy_rpt)
    p_drain = parse_drainage_swmm_rpt(healthy_rpt)
    p_qa = parse_swmm_rpt_continuity(healthy_rpt)
    assert p_core == p_drain
    assert p_core["continuity_found"] is True
    assert p_core["continuity_error_pct"] == -0.025
    assert p_core["errors"] == []
    assert p_qa == {"continuity_error_pct": -0.025, "continuity_found": True, "errors": []}
    assert len(p_core["link_summary"]) == 1 and p_core["link_summary"][0]["link_id"] == "C1"

    # Real SWMM 5.2 Flow Routing Continuity with same-line units must parse even when Runoff Quantity Continuity appears earlier
    real_swmm52_rpt = tmp_path / "real_swmm52.rpt"
    real_swmm52_rpt.write_text(
        "\n".join([
            "  **************************        Volume         Depth",
            "  Runoff Quantity Continuity     hectare-m            mm",
            "  **************************     ---------     ---------",
            "  Continuity Error (%) .....         0.000",
            "",
            "  **************************        Volume        Volume",
            "  Flow Routing Continuity        hectare-m      10^6 ltr",
            "  **************************     ---------     ---------",
            "  Dry Weather Inflow .......         0.005         0.050",
            "  Continuity Error (%) .....        -0.412",
            "",
            "  Highest Flow Instability Indexes",
        ]),
        encoding="utf-8",
    )
    p_real52 = parse_swmm_rpt(real_swmm52_rpt)
    assert p_real52["continuity_found"] is True
    assert p_real52["continuity_error_pct"] == -0.412

    # Presence of Runoff Quantity Continuity WITHOUT Flow Routing Continuity must fail closed
    runoff_only_rpt = tmp_path / "runoff_only.rpt"
    runoff_only_rpt.write_text(
        "\n".join([
            "  **************************        Volume         Depth",
            "  Runoff Quantity Continuity     hectare-m            mm",
            "  **************************     ---------     ---------",
            "  Continuity Error (%) .....         0.000",
        ]),
        encoding="utf-8",
    )
    p_ro = parse_swmm_rpt(runoff_only_rpt)
    assert p_ro["continuity_found"] is False
    assert p_ro["continuity_error_pct"] is None
    assert is_swmm_continuity_within_tol(p_ro, 1.0) is False

    # Structured errors + node flooding extraction
    errored_rpt = tmp_path / "errored.rpt"
    errored_rpt.write_text(
        "\n".join([
            "  ERROR 200: one or more errors in input file.",
            "  Flow Routing Continuity",
            "  ***********************",
            "  Continuity Error (%) .....  12.500",
            "",
            "  Node Flooding Summary",
            "  *********************",
            "  J_FLOOD           1.25      18.400   0  00:15     0.500     0.000",
        ]),
        encoding="utf-8",
    )
    p_err = parse_swmm_rpt(errored_rpt)
    assert p_err["continuity_found"] is True
    assert p_err["continuity_error_pct"] == 12.5
    assert len(p_err["errors"]) == 1 and "ERROR 200:" in p_err["errors"][0]
    assert len(p_err["flooded_nodes"]) == 1 and p_err["flooded_nodes"][0]["node_id"] == "J_FLOOD"

    # Consistent <= tolerance boundary across QA/QC & drainage
    boundary_rpt = tmp_path / "boundary.rpt"
    boundary_rpt.write_text(
        "\n".join([
            "  Flow Routing Continuity",
            "  ***********************",
            "  Continuity Error (%) .....   1.000",
        ]),
        encoding="utf-8",
    )
    assert is_swmm_continuity_within_tol(parse_swmm_rpt(boundary_rpt), 1.0) is True

    # Missing Flow Routing Continuity must fail closed across both Module A QA/QC & Module B drainage
    truncated_rpt = tmp_path / "truncated.rpt"
    truncated_rpt.write_text("  EPA SWMM incomplete run aborted prematurely.\n", encoding="utf-8")
    p_trunc = parse_swmm_rpt(truncated_rpt)
    assert p_trunc["continuity_found"] is False
    assert p_trunc["continuity_error_pct"] is None

    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 60.0, "delta_h_max_m": 25.0, "v_max_mps": 2.5, "u_sc_mps": 0.05, "swmm_continuity_tol_pct": 1.0})
    cfg["source_and_storage"].update({"tank_h_min_m": 0.5, "tank_h_max_m": 4.5})
    sizing = {"rescaled_peak_lps": {"J1": 1.0}}
    ep_stub = {
        "parsed": {
            "node_blocks": [("0:00", {"J1": {"demand_lps": 1.0, "head_m": 130.0, "pressure_m": 30.0}, "T1": {"demand_lps": 0.0, "head_m": 103.0, "pressure_m": 3.0}})],
            "link_blocks": [("0:00", {"P1": {"flow_lps": 1.0, "velocity_mps": 0.5, "headloss_m_per_km": 1.0}})],
            "warnings": [],
        }
    }
    qa = run_qa_qc_audit(cfg, sizing, ep_stub, ep_stub, ep_stub, ep_stub, {"rpt_path": truncated_rpt}, prv_ids=[])
    assert qa["swmm_continuity_found"] is False
    assert qa["swmm_continuity_error_pct"] is None
    assert qa["swmm_continuity_pass"] is False

    qa_bnd = run_qa_qc_audit(cfg, sizing, ep_stub, ep_stub, ep_stub, ep_stub, {"rpt_path": boundary_rpt}, prv_ids=[])
    assert qa_bnd["swmm_continuity_pass"] is True

    import drainage.swmm_drainage_runner as sdr

    class _StubTruncBackend:
        active_backend = "stub"
        active_binary_path = "stub"
        meta = {"header_version_code": 52004, "header_version_str": "5.2.4"}
        runtime_version_code = 52004
        version_verified = True

        def run_inp(self, inp_path: Path, rpt_path: Path, out_path: Path) -> None:
            rpt_path.write_text("  Simulation truncated.\n", encoding="utf-8")

    monkeypatch.setattr(sdr, "LocalSwmmDrainageBackend", lambda external_sources_dir=None: _StubTruncBackend())
    dcfg = yaml.safe_load((ENGINE_DIR / "drainage" / "drainage_config_template.yaml").read_text(encoding="utf-8"))
    solved_min = {
        "system_type": "stormwater",
        "nodes": {
            "N1": {"type": "manhole", "invert_elev_m": 10.0, "manhole_depth_m": 2.0, "local_san_peak_lps": 0.0},
            "O1": {"type": "outfall", "invert_elev_m": 9.0, "manhole_depth_m": 2.0, "local_san_peak_lps": 0.0},
        },
        "reaches": [
            {
                "reach_id": "R1",
                "node_from": "N1",
                "node_to": "O1",
                "q_storm_lps": 5.0,
                "invert_up_m": 10.0,
                "invert_dn_m": 9.0,
                "length_m": 50.0,
                "manning_n": 0.013,
                "shape": "circular",
                "di_mm": 300.0,
            }
        ],
    }
    dres = run_drainage_swmm_verification(dcfg, solved_min, tmp_path / "drain_trunc")
    assert dres["header_version_code"] == 52004
    assert dres["header_version_str"] == "5.2.4"
    assert dres["continuity_found"] is False
    assert dres["continuity_error_pct"] is None
    assert dres["continuity_pass"] is False
    assert dres["overall_pass"] is False


def test_hydraulic_graph_closed_link_hgl_and_n1_status_consistency(tmp_path: Path) -> None:
    from hydraulics.reliability import (
        _build_active_undirected_links,
        _tarjan_find_bridges,
        design_isolation_valve_plan,
        identify_critical_break_candidates,
        run_n_minus_1_reliability_audit,
    )
    from hydraulics.sizing import compute_engineering_sizing
    from remediation.topology import validate_network_topology, verify_zero_parallel_bypass
    from reporting.profiles import build_wds_hgl_profile
    from solvers import HydraulicGraph, parse_epanet_inp, write_epanet_inp

    # Network where short direct path R1 -> J_LOW (P_SHORT) is CLOSED,
    # forcing true open flow through J_HIGH -> J_MID -> J_INLET -> PRV1 -> J_LOW
    m_peak = {
        "title": "ClosedLinkTest",
        "junctions": {
            "J_HIGH": {"elev": 95.0, "demand": 1.0, "pattern": ""},
            "J_MID": {"elev": 92.0, "demand": 1.0, "pattern": ""},
            "J_INLET": {"elev": 90.0, "demand": 0.0, "pattern": ""},
            "J_LOW": {"elev": 50.0, "demand": 2.0, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 120.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J_HIGH", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P2": {"node1": "J_HIGH", "node2": "J_MID", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P3": {"node1": "J_MID", "node2": "J_INLET", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P_SHORT": {"node1": "R1", "node2": "J_LOW", "length": 50.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Closed"},
        },
        "pumps": {},
        "valves": {
            "PRV1": {"node1": "J_INLET", "node2": "J_LOW", "diameter": 100.0, "type": "PRV", "setting": 30.0, "minor_loss": 0.0, "status": "Active"},
        },
        "status": {},
        "coordinates": {"R1": (0.0, 0.0), "J_HIGH": (100.0, 0.0), "J_MID": (200.0, 0.0), "J_INLET": (300.0, 0.0), "J_LOW": (300.0, -50.0)},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W"},
    }
    ep_node_vals = {
        "R1": {"demand_lps": -4.0, "head_m": 120.0, "pressure_m": 0.0},
        "J_HIGH": {"demand_lps": 1.0, "head_m": 119.5, "pressure_m": 24.5},
        "J_MID": {"demand_lps": 1.0, "head_m": 119.0, "pressure_m": 27.0},
        "J_INLET": {"demand_lps": 0.0, "head_m": 118.8, "pressure_m": 28.8},
        "J_LOW": {"demand_lps": 2.0, "head_m": 80.0, "pressure_m": 30.0},
    }
    ep_stub = {"parsed": {"node_blocks": [("0:00", ep_node_vals)], "link_blocks": [("0:00", {})]}}
    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["demographics"].update({"resident_population": 800, "population": 800, "resident_per_capita_lpd": 200.0, "per_capita_demand_lpd": 200.0})
    cfg["topology"]["source_reservoir_id"] = "R1"
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 50.0})
    cfg["source_and_storage"].update({"spring_inflow_lps": 4.0, "tank_bottom_elev_m": 115.0, "tank_h_max_head_m": 121.0})
    cfg["n_minus_1"] = {"enabled": True, "p_min_emerg_m": 5.0, "n_minus_1_demand_basis": "Q_g_max", "top_k": 4}
    sizing = compute_engineering_sizing(cfg, m_peak)
    sizing["rescaled_peak_lps"] = {"J_HIGH": 1.0, "J_MID": 1.0, "J_LOW": 2.0}
    prvs = [{"id": "PRV1", "dummy_node": "J_INLET", "downstream_node": "J_LOW", "setting_m": 30.0}]

    prof = build_wds_hgl_profile(cfg, sizing, m_peak, prvs, ep_stub, ep_stub)
    assert prof["path_nodes"] == ["R1", "J_HIGH", "J_MID", "J_INLET", "J_LOW"]
    assert len(prof["prv_steps"]) == 1 and prof["prv_steps"][0]["prv_id"] == "PRV1"
    assert prof["total_distance_m"] == 300.0

    # [STATUS] override closing an inline-Open pipe must also be excluded across HGL + N-1 reliability
    m_status = copy.deepcopy(m_peak)
    m_status["pipes"]["P_SHORT"]["status"] = "Open"
    m_status["status"] = {"P_SHORT": "CLOSED"}
    prof_status = build_wds_hgl_profile(cfg, sizing, m_status, prvs, ep_stub, ep_stub)
    assert prof_status["path_nodes"] == ["R1", "J_HIGH", "J_MID", "J_INLET", "J_LOW"]

    # Round-trip [STATUS] through .inp writer/parser
    inp_p = tmp_path / "status_rt.inp"
    write_epanet_inp(m_status, inp_p)
    parsed_inp = parse_epanet_inp(inp_p)
    assert parsed_inp["status"].get("P_SHORT") == "CLOSED"

    # N-1 candidate selection & isolation valve plan must respect [STATUS] CLOSED & break overrides
    cands_st = identify_critical_break_candidates(m_status)
    assert "P_SHORT" not in {c["pipe_id"] for c in cands_st["selected_break_candidates"]}
    valve_plan_st = design_isolation_valve_plan(m_status)
    assert "P_SHORT" not in {v["pipe_id"] for v in valve_plan_st["valves"]}

    # Pre-existing [STATUS] OPEN override on a broken bridge pipe must not defeat pipe break closure
    m_open_override = copy.deepcopy(m_peak)
    m_open_override["status"] = {"P1": "OPEN", "P_SHORT": "CLOSED"}
    n1_override = run_n_minus_1_reliability_audit(cfg, sizing, m_open_override, ep_backend=None, work_dir=tmp_path / "n1_st")
    sc_p1 = next(s for s in n1_override["scenarios"] if s["broken_pipe_id"] == "P1")
    assert sc_p1["disconnected_count"] == 4

    # Closed valve & closed pump shortcuts must also be ignored in HGL tracing & bypass checks
    m_v = copy.deepcopy(m_peak)
    m_v["valves"]["V_ISO"] = {"node1": "J_HIGH", "node2": "J_LOW", "diameter": 100.0, "type": "TCV", "setting": 0.0, "minor_loss": 0.0, "status": "Closed"}
    m_v["pumps"]["PMP_OFF"] = {"node1": "R1", "node2": "J_LOW", "params": "HEAD C1 CLOSED"}
    prof_vp = build_wds_hgl_profile(cfg, sizing, m_v, prvs, ep_stub, ep_stub)
    assert prof_vp["path_nodes"] == ["R1", "J_HIGH", "J_MID", "J_INLET", "J_LOW"]

    zones = [{"name": "High", "junctions": ["J_HIGH", "J_MID", "J_INLET"]}, {"name": "Low", "junctions": ["J_LOW"]}]
    byp_closed = verify_zero_parallel_bypass(m_v, zones)
    assert byp_closed["passed"] is True

    # Opening the non-PRV cross-zone valve triggers bypass detection
    m_v["valves"]["V_ISO"]["status"] = "Active"
    byp_open = verify_zero_parallel_bypass(m_v, zones)
    assert byp_open["passed"] is False

    # Topology & N-1 active undirected graph consistency
    assert validate_network_topology(m_peak)["valid"] is True
    adj_n1, _ = _build_active_undirected_links(m_peak)
    assert "P_SHORT" not in [edge[1] for nbrs in adj_n1.values() for edge in nbrs]
    bridges = _tarjan_find_bridges(adj_n1)
    assert {"P1", "P2", "P3", "PRV1"}.issubset(bridges)
    assert len(HydraulicGraph.from_model(m_peak, directed=False).bfs_reachable({"R1"})) == 5


def test_epanet_solve_model_seam_calibration_rollback_and_n1_pda(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hydraulics.reliability import run_n_minus_1_reliability_audit
    from hydraulics.sizing import compute_engineering_sizing
    from remediation.calibration import remediate_and_calibrate
    from solvers import EpanetBackend, locate_external_sources, parse_epanet_sources

    ext_root = locate_external_sources()
    ep_backend = EpanetBackend(parse_epanet_sources(ext_root))
    assert ep_backend.prov.version_verified is True

    model = {
        "title": "SolveModelTest",
        "junctions": {
            "J1": {"elev": 80.0, "demand": 2.0, "pattern": ""},
            "J2": {"elev": 80.0, "demand": 2.0, "pattern": ""},
        },
        "reservoirs": {"R1": {"head": 115.0, "pattern": ""}},
        "tanks": {},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J1", "length": 150.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P2": {"node1": "J1", "node2": "J2", "length": 150.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P3": {"node1": "R1", "node2": "J2", "length": 180.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "curves": {},
        "controls": [],
        "patterns": {},
        "status": {},
        "times": {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"},
        "options": {"UNITS": "LPS", "HEADLOSS": "H-W", "SPECIFIC GRAVITY": "1.0", "VISCOSITY": "1.0", "TRIALS": "100", "ACCURACY": "0.001", "UNBALANCED": "Continue 10"},
        "coordinates": {"R1": (500000.0, 4200000.0), "J1": (500150.0, 4200000.0), "J2": (500150.0, 4200150.0)},
        "vertices": {},
    }

    # 1. keep_files=True persists .inp/.rpt and removes transient .bin
    keep_dir = tmp_path / "ep_keep"
    res_keep = ep_backend.solve_model(model, keep_dir, "KeepRun", keep_files=True)
    assert res_keep["inp_path"].exists()
    assert res_keep["rpt_path"].exists()
    assert not (keep_dir / "KeepRun.bin").exists()
    assert res_keep["parsed"]["node_blocks"]
    assert "J1" in res_keep["parsed"]["node_blocks"][0][1]

    # 2. run_inp cleans up .bin inside try/finally even when native DLL raises an error
    err_bin = tmp_path / "err_cleanup.bin"
    err_rpt = tmp_path / "err_cleanup.rpt"
    err_bin.write_bytes(b"transient")
    orig_dll = ep_backend._dll
    failing_dll = types.SimpleNamespace(
        EN_createproject=lambda ref: 0,
        EN_runproject=lambda ph, inp_b, rpt_b, bin_b, cb: 200,
        EN_deleteproject=lambda ph: 0,
    )
    monkeypatch.setattr(ep_backend, "_dll", failing_dll)
    with pytest.raises(RuntimeError, match="EN_runproject error 200"):
        ep_backend.run_inp(res_keep["inp_path"], err_rpt)
    assert not err_bin.exists()
    monkeypatch.setattr(ep_backend, "_dll", orig_dll)

    # 3. keep_files=False cleans up files & returns parsed blocks
    res_tmp = ep_backend.solve_model(model, None, "TmpRun", keep_files=False)
    assert res_tmp["inp_path"] is None and res_tmp["rpt_path"] is None
    assert "J2" in res_tmp["parsed"]["node_blocks"][0][1]

    # 4. Calibration, rollback path, and N-1 PDA contingency delegate through solve_model()
    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["demographics"].update({"resident_population": 800, "population": 800, "resident_per_capita_lpd": 200.0, "per_capita_demand_lpd": 200.0})
    cfg["source_and_storage"].update({"spring_inflow_lps": 4.0, "tank_bottom_elev_m": 110.0, "tank_h_min_m": 0.5, "tank_h_max_m": 4.5, "tank_init_level_m": 2.5, "tank_h_min_head_m": 112.0, "tank_h_max_head_m": 115.0})
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 50.0, "delta_h_max_m": 20.0, "v_max_mps": 2.5, "u_sc_mps": 0.05})
    cfg["zoning"].update({"mode": "manual", "zones": [{"name": "Z1", "junctions": ["J1", "J2"]}], "prvs": []})
    cfg["n_minus_1"] = {"enabled": True, "p_min_emerg_m": 5.0, "n_minus_1_demand_basis": "Q_g_max", "top_k": 3}

    sizing = compute_engineering_sizing(cfg, model)
    calls = {"count": 0}
    orig_solve = ep_backend.solve_model

    def _spy_solve(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        calls["count"] += 1
        return orig_solve(*args, **kwargs)

    monkeypatch.setattr(ep_backend, "solve_model", _spy_solve)

    cal_res = remediate_and_calibrate(cfg, sizing, model, ep_backend, tmp_path / "cal", auto_calibrate=True)
    assert cal_res["calibration_summary"]["convergence_status"] == "CONVERGED"
    assert calls["count"] >= 2

    calls["count"] = 0
    n1_res = run_n_minus_1_reliability_audit(cfg, sizing, cal_res["m_peak"], ep_backend=ep_backend, work_dir=tmp_path / "n1")
    assert n1_res["enabled"] is True
    assert calls["count"] >= 1

    # Exercise rollback path (iteration 1 degrades vs iteration 0, triggering rolled_back_to_best=True via solve_model)
    cfg_rb = copy.deepcopy(cfg)
    cfg_rb["calibration"].update({"max_iterations": 2, "stagnation_limit": 5, "non_convergence_policy": "best_candidate"})
    cfg_rb["zoning"] = {
        "mode": "manual",
        "zones": [{"name": "Z_PRV", "junctions": ["J1", "J2"]}],
        "prvs": [{"id": "PRV1", "pipe_id": "P1", "upstream_node": "R1", "downstream_node": "J1", "dummy_node": "P1_V", "diameter_mm": 150.0, "setting_m": 12.0}],
    }
    rb_calls: list[str] = []

    def _spy_rb_solve(m_arg: Dict[str, Any], wdir: Path, stem: str, **kwargs: Any) -> Dict[str, Any]:
        rb_calls.append(stem)
        call_num = len(rb_calls)
        p_j1 = 14.0 if call_num <= 2 else 11.0
        p_j2 = 20.0
        return {
            "parsed": {
                "node_blocks": [("0:00", {
                    "J1": {"pressure_m": p_j1, "head_m": 80.0 + p_j1, "demand_lps": 2.0},
                    "J2": {"pressure_m": p_j2, "head_m": 80.0 + p_j2, "demand_lps": 2.0},
                })],
                "link_blocks": [("0:00", {
                    lid: {"flow_lps": 2.0, "velocity_mps": 0.5, "headloss_m_per_km": 1.0}
                    for lid in m_arg.get("pipes", {})
                })],
                "warnings": [],
            },
            "inp_path": Path(wdir) / f"{stem}.inp",
            "rpt_path": Path(wdir) / f"{stem}.rpt",
        }

    monkeypatch.setattr(ep_backend, "solve_model", _spy_rb_solve)
    rb_res = remediate_and_calibrate(cfg_rb, sizing, model, ep_backend, tmp_path / "cal_rb", auto_calibrate=True)
    assert rb_res["calibration_summary"]["rolled_back_to_best"] is True
    assert rb_calls[-2:] == ["Remediated_Peak", "Remediated_Min"]


def test_calibration_upsizes_on_partial_headroom_and_delta_h_violations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hydraulics import compute_engineering_sizing
    from remediation import remediate_and_calibrate
    from solvers import EpanetBackend, locate_external_sources, parse_epanet_sources

    ext_root = locate_external_sources()
    assert ext_root is not None
    ep_backend = EpanetBackend(parse_epanet_sources(ext_root))

    # Build a 2-junction zoned model where J2 fails both low P (<15 m) with partial top headroom (1.0 m < 4.0 m)
    # and excessive diurnal head swing Delta_H (19.0 m > 15.0 m) while velocity stays below v_max=2.0 m/s.
    model = {
        "title": "Partial Headroom & Delta_H Upsize Test",
        "junctions": {
            "J1": {"elev": 100.0, "demand": 2.0, "x": 100.0, "y": 0.0},
            "J2": {"elev": 105.0, "demand": 6.0, "x": 300.0, "y": 0.0},
        },
        "reservoirs": {"R1": {"head": 152.0, "x": 0.0, "y": 0.0}},
        "tanks": {},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J1", "length": 100.0, "diameter": 150.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
            "P2": {"node1": "J1", "node2": "J2", "length": 400.0, "diameter": 80.0, "roughness": 120.0, "minor_loss": 0.0, "status": "Open"},
        },
        "pumps": {},
        "valves": {},
        "coordinates": {"R1": (0.0, 0.0), "J1": (100.0, 0.0), "J2": (300.0, 0.0)},
        "patterns": {"1": [1.0] * 24},
        "options": {"HEADLOSS": "H-W", "UNITS": "LPS"},
    }
    cfg = yaml.safe_load((ENGINE_DIR / "config_template.yaml").read_text(encoding="utf-8"))
    cfg["topology"].update({"source_reservoir_id": "R1", "primary_feed_pipe_id": "P1"})
    cfg["demographics"].update({"resident_population": 800, "population": 800, "resident_per_capita_lpd": 200.0, "per_capita_demand_lpd": 200.0})
    cfg["source_and_storage"].update({"spring_inflow_lps": 4.0, "tank_bottom_elev_m": 150.0, "tank_h_min_m": 0.5, "tank_h_max_m": 4.5, "tank_init_level_m": 2.5, "tank_h_min_head_m": 152.0, "tank_h_max_head_m": 153.0})
    cfg["criteria"].update({"p_min_m": 15.0, "p_max_m": 50.0, "delta_h_max_m": 15.0, "v_max_mps": 2.0, "u_sc_mps": 0.05})
    cfg["zoning"] = {
        "mode": "manual",
        "zones": [{"name": "Z_TEST", "junctions": ["J1", "J2"]}],
        "prvs": [{"id": "PRV_Z1", "pipe_id": "P1", "upstream_node": "R1", "downstream_node": "J1", "dummy_node": "P1_V", "diameter_mm": 150.0, "setting_m": 49.0}],
    }
    cfg["calibration"].update({"max_iterations": 4, "stagnation_limit": 3, "non_convergence_policy": "error"})
    sizing = compute_engineering_sizing(cfg, model)

    def _mock_solve(m_arg: Dict[str, Any], wdir: Path, stem: str, **kwargs: Any) -> Dict[str, Any]:
        p2_dn = float(m_arg["pipes"]["P2"]["diameter"])
        is_min = "Min" in stem
        if p2_dn <= 80.0 + 1e-3:
            # Partial top headroom (50 - 49 = 1.0 m < deficit 4.0 m) + Delta_H = 19.0 m > 15.0 m, v = 1.8 < 2.0
            p_j1, p_j2 = (49.0, 44.0) if is_min else (49.0, 11.0)
            h_j1, h_j2 = (149.0, 149.0) if is_min else (149.0, 130.0)
            hl_p2 = 47.5
        else:
            p_j1, p_j2 = (35.0, 30.0) if is_min else (35.0, 26.0)
            h_j1, h_j2 = (135.0, 135.0) if is_min else (135.0, 131.0)
            hl_p2 = 10.0
        return {
            "parsed": {
                "node_blocks": [("0:00", {
                    "J1": {"pressure_m": p_j1, "head_m": h_j1, "demand_lps": 2.0},
                    "J2": {"pressure_m": p_j2, "head_m": h_j2, "demand_lps": 6.0},
                })],
                "link_blocks": [("0:00", {
                    "P1": {"flow_lps": 8.0, "velocity_mps": 0.45, "headloss_m_per_km": 1.2},
                    "P2": {"flow_lps": 6.0, "velocity_mps": 1.80 if p2_dn <= 80.0 else 0.75, "headloss_m_per_km": hl_p2},
                    "PRV_Z1": {"flow_lps": 8.0, "velocity_mps": 0.45, "headloss_m_per_km": 2.0},
                })],
                "warnings": [],
            },
            "inp_path": Path(wdir) / f"{stem}.inp",
            "rpt_path": Path(wdir) / f"{stem}.rpt",
        }

    monkeypatch.setattr(ep_backend, "solve_model", _mock_solve)
    res = remediate_and_calibrate(cfg, sizing, model, ep_backend, tmp_path / "cal_upsize", auto_calibrate=True, auto_upsize=True)
    assert res["calibration_summary"]["convergence_status"] == "CONVERGED"
    assert res["pipe_upgrades"]["P2"] > 80.0


def test_zoning_valley_saddle_error_reports_exact_saddle_and_min_p_max() -> None:
    from remediation import auto_cluster_zones_and_prvs

    # R1 (300 m) -> J_SADDLE (100 m) -> J_RIDGE (220 m): Pass 1 band is [100,220] (> 35 m band) -> Pass 2
    # Under P in [15, 50], saddle H_allow = 150 m < ridge H_req = 235 m (deficit = 85 m, min P_max >= 135.5 m)
    model = {
        "junctions": {
            "J_SADDLE": {"elev": 100.0, "demand": 1.0},
            "J_RIDGE": {"elev": 220.0, "demand": 1.0},
        },
        "reservoirs": {"R1": {"head": 300.0}},
        "tanks": {},
        "pipes": {
            "P1": {"node1": "R1", "node2": "J_SADDLE", "length": 100.0, "diameter": 150.0, "status": "Open"},
            "P2": {"node1": "J_SADDLE", "node2": "J_RIDGE", "length": 100.0, "diameter": 150.0, "status": "Open"},
        },
    }
    cfg = {
        "topology": {"source_reservoir_id": "R1"},
        "source_and_storage": {"tank_h_min_head_m": 299.0, "tank_h_max_head_m": 300.0},
        "criteria": {"p_min_m": 15.0, "p_max_m": 50.0},
        "zoning": {"mode": "auto", "headloss_margin_m": 0.0, "pressure_buffer_m": 0.0},
    }
    with pytest.raises(ValueError, match=r"valley saddle 'J_SADDLE' \(z=100\.00 m\).*minimum gravity-only P_max >= 135\.5 m"):
        auto_cluster_zones_and_prvs(cfg, model, dem_vertical_uncertainty_m=0.0)
