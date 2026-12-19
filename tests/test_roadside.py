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
                                                 walls=False, rockfaces=False)):  # fmt: skip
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
    assert ir_roadside({"objects": None}) is None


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
