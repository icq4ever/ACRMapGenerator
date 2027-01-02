"""The lines along a road read in the aerial photo: the centre line, its arrows, the dashes along the edges.

The road is unrolled: a row of the photo's colours across it every STEP m (Strip). A painted line is a ridge there, brighter
than the asphalt on both sides of it, alike on both, and white. Its track is the path along the road that gathers the most
of it (dynamic programming), its painted runs are told by strength, their kind by their beat (KINDS: France's 3 m dashes).

A line is kept where it is sure (long, or dashes at their beat), then carried on from there through what hides it (trees,
cars, shadows), never over asphalt the photo shows bare. Its wear is its brightness against the asphalt beside it: a ratio,
since a shadow darkens both.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, median_filter, percentile_filter, uniform_filter1d
from scipy.spatial import cKDTree

from ..core.curve import arc_length, left_normals

STEP = 0.2  # m between rows: the photo's pixel
ACROSS = 0.1  # m between samples across
OFF = np.linspace(-8.0, 8.0, 161)  # m left of the road's middle line
PERIOD = {"3/1.3": 4.33, "3/3.5": 6.5, "3/10": 13.0}  # m: a 3 m dash and its gap
DASH = 15  # rows of a dash
FAINT = 0.07  # brighter than the asphalt by this share of it: paint, perhaps
NARROW = 4.2  # m of asphalt under which a road has no centre line
WIDTH = 0.12  # m of a centre line
EDGE_WIDTH = 0.15
SEEN = 3.0  # m of photo either side of the middle line a road is read with
ROW = 7  # dashes along an edge from which they are a line
TESTED = 25.0  # m of solid line from which dashes beside it are looked for
BLOCK = 6000  # rows worked on at once
FLOOR = 8.0  # brighter than the road beside it (0-255): a dash along an edge
EDGE_REACH = 1.2  # m from where an edge line is due
BEATS = 90  # rows over which dashes are told by their beat, at best
BEATS_LEAST = 65
ALONE = 8.0  # m of solid line that are one without others near
HOLE = 150.0  # m between two pieces of a line, up to which it is the same one
DIP = 10.0  # m of a road too narrow for a line, up to which the line goes on
HIDDEN_LONG = 16.0  # m: more than a dash and its gap, whose shade is no proof of anything
BARE_LONG = 12.0  # m of bare asphalt from which there is no line: more than the gap between two dashes
SHADE = 90.0  # (0-255) IGN's sunlit asphalt is over 110, trees and their shade under 80
LEAVES = 8.0  # greener than grey (0-255)
SAME = 0.45  # m aside: the same dashes
OFF_CENTRE = 1.8  # m from the centre line: nearer, it is that line
BEND = 0.02  # what a track pays per 0.1 m aside, each metre
STIFF = 0.05  # the same, for the track that tells where the first one jumps to another line
EVEN = 5.0  # m along over which a line's place beside the middle of the road is evened out
EVEN_MIDDLE = 4.0  # m along, for that middle
EVEN_SIDE = 3.0  # m along, for a side road's line, whose mapped road is less sure
EASE = 8.0  # m along over which a line moves between its own place and the middle
WIDER = 100.0  # m along: where the road is wider for less than half of it, as at a bus stop, its middle does not move
APART = 0.9  # m from the middle from which a line is painted beside it, as before an island: nearer, it is on it
APART_LONG = 15.0  # m of it, at least, once evened out
APART_PAINT = 5.0  # m of paint there, at least: more than one dash, which may be misread
CONFIRMED = 0.5  # m from the middle of the asphalt in the photo that such a line has at least
ON_IT = 0.1  # m from the middle where such a line is back on it
LANE = 2.0  # m of road left on its narrow side, else it is the road that was drawn beside the real one
EACH_WAY = 30.0  # m such a line goes on for, nearer the middle, before and after
JOINS = 15.0  # m before and after what a line meets as painted, where it keeps its place


@dataclass
class Strip:
    """A road unrolled. centre, normal (n, 2); rgb (n, 161, 3) uint8; left, right: the built half widths; read: per row,
    whether lines are looked for there."""

    centre: np.ndarray
    normal: np.ndarray
    rgb: np.ndarray
    left: np.ndarray
    right: np.ndarray
    read: np.ndarray

    def __len__(self) -> int:
        return len(self.centre)

    def at(self, rows, off) -> np.ndarray:
        """Map points at (fractional) rows, off m to the left."""
        i = np.arange(len(self))
        c = np.column_stack([np.interp(rows, i, self.centre[:, k]) for k in (0, 1)])
        n = np.column_stack([np.interp(rows, i, self.normal[:, k]) for k in (0, 1)])
        return c + n * np.broadcast_to(np.asarray(off, float), (len(c),))[:, None]


@dataclass
class Line:
    """A line's track (m left of the strip's middle, per row) and its painted runs [(first row, last row, kind, wear)]."""

    track: np.ndarray
    runs: list[tuple]
    aside: np.ndarray | float = 0.0  # m to add to the track where the line is drawn (laid())


def unroll(line: np.ndarray, photos, width, read) -> Strip | None:
    """The road along `line`; width(points, normals, metres) -> (left, right) half widths there, read(points, metres) ->
    bool."""
    s = arc_length(line)
    t = np.arange(0.0, s[-1], STEP)
    if len(t) < 40:
        return None
    c = np.column_stack([gaussian_filter1d(np.interp(t, s, line[:, k]), 10, mode="nearest") for k in (0, 1)])
    n = left_normals(c)
    rgb = np.zeros((len(t), len(OFF), 3), np.uint8)
    seen = np.zeros(len(t), bool)
    for a in range(0, len(t), 1000):
        q = photos.rgb(c[a : a + 1000, None] + OFF[None, :, None] * n[a : a + 1000, None])
        seen[a : a + 1000] = np.isfinite(q[:, np.abs(OFF) < SEEN + 0.05]).all(axis=(1, 2))
        rgb[a : a + 1000] = np.nan_to_num(q).clip(0, 255).round()
    left, right = width(c, n, t)
    return Strip(c, n, rgb, left, right, read(c, t) & seen)


def runs_of(on: np.ndarray, gap: float = 0.7, least: float = 1.2) -> list[tuple[int, int]]:
    """[(a, b)] where `on`, joined over less than `gap` m, at least `least` m long."""
    d = np.flatnonzero(np.diff(np.r_[0, np.asarray(on, np.int8), 0]))
    out: list[list[int]] = []
    for a, b in zip(d[::2], d[1::2], strict=True):
        if out and (a - out[-1][1]) * STEP < gap:
            out[-1][1] = int(b)
        else:
            out.append([int(a), int(b)])
    return [(a, b) for a, b in out if (b - a) * STEP >= least]


def asphalt(strip: Strip) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The band of asphalt in the photo, whatever the line's own error: (left edge, right edge, how alike it is) per row.
    The path of (middle, width) along the road over what has the road's own colour."""
    rows = 5
    n = len(strip) // rows
    widths, off = np.arange(2.6, 9.1, 0.4), OFF[::2]
    u = np.stack([np.median(strip.rgb[i * rows : (i + 1) * rows, ::2], axis=0) for i in range(n)]).astype(np.float32)
    u = uniform_filter1d(u, 3, axis=0)
    light = u.mean(2)
    tint = np.stack([u[..., 0] - u[..., 2], u[..., 1] - (u[..., 0] + u[..., 2]) / 2], -1)
    mid = np.abs(off) < 1.5
    ref = median_filter(np.median(light[:, mid], 1), 15)
    grey = np.median(tint[:, mid].reshape(-1, 2), 0)
    dark = (light - ref[:, None]) / np.maximum(ref[:, None], 50)
    turned = np.hypot(*np.moveaxis(tint - grey, -1, 0))
    like = np.clip(1 - np.maximum(np.abs(dark) / 0.11, turned / 8), -1, 1)
    like[(dark < -0.25) & (turned < 14)] = 0  # in the shade: nothing told
    total = np.c_[np.zeros(n), np.cumsum(like, 1) * 0.2]
    usual_w = np.median(strip.left + strip.right)
    usual_m = np.median((strip.left - strip.right) / 2)
    score = np.full((n, len(off), len(widths)), -1e6, np.float32)
    for j, w in enumerate(widths):
        h = int(round(w / 2 / 0.2))
        i = np.arange(h, len(off) - h)
        score[:, i, j] = 2 * (total[:, i + h] - total[:, i - h]) - total[:, -1:]
        score[:, i, j] -= 0.15 * np.abs(off[i] - usual_m) + 0.12 * abs(w - usual_w)
    moves = [(0, 0)] + [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]
    best, back = score[0], []
    for t in range(1, n):
        came = np.stack([np.roll(best, m, (0, 1)) - 0.5 * (abs(m[0]) + abs(m[1])) for m in moves])
        k = came.argmax(0)
        back.append(k.astype(np.int8))
        best = np.take_along_axis(came, k[None], 0)[0] + score[t]
    i, j = np.unravel_index(best.argmax(), best.shape)
    path = [(i, j)]
    for k in reversed(back):
        a, b = moves[k[i, j]]
        i, j = (i - a) % len(off), (j - b) % len(widths)
        path.append((i, j))
    path = np.array(path[::-1])
    m, w = gaussian_filter1d(off[path[:, 0]], 2.0), gaussian_filter1d(widths[path[:, 1]], 2.0)
    inside = np.abs(off[None] - m[:, None]) < w[:, None] / 2
    sure = (like * inside).sum(1) / np.maximum(inside.sum(1), 1)
    x, y = np.arange(len(strip)), np.arange(n) * rows + 2
    return np.interp(x, y, m + w / 2), np.interp(x, y, m - w / 2), np.interp(x, y, sure)


