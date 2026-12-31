"""Headless typed Project Configuration models (WDS Configuration + Drainage Configuration)."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple, Union

import yaml


def _split_extra(mapping: Mapping[str, Any], known_keys: Iterable[str]) -> Dict[str, Any]:
    known = set(known_keys)
    return {
        str(k): copy.deepcopy(v)
        for k, v in mapping.items()
        if k not in known
    }


def _merge_extra(base: Dict[str, Any], extra: Mapping[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in extra.items():
        if k not in out:
            out[k] = copy.deepcopy(v)
    return out


def _opt_float(val: Any) -> Optional[float]:
    return None if val is None else float(val)


def _opt_int(val: Any) -> Optional[int]:
    return None if val is None else int(val)


def _opt_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    s = str(val)
    return s


@dataclass(frozen=True)
class ProjectMetadata:
    """Common municipality, projected CRS, and authorship metadata."""

    title: str = "Municipal Water Distribution System Design & Verification"
    municipality: str = "Target Municipality"
    crs_epsg: str = "EPSG:32633"
    author: str = "Water Resources Engineering Team"
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "ProjectMetadata":
        d = dict(data or {})
        return cls(
            title=str(d.get("title") or ""),
            municipality=str(d.get("municipality") or ""),
            crs_epsg=str(d.get("crs_epsg") or ""),
            author=str(d.get("author") or ""),
            extra=_split_extra(d, ("title", "municipality", "crs_epsg", "author")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "title": self.title,
                "municipality": self.municipality,
                "crs_epsg": self.crs_epsg,
                "author": self.author,
            },
            self.extra,
        )


@dataclass(frozen=True)
class DiscretizationConfig:
    """Topological reach-splitting and micro-stub merging rules."""

    enabled: bool = False
    max_reach_length_m: float = 200.0
    max_elevation_step_m: float = 10.0
    min_reach_length_m: float = 10.0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "DiscretizationConfig":
        d = dict(data or {})
        return cls(
            enabled=bool(d.get("enabled", False)),
            max_reach_length_m=float(d["max_reach_length_m"]) if d.get("max_reach_length_m") is not None else 200.0,
            max_elevation_step_m=float(d["max_elevation_step_m"]) if d.get("max_elevation_step_m") is not None else 10.0,
            min_reach_length_m=float(d["min_reach_length_m"]) if d.get("min_reach_length_m") is not None else 10.0,
            extra=_split_extra(d, ("enabled", "max_reach_length_m", "max_elevation_step_m", "min_reach_length_m")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "enabled": self.enabled,
                "max_reach_length_m": self.max_reach_length_m,
                "max_elevation_step_m": self.max_elevation_step_m,
                "min_reach_length_m": self.min_reach_length_m,
            },
            self.extra,
        )


@dataclass(frozen=True)
class DemographicsConfig:
    """Resident, floating, and 24-hour diurnal water demand specification."""

    resident_population: Optional[int] = None
    resident_per_capita_lpd: Optional[float] = None
    floating_population: int = 0
    floating_same_unit_demand: bool = True
    floating_per_capita_lpd: Optional[float] = None
    floating_allocation_mode: str = "uniform_proportional"
    floating_zone_nodes: Tuple[str, ...] = ()
    floating_manual_weights: Dict[str, Any] = field(default_factory=dict)
    population: Optional[int] = None
    per_capita_demand_lpd: Optional[float] = None
    peak_hourly_factor: Optional[float] = None
    min_hourly_factor: Optional[float] = None
    allow_uniform_demand_fallback: bool = False
    hourly_pattern_24h: Tuple[float, ...] = ()
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "DemographicsConfig":
        d = dict(data or {})
        pat = tuple(float(x) for x in (d.get("hourly_pattern_24h") or ()))
        z_nodes = tuple(str(x) for x in (d.get("floating_zone_nodes") or ()))
        return cls(
            resident_population=_opt_int(d.get("resident_population")),
            resident_per_capita_lpd=_opt_float(d.get("resident_per_capita_lpd")),
            floating_population=int(d.get("floating_population", 0) or 0),
            floating_same_unit_demand=bool(d.get("floating_same_unit_demand", True)),
            floating_per_capita_lpd=_opt_float(d.get("floating_per_capita_lpd")),
            floating_allocation_mode=str(d.get("floating_allocation_mode") or "uniform_proportional"),
            floating_zone_nodes=z_nodes,
            floating_manual_weights=copy.deepcopy(dict(d.get("floating_manual_weights") or {})),
            population=_opt_int(d.get("population")),
            per_capita_demand_lpd=_opt_float(d.get("per_capita_demand_lpd")),
            peak_hourly_factor=_opt_float(d.get("peak_hourly_factor")),
            min_hourly_factor=_opt_float(d.get("min_hourly_factor")),
            allow_uniform_demand_fallback=bool(d.get("allow_uniform_demand_fallback", False)),
            hourly_pattern_24h=pat,
            extra=_split_extra(
                d,
                (
                    "resident_population",
                    "resident_per_capita_lpd",
                    "floating_population",
                    "floating_same_unit_demand",
                    "floating_per_capita_lpd",
                    "floating_allocation_mode",
                    "floating_zone_nodes",
                    "floating_manual_weights",
                    "population",
                    "per_capita_demand_lpd",
                    "peak_hourly_factor",
                    "min_hourly_factor",
                    "allow_uniform_demand_fallback",
                    "hourly_pattern_24h",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if self.resident_population is not None:
            out["resident_population"] = self.resident_population
        if self.resident_per_capita_lpd is not None:
            out["resident_per_capita_lpd"] = self.resident_per_capita_lpd
        out["floating_population"] = self.floating_population
        out["floating_same_unit_demand"] = self.floating_same_unit_demand
        if self.floating_per_capita_lpd is not None:
            out["floating_per_capita_lpd"] = self.floating_per_capita_lpd
        out["floating_allocation_mode"] = self.floating_allocation_mode
        out["floating_zone_nodes"] = list(self.floating_zone_nodes)
        out["floating_manual_weights"] = copy.deepcopy(self.floating_manual_weights)
        if self.population is not None:
            out["population"] = self.population
        if self.per_capita_demand_lpd is not None:
            out["per_capita_demand_lpd"] = self.per_capita_demand_lpd
        if self.peak_hourly_factor is not None:
            out["peak_hourly_factor"] = self.peak_hourly_factor
        if self.min_hourly_factor is not None:
            out["min_hourly_factor"] = self.min_hourly_factor
        out["allow_uniform_demand_fallback"] = self.allow_uniform_demand_fallback
        out["hourly_pattern_24h"] = list(self.hourly_pattern_24h)
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class TopologyConfig:
    """Network input mode (GIS synthesis or legacy .inp) and discretization."""

    input_mode: str = "gis_synthesis"
    gis_synthesis: Optional[Dict[str, Any]] = None
    discretization: Optional[DiscretizationConfig] = None
    starter_inp: Optional[str] = None
    dem_elevations_csv: Optional[str] = None
    osm_lengths_csv: Optional[str] = None
    source_reservoir_id: Optional[str] = None
    tank_id: str = "T1"
    inflow_node_id: str = "INFLOW_NODE"
    primary_feed_pipe_id: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "TopologyConfig":
        d = dict(data or {})
        gis_raw = d.get("gis_synthesis")
        disc_raw = d.get("discretization")
        return cls(
            input_mode=str(d.get("input_mode") or "gis_synthesis"),
            gis_synthesis=copy.deepcopy(dict(gis_raw)) if isinstance(gis_raw, Mapping) else None,
            discretization=DiscretizationConfig.from_dict(disc_raw) if isinstance(disc_raw, Mapping) else None,
            starter_inp=_opt_str(d.get("starter_inp")),
            dem_elevations_csv=_opt_str(d.get("dem_elevations_csv")),
            osm_lengths_csv=_opt_str(d.get("osm_lengths_csv")),
            source_reservoir_id=_opt_str(d.get("source_reservoir_id")),
            tank_id=str(d.get("tank_id") or "T1"),
            inflow_node_id=str(d.get("inflow_node_id") or "INFLOW_NODE"),
            primary_feed_pipe_id=_opt_str(d.get("primary_feed_pipe_id")),
            extra=_split_extra(
                d,
                (
                    "input_mode",
                    "gis_synthesis",
                    "discretization",
                    "starter_inp",
                    "dem_elevations_csv",
                    "osm_lengths_csv",
                    "source_reservoir_id",
                    "tank_id",
                    "inflow_node_id",
                    "primary_feed_pipe_id",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "input_mode": self.input_mode,
            "gis_synthesis": copy.deepcopy(self.gis_synthesis),
            "discretization": self.discretization.to_dict() if self.discretization is not None else None,
            "starter_inp": self.starter_inp,
            "dem_elevations_csv": self.dem_elevations_csv,
            "osm_lengths_csv": self.osm_lengths_csv,
            "source_reservoir_id": self.source_reservoir_id,
            "tank_id": self.tank_id,
            "inflow_node_id": self.inflow_node_id,
            "primary_feed_pipe_id": self.primary_feed_pipe_id,
        }
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class TwoTankSupplyConfig:
    """Optional Spring Tank -> Adduction Pipe -> Head Tank configuration."""

    enabled: bool = False
    spring_tank_id: str = "T_SPRING"
    head_tank_id: str = "T_HEAD"
    adduction_pipe_id: str = "P_ADDUCTION"
    spring_x: Optional[float] = None
    spring_y: Optional[float] = None
    spring_elev_m: Optional[float] = None
    spring_water_depth_m: float = 1.5
    adduction_target_velocity_mps: float = 1.0
    adduction_length_m: Optional[float] = None
    adduction_vertices: Tuple[Tuple[float, ...], ...] = ()
    adduction_minor_loss_k: float = 2.0
    adduction_roughness: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "TwoTankSupplyConfig":
        d = dict(data or {})
        verts = tuple(tuple(float(c) for c in pt) for pt in (d.get("adduction_vertices") or ()))
        return cls(
            enabled=bool(d.get("enabled", False)),
            spring_tank_id=str(d.get("spring_tank_id") or "T_SPRING"),
            head_tank_id=str(d.get("head_tank_id") or "T_HEAD"),
            adduction_pipe_id=str(d.get("adduction_pipe_id") or "P_ADDUCTION"),
            spring_x=_opt_float(d.get("spring_x")),
            spring_y=_opt_float(d.get("spring_y")),
            spring_elev_m=_opt_float(d.get("spring_elev_m")),
            spring_water_depth_m=float(d["spring_water_depth_m"]) if d.get("spring_water_depth_m") is not None else 1.5,
            adduction_target_velocity_mps=float(d["adduction_target_velocity_mps"]) if d.get("adduction_target_velocity_mps") is not None else 1.0,
            adduction_length_m=_opt_float(d.get("adduction_length_m")),
            adduction_vertices=verts,
            adduction_minor_loss_k=float(d["adduction_minor_loss_k"]) if d.get("adduction_minor_loss_k") is not None else 2.0,
            adduction_roughness=_opt_float(d.get("adduction_roughness")),
            extra=_split_extra(
                d,
                (
                    "enabled",
                    "spring_tank_id",
                    "head_tank_id",
                    "adduction_pipe_id",
                    "spring_x",
                    "spring_y",
                    "spring_elev_m",
                    "spring_water_depth_m",
                    "adduction_target_velocity_mps",
                    "adduction_length_m",
                    "adduction_vertices",
                    "adduction_minor_loss_k",
                    "adduction_roughness",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "enabled": self.enabled,
            "spring_tank_id": self.spring_tank_id,
            "head_tank_id": self.head_tank_id,
            "adduction_pipe_id": self.adduction_pipe_id,
            "spring_x": self.spring_x,
            "spring_y": self.spring_y,
            "spring_elev_m": self.spring_elev_m,
            "spring_water_depth_m": self.spring_water_depth_m,
            "adduction_target_velocity_mps": self.adduction_target_velocity_mps,
            "adduction_minor_loss_k": self.adduction_minor_loss_k,
        }
        if self.adduction_length_m is not None:
            out["adduction_length_m"] = self.adduction_length_m
        if self.adduction_vertices:
            out["adduction_vertices"] = [list(v) for v in self.adduction_vertices]
        if self.adduction_roughness is not None:
            out["adduction_roughness"] = self.adduction_roughness
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class FirefightingConfig:
    """Firefighting reserve specification."""

    n_hydrants: int = 2
    flow_per_hydrant_lps: float = 15.0
    combined_flow: bool = False
    duration_hours: float = 2.0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "FirefightingConfig":
        d = dict(data or {})
        return cls(
            n_hydrants=int(d.get("n_hydrants", 2)),
            flow_per_hydrant_lps=float(d.get("flow_per_hydrant_lps", 15.0)),
            combined_flow=bool(d.get("combined_flow", False)),
            duration_hours=float(d.get("duration_hours", 2.0)),
            extra=_split_extra(d, ("n_hydrants", "flow_per_hydrant_lps", "combined_flow", "duration_hours")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "n_hydrants": self.n_hydrants,
                "flow_per_hydrant_lps": self.flow_per_hydrant_lps,
                "combined_flow": self.combined_flow,
                "duration_hours": self.duration_hours,
            },
            self.extra,
        )


@dataclass(frozen=True)
class SourceAndStorageConfig:
    """Zero-assumption source yield, boundary heads, and balancing tank rules."""

    spring_inflow_lps: Optional[float] = None
    source_yield_basis: Optional[str] = None
    source_head_m: Optional[float] = None
    pump_efficiency: Optional[float] = 0.75
    eps_convert_reservoir_to_tank: bool = True
    tank_bottom_elev_m: Optional[float] = None
    tank_h_min_m: Optional[float] = None
    tank_h_max_m: Optional[float] = None
    tank_init_level_m: Optional[float] = None
    initial_level_basis: Optional[str] = None
    tank_h_min_head_m: Optional[float] = None
    tank_h_max_head_m: Optional[float] = None
    two_tank_supply: Optional[TwoTankSupplyConfig] = None
    firefighting: FirefightingConfig = field(default_factory=FirefightingConfig)
    emergency_reserve_hours: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "SourceAndStorageConfig":
        d = dict(data or {})
        tt_raw = d.get("two_tank_supply")
        return cls(
            spring_inflow_lps=_opt_float(d.get("spring_inflow_lps")),
            source_yield_basis=_opt_str(d.get("source_yield_basis")),
            source_head_m=_opt_float(d.get("source_head_m")),
            pump_efficiency=_opt_float(d["pump_efficiency"]) if "pump_efficiency" in d else 0.75,
            eps_convert_reservoir_to_tank=bool(d.get("eps_convert_reservoir_to_tank", True)),
            tank_bottom_elev_m=_opt_float(d.get("tank_bottom_elev_m")),
            tank_h_min_m=_opt_float(d.get("tank_h_min_m")),
            tank_h_max_m=_opt_float(d.get("tank_h_max_m")),
            tank_init_level_m=_opt_float(d.get("tank_init_level_m")),
            initial_level_basis=_opt_str(d.get("initial_level_basis")),
            tank_h_min_head_m=_opt_float(d.get("tank_h_min_head_m")),
            tank_h_max_head_m=_opt_float(d.get("tank_h_max_head_m")),
            two_tank_supply=TwoTankSupplyConfig.from_dict(tt_raw) if isinstance(tt_raw, Mapping) else None,
            firefighting=FirefightingConfig.from_dict(d.get("firefighting")),
            emergency_reserve_hours=_opt_float(d.get("emergency_reserve_hours")),
            extra=_split_extra(
                d,
                (
                    "spring_inflow_lps",
                    "source_yield_basis",
                    "source_head_m",
                    "pump_efficiency",
                    "eps_convert_reservoir_to_tank",
                    "tank_bottom_elev_m",
                    "tank_h_min_m",
                    "tank_h_max_m",
                    "tank_init_level_m",
                    "initial_level_basis",
                    "tank_h_min_head_m",
                    "tank_h_max_head_m",
                    "two_tank_supply",
                    "firefighting",
                    "emergency_reserve_hours",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "spring_inflow_lps": self.spring_inflow_lps,
            "source_yield_basis": self.source_yield_basis,
            "source_head_m": self.source_head_m,
            "pump_efficiency": self.pump_efficiency,
            "eps_convert_reservoir_to_tank": self.eps_convert_reservoir_to_tank,
            "tank_bottom_elev_m": self.tank_bottom_elev_m,
            "tank_h_min_m": self.tank_h_min_m,
            "tank_h_max_m": self.tank_h_max_m,
            "tank_init_level_m": self.tank_init_level_m,
            "initial_level_basis": self.initial_level_basis,
            "tank_h_min_head_m": self.tank_h_min_head_m,
            "tank_h_max_head_m": self.tank_h_max_head_m,
        }
        if self.two_tank_supply is not None:
            out["two_tank_supply"] = self.two_tank_supply.to_dict()
        out["firefighting"] = self.firefighting.to_dict()
        out["emergency_reserve_hours"] = self.emergency_reserve_hours
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class TankGeometryConfig:
    """Structural tank footprint shape and compartmentation."""

    shape: str = "circular"
    compartments: int = 1
    aspect_ratio_mode: str = "optimal_wall"
    length_to_width_ratio: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "TankGeometryConfig":
        d = dict(data or {})
        return cls(
            shape=str(d.get("shape") or "circular"),
            compartments=int(d.get("compartments", 1)),
            aspect_ratio_mode=str(d.get("aspect_ratio_mode") or "optimal_wall"),
            length_to_width_ratio=_opt_float(d.get("length_to_width_ratio")),
            extra=_split_extra(d, ("shape", "compartments", "aspect_ratio_mode", "length_to_width_ratio")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "shape": self.shape,
                "compartments": self.compartments,
                "aspect_ratio_mode": self.aspect_ratio_mode,
                "length_to_width_ratio": self.length_to_width_ratio,
            },
            self.extra,
        )


@dataclass(frozen=True)
class PipesConfig:
    """Pipe head-loss law, commercial catalog, and manual pipe upgrades."""

    headloss_formula: str = "H-W"
    baseline_roughness: Optional[float] = None
    remediated_roughness: Optional[float] = None
    aging_roughness_mm: Optional[float] = None
    minor_loss_k: float = 0.0
    design_velocity_mps: Optional[float] = None
    sizing_basis: str = "internal_bore"
    catalog_overflow_policy: str = "error"
    material_table: Tuple[Dict[str, Any], ...] = ()
    pipe_upgrades: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "PipesConfig":
        d = dict(data or {})
        mat = tuple(copy.deepcopy(dict(r)) for r in (d.get("material_table") or ()))
        return cls(
            headloss_formula=str(d.get("headloss_formula") or "H-W"),
            baseline_roughness=_opt_float(d.get("baseline_roughness")),
            remediated_roughness=_opt_float(d.get("remediated_roughness")),
            aging_roughness_mm=_opt_float(d.get("aging_roughness_mm")),
            minor_loss_k=float(d.get("minor_loss_k", 0.0) if d.get("minor_loss_k") is not None else 0.0),
            design_velocity_mps=_opt_float(d.get("design_velocity_mps")),
            sizing_basis=str(d.get("sizing_basis") or "internal_bore"),
            catalog_overflow_policy=str(d.get("catalog_overflow_policy") or "error"),
            material_table=mat,
            pipe_upgrades=copy.deepcopy(dict(d.get("pipe_upgrades") or {})),
            extra=_split_extra(
                d,
                (
                    "headloss_formula",
                    "baseline_roughness",
                    "remediated_roughness",
                    "aging_roughness_mm",
                    "minor_loss_k",
                    "design_velocity_mps",
                    "sizing_basis",
                    "catalog_overflow_policy",
                    "material_table",
                    "pipe_upgrades",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "headloss_formula": self.headloss_formula,
                "baseline_roughness": self.baseline_roughness,
                "remediated_roughness": self.remediated_roughness,
                "aging_roughness_mm": self.aging_roughness_mm,
                "minor_loss_k": self.minor_loss_k,
                "design_velocity_mps": self.design_velocity_mps,
                "sizing_basis": self.sizing_basis,
                "catalog_overflow_policy": self.catalog_overflow_policy,
                "material_table": [copy.deepcopy(r) for r in self.material_table],
                "pipe_upgrades": copy.deepcopy(self.pipe_upgrades),
            },
            self.extra,
        )


@dataclass(frozen=True)
class WdsCriteriaConfig:
    """Module A hydraulic pressure, velocity, and continuity limits."""

    p_min_m: Optional[float] = None
    p_max_m: Optional[float] = None
    delta_h_max_m: Optional[float] = None
    v_max_mps: Optional[float] = None
    u_sc_mps: Optional[float] = None
    eps_recovery_tol_m: float = 0.02
    swmm_continuity_tol_pct: float = 1.0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "WdsCriteriaConfig":
        d = dict(data or {})
        return cls(
            p_min_m=_opt_float(d.get("p_min_m")),
            p_max_m=_opt_float(d.get("p_max_m")),
            delta_h_max_m=_opt_float(d.get("delta_h_max_m")),
            v_max_mps=_opt_float(d.get("v_max_mps")),
            u_sc_mps=_opt_float(d.get("u_sc_mps")),
            eps_recovery_tol_m=float(d["eps_recovery_tol_m"]) if d.get("eps_recovery_tol_m") is not None else 0.02,
            swmm_continuity_tol_pct=float(d["swmm_continuity_tol_pct"]) if d.get("swmm_continuity_tol_pct") is not None else 1.0,
            extra=_split_extra(
                d,
                (
                    "p_min_m",
                    "p_max_m",
                    "delta_h_max_m",
                    "v_max_mps",
                    "u_sc_mps",
                    "eps_recovery_tol_m",
                    "swmm_continuity_tol_pct",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "p_min_m": self.p_min_m,
                "p_max_m": self.p_max_m,
                "delta_h_max_m": self.delta_h_max_m,
                "v_max_mps": self.v_max_mps,
                "u_sc_mps": self.u_sc_mps,
                "eps_recovery_tol_m": self.eps_recovery_tol_m,
                "swmm_continuity_tol_pct": self.swmm_continuity_tol_pct,
            },
            self.extra,
        )


@dataclass(frozen=True)
class ZoningConfig:
    """Elevation zoning, DEM uncertainty margin, and PRV layout rules."""

    mode: str = "auto"
    headloss_margin_m: float = 0.0
    pressure_buffer_m: float = 0.0
    dem_vertical_uncertainty_m: Optional[float] = None
    zones: Tuple[Dict[str, Any], ...] = ()
    prvs: Tuple[Dict[str, Any], ...] = ()
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "ZoningConfig":
        d = dict(data or {})
        return cls(
            mode=str(d.get("mode") or "auto"),
            headloss_margin_m=float(d["headloss_margin_m"]) if d.get("headloss_margin_m") is not None else 0.0,
            pressure_buffer_m=float(d["pressure_buffer_m"]) if d.get("pressure_buffer_m") is not None else 0.0,
            dem_vertical_uncertainty_m=_opt_float(d.get("dem_vertical_uncertainty_m")),
            zones=tuple(copy.deepcopy(dict(z)) for z in (d.get("zones") or ())),
            prvs=tuple(copy.deepcopy(dict(p)) for p in (d.get("prvs") or ())),
            extra=_split_extra(
                d,
                ("mode", "headloss_margin_m", "pressure_buffer_m", "dem_vertical_uncertainty_m", "zones", "prvs"),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "mode": self.mode,
            "headloss_margin_m": self.headloss_margin_m,
            "pressure_buffer_m": self.pressure_buffer_m,
            "dem_vertical_uncertainty_m": self.dem_vertical_uncertainty_m,
            "zones": [copy.deepcopy(z) for z in self.zones],
            "prvs": [copy.deepcopy(p) for p in self.prvs],
        }
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class NMinus1Config:
    """N-1 pipe breakage contingency (PDA) & isolation valve plan parameters."""

    enabled: bool = False
    p_min_emerg_m: Optional[float] = None
    p_min_crit_m: Optional[float] = None
    n_minus_1_demand_basis: Optional[str] = None
    max_segment_length_m: float = 400.0
    top_k: int = 8
    critical_node_ids: Tuple[str, ...] = ()
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "NMinus1Config":
        d = dict(data or {})
        return cls(
            enabled=bool(d.get("enabled", False)),
            p_min_emerg_m=_opt_float(d.get("p_min_emerg_m")),
            p_min_crit_m=_opt_float(d.get("p_min_crit_m")),
            n_minus_1_demand_basis=_opt_str(d.get("n_minus_1_demand_basis")),
            max_segment_length_m=float(d["max_segment_length_m"]) if d.get("max_segment_length_m") is not None else 400.0,
            top_k=int(d["top_k"]) if d.get("top_k") is not None else 8,
            critical_node_ids=tuple(str(x) for x in (d.get("critical_node_ids") or ())),
            extra=_split_extra(
                d,
                (
                    "enabled",
                    "p_min_emerg_m",
                    "p_min_crit_m",
                    "n_minus_1_demand_basis",
                    "max_segment_length_m",
                    "top_k",
                    "critical_node_ids",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "enabled": self.enabled,
                "p_min_emerg_m": self.p_min_emerg_m,
                "p_min_crit_m": self.p_min_crit_m,
                "n_minus_1_demand_basis": self.n_minus_1_demand_basis,
                "max_segment_length_m": self.max_segment_length_m,
                "top_k": self.top_k,
                "critical_node_ids": list(self.critical_node_ids),
            },
            self.extra,
        )


@dataclass(frozen=True)
class CalibrationConfig:
    """Closed-loop PRV pressure calibration policy."""

    max_iterations: int = 20
    stagnation_limit: int = 3
    non_convergence_policy: str = "error"
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "CalibrationConfig":
        d = dict(data or {})
        return cls(
            max_iterations=int(d["max_iterations"]) if d.get("max_iterations") is not None else 20,
            stagnation_limit=int(d["stagnation_limit"]) if d.get("stagnation_limit") is not None else 3,
            non_convergence_policy=str(d.get("non_convergence_policy") or "error"),
            extra=_split_extra(d, ("max_iterations", "stagnation_limit", "non_convergence_policy")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "max_iterations": self.max_iterations,
                "stagnation_limit": self.stagnation_limit,
                "non_convergence_policy": self.non_convergence_policy,
            },
            self.extra,
        )


@dataclass(frozen=True)
class WdsConfiguration:
    """Complete typed WDS Configuration (Module A)."""

    project: ProjectMetadata
    assumptions: Tuple[str, ...]
    demographics: DemographicsConfig
    topology: TopologyConfig
    source_and_storage: SourceAndStorageConfig
    tank_geometry: Optional[TankGeometryConfig]
    pipes: PipesConfig
    criteria: WdsCriteriaConfig
    zoning: ZoningConfig
    n_minus_1: Optional[NMinus1Config]
    calibration: CalibrationConfig
    data_provenance: Optional[Dict[str, Any]] = None
    tank_extra: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "WdsConfiguration":
        d = dict(data)
        tank_block = d.get("tank")
        tank_geom_raw = tank_block.get("geometry") if isinstance(tank_block, Mapping) else None
        tank_extra = _split_extra(tank_block, ("geometry",)) if isinstance(tank_block, Mapping) else {}
        n1_raw = d.get("n_minus_1")
        prov_raw = d.get("data_provenance")
        return cls(
            project=ProjectMetadata.from_dict(d.get("project")),
            assumptions=tuple(str(x) for x in (d.get("assumptions") or ())),
            demographics=DemographicsConfig.from_dict(d.get("demographics")),
            topology=TopologyConfig.from_dict(d.get("topology")),
            source_and_storage=SourceAndStorageConfig.from_dict(d.get("source_and_storage")),
            tank_geometry=TankGeometryConfig.from_dict(tank_geom_raw) if isinstance(tank_geom_raw, Mapping) else None,
            pipes=PipesConfig.from_dict(d.get("pipes")),
            criteria=WdsCriteriaConfig.from_dict(d.get("criteria")),
            zoning=ZoningConfig.from_dict(d.get("zoning")),
            n_minus_1=NMinus1Config.from_dict(n1_raw) if isinstance(n1_raw, Mapping) else None,
            calibration=CalibrationConfig.from_dict(d.get("calibration")),
            data_provenance=copy.deepcopy(dict(prov_raw)) if isinstance(prov_raw, Mapping) else None,
            tank_extra=tank_extra,
            extra=_split_extra(
                d,
                (
                    "project",
                    "assumptions",
                    "demographics",
                    "topology",
                    "source_and_storage",
                    "tank",
                    "pipes",
                    "criteria",
                    "zoning",
                    "n_minus_1",
                    "calibration",
                    "data_provenance",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "project": self.project.to_dict(),
            "assumptions": list(self.assumptions),
            "demographics": self.demographics.to_dict(),
            "topology": self.topology.to_dict(),
            "source_and_storage": self.source_and_storage.to_dict(),
        }
        if self.tank_geometry is not None or self.tank_extra:
            tank_out: Dict[str, Any] = {}
            if self.tank_geometry is not None:
                tank_out["geometry"] = self.tank_geometry.to_dict()
            out["tank"] = _merge_extra(tank_out, self.tank_extra)
        out["pipes"] = self.pipes.to_dict()
        out["criteria"] = self.criteria.to_dict()
        out["zoning"] = self.zoning.to_dict()
        if self.n_minus_1 is not None:
            out["n_minus_1"] = self.n_minus_1.to_dict()
        out["calibration"] = self.calibration.to_dict()
        if self.data_provenance is not None:
            out["data_provenance"] = copy.deepcopy(self.data_provenance)
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class DrainageHydrologyConfig:
    """Module B rainfall IDF, Bonaccorso sub-hourly scaling, SAF, and runoff model."""

    idf_mode: str = "power_law"
    power_law: Optional[Dict[str, Any]] = None
    gev_simple_scaling: Optional[Dict[str, Any]] = None
    direct_idf_table: Tuple[Dict[str, Any], ...] = ()
    idf_interpolation: str = "log_log"
    idf_out_of_range_policy: str = "error"
    runoff_mode: str = "scs_cn"
    scs_lambda_ia: float = 0.20
    runoff_lookup_citation: Optional[str] = None
    runoff_lookup_table: Dict[str, Any] = field(default_factory=dict)
    derive_cn_from_phi: bool = False
    entry_time_min: float = 8.0
    wave_celerity_factor: float = 1.0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "DrainageHydrologyConfig":
        d = dict(data or {})
        pl_raw = d.get("power_law")
        gev_raw = d.get("gev_simple_scaling")
        return cls(
            idf_mode=str(d.get("idf_mode") or "power_law"),
            power_law=copy.deepcopy(dict(pl_raw)) if isinstance(pl_raw, Mapping) else None,
            gev_simple_scaling=copy.deepcopy(dict(gev_raw)) if isinstance(gev_raw, Mapping) else None,
            direct_idf_table=tuple(copy.deepcopy(dict(r)) for r in (d.get("direct_idf_table") or ())),
            idf_interpolation=str(d.get("idf_interpolation") or "log_log"),
            idf_out_of_range_policy=str(d.get("idf_out_of_range_policy") or "error"),
            runoff_mode=str(d.get("runoff_mode") or "scs_cn"),
            scs_lambda_ia=float(d["scs_lambda_ia"]) if d.get("scs_lambda_ia") is not None else 0.20,
            runoff_lookup_citation=_opt_str(d.get("runoff_lookup_citation")),
            runoff_lookup_table=copy.deepcopy(dict(d.get("runoff_lookup_table") or {})),
            derive_cn_from_phi=bool(d.get("derive_cn_from_phi", False)),
            entry_time_min=float(d["entry_time_min"]) if d.get("entry_time_min") is not None else 8.0,
            wave_celerity_factor=float(d["wave_celerity_factor"]) if d.get("wave_celerity_factor") is not None else 1.0,
            extra=_split_extra(
                d,
                (
                    "idf_mode",
                    "power_law",
                    "gev_simple_scaling",
                    "direct_idf_table",
                    "idf_interpolation",
                    "idf_out_of_range_policy",
                    "runoff_mode",
                    "scs_lambda_ia",
                    "runoff_lookup_citation",
                    "runoff_lookup_table",
                    "derive_cn_from_phi",
                    "entry_time_min",
                    "wave_celerity_factor",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"idf_mode": self.idf_mode}
        if self.power_law is not None:
            out["power_law"] = copy.deepcopy(self.power_law)
        if self.gev_simple_scaling is not None:
            out["gev_simple_scaling"] = copy.deepcopy(self.gev_simple_scaling)
        out["direct_idf_table"] = [copy.deepcopy(r) for r in self.direct_idf_table]
        out["idf_interpolation"] = self.idf_interpolation
        out["idf_out_of_range_policy"] = self.idf_out_of_range_policy
        out["runoff_mode"] = self.runoff_mode
        out["scs_lambda_ia"] = self.scs_lambda_ia
        out["runoff_lookup_citation"] = self.runoff_lookup_citation
        out["runoff_lookup_table"] = copy.deepcopy(self.runoff_lookup_table)
        out["derive_cn_from_phi"] = self.derive_cn_from_phi
        out["entry_time_min"] = self.entry_time_min
        out["wave_celerity_factor"] = self.wave_celerity_factor
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class DrainageSanitaryConfig:
    """Module A-to-B sanitary return-flow bridge specification."""

    wds_summary_json: Optional[str] = None
    wds_return_factor: Optional[float] = 0.80
    peak_factor: float = 1.50
    per_capita_return_lpd: float = 200.0
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "DrainageSanitaryConfig":
        d = dict(data or {})
        return cls(
            wds_summary_json=_opt_str(d.get("wds_summary_json")),
            wds_return_factor=_opt_float(d.get("wds_return_factor")) if "wds_return_factor" in d else 0.80,
            peak_factor=float(d["peak_factor"]) if d.get("peak_factor") is not None else 1.50,
            per_capita_return_lpd=float(d["per_capita_return_lpd"]) if d.get("per_capita_return_lpd") is not None else 200.0,
            extra=_split_extra(d, ("wds_summary_json", "wds_return_factor", "peak_factor", "per_capita_return_lpd")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "wds_summary_json": self.wds_summary_json,
                "wds_return_factor": self.wds_return_factor,
                "peak_factor": self.peak_factor,
                "per_capita_return_lpd": self.per_capita_return_lpd,
            },
            self.extra,
        )


@dataclass(frozen=True)
class DrainageCriteriaConfig:
    """Module B free-surface filling, velocity, cover, and SWMM criteria."""

    max_filling_ratio: float = 0.75
    v_min_mps: float = 0.60
    v_max_mps: float = 4.50
    min_cover_m: float = 1.20
    max_trench_depth_m: float = 5.00
    max_invert_drop_m: float = 0.60
    min_slope: float = 0.002
    swmm_continuity_tol_pct: float = 1.0
    allow_node_flooding: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "DrainageCriteriaConfig":
        d = dict(data or {})
        return cls(
            max_filling_ratio=float(d["max_filling_ratio"]) if d.get("max_filling_ratio") is not None else 0.75,
            v_min_mps=float(d["v_min_mps"]) if d.get("v_min_mps") is not None else 0.60,
            v_max_mps=float(d["v_max_mps"]) if d.get("v_max_mps") is not None else 4.50,
            min_cover_m=float(d["min_cover_m"]) if d.get("min_cover_m") is not None else 1.20,
            max_trench_depth_m=float(d["max_trench_depth_m"]) if d.get("max_trench_depth_m") is not None else 5.00,
            max_invert_drop_m=float(d["max_invert_drop_m"]) if d.get("max_invert_drop_m") is not None else 0.60,
            min_slope=float(d["min_slope"]) if d.get("min_slope") is not None else 0.002,
            swmm_continuity_tol_pct=float(d["swmm_continuity_tol_pct"]) if d.get("swmm_continuity_tol_pct") is not None else 1.0,
            allow_node_flooding=bool(d.get("allow_node_flooding", False)),
            extra=_split_extra(
                d,
                (
                    "max_filling_ratio",
                    "v_min_mps",
                    "v_max_mps",
                    "min_cover_m",
                    "max_trench_depth_m",
                    "max_invert_drop_m",
                    "min_slope",
                    "swmm_continuity_tol_pct",
                    "allow_node_flooding",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "max_filling_ratio": self.max_filling_ratio,
                "v_min_mps": self.v_min_mps,
                "v_max_mps": self.v_max_mps,
                "min_cover_m": self.min_cover_m,
                "max_trench_depth_m": self.max_trench_depth_m,
                "max_invert_drop_m": self.max_invert_drop_m,
                "min_slope": self.min_slope,
                "swmm_continuity_tol_pct": self.swmm_continuity_tol_pct,
                "allow_node_flooding": self.allow_node_flooding,
            },
            self.extra,
        )


@dataclass(frozen=True)
class DrainageNetworkConfig:
    """Branched collector DAG nodes and reaches."""

    nodes: Tuple[Dict[str, Any], ...] = ()
    reaches: Tuple[Dict[str, Any], ...] = ()
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Optional[Mapping[str, Any]]) -> "DrainageNetworkConfig":
        d = dict(data or {})
        return cls(
            nodes=tuple(copy.deepcopy(dict(n)) for n in (d.get("nodes") or ())),
            reaches=tuple(copy.deepcopy(dict(r)) for r in (d.get("reaches") or ())),
            extra=_split_extra(d, ("nodes", "reaches")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return _merge_extra(
            {
                "nodes": [copy.deepcopy(n) for n in self.nodes],
                "reaches": [copy.deepcopy(r) for r in self.reaches],
            },
            self.extra,
        )


@dataclass(frozen=True)
class DrainageConfiguration:
    """Complete typed Drainage Configuration (Module B)."""

    project: ProjectMetadata
    system_type: str
    hydrology: DrainageHydrologyConfig
    sanitary: DrainageSanitaryConfig
    criteria: DrainageCriteriaConfig
    discretization: Optional[DiscretizationConfig]
    pipe_catalog: Tuple[Dict[str, Any], ...]
    network: DrainageNetworkConfig
    data_provenance: Optional[Dict[str, Any]] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "DrainageConfiguration":
        d = dict(data)
        disc_raw = d.get("discretization")
        prov_raw = d.get("data_provenance")
        return cls(
            project=ProjectMetadata.from_dict(d.get("project")),
            system_type=str(d.get("system_type") or "combined"),
            hydrology=DrainageHydrologyConfig.from_dict(d.get("hydrology")),
            sanitary=DrainageSanitaryConfig.from_dict(d.get("sanitary")),
            criteria=DrainageCriteriaConfig.from_dict(d.get("criteria")),
            discretization=DiscretizationConfig.from_dict(disc_raw) if isinstance(disc_raw, Mapping) else None,
            pipe_catalog=tuple(copy.deepcopy(dict(c)) for c in (d.get("pipe_catalog") or ())),
            network=DrainageNetworkConfig.from_dict(d.get("network")),
            data_provenance=copy.deepcopy(dict(prov_raw)) if isinstance(prov_raw, Mapping) else None,
            extra=_split_extra(
                d,
                (
                    "project",
                    "system_type",
                    "hydrology",
                    "sanitary",
                    "criteria",
                    "discretization",
                    "pipe_catalog",
                    "network",
                    "data_provenance",
                ),
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "project": self.project.to_dict(),
            "system_type": self.system_type,
            "hydrology": self.hydrology.to_dict(),
            "sanitary": self.sanitary.to_dict(),
            "criteria": self.criteria.to_dict(),
        }
        if self.discretization is not None:
            out["discretization"] = self.discretization.to_dict()
        out["pipe_catalog"] = [copy.deepcopy(c) for c in self.pipe_catalog]
        out["network"] = self.network.to_dict()
        if self.data_provenance is not None:
            out["data_provenance"] = copy.deepcopy(self.data_provenance)
        return _merge_extra(out, self.extra)


@dataclass(frozen=True)
class ProjectConfiguration:
    """Composite municipal water study configuration (WDS + Drainage)."""

    wds: Optional[WdsConfiguration] = None
    drainage: Optional[DrainageConfiguration] = None


_WDS_MARKER_KEYS = frozenset(
    {"demographics", "source_and_storage", "topology", "zoning", "calibration", "n_minus_1", "pipes"}
)
_DRAINAGE_MARKER_KEYS = frozenset({"hydrology", "system_type", "sanitary", "network", "pipe_catalog"})


def detect_config_format(data: Mapping[str, Any]) -> str:
    """Classify a parsed YAML mapping as 'wds', 'drainage', or 'unknown'."""
    if not isinstance(data, Mapping):
        return "unknown"
    keys = set(data.keys())
    has_wds = bool(keys & _WDS_MARKER_KEYS)
    has_drain = bool(keys & _DRAINAGE_MARKER_KEYS)
    if has_wds and not has_drain:
        return "wds"
    if has_drain and not has_wds:
        return "drainage"
    return "unknown"


def normalize_wds_config(cfg: Union[WdsConfiguration, Mapping[str, Any]]) -> Dict[str, Any]:
    """Normalize a typed WdsConfiguration or raw mapping into an isolated dict."""
    if isinstance(cfg, WdsConfiguration):
        return cfg.to_dict()
    if isinstance(cfg, Mapping):
        return copy.deepcopy(dict(cfg))
    raise TypeError(f"Expected WdsConfiguration or Mapping, got {type(cfg).__name__}.")


def normalize_drainage_config(cfg: Union[DrainageConfiguration, Mapping[str, Any]]) -> Dict[str, Any]:
    """Normalize a typed DrainageConfiguration or raw mapping into an isolated dict."""
    if isinstance(cfg, DrainageConfiguration):
        return cfg.to_dict()
    if isinstance(cfg, Mapping):
        return copy.deepcopy(dict(cfg))
    raise TypeError(f"Expected DrainageConfiguration or Mapping, got {type(cfg).__name__}.")


def load_wds_config_yaml(raw_yaml: Union[str, bytes]) -> WdsConfiguration:
    """Parse YAML text/bytes into a typed WdsConfiguration."""
    txt = raw_yaml.decode("utf-8") if isinstance(raw_yaml, bytes) else raw_yaml
    loaded = yaml.safe_load(txt)
    if not isinstance(loaded, Mapping):
        raise ValueError("WDS Configuration YAML must contain a mapping at the root level.")
    if detect_config_format(loaded) == "drainage":
        raise ValueError("Uploaded YAML is a Drainage Configuration, not a WDS Configuration.")
    return WdsConfiguration.from_dict(loaded)


def dump_wds_config_yaml(cfg: Union[WdsConfiguration, Mapping[str, Any]]) -> str:
    """Serialize a WdsConfiguration (or mapping) to YAML text."""
    return yaml.safe_dump(normalize_wds_config(cfg), sort_keys=False)


def load_drainage_config_yaml(raw_yaml: Union[str, bytes]) -> DrainageConfiguration:
    """Parse YAML text/bytes into a typed DrainageConfiguration."""
    txt = raw_yaml.decode("utf-8") if isinstance(raw_yaml, bytes) else raw_yaml
    loaded = yaml.safe_load(txt)
    if not isinstance(loaded, Mapping):
        raise ValueError("Drainage Configuration YAML must contain a mapping at the root level.")
    if detect_config_format(loaded) == "wds":
        raise ValueError("Uploaded YAML is a WDS Configuration, not a Drainage Configuration.")
    return DrainageConfiguration.from_dict(loaded)


def dump_drainage_config_yaml(cfg: Union[DrainageConfiguration, Mapping[str, Any]]) -> str:
    """Serialize a DrainageConfiguration (or mapping) to YAML text."""
    return yaml.safe_dump(normalize_drainage_config(cfg), sort_keys=False)


def parse_config_yaml(raw_yaml: Union[str, bytes]) -> Tuple[str, Union[WdsConfiguration, DrainageConfiguration]]:
    """Auto-detect and parse a YAML payload as ('wds', WdsConfiguration) or ('drainage', DrainageConfiguration)."""
    txt = raw_yaml.decode("utf-8") if isinstance(raw_yaml, bytes) else raw_yaml
    loaded = yaml.safe_load(txt)
    if not isinstance(loaded, Mapping):
        raise ValueError("Uploaded YAML must contain a mapping at the root level.")
    kind = detect_config_format(loaded)
    if kind == "wds":
        return "wds", WdsConfiguration.from_dict(loaded)
    if kind == "drainage":
        return "drainage", DrainageConfiguration.from_dict(loaded)
    raise ValueError("Unrecognized YAML format: expected either a WDS Configuration or a Drainage Configuration.")
