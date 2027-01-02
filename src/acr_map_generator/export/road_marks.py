"""The painted lines as decals (Stage IR render/road_marks.glb): thin meshes laid on the road, in one paint texture.

The game draws its own road markings so: flat meshes LIFT above the asphalt, in a decal material. Here each mark (a line
along a path, or triangles for an arrow) becomes strips of road paint whose heights are the collision mesh's, all in one
material, MATERIAL, with one texture of our own: road_marks.dds, and beside it the same as PICTURE, for the app's 3D view
alone (stage.json does not name it and a stage pack goes without).

The texture has one column per level of wear (WEARS: from 1 clear to 5 nearly gone), COLUMN m wide, and repeats every
REPEAT m along the line: the UVs are metres, so a line of any width up to COLUMN has the same grain.

Where the marks come from: `marks_file`, the lines read in the aerial photos (process/road_paint.py), where the stage has
photos that can be read; else, and where a photo is missing, the rules of export/road_lines.py.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from ..core.curve import arc_length
from ..core.surfaces import SURFACES
from .gltf import write_glb

MATERIAL = "road_paint"
SCHEMA = "road_marks/1"
PICTURE = "render/road_marks.png"
LIFT = 0.008  # m above the road, as the game's own markings
WEARS = (1, 2, 3, 4, 5)
COLUMN = 0.95  # m of paint across, for each level of wear
MARGIN = 0.025  # m clear on both sides of a column: no level shows in its neighbour from afar
REPEAT = 4.0  # m along the line
PX = 1024
ISLAND = (2.0, 5.0)  # m along and to each side of the rules' centre line, where an island it goes through has paint
RULED = 10.0  # m from the rules' centre line, over the gaps of its dashes: there it takes the place of the one read
ASIDE = 5.0  # m a line read can be from the middle of the road built
UNSEEN = 8.0  # m from the middle of a road no photo shows: its lines are the rules'
STEP = 1.0  # m between two rows of a strip: the road under it is flat to a few millimetres
GREY = 200  # sRGB, as the game's marks
# each level's paint left (share of the area) and how opaque that is
LEFT = {1: (0.96, 0.97), 2: (0.86, 0.91), 3: (0.74, 0.85), 4: (0.58, 0.74), 5: (0.42, 0.62)}


@dataclass
class Marks:
    """lines [(kind, points (n, 2) E, N, width m, wear)], shapes [(kind, triangles (n, 3, 2) E, N, (along E, N), wear)]."""

    lines: list[tuple] = field(default_factory=list)
    shapes: list[tuple] = field(default_factory=list)
    unseen: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))  # the stage's road where no photo shows it
    hidden: list[tuple] = field(default_factory=list)  # [(points, wear)]: a centre line under trees, of a kind not seen

    def summary(self) -> str:
        if not self.lines and not self.shapes:
            return "none"
        metres, wears, shapes = Counter(), Counter(), Counter(s[0] for s in self.shapes)
        for kind, p, _, wear in self.lines:
            m = float(np.hypot(*np.diff(p, axis=0).T).sum())
            metres[kind] += m
            wears[wear] += m
        told = [f"{k} {m:.0f} m" for k, m in metres.items()] + [f"{n} {k}s" for k, n in shapes.items()]
        return ", ".join(told) + "; wear " + " / ".join(f"{wears[w]:.0f}" for w in WEARS) + " m"


def marks_file(stage) -> Path:
    return stage.area.data_dir / "road_marks" / "marks.json"


def read_marks(file: Path, crs: str) -> Marks | None:
    """The marks read in the photos; None without a file, or when there was no photo to read."""
    if not file.exists():
        return None
    j = json.loads(file.read_text(encoding="utf-8"))
    if not j.get("read", True):
        return None
    if j.get("schema") != SCHEMA or j.get("crs") != crs:
        raise ValueError(f"{file}: not {SCHEMA} in {crs}")
    wear = lambda x: x["wear"] if x.get("wear") in WEARS else 1  # noqa: E731
    lines = [(x["kind"], np.array(x["points"], float), float(x["width"]), wear(x)) for x in j["lines"]]
    shapes = [(x["kind"], np.array(x["triangles"], float), tuple(x["along"]), wear(x)) for x in j["shapes"]]
    unseen = np.array(j.get("unseen", []), float).reshape(-1, 2)
    hidden = [(np.array(x["points"], float), wear(x)) for x in j.get("hidden", [])]
    return Marks([x for x in lines if len(x[1]) > 1], shapes, unseen, [x for x in hidden if len(x[0]) > 1])


def chosen(read: Marks, rules: Marks, cfg) -> Marks:
    """The marks read, as [road_lines] wants them: its `edges` and `centre` leave lines out, a `centre` other than auto is
    the rules' line on the stage's road, where they have one. Where no photo shows the road, the rules' lines; under
    trees, their centre line on the path of the one read."""
    gone = set() if cfg.edges else {"edge"}
    if cfg.centre == "none":
        gone |= {"centre", "side centre", "arrow"}
    lines = [x for x in read.lines if x[0] not in gone]
    shapes = [x for x in read.shapes if x[0] not in gone]
    ruled = [x for x in rules.lines if x[0] == "centre"]
    if cfg.centre not in ("auto", "none") and ruled:
        near = cKDTree(np.concatenate([x[1] for x in ruled]))
        reach = max(RULED, cfg.gap_m / 2 + 5)
        off = lambda p: near.query(p)[0] > reach  # noqa: E731
        lines = [q for x in lines for q in (_cut(x, off(x[1])) if x[0] == "centre" else [x])]
        lines += _off_islands(ruled, read)
        shapes = [x for x in shapes if x[0] != "arrow" or off(x[1].reshape(-1, 2)).all()]
    elif cfg.centre == "auto":
        lines += [
            q for path, wear in read.hidden for x in rules.lines if x[0] == "centre" for q in _onto(x, path, wear)
        ]
    if len(read.unseen):
        tree = cKDTree(read.unseen)
        dark = lambda p: tree.query(p)[0] < UNSEEN  # noqa: E731
        whole = {"centre"} if cfg.centre != "auto" else set()
        lines = [q for x in lines for q in (_cut(x, ~dark(x[1])) if x[0] in {"centre", "edge"} - whole else [x])] + [
            q for x in rules.lines if x[0] not in whole for q in _cut(x, dark(x[1]))
        ]
    return Marks(lines, shapes)


def _off_islands(ruled: list[tuple], read: Marks) -> list[tuple]:
    """The rules' centre line without what would go through the islands read."""
    paint = [x[1].reshape(-1, 2) for x in read.lines + read.shapes if x[0] == "island"]
    if not paint:
        return ruled
    fine = np.concatenate([_every(p, 0.25) for p in paint])
    tree = cKDTree(fine)

    def clear(p: np.ndarray) -> np.ndarray:
        """The points of a line with no island's paint on both of its sides."""
        d = np.gradient(p, axis=0)
        d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
        out = np.ones(len(p), bool)
        for i, near in enumerate(tree.query_ball_point(p, np.hypot(*ISLAND))):
            v = fine[near] - p[i]
            off = (v @ [-d[i, 1], d[i, 0]])[np.abs(v @ d[i]) < ISLAND[0]]
            off = off[np.abs(off) < ISLAND[1]]
            out[i] = not len(off) or off.max() < -0.3 or off.min() > 0.3
        return out

    return [q for x in ruled for q in _cut(x, clear(x[1]))]