def _beside(x: np.ndarray, k: int) -> np.ndarray:
    return np.take(x, np.clip(np.arange(x.shape[1]) + k, 0, x.shape[1] - 1), axis=1)


@dataclass
class Evidence:
    """Where a strip may have a centre line, and how much each point looks like one."""

    strip: Strip
    middle: np.ndarray  # m left, of the asphalt
    width: np.ndarray
    use: np.ndarray  # rows wide enough, on asphalt
    asphalt: np.ndarray  # rows on asphalt, whatever hides it
    lane: np.ndarray  # (n, m): where across the road the line can be
    paint: np.ndarray  # (n, m): brighter than both sides, as a share of the asphalt
    clear: np.ndarray  # (n, m): the asphalt beside is even: what is there would show
    ground: np.ndarray  # (n, m): the brightness beside
    white: np.ndarray  # (n, m): the darkest band
    seen_middle: np.ndarray  # m left, of the asphalt in the photo alone

    def along(self, what: np.ndarray, track: np.ndarray, wide: int = 0) -> np.ndarray:
        """what under the track, the most within `wide` samples of it."""
        i, j = np.arange(len(track)), column(track)
        return np.max([what[i, j + k] for k in range(-wide, wide + 1)], axis=0)


def column(track: np.ndarray) -> np.ndarray:
    return np.clip(np.round((track - OFF[0]) / ACROSS).astype(int), 2, len(OFF) - 3)


def evidence(strip: Strip, edges, two_ages: bool, seen_middle: np.ndarray | None = None) -> Evidence:
    """edges: asphalt()'s. two_ages: a strong line also counts between two asphalts that differ (laid one lane at a time)."""
    left, right, sure = edges
    width, middle = left - right, (left + right) / 2
    n, m = len(strip), len(OFF)
    paint, ground = np.empty((n, m), np.float32), np.empty((n, m), np.float32)
    white, clear = np.empty((n, m), np.float32), np.empty((n, m), bool)
    for a in range(0, n, BLOCK):
        lo, hi = max(0, a - 20), min(n, a + BLOCK + 20)
        rgb = strip.rgb[lo:hi].astype(np.float32)
        dim = rgb.min(2)
        x = gaussian_filter1d(uniform_filter1d(dim, 2, axis=1), 1.2, axis=0)
        around = {k: _beside(x, k) for k in (5, 7, 9, 11, -5, -7, -9, -11)}
        l_side = np.median([around[k] for k in (5, 7, 9, 11)], 0)
        r_side = np.median([around[-k] for k in (5, 7, 9, 11)], 0)
        most = np.maximum(l_side, r_side)
        over = np.minimum(x - l_side, x - r_side)
        spread = np.max(list(around.values()), 0) - np.min(list(around.values()), 0)
        apart = np.abs(l_side - r_side)
        even = (apart < np.maximum(0.10 * most, 7)) & (spread < np.maximum(0.22 * most, 16))
        yellow = rgb[..., 0] - rgb[..., 2]
        grey = np.abs(yellow - np.median([_beside(yellow, k) for k in (6, 9, -6, -9)], 0)) < 16
        share = over / np.maximum(np.minimum(l_side, r_side), 40)
        ok = even & grey
        if two_ages:
            ok |= (share > 0.12) & (apart < 0.22 * most) & (spread < 0.32 * most) & grey
        k = slice(a - lo, min(a + BLOCK, n) - lo)
        to = slice(a, min(a + BLOCK, n))
        paint[to] = np.where(ok, share, -0.02)[k]
        ground[to], white[to], clear[to] = ((l_side + r_side) / 2)[k], dim[k], even[k]
    use = strip.read & (width > NARROW) & (sure > 0.1)
    half = np.clip(width / 2 - 1.8, 0.3, 1.6)
    lane = np.abs(OFF[None] - middle[:, None]) <= half[:, None]
    return Evidence(
        strip,
        middle,
        width,
        use,
        (width > NARROW) & (sure > 0.1),
        lane,
        paint,
        clear,
        ground,
        white,
        middle if seen_middle is None else seen_middle,
    )


def _track(gain: np.ndarray, middle: np.ndarray, less: float, floor: float, pull: float, bend=BEND) -> np.ndarray:
    """The path along the road with the most gain (less `less`, `floor` at least), `pull` per m away from the middle."""
    rows = 5
    n = len(gain) // rows
    u = np.clip(gain[: n * rows] - less, floor, 0.25).reshape(n, rows, -1).mean(1)
    u = u - pull * np.abs(OFF[None] - middle[2 : n * rows : rows][:n, None])
    best, back, k = u[0], [], np.arange(u.shape[1])
    for i in range(1, n):
        came = np.stack([np.roll(best, d) - bend * abs(d) for d in (-2, -1, 0, 1, 2)])
        b = came.argmax(0)
        back.append(b)
        best = u[i] + came[b, k]
    p = [int(best.argmax())]
    for b in reversed(back):
        p.append(int(np.clip(p[-1] - (b[p[-1]] - 2), 0, len(k) - 1)))
    return gaussian_filter1d(np.interp(np.arange(len(gain)), np.arange(n) * rows + 2, OFF[p[::-1]]), 5)


def _without_jumps(track: np.ndarray, stiff: np.ndarray, bare: np.ndarray) -> np.ndarray:
    """The track, but the stiff one over each stretch where they part by a lane's share: worn or hidden paint had been
    left for brighter paint beside it. Where the stiff one is mostly on bare asphalt, longer than a gap between dashes,
    the line did move. bare: rows where it is."""
    empty = np.zeros(len(track), bool)
    for a, b in runs_of(bare, gap=0.5, least=BARE_LONG):
        empty[a:b] = True
    out, apart = track.copy(), np.abs(track - stiff)
    for a, b in runs_of(apart > 0.1, gap=0.0, least=0.0):
        far = apart[a:b] > 0.4  # m: nearer, both see the same paint
        if apart[a:b].max() > 0.8 and empty[a:b][far].mean() < 0.5:
            out[a:b] = stiff[a:b]
    return out


def beat(r: np.ndarray) -> tuple[float, float, float]:
    """(how well, period m, phase m) of the 3 m dashes that fit r best."""
    x, q = np.arange(len(r)) * STEP, np.clip(r, 0, 0.2)
    best = (0.0, 0.0, 0.0)
    for period in np.r_[np.arange(4.1, 4.6, 0.05), np.arange(6.2, 6.9, 0.1), np.arange(12.5, 13.6, 0.1)]:
        c = ((q - q.mean()) * np.exp(-2j * np.pi * x / period)).mean()
        full = np.sin(np.pi * 3 / period) * period / np.pi / 3 * 2
        fit = 2 * abs(c) / max(q.mean(), 0.012) / (full + 1e-9)
        if fit > best[0]:
            best = (float(fit), float(period), float((-np.angle(c) / (2 * np.pi) * period) % period))
    return best


def _cut_dashes(a: int, b: int, period: float, phase: float) -> list[tuple[int, int]]:
    """The dashes of a run where short gaps were bridged."""
    long = (b - a) * STEP
    at = np.arange(phase - 1.5 - period, long, period)
    return [
        (a + int(max(q, 0) / STEP), a + int(min(q + 3, long) / STEP)) for q in at if min(q + 3, long) - max(q, 0) > 1
    ]


def wear_of(over: float) -> int:
    """1 (clear) to 5 (nearly gone), of paint brighter than the ground by `over` of it."""
    return 1 + int(np.searchsorted([-0.42, -0.33, -0.24, -0.15], -over, side="right"))


# --- the stage's own road -------------------------------------------------------------------------------------------


