"""What the ground beside the road is: the land use outlines (process/landuse.py, sources/landuse/), the classes made
from them and the aerial photo (process/ground_classes.py), and a server that does not answer. No network."""

import ast
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import rasterio
import requests
from PIL import Image

import acr_map_generator
from acr_map_generator import builds, pipeline
from acr_map_generator.core import credits, land_cover, manifest, registry
from acr_map_generator.core.area import Area
from acr_map_generator.core.stage import load_stage
from acr_map_generator.process import ground_classes as gc
from acr_map_generator.process import landuse
from acr_map_generator.sources.landuse import estonia_etak as etak

PKG = Path(acr_map_generator.__file__).parent
ESTONIA = Area("t", "t", 26.69, 58.14, 26.75, 58.19, "EPSG:3301", 1.0)
LATVIA = Area("t", "t", 25.0, 57.0, 25.1, 57.1, "EPSG:32635", 1.0)


def _box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


class Fake:
    """A provider over every stage: land given as {id: (class, geometry)}, its server up or not."""

    def __init__(self, land):
        self.info = registry.SourceInfo(
            id="fake", kind="landuse", title="Fake map", coverage="", licence="L", attribution="Fake map {date}"
        )
        self.params = {"layers": ["a"]}
        self.levels = {}  # id -> its level, where not 0
        self.land = land
        self.up = True
        self.broken = False  # answers the small question, and fails what a Fetch asks for
        self.asked = []
        self.probed = 0

    def covers(self, area):
        return True

    def features(self, bbox, crs):
        self.asked.append(bbox)
        if not self.up or self.broken:
            raise requests.ConnectTimeout("no answer")
        return [
            {"id": k, "layer": "a", "type": c, "geometry": g}
            for k, (c, g) in self.land.items()
            if gc._meets(gc._bounds(g), bbox)
        ]

    def classify(self, f):
        return None if f["type"] == "new" else f["type"]

    def level(self, f):
        return self.levels.get(f["id"], 0)

    def answers(self, bbox, crs, timeout=30.0):
        self.probed += 1
        return self.up


@pytest.fixture
def stage(example_location):
    """The example with a line through (1000, 500), (1000, 1000) and (1600, 1000): two squares of the map, one picture's
    edge."""
    example_location("ss1")
    st = load_stage("x_t")
    reach = st.area.kind_dir("reach") / "reach.geojson"
    line = {"geometry": {"coordinates": [[1000.0, 500.0], [1000.0, 1000.0], [1600.0, 1000.0]]}}
    reach.write_text(json.dumps({"features": [line]}), encoding="utf-8")
    manifest.record_derived(st.area, "reach", reach, inputs=[], osm_derived=False)
    return st


@pytest.fixture
def use(monkeypatch):
    """use(land): the provider of that land, the only one, serving every stage."""

    def put(land):
        p = Fake(land)
        registry.providers()  # the real ones are loaded before they are put aside
        monkeypatch.setitem(registry._REGISTRY, "landuse", {"fake": p})
        return p

    return put


def _photo(st, paint, res=1.0, px=1024, margin=32):
    """An imagery layer of two pictures side by side, coloured by paint(x, y) -> rgb arrays."""
    d = st.area.kind_dir("imagery")
    step = (px - 2 * margin) * res
    tiles = []
    for i in (0, 1):
        b = (i * step - margin * res, -margin * res + 500, (i + 1) * step + margin * res, step + margin * res + 500)
        x = b[0] + (np.arange(px) + 0.5) * res
        y = b[3] - (np.arange(px) + 0.5) * res
        a = paint(*np.meshgrid(x, y)).astype(np.uint8)
        Image.fromarray(a).save(d / f"{i}.png")
        tiles.append({"tier": "low", "i": i, "j": 0, "file": f"{i}.png", "bounds": b})
    tiers = [{"name": "high", "res": 0.2, "margin_px": 0}, {"name": "low", "res": res, "margin_px": margin}]
    (d / "index.json").write_text(json.dumps({"tiers": tiers, "tiles": tiles}), encoding="utf-8")
    manifest.record_derived(st.area, "imagery", d / "index.json", inputs=[], osm_derived=False)


