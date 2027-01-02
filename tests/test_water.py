"""export/water.py: the water beside a stage, on ground made up here."""

from types import SimpleNamespace
from typing import get_args

import numpy as np
import pytest

from acr_map_generator.core.stage import WaterConfig
from acr_map_generator.export import far_sea, replay_cameras
from acr_map_generator.export import water as w
from acr_map_generator.export.stage_ir import _water as _water_of_stage

SLOPE = 0.001  # of the river, along x


class _Ground:
    """A plain at 105 m with a river along x, 60 m wide round y = 0, at 100 m and falling, an island in it at x 300."""

    bounds, res = (-1000.0, -1000.0, 2000.0, 1000.0), 1.0

    def sample(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        z = np.where(np.abs(y) < 30, 100.0 - SLOPE * x, 105.0)
        return np.where(np.hypot(x - 300, y) < 8, 102.0, z)


def _river(x0=-200.0, x1=900.0, half=30.0):
    return {"type": "Polygon", "coordinates": [[(x0, -half), (x1, -half), (x1, half), (x0, half), (x0, -half)]]}


def _line(x, bridged):
    """A road across the river at x."""
    y = np.arange(-200.0, 201.0, 2.0)
    return np.column_stack([np.full(len(y), x), y, np.full(len(y), 106.0)]), np.full(len(y), bridged)


def _water(shapes=None, x=500.0, bridged=True):
    return w.Water([_river()] if shapes is None else shapes, _Ground(), *_line(x, bridged), 150.0, 7.0)


def test_the_level_slopes_with_the_river_and_passes_over_the_island():
    at = np.array([360.0, 500.0, 640.0])
    assert _water().level_at(at, np.zeros(3)) == pytest.approx(100.0 - SLOPE * at, abs=0.06)
    assert _water(x=300.0).level_at(np.array([300.0]), np.zeros(1)) == pytest.approx(99.7, abs=0.06)


def test_the_bed_is_under_the_water_and_the_banks_and_islands_stay():
    g = w.WateredGround(_Ground(), _water(x=300.0), 1.5)
    x, y = np.array([350.0, 350.0, 300.0, 350.0]), np.array([0.0, 29.0, 0.0, 40.0])
    middle, shore, island, bank = g.sample(x, y)
    assert middle == pytest.approx(98.15, abs=0.1) and island == 102.0 and bank == 105.0
    assert middle < shore < 99.7


def test_the_ground_is_not_put_down_under_a_road_that_is_not_on_a_bridge():
    here = np.array([500.0]), np.array([0.0])
    assert w.WateredGround(_Ground(), _water(bridged=False), 1.5).sample(*here) >= _Ground().sample(*here)
    assert w.WateredGround(_Ground(), _water(), 1.5).sample(*here) < 98.3


@pytest.mark.parametrize("look", get_args(WaterConfig.model_fields["look"].annotation))
def test_the_surface_lies_at_the_level_over_all_the_water(look):
    water = _water()
    objects, meshes = w.build_objects(water, (400.0, 100.0), look)
    assert objects["instances_total"] == len(meshes) == len(objects["templates"])
    assert {t["acr_material"] for t in objects["templates"].values()} == {
        w.LOOKS["river" if look == "auto" else look][0]
    }
    assert {t["source"] for t in objects["templates"].values()} == {replay_cameras.WATER}
    assert all(t["decor"] and not t["bodies"][0]["shapes"] for t in objects["templates"].values())
    covered = 0.0
    for i in objects["instances"]:
        pos, _, tri, *_ = meshes[i["template"]]
        p = pos + i["transform"]["position"]
        e, n = p[:, 0] + 400.0, 100.0 - p[:, 2]
        assert p[:, 1] == pytest.approx(100.0 - SLOPE * e, abs=0.1)
        assert np.abs(n).max() <= 30.0 + w.BANK[1]
        a, b = pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]
        up = np.cross(a, b)[:, 1]
        assert (up > 0).all()  # seen from above
        covered += up.sum() / 2
    assert water.area_m2 < covered < 1.3 * water.area_m2


