"""The relief of the rocky slopes near the road ([rock_slopes] relief): the LiDAR's even face broken up as rock is.

The shape is made of lumps of three sizes (LUMPS), each a facet of its own depth and tilt, rounded where they meet, found
in space and not in plan: a steep face has them as wide as high. How far in or out of the face it goes grows with the
face's height, up to the relief's DEPTH. None within ROAD_CLEAR of the road's edge (the verge and its ditches), all of it
from ROAD_FULL m on, and none again past REACH m; it runs out towards the edge of the rock.

refine: the mesh's triangles on the rock split until their sides are short enough to show it, the sooner the nearer the
road. shape: its points moved in or out of the face, less where a triangle would hang over. The mesh is what the car
touches too, so the rock is as solid as it looks.
ReliefGround: the ground for what stands on it (the plants, the loose rocks): the mesh's own height once it has it."""

from __future__ import annotations

from itertools import count

import numpy as np

from ..core.raster import Ground
from ..process.rock_slopes import ROAD_CLEAR, Cells, on_cores
from .rock_edge import sides, split

# how deep it goes across the face, in or out: (m at the most, share of the face's height at the most), and how wide its
# lumps are for LUMPS: deeper ones as narrow would only be cut back, as they would hang over
DEPTH = {"none": None, "low": (0.7, 0.09, 0.8), "normal": (1.3, 0.16, 1.0), "high": (2.0, 0.25, 1.6)}
LUMPS = ((8.0, 0.4, 40.0), (3.2, 0.35, 40.0), (1.6, 0.25, 20.0))  # (m across, share of the depth, how sharp they meet)
TILT = 3.0  # how much of a lump's depth is its tilt
ROAD_FULL = 3.5  # m from the road's edge where the relief is whole
FADE_OUT, REACH = 35.0, 50.0  # m from the road's edge: whole up to the first, none from the second
# how much of the ground round a point is rock: no relief at the first (the rock's edge), all of it from the second
INSIDE = (0.5, 0.85)
BLUR = 0.5  # m (sigma): how it runs out at the rock's edge; a hole in the rock narrower than this is bridged
SLOPE_STEP = 0.75  # m either side: the slope the relief stands across
SIDE = (0.6, 0.02)  # m: the mesh's longest side on it by the road, and how much longer for each m from its edge
SIDE_PLAN = 0.3  # m in plan: none is split shorter, however steep
ROUNDS = 4  # of splitting, each halving the sides too long
LESS, LESS_TIMES = 0.8, 24  # a triangle's corners moved so much less, so often, until it does not hang over; then not
UPRIGHT = 0.06  # the least of a triangle's area seen from above: 3 degrees off a wall
SQUARE = 0.35  # m: the squares the moved triangles are kept by, to find the one over a point
CHUNK = 10_000  # points worked out at a time, on each core
SALT = 5000  # of its random numbers


def _hash(ix: np.ndarray, iy: np.ndarray, iz: np.ndarray, salt: int) -> np.ndarray:
    """64 random bits for each lattice point."""
    h = ix.astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)
    h ^= iy.astype(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)
    h ^= iz.astype(np.uint64) * np.uint64(0x165667B19E3779F9)
    h ^= np.uint64(salt * 0x27D4EB2F165667C5 & 0xFFFFFFFFFFFFFFFF)
    for shift, mul in ((30, 0xBF58476D1CE4E5B9), (27, 0x94D049BB133111EB)):  # splitmix64's mixing
        h = (h ^ (h >> np.uint64(shift))) * np.uint64(mul)
    return h ^ (h >> np.uint64(31))


