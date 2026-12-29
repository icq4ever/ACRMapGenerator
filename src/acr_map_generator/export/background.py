"""The background as the game's own stages have it (Hafren South, Loutraki, Munster, Bollene), in three layers over the
vista mesh: a photo from above on it with the relief finer than the mesh in a normal map, the game's trees at their
billboard LOD in the woods seen a few hundred metres away, and upright treeline cards in rows along the edges of the
farther woods and on wooded crests. The woods behind those rows are only in the photo.

A prototype: nothing in the build calls `add_background`.
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from ..core.raster import Raster
from .dds import write_bc1_dds, write_bc5_dds

EYE = 1.3  # m above the ground
WOOD_H = 8.0  # m: the height woods hide what is behind them, and are seen, by
TREES_FROM, TREES_TO = 255.0, 500.0  # m from the road: past the drawn corridor (250 m), then the cards
TREE_DENSITY = 170.0  # per hectare: what the LiDAR finds in woods here (158-193 on three stages)
FORCED_LOD = 3  # UE's ForcedLodModel in the game's HLODs: LOD2, the billboards
CARD_SPACING = 12.0  # m along a row (the game's medians: 7-16)
CARD_SIZE = (15.0, 20.0)  # m, width and height each on its own (Loutraki)
CARD_TURN = 12.0  # degrees (standard deviation) a card is off its row
CARD_MESH = "/Game/Environments/RallyShared/Meshes/SM_TreelineBasePlane_Centered"
CARD_MATERIAL = "/Game/Environments/GreeceShared/Treelines/M_Treeline_Greece"
PHOTO_PX = 4096  # as Loutraki and Munster
NORMAL_PX = 2048  # as Hafren and Loutraki
PHOTO_MEAN = (128.0, 128.0, 104.0)  # sRGB mean of the game's T_LoutrakiSat_B


def read_mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(positions, triangles) of a glb written by export/gltf.py: one mesh, float positions."""
    data = path.read_bytes()
    n = int.from_bytes(data[12:16], "little")
    head, body = json.loads(data[20 : 20 + n]), 28 + n

    def read(k: int, dtype, width: int) -> np.ndarray:
        a = head["accessors"][k]
        v = head["bufferViews"][a["bufferView"]]
        start = body + v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.frombuffer(data, dtype, a["count"] * width, start).reshape(-1, width)

    p = head["meshes"][0]["primitives"][0]
    kind = {5123: "<u2", 5125: "<u4"}[head["accessors"][p["indices"]]["componentType"]]
    return read(p["attributes"]["POSITION"], "<f4", 3).astype(float), read(p["indices"], kind, 1).reshape(-1, 3).astype(
        int
    )


