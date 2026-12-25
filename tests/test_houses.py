"""Houses as they stand: the plans made from their outlines (process/houses.py), their meshes and textures
(export/houses.py, house_textures.py) and the objects of the Stage IR (offline)."""

import json
import struct

import numpy as np
import pytest

from acr_map_generator.builds import ir_scenery
from acr_map_generator.export import gltf, houses
from acr_map_generator.export import house_textures as tex
from acr_map_generator.process.houses import area, pieces, plans


def _flat(x, y, fallback=None):
    return np.full(np.shape(x), 100.0)


def _edge(pts, with_along=False):
    """A road along x, its edge at y = 0: the metres from it, and along it."""
    p = np.asarray(pts, float).reshape(-1, 2)
    return (p[:, 1], p[:, 0]) if with_along else p[:, 1]


def _outline(ref, x0, y0, x1, y1, floors=2, use="residential", part=1, ring=None):
    ring = ring or [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return {"id": f"{ref}_part{part}", "building": ref, "floors": floors, "use": use, "year": 1930,
            "rings": [[*ring, ring[0]]]}  # fmt: skip


ROW = [_outline("A", 0, 5, 8, 15, 2), _outline("B", 8, 5, 16, 15, 3), _outline("C", 16, 5, 24, 15, 2)]


def _built(outlines, style="plaster", relief=True):
    (b,) = plans(outlines, _flat)
    return houses.build(b, (0.0, 0.0, 100.0), 0, style, relief=relief)


def _sound(mesh):
    """Every corner a number, every triangle facing the way its normals say (glTF: counter-clockwise from outside)."""
    for pos, nrm, tri, uv in mesh.arrays().values():
        assert np.isfinite(pos).all() and np.isfinite(uv).all() and len(uv) == len(pos) == len(nrm)
        a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
        n = np.cross(b - a, c - a)
        big = np.linalg.norm(n, axis=1) > 1e-4
        assert ((n * nrm[tri[:, 0]]).sum(axis=1)[big] > 0).all()


def test_a_row_of_houses_shares_its_walls_and_has_one_front_each():
    got = {b["id"]: b for b in plans(ROW, _flat)}
    assert set(got) == {"A", "B", "C"}
    for b in got.values():
        (p,) = b["parts"]
        assert area(p["ring"]) == pytest.approx(80) and sum(p["front"]) == 1
        assert p["party"][p["front"].index(True)] == 0  # never on a neighbour's wall
        assert p["ground"] == 100.0
    sides = {k: sum(n > 0 for n in b["parts"][0]["party"]) for k, b in got.items()}
    assert sides == {"A": 1, "B": 2, "C": 1}
    assert got["B"]["parts"][0]["eaves"] > got["A"]["parts"][0]["eaves"] > 2 * 2.9


def test_what_is_no_house():
    assert plans([_outline("A", 0, 5, 8, 15, floors=0)], _flat) == []  # a yard
    assert plans([_outline("A", 0, 5, 2, 7)], _flat) == []
    assert plans([_outline("A", 0, 5, 8, 15)], lambda x, y: np.full(np.shape(x), np.nan)) == []  # no terrain
    (one,) = plans([_outline("A", 0, 5, 8, 15, floors=None)], _flat)
    assert one["parts"][0]["floors"] == 1  # not stated


def test_only_the_buildings_asked_for_with_their_neighbours_counted():
    (a,) = plans(ROW, _flat, near=lambda r: np.asarray(r)[:, 0] < 1)
    assert a["id"] == "A" and sum(n > 0 for n in a["parts"][0]["party"]) == 1


def test_a_shed_is_as_high_as_the_points_say():
    out = [_outline("S", 0, 5, 40, 25, 1, "industrial")]
    found = [{"x": 20.0, "y": 15.0, "length": 40.0, "width": 20.0, "angle": 0.0, "height": 9.0, "ground": 100.0}]
    (without,), (measured,) = plans(out, _flat), plans(out, _flat, found)
    assert without["shed"] and measured["shed"]
    assert without["parts"][0]["eaves"] == 6.5 and measured["parts"][0]["eaves"] == pytest.approx(9.0)
    assert not plans([_outline("S", 0, 5, 10, 15, 1, "agriculture")], _flat)[0]["shed"]


def test_pieces_cover_the_plan():
    ell = [[0, 5], [30, 5], [30, 13], [8, 13], [8, 35], [0, 35]]
    got = pieces(plans([_outline("L", 0, 0, 0, 0, ring=ell)], _flat))
    assert len(got) > 1 and {(p["of"], p["part"]) for p in got} == {("L", 0)}
    assert sum(p["length"] * p["width"] for p in got) < 1.35 * (30 * 8 + 22 * 8)


def test_a_building_in_the_clearance_is_cut_back():
    (b,) = plans([_outline("A", 0, 0.1, 10, 10)], _flat)
    part = b["parts"][0]
    got = houses.clear(part, _edge, 0.5)
    assert np.asarray(got["ring"])[:, 1].min() >= 0.5 and area(got["ring"]) == pytest.approx(95, abs=1.5)
    assert len(got["party"]) == len(got["street"]) == len(got["front"]) == len(got["ring"])
    assert houses.clear({**part, "ring": [[0, 5], [10, 5], [10, 15], [0, 15]]}, _edge, 0.5)["ring"][0] == [0, 5]
    assert houses.clear({**part, "ring": [[0, -9], [10, -9], [10, 1], [0, 1]]}, _edge, 0.5) is None  # on the road


def test_triangles_fill_an_outline_with_its_courtyard():
    outer = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], float)
    hole = np.array([[3, 3], [3, 6], [6, 6], [6, 3]], float)
    p, t = houses.triangulate([outer, hole])
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    s = 0.5 * ((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0])
    assert (s > 0).all() and s.sum() == pytest.approx(91)


