"""Rocky slopes: where the steep ground beside the road is rock ([rock_slopes] in the stage file).

One answer to "is this slope rock?" for whatever draws, shapes or plants it, worked out from what the fetch and the
build already left, on the corridor's 0.5 m terrain: the app's map shows it (2 · Terrain, Rocky slopes), and with
`enabled` the Stage IR is built by it (rock_at: the ground's material, rockfaces or walls, the ground cover, the loose
rocks under it: export/foot_rocks.py).

A cell of ground is a candidate when it is at least min_slope_deg steep and clear of the road, its verge and ditches,
the side roads and the buildings (_free). Each candidate belongs to a face: the steep ground above and below it along
the fall line, small ledges included (_face_height). The taller the face, the likelier it is rock:

    P = natural * (1 - 2 ^ -(weight * (height - min_height_m) / (half_height_m - min_height_m)))

so none under min_height_m, half of the faces half_height_m high, nearly all the tall ones. weight is what else is
known of the place: less under tree crowns, more where the land cover has rock. natural is 1 but on ground too smooth
to be a rock face (a dam, an engineered embankment), however high: little of it is rock.

Which ones are rock is drawn from a noise field spread evenly over 0-1 (even_noise), not cell by cell: rock where the
noise is under P. Neighbouring cells go together, so a face is rock in whole stretches with ragged ends, and the same
seed gives the same rock whatever the tile, the machine or the order.
"""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import cached_property
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from ..core import manifest
from ..core.rock_slopes import LOOKS, RockSlopesConfig
from ..core.tiles import with_neighbours
from .shafts import _read

PAD = 32.0  # m read round a tile, so that a face across its edge has its whole height on both
SMOOTH = 0.5  # m (sigma): the terrain's noise taken out before its slope is measured
FALL_SMOOTH = 1.0  # m (sigma): the fall line followed on ground smoother still
REACH = 30.0  # m in plan followed up and down a face (within PAD)
LEDGE = 1.5  # m in plan: flatter ground no wider than this is a ledge of the face, not its end
ROAD_CLEAR = 2.0  # m beyond the road's edge: the verge, with its ditches (1.5 m), and half a metre of it
SIDE_ROAD_CLEAR = 2.5  # m either side of a side road's line
BUILDING_CLEAR = 2.0  # m round a building
CROWN_WEIGHT = 0.5  # ground under a tree's crown
ROCK_COVER_WEIGHT = 2.5  # ground the land cover has as rock
SMOOTH_SHARE = 0.15  # the most of a face as smooth as an engineered one that is rock; 1 of a natural one
ROUGH = (0.03, 0.08)  # m, how far the ground bends along the face (_bend): engineered, natural
PATCH = ((14.0, 1.0), (4.0, 0.35))  # the noise: (m between its points, how much it counts)
MIN_AREA = 6.0  # m²: a smaller patch of rock is left out
EDGE_BLUR = 0.5  # m (sigma): the cells' steps taken out of the rock's edge (RockGround)
RULED = 1.0  # m round the steep ground that is ruled on too (RockGround): its ragged edge
LOOK_PATCH = 35.0  # m: the textures of one look mixed in patches about this wide
LOOK_SEED = 1_000_003  # added to the seed: a noise of their own


def on_cores(f, items) -> list:
    """f of each item, on all cores (numpy and scipy let go of the interpreter)."""
    with ThreadPoolExecutor(min(os.cpu_count() or 4, 8)) as pool:
        return list(pool.map(f, items))


# --- the noise ---


def _normals(ix: np.ndarray, iy: np.ndarray, salt: int) -> np.ndarray:
    """A standard normal number for each lattice point, the same for the same point and salt."""
    from scipy.special import ndtri

    h = ix.astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)
    h ^= iy.astype(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)
    h ^= np.uint64(salt * 0x165667B19E3779F9 & 0xFFFFFFFFFFFFFFFF)
    for shift, mul in ((30, 0xBF58476D1CE4E5B9), (27, 0x94D049BB133111EB)):  # splitmix64's mixing
        h = (h ^ (h >> np.uint64(shift))) * np.uint64(mul)
    h ^= h >> np.uint64(31)
    return ndtri(((h >> np.uint64(11)).astype(np.float64) + 0.5) / 2.0**53)


