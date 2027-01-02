"""The land cover map of the Stage IR (render/land_cover/, schema land_cover/1): what the ground beside the road is, a class
per cell (core/land_cover.CLASSES, but FLOOR's), from the ground_classes step (process/ground_classes.py). With [native_ground]
land_cover the builder draws each class in its own game texture (builder/docs/stage-ir.md, "land_cover").

One grid over the collision mesh, in the IR's frame as the ground bake: x = easting - origin, z = origin - northing,
so the first row is the north edge (min_z). Two things are changed on the way: the cells beside the drawn road have no
class, so a field does not start on the verge (the builder has nothing else that keeps it off there; sealed and unsealed
ground goes up to the road), and an area too
small to be drawn goes to what is around it.

No folder where there is no map: no source serves the stage, its server did not answer, or nothing of it is near.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from ..core import manifest, registry
from ..core.area import Area
from ..core.files import beside

SCHEMA = "land_cover/1"
FLOOR = {"forest_broadleaf": "forest"}  # a class -> the one whose ground it is drawn with
UP_TO_ROAD = ("sealed", "unsealed")  # but these: a street's side has no grass between them and the road
ROAD_M = 2.0  # m from the drawn road (side roads too) without a class
MIN_M2 = 30.0  # an area smaller than this goes to its surroundings
SAMPLE_M = 0.5  # m between the points that stand for a road triangle: the distance to it is out by under 2 cm


def _road_points(pos: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """(x, z) points on the road's triangles, their corners and edges too, SAMPLE_M apart or closer."""
    p = pos[tri][:, :, [0, 2]]
    side = np.linalg.norm(p - np.roll(p, 1, axis=1), axis=2).max(axis=1)
    parts = np.maximum(np.ceil(side / SAMPLE_M).astype(int), 1)
    out = []
    for n in np.unique(parts):  # the triangles cut alike together
        i, j = (a.ravel() for a in np.mgrid[0 : n + 1, 0 : n + 1])
        keep = i + j <= n
        w = np.column_stack([n - i - j, i, j])[keep] / n
        out.append(np.einsum("kc,tcd->tkd", w, p[parts == n]).reshape(-1, 2))
    return np.vstack(out) if out else np.zeros((0, 2))


def _near(points: np.ndarray, shape: tuple[int, int], cell: float, reach: float) -> np.ndarray:
    """The cells whose middle lies within `reach` m of a point; points: (x, z) from the grid's corner."""
    out = np.zeros(shape, dtype=bool)
    col, row = np.floor(points / cell).astype(int).T
    r = int(np.ceil(reach / cell)) + 1
    for dr in range(-r, r + 1):
        for dc in range(-r, r + 1):
            y, x = row + dr, col + dc
            at = (y >= 0) & (y < shape[0]) & (x >= 0) & (x < shape[1])
            at &= np.hypot((x + 0.5) * cell - points[:, 0], (y + 0.5) * cell - points[:, 1]) <= reach
            out[y[at], x[at]] = True
    return out


def _up_to_road(town: np.ndarray, beside: np.ndarray, cell: float) -> np.ndarray:
    """The cells of UP_TO_ROAD beside the road that go on further out: the others are the road itself, a little wider or
    beside where it is drawn."""
    further = ndi.binary_opening(town & ~beside, np.ones((3, 3)))
    near = ndi.binary_dilation(further, np.ones((3, 3)), iterations=int(np.ceil(ROAD_M / cell)) + 1)
    return town & near


def _drop_small(grid: np.ndarray, cells: float) -> np.ndarray:
    """The grid with every area of one class (none is a class here too) under `cells` cells given to what is around it,
    each cell to the nearest."""
    small = np.zeros(grid.shape, dtype=bool)
    for c in np.unique(grid):
        areas, n = ndi.label(grid == c)
        few = np.bincount(areas.ravel(), minlength=n + 1) < cells
        few[0] = False  # the other classes
        small |= few[areas]
    out = np.pad(grid, 1)  # a rim, never taken from, so every cell has its four neighbours
    todo = np.flatnonzero(np.pad(small, 1))
    flat, done = out.ravel(), np.pad(~small, 1).ravel()  # flat: a view, the grid is filled through it
    wide = out.shape[1]
    while len(todo):  # a ring of cells at a time, from outside in
        value, found = np.zeros(len(todo), grid.dtype), np.zeros(len(todo), dtype=bool)
        for step in (-wide, wide, -1, 1):
            other = todo + step
            take = ~found & done[other]
            value[take] = flat[other[take]]
            found |= take
        if not found.any():  # nothing but small areas
            break
        flat[todo[found]] = value[found]
        done[todo[found]] = True
        todo = todo[~found]
    return out[1:-1, 1:-1]