ELL = [[0, 5], [12, 5], [12, 11], [6, 11], [6, 20], [0, 20]]


@pytest.mark.parametrize("style", ["plaster", "stone"])
@pytest.mark.parametrize(
    "outline",
    [
        _outline("A", 0, 5, 8, 15),
        _outline("L", 0, 0, 0, 0, ring=ELL),
        _outline("S", 0, 5, 40, 25, 1, "industrial"),
        _outline("T", 0, 5, 14, 18, 6),
    ],
    ids=["house", "L-shaped", "shed", "flats"],
)
def test_a_building_as_a_mesh(outline, style):
    near, far = _built([outline], style), _built([outline], style, relief=False)
    for m in (near, far):
        _sound(m)
        assert 0 < m.triangles <= houses.MOST_TRIANGLES
    assert far.triangles <= near.triangles
    pos = np.vstack([a[0] for a in far.arrays().values()])
    p = plans([outline], _flat)[0]["parts"][0]
    assert pos[:, 1].min() == pytest.approx(-houses.FOOT, abs=0.05)  # y up, down into the ground
    assert p["eaves"] <= pos[:, 1].max() + 0.01 < p["eaves"] + 6
    assert set(near.arrays()) == set(_built([outline], style).arrays())  # the same every build


def test_textures(tmp_path):
    a, b = tex.walls("plaster"), tex.walls("stone")
    assert a.shape == b.shape and a.dtype == np.uint8 and not np.array_equal(a, b)
    assert np.array_equal(b, tex.walls("stone"))
    for col, row in ((0, 0), (tex.COLS - 1, 3)):
        u0, v0, u1, v1 = tex.cell_uv(col, row)
        assert 0 < u0 < u1 < 1 and 0 < v0 < v1 < 1
    used = set(_built([_outline("A", 0, 5, 8, 15)]).arrays())
    assert tex.HALVES[1] in used and tex.WALLS not in used
    for half, wall in ((0, 3), (1, 4)):
        t, uv = tex.in_half([tex.cell_uv(0, 2 * wall)[:2], tex.cell_uv(0, 2 * wall + 1)[2:]])
        assert t == tex.HALVES[half] and all(0 <= v <= 1 for c in uv for v in c)
    n = tex.write(tmp_path, "plaster", used)
    assert n == sum((tmp_path / t).stat().st_size for t in used)
    assert all((tmp_path / t).read_bytes()[:4] == b"DDS " for t in used)


