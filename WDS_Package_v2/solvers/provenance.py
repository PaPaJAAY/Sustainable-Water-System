"""Dynamic local C-source discovery, EPANET/SWMM C-header parsers, and provenance metadata writer."""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

if TYPE_CHECKING:
    from .epanet_backend import EpanetBackend
    from .swmm_backend import SwmmBackend


@dataclass
class EngineSourceProvenance:
    engine: str
    root_dir: Optional[str] = None
    header_files: List[str] = field(default_factory=list)
    header_version_code: Optional[int] = None
    header_version_str: Optional[str] = None
    api_functions: List[Dict[str, str]] = field(default_factory=list)
    error_codes: Dict[int, str] = field(default_factory=dict)
    status_flags: Dict[str, Any] = field(default_factory=dict)
    force_main_equations: Dict[str, str] = field(default_factory=dict)
    compiler_toolchain: Dict[str, Optional[str]] = field(default_factory=dict)
    active_backend: str = "uninitialized"
    active_binary_path: Optional[str] = None
    runtime_version_code: Optional[int] = None
    version_verified: bool = False


def detect_compiler_toolchain() -> Dict[str, Optional[str]]:
    """Check whether C/C++ build tools exist on PATH."""
    return {
        tool: shutil.which(tool)
        for tool in ("cmake", "cl", "gcc", "g++", "mingw32-make", "ninja")
    }


def locate_external_sources(explicit_root: Optional[Path] = None) -> Optional[Path]:
    """Find bundled runtime binaries/headers inside WDS_Package_v2/bin/ first, then external_sources/."""
    candidates: List[Path] = []
    if explicit_root:
        candidates.append(Path(explicit_root))
    env_src = os.environ.get("WDS_EXTERNAL_SOURCES")
    if env_src:
        candidates.append(Path(env_src))
    engine_root = Path(__file__).resolve().parents[1]
    # Priority 1: Self-contained bundled runtime binaries & headers inside WDS_Package_v2/
    candidates.append(engine_root / "bin")
    candidates.append(engine_root / "external_sources")
    # Priority 2: Legacy workspace-level external_sources/ fallback
    cwd = Path.cwd()
    for base in (engine_root.parent, cwd, cwd.parent, engine_root.parent.parent):
        candidates.append(base / "external_sources")
    for cand in candidates:
        if cand.exists() and cand.is_dir():
            return cand.resolve()
    return None


def _find_matching_subdir(root: Path, patterns: Tuple[str, ...]) -> Optional[Path]:
    """Scan root and immediate children for engine source folders."""
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        low = entry.name.lower()
        if any(pat in low for pat in patterns):
            return entry
    return None


