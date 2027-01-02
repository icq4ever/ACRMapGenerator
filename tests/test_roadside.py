"""Procedural roadside (export/roadside.py) and the verge profile it gives the terrain mesh, on synthetic terrain."""

import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from scipy.spatial import cKDTree

from acr_map_generator.core.raster import Raster
from acr_map_generator.core.stage import RoadsideConfig
from acr_map_generator.export import roadside as rs
from acr_map_generator.export.gltf import write_glb_meshes
from acr_map_generator.export.terrain_mesh import (
    DITCH_RISE,
    GRADE_SLOPE,
    VERGE_MID,
    ZONES_LIGHT,
    Frame,
    HeldGround,
    RoadLines,
    VergeProfile,
    build_tiles,
    verge_height,
)

OX, OY, HW, Z0 = 500_000.0, 4_500_000.0, 3.0, 100.0


class Terrain:
    """A straight road running east along N = OY at height Z0: on its left (north) the ground rises 1:1 from the edge
    (a cut), on its right (south) it falls 1:1 (a fill); `cliff` makes the left cut a 70 degree face 1.5 m out."""

    def __init__(self, cliff: bool = False):
        self.cliff = cliff

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        d = n - OY
        left = np.maximum(0.0, d - HW)
        if self.cliff:
            left = np.where(d - HW > 1.5, 0.4 + (d - HW - 1.5) * np.tan(np.radians(70)), left * 0.4 / 1.5)
        right = -np.maximum(0.0, -d - HW)
        return Z0 + np.where(d >= 0, left, right) + 0 * e


class Bank:
    """The road of Terrain with a low bank on its left (north) instead of the cut, as the terrain model draws a field's
    edge spilling towards the road: 0.8 m above the edge 1.5 m out, then rising 1:3; the right falls 1:1 (a fill)."""

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        o = n - OY - HW  # m beyond the left edge
        left = np.where(o > 0, np.minimum(o, 1.5) * 0.8 / 1.5 + np.maximum(o - 1.5, 0.0) / 3, 0.0)
        right = -np.maximum(0.0, OY - n - HW)
        return Z0 + np.where(n >= OY, left, right) + 0 * e


def road(length: float = 400.0):
    x = np.arange(0.0, length + 1e-9, 2.0)
    cl = np.column_stack([OX + x, np.full(len(x), OY), np.full(len(x), Z0)])
    return cl, np.full(len(x), HW), np.zeros(len(x))


def test_clean_closes_gaps_and_drops_short_runs():
    m = np.zeros(40, bool)
    m[2:10] = True  # 16 m
    m[12:20] = True  # gap of 2 samples (4 m) before it
    m[30:32] = True  # 4 m alone
    out = rs.clean(m, 2.0, close_m=6.0, min_m=10.0)
    assert out[2:20].all() and not out[30:32].any()


def test_cut_gets_a_ditch_fill_a_guardrail():
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t")
    assert (plan.ditch_depth["left"] > 0).mean() > 0.95 and not (plan.ditch_depth["right"] > 0).any()
    assert plan.guardrail["right"].mean() > 0.95 and not plan.guardrail["left"].any()
    k = plan.ditch_depth["left"] > 0
    d = plan.ditch_depth["left"][k]
    # the cut rises 3.5 m over 2-5 m out: a bigger ditch than the base 0.12 m (x 1.3), wandering by <= 12 %
    big = 0.12 * 1.3
    assert big * 0.87 <= d.min() and d.max() <= big * 1.13 and d.std() > 0.002
    om = plan.ditch_om["left"][k]
    reach = rs.DITCH_OM * np.sqrt(d / rs.DITCH_REF_DEPTH)  # deeper: the bottom further out (gentle sides)
    assert (np.abs(om - reach) <= rs.OM_VARIATION + 1e-9).all() and om.std() > 0.005  # the bottom wanders too
    assert (np.arctan(d / om) < np.radians(12)).all()  # a shallow trough: its mean side slope under 12 degrees
    assert set(plan.ditch_finish["left"][k]) == {"concrete"} and set(plan.ditch_finish["right"]) == {None}
    w = plan.ditch_w["left"][k]  # faded in and out at the ends of the run, whole in between
    assert w[0] < 0.5 and w[-1] < 0.5 and np.allclose(w[10:-10], 1.0)
    left, right = plan.verge_mid()
    assert (left.dz[k] <= -0.1).all() and np.allclose(left.w[k], w)
    assert np.allclose(right.dz, rs.SHOULDER_DZ) and np.allclose(right.w, 1.0)
    # the same stage gives the same result
    again = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t")
    assert np.array_equal(again.ditch_depth["left"], plan.ditch_depth["left"])


class LowCut(Terrain):
    """The left cut rises only 0.7 m within 5 m of the edge (then levels off)."""

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        d = n - OY
        return np.where(d >= 0, Z0 + np.minimum(np.maximum(0.0, d - HW), 0.7), super().sample(e, n))


def test_ditch_size_follows_the_terrain():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    low = rs.plan_roadside(LowCut(), cl, hw, cf, cfg, seed="t")
    high = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t")
    k = (low.ditch_depth["left"] > 0) & (high.ditch_depth["left"] > 0)
    assert k.sum() > 100
    assert (low.ditch_depth["left"][k] < high.ditch_depth["left"][k]).all()  # a lower cut, a smaller ditch
    assert (low.ditch_om["left"][k] <= high.ditch_om["left"][k] + 1e-9).mean() > 0.9  # ... and narrower
    # a steep road: more water, a bigger ditch
    steep = cl.copy()
    steep[:, 2] += 0.08 * (steep[:, 0] - OX)

    class Tilted(Terrain):
        def sample(self, e, n):
            return super().sample(e, n) + 0.08 * (np.asarray(e, float) - OX)

    up = rs.plan_roadside(Tilted(), steep, hw, cf, cfg, seed="t")
    k = (up.ditch_depth["left"] > 0) & (high.ditch_depth["left"] > 0)
    assert (up.ditch_depth["left"][k] > high.ditch_depth["left"][k] * 1.05).mean() > 0.9


def test_a_placed_ditch_keeps_its_own_depth_and_lining():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True, ditch_finish="gravel")
    runs = [
        {"kind": "ditch", "side": "left", "from_m": 20.0, "to_m": 150.0, "depth_m": 0.3, "finish": "concrete"},
        {"kind": "ditch", "side": "left", "from_m": 200.0, "to_m": 380.0},  # sized by the terrain, the stage's lining
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t", runs=runs)
    a, b = (plan.s >= 20) & (plan.s <= 150), (plan.s >= 200) & (plan.s <= 380)
    assert np.allclose(plan.ditch_depth["left"][a], 0.3)
    assert (plan.ditch_om["left"][a] > rs.DITCH_OM).all()  # deeper: wider
    assert set(plan.ditch_finish["left"][a]) == {"concrete"} and set(plan.ditch_finish["left"][b]) == {"gravel"}
    assert not np.isclose(plan.ditch_depth["left"][b], 0.3).any()
    left, right = plan.verge_look()  # concrete drives as concrete (ditch_concrete_hard, the default), gravel as gravel
    assert set(left[a]) == {"ditch_concrete_hard"} and set(left[b]) == {"ditch_gravel"}
    assert set(left[~(a | b)]) == {None} and set(right) == {None}
    assert {r.get("finish") for r in plan.runs if r["kind"] == "ditch"} == {"concrete", "gravel"}
    soft = rs.plan_roadside(Terrain(), cl, hw, cf, cfg.model_copy(update={"ditch_concrete_hard": False}), runs=runs)
    assert set(soft.verge_look()[0][a]) == {"ditch_concrete"}  # off: it drives as the verge
    earth = rs.plan_roadside(Terrain(), cl, hw, cf, cfg.model_copy(update={"ditch_finish": "earth"}), runs=runs)
    assert set(earth.verge_look()[0][b]) == {"ditch_earth"}  # dug in the soil: its own code, driving as the ground
    from acr_map_generator.core.surfaces import OTHER_MESH_MATERIALS

    assert OTHER_MESH_MATERIALS["ditch_earth"] == ("DitchEarth", "PM_SurfaceGrass")


def test_a_gravel_ditch_beside_a_dirt_road_is_of_its_soil():
    """Wales' grey gravel stands out beside a dirt road: there a gravel ditch is drawn in the road's soil, and still drives
    as gravel; concrete and earth stay as they are, and so does gravel beside another road."""
    from acr_map_generator.core.surfaces import DIRT_DITCHES, OTHER_MESH_MATERIALS, ROAD_LOOKS

    cl, hw, cf = road()
    runs = [
        {"kind": "ditch", "side": "left", "from_m": 20.0, "to_m": 150.0, "finish": "concrete"},
        {"kind": "ditch", "side": "left", "from_m": 200.0, "to_m": 380.0, "finish": "gravel"},
        {"kind": "ditch", "side": "right", "from_m": 200.0, "to_m": 380.0, "finish": "earth"},
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t", runs=runs)
    a, b = (plan.s >= 20) & (plan.s <= 150), (plan.s >= 200) & (plan.s <= 380)
    dirt = {by["Gravel"][0] for look, by in ROAD_LOOKS.items() if look.startswith("dirt")}
    assert set(DIRT_DITCHES) == dirt
    for style, mat in DIRT_DITCHES.items():
        styles = np.where(plan.s < 300, style, "gravel_fine").astype(object)
        left, right = plan.verge_look(styles)
        assert set(left[a]) == {"ditch_concrete_hard"} and set(right[b]) == {"ditch_earth"}
        assert set(left[b & (plan.s < 300)]) == {mat} and set(left[b & (plan.s >= 300)]) == {"ditch_gravel"}
        assert OTHER_MESH_MATERIALS[mat][1] == OTHER_MESH_MATERIALS["ditch_gravel"][1]  # drives as the gravel ditch
    assert [list(x) for x in plan.verge_look()] == [list(x) for x in plan.verge_look([None] * len(plan.s))]


def test_kinds_can_be_turned_off():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True, ditches=False, guardrails=False, walls=False)
    assert rs.plan_roadside(Terrain(), cl, hw, cf, cfg).runs == []


def test_steep_cut_gets_a_wall():
    cl, hw, cf = road()
    walls = RoadsideConfig(enabled=True, rockfaces=False)
    plan = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, walls)
    h = plan.wall_height["left"]
    assert (h > 0).mean() > 0.95 and rs.WALL_HEIGHT[0] <= h[h > 0].min() and h.max() <= rs.WALL_HEIGHT[1]
    assert not (plan.rockface["left"] > 0).any()
    gentle = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    assert not (gentle.wall_height["left"] > 0).any()  # a 45 degree cut is under the 50 degree default
    # with rockfaces (the default) the 70 degree cut is steeper than rockface_min_slope_deg: boulders, no wall
    rock = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, RoadsideConfig(enabled=True))
    assert np.allclose(rock.rockface["left"], h) and not (rock.wall_height["left"] > 0).any()
    assert {r["kind"] for r in rock.runs if r["side"] == "left"} == {"ditch", "rockface"}


def test_side_road_leaves_a_gap():
    cl, hw, cf = road()
    side = np.array([[OX + 200.0, OY], [OX + 200.0, OY - 60.0]])  # leaves to the right at 200 m
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), side_roads=[side])
    g = plan.guardrail["right"]
    assert not g[(plan.s > 195) & (plan.s < 205)].any()
    assert g[plan.s < 180].all() and g[plan.s > 220].all()
    assert (plan.ditch_depth["left"][(plan.s > 195) & (plan.s < 205)] > 0).all()  # the other side is unaffected


def test_bridge_has_guardrails_on_both_sides():
    cl, hw, cf = road()
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=[{"from_m": 100.0, "to_m": 130.0}]
    )
    on = (plan.s >= 100 - rs.GUARD_BRIDGE_EXTEND) & (plan.s <= 130 + rs.GUARD_BRIDGE_EXTEND)
    assert plan.guardrail["left"][on].all() and not plan.guardrail["left"][plan.s < 80].any()
    assert not (plan.ditch_depth["left"][(plan.s >= 100) & (plan.s <= 130)] > 0).any()


def test_a_drive_by_a_bridge_leaves_the_bridges_guardrail():
    from acr_map_generator.process.pavements import Drop, Run

    cl, hw, cf = road()
    s = np.arange(60.0, 171.0)
    drops = [Drop(a, a + 0.5, a + 4.5, a + 5.0, 0.02) for a in (94.0, 106.0)]
    side = [Run(60.0, 170.0, 0.12, 2.0, s, s * 0 + HW, drops=drops)]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True, railings=False),
        structures=[{"from_m": 100.0, "to_m": 106.0}], pavements={"left": side, "right": []},
    )  # fmt: skip
    g = plan.guardrail["left"]
    assert g[(plan.s >= 100) & (plan.s <= 106)].all()
    assert not g[(plan.s > 94) & (plan.s < 99)].any() and not g[(plan.s > 107) & (plan.s < 111)].any()


def test_which_drives_open_a_barrier_and_what_is_left_of_it():
    from acr_map_generator.process.pavements import Drop

    s = np.arange(0.0, 200.0, rs.STEP)
    span = lambda *ab: np.any([(s >= a) & (s <= b) for a, b in ab], axis=0)  # noqa: E731
    none = np.zeros(len(s), dtype=bool)
    drive = [Drop(20.0, 20.5, 29.5, 30.0, 0.02)]
    gate = span((20, 30))
    rail = span((6, 44))
    # by a fall on both sides of the drive, short as they are; not by level ground, nor by a dip
    assert (rs._open(rail, s, drive, span((6, 16), (34, 44)), none) == span((6, 18), (32, 44))).all()
    assert not rs._open(rail, s, drive, none, none).any()
    assert not rs._open(rail, s, drive, span((14, 16)), none).any()
    # the drive as a whole: open but for a dip in it, wherever it is; shut where the ground falls behind most of it
    for dip in ((28, 30), (24, 24)):
        assert not rs._open(rail, s, drive, span(dip), none)[gate].any()
    assert (rs._open(rail, s, drive, span((22, 44)), none) == rail).all()
    short = [Drop(21.0, 21.5, 24.9, 25.4, 0.02)]
    assert not rs._open(rail, s, short, span((22, 22)), none)[span((22, 24))].any()
    # a fall with a sample just short of one in it is one
    broken = span((10, 12), (16, 18), (34, 44))
    assert rs._open(rail, s, drive, broken, none)[span((6, 18))].all()
    # a wide one, placed by hand: a long fall beside a part of it keeps its barrier there
    wide = rs._open(span((0, 100)), s, [Drop(20.0, 20.5, 69.5, 70.0, 0.02)], span((50, 100)), none)
    assert not wide[span((20, 48))].any() and wide[span((50, 100))].all()
    # a short piece elsewhere is as it was
    assert rs._open(rail | span((100, 108)), s, drive, none, none)[span((100, 108))].all()


class HalfFill(Terrain):
    """The fill on the right only for the first 200 m, level ground beyond."""

    def sample(self, e, n):
        z = super().sample(e, n)
        return np.where((np.asarray(e) > OX + 200) & (np.asarray(n) < OY), Z0, z)


def test_guardrail_shoulder_fades_out_beyond_the_run():
    cl, hw, cf = road()
    plan = rs.plan_roadside(HalfFill(), cl, hw, cf, RoadsideConfig(enabled=True))
    right = plan.verge_mid()[1]
    g = plan.guardrail["right"]
    end = plan.s[g].max()
    beyond = (plan.s > end) & (right.w > 0)
    assert 190 < end < 215 and beyond.any() and plan.s[beyond].max() <= end + rs.SHOULDER_TAPER
    assert (np.diff(right.w[beyond]) < 0).all() and np.allclose(right.dz[beyond], rs.SHOULDER_DZ)
    assert (right.w[plan.s > end + rs.SHOULDER_TAPER] == 0).all()