def test_placed_as_objects_of_the_stage_ir(tmp_path):
    far = _outline("F", 0, 90, 8, 99)
    out = _outline("O", 500, 5, 508, 15)
    on = _outline("R", 60, -9, 68, 0.2)  # stands on the road
    placed, left = houses.place(plans([*ROW, far, out, on], _flat), _edge, (0.0, 200.0), 0.5, 60.0, _flat)
    assert [b["id"] for b in placed] == ["A", "B", "C"]
    assert left == {"too far": 1, "too close": 1, "outside the stage": 1}
    templates, instances, meshes, used, triangles = houses.objects(placed, _edge, 0.5, "stone", (100.0, 50.0))
    assert len(templates) == len(instances) == len(meshes) == 3 and set(templates) == set(meshes)
    assert triangles == sum(len(p[2]) for m in meshes.values() for p in m)
    for i in instances:
        t = templates[i["template"]]
        assert set(t["acr_textures"].values()) <= used
        assert {p[3] for p in meshes[i["template"]]} == set(t["acr_textures"])  # a material a texture
    assert instances[0]["transform"]["position"] == [-96.0, 100.0, 40.0]  # east, up, south of the origin
    # the 3D view: a box a collider, where the house stands
    ir = {"coordinates": {"origin": {"crs": "EPSG:25830", "easting": 100.0, "northing": 50.0}},
          "objects": {"templates": templates, "instances": instances}}  # fmt: skip
    x, y, z, length, width, _, height = ir_scenery(ir, tmp_path)["buildings"][0]
    assert (x, z) == pytest.approx((-96, 40), abs=0.3) and sorted((length, width)) == pytest.approx((8, 10), abs=0.4)
    assert y == pytest.approx(100 - houses.FOOT, abs=0.01) and height == pytest.approx(2 * 2.9 + 0.3 + houses.FOOT)
    # the glb: a primitive a texture, each with its uv
    gltf.write_glb_meshes(tmp_path / "o.glb", meshes)
    raw = (tmp_path / "o.glb").read_bytes()
    doc = json.loads(raw[20 : 20 + struct.unpack_from("<I", raw, 12)[0]])
    assert len(doc["meshes"]) == 3
    for m in doc["meshes"]:
        assert len(m["primitives"]) == len(meshes[m["name"]])
        assert all("TEXCOORD_0" in p["attributes"] for p in m["primitives"])


def test_what_they_cost_counts_their_triangles():
    from acr_map_generator.export.scenery import BYTES_PER_TRIANGLE, mod_bytes

    none = {"trees": {}, "houses": {}, "ground_cover": {}}
    for by_ref in (False, True):
        assert mod_bytes(none, by_ref)["total"] == 0
        got = mod_bytes(none, by_ref, 1000)
        assert got["houses"] == got["total"] == 1000 * BYTES_PER_TRIANGLE


def test_balconies_go_first_with_distance_and_in_a_big_building(monkeypatch):
    """A house's railings are drawn near the road only; over MOST_TRIANGLES they go before the eaves do."""
    homes = [_outline(f"H{i}", 0, 12 * i, 10, 12 * i + 10, 3) for i in range(12)]

    def drawn(edge_m):
        placed, _ = houses.place(plans(homes, _flat), _edge, (-1e3, 1e3), 0.35, 100, _flat)
        return houses.objects([{**b, "edge_m": edge_m} for b in placed], _edge, 0.35, "plaster", (0, 0))

    near, mid, far = (drawn(m) for m in (5.0, houses.BALCONY_M + 1, houses.RELIEF_M + 1))
    assert near[4] > mid[4] > far[4]

    def biggest(got):
        return max(sum(len(p[2]) for p in prims) for prims in got[2].values())

    most = biggest(mid)
    assert biggest(near) > most
    monkeypatch.setattr(houses, "MOST_TRIANGLES", most)
    big = drawn(5.0)
    assert biggest(big) <= most and big[4] >= mid[4]  # no eaves lost


def _wall_m2(b, wall, **kw):
    """How much of a placed building's one part is drawn on the side of its wall (index), above the ground."""
    a, c = (np.array(b["parts"][0]["ring"][k % 4]) for k in (wall, wall + 1))
    out = np.array([c[1] - a[1], a[0] - c[0]]) / np.hypot(*(c - a))
    total = 0.0
    for pos, nrm, tri, _ in houses.build(b, (0.0, 0.0, 100.0), 0, "plaster", relief=False, **kw).arrays().values():
        t = pos[tri].clip([-np.inf, 0, -np.inf], None)
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) / 2
        same = (nrm[tri[:, 0]] @ [out[0], 0, -out[1]] > 0.99) & (
            np.abs((t.mean(1)[:, [0, 2]] * [1, -1] - a) @ out) < 0.05
        )
        total += np.linalg.norm(n[same], axis=1).sum()
    return total