def _every(p: np.ndarray, step: float) -> np.ndarray:
    """The points along a path, at most `step` m apart."""
    s = arc_length(p)
    at = np.linspace(0, s[-1], int(s[-1] / step) + 2)
    return np.column_stack([np.interp(at, s, p[:, k]) for k in (0, 1)])


def _onto(line: tuple, path: np.ndarray, wear: int) -> list[tuple]:
    """The parts of a line that go along a path, moved onto it."""
    kind, p, width, _ = line
    s = arc_length(path)
    at = np.arange(0, s[-1], 0.1)
    fine = np.column_stack([np.interp(at, s, path[:, k]) for k in (0, 1)])
    d, i = cKDTree(fine).query(p)
    return _cut((kind, fine[i], width, wear), (d < ASIDE) & (i > 0) & (i < len(fine) - 1))


def _cut(line: tuple, on: np.ndarray) -> list[tuple]:
    """The parts of a line whose points are `on`."""
    kind, p, width, wear = line
    return [(kind, p[a:b], width, wear) for a, b in _runs(on) if b - a > 1]


def paved(prims: dict, surfaces: dict) -> dict:
    """The primitives {surface code: triangles} that hold paint: asphalt, concrete, cobblestones; never loose ground,
    grass or snow. surfaces: the stage's code of each mesh material."""
    codes = {surfaces[s.mesh_material] for s in SURFACES.values() if s.category == "Tarmac"}
    return {code: v for code, v in prims.items() if code in codes and code != surfaces["terrain"]}