def _at(st, x, y):
    """The class the raster has at a point."""
    index = manifest.layer_path(st.area, "ground_classes")
    meta = json.loads(index.read_text(encoding="utf-8"))
    for t in meta["tiles"]:
        with rasterio.open(index.parent / t["file"]) as r:
            b = r.bounds
            if b.left <= x < b.right and b.bottom < y <= b.top:
                return meta["classes"][r.read(1)[r.index(x, y)]]
    return None


GREEN, RIPE, OLIVE = (100, 130, 80), (190, 170, 110), (146, 143, 98)


def test_one_class_per_field_by_the_photos_median(stage, use):
    land = {
        "green": ("field", {"type": "Polygon", "coordinates": [_box(900, 900, 1000, 1000)]}),
        # ripe, over the edge of two pictures (x 960), with a wide shadow on it
        "ripe": ("field", {"type": "Polygon", "coordinates": [_box(920, 1010, 1090, 1110), _box(1040, 1050, 1060, 1070)]}),
        "olive": ("field", {"type": "Polygon", "coordinates": [_box(1200, 900, 1300, 1000)]}),
        "narrow": ("field", {"type": "Polygon", "coordinates": [_box(1400, 900, 1409, 1000)]}),
        "wood": ("forest", {"type": "MultiPolygon", "coordinates": [[_box(1040, 1050, 1060, 1070)], [_box(1500, 900, 1550, 950)]]}),
        "hedge": ("scrub", {"type": "LineString", "coordinates": [[1250, 880], [1250, 1020]]}),
        "water": ("", {"type": "Polygon", "coordinates": [_box(1100, 900, 1150, 950)]}),
        "odd": ("new", {"type": "Polygon", "coordinates": [_box(1160, 900, 1190, 950)]}),
    }  # fmt: skip
    use(land)

    def paint(x, y):
        a = np.zeros((*x.shape, 3))
        a[:] = GREEN
        a[(y > 1010)] = RIPE
        a[(y > 1010) & (y < 1040)] = (40, 50, 45)  # the shadow
        a[(x > 1200) & (x < 1300)] = OLIVE
        a[(x > 1395) & (x < 1415)] = RIPE
        return a

    _photo(stage, paint)
    landuse.fetch_landuse(stage)
    index = gc.build_ground_classes(stage)
    assert _at(stage, 950, 950) == "crop"
    assert _at(stage, 930, 1100) == _at(stage, 1085, 1020) == "straw"  # the whole field, the shadow too
    assert _at(stage, 1250 + 20, 950) == "crop" and _at(stage, 1251, 950) == "crop"  # a line is not drawn
    assert _at(stage, 1404, 950) == "crop"  # ripe by its colour, but too little of it inside to tell
    assert _at(stage, 1050, 1060) == "forest" and _at(stage, 1525, 925) == "forest"  # the hole, the second part
    assert _at(stage, 1125, 925) == "" and _at(stage, 1175, 925) == ""  # water; a sort of land not known
    meta = json.loads(index.read_text(encoding="utf-8"))
    why = {f["id"]: (f["class"], f["why"]) for f in meta["fields"]}
    assert why == {
        "green": ("crop", "photo"),
        "ripe": ("straw", "photo"),
        "olive": ("crop", "photo, not sure"),
        "narrow": ("crop", "not seen"),
    }
    assert meta["area_m2"]["straw"] == 170 * 100 - 20 * 20
    assert meta["classes"] == list(land_cover.CLASSES)

    v = builds.land_cover_view("x_t")
    assert v["exists"] and len(v["tiles"]) == len(meta["tiles"]) and not v["failed"]
    assert [c["class"] for c in v["classes"]][0] == "crop" and "" not in [c["class"] for c in v["classes"]]
    assert all(Path(t["path"]).is_file() for t in v["tiles"])


