"""Stop and give-way lines read in the aerial photo, anywhere on a junction's surface.

Both are 0.5 m wide and lie across an arm of the junction; a give-way line is broken every 0.5 m. The strongest ridge in the
picture is walked along both ways, then taken out, and so on (candidates). Those that are wide paint across an arm are kept
(across_arms), without what looks like one: kerbs, the edge of the road, the marks of a speed hump, the stage's own centre
line (believed).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import gaussian_filter1d, uniform_filter1d

from ..core.curve import resample
from .paint_crossings import ANGLES, Filters
from .paint_lines import STEP, wear_of
from .paint_road import Junction

AROUND = 26.0  # m around the junction
WIDE = 0.5  # m across a stop or give-way line
BROKEN = 0.17  # share of its paint that beats every metre: over it, a give-way line
SURE_BEAT = 0.22  # a beat nothing but a give-way line has
JOINS = 3.0  # m from a stop line up to which the centre line that leads there is carried on to it
PAST = 2.0  # the same, for a dash, and for a line that goes over it
ONE_LANE = 3.0  # m: on a one-way road, a line that leaves more of the bar on its left parts two lanes
TWIN = 0.5  # m between the two strokes of a mixed line, at most
LEFT = 0.3  # m of a dash before the bar, under which it goes
DASH_LONG = 4.0
ENDS = 1.0  # m from an end of the bar where the centre line is to be: the end is moved there
LEAST = 9.0  # brightness over both sides (0-255) worth a look


@dataclass
class Bar:
    a: np.ndarray
    b: np.ndarray
    over: float  # its paint over the ground beside it (0-255): the mean, and `top` its clear parts
    top: float
    dark: float  # the ground beside
    differ: float  # between both sides
    uneven: float
    beat: float  # every metre
    filled: float
    arms: list[tuple]  # [(m from its end to the arm, how much it runs along it, 0-1; the arm's number)], nearest first
    arm: tuple | None = None  # the one it lies across: the last two
    stub: bool = False  # a centre line starts from it
    starts: list[np.ndarray] = field(default_factory=list)  # the middles of those
    edge: bool = False  # it lies along the edge of the stage's road
    wide: float = 0.0
    one_way: bool = False  # so is its arm: it goes over the whole width
    centre: str = "centre"  # the kind of its road's centre line
    corner: str = ""  # its end, "a" or "b", where the centre line meets it
    out: float = 0.0  # the side its traffic comes from: 1 that of `across`, -1 the other, 0 not known
    way: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        self.long = float(np.hypot(*(self.b - self.a)))
        self.way = (self.b - self.a) / self.long
        self.across = np.array([-self.way[1], self.way[0]])

    @property
    def middle(self) -> np.ndarray:
        return (self.a + self.b) / 2

    @property
    def wear(self) -> int:
        return wear_of(self.top / max(self.dark, 40))

    def like(self, o: Bar) -> bool:
        """Whether it is the other one, seen again."""
        m = self.middle - o.a
        same_way = abs((self.b - self.a) @ o.way) / self.long > 0.93
        return abs(m @ o.across) < 0.9 and -0.8 < m @ o.way < o.long + 0.8 and same_way


def bar_filters() -> Filters:
    r = np.arange(-12, 13) * STEP
    x, y = np.meshgrid(r, -r)
    out = []
    for t in ANGLES:
        u, v = x * np.cos(t) + y * np.sin(t), -x * np.sin(t) + y * np.cos(t)
        for off, wide in ((0.0, 0.17), (0.85, 0.2), (-0.85, 0.2)):
            q = np.exp(-((u / 1.1) ** 2) / 2 - ((v - off) / wide) ** 2 / 2)
            out.append(q / q.sum())
    return Filters(np.array(out))


def _profile(photos, p, d, t) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The brightness along a line through p, and 0.85 m to both sides of it."""
    n = np.array([-d[1], d[0]])
    v = np.nan_to_num(photos.white(p + t[:, None, None] * d + np.array([-0.15, 0, 0.15, 0.85, -0.85])[:, None] * n))
    return v[:, :3].max(1), v[:, 3], v[:, 4]