def main_centre(strip: Strip, crossed) -> tuple[Line, Evidence]:
    """The stage's centre line. crossed(points) -> bool: on a pedestrian crossing."""
    left, right, _ = asphalt(strip)
    built, seen_middle = (strip.left, -strip.right), _middle(left, -right)
    one_lane = left - right < 0.7 * (strip.left + strip.right)  # the asphalt laid one lane at a time
    seen_middle = np.where(one_lane, (strip.left - strip.right) / 2, seen_middle)
    # the wider of the road built and the asphalt seen: one lane alone is not the road
    left = np.minimum(gaussian_filter1d(np.maximum(built[0], left), 8), built[0] + 3.5)
    right = np.maximum(gaussian_filter1d(np.minimum(built[1], right), 8), built[1] - 3.5)
    ev = evidence(strip, (left, right, np.ones(len(strip))), two_ages=True, seen_middle=seen_middle)
    seen = np.where(ev.lane & ev.use[:, None], ev.paint, -0.05)
    track = _track(seen, ev.middle, 0.07, -0.004, 0.002)
    # regular dashes beside the path found draw it to them
    near = np.clip(np.round((track[:, None] - OFF[0]) / ACROSS).astype(int) + np.arange(-26, 27), 0, len(OFF) - 1)
    f = np.where(np.take_along_axis(ev.lane, near, 1), np.take_along_axis(ev.paint, near, 1), 0).clip(0, 0.3)
    x, rhythm = np.arange(len(strip)) * STEP, np.zeros(near.shape)
    for period in (12.8, 13.0, 13.2, 4.28, 4.33, 4.38):
        q = np.exp(-2j * np.pi * x / period)[:, None]
        c = uniform_filter1d((f * q).real, 300, axis=0) + 1j * uniform_filter1d((f * q).imag, 300, axis=0)
        rhythm = np.maximum(rhythm, np.pi * np.abs(c) / np.sin(np.pi * 3 / period))
    more = np.zeros_like(seen)
    np.put_along_axis(more, near, np.clip(rhythm - 0.09, 0, 0.2).astype(more.dtype), 1)
    gain = seen + 0.8 * np.where(ev.lane, more, 0)
    track, stiff = (_track(gain, ev.middle, 0.07, -0.004, 0.002, bend) for bend in (BEND, STIFF))
    track = _without_jumps(track, stiff, ev.along(ev.clear, stiff) & (ev.along(ev.paint, stiff, 1) < 0.025))

    gain, weak = ev.along(seen, track, 1), ev.along(ev.paint, track, 1)
    ground = ev.along(ev.ground, track)
    raw = (ev.along(ev.white, track, 1) - ground) / np.maximum(ground, 40)
    raw = np.where(ev.along(ev.lane, track) & ev.use, raw, -0.02)
    even = gaussian_filter1d(raw, 0.7)
    usual = np.percentile(
        np.lib.stride_tricks.sliding_window_view(np.pad(even, 75, mode="edge"), 151)[:, ::3][: len(even)], 90, axis=1
    )
    on = (gain > FAINT) & (even > np.maximum(FAINT, 0.5 * usual))
    keep = _sure(_name(_split(runs_of(on, 0.55, 1.4), raw)), track, weak, ev)
    keep = _over_pale(keep, track, ev.middle)
    bare = ev.along(ev.clear, track) & ev.use & (weak < 0.025)
    stop = crossed(strip.centre + strip.normal * track[:, None])
    found = _carry_on(keep, bare, ev.asphalt, stop)
    found = _put_back(_mixed(found, _ridge_along(strip, track)))
    return Line(track, _worn(found, strip, track)), ev


def _split(runs, raw) -> list[tuple]:
    """Long runs looked at by 40 m: solid, or short dashes run together."""
    out: list[tuple] = []
    for a, b in runs:
        long = (b - a) * STEP
        if long <= 7:
            out.append((a, b, "solid" if long > 5.4 else "?"))
            continue
        cut = np.linspace(a, b, max(1, round(long / 40)) + 1).astype(int)
        for u, v in zip(cut, cut[1:], strict=False):
            fit, period, phase = beat(raw[u:v])
            if long > 9 and fit > (0.22 if v - u > 90 else 0.3) and 4.1 <= period < 4.6:
                out += [(*q, "3/1.3") for q in _cut_dashes(int(u), int(v), period, phase)]
            elif out and out[-1][2] == "solid" and out[-1][1] == u:
                out[-1] = (out[-1][0], int(v), "solid")
            else:
                out.append((int(u), int(v), "solid"))
    return out


def _name(runs: list[tuple]) -> list[tuple]:
    """Each short run's kind: the beat it keeps with the others."""
    c = np.array([(a + b) / 2 * STEP for a, b, _ in runs])
    long = np.array([(b - a) * STEP for a, b, _ in runs])
    short = (long > 1.6) & (long < 5.2)
    out = []
    for i, (a, b, kind) in enumerate(runs):
        if kind != "solid":
            d = np.abs(c - c[i])
            hits = {
                k: sum(int(((np.abs(d - m * p) < 0.35 + 0.03 * m * p) & short).sum()) for m in (1, 2, 3))
                for k, p in PERIOD.items()
            }
            beside = [k for k, p in PERIOD.items() if ((np.abs(d - p) < 0.5) & short).any()]
            kind = beside[0] if beside else max(hits, key=hits.get)
            if not beside and hits[kind] < 2:
                kind = "?"
        out.append((a, b, kind))
    return out


def _sure(runs, track, weak, ev: Evidence) -> list[tuple]:
    """[(a, b, kind, strength)] of the runs that are a line: long, or in a row."""
    inside = np.abs(track - ev.middle) <= np.maximum(ev.width / 2 - 1.7, 0.35)
    keep = []
    for i, (a, b, kind) in enumerate(runs):
        strength, long = float(np.median(weak[a:b])), (b - a) * STEP
        if inside[a:b].mean() < 0.7:
            continue
        row = sum(q[2] == kind and abs(q[0] + q[1] - a - b) / 2 * STEP < 60 for q in runs[max(0, i - 6) : i + 7])
        if kind == "solid" and ((long > 20 and strength > 0.075) or (long > ALONE and strength > 0.125)):
            keep.append((a, b, kind, strength))
        elif kind in PERIOD and row >= 3 and strength > 0.075:
            keep.append((a, b, kind, strength))
    usual = lambda a: np.median([q[3] for q in keep if abs(q[0] - a) * STEP < 250])  # noqa: E731
    return [q for q in keep if not (q[2] == "solid" and q[3] < 0.11 and q[3] < 0.45 * usual(q[0]))]


def _over_pale(keep, track, middle) -> list[tuple]:
    """Between two sure rows of long dashes a pale streak is no line: the dashes go on, at their beat."""
    i = 0
    while i < len(keep):
        if keep[i][2] != "3/10":
            i += 1
            continue
        e = i + 1
        while e < len(keep) and keep[e][2] != "3/10":
            e += 1
        between = keep[i + 1 : e]
        if e < len(keep) and between and not any(q[2] == "3/1.3" for q in between):
            a, b = keep[i], keep[e]
            gap = (b[0] - a[0]) * STEP
            n = round(gap / 13)
            pale = np.average([q[3] for q in between], weights=[q[1] - q[0] for q in between])
            dashes = np.median([q[3] for q in keep if q[2] == "3/10" and abs(q[0] - a[0]) * STEP < 120])
            if 2 <= n <= 14 and abs(gap / n - 13) < 1.2 and pale < 0.7 * dashes:
                u, v = a[1], b[0]
                track[u:v] = middle[u:v] + np.linspace(track[u] - middle[u], track[v] - middle[v], v - u)
                at = [int(a[0] + k * (b[0] - a[0]) / n) for k in range(1, n)]
                keep[i + 1 : e] = [(q, q + DASH, "3/10", dashes) for q in at]
                i += n
                continue
        i = e
    return keep


def _dashes_between(a: int, b: int, n: int) -> list[tuple[int, int]]:
    at = [int(a + k * (b - a) / n) for k in range(1, n)]
    return [(q, q + DASH) for q in at]


def _carry_on(keep, bare, on_asphalt, stop) -> list[tuple]:
    """[(a, b, kind)]: the sure runs, and on through what hides the line between them."""
    hidden = lambda a, b: bare[a:b].mean() if b > a else 0.0  # noqa: E731
    more = []
    for (a, b, kind, _), (u, _, then, _) in zip(keep, keep[1:], strict=False):
        gap = (u - b) * STEP
        if kind == then == "solid":
            if gap > 0 and (gap < 4 or (gap < 130 and hidden(b, u) < 0.5)) and on_asphalt[b:u].mean() > 0.6:
                more.append((b, u, kind))
        elif kind == then:
            long = (u - a) * STEP
            n = round(long / PERIOD[kind])
            if 2 <= n <= 8 and abs(long / n - PERIOD[kind]) < 0.1 * PERIOD[kind]:
                new = _dashes_between(a, u, n)
                if n == 2 or np.mean([hidden(*q) for q in new]) < 0.8:
                    more += [(*q, kind) for q in new]
        elif 1.5 < gap < 60 and "solid" in (kind, then):  # the solid one goes on as far as the photo is in doubt
            start, way = (b, 1) if kind == "solid" else (u, -1)
            e = start
            while abs(e - start) * STEP < min(20, gap - 1.5):
                p, q = sorted((e, e + way * 5))
                if stop[p:q].any() or hidden(p, q) >= 0.25:
                    break
                e += way * 5
            if e != start:
                more.append((*sorted((e, start)), "solid"))
    out: list[tuple] = []
    for a, b, kind in sorted([q[:3] for q in keep] + more):
        if out and kind == "solid" == out[-1][2] and a - out[-1][1] <= 1:
            out[-1] = (out[-1][0], max(b, out[-1][1]), kind)
        else:
            out.append((a, b, kind))
    return out


def _ridge(strip: Strip) -> np.ndarray:
    """How much brighter each point is than the road 0.4 m beside it (0-255)."""
    out = np.empty(strip.rgb.shape[:2], np.float32)
    for a in range(0, len(strip), BLOCK):
        lo, hi = max(0, a - 10), min(len(strip), a + BLOCK + 10)
        g = uniform_filter1d(strip.rgb[lo:hi].min(2).astype(np.float32), 2, axis=1)
        r = np.full(g.shape, -20.0, np.float32)
        r[:, 5:-5] = g[:, 5:-5] - np.maximum((g[:, :-10] + g[:, 1:-9]) / 2, (g[:, 10:] + g[:, 9:-1]) / 2)
        out[a : a + BLOCK] = gaussian_filter1d(r, 1.5, axis=0)[a - lo : min(a + BLOCK, len(strip)) - lo]
    return out


