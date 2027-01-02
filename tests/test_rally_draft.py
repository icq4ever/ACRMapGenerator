"""The rally day in the 3D view before it is built (builds.rally_draft): on the ground of the last build, as the next one
would place it."""

import base64
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.builds import rally_draft, rally_scene, view_cache
from acr_map_generator.core import manifest, raster
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.rally import RallyConfig, RallyObject
from acr_map_generator.export import rally_objects as ro
from acr_map_generator.export.gltf import write_glb
from acr_map_generator.export.mesh_ground import MeshGround

ORIGIN = (1000.0, 500.0)


def _hills(n=41, step=5.0):
    """A square of ground with bumps, its middle at the origin, and a road over it: (positions, primitives)."""
    k = (np.arange(n) - n // 2) * step
    x, z = (a.ravel() for a in np.meshgrid(k, k, indexing="ij"))
    pos = np.column_stack([x, 100 + 3 * np.sin(x / 17) + 2 * np.cos(z / 11), z])
    a = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)).ravel()
    ground = np.vstack([np.column_stack([a, a + 1, a + n]), np.column_stack([a + 1, a + n + 1, a + n])])
    deck = np.array([[-90, 120, -4], [90, 120, -4], [90, 120, 4], [-90, 120, 4]], float)
    return np.vstack([pos, deck]), {"ground": ground, "road": np.array([[0, 1, 2], [0, 2, 3]]) + len(pos)}


def test_the_kept_ground_has_the_meshs_heights():
    pos, prims = _hills()
    rng = np.random.default_rng(4)
    xy = rng.uniform(-130, 130, (400, 2)) + ORIGIN  # some of them off the mesh
    near = rng.choice([100.0, 120.0], len(xy))  # the ground, or the road over it
    want = MeshGround(pos, prims, ORIGIN).height(xy, near)
    kept = rally_draft._Ground(pos, prims, ORIGIN)
    assert np.isnan(want).any() and (want == 120).any()
    np.testing.assert_allclose(kept.height(xy, near), want)
    np.testing.assert_allclose(kept.height(xy[7], near[7]), want[7:8])  # one alone
    assert np.isnan(kept.height([[5000.0, 5000.0]], 100.0)).all() and len(kept.height(np.empty((0, 2)), 100.0)) == 0