def _grow(on: np.ndarray, start: int, way: int) -> int:
    """The last place `on` from start, over gaps of 9 at most."""
    end, gap, i = start, 0, start
    while 0 <= i < len(on) and gap <= 9:
        end, gap = (i, 0) if on[i] else (end, gap + 1)
        i += way
    return end


def candidates(j: Junction, points, white, on, photos, filters: Filters) -> list[Bar]:
    """Every painted ridge of 2.2 to 18 m on the junction. points, white: a picture of it (Photos.grid); on: its pixels
    on the road."""
    g = np.nan_to_num(white)
    best, which = np.zeros(g.shape), np.zeros(g.shape, int)
    answers = filters(g)
    for k in range(len(ANGLES)):
        middle, left, right = next(answers), next(answers), next(answers)
        s = middle - np.maximum(left, right)
        w = s > best
        best[w], which[w] = s[w], k
    left = best * on
    arms = [resample(a.line, 0.5)[1] for a in j.arms]
    out: list[Bar] = []
    for _ in range(70):
        y, x = np.unravel_index(left.argmax(), left.shape)
        if left[y, x] < LEAST:
            break
        p, d = _straighten(points[y, x], ANGLES[which[y, x]], photos)
        t = np.arange(-15, 15.01, 0.1)
        ridge, s1, s2 = _profile(photos, p, d, t)
        over = gaussian_filter1d(ridge - np.maximum(s1, s2), 1)
        on_line = over > 0.4 * np.percentile(over[130:171], 85)
        lo, hi = _grow(on_line, 150, -1), _grow(on_line, 150, 1)
        # its strength over all of it; its weak ends go
        strong = uniform_filter1d((over > 0.4 * np.percentile(over[lo : hi + 1], 80)).astype(float), 11) > 0.35
        strong = np.flatnonzero(strong[lo : hi + 1]) + lo
        if len(strong) < 10:
            left[max(y - 4, 0) : y + 5, max(x - 4, 0) : x + 5] = 0
            continue
        strong = max(np.split(strong, np.flatnonzero(np.diff(strong) > 9) + 1), key=len)
        lo, hi = int(strong[0]), int(strong[-1])
        a, b, long = p + d * t[lo], p + d * t[hi], (hi - lo) * 0.1
        q = points - a
        u, v = q @ d, q @ np.array([-d[1], d[0]])
        left[(np.abs(v) < 0.8) & (u > -0.6) & (u < long + 0.6)] = 0
        left[max(y - 2, 0) : y + 3, max(x - 2, 0) : x + 3] = 0
        if 2.2 <= long <= 18:
            k = slice(lo, hi + 1)
            out.append(_bar(a, b, over[k], s1[k], s2[k], arms))
    return out


def _straighten(p, angle, photos) -> tuple[np.ndarray, np.ndarray]:
    """The line near p with the most paint: a point of it and its direction."""
    a = angle + np.radians(np.arange(-9, 9.1, 1.5))
    t, aside = np.arange(-3, 3.01, 0.1), np.arange(-0.3, 0.31, 0.1)
    d = np.stack([np.cos(a), np.sin(a)], axis=1)
    n = np.stack([-d[:, 1], d[:, 0]], axis=1)
    # (line, place along it, angle, the ridge and both its sides): read once, 0.05 m apart across
    off = np.arange(-1.15, 1.151, 0.05)
    v = np.nan_to_num(photos.white(p + t[:, None, None, None] * d[:, None] + off[:, None] * n[:, None]))
    at = lambda o: v[:, :, int(round((o + 1.15) / 0.05))]  # noqa: E731
    over = [
        np.maximum.reduce([at(o - 0.15), at(o), at(o + 0.15)]) - np.maximum(at(o - 0.85), at(o + 0.85)) for o in aside
    ]
    score = np.clip(over, 0, 60).mean(axis=1)
    o, k = np.unravel_index(score.argmax(), score.shape)
    return p + aside[o] * n[k], d[k]


