"""The water beside a stage, in the game's own water material: rivers, lakes and ponds from the land
cover's map, and the sea (salt lagoons, harbours and estuaries with it) from its shore lines.

The terrain models the providers give are filled over water: the ground there lies at the water's surface. That gives the
level, smoothed along each river by itself so that it slopes with it. Where it falls by more than LEVEL_STEP, at a weir or a dam, the
water is parted into pools with a level each, and the surface goes down between them. The ground is put down under it (WateredGround: the bed, which
the terrain mesh, the roadside rules and the scenery then stand on), and the surface is laid at the level as meshes of
SQUARE m, objects without a collider in one of the materials of LOOKS. The sea is flat: its level is the height most of
the ground there has, as the terrain model shows the water on the day it was flown. Sandbanks and islands the terrain
shows above the level stay dry. A car that leaves the road drives on the bed: the game has no water to drive in."""

from __future__ import annotations

import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy.ndimage import (
    binary_dilation,
    distance_transform_edt,
    gaussian_filter,
    label,
    map_coordinates,
    maximum_filter,
)
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from ..core import manifest
from ..core.raster import Ground
from .ir_objects import template

# [water] look: the game's material, and m of one repeat of its pictures. The river is Saverne's, Unreal's water for a mesh
# without a water body (fixed depth, no swell); the sea is Loutraki's, with waves.
LOOKS = {
    "river": ("/Water/Materials/WaterSurface/Water_FarMesh", 16.0),
    "sea": ("/Game/Environments/GreeceS4Loutraki/TerrainMaterial/MI_LoutrakiOcean", 10.0),
}
TEMPLATE = "acrmg_water_"  # + its number
MAP_MATERIAL = "water"

CELL = 2.0  # m, of the map of where there is water
SQUARE = 256.0  # m, of one mesh
LEVEL_CELL = 16.0  # m, of the map of its level
LEVEL_EVEN = 60.0  # m over which the level is evened out, each water for itself
LEVEL_STEP = 1.0  # m from one cell to the next: a weir or a dam, with a level of its own on each side
DECK = 2  # cells: what stands up by LEVEL_STEP over no more than twice this is a bridge or an island, no water
LEVEL_SHARE = 30  # the percentile of a cell's heights that is the water: boats, reeds and bridges are above
EVEN = 0.25  # m between a cell's lowest heights and its middle ones: more is a sandbank or the bank, if it is
# also more than twice what is usual in that water (a slope, a rough height model)
UNEVEN = 0.05  # what such a cell tells of the level where there is no other near; an even one tells 1
EVEN_SHARE = 0.25  # of a water's cells; with less it is a torrent, and its pools are kept whatever their cells are
POOL = 10  # cells, the least pool beside another
DRY = 0.4  # m above the level: ground that stays, a sandbank or an island
SHORE = 6.0  # m from the shore to the bed's full depth
# the ground beside it is above the level by this much per m from the shore, m from it, m at most
BANK = (0.1, 6.0, 0.3)
LEAST = 400.0  # m² of water in a square: less is a ditch or a garden pond
NEAR = int((SHORE + BANK[1]) / CELL) + 2  # cells round the water where its bed and its banks change the ground
UNDER_ROAD = 1.2  # m the surface lies under a road at least where it goes on below it
FAR = 50.0  # m from the shore, more than it is asked for
BLOCK = np.ones((int(LEVEL_CELL / CELL),) * 2, dtype=bool)
COARSEST = 32.0  # m, a triangle's side in the middle of the water
# of the map's sorts: none to see, or none there
NOT_WATER = ("Marais", "Glacier, névé", "Ravine", "Conduit buse", "Conduit forcé", "Mangrove")
LAYERS = ("surface_hydrographique",)  # the land cover providers' layers of water
SHORE_LINES = ("limite_terre_mer", "Plus hautes eaux")  # the layer and sort of the shore's lines
STEP = 0.1  # m, of the heights the sea's level is looked for among
FLAT = 0.1  # the least share of the ground there that is at its level; less is a beach, and the level SEA_LEVEL
BASIN = 10_000.0  # m², the least piece of the sea with a level of its own (a harbour's basin behind its lock)
SEA_LEVEL = 0.3  # m, about the mean sea level in the country's heights


def water_shapes(area) -> tuple[list[dict], list[dict]]:
    """The water's outlines on the land cover's map and the sea's shore lines, the sea on their left (GeoJSON geometries
    in the area's projection)."""
    from ..process.landuse import load_features

    index = manifest.layer_path(area, "landuse")
    if index is None or not index.exists():
        return [], []
    found = load_features(index)
    return (
        [f["geometry"] for f in found if f["layer"] in LAYERS and f["type"] not in NOT_WATER],
        [f["geometry"] for f in found if (f["layer"], f["type"]) == SHORE_LINES],
    )


