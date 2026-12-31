"""
qa_qc_auditor.py
================
Thin backwards-compatible facade delegating QA/QC compliance auditing to
`WDS_Package_v2/reporting/qa_qc.py`.
"""

from __future__ import annotations

from reporting.qa_qc import parse_epanet_rpt, parse_swmm_rpt_continuity, run_qa_qc_audit

__all__ = ["parse_epanet_rpt", "parse_swmm_rpt_continuity", "run_qa_qc_audit"]