def test_what_lies_on_top_is_the_providers_level(stage, use):
    """A stage of outlines lying over each other, the lower ones named first and last: the level says, not the order.
    Fields and vineyards under another are told by their whole colour, not by what is left of them to see."""

    def land(name, *box):
        return (name, {"type": "Polygon", "coordinates": [_box(*box)]})

    p = use({
        "wood": land("forest", 900, 900, 1000, 1000),  # under a meadow: ground_classes.ORDER alone has it on top
        "meadow": land("meadow", 950, 900, 1000, 1000),
        "vines": land("vineyard", 1100, 900, 1200, 1000),
        "field": land("field", 1100, 900, 1180, 1000),  # on 80 % of the vines
        "grassy": land("vineyard", 1250, 900, 1350, 1000),
        "bog": land("wetland", 1400, 900, 1500, 1000),
        "pond": land(land_cover.CLEAR, 1420, 920, 1440, 940),
        "islet": land("scrub", 1428, 928, 1432, 932),
    })  # fmt: skip
    p.levels = {"meadow": 1, "field": 3, "pond": 1, "islet": 2}

    def paint(x, y):
        a = np.zeros((*x.shape, 3))
        a[:] = GREEN
        a[x < 1200] = RIPE
        return a

    _photo(stage, paint)
    landuse.fetch_landuse(stage)
    index = gc.build_ground_classes(stage)
    assert _at(stage, 925, 950) == "forest" and _at(stage, 975, 950) == "meadow"
    assert _at(stage, 1150, 950) == "straw" and _at(stage, 1190, 950) == "soil" and _at(stage, 1300, 950) == "meadow"
    assert _at(stage, 1410, 950) == "wetland" and _at(stage, 1424, 924) == "" and _at(stage, 1430, 930) == "scrub"
    meta = json.loads(index.read_text(encoding="utf-8"))
    assert {f["id"]: (f["class"], f["why"]) for f in meta["fields"]} == {
        "vines": ("soil", "photo"), "field": ("straw", "photo"), "grassy": ("meadow", "photo"),
    }  # fmt: skip
    assert meta["area_m2"]["wetland"] == 100 * 100 - 20 * 20
    assert meta["classes"] == list(land_cover.CLASSES)  # "clear" is the providers' word, not a class of the map


class Town:
    """The ground cover of a town: tarmac from x 1450 on, gravel over y 1100, half a metre more of tarmac."""

    def at(self, x, y):
        x, y = np.broadcast_arrays(x, y)
        return np.select([x > 1449.5, y > 1100], [registry.SEALED, registry.UNSEALED], 0).astype(np.uint8)


def test_a_towns_ground_only_where_the_map_has_nothing(stage, use, monkeypatch):
    def land(name, *box):
        return (name, {"type": "Polygon", "coordinates": [_box(*box)]})

    use({"wood": land("forest", 1400, 900, 1500, 1000), "pond": land(land_cover.CLEAR, 1500, 900, 1550, 950)})
    landuse.fetch_landuse(stage)
    gc.build_ground_classes(stage)
    assert _at(stage, 1470, 1050) == ""  # no ground cover there

    monkeypatch.setattr(gc.groundcover, "load", lambda area: Town())
    index = gc.build_ground_classes(stage)
    assert _at(stage, 1470, 1050) == "sealed" and _at(stage, 1300, 1150) == "unsealed" and _at(stage, 1300, 1050) == ""
    assert _at(stage, 1470, 950) == "forest" and _at(stage, 1525, 925) == ""  # water
    assert _at(stage, 1449.5, 1050) == "sealed" and _at(stage, 1448.5, 1050) == ""  # half of the cell is enough
    assert {"sealed", "unsealed"} < set(json.loads(index.read_text(encoding="utf-8"))["area_m2"])


def test_a_towns_ground_alone_is_a_map_too(stage, use, monkeypatch):
    use({})
    landuse.fetch_landuse(stage)
    monkeypatch.setattr(gc.groundcover, "load", lambda area: Town())
    gc.build_ground_classes(stage)
    assert _at(stage, 1470, 1050) == "sealed"


def test_water_alone_makes_no_map(stage, use):
    use({"pond": (land_cover.CLEAR, {"type": "Polygon", "coordinates": [_box(900, 900, 1000, 1000)]})})
    landuse.fetch_landuse(stage)
    assert json.loads(gc.build_ground_classes(stage).read_text(encoding="utf-8"))["tiles"] == []


