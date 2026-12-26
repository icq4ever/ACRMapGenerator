"""National aerial imagery from web map tiles (sources/imagery/aerials.py), the borders that choose them
(core/borders.py) and the fallback to Sentinel-2 when a national server fails (process/imagery.py). No network."""

from __future__ import annotations

import io
import math

import numpy as np
import pytest
from PIL import Image

from acr_map_generator.core import borders, registry
from acr_map_generator.core.area import Area
from acr_map_generator.core.registry import HALF, MapLayer
from acr_map_generator.sources.imagery import aerials


@pytest.mark.parametrize(
    ("lon", "lat", "inside", "outside"),
    [
        (6.143, 46.204, "CH", "FR"),  # Geneva: in France's envelope, not in its border
        (6.234, 46.193, "FR", "CH"),  # Annemasse, next to it
        (8.738, 41.919, "FR", "ES"),  # Ajaccio, on the coast: coasts reach out to sea
        (-71.21, 46.81, "CA-QC", "US"),  # Québec City
        (-157.86, 21.31, "US", "JP"),  # Honolulu
        (139.77, 35.68, "JP", "US"),  # Tokyo
    ],
)
def test_borders(lon, lat, inside, outside):
    assert borders.contains(inside, lon, lat) and not borders.contains(outside, lon, lat)


def test_borders_leave_out_what_a_provider_may_not_serve():
    assert not borders.contains("US", -149.9, 61.2)  # Anchorage: USGS's Alaska imagery is licensed
    assert not borders.contains("CA-QC", -75.70, 45.42)  # Ottawa, Ontario, across the river from Gatineau
    assert borders.contains("ZZ", 0.0, 0.0)  # no border here: the envelope alone decides


def test_every_provider_with_a_country_has_its_border():
    for p in registry.providers():
        if p.info.country:
            for key in (p.info.border, *p.info.without):
                assert borders.has(key), f"{p.info.id}: run scripts/make_borders.py"


def test_a_stage_gets_the_imagery_of_its_country():
    def area(lon, lat, crs):
        return Area("t", "t", lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01, crs, 1.0)

    assert registry.select("imagery", area(6.143, 46.204, "EPSG:2056")).info.id == "ch_swissimage"
    assert registry.select("imagery", area(6.234, 46.193, "EPSG:2154")).info.id == "ign_bdortho"
    assert registry.select("imagery", area(-3.7, 40.4, "EPSG:25830")).info.id == "es_pnoa"
    assert registry.select("imagery", area(-71.2, 46.9, "EPSG:32619")).info.id == "ca_qc_mrnf"
    assert registry.select("imagery", area(-3.68, 52.47, "EPSG:27700")).info.id == "sentinel2"  # Wales: none
    assert registry.country_at(6.143, 46.204) == "CH" and registry.country_at(-71.2, 46.9) == "CA"


def test_rows_are_complete():
    ids = [r.id for r in aerials.AERIALS]
    assert len(ids) == len(set(ids))
    for r in aerials.AERIALS:
        assert r.scheme in registry.TILE_SCHEMES and (r.scheme == "wms") == bool(r.layer)
        if r.scheme != "wms":
            assert all(k in r.url for k in ("{z}", "{x}", "{y}")), r.id
        assert r.url.startswith("https://") and r.info_url.startswith("https://") and r.attribution and r.licence
        assert 0 < r.res <= 5 and 10 <= r.max_zoom <= 22 and len(r.country) == 2


def test_tile_url_schemes():
    xyz = MapLayer("a", "https://t/{z}/{x}/{y}.jpg", "")
    assert xyz.tile_url(3, 1, 2) == "https://t/3/1/2.jpg"
    assert MapLayer("a", "https://t/{z}/{y}/{x}", "").tile_url(3, 1, 2) == "https://t/3/2/1"
    assert MapLayer("a", "https://t/{z}/{x}/{y}", "", scheme="tms").tile_url(3, 1, 2) == "https://t/3/1/5"
    assert MapLayer("a", "https://t/{z}/{x}/{y}", "", scheme="nrw").tile_url(14, 1, 2) == "https://t/09/1/2"
    wms = MapLayer("a", "https://w/ows?map=x", "", scheme="wms", layer="dop").tile_url(1, 0, 0)
    assert wms.startswith("https://w/ows?map=x&SERVICE=WMS") and "LAYERS=dop" in wms
    assert f"BBOX={-HALF},0.0,0.0,{HALF}" in wms and "CRS=EPSG:3857" in wms


