"""Mesh, glTF and profile helpers on synthetic data (no network)."""

import json
import struct

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from acr_map_generator.core.raster import Raster
from acr_map_generator.export.gltf import write_glb
from acr_map_generator.export.terrain_mesh import TILE, ZONES_LIGHT, Frame, build_tiles, nearest_vertex
from acr_map_generator.process.centreline import _bridge_profile

# Synthetic DTM in Lambert-93 around (1,000,000 E, 6,000,000 N): a tilted plane with gentle waves
OX, OY, W, H = 1_000_000.0, 6_000_000.0, 2600, 1600


def _z(e, n):
    return 500 + 0.05 * (e - OX) + 5 * np.sin((n - OY) / 100.0)


@pytest.fixture(scope="module")
def dtm(tmp_path_factory) -> Raster:
    path = tmp_path_factory.mktemp("dtm") / "dtm.tif"
    x0, y1 = OX - W / 2, OY + H / 2
    cols, rows = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    z = _z(x0 + cols, y1 - rows).astype(np.float32)
    with rasterio.open(path, "w", driver="GTiff", width=W, height=H, count=1, dtype="float32",
                       crs="EPSG:2154", transform=from_origin(x0, y1, 1.0, 1.0)) as dst:  # fmt: skip
        dst.write(z, 1)
    return Raster(path)


@pytest.fixture(scope="module")
def tiles(dtm):
    frame = Frame(OX, OY)
    x = np.arange(-1100.0, 1100.0, 2.0)
    centre = np.column_stack([x, 30 * np.sin(x / 300.0)])  # stage frame (X east, Y south)
    e, n = frame.to_proj(centre[:, 0], centre[:, 1])
    road_z = _z(e, n)
    return build_tiles(
        dtm, frame, centre, 3.0, "asphalt", road_z=road_z, crossfall=np.zeros(len(x)), verbose=False, zones=ZONES_LIGHT
    ), road_z


def test_tiles_share_edge_vertices(tiles):
    """Where two tiles meet, every side of a triangle of one is a side of the other's: same points, same normals."""
    ts, _ = tiles
    sides, normal, tile_of = {}, {}, {}
    for i, t in enumerate(ts):
        p = list(map(tuple, np.round(t.positions, 3).tolist()))
        for tri in np.vstack([v for v in t.materials.values() if len(v)]).tolist():
            assert np.floor(t.positions[tri].mean(axis=0)[:2] / TILE).tolist() == [t.ix, t.iy]
            for a, b in ((0, 1), (1, 2), (2, 0)):
                k = tuple(sorted((p[tri[a]], p[tri[b]])))
                sides[k] = sides.get(k, 0) + 1
                tile_of.setdefault(k, set()).add(i)
        for q, n in zip(p, t.normals):
            assert np.allclose(normal.setdefault(q, n), n)
    assert sum(len(v) == 2 for v in tile_of.values()) > 100
    q = np.array([k for k, n in sides.items() if n == 1])[:, :, :2]
    lo, hi = (f([f(t.positions[:, :2], axis=0) for t in ts], axis=0) for f in (np.min, np.max))
    assert ((q == lo).all(axis=1) | (q == hi).all(axis=1)).any(axis=1).all(), "a crack between tiles"
    assert max(sides.values()) == 2


def test_faces_point_up_and_road_is_tagged(tiles):
    ts, _ = tiles
    road = 0
    for t in ts:
        q = np.column_stack([t.positions[:, 0], -t.positions[:, 1], t.positions[:, 2]])  # right-handed E, N, U
        for name, tri in t.materials.items():
            if len(tri) == 0:
                continue
            n = np.cross(q[tri[:, 1]] - q[tri[:, 0]], q[tri[:, 2]] - q[tri[:, 0]])
            assert (n[:, 2] > 0).all(), f"downward faces in {name}"
            road += len(tri) if name == "road_asphalt" else 0
    assert road > 0


