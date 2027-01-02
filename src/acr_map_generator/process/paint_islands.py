"""Islands painted on the road, read in the aerial photo: two outlines, parallel bands slanting between them, and the
parts painted all over (a nose, a small wedge).

Looked for along the unrolled road, as one white shape wider than a line once the photo is evened out along the road: the
bands then join their outlines. The bands of an island all slant alike; each one is drawn where it is seen, from outline to
outline. What has no such bands, or is no wedge, is a car, a patch of sun or a pale verge.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import find_objects, gaussian_filter1d, label, median_filter, uniform_filter1d
from scipy.signal import find_peaks
from scipy.spatial import cKDTree

from .paint_lines import ACROSS, OFF, STEP, Strip, column, runs_of, wear_of

FAINT = 11.0  # brightness (0-255) over the asphalt, evened out along the road, from which it may be an island
WIDTHS = (0.75, 7.5)  # m across
HATCHED_LONG = 9.0  # m, at least: longer than a car
WEDGE_LONG = (4.0, 14.0)
WEDGE_WIDE = (1.5, 4.0)  # m at its wide end: more than an arrow
SLANTS = np.r_[-np.arange(0.4, 2.6, 0.05), np.arange(0.4, 2.6, 0.05)]  # m along the road per m across
PACE = (1.0, 5.5)  # m along the road from one band to the next
FINE = 0.1  # m between the points of the profile across the bands
SHADE = -32.0  # brightness over the asphalt: darker than the newest asphalt
OUTLINE = 0.15  # m wide
TURNS = 0.5  # m across per m along that an outline hardly ever goes over
ALONG = 1.0  # m from an outline within which a line goes along it
NARROW = 0.8  # m between the outlines, under which all is white


@dataclass
class Island:
    first: int  # its first row in the strip
    left: np.ndarray  # m left of the road's line, a row each: the outlines' outer sides
    right: np.ndarray
    white: float  # the paint's brightness over the asphalt
    full: np.ndarray  # rows painted all over
    outlined: np.ndarray  # (2, rows): where the left and the right outline are painted
    slant: float = 0.0
    bands: list[tuple[float, float]] = field(default_factory=list)  # (m along where it meets the road's line, m wide)

    @property
    def rows(self) -> slice:
        return slice(self.first, self.first + len(self.left))

    def cut(self, a: int, b: int) -> Island:
        bands = [(t - a * STEP, w) for t, w in self.bands]
        k = slice(a, b)
        sides = self.left[k], self.right[k]
        return Island(self.first + a, *sides, self.white, self.full[k], self.outlined[:, k], self.slant, bands)

    def holds(self, track: np.ndarray) -> np.ndarray:
        """The rows of a line's track (m left, the whole strip) that are on it."""
        out = np.zeros(len(track), bool)
        t = track[self.rows]
        out[self.rows] = (t < self.left + 0.3) & (t > self.right - 0.3)
        return out

    def beside(self, track: np.ndarray) -> np.ndarray:
        """The rows of a line's track that are on it or go along it."""
        out = np.zeros(len(track), bool)
        t = track[self.rows]
        out[self.rows] = (t < self.left + ALONG) & (t > self.right - ALONG)
        return out

    def covers(self, strip: Strip, p: np.ndarray) -> np.ndarray:
        """Whether the points p (n, 2) are on it."""
        d, k = cKDTree(strip.centre[self.rows]).query(p)
        off = ((p - strip.centre[self.rows][k]) * strip.normal[self.rows][k]).sum(1)
        beside = np.sqrt(np.maximum(d**2 - off**2, 0)) < 0.5
        return beside & (off < self.left[k] + 0.1) & (off > self.right[k] - 0.1)


def along(strip: Strip, taken: np.ndarray) -> list[Island]:
    """The islands along a road. taken: rows with other paint."""
    n = len(strip)
    g = np.nan_to_num(strip.rgb).min(2).astype(np.float32)
    road = gaussian_filter1d(np.median(g[:, np.abs(OFF) < 4][:, ::3], axis=1), 15)
    sunlit = median_filter(road[::5], 41, mode="nearest")  # over 40 m: what a tree's shade darkens is not the asphalt
    sunlit = np.interp(np.arange(n), np.arange(0, n, 5), sunlit)
    low = gaussian_filter1d(np.percentile(g[:, np.abs(OFF) < 4][:, ::3], 25, axis=1), 5)
    painted = (road > low + 25) & (np.abs(low - sunlit) < 12)  # over more than half the width
    road = np.where(painted, low, np.maximum(road, sunlit))
    over = np.clip(g - road[:, None], -75, 75)
    over[taken] = 0
    on = (uniform_filter1d(np.maximum(over, -15), 11, axis=0) > FAINT) & strip.read[:, None] & (np.abs(OFF) < 6.5)
    on &= (OFF < strip.left[:, None] + 0.3) & (OFF > -strip.right[:, None] - 0.3)
    spots, _ = label(on)
    out = []
    for z, (rows, cols) in enumerate(find_objects(spots), 1):
        if (rows.stop - rows.start) * STEP < WEDGE_LONG[0] or (cols.stop - cols.start) * ACROSS < WIDTHS[0]:
            continue
        here = spots[rows, cols] == z
        right = OFF[cols.start] + here.argmax(1) * ACROSS
        left = OFF[cols.start] + (here.shape[1] - 1 - here[:, ::-1].argmax(1)) * ACROSS
        wide = left - right
        for a, b in runs_of((wide > WIDTHS[0]) & (wide < WIDTHS[1]), gap=1.0, least=WEDGE_LONG[0]):
            if (found := _island(strip, over, rows.start + a, left[a:b], right[a:b])) is not None:
                out.append(found)
    return out


