"""Altofonte (Palermo, Sicily, Italy) calibrated reference profile & Italian regulatory metadata."""
from __future__ import annotations

from .profile import (
    ALTOFONTE_DIURNAL_PATTERN_24H,
    ALTOFONTE_EXE3_SUBCATCHMENTS,
    ALTOFONTE_METADATA,
    build_altofonte_drainage_config,
    build_altofonte_transmission_config,
    build_altofonte_wds_config,
    resolve_altofonte_assets,
)

__all__ = [
    "ALTOFONTE_DIURNAL_PATTERN_24H",
    "ALTOFONTE_EXE3_SUBCATCHMENTS",
    "ALTOFONTE_METADATA",
    "build_altofonte_drainage_config",
    "build_altofonte_transmission_config",
    "build_altofonte_wds_config",
    "resolve_altofonte_assets",
]
