"""The open space under a bridge (export/bridge_gap.py) in the terrain mesh, on made-up ground."""

from pathlib import Path

import numpy as np
import pytest

from acr_map_generator.builds.ground_look import code_looks
from acr_map_generator.core.curve import arc_length
from acr_map_generator.core.stage import RoadsideConfig
from acr_map_generator.core.surfaces import OTHER_MESH_MATERIALS
from acr_map_generator.export import rally_objects, roadside
from acr_map_generator.export.bridge_gap import THICK
from acr_map_generator.export.mesh_ground import MeshGround
from acr_map_generator.export.rally import Track
from acr_map_generator.export.terrain_mesh import VERGE, ZONES_LIGHT, Frame, PavedGround, PavementProfile, build_tiles

HALF, ROAD = 3.0, 50.0
S = np.arange(0.0, 601.0, 2.0)


class Ground:
    bounds, res = (-420.0, -180.0, 420.0, 340.0), 0.5

    def __init__(self, z):
        self.z = z

    def sample(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(self.z(x, y), float)


def valley(depth):
    """Flat at the road's height, `depth` m lower between E -60 and 60, its sides 45 degrees."""
    return lambda e, n: ROAD - np.clip(60.0 + depth - np.abs(e) - depth, 0.0, depth)


def build(ground, bend=0.0, bridges=None, paved=lambda g: g, **kw):
    e = S - 300.0
    cl = np.column_stack([e, 80.0 + bend * e**2])
    s = arc_length(cl)
    if bridges is None:
        bridges = [tuple(np.interp([-60.0, 60.0], e, s))]
    z_corr = ROAD - Ground(ground).sample(*cl.T)
    return cl, build_tiles(paved(Ground(ground)), Frame(0.0, 0.0), cl * [1, -1], HALF, "asphalt", z_corr=z_corr,
                           road_z=np.full(len(cl), ROAD), crossfall=np.zeros(len(cl)), verbose=False,
                           zones=ZONES_LIGHT, bridges=list(bridges), **kw)  # fmt: skip


def together(tiles, *names):
    """The tiles as one: points, triangles (of these materials, or all), a point per place."""
    pos, tri, o = [], [], 0
    for t in tiles:
        pos.append(t.positions)
        tri += [m + o for k, m in t.materials.items() if len(m) and (not names or k in names)]
        o += len(t.positions)
    pos, inv = np.unique(np.round(np.vstack(pos), 4), axis=0, return_inverse=True)
    return pos, inv.ravel()[np.vstack(tri)]


def heights(tiles, xy, near, *names):
    pos, tri = together(tiles, *names)
    return MeshGround(pos[:, [0, 2, 1]], {"all": tri}, (0.0, 0.0)).height(xy, near)


@pytest.mark.parametrize("bend", [0.0, 0.0015])
def test_the_river_is_under_the_deck(bend):
    cl, tiles = build(valley(12), bend)
    mid = cl[np.abs(cl[:, 0]) < 40]
    assert np.allclose(heights(tiles, mid, 60.0), ROAD, atol=0.01)
    assert np.allclose(heights(tiles, mid, ROAD - THICK - 0.1), ROAD - THICK, atol=0.01)
    assert np.allclose(heights(tiles, mid, 30.0), ROAD - 12, atol=0.01)
    assert np.allclose(heights(tiles, mid, 30.0, "terrain"), ROAD - 12, atol=0.01)
    past = mid + [0.0, HALF + VERGE + 1.6]
    assert np.allclose(heights(tiles, past, 60.0), ROAD - 12, atol=0.01)


@pytest.mark.parametrize("bend", [0.0, 0.0015])
def test_the_mesh_has_no_hole_and_the_deck_is_closed(bend):
    _, tiles = build(valley(12), bend)
    for names in ((), ("terrain", "verge", "road_asphalt")):
        pos, tri = together(tiles, *names)
        ed, n = np.unique(np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1), axis=0,
                          return_counts=True)  # fmt: skip
        p = pos[ed[n == 1]]
        lo, hi = pos.min(axis=0)[:2], pos.max(axis=0)[:2]
        border = ((p[:, :, :2] == lo).all(axis=1) | (p[:, :, :2] == hi).all(axis=1)).any(axis=1)
        if not names:
            assert border.all()
        else:  # without the slab, only the deck's own top has open sides
            assert np.allclose(p[~border][:, :, 2], ROAD, atol=0.01)


