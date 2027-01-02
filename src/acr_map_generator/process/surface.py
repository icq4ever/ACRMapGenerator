"""Road surface as an area: the cells of the 0.5 m point-cloud grid that are road, grown from the OSM lines.

The OSM lines (the route guide and the kept side roads) say where the roads are; the point cloud's ground intensity
says how far the surface goes. Per tile (with a margin from its neighbours):

1. Seeds: cells within SEED_M of a line that have ground points. Their intensity, averaged locally (a Gaussian of
   REF_SIGMA m, so tarmac and gravel stretches each get their own), is the road's intensity there.
2. Candidates: cells whose intensity is within K_SPREAD robust spreads of that local road intensity, no further from
   a line than MAX_MAIN_M (the route) or MAX_SIDE_M (a side road), on ground level with the road (level_with_road):
   bare soil, rock and a dry ditch are often as bright as worn tarmac, and a bank beside the road is none.
3. Road: the candidates connected to the seeds, closed (gaps of CLOSE_M), holes filled, thin spurs opened away.
4. Where the intensity cannot tell, the band FALLBACK_M either side of the line is road, no more: where there are few
   ground points (under trees), and where the ground further off than any road reaches is as bright as the road too
   (nothing_tells: a gravel road between fields).
5. The route's own road goes as far as its edges, measured or drawn by hand (centreline.stage_edges, as the exports
   take them), whatever the intensity says (RouteRoad): beyond them there is road only by a side road, its own and
   the junction's corners. The intensity alone took bare soil and the ground under trees beside the road for it (#779).

So a lay-by is road only where the edge is drawn around it.

Each road cell takes the surface of the nearest line: the route's at that point (route.surface and its changes),
a side road's own (its name's last word / OSM's).

Output: <stage>/build/surface/mask_<ix>_<iy>.tif (uint8: 0 = not road, k = surfaces[k - 1] in index.json; the point
cloud's tile grid) + index.json.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy import ndimage
from scipy.spatial import cKDTree

from ..core import manifest
from ..core.curve import arc_length, left_normals, resample
from ..core.files import beside, read_feature, read_line
from ..core.raster import load_terrain
from ..core.stage import Stage

SEED_M = 1.0  # m either side of a line: surely road
REF_SIGMA = 8.0  # m: the local road intensity is a Gaussian average of the seeds this wide
K_SPREAD = 2.5  # robust spreads (MAD * 1.48) from the road intensity still count as road
MIN_SPREAD = 0.06  # of the road intensity: the spread is never taken smaller than this
MAX_MAIN_M = 7.0  # m from the route guide at most
MAX_SIDE_M = 5.0  # m from a side road at most
CLOSE_M = 1.0  # m: gaps this wide are closed
OPEN_M = 0.5  # m: spurs thinner than this go
FALLBACK_M = 2.5  # m either side of the line where the intensity cannot tell (few ground points, or all alike)
FEW_POINTS = 0.3  # share of cells with ground points (locally) under which the fallback band is used
BESIDE_M = (8.0, 16.0)  # m from every line: ground that is surely not the road, to compare the road's intensity with
BESIDE_SIGMA = 15.0  # m: ... its share that looks like road, a Gaussian average this wide
SAME_SHARE = 0.75  # ... from this on the intensity says nothing about where the road ends
LEVEL_SLOPE = 20.0  # degrees: steeper ground beside the road is a bank, not road
LEVEL_DZ = 0.25  # m above or below the road at the nearest line point: road no further off than this ...
LEVEL_FALL = 0.08  # ... and this much per metre from the line (a banked road's crossfall, a shoulder's)
MARGIN = 32  # cells taken from the neighbouring tiles (16 m: more than the furthest growth)


def _lines(stage: Stage) -> tuple[list[np.ndarray], list[np.ndarray], list[tuple[np.ndarray, str]]]:
    """The route, the side roads, and every line with its surface (the route cut into its surface runs)."""
    area = stage.area
    guide = manifest.layer_path(area, "route")
    if guide is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    main = read_line(guide)[:, :2]
    s = arc_length(main)
    surf = stage.surface_at(s, main, s)
    labelled: list[tuple[np.ndarray, str]] = []
    a = 0
    for i in range(1, len(main) + 1):
        if i == len(main) or surf[i] != surf[a]:
            labelled.append((main[a : min(i + 1, len(main))], str(surf[a])))
            a = i
    side = []
    path = manifest.layer_path(area, "junctions")
    if path is not None and path.exists():
        for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
            c = np.array(f["geometry"]["coordinates"], dtype=float)[:, :2]
            if not f["properties"].get("enabled", True) or len(c) < 2:
                continue
            side.append(c)
            labelled.append((c, f["properties"].get("acr_surface") or stage.config.route.surface))
    return [main], side, labelled


def _labels(labelled: list, names: list[str], x0: float, y1: float, shape, res: float) -> np.ndarray:
    """Per cell: 1 + the index in names of the nearest line's surface."""
    shapes = [
        ({"type": "LineString", "coordinates": ln.tolist()}, names.index(name) + 1)
        for ln, name in labelled
        if len(ln) > 1
    ]
    lab = rasterize(shapes, out_shape=shape, transform=from_origin(x0, y1, res, res), fill=0, all_touched=True)
    if not lab.any():
        return lab.astype(np.uint8)
    _, (ri, ci) = ndimage.distance_transform_edt(lab == 0, return_indices=True)
    return lab[ri, ci].astype(np.uint8)


