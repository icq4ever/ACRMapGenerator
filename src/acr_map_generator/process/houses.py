"""The houses as they stand, from a buildings provider's outlines ([scenery] houses, but "game"): their plans
cleaned, what each wall looks onto and which way the roof runs, for export/houses.py to build.

A building is made of parts, each with its own outline and storeys. Of every wall of a part (an edge of its outline):

- `party`: the storeys of what stands against it (0: an open wall). No windows below that height;
- `street`: it looks onto open ground of some size (a street, a square, a field), not a courtyard;
- `front`: the building's one front, with its door: its longest open wall, one on a street before one on a yard.

The heights come from the storeys (STOREY_M): the point cloud's rectangles merge a row of houses into one, so its
height says little of a single house. A shed (a factory, a farm building) has one storey of any height, so there the
point cloud's height is taken where it has one.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

STOREY_M = 2.9
EAVES_M = 0.3  # m the eaves are above the last floor's ceiling ...
EAVES_LOW_M = 0.5  # ... of a building of one storey
SIMPLIFY_M = 0.25  # a corner nearer than this to the line between its neighbours goes
PART_MIN_M2 = 6.0
SHED_USES = ("industrial", "agriculture")
SHED_M2 = 250.0  # a building of those uses with more ground than this is a shed; smaller, a house or a store
HALL_USES = ("retail", "publicServices")
HALL_M2 = 500.0  # ... and a part of those uses with more than this and under HALL_FLOORS storeys (a sports hall)
HALL_FLOORS = 3
SHED_H = 6.5  # m, where the point cloud has no height
SHED_H_RANGE = (3.0, 14.0)
LOOK_M = 0.8  # m out from a wall: what stands there
STREET_CELL = 0.5  # m
STREET_REACH = 45.0  # m around a part searched for open ground
STREET_M2 = 1500.0  # open ground of this size is a street or a field, not a courtyard


def area(ring) -> float:
    """Signed area of an open ring (its last corner is not its first): positive counter-clockwise."""
    r = np.asarray(ring, float)
    r = r - r[0]
    x, y = r[:, 0], r[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def inside(pts: np.ndarray, rings) -> np.ndarray:
    """Which points are inside an outline and outside its holes (even-odd; open rings)."""
    p = np.asarray(pts, float).reshape(-1, 2)
    x, y = p[:, 0], p[:, 1]
    c = np.zeros(len(p), bool)
    for r in rings:
        r = np.asarray(r, float).tolist()
        for (x0, y0), (x1, y1) in zip(r, r[1:] + r[:1]):
            if y0 != y1:
                c ^= ((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / (y1 - y0) + x0)
    return c


def simplify(ring, tol: float = SIMPLIFY_M) -> np.ndarray:
    """An outline without the corners that say nothing: a step of a few cm, a point along a straight wall."""
    r = [np.asarray(p, float) for p in ring]
    i, kept = 0, 0
    while len(r) > 3 and kept < len(r):  # until a whole turn drops none
        n = len(r)
        i %= n
        a, b, c = r[i - 1], r[i], r[(i + 1) % n]
        ac, ab = c - a, b - a
        long = np.hypot(*ac)
        if np.hypot(*ab) < 0.3 or (long > 0 and abs(ac[0] * ab[1] - ac[1] * ab[0]) / long < tol):
            r.pop(i)
            i, kept = max(i - 1, 0), 0
        else:
            i, kept = i + 1, kept + 1
    return np.array(r)


def _open(ring) -> list:
    return list(ring[:-1]) if len(ring) > 1 and np.allclose(ring[0], ring[-1]) else list(ring)


def _outward(ring: np.ndarray) -> np.ndarray:
    """The unit normal out of each wall of a counter-clockwise ring."""
    v = np.roll(ring, -1, axis=0) - ring
    return np.column_stack([v[:, 1], -v[:, 0]]) / np.maximum(np.hypot(*v.T), 1e-9)[:, None]


def _parts(outlines: list[dict]) -> list[dict]:
    out = []
    for p in outlines:
        floors = 1 if p["floors"] is None else p["floors"]
        ring = _open(p["rings"][0])
        if floors < 1 or len(ring) < 3:  # a yard, a pool
            continue
        ring = simplify(ring)
        a = area(ring)
        if abs(a) < PART_MIN_M2:
            continue
        holes = [simplify(h) for h in map(_open, p["rings"][1:]) if len(h) >= 3]
        out.append({"id": p["id"], "building": p["building"], "use": p.get("use"), "year": p.get("year"),
                    "floors": floors, "ring": ring if a > 0 else ring[::-1], "m2": abs(a),
                    "holes": [h if area(h) < 0 else h[::-1] for h in holes if abs(area(h)) > 2.0]})  # fmt: skip
    return out


def _neighbours(parts: list[dict], reach: float) -> list[np.ndarray]:
    """Per part, the parts whose bounds come within `reach` m of its own (itself too)."""
    lo = np.array([p["ring"].min(0) for p in parts])
    hi = np.array([p["ring"].max(0) for p in parts])
    order = np.argsort(lo[:, 0])  # swept west to east: a stage has thousands of parts
    west, widest = lo[order, 0], float((hi - lo)[:, 0].max())
    out = []
    for i in range(len(parts)):
        a, b = np.searchsorted(west, [lo[i, 0] - reach - widest, hi[i, 0] + reach])
        k = order[a:b]
        out.append(k[(hi[k, 0] > lo[i, 0] - reach) & (lo[k, 1] < hi[i, 1] + reach) & (hi[k, 1] > lo[i, 1] - reach)])
    return out


def _party(p: dict, others: list[dict]) -> list[int]:
    """The storeys against each wall: the middle one of what stands LOOK_M out from seven points along it. others: the
    parts within that of it."""
    r = p["ring"]
    t = np.linspace(0.15, 0.85, 7)[:, None]
    q = np.vstack([a + t * (b - a) + n * LOOK_M for a, b, n in zip(r, np.roll(r, -1, axis=0), _outward(r))])
    floors = np.zeros(len(q), int)
    for o in others:
        floors = np.where(inside(q, [o["ring"], *o["holes"]]), np.maximum(floors, o["floors"]), floors)
    return [int(v) for v in np.median(floors.reshape(-1, 7), axis=1)]


def _streets(p: dict, others: list[dict]) -> list[bool]:
    """Which walls look onto open ground of STREET_M2 or more, or that goes on past STREET_REACH."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    r, c = p["ring"], STREET_CELL
    x0, y1 = r[:, 0].min() - STREET_REACH, r[:, 1].max() + STREET_REACH
    w = int((r[:, 0].max() + STREET_REACH - x0) / c) + 1
    h = int((y1 - r[:, 1].min() + STREET_REACH) / c) + 1
    built = rasterize([{"type": "Polygon", "coordinates": [[*map(list, q), list(q[0])] for q in (o["ring"], *o["holes"])]}
                       for o in others], out_shape=(h, w), transform=from_origin(x0, y1, c, c), dtype="uint8")  # fmt: skip
    free = ndi.binary_opening(built == 0, iterations=2, border_value=1)
    label, _ = ndi.label(free)
    size = np.bincount(label.ravel()).astype(float) * c * c
    rim = np.concatenate([label[0], label[-1], label[:, 0], label[:, -1]])
    size[np.unique(rim)] = np.inf
    size[0] = 0
    street = ndi.binary_dilation(size[label] >= STREET_M2, iterations=3)
    out = []
    for a, b, n in zip(r, np.roll(r, -1, axis=0), _outward(r)):
        q = a + np.array([[0.25], [0.5], [0.75]]) * (b - a) + 1.2 * n
        i = np.clip(((y1 - q[:, 1]) / c).astype(int), 0, h - 1)
        j = np.clip(((q[:, 0] - x0) / c).astype(int), 0, w - 1)
        out.append(int(street[i, j].sum()) >= 2)
    return out