def test_the_slab_faces_out():
    cl, tiles = build(valley(12))
    pos, tri = together(tiles, "bridge")
    a, b, c = (pos[tri[:, k]] for k in range(3))
    n = np.cross(b - a, c - a)
    top = np.vstack([t.positions[m] for t in tiles for m in [t.materials.get("road_asphalt", [])] if len(m)])
    up = np.sign(np.cross(top[:, 1] - top[:, 0], top[:, 2] - top[:, 0])[:, 2].mean())
    n *= up
    flat = np.abs(n[:, 2]) > 1e-6
    assert flat.any() and (n[flat, 2] < 0).all()
    mid = (a + b + c) / 3
    side = ~flat & (np.abs(n[:, 1]) > np.abs(n[:, 0]))
    assert side.any() and (n[side, 1] * (mid[side, 1] + 80.0) > 0).all()


def test_a_culvert_and_a_road_without_a_bridge_stay_closed():
    for ground, bridges in ((valley(1.5), None), (valley(12), ())):
        cl, tiles = build(ground, bridges=bridges)
        assert not any("bridge" in t.materials for t in tiles)
        assert np.allclose(heights(tiles, cl[np.abs(cl[:, 0]) < 40], 30.0), ROAD, atol=0.01)


def test_an_island_carries_the_road():
    ground = lambda e, n: np.where(np.abs(e) < 15, ROAD - 0.5, valley(12)(e, n))  # noqa: E731
    cl, tiles = build(ground)
    assert np.allclose(heights(tiles, cl[np.abs(cl[:, 0]) < 10], 30.0), ROAD, atol=0.01)
    assert np.allclose(heights(tiles, cl[np.abs(np.abs(cl[:, 0]) - 30) < 8], 30.0), ROAD - 12, atol=0.01)


def test_uneven_ground_below_does_not_tilt_the_verges():
    ground = lambda e, n: valley(12)(e, n) + np.where(np.abs(e) < 50, 0.8 * np.clip(n - 80.0, -6, 6), 0.0)  # noqa: E731
    cl, tiles = build(ground)
    mid = cl[np.abs(cl[:, 0]) < 40]
    for side in (-1, 1):
        assert np.allclose(heights(tiles, mid + [0.0, side * (HALF + 1.2)], 60.0), ROAD, atol=0.01)


def test_a_place_too_short_to_open_keeps_its_verges():
    ground = lambda e, n: ROAD + 0.3 * (n - 80.0) - np.where(np.abs(e) < 2, 12.0, 0.0)  # noqa: E731
    cl, opened = build(ground)
    _, closed = build(ground, bridges=())
    assert not any("bridge" in t.materials for t in opened)
    for off in (0.0, HALF + 0.6, HALF + 1.2, -HALF - 0.6, -HALF - 1.2):
        at = cl[np.abs(cl[:, 0]) < 20] + [0.0, off]
        assert np.allclose(heights(opened, at, ROAD), heights(closed, at, ROAD), atol=0.001)


def bridge(depth=12, bend=0.0):
    """The road over a valley (E, N, height), its half widths, its crossfall, the ground and the mesh as built."""
    cl, tiles = build(valley(depth), bend)
    pos, tri = together(tiles)
    mesh = MeshGround(pos[:, [0, 2, 1]], {"all": tri}, (0.0, 0.0))
    half = np.full(len(cl), HALF)
    return np.column_stack([cl, np.full(len(cl), ROAD)]), (half, half), np.zeros(len(cl)), Ground(valley(depth)), mesh


