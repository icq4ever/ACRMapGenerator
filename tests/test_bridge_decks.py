"""The road's height on a bridge: from the deck's points in the point cloud (process/bridge_decks.py), on made-up
roads along x and on real ones."""

import numpy as np
import pytest
from bridge_profiles import OVER, UNDER

from acr_map_generator.process.bridge_decks import deck_profile, keep_decks, read_decks
from acr_map_generator.process.centreline import _bridge_profile, _road_heights

S = np.arange(0, 1000, 2.0)
XY = np.column_stack([S, np.zeros(len(S))])


def valley(start, end, depth, height=100.0):
    return np.where((S > start) & (S < end), height - depth, height)


def deck(start, end, height, sag=0.0, hole=None):
    """The points of a deck 8 m wide, `sag` m higher at its middle."""
    x, y = np.meshgrid(np.arange(start, end + 0.1, 0.5), np.arange(-4, 4.1, 0.5))
    x, y = x.ravel(), y.ravel()
    if hole:
        x, y = (v[(x < hole[0]) | (x > hole[1])] for v in (x, y))
    return np.column_stack([x, y, height + sag * np.sin(np.pi * (x - start) / (end - start))])


def test_the_road_follows_a_long_arched_deck():
    z, spans = deck_profile(S, XY, valley(300, 676, 10), deck(302, 674, 100, sag=1.8))
    assert len(spans) == 1
    assert z[(S > 310) & (S < 666)].min() > 100
    assert z.max() == pytest.approx(101.8, abs=0.05)
    assert spans[0]["from_m"] == pytest.approx(300, abs=4) and spans[0]["to_m"] == pytest.approx(676, abs=4)


def test_a_bridge_over_the_road_is_not_the_road():
    terrain = np.full(len(S), 100.0)
    z, spans = deck_profile(S, XY, terrain, deck(400, 412, 106))
    assert not spans
    assert np.array_equal(z, terrain)


def test_the_road_stays_on_its_deck_under_another():
    points = np.vstack([deck(302, 498, 100), deck(390, 402, 107)])
    z, spans = deck_profile(S, XY, valley(300, 500, 10), points)
    assert len(spans) == 1
    assert np.allclose(z, 100, atol=0.05)


def test_a_small_hole_in_the_deck_is_crossed_and_a_deck_cut_short_is_not_followed():
    terrain = valley(300, 500, 10)
    z, spans = deck_profile(S, XY, terrain, deck(302, 498, 100, hole=(390, 398)))
    assert len(spans) == 1 and np.allclose(z, 100, atol=0.05)
    z, spans = deck_profile(S, XY, terrain, deck(302, 400, 100))
    assert not spans and np.array_equal(z, terrain)


@pytest.mark.parametrize("ends", [(-10, 200), (800, 1010)])
def test_a_stage_that_starts_or_ends_on_the_bridge(ends):
    z, spans = deck_profile(S, XY, valley(*ends, 10), deck(ends[0] + 2, ends[1] - 2, 100))
    assert len(spans) == 1 and np.allclose(z, 100, atol=0.05)


def test_no_deck_points_leaves_the_terrain(tmp_path):
    assert read_decks(tmp_path).shape == (0, 3)
    assert keep_decks(tmp_path, np.empty((0, 3))) == 0
    terrain = valley(300, 500, 10)
    z, spans = deck_profile(S, XY, terrain, read_decks(tmp_path))
    assert not spans and np.array_equal(z, terrain)


def test_the_points_kept_are_thinned_but_not_mixed_between_decks(tmp_path):
    points = np.vstack([deck(0, 20, 100), deck(0, 20, 107)])
    n = keep_decks(tmp_path, np.vstack([points, points + 0.01]))
    kept = read_decks(tmp_path)
    assert n == len(kept) <= len(points)
    assert set(kept[:, 2].round()) == {100.0, 107.0}


def test_each_span_says_where_its_height_comes_from():
    class Terrain:
        def sample(self, x, y):
            return np.interp(x, S, np.minimum(valley(200, 320, 8), valley(600, 612, 4)))

    _, z, spans = _road_heights(Terrain(), XY, S, deck(202, 318, 100))
    assert [st["source"] for st in spans] == ["lidar", "line"]
    assert spans[0]["to_m"] < spans[1]["from_m"]
    assert np.allclose(z, 100, atol=0.05)


