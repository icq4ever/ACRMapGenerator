"""Provider registry.

Data is organised by *kind* (terrain, roads, ...). Each kind has one or more interchangeable
*providers*, typically one per national/regional open-data service. A provider declares what it
covers and how to fetch it into the area's data directory. Automatic selection tries national providers (those with
an envelope) before worldwide ones (no envelope: the fallback anywhere), each in registration order, so list the best
(highest-resolution) providers first.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from .area import Area
from .crs import utm_crs

if TYPE_CHECKING:
    import numpy as np

    from .copc import Points

KINDS = ("terrain", "roads", "imagery", "canopy", "pointcloud")

USER_AGENT = "acr-map-generator/0.1"


@dataclass(frozen=True)
class MapLayer:
    """A background the app's map can show where the provider serves (its SourceInfo.envelope): web map tiles."""

    name: str  # in the layers menu, e.g. "IGN aerial (France)"
    url: str  # tile URL template with {z}, {x}, {y} (EPSG:3857, the usual web map grid)
    attribution: str  # shown at the map's corner while the layer is on
    max_native_zoom: int = 19  # the last level the server has; closer, the tiles are enlarged
    # the country's sharpest imagery: what B shows there, laid over Sentinel-2 in "Aerial / satellite", and where it
    # has a tile the app makes no Sentinel-2 tile (gui/satellite.py)
    sharpest: bool = False


@dataclass(frozen=True)
class SourceInfo:
    id: str  # stable identifier used in area files and on the CLI, e.g. "ign_lidarhd"
    kind: str  # one of KINDS
    title: str
    coverage: str  # human-readable coverage description
    licence: str
    attribution: str  # text that must accompany derived content
    url: str = ""
    # Where the provider serves data. Empty / None: anywhere (e.g. OSM). These also give a new stage's country
    # (country_at) and, where the country has no entry in crs.NATIONAL_CRS, its working CRS (native_crs).
    country: str = ""  # ISO 3166-1 alpha-2, e.g. "FR"
    envelope: tuple[float, float, float, float] | None = None  # WGS84 (west, south, east, north)
    crs: str = ""  # the only working CRS the provider serves, e.g. "EPSG:2154"; empty: any
    # Point cloud: points per m² (all returns; e.g. 10 for IGN LiDAR HD). It sets the grid the point cloud is read
    # into (process/pointcloud.cell_size). 0: unknown, taken as dense.
    density: float = 0.0
    # Imagery: metres per pixel of the source's images (e.g. 0.2 for IGN BD ORTHO, 10 for Sentinel-2): it is not
    # fetched finer than that (process/imagery.tiers_for). 0: unknown, fetched as fine as the build asks.
    res: float = 0.0
    # Imagery: the provider's own backgrounds for the app's map (gui/api.backgrounds), listed while the map is over
    # its envelope.
    map_layers: tuple[MapLayer, ...] = ()

    def contains(self, lon: float, lat: float) -> bool:
        if self.envelope is None:
            return True
        w, s, e, n = self.envelope
        return w <= lon <= e and s <= lat <= n

    def covers(self, area: Area) -> bool:
        """Envelope and CRS check, the usual `covers()` of a national provider."""
        if self.crs and area.crs != self.crs:
            return False
        if self.envelope is None:
            return True
        w, s, e, n = self.envelope
        return w <= area.west and area.east <= e and s <= area.south and area.north <= n


class Provider(Protocol):
    info: SourceInfo

    def covers(self, area: Area) -> bool:
        """Cheap check (no network) whether this provider can serve the area."""
        ...

    def fetch(self, area: Area, out_dir: Path) -> Path:
        """Download into out_dir (<stage>/build/<kind>/) and return the written file."""
        ...


# What each kind's providers offer besides fetch(), as the steps call it. Coordinates are in the stage's working CRS
# (`crs`); a provider whose data is in another CRS reprojects (core/warp.py for grids), or declares its CRS in
# SourceInfo.crs so that covers() only takes stages in it.


class GridProvider(Provider, Protocol):
    """terrain (heights above sea level, m) and canopy (height above the ground, m): a float32 GeoTIFF on a grid."""

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        """Write `out`: the grid over bbox (minx, miny, maxx, maxy; a multiple of res) at res m in `crs`, nodata where
        the source has none. Corridor, vista and canopy steps call it tile by tile."""
        ...


