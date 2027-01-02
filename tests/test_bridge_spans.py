"""process/bridge_spans.py and export/bridge_under.py: what carries a bridge, from points made up here."""

import numpy as np
import pytest

from acr_map_generator.export import bridge_under as bu
from acr_map_generator.process import bridge_spans as bs

DEPTH, FACE = 8.0, 5.0
RNG = np.random.default_rng


def _depth(s):
    """m down to the river, the banks rising to the road over the last 10 m of a bridge from 0 to 100 m."""
    return np.interp(s, [0, 10, 90, 100], [0.0, DEPTH, DEPTH, 0.0])


def _pier(at, wide=1.5, n=30, sides=(1, -1), top=2.0):
    r = RNG(int(at))
    s, z = r.uniform(at - wide / 2, at + wide / 2, n), -r.uniform(top, DEPTH - 1, n)
    return s, np.resize(sides, n) * (FACE + r.normal(0, 0.05, n)), z


def _arched(a, b, crown=1.5, foot=6.5, seen=lambda t: np.abs(t) > 0.3):
    """The wall over an arch, hit down to its edge."""
    r = RNG(int(a))
    t = r.uniform(-1, 1, 500)
    t = t[seen(t)]
    edge = crown + (foot - crown) * np.abs(t) ** 2
    down = np.where(r.random(len(t)) < 0.5, edge, r.uniform(1.2, np.maximum(edge, 1.3)))
    return (a + b) / 2 + t * (b - a) / 2, np.resize((1, -1), len(t)) * FACE, -down


def _bush(at):
    r = RNG(int(at))
    return r.uniform(at - 4, at + 4, 150), r.uniform(3, 10, 150), -r.uniform(4, DEPTH - 1, 150)


def _tree(at):
    r = RNG(int(at))
    return r.uniform(at - 1, at + 1, 200), r.uniform(4, 9, 200), -r.uniform(1.3, DEPTH - 1, 200)


def _measured(*parts, guards=(5.0, 5.0)):
    return bs.measure(*(np.concatenate(p) for p in zip(*parts, strict=True)), _depth, guards, 0.0, 100.0)


def test_piers_stand_where_points_come_down_in_the_faces():
    b = _measured(_pier(30), _pier(50, sides=(1,)), _pier(75))
    assert [(p + q) / 2 for p, q in b.piers] == pytest.approx([30, 50, 75], abs=0.4)
    assert b.out_m == pytest.approx((FACE, FACE), abs=0.1) and not b.arches


def test_a_pier_few_points_show_is_found_by_the_others_distance():
    others = [_pier(20), _pier(40), _pier(80)]
    assert len(_measured(*others, _pier(60, n=2)).piers) == 4
    assert len(_measured(*others).piers) == 3
    assert len(_measured(*others, _pier(66, n=2)).piers) == 3


@pytest.mark.parametrize("thing", [_bush, _tree])
def test_what_grows_by_a_bridge_is_no_pier(thing):
    assert _measured(thing(50)) is None


def test_the_lowest_points_draw_the_arches():
    b = _measured(_arched(14, 50), _arched(50, 86))
    assert len(b.piers) == 1 and sum(b.piers[0]) / 2 == pytest.approx(50, abs=1)
    for arch, middle in zip(b.arches, (32, 68), strict=True):
        assert (arch.from_m + arch.to_m) / 2 == pytest.approx(middle, abs=3)
        assert arch.under(np.array([middle]))[0] == pytest.approx(1.5, abs=0.5)


def test_an_arch_that_was_not_seen_fills_its_span():
    """Between its piers, however long the one beside it is."""
    b = _measured(_arched(12, 32), _pier(32), _pier(55), _pier(78), _arched(78, 90), guards=(5.0, 5.0))
    assert len(b.piers) >= 2 and len(b.arches) == len(b.piers) + 1
    for (_, before), (after, _), arch in zip(b.piers, b.piers[1:], b.arches[1:], strict=False):
        assert (arch.from_m, arch.to_m) == (before, after)


def test_nothing_is_looked_for_under_a_short_or_low_bridge():
    s, lat, z = _pier(50)
    assert bs.measure(s, lat, z, _depth, (5.0, 5.0), 42.0, 58.0) is None
    assert bs.measure(s, lat, z / 5, lambda x: _depth(x) / 5, (5.0, 5.0), 0.0, 100.0) is None


