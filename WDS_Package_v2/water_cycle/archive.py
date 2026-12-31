"""Typed RunArchive discovery, artifact loading & canonical KMZ/ZIP deliverables packaging."""
from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Union

import kmz_exporter
from project_config import MODE_DRAINAGE_ONLY, MODE_FULL_CYCLE, MODE_WDS_ONLY


def slugify_project_name(name: str) -> str:
    """Normalize a project or municipality name into a filesystem-safe slug."""
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (name or "city").strip().lower()).strip("_")
    return slug or "wds_project"


def discover_completed_runs(runs_root: Union[str, Path]) -> List[Path]:
    """List completed Module A, Module B, or integrated run folders sorted newest-first."""
    root = Path(runs_root)
    if not root.exists():
        return []
    runs: List[Path] = []
    for p in root.iterdir():
        if p.is_dir() and not p.name.startswith("_"):
            if (
                (p / "master_summary.json").exists()
                or (p / "04_Report" / "qa_qc_summary.json").exists()
                or (p / "02_Report" / "drainage_summary.json").exists()
            ):
                runs.append(p)
    runs.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    return runs


@dataclass(frozen=True)
class RunArchive:
    """Typed archive view over a completed Mode 1, Mode 2, or Mode 3 simulation folder."""

    run_dir: Optional[Path]
    master_data: Optional[Dict[str, Any]]
    master_json_path: Optional[Path]
    qa_data: Optional[Dict[str, Any]]
    qa_json_path: Optional[Path]
    wds_run_dir: Optional[Path]
    drain_data: Optional[Dict[str, Any]]
    drain_json_path: Optional[Path]
    drain_run_dir: Optional[Path]
    project_info: Dict[str, Any]
    execution_mode: str

    @property
    def has_results(self) -> bool:
        return bool(self.qa_data or self.drain_data)

    @property
    def gis_inputs_dir(self) -> Optional[Path]:
        if self.run_dir is None:
            return None
        cand = self.run_dir / "gis_inputs"
        return cand if cand.exists() and cand.is_dir() else None

    @property
    def latest_mtime(self) -> float:
        stamps = [
            p.stat().st_mtime
            for p in (self.master_json_path, self.qa_json_path, self.drain_json_path)
            if p is not None and p.exists()
        ]
        return max(stamps) if stamps else 0.0


def _resolve_module_summary(
    active_run_dir: Path,
    mod_meta: Optional[Mapping[str, Any]],
    *,
    summary_key: str,
    rel_candidates: Tuple[str, ...],
) -> Tuple[Optional[Path], Optional[Path]]:
    if not isinstance(mod_meta, Mapping) or not mod_meta.get("enabled"):
        return None, None
    cand = Path(mod_meta[summary_key]) if mod_meta.get(summary_key) else None
    if cand is not None and cand.exists():
        run_d = Path(mod_meta["run_dir"]) if mod_meta.get("run_dir") else cand.parent.parent
        return cand, run_d
    for rel in rel_candidates:
        fb = active_run_dir / rel
        if fb.exists():
            return fb, fb.parent.parent
    return None, None


def load_run_archive(run_dir: Optional[Union[str, Path]]) -> RunArchive:
    """Load master, Module A QA/QC, and Module B drainage summary payloads into a typed RunArchive."""
    active_run_dir = Path(run_dir) if run_dir else None
    master_json_path = (active_run_dir / "master_summary.json") if active_run_dir else None
    master_data = (
        json.loads(master_json_path.read_text(encoding="utf-8"))
        if (master_json_path is not None and master_json_path.exists())
        else None
    )

    wds_run_dir: Optional[Path] = None
    qa_json_path: Optional[Path] = None
    drain_run_dir: Optional[Path] = None
    drain_json_path: Optional[Path] = None

    if master_data and active_run_dir is not None:
        qa_json_path, wds_run_dir = _resolve_module_summary(
            active_run_dir,
            master_data.get("module_a"),
            summary_key="qa_qc_summary_path",
            rel_candidates=("Module_A_WDS/04_Report/qa_qc_summary.json", "04_Report/qa_qc_summary.json"),
        )
        drain_json_path, drain_run_dir = _resolve_module_summary(
            active_run_dir,
            master_data.get("module_b"),
            summary_key="drainage_summary_path",
            rel_candidates=("Module_B_Drainage/02_Report/drainage_summary.json", "02_Report/drainage_summary.json"),
        )
    elif active_run_dir is not None:
        cand_a = active_run_dir / "04_Report" / "qa_qc_summary.json"
        cand_b = active_run_dir / "02_Report" / "drainage_summary.json"
        if cand_a.exists():
            qa_json_path = cand_a
            wds_run_dir = active_run_dir
        if cand_b.exists():
            drain_json_path = cand_b
            drain_run_dir = active_run_dir

    qa_data = json.loads(qa_json_path.read_text(encoding="utf-8")) if qa_json_path else None
    drain_data = json.loads(drain_json_path.read_text(encoding="utf-8")) if drain_json_path else None
    proj_info = dict((master_data or qa_data or drain_data or {}).get("project") or {})
    run_mode_lbl = str(
        (master_data or {}).get("execution_mode")
        or (MODE_FULL_CYCLE if (qa_data and drain_data) else (MODE_WDS_ONLY if qa_data else (MODE_DRAINAGE_ONLY if drain_data else "")))
    )

    return RunArchive(
        run_dir=active_run_dir,
        master_data=master_data,
        master_json_path=master_json_path,
        qa_data=qa_data,
        qa_json_path=qa_json_path,
        wds_run_dir=wds_run_dir,
        drain_data=drain_data,
        drain_json_path=drain_json_path,
        drain_run_dir=drain_run_dir,
        project_info=proj_info,
        execution_mode=run_mode_lbl,
    )


