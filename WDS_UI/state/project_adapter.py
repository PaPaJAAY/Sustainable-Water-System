"""Single thin Streamlit adapter over headless Project Configuration & Readiness Evaluation."""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Optional, Tuple

import pandas as pd
import streamlit as st
import yaml

import data_acquisition
from project_config import (
    MODE_DRAINAGE_ONLY,
    MODE_FULL_CYCLE,
    MODE_WDS_ONLY,
    DrainageConfiguration,
    ProjectConfiguration,
    ReadinessReport,
    WdsConfiguration,
    compute_live_demand_summary as _core_compute_live_demand_summary,
    detect_config_format,
    empty_baseline_network_state,
    empty_drainage_validation_state,
    evaluate_crs_metric_status,
    evaluate_live_drainage_validation,
    evaluate_live_network_construction as _core_evaluate_live_network_construction,
    evaluate_project_readiness,
)
from spatial.dem import _extract_dem_points_and_bbox
from .critical_facilities import reconcile_edited_critical_facilities


def _resolve_state(state: Optional[MutableMapping[str, Any]] = None) -> MutableMapping[str, Any]:
    return st.session_state if state is None else state


def _split_dict_extra(mapping: Optional[Mapping[str, Any]], known_keys: Iterable[str]) -> Dict[str, Any]:
    if not isinstance(mapping, Mapping):
        return {}
    known = set(known_keys)
    return {str(k): copy.deepcopy(v) for k, v in mapping.items() if k not in known}


def _merge_section_extra(
    target: Dict[str, Any],
    section_extras: Optional[Mapping[str, Any]],
    key: str,
) -> None:
    if not isinstance(section_extras, Mapping):
        return
    extra = section_extras.get(key)
    if isinstance(extra, Mapping):
        for k, v in extra.items():
            if k not in target:
                target[str(k)] = copy.deepcopy(v)


def _criteria_n1_reg_snapshot(s: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "p_min_m": float(s["crit_p_min"]),
        "p_max_m": float(s["crit_p_max"]),
        "v_min_mps": float(s["crit_u_sc"]),
        "v_max_mps": float(s["crit_v_max"]),
        "p_min_emerg_m": float(s.get("n1_p_min_emerg", 5.0)),
        "p_min_crit_m": float(s.get("n1_p_min_crit", 12.0)),
        "n_minus_1_demand_basis": str(s.get("n1_demand_basis") or ""),
    }


def data_editor_has_edits(
    widget_key: str,
    state: Optional[MutableMapping[str, Any]] = None,
) -> bool:
    """Return True when a Streamlit data_editor payload in session state holds user modifications."""
    s = _resolve_state(state)
    ed = s.get(widget_key)
    return bool(
        isinstance(ed, Mapping)
        and (ed.get("edited_rows") or ed.get("added_rows") or ed.get("deleted_rows"))
    )


