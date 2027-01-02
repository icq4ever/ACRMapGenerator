"""What carries a bridge, drawn under its deck: the piers and arches the point cloud shows (process/bridge_spans.py), in
the game's stone or concrete (WALLS). Decor: nothing drives into it."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from ..core.raster import Ground
from ..process.bridge_spans import DECK_M, Spans
from .ir_objects import template
from .terrain_mesh import VERGE, VERGE_MID

TEMPLATE = "acrmg_bridge_"  # + its number
STEP = 1.0  # m along an arch
PROUD = 0.03  # m the arches' faces stand out from the deck's sides, which they cover
INSET = 0.5  # m a pier under a flat deck stays in from the deck's edge
FOOT = 1.0  # m into the ground
CROSSING = 2.0  # m under the deck at least: a road there passes under it, else it is the deck, driven twice
UNDER_DECK = DECK_M - 0.05  # m under the road: how high what stands across it goes
HEADROOM = 6.0  # m over the road: the builder's stage-check refuses what has no collider under it (overhang_height_m)
ABUTMENT = 15.0  # m past the outer arches: the wall goes on to where the ground comes up, this far at most


class Masonry(NamedTuple):
    """A material of the game's whose own pieces have no vertex colours either."""

    material: str
    scale: float  # of its UV0 per m
    top: float  # v at the top of a face
    body: float  # m of wall in its picture, before it is turned over


STONES = "/Game/Props/MonteCarloProps/"
WALLS = {
    "light_stone": Masonry(STONES + "MonBolTownStairsA/MI_StoneWall3", 1 / 3, 0.0, 3.0),  # the arches
    "concrete": Masonry(STONES + "MonBolBridges/MI_BridgeConcreteA12", 0.5, 0.05, 1.6),  # piers alone
}