def test_a_wall_is_left_out_only_behind_a_building_that_is_drawn():
    """The neighbour of the plans may be too far from the road to go in: the wall between is drawn then: a
    hollow house was seen in the game."""
    low, high = _outline("L", 0, 5, 8, 15, 1), _outline("H", 8, 5, 16, 15, 3)

    def side(outlines, drawn):
        got = [b for b in plans(outlines, _flat) if b["id"] in drawn]
        placed, _ = houses.place(got, _edge, (0.0, 200.0), 0.5, 60.0, _flat)
        b = next(b for b in placed if b["id"] == "H")
        ring = b["parts"][0]["ring"]
        west = next(k for k in range(4) if ring[k][0] == ring[(k + 1) % 4][0] == 8)
        return _wall_m2(b, west), 10 * b["parts"][0]["eaves"]

    alone, whole = side([low, high], "H")
    assert alone >= whole - 0.1  # its party wall, down to the ground
    beside, whole = side([low, high], "LH")
    assert whole - 10 * 3.4 <= beside < alone  # what stands over the low one's eaves at least
    apart, _ = side([_outline("L", 0, 5, 7.9, 15, 3), high], "LH")
    assert apart == pytest.approx(alone, abs=0.1)  # a slit between them, to be seen through
    twin, _ = side([_outline("L", 0, 5, 8, 15, 3), high], "LH")
    assert twin < beside  # one as high hides it all


@pytest.mark.parametrize("relief", (True, False))
def test_no_gap_between_the_walls_and_the_roof(relief):
    mesh = _built([_outline("A", 0, 5, 8, 15, 2)], relief=relief).arrays()
    roof = next(a[0][:, 1] for t, a in mesh.items() if "roof" in t)
    walls = np.concatenate([a[0][:, 1] for t, a in mesh.items() if "walls" in t])
    if relief:  # the eaves close it
        assert roof.max() <= walls.max() < roof.max() + 0.1
    else:
        assert walls.max() == pytest.approx(roof.max(), abs=0.01)


def test_the_eaves_are_closed():
    """Every edge of the eaves has a surface on its other side, but for those against the wall and the roof: a
    gap in the eaves showed the inside of the walls opposite."""
    box = houses._Mesh()
    stand = houses._Relief.__new__(houses._Relief)
    stand.m, stand.free = box, lambda points: True
    assert stand.eaves(np.array([0.0, 0.0]), np.array([5.0, 0.0]), 3.0, 3.0, np.array([0.0, -1.0]), True, houses.LIFT_M)
    pos, _, tri, _ = next(iter(box.arrays().values()))
    sides = {}
    for t in pos[tri].round(3):
        for a, c in zip(t, np.roll(t, -1, axis=0)):
            sides[frozenset((tuple(a), tuple(c)))] = sides.get(frozenset((tuple(a), tuple(c))), 0) + 1
    for edge in (e for e, k in sides.items() if k == 1):  # open only against the wall
        assert all(abs(q[2]) < 1e-6 for q in edge)


def test_the_foot_reaches_a_dip_between_two_corners():
    got = plans([_outline("A", 0, 5, 20, 15, 1)], _flat)

    def ground(x, y, fallback=None):
        return np.where(np.abs(np.asarray(x, float) - 5) < 1.5, 98.0, 100.0)

    (b,), _ = houses.place(got, _edge, (0.0, 200.0), 0.5, 60.0, ground)
    assert (b["parts"][0]["ground"], b["parts"][0]["low"]) == (100.0, 98.0)


@pytest.mark.parametrize("relief", (True, False))
def test_no_slit_over_a_wall_a_little_off_the_ridges_line(relief):
    """A roof falls to a wall not quite along its ridge: a centimetre more at one end than at the other."""
    b = plans([_outline("A", 0, 5, 20, 15, 1)], _flat)[0]
    p = b["parts"][0]
    p["ring"] = [[x, y + 0.05 * (x > 19 and y < 6)] for x, y in p["ring"]]
    p["party"] = [1] * len(p["ring"])  # no eaves: they would close it
    walls, roof = [], []  # the tops at the wall's farther end, of the wall itself and of the roof
    for t, (pos, nrm, _, _) in houses.build(b, (0.0, 0.0, 100.0), 0, "plaster", relief=relief).arrays().items():
        end = np.hypot(pos[:, 0] - 20, pos[:, 2] + 5.05) < 0.01
        if "roof" in t:
            roof += pos[end, 1].tolist()
        else:
            walls += pos[end & (nrm[:, 2] > 0.99), 1].tolist()
    assert max(walls) == pytest.approx(max(roof), abs=0.003)