def test_no_ditch_in_the_start_area():
    """The start's marshals stand beside the road there: level ground to START_OM, no ditch, by the rules or placed."""
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    start = 200.0
    a, b = start - rs.START_AREA[0], start + rs.START_AREA[1]
    placed = [{"kind": "ditch", "side": "left", "from_m": 0.0, "to_m": 400.0, "depth_m": 0.3}]
    for runs in (None, placed):
        assert (rs.plan_roadside(Terrain(), cl, hw, cf, cfg, runs=runs).ditch_depth["left"][5:-5] > 0).all()
        plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, runs=runs, start_m=start)
        dug, inside = plan.ditch_depth["left"] > 0, (plan.s >= a) & (plan.s <= b)
        assert not dug[(plan.s >= a - rs.SHOULDER_TAPER) & (plan.s <= b + rs.SHOULDER_TAPER)].any()
        assert dug[plan.s < a - 10].any() and dug[plan.s > b + 10].any()
        v = plan.verge_mid()[0]
        assert (v.w[inside] == 1).all() and np.allclose(v.dz[inside], rs.SHOULDER_DZ)
        o = np.array([0.3, 0.6, 0.9])
        z = [verge_height(o, Z0, Z0 + 1.5, dz, om, w) for dz, om, w in zip(*(x[inside] for x in v))]
        assert np.abs(np.array(z) - Z0).max() <= 0.031  # level where they stand
        fade = (plan.s > b) & (plan.s <= b + rs.SHOULDER_TAPER) & ~dug
        assert (np.diff(v.w[fade]) < 0).all() and (v.w[fade] < 1).all()


def test_start_area_fades_out_at_a_side_road():
    cl, hw, cf = road()
    side = np.array([[OX + 150.0, OY + k] for k in np.arange(0.0, 40.0, 1.0)])
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), side_roads=[side], start_m=200.0)
    ex = plan.excluded["left"]
    assert ex[plan.s == 150.0].all() and not ex[plan.s < 130].any()
    w = plan.verge_mid()[0].w
    assert (w[ex] == 0).all() and np.abs(np.diff(w[(plan.s > 90) & (plan.s < 200)])).max() <= 0.2501


def test_placed_ditches_as_dug_at_the_start():
    runs = [
        {"kind": "ditch", "side": "left", "from_m": 400.0, "to_m": 0.0, "depth_m": 0.3},
        {"kind": "ditch", "side": "right", "from_m": 100.0, "to_m": 190.0},
        {"kind": "wall", "side": "right", "from_m": 100.0, "to_m": 190.0},
    ]
    lo, hi = rs.no_ditch_span(200.0)
    got = [(r["kind"], r["from_m"], r["to_m"]) for r in rs.dug_runs(runs, 200.0)]
    assert got == [("ditch", 0.0, lo), ("ditch", hi, 400.0), ("wall", 100.0, 190.0)]


def _qrot(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    return v + 2 * np.cross(u, np.cross(u, v) + w * v)


@pytest.mark.parametrize("cliff", [False, True])
def test_objects_face_the_road_and_stay_off_it(cliff):
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(cliff), cl, hw, cf, RoadsideConfig(enabled=True, rockfaces=False))
    obj, meshes, lines = rs.build_objects(plan, Terrain(cliff), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert set(obj["templates"]) == set(meshes) and obj["instances_total"] == len(obj["instances"])
    for inst in obj["instances"]:
        t = inst["transform"]
        shape = obj["templates"][inst["template"]]["bodies"][0]["shapes"][0]
        sc = np.array(t["scale"] or [1.0, 1.0, 1.0])
        centre = np.array(t["position"]) + _qrot(t["rotation"], np.array(shape["transform"]["position"]) * sc)
        z_axis = _qrot(t["rotation"], np.array([0.0, 0.0, 1.0]))
        y_axis = _qrot(t["rotation"], np.array([0.0, 1.0, 0.0]))
        assert y_axis[1] > 0.99  # upright
        # IR z is south: the road is at z = 0; +z of the piece points away from it
        assert np.sign(z_axis[2]) == np.sign(centre[2]) != 0
        face = abs(centre[2]) - shape["dimensions"]["length"] * sc[2] / 2
        assert face > HW + 0.25
    kinds = {(r["kind"], r["side"]) for r in obj["runs"]}
    assert ("guardrail", "right") in kinds and (("wall", "left") in kinds) == cliff
    if cliff:  # a wall hides the cut's face: the ditch's lip in front is held down and the wall reaches down to it
        hold, grade = plan.lip_hold()
        w = plan.wall_height["left"] > 0
        assert np.allclose(hold[0][w & (plan.ditch_w["left"] == 1)], 1.0) and not grade[0][w].any()
        ground = HeldGround(Terrain(cliff), cl, (hw, hw), cf, hold, grade)
        obj, _, _ = rs.build_objects(plan, Terrain(cliff), cl, hw, cf, (OX, OY), 0.0, 400.0, ground)
        y = [  # each piece's bottom, away from the line's ends where the ditch fades in and out
            i["transform"]["position"][1]
            for i in obj["instances"]
            if i["template"] == rs.WALL_TEMPLATE and 20 < i["transform"]["position"][0] < 380
        ]
        assert max(y) <= Z0 + DITCH_RISE - rs.WALL_SINK + 1e-3


def test_guardrail_ends_slope_into_the_ground():
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    g = [i for i in obj["instances"] if i["template"] == rs.GUARD_TEMPLATE]
    x = np.array([i["transform"]["position"][0] for i in g])
    y = np.array([i["transform"]["position"][1] for i in g])  # IR y: up
    level = Z0 + rs.SHOULDER_DZ
    lo, hi = x.min(), x.max()
    mid = (x > lo + rs.GUARD_RAMP + 1) & (x < hi - rs.GUARD_RAMP - 1)
    assert np.allclose(y[mid], level, atol=1e-3)
    # each end: the outermost piece starts (or ends) GUARD_RAMP_DROP down; the ramp's pieces descend towards it
    for end in (lo, hi):
        near = np.abs(x - end) < rs.GUARD_RAMP + 0.5
        assert y[near].min() < level - 0.3 and y[near].max() <= level + 1e-3
    run = obj["runs"][[r["kind"] for r in obj["runs"]].index("guardrail")]
    assert run["from_m"] < 1 and run["to_m"] > 399
    tpl = obj["templates"][rs.GUARD_TEMPLATE]
    assert tpl["acr_render"]["mesh"].endswith("SM_MetalGuardrailASimpleCenter")
    assert tpl["acr_render"]["transform"]["rotation"] == [0.0, 1.0, 0.0, 0.0]  # half round about y: no mirror


def test_pieces_follow_a_bend():
    a = np.linspace(0, np.pi, 200)
    xy = np.column_stack([10 * np.cos(a), 10 * np.sin(a)])  # radius 10 m, points ~0.16 m apart
    p = rs.pieces(xy, 4.0)
    assert p[0][0] == 0 and p[-1][1] == len(xy) - 1
    for i, j in p:
        c = xy[j] - xy[i]
        mid = xy[i + 1 : j] - xy[i]
        if len(mid):
            assert (np.abs(mid[:, 0] * c[1] - mid[:, 1] * c[0]) / np.hypot(*c)).max() <= rs.MAX_SAG + 1e-9
    assert max(np.hypot(*(xy[j] - xy[i])) for i, j in p) < 2.0  # sag 4 cm at R 10 m: pieces under 1.8 m


def test_quaternion_matches_axes():
    x = np.array([0.6, 0.0, 0.8])
    y = np.array([0.0, 1.0, 0.0])
    z = np.cross(x, y)
    q = rs.quat(np.column_stack([x, y, z]))
    for axis, want in ((np.eye(3)[0], x), (np.eye(3)[1], y), (np.eye(3)[2], z)):
        assert np.allclose(_qrot(q, axis), want, atol=1e-9)


def test_verge_height_profiles():
    ze, zt = 100.0, 101.5  # the terrain 1.5 m above the edge at the verge's outer row
    straight = ze + VERGE_MID / 1.5 * (zt - ze)
    assert verge_height(VERGE_MID, ze, zt, np.nan) == pytest.approx(straight)
    assert verge_height(VERGE_MID, ze, zt, -0.35) == pytest.approx(ze - 0.35)  # ditch bottom
    assert verge_height(VERGE_MID, ze, 98.0, -0.35) == pytest.approx(ze + VERGE_MID / 1.5 * -2.0)  # deeper real ground
    assert verge_height(VERGE_MID, ze, 98.0, -0.03) == pytest.approx(ze - 0.03)  # shoulder: exactly
    assert verge_height(0.3, ze, zt, -0.03) == pytest.approx(ze - 0.015)  # shoulder: straight lines
    # the ditch leaves the edge gently (cosine): a quarter of the depth a third of the way to the bottom, not a third
    assert verge_height(VERGE_MID / 3, ze, zt, -0.35) == pytest.approx(ze - 0.35 * 0.25)
    assert verge_height(VERGE_MID / 2, ze, zt, -0.35) == pytest.approx(ze - 0.175)
    assert verge_height(1.5, ze, zt, -0.35) == pytest.approx(zt)
    # the bottom where the profile puts it
    assert verge_height(0.8, ze, zt, -0.35, om=0.8) == pytest.approx(ze - 0.35)
    assert verge_height(0.8, ze, zt, -0.35, om=0.8) < verge_height(0.8, ze, zt, -0.35)
    # w fades the profile into the straight line edge -> terrain
    line = ze + VERGE_MID / 1.5 * (zt - ze)
    assert verge_height(VERGE_MID, ze, zt, -0.35, w=0.0) == pytest.approx(line)
    assert verge_height(VERGE_MID, ze, zt, -0.35, w=0.5) == pytest.approx((line + ze - 0.35) / 2)


@pytest.fixture(scope="module")
def dtm(tmp_path_factory) -> Raster:
    path = tmp_path_factory.mktemp("dtm") / "dtm.tif"
    w, h, res = 600, 200, 0.5
    cols, rows = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
    e, n = OX - 50 + cols * res, OY + 50 - rows * res
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=w,
        height=h,
        count=1,
        dtype="float32",
        crs="EPSG:25831",
        transform=from_origin(OX - 50, OY + 50, res, res),
    ) as dst:
        dst.write(Terrain().sample(e, n).astype("float32"), 1)
    return Raster(path)


def test_mesh_has_the_ditch_and_the_shoulder(dtm):
    frame = Frame(OX, OY)
    x = np.arange(0.0, 200.0, 2.0)
    centre = np.column_stack([x, np.zeros(len(x))])  # stage frame: X east, Y south
    n = len(x)
    one, om = np.ones(n), np.full(n, VERGE_MID)
    left, right = VergeProfile(np.full(n, -0.35), om, one), VergeProfile(np.full(n, rs.SHOULDER_DZ), om, one)
    tiles = build_tiles(
        dtm,
        frame,
        centre,
        HW,
        "TarmacSmooth",
        road_z=np.full(n, Z0),
        crossfall=np.zeros(n),
        verbose=False,
        zones=ZONES_LIGHT,
        verge_mid=(left, right),
        verge_look=(np.full(n, "ditch_concrete", dtype=object), np.full(n, None, dtype=object)),
    )
    p = np.vstack([t.positions for t in tiles])

    # the lined ditch's verge has its own material, on the left only; the right verge stays verge
    def centroids(name):
        c = np.vstack([t.positions[t.materials[name]].mean(axis=1) for t in tiles if name in t.materials])
        return c[(c[:, 0] > 20) & (c[:, 0] < 180)]  # away from the line's ends

    lined, verge = centroids("ditch_concrete"), centroids("verge")
    assert len(lined) > 200 and (lined[:, 1] < -HW).all() and (lined[:, 1] > -HW - 1.5).all()
    assert (verge[:, 1] > HW).all()
    mid = (p[:, 0] > 20) & (p[:, 0] < 180)
    ditch = p[mid & np.isclose(p[:, 1], -(HW + VERGE_MID), atol=0.05)]  # left = north = -Y
    shoulder = p[mid & np.isclose(p[:, 1], HW + VERGE_MID, atol=0.05)]
    assert len(ditch) > 100 and np.allclose(ditch[:, 2], Z0 - 0.35, atol=0.02)
    inner = p[mid & np.isclose(p[:, 1], -(HW + VERGE_MID / 3), atol=0.05)]  # the gentle start of the ditch
    assert len(inner) > 100 and np.allclose(inner[:, 2], Z0 - 0.35 * 0.25, atol=0.02)
    assert len(shoulder) > 100 and np.allclose(shoulder[:, 2], Z0 + rs.SHOULDER_DZ, atol=0.02)
    plain = build_tiles(
        dtm,
        frame,
        centre,
        HW,
        "TarmacSmooth",
        road_z=np.full(n, Z0),
        crossfall=np.zeros(n),
        verbose=False,
        zones=ZONES_LIGHT,
    )
    q = np.vstack([t.positions for t in plain])
    assert not np.isclose(q[:, 1], -(HW + VERGE_MID), atol=0.05)[(q[:, 0] > 20) & (q[:, 0] < 180)].any()


def test_glb_meshes_round_trip(tmp_path):
    g = rs.guardrail_mesh()
    w = rs.wall_mesh()
    write_glb_meshes(tmp_path / "o.glb", {"a": (*g, "metal"), "b": (*w, "stone")})
    b = (tmp_path / "o.glb").read_bytes()
    n = int.from_bytes(b[12:16], "little")
    js = json.loads(b[20 : 20 + n])
    assert [m["name"] for m in js["meshes"]] == ["a", "b"] and len(js["nodes"]) == 2
    assert [m["name"] for m in js["materials"]] == ["metal", "stone"]
    # closed, outward wall: every face's normal points away from the box centre
    pos, nrm, tri = w
    c = pos.mean(axis=0)
    cen = pos[tri].mean(axis=1)
    assert ((cen - c) * nrm[tri[:, 0]]).sum(axis=1).min() > 0
    a, b2, c2 = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    assert ((np.cross(b2 - a, c2 - a) * nrm[tri[:, 0]]).sum(axis=1) > 0).all()  # counter-clockwise from outside


def test_placed_runs_put_them_where_they_say():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    rules = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg, seed="t")
    # the rules' own runs given back: the same places, the same shapes
    again = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg, seed="t", runs=rules.runs)
    assert any(r["kind"] == "rockface" for r in rules.runs)
    for side in rs.SIDES:
        assert np.array_equal(again.guardrail[side], rules.guardrail[side])
        assert np.array_equal(again.ditch_depth[side] > 0, rules.ditch_depth[side] > 0)
        assert np.allclose(again.wall_height[side], rules.wall_height[side])
        assert np.allclose(again.rockface[side], rules.rockface[side])
    # edited: a guardrail added on the cut side, the fill side's shortened, no ditch; a wall where the ground is gentle
    edited = [
        {"kind": "guardrail", "side": "left", "from_m": 300.0, "to_m": 100.0},  # either way round
        {"kind": "guardrail", "side": "right", "from_m": 0.0, "to_m": 50.0},
        {"kind": "wall", "side": "left", "from_m": 20.0, "to_m": 60.0},
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t", runs=edited)
    g = plan.guardrail["left"]
    assert g[(plan.s >= 100) & (plan.s <= 300)].all() and not g[(plan.s < 99) | (plan.s > 301)].any()
    assert plan.guardrail["right"][plan.s <= 50].all() and not plan.guardrail["right"][plan.s > 51].any()
    assert not (plan.ditch_depth["left"] > 0).any() and not (plan.ditch_depth["right"] > 0).any()
    h = plan.wall_height["left"]
    assert (h[(plan.s >= 20) & (plan.s <= 60)] >= rs.WALL_HEIGHT[0]).all() and not (h[plan.s > 61] > 0).any()
    # placed runs are built whatever kind is ticked: the toggles choose what the rules (Auto-place) place
    none = dict(ditches=False, guardrails=False, parapets=False, walls=False, rockfaces=False)
    off = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True, **none), runs=edited)
    assert np.array_equal(off.guardrail["left"], plan.guardrail["left"]) and (off.wall_height["left"] > 0).any()
    # nothing placed: nothing built (not the rules)
    assert rs.plan_roadside(Terrain(), cl, hw, cf, cfg, runs=[]).runs == []


