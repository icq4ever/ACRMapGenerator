"""The pavements beside the road and where their kerbs are lowered, measured in the point cloud.

A kerb is a step of 4 to 20 cm in the ground, level on both sides of it, that runs along the road. A bank rises over a
metre or more, so its height differs as much within each side as across, which the score takes away. Per side:

1. The ground points, in metres along the road and across it, their height taken from the road's deck.
2. A score for every place across the road and every STATION m along it: the step there, less the slope on both sides.
   The kerb is the line along the road with the best sum of scores that moves sideways little (_best_line), so a gap (a
   parked car, a lowered kerb) does not break it.
3. Where the score holds over CORE_M, with sealed ground behind (the ground cover) or, where no source says, with
   buildings on both sides of the road, there is a pavement; gaps up to JOIN_M are joined.
4. Along it, the points just behind the kerb say where it is lowered: first the best split into raised and lowered
   stretches, then each lowered stretch fitted as ramp, low part, ramp (_fit_drop), its ends to FIT_STEP m.

A lowered stretch where a side road leaves is no pavement: the pavement ends there on both sides. A service road crosses it
as a driveway does.

Output: <stage>/build/pavements/pavements.json: per side its runs, in metres along the centre line, each with the kerb's
place across the road, its height, the pavement's width and the lowered stretches (`drops`).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

import numpy as np
from scipy.ndimage import binary_closing, binary_opening, median_filter, uniform_filter1d
from scipy.spatial import cKDTree

from ..core import manifest, registry
from ..core.curve import arc_length, left_normals, resample
from ..core.files import read_feature
from ..core.registry import BUILT, SEALED, UNSEALED
from ..core.stage import Stage, pointcloud_cache
from . import bridge_guards, bridge_spans, pavement_surface

GROUND, BUILDING, DECK = 2, 6, 17  # ASPRS classes
NOT_THINGS = (7, 9, 18)  # noise, water
SIDES = (("left", 1.0), ("right", -1.0))
STATION = 0.5  # m along the road between the places scored
CELL = 0.1  # m across it
REACH = 11.0  # m from the centre line that is read
FIRST, LAST = 1.7, 9.4  # m from the centre line where a kerb is looked for
MIN_DENSITY = 4.0  # ground points per m²: with fewer a 10 cm step is not told from noise
WINDOW_M = 6.5  # along the road, averaged for the score
STEP_M = (0.04, 0.20)  # a kerb's height: lower is a seam, higher a wall or a bank
SHARP = 0.03  # m of step beyond what the ground slopes by itself
LEVEL = 0.5  # of the step: how much the ground may rise in the half metre before or behind it (a bank does)
MOVE_COST = 0.05  # of score, per CELL the kerb's line moves sideways from one station to the next
MAX_MOVE = 2  # cells, there
# a second step behind the kerb (the pavement's back, a garden's edge): the ground before it stands above the road beside
# the kerb already, which is looked for this far back
GUTTER_M = 1.2
BASE_M = (0.02, 0.02)  # m the ground before a step may stand above it; and further, at which its score is halved
HELD_M = 40.0  # m: a stretch up to this between two where the kerb is clear, with a second step close behind it
HELD = 0.8  # the share of it with a kerb's step
FROM_EDGE_M = 1.8  # the kerb is expected this near to the road's edge as measured ...
AT_MOST_M = 3.5  # ... and is none further beyond it than this (a wall at the back of a yard)
OPEN_FROM_EDGE_M = 1.0  # ... than this with gravel or grass behind it: further out is the foot of a bank or a garden
CORE_M = 4.5  # a kerb is seen over this length at least
JOIN_M = 14.0  # gaps up to this are lowered kerbs, or places the laser did not reach
SHORTEST_M = 8.0  # a pavement
SEEN = 0.4  # the share of it where the kerb itself is seen
BEHIND_M = (0.1, 0.9)  # behind the kerb: where the ground has to be sealed
SEALED_SHARE = 0.5
BUILT_M = 15.0  # along the road: buildings this near count as beside it
BUILT_REACH = 25.0  # m from the centre line
WIDTH_M = (0.8, 4.0)  # a pavement's width; ground sealed further back is a square or a yard
TOP_M = (0.06, 0.5)  # behind the kerb's line: the points that say how high it stands
NOISE = 0.02  # m: the ground points' own scatter in height
OUTLIER = 3.0  # x NOISE: a point further off counts no more than that
SWITCH_COST = 5.0  # x NOISE summed over points: what a change from raised to lowered has to gain
LOW = 0.35  # of the kerb's height: about how high a lowered one stands
LOWERED = 0.5  # of the kerb's height: a stretch that stands higher than this is not lowered
SHORTEST_DROP_M = 1.5
LONGEST_DROP_M = 12.0  # no driveway is wider: the pavement ends there
FIT_STEP = 0.1  # m
FIT_REACH = 1.2  # m: how far the fit looks from the ends of the split
RAMPS = (0.2, 0.5, 0.8, 1.1)  # m: the ramps tried
END_M = 4.0  # m past both ends of a run where its last raised place is looked for
CROSSING_M = 3.0  # m along the road: a side road leaves within this of a lowered stretch
CROSSED = ("service", "track", "path", "footway", "cycleway")  # what crosses a pavement without ending it


SURFACE = pavement_surface.DEFAULT


class Drop(NamedTuple):
    """A lowered stretch: m along the centre line where the kerb leaves its full height, is low, rises again, is full."""

    from_m: float
    low_from_m: float
    low_to_m: float
    to_m: float
    height_m: float  # m the kerb stands above the road there


@dataclass
class Run:
    """A stretch of pavement on one side."""

    from_m: float
    to_m: float
    height_m: float
    width_m: float
    s: np.ndarray  # m along, and there the kerb's distance from the centre line
    kerb_m: np.ndarray
    drops: list[Drop] = field(default_factory=list)
    surface: str = SURFACE  # core.stage.PAVEMENT_SURFACES

    def turned(self, length: float) -> Run:
        """It as the road, `length` m long, has it from its other end."""
        drops = [Drop(*(length - m for m in d[3::-1]), d.height_m) for d in reversed(self.drops)]
        return replace(
            self,
            from_m=length - self.to_m,
            to_m=length - self.from_m,
            s=length - self.s[::-1],
            kerb_m=self.kerb_m[::-1],
            drops=drops,
        )


class _Side(NamedTuple):
    """One side's ground points: m along, m from the centre line, height above the deck."""

    s: np.ndarray
    off: np.ndarray
    z: np.ndarray


