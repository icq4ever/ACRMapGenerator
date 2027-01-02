"""The sea beyond the corridor, as far as the distant scenery goes (export/vista.py): the terrain models have nothing
there, or the water's surface, which would be drawn as land.

It is what lies low or has no height, in one piece with the sea the shore lines tell of, and is on no land they tell of.
What stands alone in it under the highest tides, without a shore line, is the sea as it was on another day. The distant
ground is put down under it. A stage may have it and no sea within its corridor."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import binary_dilation, label

from ..core.raster import Ground
from .water import CELL, LEVEL_CELL, Water, flat_level

LOW = 1.0  # m above the sea's level: what is under it far away, seen on another day of another tide
TIDE = 8.0  # m above the sea's level, the highest tides
TOLD = 1500.0  # m from a shore line: where it tells the sea from the land
UNDER = 5.0  # m, the distant ground under the sea's level
SHORE = 2  # cells the surface goes on under the land
LARGEST = 32  # cells, a square's side


def _with(where: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """The pieces of `where` that have one of the seeds in them."""
    pieces, n = label(where)
    has = np.zeros(n + 1, dtype=bool)
    has[pieces[seeds]] = True
    has[0] = False
    return has[pieces]


class FarSea:
    """The sea on a map of LEVEL_CELL m over the distant ground's bounds: `wet`, `surface` (without what water.Water
    has), from the corner x0, y1."""

    def __init__(self, water: Water, far: Ground):
        size, k = LEVEL_CELL * LARGEST, int(LEVEL_CELL / CELL)
        west, south, east, north = far.bounds
        left, up = np.ceil((water.x0 - west) / size), np.ceil((north - water.y1) / size)
        self.x0, self.y1 = water.x0 - left * size, water.y1 + up * size
        n = int(max(np.ceil((east - self.x0) / size), np.ceil((self.y1 - south) / size))) * LARGEST
        r, c = (v.ravel() for v in np.mgrid[0:n, 0:n])
        p = np.column_stack([self.x0 + (c + 0.5) * LEVEL_CELL, self.y1 - (r + 0.5) * LEVEL_CELL])
        z = far.sample(p[:, 0], p[:, 1])
        side = water.shore.side(p, TOLD)
        told = np.flatnonzero(side)
        on_sea = side[told] > 0
        self.level = water.sea_level if water.sea.any() else flat_level(z[told[on_sea]])
        low = ~(z >= self.level + LOW)
        low[told[~on_sea]] = False
        known = np.zeros(n * n, dtype=bool)
        known[told[on_sea]] = low[told[on_sea]]
        land = np.zeros(n * n, dtype=bool)
        land[told[~on_sea]] = True
        land |= z >= self.level + TIDE
        low, known, land = (v.reshape(n, n) for v in (low, known, land))
        beside = np.zeros((n, n), dtype=bool)
        seen = np.zeros((n, n), dtype=bool)
        h, w = water.blocks.shape
        r0, c0 = int(up) * LARGEST, int(left) * LARGEST
        here = np.s_[r0 : min(r0 + h, n), c0 : min(c0 + w, n)]
        wet = water.sea.reshape(h, k, w, k).any(axis=(1, 3))
        cut = np.s_[: here[0].stop - r0, : here[1].stop - c0]
        beside[here], seen[here] = water.blocks[cut], wet[cut]
        self.wet = _with(np.where(beside, seen, low), np.where(beside, seen, known))
        if self.wet.any():
            self.wet = ~_with(~self.wet, land | beside)
        self.surface = binary_dilation(self.wet, iterations=SHORE) & ~beside

    def lowered(self, x, y, z) -> np.ndarray:
        """The distant ground's heights, under the sea where it is."""
        n = len(self.wet)
        r = np.floor((self.y1 - np.asarray(y)) / LEVEL_CELL).astype(int)
        c = np.floor((np.asarray(x) - self.x0) / LEVEL_CELL).astype(int)
        on = (r >= 0) & (r < n) & (c >= 0) & (c < n)
        on[on] = self.wet[r[on], c[on]]
        return np.where(on, self.level - UNDER, z)