def test_rule_kinds_place_some_kinds_and_keep_the_others_as_placed():
    """Place by terrain for some kinds: those by the rules, the others as placed (none placed: none), and the new
    ones keep clear of the placed ones as the build will."""
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    # a guardrail placed on the cut side; the ditch by the rules leaves its level shoulder alone
    placed = [{"kind": "guardrail", "side": "left", "from_m": 100.0, "to_m": 300.0}]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t", runs=placed, rule_kinds={"ditch"})
    g = plan.guardrail["left"]
    assert g[(plan.s >= 100) & (plan.s <= 300)].all() and not g[(plan.s < 99) | (plan.s > 301)].any()
    assert not plan.guardrail["right"].any()  # the fill side's guardrail is not placed, and not asked for
    d = plan.ditch_depth["left"] > 0
    assert not d[g].any() and d[(plan.s > 10) & (plan.s < 80)].all() and d[(plan.s > 320) & (plan.s < 390)].all()
    assert {r["kind"] for r in plan.runs} == {"guardrail", "ditch"}
    # a wall placed at the foot of the cliff, rockfaces by the rules: they keep off it
    wall = [{"kind": "wall", "side": "left", "from_m": 20.0, "to_m": 60.0}]
    p2 = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg, seed="t", runs=wall, rule_kinds={"rockface"})
    at = (p2.s >= 20) & (p2.s <= 60)
    assert (p2.wall_height["left"][at] > 0).all() and not (p2.wall_height["left"][~at] > 0).any()
    assert not (p2.rockface["left"][at] > 0).any() and (p2.rockface["left"][p2.s > 80] > 0).mean() > 0.9
    # without rule_kinds the placed runs stand for every kind, as before
    assert rs.plan_roadside(Terrain(), cl, hw, cf, cfg, runs=placed).runs == [
        {"kind": "guardrail", "side": "left", "from_m": 100.0, "to_m": 300.0}
    ]


def test_nothing_stands_on_a_pavement():
    """Walls and rockfaces placed before it are cut out where it is; what keeps a car from a fall stays, on it."""
    from acr_map_generator.process.pavements import Run

    cl, hw, cf = road()
    s, on = (
        np.array([100.0, 300.0]),
        lambda side: {"left": [], "right": [], side: [Run(100.0, 300.0, 0.1, 2.0, s, s * 0 + HW)]},
    )
    k = np.arange(len(cl)) * 2.0
    inside = (k > 101) & (k < 299)
    cfg = RoadsideConfig(enabled=True)
    for kind, got in (("wall", "wall_height"), ("rockface", "rockface")):
        placed = [{"kind": kind, "side": "left", "from_m": 50.0, "to_m": 200.0}]
        stands = (
            getattr(rs.plan_roadside(Terrain(), cl, hw, cf, cfg, runs=placed, pavements=on("left")), got)["left"] > 0
        )
        assert stands[(k > 52) & (k < 98)].all() and not stands[inside].any()
    assert rs.plan_roadside(Coast(20.0), cl, hw, cf, cfg, pavements=on("right")).parapet["right"][inside].all()
    assert rs.plan_roadside(Terrain(), cl, hw, cf, cfg, pavements=on("right")).guardrail["right"][inside].all()


def test_a_barrier_stands_on_the_pavement_and_leaves_a_drive_open():
    from acr_map_generator.process.pavements import Drop, Run

    class Drive(Terrain):  # level ground beside the road from 196 to 204 m, the fall of Terrain elsewhere
        def sample(self, e, n):
            e = np.asarray(e, float)
            return np.where((np.abs(e - OX - 200) < 5) & (np.asarray(n) < OY), Z0, super().sample(e, n))

    cl, hw, cf = road()
    s = np.arange(100.0, 301.0)
    side = [Run(100.0, 300.0, 0.12, 2.0, s, s * 0 + HW, drops=[Drop(197.5, 198.0, 202.0, 202.5, 0.02)])]
    plan = rs.plan_roadside(Drive(), cl, hw, cf, RoadsideConfig(enabled=True), pavements={"left": [], "right": side})
    k = np.arange(len(cl)) * 2.0
    g = plan.guardrail["right"]
    assert not g[(k > 197) & (k < 203)].any() and g[(k > 150) & (k < 190)].all() and g[(k > 210) & (k < 250)].all()
    whole = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), pavements={"left": [], "right": side})
    assert whole.guardrail["right"][(k > 110) & (k < 290)].all()  # a fall there too: kept

    objects = rs.build_objects(whole, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)[0]
    rails = [o for o in objects["instances"] if o["id"].startswith("guardrail_right")]
    y = {round(o["transform"]["position"][0]): o["transform"]["position"][1] for o in rails}
    on, off = [v for x, v in y.items() if 120 < x < 190], [v for x, v in y.items() if 30 < x < 90]
    assert np.median(on) - np.median(off) == pytest.approx(0.12 - rs.SHOULDER_DZ, abs=0.03)


def test_the_crowd_barriers_old_name_is_read_as_the_new_one():
    """Files up to 0.8.0 have crowd_barrier in [roadside] runs; it is saved under the new name."""
    from acr_map_generator.core.stage import RoadsideRun, set_roadside_runs

    run = {"kind": "crowd_barrier", "side": "left", "start": [2.0, 45.0], "end": [2.001, 45.0]}
    assert RoadsideRun(**run).kind == "crowd_barrier_line"
    text = set_roadside_runs("", [run])
    assert 'kind = "crowd_barrier_line"' in text and '"crowd_barrier"' not in text


def test_fences_and_a_crowd_barrier_are_built_as_placed():
    """Lines of the game's pieces (LINE_PROPS) come only from the placed runs: through the plan as they are, into
    the Stage IR as the game's mesh end to end, each piece standing on the ground beyond the verge."""
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    placed = [
        {"kind": "wire_fence", "side": "right", "from_m": 300.0, "to_m": 100.0},  # ends either way round
        {"kind": "crowd_barrier_line", "side": "left", "from_m": 20.0, "to_m": 60.0},
        {"kind": "wooden_fence", "side": "left", "from_m": 100.0, "to_m": 196.0},
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, seed="t", runs=placed, rule_kinds={"ditch"})
    assert [r for r in plan.runs if r["kind"] in rs.LINE_PROPS] == [
        {"kind": "crowd_barrier_line", "side": "left", "from_m": 20.0, "to_m": 60.0},
        {"kind": "wooden_fence", "side": "left", "from_m": 100.0, "to_m": 196.0},
        {"kind": "wire_fence", "side": "right", "from_m": 100.0, "to_m": 300.0},
    ]
    obj, meshes, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    fence = [i for i in obj["instances"] if i["template"] == "acrmg_line_wire_fence"]
    assert len(fence) == 100  # 200 m in 2 m pieces
    tpl = obj["templates"]["acrmg_line_wire_fence"]
    assert tpl["acr_render"]["mesh"] == rs.LINE_PROPS["wire_fence"].mesh and "acrmg_line_wire_fence" in meshes
    lp = rs.LINE_PROPS["wire_fence"]
    for i in fence:  # beyond the verge on the fill side (south: IR +z), on the falling ground there
        x, y, z = i["transform"]["position"]
        d = HW + lp.offset
        assert z == pytest.approx(d, abs=0.05) and y == pytest.approx(Z0 - lp.offset - lp.sink, abs=0.05)
    barrier = [i for i in obj["instances"] if i["template"] == "acrmg_line_crowd_barrier_line"]
    assert (
        len(barrier) == 20
        and obj["templates"]["acrmg_line_crowd_barrier_line"]["acr_render"]["transform"]["position"][0] == 1.05
    )
    wood = [i for i in obj["instances"] if i["template"] == "acrmg_line_wooden_fence"]
    shape = obj["templates"]["acrmg_line_wooden_fence"]["bodies"][0]["shapes"][0]
    assert len(wood) == 32 and shape["shape_class"] == "sLogWood"  # 96 m in 3 m pieces, wood to hit
    # further out when its run says so
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, cfg, seed="t", runs=[placed[0] | {"offset_m": 4.0}], rule_kinds=set()
    )
    far = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)[0]["instances"]
    assert len(far) == 100 and all(i["transform"]["position"][2] == pytest.approx(HW + 4, abs=0.05) for i in far)
    # the rules never place them
    assert not any(r["kind"] in rs.LINE_PROPS for r in rs.plan_roadside(Terrain(), cl, hw, cf, cfg).runs)


def test_a_barbed_wire_net_stands_on_posts_where_its_panels_meet():
    """The game's barbed wire net (Saverne's): 4 m panels end to end beyond the verge, and a squared wooden post of
    its own template at both ends of every panel, upright, on the same ground point as the panel there."""
    cl, hw, cf = road()
    placed = [{"kind": "barbed_net", "side": "right", "from_m": 100.0, "to_m": 200.0}]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t", runs=placed, rule_kinds=set()
    )
    assert [r for r in plan.runs if r["kind"] == "barbed_net"] == placed
    obj, meshes, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    lp = rs.LINE_PROPS["barbed_net"]
    net = [i for i in obj["instances"] if i["template"] == "acrmg_line_barbed_net"]
    posts = [i for i in obj["instances"] if i["template"] == "acrmg_line_barbed_net_post"]
    assert len(net) == 25 and len(posts) == 26  # 100 m in 4 m panels, a post at each end of each
    tpl, post = obj["templates"]["acrmg_line_barbed_net"], obj["templates"]["acrmg_line_barbed_net_post"]
    assert tpl["acr_render"]["mesh"].endswith("SM_SmallFencesSquareNet")
    assert not (tpl["acr_render"].get("transform") or {}).get("position", [0])[0]  # its origin on its post's
    assert post["acr_render"]["mesh"].endswith("SM_SM_SmallFencesWoodSqPole")
    shape = post["bodies"][0]["shapes"][0]
    assert shape["shape_class"] == "sLogWood"
    assert shape["dimensions"]["height"] == pytest.approx(0.98) and shape["transform"]["position"][1] == pytest.approx(
        0.49
    )
    starts = sorted(round(i["transform"]["position"][0], 2) for i in net)
    at = sorted(round(i["transform"]["position"][0], 2) for i in posts)
    assert set(starts) <= set(at)  # a post where each panel starts (and one where the last ends)
    for i in posts:  # upright (turned about y only), beyond the verge on the fill side, on the ground there
        x, y, z = i["transform"]["position"]
        qx, qy, qz, qw = i["transform"]["rotation"]
        assert qx == pytest.approx(0, abs=1e-6) and qz == pytest.approx(0, abs=1e-6) and i["transform"]["scale"] is None
        assert z == pytest.approx(HW + lp.offset, abs=0.05) and y == pytest.approx(Z0 - lp.offset, abs=0.05)
    assert len({i["id"] for i in obj["instances"]}) == len(obj["instances"])
    (pos, _n, _t), mat = rs.line_prop_mesh("barbed_net", lp.seg)
    assert mat == "fence_wire" and pos[:, 1].max() == pytest.approx(1.23) and pos[:, 0].max() <= lp.seg + 0.1
    assert meshes["acrmg_line_barbed_net_post"][3] == "fence_wood"
    assert [r["kind"] for r in obj["runs"]] == ["barbed_net"]
    # a post is turned along the line it stands on: x along it (IR x east, z south), upright
    for de, dn in ((1.0, 0.0), (1.0, 1.0), (-2.0, 1.0), (0.0, -1.0)):
        q = rs.post_transform(np.zeros(3), np.zeros(2), np.array([de, dn]))["rotation"]
        x, y, z, w = q
        ax = np.array([1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)])  # the rotated x axis
        assert ax == pytest.approx(np.array([de, 0.0, -dn]) / np.hypot(de, dn), abs=1e-5)
    # a fence without posts gets no post template
    assert not any(k.endswith(rs.POST_TEMPLATE) for k in rs.templates() if "wire_fence" in k)


def test_barriers_stand_on_the_ground_as_built_with_both_feet():
    """Not on the land as it was: the start's ground is made level, the verge shaped. Where it falls away across the
    line, the lower foot is on the ground, the piece at most FEET_DROP m below its middle."""

    class Built:
        def __init__(self, fall):
            self.fall = fall

        def height(self, xy, near):  # falling away from the road, south; none past 300 m
            x, y = np.asarray(xy)[:, 0] - OX, np.asarray(xy)[:, 1] - OY
            return np.where(x > 300, np.nan, 20.0 + self.fall * y)

    cl, hw, cf = road()
    run = {"kind": "crowd_barrier_line", "side": "right", "from_m": 100.0, "to_m": 380.0}
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), runs=[run], rule_kinds=set())
    lp = rs.LINE_PROPS["crowd_barrier_line"]
    for fall, drop in ((0.0, 0.0), (0.2, 0.2 * lp.feet), (1.5, rs.FEET_DROP)):
        obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0, built=Built(fall))
        at = np.array([i["transform"]["position"] for i in obj["instances"]])
        on = at[at[:, 0] < 298]
        assert len(on) > 90 and np.allclose(on[:, 1], 20.0 - fall * on[:, 2] - drop, atol=0.01)
        assert (at[at[:, 0] > 303][:, 1] > Z0 - 3).all()  # no mesh there: the terrain


def test_each_side_from_its_own_edge():
    """The road's edges are measured on each side on its own: a line 0.5 m north of the road's middle has the left
    edge 2.5 m away and the right one 3.5 m; the guardrail goes beyond the right edge where it is, not the mean."""
    cl, _, cf = road()
    cl[:, 1] += 0.5
    hw = (np.full(len(cl), HW - 0.5), np.full(len(cl), HW + 0.5))
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    assert {(r["kind"], r["side"]) for r in plan.runs} == {("ditch", "left"), ("guardrail", "right")}
    _, _, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    (guard,) = [r for r in lines if r["kind"] == "guardrail"]
    n = np.array(guard["line"])[:, 1]
    assert np.allclose(n, OY - HW - rs.GUARD_OFFSET, atol=0.05)  # the real right edge (OY - 3) and its offset


class Bumpy(Terrain):
    """Terrain with the ground beside the road bumpy along it: +-0.5 m every 6 m."""

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        return super().sample(e, n) + np.where(np.abs(n - OY) > HW, 0.5 * np.sin(2 * np.pi * (e - OX) / 6.0), 0.0)


def _wall_tops(obj, side):
    """Each wall piece's top edge, its two ends (IR x, y), in order along the road."""
    tops = []
    for inst in obj["instances"]:
        if not inst["id"].startswith(f"wall_{side}_"):
            continue
        t = inst["transform"]
        sx, sy, _ = t["scale"]
        p = np.array(t["position"])
        ends = [p + _qrot(t["rotation"], np.array([x, sy, 0.0])) for x in (0.0, sx * rs.WALL_SEG)]
        tops.append(sorted((e[0], e[1]) for e in ends))
    return sorted(tops)


