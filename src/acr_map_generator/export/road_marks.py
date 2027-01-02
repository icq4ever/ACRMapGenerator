"""The painted lines as decals (Stage IR render/road_marks.glb): thin meshes laid on the road, in one paint texture.

The game draws its own road markings so: flat meshes LIFT above the asphalt, in a decal material. Here each line
becomes a strip of road paint whose heights are the collision mesh's, all in one material, MATERIAL, with one texture of
our own: road_marks.dds, and beside it the same as PICTURE, for the app's 3D view alone (stage.json does not name it and a
stage pack goes without).

The texture has a column, COLUMN m wide, for each paint there is: a colour (COLOURS) at a level of wear (WEARS: from 1
clear to 5 nearly gone). It repeats every REPEAT m along the line: the UVs are metres, so a line of any width up to COLUMN
has the same grain.

Where the lines go comes from the rules of export/road_lines.py.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import numpy as np
from scipy.spatial import cKDTree

from ..core.curve import arc_length
from ..core.surfaces import SURFACES
from .gltf import write_glb
from .terrain_mesh import nearest_vertex

MATERIAL = "road_paint"
SCHEMA = "road_marks/1"
PICTURE = "render/road_marks.png"
LIFT = 0.008  # m above the road, as the game's own markings
COLUMN = 0.95  # m of paint across
MARGIN = 0.025  # m clear on both sides of a column: no paint shows in its neighbour from afar
REPEAT = 4.0  # m along the line
PX = 1024  # of the texture with up to SLOTS columns; with more it is twice that, as sharp
SLOTS = 5
FINE = 0.5  # m between two looks at where a line may go
APART = 0.2  # m nearer to the road's line than it should be: another pass of the road, or the inside of a hairpin
EDGE = 0.05  # m from the road's edge to a line at least: the mesh's edge runs straight from row to row
STEP = 1.0  # m between two rows of a strip: the road under it is flat to a few millimetres
COLOURS = {"white": (200, 200, 200), "yellow": (205, 158, 42)}  # sRGB; white as the game's marks
# each level's paint left (share of the area) and how opaque that is
LEFT = {1: (0.96, 0.97), 2: (0.86, 0.91), 3: (0.74, 0.85), 4: (0.58, 0.74), 5: (0.42, 0.62)}
WEARS = tuple(LEFT)


class Line(NamedTuple):
    """A painted line: `points` (n, 2) E, N along its middle, `width` in m."""

    kind: str
    points: np.ndarray
    width: float
    wear: int = 1
    colour: str = "white"


@dataclass
class Marks:
    lines: list[Line] = field(default_factory=list)

    def paints(self) -> list[tuple[str, int]]:
        """The (colour, wear) there are, a column of the texture each."""
        return sorted({(x.colour, x.wear) for x in self.lines})

    def summary(self) -> str:
        if not self.lines:
            return "none"
        metres = Counter()
        for x in self.lines:
            name = x.kind if x.colour == "white" else f"{x.colour} {x.kind}"
            metres[name] += float(np.hypot(*np.diff(x.points, axis=0).T).sum())
        return ", ".join(f"{k} {m:.0f} m" for k, m in metres.items())


def paved(prims: dict, surfaces: dict) -> dict:
    """The primitives {surface code: triangles} that hold paint: asphalt, concrete, cobblestones; never loose ground,
    grass or snow. surfaces: the stage's code of each mesh material."""
    codes = {surfaces[s.mesh_material] for s in SURFACES.values() if s.category == "Tarmac"}
    return {code: v for code, v in prims.items() if code in codes and code != surfaces["terrain"]}


