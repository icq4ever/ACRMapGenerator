"""The road surface grown from a line over the point cloud's intensity (synthetic grids, no downloads)."""

import numpy as np

from acr_map_generator.process.surface import FALLBACK_M, RouteRoad, by_edges, level_with_road, road_mask

RES = 0.5


def grid(n=120):
    y, x = np.mgrid[0:n, 0:n] * RES  # 60 m x 60 m; rows down = y here (it only matters that it is consistent)
    return x, y


def inner(x):
    """Away from the grid's edge (the build pads each tile with its neighbours, so its edge never shows)."""
    return (x > 3) & (x < 57)


def test_the_asphalt_band_and_its_apron_are_road_the_grass_is_not():
    x, y = grid()
    rng = np.random.default_rng(1)
    inten = 1200 + rng.normal(0, 40, x.shape)  # grass
    road = np.abs(y - 30) <= 3.0  # 6 m asphalt along the line y = 30
    apron = (x > 20) & (x < 30) & (y > 30) & (y < 38)  # a widening on one side (a yard entrance)
    inten[road | apron] = 600 + rng.normal(0, 30, (road | apron).sum())
    d_main = np.abs(y - 30)  # distance to the route's line
    d_side = np.full(x.shape, np.inf)
    m = road_mask(inten.astype(np.float32), d_main, d_side, RES)
    assert m[road & inner(x)].mean() > 0.97  # the band
    assert m[apron].mean() > 0.9  # and the widening, with no rule of its own
    far = ~(road | apron) & (d_main > 4.5)
    assert m[far].mean() < 0.02  # not the grass


def test_few_ground_points_give_a_band_along_the_line():
    x, y = grid()
    inten = np.full(x.shape, np.nan, np.float32)  # under trees: no ground points
    d_main = np.abs(y - 30)
    m = road_mask(inten, d_main, np.full(x.shape, np.inf), RES)
    assert m[(d_main <= 2.0) & inner(x)].all() and not m[d_main >= 4.0].any()


def test_ground_as_bright_as_the_road_is_road_only_level_with_it():
    """A 10 % graded road with a bank on one side, a drop on the other and a level lay-by: all of it as bright."""
    x, y = grid()
    off = y - 30
    z = 100 + 0.1 * x + 1.0 * np.clip(off - 3.5, 0, None) + 0.6 * np.clip(off + 3.5, None, 0)  # 45 degrees up, 31 down
    bay = (x > 20) & (x < 35) & (off > 0)
    z = np.where(bay, 100 + 0.1 * x + 0.03 * off, z)
    z[:, 100:] = np.nan  # not known there: as without the terrain
    on = np.abs(off) < RES / 2
    d_main = np.abs(off)
    level = level_with_road(z, on, d_main, RES)
    inten = np.where(d_main <= 8, 600, 1200).astype(np.float32)  # and the fields further off are not
    m = road_mask(inten, d_main, np.full(x.shape, np.inf), RES, level)
    known = inner(x) & (x < 48)
    beside = known & ((x < 18) | (x > 37))
    assert m[known & (np.abs(off) <= 3.0)].all()  # the road
    assert m[(x > 22) & (x < 33) & (off > 0) & (off <= 6.5)].all()  # the lay-by
    assert not m[beside & (np.abs(off) > 4.5)].any()  # neither bank
    assert m[(x > 52) & (x < 57) & (np.abs(off) <= 6.5)].all()  # no terrain: by the intensity alone


def test_fields_as_bright_as_the_road_leave_the_band_along_the_line():
    """A gravel road between fields that the LiDAR sees as bright (Estonia): no road 14 m wide. Where the fields get
    darker, further along the same road, its lay-by is found again."""
    n = 400
    y, x = np.mgrid[0:120, 0:n] * RES  # 200 m of road, along y = 30
    rng = np.random.default_rng(1)
    d_main = np.abs(y - 30)
    inten = 50000 + rng.normal(0, 2500, x.shape)
    inten[(x > 100) & (d_main > 3)] = 25000
    bay = (x > 150) & (x < 170) & (y > 30) & (d_main <= 6)
    inten[bay] = 50000
    m = road_mask(inten.astype(np.float32), d_main, np.full(x.shape, np.inf), RES)
    blind, told = (x > 5) & (x < 70), (x > 130) & (x < 195)
    assert m[blind & (d_main <= 2)].mean() > 0.99 and not m[blind & (d_main >= 4)].any()
    assert m[told & (d_main <= 2.5)].mean() > 0.97 and m[bay].mean() > 0.9
    assert m[told & ~bay & (d_main > 4) & ~((x > 148) & (x < 172))].mean() < 0.02