def test_wall_top_is_even_and_above_the_road():
    cl, hw, cf = road()
    runs = [{"kind": "wall", "side": side, "from_m": 100.0, "to_m": 200.0} for side in ("left", "right")]
    plan = rs.plan_roadside(Bumpy(), cl, hw, cf, RoadsideConfig(enabled=True), runs=runs)
    obj, _, _ = rs.build_objects(plan, Bumpy(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    for side in ("left", "right"):
        tops = _wall_tops(obj, side)
        assert len(tops) > 40
        for (_, (xb, yb)), ((xa, ya), _) in zip(tops, tops[1:]):  # one piece's top ends where the next one's starts
            assert abs(xb - xa) < 0.01 and abs(yb - ya) < 0.01
        y = np.array([e[1] for t in tops for e in t])
        assert (y >= Z0 + rs.WALL_TOP_MIN - 0.005).all()  # never below 60 cm over the road
        # even: the ground at the face goes up and down 1 m every 6 m, the top hardly
        mid = y[len(y) // 4 : -len(y) // 4]
        assert mid.max() - mid.min() < 0.2
    # the right side's ground falls away from the road (a fill): the wall stands below it, its top 60 cm over it
    right = np.array([e[1] for t in _wall_tops(obj, "right") for e in t])
    assert np.allclose(right, Z0 + rs.WALL_TOP_MIN, atol=0.01)


class Arc:
    """A road bending left on a circle of radius R around (OX, OY + R), level at Z0; beyond either edge the ground
    falls `fall` m within 1.5 m and stays there."""

    def __init__(self, radius: float, fall: float):
        self.r, self.fall = radius, fall

    def sample(self, e, n):
        d = np.abs(np.hypot(np.asarray(e, float) - OX, np.asarray(n, float) - (OY + self.r)) - self.r)
        return Z0 - self.fall * np.clip((d - HW) / 1.5, 0.0, 1.0)


def arc_road(radius: float):
    a = np.arange(0.0, 300.0 / radius, 2.0 / radius)  # 300 m of it, a point every 2 m
    cl = np.column_stack([OX + radius * np.sin(a), OY + radius * (1 - np.cos(a)), np.full(len(a), Z0)])
    return cl, np.full(len(a), HW), np.zeros(len(a))


def test_tight_bend_gets_a_guardrail_on_its_outside():
    cfg = RoadsideConfig(enabled=True)
    cl, hw, cf = arc_road(50.0)
    plan = rs.plan_roadside(Arc(50.0, 1.5), cl, hw, cf, cfg)  # 1.5 m: under guardrail_drop_m, over the bend's
    assert plan.guardrail["right"].mean() > 0.95 and not plan.guardrail["left"].any()  # the outside only
    # a gentle bend, a smaller fall, or the rule off: none
    cl2, hw2, cf2 = arc_road(200.0)
    assert not rs.plan_roadside(Arc(200.0, 1.5), cl2, hw2, cf2, cfg).guardrail["right"].any()
    assert not rs.plan_roadside(Arc(50.0, 0.6), cl, hw, cf, cfg).guardrail["right"].any()
    off = cfg.model_copy(update={"guardrail_bend_radius_m": 0.0})
    assert not rs.plan_roadside(Arc(50.0, 1.5), cl, hw, cf, off).guardrail["right"].any()


class Coast(Terrain):
    """The straight road at `z` m above sea level; on its right the ground falls 1:1 down to the sea (0 m)."""

    def __init__(self, z: float):
        super().__init__()
        self.z = z

    def sample(self, e, n):
        d = np.asarray(n, float) - OY
        return np.where(d >= 0, self.z, np.maximum(self.z - np.maximum(0.0, -d - HW), 0.0)) + 0 * np.asarray(e)


def test_above_the_sea_a_parapet():
    cl, hw, cf = road()
    cl[:, 2] = 20.0
    plan = rs.plan_roadside(Coast(20.0), cl, hw, cf, RoadsideConfig(enabled=True))
    assert plan.parapet["right"].mean() > 0.95 and not plan.guardrail["right"].any()
    assert {(r["kind"], r["side"]) for r in plan.runs} == {("parapet", "right")}
    right = plan.verge_mid()[1]  # the parapet stands on the guardrail's level shoulder
    assert np.allclose(right.dz, rs.SHOULDER_DZ) and np.allclose(right.w, 1.0)
    # parapets off: a guardrail there instead; far above the sea (or the rule off) the fall alone gives a guardrail
    no_par = rs.plan_roadside(Coast(20.0), cl, hw, cf, RoadsideConfig(enabled=True, parapets=False))
    assert no_par.guardrail["right"].mean() > 0.95 and not no_par.parapet["right"].any()
    high = cl.copy()
    high[:, 2] = 150.0
    inland = rs.plan_roadside(Coast(150.0), high, hw, cf, RoadsideConfig(enabled=True))
    assert inland.guardrail["right"].mean() > 0.95 and not inland.parapet["right"].any()
    # Place by terrain one kind of the pair: a guardrail as placed keeps its place from the parapets, and the
    # guardrails by the rules leave the parapets as placed alone and fill the rest above the sea
    guard = [{"kind": "guardrail", "side": "right", "from_m": 0.0, "to_m": 100.0}]
    par = rs.plan_roadside(Coast(20.0), cl, hw, cf, RoadsideConfig(enabled=True), runs=guard, rule_kinds={"parapet"})
    on = par.guardrail["right"]
    assert on[par.s <= 100].all() and not par.parapet["right"][on].any() and par.parapet["right"][par.s > 130].all()
    para = [{"kind": "parapet", "side": "right", "from_m": 0.0, "to_m": 100.0}]
    cfg = RoadsideConfig(enabled=True, parapets=False)  # as Place by terrain asks for guardrails alone
    gr = rs.plan_roadside(Coast(20.0), cl, hw, cf, cfg, runs=para, rule_kinds={"guardrail"})
    assert not gr.guardrail["right"][gr.parapet["right"]].any() and gr.guardrail["right"][gr.s > 130].all()

    obj, meshes, _ = rs.build_objects(plan, Coast(20.0), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert set(obj["templates"]) == {rs.PARAPET_TEMPLATE} == set(meshes)
    shape = obj["templates"][rs.PARAPET_TEMPLATE]["bodies"][0]["shapes"][0]
    assert shape["acr_wall"] == "PM_WallRock" and shape["kind"] == "box"
    for inst in obj["instances"]:
        t = inst["transform"]
        sx, sy, _ = t["scale"]
        p = np.array(t["position"])
        top = p + _qrot(t["rotation"], np.array([0.0, sy, 0.0]))
        assert abs(top[1] - (20.0 + rs.PARAPET_HEIGHT)) < 0.01  # 80 cm over the road
        assert p[1] < 20.0 + rs.SHOULDER_DZ - rs.PARAPET_SINK + 1e-3  # down into the ground below it
        assert sy <= rs.PARAPET_TALL + 1e-3
        assert abs(p[2] - (HW + rs.PARAPET_FOOT)) < 0.01  # its face 50 cm beyond the right (south) edge


def test_bare_rock_gets_boulders():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True, rockface_min_slope_deg=85.0)  # the 70 degree cliff alone is not enough

    def rock_at(e, n):  # bare rock from 100 to 250 m
        return (np.asarray(e) > OX + 100) & (np.asarray(e) < OX + 250)

    plan = rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg, rock_at=rock_at)
    rf, wall = plan.rockface["left"] > 0, plan.wall_height["left"] > 0
    assert rf[(plan.s > 110) & (plan.s < 240)].all() and not rf[(plan.s < 90) | (plan.s > 260)].any()
    assert wall[(plan.s > 20) & (plan.s < 80)].all() and not (rf & wall).any()  # a wall elsewhere
    assert not (rs.plan_roadside(Terrain(cliff=True), cl, hw, cf, cfg).rockface["left"] > 0).any()

    obj, meshes, _ = rs.build_objects(plan, Terrain(cliff=True), cl, hw, cf, (OX, OY), 0.0, 400.0)
    rocks = [i for i in obj["instances"] if i["template"].startswith(rs.ROCK_TEMPLATE)]
    assert len(rocks) > 20 and len({i["template"] for i in rocks}) > 3
    assert set(meshes) == set(obj["templates"])
    for inst in rocks:
        tpl = obj["templates"][inst["template"]]
        assert tpl["acr_render"]["mesh"].startswith("/Game/Props/Nature/ForestBoulder")
        shape = tpl["bodies"][0]["shapes"][0]
        assert shape["shape_class"] == "sStoneRough" and shape["acr_wall"] == "PM_WallRock"
        t = inst["transform"]
        sc = t["scale"][0]
        assert rs.ROCK_SCALE[0] - 1e-3 <= sc <= rs.ROCK_SCALE[1] + 1e-3 and t["scale"] == [sc] * 3
        assert _qrot(t["rotation"], np.array([0.0, 1.0, 0.0]))[1] > 0.999  # upright, turned about y only
        x = t["position"][0] + OX
        assert OX + 95 < x < OX + 255  # along the run
        # its collider stays off the road and the verge: every corner north (IR -z) of the left side's foot
        w, ln = shape["dimensions"]["width"] / 2, shape["dimensions"]["length"] / 2
        for cx, cz in ((-w, -ln), (-w, ln), (w, -ln), (w, ln)):
            corner = np.array(t["position"]) + _qrot(t["rotation"], np.array([cx, 0.0, cz]) * sc)
            assert -corner[2] > HW + rs.WALL_FOOT
    # the same stage gives the same boulders
    again, _, _ = rs.build_objects(plan, Terrain(cliff=True), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert again["instances"] == obj["instances"]


N_MESH = 100  # centreline vertices of the meshes below: every 2 m over 200 m
SHIFT = 10.0  # m: the frame's origin this far north of the road, so the road is off the tiles' edge (Y = 0)


def _tiles(dtm, **kw):
    x = np.arange(0.0, 200.0, 2.0)
    n = len(x)
    centre = np.column_stack([x, np.full(n, SHIFT)])  # stage frame: X east, Y south (left = north = -Y)
    args = dict(road_z=np.full(n, Z0), crossfall=np.zeros(n), verbose=False, zones=ZONES_LIGHT)
    tiles = build_tiles(dtm, Frame(OX, OY + SHIFT), centre, HW, "TarmacSmooth", **args, **kw)
    for t in tiles:  # Y back from the road's line
        t.positions[:, 1] -= SHIFT
    return tiles


def _centroids(tiles, name):
    c = [t.positions[t.materials[name]].mean(axis=1) for t in tiles if name in t.materials]
    c = np.vstack(c) if c else np.zeros((0, 3))
    return c[(c[:, 0] > 20) & (c[:, 0] < 180)]  # away from the line's ends


def test_mesh_edge_strip(dtm):
    n = N_MESH
    left, right = np.full(n, 0.4), np.full(n, 0.3)
    # the plain verge (no roadside profile): a row along the strip's outer side, heights on the straight blend
    tiles = _tiles(dtm, edge_strip=(left, right))
    strip, verge = _centroids(tiles, "verge_edge"), _centroids(tiles, "verge")
    out = np.abs(strip[:, 1]) - HW
    assert len(strip) > 400 and (out > 0).all()
    assert (out[strip[:, 1] < 0] < 0.4).all() and (out[strip[:, 1] > 0] < 0.3).all()  # left: north (-Y)
    assert ((np.abs(verge[:, 1]) - HW)[verge[:, 1] < 0] > 0.4).all()
    p = np.vstack([t.positions for t in tiles])
    mid = (p[:, 0] > 20) & (p[:, 0] < 180)
    row = p[mid & np.isclose(p[:, 1], -(HW + 0.4), atol=0.02)]
    assert len(row) > 100 and np.allclose(row[:, 2], Z0 + 0.4, atol=0.02)  # the cut rises 1:1: on the blend
    # with a lined ditch on the left: the lining wins there, the strip stays on the right
    one, om = np.ones(n), np.full(n, VERGE_MID)
    prof = (VergeProfile(np.full(n, -0.35), om, one), VergeProfile(np.full(n, np.nan), om, np.zeros(n)))
    look = (np.full(n, "ditch_concrete", dtype=object), np.full(n, None, dtype=object))
    lined = _tiles(dtm, verge_mid=prof, verge_look=look, edge_strip=(left, right))
    strip = _centroids(lined, "verge_edge")
    assert len(strip) > 200 and (strip[:, 1] > HW).all() and (strip[:, 1] < HW + 0.3).all()
    assert len(_centroids(lined, "ditch_concrete")) > 200


def test_mesh_painted_lines(dtm):
    n = N_MESH
    x = np.arange(0.0, 200.0, 2.0)
    centre = np.where(x < 100, 1, 2)  # dashed, then solid
    lines = RoadLines(np.ones(n, bool), np.ones(n, bool), centre, width=0.12, inset=0.15, dash=3.0, gap=9.0)
    tiles = _tiles(dtm, road_lines=lines)
    paint, road = _centroids(tiles, "road_line"), _centroids(tiles, "road_TarmacSmooth")
    y = paint[:, 1]
    edge = np.abs(np.abs(y) - (HW - 0.15 - 0.06)) < 0.06 + 1e-6
    mid = np.abs(y) < 0.06 + 1e-6
    assert len(paint) > 300 and (edge | mid).all()  # only on the lines
    assert (edge & (y < 0)).sum() > 100 and (edge & (y > 0)).sum() > 100  # both edges, all along
    xm = paint[mid, 0]
    solid = xm[xm > 104]
    assert len(np.unique(np.floor(solid))) >= 70  # solid: every metre of it
    dashed = xm[xm < 96]
    on = np.mod(dashed, 12.0)
    assert (on < 3.0 + 0.5).all() and len(dashed) > 20  # dashed: 3 m of every 12
    assert not (np.abs(np.abs(road[:, 1]) - (HW - 0.21)) < 0.05).any()  # the road around the lines, not on them
    assert len(road) > 1000
    # without lines, the road as before: five columns across, no paint
    plain = _tiles(dtm)
    assert not _centroids(plain, "road_line").size


def test_a_placed_run_s_ends_land_on_their_samples():
    """Ends written as lon/lat with 7 decimals come back on the centreline sample they were placed at, so the run
    covers it (one just short of it left the end sample out about half the time)."""
    from types import SimpleNamespace

    from pyproj import Transformer

    from acr_map_generator.core.stage import RoadsideRun

    cl = np.column_stack([700000 + np.arange(0.0, 400.1, 2.0), np.full(201, 6400000.0)])
    cl[:, 1] += 30 * np.sin(cl[:, 0] / 60)  # a bending road
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl, axis=0).T))]
    inv = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
    runs = []
    for a, b in ((7, 40), (63, 120), (150, 199)):
        ends = [[round(v, 7) for v in inv.transform(*cl[i])] for i in (a, b)]
        runs.append(RoadsideRun(kind="guardrail", side="left", start=ends[0], end=ends[1]))
    stage = SimpleNamespace(
        config=SimpleNamespace(roadside=SimpleNamespace(runs=runs)), area=SimpleNamespace(crs="EPSG:2154")
    )
    got = rs._metres(stage, cl, s)
    assert [(a, b) for a, b, _ in got] == [(s[7], s[40]), (s[63], s[120]), (s[150], s[199])]


def test_generate_places_nothing_while_no_kind_is_turned_on():
    """A stage without [roadside] (or with it off) shows every kind off in the app: Generate says so instead of
    placing every kind (RoadsideConfig's own defaults)."""
    from types import SimpleNamespace

    for cfg in (RoadsideConfig(), RoadsideConfig(enabled=True, ditches=False, guardrails=False, parapets=False,
                                                 walls=False, rockfaces=False, pavements=False, railings=False)):  # fmt: skip
        stage = SimpleNamespace(name="x_t", config=SimpleNamespace(roadside=cfg))
        with pytest.raises(ValueError, match="no roadside kind"):
            rs.generate_runs(stage)
    # kinds given (Place by terrain): whatever is ticked, but only run kinds
    stage = SimpleNamespace(name="x_t", config=SimpleNamespace(roadside=RoadsideConfig()))
    for bad in ([], ["moon"], ["ditches"]):
        with pytest.raises(ValueError, match="roadside kinds to place"):
            rs.generate_runs(stage, bad)


