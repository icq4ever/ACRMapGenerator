"""Where the stage's line is on, or under, a bridge or a tunnel of the map (OpenStreetMap): the sign that a long straight
line across a dip, or one that goes under the terrain, is right (process/centreline.py). Its height is never the map's.

A server that does not answer never stops a Fetch or a build: the stage goes on with what came before, else without,
and the next Fetch asks again (a build does not: it would wait for the server each time).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from ..core import manifest, registry
from ..core.area import Area
from ..core.curve import resample
from ..core.files import write_atomic

NEAR = 10.0  # m from the line, which may be drawn beside the map's road
ALONG = 0.7  # cosine of the angle between the line and the map's road, at least: more is a road that crosses it
BRIDGE, COVER = 0, 1  # columns of along(): the line may go over the ground there, under it


def along(path: Path | None, xy: np.ndarray) -> np.ndarray:
    """For each point of the line, whether the map has within NEAR of it (BRIDGE) a bridge that runs along it, and
    (COVER) a tunnel that does, or any bridge: the terrain model may keep one that crosses over the road."""
    out = np.zeros((len(xy), 2), dtype=bool)
    if path is None or len(xy) < 2:
        return out
    ways = {True: [], False: []}  # by whether it is a bridge
    for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
        line = np.array(f["geometry"]["coordinates"], dtype=float)[:, :2]
        if np.ptp(line, axis=0).any():
            ways["bridge" in f["properties"]].append(resample(line, 1.0)[1])
    bridge = _near(ways[True], xy)
    out[:, BRIDGE] = bridge[1]
    out[:, COVER] = bridge[0] | _near(ways[False], xy)[1]
    return out


def _near(lines: list[np.ndarray], xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each point of xy, whether one of the lines is within NEAR, and whether one that runs along it is."""
    some, same = np.zeros(len(xy), dtype=bool), np.zeros(len(xy), dtype=bool)
    if not lines:
        return some, same
    way = _headings(xy)
    points, ways = np.vstack(lines), np.vstack([_headings(p) for p in lines])
    for k, hits in enumerate(cKDTree(points).query_ball_point(xy, NEAR)):
        if hits:
            some[k], same[k] = True, np.abs(ways[hits] @ way[k]).max() >= ALONG
    return some, same


def _headings(p: np.ndarray) -> np.ndarray:
    d = np.gradient(p, axis=0)
    return d / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-9)[:, None]


def failed(area: Area) -> str | None:
    """The provider whose server failed at the last Fetch, else None."""
    layer = manifest.load(area)["layers"].get("structures") or {}
    return layer.get("provider") if layer.get("failed") else None


def fetch_structures(area: Area) -> Path:
    p = registry.select("roads", area)
    extra: dict = {}
    try:
        out = p.fetch_structures(area, area.kind_dir("structures"))
    except registry.ServerFailed as e:
        extra["failed"] = True
        before = manifest.load(area)["layers"].get("structures") or {}
        out = manifest.layer_path(area, "structures") if before.get("attribution") else None
        left = "with those of the last Fetch" if out else "without the map's bridges and tunnels"
        print(f"  structures: WARNING: {e}. The stage goes on {left}; the next Fetch asks for them again.")
        if out is None:
            out = area.kind_dir("structures") / f"{p.info.id}.geojson"
            write_atomic(out, json.dumps({"type": "FeatureCollection", "features": []}))
            extra["attribution"] = ""
    manifest.record(area, p, out, kind="structures", extra=extra)
    return out
