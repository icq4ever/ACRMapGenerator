"""Pavements and their lowered kerbs: measured in made-up ground points whose kerbs are known, and built into the mesh."""

import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
import requests

from acr_map_generator.core.registry import SEALED
from acr_map_generator.export.roadside import pavement_profile
from acr_map_generator.export.terrain_mesh import KERB_TOP, PavedGround
from acr_map_generator.process import groundcover as gc
from acr_map_generator.process import pavements as pv
from acr_map_generator.sources.groundcover.ign_cosia import COLOURS, classes_of

LENGTH, HALF, KERB, HEIGHT, WIDTH = 160.0, 3.0, 3.2, 0.12, 2.0
FROM, TO = 30.0, 130.0
DROPS = ((52.0, 56.0), (90.0, 98.0))  # the low parts; ramps of 0.5 m on both sides


class Sealed:
    """Sealed ground everywhere, or as far from the line (y = 0) as `out`."""

    def __init__(self, out=np.inf):
        self.out = out

    def at(self, x, y):
        return np.where(np.abs(y) <= self.out, SEALED, 0).astype(np.uint8)

    def known(self, x, y):
        return np.ones(np.shape(x), bool)


def _line(n=161):
    return np.column_stack([np.linspace(0, LENGTH, n), np.zeros(n), np.full(n, 100.0)])


def _raised(x, drops=DROPS):
    up = np.where((x >= FROM) & (x <= TO), HEIGHT, 0.0)
    for a, b in drops:
        up = np.minimum(up, np.interp(x, [a - 0.5, a, b, b + 0.5], [HEIGHT, 0.02, 0.02, HEIGHT]))
    return up


def _points(height, density=14.0, noise=0.015, seed=1):
    """Ground points round the line; height(x, m left of the line): above the road."""
    rng = np.random.default_rng(seed)
    n = int(LENGTH * 24 * density)
    x, y = rng.uniform(0, LENGTH, n), rng.uniform(-12, 12, n)
    return np.column_stack([x, y, 100.0 + height(x, y) + rng.normal(0, noise, n)])


def _measure(points, cover=None, built=None, side_roads=()):
    cl = _line()
    half = np.full(len(cl), HALF)
    none = np.zeros((0, 3))
    return pv.measure(points, none if built is None else built, cl, (half, half), 0.0 * half, cover, side_roads)


def _left_pavement(x, y):
    return np.where(y > KERB, _raised(x), 0.0)


def test_a_pavement_with_its_lowered_kerbs():
    found = _measure(_points(_left_pavement), Sealed(KERB + WIDTH))
    assert found["right"] == []
    (r,) = found["left"]
    assert r.from_m == pytest.approx(FROM, abs=0.5) and r.to_m == pytest.approx(TO, abs=0.5)
    assert r.height_m == pytest.approx(HEIGHT, abs=0.01) and r.width_m == pytest.approx(WIDTH, abs=0.3)
    assert np.abs(r.kerb_m - KERB).max() < 0.15
    assert len(r.drops) == len(DROPS)
    for d, (a, b) in zip(r.drops, DROPS):
        assert d.low_from_m == pytest.approx(a, abs=0.35) and d.low_to_m == pytest.approx(b, abs=0.35)
        assert d.from_m < d.low_from_m < d.low_to_m < d.to_m
        assert d.height_m == pytest.approx(0.02, abs=0.015)


@pytest.mark.parametrize(
    "height",
    [
        lambda x, y: np.clip(np.abs(y) - HALF, 0, 2) * 0.12,  # a bank: it rises all the way
        lambda x, y: np.where(np.abs(y) > KERB, 0.6, 0.0),  # a wall
        lambda x, y: 0.0 * x,
    ],
)
def test_what_is_no_kerb(height):
    assert _measure(_points(height), Sealed()) == {"left": [], "right": []}