class _River:
    bounds, res = (-500.0, -500.0, 500.0, 500.0), 1.0

    def sample(self, x, y):
        return 100.0 - _depth(np.asarray(x, float))


def _built(spans, s0=-50.0):
    s = np.arange(-50.0, 151.0)
    cl = np.column_stack([s, np.zeros(len(s)), np.full(len(s), 100.0)])
    half = np.full(len(s), 3.5)
    return bu.build_objects([spans], cl, (half, half), np.zeros(len(s)), s, _River(), (0.0, 0.0), s0, 150.0)


ARCHED = bs.Spans(
    0.0, 100.0, (5.0, 5.0), [(49.0, 51.0)], [bs.Arch(10.0, 49.0, 1.5, 6.0, 2.0), bs.Arch(51.0, 90.0, 1.5, 6.0, 2.0)]
)


def test_the_arches_are_in_light_stone_and_open_under_their_edge():
    objects, meshes = _built(ARCHED)
    (name, (pos, nrm, tri, material, uv)) = next(iter(meshes.items()))
    p = pos + objects["instances"][0]["transform"]["position"]
    assert objects["templates"][name]["acr_material"] == bu.WALLS["light_stone"].material
    assert material == "bridge_light_stone" and len(uv) == len(pos)
    assert p[np.abs(p[:, 0] - 29.5) < 1.1][:, 1].min() == pytest.approx(98.5, abs=0.1)
    assert p[:, 1].min() == pytest.approx(100 - DEPTH - bu.FOOT, abs=0.01)
    assert np.abs(p[:, 2]).max() == pytest.approx(5.0 + bu.PROUD, abs=0.01)
    a, b, c = (pos[tri[:, i]] for i in range(3))
    assert (np.einsum("ij,ij->i", np.cross(b - a, c - a), nrm[tri[:, 0]]) > -1e-6).all()


def _in_road(meshes, objects, half=3.5, across=0.0):
    """Metres from the centreline's height of what is drawn within the road's width."""
    (pos, _, tri, *_), place = next(iter(meshes.values())), objects["instances"][0]["transform"]["position"]
    a, b, c = ((pos + place)[tri[:, i]] for i in range(3))
    u, v = (x[x + y <= 1 + 1e-9] for x, y in [np.meshgrid(*[np.linspace(0, 1, 41)] * 2)] for x, y in ((x, y), (y, x)))
    p = (a[:, None] + (b - a)[:, None] * u[None, :, None] + (c - a)[:, None] * v[None, :, None]).reshape(-1, 3)
    return p[np.abs(p[:, 2]) < half][:, 1] - 100.0


@pytest.mark.parametrize("arches", [ARCHED.arches, []])
def test_nothing_that_carries_a_bridge_is_in_its_road(arches):
    objects, meshes = _built(ARCHED._replace(arches=arches))
    assert -0.9 < _in_road(meshes, objects).max() < -0.7


def test_piers_alone_are_concrete_and_stay_under_the_deck():
    objects, meshes = _built(ARCHED._replace(arches=[]))
    (pos, *_, material, _), place = next(iter(meshes.values())), objects["instances"][0]["transform"]["position"]
    assert material == "bridge_concrete"
    assert (pos + place)[:, 1].max() < 100 - bs.DECK_M + 0.1
    assert _built(ARCHED, s0=20.0) == (None, {})


def _over_itself(bridge, low, at=50.0):
    """A stage over a bridge from 5 to 95 m, which then passes under it `at` m along, `low` m lower."""
    s = np.arange(0.0, 401.0)
    over = np.column_stack([s[:101], np.zeros(101), np.full(101, 100.0)])
    under = np.column_stack([np.full(300, at), 150.0 - np.arange(300.0), np.full(300, 100.0 - low)])
    cl, half = np.vstack([over, under]), np.full(401, 3.5)

    class Ground:
        def sample(self, x, y):
            return np.full(np.shape(x), 100.0 - low)

    objects, meshes = bu.build_objects([bridge], cl, (half, half), np.zeros(401), s, Ground(), (0.0, 0.0), 0.0, 400.0)
    return objects and next(iter(meshes.values()))[0][:, 0] + objects["instances"][0]["transform"]["position"][0]


def test_no_pier_stands_in_the_stage_where_it_passes_under_its_own_bridge():
    x = _over_itself(bs.Spans(5.0, 95.0, (5.0, 5.0), [(24.0, 26.0), (49.0, 51.0), (74.0, 76.0)], []), 8.0)
    assert (np.abs(x - 50) > 20).all() and (np.abs(x - 25) < 2).any() and (np.abs(x - 75) < 2).any()


