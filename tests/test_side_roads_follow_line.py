"""The side roads filled in from OSM go with the stage's line when it changes (Session)."""

import json

import numpy as np
import pytest
from pyproj import Transformer

from acr_map_generator import session as session_mod
from acr_map_generator.process.junctions import STUB_M
from acr_map_generator.session import Session, _same_stretch

X0, Y0, NAME = 700_000.0, 6_600_000.0, "SS1 Test"
TO_LONLAT = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)


def _line(*xs) -> list[list[float]]:
    return [list(TO_LONLAT.transform(X0 + x, Y0)) for x in xs]


def _road(name, *points) -> dict:
    return {
        "type": "Feature",
        "properties": {"highway": "unclassified", "name": name},
        "geometry": {"type": "LineString", "coordinates": [[X0 + x, Y0 + y] for x, y in points]},
    }


def _osm(until: float = 5000) -> list[dict]:
    """A road running east with a side road every 500 m, named after its place."""
    side = [_road(f"at {x}", (x, 0), (x, 100)) for x in range(500, int(until), 500)]
    return [_road("Main", *((x, 0) for x in np.arange(0, until + 1, 50.0))), *side]


@pytest.fixture
def project(tmp_path):
    """The session of a stage 1.2 km long, over 5 km of road."""
    coords = " ".join(f"{x},{y}" for x, y in _line(*range(0, 1201, 100)))
    kml = tmp_path / "test.kml"
    kml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Testville'
        f"</name><Folder><name>{NAME}</name><Placemark><name>route</name><LineString><coordinates>{coords}"
        "</coordinates></LineString></Placemark></Folder></Document></kml>",
        encoding="utf-8",
    )
    roads = tmp_path / "roads.geojson"
    crs = {"type": "name", "properties": {"name": "EPSG:2154"}}
    roads.write_text(json.dumps({"type": "FeatureCollection", "crs": crs, "features": _osm()}), encoding="utf-8")
    return kml, roads


LONGER = range(0, 3201, 100)


def _names(p: dict) -> list[str]:
    """Without the road ahead of the line's end, a side road too."""
    return [r["name"] for r in p["side_roads"]["roads"] if r["name"] != "Main"]


def _at(*xs) -> list[str]:
    return [f"at {x}" for x in xs]


def test_side_roads_not_edited_follow_the_line(project):
    s = Session(project[0], roads_file=project[1])
    assert _names(s.preview(NAME)) == _at(500, 1000)
    s.set_line(NAME, _line(*LONGER))
    p = s.preview(NAME)
    assert _names(p) == _at(500, 1000, 1500, 2000, 2500, 3000)
    assert (p["side_roads"]["source"], p["side_missing"]) == ("osm", 0)
    s.set_line(NAME, _line(*range(0, 701, 100)))
    assert _names(s.preview(NAME)) == _at(500)


@pytest.mark.parametrize("saved", [False, True])
def test_a_list_of_ones_own_is_kept_and_what_it_lacks_counted(project, tmp_path, saved):
    s = Session(project[0], roads_file=project[1])
    assert s.outline(NAME)["side_missing"] is None  # not known before the roads are matched
    roads = s.preview(NAME)["side_roads"]["roads"]
    assert [r["name"] for r in roads] == ["at 500", "at 1000", "Main"]
    s.set_side_roads(NAME, roads[1:2])
    assert s.outline(NAME)["side_missing"] == 2
    if saved:
        s.save_kml(tmp_path / "out.kml")
    s.set_line(NAME, _line(*LONGER))
    p = s.preview(NAME)
    assert (_names(p), p["side_missing"]) == (_at(1000), 6)
    assert s.add_missing_side_roads(NAME) == 6
    assert s.outline(NAME)["side_missing"] == 0


def test_asking_for_missing_ones_when_none_is_leaves_the_list_following_the_line(project):
    s = Session(project[0], roads_file=project[1])
    s.preview(NAME)
    assert s.add_missing_side_roads(NAME) == 0
    s.set_line(NAME, _line(*LONGER))
    assert len(_names(s.preview(NAME))) == 6


def test_a_line_changed_and_saved_before_its_preview_loses_none_of_ones_own(project, tmp_path):
    s = Session(project[0], roads_file=project[1])
    s.set_side_roads(NAME, s.preview(NAME)["side_roads"]["roads"][:1])
    s.set_line(NAME, _line(*LONGER))
    s.save_kml(tmp_path / "out.kml")
    assert _names(Session(tmp_path / "out.kml", roads_file=project[1]).preview(NAME)) == _at(500)


def _stage_file(monkeypatch, text):
    monkeypatch.setattr(session_mod, "load_stage", lambda *_: (None, False, text))


