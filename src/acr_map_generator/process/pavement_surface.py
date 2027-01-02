"""What a pavement is made of (core.stage.PAVEMENT_SURFACES), told from above: the ground cover says whether the ground
behind the kerb is sealed, gravel or grass (process/groundcover.py), the aerial photo which of the sealed ones is the
nearest in colour.

A photo shows a colour, not a material, and it changes with the hour and the edition. So a pavement's is taken against
the road's just beside it, both the median over the whole pavement: one car or shadow does not count. Points under trees
(the canopy height) and in deep shadow are left out; a pavement with less than SEEN_M m left to see takes the surface of the
nearest one on its side, else on the other.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..core.registry import BUILT, SEALED, UNSEALED

STEP = 0.5  # m between the points along a pavement
ACROSS_M = (0.4, 0.6, 0.8)  # ... and behind its kerb: the narrowest pavement has them too
ROAD_M = (0.6, 0.9, 1.2)  # the road's, before the kerb
TREE_M = 2.0  # m: what stands higher hides the ground
SHADOW = 60.0  # of 255: darker than this on the photo is shadow
SEEN_M = 3.0
# a sealed one's colour against the road's: (how much lighter, how much more red than blue), of 255
TONES = {"asphalt": (0.0, 0.0), "beige": (28.0, 14.0), "slabs": (34.0, 0.0)}
WARMTH = 2.0  # what a difference in tint counts against one in brightness: the light changes that less
GREEN = 14.0  # 2 G - R - B of 255 over this is grass, where no ground cover says
DEFAULT = "asphalt"


class Photo:
    """The colours of the aerial photo's finest pictures: at(x, y) -> (n, 3) of 255, NaN where there is none."""

    def __init__(self, index: Path):
        meta = json.loads(index.read_text(encoding="utf-8"))
        name = meta["tiers"][0]["name"]
        self._folder = index.parent
        self._tiles = [t for t in meta["tiles"] if t["tier"] == name]

    def at(self, x, y) -> np.ndarray:
        from PIL import Image

        out = np.full((len(x), 3), np.nan, np.float32)
        for t in self._tiles:
            west, south, east, north = t["bounds"]
            k = np.flatnonzero((x >= west) & (x < east) & (y > south) & (y <= north))
            if not len(k):
                continue
            with Image.open(self._folder / t["file"]) as im:
                rgb = np.asarray(im.convert("RGB"))
            h, w = rgb.shape[:2]
            row = ((north - y[k]) / (north - south) * h).astype(int)
            col = ((x[k] - west) / (east - west) * w).astype(int)
            out[k] = rgb[np.clip(row, 0, h - 1), np.clip(col, 0, w - 1)]
        out[(out == 0).all(axis=1)] = np.nan  # beyond the photo
        return out


class Trees:
    """The height of what stands on the ground (the canopy layer): at(x, y) -> m, 0 where it is not known."""

    def __init__(self, index: Path):
        meta = json.loads(index.read_text(encoding="utf-8"))
        self._folder, self._size = index.parent, meta["tile_m"]
        self._files = {(t["ix"], t["iy"]): t["file"] for t in meta["tiles"]}

    def at(self, x, y) -> np.ndarray:
        import rasterio

        out = np.zeros(len(x))
        ix, iy = np.floor(x / self._size).astype(int), np.floor(y / self._size).astype(int)
        for i, j in np.unique(np.column_stack([ix, iy]), axis=0).tolist():
            if (i, j) not in self._files:
                continue
            k = np.flatnonzero((ix == i) & (iy == j))
            with rasterio.open(self._folder / self._files[i, j]) as d:
                z, b = d.read(1, masked=True).filled(0.0), d.bounds
            row = ((b.top - y[k]) / (b.top - b.bottom) * z.shape[0]).astype(int)
            col = ((x[k] - b.left) / (b.right - b.left) * z.shape[1]).astype(int)
            out[k] = z[np.clip(row, 0, z.shape[0] - 1), np.clip(col, 0, z.shape[1] - 1)]
        return np.nan_to_num(out)


def nearest_tone(ground: np.ndarray, road: np.ndarray) -> str:
    """The sealed surface nearest in colour: ground, road (3,) of 255, the medians of a pavement and the road beside it."""
    lighter = float(ground.mean() - road.mean())
    warmer = float((ground[0] - ground[2]) - (road[0] - road[2]))
    return min(TONES, key=lambda k: np.hypot(lighter - TONES[k][0], WARMTH * (warmer - TONES[k][1])))


def _surface(kind: np.ndarray | None, high: np.ndarray, ground: np.ndarray, road: np.ndarray) -> str | None:
    """One pavement's surface, or None where too little of it is seen. Per point: the ground cover's class (kind; None:
    not known here), the height of what stands there and the photo's colour, on the pavement and on the road (NaN: none)."""
    lit = lambda rgb: np.nan_to_num(rgb.mean(axis=1), nan=0.0) >= SHADOW  # noqa: E731
    enough = SEEN_M / STEP * len(ACROSS_M)
    seen = high <= TREE_M
    if kind is not None:
        seen &= kind != BUILT  # a roof's edge over it
        if seen.sum() < enough:
            return None
        share = {name: (kind[seen] == code).mean() for name, code in (("sealed", SEALED), ("gravel", UNSEALED))}
        share["grass"] = 1.0 - sum(share.values())
        most = max(share, key=share.get)
        if most != "sealed":
            return most
    seen &= lit(ground)
    beside = lit(road)
    if seen.sum() < enough or beside.sum() < enough:
        return None
    colour = np.median(ground[seen], axis=0)
    if kind is None and 2 * colour[1] - colour[0] - colour[2] > GREEN:
        return "grass"
    return nearest_tone(colour, np.median(road[beside], axis=0))


def choose(sides: dict[str, list], place, cover, photo: Photo | None, trees: Trees | None) -> None:
    """Sets the surface of every pavement (process/pavements.Run) of both sides. place(side, m along, m from the centre
    line) -> (x, y); cover: groundcover.GroundCover or None."""
    runs, spots, roads, sizes = [], [], [], []
    for name, found in sides.items():
        for r in found:
            s = np.arange(r.from_m, r.to_m, STEP)
            kerb = np.interp(s, r.s, r.kerb_m)
            for into, off in ((spots, np.array(ACROSS_M)), (roads, -np.array(ROAD_M))):
                into.append(place(name, np.repeat(s, len(off)), (kerb[:, None] + off).ravel()))
            runs.append((name, r))
            sizes.append(len(s) * len(ACROSS_M))
    if not runs:
        return
    x, y = np.vstack(spots).T
    none = np.full((len(x), 3), np.nan)
    kind = cover.at(x, y) if cover is not None else None
    known = cover.known(x, y) if cover is not None else np.zeros(len(x), bool)
    high = trees.at(x, y) if trees is not None else np.zeros(len(x))
    ground = photo.at(x, y) if photo is not None else none
    road = photo.at(*np.vstack(roads).T) if photo is not None else none
    told, start = [], 0
    for size in sizes:
        k = slice(start, start + size)
        told.append(_surface(kind[k] if known[k].all() else None, high[k], ground[k], road[k]))
        start += size
    sure = [(name, r, t) for (name, r), t in zip(runs, told) if t is not None]
    for (name, r), t in zip(runs, told):
        if t is None and sure:
            apart = lambda q: max(q.from_m - r.to_m, r.from_m - q.to_m, 0.0)  # noqa: B023, E731
            t = min(sure, key=lambda k: (k[0] != name, apart(k[1])))[2]  # noqa: B023
        r.surface = t or DEFAULT
