"""Longitudinal critical-path WDS HGL and longest drainage trunk profile builders."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from solvers import HydraulicGraph


def build_wds_hgl_profile(
    cfg: Dict[str, Any],
    sizing: Dict[str, Any],
    m_peak: Dict[str, Any],
    prv_list: List[Dict[str, Any]],
    ep_peak: Dict[str, Any],
    ep_min: Dict[str, Any],
) -> Dict[str, Any]:
    """Trace the critical path (Source/Tank -> PRVs -> critical user node) and build longitudinal HGL arrays."""
    crit = cfg.get("criteria") or {}
    src_cfg = cfg.get("source_and_storage") or {}
    p_min = float(crit.get("p_min_m", 15.0))
    p_max = float(crit.get("p_max_m", 50.0))

    p_nodes = ep_peak["parsed"]["node_blocks"][0][1]
    m_nodes = ep_min["parsed"]["node_blocks"][0][1]
    juncs = m_peak.get("junctions") or {}
    reservoirs = m_peak.get("reservoirs") or {}
    tanks = m_peak.get("tanks") or {}

    # Active-link status-aware undirected weighted graph (excludes CLOSED pipes/valves/pumps and [STATUS] CLOSED overrides)
    graph = HydraulicGraph.from_model(m_peak, directed=False)
    adj = graph.adj

    topo = cfg.get("topology") or {}
    root = str(topo.get("source_reservoir_id") or "")
    if root not in adj:
        root = next(iter(reservoirs.keys()), "") or next(iter(tanks.keys()), "") or next(iter(adj.keys()), "")

    dist_map, prev_map = graph.shortest_paths(root)

    def _trace_to(target_nid: str) -> Tuple[List[str], List[Tuple[str, str, float, str, str]]]:
        nodes_seq: List[str] = [target_nid]
        edges_seq: List[Tuple[str, str, float, str, str]] = []
        cur = target_nid
        while cur != root and cur in prev_map:
            pu, w, lid, ltype = prev_map[cur]
            edges_seq.append((pu, cur, w, lid, ltype))
            nodes_seq.append(pu)
            cur = pu
        nodes_seq.reverse()
        edges_seq.reverse()
        return nodes_seq, edges_seq

    real_juncs = [j for j in (sizing.get("rescaled_peak_lps") or juncs).keys() if j in dist_map]
    if not real_juncs:
        real_juncs = [j for j in juncs if j in dist_map]

    # Select critical target node: prefer the lowest-elevation user traversed through PRVs (or farthest/lowest user)
    def _target_score(jid: str) -> Tuple[int, float, float]:
        _, e_seq = _trace_to(jid)
        n_prvs = sum(1 for e in e_seq if e[4] == "prv")
        elev = float(juncs[jid]["elev"]) if jid in juncs else 0.0
        return (n_prvs, -elev, dist_map.get(jid, 0.0))

    target_node = max(real_juncs, key=_target_score) if real_juncs else root
    path_nodes, path_edges = _trace_to(target_node)

    # Secondary highest-elevation critical user node (for reference comparison)
    highest_user = max(real_juncs, key=lambda j: float(juncs[j]["elev"])) if real_juncs else target_node
    lowest_user = min(real_juncs, key=lambda j: float(juncs[j]["elev"])) if real_juncs else target_node

    prv_by_id = {str(p["id"]): p for p in prv_list}
    dummy_nodes = {str(p.get("dummy_node")) for p in prv_list if p.get("dummy_node")}
    ds_prv_nodes = {str(p.get("downstream_node")) for p in prv_list if p.get("downstream_node")}

    z_tank_bot = float(src_cfg.get("tank_bottom_elev_m", 0.0))
    h_static_top = float(src_cfg.get("tank_h_max_head_m", z_tank_bot + float(src_cfg.get("tank_h_max_m", 4.0))))

    def _node_elev(nid: str) -> float:
        if nid in juncs:
            return float(juncs[nid]["elev"])
        if nid in tanks:
            return float(tanks[nid]["elev"])
        if nid in reservoirs:
            return z_tank_bot if z_tank_bot > 0.0 else float(reservoirs[nid]["head"])
        return 0.0

    def _node_role(nid: str) -> str:
        if nid in reservoirs:
            return "source"
        if nid in tanks:
            return "tank"
        if nid in dummy_nodes:
            return "prv_inlet"
        if nid in ds_prv_nodes:
            return "prv_outlet"
        return "junction"

    stations: List[Dict[str, Any]] = []
    prv_steps: List[Dict[str, Any]] = []
    cum_dist = 0.0

    for idx, nid in enumerate(path_nodes):
        if idx > 0:
            cum_dist += path_edges[idx - 1][2]
        z_g = _node_elev(nid)
        role = _node_role(nid)
        pk_info = p_nodes.get(nid, {})
        mn_info = m_nodes.get(nid, {})
        pk_hgl = float(pk_info.get("head_m", z_g + float(pk_info.get("pressure_m", 0.0))))
        st_hgl = float(mn_info.get("head_m", h_static_top if role in {"source", "tank"} else pk_hgl))
        pk_p = float(pk_info.get("pressure_m", pk_hgl - z_g))
        st_p = float(mn_info.get("pressure_m", st_hgl - z_g))

        stations.append({
            "node_id": nid,
            "node_role": role,
            "distance_m": round(cum_dist, 2),
            "ground_elev_m": round(z_g, 3),
            "peak_hgl_m": round(pk_hgl, 3),
            "static_hgl_m": round(st_hgl, 3),
            "service_min_hgl_m": round(z_g + p_min, 3),
            "service_max_hgl_m": round(z_g + p_max, 3),
            "peak_pressure_m": round(pk_p, 3),
            "static_pressure_m": round(st_p, 3),
        })

        if idx > 0 and path_edges[idx - 1][4] == "prv":
            prv_id = path_edges[idx - 1][3]
            up_st = stations[-2]
            dn_st = stations[-1]
            prv_meta = prv_by_id.get(prv_id, {})
            prv_steps.append({
                "prv_id": prv_id,
                "distance_m": round(cum_dist, 2),
                "upstream_node": up_st["node_id"],
                "downstream_node": dn_st["node_id"],
                "upstream_hgl_m": up_st["peak_hgl_m"],
                "downstream_hgl_m": dn_st["peak_hgl_m"],
                "head_drop_m": round(up_st["peak_hgl_m"] - dn_st["peak_hgl_m"], 3),
                "setting_m": float(prv_meta.get("setting_m", dn_st["peak_pressure_m"])),
            })

    return {
        "root_node": root,
        "critical_target_node": target_node,
        "highest_user_node": highest_user,
        "lowest_user_node": lowest_user,
        "path_nodes": path_nodes,
        "total_distance_m": round(cum_dist, 2),
        "p_min_m": p_min,
        "p_max_m": p_max,
        "stations": stations,
        "prv_steps": prv_steps,
    }


def build_drainage_trunk_profile(
    solved: Dict[str, Any],
    swmm_res: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Trace the longest trunk collector path to the primary outfall and compute longitudinal profile arrays."""
    outfall_sum = solved.get("outfall_summary") or {}
    nodes_map = solved.get("nodes") or {}
    reaches_list = solved.get("reaches") or []
    if not outfall_sum or not reaches_list:
        return {"outfall_id": None, "path_nodes": [], "stations": [], "manholes": [], "drop_manholes": [], "total_distance_m": 0.0}

    primary_outfall = max(
        outfall_sum.keys(),
        key=lambda oid: (len(outfall_sum[oid].get("longest_path") or []), float(outfall_sum[oid].get("area_cum_ha", 0.0))),
    )
    path_nodes: List[str] = list(outfall_sum[primary_outfall].get("longest_path") or [])
    reach_by_pair: Dict[Tuple[str, str], Dict[str, Any]] = {
        (str(r["node_from"]), str(r["node_to"])): r for r in reaches_list
    }
    swmm_link_map: Dict[str, Dict[str, Any]] = {
        str(lr["link_id"]): lr for lr in ((swmm_res or {}).get("link_summary") or [])
    }

    stations: List[Dict[str, Any]] = []
    manholes: List[Dict[str, Any]] = []
    drop_markers: List[Dict[str, Any]] = []
    cum_x = 0.0

    for idx in range(len(path_nodes) - 1):
        u, v = path_nodes[idx], path_nodes[idx + 1]
        rc = reach_by_pair.get((u, v))
        if rc is None:
            continue
        length_m = float(rc["length_m"])
        z_g_u = float(nodes_map[u]["ground_elev_m"])
        z_g_v = float(nodes_map[v]["ground_elev_m"])
        inv_u = float(rc["invert_up_m"])
        inv_v = float(rc["invert_dn_m"])
        crn_u = float(rc["crown_up_m"])
        crn_v = float(rc["crown_dn_m"])
        depth_des = float(rc.get("depth_m", 0.0))
        h_int_m = float(rc.get("height_mm", rc.get("di_mm", 300.0))) / 1000.0

        sw_lk = swmm_link_map.get(str(rc["reach_id"]))
        if sw_lk and sw_lk.get("max_over_full_depth") is not None:
            sw_depth = float(sw_lk["max_over_full_depth"]) * h_int_m
        else:
            sw_depth = depth_des

        if idx == 0:
            manholes.append({
                "node_id": u,
                "distance_m": round(cum_x, 2),
                "ground_elev_m": round(z_g_u, 3),
                "invert_elev_m": round(inv_u, 3),
                "is_drop_manhole": False,
                "drop_height_m": 0.0,
            })

        stations.append({
            "distance_m": round(cum_x, 2),
            "node_id": u,
            "reach_id": rc["reach_id"],
            "conduit_label": rc["conduit_label"],
            "ground_elev_m": round(z_g_u, 3),
            "invert_elev_m": round(inv_u, 3),
            "crown_elev_m": round(crn_u, 3),
            "design_hgl_m": round(inv_u + depth_des, 3),
            "swmm_hgl_m": round(inv_u + sw_depth, 3),
        })

        cum_x += length_m
        stations.append({
            "distance_m": round(cum_x, 2),
            "node_id": v,
            "reach_id": rc["reach_id"],
            "conduit_label": rc["conduit_label"],
            "ground_elev_m": round(z_g_v, 3),
            "invert_elev_m": round(inv_v, 3),
            "crown_elev_m": round(crn_v, 3),
            "design_hgl_m": round(inv_v + depth_des, 3),
            "swmm_hgl_m": round(inv_v + sw_depth, 3),
        })

        node_v_inv = float(rc.get("node_dn_invert_m", nodes_map[v]["invert_elev_m"]))
        drop_h = max(0.0, round(inv_v - node_v_inv, 3))
        is_drop = bool(rc.get("drop_manhole_inserted")) or drop_h > 0.05
        manholes.append({
            "node_id": v,
            "distance_m": round(cum_x, 2),
            "ground_elev_m": round(z_g_v, 3),
            "invert_elev_m": round(min(inv_v, node_v_inv), 3),
            "is_drop_manhole": is_drop,
            "drop_height_m": drop_h if drop_h > 0.0 else float(rc.get("drop_height_m", 0.0)),
        })
        if is_drop:
            drop_markers.append({
                "node_id": v,
                "reach_id": rc["reach_id"],
                "distance_m": round(cum_x, 2),
                "arriving_invert_m": round(inv_v, 3),
                "lowered_invert_m": round(min(inv_v, node_v_inv), 3),
                "drop_height_m": round(max(drop_h, float(rc.get("drop_height_m", 0.0))), 3),
            })

    return {
        "outfall_id": primary_outfall,
        "path_nodes": path_nodes,
        "total_distance_m": round(cum_x, 2),
        "stations": stations,
        "manholes": manholes,
        "drop_manholes": drop_markers,
    }
