"""The rally day ([rally]): the stage file's table, the rules that place it, its Stage IR objects, the app's edits."""

import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.core import rally
from acr_map_generator.core.rally import GROUPS, KINDS, RallyConfig
from acr_map_generator.core.stage import StageError
from acr_map_generator.export import rally_objects as ro
from acr_map_generator.export import rally_view
from acr_map_generator.export.rally import Track, Where, _Placer, place

HALF = 3.0


class Ground:
    """Flat at 100 m, a bank 2.5 m high on the north side between 4 and 40 m from the road."""

    def sample(self, e, n):
        e, n = np.asarray(e, float), np.asarray(n, float)
        return np.where((n > HALF + 4) & (n < HALF + 40), 102.5, 100.0)


def road(length=5000.0) -> Track:
    """A straight road to the east."""
    s = np.arange(0, length + 1, 2.0)
    cl = np.column_stack([s, np.zeros(len(s)), np.full(len(s), 100.0)])
    half = np.full(len(s), HALF)
    return Track(cl, (half, half), np.zeros(len(s)), Ground())


def rules(where=None, length=5000.0, **cfg):
    t = road(length)
    w = where or Where(100.0, length - 300, length - 100, 0.0, length)
    objs, notes = place(t, w, RallyConfig(**cfg))
    return t, objs, notes


def of(objs, *kinds):
    return [o for o in objs if o["kind"] in kinds]


def test_the_table_is_written_read_back_and_dropped():
    text = 'name = "x"\n\n[route]\nsurface = "Gravel"\n'
    objs = [
        {"kind": "bale_right", "at": [1.25, 41.5], "heading": 271.04},
        {"kind": "tape", "line": [[1.25, 41.5], [1.2500001, 41.6]]},
    ]
    new = rally.set_text(text, {"max_spectators": 20, "objects": objs})
    cfg = rally.read(new)
    assert (cfg.max_spectators, cfg.seed, len(cfg.objects)) == (20, 1, 2)
    assert cfg.objects[0].heading == 271.0 and cfg.objects[1].line[1] == (1.2500001, 41.6)
    assert tomllib.loads(new)["route"] == {"surface": "Gravel"}
    assert "seed" not in tomllib.loads(new)["rally"]  # only what is not the default
    assert rally.read(rally.set_text(new, {"objects": []})).objects == []  # none is not "by the rules"
    assert "rally" not in tomllib.loads(rally.set_text(new, {"max_spectators": None, "objects": None}))
    assert rally.set_text(text, {"max_spectators": 150}) == text


@pytest.mark.parametrize("bad", [
    {"max_spectators": 5000},
    {"nope": 1},
    {"objects": [{"kind": "tank", "at": [1, 41]}]},
    {"objects": [{"kind": "cone"}]},
    {"objects": [{"kind": "cone", "at": [1, 141]}]},
    {"objects": [{"kind": "tape", "line": [[1, 41]]}]},
])  # fmt: skip
def test_what_does_not_read_is_refused(bad):
    with pytest.raises(StageError):
        rally.set_text("", bad)


def test_every_kind_has_a_group_and_a_piece():
    assert sorted(k for g in GROUPS.values() for k in g) == sorted(KINDS)
    assert set(KINDS) - {"tape", "spectator"} == set(ro.PIECES)


def test_start_finish_and_stop_with_their_warnings():
    t, objs, notes = rules(max_spectators=0)
    at = {k: t.locate([o["xy"] for o in of(objs, k)])[0] for g in ("signs",) for k in GROUPS[g]}
    assert all(len(v) == 2 for v in at.values())  # one on each side
    for kind, m in {
        "time_control": 75, "start": 100, "zone_end": 125, "finish_warning": 4600, "finish": 4700,
        "stop_3": 4750, "stop_2": 4800, "stop_1": 4850, "stop": 4900,
    }.items():  # fmt: skip
        assert at[kind] == pytest.approx([m, m], abs=3), kind
    assert all(o["heading"] == pytest.approx(270) for o in of(objs, "start"))  # facing cars that go east
    assert not notes


