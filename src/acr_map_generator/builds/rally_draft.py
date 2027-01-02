"""The rally day for the 3D view as the stage has it now (3 · Props, saved or not), on the ground of its last build: the
pieces the next build would draw, put there by the build's own code (export/rally_objects.py)."""

from __future__ import annotations

import base64
import json
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from ..core.files import beside
from ..export.mesh_ground import MeshGround
from . import view_cache
from .scene3d import ir_roadside

CELL = 8.0  # m: the grid of _Ground

_kept: dict[str, tuple] = {}  # what -> (what it was made from, it): the last stage's
# the page's calls come in threads of their own
_locks = {what: threading.Lock() for what in ("level", "road", "terrain")}


class _Ground(MeshGround):
    """The same heights (MeshGround.height), asked for again and again: a grid of the triangles in each cell is kept, so
    a call looks at those in its points' cells only (the build asks once, for all of them, and goes through the whole
    mesh)."""

    def __init__(self, pos: np.ndarray, prims: dict[str, np.ndarray], origin):
        from scipy.sparse import coo_matrix

        super().__init__(pos, prims, origin)
        self.lo = self.pos[:, [0, 2]].min(0)
        cell = ((self.pos[:, [0, 2]] - self.lo) // CELL).astype(np.int32)
        self.size = cell.max(0) + 1
        ends = []  # the cells its box touches: from and to along x, from and to along z
        for c in cell.T:
            i, j, k = (c[self.tri[:, v]] for v in range(3))
            ends += [np.minimum(np.minimum(i, j), k), np.maximum(np.maximum(i, j), k)]
        x0, x1, z0, z1 = ends
        deep = z1 - z0 + 1
        n = (x1 - x0 + 1) * deep
        tri = np.repeat(np.arange(len(n), dtype=np.int32), n)
        nth = np.arange(len(tri)) - np.repeat(np.cumsum(n) - n, n)
        along, across = np.divmod(nth, deep[tri])
        at = (x0[tri] + along) * int(self.size[1]) + z0[tri] + across
        # sorted by cell, a cell's triangles in the mesh's order
        by = coo_matrix((np.ones(len(at), np.int8), (at, tri)), shape=(int(self.size.prod()), len(n))).tocsr()
        self.start, self.by_cell = by.indptr, by.indices

    def height(self, xy, near) -> np.ndarray:
        p = np.atleast_2d(np.asarray(xy, float))[:, :2]
        q = np.column_stack([p[:, 0] - self.origin[0], self.origin[1] - p[:, 1]])
        near = np.broadcast_to(np.asarray(near, float), len(q))
        out = np.full(len(q), np.nan)
        c = np.floor((q - self.lo) / CELL)
        on = np.flatnonzero(((c >= 0) & (c < self.size)).all(1))
        at = (c[on, 0] * self.size[1] + c[on, 1]).astype(np.int64)
        n = self.start[at + 1] - self.start[at]
        j = np.repeat(on, n)  # each point with every triangle of its cell
        k = self.by_cell[np.arange(len(j)) - np.repeat(np.cumsum(n) - n - self.start[at], n)]
        a, b, d = (self.pos[self.tri[k, i]] for i in range(3))
        u, v, w = b - a, d - a, q[j] - a[:, [0, 2]]
        den = u[:, 0] * v[:, 2] - u[:, 2] * v[:, 0]
        flat = np.abs(den) > 1e-9  # not upright: that has no height
        den = np.where(flat, den, 1.0)
        s = (w[:, 0] * v[:, 2] - w[:, 1] * v[:, 0]) / den
        t = (u[:, 0] * w[:, 1] - u[:, 2] * w[:, 0]) / den
        hit = flat & (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1 + 1e-6)
        j, y = j[hit], (a[:, 1] + s * u[:, 1] + t * v[:, 1])[hit]
        o = np.argsort(-np.abs(y - near[j]), kind="stable")  # the nearest last: it stays
        out[j[o]] = y[o]
        return out


def _keep(what: str, key: tuple, files, make):
    """make(), kept until it is asked for with another key or one of its files is written again: the last stage's ground,
    road and terrain take seconds to read, and each change on the map asks for them."""
    key = (*key, *((f, f.stat().st_mtime_ns if f is not None and f.is_file() else None) for f in files))
    with _locks[what]:
        if what not in _kept or _kept[what][0] != key:
            _kept.pop(what, None)  # let go of the old one first: tens of MB
            _kept[what] = (key, make())
        return _kept[what][1]


def _built_level(path: Path):
    """The origin (E, N) and the ground (_Ground) of a Stage IR (its stage.json)."""
    from ..export.replay_cameras import _glb, _read

    def make():
        origin = view_cache.ir_origin(path)
        gltf, blob = _glb(path.parent / "collision.glb")
        prims = gltf["meshes"][0]["primitives"]
        pos = _read(gltf, blob, prims[0]["attributes"]["POSITION"])
        tris = {str(i): _read(gltf, blob, p["indices"]) for i, p in enumerate(prims)}
        return origin, _Ground(pos, tris, origin)

    return _keep("level", (), [path], make)


def _stage_road(stage):
    """The stage's road as the exports read it (stage_ir._read_road)."""
    from ..core import manifest
    from ..core.route_store import route_file
    from ..export.stage_ir import _read_road

    pkg = stage.config.export.package
    files = [manifest.layer_path(stage.area, "centreline"), route_file(stage.path.parent)]
    files += [
        p for p in [manifest.layer_path(stage.area, "pavements")] if p is not None
    ]  # the edges are at their kerbs
    key = (stage.name, pkg and pkg.road_width, stage.config.roadside.model_dump_json())
    return _keep("road", key, files, lambda: _read_road(stage))


def _terrain(area):
    """raster.load_terrain, its files (the base, some 100 MB, and some hundred fine tiles) opened several at once."""
    from ..core import manifest, raster

    base, fine = (manifest.layer_path(area, k) for k in ("terrain", "terrain_fine"))

    def make():
        files = [base] if base is not None else []
        if fine is not None:
            files += [beside(fine.parent, t["file"]) for t in json.loads(fine.read_text(encoding="utf-8"))["tiles"]]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(raster.open_raster, files))
        return raster.load_terrain(area)

    return _keep("terrain", (), [base, fine], make)