def test_what_stands_in_the_water_and_on_an_island():
    water = _water(x=300.0)
    x, y = np.array([350.0, 300.0, 350.0]), np.array([0.0, 0.0, 45.0])
    assert water.covers(x, y, _Ground().sample(x, y)).tolist() == [True, False, False]


def test_no_water_without_shapes_nor_for_a_garden_pond():
    for shapes in ([], [_river(490.0, 500.0, 5.0)]):
        water = _water(shapes)
        assert w.build_objects(water, (0.0, 0.0), "river") == (None, {})
        here = np.array([495.0]), np.array([0.0])
        assert w.WateredGround(_Ground(), water, 1.5).sample(*here) == _Ground().sample(*here)


@pytest.mark.parametrize("shapes, on, wet", [([_river()], True, True), ([], True, False), ([_river()], False, False)])
def test_a_stage_has_its_water_by_default_and_its_own_ground_without_any(monkeypatch, shapes, on, wet):
    monkeypatch.setattr(w, "water_shapes", lambda area: (shapes, []))
    cl, bridged = _line(500.0, True)
    s = np.arange(len(cl)) * 2.0
    road = SimpleNamespace(
        s=s,
        cl=cl,
        hl=np.full(len(s), 3.0),
        hr=np.full(len(s), 3.0),
        props={"structures": [{"from_m": 0.0, "to_m": s[-1]}]},
    )
    water = WaterConfig() if on else WaterConfig(enabled=False)
    ground = _Ground()
    got, found = _water_of_stage(SimpleNamespace(config=SimpleNamespace(water=water), area=None), road, ground)
    assert (found is not None) == wet and (got is not ground) == wet


