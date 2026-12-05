"""The map's satellite background: web map tiles (EPSG:3857, z/x/y) made from Copernicus Sentinel-2 on request, only
those the page shows (sources/imagery/sentinel2.py), cached in the app's cache folder.

Made from zoom MIN_ZOOM (a tile about 20 km across) to NATIVE_ZOOM (about 10 m per pixel, Sentinel-2's own); the page
enlarges the native tiles beyond. Where a country's sharpest aerial imagery (an imagery provider's MapLayer with
sharpest set, e.g. IGN's in France) has the same tile, none is made: the page shows that one over it.
"""

from __future__ import annotations

import math
import threading
from functools import lru_cache
from pathlib import Path

import requests

from ..core import paths

MIN_ZOOM, NATIVE_ZOOM = 11, 14
PX = 256
HALF = 20037508.342789244  # EPSG:3857 half extent (m)
_reads = threading.BoundedSemaphore(4)  # scenes read at once: the page asks for a screenful of tiles together


def bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """EPSG:3857 (minx, miny, maxx, maxy) of a web map tile."""
    size = 2 * HALF / 2**z
    return -HALF + x * size, HALF - (y + 1) * size, -HALF + (x + 1) * size, HALF - y * size


def _lonlat(mx: float, my: float) -> tuple[float, float]:
    return math.degrees(mx / 6378137.0), math.degrees(2 * math.atan(math.exp(my / 6378137.0)) - math.pi / 2)


@lru_cache(maxsize=256)
def _scenes(z: int, x: int, y: int) -> tuple[dict, ...]:
    """The clearest scenes over a zoom-MIN_ZOOM tile (one search serves the tiles inside it)."""
    from ..sources.imagery import sentinel2

    minx, miny, maxx, maxy = bounds(z, x, y)
    (w, s), (e, n) = _lonlat(minx, miny), _lonlat(maxx, maxy)
    return tuple(sentinel2.search((w, s, e, n)))


def _aerials_over(z: int, x: int, y: int) -> list[str]:
    """The tile URL templates of the countries' sharpest aerial imagery whose area overlaps the tile."""
    from ..core import registry

    minx, miny, maxx, maxy = bounds(z, x, y)
    (w, s), (e, n) = _lonlat(minx, miny), _lonlat(maxx, maxy)
    found = []
    for info, layer in registry.map_layers():
        ew, es, ee, en = info.envelope
        if layer.sharpest and w <= ee and ew <= e and s <= en and es <= n:
            found.append(layer.url)
    return found


def _national_has(z: int, x: int, y: int) -> bool:
    """Whether a country's sharpest aerial imagery has this tile (asked only where one's area overlaps it)."""
    for url in _aerials_over(z, x, y):
        try:
            r = requests.get(url.format(z=z, x=x, y=y), timeout=10)
        except requests.RequestException:
            continue
        if r.ok and r.headers.get("content-type", "").startswith("image/"):
            return True
    return False


def tile(z: int, x: int, y: int, folder: Path | None = None) -> bytes | None:
    """The JPEG of a tile, or None (out of the zoom range, a country's aerial imagery has it, or no clear scene)."""
    from ..sources.imagery import sentinel2

    if not MIN_ZOOM <= z <= NATIVE_ZOOM or not (0 <= x < 2**z and 0 <= y < 2**z):
        return None
    folder = folder or paths.cache_dir() / "satellite" / "sentinel2"
    f = folder / str(z) / str(x) / f"{y}.jpg"
    none = f.with_suffix(".none")  # nothing to show there: not asked again
    if f.is_file():
        return f.read_bytes()
    if none.is_file():
        return None
    f.parent.mkdir(parents=True, exist_ok=True)
    if _national_has(z, x, y):
        none.touch()
        return None
    k = 2 ** (z - MIN_ZOOM)
    scenes = list(_scenes(MIN_ZOOM, x // k, y // k))
    if not scenes:
        none.touch()
        return None
    with _reads:
        data = sentinel2.Sentinel2().fetch_jpeg(bounds(z, x, y), PX, "EPSG:3857", scenes=scenes)
    part = f.with_name(f"{y}.{threading.get_ident()}.part")  # the same tile asked twice at once: each its own
    part.write_bytes(data)
    part.replace(f)
    return data


def from_path(rest: str) -> bytes | None:
    """tile() for a URL path "z/x/y.jpg" (the file server's made_url)."""
    parts = rest.removesuffix(".jpg").split("/")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return tile(*(int(p) for p in parts))