def planned(lines, cl: np.ndarray, hw) -> Marks:
    """The rules' lines (road_lines.plan_lines', per vertex of the centreline cl) as marks."""
    if lines is None:
        return Marks()
    p = np.asarray(cl, float)[:, :2]
    s = arc_length(p)
    d = np.gradient(p, axis=0)
    n = np.column_stack([-d[:, 1], d[:, 0]]) / np.maximum(np.hypot(*d.T), 1e-9)[:, None]  # to the left
    left, right = hw if isinstance(hw, tuple) else (hw, hw)
    left, right = (np.broadcast_to(np.asarray(h, float), (len(p),)) for h in (left, right))
    half = lines.inset + lines.width / 2
    out = []

    def add(kind: str, on: np.ndarray, off: np.ndarray, dash: float = 0.0, gap: float = 0.0) -> None:
        for a, b in _runs(on):
            if b - a < 2:
                continue
            if not dash:
                out.append((kind, (p + n * off[:, None])[a:b], lines.width, 1))
                continue
            first = np.floor(s[a] / (dash + gap)) * (dash + gap)
            for at in np.arange(first, s[b - 1], dash + gap):
                u, v = max(at, s[a]), min(at + dash, s[b - 1])
                if v - u > 0.3:
                    inner = s[(s > u) & (s < v)]
                    q = np.r_[u, inner, v]
                    line = p + n * off[:, None]
                    out.append((kind, np.column_stack([np.interp(q, s, line[:, k]) for k in (0, 1)]), lines.width, 1))

    add("edge", np.asarray(lines.left, bool), left - half)
    add("edge", np.asarray(lines.right, bool), half - right)
    middle = (left - right) / 2
    add("centre", np.asarray(lines.centre) == 1, middle, lines.dash, lines.gap)
    add("centre", np.asarray(lines.centre) == 2, middle)
    return Marks(out)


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


def _u(wear: int, across: np.ndarray) -> np.ndarray:
    """U of `across` m from the middle of a level's column."""
    pitch = COLUMN + 2 * MARGIN
    return ((wear - 0.5) * pitch + across) / (len(WEARS) * pitch)


def flat_mesh(marks: Marks) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(points (n, 2) E, N, UVs (n, 2), triangles (m, 3)) of the marks on the map, facing up."""
    pts, uvs, tris, count = [], [], [], 0
    rng = np.random.default_rng(7)  # where in the texture each mark is: no two dashes alike

    def put(p, uv, t):
        nonlocal count
        pts.append(p)
        uvs.append(uv)
        tris.append(np.asarray(t).reshape(-1, 3) + count)
        count += len(p)

    for _, points, width, wear in marks.lines:
        if np.hypot(*(points.max(0) - points.min(0))) < 0.05:
            continue
        width = min(width, COLUMN)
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
            u = _u(wear, aside + np.array([-width / 2, width / 2]))
            put(
                sides[a:b].reshape(-1, 2),
                np.column_stack([np.tile(u, b - a), np.repeat(v, 2)]),
                np.column_stack([k, k + 1, k + 3, k, k + 3, k + 2]),
            )
    for _, tri, along, wear in marks.shapes:
        p = tri.reshape(-1, 2)
        d = np.array(along, float) / np.hypot(*along)
        q = p - p.mean(0)
        across, on = q @ np.array([d[1], -d[0]]), q @ d
        across = np.clip(across - (across.max() + across.min()) / 2, -COLUMN / 2, COLUMN / 2)
        put(p, np.column_stack([_u(wear, across), on / REPEAT + 0.5]), np.arange(len(p)))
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


def paint_picture(px: int = PX) -> np.ndarray:
    """The paint (px, px, 4 uint8): a grey white whose alpha is what the traffic left of it, a column per level of wear."""
    from scipy.ndimage import gaussian_filter

    rng = np.random.default_rng(3)
    per_u, per_v = px / (len(WEARS) * (COLUMN + 2 * MARGIN)), px / REPEAT

    def noise(along: float, across: float) -> np.ndarray:
        """Even in 0..1, `along` x `across` m grains, the picture's edges meeting."""
        n = gaussian_filter(rng.standard_normal((px, px)), (along * per_v, across * per_u), mode="wrap")
        return n.argsort(axis=None).argsort().reshape(px, px) / (px * px - 1)

    chips = 0.45 * noise(0.012, 0.010) + 0.35 * noise(0.05, 0.03) + 0.2 * noise(0.45, 0.06)
    chips = chips.argsort(axis=None).argsort().reshape(px, px) / (px * px - 1)
    thin, tone = noise(0.2, 0.05), noise(0.03, 0.02)
    out = np.empty((px, px, 4), np.uint8)
    out[..., :3] = np.rint(GREY + 14 * (tone - 0.5))[..., None]
    alpha = np.zeros((px, px))
    x = (np.arange(px) + 0.5) / per_u
    for w in WEARS:
        left, opaque = LEFT[w]
        soft = 0.04
        a = np.clip((left - chips) / soft + 0.5, 0, 1) * opaque * (1 - 0.25 * (1 - opaque) * thin)
        mine = np.abs(x - (w - 0.5) * (COLUMN + 2 * MARGIN)) <= COLUMN / 2
        alpha[:, mine] = a[:, mine]
    out[..., 3] = np.rint(alpha * 255)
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
    paint = paint_picture()
    write_bc3_dds(to / "road_marks.dds", paint)
    Image.fromarray(paint, "RGBA").save(folder / PICTURE, optimize=True)
    return {
        "schema": SCHEMA,
        "file": "render/road_marks.glb",
        "texture": "render/road_marks.dds",
        "triangles": int(len(tri)),
        "wear": {str(w): sum(1 for x in (*marks.lines, *marks.shapes) if x[3] == w) for w in WEARS},
    }
