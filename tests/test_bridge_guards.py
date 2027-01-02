"""process/bridge_guards.py: what stands at a bridge's edges, from points made up here."""

import numpy as np
import pytest

from acr_map_generator.process import bridge_guards as bg

LONG, EDGE, PAVED = 60.0, 5.2, 0.12


def _side(height, *, top_m=0.1, per_m=3, every=0.0, noise=0.0):
    """(s, out, z) of one side: road to 3.6 m, a pavement to the edge, and what stands there."""
    rng = np.random.default_rng(1)
    n = int(LONG * EDGE * 15)
    s, out = rng.uniform(0, LONG, n), rng.uniform(0, EDGE, n)
    z = np.where(out > 3.6, PAVED, 0.0) + rng.normal(0, 0.01, n)
    m = int(LONG * per_m)
    gs = rng.uniform(0, LONG, m)
    keep = gs >= every
    top = PAVED + height + rng.normal(0, 0.01, m) + noise * np.sin(gs / 4)
    return (
        np.r_[s, gs[keep]],
        np.r_[out, (EDGE - 0.2 + rng.uniform(-top_m / 2, top_m / 2, m))[keep]],
        np.r_[z, top[keep]],
    )


def test_an_open_railings_height_is_over_its_pavement():
    g = bg.measure(*_side(1.05), 0.0, LONG)
    assert g.height_m == pytest.approx(1.05, abs=0.03) and not g.wall


def test_a_wall_gives_back_more_points_from_a_wider_top():
    assert bg.measure(*_side(0.85, top_m=0.5, per_m=9), 0.0, LONG).wall
    assert not bg.measure(*_side(0.85, top_m=0.1, per_m=9), 0.0, LONG).wall  # a flat handrail
    assert not bg.measure(*_side(0.85, top_m=0.5, per_m=2), 0.0, LONG).wall
    assert not bg.measure(*_side(1.2, top_m=0.5, per_m=9), 0.0, LONG).wall  # a girder


@pytest.mark.parametrize("wrong", [{"height": 1.9}, {"height": 1.05, "noise": 0.3}, {"height": 1.05, "every": 40.0}])
def test_what_is_not_a_guard_all_along_is_not_measured(wrong):
    """Too high, uneven, or only along a third of the bridge."""
    assert bg.measure(*_side(**wrong), 0.0, LONG) is None


def test_nothing_without_points_or_on_a_culvert():
    none = np.zeros(0)
    assert bg.measure(none, none, none, 0.0, LONG) is None
    assert bg.measure(*_side(1.05), 0.0, 6.0) is None
