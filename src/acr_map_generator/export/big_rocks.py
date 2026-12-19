"""Big rocks on the rocky slopes ([rock_slopes] big_rocks): outcrops standing out of the rock, and blocks under it.

They are the game's own: the boulders of Monte Carlo's Sisteron stage, 3 to 10 m across here, which the builder reads
from the player's game. Those meshes are shells, open underneath and with a skirt of the ground they stood on, so each
is laid along the slope and sunk until its whole rim is under the ground all round; where the ground is too uneven for
that, or too little of the rock would be left to see, there is none. They are drawn in the rock of their slope (the
builder's `look`) and the car hits their very shape (a collider of kind "mesh"), not a box round it.

Most stand on the faces, the bigger the higher the face, in groups (GROUP_M); some have come down to the foot. Clear of
the road, its verge and ditches, the side roads and the buildings by their whole size, and of the trees' trunks. The
same ones whatever else is built: each is drawn from its place and the seed."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..process.rock_slopes import PATCH, even_noise, on_cores
from .foot_rocks import crowded, walled
from .ir_objects import box, collider, objects_block, quat, template
from .roadside import ROCK_TEMPLATE
from .scenery import _unit

AMOUNT = {"none": 0.0, "few": 0.4, "normal": 1.0, "many": 2.5}
ON_FACES = 0.12  # places tried per m² (in plan) of rock; most do not take the rock tried
AT_FEET = 0.1  # and per m along the foot of the rock
GROUP_M = 25.0  # m: they come in groups about this far apart, none between
REACH_M = 50.0  # m from the road's edge: the terrain mesh is fine enough there to hide the rims (terrain_mesh)
OF_FACE = 0.9  # of the face's length down the slope: a rock's size at most
OUT = (0.5, 3.0)  # m out from the foot of the face to a fallen block's side
REST, STEEPEST = 35.0, 72.0  # degrees: no block comes to rest on steeper ground, none stands out of a steeper face
BURY = 0.1  # m the rim is under the ground at least
SHOWS = (0.4, 0.9)  # at least so much of it stands out of the ground: of the rock's height, and m
ROAD_ROOM = 0.5  # m more clear of the road than the loose rocks
TRUNK = 0.6  # of the rock's radius: no tree's trunk within it
APART = 0.65  # of two rocks' radii together: no closer (they may lean on each other)
CAP = 300  # at most, the nearest to the road
SALT = 9000  # of its random numbers (_unit)
TEMPLATE = "acrmg_big_rock_"  # + the rock's name + "_" + its look
LOD = 2  # of the mesh, drawn and hit: a triangle every 0.2 to 0.4 m
CHORD = 1.5  # m: half a side of the terrain mesh's triangles beside the relief, which cut off what is sharper
CHUNK = 500  # rocks the ground is looked at round together, on a core
SINKS = 4  # times the ground is looked at anew as a rock goes deeper
RINGS, RING = 4, 20  # circles round a rock, and the points on each, where the ground is looked at


@dataclass(frozen=True)
class Rock:
    """One of the game's boulders as measured on its mesh (acr-ref mesh-uv; m, the mesh's own frame, y up): the middle
    of its rim, the way straight out of the plane its rim lies in, how far over that plane the rim reaches and the rock,
    how near the middle the rim comes and how far from it the rock goes; the scales it is used at, and whether it has
    also come down to the foot, as a block."""

    mesh: str
    middle: tuple[float, float, float]
    out: tuple[float, float, float]
    rim: float
    top: float
    reach: tuple[float, float]
    scale: tuple[float, float]
    block: bool = False

    @property
    def radius(self) -> float:
        return self.reach[1]

    @property
    def placed(self) -> dict:
        """The mesh's transform into the template's frame: y straight out of the ground, x down the slope the rock was
        made on, the origin in the middle of its rim."""
        y = np.array(self.out) / np.linalg.norm(self.out)
        x = np.array([y[0], 0.0, y[2]])
        x = x - y * (x @ y)
        x /= np.linalg.norm(x)
        turn = np.vstack([x, y, np.cross(x, y)])
        at = -turn @ np.array(self.middle)
        return {
            "position": np.round(at, 4).tolist(),
            "rotation": np.round(quat(turn), 7).tolist(),
            "scale": None,
            "matrix": None,
        }


_SIS = "/Game/Props/MonteCarloProps/MonSisBoulders/SM_MonSisBoulder"
ROCKS: dict[str, Rock] = {
    "ATrack1208": Rock(_SIS + "ATrack1208", (-52.969, -5.030, -151.820), (-0.239, 0.965, 0.106), 0.10, 2.33, (1.85, 2.23), (0.6, 1.4), True),
    "BTrack1208": Rock(_SIS + "BTrack1208", (100.818, 10.331, 115.894), (-0.300, 0.882, 0.365), 0.22, 1.79, (1.49, 2.48), (0.6, 1.4), True),
    "BTrack1711": Rock(_SIS + "BTrack1711", (27.726, -12.435, -130.280), (-0.187, 0.981, -0.056), 0.30, 2.47, (3.14, 6.82), (0.45, 1.1), True),
    "ATrack1309": Rock(_SIS + "ATrack1309", (-65.218, -13.096, 21.092), (-0.293, 0.955, 0.039), 0.74, 4.38, (3.80, 9.99), (0.3, 0.8)),
    "BTrack1309": Rock(_SIS + "BTrack1309", (-23.072, -8.312, 68.274), (-0.354, 0.931, 0.086), 0.48, 4.31, (4.59, 9.18), (0.3, 0.8)),
}  # fmt: skip


def lie(ground, x, y, near, radius, rim, deepest, upright) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """How the ground lies round points (x, y: n), between near and radius (n) from them: the heights there of the planes
    through it, the ways straight out of them (n, 3: E, N, up) and how far along those a rock goes for what is up to rim
    (n) over the plane to be BURY under the ground at RINGS x RING points (NaN: none of the ground, or no such depth).
    Not looked at further, and of no use: where that is under deepest (n), or the way out's up under upright (n)."""
    turn = np.arange(RING) * 2 * np.pi / RING
    ca, sa = np.cos(turn), np.sin(turn)

    def plane(px, py):
        """The plane fitted to the ground at each rock's points (n, m: m from the middle), NaN where there is none."""
        z = ground.sample(x[:, None] + px, y[:, None] + py)
        a = np.stack([np.ones_like(px), px, py], axis=2)
        bad = ~np.isfinite(z).all(axis=1) | ~px.any(axis=1)  # (all in the middle: no plane before)
        square = np.einsum("nmi,nmj->nij", a, a)
        square[bad] = np.eye(3)
        k = np.linalg.solve(square, np.einsum("nmi,nm->ni", a, np.nan_to_num(z))[..., None])[..., 0]
        k[bad] = np.nan
        return k, z

    def rounds(k, r):
        """Points on the plane k round each rock, r (n) from its middle: in plan (n, RING)."""
        steep = np.hypot(k[:, 1], k[:, 2])
        east, north = (np.divide(k[:, i], steep, out=np.zeros_like(steep), where=steep > 1e-9) for i in (1, 2))
        east[steep <= 1e-9] = 1.0
        up = (r / np.sqrt(1 + steep**2))[:, None] * ca  # shorter in plan the way the plane climbs
        side = r[:, None] * sa
        return up * east[:, None] - side * north[:, None], up * north[:, None] + side * east[:, None]

    flat = np.zeros((len(x), 3))
    k, _ = plane(*rounds(flat, 0.6 * radius))
    for _ in range(2):  # the plane found in plan is a little off on a steep face: its points again, along it
        px, py = (
            np.hstack(p)
            for p in zip(*(rounds(k, near + (radius - near) * i / (RINGS - 1)) for i in range(RINGS)), strict=True)
        )
        px, py = np.nan_to_num(px), np.nan_to_num(py)
        k, z = plane(px, py)
    up = 1 / np.sqrt(1 + k[:, 1] ** 2 + k[:, 2] ** 2)
    out = np.column_stack([-k[:, 1], -k[:, 2], np.ones(len(k))]) * up[:, None]
    flat = k[:, :1] + k[:, 1:2] * px + k[:, 2:] * py
    sink, shows = -BURY - rim, np.full(len(x), np.nan)
    i = np.flatnonzero((up >= upright) & (sink >= deepest))  # those still to look at
    for _ in range(SINKS):  # looked at where the rim comes to lie: at a slope's top that is in under the level ground
        if not len(i):
            break
        e, n, h = (
            a[i] + ((sink + rim) * o)[i, None]
            for a, o in zip((x[:, None] + px, y[:, None] + py, flat), out.T, strict=True)
        )
        z = ground.sample(e, n)
        sides = [ground.sample(e + dx, n + dy) for dx, dy in ((CHORD, 0), (0, CHORD), (-CHORD, 0), (0, -CHORD))]
        z = np.minimum(z, np.minimum(sides[0] + sides[2], sides[1] + sides[3]) / 2)
        shows[i] = -((z - h).min(axis=1) * up[i])  # (how far it is out of the ground)
        i = i[shows[i] > -BURY]
        sink[i] -= shows[i] + BURY
        i = i[sink[i] >= deepest[i]]  # (it only goes deeper)
    return k[:, 0], out, np.where(shows <= 0, sink, np.nan)