def _canvas(index: dict, folder: Path, ix: int, iy: int, n: int, m: int) -> np.ndarray:
    """The tile's intensity with m cells of its neighbours around it (NaN where none)."""
    out = np.full((n + 2 * m, n + 2 * m), np.nan, np.float32)
    files = {(t["ix"], t["iy"]): t["file"] for t in index["tiles"]}
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            f = files.get((ix + dx, iy + dy))
            if f is None:
                continue
            with rasterio.open(folder / f) as r:
                a = r.read(1)
            # rows go down (north-up): the tile north of this one (dy = +1) is above it
            r0, c0 = m + (-dy) * n, m + dx * n
            rs, cs = slice(max(r0, 0), min(r0 + n, n + 2 * m)), slice(max(c0, 0), min(c0 + n, n + 2 * m))
            out[rs, cs] = a[rs.start - r0 : rs.stop - r0, cs.start - c0 : cs.stop - c0]
    return out


def level_with_road(z: np.ndarray, on_line: np.ndarray, d_line: np.ndarray, res: float) -> np.ndarray:
    """Cells (bool) whose ground (z, m; NaN: not known, taken as level) may be road: no steeper than LEVEL_SLOPE and
    about as high as the road at the nearest line cell (on_line: route and side roads, d_line m away; LEVEL_DZ,
    LEVEL_FALL). Within FALLBACK_M of a line always: the road itself, also on a bridge, where the terrain model has the
    ground below."""
    level = np.ones(z.shape, bool)
    cells = np.nonzero((d_line > FALLBACK_M) & np.isfinite(z) & np.isfinite(d_line))  # the few that may not be
    if not len(cells[0]):
        return level
    line = np.nonzero(on_line)
    _, k = cKDTree(np.column_stack(line)).query(np.column_stack(cells))
    dy, dx = (g[cells] for g in np.gradient(z, res))
    steep = np.hypot(dx, dy) > np.tan(np.radians(LEVEL_SLOPE))
    off = np.abs(z[cells] - z[line][k]) > LEVEL_DZ + LEVEL_FALL * d_line[cells]
    level[cells] = ~(steep | off)
    return level