def _bar(a, b, over, s1, s2, arms) -> Bar:
    long = np.hypot(*(b - a))
    d, mid = (b - a) / long, (a + b) / 2
    lies = []
    for k, line in enumerate(arms):
        far = np.hypot(*(line - mid).T)
        i = int(far.argmin())
        way = line[min(i + 2, len(line) - 1)] - line[max(i - 2, 0)]
        lies.append((float(far[i] - long / 2), float(abs(d @ way) / max(np.hypot(*way), 1e-9)), k))
    wave = over - gaussian_filter1d(over, 6)
    x = np.arange(len(over)) * 0.1
    beat = max(abs((wave * np.exp(2j * np.pi * x / p)).mean()) * 2 for p in (0.9, 0.95, 1.0, 1.05, 1.1))
    top, sides = float(np.percentile(over, 80)), np.r_[s1, s2]
    return Bar(
        a, b, float(over.mean()), top, float(np.median(sides)), float(abs(np.median(s1) - np.median(s2))),
        float(sides.std()), float(beat / max(over.mean(), 1)), float((over > 0.35 * top).mean()),
        sorted(lies),
    )  # fmt: skip


def _paint_width(bar: Bar, photos) -> float:
    """m of full paint across it."""
    t, v = np.arange(0.3, bar.long - 0.2, 0.1), np.arange(-1.2, 1.21, 0.1)
    p = np.nanmean(photos.white(bar.a + t[:, None, None] * bar.way + v[None, :, None] * bar.across), 0)
    ground = np.interp(v, [-1.2, 1.2], [p[:4].mean(), p[-4:].mean()])
    return float(np.clip((p - ground)[np.abs(v) < 0.75], 0, None).sum() * 0.1 / max(ground.mean(), 40))


def _crossed_arm(bar: Bar) -> tuple | None:
    """The arm the line lies across. One along the stage's edge may meet its side road at a slant, or a give-way line be
    seen in part only."""
    slack, slant = 2.5, 0.8
    if bar.edge:
        slack, slant = (5.0 if bar.beat >= SURE_BEAT else 2.5), 0.95
    return next(((along, k) for far, along, k in bar.arms if far < slack and along < slant), None)


def _clean(bar: Bar) -> bool:
    """Whether the ground beside is asphalt on both sides; along the stage's edge clear paint may have a verge or a shadow
    beside it, and a give-way line's beat tells it from anything else."""
    if bar.edge and (bar.over >= 40 or bar.beat >= SURE_BEAT):
        return bar.uneven <= 30 and bar.differ <= 36
    return bar.uneven <= 16 and bar.differ <= 22


def across_arms(found: list[Bar], photos, road, crossings) -> tuple[list[Bar], list[tuple]]:
    """(the wide lines across an arm, the thin centre lines that start at one: [(a, b, wear)])."""
    clean = []
    for bar in found:
        p = np.linspace(bar.a, bar.b, 20)
        filled = bar.filled >= (0.65 if bar.beat >= SURE_BEAT else 0.8)
        if filled and bar.dark < 190 and not any(c.holds(p, 0.6).mean() > 0.3 for c in crossings):
            bar.wide, bar.edge = _paint_width(bar, photos), road.beside_edge(bar.a, bar.b)
            bar.arm = _crossed_arm(bar)
            if _clean(bar):
                clean.append(bar)
    wide = []
    for bar in sorted(clean, key=lambda q: -q.wide * min(q.long, 8)):
        enough = bar.wide >= (0.11 if bar.beat >= BROKEN else 0.17) and bar.over >= 26 and bar.long >= 2.6
        if bar.arm and enough and not any(bar.like(o) or o.like(bar) for o in wide):
            wide.append(bar)
    thin: list[Bar] = []
    for bar in sorted(clean, key=lambda q: -q.long * q.over):
        if not 0.04 <= bar.wide <= 0.2 or bar.over < 16 or bar.long < 2.4 or bar.beat >= 0.3:
            continue
        touched = []
        for o in wide:
            end = min((bar.a, bar.b), key=lambda p: abs((p - o.a) @ o.across)) - o.a  # noqa: B023
            beyond = max(-(end @ o.way), end @ o.way - o.long, 0)
            if abs(end @ o.across) < 1.3 and beyond < 1.2 and abs(bar.way @ o.way) <= 0.72:
                touched.append((np.hypot(end @ o.across, beyond), o))
        if touched and not any(bar.like(t) or t.like(bar) for t in thin):
            o = min(touched, key=lambda q: q[0])[1]
            o.stub = True
            o.starts.append(bar.middle)
            thin.append(bar)
    return wide, [(bar.a, bar.b, bar.wear) for bar in thin]


