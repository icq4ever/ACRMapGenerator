"""Which steep slopes beside the road are rock (process/rock_slopes.py, [rock_slopes]): on made-up terrain, the stage
file's table and the Terrain step's draft, and the map's view of it. No network, no game."""

import json
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from scipy import ndimage

from acr_map_generator import builds, pipeline
from acr_map_generator.core import rock_slopes as settings
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.rock_slopes import RockSlopesConfig
from acr_map_generator.process import centreline, junctions, rock_slopes
from acr_map_generator.process.rock_slopes import (
    Slopes,
    _face_height,
    _filled,
    _uphill,
    even_noise,
    probability,
)

RES, TILE = 0.5, 64.0  # m: small tiles, so that the made-up stage is quick
ROAD_N = 20.0  # the road runs east along this northing, 3 m to each side


# --- the parts ---


def test_the_noise_is_even_smooth_and_the_same_everywhere():
    x, y = np.meshgrid(np.arange(0, 3000, 5.0), np.arange(4_559_000, 4_562_000, 5.0))
    u = even_noise(x, y, 7)
    share = np.histogram(u, 10, (0, 1))[0] / u.size
    assert np.abs(share - 0.1).max() < 0.01  # as much ground under any p as p
    assert np.array_equal(even_noise(x[:3, 50:60], y[:3, 50:60], 7), u[:3, 50:60])  # whatever it is asked with
    near = np.abs(even_noise(x + 0.5, y, 7) - u)
    assert np.quantile(near, 0.99) < 0.2  # no speckle from one cell to the next
    assert abs(np.corrcoef(even_noise(x, y, 8).ravel(), u.ravel())[0, 1]) < 0.05  # another seed, another field


def _ground(profile, width=80):
    """Terrain rising along the rows from the heights of a profile."""
    return np.repeat(np.asarray(profile, float)[:, None], width, 1)


def test_a_face_counts_whole_with_its_ledges():
    up = lambda m, step: np.full(round(m / step), step)  # noqa: E731
    flat = np.zeros(20)
    for ledge, height in ((2, 12.0), (8, 6.0)):  # cells: 1 m of ledge is the same face, 4 m are two
        rise = np.r_[flat, up(6, 1.0), np.zeros(ledge), up(6, 1.0), flat]
        z = _ground(np.cumsum(rise))
        steep = _ground(rise > 0).astype(bool)
        got = _face_height(z, steep, _uphill(z, RES), RES).reshape(-1, z.shape[1])[:, 20:-20]
        assert np.abs(got - height).max() <= 1.5, ledge


def test_the_higher_the_likelier():
    cfg = RockSlopesConfig(min_height_m=2, half_height_m=5)
    p = probability(np.array([1.0, 2.0, 5.0, 8.0, 30.0]), 1.0, 1.0, cfg)
    assert p == pytest.approx([0, 0, 0.5, 0.75, 1], abs=0.01)
    assert probability(np.array([5.0]), 0.5, 1.0, cfg) < 0.5 < probability(np.array([5.0]), 2.5, 1.0, cfg)
    assert probability(np.array([100.0]), 1.0, 0.2, cfg) == pytest.approx(0.2)  # too smooth to be natural, however high


def test_where_there_is_no_height_the_ground_beside_it():
    z = _ground(np.r_[np.zeros(50), np.full(50, 40.0)], 100)
    z[20:23, 30:34] = np.nan
    ok = np.isfinite(z)
    ok[60:62] = False  # rows without any
    ok[:, :3] = False
    assert set(np.unique(_filled(z, ok))) == {0.0, 40.0}


# --- a made-up stage: a road along the foot of a slope ---


