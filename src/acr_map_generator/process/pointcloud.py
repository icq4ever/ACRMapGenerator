"""Road evidence from the LiDAR point cloud: ground-return intensity along the whole route.

Asphalt reflects the laser much less than grass or a ploughed field, so in open country the road shows as a band of
distinct intensity where the terrain alone (a flat field next to a flat road) is ambiguous (issue #17). Under trees
few pulses reach the ground (about 0.2 ground points per m2 against 26 in the open): those stretches are read too, for
reference in the app only. The centre line search uses the intensity where the road is open (canopy step). The kept
side roads at junctions (junctions step) are read too, to measure them.

Output: 0.5 m tiles of the mean intensity of ground, last-return points within BAND m of the route (NaN where
there is none), <stage>/build/pointcloud/int_<ix>_<iy>.tif + index.json, in the corridor's tile grid. The raw
responses are cached in the project's <project>/_cache/lidar/ (core.stage.pointcloud_cache), shared by its stages, so a
rebuild, or a stage beside it, downloads nothing. What a tile held around an
earlier line is kept in old_int_<ix>_<iy>.tif (index "kept", for the map only: the build reads "tiles").
The points of the bridge decks near the route go beside them (bridge_decks.py), for the road's height on a bridge.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from scipy.spatial import cKDTree

from ..core import manifest, registry
from ..core.curve import left_normals, resample
from ..core.files import beside, read_line
from ..core.laz import GROUND_CLASSES
from ..core.stage import Stage, pointcloud_cache
from .bridge_decks import DECK_CLASS, keep_decks
from .canopy import covered_along
from .corridor import kept_tiles, route_tiles
from .junctions import side_road_points

RES = 0.5  # m: the grid where the point cloud is dense (DENSE points/m² or more, as IGN LiDAR HD)
SPARSE_RES = 1.0  # m: the grid where it is sparser, so a cell holds about as many ground points
DENSE = 8.0  # points/m²
TILE = 256.0  # m
BAND = 20.0  # m either side of the route guide
STEP = 2.0  # m between route samples


def _route_samples(stage: Stage) -> tuple[np.ndarray, np.ndarray]:
    """The OSM route guide every STEP m and its left normals."""
    guide = manifest.layer_path(stage.area, "reach")
    if guide is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    line = read_line(guide)[:, :2]
    pts = resample(line, STEP)[1]
    return pts, left_normals(pts)


def _keep_old(f: Path, old: Path) -> None:
    """Before tile f is written for the line now: what it holds goes into `old` (over what that held before)."""
    if not f.exists():
        return
    with rasterio.open(f) as r:
        v, profile = r.read(1), r.profile
    if old.exists():
        with rasterio.open(old) as r:
            v = np.where(np.isnan(v), r.read(1), v)
    with rasterio.open(old, "w", **profile) as dst:
        dst.write(v, 1)


def cell_size(density: float) -> float:
    """The grid's cell for a point cloud of `density` points/m² (the provider's; 0: unknown, taken as dense): the
    surface and centre line steps judge by the share of cells with ground points, tuned at RES on dense data."""
    return SPARSE_RES if 0 < density < DENSE else RES


def _copy_newer(src: Path, folder: Path) -> None:
    """src into folder, unless the copy there is as new."""
    dst = folder / src.name
    if src.exists() and (not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime):
        shutil.copy2(src, dst)


SCENERY_SLACK = 20.0  # m: the road's half width and how far the built centre line may lie from the reach (route.py)
# What the scenery step (process/scenery.py) reads around its band; here, so the files it needs are fetched with the rest
# without this step's code taking in the scenery's (the scenery's code= has this module).
PAD = 10.0  # m of the neighbouring tiles around a tile while it is read (crowns and buildings across its edge)
MARGIN = 5.0  # m beyond max_distance_m that is read too, so the objects at the limit are whole


SAME_LEVEL = 1.5  # files whose road is brighter than another's by less than this are on one scale
LEVEL_M = 2.0  # m from a line: the ground taken as road for that
LEVEL_POINTS = 100  # the fewest of those points; with fewer, the ground beside the road is compared
SAME_GROUND = 3.0  # as SAME_LEVEL, for that ground: it differs more along a road than the road does


def level_files(ints: list[np.ndarray], dists: list[np.ndarray]) -> list[np.ndarray]:
    """The files' intensities on one scale, where a provider's differ from file to file (SourceInfo.file_scales): the
    road is one surface across a file's edge, so a file whose road is more than SAME_LEVEL times brighter or darker than
    that of the file with the most points is multiplied to match it. A file the road only passes beside has no road to
    compare: its ground is compared with the other's as far from the line, so that grass is never taken for a road on
    another scale. dists: the points' distance to the nearest line."""
    if len(ints) < 2:
        return ints

    most = int(np.argmax([len(v) for v in ints]))
    v0, d0 = ints[most], dists[most]
    out = []
    for i, (v, d) in enumerate(zip(ints, dists)):
        if i == most or not len(v):
            out.append(v)
            continue
        on, on0, same = d <= LEVEL_M, d0 <= LEVEL_M, SAME_LEVEL
        if min(on.sum(), on0.sum()) < LEVEL_POINTS:
            lo, hi = np.percentile(d, (5, 95))
            on, on0, same = (d >= lo) & (d <= hi), (d0 >= lo) & (d0 <= hi), SAME_GROUND
            if on0.sum() < LEVEL_POINTS:
                on0 = np.ones(len(d0), bool)
        level, base = float(np.median(v[on])), float(np.median(v0[on0]))
        differs = base > 0 and level > 0 and not 1 / same <= level / base <= same
        out.append((v * (base / level)).astype(np.float32) if differs else v)
    return out


