"""Shared low-level numeric and timestamp guards for WDS_Package_v2.spatial."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

USER_AGENT = "UrbanWaterCycleStudio/2.0 (https://github.com/urban-water-cycle-studio)"


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or val is None:
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


_is_finite = _is_finite_number


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