@pytest.fixture
def made_stage(tmp_path, monkeypatch):
    """(slope in degrees, height) -> a stage whose ground rises so from 4 m beyond the road's edge, three tiles."""
    rng = np.random.default_rng(1)

    def make(deg=65.0, height=15.0, rough=0.08):
        d = tmp_path / "build"
        (d / "terrain_fine").mkdir(parents=True, exist_ok=True)
        n, over = round(TILE / RES), 4  # cells, with the fetch's overlap
        size = n + 2 * over
        bumps = rng.normal(0, rough, (size, 3 * n + 2 * over))
        tiles = []
        for ix in range(3):
            north = TILE + over * RES - (np.arange(size) + 0.5) * RES
            z = np.clip((north - (ROAD_N + 7)) * np.tan(np.radians(deg)), 0, height)[:, None]
            z = (z + bumps[:, ix * n : ix * n + size]).astype(np.float32)
            t = from_origin(ix * TILE - over * RES, TILE + over * RES, RES, RES)
            f = d / "terrain_fine" / f"tile_{ix}_0.tif"
            with rasterio.open(f, "w", driver="GTiff", width=size, height=size, count=1, dtype="float32",
                               crs="EPSG:25831", transform=t, nodata=-99999.0) as w:  # fmt: skip
                w.write(z, 1)
            tiles.append({"file": f.name, "ix": ix, "iy": 0})
        index = {"res": RES, "tile_m": TILE, "tiles": tiles}
        (d / "terrain_fine" / "index.json").write_text(json.dumps(index), encoding="utf-8")
        (d / "manifest.json").write_text(
            json.dumps(
                {
                    "layers": {
                        "terrain_fine": {"file": "terrain_fine/index.json"},
                        "centreline": {"file": "terrain_fine/index.json"},  # only that it is there
                    }
                }
            ),
            encoding="utf-8",
        )
        x = np.arange(0, 3 * TILE + 1, 4.0)
        cl = np.column_stack([x, np.full(len(x), ROAD_N), np.zeros(len(x))])
        half = np.full(len(x), 3.0)
        monkeypatch.setattr(centreline, "centreline_inputs", lambda stage: {"cl": cl, "hw": (half, half), "s": x})
        monkeypatch.setattr(junctions, "side_road_lines", lambda stage, kind="junctions": [])
        sea = dict(west=-30.1, south=0.0, east=-30.0, north=0.1)  # where no land cover is served
        area = SimpleNamespace(data_dir=d, crs="EPSG:25831", name="made", root=d, sources={}, **sea)
        return SimpleNamespace(area=area, path=tmp_path / "made.toml", config=SimpleNamespace(rock_slopes=None))

    return make


def _all(slopes, cfg):
    """The stage's rock and candidates as one grid each, west to east."""
    faces = slopes.faces(cfg.min_slope_deg)
    return tuple(np.hstack([m(faces[ix, 0]) for ix in range(3)]) for m in (lambda f: f.rock(cfg), lambda f: f.steep()))


def test_a_high_slope_is_rock_a_low_or_gentle_one_is_not(made_stage):
    cfg = RockSlopesConfig()
    rock, steep = _all(Slopes(made_stage(65, 15)), cfg)
    assert steep.any() and rock.sum() > 0.8 * steep.sum()
    assert not (rock & ~steep).any()
    rock, steep = _all(Slopes(made_stage(70, 1.8)), RockSlopesConfig(min_height_m=2))
    assert steep.any() and not rock.any()
    assert not _all(Slopes(made_stage(40, 15)), cfg)[1].any()
    rock, steep = _all(Slopes(made_stage(65, 15, rough=0.0)), cfg)  # as smooth as a dam
    assert rock.sum() < 0.4 * steep.sum()


def test_the_faces_go_on_across_the_tiles(made_stage):
    heights = [f.height for f in Slopes(made_stage(65, 15)).faces(50.0).values()]
    assert all(np.median(h) == pytest.approx(13.5, abs=1.5) for h in heights)
    slopes = Slopes(made_stage(65, 4))
    rock, steep = _all(slopes, RockSlopesConfig())
    assert 0.1 < rock.sum() / steep.sum() < 0.9  # some of it, in stretches: few changes along a row of cells
    row = rock[steep.sum(1).argmax()]
    assert np.count_nonzero(np.diff(row.astype(int))) < 40
    assert np.array_equal(rock, _all(Slopes(slopes.stage), RockSlopesConfig())[0])  # the same again
    assert not np.array_equal(rock, _all(slopes, RockSlopesConfig(seed=2))[0])


def test_clear_of_the_road_the_side_roads_and_the_buildings(made_stage, monkeypatch):
    st = made_stage(65, 15)
    faces = Slopes(st).faces(50.0)
    assert min(f.edge_m.min() for f in faces.values()) > rock_slopes.ROAD_CLEAR
    before = {k: f.steep() for k, f in faces.items()}
    side = np.array([[30.0, 20.0], [30.0, 60.0]])  # up the slope
    monkeypatch.setattr(junctions, "side_road_lines", lambda stage, kind="junctions": [side])
    (st.area.data_dir / "scenery").mkdir()
    box = {"x": 96.0, "y": 30.0, "length": 10.0, "width": 6.0, "angle": 0.0}
    (st.area.data_dir / "scenery" / "buildings.json").write_text(json.dumps({"buildings": [box]}), encoding="utf-8")
    after = {k: f.steep() for k, f in Slopes(st).faces(50.0).items()}
    col = lambda e: int(e / RES)  # noqa: E731
    assert before[0, 0][:, col(28) : col(32)].any() and not after[0, 0][:, col(28) : col(32)].any()
    inside = slice(col(64 - 37.5), col(64 - 26.5)), slice(col(32 - 6), col(32 + 6))
    assert before[1, 0][inside].any() and not after[1, 0][inside].any()
    assert np.array_equal(before[2, 0], after[2, 0])


