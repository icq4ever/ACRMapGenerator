"""The houses built from outlines (process/houses.py) as meshes: walls with a front, windows and party walls, and the
roof their plan gives. One mesh a building, drawn with the textures of export/house_textures.py.

- Walls: cut into bays and storeys, each a cell of the atlas. One front a building (its door, at most a gate), windows
  of one kind, balconies in a column; nothing below the roof of what stands against the wall.
- Roof: two slopes, their ridge along the open walls; where the plan is far from a rectangle or has a courtyard, a roof
  that rises from the open walls (RIDGE_MAX at most), with only the triangles it needs (ROOF_TOL). Flat where the aerial
  photo shows no clay tiles (TILED).
- Near the road (RELIEF_M) eaves, chimneys, balconies and awnings stand out of the wall, never over the road's
  clearance; the far ones have them painted.

A building that reaches into the clearance has its outline cut back along the road (clear).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..process.houses import _neighbours, _outward, area, inside, pieces
from . import house_textures as tex
from .facades import BAY_M, FLOOR_M
from .ir_objects import collider, template, yaw_quat

TEMPLATE = "acrmg_outline_house"  # the IR templates: one a building
PITCH = float(np.tan(np.radians(16.5)))
RIDGE_MAX = 2.6  # m
ROOF_TOL = 0.3  # m a roof that rises from the open walls may be off
ROOF_POINTS = 26  # inside its outline, at most
RECT_LIKE = 0.75  # a plan filling its rectangle less than this has such a roof
PARAPET = 0.35  # m, round a flat roof
FOOT = 0.6  # m the walls go on below the lowest ground
RELIEF_M = 50.0  # m from the road's edge
EAVES_OUT = 0.42
BALCONY_OUT = 0.6
BALCONY_M = 25.0  # m from the road's edge: past it a railing's bar is under a pixel wide, and a balcony is painted
BAR_M = 0.18  # m between them
# a building over this goes without its balconies, then without relief: the builder draws at most 4000 an instance
MOST_TRIANGLES = 3600
WALL_BAY_M = 3.2  # a wall's bays, about: a window or a door each
FOOT_EVERY_M = 2.0  # along a wall: where the ground under it is looked at
COVER_M = (0.03, 0.25)  # m out from a wall where a building that hides it must stand: against it, and not a sliver
FLAT_UP_M = 0.12  # a flat roof over the last storey's top, inside its parapet
LIFT_M = 0.08  # a tiled roof over its walls' tops, the gap behind the eaves
CUTS = 12  # at most, to clear a plan from the road
KEEP_SHARE = 0.25  # of a part's ground: less left of it by the road, and it is left out
# clay tiles on the aerial photo: red over green at least this (a house; a shed, whose sheets rust)
TILED = 1.09
TILED_SHED = 1.17
TOWN_FLOORS = 4  # a building this high, and not old, is a block of flats
TOWN_YEAR = 1950


def _hash(key: str, *v: int) -> int:
    """FNV-1a of a building's id and some numbers, mixed: the same choice every build."""
    h = 2166136261
    for c in key.encode():
        h = ((h ^ c) * 16777619) & 0xFFFFFFFF
    for x in v:
        h = ((h ^ (x & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h ^= h >> 16
    h = (h * 0x7FEB352D) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 0x846CA68B) & 0xFFFFFFFF
    return h ^ (h >> 16)


# --- the plan, clear of the road ---


def _cut(ring: np.ndarray, marks: list[tuple], q: np.ndarray, n: np.ndarray):
    """The part of a ring on the near side of the line through q (n points to what goes), with what each wall is
    (`marks`: party, street, front); the wall made by the cut is open, on the street."""
    d = (ring - q) @ n
    out, kept = [], []
    for i in range(len(ring)):
        j = (i + 1) % len(ring)
        if d[i] <= 0:
            out.append(ring[i])
            kept.append(marks[i])
        if (d[i] <= 0) != (d[j] <= 0):
            out.append(ring[i] + (ring[j] - ring[i]) * d[i] / (d[i] - d[j]))
            kept.append((0, True, False) if d[i] <= 0 else marks[i])
    return np.array(out).reshape(-1, 2), kept


def clear(part: dict, edge, need: float) -> dict | None:
    """A part of a building (process/houses.plans) cut back until its walls are `need` m from the road's edge, or as it
    is; None when little of it is left."""
    ring = np.asarray(part["ring"], float)
    marks = list(zip(part["party"], part["street"], part["front"]))
    whole, cut = abs(area(ring)), False
    for _ in range(CUTS):
        a, b = ring, np.roll(ring, -1, axis=0)
        n = np.maximum(np.ceil(np.hypot(*(b - a).T) / 0.5).astype(int), 1)
        t = np.concatenate([np.arange(k) / k for k in n])[:, None]
        pts = np.repeat(a, n, axis=0) + t * np.repeat(b - a, n, axis=0)
        d = edge(pts)
        i = int(np.argmin(d))
        if d[i] >= need:
            break
        h = 0.05  # towards the road: down the distance's slope
        g = np.array([edge(pts[i] + [h, 0])[0] - edge(pts[i] - [h, 0])[0],
                      edge(pts[i] + [0, h])[0] - edge(pts[i] - [0, h])[0]])  # fmt: skip
        if np.hypot(*g) < 1e-9:
            return None
        g = -g / np.hypot(*g)
        ring, marks = _cut(ring, marks, pts[i] - g * (need - float(d[i]) + 0.05), g)
        cut = True
        if len(ring) < 3 or abs(area(ring)) < max(KEEP_SHARE * whole, 6.0):
            return None
    else:
        return None
    if not cut:
        return part
    long = np.hypot(*(np.roll(ring, -1, axis=0) - ring).T)
    keep = long > 0.05  # a corner cut twice
    ring, marks = ring[keep], [m for m, k in zip(marks, keep) if k]
    if len(ring) < 3:
        return None
    holes = [h for h in part["holes"] if inside(np.asarray(h), [ring]).all()]
    if not any(m[2] for m in marks) and any(part["front"]):  # the front was cut off: the wall there now
        k = max((i for i, m in enumerate(marks) if m[0] == 0), key=lambda i: long[keep][i], default=None)
        marks = [(m[0], m[1], i == k) for i, m in enumerate(marks)]
    party, street, front = (list(v) for v in zip(*marks))
    return {**part, "ring": ring.tolist(), "holes": holes, "party": party, "street": street, "front": front}


# --- triangles ---


def triangulate(rings: list, inner=()) -> tuple[np.ndarray, np.ndarray]:
    """(points (n, 2), triangles (m, 3)) of an outline with holes: Delaunay, with points added along a wall until every
    wall is an edge of it. inner: points inside to take in."""
    from scipy.spatial import Delaunay

    rims = [[tuple(map(float, p)) for p in r] for r in rings]
    for last in (*[False] * 8, True):
        pts = np.array([p for r in rims for p in r] + [tuple(p) for p in inner], float)
        noise = np.random.default_rng(0).normal(0, 1e-5, pts.shape)  # no four points on one circle
        tri = Delaunay(pts - pts.mean(0) + noise).simplices
        if last:
            break
        edges = {tuple(sorted(e)) for t in tri.tolist() for e in ((t[0], t[1]), (t[1], t[2]), (t[0], t[2]))}
        first, missing = 0, False
        for r in rims:
            n, new = len(r), []
            for i in range(n):
                a, b = r[i], r[(i + 1) % n]
                new.append(a)
                pair = tuple(sorted((first + i, first + (i + 1) % n)))
                if pair not in edges and np.hypot(b[0] - a[0], b[1] - a[1]) > 0.2:
                    new.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
                    missing = True
            first += n
            r[:] = new
        if not missing:
            break
    tri = tri[inside(pts[tri].mean(axis=1), rings)]
    u, v = pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]]
    return pts, tri[np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) > 0.01]