class Mesh:
    """A triangle mesh over the plan as it is drawn: its height and its smooth normal at (x, y), NaN outside it.
    Vertical triangles (the skirt) are left out."""

    def __init__(self, pts: np.ndarray, tri: np.ndarray):
        face = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
        keep = np.abs(face[:, 2]) > 1e-3
        self.pts, self.tri, face = pts, tri[keep], face[keep]
        self.det = face[:, 2]
        self.tree = cKDTree(pts[self.tri].mean(1)[:, :2])
        # as the builder's: the triangles' normals summed by area at each vertex
        up = face * np.sign(face[:, 2:])
        self.normals = np.column_stack(
            [np.bincount(self.tri.ravel(), np.repeat(up[:, k], 3), len(pts)) for k in range(3)]
        )
        self.normals /= np.maximum(np.linalg.norm(self.normals, axis=1, keepdims=True), 1e-12)

    def _locate(self, xy: np.ndarray, k: int = 16) -> tuple[np.ndarray, np.ndarray]:
        """The triangle of each point (-1: none) and the point's weights of its three vertices."""
        found, weights = np.full(len(xy), -1), np.zeros((len(xy), 3))
        left = np.arange(len(xy))
        for first, last in ((0, 2), (2, k)):  # most points are in one of the two nearest
            if not len(left):
                break
            near = self.tree.query(xy[left], k=last, workers=-1)[1]
            for j in range(first, last):
                t, p = near[:, j], xy[left]
                a, b, c = (self.pts[self.tri[t, n], :2] for n in range(3))
                u = ((p[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (p[:, 1] - a[:, 1])) / self.det[
                    t
                ]
                v = ((b[:, 0] - a[:, 0]) * (p[:, 1] - a[:, 1]) - (p[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])) / self.det[
                    t
                ]
                ok = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
                found[left[ok]] = t[ok]
                weights[left[ok]] = np.column_stack([1 - u - v, u, v])[ok]
                left, near = left[~ok], near[~ok]
        return found, weights

    def _at(self, values: np.ndarray, xy: np.ndarray) -> np.ndarray:
        t, w = self._locate(xy)
        out = np.einsum("nk,nk...->n...", w, values[self.tri[t]])
        out[t < 0] = np.nan
        return out

    def height(self, xy: np.ndarray) -> np.ndarray:
        return self._at(self.pts[:, 2], xy)

    def normal(self, xy: np.ndarray) -> np.ndarray:
        n = self._at(self.normals, xy)
        return n / np.linalg.norm(n, axis=1, keepdims=True)


class Grid:
    """A north-up raster in the stage frame: x east, y north, row 0 at the north."""

    def __init__(self, x0: float, y1: float, res: float, shape: tuple[int, int]):
        self.x0, self.y1, self.res, self.shape = x0, y1, res, shape

    def centres(self) -> np.ndarray:
        h, w = self.shape
        gx, gy = np.meshgrid(self.x0 + (np.arange(w) + 0.5) * self.res, self.y1 - (np.arange(h) + 0.5) * self.res)
        return np.column_stack([gx.ravel(), gy.ravel()])

    def cell(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(rows, columns, inside), clipped to the raster."""
        i, j = np.floor((x - self.x0) / self.res).astype(int), np.floor((self.y1 - y) / self.res).astype(int)
        h, w = self.shape
        return np.clip(j, 0, h - 1), np.clip(i, 0, w - 1), (i >= 0) & (i < w) & (j >= 0) & (j < h)

    def at(self, xy: np.ndarray, raster: np.ndarray) -> np.ndarray:
        """The raster's value at each point, 0 outside it."""
        j, i, inside = self.cell(xy[:, 0], xy[:, 1])
        return np.where(inside, raster[j, i], raster.dtype.type(0))


def visibility(grid: Grid, z: np.ndarray, wood: np.ndarray, d_road: np.ndarray, eyes: np.ndarray, reach: float):
    """What is seen from the road, woods in the way included: (how many of the eyes see each cell; how many see it as
    a skyline, nothing being seen right behind it; the skylines' direction, as the sum of (cos 2a, sin 2a))."""
    r = np.arange(grid.res, reach, grid.res)
    ang = np.linspace(0, 2 * np.pi, 1440, endpoint=False)
    rr, aa = np.meshgrid(r, ang)
    seen = np.zeros(grid.shape, np.int32)
    crest, c2, s2 = np.zeros((3, seen.size))
    tops = z + WOOD_H * (wood & (d_road > 25))
    sin, cos = np.sin(aa), np.cos(aa)
    for x, y in eyes:
        j, i, _ = grid.cell(np.array([x]), np.array([y]))
        eye = z[j[0], i[0]] + EYE
        j, i, inside = grid.cell(x + rr * sin, y + rr * cos)
        block = np.maximum.accumulate((tops[j, i] - eye) / rr, axis=1)
        block = np.concatenate([np.full((len(ang), 1), -9.0), block[:, :-1]], axis=1)
        vis = ((z[j, i] + WOOD_H - eye) / rr > block) & inside
        hit = np.zeros(grid.shape, bool)
        hit[j[vis], i[vis]] = True
        seen += hit
        # a skyline: seen, and none of the next 150 m behind it
        n = max(1, int(150 / grid.res))
        later = np.zeros_like(vis)
        for k in range(1, n + 1):
            later[:, :-k] |= vis[:, k:]
        top = vis & ~later
        top[:, -n:] = False
        a = ang[np.nonzero(top)[0]]  # bearing; the skyline runs across it: angle from east = -bearing
        cell = j[top] * grid.shape[1] + i[top]
        crest += np.bincount(cell, minlength=seen.size)
        c2 += np.bincount(cell, np.cos(2 * a), seen.size)
        s2 -= np.bincount(cell, np.sin(2 * a), seen.size)
    return seen, *(q.reshape(grid.shape) for q in (crest, c2, s2))


def crest_line(crest: np.ndarray, c2: np.ndarray, s2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The cells along the skylines and their direction there (radians from east). As the car moves the skyline sweeps
    over a rounded hill: only the line where it is most often is kept, one cell wide (the largest across it)."""
    k = (np.ones((3, 3)),)
    c2, s2 = ndi.convolve(c2, *k), ndi.convolve(s2, *k)
    along = np.arctan2(s2, c2) / 2
    f = ndi.gaussian_filter(crest.astype(float), 1.0)
    jj, ii = np.mgrid[: f.shape[0], : f.shape[1]]
    top = crest >= 2
    for step in (-2, -1, 1, 2):  # across the line: a quarter turn from it, rows going south
        e, n = -np.sin(along) * step, np.cos(along) * step
        beside = ndi.map_coordinates(f, [jj - n, ii + e], order=1, mode="nearest")
        top &= f >= beside
    return top, along


def edge_rows(grid: Grid, wood: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Points on the smoothed outline of the woods and its direction there (radians from east)."""
    f = ndi.gaussian_filter(wood.astype(float), 1.5)
    gy, gx = np.gradient(f, grid.res)
    gy = -gy  # rows go south
    g2 = gx**2 + gy**2
    on = (np.abs(f - 0.5) < 0.25) & (g2 > 1e-5)
    p = grid.centres()[on.ravel()]
    step = ((0.5 - f) / np.maximum(g2, 1e-9))[on]
    p = p + np.column_stack([step * gx[on], step * gy[on]])
    return p, np.arctan2(gy[on], gx[on]) + math.pi / 2


def thin(p: np.ndarray, gap: float, taken: np.ndarray | None = None) -> np.ndarray:
    """Indices of points kept in order, each at least `gap` from the kept before it (and from `taken`)."""
    cells: dict[tuple[int, int], list[tuple[float, float]]] = {}

    def add(x: float, y: float) -> None:
        cells.setdefault((math.floor(x / gap), math.floor(y / gap)), []).append((x, y))

    for x, y in taken if taken is not None else ():
        add(x, y)
    out = []
    for n, (x, y) in enumerate(p):
        i, j = math.floor(x / gap), math.floor(y / gap)
        near = (q for a in (-1, 0, 1) for b in (-1, 0, 1) for q in cells.get((i + a, j + b), ()))
        if all((q[0] - x) ** 2 + (q[1] - y) ** 2 >= gap * gap for q in near):
            add(x, y)
            out.append(n)
    return np.array(out, dtype=int)


def _instance(id_: str, template: str, x: float, y: float, z: float, yaw: float, width: float, height: float) -> dict:
    """x east, y north, z up (stage frame) -> the IR's x east, y up, z south; yaw counter-clockwise from east."""
    return {
        "id": id_, "template": template, "kind": "basic", "tag": None,
        "transform": {
            "position": [round(x, 3), round(z, 3), round(-y, 3)],
            "rotation": [0.0, round(math.sin(yaw / 2), 6), 0.0, round(math.cos(yaw / 2), 6)],
            "scale": [round(width, 4), round(height, 4), round(width, 4)], "matrix": None,
        },
    }  # fmt: skip


def _template(mesh: str, name: str, material: str | None = None, **draw) -> dict:
    return {
        "acr_render": {
            "mesh": mesh, "material": material, "lod": 0, **draw,
            "transform": {"position": [0.0, 0.0, 0.0], "rotation": [0.0, 0.0, 0.0, 1.0], "scale": None, "matrix": None},
        },
        "decor": True, "background": True, "source": "acr-map-generator background", "renderables": [name],
        "inactive_subentities": 0, "constraints": 0,
        "bodies": [{"sub_entity": name, "static": True, "renderable": name, "shapes": []}],
    }  # fmt: skip


def vista_photo(provider, bounds: tuple[float, float, float, float], crs: str, cache: Path) -> np.ndarray:
    """The aerial photo of the bounds (projected E, N) at PHOTO_PX, as bright as the game's own."""
    from PIL import Image

    n, px = 4, PHOTO_PX // 4
    e0, n0, e1, n1 = bounds
    img = np.zeros((PHOTO_PX, PHOTO_PX, 3), np.uint8)
    cache.mkdir(parents=True, exist_ok=True)
    for r in range(n):
        for c in range(n):
            f = cache / f"photo_{r}_{c}.jpg"
            if not f.exists():
                box = (e0 + (e1 - e0) * c / n, n1 - (n1 - n0) * (r + 1) / n)
                box = (*box, box[0] + (e1 - e0) / n, box[1] + (n1 - n0) / n)
                f.write_bytes(provider.fetch_jpeg(box, px, crs))
            img[r * px : (r + 1) * px, c * px : (c + 1) * px] = np.asarray(
                Image.open(io.BytesIO(f.read_bytes())).convert("RGB")
            )
    land = img.reshape(-1, 3).astype(float)
    land = land[(land.max(1) > 5) & (land.min(1) < 250)]
    gain = float(np.mean(PHOTO_MEAN) / land.mean())  # one gain: the colours stay the photo's
    return np.clip(img * gain, 0, 255).astype(np.uint8)


def smooth_terrain(far: Raster, near: Raster | None, ox: float, oy: float) -> Callable:
    """Heights (x, y) -> z in the stage frame for `vista_normal`: `near` where it reaches and, beyond, the coarse `far`
    by cubic splines (its bilinear facets would show as a weave in the normals)."""
    spline = ndi.spline_filter(np.nan_to_num(far.z), order=3)

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        e, n = x + ox, y + oy
        z = near.sample(e, n) if near else np.full(e.shape, np.nan)
        rest = np.isnan(z)
        at = [(n[rest] - far.y0) / far.dy - 0.5, (e[rest] - far.x0) / far.dx - 0.5]
        z[rest] = ndi.map_coordinates(spline, at, order=3, prefilter=False, mode="nearest")
        return z

    return height


def vista_normal(terrain: Callable, drawn: Mesh, x0: float, y1: float, size: tuple[float, float]) -> np.ndarray:
    """The terrain's normals in the frame of the drawn mesh's own (NORMAL_PX square, (x, y) in -1..1): the relief its
    grid is too coarse for. x along the texture's U (east), y along its V (south), as the builder's tangents.
    `terrain(x, y)`: heights in the stage frame."""
    n = NORMAL_PX
    dx, dy = size[0] / n, size[1] / n
    # two samples a pixel each way: the terrain's own raster may be much finer
    gx, gy = np.meshgrid(x0 + (np.arange(2 * n) + 0.5) * dx / 2, y1 - (np.arange(2 * n) + 0.5) * dy / 2)
    z = terrain(gx.ravel(), gy.ravel()).reshape(n, 2, n, 2).mean((1, 3))
    slope_s, slope_e = np.gradient(z, dy, dx)
    true = np.column_stack([-slope_e.ravel(), slope_s.ravel(), np.ones(n * n)])
    m = drawn.normal(
        np.column_stack([gx.reshape(n, 2, n, 2).mean((1, 3)).ravel(), gy.reshape(n, 2, n, 2).mean((1, 3)).ravel()])
    )
    t = np.array([1.0, 0, 0]) - m * m[:, :1]
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    south = np.cross(t, m)
    out = np.column_stack([(true * t).sum(1), (true * south).sum(1)]) / np.linalg.norm(true, axis=1, keepdims=True)
    return np.where(np.isfinite(out), out, 0.0).reshape(n, n, 2)


def _trees(objects: dict, road: np.ndarray, line: cKDTree, drawn: Mesh, fine: Grid, wood: np.ndarray, coarse: Grid,
           seen: np.ndarray, rng: np.random.Generator) -> list[dict]:  # fmt: skip
    """The woods seen from TREES_FROM to TREES_TO, in the game's trees at their billboards."""
    made: list[dict] = []
    # the mix of species and sizes around: a tree is one of the 40 nearest distant trees the LiDAR found
    have = [(k, o["template"]) for k, o in enumerate(objects["instances"])
            if o["template"].startswith("acrmg_decor_") and objects["templates"][o["template"]]["source"].endswith("(tree)")]  # fmt: skip
    pos = np.array([objects["instances"][k]["transform"]["position"] for k, _ in have])
    step = math.sqrt(1e4 / TREE_DENSITY)
    gx, gy = np.meshgrid(np.arange(road[:, 0].min() - 520, road[:, 0].max() + 520, step),
                         np.arange(road[:, 1].min() - 520, road[:, 1].max() + 520, step))  # fmt: skip
    p = np.column_stack([gx.ravel(), gy.ravel()]) + rng.uniform(-0.45, 0.45, (gx.size, 2)) * step
    dp = line.query(p, workers=-1)[0]
    p = p[(dp > TREES_FROM) & (dp <= TREES_TO)]
    p = p[fine.at(p, wood) & coarse.at(p, ndi.binary_dilation(seen > 0))]
    h = drawn.height(p)
    p, h = p[np.isfinite(h)], h[np.isfinite(h)]
    _, near = cKDTree(np.column_stack([pos[:, 0], -pos[:, 2]])).query(p, k=40, workers=-1)
    pick = near[np.arange(len(p)), rng.integers(0, 40, len(p))]
    for n, k in enumerate(pick):
        src = have[k][1]
        name = src.replace("acrmg_decor_", "acrmg_far_")
        if name not in objects["templates"]:
            objects["templates"][name] = _template(
                objects["templates"][src]["acr_render"]["mesh"], name, forced_lod=FORCED_LOD
            )
        scale = objects["instances"][have[k][0]]["transform"]["scale"]
        scale = (scale[1] if scale else 1.0) * rng.uniform(0.9, 1.1)
        made.append(
            _instance(f"background_tree_{n}", name, *p[n], h[n] - 0.3, rng.uniform(0, 2 * math.pi), scale, scale)
        )
    return made


def _cards(objects: dict, line: cKDTree, drawn: Mesh, fine: Grid, wood: np.ndarray, coarse: Grid, wooded: np.ndarray,
           d: np.ndarray, sight: tuple, rng: np.random.Generator) -> tuple[list[dict], dict]:  # fmt: skip
    """The rows of treeline cards past TREES_TO: along the edges seen of the woods, then on the wooded skylines."""
    seen, crest, c2, s2 = sight
    made: list[dict] = []
    p, a = edge_rows(fine, wood)
    dp = line.query(p, workers=-1)[0]
    keep = (dp > TREES_TO) & (coarse.at(p, seen) > 0)
    order = rng.permutation(np.flatnonzero(keep))
    order = order[thin(p[order], CARD_SPACING)]
    ep, ea = p[order], a[order]
    # wooded crests: two cards a cell, side by side along the skyline
    c, along = crest_line(crest, c2, s2)
    jj, ii = np.nonzero(wooded & c & (d > TREES_TO))
    ang = along[jj, ii]
    cx, cy = coarse.x0 + (ii + 0.5) * coarse.res, coarse.y1 - (jj + 0.5) * coarse.res
    side = np.repeat([-0.25, 0.25], len(jj)) * coarse.res
    ang = np.tile(ang, 2)
    cp = np.column_stack([np.tile(cx, 2) + side * np.cos(ang), np.tile(cy, 2) + side * np.sin(ang)])
    order = rng.permutation(len(cp))
    order = order[thin(cp[order], CARD_SPACING, ep)]
    p, a = np.vstack([ep, cp[order]]), np.r_[ea, ang[order]]
    a = a + np.radians(rng.normal(0, CARD_TURN, len(a)))
    width, height = rng.uniform(*CARD_SIZE, (2, len(a)))
    half = (width / 2)[:, None] * np.column_stack([np.cos(a), np.sin(a)])
    # on the lowest of its middle and ends, so that no corner floats
    h = np.min([drawn.height(p), drawn.height(p + half), drawn.height(p - half)], axis=0) - 0.5
    ok = np.isfinite(h)
    objects["templates"]["acrmg_treeline"] = _template(
        CARD_MESH, "acrmg_treeline", CARD_MATERIAL, cast_shadow=False, hierarchical=False
    )
    for n in np.flatnonzero(ok):
        made.append(_instance(f"background_card_{n}", "acrmg_treeline", *p[n], h[n], a[n], width[n], height[n]))
    return made, {"edges": int(ok[: len(ep)].sum()), "crests": int(ok[len(ep) :].sum())}


def add_background(
    stage: dict,
    ir: Path,
    crs: str,
    woods: Callable,
    terrain: Callable,
    provider,
    cache: Path,
    seed: int = 8,
    layers: tuple[str, ...] = ("photo", "trees", "cards"),
) -> dict:
    """Adds the layers to `stage` (the Stage IR's stage.json, to be written by the caller) and, in its folder `ir`,
    render/vista_photo.dds and render/vista_normal.dds. `woods(bounds, res)`: the woods' mask of projected bounds, north
    up; `terrain(x, y)`: heights in the stage frame (`smooth_terrain`)."""
    ox, oy = stage["coordinates"]["origin"]["easting"], stage["coordinates"]["origin"]["northing"]
    v, tri = read_mesh(ir / "render" / "vista.glb")
    pts = np.column_stack([v[:, 0], -v[:, 2], v[:, 1]])
    (x0, y0), (x1, y1) = pts[:, :2].min(0), pts[:, :2].max(0)
    proj = (x0 + ox, y0 + oy, x1 + ox, y1 + oy)
    report: dict = {"vista_m": [float(x1 - x0), float(y1 - y0)]}
    drawn = Mesh(pts, tri)
    if "photo" in layers:
        report["photo_bytes"] = write_bc1_dds(
            ir / "render" / "vista_photo.dds", vista_photo(provider, proj, crs, cache)
        )
        relief = vista_normal(terrain, drawn, x0, y1, (x1 - x0, y1 - y0))
        report["normal_bytes"] = write_bc5_dds(ir / "render" / "vista_normal.dds", relief)
    if not {"trees", "cards"} & set(layers):
        return report

    road = np.array([[p[0], -p[2]] for p in stage["road_line"]])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(road, axis=0).T))]
    at = np.arange(0, s[-1], 100.0)
    eyes = np.column_stack([np.interp(at, s, road[:, k]) for k in (0, 1)])
    line = cKDTree(road)
    fine, coarse = (Grid(x0, y1, r, (math.floor((y1 - y0) / r), math.floor((x1 - x0) / r))) for r in (10.0, 25.0))
    wood = woods(proj, fine.res)[: fine.shape[0], : fine.shape[1]]
    wood = ndi.binary_opening(ndi.binary_closing(wood))
    lab, n = ndi.label(wood)
    size = ndi.sum(wood, lab, range(1, n + 1)) * fine.res**2 / 1e4
    wood = np.isin(lab, np.flatnonzero(size >= 0.5) + 1)  # woods of half a hectare and up
    at = coarse.centres()
    z = drawn.height(at).reshape(coarse.shape)
    z = np.where(np.isfinite(z), z, np.nanmin(z))
    d = line.query(at, workers=-1)[0].reshape(coarse.shape)
    wooded = fine.at(at, wood).reshape(coarse.shape)
    sight = visibility(coarse, z, wooded, d, eyes, 5200.0)
    rng = np.random.default_rng(seed)
    objects = stage["objects"]
    made: list[dict] = []
    if "trees" in layers:
        made += _trees(objects, road, line, drawn, fine, wood, coarse, sight[0], rng)
        report["trees"] = len(made)
    if "cards" in layers:
        cards, report["cards"] = _cards(objects, line, drawn, fine, wood, coarse, wooded, d, sight, rng)
        made += cards
    objects["instances"] += made
    objects["instances_total"] = objects.get("instances_total", 0) + len(made)
    return report