def even_noise(x: np.ndarray, y: np.ndarray, seed: int) -> np.ndarray:
    """Smooth noise at the points (working CRS), each value as likely as any other between 0 and 1: the share of the
    ground where it is under p is p."""
    from scipy.special import ndtr

    x, y = np.asarray(x, float), np.asarray(y, float)
    total, var = np.zeros(x.shape), np.zeros(x.shape)
    for octave, (step, amount) in enumerate(PATCH):
        gx, gy = x / step, y / step
        ix, iy = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
        if not ix.size:
            break
        x0, y0 = int(ix.min()), int(iy.min())
        lx, ly = np.meshgrid(np.arange(x0, int(ix.max()) + 2), np.arange(y0, int(iy.max()) + 2), indexing="ij")
        lattice = _normals(lx, ly, 2 * seed + octave)
        fx, fy = gx - ix, gy - iy
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        i, j = ix - x0, iy - y0
        for di, wx in ((0, 1 - fx), (1, fx)):
            for dj, wy in ((0, 1 - fy), (1, fy)):
                w = amount * wx * wy
                total += w * lattice[i + di, j + dj]
                var += w * w
    return ndtr(total / np.sqrt(var)) if x.size else total


# --- the faces ---


def _uphill(z: np.ndarray, res: float) -> tuple[np.ndarray, np.ndarray]:
    """The way straight up from each cell: a unit vector, (rows, columns); none on the level."""
    gr, gc = np.gradient(ndi.gaussian_filter(z, FALL_SMOOTH / res))
    size = np.hypot(gr, gc)
    size[size == 0] = 1.0
    return gr / size, gc / size


