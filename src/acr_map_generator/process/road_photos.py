"""The aerial photos the painted lines are read in (process/road_paint.py): the source's own RES m per pixel, along the
route and its side roads, where a source that sharp covers the stage.

The ground's imagery (process/imagery.py) is 25 cm per pixel and hundreds of metres wide; a painted line is 10 to 15 cm
across, less than one pixel of the photo itself, and shows only at that size. Tiles are kept as JPEG under
<stage>/build/road_photos/<provider>/, whose index.json lists those the road needs; which are there, the folder tells. A server that fails stops nothing: what is there is used, the
rules' lines are drawn where it is not, and the next Fetch asks again.
"""

from __future__ import annotations

import io
import json
import math
import random
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates

from ..core import manifest, registry
from ..core.files import write_atomic
from ..core.stage import Stage
from ..job import check_cancelled
from ..sources.ign import TERRITORIES
from .imagery import Tier, squares_near

RES = 0.2  # m per pixel asked for: what the search's thresholds are set on
MAX_RES = 0.25  # m per pixel of the source: lines do not show in a coarser one
READ = tuple(
    "ign_bdortho" + t.suffix for t in TERRITORIES
)  # the sources whose country's paint the search knows: France's white lines, by their own beats
GIVE_UP = 3  # tiles failed in a row: the server is down
PATIENCE = 300.0  # s spent on tiles that failed, all together
ROUTE_BAND = 40.0  # m either side of the route
SIDE_BAND = 12.0  # m either side of a side road
TIER = Tier("road", RES, 1024, 4, ROUTE_BAND)
HELD = 24  # decoded tiles kept in memory


def source(stage: Stage):
    """The imagery provider of the stage when lines can be read in its photos, else None."""
    return source_of(stage.area)


def source_of(area):
    try:
        provider = registry.select("imagery", area)
    except LookupError:
        return None
    return provider if provider.info.id in READ and 0 < provider.info.res <= MAX_RES else None


def served(line) -> bool:
    """Whether lines can be read in photos where a road is, before its stage has a file: line [(lon, lat, ...)]."""
    if not len(line):
        return False
    lon, lat = ((min(q[k] for q in line) + max(q[k] for q in line)) / 2 for k in (0, 1))
    return any(p.info.id in READ and p.info.contains(lon, lat) for p in registry.providers("imagery"))


def wanted(stage: Stage) -> bool:
    """Whether the stage's painted lines are read in photos ([road_lines] from_photos, a source that can be read)."""
    lines = stage.config.road_lines
    return lines.enabled and lines.from_photos and source(stage) is not None


def fetch(stage: Stage) -> Path:
    from .junctions import _guide, side_road_lines

    area, provider = stage.area, source(stage)
    out = area.kind_dir("road_photos") / provider.info.id
    out.mkdir(parents=True, exist_ok=True)
    squares = squares_near(_guide(area)[:, :2], TIER, ROUTE_BAND)
    for line in side_road_lines(stage):
        squares |= squares_near(line, TIER, SIDE_BAND)
    index = out / "index.json"
    if set(_wanted_tiles(area)[1]) != squares:
        # a Fetch cancelled from here on leaves another road's list: the step is then to run again, whatever the road
        m = manifest.load(area)
        if m.get("steps", {}).pop("road_photos", None):
            manifest.save(area, m)
    write_atomic(index, json.dumps({"crs": area.crs, "wanted": sorted(squares)}))
    manifest.record(area, provider, index, kind="road_photos")
    todo = sorted(squares - set(tiles(area)))
    # neighbours together, so that a server that gives out leaves one hole and not many; from another place each time, so
    # that tiles that always fail do not keep the same others waiting
    first = random.randrange(len(todo)) if todo else 0
    todo = todo[first:] + todo[:first]
    print(f"  road photos: {len(squares)} tiles ({len(todo)} to download) from {provider.info.id}")
    in_a_row, lost = 0, 0.0
    for n, (i, j) in enumerate(todo, 1):
        name = TIER.file(i, j)
        part = out / (name + ".part")
        check_cancelled()
        t0 = time.monotonic()
        try:
            got = provider.fetch_jpeg(TIER.bounds(i, j), TIER.px, area.crs)
            Image.open(io.BytesIO(got)).load()  # one cut short is a failure too
            part.write_bytes(got)
        except Exception as e:  # noqa: BLE001 - whatever the server's failure, the build goes on
            print(f"  road photos: WARNING: {provider.info.id} failed ({e}): the lines there are placed by the rules")
            in_a_row, lost = in_a_row + 1, lost + time.monotonic() - t0
            if in_a_row == GIVE_UP or lost > PATIENCE:
                break
            continue
        in_a_row = 0
        part.replace(out / name)
        if n % 20 == 0 or n == len(todo):
            print(f"    {n}/{len(todo)}")
    return index