def test_the_road_itself_stays_on_a_bridge():
    x, y = grid()
    off = np.abs(y - 30)
    z = np.where((x > 20) & (x < 40), 80.0, 100.0) + 5 * off  # the terrain model has the valley under the deck
    level = level_with_road(z, off < RES / 2, off, RES)
    assert level[off <= FALLBACK_M].all() and not level[off > 4].any()
    none = np.full(x.shape, np.inf)
    assert level_with_road(z, np.zeros(x.shape, bool), none, RES).all()  # no line on the grid: no rule


def along_y30(x, y, left, right, on_side=None):
    """The cells (road, none) by edges `left` / `right` m from a line along y = 30 (up is its left), one value or one per
    60 m. on_side: a side road's cells."""
    line = np.array([[0.0, 30.0], [60.0, 30.0]])
    road = RouteRoad(line, np.broadcast_to(left, 2), np.broadcast_to(right, 2))
    # the build's grids go from north to south, the test's up: turned over on the way in and out
    on_side = np.zeros(x.shape, bool) if on_side is None else on_side
    return tuple(c[::-1] for c in by_edges(road, 0.0, 60.0, np.abs(y - 30)[::-1], on_side[::-1], RES))


def centres(n=120):
    return np.meshgrid((np.arange(n) + 0.5) * RES, (np.arange(n) + 0.5) * RES)


def test_the_routes_road_goes_as_far_as_its_edges():
    """Olive trees and bare soil as bright as the road, right beside it (#779)."""
    x, y = centres()
    d_main, none = np.abs(y - 30), np.full(x.shape, np.inf)
    inten = np.full(x.shape, 1200, np.float32)
    patch = (x > 20) & (x < 30) & (d_main <= 6)  # on both sides of the road
    inten[(d_main <= 3) | patch] = 600
    assert road_mask(inten, d_main, none, RES)[patch].mean() > 0.9  # by the intensity alone
    want = d_main <= np.where(y > 30, 3.5, 2.5)
    for z in (inten, np.full(x.shape, np.nan, np.float32)):  # no ground points, under trees: the same
        m = road_mask(z, d_main, none, RES, edges=along_y30(x, y, 3.5, 2.5))
        assert (m[inner(x)] == want[inner(x)]).all()
    # further out than the intensity is looked at: a lay-by the edge is drawn around
    wide = road_mask(inten, d_main, none, RES, edges=along_y30(x, y, 12.0, 2.0))
    assert (wide[inner(x)] == (d_main <= np.where(y > 30, 12.0, 2.0))[inner(x)]).all()


def test_a_side_road_joins_the_routes_road_and_leaves_its_other_side_shut():
    x, y = centres()
    d_main = np.abs(y - 30)
    d_side = np.where(y > 30, np.abs(x - 40), np.hypot(x - 40, y - 30))  # a side road up from (40, 30)
    inten = np.full(x.shape, 1200, np.float32)
    side = (np.abs(x - 40) <= 2) & (y > 30)
    patch = ((x > 15) & (x < 25) & (d_main <= 6)) | ((np.abs(x - 40) < 4) & (y < 30) & (d_main <= 6))
    inten[(d_main <= 3) | side | patch] = 600
    m = road_mask(inten, d_main, d_side, RES, edges=along_y30(x, y, 3.0, 3.0, on_side=(d_side < RES) & (y > 30)))
    assert m[side & (y < 57)].all()  # the side road, from the edge on; neither patch, the one across from it
    assert not m[patch & (d_main > 3)].any()


def test_on_a_bend_and_past_the_lines_ends():
    a = np.radians(np.arange(0, 181, 2))
    line = np.column_stack([20 * np.cos(a), 20 * np.sin(a)])  # a half circle to the left, 20 m
    road = RouteRoad(line, np.full(len(line), 2.0), np.full(len(line), 3.0))
    n = 120
    px, py = np.meshgrid(-30 + (np.arange(n) + 0.5) * RES, 30 - (np.arange(n) + 0.5) * RES)
    on, beyond = road.cells(-30.0, 30.0, np.ones((n, n), bool), RES)
    r, up = np.hypot(px, py), py > 1
    assert on[up & (r > 18.2) & (r < 22.8)].all()
    assert beyond[up & ((r > 23.2) | (r < 17.8))].all()
    below = (py < -0.5) & (
        py > -8
    )  # behind the start, at x = 20, and ahead of the end, at x = -20: the road may go on there
    ahead = below & (np.abs(px) > 18.3) & (np.abs(px) < 22.7)
    assert not on[below].any() and not beyond[ahead].any() and beyond[below & (np.abs(px) > 23.3)].all()
