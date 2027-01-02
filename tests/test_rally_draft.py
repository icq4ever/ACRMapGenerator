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
    assert rally_scene(st) == {"exists": True, "file": None, "pieces": {}, "models": {}, "notes": []}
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


def test_the_road_is_read_again_when_its_pavements_change(tmp_path, monkeypatch):
    from acr_map_generator.core import route_store
    from acr_map_generator.core.stage import RoadsideConfig
    from acr_map_generator.export import stage_ir

    layers = {k: tmp_path / f"{k}.json" for k in ("centreline", "pavements")}
    for p in (*layers.values(), tmp_path / "route.json"):
        p.write_text("{}")
    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: layers.get(kind))
    monkeypatch.setattr(route_store, "route_file", lambda folder: tmp_path / "route.json")
    reads = []
    monkeypatch.setattr(stage_ir, "_read_road", lambda stage: reads.append(1) or len(reads))
    config = SimpleNamespace(export=SimpleNamespace(package=None), roadside=RoadsideConfig())
    stage = SimpleNamespace(name="pavements_t", path=tmp_path / "s.toml", area=None, config=config)
    assert [rally_draft._stage_road(stage) for _ in range(2)] == [1, 1]
    config.roadside = RoadsideConfig(enabled=True, runs=[])
    assert rally_draft._stage_road(stage) == 2
    layers["pavements"].write_text('{"sides": {}}')
    assert rally_draft._stage_road(stage) == 3