def test_soil_is_never_told_by_colour():
    for rgb in ((140, 100, 80), (210, 180, 160), (90, 80, 70), (60, 60, 60), (200, 200, 200)):
        assert gc.field_class({"rgb": rgb, "pixels": 10_000, "seen": 1.0})[0] in ("crop", "straw")
    ripe = {"rgb": RIPE, "pixels": 10_000, "seen": 1.0}
    assert gc.field_class(ripe) == ("straw", "photo")
    assert gc.field_class({**ripe, "seen": 0.49}) == ("crop", "not seen")  # most of it is off the photo
    assert gc.field_class({**ripe, "pixels": 399}) == ("crop", "not seen")
    assert gc.field_class(None) == ("crop", "not seen")


def test_a_fields_seen_share_is_of_its_own_area(stage):
    # 1000 m long, the photo ends at x 1920: 120 m of it are on the photo
    f = {"geometry": {"type": "Polygon", "coordinates": [_box(1800, 900, 2800, 1000)]}}
    f["bounds"] = gc._bounds(f["geometry"])
    _photo(stage, lambda x, y: np.where((x < 1920)[..., None], RIPE, 0))
    got = gc.field_colours([f], manifest.layer_path(stage.area, "imagery"))
    assert got[0]["seen"] == 0.12 and got[0]["pixels"] > gc.MIN_PIXELS
    big = [[x + 600_000, y + 6_400_000] for x, y in _box(0, 0, 300, 100)]
    hole = [[x + 600_010, y + 6_400_010] for x, y in _box(0, 0, 10, 10)]
    assert gc.polygon_area({"type": "Polygon", "coordinates": [big, hole]}) == 29_900


def test_without_a_photo_every_field_is_green(stage, use):
    use({"f": ("field", {"type": "Polygon", "coordinates": [_box(900, 900, 1000, 1000)]})})
    landuse.fetch_landuse(stage)
    gc.build_ground_classes(stage)
    assert _at(stage, 950, 950) == "crop"


def test_squares_are_kept_and_asked_for_once(stage, use):
    wide = {"type": "Polygon", "coordinates": [_box(900, -500, 1000, 500)]}  # in two squares
    p = use({"f": ("meadow", wide)})
    index = landuse.fetch_landuse(stage)
    n = len(p.asked)
    assert n == 2 and [f["id"] for f in landuse.load_features(index)] == ["f"]
    landuse.fetch_landuse(stage)
    assert len(p.asked) == n
    p.params = {"layers": ["a", "b"]}  # another list of layers: asked again
    landuse.fetch_landuse(stage)
    assert len(p.asked) == 2 * n


def _run(st):
    """The two steps as a Fetch runs them."""
    names = {"landuse", "ground_classes"}
    return [r for r in pipeline.build(st, targets=["landuse", "ground_classes"]) if r["step"] in names]


@pytest.fixture
def alone(stage, monkeypatch):
    """The stage with every other step done: a build runs the two here only."""
    m = manifest.load(stage.area)
    steps = m.setdefault("steps", {})
    before = pipeline._closure(["reach", "imagery", "groundcover", "pointcloud"])
    for step in pipeline.STEPS:
        if step.name in before and step.optional(stage):
            steps[step.name] = {"fingerprint": pipeline._fingerprint(stage, step, steps)}
    manifest.save(stage.area, m)
    real = pipeline._state
    monkeypatch.setattr(
        pipeline,
        "_state",
        lambda st, step, rec, fps: real(st, step, rec, fps) if step.name in ("landuse", "ground_classes") else ("ok", ""),
    )  # fmt: skip
    return stage