def test_zoom_follows_resolution_and_latitude():
    p = registry.get("imagery", "ch_swissimage")
    assert p.zoom(0.25, 0.0) == 20  # at the equator z19 is 0.30 m a pixel, z20 0.15
    assert p.zoom(0.25, 0.0) == math.ceil(math.log2(2 * HALF / 256 / 0.25))
    assert p.zoom(0.25, 60.0) == p.zoom(0.25, 0.0) - 1  # mercator pixels are half the size on the ground at 60°
    assert p.zoom(0.01, 46.0) == 20  # never past the server's last
    assert registry.get("imagery", "us_usgs").zoom(0.25, 39.0) == 16


def _jpeg(colour) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), colour).save(buf, format="JPEG")
    return buf.getvalue()


class _Response:
    def __init__(self, status, body=b"", ctype="image/jpeg"):
        self.status_code, self.content, self.headers = status, body, {"content-type": ctype}
        self.ok = status < 400


def test_fetch_jpeg_gathers_tiles_and_warps_them(monkeypatch):
    p = registry.get("imagery", "ch_swissimage")
    asked = []

    def get(url, timeout):
        asked.append(url)
        return _Response(200, _jpeg((200, 30, 30)))

    monkeypatch.setattr(aerials._session, "get", get)
    from pyproj import Transformer

    x, y = Transformer.from_crs("EPSG:4326", "EPSG:2056", always_xy=True).transform(8.2, 46.8)
    img = Image.open(io.BytesIO(p.fetch_jpeg((x, y, x + 256, y + 256), 512, "EPSG:2056")))
    assert img.size == (512, 512)
    px = np.asarray(img)
    assert abs(int(px[256, 256, 0]) - 200) < 12 and px[256, 256, 1] < 50  # the tiles' colour all over
    assert asked and all("/3857/18/" in u for u in asked)  # 0.5 m asked: z18 is 0.37 m a pixel at 46.8°


def test_fetch_jpeg_missing_tiles_and_failures(monkeypatch):
    p = registry.get("imagery", "ch_swissimage")
    monkeypatch.setattr(aerials._session, "get", lambda url, timeout: _Response(404, b"", "text/html"))
    with pytest.raises(RuntimeError, match="no tile"):
        p.fetch_jpeg((2600000, 1200000, 2600100, 1200100), 64, "EPSG:2056")
    monkeypatch.setattr(aerials.time, "sleep", lambda s: None)
    monkeypatch.setattr(aerials._session, "get", lambda url, timeout: _Response(503, b"busy", "text/plain"))
    with pytest.raises(RuntimeError, match="tile request failed"):
        p.fetch_jpeg((2600000, 1200000, 2600100, 1200100), 64, "EPSG:2056")


def test_imagery_falls_back_to_sentinel2_with_a_warning(monkeypatch, tmp_path, capsys):
    import json

    from acr_map_generator.process import imagery

    area = Area("t", "t", 8.19, 46.79, 8.21, 46.81, "EPSG:2056", 1.0, root=tmp_path)

    class _Stage:
        name = "t"

    st = _Stage()
    st.area = area
    reach = tmp_path / "reach.geojson"
    line = {"features": [{"geometry": {"coordinates": [[2650000.0, 1180000.0], [2650100.0, 1180000.0]]}}]}
    reach.write_text(json.dumps(line), encoding="utf-8")
    monkeypatch.setattr(imagery.manifest, "layer_path", lambda a, k: reach)
    recorded = {}
    monkeypatch.setattr(imagery.manifest, "record", lambda a, prov, path, extra: recorded.update(p=prov, x=extra))

    def down(*a, **k):
        raise RuntimeError("server down")

    monkeypatch.setattr(registry.get("imagery", "ch_swissimage"), "fetch_jpeg", down)
    monkeypatch.setattr(registry.get("imagery", "sentinel2"), "fetch_jpeg", lambda b, px, crs: _jpeg((1, 2, 3)))
    imagery.fetch_imagery(st)
    assert recorded["p"].info.id == "sentinel2" and recorded["x"]["fallback_from"] == "ch_swissimage"
    assert "WARNING: ch_swissimage failed" in capsys.readouterr().out


