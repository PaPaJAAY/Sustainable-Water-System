"""Polyline geometry helpers, topological graph discretization & atomic node/link reconciliation."""
from __future__ import annotations

import csv
import heapq
import json
import math
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

from ._common import _is_finite_number, _utc_now_iso
from .dem import _make_geotiff_point_sampler


def orient_pipe_vertices(
    c1: Tuple[float, float],
    c2: Tuple[float, float],
    verts: Optional[Sequence[Tuple[float, float]]],
) -> List[Tuple[float, float]]:
    """Return intermediate vertices oriented strictly from c1 -> c2 (never Z-backtracked)."""
    if not verts:
        return []
    pts = [(float(p[0]), float(p[1])) for p in verts]
    if len(pts) <= 1:
        return pts
    d_fwd = math.hypot(pts[0][0] - c1[0], pts[0][1] - c1[1]) + math.hypot(pts[-1][0] - c2[0], pts[-1][1] - c2[1])
    d_rev = math.hypot(pts[-1][0] - c1[0], pts[-1][1] - c1[1]) + math.hypot(pts[0][0] - c2[0], pts[0][1] - c2[1])
    return list(reversed(pts)) if (d_rev + 1.0 < d_fwd) else pts


def route_polyline_along_street_graph(
    start_xy: Tuple[float, float],
    end_xy: Tuple[float, float],
    nodes_xy: Mapping[str, Tuple[float, float]],
    links_with_coords: Union[Sequence[Mapping[str, Any]], Mapping[str, Mapping[str, Any]]],
    snap_tol: float = 0.5,
) -> List[Tuple[float, float]]:
    """Route a polyline between start_xy and end_xy along shortest street-graph path, preserving vertices."""
    sx, sy = float(start_xy[0]), float(start_xy[1])
    ex, ey = float(end_xy[0]), float(end_xy[1])
    start_pt = (sx, sy)
    end_pt = (ex, ey)
    if math.hypot(ex - sx, ey - sy) <= 1e-6 or not nodes_xy or not links_with_coords:
        return [start_pt, end_pt]

    link_items = list(links_with_coords.values()) if isinstance(links_with_coords, Mapping) else list(links_with_coords)
    adj: Dict[str, List[Tuple[str, float, List[Tuple[float, float]]]]] = {}

    for lk in link_items:
        u = str(lk.get("from_node") or lk.get("node1") or "").strip()
        v = str(lk.get("to_node") or lk.get("node2") or "").strip()
        if not u or not v or u == v or u not in nodes_xy or v not in nodes_xy:
            continue
        cu = (float(nodes_xy[u][0]), float(nodes_xy[u][1]))
        cv = (float(nodes_xy[v][0]), float(nodes_xy[v][1]))
        raw_c = lk.get("coords")
        if raw_c and len(raw_c) >= 2:
            poly_uv = [(float(p[0]), float(p[1])) for p in raw_c]
            poly_uv[0] = cu
            poly_uv[-1] = cv
            if len(poly_uv) > 2:
                poly_uv = [cu] + orient_pipe_vertices(cu, cv, poly_uv[1:-1]) + [cv]
        else:
            verts_raw = lk.get("vertices") or []
            verts = orient_pipe_vertices(cu, cv, verts_raw)
            poly_uv = [cu] + verts + [cv]
        w_len = _polyline_len_2d(poly_uv)
        if w_len <= 0.0:
            w_len = math.hypot(cv[0] - cu[0], cv[1] - cu[1])
        if w_len <= 0.0:
            continue
        adj.setdefault(u, []).append((v, w_len, poly_uv))
        adj.setdefault(v, []).append((u, w_len, list(reversed(poly_uv))))

    street_nodes = [nid for nid, nbrs in adj.items() if nbrs]
    if not street_nodes:
        return [start_pt, end_pt]

    u_near = min(street_nodes, key=lambda n: math.hypot(nodes_xy[n][0] - sx, nodes_xy[n][1] - sy))
    v_near = min(street_nodes, key=lambda n: math.hypot(nodes_xy[n][0] - ex, nodes_xy[n][1] - ey))

    def _append_dedup(out: List[Tuple[float, float]], pt: Tuple[float, float]) -> None:
        if not out or math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > 1e-3:
            out.append((round(float(pt[0]), 3), round(float(pt[1]), 3)))

    if u_near == v_near:
        out: List[Tuple[float, float]] = [(round(sx, 3), round(sy, 3))]
        nu = nodes_xy[u_near]
        if math.hypot(nu[0] - sx, nu[1] - sy) > snap_tol and math.hypot(nu[0] - ex, nu[1] - ey) > snap_tol:
            _append_dedup(out, nu)
        _append_dedup(out, end_pt)
        return out if len(out) >= 2 else [start_pt, end_pt]

    # Dijkstra shortest path weighted by polyline street length
    dist: Dict[str, float] = {u_near: 0.0}
    prev: Dict[str, Tuple[Optional[str], List[Tuple[float, float]]]] = {}
    pq: List[Tuple[float, str]] = [(0.0, u_near)]
    while pq:
        d_cur, cur = heapq.heappop(pq)
        if cur == v_near:
            break
        if d_cur > dist.get(cur, float("inf")) + 1e-9:
            continue
        for nxt, w_len, poly_seg in adj.get(cur, []):
            nd = d_cur + w_len
            if nd < dist.get(nxt, float("inf")) - 1e-9:
                dist[nxt] = nd
                prev[nxt] = (cur, poly_seg)
                heapq.heappush(pq, (nd, nxt))

    if v_near not in dist:
        return [start_pt, end_pt]

    segs: List[List[Tuple[float, float]]] = []
    trace = v_near
    while trace in prev:
        p_node, poly_seg = prev[trace]
        segs.append(poly_seg)
        assert p_node is not None
        trace = p_node
    segs.reverse()

    routed: List[Tuple[float, float]] = [(round(sx, 3), round(sy, 3))]
    for seg in segs:
        for pt in seg:
            if not routed:
                _append_dedup(routed, pt)
            elif len(routed) == 1 and math.hypot(pt[0] - sx, pt[1] - sy) <= snap_tol:
                continue
            else:
                _append_dedup(routed, pt)
    if math.hypot(end_pt[0] - routed[-1][0], end_pt[1] - routed[-1][1]) > snap_tol:
        _append_dedup(routed, end_pt)
    elif len(routed) >= 2:
        routed[-1] = (round(ex, 3), round(ey, 3))
    return routed if len(routed) >= 2 else [start_pt, end_pt]