def _read(index: Path, meta: dict, west: int, north: int, shape: tuple[int, int]) -> np.ndarray:
    """The ground_classes tiles on one grid: its corner at cell (west, north) of the CRS's own, 0 where no tile is."""
    import rasterio

    grid = np.zeros(shape, np.uint8)
    n = round(meta["tile_m"] / meta["cell_m"])
    for t in meta["tiles"]:
        col, row = t["ix"] * n - west, north - (t["iy"] + 1) * n
        c0, c1, r0, r1 = max(col, 0), min(col + n, shape[1]), max(row, 0), min(row + n, shape[0])
        if c0 >= c1 or r0 >= r1:
            continue
        with rasterio.open(beside(index.parent, t["file"])) as d:
            grid[r0:r1, c0:c1] = d.read(1)[r0 - row : r1 - row, c0 - col : c1 - col]
    return grid


def _index(area: Area) -> Path | None:
    """The ground_classes step's index.json; None where no source serves the stage (what an earlier line or source left
    is not this stage's) or the step made nothing."""
    try:
        registry.select("landuse", area)
    except LookupError:
        return None
    return manifest.layer_path(area, "ground_classes")


def class_lookup(area: Area):
    """classes(points (n, 2), in the area's CRS) -> the class of the ground at each (its name; "" for none or off the
    map), from the ground_classes tiles; None where there is no map."""
    index = _index(area)
    if index is None:
        return None
    meta = json.loads(index.read_text(encoding="utf-8"))
    files = {(t["ix"], t["iy"]): beside(index.parent, t["file"]) for t in meta["tiles"]}
    if not files:
        return None
    import rasterio

    names, size, cell = np.array(meta["classes"]), float(meta["tile_m"]), float(meta["cell_m"])
    read = {}

    def classes(points: np.ndarray) -> np.ndarray:
        p = np.asarray(points, float).reshape(-1, 2)
        out = np.zeros(len(p), np.uint8)
        tiles, which = np.unique(np.floor(p / size).astype(np.int64), axis=0, return_inverse=True)
        which = which.ravel()
        for k, (ix, iy) in enumerate(tiles.tolist()):
            if (ix, iy) not in files:
                continue
            if (ix, iy) not in read:
                with rasterio.open(files[ix, iy]) as d:
                    read[ix, iy] = d.read(1)
            grid, at = read[ix, iy], which == k
            col = ((p[at, 0] - ix * size) / cell).astype(int)
            row = (((iy + 1) * size - p[at, 1]) / cell).astype(int)
            out[at] = grid[np.clip(row, 0, grid.shape[0] - 1), np.clip(col, 0, grid.shape[1] - 1)]
        return names[out]

    return classes


def write_land_cover(area: Area, out: Path, ox: float, oy: float, pos: np.ndarray, road: np.ndarray) -> dict | None:
    """Writes out/render/land_cover/ over the collision mesh: pos its (n, 3) positions in the IR's frame, road the
    triangles of its road. Returns the stage.json summary, or None where there is no map (nothing written then)."""
    index = _index(area)
    if index is None:
        return None
    meta = json.loads(index.read_text(encoding="utf-8"))
    if not meta["tiles"]:
        return None
    cell = float(meta["cell_m"])
    lo, hi = pos.min(axis=0), pos.max(axis=0)
    west, east = int(np.floor((ox + lo[0]) / cell)), int(np.ceil((ox + hi[0]) / cell))
    south, north = int(np.floor((oy - hi[2]) / cell)), int(np.ceil((oy - lo[2]) / cell))
    min_x, min_z = west * cell - ox, oy - north * cell
    grid = _read(index, meta, west, north, (north - south, east - west))
    # the game has one floor for the woods that are not of conifers
    names = [n for n in meta["classes"] if n not in FLOOR]
    grid = np.array([names.index(FLOOR.get(n, n)) for n in meta["classes"]], np.uint8)[grid]
    beside = _near(_road_points(pos, road) - (min_x, min_z), grid.shape, cell, ROAD_M)
    beside &= ~_up_to_road(np.isin(grid, [names.index(n) for n in UP_TO_ROAD if n in names]), beside, cell)
    grid[beside] = 0
    grid = _drop_small(grid, MIN_M2 / cell**2)
    grid[beside] = 0  # a short piece of road among the small areas
    if not grid.any():
        return None
    layer = manifest.load(area)["layers"]["landuse"]
    folder = out / "render" / "land_cover"
    folder.mkdir(parents=True, exist_ok=True)
    data = gzip.compress(grid.tobytes(), 9, mtime=0)  # no time in it: the same map, the same file
    (folder / "cover.u8.gz").write_bytes(data)
    m = {
        "schema": SCHEMA,
        "grid": "cover.u8.gz",
        "width": grid.shape[1],
        "height": grid.shape[0],
        "cell_m": cell,
        "min_x": min_x,
        "min_z": min_z,
        "classes": names,
        "source": {"provider": layer["provider"], "title": layer["title"], "attribution": layer["attribution"]},
    }
    (folder / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    cells = np.bincount(grid.ravel(), minlength=len(names))
    by = {name: round(int(n) * cell * cell) for name, n in zip(names, cells) if name and n}
    print(f"  land cover: {', '.join(f'{k} {v / 10000:.1f} ha' for k, v in by.items())} ({len(data) / 1024:.0f} KB)")
    return {"manifest": "render/land_cover/manifest.json", "source": layer["provider"], "area_m2": by}
