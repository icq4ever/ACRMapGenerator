"""The Overpass servers: the fastest here first, a bad answer skipped."""

from __future__ import annotations

import json

import numpy as np
import pytest

from acr_map_generator import pipeline
from acr_map_generator.core import manifest
from acr_map_generator.core.area import Area
from acr_map_generator.core.registry import ServerFailed
from acr_map_generator.core.stage import load_stage
from acr_map_generator.process.road_structures import along
from acr_map_generator.sources.roads import overpass


class _Response:
    def __init__(self, status: int, body: object, html: bool = False):
        self.status_code = status
        self._body = body
        self._html = html

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(str(self.status_code))

    def json(self):
        if self._html:
            raise ValueError("not JSON")
        return self._body


@pytest.fixture
def servers(monkeypatch):
    monkeypatch.delenv("ACRMG_OVERPASS_URL", raising=False)
    monkeypatch.setattr(overpass, "OVERPASS_URLS", ["https://a/i", "https://b/i", "https://c/i"])
    monkeypatch.setattr(overpass, "_seconds", None)  # read again from this test's cache folder


def test_a_bad_answer_is_skipped_and_the_fastest_server_is_tried_first_next_time(servers, monkeypatch):
    asked = []

    def post(url, data, headers, timeout):
        asked.append(url)
        if url == "https://a/i":
            return _Response(200, None, html=True)  # an HTML error page with 200
        return _Response(200, {"elements": [{"id": 1}]})

    monkeypatch.setattr("requests.post", post)
    assert overpass._query("q") == [{"id": 1}] and asked == ["https://a/i", "https://b/i"]
    assert overpass._servers() == ["https://b/i", "https://c/i", "https://a/i"]  # b answered, c untried, a failed
    monkeypatch.setattr(overpass, "_seconds", None)
    assert overpass._servers()[0] == "https://b/i"  # kept for the next run


def test_a_list_given_in_the_environment_keeps_its_order(servers, monkeypatch):
    monkeypatch.setenv("ACRMG_OVERPASS_URL", "https://mine/i, https://other/i")
    assert overpass._servers() == ["https://mine/i", "https://other/i"]


def test_the_bridges_and_tunnels_are_fetched_apart_from_the_roads(monkeypatch, tmp_path):
    asked = []
    way = {
        "id": 7,
        "tags": {"railway": "rail", "bridge": "viaduct", "name": "x"},
        "geometry": [{"lon": 3.0, "lat": 45.0}, {"lon": 3.001, "lat": 45.0}],
    }
    monkeypatch.setattr(overpass, "_query", lambda q: asked.append(q) or [way])
    area = Area("x", "x", 2.9, 44.9, 3.1, 45.1, "EPSG:2154", 1.0, root=tmp_path)
    out = overpass.Overpass().fetch_structures(area, tmp_path)
    assert all(
        f'way[{k}]["{t}"]["{t}"!="no"]' in asked[0] for k in ("highway", "railway") for t in ("bridge", "tunnel")
    )
    (f,) = json.loads(out.read_text(encoding="utf-8"))["features"]
    assert f["properties"] == {"osm_id": 7, "bridge": "viaduct"}
    assert f["geometry"]["coordinates"][0] == pytest.approx([700000, 6433000], abs=2000)


@pytest.mark.parametrize("elements", [[], [{"id": 9}]])
def test_an_answer_cut_short_is_not_taken(servers, monkeypatch, elements):
    """A query that ran out of time comes with status 200, what was found until then, and a remark."""
    late = {"elements": elements, "remark": 'runtime error: Query timed out in "query" at line 1 after 121 seconds.'}
    bodies = {"https://a/i": late, "https://b/i": {"elements": [{"id": 1}], "remark": "hello"}}
    monkeypatch.setattr("requests.post", lambda url, **kw: _Response(200, bodies[url]))
    assert overpass._query("q") == [{"id": 1}]
    bodies |= {"https://b/i": late, "https://c/i": late}
    with pytest.raises(ServerFailed, match="timed out"):
        overpass._query("q")


def test_a_stage_goes_on_without_the_bridges_when_no_server_answers(example_location, monkeypatch, capsys):
    example_location()
    st = load_stage("x_t")
    down, ways = [True], []

    def fetch(self, area, out_dir):
        if down[0]:
            raise ServerFailed("no Overpass server answered")
        out = out_dir / "overpass.geojson"
        out.write_text(json.dumps({"features": ways}), encoding="utf-8")
        return out

    monkeypatch.setattr(overpass.Overpass, "fetch_structures", fetch)
    row = lambda: next(r for r in pipeline.status(st) if r["step"] == "structures")  # noqa: E731
    built = lambda **kw: [r["status"] for r in pipeline.build(st, **kw) if r["step"] == "structures"]  # noqa: E731
    path = lambda: manifest.layer_path(st.area, "structures")  # noqa: E731
    assert built(targets=["structures"]) == ["built"]
    assert row()["waiting"] and "failed" in row()["reason"]
    assert not along(path(), np.zeros((3, 2))).any()
    assert (
        built(targets=["structures"]) == ["built"] and "without the map's" in capsys.readouterr().out.splitlines()[-1]
    )
    assert manifest.attributions(st.area) == []
    monkeypatch.setattr(pipeline, "_closure", lambda targets: ["structures"])
    assert built() == ["skipped"]  # a build does not wait for the server again
    missing = pipeline._fingerprint(st, pipeline.BY_NAME["structures"], {})
    down[0] = False
    ways.append({"properties": {"bridge": "yes"}, "geometry": {"coordinates": [[0, 0], [9, 0]]}})
    assert built(targets=["structures"]) == ["built"] and row()["state"] == "ok"  # the next Fetch asks again
    assert pipeline._fingerprint(st, pipeline.BY_NAME["structures"], {}) != missing  # so the centre line is made again
    down[0] = True
    pipeline.build(st, only=["structures"])
    assert json.loads(path().read_text(encoding="utf-8"))["features"] == ways  # what came before is kept
