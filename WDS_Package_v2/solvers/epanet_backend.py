"""Source-validated EPANET 2.2 C-DLL / CLI backend wrapper."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .inp_io import parse_epanet_rpt, write_epanet_inp
from .provenance import EngineSourceProvenance

_EPANET_LEGACY_LOCK = threading.RLock()


class EpanetBackend:
    """Source-validated EPANET 2.2 solver using ctypes DLL or CLI fallback."""

    def __init__(self, prov: EngineSourceProvenance) -> None:
        self.prov = prov
        self._dll: Optional[ctypes.CDLL] = None
        self._cli_exe: Optional[str] = None
        self._bind_binary()

    def _find_epanet_dlls(self) -> List[Path]:
        candidates: List[Path] = []
        # 1. Self-contained bundled DLL inside WDS_Package_v2/bin/
        bundled_bin = Path(__file__).resolve().parents[1] / "bin"
        if bundled_bin.exists():
            for hit in bundled_bin.rglob("*epanet*.dll"):
                candidates.append(hit)
        # 2. Local compiled DLL inside resolved provenance root_dir
        if self.prov.root_dir:
            for hit in Path(self.prov.root_dir).rglob("*epanet*.dll"):
                if hit not in candidates:
                    candidates.append(hit)
        # 3. Precompiled x64 epanet22.dll inside site-packages (wntr / owa-epanet)
        for sp in list(sys.path):
            sp_p = Path(sp)
            if sp_p.exists() and sp_p.is_dir():
                for pat in (
                    "wntr/epanet/libepanet/windows-x64/epanet22.dll",
                    "wntr/epanet/libepanet/windows-x64/epanet2.dll",
                    "epanet/solver/epanet2.dll",
                ):
                    c = sp_p / pat
                    if c.exists():
                        candidates.append(c)
        # 4. System EPANET installation
        for sys_p in (
            Path(r"C:\Program Files\EPANET 2.2\epanet2.dll"),
            Path(r"C:\Program Files (x86)\EPANET 2.2\epanet2.dll"),
        ):
            if sys_p.exists():
                candidates.append(sys_p)
        return candidates

    def _bind_binary(self) -> None:
        for dll_path in self._find_epanet_dlls():
            try:
                lib = ctypes.WinDLL(str(dll_path)) if os.name == "nt" else ctypes.CDLL(str(dll_path))
                ver = ctypes.c_int(0)
                if hasattr(lib, "ENgetversion"):
                    lib.ENgetversion(ctypes.byref(ver))
                elif hasattr(lib, "EN_getversion"):
                    lib.EN_getversion(ctypes.byref(ver))
                self._dll = lib
                self.prov.active_backend = "ctypes_epanet22_dll"
                self.prov.active_binary_path = str(dll_path)
                self.prov.runtime_version_code = int(ver.value)
                self.prov.version_verified = (
                    self.prov.header_version_code is not None
                    and int(ver.value) == int(self.prov.header_version_code)
                )
                return
            except OSError:
                continue

        for exe in (
            r"C:\Program Files (x86)\EPANET 2.2\runepanet.exe",
            r"C:\Program Files\EPANET 2.2\runepanet.exe",
            shutil.which("runepanet.exe"),
            shutil.which("runepanet"),
        ):
            if exe and Path(exe).exists():
                self._cli_exe = str(exe)
                self.prov.active_backend = "epanet22_cli"
                self.prov.active_binary_path = self._cli_exe
                self.prov.runtime_version_code = None
                self.prov.version_verified = False
                return

        raise RuntimeError("No compatible EPANET 2.2 C DLL or CLI binary found.")

    def run_inp(self, inp_path: Path, rpt_path: Path) -> None:
        """Execute EPANET 2.2 on inp_path -> rpt_path."""
        if self._dll is not None:
            out_bin = str(rpt_path.with_suffix(".bin"))
            try:
                if hasattr(self._dll, "EN_createproject") and hasattr(self._dll, "EN_runproject"):
                    ph = ctypes.c_void_p()
                    err = self._dll.EN_createproject(ctypes.byref(ph))
                    if err != 0:
                        raise RuntimeError(f"EN_createproject error {err}: {self.prov.error_codes.get(err, '')}")
                    try:
                        err = self._dll.EN_runproject(
                            ph,
                            str(inp_path).encode("utf-8"),
                            str(rpt_path).encode("utf-8"),
                            out_bin.encode("utf-8"),
                            None,
                        )
                        if err > 100:
                            raise RuntimeError(f"EN_runproject error {err}: {self.prov.error_codes.get(err, '')}")
                    finally:
                        self._dll.EN_deleteproject(ph)
                elif hasattr(self._dll, "ENepanet"):
                    with _EPANET_LEGACY_LOCK:
                        err = self._dll.ENepanet(
                            str(inp_path).encode("utf-8"),
                            str(rpt_path).encode("utf-8"),
                            out_bin.encode("utf-8"),
                            None,
                        )
                        if err > 100:
                            raise RuntimeError(f"ENepanet error {err}: {self.prov.error_codes.get(err, '')}")
            finally:
                Path(out_bin).unlink(missing_ok=True)
            return

        assert self._cli_exe is not None
        proc = subprocess.run([self._cli_exe, str(inp_path), str(rpt_path)], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"EPANET CLI error on {inp_path.name}: {proc.stdout}\n{proc.stderr}")

    def solve_model(
        self,
        model: Dict[str, Any],
        work_dir: Optional[Path] = None,
        stem: str = "model",
        *,
        keep_files: bool = True,
    ) -> Dict[str, Any]:
        """Serialize model -> .inp, run EPANET 2.2, parse .rpt, and return structured results."""
        if keep_files and work_dir is not None:
            target_dir = Path(work_dir)
            target_dir.mkdir(parents=True, exist_ok=True)
            inp_path = target_dir / f"{stem}.inp"
            rpt_path = target_dir / f"{stem}.rpt"
            write_epanet_inp(model, inp_path)
            self.run_inp(inp_path, rpt_path)
            return {"parsed": parse_epanet_rpt(rpt_path), "inp_path": inp_path, "rpt_path": rpt_path}

        with tempfile.TemporaryDirectory(prefix="wds_epanet_") as td:
            target_dir = Path(td)
            inp_path = target_dir / f"{stem}.inp"
            rpt_path = target_dir / f"{stem}.rpt"
            write_epanet_inp(model, inp_path)
            self.run_inp(inp_path, rpt_path)
            return {"parsed": parse_epanet_rpt(rpt_path), "inp_path": None, "rpt_path": None}