class RouteRoad:
    """The route's road by its edges. xy: the centre line (projected), left / right: m from it to each edge, per
    vertex."""

    STEP = 0.5  # m between the line's points, as in the terrain mesh

    def __init__(self, xy: np.ndarray, left: np.ndarray, right: np.ndarray):
        s = arc_length(xy)
        t, self.xy = resample(xy, self.STEP, s)
        self.normal = left_normals(self.xy)
        self.tree = cKDTree(self.xy)
        self.left, self.right = np.interp(t, s, left), np.interp(t, s, right)
        self.reach = max(float(np.max(left)), float(np.max(right)), MAX_MAIN_M + CLOSE_M) + 1.0  # m: all it says

    def cells(self, x0: float, y1: float, near: np.ndarray, res: float) -> tuple[np.ndarray, np.ndarray]:
        """Of a grid's cells (its north-west corner x0, y1) where near: (on the road, beyond its edges), bool. Past the
        line's ends, where the road goes on, none is on it, and those out of line with it are beyond."""
        on, beyond = np.zeros(near.shape, bool), np.zeros(near.shape, bool)
        r, c = np.nonzero(near)
        if not len(r):
            return on, beyond
        p = np.column_stack([x0 + (c + 0.5) * res, y1 - (r + 0.5) * res])
        d, k = self.tree.query(p)
        off, normal = p - self.xy[k], self.normal[k]
        side = (off * normal).sum(axis=1)  # m to the left
        ahead = off[:, 0] * normal[:, 1] - off[:, 1] * normal[:, 0]
        past = ((k == 0) & (ahead < 0)) | ((k == len(self.xy) - 1) & (ahead > 0))
        half = np.where(side >= 0, self.left[k], self.right[k])
        on[r, c] = ~past & (d <= half)
        beyond[r, c] = np.where(past, np.abs(side), d) > half
        return on, beyond


def by_edges(road: RouteRoad, x0: float, y1: float, d_main: np.ndarray, on_side: np.ndarray, res: float):
    """The cells (bool) of a grid that are road by the route's edges, and those that are none: beyond an edge, but for
    the side roads' own. A side road starts on the route's line: its part inside the edges does not count, or the other
    side of the road would be open across from its mouth."""
    on, beyond = road.cells(x0, y1, d_main <= road.reach, res)
    return on, beyond & (_distance(on_side & ~on, res) > MAX_SIDE_M)


def route_road(stage: Stage) -> RouteRoad:
    """The stage's road by the edges the exports use (centreline.stage_edges)."""
    from .centreline import stage_edges

    path = manifest.layer_path(stage.area, "centreline")
    if path is None or not path.exists():
        raise FileNotFoundError(f"needs a centreline; run: build {stage.name}")
    feat = read_feature(path)
    return RouteRoad(np.array(feat["geometry"]["coordinates"], dtype=float)[:, :2], *stage_edges(stage, feat))


def nothing_tells(like: np.ndarray, have: np.ndarray, d_line: np.ndarray, res: float) -> np.ndarray:
    """Cells (bool) where the intensity does not tell the road from what is beside it: most of the ground BESIDE_M from
    the lines, further off than a road reaches, is as bright as the road (like) too. have: cells with ground points."""
    beside = have & (d_line > BESIDE_M[0]) & (d_line <= BESIDE_M[1])
    if not beside.any():
        return np.zeros(like.shape, bool)

    def around(on):
        return ndimage.gaussian_filter(on.astype(np.float32), BESIDE_SIGMA / res, truncate=2.0)

    total = around(beside)
    return (total > 1e-3) & (around(beside & like) >= SAME_SHARE * total)