def test_nothing_by_the_rules_stands_on_the_road():
    side = (np.array([[2000.0, 3.0], [2000.0, 120.0]]), 2.5)
    w = Where(
        100.0, 4700.0, 4900.0, 0.0, 5000.0, [side], [{"kind": "guardrail", "side": "left", "from_m": 900, "to_m": 1100}]
    )
    t, objs, _ = rules(w, max_spectators=200)
    assert t.locate([o["xy"] for o in objs if "xy" in o])[2].min() > 0.4
    assert min(t.locate(o["line"])[2].min() for o in of(objs, "tape")) > 0.4
    # the side road: closed by a tape across it, with a no-public sign
    across = [
        o
        for o in of(objs, "tape")
        if np.ptp(np.asarray(o["line"])[:, 1]) < 1 and abs(np.mean(o["line"], axis=0)[0] - 2000) < 3
    ]
    assert across and np.ptp(np.asarray(across[0]["line"])[:, 0]) > 5
    assert any(abs(o["xy"][0] - 2000) < 8 for o in of(objs, "no_public"))
    assert not of(objs, *(k for g in rally.BY_HAND for k in GROUPS[g]))  # what is placed by hand only


def test_signs_stand_level_with_the_road_or_on_its_edge():
    w = Where(100.0, 4700.0, 4900.0, 0.0, 5000.0)
    w.runs = [{"kind": "ditch", "side": "right", "from_m": 4000, "to_m": 5000}]

    class Sloping(Ground):
        def sample(self, e, n):  # beside the road 1 m down on the left, but level from 300 to 305 m along
            e, n = np.asarray(e, float), np.asarray(n, float)
            return np.where((n > HALF) & ~((e > 85) & (e < 92)), 99.0, 100.0)

    t = road()
    t.ground = Sloping()
    objs, notes = place(t, w, RallyConfig(max_spectators=0))
    assert not notes

    def edges(kind):  # (left, right): m beyond the road's edge
        at = [o["xy"] for o in of(objs, kind)]
        return [float(t.locate(sorted(at, key=lambda p: sg * p[1])[0])[2][0]) for sg in (-1, 1)]

    assert edges("start") == pytest.approx([1.0, 1.0])  # left: 8 m before, where the ground is level
    assert edges("zone_end") == pytest.approx([-0.45, 1.0])  # none near: on the asphalt's edge
    assert edges("finish") == pytest.approx([-0.45, -0.45])  # a ditch on the other side
    assert all(t.locate(o["xy"])[2][0] > 0 for o in of(objs, "radio_point")[:1])  # one side will do: the level one


def test_radio_points_at_least_every_two_kilometres():
    t, objs, _ = rules(max_spectators=0)
    m = np.sort(np.unique(np.round(t.locate([o["xy"] for o in of(objs, "radio_point")])[0])))
    assert np.diff(np.r_[100, m, 4900]).max() <= 2000 + 30


def test_spectators_stand_high_or_far_behind_a_tape():
    t, objs, _ = rules(max_spectators=120, seed=3)
    people = np.array([o["xy"] for o in of(objs, "spectator")])
    assert 40 < len(people) <= 120
    edge, up = t.locate(people)[2], t.height(people) - 100
    need = np.where(up >= 2, 3.0, np.where(up >= 1, 10.0, 25.0))
    assert (edge >= need - 0.01).all()
    tapes = np.vstack([o["line"] for o in of(objs, "tape")])
    d = np.hypot(*(people[:, None] - tapes).transpose(2, 0, 1)).min(1)
    assert d.max() < 8
    again = rules(max_spectators=120, seed=3)[1]
    assert json.dumps([o["xy"] for o in of(again, "spectator")]) == json.dumps([tuple(p) for p in people.tolist()])
    other = np.array([o["xy"] for o in of(rules(max_spectators=120, seed=4)[1], "spectator")])
    assert other.shape != people.shape or not np.allclose(other, people)
    assert not of(rules(max_spectators=0)[1], "spectator")


