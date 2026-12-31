"""Data-driven elevation clustering, series _V PRV insertion & EPANET scenario builder."""
from __future__ import annotations

import copy
import heapq
import math
from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

from spatial.dem import resolve_dem_vertical_uncertainty_m
from spatial.discretization import (
    _interpolate_polyline_point,
    _polyline_len_2d,
    _split_polyline_at_fractions,
    orient_pipe_vertices,
    route_polyline_along_street_graph,
)
from .topology import _build_directed_hydraulic_graph, _source_ids, validate_network_topology


def _compute_zone_graph_stats(
    members: Set[str],
    undir_adj: Dict[str, Set[str]],
) -> Tuple[int, int, int, int]:
    """Return (V, E, connected_components, num_loops = E - V + C) for induced subgraph."""
    v_cnt = len(members)
    if v_cnt == 0:
        return 0, 0, 0, 0
    seen: Set[str] = set()
    comps = 0
    edge_deg_sum = 0
    for u in members:
        nbrs_in = [nb for nb in undir_adj.get(u, ()) if nb in members]
        edge_deg_sum += len(nbrs_in)
        if u not in seen:
            comps += 1
            q = deque([u])
            seen.add(u)
            while q:
                cur = q.popleft()
                for nb in undir_adj.get(cur, ()):
                    if nb in members and nb not in seen:
                        seen.add(nb)
                        q.append(nb)
    e_cnt = edge_deg_sum // 2
    return v_cnt, e_cnt, comps, e_cnt - v_cnt + comps


def _find_cycle_nodes_and_bridges(
    nodes: Set[str],
    edges: List[Tuple[str, str]],
) -> Tuple[Set[str], Set[Tuple[str, str]]]:
    """Iterative Tarjan bridge finder; returns (cycle_nodes, bridge_edge_pairs)."""
    adj: Dict[str, List[Tuple[str, int]]] = {n: [] for n in nodes}
    for e_idx, (u, v) in enumerate(edges):
        if u in adj and v in adj and u != v:
            adj[u].append((v, e_idx))
            adj[v].append((u, e_idx))

    disc: Dict[str, int] = {}
    low: Dict[str, int] = {}
    bridge_indices: Set[int] = set()
    timer = 0

    for root in sorted(nodes):
        if root in disc:
            continue
        stack: List[Tuple[str, int, int]] = [(root, -1, 0)]
        disc[root] = low[root] = timer
        timer += 1
        while stack:
            u, p_edge, idx_i = stack[-1]
            nbrs = adj[u]
            if idx_i < len(nbrs):
                stack[-1] = (u, p_edge, idx_i + 1)
                v, e_idx = nbrs[idx_i]
                if e_idx == p_edge:
                    continue
                if v not in disc:
                    disc[v] = low[v] = timer
                    timer += 1
                    stack.append((v, e_idx, 0))
                else:
                    if disc[v] < low[u]:
                        low[u] = disc[v]
            else:
                stack.pop()
                if stack:
                    parent = stack[-1][0]
                    if low[u] < low[parent]:
                        low[parent] = low[u]
                    if low[u] > disc[parent]:
                        bridge_indices.add(p_edge)

    bridges: Set[Tuple[str, str]] = set()
    cycle_nodes: Set[str] = set()
    for e_idx, (u, v) in enumerate(edges):
        pair = (min(u, v), max(u, v))
        if e_idx in bridge_indices:
            bridges.add(pair)
        else:
            cycle_nodes.add(u)
            cycle_nodes.add(v)
    return cycle_nodes, bridges