def test_the_3d_view_gets_what_stands_beside_the_road():
    """builds.ir_roadside: the Stage IR's roadside pieces per template (not its trees or buildings) with the preview
    meshes' file; the line props' stand-ins have their own look and material, inside their piece."""
    from acr_map_generator.builds import ir_roadside

    cl, hw, cf = road()
    placed = [
        {"kind": "wire_fence", "side": "right", "from_m": 100.0, "to_m": 120.0},
        {"kind": "crowd_barrier_line", "side": "left", "from_m": 20.0, "to_m": 30.0},
    ]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), seed="t", runs=placed, rule_kinds=set()
    )
    obj, meshes, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    tree = {"template": "acrmg_tree_x", "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": None}}
    got = ir_roadside({"objects": {**obj, "instances": obj["instances"] + [tree]}})
    assert got["file"] == "render/objects.glb"
    assert set(got["pieces"]) == {"acrmg_line_wire_fence", "acrmg_line_crowd_barrier_line"}
    assert len(got["pieces"]["acrmg_line_wire_fence"]) == 10 and all(
        len(p) == 10 for p in got["pieces"]["acrmg_line_wire_fence"]
    )
    for k in ("wire_fence", "wooden_fence", "crowd_barrier_line"):
        (pos, _n, _t), mat = rs.line_prop_mesh(k, rs.LINE_PROPS[k].seg)
        assert mat != "guardrail_metal" and pos[:, 0].min() >= -0.1 and pos[:, 0].max() <= rs.LINE_PROPS[k].seg + 0.2
    assert meshes["acrmg_line_wire_fence"][3] == "fence_wire"
    # the game's mesh each is drawn with, and where it stands in its piece
    assert set(got["models"]) == set(got["pieces"])
    barrier = got["models"]["acrmg_line_crowd_barrier_line"]
    assert barrier["mesh"] == rs.LINE_PROPS["crowd_barrier_line"].mesh
    assert barrier["at"] == [rs.LINE_PROPS["crowd_barrier_line"].shift, 0, 0, 0, 0, 0, 1, 1, 1, 1]
    assert ir_roadside({"objects": None}) is None


def test_the_3d_view_shows_the_drives_own_signs():
    from acr_map_generator.builds import ir_roadside

    def one(tpl: str, x: float) -> dict:
        return {"template": tpl, "transform": {"position": [x, 0, 0], "rotation": [0, 0, 0, 1], "scale": None}}

    objects = {"instances": [one("acrmg_rally_canopy_tent", 1.0)], "render": {"file": "render/objects.glb"}}
    main = {"objects": objects, "drive_objects": {"instances": [one("acrmg_rally_start", 2.0)]}}
    got = ir_roadside(main)["pieces"]
    assert set(got) == {"acrmg_rally_canopy_tent", "acrmg_rally_start"} and got["acrmg_rally_start"][0][0] == 2.0
    variant = {"drive_objects": {"instances": [one("acrmg_rally_start", 3.0), one("acrmg_rally_stop", 4.0)]}}
    got = ir_roadside(main, variant)["pieces"]  # that variant's, not the full stage's
    assert [p[0] for p in got["acrmg_rally_start"]] == [3.0] and "acrmg_rally_stop" in got
    assert set(ir_roadside({"objects": objects})["pieces"]) == {"acrmg_rally_canopy_tent"}  # no variants


def _ditch_left(terrain, **cfg):
    cl, hw, cf = road()
    ditch = [{"kind": "ditch", "side": "left", "from_m": 0.0, "to_m": 400.0}]
    plan = rs.plan_roadside(terrain, cl, hw, cf, RoadsideConfig(enabled=True, **cfg), runs=ditch)
    hold, grade = plan.lip_hold()
    return plan, HeldGround(terrain, cl, (hw, hw), cf, hold, grade), (cl, hw, cf)


def test_a_low_banks_ditch_lip_held_and_the_ground_behind_graded():
    """Beside a low bank (a field's edge the terrain model spills towards the road) the ditch's outer lip is held
    DITCH_RISE above the road and the ground behind graded at GRADE_SLOPE until it meets the terrain: no step anywhere,
    the road, the other side and the ground beyond as they are."""
    plan, g, _ = _ditch_left(Bank())
    hold, grade = plan.lip_hold()
    mid = slice(20, -20)
    assert np.allclose(hold[0][mid], 1.0) and np.allclose(grade[0][mid], 1.0) and not hold[1].any()
    e = np.full(200, OX + 200.0)
    o = np.linspace(-1.0, 9.0, 200)  # m beyond the left edge
    z, raw = g.sample(e, OY + HW + o), Bank().sample(e, OY + HW + o)
    assert np.allclose(z[o <= 0], raw[o <= 0])  # the road
    assert z[np.argmin(np.abs(o - 1.5))] == pytest.approx(Z0 + DITCH_RISE, abs=0.01)  # the lip
    assert (z[(o > 0) & (o <= 1.5)] <= Z0 + DITCH_RISE + 1e-9).all()
    behind = (o > 1.5) & (z < raw - 1e-6)
    assert np.allclose(z[behind], Z0 + DITCH_RISE + (o[behind] - 1.5) * GRADE_SLOPE)  # the graded slope
    assert np.allclose(z[o > 4.0], raw[o > 4.0])  # where it has met the terrain
    assert np.abs(np.diff(z)).max() < 0.1  # 5 cm apart: no step
    right = g.sample(e, OY - HW - o)
    assert np.allclose(right, Bank().sample(e, OY - HW - o))


def test_a_cut_into_a_hill_keeps_its_ditch_as_the_terrain_has_it():
    """A cut 1.5 m above the road at the lip (the ground rising 1:1) is a hill's, not a bank spilling over: nothing
    held; neither where a low bank has a steep face behind it that the graded slope would not meet."""
    plan, g, _ = _ditch_left(Terrain())
    assert (plan.ditch_depth["left"] > 0).all() and not g.held
    _, g, _ = _ditch_left(Terrain(cliff=True), walls=False, rockfaces=False)
    assert not g.held


def test_beside_tarmac_the_lip_is_held_in_a_cut_too():
    """A tarmac road's ditch keeps its lip at DITCH_RISE in front of any cut, the slope behind as steep as it takes to
    meet the terrain (no step at the end of its reach); gravel keeps the ditch as the terrain has it, and a low bank's
    slope stays GRADE_SLOPE."""
    cl, hw, cf = road()
    ditch = [{"kind": "ditch", "side": "left", "from_m": 0.0, "to_m": 400.0}]
    cfg = RoadsideConfig(enabled=True, walls=False, rockfaces=False)

    def held(terrain, tarmac):
        plan = rs.plan_roadside(terrain, cl, hw, cf, cfg, runs=ditch, tarmac=tarmac)
        return plan, HeldGround(terrain, cl, (hw, hw), cf, *plan.lip_hold(), plan.lip_slope())

    o = np.linspace(0.0, 9.0, 181)
    at = lambda g, x: g.sample(np.full(len(o), OX + x), OY + HW + o) - Z0  # noqa: E731
    half = cl[:, 0] - OX < 200.0  # tarmac, then gravel
    for terrain in (Terrain(), Terrain(cliff=True)):
        plan, g = held(terrain, half)
        z, raw = at(g, 100.0), at(terrain, 100.0)
        assert z[np.isclose(o, 1.5)] == pytest.approx(min(DITCH_RISE, raw[np.isclose(o, 1.5)][0]), abs=0.01)
        assert (z <= raw + 1e-9).all() and np.allclose(z[o >= 5.5], raw[o >= 5.5])
        steep = plan.lip_slope()[0][50]  # at x = 100
        assert GRADE_SLOPE < steep < 3.0 and np.abs(np.diff(z)).max() <= 0.05 * steep + 0.01  # the slope, no step
        assert np.allclose(at(g, 300.0), at(terrain, 300.0))  # gravel: as the terrain has it
        assert (np.abs(np.diff(plan.lip_hold()[0][0][20:-20])) < 0.5).all()  # faded where the surface changes
    plan, g = held(Bank(), np.ones(len(cl), bool))
    assert np.allclose(plan.lip_slope()[0], GRADE_SLOPE)
    _, low, _ = _ditch_left(Bank())
    assert np.allclose(at(g, 100.0), at(low, 100.0))
    assert held(Bank(), None)[0].lip_slope() is None


def test_the_held_slope_meets_the_terrain_before_another_leg_of_the_road():
    """Two legs of a hairpin side by side: the slope behind the lower one's lip has met the terrain where the ground is
    nearer the upper one, and no lip is held where there is no room for a slope."""
    x = np.arange(0.0, 100.0, 2.0)
    up = np.column_stack([x + OX, np.full(len(x), OY + 12.0)])
    tree = cKDTree(np.vstack([np.column_stack([x + OX, np.full(len(x), OY)]), up]))
    p = np.stack([np.column_stack([x + OX, np.full(len(x), OY + HW + d)]) for d in rs.OFFSETS], axis=1)
    rise = np.broadcast_to(rs.OFFSETS, (len(x), len(rs.OFFSETS)))  # 1:1
    need = rs._lip_need(p, rise, np.full(len(x), HW), tree)  # half way between the legs: 3 m beyond the edge
    assert np.allclose(need, (3.5 - DITCH_RISE) / (3.0 - 1.5))
    close = cKDTree(np.vstack([tree.data[: len(x)], up - [0.0, 4.0]]))
    assert np.isnan(rs._lip_need(p, rise, np.full(len(x), HW), close)).all()


def test_no_lip_held_at_a_side_roads_mouth():
    plan, _, _ = _ditch_left(Bank())
    plan.excluded["left"][90:110] = True
    hold, _ = plan.lip_hold()
    assert not hold[0][90:110].any() and hold[0][50:80].all()


@pytest.fixture(scope="module")
def bank_dtm(tmp_path_factory) -> Raster:
    path = tmp_path_factory.mktemp("dtm") / "bank.tif"
    w, h, res = 600, 200, 0.5
    cols, rows = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
    e, n = OX - 50 + cols * res, OY + 50 - rows * res
    with rasterio.open(
        path, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32", crs="EPSG:25831",
        transform=from_origin(OX - 50, OY + 50, res, res),
    ) as dst:  # fmt: skip
        dst.write(Bank().sample(e, n).astype("float32"), 1)
    return Raster(path)


def test_the_mesh_and_the_fences_stand_on_the_held_ground(bank_dtm):
    """The terrain mesh drawn on the held ground: the ditch's lip and the graded slope behind it in the mesh, and a
    fence placed beside the ditch stands on that slope, at the mesh's height."""
    plan, _, (cl, hw, cf) = _ditch_left(Bank())
    hold, grade = plan.lip_hold()
    g = HeldGround(bank_dtm, cl, (hw, hw), cf, hold, grade)
    tiles = build_tiles(
        g, Frame(OX, OY), cl[:, :2] - [OX, OY], HW, "TarmacSmooth", road_z=cl[:, 2], crossfall=cf, verbose=False,
        zones=ZONES_LIGHT, verge_mid=plan.verge_mid(),
    )  # fmt: skip
    p = np.vstack([t.positions for t in tiles])
    mid = (p[:, 0] > 50) & (p[:, 0] < 230)  # within the raster, away from the ditch's ends
    north = -p[:, 1] - HW  # m beyond the left edge (stage Y is south)
    lip = p[mid & np.isclose(north, 1.5, atol=0.05)]
    assert len(lip) > 100 and np.allclose(lip[:, 2], Z0 + DITCH_RISE, atol=0.02)
    slope = p[mid & (north > 1.6) & (north < 3.5)]  # the grid's points on the graded slope (3 m out)
    assert len(slope) > 100
    assert np.allclose(slope[:, 2], Z0 + DITCH_RISE + (north[mid & (north > 1.6) & (north < 3.5)] - 1.5) * GRADE_SLOPE,
                       atol=0.02)  # fmt: skip
    placed = [{"kind": "wooden_fence", "side": "left", "from_m": 100.0, "to_m": 300.0}]
    plan2 = rs.plan_roadside(Bank(), cl, hw, cf, RoadsideConfig(enabled=True), runs=placed, rule_kinds={"ditch"})
    obj, _, _ = rs.build_objects(plan2, Bank(), cl, hw, cf, (OX, OY), 0.0, 400.0, g)
    lp = rs.LINE_PROPS["wooden_fence"]
    pos = np.array([i["transform"]["position"] for i in obj["instances"] if i["template"] == "acrmg_line_wooden_fence"])
    pos = pos[pos[:, 0] < 240]  # within the raster (250 m east)
    assert len(pos) > 40
    want = Z0 + DITCH_RISE + (lp.offset - 1.5) * GRADE_SLOPE - lp.sink
    assert np.allclose(pos[:, 1], want, atol=0.02)


def test_pieces_of_runs_starting_in_the_same_metre_get_their_own_ids():
    cl, hw, cf = road()
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True))
    g = next(r for r in plan.runs if r["kind"] == "guardrail")
    plan.runs.append({**g, "from_m": g["from_m"] + 0.4})  # overlapping, and in the same metre: alike names
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    ids = [i["id"] for i in obj["instances"]]
    assert len(ids) == len(set(ids))
    assert any(i.endswith("-2") for i in ids)  # the repeats renamed, the first ones kept


def test_tape_along_the_road_keeps_its_distance_from_the_edge():
    """A tape_line runs beyond the road's edge, has no pieces of the game's, and is the rally day's tape in the build."""
    cl, hw, cf = road()
    s = np.arange(len(cl)) * float(np.hypot(*(cl[1, :2] - cl[0, :2])))
    wide = hw + 2.0 * (s > 200)  # the road widens: the tape goes out with it
    for side, sign in (("left", 1.0), ("right", -1.0)):
        for a, half in ((100.0, HW), (240.0, HW + 2.0)):
            p = rs.tape_points(cl, wide, s, side, a, a + 40.0, 3.0)
            assert np.allclose(rs.along(cl, s, p)[1], sign * (half + 3.0), atol=0.05) and len(p) == 11
    p = rs.tape_points(cl, hw, s, "left", 0.0, 40.0, None)
    assert np.allclose(rs.along(cl, s, p)[2], HW + rs.TAPE_OFFSET, atol=0.05)
    run = {"kind": "tape_line", "side": "left", "from_m": 100.0, "to_m": 140.0, "offset_m": 3.0}
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), runs=[run], rule_kinds=set())
    assert plan.runs == [run]
    obj, meshes, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert obj is None and not meshes and len(lines) == 1


def test_tape_inside_a_tight_bend_does_not_turn_back():
    th = np.linspace(0, np.pi, 80)
    cl = np.vstack(
        [
            np.column_stack([np.arange(-40, 0, 1.0), np.zeros(40)]),
            np.column_stack([8 * np.sin(th), 8 - 8 * np.cos(th)]),  # a hairpin to the left, 8 m
            np.column_stack([np.arange(-1, -41, -1.0), np.full(40, 16.0)]),
        ]
    )
    cl = np.column_stack([cl, np.zeros(len(cl))])
    s = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(cl[:, :2], axis=0).T))])
    half = np.full(len(cl), 3.0)
    p = rs.tape_points(cl, half, s, "left", 0.0, float(s[-1]), 4.0)
    assert len(p) and rs.along(cl, s, p)[2].min() > 6.6
    assert len(rs.tape_points(cl, half, s, "left", 0.0, float(s[-1]), 8.0)) == 0  # no room for it in there


