"""What the ground beside the road is: a class per 1 m cell (core/land_cover.CLASSES) out to landuse.BAND m from the route,
from the land use outlines (process/landuse.py) and, for the fields, the aerial photo.

A map knows where a field is, not what stands on it. That is told by the photo's colour: the median inside the field, so
one field has one class and a shadow or a track does not change it. Green is "crop", the rest "straw" (ripe or harvested
cereal). "soil" is never told by colour: on the stage this was set on, every field a colour rule called ploughed was a
mown hayfield or standing cereal. Where too little of a field shows, it is "crop".

<stage>/build/ground_classes/: tile_<ix>_<iy>.tif (uint8, the index of the class in index.json's `classes`) and
index.json with the area of each class and, per field, its class and why (`fields`).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np
from rasterio.features import is_valid_geom, rasterize
from rasterio.transform import from_origin
from scipy import ndimage as ndi

from ..core import manifest, registry
from ..core.files import read_line, write_atomic
from ..core.land_cover import CLASSES, FIELD
from ..core.stage import Stage
from .landuse import BAND, TILE, load_features, tiles_near

CELL = 1.0  # m
# later ones lie over earlier ones, where the source's outlines overlap
ORDER = ("meadow", "soil", "straw", "crop", "forest", "forest_conifer", "scrub", "wetland", "yard")
# the field's colour: red / green of the medians. Under GREEN green for sure; up to DRY green too, but not sure (mown,
# olive green); over it ripe, harvested or dry
GREEN = 0.985
DRY = 1.03
INSET_M = 5.0  # m in from the field's outline: no hedge, track or neighbour in its colour
MIN_PIXELS = 400  # photo pixels inside, and
MIN_SEEN = 0.5  # the share of the field's own area the photo shows, else its colour is not trusted


def _bounds(geom: dict) -> tuple[float, float, float, float]:
    def points(c):
        if isinstance(c[0], (int, float)):
            yield c
        else:
            for x in c:
                yield from points(x)

    xy = np.array([p[:2] for p in points(geom["coordinates"])], dtype=float)
    return (*xy.min(0), *xy.max(0))


def polygon_area(geom: dict) -> float:
    """m² of a GeoJSON Polygon or MultiPolygon, its holes taken out."""

    def ring(c) -> float:
        a = np.asarray(c, dtype=float)[:, :2]
        x, y = (a - a[0]).T  # from its own corner: the coordinates are millions of metres
        return abs(float(np.dot(x[:-1], y[1:]) - np.dot(x[1:], y[:-1]))) / 2

    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    return sum(ring(p[0]) - sum(ring(h) for h in p[1:]) for p in polys)


def _meets(a, b) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def field_colours(fields: list[dict], imagery: Path) -> dict[int, dict]:
    """Per field (its place in the list) the photo shows: the medians `rgb` inside it, the photo pixels they are of
    (`pixels`) and the share of its area on the photo (`seen`). Read from the imagery's widest tier, one picture at a
    time: a histogram per field adds up over the pictures."""
    from PIL import Image

    meta = json.loads(imagery.read_text(encoding="utf-8"))
    tier = meta["tiers"][-1]
    res = tier["res"]
    k = 2 * max(1, round(INSET_M / res)) + 1
    hist = np.zeros((len(fields) + 1, 3, 256), np.int64)
    cells = np.zeros(len(fields) + 1, np.int64)
    for t in meta["tiles"]:
        if t["tier"] != tier["name"]:
            continue
        here = [(f["geometry"], n) for n, f in enumerate(fields, 1) if _meets(f["bounds"], t["bounds"])]
        if not here:
            continue
        with Image.open(imagery.parent / t["file"]) as im:
            rgb = np.asarray(im.convert("RGB"))
        h, w = rgb.shape[:2]
        ids = rasterize(here, (h, w), transform=from_origin(t["bounds"][0], t["bounds"][3], res, res), dtype="int32")
        inside = (ids > 0) & (ndi.minimum_filter(ids, k) == ids) & (ndi.maximum_filter(ids, k) == ids)
        ids[rgb.max(axis=2) < 8] = 0  # black: beyond the photo
        m = tier["margin_px"]  # the margin is the next picture's: each cell counted once
        own = np.s_[m : h - m, m : w - m]
        cells += np.bincount(ids[own].ravel(), minlength=len(cells))
        pick = inside[own] & (ids[own] > 0)
        who = ids[own][pick]
        for b in range(3):
            np.add.at(hist[:, b], (who, rgb[own][..., b][pick]), 1)
    out = {}
    for n, f in enumerate(fields, 1):
        if not cells[n]:
            continue
        pixels = int(hist[n, 0].sum())
        total = np.cumsum(hist[n], axis=1)
        rgb = [int(np.searchsorted(c, pixels / 2)) for c in total] if pixels else None
        seen = float(cells[n] * res * res / max(polygon_area(f["geometry"]), 1.0))
        out[n - 1] = {"rgb": rgb, "pixels": pixels, "seen": round(min(seen, 1.0), 2)}
    return out


def field_class(colour: dict | None) -> tuple[str, str]:
    """(class, why) of a field from its colour on the photo (field_colours): why is "photo", "photo, not sure" or "not
    seen" (too little of it on the photo)."""
    if not colour or colour["pixels"] < MIN_PIXELS or colour["seen"] < MIN_SEEN:
        return "crop", "not seen"
    ratio = colour["rgb"][0] / max(colour["rgb"][1], 1)
    if ratio < GREEN:
        return "crop", "photo"
    return ("crop", "photo, not sure") if ratio <= DRY else ("straw", "photo")