def _glb_url(meshes: dict) -> str:
    """The pieces' meshes (rally_objects.build's) as a .glb in a data: URL: nothing is left on the disk, and the page
    never reads one made for an earlier change."""
    from ..export.gltf import write_glb_meshes

    with tempfile.TemporaryDirectory() as d:
        write_glb_meshes(Path(d) / "rally.glb", meshes)
        data = (Path(d) / "rally.glb").read_bytes()
    return "data:model/gltf-binary;base64," + base64.b64encode(data).decode("ascii")


def rally_scene(stage, drive: str | None = None) -> dict:
    """The stage's rally day (stage: with its Terrain draft) as scene3d.ir_scene's `roadside` has the built one: {"file":
    its meshes, "pieces": {template: [[x, y, z, qx, qy, qz, qw, sx, sy, sz], ...]}}, both empty when there is none;
    drive: a variant's (by name), its own items with those every drive shares. {"exists": False} without a Stage IR to
    stand them on."""
    path = next((p for p in view_cache.ir_paths(stage) if p.exists()), None)
    if path is None:
        return {"exists": False}
    with ThreadPoolExecutor(1) as pool:
        # the first time it takes the longest, most of it outside Python: beside the rest, and the page's other calls
        terrain = pool.submit(_terrain, stage.area)
        from ..export.rally_objects import stage_objects
        from ..export.rally_view import variant
        from ..export.stage_ir import _section
        from ..export.variants import place_variant

        origin, ground = _built_level(path)
        road = _stage_road(stage)
        land = terrain.result()
    sec = _section(stage, road, None, None)
    # without a drive the full stage's list is taken whole: its own items and the shared ones
    drives = [place_variant(stage, road, sec, variant(stage, drive))] if drive else []
    block, meshes, notes, own = stage_objects(stage, road, sec, land, origin, ground, drives)
    rs = ir_roadside({"objects": block or {}}, {"drive_objects": {"instances": own.get(drive, [])}} if drive else {})
    return {
        "exists": True,
        "file": _glb_url(meshes) if rs else None,
        "pieces": rs["pieces"] if rs else {},
        "models": rs["models"] if rs else {},
        "notes": notes,
    }
