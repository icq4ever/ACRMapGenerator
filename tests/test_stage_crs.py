"""The working CRS written in a stage file: by `new`, by `import-route` and `--crs`, and a change of it once built."""

import json
import shutil
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from pyproj import Transformer

from acr_map_generator import pipeline
from acr_map_generator.core import manifest
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.area import Area
from acr_map_generator.core.crs import stage_crs
from acr_map_generator.process import route_import

FIXTURES = Path(__file__).parent / "fixtures" / "la_fauge"


def _crs(path: Path) -> str | None:
    return tomllib.loads(path.read_text(encoding="utf-8"))["terrain"].get("crs")


@pytest.fixture
def projects(tmp_path, monkeypatch):
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    return tmp_path


def _import(folder: Path, lon: float, lat: float, works_in: str, named: str = "", **kw):
    """The import of a line running east, on a road given in `works_in`, the CRS the import must work in."""
    line = [(lon + i / 1000, lat) for i in range(11)]
    gpx = folder / "line.gpx"
    points = "".join(f'<trkpt lat="{y}" lon="{x}"/>' for x, y in line)
    gpx.write_text(
        f'<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1"><trk>{named}<trkseg>{points}</trkseg></trk></gpx>',
        encoding="utf-8",
    )
    roads = folder / "roads.geojson"
    t = Transformer.from_crs("EPSG:4326", works_in, always_xy=True)
    road = {
        "type": "Feature",
        "properties": {"highway": "secondary", "ref": "D 1"},
        "geometry": {"type": "LineString", "coordinates": [t.transform(*p) for p in line]},
    }
    crs = {"type": "name", "properties": {"name": works_in}}
    roads.write_text(json.dumps({"type": "FeatureCollection", "crs": crs, "features": [road]}), encoding="utf-8")
    return route_import.import_route(
        "rally_ss1", gpx, surface="TarmacSmooth", roads_file=roads, log=lambda *_: None, **kw
    )


@pytest.mark.parametrize(
    ("country", "lon", "lat"), [("FR", 3.1, 44.9), ("FI", 25.7, 62.2), ("EE", 26.7, 58.0), ("US", -91.36, 41.28)]
)
def test_a_stage_made_by_new_works_in_the_crs_of_its_line(projects, country, lon, lat):
    stage_mod.new_project("Rally", country)
    path = stage_mod.new_stage("rally_ss1")
    assert _crs(path) is None  # it has no line to choose it from
    crs = stage_crs(lon, lat, country)
    _import(projects, lon, lat, crs)
    text = path.read_text(encoding="utf-8").replace('name = "TODO"', 'name = "Somewhere"')
    path.write_text(text, encoding="utf-8")
    assert stage_mod.load_stage("rally_ss1").area.crs == crs


def test_a_stage_made_by_new_is_named_by_the_route_file(projects):
    stage_mod.new_project("Rally", "FR")
    path = stage_mod.new_stage("rally_ss1")
    crs = stage_crs(3.1, 44.9, "FR")
    _import(projects, 3.1, 44.9, crs, named="<name>SS1 Maurines</name>")
    st = stage_mod.load_stage("rally_ss1").config  # no TODO left: it can be built
    assert (st.stage.name, st.stage.title, st.event.code) == ("Maurines", "SS1 Maurines", "SS1")
    path.write_text(path.read_text(encoding="utf-8").replace('"Maurines"', '"Mine"'), encoding="utf-8")
    _import(projects, 3.1, 44.9, crs, named="<name>SS1 Maurines</name>")
    assert stage_mod.load_stage("rally_ss1").config.stage.name == "Mine"  # a name given by hand is kept


def test_crs_asked_for_is_written_in_a_stage_that_exists(projects):
    stage_mod.new_project("Rally", "FR")
    path = _import(projects, 55.47, -21.15, "EPSG:2154", crs="EPSG:2154").stage_path
    assert _crs(path) == "EPSG:2154"
    _import(projects, 55.47, -21.15, "EPSG:2154")
    assert _crs(path) == "EPSG:2154"  # not asked for: kept
    _import(projects, 55.47, -21.15, "EPSG:32740", crs="EPSG:32740")
    assert _crs(path) == "EPSG:32740"


@pytest.mark.parametrize(
    "text",
    [
        '[terrain]\ncrs = "EPSG:2154"  # kept\nmargin = 1000\n\n[scenery]\nenabled = true\n',
        "[route]\nlength_km = 1.0\n\n# about it\n[terrain]  # kept\nmargin = 1000\n",
        "[terrain]",
        "[route]\nlength_km = 1.0\n",
    ],
)
def test_set_crs_changes_that_key_alone(text):
    out = route_import.set_crs(text, "EPSG:32740")
    before, after = tomllib.loads(text), tomllib.loads(out)
    before.setdefault("terrain", {})["crs"] = "EPSG:32740"
    assert after == before
    assert out.count("#") == text.count("#")