def test_the_kerb_is_the_first_step_from_the_road():
    """A narrow pavement with a higher step at its back for 20 m, higher than the kerb: the line keeps to the kerb."""
    back = lambda x, y: (y > KERB + 0.6) & (x > 60) & (x < 80)  # noqa: E731
    ground = _points(lambda x, y: np.where(y > KERB, _raised(x, ()) / 2, 0.0) + 0.1 * back(x, y))
    houses = np.array([[x, y, 104.0] for x in np.arange(0, LENGTH, 0.5) for y in (-12.0, 12.0)])
    (r,) = _measure(ground, Sealed(), built=houses)["left"]
    assert np.abs(r.kerb_m - KERB).max() < 0.2 and r.to_m - r.from_m == pytest.approx(TO - FROM, abs=1.5)


@pytest.mark.parametrize("wider", [1.5, 2.0])
def test_the_kerb_is_followed_into_a_lay_by(wider):
    line = lambda x: KERB + np.interp(x, [70.0, 75.0, 95.0, 100.0], [0.0, wider, wider, 0.0])  # noqa: E731
    (r,) = _measure(_points(lambda x, y: np.where(y > line(x), 0.7 * _raised(x, ()), 0.0)), Sealed())["left"]
    level = (np.abs(r.s - 72.5) > 4.5) & (np.abs(r.s - 97.5) > 4.5)
    assert np.abs(r.kerb_m - line(r.s))[level].max() < 0.25
    assert np.abs(r.kerb_m - line(r.s)).max() < 0.8


def test_a_ramp_between_two_kerbs_is_no_kerb():
    kerb = lambda x: (np.abs(x - 50) < 10) | (np.abs(x - 100) < 10)  # noqa: E731
    ramp = lambda x, y: 0.12 * np.clip(y - 2.0, 0.0, 3.0)  # noqa: E731
    ground = _points(
        lambda x, y: np.where(kerb(x), HEIGHT * (y > KERB), np.where((x > 60) & (x < 90), ramp(x, y), 0.0))
    )
    assert len(_measure(ground, Sealed())["left"]) == 2


def test_a_low_kerb_beside_a_raised_gutter_is_one():
    ground = _points(lambda x, y: np.where((x > FROM) & (x < TO), 0.04 * (y > KERB - 0.5) + 0.07 * (y > KERB), 0.0))
    (r,) = _measure(ground, Sealed())["left"]
    assert np.abs(r.kerb_m - KERB).max() < 0.25


def test_a_step_with_grass_behind_is_no_pavement():
    assert _measure(_points(_left_pavement), Sealed(KERB))["left"] == []


def test_too_few_points_say_nothing():
    assert _measure(_points(_left_pavement, density=1.5), Sealed()) == {"left": [], "right": []}


def test_without_a_map_of_sealed_ground_only_between_buildings():
    points = _points(_left_pavement)
    assert _measure(points)["left"] == []
    x = np.arange(0, LENGTH, 1.0)
    houses = np.vstack([np.column_stack([x, 0 * x + o, 0 * x + 106]) for o in (9.0, -9.0)])
    assert len(_measure(points, built=houses)["left"]) == 1
    assert _measure(points, built=houses[: len(x)])["left"] == []  # on one side only


def test_a_kerb_with_gravel_or_grass_behind_it_between_buildings():
    points = _points(_left_pavement)
    x = np.arange(0, LENGTH, 1.0)
    houses = np.vstack([np.column_stack([x, 0 * x + o, 0 * x + 106]) for o in (9.0, -9.0)])
    (r,) = _measure(points, Sealed(KERB), built=houses)["left"]
    assert (r.surface, r.width_m) == ("grass", 0.8)
    bank = _points(lambda x, y: np.where(y > HALF + 1.6, _raised(x), 0.0))  # a garden's foot, past a strip by the road
    assert _measure(bank, Sealed(KERB), built=houses)["left"] == []
    assert len(_measure(bank, Sealed(), built=houses)["left"]) == 1


def test_a_drive_that_is_not_sealed_does_not_cut_the_pavement():
    class Drive(Sealed):
        def at(self, x, y):
            return np.where((x > 73) & (x < 79), 0, super().at(x, y))

    (r,) = _measure(_points(lambda x, y: np.where(y > KERB, _raised(x, ((74.0, 78.0),)), 0.0)), Drive())["left"]
    assert r.from_m == pytest.approx(FROM, abs=0.5) and r.to_m == pytest.approx(TO, abs=0.5)
    assert len(r.drops) == 1


