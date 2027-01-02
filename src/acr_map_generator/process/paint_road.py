"""The road the painted lines are looked for on (process/road_paint.py): its paved surface, its junctions with their arms,
and which roads go through them by their OSM class."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np
from scipy.spatial import cKDTree

from ..core import manifest
from ..core.curve import arc_length, left_normals, resample
from ..core.surfaces import SURFACES
from .surface import SurfaceLabels

RANK = {
    "motorway": 7, "trunk": 6, "primary": 5, "secondary": 4, "tertiary": 3, "unclassified": 2, "residential": 2,
    "living_street": 1, "service": 0, "track": -1,
}  # fmt: skip
WIDTHS = {5: 7.0, 4: 6.5, 3: 6.0, 2: 5.0, 1: 4.5, 0: 4.0, -1: 3.0}  # m of a side road by rank, where nothing tells it
MEASURED = (8.0, 35.0)  # m from where a side road starts: its width is measured there, clear of the junction
EDGE = 1.6  # m from the stage's edge as built: its give-way line is about there
CORNER = 3.0  # m a junction's corners reach past its roads
NEAR = 32.0  # m around a junction that have corners
JOINED = 14.0  # m along the route within which side roads are of one junction
ARM = 45.0  # m of the route that are an arm of a junction
PAVED = tuple(k for k, s in SURFACES.items() if s.category == "Tarmac")


@dataclass
class Arm:
    line: np.ndarray  # from the junction outwards
    way: dict  # the OSM way's highway, name, ref, rank
    route: bool

    @property
    def direction(self) -> np.ndarray:
        q = resample(self.line, 1.0)[1]
        d = q[min(14, len(q) - 1)] - q[min(3, len(q) - 2)]
        return d / max(np.hypot(*d), 1e-9)


@dataclass
class Junction:
    m: float  # along the route
    at: np.ndarray
    arms: list[Arm]
    through: tuple[int, ...] = field(default=())  # the two arms of the road that goes on


class Ways:
    """The OSM roads, looked up by place and direction."""

    def __init__(self, features: list[dict]) -> None:
        pts, dirs, whose, self.ways = [], [], [], []
        for f in features:
            p = f["properties"]
            line = np.array(f["geometry"]["coordinates"], float)[:, :2]
            if p.get("highway", "").removesuffix("_link") not in RANK or len(line) < 2:
                continue
            q = resample(line, 1.0)[1]
            if len(q) < 2:
                continue
            pts.append(q)
            d = np.gradient(q, axis=0)
            dirs.append(d / np.maximum(np.hypot(*d.T), 1e-9)[:, None])
            whose.append(np.full(len(q), len(self.ways)))
            self.ways.append({**p, "rank": RANK[p["highway"].removesuffix("_link")]})
        self._dirs = np.vstack(dirs) if pts else np.zeros((0, 2))
        self._whose = np.concatenate(whose) if pts else np.zeros(0, int)
        self._tree = cKDTree(np.vstack(pts)) if pts else None

    def along(self, p: np.ndarray, d: np.ndarray) -> dict:
        """The way at p that goes along d, {} without one."""
        near = self._tree.query_ball_point(p, 9.0) if self._tree else []
        if not near:
            return {}
        near = np.array(near)
        turned = np.abs(self._dirs[near] @ d)
        cost = np.hypot(*(self._tree.data[near] - p).T) + 6 * (1 - turned)
        cost[turned < 0.8] = np.inf
        k = int(cost.argmin())
        return self.ways[self._whose[near[k]]] if np.isfinite(cost[k]) else {}

    def mostly(self, line: np.ndarray) -> dict:
        """The way most of the line follows, {} without one."""
        if self._tree is None:
            return {}
        d, k = self._tree.query(line)
        whose = self._whose[k[d < 8]]
        return self.ways[int(np.bincount(whose).argmax())] if len(whose) else {}


class Road:
    """cl (n, 2): the stage's line; left, right: its half widths; paved: per vertex; sides: the side roads' lines."""

    def __init__(self, cl, left, right, paved, sides=(), labels: SurfaceLabels | None = None, ways: Ways | None = None):
        self.cl, self.left, self.right, self.paved = cl[:, :2], left, right, paved
        self.s, self.normals, self.sides = arc_length(self.cl), left_normals(self.cl), list(sides)
        self.ways = ways or Ways([])
        self._tree = cKDTree(self.cl)
        self._labels = labels if labels is not None and labels.ok else None
        if self._labels is not None:
            self._is_paved = np.isin(self._labels.names, PAVED)
            self._is_loose = ~self._is_paved
            self._is_loose[0] = False  # not told: not road, or not seen
        lanes = [self._lane(x) for x in self.sides]
        self._lanes = cKDTree(np.vstack([p for p, _ in lanes])) if lanes else None
        self._half = np.concatenate([np.full(len(p), h) for p, h in lanes]) if lanes else np.zeros(0)
        self._mouths = cKDTree(np.array([x[0] for x in self.sides])) if lanes else None

    def _lane(self, line: np.ndarray) -> tuple[np.ndarray, float]:
        """(a side road's middle every 0.5 m, its half width), measured on the surface step's cells where they tell."""
        t, q = resample(line, 0.5)
        n, r = left_normals(q) if len(q) > 1 else np.zeros_like(q), np.arange(0, 6.01, 0.25)
        k = (t > MEASURED[0]) & (t < MEASURED[1])
        if self._labels is not None and k.sum() >= 10:
            sides = [
                self._labels.label_at(*np.moveaxis(q[k, None] + s * n[k, None] * r[:, None], -1, 0)) > 0
                for s in (1, -1)
            ]
            left, right = (np.where(on.all(1), 6.0, r[np.argmin(on, 1)]) for on in sides)
            good = (left + right > 2.4) & (left + right < 9.5)
            if good.sum() >= 10:
                aside = np.clip(np.median((left - right)[good]) / 2, -1.5, 1.5) * np.clip((t - 3) / 8, 0, 1)
                return q + n * aside[:, None], float(np.percentile((left + right)[good], 35)) / 2
        rank = self.ways.mostly(q).get("rank", 2)
        return q, WIDTHS[min(int(rank), 5)] / 2

    @classmethod
    def of(cls, stage) -> Road:
        from ..core.files import read_feature
        from .centreline import stage_edges
        from .junctions import side_road_lines

        path = manifest.layer_path(stage.area, "centreline")
        if path is None:
            raise FileNotFoundError(f"needs a centreline; run: build {stage.name}")
        feat = read_feature(path)
        cl = np.array(feat["geometry"]["coordinates"], float)
        left, right = stage_edges(stage, feat)
        roads = manifest.layer_path(stage.area, "roads")
        features = json.loads(roads.read_text(encoding="utf-8"))["features"] if roads and roads.exists() else []
        s = arc_length(cl[:, :2])
        paved = np.isin(stage.surface_at(s, cl[:, :2], s), PAVED)
        return cls(cl, left, right, paved, side_road_lines(stage), SurfaceLabels(stage.area), Ways(features))

    def point(self, m: float) -> np.ndarray:
        return np.array([np.interp(m, self.s, self.cl[:, k]) for k in (0, 1)])

    def away(self, p: np.ndarray) -> np.ndarray:
        """Whether the points p are off the stage's own road."""
        d, k = self._tree.query(p, workers=-1)
        return d > np.maximum(self.left[k], self.right[k]) + 0.8

    def beside_edge(self, a: np.ndarray, b: np.ndarray) -> bool:
        """Whether the segment a-b lies along an edge of the stage's road, where a side road's traffic stops."""
        mid = (a + b) / 2
        d, k = self._tree.query(mid)
        off = float((mid - self.cl[k]) @ self.normals[k])
        way = (b - a) / max(np.hypot(*(b - a)), 1e-9)
        half = self.left[k] if off > 0 else self.right[k]
        return bool(abs(way @ self.normals[k]) < 0.3 and d < abs(off) + 1.5 and abs(abs(off) - half) < EDGE)

    def on_stage(self, p: np.ndarray, reach: float = 2.6) -> np.ndarray:
        """Whether the points p are within `reach` m of the stage's line."""
        return self._tree.query(p)[0] < reach

    def band(self, p: np.ndarray, grow: float = 0.0) -> np.ndarray:
        """Whether the points p (..., 2) are on the stage's own paved road, or within `grow` m of it."""
        d, k = self._tree.query(p, workers=-1)
        off = ((p - self.cl[k]) * self.normals[k]).sum(-1)
        inside = (off <= self.left[k] + grow) & (off >= -self.right[k] - grow)
        return inside & (d < np.abs(off) + 1.5) & self.paved[k]

    def lanes(self, p: np.ndarray, grow: float = 0.0) -> np.ndarray:
        """As band(), or on a side road."""
        p = np.asarray(p, float)
        here = self.band(p, grow)
        if self._lanes is not None:
            d, k = self._lanes.query(p, workers=-1)
            here |= (d <= self._half[k] + grow) & self._not_loose(p)
        return here

    def _not_loose(self, p: np.ndarray) -> np.ndarray:
        """False where the surface step has loose ground."""
        if self._labels is None:
            return np.ones(p.shape[:-1], bool)
        return ~self._is_loose[self._labels.label_at(p[..., 0], p[..., 1])]

    def on(self, p: np.ndarray, grow: float = 0.0) -> np.ndarray:
        """As lanes(), with the corners of the junctions."""
        p = np.asarray(p, float)
        here = self.lanes(p, grow)
        if self._labels is None or self._mouths is None:
            return here
        corner = ~here & (self._mouths.query(p)[0] < NEAR)
        q = p[corner]
        here[corner] = self._is_paved[self._labels.label_at(q[:, 0], q[:, 1])] & self.lanes(q, CORNER)
        return here

    def junctions(self) -> list[Junction]:
        """Where paved side roads of some rank leave the stage's line, with the arms of each place."""
        found = []
        for line in self.sides:
            q = resample(line, 1.0)[1]
            d, k = self._tree.query(line[0])
            if d >= 1.0 or len(q) < 10 or not self.paved[k]:
                continue
            far = min(12, len(q) - 2)
            along = q[min(far + 3, len(q) - 1)] - q[far - 3]
            way = self.ways.along(q[far], along / max(np.hypot(*along), 1e-9)) or {"rank": 2}
            if way["rank"] >= 1:
                found.append((float(self.s[k]), Arm(line, way, False)))
        found.sort(key=lambda x: x[0])
        groups: list[list] = []
        for m, arm in found:
            if groups and m - groups[-1][-1][0] < JOINED:
                groups[-1].append((m, arm))
            else:
                groups.append([(m, arm)])
        return [self._junction(g) for g in groups]

    def _junction(self, group) -> Junction:
        ms = [m for m, _ in group]
        arms = []
        for end, sign in ((min(ms), -1), (max(ms), 1)):
            t = np.clip(end + sign * np.arange(0.0, ARM + 0.1), 0, self.s[-1])
            line = np.column_stack([np.interp(t, self.s, self.cl[:, k]) for k in (0, 1)])
            if np.hypot(*(line[-1] - line[0])) < 5:
                continue
            line = line[np.r_[True, np.diff(t) != 0]]
            arm = Arm(line, {}, True)
            arm.way = self.ways.along(line[min(14, len(line) - 1)], arm.direction) or {"rank": 2}
            arms.append(arm)
        arms += [a for _, a in group]
        m = float(np.mean(ms))
        return Junction(m, self.point(m), arms, _through(arms))


def _through(arms: list[Arm]) -> tuple[int, ...]:
    """The two arms that are one road going on: alike in rank and name, nearly straight."""
    best, pair = -np.inf, ()
    same = lambda a, b, key: a.way.get(key) and a.way.get(key) == b.way.get(key)  # noqa: E731
    for i, a in enumerate(arms):
        for j, b in enumerate(arms[:i]):
            straight = -float(a.direction @ b.direction)
            if straight < -0.2:
                continue
            ranks = a.way["rank"], b.way["rank"]
            score = 2.0 * min(ranks) - 1.2 * abs(ranks[0] - ranks[1]) + 2 * straight
            score += 1.5 * bool(same(a, b, "name") or same(a, b, "ref")) + 0.4 * (a.route and b.route)
            if score > best:
                best, pair = score, (j, i)
    return pair