class _Coast:
    """The sea north of y = 0 at 1.2 m, a beach up to 105 m in the south, a river along x = 700 into the sea; nothing
    known beyond y = 100."""

    bounds, res = (-1000.0, -1000.0, 2000.0, 1000.0), 1.0

    def sample(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        z = np.where(y > 0, 1.2, np.minimum(1.2 - y / 10.0, 105.0))
        z = np.where((np.abs(x - 700) < 15) & (y <= 0), 1.5, z)
        return np.where(y > 100, np.nan, z)


def _coast(line=((1500.0, 0.0), (-500.0, 0.0)), ground=None, away=60.0):
    x = np.arange(0.0, 1001.0, 2.0)
    cl = np.column_stack([x, np.full(len(x), -away), np.full(len(x), 8.0)])
    river = {"type": "Polygon", "coordinates": [[(685, -400), (715, -400), (715, 0), (685, 0), (685, -400)]]}
    shore = [{"type": "LineString", "coordinates": [[*p, 0.0] for p in line]}]
    return w.Water([river], ground or _Coast(), cl, np.full(len(x), True), 250.0, 7.0, shore)


def test_the_sea_is_on_the_left_of_the_shore_line_and_flat():
    east_to_west = _coast(((-500.0, 0.0), (1500.0, 0.0)))
    x, y = np.array([300.0, 300.0, 300.0, 700.0]), np.array([50.0, 150.0, -20.0, -100.0])
    assert east_to_west.covers(x, y, _Coast().sample(x, y)).tolist() == [True, True, False, True]
    assert east_to_west.level_at(x[:2], y[:2]) == pytest.approx(1.2)
    assert w.WateredGround(_Coast(), east_to_west, 1.5).sample(x[:2], y[:2]) == pytest.approx(-0.3, abs=0.01)
    other_way = _coast()
    assert other_way.covers(x[:1], y[:1], _Coast().sample(x[:1], y[:1])).tolist() == [False]


def test_the_sea_and_the_river_have_each_their_look():
    water = _coast(((-500.0, 0.0), (1500.0, 0.0)))
    objects, meshes = w.build_objects(water, (0.0, 0.0), "auto")
    seen = {}
    for i in objects["instances"]:
        north = -(meshes[i["template"]][0][:, 2] + i["transform"]["position"][2])
        seen.setdefault(objects["templates"][i["template"]]["acr_material"], []).append(north)
    sea, river = (np.concatenate(seen[w.LOOKS[k][0]]) for k in ("sea", "river"))
    assert sea.min() >= -w.BANK[1] - w.CELL and river.max() <= w.BANK[1] + w.CELL
    for look in ("sea", "river"):
        objects, _ = w.build_objects(water, (0.0, 0.0), look)
        assert {t["acr_material"] for t in objects["templates"].values()} == {w.LOOKS[look][0]}


def test_a_beach_at_low_tide_has_no_level_of_its_own():
    assert w.flat_level(np.linspace(-3.0, 6.0, 500)) == w.SEA_LEVEL
    assert w.flat_level(np.r_[np.linspace(-3.0, 6.0, 500), np.full(200, -1.3)]) == pytest.approx(-1.3)
    assert w.flat_level(np.full(5, np.nan), 2.0) == 2.0


def test_a_scrap_of_sea_on_a_hill_stays_dry():
    class Hill(_Coast):
        def sample(self, x, y):
            return np.where(np.asarray(y) < -150, 30.0, super().sample(x, y))

    scrap = [(290.0, -220.0), (310.0, -220.0), (310.0, -200.0), (290.0, -200.0), (290.0, -220.0)]
    x = np.arange(0.0, 1001.0, 2.0)
    cl = np.column_stack([x, np.full(len(x), -60.0), np.full(len(x), 8.0)])
    shore = [{"type": "LineString", "coordinates": p} for p in ([(-500.0, 0.0), (1500.0, 0.0)], scrap)]
    water = w.Water([], Hill(), cl, np.full(len(x), True), 250.0, 7.0, shore)
    here = np.array([300.0]), np.array([-210.0])
    assert water.sea[tuple(int(v[0]) for v in ((water.y1 - here[1]) // w.CELL, (here[0] - water.x0) // w.CELL))]
    assert not water.covers(*here, Hill().sample(*here))[0]


class _Offshore(_Coast):
    """Further out, the coast with a low marsh behind a dune, and nothing known at sea."""

    bounds, res = (-4000.0, -4000.0, 5000.0, 5000.0), 25.0

    def sample(self, x, y):
        return np.where(np.asarray(y) < -1000, 1.3, super().sample(x, y))


def test_the_sea_goes_on_as_far_as_the_distant_ground():
    water = _coast(((-500.0, 0.0), (1500.0, 0.0)))
    far = far_sea.FarSea(water, _Offshore())
    x, y = np.array([300.0, -3000.0, 300.0, 300.0]), np.array([4000.0, 3000.0, -400.0, -2000.0])
    z = _Offshore().sample(x, y)
    assert far.lowered(x, y, z) == pytest.approx([1.2 - far_sea.UNDER] * 2 + [41.2, 1.3])  # the marsh is no sea
    objects, meshes = w.build_objects(water, (0.0, 0.0), "auto", far)
    near, _ = w.build_objects(water, (0.0, 0.0), "auto")
    (one,) = objects["instances"][len(near["instances"]) :]
    assert one["transform"]["position"] == pytest.approx([500.0, 1.2, 60.0], abs=2.0)
    assert objects["templates"][one["template"]]["acr_material"] == w.LOOKS["sea"][0]
    cells = np.kron(water.blocks, w.BLOCK)
    pos, _, tri, *_ = meshes[one["template"]]
    middle = (pos[tri[::2]].mean(axis=1) + one["transform"]["position"])[:, [0, 2]]
    r, c = ((water.y1 + middle[:, 1]) // w.CELL).astype(int), ((middle[:, 0] - water.x0) // w.CELL).astype(int)
    on = (r >= 0) & (r < cells.shape[0]) & (c >= 0) & (c < cells.shape[1])
    assert not cells[r[on], c[on]].any()  # not over the water beside the road


def test_a_sea_out_of_the_corridor_is_seen_all_the_same():
    water = _coast(((-500.0, 0.0), (1500.0, 0.0)), away=900.0)
    assert not water.sea.any()
    far = far_sea.FarSea(water, _Offshore())
    assert far.level == pytest.approx(1.2) and far.surface.any()
    objects, _ = w.build_objects(water, (0.0, 0.0), "auto", far)
    assert w.LOOKS["sea"][0] in {t["acr_material"] for t in objects["templates"].values()}


def test_ground_flown_at_high_tide_is_sea_and_an_island_is_not():
    class Tides(_Offshore):
        def sample(self, x, y):
            x, y = np.asarray(x), np.asarray(y)
            z = np.where((np.abs(x - 1000) < 200) & (np.abs(y - 3000) < 200), 4.0, super().sample(x, y))
            return np.where((np.abs(x + 1000) < 200) & (np.abs(y - 3000) < 200), 25.0, z)

    far = far_sea.FarSea(_coast(((-500.0, 0.0), (1500.0, 0.0))), Tides())
    x, y = np.array([1000.0, -1000.0]), np.array([3000.0, 3000.0])
    assert far.lowered(x, y, np.array([4.0, 25.0])) == pytest.approx([1.2 - far_sea.UNDER, 25.0])


class _Two:
    """Two waters along x: a river at 100 m round y = 0 and, 20 m of bank away, a canal at 105 m."""

    bounds, res = (-1000.0, -1000.0, 2000.0, 1000.0), 1.0

    def sample(self, x, y):
        y = np.asarray(y, float)
        return np.where(np.abs(y) < 30, 100.0, np.where(np.abs(y - 60) < 10, 105.0, 106.0)) + 0.0 * np.asarray(x)


def test_a_canal_beside_a_river_has_its_own_level():
    canal = {"type": "Polygon", "coordinates": [[(-200, 50), (900, 50), (900, 70), (-200, 70), (-200, 50)]]}
    water = w.Water([_river(), canal], _Two(), *_line(500.0, True), 150.0, 7.0)
    x, y = np.full(6, 450.0), np.array([-25.0, 0.0, 29.0, 51.0, 60.0, 69.0])
    assert water.level_at(x, y) == pytest.approx([100.0] * 3 + [105.0] * 3)
    assert water.covers(x, y, _Two().sample(x, y)).all()
    objects, meshes = w.build_objects(water, (0.0, 0.0), "auto")
    for i in objects["instances"]:
        pos, _, tri, *_ = meshes[i["template"]]
        z = (pos + i["transform"]["position"])[:, 1]
        assert np.isin(z.round(3), (100.0, 105.0)).all() and np.ptp(z[tri], axis=1).max() < 1e-6


def test_a_dam_keeps_the_lake_and_the_river_at_their_levels():
    class Dam(_Ground):
        def sample(self, x, y):
            return np.where(np.abs(np.asarray(y)) < 30, np.where(np.asarray(x) < 500, 120.0, 100.0), 125.0)

    water = w.Water([_river(-200, 500), _river(500, 900)], Dam(), *_line(500.0, True), 150.0, 7.0)
    assert water.level_at(np.array([400.0, 470.0, 530.0, 600.0]), np.zeros(4)) == pytest.approx([120, 120, 100, 100])


def test_water_under_a_wide_deck_the_terrain_shows_is_at_the_rivers_level():
    class Deck(_Ground):
        def sample(self, x, y):
            return np.where(np.abs(np.asarray(x) - 500) < 20, 108.0, super().sample(x, y))

    water = w.Water([_river()], Deck(), *_line(500.0, True), 150.0, 7.0)
    assert water.level_at(np.array([500.0]), np.zeros(1)) == pytest.approx(99.5, abs=0.1)


def test_a_river_has_the_seas_level_at_its_mouth():
    water = _coast(((-500.0, 0.0), (1500.0, 0.0)))
    mouth, up = water.level_at(np.array([700.0, 700.0]), np.array([-1.0, -100.0]))
    assert mouth == pytest.approx(1.2) and up == pytest.approx(1.5)


def test_water_without_any_height_is_left_out():
    class Nothing(_Ground):
        def sample(self, x, y):
            return np.full(np.shape(x), np.nan)

    assert not w.Water([_river()], Nothing(), *_line(500.0, True), 150.0, 7.0).mask.any()


@pytest.mark.parametrize("shape, kept", [("Conduit buse", 0), ("Conduit forcé", 0), ("Canal", 1)])
def test_water_in_a_pipe_is_not_seen(monkeypatch, tmp_path, shape, kept):
    from acr_map_generator.process import landuse

    (tmp_path / "x").touch()
    monkeypatch.setattr(w.manifest, "layer_path", lambda area, layer: tmp_path / "x")
    monkeypatch.setattr(landuse, "load_features", lambda p: [{"layer": w.LAYERS[0], "type": shape, "geometry": {}}])
    assert len(w.water_shapes(None)[0]) == kept


@pytest.mark.parametrize("over, under", [(0.7, False), (4.0, True)])
def test_the_surface_keeps_clear_of_a_low_road(over, under):
    """Beside a lake and on a bridge over it: the builder's check wants nothing over the road from 1 m under it."""
    for shapes, bridged in (([_river(505.6)], False), ([_river()], True)):
        cl, on = _line(500.0, bridged)
        cl[:, 2] = 99.5 + over
        water = w.Water(shapes, _Ground(), cl, on, 150.0, 5.5)
        objects, meshes = w.build_objects(water, (0.0, 0.0), "auto")
        near = np.inf
        for i in objects["instances"]:
            pos, _, tri, *_ = meshes[i["template"]]
            x = (pos + i["transform"]["position"])[:, 0][tri] - 500.0
            near = min(near, np.where((x.min(axis=1) < 0) & (x.max(axis=1) > 0), 0, np.abs(x).min(axis=1)).min())
        assert near < 1.0 if under else 3.0 <= near < 6.0


@pytest.mark.parametrize("angle", [30, 50, 80, 120])
def test_the_sea_ends_at_a_sharp_headland(angle):
    half = np.radians(angle / 2)
    far = 800 * np.array([np.cos(half), np.sin(half)])
    tip = np.array([0.3 * np.cos(half), 0.3 * np.sin(half)])
    line = [far * [-1, 1], tip * [-1, 1], (0.0, 0.0), tip * [-1, -1], far * [-1, -1]]  # land in the west
    p = np.random.default_rng(1).uniform(-300, 300, (20000, 2))
    land = np.abs(np.arctan2(p[:, 1], -p[:, 0])) < half
    for way, sea in ((line, ~land), (line[::-1], land)):
        side = w.Shore([{"type": "LineString", "coordinates": way}]).side(p)
        assert ((side > 0) == sea).all()


def test_the_verge_of_a_bridge_over_water_stays_level_with_it():
    from acr_map_generator.export.terrain_mesh import VERGE, Frame, build_tiles

    cl, on = _line(500.0, True)
    ground = _Ground()
    bed = w.WateredGround(ground, w.Water([_river()], ground, cl, on, 150.0, 5.5), 1.5)
    corr = cl[:, 2] - ground.sample(cl[:, 0], cl[:, 1])
    tiles = build_tiles(bed, Frame(0.0, 0.0), cl[:, :2] * [1, -1], 3.0, "TarmacSmooth", corr, road_z=cl[:, 2],
                        crossfall=np.zeros(len(cl)), verbose=False, sunk=bed.sunk)  # fmt: skip
    p = np.vstack([t.positions for t in tiles])
    off = np.abs(p[:, 0] - 500)
    middle = np.abs(p[:, 1]) < 15
    assert p[middle & (off <= 3.0 + VERGE + 0.01), 2] == pytest.approx(106.0, abs=0.1)
    assert p[middle & (off > 8) & (off < 30), 2].max() < 98.5


def _line_of(*points):
    p = np.array(points, float)
    return {"type": "Polygon", "coordinates": [[*map(tuple, p), tuple(p[0])]]}


def _box(x0, x1, y0, y1):
    return _line_of((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def test_a_stream_below_a_lake_is_not_at_the_lakes_level():
    class Dam:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            return np.where(x < 500, np.where(np.abs(y) < 120, 120.0, 125.0), np.where(np.abs(y) < 8, 100.0, 104.0))

    ground = Dam()
    water = w.Water([_box(200, 500, -120, 120), _box(500, 900, -8, 8)], ground, *_line(560.0, True), 250.0, 7.0)
    x = np.array([400.0, 485.0, 498.0, 503.0, 510.0, 530.0, 580.0])
    assert water.level_at(x, np.zeros(7)) == pytest.approx([120.0] * 3 + [100.0] * 4)
    assert w.WateredGround(ground, water, 1.5).sample([503.0, 510.0], [12.0, 12.0]) == pytest.approx(104.0)


def test_a_mill_race_joined_to_its_river_keeps_its_level():
    class Race:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            race = (np.abs(y - 85) < 6) | ((np.abs(x - 300) < 6) & (y > 30) & (y < 91))
            return np.where(np.abs(y) < 30, 100.0, np.where(race, 103.0, 106.0))

    shapes = [_river(), _box(294, 800, 79, 91), _box(294, 306, 29, 91)]
    water = w.Water(shapes, Race(), *_line(500.0, True), 250.0, 7.0)
    x, y = np.array([400.0, 500.0, 600.0, 500.0]), np.array([85.0, 85.0, 85.0, 0.0])
    assert water.level_at(x, y) == pytest.approx([103.0] * 3 + [100.0], abs=0.05)


@pytest.mark.parametrize("slope", [0.01, 0.02, 0.03, 0.05])
def test_a_sloping_river_keeps_its_level_up_to_a_road_across_it(slope):
    class Slope:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x = np.asarray(x, float)
            return np.where(np.abs(x - 500) < 6, 103.0, 100.0 - slope * (x - 500)) + 0.0 * np.asarray(y)

    water = w.Water([_river(half=6.0)], Slope(), *_line(500.0, False), 150.0, 7.0)
    x = np.array([360.0, 490.0, 510.0, 640.0])
    assert water.level_at(x, np.zeros(4)) == pytest.approx(100.0 - slope * (x - 500), abs=0.2)
    assert water.covers(x, np.zeros(4), Slope().sample(x, np.zeros(4))).all()


@pytest.mark.parametrize("fall", [2.5, 6.0])
def test_the_water_goes_down_a_weir(fall):
    class Weir:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            return np.where(np.asarray(x) < 507, 100.0 + fall, 100.0) + 0.0 * np.asarray(y)

    ground = Weir()
    water = w.Water([_river(half=40.0)], ground, *_line(480.0, True), 150.0, 7.0)
    objects, meshes = w.build_objects(water, (0.0, 0.0), "auto")
    face = 0.0
    for i in objects["instances"]:
        pos, _, tri, *_ = meshes[i["template"]]
        p = (pos + i["transform"]["position"])[tri]
        across = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) / 2
        steep = np.ptp(p[..., 1], axis=1) > 0.1
        assert np.abs(p[steep][..., 0] - 507).max(initial=0) <= 1.01  # only at the weir
        assert (across[steep, 0] > 0).all() and across[~steep, 1].min() > 0  # seen from downstream
        face += across[steep, 0].sum()
    assert face == pytest.approx(80 * fall, rel=0.05)
    bed = w.WateredGround(ground, water, 1.5)
    x = np.array([470.0, 500.0, 515.0, 540.0])
    assert bed.sample(x, np.zeros(4)) == pytest.approx(ground.sample(x, np.zeros(4)) - 1.5, abs=0.05)


def test_the_surface_keeps_clear_of_a_low_road_under_the_stages_own_bridge():
    over, _ = _line(500.0, True)
    x = np.arange(400.0, 601.0, 2.0)
    low = np.column_stack([x, np.full(len(x), 34.0), np.full(len(x), 100.1)])
    water = w.Water(
        [_river()], _Ground(), np.vstack([over, low]), np.r_[[True] * len(over), [False] * len(x)], 150.0, 6.0
    )
    objects, meshes = w.build_objects(water, (0.0, 0.0), "auto")
    north = np.concatenate(
        [-(meshes[i["template"]][0][:, 2] + i["transform"]["position"][2]) for i in objects["instances"]]
    )
    at = np.concatenate([meshes[i["template"]][0][:, 0] + i["transform"]["position"][0] for i in objects["instances"]])
    assert north[(at > 410) & (at < 590)].max() <= 34.0 - 3.5


def test_points_far_from_any_shore_are_on_neither_side():
    shore = w.Shore([{"type": "LineString", "coordinates": [(0.0, 0.0), (100.0, 0.0)]}])
    p = np.column_stack([np.zeros(200_003), np.full(200_003, 9000.0)])
    p[-1] = 50.0, 10.0
    assert shore.side(p, 1500.0)[[0, -1]].tolist() == [0, 1]


@pytest.mark.parametrize("fall", [1.5, 2.5, 4.0])
def test_an_arm_round_a_weir_does_not_blend_its_two_sides(fall):
    """The weir is in the main arm at x 500; the other arm falls evenly from x 350 to 650."""

    class Arms:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            arm = 100.0 + fall * np.clip((650 - x) / 300, 0, 1)
            return np.where(y > 50, np.where((y > 70) & (y < 90), arm, 106.0), np.where(x < 500, 100.0 + fall, 100.0))

    shapes = [_box(200, 800, -25, 25), _box(300, 700, 70, 90), _box(300, 320, 24, 90), _box(680, 700, 24, 90)]

    class Ends(Arms):
        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            z = super().sample(x, y)
            return np.where(
                (y >= 25) & (y <= 70),
                np.where(np.abs(x - 310) < 10, 100.0 + fall, np.where(np.abs(x - 690) < 10, 100.0, 106.0)),
                z,
            )

    water = w.Water(shapes, Ends(), *_line(560.0, True), 300.0, 7.0)
    x = np.array([400.0, 460.0, 490.0, 505.0, 520.0, 600.0])
    want = np.where(x < 500, 100.0 + fall, 100.0)
    assert water.level_at(x, np.zeros(6)) == pytest.approx(want, abs=0.2)
    arm = np.array([360.0, 430.0, 500.0, 570.0, 640.0])
    assert water.level_at(arm, np.full(5, 80.0)) == pytest.approx(100.0 + fall * (650 - arm) / 300, abs=0.3)


@pytest.mark.parametrize("weir", [496.0, 500.0, 504.0, 508.0])
def test_a_bank_inside_the_outline_does_not_blend_a_low_weir(weir):
    class Banks:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            level = np.where(np.asarray(x) < weir, 101.5, 100.0)
            return level + np.maximum(np.abs(np.asarray(y, float)) - 16, 0) / 1.5

    water = w.Water([_river(half=20.0)], Banks(), *_line(560.0, True), 250.0, 7.0)
    x = np.array([weir - 40, weir - 20, weir + 20, weir + 40])
    assert water.level_at(x, np.zeros(4)) == pytest.approx([101.5, 101.5, 100.0, 100.0], abs=0.35)


@pytest.mark.parametrize("gap", [15.0, 20.0, 30.0])
def test_a_mill_race_close_to_its_river_is_no_island(gap):
    class Race:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            race = (y > 30 + gap) & (y < 42 + gap) | (np.abs(x - 300) < 6) & (y > 30) & (y < 42 + gap)
            return np.where(np.abs(y) <= 30, 100.0, np.where(race, 103.0, 106.0))

    shapes = [_river(), _box(294, 800, 30 + gap, 42 + gap), _box(294, 306, 29, 42 + gap)]
    water = w.Water(shapes, Race(), *_line(500.0, True), 250.0, 7.0)
    x = np.array([400.0, 500.0, 600.0])
    assert water.level_at(x, np.full(3, 36.0 + gap)) == pytest.approx([103.0] * 3, abs=0.1)


def test_no_water_hangs_behind_a_thin_dam():
    class Dam:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x = np.asarray(x, float)
            return np.where(x < 500, 120.0, np.where(x < 502, 121.0, 100.0)) + 0.0 * np.asarray(y)

    water = w.Water([_box(300, 500, -100, 100)], Dam(), *_line(450.0, True), 200.0, 7.0)
    objects, meshes = w.build_objects(water, (0.0, 0.0), "auto")
    east = max((meshes[i["template"]][0][:, 0] + i["transform"]["position"][0]).max() for i in objects["instances"])
    assert 500 <= east <= 503


def test_a_river_falls_into_a_sea_well_under_it():
    class High(_Coast):
        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            return np.where((np.abs(x - 700) < 15) & (y <= 0), 4.2, super().sample(x, y))

    objects, meshes = w.build_objects(_coast(((-500.0, 0.0), (1500.0, 0.0)), High()), (0.0, 0.0), "auto")
    face = 0.0
    for i in objects["instances"]:
        pos, _, tri, *_ = meshes[i["template"]]
        across = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]) / 2
        face += -across[np.abs(across[:, 1]) < 1e-6, 2].sum()  # towards the sea, in the north
    assert face == pytest.approx(30 * 3.0, rel=0.15)


def test_sandbanks_and_banks_inside_the_outline_are_no_pools():
    class Bars:
        bounds, res = _Ground.bounds, 1.0

        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            bar = 2.5 - np.hypot((x - 480) / 60, (y - 20) / 25) * 2.5  # 120 by 50 m
            return 100.0 + np.maximum(np.maximum(bar, (np.abs(y) - 90) / 4), 0)

    water = w.Water([_river(half=100.0)], Bars(), *_line(560.0, True), 250.0, 7.0)
    assert len(np.unique(water.body[water.mask])) == 1
    x = np.linspace(400.0, 640.0, 60)
    for y in (-95.0, 0.0, 20.0, 95.0):
        assert water.level_at(x, np.full(60, y)) == pytest.approx(100.0, abs=0.1)
    top = np.array([480.0]), np.array([20.0])
    assert not water.covers(*top, Bars().sample(*top))[0]


@pytest.mark.parametrize("slope, noise", [(0.01, 0.2), (0.02, 0.2), (0.035, 0.1), (0.04, 0.0)])
def test_a_rough_or_uneven_slope_keeps_its_level_all_along(slope, noise):
    rough = np.random.default_rng(1).normal(size=(1400, 1400))
    way = np.arange(-300.0, 1100.0)
    falls = slope * (1 + 0.4 * np.sin(way / 40))
    level = 120.0 - np.cumsum(falls)

    class River:
        bounds, res = _Ground.bounds, 1.0

        def true(self, x):
            return np.interp(x, way, level)

        def sample(self, x, y):
            x, y = np.asarray(x, float), np.asarray(y, float)
            r, c = (np.clip(v + 300, 0, 1399).astype(int) for v in (y, x))
            return self.true(x) + noise * rough[r, c]

    water = w.Water([_river(half=6.0)], River(), *_line(500.0, True), 500.0, 7.0)
    x = np.arange(10.0, 890.0, 7.0)
    assert water.level_at(x, np.zeros(len(x))) == pytest.approx(River().true(x), abs=0.6)


def test_a_steep_stream_under_a_flat_deck_still_has_water():
    class Deck(_Ground):
        def sample(self, x, y):
            x = np.asarray(x, float)
            return np.where(np.abs(x - 500) < 16, 105.0, 100 - 0.06 * (x - 500)) + 0.0 * np.asarray(y)

    water = w.Water([_river(444.0, 556.0, 8.0)], Deck(), *_line(500.0, True), 150.0, 7.0)
    assert water.mask.any()