@pytest.mark.parametrize(("kind", "runs"), [("residential", 2), ("service", 1)])
def test_a_street_ends_the_pavement_and_a_service_road_crosses_it(kind, runs):
    street = np.array([[94.0, 0.0], [94.0, 30.0]])
    left = _measure(_points(_left_pavement), Sealed(), side_roads=[(street, kind)])["left"]
    assert len(left) == runs
    if runs == 2:
        assert left[0].to_m == pytest.approx(90, abs=0.4) and left[1].from_m == pytest.approx(98, abs=0.4)


def _run(**more):
    s = np.arange(30.0, 131.0)
    return pv.Run(30.0, 130.0, HEIGHT, WIDTH, s, np.full(len(s), KERB), **more)


DROP = pv.Drop(51.5, 52.0, 56.0, 56.5, 0.02)


def test_the_profile_says_what_each_pavement_is_made_of():
    far = replace(_run(surface="slabs"), from_m=140.0, to_m=150.0)
    p = pavement_profile([_run(surface="gravel"), far])
    assert p.material(np.array([29.9, 60.0, 130.1, 145.0])).tolist() == ["pavement_gravel"] * 3 + ["pavement"]
    assert pavement_profile([_run(surface="grass")]).material(np.array([60.0])).tolist() == ["terrain"]


def test_the_profile_is_low_just_where_the_kerb_is():
    p = pavement_profile([_run(drops=[DROP])])
    kerb, back, width = p.at([10, 40, 51.4, 52, 54, 56, 56.6, 90, 140])
    assert kerb == pytest.approx([0, HEIGHT, HEIGHT, 0.02, 0.02, 0.02, HEIGHT, HEIGHT, 0], abs=1e-3)
    assert back[2:6] == pytest.approx([HEIGHT] * 4)  # the slope is between the kerb and the back
    assert (width[[0, -1]] == 0).all() and width[1] == 2.0
    assert np.all(np.diff(p.s) > 0)
    assert {51.5, 52.0, 56.0, 56.5} <= set(p.s.tolist())  # the mesh has a row at each


def test_placed_runs_take_what_was_measured_there():
    found = {"left": [_run(drops=[DROP])], "right": []}
    row = {"side": "left", "height_m": None, "width_m": None}
    placed = [
        row | {"kind": "pavement", "from_m": 40.0, "to_m": 100.0},
        row | {"kind": "dropped_kerb", "from_m": 52.1, "to_m": 55.9},
        row | {"kind": "dropped_kerb", "from_m": 70.0, "to_m": 73.0},
        {**row, "side": "right", "kind": "pavement", "from_m": 10.0, "to_m": 30.0},
    ]
    sides = pv.stretches(found, placed)
    (r,) = sides["left"]
    assert (r.from_m, r.to_m, r.height_m, r.width_m) == (40.0, 100.0, HEIGHT, WIDTH)
    assert r.drops == [DROP, pv.Drop(69.5, 70.0, 73.0, 73.5, pv.LOWERED_M)]
    assert sides["right"][0].height_m == pv.HEIGHT_M and sides["right"][0].drops == []
    assert pv.stretches(found, []) == {"left": [], "right": []}  # all taken out by hand
    assert pv.stretches(found, None) is found


def test_the_road_ends_at_the_kerb_but_where_its_edge_is_drawn():
    s = np.arange(0.0, 161.0)
    hw = (np.full(161, HALF), np.full(161, HALF))
    sides = {"left": [_run()], "right": []}
    left, right = pv.kerbed_edges(sides, s, hw)
    assert left[30:131] == pytest.approx(KERB) and left[[0, 20, 140]] == pytest.approx(HALF)
    assert (right == HALF).all()
    drawn = np.zeros(161, bool)
    drawn[60:80] = True
    left, _ = pv.kerbed_edges(sides, s, hw, (drawn, ~drawn))
    assert left[60:80] == pytest.approx(HALF) and left[85] == pytest.approx(KERB)