def test_nobody_and_nothing_stands_in_a_building():
    """#275: buildings beside the road, turned every way: no spectator within a metre of their walls, no vehicle or
    sign in one; the spectators still find places between them."""
    rng = np.random.default_rng(7)
    n = 160
    at = np.arange(n) * 30.0 + 120
    side = np.where(np.arange(n) % 2, 1.0, -1.0)
    off = HALF + rng.uniform(5, 25, n)
    houses = np.column_stack([at, side * off, rng.uniform(6, 16, n), rng.uniform(5, 10, n), rng.uniform(0, np.pi, n)])
    # side roads to the north and south with a house on the corner of each mouth, where its tape and barriers go
    sides = [(np.array([[x, k * HALF], [x, k * 60.0]]), 2.0) for x, k in ((1015.0, 1), (2015.0, -1), (3015.0, 1))]
    corners = [(x + 3.5, k * (HALF + 4.0), 5.0, 6.0, 0.0) for x, k in ((1015.0, 1), (2015.0, -1), (3015.0, 1))]
    houses = np.vstack([houses, corners])
    w = Where(100.0, 4700.0, 4900.0, 0.0, 5000.0, side_roads=sides, buildings=houses)
    t, objs, _ = rules(w, max_spectators=300, seed=2)

    def inside(xy, margin):
        d = np.asarray(xy, float)[:, None] - houses[:, :2]
        c, s = np.cos(houses[:, 4]), np.sin(houses[:, 4])
        u, v = d[..., 0] * c + d[..., 1] * s, -d[..., 0] * s + d[..., 1] * c
        return ((np.abs(u) <= houses[:, 2] / 2 + margin) & (np.abs(v) <= houses[:, 3] / 2 + margin)).any(1)

    people = np.array([o["xy"] for o in of(objs, "spectator")])
    assert len(people) > 40 and not inside(people, 0.99).any()
    things = [o["xy"] for o in objs if o["kind"] not in ("spectator", "tape")]
    assert not inside(things, 0.0).any()
    tapes = of(objs, "tape")
    assert len(tapes) > 3
    for o in tapes:  # its poles: each point, and every 4 m between them
        line = np.asarray(o["line"], float)
        seg = np.hypot(*np.diff(line, axis=0).T)
        poles = np.vstack([np.linspace(a, b, int(np.ceil(d / 0.5)) + 1) for a, b, d in zip(line, line[1:], seg)])
        assert not inside(poles, 0.29).any()
    bare = Where(100.0, 4700.0, 4900.0, 0.0, 5000.0)
    alone = np.array([o["xy"] for o in of(rules(bare, max_spectators=300, seed=2)[1], "spectator")])
    assert inside(alone, 0.99).any()  # without the check some would be in one


def test_objects_the_builder_reads():
    t = road(400.0)
    objs = [
        {"kind": "bale_left", "xy": (100.0, 0.0), "heading": 270.0},
        {"kind": "bale_right", "xy": (110.0, -2.0), "heading": 270.0},
        {"kind": "cone", "xy": (120.0, 1.0), "heading": 0.0},
        {"kind": "ambulance", "xy": (130.0, -12.0), "heading": 90.0},
        {"kind": "spectator", "xy": (140.0, 12.0), "heading": 180.0},
        {"kind": "tape", "line": np.array([[150.0, -5.0], [160.0, -5.0]])},
    ]
    block, meshes = ro.build(objs, t, (50.0, 10.0), "Spain")
    tpl, inst = block["templates"], {i["id"]: i for i in block["instances"]}
    assert set(tpl) == set(meshes) and {i["template"] for i in inst.values()} == set(tpl)
    assert all(v["on_road"] for v in tpl.values())
    # solid: the bales and the vehicle; decor: the cone, the person, the tape and its poles
    solid = {k for k, v in tpl.items() if any(b["shapes"] for b in v["bodies"])}
    assert solid == {"acrmg_rally_bale_left", "acrmg_rally_bale_right", "acrmg_rally_ambulance"}
    assert all(v.get("decor") for k, v in tpl.items() if k not in solid)
    # x east, y up, z south of the origin
    bale = next(i for i in inst.values() if i["template"] == "acrmg_rally_bale_left")
    assert bale["transform"]["position"] == [50.0, 100.0, 10.0]
    assert tpl["acrmg_rally_bale_right"]["acr_render"]["transform"]["rotation"] == [0.0, 0.0, 1.0, 0.0]
    assert tpl["acrmg_rally_ambulance"]["acr_render"]["materials"][2].endswith("MI_VanAmbulanceSpain")
    person = next(v for k, v in tpl.items() if "person" in k)
    assert len(person["acr_render"]["materials"]) == 4 and person["acr_render"]["materials"][3] is None
    strip = next(v["acr_strip"] for v in tpl.values() if "acr_strip" in v)
    line = np.array(strip["line"])
    assert strip["texture"] == ro.TAPE_TEXTURE and np.ptp(line[:, 0]) == pytest.approx(10)
    poles = [i for i in inst.values() if i["template"] in ("acrmg_rally_stake", "acrmg_rally_pole")]
    assert len(poles) == 4  # 10 m, one at most every 4 m
    assert line[:, 1].max() == pytest.approx(ro.TAPE_TOP) and line[:, 1].min() < ro.TAPE_TOP  # it hangs a little
    # the game's own tape, tied from pole to pole: the car breaks it and knocks them over
    key, tape = next((k, v["acr_tape"]) for k, v in tpl.items() if "acr_tape" in v)
    at = np.array(inst["rally_" + key.removeprefix(ro.PREFIX)]["transform"]["position"])
    assert tape["poles"] == [i["id"] for i in poles] and all(tpl[i["template"]]["knock_over"] for i in poles)
    feet = np.array([i["transform"]["position"] for i in poles])
    assert np.allclose(at + tape["ties"] - feet, [0, ro.TAPE_TOP - ro.TAPE_H / 2, 0], atol=2e-3)
    assert ro.build([], t, (0, 0)) == (None, {})


