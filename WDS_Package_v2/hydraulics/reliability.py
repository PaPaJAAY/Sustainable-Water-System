"""Tarjan SPOF bridge analysis, isolation valve planning, Wagner PDA & N-1 reliability audit."""
from __future__ import annotations

import copy
import heapq
import math
import re
import tempfile
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np

from solvers import HydraulicGraph, is_link_closed, resolve_status_overrides
from spatial._common import _is_finite_number
from .sizing import colebrook_white_f
from .validation import VALID_N_MINUS_1_DEMAND_BASES, validate_pipe_catalog


def _get_node_boundary_flags(network: Dict[str, Any], node_id: str) -> Tuple[bool, bool]:
    """Read (boundary_clipped, external_loop_connected) flags from junction or node_metadata."""
    j = (network.get("junctions") or {}).get(node_id) or {}
    meta = (network.get("node_metadata") or {}).get(node_id) or {}
    bc = bool(j.get("boundary_clipped", meta.get("boundary_clipped", False)))
    ext = bool(j.get("external_loop_connected", meta.get("external_loop_connected", False)))
    return bc, ext


def _build_active_undirected_links(
    network: Dict[str, Any],
    exclude_link_id: Optional[str] = None,
) -> Tuple[Dict[str, List[Tuple[str, str, str]]], Dict[str, Dict[str, Any]]]:
    """Return active undirected adjacency map {node: [(nbr, lid, kind)]} and link lookup."""
    graph = HydraulicGraph.from_model(network, directed=False, exclude_link_id=exclude_link_id)
    return graph.to_unweighted_adj(), graph.link_info


def _tarjan_find_bridges(adj: Dict[str, List[Tuple[str, str, str]]]) -> Set[str]:
    """Iterative Tarjan's bridge-finding algorithm supporting parallel multi-edges via edge IDs."""
    disc: Dict[str, int] = {}
    low: Dict[str, int] = {}
    bridges: Set[str] = set()
    timer = 0

    for root in sorted(adj.keys()):
        if root in disc:
            continue
        disc[root] = low[root] = timer
        timer += 1
        # Stack items: (node, parent_edge_id, iterator_index)
        stack: List[Tuple[str, Optional[str], int]] = [(root, None, 0)]
        while stack:
            u, p_edge, idx = stack[-1]
            nbrs = adj.get(u, [])
            if idx < len(nbrs):
                stack[-1] = (u, p_edge, idx + 1)
                v, lid, _ = nbrs[idx]
                if lid == p_edge:
                    continue
                if v not in disc:
                    disc[v] = low[v] = timer
                    timer += 1
                    stack.append((v, lid, 0))
                else:
                    if disc[v] < low[u]:
                        low[u] = disc[v]
            else:
                stack.pop()
                if stack:
                    parent_u = stack[-1][0]
                    if low[u] < low[parent_u]:
                        low[parent_u] = low[u]
                    if p_edge is not None and low[u] > disc[parent_u]:
                        bridges.add(p_edge)
    return bridges


def _bfs_reachable(adj: Dict[str, List[Tuple[str, str, str]]], seeds: Set[str]) -> Set[str]:
    """Backwards-compatible BFS reachability over an unweighted adjacency map."""
    weighted_adj = {
        u: [(v, lid, lkind, 0.0) for v, lid, lkind in nbrs]
        for u, nbrs in adj.items()
    }
    return HydraulicGraph(adj=weighted_adj).bfs_reachable(seeds)


def _estimate_topological_pipe_flows(
    network: Dict[str, Any],
    node_demands: Dict[str, float],
) -> Tuple[Dict[str, float], Dict[str, Tuple[Optional[str], Optional[str]]]]:
    """Build hydraulic-resistance shortest-path tree from sources and accumulate pipe flows."""
    sources = set((network.get("reservoirs") or {}).keys()) | set((network.get("tanks") or {}).keys())
    adj, link_info = _build_active_undirected_links(network)

    dist: Dict[str, float] = {s: 0.0 for s in sources}
    parent: Dict[str, Tuple[Optional[str], Optional[str]]] = {s: (None, None) for s in sources}
    pq: List[Tuple[float, str]] = [(0.0, s) for s in sorted(sources)]
    heapq.heapify(pq)
    while pq:
        d_u, u = heapq.heappop(pq)
        if d_u > dist.get(u, float("inf")):
            continue
        for v, lid, kind in adj.get(u, []):
            ldata = link_info[lid]["data"]
            if kind == "PIPE":
                L = max(float(ldata.get("length", 100.0)), 1.0)
                D = max(float(ldata.get("diameter", 150.0)) / 1000.0, 0.02)
                w = L / (D ** 4.87)
            else:
                w = 0.01
            cand = d_u + w
            if cand < dist.get(v, float("inf")):
                dist[v] = cand
                parent[v] = (u, lid)
                heapq.heappush(pq, (cand, v))

    flows: Dict[str, float] = {pid: 0.0 for pid in (network.get("pipes") or {})}
    for jid, q_j in node_demands.items():
        if q_j <= 0.0 or jid not in parent:
            continue
        cur = jid
        guard = 0
        while cur in parent and parent[cur][0] is not None and guard < len(parent) + 5:
            p_node, lid = parent[cur]
            if lid in flows:
                flows[lid] += q_j
            assert p_node is not None
            cur = p_node
            guard += 1

    # Give non-tree looped chords a small conductance-weighted share so looped pipes have non-zero rank
    status_overrides = resolve_status_overrides(network)
    for pid, p in (network.get("pipes") or {}).items():
        if is_link_closed(pid, p, "PIPE", status_overrides):
            continue
        if flows.get(pid, 0.0) <= 0.0:
            u, v = str(p["node1"]), str(p["node2"])
            adj_q = 0.25 * (max(node_demands.get(u, 0.0), 0.0) + max(node_demands.get(v, 0.0), 0.0))
            flows[pid] = round(adj_q, 4)

    return flows, parent


