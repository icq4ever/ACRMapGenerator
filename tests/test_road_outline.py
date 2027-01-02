"""The outline of road found as an area (side roads, widenings) in the terrain mesh: a smooth line (synthetic)."""

import numpy as np
import pytest

from acr_map_generator.export.road_outline import RoadOutline
from acr_map_generator.export.terrain_mesh import ZONES_LIGHT, Frame, build_tiles

HALF = 3.0
A = np.radians(35)  # the side road's way off the route (which runs along y 0, stage frame: X east, Y south)
ALONG, ACROSS = np.array([np.cos(A), np.sin(A)]), np.array([-np.sin(A), np.cos(A)])


class Ground:
    bounds, res = (-150.0, -150.0, 150.0, 150.0), 0.5

    def sample(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        return 50.0 + 0.02 * x + 0.03 * y


def in_cells(inside):
    """extra_road from inside(points) -> bool, in cells of 0.5 m as the surface step's mask."""

    def extra_road(x, y):
        p = np.column_stack([np.floor(np.ravel(v) * 2) / 2 + 0.25 for v in (x, y)])
        return np.where(inside(p), "asphalt", None).reshape(np.shape(x))

    return extra_road


def side_road(p):
    """5 m wide, 60 m long, slanted to the grid and the route; the route's own road too, as the mask has it."""
    s = p @ ALONG
    return (np.abs(p[:, 1]) < HALF + 0.4) | ((np.abs(p @ ACROSS) < 2.5) & (s > 0) & (s < 60))


@pytest.fixture(scope="module")
def built():
    x = np.arange(-120.0, 120.0, 2.0)
    cl, n = np.column_stack([x, 0 * x]), len(x)
    tiles = build_tiles(Ground(), Frame(0.0, 0.0), cl, HALF, "asphalt", road_z=50.0 + 0.02 * x, verbose=False,
                        zones=ZONES_LIGHT, extra_road=in_cells(side_road), edge_strip=(np.full(n, 0.4),) * 2)  # fmt: skip
    tri = np.vstack([t.positions[m] for t in tiles for m in t.materials.values() if len(m)])
    name = np.concatenate([np.repeat(k, len(m)) for t in tiles for k, m in t.materials.items()])
    return tri, name


def outline(tri, on):
    """The sides between triangles `on` and the others: (k, 2, 2)."""
    q = np.round(tri[:, :, :2], 4)
    side = np.vstack([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 0]]])
    way = (side[:, 0, 0] > side[:, 1, 0]) | ((side[:, 0, 0] == side[:, 1, 0]) & (side[:, 0, 1] > side[:, 1, 1]))
    side[way] = side[way][:, ::-1]
    _, first, of = np.unique(side.reshape(-1, 4), axis=0, return_index=True, return_inverse=True)
    k = np.bincount(of.ravel(), np.tile(on, 3))
    return side[first[k == 1]]


def test_a_side_roads_edges_are_smooth_lines(built):
    tri, name = built
    side = outline(tri, np.char.startswith(name.astype(str), "road_"))
    mid = side.mean(axis=1)
    s, o = mid @ ALONG, mid @ ACROSS
    k = (s > 14) & (s < 56) & (np.abs(o) < 5)  # past the mouth, before the end
    assert np.abs(np.abs(o[k]) - 2.5).max() < 0.2
    go = side[k][:, 1] - side[k][:, 0]
    turn = np.degrees(np.arccos(np.clip(np.abs(go @ ALONG) / np.hypot(*go.T), 0, 1)))
    assert turn.max() < 12  # the cells' steps go 35 and 55 degrees off
    assert np.hypot(*go.T).sum() == pytest.approx(2 * 42, rel=0.03)


def test_the_route_keeps_its_edge_at_a_mouth(built):
    tri, name = built
    cen = tri.mean(axis=1)
    inner = np.abs(cen[:, 0]) < 100
    road = np.char.startswith(name.astype(str), "road_")
    assert road[inner & (np.abs(cen[:, 1]) < HALF)].all()
    # the edge strip ends at the mouth, on the other side it runs on
    strip = name == "verge_edge"
    at_mouth = (cen[:, 0] > 2) & (cen[:, 0] < 7)
    assert (strip & at_mouth & (cen[:, 1] < 0)).any() and not (strip & at_mouth & (cen[:, 1] > 0)).any()


def test_the_road_goes_on_past_the_lines_ends(built):
    # the area is the road there: no verge, strip or ditch of the line's own across it
    tri, name = built
    cen = tri.mean(axis=1)
    road = np.char.startswith(name.astype(str), "road_")
    for ahead in (cen[:, 0] - 118, -120 - cen[:, 0]):
        k = (ahead > 0) & (ahead < 15) & (np.abs(cen[:, 1]) < HALF)
        assert k.sum() > 10 and road[k].all()


def test_the_mesh_is_closed_at_the_outline(built):
    tri, _ = built
    q = np.round(tri, 4)
    side = np.vstack([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 0]]])
    key = [tuple(sorted(map(tuple, e))) for e in side.tolist()]
    uniq, n = np.unique(key, axis=0, return_counts=True)
    assert n.max() == 2
    lo, hi = tri.min(axis=(0, 1))[:2], tri.max(axis=(0, 1))[:2]
    p = uniq[n == 1][:, :, :2]
    assert ((p == lo).all(axis=1) | (p == hi).all(axis=1)).any(axis=1).all()


def test_the_outline_runs_on_from_block_to_block_and_leaves_crumbs_out():
    # a ring over four blocks' corner, a hole and a patch of 4 m2, one large hole
    def area(p):
        r = np.hypot(*p.T)
        crumb = (np.abs(p - [0, 20]) < 1).all(axis=1)
        return ((r < 30) & (r > 10) & ~crumb) | (np.abs(p - [50, 50]) < 1).all(axis=1)

    mask = in_cells(area)
    got = RoadOutline(lambda x, y: (np.zeros(np.shape(x)), mask(x, y)), mask, (-200.0, -200.0, 200.0, 200.0))
    assert len(got.lines) == 2
    for line, r in zip(sorted(got.lines, key=len), (10, 30)):
        assert (line[0] == line[-1]).all() and np.abs(np.hypot(*line.T) - r).max() < 0.25
    x = np.array([0.0, 0.0, 20.0, -29.0, 31.0, 50.0])
    y = np.array([0.0, 20.0, 0.0, 0.0, 0.0, 50.0])
    assert got.inside(x, y).tolist() == [False, True, True, True, False, False]
