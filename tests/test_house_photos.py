"""The walls of the houses from photos of their fronts (process/house_photos.py): which are asked for, when it stops,
what is kept, and what the houses are drawn with (offline: no network, no photo of a real house)."""

import io
import json
from types import SimpleNamespace

import numpy as np
import pytest
import requests
from PIL import Image

from acr_map_generator import pipeline
from acr_map_generator.core.stage import SceneryConfig
from acr_map_generator.export import house_textures as tex
from acr_map_generator.export import houses as built
from acr_map_generator.job import Cancelled
from acr_map_generator.process import house_photos as hp
from acr_map_generator.process import scenery as sc
from acr_map_generator.sources.buildings import catastro


def _house(ref, x, y=5.0, shed=False):
    ring = [[x, y], [x + 8, y], [x + 8, y + 8], [x, y + 8]]
    return {"id": ref, "shed": shed, "parts": [{"ring": ring}]}


def _edge(pts):
    return np.asarray(pts, float).reshape(-1, 2)[:, 1]


class Eye:
    """Says what the photo's bytes say: b"stone 0.9"."""

    def look(self, photo):
        name, sure = photo.decode().split()
        if name == "broken":
            raise OSError("cut short")
        return name, float(sure)


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    out = []
    monkeypatch.setattr(hp.time, "sleep", out.append)
    return out


def _ask(ids, say, seen=None):
    seen = {} if seen is None else seen
    return seen, hp.ask(ids, seen, say, "Catastro", Eye)


def test_only_the_houses_by_the_road_are_asked_for_the_nearest_first(monkeypatch, pauses):
    monkeypatch.setattr(hp, "MOST", 2)
    houses = [
        _house("far", 0, 30),
        _house("C", 20, 9),
        _house("A", 40, 3),
        _house("S", 60, 2, True),
        _house("B", 80, 6),
    ]
    assert hp.to_ask(houses, _edge) == ["A", "B"]
    asked = []
    seen, short = _ask(["A", "B"], lambda r: asked.append(r) or b"stone 0.9")
    assert asked == ["A", "B"] and not short and pauses == [hp.PAUSE_S]  # between the two
    assert _ask(["A", "B"], lambda r: pytest.fail("asked again"), seen)[1] == {}


def test_an_unsure_house_takes_its_neighbours_walls():
    say = {"A": b"stone 0.95", "B": b"white 0.5", "C": None, "D": b"broken 1", "E": b"brick 0.8", "F": b"colour 0.6"}
    houses = [_house("A", 0), _house("B", 20), _house("C", 40), _house("D", 160), _house("E", 200), _house("F", 900)]
    seen, _ = _ask(list(say), say.get)
    told = {"A": "stone", "B": "stone", "C": "stone", "D": "brick", "E": "brick", "F": None}  # none near F
    assert hp.spread(houses, seen) == told
    assert hp.spread(houses, {}) == dict.fromkeys(say)


def test_it_stops_at_the_first_refusal_and_goes_on_from_there_the_next_time():
    asked = []

    def refuses(ref):
        asked.append(ref)
        if ref == "B":
            raise requests.HTTPError("403")
        return b"white 0.9"

    seen, short = _ask("ABC", refuses)
    assert asked == ["A", "B"] and short == {"failed": "Catastro", "left": 2} and list(seen) == ["A"]
    asked.clear()
    assert not _ask("ABC", lambda r: asked.append(r) or b"stone 0.9", seen)[1] and asked == ["B", "C"]


@pytest.mark.parametrize("why", [hp.NoModel("no runtime"), requests.ConnectionError("down"), OSError("disk full")])
def test_nothing_is_asked_for_without_the_network(why):
    def none():
        raise why

    short = hp.ask(["A"], {}, lambda r: pytest.fail("asked"), "Catastro", none)
    assert short == {"failed": "The image network", "left": 1}


@pytest.fixture
def stage(tmp_path, monkeypatch):
    """A stage with two houses by a straight road, planned by the scenery step."""
    (tmp_path / "scenery").mkdir()
    houses = [_house("A", 0), _house("B", 30, 7.0)]
    (tmp_path / "scenery" / "houses.json").write_text(json.dumps({"houses": houses}), encoding="utf-8")
    line = np.array([[-50.0, 0.0], [150.0, 0.0]])
    monkeypatch.setattr(sc, "_road", lambda st: {"cl": line, "hw": np.array([3.0, 3.0]), "s": np.array([0.0, 200.0])})
    monkeypatch.setattr(hp, "Eye", Eye)
    provider = SimpleNamespace(photo=lambda r: b"stone 0.9", info=SimpleNamespace(title="Catastro", id="cat"))
    monkeypatch.setattr(hp.registry, "select", lambda kind, area: provider)
    cfg = SimpleNamespace(scenery=SceneryConfig(enabled=True, houses="photos"))
    return SimpleNamespace(area=SimpleNamespace(data_dir=tmp_path), config=cfg, provider=provider)


def test_the_step_keeps_no_photo(stage):
    out = hp.look_at_houses(stage)
    assert [p.name for p in out.parent.iterdir()] == ["looks.json"]
    d = json.loads(out.read_text())
    assert d["seen"] == {"A": ["stone", 0.9], "B": ["stone", 0.9]} and set(d) == {"by", "seen", "looks"}
    assert hp.looks(stage) == {"A": "stone", "B": "stone"} and hp.failed(stage) is None