def _ridge_along(strip: Strip, track: np.ndarray) -> np.ndarray:
    r, i, j = _ridge(strip), np.arange(len(strip)), column(track)
    return np.max([r[i, j + k] for k in (-1, 0, 1)], axis=0)


def _comb(r: np.ndarray, period: float) -> float:
    """How strongly r beats every `period` m, against its mean."""
    x, mean = np.arange(len(r)) * STEP, max(float(r.mean()), 1e-6)
    each = np.arange(period * 0.97, period * 1.031, period * 0.01)
    return max(abs(((r - mean) * np.exp(2j * np.pi * x / p)).mean()) * 2 for p in each) / mean


def _mixed(runs, ridge) -> list[tuple]:
    """A solid line stronger at the beat of dashes is a solid one with dashes beside it."""
    out = []
    for a, b, kind in runs:
        if kind != "solid":
            out.append((a, b, kind))
            continue
        cut = np.linspace(a, b, max(1, round((b - a) / 195)) + 1).astype(int)
        for u, v in zip(cut, cut[1:], strict=False):
            name = "solid"
            if (v - u) * STEP > TESTED:
                q = np.clip(ridge[u:v], 0, 60)
                least = max(0.18, 1.8 * np.median([_comb(q, p) for p in (5.3, 7.4, 9.1, 10.5)]))
                name = next((f"mixed {k}" for k in ("3/10", "3/1.3") if _comb(q, PERIOD[k]) > least), "solid")
            out.append((int(u), int(v), name))
    for i in range(1, len(out) - 1):  # one odd window between two alike
        a, b, kind = out[i]
        if out[i - 1][2] == out[i + 1][2] != kind and b - a > 100:
            out[i] = (a, b, out[i - 1][2])
    return out


def _put_back(runs) -> list[tuple]:
    """A dash missing in a regular row is put back."""
    more = []
    for (a, _, kind), (u, _, then) in zip(runs, runs[1:], strict=False):
        if kind == then and kind in ("3/10", "3/1.3"):
            long = (u - a) * STEP
            n = round(long / PERIOD[kind])
            if 2 <= n <= 5 and abs(long / n - PERIOD[kind]) < 0.06 * PERIOD[kind]:
                more += [(*q, kind) for q in _dashes_between(a, u, n)]
    return sorted(runs + more)


def _worn(runs, strip: Strip, track) -> list[tuple]:
    """The runs with their wear: the paint against the asphalt beside it, over 80 m."""
    g, i = strip.rgb.min(2), np.arange(len(strip))
    at = lambda k: g[i, np.clip(column(track) + k, 0, len(OFF) - 1)].astype(np.float32)  # noqa: E731
    beside = np.median([at(k) for k in (-9, -8, -7, 7, 8, 9)], 0)
    ratio = np.max([at(k) for k in (-1, 0, 1)], 0) / np.maximum(beside, 25)
    on = np.zeros(len(strip), bool)
    for a, b, _ in runs:
        on[a:b] = True
    out = []
    for a, b, kind in runs:
        m = (a + b) // 2
        k = slice(max(0, m - 200), m + 200)
        q = ratio[k][on[k]]
        r = float(np.median(q)) if len(q) > 10 else 1.25
        out.append((a, b, kind, 1 if r >= 1.30 else 3 if r >= 1.21 else 5))
    return out


def draw(strip: Strip, line: Line) -> list[tuple]:
    """The line's runs as marks: [(kind, points, width, wear)]."""
    out, at = [], line.track + line.aside

    def put(a: int, b: int, aside: float, width: float, wear: int) -> None:
        if b - a > 3:
            k = np.unique(np.r_[a:b:2, min(b, len(strip) - 1)])  # to its very end, where another run may start
            p = strip.centre[k] + strip.normal[k] * (at[k] + aside)[:, None]
            out.append(("centre", p, width, wear))

    mixed = [q for q in line.runs if q[2].startswith("mixed")]
    dashed = dict(zip(mixed, _dashes_beside(strip, line.track, line.runs), strict=True))
    for run in line.runs:
        a, b, kind, wear = run
        if not kind.startswith("mixed"):
            put(a, b, 0.0, WIDTH, wear)
            continue
        side, first, period = dashed[run]
        put(a, b, -0.12 * side, 0.1, wear)
        for t in np.arange(first - period, (b - a) * STEP, period):
            put(a + int(max(t, 0) / STEP), a + int(min(t + 3, (b - a) * STEP) / STEP), 0.12 * side, 0.1, wear)
    return out


def _painted(line: Line) -> np.ndarray:
    on = np.zeros(len(line.track), bool)
    for a, b, *_ in line.runs:
        on[a:b] = True
    return on


def _evened(x: np.ndarray, on: np.ndarray, along: float) -> np.ndarray:
    """x over `along` m, told by the rows that are `on` alone: a straight line fitted around each of them, so that it does
    not lag where x moves up to the last one. Between them, straight from one to the next; past the last, as there."""
    i = np.arange(len(x))
    s, w = i * STEP, on.astype(float)
    mean = lambda v: gaussian_filter1d(v, along / STEP, mode="constant")  # noqa: E731
    w0, w1, w2, x0, x1 = (mean(v) for v in (w, w * s, w * s * s, w * x, w * x * s))
    w0, w1, w2, x0, x1, at = (v[on] for v in (w0, w1, w2, x0, x1, s))
    first, second, product = w1 - at * w0, w2 - 2 * at * w1 + at * at * w0, x1 - at * x0
    slope = (w0 * product - first * x0) / (w0 * second - first**2 + w0**2)  # the last: 1 m2, one dash tells no slope
    return np.interp(i, i[on], (x0 - slope * first) / w0)


def _middle(on_left: np.ndarray, on_right: np.ndarray) -> np.ndarray:
    """The middle (m left) of a road of these half widths, which a short widening or narrowing on one side does not move."""
    usual = lambda x: np.interp(  # noqa: E731
        np.arange(len(x)), np.arange(0, len(x), 5), median_filter(x[::5], int(WIDER / STEP / 5) | 1, mode="reflect")
    )
    wide = on_left + on_right
    extra = wide - usual(wide)
    least, most = np.minimum(extra, 0), np.maximum(extra, 0)
    left, right = (x - np.clip(x - usual(x), least, most) for x in (on_left, on_right))
    return gaussian_filter1d((left - right) / 2, EVEN_MIDDLE / STEP, mode="nearest")


def laid(strip: Strip, line: Line, asphalt_middle: np.ndarray, keeps: np.ndarray) -> Line:
    """The line where it is to be drawn, without the small swings of its reading. The photo tells its place to some 0.3 m
    and the road is not built where it is to the metre: a line is on the middle of the road built, unless painted beside
    it (APART) and beside the asphalt's in the photo too. keeps: rows where it stays where it was read, evened out, to
    meet what is painted there (an island)."""
    on = _painted(line)
    if not on.any():
        return line
    middle = _middle(strip.left, strip.right)
    known = gaussian_filter1d(maximum_filter1d(on.astype(float), int(HOLE / STEP) | 1), EASE / STEP, mode="nearest")
    off = known * _evened(line.track - middle, on, EVEN)
    off_asphalt = _evened(line.track - asphalt_middle, on, EVEN)
    beside = maximum_filter1d(keeps.astype(float), 2 * int(JOINS / STEP) + 1)
    for way, side in ((1, strip.left), (-1, strip.right)):
        lane = gaussian_filter1d(side, EVEN / STEP, mode="nearest") - way * (middle + off)
        apart = (way * off > APART) & (way * off_asphalt > CONFIRMED) & (lane > LANE)
        goes_on = (way * off > ON_IT) & (lane > LANE)
        more = int(EACH_WAY / STEP)
        for a, b in runs_of(goes_on, gap=5.0, least=APART_LONG):
            for u, v in runs_of(apart[a:b], gap=5.0, least=APART_LONG):
                if on[a + u : a + v].sum() * STEP >= APART_PAINT:
                    beside[max(a, a + u - more) : min(b, a + v + more)] = 1.0
    beside = gaussian_filter1d(beside, EASE / STEP, mode="nearest")
    return Line(line.track, line.runs, middle + beside * off - line.track)


def evened(line: Line) -> Line:
    """The line where it was read, without the small swings of its reading."""
    on = _painted(line)
    return Line(line.track, line.runs, _evened(line.track, on, EVEN_SIDE) - line.track) if on.any() else line


def unpainted(strip: Strip, line: Line, a: np.ndarray, b: np.ndarray) -> list[np.ndarray]:
    """The line's path from beside a to beside b, as drawn, where none of its runs is."""
    middle, reach = cKDTree(strip.centre).query((a + b) / 2)[1], int(np.hypot(*(b - a)) / STEP)
    rows = np.arange(max(0, middle - reach), min(len(strip), middle + reach + 1))  # of one passage, if there are two
    first, last = sorted(rows[cKDTree(strip.centre[rows]).query([a, b])[1]])
    at = line.track + line.aside
    parts = runs_of(~_painted(line)[first : last + 1], gap=0.0, least=0.5)
    return [strip.at(k, at[k]) for k in (np.arange(first + u, first + v) for u, v in parts)]