def believed(bar: Bar, j: Junction, road, centre, crossings) -> bool:
    """Whether a wide line across an arm is a stop or give-way line. centre: a tree over the stage's centre line as read
    and its points."""
    t = bar.a + np.linspace(0.1, 0.9, 9)[:, None] * bar.long * bar.way
    inside = min(road.on(t + s * bar.across, 0.2).mean() for s in (-1.0, 1.0))
    give_way = bar.beat >= BROKEN and bar.long > 4.7
    if inside < (0.6 if give_way else 0.5 if bar.over >= 60 else 0.7) or bar.wide > 0.6:
        return False  # the road's edge
    tree, line = centre
    far, i = tree.query(bar.middle)
    way = line[min(i + 3, len(line) - 1)] - line[max(i - 3, 0)]
    along = abs(way @ bar.way) / max(np.hypot(*way), 1e-9)
    if far < 1.1 and along > 0.94 and bar.beat < SURE_BEAT:
        return False  # the stage's centre line
    if (
        not give_way
        and not bar.stub
        and (bar.wide > (0.5 if bar.over >= 50 else 0.45) or bar.wide > 0.42 and bar.long > 8.5)
    ):
        return False  # a kerb
    over_centre = far < bar.long / 2 + 0.3 and along < 0.6
    through = bar.arm[1] in j.through
    crossing = min((float(np.hypot(*(c.bands.reshape(-1, 2) - bar.middle).T).min()) for c in crossings), default=99.0)
    if not bar.stub:  # the marks of a speed hump
        if over_centre and not give_way and not j.arms[bar.arm[1]].route:
            return False
        if over_centre and (crossing < 3.6 or through):
            return False
        if not give_way and (crossing < 2.5 or through and crossing < 9):
            return False
    if give_way:
        return True
    clear = bar.stub or bar.over >= 40
    if bar.over < (30 if bar.stub else 38) or bar.wide < (0.22 if clear else 0.25 if bar.long > 8 else 0.235):
        return False
    if not bar.edge and bar.arm[0] > (0.72 if bar.stub else 0.5):
        return False
    return bar.long >= (2.6 if bar.stub or bar.over >= 60 else 3.3) and (bar.long >= 3.3 or bar.beat <= 0.14)


def set_traffic(bar: Bar, j: Junction) -> None:
    """Tells the bar where its traffic comes from: away from the junction, along the arm it lies across."""
    arm = j.arms[bar.arm[1]]
    bar.centre = "centre" if arm.route else "side centre"
    bar.one_way = arm.way.get("oneway") in ("yes", "true", "1", "-1")
    p = resample(arm.line, 0.5)[1]
    i = int(np.hypot(*(p - bar.middle).T).argmin())
    bar.out = float(np.sign((p[min(i + 4, len(p) - 1)] - p[max(i - 4, 0)]) @ bar.across))