@pytest.fixture
def built(example_location, monkeypatch):
    """The example stage with a variant and a Stage IR of its own: flat ground at 50 m where the terrain is at 0."""
    from test_variants import _with_centreline

    folder = example_location()
    toml = folder / "t.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[[variants]]\nname = "reverse"\nreverse = true\n', encoding="utf-8"
    )
    _with_centreline(folder, monkeypatch)
    line = folder / "centreline.geojson"
    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: line if kind == "centreline" else None)
    monkeypatch.setattr(raster, "load_terrain", lambda area: SimpleNamespace(sample=lambda e, n: np.zeros(np.shape(e))))
    st = stage_mod.load_stage("x_t")
    cl = np.array(json.loads(line.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"], float)
    e, n = np.round(cl[0, :2])
    ir = folder / "ir"
    ir.mkdir()

    def build(height=50.0):
        r = 50_000.0
        pos = np.array([[-r, height, -r], [r, height, -r], [r, height, r], [-r, height, r]])
        write_glb(ir / "collision.glb", pos, None, None, {"G": np.array([[0, 2, 1], [0, 3, 2]])})
        ir_json = {"coordinates": {"origin": {"easting": e, "northing": n}}, "collision": {"file": "collision.glb"}}
        (ir / "stage.json").write_text(json.dumps(ir_json), encoding="utf-8")

    monkeypatch.setattr(rally_draft.view_cache, "ir_paths", lambda s: [ir / "stage.json"])
    monkeypatch.setattr(rally_draft, "CELL", 5000.0)  # its two triangles are 100 km wide
    monkeypatch.setattr(rally_draft, "_kept", {})
    mid = ro.lonlat(st, [{"kind": "cone", "xy": cl[len(cl) // 2, :2] + [12.0, 0.0], "heading": 0.0}])[0]["at"]
    return SimpleNamespace(stage=st, build=build, at=mid, json=ir / "stage.json")


def _kinds(got):
    return {k.removeprefix(ro.PREFIX): len(v) for k, v in got["pieces"].items()}


def test_the_items_stand_on_the_last_builds_ground(built):
    st, at = built.stage, built.at
    assert rally_scene(st) == {"exists": False}  # nothing to stand them on
    built.build()
    st.config.rally = RallyConfig(objects=[])
    none = rally_scene(st)
    assert none["exists"] and none["file"] is None and none["pieces"] == none["models"] == none["items"] == {}
    line = [at, [at[0] + 0.0001, at[1]]]
    st.config.rally = RallyConfig(
        objects=[
            RallyObject(kind="no_public", at=at, heading=90.0),
            RallyObject(kind="spectator", at=at, heading=0.0),
            RallyObject(kind="tape", line=line),
        ]
    )
    got = rally_scene(st)
    kinds = _kinds(got)
    assert kinds["no_public"] == 1 and kinds["tape_2"] == 1 and sum(v for k, v in kinds.items() if "person" in k) == 1
    assert {p[1] for v in got["pieces"].values() for p in v} == {50.0}
    # every piece has its mesh in the file
    data = base64.b64decode(got["file"].split(",", 1)[1])
    assert data[:4] == b"glTF"
    n = int.from_bytes(data[12:16], "little")
    assert {m["name"] for m in json.loads(data[20 : 20 + n])["nodes"]} == set(got["pieces"])


def test_a_stage_built_again_has_its_new_ground(built):
    st = built.stage
    st.config.rally = RallyConfig(objects=[RallyObject(kind="cone", at=built.at, heading=0.0)])
    for k, height in enumerate((50.0, 62.5)):
        built.build(height)
        os.utime(built.json, ns=(k * 10**9, k * 10**9))  # written later, however fast the test
        assert {p[1] for v in rally_scene(st)["pieces"].values() for p in v} == {height}


def test_a_variants_own_items_come_with_the_shared_ones(built):
    st, at = built.stage, built.at
    built.build()
    st.config.rally = RallyConfig(
        objects=[
            RallyObject(kind="no_public", at=at, heading=0.0),
            RallyObject(kind="spectator", at=at, heading=0.0),
        ]
    )
    st.config.variants[0].rally = [RallyObject(kind="cone", at=at, heading=0.0)]
    full, back = _kinds(rally_scene(st)), _kinds(rally_scene(st, "reverse"))
    assert "cone" not in full and back["cone"] == 1
    shared = {k for k in full if "person" in k}  # the spectators stand once, for every drive
    assert shared and shared <= set(back)
    with pytest.raises(stage_mod.StageError, match="no variant"):
        rally_scene(st, "long")


def _owners(st, got, objects, drive=None):
    """{which of objects: its kinds' pieces}; each piece stands where its object does."""
    out = {}
    assert set(got["items"]) == set(got["pieces"])
    for tpl, of in got["items"].items():
        assert len(of) == len(got["pieces"][tpl])
        for k, piece in zip(of, got["pieces"][tpl]):
            if k is None:
                continue
            out.setdefault(k, set()).add(tpl.removeprefix(ro.PREFIX))
            o = objects[k]
            if o.at:
                assert _at(got["lonlat"], piece[0], piece[2]) == pytest.approx(o.at, abs=2e-7)
    return out


def _at(fit, x, z):
    """The page's sum (rally_edit3d.js lonlat)."""
    u, v = ((a - m) / fit["half"] for a, m in zip((x, z), fit["middle"]))
    terms = [u**i * v**j for i in range(4) for j in range(4 - i)]
    return tuple(sum(c * t for c, t in zip(fit[k], terms)) for k in ("lon", "lat"))


def test_each_piece_says_which_item_it_is_of(built):
    st, (lon, lat) = built.stage, built.at
    built.build()
    far = (lon + 0.02, lat)  # not beside the road: the build leaves it out, and numbers the others without it
    line = [(lon, lat), (lon + 0.0001, lat)]
    objects = [
        RallyObject(kind="cone", at=far),
        RallyObject(kind="stop_3", at=(lon, lat)),
        RallyObject(kind="stop", at=(lon + 0.00002, lat)),
        RallyObject(kind="tape", line=line),
        RallyObject(kind="junction_arrow", at=(lon, lat + 0.00002)),
        RallyObject(kind="crowd_barrier", line=line),
        RallyObject(kind="stop", at=(lon + 0.00002, lat)),  # over the other: an id of its own
    ]
    st.config.rally = RallyConfig(objects=objects)
    got = _owners(st, rally_scene(st), objects)
    assert set(got) == {1, 2, 3, 4, 5, 6}
    assert "tape_2" in got[3] and "arrow_pole" in got[4] and got[5] == {"crowd_barrier"}
    # a variant's: its own list, what every drive shares of none
    own = [RallyObject(kind="stop", at=(lon, lat)), RallyObject(kind="cone", at=(lon, lat))]
    st.config.variants[0].rally = own
    back = rally_scene(st, "reverse")
    assert set(_owners(st, back, own)) == {0, 1}
    assert {k for of in back["items"].values() for k in of} == {None, 0, 1}
    st.config.rally = RallyConfig(objects=objects, enabled=False)
    assert not any(k is not None for of in rally_scene(st)["items"].values() for k in of)


def test_what_is_about_to_be_put_comes_after_the_stages_own(built):
    st, (lon, lat) = built.stage, built.at
    built.build()
    cone, stop = RallyObject(kind="cone", at=(lon, lat)), RallyObject(kind="stop", at=(lon, lat))
    more = [{"kind": "cone", "at": [lon + 0.00002, lat], "heading": 90}, {"kind": "stop", "at": [lon, lat]}]
    for own in ([cone], None):  # None: nothing placed yet
        st.config.rally = RallyConfig(objects=own)
        every = [*(own or []), *(RallyObject(**o) for o in more)]
        assert set(_owners(st, rally_scene(st, None, more), every)) == set(range(len(every)))
        assert st.config.rally.objects == own  # the stage's stay as they are
    st.config.variants[0].rally = [stop]
    got = rally_scene(st, "reverse", more[1:])
    assert set(_owners(st, got, [stop, stop])) == {0, 1} and st.config.variants[0].rally == [stop]


def test_the_page_can_tell_longitude_and_latitude():
    from pyproj import Transformer

    crs, origin = "EPSG:25831", (330000.0, 4570000.0)
    lo, hi = np.array([-9000.0, -4000.0]), np.array([11000.0, 7000.0])  # a stage 20 km long
    fit = rally_draft._lonlat(crs, origin, lo, hi)
    to = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    for x, z in np.random.default_rng(1).uniform(lo, hi, (50, 2)):
        assert _at(fit, x, z) == pytest.approx(to.transform(origin[0] + x, origin[1] - z), abs=1e-9)


def test_what_is_kept_is_made_again_when_its_files_change(tmp_path, monkeypatch):
    monkeypatch.setattr(rally_draft, "_kept", {})
    f, made = tmp_path / "road", []

    def ask(key="a"):
        return rally_draft._keep("road", (key,), [f, None], lambda: made.append(key) or len(made))

    assert [ask(), ask()] == [1, 1]  # not there yet: kept too
    f.write_text("x", encoding="utf-8")
    assert [ask(), ask()] == [2, 2]
    os.utime(f, ns=(0, 0))
    assert [ask(), ask("b"), ask()] == [3, 4, 5]  # the last one asked for only


@pytest.mark.parametrize("before", ["", "x" * view_cache.HEAD])
def test_the_origin_is_found_wherever_it_is(tmp_path, before):
    path = tmp_path / "stage.json"
    ir = {"name": before, "coordinates": {"axes": "", "origin": {"easting": 5.0, "northing": 7.0}}, "centreline": []}
    path.write_text(json.dumps(ir), encoding="utf-8")
    assert view_cache.ir_origin(path) == (5.0, 7.0)


def test_the_origin_does_not_need_the_rest_of_the_file(tmp_path):
    """A change of a pacenote asks for it: some 100 MB would be read each time."""
    path = tmp_path / "stage.json"
    path.write_text('{"coordinates": {"origin": {"easting": 5, "northing": 7}}, "objects": [not read', encoding="utf-8")
    assert view_cache.ir_origin(path) == (5.0, 7.0)


def test_the_variants_listed_are_read_again_only_when_the_file_is_written(tmp_path, monkeypatch):
    path, read = tmp_path / "stage.json", []
    loads = json.loads
    monkeypatch.setattr(view_cache.json, "loads", lambda text: read.append(1) or loads(text))
    path.write_text('{"variants": [{"name": "a"}]}', encoding="utf-8")
    assert [view_cache.ir_variants(path) for _ in range(2)] == [[{"name": "a"}]] * 2 and len(read) == 1
    path.write_text('{"name": "none listed"}', encoding="utf-8")
    assert view_cache.ir_variants(path) == [] and len(read) == 2


def test_a_stage_file_read_again_is_the_callers_own():
    text = "[location]\nid = 'x'\n"
    stage_mod._toml(text)["location"]["id"] = "changed"
    assert stage_mod._toml(text) == {"location": {"id": "x"}}