def _tries(rock, seed: int) -> dict[str, np.ndarray]:
    """The places tried, an array each: x, y, which rock (index of ROCKS), scale, limited by the face's height."""
    amount, names = AMOUNT[rock.cfg.big_rocks], list(ROCKS)
    blocks = np.array([i for i, n in enumerate(names) if ROCKS[n].block])
    least, most = np.array([r.scale for r in ROCKS.values()]).T
    radius = np.array([r.radius for r in ROCKS.values()])

    def some(x, y, height, edge_m, chance, of, salt):
        """Those of the places that are tried, with their rock."""
        near = edge_m <= REACH_M
        u = [_unit(x[near], y[near], salt + k) for k in range(3)]
        k = PATCH[0][0] / GROUP_M
        group = even_noise(x[near] * k, y[near] * k, seed + SALT)
        keep = u[0] < chance * amount * np.clip(4 * group - 1.5, 0.0, 2.0)  # (1 on average)
        x, y, height, pick, size = (a[keep] for a in (x[near], y[near], height[near], u[1], u[2]))
        which = of[np.minimum((pick * len(of)).astype(int), len(of) - 1)]
        top = np.minimum(most[which], OF_FACE * height / np.sin(np.radians(rock.cfg.min_slope_deg)) / 2 / radius[which])
        return near, keep, x, y, which, np.where(top < least[which], 0.0, least[which] + size * (top - least[which]))

    parts = []
    for key, f in rock.faces.items():
        on = rock.says[key]
        if on is None:
            continue
        x, y = f.points()
        k = np.flatnonzero(on[f.row, f.col] == 2)
        chance = ON_FACES * f.res**2
        parts.append(some(x[k], y[k], f.height[k], f.edge_m[k], chance, np.arange(len(names)), SALT + 16 * seed)[2:])
    x, y, east, north, height, edge_m = rock.feet().T
    near, keep, x, y, which, scale = some(x, y, height, edge_m, AT_FEET * 0.5, blocks, SALT + 16 * seed + 3)
    out = radius[which] * scale + OUT[0] + (OUT[1] - OUT[0]) * _unit(x, y, SALT + 16 * seed + 6)
    parts.append((x + out * east[near][keep], y + out * north[near][keep], which, scale))
    x, y, which, scale = (np.concatenate(p) for p in zip(*parts, strict=True))
    foot = np.arange(len(x)) >= len(x) - len(parts[-1][0])
    k = scale > 0
    return {"x": x[k], "y": y[k], "which": which[k], "scale": scale[k], "foot": foot[k]}