def audit_zone_connectivity_and_loops(
    model: Dict[str, Any],
    zones: List[Dict[str, Any]],
    prvs: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Audit per-zone closed loops (E - V + C >= 1 where street topology supports it) & dead-end spurs."""
    juncs = set((model.get("junctions") or {}).keys())
    dummy_set = {str(p.get("dummy_node")) for p in (prvs or []) if p.get("dummy_node")}
    eval_nodes = {j for j in juncs if j not in dummy_set and not str(j).endswith(("_V", "_DS_V", "_V0", "_V1", "_V2"))}

    undir_adj: Dict[str, Set[str]] = {j: set() for j in eval_nodes}
    full_edges: List[Tuple[str, str]] = []
    seen_pairs: Set[Tuple[str, str]] = set()
    for p in (model.get("pipes") or {}).values():
        if str(p.get("status", "Open")).strip().upper() == "CLOSED":
            continue
        u, v = str(p.get("node1") or ""), str(p.get("node2") or "")
        if u in eval_nodes and v in eval_nodes and u != v:
            pair = (min(u, v), max(u, v))
            undir_adj[u].add(v)
            undir_adj[v].add(u)
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                full_edges.append((u, v))

    v_full, e_full, c_full, total_network_loops = _compute_zone_graph_stats(eval_nodes, undir_adj)
    cycle_nodes, _ = _find_cycle_nodes_and_bridges(eval_nodes, full_edges)

    per_zone: List[Dict[str, Any]] = []
    total_intra_loops = 0
    unlooped_loop_capable: List[str] = []
    unavoidable_spurs_all: List[str] = []

    for zi, z in enumerate(zones, start=1):
        members = {str(j) for j in (z.get("junctions") or []) if str(j) in eval_nodes}
        vz, ez, cz, loops_z = _compute_zone_graph_stats(members, undir_adj)
        total_intra_loops += max(loops_z, 0)
        z_cycle_nodes = members & cycle_nodes
        # A zone's street topology supports an intra-zone closed loop when >= 3 cycle nodes form a non-bridge loop cluster
        supports_loop = loops_z >= 1 or (len(z_cycle_nodes) >= 3 and ez >= vz and vz >= 3)
        if supports_loop and loops_z < 1:
            unlooped_loop_capable.append(str(z.get("name") or f"Zone {zi}"))

        dead_spurs = sorted(j for j in members if len(undir_adj.get(j, ())) <= 1)
        unavoidable_spurs_all.extend(dead_spurs)
        prv_deg1 = sorted(
            j for j in members
            if len(undir_adj.get(j, ())) >= 2
            and sum(1 for nb in undir_adj.get(j, ()) if nb in members) <= 1
        )
        per_zone.append({
            "zone_index": zi,
            "name": str(z.get("name") or f"Zone {zi}"),
            "vertices": vz,
            "edges": ez,
            "connected_components": cz,
            "num_loops": loops_z,
            "is_looped": loops_z >= 1,
            "street_topology_supports_loop": supports_loop,
            "dead_end_spurs": dead_spurs,
            "dead_end_spur_count": len(dead_spurs),
            "prv_isolated_dead_ends": prv_deg1,
        })

    return {
        "total_network_nodes": v_full,
        "total_network_edges": e_full,
        "total_network_loops": total_network_loops,
        "total_intra_zone_loops": total_intra_loops,
        "looped_zone_count": sum(1 for r in per_zone if r["is_looped"]),
        "zone_count": len(per_zone),
        "unlooped_loop_capable_zones": unlooped_loop_capable,
        "all_loop_capable_zones_closed": len(unlooped_loop_capable) == 0,
        "unavoidable_dead_end_spurs": sorted(set(unavoidable_spurs_all)),
        "unavoidable_dead_end_spurs_count": len(set(unavoidable_spurs_all)),
        "zones": per_zone,
    }


def _estimate_source_head_bounds(
    cfg: Dict[str, Any],
    starter_model: Dict[str, Any],
) -> Dict[str, Tuple[float, float]]:
    """Return {source_id: (h_min_m, h_max_m)} for every reservoir/tank (accounting for pumps)."""
    src_cfg = cfg["source_and_storage"]
    primary_res = cfg["topology"]["source_reservoir_id"]
    convert_res = bool(src_cfg.get("eps_convert_reservoir_to_tank", True))

    bounds: Dict[str, Tuple[float, float]] = {}
    for rid, r in starter_model.get("reservoirs", {}).items():
        h_raw = float(r["head"])
        if convert_res and rid == primary_res:
            h_lo = float(src_cfg["tank_h_min_head_m"])
            h_hi = float(src_cfg["tank_h_max_head_m"])
        else:
            h_lo = h_hi = h_raw
        # If a pump draws directly from this reservoir, estimate max shutoff boost from its curve
        max_boost = 0.0
        for pmp in starter_model.get("pumps", {}).values():
            if pmp["node1"] == rid:
                import re
                m_c = re.search(r"HEAD\s+(\S+)", str(pmp.get("params", "")), re.I)
                if m_c and m_c.group(1) in starter_model.get("curves", {}):
                    pts = starter_model["curves"][m_c.group(1)]
                    max_boost = max(max_boost, max(y for _, y in pts))
        bounds[rid] = (h_lo, h_hi + max_boost)

    for tid, t in starter_model.get("tanks", {}).items():
        elev = float(t["elev"])
        bounds[tid] = (elev + float(t["min_level"]), elev + float(t["max_level"]))

    return bounds


def auto_cluster_zones_and_prvs(
    cfg: Dict[str, Any],
    starter_model: Dict[str, Any],
    dem_vertical_uncertainty_m: Optional[float] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Purely data-driven elevation zoning and series _V PRV placement with provenance-aware sigma_DEM."""
    topo_check = validate_network_topology(starter_model)
    if not topo_check["valid"]:
        raise ValueError(
            "Cannot establish hydraulic zoning — starter network failed topology validation:\n  - "
            + "\n  - ".join(topo_check["errors"])
        )

    crit = cfg["criteria"]
    p_min = float(crit["p_min_m"])
    p_max = float(crit["p_max_m"])
    if not (math.isfinite(p_min) and math.isfinite(p_max) and 0.0 <= p_min < p_max):
        raise ValueError(f"Invalid pressure bounds: require finite 0 <= p_min < p_max (got [{p_min}, {p_max}]).")

    zcfg = cfg.get("zoning") or {}
    headloss_margin = float(zcfg.get("headloss_margin_m", 0.0))
    pressure_buffer = float(zcfg.get("pressure_buffer_m", 0.0))
    if headloss_margin < 0.0 or pressure_buffer < 0.0:
        raise ValueError("zoning.headloss_margin_m and zoning.pressure_buffer_m must be >= 0.")

    sigma_override = dem_vertical_uncertainty_m
    if sigma_override is None:
        sigma_override = zcfg.get("dem_vertical_uncertainty_m")
    if sigma_override is None:
        sigma_override = crit.get("dem_vertical_uncertainty_m")
    sigma_dem, sigma_basis = resolve_dem_vertical_uncertainty_m(
        data_provenance=cfg.get("data_provenance"),
        explicit_override_m=sigma_override,
    )

    eff_pressure_buffer = pressure_buffer + sigma_dem
    usable_band = (p_max - p_min) - headloss_margin - 2.0 * eff_pressure_buffer
    if usable_band <= 0.0:
        raise ValueError(
            f"Configured zoning margins and DEM vertical uncertainty (sigma_DEM={sigma_dem:.2f} m) leave "
            f"non-positive elevation band: (p_max - p_min) - headloss_margin - 2*(pressure_buffer + sigma_DEM) = "
            f"{usable_band:.3f} m <= 0."
        )

    elevs = {j: float(d["elev"]) for j, d in starter_model["junctions"].items()}
    z_max = max(elevs.values())
    z_min = min(elevs.values())
    total_relief = z_max - z_min

    src_bounds = _estimate_source_head_bounds(cfg, starter_model)
    max_source_hgl = max(hi for _, hi in src_bounds.values())
    min_source_hgl = min(lo for lo, _ in src_bounds.values())

    # Check basic hydraulic feasibility: at least one source must be able to supply z_max + p_min
    if max_source_hgl < z_max + p_min:
        raise ValueError(
            f"Hydraulically infeasible source head: maximum source HGL ({max_source_hgl:.2f} m) "
            f"is below highest junction elevation + P_min ({z_max:.2f} + {p_min:.2f} = {z_max + p_min:.2f} m)."
        )

    # Number of elevation zones derived purely from actual relief and usable pressure band
    if total_relief <= usable_band + 1e-9:
        n_zones = 1
        step = max(total_relief, usable_band)
    else:
        n_zones = int(math.ceil(total_relief / usable_band))
        step = total_relief / n_zones

    raw_zone: Dict[str, int] = {}
    for j, z in elevs.items():
        if n_zones == 1:
            raw_zone[j] = 0
        else:
            k = int((z_max - z) / step)
            raw_zone[j] = min(max(k, 0), n_zones - 1)

    adj, _ = _build_directed_hydraulic_graph(starter_model, exclude_prvs=False)
    sources = _source_ids(starter_model)

    # Downstream-hill feasibility promotion (data-driven, using ONLY configured margins)
    promoted_nodes: Dict[str, str] = {}
    if n_zones > 1:
        for u in sorted(elevs.keys()):
            visited: Set[str] = set(sources)
            q_sub = deque(sources)
            while q_sub:
                cur = q_sub.popleft()
                for nxt, _, _ in adj.get(cur, []):
                    if nxt != u and nxt not in visited:
                        visited.add(nxt)
                        q_sub.append(nxt)
            subtree_nodes = [n for n in elevs if n not in visited]
            if not subtree_nodes:
                continue
            z_hill = max(elevs[n] for n in subtree_nodes)
            orig_k = raw_zone[u]
            while raw_zone[u] > 0:
                band_floor = max(z_min, z_max - (raw_zone[u] + 1) * step)
                band_max_hgl = band_floor + p_max - eff_pressure_buffer
                hill_min_hgl = z_hill + p_min + eff_pressure_buffer + headloss_margin
                if band_max_hgl < hill_min_hgl:
                    raw_zone[u] -= 1
                else:
                    break
            if raw_zone[u] != orig_k:
                promoted_nodes[u] = (
                    f"Promoted zone {orig_k}->{raw_zone[u]} to serve downstream hill z_hill={z_hill:.2f} m"
                )

    # Multi-source HGL-aware starting zone for each source
    src_start_zone: Dict[str, int] = {}
    for sid, (_, h_hi) in src_bounds.items():
        if n_zones == 1:
            src_start_zone[sid] = 0
        else:
            # Highest elevation this source can supply at P_min
            max_servable_z = h_hi - p_min
            k_src = int((z_max - min(z_max, max_servable_z)) / step)
            src_start_zone[sid] = min(max(k_src, 0), n_zones - 1)

    # Directed minimax path relaxation from sources
    eff_zone: Dict[str, int] = dict(src_start_zone)
    pq: List[Tuple[int, str]] = [(z_idx, sid) for sid, z_idx in src_start_zone.items()]
    heapq.heapify(pq)
    while pq:
        cur_z, u = heapq.heappop(pq)
        if cur_z > eff_zone.get(u, 10**9):
            continue
        for v, _, _ in adj.get(u, []):
            if v in sources:
                continue
            cand_z = max(cur_z, raw_zone.get(v, cur_z))
            if cand_z < eff_zone.get(v, 10**9):
                eff_zone[v] = cand_z
                heapq.heappush(pq, (cand_z, v))

    # Never silently assign unreachable junctions
    unreachable = sorted(j for j in elevs if j not in eff_zone)
    if unreachable:
        raise ValueError(
            f"Unreachable junctions cannot be assigned to any pressure zone: {unreachable}"
        )

    used_indices = sorted(set(eff_zone[j] for j in elevs))
    remap = {old: new for new, old in enumerate(used_indices)}
    node_zone: Dict[str, int] = {j: remap[eff_zone[j]] for j in elevs}

    # Check if Pass 1 (uniform-width elevation slicing) yields all-feasible zones
    pass1_feasible = True
    for z_idx in range(len(used_indices)):
        members = [j for j, zi in node_zone.items() if zi == z_idx]
        z_lo_m = min(elevs[j] for j in members)
        z_hi_m = max(elevs[j] for j in members)
        if (z_hi_m + p_min + eff_pressure_buffer) > (z_lo_m + p_max - eff_pressure_buffer) + 1e-6:
            pass1_feasible = False
            break

    zoning_strategy = "uniform_elevation_slicing"
    if not pass1_feasible:
        # Pass 2: Exact Graph-Aware Top-Down Minimax Feasible Peeling
        # Handles non-monotonic hillside saddles where uniform elevation bands force
        # valley nodes into incompatible upper slices. Pure graph physics (zero hardcoding).
        zoning_strategy = "graph_aware_minimax_peeling"
        h_req_map = {j: elevs[j] + p_min + eff_pressure_buffer for j in elevs}
        h_allow_map = {j: elevs[j] + p_max - eff_pressure_buffer for j in elevs}

        # Step 2a: Exact max-min bottleneck reachability from all sources
        u_global: Dict[str, float] = {}
        bottleneck_node: Dict[str, str] = {}
        pq_g: List[Tuple[float, str]] = []
        for sid, (_, h_hi) in src_bounds.items():
            u_global[sid] = h_hi
            bottleneck_node[sid] = sid
            heapq.heappush(pq_g, (-h_hi, sid))
        while pq_g:
            neg_u, cur = heapq.heappop(pq_g)
            cur_u = -neg_u
            if cur_u < u_global.get(cur, -1e18) - 1e-9:
                continue
            for nxt, _, _ in adj.get(cur, []):
                if nxt in sources:
                    continue
                cand = min(cur_u, h_allow_map[nxt])
                cand_bn = nxt if h_allow_map[nxt] <= cur_u + 1e-9 else bottleneck_node[cur]
                if cand > u_global.get(nxt, -1e18) + 1e-9:
                    u_global[nxt] = cand
                    bottleneck_node[nxt] = cand_bn
                    heapq.heappush(pq_g, (-cand, nxt))

        infeasible_nodes = [
            (h_req_map[j] + headloss_margin - u_global.get(j, -1e18), j)
            for j in elevs
            if u_global.get(j, -1e18) < h_req_map[j] + headloss_margin - 1e-6
        ]
        if infeasible_nodes:
            deficit, j_bad = max(infeasible_nodes)
            saddle_id = bottleneck_node.get(j_bad, "unknown")
            if saddle_id in elevs:
                saddle_desc = f"valley saddle '{saddle_id}' (z={elevs[saddle_id]:.2f} m)"
            else:
                saddle_desc = f"upstream bottleneck '{saddle_id}'"
            min_feasible_p_max = round(p_max + deficit + 0.5, 1)
            raise ValueError(
                f"Gravity-only PRV zoning is physically infeasible for junction '{j_bad}' "
                f"(z={elevs[j_bad]:.2f} m): required HGL={h_req_map[j_bad] + headloss_margin:.2f} m "
                f"exceeds maximum gravity-reachable bottleneck HGL={u_global.get(j_bad, float('nan')):.2f} m "
                f"at {saddle_desc} by {deficit:.2f} m under P in [{p_min}, {p_max}] m (sigma_DEM={sigma_dem:.2f} m). "
                f"A valley saddle along every supply path requires either a localized booster pump or raising "
                f"minimum gravity-only P_max >= {min_feasible_p_max:.1f} m."
            )

        # Step 2b: Top-down feasible zone peeling with monotone target HGL cascade
        assigned: Set[str] = set()
        unassigned: Set[str] = set(elevs.keys())
        node_zone = {}
        peeled_target_hgls: List[float] = []
        z_cursor = 0
        desired_hr = max(headloss_margin, min(0.25 * usable_band, 8.0))

        while unassigned:
            v_top = max(unassigned, key=lambda n: (h_req_map[n], n))
            h_star = h_req_map[v_top]

            # Max-min bottleneck ceiling from eligible sources & already-assigned higher zones
            u_cur: Dict[str, float] = {}
            pq_c: List[Tuple[float, str]] = []
            for sid, (_, h_hi) in src_bounds.items():
                if h_hi >= h_star - 1e-6:
                    u_cur[sid] = h_hi
                    heapq.heappush(pq_c, (-h_hi, sid))
            for an in assigned:
                cap_a = peeled_target_hgls[node_zone[an]]
                u_cur[an] = cap_a
                heapq.heappush(pq_c, (-cap_a, an))

            while pq_c:
                neg_u, cur = heapq.heappop(pq_c)
                cur_u = -neg_u
                if cur_u < u_cur.get(cur, -1e18) - 1e-9:
                    continue
                for nxt, _, _ in adj.get(cur, []):
                    if nxt not in unassigned:
                        continue
                    cand = min(cur_u, h_allow_map[nxt])
                    if cand > u_cur.get(nxt, -1e18) + 1e-9:
                        u_cur[nxt] = cand
                        heapq.heappush(pq_c, (-cand, nxt))

            if v_top not in u_cur or u_cur[v_top] < h_star - 1e-6:
                raise ValueError(
                    f"Graph-aware peeling could not reach hilltop junction '{v_top}' "
                    f"(required HGL={h_star:.2f} m) from upstream zones."
                )

            avail_hr = max(0.0, u_cur[v_top] - h_star)
            target_hr = min(avail_hr, desired_hr)
            h_allow_thresh = h_star + target_hr - 1e-6

            # Collect connected component of unassigned nodes with h_allow >= h_allow_thresh
            z_members: Set[str] = set()
            q_bfs = deque(u_cur.keys() - unassigned)
            while q_bfs:
                cur = q_bfs.popleft()
                for nxt, _, _ in adj.get(cur, []):
                    if nxt in unassigned and nxt not in z_members and h_allow_map[nxt] >= h_allow_thresh:
                        z_members.add(nxt)
                        q_bfs.append(nxt)

            if v_top not in z_members:
                # Fallback with zero extra margin to guarantee v_top inclusion
                z_members = set()
                q_bfs = deque(u_cur.keys() - unassigned)
                while q_bfs:
                    cur = q_bfs.popleft()
                    for nxt, _, _ in adj.get(cur, []):
                        if nxt in unassigned and nxt not in z_members and h_allow_map[nxt] >= h_star - 1e-6:
                            z_members.add(nxt)
                            q_bfs.append(nxt)

            for m_id in z_members:
                node_zone[m_id] = z_cursor
            assigned |= z_members
            unassigned -= z_members

            z_lo_p2 = min(elevs[j] for j in z_members)
            z_hi_p2 = max(elevs[j] for j in z_members)
            z_min_req = z_hi_p2 + p_min + eff_pressure_buffer
            z_max_all = z_lo_p2 + p_max - eff_pressure_buffer
            # Cap target HGL by feeding upstream zones / sources so cascade is strictly monotone
            feed_caps: List[float] = []
            for m_id in z_members:
                for nb, _, _ in adj.get(m_id, []):
                    if nb in sources:
                        feed_caps.append(src_bounds[nb][1])
                    elif nb in node_zone and node_zone[nb] < z_cursor:
                        feed_caps.append(peeled_target_hgls[node_zone[nb]])
            eff_ceil = min([z_max_all] + feed_caps) if feed_caps else z_max_all
            eff_ceil = max(eff_ceil, z_min_req)
            peeled_target_hgls.append(round(0.5 * (z_min_req + eff_ceil), 2))
            z_cursor += 1

        used_indices = list(range(z_cursor))

    # Step 2c: Loop-Preserving Zone Refinement (preserve closed loops within each feasible zone)
    # Build undirected open junction graph to detect cycle edges and optimize intra-zone loop closure.
    undir_j_adj: Dict[str, Set[str]] = {j: set() for j in elevs}
    j_edge_list: List[Tuple[str, str]] = []
    seen_j_pairs: Set[Tuple[str, str]] = set()
    for p in starter_model.get("pipes", {}).values():
        if str(p.get("status", "Open")).strip().upper() == "CLOSED":
            continue
        u, v = str(p.get("node1") or ""), str(p.get("node2") or "")
        if u in undir_j_adj and v in undir_j_adj and u != v:
            pair = (min(u, v), max(u, v))
            undir_j_adj[u].add(v)
            undir_j_adj[v].add(u)
            if pair not in seen_j_pairs:
                seen_j_pairs.add(pair)
                j_edge_list.append((u, v))

    cycle_j_nodes, _ = _find_cycle_nodes_and_bridges(set(elevs.keys()), j_edge_list)
    _, _, _, total_base_loops = _compute_zone_graph_stats(set(elevs.keys()), undir_j_adj)

    def _zone_feasible(members: Set[str]) -> bool:
        if not members:
            return False
        zlo = min(elevs[m_id] for m_id in members)
        zhi = max(elevs[m_id] for m_id in members)
        return (zhi + p_min + eff_pressure_buffer) <= (zlo + p_max - eff_pressure_buffer) + 1e-6

    def _valid_monotone_zoning(cand_nz: Dict[str, int]) -> bool:
        z_groups: Dict[int, Set[str]] = {}
        for j_id, zi_v in cand_nz.items():
            z_groups.setdefault(zi_v, set()).add(j_id)
        if not all(_zone_feasible(mems) for mems in z_groups.values()):
            return False
        z_min_req_map: Dict[int, float] = {}
        z_target_map: Dict[int, float] = {}
        for zi_v in sorted(z_groups.keys()):
            mems = z_groups[zi_v]
            zlo = min(elevs[m_id] for m_id in mems)
            zhi = max(elevs[m_id] for m_id in mems)
            mreq = zhi + p_min + eff_pressure_buffer
            mall = zlo + p_max - eff_pressure_buffer
            z_min_req_map[zi_v] = mreq
            feed_c = [src_bounds[s][1] for s in sources for m_id in mems if any(nb == m_id for nb, _, _ in adj.get(s, []))]
            for m_id in mems:
                for nb in undir_j_adj.get(m_id, ()):
                    nb_z = cand_nz.get(nb)
                    if nb_z is not None and nb_z < zi_v and nb_z in z_target_map:
                        feed_c.append(z_target_map[nb_z])
            ceil_h = min([mall] + feed_c) if feed_c else mall
            if ceil_h + 1e-6 < mreq:
                return False
            z_target_map[zi_v] = 0.5 * (mreq + ceil_h)

        # Verify source-to-all reachability along non-decreasing zone indices and strictly non-increasing HGL
        reached: Set[str] = set()
        q_chk: deque[str] = deque()
        for sid, (_, h_hi) in src_bounds.items():
            for nxt, _, _ in adj.get(sid, []):
                if nxt in cand_nz and nxt not in reached:
                    if h_hi + 1e-6 >= z_min_req_map[cand_nz[nxt]]:
                        reached.add(nxt)
                        q_chk.append(nxt)
        while q_chk:
            cur = q_chk.popleft()
            zc = cand_nz[cur]
            for nxt, _, _ in adj.get(cur, []):
                if nxt in cand_nz and nxt not in reached:
                    zn = cand_nz[nxt]
                    if zn == zc or (zn > zc and z_target_map[zc] + 1e-6 >= z_min_req_map[zn]):
                        reached.add(nxt)
                        q_chk.append(nxt)
        return len(reached) == len(elevs)

    def _remap_contiguous(cand_nz: Dict[str, int]) -> Dict[str, int]:
        u_vals = sorted(set(cand_nz.values()))
        rmap = {old: new for new, old in enumerate(u_vals)}
        return {k: rmap[v] for k, v in cand_nz.items()}

    if total_base_loops >= 1 and len(used_indices) > 1:
        loop_refinement_applied = False
        # Phase 2c-1: Feasible adjacent-zone merge for unlooped/fragmented slivers
        merged_progress = True
        while merged_progress:
            merged_progress = False
            cur_zids = sorted(set(node_zone.values()))
            if len(cur_zids) <= 1:
                break
            groups_map: Dict[int, Set[str]] = {zi: {j for j, zv in node_zone.items() if zv == zi} for zi in cur_zids}
            for zi in cur_zids:
                _, _, c_z, loops_z = _compute_zone_graph_stats(groups_map[zi], undir_j_adj)
                if loops_z >= 1 and c_z <= 1:
                    continue
                for nb_z in (zi - 1, zi + 1):
                    if nb_z not in groups_map:
                        continue
                    if not _zone_feasible(groups_map[zi] | groups_map[nb_z]):
                        continue
                    cand = dict(node_zone)
                    keep_z = min(zi, nb_z)
                    drop_z = max(zi, nb_z)
                    for j_id, zv in list(cand.items()):
                        if zv == drop_z:
                            cand[j_id] = keep_z
                    cand = _remap_contiguous(cand)
                    if _valid_monotone_zoning(cand):
                        node_zone = cand
                        merged_progress = True
                        loop_refinement_applied = True
                        break
                if merged_progress:
                    break

        # Phase 2c-2: Cycle-preserving single- and two-node boundary transfers
        for _step_lp in range(2 * len(elevs)):
            cur_zids = sorted(set(node_zone.values()))
            if len(cur_zids) <= 1:
                break
            groups_map = {zi: {j for j, zv in node_zone.items() if zv == zi} for zi in cur_zids}
            stats_map = {zi: _compute_zone_graph_stats(mems, undir_j_adj) for zi, mems in groups_map.items()}
            best_move: Optional[Tuple[Tuple[int, int, float], Dict[str, int]]] = None

            for zi in cur_zids:
                _, _, cz_cur, lz_cur = stats_map[zi]
                if lz_cur >= 1 and cz_cur <= 1:
                    continue
                mems_z = groups_map[zi]
                if not (mems_z & cycle_j_nodes):
                    continue
                for nb_z in (zi - 1, zi + 1):
                    if nb_z not in groups_map or len(groups_map[nb_z]) <= 1:
                        continue
                    mems_nb = groups_map[nb_z]
                    _, _, cnb_cur, lnb_cur = stats_map[nb_z]
                    boundary_nb = [
                        v for v in sorted(mems_nb)
                        if v in cycle_j_nodes and any(adj_u in mems_z for adj_u in undir_j_adj.get(v, ()))
                    ]
                    cand_subsets: List[Tuple[str, ...]] = [(v,) for v in boundary_nb]
                    for v1 in boundary_nb:
                        for v2 in sorted(undir_j_adj.get(v1, ())):
                            if v2 in mems_nb and v2 != v1 and v2 in cycle_j_nodes and (v1 < v2 or v2 not in boundary_nb):
                                cand_subsets.append((v1, v2))

                    # Multi-hop cycle-closing path transfer strictly inside mems_nb & cycle_j_nodes
                    cycle_nb = mems_nb & cycle_j_nodes
                    b_cap = boundary_nb[:16]
                    seen_subs: Set[Tuple[str, ...]] = set(cand_subsets)
                    for idx_b1, b1 in enumerate(b_cap):
                        if b1 not in cycle_nb:
                            continue
                        targets_b2 = set(b_cap[idx_b1 + 1 :])
                        if not targets_b2:
                            continue
                        q_path: deque[Tuple[str, Tuple[str, ...]]] = deque([(b1, (b1,))])
                        visited_p: Set[str] = {b1}
                        while q_path:
                            cur_p, path_t = q_path.popleft()
                            if len(path_t) >= 8:
                                continue
                            for nxt_p in sorted(undir_j_adj.get(cur_p, ())):
                                if nxt_p not in cycle_nb or nxt_p in visited_p:
                                    continue
                                new_path = path_t + (nxt_p,)
                                if nxt_p in targets_b2 and len(new_path) >= 3:
                                    sub_t = tuple(sorted(new_path))
                                    if sub_t not in seen_subs:
                                        seen_subs.add(sub_t)
                                        cand_subsets.append(sub_t)
                                visited_p.add(nxt_p)
                                if len(new_path) < 8:
                                    q_path.append((nxt_p, new_path))

                    for sub in cand_subsets:
                        sub_set = set(sub)
                        if len(mems_nb - sub_set) == 0:
                            continue
                        new_z = mems_z | sub_set
                        new_nb = mems_nb - sub_set
                        if not (_zone_feasible(new_z) and _zone_feasible(new_nb)):
                            continue
                        _, _, cz_new, lz_new = _compute_zone_graph_stats(new_z, undir_j_adj)
                        _, _, cnb_new, lnb_new = _compute_zone_graph_stats(new_nb, undir_j_adj)
                        gained_loop = lz_new > lz_cur
                        reduced_comp = cz_new < cz_cur and lz_new >= lz_cur
                        if not (gained_loop or reduced_comp):
                            continue
                        if lnb_cur >= 1 and lnb_new < 1:
                            continue
                        if cnb_new > cnb_cur or (lz_new + lnb_new) < (lz_cur + lnb_cur):
                            continue
                        cand = dict(node_zone)
                        for n_mv in sub_set:
                            cand[n_mv] = zi
                        if not _valid_monotone_zoning(cand):
                            continue
                        score_mv = (
                            (lz_new - lz_cur) + (lnb_new - lnb_cur),
                            (cz_cur - cz_new),
                            -float(len(sub_set)),
                        )
                        if best_move is None or score_mv > best_move[0]:
                            best_move = (score_mv, cand)

            if best_move is None:
                break
            node_zone = _remap_contiguous(best_move[1])
            loop_refinement_applied = True

        # Phase 2c-3: Disconnected fragment consolidation (absorb orphaned zone slivers into touching neighbors)
        for _step_frag in range(2 * len(elevs)):
            cur_zids = sorted(set(node_zone.values()))
            if len(cur_zids) <= 1:
                break
            groups_map = {zi: {j for j, zv in node_zone.items() if zv == zi} for zi in cur_zids}
            stats_map = {zi: _compute_zone_graph_stats(mems, undir_j_adj) for zi, mems in groups_map.items()}
            best_frag_move: Optional[Tuple[Tuple[int, int, int], Dict[str, int]]] = None

            for zi in cur_zids:
                _, _, cz_cur, lz_cur = stats_map[zi]
                if cz_cur <= 1:
                    continue
                mems_z = groups_map[zi]
                seen_c: Set[str] = set()
                comps_z: List[Set[str]] = []
                for start_n in sorted(mems_z):
                    if start_n in seen_c:
                        continue
                    comp_s: Set[str] = {start_n}
                    q_c: deque[str] = deque([start_n])
                    seen_c.add(start_n)
                    while q_c:
                        cur_c = q_c.popleft()
                        for nb_c in undir_j_adj.get(cur_c, ()):
                            if nb_c in mems_z and nb_c not in seen_c:
                                seen_c.add(nb_c)
                                comp_s.add(nb_c)
                                q_c.append(nb_c)
                    comps_z.append(comp_s)
                comps_z.sort(key=len)
                # Keep largest connected component; consolidate smaller detached fragments
                for frag in comps_z[:-1]:
                    if len(mems_z - frag) == 0:
                        continue
                    touching_zones = sorted({
                        node_zone[nb_f]
                        for fn in frag
                        for nb_f in undir_j_adj.get(fn, ())
                        if nb_f in node_zone and node_zone[nb_f] != zi
                    })
                    for nb_z in touching_zones:
                        mems_nb = groups_map[nb_z]
                        _, _, cnb_cur, lnb_cur = stats_map[nb_z]
                        new_z = mems_z - frag
                        new_nb = mems_nb | frag
                        if not (_zone_feasible(new_z) and _zone_feasible(new_nb)):
                            continue
                        _, _, cz_new, lz_new = _compute_zone_graph_stats(new_z, undir_j_adj)
                        _, _, cnb_new, lnb_new = _compute_zone_graph_stats(new_nb, undir_j_adj)
                        if (lz_new + lnb_new) < (lz_cur + lnb_cur):
                            continue
                        if (cz_new + cnb_new) >= (cz_cur + cnb_cur):
                            continue
                        cand = dict(node_zone)
                        for fn in frag:
                            cand[fn] = nb_z
                        cand_r = _remap_contiguous(cand)
                        if not _valid_monotone_zoning(cand_r):
                            continue
                        score_f = (
                            (lz_new + lnb_new) - (lz_cur + lnb_cur),
                            (cz_cur + cnb_cur) - (cz_new + cnb_new),
                            -len(frag),
                        )
                        if best_frag_move is None or score_f > best_frag_move[0]:
                            best_frag_move = (score_f, cand_r)

            if best_frag_move is None:
                break
            node_zone = best_frag_move[1]
            loop_refinement_applied = True

        if loop_refinement_applied:
            used_indices = sorted(set(node_zone.values()))
            if zoning_strategy.startswith("graph_aware_minimax_peeling"):
                # Recompute monotone cascading target HGLs for refined zones
                peeled_target_hgls = []
                for zi in used_indices:
                    mems = [j for j, zv in node_zone.items() if zv == zi]
                    z_lo_r = min(elevs[j] for j in mems)
                    z_hi_r = max(elevs[j] for j in mems)
                    z_min_req_r = z_hi_r + p_min + eff_pressure_buffer
                    z_max_all_r = z_lo_r + p_max - eff_pressure_buffer
                    feed_caps_r: List[float] = []
                    for m_id in mems:
                        for nb, _, _ in adj.get(m_id, []):
                            if nb in sources:
                                feed_caps_r.append(src_bounds[nb][1])
                            elif nb in node_zone and node_zone[nb] < zi:
                                feed_caps_r.append(peeled_target_hgls[node_zone[nb]])
                    eff_ceil_r = min([z_max_all_r] + feed_caps_r) if feed_caps_r else z_max_all_r
                    eff_ceil_r = max(eff_ceil_r, z_min_req_r)
                    peeled_target_hgls.append(round(0.5 * (z_min_req_r + eff_ceil_r), 2))
            zoning_strategy = f"{zoning_strategy}+loop_preserving_refinement"

    used_indices = sorted(set(node_zone.values()))

    zones: List[Dict[str, Any]] = []
    zone_audit_rows: List[Dict[str, Any]] = []
    for z_idx in range(len(used_indices)):
        members = sorted([j for j, zi in node_zone.items() if zi == z_idx], key=lambda x: elevs[x], reverse=True)
        z_lo_m = min(elevs[j] for j in members)
        z_hi_m = max(elevs[j] for j in members)
        min_req_hgl = z_hi_m + p_min + eff_pressure_buffer
        max_all_hgl = z_lo_m + p_max - eff_pressure_buffer
        if min_req_hgl > max_all_hgl + 1e-6:
            raise ValueError(
                f"Infeasible elevation span in Zone {z_idx + 1} ({z_lo_m:.2f}-{z_hi_m:.2f} m, "
                f"span={z_hi_m - z_lo_m:.2f} m): min_required_HGL ({min_req_hgl:.2f} m) > "
                f"max_allowed_HGL ({max_all_hgl:.2f} m) for [{p_min}, {p_max}] m."
            )
        if zoning_strategy.startswith("graph_aware_minimax_peeling"):
            target_hgl = peeled_target_hgls[z_idx]
        else:
            # Exact midpoint of feasible HGL window (zero arbitrary magic biases)
            target_hgl = round(0.5 * (min_req_hgl + max_all_hgl), 2)
        zones.append({
            "name": f"Zone {z_idx + 1} ({z_lo_m:.1f}-{z_hi_m:.1f} m)",
            "target_hgl_m": target_hgl,
            "min_required_hgl_m": round(min_req_hgl, 2),
            "max_allowed_hgl_m": round(max_all_hgl, 2),
            "elevation_min_m": round(z_lo_m, 2),
            "elevation_max_m": round(z_hi_m, 2),
            "junctions": members,
        })
        zone_audit_rows.append({
            "zone_index": z_idx + 1,
            "name": zones[-1]["name"],
            "junction_count": len(members),
            "elevation_min_m": round(z_lo_m, 2),
            "elevation_max_m": round(z_hi_m, 2),
            "elevation_span_m": round(z_hi_m - z_lo_m, 2),
            "min_required_hgl_m": round(min_req_hgl, 2),
            "max_allowed_hgl_m": round(max_all_hgl, 2),
            "target_hgl_m": target_hgl,
            "headroom_m": round(max_all_hgl - min_req_hgl, 2),
        })

    prvs: List[Dict[str, Any]] = []
    zone_prv_count: Dict[int, int] = {}

    # 1. Source feed pipe(s): ONLY place a PRV if source H_max actually exceeds downstream zone's max_allowed_hgl
    #    (Guarantees 0 PRVs on flat terrain where static source head is already within [P_min, P_max].)
    for pid, p in starter_model["pipes"].items():
        if str(p.get("status", "Open")).strip().upper() == "CLOSED":
            continue
        if p["node1"] in sources or p["node2"] in sources:
            src_n = p["node1"] if p["node1"] in sources else p["node2"]
            ds = p["node2"] if p["node1"] in sources else p["node1"]
            if ds in sources:
                continue
            _, src_h_max = src_bounds[src_n]
            z_ds = node_zone[ds]
            z_obj = zones[z_ds]
            if src_h_max > z_obj["max_allowed_hgl_m"] + 1e-6:
                setting = round(z_obj["target_hgl_m"] - elevs[ds], 2)
                if setting < 0.0:
                    raise ValueError(
                        f"Computed negative PRV setting ({setting} m) on source feed '{pid}' -> '{ds}'."
                    )
                zone_prv_count[z_ds] = zone_prv_count.get(z_ds, 0) + 1
                suffix = chr(64 + zone_prv_count[z_ds]) if zone_prv_count[z_ds] > 1 else ""
                prvs.append({
                    "id": f"PRV_Z{z_ds + 1}{suffix}",
                    "pipe_id": pid,
                    "upstream_node": src_n,
                    "downstream_node": ds,
                    "dummy_node": f"{pid}_V",
                    "diameter_mm": int(round(float(p["diameter"]))),
                    "setting_m": setting,
                    "zone_index": z_ds,
                })

    # 2. Every inter-zone boundary pipe connecting a higher-HGL zone to a lower-HGL zone
    for pid, p in starter_model["pipes"].items():
        if str(p.get("status", "Open")).strip().upper() == "CLOSED":
            continue
        n1, n2 = p["node1"], p["node2"]
        if n1 in sources or n2 in sources:
            continue
        z1 = node_zone.get(n1)
        z2 = node_zone.get(n2)
        if z1 is None or z2 is None or z1 == z2:
            continue
        if z1 < z2:
            up_n, ds_n, z_ds = n1, n2, z2
        else:
            up_n, ds_n, z_ds = n2, n1, z1
        z_obj = zones[z_ds]
        setting = round(z_obj["target_hgl_m"] - elevs[ds_n], 2)
        if setting < 0.0:
            raise ValueError(
                f"Computed negative PRV setting ({setting} m) on boundary pipe '{pid}' ({up_n}->{ds_n})."
            )
        zone_prv_count[z_ds] = zone_prv_count.get(z_ds, 0) + 1
        suffix = chr(64 + zone_prv_count[z_ds])
        prvs.append({
            "id": f"PRV_Z{z_ds + 1}{suffix}",
            "pipe_id": pid,
            "upstream_node": up_n,
            "downstream_node": ds_n,
            "dummy_node": f"{pid}_V",
            "diameter_mm": int(round(float(p["diameter"]))),
            "setting_m": setting,
            "zone_index": z_ds,
        })

    # Clean single-PRV naming
    counts_per_zone: Dict[int, int] = {}
    for prv in prvs:
        counts_per_zone[prv["zone_index"]] = counts_per_zone.get(prv["zone_index"], 0) + 1
    for prv in prvs:
        if counts_per_zone[prv["zone_index"]] == 1:
            prv["id"] = f"PRV_Z{prv['zone_index'] + 1}"

    loop_audit = audit_zone_connectivity_and_loops(starter_model, zones, prvs)
    for zi, z_obj in enumerate(zones):
        if zi < len(loop_audit["zones"]):
            lrow = loop_audit["zones"][zi]
            z_obj["num_loops"] = lrow["num_loops"]
            z_obj["connected_components"] = lrow["connected_components"]
            z_obj["is_looped"] = lrow["is_looped"]
            z_obj["street_topology_supports_loop"] = lrow["street_topology_supports_loop"]
            z_obj["dead_end_spurs"] = lrow["dead_end_spurs"]
            z_obj["prv_isolated_dead_ends"] = lrow["prv_isolated_dead_ends"]
            if zi < len(zone_audit_rows):
                zone_audit_rows[zi].update({
                    "num_loops": lrow["num_loops"],
                    "connected_components": lrow["connected_components"],
                    "is_looped": lrow["is_looped"],
                    "street_topology_supports_loop": lrow["street_topology_supports_loop"],
                    "dead_end_spur_count": lrow["dead_end_spur_count"],
                    "prv_isolated_dead_ends": lrow["prv_isolated_dead_ends"],
                })

    zoning_audit = {
        "mode": "auto",
        "strategy": zoning_strategy,
        "elevation_min_m": round(z_min, 2),
        "elevation_max_m": round(z_max, 2),
        "total_relief_m": round(total_relief, 2),
        "p_min_m": p_min,
        "p_max_m": p_max,
        "headloss_margin_m": headloss_margin,
        "pressure_buffer_m": pressure_buffer,
        "dem_vertical_uncertainty_m": round(sigma_dem, 3),
        "dem_uncertainty_basis": sigma_basis,
        "usable_elevation_band_m": round(usable_band, 2),
        "zone_count": len(zones),
        "prv_count": len(prvs),
        "source_head_bounds_m": {k: [round(lo, 2), round(hi, 2)] for k, (lo, hi) in src_bounds.items()},
        "downstream_hill_promotions": promoted_nodes,
        "zones": zone_audit_rows,
        "loop_audit": loop_audit,
        "topology_validation": topo_check,
    }
    return zones, prvs, zoning_audit


def build_epanet_scenario_model(
    cfg: Dict[str, Any],
    sizing: Dict[str, Any],
    starter_model: Dict[str, Any],
    scenario: str,
    prv_list: List[Dict[str, Any]],
    pipe_upgrades: Dict[str, float],
) -> Dict[str, Any]:
    """Construct a clean EPANET 2.2 scenario model (Baseline, Remediated_Peak, Remediated_Min, Remediated_EPS)."""
    if scenario not in {"Baseline", "Remediated_Peak", "Remediated_Min", "Remediated_EPS"}:
        raise ValueError(f"Unsupported scenario '{scenario}'.")

    m = copy.deepcopy(starter_model)
    topo = cfg["topology"]
    src = cfg["source_and_storage"]
    pipes_cfg = cfg["pipes"]
    res_id = topo["source_reservoir_id"]

    m["title"] = f"{cfg['project']['title']} — {scenario}"
    m["options"]["UNITS"] = "LPS"
    m["options"]["HEADLOSS"] = pipes_cfg["headloss_formula"]
    m["options"]["TRIALS"] = "100"
    m["options"]["ACCURACY"] = "0.001"
    m["options"]["UNBALANCED"] = "Continue 10"

    if scenario == "Remediated_Min":
        dem_map = sizing["rescaled_min_lps"]
    elif scenario == "Remediated_EPS":
        dem_map = sizing["rescaled_avg_lps"]
    else:
        dem_map = sizing["rescaled_peak_lps"]

    for jname, q_lps in dem_map.items():
        m["junctions"][jname]["demand"] = q_lps
        m["junctions"][jname]["pattern"] = "1" if scenario == "Remediated_EPS" else ""

    if scenario == "Baseline":
        if src.get("eps_convert_reservoir_to_tank", True) and res_id in m["reservoirs"]:
            m["reservoirs"][res_id]["head"] = float(src["tank_h_min_head_m"])
        base_r = float(pipes_cfg["baseline_roughness"])
        for p in m["pipes"].values():
            p["roughness"] = base_r
        return m

    rem_r = float(pipes_cfg["remediated_roughness"])
    for pname, p in m["pipes"].items():
        p["roughness"] = rem_r
        if pname in pipe_upgrades:
            p["diameter"] = float(pipe_upgrades[pname])

    tt_res = sizing.get("two_tank_supply") if isinstance(sizing.get("two_tank_supply"), dict) else None
    use_two_tank = bool(tt_res and tt_res.get("enabled"))
    trans_res = sizing.get("source_to_tank_transmission") if isinstance(sizing.get("source_to_tank_transmission"), dict) else None

    def _wire_source_to_tank_chain() -> None:
        """Convert primary reservoir feed to Tank T1 at tank_xy and wire R1 -> [PUMP_TRANS ->] P_TRANS -> [FCV_TRANS ->] T1."""
        assert trans_res is not None
        r_coords = m["coordinates"].pop(res_id, (0.0, 0.0))
        m["reservoirs"].pop(res_id, None)
        tank_id = str(trans_res.get("tank_id") or topo.get("tank_id") or "T1")
        sp_coords = (float(trans_res["source_xy"][0]), float(trans_res["source_xy"][1]))
        head_coords = (float(trans_res["tank_xy"][0]), float(trans_res["tank_xy"][1]))
        t_elev = float(src["tank_bottom_elev_m"])
        t_hmin = float(src["tank_h_min_m"])
        t_hmax = float(src["tank_h_max_m"])
        if scenario == "Remediated_EPS":
            init_lvl = float(sizing["tank_init_level_m"])
            eff_min_lvl = t_hmin
            eff_max_lvl = t_hmax
        elif scenario == "Remediated_Min":
            init_lvl = min(max(float(src["tank_h_max_head_m"]) - t_elev, t_hmin), t_hmax)
            eff_min_lvl = min(t_hmin, round(init_lvl - 0.05, 3))
            eff_max_lvl = max(t_hmax, round(init_lvl + 0.05, 3))
        else:
            init_lvl = min(max(float(src["tank_h_min_head_m"]) - t_elev, t_hmin), t_hmax)
            eff_min_lvl = min(t_hmin, round(init_lvl - 0.05, 3))
            eff_max_lvl = max(t_hmax, round(init_lvl + 0.05, 3))

        m["tanks"][tank_id] = {
            "elev": t_elev,
            "init_level": round(init_lvl, 3),
            "min_level": eff_min_lvl,
            "max_level": eff_max_lvl,
            "diameter": float(sizing["tank_diam_m"]),
            "min_vol": 0.0,
        }
        m["coordinates"][tank_id] = head_coords
        m["reservoirs"][res_id] = {"head": float(trans_res["source_head_m"]), "pattern": ""}
        m["coordinates"][res_id] = sp_coords

        dist_nodes_xy: Dict[str, Tuple[float, float]] = {
            nid: (float(xy[0]), float(xy[1]))
            for nid, xy in (m.get("coordinates") or {}).items()
            if nid not in {res_id, tank_id}
        }
        dist_links: List[Dict[str, Any]] = []
        verts_map = m.setdefault("vertices", {})
        for pid_d, p_d in m["pipes"].items():
            u_d, v_d = str(p_d.get("node1") or ""), str(p_d.get("node2") or "")
            if u_d in dist_nodes_xy and v_d in dist_nodes_xy and u_d != v_d:
                dist_links.append({
                    "id": pid_d,
                    "from_node": u_d,
                    "to_node": v_d,
                    "vertices": verts_map.get(pid_d) or [],
                })

        for pid_f, p in m["pipes"].items():
            rewired = False
            if p["node1"] == res_id:
                p["node1"] = tank_id
                entry_j = p["node2"]
                rewired = True
            elif p["node2"] == res_id:
                p["node2"] = tank_id
                entry_j = p["node1"]
                rewired = True
            if rewired and entry_j in m["coordinates"]:
                c_start = m["coordinates"][p["node1"]]
                c_end = m["coordinates"][p["node2"]]
                if math.hypot(c_end[0] - c_start[0], c_end[1] - c_start[1]) > 1.0 and dist_nodes_xy and dist_links:
                    feed_poly = route_polyline_along_street_graph(c_start, c_end, dist_nodes_xy, dist_links)
                    if len(feed_poly) > 2:
                        verts_map[pid_f] = [(round(pt[0], 3), round(pt[1], 3)) for pt in feed_poly[1:-1]]
                    else:
                        verts_map.pop(pid_f, None)
                    entry_elev = float(m["junctions"].get(entry_j, {}).get("elev", t_elev))
                    p["length"] = round(max(math.hypot(_polyline_len_2d(feed_poly), entry_elev - t_elev), 10.0), 2)

        t_pipe_id = str(trans_res.get("pipe_id") or "P_TRANS")
        t_len = max(float(trans_res.get("length_m") or 20.0), 10.0)
        t_di = float(trans_res["di_mm"])
        t_rough = float(trans_res["roughness"])
        t_k = float(trans_res.get("minor_loss_k", 1.0))
        q_in = float(sizing["q_in_lps"])
        t_verts = [(float(v[0]), float(v[1])) for v in (trans_res.get("vertices") or [])]
        full_poly = [sp_coords] + t_verts + [head_coords]
        poly_l = max(_polyline_len_2d(full_poly), 1.0)
        vault_elev = t_elev + t_hmin

        if q_in > 0.0:
            v1_id = f"{t_pipe_id}_V1"
            v2_id = f"{t_pipe_id}_V2"
            stub_id = f"{t_pipe_id}_IN"
            fcv_id = "FCV_TRANS"
            f_v0 = min(0.08, max(0.01, 2.0 / poly_l))
            f_v2 = min(0.995, max(f_v0 + 0.05, 1.0 - min(2.0, 0.04 * poly_l) / poly_l))
            f_v1 = min(f_v2 - 0.01, max(f_v0 + 0.02, 1.0 - min(6.0, 0.12 * poly_l) / poly_l))

            if bool(trans_res.get("pump_required", False)):
                sub_polys, split_pts = _split_polyline_at_fractions(full_poly, [f_v0, f_v1, f_v2])
                v0_xy = split_pts[0] if len(split_pts) > 0 else _interpolate_polyline_point(full_poly, f_v0)
                v1_xy = split_pts[1] if len(split_pts) > 1 else _interpolate_polyline_point(full_poly, f_v1)
                v2_xy = split_pts[2] if len(split_pts) > 2 else _interpolate_polyline_point(full_poly, f_v2)
                v0_id = f"{t_pipe_id}_V0"
                m["junctions"][v0_id] = {"elev": float(trans_res["source_elev_m"]), "demand": 0.0, "pattern": ""}
                m["coordinates"][v0_id] = (round(v0_xy[0], 3), round(v0_xy[1], 3))
                pump_up_node = v0_id
                main_poly = sub_polys[1] if len(sub_polys) >= 2 else full_poly
                curve_id = "CURVE_PUMP_TRANS"
                pump_h_set = round(max(float(trans_res["pump_head_m"]) + 3.0, 5.0), 3)
                m.setdefault("curves", {})[curve_id] = [(round(q_in, 4), pump_h_set)]
                m.setdefault("pumps", {})["PUMP_TRANS"] = {
                    "node1": res_id,
                    "node2": v0_id,
                    "params": f"HEAD {curve_id}",
                }
            else:
                sub_polys, split_pts = _split_polyline_at_fractions(full_poly, [f_v1, f_v2])
                v1_xy = split_pts[0] if len(split_pts) > 0 else _interpolate_polyline_point(full_poly, f_v1)
                v2_xy = split_pts[1] if len(split_pts) > 1 else _interpolate_polyline_point(full_poly, f_v2)
                pump_up_node = res_id
                main_poly = sub_polys[0] if sub_polys else full_poly

            m["junctions"][v1_id] = {"elev": vault_elev, "demand": 0.0, "pattern": ""}
            m["coordinates"][v1_id] = (round(v1_xy[0], 3), round(v1_xy[1], 3))
            m["junctions"][v2_id] = {"elev": vault_elev, "demand": 0.0, "pattern": ""}
            m["coordinates"][v2_id] = (round(v2_xy[0], 3), round(v2_xy[1], 3))

            new_pipes = {
                t_pipe_id: {
                    "node1": pump_up_node,
                    "node2": v1_id,
                    "length": round(t_len, 2),
                    "diameter": round(t_di, 2),
                    "roughness": t_rough,
                    "minor_loss": t_k,
                    "status": "Open",
                },
                stub_id: {
                    "node1": v2_id,
                    "node2": tank_id,
                    "length": 2.0,
                    "diameter": round(t_di, 2),
                    "roughness": t_rough,
                    "minor_loss": 0.0,
                    "status": "Open",
                },
            }
            new_pipes.update(m["pipes"])
            m["pipes"] = new_pipes
            if len(main_poly) > 2:
                m.setdefault("vertices", {})[t_pipe_id] = [(round(pt[0], 3), round(pt[1], 3)) for pt in main_poly[1:-1]]
            m.setdefault("valves", {})[fcv_id] = {
                "node1": v1_id,
                "node2": v2_id,
                "diameter": round(t_di, 2),
                "type": "FCV",
                "setting": round(q_in, 4),
                "minor_loss": 0.0,
            }
        else:
            new_pipes = {
                t_pipe_id: {
                    "node1": res_id,
                    "node2": tank_id,
                    "length": round(t_len, 2),
                    "diameter": round(t_di, 2),
                    "roughness": t_rough,
                    "minor_loss": t_k,
                    "status": "Closed",
                }
            }
            new_pipes.update(m["pipes"])
            m["pipes"] = new_pipes
            if t_verts:
                m.setdefault("vertices", {})[t_pipe_id] = [(round(pt[0], 3), round(pt[1], 3)) for pt in t_verts]
        _ = r_coords

    if scenario == "Remediated_EPS":
        if src.get("eps_convert_reservoir_to_tank", True) and res_id in m["reservoirs"]:
            if not use_two_tank and trans_res is not None:
                _wire_source_to_tank_chain()
            else:
                r_coords = m["coordinates"].pop(res_id, (0.0, 0.0))
                m["reservoirs"].pop(res_id)
                tank_id = str(tt_res["head_tank_id"]) if use_two_tank else str(topo.get("tank_id", "T1"))
                head_coords = (float(tt_res["head_x"]), float(tt_res["head_y"])) if use_two_tank else r_coords

                m["tanks"][tank_id] = {
                    "elev": float(src["tank_bottom_elev_m"]),
                    "init_level": float(sizing["tank_init_level_m"]),
                    "min_level": float(src["tank_h_min_m"]),
                    "max_level": float(src["tank_h_max_m"]),
                    "diameter": float(sizing["tank_diam_m"]),
                    "min_vol": 0.0,
                }
                m["coordinates"][tank_id] = head_coords

                for p in m["pipes"].values():
                    if p["node1"] == res_id:
                        p["node1"] = tank_id
                    elif p["node2"] == res_id:
                        p["node2"] = tank_id

                if use_two_tank:
                    assert tt_res is not None
                    spring_id = str(tt_res["spring_tank_id"])
                    add_pipe_id = str(tt_res["adduction_pipe_id"])
                    sp_coords = (float(tt_res["spring_x"]), float(tt_res["spring_y"]))
                    add_len = float(tt_res["adduction_length_m"])
                    add_di = float(tt_res["di_mm"])
                    add_rough = float(tt_res["roughness"])
                    add_k = float(tt_res["minor_loss_k"])
                    q_add = float(sizing["q_in_lps"])
                    add_verts = [
                        (float(v[0]), float(v[1])) for v in (tt_res.get("adduction_vertices") or [])
                    ]

                    if bool(tt_res.get("gravity_adduction_feasible")) and q_add > 0.0:
                        # Physical gravity adduction chain (EPANET 2.2 forbids valves connected directly to a tank,
                        # Error 219, so the FCV valve vault sits on a short 2 m inlet stub upstream of T_HEAD):
                        # T_SPRING [RESERVOIR] -> P_ADDUCTION -> V1 -> FCV -> V2 -> P_ADDUCTION_IN (2 m) -> T_HEAD [TANK]
                        v1_id = f"{add_pipe_id}_V1"
                        v2_id = f"{add_pipe_id}_V2"
                        stub_id = f"{add_pipe_id}_IN"
                        fcv_id = f"FCV_{add_pipe_id}"
                        dx_sh = sp_coords[0] - head_coords[0]
                        dy_sh = sp_coords[1] - head_coords[1]
                        dist_sh = math.hypot(dx_sh, dy_sh) or 1.0
                        v1_xy = (
                            round(head_coords[0] + min(6.0, 0.06 * dist_sh) * dx_sh / dist_sh, 3),
                            round(head_coords[1] + min(6.0, 0.06 * dist_sh) * dy_sh / dist_sh, 3),
                        )
                        v2_xy = (
                            round(head_coords[0] + min(2.0, 0.02 * dist_sh) * dx_sh / dist_sh, 3),
                            round(head_coords[1] + min(2.0, 0.02 * dist_sh) * dy_sh / dist_sh, 3),
                        )
                        m["reservoirs"][spring_id] = {"head": float(tt_res["spring_head_m"]), "pattern": ""}
                        m["coordinates"][spring_id] = sp_coords
                        vault_elev = float(src["tank_bottom_elev_m"]) + float(src["tank_h_min_m"])
                        m["junctions"][v1_id] = {"elev": vault_elev, "demand": 0.0, "pattern": ""}
                        m["coordinates"][v1_id] = v1_xy
                        m["junctions"][v2_id] = {"elev": vault_elev, "demand": 0.0, "pattern": ""}
                        m["coordinates"][v2_id] = v2_xy
                        new_pipes = {
                            add_pipe_id: {
                                "node1": spring_id,
                                "node2": v1_id,
                                "length": round(add_len, 2),
                                "diameter": round(add_di, 2),
                                "roughness": add_rough,
                                "minor_loss": add_k,
                                "status": "Open",
                            },
                            stub_id: {
                                "node1": v2_id,
                                "node2": tank_id,
                                "length": 2.0,
                                "diameter": round(add_di, 2),
                                "roughness": add_rough,
                                "minor_loss": 0.0,
                                "status": "Open",
                            },
                        }
                        new_pipes.update(m["pipes"])
                        m["pipes"] = new_pipes
                        if add_verts:
                            m.setdefault("vertices", {})[add_pipe_id] = add_verts
                        m.setdefault("valves", {})[fcv_id] = {
                            "node1": v1_id,
                            "node2": v2_id,
                            "diameter": round(add_di, 2),
                            "type": "FCV",
                            "setting": round(q_add, 4),
                            "minor_loss": 0.0,
                        }
                    else:
                        # Pumped / metered adduction chain from lower Spring Collection Tank -> P_ADDUCTION -> T_HEAD
                        m["junctions"][spring_id] = {
                            "elev": float(tt_res["spring_elev_m"]),
                            "demand": -q_add,
                            "pattern": "2",
                        }
                        m["coordinates"][spring_id] = sp_coords
                        new_pipes = {
                            add_pipe_id: {
                                "node1": spring_id,
                                "node2": tank_id,
                                "length": round(add_len, 2),
                                "diameter": round(add_di, 2),
                                "roughness": add_rough,
                                "minor_loss": add_k,
                                "status": "Open",
                            }
                        }
                        new_pipes.update(m["pipes"])
                        m["pipes"] = new_pipes
                        if add_verts:
                            m.setdefault("vertices", {})[add_pipe_id] = add_verts
                        m["patterns"]["2"] = [1.0]
                else:
                    inflow_id = topo.get("inflow_node_id", "INFLOW_NODE")
                    m["junctions"][inflow_id] = {
                        "elev": float(src["tank_bottom_elev_m"]) + float(src["tank_h_max_m"]) + 0.3,
                        "demand": -float(sizing["q_in_lps"]),
                        "pattern": "2",
                    }
                    m["coordinates"][inflow_id] = (r_coords[0] - 30.0, r_coords[1])

                    p1_dn = float(m["pipes"][topo["primary_feed_pipe_id"]]["diameter"])
                    new_pipes = {
                        "P_IN": {
                            "node1": inflow_id,
                            "node2": tank_id,
                            "length": 20.0,
                            "diameter": max(200.0, p1_dn),
                            "roughness": rem_r,
                            "minor_loss": 0.0,
                            "status": "Open",
                        }
                    }
                    new_pipes.update(m["pipes"])
                    m["pipes"] = new_pipes
                    m["patterns"]["2"] = [1.0]
        m["patterns"]["1"] = sizing["pattern_24h_normalized"]
        m["times"] = {"DURATION": "24:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"}
    else:
        if src.get("eps_convert_reservoir_to_tank", True) and res_id in m["reservoirs"]:
            head_m = float(src["tank_h_max_head_m"]) if scenario == "Remediated_Min" else float(src["tank_h_min_head_m"])
            if not use_two_tank and trans_res is not None and "tank_bottom_elev_m" in src and "tank_h_max_m" in src:
                t_elev = float(src["tank_bottom_elev_m"])
                t_hmax = float(src["tank_h_max_m"])
                steady_tank_ok = (t_elev <= float(src["tank_h_min_head_m"]) + 0.1) and (
                    float(src["tank_h_max_head_m"]) <= t_elev + t_hmax + 0.5
                )
                if steady_tank_ok:
                    _wire_source_to_tank_chain()
                else:
                    m["reservoirs"][res_id]["head"] = head_m
            else:
                m["reservoirs"][res_id]["head"] = head_m

    # Install series PRVs using dedicated zero-demand dummy nodes (_V),
    # isolating shared downstream junctions with a short stub pipe to prevent EPANET Error 220.
    used_valve_nodes: Set[str] = set()
    for v in (m.get("valves") or {}).values():
        used_valve_nodes.add(str(v["node1"]))
        used_valve_nodes.add(str(v["node2"]))

    for prv in prv_list:
        setting_val = float(prv["setting_m"])
        if not math.isfinite(setting_val) or setting_val < 0.0:
            raise ValueError(f"Invalid EPANET PRV setting for '{prv['id']}': {setting_val} m (must be finite and >= 0).")

        pipe_id = prv["pipe_id"]
        dummy = prv["dummy_node"]
        ds_name = prv["downstream_node"]
        ds_elev = m["junctions"][ds_name]["elev"]
        ds_coords = m["coordinates"].get(ds_name, (0.0, 0.0))

        p = m["pipes"][pipe_id]
        n1_orig, n2_orig = str(p["node1"]), str(p["node2"])
        if n2_orig == ds_name:
            up_name = n1_orig
            ds_is_node2 = True
        elif n1_orig == ds_name:
            up_name = n2_orig
            ds_is_node2 = False
        else:
            raise ValueError(
                f"PRV '{prv['id']}' specifies downstream node '{ds_name}' which is not an endpoint of pipe '{pipe_id}'."
            )

        up_coords = m["coordinates"].get(up_name, ds_coords)
        raw_verts = (m.get("vertices") or {}).get(pipe_id) or []
        c_a = up_coords
        c_b = ds_coords
        ordered_verts = orient_pipe_vertices(c_a, c_b, raw_verts)
        full_poly = [c_a] + ordered_verts + [c_b]
        poly_len = _polyline_len_2d(full_poly)

        m["junctions"][dummy] = {"elev": ds_elev, "demand": 0.0, "pattern": ""}
        if poly_len > 0.5:
            d_off = min(4.0, 0.15 * poly_len)
            frac_dummy = min(max(1.0 - d_off / poly_len, 0.05), 0.98)
            sub_polys, split_pts = _split_polyline_at_fractions(full_poly, [frac_dummy])
            dummy_xy = split_pts[0] if split_pts else _interpolate_polyline_point(full_poly, frac_dummy)
            sub_up = sub_polys[0] if sub_polys else [c_a, dummy_xy]
            sub_dn = sub_polys[1] if len(sub_polys) >= 2 else [dummy_xy, c_b]
            m["coordinates"][dummy] = (round(dummy_xy[0], 3), round(dummy_xy[1], 3))
            if ds_is_node2:
                p["node2"] = dummy
                up_verts = sub_up[1:-1]
            else:
                p["node1"] = dummy
                up_verts = list(reversed(sub_up[1:-1]))
            if up_verts:
                m.setdefault("vertices", {})[pipe_id] = [(round(pt[0], 3), round(pt[1], 3)) for pt in up_verts]
            elif pipe_id in (m.get("vertices") or {}):
                m["vertices"].pop(pipe_id, None)
        else:
            m["coordinates"][dummy] = (round(ds_coords[0], 3), round(ds_coords[1], 3))
            sub_dn = [m["coordinates"][dummy], c_b]
            if ds_is_node2:
                p["node2"] = dummy
            else:
                p["node1"] = dummy

        v_diam = float(pipe_upgrades.get(pipe_id, prv["diameter_mm"]))
        valve_ds_node = ds_name
        if ds_name in used_valve_nodes:
            valve_ds_node = f"{pipe_id}_DS_V"
            stub_pipe_id = f"{pipe_id}_V_STUB"
            orig_len = float(p.get("length", 10.0))
            stub_len = min(1.0, max(0.25, orig_len * 0.05))
            if orig_len > stub_len + 0.5:
                p["length"] = round(orig_len - stub_len, 3)
            m["junctions"][valve_ds_node] = {"elev": ds_elev, "demand": 0.0, "pattern": ""}
            ds_v_xy = _interpolate_polyline_point(sub_dn, 0.5) if len(sub_dn) >= 2 else ds_coords
            m["coordinates"][valve_ds_node] = (round(ds_v_xy[0], 3), round(ds_v_xy[1], 3))
            m["pipes"][stub_pipe_id] = {
                "node1": valve_ds_node,
                "node2": ds_name,
                "length": round(stub_len, 3),
                "diameter": v_diam,
                "roughness": float(p.get("roughness", 120.0)),
                "minor_loss": 0.0,
                "status": "Open",
            }

        m["valves"][prv["id"]] = {
            "node1": dummy,
            "node2": valve_ds_node,
            "diameter": v_diam,
            "type": "PRV",
            "setting": setting_val,
            "minor_loss": 0.0,
        }
        used_valve_nodes.add(dummy)
        used_valve_nodes.add(valve_ds_node)

    return m
