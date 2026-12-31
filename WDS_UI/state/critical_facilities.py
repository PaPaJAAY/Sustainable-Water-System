"""UI-layer Tab 1 editable critical facilities table reconciliation."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from spatial._common import _is_finite, _utc_now_iso
from spatial.gis_io import _natural_node_sort_key


def reconcile_edited_critical_facilities(
    edited_rows: List[Dict[str, Any]],
    base_rows: List[Dict[str, Any]],
    valid_juncs_map: Dict[str, Tuple[float, float]],
    has_user_edits: bool,
    existing_source_label: str = "No_Critical_Facilities_In_Study_Area",
) -> Tuple[List[Dict[str, Any]], List[str], Dict[str, Any]]:
    """Normalize Tab 1 editable critical facilities table back to canonical dicts, N-1 node IDs & provenance."""
    exact_pool: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    by_nid_pool: Dict[str, List[Dict[str, Any]]] = {}
    for br in base_rows:
        bnid = str(br.get("node_id") or "").strip()
        bname = str(br.get("name") or "").strip()
        btype = str(br.get("amenity_type") or "").strip().lower()
        exact_pool.setdefault((bnid, bname, btype), []).append(br)
        by_nid_pool.setdefault(bnid, []).append(br)

    base_nids = {str(br.get("node_id") or "").strip() for br in base_rows if str(br.get("node_id") or "").strip()}
    synced: List[Dict[str, Any]] = []
    for row in edited_rows:
        raw_nid_v = row.get("node_id")
        raw_nid = "" if (raw_nid_v is None or (isinstance(raw_nid_v, float) and math.isnan(raw_nid_v))) else str(raw_nid_v).strip()
        if not raw_nid:
            continue
        if valid_juncs_map and raw_nid not in valid_juncs_map and raw_nid not in base_nids:
            continue
        raw_type_v = row.get("amenity_type")
        raw_type = "" if (raw_type_v is None or (isinstance(raw_type_v, float) and math.isnan(raw_type_v))) else str(raw_type_v).strip().lower()
        atype = raw_type or "school"
        raw_name_v = row.get("name")
        raw_name = "" if (raw_name_v is None or (isinstance(raw_name_v, float) and math.isnan(raw_name_v))) else str(raw_name_v).strip()
        fname = raw_name or f"{atype.replace('_', ' ').title()} @ {raw_nid}"

        exact_list = exact_pool.get((raw_nid, fname, atype))
        if exact_list:
            orig = exact_list.pop(0)
            synced.append({
                "name": fname,
                "amenity_type": atype,
                "node_id": raw_nid,
                "distance_m": round(float(orig.get("distance_m", 0.0) or 0.0), 2),
                "x_utm": round(float(orig.get("x_utm", valid_juncs_map.get(raw_nid, (0.0, 0.0))[0])), 3),
                "y_utm": round(float(orig.get("y_utm", valid_juncs_map.get(raw_nid, (0.0, 0.0))[1])), 3),
                "source": str(orig.get("source") or "OSM_Overpass_Amenity_GIS"),
            })
        else:
            nx, ny = valid_juncs_map.get(raw_nid, (0.0, 0.0))
            prev_same_nid = by_nid_pool.get(raw_nid)
            dist_val = 0.0
            raw_dist_v = row.get("distance_m")
            if prev_same_nid and _is_finite(raw_dist_v):
                dist_val = round(float(raw_dist_v), 2)
            synced.append({
                "name": fname,
                "amenity_type": atype,
                "node_id": raw_nid,
                "distance_m": dist_val,
                "x_utm": round(float(nx), 3),
                "y_utm": round(float(ny), 3),
                "source": "User_Verified_Critical_Facilities",
            })

    crit_node_ids = sorted({str(item["node_id"]) for item in synced if item.get("node_id")}, key=_natural_node_sort_key)
    if not synced:
        prov_src = "No_Critical_Facilities_In_Study_Area"
    elif has_user_edits:
        prov_src = "User_Verified_Critical_Facilities"
    else:
        prov_src = (
            existing_source_label
            if existing_source_label and existing_source_label != "No_Critical_Facilities_In_Study_Area"
            else "User_Verified_Critical_Facilities"
        )
    prov = {
        "source": prov_src,
        "count": len(synced),
        "snapped_node_ids": crit_node_ids,
        "timestamp_utc": _utc_now_iso(),
    }
    return synced, crit_node_ids, prov