def test_a_tape_stands_three_metres_out_at_most():
    from acr_map_generator.core.stage import RoadsideRun

    ends = {"side": "left", "start": [2.0, 45.0], "end": [2.001, 45.0]}
    far = [RoadsideRun(kind="tape_line", offset_m=m, **ends).offset_m for m in (0.0, 1.5, 7.0)]
    assert far == [0.0, 1.5, 3.0]
    assert RoadsideRun(kind="wire_fence", offset_m=7.0, **ends).offset_m == 7.0
    with pytest.raises(ValueError):
        RoadsideRun(kind="wire_fence", offset_m=0.0, **ends)


def test_a_tape_along_the_road_has_a_color(monkeypatch):
    from acr_map_generator.core.stage import RoadsideRun, set_roadside_runs

    ends = {"side": "left", "start": [2.0, 45.0], "end": [2.001, 45.0]}
    assert 'color = "green"' in set_roadside_runs("", [{"kind": "tape_line", "color": "green", **ends}])
    with pytest.raises(ValueError):
        RoadsideRun(kind="wire_fence", color="green", **ends)
    cl, hw, cf = road()
    s = np.arange(len(cl)) * float(np.hypot(*(cl[1, :2] - cl[0, :2])))
    run = {"kind": "tape_line", "side": "left", "from_m": 100.0, "to_m": 140.0, "offset_m": 1.0, "color": "green"}
    monkeypatch.setattr(rs, "runs_in_metres", lambda *a: ([run], []))
    stage = type("S", (), {"config": type("C", (), {"roadside": type("R", (), {"runs": [1]})})})
    (tape,) = rs.tape_lines(stage, cl, hw, s, 0.0, 120.0)  # the part built only
    assert (tape["kind"], tape["color"], len(tape["line"])) == ("tape", "green", 6)


def _barbed(monkeypatch, poles, seed=1, run=None):
    """The rally day of a barbed_wire run from 100 to 200 m on the left of a straight road: (its object, the IR block,
    preview meshes); the ground rises 1 m in 10 m to the east."""
    from acr_map_generator.export import rally_objects as ro
    from acr_map_generator.export.rally import Track

    cl, hw, cf = road()
    s = np.arange(len(cl)) * 2.0
    run = run or {"kind": "barbed_wire", "side": "left", "from_m": 100.0, "to_m": 200.0, "depth_m": None,
                  "finish": None, "offset_m": None, "color": None, "poles": poles}  # fmt: skip
    monkeypatch.setattr(rs, "runs_in_metres", lambda *a: ([run], []))
    stage = type("S", (), {"config": type("C", (), {"roadside": type("R", (), {"runs": [1]})})})
    (o,) = rs.tape_lines(stage, cl, hw, s, 0.0, 400.0)
    track = Track(cl, (hw, hw), cf, Terrain())
    block, meshes = ro.build([o], track, (OX, OY), seed=seed, stand=lambda xy: Z0 + (xy[:, 0] - OX) / 10)
    return o, block, meshes


def test_barbed_wire_beyond_a_bend_keeps_its_gap():
    """Beyond the edge of a bend the line's points are a little more than the gap apart (they are a gap apart along
    the road): the poles are spread along it a gap apart at most, not one more between each two."""
    from acr_map_generator.export import rally_objects as ro
    from acr_map_generator.export.rally import Track

    cl, hw, cf = road()
    gap = rs.BARBED_GAP["post"]
    a = np.arange(21) * gap * 1.03 / 60.0  # 20 steps of 1.03 gaps on an arc of 60 m
    line = np.column_stack([OX + 100 + 60 * np.sin(a), OY + 20 + 60 * (1 - np.cos(a))])
    o = {"kind": "barbed_wire", "line": line, "poles": "post", "run": 0}
    track = Track(cl, (hw, hw), cf, Terrain())
    block, _ = ro.build([o], track, (OX, OY), seed=1, stand=lambda xy: np.full(len(xy), Z0))
    ids = block["templates"]["acrmg_rally_barbed_0"]["acr_tape"]["poles"]
    inst = {i["id"]: i for i in block["instances"]}
    foot = np.array([inst[i]["transform"]["position"] for i in ids])
    d = np.hypot(*np.diff(foot[:, [0, 2]], axis=0).T)
    assert len(ids) == 22 and d.max() <= gap + 1e-3 and d.min() > 0.9 * gap


def _turned(q, v):
    x, y, z, w = q
    q, v = np.array([x, y, z]), np.asarray(v, float)
    return v + 2 * np.cross(q, np.cross(q, v) + w * v)


@pytest.mark.parametrize("poles", ["branch", "post", None])
def test_barbed_wire_is_the_games_on_its_poles(monkeypatch, poles):
    """A barbed_wire run: its poles every gap m at most, each the game's branch (of three sizes) or post, turned and
    leant its own way, knocked over; the game's barbed wire tape tied at their tops, a single wire drawn where it is not."""
    from acr_map_generator.export import rally_objects as ro

    kind = poles or "branch"
    o, block, meshes = _barbed(monkeypatch, poles)
    assert (o["kind"], o["poles"], o["run"]) == ("barbed_wire", kind, 0)
    gap = rs.BARBED_GAP[kind]
    tpl, inst = block["templates"], {i["id"]: i for i in block["instances"]}
    assert len(inst) == len(block["instances"]) and set(tpl) == set(meshes)
    assert block["rally"] == {"barbed_wire": 1}
    tape = tpl["acrmg_rally_barbed_0"]
    t = tape["acr_tape"]
    assert t["class"] == ro.BARBED_CLASS and t["tension"] == 0.6 and "material" not in t
    assert tape["acr_strip"] | {"line": None} == {"texture": "render/barbed_wire.dds", "height_m": 0.02,
                                                  "repeat_m": 0.5, "line": None}  # fmt: skip
    assert meshes["acrmg_rally_barbed_0"][-1] == "rally_wire" and tape["decor"] and "acr_render" not in tape
    ids = t["poles"]
    assert ids == [f"rally_barbed_0_{k}" for k in range(len(ids))] and all(i in inst for i in ids)
    assert np.ceil(100 / gap) + 1 <= len(ids) <= np.ceil(100 / gap) + 2
    at = inst["rally_barbed_0"]["transform"]["position"]
    foot = np.array([inst[i]["transform"]["position"] for i in ids])
    assert np.hypot(*np.diff(foot[:, [0, 2]], axis=0).T).max() <= gap + 1e-3
    assert np.allclose(foot[:, 1], Z0 + foot[:, 0] / 10, atol=1e-3)  # on the ground
    assert np.allclose(-foot[:, 2], HW + rs.TAPE_OFFSET, atol=0.05)  # beyond the left edge
    lean = 8.0 if kind == "branch" else 5.0
    sizes = set()
    for k, i in enumerate(ids):
        p = inst[i]
        g = tpl[p["template"]]
        assert g["knock_over"] and g["on_road"] and g["decor"] and p["transform"]["scale"] is None
        if kind == "branch":
            sc = int(p["template"].removeprefix("acrmg_rally_barbed_branch_")) / 100
            sizes.add(sc)
            r = g["acr_render"]
            assert r["mesh"] == ro.BRANCH and g["mass_kg"] == 150
            assert r["transform"]["position"] == pytest.approx([0, 0.53241 * sc, 0], abs=1e-5)
            assert r["transform"]["scale"] == pytest.approx([sc] * 3)
            up = 1.06482 * sc
        else:
            r = g["acr_render"]
            assert p["template"] == "acrmg_rally_barbed_post" and "mass_kg" not in g
            assert r["mesh"].endswith("SM_SmallFencesPole4") and r["transform"]["position"] == [0, 0, 0]
            assert r["materials"] == ["/Game/Props/Fences/SmallFencesPoles/MI_WoodenFenceXfrobaziySisteron"]
            up = 1.1285
        q = p["transform"]["rotation"]
        tilt = np.degrees(np.arccos(np.clip(_turned(q, [0, 1, 0])[1], -1, 1)))
        assert tilt <= lean + 1e-3
        tie = np.array(p["transform"]["position"]) + _turned(q, [0, up, 0])
        assert np.allclose(np.array(at) + t["ties"][k], tie, atol=1e-3)
    assert kind != "branch" or len(sizes) > 1
    # the wire drawn: the top one's line, from the first pole's tie to the last's
    line = np.array(tape["acr_strip"]["line"])
    assert np.allclose(line[[0, -1]], np.array(t["ties"])[[0, -1]] - [0, ro.BARBED_ROWS[0] - 0.01, 0], atol=2e-3)
    # the same for the seed, another for another
    again = _barbed(monkeypatch, poles)[1]
    assert again == block
    other = _barbed(monkeypatch, poles, seed=2)[1]
    assert [i["transform"]["rotation"] for i in other["instances"]] != [
        i["transform"]["rotation"] for i in block["instances"]
    ]


def test_barbed_wire_texture_is_written(tmp_path):
    from acr_map_generator.export import rally_objects as ro

    n = ro.write_barbed(tmp_path)
    f = tmp_path / "render" / "barbed_wire.dds"
    assert f.read_bytes()[:4] == b"DDS " and n == f.stat().st_size


def test_safety_net_is_the_games_netting_on_wooden_stakes(monkeypatch):
    """A safety_net run: a wooden stake every 6 m at most, turned and leant a little its own way, knocked over; the
    game's safety netting (BC_LargeTapeActor, its own orange) tied 1 m above the ground on each, a band drawn where it
    is not."""

    run = {"kind": "safety_net", "side": "left", "from_m": 100.0, "to_m": 200.0, "depth_m": None, "finish": None,
           "offset_m": None, "color": None, "poles": None}  # fmt: skip
    o, block, meshes = _barbed(monkeypatch, None, run=run)
    assert (o["kind"], o["run"]) == ("safety_net", 0)
    tpl, inst = block["templates"], {i["id"]: i for i in block["instances"]}
    assert len(inst) == len(block["instances"]) and set(tpl) == set(meshes)
    assert block["rally"] == {"safety_net": 1}
    net = tpl["acrmg_rally_net_0"]
    t = net["acr_tape"]
    assert t["class"] == "/Game/Data/Environments/Common/BC_LargeTapeActor" and t["tension"] == 0.6
    assert "material" not in t  # the class's own orange
    assert net["acr_strip"] | {"line": None} == {"texture": "render/safety_net.dds", "height_m": 0.8,
                                                 "repeat_m": 0.5, "line": None}  # fmt: skip
    assert meshes["acrmg_rally_net_0"][-1] == "rally_net" and net["decor"] and "acr_render" not in net
    ids = t["poles"]
    assert ids == [f"rally_net_0_{k}" for k in range(len(ids))] and all(i in inst for i in ids)
    assert len(ids) == np.ceil(100 / rs.NET_GAP) + 1
    at = inst["rally_net_0"]["transform"]["position"]
    foot = np.array([inst[i]["transform"]["position"] for i in ids])
    assert np.hypot(*np.diff(foot[:, [0, 2]], axis=0).T).max() <= rs.NET_GAP + 1e-3
    assert np.allclose(foot[:, 1], Z0 + foot[:, 0] / 10, atol=1e-3)  # on the ground
    assert np.allclose(-foot[:, 2], HW + rs.TAPE_OFFSET, atol=0.05)  # beyond the left edge
    for k, i in enumerate(ids):
        p = inst[i]
        g = tpl[p["template"]]
        assert p["template"] == "acrmg_rally_stake" and g["knock_over"] and g["decor"]
        assert g["acr_render"]["mesh"].endswith("SM_WoodenNarrowBeamShort")
        q = p["transform"]["rotation"]
        assert np.degrees(np.arccos(np.clip(_turned(q, [0, 1, 0])[1], -1, 1))) <= 3.0 + 1e-3
        tie = np.array(p["transform"]["position"]) + _turned(q, [0, 1.0, 0])
        assert np.allclose(np.array(at) + t["ties"][k], tie, atol=1e-3)
        assert tie[1] - p["transform"]["position"][1] > 0.99  # 1 m up, leant a little
    # the band hangs from the ties, a little lower between them
    line = np.array(net["acr_strip"]["line"])
    assert np.allclose(line[[0, -1]], np.array(t["ties"])[[0, -1]], atol=2e-3)
    assert line[2, 1] < (t["ties"][0][1] + t["ties"][1][1]) / 2 - 0.05
    assert _barbed(monkeypatch, None, run=run)[1] == block  # the same for the seed


def test_safety_net_texture_is_written(tmp_path):
    from acr_map_generator.export import rally_objects as ro

    n = ro.write_net(tmp_path)
    f = tmp_path / "render" / "safety_net.dds"
    assert f.read_bytes()[:4] == b"DDS " and n == f.stat().st_size


def test_safety_net_from_the_file_to_the_build():
    from acr_map_generator.core.stage import RoadsideConfig, RoadsideRun, set_roadside_runs

    ends = {"side": "left", "start": [2.0, 45.0], "end": [2.001, 45.0]}
    text = set_roadside_runs("", [{"kind": "safety_net", "offset_m": 4.0, **ends}])
    import tomllib

    (run,) = RoadsideConfig(**tomllib.loads(text)["roadside"]).runs
    assert (run.kind, run.offset_m) == ("safety_net", 4.0)
    with pytest.raises(ValueError):
        RoadsideRun(kind="safety_net", poles="post", **ends)
    with pytest.raises(ValueError):
        RoadsideRun(kind="safety_net", color="red", **ends)
    with pytest.raises(ValueError):
        RoadsideRun(kind="safety_net", offset_m=0.2, **ends)
    cl, hw, cf = road()
    r = {"kind": "safety_net", "side": "right", "from_m": 100.0, "to_m": 140.0, "offset_m": 2.0}
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), runs=[r], rule_kinds=set())
    assert plan.runs == [r]
    obj, meshes, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert obj is None and not meshes and len(lines) == 1 and len(lines[0]["line"]) > 1


def test_barbed_wire_keeps_its_poles_from_the_file_to_the_build():
    from acr_map_generator.core.stage import RoadsideConfig, RoadsideRun, set_roadside_runs

    ends = {"side": "left", "start": [2.0, 45.0], "end": [2.001, 45.0]}
    text = set_roadside_runs("", [{"kind": "barbed_wire", "poles": "post", "offset_m": 4.0, **ends}])
    assert 'kind = "barbed_wire"' in text and 'poles = "post"' in text
    import tomllib

    (run,) = RoadsideConfig(**tomllib.loads(text)["roadside"]).runs
    assert (run.kind, run.poles, run.offset_m) == ("barbed_wire", "post", 4.0)
    assert RoadsideRun(kind="barbed_wire", **ends).poles is None  # branches
    assert RoadsideRun(kind="barbed_wire", offset_m=7.0, **ends).offset_m == 7.0  # as the fences, not the tape
    with pytest.raises(ValueError):
        RoadsideRun(kind="tape_line", poles="post", **ends)
    with pytest.raises(ValueError):
        RoadsideRun(kind="barbed_wire", poles="pylon", **ends)
    with pytest.raises(ValueError):
        RoadsideRun(kind="barbed_wire", offset_m=0.2, **ends)
    # placed by hand: as it is in the plan, a line on the map, no pieces of the roadside's own
    cl, hw, cf = road()
    r = {"kind": "barbed_wire", "side": "right", "from_m": 100.0, "to_m": 140.0, "offset_m": 2.0, "poles": "post"}
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), runs=[r], rule_kinds=set())
    assert plan.runs == [r]
    obj, meshes, lines = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert obj is None and not meshes and len(lines) == 1 and lines[0]["poles"] == "post"