def lumps(p: np.ndarray, size: float, sharp: float, seed: int) -> np.ndarray:
    """The shape of lumps `size` m across at points p (n, 3), about -1 to 1: each lump round a point of its own, one in
    each cube of that size, with a depth and a tilt; between lumps the nearer one counts the more (sharp)."""
    q = p / size
    base = np.floor(q)
    top, low = np.zeros(len(q)), np.zeros(len(q))
    corner = base.astype(np.int64)
    mask = np.uint64(0x3FF)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                h = _hash(corner[:, 0] + dx, corner[:, 1] + dy, corner[:, 2] + dz, seed)
                r = [((h >> np.uint64(10 * k)) & mask).astype(np.float64) / 1023.0 for k in range(6)]
                off = [q[:, a] - base[:, a] - d - r[a] for a, d in enumerate((dx, dy, dz))]
                w = np.exp(-sharp * (off[0] ** 2 + off[1] ** 2 + off[2] ** 2))
                depth = 2 * r[3] - 1
                tilt = (2 * r[4] - 1) * off[0] + (2 * r[5] - 1) * off[1] + (r[3] + r[4] - 1) * off[2]
                top += w * (depth + TILT * tilt)
                low += w
    return top / low


def _counted(n: np.ndarray) -> np.ndarray:
    """0, 1, ... n - 1 for each n, one after another."""
    return np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)