def collect_run_deliverables(
    archive: RunArchive,
    *,
    kmz_builder: Optional[Callable[[Path, float], Tuple[bytes, str, Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Collect individual deliverable paths, canonical Google Earth KMZ bytes & unified ZIP archive."""
    all_bundle_files: List[Tuple[str, Path]] = []
    if archive.master_json_path and archive.master_json_path.exists():
        all_bundle_files.append(("master_summary.json", archive.master_json_path))

    mod_a_downloads: List[Tuple[str, Path, str, str]] = []
    if archive.qa_data and archive.wds_run_dir:
        rep_dir = archive.wds_run_dir / "04_Report"
        ep_dir = archive.wds_run_dir / "01_EPANET_Models"
        sw_dir = archive.wds_run_dir / "02_SWMM_Verification"
        fig_dir = archive.wds_run_dir / "03_Figures"
        mod_a_specs = [
            (rep_dir / "WDS_Technical_Report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
            (rep_dir / "WDS_Technical_Report.md", "text/markdown", "markdown"),
            (rep_dir / "WDS_Hydraulic_Audit.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "excel"),
            (archive.qa_json_path, "application/json", "json"),
        ]
        for p_w, mime_w, kind_w in mod_a_specs:
            if p_w and p_w.exists():
                all_bundle_files.append((f"Module_A_WDS/{p_w.name}", p_w))
                mod_a_downloads.append((f"dl_a_{p_w.name}", p_w, mime_w, kind_w))
        for inp_p in (
            ep_dir / "Baseline.inp",
            ep_dir / "Remediated_Peak.inp",
            ep_dir / "Remediated_Min.inp",
            ep_dir / "Remediated_EPS.inp",
            sw_dir / "SWMM_Verification.inp",
        ):
            if inp_p.exists():
                all_bundle_files.append((f"Module_A_WDS/models/{inp_p.name}", inp_p))
        for png_p in sorted(fig_dir.glob("*.png")) if fig_dir.exists() else []:
            all_bundle_files.append((f"Module_A_WDS/figures/{png_p.name}", png_p))

    mod_b_downloads: List[Tuple[str, Path, str, str]] = []
    if archive.drain_data and archive.drain_run_dir:
        drep_dir = archive.drain_run_dir / "02_Report"
        dsw_dir = archive.drain_run_dir / "01_SWMM_Model"
        mod_b_specs = [
            (drep_dir / "Drainage_Report.md", "text/markdown", "markdown"),
            (drep_dir / "Drainage_Audit.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "excel"),
            (dsw_dir / "Drainage_SWMM.inp", "text/plain", "inp"),
            (archive.drain_json_path, "application/json", "json"),
        ]
        for p_b, mime_b, kind_b in mod_b_specs:
            if p_b and p_b.exists():
                all_bundle_files.append((f"Module_B_Drainage/{p_b.name}", p_b))
                mod_b_downloads.append((f"dl_b_{p_b.name}", p_b, mime_b, kind_b))
        trunk_png_dl = drep_dir / "01_trunk_sewer_longitudinal_profile.png"
        if trunk_png_dl.exists():
            all_bundle_files.append((f"Module_B_Drainage/figures/{trunk_png_dl.name}", trunk_png_dl))

    gis_inputs_downloads: List[Tuple[str, Path, str, str]] = []
    if archive.gis_inputs_dir is not None:
        for gfile in sorted(archive.gis_inputs_dir.iterdir()):
            if gfile.is_file():
                all_bundle_files.append((f"gis_inputs/{gfile.name}", gfile))
                mime_g = "application/json" if gfile.suffix.lower() == ".json" else "image/tiff"
                kind_g = "json" if gfile.suffix.lower() == ".json" else "geotiff"
                gis_inputs_downloads.append((f"dl_gis_{gfile.name}", gfile, mime_g, kind_g))

    muni_slug = slugify_project_name(str(archive.project_info.get("municipality") or "urban_water"))
    kmz_bytes: Optional[bytes] = None
    kmz_filename = f"{muni_slug}_WDS_Network.kmz"
    kmz_summary: Optional[Dict[str, Any]] = None
    kmz_error: Optional[str] = None
    if archive.run_dir and archive.run_dir.exists():
        try:
            if kmz_builder is not None:
                kmz_bytes, kmz_filename, kmz_summary = kmz_builder(archive.run_dir, archive.latest_mtime)
            else:
                kmz_bytes, kmz_filename, kmz_summary = kmz_exporter.build_run_kmz_bytes(archive.run_dir)
        except Exception as exc:
            kmz_error = str(exc)

    zip_bytes: Optional[bytes] = None
    if all_bundle_files or kmz_bytes is not None:
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for arcname, fpath in all_bundle_files:
                zf.write(fpath, arcname=arcname)
            if kmz_bytes is not None:
                zf.writestr(kmz_filename, kmz_bytes)
        zip_bytes = zip_buf.getvalue()

    return {
        "mod_a_downloads": mod_a_downloads,
        "mod_b_downloads": mod_b_downloads,
        "gis_inputs_downloads": gis_inputs_downloads,
        "kmz_bytes": kmz_bytes,
        "kmz_filename": kmz_filename,
        "kmz_summary": kmz_summary,
        "kmz_error": kmz_error,
        "zip_bytes": zip_bytes,
        "zip_filename": f"{muni_slug}_complete_deliverables.zip",
    }