def identify_critical_break_candidates(
    network: Dict[str, Any],
    critical_node_ids: Optional[List[str]] = None,
    top_k: int = 8,
    peak_link_flows: Optional[Dict[str, float]] = None,
    peak_node_demands: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Identify Tarjan bridges (INTERNAL_SPOF vs BORDER_CLIPPED_STUB) and rank top-K looped arterials via HCI_k.

    Hydraulic Criticality Index (looped pipes under Q_{h,max}):
        HCI_k = (Q_{k,peak} / Q_tot) * (1 + w_crit * (D_{crit,k} / D_{crit,tot})),  w_crit = 3.0
    Selects all tank/source/PRV outflow mains plus the top `top_k` highest-HCI_k looped arterials.
    """
    if top_k < 1:
        raise ValueError(f"top_k must be >= 1 (got {top_k}).")

    junctions = network.get("junctions") or {}
    pipes = network.get("pipes") or {}
    valves = network.get("valves") or {}
    sources = set((network.get("reservoirs") or {}).keys()) | set((network.get("tanks") or {}).keys())
    crit_set: Set[str] = {str(cid) for cid in (critical_node_ids or []) if str(cid) in junctions}

    # Resolve nodal demands (positive demand junctions only)
    node_demands: Dict[str, float] = {}
    for jid, j in junctions.items():
        if peak_node_demands is not None and jid in peak_node_demands:
            q_val = max(float(peak_node_demands[jid]), 0.0)
        else:
            q_val = max(float(j.get("demand", 0.0)), 0.0)
        node_demands[jid] = q_val
    q_tot = sum(node_demands.values())
    q_tot_safe = max(q_tot, 1e-9)

    status_overrides = resolve_status_overrides(network)
    adj, _ = _build_active_undirected_links(network)
    bridge_ids = _tarjan_find_bridges(adj)

    # Identify source/tank/PRV outflow nodes and outflow main pipes
    outflow_anchor_nodes: Set[str] = set(sources)
    for vid, v in valves.items():
        if not is_link_closed(vid, v, "VALVE", status_overrides) and str(v.get("type", "")).strip().upper() == "PRV":
            outflow_anchor_nodes.add(str(v["node2"]))

    outflow_main_ids: List[str] = []
    for pid, p in pipes.items():
        if is_link_closed(pid, p, "PIPE", status_overrides):
            continue
        u, w = str(p["node1"]), str(p["node2"])
        if u in outflow_anchor_nodes or w in outflow_anchor_nodes:
            # Exclude internal dummy-node feed pipes whose node2 is a PRV dummy _V node if source->dummy is already counted
            outflow_main_ids.append(pid)

    # Classify every bridge pipe into INTERNAL_SPOF vs BORDER_CLIPPED_STUB
    internal_spof_bridges: List[Dict[str, Any]] = []
    border_clipped_stubs: List[Dict[str, Any]] = []
    for pid in sorted(bridge_ids):
        if pid not in pipes:
            continue
        p = pipes[pid]
        reach_wo = HydraulicGraph.from_model(network, directed=False, exclude_link_id=pid).bfs_reachable(sources)
        disc_juncs = sorted(jid for jid in junctions if jid not in reach_wo)
        if not disc_juncs:
            continue

        disc_dem = sum(node_demands.get(j, 0.0) for j in disc_juncs)
        disc_pct = round(100.0 * disc_dem / q_tot_safe, 2) if q_tot > 0.0 else 0.0
        crit_aff = sorted(set(disc_juncs) & crit_set)

        bc_flags = [_get_node_boundary_flags(network, j) for j in disc_juncs]
        all_clipped = all(bc for bc, _ in bc_flags)
        any_ext_loop = any(ext for _, ext in bc_flags)

        if all_clipped and not crit_aff:
            border_clipped_stubs.append({
                "pipe_id": pid,
                "node1": str(p["node1"]),
                "node2": str(p["node2"]),
                "diameter_mm": round(float(p.get("diameter", 0.0)), 1),
                "length_m": round(float(p.get("length", 0.0)), 2),
                "classification": "BORDER_CLIPPED_STUB",
                "disconnected_nodes": disc_juncs,
                "disconnected_count": len(disc_juncs),
                "disconnected_demand_lps": round(disc_dem, 4),
                "external_loop_connected": any_ext_loop,
                "note": (
                    "Artificial dead-end at study boundary; halo check confirmed external street ring."
                    if any_ext_loop
                    else "Boundary-clipped stub at study domain edge (informational; no internal SPOF alarm)."
                ),
            })
        else:
            internal_spof_bridges.append({
                "pipe_id": pid,
                "node1": str(p["node1"]),
                "node2": str(p["node2"]),
                "diameter_mm": round(float(p.get("diameter", 0.0)), 1),
                "length_m": round(float(p.get("length", 0.0)), 2),
                "classification": "INTERNAL_SPOF",
                "disconnected_nodes": disc_juncs,
                "disconnected_count": len(disc_juncs),
                "disconnected_demand_lps": round(disc_dem, 4),
                "disconnected_demand_pct": disc_pct,
                "critical_nodes_affected": crit_aff,
                "is_outflow_main": pid in outflow_main_ids,
                "recommendation": (
                    f"Install parallel redundant loop or twin main for '{pid}' (single point of failure isolating "
                    f"{len(disc_juncs)} junction(s), {disc_pct:.1f}% demand"
                    + (f", critical nodes: {', '.join(crit_aff)}" if crit_aff else "")
                    + ")."
                ),
            })

    # Compute pipe peak flows and critical-facility demand contribution D_{crit,k}
    est_flows, sp_parent = _estimate_topological_pipe_flows(network, node_demands)
    pipe_q_peak: Dict[str, float] = {}
    for pid, p in pipes.items():
        if is_link_closed(pid, p, "PIPE", status_overrides):
            continue
        if peak_link_flows is not None and pid in peak_link_flows:
            pipe_q_peak[pid] = abs(float(peak_link_flows[pid]))
        else:
            pipe_q_peak[pid] = abs(float(est_flows.get(pid, 0.0)))

    d_crit_tot = sum(max(node_demands.get(c, 0.0), 1e-6) for c in crit_set)
    pipe_d_crit: Dict[str, float] = {pid: 0.0 for pid in pipes}
    if crit_set:
        for cid in crit_set:
            q_c = max(node_demands.get(cid, 0.0), 1e-6)
            # Credit shortest-path feeder pipes to critical node
            seen_on_path: Set[str] = set()
            cur = cid
            guard = 0
            while cur in sp_parent and sp_parent[cur][0] is not None and guard < len(sp_parent) + 5:
                p_node, lid = sp_parent[cur]
                if lid in pipe_d_crit and lid not in seen_on_path:
                    pipe_d_crit[lid] += q_c
                    seen_on_path.add(lid)
                assert p_node is not None
                cur = p_node
                guard += 1
            # Also credit alternate incident ring pipes connected directly to the critical node
            for _, lid, kind in adj.get(cid, []):
                if kind == "PIPE" and lid in pipe_d_crit and lid not in seen_on_path:
                    pipe_d_crit[lid] += 0.5 * q_c

    w_crit = 3.0
    ranked_looped_arterials: List[Dict[str, Any]] = []
    all_pipe_rankings: Dict[str, Dict[str, Any]] = {}
    for pid, p in pipes.items():
        if is_link_closed(pid, p, "PIPE", status_overrides):
            continue
        q_k = pipe_q_peak.get(pid, 0.0)
        d_crit_k = pipe_d_crit.get(pid, 0.0)
        crit_boost = (1.0 + w_crit * (d_crit_k / d_crit_tot)) if d_crit_tot > 0.0 else 1.0
        hci = (q_k / q_tot_safe) * crit_boost
        is_br = pid in bridge_ids
        rec = {
            "pipe_id": pid,
            "node1": str(p["node1"]),
            "node2": str(p["node2"]),
            "diameter_mm": round(float(p.get("diameter", 0.0)), 1),
            "length_m": round(float(p.get("length", 0.0)), 2),
            "q_peak_lps": round(q_k, 4),
            "d_crit_lps": round(d_crit_k, 4),
            "hci": round(hci, 5),
            "is_bridge": is_br,
            "is_outflow_main": pid in outflow_main_ids,
        }
        all_pipe_rankings[pid] = rec
        if not is_br:
            ranked_looped_arterials.append(rec)

    ranked_looped_arterials.sort(key=lambda r: (-r["hci"], -r["q_peak_lps"], r["pipe_id"]))

    # Select all tank/source/PRV outflow mains plus the top `top_k` highest-HCI_k looped arterials
    selected_ids: List[str] = []
    selected_candidates: List[Dict[str, Any]] = []
    border_stub_ids = {b["pipe_id"] for b in border_clipped_stubs}

    for pid in outflow_main_ids:
        if pid in all_pipe_rankings and pid not in border_stub_ids and pid not in selected_ids:
            selected_ids.append(pid)
            selected_candidates.append({**all_pipe_rankings[pid], "selection_reason": "outflow_main"})

    looped_added = 0
    for rec in ranked_looped_arterials:
        if looped_added >= top_k:
            break
        pid = rec["pipe_id"]
        if pid not in selected_ids:
            selected_ids.append(pid)
            selected_candidates.append({**rec, "selection_reason": "top_k_looped_hci"})
        looped_added += 1

    # Also include any non-outflow INTERNAL_SPOF bridges up to top_k if no looped candidates exist
    for b in internal_spof_bridges:
        pid = b["pipe_id"]
        if pid not in selected_ids and pid in all_pipe_rankings:
            selected_ids.append(pid)
            selected_candidates.append({**all_pipe_rankings[pid], "selection_reason": "internal_spof_bridge"})

    boundary_clipped_count = sum(1 for jid in junctions if _get_node_boundary_flags(network, jid)[0])

    return {
        "w_crit": w_crit,
        "top_k": int(top_k),
        "q_tot_peak_lps": round(q_tot, 4),
        "critical_node_ids": sorted(crit_set),
        "boundary_clipped_node_count": boundary_clipped_count,
        "internal_spof_bridges": internal_spof_bridges,
        "border_clipped_stubs": border_clipped_stubs,
        "outflow_mains": outflow_main_ids,
        "ranked_looped_arterials": ranked_looped_arterials,
        "selected_break_candidates": selected_candidates,
    }


def design_isolation_valve_plan(
    network: Dict[str, Any],
    max_segment_length_m: float = 400.0,
    critical_node_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Design a complete municipal isolation valve placement plan and segment breakdown.

    Rules:
      - Standard intersections (d >= 3): (d - 1) Intersection Rule (valves on d - 1 highest-diameter branches).
      - Critical-facility junctions, junctions adjacent to critical facilities, or trunk-main intersections
        (incident pipe D >= 200 mm): d Full-Isolation Rule (valves on all d incident pipes).
      - Maximum isolation segment length: inserts intermediate in-line isolation valves wherever any single
        pipe or contiguous unvalved segment exceeds `max_segment_length_m`.
    """
    if not _is_finite_number(max_segment_length_m) or float(max_segment_length_m) <= 0.0:
        raise ValueError(f"max_segment_length_m must be finite and > 0 (got {max_segment_length_m!r}).")
    max_seg_m = float(max_segment_length_m)

    junctions = network.get("junctions") or {}
    pipes = network.get("pipes") or {}
    crit_set: Set[str] = {str(cid) for cid in (critical_node_ids or []) if str(cid) in junctions}
    sources = set((network.get("reservoirs") or {}).keys()) | set((network.get("tanks") or {}).keys())

    # Active pipes map (honoring [STATUS] overrides via shared rule)
    status_overrides = resolve_status_overrides(network)
    active_pipes: Dict[str, Dict[str, Any]] = {
        pid: p for pid, p in pipes.items() if not is_link_closed(pid, p, "PIPE", status_overrides)
    }

    # Node -> incident active pipes
    node_inc: Dict[str, List[str]] = {}
    for pid, p in active_pipes.items():
        u, v = str(p["node1"]), str(p["node2"])
        node_inc.setdefault(u, []).append(pid)
        node_inc.setdefault(v, []).append(pid)

    # Track valves placed at pipe ends: (pipe_id, node_id) -> valve_id
    end_valves: Dict[Tuple[str, str], Dict[str, Any]] = {}
    valves_list: List[Dict[str, Any]] = []
    junction_schedule: List[Dict[str, Any]] = []
    v_seq = 1

    def _add_end_valve(jid: str, pid: str, rule: str) -> None:
        nonlocal v_seq
        if (pid, jid) in end_valves:
            return
        p = active_pipes[pid]
        pos_m = 0.0 if str(p["node1"]) == jid else float(p["length"])
        vrec = {
            "valve_id": f"IV_{v_seq:03d}",
            "placement_type": "junction_intersection",
            "location_node": jid,
            "pipe_id": pid,
            "position_m": round(pos_m, 2),
            "diameter_mm": round(float(p["diameter"]), 1),
            "rule": rule,
        }
        v_seq += 1
        end_valves[(pid, jid)] = vrec
        valves_list.append(vrec)

    # 1. Apply d - 1 and d Full-Isolation Rules across all active junctions
    for jid in sorted(node_inc.keys()):
        inc_pids = node_inc[jid]
        d = len(inc_pids)
        if jid in sources:
            # Always place isolation valve at source / tank outlet
            for pid in sorted(inc_pids):
                _add_end_valve(jid, pid, "source_outlet_isolation")
            continue

        # Check critical adjacency or trunk main (D >= 200 mm)
        is_crit_node = jid in crit_set
        adj_to_crit = any(
            (str(active_pipes[pid]["node2"]) if str(active_pipes[pid]["node1"]) == jid else str(active_pipes[pid]["node1"])) in crit_set
            for pid in inc_pids
        )
        has_trunk = any(float(active_pipes[pid]["diameter"]) >= 200.0 for pid in inc_pids)
        is_full_iso = is_crit_node or adj_to_crit or has_trunk

        if d >= 3:
            # Sort incident pipes by descending diameter so (d - 1) leaves smallest branch unvalved
            ordered_pids = sorted(inc_pids, key=lambda pid: (-float(active_pipes[pid]["diameter"]), pid))
            if is_full_iso:
                chosen = ordered_pids
                rule_name = "d_full_isolation"
            else:
                chosen = ordered_pids[: d - 1]
                rule_name = "d_minus_1_intersection"
            for pid in chosen:
                _add_end_valve(jid, pid, rule_name)
            junction_schedule.append({
                "junction_id": jid,
                "degree": d,
                "rule_applied": rule_name,
                "is_critical_or_adjacent": bool(is_crit_node or adj_to_crit),
                "has_trunk_main_ge_200mm": has_trunk,
                "valve_count": len(chosen),
                "valved_pipes": chosen,
            })
        elif is_crit_node and d >= 1:
            # Critical facility on a degree-1 or degree-2 node gets full isolation on all incident pipes
            ordered_pids = sorted(inc_pids)
            for pid in ordered_pids:
                _add_end_valve(jid, pid, "d_full_isolation_critical")
            junction_schedule.append({
                "junction_id": jid,
                "degree": d,
                "rule_applied": "d_full_isolation_critical",
                "is_critical_or_adjacent": True,
                "has_trunk_main_ge_200mm": has_trunk,
                "valve_count": len(ordered_pids),
                "valved_pipes": ordered_pids,
            })

    # 2. Split any individual pipe exceeding max_segment_length_m with intermediate in-line valves
    inline_splits: Dict[str, List[float]] = {pid: [] for pid in active_pipes}
    for pid in sorted(active_pipes.keys()):
        plen = float(active_pipes[pid]["length"])
        if plen > max_seg_m + 1e-6:
            n_sub = int(math.ceil(plen / max_seg_m))
            step = plen / n_sub
            for k in range(1, n_sub):
                pos = round(k * step, 2)
                inline_splits[pid].append(pos)
                valves_list.append({
                    "valve_id": f"IV_{v_seq:03d}",
                    "placement_type": "inline_segment_limit",
                    "location_node": f"{pid}@{pos:.0f}m",
                    "pipe_id": pid,
                    "position_m": pos,
                    "diameter_mm": round(float(active_pipes[pid]["diameter"]), 1),
                    "rule": f"inline_max_segment_{max_seg_m:g}m",
                })
                v_seq += 1

    # 3. Build valve-bounded Isolation Segments and split any multi-pipe segment exceeding max_segment_length_m
    def _build_segments() -> List[Dict[str, Any]]:
        # Represent each pipe sub-segment as a unit with endpoints (left_node, left_valved, right_node, right_valved)
        sub_units: List[Dict[str, Any]] = []
        for pid in sorted(active_pipes.keys()):
            p = active_pipes[pid]
            u, v = str(p["node1"]), str(p["node2"])
            plen = float(p["length"])
            cuts = sorted(inline_splits.get(pid, []))
            pts = [0.0] + cuts + [plen]
            for s_idx in range(len(pts) - 1):
                seg_l = pts[s_idx + 1] - pts[s_idx]
                left_n = u if s_idx == 0 else None
                right_n = v if (s_idx == len(pts) - 2) else None
                left_v = ((pid, u) in end_valves) if s_idx == 0 else True
                right_v = ((pid, v) in end_valves) if (s_idx == len(pts) - 2) else True
                sub_units.append({
                    "unit_id": f"{pid}#{s_idx + 1}" if len(pts) > 2 else pid,
                    "pipe_id": pid,
                    "length_m": seg_l,
                    "start_m": pts[s_idx],
                    "end_m": pts[s_idx + 1],
                    "left_node": left_n,
                    "right_node": right_n,
                    "left_valved": left_v,
                    "right_valved": right_v,
                })

        # Map unvalved node ends -> unit indices that connect freely across that node
        node_free_units: Dict[str, List[int]] = {}
        for idx, su in enumerate(sub_units):
            if su["left_node"] is not None and not su["left_valved"]:
                node_free_units.setdefault(su["left_node"], []).append(idx)
            if su["right_node"] is not None and not su["right_valved"]:
                node_free_units.setdefault(su["right_node"], []).append(idx)

        seen_u: Set[int] = set()
        segments: List[Dict[str, Any]] = []
        for idx in range(len(sub_units)):
            if idx in seen_u:
                continue
            comp: List[int] = []
            q = deque([idx])
            seen_u.add(idx)
            while q:
                cur = q.popleft()
                comp.append(cur)
                su = sub_units[cur]
                for nd_key, valved_key in (("left_node", "left_valved"), ("right_node", "right_valved")):
                    nd = su[nd_key]
                    if nd is not None and not su[valved_key]:
                        for nb in node_free_units.get(nd, []):
                            if nb not in seen_u:
                                seen_u.add(nb)
                                q.append(nb)

            seg_pipes = sorted({sub_units[i]["pipe_id"] for i in comp})
            seg_units = [sub_units[i] for i in comp]
            seg_len = sum(su["length_m"] for su in seg_units)
            seg_juncs = sorted({
                nd
                for su in seg_units
                for nd in (
                    su["left_node"] if (su["left_node"] in junctions and not su["left_valved"]) else None,
                    su["right_node"] if (su["right_node"] in junctions and not su["right_valved"]) else None,
                )
                if nd is not None
            })
            # Also include isolated dead-end junctions whose only pipe is this segment
            for su in seg_units:
                for nd_key in ("left_node", "right_node"):
                    nd = su[nd_key]
                    if nd in junctions and len(node_inc.get(nd, [])) == 1 and nd not in seg_juncs:
                        seg_juncs.append(nd)
            seg_juncs = sorted(set(seg_juncs))
            seg_dem = sum(max(float(junctions[j].get("demand", 0.0)), 0.0) for j in seg_juncs)
            v_bounds = 0
            for su in seg_units:
                if su["left_valved"]:
                    v_bounds += 1
                if su["right_valved"]:
                    v_bounds += 1
            segments.append({
                "segment_id": f"SEG_{len(segments) + 1:03d}",
                "pipes": seg_pipes,
                "unit_records": seg_units,
                "junctions": seg_juncs,
                "total_length_m": round(seg_len, 2),
                "valve_boundaries": v_bounds,
                "demand_lps": round(seg_dem, 4),
                "contains_critical_node": any(j in crit_set for j in seg_juncs),
                "exceeds_max_length": seg_len > max_seg_m + 1e-6,
            })
        return segments

    # Iteratively insert boundary/inline valves on any multi-pipe segment exceeding max_seg_m
    for _ in range(max(len(active_pipes) * 4, 20)):
        segments = _build_segments()
        oversized = [s for s in segments if s["exceeds_max_length"]]
        if not oversized:
            break
        placed_any = False
        for seg in oversized:
            # Prefer adding an isolation valve at an unvalved junction end of the longest unit in the segment
            units_sorted = sorted(seg["unit_records"], key=lambda u: -u["length_m"])
            did_split = False
            for su in units_sorted:
                pid = su["pipe_id"]
                if su["left_node"] is not None and not su["left_valved"]:
                    _add_end_valve(su["left_node"], pid, f"segment_cap_{max_seg_m:g}m")
                    did_split = True
                    break
                if su["right_node"] is not None and not su["right_valved"]:
                    _add_end_valve(su["right_node"], pid, f"segment_cap_{max_seg_m:g}m")
                    did_split = True
                    break
            if not did_split and units_sorted:
                su = units_sorted[0]
                mid_pos = round(0.5 * (su["start_m"] + su["end_m"]), 2)
                inline_splits[su["pipe_id"]].append(mid_pos)
                valves_list.append({
                    "valve_id": f"IV_{v_seq:03d}",
                    "placement_type": "inline_segment_limit",
                    "location_node": f"{su['pipe_id']}@{mid_pos:.0f}m",
                    "pipe_id": su["pipe_id"],
                    "position_m": mid_pos,
                    "diameter_mm": round(float(active_pipes[su["pipe_id"]]["diameter"]), 1),
                    "rule": f"inline_max_segment_{max_seg_m:g}m",
                })
                v_seq += 1
                did_split = True
            placed_any = placed_any or did_split
        if not placed_any:
            break

    final_segments = _build_segments()
    clean_segments = [
        {k: v for k, v in seg.items() if k != "unit_records"}
        for seg in final_segments
    ]
    intersection_v_cnt = sum(1 for v in valves_list if v["placement_type"] == "junction_intersection")
    inline_v_cnt = sum(1 for v in valves_list if v["placement_type"] == "inline_segment_limit")
    max_obs_seg = max((s["total_length_m"] for s in clean_segments), default=0.0)

    return {
        "max_segment_length_m": round(max_seg_m, 2),
        "total_valves": len(valves_list),
        "intersection_valves": intersection_v_cnt,
        "inline_valves": inline_v_cnt,
        "segment_count": len(clean_segments),
        "max_observed_segment_length_m": round(max_obs_seg, 2),
        "all_segments_within_limit": max_obs_seg <= max_seg_m + 1e-3,
        "junction_valve_schedule": junction_schedule,
        "valves": valves_list,
        "isolation_segments": clean_segments,
    }


def _solve_pda_python_fallback(
    model: Dict[str, Any],
    p_min_emerg_m: float,
    p_min_crit_m: Optional[float],
    crit_set: Set[str],
    headloss_formula: str = "H-W",
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]]]:
    """Pure-Python Wagner Pressure-Driven Demand (PDA) hydraulic fallback solver.

    Solves nodal head conservation with Wagner pressure-driven outflow:
        Q_del,j = Q_req,j * clip((P_j - 0) / P_serv,j, 0, 1)^0.5
    where P_serv,j = p_min_crit_m for critical nodes else p_min_emerg_m.
    """
    junctions = model.get("junctions") or {}
    reservoirs = model.get("reservoirs") or {}
    tanks = model.get("tanks") or {}
    pipes = model.get("pipes") or {}
    valves = model.get("valves") or {}

    fixed_heads: Dict[str, float] = {}
    for rid, r in reservoirs.items():
        fixed_heads[rid] = float(r["head"])
    for tid, t in tanks.items():
        fixed_heads[tid] = float(t["elev"]) + float(t.get("init_level", t.get("min_level", 0.0)))

    # Identify active open links and reachable junctions via shared HydraulicGraph
    status_overrides = resolve_status_overrides(model)
    reachable = HydraulicGraph.from_model(model, directed=False).bfs_reachable(fixed_heads.keys())
    active_juncs = sorted(jid for jid in junctions if jid in reachable)
    idx_map = {jid: i for i, jid in enumerate(active_juncs)}
    n = len(active_juncs)

    # Precompute PRV downstream head caps
    prv_caps: Dict[str, float] = {}
    for vid, v in valves.items():
        if not is_link_closed(vid, v, "VALVE", status_overrides) and str(v.get("type", "")).strip().upper() == "PRV":
            ds = str(v["node2"])
            if ds in junctions:
                prv_caps[ds] = float(junctions[ds]["elev"]) + float(v["setting"])

    # Build conductance descriptors for open pipes and valves
    active_edges: List[Dict[str, Any]] = []
    hl = str(headloss_formula or "H-W").upper()
    for pid, p in pipes.items():
        if is_link_closed(pid, p, "PIPE", status_overrides):
            continue
        u, v = str(p["node1"]), str(p["node2"])
        if u not in reachable or v not in reachable:
            continue
        L = max(float(p["length"]), 0.1)
        D = max(float(p["diameter"]) / 1000.0, 0.01)
        rough = max(float(p["roughness"]), 1e-4)
        if hl == "H-W":
            r_coeff = 10.67 * L / ((rough ** 1.852) * (D ** 4.8704))
            exp_n = 1.852
        else:
            # D-W with Colebrook-White approximation for turbulent flow
            eps_m = rough / 1000.0
            f_est = colebrook_white_f(1.0e5, eps_m / D)
            r_coeff = f_est * (L / D) * (8.0 / (math.pi ** 2 * 9.80665 * (D ** 4)))
            exp_n = 2.0
        active_edges.append({
            "id": pid, "kind": "PIPE", "u": u, "v": v,
            "L": L, "D": D, "R": max(r_coeff, 1e-12), "n": exp_n,
        })

    for vid, v in valves.items():
        if is_link_closed(vid, v, "VALVE", status_overrides):
            continue
        u, w = str(v["node1"]), str(v["node2"])
        if u not in reachable or w not in reachable:
            continue
        D = max(float(v.get("diameter", 150.0)) / 1000.0, 0.01)
        active_edges.append({
            "id": vid, "kind": "VALVE", "u": u, "v": w,
            "L": 1.0, "D": D, "R": 1e-4, "n": 2.0,
            "is_prv": str(v.get("type", "")).strip().upper() == "PRV",
            "prv_cap": prv_caps.get(w),
        })

    # Initialize heads from maximum source head (respecting PRV caps)
    max_src_h = max(fixed_heads.values()) if fixed_heads else 0.0
    H = np.array([
        min(max_src_h - 0.5, prv_caps.get(jid, max_src_h - 0.5))
        for jid in active_juncs
    ], dtype=float)
    z_arr = np.array([float(junctions[jid]["elev"]) for jid in active_juncs], dtype=float)
    q_req_m3s = np.array([max(float(junctions[jid].get("demand", 0.0)), 0.0) / 1000.0 for jid in active_juncs], dtype=float)
    p_serv_arr = np.array([
        float(p_min_crit_m) if (jid in crit_set and p_min_crit_m is not None) else float(p_min_emerg_m)
        for jid in active_juncs
    ], dtype=float)

    def _get_h(nid: str, h_vec: np.ndarray) -> float:
        if nid in fixed_heads:
            return fixed_heads[nid]
        return float(h_vec[idx_map[nid]])

    if n > 0:
        for _ in range(60):
            F = np.zeros(n, dtype=float)
            J = np.zeros((n, n), dtype=float)

            # Edge contributions
            for e in active_edges:
                hu = _get_h(e["u"], H)
                hv = _get_h(e["v"], H)
                if e.get("is_prv") and e.get("prv_cap") is not None and hu > e["prv_cap"]:
                    hu_eff = float(e["prv_cap"])
                else:
                    hu_eff = hu
                dh = hu_eff - hv
                abs_dh = max(abs(dh), 1e-8)
                inv_n = 1.0 / e["n"]
                q_e = math.copysign((abs_dh / e["R"]) ** inv_n, dh)
                g_e = inv_n * ((abs_dh / e["R"]) ** (inv_n - 1.0)) / e["R"]
                g_e = min(max(g_e, 1e-10), 1e4)

                iu = idx_map.get(e["u"])
                iv = idx_map.get(e["v"])
                # Flow from u -> v leaves u (+q_e) and enters v (-q_e)
                if iu is not None:
                    F[iu] += q_e
                    J[iu, iu] += g_e
                    if iv is not None:
                        J[iu, iv] -= g_e
                if iv is not None:
                    F[iv] -= q_e
                    J[iv, iv] += g_e
                    if iu is not None and not (e.get("is_prv") and e.get("prv_cap") is not None and hu > e["prv_cap"]):
                        J[iv, iu] -= g_e

            # Nodal Wagner PDA outflow contributions
            for i in range(n):
                p_i = H[i] - z_arr[i]
                qr = q_req_m3s[i]
                ps = max(p_serv_arr[i], 1e-6)
                if qr <= 0.0:
                    continue
                if p_i <= 0.0:
                    q_del = 0.0
                    dq_dh = 0.0
                elif p_i >= ps:
                    q_del = qr
                    dq_dh = 0.0
                else:
                    frac = p_i / ps
                    q_del = qr * math.sqrt(frac)
                    dq_dh = 0.5 * qr / (ps * math.sqrt(max(frac, 1e-6)))
                F[i] += q_del
                J[i, i] += dq_dh + 1e-10

            # Damped Newton update
            try:
                delta = np.linalg.solve(J + np.eye(n) * 1e-9, -F)
            except np.linalg.LinAlgError:
                break
            max_step = float(np.max(np.abs(delta))) if n > 0 else 0.0
            damp = 1.0 if max_step <= 10.0 else (10.0 / max_step)
            H = H + damp * delta
            # Enforce PRV downstream head ceilings
            for jid, cap in prv_caps.items():
                if jid in idx_map and H[idx_map[jid]] > cap:
                    H[idx_map[jid]] = cap
            if max_step < 1e-5 and float(np.max(np.abs(F))) < 1e-7:
                break

    node_results: Dict[str, Dict[str, float]] = {}
    for jid, j in junctions.items():
        if jid in idx_map:
            i = idx_map[jid]
            h_i = float(H[i])
            p_i = h_i - z_arr[i]
            qr_lps = q_req_m3s[i] * 1000.0
            ps = max(p_serv_arr[i], 1e-6)
            if p_i <= 0.0:
                q_del_lps = 0.0
            elif p_i >= ps:
                q_del_lps = qr_lps
            else:
                q_del_lps = qr_lps * math.sqrt(p_i / ps)
            node_results[jid] = {
                "demand_lps": round(q_del_lps, 4),
                "head_m": round(h_i, 3),
                "pressure_m": round(p_i, 3),
            }
        else:
            node_results[jid] = {
                "demand_lps": 0.0,
                "head_m": float(j["elev"]),
                "pressure_m": 0.0,
            }

    # Compute link flows and velocities + source net outflows
    link_results: Dict[str, Dict[str, float]] = {}
    src_outflow_lps: Dict[str, float] = {sid: 0.0 for sid in fixed_heads}
    for e in active_edges:
        hu = _get_h(e["u"], H)
        hv = _get_h(e["v"], H)
        if e.get("is_prv") and e.get("prv_cap") is not None and hu > e["prv_cap"]:
            hu = float(e["prv_cap"])
        dh = hu - hv
        abs_dh = max(abs(dh), 1e-12)
        q_m3s = math.copysign((abs_dh / e["R"]) ** (1.0 / e["n"]), dh)
        q_lps = q_m3s * 1000.0
        area = 0.25 * math.pi * (e["D"] ** 2)
        vel = abs(q_m3s) / max(area, 1e-9)
        hl_km = (abs(dh) / max(e["L"], 0.1)) * 1000.0
        link_results[e["id"]] = {
            "flow_lps": round(q_lps, 4),
            "velocity_mps": round(vel, 3),
            "headloss_m_per_km": round(hl_km, 3),
            "status": "Open",
        }
        if e["u"] in src_outflow_lps:
            src_outflow_lps[e["u"]] += q_lps
        if e["v"] in src_outflow_lps:
            src_outflow_lps[e["v"]] -= q_lps

    for sid, h_s in fixed_heads.items():
        node_results[sid] = {
            "demand_lps": round(-src_outflow_lps.get(sid, 0.0), 4),
            "head_m": round(h_s, 3),
            "pressure_m": 0.0,
        }

    return node_results, link_results


