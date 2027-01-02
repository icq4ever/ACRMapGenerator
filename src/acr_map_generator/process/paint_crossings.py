"""Pedestrian crossings read in the aerial photo, band by band.

Looked for along the unrolled roads (bands along the road, 0.5 m every metre: a beat across it), and around the junctions
in every direction (oriented filters). Each one found is then fitted as a whole model: the bands' angle, how they fan out,
their pitch and phase, and a line through each end, since one side may be longer. A crossing spans the whole road: the bands
worn away between two seen, or up to the road's edge, are there too, as worn as the photo shows them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.fft import irfft2, next_fast_len, rfft2
from scipy.ndimage import gaussian_filter, gaussian_filter1d, label, uniform_filter1d
from scipy.optimize import minimize

from .paint_lines import OFF, STEP, Strip, runs_of, wear_of

BAND = 0.5  # m across
PITCHES = np.arange(0.88, 1.16, 0.02)
CLEAR = 11.0  # brightness of the beat (0-255) that is worth a look along a road
AROUND = 34.0  # m around a junction looked at in every direction
SIDE_REACH = 32.0  # m along a side road
ANGLES = np.radians(np.arange(0, 180, 7.5))
SPACED = (0.9, 1.0, 1.1)
FINE = 0.15  # m between the points a crossing's model is compared on


@dataclass
class Crossing:
    bands: np.ndarray  # (n, 4, 2): corners E, N; 0-1 and 3-2 along the band
    wear: list[int] = field(default_factory=list)
    anywhere: bool = False  # found in every direction, not along a road
    fit: float = 0.0
    pitch: float = 1.0

    @property
    def middle(self) -> np.ndarray:
        return self.bands.mean(axis=(0, 1))

    def holds(self, p: np.ndarray, grow: float = 0.0) -> np.ndarray:
        """Whether the points p are inside it, or within `grow` m."""
        m = self.bands.mean(axis=1)
        v = m[-1] - m[0]
        v = v / max(np.hypot(*v), 1e-9)
        q, corners = p - self.middle, self.bands.reshape(-1, 2) - self.middle
        across, u = q @ v, q @ np.array([v[1], -v[0]])
        cv, cu = corners @ v, corners @ np.array([v[1], -v[0]])
        slope = [np.polyfit(cv[k::4], cu[k::4], 1) if len(self.bands) > 1 else (0.0, cu[k]) for k in (0, 1)]
        ends = np.sort([a * across + b for a, b in slope], axis=0)
        inside = (u > ends[0] - grow) & (u < ends[1] + grow)
        return inside & (across > cv.min() - grow) & (across < cv.max() + grow)

    def marks(self) -> list[tuple]:
        return [
            ("crossing", np.array([(b[0] + b[3]) / 2, (b[1] + b[2]) / 2]), BAND, w)
            for b, w in zip(self.bands, self.wear, strict=True)
        ]


def along(strip: Strip, reach: float | None = None) -> list[Crossing]:
    """The crossings over a road, seen in its strip (its first `reach` m)."""
    n = len(strip) if reach is None else min(len(strip), int(reach / STEP))
    g = strip.rgb[:n].min(2).astype(np.float32)
    flat = uniform_filter1d(g, 5, axis=0)
    waves = np.exp(2j * np.pi * OFF / PITCHES[:, None])
    strength, pitch = np.zeros(n), np.zeros(n)
    for i in np.flatnonzero(strip.read[:n]):
        k = (OFF < strip.left[i]) & (OFF > -strip.right[i])
        if k.sum() < 28:
            continue
        x = flat[i, k]
        x = x - gaussian_filter1d(x, 6)
        a = np.abs((x * waves[:, k]).mean(1)) * 2
        j = a.argmax()
        strength[i] = a[j] * min(a[j] ** 2 / max(x.var(), 1e-6), 1.2)
        pitch[i] = PITCHES[j]
    out = []
    for a, b in runs_of(gaussian_filter1d(strength, 3) > CLEAR, gap=0.0, least=1.6):
        p = float(np.median(pitch[a:b][pitch[a:b] > 0])) if (pitch[a:b] > 0).any() else 1.0
        if (bands := _bands(g, strip, a, b, p)) is not None:
            out.append(Crossing(bands))
    return out


def _bands(g, strip: Strip, a: int, b: int, p: float) -> np.ndarray | None:
    """The bands at the beat's phase, their ends in line across the road."""
    m = (a + b) // 2
    lo, hi = -strip.right[m], strip.left[m]
    x = np.median(g[a:b], 0)
    k = (OFF < hi + 0.3) & (OFF > lo - 0.3)
    x = x - gaussian_filter1d(x, 6)
    phase = -np.angle((x * np.exp(-2j * np.pi * OFF / p))[k].sum()) / (2 * np.pi) * p
    r0, r1 = max(0, a - 12), min(len(g), b + 12)
    at = lambda y: g[r0:r1][:, np.abs(OFF - y) < 0.12].mean(1)  # noqa: E731
    seen = []
    for t in np.arange(np.floor((lo - phase) / p) - 1, np.ceil((hi - phase) / p) + 2):
        c = phase + t * p
        if lo - 0.25 <= c <= hi + 0.25 and abs(c) <= OFF[-1] - 0.8:
            seen.append((c, at(c) - np.minimum(at(c - p / 2), at(c + p / 2))))
    if len(seen) < 4:
        return None
    top = np.percentile([np.percentile(r[a - r0 : b - r0], 70) for _, r in seen], 70)
    if top < 14:
        return None
    ends = []
    for c, r in seen:
        on = runs_of(gaussian_filter1d(r, 1) > 0.45 * top, gap=0.0, least=1.4)
        if on:
            u, v = max(on, key=lambda q: q[1] - q[0])
            ends.append((c, r0 + u, r0 + v))
    if len(ends) < 3:
        return None
    c, u, v = np.array(ends, float).T
    i, j = np.triu_indices(len(c), 1)
    lines = []
    for e in (u, v):
        slope = np.median((e[j] - e[i]) / (c[j] - c[i]))
        lines.append((slope, np.median(e - slope * c)))
    if not 1.8 <= (lines[1][1] - lines[0][1]) * STEP <= 14:
        return None
    out = []
    for y, _ in seen:
        if c.min() - 0.1 <= y <= c.max() + 0.1:
            first, last = (s * y + z for s, z in lines)
            out.append(strip.at([first, last, last, first], [y - 0.25, y - 0.25, y + 0.25, y + 0.25]))
    return np.array(out)


