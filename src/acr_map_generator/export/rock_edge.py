"""The edge of the rock in the terrain mesh ([rock_slopes], process/rock_slopes.py).

A triangle of the ground is drawn with one texture, so rock given out triangle by triangle ends in spikes as big as the
mesh is there (1 m beside the road, 4 or 8 m from 60 m out). Here the triangles across the rock's edge are cut along
it. First the big ones are split at the middle of their sides, and any that a strip of rock crosses between two corners;
then each side with rock at one end only is cut where the rock ends.

The ground keeps its shape: every new point is on a side that was there, so what the car drives on is the same surface.
The triangles either side of a side, in two tiles even, get the same point on it."""

from __future__ import annotations

import numpy as np

LONG = 3.0  # m: a side longer than this across the rock's edge is split at its middle before it is cut
HALVINGS = 6  # how often a side is halved to find the rock's edge on it: to 1/64 of it
END = 0.15  # no cut nearer than this share of a side to its ends: no slivers


def sides(tri: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The triangles' sides, each once: its two ends, and for each triangle which side follows each corner. n: the
    number of points."""
    a, b = tri.astype(np.int64), np.roll(tri, -1, axis=1).astype(np.int64)  # both ends go in one number: 64 bits
    side, which = np.unique((np.minimum(a, b) * n + np.maximum(a, b)).ravel(), return_inverse=True)
    return side // n, side % n, which.reshape(-1, 3)


def split(tri: np.ndarray, mid: np.ndarray) -> np.ndarray:
    """The triangles (m, 3) split at the points on their sides (m, 3; the side after each corner, -1: none). The parts
    of one triangle wind as it does."""
    has = mid >= 0
    count = has.sum(axis=1)
    # each turned to one of the few cases: its one point on the first side; its two on the first and the last
    turn = np.where(count == 1, np.argmax(has, axis=1), (np.argmin(has, axis=1) + 2) % 3)
    k = (turn[:, None] + np.arange(3)) % 3
    (a, b, c), (p, q, r) = np.take_along_axis(tri, k, axis=1).T, np.take_along_axis(mid, k, axis=1).T
    cases = (
        (0, ((a, b, c),)),
        (1, ((a, p, c), (p, b, c))),
        (2, ((a, p, r), (p, b, c), (p, c, r))),
        (3, ((a, p, r), (p, b, q), (r, q, c), (p, q, r))),
    )
    return np.vstack([np.column_stack(part)[count == n] for n, parts in cases for part in parts])


def cut(pos: np.ndarray, tri: np.ndarray, rest: np.ndarray, at) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The plain terrain's triangles (m, 3), cut along the rock's edge: (the positions with the new points after them,
    the triangles, which of them are rock). pos: a tile's (n, 3); rest: the corners of the tile's other triangles
    (road, verge), never rock, so no side they share is cut; at: (X, Y) of the mesh -> bool, rock there."""
    fixed = np.zeros(len(pos), bool)
    fixed[rest] = True
    rock = np.zeros(len(pos), bool)
    k = np.unique(tri)
    k = k[~fixed[k]]
    rock[k] = at(pos[k, 0], pos[k, 1])

    a, b, which = sides(tri, len(pos))
    free = np.flatnonzero(~(fixed[a] & fixed[b]))
    middle = (pos[a[free]] + pos[b[free]]) / 2
    on = np.asarray(at(middle[:, 0], middle[:, 1]), bool)
    ends = rock[a[free]], rock[b[free]]
    length = np.hypot(*(pos[b[free], :2] - pos[a[free], :2]).T)
    through = np.where(ends[0] == ends[1], on != ends[0], length > LONG)
    point = np.full(len(a), -1)
    point[free[through]] = len(pos) + np.arange(through.sum())
    pos, rock = np.vstack([pos, middle[through]]), np.r_[rock, on[through]]
    part = (point[which] >= 0).any(axis=1) | (rock[tri].any(axis=1) & ~rock[tri].all(axis=1))
    done, tri = tri[~part], split(tri[part], point[which[part]])
    if not len(tri):
        return pos, done, rock[done].all(axis=1)

    a, b, which = sides(tri, len(pos))
    across = np.flatnonzero(rock[a] != rock[b])
    a, b = a[across], b[across]
    a, b = pos[np.where(rock[a], a, b)], pos[np.where(rock[a], b, a)]  # from the rock to the ground
    lo, hi = np.zeros(len(across)), np.ones(len(across))
    for _ in range(HALVINGS):
        half = (lo + hi) / 2
        p = a[:, :2] + (b - a)[:, :2] * half[:, None]
        on = at(p[:, 0], p[:, 1])
        lo, hi = np.where(on, half, lo), np.where(on, hi, half)
    point = np.full(int(which.max()) + 1, -1)
    point[across] = len(pos) + np.arange(len(across))
    # a part's corners are on one side of the edge or on it
    ground = np.r_[~rock, np.zeros(len(across), bool)]
    pos = np.vstack([pos, a + (b - a) * np.clip((lo + hi) / 2, END, 1 - END)[:, None]])
    tri = np.vstack([done, split(tri, point[which])])
    return pos, tri, ~ground[tri].any(axis=1)