def _towards(line: np.ndarray, bar: Bar, out: float) -> tuple[float, float, np.ndarray] | None:
    """Where the end of `line` (its last point), carried straight on, comes to the bar's face on the side `out`: (m still
    to go, m along the bar, which way), None when it does not lead there."""
    s = np.r_[0, np.hypot(*np.diff(line[::-1], axis=0).T).cumsum()]
    d = line[-1] - line[::-1][min(np.searchsorted(s, 2.0), len(line) - 1)]
    d = d / max(np.hypot(*d), 1e-9)
    side = out * bar.across
    towards, away = -float(d @ side), float((line[-1] - bar.a) @ side) - WIDE / 2
    if towards < 0.6:
        return None
    along = float((line[-1] - bar.a) @ bar.way + d @ bar.way * away / towards)
    return away / towards, along, d


def _leading(bar: Bar, lines: list[tuple], out: float, joins: float, blocked) -> list[tuple]:
    """The centre lines that lead to the bar's face on the side `out`, up to `joins` m from it, the dashes that reach it
    first, then those at its left end, then the nearest: [(m to it, m along the bar, which way, the line's number,
    whether it starts there, its length)]."""
    found = []
    for i, (kind, p, *_) in enumerate(lines):
        if kind != bar.centre or np.hypot(*(p - bar.middle).T).min() > bar.long / 2 + JOINS:
            continue
        long = np.hypot(*np.diff(p, axis=0).T).sum()
        for turned in (False, True):
            q = p[::-1] if turned else p
            if (to := _towards(q, bar, out)) is None:
                continue
            gap, along, d = to
            past, short = (PAST, joins) if long > DASH_LONG else (long, min(joins, PAST))
            near = -past < gap < short
            if near and -ENDS < along < bar.long + ENDS:
                if gap <= 0 or not blocked(q[-1] + np.linspace(0, gap, 9)[:, None] * d).any():
                    found.append((gap, along, d, i, turned, long))
    end = lambda x: lines[x[3]][1][0 if x[4] else -1]  # noqa: E731
    start = lambda x: lines[x[3]][1][-1 if x[4] else 0]  # noqa: E731
    onwards = [x for x in found if x[0] + x[5] > LEFT]
    goes_on = lambda x: any(x[3] != y[3] and np.hypot(*(end(x) - start(y))) < 0.2 for y in onwards)  # noqa: E731
    found = [x for x in found if not goes_on(x)]

    def mid_bar(x) -> bool:
        """Whether it is off the end where the centre line comes, the left one for the traffic: rather a line between
        two lanes."""
        left = np.array([-x[2][1], x[2][0]]) * (1 if out == bar.out else -1)
        return (bar.long - x[1] if bar.way @ left > 0 else x[1]) > ENDS

    return sorted(found, key=lambda x: (x[0] > 0 or x[5] > DASH_LONG, mid_bar(x), abs(x[0])))


def _too_long(bar: Bar, along: float, d: np.ndarray, photos) -> str:
    """The end, "a" or "b", on the left of the centre line that comes along d to `along` on the bar, where the bar was
    read on over the edge of the road: less paint there, a metre of it with hardly any; "" else. A line between two lanes
    that wait, or one across a one-way road, is painted alike on both sides."""
    left = "b" if bar.way @ np.array([-d[1], d[0]]) > 0 else "a"
    t = np.arange(0, bar.long, 0.1)
    ridge, one, other = _profile(photos, bar.a, bar.way, t)
    over = ridge - np.maximum(one, other)
    before, past = t < along - 0.3, t > along + 0.3
    past, kept = (past, before) if left == "b" else (before, past)
    if bar.one_way and past.sum() * 0.1 > ONE_LANE:
        return ""
    if past.sum() < 10 or kept.sum() * 0.1 < 2.6:
        return ""
    usual, weakest = over[kept].mean(), np.convolve(over[past], np.ones(10) / 10, "valid").min(initial=np.inf)
    return left if over[past].mean() < 0.9 * usual and weakest < 0.6 * usual else ""