def planned(lines, cl: np.ndarray, hw) -> Marks:
    """The rules' lines (road_lines.plan_lines', per vertex of the centreline cl) as marks. Where the road passes by or
    over itself each spot has the lines of the pass it is nearest to, as the mesh's road does; a road driven twice, those of
    the first time."""
    if lines is None:
        return Marks()
    p = np.asarray(cl, float)[:, :2]
    s = arc_length(p)
    d = np.gradient(p, axis=0)
    left, right = hw if isinstance(hw, tuple) else (hw, hw)
    t = np.union1d(s, np.arange(0, s[-1], FINE))
    at = nearest_vertex(s, t)
    fine = lambda v: np.interp(t, s, np.broadcast_to(np.asarray(v, float), (len(s),)))  # noqa: E731
    c, d, left, right = (
        np.column_stack([fine(p[:, 0]), fine(p[:, 1])]),
        np.column_stack([fine(d[:, 0]), fine(d[:, 1])]),
        fine(left),
        fine(right),
    )
    n = np.column_stack([-d[:, 1], d[:, 0]]) / np.maximum(np.hypot(*d.T), 1e-9)[:, None]  # to the left
    tree = cKDTree(c)
    half = max(lines.inset, EDGE) + lines.width / 2
    half_road = np.minimum(left, right)
    again = _driven_before(tree, t, d, half_road)
    out = []

    def add(kind: str, on: np.ndarray, off: np.ndarray, colour: str, dash: float = 0.0, gap: float = 0.0) -> None:
        line = c + n * off[:, None]
        own = tree.query(line)[0] > np.abs(off) - APART
        own &= again > (half_road if kind == "centre" else APART)
        for a, b in _runs(on[at] & own):
            b += b < len(t) and own[b]  # up to where the next one begins
            if b - a < 2:
                continue
            if not dash:
                out.append(Line(kind, line[a:b], lines.width, colour=colour))
                continue
            first = np.floor(t[a] / (dash + gap)) * (dash + gap)
            for start in np.arange(first, t[b - 1], dash + gap):
                u, v = max(start, t[a]), min(start + dash, t[b - 1])
                if v - u > min(0.3, dash / 2):
                    q = np.r_[u, t[(t > u) & (t < v)], v]
                    dashed = np.column_stack([np.interp(q, t, line[:, k]) for k in (0, 1)])
                    out.append(Line(kind, dashed, lines.width, colour=colour))

    add("edge", np.asarray(lines.left, bool), left - half, "white")
    add("edge", np.asarray(lines.right, bool), half - right, "white")
    middle = (left - right) / 2
    add("centre", np.asarray(lines.centre) == 1, middle, lines.centre_colour, lines.dash, lines.gap)
    add("centre", np.asarray(lines.centre) == 2, middle, lines.centre_colour)
    return Marks(out)


def _driven_before(tree: cKDTree, t: np.ndarray, d: np.ndarray, half: np.ndarray) -> np.ndarray:
    """How near each point of the road's line is to one the route passed before, going the same way or back along it;
    inf where there is none within the road's half width."""
    out = np.full(len(t), np.inf)
    i, j = tree.query_pairs(float(half.max()), output_type="ndarray").T
    later = t[j] - t[i] > 4 * half[j]
    i, j = i[later], j[later]
    u = d / np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    v = tree.data[i] - tree.data[j]
    beside = (np.abs((u[i] * u[j]).sum(axis=1)) > 0.9) & (np.abs((v * u[j]).sum(axis=1)) < FINE)
    np.minimum.at(out, j[beside], np.abs(v[:, 0] * u[j, 1] - v[:, 1] * u[j, 0])[beside])
    return out


def _runs(on: np.ndarray) -> list[tuple[int, int]]:
    d = np.flatnonzero(np.diff(np.r_[0, np.asarray(on, np.int8), 0]))
    return list(zip(d[::2], d[1::2], strict=True))


def _strip(points: np.ndarray, width: float) -> tuple[np.ndarray, np.ndarray]:
    """A line's rows every STEP m at most: metres along, and its left and right side (n, 2, 2)."""
    keep = np.r_[True, np.hypot(*np.diff(points, axis=0).T) > 1e-6]
    p = points[keep]
    s = arc_length(p)
    t = np.linspace(0, s[-1], max(2, int(np.ceil(s[-1] / STEP - 1e-6)) + 1))
    c = np.column_stack([np.interp(t, s, p[:, k]) for k in (0, 1)])
    d = np.gradient(c, axis=0)
    n = np.column_stack([-d[:, 1], d[:, 0]]) / np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    return t, np.stack([c + n * width / 2, c - n * width / 2], axis=1)


def _slots(paints: list) -> int:
    """How many columns wide the texture is."""
    return SLOTS if len(paints) <= SLOTS else 2 * SLOTS


def _u(line: Line, paints: list, across: np.ndarray) -> np.ndarray:
    """U of `across` m from the middle of the line's column."""
    return (paints.index((line.colour, line.wear)) + 0.5 + across / (COLUMN + 2 * MARGIN)) / _slots(paints)