def moved(strip: Strip, by: np.ndarray | float, points: np.ndarray) -> np.ndarray:
    """Points (..., 2) moved to the left by what `by` (m, per row) is beside them."""
    k = cKDTree(strip.centre).query(points)[1]
    return points + strip.normal[k] * np.broadcast_to(by, len(strip))[k][..., None]


def _dashes_beside(strip: Strip, track: np.ndarray, runs) -> list[tuple[int, float, float]]:
    """For each mixed run, where its dashes are: (1 left of the solid line or -1 right, m to the first, their period).
    The photo shows both lines as one; it is wider on the dashes' side where there is one. A run whose dashes all say the
    same tells it alone; another with those before and after it (within 60 m), unless a line of another kind is between:
    past a solid stretch, as over a crest, the dashes may be on the other side. A solid run too short to have been
    tested may be a part of the mixed line: a worn run after one that is not may take its neighbour's side."""
    goes_on = lambda a, b, kind, _: kind.startswith("mixed") or kind == "solid" and (b - a) * STEP <= TESTED  # noqa: E731
    rows, chain = [], 0
    for q, before in zip(runs, [None, *runs], strict=False):
        chain += before is None or not goes_on(*before) or (q[0] - before[1]) * STEP > 10
        if q[2].startswith("mixed"):
            rows.append((*q[:3], chain))
    if not rows:
        return []
    ridge, i, k = _ridge_along(strip, track), np.arange(len(strip)), np.arange(-8, 9)
    g = strip.rgb.min(2)[i[:, None], np.clip(column(track)[:, None] + k, 0, len(OFF) - 1)].astype(np.float32)
    g = np.clip(g - np.median(g[:, np.abs(k) > 5], axis=1)[:, None], 0, 80)[:, np.abs(k) < 4]
    k = k[np.abs(k) < 4]
    found = []
    for a, b, kind, _ in rows:
        period, t = PERIOD[kind.removeprefix("mixed ")], np.arange(b - a) * STEP
        c = (np.clip(ridge[a:b], 0, 60) * np.exp(-2j * np.pi * t / period)).sum()
        middle = (-np.angle(c) / (2 * np.pi) * period) % period
        off = np.abs((t - middle + period / 2) % period - period / 2)
        if not (off > 1.7).any() or not (off < 1.2).any():  # shorter than a dash and its gap
            found.append((0.0, False, middle - 1.5, period))
            continue
        solid = g[a:b][off > 1.7].mean(0)
        aside = k - solid @ k / max(solid.sum(), 1e-6)
        wider = lambda on: np.clip(g[a:b][on].mean(0) - solid, 0, None)  # noqa: B023, E731
        dash = np.round((t - middle) / period)
        each = [wider(on) for n in np.unique(dash) if (on := (off < 1.2) & (dash == n)).sum() >= 8]
        each = [float(q @ aside / q.sum()) * ACROSS for q in each if q.sum() >= 30]
        clear = len(each) >= 3 and (min(each) > 0.05 or max(each) < -0.05)
        found.append((float(wider(off < 1.2) @ aside), clear, middle - 1.5, period))
    out = []
    for (a, b, _, mine), (told, clear, first, period) in zip(rows, found, strict=True):
        if not clear:
            near = (c == mine and u < b + 60 / STEP and v > a - 60 / STEP for u, v, _, c in rows)
            told = sum(x for (x, *_), n in zip(found, near, strict=True) if n)
        out.append((1 if told >= 0 else -1, first, period))
    return out


# --- arrows ---------------------------------------------------------------------------------------------------------


def arrows(strip: Strip, line: Line, crossed: np.ndarray) -> tuple[list[tuple], Line, np.ndarray]:
    """The arrows that send back to the right before a solid line: 6 m, a stem as wide as the line and a wider head.
    None touches a crossing (crossed: its rows), as an island's tip does. They come in rows: one whose stem is blurred by
    older paint is told by another, 30 to 70 m from it. (shapes [(kind, triangles, along, wear)], the
    line without the dashes they stand for, the rows they are on)."""
    i, j = np.arange(len(strip)), column(line.track)
    g = uniform_filter1d(strip.rgb.min(2).astype(np.float32), 2, axis=1)
    road = np.median(g[:, np.abs(OFF) < 2.5], axis=1)
    wide = sum((g[i, np.clip(j + k, 0, len(OFF) - 1)] - road > 30) * ACROSS for k in range(-14, 15))
    found = []
    d = np.flatnonzero(np.diff(np.r_[0, (wide > 0.15).astype(np.int8), 0]))
    for a, b in zip(d[::2], d[1::2], strict=True):
        long = (b - a) * STEP
        if not 5.3 <= long <= 6.6 or crossed[max(0, a - 5) : b + 5].any():
            continue
        w = gaussian_filter1d(wide[a:b], 1.0)
        n = len(w) // 3
        forward = w[-n:].max() > w[:n].max()
        head = max(w[:n].max(), w[-n:].max())
        stem = np.median(w[: 2 * n] if forward else w[-2 * n :])
        beside = [k for u, v, k, _ in line.runs if abs(u + v - a - b) / 2 * STEP < 60]
        if 0.5 < head < 1.25 and head > 1.38 * stem and stem < 0.72 and {"solid", "3/1.3"} & set(beside):
            found.append((int(a), int(b), bool(forward), stem < 0.62))
    in_row = lambda q: any(o[3] and o[2] == q[2] and 30 < abs(o[0] - q[0]) * STEP < 70 for o in found)  # noqa: E731
    found = [q[:3] for q in found if q[3] or in_row(q)]
    shapes = [_arrow(strip, line, *q) for q in found]
    under = lambda a, b: any(u - 2 < (a + b) / 2 < v + 2 for u, v, _ in found)  # noqa: E731
    left = [q for q in line.runs if q[2] == "solid" or q[2].startswith("mixed") or not under(q[0], q[1])]
    rows = np.zeros(len(strip), bool)
    between = rows.copy()
    for a, b, forward in found:
        rows[a:b] = True
        for c, _, other in found:
            if other == forward and 0 < (c - a) * STEP < 70:
                between[b:c] = True
    return shapes, Line(line.track, _dashed_at(rows, between, left, _ridge_along(strip, line.track))), rows