@pytest.mark.parametrize("bend", [0.0, 0.0015])
@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize(
    "kind, offset", [("crowd_barrier_line", 1.0), ("crowd_barrier_line", None), ("wire_fence", None), ("wire_fence", 4)]
)
def test_a_barrier_beside_the_road_is_on_the_deck(kind, offset, side, bend):
    cl, hw, cf, ground, mesh = bridge(bend=bend)
    mid = arc_length(cl)[np.abs(cl[:, 0]) < 40]
    run = {"kind": kind, "side": side, "from_m": mid[0], "to_m": mid[-1]} | ({"offset_m": offset} if offset else {})
    plan = roadside.plan_roadside(ground, cl, hw, cf, RoadsideConfig(enabled=True), runs=[run], rule_kinds=set())
    obj, _, _ = roadside.build_objects(plan, ground, cl, hw, cf, (0.0, 0.0), 0.0, arc_length(cl)[-1], built=mesh)
    z = np.array([i["transform"]["position"][1] for i in obj["instances"]]) + roadside.LINE_PROPS[kind].sink
    assert len(z) > 20 and np.allclose(z, ROAD - 12 if offset == 4 else ROAD, atol=0.02)


def test_what_stands_by_the_road_is_on_the_deck_and_level():
    cl, hw, cf, ground, mesh = bridge()
    track = Track(cl, hw, cf, ground)
    stand = rally_objects.stand_on(track, mesh)
    at = lambda off: np.array([[0.0, 80.0 + HALF + off], [10.0, 80.0 - HALF - off]])  # noqa: E731
    for off in (-1.0, 0.05, 0.5, 1.4, VERGE, VERGE + 0.3):
        assert np.allclose(stand(at(off)), ROAD, atol=0.01), off
    assert np.allclose(stand(at(3.0)), ROAD - 12, atol=0.01)
    assert np.allclose(rally_objects.stand_on(track, None)(at(1.0)), ROAD - 12)
    objs = [{"kind": k, "xy": tuple(at(1.2)[0]), "heading": 0.0} for k in ("radio_point", "hay_bale")]
    block, _ = rally_objects.build(objs, track, (0.0, 0.0), stand=stand)
    for i in block["instances"]:
        assert i["transform"]["position"][1] == pytest.approx(ROAD, abs=0.01)
        assert np.allclose(np.array(i["transform"]["rotation"])[[0, 2]], 0, atol=1e-6)


def test_the_deck_is_concrete_in_the_game_and_in_the_3d_view():
    code, material = OTHER_MESH_MATERIALS["bridge"]
    assert material == "PM_SurfaceConcrete"
    colours = code_looks()
    assert colours[code] == colours["DitchConcrete"]
    visuals = (Path(__file__).parents[1] / "builder" / "config" / "visuals.toml").read_text(encoding="utf-8")
    assert f'ground_look_{code} = "concrete"' in visuals


@pytest.mark.parametrize("width", [1.0, 1.7, 2.5])
def test_a_pavement_on_the_deck_leaves_the_space_below_open(width):
    s = arc_length(np.column_stack([S - 300.0, np.full(len(S), 80.0)]))
    side = PavementProfile(s, *(np.full(len(s), v) for v in (0.12, 0.12, width)), ((0.0, 600.0, "pavement"),))
    cl = np.column_stack([S - 300.0, np.full(len(S), 80.0), np.full(len(S), ROAD)])
    hw = (np.full(len(S), HALF),) * 2
    _, tiles = build(valley(12), pavement=(side, side), paved=lambda g: PavedGround(g, cl, hw, 0.0, (side, side)))
    mid = cl[np.abs(cl[:, 0]) < 40, :2]
    assert np.allclose(heights(tiles, mid, 30.0), ROAD - 12, atol=0.01)
    for sign in (-1, 1):
        across = lambda o: mid + [0.0, sign * (HALF + o)]  # noqa: B023, E731
        back = width - 0.05
        assert np.allclose(heights(tiles, across(back), 60.0), ROAD + side.height(300.0, back), atol=0.01)
        assert np.allclose(heights(tiles, across(back), 30.0), ROAD - 12, atol=0.01)
        assert np.allclose(heights(tiles, across(max(width, VERGE) + 0.7), 60.0), ROAD - 12, atol=0.01)