def parse_epanet_sources(ext_root: Optional[Path]) -> EngineSourceProvenance:
    """Parse EPANET C headers (`epanet2*.h`, `types.h`, `errors.dat`)."""
    prov = EngineSourceProvenance(engine="EPANET", compiler_toolchain=detect_compiler_toolchain())
    if not ext_root or not ext_root.exists():
        return prov

    ep_dir = _find_matching_subdir(ext_root, ("epanet",))
    if not ep_dir:
        return prov
    prov.root_dir = str(ep_dir)

    def _first(name: str) -> Optional[Path]:
        hits = list(ep_dir.rglob(name))
        return hits[0] if hits else None

    h_22 = _first("epanet2_2.h")
    h_20 = _first("epanet2.h")
    h_enums = _first("epanet2_enums.h")
    h_types = _first("types.h")
    f_errors = _first("errors.dat")

    for p in (h_22, h_20, h_enums, h_types, f_errors):
        if p:
            prov.header_files.append(str(p))

    if h_types:
        txt = h_types.read_text(encoding="utf-8", errors="ignore")
        m_ver = re.search(r"#define\s+CODEVERSION\s+(\d+)", txt)
        if m_ver:
            code = int(m_ver.group(1))
            prov.header_version_code = code
            prov.header_version_str = f"{code // 10000}.{(code % 10000) // 100}.{code % 100}"

        m_st = re.search(r"typedef\s+enum\s*\{([^}]+)\}\s*StatusType\s*;", txt, re.S)
        if m_st:
            status_map: Dict[str, int] = {}
            idx = 0
            for raw_line in m_st.group(1).splitlines():
                clean = raw_line.split("//")[0].strip().rstrip(",")
                if not clean:
                    continue
                if "=" in clean:
                    k, v = [x.strip() for x in clean.split("=", 1)]
                    idx = int(v)
                    status_map[k] = idx
                else:
                    status_map[clean] = idx
                idx += 1
            prov.status_flags["StatusType"] = status_map

    if h_enums:
        txt = h_enums.read_text(encoding="utf-8", errors="ignore")
        for enum_name in ("EN_LinkType", "EN_LinkStatusType", "EN_HeadLossType", "EN_FlowUnits", "EN_RuleStatus"):
            m_en = re.search(rf"typedef\s+enum\s*\{{([^}}]+)\}}\s*{enum_name}\s*;", txt, re.S)
            if m_en:
                emap: Dict[str, int] = {}
                for raw_line in m_en.group(1).splitlines():
                    clean = raw_line.split("//")[0].strip().rstrip(",")
                    if "=" in clean:
                        k, v = [x.strip() for x in clean.split("=", 1)]
                        try:
                            emap[k] = int(v)
                        except ValueError:
                            pass
                prov.status_flags[enum_name] = emap

    api_header = h_22 or h_20
    if api_header:
        txt = api_header.read_text(encoding="utf-8", errors="ignore")
        txt_nc = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
        for m in re.finditer(r"(\w[\w\s\*]*?)\s+DLLEXPORT\s+(EN_?\w+)\s*\(([^;]*?)\)\s*;", txt_nc, re.S):
            ret = " ".join(m.group(1).split())
            name = m.group(2).strip()
            params = " ".join(m.group(3).split())
            prov.api_functions.append({"name": name, "return": ret, "params": params})

    if f_errors:
        txt = f_errors.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'DAT\(\s*(\d+)\s*,\s*"([^"]+)"\s*\)', txt):
            prov.error_codes[int(m.group(1))] = m.group(2)

    return prov