def _island(strip: Strip, over: np.ndarray, first: int, left: np.ndarray, right: np.ndarray) -> Island | None:
    even = lambda x: gaussian_filter1d(median_filter(x, 5, mode="nearest"), 2, mode="nearest")  # noqa: E731
    left, right = even(left), even(right)
    n, long = len(left), len(left) * STEP
    p, i = over[first : first + n], np.arange(n)
    at = lambda y, k=0: p[i, np.clip(column(y) + k, 0, len(OFF) - 1)]  # noqa: E731
    outlines = [np.max([at(y, k) for k in (-2, -1, 0, 1, 2)], axis=0) for y in (left - 0.1, right + 0.1)]
    seen = [float(np.median(x)) for x in outlines]
    white = max(seen)
    beside = [at(left + 0.7), at(right - 0.7)]
    if min(seen) < 16 or white < 22 or max(np.median(x) for x in beside) > 0.35 * white:
        return None
    if max((x < SHADE).mean() for x in beside) > 0.3:  # sunlit asphalt beside shade
        return None
    inside = (OFF < left[:, None] - 0.35) & (OFF > right[:, None] + 0.35)
    count = inside.sum(1)
    share = ((p > 0.55 * white) & inside).sum(1) / np.maximum(count, 1)
    full = np.zeros(n, bool)
    for a, b in runs_of(share > 0.85, gap=0.3, least=1.8):
        full[a:b] = True
    # more than the bands' own ends, which come and go
    outlined = np.array([uniform_filter1d((x > 0.33 * white).astype(float), 25) > 0.7 for x in outlines])
    island = Island(first, left, right, white, full, outlined)
    k = slice(first, first + n)
    aside = min(np.median(strip.left[k] - left), np.median(strip.right[k] + right))
    if long >= HATCHED_LONG and aside > 0.5 and _hatch(island, p, inside & ~full[:, None]):
        return _whole(island, outlines)
    if not _is_wedge(island, strip, max(np.median(x) for x in beside), full[count > 0]):
        return None
    lit = np.flatnonzero(at((left + right) / 2) > 0.5 * white)  # the mean along the road made it longer
    return island.cut(lit[0], lit[-1] + 1) if len(lit) * STEP > 0.6 * WEDGE_LONG[0] else None


def _hatch(island: Island, p: np.ndarray, inside: np.ndarray) -> bool:
    """Finds the island's bands; whether there are any."""
    rows, cols = np.nonzero(inside)
    wide = island.left - island.right
    turns = max(
        np.percentile(np.abs(np.gradient(gaussian_filter1d(x, 4), STEP)), 85) for x in (island.left, island.right)
    )
    if len(rows) < 80 or turns > TURNS or (island.full & (wide > 4.5)).mean() > 0.2:
        return False
    v = p[rows, cols]
    if np.percentile(v, 25) > 0.5 * island.white:
        return False
    best = 0.0
    for slant in SLANTS:
        _, mean, seen = _profile(rows * STEP - slant * OFF[cols], v)
        k = seen >= 4
        if k.sum() < 15:
            continue
        spread = np.average((mean[k] - np.average(mean[k], weights=seen[k])) ** 2, weights=seen[k]) / max(v.var(), 1e-6)
        if spread > best:
            best, island.slant = spread, float(slant)
    if best < 0.4:
        return False
    nearer = (OFF < island.left[:, None] - 0.12) & (OFF > island.right[:, None] + 0.12) & ~island.full[:, None]
    rows, cols = np.nonzero(nearer)
    start, mean, seen = _profile(rows * STEP - island.slant * OFF[cols], p[rows, cols])
    line = gaussian_filter1d(np.where(seen >= 3, mean, 0), 1.5)
    tops, how = find_peaks(
        line, height=0.4 * island.white, prominence=0.3 * island.white, distance=9, width=0, rel_height=0.5
    )
    if len(tops) < 3:
        return False
    step = np.diff(tops) * FINE
    pace = np.median(step)
    if not PACE[0] < pace < PACE[1] or np.median(np.abs(step - pace)) > 0.25 * pace:
        return False
    island.bands = [
        (start + (k + 0.5) * FINE, float(np.clip(w * FINE, 0.3, 1.4))) for k, w in zip(tops, how["widths"], strict=True)
    ]
    return True