def test_photos_that_failed_are_asked_for_at_the_next_fetch_alone(stage):
    """The step waits for the server, and what is made from it is built again once the photos came."""
    step = pipeline.BY_NAME["house_photos"]
    good = stage.provider.photo

    def refuses(ref):
        raise requests.HTTPError("403")

    assert step.optional(stage) and pipeline._waiting(stage, step) is None  # never run
    stage.provider.photo = refuses
    hp.look_at_houses(stage)
    assert "Catastro" in pipeline._waiting(stage, step) and hp.looks(stage) == {"A": None, "B": None}
    failed = pipeline._house_photos_params(stage)
    stage.provider.photo = good
    hp.look_at_houses(stage)
    assert pipeline._waiting(stage, step) is None and pipeline._house_photos_params(stage) != failed


def test_a_cancelled_job_keeps_what_it_saw(stage, monkeypatch):
    def cancelled(calls=[0]):  # noqa: B006
        calls[0] += 1
        if calls[0] > 1:
            raise Cancelled()

    monkeypatch.setattr(hp, "check_cancelled", cancelled)
    with pytest.raises(Cancelled):
        hp.look_at_houses(stage)
    assert list(json.loads(hp._file(stage).read_text())["seen"]) == ["A"]


def test_the_point_cloud_is_not_read_again_for_the_photos():
    assert "process/house_photos.py" not in pipeline.BY_NAME["scenery"].code
    assert "house_photos" in pipeline.BY_NAME["stage_ir"].deps and "house_photos" in pipeline.FETCH_STEPS
    other = SimpleNamespace(config=SimpleNamespace(scenery=SceneryConfig(enabled=True, houses="stone")))
    assert not pipeline.BY_NAME["house_photos"].optional(other)


@pytest.mark.parametrize("size", [(640, 480), (480, 640), (1200, 300), (60, 50)])
def test_a_photo_as_the_network_takes_it(size):
    f = io.BytesIO()
    Image.new("RGB", size, (124, 116, 104)).save(f, "PNG")
    a = hp.crops(f.getvalue())
    assert a.shape[1:] == (3, hp.SIDE, hp.SIDE) and a.dtype == np.float32 and np.abs(a).max() < 0.02  # the mean colour


def test_a_photo_without_its_last_bytes_is_read():
    f = io.BytesIO()
    noise = np.random.default_rng(0).integers(0, 255, (480, 640, 3), dtype=np.uint8)
    Image.fromarray(noise).save(f, "JPEG")
    whole, cut = hp.crops(f.getvalue()), hp.crops(f.getvalue()[:-60])
    assert np.abs(whole[0] - cut[0]).max() == 0  # but for its last corner


def test_the_linear_model_adds_the_two_plasters_up():
    eye = object.__new__(hp.Eye)
    w = json.loads(hp.WEIGHTS.read_text(encoding="utf-8"))
    assert sorted(w["looks"]) == sorted(hp.LOOKS) and np.shape(w["weights"]) == (4, 768)
    eye.looks, eye.weights = ["brick", "colour", "stone", "white"], np.zeros((4, 768))
    eye.bias = np.log([0.05, 0.3, 0.4, 0.25])
    eye.net = type("Net", (), {"run": lambda self, out, feed: [np.ones((len(feed["pixel_values"]), 257, 384))]})()
    f = io.BytesIO()
    Image.new("RGB", (640, 480)).save(f, "PNG")
    assert eye.look(f.getvalue()) == ("colour", 0.55)  # stone is the likeliest of the four, plaster of the three


def test_a_network_that_is_not_the_one_expected_is_not_used(tmp_path, monkeypatch):
    from acr_map_generator.core import laz

    def other(url, out, **k):
        assert hp.MODEL_URL == url
        out.parent.mkdir(parents=True)
        out.write_bytes(b"something else")
        return out

    monkeypatch.setattr(hp, "app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(laz, "download", other)
    with pytest.raises(hp.NoModel):
        hp.model_path()
    assert not list((tmp_path / "models").iterdir())


def test_the_catastros_answers(monkeypatch):
    def answer(status, kind, body):
        r = requests.Response()
        r.status_code, r._content = status, body
        r.headers["Content-Type"] = kind
        monkeypatch.setattr(catastro.requests, "get", lambda url, **k: r)
        return catastro.Catastro().photo("AA")

    assert answer(200, "image/jpeg", b"x" * 3000) == b"x" * 3000
    assert answer(200, "text/html", b"x" * 3000) is None and answer(200, "image/jpeg", b"x") is None
    with pytest.raises(requests.RequestException):
        answer(403, "text/html", b"")


@pytest.mark.parametrize(
    "look, kind", [("white", "plain"), ("colour", "plain"), ("stone", "rubble"), ("brick", "brick")]
)
def test_each_look_has_its_walls(look, kind):
    assert {tex.made_of("photos", w) for w in tex.LOOKS[look]} == {kind}
    assert set(tex.LOOKS) == {*hp.LOOKS, None} and max(max(w) for w in tex.LOOKS.values()) < tex.SHED
    assert tex.walls("photos").shape == tex.walls("stone").shape


def test_a_house_is_drawn_with_its_own_walls(monkeypatch):
    used = []
    monkeypatch.setattr(built, "build", lambda b, o, wall, *a: used.append(wall) or built._Mesh())
    b = {"id": "A", "edge_m": 5.0, "shed": False, "boxes": [], "parts": [{"ring": [[0, 5], [8, 5], [8, 9]], "ground": 0.0, "low": 0.0}]}  # fmt: skip
    for look in (*hp.LOOKS, None):
        built.objects([b], lambda p, **k: np.zeros(len(p)), 0.3, "photos", (0, 0), looks={"A": look})
        assert used[-1] in tex.LOOKS[look]
