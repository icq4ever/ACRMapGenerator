"""What stands right at the road's edge in a built Stage IR: the places where a car that cuts the corner hits something.

Only what stops a car counts: the objects with a collider (guardrails, walls, rocks, trunks, buildings), not the grass and
the small things (`decor`), nor the rally day's on the road (`on_road`, `knock_over`: signs, stakes, tape). Both the
objects and the road's edges are the Stage IR's, so they fit each other also when the stage's line has changed since."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

CLOSE_M = 0.30  # m from the road's edge to the object: nearer is close
LOW_M, HIGH_M = 0.15, 1.5  # m over the road: what ends below or starts above this is not hit
EVERY_M = 0.5  # between the points looked at along an object's foot
CHUNK = 1_000_000  # points looked at a time


def _foot(shape: dict, scale: np.ndarray, mesh: np.ndarray | None) -> np.ndarray:
    """An object's outline as points in its own axes, near enough for one of that scale: a box's and a cylinder's at
    their foot and top, a mesh's vertices."""
    kind, size = shape["kind"], shape["dimensions"]
    if kind == "mesh":
        return np.empty((0, 3)) if mesh is None else mesh
    if kind == "box":
        w, h, n = size["width"] / 2, size["height"] / 2, size["length"] / 2
        across, along = (
            np.linspace(-1, 1, int(np.ceil(2 * v * f / EVERY_M)) + 2) for v, f in ((w, scale[0]), (n, scale[2]))
        )
        ring = np.array([(a, b) for a in across for b in (-1, 1)] + [(a, b) for a in (-1, 1) for b in along]) * [w, n]
    elif kind == "cylinder":
        h, turn = size["height"] / 2, np.linspace(0, 2 * np.pi, 12, endpoint=False)
        ring = size["radius"] * np.column_stack([np.cos(turn), np.sin(turn)])
    else:
        return np.empty((0, 3))
    p = np.vstack([np.column_stack([ring[:, 0], np.full(len(ring), y), ring[:, 1]]) for y in (-h, h)])
    at = shape["transform"]
    return Rotation.from_quat(at["rotation"]).apply(p) + at["position"]


def _meshes(folder: Path, objects: dict) -> dict[str, np.ndarray]:
    """The preview meshes' vertices by template (render/objects.glb): the size of what has no simple collider."""
    from .replay_cameras import _glb, _read

    file = (objects.get("render") or {}).get("file")
    if not file or not (folder / file).exists():
        return {}
    gltf, blob = _glb(folder / file)
    return {
        m["name"]: np.vstack([_read(gltf, blob, p["attributes"]["POSITION"]) for p in m["primitives"]])
        for m in gltf["meshes"]
    }


def close_objects(ir: dict, folder: Path) -> dict[str, np.ndarray] | None:
    """What stands within CLOSE_M of the road's edge in the Stage IR (ir: its stage.json, in folder), as points of the road: at
    (n, 2: easting, northing), ahead (n, 2: the way the road goes there), side (1 left, -1 right) and gap (m from the
    edge; below 0 it stands on the road). None for a Stage IR with no road_line or no objects."""
    objects = ir.get("objects") or {}
    if not ir.get("road_line") or not ir.get("centreline") or not objects.get("instances"):
        return None
    line = np.array(ir["road_line"], float)
    xz = line[:, [0, 2]]
    s = np.linspace(0, ir["total_distance_m"], len(line))
    ahead = np.gradient(xz, axis=0)
    ahead /= np.maximum(np.linalg.norm(ahead, axis=1, keepdims=True), 1e-9)
    left = np.column_stack([ahead[:, 1], -ahead[:, 0]])  # x east, z south
    centre = np.array(ir["centreline"], float)[:, [0, 2]]
    at = [g["distance"] for g in ir["gates"]]
    half = {
        side: np.interp(s, at, np.linalg.norm(np.array([g[k] for g in ir["gates"]], float)[:, [0, 2]] - centre, axis=1))
        for side, k in ((1, "left"), (-1, "right"))
    }
    tree = cKDTree(xz)

    solid = {
        name: [x for b in t.get("bodies", []) for x in b["shapes"]]
        for name, t in objects["templates"].items()
        if not any(t.get(k) for k in ("decor", "on_road", "knock_over", "acr_strip"))
    }
    placed: dict[str, list[dict]] = {}
    for x in objects["instances"]:
        if solid.get(x["template"]):
            placed.setdefault(x["template"], []).append(x["transform"])
    meshes = _meshes(folder, objects) if any(x["kind"] == "mesh" for v in solid.values() for x in v) else {}
    found: list[tuple[np.ndarray, ...]] = []
    for name, transforms in placed.items():
        pos = np.array([t["position"] for t in transforms], float)
        scale = np.array([t.get("scale") or (1, 1, 1) for t in transforms], float)
        turn = np.array([t["rotation"] for t in transforms], float)
        away, k = tree.query(pos[:, [0, 2]])
        road = np.maximum(half[1], half[-1])[k] + CLOSE_M
        for shape in solid[name]:
            foot = _foot(shape, scale.max(0), meshes.get(name))
            if not len(foot):
                continue
            near = np.flatnonzero(away < road + np.linalg.norm(foot, axis=1).max() * scale.max(1))
            for part in np.array_split(near, len(near) * len(foot) // CHUNK + 1):
                if not len(part):
                    continue
                matrix = Rotation.from_quat(turn[part]).as_matrix() * scale[part][:, None]
                p = foot @ matrix.transpose(0, 2, 1) + pos[part][:, None]  # (objects, points, 3)
                n = tree.query(p[..., [0, 2]])[1]
                over = p[..., 1] - line[n, 1]
                hit = np.repeat(((over.max(1) > LOW_M) & (over.min(1) < HIGH_M))[:, None], len(foot), axis=1)
                if shape["kind"] == "mesh":  # not what of it is under the ground or overhead
                    hit &= (over > -LOW_M) & (over < HIGH_M)
                off = ((p[..., [0, 2]] - xz[n]) * left[n]).sum(-1)
                gap = np.abs(off) - np.where(off > 0, half[1][n], half[-1][n])
                hit &= gap < CLOSE_M
                found.append((n[hit], np.where(off > 0, 1, -1)[hit], gap[hit]))
    nearest: dict[tuple[int, int], float] = {}
    for i, side, gap in (
        zip(*(np.concatenate(v).tolist() for v in zip(*found, strict=True)), strict=True) if found else ()
    ):
        nearest[i, side] = min(gap, nearest.get((i, side), np.inf))
    o = ir["coordinates"]["origin"]
    i = np.array([k[0] for k in nearest], int)
    return {
        "at": xz[i] * [1, -1] + [o["easting"], o["northing"]],
        "ahead": ahead[i] * [1, -1],
        "side": np.array([k[1] for k in nearest], int),
        "gap": np.array(list(nearest.values()), float),
    }