def test_less_under_the_trees(made_stage):
    st = made_stage(65, 5)
    open_ground = Slopes(st).faces(50.0)[0, 0]
    (st.area.data_dir / "scenery").mkdir()
    trees = [{"x": x, "y": 28.0, "crown_r": 4.0} for x in range(0, 33, 2)]  # over the west half of the first tile
    (st.area.data_dir / "scenery" / "trees.json").write_text(json.dumps({"trees": trees}), encoding="utf-8")
    f = Slopes(st).faces(50.0)[0, 0]
    assert (open_ground.weight == 1).all()
    assert (f.weight[f.col < 60] == rock_slopes.CROWN_WEIGHT).all() and (f.weight[f.col > 80] == 1).all()


# --- the map's view ---


def test_the_view_follows_the_settings(made_stage, monkeypatch):
    from PIL import Image

    st = made_stage(65, 5)
    view = builds.rock_slopes_view.__globals__
    monkeypatch.setitem(view, "load_stage_terrain", lambda stage_id: st)
    v = builds.rock_slopes_view("made")
    assert v["exists"] and len(v["tiles"]) == 3 and 0 < v["rock_m2"] < v["steep_m2"]
    assert builds.rock_slopes_view("made") == v  # kept
    west, east = v["tiles"][0], v["tiles"][1]
    assert west["north_east"][1] == pytest.approx(east["south_west"][1], abs=2e-5)  # side by side on the map
    # as much rock in the pictures as in the figures (the map stretches the ground: the share of it)
    cells = np.concatenate([np.asarray(Image.open(t["path"])).ravel() for t in v["tiles"]])
    assert (cells == 2).sum() / (cells > 0).sum() == pytest.approx(v["rock_m2"] / v["steep_m2"], abs=0.02)
    st.config.rock_slopes = RockSlopesConfig(half_height_m=2)
    more = builds.rock_slopes_view("made")
    assert more["version"] != v["version"] and more["rock_m2"] > v["rock_m2"]
    assert more["steep_m2"] == v["steep_m2"]


def test_no_view_before_the_build(made_stage, monkeypatch):
    st = made_stage()
    (st.area.data_dir / "manifest.json").write_text(json.dumps({"layers": {}}), encoding="utf-8")
    monkeypatch.setitem(builds.rock_slopes_view.__globals__, "load_stage_terrain", lambda stage_id: st)
    assert builds.rock_slopes_view("made") == {"stage_id": "made", "exists": False}


# --- the stage file ---

STAGE = (
    'schema = "acrmg/stage"\nversion = 1\n\n[location]\nid = "x"\nname = "X"\ncountry = "ES"\n\n'
    '[stage]\nname = "T"\n\n[route]\nsurface = "GravelHard"\n\n[terrain]\nresolution = 1.0\n'
)


@pytest.fixture
def stage_file(tmp_path, monkeypatch):
    f = tmp_path / "ss1.toml"
    f.write_text(STAGE, encoding="utf-8")
    monkeypatch.setattr(stage_mod, "stage_file_for", lambda stage_id, location_id=None: f)
    monkeypatch.setattr(stage_mod, "stage_exists", lambda stage_id: True)
    monkeypatch.setattr(stage_mod, "terrain_draft_path", lambda stage_id: tmp_path / "ss1.terrain.~draft.toml")
    return f


def test_the_settings_wait_for_save(stage_file):
    got = settings.set_settings("ss1", {"min_slope_deg": 55, "seed": 7})
    assert got["config"] == {**settings.DEFAULTS, "min_slope_deg": 55, "seed": 7}
    assert stage_file.read_text(encoding="utf-8") == STAGE  # in the Terrain draft
    stage_mod.save_terrain("ss1")
    text = stage_file.read_text(encoding="utf-8")
    assert tomllib.loads(text)["rock_slopes"] == {"min_slope_deg": 55, "seed": 7}  # only what is not the default
    assert stage_mod.StageConfig.model_validate(tomllib.loads(text)).rock_slopes.seed == 7
    settings.set_settings("ss1", {"min_slope_deg": None, "seed": None})
    stage_mod.save_terrain("ss1")
    assert stage_file.read_text(encoding="utf-8") == STAGE  # every default: the table goes


