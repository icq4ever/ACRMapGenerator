"""What carries a bridge: its piers and the arches between them, from the point cloud.

A laser that looks at a bridge from the side hits its faces under the deck: a pier down to the ground or the water, the
wall over an arch down to the arch's edge. Those points lie in one upright plane on each side. Where they come low down
is a pier (or the foot of an arch); the lowest of them in between draw the arch."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

SHORTEST_M, LEAST_DEPTH_M = 20.0, 2.5  # of a bridge looked at: its length, and the road over the ground
DECK_M = 0.8  # m from the road to a deck's underside, as it is drawn (export/bridge_gap.THICK)
BELOW = 1.2  # m under the road: below the deck's edge and its cornice
CLEAR_M = 0.8  # m over the ground or the water: lower are grass, boats, stones
FACE_M = 0.45  # m in and out of the face's plane
FACE_OUT = (-0.7, 1.1)  # m out from the middle of the guard: where the face is looked for
LOW_SHARE = 0.55  # of the height under the deck: a pier is seen lower than this ...
TALL_SHARE = 0.3  # ... over this much of that height at least ...
HIGH_SHARE = 0.45  # ... and higher than this: a bush is not
LEAST_POINTS = 3  # of a pier
FLAT, BEYOND_M = 1.5, 2.0  # times as many in the face as in the 2 m before it: a tree's are all over
EVEN = 0.06  # of the distance between two piers: how evenly they stand
SAME_M = 3.0  # m along the road: nearer together is one pier
PIER_M = (1.2, 20.0)  # its length along the road
WIDE_M, NARROW = 5.0, 0.25  # m: longer are the arches beside it, seen down to it, and it is this share of them
ABUTMENT_M, ABUTMENT_SHARE = 12.0, 0.55  # a pier this near to where the ground has come up to this share of the depth
ARCH_SHARE = 0.3  # of a span: where its edge is seen, for an arch
ARCH_RISE_M = 1.0  # m from its foot to its crown at least
ARCH_OFF_M = 0.45  # m the edge is off the arch at the middle one of the places
POWERS = (1.6, 2.0, 2.5, 3.0, 4.0)  # of the arches' curve: a parabola is 2, a flat one with round corners 4


class Arch(NamedTuple):
    from_m: float
    to_m: float
    crown_m: float  # m under the road
    foot_m: float
    power: float

    def under(self, s: np.ndarray) -> np.ndarray:
        """m from the road down to its edge."""
        t = np.abs(2 * (np.asarray(s, float) - self.from_m) / (self.to_m - self.from_m) - 1)
        return self.crown_m + (self.foot_m - self.crown_m) * np.minimum(t, 1.0) ** self.power


class Spans(NamedTuple):
    from_m: float  # the end of the abutment, where it is seen, else of the bridge
    to_m: float
    out_m: tuple[float, float]  # (left, right) from the road's middle to the face
    piers: list[tuple[float, float]]  # from, to along the road
    arches: list[Arch]


def _face(out: np.ndarray, guard_m: float) -> float | None:
    """How far out most points near the guard's line are."""
    out = out[(out > guard_m + FACE_OUT[0] - FACE_M) & (out < guard_m + FACE_OUT[1] + FACE_M)]
    if len(out) < LEAST_POINTS:
        return None
    edges = np.arange(guard_m + FACE_OUT[0], guard_m + FACE_OUT[1], 0.1)
    n = np.array([(np.abs(out - a) < FACE_M / 2).sum() for a in edges])
    return float(np.median(out[np.abs(out - edges[n.argmax()]) < FACE_M / 2]))


def _groups(s: np.ndarray) -> list[np.ndarray]:
    s = np.sort(s)
    return np.split(s, np.flatnonzero(np.diff(s) > SAME_M) + 1) if len(s) else []


def _evenly(piers: list[tuple[float, float]], s: np.ndarray, start: float, end: float) -> list[tuple[float, float]]:
    """The piers with those that stand as far apart as the others and that fewer points show."""
    if len(piers) < 3:
        return piers
    middles = np.array([sum(p) / 2 for p in piers])
    step, half = float(np.diff(middles).min()), float(np.median([b - a for a, b in piers])) / 2
    if np.abs(np.diff(middles) / step - np.round(np.diff(middles) / step)).max() > EVEN:
        return piers
    first = middles[0] - step * np.floor((middles[0] - start) / step)
    out = list(piers)
    for m in np.arange(first, end, step):
        if min(m - start, end - m) < SAME_M or np.abs(middles - m).min() < step / 2:
            continue
        seen = s[np.abs(s - m) < SAME_M]
        if len(seen) >= 2:
            at = float(np.median(seen))
            out.append((round(at - half, 2), round(at + half, 2)))
    return sorted(out)