class Hill(Terrain):
    """The road of Terrain climbing 10 % eastwards, the ground with it."""

    def sample(self, e, n):
        return super().sample(e, n) + (np.asarray(e, float) - OX) / 10


def _blocks(side="left", a=100.0, b=200.0, **cfg):
    from acr_map_generator.core.stage import RoadsideConfig

    cl, hw, cf = road()
    cl[:, 2] += (cl[:, 0] - OX) / 10
    r = {"kind": "concrete_block", "side": side, "from_m": a, "to_m": b}
    plan = rs.plan_roadside(Hill(), cl, hw, cf, RoadsideConfig(enabled=True, **cfg), runs=[r], rule_kinds=set())
    return plan, r, *rs.build_objects(plan, Hill(), cl, hw, cf, (OX, OY), 0.0, 400.0)


@pytest.mark.parametrize("side", ["left", "right"])
def test_concrete_blocks_stand_along_the_edge_with_gaps(side):
    from acr_map_generator.export import concrete_blocks as cb

    plan, r, obj, meshes, lines = _blocks(side)
    assert plan.runs == [r] and len(lines) == 1
    inst = obj["instances"]
    assert len(inst) == round((100 + cb.GAP) / (cb.LENGTH + cb.GAP))
    assert set(obj["templates"]) == set(meshes) == {i["template"] for i in inst}
    assert all(a["template"] != b["template"] for a, b in zip(inst, inst[1:]))
    tf = [i["transform"] for i in inst]
    x = np.array([t["position"][0] for t in tf])
    gaps = np.diff(x) - cb.LENGTH
    assert gaps.min() > 0.35 and gaps.max() < 0.65
    assert x[0] - cb.LENGTH / 2 > 99.9 and x[-1] + cb.LENGTH / 2 < 200.1  # from end to end
    sg = 1 if side == "left" else -1
    out = np.array([-t["position"][2] for t in tf]) * sg - HW  # its middle, m beyond the edge
    assert out.min() >= rs.PARAPET_FOOT + cb.THICK / 2 - 1e-3 and out.max() <= rs.PARAPET_FOOT + cb.THICK / 2 + 0.041
    turned = 0
    for t in tf:
        assert t["scale"] is None
        along, up = (_qrot(t["rotation"], np.array(v, float)) for v in ([1, 0, 0], [0, 1, 0]))
        assert along[1] / along[0] == pytest.approx(0.1, abs=5e-3)  # up the road's grade, either way round
        assert up[1] > 0.99 and abs(up[2]) < 0.01  # upright across the road
        turned += along[0] < 0
    assert 0 < turned < len(tf)
    assert _blocks(side)[2] == obj  # the same every build
    for name, t in obj["templates"].items():
        (shape,) = t["bodies"][0]["shapes"]
        assert t["acr_texture"] == cb.TEXTURE and shape["acr_wall"] == "PM_WallConcrete"
        pos, dim, mid = meshes[name][0], shape["dimensions"], np.array(shape["transform"]["position"])
        half = np.array([dim["width"], dim["height"], dim["length"]]) / 2
        assert np.allclose(pos.min(axis=0), mid - half) and np.allclose(pos.max(axis=0), mid + half)


def test_concrete_blocks_keep_a_level_shoulder_and_the_rules_off_it():
    from acr_map_generator.core.stage import RoadsideConfig

    plan, *_ = _blocks()
    k = (plan.s >= 100) & (plan.s <= 200)
    assert plan.blocks["left"][k].all() and not plan.blocks["right"].any()
    assert np.allclose(plan.verge_mid()[0].dz[k], rs.SHOULDER_DZ)
    cl, hw, cf = road()
    r = {"kind": "concrete_block", "side": "left", "from_m": 100.0, "to_m": 200.0}
    kinds = {"ditch", "guardrail", "parapet", "wall", "rockface"}
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), runs=[r], rule_kinds=kinds)
    for m in (plan.guardrail, plan.parapet):
        assert not m["left"][k].any()
    for m in (plan.ditch_depth, plan.wall_height, plan.rockface):
        assert not (m["left"][k] > 0).any()


def test_concrete_blocks_in_a_hairpin_do_not_overlap():
    from acr_map_generator.export import concrete_blocks as cb

    t = np.linspace(0, np.pi, 40)
    line = np.column_stack([6 * np.cos(t), 6 * np.sin(t)])  # a turn of 6 m where they stand
    out = rs._blocks(line, np.random.default_rng(1))
    mid = np.array([c for _, c, *_ in out])
    assert np.linalg.norm(np.diff(mid, axis=0), axis=1).min() > cb.LENGTH + 0.1
    for m in (0.6, 1.5, 2.6, 3.4, 3.6):  # short runs: one or two, not squeezed
        got = rs._blocks(np.array([[0.0, 0.0], [m, 0.0]]), np.random.default_rng(2))
        assert len(got) == (1 if m < 3.3 else 2), m


def test_concrete_block_meshes_and_texture(tmp_path):
    import json
    import struct

    from acr_map_generator.export import concrete_blocks as cb
    from acr_map_generator.export.gltf import write_glb_meshes

    assert cb.SHARES.sum() == pytest.approx(1)
    for v in range(len(cb.VARIANTS)):
        pos, nrm, tri, uv = cb.block_mesh(v)
        assert len(tri) < 220 and len(pos) == len(nrm) == len(uv)
        a, b, c = (pos[tri[:, i]] for i in range(3))
        n = np.cross(b - a, c - a)
        assert ((n * nrm[tri[:, 0]]).sum(axis=1) > 0).all()  # wound around its normal
        # closed but for its underside, all of it facing out: each edge is another triangle's, the other way round
        corner = [[tuple(q) for q in pos[t].round(6)] for t in tri]
        edges = [(q[k], q[(k + 1) % 3]) for q in corner for k in range(3)]
        assert len(set(edges)) == len(edges)
        assert all(max(p[1], q[1]) < 1e-6 - cb.FOOTING for p, q in set(edges) - {(q, p) for p, q in edges})
        assert np.einsum("ij,ij->i", a, np.cross(b, c)).sum() > 0
        assert (uv[:, 1] >= v / 4).all() and (uv[:, 1] <= (v + 1) / 4).all()  # in its own band
        assert pos.min(axis=0) == pytest.approx([-cb.LENGTH / 2, -cb.FOOTING, -cb.THICK / 2])
        assert pos.max(axis=0) == pytest.approx([cb.LENGTH / 2, cb.HEIGHT, cb.THICK / 2])
        up = n[:, 1] / np.linalg.norm(n, axis=1)
        area = np.linalg.norm(n, axis=1) / 2
        assert area[up > 0.999].sum() > 0.85 * cb.LENGTH * cb.THICK  # level but for its edges and the broken pieces
        assert area[(up > 0.05) & (up < 0.999)].sum() < 0.13  # ... which are small
        # the bare concrete of a broken piece is to scale, not drawn out into stripes
        px = uv * cb.SIZE
        raw = (px[tri, 0].min(axis=1) > cb.HALF) & ((px[tri, 1].min(axis=1) - v * cb.BAND) > cb.CAP) & (area > 2e-4)
        assert raw.any()
        for t in tri[raw]:
            e, w = pos[t[1:]] - pos[t[0]], px[t[1:]] - px[t[0]]
            x = e[0] / np.linalg.norm(e[0])
            y = np.cross(np.cross(e[0], e[1]), x)
            flat = e @ np.column_stack([x, y / np.linalg.norm(y)])
            big, small = np.linalg.svd(np.linalg.solve(flat, w), compute_uv=False)
            assert big < 1.2 * small
    n = cb.write_texture(tmp_path)
    f = tmp_path / cb.TEXTURE
    assert f.read_bytes()[:4] == b"DDS " and n == f.stat().st_size < 800_000
    img = cb.atlas().astype(float).mean(axis=2)
    light = [img[k * cb.BAND : k * cb.BAND + 90, : cb.HALF].mean() for k in range(4)]
    assert light[0] > light[1] > light[2] > light[3] + 30  # more worn, darker; the last one bare
    m = cb.block_mesh(0)
    write_glb_meshes(tmp_path / "o.glb", {"a": (*m[:3], "x", m[3]), "b": (*rs.wall_mesh(), "y")})
    d = (tmp_path / "o.glb").read_bytes()
    j = json.loads(d[20 : 20 + struct.unpack("<I", d[12:16])[0]])
    assert ["TEXCOORD_0" in g["primitives"][0]["attributes"] for g in j["meshes"]] == [True, False]


def test_concrete_blocks_from_the_file():
    import tomllib

    from acr_map_generator.core.stage import RoadsideConfig, set_roadside_runs

    ends = {"side": "left", "start": [2.0, 45.0], "end": [2.001, 45.0]}
    (run,) = RoadsideConfig(
        **tomllib.loads(set_roadside_runs("", [{"kind": "concrete_block", **ends}]))["roadside"]
    ).runs
    assert run.kind == "concrete_block" and run.offset_m is None


def test_a_spectator_keeps_its_simple_shape_in_the_3d_view():
    from acr_map_generator.builds import ir_roadside
    from acr_map_generator.export import rally_objects as ro

    name, pose = sorted(ro.everyone())[0]
    templates = ro.templates(["parked_car_sedan_blue"], [(name, pose)])
    place = {"position": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": None}
    objects = {
        "templates": templates,
        "instances": [{"template": k, "transform": place} for k in templates],
        "render": {"file": "render/objects.glb"},
    }
    got = ir_roadside({"objects": objects})
    assert len(got["pieces"]) == 2 and list(got["models"]) == ["acrmg_rally_parked_car_sedan_blue"]
    assert got["models"]["acrmg_rally_parked_car_sedan_blue"]["materials"][0].endswith("MI_SedanBMainBlue")


def _paved(sides, width=2.0, a=90.0, b=240.0):
    from acr_map_generator.process.pavements import Run

    s = np.arange(a, b + 1)
    return {side: [Run(a, b, 0.12, width, s, s * 0 + HW)] if side in sides else [] for side in ("left", "right")}


BRIDGE = [{"from_m": 100.0, "to_m": 230.0}]


def test_a_bridge_has_a_railing_behind_its_pavement():
    """On the side with a pavement a railing at its back, over the bridge; a guardrail on the other, or on both with
    the railings off."""
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, structures=BRIDGE, pavements=_paved({"left"}))
    on = (plan.s >= 100) & (plan.s <= 230)
    assert (plan.railing["left"] == on).all() and not plan.guardrail["left"].any()
    assert plan.guardrail["right"][on].all() and not plan.railing["right"].any()
    obj, meshes, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    mine = [i["transform"] for i in obj["instances"] if i["id"].startswith("railing_left")]
    assert len(mine) == 130 / rs.railings.SEG
    assert all(t["scale"] is None or t["scale"][0] == pytest.approx(1, abs=0.05) for t in mine)
    assert rs.RAILING_TEMPLATE + "bars_metal" in meshes
    at = HW + 2.0 - rs.AT_BACK
    for t in mine:
        assert -t["position"][2] == pytest.approx(at, abs=0.01)  # the deck's edge
        assert t["position"][1] == pytest.approx(Z0 + 0.12, abs=0.05)  # on the pavement
    off = cfg.model_copy(update={"railings": False})
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, off, structures=BRIDGE, pavements=_paved({"left"}))
    assert plan.guardrail["left"][on].all() and not plan.railing["left"].any()


@pytest.mark.parametrize("width", [1.2, 2.5, 4.3])
def test_a_bridges_railing_is_at_the_back_of_its_pavement(width):
    cl, hw, cf = road()
    for bridge, at in ((BRIDGE, width), ([], min(width, rs.VERGE))):  # the level ground goes no further off a bridge
        runs = [{"kind": "railing", "side": "right", "from_m": 110.0, "to_m": 220.0}]
        plan = rs.plan_roadside(
            Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=bridge, runs=runs,
            pavements=_paved({"right"}, width=width),
        )  # fmt: skip
        obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
        out = {round(i["transform"]["position"][2] - HW, 2) for i in obj["instances"] if "railing" in i["id"]}
        assert out == {round(at - rs.AT_BACK, 2)}


@pytest.mark.parametrize("kind", ["railing", "parapet"])
def test_the_rest_of_a_bridge_keeps_its_guardrail_beside_a_short_railing(kind):
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)

    def guarded(a, b):
        runs = [{"kind": kind, "side": "left", "from_m": a, "to_m": b}]
        plan = rs.plan_roadside(
            Terrain(), cl, hw, cf, cfg, structures=BRIDGE, runs=runs, rule_kinds={"guardrail"},
        )  # fmt: skip
        return set(plan.s[plan.guardrail["left"]].tolist())

    on = {float(m) for m in range(100, 231, 2)}
    assert guarded(80.0, 110.0) & on == {m for m in on if m >= 110} and 236.0 in guarded(80.0, 110.0)
    assert not guarded(100.0, 230.0)  # nor an approach to a railing all along


def test_the_rally_days_things_keep_clear_of_the_railings_the_build_puts(monkeypatch):
    from types import SimpleNamespace

    from acr_map_generator.export import rally_objects
    from acr_map_generator.process import pavements, scenery

    told = {}
    monkeypatch.setattr(pavements, "load_pavements", lambda area: "measured")
    monkeypatch.setattr(pavements, "load_guards", lambda area: {})
    monkeypatch.setattr(scenery, "rock_at", lambda stage: None)
    monkeypatch.setattr(rs, "plan_roadside", lambda *a, **kw: told.update(kw) or SimpleNamespace(runs=[]))
    stage = SimpleNamespace(name="x", area=None, config=SimpleNamespace(roadside=RoadsideConfig(enabled=True)))
    way = SimpleNamespace(cl=None, s=None, hl=None, hr=None, cf=None, props={}, pavements=None)
    rally_objects._runs(stage, way, None, [], 0.0)
    assert told["walked"] == "measured"


@pytest.mark.parametrize(
    ("kinds", "bridges", "used"),
    [
        ({}, [], True),
        ({"pavements": False}, [{"from_m": 10.0, "to_m": 18.0}], True),
        ({"pavements": False}, [], False),
        ({"pavements": False, "railings": False}, [{"from_m": 10.0, "to_m": 18.0}], True),
        ({"pavements": False, "railings": False, "parapets": False}, [{"from_m": 10.0, "to_m": 18.0}], False),
        ({"runs": []}, [{"from_m": 10.0, "to_m": 18.0}], False),
    ],
)
def test_a_build_reads_the_bridges_edges_for_the_rules_railings_and_parapets(
    tmp_path, monkeypatch, kinds, bridges, used
):
    import json
    from types import SimpleNamespace

    from acr_map_generator import pipeline
    from acr_map_generator.core import manifest

    line = tmp_path / "line.geojson"
    line.write_text(json.dumps({"features": [{"properties": {"structures": bridges}}]}), encoding="utf-8")
    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: line)
    stage = SimpleNamespace(area=None, config=SimpleNamespace(roadside=RoadsideConfig(enabled=True, **kinds)))
    assert pipeline._unused(stage, pipeline.BY_NAME["pavements"]) is not used