def test_an_abutments_wall_ends_before_the_stage_that_passes_under_it():
    arched = bs.Spans(5.0, 95.0, (5.0, 5.0), [], [bs.Arch(30.0, 80.0, 1.5, 6.0, 2.0)])
    x = _over_itself(arched, 12.0, at=22.0)
    assert (np.abs(x - 22) > 3.5).all() and x.min() > 25 and x.max() > 85


def test_a_bridge_driven_twice_keeps_its_piers():
    """Back over the same deck: it is no road under it."""
    s = np.arange(0.0, 401.0)
    cl = np.column_stack(
        [np.where(s <= 200, s, 400 - s), np.where(s <= 200, 0.0, 0.5), np.where(s <= 200, 100.0, 99.95)]
    )
    half = np.full(401, 3.5)

    class Ground:
        def sample(self, x, y):
            return np.full(np.shape(x), 90.0)

    piers = bs.Spans(50.0, 150.0, (5.0, 5.0), [(74.0, 76.0), (99.0, 101.0)], [])
    objects, _ = bu.build_objects([piers], cl, (half, half), np.full(401, 0.02), s, Ground(), (0.0, 0.0), 0.0, 400.0)
    assert objects["instances_total"] == 1


@pytest.mark.parametrize(("low", "drawn"), [(7.0, False), (12.0, True)])
def test_arches_low_over_the_stage_itself_are_left_out(low, drawn):
    arched = bs.Spans(5.0, 95.0, (5.0, 5.0), [], [bs.Arch(20.0, 80.0, 1.5, 6.0, 2.0)])
    assert (_over_itself(arched, low) is not None) is drawn


@pytest.mark.parametrize(("long_m", "used"), [(60.0, True), (12.0, False)])
def test_a_build_measures_what_carries_a_bridge_whatever_is_placed(example_location, monkeypatch, long_m, used):
    import json

    from acr_map_generator import pipeline
    from acr_map_generator.core import manifest
    from acr_map_generator.core.stage import load_stage

    example_location("ss1")
    path = load_stage("x_t").path
    path.write_text(path.read_text(encoding="utf-8") + "\n[roadside]\nenabled = true\nruns = []\n", encoding="utf-8")
    line = path.parent / "line.geojson"
    props = {"structures": [{"from_m": 10.0, "to_m": 10.0 + long_m}]}
    line.write_text(json.dumps({"features": [{"properties": props}]}), encoding="utf-8")
    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: line)
    assert pipeline._unused(load_stage("x_t"), pipeline.BY_NAME["pavements"]) is not used


@pytest.mark.parametrize(("runs", "goes_on"), [("runs = []", True), ("", False)])
def test_a_build_goes_on_without_piers_when_the_point_cloud_cannot_be_fetched(
    example_location, monkeypatch, capsys, runs, goes_on
):
    from types import SimpleNamespace

    from acr_map_generator import pipeline
    from acr_map_generator.core.stage import load_stage

    example_location("ss1")
    path = load_stage("x_t").path
    path.write_text(path.read_text(encoding="utf-8") + f"\n[roadside]\nenabled = true\n{runs}\n", encoding="utf-8")

    def offline(st):
        raise ConnectionError("no network")

    ran = []
    after = SimpleNamespace(name="after", optional=lambda st: True, run=lambda st: ran.append(1))
    step = SimpleNamespace(name="pavements", optional=lambda st: True, run=offline)
    monkeypatch.setattr(pipeline, "STEPS", [step, after])
    monkeypatch.setattr(pipeline, "BY_NAME", {"pavements": step, "after": after})
    monkeypatch.setattr(pipeline, "_carried_bridge", lambda st: True)
    monkeypatch.setattr(pipeline, "_fingerprint", lambda *a: "")
    monkeypatch.setattr(pipeline, "_state", lambda *a: ("missing", "never built"))
    monkeypatch.setattr(pipeline, "_drop_other_crs", lambda *a: None)
    done = [r["status"] for r in pipeline.build("x_t")]
    assert done == (["skipped", "built"] if goes_on else ["failed"]) and bool(ran) is goes_on
    assert ("what carries the bridges is not measured" in capsys.readouterr().out) is goes_on