@pytest.mark.parametrize("change", [{"min_slope_deg": 20}, {"half_height_m": 1.5}, {"colour": "red"}, {"seed": -1}])
def test_refused_as_the_stage_file_would(stage_file, change):
    with pytest.raises(stage_mod.StageError):
        settings.set_settings("ss1", change)


def test_only_the_stage_ir_follows_it_and_only_when_used():
    assert [step.name for step in pipeline.STEPS if "process/rock_slopes.py" in step.code] == ["stage_ir"]
    of = lambda rock: pipeline._rock_params(SimpleNamespace(config=SimpleNamespace(rock_slopes=rock)))  # noqa: E731
    assert of(None) == of(RockSlopesConfig(seed=9)) == {}  # on the map only: no new build
    on = RockSlopesConfig(enabled=True)
    assert of(on)["rock_slopes"]["seed"] == 1 and of(on) != of(on.model_copy(update={"foot_rocks": "many"}))


def test_the_words_and_switches_of_the_table(stage_file):
    settings.set_settings("ss1", {"enabled": True, "look": "lichen"})
    stage_mod.save_terrain("ss1")
    table = tomllib.loads(stage_file.read_text(encoding="utf-8"))["rock_slopes"]
    assert table == {"enabled": True, "look": "lichen"}
    got = settings.settings("ss1")
    assert set(got["choices"]["look"]) == set(settings.LOOKS) and "normal" in got["choices"]["foot_rocks"]
    assert got["choices"]["big_rocks"].keys() == got["choices"]["foot_rocks"].keys()
    assert set(got["ranges"]) == settings.WHERE


# --- what the build makes of it ---


def _ground_of(st, cfg, found=None):
    return rock_slopes.RockGround(st, cfg, found)


def test_one_answer_for_the_steep_ground_the_scenerys_for_the_rest(made_stage, monkeypatch):
    st, cfg = made_stage(65, 4), RockSlopesConfig(enabled=True)
    rock, steep = _all(Slopes(st), cfg)
    x, y = np.meshgrid((np.arange(rock.shape[1]) + 0.5) * RES, TILE - (np.arange(rock.shape[0]) + 0.5) * RES)
    everywhere = lambda e, n: np.ones(np.shape(e), bool)  # noqa: E731
    whole, hole = (ndimage.binary_erosion(a, np.ones((5, 5))) for a in (rock, ~rock))
    got = _ground_of(st, cfg)(x, y)  # (its edge is drawn smooth: the cells along it may differ)
    assert got[whole].all() and not got[hole].any() and (got != rock).mean() < 0.02
    got = _ground_of(st, cfg, everywhere)(x, y)
    assert np.array_equal(got[steep], _ground_of(st, cfg)(x, y)[steep])  # whatever the scenery step found there
    assert got[y < ROAD_N].all()  # the level ground over the road: the scenery's
    # beyond the corridor's tiles: by the slope of the coarser terrain
    from acr_map_generator.core import raster

    plane = SimpleNamespace(res=5.0, sample=lambda e, n: np.asarray(n) * np.where(np.asarray(e) > 1000, 2.0, 0.5))
    monkeypatch.setattr(raster, "load_terrain", lambda area: plane)
    assert _ground_of(st, cfg)([900.0, 1100.0], [500.0, 500.0]).tolist() == [False, True]


def test_rock_at_is_the_stages_one_answer(made_stage, monkeypatch):
    from acr_map_generator.process import scenery

    monkeypatch.setattr(scenery, "rock_at", lambda stage: "the scenery's")
    st = made_stage()
    assert rock_slopes.rock_at(st) == "the scenery's"
    st.config.rock_slopes = RockSlopesConfig()
    assert rock_slopes.rock_at(st) == "the scenery's"
    st.config.rock_slopes = RockSlopesConfig(enabled=True)
    assert rock_slopes.rock_at(st).found == "the scenery's"