def _default_drainage_reaches_df(reaches: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for r in reaches:
        rows.append({
            "id": str(r["id"]),
            "node_from": str(r.get("node_from") or ""),
            "node_to": str(r.get("node_to") or ""),
            "length_m": float(r["length_m"]) if r.get("length_m") is not None else float("nan"),
        })
    return pd.DataFrame(rows)


def _default_catalog_df(material_table: List[Dict[str, Any]], default_rough: float) -> pd.DataFrame:
    rows = []
    for r in material_table:
        rows.append({
            "dn": float(r.get("dn", 100)),
            "de_mm": float(r.get("de_mm", 110.0)),
            "s_mm": float(r.get("s_mm", 5.0)),
            "pn_bar": float(r["pn_bar"]) if r.get("pn_bar") is not None else float("nan"),
            "roughness": float(r.get("roughness", default_rough)),
            "material": str(r.get("material", "HDPE PE100")),
        })
    return pd.DataFrame(rows)


def _default_pattern_df(pattern_24h: List[float]) -> pd.DataFrame:
    vals = [float(x) for x in pattern_24h] if len(pattern_24h) == 24 else [1.0] * 24
    return pd.DataFrame({
        "Hour": [f"{h:02d}:00" for h in range(24)],
        "Multiplier": vals,
    })


def _default_sources_df(sources_list: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for s in sources_list:
        rows.append({
            "id": str(s.get("id", "R1")),
            "x": float(s.get("x", 500000.0)),
            "y": float(s.get("y", 4200000.0)),
            "elev_m": float(s["elev_m"]) if s.get("elev_m") is not None else float("nan"),
            "min_head_m": float(s["min_head_m"]) if s.get("min_head_m") is not None else 103.30,
            "max_head_m": float(s["max_head_m"]) if s.get("max_head_m") is not None else 104.00,
        })
    return pd.DataFrame(rows)


def _default_drainage_catalog_df(pipe_catalog: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for c in pipe_catalog:
        rows.append({
            "label": str(c.get("label", "")),
            "shape": str(c.get("shape", "circular")),
            "dn_mm": float(c["dn_mm"]) if c.get("dn_mm") is not None else float("nan"),
            "di_mm": float(c["di_mm"]) if c.get("di_mm") is not None else float("nan"),
            "width_mm": float(c["width_mm"]) if c.get("width_mm") is not None else float("nan"),
            "height_mm": float(c["height_mm"]) if c.get("height_mm") is not None else float("nan"),
            "wall_thickness_mm": float(c.get("wall_thickness_mm", 10.0)),
            "manning_n": float(c["manning_n"]) if c.get("manning_n") is not None else float("nan"),
            "strickler_ks": float(c["strickler_ks"]) if c.get("strickler_ks") is not None else float("nan"),
            "material": str(c.get("material", "HDPE")),
        })
    return pd.DataFrame(rows)


def _default_drainage_nodes_df(nodes: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for n in nodes:
        c = n.get("catchment") or {}
        rows.append({
            "id": str(n["id"]),
            "type": str(n.get("type", "manhole")),
            "ground_elev_m": float(n["ground_elev_m"]),
            "area_ha": float(c.get("area_ha", 0.0)),
            "cn": float(c["cn"]) if c.get("cn") is not None else float("nan"),
            "phi": float(c["phi"]) if c.get("phi") is not None else float("nan"),
            "population": float(c.get("population", 0.0)),
            "sanitary_base_lps": float(c.get("sanitary_base_lps", 0.0)),
        })
    return pd.DataFrame(rows)


_CONDITIONAL_WIDGET_KEYS: Tuple[str, ...] = (
    # Tab 2 (Demographics)
    "demo_population",
    "demo_q_cap",
    "demo_no_floating",
    "demo_floating_pop",
    "demo_floating_same_unit",
    "demo_floating_q_cap",
    "demo_floating_alloc_mode",
    "demo_floating_zone_nodes_str",
    "demo_floating_manual_weights_json",
    "demo_alpha_h",
    "demo_alpha_min",
    "demo_daily_peak_factor",
    "demo_allow_uniform",
    # Tab 1/3 (Source, Tank & Catalog)
    "gis_tank_x",
    "gis_tank_y",
    "auto_select_tank_site",
    "tab1_auto_select_tank_site",
    "tab3_tank_x",
    "tab3_tank_y",
    "siting_dhf_max",
    "siting_preview_zmin",
    "siting_preview_zmax",
    "spring_inflow_val",
    "source_yield_basis",
    "source_head_override",
    "source_head_val",
    "pump_efficiency",
    "eps_convert_tank",
    "tank_z_min",
    "tank_h_min",
    "tank_h_max",
    "tank_init_val",
    "initial_level_basis",
    "tank_h_min_head",
    "tank_h_max_head",
    "tank_geom_shape",
    "tank_geom_compartments",
    "tank_geom_ar_mode",
    "tank_geom_lw_ratio",
    "ff_n_hydrants",
    "ff_mode",
    "ff_flow_lps",
    "ff_combined_flow",
    "ff_duration_h",
    "emergency_reserve_h",
    "two_tank_enabled",
    "two_tank_spring_id",
    "two_tank_head_id",
    "two_tank_pipe_id",
    "two_tank_spring_x",
    "two_tank_spring_y",
    "two_tank_spring_elev",
    "two_tank_spring_depth",
    "two_tank_v_target",
    "two_tank_minor_k",
    "pipe_headloss",
    "pipe_base_rough",
    "pipe_rem_rough",
    "pipe_aging_eps",
    "pipe_minor_k",
    "pipe_v_design",
    "pipe_sizing_basis",
    "pipe_upgrades_json",
    "dem_sigma_override_enabled",
    "dem_sigma_override_m",
    "auto_gem15_use_ee",
    "auto_gem15_ee_project",
    # Tab 4 (Drainage)
    "drain_system_type",
    "drain_idf_mode",
    "drain_a_param",
    "drain_n_exp",
    "drain_sub_enabled",
    "drain_sub_preset",
    "drain_beta1",
    "drain_beta2",
    "drain_p60_med",
    "drain_mu1h",
    "drain_gev_mu1h",
    "drain_gev_sigma1h",
    "drain_gev_xi1h",
    "drain_gev_return_period",
    "drain_gev_use_direct_n",
    "drain_gev_direct_n",
    "drain_gev_use_n_long",
    "drain_gev_n_long",
    "drain_saf_preset",
    "drain_saf_factor",
    "drain_saf_apply_p60",
    "drain_idf_interp",
    "drain_idf_oor",
    "drain_runoff_mode",
    "drain_scs_lambda",
    "drain_derive_cn",
    "drain_entry_time_min",
    "drain_wave_celerity_factor",
    "drain_lookup_citation",
    "drain_lookup_json",
    "drain_wds_return_factor",
    "drain_san_peak_factor",
    "drain_per_capita_return_lpd",
    "drain_max_fill",
    "drain_v_min",
    "drain_v_dwf_min",
    "drain_prefer_dwf",
    "drain_v_max",
    "drain_min_cover",
    "drain_max_trench",
    "drain_max_drop",
    "drain_min_slope",
    "drain_swmm_tol",
    "drain_allow_flood",
    "drain_swmm_storm_mode",
    "drain_design_storm_enabled",
    "drain_design_storm_shape",
    "drain_design_storm_dur_min",
    "drain_design_storm_dt_min",
    "drain_design_storm_r",
    "drain_design_storm_depth_mm",
    "drain_hydraulic_formula",
    "drain_climate_change_factor",
)


def restore_conditional_widget_state(state: Optional[MutableMapping[str, Any]] = None) -> None:
    """Restore keys from hidden-tab widget GC before config builders and widgets read them."""
    s = _resolve_state(state)
    shadow = s.get("_persisted_widget_shadow")
    if isinstance(shadow, dict):
        for k, v in shadow.items():
            if k not in s:
                s[k] = v


def snapshot_conditional_widget_state(state: Optional[MutableMapping[str, Any]] = None) -> None:
    """Persist currently mounted conditional-tab widget values across mode switches."""
    s = _resolve_state(state)
    shadow = s["_persisted_widget_shadow"] if "_persisted_widget_shadow" in s else None
    if not isinstance(shadow, dict):
        shadow = {}
        s["_persisted_widget_shadow"] = shadow
    for k in _CONDITIONAL_WIDGET_KEYS:
        if k in s:
            shadow[k] = s[k]


def _apply_pending_state_updates(state: Optional[MutableMapping[str, Any]] = None) -> None:
    """Safely apply deferred widget-state mutations before Streamlit instantiates widgets."""
    s = _resolve_state(state)
    pending = s.pop("_pending_state_updates", None)
    if isinstance(pending, dict):
        if "auto_select_tank_site" in pending and "tab1_auto_select_tank_site" not in pending:
            pending["tab1_auto_select_tank_site"] = bool(pending["auto_select_tank_site"])
        if "critical_facilities" in pending:
            pending["critical_facilities_base"] = copy.deepcopy(list(pending["critical_facilities"] or []))
            if "crit_fac_editor" in s:
                del s["crit_fac_editor"]
        for k, v in pending.items():
            s[k] = v
        if "proj_municipality" in pending and "output_dir_str" not in pending:
            sync_output_dir_for_municipality(s)


def _sync_edited_critical_facilities_df(
    edited_df: pd.DataFrame,
    base_rows: List[Dict[str, Any]],
    valid_juncs_map: Dict[str, Tuple[float, float]],
    has_user_edits: bool,
    existing_source_label: str = "No_Critical_Facilities_In_Study_Area",
) -> Tuple[List[Dict[str, Any]], List[str], Dict[str, Any]]:
    """Delegate Tab 1 editable critical facilities table reconciliation."""
    rows_list = edited_df.to_dict(orient="records") if (edited_df is not None and not edited_df.empty) else []
    return reconcile_edited_critical_facilities(
        edited_rows=rows_list,
        base_rows=base_rows,
        valid_juncs_map=valid_juncs_map,
        has_user_edits=has_user_edits,
        existing_source_label=existing_source_label,
    )


def _sync_auto_tank_from_tab1() -> None:
    st.session_state["auto_select_tank_site"] = bool(st.session_state["tab1_auto_select_tank_site"])


def _sync_auto_tank_from_tab3() -> None:
    st.session_state["tab1_auto_select_tank_site"] = bool(st.session_state["auto_select_tank_site"])


def _sync_tank_xy_from_tab1() -> None:
    st.session_state["tab3_tank_x"] = float(st.session_state["gis_tank_x"])
    st.session_state["tab3_tank_y"] = float(st.session_state["gis_tank_y"])


def _sync_tank_xy_from_tab3() -> None:
    st.session_state["gis_tank_x"] = float(st.session_state["tab3_tank_x"])
    st.session_state["gis_tank_y"] = float(st.session_state["tab3_tank_y"])


def sync_output_dir_for_municipality(state: Optional[MutableMapping[str, Any]] = None) -> None:
    """Update output_dir_str when Municipality changes, unless user/test customized output_dir_str."""
    from services.workspace_io import WORKSPACE_RUNS_DIR, _slugify

    s = _resolve_state(state)
    cur_out = str(s.get("output_dir_str") or "").strip()
    last_auto = str(s.get("_auto_output_dir_str") or "").strip()
    if cur_out and cur_out != last_auto:
        return
    ts = str(s.get("_auto_output_dir_ts") or "").strip() or datetime.now().strftime("%Y%m%d_%H%M%S")
    s["_auto_output_dir_ts"] = ts
    muni = str(s.get("proj_municipality") or "project").strip() or "project"
    new_out = str(WORKSPACE_RUNS_DIR / f"{_slugify(muni)}_{ts}")
    s["output_dir_str"] = new_out
    s["_auto_output_dir_str"] = new_out


def compute_wds_drainage_sync_sig(model: Optional[Mapping[str, Any]], p_tot: float) -> str:
    """Compute a deterministic fingerprint of WDS junction elevations + total population for Tab 4 sync checks."""
    if not isinstance(model, Mapping):
        return ""
    juncs = model.get("junctions")
    if not isinstance(juncs, Mapping) or not juncs:
        return ""
    payload = {
        "p_tot": round(float(p_tot), 2),
        "junctions": [
            [str(jid), round(float((jdata or {}).get("elev", 0.0)), 3)]
            for jid, jdata in sorted(juncs.items(), key=lambda kv: str(kv[0]))
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def load_altofonte_workspace_to_state(
    scenario: str = "project_design",
    state: Optional[MutableMapping[str, Any]] = None,
) -> None:
    """Hydrate session state with the calibrated Altofonte (PA, Sicily) workspace."""
    from altofonte.profile import (
        ALTOFONTE_METADATA,
        build_altofonte_drainage_config,
        build_altofonte_wds_config,
        resolve_altofonte_assets,
    )
    from services.workspace_io import WORKSPACE_RUNS_DIR, parse_uploaded_network

    s = _resolve_state(state)
    wds_cfg = build_altofonte_wds_config(scenario=scenario)
    drain_cfg = build_altofonte_drainage_config(scenario="exe3_combined_egg")

    _apply_wds_yaml_to_state(wds_cfg, source_dir=None, s=s)
    _apply_drainage_yaml_to_state(drain_cfg, s=s)

    s["workspace_profile"] = "altofonte_project" if scenario == "project_design" else "altofonte_prga_2008"
    s["altofonte_scenario"] = scenario
    s["altofonte_metadata"] = copy.deepcopy(ALTOFONTE_METADATA)
    s["demo_daily_peak_factor"] = float((wds_cfg.get("demographics") or {}).get("daily_peak_factor", 1.453674))
    s["ff_mode"] = str(((wds_cfg.get("source_and_storage") or {}).get("firefighting") or {}).get("mode", "conti"))
    s["transmission_cfg"] = copy.deepcopy(wds_cfg.get("transmission") or {})

    s["auto_select_tank_site"] = False
    s["tab1_auto_select_tank_site"] = False
    s["gis_tank_z_from_dem"] = False

    s["reg_standard_select"] = data_acquisition.PRESET_ALTOFONTE_SICILY
    s["reg_loaded_preset_name"] = data_acquisition.PRESET_ALTOFONTE_SICILY
    s["reg_citation_rationale"] = next(
        (
            r["citation_rationale"]
            for r in data_acquisition.BUILTIN_REGULATORY_STANDARDS
            if r["name"] == data_acquisition.PRESET_ALTOFONTE_SICILY
        ),
        "",
    )
    s["tab1_citation_presets_multiselect"] = [data_acquisition.PRESET_ALTOFONTE_SICILY]

    dcrit = drain_cfg.get("criteria") or {}
    dh = drain_cfg.get("hydrology") or {}
    ds = dh.get("design_storm") or {}
    s["drain_v_dwf_min"] = float(dcrit.get("v_dwf_min_mps", 0.50))
    s["drain_prefer_dwf"] = bool(dcrit.get("prefer_dwf_self_cleansing", True))
    s["drain_swmm_storm_mode"] = str(dh.get("swmm_storm_mode", "hyetograph_subcatchments"))
    s["drain_design_storm_enabled"] = bool(ds.get("enabled", True))
    s["drain_design_storm_shape"] = str(ds.get("shape", "triangular"))
    s["drain_design_storm_dur_min"] = float(ds.get("duration_min", 20.0))
    s["drain_design_storm_dt_min"] = float(ds.get("dt_min", 2.0))
    s["drain_design_storm_r"] = float(ds.get("peak_ratio_r", 0.50))
    s["drain_design_storm_depth_mm"] = float(ds.get("total_depth_mm", 37.2))

    s["diurnal_source_label"] = "Altofonte official 24h diurnal pattern (1Hourly_Time_Pattern_alpha_h.xlsx)"
    s["drain_idf_source_label"] = "Altofonte Exe 3 — 56-yr LN2 + Bonaccorso (2020) sicily_cw"
    s["drain_net_source_label"] = "Altofonte Exe 3 — 10-reach combined sewer (Exe3_Combined_Sewer.inp)"
    s["criteria_source_label"] = "Altofonte, Sicily — PRGA 2010, DPCM 04/03/1996, R.D. 1775/1933 & ARERA RQTI"

    # Pre-parse official Exe 2 Baseline .inp if present so Readiness Stage 1 passes on boot
    assets = resolve_altofonte_assets()
    if assets.get("exe2_baseline_inp"):
        model, err = parse_uploaded_network(assets["exe2_baseline_inp"])
        s["use_legacy_inp_mode"] = True
        s["starter_inp_path"] = str(assets["exe2_baseline_inp"])
        s["starter_inp_name"] = assets["exe2_baseline_inp"].name
        s["starter_model_raw"] = model
        s["starter_parse_error"] = err

    out_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    default_out = str(WORKSPACE_RUNS_DIR / f"altofonte_{out_ts}")
    s["_auto_output_dir_ts"] = out_ts
    s["_auto_output_dir_str"] = default_out
    s["output_dir_str"] = default_out

    snapshot_conditional_widget_state(state=s)


def build_transmission_config_from_state(
    state: Optional[MutableMapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Return active Exercise #1 Spring Box & Gravity Transmission configuration dict."""
    s = _resolve_state(state)
    t_cfg = s.get("transmission_cfg")
    if isinstance(t_cfg, Mapping) and t_cfg:
        return copy.deepcopy(dict(t_cfg))
    return {"enabled": False}


def init_session_state(
    force_reset: bool = False,
    state: Optional[MutableMapping[str, Any]] = None,
    profile: str = "custom_city",
) -> None:
    """Initialize Streamlit session state (defaults to free zero-assumption custom_city workspace; pass profile='altofonte_project' to load Altofonte)."""
    s = _resolve_state(state)
    if not force_reset and ("wds_initialized" in s and s["wds_initialized"]):
        return

    from services.workspace_io import (
        SPATIAL_MODE_AUTO,
        WORKSPACE_RUNS_DIR,
        _slugify,
        load_drainage_config_template,
        load_engine_config_template,
    )

    tpl = load_engine_config_template()
    session_tag = (s["session_tag"] if "session_tag" in s else None) or datetime.now().strftime("session_%Y%m%d_%H%M%S")

    s["wds_initialized"] = True
    s["session_tag"] = session_tag
    s["applied_yaml_sig"] = None
    s["_wds_extra_keys"] = {}
    s["_wds_section_extras"] = {}
    s["_wds_two_tank_extras"] = {}
    s["_wds_reg_provenance_override"] = None
    s["_drainage_extra_keys"] = {}
    s["_drainage_section_extras"] = {}
    s["_drainage_node_extras"] = {}
    s["_drainage_reach_extras"] = {}

    proj = tpl["project"]
    s["proj_title"] = proj["title"]
    s["proj_municipality"] = proj["municipality"]
    s["proj_crs_epsg"] = proj["crs_epsg"]
    s["proj_author"] = proj["author"]
    s["proj_assumptions"] = "\n".join(tpl.get("assumptions", []))
    out_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    default_out = str(WORKSPACE_RUNS_DIR / f"{_slugify(proj['municipality'])}_{out_ts}")
    s["_auto_output_dir_ts"] = out_ts
    s["_auto_output_dir_str"] = default_out
    s["output_dir_str"] = default_out

    topo = tpl["topology"]
    gis_tpl = topo.get("gis_synthesis") or {}
    s["use_legacy_inp_mode"] = False
    s["gis_links_path"] = ""
    s["gis_links_name"] = ""
    s["gis_nodes_path"] = ""
    s["gis_nodes_name"] = ""
    s["gis_dem_path"] = ""
    s["gis_dem_name"] = ""
    s["gis_sources_df"] = _default_sources_df(
        gis_tpl.get("sources") or [{"id": "R1", "x": 500000.0, "y": 4200000.0, "elev_m": None, "min_head_m": 103.3, "max_head_m": 104.0}]
    )
    tk_tpl = gis_tpl.get("tank_site") or {"id": "T1", "x": 500000.0, "y": 4200000.0, "z_min_m": 100.0}
    s["gis_tank_x"] = float(tk_tpl.get("x", 500000.0))
    s["gis_tank_y"] = float(tk_tpl.get("y", 4200000.0))
    s["tab3_tank_x"] = float(tk_tpl.get("x", 500000.0))
    s["tab3_tank_y"] = float(tk_tpl.get("y", 4200000.0))
    s["gis_tank_z_from_dem"] = tk_tpl.get("z_min_m") is None
    s["auto_select_tank_site"] = True
    s["tab1_auto_select_tank_site"] = True
    s["auto_tank_applied_sig"] = ""
    s["auto_tank_selection"] = None
    s["drain_outfall_x"] = None
    s["drain_outfall_y"] = None
    s["drain_outfall_elev"] = None
    s["map_click_target_tab1"] = "Set Head Tank (T1)"
    s["map_click_target_tab3"] = "Set Head Tank (T1)"
    s["last_map_click_sig"] = ""
    s["gis_snap_tol"] = float(gis_tpl.get("snap_tolerance_m", 2.0))
    s["gis_use_3d_len"] = bool(gis_tpl.get("use_3d_length", True))
    s["gis_sinuosity"] = float(gis_tpl.get("sinuosity_factor", 1.0))
    s["gis_alloc_method"] = str(gis_tpl.get("demand_allocation_method", "proportional_weights"))

    s["spatial_acq_mode"] = SPATIAL_MODE_AUTO
    s["auto_place_name"] = ""
    s["auto_urban_core_km"] = 2.5
    s["auto_bbox_min_lat"] = 0.0
    s["auto_bbox_min_lon"] = 0.0
    s["auto_bbox_max_lat"] = 0.0
    s["auto_bbox_max_lon"] = 0.0
    s["auto_dem_dataset"] = "copernicus_glo30"
    s["auto_gem15_use_ee"] = False
    s["auto_gem15_ee_project"] = ""
    s["gem15_building_stats"] = None
    s["auto_acq_result"] = None
    s["auto_acq_error"] = ""

    disc_tpl = topo.get("discretization") or {}
    s["disc_enabled"] = bool(disc_tpl.get("enabled", False))
    s["disc_l_max"] = float(disc_tpl.get("max_reach_length_m", 200.0))
    s["disc_dz_max"] = float(disc_tpl.get("max_elevation_step_m", 10.0))
    s["disc_l_min"] = float(disc_tpl.get("min_reach_length_m", 10.0))

    s["starter_inp_path"] = ""
    s["starter_inp_name"] = ""
    s["starter_model_raw"] = None
    s["starter_parse_error"] = None
    s["legacy_dem_csv_path"] = ""
    s["legacy_osm_csv_path"] = ""

    s["topo_source_id"] = topo.get("source_reservoir_id") or ""
    s["topo_tank_id"] = topo.get("tank_id") or "T1"
    s["topo_inflow_node_id"] = topo.get("inflow_node_id") or "INFLOW_NODE"
    s["topo_primary_feed_id"] = topo.get("primary_feed_pipe_id") or ""

    s["data_provenance"] = {}
    s["wgs84_lon"] = 15.0
    s["wgs84_lat"] = 38.0
    s["manual_epsg_override"] = ""
    s["utm_detection_result"] = None
    s["osm_city_query"] = ""
    s["osm_bbox_south"] = 0.0
    s["osm_bbox_west"] = 0.0
    s["osm_bbox_north"] = 0.0
    s["osm_bbox_east"] = 0.0
    s["dem_api_dataset"] = "copernicus_glo30"
    s["pop_dataset_citation"] = ""
    s["pop_alloc_preview"] = None

    demo = tpl["demographics"]
    res_p = int(demo.get("resident_population", demo["population"]))
    flt_p = int(demo.get("floating_population", 0))
    res_q = float(demo.get("resident_per_capita_lpd", demo["per_capita_demand_lpd"]))
    s["demo_population"] = res_p
    s["demo_q_cap"] = res_q
    s["demo_no_floating"] = flt_p == 0
    s["demo_floating_pop"] = flt_p
    s["demo_floating_same_unit"] = bool(demo.get("floating_same_unit_demand", True))
    s["demo_floating_q_cap"] = float(demo.get("floating_per_capita_lpd", res_q))
    s["demo_floating_alloc_mode"] = str(demo.get("floating_allocation_mode", "uniform_proportional"))
    s["demo_floating_zone_nodes_str"] = ", ".join(str(x) for x in (demo.get("floating_zone_nodes") or []))
    s["demo_floating_manual_weights_json"] = json.dumps(demo.get("floating_manual_weights") or {}, indent=2)
    s["demo_alpha_h"] = float(demo["peak_hourly_factor"])
    s["demo_alpha_min"] = float(demo["min_hourly_factor"])
    s["demo_allow_uniform"] = bool(demo.get("allow_uniform_demand_fallback", False))
    s["pattern_df"] = _default_pattern_df(demo["hourly_pattern_24h"])
    s["diurnal_manual_unlocked"] = False
    s["diurnal_source_label"] = "Template baseline (upload a diurnal file or click 'Enter / edit manually')"

    s["siting_dhf_max"] = 5.0
    s["siting_preview_zmin"] = 85.0
    s["siting_preview_zmax"] = 105.0
    src = tpl["source_and_storage"]
    s["spring_inflow_val"] = float(src["spring_inflow_lps"])
    s["source_yield_basis"] = str(src.get("source_yield_basis") or "measured_transmission_yield")
    s["source_head_override"] = src.get("source_head_m") is not None
    s["source_head_val"] = float(src["source_head_m"]) if src.get("source_head_m") is not None else float(src["tank_h_max_head_m"])
    s["pump_efficiency"] = float(src.get("pump_efficiency", 0.75))
    s["eps_convert_tank"] = bool(src.get("eps_convert_reservoir_to_tank", True))
    s["tank_z_min"] = float(src["tank_bottom_elev_m"])
    s["tank_h_min"] = float(src["tank_h_min_m"])
    s["tank_h_max"] = float(src["tank_h_max_m"])
    s["tank_init_val"] = float(src["tank_init_level_m"])
    s["initial_level_basis"] = str(src.get("initial_level_basis") or "operational_midnight_setpoint")
    s["tank_h_min_head"] = float(src["tank_h_min_head_m"])
    s["tank_h_max_head"] = float(src["tank_h_max_head_m"])
    tgeom = (tpl.get("tank") or {}).get("geometry") or {}
    s["tank_geom_shape"] = str(tgeom.get("shape", "circular"))
    s["tank_geom_compartments"] = int(tgeom.get("compartments", 1))
    s["tank_geom_ar_mode"] = str(tgeom.get("aspect_ratio_mode", "optimal_wall"))
    s["tank_geom_lw_ratio"] = float(tgeom.get("length_to_width_ratio") or 1.5)
    ff = src["firefighting"]
    s["ff_n_hydrants"] = int(ff["n_hydrants"])
    s["ff_flow_lps"] = float(ff["flow_per_hydrant_lps"])
    s["ff_combined_flow"] = bool(ff.get("combined_flow", False))
    s["ff_duration_h"] = float(ff["duration_hours"])
    s["emergency_reserve_h"] = float(src["emergency_reserve_hours"])

    tt_tpl = src.get("two_tank_supply") or {}
    s["two_tank_enabled"] = bool(tt_tpl.get("enabled", False))
    s["two_tank_spring_id"] = str(tt_tpl.get("spring_tank_id") or "T_SPRING")
    s["two_tank_head_id"] = str(tt_tpl.get("head_tank_id") or "T_HEAD")
    s["two_tank_pipe_id"] = str(tt_tpl.get("adduction_pipe_id") or "P_ADDUCTION")
    s["two_tank_spring_x"] = float(tt_tpl["spring_x"]) if tt_tpl.get("spring_x") is not None else 0.0
    s["two_tank_spring_y"] = float(tt_tpl["spring_y"]) if tt_tpl.get("spring_y") is not None else 0.0
    s["two_tank_spring_elev"] = float(tt_tpl["spring_elev_m"]) if tt_tpl.get("spring_elev_m") is not None else 0.0
    s["two_tank_spring_depth"] = float(tt_tpl.get("spring_water_depth_m", 1.5))
    s["two_tank_v_target"] = float(tt_tpl.get("adduction_target_velocity_mps", 1.0))
    s["two_tank_minor_k"] = float(tt_tpl.get("adduction_minor_loss_k", 2.0))

    pipes = tpl["pipes"]
    s["pipe_headloss"] = str(pipes["headloss_formula"]).upper()
    s["pipe_base_rough"] = float(pipes["baseline_roughness"])
    s["pipe_rem_rough"] = float(pipes["remediated_roughness"])
    s["pipe_aging_eps"] = float(pipes["aging_roughness_mm"])
    s["pipe_minor_k"] = float(pipes.get("minor_loss_k", 0.0))
    s["pipe_v_design"] = float(pipes["design_velocity_mps"])
    s["pipe_sizing_basis"] = str(pipes.get("sizing_basis", "internal_bore"))
    s["pipe_overflow_policy"] = str(pipes.get("catalog_overflow_policy", "error"))
    s["catalog_df"] = _default_catalog_df(pipes["material_table"], float(pipes["remediated_roughness"]))
    s["pipe_upgrades_json"] = json.dumps(pipes.get("pipe_upgrades") or {}, indent=2)

    crit = tpl["criteria"]
    s["crit_p_min"] = float(crit["p_min_m"])
    s["crit_p_max"] = float(crit["p_max_m"])
    s["crit_dh_max"] = float(crit["delta_h_max_m"])
    s["crit_v_max"] = float(crit["v_max_mps"])
    s["crit_u_sc"] = float(crit["u_sc_mps"])
    s["crit_eps_tol"] = float(crit.get("eps_recovery_tol_m", 0.02))
    s["crit_swmm_tol"] = float(crit.get("swmm_continuity_tol_pct", 1.0))
    s["criteria_manual_unlocked"] = False
    s["criteria_source_label"] = "Template baseline (upload a design-code file or click 'Enter / edit manually')"

    zon = tpl["zoning"]
    s["zoning_mode"] = str(zon.get("mode", "auto"))
    s["zoning_hl_margin"] = float(zon.get("headloss_margin_m", 0.0))
    s["zoning_p_buffer"] = float(zon.get("pressure_buffer_m", 0.0))
    s["zoning_manual_zones_yaml"] = yaml.safe_dump(zon.get("zones", []), sort_keys=False)
    s["zoning_manual_prvs_yaml"] = yaml.safe_dump(zon.get("prvs", []), sort_keys=False)

    cal = tpl["calibration"]
    s["cal_max_iter"] = int(cal.get("max_iterations", 20))
    s["cal_stag_lim"] = int(cal.get("stagnation_limit", 3))
    s["cal_non_conv_policy"] = str(cal.get("non_convergence_policy", "error"))
    s["run_auto_calibrate"] = True
    s["run_auto_upsize"] = True

    dtpl = load_drainage_config_template()
    dh = dtpl["hydrology"]
    dpl = dh["power_law"]
    dsub = dpl["subhourly_scaling"]
    dsan = dtpl["sanitary"]
    dcrit = dtpl["criteria"]
    dnet = dtpl["network"]

    s["execution_mode"] = MODE_FULL_CYCLE
    s["drain_system_type"] = str(dtpl.get("system_type", "combined"))
    s["drain_idf_mode"] = str(dh.get("idf_mode", "power_law"))
    s["drain_a_param"] = float(dpl["a_mm_hr_pow"])
    s["drain_n_exp"] = float(dpl["n_exponent"])
    s["drain_sub_enabled"] = bool(dsub.get("enabled", False))
    s["drain_sub_preset"] = str(dsub.get("regional_preset") or "custom")
    s["drain_beta1"] = float(dsub.get("beta_1", 0.45))
    s["drain_beta2"] = float(dsub.get("beta_2", 0.05))
    p60_init = float(dsub.get("p60_med_mm", dsub.get("mu_1h_mm", 30.0)))
    s["drain_p60_med"] = p60_init
    s["drain_mu1h"] = p60_init

    dgev = dh.get("gev_simple_scaling") or {}
    s["drain_gev_mu1h"] = float(dgev.get("mu_1h_mm", 28.0))
    s["drain_gev_sigma1h"] = float(dgev.get("sigma_1h_mm", 8.5))
    s["drain_gev_xi1h"] = float(dgev.get("xi_1h", 0.10))
    s["drain_gev_return_period"] = float(dgev.get("return_period_yr", 10.0))
    s["drain_gev_use_direct_n"] = dgev.get("scaling_exponent_n") is not None
    s["drain_gev_direct_n"] = float(dgev.get("scaling_exponent_n", 0.40))
    s["drain_gev_use_n_long"] = dgev.get("n_long_duration_exponent") is not None
    s["drain_gev_n_long"] = float(dgev.get("n_long_duration_exponent", 0.35))

    dsaf = dpl.get("sampling_adjustment") or dh.get("sampling_adjustment") or {}
    saf_factor_init = float(dsaf.get("factor", 1.0))
    raw_saf_preset_init = dsaf.get("preset")
    if raw_saf_preset_init is None or not str(raw_saf_preset_init).strip():
        s["drain_saf_preset"] = "custom" if abs(saf_factor_init - 1.0) > 1e-9 else "none"
    else:
        s["drain_saf_preset"] = str(raw_saf_preset_init).strip().lower()
    s["drain_saf_factor"] = saf_factor_init
    s["drain_saf_apply_p60"] = bool(dsaf.get("apply_saf_to_p60_med", abs(saf_factor_init - 1.0) > 1e-9))

    s["drain_idf_df"] = pd.DataFrame(dh["direct_idf_table"])
    s["drain_idf_interp"] = str(dh.get("idf_interpolation", "log_log"))
    s["drain_idf_oor"] = str(dh.get("idf_out_of_range_policy", "error"))
    s["drain_idf_manual_unlocked"] = False
    s["drain_idf_source_label"] = "Template baseline (upload an IDF file or click 'Enter / edit manually')"

    s["drain_runoff_mode"] = str(dh.get("runoff_mode", "scs_cn"))
    s["drain_scs_lambda"] = float(dh.get("scs_lambda_ia", 0.20))
    s["drain_derive_cn"] = bool(dh.get("derive_cn_from_phi", False))
    s["drain_entry_time_min"] = float(dh.get("entry_time_min", 8.0))
    s["drain_wave_celerity_factor"] = float(dh.get("wave_celerity_factor", 1.0))
    s["drain_lookup_citation"] = str(dh.get("runoff_lookup_citation") or "")
    s["drain_lookup_json"] = json.dumps(dh.get("runoff_lookup_table") or {}, indent=2)

    s["drain_wds_summary_json"] = dsan.get("wds_summary_json")
    s["drain_wds_return_factor"] = float(dsan.get("wds_return_factor", 0.80))
    s["drain_san_peak_factor"] = float(dsan.get("peak_factor", 1.50))
    s["drain_per_capita_return_lpd"] = float(dsan.get("per_capita_return_lpd", 200.0))

    s["drain_max_fill"] = float(dcrit["max_filling_ratio"])
    s["drain_v_min"] = float(dcrit["v_min_mps"])
    s["drain_v_max"] = float(dcrit["v_max_mps"])
    s["drain_min_cover"] = float(dcrit["min_cover_m"])
    s["drain_max_trench"] = float(dcrit["max_trench_depth_m"])
    s["drain_max_drop"] = float(dcrit["max_invert_drop_m"])
    s["drain_min_slope"] = float(dcrit["min_slope"])
    s["drain_swmm_tol"] = float(dcrit.get("swmm_continuity_tol_pct", 1.0))
    s["drain_allow_flood"] = bool(dcrit.get("allow_node_flooding", False))

    s["drain_catalog_df"] = _default_drainage_catalog_df(dtpl["pipe_catalog"])
    s["drain_nodes_df"] = _default_drainage_nodes_df(dnet["nodes"])
    s["drain_reaches_df"] = _default_drainage_reaches_df(dnet["reaches"])
    s["drain_net_manual_unlocked"] = False
    s["drain_net_source_label"] = "Template baseline (upload a catchment file or click 'Enter / edit manually')"
    s["drain_synced_wds_sig"] = ""
    s["_auto_sync_drainage_pending"] = False

    s["active_run_dir"] = ""
    s["last_run_stdout"] = ""
    s["last_run_error"] = None
    s["last_run_diagnostics"] = None

    s["auto_use_admin_polygon"] = False
    s["auto_apply_spike_filter"] = True
    s["auto_bypass_osm_cache"] = False
    s["auto_geotiff_override_path"] = ""
    s["auto_geotiff_override_name"] = ""
    s["auto_geotiff_source_path"] = ""
    s["auto_geotiff_upload_sig"] = ""
    s["auto_geotiff_clip_info"] = None
    s["auto_geotiff_error"] = ""
    s["gis_dem_upload_sig"] = ""
    s["gis_dem_clip_info"] = None
    s["gis_dem_disk_error"] = ""
    s["auto_local_pbf_path"] = ""
    s["auto_local_pbf_name"] = ""
    s["auto_pbf_status"] = ""
    s["auto_pbf_error"] = ""
    s["auto_acq_nodes"] = {}
    s["auto_acq_links"] = []
    s["critical_facilities"] = []
    s["critical_facilities_base"] = []
    if "crit_fac_editor" in s:
        del s["crit_fac_editor"]
    s["boundary_clipped_node_count"] = 0
    s["spike_filter_audit"] = None
    s["dem_sigma_override_enabled"] = False
    s["dem_sigma_override_m"] = 0.0

    s["tab1_citation_presets_multiselect"] = [data_acquisition.PRESET_ITALY_NATIONAL]
    s["reg_standard_select"] = data_acquisition.PRESET_MANUAL_SPEC
    s["reg_loaded_preset_name"] = data_acquisition.PRESET_MANUAL_SPEC
    s["reg_citation_rationale"] = data_acquisition.BUILTIN_REGULATORY_STANDARDS[0]["citation_rationale"]
    s["custom_std_name"] = ""

    s["n1_enabled"] = False
    s["n1_p_min_emerg"] = 5.0
    s["n1_p_min_crit"] = 12.0
    s["n1_demand_basis"] = "Q_g_max"
    s["n1_max_segment_len"] = 400.0
    s["n1_top_k"] = 8
    s["n1_critical_node_ids"] = []
    s["baseline_snapshot"] = None
    s["workspace_profile"] = str(profile or "custom_city")
    s["altofonte_scenario"] = "project_design"
    s["altofonte_metadata"] = None
    s["demo_daily_peak_factor"] = 1.453674
    s["ff_mode"] = "fixed"
    s["transmission_cfg"] = {"enabled": False}
    s["drain_v_dwf_min"] = float(dcrit.get("v_dwf_min_mps", dcrit["v_min_mps"]))
    s["drain_prefer_dwf"] = bool(dcrit.get("prefer_dwf_self_cleansing", False))
    s["drain_swmm_storm_mode"] = str(dh.get("swmm_storm_mode", "direct_inflow"))
    s["drain_design_storm_enabled"] = False
    s["drain_design_storm_shape"] = "triangular"
    s["drain_design_storm_dur_min"] = 20.0
    s["drain_design_storm_dt_min"] = 2.0
    s["drain_design_storm_r"] = 0.50
    s["drain_design_storm_depth_mm"] = 37.2
    s["drain_hydraulic_formula"] = str(dcrit.get("hydraulic_formula", "manning_strickler"))
    s["drain_climate_change_factor"] = float(dh.get("climate_change_factor", 1.0))

    if profile == "altofonte_project":
        load_altofonte_workspace_to_state(scenario="project_design", state=s)
        return
    if profile == "altofonte_prga_2008":
        load_altofonte_workspace_to_state(scenario="prga_2008_all02", state=s)
        return

    s["_persisted_widget_shadow"] = {
        k: s[k] for k in _CONDITIONAL_WIDGET_KEYS if k in s
    }


def build_wds_configuration_from_state(
    state: Optional[MutableMapping[str, Any]] = None,
) -> Tuple[WdsConfiguration, List[str]]:
    """Construct a typed WdsConfiguration from Streamlit session state."""
    s = _resolve_state(state)
    parse_warnings: List[str] = []

    pat_df: pd.DataFrame = s["pattern_df"]
    pattern_list = [float(x) if pd.notna(x) else 0.0 for x in pat_df["Multiplier"].tolist()]

    cat_df: pd.DataFrame = s["catalog_df"]
    material_table: List[Dict[str, Any]] = []
    for _, row in cat_df.iterrows():
        if pd.isna(row.get("dn")) and pd.isna(row.get("de_mm")) and not str(row.get("material") or "").strip():
            continue
        entry: Dict[str, Any] = {
            "dn": float(row["dn"]) if pd.notna(row.get("dn")) else None,
            "de_mm": float(row["de_mm"]) if pd.notna(row.get("de_mm")) else None,
            "s_mm": float(row["s_mm"]) if pd.notna(row.get("s_mm")) else None,
            "material": str(row.get("material") or "").strip(),
        }
        if "pn_bar" in row and pd.notna(row.get("pn_bar")):
            entry["pn_bar"] = float(row["pn_bar"])
        if "roughness" in row and pd.notna(row.get("roughness")):
            entry["roughness"] = float(row["roughness"])
        material_table.append(entry)

    src_df: pd.DataFrame = s["gis_sources_df"]
    gis_sources: List[Dict[str, Any]] = []
    for _, row in src_df.iterrows():
        sid = str(row.get("id") or "").strip()
        if not sid and pd.isna(row.get("x")) and pd.isna(row.get("y")):
            continue
        gis_sources.append({
            "id": sid,
            "x": float(row["x"]) if pd.notna(row.get("x")) else None,
            "y": float(row["y"]) if pd.notna(row.get("y")) else None,
            "elev_m": float(row["elev_m"]) if pd.notna(row.get("elev_m")) else None,
            "min_head_m": float(row["min_head_m"]) if pd.notna(row.get("min_head_m")) else None,
            "max_head_m": float(row["max_head_m"]) if pd.notna(row.get("max_head_m")) else None,
        })

    pipe_upgrades: Dict[str, Any] = {}
    raw_up = (s.get("pipe_upgrades_json") or "").strip()
    if raw_up:
        try:
            parsed_up = json.loads(raw_up)
            if isinstance(parsed_up, dict):
                pipe_upgrades = parsed_up
            else:
                parse_warnings.append("Manual pipe_upgrades JSON must be an object mapping {pipe_id: dn_mm}.")
        except Exception as exc:
            parse_warnings.append(f"Invalid pipe_upgrades JSON: {exc}")

    manual_zones: List[Dict[str, Any]] = []
    manual_prvs: List[Dict[str, Any]] = []
    if s["zoning_mode"] == "manual":
        try:
            mz = yaml.safe_load(s.get("zoning_manual_zones_yaml") or "[]")
            manual_zones = mz if isinstance(mz, list) else []
        except Exception as exc:
            parse_warnings.append(f"Invalid manual zones YAML: {exc}")
        try:
            mp = yaml.safe_load(s.get("zoning_manual_prvs_yaml") or "[]")
            manual_prvs = mp if isinstance(mp, list) else []
        except Exception as exc:
            parse_warnings.append(f"Invalid manual PRVs YAML: {exc}")

    spring_inflow_lps = float(s["spring_inflow_val"])
    source_yield_basis = str(s.get("source_yield_basis") or "").strip()
    tank_init_level_m = float(s["tank_init_val"])
    initial_level_basis = str(s.get("initial_level_basis") or "").strip()

    assumptions = [ln.strip() for ln in (s.get("proj_assumptions") or "").splitlines() if ln.strip()]
    use_legacy = bool(s.get("use_legacy_inp_mode", False))

    disc_block: Dict[str, Any] = {
        "enabled": bool(s.get("disc_enabled", False)),
        "max_reach_length_m": float(s.get("disc_l_max", 200.0)),
        "max_elevation_step_m": float(s.get("disc_dz_max", 10.0)),
        "min_reach_length_m": float(s.get("disc_l_min", 10.0)),
    }
    wds_sec_extras = s.get("_wds_section_extras")
    _merge_section_extra(disc_block, wds_sec_extras, "topology.discretization")

    eff_tank_id = (
        (s.get("two_tank_head_id") or "T_HEAD").strip()
        if s.get("two_tank_enabled", False)
        else (s.get("topo_tank_id") or "T1").strip()
    )

    topo_block: Dict[str, Any] = {
        "input_mode": "legacy_inp" if use_legacy else "gis_synthesis",
        "gis_synthesis": {
            "nodes_file": s.get("gis_nodes_path") or None,
            "links_file": s.get("gis_links_path") or None,
            "dem_file": s.get("gis_dem_path") or None,
            "sources": gis_sources,
            "tank_site": {
                "id": eff_tank_id,
                "x": float(s["gis_tank_x"]),
                "y": float(s["gis_tank_y"]),
                "z_min_m": None if s.get("gis_tank_z_from_dem", False) else float(s["tank_z_min"]),
            },
            "snap_tolerance_m": float(s["gis_snap_tol"]),
            "use_3d_length": bool(s["gis_use_3d_len"]),
            "sinuosity_factor": float(s["gis_sinuosity"]),
            "demand_allocation_method": str(s["gis_alloc_method"]),
            "discretization": copy.deepcopy(disc_block),
        },
        "discretization": disc_block,
        "starter_inp": s.get("starter_inp_path") or None,
        "dem_elevations_csv": s.get("legacy_dem_csv_path") or None,
        "osm_lengths_csv": s.get("legacy_osm_csv_path") or None,
        "source_reservoir_id": (s.get("topo_source_id") or "").strip() or None,
        "tank_id": eff_tank_id,
        "inflow_node_id": (s.get("topo_inflow_node_id") or "INFLOW_NODE").strip(),
        "primary_feed_pipe_id": (s.get("topo_primary_feed_id") or "").strip() or None,
    }
    _merge_section_extra(topo_block["gis_synthesis"], wds_sec_extras, "topology.gis_synthesis")
    _merge_section_extra(topo_block, wds_sec_extras, "topology")

    p_res_cfg = int(s["demo_population"])
    q_res_cfg = float(s["demo_q_cap"])
    p_flt_cfg = 0 if s.get("demo_no_floating", True) else int(s["demo_floating_pop"])
    same_unit_cfg = bool(s.get("demo_floating_same_unit", True))
    q_flt_cfg = q_res_cfg if same_unit_cfg else float(s["demo_floating_q_cap"])
    flt_alloc_mode = str(s.get("demo_floating_alloc_mode") or "uniform_proportional")
    flt_zone_nodes = [x.strip() for x in (s.get("demo_floating_zone_nodes_str") or "").split(",") if x.strip()]
    flt_manual_weights: Dict[str, Any] = {}
    if flt_alloc_mode == "manual_nodal" and p_flt_cfg > 0:
        try:
            parsed_fmw = json.loads((s.get("demo_floating_manual_weights_json") or "{}").strip() or "{}")
            if isinstance(parsed_fmw, dict):
                flt_manual_weights = parsed_fmw
            else:
                parse_warnings.append("Floating manual_nodal weights JSON must be an object mapping {node_id: weight}.")
        except Exception as exc:
            parse_warnings.append(f"Invalid floating_manual_weights JSON: {exc}")

    cfg: Dict[str, Any] = {
        "project": {
            "title": str(s["proj_title"]).strip(),
            "municipality": str(s["proj_municipality"]).strip(),
            "crs_epsg": str(s["proj_crs_epsg"]).strip(),
            "author": str(s["proj_author"]).strip() or "Water Resources Engineering Team",
        },
        "assumptions": assumptions,
        "demographics": {
            "resident_population": p_res_cfg,
            "resident_per_capita_lpd": q_res_cfg,
            "floating_population": p_flt_cfg,
            "floating_same_unit_demand": same_unit_cfg,
            "floating_per_capita_lpd": q_flt_cfg,
            "floating_allocation_mode": flt_alloc_mode,
            "floating_zone_nodes": flt_zone_nodes,
            "floating_manual_weights": flt_manual_weights,
            "population": p_res_cfg + p_flt_cfg,
            "per_capita_demand_lpd": q_res_cfg,
            "peak_hourly_factor": float(s["demo_alpha_h"]),
            "min_hourly_factor": float(s["demo_alpha_min"]),
            "daily_peak_factor": float(s.get("demo_daily_peak_factor", 1.453674)),
            "allow_uniform_demand_fallback": bool(s["demo_allow_uniform"]),
            "hourly_pattern_24h": pattern_list,
        },
        "topology": topo_block,
        "source_and_storage": {
            "spring_inflow_lps": spring_inflow_lps,
            "source_yield_basis": source_yield_basis,
            "source_head_m": float(s["source_head_val"]) if s.get("source_head_override") else None,
            "pump_efficiency": float(s["pump_efficiency"]),
            "eps_convert_reservoir_to_tank": bool(s["eps_convert_tank"]),
            "tank_bottom_elev_m": float(s["tank_z_min"]),
            "tank_h_min_m": float(s["tank_h_min"]),
            "tank_h_max_m": float(s["tank_h_max"]),
            "tank_init_level_m": tank_init_level_m,
            "initial_level_basis": initial_level_basis,
            "tank_h_min_head_m": float(s["tank_h_min_head"]),
            "tank_h_max_head_m": float(s["tank_h_max_head"]),
            "two_tank_supply": {
                "enabled": bool(s.get("two_tank_enabled", False)),
                "spring_tank_id": (s.get("two_tank_spring_id") or "T_SPRING").strip(),
                "head_tank_id": (s.get("two_tank_head_id") or "T_HEAD").strip(),
                "adduction_pipe_id": (s.get("two_tank_pipe_id") or "P_ADDUCTION").strip(),
                "spring_x": float(s.get("two_tank_spring_x", 0.0)),
                "spring_y": float(s.get("two_tank_spring_y", 0.0)),
                "spring_elev_m": float(s.get("two_tank_spring_elev", 0.0)),
                "spring_water_depth_m": float(s.get("two_tank_spring_depth", 1.5)),
                "adduction_target_velocity_mps": float(s.get("two_tank_v_target", 1.0)),
                "adduction_minor_loss_k": float(s.get("two_tank_minor_k", 2.0)),
            },
            "firefighting": {
                "mode": str(s.get("ff_mode", "fixed")),
                "n_hydrants": int(s["ff_n_hydrants"]),
                "flow_per_hydrant_lps": float(s["ff_flow_lps"]),
                "combined_flow": bool(s["ff_combined_flow"]),
                "duration_hours": float(s["ff_duration_h"]),
            },
            "emergency_reserve_hours": float(s["emergency_reserve_h"]),
        },
        "tank": {
            "geometry": {
                "shape": str(s["tank_geom_shape"]),
                "compartments": int(s["tank_geom_compartments"]),
                "aspect_ratio_mode": str(s["tank_geom_ar_mode"]),
                "length_to_width_ratio": (
                    float(s["tank_geom_lw_ratio"])
                    if s["tank_geom_shape"] == "rectangular"
                    and s["tank_geom_ar_mode"] == "explicit"
                    else None
                ),
            }
        },
        "pipes": {
            "headloss_formula": str(s["pipe_headloss"]).upper(),
            "baseline_roughness": float(s["pipe_base_rough"]),
            "remediated_roughness": float(s["pipe_rem_rough"]),
            "aging_roughness_mm": float(s["pipe_aging_eps"]),
            "minor_loss_k": float(s["pipe_minor_k"]),
            "design_velocity_mps": float(s["pipe_v_design"]),
            "sizing_basis": str(s["pipe_sizing_basis"]),
            "catalog_overflow_policy": str(s["pipe_overflow_policy"]),
            "material_table": material_table,
            "pipe_upgrades": pipe_upgrades,
        },
        "criteria": {
            "p_min_m": float(s["crit_p_min"]),
            "p_max_m": float(s["crit_p_max"]),
            "delta_h_max_m": float(s["crit_dh_max"]),
            "v_max_mps": float(s["crit_v_max"]),
            "u_sc_mps": float(s["crit_u_sc"]),
            "eps_recovery_tol_m": float(s["crit_eps_tol"]),
            "swmm_continuity_tol_pct": float(s["crit_swmm_tol"]),
        },
        "zoning": {
            "mode": str(s["zoning_mode"]),
            "headloss_margin_m": float(s["zoning_hl_margin"]),
            "pressure_buffer_m": float(s["zoning_p_buffer"]),
            "dem_vertical_uncertainty_m": (
                float(s["dem_sigma_override_m"])
                if s.get("dem_sigma_override_enabled")
                else None
            ),
            "zones": manual_zones,
            "prvs": manual_prvs,
        },
        "n_minus_1": {
            "enabled": bool(s.get("n1_enabled", False)),
            "p_min_emerg_m": float(s["n1_p_min_emerg"]) if float(s.get("n1_p_min_emerg", 0.0)) > 0 else None,
            "p_min_crit_m": float(s["n1_p_min_crit"]) if float(s.get("n1_p_min_crit", 0.0)) > 0 else None,
            "n_minus_1_demand_basis": str(s.get("n1_demand_basis") or "").strip() or None,
            "max_segment_length_m": float(s.get("n1_max_segment_len", 400.0)),
            "top_k": int(s.get("n1_top_k", 8)),
            "critical_node_ids": [str(x) for x in (s.get("n1_critical_node_ids") or [])],
        },
        "calibration": {
            "max_iterations": int(s["cal_max_iter"]),
            "stagnation_limit": int(s["cal_stag_lim"]),
            "non_convergence_policy": str(s["cal_non_conv_policy"]),
        },
        "data_provenance": copy.deepcopy(s.get("data_provenance") or {}),
    }

    tt_extras = s.get("_wds_two_tank_extras")
    if isinstance(tt_extras, Mapping):
        for tk_k, tk_v in tt_extras.items():
            if tk_k not in cfg["source_and_storage"]["two_tank_supply"]:
                cfg["source_and_storage"]["two_tank_supply"][str(tk_k)] = copy.deepcopy(tk_v)

    for sec_key, sec_target in (
        ("project", cfg["project"]),
        ("demographics", cfg["demographics"]),
        ("source_and_storage", cfg["source_and_storage"]),
        ("source_and_storage.firefighting", cfg["source_and_storage"]["firefighting"]),
        ("source_and_storage.two_tank_supply", cfg["source_and_storage"]["two_tank_supply"]),
        ("tank", cfg["tank"]),
        ("tank.geometry", cfg["tank"]["geometry"]),
        ("pipes", cfg["pipes"]),
        ("criteria", cfg["criteria"]),
        ("zoning", cfg["zoning"]),
        ("n_minus_1", cfg["n_minus_1"]),
        ("calibration", cfg["calibration"]),
    ):
        _merge_section_extra(sec_target, wds_sec_extras, sec_key)

    extra_wds = s.get("_wds_extra_keys")
    if isinstance(extra_wds, Mapping):
        for ek, ev in extra_wds.items():
            if ek not in cfg:
                cfg[str(ek)] = copy.deepcopy(ev)
    if s.get("baseline_snapshot") is not None:
        cfg["baseline_snapshot"] = copy.deepcopy(s["baseline_snapshot"])
    trans_block = s.get("transmission_cfg")
    if isinstance(trans_block, Mapping) and trans_block:
        cfg["transmission"] = copy.deepcopy(dict(trans_block))

    reg_snapshot_now = _criteria_n1_reg_snapshot(s)
    loaded_preset_nm = str(s.get("reg_loaded_preset_name") or data_acquisition.PRESET_MANUAL_SPEC)
    reg_override = s.get("_wds_reg_provenance_override")
    if (
        isinstance(reg_override, Mapping)
        and reg_override.get("preset_name") == loaded_preset_nm
        and reg_override.get("criteria_snapshot") == reg_snapshot_now
    ):
        cfg["data_provenance"]["regulatory_standard"] = copy.deepcopy(reg_override["regulatory_standard"])
        if reg_override.get("has_detail"):
            cfg["data_provenance"]["regulatory_standard_detail"] = copy.deepcopy(
                reg_override.get("regulatory_standard_detail")
            )
    else:
        reg_lib_now = data_acquisition.load_regulatory_standards()
        reg_prov_lbl, reg_prov_det = data_acquisition.compute_regulatory_provenance_label(
            loaded_preset_nm,
            reg_snapshot_now,
            reg_lib_now,
        )
        cfg["data_provenance"]["regulatory_standard"] = reg_prov_lbl
        cfg["data_provenance"]["regulatory_standard_detail"] = reg_prov_det
    if "critical_facilities" not in cfg["data_provenance"]:
        cfg["data_provenance"]["critical_facilities"] = {
            "source": "No_Critical_Facilities_In_Study_Area",
            "count": 0,
            "snapped_node_ids": [],
        }
    return WdsConfiguration.from_dict(cfg), parse_warnings


def build_config_from_state(
    state: Optional[MutableMapping[str, Any]] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """Construct a WDS Configuration dict from current Streamlit session state."""
    wds_obj, warns = build_wds_configuration_from_state(state=state)
    return wds_obj.to_dict(), warns


def build_drainage_configuration_from_state(
    state: Optional[MutableMapping[str, Any]] = None,
) -> Tuple[DrainageConfiguration, List[str]]:
    """Construct a typed DrainageConfiguration from current Streamlit session state."""
    s = _resolve_state(state)
    warns: List[str] = []

    idf_df: pd.DataFrame = s["drain_idf_df"]
    direct_idf_table: List[Dict[str, float]] = []
    for _, r in idf_df.iterrows():
        if pd.notna(r.get("duration_min")) and pd.notna(r.get("intensity_mm_hr")):
            direct_idf_table.append({
                "duration_min": float(r["duration_min"]),
                "intensity_mm_hr": float(r["intensity_mm_hr"]),
            })

    lookup_table: Dict[str, Any] = {}
    raw_lu = (s.get("drain_lookup_json") or "").strip()
    if raw_lu:
        try:
            parsed_lu = json.loads(raw_lu)
            if isinstance(parsed_lu, dict):
                lookup_table = parsed_lu
            else:
                warns.append("Drainage runoff_lookup_table JSON must be an object mapping land_use -> {HSG: value}.")
        except Exception as exc:
            warns.append(f"Invalid drainage lookup table JSON: {exc}")

    cat_df: pd.DataFrame = s["drain_catalog_df"]
    pipe_catalog: List[Dict[str, Any]] = []
    for _, r in cat_df.iterrows():
        lbl = str(r.get("label") or "").strip()
        mat = str(r.get("material") or "").strip()
        if not lbl and not mat:
            continue
        shape = str(r.get("shape") or "circular").strip().lower()
        entry: Dict[str, Any] = {
            "label": lbl,
            "shape": shape,
            "wall_thickness_mm": float(r["wall_thickness_mm"]) if pd.notna(r.get("wall_thickness_mm")) else 0.0,
            "material": mat,
        }
        if shape in {"box", "egg"}:
            if pd.notna(r.get("width_mm")):
                entry["width_mm"] = float(r["width_mm"])
            if pd.notna(r.get("height_mm")):
                entry["height_mm"] = float(r["height_mm"])
            if shape == "egg" and pd.notna(r.get("di_mm")):
                entry["di_mm"] = float(r["di_mm"])
        else:
            if pd.notna(r.get("dn_mm")):
                entry["dn_mm"] = float(r["dn_mm"])
            if pd.notna(r.get("di_mm")):
                entry["di_mm"] = float(r["di_mm"])
        if pd.notna(r.get("manning_n")):
            entry["manning_n"] = float(r["manning_n"])
        if pd.notna(r.get("strickler_ks")):
            entry["strickler_ks"] = float(r["strickler_ks"])
        pipe_catalog.append(entry)

    node_extras_map = s.get("_drainage_node_extras") if isinstance(s.get("_drainage_node_extras"), Mapping) else {}
    nodes_df: pd.DataFrame = s["drain_nodes_df"]
    nodes_list: List[Dict[str, Any]] = []
    for _, r in nodes_df.iterrows():
        nid = str(r.get("id") or "").strip()
        if not nid:
            continue
        ntype = str(r.get("type") or "manhole").strip().lower()
        nd_entry: Dict[str, Any] = {
            "id": nid,
            "type": ntype,
            "ground_elev_m": float(r["ground_elev_m"]) if pd.notna(r.get("ground_elev_m")) else None,
        }
        nd_extra_rec = node_extras_map.get(nid)
        if isinstance(nd_extra_rec, Mapping):
            nd_extra_fields = nd_extra_rec.get("node")
            if isinstance(nd_extra_fields, Mapping):
                for ek, ev in nd_extra_fields.items():
                    if ek not in nd_entry and ek != "catchment":
                        nd_entry[str(ek)] = copy.deepcopy(ev)
        if ntype != "outfall":
            catch: Dict[str, Any] = {
                "area_ha": float(r["area_ha"]) if pd.notna(r.get("area_ha")) else 0.0,
                "population": float(r["population"]) if pd.notna(r.get("population")) else 0.0,
                "sanitary_base_lps": float(r["sanitary_base_lps"]) if pd.notna(r.get("sanitary_base_lps")) else 0.0,
            }
            if pd.notna(r.get("cn")):
                catch["cn"] = float(r["cn"])
            if pd.notna(r.get("phi")):
                catch["phi"] = float(r["phi"])
            if isinstance(nd_extra_rec, Mapping):
                c_extra_fields = nd_extra_rec.get("catchment")
                if isinstance(c_extra_fields, Mapping):
                    for ck, cv in c_extra_fields.items():
                        if ck not in catch:
                            catch[str(ck)] = copy.deepcopy(cv)
            nd_entry["catchment"] = catch
        nodes_list.append(nd_entry)

    reach_extras_map = s.get("_drainage_reach_extras") if isinstance(s.get("_drainage_reach_extras"), Mapping) else {}
    reaches_df: pd.DataFrame = s["drain_reaches_df"]
    reaches_list: List[Dict[str, Any]] = []
    for _, r in reaches_df.iterrows():
        rid = str(r.get("id") or "").strip()
        if not rid:
            continue
        r_entry: Dict[str, Any] = {
            "id": rid,
            "node_from": str(r.get("node_from") or "").strip(),
            "node_to": str(r.get("node_to") or "").strip(),
            "length_m": float(r["length_m"]) if pd.notna(r.get("length_m")) else None,
        }
        r_extra_fields = reach_extras_map.get(rid)
        if isinstance(r_extra_fields, Mapping):
            for rk, rv in r_extra_fields.items():
                if rk not in r_entry:
                    r_entry[str(rk)] = copy.deepcopy(rv)
        reaches_list.append(r_entry)

    from drainage.drainage_hydrology import BONACCORSO_2020_SICILY_SUBREGIONS, MORBIDELLI_2017_SAF_1H_PRESETS

    preset_raw = str(s.get("drain_sub_preset") or "custom").strip().lower()
    regional_preset = None if preset_raw in {"", "custom", "none", "null"} else preset_raw
    if regional_preset in BONACCORSO_2020_SICILY_SUBREGIONS:
        p_meta = BONACCORSO_2020_SICILY_SUBREGIONS[regional_preset]
        b1_val = float(p_meta["beta_1"])
        b2_val = float(p_meta["beta_2"])
    else:
        b1_val = float(s["drain_beta1"])
        b2_val = float(s["drain_beta2"])

    p60_val = float(s.get("drain_p60_med", s.get("drain_mu1h", 30.0)))
    saf_preset = str(s.get("drain_saf_preset") or "none").strip().lower()
    if saf_preset in MORBIDELLI_2017_SAF_1H_PRESETS:
        saf_factor = float(MORBIDELLI_2017_SAF_1H_PRESETS[saf_preset])
    else:
        saf_factor = float(s.get("drain_saf_factor", 1.0))
    saf_apply_p60 = bool(s.get("drain_saf_apply_p60", abs(saf_factor - 1.0) > 1e-9))

    sampling_adjustment = {
        "preset": saf_preset,
        "factor": saf_factor,
        "apply_saf_to_p60_med": saf_apply_p60,
    }
    subhourly_pl = {
        "enabled": bool(s["drain_sub_enabled"]),
        "regional_preset": regional_preset,
        "beta_1": b1_val,
        "beta_2": b2_val,
        "p60_med_mm": p60_val,
    }
    gev_block: Dict[str, Any] = {
        "mu_1h_mm": float(s.get("drain_gev_mu1h", 28.0)),
        "sigma_1h_mm": float(s.get("drain_gev_sigma1h", 8.5)),
        "xi_1h": float(s.get("drain_gev_xi1h", 0.10)),
        "return_period_yr": float(s.get("drain_gev_return_period", 10.0)),
        "sampling_adjustment": dict(sampling_adjustment),
    }
    if bool(s.get("drain_gev_use_direct_n", False)):
        gev_block["scaling_exponent_n"] = float(s.get("drain_gev_direct_n", 0.40))
    else:
        gev_block["subhourly_scaling"] = {
            "enabled": True,
            "regional_preset": regional_preset,
            "beta_1": b1_val,
            "beta_2": b2_val,
            "p60_med_mm": p60_val,
        }
    if bool(s.get("drain_gev_use_n_long", False)):
        gev_block["n_long_duration_exponent"] = float(s.get("drain_gev_n_long", 0.35))

    cfg_d: Dict[str, Any] = {
        "project": {
            "title": str(s["proj_title"]).strip(),
            "municipality": str(s["proj_municipality"]).strip(),
            "crs_epsg": str(s["proj_crs_epsg"]).strip(),
            "author": str(s["proj_author"]).strip() or "Urban Drainage Engineering Team",
        },
        "system_type": str(s["drain_system_type"]).strip().lower(),
        "hydrology": {
            "idf_mode": str(s["drain_idf_mode"]).strip().lower(),
            "power_law": {
                "a_mm_hr_pow": float(s["drain_a_param"]),
                "n_exponent": float(s["drain_n_exp"]),
                "subhourly_scaling": subhourly_pl,
                "sampling_adjustment": dict(sampling_adjustment),
            },
            "gev_simple_scaling": gev_block,
            "direct_idf_table": direct_idf_table,
            "idf_interpolation": str(s["drain_idf_interp"]),
            "idf_out_of_range_policy": str(s["drain_idf_oor"]),
            "runoff_mode": str(s["drain_runoff_mode"]).strip().lower(),
            "scs_lambda_ia": float(s["drain_scs_lambda"]),
            "runoff_lookup_citation": (s.get("drain_lookup_citation") or "").strip() or None,
            "runoff_lookup_table": lookup_table,
            "derive_cn_from_phi": bool(s["drain_derive_cn"]),
            "entry_time_min": float(s["drain_entry_time_min"]),
            "wave_celerity_factor": float(s.get("drain_wave_celerity_factor", 1.0)),
            "climate_change_factor": float(s.get("drain_climate_change_factor", 1.0)),
            "swmm_storm_mode": str(s.get("drain_swmm_storm_mode", "direct_inflow")),
            "design_storm": {
                "enabled": bool(s.get("drain_design_storm_enabled", False)),
                "shape": str(s.get("drain_design_storm_shape", "triangular")),
                "duration_min": float(s.get("drain_design_storm_dur_min", 20.0)),
                "dt_min": float(s.get("drain_design_storm_dt_min", 2.0)),
                "peak_ratio_r": float(s.get("drain_design_storm_r", 0.50)),
                "total_depth_mm": float(s.get("drain_design_storm_depth_mm", 37.2)),
            },
        },
        "sanitary": {
            "wds_summary_json": s.get("drain_wds_summary_json"),
            "wds_return_factor": float(s["drain_wds_return_factor"]),
            "peak_factor": float(s["drain_san_peak_factor"]),
            "per_capita_return_lpd": float(s["drain_per_capita_return_lpd"]),
        },
        "criteria": {
            "max_filling_ratio": float(s["drain_max_fill"]),
            "v_min_mps": float(s["drain_v_min"]),
            "v_dwf_min_mps": float(s.get("drain_v_dwf_min", s["drain_v_min"])),
            "prefer_dwf_self_cleansing": bool(s.get("drain_prefer_dwf", False)),
            "v_max_mps": float(s["drain_v_max"]),
            "min_cover_m": float(s["drain_min_cover"]),
            "max_trench_depth_m": float(s["drain_max_trench"]),
            "max_invert_drop_m": float(s["drain_max_drop"]),
            "min_slope": float(s["drain_min_slope"]),
            "hydraulic_formula": str(s.get("drain_hydraulic_formula", "manning_strickler")),
            "swmm_continuity_tol_pct": float(s["drain_swmm_tol"]),
            "allow_node_flooding": bool(s["drain_allow_flood"]),
        },
        "discretization": {
            "enabled": bool(s.get("disc_enabled", False)),
            "max_reach_length_m": float(s.get("disc_l_max", 200.0)),
            "max_elevation_step_m": float(s.get("disc_dz_max", 10.0)),
            "min_reach_length_m": float(s.get("disc_l_min", 10.0)),
        },
        "pipe_catalog": pipe_catalog,
        "network": {
            "nodes": nodes_list,
            "reaches": reaches_list,
        },
        "data_provenance": copy.deepcopy(s.get("data_provenance") or {}),
    }

    drain_sec_extras = s.get("_drainage_section_extras")
    for sec_key, sec_target in (
        ("project", cfg_d["project"]),
        ("hydrology", cfg_d["hydrology"]),
        ("hydrology.power_law", cfg_d["hydrology"]["power_law"]),
        ("hydrology.gev_simple_scaling", cfg_d["hydrology"]["gev_simple_scaling"]),
        ("sanitary", cfg_d["sanitary"]),
        ("criteria", cfg_d["criteria"]),
        ("discretization", cfg_d["discretization"]),
        ("network", cfg_d["network"]),
    ):
        _merge_section_extra(sec_target, drain_sec_extras, sec_key)

    extra_d = s.get("_drainage_extra_keys")
    if isinstance(extra_d, Mapping):
        for ek, ev in extra_d.items():
            if ek not in cfg_d:
                cfg_d[str(ek)] = copy.deepcopy(ev)

    return DrainageConfiguration.from_dict(cfg_d), warns


def build_drainage_config_from_state(
    state: Optional[MutableMapping[str, Any]] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    """Construct a Drainage Configuration dict from current Streamlit session state."""
    drain_obj, warns = build_drainage_configuration_from_state(state=state)
    return drain_obj.to_dict(), warns


def build_project_configuration_from_state(
    state: Optional[MutableMapping[str, Any]] = None,
) -> Tuple[ProjectConfiguration, List[str], List[str]]:
    """Compile composite ProjectConfiguration (WDS + Drainage) from Streamlit session state."""
    wds_obj, wds_warns = build_wds_configuration_from_state(state=state)
    drain_obj, drain_warns = build_drainage_configuration_from_state(state=state)
    return ProjectConfiguration(wds=wds_obj, drainage=drain_obj), wds_warns, drain_warns


def _apply_wds_yaml_to_state(
    loaded_cfg: Mapping[str, Any],
    source_dir: Optional[Path],
    s: MutableMapping[str, Any],
) -> None:
    wds_obj = WdsConfiguration.from_dict(loaded_cfg)
    d = wds_obj.to_dict()
    s["_wds_extra_keys"] = copy.deepcopy(wds_obj.extra)
    gis_in_raw = (loaded_cfg.get("topology") or {}).get("gis_synthesis")
    s["_wds_section_extras"] = {
        "project": copy.deepcopy(wds_obj.project.extra),
        "demographics": copy.deepcopy(wds_obj.demographics.extra),
        "topology": copy.deepcopy(wds_obj.topology.extra),
        "topology.discretization": (
            copy.deepcopy(wds_obj.topology.discretization.extra)
            if wds_obj.topology.discretization is not None
            else {}
        ),
        "topology.gis_synthesis": _split_dict_extra(
            gis_in_raw,
            (
                "nodes_file",
                "links_file",
                "dem_file",
                "sources",
                "tank_site",
                "snap_tolerance_m",
                "use_3d_length",
                "sinuosity_factor",
                "demand_allocation_method",
                "discretization",
            ),
        ),
        "source_and_storage": copy.deepcopy(wds_obj.source_and_storage.extra),
        "source_and_storage.firefighting": copy.deepcopy(wds_obj.source_and_storage.firefighting.extra),
        "source_and_storage.two_tank_supply": (
            copy.deepcopy(wds_obj.source_and_storage.two_tank_supply.extra)
            if wds_obj.source_and_storage.two_tank_supply is not None
            else {}
        ),
        "tank": copy.deepcopy(wds_obj.tank_extra),
        "tank.geometry": copy.deepcopy(wds_obj.tank_geometry.extra) if wds_obj.tank_geometry is not None else {},
        "pipes": copy.deepcopy(wds_obj.pipes.extra),
        "criteria": copy.deepcopy(wds_obj.criteria.extra),
        "zoning": copy.deepcopy(wds_obj.zoning.extra),
        "n_minus_1": copy.deepcopy(wds_obj.n_minus_1.extra) if wds_obj.n_minus_1 is not None else {},
        "calibration": copy.deepcopy(wds_obj.calibration.extra),
    }
    if "baseline_snapshot" in loaded_cfg:
        s["baseline_snapshot"] = copy.deepcopy(loaded_cfg["baseline_snapshot"])
    else:
        s["baseline_snapshot"] = None
    if isinstance(loaded_cfg.get("transmission"), Mapping):
        s["transmission_cfg"] = copy.deepcopy(dict(loaded_cfg["transmission"]))

    proj = d.get("project", {})
    if "title" in loaded_cfg.get("project", {}):
        s["proj_title"] = str(proj["title"])
    if "municipality" in loaded_cfg.get("project", {}):
        from services.workspace_io import WORKSPACE_RUNS_DIR, _slugify

        s["proj_municipality"] = str(proj["municipality"])
        out_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        loaded_out = str(WORKSPACE_RUNS_DIR / f"{_slugify(str(proj['municipality']))}_{out_ts}")
        s["_auto_output_dir_ts"] = out_ts
        s["_auto_output_dir_str"] = loaded_out
        s["output_dir_str"] = loaded_out
    if "crs_epsg" in loaded_cfg.get("project", {}):
        s["proj_crs_epsg"] = str(proj["crs_epsg"])
    if "author" in loaded_cfg.get("project", {}):
        s["proj_author"] = str(proj["author"])
    if "assumptions" in loaded_cfg and isinstance(loaded_cfg["assumptions"], list):
        s["proj_assumptions"] = "\n".join(str(x) for x in loaded_cfg["assumptions"])

    topo = d.get("topology", {})
    s["topo_source_id"] = str(topo.get("source_reservoir_id") or "")
    s["topo_tank_id"] = str(topo.get("tank_id") or "T1")
    s["topo_inflow_node_id"] = str(topo.get("inflow_node_id") or "INFLOW_NODE")
    s["topo_primary_feed_id"] = str(topo.get("primary_feed_pipe_id") or "")

    disc_loaded = topo.get("discretization") or (topo.get("gis_synthesis") or {}).get("discretization")
    if isinstance(disc_loaded, dict):
        if "enabled" in disc_loaded:
            s["disc_enabled"] = bool(disc_loaded["enabled"])
        if disc_loaded.get("max_reach_length_m") is not None:
            s["disc_l_max"] = float(disc_loaded["max_reach_length_m"])
        if disc_loaded.get("max_elevation_step_m") is not None:
            s["disc_dz_max"] = float(disc_loaded["max_elevation_step_m"])
        if disc_loaded.get("min_reach_length_m") is not None:
            s["disc_l_min"] = float(disc_loaded["min_reach_length_m"])
    else:
        s["disc_enabled"] = False
        s["disc_l_max"] = 200.0
        s["disc_dz_max"] = 10.0
        s["disc_l_min"] = 10.0

    gis = topo.get("gis_synthesis")
    explicit_legacy = str(topo.get("input_mode") or "").strip().lower() == "legacy_inp" and bool(topo.get("starter_inp"))
    if (not explicit_legacy) and isinstance(gis, dict) and (gis.get("links_file") or gis.get("sources")):
        s["use_legacy_inp_mode"] = False
        for k_g, k_p, k_n in (
            ("links_file", "gis_links_path", "gis_links_name"),
            ("nodes_file", "gis_nodes_path", "gis_nodes_name"),
            ("dem_file", "gis_dem_path", "gis_dem_name"),
        ):
            raw_p = gis.get(k_g)
            if raw_p:
                cand = Path(str(raw_p))
                if not cand.exists() and source_dir and (source_dir / cand).exists():
                    cand = (source_dir / cand).resolve()
                if cand.exists():
                    s[k_p] = str(cand.resolve())
                    s[k_n] = cand.name
        if isinstance(gis.get("sources"), list) and gis["sources"]:
            s["gis_sources_df"] = _default_sources_df(gis["sources"])
        if isinstance(gis.get("tank_site"), dict):
            tk = gis["tank_site"]
            if tk.get("x") is not None:
                s["gis_tank_x"] = float(tk["x"])
                s["tab3_tank_x"] = float(tk["x"])
            if tk.get("y") is not None:
                s["gis_tank_y"] = float(tk["y"])
                s["tab3_tank_y"] = float(tk["y"])
            s["gis_tank_z_from_dem"] = tk.get("z_min_m") is None
        if gis.get("snap_tolerance_m") is not None:
            s["gis_snap_tol"] = float(gis["snap_tolerance_m"])
        if "use_3d_length" in gis:
            s["gis_use_3d_len"] = bool(gis["use_3d_length"])
        if gis.get("sinuosity_factor") is not None:
            s["gis_sinuosity"] = float(gis["sinuosity_factor"])
        if gis.get("demand_allocation_method"):
            s["gis_alloc_method"] = str(gis["demand_allocation_method"])
    elif topo.get("starter_inp"):
        s["use_legacy_inp_mode"] = True
        for key_cfg, state_key in (
            ("starter_inp", "starter_inp_path"),
            ("dem_elevations_csv", "legacy_dem_csv_path"),
            ("osm_lengths_csv", "legacy_osm_csv_path"),
        ):
            raw_p = topo.get(key_cfg)
            if raw_p:
                cand = Path(str(raw_p))
                if not cand.exists() and source_dir and (source_dir / cand).exists():
                    cand = (source_dir / cand).resolve()
                if cand.exists():
                    s[state_key] = str(cand.resolve())
                    if key_cfg == "starter_inp":
                        from services.workspace_io import parse_uploaded_network

                        model, err = parse_uploaded_network(cand.resolve())
                        s["starter_inp_name"] = cand.name
                        s["starter_model_raw"] = model
                        s["starter_parse_error"] = err

    demo_in = loaded_cfg.get("demographics", {})
    demo = d.get("demographics", {})
    if "resident_population" in demo_in:
        s["demo_population"] = int(demo["resident_population"])
    elif "population" in demo_in:
        s["demo_population"] = int(demo["population"])
    if "resident_per_capita_lpd" in demo_in:
        s["demo_q_cap"] = float(demo["resident_per_capita_lpd"])
    elif "per_capita_demand_lpd" in demo_in:
        s["demo_q_cap"] = float(demo["per_capita_demand_lpd"])
    if "floating_population" in demo_in and demo_in["floating_population"] is not None:
        fp = int(demo["floating_population"])
        s["demo_floating_pop"] = fp
        s["demo_no_floating"] = fp == 0
    else:
        s["demo_floating_pop"] = 0
        s["demo_no_floating"] = True
        s["demo_floating_same_unit"] = True
        s["demo_floating_alloc_mode"] = "uniform_proportional"
        s["demo_floating_zone_nodes_str"] = ""
        s["demo_floating_manual_weights_json"] = "{}"
    if "floating_same_unit_demand" in demo_in:
        s["demo_floating_same_unit"] = bool(demo["floating_same_unit_demand"])
    if "floating_per_capita_lpd" in demo_in and demo_in["floating_per_capita_lpd"] is not None:
        s["demo_floating_q_cap"] = float(demo["floating_per_capita_lpd"])
    if "floating_allocation_mode" in demo_in:
        s["demo_floating_alloc_mode"] = str(demo["floating_allocation_mode"])
    if isinstance(demo_in.get("floating_zone_nodes"), list):
        s["demo_floating_zone_nodes_str"] = ", ".join(str(x) for x in demo["floating_zone_nodes"])
    if isinstance(demo_in.get("floating_manual_weights"), dict):
        s["demo_floating_manual_weights_json"] = json.dumps(demo["floating_manual_weights"], indent=2)
    if "peak_hourly_factor" in demo_in:
        s["demo_alpha_h"] = float(demo["peak_hourly_factor"])
    if "min_hourly_factor" in demo_in:
        s["demo_alpha_min"] = float(demo["min_hourly_factor"])
    if "daily_peak_factor" in demo_in and demo_in["daily_peak_factor"] is not None:
        s["demo_daily_peak_factor"] = float(demo_in["daily_peak_factor"])
    if "allow_uniform_demand_fallback" in demo_in:
        s["demo_allow_uniform"] = bool(demo["allow_uniform_demand_fallback"])
    if isinstance(demo_in.get("hourly_pattern_24h"), list) and len(demo_in["hourly_pattern_24h"]) == 24:
        s["pattern_df"] = _default_pattern_df(demo["hourly_pattern_24h"])
        s["diurnal_source_label"] = "Loaded from uploaded config.yaml"

    if isinstance(loaded_cfg.get("data_provenance"), dict):
        s["data_provenance"] = copy.deepcopy(loaded_cfg["data_provenance"])
    else:
        s["data_provenance"] = {}

    src_in = loaded_cfg.get("source_and_storage", {})
    src = d.get("source_and_storage", {})
    if "spring_inflow_lps" in src_in and src_in["spring_inflow_lps"] is not None:
        s["spring_inflow_val"] = float(src["spring_inflow_lps"])
    if "source_yield_basis" in src_in and src_in["source_yield_basis"] is not None:
        s["source_yield_basis"] = str(src["source_yield_basis"])
    if "eps_convert_reservoir_to_tank" in src_in:
        s["eps_convert_tank"] = bool(src["eps_convert_reservoir_to_tank"])
    if "source_head_m" in src_in:
        s["source_head_override"] = src_in["source_head_m"] is not None
        if src_in["source_head_m"] is not None:
            s["source_head_val"] = float(src["source_head_m"])
    else:
        s["source_head_override"] = False
    if src_in.get("pump_efficiency") is not None:
        s["pump_efficiency"] = float(src["pump_efficiency"])

    tgeom = (d.get("tank") or {}).get("geometry") or src_in.get("tank_geometry")
    if isinstance(tgeom, dict):
        if tgeom.get("shape"):
            s["tank_geom_shape"] = str(tgeom["shape"])
        if tgeom.get("compartments") is not None:
            s["tank_geom_compartments"] = int(tgeom["compartments"])
        if tgeom.get("aspect_ratio_mode"):
            s["tank_geom_ar_mode"] = str(tgeom["aspect_ratio_mode"])
        if tgeom.get("length_to_width_ratio") is not None:
            s["tank_geom_lw_ratio"] = float(tgeom["length_to_width_ratio"])
    else:
        s["tank_geom_shape"] = "circular"
        s["tank_geom_compartments"] = 1
        s["tank_geom_ar_mode"] = "optimal_wall"
        s["tank_geom_lw_ratio"] = 1.5

    for k_cfg, k_st in (
        ("tank_bottom_elev_m", "tank_z_min"),
        ("tank_h_min_m", "tank_h_min"),
        ("tank_h_max_m", "tank_h_max"),
        ("tank_h_min_head_m", "tank_h_min_head"),
        ("tank_h_max_head_m", "tank_h_max_head"),
        ("emergency_reserve_hours", "emergency_reserve_h"),
    ):
        if k_cfg in src_in and src_in[k_cfg] is not None:
            s[k_st] = float(src[k_cfg])
    if "tank_init_level_m" in src_in and src_in["tank_init_level_m"] is not None:
        s["tank_init_val"] = float(src["tank_init_level_m"])
    if "initial_level_basis" in src_in and src_in["initial_level_basis"] is not None:
        s["initial_level_basis"] = str(src["initial_level_basis"])

    ff = src.get("firefighting", {})
    ff_in = src_in.get("firefighting", {})
    if "mode" in ff_in and ff_in["mode"] is not None:
        s["ff_mode"] = str(ff_in["mode"])
    if "n_hydrants" in ff_in:
        s["ff_n_hydrants"] = int(ff["n_hydrants"])
    if "flow_per_hydrant_lps" in ff_in:
        s["ff_flow_lps"] = float(ff["flow_per_hydrant_lps"])
    if "combined_flow" in ff_in:
        s["ff_combined_flow"] = bool(ff["combined_flow"])
    if "duration_hours" in ff_in:
        s["ff_duration_h"] = float(ff["duration_hours"])

    tt_load = src.get("two_tank_supply")
    if isinstance(tt_load, dict):
        s["two_tank_enabled"] = bool(tt_load.get("enabled", False))
        if tt_load.get("spring_tank_id"):
            s["two_tank_spring_id"] = str(tt_load["spring_tank_id"])
        if tt_load.get("head_tank_id"):
            s["two_tank_head_id"] = str(tt_load["head_tank_id"])
        if tt_load.get("adduction_pipe_id"):
            s["two_tank_pipe_id"] = str(tt_load["adduction_pipe_id"])
        if tt_load.get("spring_x") is not None:
            s["two_tank_spring_x"] = float(tt_load["spring_x"])
        if tt_load.get("spring_y") is not None:
            s["two_tank_spring_y"] = float(tt_load["spring_y"])
        if tt_load.get("spring_elev_m") is not None:
            s["two_tank_spring_elev"] = float(tt_load["spring_elev_m"])
        if tt_load.get("spring_water_depth_m") is not None:
            s["two_tank_spring_depth"] = float(tt_load["spring_water_depth_m"])
        if tt_load.get("adduction_target_velocity_mps") is not None:
            s["two_tank_v_target"] = float(tt_load["adduction_target_velocity_mps"])
        if tt_load.get("adduction_minor_loss_k") is not None:
            s["two_tank_minor_k"] = float(tt_load["adduction_minor_loss_k"])
        s["_wds_two_tank_extras"] = {
            k: copy.deepcopy(tt_load[k])
            for k in ("adduction_length_m", "adduction_vertices", "adduction_roughness")
            if k in tt_load and tt_load[k] is not None
        }
    else:
        s["two_tank_enabled"] = False
        s["two_tank_spring_id"] = "T_SPRING"
        s["two_tank_head_id"] = "T_HEAD"
        s["two_tank_pipe_id"] = "P_ADDUCTION"
        s["two_tank_spring_x"] = 0.0
        s["two_tank_spring_y"] = 0.0
        s["two_tank_spring_elev"] = 0.0
        s["two_tank_spring_depth"] = 1.5
        s["two_tank_v_target"] = 1.0
        s["two_tank_minor_k"] = 2.0
        s["_wds_two_tank_extras"] = {}

    pipes_in = loaded_cfg.get("pipes", {})
    pipes = d.get("pipes", {})
    if "headloss_formula" in pipes_in:
        s["pipe_headloss"] = str(pipes["headloss_formula"]).upper()
    for k_cfg, k_st in (
        ("baseline_roughness", "pipe_base_rough"),
        ("remediated_roughness", "pipe_rem_rough"),
        ("aging_roughness_mm", "pipe_aging_eps"),
        ("minor_loss_k", "pipe_minor_k"),
        ("design_velocity_mps", "pipe_v_design"),
    ):
        if k_cfg in pipes_in and pipes_in[k_cfg] is not None:
            s[k_st] = float(pipes[k_cfg])
    if "sizing_basis" in pipes_in:
        s["pipe_sizing_basis"] = str(pipes["sizing_basis"])
    if "catalog_overflow_policy" in pipes_in:
        s["pipe_overflow_policy"] = str(pipes["catalog_overflow_policy"])
    if isinstance(pipes.get("material_table"), list) and pipes["material_table"]:
        s["catalog_df"] = _default_catalog_df(
            pipes["material_table"], float(pipes.get("remediated_roughness") or 120.0)
        )
    if "pipe_upgrades" in pipes_in and isinstance(pipes_in["pipe_upgrades"], dict):
        s["pipe_upgrades_json"] = json.dumps(pipes["pipe_upgrades"], indent=2)
    else:
        s["pipe_upgrades_json"] = "{}"

    crit_in = loaded_cfg.get("criteria", {})
    crit = d.get("criteria", {})
    for k_cfg, k_st in (
        ("p_min_m", "crit_p_min"),
        ("p_max_m", "crit_p_max"),
        ("delta_h_max_m", "crit_dh_max"),
        ("v_max_mps", "crit_v_max"),
        ("u_sc_mps", "crit_u_sc"),
        ("eps_recovery_tol_m", "crit_eps_tol"),
        ("swmm_continuity_tol_pct", "crit_swmm_tol"),
    ):
        if k_cfg in crit_in and crit_in[k_cfg] is not None:
            s[k_st] = float(crit[k_cfg])

    zon_in = loaded_cfg.get("zoning", {})
    zon = d.get("zoning", {})
    if "mode" in zon_in:
        s["zoning_mode"] = str(zon["mode"])
    if "headloss_margin_m" in zon_in and zon_in["headloss_margin_m"] is not None:
        s["zoning_hl_margin"] = float(zon["headloss_margin_m"])
    if "pressure_buffer_m" in zon_in and zon_in["pressure_buffer_m"] is not None:
        s["zoning_p_buffer"] = float(zon["pressure_buffer_m"])
    if "dem_vertical_uncertainty_m" in zon_in and zon.get("dem_vertical_uncertainty_m") is not None:
        s["dem_sigma_override_enabled"] = True
        s["dem_sigma_override_m"] = float(zon["dem_vertical_uncertainty_m"])
    else:
        s["dem_sigma_override_enabled"] = False
        s["dem_sigma_override_m"] = 0.0
    if "zones" in zon_in:
        s["zoning_manual_zones_yaml"] = yaml.safe_dump(zon["zones"] or [], sort_keys=False)
    if "prvs" in zon_in:
        s["zoning_manual_prvs_yaml"] = yaml.safe_dump(zon["prvs"] or [], sort_keys=False)

    s["n1_enabled"] = False
    s["n1_p_min_emerg"] = 5.0
    s["n1_p_min_crit"] = 12.0
    s["n1_demand_basis"] = "Q_g_max"
    s["n1_max_segment_len"] = 400.0
    s["n1_top_k"] = 8
    s["n1_critical_node_ids"] = []
    n1_in = loaded_cfg.get("n_minus_1")
    if isinstance(n1_in, Mapping):
        n1 = d.get("n_minus_1") or {}
        if "enabled" in n1_in:
            s["n1_enabled"] = bool(n1.get("enabled", False))
        if "p_min_emerg_m" in n1_in:
            s["n1_p_min_emerg"] = float(n1["p_min_emerg_m"]) if n1.get("p_min_emerg_m") is not None else 0.0
        if "p_min_crit_m" in n1_in:
            s["n1_p_min_crit"] = float(n1["p_min_crit_m"]) if n1.get("p_min_crit_m") is not None else 0.0
        if "n_minus_1_demand_basis" in n1_in:
            s["n1_demand_basis"] = str(n1.get("n_minus_1_demand_basis") or "Q_g_max")
        if "max_segment_length_m" in n1_in and n1.get("max_segment_length_m") is not None:
            s["n1_max_segment_len"] = float(n1["max_segment_length_m"])
        if "top_k" in n1_in and n1.get("top_k") is not None:
            s["n1_top_k"] = int(n1["top_k"])
        if "critical_node_ids" in n1_in and isinstance(n1.get("critical_node_ids"), list):
            s["n1_critical_node_ids"] = [str(x) for x in n1["critical_node_ids"]]

    cal_in = loaded_cfg.get("calibration", {})
    cal = d.get("calibration", {})
    if "max_iterations" in cal_in and cal.get("max_iterations") is not None:
        s["cal_max_iter"] = int(cal["max_iterations"])
    if "stagnation_limit" in cal_in and cal.get("stagnation_limit") is not None:
        s["cal_stag_lim"] = int(cal["stagnation_limit"])
    if "non_convergence_policy" in cal_in:
        s["cal_non_conv_policy"] = str(cal["non_convergence_policy"])

    prov_in = loaded_cfg.get("data_provenance")
    if isinstance(prov_in, dict) and "regulatory_standard" in prov_in:
        s["_wds_reg_provenance_override"] = {
            "regulatory_standard": copy.deepcopy(prov_in["regulatory_standard"]),
            "has_detail": "regulatory_standard_detail" in prov_in,
            "regulatory_standard_detail": copy.deepcopy(prov_in.get("regulatory_standard_detail")),
            "preset_name": str(s.get("reg_loaded_preset_name") or data_acquisition.PRESET_MANUAL_SPEC),
            "criteria_snapshot": _criteria_n1_reg_snapshot(s),
        }
    else:
        s["_wds_reg_provenance_override"] = None


def _apply_drainage_yaml_to_state(
    loaded_cfg: Mapping[str, Any],
    s: MutableMapping[str, Any],
) -> None:
    drain_obj = DrainageConfiguration.from_dict(loaded_cfg)
    d = drain_obj.to_dict()
    s["_drainage_extra_keys"] = copy.deepcopy(drain_obj.extra)
    dh_raw = loaded_cfg.get("hydrology") if isinstance(loaded_cfg.get("hydrology"), Mapping) else {}
    pl_raw = dh_raw.get("power_law") if isinstance(dh_raw.get("power_law"), Mapping) else {}
    gev_raw = dh_raw.get("gev_simple_scaling") if isinstance(dh_raw.get("gev_simple_scaling"), Mapping) else {}
    s["_drainage_section_extras"] = {
        "project": copy.deepcopy(drain_obj.project.extra),
        "hydrology": copy.deepcopy(drain_obj.hydrology.extra),
        "hydrology.power_law": _split_dict_extra(
            pl_raw,
            ("a_mm_hr_pow", "n_exponent", "subhourly_scaling", "sampling_adjustment"),
        ),
        "hydrology.gev_simple_scaling": _split_dict_extra(
            gev_raw,
            (
                "mu_1h_mm",
                "sigma_1h_mm",
                "xi_1h",
                "return_period_yr",
                "scaling_exponent_n",
                "n_long_duration_exponent",
                "subhourly_scaling",
                "sampling_adjustment",
            ),
        ),
        "sanitary": copy.deepcopy(drain_obj.sanitary.extra),
        "criteria": copy.deepcopy(drain_obj.criteria.extra),
        "discretization": (
            copy.deepcopy(drain_obj.discretization.extra)
            if drain_obj.discretization is not None
            else {}
        ),
        "network": copy.deepcopy(drain_obj.network.extra),
    }

    proj_in = loaded_cfg.get("project")
    if isinstance(proj_in, Mapping):
        proj = d.get("project", {})
        if proj_in.get("title"):
            s["proj_title"] = str(proj["title"])
        if proj_in.get("municipality"):
            s["proj_municipality"] = str(proj["municipality"])
        if proj_in.get("crs_epsg"):
            s["proj_crs_epsg"] = str(proj["crs_epsg"])
        if proj_in.get("author"):
            s["proj_author"] = str(proj["author"])

    if "system_type" in loaded_cfg:
        s["drain_system_type"] = str(d["system_type"]).strip().lower()

    dh_in = loaded_cfg.get("hydrology") or {}
    dh = d.get("hydrology") or {}
    if "idf_mode" in dh_in:
        s["drain_idf_mode"] = str(dh["idf_mode"]).strip().lower()

    pl_in = dh_in.get("power_law") or {}
    pl = dh.get("power_law") or {}
    if "a_mm_hr_pow" in pl_in and pl.get("a_mm_hr_pow") is not None:
        s["drain_a_param"] = float(pl["a_mm_hr_pow"])
    if "n_exponent" in pl_in and pl.get("n_exponent") is not None:
        s["drain_n_exp"] = float(pl["n_exponent"])

    gev_in = dh_in.get("gev_simple_scaling") or {}
    gev = dh.get("gev_simple_scaling") or {}
    if gev_in:
        if gev.get("mu_1h_mm") is not None:
            s["drain_gev_mu1h"] = float(gev["mu_1h_mm"])
        if gev.get("sigma_1h_mm") is not None:
            s["drain_gev_sigma1h"] = float(gev["sigma_1h_mm"])
        if gev.get("xi_1h") is not None:
            s["drain_gev_xi1h"] = float(gev["xi_1h"])
        if gev.get("return_period_yr") is not None:
            s["drain_gev_return_period"] = float(gev["return_period_yr"])
        s["drain_gev_use_direct_n"] = gev.get("scaling_exponent_n") is not None
        if gev.get("scaling_exponent_n") is not None:
            s["drain_gev_direct_n"] = float(gev["scaling_exponent_n"])
        s["drain_gev_use_n_long"] = gev.get("n_long_duration_exponent") is not None
        if gev.get("n_long_duration_exponent") is not None:
            s["drain_gev_n_long"] = float(gev["n_long_duration_exponent"])
    else:
        s["drain_gev_use_direct_n"] = False
        s["drain_gev_use_n_long"] = False

    active_idf = str(dh.get("idf_mode", "power_law")).strip().lower()
    sub_src = (
        (gev.get("subhourly_scaling") if active_idf == "gev_simple_scaling" else None)
        or pl.get("subhourly_scaling")
        or gev.get("subhourly_scaling")
    )
    if isinstance(sub_src, Mapping):
        if "enabled" in sub_src and active_idf != "gev_simple_scaling":
            s["drain_sub_enabled"] = bool(sub_src["enabled"])
        elif "enabled" in (pl.get("subhourly_scaling") or {}):
            s["drain_sub_enabled"] = bool(pl["subhourly_scaling"]["enabled"])
        s["drain_sub_preset"] = str(sub_src.get("regional_preset") or "custom")
        if sub_src.get("beta_1") is not None:
            s["drain_beta1"] = float(sub_src["beta_1"])
        if sub_src.get("beta_2") is not None:
            s["drain_beta2"] = float(sub_src["beta_2"])
        p60_v = sub_src.get("p60_med_mm", sub_src.get("mu_1h_mm"))
        if p60_v is not None:
            s["drain_p60_med"] = float(p60_v)
            s["drain_mu1h"] = float(p60_v)
    else:
        s["drain_sub_enabled"] = False
        s["drain_sub_preset"] = "custom"

    saf_src = (
        (gev.get("sampling_adjustment") if active_idf == "gev_simple_scaling" else None)
        or pl.get("sampling_adjustment")
        or gev.get("sampling_adjustment")
        or dh.get("sampling_adjustment")
    )
    if isinstance(saf_src, Mapping):
        saf_f = float(saf_src.get("factor", 1.0))
        raw_preset = saf_src.get("preset")
        if raw_preset is None or not str(raw_preset).strip():
            s["drain_saf_preset"] = "custom" if abs(saf_f - 1.0) > 1e-9 else "none"
        else:
            s["drain_saf_preset"] = str(raw_preset).strip().lower()
        s["drain_saf_factor"] = saf_f
        s["drain_saf_apply_p60"] = bool(saf_src.get("apply_saf_to_p60_med", abs(saf_f - 1.0) > 1e-9))
    else:
        s["drain_saf_preset"] = "none"
        s["drain_saf_factor"] = 1.0
        s["drain_saf_apply_p60"] = False

    if isinstance(dh_in.get("direct_idf_table"), list):
        s["drain_idf_df"] = pd.DataFrame(dh["direct_idf_table"])
    if "idf_interpolation" in dh_in:
        s["drain_idf_interp"] = str(dh["idf_interpolation"])
    if "idf_out_of_range_policy" in dh_in:
        s["drain_idf_oor"] = str(dh["idf_out_of_range_policy"])
    if "runoff_mode" in dh_in:
        s["drain_runoff_mode"] = str(dh["runoff_mode"]).strip().lower()
    if "scs_lambda_ia" in dh_in and dh.get("scs_lambda_ia") is not None:
        s["drain_scs_lambda"] = float(dh["scs_lambda_ia"])
    if "derive_cn_from_phi" in dh_in:
        s["drain_derive_cn"] = bool(dh["derive_cn_from_phi"])
    if "entry_time_min" in dh_in and dh.get("entry_time_min") is not None:
        s["drain_entry_time_min"] = float(dh["entry_time_min"])
    if "wave_celerity_factor" in dh_in and dh.get("wave_celerity_factor") is not None:
        s["drain_wave_celerity_factor"] = float(dh["wave_celerity_factor"])
    if "swmm_storm_mode" in dh_in and dh_in.get("swmm_storm_mode"):
        s["drain_swmm_storm_mode"] = str(dh_in["swmm_storm_mode"])
    if isinstance(dh_in.get("design_storm"), Mapping):
        ds_in = dh_in["design_storm"]
        s["drain_design_storm_enabled"] = bool(ds_in.get("enabled", True))
        if ds_in.get("shape"):
            s["drain_design_storm_shape"] = str(ds_in["shape"])
        if ds_in.get("duration_min") is not None:
            s["drain_design_storm_dur_min"] = float(ds_in["duration_min"])
        if ds_in.get("dt_min") is not None:
            s["drain_design_storm_dt_min"] = float(ds_in["dt_min"])
        if ds_in.get("peak_ratio_r") is not None:
            s["drain_design_storm_r"] = float(ds_in["peak_ratio_r"])
        if ds_in.get("total_depth_mm") is not None:
            s["drain_design_storm_depth_mm"] = float(ds_in["total_depth_mm"])
    if "runoff_lookup_citation" in dh_in:
        s["drain_lookup_citation"] = str(dh.get("runoff_lookup_citation") or "")
    else:
        s["drain_lookup_citation"] = ""
    if "runoff_lookup_table" in dh_in:
        s["drain_lookup_json"] = json.dumps(dh.get("runoff_lookup_table") or {}, indent=2)
    else:
        s["drain_lookup_json"] = "{}"

    san_in = loaded_cfg.get("sanitary") or {}
    san = d.get("sanitary") or {}
    s["drain_wds_summary_json"] = san.get("wds_summary_json")
    if "wds_return_factor" in san_in and san.get("wds_return_factor") is not None:
        s["drain_wds_return_factor"] = float(san["wds_return_factor"])
    if "peak_factor" in san_in and san.get("peak_factor") is not None:
        s["drain_san_peak_factor"] = float(san["peak_factor"])
    if "per_capita_return_lpd" in san_in and san.get("per_capita_return_lpd") is not None:
        s["drain_per_capita_return_lpd"] = float(san["per_capita_return_lpd"])

    crit_in = loaded_cfg.get("criteria") or {}
    crit = d.get("criteria") or {}
    for k_cfg, k_st in (
        ("max_filling_ratio", "drain_max_fill"),
        ("v_min_mps", "drain_v_min"),
        ("v_max_mps", "drain_v_max"),
        ("min_cover_m", "drain_min_cover"),
        ("max_trench_depth_m", "drain_max_trench"),
        ("max_invert_drop_m", "drain_max_drop"),
        ("min_slope", "drain_min_slope"),
        ("swmm_continuity_tol_pct", "drain_swmm_tol"),
    ):
        if k_cfg in crit_in and crit.get(k_cfg) is not None:
            s[k_st] = float(crit[k_cfg])
    if "allow_node_flooding" in crit_in:
        s["drain_allow_flood"] = bool(crit["allow_node_flooding"])
    if "v_dwf_min_mps" in crit_in and crit_in["v_dwf_min_mps"] is not None:
        s["drain_v_dwf_min"] = float(crit_in["v_dwf_min_mps"])
    if "prefer_dwf_self_cleansing" in crit_in:
        s["drain_prefer_dwf"] = bool(crit_in["prefer_dwf_self_cleansing"])
    if "hydraulic_formula" in crit_in and crit_in["hydraulic_formula"]:
        s["drain_hydraulic_formula"] = str(crit_in["hydraulic_formula"]).strip().lower()
    if "climate_change_factor" in dh_in and dh_in["climate_change_factor"] is not None:
        s["drain_climate_change_factor"] = float(dh_in["climate_change_factor"])

    disc_in = loaded_cfg.get("discretization")
    if isinstance(disc_in, Mapping):
        disc = d.get("discretization") or {}
        if "enabled" in disc_in:
            s["disc_enabled"] = bool(disc["enabled"])
        if disc.get("max_reach_length_m") is not None:
            s["disc_l_max"] = float(disc["max_reach_length_m"])
        if disc.get("max_elevation_step_m") is not None:
            s["disc_dz_max"] = float(disc["max_elevation_step_m"])
        if disc.get("min_reach_length_m") is not None:
            s["disc_l_min"] = float(disc["min_reach_length_m"])
    else:
        s["disc_enabled"] = False

    if isinstance(loaded_cfg.get("pipe_catalog"), list) and d.get("pipe_catalog"):
        s["drain_catalog_df"] = _default_drainage_catalog_df(d["pipe_catalog"])

    net_in = loaded_cfg.get("network") or {}
    net = d.get("network") or {}
    if isinstance(net_in.get("nodes"), list):
        node_extras: Dict[str, Any] = {}
        for nd in net["nodes"]:
            if not isinstance(nd, Mapping) or not nd.get("id"):
                continue
            nid = str(nd["id"])
            n_extra = _split_dict_extra(nd, ("id", "type", "ground_elev_m", "catchment"))
            c_raw = nd.get("catchment")
            c_extra = _split_dict_extra(
                c_raw if isinstance(c_raw, Mapping) else {},
                ("area_ha", "cn", "phi", "population", "sanitary_base_lps"),
            )
            if n_extra or c_extra:
                node_extras[nid] = {"node": n_extra, "catchment": c_extra}
        s["_drainage_node_extras"] = node_extras
        s["drain_nodes_df"] = _default_drainage_nodes_df(net["nodes"])
    if isinstance(net_in.get("reaches"), list):
        reach_extras: Dict[str, Any] = {}
        for rc in net["reaches"]:
            if not isinstance(rc, Mapping) or not rc.get("id"):
                continue
            rid = str(rc["id"])
            r_extra = _split_dict_extra(rc, ("id", "node_from", "node_to", "length_m"))
            if r_extra:
                reach_extras[rid] = r_extra
        s["_drainage_reach_extras"] = reach_extras
        s["drain_reaches_df"] = _default_drainage_reaches_df(net["reaches"])

    if isinstance(loaded_cfg.get("data_provenance"), dict):
        s["data_provenance"] = copy.deepcopy(loaded_cfg["data_provenance"])
    else:
        s["data_provenance"] = {}


def apply_loaded_yaml_to_state(
    loaded_cfg: Mapping[str, Any],
    source_dir: Optional[Path] = None,
    state: Optional[MutableMapping[str, Any]] = None,
) -> str:
    """Hydrate session state cleanly from either a WDS or Drainage config.yaml; returns 'wds' or 'drainage'."""
    s = _resolve_state(state)
    kind = detect_config_format(loaded_cfg)
    if kind == "wds":
        _apply_wds_yaml_to_state(loaded_cfg, source_dir=source_dir, s=s)
    elif kind == "drainage":
        _apply_drainage_yaml_to_state(loaded_cfg, s=s)
    else:
        raise ValueError(
            "Uploaded YAML must contain either a valid WDS Configuration or Drainage Configuration."
        )
    snapshot_conditional_widget_state(state=s)
    return kind


def compute_live_demand_summary(state: Optional[MutableMapping[str, Any]] = None) -> Dict[str, float]:
    """Compute resident + floating demand mass-balance scalars from session state."""
    s = _resolve_state(state)
    p_res = float(s.get("demo_population", 0.0))
    q_res = float(s.get("demo_q_cap", 0.0))
    no_flt = bool(s.get("demo_no_floating", True))
    p_flt = 0.0 if no_flt else float(s.get("demo_floating_pop", 0.0))
    same_unit = bool(s.get("demo_floating_same_unit", False))
    q_flt = q_res if same_unit else float(s.get("demo_floating_q_cap", 0.0))
    return _core_compute_live_demand_summary({
        "resident_population": p_res,
        "resident_per_capita_lpd": q_res,
        "floating_population": p_flt,
        "floating_same_unit_demand": same_unit,
        "floating_per_capita_lpd": q_flt,
        "peak_hourly_factor": float(s.get("demo_alpha_h", 1.5)),
        "min_hourly_factor": float(s.get("demo_alpha_min", 0.4)),
    })


def evaluate_live_network_construction(
    cfg: Dict[str, Any],
    *,
    state: Optional[MutableMapping[str, Any]] = None,
    imported_baseline_network: Optional[Mapping[str, Any]] = None,
    starter_model_raw: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Delegate Steps 1-3 live evaluation to headless core readiness without mutating cfg."""
    raw = imported_baseline_network if imported_baseline_network is not None else starter_model_raw
    if raw is None:
        s = _resolve_state(state)
        raw = s.get("starter_model_raw")
    return _core_evaluate_live_network_construction(cfg, imported_baseline_network=raw)


def _resolve_study_bbox(
    cfg: Mapping[str, Any],
    model: Optional[Mapping[str, Any]],
    auto_acq_result: Optional[Mapping[str, Any]],
) -> Optional[Tuple[float, float, float, float]]:
    gis = (cfg.get("topology") or {}).get("gis_synthesis") or {}
    dem_p = str(gis.get("dem_file") or "")
    crs_epsg = str((cfg.get("project") or {}).get("crs_epsg") or "")
    _, bbox = _extract_dem_points_and_bbox(
        model=dict(model) if model else None,
        dem_path_str=dem_p,
        auto_acq_result=dict(auto_acq_result) if auto_acq_result else None,
        crs_epsg=crs_epsg,
    )
    return bbox


def evaluate_global_readiness_strip(
    cfg: Dict[str, Any],
    live_state: Dict[str, Any],
    drain_cfg: Dict[str, Any],
    drain_state: Dict[str, Any],
    active_mode: str,
    auto_select_tank_site: bool = True,
    auto_acq_result: Optional[Dict[str, Any]] = None,
    study_bbox: Optional[Tuple[float, float, float, float]] = None,
) -> List[Dict[str, Any]]:
    """Evaluate 5-Stage Readiness Evaluation via core readiness module."""
    bbox = study_bbox if study_bbox is not None else _resolve_study_bbox(cfg, live_state.get("model"), auto_acq_result)
    report = evaluate_project_readiness(
        (cfg, drain_cfg),
        active_mode=active_mode,
        auto_select_tank_site=auto_select_tank_site,
        auto_acq_result=auto_acq_result,
        study_bbox=bbox,
        baseline_network_state=live_state,
        drainage_state=drain_state,
    )
    return report.stages


@dataclass(frozen=True)
class LiveWorkspaceSnapshot:
    """Single-pass per-rerun Project Configuration and Readiness Evaluation snapshot."""

    active_mode: str
    project_cfg: ProjectConfiguration
    wds_cfg: Dict[str, Any]
    wds_parse_warnings: List[str]
    drainage_cfg: Dict[str, Any]
    drainage_parse_warnings: List[str]
    readiness: ReadinessReport
    live_state: Dict[str, Any]
    drainage_state: Dict[str, Any]
    crs_status: Dict[str, Any]
    stages: List[Dict[str, Any]]


def build_live_workspace_snapshot(
    active_mode: str,
    state: Optional[MutableMapping[str, Any]] = None,
) -> LiveWorkspaceSnapshot:
    """Compile Project Configuration and evaluate Readiness Evaluation once for the active rerun."""
    s = _resolve_state(state)
    project_cfg, wds_warns, drain_warns = build_project_configuration_from_state(state=s)
    wds_dict = project_cfg.wds.to_dict() if project_cfg.wds is not None else {}
    drain_dict = project_cfg.drainage.to_dict() if project_cfg.drainage is not None else {}

    mod_a_on = active_mode in {MODE_FULL_CYCLE, MODE_WDS_ONLY}
    mod_b_on = active_mode in {MODE_FULL_CYCLE, MODE_DRAINAGE_ONLY}

    baseline_state = (
        evaluate_live_network_construction(wds_dict, state=s)
        if mod_a_on
        else empty_baseline_network_state(wds_dict)
    )
    drain_state = (
        evaluate_live_drainage_validation(drain_dict, active_mode)
        if mod_b_on
        else empty_drainage_validation_state()
    )

    study_bbox = _resolve_study_bbox(
        wds_dict,
        baseline_state.get("model"),
        s.get("auto_acq_result"),
    )
    report = evaluate_project_readiness(
        project_cfg,
        active_mode=active_mode,
        auto_select_tank_site=bool(s.get("auto_select_tank_site", True)),
        imported_baseline_network=s.get("starter_model_raw"),
        auto_acq_result=s.get("auto_acq_result"),
        study_bbox=study_bbox,
        baseline_network_state=baseline_state,
        drainage_state=drain_state,
    )
    return LiveWorkspaceSnapshot(
        active_mode=active_mode,
        project_cfg=project_cfg,
        wds_cfg=wds_dict,
        wds_parse_warnings=wds_warns,
        drainage_cfg=drain_dict,
        drainage_parse_warnings=drain_warns,
        readiness=report,
        live_state=report.baseline_network_state,
        drainage_state=report.drainage_state,
        crs_status=report.crs_status,
        stages=report.stages,
    )