def _to_walls(p: np.ndarray, walls: list) -> np.ndarray:
    """The distance from each wall (a pair of corners) to each point: (walls, points)."""
    d = []
    for a, b in walls:
        v = b - a
        s = np.clip(((p - a) @ v) / max(float(v @ v), 1e-9), 0, 1)
        d.append(np.hypot(*(p - a - s[:, None] * v).T))
    return np.array(d)


def _rising(ring: np.ndarray, holes: list[np.ndarray], open_walls: list):
    """A roof that rises from the open walls: (points, triangles, heights, outline with what was added along it), a
    point added only where the surface would be over ROOF_TOL off; None when no wall is open."""
    from scipy.interpolate import LinearNDInterpolator
    from scipy.spatial import Delaunay

    if not open_walls:
        return None

    def height(p):
        return np.minimum(_to_walls(np.asarray(p, float), open_walls).min(axis=0) * PITCH, RIDGE_MAX)

    rings = [ring, *holes]
    lo, hi = ring.min(0), ring.max(0)
    step = max(0.6, float((hi - lo).max()) / 60)
    grid = np.stack(np.meshgrid(np.arange(lo[0] + step / 2, hi[0], step), np.arange(lo[1] + step / 2, hi[1], step)), -1)
    grid = grid.reshape(-1, 2)
    grid = grid[inside(grid, rings)]
    if len(grid) < 4:
        return None
    want = height(grid)
    rims = []
    for r in rings:  # a wall along which the height bends takes its middle in, twice at most
        r = [np.asarray(p, float) for p in r]
        for _ in range(2):
            new = []
            for a, b in zip(r, r[1:] + r[:1]):
                z = height([a, (a + b) / 2, b])
                new += (
                    [a, (a + b) / 2] if np.hypot(*(b - a)) > 0.8 and abs(z[1] - (z[0] + z[2]) / 2) > ROOF_TOL else [a]
                )
            r = new
        rims.append(np.array(r))
    inner: list = []
    while len(inner) < ROOF_POINTS:
        pts = np.vstack([*rims, np.array(inner).reshape(-1, 2)])
        mid = pts.mean(0)
        mesh = Delaunay(pts - mid + np.random.default_rng(0).normal(0, 1e-5, pts.shape))
        off = np.abs(np.nan_to_num(LinearNDInterpolator(mesh, height(pts))(grid - mid)) - want)
        i = int(off.argmax())
        if off[i] < ROOF_TOL:
            break
        inner.append(grid[i])
        far = np.hypot(*(grid - grid[i]).T) > 4  # and one somewhere else, to be done sooner
        j = int(np.where(far, off, 0).argmax())
        if far.any() and off[j] > 1.5 * ROOF_TOL:
            inner.append(grid[j])
    pts, tri = triangulate(rims, inner)
    return pts, tri, height(pts), rims


# --- the mesh ---