def test_the_looks_textures_in_patches_each_with_its_code(made_stage):
    from acr_map_generator.export.stage_ir import CODE_TO_PM, DEFAULT_SURFACES, ROCKS, _rock_split

    ground = _ground_of(made_stage(), RockSlopesConfig(enabled=True))
    x, y = np.meshgrid(np.arange(0, 1500, 3.0), np.arange(0, 1500, 3.0))
    kinds = ground.materials(x, y)
    share = {k: float((kinds == k).mean()) for k in settings.LOOKS["warm"]}
    assert sum(share.values()) == 1 and min(share.values()) > 0.25
    assert (kinds[:, 1:] == kinds[:, :-1]).mean() > 0.85  # in patches
    toml = (Path(__file__).parents[1] / "builder" / "config" / "visuals.toml").read_text(encoding="utf-8")
    for kind in ROCKS:
        code = DEFAULT_SURFACES[kind]
        assert CODE_TO_PM[code] == "PM_SurfaceRock"
        look = re.search(rf'^ground_look_{code} = "(\w+)"', toml, re.M).group(1)
        assert re.search(rf'^ground_{look}_texture = "/Game/', toml, re.M) and f"\nground_{look}_tile_m = " in toml
    # the terrain's triangles on rock shared among them, none lost
    tri = np.arange(900).reshape(-1, 3)
    pos = np.column_stack([np.repeat(np.arange(300) * 5.0, 3), np.zeros(900), np.zeros(900)])
    at = type("At", (), {"__call__": lambda self, e, n: e < 750, "materials": staticmethod(ground.materials)})()
    out, _ = _rock_split({"terrain": tri}, pos, lambda a, b: (a, b), at)
    assert len(out["terrain"]) == 150 and len(out) > 2
    assert sorted(np.vstack(list(out.values()))[:, 0].tolist()) == tri[:, 0].tolist()


@pytest.fixture
def rocky(made_stage):
    """A made-up stage with a high slope, its rock and the ground as a surface."""
    from acr_map_generator.core.raster import load_terrain

    st = made_stage(60, 15, rough=0.03)
    st.area.file = None
    (st.area.data_dir / "terrain").mkdir(exist_ok=True)
    f = st.area.data_dir / "terrain" / "base.tif"
    t = from_origin(0, TILE, 4.0, 4.0)
    with rasterio.open(f, "w", driver="GTiff", width=48, height=16, count=1, dtype="float32", crs="EPSG:25831", transform=t) as w:  # fmt: skip
        w.write(np.zeros((16, 48), np.float32), 1)
    m = json.loads((st.area.data_dir / "manifest.json").read_text(encoding="utf-8"))
    m["layers"]["terrain"] = {"file": "terrain/base.tif"}
    (st.area.data_dir / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return lambda **cfg: (_ground_of(st, RockSlopesConfig(enabled=True, **cfg)), load_terrain(st.area))


def test_loose_rocks_lie_at_the_foot_clear_of_the_road(rocky):
    from acr_map_generator.export import foot_rocks

    ground, dtm = rocky(foot_rocks="many", half_height_m=1.6)
    feet = ground.feet()
    assert (
        np.abs(feet[:, 1] - (ROAD_N + 7)).max() < 2.5 and (feet[:, 3] < -0.8).all()
    )  # the slope's foot, down to the road
    got = foot_rocks.place(ground, dtm, (0, 1000))
    assert len(got["x"]) > 10
    edge = got["y"] - ROAD_N - 3
    assert (edge - got["size"] / 2 >= rock_slopes.ROAD_CLEAR - 1e-6).all()
    assert (got["y"] < ROAD_N + 9).all() and not ground(got["x"], got["y"]).any()
    solid = got["size"] >= foot_rocks.SOLID
    assert (edge[solid] - got["size"][solid] / 2 >= rock_slopes.ROAD_CLEAR + foot_rocks.SOLID_CLEAR - 1e-6).all()
    again = foot_rocks.place(ground, dtm, (0, 1000))
    assert all(np.array_equal(got[k], again[k]) for k in got)
    few = foot_rocks.place(rocky(foot_rocks="few", half_height_m=1.6)[0], dtm, (0, 1000))
    assert len(few["x"]) < len(got["x"]) / 2
    assert not len(foot_rocks.place(rocky(foot_rocks="none")[0], dtm, (0, 1000))["x"])
    assert foot_rocks.place(ground, dtm, (60, 90))["x"].min() >= 58  # the part that is exported
    plan = SimpleNamespace(  # boulders along the road's left side: none added there
        s=np.arange(0, 193, 2.0), wall_height={k: np.zeros(97) for k in ("left", "right")},
        rockface={"left": np.ones(97), "right": np.zeros(97)},
    )  # fmt: skip
    assert not len(foot_rocks.place(ground, dtm, (0, 1000), plan)["x"])


def test_the_loose_rocks_as_objects(rocky, monkeypatch):
    from acr_map_generator.export import foot_rocks

    monkeypatch.setattr(foot_rocks, "SOLID", 0.5)
    ground, dtm = rocky(foot_rocks="many", half_height_m=1.6)
    obj, meshes = foot_rocks.build_objects(ground, dtm, (0, 1000), None, (100, 0), True)
    ids = [i["id"] for i in obj["instances"]]
    assert len(set(ids)) == len(ids) == obj["instances_total"] and {i["template"] for i in obj["instances"]} == set(
        meshes
    )
    small = [t for t in obj["templates"].values() if t.get("decor")]
    big = [t for t in obj["templates"].values() if not t.get("decor")]
    assert small and big
    assert all(not t["bodies"][0]["shapes"] for t in small) and all(t["bodies"][0]["shapes"] for t in big)
    full = foot_rocks.build_objects(ground, dtm, (0, 1000), None, (100, 0), True, scattered=10**6)
    assert full == (None, {})  # the scenery's stones have taken them all


def _in_two(ground, step=2.0):
    """The ground's terrain as a mesh (E, N, height) in two parts side by side, each with its own points where they meet."""
    pos, tri, count = [], [], 0
    for x0, x1 in ((0.0, 96.0), (96.0, 192.0)):
        x, y = np.meshgrid(np.arange(x0, x1 + 0.1, step), np.arange(12.0, 60.1, step))
        i = count + np.arange(x.size).reshape(x.shape)
        a, b, c, d = (g.ravel() for g in (i[:-1, :-1], i[:-1, 1:], i[1:, :-1], i[1:, 1:]))
        pos.append(np.column_stack([x.ravel(), y.ravel(), ground.sample(x.ravel(), y.ravel())]))
        tri += [np.column_stack([a, b, d]), np.column_stack([a, d, c])]
        count += x.size
    return np.vstack(pos), np.vstack(tri)


def _relieved(rocky, rest=None, **cfg):
    """(the ground with the relief, the fine mesh before it, after it, its triangles)"""
    from acr_map_generator.export.rock_relief import ReliefGround, refine, shape

    rock, fine = rocky(**cfg)[0], _made_ground()
    ground = ReliefGround(fine, rock)
    same = lambda x, y: (x, -y)  # noqa: E731  (the stage frame's Y is south)
    pos, tri = _in_two(fine)
    pos[:, 1] *= -1
    rest = np.zeros(0, int) if rest is None else rest(pos)
    pos, tri = refine(pos, tri, rest, ground, same)
    return ground, pos, shape(pos, tri, rest, ground, same), tri


def _made_ground():
    """made_stage(60, 15)'s slope without its bumps."""
    up = lambda n: np.clip((np.asarray(n) - (ROAD_N + 7)) * np.tan(np.radians(60)), 0, 15)  # noqa: E731
    return SimpleNamespace(sample=lambda e, n: up(n) + 0.0 * np.asarray(e), res=RES, bounds=(0, 0, 192, 64))


def _normals(p, tri):
    return np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])