def scenery_band(cfg) -> float:
    """m either side of the line that the scenery step reads the points in ([scenery] cfg)."""
    far = cfg.far_trees_m if cfg.trees else 0.0  # as process/scenery reads the far trees
    return SCENERY_SLACK + max(cfg.max_distance_m, far) + MARGIN + PAD


def fetch_for_scenery(stage: Stage, provider, line: np.ndarray, cache: Path) -> int:
    """The files the scenery step will read (out to [scenery] max_distance_m, and to far_trees_m where the trees go on
    past it: wider than BAND), downloaded now with the rest of the data, so a build downloads nothing: for a provider
    that downloads whole files (its `download`), with [scenery] on. The number downloaded (a file the build needs and
    this misses is still downloaded by the build)."""
    cfg = stage.config.scenery
    get = getattr(provider, "download", None)
    if get is None or not cfg.enabled or len(line) < 2:
        return 0
    band = scenery_band(cfg)
    lo, hi = line.min(axis=0) - band, line.max(axis=0) + band
    return sum(bool(get(t["url"], line, band, cache)) for t in provider.tiles((lo[0], lo[1], hi[0], hi[1]), cache))


def fetch_pointcloud(stage: Stage) -> Path:
    area = stage.area
    provider = registry.select("pointcloud", area)
    res = cell_size(provider.info.density)
    pts, nrm = _route_samples(stage)
    open_ = ~covered_along(area, pts, nrm)
    # the whole route (under trees for reference: few ground points; in the open as road evidence) and the side roads
    side = side_road_points(stage, STEP)
    near = np.vstack([pts, side]) if len(side) else pts
    out_dir = area.kind_dir("pointcloud")
    cache = pointcloud_cache(area)
    print(
        f"  point cloud: {len(pts) * STEP / 1000:.2f} km of road, {open_.sum() * STEP / 1000:.2f} km of it open,"
        f" and {len(side) * STEP / 1000:.2f} km of side roads"
    )
    cost = {"tiles": 0, "chunks": 0, "cached": 0, "requests": 0, "bytes": 0}
    xs, ys, ints, dists, sheets, decks = [], [], [], [], [], []
    if len(near):
        near_tree = cKDTree(near)
        lo, hi = near.min(axis=0) - BAND, near.max(axis=0) + BAND
        tiles = provider.tiles((lo[0], lo[1], hi[0], hi[1]), cache)
        for k, t in enumerate(tiles, 1):
            p, c = provider.read_near(t["url"], near, BAND, cache)
            for key in ("chunks", "cached", "requests", "bytes"):
                cost[key] += c.get(key, 0)
            cost["tiles"] += 1
            if c.get("sheet"):  # a provider that downloads whole files: the whole file's intensity, for the map
                _copy_newer(
                    beside(cache, c["sheet"]["file"]), out_dir
                )  # beside the index (the map reads it from there)
                sheets.append(c["sheet"])
            deck = p.classification == DECK_CLASS
            if deck.any():
                xyz = np.column_stack([p.x[deck], p.y[deck], p.z[deck]])
                d, _ = near_tree.query(xyz[:, :2], distance_upper_bound=BAND)
                decks.append(xyz[np.isfinite(d)])
            g = np.isin(p.classification, GROUND_CLASSES) & p.last_return
            if g.any():
                d, _ = near_tree.query(np.column_stack([p.x[g], p.y[g]]), distance_upper_bound=BAND)
                k_ = np.isfinite(d)
                xs.append(p.x[g][k_])
                ys.append(p.y[g][k_])
                ints.append(p.intensity[g][k_].astype(np.float32))
                dists.append(d[k_])
            print(
                f"  tile {t['name']} ({k}/{len(tiles)}): {c['requests']} requests, {c['bytes'] / 1e6:.1f} MB"
                f" ({c.get('cached', 0)}/{c['chunks']} chunks read before)"
            )
    if provider.info.file_scales:
        ints = level_files(ints, dists)
    fetched = fetch_for_scenery(stage, provider, pts, cache)
    if fetched:
        print(
            f"  {fetched} more point cloud file(s) downloaded for the scenery ([scenery] max_distance_m, far_trees_m)"
        )
    x = np.concatenate(xs) if xs else np.empty(0)
    y = np.concatenate(ys) if ys else np.empty(0)
    v = np.concatenate(ints) if ints else np.empty(0, np.float32)

    # mean intensity on the corridor's tile grid
    keys = route_tiles(near, BAND, TILE) if len(near) > 1 else []
    n_px = int(round(TILE / res))
    files = []
    for ix, iy in keys:
        x0, y1 = ix * TILE, (iy + 1) * TILE
        col = np.floor((x - x0) / res).astype(np.int64)
        row = np.floor((y1 - y) / res).astype(np.int64)
        k = (col >= 0) & (col < n_px) & (row >= 0) & (row < n_px)
        if not k.any():
            continue
        idx = row[k] * n_px + col[k]
        total = np.bincount(idx, v[k], minlength=n_px * n_px)
        count = np.bincount(idx, minlength=n_px * n_px)
        img = np.where(count > 0, total / np.maximum(count, 1), np.nan).astype(np.float32).reshape(n_px, n_px)
        f = out_dir / f"int_{ix}_{iy}.tif"
        _keep_old(f, out_dir / f"old_int_{ix}_{iy}.tif")
        with rasterio.open(
            f,
            "w",
            driver="GTiff",
            width=n_px,
            height=n_px,
            count=1,
            dtype="float32",
            crs=area.crs,
            transform=from_origin(x0, y1, res, res),
            nodata=np.nan,
            compress="deflate",
        ) as dst:
            dst.write(img, 1)
        files.append({"file": f.name, "ix": ix, "iy": iy})
    index = out_dir / "index.json"
    deck_points = keep_decks(out_dir, np.vstack(decks) if decks else np.empty((0, 3)))
    stats = {
        "res": res,
        "tile_m": TILE,
        "band_m": BAND,
        "route_km": round(float(len(pts) * STEP / 1000), 3),
        "open_km": round(float(open_.sum() * STEP / 1000), 3),
        "side_km": round(float(len(side) * STEP / 1000), 3),
        "ground_points": int(len(v)),
        "deck_points": deck_points,
        "intensity_p5_p95": [round(float(q), 1) for q in np.percentile(v, [5, 95])] if len(v) else None,
        **cost,
    }
    kept = kept_tiles(out_dir, "old_int_", []) + kept_tiles(out_dir, "int_", files)
    index.write_text(json.dumps({**stats, "tiles": files, "kept": kept, "sheets": sheets}, indent=1), encoding="utf-8")
    manifest.record(area, provider, index, extra=stats)
    print(f"  {len(v):,} ground points, {cost['requests']} requests, {cost['bytes'] / 1e6:.1f} MB")
    return index