class Shore:
    """The sea's shore lines, and which side of them a point is on."""

    def __init__(self, lines: list[dict]):
        a, b = [np.zeros((0, 2))], [np.zeros((0, 2))]
        for g in lines:
            for part in g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]:
                p = np.array([c[:2] for c in part], float)
                long = np.hypot(*np.diff(p, axis=0).T) > 0.01
                a.append(p[:-1][long])
                b.append(p[1:][long])
        self.a, self.d = np.vstack(a), np.vstack(b) - np.vstack(a)
        length = np.hypot(*self.d.T)
        self.sea = (
            np.column_stack([-self.d[:, 1], self.d[:, 0]]) / length[:, None]
        )  # the way the sea is from each piece
        ends = np.round(np.vstack([self.a, np.vstack(b)]), 2)
        _, k = np.unique(ends, axis=0, return_inverse=True)
        k = k.ravel()
        both = np.column_stack([np.bincount(k, weights=np.tile(v, 2)) for v in self.sea.T]) if len(k) else ends
        self.at_ends = both[k].reshape(2, -1, 2)  # and from its two ends, where it meets the next piece
        n = np.ceil(length / CELL).astype(int)
        self._piece = np.repeat(np.arange(len(n)), n)
        t = (np.arange(len(self._piece)) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[self._piece]
        self._tree = cKDTree(self.a[self._piece] + t[:, None] * self.d[self._piece])

    def __len__(self) -> int:
        return len(self.a)

    def side(self, p: np.ndarray, within: float = np.inf) -> np.ndarray:
        """1 on the sea's side of the shore nearest to each point, -1 on the land's, 0 further than `within` m from it."""
        out = np.zeros(len(p), dtype=np.int8)
        for i in range(0, len(p), 200_000):
            q = p[i : i + 200_000]
            near, _ = self._tree.query(q, distance_upper_bound=within, workers=-1)
            at = np.flatnonzero(np.isfinite(near))
            if not len(at):
                continue
            q = q[at]
            _, k = self._tree.query(q, k=min(8, len(self._piece)), workers=-1)
            k = self._piece[k.reshape(len(q), -1)]
            rel, d = q[:, None] - self.a[k], self.d[k]
            t = np.clip((rel * d).sum(axis=2) / (d**2).sum(axis=2), 0.0, 1.0)
            off = rel - t[..., None] * d
            best = np.arange(len(q)), np.hypot(off[..., 0], off[..., 1]).argmin(axis=1)
            k, t, off = k[best], t[best], off[best]
            way = np.where(
                (t <= 0)[:, None], self.at_ends[0][k], np.where((t >= 1)[:, None], self.at_ends[1][k], self.sea[k])
            )
            out[i + at] = np.where((off * way).sum(axis=1) > 0, 1, -1)
        return out


class Water:
    """Where there is water within `reach` m of the line (cl), `clear` m from it at least where it is on no bridge
    (bridged, per point of cl), and its level."""

    def __init__(
        self,
        shapes: list[dict],
        ground: Ground,
        cl: np.ndarray,
        bridged: np.ndarray,
        reach: float,
        clear: float,
        shore: list[dict] = (),
    ):
        lo = np.floor((cl[:, :2].min(axis=0) - reach) / SQUARE) * SQUARE
        hi = np.ceil((cl[:, :2].max(axis=0) + reach) / SQUARE) * SQUARE
        self.x0, self.y1 = float(lo[0]), float(hi[1])
        self.middle = tuple(float(v) for v in cl[len(cl) // 2, :2])  # of the line
        self.shape = tuple(int(round(v / CELL)) for v in (hi - lo)[::-1])
        self.mask = np.zeros(self.shape, dtype=bool)
        self.sea = np.zeros(self.shape, dtype=bool)  # which of it is the sea
        self.blocks = np.zeros([int(n * CELL / LEVEL_CELL) for n in self.shape], dtype=bool)  # where it was looked for
        self.shore = Shore(list(shore))
        self._ground = ground
        self.sea_level = SEA_LEVEL
        self.body = np.zeros(self.shape, dtype=np.int32)  # which water each cell is of or beside (NEAR), 0 none
        self._flat = np.zeros(1)  # each water's level where it has one for all of it (the sea), else nan
        self._key, self._z = np.zeros(0, dtype=np.int64), np.zeros(0)  # the others', by water and cell of LEVEL_CELL m
        self._line, self._line_z, self._beside = cKDTree(cl[:, :2]), cl[:, 2], clear - 1.0
        if shapes:
            place = from_origin(self.x0, self.y1, CELL, CELL)
            self.mask = rasterize(shapes, out_shape=self.shape, transform=place, dtype="uint8").astype(bool)
        if len(self.shore):
            self._find_sea(reach)
        r, c = np.nonzero(self.mask)
        if not len(r):
            return
        near, _ = self._line.query(np.column_stack(self._at(r, c)), distance_upper_bound=reach, workers=-1)
        keep = (
            np.isfinite(near) | self.sea[r, c]
        )  # the sea as far as its blocks go: export/far_sea.py goes on from there
        self.mask[r[~keep], c[~keep]] = False
        self._small_out()
        self._find_levels(ground)  # with the water under the road: a river's goes on across it
        if not bridged.all():
            r, c = np.nonzero(self.mask)
            on_land = cKDTree(cl[~bridged, :2])
            near, _ = on_land.query(np.column_stack(self._at(r, c)), distance_upper_bound=clear, workers=-1)
            on = np.isfinite(near)
            self.mask[r[on], c[on]] = False
            self._small_out()
        self._find_sides()

    def _at(self, r, c) -> tuple[np.ndarray, np.ndarray]:
        return self.x0 + (np.asarray(c) + 0.5) * CELL, self.y1 - (np.asarray(r) + 0.5) * CELL

    def _find_sea(self, reach: float) -> None:
        """The cells on the sea's side of the shore line nearest to them."""
        k = int(LEVEL_CELL / CELL)
        h, w = self.blocks.shape
        r, c = (v.ravel() for v in np.mgrid[0:h, 0:w])
        near, _ = self._line.query(
            np.column_stack(self._at((r + 0.5) * k - 0.5, (c + 0.5) * k - 0.5)),
            distance_upper_bound=reach + LEVEL_CELL,
            workers=-1,
        )
        r, c = r[np.isfinite(near)], c[np.isfinite(near)]
        self.blocks[r, c] = True
        dr, dc = (v.ravel() for v in np.mgrid[0:k, 0:k])
        r, c = (r[:, None] * k + dr).ravel(), (c[:, None] * k + dc).ravel()
        on = self.shore.side(np.column_stack(self._at(r, c))) > 0
        self.sea[r[on], c[on]] = True
        self.mask |= self.sea

    def _small_out(self) -> None:
        bodies, n = label(self.mask)
        large = np.bincount(bodies.ravel(), minlength=n + 1) * CELL**2 >= LEAST
        large[0] = False
        self.mask = large[bodies]
        self.sea &= self.mask

    def _find_levels(self, ground: Ground) -> None:
        """Each water's level: a piece of the sea has one, a pool of a river or a lake one for each cell of LEVEL_CELL m."""
        inland = self.mask & ~self.sea
        self.body, n = label(inland)
        n = self._find_pools(ground, n)
        flat = np.full(n + 1, np.nan)
        if self.sea.any():
            pieces, m = label(self.sea)
            r, c = np.nonzero(self.sea)
            piece, z = pieces[r, c] - 1, ground.sample(*self._at(r, c))
            whole = self.sea_level = flat_level(z)
            large = np.bincount(piece, minlength=m) * CELL**2 >= BASIN
            order = np.argsort(piece, kind="stable")
            of = np.split(z[order], np.cumsum(np.bincount(piece, minlength=m))[:-1])
            flat = np.r_[flat, [flat_level(v, whole) if big else whole for v, big in zip(of, large)]]
            self.body[r, c] = piece + 1 + n
            self._meet_the_sea(inland, flat)
        self._flat = flat
        self.mask &= self.body > 0  # no height at all in one: nothing to draw it at
        self.sea &= self.mask

    def _find_sides(self) -> None:
        """The cells beside each water take its number."""
        self.body[~self.mask] = 0
        body = self.body.copy()
        for cells, part, inner in _windows(self.mask):
            away, near = distance_transform_edt(~self.mask[part], return_indices=True)
            body[cells] = np.where(away <= NEAR, self.body[part][tuple(near)], 0)[inner]
        self.body = body

    def _find_pools(self, ground: Ground, n: int) -> int:
        """Parts the n waters of the map (body) into pools, and finds their levels; how many pools."""
        k, w = int(LEVEL_CELL / CELL), int(self.shape[1] * CELL / LEVEL_CELL)
        r, c = np.nonzero(self.body)
        height = ground.sample(*self._at(r, c))
        whole = self.body[r, c].astype(np.int64) * self._cells + (r // k) * w + c // k
        ok = np.isfinite(height)
        key, z = whole[ok], height[ok]
        order = np.lexsort((z, key))
        key, z = key[order], z[order]
        self._key, first, count = np.unique(key, return_index=True, return_counts=True)
        low = z[first + (count * LEVEL_SHARE) // 100]
        self.body[:] = 0
        if not len(low):
            return 0
        at, there = self._around(self._key, 1)
        rough = z[first + count // 2] - z[first + count // 10]
        of = self._key // self._cells
        cells = np.bincount(of, minlength=n + 1)
        usual = rough[np.lexsort((rough, of))][np.minimum(np.cumsum(cells) - cells + cells // 2, len(rough) - 1)]
        even = rough <= np.maximum(EVEN, 2 * usual[of])
        torrent = np.bincount(of, weights=rough <= EVEN, minlength=n + 1) < EVEN_SHARE * cells
        water = self._without_bars(even, ~self._standing_up(low), low, torrent)
        edges, pool = self._joined(water, low)
        # the two sides of a step that are joined elsewhere, by an arm round it, are parted halfway along that
        there &= water[:, None] & water[at] & (pool[at] == pool[:, None])
        above, below = (
            _steps_from((there & (way * (low[:, None] - low[at]) > LEVEL_STEP)).any(axis=1), edges) for way in (1, -1)
        )
        upper = above <= below
        same = upper[edges[0]] == upper[edges[1]]
        pool = _parts((edges[0][same], edges[1][same]), len(low))
        count = count * np.where(even, 1.0, UNEVEN)
        # what is no water, and a cell without a height: of the nearest pool of their water
        cells, of = np.unique(whole, return_inverse=True)
        spot = np.column_stack([cells // self._cells * 1e6, cells % self._cells // w, cells % w])
        known = cKDTree(spot[np.searchsorted(cells, self._key[water])])
        far, near = known.query(spot, distance_upper_bound=5e5, workers=-1)
        mine = np.where(np.isfinite(far), np.append(np.flatnonzero(water), 0)[near], -1)
        entry = mine[of]
        # beside a step, each part of a cell is of the pool whose level is nearest to its height
        at, there = self._around(self._key, 1)
        there &= water[at]
        some, last = np.where(there, pool[at], len(low)).min(axis=1), np.where(there, pool[at], -1).max(axis=1)
        step = some < last
        own = np.searchsorted(self._key, whole).clip(0, len(self._key) - 1)
        b = np.flatnonzero(ok & (self._key[own] == whole) & step[own])
        off = np.where(there[own[b]], np.abs(low[at[own[b]]] - height[b, None]), np.inf)
        entry[b] = at[own[b], off.argmin(axis=1)]
        on = entry >= 0
        _, pool[water] = np.unique(pool[water], return_inverse=True)
        self.body[r[on], c[on]] = pool[entry[on]] + 1
        self._even_out(pool[water] + 1, self._key[water] % self._cells, low[water], count[water])
        return int(pool[water].max()) + 1

    def _without_bars(self, even, clear, low, torrent) -> np.ndarray:
        """The even cells without the small parts beside a larger one: sandbanks and banks. What is far from all that is
        left stays, even or not."""
        of, water = self._key // self._cells, even & clear
        _, pool = self._joined(water, low)
        size = np.bincount(pool, weights=water, minlength=len(low))
        largest = np.zeros(len(torrent))
        np.maximum.at(largest, of, size[pool])
        kept = water & ((size[pool] >= POOL) | (size[pool] == largest[of]) | torrent[of])
        at, there = self._around(self._key, DECK)
        lost = ~(there & kept[at]).any(axis=1)
        return kept | clear & (there & lost[at]).any(axis=1)

    def _joined(self, water: np.ndarray, low: np.ndarray) -> tuple[tuple, np.ndarray]:
        """The cells of water with no step between them, in pairs, and which part each cell is of."""
        at, there = self._around(self._key, 1)
        there &= water[:, None] & water[at] & (np.abs(low[at] - low[:, None]) <= LEVEL_STEP)
        i, j = np.nonzero(there)
        edges = i, at[i, j]
        return edges, _parts(edges, len(low))

    def _standing_up(self, low: np.ndarray) -> np.ndarray:
        """The cells with lower water on two opposite sides, no more than 2 * DECK cells of them in a row: a bridge or an
        island."""
        up = np.zeros(len(low), dtype=bool)
        for way in ((0, 1), (1, 0), (1, 1), (1, -1)):
            near = []
            for sign in (1, -1):
                dr, dc = (sign * d * np.arange(1, 2 * DECK + 1) for d in way)
                at, there = self._beside_of(self._key, dr, dc)
                lower = there & (low[:, None] - low[at] > LEVEL_STEP)
                near.append(np.where(lower.any(axis=1), lower.argmax(axis=1), 2 * DECK))
            up |= near[0] + near[1] < 2 * DECK
        return up

    def _even_out(self, pool: np.ndarray, cell: np.ndarray, low: np.ndarray, count: np.ndarray) -> None:
        """The pools' levels (_key, _z) from the heights in their cells, one cell further out too: of the plane that fits
        the heights around best, so that the end of a sloping river is not drawn to its middle."""
        key = pool.astype(np.int64) * self._cells + cell
        order = np.argsort(key)
        self._key, low, count = key[order], low[order], count[order]
        h, w = (int(n * CELL / LEVEL_CELL) for n in self.shape)
        dr, dc = (v.ravel() for v in np.mgrid[-1:2, -1:2])
        r, c = self._key % self._cells // w, self._key % w
        rows, cols = r[:, None] + dr, c[:, None] + dc
        inside = (rows >= 0) & (rows < h) & (cols >= 0) & (cols < w)
        to = np.unique(((self._key // self._cells)[:, None] * self._cells + rows * w + cols)[inside])
        reach = int(2 * LEVEL_EVEN / LEVEL_CELL)
        dr, dc = (v.ravel().astype(float) for v in np.mgrid[-reach : reach + 1, -reach : reach + 1])
        far = np.exp(-(dr**2 + dc**2) / 2 / (LEVEL_EVEN / LEVEL_CELL) ** 2)
        by = np.column_stack([np.ones(len(dr)), dr, dc])
        out = np.zeros(len(to))
        for i in range(0, len(to), 20_000):
            at, there = self._around(to[i : i + 20_000], reach)
            weight, z = np.where(there, count[at] * far, 0.0), low[at]
            weight /= weight.sum(axis=1, keepdims=True)
            for _ in range(4):  # again without what is far off the plane: an arm that falls another way
                a = np.einsum("ij,jk,jl->ikl", weight, by, by, optimize=True) + np.diag([0.0, 0.05, 0.05])
                plane = np.linalg.solve(a, ((weight * z) @ by)[..., None])[..., 0]
                weight = np.where(np.abs(z - plane @ by.T) <= LEVEL_STEP / 2, weight, weight * 1e-3)
                weight /= weight.sum(axis=1, keepdims=True)
            fit = plane[:, 0]
            lowest, highest = (f(np.where(there, z, e), axis=1) for f, e in ((np.min, np.inf), (np.max, -np.inf)))
            out[i : i + 20_000] = np.clip(fit, lowest - LEVEL_STEP, highest + LEVEL_STEP)
        self._key, self._z = to, out

    def _around(self, key: np.ndarray, reach: int) -> tuple[np.ndarray, np.ndarray]:
        """_entry() for the cells within `reach` of each of these, of the same water."""
        return self._beside_of(key, *(v.ravel() for v in np.mgrid[-reach : reach + 1, -reach : reach + 1]))

    def _beside_of(self, key: np.ndarray, dr, dc) -> tuple[np.ndarray, np.ndarray]:
        w = int(self.shape[1] * CELL / LEVEL_CELL)
        return self._entry(key // self._cells, key % self._cells // w, key % w, dr, dc)

    def _entry(self, body, row, col, dr, dc) -> tuple[np.ndarray, np.ndarray]:
        """Where in _key these waters have the cells dr, dc from row, col, and whether they do."""
        h, w = (int(n * CELL / LEVEL_CELL) for n in self.shape)
        rows, cols = row[:, None] + dr, col[:, None] + dc
        inside = (rows >= 0) & (rows < h) & (cols >= 0) & (cols < w)
        key = np.where(inside, body[:, None].astype(np.int64) * self._cells + rows * w + cols, -1)
        at = np.searchsorted(self._key, key).clip(0, max(len(self._key) - 1, 0))
        return at, (self._key[at] == key if len(self._key) else np.zeros(key.shape, dtype=bool))

    def _meet_the_sea(self, inland: np.ndarray, flat: np.ndarray) -> None:
        """A river has the sea's level where it runs into it, if there is no more than a step between them."""
        mouths = np.unique(self.body[inland & binary_dilation(self.sea)])
        k = int(LEVEL_CELL / CELL)
        h, w = self.shape[0] // k, self.shape[1] // k
        level = np.where(self.sea, flat[self.body], -np.inf).reshape(h, k, w, k).max(axis=(1, 3))
        level = maximum_filter(level, size=3, mode="nearest").ravel()[self._key % self._cells]
        on = np.isin(self._key // self._cells, mouths) & (np.abs(level - self._z) <= LEVEL_STEP)
        self._z[on] = level[on]

    @property
    def _cells(self) -> int:
        return int(self.shape[0] * self.shape[1] * (CELL / LEVEL_CELL) ** 2)

    def _cell(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        r = np.floor((self.y1 - y) / CELL).astype(int).clip(0, self.shape[0] - 1)
        return r, np.floor((x - self.x0) / CELL).astype(int).clip(0, self.shape[1] - 1)

    def level_at(self, x, y, body=None) -> np.ndarray:
        """The level there of the water `body`, or of the one there or nearest (nan: none near)."""
        x, y = np.asarray(x, float), np.asarray(y, float)
        body = self.body[self._cell(x, y)] if body is None else np.broadcast_to(body, x.shape)
        out = np.where(body > 0, self._flat[body], np.nan)
        at = np.nonzero((body > 0) & np.isnan(out))
        if not len(at[0]):
            return out
        b, rows, cols = body[at], (self.y1 - y[at]) / LEVEL_CELL - 0.5, (x[at] - self.x0) / LEVEL_CELL - 0.5
        r, c = np.floor(rows).astype(int), np.floor(cols).astype(int)
        fr, fc = rows - r, cols - c
        entry, there = self._entry(b, r, c, np.array([0, 0, 1, 1]), np.array([0, 1, 0, 1]))
        share = np.column_stack([(1 - fr) * (1 - fc), (1 - fr) * fc, fr * (1 - fc), fr * fc]) * there
        total = share.sum(axis=1)
        z = (self._z[entry] * share).sum(axis=1) / np.maximum(total, 1e-9)
        for i in np.unique(b[total < 1e-3]):  # no height near: its nearest one
            lost = np.flatnonzero((total < 1e-3) & (b == i))
            a, e = np.searchsorted(self._key, [i * self._cells, (i + 1) * self._cells])
            w = self.shape[1] * CELL / LEVEL_CELL
            known = np.column_stack(divmod(self._key[a:e] % self._cells, int(w)))
            z[lost] = self._z[a + cKDTree(known).query(np.column_stack([rows[lost], cols[lost]]))[1]]
        out[at] = z
        return out

    def may_have_surface(self, r, c) -> np.ndarray:
        """Whether these cells (with a level) may have the surface: clear of the road or well under it, and on the ground."""
        x, y = self._at(r, c)
        _, k = self._line.query(np.column_stack([x, y]), k=32, distance_upper_bound=self._beside, workers=-1)
        lowest = np.append(self._line_z, np.inf)[k].min(axis=1)  # of all that pass there
        ok = np.isinf(lowest)
        level = self.level_at(x, y)
        ok[~ok] = level[~ok] < lowest[~ok] - UNDER_ROAD
        beside = np.flatnonzero(~self.mask[r, c])  # where the ground falls away, behind a dam, it would hang in the air
        ok[beside] &= ~(level[beside] - self._ground.sample(x[beside], y[beside]) > LEVEL_STEP)
        return ok

    def covers(self, x, y, z) -> np.ndarray:
        """Whether there is water there, and the ground (z) is no island's."""
        x, y = np.asarray(x, float), np.asarray(y, float)
        return self.mask[self._cell(x, y)] & _under(np.asarray(z, float), self.level_at(x, y))

    @property
    def area_m2(self) -> float:
        return float(self.mask.sum()) * CELL**2


class WateredGround:
    """The ground with the water's bed, depth_m under its level from SHORE m off the shore."""

    def __init__(self, ground: Ground, water: Water, depth_m: float):
        self.ground, self.water = ground, water
        self._off = np.full(water.shape, -FAR, dtype=np.float32)  # m from the shore, < 0 on land
        for cells, part, inner in _windows(water.mask):
            self._off[cells] = _shore_distance(water.mask[part])[inner]
        self.depth = depth_m

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.ground.bounds

    @property
    def res(self) -> float:
        return self.ground.res

    def sample(self, x, y) -> np.ndarray:
        z = np.array(self.ground.sample(x, y), dtype=float)
        x, y = np.broadcast_to(np.asarray(x, float), z.shape), np.broadcast_to(np.asarray(y, float), z.shape)
        rows, cols = (self.water.y1 - y) / CELL - 0.5, (x - self.water.x0) / CELL - 0.5
        off = map_coordinates(self._off, [rows, cols], order=1, mode="constant", cval=-FAR)
        on = off > -BANK[1]
        if on.any():
            level, d = self.water.level_at(x[on], y[on]), off[on]
            t = np.clip(d / SHORE, 0.0, 1.0)
            bed = level - self.depth * t * (2 - t)
            under = _under(z[on], level)
            bank = np.maximum(z[on], level + np.minimum(-d * BANK[0], BANK[2]))
            bank = np.where(level - z[on] > LEVEL_STEP, z[on], bank)  # below a dam, not beside the lake
            z[on] = np.where(d < 0, bank, np.where(under, np.fmin(z[on], bed), z[on]))
        return z

    def sunk(self, x, y) -> np.ndarray:
        """How far (m) the bed is under the terrain model's ground there: 0 off the water."""
        down = np.asarray(self.ground.sample(x, y), dtype=float) - self.sample(x, y)
        return np.where(down > 0, down, 0.0)


def _parts(edges, n: int) -> np.ndarray:
    """Which connected part each of n cells is of."""
    return connected_components(coo_matrix((np.ones(len(edges[0])), edges), shape=(n, n)))[1]


def _steps_from(start: np.ndarray, edges) -> np.ndarray:
    """How many cells each one is from the nearest of `start`, along the edges (inf: not joined to any)."""
    out = np.where(start, 0.0, np.inf)
    graph = coo_matrix((np.ones(len(edges[0]), dtype=np.int32), edges), shape=(len(start),) * 2).tocsr()
    seen, new, n = start.copy(), start, 0
    while new.any():
        n += 1
        new = (graph @ new.astype(np.int32) > 0) & ~seen
        out[new] = n
        seen |= new
    return out


def _windows(mask: np.ndarray):
    """The map's parts with water within NEAR cells, at most 1024 cells a side: a part's cells, those with NEAR more round
    it, and where the first are among the second."""
    rows, cols = np.nonzero(mask.any(axis=1))[0], np.nonzero(mask.any(axis=0))[0]
    if not len(rows):
        return
    step = 1024
    for a in range(max(0, rows[0] - NEAR), min(mask.shape[0], rows[-1] + 1 + NEAR), step):
        for b in range(max(0, cols[0] - NEAR), min(mask.shape[1], cols[-1] + 1 + NEAR), step):
            ra, ca = max(0, a - NEAR), max(0, b - NEAR)
            part = np.s_[ra : a + step + NEAR, ca : b + step + NEAR]
            if mask[part].any():
                h, w = min(step, mask.shape[0] - a), min(step, mask.shape[1] - b)
                yield np.s_[a : a + h, b : b + w], part, np.s_[a - ra : a - ra + h, b - ca : b - ca + w]


def _under(z: np.ndarray, level: np.ndarray) -> np.ndarray:
    """Whether the ground is under the water: no island or sandbank; so where the terrain model has nothing."""
    return ~(z - level >= DRY)


def flat_level(z: np.ndarray, other: float = SEA_LEVEL) -> float:
    """The height (m) that most of the ground has, `other` where no height stands out (FLAT)."""
    z = z[np.isfinite(z)]
    if not len(z):
        return other
    step, n = np.unique(np.round(z / STEP), return_counts=True)
    return float(step[n.argmax()] * STEP) if n.max() >= FLAT * len(z) else other


def _shore_distance(mask: np.ndarray) -> np.ndarray:
    """m from the shore, above 0 on water and below it on land, even along a shore the cells make steps of."""
    if mask.all():
        return np.full(mask.shape, FAR)
    d = np.where(mask, distance_transform_edt(mask) - 0.5, 0.5 - distance_transform_edt(~mask)) * CELL
    return gaussian_filter(np.clip(d, -FAR, FAR), 1.5)


def _squares(mask: np.ndarray, size: int) -> list[tuple[int, int, int]]:
    """A square map covered by squares as large as they fit, `size` cells at most: (row, column, size) in cells."""
    out, left = [], mask.copy()
    while size >= 1:
        n = mask.shape[0] // size
        blocks = left.reshape(n, size, n, size)
        for r, c in np.argwhere(blocks.all(axis=(1, 3))):
            out.append((r * size, c * size, size))
            left[r * size : (r + 1) * size, c * size : (c + 1) * size] = False
        size //= 2
    return out


def _falls(water: Water, where: np.ndarray, drawn: np.ndarray, here) -> tuple | None:
    """The water's face where a pool (`where`) is above the next one (`drawn`), in the cells `here` of the map: its points ((3, n) E, N, height)
    and triangles, seen from below the step; None without any."""
    out = []
    h, w = water.shape
    r, c = (v.ravel() for v in np.mgrid[here])
    for dr, dc, ends in (
        (0, 1, ((1, 1), (0, 1))),
        (0, -1, ((0, 0), (1, 0))),
        (1, 0, ((1, 0), (1, 1))),
        (-1, 0, ((0, 1), (0, 0))),
    ):
        r2, c2 = r + dr, c + dc
        ok = (r2 >= 0) & (r2 < h) & (c2 >= 0) & (c2 < w)
        a, b = (r[ok], c[ok]), (r2[ok], c2[ok])
        on = where[a] & drawn[b] & water.mask[a] & water.mask[b] & (water.body[a] != water.body[b])
        a, b = (a[0][on], a[1][on]), water.body[b][on]
        at = [(water.x0 + (a[1] + q) * CELL, water.y1 - (a[0] + p) * CELL) for p, q in ends]
        top, foot = ([water.level_at(x, y, of) for x, y in at] for of in (water.body[a], b))
        on = (top[0] - foot[0]) + (top[1] - foot[1]) > 0.02
        if on.any():
            corners = [(*at[i], z[i]) for i, z in ((0, top), (0, foot), (1, foot), (1, top))]
            out.append(np.array([[v[on] for v in p] for p in corners]))  # corner, axis, face
    if not out:
        return None
    faces = np.concatenate(out, axis=2)
    n = faces.shape[2]
    quad = np.arange(4 * n).reshape(4, n)
    return faces.transpose(1, 0, 2).reshape(3, -1), np.vstack([quad[[0, 1, 2]].T, quad[[0, 2, 3]].T])


def build_objects(water: Water, origin: tuple[float, float], look: str, far=None) -> tuple[dict | None, dict]:
    """The IR `objects` block of the water's surface, and its meshes (ir_objects' frame); (None, {}) without any. It goes
    on under the shore, as far as the ground beside it is raised. far: far_sea.FarSea, drawn as one more mesh, or None."""
    wide = int(BANK[1] / CELL)
    sea, inland = water.sea, water.mask & ~water.sea
    if sea.any():
        sea = binary_dilation(sea, iterations=wide) & ~inland & np.kron(water.blocks, BLOCK)
    if inland.any():
        inland = binary_dilation(inland, iterations=wide) & ~sea
    r, c = np.nonzero(inland | sea)
    out = ~water.may_have_surface(r, c)
    sea[r[out], c[out]] = inland[r[out], c[out]] = False
    parts = {"river": inland, "sea": sea} if look == "auto" else {look: inland | sea}
    k = int(SQUARE / CELL)
    templates, meshes, instances = {}, {}, []

    def add(
        kind: str, part: np.ndarray, x0: float, y1: float, cell: float, largest: int, level_at, at=None, falls=None
    ) -> None:
        """The surface of the part's waters (their numbers, 0 none), its corner at x0, y1; placed at its middle, or at
        `at`. falls: _falls()."""
        material, repeat = LOOKS[kind]
        q = np.array([(*s, b) for b in np.unique(part[part > 0]) for s in _squares(part == b, largest)])
        corners = q[:, None, :2] + q[:, 2, None, None] * np.array([(0, 0), (1, 0), (1, 1), (0, 1)])
        corners = np.dstack([corners, np.repeat(q[:, 3:], 4, axis=1)])
        grid, tri = np.unique(corners.reshape(-1, 3), axis=0, return_inverse=True)
        tri = tri.reshape(-1, 4)
        x, y = x0 + grid[:, 1] * cell, y1 - grid[:, 0] * cell
        z = level_at(x, y, grid[:, 2])
        e, n = at or (x0 + len(part) * cell / 2, y1 - len(part) * cell / 2)
        tri = np.vstack([tri[:, [0, 1, 2]], tri[:, [0, 2, 3]]])
        if falls is not None:
            (fx, fy, fz), ft = falls
            tri = np.vstack([tri, ft + len(x)])
            x, y, z = np.r_[x, fx], np.r_[y, fy], np.r_[z, fz]
        h = float(z.mean())
        name = f"{TEMPLATE}{len(meshes)}"
        pos = np.column_stack([x - e, z - h, n - y])
        up = np.tile([0.0, 1.0, 0.0], (len(pos), 1))
        uv = np.column_stack([x - water.x0, water.y1 - y]) / repeat
        meshes[name] = (pos, up, tri, MAP_MATERIAL, uv)
        templates[name] = {**template(name, "acr-map-generator water", [], decor=True), "acr_material": material}
        place = [round(e - origin[0], 3), round(h, 3), round(origin[1] - n, 3)]
        instances.append(
            {
                "id": name,
                "template": name,
                "kind": "basic",
                "tag": None,
                "transform": {"position": place, "rotation": [0, 0, 0, 1], "scale": [1.0] * 3, "matrix": None},
            }
        )

    for kind, where in parts.items():
        for r0 in range(0, water.shape[0], k):
            for c0 in range(0, water.shape[1], k):
                here = np.s_[r0 : r0 + k, c0 : c0 + k]
                part = np.where(where[here], water.body[here], 0)
                if part.any():
                    corner = water.x0 + c0 * CELL, water.y1 - r0 * CELL
                    falls = _falls(water, where, inland | sea, here)
                    add(kind, part, *corner, CELL, int(COARSEST / CELL), water.level_at, falls=falls)
    if far is not None and far.surface.any():
        # placed by the road: the builder leaves out what is placed outside the level it builds in
        kind = "sea" if look == "auto" else look
        surface = far.surface.astype(np.int32)
        add(kind, surface, far.x0, far.y1, LEVEL_CELL, 32, lambda x, y, _: np.full(len(x), far.level), water.middle)
    if not meshes:
        return None, {}
    n = sum(len(m[2]) for m in meshes.values())
    return {
        "templates": templates,
        "instances": instances,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "sources": {"producer": "acr-map-generator water"},
        "render": {"file": "render/objects.glb", "prototypes": len(meshes), "triangles": n},
    }, meshes