def test_a_dead_server_stops_nothing_and_is_not_credited(alone, use, capsys):
    p = use({"f": ("meadow", {"type": "Polygon", "coordinates": [_box(900, 900, 1000, 1000)]})})
    p.up = False
    assert [r["status"] for r in _run(alone)] == ["built", "built"]
    assert "WARNING: fake failed (ConnectTimeout)" in capsys.readouterr().out
    assert len(p.asked) == 1  # not asked for the other squares: each could wait as long
    assert manifest.attributions(alone.area) == []
    assert "Fake map" not in credits.stage_credits(alone)
    v = builds.land_cover_view("x_t")
    assert v["exists"] and v["failed"] and v["tiles"] == [] and v["classes"] == []

    row = next(r for r in pipeline.status(alone) if r["step"] == "landuse")
    assert (row["state"], row["waiting"]) == ("stale", True) and "fake failed" in row["reason"]
    assert next(r for r in pipeline.status(alone) if r["step"] == "ground_classes")["state"] == "ok"

    # still down: one small question, nothing fetched, nothing made again
    assert [r["status"] for r in _run(alone)] == ["built", "skipped"] and len(p.asked) == 1

    # a build does not ask it at all: it would wait each time
    n = p.probed
    assert {r["step"]: r["status"] for r in pipeline.build(alone, targets=["ground_classes"])}["landuse"] == "skipped"
    assert {r["status"] for r in pipeline.build(alone)} == {"skipped"} and p.probed == n

    # it answers: the squares come, and the classes are made from them
    p.up = True
    assert [r["status"] for r in _run(alone)] == ["built", "built"]
    assert _at(alone, 950, 950) == "meadow"
    assert len(manifest.attributions(alone.area)) == 1
    assert "used for fields, meadows and forest on the ground" in credits.stage_credits(alone)
    assert "waiting" not in next(r for r in pipeline.status(alone) if r["step"] == "landuse")
    assert [r["status"] for r in _run(alone)] == ["skipped", "skipped"]


def test_a_server_that_answers_and_fails_is_not_offered_each_time(alone, use, monkeypatch):
    p = use({})
    p.broken = True
    _run(alone)
    assert "again" not in landuse.failed(alone.area)  # offered once it answers
    _run(alone)  # it answered, and failed all the same
    assert len(p.asked) == 2 and landuse.failed(alone.area)["again"]
    monkeypatch.setattr(landuse, "AGAIN", landuse.timedelta(0))  # a day later
    assert "again" not in landuse.failed(alone.area)
    p.up = False
    _run(alone)  # down: its coming back is news again
    monkeypatch.setattr(landuse, "AGAIN", landuse.timedelta(days=1))
    assert "again" not in landuse.failed(alone.area)
    p.up, p.broken = True, False
    _run(alone)
    assert landuse.failed(alone.area) is None


def test_a_servers_answer_is_forgotten_when_a_fetch_ends(stage, use, monkeypatch):
    import time
    from types import SimpleNamespace

    from acr_map_generator.gui import api as api_mod

    p = use({})
    p.broken = True
    landuse.fetch_landuse(stage)
    monkeypatch.setattr(api_mod, "_answers", {})
    api = api_mod.Api(None)
    api._session = SimpleNamespace(stage=lambda k: SimpleNamespace(stage_id="x_t"))
    said = {"a": {"failed": "fake", "answers": True}}
    assert api.landuse_check(["a"]) == api.landuse_check(["a"]) == said and p.probed == 1  # kept
    api._job = SimpleNamespace(finished=time.time() + 0.001, snapshot=lambda: {"fetch": False})
    assert api._kept_answers() == {"fake": True}  # a build says nothing of the server
    api._job.snapshot = lambda: {"fetch": True}
    assert api._kept_answers() == {}
    time.sleep(0.05)
    assert api.landuse_check(["a"]) == said and p.probed == 2
    landuse.fetch_landuse(stage)  # failed though it answered: not asked, and not said to answer
    assert p.probed == 3 and api.landuse_check(["a"]) == {} and p.probed == 3


def test_what_came_before_the_server_failed_is_used(alone, use):
    long = {"type": "Polygon", "coordinates": [_box(900, -100, 1000, 1000)]}  # in both squares
    p = use({"f": ("meadow", long)})
    whole = p.features

    def second_fails(bbox, crs):
        p.up = not p.asked
        return whole(bbox, crs)

    p.features = second_fails
    _run(alone)
    assert landuse.failed(alone.area) == {"failed": "fake", "missing": [[0, 0]]}
    assert len(manifest.attributions(alone.area)) == 1  # some of it is in the stage: credited
    assert _at(alone, 950, 950) == "meadow"