def test_the_relief_is_the_rocks_alone_clear_of_the_road(rocky):
    ground, was, now, tri = _relieved(rocky)
    far = np.linalg.norm(now - was, axis=1)
    assert 0.1 < np.quantile(far[far > 0], 0.75) and far.max() <= 1.3 + 1e-6
    moved = far > 0
    assert moved.sum() > 1000 and (-now[moved, 1] - ROAD_N - 3).min() >= rock_slopes.ROAD_CLEAR
    assert ground.rock(was[far > 0.02, 0], -was[far > 0.02, 1]).mean() > 0.95
    # across the face, not up: the slope's foot and top stay where they were, its points go both in and out
    out = (now - was) @ [0, np.sin(np.radians(60)), np.cos(np.radians(60))]
    assert out.min() < -0.2 and out.max() > 0.2
    # the corners of the road's, verge's and ditches' triangles are left alone, in either part of the mesh
    held = lambda pos: np.flatnonzero(np.abs(pos[:, 0] - 96) < 0.1)[:25]  # noqa: E731
    _, was, now, _ = _relieved(rocky, held)
    line = np.isin(np.round(was[:, :2] * 1000).astype(int), np.round(was[held(was), :2] * 1000).astype(int)).all(axis=1)
    here = line & (np.abs(was[:, 0] - 96) < 0.1)
    assert here.sum() >= 50 and np.array_equal(now[here], was[here])


