"""GeoTIFF DEM windowed clipping, multi-source DEM sampling, TIN interpolation & uncertainty."""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple, Union

import numpy as np

from ._common import USER_AGENT, _is_finite, _is_finite_number, _utc_now_iso
from .crs import _looks_like_wgs84_coords, _maybe_project_xy, unproject_epsg_to_wgs84
from .http_adapter import HttpAdapter, resolve_http_adapter

DEM_CLIP_BUFFER_M: float = 1000.0
DEM_CLIPPED_CACHE_FILENAME: str = "dem_clipped_cache.tif"


def resolve_dem_vertical_uncertainty_m(
    data_provenance: Optional[Dict[str, Any]] = None,
    explicit_override_m: Optional[float] = None,
) -> Tuple[float, str]:
    """Resolve provenance-aware DEM vertical uncertainty sigma_DEM (m) without hidden assumptions.

    Rules:
      - If explicit_override_m is provided (not None), validate finite >= 0 and use it.
      - Otherwise inspect data_provenance["dem"]:
          * High-resolution local survey / LiDAR DEM ("Local_LiDAR_Survey_DEM" or local GeoTIFF <= 5 m): 0.5 m
          * Open global 30 m satellite DEM ("Copernicus_GLO30", "SRTMGL1", "OpenMeteo_DEM", etc.): 3.5 m
          * No recognized DEM uncertainty provenance: 0.0 m (no silent arbitrary bias)
    """
    if explicit_override_m is not None:
        if not _is_finite_number(explicit_override_m) or float(explicit_override_m) < 0.0:
            raise ValueError(
                f"dem_vertical_uncertainty_m must be finite and >= 0 (got {explicit_override_m!r})."
            )
        return round(float(explicit_override_m), 4), "user_override"

    prov = data_provenance if isinstance(data_provenance, dict) else {}
    dem_info = prov.get("dem")
    if dem_info is None:
        return 0.0, "none_specified"

    src_str = ""
    res_m: Optional[float] = None
    if isinstance(dem_info, str):
        src_str = dem_info.strip()
    elif isinstance(dem_info, dict):
        for uk in ("dem_vertical_uncertainty_m", "vertical_uncertainty_m"):
            if dem_info.get(uk) is not None and _is_finite_number(dem_info.get(uk)):
                v = float(dem_info[uk])
                if v < 0.0:
                    raise ValueError(f"data_provenance.dem.{uk} must be >= 0 (got {v}).")
                return round(v, 4), f"provenance_explicit:{dem_info.get('source', 'DEM')}"
        src_str = str(
            dem_info.get("source")
            or dem_info.get("dataset")
            or dem_info.get("dem_source")
            or ""
        ).strip()
        for rk in ("resolution_m", "pixel_size_m", "grid_resolution_m"):
            rv = dem_info.get(rk)
            if isinstance(rv, (list, tuple)) and rv and _is_finite_number(rv[0]):
                res_m = float(rv[0])
                break
            if _is_finite_number(rv):
                res_m = float(rv)
                break

    low = src_str.lower()
    if any(tok in low for tok in ("gem15", "gem-15", "gem_15")):
        return 2.2, f"provenance_gem15_v1_1_lidar_validated ({src_str})"
    if any(tok in low for tok in ("local_lidar", "lidar", "survey_dem", "local_survey")):
        return 0.5, f"provenance_high_res_lidar ({src_str})"
    if "local_geotiff" in low:
        if res_m is not None and res_m <= 5.0:
            return 0.5, f"provenance_local_geotiff_le_5m ({src_str}, {res_m:g} m)"
        return 1.5, f"provenance_local_geotiff_gt_5m ({src_str})"
    if ("geotiff" in low or "tif" in low) and res_m is not None:
        if res_m <= 5.0:
            return 0.5, f"provenance_local_geotiff_le_5m ({src_str}, {res_m:g} m)"
        return 1.5, f"provenance_local_geotiff_gt_5m ({src_str}, {res_m:g} m)"
    if any(
        tok in low
        for tok in (
            "copernicus",
            "glo30",
            "srtm",
            "openmeteo",
            "open_meteo",
            "opentopodata",
            "openelevation",
            "global_30m",
        )
    ):
        return 3.5, f"provenance_global_30m_satellite ({src_str})"
    return 0.0, f"unclassified_dem ({src_str or 'unspecified'})"


def _bilinear_sample_grid(
    arr: np.ndarray,
    col_f: float,
    row_f: float,
    nodata: Optional[float] = None,
) -> Optional[float]:
    """Bilinearly interpolate a 2D elevation grid at floating (col_f, row_f) pixel coordinates."""
    h, w = arr.shape
    if col_f < -0.5 or col_f > (w - 0.5) or row_f < -0.5 or row_f > (h - 0.5):
        return None
    col_c = min(max(col_f, 0.0), float(w - 1))
    row_c = min(max(row_f, 0.0), float(h - 1))
    c0, r0 = int(math.floor(col_c)), int(math.floor(row_c))
    c1, r1 = min(c0 + 1, w - 1), min(r0 + 1, h - 1)
    dc, dr = col_c - c0, row_c - r0

    vals = [float(arr[r0, c0]), float(arr[r0, c1]), float(arr[r1, c0]), float(arr[r1, c1])]
    for v in vals:
        if not math.isfinite(v):
            return None
        if nodata is not None and math.isclose(v, nodata, rel_tol=1e-6, abs_tol=1e-6):
            return None
    top = vals[0] * (1.0 - dc) + vals[1] * dc
    bot = vals[2] * (1.0 - dc) + vals[3] * dc
    return top * (1.0 - dr) + bot * dr


_bilinear_grid = _bilinear_sample_grid