def _apart(x, y, radius, order) -> np.ndarray:
    """The rocks kept, taken in order, each clear of those before it (APART)."""
    from scipy.spatial import cKDTree

    near = cKDTree(np.column_stack([x, y])).query_pairs(2 * APART * radius.max(), output_type="ndarray")
    far = np.hypot(x[near[:, 0]] - x[near[:, 1]], y[near[:, 0]] - y[near[:, 1]])
    near = near[far < APART * (radius[near[:, 0]] + radius[near[:, 1]])]
    others: dict[int, list[int]] = {}
    for a, b in near.tolist():
        others.setdefault(a, []).append(b)
        others.setdefault(b, []).append(a)
    kept = np.zeros(len(x), bool)
    for i in order.tolist():
        kept[i] = not any(kept[j] for j in others.get(i, ()))
    return kept


def place(rock, ground, along: tuple[float, float], plan=None, aside=None) -> dict[str, np.ndarray]:
    """The big rocks, an array each: x, y (working CRS), z (the middle of the rim, in the ground), out (n, 3: the way
    straight out of the ground there: E, N, up), which (index of ROCKS), scale and u (a random number, for its turn).
    rock: the stage's RockGround; ground, along, plan, aside: as foot_rocks.place's."""
    none = {k: np.empty((0, 3) if k == "out" else 0) for k in ("x", "y", "z", "out", "which", "scale", "u")}
    if not AMOUNT[rock.cfg.big_rocks] or not rock.faces:
        return none
    seed, slopes = rock.cfg.seed, rock.slopes
    t = _tries(rock, seed)
    if not len(t["x"]):
        return none
    rim, top, near, radius = np.array([(r.rim, r.top, *r.reach) for r in ROCKS.values()])[t["which"]].T * t["scale"]
    x, y = t["x"], t["y"]
    edge_m, m, side = slopes.edge(np.column_stack([x, y]), with_along=True, with_side=True)
    ok = (m >= along[0]) & (m <= along[1])
    ok &= slopes.free(x, y, edge_m, np.hypot(radius, top) + ROAD_ROOM)  # however it leans
    ok &= ~walled(plan, edge_m - radius, m, side) & ~crowded(aside, x, y, radius)
    ok[ok] = ~slopes.trunk(x[ok], y[ok], TRUNK * radius[ok])
    k = np.flatnonzero(ok)
    deepest = np.maximum(SHOWS[0] * top, SHOWS[1]) - top
    upright = np.cos(np.radians(np.where(t["foot"], REST, STEEPEST)))
    parts = on_cores(
        lambda p: lie(ground, *(a[p] for a in (x, y, near, radius, rim, deepest, upright))),
        np.array_split(k, len(k) // CHUNK + 1),
    )
    z, out, sink = (np.concatenate(p) for p in zip(*parts, strict=True))
    fits = (sink >= deepest[k]) & (out[:, 2] >= upright[k])  # (NaN, no ground somewhere round it: no)
    k, z, out, sink = k[fits], z[fits], out[fits], sink[fits]
    if not len(k):
        return none
    u = _unit(x[k], y[k], SALT + 16 * seed + 7)
    kept = np.flatnonzero(
        _apart(x[k], y[k], radius[k], np.argsort(-radius[k] * (0.5 + u), kind="stable"))
    )  # the big ones first, mostly
    kept = kept[np.argsort(edge_m[k[kept]], kind="stable")][:CAP]
    k, z, out, sink = k[kept], z[kept], out[kept], sink[kept]
    return {
        "x": x[k] + sink * out[:, 0],
        "y": y[k] + sink * out[:, 1],
        "z": z + sink * out[:, 2],
        "out": out,
        "which": t["which"][k],
        "scale": t["scale"][k],
        "u": _unit(x[k], y[k], SALT + 16 * seed + 8),
    }


def _turn(out: np.ndarray, down: np.ndarray) -> np.ndarray:
    """A template's axes in the IR's frame (x east, y up, z south) as columns: y straight out of the ground, x the way
    down it turned `down` rad about that."""
    y = np.array([out[0], out[2], -out[1]])
    x = np.array([y[0], 0.0, y[2]]) if y[1] < 1 - 1e-9 else np.array([1.0, 0.0, 0.0])
    x = x - y * (x @ y)
    x /= np.linalg.norm(x)
    x = x * np.cos(down) + np.cross(y, x) * np.sin(down)
    return np.column_stack([x, y, np.cross(x, y)])


def _template(name: str, look: str) -> dict:
    """A rock's template: the game's mesh in the ground look `look` (the builder's acr_render), and its collider, the
    same mesh."""
    r, tpl = ROCKS[name], TEMPLATE + f"{name}_{look}"
    game = {"mesh": r.mesh, "material": None, "look": look, "lod": LOD, "transform": r.placed}
    return template(tpl, "acr-map-generator rocky slopes", [mesh_collider(tpl, r.mesh, r.placed)], game)


def mesh_collider(name: str, mesh: str, transform: dict) -> dict:
    """A collider in the shape of one of the game's meshes (the builder's shape of kind "mesh")."""
    shape = collider(name, "mesh", {}, (0.0, 0.0, 0.0), "sStone", "PM_WallRock")
    return {**shape, "transform": transform, "acr_mesh": {"mesh": mesh, "lod": LOD}}


def boulders_as_meshes(objects: dict | None) -> None:
    """The roadside's and the loose boulders (roadside.ROCKS) hit as they look too: their own mesh for a collider in
    place of the box round it, whose corners stand clear of the stone."""
    for name, tpl in (objects or {}).get("templates", {}).items():
        if name.startswith(ROCK_TEMPLATE):
            game = tpl["acr_render"]
            tpl["bodies"][0]["shapes"] = [mesh_collider(name, game["mesh"], game["transform"])]


def build_objects(rock, ground, along, plan, origin: tuple[float, float], aside=None):
    """The IR `objects` block of the big rocks (None without any) and their stand-ins for the previews, as
    foot_rocks.build_objects."""
    p = place(rock, ground, along, plan, aside)
    n = len(p["x"])
    if not n:
        return None, {}
    names = list(ROCKS)
    looks = [m.removeprefix("ground_") for m in rock.materials(p["x"], p["y"])]  # (the builder's names of them)
    templates, meshes, instances = {}, {}, []
    for i, look in enumerate(looks):
        name = names[p["which"][i]]
        r, tpl = ROCKS[name], TEMPLATE + f"{name}_{look}"
        if tpl not in templates:
            templates[tpl] = _template(name, look)
            side = r.radius * 0.6
            meshes[tpl] = (*box(-side, side, 0.0, r.top, -side, side), "rockface_rock")
        # a rock made on a slope keeps its way down it, one made on nearly level ground turns any way
        free = np.pi if r.out[1] > np.cos(np.radians(16)) else np.radians(25)
        turn = _turn(p["out"][i], (2 * p["u"][i] - 1) * free)
        position = [round(p["x"][i] - origin[0], 3), round(p["z"][i], 3), round(origin[1] - p["y"][i], 3)]
        transform = {
            "position": [float(v) for v in position],
            "rotation": np.round(quat(turn), 6).tolist(),
            "scale": [round(float(p["scale"][i]), 4)] * 3,
            "matrix": None,
        }
        instances.append({"id": f"big_rock_{i}", "template": tpl, "kind": "basic", "tag": None, "transform": transform})
    print(f"  big rocks on the rocky slopes: {n}")
    return objects_block("rocky slopes (big rocks, not surveyed)", templates, instances, meshes), meshes