class _Flat:
    bounds, res = (0.0, 0.0, 1.0, 1.0), 0.5

    def sample(self, x, y):
        return np.full(np.broadcast(x, y).shape, 99.0)


def test_what_stands_beside_the_road_stands_on_the_pavement():
    cl = _line()
    half = np.full(len(cl), KERB)
    none = pavement_profile([])
    ground = PavedGround(_Flat(), cl, (half, half), 0.0 * half, (pavement_profile([_run(drops=[DROP])]), none))
    y = KERB + 1.0
    z = ground.sample(np.array([40.0, 40.0, 54.0, 10.0]), np.array([y, -y, KERB + KERB_TOP + 0.01, y]))
    assert z[[1, 3]] == pytest.approx(99.0)
    assert z[0] == pytest.approx(100 + HEIGHT + 0.02 * (1 - KERB_TOP), abs=0.005)
    assert z[2] == pytest.approx(100.02, abs=0.005)


def test_cosia_colours():
    rgb = np.array([[*COLOURS.values(), (255, 255, 255), (70, 74, 19), (168, 171, 181)]], np.uint8)
    assert classes_of(rgb).tolist() == [[*COLOURS, 0, 0, SEALED]]


def test_cosia_fills_what_the_newest_edition_lacks_from_the_older(monkeypatch):
    import io

    from PIL import Image

    from acr_map_generator.sources.groundcover import ign_cosia

    white, sealed = (
        (255, 255, 255),
        next(c for c in COLOURS.values() if classes_of(np.array([[c]], np.uint8)) == SEALED),
    )
    other = next(c for c in COLOURS.values() if classes_of(np.array([[c]], np.uint8)) not in (0, SEALED))
    pictures = dict(zip(ign_cosia.LAYERS, ([[other, white]], [[sealed, sealed]])))
    asked = []

    def picture(layer, bbox, px):
        asked.append(layer)
        out = io.BytesIO()
        Image.fromarray(np.array(pictures[layer] * 2, np.uint8)).save(out, "PNG")
        return out.getvalue()

    monkeypatch.setattr(ign_cosia, "_picture", picture)
    got = ign_cosia.IgnCosia().fetch_classes((0, 0, 1, 1), 2, ign_cosia.CRS)
    assert got[0].tolist() == [classes_of(np.array([[other]], np.uint8))[0, 0], SEALED]
    assert asked == list(ign_cosia.LAYERS)[:2]


def test_the_ground_cover_is_read_by_place(tmp_path):
    grid = np.zeros((4, 4), np.uint8)
    grid[0, 3] = SEALED  # the north-east cell
    np.savez_compressed(tmp_path / "a.npz", cover=grid)
    (tmp_path / "index.json").write_text(
        '{"cell_m": 1.0, "tile_m": 4.0, "tiles": [{"file": "a.npz", "ix": 1, "iy": 0}], "missing": []}',
        encoding="utf-8",
    )
    c = gc.GroundCover(tmp_path / "index.json")
    assert c.at([7.5, 4.5, 3.5], [3.5, 0.5, 3.5]).tolist() == [SEALED, 0, 0]
    assert c.known([7.5, 3.5], [3.5, 3.5]).tolist() == [True, False]


def test_the_pavements_back_edge_is_on_it_where_the_road_gets_wider():
    """The mesh's rows at a lowered kerb's own places, the road's half width changing between the samples."""
    cl = _line()
    half = HALF + 0.3 * np.sin(np.arange(len(cl)))
    ground = PavedGround(_Flat(), cl, (half, half), 0.0 * half, (pavement_profile([_run()]), pavement_profile([])))
    x = np.random.default_rng(1).uniform(35, 125, 200)
    z = ground.sample(x, np.interp(x, cl[:, 0], half) + WIDTH)
    assert z.min() > 100.05
    assert ground.sample(x, np.interp(x, cl[:, 0], half) + WIDTH + 0.2).max() == pytest.approx(99.0)