def _wanted_tiles(area) -> tuple[Path | None, list[tuple[int, int]]]:
    """(the photos' folder, the tiles the road needs)."""
    folder, wanted = _listed(area)
    return folder, wanted or []


def _listed(area) -> tuple[Path | None, list[tuple[int, int]] | None]:
    """(the photos' folder, the tiles in its list; None when the list does not read)."""
    index = manifest.layer_path(area, "road_photos")
    if index is None or not index.exists():
        return None, []
    try:
        wanted = json.loads(index.read_text(encoding="utf-8")).get("wanted", [])
    except ValueError:
        return index.parent, None
    return index.parent, [tuple(k) for k in wanted]


def tiles(area) -> list[tuple[int, int]]:
    """Those of them that are there."""
    folder, wanted = _wanted_tiles(area)
    files = {f.name for f in folder.iterdir()} if folder else set()
    return [k for k in wanted if TIER.file(*k) in files]


def failed(area) -> dict | None:
    """What the next Fetch is to ask for again, since the server failed or the list of tiles does not read: {"failed": the
    provider's id, "missing": tiles not there, at least one}; else None."""
    wanted = _listed(area)[1]
    missing = 1 if wanted is None else len(wanted) - len(tiles(area))
    return {"failed": manifest.made_by(area, "road_photos"), "missing": missing} if missing else None


class Photos:
    """The tiles as one picture, read at any point (E, N); NaN where there is none."""

    def __init__(self, folder: Path, there) -> None:
        self._files = {(i, j): folder / TIER.file(i, j) for i, j in there}
        self._held: OrderedDict = OrderedDict()

    @classmethod
    def of(cls, stage: Stage) -> Photos | None:
        there = tiles(stage.area)
        return cls(_wanted_tiles(stage.area)[0], there) if there else None

    def _tile(self, key) -> np.ndarray | None:
        got = self._held.get(key)
        if got is None:
            file = self._files.get(key)
            if file is None:
                return None
            got = np.asarray(Image.open(io.BytesIO(file.read_bytes())).convert("RGB"))
            self._held[key] = got
            while len(self._held) > HELD:
                self._held.popitem(last=False)
        return got

    def has(self, p: np.ndarray, around: float = 0.0) -> np.ndarray:
        """Whether there is a photo of each point p (n, 2) and of the ground `around` m about it."""
        out = np.ones(len(p), bool)
        for corner in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
            square = np.floor((p + around * np.array(corner)) / TIER.step).astype(np.int64)
            out &= np.array([tuple(k) in self._files for k in square.tolist()], bool)
        return out

    def rgb(self, p: np.ndarray) -> np.ndarray:
        """(..., 3) at the points p (..., 2), bilinear."""
        p = np.asarray(p, float)
        out = np.full((*p.shape[:-1], 3), np.nan, np.float32)
        square = np.floor(p / TIER.step).astype(np.int64)
        lo, hi = square.reshape(-1, 2).min(0), square.reshape(-1, 2).max(0)
        for i in range(lo[0], hi[0] + 1):
            for j in range(lo[1], hi[1] + 1):
                here = (square[..., 0] == i) & (square[..., 1] == j)
                if not here.any() or (tile := self._tile((i, j))) is None:
                    continue
                x0, _, _, y1 = TIER.bounds(i, j)
                q = p[here]
                at = [(y1 - q[:, 1]) / RES - 0.5, (q[:, 0] - x0) / RES - 0.5]
                out[here] = np.stack(
                    [map_coordinates(tile[..., b], at, np.float32, order=1, mode="nearest") for b in range(3)], axis=1
                )
        return out

    def white(self, p: np.ndarray) -> np.ndarray:
        """The darkest of the three bands: high only on what is white."""
        return self.rgb(p).min(axis=-1)

    def grid(self, middle: np.ndarray, reach: float) -> tuple[np.ndarray, np.ndarray]:
        """(points (n, n, 2), white (n, n)) on the photo's own pixels within `reach` m of `middle`, north up."""
        n = math.ceil(reach / RES)
        c = (np.floor(np.asarray(middle) / RES) + 0.5) * RES
        r = np.arange(-n, n) * RES
        p = c + np.stack(np.broadcast_arrays(r[None, :], -r[:, None]), axis=-1)
        return p, self.white(p)
