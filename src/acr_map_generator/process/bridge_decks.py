"""Bridge decks in the LiDAR point cloud (ASPRS class 17), and the road's height on them.

The terrain model is bare earth: under a bridge it is the river or the valley. The point cloud step keeps the deck's
points it reads near the route (keep_decks: decks.npz beside its index), and the centre line step takes the road's
height from them (deck_profile). A deck is the road's only when the road comes onto it, or leaves it, at its height, and
the ground falls away under it there: a bridge that passes over the road is not.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

FILE = "decks.npz"  # x, y, z of the points, thinned
DECK_CLASS = 17  # ASPRS: bridge deck
CELL = 0.5  # m: one point kept per cell of this size (across, along and in height)
NEAR = 1.5  # m from the line: the deck points that give the road's height there
LEVELS = 2.0  # m of height without a point between two decks over each other
JOINT = 0.5  # m the deck and the terrain, or two samples of the deck, may differ by where they meet
GRADE = 0.10  # and per metre between them
GAP = 12.0  # m along the road: a hole in the deck's points, or from its end to terrain at its height
FALL = 0.25  # the terrain is steeper than this where a deck leaves it: a road down to an underpass is not
EDGE = 4.0  # m onto the deck where that fall may still begin
MIN_DEPTH = 0.3  # m: a deck the terrain model already has is left as it is


def keep_decks(folder: Path, xyz: np.ndarray) -> int:
    """Write the deck points (n, 3), thinned; the number kept. Without any, an empty file: none near this line."""
    if len(xyz):
        _, cell = np.unique(np.floor(xyz / CELL).astype(np.int64), axis=0, return_inverse=True)
        n = np.bincount(cell)
        xyz = np.column_stack([np.bincount(cell, xyz[:, k]) / n for k in range(3)])
    np.savez_compressed(folder / FILE, xyz=xyz.reshape(-1, 3).round(3))
    return len(xyz)


def read_decks(folder: Path) -> np.ndarray:
    """The deck points kept (n, 3), none without the file."""
    f = folder / FILE
    if not f.is_file():
        return np.empty((0, 3))
    with np.load(f) as d:
        return d["xyz"]


def _levels(z: np.ndarray) -> np.ndarray:
    """The height of each deck among these points, bottom to top."""
    z = np.sort(z)
    return np.array([np.median(g) for g in np.split(z, np.where(np.diff(z) > LEVELS)[0] + 1)])


def _meets(z: float, other: float, dist: float) -> bool:
    return abs(z - other) <= JOINT + GRADE * dist


def _terrain_at(s: np.ndarray, z: np.ndarray, i: int, height: float, way: int) -> int | None:
    """The sample from i on, going `way` (-1, 1), where the terrain is at the deck's height, within GAP: the first that
    a road goes to at no more than GRADE, else the first. None where the road just goes down under the deck."""
    near = []
    k = i + way
    while 0 <= k < len(s) and abs(s[k] - s[i]) <= GAP:
        if _meets(height, z[k], abs(s[k] - s[i])):
            near.append(k)
        k += way
    if not near or (abs(height - z[i]) > JOINT and not _falls_away(s, z, i, near[0], way)):
        return None
    return next((k for k in near if abs(height - z[k]) <= GRADE * abs(s[k] - s[i])), near[0])


def _falls_away(s: np.ndarray, z: np.ndarray, i: int, k: int, way: int) -> bool:
    """Whether the terrain drops, as at an abutment, from sample k to a little onto the deck that begins at i."""
    on = i
    while 0 <= on - way < len(s) and abs(s[on - way] - s[i]) <= EDGE:
        on -= way
    a, b = sorted((k, on))
    grade = np.diff(z[a : b + 1]) / np.maximum(np.diff(s[a : b + 1]), 1e-6)
    return bool((way * grade).max() > FALL)


def _follow(s: np.ndarray, levels: dict[int, np.ndarray], i: int, height: float) -> dict[int, float]:
    """The deck at sample i followed along the road: {sample: height}."""
    on, last = {i: height}, i
    for k in range(i + 1, len(s)):
        if s[k] - s[last] > GAP:
            break
        if k in levels:
            h = levels[k][np.abs(levels[k] - on[last]).argmin()]
            if _meets(h, on[last], s[k] - s[last]):
                on[k], last = float(h), k
    return on


def deck_profile(s: np.ndarray, xy: np.ndarray, z: np.ndarray, decks: np.ndarray) -> tuple[np.ndarray, list[dict]]:
    """The terrain's heights z along the road (s: m along it), with the deck's where the road is on a bridge, and those
    spans {from_m, to_m, depth_m, source: "lidar"}."""
    out, spans = z.copy(), []
    if not len(decks):
        return out, spans
    near = cKDTree(decks[:, :2]).query_ball_point(xy, NEAR)
    levels = {i: _levels(decks[p, 2]) for i, p in enumerate(near) if len(p)}
    i, n = 0, len(s)
    while i < n:
        run = None
        for h in levels.get(i, ()):
            a = _terrain_at(s, z, i, h, -1)
            if a is None and s[i] - s[0] > GAP:
                continue
            on = _follow(s, levels, i, float(h))
            last = max(on)
            b = _terrain_at(s, z, last, on[last], 1)
            # a stage that starts or ends on the bridge has one end to go by
            if (a is None and b is None) or (b is None and s[-1] - s[last] > GAP):
                continue
            run = (0 if a is None else a, n - 1 if b is None else b, a is None, b is None, on)
            break
        if run is None:
            i += 1
            continue
        a, b, starts, ends, on = run
        k = sorted(on)
        ks = ([] if starts else [a]) + k + ([] if ends else [b])
        hs = ([] if starts else [z[a]]) + [on[q] for q in k] + ([] if ends else [z[b]])
        deck = np.interp(s[a : b + 1], s[ks], hs)
        depth = float((deck - z[a : b + 1]).max())
        if depth >= MIN_DEPTH:
            out[a : b + 1] = deck
            spans.append(
                {
                    "from_m": round(float(s[a]), 1),
                    "to_m": round(float(s[b]), 1),
                    "depth_m": round(depth, 2),
                    "source": "lidar",
                }
            )
        i = max(b, i + 1)
    return out, spans