def _ease(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


class ReliefGround:
    """The ground with the rock's relief: sample(e, n) as the raster's, by the mesh that was shaped last. ground: the one
    without it, as the mesh is first drawn; rock: the stage's process.rock_slopes.RockGround, whose seed and relief it
    takes."""

    def __init__(self, ground: Ground, rock):
        self.raw, self.rock = ground, rock
        self._mesh = None  # (stand_on)
        most = DEPTH[rock.cfg.relief]
        faces = {k: f for k, f in rock.faces.items() if len(f.row) and float(f.edge_m.min()) < REACH}
        says = rock.says
        solid = {k: (says[k] == 2).astype(np.float32) for k in faces}
        tall = {k: self._heights(f) * solid[k] for k, f in faces.items()}

        made = zip(faces, on_cores(lambda key: self._depth(key, solid, tall, most), faces), strict=True)
        # how deep it goes at points (E, N), m across the face
        self.depth = Cells({k: d for k, d in made if d is not None}, rock.slopes.tile_m, rock.slopes.res)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.raw.bounds

    @property
    def res(self) -> float:
        return self.raw.res

    @staticmethod
    def _heights(faces) -> np.ndarray:
        out = np.zeros(faces.shape, np.float32)
        out[faces.row, faces.col] = faces.height
        return out

    def _depth(self, key, solid: dict, tall: dict, most: tuple) -> np.ndarray | None:
        """A tile's cells and one more all round: the relief's depth there (m across the face); None without any."""
        res, tile_m = self.rock.slopes.res, self.rock.slopes.tile_m
        rock, height = (self.rock.blurred(g, key, BLUR) for g in (solid, tall))
        row, col = np.nonzero(rock > INSIDE[0])
        if not len(row):
            return None
        share, height = rock[row, col], height[row, col]
        x = key[0] * tile_m + (col - 0.5) * res
        y = (key[1] + 1) * tile_m - (row - 0.5) * res
        edge = self.rock.slopes.edge(np.column_stack([x, y]))
        d = np.minimum(most[0], most[1] * height / share) * _ease((share - INSIDE[0]) / (INSIDE[1] - INSIDE[0]))
        d *= _ease((edge - ROAD_CLEAR) / (ROAD_FULL - ROAD_CLEAR)) * _ease((REACH - edge) / (REACH - FADE_OUT))
        # what comes out of the face never comes that near the road (a cell and a half less: the depth is
        # drawn between the cells)
        d = np.clip(d, 0.0, np.maximum(edge - ROAD_CLEAR - 1.5 * res, 0.0))
        if not d.any():
            return None
        out = np.zeros(rock.shape, np.float32)
        out[row, col] = d
        return out

    def stand_on(self, p: np.ndarray, tri: np.ndarray) -> None:
        """The mesh's triangles the relief has moved: p their points (E, N, height)."""
        self._mesh = p[tri] if len(tri) else None
        if self._mesh is None:
            return
        low, high = (np.floor(f(self._mesh[:, :, :2], axis=1) / SQUARE).astype(np.int64) for f in (np.min, np.max))
        self._corner, wide = low.min(axis=0), high - low + 1
        self._across = int(high[:, 1].max() - self._corner[1]) + 2
        which = np.repeat(np.arange(len(tri)), wide.prod(axis=1))  # a triangle once for each square it may touch
        step = _counted(wide.prod(axis=1))
        at = low[which] + np.column_stack([step // wide[which, 1], step % wide[which, 1]]) - self._corner
        square = at[:, 0] * self._across + at[:, 1]
        order = np.argsort(square, kind="stable")
        self._square, self._which = square[order], which[order]

    def sample(self, x, y) -> np.ndarray:
        """The height of the ground as the mesh has it: the moved triangle over a point, else the ground as it was."""
        z = np.array(self.raw.sample(x, y), dtype=np.float64)
        if self._mesh is None:
            return z
        flat = z.reshape(-1)
        q = np.column_stack([np.broadcast_to(np.asarray(a, float), z.shape).reshape(-1) for a in (x, y)])
        k = np.flatnonzero(np.isfinite(q).all(axis=1))
        at = np.floor(q[k] / SQUARE).astype(np.int64) - self._corner
        inside = (at >= 0).all(axis=1) & (at[:, 1] < self._across)
        k, square = k[inside], (at[:, 0] * self._across + at[:, 1])[inside]
        first, end = (np.searchsorted(self._square, square, side) for side in ("left", "right"))
        of = np.repeat(k, end - first)  # a point once for each triangle of its square
        t = self._mesh[self._which[np.repeat(first, end - first) + _counted(end - first)]]
        u, v, w = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0], q[of] - t[:, 0, :2]
        area = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
        area[area == 0] = np.nan  # (none: no point is on it)
        f = (w[:, 0] * v[:, 1] - w[:, 1] * v[:, 0]) / area
        g = (u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) / area
        on = (f >= -1e-6) & (g >= -1e-6) & (f + g <= 1 + 1e-6)  # one at most: no triangle hangs over another
        flat[of[on]] = (t[:, 0, 2] + f * u[:, 2] + g * v[:, 2])[on]
        return z

    def way_out(self, p: np.ndarray) -> np.ndarray:
        """The way straight out of the face at its points p (n, 3: E, N, height), unit vectors."""
        (e, n, _), h, z = p.T, SLOPE_STEP, self.raw.sample
        east = np.nan_to_num(z(e + h, n) - z(e - h, n)) / (2 * h)
        north = np.nan_to_num(z(e, n + h) - z(e, n - h)) / (2 * h)
        return np.column_stack([-east, -north, np.ones(len(p))]) / np.sqrt(1 + east**2 + north**2)[:, None]

    def out(self, p: np.ndarray, depth: np.ndarray) -> np.ndarray:
        """How far (m) the relief comes out of the face at its points p; in: less than 0."""
        seed, wide = SALT + 16 * self.rock.cfg.seed, DEPTH[self.rock.cfg.relief][2]

        def part(q: np.ndarray) -> np.ndarray:
            return sum(share * lumps(q, size * wide, sharp, seed + i) for i, (size, share, sharp) in enumerate(LUMPS))

        parts = on_cores(part, np.array_split(p, len(p) // CHUNK + 1))
        return depth * np.clip(np.concatenate(parts), -1.0, 1.0)


def refine(pos: np.ndarray, tri: np.ndarray, rest: np.ndarray, ground: ReliefGround, to_proj):
    """The plain terrain's triangles split where the relief is, until it shows: (the positions with the new points after
    them, the triangles). pos, tri, rest: as rock_edge.cut's; to_proj: stage (X, Y) -> working CRS (E, N)."""
    done = []
    fixed = np.zeros(len(pos), bool)
    fixed[rest] = True
    for _ in range(ROUNDS):
        a, b, which = sides(tri, len(pos))
        step = pos[b] - pos[a]
        plan, length = np.hypot(step[:, 0], step[:, 1]), np.linalg.norm(step, axis=1)
        k = np.flatnonzero((length > SIDE[0]) & (plan > 2 * SIDE_PLAN) & ~(fixed[a] & fixed[b]))
        mid = (pos[a[k]] + pos[b[k]]) / 2
        e, n = to_proj(mid[:, 0], mid[:, 1])
        on = ground.depth(e, n) > 0
        k, mid, e, n = k[on], mid[on], e[on], n[on]
        edge = ground.rock.slopes.edge(np.column_stack([e, n])) if len(k) else np.zeros(0)
        long = length[k] > SIDE[0] + SIDE[1] * edge
        k, mid = k[long], mid[long]
        if not len(k):
            break
        mid[:, 2] = ground.raw.sample(e[long], n[long])
        point = np.full(len(a), -1)
        point[k] = len(pos) + np.arange(len(k))
        part = (point[which] >= 0).any(axis=1)
        done.append(tri[~part])  # (a triangle left whole now has no side that will be split later)
        pos, tri = np.vstack([pos, mid]), split(tri[part], point[which[part]])
        fixed = np.r_[fixed, np.zeros(len(k), bool)]
    return pos, np.vstack([*done, tri])


def _plan(q: np.ndarray) -> np.ndarray:
    """Twice the area in plan of triangles (m, 3 corners, 3), signed by the way they turn."""
    a, b = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    return a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]


def shape(pos: np.ndarray, tri: np.ndarray, rest: np.ndarray, ground: ReliefGround, to_proj) -> np.ndarray:
    """The mesh's positions with the relief. pos: (n, 3) stage frame, a point on the edge of two tiles there twice; tri:
    the plain terrain's triangles (m, 3); rest: the corners of the others, left where they are. No triangle comes to
    hang over (the builder turns what faces down): where one would, its corners are moved less."""
    e, n = to_proj(pos[:, 0], pos[:, 1])
    depth = ground.depth(e, n)
    k = np.flatnonzero(depth > 0)
    if not len(k):
        ground.stand_on(np.zeros((0, 3)), tri[:0])
        return pos
    # a point that is there twice is moved once, so its two stay together
    plan = np.round(pos[k, :2] * 1000).astype(np.int64)
    _, first, same = np.unique(plan[:, 0] * 2**32 + plan[:, 1], return_index=True, return_inverse=True)
    still = np.zeros(len(pos), bool)
    still[rest] = True
    much = np.ones(len(first))
    much[same[still[k]]] = 0.0  # (in either tile)
    p = np.column_stack([e[k], n[k], pos[k, 2]])[first]
    move = ground.way_out(p) * ground.out(p, depth[k][first])[:, None] * [1, -1, 1]  # stage frame: Y south
    which = np.full(len(pos), -1)
    which[k] = same
    t = tri[(which[tri] >= 0).any(axis=1)]
    corners, plan = which[t], _plan(pos[t])
    turn, least = np.sign(plan), abs(plan) / 2  # (one that is as steep already may stay so)
    out = pos.copy()
    out[k] = pos[k] + move[same] * much[same][:, None]
    look = np.arange(len(t))  # the triangles to look at: all, then those whose corners have just been moved
    for go in count():  # (it ends: past LESS_TIMES each round leaves some corner where it was)
        q = out[t[look]]
        area = np.linalg.norm(np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]), axis=1)
        over = np.unique(corners[look][turn[look] * _plan(q) < np.minimum(UPRIGHT * area, least[look])])
        over = over[over >= 0]
        over = over[much[over] > 0]
        if not len(over):
            break
        much[over] = much[over] * LESS if go < LESS_TIMES else 0.0
        moved = np.zeros(len(much) + 1, bool)  # (the last one: the corners that never move, -1)
        moved[over] = True
        here = np.flatnonzero(moved[same])
        out[k[here]] = pos[k[here]] + move[same[here]] * much[same[here]][:, None]
        look = np.flatnonzero(moved[corners].any(axis=1))
    ground.stand_on(np.column_stack([*to_proj(out[:, 0], out[:, 1]), out[:, 2]]), t)
    return out