@pytest.mark.parametrize(
    ("down", "asked", "missing"),
    [(range(99), gc.GIVE_UP, 9), (range(4, 99), gc.GIVE_UP + gc.AT_ONCE, 5), ([0], 9, 1), ([], 9, 0)],
)
def test_a_ground_cover_server_that_is_down_is_not_asked_on(tmp_path, monkeypatch, down, asked, missing):
    """One picture it never gives does not keep the others from coming."""
    calls = []

    def answer(box, px):
        calls.append(box)
        if box[0] / (gc.BLOCK * gc.TILE) in down:
            raise requests.ConnectTimeout("no")
        return np.zeros((px, px), np.uint8)

    index, _ = _fetch_cover(tmp_path, monkeypatch, [(gc.BLOCK * i, 0) for i in range(9)], answer)
    assert (len(calls), len(index["missing"])) == (asked, missing)


def test_the_ground_cover_comes_in_large_pictures_cut_into_tiles(tmp_path, monkeypatch):
    calls = []

    def answer(box, px):  # each cell says which tile it is in, north up
        calls.append(box)
        x = box[0] + (np.arange(px) + 0.5) * gc.CELL
        y = box[3] - (np.arange(px) + 0.5) * gc.CELL
        return (np.floor(x / gc.TILE)[None, :] % 10 * 10 + np.floor(y / gc.TILE)[:, None] % 10).astype(np.uint8)

    tiles = [(4, 8), (5, 8), (5, 9), (6, 8)]
    index, folder = _fetch_cover(tmp_path, monkeypatch, tiles, answer)
    assert len(calls) == 2 and len(index["tiles"]) == 4
    cover = gc.GroundCover(folder / "index.json")
    for x, y in tiles:
        assert (cover.tile(x, y) == x % 10 * 10 + y % 10).all() and cover.tile(x, y).shape == (512, 512)


def _fetch_cover(tmp_path, monkeypatch, tiles, answer):
    class Provider:
        info = SimpleNamespace(id="fake")

        def fetch_classes(self, box, px, crs):
            return answer(box, px)

    area = SimpleNamespace(crs="EPSG:2154", kind_dir=lambda kind: tmp_path)
    monkeypatch.setattr(gc.manifest, "layer_path", lambda area, kind: tmp_path / "reach")
    monkeypatch.setattr(gc.manifest, "record", lambda *a, **k: None)
    monkeypatch.setattr(gc.registry, "select", lambda kind, area: Provider())
    monkeypatch.setattr(gc, "read_line", lambda path: np.zeros((2, 3)))
    monkeypatch.setattr(gc, "tiles_near", lambda *a: tiles)
    index = gc.fetch_groundcover(SimpleNamespace(area=area, name="x"))
    return json.loads(index.read_text()), index.parent


@pytest.mark.parametrize(
    ("answers", "waits", "reads"),
    [
        ([429, 200], [7.0], [20, 20]),  # as long as it says
        ([503, "dropped", 200], [2.0, 4.0], [20, 20, 20]),
        (["cut", 200], [2.0], [20, 20]),
        (["slow", 200], [], [20, 120]),
        (["slow", "slow"], [], [20, 120]),
        (["stalled", 200], [], [20, 120]),
        (["closed", "closed", 200], [2.0, 4.0], [20, 20, 20]),
    ],
)
def test_cosia_waits_as_the_server_asks(monkeypatch, answers, waits, reads):
    from acr_map_generator.sources.groundcover import ign_cosia

    left, slept, given = list(answers), [], []

    def get(url, params, headers, timeout):
        given.append(timeout[1])
        a = left.pop(0)
        if isinstance(a, str):
            kinds = {"slow": requests.ReadTimeout, "closed": requests.ConnectTimeout}
            kinds["cut"] = requests.exceptions.ChunkedEncodingError
            raise kinds.get(a, requests.ConnectionError)("Read timed out." if a == "stalled" else "x")
        kind = "image/png" if a == 200 else "text/plain"
        return SimpleNamespace(
            ok=a == 200, status_code=a, content=b"it", text="", headers={"content-type": kind, "retry-after": "7"}
        )

    monkeypatch.setattr(ign_cosia.requests, "get", get)
    monkeypatch.setattr(ign_cosia.time, "sleep", slept.append)
    if answers[-1] == 200:
        assert ign_cosia._picture("a", (0, 0, 1, 1), 2) == b"it"
    else:
        with pytest.raises(requests.RequestException):
            ign_cosia._picture("a", (0, 0, 1, 1), 2)
    assert (slept, given) == (waits, reads)
    assert (
        ign_cosia._busy_wait("9999") == ign_cosia.BUSY_WAIT[1] and ign_cosia._busy_wait(None) == ign_cosia.BUSY_WAIT[0]
    )


