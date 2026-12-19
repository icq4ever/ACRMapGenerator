"""Bare rock from the scenery step drives as rock: the surfaces table, process.scenery.rock_lookup and the Stage IR's
reclassification of the terrain's triangles on it (export.stage_ir._rock_split)."""

from types import SimpleNamespace

import numpy as np

from acr_map_generator.core.surfaces import OTHER_MESH_MATERIALS, code_materials, mesh_codes
from acr_map_generator.export.stage_ir import _rock_split
from acr_map_generator.export.terrain_mesh import Frame
from acr_map_generator.process.scenery import TILE, rock_lookup
from acr_map_generator.process.scenery import rock_at as _rock_at


def test_surface_table_has_ground_rock():
    assert OTHER_MESH_MATERIALS["ground_rock"] == ("GroundRock", "PM_SurfaceRock")
    assert mesh_codes()["ground_rock"] == "GroundRock"
    assert code_materials()["GroundRock"] == "PM_SurfaceRock"
    assert code_materials()["ROK+"] == "PM_SurfaceRock"  # the override code stays


def _fake_stage(tmp_path):
    return SimpleNamespace(area=SimpleNamespace(data_dir=tmp_path))


def _write_tile(tmp_path, ix, iy, mask, res):
    d = tmp_path / "scenery"
    d.mkdir(exist_ok=True)
    np.savez_compressed(d / f"rock_{ix}_{iy}.npz", mask=mask, x0=ix * TILE, y1=(iy + 1) * TILE, res=res)


def test_rock_lookup_none_without_files(tmp_path):
    assert rock_lookup(_fake_stage(tmp_path)) is None
    (tmp_path / "scenery").mkdir()
    assert rock_lookup(_fake_stage(tmp_path)) is None


def test_rock_lookup_answers_at_points(tmp_path):
    res = 4.0
    n = int(TILE / res)
    mask = np.zeros((n, n), bool)
    mask[:10, :] = True  # the tile's northern 40 m (row 0 is the north edge, y1)
    mask[:, -5:] = True  # and its eastern 20 m
    ix, iy = 3, -2  # a tile south of the origin: negative indices
    _write_tile(tmp_path, ix, iy, mask, res)
    at = rock_lookup(_fake_stage(tmp_path))
    assert at is not None
    x0, y1 = ix * TILE, (iy + 1) * TILE
    e = np.array([x0 + 100, x0 + 100, x0 + 10, x0 + TILE - 5, x0 + 100, x0 - 50, x0 + 100])
    nn = np.array([y1 - 5, y1 - 100, y1 - 39, y1 - 200, y1 - 41, y1 - 5, y1 + 30])
    #             north     middle      north    east        just south  other tile  other tile
    assert at(e, nn).tolist() == [True, False, True, True, False, False, False]
    # 2-D arrays keep their shape
    assert at(e.reshape(1, -1), nn.reshape(1, -1)).shape == (1, len(e))


def test_rock_split_moves_only_plain_terrain():
    frame = Frame(1000.0, 5000.0)
    # Rock where E < 1050 (lookup in the working CRS): stage X < 50
    at = lambda e, n: np.asarray(e) < 1050.0  # noqa: E731
    # four triangles side by side along X, stage frame (Y south)
    pos = []
    for k in range(4):
        x = 20.0 + 20 * k
        pos += [(x, 0.0, 1.0), (x + 10, 0.0, 1.0), (x, 10.0, 1.0)]
    pos = np.array(pos)
    tris = np.arange(12).reshape(4, 3)
    road = tris[[0]]
    mats = {"road_GravelHard": road, "verge": tris[[1]], "terrain": tris[[0, 1, 2, 3]], "ditch_gravel": tris[[0]]}
    out, same = _rock_split(mats, pos, frame.to_proj, at)
    assert same is pos
    # centroids X: 23.3, 43.3 (rock), 63.3, 83.3 (not)
    assert out["ground_rock"].tolist() == tris[[0, 1]].tolist()
    assert out["terrain"].tolist() == tris[[2, 3]].tolist()
    for m in ("road_GravelHard", "verge", "ditch_gravel"):
        assert out[m] is mats[m]
    assert mats["terrain"].shape == (4, 3)  # the tile's own dict is left as it was


def test_rock_split_unchanged_without_rock():
    frame = Frame(0.0, 0.0)
    pos = np.array([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)])
    mats = {"terrain": np.array([[0, 1, 2]]), "verge": np.zeros((0, 3), int)}
    out, _ = _rock_split(mats, pos, frame.to_proj, lambda e, n: np.zeros(np.shape(e), bool))
    assert out is mats and "ground_rock" not in out
    no_terrain = {"verge": mats["verge"]}
    assert _rock_split(no_terrain, pos, frame.to_proj, lambda e, n: np.ones(np.shape(e), bool))[0] is no_terrain


def _rock_stage(tmp_path, enabled, ground_cover):
    st = _fake_stage(tmp_path)
    st.config = SimpleNamespace(scenery=SimpleNamespace(enabled=enabled, ground_cover=ground_cover))
    return st


def test_rock_ground_only_with_scenery_and_its_ground_cover(tmp_path):
    res = 4.0
    n = int(TILE / res)
    _write_tile(tmp_path, 3, 7, np.ones((n, n), bool), res)  # rock files from an earlier scenery step
    assert _rock_at(_rock_stage(tmp_path, True, True)) is not None
    assert _rock_at(_rock_stage(tmp_path, False, True)) is None  # [scenery] off: the files are not read
    assert _rock_at(_rock_stage(tmp_path, True, False)) is None  # its ground cover off
    assert _rock_at(_rock_stage(tmp_path / "none", True, True)) is None  # on, but no rock found yet