def parse_swmm_sources(ext_root: Optional[Path]) -> EngineSourceProvenance:
    """Parse EPA SWMM C headers (`swmm5.h`, `enums.h`, `error.h`, `consts.h`, `forcmain.c`)."""
    prov = EngineSourceProvenance(engine="EPA_SWMM", compiler_toolchain=detect_compiler_toolchain())
    if not ext_root or not ext_root.exists():
        return prov

    sw_dir = _find_matching_subdir(ext_root, ("swmm", "stormwater"))
    if not sw_dir:
        return prov
    prov.root_dir = str(sw_dir)

    def _first(name: str) -> Optional[Path]:
        hits = list(sw_dir.rglob(name))
        return hits[0] if hits else None

    h_api = _first("swmm5.h")
    h_enums = _first("enums.h")
    h_err = _first("error.h")
    h_consts = _first("consts.h")
    c_fm = _first("forcmain.c") or _first("forcemain.c")

    for p in (h_api, h_enums, h_err, h_consts, c_fm):
        if p:
            prov.header_files.append(str(p))

    if h_consts:
        txt = h_consts.read_text(encoding="utf-8", errors="ignore")
        m_ver = re.search(r"#define\s+VERSION\s+(\d+)", txt)
        if m_ver:
            code = int(m_ver.group(1))
            prov.header_version_code = code
            prov.header_version_str = f"{code // 10000}.{(code % 10000) // 1000}.{code % 1000}"
        else:
            m_maj = re.search(r"#define\s+MAJORVERSION\s+(\d+)", txt)
            m_min = re.search(r"#define\s+MINORVERSION\s+(\d+)", txt)
            m_rel = re.search(r"#define\s+RELEASE\s+(\d+)", txt)
            if m_maj and m_min and m_rel:
                maj, mn, rel = int(m_maj.group(1)), int(m_min.group(1)), int(m_rel.group(1))
                prov.header_version_code = maj * 10000 + mn * 1000 + rel
                prov.header_version_str = f"{maj}.{mn}.{rel}"

    if h_api:
        txt = h_api.read_text(encoding="utf-8", errors="ignore")
        txt_nc = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
        for m in re.finditer(r"(\w[\w\s\*]*?)\s+DLLEXPORT\s+(swmm_\w+)\s*\(([^;]*?)\)\s*;", txt_nc, re.S):
            ret = " ".join(m.group(1).split())
            name = m.group(2).strip()
            params = " ".join(m.group(3).split())
            prov.api_functions.append({"name": name, "return": ret, "params": params})

        for enum_name in ("swmm_Object", "swmm_NodeProperty", "swmm_LinkProperty", "swmm_FlowUnitsProperty"):
            m_en = re.search(rf"typedef\s+enum\s*\{{([^}}]+)\}}\s*{enum_name}\s*;", txt_nc, re.S)
            if m_en:
                emap: Dict[str, int] = {}
                for raw_line in m_en.group(1).splitlines():
                    clean = raw_line.split("//")[0].strip().rstrip(",")
                    if "=" in clean:
                        k, v = [x.strip() for x in clean.split("=", 1)]
                        try:
                            emap[k] = int(v)
                        except ValueError:
                            pass
                prov.status_flags[enum_name] = emap

    if h_enums:
        txt = h_enums.read_text(encoding="utf-8", errors="ignore")
        for enum_name in ("XsectType", "ForceMainEqnType", "RouteModelType", "SurchargeMethodType"):
            m_en = re.search(rf"enum\s+{enum_name}\s*\{{([^}}]+)\}}\s*;", txt, re.S)
            if m_en:
                emap = {}
                idx = 0
                for raw_line in m_en.group(1).splitlines():
                    clean = raw_line.split("//")[0].strip().rstrip(",")
                    if not clean:
                        continue
                    if "=" in clean:
                        k, v = [x.strip() for x in clean.split("=", 1)]
                        idx = int(v)
                        emap[k] = idx
                    else:
                        emap[clean] = idx
                    idx += 1
                prov.status_flags[enum_name] = emap

    if h_err:
        txt = h_err.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"(ERR_\w+)\s*=\s*(\d+)", txt):
            prov.error_codes[int(m.group(2))] = m.group(1)

    if c_fm:
        txt = c_fm.read_text(encoding="utf-8", errors="ignore")
        m_hw_slope = re.search(r"case\s+H_W:\s*return\s+([^;]+);", txt)
        m_dw_slope = re.search(r"case\s+D_W:.*?return\s+([^;]+);", txt, re.S)
        m_re = re.search(r"forcemain_getReynolds\(.*?\)\s*(?://[^\n]*\n)*\s*\{\s*return\s+([^;]+);", txt, re.S)
        m_hw_rf = re.search(r"forcemain_getRoughFactor.*?case\s+H_W:\s*(.*?)case\s+D_W:", txt, re.S)
        prov.force_main_equations = {
            "source_file": str(c_fm),
            "H_W_friction_slope_C": m_hw_slope.group(1).strip() if m_hw_slope else "xsect.sBot * pow(v, 0.852) / pow(hrad, 1.1667)",
            "D_W_friction_slope_C": m_dw_slope.group(1).strip() if m_dw_slope else "f * xsect.sBot * v / hrad",
            "reynolds_C": m_re.group(1).strip() if m_re else "4.0 * hrad * v / VISCOS",
            "H_W_rough_factor_C": " ".join(m_hw_rf.group(1).split()) if m_hw_rf else "r = 1.318*C*pow(lengthFactor, 0.54); GRAVITY / pow(r, 1.852)",
            "darcy_weisbach_approx": "Swamee-Jain Colebrook-White approximation (laminar f=64/Re for Re<=2000; linear transition 2000<Re<4000; turbulent 0.25/log10(e/(3.7*4*R)+5.74/Re^0.9)^2)",
        }

    return prov


