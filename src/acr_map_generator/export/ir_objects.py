"""What the Stage IR's objects are made of (docs/stage-ir.md "objects"), for the roadside and the scenery alike:
rotations as quaternions, a template with one static body and its colliders, a reference to one of the game's meshes
(the builder's acr_render), and boxes for the preview meshes. IR frame: x east, y up, z south."""

from __future__ import annotations

import numpy as np


def quat(m: np.ndarray) -> list[float]:
    """Unit quaternion [x, y, z, w] of a rotation matrix whose columns are the rotated axes."""
    t = np.trace(m)
    if t > 0:
        k = 0.5 / np.sqrt(t + 1.0)
        q = [(m[2, 1] - m[1, 2]) * k, (m[0, 2] - m[2, 0]) * k, (m[1, 0] - m[0, 1]) * k, 0.25 / k]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        k = 2.0 * np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        q = [0.25 * k, (m[0, 1] + m[1, 0]) / k, (m[0, 2] + m[2, 0]) / k, (m[2, 1] - m[1, 2]) / k]
    elif m[1, 1] > m[2, 2]:
        k = 2.0 * np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        q = [(m[0, 1] + m[1, 0]) / k, 0.25 * k, (m[1, 2] + m[2, 1]) / k, (m[0, 2] - m[2, 0]) / k]
    else:
        k = 2.0 * np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
        q = [(m[0, 2] + m[2, 0]) / k, (m[1, 2] + m[2, 1]) / k, 0.25 * k, (m[1, 0] - m[0, 1]) / k]
    q = np.array(q)
    return (q / np.linalg.norm(q)).tolist()


def yaw_quat(yaw: float) -> list[float]:
    """IR (x east, y up, z south): template x turned `yaw` rad from east towards north."""
    x = np.array([np.cos(yaw), 0.0, -np.sin(yaw)])
    y = np.array([0.0, 1.0, 0.0])
    return np.round(quat(np.column_stack([x, y, np.cross(x, y)])), 6).tolist()


def yaw_quats(yaw: np.ndarray) -> np.ndarray:
    """yaw_quat for many yaws at once ((n, 4)): quat's two branches a turn about the vertical takes, same steps."""
    yaw = np.asarray(yaw, float)
    c, s = np.cos(yaw), np.sin(yaw)
    t = c + 1.0 + c  # the matrix's trace
    y, w = np.empty_like(c), np.empty_like(c)
    a = t > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        k = 0.5 / np.sqrt(t + 1.0)
        y[a], w[a] = ((s + s) * k)[a], (0.25 / k)[a]
        k = 2.0 * np.sqrt(1.0 + 1.0 - c - c)
        y[~a], w[~a] = (0.25 * k)[~a], ((s + s) / k)[~a]
    n = np.sqrt(y * y + w * w)
    q = np.zeros((len(yaw), 4))
    q[:, 1], q[:, 3] = y / n, w / n
    return np.round(q, 6) + 0.0  # + 0.0: no -0.0


def game_mesh(path: str, lod: int = 0, position=(0.0, 0.0, 0.0)) -> dict:
    """One of the game's meshes drawn for a template (acr_render), moved by position in the template's frame."""
    return {
        "mesh": path,
        "material": None,
        "lod": lod,
        "transform": {"position": list(position), "rotation": [0.0, 0.0, 0.0, 1.0], "scale": None, "matrix": None},
    }


def collider(name: str, kind: str, dims: dict, centre, shape_class: str, wall: str | None) -> dict:
    """A template's collider: kind "box" (dims width, height, length) or "cylinder" (radius, height), centred at
    centre in the template's frame; shape_class the physics surface, wall the wall material (acr_wall)."""
    return {
        "id": f"{name}_col",
        "kind": kind,
        "dimensions": {**dims, "shell": 0.0},
        "transform": {"position": list(centre), "rotation": [0, 0, 0, 1], "scale": None, "matrix": None},
        "shape_class": shape_class,
        "dr2_material": None,
        "acr_wall": wall,
        "breaks_on_impulse": None,
        "mesh_file": None,
    }


def template(name: str, source: str, shapes: list[dict], game: dict | None = None, decor: bool = False) -> dict:
    """An object template: one static body with these colliders; game: the game's mesh to draw it with; decor: drawn
    and driven through (no collider; the builder's fork extension)."""
    return {
        **({"acr_render": game} if game else {}),
        **({"decor": True} if decor else {}),
        "source": source,
        "renderables": [name],
        "inactive_subentities": 0,
        "constraints": 0,
        "bodies": [{"sub_entity": name, "static": True, "renderable": name, "shapes": shapes}],
    }


def objects_block(producer: str, templates: dict, instances: list[dict], meshes: dict) -> dict:
    """An IR `objects` block of these templates and instances; meshes: their stand-ins for the previews, template ->
    (positions, normals, triangles, material)."""
    return {
        "sources": {"producer": f"acr-map-generator {producer}"},
        "corridor_m": None,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "render": {
            "file": "render/objects.glb",
            "materials": None,
            "prototypes": len(meshes),
            "triangles": int(sum(len(m[2]) for m in meshes.values())),
        },
        "templates": templates,
        "instances": instances,
    }


def box(x0, x1, y0, y1, z0, z1, bottom: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Axis-aligned box as flat-shaded triangles, outward normals, counter-clockwise from outside."""
    faces = [  # (normal, four corners counter-clockwise seen from outside)
        ((1, 0, 0), [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]),
        ((-1, 0, 0), [(x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (x0, y0, z0)]),
        ((0, 1, 0), [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)]),
        ((0, 0, 1), [(x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (x0, y0, z1)]),
        ((0, 0, -1), [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)]),
    ]
    if bottom:
        faces.append(((0, -1, 0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]))
    return quads(faces)


def quads(faces) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A mesh of [(normal, its four corners), ...]."""
    return quad_mesh(np.array([n for n, _ in faces], float), np.array([q for _, q in faces], float))


def quad_mesh(n: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(positions, normals, triangles) of k quads: their normals (k, 3) and corners (k, 4, 3)."""
    pos, nrm = q.reshape(-1, 3), np.repeat(n, 4, axis=0)
    tri = (4 * np.arange(len(q), dtype=np.int64)[:, None, None] + np.array([[0, 1, 2], [0, 2, 3]])).reshape(-1, 3)
    # make every triangle wind counter-clockwise around its stated normal
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    flip = (np.cross(b - a, c - a) * nrm[tri[:, 0]]).sum(axis=1) < 0
    tri[flip] = tri[flip][:, [0, 2, 1]]
    return pos, nrm, tri


def unique_ids(instances: list[dict]) -> list[dict]:
    """The instances with each id made unique: a repeated one gets "-2", "-3", ... in the order met; the others are
    left as they are. The builder keys the instances by id (stage-check fails on a repeat), and two runs of one kind on
    one side that start in the same metre (overlapping, or both just before the line's start) name their pieces alike."""
    seen: set[str] = set()
    for inst in instances:
        base = new = inst["id"]
        n = 1
        while new in seen:
            n += 1
            new = f"{base}-{n}"
        inst["id"] = new
        seen.add(new)
    return instances