def road_mask(
    inten: np.ndarray,
    d_main: np.ndarray,
    d_side: np.ndarray,
    res: float,
    level: np.ndarray | None = None,
    edges: tuple[np.ndarray, np.ndarray] | None = None,
) -> np.ndarray:
    """Road cells (bool) of an intensity grid (NaN: no ground points) given each cell's distance (m) to the route
    and to the nearest side road, and whether its ground is level with the road (level_with_road; None: all of it).
    edges: the cells (road, none) by the route's edges (by_edges; None: not known). See the module doc."""
    have = np.isfinite(inten)
    d_line = np.minimum(d_main, d_side)
    seed = have & (d_line <= SEED_M)
    road = np.zeros(inten.shape, bool)
    blind = np.zeros(inten.shape, bool)  # no telling the road from the ground beside it
    if seed.any():
        sig = REF_SIGMA / res
        w = ndimage.gaussian_filter(seed.astype(np.float32), sig)
        ref = ndimage.gaussian_filter(np.where(seed, inten, 0).astype(np.float32), sig) / np.maximum(w, 1e-6)
        dev = np.abs(inten[seed] - ref[seed])
        spread = max(1.48 * float(np.median(dev)), MIN_SPREAD * float(np.median(ref[seed])))
        allowed = (d_main <= MAX_MAIN_M) | (d_side <= MAX_SIDE_M)
        if edges is not None:
            allowed &= ~edges[1]
        if level is not None:
            allowed &= level
        like = have & (np.abs(inten - ref) <= K_SPREAD * spread)
        like &= w > 1e-3  # where the road's intensity is known
        blind = nothing_tells(like, have, d_line, res)
        cand = (like & allowed & ~blind) | seed
        lab, _ = ndimage.label(cand)
        keep = np.unique(lab[seed])
        road = np.isin(lab, keep[keep > 0])
    # few ground points (under trees), or all of them alike: the band along the line
    dense = ndimage.uniform_filter(have.astype(np.float32), size=int(round(6 / res)) | 1)
    road |= ((dense < FEW_POINTS) | blind) & (d_line <= FALLBACK_M)
    k_close = max(1, int(round(CLOSE_M / res)))
    road = ndimage.binary_closing(road, structure=np.ones((2 * k_close + 1,) * 2), border_value=0)
    road = ndimage.binary_fill_holes(road)
    if level is not None:  # what the closing and the filling took of a bank
        road &= level
    k_open = max(1, int(round(OPEN_M / res)))
    road = ndimage.binary_opening(road, structure=np.ones((2 * k_open + 1,) * 2))
    road &= (d_main <= MAX_MAIN_M + CLOSE_M) | (d_side <= MAX_SIDE_M + CLOSE_M)
    if edges is not None:
        road = edges[0] | (road & ~edges[1])
    return road


