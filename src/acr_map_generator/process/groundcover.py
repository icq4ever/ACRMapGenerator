"""Where the ground beside the route is sealed, unsealed or built on: a class per CELL m, from the provider of kind
"groundcover" that serves the stage (core/registry.GroundCoverProvider), out to BAND m from the route.

Read by process/pavements.py (a pavement is sealed ground behind a kerb) and process/ground_classes.py (what a town's
ground is, which a map of fields and forests leaves without a class).

The tiles are kept in <stage>/build/groundcover/<provider>/, so a line moved asks for the new ones only. As the land use,
it is an extra: a server that does not answer stops neither a Fetch nor a build; the tiles that did not come are named in
the index and the manifest (`missing`), and the next Fetch asks for them again.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

from ..core import manifest, registry
from ..core.files import read_line, write_atomic
from ..core.stage import Stage
from .landuse import tiles_near

CELL = 0.5  # m
TILE = 256.0  # m
BAND = 80.0  # m either side of the route
AT_ONCE = 4  # requests at a time
BLOCK = 2  # tiles a side in one request, cut up here (IGN's server takes twice as long for all of them with 4)
GIVE_UP = 2  # requests failed in a row: the server is down


def failed(area) -> list | None:
    """The tiles the server did not give at the last Fetch, or None."""
    return (manifest.load(area)["layers"].get("groundcover") or {}).get("missing")


def fetch_groundcover(stage: Stage) -> Path:
    area = stage.area
    route = manifest.layer_path(area, "reach")
    if route is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    provider = registry.select("groundcover", area)
    folder = area.kind_dir("groundcover") / provider.info.id
    folder.mkdir(parents=True, exist_ok=True)
    tiles = tiles_near(read_line(route)[:, :2], TILE, BAND)
    name = lambda t: f"cover_{t[0]}_{t[1]}.npz"  # noqa: E731
    todo = [t for t in tiles if not (folder / name(t)).is_file()]
    print(f"  groundcover: {len(tiles)} tiles ({len(todo)} to download) from {provider.info.id}")

    blocks: dict[tuple[int, int], list] = {}
    for t in todo:
        blocks.setdefault((t[0] // BLOCK, t[1] // BLOCK), []).append(t)
    side, cells = BLOCK * TILE, round(TILE / CELL)

    def get(block):
        (bx, by), inside = block
        box = (bx * side, by * side, (bx + 1) * side, (by + 1) * side)
        try:
            grid = provider.fetch_classes(box, BLOCK * cells, area.crs)
        except (requests.RequestException, OSError, ValueError) as e:
            return e
        for t in inside:
            row, col = (BLOCK - 1 - t[1] % BLOCK) * cells, t[0] % BLOCK * cells  # north up
            part = folder / (name(t) + ".part")
            with part.open("wb") as f:
                np.savez_compressed(f, cover=grid[row : row + cells, col : col + cells])
            part.replace(folder / name(t))
        return None

    why, failed_so = None, 0
    asked = list(blocks.items())
    with ThreadPoolExecutor(AT_ONCE) as pool:
        # few at first: each could wait long for a server that is down
        for some in [asked[:GIVE_UP]] + [asked[i : i + AT_ONCE] for i in range(GIVE_UP, len(asked), AT_ONCE)]:
            for e in pool.map(get, some):
                why, failed_so = (e, failed_so + 1) if e is not None else (why, 0)
            if failed_so >= GIVE_UP:
                break
    missing = [list(t) for t in tiles if not (folder / name(t)).is_file()]
    if missing:
        print(
            f"  groundcover: WARNING: {provider.info.id} failed ({type(why).__name__}): {len(missing)} of {len(tiles)} "
            "tiles missing. The rest goes on; the next Fetch asks for them again."
        )
    index = folder / "index.json"
    files = [{"file": name(t), "ix": t[0], "iy": t[1]} for t in tiles if [*t] not in missing]
    write_atomic(index, json.dumps({"cell_m": CELL, "tile_m": TILE, "tiles": files, "missing": missing}, indent=1))
    manifest.record(area, provider, index, extra={"missing": missing} if missing else {})
    return index


class GroundCover:
    """The classes at points (at: E, N -> uint8, 0 where nothing is known)."""

    def __init__(self, index: Path):
        self._folder = index.parent
        meta = json.loads(index.read_text(encoding="utf-8"))
        self._cell, self._tile = meta["cell_m"], meta["tile_m"]
        self._files = {(t["ix"], t["iy"]): t["file"] for t in meta["tiles"]}
        self._read: dict[tuple[int, int], np.ndarray] = {}

    def tile(self, ix: int, iy: int) -> np.ndarray | None:
        """A tile's grid, north up, or None where there is none."""
        if (ix, iy) not in self._files:
            return None
        if (ix, iy) not in self._read:
            with np.load(self._folder / self._files[ix, iy]) as f:
                self._read[ix, iy] = f["cover"]
        return self._read[ix, iy]

    def at(self, x, y) -> np.ndarray:
        return self._look(x, y)[0]

    def known(self, x, y) -> np.ndarray:
        """Whether there is a tile at the points."""
        return self._look(x, y)[1]

    def _look(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        out, known = np.zeros(x.shape, np.uint8), np.zeros(x.shape, bool)
        ix, iy = np.floor(x / self._tile).astype(int), np.floor(y / self._tile).astype(int)
        for i, j in np.unique(np.column_stack([ix.ravel(), iy.ravel()]), axis=0).tolist():
            grid = self.tile(i, j)
            if grid is None:
                continue
            k = (ix == i) & (iy == j)
            col = ((x[k] - i * self._tile) / self._cell).astype(int)
            row = (((j + 1) * self._tile - y[k]) / self._cell).astype(int)
            out[k] = grid[np.minimum(row, grid.shape[0] - 1), np.minimum(col, grid.shape[1] - 1)]
            known[k] = True
        return out, known


def load(area) -> GroundCover | None:
    """The stage's ground cover as fetched, or None: no provider serves it, or nothing was fetched yet."""
    try:
        registry.select("groundcover", area)
    except LookupError:
        return None
    index = manifest.layer_path(area, "groundcover")
    return GroundCover(index) if index is not None and index.exists() else None