def _measured(p: dict, found: list[dict], at: np.ndarray) -> float | None:
    """The point cloud's height over a part: the middle one of the pieces (`found`, their middles `at`) in it."""
    lo, hi = p["ring"].min(0), p["ring"].max(0)
    k = np.flatnonzero(((at > lo) & (at < hi)).all(axis=1)) if len(at) else []
    k = [i for i, ok in zip(k, inside(at[k], [p["ring"]])) if ok] if len(k) else []
    if not k:  # the part is inside a larger piece
        c = p["ring"].mean(0)
        for i in np.flatnonzero(np.hypot(*(at - c).T) < 60) if len(at) else []:
            b = found[i]
            u = np.array([np.cos(b["angle"]), np.sin(b["angle"])])
            d = c - at[i]
            if abs(d @ u) < b["length"] / 2 and abs(d @ [-u[1], u[0]]) < b["width"] / 2:
                k.append(i)
    return float(np.median([found[i]["height"] for i in k])) if len(k) else None


def plans(outlines: list[dict], ground, found: list[dict] = (), near=None) -> list[dict]:
    """The buildings of a buildings provider's outlines (core/registry.BuildingsProvider): [{"id", "use", "year",
    "shed", "parts": [{"ring" (open, counter-clockwise), "holes", "floors", "storey" (m), "eaves" (m above "ground"),
    "party", "street", "front" (per wall), "angle" (the ridge's, from east), "ground", "low"}]}], plan coordinates as
    given. ground(x, y): the terrain's height; found: the point cloud's building pieces (a shed's height); near(points)
    -> bool array: only the buildings with a corner there (None: all; the others still count as neighbours)."""
    from .scenery import min_rect

    parts = _parts(outlines)
    if not parts:
        return []
    total: dict[str, float] = {}
    for p in parts:
        total[p["building"]] = total.get(p["building"], 0.0) + p["m2"]
    at = np.array([[b["x"], b["y"]] for b in found], float).reshape(-1, 2)
    beside, around = _neighbours(parts, 2 * LOOK_M), _neighbours(parts, STREET_REACH)
    wanted = {p["building"] for p in parts if near is None or near(p["ring"]).any()}
    out: dict[str, dict] = {}
    best: dict[str, tuple] = {}
    for i, p in enumerate(parts):
        if p["building"] not in wanted:
            continue
        r = p["ring"]
        z = np.asarray(ground(r[:, 0], r[:, 1]), float)
        if not np.isfinite(z).any():
            continue  # beyond the terrain
        party = _party(p, [parts[k] for k in beside[i] if k != i])
        street = [False] * len(r)
        if 0 in party:  # the slowest question here
            street = [s and n == 0 for s, n in zip(_streets(p, [parts[k] for k in around[i]]), party)]
        e = np.roll(r, -1, axis=0) - r
        long = np.hypot(*e.T)
        shed = (p["use"] in SHED_USES and total[p["building"]] > SHED_M2) or (
            p["use"] in HALL_USES and p["m2"] > HALL_M2 and p["floors"] < HALL_FLOORS
        )
        if shed:
            eaves = float(np.clip(_measured(p, found, at) or SHED_H, *SHED_H_RANGE))
            floors = max(1, round(eaves / STOREY_M))
            storey = eaves / floors
        else:
            floors, storey = p["floors"], STOREY_M
            eaves = floors * STOREY_M + (EAVES_LOW_M if floors == 1 else EAVES_M)
        # the ridge along the walls that are open: a row's houses all turn their eaves to the street
        _, _, _, turn = min_rect(r)
        a = np.arctan2(e[:, 1], e[:, 0]) - turn
        seen = np.where(np.array(party) == 0, long, 0.0)
        if (seen * np.cos(a) ** 2).sum() < (seen * np.sin(a) ** 2).sum():
            turn += np.pi / 2
        b = out.setdefault(p["building"], {"id": p["building"], "use": p["use"], "year": p["year"], "shed": False, "parts": []})  # fmt: skip
        b["shed"] |= shed
        b["parts"].append(
            {"ring": r.round(3).tolist(), "holes": [h.round(3).tolist() for h in p["holes"]], "floors": floors,
             "storey": round(storey, 3), "eaves": round(eaves, 3), "party": party, "street": street,
             "front": [False] * len(r), "angle": round(float(turn), 5), "ground": round(float(np.nanmedian(z)), 2),
             "low": round(float(np.nanmin(z)), 2)}
        )  # fmt: skip
        for k in np.flatnonzero(np.array(party) == 0):
            score = float(long[k]) * (5.0 if street[k] else 1.0)
            if score > best.get(p["building"], (0.0,))[0]:
                best[p["building"]] = (score, b["parts"][-1], int(k))
    for _, part, k in best.values():
        part["front"][k] = True
    return list(out.values())