def test_the_route_is_made_again_when_the_crs_changes(projects):
    folder = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(FIXTURES, folder)

    def route():
        return next(r for r in pipeline.status("la_fauge_ss1") if r["step"] == "route")

    def terrain():
        return pipeline.BY_NAME["terrain"].params(stage_mod.load_stage("la_fauge_ss1"))["crs"]

    pipeline.build("la_fauge_ss1", only=["route"])
    assert (route()["state"], terrain()) == ("ok", "EPSG:2154")
    f = folder / "ss1" / "ss1.toml"
    f.write_text(route_import.set_crs(f.read_text(encoding="utf-8"), "EPSG:32631"), encoding="utf-8")
    assert (route()["state"], route()["reason"]) == ("stale", "projection changed: EPSG:2154 -> EPSG:32631")
    pipeline.build("la_fauge_ss1", ["route"])
    assert route()["state"] == "ok"
    assert terrain() == "EPSG:32631"  # the steps that read the route run again after the terrain
    assert all("terrain" in pipeline.BY_NAME[s].deps for s in ("centreline", "surface"))


KEPT = {
    "corridor": ("terrain_fine", "tile_3_18.tif"),
    "canopy": ("canopy", "tile_3_18.tif"),
    "pointcloud": ("pointcloud", "old_int_3_18.tif"),
    "imagery": ("imagery", "ign_bdortho/low_3_18.jpg"),
    "road_photos": ("road_photos", "ign_bdortho/road_3_18.jpg"),
    "landuse": ("landuse", "ign_bdtopo_rpg/sq_0_1.json"),
    "scenery": ("scenery", "lc_esa_0.5_256_16_3_18.tif"),
}


@pytest.mark.parametrize("name", KEPT)
def test_files_named_by_their_place_go_when_the_crs_changes(tmp_path, monkeypatch, name):
    layer, file = KEPT[name]
    area = Area("s", "s", 3.0, 44.8, 3.1, 44.9, "EPSG:2154", 1.0, root=tmp_path)
    kept = area.kind_dir(layer) / file
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(b"Lambert-93")
    own = area.kind_dir(layer) / "index.json"  # the layer's own file, another than those kept
    own.write_text("{}")
    manifest.record_derived(area, layer, own, inputs=[], osm_derived=False)
    step = pipeline.BY_NAME[name]

    pipeline._drop_other_crs(SimpleNamespace(area=area), step)
    assert kept.exists()
    moved = SimpleNamespace(area=replace(area, crs="EPSG:32631"))
    pipeline._drop_other_crs(moved, step)
    assert not kept.exists() and not own.exists()

    kept.write_bytes(b"UTM")  # by a fetch stopped before its end
    pipeline._drop_other_crs(moved, step)
    assert kept.exists()
    pipeline._drop_other_crs(SimpleNamespace(area=area), step)  # back to the first
    assert not kept.exists()


def test_a_build_drops_them_before_the_step_runs(projects, monkeypatch):
    folder = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(FIXTURES, folder)
    area = stage_mod.load_stage("la_fauge_ss1").area
    old = area.kind_dir("terrain_fine") / "tile_1_2.tif"
    old.write_bytes(b"old")
    own = area.kind_dir("terrain_fine") / "index.json"
    own.write_text("{}")
    manifest.record_derived(replace(area, crs="EPSG:32631"), "terrain_fine", own, inputs=[], osm_derived=False)
    seen = []
    step = replace(pipeline.BY_NAME["corridor"], run=lambda st: seen.append(old.exists()))
    monkeypatch.setitem(pipeline.BY_NAME, "corridor", step)
    pipeline.build("la_fauge_ss1", only=["corridor"])
    assert seen == [False]


def test_a_layer_whose_crs_is_not_known_is_left_as_it_is(tmp_path):
    area = Area("s", "s", 3.0, 44.8, 3.1, 44.9, "EPSG:2154", 1.0, root=tmp_path)
    f = area.kind_dir("canopy") / "tile_1_2.tif"
    f.write_bytes(b"x")
    manifest.drop_other_crs(area, "canopy", ("*.tif",))
    assert f.exists()


def test_a_step_that_failed_in_another_crs_runs_again_back_in_the_first(projects, monkeypatch):
    folder = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(FIXTURES, folder)
    f = folder / "ss1" / "ss1.toml"
    fail = False

    def fetch(st):
        if fail:
            raise RuntimeError("the server does not answer")
        index = st.area.kind_dir("terrain_fine") / "index.json"
        (index.parent / "tile_1_2.tif").write_bytes(b"tile")
        index.write_text("{}", encoding="utf-8")
        manifest.record_derived(st.area, "terrain_fine", index, inputs=[], osm_derived=False)
        return index

    monkeypatch.setitem(pipeline.BY_NAME, "corridor", replace(pipeline.BY_NAME["corridor"], run=fetch, source=None))

    def build():
        return pipeline.build("la_fauge_ss1", only=["corridor"])[0]["status"]

    def state():
        st = stage_mod.load_stage("la_fauge_ss1")
        recorded = manifest.load(st.area)["steps"]
        step = pipeline.BY_NAME["corridor"]
        return pipeline._state(st, step, recorded, {"corridor": recorded["corridor"]["fingerprint"]})[0]

    assert (build(), state()) == ("built", "ok")
    first = f.read_text(encoding="utf-8")
    f.write_text(route_import.set_crs(first, "EPSG:32631"), encoding="utf-8")
    fail = True
    assert build() == "failed"
    f.write_text(first, encoding="utf-8")
    assert state() == "missing"
