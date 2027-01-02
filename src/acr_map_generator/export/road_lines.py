"""Painted lines on the road: where they go along a tarmac road ([road_lines], core.stage.RoadLinesConfig).

Plausible, not surveyed (no open data maps road markings), in the manner of a Spanish or French secondary road:

- **edge lines**: a continuous white line along each edge, edge_inset_m in from it, on the TarmacSmooth stretches;
  broken where a side road leaves (export/roadside.py side_road_mouths).
- **centre line** where the road is centre_min_width_m wide or wider (evened out over WIDTH_SMOOTH m, so it does not
  come and go with every bump of a measured edge): dashed (dash_m painted, gap_m not), solid through bends tighter than
  solid_radius_m and SOLID_EXTEND m before and after them (centre "auto"); or dashed, solid or none all along.

The lines are laid on the road as decals (export/road_marks.py).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter

from ..core.curve import arc_length
from .roadside import _half_widths, curvature, side_road_mouths

PAINTED = ("TarmacSmooth",)  # the road surfaces that get lines
WIDTH_SMOOTH = 20.0  # m along the road over which the width is evened out for the centre line
SOLID_EXTEND = 30.0  # m of solid centre line before and after a tight bend (no overtaking into it)
STYLE = {"none": 0, "dashed": 1, "solid": 2}


@dataclass
class RoadLines:
    """The painted lines per centreline vertex: an edge line on the left / right (bool), the centre line (STYLE); every
    line `width` m wide, the edge lines `inset` m in from the edge, a dashed line `dash` m painted then `gap` m not, along
    the road."""

    left: np.ndarray
    right: np.ndarray
    centre: np.ndarray
    width: float = 0.12
    inset: float = 0.15
    dash: float = 3.0
    gap: float = 9.0
    centre_colour: str = "white"


def plan_lines(cl: np.ndarray, hw, surface, cfg, side_roads=()) -> RoadLines | None:
    """The painted lines per centreline vertex (cl: E, N, ...; hw: (left, right) half widths per vertex, or one array;
    surface: the road surface name per vertex, or one), or None when there are none ([road_lines] off, or no
    TarmacSmooth stretch)."""
    n = len(cl)
    surf = np.broadcast_to(np.asarray(surface, dtype=object), (n,))
    tarmac = np.isin(surf, PAINTED)
    if not cfg.enabled or n < 2 or not tarmac.any():
        return None
    s = arc_length(cl)
    step = float(s[-1] / max(n - 1, 1)) or 1.0
    hws = _half_widths(hw)
    mouths = side_road_mouths(cl, hw, side_roads)
    left = tarmac & cfg.edges & ~mouths["left"]
    right = tarmac & cfg.edges & ~mouths["right"]

    win = max(3, int(round(WIDTH_SMOOTH / step)) | 1)
    wide = median_filter(hws["left"] + hws["right"], size=win, mode="nearest") >= cfg.centre_min_width_m
    if cfg.centre != "auto":
        style = np.full(n, STYLE[cfg.centre])
    else:
        style = np.full(n, STYLE["dashed"])
        if cfg.solid_radius_m > 0:
            tight = np.abs(curvature(cl[:, :2], s, step=step)) >= 1.0 / cfg.solid_radius_m
            reach = 2 * int(round(SOLID_EXTEND / step)) + 1  # and SOLID_EXTEND m either side
            style[maximum_filter1d(tight.astype(np.int8), reach, mode="nearest") > 0] = STYLE["solid"]
    centre = np.where(tarmac & wide, style, 0)
    return RoadLines(left, right, centre, cfg.width_m, cfg.edge_inset_m, cfg.dash_m, cfg.gap_m, cfg.centre_colour)
