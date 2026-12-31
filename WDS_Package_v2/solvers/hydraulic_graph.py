"""Shared status-aware EPANET hydraulic network graph & traversal primitives."""
from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple


def resolve_status_overrides(model: Mapping[str, Any]) -> Dict[str, str]:
    """Normalize explicit [STATUS] overrides from dict or list form into {link_id: UPPER_TOKEN}."""
    raw = model.get("status")
    overrides: Dict[str, str] = {}
    if isinstance(raw, Mapping):
        for lid, val in raw.items():
            tok = str(val or "").strip().upper()
            if tok:
                overrides[str(lid)] = tok
    elif isinstance(raw, (list, tuple)):
        for item in raw:
            parts = str(item or "").strip().split()
            if len(parts) >= 2:
                overrides[parts[0]] = " ".join(parts[1:]).strip().upper()
    return overrides


def is_link_closed(
    link_id: str,
    link_data: Mapping[str, Any],
    link_kind: str,
    status_overrides: Mapping[str, str],
) -> bool:
    """Return True when a pipe, pump, or valve is CLOSED via attribute or [STATUS] override."""
    override = status_overrides.get(str(link_id))
    if override == "CLOSED":
        return True
    if override in {"OPEN", "ACTIVE"}:
        return False

    if link_kind == "PUMP":
        st = str(link_data.get("status", "")).strip().upper()
        if st == "CLOSED":
            return True
        tokens = str(link_data.get("params", "")).upper().split()
        return "CLOSED" in tokens

    st = str(link_data.get("status", "Open")).strip().upper()
    return st == "CLOSED"


def _edge_type_label(lkind: str) -> str:
    if lkind == "PRV":
        return "prv"
    if lkind == "PUMP":
        return "pump"
    if lkind.startswith("PIPE"):
        return "pipe"
    return "valve"


@dataclass(frozen=True)
class HydraulicGraph:
    """Status-aware active-link connectivity graph shared across topology, N-1 & HGL profiling."""

    adj: Dict[str, List[Tuple[str, str, str, float]]] = field(default_factory=dict)
    link_info: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    unverifiable_links: List[Dict[str, str]] = field(default_factory=list)

    @classmethod
    def from_model(
        cls,
        model: Mapping[str, Any],
        *,
        directed: bool = False,
        exclude_prvs: bool = False,
        exclude_link_id: Optional[str] = None,
    ) -> "HydraulicGraph":
        """Build a graph of currently open/active links respecting CLOSED status and [STATUS] overrides."""
        adj: Dict[str, List[Tuple[str, str, str, float]]] = {}
        link_info: Dict[str, Dict[str, Any]] = {}
        unverifiable: List[Dict[str, str]] = []
        overrides = resolve_status_overrides(model)

        for pid, p in (model.get("pipes") or {}).items():
            if pid == exclude_link_id or is_link_closed(pid, p, "PIPE", overrides):
                continue
            n1, n2 = str(p["node1"]), str(p["node2"])
            length_m = max(float(p.get("length", 0.0)), 0.0)
            link_info[pid] = {"node1": n1, "node2": n2, "kind": "PIPE", "data": p, "length_m": length_m}
            status_tok = overrides.get(pid) or str(p.get("status", "Open")).strip().upper()
            if directed and status_tok == "CV":
                adj.setdefault(n1, []).append((n2, pid, "PIPE_CV", length_m))
            else:
                adj.setdefault(n1, []).append((n2, pid, "PIPE", length_m))
                adj.setdefault(n2, []).append((n1, pid, "PIPE", length_m))

        for pmp_id, pmp in (model.get("pumps") or {}).items():
            if pmp_id == exclude_link_id or is_link_closed(pmp_id, pmp, "PUMP", overrides):
                continue
            n1, n2 = str(pmp["node1"]), str(pmp["node2"])
            link_info[pmp_id] = {"node1": n1, "node2": n2, "kind": "PUMP", "data": pmp, "length_m": 0.0}
            adj.setdefault(n1, []).append((n2, pmp_id, "PUMP", 0.0))
            if not directed:
                adj.setdefault(n2, []).append((n1, pmp_id, "PUMP", 0.0))

        for vid, v in (model.get("valves") or {}).items():
            if vid == exclude_link_id or is_link_closed(vid, v, "VALVE", overrides):
                continue
            n1, n2 = str(v["node1"]), str(v["node2"])
            vtype = str(v.get("type", "PRV")).strip().upper()
            if directed:
                if vtype == "PRV":
                    if not exclude_prvs:
                        adj.setdefault(n1, []).append((n2, vid, "PRV", 0.0))
                        link_info[vid] = {"node1": n1, "node2": n2, "kind": "VALVE", "data": v, "length_m": 0.0}
                else:
                    unverifiable.append({
                        "link_id": vid,
                        "valve_type": vtype,
                        "node1": n1,
                        "node2": n2,
                        "note": f"Valve type '{vtype}' does not enforce a downstream PRV pressure cap.",
                    })
                    lkind = f"VALVE_{vtype}"
                    adj.setdefault(n1, []).append((n2, vid, lkind, 0.0))
                    if vtype not in {"PSV", "PBV", "FCV"}:
                        adj.setdefault(n2, []).append((n1, vid, lkind, 0.0))
                    link_info[vid] = {"node1": n1, "node2": n2, "kind": "VALVE", "data": v, "length_m": 0.0}
            else:
                if vtype == "PRV" and exclude_prvs:
                    continue
                lkind = "PRV" if vtype == "PRV" else f"VALVE_{vtype}"
                adj.setdefault(n1, []).append((n2, vid, lkind, 0.0))
                adj.setdefault(n2, []).append((n1, vid, lkind, 0.0))
                link_info[vid] = {"node1": n1, "node2": n2, "kind": "VALVE", "data": v, "length_m": 0.0}

        return cls(adj=adj, link_info=link_info, unverifiable_links=unverifiable)

    def to_unweighted_adj(self) -> Dict[str, List[Tuple[str, str, str]]]:
        """Project adjacency lists to `(neighbor, link_id, link_kind)` tuples."""
        return {
            u: [(v, lid, lkind) for v, lid, lkind, _ in nbrs]
            for u, nbrs in self.adj.items()
        }

    def bfs_reachable(self, seeds: Iterable[str]) -> Set[str]:
        """Return all node IDs reachable from seed nodes along open graph edges."""
        visited: Set[str] = set(str(s) for s in seeds)
        q: deque[str] = deque(visited)
        while q:
            u = q.popleft()
            for v, _, _, _ in self.adj.get(u, ()):
                if v not in visited:
                    visited.add(v)
                    q.append(v)
        return visited

    def shortest_paths(
        self,
        root: str,
    ) -> Tuple[Dict[str, float], Dict[str, Tuple[str, float, str, str]]]:
        """Compute Dijkstra shortest weighted paths from root to all reachable nodes."""
        dist_map: Dict[str, float] = {root: 0.0}
        prev_map: Dict[str, Tuple[str, float, str, str]] = {}
        pq: List[Tuple[float, str]] = [(0.0, root)]
        while pq:
            d_u, u = heapq.heappop(pq)
            if d_u > dist_map.get(u, float("inf")) + 1e-9:
                continue
            for v, lid, lkind, w in self.adj.get(u, ()):
                nd = d_u + w
                if nd < dist_map.get(v, float("inf")) - 1e-9:
                    dist_map[v] = nd
                    prev_map[v] = (u, w, lid, _edge_type_label(lkind))
                    heapq.heappush(pq, (nd, v))
        return dist_map, prev_map
