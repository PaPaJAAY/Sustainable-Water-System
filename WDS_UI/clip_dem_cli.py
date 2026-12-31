"""
WDS_UI/clip_dem_cli.py
======================
Fast windowed GeoTIFF pre-clipper CLI for WDS Studio.
Reads ONLY the study-area bounding box (+ buffer_m, default 1,000 m) via
`rasterio.windows.from_bounds` + `rasterio.warp.transform_bounds`, writing a
lightweight compressed `dem_clipped_cache.tif` (~200 KB) without loading a full
regional raster (~80+ MB) into memory.

Usage (from project root, using isolated WDS_UI\\.venv):
  WDS_UI\\.venv\\Scripts\\python.exe -B WDS_UI\\clip_dem_cli.py \\
      --dem C:\\data\\Sicily_DEM_2m.tif \\
      --geojson WDS_UI\\workspace_runs\\...\\osm_acquired_streets.geojson \\
      --epsg EPSG:32633 \\
      --out-dir WDS_UI\\workspace_runs\\... \\
      --buffer-m 1000
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Tuple

sys.dont_write_bytecode = True

UI_DIR = Path(__file__).resolve().parent
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))

import data_acquisition


def _bbox_from_geojson(geojson_path: Path) -> Tuple[float, float, float, float]:
    fc = json.loads(geojson_path.read_text(encoding="utf-8"))
    xs: List[float] = []
    ys: List[float] = []

    def _collect(coords: object) -> None:
        if isinstance(coords, (list, tuple)) and len(coords) >= 2 and isinstance(coords[0], (int, float)):
            xs.append(float(coords[0]))
            ys.append(float(coords[1]))
        elif isinstance(coords, (list, tuple)):
            for item in coords:
                _collect(item)

    for ft in fc.get("features") or []:
        geom = ft.get("geometry") or {}
        _collect(geom.get("coordinates"))

    if not xs or not ys:
        raise ValueError(f"GeoJSON '{geojson_path}' contained no valid coordinates.")
    return (min(xs), min(ys), max(xs), max(ys))


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Window-clip a large regional GeoTIFF DEM to a study area (+1,000 m buffer) in < 1 second."
    )
    parser.add_argument("--dem", required=True, help="Path to source GeoTIFF (.tif/.tiff).")
    parser.add_argument(
        "--bbox",
        default="",
        help="Study area UTM bounding box: min_x,min_y,max_x,max_y (projected meters).",
    )
    parser.add_argument(
        "--geojson",
        default="",
        help="Optional projected UTM street/network GeoJSON to infer --bbox automatically.",
    )
    parser.add_argument("--epsg", required=True, help="Target projected UTM EPSG (e.g. EPSG:32633).")
    parser.add_argument("--out-dir", required=True, help="Output run directory for dem_clipped_cache.tif.")
    parser.add_argument("--buffer-m", type=float, default=data_acquisition.DEM_CLIP_BUFFER_M, help="Buffer in meters (default 1000).")
    parser.add_argument("--out-name", default=data_acquisition.DEM_CLIPPED_CACHE_FILENAME, help="Output cache filename.")
    args = parser.parse_args(argv)

    if args.bbox.strip():
        parts = [float(x.strip()) for x in args.bbox.split(",")]
        if len(parts) != 4:
            raise ValueError("--bbox must have exactly 4 comma-separated floats: min_x,min_y,max_x,max_y")
        bbox_utm = (parts[0], parts[1], parts[2], parts[3])
    elif args.geojson.strip():
        bbox_utm = _bbox_from_geojson(Path(args.geojson))
    else:
        raise ValueError("Specify either --bbox min_x,min_y,max_x,max_y or --geojson <path>.")

    t0 = time.perf_counter()
    res = data_acquisition.clip_geotiff_to_bbox(
        src_tif_path=Path(args.dem),
        bbox_utm=bbox_utm,
        target_epsg=args.epsg,
        out_dir=Path(args.out_dir),
        buffer_m=float(args.buffer_m),
        cache_filename=str(args.out_name),
    )
    res["elapsed_s"] = round(time.perf_counter() - t0, 4)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