class Filters:
    """The oriented filters, one set for all junctions: their transforms are worked out once per picture size."""

    def __init__(self, kernels: np.ndarray) -> None:
        self.kernels, self._shape, self._waves = kernels, None, None

    def __call__(self, picture: np.ndarray):
        """Yields each kernel's answer over the picture."""
        k = self.kernels.shape[-1]
        shape = tuple(next_fast_len(n + k - 1, real=True) for n in picture.shape)
        if shape != self._shape:
            self._shape, self._waves = shape, [rfft2(q, shape) for q in self.kernels]
        wave, h = rfft2(picture, shape), k // 2
        for w in self._waves:
            yield irfft2(wave * w, shape)[h : h + picture.shape[0], h : h + picture.shape[1]]


def crossing_filters() -> Filters:
    r = np.arange(-14, 15) * STEP
    x, y = np.meshgrid(r, -r)
    out = []
    for t in ANGLES:
        u, v = x * np.cos(t) + y * np.sin(t), -x * np.sin(t) + y * np.cos(t)
        envelope = np.exp(-((u / 0.9) ** 2) / 2 - (v / 1.15) ** 2 / 2)
        envelope /= envelope.sum()
        for p in SPACED:
            q = envelope * np.exp(2j * np.pi * v / p)
            q -= envelope * q.sum()
            out += [q.real, q.imag]
    return Filters(np.array(out))