def test_everything_stands_on_the_ground_as_built():
    """The heights are the collision mesh's: in a ditch the terrain model does not have, on the road over another one."""
    from acr_map_generator.export.mesh_ground import MeshGround

    def sheet(x0, x1, z0, z1, y0, y1):  # two triangles, y0 at z0 to y1 at z1
        return [[x0, y0, z0], [x1, y0, z0], [x1, y1, z1], [x0, y1, z1]]

    pos = np.array(
        sheet(0, 400, -3, 3, 100, 100) + sheet(0, 400, 3, 9, 100, 98.8) + sheet(0, 400, -3, 9, 60, 60), float
    )
    prims = {
        "road": np.array([[0, 1, 2], [0, 2, 3]]),
        "bank": np.array([[4, 5, 6], [4, 6, 7], [8, 9, 10], [8, 10, 11]]),
    }
    mesh = MeshGround(pos, prims, (1000.0, 500.0))  # z south of north 500, x east of 1000
    z = mesh.height([[1100, 500], [1100, 494], [1100, 494], [1100, 600]], [101, 101, 62, 100])
    assert np.allclose(z, [100, 99.4, 60, np.nan], equal_nan=True)

    t = road(400.0)
    objs = [
        {"kind": k, "xy": (100.0, -6.0), "heading": 0.0} for k in ("radio_point", "no_public", "hay_bale", "spectator")
    ]
    objs += [{"kind": "tape", "line": np.array([[150.0, -6.0], [160.0, -6.0]])}]
    stand = lambda xy: MeshGround(pos, prims, (0.0, 0.0)).height(xy, 100.0)  # noqa: E731
    block, _ = ro.build(objs, t, (0.0, 0.0), stand=stand)
    assert {i["transform"]["position"][1] for i in block["instances"]} == {99.4}
    rot = {i["template"].removeprefix(ro.PREFIX): i["transform"]["rotation"] for i in block["instances"]}
    # what has a flat foot lies on the slope (1 in 5), what is driven into the ground stands upright
    tilt = {
        k: 2 * np.degrees(np.arcsin(np.hypot(rot[k][0], rot[k][2]))) for k in ("radio_point", "hay_bale", "no_public")
    }
    assert tilt == pytest.approx({"radio_point": 11.31, "hay_bale": 11.31, "no_public": 0.0}, abs=0.01)


def test_the_car_knocks_over_what_the_game_has_loose():
    loose = {k for k, p in ro.PIECES.items() if p.loose}
    assert loose == {
        *GROUPS["signs"],
        *GROUPS["points"],
        "no_public",
        "chevron_left",
        "chevron_right",
        "cone",
        "plastic_barrier",
    }
    assert not any(ro.PIECES[k].solid for k in loose) and all(p.loose for p in ro.POLES.values())
    tpl = ro.templates({"start", "hay_bale"}, (), "Spain")
    assert tpl["acrmg_rally_start"]["knock_over"] is True and "knock_over" not in tpl["acrmg_rally_hay_bale"]


def test_the_heading_is_where_a_sign_is_read_from_and_a_car_points():
    """The instance's rotation turns the template's front (a sign's z, a vehicle's x) to the heading."""
    t = road(400.0)
    for kind, front in (("start", [0, 0, 1]), ("intervention_car", [1, 0, 0])):
        for heading in (0.0, 90.0, 215.0):
            block, _ = ro.build([{"kind": kind, "xy": (100.0, -20.0), "heading": heading}], t, (0, 0))
            x, y, z, w = block["instances"][0]["transform"]["rotation"]
            q, v = np.array([x, y, z]), np.array(front, float)
            v = v + 2 * np.cross(q, np.cross(q, v) + w * v)
            turn = np.degrees(np.arctan2(v[0], -v[2])) - heading
            assert (turn + 180) % 360 - 180 == pytest.approx(0, abs=0.01)


def test_the_tape_texture_is_written(tmp_path):
    n = ro.write_tape(tmp_path)
    f = tmp_path / ro.TAPE_TEXTURE
    assert f.read_bytes()[:4] == b"DDS " and n == f.stat().st_size


