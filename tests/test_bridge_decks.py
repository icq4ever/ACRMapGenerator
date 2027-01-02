"""The road's height on a bridge: from the deck's points in the point cloud (process/bridge_decks.py), else a straight
line from one end to the other (process/centreline.py), on made-up roads along x."""

import json

import numpy as np
import pytest
from bridge_profiles import NO_BRIDGE, OVER, UNDER

from acr_map_generator.process.bridge_decks import deck_profile, keep_decks, read_decks
from acr_map_generator.process.centreline import _bridge_profile, _road_heights
from acr_map_generator.process.road_structures import along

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


def on_map(start, end, bridge=True, cover=True):
    """The map's sign there, as road_structures.along has it."""
    there = (S >= start) & (S <= end)
    return np.column_stack([there & bridge, there & cover])


def test_without_a_deck_a_long_bridge_of_the_map_goes_straight_across():
    z, spans = _bridge_profile(S, valley(300, 676, 10), XY, on_map(300, 676))
    assert len(spans) == 1
    assert spans[0]["depth_m"] == pytest.approx(10)
    assert np.allclose(z, 100)


@pytest.mark.parametrize("mapped", [None, on_map(480, 500)], ids=["no bridge", "a bridge across it"])
def test_a_long_dip_without_its_bridge_on_the_map_keeps_the_terrain(mapped):
    terrain = valley(300, 676, 10)
    z, spans = _bridge_profile(S, terrain, XY, mapped)
    assert all(st["to_m"] - st["from_m"] < 20 for st in spans)
    middle = (S > 310) & (S < 666)
    assert np.array_equal(z[middle], terrain[middle])


def test_a_hill_between_two_bridges_is_not_cut_through():
    hill = np.interp(S, [320, 345, 370], [0, 6, 0], left=0, right=0)
    terrain = np.minimum(valley(300, 320, 8), valley(370, 390, 8)) + hill
    z, spans = _bridge_profile(S, terrain, XY)
    assert len(spans) == 2
    assert (terrain - z).max() < 2
    assert z.min() > 99


def test_a_tunnel_of_the_map_goes_under_the_ground():
    terrain = 100 + np.interp(S, [300, 330, 370, 400], [0, 20, 20, 0], left=0, right=0)
    assert np.allclose(_bridge_profile(S, terrain, XY, on_map(300, 400, bridge=False))[0], 100)
    z, _ = _bridge_profile(S, terrain, XY)
    assert (terrain - z).max() < 2


def test_the_bridges_and_tunnels_of_the_map_near_the_line(tmp_path):
    ways = {
        "bridge": [[[100, 3], [200, 3]], [[500, -80], [500, 80]], [[700, 40], [800, 40]], [[900, 0], [900, 0]]],
        "tunnel": [[[300, 3], [400, 3]], [[600, -80], [600, 80]]],
    }
    features = [{"properties": {k: "yes"}, "geometry": {"coordinates": w}} for k, v in ways.items() for w in v]
    f = tmp_path / "overpass.geojson"
    f.write_text(json.dumps({"features": features}), encoding="utf-8")
    bridge, cover = along(f, XY).T
    assert set(S[bridge]) == {*np.arange(92, 210, 2.0)}  # not the one across the road
    assert set(S[cover]) == {*S[bridge], *np.arange(490, 512, 2.0), *np.arange(292, 410, 2.0)}
    f.write_text('{"features": []}', encoding="utf-8")
    assert not along(f, XY).any() and along(None, XY).shape == (len(S), 2)


def test_a_tunnel_is_no_bridge_and_no_bridge_a_tunnel():
    dip = valley(300, 420, 8)
    z, _ = _bridge_profile(S, dip, XY, on_map(300, 420, bridge=False))
    assert np.array_equal(z[(S > 310) & (S < 410)], dip[(S > 310) & (S < 410)])
    hill = 100 + np.interp(S, [300, 330, 370, 400], [0, 20, 20, 0], left=0, right=0)
    z, _ = _bridge_profile(S, hill, XY, on_map(300, 400, cover=False))
    assert (hill - z).max() < 2


CLIMB = 100 + 0.08 * (np.minimum(S, 300) - 300)


@pytest.mark.parametrize("bump, near", [(250, 290), (270, 290), (270, 260)])
@pytest.mark.parametrize("back", [False, True])
def test_a_bump_before_a_long_bridge_is_not_its_end(bump, near, back):
    ground = CLIMB + np.interp(S, [bump - 2, bump, bump + 2], [0, 0.8, 0])
    terrain = np.where((S > 300) & (S < 500), 88.0, ground)
    mapped = on_map(near, 510)
    if back:
        ground, terrain, mapped = ground[::-1], terrain[::-1], mapped[::-1]
    z, spans = _bridge_profile(S, terrain, XY, mapped)
    bridge = np.where((S > 300) & (S < 500))[0]
    bridge = len(S) - 1 - bridge if back else bridge
    assert np.allclose(z[bridge], 100, atol=0.4)
    assert np.abs(z - ground).max() < 1
    assert max(st["to_m"] - st["from_m"] for st in spans) < 215