class SurfaceLabels:
    """The surface step's tiles for lookups: name_at(e, n) -> the ACR surface there, or None (not road)."""

    def __init__(self, area):
        index = manifest.layer_path(area, "surface")
        self.ok = index is not None and index.exists()
        if not self.ok:
            return
        meta = json.loads(index.read_text(encoding="utf-8"))
        self.res, self.tile = float(meta["res"]), float(meta["tile_m"])
        self.names = np.array([None, *meta.get("surfaces", ["road"])], dtype=object)
        self.ok = bool(meta["tiles"])
        if not self.ok:
            return
        labels = []
        for t in meta["tiles"]:
            with rasterio.open(beside(index.parent, t["file"])) as r:
                labels.append(r.read(1))
        # all the tiles in one array, and which of them lies at each tile position (-1: none)
        self._labels = np.stack(labels)
        keys = np.array([(t["ix"], t["iy"]) for t in meta["tiles"]])
        self._origin = keys.min(axis=0)
        self._at = np.full(np.ptp(keys, axis=0) + 1, -1, dtype=np.int64)
        self._at[tuple((keys - self._origin).T)] = np.arange(len(keys))

    def label_at(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        """Label per point (0: not road), nearest cell."""
        e, n = np.asarray(e, float), np.asarray(n, float)
        out = np.zeros(e.shape, np.uint8)
        if not self.ok:
            return out
        ix, iy = np.floor(e / self.tile).astype(np.int64), np.floor(n / self.tile).astype(np.int64)
        k = int(round(self.tile / self.res))
        (x0, y0), (nx, ny) = self._origin, self._at.shape
        near = (ix >= x0) & (ix < x0 + nx) & (iy >= y0) & (iy < y0 + ny)
        which = self._at[ix[near] - x0, iy[near] - y0]
        on = which >= 0
        near[near] = on
        ix, iy = ix[near], iy[near]
        col = np.clip(((e[near] - ix * self.tile) / self.res).astype(np.int64), 0, k - 1)
        row = np.clip((((iy + 1) * self.tile - n[near]) / self.res).astype(np.int64), 0, k - 1)
        out[near] = self._labels[which[on], row, col]
        return out

    def name_at(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        return self.names[self.label_at(e, n)]


def _line_cells(lines: list[np.ndarray], x0: float, y1: float, shape: tuple[int, int], res: float) -> np.ndarray:
    """The cells (bool) the lines cross."""
    shapes = [({"type": "LineString", "coordinates": ln.tolist()}, 1) for ln in lines if len(ln) > 1]
    if not shapes:
        return np.zeros(shape, bool)
    return rasterize(shapes, out_shape=shape, transform=from_origin(x0, y1, res, res), fill=0, all_touched=True) > 0


def _distance(on: np.ndarray, res: float) -> np.ndarray:
    """Distance (m) from each cell to the nearest line cell (inf without any)."""
    return ndimage.distance_transform_edt(~on) * res if on.any() else np.full(on.shape, np.inf)


def _ground(terrain, x0: float, y1: float, near: np.ndarray, res: float) -> np.ndarray:
    """The terrain's height at the cells' centres where near, NaN elsewhere."""
    z = np.full(near.shape, np.nan)
    r, c = np.nonzero(near)
    z[r, c] = terrain.sample(x0 + (c + 0.5) * res, y1 - (r + 0.5) * res)
    return z


def build_surface(stage: Stage) -> Path:
    area = stage.area
    pc_index = manifest.layer_path(area, "pointcloud")
    if pc_index is None or not pc_index.exists():
        raise FileNotFoundError(f"needs the point cloud first; run: build {stage.name}")
    index = json.loads(pc_index.read_text(encoding="utf-8"))
    res, tile = float(index["res"]), float(index["tile_m"])
    n = int(round(tile / res))
    main, side, labelled = _lines(stage)
    route = route_road(stage)
    terrain = load_terrain(area)
    reach = max(MAX_MAIN_M, MAX_SIDE_M) + CLOSE_M + 2 * res  # m from a line: the cells that may be road, and the next
    names = sorted({name for _, name in labelled})
    out_dir = area.kind_dir("surface")
    tiles, cells = [], 0
    m = MARGIN
    for t in index["tiles"]:
        ix, iy = t["ix"], t["iy"]
        inten = _canvas(index, pc_index.parent, ix, iy, n, m)
        x0, y1 = ix * tile - m * res, (iy + 1) * tile + m * res
        shape = inten.shape
        on_main, on_side = (_line_cells(lines, x0, y1, shape, res) for lines in (main, side))
        d_main, d_side = _distance(on_main, res), _distance(on_side, res)
        d_line = np.minimum(d_main, d_side)
        if d_line.min() > MAX_MAIN_M + m * res:
            continue
        z = _ground(terrain, x0, y1, d_line <= reach, res)
        level = level_with_road(z, on_main | on_side, d_line, res)
        road = road_mask(inten, d_main, d_side, res, level, by_edges(route, x0, y1, d_main, on_side, res))
        if not road[m : m + n, m : m + n].any():
            continue
        road = np.where(road, _labels(labelled, names, x0, y1, shape, res), 0)[m : m + n, m : m + n]
        f = out_dir / f"mask_{ix}_{iy}.tif"
        part = f.with_name(f.name + ".part")
        with rasterio.open(
            part,
            "w",
            driver="GTiff",
            width=n,
            height=n,
            count=1,
            dtype="uint8",
            crs=area.crs,
            transform=from_origin(ix * tile, (iy + 1) * tile, res, res),
            nodata=0,
            compress="deflate",
        ) as dst:
            dst.write(road.astype(np.uint8), 1)
        part.replace(f)
        tiles.append({"file": f.name, "ix": ix, "iy": iy})
        cells += int((road > 0).sum())
    stats = {"res": res, "tile_m": tile, "road_m2": round(cells * res * res), "tiles": len(tiles)}
    out = out_dir / "index.json"
    out.write_text(json.dumps({**stats, "surfaces": names, "tiles": tiles}, indent=1), encoding="utf-8")
    manifest.record_derived(
        area,
        "surface",
        out,
        inputs=["pointcloud", "route", "junctions", "centreline", "terrain", "terrain_fine"],
        osm_derived=False,
        stats=stats,
    )
    print(f"  road surface: {stats['road_m2'] / 10000:.2f} ha in {len(tiles)} tiles")
    return out