def test_the_relief_leaves_no_crack_no_overhang_and_no_ledge(rocky):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    for relief in ("low", "normal", "high"):
        _, was, now, tri = _relieved(rocky, relief=relief)
        _, first, same = np.unique(
            np.round(was * 1000).astype(np.int64), axis=0, return_index=True, return_inverse=True
        )
        same = same.reshape(-1)
        assert len(first) < len(was) and np.array_equal(now[first][same], now)  # a point of both parts moves as one
        side = np.sort(same[tri][:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
        one, times = np.unique(side, axis=0, return_counts=True)
        assert times.max() == 2
        rim = was[first][one[times == 1]]
        edge = np.isin(np.round(rim[:, :, 0], 3), (0, 192)).all(1) | np.isin(np.round(rim[:, :, 1], 3), (-12, -60)).all(
            1
        )
        assert edge.all()  # open on the mesh's rim only
        n, n0 = _normals(now, tri), _normals(was, tri)
        assert (np.sign(n[:, 2]) == np.sign(n0[:, 2])).all()
        # no place to stand on: what is under 15 degrees on the moved rock, joined up, stays under 2 m2
        area = np.linalg.norm(n, axis=1)
        steep = np.abs(n0[:, 2]) < 0.6 * np.linalg.norm(n0, axis=1)
        flat = np.flatnonzero(steep & (np.abs(n[:, 2]) > np.cos(np.radians(15)) * area))
        if len(flat):
            at = coo_matrix(
                (np.ones(3 * len(flat)), (np.repeat(np.arange(len(flat)), 3), same[tri[flat]].ravel()))
            ).tocsr()
            spot = connected_components(at @ at.T)[1]
            assert np.bincount(spot, area[flat] / 2).max() < 2.0, relief


def test_the_relief_by_its_seed_and_its_depth(rocky):
    _, was, now, _ = _relieved(rocky)
    assert np.array_equal(_relieved(rocky)[2], now)
    other = _relieved(rocky, seed=2)
    assert len(other[2]) != len(now) or not np.array_equal(other[2], now)
    mean = {}
    for relief in ("low", "normal", "high"):
        _, was, now, _ = _relieved(rocky, relief=relief)
        mean[relief] = np.linalg.norm(now - was, axis=1).mean()
    assert 1.2 * mean["low"] < mean["normal"] and 1.1 * mean["normal"] < mean["high"]


def test_what_stands_on_the_rock_stands_on_its_relief(rocky):
    ground, was, now, tri = _relieved(rocky)
    moved = (np.linalg.norm(now - was, axis=1) > 0)[tri].any(axis=1)
    w = np.random.default_rng(3).dirichlet([1, 1, 1], moved.sum())
    p = (now[tri[moved]] * w[:, :, None]).sum(axis=1)
    assert np.abs(ground.sample(p[:, 0], -p[:, 1]) - p[:, 2]).max() < 1e-3
    e, n = np.array([50.0, 50.0]), np.array([ROAD_N, 58.0])  # off it: the ground as it was
    assert np.array_equal(ground.sample(e, n), ground.raw.sample(e, n))
    assert ground.sample(np.zeros((0, 2)), np.zeros((0, 2))).shape == (0, 2)


def test_the_native_grounds_steep_rock_gives_way():
    from acr_map_generator import native_terrain_texturing as ng

    on = {"enabled": True, "rock_slope_deg": 60}
    assert "slope_rock_deg=60" in ng.builder_value(on).split(";")
    assert "slope_rock_deg=90" in ng.builder_value(on, rock_ruled=True).split(";")
    assert ng.builder_value(None, rock_ruled=True) is None


def _big(rocky, **cfg):
    from acr_map_generator.export import big_rocks

    ground, dtm = rocky(**{"big_rocks": "many", "half_height_m": 1.6, **cfg})
    return big_rocks, ground, dtm, big_rocks.place(ground, dtm, (0, 1000))


def test_the_big_rocks_stand_out_with_their_rims_in_the_ground(rocky):
    big_rocks, ground, dtm, got = _big(rocky)
    rocks = [big_rocks.ROCKS[n] for n in big_rocks.ROCKS]
    assert len(got["x"]) > 5
    turn = np.arange(0, 2 * np.pi, 0.1)
    for x, y, z, out, which, scale in zip(*(got[k] for k in ("x", "y", "z", "out", "which", "scale")), strict=True):
        r = rocks[which]
        u = np.cross(out, [1.0, 0, 0])
        u /= np.linalg.norm(u)
        v = np.cross(out, u)
        for far in (*r.reach, sum(r.reach) / 2):  # the highest of the rim, all the way round
            p = [x, y, z] + scale * (r.rim * out + far * (np.cos(turn)[:, None] * u + np.sin(turn)[:, None] * v))
            assert (p[:, 2] < dtm.sample(p[:, 0], p[:, 1])).all()
        top = np.array([x, y, z]) + scale * r.top * out
        assert (top[2] - dtm.sample(top[0], top[1])) * out[2] > 0.5
        edge = y - ROAD_N - 3
        assert edge - scale * r.radius > rock_slopes.ROAD_CLEAR
    feet = got["out"][:, 2] > 0.9  # blocks come down to the level ground; the others stand out of the slope
    assert (~feet).any() and ground(got["x"][~feet], got["y"][~feet]).mean() > 0.8


def test_the_big_rocks_by_the_seed_the_amount_and_what_is_there(rocky, monkeypatch):
    big_rocks, ground, dtm, got = _big(rocky)
    again = big_rocks.place(ground, dtm, (0, 1000))
    assert all(np.array_equal(got[k], again[k]) for k in got)
    assert len(_big(rocky, big_rocks="few")[3]["x"]) < len(got["x"]) and not len(_big(rocky, big_rocks="none")[3]["x"])
    assert not np.array_equal(_big(rocky, seed=2)[3]["x"], got["x"])
    part = big_rocks.place(ground, dtm, (60, 120))["x"]
    assert not len(part) or (part.min() > 57 and part.max() < 123)
    monkeypatch.setattr(big_rocks, "CAP", 2)
    nearest = big_rocks.place(ground, dtm, (0, 1000))["y"]
    assert len(nearest) == 2 and nearest.max() <= np.sort(got["y"])[4]
    # a wood as thick as the rocks are wide leaves no room
    x, y = (a.ravel() for a in np.meshgrid(np.arange(0, 192, 1.0), np.arange(0, 64, 1.0)))
    ground.slopes._trees = np.column_stack([x, y, np.ones(len(x))])
    assert not len(big_rocks.place(ground, dtm, (0, 1000))["x"])


def test_the_big_rocks_as_objects_hit_by_their_shape(rocky):
    from acr_map_generator.export import foot_rocks

    big_rocks, ground, dtm, got = _big(rocky)
    obj, meshes = big_rocks.build_objects(ground, dtm, (0, 1000), None, (100, 0))
    assert obj["instances_total"] == len(got["x"]) == len({i["id"] for i in obj["instances"]})
    assert {i["template"] for i in obj["instances"]} == set(obj["templates"]) == set(meshes)
    looks = {m.removeprefix("ground_") for m in settings.LOOKS["warm"]}

    def turned(q, v):
        u = np.array(q[:3])
        return v + 2 * np.cross(u, np.cross(u, v) + q[3] * v)

    for tpl in obj["templates"].values():
        game, (shape,) = tpl["acr_render"], tpl["bodies"][0]["shapes"]
        assert game["look"] in looks and game["material"] is None
        assert shape["kind"] == "mesh" and shape["acr_mesh"] == {"mesh": game["mesh"], "lod": game["lod"]}
        assert shape["transform"] == game["transform"] and shape["acr_wall"] == "PM_WallRock"
        (rock,) = (r for r in big_rocks.ROCKS.values() if r.mesh == game["mesh"])
        at, q = np.array(game["transform"]["position"]), game["transform"]["rotation"]
        assert np.allclose(turned(q, np.array(rock.middle)) + at, 0, atol=1e-3)  # its rim's middle at the origin
        assert np.allclose(turned(q, np.array(rock.out) / np.linalg.norm(rock.out)), [0, 1, 0], atol=1e-3)
    for inst, out in zip(obj["instances"], got["out"], strict=True):  # y straight out of the ground
        up = turned(inst["transform"]["rotation"], np.array([0.0, 1.0, 0.0]))
        assert np.allclose(up, [out[0], out[2], -out[1]], atol=1e-4)
    assert big_rocks.build_objects(rocky(big_rocks="none")[0], dtm, (0, 1000), None, (100, 0)) == (None, {})
    # the solid boulders at the foot too, not those that are driven through
    ground, dtm = rocky(foot_rocks="many", half_height_m=1.6)
    loose = foot_rocks.build_objects(ground, dtm, (0, 1000), None, (100, 0), True)[0]
    big_rocks.boulders_as_meshes(loose)
    kinds = [[s["kind"] for s in t["bodies"][0]["shapes"]] for t in loose["templates"].values()]
    assert [] in kinds and ["mesh"] in kinds and ["box"] not in kinds
    big_rocks.boulders_as_meshes(None)


def test_the_rocks_leave_room_for_what_else_stands_there(rocky):
    from acr_map_generator.export import foot_rocks

    big_rocks, ground, dtm, big = _big(rocky, foot_rocks="many")
    for of, got in ((foot_rocks, foot_rocks.place(ground, dtm, (0, 1000))), (big_rocks, big)):
        aside = np.column_stack([got["x"], got["y"]])[:1]
        left = of.place(ground, dtm, (0, 1000), aside=aside)
        assert 0 < len(left["x"]) < len(got["x"])
        assert np.hypot(left["x"] - aside[0, 0], left["y"] - aside[0, 1]).min() > foot_rocks.ASIDE
        assert len(of.place(ground, dtm, (0, 1000), aside=aside[:0])["x"]) == len(got["x"])