def _profile(t: np.ndarray, v: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """(where it starts, the mean of v every FINE m of t, how many there are)."""
    start = t.min()
    k = ((t - start) / FINE).astype(int)
    seen = np.bincount(k)
    return float(start), np.bincount(k, v) / np.maximum(seen, 1), seen


def _whole(island: Island, outlines: list[np.ndarray]) -> Island | None:
    """The island between the breaks of its outlines, where most of its bands are."""
    middle = (island.left + island.right) / 2
    s = np.arange(len(middle)) * STEP
    where = [int(np.abs(s - t - island.slant * middle).argmin()) for t, _ in island.bands]
    on = lambda k, a, b: a - 6 <= k < b + 6  # noqa: E731 - a slanting band may start before its middle
    held = lambda q: sum(on(k, *q) for k in where)  # noqa: E731
    for lit in (np.min(outlines, axis=0), np.max(outlines, axis=0)):  # a worn outline breaks more often than both do
        parts = runs_of(uniform_filter1d(lit, 3) > 0.33 * island.white, gap=0.9, least=0.0)
        a, b = max(parts, key=held, default=(0, 0))
        if held((a, b)) >= max(3, 0.7 * len(where)):
            out = island.cut(a, b)
            out.bands = [band for band, k in zip(out.bands, where, strict=True) if on(k, a, b)]
            return out
    return None


def _is_wedge(island: Island, strip: Strip, beside: float, full: np.ndarray) -> bool:
    """Whether it is a small shape painted all over, that grows from a line to its wide end, away from the road's edges."""
    wide = gaussian_filter1d(island.left - island.right, 4)
    k, third = island.rows, len(wide) // 3
    aside = min((strip.left[k] - island.left).min(), (strip.right[k] + island.right).min())
    ends = wide[:third].max(), wide[-third:].max()
    ok = (
        len(full) > 0
        and full.mean() > 0.5
        and min(np.median(wide[:5]), np.median(wide[-5:])) < 1.0
        and max(ends) >= wide.max() - 0.1
        and WEDGE_WIDE[0] < wide.max() < WEDGE_WIDE[1]
        and WEDGE_LONG[0] <= len(wide) * STEP < WEDGE_LONG[1]
        and beside < 0.25 * island.white
        and island.white > 30
        and aside > 0.9
    )
    if ok:
        island.full[:] = True
    return ok


def draw(strip: Strip, island: Island, taken: np.ndarray) -> tuple[list[tuple], list[tuple]]:
    """(lines [(kind, points, width, wear)], shapes [(kind, triangles, along, wear)]). taken: rows with other paint."""
    rows = np.arange(island.first, island.first + len(island.left))
    ground = np.nan_to_num(strip.rgb[rows]).min(2)[:, np.abs(OFF) < 4]
    wear = wear_of(island.white / max(float(np.median(ground)), 40.0))
    place = lambda k, y: strip.centre[k] + strip.normal[k] * np.asarray(y)[..., None]  # noqa: E731
    all_over = island.full | (island.left - island.right < NARROW)
    lines, shapes = [], []
    for y, painted in zip((island.left - 0.2, island.right + 0.2), island.outlined, strict=True):
        for a, b in runs_of(painted & ~all_over, gap=0.0, least=0.6):
            k = np.unique(np.r_[a:b:2, b - 1])
            lines.append(("island", place(rows[k], y[k]), OUTLINE, wear))
    for a, b in runs_of(all_over & ~taken[rows], gap=0.0, least=0.6):
        k = np.unique(np.r_[a:b:3, b - 1])
        p, q = place(rows[k], island.left[k] - 0.12), place(rows[k], island.right[k] + 0.12)
        tri = [t for i in range(len(k) - 1) for t in ((p[i], q[i], q[i + 1]), (p[i], q[i + 1], p[i + 1]))]
        way = strip.centre[rows[k[-1]]] - strip.centre[rows[k[0]]]
        shapes.append(("island", np.array(tri), way / max(np.hypot(*way), 1e-9), wear))
    y = np.arange(-OFF[-1], OFF[-1], FINE)
    width = float(np.median([w for _, w in island.bands])) / np.hypot(1, island.slant) if island.bands else 0.0
    for t, _ in island.bands:
        i = (t + island.slant * y) / STEP
        k = np.clip(np.round(i).astype(int), 0, len(rows) - 1)
        on = (i >= 0) & (i <= len(rows) - 1) & (y < island.left[k] - 0.25) & (y > island.right[k] + 0.25) & ~all_over[k]
        if on.sum() * FINE >= 0.2:
            u = np.flatnonzero(on)[[0, -1]]
            lines.append(("island", place(rows[k[u]], y[u]), width, wear))
    return lines, shapes