def _arch(s: np.ndarray, down: np.ndarray, a: float, b: float, deepest: float) -> Arch | None:
    """The arch from a to b whose edge the lowest points (down: m under the road) draw; None when they draw none."""
    at = np.arange(a, b, 1.0)
    low = np.array([down[(s >= x) & (s < x + 1)].max(initial=0.0) for x in at])
    at, seen = at + 0.5, low > 0
    half = (a + b) / 2
    if seen.mean() < ARCH_SHARE or not (seen & (at < half)).any() or not (seen & (at > half)).any():
        return None
    best = None
    for crown in np.arange(DECK_M, deepest - ARCH_RISE_M, 0.2):
        for foot in np.arange(crown + ARCH_RISE_M, deepest + 0.1, 0.25):
            for p in POWERS:
                arch = Arch(a, b, round(float(crown), 2), round(float(foot), 2), p)
                off = float(np.abs(arch.under(at[seen]) - low[seen]).mean())
                if best is None or off < best[0]:
                    best = off, arch
    if best is None or np.median(np.abs(best[1].under(at[seen]) - low[seen])) > ARCH_OFF_M:
        return None
    return best[1]


def measure(s, lat, z, depth, guards_m: tuple[float, float], from_m: float, to_m: float) -> Spans | None:
    """The spans of a bridge. Points: s m along the road, lat m left of its middle, z m above its height there; depth(s):
    m from the road down to the ground or the water; guards_m: (left, right) from the road's middle to the guard. None
    where nothing is seen that carries it."""
    k = (s >= from_m) & (s <= to_m) & (z < -BELOW)
    s, lat, z = s[k], lat[k], z[k]
    deep = np.asarray(depth(s), float)
    k = -z < deep - CLEAR_M
    s, lat, down, deep = s[k], lat[k], -z[k], deep[k]
    at = np.arange(from_m, to_m, 1.0)
    deepest = float(np.percentile(depth(at), 75)) if len(at) else 0.0
    if to_m - from_m < SHORTEST_M or deepest < LEAST_DEPTH_M:
        return None
    faces, on, before = [], np.zeros(len(s), dtype=bool), np.zeros(len(s), dtype=bool)
    for sign, guard_m in zip((1.0, -1.0), guards_m):
        face = _face(lat[lat * sign > 0] * sign, guard_m)
        faces.append(face)
        if face is not None:
            on |= np.abs(lat * sign - face) < FACE_M
            before |= (lat * sign >= face + FACE_M) & (lat * sign < face + FACE_M + BEYOND_M)
    if faces == [None, None]:
        return None
    left, right = (f if f is not None else next(x for x in faces if x is not None) for f in faces)
    before &= down < LOW_SHARE * deep  # lower down is what the current breaks on
    loose, s, down, deep = s[before], s[on], down[on], deep[on]
    piers, start, end = [], from_m, to_m
    bank = at[depth(at) < ABUTMENT_SHARE * deepest]
    middle_m = (from_m + to_m) / 2
    for g in _groups(s[down > LOW_SHARE * deep]):
        a, b = float(g[0]), float(g[-1])
        mine = (s >= a - 0.5) & (s <= b + 0.5)
        if (
            len(g) < LEAST_POINTS
            or b - a > PIER_M[1]
            or mine.sum() < FLAT * ((loose >= a - 1) & (loose <= b + 1)).sum()
        ):
            continue
        high = np.median(deep[mine])
        if np.ptp(down[mine]) < TALL_SHARE * high or down[mine].min() > HIGH_SHARE * high:
            continue
        if b - a > WIDE_M:
            a, b = ((a + b) / 2 + way * (b - a) * NARROW / 2 for way in (-1, 1))
        if ((bank > a - ABUTMENT_M) & (bank < min(a, middle_m))).any():
            start = max(start, b)
        elif ((bank < b + ABUTMENT_M) & (bank > max(b, middle_m))).any():
            end = min(end, a)
        else:
            m, half = (a + b) / 2, max(b - a, PIER_M[0]) / 2
            piers.append((round(m - half, 2), round(m + half, 2)))
    piers = [p for p in piers if start + SAME_M < p[0] and p[1] < end - SAME_M]
    piers = _evenly(piers, s, start, end)
    arches = []
    ends = [start, *(x for p in piers for x in p), end]
    for a, b in zip(ends[::2], ends[1::2]):
        if b - a > 4.0 and (arch := _arch(s, down, a, b, deepest)) is not None:
            arches.append(arch)
    if arches:  # those of its spans where the edge was not seen are as the nearest one
        for a, b in zip(ends[::2], ends[1::2]):
            if b - a > 4.0 and not any(x.from_m == a for x in arches):
                like = min(arches, key=lambda x: abs(x.from_m - a))
                long = like.to_m - like.from_m  # what is left of an outer span is the abutment's; no wall is that long
                if start < a and b < end or b - a - long > ABUTMENT_M:
                    long = b - a
                long = min(long, b - a)
                arches.append(
                    like._replace(from_m=a, to_m=a + long) if b == end else like._replace(from_m=b - long, to_m=b)
                )
        arches.sort()
    if not piers and not arches:
        return None
    return Spans(round(start, 2), round(end, 2), (round(left, 2), round(right, 2)), piers, arches)


def as_json(b: Spans) -> dict:
    return {**b._asdict(), "arches": [a._asdict() for a in b.arches]}


def from_json(b: dict) -> Spans:
    return Spans(
        b["from_m"], b["to_m"], tuple(b["out_m"]), [tuple(p) for p in b["piers"]], [Arch(**a) for a in b["arches"]]
    )
