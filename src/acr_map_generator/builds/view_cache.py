"""What the map's and the 3D view's images share: Viewer (each image remade when what it was made from changed),
overlay (a georeferenced PNG for the map) and the stage's Stage IR files."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ..core import manifest


class Viewer:
    """The map's and 3D view's images in <stage>/build/viewer/, each remade when what it was made from changed: the
    build step's record in the manifest (fingerprint and when it was built), kept in viewer/manifest.json. Not file
    times, so a copied or moved project keeps its images."""

    _lock = threading.Lock()

    def __init__(self, st, step: str, extra: str = ""):
        self.dir = st.area.data_dir / "viewer"
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = manifest.load(st.area).get("steps", {}).get(step) or {}
        self.key = f"{step}:{rec.get('fingerprint')}:{rec.get('built_at')}{extra}"
        self._path = self.dir / "manifest.json"
        try:
            self._made = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
        except ValueError:
            self._made = {}
        self._changed = False

    def current(self, png: Path, src: Path | None = None) -> bool:
        """Is png there and made from what is built now? An image from before these records (0.2.0) counts as made
        from it when it is newer than its source, once."""
        if not png.exists():
            return False
        made = self._made.get(png.name)
        if made is None and src is not None and src.exists() and png.stat().st_mtime >= src.stat().st_mtime:
            self.made(png)
            return True
        return made == self.key

    def made(self, png: Path) -> None:
        self._made[png.name] = self.key
        self._changed = True

    def save(self) -> None:
        if not self._changed:
            return
        from ..core.files import write_atomic

        with self._lock:  # views of one stage are made from several threads
            try:
                on_disk = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}
            except ValueError:
                on_disk = {}
            write_atomic(self._path, json.dumps({**on_disk, **self._made}, indent=1, sort_keys=True))


def ir_paths(st) -> list[Path]:
    irc = st.config.export.stage_ir
    if irc is None:
        return []
    from ..core.stage import ir_dir

    return [ir_dir(st, irc.variant_id(v)) / "stage.json" for v in irc.variants]


HEAD = 1 << 16  # characters of a stage.json that hold its origin: it comes before the centre line


def ir_origin(path: Path) -> tuple[float, float]:
    """The origin (E, N) of a Stage IR, from the beginning of its stage.json: the whole of it is some 100 MB, over a
    second to read."""
    with path.open(encoding="utf-8") as f:
        head = f.read(HEAD)
    try:
        at = head.index('"origin":') + len('"origin":')
        o = json.JSONDecoder().raw_decode(head[at:].lstrip())[0]
    except ValueError:  # not where the exporter puts it
        o = json.loads(path.read_text(encoding="utf-8"))["coordinates"]["origin"]
    return float(o["easting"]), float(o["northing"])


def ir_variants(path: Path) -> list[dict]:
    """The variants a Stage IR lists (its stage.json's "variants"), kept until the file is written again: they come at
    its end, and each change of a variant's pacenotes asks for them."""
    return _ir_kept(path)[0]


def ir_close(path: Path) -> dict | None:
    """What stands close to the road's edge in a Stage IR (export/close_objects.py), kept as its variants are: each
    change of the pacenotes asks for it."""
    return _ir_kept(path)[1]


def _ir_kept(path: Path) -> tuple[list[dict], dict | None]:
    at = path.stat()
    return _read_ir(path, at.st_mtime_ns, at.st_size)


@lru_cache(maxsize=16)
def _read_ir(path: Path, _mtime_ns: int, _size: int) -> tuple[list[dict], dict | None]:
    from ..export.close_objects import close_objects

    ir = json.loads(path.read_text(encoding="utf-8"))
    return ir.get("variants") or [], close_objects(ir, path.parent)


def overlay(
    png: Path, make: Callable[[], np.ndarray] | None, origin: tuple[float, float], res: float, crs: str
) -> dict:
    """A map overlay tile: png (made by make(): RGBA, north at the top, on the stage's grid from origin (x0, y1, its
    top-left corner) at res m) warped to EPSG:3857, the map's own, so the picture lies where it is whatever its grid's
    turn against north (the British grid in Wales: about 1.3°; Lambert-93 near 3° E: none). make None: png is there
    already; its corners are read beside it (.json). Returns {"path", "south_west", "north_east"} ([lat, lon])."""
    from PIL import Image
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    corners = png.with_suffix(".json")
    if make is None and corners.exists():
        return {"path": str(png), **json.loads(corners.read_text(encoding="utf-8"))}
    rgba = make()
    h, w = rgba.shape[:2]
    src_t = from_origin(origin[0], origin[1], res, res)
    left, top = origin
    dst_t, dw, dh = calculate_default_transform(crs, "EPSG:3857", w, h, left, top - h * res, left + w * res, top)
    out = np.zeros((4, dh, dw), np.uint8)
    for b in range(4):  # colours smoothly, transparency as it is
        method = Resampling.bilinear if b < 3 else Resampling.nearest
        reproject(rgba[..., b], out[b], src_transform=src_t, src_crs=crs, dst_transform=dst_t, dst_crs="EPSG:3857",
                  resampling=method)  # fmt: skip
    Image.fromarray(np.moveaxis(out, 0, -1), "RGBA").save(png)
    inv = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    lon0, lat0 = inv.transform(dst_t.c, dst_t.f + dh * dst_t.e)
    lon1, lat1 = inv.transform(dst_t.c + dw * dst_t.a, dst_t.f)
    c = {"south_west": [lat0, lon0], "north_east": [lat1, lon1]}
    corners.write_text(json.dumps(c), encoding="utf-8")
    return {"path": str(png), **c}