@pytest.mark.parametrize("mapped", [(340, 360), (300, 350), (390, 440)])
def test_lines_never_overlap_on_a_steep_slope(mapped):
    terrain = np.interp(S, [300, 400], [100, 140])
    z, spans = _bridge_profile(S, terrain, XY, on_map(*mapped))
    assert all(a["to_m"] <= b["from_m"] for a, b in zip(spans, spans[1:]))
    assert (np.abs(np.diff(z)) / 2).max() < 0.45
    assert np.abs(z - terrain).max() < 2


def test_two_short_bridges_far_apart_stay_two():
    z, spans = _bridge_profile(S, np.minimum(valley(200, 220, 5), valley(500, 520, 5)), XY)
    assert len(spans) == 2 and np.allclose(z, 100)


def test_a_road_down_to_a_plain_and_up_again_is_not_a_bridge():
    """A bad step at each end of a road that really goes down between them, and is at the line's height on the way."""
    terrain = np.interp(S, [0, 300, 302, 500, 700, 702, 1000], [100, 100, 97, 101, 97, 100, 100])
    _, spans = _bridge_profile(S, terrain, XY, on_map(300, 702))
    assert all(st["to_m"] - st["from_m"] < 20 for st in spans)


def test_a_winding_road_across_a_valley_is_not_a_bridge():
    """The same heights as a long bridge's, on a road that turns back, with bridges on the map."""
    bend = np.pi * np.clip((S - 300) / 376, 0, 1)
    step = np.column_stack([np.cos(bend), np.sin(bend)]) * 2.0
    _, spans = _bridge_profile(S, valley(300, 676, 10), np.cumsum(step, axis=0), on_map(300, 676))
    assert len(spans) == 2


def test_a_road_that_goes_down_beyond_its_bad_step_is_not_a_bridge():
    terrain = np.interp(S, [0, 300, 310, 440, 566, 576, 1000], [100, 100, 95, 87, 95, 100, 100])
    _, spans = _bridge_profile(S, terrain, XY, on_map(300, 576))
    assert all(st["to_m"] - st["from_m"] < 20 for st in spans)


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
    z, _ = _bridge_profile(s, z, xy)
    assert np.nanmax(height - terrain) > 5
    assert np.nanmax(np.abs(z - height)) < 0.5
    on = np.isfinite(height)
    assert (np.abs(np.diff(z[on])) / 2).max() < 0.25


def bridge_on_map(s, height):
    """The map's bridge where the deck is, and 10 m around it (road_structures.NEAR)."""
    at = s[np.isfinite(height)]
    return np.tile((s >= at[0] - 10) & (s <= at[-1] + 10), (2, 1)).T


# those whose road is known on both sides of the bridge
@pytest.mark.parametrize("place", [p for p in OVER if OVER[p][1] and not p.startswith(("D 941,", "D 86K,"))])
def test_a_real_bridge_of_the_map_without_its_deck_goes_straight_across(place):
    s, xy, terrain, _, height = real_road(*OVER[place])
    z, _ = _bridge_profile(s, terrain, xy, bridge_on_map(s, height))
    assert np.nanmax(np.abs(z - height)) < 2.5  # the deck's arch
    assert (np.abs(np.diff(z[np.isfinite(height)])) / 2).max() < 0.25


def test_a_real_bridge_with_islands_and_its_deck_classed_as_a_building():
    s, xy, terrain, points, _ = real_road(*OVER["D 21, Loire"])
    assert not len(points)
    z, _ = _bridge_profile(s, terrain, xy, np.tile((s >= 130) & (s <= 725), (2, 1)).T)
    assert terrain.min() < 98
    assert z.min() > 106


@pytest.mark.parametrize("place", UNDER)
def test_a_real_road_under_a_bridge_stays_down(place):
    s, xy, terrain, points, height = real_road(*UNDER[place])
    z, spans = deck_profile(s, xy, terrain, points)
    assert not spans and np.array_equal(z, terrain)
    z, _ = _bridge_profile(s, z, xy)
    assert np.nanmin(height - z) > 1.5


@pytest.mark.parametrize("place", NO_BRIDGE)
def test_a_real_road_on_steep_ground_gets_no_bridge_and_stays_on_it(place):
    s, xy, terrain, _, _ = real_road(NO_BRIDGE[place], [])
    z, spans = _bridge_profile(s, terrain, xy)
    assert all(st["to_m"] - st["from_m"] <= 70 for st in spans)
    assert (z - terrain).max() < 3
    assert (terrain - z).max() <= 2