def _sample_geotiff_elevations(
    tif_path: Path,
    node_coords: Dict[str, Tuple[float, float]],
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Sample/interpolate DEM elevations from a GeoTIFF with strict full-coverage validation."""
    elevs, _, raw_meta = _sample_geotiff_raw_with_crs(tif_path, node_coords, target_epsg=None)
    errs: List[str] = []
    if raw_meta.get("outside_nodes"):
        errs.append(f"Node(s) fall outside DEM raster coverage: {raw_meta['outside_nodes']}")
    if raw_meta.get("nodata_nodes"):
        errs.append(f"Node(s) landed on DEM NoData/NaN pixels: {raw_meta['nodata_nodes']}")
    if errs:
        raise ValueError("DEM ELEVATION COVERAGE FAILURE:\n  - " + "\n  - ".join(errs))

    meta: Dict[str, Any] = {
        "dem_method": raw_meta["dem_method"],
        "dem_file": raw_meta["dem_file"],
        "shape": raw_meta["shape"],
    }
    if raw_meta.get("bounds") is not None:
        meta["bounds"] = raw_meta["bounds"]
    if raw_meta["dem_method"].startswith("geotiff_rasterio"):
        meta["window_shape"] = raw_meta["window_shape"]
    return elevs, meta


def _interpolate_dem_points(
    pts_xyz: List[Tuple[float, float, float]],
    node_coords: Dict[str, Tuple[float, float]],
    max_interp_distance_m: Optional[float] = None,
    source_label: str = "dem_points",
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Interpolate ground elevations from a 2D point cloud using Delaunay TIN with strict hull coverage."""
    from scipy.interpolate import LinearNDInterpolator
    from scipy.spatial import Delaunay

    if len(pts_xyz) < 3:
        raise ValueError(
            f"DEM point cloud ({source_label}) requires at least 3 non-collinear (x, y, z) points for spatial interpolation; got {len(pts_xyz)}."
        )

    xy = np.array([(p[0], p[1]) for p in pts_xyz], dtype=float)
    z = np.array([p[2] for p in pts_xyz], dtype=float)
    try:
        tri = Delaunay(xy)
    except Exception as exc:
        raise ValueError(f"DEM points ({source_label}) cannot form a 2D triangulation (collinear/degenerate): {exc}")

    interp = LinearNDInterpolator(tri, z)
    elevs: Dict[str, float] = {}
    outside_nodes: List[str] = []
    too_far_nodes: List[str] = []

    for nid, (nx, ny) in node_coords.items():
        if tri.find_simplex(np.array([nx, ny])) < 0:
            outside_nodes.append(f"{nid} ({nx:.2f}, {ny:.2f})")
            continue
        if max_interp_distance_m is not None:
            dists = np.hypot(xy[:, 0] - nx, xy[:, 1] - ny)
            min_d = float(np.min(dists))
            if min_d > float(max_interp_distance_m):
                too_far_nodes.append(f"{nid} (nearest DEM pt {min_d:.1f} m > {max_interp_distance_m} m)")
                continue
        val = float(interp(nx, ny))
        if not math.isfinite(val):
            outside_nodes.append(f"{nid} ({nx:.2f}, {ny:.2f})")
            continue
        elevs[nid] = round(val, 3)

    errs: List[str] = []
    if outside_nodes:
        errs.append(f"Node(s) fall outside DEM convex-hull coverage: {outside_nodes}")
    if too_far_nodes:
        errs.append(f"Node(s) exceed max_dem_interp_distance_m: {too_far_nodes}")
    if errs:
        raise ValueError("DEM ELEVATION COVERAGE FAILURE:\n  - " + "\n  - ".join(errs))

    return elevs, {
        "dem_method": "dem_points_delaunay_linear",
        "dem_source": source_label,
        "dem_point_count": len(pts_xyz),
    }


def compute_fast_file_hash(file_path: Union[Path, str]) -> str:
    """Compute a fast (<1 ms) content+stat SHA-256 fingerprint without reading multi-100 MB rasters into RAM."""
    p = Path(file_path)
    st = p.stat()
    h = hashlib.sha256()
    h.update(f"{p.name}|{st.st_size}|{int(st.st_mtime_ns)}".encode("utf-8"))
    chunk = 65536
    with p.open("rb") as fh:
        h.update(fh.read(chunk))
        if st.st_size > chunk:
            fh.seek(max(0, st.st_size - chunk))
            h.update(fh.read(chunk))
    return h.hexdigest()[:20]


def _inspect_raster_resolution_m(src: Any) -> Tuple[float, float, str, str, float]:
    """Inspect GeoTIFF metric pixel resolution, CRS string, provenance source label, and sigma_DEM without reading pixels."""
    b = src.bounds
    src_crs = src.crs
    src_crs_str = src_crs.to_string() if src_crs is not None else "Unknown"
    rx_raw = abs(float(src.res[0]))
    ry_raw = abs(float(src.res[1]))
    if src_crs is not None and src_crs.is_geographic:
        lat_mid = 0.5 * (float(b.bottom) + float(b.top))
        cos_lat = max(math.cos(math.radians(lat_mid)), 0.1)
        res_x_m = rx_raw * 111320.0 * cos_lat
        res_y_m = ry_raw * 111320.0
    else:
        unit_factor = 1.0
        if src_crs is not None:
            try:
                luf = src_crs.linear_units_factor
                if isinstance(luf, tuple) and len(luf) >= 2 and _is_finite(luf[1]) and float(luf[1]) > 0:
                    unit_factor = float(luf[1])
            except Exception:
                unit_factor = 1.0
        res_x_m = rx_raw * unit_factor
        res_y_m = ry_raw * unit_factor

    pixel_res_m = round(abs(res_x_m), 4)
    if pixel_res_m <= 5.0:
        classified_source = "Local_LiDAR_Survey_DEM"
        sigma_dem_m = 0.50
    else:
        classified_source = "Local_GeoTIFF_DEM"
        sigma_dem_m = 1.50
    return res_x_m, res_y_m, src_crs_str, classified_source, sigma_dem_m


def clip_geotiff_to_bbox(
    src_tif_path: Union[Path, str],
    bbox_utm: Tuple[float, float, float, float],
    target_epsg: str,
    out_dir: Union[Path, str],
    buffer_m: float = DEM_CLIP_BUFFER_M,
    cache_filename: str = DEM_CLIPPED_CACHE_FILENAME,
) -> Dict[str, Any]:
    """Window-read ONLY the study-area bbox (+ buffer_m, default 1,000 m) from a GeoTIFF and write dem_clipped_cache.tif.

    Never reads the full regional raster into RAM: reprojects the buffered UTM bounding box into `src.crs`
    via `rasterio.warp.transform_bounds`, computes `rasterio.windows.from_bounds`, reads only that pixel window,
    and writes a compressed sub-raster cache alongside a hash-keyed sidecar JSON so repeated calls return instantly.
    """
    src_p = Path(src_tif_path)
    if not src_p.exists() or not src_p.is_file():
        raise FileNotFoundError(f"Source GeoTIFF DEM not found: '{src_p}'.")

    min_x, min_y, max_x, max_y = [float(v) for v in bbox_utm]
    if not all(math.isfinite(v) for v in (min_x, min_y, max_x, max_y)):
        raise ValueError(f"Invalid UTM bounding box for DEM clipping: {bbox_utm!r}")
    if min_x > max_x:
        min_x, max_x = max_x, min_x
    if min_y > max_y:
        min_y, max_y = max_y, min_y

    buf = max(float(buffer_m), 0.0)
    bx0, by0, bx1, by1 = (min_x - buf, min_y - buf, max_x + buf, max_y + buf)

    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    out_tif = out_root / cache_filename
    meta_sidecar = out_root / f"{Path(cache_filename).stem}.meta.json"

    src_hash = compute_fast_file_hash(src_p)
    bbox_sig = [round(bx0, 1), round(by0, 1), round(bx1, 1), round(by1, 1)]

    # Fast cache hit if src_p IS already out_tif or exact source hash + buffered bbox already clipped
    if src_p.resolve() == out_tif.resolve() and out_tif.exists() and out_tif.stat().st_size > 0:
        if meta_sidecar.exists():
            try:
                cached_self = json.loads(meta_sidecar.read_text(encoding="utf-8"))
                if isinstance(cached_self, dict):
                    cached_self["clipped_tif_path"] = str(out_tif.resolve())
                    cached_self["cache_hit"] = True
                    return cached_self
            except Exception:
                pass
        import rasterio  # type: ignore
        with rasterio.open(out_tif) as src_s:
            rx_s, ry_s, crs_s, cls_s, sig_s = _inspect_raster_resolution_m(src_s)
            sh_s = [int(src_s.height), int(src_s.width)]
            bs_s = src_s.bounds
        kb_s = round(out_tif.stat().st_size / 1024.0, 2)
        return {
            "clipped_tif_path": str(out_tif.resolve()),
            "source_tif_path": str(out_tif.resolve()),
            "source_file_name": out_tif.name,
            "source_file_hash": src_hash,
            "clipped_file_hash": src_hash,
            "cache_hit": True,
            "target_epsg": str(target_epsg),
            "raster_crs": crs_s,
            "buffer_m": buf,
            "buffered_bbox_utm": bbox_sig,
            "clipped_bounds_src_crs": [round(float(bs_s.left), 6), round(float(bs_s.bottom), 6), round(float(bs_s.right), 6), round(float(bs_s.top), 6)],
            "full_shape": sh_s,
            "window_shape": sh_s,
            "source_size_kb": kb_s,
            "clipped_size_kb": kb_s,
            "pixel_res_m": round(abs(rx_s), 4),
            "resolution_m": [round(rx_s, 3), round(ry_s, 3)],
            "classified_source": cls_s,
            "dem_vertical_uncertainty_m": sig_s,
            "timestamp_utc": _utc_now_iso(),
        }

    if out_tif.exists() and out_tif.stat().st_size > 0 and meta_sidecar.exists():
        try:
            cached = json.loads(meta_sidecar.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and cached.get("source_file_hash") == src_hash
                and cached.get("buffered_bbox_utm") == bbox_sig
                and str(cached.get("target_epsg") or "").upper() == str(target_epsg or "").upper()
            ):
                cached["clipped_tif_path"] = str(out_tif.resolve())
                cached["cache_hit"] = True
                return cached
        except Exception:
            pass

    import rasterio  # type: ignore
    from rasterio.warp import transform_bounds as rio_transform_bounds  # type: ignore
    from rasterio.windows import Window, from_bounds as rio_window_from_bounds  # type: ignore

    with rasterio.open(src_p) as src:
        res_x_m, res_y_m, src_crs_str, classified_source, sigma_dem_m = _inspect_raster_resolution_m(src)
        b = src.bounds
        src_crs = src.crs

        if src_crs is not None and target_epsg:
            t_crs = rasterio.crs.CRS.from_string(str(target_epsg))
            if t_crs != src_crs:
                req_left, req_bottom, req_right, req_top = rio_transform_bounds(
                    t_crs, src_crs, bx0, by0, bx1, by1, densify_pts=21
                )
            else:
                req_left, req_bottom, req_right, req_top = bx0, by0, bx1, by1
        else:
            req_left, req_bottom, req_right, req_top = bx0, by0, bx1, by1

        cl_left = max(float(b.left), float(req_left))
        cl_bottom = max(float(b.bottom), float(req_bottom))
        cl_right = min(float(b.right), float(req_right))
        cl_top = min(float(b.top), float(req_top))

        if cl_left >= cl_right or cl_bottom >= cl_top:
            raise ValueError(
                f"DEM COVERAGE FAILURE: Study area (+{buf:.0f} m buffer) in {target_epsg} "
                f"does not overlap GeoTIFF '{src_p.name}' bounds ({b.left:.4f}, {b.bottom:.4f}, {b.right:.4f}, {b.top:.4f})."
            )

        raw_win = rio_window_from_bounds(cl_left, cl_bottom, cl_right, cl_top, transform=src.transform)
        col_off = max(0, int(math.floor(raw_win.col_off)) - 1)
        row_off = max(0, int(math.floor(raw_win.row_off)) - 1)
        col_end = min(int(src.width), int(math.ceil(raw_win.col_off + raw_win.width)) + 1)
        row_end = min(int(src.height), int(math.ceil(raw_win.row_off + raw_win.height)) + 1)
        win = Window(col_off, row_off, max(1, col_end - col_off), max(1, row_end - row_off))

        sub_arr = src.read(1, window=win)
        win_tf = src.window_transform(win)

        profile = src.profile.copy()
        profile.update({
            "driver": "GTiff",
            "height": int(win.height),
            "width": int(win.width),
            "count": 1,
            "transform": win_tf,
            "compress": "deflate",
        })
        if int(win.height) >= 16 and int(win.width) >= 16:
            profile.update({"tiled": True, "blockxsize": 16, "blockysize": 16})
        else:
            profile.pop("tiled", None)
            profile.pop("blockxsize", None)
            profile.pop("blockysize", None)

        tmp_out = out_tif.with_suffix(".tif.tmp")
        with rasterio.open(tmp_out, "w", **profile) as dst:
            dst.write(sub_arr, 1)

        full_shape = [int(src.height), int(src.width)]
        win_shape = [int(win.height), int(win.width)]

    tmp_out.replace(out_tif)
    src_size_kb = round(src_p.stat().st_size / 1024.0, 2)
    clipped_size_kb = round(out_tif.stat().st_size / 1024.0, 2)
    result: Dict[str, Any] = {
        "clipped_tif_path": str(out_tif.resolve()),
        "source_tif_path": str(src_p.resolve()),
        "source_file_name": src_p.name,
        "source_file_hash": src_hash,
        "clipped_file_hash": compute_fast_file_hash(out_tif),
        "cache_hit": False,
        "target_epsg": str(target_epsg),
        "raster_crs": src_crs_str,
        "buffer_m": buf,
        "buffered_bbox_utm": bbox_sig,
        "clipped_bounds_src_crs": [round(cl_left, 6), round(cl_bottom, 6), round(cl_right, 6), round(cl_top, 6)],
        "full_shape": full_shape,
        "window_shape": win_shape,
        "source_size_kb": src_size_kb,
        "clipped_size_kb": clipped_size_kb,
        "pixel_res_m": round(abs(res_x_m), 4),
        "resolution_m": [round(res_x_m, 3), round(res_y_m, 3)],
        "classified_source": classified_source,
        "dem_vertical_uncertainty_m": sigma_dem_m,
        "timestamp_utc": _utc_now_iso(),
    }
    try:
        meta_sidecar.write_text(json.dumps(result, indent=2), encoding="utf-8")
    except Exception:
        pass
    return result


def sample_dem_preview_points_windowed(
    tif_path: Union[Path, str],
    bbox_utm: Optional[Tuple[float, float, float, float]],
    target_epsg: str,
    max_grid_dim: int = 16,
    buffer_m: float = 250.0,
) -> Tuple[List[Dict[str, Any]], Optional[Tuple[float, float, float, float]]]:
    """Read a lightweight windowed coarse sample grid from a GeoTIFF for UI terrain previews (never reads full 80 MB raster)."""
    p = Path(tif_path)
    if not p.exists() or not p.is_file():
        return [], None

    import rasterio  # type: ignore
    from rasterio.enums import Resampling  # type: ignore
    from rasterio.warp import transform as rio_transform, transform_bounds as rio_transform_bounds  # type: ignore
    from rasterio.windows import Window, from_bounds as rio_window_from_bounds  # type: ignore

    pts: List[Dict[str, Any]] = []
    with rasterio.open(p) as src:
        b = src.bounds
        src_crs = src.crs
        nodata = float(src.nodata) if src.nodata is not None else None
        t_crs = rasterio.crs.CRS.from_string(str(target_epsg)) if target_epsg else None

        if bbox_utm is not None:
            bx0, by0, bx1, by1 = [float(v) for v in bbox_utm]
            bx0 -= buffer_m
            by0 -= buffer_m
            bx1 += buffer_m
            by1 += buffer_m
            if src_crs is not None and t_crs is not None and t_crs != src_crs:
                rl, rb, rr, rt = rio_transform_bounds(t_crs, src_crs, bx0, by0, bx1, by1, densify_pts=11)
            else:
                rl, rb, rr, rt = bx0, by0, bx1, by1
            cl_l = max(float(b.left), float(rl))
            cl_b = max(float(b.bottom), float(rb))
            cl_r = min(float(b.right), float(rr))
            cl_t = min(float(b.top), float(rt))
            if cl_l >= cl_r or cl_b >= cl_t:
                return [], None
            raw_win = rio_window_from_bounds(cl_l, cl_b, cl_r, cl_t, transform=src.transform)
            col_off = max(0, int(math.floor(raw_win.col_off)))
            row_off = max(0, int(math.floor(raw_win.row_off)))
            col_end = min(int(src.width), int(math.ceil(raw_win.col_off + raw_win.width)))
            row_end = min(int(src.height), int(math.ceil(raw_win.row_off + raw_win.height)))
            win = Window(col_off, row_off, max(1, col_end - col_off), max(1, row_end - row_off))
            out_h = min(max_grid_dim, int(win.height))
            out_w = min(max_grid_dim, int(win.width))
            arr = src.read(1, window=win, out_shape=(out_h, out_w), resampling=Resampling.bilinear).astype(float)
            win_tf = src.window_transform(win)
            scale_x = float(win.width) / float(out_w)
            scale_y = float(win.height) / float(out_h)

            xs_s, ys_s, zs_s = [], [], []
            for r_i in range(out_h):
                for c_i in range(out_w):
                    zv = float(arr[r_i, c_i])
                    if not math.isfinite(zv) or (nodata is not None and math.isclose(zv, nodata, rel_tol=1e-6, abs_tol=1e-6)):
                        continue
                    xs_pt, ys_pt = win_tf @ ((c_i + 0.5) * scale_x, (r_i + 0.5) * scale_y)
                    xs_s.append(float(xs_pt))
                    ys_s.append(float(ys_pt))
                    zs_s.append(round(zv, 2))
            if xs_s:
                if src_crs is not None and t_crs is not None and t_crs != src_crs:
                    xs_u, ys_u = rio_transform(src_crs, t_crs, xs_s, ys_s)
                else:
                    xs_u, ys_u = xs_s, ys_s
                for idx_pt, (xv, yv, zv) in enumerate(zip(xs_u, ys_u, zs_s), start=1):
                    if _is_finite(xv) and _is_finite(yv):
                        pts.append({"id": f"DEM_{idx_pt}", "x": round(float(xv), 2), "y": round(float(yv), 2), "elev_m": zv})

        if src_crs is not None and src_crs.is_geographic and t_crs is not None:
            bl, bb, br, bt = rio_transform_bounds(src_crs, t_crs, b.left, b.bottom, b.right, b.top)
            out_bbox: Optional[Tuple[float, float, float, float]] = (float(bl), float(bb), float(br), float(bt))
        elif src_crs is not None and t_crs is not None and t_crs != src_crs:
            bl, bb, br, bt = rio_transform_bounds(src_crs, t_crs, b.left, b.bottom, b.right, b.top)
            out_bbox = (float(bl), float(bb), float(br), float(bt))
        else:
            out_bbox = (float(b.left), float(b.bottom), float(b.right), float(b.top))
    return pts, out_bbox


def _sample_geotiff_raw_with_crs(
    tif_path: Path,
    node_coords_utm: Dict[str, Tuple[float, float]],
    target_epsg: Optional[str] = None,
) -> Tuple[Dict[str, float], List[str], Dict[str, Any]]:
    """Window-sample a local GeoTIFF with automatic CRS reprojection (never reads full raster into RAM)."""
    elevs: Dict[str, float] = {}
    missing: List[str] = []
    outside_nodes: List[str] = []
    nodata_nodes: List[str] = []
    res_x_m: float = 0.0
    res_y_m: float = 0.0
    src_crs_str = target_epsg or "Unknown"
    reader_used = "rasterio_windowed"
    dem_method = "geotiff_rasterio_windowed_bilinear"
    window_shape = [0, 0]
    full_shape = [0, 0]
    bounds_out: Optional[List[float]] = None

    try:
        import rasterio  # type: ignore
        from rasterio.warp import transform as rio_transform  # type: ignore
        from rasterio.windows import Window, from_bounds as rio_window_from_bounds  # type: ignore

        with rasterio.open(tif_path) as src:
            nodata = float(src.nodata) if src.nodata is not None else None
            b = src.bounds
            bounds_out = [float(b.left), float(b.bottom), float(b.right), float(b.top)]
            src_crs = src.crs
            full_shape = [int(src.height), int(src.width)]
            res_x_m, res_y_m, src_crs_str, _, _ = _inspect_raster_resolution_m(src)
            if src_crs is None and target_epsg:
                src_crs_str = str(target_epsg)

            nids = list(node_coords_utm.keys())
            xs_in = [float(node_coords_utm[n][0]) for n in nids]
            ys_in = [float(node_coords_utm[n][1]) for n in nids]

            if src_crs is not None and target_epsg and nids:
                try:
                    t_crs = rasterio.crs.CRS.from_string(str(target_epsg))
                    if t_crs != src_crs:
                        xs_s, ys_s = rio_transform(t_crs, src_crs, xs_in, ys_in)
                    else:
                        xs_s, ys_s = xs_in, ys_in
                except Exception:
                    xs_s, ys_s = xs_in, ys_in
            else:
                xs_s, ys_s = xs_in, ys_in

            in_pts: List[Tuple[str, float, float]] = []
            for nid, x_q, y_q in zip(nids, xs_s, ys_s):
                if not (_is_finite(x_q) and _is_finite(y_q)) or not (b.left <= x_q <= b.right and b.bottom <= y_q <= b.top):
                    missing.append(nid)
                    outside_nodes.append(
                        f"{nid} ({float(x_q):.2f}, {float(y_q):.2f})"
                        if _is_finite(x_q) and _is_finite(y_q)
                        else f"{nid} ({x_q!r}, {y_q!r})"
                    )
                else:
                    in_pts.append((nid, float(x_q), float(y_q)))

            if in_pts:
                rx_raw = abs(float(src.res[0]))
                ry_raw = abs(float(src.res[1]))
                pad_x = max(2.0 * rx_raw, 1e-6)
                pad_y = max(2.0 * ry_raw, 1e-6)
                qx0 = max(float(b.left), min(p[1] for p in in_pts) - pad_x)
                qy0 = max(float(b.bottom), min(p[2] for p in in_pts) - pad_y)
                qx1 = min(float(b.right), max(p[1] for p in in_pts) + pad_x)
                qy1 = min(float(b.top), max(p[2] for p in in_pts) + pad_y)
                if qx1 <= qx0:
                    qx1 = min(float(b.right), qx0 + max(rx_raw, 1e-6))
                if qy1 <= qy0:
                    qy1 = min(float(b.top), qy0 + max(ry_raw, 1e-6))

                raw_win = rio_window_from_bounds(qx0, qy0, qx1, qy1, transform=src.transform)
                col_off = max(0, int(math.floor(raw_win.col_off)) - 1)
                row_off = max(0, int(math.floor(raw_win.row_off)) - 1)
                col_end = min(int(src.width), int(math.ceil(raw_win.col_off + raw_win.width)) + 1)
                row_end = min(int(src.height), int(math.ceil(raw_win.row_off + raw_win.height)) + 1)
                win = Window(col_off, row_off, max(1, col_end - col_off), max(1, row_end - row_off))

                arr = src.read(1, window=win).astype(float)
                inv_tf = ~src.window_transform(win)
                window_shape = [int(arr.shape[0]), int(arr.shape[1])]

                for nid, x_q, y_q in in_pts:
                    col_f, row_f = inv_tf @ (x_q, y_q)
                    val = _bilinear_sample_grid(arr, col_f - 0.5, row_f - 0.5, nodata)
                    if val is None:
                        missing.append(nid)
                        nodata_nodes.append(nid)
                    else:
                        elevs[nid] = round(val, 3)
            reader_used = "rasterio_windowed"
            dem_method = "geotiff_rasterio_windowed_bilinear"
    except ImportError:
        from PIL import Image

        with Image.open(tif_path) as img:
            tags = getattr(img, "tag_v2", {})
            arr = np.asarray(img, dtype=float)
            if arr.ndim == 3:
                arr = arr[:, :, 0]
            h, w = arr.shape
            full_shape = [int(h), int(w)]
            nd_raw = tags.get(42113)
            nodata = float(str(nd_raw).strip("\x00 ").strip()) if nd_raw is not None else None
            if 33550 in tags and 33922 in tags:
                sx, sy = float(tags[33550][0]), float(tags[33550][1])
                ti, tj, _, x0, y0, _ = [float(v) for v in tags[33922][:6]]
                if sx <= 0 or sy <= 0:
                    raise ValueError(f"GeoTIFF '{tif_path.name}' has invalid ModelPixelScaleTag ({sx}, {sy}).")
                xmin, xmax = x0 - ti * sx, x0 - ti * sx + w * sx
                ymax, ymin = y0 + tj * sy, y0 + tj * sy - h * sy
                bounds_out = [xmin, ymin, xmax, ymax]
                is_geo = (-180.0 <= xmin <= 180.0 and -180.0 <= xmax <= 180.0 and -90.0 <= ymin <= 90.0 and -90.0 <= ymax <= 90.0 and sx < 1.0)
                if is_geo:
                    lat_mid = 0.5 * (ymin + ymax)
                    res_x_m = sx * 111320.0 * max(math.cos(math.radians(lat_mid)), 0.1)
                    res_y_m = sy * 111320.0
                    src_crs_str = "EPSG:4326"
                else:
                    res_x_m, res_y_m = sx, sy
                    src_crs_str = target_epsg or "Projected"
                for nid, (x, y) in node_coords_utm.items():
                    x_q, y_q = unproject_epsg_to_wgs84(x, y, target_epsg) if (is_geo and target_epsg) else (x, y)
                    if not (xmin <= x_q <= xmax and ymin <= y_q <= ymax):
                        missing.append(nid)
                        outside_nodes.append(f"{nid} ({x_q:.2f}, {y_q:.2f})")
                        continue
                    val = _bilinear_sample_grid(arr, (x_q - xmin) / sx - 0.5, (ymax - y_q) / sy - 0.5, nodata)
                    if val is None:
                        missing.append(nid)
                        nodata_nodes.append(nid)
                    else:
                        elevs[nid] = round(val, 3)
                reader_used = "pillow_geotiff_tags"
                dem_method = "geotiff_pillow_bilinear"
            elif 34264 in tags:
                tf = np.array([float(v) for v in tags[34264][:16]], dtype=float).reshape(4, 4)
                a_mat = tf[:2, :2]
                b_vec = tf[:2, 3]
                inv_a = np.linalg.inv(a_mat)
                res_x_m = float(math.hypot(float(a_mat[0, 0]), float(a_mat[1, 0])))
                res_y_m = float(math.hypot(float(a_mat[0, 1]), float(a_mat[1, 1])))
                src_crs_str = target_epsg or "Projected"
                for nid, (x, y) in node_coords_utm.items():
                    col_f, row_f = inv_a @ (np.array([x, y]) - b_vec)
                    if not (0.0 <= col_f <= w and 0.0 <= row_f <= h):
                        missing.append(nid)
                        outside_nodes.append(f"{nid} ({x:.2f}, {y:.2f})")
                        continue
                    val = _bilinear_sample_grid(arr, float(col_f) - 0.5, float(row_f) - 0.5, nodata)
                    if val is None:
                        missing.append(nid)
                        nodata_nodes.append(nid)
                    else:
                        elevs[nid] = round(val, 3)
                reader_used = "pillow_geotiff_affine_tags"
                dem_method = "geotiff_pillow_affine_bilinear"
            else:
                raise ValueError(
                    f"GeoTIFF '{tif_path.name}' lacks readable GeoTIFF tags (33550/33922 or 34264) and "
                    "`rasterio` is not installed. Install `rasterio` or export a georeferenced GeoTIFF / DEM CSV."
                )

    pixel_res_m = round(abs(res_x_m), 4)
    if pixel_res_m <= 5.0:
        classified_source = "Local_LiDAR_Survey_DEM"
        sigma_dem_m = 0.50
    else:
        classified_source = "Local_GeoTIFF_DEM"
        sigma_dem_m = 1.50

    meta = {
        "file": tif_path.name,
        "dem_file": str(tif_path),
        "dem_method": dem_method,
        "reader": reader_used,
        "raster_crs": src_crs_str,
        "target_epsg": target_epsg,
        "pixel_res_m": pixel_res_m,
        "resolution_m": (round(res_x_m, 3), round(res_y_m, 3)),
        "classified_source": classified_source,
        "dem_vertical_uncertainty_m": sigma_dem_m,
        "vertical_uncertainty_m": sigma_dem_m,
        "geotiff_sampled_count": len(elevs),
        "bounds": bounds_out,
        "shape": full_shape,
        "window_shape": window_shape,
        "outside_nodes": outside_nodes,
        "nodata_nodes": nodata_nodes,
    }
    return elevs, missing, meta


def _sample_local_geotiff(
    tif_path: Path,
    node_coords_utm: Dict[str, Tuple[float, float]],
    target_epsg: Optional[str] = None,
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    elevs, missing, meta = _sample_geotiff_raw_with_crs(tif_path, node_coords_utm, target_epsg=target_epsg)
    if missing:
        raise ValueError(f"DEM COVERAGE FAILURE (User_GeoTIFF '{tif_path.name}'): node(s) missing elevation: {missing}")

    return elevs, {
        "source": "User_GeoTIFF",
        "classified_source": meta["classified_source"],
        "file": tif_path.name,
        "reader": meta["reader"],
        "raster_crs": meta["raster_crs"],
        "resolution_m": meta["resolution_m"],
        "pixel_res_m": meta["pixel_res_m"],
        "dem_vertical_uncertainty_m": meta["dem_vertical_uncertainty_m"],
        "vertical_uncertainty_m": meta["vertical_uncertainty_m"],
        "vertical_datum": "Local GeoTIFF Vertical Datum",
        "node_count": len(elevs),
        "timestamp_utc": _utc_now_iso(),
    }


def sample_geotiff_with_crs_and_fallback(
    tif_path: Union[Path, str],
    node_coords_utm: Dict[str, Tuple[float, float]],
    target_epsg: str,
    fallback_api_dataset: Optional[str] = "copernicus_glo30",
    hull_node_ids: Optional[Set[str]] = None,
    timeout_s: int = 35,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """Sample local GeoTIFF (.tif) with automatic CRS transform & resolution-based sigma_DEM,
    falling back to open global DEM strictly for out-of-bounds pixels."""
    p = Path(tif_path)
    if not p.exists():
        raise FileNotFoundError(f"Local GeoTIFF DEM file not found: {p}")
    elevs, missing, meta = _sample_geotiff_raw_with_crs(p, node_coords_utm, target_epsg=target_epsg)

    hull_set = set(hull_node_ids or set())
    oob_real_nodes = [nid for nid in missing if nid not in hull_set]
    oob_fallback_nodes: List[str] = []
    oob_fallback_source: Optional[str] = None

    if missing:
        from .gem15_acquisition import is_gem15_dataset
        eff_fallback_dataset = "copernicus_glo30" if is_gem15_dataset(fallback_api_dataset) else fallback_api_dataset
        oob_coords = {nid: node_coords_utm[nid] for nid in missing}
        if eff_fallback_dataset:
            try:
                fb = sample_dem_with_provenance(
                    node_coords_utm=oob_coords,
                    target_epsg=target_epsg,
                    local_geotiff_path=None,
                    api_dataset=eff_fallback_dataset,
                    timeout_s=timeout_s,
                    http_adapter=http_adapter,
                )
                for nid, zv in fb["elevations"].items():
                    elevs[nid] = round(float(zv), 3)
                oob_fallback_nodes = list(missing)
                oob_fallback_source = str((fb.get("provenance") or {}).get("source") or fallback_api_dataset)
            except Exception as exc:
                # If ONLY padded hull corners fell outside GeoTIFF while all real junctions succeeded,
                # fill hull corners from nearest sampled GeoTIFF junction cleanly without failing offline.
                if not oob_real_nodes and elevs:
                    sampled_items = [(nid, node_coords_utm[nid], z) for nid, z in elevs.items() if nid in node_coords_utm]
                    for h_id in missing:
                        hx, hy = node_coords_utm[h_id]
                        nearest = min(sampled_items, key=lambda it: math.hypot(hx - it[1][0], hy - it[1][1]))
                        elevs[h_id] = nearest[2]
                    oob_fallback_nodes = list(missing)
                    oob_fallback_source = "Nearest_GeoTIFF_Edge_Extrapolation_HullOnly"
                else:
                    raise RuntimeError(
                        f"GeoTIFF '{p.name}' lacked coverage for {len(oob_real_nodes)} node(s) ({oob_real_nodes[:5]}) "
                        f"and open DEM fallback ({eff_fallback_dataset}) failed: {exc}"
                    ) from exc
        else:
            if not oob_real_nodes and elevs:
                sampled_items = [(nid, node_coords_utm[nid], z) for nid, z in elevs.items() if nid in node_coords_utm]
                for h_id in missing:
                    hx, hy = node_coords_utm[h_id]
                    nearest = min(sampled_items, key=lambda it: math.hypot(hx - it[1][0], hy - it[1][1]))
                    elevs[h_id] = nearest[2]
                oob_fallback_nodes = list(missing)
                oob_fallback_source = "Nearest_GeoTIFF_Edge_Extrapolation_HullOnly"
            else:
                raise ValueError(
                    f"DEM COVERAGE FAILURE (Local GeoTIFF '{p.name}'): node(s) outside raster bounds: {oob_real_nodes}"
                )

    prov: Dict[str, Any] = {
        "source": meta["classified_source"],
        "file": p.name,
        "reader": meta["reader"],
        "raster_crs": meta["raster_crs"],
        "target_epsg": target_epsg,
        "resolution_m": meta["pixel_res_m"],
        "resolution_xy_m": list(meta["resolution_m"]),
        "dem_vertical_uncertainty_m": meta["dem_vertical_uncertainty_m"],
        "vertical_uncertainty_m": meta["vertical_uncertainty_m"],
        "geotiff_sampled_count": meta["geotiff_sampled_count"],
        "oob_fallback_count": len(oob_fallback_nodes),
        "oob_fallback_nodes": oob_fallback_nodes,
        "oob_fallback_source": oob_fallback_source,
        "vertical_datum": "Local GeoTIFF Vertical Datum",
        "node_count": len(elevs),
        "timestamp_utc": _utc_now_iso(),
    }
    return {
        "elevations": elevs,
        "dem_vertical_uncertainty_m": meta["dem_vertical_uncertainty_m"],
        "provenance": prov,
    }


def sample_dem_with_provenance(
    node_coords_utm: Dict[str, Tuple[float, float]],
    target_epsg: str,
    local_geotiff_path: Optional[Path] = None,
    api_dataset: str = "copernicus_glo30",
    out_csv_path: Optional[Path] = None,
    timeout_s: int = 35,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """Sample node elevations with explicit provenance and multi-source open DEM failover.

    Failover order when local_geotiff_path is None:
      1. OpenTopoData (cop30m / copernicus30 / srtm30m),
      2. Open-Meteo Elevation API (https://api.open-meteo.com/v1/elevation),
      3. Open-Elevation API (https://api.open-elevation.com/api/v1/lookup).
    """
    if not node_coords_utm:
        raise ValueError("node_coords_utm must contain at least one node to sample DEM elevations.")

    if local_geotiff_path is not None:
        elevs, prov = _sample_local_geotiff(Path(local_geotiff_path), node_coords_utm, target_epsg=target_epsg)
    else:
        ds_map = {
            "copernicus_glo30": (("cop30m", "copernicus30"), "Copernicus_GLO30", 30.0, "EGM2008"),
            "srtmgl1": (("srtm30m",), "SRTMGL1", 30.0, "EGM96"),
        }
        key = api_dataset.strip().lower()
        if key not in ds_map:
            raise ValueError(f"Unsupported global DEM api_dataset '{api_dataset}'. Use 'copernicus_glo30' or 'srtmgl1'.")
        otd_datasets, source_tag, res_m, v_datum = ds_map[key]

        nids = list(node_coords_utm.keys())
        ll_list = [unproject_epsg_to_wgs84(x, y, target_epsg) for (x, y) in (node_coords_utm[n] for n in nids)]

        adapter = resolve_http_adapter(http_adapter)
        elevs = {}
        prov = {}
        failover_errors: List[str] = []
        batch_size = 90

        # Tier 1: OpenTopoData (cop30m / copernicus30 / srtm30m)
        for otd_name in otd_datasets:
            endpoint = f"https://api.opentopodata.org/v1/{otd_name}"
            try:
                tmp_elevs: Dict[str, float] = {}
                missing: List[str] = []
                for start in range(0, len(nids), batch_size):
                    batch_nids = nids[start : start + batch_size]
                    batch_ll = ll_list[start : start + batch_size]
                    loc_param = "|".join(f"{lat:.6f},{lon:.6f}" for lon, lat in batch_ll)
                    resp = adapter.get(
                        endpoint,
                        params={"locations": loc_param, "interpolation": "bilinear"},
                        headers={"User-Agent": USER_AGENT},
                        timeout=timeout_s,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    results = data.get("results") or []
                    if len(results) != len(batch_nids):
                        raise RuntimeError(f"Returned {len(results)} rows for {len(batch_nids)} queried nodes.")
                    for nid, res in zip(batch_nids, results):
                        val = res.get("elevation")
                        if not _is_finite(val):
                            missing.append(nid)
                        else:
                            tmp_elevs[nid] = round(float(val), 3)
                if missing:
                    raise ValueError(f"DEM COVERAGE FAILURE ({source_tag}): node(s) missing valid elevation: {missing}")
                elevs = tmp_elevs
                prov = {
                    "source": source_tag,
                    "api_endpoint": endpoint,
                    "resolution_m": res_m,
                    "vertical_datum": v_datum,
                    "epsg": target_epsg,
                    "node_count": len(elevs),
                    "failover_errors": failover_errors,
                    "timestamp_utc": _utc_now_iso(),
                }
                break
            except Exception as exc:
                failover_errors.append(f"{endpoint}: {exc}")

        # Tier 2: Open-Meteo Elevation API failover
        if not elevs:
            om_endpoint = "https://api.open-meteo.com/v1/elevation"
            try:
                tmp_elevs = {}
                missing = []
                for start in range(0, len(nids), batch_size):
                    batch_nids = nids[start : start + batch_size]
                    batch_ll = ll_list[start : start + batch_size]
                    lat_param = ",".join(f"{lat:.6f}" for _, lat in batch_ll)
                    lon_param = ",".join(f"{lon:.6f}" for lon, _ in batch_ll)
                    resp = adapter.get(
                        om_endpoint,
                        params={"latitude": lat_param, "longitude": lon_param},
                        headers={"User-Agent": USER_AGENT},
                        timeout=timeout_s,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    vals = data.get("elevation") or []
                    if len(vals) != len(batch_nids):
                        raise RuntimeError(f"Open-Meteo returned {len(vals)} rows for {len(batch_nids)} nodes.")
                    for nid, val in zip(batch_nids, vals):
                        if not _is_finite(val):
                            missing.append(nid)
                        else:
                            tmp_elevs[nid] = round(float(val), 3)
                if missing:
                    raise ValueError(f"DEM COVERAGE FAILURE (OpenMeteo_Elevation_API): node(s) missing elevation: {missing}")
                elevs = tmp_elevs
                prov = {
                    "source": "OpenMeteo_Elevation_API",
                    "api_endpoint": om_endpoint,
                    "resolution_m": 90.0,
                    "vertical_datum": "EGM2008",
                    "epsg": target_epsg,
                    "node_count": len(elevs),
                    "failover_from": source_tag,
                    "failover_errors": failover_errors,
                    "timestamp_utc": _utc_now_iso(),
                }
            except Exception as exc:
                failover_errors.append(f"{om_endpoint}: {exc}")

        # Tier 3: Open-Elevation API failover
        if not elevs:
            oe_endpoint = "https://api.open-elevation.com/api/v1/lookup"
            try:
                tmp_elevs = {}
                missing = []
                for start in range(0, len(nids), batch_size):
                    batch_nids = nids[start : start + batch_size]
                    batch_ll = ll_list[start : start + batch_size]
                    loc_param = "|".join(f"{lat:.6f},{lon:.6f}" for lon, lat in batch_ll)
                    resp = adapter.get(
                        oe_endpoint,
                        params={"locations": loc_param},
                        headers={"User-Agent": USER_AGENT},
                        timeout=timeout_s,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    results = data.get("results") or []
                    if len(results) != len(batch_nids):
                        raise RuntimeError(f"Open-Elevation returned {len(results)} rows for {len(batch_nids)} nodes.")
                    for nid, res in zip(batch_nids, results):
                        val = res.get("elevation")
                        if not _is_finite(val):
                            missing.append(nid)
                        else:
                            tmp_elevs[nid] = round(float(val), 3)
                if missing:
                    raise ValueError(f"DEM COVERAGE FAILURE (OpenElevation_API): node(s) missing elevation: {missing}")
                elevs = tmp_elevs
                prov = {
                    "source": "OpenElevation_API",
                    "api_endpoint": oe_endpoint,
                    "resolution_m": 30.0,
                    "vertical_datum": "EGM96",
                    "epsg": target_epsg,
                    "node_count": len(elevs),
                    "failover_from": source_tag,
                    "failover_errors": failover_errors,
                    "timestamp_utc": _utc_now_iso(),
                }
            except Exception as exc:
                failover_errors.append(f"{oe_endpoint}: {exc}")

        if not elevs:
            raise RuntimeError(
                "All open DEM elevation services failed (" + " | ".join(failover_errors) + ")."
            )

    saved_csv = None
    if out_csv_path is not None:
        out_p = Path(out_csv_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8", newline="") as f:
            f.write("node_id,elevation_m\n")
            for nid, z_val in elevs.items():
                f.write(f"{nid},{z_val}\n")
        saved_csv = str(out_p.resolve())

    return {"elevations": elevs, "csv_path": saved_csv, "provenance": prov}


def apply_along_reach_median_spike_filter(
    nodes: Dict[str, Dict[str, Any]],
    links: List[Dict[str, Any]],
    spike_threshold_m: float = 5.0,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """3-point along-reach median DEM elevation filter suppressing isolated >5 m spikes while preserving monotonic slopes."""
    if not nodes:
        return nodes, {
            "enabled": True,
            "spike_threshold_m": float(spike_threshold_m),
            "spikes_smoothed_count": 0,
            "smoothed_nodes": [],
        }

    thresh = max(float(spike_threshold_m), 0.0)
    raw_z: Dict[str, float] = {nid: float(nd["elev"]) for nid, nd in nodes.items()}
    raw_min = min(raw_z.values())
    raw_max = max(raw_z.values())

    adj: Dict[str, Set[str]] = {nid: set() for nid in nodes}
    for lk in links:
        u = str(lk.get("from_node") or "")
        v = str(lk.get("to_node") or "")
        if u in adj and v in adj and u != v:
            adj[u].add(v)
            adj[v].add(u)

    smoothed_nodes_log: List[Dict[str, Any]] = []
    out_nodes: Dict[str, Dict[str, Any]] = {nid: dict(nd) for nid, nd in nodes.items()}

    for nid in sorted(nodes.keys()):
        nbrs = sorted(adj.get(nid, set()))
        z_cur = raw_z[nid]
        if len(nbrs) == 2:
            z1, z2 = raw_z[nbrs[0]], raw_z[nbrs[1]]
            # Exact 3-point local median: leaves monotonic slopes (z1 <= z_cur <= z2 or z2 <= z_cur <= z1) 100% intact
            med = sorted([z1, z_cur, z2])[1]
            if abs(z_cur - med) > thresh + 1e-9:
                out_nodes[nid]["elev"] = round(med, 3)
                smoothed_nodes_log.append({
                    "node_id": nid,
                    "raw_elev_m": round(z_cur, 3),
                    "smoothed_elev_m": round(med, 3),
                    "spike_delta_m": round(z_cur - med, 3),
                })
        elif len(nbrs) >= 3:
            nz = [raw_z[nb] for nb in nbrs]
            all_below = all((z_cur - z_nb) > thresh + 1e-9 for z_nb in nz)
            all_above = all((z_nb - z_cur) > thresh + 1e-9 for z_nb in nz)
            if all_below or all_above:
                med_all = float(np.median(nz))
                out_nodes[nid]["elev"] = round(med_all, 3)
                smoothed_nodes_log.append({
                    "node_id": nid,
                    "raw_elev_m": round(z_cur, 3),
                    "smoothed_elev_m": round(med_all, 3),
                    "spike_delta_m": round(z_cur - med_all, 3),
                })

    sm_vals = [float(nd["elev"]) for nd in out_nodes.values()]
    audit = {
        "enabled": True,
        "spike_threshold_m": round(thresh, 3),
        "raw_elev_min_m": round(raw_min, 3),
        "raw_elev_max_m": round(raw_max, 3),
        "smoothed_elev_min_m": round(min(sm_vals), 3),
        "smoothed_elev_max_m": round(max(sm_vals), 3),
        "spikes_smoothed_count": len(smoothed_nodes_log),
        "smoothed_nodes": smoothed_nodes_log,
    }
    return out_nodes, audit


def _make_geotiff_point_sampler(
    tif_path: Path,
    bbox_utm: Optional[Tuple[float, float, float, float]] = None,
    target_epsg: Optional[str] = None,
    buffer_m: float = DEM_CLIP_BUFFER_M,
) -> Callable[[float, float], float]:
    """Build a fast windowed bilinear elevation sampler (x_utm, y_utm) -> z_m from a local GeoTIFF (never reads full raster)."""
    p = Path(tif_path)
    try:
        import rasterio  # type: ignore
        from rasterio.warp import transform as rio_transform, transform_bounds as rio_transform_bounds  # type: ignore
        from rasterio.windows import Window, from_bounds as rio_window_from_bounds  # type: ignore

        with rasterio.open(p) as src:
            nodata = float(src.nodata) if src.nodata is not None else None
            b = src.bounds
            src_crs = src.crs
            rx_raw = abs(float(src.res[0]))
            ry_raw = abs(float(src.res[1]))
            need_xform = bool(src_crs is not None and target_epsg and rasterio.crs.CRS.from_string(str(target_epsg)) != src_crs)
            t_crs = rasterio.crs.CRS.from_string(str(target_epsg)) if (need_xform and target_epsg) else None

            if bbox_utm is not None:
                bx0, by0, bx1, by1 = [float(v) for v in bbox_utm]
                bx0 -= buffer_m
                by0 -= buffer_m
                bx1 += buffer_m
                by1 += buffer_m
                if need_xform and t_crs is not None:
                    rl, rb, rr, rt = rio_transform_bounds(t_crs, src_crs, bx0, by0, bx1, by1, densify_pts=11)
                else:
                    rl, rb, rr, rt = bx0, by0, bx1, by1
                cl_l = max(float(b.left), float(rl))
                cl_b = max(float(b.bottom), float(rb))
                cl_r = min(float(b.right), float(rr))
                cl_t = min(float(b.top), float(rt))
                if cl_l >= cl_r or cl_b >= cl_t:
                    raise ValueError(f"Requested study area does not overlap DEM GeoTIFF '{p.name}'.")
                raw_win = rio_window_from_bounds(cl_l, cl_b, cl_r, cl_t, transform=src.transform)
                col_off = max(0, int(math.floor(raw_win.col_off)) - 1)
                row_off = max(0, int(math.floor(raw_win.row_off)) - 1)
                col_end = min(int(src.width), int(math.ceil(raw_win.col_off + raw_win.width)) + 1)
                row_end = min(int(src.height), int(math.ceil(raw_win.row_off + raw_win.height)) + 1)
                win = Window(col_off, row_off, max(1, col_end - col_off), max(1, row_end - row_off))
                arr = src.read(1, window=win).astype(float)
                inv_tf = ~src.window_transform(win)

                def _sample_windowed_mem(x: float, y: float) -> float:
                    if need_xform and t_crs is not None:
                        xq_l, yq_l = rio_transform(t_crs, src_crs, [float(x)], [float(y)])
                        xq, yq = float(xq_l[0]), float(yq_l[0])
                    else:
                        xq, yq = float(x), float(y)
                    if not (cl_l <= xq <= cl_r and cl_b <= yq <= cl_t):
                        raise ValueError(f"Coordinate ({x}, {y}) outside DEM GeoTIFF window '{p.name}'.")
                    col_f, row_f = inv_tf @ (xq, yq)
                    val = _bilinear_sample_grid(arr, col_f - 0.5, row_f - 0.5, nodata)
                    if val is None:
                        raise ValueError(f"NoData elevation at ({x}, {y}) in DEM GeoTIFF '{p.name}'.")
                    return round(float(val), 3)

                return _sample_windowed_mem

        # When no bbox is provided, perform tiny 4x4 windowed reads per point (never reading the full 80 MB raster)
        def _sample_rio_point_window(x: float, y: float) -> float:
            with rasterio.open(p) as src_pt:
                if need_xform and t_crs is not None:
                    xq_l, yq_l = rio_transform(t_crs, src_pt.crs, [float(x)], [float(y)])
                    xq, yq = float(xq_l[0]), float(yq_l[0])
                else:
                    xq, yq = float(x), float(y)
                if not (b.left <= xq <= b.right and b.bottom <= yq <= b.top):
                    raise ValueError(f"Coordinate ({x}, {y}) outside DEM GeoTIFF '{p.name}'.")
                px = max(2.0 * rx_raw, 1e-6)
                py = max(2.0 * ry_raw, 1e-6)
                raw_w = rio_window_from_bounds(
                    max(float(b.left), xq - px),
                    max(float(b.bottom), yq - py),
                    min(float(b.right), xq + px),
                    min(float(b.top), yq + py),
                    transform=src_pt.transform,
                )
                c0 = max(0, int(math.floor(raw_w.col_off)) - 1)
                r0 = max(0, int(math.floor(raw_w.row_off)) - 1)
                c1 = min(int(src_pt.width), int(math.ceil(raw_w.col_off + raw_w.width)) + 1)
                r1 = min(int(src_pt.height), int(math.ceil(raw_w.row_off + raw_w.height)) + 1)
                w_pt = Window(c0, r0, max(1, c1 - c0), max(1, r1 - r0))
                arr_pt = src_pt.read(1, window=w_pt).astype(float)
                inv_pt = ~src_pt.window_transform(w_pt)
                col_f, row_f = inv_pt @ (xq, yq)
                val = _bilinear_sample_grid(arr_pt, col_f - 0.5, row_f - 0.5, nodata)
                if val is None:
                    raise ValueError(f"NoData elevation at ({x}, {y}) in DEM GeoTIFF '{p.name}'.")
                return round(float(val), 3)

        return _sample_rio_point_window
    except ImportError:
        from PIL import Image
        with Image.open(p) as img:
            tags = getattr(img, "tag_v2", {})
            arr = np.asarray(img, dtype=float)
            if arr.ndim == 3:
                arr = arr[:, :, 0]
            h, w = arr.shape
            nd_raw = tags.get(42113)
            nodata = float(str(nd_raw).strip("\x00 ").strip()) if nd_raw is not None else None
            if 33550 not in tags or 33922 not in tags:
                raise ValueError(f"GeoTIFF '{p.name}' lacks georeferencing tags (33550/33922).")
            sx, sy = float(tags[33550][0]), float(tags[33550][1])
            ti, tj, _, x0, y0, _ = [float(v) for v in tags[33922][:6]]
            xmin, xmax = x0 - ti * sx, x0 - ti * sx + w * sx
            ymax, ymin = y0 + tj * sy, y0 + tj * sy - h * sy

        def _sample_pil(x: float, y: float) -> float:
            if not (xmin <= x <= xmax and ymin <= y <= ymax):
                raise ValueError(f"Coordinate ({x}, {y}) outside DEM GeoTIFF '{p.name}'.")
            val = _bilinear_sample_grid(arr, (x - xmin) / sx - 0.5, (ymax - y) / sy - 0.5, nodata)
            if val is None:
                raise ValueError(f"NoData elevation at ({x}, {y}) in DEM GeoTIFF '{p.name}'.")
            return round(float(val), 3)

        return _sample_pil


def resample_network_elevations_from_geotiff(
    tif_path: Union[Path, str],
    nodes: Dict[str, Dict[str, Any]],
    links: List[Dict[str, Any]],
    target_epsg: str,
    tank_xy: Optional[Tuple[float, float]] = None,
    sources_xy: Optional[Dict[str, Tuple[float, float]]] = None,
    fallback_api_dataset: Optional[str] = "copernicus_glo30",
    apply_spike_filter: bool = False,
    spike_threshold_m: float = 5.0,
    snap_tolerance_m: float = 2.0,
    out_dir: Optional[Path] = None,
    timeout_s: int = 35,
    http_adapter: Optional[HttpAdapter] = None,
) -> Dict[str, Any]:
    """1-click local GeoTIFF elevation re-sampler for an already acquired OSM network (zero Overpass re-query)."""
    from .discretization import _write_reconciled_network_files, reconcile_nodes_and_links_atomically
    clean_nodes, clean_links, recon_audit = reconcile_nodes_and_links_atomically(
        nodes, links, snap_tolerance_m=snap_tolerance_m
    )

    xs_all = [float(nd["x"]) for nd in clean_nodes.values()]
    ys_all = [float(nd["y"]) for nd in clean_nodes.values()]
    pad = 25.0
    hull_corners: Dict[str, Tuple[float, float]] = {
        "__HULL_SW__": (min(xs_all) - pad, min(ys_all) - pad),
        "__HULL_SE__": (max(xs_all) + pad, min(ys_all) - pad),
        "__HULL_NW__": (min(xs_all) - pad, max(ys_all) + pad),
        "__HULL_NE__": (max(xs_all) + pad, max(ys_all) + pad),
    }

    query_coords: Dict[str, Tuple[float, float]] = {
        nid: (float(nd["x"]), float(nd["y"])) for nid, nd in clean_nodes.items()
    }
    query_coords.update(hull_corners)
    if tank_xy is not None:
        query_coords["__TANK_SITE__"] = (float(tank_xy[0]), float(tank_xy[1]))
    for sid, sxy in (sources_xy or {}).items():
        query_coords[f"__SRC__{sid}"] = (float(sxy[0]), float(sxy[1]))

    active_tif_for_resample = Path(tif_path)
    clip_audit: Optional[Dict[str, Any]] = None
    if out_dir is not None and active_tif_for_resample.exists():
        try:
            clip_audit = clip_geotiff_to_bbox(
                src_tif_path=active_tif_for_resample,
                bbox_utm=(min(xs_all), min(ys_all), max(xs_all), max(ys_all)),
                target_epsg=target_epsg,
                out_dir=Path(out_dir),
                buffer_m=DEM_CLIP_BUFFER_M,
            )
            active_tif_for_resample = Path(clip_audit["clipped_tif_path"])
        except Exception:
            clip_audit = None

    geo_res = sample_geotiff_with_crs_and_fallback(
        tif_path=active_tif_for_resample,
        node_coords_utm=query_coords,
        target_epsg=target_epsg,
        fallback_api_dataset=fallback_api_dataset,
        hull_node_ids=set(hull_corners.keys()),
        timeout_s=timeout_s,
        http_adapter=http_adapter,
    )
    sampled_z = dict(geo_res["elevations"])
    dem_prov = dict(geo_res["provenance"])
    if clip_audit is not None:
        dem_prov["file"] = clip_audit["source_file_name"]
        dem_prov["clipped_dem_cache_path"] = clip_audit["clipped_tif_path"]
        dem_prov["clipped_dem_size_kb"] = clip_audit["clipped_size_kb"]
        dem_prov["clip_buffer_m"] = clip_audit["buffer_m"]
        dem_prov["clip_cache_hit"] = bool(clip_audit["cache_hit"])

    for nid, nd in clean_nodes.items():
        nd["elev"] = round(float(sampled_z[nid]), 3)

    spike_filter_audit: Optional[Dict[str, Any]] = None
    if apply_spike_filter:
        clean_nodes, spike_filter_audit = apply_along_reach_median_spike_filter(
            clean_nodes, clean_links, spike_threshold_m=spike_threshold_m
        )
        dem_prov["spike_filter"] = spike_filter_audit

    final_elevs = {nid: round(float(nd["elev"]), 3) for nid, nd in clean_nodes.items()}
    highest_nid = max(clean_nodes, key=lambda n: float(clean_nodes[n]["elev"]))
    highest_node = {
        "id": highest_nid,
        "x": round(float(clean_nodes[highest_nid]["x"]), 3),
        "y": round(float(clean_nodes[highest_nid]["y"]), 3),
        "elev_m": round(float(clean_nodes[highest_nid]["elev"]), 3),
    }

    tank_elev_m = round(float(sampled_z["__TANK_SITE__"]), 3) if "__TANK_SITE__" in sampled_z else None
    source_elevs = {
        sid: round(float(sampled_z[f"__SRC__{sid}"]), 3)
        for sid in (sources_xy or {})
        if f"__SRC__{sid}" in sampled_z
    }

    out_fc: Dict[str, Any] = {"type": "FeatureCollection", "features": []}
    geojson_path_str: Optional[str] = None
    dem_csv_path_str: Optional[str] = None
    nodes_csv_path_str: Optional[str] = None
    if out_dir is not None:
        out_fc, geojson_path_str, dem_csv_path_str, nodes_csv_path_str = _write_reconciled_network_files(
            clean_nodes,
            clean_links,
            sampled_z,
            hull_corners,
            Path(out_dir),
            dem_filename="dem_local_geotiff_override.csv",
        )
    else:
        for lk in clean_links:
            u_nid, v_nid = lk["from_node"], lk["to_node"]
            pts = lk.get("coords") or [(clean_nodes[u_nid]["x"], clean_nodes[u_nid]["y"]), (clean_nodes[v_nid]["x"], clean_nodes[v_nid]["y"])]
            props_out = dict(lk.get("properties") or {})
            props_out.update({"link_id": lk["id"], "from_node": u_nid, "to_node": v_nid, "length_m": round(float(lk["length_m"]), 3)})
            out_fc["features"].append({
                "type": "Feature",
                "properties": props_out,
                "geometry": {"type": "LineString", "coordinates": [[round(float(pt[0]), 3), round(float(pt[1]), 3)] for pt in pts]},
            })

    return {
        "epsg": target_epsg,
        "nodes": clean_nodes,
        "links": clean_links,
        "geojson": out_fc,
        "geojson_path": geojson_path_str,
        "dem_csv_path": dem_csv_path_str,
        "nodes_csv_path": nodes_csv_path_str,
        "elevations": final_elevs,
        "elevation_min_m": round(min(final_elevs.values()), 3),
        "elevation_max_m": round(max(final_elevs.values()), 3),
        "highest_node": highest_node,
        "tank_elev_m": tank_elev_m,
        "source_elevs": source_elevs,
        "dem_vertical_uncertainty_m": float(geo_res["dem_vertical_uncertainty_m"]),
        "spike_filter_audit": spike_filter_audit,
        "reconciliation_audit": recon_audit,
        "provenance": {"dem": dem_prov},
    }


def sample_dem_elevations(
    dem_source: Any,
    node_coords: Dict[str, Tuple[float, float]],
    epsg_code: int,
    config_base_dir: Optional[Path] = None,
    max_interp_distance_m: Optional[float] = None,
    input_coords_are_wgs84: Optional[bool] = None,
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Sample/interpolate ground elevations z for every node from GeoTIFF, DEM CSV, or inline DEM data."""
    from .gis_io import _resolve_gis_path
    if dem_source is None:
        raise ValueError("DEM elevation source (dem_file, dem_points, or dem_node_elevations) is required.")

    if isinstance(dem_source, dict):
        elevs: Dict[str, float] = {}
        missing = []
        for nid in node_coords:
            v = dem_source.get(nid)
            if not _is_finite_number(v):
                missing.append(nid)
            else:
                elevs[nid] = round(float(v), 3)
        if missing:
            raise ValueError(f"DEM ELEVATION COVERAGE FAILURE: Missing elevation for node(s): {missing}")
        return elevs, {"dem_method": "inline_node_elevations", "node_count": len(elevs)}

    if isinstance(dem_source, list):
        pts_xyz: List[Tuple[float, float, float]] = []
        for idx, pt in enumerate(dem_source):
            if isinstance(pt, dict):
                x, y, z = pt.get("x"), pt.get("y"), pt.get("z", pt.get("elevation_m", pt.get("elev")))
            else:
                x, y, z = pt[0], pt[1], pt[2]
            if not (_is_finite_number(x) and _is_finite_number(y) and _is_finite_number(z)):
                raise ValueError(f"Invalid DEM point at index {idx}: {pt!r}")
            pts_xyz.append((float(x), float(y), float(z)))
        return _interpolate_dem_points(pts_xyz, node_coords, max_interp_distance_m, "inline_dem_points")

    path = _resolve_gis_path(dem_source, config_base_dir)
    assert path is not None
    suf = path.suffix.lower()

    if suf in {".tif", ".tiff"}:
        return _sample_geotiff_elevations(path, node_coords)

    if suf == ".csv":
        with open(path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            fmap = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
            id_c = fmap.get("node_id") or fmap.get("id")
            x_c = fmap.get("x") or fmap.get("easting") or fmap.get("lon") or fmap.get("longitude")
            y_c = fmap.get("y") or fmap.get("northing") or fmap.get("lat") or fmap.get("latitude")
            z_c = fmap.get("elevation_m") or fmap.get("elev") or fmap.get("z") or fmap.get("elevation")
            if not z_c:
                raise ValueError(f"DEM CSV '{path.name}' must contain an elevation column (elevation_m, elev, or z).")

            rows = list(reader)
            if x_c and y_c:
                explicit_wgs84 = input_coords_are_wgs84
                if explicit_wgs84 is None and x_c.strip().lower() in {"lon", "longitude"}:
                    explicit_wgs84 = True
                raw_xy = []
                raw_z = []
                for idx, row in enumerate(rows):
                    xv, yv, zv = row.get(x_c), row.get(y_c), row.get(z_c)
                    if not (_is_finite_number(xv) and _is_finite_number(yv) and _is_finite_number(zv)):
                        raise ValueError(f"DEM CSV '{path.name}' row {idx + 2} has non-finite x/y/z values.")
                    raw_xy.append((float(xv), float(yv)))
                    raw_z.append(float(zv))
                treat_wgs84 = explicit_wgs84 if explicit_wgs84 is not None else _looks_like_wgs84_coords(raw_xy)
                pts_xyz = [
                    (*_maybe_project_xy(x, y, epsg_code, treat_wgs84), z_val)
                    for (x, y), z_val in zip(raw_xy, raw_z)
                ]
                return _interpolate_dem_points(pts_xyz, node_coords, max_interp_distance_m, str(path))

            if id_c:
                by_id: Dict[str, float] = {}
                for idx, row in enumerate(rows):
                    nid = str(row.get(id_c, "")).strip()
                    zv = row.get(z_c)
                    if nid and _is_finite_number(zv):
                        by_id[nid] = round(float(zv), 3)
                missing = [nid for nid in node_coords if nid not in by_id]
                if missing:
                    raise ValueError(
                        f"DEM ELEVATION COVERAGE FAILURE: DEM CSV '{path.name}' is missing elevations for node(s): {missing}"
                    )
                return {nid: by_id[nid] for nid in node_coords}, {
                    "dem_method": "dem_node_id_csv",
                    "dem_file": str(path),
                    "node_count": len(node_coords),
                }

            raise ValueError(
                f"DEM CSV '{path.name}' must provide either (x, y, z/elevation_m) points or (node_id, elevation_m) columns."
            )

    raise ValueError(f"Unsupported DEM file format '{suf}'. Use GeoTIFF (.tif/.tiff) or CSV (.csv).")


def extract_dem_points_and_bbox(
    model: Optional[Mapping[str, Any]] = None,
    dem_path_str: Optional[Union[Path, str]] = None,
    auto_acq_result: Optional[Mapping[str, Any]] = None,
    *,
    crs_epsg: str = "",
    preview_loader: Optional[
        Callable[
            [str, str, Optional[Tuple[float, float, float, float]], str],
            Tuple[List[Dict[str, Any]], Optional[Tuple[float, float, float, float]]],
        ]
    ] = None,
) -> Tuple[List[Dict[str, Any]], Optional[Tuple[float, float, float, float]]]:
    """Extract DEM preview points and overall projected UTM bounding box headlessly."""
    dem_cand_pts: List[Dict[str, Any]] = []
    xs: List[float] = []
    ys: List[float] = []

    if isinstance(model, Mapping) and isinstance(model.get("coordinates"), Mapping):
        for xy in model["coordinates"].values():
            if xy is not None and len(xy) >= 2 and _is_finite_number(xy[0]) and _is_finite_number(xy[1]):
                xs.append(float(xy[0]))
                ys.append(float(xy[1]))

    if isinstance(auto_acq_result, Mapping):
        for pt in auto_acq_result.get("nodes_preview") or []:
            if isinstance(pt, Mapping) and _is_finite_number(pt.get("x")) and _is_finite_number(pt.get("y")):
                xs.append(float(pt["x"]))
                ys.append(float(pt["y"]))

    study_bbox_key: Optional[Tuple[float, float, float, float]] = (
        (round(min(xs), -1), round(min(ys), -1), round(max(xs), -1), round(max(ys), -1))
        if (xs and ys)
        else None
    )

    if dem_path_str and Path(dem_path_str).exists():
        dp = Path(dem_path_str)
        try:
            suf = dp.suffix.lower()
            cached_pts: List[Dict[str, Any]] = []
            cached_bb: Optional[Tuple[float, float, float, float]] = None
            if preview_loader is not None:
                fhash = compute_fast_file_hash(dp)
                cached_pts, cached_bb = preview_loader(
                    str(dp.resolve()),
                    fhash,
                    study_bbox_key,
                    crs_epsg.strip(),
                )
            elif suf == ".csv":
                with open(dp, "r", encoding="utf-8-sig") as f:
                    reader = csv.DictReader(f)
                    col_l = {(c or "").strip().lower(): c for c in (reader.fieldnames or [])}
                    idc = col_l.get("id") or col_l.get("node_id")
                    xc = col_l.get("x") or col_l.get("easting")
                    yc = col_l.get("y") or col_l.get("northing")
                    zc = col_l.get("z") or col_l.get("elev") or col_l.get("elevation_m")
                    if xc and yc and zc:
                        xs_c: List[float] = []
                        ys_c: List[float] = []
                        for idx_r, r_d in enumerate(reader):
                            if idx_r >= 400:
                                break
                            xr, yr, zr = r_d.get(xc), r_d.get(yc), r_d.get(zc)
                            if _is_finite_number(xr) and _is_finite_number(yr) and _is_finite_number(zr):
                                xv, yv, zv = float(xr), float(yr), float(zr)
                                raw_id = r_d.get(idc) if idc else None
                                pt_id = str(raw_id).strip() if (raw_id is not None and str(raw_id).strip()) else f"DEM_{idx_r + 1}"
                                cached_pts.append({"id": pt_id, "x": xv, "y": yv, "elev_m": zv})
                                xs_c.append(xv)
                                ys_c.append(yv)
                        if xs_c and ys_c:
                            cached_bb = (min(xs_c), min(ys_c), max(xs_c), max(ys_c))
            elif suf in {".tif", ".tiff"}:
                cached_pts, cached_bb = sample_dem_preview_points_windowed(
                    tif_path=dp,
                    bbox_utm=study_bbox_key,
                    target_epsg=crs_epsg.strip(),
                    max_grid_dim=14,
                    buffer_m=250.0,
                )

            if cached_pts:
                dem_cand_pts.extend(cached_pts)
                if suf == ".csv":
                    for pt_c in cached_pts:
                        xs.append(float(pt_c["x"]))
                        ys.append(float(pt_c["y"]))
            if cached_bb is not None and not (xs and ys):
                xs.extend([cached_bb[0], cached_bb[2]])
                ys.extend([cached_bb[1], cached_bb[3]])
        except Exception:
            pass

    bbox = (min(xs), min(ys), max(xs), max(ys)) if (xs and ys) else None
    return dem_cand_pts, bbox


_extract_dem_points_and_bbox = extract_dem_points_and_bbox