def anywhere(points: np.ndarray, white: np.ndarray, on: np.ndarray, filters: Filters) -> list[Crossing]:
    """The crossings on a junction's surface, in every direction. points, white: a picture of it (Photos.grid); on: its
    pixels on the road."""
    white = np.where(np.isfinite(white), white, np.nanmedian(white)) if np.isfinite(white).any() else np.zeros(on.shape)
    high = white - gaussian_filter(white, 5)
    usual = np.sqrt(gaussian_filter(high**2, 7)) + 3
    best, which = np.zeros(white.shape), np.zeros(white.shape, int)
    answers = filters(high)
    for i, real in enumerate(answers):
        a = 2 * np.hypot(real, next(answers))
        k = a > best
        best[k], which[k] = a[k], i
    spots, n = label(on & (best > 7) & (best / usual > 0.62))
    out = []
    for z in range(1, n + 1):
        here = spots == z
        if here.sum() * STEP**2 < 2.2:
            continue
        w, k, p = best[here], which[here], points[here]
        turn = (w * np.exp(2j * ANGLES[k // len(SPACED)])).sum()
        if abs(turn) / w.sum() < 0.8 or w.max() < 13.8 or (best / usual)[here].max() < 0.74:
            continue
        t = np.angle(turn) / 2
        d, across = np.array([np.cos(t), np.sin(t)]), np.array([-np.sin(t), np.cos(t)])
        mid = (p * w[:, None]).sum(0) / w.sum()
        lo, hi = np.percentile((p - mid) @ across, [3, 97])
        pitch = float(np.median(np.array(SPACED)[k % len(SPACED)]))
        long = np.clip(np.ptp(np.percentile((p - mid) @ d, [5, 95])) + 1.2, 2.2, 5) / 2
        count = max(4, int(round((hi - lo + 0.8) / pitch)))
        mid = mid + across * (lo + hi) / 2
        at = (np.arange(count) - (count - 1) / 2) * pitch
        corner = lambda y, e: mid + across * y + d * e  # noqa: E731, B023
        bands = [
            [corner(q - 0.25, -long), corner(q - 0.25, long), corner(q + 0.25, long), corner(q + 0.25, -long)]
            for q in at
        ]
        out.append(Crossing(np.array(bands), anywhere=True, fit=float(w.max())))
    return out


class _Model:
    """A crossing as eight numbers, in a frame at its middle whose x is along the bands as first seen: [angle (degrees),
    fan, pitch, phase, and the ends' lines: where each starts and how it slants]."""

    def __init__(self, found: Crossing, photos) -> None:
        b = found.bands
        self.photos, self.mid = photos, found.middle
        a = (b[:, 1:3].mean(1) - b[:, [0, 3]].mean(1)).mean(0)
        self.long = float(np.hypot(*a))
        self.a = a / self.long
        self.half = float(np.hypot(*(b[0].mean(0) - b[-1].mean(0)))) / 2
        reach = min(max(self.half, self.long / 2) + 3.2, 10)
        r = np.arange(-reach, reach + 0.01, FINE)
        q = self.mid + np.stack(np.broadcast_arrays(r[None, :], -r[:, None]), -1)
        g = photos.white(q)
        g = np.where(np.isfinite(g), g, np.nanmedian(g) if np.isfinite(g).any() else 0)
        self.x, self.y = (q - self.mid) @ self.a, (q - self.mid) @ np.array([-self.a[1], self.a[0]])
        g = gaussian_filter(g, 0.07 / FINE)
        self.seen = np.clip(g - gaussian_filter(g, 0.7 / FINE, truncate=2.5), -30, 45)

    def axes(self, degrees: float) -> tuple[np.ndarray, np.ndarray]:
        t = np.radians(degrees)
        d = np.array([self.a[0] * np.cos(t) - self.a[1] * np.sin(t), self.a[0] * np.sin(t) + self.a[1] * np.cos(t)])
        return d, np.array([-d[1], d[0]])

    def loss(self, q, first: int, last: int, near) -> float:
        """How badly the painted model matches the photo (-1: exactly)."""
        angle, fan, pitch, phase, a0, a1, b0, b1 = q
        if not 0.85 < pitch < 1.2 or abs(fan) > 0.05 or abs(angle) > 50 or max(abs(a1), abs(b1)) > 1 or b0 - a0 < 1.8:
            return 1.0
        t = np.radians(angle)
        rows, cols = near
        px, py = self.x[rows, cols], self.y[rows, cols]
        x = px * np.cos(t) + py * np.sin(t)
        y = (-px * np.sin(t) + py * np.cos(t)) / np.maximum(1 + fan * x, 0.3)
        at = phase + np.clip(np.round((y - phase) / pitch), first, last) * pitch
        edge = lambda v: np.clip(v / (2 * FINE) + 0.5, 0, 1)  # noqa: E731
        m = edge(0.25 - np.abs(y - at)) * edge(x - (a0 + a1 * at)) * edge(b0 + b1 * at - x)
        m = gaussian_filter(m, 0.1 / FINE)
        m = m - gaussian_filter(m, 0.7 / FINE, truncate=2.5)
        g = self.seen[rows, cols]
        m, g = m - m.mean(), g - g.mean()
        match = (m * g).sum() / np.sqrt((m**2).sum() * (g**2).sum() + 1e-9)
        return -match + 0.9 * (b1 - a1) ** 2 + 45 * fan**2 + 0.02 * (a1 + b1) ** 2

    def window(self, middle: float, half: float, long: float) -> tuple[slice, slice]:
        """The part of the picture that holds the crossing, as slices."""
        k = (np.abs(self.y - middle) < half) & (np.abs(self.x) < long)
        rows, cols = np.flatnonzero(k.any(1)), np.flatnonzero(k.any(0))
        return slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1)

    def improve(self, q, first, last, near, sizes, steps):
        start = np.vstack([q, q + np.diag(sizes)])
        options = {"maxfev": steps, "initial_simplex": start, "xatol": 1e-3, "fatol": 1e-4}
        return minimize(self.loss, q, args=(first, last, near), method="Nelder-Mead", options=options)

    def starts(self) -> list[tuple]:
        """The likeliest (angle, pitch, phase), from the middle of the bands."""
        t = np.arange(-0.3 * self.long, 0.31 * self.long, STEP)
        y = np.arange(-self.half, self.half + 0.01, 0.1)
        pitches, found = np.arange(0.9, 1.14, 0.02), []
        for angle in range(-40, 41, 2):
            d, n = self.axes(angle)
            h = np.median(self.photos.white(self.mid + t[None, :, None] * d + y[:, None, None] * n), 1)
            h = np.nan_to_num(h)
            h = h - gaussian_filter1d(h, 6)
            c = (h * np.exp(-2j * np.pi * y / pitches[:, None])).mean(1)
            k = int(np.abs(c).argmax())
            phase = -np.angle(c[k]) / (2 * np.pi) * pitches[k]
            found.append((abs(c[k]) * (1 - 0.004 * abs(angle)), angle, pitches[k], phase))
        found.sort(reverse=True)
        out: list[tuple] = []
        for f in found:
            if all(abs(f[1] - g[1]) >= 5 for g in out):
                out.append(f)
        return [f[1:] for f in out[:4]]

    def ends(self, q, j) -> tuple[float, float, float]:
        y = q[3] + j * q[2]
        return y, q[4] + q[5] * y, q[6] + q[7] * y

    def paint(self, q, j) -> tuple[float, float, bool]:
        """(band j's paint over the asphalt of the gaps beside it, as a share of it; that asphalt; whether something
        stands there)."""
        y, lo, hi = self.ends(q, j)
        x = np.linspace(lo + 0.3, max(hi - 0.3, lo + 0.5), 14)
        d, n = self.axes(q[0])
        at = lambda v: self.photos.white(self.mid + x[:, None] * d + (v * (1 + q[1] * x))[:, None] * n)  # noqa: E731
        over = np.minimum(at(y - q[2] / 2), at(y + q[2] / 2))
        ground = float(np.nanmedian(over)) if np.isfinite(over).any() else 0.0
        seen = np.nan_to_num(at(y) - over)
        return float(np.median(seen)) / max(ground, 40), ground, bool(np.std(np.nan_to_num(over)) > 28)


def fit(found: Crossing, photos, road) -> Crossing | None:
    """The crossing as the photo shows it, the bands that are there with their wear."""
    m = _Model(found, photos)
    n = max(3, int(round(2 * m.half)))
    first, last = -(n // 2), -(n // 2) + n
    near = m.window(0.0, m.half + 1.6, m.long / 2 + 2.6)
    tries = []
    for angle, pitch, phase in m.starts():
        for s in (-0.5, -0.25, 0, 0.25, 0.5):
            q = np.array([angle, 0, pitch, phase, -m.long / 2, s, m.long / 2, s])
            tries.append((m.loss(q, first, last, near), tuple(q)))
    tries.sort()
    got = [
        m.improve(np.array(q), first, last, near, (4, 0.01, 0.03, 0.15, 0.5, 0.2, 0.5, 0.2), 300) for _, q in tries[:4]
    ]
    best = min(got, key=lambda r: r.fun)
    q = best.x

    def on_road(j) -> bool:
        y, lo, hi = m.ends(q, j)
        d, across = m.axes(q[0])
        return bool(road.lanes((m.mid + (lo + hi) / 2 * d + y * across)[None], 0.4)[0])

    for _ in range(2):
        js = list(range(first - 4, last + 5))
        paint = {j: m.paint(q, j)[0] for j in js}
        core = [j for j in js if first <= j <= last]
        top = np.percentile([paint[j] for j in core], 75)
        good = {j for j in js if paint[j] > 0.28 * top and (paint[j] > 0.6 * top or on_road(j))}
        if not good & set(core):
            return None
        first, last = min(good & set(core)), max(good & set(core))
        while first - 1 in good or (first - 2 in good and on_road(first - 1)):
            first -= 1
        while last + 1 in good or (last + 2 in good and on_road(last + 1)):
            last += 1
        near = m.window(q[3] + (first + last) / 2 * q[2], (last - first) / 2 * q[2] + 1.2, m.long / 2 + 2.2)
        best = m.improve(q, first, last, near, (2, 0.006, 0.02, 0.08, 0.3, 0.12, 0.3, 0.12), 500)
        q = best.x

    looks = [m.paint(q, j) for j in range(first, last + 1)]
    over, ground = np.array([x[0] for x in looks]), np.array([x[1] for x in looks])
    usual = np.median(ground)
    sure = np.array([abs(g - usual) <= 0.3 * usual and not hidden for _, g, hidden in looks])
    if sure.any():  # a car on a band: as worn as its neighbours
        i = np.arange(len(over))
        over = np.interp(i, i[sure], over[sure])
    d, across = m.axes(q[0])
    bands, wear = [], []
    for j, x in zip(range(first, last + 1), over, strict=True):
        y, lo, hi = m.ends(q, j)
        if hi - lo < 0.8:
            continue
        corner = lambda e, w: m.mid + e * d + (y * (1 + q[1] * e) + w) * across  # noqa: E731, B023
        bands.append([corner(lo, -0.25), corner(hi, -0.25), corner(hi, 0.25), corner(lo, 0.25)])
        wear.append(wear_of(x))
    if len(bands) < 3:
        return None
    return Crossing(np.array(bands), wear, found.anywhere, -float(best.fun), float(q[2]))


def believed(c: Crossing) -> bool:
    """Whether what was found is a crossing: its bands' size and pitch, how well it fits; more is asked of what the search
    in every direction found."""
    long = np.hypot(*(c.bands[:, 1] - c.bands[:, 0]).T)
    if c.anywhere:
        size = long.min() >= 2.3 and long.max() <= 4.6
        return len(c.bands) >= 4 and 0.95 <= c.pitch <= 1.07 and size and c.fit >= 0.35
    return len(c.bands) >= 4 and 0.9 <= c.pitch <= 1.1 and long.max() <= 10 and c.fit >= 0.3


def _band_paint(band: np.ndarray, step: np.ndarray, photos) -> tuple[float, float]:
    a, b = (band[0] + band[3]) / 2, (band[1] + band[2]) / 2
    x = np.linspace(0.12, 0.88, 14)[:, None]
    at = lambda k: photos.white(a + (b - a) * x + step * k)  # noqa: E731
    ground = np.nan_to_num(np.minimum(at(-0.5), at(0.5)))
    return float(np.median(np.nan_to_num(at(0)) - ground)), float(np.median(ground))


def across_road(c: Crossing, photos, road, others: list[Crossing]) -> Crossing | None:
    """The crossing from one edge of the road to the other; None when it is one of `others` seen again."""
    taken = lambda p, grow=0.0: np.any([o.holds(p, grow) for o in others], axis=0) if others else np.zeros(len(p), bool)  # noqa: E731
    if taken(c.bands.mean(1)).mean() > 0.4:
        return None
    bands, wear = list(c.bands), list(c.wear)
    middles = c.bands.mean(1)
    step = (middles[-1] - middles[0]) / (len(bands) - 1)
    usual = np.median([_band_paint(b, step, photos)[1] for b in bands])
    for way in (-1, 1):
        ahead = bands[0 if way < 0 else -1].mean(0) + way * np.arange(1, 21)[:, None] * step
        free = ~taken(ahead, 0.3)
        reach, of_stage = road.lanes(ahead) & free, road.band(ahead) & free
        n = 20 if reach.all() else int(np.argmin(reach))
        n = min(n, max(3, 20 if of_stage.all() else int(np.argmin(of_stage))))  # not along a side road's mouth
        if n > 8:
            n = 3 if c.fit < 0.4 else 0
        if c.anywhere:
            n = min(n, 2)
        for _ in range(n):
            e, inner = (bands[0], bands[1]) if way < 0 else (bands[-1], bands[-2])
            new = 2 * e - inner
            over, ground = _band_paint(new, step, photos)
            hidden = abs(ground - usual) > 0.3 * usual
            w = wear[0 if way < 0 else -1] if hidden else wear_of(over / max(ground, 40))
            at = 0 if way < 0 else len(bands)
            bands.insert(at, new)
            wear.insert(at, w)
    middles = np.array([b.mean(0) for b in bands])
    keep = np.flatnonzero(road.on(middles, 0.6) & ~taken(middles, 0.3))
    if len(keep) < 4:
        return None
    return Crossing(np.array([bands[i] for i in keep]), [wear[i] for i in keep], c.anywhere, c.fit, c.pitch)


def apart(found: list[Crossing], m: float) -> list[Crossing]:
    """One of those less than `m` metres from each other, the first ones first."""
    out: list[Crossing] = []
    for c in found:
        if all(np.hypot(*(c.middle - o.middle)) > m for o in out):
            out.append(c)
    return out
