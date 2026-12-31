"""Frozen WdsRunBundle container consolidating reporting inputs and single-pass HGL profile."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional

from .profiles import build_wds_hgl_profile


@dataclass(frozen=True)
class WdsRunBundle:
    """Consolidated immutable bundle of verified Module A WDS outputs for reporting."""

    cfg: Dict[str, Any]
    sizing: Dict[str, Any]
    m_peak: Dict[str, Any]
    zones: List[Dict[str, Any]]
    prvs: List[Dict[str, Any]]
    zoning_audit: Dict[str, Any]
    ep_base: Dict[str, Any]
    ep_peak: Dict[str, Any]
    ep_min: Dict[str, Any]
    qa: Dict[str, Any]
    swmm_res: Dict[str, Any]
    provenance: Dict[str, Any]
    ep_eps: Optional[Dict[str, Any]] = None
    discretization_audit: Optional[Dict[str, Any]] = None
    n_minus_1_audit: Optional[Dict[str, Any]] = None
    baseline_comparison: Optional[Dict[str, Any]] = None
    wds_hgl_profile: Optional[Dict[str, Any]] = None

    @property
    def prv_ids(self) -> List[str]:
        """Return ordered list of PRV link IDs in this run."""
        return [str(p["id"]) for p in (self.prvs or [])]

    def with_hgl_profile(self) -> WdsRunBundle:
        """Return a bundle with `wds_hgl_profile` computed at most once."""
        if self.wds_hgl_profile is not None:
            return self
        hgl_prof = build_wds_hgl_profile(
            self.cfg,
            self.sizing,
            self.m_peak,
            self.prvs,
            self.ep_peak,
            self.ep_min,
        )
        return replace(self, wds_hgl_profile=hgl_prof)


__all__ = ["WdsRunBundle"]