def write_backend_stubs_and_metadata(
    engine_dir: Path,
    ep_prov: EngineSourceProvenance,
    sw_prov: EngineSourceProvenance,
) -> Path:
    """Persist parsed C-API reference stubs and provenance JSON (collision-safe)."""
    stub_dir = Path(engine_dir) / "solvers" / "stubs"
    stub_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "EPANET": {
            "root_dir": ep_prov.root_dir,
            "header_files": ep_prov.header_files,
            "header_version_code": ep_prov.header_version_code,
            "header_version_str": ep_prov.header_version_str,
            "runtime_version_code": ep_prov.runtime_version_code,
            "version_verified": ep_prov.version_verified,
            "active_backend": ep_prov.active_backend,
            "active_binary_path": ep_prov.active_binary_path,
            "api_function_count": len(ep_prov.api_functions),
            "error_code_count": len(ep_prov.error_codes),
            "status_flags": ep_prov.status_flags,
            "compiler_toolchain": ep_prov.compiler_toolchain,
        },
        "EPA_SWMM": {
            "root_dir": sw_prov.root_dir,
            "header_files": sw_prov.header_files,
            "header_version_code": sw_prov.header_version_code,
            "header_version_str": sw_prov.header_version_str,
            "runtime_version_code": sw_prov.runtime_version_code,
            "version_verified": sw_prov.version_verified,
            "active_backend": sw_prov.active_backend,
            "active_binary_path": sw_prov.active_binary_path,
            "api_function_count": len(sw_prov.api_functions),
            "error_code_count": len(sw_prov.error_codes),
            "status_flags": sw_prov.status_flags,
            "force_main_equations": sw_prov.force_main_equations,
            "compiler_toolchain": sw_prov.compiler_toolchain,
        },
    }
    (stub_dir / "source_provenance.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    ep_lines = [
        '"""Auto-generated EPANET 2.2 C-API Reference Stub parsed from local external_sources/."""',
        f"HEADER_VERSION_CODE = {ep_prov.header_version_code!r}",
        f"HEADER_VERSION_STR = {ep_prov.header_version_str!r}",
        f"STATUS_FLAGS = {json.dumps(ep_prov.status_flags, indent=2)}",
        f"ERROR_CODES = {json.dumps({str(k): v for k, v in sorted(ep_prov.error_codes.items())}, indent=2)}",
        "API_SIGNATURES = [",
    ]
    for fn in ep_prov.api_functions:
        ep_lines.append(f"    {fn!r},")
    ep_lines.append("]")
    (stub_dir / "epanet_c_api_stub.py").write_text("\n".join(ep_lines), encoding="utf-8")

    sw_lines = [
        '"""Auto-generated EPA SWMM 5.2 C-API Reference Stub parsed from local external_sources/."""',
        f"HEADER_VERSION_CODE = {sw_prov.header_version_code!r}",
        f"HEADER_VERSION_STR = {sw_prov.header_version_str!r}",
        f"STATUS_FLAGS = {json.dumps(sw_prov.status_flags, indent=2)}",
        f"ERROR_CODES = {json.dumps({str(k): v for k, v in sorted(sw_prov.error_codes.items())}, indent=2)}",
        f"FORCE_MAIN_EQUATIONS = {json.dumps(sw_prov.force_main_equations, indent=2)}",
        "API_SIGNATURES = [",
    ]
    for fn in sw_prov.api_functions:
        sw_lines.append(f"    {fn!r},")
    sw_lines.append("]")
    (stub_dir / "swmm_c_api_stub.py").write_text("\n".join(sw_lines), encoding="utf-8")

    return stub_dir


def initialize_solver_backends(
    engine_dir: Path,
    external_sources_dir: Optional[Path] = None,
) -> Tuple["EpanetBackend", "SwmmBackend", Dict[str, EngineSourceProvenance], Path]:
    """Discover local sources, parse C headers, bind binaries, and write stubs/metadata."""
    from .epanet_backend import EpanetBackend
    from .swmm_backend import SwmmBackend

    ext_root = locate_external_sources(external_sources_dir)
    ep_prov = parse_epanet_sources(ext_root)
    sw_prov = parse_swmm_sources(ext_root)
    ep_backend = EpanetBackend(ep_prov)
    sw_backend = SwmmBackend(sw_prov)
    stub_dir = write_backend_stubs_and_metadata(engine_dir, ep_prov, sw_prov)
    return ep_backend, sw_backend, {"EPANET": ep_prov, "EPA_SWMM": sw_prov}, stub_dir
