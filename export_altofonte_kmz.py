"""
export_altofonte_kmz.py
=======================
Thin backwards-compatible shim delegating to the 100% location-agnostic
`WDS_Package_v2/kmz_exporter.py`. Preserves legacy test and caller imports.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_ENGINE_DIR = (_ROOT / "WDS_Package_v2").resolve()
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

from kmz_exporter import build_run_kmz_bytes, export_run_to_kmz

__all__ = ["build_run_kmz_bytes", "export_run_to_kmz"]