class _Mesh:
    """Faces by texture, in plan coordinates (east, north, up) from the building's origin."""

    def __init__(self):
        self.faces: dict[str, list] = {}  # texture -> [(corners, normal, uv a corner)]
        self.triangles = 0

    def face(self, texture: str, corners, uv, out) -> None:
        """A flat convex face, seen from the side `out` points to."""
        # plain numbers: a village has 50,000 of them, of three or four corners
        p = [tuple(map(float, c)) for c in corners]
        kept = []
        for i, (x, y, z) in enumerate(p):
            u, v, w = p[i - 1]
            if abs(x - u) > 1e-3 or abs(y - v) > 1e-3 or abs(z - w) > 1e-3:
                kept.append(i)
        if len(kept) < 3:  # with a corner less, a gable's end: a triangle
            return
        p, uv = [p[i] for i in kept], [uv[i] for i in kept]
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = p[:3]
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        size = (n[0] ** 2 + n[1] ** 2 + n[2] ** 2) ** 0.5
        if size < 1e-9:
            return
        if n[0] * out[0] + n[1] * out[1] + n[2] * out[2] < 0:
            p, uv, size = p[::-1], uv[::-1], -size
        if texture == tex.WALLS:
            texture, uv = tex.in_half(uv)
        self.faces.setdefault(texture, []).append((p, (n[0] / size, n[1] / size, n[2] / size), uv))
        self.triangles += len(p) - 2

    def flat(self, corners, colour: str, out) -> None:
        """A face of one of the plain colours (house_textures.SWATCHES)."""
        u0, v0, u1, v1 = tex.cell_uv(tex.SWATCHES[colour][0], 2 * tex.SHED)
        self.face(tex.WALLS, corners, [((u0 + u1) / 2, (v0 + v1) / 2)] * len(corners), out)

    def arrays(self) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
        """texture -> (positions, normals, triangles, uv) in the glTF frame (x east, y up, z south)."""
        out = {}
        for texture, faces in self.faces.items():
            pos, nrm, tri, uv, k = [], [], [], [], 0
            for p, n, t in faces:
                pos += p
                nrm += [n] * len(p)
                uv += t
                tri += [(k, k + i, k + i + 1) for i in range(1, len(p) - 1)]
                k += len(p)
            turn = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)  # (e, n, up) -> (e, up, -n)
            out[texture] = (np.array(pos) @ turn, np.array(nrm) @ turn, np.array(tri, np.uint32), np.array(uv, float))
        return out


def _opening(b: dict, p: dict, wall: int, bay: int, floor: int, bays: int, blank: bool, stone: bool) -> int:
    """The cell of a bay: one front a house, with a door and at most a gate; shops under a block of flats; windows of
    one kind, balconies in columns."""

    def H(*v):
        return _hash(b["id"], *v) % 100

    if blank:
        return tex.BARE
    front, street, floors = p["front"][wall], p["street"][wall], p["floors"]
    if b["shed"]:
        return tex.SHUTTER if not floor and street and H(wall, bay, 21) < 16 else tex.BARE
    town = floors >= TOWN_FLOORS and (b["year"] or 0) >= TOWN_YEAR and not stone
    if not floor:
        if front:
            door = 1 + H(2) % (bays - 2) if bays > 2 else 0
            if bay == door:
                return tex.ENTRANCE if town else tex.DOOR
            if town:
                return tex.SHOP if H(bay, 3) < 55 else tex.SHUTTER
            if bays > 2 and bay == (0 if door else bays - 1) and H(4) < 45:
                return tex.GATE
            return tex.GRILLE if H(bay, 5) < 70 else tex.SMALL
        if town and street and H(wall, 6) < 65:
            return tex.SHOP if H(bay, 7) < 50 else tex.SHUTTER
        if H(wall, bay, 8) < (18 if street else 45):
            return tex.BARE
        return tex.GRILLE if H(wall, bay, 9) < 60 else tex.SMALL
    if not front and H(wall, bay, 10) < (10 if street else 38):
        return tex.BARE
    if not town and floor == floors - 1 and floors > 2 and H(11) < 50:
        return tex.LITTLE
    kind, balconies = H(12), front or (street and H(13) < 60)
    if town:
        if balconies and (bay + kind) % 2 == 0:
            return tex.LONG_BALCONY if kind < 60 else tex.GLAZED if kind < 75 else tex.BALCONY
        return tex.WINDOW if kind < 50 else tex.PAIR
    if balconies and floor == 1 and (bay == bays >> 1 if kind < 30 else kind < 55 and bay % 2 == kind % 2):
        return tex.BALCONY
    return tex.BLIND if H(bay, floor, 14) < 45 else tex.WINDOW