def _up_to(q: np.ndarray, bar: Bar, out: float, d: np.ndarray, gap: float, width: float) -> np.ndarray:
    """The line q ended on the bar's face, `gap` m further along d (less than 0: before its end), with no notch at a slant."""
    kept = np.flatnonzero((q - bar.a) @ (out * bar.across) <= WIDE / 2 + 0.05)
    tail = len(q)
    while len(kept) and kept[-1] == tail - 1:
        kept, tail = kept[:-1], tail - 1
    notch = width / 2 * abs(d @ bar.way) / abs(d @ bar.across)
    return np.vstack([q[:tail], q[-1] + d * (gap + notch)])


def join(bar: Bar, lines: list[tuple], blocked, photos) -> list[tuple]:
    """The lines [(kind, points, width, wear)], with the centre line that leads to the bar, both strokes of a mixed one,
    drawn up to its face, and none past it. Where it comes to about an end of the bar, or the bar was read too long, that
    end is moved to the line's outer edge: both make a clean corner, at a slant too. blocked(points): where no line is to
    be drawn."""
    out = bar.out
    found = _leading(bar, lines, out, JOINS, blocked)
    if not found:
        out = -out
        found = _leading(bar, lines, out, PAST, blocked)
    if not found:
        return lines
    beyond = [x for x in found if x[0] + x[5] <= LEFT]  # dashes that hardly start before the bar
    before = [x for x in found if x[0] + x[5] > LEFT]
    if any(abs(x[1] - y[1]) < TWIN for x in before for y in beyond):
        gone = {y[3] for y in beyond}
        return join(bar, [x for i, x in enumerate(lines) if i not in gone], blocked, photos)
    lines = list(lines)
    nearest, first, way, _, _, reach = found[0]
    ends = []  # m along the bar of both edges of each stroke
    for k, (gap, along, d, i, turned, long) in enumerate(found):
        over = min(nearest + reach, gap + long) - max(nearest, gap)  # m they go side by side, not one after the other
        abreast = over > (-0.5 if abs(along - first) > 0.2 else 0.2)
        twin = not k or abreast and abs(along - first) < TWIN and d @ way > 0.97 and len(ends) < 4
        if not twin and gap > 0:
            continue
        kind, p, width, wear = lines[i]
        q = _up_to(p[::-1] if turned else p, bar, out, d, gap, width) if long + gap > LEFT else p[:0]
        lines[i] = (kind, q[::-1] if turned else q, width, wear)
        if twin:
            half = width / 2 / abs(d @ bar.across)
            ends += [along - half, along + half]
    if first < ENDS:
        bar.corner = "a"
    elif first > bar.long - ENDS:
        bar.corner = "b"
    elif out == bar.out:
        bar.corner = _too_long(bar, first, way, photos)
    start = bar.a
    if bar.corner == "a":
        bar.a = start + bar.way * min(ends)
    elif bar.corner == "b":
        bar.b = start + bar.way * max(ends)
    bar.__post_init__()
    return [x for x in lines if len(x[1]) > 1]


def draw(bar: Bar, photos) -> list[tuple]:
    """The line as marks: one bar, or the give-way line's blocks where the photo has them."""
    if bar.beat < BROKEN:
        return [("stop", np.array([bar.a, bar.b]), WIDE, bar.wear)]
    t = np.arange(0, bar.long, 0.05)
    y = photos.white(bar.a + t[:, None, None] * bar.way + np.array([-0.1, 0.1])[:, None] * bar.across).max(1)
    y = np.nan_to_num(y)
    y = y - gaussian_filter1d(y, 12)
    lit = lambda h: ((t - h) % 1) < WIDE  # noqa: E731
    if bar.corner:
        phase = 0.0 if bar.corner == "a" else (bar.long - WIDE) % 1
    else:
        phase = max(np.arange(0, 1, 0.05), key=lambda h: y[lit(h)].mean() - y[~lit(h)].mean())
    at = [w for w in np.arange(phase - 1, bar.long, 1.0) if w > -0.2 and w + WIDE < bar.long + 0.25]
    return [("give way", bar.a + np.array([[w], [w + WIDE]]) * bar.way, WIDE, bar.wear) for w in at]