def test_placing_some_kinds_again_keeps_the_others(monkeypatch):
    def o(kind, lon):
        return {"kind": kind, "at": [lon, 41.0], "heading": 0.0}

    def tape(lon):
        return {"kind": "tape", "line": [[lon, 41.0], [lon + 1e-5, 41.0]]}

    new = [o("start", 1.5), o("spectator", 1.6), tape(1.6), tape(1.7)]
    monkeypatch.setattr(rally_view, "generate", lambda stage: (new, []))
    mine = [o("bale_left", 1.1), o("spectator", 1.2), tape(1.2), tape(1.3), o("start", 1.4)]
    stage = SimpleNamespace(config=SimpleNamespace(rally=RallyConfig(objects=mine)))
    got = rally_view.replaced(stage, ["spectator"])  # with the tape in front of them, and no other
    places = sorted((x["kind"], round(x["at"][0] if "at" in x else x["line"][0][0], 1)) for x in got)
    assert places == [("bale_left", 1.1), ("spectator", 1.6), ("start", 1.4), ("tape", 1.3), ("tape", 1.6)]
    stage.config.rally = RallyConfig()
    assert rally_view.replaced(stage, ["start"]) == new  # not edited yet: the rules place everything
    with pytest.raises(ValueError):
        rally_view.replaced(stage, ["tank"])


def test_the_nearest_stretch_is_the_exact_one_beside_the_road():
    """roadside.along (by the nearest sample) against placement.project (every stretch of the line)."""
    from acr_map_generator.core.curve import arc_length
    from acr_map_generator.core.placement import project
    from acr_map_generator.export.roadside import along

    a = np.linspace(0, 3 * np.pi, 600)
    cl = np.column_stack([a * 60, 80 * np.sin(a)])
    s = arc_length(cl)
    rng = np.random.default_rng(3)
    xy = cl[rng.integers(0, len(cl), 400)] + rng.uniform(-25, 25, (400, 2))
    m, lat, d = along(cl, s, xy)
    want_m, want_d = project(xy, cl, s)
    assert np.allclose(d, want_d) and np.allclose(m, want_m)
    assert np.allclose(np.abs(lat), d)
    assert along(cl, s, [[60.0 * a[300], 500.0]])[1][0] > 0  # north of a line going east: left


def test_the_marshals_are_kept_and_go_with_the_rally_day():
    text = 'name = "x"\n'
    new = rally.set_text(text, {"marshals": True})
    assert tomllib.loads(new)["rally"] == {"marshals": True}
    assert rally.marshals_on(rally.read(new))
    assert not rally.marshals_on(rally.read(rally.set_text(new, {"enabled": False})))  # no rally day: none
    assert "rally" not in tomllib.loads(rally.set_text(new, {"marshals": None}))
    assert not rally.marshals_on(rally.read(text))  # off by default


def test_the_marshals_are_the_installs_not_the_builds(example_location):
    """[rally] marshals goes to the builder at the install: ticking it leaves the Stage IR as it is (no build), and the
    spec asks for them."""
    from acr_map_generator import pipeline
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.install import stage_spec

    stages = example_location()
    step = pipeline.BY_NAME["stage_ir"]
    before = step.params(stage_mod.load_stage("x_t"))
    assert not stage_spec.marshals("x_t")
    text = (stages / "t.toml").read_text(encoding="utf-8")
    (stages / "t.toml").write_text(text + "\n[rally]\nmarshals = true\n", encoding="utf-8")
    assert step.params(stage_mod.load_stage("x_t")) == before
    assert stage_spec.marshals("x_t")
    assert "-Marshals" in stage_spec.spec_args(Path("ir"), "X", {}, out_dir=Path("o"), marshals=True)
    assert "-Marshals" not in stage_spec.spec_args(Path("ir"), "X", {}, out_dir=Path("o"))


@pytest.mark.parametrize("angle", [0.0, np.pi / 2, np.pi / 4])
def test_building_clearance_includes_the_grown_rectangle_corners(angle):
    houses = np.array([[100.0, 200.0, 4.0, 4.0, angle]])
    where = Where(100.0, 4700.0, 4900.0, 0.0, 5000.0, buildings=houses)
    placer = _Placer(road(), where, RallyConfig())
    local = np.array([[2.8, 2.8], [2.8, 0], [3.1, 0]])
    c, s = np.cos(angle), np.sin(angle)
    world = local @ np.array([[c, s], [-s, c]]) + [100, 200]
    assert placer.in_building(world, 1.0).tolist() == [True, True, False]


def test_signs_do_not_fall_back_to_a_road_edge_inside_a_building():
    houses = np.array([[2500.0, y, 6000.0, 44.0, 0.0] for y in (-24.0, 24.0)])
    where = Where(100.0, 4700.0, 4900.0, 0.0, 5000.0, buildings=houses)
    _, objects, notes = rules(where, max_spectators=0)
    assert not objects
    assert any("no room for the start sign" in note for note in notes)