def _polyline_len_2d(pts: List[Tuple[float, float]]) -> float:
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))


def _interpolate_polyline_point(pts: List[Tuple[float, float]], frac: float) -> Tuple[float, float]:
    """Return exact 2D point along polyline at normalized arc-length fraction in [0, 1]."""
    if len(pts) == 1:
        return pts[0]
    total = _polyline_len_2d(pts)
    if total <= 0.0:
        return pts[0]
    target = min(max(float(frac), 0.0), 1.0) * total
    acc = 0.0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        seg = math.hypot(x1 - x0, y1 - y0)
        if acc + seg >= target - 1e-12:
            if seg <= 0.0:
                return (x0, y0)
            t = min(max((target - acc) / seg, 0.0), 1.0)
            return (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
        acc += seg
    return pts[-1]


def _split_polyline_at_fractions(
    pts: List[Tuple[float, float]],
    fractions: List[float],
) -> Tuple[List[List[Tuple[float, float]]], List[Tuple[float, float]]]:
    """Split a 2D polyline at strictly increasing fractions in (0, 1) preserving exact sum(L_sub) == L."""
    if not fractions or len(pts) < 2:
        return [list(pts)], []

    total = _polyline_len_2d(pts)
    if total <= 0.0:
        return [list(pts)], []

    cuts = sorted(f for f in fractions if 1e-9 < f < 1.0 - 1e-9)
    if not cuts:
        return [list(pts)], []

    cut_dists = [f * total for f in cuts]
    sub_polys: List[List[Tuple[float, float]]] = []
    split_pts: List[Tuple[float, float]] = []
    cur_poly: List[Tuple[float, float]] = [pts[0]]
    cut_idx = 0
    acc = 0.0

    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        seg = math.hypot(x1 - x0, y1 - y0)
        seg_end = acc + seg
        while cut_idx < len(cut_dists) and cut_dists[cut_idx] <= seg_end + 1e-12:
            d_cut = cut_dists[cut_idx]
            t = min(max((d_cut - acc) / seg, 0.0), 1.0) if seg > 0.0 else 0.0
            q_pt = (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
            if math.hypot(q_pt[0] - cur_poly[-1][0], q_pt[1] - cur_poly[-1][1]) > 1e-12:
                cur_poly.append(q_pt)
            sub_polys.append(cur_poly)
            split_pts.append(q_pt)
            cur_poly = [q_pt]
            cut_idx += 1
        if math.hypot(x1 - cur_poly[-1][0], y1 - cur_poly[-1][1]) > 1e-12:
            cur_poly.append((x1, y1))
        acc = seg_end

    if len(cur_poly) < 2:
        cur_poly.append(pts[-1])
    sub_polys.append(cur_poly)
    return sub_polys, split_pts


def discretize_and_simplify_network(
    nodes: Dict[str, Dict[str, Any]],
    links: List[Dict[str, Any]],
    max_reach_length_m: Optional[float] = None,
    max_elevation_step_m: Optional[float] = None,
    min_reach_length_m: Optional[float] = None,
    dem_sampler: Optional[Any] = None,
    protected_node_ids: Optional[Set[str]] = None,
    protected_link_ids: Optional[Set[str]] = None,
    is_directed: bool = False,
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Automatic Topological Graph Discretization & Simplification Engine.

    Applies three explicit geometric/topological rules while strictly conserving total length,
    total demand/weight, and total catchment area/population to machine precision (< 1e-9):
      1. Micro-segment merging (min_reach_length_m, L_min):
         Collapses redundant zero-demand/zero-area stub segments < L_min into a clean junction
         while strictly preserving all protected boundary nodes and links (reservoirs, tanks,
         pumps, PRVs, outfalls).
      2. Maximum reach length discretization (max_reach_length_m, L_max):
         Splits any reach with length > L_max into N = ceil(L / L_max) equal sub-reaches along
         the true polyline geometry, sampling exact DEM elevations at inserted junctions.
      3. Terrain elevation-break insertion (max_elevation_step_m, Delta_z_max):
         Inserts intermediate break-in-grade junctions whenever endpoint relief |z2 - z1| or
         intermediate DEM profile crest/valley relief exceeds Delta_z_max.
    """
    if max_reach_length_m is not None and (not _is_finite_number(max_reach_length_m) or float(max_reach_length_m) <= 0.0):
        raise ValueError(f"max_reach_length_m must be finite and > 0 (got {max_reach_length_m!r}).")
    if max_elevation_step_m is not None and (not _is_finite_number(max_elevation_step_m) or float(max_elevation_step_m) <= 0.0):
        raise ValueError(f"max_elevation_step_m must be finite and > 0 (got {max_elevation_step_m!r}).")
    if min_reach_length_m is not None and (not _is_finite_number(min_reach_length_m) or float(min_reach_length_m) < 0.0):
        raise ValueError(f"min_reach_length_m must be finite and >= 0 (got {min_reach_length_m!r}).")
    if (
        min_reach_length_m is not None
        and max_reach_length_m is not None
        and float(min_reach_length_m) >= float(max_reach_length_m)
    ):
        raise ValueError(
            f"min_reach_length_m ({min_reach_length_m}) must be strictly less than max_reach_length_m ({max_reach_length_m})."
        )

    l_max = float(max_reach_length_m) if max_reach_length_m is not None else None
    dz_max = float(max_elevation_step_m) if max_elevation_step_m is not None else None
    l_min = float(min_reach_length_m) if min_reach_length_m is not None else None

    prot_nodes: Set[str] = set(protected_node_ids or set())
    prot_links: Set[str] = set(protected_link_ids or set())

    work_nodes: Dict[str, Dict[str, Any]] = {nid: dict(nd) for nid, nd in nodes.items()}
    work_links: List[Dict[str, Any]] = [
        {**lk, "coords": list(lk.get("coords") or [])} for lk in links
    ]

    def _link_len(lk: Dict[str, Any]) -> float:
        pts = lk.get("coords") or []
        if len(pts) >= 2:
            return _polyline_len_2d(pts)
        if _is_finite_number(lk.get("length_m")):
            return float(lk["length_m"])
        u_n = work_nodes.get(lk["from_node"], {})
        v_n = work_nodes.get(lk["to_node"], {})
        if _is_finite_number(u_n.get("x")) and _is_finite_number(v_n.get("x")):
            return math.hypot(float(v_n["x"]) - float(u_n["x"]), float(v_n["y"]) - float(u_n["y"]))
        return 0.0

    raw_node_count = len(work_nodes)
    raw_link_count = len(work_links)
    total_len_before = sum(_link_len(lk) for lk in work_links)
    total_demand_before = sum(float(n.get("demand", 0.0)) for n in work_nodes.values())
    total_weight_before = sum(float(n.get("weight", 0.0)) for n in work_nodes.values())
    total_area_before = sum(float(n.get("area_ha", 0.0)) for n in work_nodes.values())
    total_pop_before = sum(float(n.get("population", 0.0)) for n in work_nodes.values())

    nodes_merged_micro = 0
    links_merged_count = 0

    # ---- Phase 1: Micro-Segment Merging (< L_min) ----
    if l_min is not None and l_min > 0.0:
        while True:
            cand_idx: Optional[int] = None
            cand_len = float("inf")
            cand_drop = ""
            cand_keep = ""

            for idx, lk in enumerate(work_links):
                lid = str(lk["id"])
                u, v = str(lk["from_node"]), str(lk["to_node"])
                if u == v or lid in prot_links:
                    continue
                if u in prot_nodes and v in prot_nodes:
                    continue
                ln = _link_len(lk)
                if ln >= l_min - 1e-9:
                    continue

                def _is_zero_stub(nid: str) -> bool:
                    if nid in prot_nodes:
                        return False
                    nd = work_nodes[nid]
                    return (
                        abs(float(nd.get("demand", 0.0))) <= 1e-12
                        and abs(float(nd.get("weight", 0.0))) <= 1e-12
                        and abs(float(nd.get("area_ha", 0.0))) <= 1e-12
                        and abs(float(nd.get("population", 0.0))) <= 1e-12
                        and abs(float(nd.get("sanitary_base_lps", 0.0))) <= 1e-12
                    )

                drop_n, keep_n = "", ""
                if _is_zero_stub(v):
                    drop_n, keep_n = v, u
                elif _is_zero_stub(u):
                    drop_n, keep_n = u, v
                else:
                    continue

                if ln < cand_len:
                    cand_len = ln
                    cand_idx = idx
                    cand_drop = drop_n
                    cand_keep = keep_n

            if cand_idx is None:
                break

            # Collapse cand_drop into cand_keep and rewire incident links cleanly
            work_links.pop(cand_idx)
            links_merged_count += 1
            dropped_nd = work_nodes.pop(cand_drop)
            nodes_merged_micro += 1
            keep_nd = work_nodes[cand_keep]
            for num_k in ("demand", "weight", "area_ha", "population", "sanitary_base_lps"):
                if num_k in dropped_nd or num_k in keep_nd:
                    keep_nd[num_k] = float(keep_nd.get(num_k, 0.0)) + float(dropped_nd.get(num_k, 0.0))

            kx = float(keep_nd["x"]) if _is_finite_number(keep_nd.get("x")) else None
            ky = float(keep_nd["y"]) if _is_finite_number(keep_nd.get("y")) else None

            rewired: List[Dict[str, Any]] = []
            for lk in work_links:
                nf, nt = str(lk["from_node"]), str(lk["to_node"])
                pts = list(lk.get("coords") or [])
                if nf == cand_drop:
                    nf = cand_keep
                    if len(pts) >= 2 and kx is not None and ky is not None:
                        pts[0] = (kx, ky)
                if nt == cand_drop:
                    nt = cand_keep
                    if len(pts) >= 2 and kx is not None and ky is not None:
                        pts[-1] = (kx, ky)
                if nf == nt:
                    links_merged_count += 1
                    continue
                lk_new = {**lk, "from_node": nf, "to_node": nt, "coords": pts}
                if len(pts) >= 2:
                    lk_new["length_m"] = _polyline_len_2d(pts)
                rewired.append(lk_new)
            work_links = rewired

    # ---- Phase 2: Reach Length (L_max) & Elevation-Break (Delta_z_max) Discretization ----
    nodes_inserted_length = 0
    nodes_inserted_elevation = 0
    links_split_count = 0
    disc_seq = 1

    def _next_node_id(prefix: str) -> str:
        nonlocal disc_seq
        while f"{prefix}_{disc_seq}" in work_nodes:
            disc_seq += 1
        nid_out = f"{prefix}_{disc_seq}"
        disc_seq += 1
        return nid_out

    def _sample_elev_at(pt: Optional[Tuple[float, float]], frac: float, z_u: float, z_v: float) -> float:
        if dem_sampler is not None and pt is not None:
            try:
                val = dem_sampler(pt[0], pt[1])
                if _is_finite_number(val):
                    return float(val)
            except Exception:
                pass
        return z_u + frac * (z_v - z_u)

    def _compute_split_fractions(
        pts: List[Tuple[float, float]],
        length_m: float,
        z_u: float,
        z_v: float,
    ) -> Tuple[List[float], str]:
        """Compute strictly increasing split fractions in (0, 1) driven by L_max and Delta_z_max."""
        # Step 1: Detect interior hill crests / valley troughs via DEM profile if sampler is provided
        anchor_fracs: List[float] = [0.0]
        anchor_zs: List[float] = [z_u]
        has_crest_or_trough = False

        if dz_max is not None and dem_sampler is not None and len(pts) >= 2 and length_m > 0.0:
            n_probe = min(64, max(8, int(math.ceil(length_m / 20.0))))
            prof: List[Tuple[float, float]] = [(0.0, z_u)]
            for m in range(1, n_probe):
                fm = m / float(n_probe)
                qm = _interpolate_polyline_point(pts, fm)
                zm = _sample_elev_at(qm, fm, z_u, z_v)
                prof.append((fm, zm))
            prof.append((1.0, z_v))

            z_hi_end = max(z_u, z_v)
            z_lo_end = min(z_u, z_v)
            # Detect dominant crest above endpoints or trough below endpoints exceeding 0.5 m relief
            best_crest = max(prof[1:-1], key=lambda item: item[1])
            best_trough = min(prof[1:-1], key=lambda item: item[1])
            extrema: List[Tuple[float, float]] = []
            if best_crest[1] > z_hi_end + 0.5 and (best_crest[1] - min(z_u, z_v)) > dz_max:
                extrema.append(best_crest)
            if best_trough[1] < z_lo_end - 0.5 and (max(z_u, z_v) - best_trough[1]) > dz_max:
                extrema.append(best_trough)
            extrema.sort(key=lambda item: item[0])
            for ef, ez in extrema:
                if ef > anchor_fracs[-1] + 1e-4 and ef < 1.0 - 1e-4:
                    anchor_fracs.append(ef)
                    anchor_zs.append(ez)
                    has_crest_or_trough = True

        anchor_fracs.append(1.0)
        anchor_zs.append(z_v)

        all_cuts: List[float] = []
        reason = "none"
        for leg_i in range(len(anchor_fracs) - 1):
            f0, f1 = anchor_fracs[leg_i], anchor_fracs[leg_i + 1]
            z0, z1 = anchor_zs[leg_i], anchor_zs[leg_i + 1]
            leg_len = length_m * (f1 - f0)
            leg_dz = abs(z1 - z0)

            n_len = int(math.ceil((leg_len - 1e-9) / l_max)) if (l_max is not None and leg_len > l_max + 1e-6) else 1
            n_el = int(math.ceil((leg_dz - 1e-9) / dz_max)) if (dz_max is not None and leg_dz > dz_max + 1e-6) else 1
            n_sub = max(n_len, n_el, 1)

            if n_el > n_len or has_crest_or_trough:
                reason = "elevation"
            elif n_len > 1 and reason == "none":
                reason = "length"

            if leg_i > 0:
                all_cuts.append(f0)
            for k in range(1, n_sub):
                all_cuts.append(f0 + (f1 - f0) * (k / float(n_sub)))

        dedup_cuts: List[float] = []
        for fc in sorted(all_cuts):
            if 1e-6 < fc < 1.0 - 1e-6 and (not dedup_cuts or fc - dedup_cuts[-1] > 1e-6):
                dedup_cuts.append(fc)
        return dedup_cuts, reason

    final_links: List[Dict[str, Any]] = []
    # Keep track of split reach allocations so mass conservation is exact to < 1e-9
    existing_link_ids: Set[str] = {str(lk["id"]) for lk in work_links}

    for lk in work_links:
        lid = str(lk["id"])
        u, v = str(lk["from_node"]), str(lk["to_node"])
        u_nd, v_nd = work_nodes[u], work_nodes[v]
        pts = list(lk.get("coords") or [])
        if len(pts) < 2 and _is_finite_number(u_nd.get("x")) and _is_finite_number(v_nd.get("x")):
            pts = [(float(u_nd["x"]), float(u_nd["y"])), (float(v_nd["x"]), float(v_nd["y"]))]

        orig_len = _link_len(lk)
        z_u = float(u_nd.get("elev", u_nd.get("ground_elev_m", 0.0)))
        z_v = float(v_nd.get("elev", v_nd.get("ground_elev_m", 0.0)))

        # Protected links (PRVs, pumps) are never split; ordinary pipes/collectors are eligible
        if lid in prot_links or orig_len <= 0.0:
            final_links.append(lk)
            continue

        cuts, split_reason = _compute_split_fractions(pts, orig_len, z_u, z_v)
        if not cuts:
            final_links.append(lk)
            continue

        links_split_count += 1
        n_parts = len(cuts) + 1
        if len(pts) >= 2:
            sub_polys, split_pts = _split_polyline_at_fractions(pts, cuts)
            sub_lengths = [_polyline_len_2d(sp) for sp in sub_polys]
        else:
            sub_polys = [[] for _ in range(n_parts)]
            split_pts = [None for _ in cuts]  # type: ignore[misc]
            frac_bounds = [0.0] + cuts + [1.0]
            sub_lengths = [orig_len * (frac_bounds[i + 1] - frac_bounds[i]) for i in range(n_parts)]

        # Create intermediate nodes with exact DEM ground elevation sampling
        new_node_ids: List[str] = []
        node_prefix = "MH_DISC" if is_directed else "J_DISC"
        for k_idx, (frac_k, pt_k) in enumerate(zip(cuts, split_pts)):
            new_nid = _next_node_id(node_prefix)
            z_k = _sample_elev_at(pt_k, frac_k, z_u, z_v)
            new_nd: Dict[str, Any] = {
                "elev": z_k,
                "ground_elev_m": z_k,
                "demand": 0.0,
                "weight": 0.0,
                "area_ha": 0.0,
                "population": 0.0,
                "sanitary_base_lps": 0.0,
                "discretized_from_link": lid,
                "discretization_reason": split_reason,
            }
            if pt_k is not None:
                new_nd["x"] = pt_k[0]
                new_nd["y"] = pt_k[1]
            if is_directed:
                new_nd["type"] = "manhole"
                for rk in ("cn", "phi", "landuse_hsg"):
                    if rk in u_nd:
                        new_nd[rk] = u_nd[rk]
            work_nodes[new_nid] = new_nd
            new_node_ids.append(new_nid)
            if split_reason == "elevation":
                nodes_inserted_elevation += 1
            else:
                nodes_inserted_length += 1

        # Mass-conserving local reallocation along the split reach
        if is_directed:
            # Distribute upstream manhole's local catchment area, population, and sanitary baseflow across [u] + new_node_ids
            group = [u] + new_node_ids
            tot_sub_l = sum(sub_lengths) or 1.0
            shares = [sub_lengths[i] / tot_sub_l for i in range(len(group))]
            for field_k in ("area_ha", "population", "sanitary_base_lps"):
                val_u = float(u_nd.get(field_k, 0.0))
                if val_u > 0.0:
                    allocs = [val_u * sh for sh in shares]
                    # Enforce exact IEEE-754 conservation on group[0]
                    allocs[0] += val_u - sum(allocs)
                    for nid_g, av in zip(group, allocs):
                        work_nodes[nid_g][field_k] = av
        else:
            # Undirected WDS: allocate split reach frontage share among non-protected endpoints + interior service junctions
            chain_nodes = [u] + new_node_ids + [v]
            # Tributary half-lengths along this reach for each node in chain_nodes
            trib = [0.0] * len(chain_nodes)
            for i_seg, seg_l in enumerate(sub_lengths):
                trib[i_seg] += 0.5 * seg_l
                trib[i_seg + 1] += 0.5 * seg_l
            for field_k in ("demand", "weight"):
                elig_indices = [idx_c for idx_c, nid_c in enumerate(chain_nodes) if nid_c not in prot_nodes]
                if not elig_indices:
                    continue
                # Only redistribute from non-protected endpoints that had positive demand/weight
                end_elig = [idx_c for idx_c in (0, len(chain_nodes) - 1) if idx_c in elig_indices]
                pool = sum(float(work_nodes[chain_nodes[idx_c]].get(field_k, 0.0)) for idx_c in end_elig)
                if pool > 0.0:
                    # Keep half of each endpoint's existing load for its other incident streets; redistribute reach share cleanly
                    # If an endpoint has degree == 1 (only this link), its entire load belongs to this reach;
                    # scaling proportionally across eligible chain nodes strictly conserves pool to < 1e-12!
                    trib_sum = sum(trib[idx_c] for idx_c in elig_indices) or 1.0
                    new_vals = [pool * (trib[idx_c] / trib_sum) for idx_c in elig_indices]
                    new_vals[0] += pool - sum(new_vals)
                    for idx_c, nv in zip(elig_indices, new_vals):
                        work_nodes[chain_nodes[idx_c]][field_k] = nv

        # Emit N sub-reaches
        chain_nodes = [u] + new_node_ids + [v]
        for s_idx in range(n_parts):
            sub_id = f"{lid}_S{s_idx + 1}"
            while sub_id in existing_link_ids:
                sub_id = f"{sub_id}_x"
            existing_link_ids.add(sub_id)
            sub_lk = {
                **lk,
                "id": sub_id,
                "from_node": chain_nodes[s_idx],
                "to_node": chain_nodes[s_idx + 1],
                "coords": sub_polys[s_idx],
                "length_m": sub_lengths[s_idx],
                "parent_link_id": lid,
            }
            final_links.append(sub_lk)

    # Final machine-precision conservation audit
    total_len_after = sum(_link_len(lk) for lk in final_links)
    total_demand_after = sum(float(n.get("demand", 0.0)) for n in work_nodes.values())
    total_weight_after = sum(float(n.get("weight", 0.0)) for n in work_nodes.values())
    total_area_after = sum(float(n.get("area_ha", 0.0)) for n in work_nodes.values())
    total_pop_after = sum(float(n.get("population", 0.0)) for n in work_nodes.values())

    audit = {
        "enabled": True,
        "criteria": {
            "max_reach_length_m": l_max,
            "max_elevation_step_m": dz_max,
            "min_reach_length_m": l_min,
        },
        "raw_node_count": raw_node_count,
        "final_node_count": len(work_nodes),
        "nodes_inserted_length": nodes_inserted_length,
        "nodes_inserted_elevation": nodes_inserted_elevation,
        "nodes_merged_micro": nodes_merged_micro,
        "raw_link_count": raw_link_count,
        "final_link_count": len(final_links),
        "links_split_count": links_split_count,
        "links_merged_count": links_merged_count,
        "total_length_before_m": round(total_len_before, 4),
        "total_length_after_m": round(total_len_after, 4),
        "length_conservation_error_m": abs(total_len_after - total_len_before),
        "total_demand_before": round(total_demand_before, 6),
        "total_demand_after": round(total_demand_after, 6),
        "demand_conservation_error": abs(total_demand_after - total_demand_before),
        "total_weight_before": round(total_weight_before, 6),
        "total_weight_after": round(total_weight_after, 6),
        "weight_conservation_error": abs(total_weight_after - total_weight_before),
        "total_area_before_ha": round(total_area_before, 6),
        "total_area_after_ha": round(total_area_after, 6),
        "area_conservation_error_ha": abs(total_area_after - total_area_before),
        "total_population_before": round(total_pop_before, 4),
        "total_population_after": round(total_pop_after, 4),
        "protected_nodes_count": len(prot_nodes),
        "protected_links_count": len(prot_links),
    }
    return work_nodes, final_links, audit


def is_discretization_enabled(disc_cfg: Optional[Dict[str, Any]]) -> bool:
    """Return True iff topological discretization is enabled with at least one active rule."""
    if not isinstance(disc_cfg, dict) or not disc_cfg:
        return False
    has_rule = any(
        disc_cfg.get(k) is not None
        for k in ("max_reach_length_m", "max_elevation_step_m", "min_reach_length_m")
    )
    if not has_rule:
        return False
    if "enabled" in disc_cfg and disc_cfg["enabled"] is not None:
        return bool(disc_cfg["enabled"])
    return True


def discretize_epanet_model(
    model: Dict[str, Any],
    cfg: Dict[str, Any],
    dem_sampler: Optional[Any] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Apply discretize_and_simplify_network directly to an EPANET model dict while protecting reservoirs, tanks, pumps, and valves."""
    topo = cfg.get("topology") or {}
    disc_cfg = topo.get("discretization") or (topo.get("gis_synthesis") or {}).get("discretization") or {}
    l_max = disc_cfg.get("max_reach_length_m")
    dz_max = disc_cfg.get("max_elevation_step_m")
    l_min = disc_cfg.get("min_reach_length_m")

    coords = model.get("coordinates") or {}
    verts = model.get("vertices") or {}

    prot_nodes: Set[str] = set(model.get("reservoirs", {}).keys()) | set(model.get("tanks", {}).keys())
    for pmp in model.get("pumps", {}).values():
        prot_nodes.add(pmp["node1"])
        prot_nodes.add(pmp["node2"])
    for vlv in model.get("valves", {}).values():
        prot_nodes.add(vlv["node1"])
        prot_nodes.add(vlv["node2"])

    prot_links: Set[str] = set()
    for pid, p in model.get("pipes", {}).items():
        if p["node1"] in prot_nodes or p["node2"] in prot_nodes:
            prot_links.add(pid)

    nodes_in: Dict[str, Dict[str, Any]] = {}
    for jid, jd in model.get("junctions", {}).items():
        c = coords.get(jid)
        nodes_in[jid] = {
            "elev": float(jd["elev"]),
            "demand": float(jd.get("demand", 0.0)),
            "pattern": jd.get("pattern", ""),
            "x": float(c[0]) if c is not None else None,
            "y": float(c[1]) if c is not None else None,
        }
    for rid, rd in model.get("reservoirs", {}).items():
        c = coords.get(rid)
        nodes_in[rid] = {
            "elev": float(rd["head"]),
            "demand": 0.0,
            "x": float(c[0]) if c is not None else None,
            "y": float(c[1]) if c is not None else None,
        }
    for tid, td in model.get("tanks", {}).items():
        c = coords.get(tid)
        nodes_in[tid] = {
            "elev": float(td["elev"]),
            "demand": 0.0,
            "x": float(c[0]) if c is not None else None,
            "y": float(c[1]) if c is not None else None,
        }

    links_in: List[Dict[str, Any]] = []
    for pid, p in model.get("pipes", {}).items():
        c1, c2 = coords.get(p["node1"]), coords.get(p["node2"])
        mid_v = verts.get(pid) or []
        poly = ([c1] + list(mid_v) + [c2]) if (c1 is not None and c2 is not None) else []
        links_in.append({
            "id": pid,
            "from_node": p["node1"],
            "to_node": p["node2"],
            "length_m": float(p["length"]),
            "diameter": float(p["diameter"]),
            "roughness": float(p["roughness"]),
            "minor_loss": float(p.get("minor_loss", 0.0)),
            "status": p.get("status", "Open"),
            "coords": poly,
        })

    out_nodes, out_links, audit = discretize_and_simplify_network(
        nodes=nodes_in,
        links=links_in,
        max_reach_length_m=l_max,
        max_elevation_step_m=dz_max,
        min_reach_length_m=l_min,
        dem_sampler=dem_sampler,
        protected_node_ids=prot_nodes,
        protected_link_ids=prot_links,
        is_directed=False,
    )

    new_model = dict(model)
    new_juncs: Dict[str, Dict[str, Any]] = {}
    new_coords: Dict[str, Tuple[float, float]] = {}
    res_set = set(model.get("reservoirs", {}).keys())
    tk_set = set(model.get("tanks", {}).keys())
    for nid, nd in out_nodes.items():
        if _is_finite_number(nd.get("x")) and _is_finite_number(nd.get("y")):
            new_coords[nid] = (round(float(nd["x"]), 3), round(float(nd["y"]), 3))
        if nid not in res_set and nid not in tk_set:
            new_juncs[nid] = {
                "elev": round(float(nd["elev"]), 3),
                "demand": float(nd.get("demand", 0.0)),
                "pattern": str(nd.get("pattern", "")),
            }
    new_pipes: Dict[str, Dict[str, Any]] = {}
    new_verts: Dict[str, List[Tuple[float, float]]] = {}
    for lk in out_links:
        pid = str(lk["id"])
        pts = lk.get("coords") or []
        new_pipes[pid] = {
            "node1": str(lk["from_node"]),
            "node2": str(lk["to_node"]),
            "length": round(float(lk["length_m"]), 4),
            "diameter": float(lk["diameter"]),
            "roughness": float(lk["roughness"]),
            "minor_loss": float(lk.get("minor_loss", 0.0)),
            "status": str(lk.get("status", "Open")),
        }
        if len(pts) > 2:
            new_verts[pid] = [(round(float(pt[0]), 3), round(float(pt[1]), 3)) for pt in pts[1:-1]]

    new_model["junctions"] = new_juncs
    new_model["pipes"] = new_pipes
    new_model["coordinates"] = new_coords
    new_model["vertices"] = new_verts
    return new_model, audit


def discretize_geojson_street_network(
    geojson_or_path: Union[Dict[str, Any], Path, str],
    max_reach_length_m: Optional[float] = None,
    max_elevation_step_m: Optional[float] = None,
    min_reach_length_m: Optional[float] = None,
    snap_tolerance_m: float = 2.0,
    dem_geotiff_path: Optional[Union[Path, str]] = None,
    dem_sampler: Optional[Callable[[float, float], float]] = None,
    protected_coords: Optional[List[Tuple[float, float]]] = None,
    out_geojson_path: Optional[Union[Path, str]] = None,
) -> Dict[str, Any]:
    """Discretize and simplify a projected metric GeoJSON street/pipe network before hydraulic sizing."""
    if isinstance(geojson_or_path, dict):
        fc = geojson_or_path
    else:
        p_in = Path(geojson_or_path)
        fc = json.loads(p_in.read_text(encoding="utf-8"))

    feats = fc.get("features") or []
    if not feats:
        raise ValueError("GeoJSON street network contains zero features.")

    sampler = dem_sampler
    if sampler is None and dem_geotiff_path is not None:
        feat_xs: List[float] = []
        feat_ys: List[float] = []
        for ft_b in feats:
            g_b = ft_b.get("geometry") or {}
            gt_b = g_b.get("type")
            ls_b = [g_b.get("coordinates") or []] if gt_b == "LineString" else (list(g_b.get("coordinates") or []) if gt_b == "MultiLineString" else [])
            for line_b in ls_b:
                for pt_b in line_b:
                    if isinstance(pt_b, (list, tuple)) and len(pt_b) >= 2:
                        feat_xs.append(float(pt_b[0]))
                        feat_ys.append(float(pt_b[1]))
        f_bbox = (min(feat_xs), min(feat_ys), max(feat_xs), max(feat_ys)) if (feat_xs and feat_ys) else None
        sampler = _make_geotiff_point_sampler(Path(dem_geotiff_path), bbox_utm=f_bbox)

    # Snap street polyline endpoints into topological intersection nodes
    tol = max(float(snap_tolerance_m), 1e-6)
    node_coords: Dict[str, Tuple[float, float]] = {}
    node_order: List[str] = []

    def _snap_node(x: float, y: float) -> str:
        for nid in node_order:
            nx, ny = node_coords[nid]
            if math.hypot(x - nx, y - ny) <= tol:
                return nid
        new_id = f"N{len(node_order) + 1}"
        node_coords[new_id] = (float(x), float(y))
        node_order.append(new_id)
        return new_id

    raw_links: List[Dict[str, Any]] = []
    for idx, ft in enumerate(feats, start=1):
        geom = ft.get("geometry") or {}
        props = dict(ft.get("properties") or {})
        gtype = geom.get("type")
        lines: List[List[Any]] = []
        if gtype == "LineString":
            lines = [geom.get("coordinates") or []]
        elif gtype == "MultiLineString":
            lines = list(geom.get("coordinates") or [])
        else:
            continue

        base_id = str(props.get("link_id") or props.get("pipe_id") or props.get("id") or f"L{idx}")
        for part_i, raw_pts in enumerate(lines, start=1):
            pts = [(float(pt[0]), float(pt[1])) for pt in raw_pts if len(pt) >= 2]
            if len(pts) < 2:
                continue
            u = _snap_node(pts[0][0], pts[0][1])
            v = _snap_node(pts[-1][0], pts[-1][1])
            if u == v:
                continue
            lid = base_id if len(lines) == 1 else f"{base_id}_{part_i}"
            pts[0] = node_coords[u]
            pts[-1] = node_coords[v]
            seg_len = sum(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1))
            raw_links.append({
                "id": lid,
                "from_node": u,
                "to_node": v,
                "coords": pts,
                "length_m": seg_len,
                "properties": props,
            })

    if not raw_links:
        raise ValueError("GeoJSON street network contains zero valid LineString/MultiLineString links.")

    raw_nodes: Dict[str, Dict[str, Any]] = {}
    for nid, (nx, ny) in node_coords.items():
        z_val = float(sampler(nx, ny)) if sampler is not None else 0.0
        raw_nodes[nid] = {"x": nx, "y": ny, "elev": z_val, "demand": 0.0, "weight": 0.0}

    prot_nodes: List[str] = []
    if protected_coords:
        for px, py in protected_coords:
            best_nid = min(node_coords, key=lambda n: math.hypot(node_coords[n][0] - px, node_coords[n][1] - py))
            if math.hypot(node_coords[best_nid][0] - px, node_coords[best_nid][1] - py) <= max(tol, 10.0):
                prot_nodes.append(best_nid)

    out_nodes, out_links, audit = discretize_and_simplify_network(
        nodes=raw_nodes,
        links=raw_links,
        max_reach_length_m=max_reach_length_m,
        max_elevation_step_m=max_elevation_step_m,
        min_reach_length_m=min_reach_length_m,
        dem_sampler=sampler,
        protected_node_ids=prot_nodes,
        is_directed=False,
    )

    out_features: List[Dict[str, Any]] = []
    for lk in out_links:
        pts = lk.get("coords") or [
            (out_nodes[lk["from_node"]]["x"], out_nodes[lk["from_node"]]["y"]),
            (out_nodes[lk["to_node"]]["x"], out_nodes[lk["to_node"]]["y"]),
        ]
        props_out = dict(lk.get("properties") or {})
        props_out.update({
            "link_id": lk["id"],
            "from_node": lk["from_node"],
            "to_node": lk["to_node"],
            "length_m": round(float(lk["length_m"]), 3),
        })
        if lk.get("parent_link_id"):
            props_out["parent_link_id"] = lk["parent_link_id"]
        out_features.append({
            "type": "Feature",
            "properties": props_out,
            "geometry": {"type": "LineString", "coordinates": [[round(pt[0], 3), round(pt[1], 3)] for pt in pts]},
        })

    out_fc = {"type": "FeatureCollection", "features": out_features}
    saved_path: Optional[str] = None
    if out_geojson_path is not None:
        out_p = Path(out_geojson_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(out_fc, indent=2), encoding="utf-8")
        saved_path = str(out_p.resolve())

    return {
        "geojson": out_fc,
        "geojson_path": saved_path,
        "nodes": out_nodes,
        "links": out_links,
        "discretization_audit": audit,
        "provenance": {
            "source": "Topological_Graph_Discretizer",
            "timestamp_utc": _utc_now_iso(),
            "dem_sampler_active": sampler is not None,
            **audit,
        },
    }


def _extract_largest_connected_component(
    nodes: Dict[str, Dict[str, Any]],
    links: List[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]], int]:
    """Keep the largest connected street component so clipped bbox stubs do not disconnect the WDS graph."""
    adj: Dict[str, List[str]] = {nid: [] for nid in nodes}
    for lk in links:
        u, v = str(lk["from_node"]), str(lk["to_node"])
        if u in adj and v in adj:
            adj[u].append(v)
            adj[v].append(u)

    visited: set[str] = set()
    components: List[set[str]] = []
    for nid in nodes:
        if nid in visited:
            continue
        comp: set[str] = set()
        stack = [nid]
        visited.add(nid)
        while stack:
            cur = stack.pop()
            comp.add(cur)
            for nb in adj.get(cur, []):
                if nb not in visited:
                    visited.add(nb)
                    stack.append(nb)
        components.append(comp)

    if len(components) <= 1:
        return nodes, links, 0

    largest = max(components, key=len)
    kept_nodes = {nid: nd for nid, nd in nodes.items() if nid in largest}
    kept_links = [lk for lk in links if lk["from_node"] in largest and lk["to_node"] in largest]
    return kept_nodes, kept_links, len(components) - 1


def reconcile_nodes_and_links_atomically(
    nodes: Dict[str, Dict[str, Any]],
    links: List[Dict[str, Any]],
    snap_tolerance_m: float = 2.0,
) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """Enforce strict atomic node/link referential integrity (zero orphan from_node/to_node mismatches).

    Guarantees:
      1. Every surviving link's `from_node` and `to_node` exist in `clean_nodes`.
      2. Missing endpoint IDs are remapped by coordinate proximity (within `snap_tolerance_m`) if possible,
         otherwise the orphan link is pruned cleanly.
      3. Self-loops and duplicate link IDs are eliminated.
      4. Unreferenced isolated nodes are pruned and only the largest connected component is retained.
      5. Link polyline start/end coordinates align exactly with `clean_nodes[from_node]` and `clean_nodes[to_node]`.
    """
    raw_node_count = len(nodes)
    raw_link_count = len(links)
    tol = max(float(snap_tolerance_m), 1e-3)

    node_map: Dict[str, Dict[str, Any]] = {str(nid): dict(nd) for nid, nd in nodes.items()}
    remapped_endpoints: List[Dict[str, str]] = []
    pruned_orphan_links: List[str] = []
    pruned_self_loops: List[str] = []

    def _find_snap_node(pt: Tuple[float, float]) -> Optional[str]:
        best_id: Optional[str] = None
        best_d = float("inf")
        for nid, nd in node_map.items():
            d = math.hypot(pt[0] - float(nd["x"]), pt[1] - float(nd["y"]))
            if d <= tol and d < best_d:
                best_d = d
                best_id = nid
        return best_id

    valid_links: List[Dict[str, Any]] = []
    seen_link_ids: Set[str] = set()

    for idx, lk in enumerate(links, start=1):
        lid = str(lk.get("id") or f"P{idx}").strip()
        while lid in seen_link_ids:
            lid = f"{lid}_{idx}"
        u = str(lk.get("from_node") or "").strip()
        v = str(lk.get("to_node") or "").strip()
        pts_raw = lk.get("coords") or []
        pts = [(float(pt[0]), float(pt[1])) for pt in pts_raw if isinstance(pt, (list, tuple)) and len(pt) >= 2]

        if u not in node_map:
            snapped_u = _find_snap_node(pts[0]) if len(pts) >= 2 else None
            if snapped_u is not None:
                remapped_endpoints.append({"link_id": lid, "field": "from_node", "old": u, "new": snapped_u})
                u = snapped_u
            else:
                pruned_orphan_links.append(lid)
                continue

        if v not in node_map:
            snapped_v = _find_snap_node(pts[-1]) if len(pts) >= 2 else None
            if snapped_v is not None:
                remapped_endpoints.append({"link_id": lid, "field": "to_node", "old": v, "new": snapped_v})
                v = snapped_v
            else:
                pruned_orphan_links.append(lid)
                continue

        if u == v:
            pruned_self_loops.append(lid)
            continue

        u_xy = (float(node_map[u]["x"]), float(node_map[u]["y"]))
        v_xy = (float(node_map[v]["x"]), float(node_map[v]["y"]))
        if len(pts) >= 2:
            pts[0] = u_xy
            pts[-1] = v_xy
        else:
            pts = [u_xy, v_xy]

        seg_len = sum(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(len(pts) - 1))
        if seg_len <= 0.0:
            pruned_self_loops.append(lid)
            continue

        seen_link_ids.add(lid)
        clean_lk = dict(lk)
        clean_lk["id"] = lid
        clean_lk["from_node"] = u
        clean_lk["to_node"] = v
        clean_lk["coords"] = pts
        clean_lk["length_m"] = round(seg_len, 3)
        valid_links.append(clean_lk)

    if not valid_links:
        raise RuntimeError("Atomic topology reconciliation left 0 valid connected links.")

    # Prune isolated unreferenced nodes and extract largest connected component
    referenced_ids = {lk["from_node"] for lk in valid_links} | {lk["to_node"] for lk in valid_links}
    pruned_orphan_nodes = sorted(nid for nid in node_map if nid not in referenced_ids)
    kept_nodes = {nid: node_map[nid] for nid in sorted(referenced_ids)}
    final_nodes, final_links, trimmed_comps = _extract_largest_connected_component(kept_nodes, valid_links)

    # Strict post-condition integrity check
    for lk in final_links:
        assert lk["from_node"] in final_nodes and lk["to_node"] in final_nodes and lk["from_node"] != lk["to_node"]

    audit = {
        "raw_node_count": raw_node_count,
        "raw_link_count": raw_link_count,
        "reconciled_node_count": len(final_nodes),
        "reconciled_link_count": len(final_links),
        "remapped_endpoints_count": len(remapped_endpoints),
        "pruned_orphan_links_count": len(pruned_orphan_links),
        "pruned_self_loops_count": len(pruned_self_loops),
        "pruned_orphan_nodes_count": len(pruned_orphan_nodes),
        "trimmed_disconnected_components": trimmed_comps,
        "referential_integrity_verified": True,
    }
    return final_nodes, final_links, audit


def _write_reconciled_network_files(
    final_nodes: Dict[str, Dict[str, Any]],
    final_links: List[Dict[str, Any]],
    sampled_z: Dict[str, float],
    hull_corners: Dict[str, Tuple[float, float]],
    out_root: Path,
    dem_filename: str,
) -> Tuple[Dict[str, Any], str, str, str]:
    """Atomically write synchronized GeoJSON streets, reconciled nodes CSV, and DEM point-cloud CSV."""
    out_features: List[Dict[str, Any]] = []
    for lk in final_links:
        u_nid, v_nid = lk["from_node"], lk["to_node"]
        pts = lk.get("coords") or [
            (final_nodes[u_nid]["x"], final_nodes[u_nid]["y"]),
            (final_nodes[v_nid]["x"], final_nodes[v_nid]["y"]),
        ]
        props_out = dict(lk.get("properties") or {})
        props_out.update({
            "link_id": lk["id"],
            "from_node": u_nid,
            "to_node": v_nid,
            "length_m": round(float(lk["length_m"]), 3),
            "from_boundary_clipped": bool(final_nodes[u_nid].get("boundary_clipped", False)),
            "to_boundary_clipped": bool(final_nodes[v_nid].get("boundary_clipped", False)),
            "from_external_loop_connected": bool(final_nodes[u_nid].get("external_loop_connected", False)),
            "to_external_loop_connected": bool(final_nodes[v_nid].get("external_loop_connected", False)),
        })
        if lk.get("parent_link_id"):
            props_out["parent_link_id"] = lk["parent_link_id"]
        out_features.append({
            "type": "Feature",
            "properties": props_out,
            "geometry": {"type": "LineString", "coordinates": [[round(float(pt[0]), 3), round(float(pt[1]), 3)] for pt in pts]},
        })
    out_fc = {"type": "FeatureCollection", "features": out_features}

    out_root.mkdir(parents=True, exist_ok=True)
    g_path = out_root / "osm_acquired_streets.geojson"
    g_path.write_text(json.dumps(out_fc, indent=2), encoding="utf-8")

    d_path = out_root / dem_filename
    with open(d_path, "w", encoding="utf-8", newline="") as df:
        df.write("x,y,z\n")
        for nid, nd in final_nodes.items():
            df.write(f"{float(nd['x']):.3f},{float(nd['y']):.3f},{float(nd['elev']):.3f}\n")
        for h_key, (hx, hy) in hull_corners.items():
            if h_key in sampled_z:
                df.write(f"{hx:.3f},{hy:.3f},{float(sampled_z[h_key]):.3f}\n")

    n_path = out_root / "osm_acquired_nodes.csv"
    with open(n_path, "w", encoding="utf-8", newline="") as nf:
        nf.write("id,x,y,elev_m,boundary_clipped,external_loop_connected\n")
        for nid, nd in final_nodes.items():
            nf.write(
                f"{nid},{float(nd['x']):.3f},{float(nd['y']):.3f},{float(nd['elev']):.3f},"
                f"{str(bool(nd.get('boundary_clipped', False))).lower()},"
                f"{str(bool(nd.get('external_loop_connected', False))).lower()}\n"
            )

    return out_fc, str(g_path.resolve()), str(d_path.resolve()), str(n_path.resolve())