class PointCloudProvider(Provider, Protocol):
    """pointcloud: classified points (ASPRS classes, 2 = ground) read near a line only (process/pointcloud.py)."""

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The files over bbox: [{"name", "url", ...}]. Requests may be cached under cache/."""
        ...

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """A file's points within about `band` m of pts (n x 2, the line sampled every few metres), and what it cost
        ({"chunks", "requests", "bytes", "cached"}). COPC files: core/copc.Reader.read_near."""
        ...


class ImageryProvider(Provider, Protocol):
    """imagery: colour pictures, north up (process/imagery.py; the map's background, gui/satellite.py)."""

    def fetch_jpeg(self, bbox: tuple[float, float, float, float], px: int, crs: str) -> bytes:
        """A JPEG of bbox in `crs`, px x px."""
        ...


_REGISTRY: dict[str, dict[str, Provider]] = {k: {} for k in KINDS}
_loaded = False
_load_lock = threading.Lock()  # the app calls from several threads: one loads, the others wait


def register(provider: Provider) -> Provider:
    kind = provider.info.kind
    if kind not in _REGISTRY:
        raise ValueError(f"unknown kind {kind!r}; add it to KINDS")
    _REGISTRY[kind][provider.info.id] = provider
    return provider


def _load() -> None:
    global _loaded
    if _loaded:
        return
    with _load_lock:
        if not _loaded:
            from .. import sources  # noqa: F401  (imports register all providers)

            _loaded = True  # only once they are all registered (another thread would see none yet)


def providers(kind: str | None = None) -> list[Provider]:
    """The providers of a kind (or all), in the order select() tries them: those with an envelope (a national service)
    before those without (worldwide, e.g. Copernicus, Sentinel-2), each group in registration order."""
    _load()
    kinds = [kind] if kind else list(KINDS)
    return [p for k in kinds for p in sorted(_REGISTRY[k].values(), key=lambda p: p.info.envelope is None)]


def get(kind: str, provider_id: str) -> Provider:
    _load()
    try:
        return _REGISTRY[kind][provider_id]
    except KeyError:
        known = ", ".join(_REGISTRY.get(kind, {})) or "none"
        raise KeyError(f"no {kind} provider {provider_id!r} (known: {known})") from None


def select(kind: str, area: Area, provider_id: str | None = None) -> Provider:
    """Explicit id (CLI) > area [sources] entry > first registered provider that covers the area."""
    provider_id = provider_id or area.sources.get(kind)
    if provider_id:
        p = get(kind, provider_id)
        if not p.covers(area):
            raise ValueError(f"{kind} provider {provider_id!r} does not cover area {area.name!r}")
        return p
    for p in providers(kind):
        if p.covers(area):
            return p
    raise LookupError(f"no {kind} provider covers area {area.name!r}")


def map_layers() -> list[tuple[SourceInfo, MapLayer]]:
    """The national backgrounds for the app's map, with the provider each comes from (its envelope, country)."""
    return [(p.info, m) for p in providers("imagery") if p.info.envelope is not None for m in p.info.map_layers]


def native_crs(lon: float, lat: float) -> str:
    """The CRS of the first terrain provider at a point that needs one (IGN in France: Lambert-93), otherwise the
    UTM zone. A stage's working CRS comes from crs.stage_crs, which tries the country's official CRS first."""
    for p in providers("terrain"):
        if p.info.crs and p.info.contains(lon, lat):
            return p.info.crs
    return utm_crs(lon, lat)


def country_at(lon: float, lat: float) -> str | None:
    """ISO country of a point where a national provider covers it, else None (no geocoding, no network)."""
    for p in providers():
        if p.info.country and p.info.envelope is not None and p.info.contains(lon, lat):
            return p.info.country
    return None


def module_file(provider: Provider) -> str:
    """The provider's source file relative to the package, e.g. "sources/terrain/ign_lidarhd.py"."""
    mod = type(provider).__module__.split(".", 1)[1]
    return mod.replace(".", "/") + ".py"