def test_the_app_does_not_ask_for_a_fetch_while_the_server_is_down(example_location, monkeypatch):
    from acr_map_generator.core import route_store

    folder = example_location("ss1")
    line = route_store.read_line(folder)
    st = load_stage("x_t")
    reach = st.area.kind_dir("reach") / "reach.geojson"
    coords = [list(c) for c in st.reach]
    reach.write_text(json.dumps({"features": [{"geometry": {"coordinates": coords}}]}), encoding="utf-8")
    m = manifest.load(st.area)
    m["layers"]["landuse"] = {"provider": "ee_etak", "missing": [[1, 2]], "file": "landuse/x.json"}
    manifest.save(st.area, m)

    def rows(st):
        return [
            {"step": n, "state": "stale", "waiting": True} if n == "landuse" else {"step": n, "state": "ok"}
            for n in pipeline.FETCH_STEPS
        ]

    monkeypatch.setattr(pipeline, "status", rows)
    v = builds.fetch_view("x_t", line)
    assert v["state"] == "current" and v["todo"] == []
    assert v["landuse_failed"] == {"failed": "ee_etak", "title": etak.EstoniaEtak.info.title, "answers": None}
    assert builds.fetch_view("x_t", line, {"ee_etak": False})["state"] == "current"
    v = builds.fetch_view("x_t", line, {"ee_etak": True})
    assert v["state"] == "update" and v["todo"] == ["landuse"]
    m["layers"]["landuse"] |= {"again": True, "fetched_at": datetime.now(UTC).isoformat()}
    manifest.save(st.area, m)
    v = builds.fetch_view("x_t", line, {"ee_etak": True})  # it answers, and failed all the same
    assert v["state"] == "current" and v["todo"] == [] and v["landuse_failed"]["again"]


def test_no_step_where_no_map_serves(example_location, monkeypatch):
    assert registry.select("landuse", ESTONIA).info.id == "ee_etak"
    with pytest.raises(LookupError):
        registry.select("landuse", LATVIA)
    with pytest.raises(LookupError):  # the scenery's kind of tree is another kind: Estonia's scenery stays as it is
        registry.select("landcover", ESTONIA)
    folder = example_location("ss1")
    monkeypatch.delitem(registry._REGISTRY["landuse"], "ign_bdtopo_rpg")  # France without its map
    states = {r["step"]: r["state"] for r in pipeline.status("x_t")}
    assert states["landuse"] == states["ground_classes"] == "n/a"
    from acr_map_generator.core import route_store

    line = route_store.read_line(folder)
    assert not {"landuse", "ground_classes"} & {r["step"] for r in builds.fetch_view("not_there", line)["steps"]}
    tartu = [(26.70, 58.15), (26.71, 58.15)]
    assert {"landuse", "ground_classes"} <= {r["step"] for r in builds.fetch_view("not_there", tartu)["steps"]}


def test_the_pages_list_of_fetch_steps_is_the_pipelines():
    js = (PKG / "gui" / "web" / "build.js").read_text(encoding="utf-8")
    listed = json.loads(re.search(r"const FETCH_STEPS = (\[[^\]]*\]);", js)[1])
    assert listed == list(pipeline.FETCH_STEPS)


def test_every_class_has_its_colour_and_its_words():
    from acr_map_generator.builds.map_views import COVER_COLOURS

    names = [n for n in land_cover.CLASSES if n]
    assert land_cover.CLASSES[0] == "" and sorted(COVER_COLOURS) == sorted(names) == sorted(
        {*gc.ORDER, *gc.TOWN.values()} - {land_cover.CLEAR}
    )
    for code in ("en", "ko"):
        f = PKG / "gui" / "web" / "locales" / code / "map.json"
        words = json.loads(f.read_text(encoding="utf-8"))
        assert all(words.get(f"map.cover.{n}") for n in names), code


def test_no_module_needs_shapely():
    """It is not a dependency (it may be on the PC running the tests, and is missing in the installer)."""
    for f in PKG.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else []
            if isinstance(n, ast.ImportFrom) and not n.level:
                names = [n.module or ""]
            assert not [x for x in names if x.split(".")[0] == "shapely"], f
