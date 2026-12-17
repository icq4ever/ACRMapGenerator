"""ETAK, the Estonian Topographic Database (sources/landuse/estonia_etak.py): the WFS's pages, its sorts of land, a server
that fails. No network."""

import time

import pytest
import requests

from acr_map_generator.core import land_cover, registry
from acr_map_generator.sources.landuse import estonia_etak as etak


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


HERE = ((656_000, 6_448_000, 660_000, 6_452_000), "EPSG:3301")


class _Reply:
    def __init__(self, page, status=200):
        self.status_code, self.page = status, page

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        if self.page is None:
            raise ValueError("XML")
        return self.page


def _object(n, layer="e_303_haritav_maa_a", kind="Põld"):
    ring = _box(658_700 + n, 6_448_200, 658_800 + n, 6_448_300)
    props = {"etak_id": n, "tyyp_tekst": kind}
    return {"id": f"{layer}.{n}", "properties": props, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def test_etak_pages_and_names_each_object(monkeypatch):
    monkeypatch.setattr(etak, "PAGE", 2)
    fields = [_object(n) for n in range(5)]
    asked = []

    def get(url, params, headers, timeout):
        asked.append(params)
        assert headers["User-Agent"] == registry.USER_AGENT and timeout[1] >= 60  # it is slow at times
        if params["TYPENAMES"] != "etak:e_303_haritav_maa_a":
            return _Reply({"features": [], "numberMatched": 0})
        a = params["STARTINDEX"]
        return _Reply({"features": fields[a : a + params["COUNT"]], "numberMatched": 5})

    monkeypatch.setattr(requests, "get", get)
    got = registry.get("landuse", "ee_etak").features((656_000, 6_448_000, 660_000, 6_452_000), "EPSG:3301")
    assert [f["id"] for f in got] == [f"e_303_haritav_maa_a.{n}" for n in range(5)]
    assert all(p["BBOX"] == "656000.0,6448000.0,660000.0,6452000.0,EPSG:3301" for p in asked)
    assert {p["TYPENAMES"] for p in asked} == {f"etak:{x}" for x in etak.CLASSES}
    assert got[0]["type"] == "Põld" and registry.get("landuse", "ee_etak").classify(got[0]) == land_cover.FIELD


def test_etak_in_another_crs(monkeypatch):
    monkeypatch.setattr(
        requests, "get", lambda url, params, **k: _Reply({"features": [_object(1)], "numberMatched": 1})
    )
    got = registry.get("landuse", "ee_etak").features((482_000, 6_444_000, 486_000, 6_448_000), "EPSG:32635")
    x, y = got[0]["geometry"]["coordinates"][0][0]
    assert 480_000 < x < 490_000 and 6_440_000 < y < 6_450_000


def test_etak_classes_are_the_lists():
    known = {*land_cover.CLASSES, land_cover.FIELD}
    assert {c for kinds in etak.CLASSES.values() for c in kinds.values()} <= known
    p = registry.get("landuse", "ee_etak")
    assert p.classify({"layer": "e_304_lage_a", "type": "Muu lage"}) == ""
    assert p.classify({"layer": "e_304_lage_a", "type": "something new"}) is None
    assert "{date}" in p.info.attribution and "opendata-licence" in p.info.attribution  # the licence asks for both


def test_etak_down_or_answering_in_xml(monkeypatch):
    p = registry.get("landuse", "ee_etak")
    n = []

    def bad(page, status):
        def get(*a, **k):
            n.append(1)
            return _Reply(page, status)

        return get

    monkeypatch.setattr(requests, "get", bad(None, 200))  # an error told with 200
    with pytest.raises(ValueError):
        p.features((0, 0, 1, 1), "EPSG:3301")
    assert not p.answers(*HERE)
    monkeypatch.setattr(requests, "get", bad(None, 503))
    n.clear()
    assert not p.answers(*HERE)
    assert len(n) >= 2 and len(n) % 2 == 0  # each layer asked is asked once more where it says it failed
    with pytest.raises(requests.HTTPError):
        p.features((0, 0, 1, 1), "EPSG:3301")
    monkeypatch.setattr(requests, "get", bad({"features": [_object(1)]}, 200))
    assert p.answers(*HERE)


def test_one_layer_that_fails_is_a_server_that_does_not_answer(monkeypatch):
    """A layer renamed or gone: the others answer, but no Fetch would get through."""
    p = registry.get("landuse", "ee_etak")
    asked = []

    def get(url, params, **k):
        asked.append(params["TYPENAMES"])
        return _Reply(None if params["TYPENAMES"] == "etak:e_307_turbavali_a" else {"features": [], "numberMatched": 0})

    monkeypatch.setattr(requests, "get", get)
    assert not p.answers(*HERE) and len(asked) == len(etak.CLASSES)
    with pytest.raises(ValueError) as e:
        p.features(*HERE)
    assert e.value.__notes__ == ["layer e_307_turbavali_a"]


def test_a_server_that_hangs_is_waited_for_once(monkeypatch):
    asked = []

    def get(url, params, **k):
        asked.append(params["TYPENAMES"])
        time.sleep(0.2)
        raise requests.ReadTimeout

    monkeypatch.setattr(requests, "get", get)
    assert not registry.get("landuse", "ee_etak").answers(*HERE)
    assert len(asked) == etak.WORKERS  # at once; the other layers are left
