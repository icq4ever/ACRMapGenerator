"""The verge: road found as an area takes it only at a side road's mouth, not where it frays (synthetic)."""

import numpy as np

from acr_map_generator.export.terrain_mesh import VERGE, ZONES_LIGHT, Frame, build_tiles

HALF = 3.0
FRAME = Frame(0.0, 0.0)  # the stage frame is E, -N


class Ground:
    """A terrain model given as a function of E, N."""

    bounds, res = (-420.0, -180.0, 420.0, 340.0), 0.5

    def __init__(self, z):
        self.z = z

    def sample(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(self.z(x, y), float)


def line():
    """A road that crosses the grid at a slant (E, N), and a tile edge at E 0."""
    e = np.arange(-300.0, 300.0, 2.0)
    return np.column_stack([e, 100.0 + 0.4 * e])


def off_road(e, n):
    """m left of the line() above."""
    return (n - 100.0 - 0.4 * e) / np.hypot(1, 0.4)


def cut(e, n):
    """Flat by the road, a 50 degree bank 2.5 m beyond its left edge."""
    return 50.0 + 1.2 * np.clip(off_road(e, n) - HALF - 2.5, 0.0, 4.0)


def build(ground, **kw):
    cl = line()
    return build_tiles(ground, FRAME, cl * [1, -1], HALF, "asphalt", road_z=np.full(len(cl), 50.0),
                       verbose=False, zones=ZONES_LIGHT, **kw)  # fmt: skip


def test_road_frays_into_the_verge_only_where_a_side_road_crosses_it():
    def area(x, y):
        """The road area: ragged 0-0.9 m past the left edge; a side road at E 100-106 on that side."""
        e, o = np.asarray(x, float), off_road(np.asarray(x, float), -np.asarray(y, float)) - HALF
        out = np.full(np.shape(e), None, dtype=object)
        out[(o < 0.45 + 0.45 * np.sin(e * 3)) & (o > -2 * HALF)] = "asphalt"
        out[(e > 100) & (e < 106) & (o > 0) & (o < 20)] = "asphalt"
        return out

    far, mouth = 0, 0
    for t in build(Ground(cut), extra_road=area):
        c = t.positions[t.materials.get("road_asphalt", np.zeros((0, 3), int))].mean(axis=1)
        o = off_road(c[:, 0], -c[:, 1]) - HALF
        verge = (o > 0.01) & (o < VERGE) & (np.abs(c[:, 0]) < 290)
        by_mouth = (c[:, 0] > 97) & (c[:, 0] < 109)
        far, mouth = far + int((verge & ~by_mouth).sum()), mouth + int((verge & by_mouth).sum())
    assert far == 0 and mouth > 0


def test_road_found_past_a_ditch_stays_out_of_it_except_at_a_side_road():
    """Road found 5 m past the left edge all along, a lined ditch there: the ditch keeps its lining and nothing behind
    it is road; at a side road's mouth (verge_open) it is."""
    n = len(line())
    e = line()[:, 0]
    look = np.full(n, "ditch_concrete", dtype=object), np.full(n, None, dtype=object)
    mouth = (e > 100) & (e < 120), np.zeros(n, bool)

    def area(x, y):
        o = off_road(np.asarray(x, float), -np.asarray(y, float)) - HALF
        out = np.full(np.shape(o), None, dtype=object)
        out[(o > -2 * HALF) & (o < 5)] = "asphalt"
        return out

    def beyond(tiles, name, lo, hi):
        """E of the triangles of a material lo-hi m past the left edge."""
        out = []
        for t in tiles:
            c = t.positions[t.materials.get(name, np.zeros((0, 3), int))].mean(axis=1)
            o = off_road(c[:, 0], -c[:, 1]) - HALF
            out.append(c[(o > lo) & (o < hi) & (np.abs(c[:, 0]) < 290), 0])
        return np.concatenate(out)

    tiles = build(Ground(cut), extra_road=area, verge_look=look, verge_open=mouth)
    for x in (beyond(tiles, "road_asphalt", 0.01, VERGE), beyond(tiles, "road_asphalt", VERGE, 5)):
        assert len(x) and x.min() > 97 and x.max() < 123  # only at the side road
    d = beyond(tiles, "ditch_concrete", 0.01, VERGE)
    assert len(d) and not ((d > 103) & (d < 117)).any()
    # without verge_open the ditch runs on
    assert not len(beyond(build(Ground(cut), extra_road=area, verge_look=look), "road_asphalt", 0.01, 5))
