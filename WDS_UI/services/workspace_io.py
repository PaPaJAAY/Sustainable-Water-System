"""WDS Studio workspace paths, execution modes, template loaders, uploads & completed run discovery."""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import streamlit as st
import yaml

UI_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = UI_DIR.parent
ENGINE_DIR = (WORKSPACE_ROOT / "WDS_Package_v2").resolve()
WORKSPACE_RUNS_DIR = (UI_DIR / "workspace_runs").resolve()
UPLOADS_DIR = (WORKSPACE_RUNS_DIR / "_uploads").resolve()
DEM_LIBRARY_DIR = (UI_DIR / "data" / "dem_library").resolve()

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

import kmz_exporter
import solver_backends
import water_cycle

MODE_FULL_CYCLE = "Mode 1: Full Integrated Water Cycle (A -> B)"
MODE_WDS_ONLY = "Mode 2: Pressurized WDS Only (Module A)"
MODE_DRAINAGE_ONLY = "Mode 3: Drainage Collector Only (Module B)"
EXECUTION_MODES = [MODE_FULL_CYCLE, MODE_WDS_ONLY, MODE_DRAINAGE_ONLY]

SPATIAL_MODE_AUTO = "Automatic Online Acquisition (OpenStreetMap + Open DEM)"
SPATIAL_MODE_MANUAL = "Manual GIS File Upload (GeoJSON / KML / CSV + GeoTIFF DEM)"

MAP_CLICK_TARGETS = [
    "Set Head Tank (T1)",
    "Set Spring / Water Source",
    "Set Drainage Outfall",
]


def _slugify(name: str) -> str:
    return water_cycle.slugify_project_name(name)


def _is_inside_dir(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


@st.cache_data(show_spinner=False)
def load_engine_config_template() -> Dict[str, Any]:
    tpl_path = ENGINE_DIR / "config_template.yaml"
    with open(tpl_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


@st.cache_data(show_spinner=False)
def load_drainage_config_template() -> Dict[str, Any]:
    tpl_path = ENGINE_DIR / "drainage" / "drainage_config_template.yaml"
    with open(tpl_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


@st.cache_data(show_spinner=False)
def probe_local_solver_sources() -> Dict[str, Any]:
    """Read-only probe of local external_sources/ headers without writing into WDS_Package_v2/."""
    info: Dict[str, Any] = {
        "found": False,
        "external_sources": None,
        "epanet_dir": None,
        "epanet_header_version": None,
        "swmm_dir": None,
        "swmm_header_version": None,
        "error": None,
    }
    try:
        ext_root = solver_backends.locate_external_sources()
        if not ext_root:
            info["error"] = "external_sources/ directory not found."
            return info
        ep_prov = solver_backends.parse_epanet_sources(ext_root)
        sw_prov = solver_backends.parse_swmm_sources(ext_root)
        info.update({
            "found": True,
            "external_sources": str(ext_root),
            "epanet_dir": ep_prov.root_dir,
            "epanet_header_version": ep_prov.header_version_code,
            "swmm_dir": sw_prov.root_dir,
            "swmm_header_version": sw_prov.header_version_code,
        })
    except Exception as exc:
        info["error"] = str(exc)
    return info


@st.cache_data(max_entries=16, show_spinner=False)
def _cached_build_run_kmz(run_dir_str: str, stamp: float) -> Tuple[bytes, str, Dict[str, Any]]:
    """Cached Google Earth (.kmz) builder keyed by run folder path and latest summary mtime."""
    _ = stamp
    return kmz_exporter.build_run_kmz_bytes(Path(run_dir_str))


def list_completed_runs() -> List[Path]:
    """List previously completed simulation run folders inside WDS_UI/workspace_runs/."""
    return water_cycle.discover_completed_runs(WORKSPACE_RUNS_DIR)


def save_uploaded_bytes(filename: str, data: bytes, session_tag: str) -> Path:
    dest_dir = UPLOADS_DIR / session_tag
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename).name
    dest = dest_dir / safe_name
    dest.write_bytes(data)
    return dest


def parse_uploaded_network(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Parse a legacy EPANET ASCII .inp (or ASCII .net); cleanly diagnose binary .net project files."""
    raw_bytes = path.read_bytes()
    if b"\x00" in raw_bytes[:1024]:
        return (
            None,
            f"'{path.name}' appears to be a binary EPANET GUI `.net` file. "
            "Export it as ASCII `.inp` in EPANET (`File -> Export -> Network...`) and upload the `.inp` file.",
        )
    try:
        model = solver_backends.parse_epanet_inp(path)
    except Exception as exc:
        return None, f"Failed to parse network file '{path.name}': {exc}"
    if not model.get("junctions") and not model.get("pipes"):
        return (
            None,
            f"'{path.name}' parsed with 0 junctions and 0 pipes. Ensure it is a valid ASCII EPANET `.inp` file.",
        )
    return model, None