@pytest.mark.parametrize("margin", [150, 0, -30])
def test_a_small_margin_has_the_roads_loaded_again_sooner(project, monkeypatch, margin):
    asked = []
    monkeypatch.setattr(session_mod, "stage_roads", lambda *_, coords, **__: asked.append(len(coords)) or _osm())
    _stage_file(monkeypatch, f"[terrain]\nmargin = {margin}\n")
    s = Session(project[0])
    s.preview(NAME)
    s.set_line(NAME, _line(*range(0, 1301, 100)))  # 100 m further, of the 150 m there are
    s.preview(NAME)
    assert len(asked) == 2


def test_a_stage_file_that_cannot_be_read_leaves_no_download_running(project, monkeypatch):
    monkeypatch.setattr(session_mod, "stage_roads", lambda *_, **__: _osm())
    _stage_file(monkeypatch, "[terrain")
    s = Session(project[0])
    with pytest.raises(ValueError):
        s.preview(NAME)
    assert s.downloads() == []


def test_the_roads_are_loaded_again_for_a_line_that_leaves_them(project, monkeypatch):
    asked = []

    def stage_roads(*_, coords, **__):
        asked.append(len(coords))
        return _osm(2000 if len(asked) == 1 else 5000)

    monkeypatch.setattr(session_mod, "stage_roads", stage_roads)
    s = Session(project[0])
    s.preview(NAME)
    s.set_line(NAME, _line(*range(0, 1401, 100)))  # 200 m further: still in the roads around it
    s.preview(NAME)
    assert len(asked) == 1
    s.set_line(NAME, _line(*LONGER))
    assert _names(s.preview(NAME))[-1] == "at 3000"
    assert len(asked) == 2


def test_a_line_changed_while_its_roads_load_is_the_one_matched(project, monkeypatch):
    s = Session(project[0])
    asked = []

    def stage_roads(*_, coords, **__):
        asked.append(len(coords))
        if len(asked) == 1:
            s.set_line(NAME, _line(*LONGER))
            return _osm(2000)
        return _osm()

    monkeypatch.setattr(session_mod, "stage_roads", stage_roads)
    assert _names(s.preview(NAME))[-1] == "at 3000"


def test_an_analysis_of_the_line_before_fills_nothing(project):
    s = Session(project[0], roads_file=project[1])
    a = s.analyse(NAME)
    s.set_line(NAME, _line(*LONGER))
    s._fill_side_roads(s.stage(NAME), a)
    assert len(_names(s.preview(NAME))) == 6


def test_the_last_builds_side_roads_serve_where_the_line_is_the_same(project, monkeypatch):
    """Those of the build go as far as they are seen: 90 m here. The end of its line has the road ahead as one."""
    s = Session(project[0], roads_file=project[1])

    def built_at(x, name, *points):
        return {"at": [X0 + x, Y0], "name": name, "highway": "unclassified", "acr_surface": "TarmacSmooth"}, [
            TO_LONLAT.transform(X0 + px, Y0 + py) for px, py in points
        ]

    built = [
        built_at(500, "at 500", (500, 0), (500, 90)),
        built_at(1000, "at 1000", (1000, 0), (1000, 90)),
        built_at(1200, "Main", (1200, 0), (1290, 0)),
    ]
    guide = np.array([[X0 + x, Y0] for x in range(0, 1201, 100)])
    monkeypatch.setattr(s, "_built_side_roads", lambda st, crs: (built, guide))

    def lengths(p):
        return {
            r["name"]: round(session_mod.distance_m(tuple(r["coords"][0]), tuple(r["coords"][-1])))
            for r in p["side_roads"]["roads"]
        }

    assert lengths(s.preview(NAME)) == {"at 500": 90, "at 1000": 90, "Main": 90}
    s.set_line(NAME, _line(*LONGER))
    new = {f"at {x}": STUB_M for x in (1500, 2000, 2500, 3000)}
    assert lengths(s.preview(NAME)) == {"at 500": 90, "at 1000": 90, "Main": STUB_M} | new
    s.set_line(NAME, _line(*range(0, 701, 100)))
    assert lengths(s.preview(NAME)) == {"at 500": 90, "Main": STUB_M}


def test_same_stretch():
    old = np.array([[0.0, 0], [1000, 0]])
    same = _same_stretch(old, np.array([[0.0, 0], [500, 0], [500, 800]]))
    assert [same([x, 0]) for x in (100, 300, 480, 700)] == [True, True, False, False]
    assert _same_stretch(old, old)([1000, 0]) and not _same_stretch(old, old)([500, 50])