def test_road_vertices_on_deck(tiles):
    ts, _ = tiles
    for t in ts:
        tri = t.materials.get("road_asphalt")
        if tri is None or len(tri) == 0:
            continue
        p = t.positions[np.unique(tri)]
        e, n = p[:, 0] + OX, OY - p[:, 1]
        # flat crossfall: the deck equals the terrain only where the plane is level across, so compare loosely
        assert np.median(np.abs(p[:, 2] - _z(e, n))) < 0.2


def test_glb_roundtrip(tmp_path):
    pos = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 1], [1, 0, 1]], dtype=float)
    tris = {"a": np.array([[0, 1, 2]]), "b": np.array([[1, 3, 2]]), "empty": np.zeros((0, 3), int)}
    out = tmp_path / "t.glb"
    write_glb(out, pos, None, None, tris, mesh_name="collision")
    data = out.read_bytes()
    magic, version, length = struct.unpack("<4sII", data[:12])
    assert (magic, version, length) == (b"glTF", 2, len(data))
    n = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20 : 20 + n])
    prims = gltf["meshes"][0]["primitives"]
    assert gltf["meshes"][0]["name"] == "collision"
    assert [gltf["materials"][p["material"]]["name"] for p in prims] == ["a", "b"]  # empty one dropped
    assert all(list(p["attributes"]) == ["POSITION"] for p in prims)


def test_bridge_profile_fills_dip():
    s = np.arange(0, 200, 2.0)
    z = 100 + 0.03 * s
    z[(s > 90) & (s < 110)] -= 8.0  # bare-earth gap under a bridge
    zf, spans = _bridge_profile(s, z, np.column_stack([s, 0 * s]))
    assert len(spans) == 1
    assert spans[0]["depth_m"] == pytest.approx(8.0, abs=0.5)
    assert np.abs(np.diff(zf) / np.diff(s)).max() < 0.1


def test_road_areas_beyond_the_band_are_road_and_finely_meshed(dtm):
    # a side road 6 m wide going south from the route at X = 0 (the stage frame's Y is south), gravel
    frame = Frame(OX, OY)
    x = np.arange(-300.0, 300.0, 2.0)
    centre = np.column_stack([x, np.zeros(len(x))])

    def side(xs, ys):
        out = np.full(np.shape(xs), None, dtype=object)
        out[(np.abs(xs) <= 3.0) & (ys > 3.0) & (ys < 150.0)] = "GravelHard"
        return out

    ts = build_tiles(dtm, frame, centre, 3.0, "TarmacSmooth", verbose=False, zones=ZONES_LIGHT, extra_road=side)
    gravel = [
        t.positions[tri].mean(axis=1) for t in ts for name, tri in t.materials.items() if name == "road_GravelHard"
    ]
    cen = np.vstack(gravel)
    # the side road, to its end; its corners with the route are round
    assert len(cen) > 500 and (np.abs(cen[cen[:, 1] > 5, 0]) <= 3.5).all() and (np.abs(cen[:, 0]) <= 4.5).all()
    assert cen[:, 1].max() > 120
    far = np.vstack([t.positions for t in ts])
    near_side = far[(np.abs(far[:, 0]) < 12) & (far[:, 1] > 60) & (far[:, 1] < 100)]
    assert np.diff(np.unique(np.round(near_side[:, 1]))).max() <= 1.0  # the 1 m grid around it, 60 m off the route


def _hairpin(step: float = 1.0, bend_step: float = 3.0):
    """A hairpin climbing 7 %: 60 m straight east, a half circle of radius 6 m (the centre line; 3 m half width, so the
    inner edge runs on a 3 m radius) with points bend_step m apart round it, as a centre line has them, 60 m straight
    back west; stage frame (X east, Y south)."""
    a = np.arange(0.0, 60.0, step)
    t = np.linspace(-np.pi / 2, np.pi / 2, int(np.pi * 6 / bend_step) + 1)
    line = np.vstack(
        [
            np.column_stack([a, np.full(len(a), -6.0)]),
            np.column_stack([60 + 6 * np.cos(t), 6 * np.sin(t)]),
            np.column_stack([60 - a[1:], np.full(len(a) - 1, 6.0)]),
        ]
    )
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
    return line, s, 500 + 0.07 * s