def _dashed_at(arrows: np.ndarray, between: np.ndarray, runs: list[tuple], ridge: np.ndarray) -> list[tuple]:
    """The runs, with a solid line that has an arrow on it cut into 3/1.3 dashes from there on, as far as these are
    seen: such an arrow is only ever between them, on paint whose gaps an older line under it may fill. arrows: their
    rows; between: those from one to the next of its row."""
    solid = np.zeros(len(ridge), bool)
    for a, b, kind, _ in runs:
        solid[a:b] |= kind == "solid"
    dashed = arrows | between
    if not (dashed & solid).any():
        return runs
    seen, turn = _dash_beat(ridge, ~maximum_filter1d(arrows, 13))
    # three dashes on both sides and all those between two arrows, seen or not
    near = between | maximum_filter1d(arrows, int(6 * PERIOD["3/1.3"] / STEP) | 1)
    beside, dashes, cuts = maximum_filter1d(arrows, 5), [], []
    for a, b in runs_of(solid, gap=0.0, least=0.0):
        for u, v in runs_of(seen[a:b] | near[a:b], gap=5.0, least=0.0):
            if not dashed[a + u : a + v].any():
                continue
            new = [q for q in _on_beat(turn, a + u, a + v) if not beside[slice(*q)].any()]
            dashes += new
            under = a + u + np.flatnonzero(dashed[a + u : a + v])
            first = min([under[0], *(q[0] - 7 for q in new)])
            last = max([under[-1] + 1, *(q[1] + 7 for q in new)])
            cuts.append((a if u == 0 else first, b if a + v == b else last))
    out = [q for q in runs if q[2] != "solid"]
    for a, b, kind, wear in (q for q in runs if q[2] == "solid"):
        out += [(*q, "3/1.3", wear) for q in dashes if a <= (q[0] + q[1]) // 2 < b]
        for u, v in cuts:
            if a < v and u < b:
                if u - a > 5:
                    out.append((a, u, kind, wear))
                a = max(a, v)
        if b - a > 5:
            out.append((a, b, kind, wear))
    return sorted(out)


def _dash_beat(ridge: np.ndarray, on: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(whether the paint, on the rows `on`, beats as 3/1.3 dashes do, even faintly; how many of them there are up to
    each row, whole at the middle of one)."""
    x, period = np.arange(len(ridge)) * STEP, PERIOD["3/1.3"]
    even = lambda v: uniform_filter1d(v.astype(float), int(6 * period / STEP))  # noqa: E731
    share = np.maximum(even(on), 0.2)
    r = np.clip(ridge, 0, 60)
    mean = np.maximum(even(r * on) / share, 1.0)

    def beat(p: float) -> np.ndarray:
        v = (r - mean) * on * np.exp(-2j * np.pi * x / p)
        return 2 * (even(v.real) + 1j * even(v.imag)) / share / mean

    fit = np.max([np.abs(beat(p)) for p in (0.98 * period, period, 1.02 * period)], axis=0)
    others = np.median([np.abs(beat(p)) for p in (2.9, 3.4, 5.3, 6.1, 7.4)], axis=0)
    return (fit > 0.08) & (fit > 2 * others), x / period + np.unwrap(np.angle(beat(period))) / (2 * np.pi)


def _on_beat(turn: np.ndarray, a: int, b: int) -> list[tuple[int, int]]:
    """The dashes [(first row, end)] between the rows a and b, one a turn, never nearer than their gap allows."""
    out: list[tuple[int, int]] = []
    for m in a + np.flatnonzero(np.diff(np.floor(turn[a:b])) > 0):
        u = int(m) - DASH // 2
        if u >= a and u + DASH <= b and (not out or u - out[-1][0] >= 0.85 * PERIOD["3/1.3"] / STEP):
            out.append((u, u + DASH))
    return out


def _arrow(strip: Strip, line: Line, a: int, b: int, forward: bool) -> tuple:
    way = 1 if forward else -1
    start, scale = (a if forward else b), (b - a) * STEP / 6

    def at(x: float, right: float) -> np.ndarray:
        k = int(np.clip(start + way * x * scale / STEP, 0, len(strip) - 1))
        return strip.centre[k] + strip.normal[k] * (line.track[k] - way * right)

    bend = lambda x: 0.17 * (x / 3.95) ** 2  # noqa: E731
    tri = []
    stem = (0, 1, 2, 3, 3.95)
    for u, v in zip(stem, stem[1:], strict=False):
        p, q, r, s = at(u, bend(u) - 0.09), at(v, bend(v) - 0.09), at(v, bend(v) + 0.09), at(u, bend(u) + 0.09)
        tri += [[p, q, r], [p, r, s]]
    tri += [
        [at(4.35, -0.08), at(5.95, 0.62), at(3.95, 0.26)],
        [at(3.95, 0.26), at(5.95, 0.62), at(3.75, 0.52)],
        [at(4.35, -0.08), at(3.95, 0.26), at(3.95, 0.08)],
    ]
    near = min(line.runs, key=lambda q: abs(q[0] + q[1] - a - b), default=(0, 0, "", 3))
    return "arrow", np.array(tri), at(6, 0) - at(0, 0), near[3]


# --- the holes between two pieces of a line -------------------------------------------------------------------------


def fill_holes(line: Line, ev: Evidence, taken: np.ndarray) -> Line:
    """The line with pieces added in the holes, at most HOLE m long, between two of its own, which stay as they are. Each
    of the two goes on into the hole as its kind does, dash by dash, up to where the other fits better, then as dashes of
    another kind where these are seen; asphalt seen bare stops them. taken: rows with other paint."""
    n = len(line.track)
    weak, clear = ev.along(ev.paint, line.track, 2), ev.along(ev.clear, line.track)
    ways = (weak, clear, taken), (weak[::-1], clear[::-1], taken[::-1])
    asphalt, wide, reach = ev.asphalt.copy(), runs_of(ev.asphalt, gap=0.0, least=3.0), int(DIP / STEP)
    for (_, a), (b, _) in zip(wide, wide[1:], strict=False):
        middle = (a + b) // 2
        near, far = (ev.asphalt[max(0, middle - m) : middle + m].mean() for m in (3 * reach // 2, 3 * reach))
        narrow = (~ev.asphalt[a:b]).sum() * STEP
        few = narrow < DIP / 2 or narrow + (b - a) * STEP < 2 * DIP
        if few and (near > 0.65 and far > 0.5 or far > 0.7):
            # else a narrow road with wider places
            asphalt[a:b] = True
    free = ev.strip.read & asphalt & ~taken
    runs, more = sorted(line.runs), []
    for before, after in zip(runs, runs[1:], strict=False):
        a, b = before[1], after[0]
        if not _is_hole(b - a, before[2], after[2]):
            continue
        room = np.zeros(n, bool)
        for u, v in runs_of(asphalt[a:b], gap=0.0, least=0.0):
            # not a wider place on a road too narrow for a line
            room[a + u : a + v] = u == 0 or v == b - a or (v - u) * STEP >= HIDDEN_LONG
        whole = lambda q: q[1] - q[0] >= DASH - 2  # noqa: E731
        alike = before[2] == after[2]
        on = _go_on(*ways[0], a, b, before[2], before[1] - before[0], alike and whole(after))
        back = _go_on(*ways[1], n - b, n - a, after[2], after[1] - after[0], alike and whole(before))
        worth = lambda q, kind: q[2] * (PERIOD[kind] if kind in PERIOD else (q[1] - q[0]) * STEP)  # noqa: E731 - in m
        value = lambda x: (  # noqa: E731
            sum(worth(q, before[2]) for q in on if q[1] <= x)  # noqa: B023
            + sum(worth(q, after[2]) for q in back if n - q[1] >= x)  # noqa: B023
        )
        middle = (a + b) / 2  # what is hidden whole is shared between the two
        x = max([a, *(q[1] for q in on), *(n - q[1] for q in back)], key=lambda x: (value(x), -abs(x - middle)))  # noqa: B023
        on = _until_bare([q for q in on if q[1] <= x], before[2])
        back = _until_bare([q for q in back if n - q[1] >= x], after[2])
        new = [(u, v, *before[2:]) for u, v, _ in on] + [(n - v, n - u, *after[2:]) for u, v, _ in back]
        u, v = max([a, *(q[1] for q in on)]), min([b, *(n - q[1] for q in back)])
        for way, ends, (_, _, kind, wear) in ((0, (u, v), before), (1, (n - v, n - u), after)):
            tried = [(k, _until_bare(_go_on(*ways[way], *ends, k, 0), k)) for k in ("3/1.3", "3/10") if k != kind]
            other, got = max(tried, key=lambda q: sum(x[2] for x in q[1]))
            if sum(q[2] > 0 for q in got) >= 3 and sum(q[2] for q in got) >= 0.5 * len(got):
                new += [(*((c, d) if way == 0 else (n - d, n - c)), other, wear) for c, d, _ in got]
                break
        more += _within(sorted(new), a, b, free & room)
    return Line(line.track, sorted(runs + more))


def off_rows(runs: list[tuple], on: np.ndarray) -> list[tuple]:
    """The runs without the rows that are `on`. What is left of a line, its touching runs of one kind together, is a piece
    of it only if 1.5 m long, or ALONE where most of a solid one goes; and it is mixed only over three of its dashes: the
    beat may be that of an island's bands."""
    lined = np.zeros(len(on), bool)
    for a, b, *_ in runs:
        lined[a:b] = True
    near = runs_of(lined & ~on, 0.0, 0.0)  # what is left, whatever its kind
    whole, left = {}, {}
    for kind in {q[2] for q in runs}:
        rows = np.zeros(len(on), bool)
        for a, b, *_ in (q for q in runs if q[2] == kind):
            rows[a:b] = True
        whole[kind], left[kind] = runs_of(rows, 0.0, 0.0), runs_of(rows & ~on, 0.0, 0.0)
    around = lambda parts, k: next((u, v) for u, v in parts if u <= k < v)  # noqa: E731
    out = []
    for a, b, kind, wear in runs:
        if not on[a:b].any():
            out.append((a, b, kind, wear))
        else:
            for u, v in runs_of(~on[a:b], gap=0.0, least=0.0):
                period = PERIOD.get(kind.removeprefix("mixed "), 0.0) if kind.startswith("mixed") else 0.0
                p, q = around(left[kind], a + u)
                first, last = around(whole[kind], a + u)
                r, s = around(near, a + u)
                least = ALONE if kind == "solid" and on[first:last].mean() > 0.5 else 1.5
                if (s - r) * STEP >= least and (q - p) * STEP >= 1.5:
                    out.append((a + u, a + v, "solid" if (q - p) * STEP < 3 * period else kind, wear))
    return out


def _is_hole(rows: int, before: str, after: str) -> bool:
    """Whether this many rows between two pieces are more than the gap their own dashes leave."""
    own = (PERIOD[before] / STEP - DASH) if before == after and before in PERIOD else 0
    return own + (DASH if own else 1.5 / STEP) < rows < HOLE / STEP


def _within(pieces: list[tuple], a: int, b: int, free: np.ndarray) -> list[tuple]:
    """The pieces kept to rows a to b and to the free ones; those that touch and go on alike are one, and
    a short piece of solid line on its own is none."""
    out: list[tuple] = []
    for u, v, kind, wear in pieces:
        u, v = max(u, a, out[-1][1] if out else a), min(v, b)
        if kind in PERIOD:
            if v - u >= DASH - 3 and free[u:v].all():
                out.append((u, v, kind, wear))
            continue
        for c, d in runs_of(free[u:v], gap=0.0, least=0.0) if v > u else []:
            c, d = u + c, u + d
            if out and out[-1][1] == c and out[-1][2:] == (kind, wear):
                out[-1] = (out[-1][0], d, kind, wear)
            else:
                out.append((c, d, kind, wear))
    alone = lambda q: q[1] - q[0] < DASH and q[0] != a and q[1] != b and not touches(q)  # noqa: E731
    touches = lambda q: any(q[0] == o[1] or q[1] == o[0] for o in out)  # noqa: E731
    return [q for q in out if q[2] in PERIOD or not alone(q)]


def _go_on(weak, clear, taken, a: int, b: int, kind: str, long: int, meets=False) -> list[tuple[int, int, float]]:
    """[(first row, last row, how much it is seen: 1 painted, 0 hidden, -1 bare)] of a line that goes on as this kind from
    row a to row b, after a piece of it `long` rows long: a whole dash tells where the next one is due.
    meets: whether a whole piece of the same kind starts at row b."""
    out = []
    if kind not in PERIOD:
        for u in range(a, b, 10):
            v = min(u + 10, b)
            out.append((u, v, _seen(float(np.median(weak[u:v])), clear[u:v].mean(), taken[u:v].any())))
        for i, (u, *_) in enumerate(out):
            if u + 1.5 * BEATS <= b:
                dashed = all(_beats(weak, clear, taken, v, v + BEATS, 0.45) for v in (u, u + BEATS // 2))
            else:
                dashed = b - u >= BEATS_LEAST and _beats(weak, clear, taken, u, min(u + BEATS, b), 0.6)
            if dashed:
                return out[:i]
        return out
    period, u = PERIOD[kind] / STEP, a - DASH
    loose, lost = int(period / 2) if long < DASH - 2 else 4, False
    while (u := u + period) + DASH <= b + 2 + loose:
        due = [v for d in range(-loose, loose + 1) if a + 2 <= (v := int(u + d)) and v + DASH <= b + 2]
        if not due:
            continue
        v = max(due, key=lambda v: weak[v : v + DASH].mean() - 0.001 * abs(v - u))  # noqa: B023
        gap = np.r_[weak[max(a, v - 5) : max(a, v - 1)], weak[v + DASH + 1 : v + DASH + 5]]
        light, beside = float(weak[v : v + DASH].mean()), float(np.median(gap)) if len(gap) else 0.0
        over = light - beside if 0.012 < light and beside < 0 else light - 0.5 * beside
        seen = _seen(over, clear[v : v + DASH].mean(), taken[v : v + DASH].any())
        k = slice(max(a, v - int(period) + DASH) + 2, v - 2)
        between = weak[k][~taken[k]]
        if seen > 0 and kind == "3/10" and len(between) and between.mean() > 0.5 * light:
            seen = -1.0  # another kind of line: paint where this one has its gap
        if seen > 0 and kind != "3/10" and beside > 0.9 * light:
            seen = 0.0  # as much paint in its gap: it may as well be a solid line
        if seen > 0 and lost and not _next_too(weak, v + period, b, light, meets):
            seen = -1.0
        if seen > 0:
            u, loose, lost = v, 4, False
        elif seen < 0:
            loose, lost = int(period / 2), True
        if taken[v : v + DASH].any():
            continue
        if out and v < out[-1][1] and seen > out[-1][2]:
            out.pop()
        out.append((v, v + DASH, seen))
    return out


def _beats(weak: np.ndarray, clear: np.ndarray, taken: np.ndarray, a: int, b: int, least: float) -> bool:
    """Whether the paint from row a to row b is seen to come and go as short dashes do."""
    k = slice(a, b)
    if clear[k].mean() <= 0.6 or taken[k].any():
        return False
    fit, period, _ = beat(np.where(clear[k], weak[k], np.median(weak[k][clear[k]])))
    return fit > least and 4.1 <= period < 4.6


def _next_too(weak: np.ndarray, due: float, end: int, light: float, meets: bool) -> bool:
    """Whether a dash is painted where the next one is due. Where the line read begins again (row end) before that, the
    dash is believed on its beat, or as clearly painted (light); as it is seen where that piece has not its beat (meets)."""
    if due + DASH > end + 2:
        return not meets or abs(due - end) <= 4 or light > 0.07
    return any(weak[v : v + DASH].mean() > 0.035 for v in range(int(due) - 4, int(due) + 5))


def _seen(over: float, clear: float, taken: bool) -> float:
    if taken:
        return 0.0
    return 1.0 if over > 0.035 else -1.0 if clear > 0.6 else 0.0


def _until_bare(parts: list[tuple], kind: str) -> list[tuple]:
    """The parts from a line's end on, to the last one before too many in a row on bare asphalt."""
    most = 2 if kind == "3/10" else 3
    kept, bare = [], 0
    for q in parts:
        bare = bare + 1 if q[2] < 0 else 0
        if bare == most:
            break
        kept.append(q)
    while kept and kept[-1][2] < 0:
        kept.pop()
    return kept


# --- what trees and shade hide ---------------------------------------------------------------------------------------


def under_trees(strip: Strip, line: Line, ev: Evidence, taken: np.ndarray) -> tuple[Line, list[tuple]]:
    """The line carried on where leaves or shade hide the road, and the paths [(points, wear)] where it goes on without
    the photo telling how: between two kinds of line, or with one end only. taken: rows with other paint (arrows).

    Only where it is shown to be hidden: a stretch longer than a dash and its gap, wide enough, darker than the road
    around, less than half of it bare and no BARE_LONG of it in a row, shade or not (dark asphalt is even, what trees
    leave is not), with a line at both its ends, or at one and trees over most of it. A road never seen has one too."""
    n, track = len(strip), line.track
    j = np.clip(column(track)[:, None] + np.arange(-5, 6), 0, len(OFF) - 1)
    rgb = np.median(np.take_along_axis(strip.rgb, j[..., None], 1).astype(np.float32), axis=1)
    light, green = rgb.mean(1), rgb[:, 1] - (rgb[:, 0] + rgb[:, 2]) / 2
    paved = np.flatnonzero(strip.read)
    if len(paved) < 10:
        return line, []
    usual = np.interp(np.arange(n), paved[::10], percentile_filter(light[paved[::10]], 70, 101, mode="nearest"))
    dark = (light < np.maximum(0.72 * usual, SHADE)) | (green > LEAVES)
    bare = ev.along(ev.clear, track) & strip.read & (ev.along(ev.paint, track, 1) < 0.025)
    open_road = strip.read.copy()
    for a, b, *_ in line.runs:
        open_road[a:b] = False
    for a, b in runs_of(bare, gap=0.5, least=BARE_LONG):
        open_road[a:b] = False
    runs, paths = sorted(line.runs), []
    off = track - (strip.left - strip.right) / 2
    more, near = [], int(4 / STEP)
    for a, b in runs_of(open_road, gap=0.0, least=HIDDEN_LONG):
        before = next((q for q in reversed(runs) if a - near <= q[1] <= a + near), None)
        after = next((q for q in runs if b - near <= q[0] <= b + near), None)
        unseen = all(k <= 0 or k >= n or not strip.read[k] for k in (a - 1, b))
        if not (before or after or unseen) or dark[a:b].mean() < (0.3 if before and after else 0.6):
            continue
        if bare[a:b].mean() >= 0.5:
            continue
        at = [(q[1] if q is before else q[0]) for q in (before, after) if q]
        k = np.arange(a, b)
        aside = np.interp(k, at, off[np.clip(at, 0, n - 1)]) if at else np.zeros(b - a)
        track = track.copy()
        track[a:b] = (strip.left - strip.right)[a:b] / 2 + aside
        solid = before and after and before[2] == after[2] == "solid"
        wear = max((q[3] for q in (before, after) if q), default=1)
        for u, v in runs_of(ev.asphalt[a:b], gap=0.0, least=3.0):
            next_to_it = before and u <= near or after and v >= b - a - near
            if (v - u) * STEP < HIDDEN_LONG and not next_to_it:  # a wider place on a road too narrow for a line
                continue
            for c, d in runs_of(~taken[a + u : a + v], gap=0.0, least=3.0):
                if solid:
                    more.append((a + u + c, a + u + d, "solid", wear))
                else:
                    paths.append((a + u + c, a + u + d, wear))
    return Line(track, sorted(line.runs + more)), [(strip.at(np.arange(a, b, 5), track[a:b:5]), w) for a, b, w in paths]


# --- the edges ------------------------------------------------------------------------------------------------------


def edge_dashes(strip: Strip, centre: Line) -> list[tuple]:
    """The dashed lines along both edges (3 m every 6.5 m), found by their beat, wherever they are near the edge.

    France's roads have no other (type T2, IISR part 7, article 114-4): a pale streak without that beat is the verge."""
    ridge = np.where(strip.read[:, None], _ridge(strip), 0)
    out = []
    for ref in (strip.left - 0.45, 0.45 - strip.right):
        for m, off in sorted(_edge_row(ridge, ref, centre.track)):
            a = int(m - DASH / 2)
            if 0 <= a and a + DASH < len(strip):
                out.append(("edge", strip.at(np.arange(a, a + DASH + 1, 5), off), EDGE_WIDTH, 3))
    return out


def _edge_row(ridge, ref, centre) -> list[tuple[float, float]]:
    """[(row of a dash's middle, m left)]

    A window's dashes are looked for on clean asphalt first; on a pale verge, which shows between them too, only where
    no offset has any."""
    n, window, period = len(ridge), 195, PERIOD["3/3.5"]
    i, hits = np.arange(n), []
    for a in range(0, n - window, 65):
        clean = pale = (0.0, 0.0, 0.0)
        for d in np.arange(-EDGE_REACH, EDGE_REACH + 0.01, 0.1):
            k = i[a : a + window]
            q = np.clip(ridge[k, column(ref[k] + d)], 0, 40)
            if q.mean() < 3:
                continue
            fit = _comb(q, period)
            score = fit * q.mean()
            odd = max(_comb(q, p) for p in (5.0, 5.7, 7.6, 8.7))
            if fit > 0.9 and score > 4 and fit > odd:
                clean = max(clean, (score, d, FLOOR))
            elif fit > 0.4 and score > 8 and fit > 1.15 * odd:
                pale = max(pale, (score, d, max(FLOOR, float(q.mean()))))
        # a verge may beat with the dashes beside it: brighter alone does not make it the line
        same = clean[0] and abs(pale[1] - clean[1]) < SAME and pale[0] > clean[0]
        best = clean if clean[0] and not same else pale
        if best[0]:
            hits.append((a, *best[1:]))
    done, seen = np.zeros(n, bool), []
    for a, d, floor in hits:
        if not any(b != a and abs(b - a) <= 130 for b, *_ in hits):
            continue
        track = ref + d
        on = ridge[i, column(track)] > floor
        on[:a] = on[a + window :] = False
        for u, v in runs_of(on, gap=0.0, least=1.7):
            if (v - u) * STEP < 4.6 and not done[max(0, u - 3) : v + 3].any():
                off = float(track[u : v + 1].mean())
                done[u:v] = True
                if abs(off - centre[(u + v) // 2]) > OFF_CENTRE:
                    seen.append(((u + v) / 2, off, floor))
    seen.sort()
    m = np.array([q[0] for q in seen]) * STEP

    def in_beat(gap: float) -> bool:
        k = round(gap / period)
        return k > 0 and abs(gap / period - k) * period < 0.9

    row = [q for q, at in zip(seen, m, strict=True) if sum(in_beat(abs(at - o)) for o in m[np.abs(m - at) < 40]) >= 3]
    row = _to_its_ends(ridge, ref, centre, row)
    out = [(m, off, True) for m, off in row]
    for (m0, y0), (m1, y1) in zip(row, row[1:], strict=False):
        long = (m1 - m0) * STEP
        k = round(long / period)
        if 2 <= k <= 8 and abs(long / k - period) < 0.35:
            out += [(m0 + (m1 - m0) * f / k, y0 + (y1 - y0) * f / k, False) for f in range(1, k)]
    out.sort()
    cut = [0, *(np.nonzero(np.diff([q[0] for q in out]) * STEP > 1.6 * period)[0] + 1), len(out)]
    lines = [out[a:b] for a, b in zip(cut, cut[1:], strict=False)]
    return [q[:2] for line in lines if sum(q[2] for q in line) >= ROW for q in line]


def _to_its_ends(ridge, ref, centre, row) -> list[tuple[float, float]]:
    """The row with the dashes before and after each stretch of it that stand out at its beat, one hidden at most between.
    row: [(row, m left, how bright a dash is to be there)]."""
    period, out = PERIOD["3/3.5"] / STEP, [q[:2] for q in row]
    at = lambda m, off: float(ridge[np.arange(int(m) - 5, int(m) + 6), column(np.full(11, off))].mean())  # noqa: E731
    for way in (1, -1):
        for m, off, floor in row:
            missed = 0
            while missed < 2 and not any(0 < (q - m) * way < 1.6 * period for q, _ in out):
                m += way * period
                if not 40 < m < len(ridge) - 40:
                    break
                off += ref[int(m)] - ref[int(m - way * period)]
                sides = [d for d in (-0.2, -0.1, 0.0, 0.1, 0.2) if abs(off + d - centre[int(m)]) > OFF_CENTRE]
                if not sides:
                    break
                best, i, d = max((at(m + i, off + d), i, d) for i in range(-3, 4) for d in sides)
                gaps = max(at(m + i + g * period / 2, off + d) for g in (-1, 1))
                if best > floor and best > 1.5 * gaps:
                    m, off, missed = m + i, off + d, 0
                    out.append((m, off))
                else:
                    missed += 1
    return sorted(out)


# --- the side roads -------------------------------------------------------------------------------------------------


def side_centre(strip: Strip, blocked) -> Line | None:
    """A side road's centre line. blocked(points) -> bool: on a crossing or a stop line."""
    ev = evidence(strip, asphalt(strip), two_ages=False)
    if ev.use.sum() * STEP < 12:
        return None
    seen = np.where(ev.lane & ev.use[:, None], ev.paint, -0.05)
    track = _track(seen, ev.middle, 0.02, -0.02, 0.004)
    gain, weak = ev.along(seen, track, 1), ev.along(ev.paint, track, 1)
    ground = ev.along(ev.ground, track)
    raw = (ev.along(ev.white, track, 1) - ground) / np.maximum(ground, 40)
    keep = _side_sure(_side_runs(runs_of(gain > FAINT), raw), track, weak, ev)
    if not keep:
        return None
    bare = ev.along(ev.clear, track) & ev.use & (weak < 0.035)
    stop = blocked(strip.centre + strip.normal * track[:, None])
    runs = _side_carry_on(keep, bare, ev, stop)
    wear = lambda x: 1 + int(np.searchsorted([-0.30, -0.25, -0.21, -0.15], -x, side="right"))  # noqa: E731
    return Line(track, [(a, b, kind, wear(x)) for a, b, kind, x in runs])


def _side_runs(runs, raw) -> list[tuple]:
    out = []
    for a, b in runs:
        long = (b - a) * STEP
        fit, period, phase = beat(raw[a:b]) if long > 11 else (0, 0, 0)
        if fit > 0.3 and 4.1 <= period < 4.6:
            out += [(*q, "3/1.3") for q in _cut_dashes(a, b, period, phase)]
        else:
            out.append((a, b, "solid" if long > 5.2 else "?"))
    named = []
    for a, b, kind in out:
        if kind == "?":  # a dash when another is at a dash's beat
            for k, p in PERIOD.items():
                gaps = [abs(abs(u + v - a - b) / 2 * STEP - p) for u, v, _ in out if (v - u) * STEP <= 5.2]
                if min(gaps, default=np.inf) < 0.09 * p + 0.2:
                    kind = k
                    break
        named.append((a, b, kind))
    return named


def _side_sure(runs, track, weak, ev: Evidence) -> list[tuple]:
    first = int(np.argmax(ev.use))
    inside = np.abs(track - ev.middle) <= np.maximum(ev.width / 2 - 1.7, 0.35)
    kinds = Counter(k for *_, k in runs)
    keep = []
    for a, b, kind in runs:
        long, strength = (b - a) * STEP, float(np.median(weak[a:b]))
        at_end = (a - first) * STEP < 30 or (len(track) - b) * STEP < 30
        if kind == "solid":
            ok = strength > 0.125 and long > (5.5 if at_end else 9) and inside[a:b].mean() > 0.7
        else:
            ok = kind in PERIOD and kinds[kind] >= 2 and strength > 0.11
        if ok:
            keep.append((a, b, kind, strength))
    return keep


def _side_carry_on(keep, bare, ev: Evidence, stop) -> list[tuple]:
    """[(a, b, kind, strength)]: the sure runs, on between them, and on at both ends to where bare asphalt shows."""
    hidden = lambda a, b: bare[a:b].mean() if b > a else 0.0  # noqa: E731
    there = np.flatnonzero(ev.strip.read)
    lo, hi = int(there[0]), int(there[-1]) + 1
    out = list(keep)
    for (a, b, kind, x), (u, _, then, y) in zip(keep, keep[1:], strict=False):
        gap, pale = (u - b) * STEP, min(x, y, 0.16)
        if gap <= 0.3 or kind != then:
            continue
        if kind == "solid":
            if gap < 45 and (gap < 4 or hidden(b, u) < 0.5):
                out.append((b, u, kind, pale))
            continue
        long = (u - a) * STEP
        n = round(long / PERIOD[kind])
        if 2 <= n <= 10 and abs(long / n - PERIOD[kind]) < 0.12 * PERIOD[kind] and (n == 2 or hidden(b, u) < 0.8):
            out += [(*q, kind, pale) for q in _dashes_between(a, u, n)]
    for (a, b, kind, x), way in ((keep[0], -1), (keep[-1], 1)):
        pale = min(x, 0.16)
        if kind == "solid":
            start = e = a if way < 0 else b
            while lo <= e + way * 5 <= hi and abs(e - start) * STEP < min(20, (b - a) * STEP * 1.5):
                p, q = sorted((e, e + way * 5))
                if hidden(p, q) > 0.25 or stop[p:q].any() or ev.asphalt[p:q].mean() < 0.6:
                    break
                e += way * 5
            if e != start:
                out.append((*sorted((e, start)), kind, pale))
            continue
        u, step = (a if way < 0 else b - DASH), int(round(PERIOD[kind] / STEP))
        for _ in range(9):
            v = u + way * step
            p, q = sorted((u, v))
            if v < lo or v + DASH > hi or stop[p:q].any() or hidden(v, v + DASH) >= 0.5:
                break
            if ev.asphalt[v : v + DASH].mean() <= 0.6:
                break
            u = v
            out.append((u, u + DASH, kind, pale))
    return sorted(out)