def run_n_minus_1_reliability_audit(
    cfg: Dict[str, Any],
    sizing: Dict[str, Any],
    remediated_model: Dict[str, Any],
    ep_backend: Optional[Any] = None,
    work_dir: Optional[Path] = None,
    critical_node_ids: Optional[List[str]] = None,
    peak_link_flows: Optional[Dict[str, float]] = None,
    top_k: int = 8,
    max_segment_length_m: Optional[float] = None,
) -> Dict[str, Any]:
    """Execute the zero-assumption N-1 pipe breakage contingency (PDA) & isolation valve audit.

    Zero-assumption guards (raises ValueError immediately if violated):
      - Explicit `p_min_emerg_m` (> 0) must be supplied in cfg['n_minus_1'] or cfg['criteria'].
      - Explicit `p_min_crit_m` (> 0) must be supplied whenever `critical_node_ids` is non-empty.
      - Explicit `n_minus_1_demand_basis` in {'Q_g_max', 'Q_avg', 'Q_h_max'} must be supplied.
    """
    n1_cfg = cfg.get("n_minus_1") if isinstance(cfg.get("n_minus_1"), dict) else {}
    crit_cfg = cfg.get("criteria") if isinstance(cfg.get("criteria"), dict) else {}

    p_min_emerg_raw = n1_cfg.get("p_min_emerg_m")
    if p_min_emerg_raw is None:
        p_min_emerg_raw = crit_cfg.get("p_min_emerg_m")
    if p_min_emerg_raw is None or not _is_finite_number(p_min_emerg_raw) or float(p_min_emerg_raw) <= 0.0:
        raise ValueError(
            "Zero-assumption N-1 guard: explicit positive emergency pressure threshold `p_min_emerg_m` "
            "(> 0 m) is required before running N-1 reliability simulations."
        )
    p_min_emerg_m = float(p_min_emerg_raw)

    resolved_crit_ids = (
        [str(x) for x in critical_node_ids]
        if critical_node_ids is not None
        else [str(x) for x in (n1_cfg.get("critical_node_ids") or [])]
    )
    crit_set = {cid for cid in resolved_crit_ids if cid in (remediated_model.get("junctions") or {})}

    p_min_crit_raw = n1_cfg.get("p_min_crit_m")
    if p_min_crit_raw is None:
        p_min_crit_raw = crit_cfg.get("p_min_crit_m")
    p_min_crit_m: Optional[float] = None
    if crit_set:
        if p_min_crit_raw is None or not _is_finite_number(p_min_crit_raw) or float(p_min_crit_raw) <= 0.0:
            raise ValueError(
                "Zero-assumption N-1 guard: explicit positive critical-facility pressure threshold `p_min_crit_m` "
                "(> 0 m) is required whenever critical_node_ids is non-empty."
            )
        p_min_crit_m = float(p_min_crit_raw)
    elif p_min_crit_raw is not None:
        if not _is_finite_number(p_min_crit_raw) or float(p_min_crit_raw) <= 0.0:
            raise ValueError(f"p_min_crit_m must be finite and > 0 when specified (got {p_min_crit_raw!r}).")
        p_min_crit_m = float(p_min_crit_raw)

    demand_basis = str(
        n1_cfg.get("n_minus_1_demand_basis")
        or crit_cfg.get("n_minus_1_demand_basis")
        or ""
    ).strip()
    if demand_basis not in VALID_N_MINUS_1_DEMAND_BASES:
        raise ValueError(
            "Zero-assumption N-1 guard: explicit `n_minus_1_demand_basis` is required and must be one of "
            f"{sorted(VALID_N_MINUS_1_DEMAND_BASES)} (got {demand_basis!r})."
        )

    eff_max_seg = float(
        max_segment_length_m
        if max_segment_length_m is not None
        else n1_cfg.get("max_segment_length_m", 400.0)
    )
    eff_top_k = int(n1_cfg.get("top_k", top_k))
    v_max_lim = float(crit_cfg.get("v_max_mps", 2.0))

    # Build commercial pipe catalog ladder for DN_next reinforcement recommendations
    cat_rows = validate_pipe_catalog(cfg["pipes"]["material_table"])

    def _next_catalog_pipe(cur_diam_mm: float) -> Optional[Dict[str, Any]]:
        for row in cat_rows:
            if float(row["dn"]) > float(cur_diam_mm) + 1e-3:
                return row
        return None

    # Resolve contingency nodal demand map strictly according to n_minus_1_demand_basis
    demo = cfg.get("demographics") or {}
    alpha_h = float(demo.get("peak_hourly_factor", 1.5))
    juncs_all = remediated_model.get("junctions") or {}
    # Real demand junctions exclude zero-demand PRV dummy nodes (_V)
    real_juncs = [
        jid for jid in (sizing.get("rescaled_avg_lps") or juncs_all).keys()
        if jid in juncs_all
    ]
    if not real_juncs:
        real_juncs = [jid for jid in juncs_all if not jid.endswith("_V")]

    avg_map = sizing.get("rescaled_avg_lps") or {jid: max(float(juncs_all[jid].get("demand", 0.0)), 0.0) for jid in real_juncs}
    peak_map = sizing.get("rescaled_peak_lps") or {jid: avg_map[jid] * alpha_h for jid in real_juncs}

    max_daily_factor_raw = n1_cfg.get("max_daily_factor")
    if max_daily_factor_raw is None:
        max_daily_factor_raw = demo.get("max_daily_factor")
    if demand_basis == "Q_avg":
        contingency_demands = {jid: max(float(avg_map.get(jid, 0.0)), 0.0) for jid in real_juncs}
        demand_mult_note = "1.000 * Q_avg"
    elif demand_basis == "Q_h_max":
        contingency_demands = {jid: max(float(peak_map.get(jid, 0.0)), 0.0) for jid in real_juncs}
        demand_mult_note = f"{alpha_h:.3f} * Q_avg (Q_h,max)"
    else:
        # Q_g_max (maximum daily demand): explicit max_daily_factor if configured, else geometric split sqrt(alpha_h)
        k_g = float(max_daily_factor_raw) if _is_finite_number(max_daily_factor_raw) and float(max_daily_factor_raw) >= 1.0 else round(math.sqrt(max(alpha_h, 1.0)), 4)
        contingency_demands = {jid: round(max(float(avg_map.get(jid, 0.0)), 0.0) * k_g, 4) for jid in real_juncs}
        demand_mult_note = f"{k_g:.4f} * Q_avg (Q_g,max)"

    q_req_tot = sum(contingency_demands.values())
    q_req_crit_tot = sum(contingency_demands.get(c, 0.0) for c in crit_set)

    # 1. Tarjan Bridge Classification & Looped Arterial Selection
    cand_analysis = identify_critical_break_candidates(
        network=remediated_model,
        critical_node_ids=sorted(crit_set),
        top_k=eff_top_k,
        peak_link_flows=peak_link_flows,
        peak_node_demands=peak_map,
    )

    # 2. Isolation Valve Placement Plan
    valve_plan = design_isolation_valve_plan(
        network=remediated_model,
        max_segment_length_m=eff_max_seg,
        critical_node_ids=sorted(crit_set),
    )

    # 3. Execute PDA simulation for every selected candidate pipe closure
    sources = set((remediated_model.get("reservoirs") or {}).keys()) | set((remediated_model.get("tanks") or {}).keys())
    headloss_formula = str(cfg.get("pipes", {}).get("headloss_formula", "H-W")).upper()

    tmp_ctx = None
    if work_dir is not None:
        run_root = Path(work_dir)
        run_root.mkdir(parents=True, exist_ok=True)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="wds_n_minus_1_")
        run_root = Path(tmp_ctx.name)

    scenarios: List[Dict[str, Any]] = []
    agg_bottlenecks: Dict[str, Dict[str, Any]] = {}
    solver_used = "epanet22_pda" if ep_backend is not None else "python_wagner_pda_fallback"

    try:
        for idx, cand in enumerate(cand_analysis["selected_break_candidates"], start=1):
            pid_break = cand["pipe_id"]
            if pid_break not in (remediated_model.get("pipes") or {}):
                continue

            m_scen = copy.deepcopy(remediated_model)
            m_scen["title"] = f"{cfg.get('project', {}).get('title', 'WDS')} — Break {pid_break} (PDA)"
            m_scen["pipes"][pid_break]["status"] = "Closed"
            if isinstance(m_scen.get("status"), dict):
                m_scen["status"][pid_break] = "CLOSED"
            elif isinstance(m_scen.get("status"), list):
                m_scen["status"] = [
                    ln for ln in m_scen["status"] if not str(ln).strip().startswith(f"{pid_break} ")
                ]
                m_scen["status"].append(f"{pid_break} CLOSED")

            # Apply contingency demand basis
            for jid, j in m_scen["junctions"].items():
                j["demand"] = float(contingency_demands.get(jid, 0.0))
                j["pattern"] = ""

            # Topological reachability check with pipe closed via shared HydraulicGraph
            reach_nodes = HydraulicGraph.from_model(m_scen, directed=False, exclude_link_id=pid_break).bfs_reachable(sources)
            disc_juncs = sorted(jid for jid in real_juncs if jid not in reach_nodes)
            conn_juncs = [jid for jid in real_juncs if jid in reach_nodes]

            # Solve PDA (EPANET 2.2 native PDA when backend is provided, else pure-Python Wagner PDA)
            n_res: Dict[str, Dict[str, float]] = {}
            l_res: Dict[str, Dict[str, float]] = {}
            used_backend_this = solver_used

            if ep_backend is not None and conn_juncs:
                # Zero disconnected demands in .inp so EPANET never diverges on isolated islands
                m_ep = copy.deepcopy(m_scen)
                for dj in disc_juncs:
                    m_ep["junctions"][dj]["demand"] = 0.0
                m_ep["options"]["UNITS"] = "LPS"
                m_ep["options"]["HEADLOSS"] = headloss_formula
                m_ep["options"]["DEMAND MODEL"] = "PDA"
                m_ep["options"]["MINIMUM PRESSURE"] = "0.0"
                m_ep["options"]["REQUIRED PRESSURE"] = f"{p_min_emerg_m:.4f}"
                m_ep["options"]["PRESSURE EXPONENT"] = "0.5"
                m_ep["options"]["TRIALS"] = "100"
                m_ep["options"]["ACCURACY"] = "0.001"
                m_ep["options"]["UNBALANCED"] = "Continue 10"
                m_ep["times"] = {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"}

                safe_slug = re.sub(r"[^A-Za-z0-9_]+", "_", pid_break)
                try:
                    solved_ep = ep_backend.solve_model(m_ep, run_root, f"Break_{idx:02d}_{safe_slug}")
                    parsed = solved_ep["parsed"]
                    if parsed["node_blocks"] and parsed["link_blocks"]:
                        n_res = parsed["node_blocks"][0][1]
                        l_res = parsed["link_blocks"][0][1]
                        used_backend_this = "epanet22_pda"
                    else:
                        n_res, l_res = _solve_pda_python_fallback(
                            m_scen, p_min_emerg_m, p_min_crit_m, crit_set, headloss_formula
                        )
                        used_backend_this = "python_wagner_pda_fallback"
                except Exception:
                    n_res, l_res = _solve_pda_python_fallback(
                        m_scen, p_min_emerg_m, p_min_crit_m, crit_set, headloss_formula
                    )
                    used_backend_this = "python_wagner_pda_fallback"
            else:
                n_res, l_res = _solve_pda_python_fallback(
                    m_scen, p_min_emerg_m, p_min_crit_m, crit_set, headloss_formula
                )
                used_backend_this = "python_wagner_pda_fallback"

            # Compute ADF_s, ADF_{crit,s}, residual pressures, Todini I_r^{(s)}, and bottlenecks
            q_del_tot = 0.0
            q_del_crit = 0.0
            p_conn_vals: List[float] = []
            p_all_vals: List[float] = []
            p_crit_vals: List[float] = []

            todini_num = 0.0
            todini_req_power = 0.0

            for jid in real_juncs:
                q_req = contingency_demands.get(jid, 0.0)
                z_j = float(m_scen["junctions"][jid]["elev"])
                is_crit = jid in crit_set
                p_serv_j = float(p_min_crit_m) if (is_crit and p_min_crit_m is not None) else p_min_emerg_m

                if jid not in reach_nodes or jid not in n_res:
                    p_j = 0.0
                    h_j = z_j
                    q_del_j = 0.0
                else:
                    p_j = float(n_res[jid]["pressure_m"])
                    h_j = float(n_res[jid]["head_m"])
                    # Enforce exact Wagner PDA delivery against node-specific service pressure
                    if p_j <= 0.0:
                        q_del_j = 0.0
                    elif p_j >= p_serv_j:
                        q_del_j = q_req
                    else:
                        q_del_j = q_req * math.sqrt(p_j / p_serv_j)
                    # When EPANET PDA delivered even less due to network pressure drop, take conservative min
                    if used_backend_this == "epanet22_pda":
                        ep_del = max(float(n_res[jid]["demand_lps"]), 0.0)
                        q_del_j = min(q_del_j, ep_del) if not is_crit else min(q_del_j, q_req)
                    p_conn_vals.append(p_j)

                p_all_vals.append(p_j)
                q_del_tot += q_del_j
                if is_crit:
                    q_del_crit += q_del_j
                    p_crit_vals.append(p_j)

                h_req_j = z_j + p_serv_j
                todini_num += q_del_j * (h_j - h_req_j)
                todini_req_power += q_del_j * h_req_j

            # Source input hydraulic power sum(Q_k * H_k)
            src_power = 0.0
            for sid in sources:
                if sid in n_res:
                    q_in_net = max(-float(n_res[sid]["demand_lps"]), 0.0)
                    h_s = float(n_res[sid]["head_m"])
                    src_power += q_in_net * h_s
            # Add active pump hydraulic power if any
            for pmp_id, pmp in (m_scen.get("pumps") or {}).items():
                if pmp_id in l_res:
                    q_p = max(abs(float(l_res[pmp_id]["flow_lps"])), 0.0)
                    h_n1 = float(n_res.get(pmp["node1"], {}).get("head_m", 0.0))
                    h_n2 = float(n_res.get(pmp["node2"], {}).get("head_m", 0.0))
                    src_power += q_p * max(h_n2 - h_n1, 0.0)

            todini_den = src_power - todini_req_power
            if todini_den > 1e-6 and q_del_tot > 1e-6:
                ir_raw = todini_num / todini_den
                todini_ir = max(0.0, min(1.0, ir_raw))
            else:
                ir_raw = 0.0
                todini_ir = 0.0

            adf = (q_del_tot / q_req_tot) if q_req_tot > 1e-9 else 1.0
            adf = max(0.0, min(1.0, adf))
            adf_crit = (
                max(0.0, min(1.0, q_del_crit / q_req_crit_tot))
                if (crit_set and q_req_crit_tot > 1e-9)
                else (1.0 if (crit_set and all(p >= (p_min_crit_m or 0.0) for p in p_crit_vals)) else (0.0 if crit_set else None))
            )

            p_min_res = min(p_all_vals) if p_all_vals else 0.0
            p_min_conn = min(p_conn_vals) if p_conn_vals else 0.0
            p_min_crit_obs = min(p_crit_vals) if p_crit_vals else None

            # Inspect active pipes for v_max and headloss bottlenecks -> DN_next recommendation
            v_max_obs = 0.0
            scen_bottlenecks: List[Dict[str, Any]] = []
            for lid, lrec in l_res.items():
                if lid not in (m_scen.get("pipes") or {}) or lid == pid_break:
                    continue
                v_l = abs(float(lrec.get("velocity_mps", 0.0)))
                hl_l = abs(float(lrec.get("headloss_m_per_km", 0.0)))
                if v_l > v_max_obs:
                    v_max_obs = v_l
                reasons: List[str] = []
                if v_l > v_max_lim + 1e-3:
                    reasons.append(f"v={v_l:.2f} m/s > v_max={v_max_lim:.2f} m/s")
                if hl_l > 10.0 and (p_min_res < p_min_emerg_m - 1e-3 or adf < 0.999):
                    reasons.append(f"high gradient S_f={hl_l:.1f} m/km under pressure deficit")
                if reasons:
                    cur_d = float(m_scen["pipes"][lid]["diameter"])
                    nxt_row = _next_catalog_pipe(cur_d)
                    bn = {
                        "pipe_id": lid,
                        "current_dn_mm": round(cur_d, 1),
                        "velocity_mps": round(v_l, 3),
                        "headloss_m_per_km": round(hl_l, 2),
                        "recommended_dn_next_mm": float(nxt_row["dn"]) if nxt_row else None,
                        "recommended_material": str(nxt_row["material"]) if nxt_row else "Catalog max reached",
                        "triggered_by_break": pid_break,
                        "reason": "; ".join(reasons),
                    }
                    scen_bottlenecks.append(bn)
                    prev_agg = agg_bottlenecks.get(lid)
                    if prev_agg is None or v_l > prev_agg["velocity_mps"]:
                        agg_bottlenecks[lid] = bn

            crit_ok = (adf_crit is None) or (adf_crit >= 0.999 and (p_min_crit_obs is None or p_min_crit_obs >= (p_min_crit_m or 0.0) - 1e-3))
            if adf >= 0.999 and p_min_res >= p_min_emerg_m - 1e-3 and crit_ok and v_max_obs <= v_max_lim + 1e-3 and not disc_juncs:
                status = "PASS"
            elif adf < 0.80 or (adf_crit is not None and adf_crit < 0.95) or len(disc_juncs) > 0:
                status = "CRITICAL_FAILURE"
            else:
                status = "DEGRADED"

            scenarios.append({
                "scenario_index": idx,
                "broken_pipe_id": pid_break,
                "node1": cand["node1"],
                "node2": cand["node2"],
                "diameter_mm": cand["diameter_mm"],
                "selection_reason": cand["selection_reason"],
                "hci": cand["hci"],
                "is_bridge": cand["is_bridge"],
                "solver_backend": used_backend_this,
                "disconnected_nodes": disc_juncs,
                "disconnected_count": len(disc_juncs),
                "adf": round(adf, 4),
                "adf_crit": round(adf_crit, 4) if adf_crit is not None else None,
                "p_min_res_m": round(p_min_res, 2),
                "p_min_connected_m": round(p_min_conn, 2),
                "p_min_crit_res_m": round(p_min_crit_obs, 2) if p_min_crit_obs is not None else None,
                "v_max_mps": round(v_max_obs, 3),
                "todini_ir": round(todini_ir, 4),
                "todini_ir_raw": round(ir_raw, 4),
                "bottleneck_pipes": scen_bottlenecks,
                "status": status,
            })
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()

    worst_adf = min((s["adf"] for s in scenarios), default=1.0)
    crit_adfs = [s["adf_crit"] for s in scenarios if s["adf_crit"] is not None]
    worst_adf_crit = min(crit_adfs) if crit_adfs else None
    worst_p_min = min((s["p_min_res_m"] for s in scenarios), default=0.0)
    worst_ir = min((s["todini_ir"] for s in scenarios), default=0.0)
    max_v_cont = max((s["v_max_mps"] for s in scenarios), default=0.0)
    all_pass = (
        len(cand_analysis["internal_spof_bridges"]) == 0
        and all(s["status"] == "PASS" for s in scenarios)
    )

    return {
        "enabled": True,
        "demand_basis": demand_basis,
        "demand_basis_formula": demand_mult_note,
        "total_contingency_demand_lps": round(q_req_tot, 4),
        "p_min_emerg_m": round(p_min_emerg_m, 2),
        "p_min_crit_m": round(p_min_crit_m, 2) if p_min_crit_m is not None else None,
        "p_zero_m": 0.0,
        "critical_node_ids": sorted(crit_set),
        "candidate_analysis": cand_analysis,
        "isolation_valve_plan": valve_plan,
        "scenarios": scenarios,
        "reinforcement_recommendations": sorted(agg_bottlenecks.values(), key=lambda r: -r["velocity_mps"]),
        "summary": {
            "scenarios_evaluated": len(scenarios),
            "scenarios_passed": sum(1 for s in scenarios if s["status"] == "PASS"),
            "internal_spof_count": len(cand_analysis["internal_spof_bridges"]),
            "border_clipped_stub_count": len(cand_analysis["border_clipped_stubs"]),
            "boundary_clipped_node_count": cand_analysis["boundary_clipped_node_count"],
            "total_isolation_valves": valve_plan["total_valves"],
            "isolation_segment_count": valve_plan["segment_count"],
            "worst_case_adf": round(worst_adf, 4),
            "worst_case_adf_crit": round(worst_adf_crit, 4) if worst_adf_crit is not None else None,
            "worst_case_p_min_m": round(worst_p_min, 2),
            "worst_case_todini_ir": round(worst_ir, 4),
            "max_contingency_v_mps": round(max_v_cont, 3),
            "overall_pass": all_pass,
        },
    }