def _road_slopes(ts):
    """Slopes (degrees) of the road triangles away from the line's ends (X > 5 m: where the road stops, the ground
    beyond it is the terrain's)."""
    out = []
    for t in ts:
        q = np.column_stack([t.positions[:, 0], -t.positions[:, 1], t.positions[:, 2]])
        for name, tri in t.materials.items():
            tri = tri[t.positions[tri][:, :, 0].mean(axis=1) > 5] if name.startswith("road_") else tri[:0]
            if len(tri):
                n = np.cross(q[tri[:, 1]] - q[tri[:, 0]], q[tri[:, 2]] - q[tri[:, 0]])
                out.append(np.degrees(np.arccos(np.abs(n[:, 2]) / np.linalg.norm(n, axis=1))))
    return np.concatenate(out)


def test_hairpin_inner_side_has_no_steps(dtm, monkeypatch):
    """On the inside of a hairpin the nearest centre-line point jumps round the bend; heights from it alone made steps
    (thin, steep triangles). The deck blends the samples about as near (DECK_BLEND): one smooth surface, while a straight
    keeps the exact planar deck."""
    from acr_map_generator.export import terrain_mesh as tm

    line, s, road_z = _hairpin()
    frame = Frame(OX, OY)

    def build():
        return build_tiles(dtm, frame, line, 3.0, "TarmacSmooth", road_z=road_z, crossfall=np.zeros(len(line)),
                           verbose=False, zones=ZONES_LIGHT)  # fmt: skip

    ts = build()
    sl = _road_slopes(ts)
    assert sl.max() < 12.0  # the inner edge's own climb (7 % at 6 m is 14 % at 3 m: 8 degrees), smoothly
    # on the straights, away from the bend, the road is the planar deck: 500 + 0.07 s
    for t in ts:
        p = t.positions
        on = np.zeros(len(p), bool)
        for tri in (v for k, v in t.materials.items() if k.startswith("road_")):
            on[tri.ravel()] = True
        straight = on & (p[:, 0] > 5) & (p[:, 0] < 45)
        back = np.argmax((line[:, 1] > 5.9) & (line[:, 0] < 59.5))  # the first point of the straight back
        s_at = np.where(p[:, 1] < 0, p[:, 0], s[back] + line[back, 0] - p[:, 0])
        assert np.allclose(p[straight, 2], 500 + 0.07 * s_at[straight], atol=0.002)
    monkeypatch.setattr(tm, "DECK_BLEND", 1e-6)  # the nearest sample alone: the steps come back
    assert _road_slopes(build()).max() > 15.0


def test_a_value_per_vertex_changes_halfway_between_vertices():
    s = np.array([0.0, 10.0, 20.0, 40.0])
    t = np.array([0.0, 4.0, 5.0, 6.0, 10.0, 29.0, 31.0, 40.0, 45.0])
    # before: the first vertex at or past t (a surface 10 m early on 10 m vertices)
    assert nearest_vertex(s, t).tolist() == [0, 0, 0, 1, 1, 2, 3, 3, 3]


def test_a_long_run_of_points_samples_as_its_parts(dtm, monkeypatch):
    from acr_map_generator.core import raster

    over = Raster.__new__(Raster)  # a finer tile over part of the base, 10 m higher
    over.__dict__ = {**dtm.__dict__, "z": dtm.z[600:900, 1000:1500] + 10, "x0": dtm.x0 + 1000, "y0": dtm.y0 - 600}
    ground = raster.LayeredRaster(dtm, [over])
    x, y = np.meshgrid(np.linspace(OX - 1400, OX + 1400, 301), np.linspace(OY - 700, OY + 700, 101))
    whole = ground.sample(x, y)
    monkeypatch.setattr(raster, "CHUNK", 1000)
    assert np.array_equal(ground.sample(x, y), whole, equal_nan=True)
    assert np.isnan(whole).any() and (whole - _z(x, y) > 9).any()