def _tile(shapes: list[dict], ix: int, iy: int) -> np.ndarray:
    """The classes of one tile, of the areas: a line (a hedge) is too narrow for the ground's triangles in the game, and
    would be left of it here and there only."""
    n = round(TILE / CELL)
    box = (ix * TILE, iy * TILE, (ix + 1) * TILE, (iy + 1) * TILE)
    grid = {"out_shape": (n, n), "transform": from_origin(box[0], box[3], CELL, CELL), "dtype": "uint8"}
    out = np.zeros((n, n), np.uint8)
    for name in ORDER:
        here = [s["geometry"] for s in shapes if s["class"] == name and _meets(s["bounds"], box)]
        areas = [g for g in here if "Polygon" in g["type"]]
        if areas:
            out[rasterize(areas, **grid) > 0] = CLASSES.index(name)
    return out


def build_ground_classes(stage: Stage) -> Path:
    import rasterio

    area = stage.area
    source = manifest.layer_path(area, "landuse")
    route = manifest.layer_path(area, "reach")
    if source is None or route is None:
        raise FileNotFoundError(f"needs the land use first; run: build {stage.name}")
    provider = registry.select("landuse", area)
    squares = tiles_near(read_line(route)[:, :2], TILE, BAND)
    boxes = [(ix * TILE, iy * TILE, (ix + 1) * TILE, (iy + 1) * TILE) for ix, iy in squares]
    shapes, unknown = [], Counter()
    for f in load_features(source):
        name = provider.classify(f)
        if name is None:
            unknown[f"{f['layer']} {f['type']}"] += 1
        if not name or not is_valid_geom(f["geometry"]):
            continue
        bounds = _bounds(f["geometry"])
        if any(_meets(bounds, b) for b in boxes):  # the squares fetched reach much further
            shapes.append({**f, "class": name, "bounds": bounds})
    for what, n in sorted(unknown.items()):
        print(f"  ground_classes: WARNING: {n} of a sort of land not known ({what}): left without a class")

    fields = [s for s in shapes if s["class"] == FIELD and "Polygon" in s["geometry"]["type"]]
    imagery = manifest.layer_path(area, "imagery")
    colours = field_colours(fields, imagery) if imagery and fields else {}
    rows = []
    for n, f in enumerate(fields):
        f["class"], why = field_class(colours.get(n))
        rows.append({"id": f["id"], "class": f["class"], "why": why, **colours.get(n, {})})

    out_dir = area.kind_dir("ground_classes")
    tiles, cells = [], np.zeros(len(CLASSES), np.int64)
    for ix, iy in squares if shapes else []:
        a = _tile(shapes, ix, iy)
        cells += np.bincount(a.ravel(), minlength=len(CLASSES))
        f = out_dir / f"tile_{ix}_{iy}.tif"
        with rasterio.open(
            f, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype="uint8", crs=area.crs,
            transform=from_origin(ix * TILE, (iy + 1) * TILE, CELL, CELL), compress="deflate",
        ) as d:  # fmt: skip
            d.write(a, 1)
        tiles.append({"file": f.name, "ix": ix, "iy": iy})
    now = {t["file"] for t in tiles}
    for f in out_dir.glob("tile_*.tif"):  # an earlier line's
        if f.name not in now:
            f.unlink()
    by = {name: round(int(cells[i]) * CELL * CELL) for i, name in enumerate(CLASSES) if cells[i]}
    index = out_dir / "index.json"
    write_atomic(
        index,
        json.dumps(
            {
                "provider": provider.info.id,
                "title": provider.info.title,
                "classes": list(CLASSES),
                "cell_m": CELL,
                "tile_m": TILE,
                "band_m": BAND,
                "tiles": tiles,
                "area_m2": by,
                "fields": rows,
            },
            indent=1,
        ),
    )
    said = ", ".join(f"{k or 'none'} {v / 10000:.1f} ha" for k, v in by.items()) or "nothing to make them from"
    print(f"  ground_classes: {len(tiles)} tiles, {len(rows)} fields; {said}")
    stats = {"tiles": len(tiles), "fields": len(rows), "area_m2": by}
    manifest.record_derived(
        area, "ground_classes", index, inputs=["reach", "landuse", "imagery"], osm_derived=False, stats=stats
    )
    return index