class Terrain:
    def __init__(self, z):
        self.z = z

    def sample(self, x, y):
        return np.interp(x, S, self.z)


def test_a_deck_a_little_over_the_terrain_keeps_its_arch():
    points = deck(300, 350, 100.6, sag=1.0)
    _, z, spans = _road_heights(Terrain(valley(300, 350, 8)), XY, S, points)
    assert [st["source"] for st in spans] == ["lidar"]
    on = (S >= 302) & (S <= 348)
    assert np.allclose(z[on], 100.6 + np.sin(np.pi * (S[on] - 300) / 50), atol=0.05)
    assert (np.abs(np.diff(z)) / 2).max() < 0.25


def test_dips_beside_a_deck_are_bridged_without_touching_it():
    terrain = np.minimum(valley(300, 336, 8), np.minimum(valley(286, 290, 1.5), valley(346, 350, 1.5)))
    _, z, spans = _road_heights(Terrain(terrain), XY, S, deck(300, 336, 100, sag=1.5))
    assert [st["source"] for st in spans] == ["line", "lidar", "line"]
    assert all(a["to_m"] <= b["from_m"] for a, b in zip(spans, spans[1:]))
    assert z[S == 318] == pytest.approx(101.5, abs=0.05)


@pytest.mark.parametrize("width, clearance, ramp", [(8, 2.5, 0.08), (8, 3.0, 0.12), (12, 2.2, 0.05), (50, 5.0, 0.17)])
def test_a_road_that_dips_under_a_low_bridge_stays_under_it(width, clearance, ramp):
    away = np.maximum(np.abs(S - 500) - width / 2, 0)
    terrain = np.minimum(100 - clearance + ramp * away, 100.0)
    z, spans = deck_profile(S, XY, terrain, deck(500 - width / 2, 500 + width / 2, 100))
    assert not spans and np.array_equal(z, terrain)


@pytest.mark.parametrize("ramp", [0, 0.08])
@pytest.mark.parametrize("finish", [False, True])
def test_a_stage_that_starts_or_ends_by_a_low_bridge_stays_under_it(ramp, finish):
    n = 100
    s, xy = S[:n], XY[:n]
    clearance = 2.5 if ramp else 1.6
    terrain = np.minimum(100 - clearance + ramp * np.maximum(s - 10, 0), 100.0 if ramp else 98.4)
    points = deck(4, 10, 100)
    if finish:
        terrain, points = terrain[::-1], points * [-1, 1, 1] + [s[-1], 0, 0]
    z, spans = deck_profile(s, xy, terrain, points)
    assert not spans and np.array_equal(z, terrain)


# --- real roads (bridge_profiles.py) ---


def real_road(terrain, line):
    """(s, xy, the terrain's height, the deck's points across 8 m, the deck's height along the road: NaN off it)."""
    s = np.arange(0, terrain[-1][0] + 1, 2.0)
    z = np.interp(s, *np.transpose(terrain))
    xy = np.column_stack([s, 0 * s])
    if not line:
        return s, xy, z, np.empty((0, 3)), np.full(len(s), np.nan)
    at, height = np.transpose(line)
    x, y = (v.ravel() for v in np.meshgrid(np.arange(at[0], at[-1] + 0.1, 0.5), np.arange(-4, 4.1, 0.5)))
    points = np.column_stack([x, y, np.interp(x, at, height)])
    return s, xy, z, points, np.interp(s, at, height, left=np.nan, right=np.nan)


@pytest.mark.parametrize("place", [p for p in OVER if OVER[p][1]])
def test_a_real_bridge_is_driven_on_its_deck(place):
    s, xy, terrain, points, height = real_road(*OVER[place])
    z, _ = deck_profile(s, xy, terrain, points)
    z, _ = _bridge_profile(s, z)
    assert np.nanmax(height - terrain) > 5
    assert np.nanmax(np.abs(z - height)) < 0.5
    assert (np.abs(np.diff(z)) / 2).max() < 0.25


@pytest.mark.parametrize("place", UNDER)
def test_a_real_road_under_a_bridge_stays_down(place):
    s, xy, terrain, points, height = real_road(*UNDER[place])
    z, spans = deck_profile(s, xy, terrain, points)
    assert not spans and np.array_equal(z, terrain)
    z, _ = _bridge_profile(s, z)
    assert np.nanmin(height - z) > 1.5
