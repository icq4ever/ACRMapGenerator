"""The Catastro's buildings: the answers read, the squares asked for, where it has them, and what the app is told
(offline)."""

from types import SimpleNamespace

import numpy as np
import pytest
import requests

from acr_map_generator import pipeline
from acr_map_generator.core import registry
from acr_map_generator.core.area import Area
from acr_map_generator.core.stage import SceneryConfig
from acr_map_generator.process import scenery as sc
from acr_map_generator.sources.buildings import catastro

HEAD = (
    '<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:b="urn:base" '
    'xmlns:bu="http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0">'
)


def _part(ref, floors, outer, hole=None):
    ring = lambda tag, v: f"<gml:{tag}><gml:LinearRing><gml:posList>{v}</gml:posList></gml:LinearRing></gml:{tag}>"  # noqa: E731
    return (
        f"<gml:featureMember><bu:BuildingPart><b:localId>{ref}</b:localId><gml:Surface><gml:patches><gml:PolygonPatch>"
        f"{ring('exterior', outer)}{ring('interior', hole) if hole else ''}</gml:PolygonPatch></gml:patches></gml:Surface>"
        f"<bu:numberOfFloorsAboveGround>{floors}</bu:numberOfFloorsAboveGround></bu:BuildingPart></gml:featureMember>"
    )


SQUARE = "0 0 10 0 10 8 0 8 0 0"
ANSWER = (HEAD + _part("AA_part1", 2, SQUARE) + _part("BB_part1", "", SQUARE, "2 2 4 2 4 4 2 4 2 2")
          + "</gml:FeatureCollection>").encode()  # fmt: skip


def _building(ref, use, began="1935-01-01T00:00:00"):
    value = f"<bu:currentUse>{use}</bu:currentUse>" if use else ""
    return (
        f"<gml:featureMember><bu:Building><b:localId>{ref}</b:localId><b:beginning>{began}</b:beginning>{value}"
        "</bu:Building></gml:featureMember>"
    )


BUILDINGS = (HEAD + _building("AA", "1_residential") + _building("BB", None) + "</gml:FeatureCollection>").encode()


def _area(w, s, crs="EPSG:25830"):
    return Area("t", "t", w, s, w + 0.02, s + 0.02, crs, 1.0)


def test_an_answer_read():
    a, b = catastro.parse(ANSWER)
    assert (a["id"], a["building"], a["floors"], len(a["rings"])) == ("AA_part1", "AA", 2, 1)
    assert b["floors"] is None and len(b["rings"]) == 2  # storeys not stated; a courtyard
    assert catastro.parse_buildings(BUILDINGS) == {
        "AA": {"use": "residential", "year": 1935},
        "BB": {"use": None, "year": 1935},
    }
    for read in (catastro.parse, catastro.parse_buildings):
        with pytest.raises(ValueError, match="refused"):
            read(b"<ows:ExceptionReport xmlns:ows='x'><ows:T>area too large</ows:T></ows:ExceptionReport>")


def test_each_square_is_asked_for_once_and_a_part_on_two_squares_comes_once(tmp_path, monkeypatch):
    asked = []

    def get(url, params, **kw):
        what = next(v for v in params.values() if str(v).startswith("BU:"))
        asked.append((what, params["bbox"]))
        return SimpleNamespace(
            content=ANSWER if what == "BU:BuildingPart" else BUILDINGS, raise_for_status=lambda: None
        )

    monkeypatch.setattr(catastro.requests, "get", get)
    p = registry.get("buildings", "es_catastro_bu")
    boxes = [(100, 100, 600, 200), (150, 100, 650, 200)]  # two squares, asked for by both boxes
    got = p.outlines(boxes, "EPSG:25830", tmp_path)
    squares = ["0,0,500,500", "500,0,1000,500"]
    assert sorted(asked) == [(w, q) for w in ("BU:Building", "BU:BuildingPart") for q in squares]
    # each part with its building's use and year; without a declared use (a dam, a wall) it is no building
    assert [(o["id"], o["use"], o["year"]) for o in got] == [("AA_part1", "residential", 1935)]
    assert p.outlines(boxes, "EPSG:25830", tmp_path) == got and len(asked) == 4  # kept


def test_a_part_numbered_otherwise_in_the_next_square_comes_once(tmp_path, monkeypatch):
    """The service numbers a building's parts anew in every answer (seen in l'Albiol: a house drawn twice over)."""
    other = "10 0 20 0 20 8 10 8 10 0"
    got = iter([_part("AA_part1", 2, SQUARE) + _part("AA_part2", 1, other),
                _part("AA_part1", 1, other) + _part("AA_part2", 2, SQUARE)])  # fmt: skip
    monkeypatch.setattr(catastro, "WORKERS", 1)
    monkeypatch.setattr(
        catastro, "_ask",
        lambda what, crs, box: (HEAD + next(got) + "</gml:FeatureCollection>").encode() if what.endswith("Part") else BUILDINGS,
    )  # fmt: skip
    out = registry.get("buildings", "es_catastro_bu").outlines([(100, 100, 600, 200)], "EPSG:25830", tmp_path)
    assert sorted(p["floors"] for p in out) == [1, 2]