def _located(xyz: np.ndarray, line: np.ndarray, t: np.ndarray, cf: np.ndarray, reach: float):
    """Points as (m along, m left of the line, m above the deck); those beside the line only."""
    left = left_normals(line[:, :2])
    d, j = cKDTree(line[:, :2]).query(xyz[:, :2], distance_upper_bound=reach, workers=-1)
    k = np.isfinite(d)
    p, j = xyz[k], j[k]
    rel = p[:, :2] - line[j, :2]
    lat = (rel * left[j]).sum(axis=1)
    along = rel[:, 0] * left[j, 1] - rel[:, 1] * left[j, 0]
    k = np.abs(along) <= STATION  # else past the line's ends
    p, j, lat, along = p[k], j[k], lat[k], along[k]
    s = t[j] + along
    return s, lat, p[:, 2] - np.interp(s, t, line[:, 2]) - np.interp(s, t, cf) * lat


def _best_line(score: np.ndarray) -> np.ndarray:
    """Per row the column of the line down the rows with the best sum of scores (MOVE_COST, MAX_MOVE)."""
    n, k = score.shape
    came = np.zeros((n, k), np.int8)
    total = score[0].copy()
    for i in range(1, n):
        best, move = total.copy(), np.zeros(k, np.int8)
        for m in range(1, MAX_MOVE + 1):
            for sign in (1, -1):
                other = np.full(k, -np.inf)
                if sign > 0:
                    other[m:] = total[:-m]
                else:
                    other[:-m] = total[m:]
                other -= MOVE_COST * m
                better = other > best
                best[better], move[better] = other[better], sign * m
        total, came[i] = best + score[i], move
    out = np.zeros(n, np.int64)
    out[-1] = total.argmax()
    for i in range(n - 1, 0, -1):
        out[i - 1] = out[i] - came[i, out[i]]
    return out


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(first, past the last) of every stretch that holds."""
    edge = np.flatnonzero(np.diff(np.r_[0, np.asarray(mask, np.int8), 0]))
    return list(zip(edge[::2].tolist(), edge[1::2].tolist()))


def _odd(metres: float, step: float = STATION) -> int:
    return 2 * int(round(metres / step / 2)) + 1


def _steps(side: _Side, n: int) -> tuple[np.ndarray, ...]:
    """(distances from the line; per station and distance the step in the ground there, what is left of it without the
    slope on both sides, how far it is the first one from the road (1, less for one behind it) and whether the ground
    before it is level); NaN where there are too few points."""
    cols = int(REACH / CELL)
    k = (side.off > 0) & (side.off < REACH) & (np.abs(side.z) < 1.2)
    row = np.clip(np.round(side.s[k] / STATION).astype(int), 0, n - 1)
    at = row * cols + (side.off[k] / CELL).astype(int)
    total = np.bincount(at, side.z[k], n * cols).reshape(n, cols)
    count = np.bincount(at, minlength=n * cols).reshape(n, cols).astype(float)
    w = _odd(WINDOW_M)
    cum = lambda a: np.pad(uniform_filter1d(a, w, axis=0, mode="constant") * w, ((0, 0), (1, 0))).cumsum(axis=1)  # noqa: E731
    ct, cc = cum(total), cum(count)
    es = np.arange(round(FIRST / CELL), round(LAST / CELL) + 1)

    def mean(a: float, b: float) -> np.ndarray:
        i, j = np.maximum(es + round(a / CELL), 0), np.maximum(es + round(b / CELL), 0)
        m = cc[:, j] - cc[:, i]
        return np.where(m >= 2.5, (ct[:, j] - ct[:, i]) / np.maximum(m, 1.0), np.nan)

    near, far = mean(-0.4, -0.1), mean(-0.9, -0.4)
    top, back = mean(0.1, 0.4), mean(0.4, 0.9)
    step = top - near
    sharp = step - 0.5 * (np.abs(back - top) + np.abs(near - far))
    sharp = np.where(np.maximum(back - top, near - far) > LEVEL * step, np.minimum(sharp, 0.0), sharp)
    back_to = np.arange(0.0, GUTTER_M + 1e-9, 0.2)
    lowest = np.fmin.reduce([mean(-0.4 - m, -0.1 - m) for m in back_to])
    above = np.maximum(np.nan_to_num(near - lowest) - BASE_M[0], 0.0)
    first = 1.0 / (1.0 + (above / BASE_M[1]) ** 2)
    return es * CELL, step, sharp, first, near - far <= LEVEL * step


def _fit_drop(s: np.ndarray, top: np.ndarray, height: float, a: float, b: float) -> Drop:
    """The lowered stretch between about a and b (m along) that fits the points best (s, height above the road): the kerb
    at full height, a ramp down, a low part, a ramp up. The least sum of distances, so a stray point does not pull it."""
    k = (s > a - FIT_REACH - max(RAMPS) - 0.5) & (s < b + FIT_REACH + max(RAMPS) + 0.5)
    s, top = s[k], top[k]
    inside = (s > a + 0.3) & (s < b - 0.3)
    low = float(np.clip(np.median(top[inside]) if inside.sum() >= 3 else LOW * height, 0.0, 0.7 * height))
    tries = np.arange(-FIT_REACH, FIT_REACH + 1e-9, FIT_STEP)

    def end(at: float, sign: float, mine: np.ndarray) -> tuple[float, float]:
        """(where the low part ends, the ramp's length) on one side; sign: towards the raised kerb."""
        x, z = sign * (s[mine] - at), top[mine]
        best = (np.inf, 0.0, RAMPS[1])
        for ramp in RAMPS:
            f = np.clip((x[None, :] - tries[:, None]) / ramp, 0.0, 1.0)
            cost = np.minimum(np.abs(low + f * (height - low) - z), OUTLIER * NOISE).sum(axis=1)
            i = int(cost.argmin())
            if cost[i] < best[0] - 1e-9:
                best = (float(cost[i]), float(tries[i]), ramp)
        return at + sign * best[1], best[2]

    mid = (a + b) / 2
    low_from, r0 = end(a, -1.0, s <= mid)
    low_to, r1 = end(b, 1.0, s >= mid)
    if low_to < low_from:
        low_from = low_to = (low_from + low_to) / 2
    return Drop(low_from - r0, low_from, low_to, low_to + r1, low)


def _split(s: np.ndarray, top: np.ndarray, height: np.ndarray, a: float, b: float) -> np.ndarray:
    """Per FIT_STEP m from a to b whether the kerb is raised: the split into raised and lowered stretches that is nearest
    to the points, each change costing SWITCH_COST. Without points the last state goes on."""
    n = max(int(np.ceil((b - a) / FIT_STEP)), 1)
    k = (s >= a) & (s < a + n * FIT_STEP)
    at = ((s[k] - a) / FIT_STEP).astype(int)
    off = lambda level: np.minimum(np.abs(top[k] - level) / NOISE, OUTLIER)  # noqa: E731
    cost = np.stack([np.bincount(at, off(LOW * height[k]), n), np.bincount(at, off(height[k]), n)], axis=1)
    total, came = cost[0].copy(), np.zeros((n, 2), np.int8)
    for i in range(1, n):
        switch = total[::-1] + SWITCH_COST
        came[i] = switch < total
        total = np.minimum(total, switch) + cost[i]
    out = np.zeros(n, bool)
    state = int(total.argmin())
    for i in range(n - 1, -1, -1):
        out[i] = bool(state)
        state = 1 - state if came[i, state] else state
    return out


def _built(points: np.ndarray, line: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Per station: buildings beside the road on both sides."""
    if not len(points):
        return np.zeros(len(t), bool)
    s, lat, _ = _located(points, line, t, np.zeros(len(t)), BUILT_REACH)
    out = np.ones(len(t), bool)
    for _, sign in SIDES:
        here = np.zeros(len(t), bool)
        here[np.clip(np.round(s[lat * sign > 0] / STATION).astype(int), 0, len(t) - 1)] = True
        out &= uniform_filter1d(here.astype(float), _odd(2 * BUILT_M), mode="constant") > 0
    return out


def measure(
    ground, built, cl, half, crossfall, cover=None, side_roads=(), photo=None, trees=None, decks=None
) -> dict[str, list[Run]]:
    """The pavements per side. ground, built: (n, 3) ground and building points; cl: (n, 3) the centre line with the deck's
    height; half: (left, right) m to the road's edges per vertex; crossfall: rise per m to the left; cover:
    process/groundcover.GroundCover or None; side_roads: [(their line (n, 2), what kind of road)]; photo, trees:
    pavement_surface.Photo and Trees, or None; decks: (n, 3) the points on bridge decks, which are sealed all over and as
    wide as they go, or None."""
    s0 = arc_length(cl)
    t = np.arange(0.0, s0[-1], STATION)
    line = np.column_stack([np.interp(t, s0, cl[:, i]) for i in range(3)])
    left = left_normals(line[:, :2])
    s, lat, z = _located(np.asarray(ground, float), line, t, np.interp(t, s0, crossfall), REACH)
    deck = _decks(decks, line, t, np.interp(t, s0, crossfall))
    if len(t) < 3 or len(s) < MIN_DENSITY * 2 * REACH * s0[-1] * 0.5:
        return {name: [] for name, _ in SIDES}
    town = _built(built, line, t).astype(float)
    leaves = _leaving(side_roads, line, t, half, s0)
    out = {}
    for (name, sign), h in zip(SIDES, half):
        k = lat * sign > 0
        side = _Side(s[k], lat[k] * sign, z[k])
        edge = np.interp(t, s0, np.broadcast_to(h, (len(s0),)))
        es, step, sharp, first, level = _steps(side, len(t))
        near = 0.4 + 0.6 * np.exp(-(((es[None] - edge[:, None] - 0.2) / FROM_EDGE_M) ** 2))
        score = np.where(np.isnan(sharp) | (step > STEP_M[1] + 0.1), 0.0, np.clip(sharp, 0.0, 0.12)) * near * first
        col = _best_line(score)
        i = np.arange(len(t))
        kerb = uniform_filter1d(median_filter(es[col], _odd(5.0), mode="nearest"), 3, mode="nearest")
        stepped = (step[i, col] > STEP_M[0]) & (step[i, col] < STEP_M[1]) & (kerb - edge < AT_MOST_M)
        ok = stepped & (sharp[i, col] > SHARP)
        ground_at = lambda o: line[:, None, :2] + (sign * left)[:, None, :] * (kerb[:, None] + o)[..., None]  # noqa: B023, E731
        if cover is None:
            paved = town
        else:
            p = ground_at(np.arange(BEHIND_M[0], BEHIND_M[1] + 1e-9, 0.2))
            kind = cover.at(p[..., 0], p[..., 1])
            share = lambda on: uniform_filter1d(on.mean(axis=1), 9, mode="nearest")  # noqa: E731
            # gravel or grass behind the step: between buildings only, a country road's verge has it too
            paved = np.maximum(share(kind == SEALED), town * share(kind != BUILT))
        paved = np.where(deck[name] > kerb, 1.0, paved)
        step_seen = binary_opening(ok, np.ones(3))
        ok &= paved >= SEALED_SHARE
        seen = binary_opening(ok, np.ones(_odd(CORE_M)))
        core = _held(seen, stepped & level[i, col] & (paved >= SEALED_SHARE))
        pad = _odd(JOIN_M)
        joined = binary_closing(np.pad(core, pad), np.ones(pad))[pad:-pad] & (step_seen | (paved >= 0.8 * SEALED_SHARE))
        runs = []
        spans = _runs(binary_opening(joined, np.ones(_odd(SHORTEST_M))))
        for a, b in _merged(spans, 2 * END_M / STATION):
            if seen[a:b].mean() >= SEEN:
                runs += _run(side, t, kerb, core, (a, b), leaves[name])
        out[name] = runs
    sign = dict(SIDES)

    def place(name, m, off):
        x, y, a, b = (np.interp(m, t, v) for v in (line[:, 0], line[:, 1], left[:, 0], left[:, 1]))
        return np.column_stack([x + sign[name] * off * a, y + sign[name] * off * b])

    pavement_surface.choose(out, place, cover, photo, trees)
    for name, edge in zip(("left", "right"), half):
        beyond = lambda r: np.median(r.kerb_m - np.interp(r.s, s0, edge))  # noqa: B023, E731
        out[name] = [r for r in out[name] if r.surface not in ("grass", "gravel") or beyond(r) <= OPEN_FROM_EDGE_M]
        for r in out[name]:
            i = np.clip(np.round(np.arange(r.from_m, r.to_m, 1.0) / STATION).astype(int), 0, len(t) - 1)
            beyond_kerb = deck[name][i] - np.interp(t[i], r.s, r.kerb_m)
            if (beyond_kerb > 0).mean() > 0.5:
                r.width_m = round(float(np.clip(np.median(beyond_kerb[beyond_kerb > 0]), *WIDTH_M)), 2)
            else:
                r.width_m = _width(r, cover, line, left * sign[name], t)
    return out


def _decks(points, line: np.ndarray, t: np.ndarray, cf: np.ndarray) -> dict[str, np.ndarray]:
    """How far from the centre line the bridge deck goes per side and station, at the road's height; 0 off a bridge."""
    out = {name: np.zeros(len(t)) for name, _ in SIDES}
    if points is None or not len(points):
        return out
    s, lat, z = _located(np.asarray(points, float), line, t, cf, REACH)
    on = (z > -0.1) & (z < STEP_M[1] + 0.1)
    at = np.clip(np.round(s / STATION).astype(int), 0, len(t) - 1)
    for name, sign in SIDES:
        k = on & (lat * sign > 0)
        far = np.zeros(len(t))
        np.maximum.at(far, at[k], lat[k] * sign)
        out[name] = median_filter(far, _odd(4.0), mode="nearest")
    return out


def _held(core: np.ndarray, stepped: np.ndarray) -> np.ndarray:
    """The stations with a clear kerb, and those between two such stretches where its step goes on (HELD_M, HELD)."""
    out, runs = core.copy(), _runs(core)
    for (_, a), (b, _) in zip(runs, runs[1:]):
        if (b - a) * STATION <= HELD_M and stepped[a:b].mean() >= HELD:
            out[a:b] = True
    return out


def _merged(spans: list[tuple[int, int]], gap: float) -> list[tuple[int, int]]:
    """The spans with those no further apart than `gap` as one: each is looked for as far past its ends."""
    out: list[tuple[int, int]] = []
    for a, b in spans:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _run(side: _Side, t, kerb, core, span: tuple[int, int], leaves: np.ndarray) -> list[Run]:
    """A joined stretch (stations) as its pavements: its ends and lowered stretches to FIT_STEP m, cut where a side road
    leaves."""
    lo, hi = max(t[span[0]] - END_M, 0.0), min(t[span[1] - 1] + END_M, t[-1])
    k = (side.s > lo - 3) & (side.s < hi + 3)
    s, off, z = side.s[k], side.off[k] - np.interp(side.s[k], t, kerb), side.z[k]
    # the road just beside the kerb, evened out along it
    road = (off > -0.6) & (off < -0.1)
    if road.sum() < 10:
        return []
    bins = np.arange(lo - 3, hi + 3 + 1e-9, 1.0)
    at = np.clip(np.digitize(s[road], bins) - 1, 0, len(bins) - 1)
    n, total = np.bincount(at, minlength=len(bins)), np.bincount(at, z[road], len(bins))
    m, w = uniform_filter1d(total, 5, mode="constant"), uniform_filter1d(n.astype(float), 5, mode="constant")
    level = np.interp(s, bins[w > 0] + 0.5, (m[w > 0] / w[w > 0]))
    on = (off > TOP_M[0]) & (off < TOP_M[1])
    ps, top = s[on], (z - level)[on]
    order = np.argsort(ps)
    ps, top = ps[order], top[order]
    seen = np.interp(ps, t, core.astype(float)) > 0.5
    seen &= (top > STEP_M[0]) & (top < STEP_M[1] + 0.05)
    if seen.sum() < 10:
        return []
    height = float(np.median(top[seen]))
    raised = _split(ps, top, np.full(len(ps), height), lo, hi)
    spans = _runs(raised)
    if not spans:
        return []
    a, b = lo + spans[0][0] * FIT_STEP, lo + spans[-1][1] * FIT_STEP
    drops = []
    for (_, i), (j, _) in zip(spans, spans[1:]):
        x, y = lo + i * FIT_STEP, lo + j * FIT_STEP
        if y - x >= SHORTEST_DROP_M:
            d = _fit_drop(ps, top, height, x, y)
            if d.height_m <= LOWERED * height:
                drops.append(d)
    out, start, mine = [], a, []
    for d in drops:
        crossed = np.any((leaves > d.low_from_m - CROSSING_M) & (leaves < d.low_to_m + CROSSING_M))
        if crossed or d.low_to_m - d.low_from_m > LONGEST_DROP_M:
            out.append((start, d.low_from_m, mine))
            start, mine = d.low_to_m, []
        else:
            mine.append(d)
    out.append((start, b, mine))
    made = []
    for x, y, inside in out:
        if y - x < SHORTEST_M:
            continue
        g = np.unique(np.r_[x, np.arange(np.ceil(x), y, 1.0), y])
        made.append(Run(float(x), float(y), height, WIDTH_M[0], g, np.interp(g, t, kerb), inside))
    return made


def _leaving(side_roads, line, t, half, s0) -> dict[str, np.ndarray]:
    """Per side, m along the centre line where a side road leaves the road's edge, but for what crosses a pavement."""
    found: dict[str, list[float]] = {name: [] for name, _ in SIDES}
    left, tree = left_normals(line[:, :2]), cKDTree(line[:, :2])
    for road, kind in side_roads:
        if kind in CROSSED or len(road) < 2:
            continue
        p = resample(np.asarray(road, float)[:, :2], 0.5)[1]
        d, j = tree.query(p)
        lat = ((p - line[j, :2]) * left[j]).sum(axis=1)
        for (name, sign), h in zip(SIDES, half):
            beyond = lat * sign - np.interp(t[j], s0, np.broadcast_to(h, (len(s0),)))
            k = np.flatnonzero((beyond > 0.5) & (beyond < 3.0) & (np.abs(np.abs(lat) - d) < 0.3))
            if len(k):
                found[name].append(float(np.median(t[j[k]])))
    return {name: np.array(v) for name, v in found.items()}


def _width(r: Run, cover, line, out: np.ndarray, t) -> float:
    """How wide a pavement is: the median along it of how far the ground behind the kerb is sealed, or gravel (WIDTH_M);
    grass has the narrowest: only the kerb is seen."""
    if r.surface == "grass":
        return WIDTH_M[0]
    ends = np.interp([r.from_m, r.to_m], t, line[:, 0]), np.interp([r.from_m, r.to_m], t, line[:, 1])
    if cover is None or not cover.known(*ends).all():
        return 1.5
    i = np.clip(np.round(np.arange(r.from_m, r.to_m, 1.0) / STATION).astype(int), 0, len(t) - 1)
    o = np.arange(0.25, WIDTH_M[1] + 0.26, 0.25)
    p = line[i, None, :2] + out[i, None, :] * (np.interp(t[i], r.s, r.kerb_m)[:, None] + o)[..., None]
    sealed = np.isin(cover.at(p[..., 0], p[..., 1]), (SEALED, UNSEALED) if r.surface == "gravel" else (SEALED,))
    sealed[:, 0] = True
    wide = np.where(sealed.all(axis=1), WIDTH_M[1], o[(~sealed).argmax(axis=1)])
    return round(float(np.clip(np.median(wide), *WIDTH_M)), 2)


# ---- the step ------------------------------------------------------------------------------------------------------


def _side_roads(stage: Stage) -> list[tuple[np.ndarray, str]]:
    path = manifest.layer_path(stage.area, "junctions")
    if path is None or not path.exists():
        return []
    out = []
    for f in json.loads(path.read_text(encoding="utf-8"))["features"]:
        p = f["properties"]
        if p.get("enabled", True) and len(f["geometry"]["coordinates"]) > 1:
            # one of the route file has its sort of road, when it has no name, as its name
            kind = p.get("name") if p.get("highway") == "drawn" else p.get("highway")
            out.append((np.array(f["geometry"]["coordinates"], float)[:, :2], str(kind)))
    return out


def _points(stage: Stage, line: np.ndarray, spans=()) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(ground, building, bridge deck) points (n, 3) near the line, and all of them near its bridges (from, to: m)."""
    provider = registry.select("pointcloud", stage.area)
    cache = pointcloud_cache(stage.area)
    pts = resample(line[:, :2], 2.0)[1]
    lo, hi = pts.min(axis=0) - BUILT_REACH, pts.max(axis=0) + BUILT_REACH
    tree, ground, built, decks, bridges = cKDTree(pts), [], [], [], []
    m = arc_length(pts)
    on = pts[np.any([(m >= a) & (m <= b) for a, b in spans], axis=0)] if spans else pts[:0]
    on = cKDTree(on) if len(on) else None
    for tile in provider.tiles((*lo, *hi), cache):
        p, _ = provider.read_near(tile["url"], pts, BUILT_REACH, cache)
        for cls, reach, into in (
            (GROUND, REACH + 1.0, ground),
            (BUILDING, BUILT_REACH, built),
            (DECK, REACH + 1.0, decks),
        ):
            k = np.flatnonzero(p.classification == cls)
            q = np.column_stack([p.x[k], p.y[k], p.z[k]])
            into.append(q[np.isfinite(tree.query(q[:, :2], distance_upper_bound=reach, workers=-1)[0])])
        if on is not None:
            k = np.flatnonzero(~np.isin(p.classification, NOT_THINGS))
            q = np.column_stack([p.x[k], p.y[k], p.z[k]])
            bridges.append(q[np.isfinite(on.query(q[:, :2], distance_upper_bound=REACH, workers=-1)[0])])
    none = np.zeros((0, 3))
    return np.vstack([none, *ground]), np.vstack([none, *built]), np.vstack([none, *decks]), np.vstack([none, *bridges])


def _road_deck(decks: np.ndarray, c: dict) -> np.ndarray:
    """The deck points on the road's own bridges, not those of one that passes over it."""
    d, j = cKDTree(c["cl"][:, :2]).query(decks[:, :2], workers=-1)
    return decks[(d < REACH) & (np.abs(decks[:, 2] - c["cl"][j, 2]) < 1.0)]


def _beside(points: np.ndarray, c: dict):
    """Points as _located has them, along the centre line with a point every STATION."""
    s0 = arc_length(c["cl"])
    t = np.arange(0.0, s0[-1] + STATION, STATION).clip(max=s0[-1])
    line = np.column_stack([np.interp(t, s0, c["cl"][:, i]) for i in range(3)])
    return _located(points, line, t, np.interp(t, s0, c["cf"]), REACH)


def _guards(points: np.ndarray, c: dict, spans) -> dict[str, list[bridge_guards.Guard]]:
    """What stands at the edges of the road's bridges, per side."""
    out = {name: [] for name, _ in SIDES}
    if not len(points):
        return out
    s, lat, z = _beside(points, c)
    for name, sign in SIDES:
        found = (bridge_guards.measure(s, lat * sign, z, a, b) for a, b in spans)
        out[name] = [g for g in found if g is not None]
    return out


def _carried(stage: Stage, points: np.ndarray, c: dict, spans, guards) -> list[bridge_spans.Spans]:
    """The piers and arches under the road's bridges."""
    from ..core.raster import load_terrain

    if not len(points):
        return []
    cl, t = c["cl"], arc_length(c["cl"])
    s, lat, z = _located(points, cl, t, c["cf"], REACH)  # bridge_spans' counts are of the points at the line's vertices
    high = cl[:, 2] - load_terrain(stage.area).sample(cl[:, 0], cl[:, 1])
    out = []
    for a, b in spans:
        there = [next((g.out_m for g in guards[n] if g.from_m < b and g.to_m > a), None) for n, _ in SIDES]
        if there == [None, None]:
            continue
        left, right = (v if v is not None else there[1 - i] for i, v in enumerate(there))
        found = bridge_spans.measure(s, lat, z, lambda x: np.interp(x, t, high), (left, right), a, b)
        out += [found] if found else []
    return out


def build_pavements(stage: Stage) -> Path:
    from .centreline import centreline_inputs
    from .groundcover import load

    c = centreline_inputs(stage)
    if c is None:
        raise FileNotFoundError(f"needs a centreline; run: build {stage.name}")
    cover = load(stage.area)
    spans = [(b["from_m"], b["to_m"]) for b in c["structures"]]
    ground, built, decks, near = _points(stage, c["cl"], spans)
    photo, trees = (manifest.layer_path(stage.area, kind) for kind in ("imagery", "canopy"))
    found = measure(
        np.vstack([ground, _road_deck(decks, c)]), built, c["cl"], c["hw"], c["cf"], cover, _side_roads(stage),
        photo and pavement_surface.Photo(photo), trees and pavement_surface.Trees(trees), decks,
    )  # fmt: skip
    out = stage.area.kind_dir("pavements") / "pavements.json"
    stats = {}
    for name, runs in found.items():
        stats[f"{name}_m"] = round(sum(r.to_m - r.from_m for r in runs))
        stats[f"{name}_lowered"] = sum(len(r.drops) for r in runs)
    made_of = Counter()
    for r in (r for runs in found.values() for r in runs):
        made_of[r.surface] += round(r.to_m - r.from_m)
    stats["surfaces_m"] = dict(made_of.most_common())
    sides = {k: [_as_json(r) for r in v] for k, v in found.items()}
    guards = _guards(near, c, spans)
    as_json = {k: [g._asdict() for g in v] for k, v in guards.items()}
    carried = [bridge_spans.as_json(b) for b in _carried(stage, near, c, spans, guards)]
    out.write_text(
        json.dumps({"line": line_print(stage.area), "sides": sides, "guards": as_json, "spans": carried}),
        encoding="utf-8",
    )
    if spans:
        high = [g.height_m for v in guards.values() for g in v]
        stats["bridge_guards"] = len(high)
        print(
            f"  bridge edges: {len(high)} of {2 * len(spans)} measured"
            + (f", {min(high)} to {max(high)} m high" if high else "")
        )
        if carried:
            n = [sum(len(b[k]) for b in carried) for k in ("piers", "arches")]
            print(f"  under the bridges: {n[0]} piers and {n[1]} arches seen")
    print(
        f"  pavements: {stats['left_m']} m left, {stats['right_m']} m right; "
        f"{stats['left_lowered'] + stats['right_lowered']} lowered kerbs; "
        + ", ".join(f"{k} {m} m" for k, m in made_of.most_common())
        + ("" if cover else " (no map of sealed ground here: between buildings only)")
    )
    inputs = ["pointcloud", "centreline"] + (["groundcover"] if cover else [])
    inputs += [kind for kind, path in (("imagery", photo), ("canopy", trees)) if path]
    manifest.record_derived(stage.area, "pavements", out, inputs=inputs, osm_derived=False, stats=stats)
    return out


def _as_json(r: Run) -> dict:
    return {
        "from_m": round(r.from_m, 2),
        "to_m": round(r.to_m, 2),
        "height_m": round(r.height_m, 3),
        "width_m": r.width_m,
        "surface": r.surface,
        "s": np.round(r.s, 2).tolist(),
        "kerb_m": np.round(r.kerb_m, 2).tolist(),
        "drops": [[round(v, 3) for v in d] for d in r.drops],
    }


def line_print(area) -> str | None:
    """What tells the centre line there is from another one: where it goes, whatever its heights and edges."""
    path = manifest.layer_path(area, "centreline")
    if path is None or not path.exists():
        return None
    plan = [p[:2] for p in read_feature(path)["geometry"]["coordinates"]]
    return hashlib.sha256(json.dumps(plan).encode()).hexdigest()[:16]


def load_guards(area) -> dict[str, list[bridge_guards.Guard]]:
    """What was measured at the edges of the road's bridges, per side; nothing before the step ran along this line."""
    path = manifest.layer_path(area, "pavements")
    if path is None or not path.exists():
        return {}
    found = json.loads(path.read_text(encoding="utf-8"))
    if found.get("line") != line_print(area):
        return {}
    return {side: [bridge_guards.Guard(**g) for g in v] for side, v in found.get("guards", {}).items()}


def load_spans(area) -> list[bridge_spans.Spans]:
    """What was found under the road's bridges; nothing before the step ran along this line."""
    path = manifest.layer_path(area, "pavements")
    if path is None or not path.exists():
        return []
    found = json.loads(path.read_text(encoding="utf-8"))
    if found.get("line") != line_print(area):
        return []
    return [bridge_spans.from_json(b) for b in found.get("spans", [])]


def load_pavements(area) -> dict[str, list[Run]] | None:
    """The pavements the step found, per side; None before it ran along the centre line there is now: their places are
    metres of it."""
    path = manifest.layer_path(area, "pavements")
    if path is None or not path.exists():
        return None
    found = json.loads(path.read_text(encoding="utf-8"))
    if found.get("line") != line_print(area):
        print("  WARNING: the pavements were measured along another line: Fetch or Build measures them again")
        return None
    sides = found["sides"]
    return {
        name: [
            Run(r["from_m"], r["to_m"], r["height_m"], r["width_m"], np.array(r["s"]), np.array(r["kerb_m"]),
                [Drop(*d) for d in r["drops"]], r["surface"])
            for r in runs
        ]
        for name, runs in sides.items()
    }  # fmt: skip


# ---- where the build has them ---------------------------------------------------------------------------------------

LOWERED_M = 0.02  # m a kerb lowered by hand stands above the road
RAMP_M = 0.5  # m: its ramps, and those a pavement ends in
SAME_M = 0.3  # m: a lowered kerb placed this near to a measured one at both ends is that one, with its ramps
WIDTHS = (
    *(round(0.8 + 0.1 * i, 1) for i in range(8)),
    2.0,
    2.5,
    3.0,
    3.6,
    4.3,
)  # m: those the terrain mesh has rows for
HEIGHT_M = 0.1  # m: a kerb's, where nothing measured says
BLEND_M = 8.0  # m past a pavement's end over which the road's edge goes back from the kerb to where it was measured


def stretches(found, runs, rule_kinds=None) -> dict[str, list[Run]]:
    """The pavements a build has per side. found: load_pavements'; runs: the stage file's placed runs in metres
    (export/roadside.runs_in_metres), whose kinds pavement and dropped_kerb say where they are, or None: as measured.
    rule_kinds: with runs, the kinds taken as measured all the same. A placed pavement without a height, width or surface of its
    own, and a lowered kerb where one was measured, take the measured ones."""
    found = found or {name: [] for name, _ in SIDES}
    if runs is None:
        return found
    measured = lambda kind: rule_kinds is not None and kind in rule_kinds  # noqa: E731
    out = {}
    for name, _ in SIDES:
        lie = found[name]
        drops = [d for r in lie for d in r.drops]
        if measured("pavement"):
            kept = lie
        else:
            kept = [placed(r, lie) for r in runs if r["kind"] == "pavement" and r["side"] == name]
        if not measured("dropped_kerb"):
            drops = [_lowered(r, drops) for r in runs if r["kind"] == "dropped_kerb" and r["side"] == name]
        out[name] = [
            Run(r.from_m, r.to_m, r.height_m, r.width_m, r.s, r.kerb_m,
                [d for d in drops if d.to_m > r.from_m and d.from_m < r.to_m], r.surface)
            for r in kept
        ]  # fmt: skip
    return out


def placed(r: dict, found: list[Run]) -> Run:
    a, b = sorted((r["from_m"], r["to_m"]))
    over = [(min(b, q.to_m) - max(a, q.from_m), q) for q in found]
    over = [(m, q) for m, q in over if m > 0]
    best = max(over, key=lambda x: x[0])[1] if over else None
    height = r.get("height_m") or (best.height_m if best else HEIGHT_M)
    width = r.get("width_m") or (best.width_m if best else 1.5)
    s, kerb = (np.concatenate(v) if v else np.zeros(0) for v in ([q.s for _, q in over], [q.kerb_m for _, q in over]))
    k = (s >= a) & (s <= b)
    surface = r.get("surface") or (best.surface if best else SURFACE)
    return Run(a, b, height, width, s[k], kerb[k], surface=surface)


def _lowered(r: dict, found: list[Drop]) -> Drop:
    a, b = sorted((r["from_m"], r["to_m"]))
    for d in found:
        if abs(d.low_from_m - a) <= SAME_M and abs(d.low_to_m - b) <= SAME_M:
            return d if r.get("height_m") is None else d._replace(height_m=r["height_m"])
    low = LOWERED_M if r.get("height_m") is None else r["height_m"]
    return Drop(a - RAMP_M, a, b, b + RAMP_M, low)


def kerbed_edges(sides: dict[str, list[Run]], s: np.ndarray, hw, by_hand=None) -> tuple[np.ndarray, np.ndarray]:
    """The road's edges (left, right) m from the line per vertex (s: m along) moved to the kerbs measured along the
    pavements: a kerb is where the road ends, to a few cm. by_hand: (left, right) bool, the edges drawn, which stay."""
    out = []
    for i, (name, _) in enumerate(SIDES):
        h = np.array(np.broadcast_to(hw[i], (len(s),)), dtype=float)
        weight, kerb = np.zeros(len(s)), np.zeros(len(s))
        for r in sides[name]:
            if not len(r.s):
                continue
            off = np.maximum(np.maximum(r.s[0] - s, s - r.s[-1]), 0.0)
            w = 0.5 + 0.5 * np.cos(np.pi * np.clip(off / BLEND_M, 0.0, 1.0))
            k = w > weight
            weight[k], kerb[k] = w[k], np.interp(s[k], r.s, r.kerb_m)
        if by_hand is not None:
            weight[by_hand[i]] = 0.0
        out.append(h + weight * (kerb - h))
    return out[0], out[1]
