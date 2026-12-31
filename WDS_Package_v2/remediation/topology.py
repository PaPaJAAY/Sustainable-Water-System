"""Directed hydraulic graph validation & multi-hop cross-zone bypass auditing."""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

from solvers import HydraulicGraph

NON_PRV_VALVE_TYPES = {"PSV", "PBV", "FCV", "TCV", "GPV"}


def _source_ids(model: Dict[str, Any]) -> Set[str]:
    return set(model.get("reservoirs", {}).keys()) | set(model.get("tanks", {}).keys())


def _build_directed_hydraulic_graph(
    model: Dict[str, Any],
    exclude_prvs: bool = False,
) -> Tuple[Dict[str, List[Tuple[str, str, str]]], List[Dict[str, str]]]:
    """Build directed open-flow adjacency graph across [PIPES], [PUMPS], [VALVES], and [STATUS]."""
    graph = HydraulicGraph.from_model(model, directed=True, exclude_prvs=exclude_prvs)
    return graph.to_unweighted_adj(), graph.unverifiable_links


def validate_network_topology(model: Dict[str, Any]) -> Dict[str, Any]:
    """Validate endpoints, duplicate IDs, self-loops, link lengths, and source reachability."""
    errors: List[str] = []
    warnings: List[str] = []

    # 1. Duplicate node IDs across tables
    node_tables = {
        "JUNCTIONS": set(model.get("junctions", {}).keys()),
        "RESERVOIRS": set(model.get("reservoirs", {}).keys()),
        "TANKS": set(model.get("tanks", {}).keys()),
    }
    seen_nodes: Dict[str, str] = {}
    for tbl, ids in node_tables.items():
        for nid in ids:
            if nid in seen_nodes:
                errors.append(f"Duplicate node ID '{nid}' found in both [{seen_nodes[nid]}] and [{tbl}].")
            seen_nodes[nid] = tbl
    all_nodes = set(seen_nodes.keys())

    # 2. Duplicate link IDs across tables
    link_tables = {
        "PIPES": model.get("pipes", {}),
        "PUMPS": model.get("pumps", {}),
        "VALVES": model.get("valves", {}),
    }
    seen_links: Dict[str, str] = {}
    for tbl, ldict in link_tables.items():
        for lid, ldata in ldict.items():
            if lid in seen_links:
                errors.append(f"Duplicate link ID '{lid}' found in both [{seen_links[lid]}] and [{tbl}].")
            seen_links[lid] = tbl
            n1, n2 = ldata.get("node1"), ldata.get("node2")
            if n1 not in all_nodes:
                errors.append(f"[{tbl}] link '{lid}' references missing start node '{n1}'.")
            if n2 not in all_nodes:
                errors.append(f"[{tbl}] link '{lid}' references missing end node '{n2}'.")
            if n1 == n2:
                errors.append(f"[{tbl}] link '{lid}' is a self-loop on node '{n1}'.")
            if tbl == "PIPES":
                length = ldata.get("length", 0.0)
                diam = ldata.get("diameter", 0.0)
                if not math.isfinite(float(length)) or float(length) <= 0.0:
                    errors.append(f"[PIPES] '{lid}' has non-positive or non-finite length ({length}).")
                if not math.isfinite(float(diam)) or float(diam) <= 0.0:
                    errors.append(f"[PIPES] '{lid}' has non-positive or non-finite diameter ({diam}).")

    # 3. Directed reachability from all sources via shared HydraulicGraph
    sources = _source_ids(model)
    if not sources:
        errors.append("Network contains no [RESERVOIRS] or [TANKS] source nodes.")

    graph = HydraulicGraph.from_model(model, directed=True, exclude_prvs=False)
    reachable = graph.bfs_reachable(sources)
    unverifiable_links = graph.unverifiable_links

    disconnected_junctions = sorted(j for j in model.get("junctions", {}) if j not in reachable)
    if disconnected_junctions:
        errors.append(
            f"Disconnected / unreachable junctions from all sources ({len(disconnected_junctions)}): "
            f"{disconnected_junctions}"
        )

    if unverifiable_links:
        warnings.append(
            f"Network contains {len(unverifiable_links)} non-PRV valve(s) whose downstream pressure "
            f"regulation cannot be assumed equivalent to a PRV: {[u['link_id'] for u in unverifiable_links]}."
        )

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "disconnected_junctions": disconnected_junctions,
        "unverifiable_links": unverifiable_links,
        "source_count": len(sources),
        "reachable_junction_count": len(model.get("junctions", {})) - len(disconnected_junctions),
    }


def verify_zero_parallel_bypass(
    remediated_model: Dict[str, Any],
    zones: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Audit the remediated network for ANY open multi-hop cross-zone bypass path bypassing PRVs.

    Removes all PRV links and runs directed BFS from every higher-HGL zone (smaller index)
    and from sources over all remaining open [PIPES], [PUMPS], and non-PRV [VALVES].
    Any path reaching a strictly lower-HGL zone (larger index) is flagged as a bypass.
    """
    topo_report = validate_network_topology(remediated_model)
    node_zone: Dict[str, int] = {}
    for idx, z in enumerate(zones):
        for j in z["junctions"]:
            node_zone[j] = idx

    adj_no_prv, unverifiable_links = _build_directed_hydraulic_graph(remediated_model, exclude_prvs=True)

    bypass_paths: List[Dict[str, Any]] = []
    seen_pairs: Set[Tuple[int, int]] = set()

    # Check directed reachability from every node in zone z_u to any node in a lower zone z_v > z_u
    for z_u, zone_obj in enumerate(zones):
        starts = list(zone_obj["junctions"])
        parent: Dict[str, Tuple[Optional[str], Optional[str]]] = {s: (None, None) for s in starts}
        q = deque(starts)
        while q:
            cur = q.popleft()
            for nxt, lid, lkind in adj_no_prv.get(cur, []):
                if nxt in parent:
                    continue
                parent[nxt] = (cur, f"{lid}({lkind})")
                z_v = node_zone.get(nxt)
                if z_v is not None and z_v > z_u:
                    if (z_u, z_v) not in seen_pairs:
                        seen_pairs.add((z_u, z_v))
                        # Reconstruct exact multi-hop path
                        path_nodes: List[str] = [nxt]
                        path_links: List[str] = []
                        trace = nxt
                        while parent[trace][0] is not None:
                            p_node, p_link = parent[trace]
                            assert p_node is not None and p_link is not None
                            path_links.append(p_link)
                            path_nodes.append(p_node)
                            trace = p_node
                        path_nodes.reverse()
                        path_links.reverse()
                        bypass_paths.append({
                            "from_zone": zones[z_u]["name"],
                            "to_zone": zones[z_v]["name"],
                            "nodes": path_nodes,
                            "links": path_links,
                        })
                q.append(nxt)

    # Check whether any non-PRV valve bridges distinct zones
    unverifiable_cross_zone = []
    for uv in unverifiable_links:
        z1 = node_zone.get(uv["node1"])
        z2 = node_zone.get(uv["node2"])
        if z1 is not None and z2 is not None and z1 != z2:
            unverifiable_cross_zone.append(uv)

    return {
        "passed": topo_report["valid"] and len(bypass_paths) == 0 and len(unverifiable_cross_zone) == 0,
        "bypass_paths": bypass_paths,
        "unverifiable_cross_zone_valves": unverifiable_cross_zone,
        "unverifiable_links": unverifiable_links,
        "topology_report": topo_report,
    }