def test_a_build_knows_the_pavements_its_settings_leave_out(monkeypatch):
    """As Place by terrain does: both put a railing on a bridge with one."""
    from types import SimpleNamespace

    from acr_map_generator.export import stage_ir
    from acr_map_generator.process import junctions, pavements

    told = {}
    monkeypatch.setattr(junctions, "side_road_lines", lambda stage: [])
    monkeypatch.setattr(pavements, "load_pavements", lambda area: "measured")
    monkeypatch.setattr(pavements, "load_guards", lambda area: {})

    def plan(*args, **kw):
        told.update(kw)
        raise InterruptedError

    monkeypatch.setattr(rs, "plan_roadside", plan)
    cl, hw, cf = road()
    stage = SimpleNamespace(
        name="x", area=None, config=SimpleNamespace(roadside=RoadsideConfig(enabled=True, pavements=False))
    )
    way = SimpleNamespace(cl=cl, s=cl[:, 0] - OX, hl=hw, hr=hw, cf=cf, props={"structures": BRIDGE}, pavements=None)
    with pytest.raises(InterruptedError):
        stage_ir._roadside_and_ground(stage, way, Terrain(), None, np.array([]), 50.0)
    assert told["walked"] == "measured"


@pytest.mark.parametrize("paved_to", [140.0, 180.0])
@pytest.mark.parametrize("kind", ["railing", "parapet"])
def test_a_railing_stays_on_the_deck_where_the_pavement_ends(kind, paved_to):
    cl, hw, cf = road()
    pavements = _paved({"right"}, width=4.3, b=paved_to)
    runs = [{"kind": kind, "side": "right", "from_m": 100.0, "to_m": 230.0}]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs, pavements=pavements
    )
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    out = {}
    for i in obj["instances"]:
        x, _, z = i["transform"]["position"]
        out[x] = z - HW + (rs.PARAPET_THICK / 2 if kind == "parapet" and z - HW < 0 else 0)
    wide = {x: 4.3 if x <= paved_to else rs.VERGE for x in out}
    assert all(o < wide[x] for x, o in out.items())
    assert all(o > wide[x] - 0.7 for x, o in out.items() if abs(x - paved_to) > 5)


def test_a_wall_on_a_bridge_keeps_its_stones_with_a_sea_parapet_after_it():
    cl, hw, cf = road()
    runs = [
        {"kind": "parapet", "side": "right", "from_m": 100.0, "to_m": 230.0, "height_m": 0.9},
        {"kind": "parapet", "side": "right", "from_m": 232.0, "to_m": 300.0},
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs)
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    on = {i["template"] for i in obj["instances"] if i["transform"]["position"][0] < 229}
    alone = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs[:1])
    alone, _, _ = rs.build_objects(alone, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    assert on == {i["template"] for i in alone["instances"]} != {rs.PARAPET_TEMPLATE}


def test_a_guardrail_goes_up_to_a_railing_on_a_bridge_without_a_hole_or_a_slope():
    cl, hw, cf = road()
    runs = [{"kind": "railing", "side": "left", "from_m": 150.0, "to_m": 170.0}]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs, rule_kinds={"guardrail"}
    )
    mine = [(r["kind"], r["from_m"], r["to_m"]) for r in plan.runs if r["side"] == "left" and r["kind"] != "ditch"]
    (_, first, a), rail, (_, b, last) = mine
    assert rail == ("railing", 150.0, 170.0) and (a, b) == (150.0, 170.0)
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    high = {
        i["transform"]["position"][0]: i["transform"]["position"][1] for i in obj["instances"] if "guard" in i["id"]
    }
    level = Z0 + rs.SHOULDER_DZ
    near = [y for x, y in high.items() if 140 < x < 180]
    assert near and np.allclose(near, level, atol=0.02)
    assert min(y for x, y in high.items() if x < first + 3) < level - 0.3  # its own end still slopes down


def test_touching_railings_leave_no_hole():
    cl, hw, cf = road()
    runs = [
        {"kind": "railing", "side": "right", "from_m": 100.0, "to_m": 160.0, "style": "rails"},
        {"kind": "railing", "side": "right", "from_m": 160.0, "to_m": 230.0, "color": "green"},
    ]
    plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs)
    a, b = (r for r in plan.runs if r["kind"] == "railing")
    assert a["to_m"] == b["from_m"] and (a["from_m"], b["to_m"]) == (100.0, 230.0)


def test_a_railing_of_two_parts_off_a_bridge():
    """The bars over their wall behind a pavement, and behind their guardrail without one."""
    cl, hw, cf = road()

    def across(style, pavements):
        run = {"kind": "railing", "side": "right", "from_m": 100.0, "to_m": 200.0, "style": style, "color": "green"}
        plan = rs.plan_roadside(
            Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), runs=[run], pavements=pavements
        )  # fmt: skip
        obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
        return lambda k: np.median([i["transform"]["position"][2] for i in obj["instances"] if i["id"].startswith(k)])

    at = across("wall_bars", _paved({"right"}))
    assert at("railing") == pytest.approx(at("parapet") + rs.PARAPET_THICK / 2, abs=0.03)
    at = across("guarded", None)
    assert at("railing") > at("guardrail") + 0.3


def test_a_narrow_strip_or_a_short_pavement_on_a_bridge_keeps_its_guardrail():
    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)
    for paved in (_paved({"left"}, width=0.8), _paved({"left"}, a=90.0, b=140.0)):
        plan = rs.plan_roadside(Terrain(), cl, hw, cf, cfg, structures=BRIDGE, pavements=paved)
        assert not plan.railing["left"].any() and plan.guardrail["left"][(plan.s >= 100) & (plan.s <= 230)].all()


def test_a_placed_railing_has_its_own_style_and_height():
    """Each placed one keeps its own, also side by side; the rules put no guardrail beside it."""
    cl, hw, cf = road()
    runs = [
        {
            "kind": "railing",
            "side": "right",
            "from_m": 100.0,
            "to_m": 160.0,
            "style": "rails",
            "height_m": 1.2,
            "color": "blue",
        },
        {"kind": "railing", "side": "right", "from_m": 162.0, "to_m": 230.0},
    ]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs, rule_kinds={"guardrail"}
    )
    assert not plan.guardrail["right"][(plan.s > 100) & (plan.s < 230)].any()
    placed = [r for r in plan.runs if r["kind"] == "railing"]
    assert [(r.get("style"), r.get("height_m")) for r in placed] == [("rails", 1.2), (None, None)]
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    high = {i["template"]: (i["transform"]["scale"] or [1, 1, 1])[1] for i in obj["instances"] if "railing" in i["id"]}
    assert high == {rs.RAILING_TEMPLATE + "rails_blue": 1.2, rs.RAILING_TEMPLATE + "bars_metal": 1.0}


def test_a_parapet_on_a_bridge_stands_on_the_deck():
    """Down to the deck, not to the river: no taller than it stands above it, at the back of the pavement."""
    cl, hw, cf = road()
    deep = [{"kind": "parapet", "side": "right", "from_m": 100.0, "to_m": 230.0, "height_m": 1.0}]

    class River(Terrain):
        def sample(self, e, n):
            return np.where(np.abs(np.asarray(n) - OY) > HW, Z0 - 10, super().sample(e, n))

    plan = rs.plan_roadside(
        River(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=deep, pavements=_paved({"right"})
    )
    obj, _, _ = rs.build_objects(plan, River(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    walls = [i["transform"] for i in obj["instances"] if i["id"].startswith("parapet_right")]
    assert max(t["scale"][1] for t in walls) < 1.0 + rs.PARAPET_SINK + 0.1
    assert all(t["position"][2] > HW + 0.8 for t in walls)


def test_what_a_railing_can_say_in_a_stage_file():
    from pydantic import ValidationError

    from acr_map_generator.core.stage import RoadsideRun

    at = {"side": "left", "start": (0, 0), "end": (0, 1)}
    assert RoadsideRun(kind="railing", style="rails", height_m=1.1, **at).style == "rails"
    for bad in (
        {"kind": "guardrail", "style": "bars"}, {"kind": "guardrail", "height_m": 1.0}, {"kind": "railing", "height_m": 0.2},
        {"kind": "pavement", "height_m": 0.4}, {"kind": "guardrail", "color": "red"}, {"kind": "tape_line", "color": "blue"},
    ):  # fmt: skip
        with pytest.raises(ValidationError):
            RoadsideRun(**bad, **at)


def test_a_bridge_has_its_railing_while_its_pavement_is_not_placed_yet():
    cl, hw, cf = road()
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, walked=_paved({"right"})
    )
    assert {r["kind"] for r in plan.runs if r["side"] == "right" and r["from_m"] < 230 and r["to_m"] > 100} == {
        "railing"
    }
    assert not any(r["kind"] == "pavement" for r in plan.runs)


@pytest.mark.parametrize("style", rs.railings.templates())
def test_the_3d_view_draws_the_railings(style):
    from acr_map_generator.builds.scene3d import ir_roadside

    name = rs.RAILING_TEMPLATE + style
    at = {"position": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": None}
    ir = {"objects": {"render": {"file": "render/objects.glb"}, "instances": [{"template": name, "transform": at}]}}
    assert list(ir_roadside(ir)["pieces"]) == [name]


def test_the_3d_views_railing_colours_are_the_pictures():
    from pathlib import Path

    web = Path(rs.__file__).parents[1] / "gui" / "web"
    viewer, card = ((web / name).read_text(encoding="utf-8") for name in ("viewer3d.js", "terrain.js"))
    for name, rgb in rs.railings.COLOURS.items():
        css = bytes(rgb).hex()
        assert f"railing_{name}: 0x{css}" in viewer
        assert f'"#{css}"' in card


@pytest.mark.parametrize("name", rs.game_assets.BRIDGE_GUARDS)
def test_a_piece_of_the_games_fills_its_template(name):
    """Moved and stretched as the builder does it: from 0 to its length, 1 m high, across the middle."""
    m = rs.game_assets.BRIDGE_GUARDS[name]
    tf = rs.railings.game_piece(name)["transform"]
    along, across = np.array([m.start, m.start + m.seg]), np.array(m.depth)
    corners = np.array([[a, b, c] for a in along for b in (0.0, m.top) for c in across])
    placed = corners * tf["scale"] + tf["position"]
    half = rs.railings.depth(name) / 2
    assert placed.min(axis=0) == pytest.approx([0, 0, -half], abs=2e-3)
    assert placed.max(axis=0) == pytest.approx([m.seg, 1, half], abs=2e-3)


def test_a_railing_of_ours_is_in_the_games_metal_or_its_colour():
    from acr_map_generator.builds.scene3d import _drawn_as

    cl, hw, cf = road()
    for color, dress in ((None, {"acr_material": rs.railings.METAL}), ("green", {"acr_texture": rs.railings.TEXTURE})):
        for style in ("bars", "rails"):
            run = {"kind": "railing", "side": "right", "from_m": 100.0, "to_m": 230.0, "style": style, "color": color}
            plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=[run])
            obj, meshes, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
            name = f"{rs.RAILING_TEMPLATE}{style}_{color or 'metal'}"
            tpl = obj["templates"][name]
            assert {k: tpl[k] for k in tpl if k in ("acr_material", "acr_texture")} == dress
            pos, _, _, _, uv = meshes[name]
            if color is None:  # along each part at the game's scale, within the picture's clean strip
                assert (uv.min(axis=0) > (0.01, 0.2)).all() and (uv.max(axis=0) < (0.14, 1.0)).all()
                parts = len(rs.railings.boxes(style))
                size = np.ptp(pos.reshape(parts, -1, 3), axis=1).max(axis=1)
                assert np.allclose(np.ptp(uv.reshape(parts, -1, 2), axis=1)[:, 1], size * rs.railings.METAL_SCALE)
                assert _drawn_as(tpl)["mesh"] is None and _drawn_as(tpl)["materials"] == [rs.railings.METAL]
            else:
                assert len(np.unique(uv, axis=0)) == 1 and _drawn_as(tpl) is None


def test_the_games_nearest_piece_is_picked():
    """Of the guard's style, the nearest in height; ours for a colour, or where the game has nothing near."""
    pick, pieces = rs.railings.pick, rs.game_assets.BRIDGE_GUARDS
    for style in ("wall_bars", "wall"):
        assert style in pieces[pick(style, 1.0)].styles
    assert pick("wall", 0.85) == "smallwall" and pick("wall", 1.15) == "concretewall"
    assert pick("wall_bars", 1.0, "green") is None and pick("wall_bars", 0.5) is None
    assert not any(pick(style, 1.0) for style in ("bars", "rails", "guarded"))


def test_a_bridges_wall_is_the_games_piece():
    cl, hw, cf = road()
    at = {"side": "right", "from_m": 100.0, "to_m": 230.0, "height_m": 1.1}
    for run in ({"kind": "railing", "style": "wall_bars"}, {"kind": "parapet"}):
        plan = rs.plan_roadside(Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=[run | at])
        obj, meshes, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
        name = rs.railings.pick("wall" if run["kind"] == "parapet" else run["style"], 1.1)
        mine = [i for i in obj["instances"] if i["template"] == rs.RAILING_TEMPLATE + name]
        assert mine and {round(i["transform"]["scale"][1], 2) for i in mine} == {1.1}
        assert obj["templates"][rs.RAILING_TEMPLATE + name]["acr_render"]["mesh"].startswith("/Game/")
        assert rs.RAILING_TEMPLATE + name in meshes


@pytest.mark.parametrize("style", ["guarded", "wall_bars"])
def test_a_railing_of_two_parts(style):
    """Ours in a colour, behind the game's guardrail or on a low wall: as high in all as the run says."""
    cl, hw, cf = road()
    runs = [
        {
            "kind": "railing",
            "side": "right",
            "from_m": 100.0,
            "to_m": 230.0,
            "style": style,
            "height_m": 1.1,
            "color": "green",
        }
    ]
    plan = rs.plan_roadside(
        Terrain(), cl, hw, cf, RoadsideConfig(enabled=True), structures=BRIDGE, runs=runs, pavements=_paved({"right"})
    )
    obj, _, _ = rs.build_objects(plan, Terrain(), cl, hw, cf, (OX, OY), 0.0, 400.0)
    at = {
        k: [i["transform"] for i in obj["instances"] if i["id"].startswith(k)] for k in ("railing", "guard", "parapet")
    }
    tall = {round(t["scale"][1], 2) for t in at["railing"]}
    foot = np.median([t["position"][1] for t in at["railing"]]) - Z0 - 0.12
    if style == "guarded":
        assert at["guard"] and not at["parapet"] and tall == {1.1} and foot == pytest.approx(0, abs=0.05)
        assert max(t["position"][2] for t in at["guard"]) < min(t["position"][2] for t in at["railing"])
    else:
        assert at["parapet"] and not at["guard"] and tall == {0.65} and foot == pytest.approx(0.45, abs=0.05)
        wall = np.median([t["position"][2] for t in at["parapet"]]) + rs.PARAPET_THICK / 2
        assert np.median([t["position"][2] for t in at["railing"]]) == pytest.approx(wall, abs=0.03)


def test_what_is_measured_at_a_bridges_edge_is_what_it_gets():
    """An open railing without a pavement, a wall, or a guardrail where what is there is low; as high as measured."""
    from acr_map_generator.process.bridge_guards import Guard

    cl, hw, cf = road()
    cfg = RoadsideConfig(enabled=True)

    def kinds(guard, **on):
        plan = rs.plan_roadside(
            Terrain(), cl, hw, cf, cfg.model_copy(update=on), structures=BRIDGE, guards={"right": [guard]}
        )
        return {
            r["kind"]: r.get("height_m")
            for r in plan.runs
            if r["side"] == "right" and r["from_m"] < 225 and r["to_m"] > 105
        }

    assert kinds(Guard(100.0, 230.0, 1.07, False)) == {"railing": 1.07}
    assert kinds(Guard(100.0, 230.0, 0.83, True)) == {"parapet": 0.83}
    assert kinds(Guard(100.0, 230.0, 0.75, False)) == {"guardrail": None}
    assert kinds(Guard(100.0, 230.0, 0.83, True), parapets=False) == {"guardrail": None}
