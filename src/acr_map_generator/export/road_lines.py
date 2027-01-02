"""Painted lines on the road: where they go along a tarmac road ([road_lines], core.stage.RoadLinesConfig).

Plausible, not surveyed (no open data maps road markings), in the manner of a Spanish or French secondary road:

- **edge lines**: a continuous white line along each edge, edge_inset_m in from it, on the TarmacSmooth stretches;
  broken where a side road leaves (export/roadside.py side_road_mouths).
- **centre line** where the road is centre_min_width_m wide or wider (evened out over WIDTH_SMOOTH m, so it does not
  come and go with every bump of a measured edge): dashed (dash_m painted, gap_m not), solid through bends tighter than
  solid_radius_m and SOLID_EXTEND m before and after them (centre "auto"); or dashed, solid or none all along.

The lines are drawn into the terrain mesh (export/terrain_mesh.py RoadLines): ribbon columns along both sides of each
line, the road triangles between them the road_line material, IR code RoadLine (core/surfaces.py), which drives as
tarmac and which the builder draws in a paint texture ([textured] ground_look_RoadLine in its visuals.toml).
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter

from ..core.curve import arc_length
from .roadside import _half_widths, curvature, side_road_mouths
from .terrain_mesh import RoadLines

PAINTED = ("TarmacSmooth",)  # the road surfaces that get lines
WIDTH_SMOOTH = 20.0  # m along the road over which the width is evened out for the centre line
SOLID_EXTEND = 30.0  # m of solid centre line before and after a tight bend (no overtaking into it)
STYLE = {"none": 0, "dashed": 1, "solid": 2}


def plan_lines(cl: np.ndarray, hw, surface, cfg, side_roads=(), paved=None) -> RoadLines | None:
    """The painted lines per centreline vertex (cl: E, N, ...; hw: (left, right) half widths per vertex, or one array;
    surface: the road surface name per vertex, or one), or None when there are none ([road_lines] off, or no
    TarmacSmooth stretch). paved: per side whether a pavement is there: no edge line along a kerb."""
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
    if paved:
        left, right = left & ~paved["left"], right & ~paved["right"]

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
    return RoadLines(left, right, centre, cfg.width_m, cfg.edge_inset_m, cfg.dash_m, cfg.gap_m)


def summary(lines: RoadLines | None, cl: np.ndarray) -> str:
    """How much of each line is painted (m), for the build's log."""
    if lines is None:
        return "none"
    seg = np.r_[np.hypot(*np.diff(cl[:, :2], axis=0).T), 0.0]
    m = lambda k: int(round(float(seg[k].sum())))  # noqa: E731
    return (
        f"edges {m(lines.left)} m left, {m(lines.right)} m right; centre {m(lines.centre == 1)} m dashed, "
        f"{m(lines.centre == 2)} m solid"
    )