def flat_mesh(marks: Marks) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(points (n, 2) E, N, UVs (n, 2), triangles (m, 3)) of the marks on the map, facing up."""
    pts, uvs, tris, count = [], [], [], 0
    paints = marks.paints()
    rng = np.random.default_rng(7)  # where in the texture each mark is: no two dashes alike

    def put(p, uv, t):
        nonlocal count
        pts.append(p)
        uvs.append(uv)
        tris.append(np.asarray(t).reshape(-1, 3) + count)
        count += len(p)

    for x in marks.lines:
        points = x.points
        if np.hypot(*(points.max(0) - points.min(0))) < 0.05:
            continue
        width = min(x.width, COLUMN)
        t, sides = _strip(points, width)
        room = (COLUMN - width) / 2
        aside, start = rng.uniform(-room, room), rng.uniform(0, REPEAT)
        # rows by fours of REPEAT: the UVs stay small, which the graphics card holds as 16-bit numbers
        per = int(REPEAT / STEP)
        for a in range(0, len(t) - 1, per):
            b = min(a + per + 1, len(t))
            v = (start + t[a:b] - t[a]) / REPEAT if a == 0 else (start + t[a:b]) / REPEAT % 1.0
            if a:
                v = v[0] + (t[a:b] - t[a]) / REPEAT
            k = np.arange(b - a - 1) * 2
            u = _u(x, paints, aside + np.array([-width / 2, width / 2]))
            put(
                sides[a:b].reshape(-1, 2),
                np.column_stack([np.tile(u, b - a), np.repeat(v, 2)]),
                np.column_stack([k, k + 1, k + 3, k, k + 3, k + 2]),
            )
    if not pts:
        return np.zeros((0, 2)), np.zeros((0, 2)), np.zeros((0, 3), int)
    p, uv, t = np.vstack(pts), np.vstack(uvs), np.vstack(tris)
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    turn = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    t[turn < 0] = t[turn < 0][:, ::-1]
    return p, uv, t[np.abs(turn) > 1e-8]


def drape(marks: Marks, ground, near) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(positions, normals, UVs, triangles) of the marks on `ground` (mesh_ground.MeshGround of the road alone), Stage IR
    frame; what is off the road is left out. near(points E, N) -> the road's height about there."""
    p, uv, t = flat_mesh(marks)
    y = ground.height(p, near(p)) if len(p) else np.zeros(0)
    t = t[np.isfinite(y)[t].all(axis=1)]
    used = np.unique(t)
    p, uv, y = p[used], uv[used], y[used]
    t = np.searchsorted(used, t)
    pos = np.column_stack([p[:, 0] - ground.origin[0], y + LIFT, ground.origin[1] - p[:, 1]])
    nrm = np.zeros_like(pos)
    face = np.cross(pos[t[:, 1]] - pos[t[:, 0]], pos[t[:, 2]] - pos[t[:, 0]])
    for k in range(3):
        np.add.at(nrm, t[:, k], face)
    return pos, nrm / np.maximum(np.linalg.norm(nrm, axis=1), 1e-12)[:, None], uv, t


def paint_picture(paints: list[tuple[str, int]], px: int = PX) -> np.ndarray:
    """The texture (4 channels, uint8) of these (colour, wear): px wide and high with up to SLOTS of them. Alpha: what the
    traffic left of the paint."""
    from scipy.ndimage import gaussian_filter

    rng = np.random.default_rng(3)
    slots = _slots(paints)
    px = px * slots // SLOTS
    per_u, per_v = px / (slots * (COLUMN + 2 * MARGIN)), px / REPEAT

    def noise(along: float, across: float) -> np.ndarray:
        """Even in 0..1, `along` x `across` m grains, the picture's edges meeting."""
        n = gaussian_filter(rng.standard_normal((px, px)), (along * per_v, across * per_u), mode="wrap")
        return n.argsort(axis=None).argsort().reshape(px, px) / (px * px - 1)

    chips = 0.45 * noise(0.012, 0.010) + 0.35 * noise(0.05, 0.03) + 0.2 * noise(0.45, 0.06)
    chips = chips.argsort(axis=None).argsort().reshape(px, px) / (px * px - 1)
    thin, tone = noise(0.2, 0.05), noise(0.03, 0.02)
    x = (np.arange(px) + 0.5) / per_u / (COLUMN + 2 * MARGIN)  # in columns
    rgb = np.array([COLOURS[c] for c, _ in paints])[np.minimum(x.astype(int), len(paints) - 1)]
    out = np.zeros((px, px, 4), np.uint8)
    out[..., :3] = np.rint(rgb + 14 * (tone[..., None] - 0.5))
    soft = 0.04
    for i, (_, w) in enumerate(paints):
        left, opaque = LEFT[w]
        mine = np.abs(x - i - 0.5) * (COLUMN + 2 * MARGIN) <= COLUMN / 2
        a = np.clip((left - chips[:, mine]) / soft + 0.5, 0, 1) * opaque * (1 - 0.25 * (1 - opaque) * thin[:, mine])
        out[:, mine, 3] = np.rint(a * 255)
    return out


def write(folder: Path, marks: Marks, ground, near) -> dict | None:
    """render/road_marks.glb and its texture in the Stage IR's folder; its entry in stage.json, None without a mark."""
    from PIL import Image

    from .dds import write_bc3_dds

    pos, nrm, uv, tri = drape(marks, ground, near)
    if not len(tri):
        return None
    to = folder / "render"
    to.mkdir(exist_ok=True)
    write_glb(to / "road_marks.glb", pos, nrm, uv, {MATERIAL: tri}, mesh_name="road_marks")
    paint = paint_picture(marks.paints())
    write_bc3_dds(to / "road_marks.dds", paint)
    Image.fromarray(paint, "RGBA").save(folder / PICTURE, optimize=True)
    return {
        "schema": SCHEMA,
        "file": "render/road_marks.glb",
        "texture": "render/road_marks.dds",
        "triangles": int(len(tri)),
        "colours": sorted({x.colour for x in marks.lines}),
    }