class _Mesh:
    """Quads in a material's picture, its courses lying level."""

    def __init__(self, style: str):
        self.wall, self.body = WALLS[style], WALLS[style].body
        self.pos, self.nrm, self.tri, self.uv, self.n = [], [], [], [], 0

    def quad(self, corners: np.ndarray, normal: np.ndarray, along, down) -> None:
        """(4, 3) corners, counter-clockwise from outside; along, down: m in the picture, per corner."""
        d = np.mod(np.asarray(down, float), 2 * self.body)
        v = np.where(d > self.body, 2 * self.body - d, d)
        self.pos.append(corners)
        self.nrm.append(np.tile(normal / max(np.linalg.norm(normal), 1e-9), (4, 1)))
        self.uv.append(
            np.column_stack([np.asarray(along, float) * self.wall.scale, self.wall.top + v * self.wall.scale])
        )
        self.tri.append(np.array([[0, 1, 2], [0, 2, 3]]) + self.n)
        self.n += 4

    def face(self, a: np.ndarray, b: np.ndarray, top, low, along: tuple[float, float], out: np.ndarray) -> None:
        """An upright face from plan point a to b, its top and its low edge at both (heights); out: which way it looks."""
        rows = int(np.ceil((max(top) - min(low)) / self.body - 1e-9))
        flip = np.cross(np.r_[b - a, 0.0], [0.0, 0.0, 1.0])[:2] @ out < 0
        for k in range(rows):
            hi = [max(t - k * self.body, lo) for t, lo in zip(top, low)]
            to = [max(t - (k + 1) * self.body, lo) for t, lo in zip(top, low)]
            if hi[0] - to[0] + hi[1] - to[1] < 1e-6:
                continue
            c = np.array([[*a, to[0]], [*b, to[1]], [*b, hi[1]], [*a, hi[0]]])
            u, d = (
                [along[0], along[1], along[1], along[0]],
                [top[0] - to[0], top[1] - to[1], top[1] - hi[1], top[0] - hi[0]],
            )
            d = [x if k == 0 or i < 2 else k * self.body for i, x in enumerate(d)]
            order = [1, 0, 3, 2] if flip else [0, 1, 2, 3]
            self.quad(c[order], np.r_[out, 0.0], np.array(u)[order], np.array(d)[order])

    def mesh(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        return tuple(np.vstack(x) for x in (self.pos, self.nrm, self.tri, self.uv))


def _bridge(b: Spans, style: str, edges, ground: Ground, in_road) -> _Mesh:
    """edges(s) -> (plan points and heights (n, 3) of the deck's left edge, of its right); in_road(s): whether a wall there
    would stand in the road that passes under the bridge."""
    m = _Mesh(style)
    solid = bool(b.arches)

    def under(s: np.ndarray) -> np.ndarray:
        d = np.full(len(s), np.inf)
        for a in b.arches:
            k = (s >= a.from_m - 1e-6) & (s <= a.to_m + 1e-6)
            d[k] = np.minimum(d[k], a.under(s[k]))
        return d

    def foot(p: np.ndarray) -> np.ndarray:
        g = ground.sample(p[:, 0], p[:, 1])
        return np.where(np.isfinite(g), g, p[:, 2] - 1.0) - FOOT

    def block(s: np.ndarray, top: float, low, inset: float, ends: bool, soffit: bool) -> None:
        left, right = edges(s)
        across = left[:, :2] - right[:, :2]
        across /= np.linalg.norm(across, axis=1)[:, None]
        left, right = left.copy(), right.copy()
        left[:, :2] -= across * inset
        right[:, :2] += across * inset
        lows = [foot(p) if low is None else np.maximum(p[:, 2] - low, foot(p)) for p in (left, right)]
        tops = [np.maximum(p[:, 2] - top, lo) for p, lo in zip((left, right), lows)]
        for p, lo, hi, way in ((left, lows[0], tops[0], 1), (right, lows[1], tops[1], -1)):
            for i in range(len(s) - 1):
                m.face(p[i, :2], p[i + 1, :2], hi[i : i + 2], lo[i : i + 2], (s[i], s[i + 1]), way * across[i])
        if ends:
            across_at = [
                np.maximum(np.minimum(hi, p[:, 2] - UNDER_DECK), lo) for p, lo, hi in zip((left, right), lows, tops)
            ]
            for i, way in ((0, -1), (-1, 1)):
                out = way * np.array([across[i, 1], -across[i, 0]])
                wide = float(np.hypot(*(left[i, :2] - right[i, :2])))
                m.face(
                    left[i, :2],
                    right[i, :2],
                    (across_at[0][i], across_at[1][i]),
                    (lows[0][i], lows[1][i]),
                    (0.0, wide),
                    out,
                )
        if soffit:
            for i in range(len(s) - 1):
                c = np.array([[*left[i, :2], lows[0][i]], [*left[i + 1, :2], lows[0][i + 1]],
                              [*right[i + 1, :2], lows[1][i + 1]], [*right[i, :2], lows[1][i]]])  # fmt: skip
                n = np.cross(c[1] - c[0], c[3] - c[0])
                if n[2] > 0:
                    c, n = c[::-1], -n
                wide = np.hypot(*(c[1, :2] - c[0, :2])), np.hypot(*(c[2, :2] - c[1, :2]))
                m.quad(c, n, [0, wide[0], wide[0], 0], [0, 0, wide[1], wide[1]])

    if solid:
        for a in b.arches:
            s = np.linspace(a.from_m, a.to_m, max(2, int((a.to_m - a.from_m) / STEP) + 1))
            block(s, 0.0, under(s), -PROUD, False, True)
        for end, way in ((b.arches[0].from_m, -1), (b.arches[-1].to_m, 1)):
            s = end + way * np.arange(0.0, ABUTMENT + STEP, STEP)
            p = np.stack(edges(s))
            over = (p[..., 2] - ground.sample(p[..., 0], p[..., 1])).max(axis=0) > DECK_M
            n = len(s) if over.all() else int((~over).argmax()) + 1
            n = next((i + 1 for i in range(n - 1) if in_road(s[i : i + 2])), n)
            if n > 1:
                block(np.sort(s[:n]), 0.0, None, -PROUD, True, False)
    for p, q in b.piers:
        block(np.linspace(p, q, 2), 0.0 if solid else UNDER_DECK, None, -PROUD if solid else INSET, True, False)
    return m


def build_objects(
    bridges: list[Spans],
    cl,
    hw,
    crossfall,
    s,
    ground: Ground,
    origin,
    s0: float,
    s1: float,
    pavement=None,
) -> tuple[dict | None, dict]:
    """The IR `objects` block of what carries the bridges between s0 and s1, and its meshes; (None, {}) without any.
    Arches are in light stone, piers alone in concrete. cl, hw, crossfall: of the road at s; pavement: (left, right)
    terrain_mesh.Pavement, as wide as the deck is, or None. Where the road passes under its own bridge, a pier that would
    stand in it is left out, the wall past the outer arches ends before it, and a bridge with less than HEADROOM under its
    arches there has none of them."""
    from scipy.spatial import cKDTree

    from ..core.curve import left_normals

    left = left_normals(cl)
    templates, meshes, instances = {}, {}, []

    def edges(t: np.ndarray):
        out = []
        for i, (sign, h) in enumerate(zip((1.0, -1.0), hw)):
            beside = VERGE if pavement is None else np.maximum(pavement[i].at(t)[2], VERGE)
            off = (np.interp(t, s, np.broadcast_to(h, len(s))) + beside) * sign
            e, n, z = (np.interp(t, s, cl[:, k]) for k in range(3))
            lx, ly = np.interp(t, s, left[:, 0]), np.interp(t, s, left[:, 1])
            out.append(np.column_stack([e + lx * off, n + ly * off, z + np.interp(t, s, crossfall) * off]))
        return out

    wide = np.maximum(*(np.broadcast_to(h, len(s)) for h in hw)) + VERGE_MID

    def over_the_road(b: Spans, t: np.ndarray, down) -> np.ndarray:
        """m from the road that passes under the bridge up to what is `down` m under the deck at t; only where that road is."""
        under = (s < b.from_m - wide.max()) | (s > b.to_m + wide.max())
        if not under.any():
            return np.zeros(0)
        a, c = edges(t)
        across = np.linspace(0, 1, 2 + int(np.hypot(*(a[0, :2] - c[0, :2])) / STEP))[:, None, None]
        spots = a + (c - a) * across - np.array([0.0, 0.0, 1.0]) * np.broadcast_to(down, len(t))[:, None]
        spots = spots.reshape(-1, 3)
        away, k = cKDTree(cl[under, :2]).query(spots[:, :2])
        high = spots[:, 2] - cl[under, 2][k]
        deck = high + np.broadcast_to(down, (len(across), len(t))).ravel()
        return high[(away < wide[under][k]) & (deck > CROSSING)]

    def blocks(b: Spans) -> bool:
        arches = ((a, np.linspace(a.from_m, a.to_m, 2 + int((a.to_m - a.from_m) / STEP))) for a in b.arches)
        return any((over_the_road(b, t, a.under(t)) < HEADROOM).any() for a, t in arches)

    for b in bridges:
        if b.from_m < s0 or b.to_m > s1 or blocks(b):
            continue
        in_road = lambda t, b=b: len(over_the_road(b, t, DECK_M)) > 0  # noqa: E731
        b = b._replace(piers=[p for p in b.piers if not in_road(np.linspace(*p, 5))])
        style = "light_stone" if b.arches else "concrete"
        m = _bridge(b, style, edges, ground, in_road)
        if not m.n:
            continue
        pos, nrm, tri, uv = m.mesh()
        at = pos.mean(axis=0)
        name = f"{TEMPLATE}{len(meshes)}"
        flip = lambda p: np.column_stack([p[:, 0], p[:, 2], -p[:, 1]])  # noqa: E731
        meshes[name] = (flip(pos - at), flip(nrm), tri, f"bridge_{style}", uv)
        templates[name] = {
            **template(name, "acr-map-generator bridges", [], decor=True),
            "acr_material": WALLS[style].material,
        }
        place = [round(float(v), 3) for v in (at[0] - origin[0], at[2], origin[1] - at[1])]
        instances.append(
            {
                "id": name,
                "template": name,
                "kind": "basic",
                "tag": None,
                "transform": {"position": place, "rotation": [0, 0, 0, 1], "scale": [1.0] * 3, "matrix": None},
            }
        )
    if not meshes:
        return None, {}
    return {
        "templates": templates,
        "instances": instances,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "sources": {"producer": "acr-map-generator bridges"},
        "render": {
            "file": "render/objects.glb",
            "materials": None,
            "prototypes": len(meshes),
            "triangles": int(sum(len(x[2]) for x in meshes.values())),
        },
    }, meshes