def pieces(buildings: list[dict], cell: float = 0.25) -> list[dict]:
    """The buildings as the point cloud's building pieces are (oriented rectangles: process/scenery.py), for what asks
    where a building stands (colliders, the map, the trees and the spectators to keep out of it), each with the
    building it is of ("of": its id) and which of its parts ("part")."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    from .scenery import rectangles

    out = []
    for b in buildings:
        for k, p in enumerate(b["parts"]):
            r = np.asarray(p["ring"])
            x0, y1 = r[:, 0].min() - cell, r[:, 1].max() + cell
            shape = (int((y1 - r[:, 1].min()) / cell) + 2, int((r[:, 0].max() - x0) / cell) + 2)
            shell = {"type": "Polygon", "coordinates": [[*q, q[0]] for q in (p["ring"], *p["holes"])]}
            rows, cols = np.nonzero(rasterize([shell], out_shape=shape, transform=from_origin(x0, y1, cell, cell)))
            if not len(rows):
                continue
            pts = np.column_stack([x0 + (cols + 0.5) * cell, y1 - (rows + 0.5) * cell])
            for c, length, width, angle in rectangles(pts, cell):
                out.append({"x": float(c[0]), "y": float(c[1]), "length": round(length, 2), "width": round(width, 2),
                            "angle": round(angle, 5), "height": p["eaves"], "ground": p["ground"],
                            "area_m2": round(len(pts) * cell * cell, 1), "of": b["id"], "part": k})  # fmt: skip
    return out


def load(scenery_dir: Path) -> list[dict]:
    """The buildings the scenery step planned (houses.json); none where it made none."""
    try:
        return json.loads((Path(scenery_dir) / "houses.json").read_text(encoding="utf-8"))["houses"]
    except (OSError, ValueError, KeyError):
        return []
