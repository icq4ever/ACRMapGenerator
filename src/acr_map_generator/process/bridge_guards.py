"""How high what stands at a bridge's edges is, and whether it is a wall, measured in the point cloud.

Per bridge and side, along the deck: its outer edge is the last strip with points at the road's height; near it, the
strip where points stand up most of the way is the guard. Its height is over what is just inside it, a pavement or the
road. A wall gives back far more points from its top than an open railing does, and over a wider top."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

CELL = 2.0  # m along the bridge: the pieces that are counted
SHORTEST_M = 10.0  # a bridge
DECK = (-0.35, 0.45)  # m from the road's height: a deck's points, its pavement included
STANDS = (0.4, 2.2)  # m above the road: a guard's points
INSIDE = (0.3, 1.0)  # m inside the guard: what it stands on
EDGE_SHARE, GUARD_SHARE = 0.55, 0.5  # of the bridge's length where the deck's edge, and the guard, are seen
EVEN_M = 0.18  # m between the quarter points of its height along the bridge: more is not one guard
HEIGHTS = (0.5, 1.5)  # m: others are a screen, a girder, or not the guard
# a wall: points on its top per m of bridge, against those per m² of the deck beside it, how wide the top is, and how high
WALL_TOP, WALL_WIDE_M, WALL_MOST_M = 0.33, 0.31, 1.0


class Guard(NamedTuple):
    from_m: float
    to_m: float
    height_m: float
    wall: bool
    out_m: float = 0.0  # from the middle of the road to the middle of it


def measure(s: np.ndarray, out: np.ndarray, z: np.ndarray, from_m: float, to_m: float) -> Guard | None:
    """The guard of one side of a bridge. Points: s m along the road, out m from its middle towards that side, z m above
    the road's height there. None where none is made out."""
    k = (s >= from_m) & (s <= to_m) & (out > 0)
    s, out, z = s[k], out[k], z[k]
    at = ((s - from_m) // CELL).astype(int)
    pieces = len(np.unique(at))
    if to_m - from_m < SHORTEST_M or pieces < 0.6 * (to_m - from_m) / CELL:
        return None

    def share(m: np.ndarray) -> float:
        return len(np.unique(at[m])) / pieces

    deck = (z > DECK[0]) & (z < DECK[1])
    edge, missing = None, 0
    for a in np.arange(1.5, 13.0, 0.25):
        if share(deck & (out >= a) & (out < a + 0.25)) >= EDGE_SHARE:
            edge, missing = a + 0.25, 0
        elif edge is not None and (missing := missing + 1) == 3:
            break
    if edge is None:
        return None
    up = (z > STANDS[0]) & (z < STANDS[1])
    strips = [(up & (out >= a) & (out < a + 0.3), a + 0.15) for a in np.arange(edge - 1.6, edge + 0.6, 0.1)]
    seen, middle = max(strips, key=lambda x: share(x[0]))
    beside = (out > middle - INSIDE[1]) & (out < middle - INSIDE[0]) & (np.abs(z) < 0.5)
    if share(seen) < GUARD_SHARE or beside.sum() < 10:
        return None
    foot = np.median(z[beside])
    tops = np.array([z[seen & (at == i)].max() for i in np.unique(at[seen])]) - foot
    low, height, high = np.percentile(tops, [25, 60, 75])
    if high - low > EVEN_M or not HEIGHTS[0] <= height <= HEIGHTS[1]:
        return None
    length = pieces * CELL
    density = (beside & (np.abs(z - foot) < 0.15)).sum() / ((INSIDE[1] - INSIDE[0]) * length)
    top = (np.abs(out - middle) < 0.45) & (z - foot > height - 0.15) & (z - foot < height + 0.1)
    wide = np.ptp(np.percentile(out[top], [10, 90])) if top.sum() > 5 else 0.0
    wall = top.sum() / length >= WALL_TOP * density and wide >= WALL_WIDE_M and height < WALL_MOST_M
    return Guard(float(from_m), float(to_m), round(float(height), 2), bool(wall), round(float(middle), 2))
