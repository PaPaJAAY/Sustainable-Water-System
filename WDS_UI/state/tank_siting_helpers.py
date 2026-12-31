"""Optimal tank siting advisor, manual tank coordinate validation & upstream source offset."""
from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

from hydraulics.sizing import select_optimal_tank_site_from_siting  # noqa: F401
from spatial.dem import _extract_dem_points_and_bbox


def validate_manual_tank_coordinates(
    tank_x: Any,
    tank_y: Any,
    model: Optional[Dict[str, Any]] = None,
    dem_path_str: Optional[str] = None,
    auto_acq_result: Optional[Dict[str, Any]] = None,
    bbox_tolerance_m: float = 5.0,
) -> Dict[str, Any]:
    """Validate manual UTM tank coordinates (non-zero and inside the projected network/DEM bounding box)."""
    try:
        xv = float(tank_x)
        yv = float(tank_y)
    except (TypeError, ValueError):
        return {
            "valid": False,
            "error": (
                "Manual tank coordinates must be finite projected UTM numbers (Easting X, Northing Y). "
                "Enter valid coordinates or enable 'Auto-select optimal high-ground tank site from Reservoir Siting Advisor'."
            ),
            "bbox": None,
        }

    if not (math.isfinite(xv) and math.isfinite(yv)):
        return {
            "valid": False,
            "error": "Manual tank coordinates contain NaN/Inf. Enter finite UTM coordinates or enable automatic site selection.",
            "bbox": None,
        }

    if (abs(xv) < 1e-6 and abs(yv) < 1e-6) or abs(xv) < 1e-6:
        return {
            "valid": False,
            "error": (
                f"Invalid placeholder manual tank coordinates ({xv:.2f}, {yv:.2f}). "
                "Enter valid non-zero projected UTM coordinates inside the study area, or enable "
                "'Auto-select optimal high-ground tank site from Reservoir Siting Advisor'."
            ),
            "bbox": None,
        }

    _, bbox = _extract_dem_points_and_bbox(model=model, dem_path_str=dem_path_str, auto_acq_result=auto_acq_result)
    if bbox is not None:
        min_x, min_y, max_x, max_y = bbox
        tol = max(float(bbox_tolerance_m), 0.0)
        if not (min_x - tol <= xv <= max_x + tol and min_y - tol <= yv <= max_y + tol):
            return {
                "valid": False,
                "error": (
                    f"Manual tank site ({xv:.2f}, {yv:.2f}) falls outside the projected UTM network/DEM bounding box "
                    f"X=[{min_x:.1f}, {max_x:.1f}] m, Y=[{min_y:.1f}, {max_y:.1f}] m. "
                    "Enter coordinates within the DEM extent or enable 'Auto-select optimal high-ground tank site from Reservoir Siting Advisor'."
                ),
                "bbox": bbox,
            }

    return {"valid": True, "error": "", "bbox": bbox}


def _compute_upstream_source_offset(
    hi_node: Dict[str, Any],
    nodes_dict: Dict[str, Dict[str, Any]],
    offset_m: float = 20.0,
    dem_tif_path: Optional[str] = None,
    target_epsg: Optional[str] = None,
) -> Tuple[float, float, float]:
    """Offset reservoir R1 along the upstream outward bearing from the highest junction so L(P_FEED) > 0."""
    from spatial.intake_workflow import compute_upstream_source_offset

    return compute_upstream_source_offset(
        hi_node=hi_node,
        nodes_dict=nodes_dict,
        offset_m=offset_m,
        dem_tif_path=dem_tif_path,
        target_epsg=target_epsg,
    )