def test_spain_has_it_and_its_neighbours_not():
    assert registry.select("buildings", _area(-3.82, 41.12)).info.id == "es_catastro_bu"
    with pytest.raises(LookupError):
        registry.select("buildings", _area(2.0, 47.0, "EPSG:2154"))


@pytest.mark.parametrize(
    "place, lon, lat, has",
    [
        ("Bilbao", -2.93, 43.26, False),
        ("San Sebastián", -1.98, 43.31, False),
        ("Vitoria", -2.67, 42.85, False),
        ("Laguardia, south of Álava", -2.58, 42.55, False),
        ("Pamplona", -1.64, 42.81, False),
        ("Tudela, south of Navarre", -1.61, 42.06, False),
        ("Castro Urdiales, Cantabria", -3.22, 43.38, True),
        ("Miranda de Ebro, Burgos", -2.94, 42.68, True),
        ("Haro, La Rioja", -2.85, 42.57, True),
        ("Logroño", -2.45, 42.46, True),
        ("Jaca, Aragon", -0.55, 42.57, True),
    ],
)
def test_not_where_the_cadastre_is_another(place, lon, lat, has):
    """The Basque Country and Navarre keep their own: the national one has no building there."""
    info = catastro.Catastro.info
    assert info.contains(lon, lat) is has
    assert info.covers(_area(lon - 0.01, lat - 0.01)) is has


def _stage(area, **cfg):
    return SimpleNamespace(area=area, config=SimpleNamespace(scenery=SceneryConfig(enabled=True, **cfg)))


def test_where_houses_can_stand_as_they_are(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_scenery_index", lambda st: tmp_path / "none.json")
    pedraza = _area(-3.82, 41.12)
    sup = sc.data_support(_stage(pedraza))
    assert sup["ok"] and sup["buildings"] and not sup["trees"] and sup["outlines"]
    assert any("Houses" in n for n in sup["notes"])  # no point cloud: the game's houses cannot be placed there
    catalonia = _area(1.10, 41.30, "EPSG:25831")
    assert sc.data_support(_stage(catalonia))["outlines"]
    portugal = _area(-8.0, 39.5, "EPSG:3763")
    assert not sc.data_support(_stage(portugal))["ok"]
    assert not sc.as_they_stand(_stage(catalonia))  # the game's own, unless chosen
    assert sc.as_they_stand(_stage(catalonia, houses="stone"))
    assert not sc.as_they_stand(_stage(catalonia, houses="stone", buildings=False))
    assert not sc.as_they_stand(_stage(portugal, houses="stone"))


def test_a_server_that_does_not_answer_is_asked_again_at_the_next_fetch(tmp_path, monkeypatch):
    index = tmp_path / "index.json"
    monkeypatch.setattr(sc, "_scenery_index", lambda st: index)
    step = pipeline.BY_NAME["scenery"]
    st = _stage(_area(-3.82, 41.12), houses="plaster")
    assert pipeline._waiting(st, step) is None  # never run
    index.write_text('{"houses_failed": "Catastro"}', encoding="utf-8")
    assert "Catastro" in pipeline._waiting(st, step)
    assert pipeline._waiting(_stage(_area(-3.82, 41.12)), step) is None  # the game's houses: nothing to ask for
    index.write_text('{"houses_failed": null}', encoding="utf-8")
    assert pipeline._waiting(st, step) is None


def test_the_houses_that_came_at_last_reach_the_stage_ir(tmp_path, monkeypatch):
    """What depends on the scenery step is built again once the server that failed has answered."""
    from acr_map_generator.core import road_edges

    index = tmp_path / "index.json"
    monkeypatch.setattr(sc, "_scenery_index", lambda st: index)
    monkeypatch.setattr(sc, "_cell", lambda st: 1.0)
    monkeypatch.setattr(road_edges, "read_edges", lambda path: [])
    st = _stage(_area(-3.82, 41.12), houses="plaster")
    st.path = None
    before = pipeline._scenery_params(st)
    index.write_text('{"houses_failed": "Catastro"}', encoding="utf-8")
    failed = pipeline._scenery_params(st)
    index.write_text('{"houses_failed": null}', encoding="utf-8")
    assert before == pipeline._scenery_params(st) != failed


def test_no_answer_stops_nothing(tmp_path, monkeypatch):
    def down(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(catastro.Catastro, "outlines", down)
    area = SimpleNamespace(crs="EPSG:25830", kind_dir=lambda k: tmp_path, covers=None, bbox=None)
    monkeypatch.setattr(sc.registry, "select", lambda kind, a: registry.get("buildings", "es_catastro_bu"))
    line = np.array([[0.0, 0.0], [300.0, 0.0]])
    houses, recorded, failed = sc._outlined(SimpleNamespace(area=area), None, line, 60.0, [])
    assert houses == [] and recorded is None and "Catastro" in failed