def _face_height(z: np.ndarray, steep: np.ndarray, uphill: tuple[np.ndarray, np.ndarray], res: float) -> np.ndarray:
    """For each steep cell, in the order of np.nonzero(steep): how high (m) the steep ground above and below it along
    the fall line (uphill) is, ledges up to LEDGE wide included. z: the smoothed terrain, without gaps."""
    gr, gc = (a.astype(np.float32).ravel() for a in uphill)
    flat_z, flat_steep = z.ravel(), steep.ravel()
    rows, cols = z.shape
    start = np.flatnonzero(flat_steep)
    out = np.zeros(len(start))
    ledge = round(LEDGE / res)
    for way in (1.0, -1.0):  # up, down
        far = flat_z[start].copy()  # the height where the face ends
        who = np.arange(len(start))  # the cells still followed, where they have got to and how long off steep ground
        at, off = start, np.zeros(len(start), np.int16)
        r, c = (start // cols).astype(np.float32), (start % cols).astype(np.float32)
        for _ in range(round(REACH / res)):
            r, c = r + way * gr[at], c + way * gc[at]
            ri, ci = np.rint(r).astype(np.int64), np.rint(c).astype(np.int64)
            inside = (ri >= 0) & (ri < rows) & (ci >= 0) & (ci < cols)
            at = np.where(inside, ri * cols + ci, 0)
            on = flat_steep[at] & inside
            off = np.where(on, 0, off + 1)
            far[who[on]] = (np.maximum if way > 0 else np.minimum)(far[who[on]], flat_z[at[on]])
            keep = inside & (off <= ledge)
            if not keep.any():
                break
            who, at, off, r, c = who[keep], at[keep], off[keep], r[keep], c[keep]
        out += way * (far - flat_z[start])
    return out


def _bend(z: np.ndarray, uphill: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """How far (m) the ground bends from one cell to the next along the face, level with the contour (its second
    difference, 7 x 7 cells' mean). A wall, a dam or an embankment hardly does, however sharp its top and its foot
    are; a natural face does all over."""
    gr, gc = uphill
    rr, cc = (ndi.correlate1d(z, (1, -2, 1), axis) for axis in (0, 1))
    rc = ndi.correlate1d(ndi.correlate1d(z, (-0.5, 0, 0.5), 0), (-0.5, 0, 0.5), 1)
    return ndi.uniform_filter(np.abs(gc**2 * rr + gr**2 * cc - 2 * gr * gc * rc), 7)


def _filled(z: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """z with the last ground before it along its row where it is not ok (the next one where there is none before; a
    row without any: the row above, or below). Only something for the filters to go over: nothing is read there."""

    def last(has: np.ndarray) -> np.ndarray:
        """Along the last axis, the index of the cell to take: the last that has one, else the first that does."""
        at = np.maximum.accumulate(np.where(has, np.arange(has.shape[-1]), -1), axis=-1)
        return np.where(at < 0, has.argmax(axis=-1)[..., None], at)

    out = np.take_along_axis(z, last(ok), axis=1)
    return out[last(ok.any(axis=1))]


def probability(height: np.ndarray, weight: np.ndarray, natural: np.ndarray, cfg: RockSlopesConfig) -> np.ndarray:
    """How likely the ground of a face this high is rock (the module's P)."""
    over = np.maximum(height - cfg.min_height_m, 0.0) / (cfg.half_height_m - cfg.min_height_m)
    return natural * (1.0 - np.exp2(-weight * over))


def _discs(shape: tuple[int, int], r: np.ndarray, c: np.ndarray, radius: np.ndarray) -> np.ndarray:
    """The cells of a grid within radius (cells) of any of the points (row, column, as cell centres)."""
    out = np.zeros(shape, bool)
    size = np.ceil(radius).astype(int)
    for k in np.unique(size):  # the discs of about one size together
        sel = size == k
        dr, dc = (d.ravel() for d in np.mgrid[-k : k + 1, -k : k + 1])
        ri, ci = np.rint(r[sel]).astype(int)[:, None] + dr, np.rint(c[sel]).astype(int)[:, None] + dc
        near = (ri - r[sel][:, None]) ** 2 + (ci - c[sel][:, None]) ** 2 <= radius[sel][:, None] ** 2
        near &= (ri >= 0) & (ri < shape[0]) & (ci >= 0) & (ci < shape[1])
        out[ri[near], ci[near]] = True
    return out


class Faces:
    """A tile's steep ground beside the road: its cells (row, col), each with its face's height, its weight and how
    natural it looks (probability's), how far it is from the road's edge, the way straight down (east, north), whether
    the face ends right below it (foot), and the noise there. Kept between changes of everything but the slope
    (Slopes)."""

    def __init__(self, shape, origin, res, row, col, height, weight, natural, edge_m, down, foot):
        self.shape, self.origin, self.res = shape, origin, res  # the tile's grid: north at the top from (x0, y1)
        self.row, self.col = row, col
        self.height, self.weight, self.natural, self.edge_m = height, weight, natural, edge_m
        self.down, self.foot = down, foot
        self._noise: tuple[int, np.ndarray] | None = None

    def points(self) -> tuple[np.ndarray, np.ndarray]:
        """The cells' centres (working CRS)."""
        return self.origin[0] + (self.col + 0.5) * self.res, self.origin[1] - (self.row + 0.5) * self.res

    def noise(self, seed: int) -> np.ndarray:
        if self._noise is None or self._noise[0] != seed:
            self._noise = (seed, even_noise(*self.points(), seed).astype(np.float32))
        return self._noise[1]

    def steep(self) -> np.ndarray:
        """The candidates as a grid."""
        out = np.zeros(self.shape, bool)
        out[self.row, self.col] = True
        return out

    def rock(self, cfg: RockSlopesConfig) -> np.ndarray:
        """The candidates that are rock, as a grid: small holes closed, patches under MIN_AREA left out."""
        steep = self.steep()
        rock = np.zeros(self.shape, bool)
        rock[self.row, self.col] = self.noise(cfg.seed) < probability(self.height, self.weight, self.natural, cfg)
        if not rock.any():
            return rock
        rock |= ndi.binary_closing(rock, iterations=2) & steep
        label, n = ndi.label(rock, np.ones((3, 3), bool))
        big = np.bincount(label.ravel(), minlength=n + 1) * self.res**2 >= MIN_AREA
        # a patch cut by the tile's edge goes on in the next one: its size is not known here
        big[np.unique(np.r_[label[0], label[-1], label[:, 0], label[:, -1]])] = True
        big[0] = False
        return big[label]


class Slopes:
    """A stage's steep ground beside the road, tile by tile (the corridor's). Reads what the stage has: the corridor's
    terrain and the centre line are needed, the side roads, the trees, the buildings and the land cover are used when
    there."""

    def __init__(self, stage):
        from .centreline import centreline_inputs

        self.stage = stage
        index = manifest.layer_path(stage.area, "terrain_fine")
        self.line = centreline_inputs(stage)
        self.tiles: dict[tuple[int, int], Path] = {}
        if index is not None and self.line is not None:
            meta = json.loads(index.read_text(encoding="utf-8"))
            self.tile_m = float(meta["tile_m"])
            self.res = float(meta["res"])
            self.tiles = {(t["ix"], t["iy"]): index.parent / t["file"] for t in meta["tiles"]}
        self._found: tuple[float, dict[tuple[int, int], Faces]] | None = None

    def faces(self, min_slope_deg: float) -> dict[tuple[int, int], Faces]:
        """Each tile's steep ground; kept until another slope is asked for."""
        if self._found is None or self._found[0] != min_slope_deg:
            if self.tiles:  # read here, once, not by each thread
                _ = self.edge, self._side_roads, self._trees, self._buildings, self._rock_cover
            there = [k for k, f in self.tiles.items() if f.exists()]
            grids = dict(zip(there, on_cores(lambda k: _read(self.tiles[k]), there), strict=True))
            found = on_cores(lambda tile: self._find(tile, grids, min_slope_deg), self.tiles)
            self._found = (min_slope_deg, dict(zip(self.tiles, found, strict=True)))
        return self._found[1]

    # --- what the stage has ---

    @cached_property
    def edge(self):
        from .scenery import EdgeDistance

        return EdgeDistance(self.line["cl"], self.line["hw"], self.line["s"])

    @cached_property
    def _side_roads(self):
        from scipy.spatial import cKDTree

        from ..core.curve import resample
        from .junctions import side_road_lines

        pts = [resample(a, 1.0)[1] for a in side_road_lines(self.stage)]
        return cKDTree(np.vstack(pts)) if pts else None

    def _placed(self, name: str, keys: tuple[str, ...]) -> np.ndarray:
        """What the scenery step placed (trees, buildings), a row each; none before it ran."""
        try:
            rows = json.loads((self.stage.area.data_dir / "scenery" / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return np.empty((0, len(keys)))
        return np.array([[r[k] for k in keys] for r in rows[name]], float).reshape(-1, len(keys))

    @cached_property
    def _trees(self) -> np.ndarray:
        return self._placed("trees", ("x", "y", "crown_r"))

    @cached_property
    def _buildings(self) -> np.ndarray:
        return self._placed("buildings", ("x", "y", "length", "width", "angle"))

    @cached_property
    def _rock_cover(self) -> tuple[dict[tuple[int, int], Path], tuple[int, ...]]:
        """The land cover the scenery step read (its finest file per tile) and the provider's codes for rock."""
        from ..core import registry

        files: dict[tuple[int, int], tuple[float, Path]] = {}
        try:
            provider = registry.select("landcover", self.stage.area)
        except LookupError:  # none covers the stage
            return {}, ()
        codes = tuple(getattr(provider, "rock_codes", ()))
        prefix = f"lc_{provider.info.id}_"
        folder = self.stage.area.data_dir / "scenery"
        for f in folder.glob(f"{prefix}*.tif") if codes and folder.is_dir() else ():
            try:
                res, tile_m, _, ix, iy = f.stem[len(prefix) :].split("_")
                key, res = (int(ix), int(iy)), float(res)
            except ValueError:
                continue
            if float(tile_m) == self.tile_m and (key not in files or res < files[key][0]):
                files[key] = (res, f)
        return {k: f for k, (_, f) in files.items()}, codes

    # --- one tile ---

    def _find(self, tile: tuple[int, int], grids: dict, min_slope_deg: float) -> Faces:
        res, pad = self.res, round(PAD / self.res)
        z, (x0, y1) = with_neighbours(tile, grids, self.tile_m, res, pad)
        inner = slice(pad, len(z) - pad)
        shape, origin = (len(z) - 2 * pad,) * 2, (x0 + pad * res, y1 - pad * res)
        none = np.empty(0, int)
        nothing = Faces(shape, origin, res, none, none, *[np.empty(0)] * 4, np.empty((0, 2)), np.empty(0, bool))
        ok = np.isfinite(z)
        if not ok[inner, inner].any():
            return nothing
        if not ok.all():
            z = _filled(z, ok)
            # no slope read off what was filled
            ok = ndi.binary_erosion(ok, iterations=round(3 * SMOOTH / res), border_value=1)
        zs = ndi.gaussian_filter(z, SMOOTH / res)
        gr, gc = np.gradient(zs, res)
        steep = (np.hypot(gr, gc) >= np.tan(np.radians(min_slope_deg))) & ok
        row, col = np.nonzero(steep[inner, inner])
        if not len(row):
            return nothing
        x, y = origin[0] + (col + 0.5) * res, origin[1] - (row + 0.5) * res
        edge_m = self.edge(np.column_stack([x, y]))
        free = self.free(x, y, edge_m)
        if not free.any():
            return nothing
        height = np.zeros(z.shape)
        uphill = _uphill(zs, res)
        height[steep] = _face_height(zs, steep, uphill, res)
        # each cell its neighbours' mean: the fall lines of two cells side by side can part
        near = ndi.uniform_filter(steep.astype(float), 5)
        height = ndi.uniform_filter(height, 5)[inner, inner][row, col] / near[inner, inner][row, col]
        near = slice(pad - 8, len(z) - pad + 8)  # the tile and what the filters reach round it
        bend = _bend(z[near, near], tuple(a[near, near] for a in uphill))[8:-8, 8:-8][row, col]
        natural = SMOOTH_SHARE + (1 - SMOOTH_SHARE) * np.clip((bend - ROUGH[0]) / (ROUGH[1] - ROUGH[0]), 0, 1)
        weight = self._weight(tile, shape, origin, row, col)
        up = np.column_stack([a[inner, inner][row, col] for a in uphill])
        foot = np.ones(len(row), bool)  # nothing steep for a ledge's width and a cell more, straight down
        for step in range(1, round(LEDGE / res) + 2):
            at = np.rint(np.column_stack([row, col]) + pad - step * up).astype(int)  # within the pad
            foot &= ~steep[at[:, 0], at[:, 1]]
        down = np.column_stack([-up[:, 1], up[:, 0]]).astype(np.float32)  # rows go south: up the rows is north
        return Faces(shape, origin, res, *(a[free] for a in (row, col, height, weight, natural, edge_m, down, foot)))

    def free(self, x: np.ndarray, y: np.ndarray, edge_m: np.ndarray, room: float | np.ndarray = 0.0) -> np.ndarray:
        """The points clear of the road (edge_m beyond its edge), its verge and ditches, the side roads and the
        buildings, with room (m) to spare."""
        room = np.broadcast_to(room, x.shape)
        free = edge_m > ROAD_CLEAR + room
        if not free.any():
            return free
        most = float(room.max())
        if self._side_roads is not None:
            pts = np.column_stack([x, y])
            free &= self._side_roads.query(pts, distance_upper_bound=SIDE_ROAD_CLEAR + most)[0] > SIDE_ROAD_CLEAR + room
        b = self._buildings
        reach = np.hypot(b[:, 2], b[:, 3]) / 2 + BUILDING_CLEAR + most
        near = (b[:, 0] > x.min() - reach) & (b[:, 0] < x.max() + reach)
        near &= (b[:, 1] > y.min() - reach) & (b[:, 1] < y.max() + reach)
        for bx, by, length, width, angle in b[near]:
            dx, dy, ca, sa = x - bx, y - by, np.cos(angle), np.sin(angle)
            free &= (np.abs(dx * ca + dy * sa) > length / 2 + BUILDING_CLEAR + room) | (
                np.abs(dy * ca - dx * sa) > width / 2 + BUILDING_CLEAR + room
            )
        return free

    def trunk(self, x: np.ndarray, y: np.ndarray, radius: np.ndarray) -> np.ndarray:
        """Whether a tree of the scenery stands within radius (m) of each point."""
        from scipy.spatial import cKDTree

        if not len(self._trees):
            return np.zeros(len(x), bool)
        return cKDTree(self._trees[:, :2]).query(np.column_stack([x, y]))[0] <= radius

    def _weight(self, tile, shape, origin, row, col) -> np.ndarray:
        """How much the place speaks for rock (1: nothing known against or for it)."""
        res, t = self.res, self._trees
        c, r = (t[:, 0] - origin[0]) / res - 0.5, (origin[1] - t[:, 1]) / res - 0.5
        near = (np.minimum(r, c) > -t[:, 2] / res) & (np.maximum(r, c) < shape[0] + t[:, 2] / res)
        crowns = _discs(shape, r[near], c[near], t[near, 2] / res)
        weight = np.where(crowns[row, col], CROWN_WEIGHT, 1.0)
        files, codes = self._rock_cover
        if tile in files:
            from ..core.raster import open_raster

            cover = open_raster(files[tile])
            i = ((cover.y0 - origin[1] + (row + 0.5) * res) / cover.res).astype(int)
            j = ((origin[0] + (col + 0.5) * res - cover.x0) / cover.res).astype(int)
            code = cover.z[np.clip(i, 0, cover.z.shape[0] - 1), np.clip(j, 0, cover.z.shape[1] - 1)]
            # the land cover's word over the crowns': an outcrop with trees is mapped as an outcrop
            weight = np.where(np.isin(code, codes), ROCK_COVER_WEIGHT, weight)
        return weight


# --- for the build ---


class Cells:
    """A number for each cell of some of the tiles, sampled between the cells. grids: tile (ix, iy) -> its cells, north
    at the top, and one more all round; 0 off these tiles."""

    def __init__(self, grids: dict[tuple[int, int], np.ndarray], tile_m: float, res: float):
        self.tile_m, self.res = tile_m, res
        self._z = np.stack(list(grids.values())) if grids else np.zeros((0, 3, 3), np.float32)
        key = np.array(list(grids), int).reshape(-1, 2)
        self._first = key.min(axis=0) if len(key) else np.zeros(2, int)
        # which of the grids a tile's is (-1: none), with a tile more all round
        self._at = np.full(np.ptp(key, axis=0) + 3 if len(key) else (2, 2), -1)
        self._at[tuple((key - self._first).T)] = np.arange(len(key))

    def find(self, e: np.ndarray, n: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """The points (flat arrays) on these tiles: which they are, each one's grid, and how many cells it is down and
        along the tile."""
        ix, iy = np.floor(e / self.tile_m).astype(np.int64), np.floor(n / self.tile_m).astype(np.int64)
        i, j = ix - self._first[0], iy - self._first[1]
        off = (i < 0) | (j < 0) | (i >= self._at.shape[0]) | (j >= self._at.shape[1])
        tile = self._at[np.where(off, -1, i), np.where(off, -1, j)]  # the last row and column have none
        k = np.flatnonzero(tile >= 0)
        down, along = (iy[k] + 1) * self.tile_m - n[k], e[k] - ix[k] * self.tile_m
        return k, tile[k], down / self.res, along / self.res

    def nearest(self, k: np.ndarray, tile: np.ndarray, down: np.ndarray, along: np.ndarray) -> np.ndarray:
        """The number of the very cell each point (find's) is in."""
        return self._z[tile, down.astype(np.int64) + 1, along.astype(np.int64) + 1]

    def __call__(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        """At points (flat arrays)."""
        k, tile, row, col = self.find(e, n)
        out = np.zeros(len(e))
        row, col = row + 0.5, col + 0.5  # the first cell's middle is at 1: there is one before it
        c, r = col.astype(np.int64), row.astype(np.int64)
        fc, fr, z = col - c, row - r, self._z
        out[k] = (z[tile, r, c] * (1 - fc) + z[tile, r, c + 1] * fc) * (1 - fr)
        out[k] += (z[tile, r + 1, c] * (1 - fc) + z[tile, r + 1, c + 1] * fc) * fr
        return out


class RockGround:
    """Where a stage's ground is rock, for everything the Stage IR makes of it: (E, N arrays) -> bool array.

    The steep ground beside the road (and RULED m round it) as the stage's Faces have it. On gentler ground, the bare
    rock the scenery step found in the point cloud (found: process/scenery.rock_at's answer, or None). Beyond the
    corridor's tiles, where a face's height is not known, whatever is min_slope_deg steep on the coarser terrain."""

    decides = True  # no other rule makes a slope rock (export/roadside.py's by its slope alone)

    def __init__(self, stage, cfg: RockSlopesConfig, found=None):
        self.stage, self.cfg, self.found = stage, cfg, found

    # found when first asked for: a plan of guardrails alone never does

    @cached_property
    def slopes(self) -> Slopes:
        return Slopes(self.stage)

    @cached_property
    def faces(self) -> dict[tuple[int, int], Faces]:
        return self.slopes.faces(self.cfg.min_slope_deg)

    @cached_property
    def says(self) -> dict[tuple[int, int], np.ndarray | None]:
        return dict(zip(self.faces, on_cores(self._tile, self.faces.values()), strict=True))

    @cached_property
    def _ruled(self) -> Cells:
        """says, for points anywhere."""
        grids = {k: np.zeros(self.faces[k].shape, np.uint8) if v is None else v for k, v in self.says.items()}
        return Cells({k: np.pad(v, 1, "edge") for k, v in grids.items()}, self.slopes.tile_m, self.slopes.res)

    def _tile(self, faces: Faces) -> np.ndarray | None:
        """A tile's cells: 0 not ruled on, 1 not rock, 2 rock; None without steep ground."""
        if not len(faces.row):
            return None
        ruled = ndi.binary_dilation(faces.steep(), iterations=round(RULED / faces.res))
        return ruled.astype(np.uint8) + faces.rock(self.cfg)

    def blurred(self, grids: dict[tuple[int, int], np.ndarray], key, sigma: float) -> np.ndarray:
        """A tile of grids (numbers per cell, 0 where there is no tile) blurred sigma m, and one cell more all round."""
        res = self.slopes.res
        pad = int(np.ceil(4 * sigma / res)) + 1
        z = np.nan_to_num(with_neighbours(key, grids, self.slopes.tile_m, res, pad)[0])
        inner = slice(pad - 1, len(z) - pad + 1)
        return ndi.gaussian_filter(z, sigma / res)[inner, inner]

    @cached_property
    def _share(self) -> Cells:
        """How much of the ground round each cell is rock: over half of it, inside the rock's edge."""
        rock = {k: (v == 2).astype(np.float32) for k, v in self.says.items() if v is not None}
        grids = on_cores(lambda k: self.blurred(rock, k, EDGE_BLUR), rock)
        return Cells(dict(zip(rock, grids, strict=True)), self.slopes.tile_m, self.slopes.res)

    @cached_property
    def _terrain(self):
        from ..core.raster import load_terrain

        return load_terrain(self.stage.area)

    def _steep_beyond(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        z, h = self._terrain.sample, max(self._terrain.res, 1.0)
        east, north = z(e + h, n) - z(e - h, n), z(e, n + h) - z(e, n - h)
        return np.hypot(east, north) / (2 * h) >= np.tan(np.radians(self.cfg.min_slope_deg))  # NaN: no

    def __call__(self, e, n) -> np.ndarray:
        e, n = np.asarray(e, float), np.asarray(n, float)
        shape, e, n = e.shape, e.ravel(), n.ravel()
        out = np.zeros(e.shape, bool) if self.found is None else np.array(self.found(e, n), bool)
        beyond = np.ones(e.shape, bool)
        if self.faces and e.size:
            at = self._ruled.find(e, n)
            beyond[at[0]] = False
            ruled = at[0][self._ruled.nearest(*at) > 0]
            out[ruled] = self._share(e[ruled], n[ruled]) > 0.5
        if beyond.any():
            out[beyond] |= self._steep_beyond(e[beyond], n[beyond])
        return out.reshape(shape)

    def materials(self, e: np.ndarray, n: np.ndarray) -> np.ndarray:
        """The terrain mesh's material (core/rock_slopes.LOOKS) of points on the rock: the look's, in patches."""
        names = np.array(LOOKS[self.cfg.look])
        if len(names) == 1:
            return np.full(np.shape(e), names[0])
        k = PATCH[0][0] / LOOK_PATCH
        u = even_noise(np.asarray(e) * k, np.asarray(n) * k, self.cfg.seed + LOOK_SEED)
        return names[np.minimum((u * len(names)).astype(int), len(names) - 1)]

    def feet(self) -> np.ndarray:
        """The rock's lower edges, a row per cell: where (E, N), the way straight down (east, north), the face's height
        and how far (m) it is from the road's edge."""
        out = [np.empty((0, 6))]
        for key, f in self.faces.items():
            if f.foot.any():
                k = np.flatnonzero(f.foot & (self.says[key][f.row, f.col] == 2))
                x, y = f.points()
                out.append(np.column_stack([x[k], y[k], f.down[k], f.height[k], f.edge_m[k]]))
        return np.vstack(out)


def rock_at(stage):
    """Where the ground is rock, (E, N) -> bool: by [rock_slopes] when the build uses it (RockGround), else the bare
    rock the scenery step found; None: no rock."""
    from .scenery import rock_at as found

    cfg = stage.config.rock_slopes
    return RockGround(stage, cfg, found(stage)) if cfg is not None and cfg.enabled else found(stage)