class _Relief:
    """What stands out of a wall, near the road: only where the road's clearance is kept (`free`)."""

    def __init__(self, mesh: _Mesh, free):
        self.m, self.free = mesh, free

    def box(self, mid, along, n, w, d, y0, y1, colour):
        """A box w wide and d deep on a wall, its middle at `mid`."""
        a, b = mid - along * w / 2, mid + along * w / 2
        c, e = b + n * d, a + n * d
        for p, q, out in ((b, c, along), (c, e, n), (e, a, -along)):
            self.m.flat([[*p, y0], [*q, y0], [*q, y1], [*p, y1]], colour, [*out, 0])
        self.m.flat([[*q, y1] for q in (a, b, c, e)], colour, [0, 0, 1])
        self.m.flat([[*q, y0] for q in (a, b, c, e)], colour, [0, 0, -1])

    def bar(self, p, q, y0, y1, n, both):
        c = [[*p, y0], [*q, y0], [*q, y1], [*p, y1]]
        self.m.flat(c, "iron", [*n, 0])
        if both:
            self.m.flat(c, "iron", [*-n, 0])

    def balcony(self, a, b, n, y0, wide):
        """A slab and an iron railing on a bay's wall from a to b. The bars across the front have no back: only the
        house sees it; those at the sides are seen through the front."""
        along = (b - a) / np.hypot(*(b - a))
        w, mid = wide / BAY_M * float(np.hypot(*(b - a))), (a + b) / 2
        if not self.free([mid + along * s * w / 2 + n * (BALCONY_OUT + 0.05) for s in (-1, 0, 1)]):
            return
        self.box(mid, along, n, w, BALCONY_OUT, y0 - 0.02, y0 + 0.12, "pale")
        d = BALCONY_OUT - 0.03
        at = [mid - along * w / 2, mid - along * w / 2 + n * d, mid + along * w / 2 + n * d, mid + along * w / 2]
        for p, q, out, both in ((at[0], at[1], -along, True), (at[1], at[2], n, False), (at[2], at[3], along, True)):
            self.bar(p, q, y0 + 1.05, y0 + 1.12, out, both)
            long = float(np.hypot(*(q - p)))
            u = (q - p) / long
            for t in np.linspace(0, long, max(2, round(long / BAR_M)) + 1):
                c = p + u * t
                self.bar(c - u * 0.013, c + u * 0.013, y0 + 0.12, y0 + 1.05, out, both)

    def glazed(self, a, b, n, y0, row):
        """A glazed balcony: its box out of the wall, the cell's own picture on its face."""
        along = (b - a) / np.hypot(*(b - a))
        k = float(np.hypot(*(b - a))) / BAY_M
        w, mid, d, h = 2.3 * k, (a + b) / 2, 0.45, 2.7
        if not self.free([mid + along * s * w / 2 + n * (d + 0.05) for s in (-1, 0, 1)]):
            return
        self.box(mid, along, n, w, d, y0, y0 + h, "pale")
        u0, v0, u1, v1 = tex.cell_uv(tex.GLAZED, row)
        x0, x1, top = u0 + (u1 - u0) * 0.55 / BAY_M, u0 + (u1 - u0) * 2.85 / BAY_M, v1 - (v1 - v0) * h / FLOOR_M
        p, q = mid - along * w / 2 + n * (d + 0.01), mid + along * w / 2 + n * (d + 0.01)
        self.m.face(tex.WALLS, [[*p, y0], [*q, y0], [*q, y0 + h], [*p, y0 + h]], [(x0, v1), (x1, v1), (x1, top), (x0, top)],
                    [*n, 0])  # fmt: skip

    def awning(self, a, b, n, y0, y1):
        p, q = a + (b - a) * 0.08, a + (b - a) * 0.92
        if not self.free([p + n, (p + q) / 2 + n, q + n]):
            return
        top, c, e = min(y1 - 0.2, y0 + 3.2), p + n * 0.95, q + n * 0.95
        up = [[*p, top], [*q, top], [*e, top - 0.45], [*c, top - 0.45]]
        self.m.flat(up, "tile", [*n, 1])
        self.m.flat(up, "tile", [*-n, -1])
        self.m.flat([[*c, top - 0.65], [*e, top - 0.65], [*e, top - 0.45], [*c, top - 0.45]], "tile", [*n, 0])

    def eaves(self, a, b, za, zb, n, tiled, lift) -> bool:
        """The roof's edge out over a wall from a (its top za) to b (zb), closed up to the roof lift m over the wall (0: a
        flat roof's cornice); False where the road leaves no room for it."""
        d, t = (EAVES_OUT, 0.13) if tiled else (0.16, 0.2)
        if not self.free([a + n * (d + 0.02), (a + b) / 2 + n * (d + 0.02), b + n * (d + 0.02)]):
            return False
        c, e = a + n * d, b + n * d
        inner, colour = lift or t + 0.02, "tile" if tiled else "pale"
        self.m.flat(
            [[*a, za - 0.02], [*b, zb - 0.02], [*e, zb - 0.02], [*c, za - 0.02]],
            "wood" if tiled else "pale",
            [0, 0, -1],
        )
        self.m.flat([[*c, za - 0.02], [*e, zb - 0.02], [*e, zb + t], [*c, za + t]], colour, [*n, 0])
        self.m.flat([[*c, za + t], [*e, zb + t], [*b, zb + inner], [*a, za + inner]], colour, [0, 0, 1])
        u = (b - a) / max(float(np.hypot(*(b - a))), 1e-6)
        for p, q, z, out in ((a, c, za, -u), (b, e, zb, u)):  # its ends
            self.m.flat([[*p, z - 0.02], [*q, z - 0.02], [*q, z + t], [*p, z + inner]], colour, [*out, 0])
        return True

    def chimney(self, at, angle, z, wall_uv):
        u, v = np.array([np.cos(angle), np.sin(angle)]), np.array([-np.sin(angle), np.cos(angle)])
        for w, d, y0, y1, colour in ((0.75, 0.5, z - 0.5, z + 0.85, None), (0.95, 0.7, z + 0.85, z + 0.97, "tile")):
            q = [at + u * s * w / 2 + v * t * d / 2 for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            for i, out in enumerate((-v, u, v, -u)):
                a, b = q[i], q[(i + 1) % 4]
                c = [[*a, y0], [*b, y0], [*b, y1], [*a, y1]]
                if colour:
                    self.m.flat(c, colour, [*out, 0])
                else:
                    self.m.face(tex.WALLS, c, wall_uv, [*out, 0])
            self.m.flat([[*c, y1] for c in q], "tile", [0, 0, 1])
            if colour:  # it stands out over the shaft: seen from below
                self.m.flat([[*c, y0] for c in q], colour, [0, 0, -1])


def roof_kind(b: dict, p: dict) -> str:
    """ "tiles", "sheet" (a shed's) or "flat", from the part's colour on the aerial photo ("rgb"; without one a house
    has tiles)."""
    rgb = p.get("rgb")
    if rgb and rgb[0] / max(rgb[1], 1.0) <= (TILED_SHED if b["shed"] else TILED) or not rgb and b["shed"]:
        return "sheet" if b["shed"] else "flat"
    return "tiles"


def tile_shade(rgb, usual) -> int:
    """Which of the tile textures a roof of that colour takes. The photo's light differs from one flight to the next:
    `usual` (the middle one of the stage's tiled roofs) stands for the second."""
    c = np.asarray(tex.TILES, float)
    if rgb is None:
        return 1
    v = np.asarray(rgb, float) / np.maximum(np.asarray(usual, float), 1.0) * c[1]
    return int(np.argmin(((c - v) ** 2).sum(axis=1)))


def build(b: dict, origin, wall: int, style: str, usual=(176, 128, 98), relief: bool = True, free=None,
          balconies: bool = True) -> _Mesh:  # fmt: skip
    """A building (its parts clear of the road already) about `origin` (east, north, up: m). wall: which of the
    style's walls; usual: tile_shade; free(points) -> bool: whether what stands out of a wall there keeps the road
    clear (None: anywhere)."""
    m = _Mesh()
    stands = _Relief(m, free or (lambda pts: True))
    o = np.asarray(origin[:2], float)
    wall = tex.SHED if b["shed"] else wall
    stone = tex.made_of(style, wall) == "rubble"
    relief = relief and not b["shed"]
    chimney = relief and _hash(b["id"], 77) % 100 < 70
    for k, p in enumerate(b["parts"]):
        ring = np.asarray(p["ring"], float) - o
        holes = [np.asarray(h, float) - o for h in p["holes"]]
        z0, foot = p["ground"] - origin[2], p["low"] - origin[2] - FOOT
        n_walls, floors, storey, top = len(ring), p["floors"], p["storey"], z0 + p["eaves"]
        along = np.array([np.cos(p["angle"]), np.sin(p["angle"])])
        across = np.array([-along[1], along[0]])
        v = ring @ across
        mid, half = (v.min() + v.max()) / 2, (v.max() - v.min()) / 2
        length = np.ptp(ring @ along)
        kind = roof_kind(b, p)
        pitched = kind != "flat"
        rising = None
        if pitched and not b["shed"] and (holes or abs(area(ring)) < RECT_LIKE * length * 2 * half):
            walls = [(ring[i], ring[(i + 1) % n_walls]) for i in range(n_walls)
                     if p["party"][i] == 0 and np.hypot(*(ring[(i + 1) % n_walls] - ring[i])) > 1]  # fmt: skip
            walls += [(h[i], h[(i + 1) % len(h)]) for h in holes for i in range(len(h))]
            rising = _rising(ring, holes, walls)
        gable = pitched and rising is None and not holes and half > 1.2
        rise = min(half * PITCH, RIDGE_MAX) if gable else 0.0
        lift = LIFT_M if relief and pitched else 0.0  # without eaves the roof lies on the walls: no gap to see through
        cover = p.get("cover")

        def height(q, gable=gable, top=top, rise=rise, across=across, mid=mid, half=half):  # the top of the walls at q
            return top + (rise * max(0.0, 1 - abs(float(q @ across) - mid) / half) if gable else PARAPET)

        def cells(col, floor):
            u0, v0, u1, v1 = tex.cell_uv(col, 2 * wall + (1 if floor else 0))
            return [(u0, v1), (u1, v1), (u1, v0), (u0, v0)]

        def footing(h):  # h m of wall under the ground floor: its base's paint, or more of its stones
            u0, v0, u1, v1 = tex.cell_uv(tex.BARE, 2 * wall)
            v = v1 - v0
            lo, hi = (0.15, min(0.15 + h / FLOOR_M, 1.0)) if tex.made_of(style, wall, 0) == "rubble" else (0.16, 0.26)
            return [(u0, v1 - lo * v), (u1, v1 - lo * v), (u1, v1 - hi * v), (u0, v1 - hi * v)]

        def band(a, b_, za, zb, zc, zd, n):  # plain wall between two heights
            m.face(tex.WALLS, [[*a, za], [*b_, zb], [*b_, zd], [*a, zc]], cells(tex.BARE, 1), [*n, 0])

        for i in range(n_walls):
            a, b_ = ring[i], ring[(i + 1) % n_walls]
            long = float(np.hypot(*(b_ - a)))
            if long < 0.02:
                continue
            u = (b_ - a) / long
            n = np.array([u[1], -u[0]])
            bays, party = _bays(long), p["party"][i]
            hidden = cover[i] if cover else [-np.inf] * bays
            for bay in range(bays):
                s, t = a + (b_ - a) * bay / bays, a + (b_ - a) * (bay + 1) / bays
                for f in range(floors):
                    y0 = z0 + f * storey
                    y1 = top if f == floors - 1 else z0 + (f + 1) * storey
                    if y1 + origin[2] <= hidden[bay]:
                        continue
                    blank = long / bays < 1.7 or party > 0
                    col = _opening(b, p, i, bay, f, bays, blank, stone)
                    m.face(tex.WALLS, [[*s, y0], [*t, y0], [*t, y1], [*s, y1]], cells(col, f), [*n, 0])
                    if relief and not blank:
                        if f and col in (tex.BALCONY, tex.LONG_BALCONY):
                            if balconies:
                                stands.balcony(s, t, n, y0, 1.8 if col == tex.BALCONY else 3.0)
                        elif f and col == tex.GLAZED:
                            stands.glazed(s, t, n, y0, 2 * wall + 1)
                        elif not f and col == tex.SHOP and _hash(b["id"], 31) % 100 < 60:
                            stands.awning(s, t, n, z0, y1)
            if z0 + origin[2] > min(hidden):  # down into the ground, which falls along the wall: as the wall's own foot
                m.face(tex.WALLS, [[*a, foot], [*b_, foot], [*b_, z0], [*a, z0]], footing(z0 - foot), [*n, 0])
            # above the eaves: the gable, or a flat roof's parapet; cut where the ridge crosses
            cut = [0.0, 1.0]
            da, db = float(a @ across) - mid, float(b_ @ across) - mid
            if gable and da * db < 0:
                cut = [0.0, da / (da - db), 1.0]
            for t0, t1 in zip(cut, cut[1:]):
                s, t = a + (b_ - a) * t0, a + (b_ - a) * t1
                hs, ht = height(s), height(t)
                if rising is None and max(hs, ht) - top > 0.002:  # less than that is no slit
                    band(s, t, top, top, hs, ht, n)
                    if not pitched:  # a parapet's inside, seen from a road above
                        band(s, t, top + FLAT_UP_M, top + FLAT_UP_M, hs, ht, -n)
                low = 0.0 if gable else PARAPET
                hs, ht = (top, top) if rising else (hs - low, ht - low)
                out = relief and party == 0 and long > 0.6 and stands.eaves(s, t, hs, ht, n, kind == "tiles", lift)
                if lift and not out and not (rising and party):  # what the eaves would have closed
                    band(s, t, hs, ht, hs + lift, ht + lift, n)
        for h in holes:  # a courtyard's walls
            for a, b_ in zip(h, np.roll(h, -1, axis=0)):
                u = (b_ - a) / max(float(np.hypot(*(b_ - a))), 1e-6)
                rim = top + (lift if pitched else FLAT_UP_M)
                band(a, b_, z0 - FOOT, z0 - FOOT, rim, rim, np.array([u[1], -u[0]]))

        # the roof
        texture = {"tiles": tex.tile_texture(tile_shade(p.get("rgb"), usual)), "sheet": tex.SHEET, "flat": tex.FLAT}[
            kind
        ]
        ridge_at, ridge_z = None, 0.0
        if rising:
            pts, tri, z, rims = rising
            for r in rims:  # between the eaves and the roof along a neighbour's wall
                q = np.array(r)
                hz = np.minimum(_to_walls(q, walls).min(axis=0) * PITCH, RIDGE_MAX)
                for i in range(len(q)):
                    j = (i + 1) % len(q)
                    if max(hz[i], hz[j]) > 0.03:
                        u = (q[j] - q[i]) / max(float(np.hypot(*(q[j] - q[i]))), 1e-6)
                        band(q[i], q[j], top, top, top + lift + hz[i], top + lift + hz[j], np.array([u[1], -u[0]]))
            down = _to_walls(pts[tri].mean(axis=1), walls).argmin(axis=0)
            for t, w in zip(tri, down):  # the courses along the wall each slope falls to
                a, b_ = walls[w]
                u = (b_ - a) / max(float(np.hypot(*(b_ - a))), 1e-6)
                q = pts[t]
                uv = np.column_stack([(q - a) @ u / tex.TILE_M[0], -((q - a) @ [-u[1], u[0]]) / tex.TILE_M[1]])
                m.face(texture, np.column_stack([q, top + lift + z[t]]), uv, [0, 0, 1])
            ridge_at, ridge_z = pts[int(z.argmax())], top + float(z.max())
        elif gable:
            for side in (-1, 1):
                q, _ = _cut(ring, [(0, True, False)] * n_walls, across * mid, across * -side)
                if len(q) < 3 or abs(area(q)) < 0.05:
                    continue
                if not relief:  # painted: a short overhang that needs no soffit, where the road is clear of it
                    w = (q @ across - mid) * side
                    o2 = q + np.outer(np.where(w > half - 0.4, 0.3, 0.0), across * side)
                    q = o2 if stands.free(list(o2)) and all(v == 0 for v in p["party"]) else q
                pts, tri = triangulate([q])
                w = (pts @ across - mid) * side
                z = top + rise * (1 - w / half) + lift
                uv = np.column_stack([pts @ along / tex.TILE_M[0], w / tex.TILE_M[1]])
                for t in tri:
                    m.face(texture, np.column_stack([pts[t], z[t]]), uv[t], [0, 0, 1])
            c = ring.mean(0)
            ridge_at, ridge_z = c - across * (float(c @ across) - mid), top + rise
            ridge_at = ridge_at if inside(ridge_at, [ring])[0] else None
        else:
            pts, tri = triangulate([ring, *holes])
            uv = pts / (tex.FLAT_M if kind == "flat" else tex.TILE_M[0])
            for t in tri:
                m.face(
                    texture,
                    np.column_stack([pts[t], np.full(3, top + (0.0 if pitched else FLAT_UP_M))]),
                    uv[t],
                    [0, 0, 1],
                )
        if chimney and k == 0 and ridge_at is not None and kind == "tiles" and floors > 1:
            stands.chimney(ridge_at, p["angle"], ridge_z, cells(tex.BARE, 1))
    return m


# --- the stage's ---


def load(scenery_dir: Path) -> list[dict]:
    """The buildings the scenery step planned (houses.json); none where it made none."""
    try:
        return json.loads((Path(scenery_dir) / "houses.json").read_text(encoding="utf-8"))["houses"]
    except (OSError, ValueError, KeyError):
        return []


def roof_colours(buildings: list[dict], imagery: Path | None) -> None:
    """Each part's colour on the aerial photo ("rgb": the middle of its lighter pixels, so not the slope in the shade),
    from the sharpest tier of the imagery that covers it."""
    from PIL import Image
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    from scipy.ndimage import find_objects

    if imagery is None or not Path(imagery).is_file():
        return
    meta = json.loads(Path(imagery).read_text(encoding="utf-8"))
    parts = [p for b in buildings for p in b["parts"]]
    lo = np.array([np.min(p["ring"], axis=0) for p in parts]).reshape(-1, 2)
    hi = np.array([np.max(p["ring"], axis=0) for p in parts]).reshape(-1, 2)
    for tier in sorted(meta["tiers"], key=lambda t: t["res"]):
        res = tier["res"]
        if res > 2.0:  # too coarse for a roof
            break
        for t in meta["tiles"]:
            if t["tier"] != tier["name"]:
                continue
            x0, y0, x1, y1 = t["bounds"]
            c = (lo + hi) / 2
            here = np.flatnonzero((c[:, 0] >= x0) & (c[:, 0] < x1) & (c[:, 1] >= y0) & (c[:, 1] < y1))
            here = [i for i in here if "rgb" not in parts[i]]
            if not here:
                continue
            with Image.open(Path(imagery).parent / t["file"]) as im:
                px = np.asarray(im.convert("RGB"))
            shells = [({"type": "Polygon", "coordinates": [[*r, r[0]] for r in (parts[i]["ring"], *parts[i]["holes"])]}, k)
                      for k, i in enumerate(here, 1)]  # fmt: skip
            ids = rasterize(shells, px.shape[:2], transform=from_origin(x0, y1, res, res), dtype="int32")
            for k, (i, window) in enumerate(zip(here, find_objects(ids, len(here))), 1):
                a = px[window][ids[window] == k].astype(float) if window else ()
                if len(a) < 6 or a.max() < 8:  # beyond the photo
                    continue
                light = a.mean(axis=1)
                parts[i]["rgb"] = np.median(a[light >= np.percentile(light, 40)], axis=0).round(1).tolist()


def usual_tile(buildings: list[dict]) -> tuple[float, float, float]:
    """The middle colour of the stage's tiled roofs on the photo."""
    c = [p["rgb"] for b in buildings if not b["shed"] for p in b["parts"] if "rgb" in p and roof_kind(b, p) == "tiles"]
    return tuple(np.median(c, axis=0)) if c else (176.0, 128.0, 98.0)


def template_name(i: int) -> str:
    return f"{TEMPLATE}_{i}"


def _bays(long: float) -> int:
    return max(1, round(long / WALL_BAY_M))


def _covered(buildings: list[dict]) -> None:
    """Up to what height each bay of each wall is hidden by a building that is drawn too ("cover", per wall: the metres
    of its lowest stretch, -inf where it is open): that much of it is left out. The neighbours of the plans
    ("party") are not all drawn: some are too far from the road, or in it."""
    parts = [p for b in buildings for p in b["parts"]]
    rings = [np.asarray(p["ring"], float) for p in parts]
    beside = _neighbours([{"ring": r} for r in rings], 1.0)
    at = np.array([0.03, 0.27, 0.5, 0.73, 0.97])
    for i, (p, r) in enumerate(zip(parts, rings)):
        to = np.roll(r, -1, axis=0)
        bays = [_bays(float(v)) for v in np.hypot(*(to - r).T)]
        q = np.vstack([a + np.concatenate([(k + at) / n for k in range(n)])[:, None] * (b - a) + d * o
                       for d in COVER_M for a, b, o, n in zip(r, to, _outward(r), bays)])  # fmt: skip
        high = np.full(len(q), -np.inf)
        for j in beside[i]:
            if j != i:
                o = parts[j]
                high = np.where(inside(q, [rings[j], *o["holes"]]), np.maximum(high, o["ground"] + o["eaves"]), high)
        low = high.reshape(len(COVER_M), -1, len(at)).min(axis=(0, 2))
        p["cover"] = [v.tolist() for v in np.split(low, np.cumsum(bays)[:-1])]


def place(buildings: list[dict], edge, along, need: float, most: float, ground) -> tuple[list[dict], dict[str, int]]:
    """The buildings that go in: those with a wall within `most` m of the road's edge, along the stage (`along`: from,
    to), their plans cut clear of it by `need` m and set on the ground as built (ground(x, y, fallback)); each with
    "boxes" (its colliders: pieces) and "edge_m". And how many were left out, by reason."""
    from .scenery import fit_building

    out, left = [], {"too far": 0, "too close": 0, "outside the stage": 0}
    if not buildings:
        return out, left
    corners = [np.vstack([p["ring"] for p in b["parts"]]) for b in buildings]
    d, m = edge(np.vstack(corners), with_along=True)
    ends = np.cumsum([len(c) for c in corners])
    for b, dd, mm in zip(buildings, np.split(d, ends[:-1]), np.split(m, ends[:-1])):
        k = int(np.argmin(dd))
        if not along[0] <= mm[k] <= along[1]:
            left["outside the stage"] += 1
            continue
        if dd[k] > most:
            left["too far"] += 1
            continue
        parts = [q for p in b["parts"] if (q := clear(p, edge, need)) is not None]
        for p in parts:
            r = np.asarray(p["ring"])
            q = np.vstack([r, (r + np.roll(r, -1, axis=0)) / 2])
            z = ground(q[:, 0], q[:, 1], p["ground"])
            p["ground"] = float(np.median(z))
            q = np.vstack([a + np.linspace(0, 1, max(2, int(np.hypot(*(b_ - a)) / FOOT_EVERY_M) + 2))[:, None] * (b_ - a)
                           for a, b_ in zip(r, np.roll(r, -1, axis=0))])  # fmt: skip
            p["low"] = float(ground(q[:, 0], q[:, 1], p["ground"]).min())  # a dip between two corners too
        boxes = [f for q in pieces([{"id": b["id"], "parts": parts}]) if (f := fit_building(edge, q, need)) is not None]
        if not boxes:
            left["too close"] += 1
            continue
        out.append({**b, "parts": parts, "boxes": boxes, "edge_m": float(dd[k])})
    if out:
        _covered(out)
    return out, left


def _single(b: dict) -> list[dict]:
    """A building as one object a part (one too big to be drawn as one)."""
    own = [[q for q in b["boxes"] if q["part"] == k] for k in range(len(b["parts"]))]
    return [{**b, "parts": [p], "boxes": q} for p, q in zip(b["parts"], own) if q]  # no collider: not drawn


def objects(placed: list[dict], edge, need: float, style: str, origin, imagery: Path | None = None):
    """The placed buildings as Stage IR objects: (templates, instances, meshes for render/objects.glb, textures used,
    triangles). Each building is its own template: its mesh with its textures (`acr_textures`, the builder's fork
    extension) and a box collider per piece of its plan."""
    roof_colours(placed, imagery)
    usual = usual_tile(placed)
    templates, instances, meshes, used, total = {}, [], {}, set(), 0
    todo = list(placed)
    while todo:
        b = todo.pop(0)
        ring = np.vstack([p["ring"] for p in b["parts"]])
        c = (ring.min(0) + ring.max(0)) / 2
        o = (float(c[0]), float(c[1]), float(min(p["ground"] for p in b["parts"])))

        def free(pts, o=o):
            return float(edge(np.asarray(pts) + o[:2]).min()) >= need

        wall = _hash(b["id"], 1) % tex.SHED
        near = b["edge_m"] < RELIEF_M
        for relief, balconies in dict.fromkeys(((near, b["edge_m"] < BALCONY_M), (near, False), (False, False))):
            mesh = build(b, o, wall, style, usual, relief, free, balconies)
            if mesh.triangles <= MOST_TRIANGLES:
                break
        else:
            if len(b["parts"]) > 1:
                todo = _single(b) + todo
                continue
        name = template_name(len(instances))
        shapes, low = [], min(p["low"] for p in b["parts"]) - FOOT - o[2]
        for q in b["boxes"]:
            high = q["ground"] + q["height"] - o[2]
            at = (q["x"] - o[0], (low + high) / 2, o[1] - q["y"])
            size = {"width": q["length"], "height": high - low, "length": q["width"]}
            s = collider(name, "box", {k: round(v, 3) for k, v in size.items()}, [round(v, 3) for v in at], "sConcrete",
                         "PM_WallConcrete")  # fmt: skip
            s["id"] = f"{name}_col_{len(shapes)}"
            s["transform"]["rotation"] = yaw_quat(q["angle"])
            shapes.append(s)
        arrays = mesh.arrays()
        meshes[name] = [(pos, nrm, tri, Path(t).stem, uv) for t, (pos, nrm, tri, uv) in arrays.items()]
        used |= set(arrays)
        total += mesh.triangles
        templates[name] = {"acr_textures": {Path(t).stem: t for t in arrays},
                           **template(name, "acr-map-generator scenery (houses from their outlines)", shapes)}  # fmt: skip
        instances.append({"id": name, "template": name, "kind": "basic", "tag": None, "transform": {
            "position": [round(o[0] - origin[0], 3), round(o[2], 3), round(origin[1] - o[1], 3)],
            "rotation": [0.0, 0.0, 0.0, 1.0], "scale": [1.0, 1.0, 1.0], "matrix": None}})  # fmt: skip
    return templates, instances, meshes, used, total