def test_an_edge_drawn_by_hand_stays_whoever_asks_for_the_kerbs(monkeypatch):
    from acr_map_generator.core import files, manifest
    from acr_map_generator.export import roadside

    s = np.arange(0.0, 161.0)
    measured = {"left_m": [HALF] * 161, "right_m": [HALF] * 161}
    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: None)
    monkeypatch.setattr(files, "read_feature", lambda path: {"properties": measured})
    drawn = np.where((s > 60) & (s < 80), HALF + 1, HALF)
    left, _ = roadside._kerbed(
        SimpleNamespace(area=None), {"left": [_run()], "right": []}, s, (drawn, np.full(161, HALF))
    )
    assert left[70] == HALF + 1 and left[[40, 100]] == pytest.approx(KERB)


def test_a_measurement_is_of_the_centre_line_it_was_made_along(tmp_path, monkeypatch, capsys):
    line, found = tmp_path / "centreline.geojson", tmp_path / "pavements.json"
    layers = {"centreline": line, "pavements": found}
    monkeypatch.setattr(pv.manifest, "layer_path", lambda area, kind: layers[kind])

    def goes(*points, **more):
        line.write_text(json.dumps({"features": [{"geometry": {"coordinates": points}, "properties": more}]}))

    goes([0, 0, 5], [9, 0, 5])
    assert pv.load_pavements(None) is None
    found.write_text(json.dumps({"line": pv.line_print(None), "sides": {"left": []}}))
    assert pv.load_pavements(None) == {"left": []}
    goes([0, 0, 5], [9, 1, 5])
    assert pv.load_pavements(None) is None
    assert "WARNING" in capsys.readouterr().out
    goes([0, 0, 6], [9, 0, 6], left_m=[3, 3])  # its heights and edges only
    assert pv.load_pavements(None) == {"left": []}


def test_a_pavement_on_a_bridge_is_found_and_as_wide_as_its_deck():
    """No map of the ground nor buildings over a river: the deck's points say it is sealed, and where it ends."""
    points = _points(_left_pavement)
    deck = points[(points[:, 1] > -HALF) & (points[:, 1] < KERB + 1.4)]
    cl = _line()
    half, none = np.full(len(cl), HALF), np.zeros((0, 3))
    find = lambda decks: pv.measure(points, none, cl, (half, half), 0.0 * half, None, (), decks=decks)["left"]  # noqa: E731
    assert find(None) == []
    (r,) = find(deck)
    assert r.width_m == pytest.approx(1.4, abs=0.1) and r.from_m == pytest.approx(FROM, abs=0.5)


def test_a_thin_railing_is_found_along_a_line_of_few_points():
    """The centre line has a point every 2 m: what lies between two of them counts too."""
    rng, found = np.random.default_rng(3), 0
    line = np.column_stack([np.arange(0.0, 81.0, 2.0), np.zeros(41), np.full(41, 50.0)])
    c = {"cl": line, "cf": np.zeros(41)}
    for _ in range(20):
        n, m = 80 * 10 * 12, int(80 * 0.6)
        deck = np.column_stack([rng.uniform(0, 80, n), rng.uniform(-5, 5, n), 50 + rng.normal(0, 0.01, n)])
        rail = np.column_stack([rng.uniform(0, 80, m), 4.8 + rng.uniform(-0.05, 0.05, m), np.full(m, 51.05)])
        found += bool(pv._guards(np.vstack([deck, rail]), c, [(5.0, 75.0)])["left"])
    assert found >= 18