def _fell_back(st):
    from acr_map_generator.core import manifest

    m = manifest.load(st.area)
    m["layers"]["imagery"] = {"provider": "sentinel2", "fallback_from": "ign_bdortho", "file": "imagery/x.json"}
    manifest.save(st.area, m)


def test_imagery_that_fell_back_is_fetched_again_once_its_server_answers(example_location, monkeypatch):
    import json

    from acr_map_generator import builds, pipeline
    from acr_map_generator.core import route_store
    from acr_map_generator.core.stage import load_stage

    folder = example_location("ss1")
    line = route_store.read_line(folder)
    st = load_stage("x_t")
    reach = st.area.data_dir / "reach" / "reach.geojson"
    reach.parent.mkdir(parents=True, exist_ok=True)
    reach.write_text(json.dumps({"features": [{"geometry": {"coordinates": [list(p) for p in st.reach]}}]}))
    plain = pipeline._imagery_params(st)
    _fell_back(st)
    # the steps after it are told apart from the national imagery's: made again once that comes
    assert pipeline._imagery_params(st) == {**plain, "fallback_from": "ign_bdortho"}
    from dataclasses import replace

    step = replace(pipeline.BY_NAME["imagery"], outputs=lambda s: [reach])
    recorded = {"imagery": {"fingerprint": "f"}}
    state, reason = pipeline._state(st, step, recorded, {"imagery": "f"})
    assert state == "stale" and reason == "made from sentinel2: ign_bdortho did not answer"

    rows = [{"step": n, "state": "stale" if n == "imagery" else "ok"} for n in pipeline.FETCH_STEPS]
    monkeypatch.setattr(pipeline, "status", lambda s: rows)
    v = builds.fetch_view("x_t", line)  # not known whether it answers: nothing to fetch for it
    assert v["state"] == "current" and v["imagery_fallback"]["failed"] == "ign_bdortho"
    assert v["imagery_fallback"]["answers"] is None and v["imagery_fallback"]["res"] == 0.2
    assert builds.fetch_view("x_t", line, {"ign_bdortho": False})["state"] == "current"
    v = builds.fetch_view("x_t", line, {"ign_bdortho": True})  # it answers: Fetch gets its imagery
    assert v["state"] == "update" and v["todo"] == ["imagery"] and v["imagery_fallback"]["answers"]


def test_a_server_is_asked_for_one_tile(monkeypatch):
    from acr_map_generator.process import imagery

    area = Area("t", "t", 2.4, 46.4, 2.6, 46.6, "EPSG:2154", 1.0)
    asked = []

    def get(url, timeout, headers):
        asked.append(url)
        return _Response(200, b"x")

    monkeypatch.setattr("requests.get", get)
    assert imagery.answers("ign_bdortho", area) and len(asked) == 1 and "TILEMATRIX=15" in asked[0]
    monkeypatch.setattr("requests.get", lambda url, timeout, headers: _Response(503, b"", "text/html"))
    assert not imagery.answers("ign_bdortho", area)


def test_a_credit_asking_for_the_date_gets_the_day_of_fetch():
    from datetime import UTC, datetime

    from acr_map_generator.core import manifest

    estonia = registry.get("imagery", "ee_maaamet")
    assert "{date}" in estonia.info.attribution and "{date}" not in estonia.layer.attribution
    when = datetime(2026, 12, 6, tzinfo=UTC)
    assert manifest.dated(estonia.info.attribution, when).startswith("Orthophoto 06.12.2026, Republic of Estonia")
    assert manifest.dated("© swisstopo", when) == "© swisstopo"
