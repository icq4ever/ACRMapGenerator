"""Road-adaptive terrain mesh, tiled, in the stage frame.

Vertices:
- Road band (|d| <= road half width + verge): rows parallel to the centreline every RIBBON_STEP m,
  at lateral offsets scaled by the local road half width, so road edges are real mesh edges.
- Along a bank (banks: steep ground or a ditch just beyond the verge): rows parallel to the centreline there too, as
  far as BANK_OFFS, so its face and crest follow the road instead of stepping along the grid.
- Elsewhere: points of a global integer grid whose spacing grows with distance from the road (ZONES).

Triangles: one 2D Delaunay triangulation of all of them (triangulate: no gaps between them), cut into tiles
afterwards, each triangle whole in the tile its centroid is in. So a tile's edge follows the triangles' sides: the mesh
is crack-free across tiles, and where the road crosses into the next tile its edges, lines and ditches run on as
anywhere else. (Tiles triangulated one by one need vertices along their shared edge, across the road too: every row
along the road had a notch there.) Material per triangle by centroid distance to the centreline: road_<surface> /
verge / terrain. The road surface can vary along the stage.
Beyond the route's band, road found as an area (side roads, junction corners, widenings: extra_road) is road too,
as far as its smooth outline (road_outline.py), whose points are vertices with the grid's and the verge's own kept
clear of it; the fine grid spacing reaches around it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np
from scipy.ndimage import binary_closing, binary_dilation, binary_erosion, binary_opening, distance_transform_edt
from scipy.spatial import Delaunay, cKDTree

from ..core.curve import arc_length, left_normals, resample
from ..core.raster import Ground
from . import bridge_gap
from .road_outline import APART, CELL, RoadOutline, fit, outside

TILE = 1024.0  # m
# (max distance from road, grid spacing m). Spacings must divide TILE (plain_cells) and the coarsest one.
ZONES = ((40.0, 1), (200.0, 4), (float("inf"), 16))
# Lighter variant for Stage IR: the ACR builder turns the collision ground into the visible mesh as well,
# with a 3 M triangle budget per stage. SS8 full: 3.15 M -> about 2.4 M.
ZONES_LIGHT = ((15.0, 1), (60.0, 2), (200.0, 4), (float("inf"), 16))
# For a stage whose terrain with ZONES_LIGHT exceeds that budget (stage_ir.TERRAIN_BUDGET): 8 m from 60 m out, about
# 9 k triangles per km there instead of 34 k. Only such a stage gets it: the others keep the finer ground.
ZONES_LONG = ((15.0, 1), (60.0, 2), (200.0, 8), (float("inf"), 16))
TRIANGLE = 32.0  # m, more than from a triangle's corner to its centre: the coarsest grid is 16 m apart
RIBBON_STEP = 1.0  # m between cross rows in the road band
ROW_APART = 0.3  # m from a row put where a kerb is lowered or ends, no even row
VERGE = 1.5  # m of verge on each side of the road
# m beyond the road edge of the rows along a bank (build_tiles, banks): from the verge's outer row as close as the
# terrain model's cells (0.5 m), wider further up
BANK_OFFS = (2.0, 2.5, 3.0, 3.6, 4.3, 5.1, 6.0)
BANK_REACH = BANK_OFFS[-1] - VERGE  # m beyond the verge
VERGE_MID = 0.6  # m beyond the road edge: the verge's middle point (ditch bottom, shoulder) unless a profile says
# a verge profile dz at or below this (m) is a ditch bottom (ditches are 0.05 m or deeper), above it a shoulder
# (SHOULDER_DZ -0.03 under guardrails)
DITCH_BELOW = -0.04
# A ditch's outer lip (the verge's outer row, VERGE m beyond the edge) held down (HeldGround, export/roadside.py
# Plan.lip_hold): the terrain model draws a low bank beside the road (a field's edge, a gentle slope) spilling towards
# it, so the ditch's outer side climbed it. Where the ground there stands up to LIP_FULL m above the road edge, the lip
# is held DITCH_RISE above the edge and the ground behind graded up to the terrain at GRADE_SLOPE (rise per m), at most
# GRADE_REACH m beyond the verge; the hold fades out to none at LIP_NONE m (a cut into a hill, as the terrain has it).
# Where a wall or rockface stands at the foot of the cut, it hides the face: the lip is held at any height, the ground
# behind as it is. Beside tarmac the lip is held at any height too (a tarmac road's ditch is dug to one shape), the slope
# behind as much steeper than GRADE_SLOPE as it takes to meet the terrain (Plan.lip_slope).
DITCH_RISE = 0.10
LIP_FULL, LIP_NONE = 1.0, 1.5
GRADE_SLOPE = 1 / 1.5
GRADE_REACH = 4.0
# m past VERGE that still count as the lip: the mesh's outer row lies on VERGE itself, where rounding and a road that
# widens put some of its points just past it (in front of a wall they jumped up to the ground behind)
LIP_EDGE = 0.05
# rows across a profiled verge, beyond the road edge: fractions of the middle point's offset om, then of the rest
# (om .. VERGE); the outer row at VERGE is the terrain
VERGE_INNER = (1 / 3, 2 / 3, 1.0)
VERGE_OUTER = (1 / 3, 2 / 3)
# with an edge strip (a gravel strip at the road's edge, `strip` m wide): the inner rows at strip / 2, strip, half way
# to om and om, so a row runs along the strip's outer side; where the strip is not 0.1 m narrower than om, a quarter
# of om apart (VERGE_INNER_STRIP) and the strip's side falls between two rows
VERGE_INNER_STRIP = (0.25, 0.5, 0.75, 1.0)
STRIP_ROOM = 0.1
ROAD_Z_SIGMA = 2.0  # m smoothing of road-band heights along the road
# The road deck's height at a point blends the planes of the centreline samples up to DECK_BLEND m further from it than
# the nearest one (weights falling off over DECK_SIGMA m). On a straight or a gentle bend that is the nearest sample's
# plane (symmetric along the road: a steady grade stays exact); on the inside of a hairpin, where many samples round the
# bend are almost as near, it is their mean, so the inner side is one smooth surface instead of steps where the nearest
# sample jumps from one to the next.
DECK_BLEND = 2.0
DECK_SIGMA = 0.7
MOUTH_OUT = 0.25  # m past the verge's outer side where road beyond it is looked for (_mouths)
BAND_REACH = 4.0  # m from the line: how far the road's area goes where only the line is known (process/surface.py: the
# band of FALLBACK_M either side, in cells of up to 1 m); on a narrow road that is past the verge, and no side road
LOWERED_BY = 0.02  # m below the pavement's back: a kerb lowered there
AT_EDGE = 0.05  # m: a point this near to a pavement's back edge is on it (the mesh's rows there, along a bend)
BEHIND_M = 6.0  # m beyond the edge: road found behind a ditch within this is not road (a bank as bright as the tarmac)
CORNER_M = 1.0  # m along the road between a lined ditch and where a mouth's road is looked for beside it
MOUTH_M = 2.0  # m along the road: a mouth at least this long, a gap in one closed up to it


class VergeProfile(NamedTuple):
    """One side's verge per centreline vertex (export/roadside.py): dz the middle point's height relative to the road
    edge (NaN = none: the plain edge -> terrain blend; <= DITCH_BELOW a ditch bottom, else a shoulder), om its
    offset beyond the edge (m), w how much of the profile applies (0..1, tapering it in at the ends of a run)."""

    dz: np.ndarray
    om: np.ndarray
    w: np.ndarray


KERB_FACE = 0.04  # m a kerb's face leans back: its foot is the road's edge
KERB_TOP = 0.16  # m beyond the edge: the back of the kerb stone, the pavement's own surface behind it
PAVED_FALL = 0.02  # rise per m of a pavement from its kerb


class PavementProfile(NamedTuple):
    """One side's pavement every so often along the road (export/roadside.py pavement_profiles), taken in a straight line
    between the places `s` (m along the centre line, increasing):
    `kerb` m the kerb stands above the road's edge, `back` m the pavement does by its own height (the kerb's where it is
    not lowered), `width` m from the edge to its back; width 0: none there."""

    s: np.ndarray
    kerb: np.ndarray
    back: np.ndarray
    width: np.ndarray
    made_of: tuple[tuple[float, float, str], ...] = ()  # (from, to, terrain mesh material) each

    def material(self, s) -> np.ndarray:
        """The terrain mesh material of the pavement nearest to s (object array): a triangle's middle can lie a little
        past its end."""
        if not self.made_of:
            return np.full(np.shape(s), "pavement", dtype=object)
        a, b, names = (np.array(v, dtype=t) for v, t in zip(zip(*self.made_of), (float, float, object)))
        s = np.asarray(s, dtype=float)[..., None]
        return names[np.maximum(np.maximum(a - s, s - b), 0.0).argmin(axis=-1)]

    def at(self, s) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(kerb, back, width) at s; all 0 where there is none."""
        s = np.asarray(s, dtype=np.float64)
        if len(self.s) == 0:
            return np.zeros(s.shape), np.zeros(s.shape), np.zeros(s.shape)
        kerb, back, width = (np.interp(s, self.s, a, left=0.0, right=0.0) for a in self[1:4])
        on = width > 0
        return np.where(on, kerb, 0.0), np.where(on, back, 0.0), width

    def height(self, s, o) -> np.ndarray:
        """m above the road's edge of the pavement's surface, o m beyond the edge (from the kerb's top on)."""
        kerb, back, width = self.at(s)
        full = np.minimum(np.maximum(width, KERB_TOP), VERGE)  # a lowered kerb's slope ends there
        f = np.clip((np.asarray(o, dtype=np.float64) - KERB_TOP) / np.maximum(full - KERB_TOP, 1e-6), 0.0, 1.0)
        return kerb + f * (back - kerb) + PAVED_FALL * np.maximum(np.asarray(o, dtype=np.float64) - KERB_TOP, 0.0)


class PavedGround:
    """The ground beside the road with the pavements on it: sample(e, n) as the raster's, every other attribute the
    ground's own. What stands beside the road stands on them (as HeldGround for the ditches). cl: (n, 3) E, N, deck height;
    hw: (left, right) m to each edge; crossfall: rise per m towards the left; pavement: (left, right) PavementProfile."""

    def __init__(self, ground: Ground, cl: np.ndarray, hw, crossfall: np.ndarray, pavement):
        self.under = ground
        s = arc_length(cl)
        self._t, self._p = resample(cl, 0.5, s)
        at = lambda a: np.interp(self._t, s, np.broadcast_to(np.asarray(a, dtype=np.float64), (len(s),)))  # noqa: E731
        self._left = left_normals(self._p)
        self._z, self._cf = at(cl[:, 2]), at(crossfall)
        self._hw = tuple(at(h) for h in hw)
        self._pavement = pavement
        self._tree = cKDTree(self._p)
        wide = max((float(p.width.max()) for p in pavement if len(p.s)), default=0.0)
        self._reach = float(max(h.max() for h in self._hw)) + wide + 0.5

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.under.bounds

    @property
    def res(self) -> float:
        return self.under.res

    def sample(self, x, y) -> np.ndarray:
        z = np.array(self.under.sample(x, y), dtype=np.float64)
        shape = z.shape
        q = np.column_stack([np.broadcast_to(x, shape).ravel(), np.broadcast_to(y, shape).ravel()])
        z = z.ravel()
        d, j = self._tree.query(q, distance_upper_bound=self._reach)
        k = np.flatnonzero(np.isfinite(d))
        if not len(k):
            return z.reshape(shape)
        q, j = q[k], j[k]
        rel, left = q - self._p[j], self._left[j]
        lat = (rel * left).sum(axis=1)
        along = rel[:, 0] * left[:, 1] - rel[:, 1] * left[:, 0]
        beside = np.abs(along) <= 0.5  # not past the line's ends
        for on, h, sign, prof in ((lat >= 0, self._hw[0], 1.0, self._pavement[0]),
                                  (lat < 0, self._hw[1], -1.0, self._pavement[1])):  # fmt: skip
            i = np.flatnonzero(on & beside)
            s = self._t[j[i]] + along[i]
            half = np.interp(s, self._t, h)
            o = np.abs(lat[i]) - half
            inside = (o >= -AT_EDGE) & (o <= prof.at(s)[2] + AT_EDGE)
            inside &= prof.at(s)[2] > 0
            i, o, s, half = i[inside], np.maximum(o[inside], 0.0), s[inside], half[inside]
            edge = np.interp(s, self._t, self._z) + np.interp(s, self._t, self._cf) * sign * half
            z[k[i]] = edge + prof.height(s, o)
        return z.reshape(shape)


def _ease(t):
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(t, 0.0, 1.0))


def verge_height(o, ze, zt, dz, om=VERGE_MID, w=1.0):
    """Height across the verge, o m beyond the road edge (0..VERGE), from the road edge height ze to the terrain zt.

    dz is the verge's middle point (om m out) relative to the edge: NaN = none (a straight line edge -> terrain);
    <= DITCH_BELOW a ditch bottom (never above that straight line, so a deeper real ditch stays), reached on cosine
    curves from the edge and up to the terrain, so the ditch leaves the road gently and its bottom is rounded; else a
    shoulder at exactly that height (straight lines). w blends the profile over the straight line (0 = none).
    """
    o, ze, zt, dz, om, w = np.broadcast_arrays(*(np.asarray(a, dtype=np.float64) for a in (o, ze, zt, dz, om, w)))
    line = ze + (o / VERGE) * (zt - ze)
    straight = ze + (om / VERGE) * (zt - ze)
    ditch = dz <= DITCH_BELOW
    zm = np.where(np.isnan(dz), straight, np.where(ditch, np.minimum(ze + dz, straight), ze + dz))
    ti, to = o / om, (o - om) / (VERGE - om)
    inner = ze + (zm - ze) * np.where(ditch, _ease(ti), np.clip(ti, 0.0, 1.0))
    outer = zm + (zt - zm) * np.where(ditch, _ease(to), np.clip(to, 0.0, 1.0))
    prof = np.where(o < om, inner, outer)
    w = np.where(np.isnan(dz), 0.0, np.clip(w, 0.0, 1.0))
    return line + w * (prof - line)


def lip_cap(o, ze, hold, grade, slope=GRADE_SLOPE):
    """How far down the ground o m beyond the road edge (edge height ze) goes where a ditch's lip is held (HeldGround):
    (the most it may stand at, how much of the way down to it: 0..1). Within the verge the lip, DITCH_RISE above the
    edge; beyond it the graded slope (`slope`, rise per m) as far as GRADE_REACH, where `grade` says so."""
    o, ze, hold, grade, slope = np.broadcast_arrays(
        *(np.asarray(a, dtype=np.float64) for a in (o, ze, hold, grade, slope))
    )
    cap = ze + DITCH_RISE + np.maximum(o - VERGE, 0.0) * slope
    k = np.where(o <= VERGE + LIP_EDGE, 1.0, np.where(o <= VERGE + GRADE_REACH, grade, 0.0))
    return cap, np.where(o >= 0.0, np.clip(hold, 0.0, 1.0) * k, 0.0)


class HeldGround:
    """The terrain model with the ditches' lips held down (lip_cap; the hold and grading per centreline sample from
    export/roadside.py Plan.lip_hold): sample(e, n) as the raster's, every other attribute the raster's own. The terrain
    mesh, the roadside objects and the scenery all take the ground beside the road from here, so they agree.

    cl: (n, 3) E, N, deck height per sample; hw: (left, right) m to each edge; crossfall: rise per m towards the left;
    hold, grade: (left, right) 0..1 per sample, interpolated along the road between them; slope: (left, right) the graded
    slope (rise per m) per sample (Plan.lip_slope), or None: GRADE_SLOPE."""

    def __init__(self, dtm: Ground, cl: np.ndarray, hw, crossfall: np.ndarray, hold, grade, slope=None):
        self.raw = dtm  # the terrain model as it is
        s = arc_length(cl)
        t, self._p = resample(cl, 0.5, s)
        at = lambda a: np.interp(t, s, np.broadcast_to(np.asarray(a, dtype=np.float64), (len(s),)))  # noqa: E731
        self._left = left_normals(self._p)  # (E, N): left of travel
        self._z, self._cf = at(cl[:, 2]), at(crossfall)
        self._hw = tuple(at(h) for h in hw)
        self._hold, self._grade = tuple(at(h) for h in hold), tuple(at(g) for g in grade)
        self._slope = tuple(at(v) for v in (slope or (GRADE_SLOPE, GRADE_SLOPE)))
        self._tree = cKDTree(self._p)
        self._reach = float(max(h.max() for h in self._hw)) + VERGE + GRADE_REACH
        self.held = bool(any(h.any() for h in self._hold))

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.raw.bounds

    @property
    def res(self) -> float:
        return self.raw.res

    def sample(self, x, y) -> np.ndarray:
        z = self.raw.sample(x, y)
        if not self.held:
            return z
        shape = np.shape(z)
        q = np.column_stack([np.broadcast_to(x, shape).ravel(), np.broadcast_to(y, shape).ravel()])
        z = np.array(z, dtype=np.float64).ravel()
        d, j = self._tree.query(q, distance_upper_bound=self._reach)
        k = np.isfinite(d) & ~np.isnan(z)
        if k.any():
            q, j, zk = q[k], j[k], z[k]
            lat = ((q - self._p[j]) * self._left[j]).sum(axis=1)  # m left of the line
            on_left = lat >= 0
            h = np.where(on_left, self._hw[0][j], self._hw[1][j])
            ze = self._z[j] + self._cf[j] * np.where(on_left, h, -h)
            cap, f = lip_cap(
                np.abs(lat) - h,
                ze,
                np.where(on_left, self._hold[0][j], self._hold[1][j]),
                np.where(on_left, self._grade[0][j], self._grade[1][j]),
                np.where(on_left, self._slope[0][j], self._slope[1][j]),
            )
            z[k] = zk - f * np.maximum(zk - cap, 0.0)
        return z.reshape(shape)


def verge_offsets(om, strip=None) -> np.ndarray:
    """(n, k) offsets beyond the road edge of a profiled verge's rows, outermost (VERGE) first, edge excluded. strip:
    the edge strip's width per row (None: no strip), a row along its outer side where there is room."""
    om = np.asarray(om, dtype=np.float64)[:, None]
    outer = om + (VERGE - om) * np.array(VERGE_OUTER)
    if strip is None:
        inner = om * np.array(VERGE_INNER)
    else:
        w = np.asarray(strip, dtype=np.float64)[:, None]
        inner = np.where(w < om - STRIP_ROOM, np.hstack([w / 2, w, (w + om) / 2, om]), om * np.array(VERGE_INNER_STRIP))
    return np.hstack([np.full_like(om, VERGE), outer[:, ::-1], inner[:, ::-1]])


def _paved_offsets(offs: np.ndarray, width: np.ndarray, whole: np.ndarray) -> np.ndarray:
    """A verge's offsets (rows, k: outermost first) with those of a pavement in the rows that have one (width > 0): the
    kerb's face and top, the pavement as far as its back or the verge's outer row; whole: the rows that go as far as its
    back even past the verge."""
    k = offs.shape[1]
    on = width > 0
    back = np.where(width >= VERGE, VERGE, np.minimum(width, VERGE - 0.1))
    out = offs.copy()
    n = k - 2  # columns down to the kerb's top; the outermost is the pavement's back where it is that wide
    inward = np.arange(n - 1, -1, -1)
    share = np.where((width >= VERGE)[:, None], inward / n, inward / max(n - 1, 1))
    back = np.where(whole, np.maximum(back, width), back)
    out[on, 0] = np.maximum(out[on, 0], back[on])
    out[on, 1 : k - 1] = (KERB_TOP + (back[:, None] - KERB_TOP) * share)[on]
    out[on, k - 1] = KERB_FACE
    return out


@dataclass
class RoadLines:
    """The painted lines per centreline vertex (export/road_lines.py): an edge line on the left / right (bool), the
    centre line (0 none, 1 dashed, 2 solid); every line `width` m wide, the edge lines `inset` m in from the edge, a
    dashed line `dash` m painted then `gap` m not, along the road."""

    left: np.ndarray
    right: np.ndarray
    centre: np.ndarray
    width: float = 0.12
    inset: float = 0.15
    dash: float = 3.0
    gap: float = 9.0


@dataclass
class Frame:
    """Stage frame: X = E - ox, Y = -(N - oy), Z = H. ox, oy are integers so grids align."""

    ox: float
    oy: float

    def to_stage(self, e: np.ndarray, n: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return e - self.ox, -(n - self.oy)

    def to_proj(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return x + self.ox, self.oy - y


@dataclass
class Tile:
    ix: int
    iy: int
    positions: np.ndarray  # (n, 3) stage frame
    normals: np.ndarray  # (n, 3) stage frame
    materials: dict[str, np.ndarray]  # name -> (m, 3) triangle indices


def nearest_vertex(s: np.ndarray, t: np.ndarray) -> np.ndarray:
    """For distances t along a line whose vertices are at s (increasing): the index of the nearest vertex (the one
    before on a tie). A value per vertex (surface, verge profile, verge look) is taken there: halfway between two
    vertices it changes, not at the first vertex past it."""
    k = np.clip(np.searchsorted(s, t), 1, len(s) - 1)
    return np.where(t - s[k - 1] <= s[k] - t, k - 1, k)


def _spacing(d: np.ndarray, zones=ZONES) -> np.ndarray:
    sp = np.full(d.shape, zones[-1][1], dtype=np.int64)
    for dmax, s in reversed(zones[:-1]):
        sp[d < dmax] = s
    return sp


def triangulate(xy: np.ndarray) -> np.ndarray:
    """Delaunay triangles (m, 3) of points in the stage frame (X east, Y south), counter-clockwise from above.

    Never with qhull's joggle (QJ): it moves the points at random, further on every retry, so in a big tile the points
    across a road row (on one line) come out in another order: triangles overlap, points are left out, and the mesh has
    see-through gaps, steps between triangles no longer joined (Perafort SS7: up to 2.3 m)."""
    tri = Delaunay(xy, qhull_options="Qbb Qc Qz Q12").simplices
    a, b, c = xy[tri[:, 0]], xy[tri[:, 1]], xy[tri[:, 2]]
    # (E, N) = (X, -Y)
    cross = (b[:, 0] - a[:, 0]) * (-(c[:, 1] - a[:, 1])) - (-(b[:, 1] - a[:, 1])) * (c[:, 0] - a[:, 0])
    tri[cross < 0] = tri[cross < 0][:, [0, 2, 1]]
    return tri[np.abs(cross) > 1e-9]


def plain_cells(keep: np.ndarray, other: np.ndarray, spacings) -> list[tuple[np.ndarray, np.ndarray, int]]:
    """The grid's plain squares, which need no triangulation: (rows, columns, spacing) of their first corners. keep: the
    grid points kept (rows, columns: 1 m apart, the first on every spacing's grid); other: the 1 m cells with any other
    point of the mesh. A square is plain where its corners are kept and neither it nor the eight round it (as large)
    hold another point: the circle over any of its sides is then empty, so its sides are in the Delaunay triangulation
    of the other points too, and two triangles fill it without a gap."""
    total = lambda a: np.pad(a.astype(np.int32).cumsum(axis=0).cumsum(axis=1), ((1, 0), (1, 0)))  # noqa: E731
    n_keep, n_other = total(keep), total(other)
    out = []
    for sp in spacings:
        corner = keep[::sp, ::sp]
        if min(corner.shape) < 4:
            continue
        i, j = (np.arange(n - 1) * sp for n in corner.shape)
        count = lambda a, k: a[i + k][:, j + k] - a[i][:, j + k] - a[i + k][:, j] + a[i][:, j]  # noqa: B023, E731
        plain = corner[:-1, :-1] & corner[1:, :-1] & corner[:-1, 1:] & corner[1:, 1:]
        plain &= (count(n_keep, sp + 1) == 4) & (count(n_other, sp) == 0)
        a, b = np.nonzero(binary_erosion(plain, np.ones((3, 3))))
        out.append((a * sp, b * sp, sp))
    return out


def least_triangles(points: np.ndarray, holes: np.ndarray, line: cKDTree, reach: float) -> int:
    """At least how many triangles of build_tiles' mesh have their centre within `reach` m of the line, told from the
    mesh's points alone ((n, 2); holes: those left out for want of a height). All the triangles round a point TRIANGLE m
    inside that area are in it, and an area of triangles has more than twice as many as it has points inside (Euler).
    0, nothing told, with a hole near the line: the triangles across it are larger than that."""
    if len(holes) and np.isfinite(line.query(holes, distance_upper_bound=reach + TRIANGLE)[0]).any():
        return 0
    inner = ((points > points.min(axis=0) + TRIANGLE) & (points < points.max(axis=0) - TRIANGLE)).all(axis=1)
    near = line.query(points[inner], distance_upper_bound=reach - TRIANGLE, workers=-1)[0]
    return 2 * int(np.isfinite(near).sum())


def triangulate_grid(xy: np.ndarray, n_grid: int, cells: np.ndarray) -> np.ndarray:
    """triangulate() of points whose first n_grid are the global grid's (whole metres); cells: (k, 3) x, y, spacing of
    the plain squares (plain_cells). Those are two triangles each, and only the points round them go to qhull: half the
    time and memory on a long stage, whose grid is mostly such squares."""
    if len(cells) == 0:
        return triangulate(xy)
    lo, hi = xy[:n_grid].min(axis=0).astype(np.int64), xy[:n_grid].max(axis=0).astype(np.int64)
    key = lambda p: (p[:, 1] - lo[1]) * (hi[0] - lo[0] + 1) + p[:, 0] - lo[0]  # noqa: E731
    grid = key(xy[:n_grid].astype(np.int64))
    order = np.argsort(grid)
    x, y, sp = cells.T
    at = [np.column_stack([x + a * sp, y + b * sp]) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))]
    nw, ne, se, sw = (order[np.searchsorted(grid, key(p), sorter=order)] for p in at)
    fill = np.vstack([np.column_stack([nw, sw, se]), np.column_stack([nw, se, ne])])
    inside = np.bincount(np.concatenate([nw, ne, se, sw]), minlength=len(xy)) == 4  # a corner of four: none round it
    rest = np.flatnonzero(~inside)
    tri = rest[triangulate(xy[rest])]
    cen = xy[tri].mean(axis=1)
    for k in np.unique(sp):  # what qhull drew across the squares
        in_cell = np.isin(key((cen // k * k).astype(np.int64)), key(at[0][sp == k]))
        tri, cen = tri[~in_cell], cen[~in_cell]
    return np.vstack([tri, fill])


def _rows_at(st: np.ndarray, places: np.ndarray) -> np.ndarray:
    """The ribbon's rows with one at each of the places too; an even row nearer to one than ROW_APART gives way."""
    places = places[(places > st[0]) & (places < st[-1])]
    if not len(places):
        return st
    places = np.unique(np.round(places, 3))
    places = places[np.r_[True, np.diff(places) >= 0.0495]]  # SHARP_M, as rounded
    i = np.clip(np.searchsorted(places, st), 1, max(len(places) - 1, 1))
    near = np.minimum(np.abs(st - places[i - 1]), np.abs(st - places[np.minimum(i, len(places) - 1)]))
    near[[0, -1]] = np.inf
    return np.sort(np.r_[st[near >= ROW_APART], places])


def _rows_along(st: np.ndarray, moved: np.ndarray) -> np.ndarray:
    """The rows with more between two where the kerb moves sideways by `moved` m (one per pair of rows): the
    triangulation joins the nearest points, so a kerb that moves by its face's width from a row to the next is a saw."""
    parts = np.maximum(np.ceil(moved / (0.6 * KERB_FACE) - 1e-6), 1).astype(int)
    if parts.max(initial=1) == 1:
        return st
    k = np.repeat(np.arange(len(parts)), parts)
    part = np.arange(len(k)) - np.repeat(np.cumsum(parts) - parts, parts)
    return np.r_[st[k] + (st[k + 1] - st[k]) * part / parts[k], st[-1]]


def _smooth_rows(z: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing along axis 0 (along the road) with edge padding, NaN-safe."""
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    zz = np.where(np.isnan(z), 0.0, z)
    w = (~np.isnan(z)).astype(float)
    pad = lambda a: np.pad(a, [(r, r), (0, 0)], mode="edge")  # noqa: E731
    num = np.column_stack([np.convolve(pad(zz)[:, j], k, "valid") for j in range(z.shape[1])])
    den = np.column_stack([np.convolve(pad(w)[:, j], k, "valid") for j in range(z.shape[1])])
    return np.where(den > 0, num / np.maximum(den, 1e-9), np.nan)


def _mouths(extra_road, cl: np.ndarray, out: np.ndarray, half: np.ndarray) -> np.ndarray:
    """Per dense centreline sample: the road surface that crosses the verge on one side (out: unit vectors to it), or
    None. Road crosses it where the road area goes on past its outer side (a side road's mouth, a widening) along
    MOUTH_M at least; where it only frays into the verge (the area's 0.5 m cells along the tarmac's edge), or is the band
    drawn along the line for want of better (BAND_REACH), the verge is verge, not scattered triangles of tarmac in the
    ditch."""
    p = cl + out * (np.maximum(half + VERGE, BAND_REACH) + MOUTH_OUT)[:, None]
    name = extra_road(p[:, 0], p[:, 1])
    on = name != None  # noqa: E711 (object array)
    n = 2 * int(round(MOUTH_M / 2 / 0.5)) + 1
    open_ = binary_opening(np.pad(binary_closing(np.pad(on, n), np.ones(n))[n:-n], n, mode="edge"), np.ones(n))[n:-n]
    if not open_.any():
        return np.full(len(cl), None, dtype=object)
    # a short gap closed takes the nearest sample's surface
    k = distance_transform_edt(~on, return_distances=False, return_indices=True)[0]
    return np.where(open_, name[k], None)


def build_tiles(
    ground: Ground,
    frame: Frame,
    centre_xy: np.ndarray,
    half_width: np.ndarray | float,
    surface: str | np.ndarray,  # one surface name, or one per centreline vertex (mixed stages)
    z_corr: np.ndarray | None = None,
    road_z: np.ndarray | None = None,
    crossfall: np.ndarray | None = None,
    verbose: bool = True,
    zones=ZONES,
    extra_road=None,
    verge_mid: tuple[VergeProfile, VergeProfile] | None = None,
    verge_look: tuple[np.ndarray, np.ndarray] | None = None,
    verge_open: tuple[np.ndarray, np.ndarray] | None = None,
    edge_strip: tuple[np.ndarray, np.ndarray] | None = None,
    road_lines: RoadLines | None = None,
    banks: tuple[np.ndarray, np.ndarray] | None = None,
    pavement: tuple[PavementProfile, PavementProfile] | None = None,
    bridges: list[tuple[float, float]] | None = None,
    coarser=None,
    too_many=None,
) -> list[Tile]:
    """centre_xy: centreline in the stage frame (X, Y). half_width: road half width per centreline
    vertex (or one value), or (left, right): m from the line to each edge, left and right of travel. Per-centreline-
    vertex road profile:

    road_z: road centre height; crossfall: rise per metre towards the left of travel. Together they
    define a planar road deck; vertices within the road width get exactly that height, which keeps
    the surface flat where the DTM edge is cut slope or drop-off. Without them the DTM is used.
    z_corr: road height minus DTM at the centre (bridge fill), added to verge vertices at the same
    distance along the road so verges follow bridges too.
    extra_road: (x, y) in the stage frame -> the road surface name there, or None (not road): road beyond the
    route's band (process/surface.py), taken within its smooth outline (road_outline.py). Its triangles get road_<name>;
    the grid is as fine around it as by the route.
    verge_mid: (left, right) VergeProfile per centreline vertex (see verge_height): ditches and shoulders
    (export/roadside.py), drawn with VERGE_INNER / VERGE_OUTER rows across the verge. None: the verge is a straight
    blend as before.
    verge_look: (left, right) per centreline vertex: the verge's own material there (e.g. ditch_concrete along a lined
    ditch: export/roadside.py Plan.verge_look) or None (verge). Road found as an area (extra_road) does not cross a
    verge with a look of its own, nor is it road behind one (BEHIND_M).
    verge_open: (left, right) bool per centreline vertex: the side roads' mouths, where it does. None: nowhere.
    edge_strip: (left, right) per centreline vertex: the width (m) of the strip at the road's edge whose verge
    triangles are verge_edge (a gravel strip), a ribbon row along its outer side; a lined ditch's own material wins.
    None: no strip.
    road_lines: the painted lines (RoadLines): ribbon columns along their sides, their road triangles road_line.
    banks: (left, right) bool per centreline vertex: rows along the road beyond the verge there (BANK_OFFS) in place of
    the grid (export/banks.py bank_rows). None: the grid begins at the verge.
    pavement: (left, right) PavementProfile: a kerb at the road's edge (KERB_FACE, KERB_TOP: material kerb) and the
    pavement behind it (pavement), the ribbon's rows at each of the profile's own places, so a lowered kerb starts and
    ends where it says. `ground` has it too (PavedGround). Road found as an area ends at it. None: nowhere.
    bridges: (from, to) m along the line of the bridged spans: open below where the ground is far enough down, the
    road's band there a deck (bridge) with level verges (bridge_gap.py). None: the ground comes up to the road.
    coarser: the zones taken instead of `zones` when too_many(points, holes) says so, before anything is triangulated:
    the mesh's points and those left out for want of a height, (n, 2) in the stage frame. The same distances as `zones`,
    each spacing a multiple of the one there, so that its grid is part of the other. None: always `zones`.
    """
    # Dense centreline for distances
    s = arc_length(centre_xy)
    t, cl = resample(centre_xy, 0.5, s)
    tree = cKDTree(cl)
    if isinstance(half_width, tuple):
        hl, hr = (np.broadcast_to(np.asarray(h, dtype=np.float64), (len(s),)) for h in half_width)
    else:
        hl = hr = np.broadcast_to(np.asarray(half_width, dtype=np.float64), (len(s),))
    hl_d, hr_d = np.interp(t, s, hl), np.interp(t, s, hr)  # per dense centreline sample
    band_max = float(np.maximum(hl_d, hr_d).max() + VERGE)
    surf = np.broadcast_to(np.asarray(surface, dtype=object), (len(s),))
    surf_d = surf[nearest_vertex(s, t)]  # per dense sample
    zc = np.zeros(len(s)) if z_corr is None else np.asarray(z_corr, dtype=np.float64)
    cl_left = left_normals(cl, y_south=True)
    deck = road_z is not None
    look_d = shut_d = None  # the verge's own material per dense centreline sample (left, right), nearest vertex
    if verge_look is not None:
        k_d = nearest_vertex(s, t)
        look_d = tuple(np.asarray(v, dtype=object)[k_d] for v in verge_look)
        # where it has one and no side road's mouth: no road there
        mouths = (False, False) if verge_open is None else (np.asarray(v, dtype=bool)[k_d] for v in verge_open)
        shut_d = tuple((v != None) & ~np.asarray(m) for v, m in zip(look_d, mouths))  # noqa: E711 (object array)
    strip_d = None  # the edge strip's width per dense centreline sample (left, right)
    if edge_strip is not None:
        strip_d = tuple(np.interp(t, s, np.broadcast_to(np.asarray(v, dtype=float), (len(s),))) for v in edge_strip)
    behind_d = (np.full(len(t), BEHIND_M),) * 2  # m beyond the edge without road found, where shut_d says so
    paved_d = None  # the pavement's width per dense centreline sample (left, right), 0 for none
    if pavement is not None:
        kerb_d, back_d, paved_d = zip(*(p.at(t) for p in pavement))
        # across a lowered kerb: a drive or a service road, which goes on behind the pavement
        behind_d = tuple(np.where(b - k > LOWERED_BY, w, BEHIND_M) for k, b, w in zip(kerb_d, back_d, paved_d))
        if shut_d is None:
            shut_d = (np.zeros(len(t), dtype=bool), np.zeros(len(t), dtype=bool))
        shut_d = tuple(a | (w > 0) for a, w in zip(shut_d, paved_d))
    paint_d = None  # the painted lines per dense centreline sample (left, right, centre), nearest vertex
    if road_lines is not None:
        k_d = nearest_vertex(s, t)
        paint_d = tuple(np.asarray(v)[k_d] for v in (road_lines.left, road_lines.right, road_lines.centre))
    if deck:
        cl_rz = np.interp(t, s, np.asarray(road_z, dtype=np.float64))
        cl_cf = np.interp(t, s, np.zeros(len(s)) if crossfall is None else np.asarray(crossfall, dtype=np.float64))

    def deck_height(p: np.ndarray, j: np.ndarray) -> np.ndarray:
        """Road deck height at points p (n, 2) whose nearest dense centreline index is j: the planes of the samples
        about as near as j blended (DECK_BLEND)."""
        if len(p) == 0:
            return np.zeros(0)
        d0 = np.hypot(*(p - cl[j]).T)
        near = tree.query_ball_point(p, d0 + DECK_BLEND)
        cnt = np.fromiter((len(x) for x in near), dtype=np.int64, count=len(near))
        k = np.fromiter((i for x in near for i in x), dtype=np.int64, count=int(cnt.sum()))
        q = np.repeat(np.arange(len(p)), cnt)
        rel = p[q] - cl[k]
        w = np.exp(-(((np.hypot(*rel.T) - d0[q]) / DECK_SIGMA) ** 2))
        z = cl_rz[k] + cl_cf[k] * (rel * cl_left[k]).sum(axis=1)
        num, den = np.bincount(q, w * z, len(p)), np.bincount(q, w, len(p))
        own = cl_rz[j] + cl_cf[j] * ((p - cl[j]) * cl_left[j]).sum(axis=1)  # (a point with no sample in reach)
        return np.where(den > 0, num / np.maximum(den, 1e-12), own)

    def half_at(p: np.ndarray, j: np.ndarray) -> np.ndarray:
        """The road's half width on the side of points p (n, 2) whose nearest dense centreline index is j."""
        return np.where(((p - cl[j]) * cl_left[j]).sum(axis=1) >= 0, hl_d[j], hr_d[j])

    bank_d = None  # m beyond the verge the bank rows reach, per dense centreline sample (left, right), nearest vertex
    if banks is None and paved_d is not None:
        banks = (np.zeros(len(s), dtype=bool), np.zeros(len(s), dtype=bool))
    if banks is not None:
        k_d = nearest_vertex(s, t)
        bank_d = tuple(BANK_REACH * np.asarray(b, dtype=bool)[k_d] for b in banks)
        if paved_d is not None:  # rows as far as a wide pavement goes
            bank_d = tuple(np.maximum(b, BANK_REACH * (w > VERGE)) for b, w in zip(bank_d, paved_d))
        band_max += BANK_REACH

    mouth_d = None  # the road surface across the verge per dense sample (left, right), or None: verge there
    if extra_road is not None:
        mouth_d = tuple(_mouths(extra_road, cl, cl_left * sign, h) for sign, h in ((1.0, hl_d), (-1.0, hr_d)))
        if shut_d is not None:
            # a lined ditch keeps its end: the outline's round corner there lies in the mouth
            wide = np.ones(2 * int(round(CORNER_M / 0.5)) + 1, dtype=bool)
            mouth_d = tuple(np.where(binary_dilation(shut, wide), None, m) for shut, m in zip(shut_d, mouth_d))

    def past_end(p: np.ndarray, j: np.ndarray) -> np.ndarray:
        """Whether points p whose nearest dense index is j lie ahead of or behind the line: the road goes on there
        without a verge or ditch of its own."""
        ahead = lambda a, b: ((p - cl[a]) * (cl[a] - cl[b])).sum(axis=1) > 0  # noqa: E731
        return ((j == 0) & ahead(0, 1)) | ((j == len(cl) - 1) & ahead(-1, -2))

    def cover(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """How much of the cells at points is the route's road (0..1), and the surface of those that are road found as an
        area beyond it, None elsewhere (extra_road, by the rules for verges, ditches and the line's band)."""
        p = np.column_stack([x.ravel(), y.ravel()])
        ex = extra_road(p[:, 0], p[:, 1])
        d, j = tree.query(p, distance_upper_bound=band_max + BEHIND_M + BAND_REACH, workers=-1)
        k = np.isfinite(d)  # by the route
        d, j = d[k], j[k]
        left = ((p[k] - cl[j]) * cl_left[j]).sum(axis=1) >= 0
        h = np.where(left, hl_d[j], hr_d[j])
        mouth = np.where(left, mouth_d[0][j], mouth_d[1][j])
        by = ex[k]
        on = ~past_end(p[k], j)  # beside the line, not past its ends
        if shut_d is not None:  # nor behind a ditch, as far as the road's own area was looked for
            behind = np.where(left, behind_d[0][j], behind_d[1][j])
            by[on & (d < h + behind) & np.where(left, shut_d[0][j], shut_d[1][j])] = None
        by[on & (d < BAND_REACH) & (mouth == None)] = None  # noqa: E711 (past a narrow road's verge: its band, or a mouth)
        verge = on & (d < h + VERGE)  # road all the way across it or not at all
        by[verge] = mouth[verge]
        by[d < h] = None
        ex[k] = by
        route = np.zeros(len(p))
        route[k] = np.clip((h - d) / CELL + 0.5, 0.0, 1.0)
        return route.reshape(x.shape), ex.reshape(x.shape)

    def beyond(p: np.ndarray) -> np.ndarray:
        """m beyond the road's edge (below 0: on it); beside the road past the line's ends, m from the corner there."""
        d, j = tree.query(p)
        o = d - half_at(p, j)
        k = np.flatnonzero(past_end(p, j))
        side = np.abs(((p[k] - cl[j[k]]) * cl_left[j[k]]).sum(axis=1)) - (d[k] - o[k])  # m beyond the edge's own line
        k, side = k[side > 0], side[side > 0]
        o[k] = np.hypot(np.sqrt(np.maximum(d[k] ** 2 - (side + d[k] - o[k]) ** 2, 0.0)), side)
        return o

    def bank_at(p: np.ndarray, j: np.ndarray) -> np.ndarray:
        """How far beyond the verge the bank rows reach on the side of points p whose nearest dense index is j."""
        if bank_d is None:
            return np.zeros(len(p))
        return np.where(((p - cl[j]) * cl_left[j]).sum(axis=1) >= 0, bank_d[0][j], bank_d[1][j])

    def height(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        e, n = frame.to_proj(x, y)
        return ground.sample(e, n)

    # Mesh extent: DTM bounds shrunk by a cell, snapped inward to the coarsest grid
    west, south, east, north = ground.bounds
    e0, e1 = west + ground.res, east - ground.res
    n1, n0 = north - ground.res, south + ground.res
    (x_lo, x_hi), (y_hi, y_lo) = frame.to_stage(np.array([e0, e1]), np.array([n0, n1]))
    g = zones[-1][1]
    margin = int(zones[-2][0])  # m of context around a tile for the distance field
    x_lo, y_lo = np.ceil(x_lo / g) * g, np.ceil(y_lo / g) * g
    x_hi, y_hi = np.floor(x_hi / g) * g, np.floor(y_hi / g) * g

    # Road ribbon (global), then filtered where rows from both sides of a hairpin overlap
    even, rxy = resample(centre_xy, RIBBON_STEP, s)
    nrm = -left_normals(rxy, y_south=True)
    st = even
    if pavement is not None:
        st = _rows_at(even, np.concatenate([p.s for p in pavement]))
        for _ in range(3):  # a kerb may move in a part only of what is between two rows
            moved = np.zeros(len(st) - 1)
            for h, p in zip((hl, hr), pavement):
                on = p.at(st)[2] > 0
                moved = np.maximum(moved, np.abs(np.diff(np.interp(st, s, h))) * (on[1:] | on[:-1]))
            st = _rows_along(st, moved)
        rxy, nrm = (np.column_stack([np.interp(st, even, a[:, i]) for i in (0, 1)]) for a in (rxy, nrm))
        nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
    on_bridge = np.zeros(len(st), dtype=bool)
    for a, b in bridges or ():
        on_bridge |= (st >= a) & (st <= b)
    # nrm is the right of travel in the stage frame (Y south): negative offsets are on the left
    hl_st, hr_st = np.interp(st, s, hl)[:, None], np.interp(st, s, hr)[:, None]
    # the road's columns across it, offsets from the line (left negative): its edges, halves and the line; with
    # painted lines also both sides of each line (the centre one in the road's middle)
    if road_lines is None:
        road_offs = np.hstack([-hl_st, -0.5 * hl_st, 0.0 * hl_st, 0.5 * hr_st, hr_st])
    else:
        i0, lw, mid = road_lines.inset, road_lines.width, (hr_st - hl_st) / 2
        road_offs = np.sort(
            np.hstack([-hl_st, -hl_st + i0, -hl_st + i0 + lw, -0.5 * hl_st, mid - lw / 2, mid + lw / 2, 0.5 * hr_st,
                       hr_st - i0 - lw, hr_st - i0, hr_st]),
            axis=1,
        )  # fmt: skip
    n_road = road_offs.shape[1]
    strip_st = None if edge_strip is None else [np.interp(st, s, np.broadcast_to(v, (len(s),))) for v in edge_strip]
    profiles = verge_mid
    if verge_mid is None and (
        strip_st is not None or pavement is not None
    ):  # the plain verge (a straight blend), with the strip's row
        nan, mid0 = np.full(len(s), np.nan), np.full(len(s), VERGE_MID)
        profiles = (VergeProfile(nan, mid0, np.zeros(len(s))), VergeProfile(nan, mid0, np.zeros(len(s))))
        if pavement is not None:  # a pavement takes the rows of a ditch's curves
            verge_mid = profiles
    if profiles is None:
        side_offs = [np.full((len(st), 1), VERGE)] * 2
    elif verge_mid is None:
        side_offs = [np.column_stack([np.full(len(st), VERGE), w]) for w in strip_st]
    else:  # rows across each verge (a ditch's curves, a shoulder), at the profile's own middle offset
        k_row = nearest_vertex(s, st)
        side_offs = [  # (rows, k) each
            verge_offsets(np.asarray(v.om, dtype=float)[k_row], None if strip_st is None else strip_st[i])
            for i, v in enumerate(verge_mid)
        ]
    if pavement is not None:
        side_offs = [_paved_offsets(o, p.at(st)[2], on_bridge) for o, p in zip(side_offs, pavement)]
    if profiles is not None:
        k_row = nearest_vertex(s, st)
    n_side = side_offs[0].shape[1]
    verge = np.hstack([-side_offs[0], np.zeros((len(st), n_road)), side_offs[1][:, ::-1]])
    # (n_rows, cols): offsets across the road: left verge (outermost first), the road's columns, right verge
    offs = np.hstack([-hl_st - side_offs[0], road_offs, hr_st + side_offs[1][:, ::-1]])
    road_col = np.r_[np.zeros(n_side, bool), np.ones(n_road, bool), np.zeros(n_side, bool)]
    px = rxy[:, 0:1] + nrm[:, 0:1] * offs
    py = rxy[:, 1:2] + nrm[:, 1:2] * offs
    pz = height(px, py) + np.interp(st, s, zc)[:, None]
    if len(st) == len(even):
        pz = _smooth_rows(pz, ROAD_Z_SIGMA / RIBBON_STEP)
    else:  # evened out over even rows
        by_row = lambda a, x, y: np.column_stack([np.interp(x, y, a[:, i]) for i in range(a.shape[1])])  # noqa: E731
        pz = by_row(_smooth_rows(by_row(pz, even, st), ROAD_Z_SIGMA / RIBBON_STEP), st, even)
    rib = np.column_stack([px.ravel(), py.ravel(), pz.ravel()])
    nc = offs.shape[1]
    dist_rib, j_rib = tree.query(rib[:, :2])
    if deck:  # road rows (not verges) sit exactly on the planar deck
        on_road = np.tile(road_col, len(rxy))
        rib[on_road, 2] = deck_height(rib[on_road, :2], j_rib[on_road])
    if profiles is not None:  # verge rows from the edge (deck) and the outer verge row (terrain)
        z2 = rib[:, 2].reshape(len(rxy), nc)
        for v, cols, c_edge, c_out in (
            (profiles[0], range(1, n_side), n_side, 0),
            (profiles[1], range(nc - n_side, nc - 1), nc - n_side - 1, nc - 1),
        ):
            dz, om, w = (np.asarray(a, dtype=float)[k_row] for a in v)
            for c in cols:
                z2[:, c] = verge_height(np.abs(verge[:, c]), z2[:, c_edge], z2[:, c_out], dz, om, w)
        if pavement is not None:
            for p, cols, c_edge in (
                (pavement[0], range(n_side), n_side),
                (pavement[1], range(nc - n_side, nc), nc - n_side - 1),
            ):
                wide = p.at(st)[2]
                for c in cols:
                    o = np.abs(verge[:, c])
                    k = (wide > 0) & (o <= wide + 1e-6)
                    z2[k, c] = z2[k, c_edge] + p.height(st[k], o[k])
        rib[:, 2] = z2.ravel()
    gap = None  # rows of the band that are a bridge's deck
    if bridges:
        bare = ground.under if isinstance(ground, PavedGround) else ground  # a deck's pavement is not ground
        under = bare.sample(*frame.to_proj(px, py))
        z2 = rib[:, 2].reshape(len(rxy), nc)
        gap = bridge_gap.open_rows(st, z2[:, road_col], under, bridges)
    off_rib = np.abs(offs.ravel())
    if banks is not None:  # the rows along the banks: the ground as it is (export/banks.py smooths it)
        k_row = nearest_vertex(s, st)
        for side, (b, h, sign) in enumerate(((banks[0], hl_st, -1.0), (banks[1], hr_st, 1.0))):
            b = np.asarray(b, dtype=bool)[k_row]
            i = np.where(b if pavement is None else b | (pavement[side].at(st)[2] > VERGE))[0]
            o = h[i] + np.array(BANK_OFFS)
            bx, by = rxy[i, 0:1] + sign * nrm[i, 0:1] * o, rxy[i, 1:2] + sign * nrm[i, 1:2] * o
            rows = np.column_stack([bx.ravel(), by.ravel(), height(bx, by).ravel()])
            out = (o - h[i] > side_offs[side][i, :1] + ROW_APART).ravel()  # beyond the band
            rib = np.vstack([rib, rows[out]])
            dist_rib = np.r_[dist_rib, tree.query(rows[out, :2])[0]]
            off_rib = np.r_[off_rib, o.ravel()[out]]
    ok = (np.abs(dist_rib - off_rib) < 0.25) & ~np.isnan(rib[:, 2])
    in_mesh = lambda p: (p[:, 0] > x_lo) & (p[:, 0] < x_hi) & (p[:, 1] > y_lo) & (p[:, 1] < y_hi)  # noqa: E731
    ok &= in_mesh(rib)

    def ground_height(p: np.ndarray) -> np.ndarray:
        """The mesh's height at points beyond the road's edge: across the verge between the ribbon's rows, then the
        ground's."""
        z = height(p[:, 0], p[:, 1])
        d, j = tree.query(p)
        rel, left = p - cl[j], cl_left[j]
        lat = (rel * left).sum(axis=1)
        o = d - half_at(p, j)
        k = np.flatnonzero((o < VERGE) & ~past_end(p, j))
        along = t[j[k]] + rel[k, 1] * left[k, 0] - rel[k, 0] * left[k, 1]
        r = np.clip(np.interp(along, st, np.arange(len(st))), 0, len(rxy) - 1 - 1e-9)
        r0 = r.astype(np.int64)
        zz = rib[: len(rxy) * nc, 2].reshape(len(rxy), nc)
        got = []
        for row in (r0, np.minimum(r0 + 1, len(rxy) - 1)):
            zo = np.empty(len(k))
            for side, c, off in ((lat[k] >= 0, np.arange(n_side, -1, -1), side_offs[0]),
                                 (lat[k] < 0, np.arange(nc - n_side - 1, nc), side_offs[1])):  # fmt: skip
                q = np.flatnonzero(side)  # from the edge outwards
                x = np.column_stack([np.zeros(len(q)), off[row[q]][:, ::-1]])
                y = zz[row[q]][:, c]
                i = np.clip((x <= o[k[q], None]).sum(axis=1) - 1, 0, n_side - 1)
                m = np.arange(len(q))
                f = np.clip((o[k[q]] - x[m, i]) / np.maximum(x[m, i + 1] - x[m, i], 1e-9), 0, 1)
                zo[q] = y[m, i] + f * (y[m, i + 1] - y[m, i])
            got.append(zo)
        z[k] = got[0] + (r - r0) * (got[1] - got[0])
        return z

    area = None  # the road's area beyond its edges, its outline smooth and on the mesh's own vertices
    off_grid = np.zeros((0, 2), dtype=np.int64)  # the grid's points too near it
    if extra_road is not None:
        area = RoadOutline(cover, extra_road, (x_lo, y_lo, x_hi, y_hi))
        cols = np.zeros((2, nc), dtype=bool)
        cols[0, [n_side, nc - n_side - 1]], cols[1] = True, road_col
        on_edge, fixed = (
            np.r_[np.tile(c, len(rxy)), np.zeros(len(rib) - len(rxy) * nc, dtype=bool)] & ok for c in cols
        )
        parts = [x for p in area.lines for x in outside(p, beyond, in_mesh)]
        add, drop, off_grid, sides = fit(parts, ground_height, rib, on_edge, fixed)
        rib, ok = np.vstack([rib, add]), np.r_[ok & ~drop, np.ones(len(add), dtype=bool)]
        sides = (np.cumsum(ok) - 1)[sides]
        if gap is not None and len(add):  # a road area's outline within the band: closed there
            d, j = tree.query(add[:, :2])
            row = np.searchsorted(st, t[j[d < half_at(add[:, :2], j) + VERGE]])
            gap[np.clip(row[:, None] + np.arange(-1, 2), 0, len(gap) - 1)] = False
    gap_runs = []
    if gap is not None:
        in_band = ok[: len(rxy) * nc].reshape(len(rxy), nc)
        gap_runs = bridge_gap.runs_of(gap & in_band.all(axis=1))
        band_ids = (np.cumsum(ok) - 1)[: len(rxy) * nc].reshape(len(rxy), nc)
        z2 = rib[: len(rxy) * nc, 2].reshape(len(rxy), nc)  # a view: the open rows' verges level with the road
        for a, b in gap_runs:
            for side, cols, c_edge in ((0, slice(0, n_side), n_side), (1, slice(nc - n_side, nc), nc - n_side - 1)):
                z2[a : b + 1, cols] = z2[a : b + 1, c_edge, None]
                if pavement is not None:  # level behind its back
                    p, at = pavement[side], st[a : b + 1, None]
                    wide = p.at(at)[2]
                    rise = p.height(at, np.minimum(np.abs(verge[a : b + 1, cols]), wide))
                    z2[a : b + 1, cols] += np.where(wide > 0, rise, 0.0)
    rib = rib[ok]

    # Centreline raster for distance fields (1 m cells, global integer grid)
    cl_cells = np.unique(np.round(cl).astype(np.int64), axis=0)

    # The grid, a tile's square at a time (the distance fields stay small); a point on two squares' edge is the later one's
    rib_cell = np.floor(rib[:, :2]).astype(np.int64)
    corner = lambda x, y: ((x == x_lo) | (x == x_hi)) & ((y == y_lo) | (y == y_hi))  # noqa: E731
    grid, away, holes, squares, cells = [], [], [], [], []
    for iy in range(int(np.floor(y_lo / TILE)), int(np.ceil(y_hi / TILE))):
        for ix in range(int(np.floor(x_lo / TILE)), int(np.ceil(x_hi / TILE))):
            tx0, ty0 = max(ix * TILE, x_lo), max(iy * TILE, y_lo)
            tx1, ty1 = min((ix + 1) * TILE, x_hi), min((iy + 1) * TILE, y_hi)
            if tx1 <= tx0 or ty1 <= ty0:
                continue
            # distance field over the square + margin
            ox, oy = int(tx0) - margin, int(ty0) - margin
            W, H = int(tx1 - tx0) + 2 * margin + 1, int(ty1 - ty0) + 2 * margin + 1
            mask = np.ones((H, W), dtype=bool)
            c = cl_cells - [ox, oy]
            inside = (c[:, 0] >= 0) & (c[:, 0] < W) & (c[:, 1] >= 0) & (c[:, 1] < H)
            if inside.any():
                mask[c[inside, 1], c[inside, 0]] = False
                dist = distance_transform_edt(mask)
            else:
                dist = np.full((H, W), np.inf)

            gx, gy = np.meshgrid(
                np.arange(int(tx0), int(tx1) + (tx1 == x_hi)), np.arange(int(ty0), int(ty1) + (ty1 == y_hi))
            )
            dd = dist[gy - oy, gx - ox]
            near_i = np.zeros(dd.shape, dtype=np.int64)
            near = dd < band_max + 2.0  # the raster distance is ±0.7 m; use exact distances near the band
            if near.any():
                dd[near], near_i[near] = tree.query(np.column_stack([gx[near], gy[near]]).astype(np.float64))
            if extra_road is not None:  # the grid as fine around road areas as along the route
                # over the margin too, as the route's distance: a road area in the next square makes it fine here too
                wx, wy = np.meshgrid(np.arange(ox, ox + W, dtype=np.float64), np.arange(oy, oy + H, dtype=np.float64))
                ex_mask = extra_road(wx, wy) != None  # noqa: E711 (object array)
                d_ex = distance_transform_edt(~ex_mask) if ex_mask.any() else np.full((H, W), np.inf)
                d_road = np.minimum(dd, d_ex[gy - oy, gx - ox])
            else:
                d_road = dd
            sp = _spacing(d_road, zones)
            band_here = np.zeros(dd.shape)  # m from the line the ribbon and the bank rows reach
            if near.any():
                p = np.column_stack([gx[near], gy[near]]).astype(np.float64)
                band_here[near] = half_at(p, near_i[near]) + VERGE + bank_at(p, near_i[near])
            keep = (gx % sp == 0) & (gy % sp == 0) & (dd > band_here + 0.5)
            c = off_grid - [int(tx0), int(ty0)]
            c = c[(c[:, 0] >= 0) & (c[:, 0] < keep.shape[1]) & (c[:, 1] >= 0) & (c[:, 1] < keep.shape[0])]
            keep[c[:, 1], c[:, 0]] = False
            # the mesh's corners always, so it is the full rectangle
            keep |= corner(gx, gy)
            p = np.column_stack([gx[keep], gy[keep]]).astype(np.float64)
            z = height(p[:, 0], p[:, 1])
            has_z = ~np.isnan(z)
            grid.append(np.column_stack([p, z])[has_z])
            away.append(d_road[keep][has_z])
            holes.append(p[~has_z])
            squares.append((int(tx0), int(ty0), keep.shape))

    if coarser is not None and too_many(np.vstack([*grid, rib])[:, :2], np.vstack(holes)):
        zones = coarser
        for k, (p, d) in enumerate(zip(grid, away)):
            sp = _spacing(d, zones)
            grid[k] = p[((p[:, 0] % sp == 0) & (p[:, 1] % sp == 0)) | corner(p[:, 0], p[:, 1])]

    for (x0, y0, shape), p in zip(squares, grid):
        keep, other = np.zeros(shape, dtype=bool), np.zeros(shape, dtype=bool)
        keep[p[:, 1].astype(np.int64) - y0, p[:, 0].astype(np.int64) - x0] = True
        c = rib_cell - [x0, y0]
        c = c[(c[:, 0] >= 0) & (c[:, 0] < shape[1]) & (c[:, 1] >= 0) & (c[:, 1] < shape[0])]
        other[c[:, 1], c[:, 0]] = True
        for i, j, step in plain_cells(keep, other, sorted({z[1] for z in zones})):
            cells.append(np.column_stack([j + x0, i + y0, np.full(len(i), step)]))

    pts = np.vstack([*grid, rib])
    mesh = triangulate_grid(pts[:, :2], len(pts) - len(rib), np.vstack(cells))
    beside = None if area is None else _beside(mesh, sides + len(pts) - len(rib), len(pts))
    kind = np.zeros(len(mesh), dtype=np.int8)
    if gap_runs:
        pts, mesh, kind = bridge_gap.split(pts, mesh, band_ids + len(pts) - len(rib), under, gap_runs)
        if beside is not None:
            beside = np.r_[beside, np.zeros(len(mesh) - len(beside), dtype=beside.dtype)]
    normals = _vertex_normals(pts, mesh)  # of the whole mesh: no shading seams between tiles
    mesh_cen = pts[mesh].mean(axis=1)
    tile_of, of_tri = np.unique(np.floor(mesh_cen[:, [1, 0]] / TILE).astype(np.int64), axis=0, return_inverse=True)
    by_tile = np.split(np.argsort(of_tri.ravel(), kind="stable"), np.cumsum(np.bincount(of_tri.ravel()))[:-1])

    tiles: list[Tile] = []
    for (iy, ix), in_tile in zip(tile_of.tolist(), by_tile):
        used, tri = np.unique(mesh[in_tile], return_inverse=True)
        tri, cen = tri.reshape(-1, 3), mesh_cen[in_tile]
        dc, jc = tree.query(cen[:, :2], workers=-1)
        own = kind[in_tile]
        lat = ((cen[:, :2] - cl[jc]) * cl_left[jc]).sum(axis=1)  # m to the left of the line
        on_left = lat >= 0
        half_l, half_r = hl_d[jc], hr_d[jc]
        if paved_d is not None:  # at the place itself: a kerb's face is narrower than the edge can move between samples
            at = t[jc] + (cen[:, 1] - cl[jc, 1]) * cl_left[jc, 0] - (cen[:, 0] - cl[jc, 0]) * cl_left[jc, 1]
            half_l, half_r = np.interp(at, t, hl_d), np.interp(at, t, hr_d)
        hc = np.where(on_left, half_l, half_r)
        on_road = (dc < hc) & (own == bridge_gap.TOP)
        past = past_end(cen[:, :2], jc)  # no line, strip or ditch there
        mats = {}
        if paint_d is not None and on_road.any():  # the painted lines: their own material
            i0, lw = road_lines.inset, road_lines.width
            in_l, in_r = half_l - lat, half_r + lat  # m in from each edge
            paint = ((in_l > i0) & (in_l < i0 + lw) & paint_d[0][jc].astype(bool)) | (
                (in_r > i0) & (in_r < i0 + lw) & paint_d[1][jc].astype(bool)
            )
            style = paint_d[2][jc]
            dash = np.mod(t[jc], road_lines.dash + road_lines.gap) < road_lines.dash
            on_mid = np.abs(lat - (half_l - half_r) / 2) < lw / 2
            paint |= on_mid & ((style == 2) | ((style == 1) & dash))
            paint &= on_road & ~past
            if paint.any():
                mats["road_line"] = tri[paint]
            on_road = on_road & ~paint
        for name in np.unique(surf_d[jc[on_road]]) if on_road.any() else []:
            mats[f"road_{name}"] = tri[on_road & (surf_d[jc] == name)]
        off = ~on_road & (dc >= hc) & (own == bridge_gap.TOP)
        if paved_d is not None and off.any():
            wide = np.where(on_left, pavement[0].at(at)[2], pavement[1].at(at)[2])
            on = off & ~past & (dc - hc < wide)
            mats["kerb"], top = tri[on & (dc - hc < KERB_TOP)], on & (dc - hc >= KERB_TOP)
            of = np.where(on_left, pavement[0].material(at), pavement[1].material(at))
            for name in sorted(set(of[top])):
                mats[name] = tri[top & (of == name)]
            off &= ~on
        if area is not None and off.any():  # road areas beyond the band: side roads, corners, widenings
            ex = np.full(len(tri), None, dtype=object)
            k = np.flatnonzero(off)
            q = cen[k, :2]  # (right by the edge as a little further out: the outline ends there, see APART)
            q = q + ((q - cl[jc[k]]) / dc[k, None]) * np.maximum(hc[k] + APART - dc[k], 0.0)[:, None]
            by = beside[in_tile[k]]
            k = k[np.where(by == 0, area.inside(q[:, 0], q[:, 1]), by > 0)]
            if len(k):
                ex[k] = area.name(cen[k, 0], cen[k, 1])
            for name in {n for n in ex[off] if n is not None}:
                k = off & (ex == name)
                mats[f"road_{name}"] = np.vstack([mats[f"road_{name}"], tri[k]]) if f"road_{name}" in mats else tri[k]
            off &= ex == None  # noqa: E711
        vg = off & (dc < hc + VERGE)
        if look_d is not None and vg.any():  # a lined ditch's verge: its own material
            lk = np.where(on_left, look_d[0][jc], look_d[1][jc])
            for name in sorted({x for x in lk[vg] if x is not None}):
                mats[name] = tri[vg & (lk == name) & ~past]
            vg &= (lk == None) | past  # noqa: E711 (object array)
        if strip_d is not None and vg.any():  # the strip at the road's edge
            e = vg & ~past & (dc - hc < np.where(on_left, strip_d[0][jc], strip_d[1][jc]))
            mats["verge_edge"] = tri[e]
            vg &= ~e
        mats["verge"] = tri[vg]
        ground = (off & (dc >= hc + VERGE)) | (own == bridge_gap.GROUND)
        mats["terrain"] = np.vstack([tri[ground], mats.pop("terrain", tri[:0])])
        if (own == bridge_gap.DECK).any():
            mats["bridge"] = tri[own == bridge_gap.DECK]
        tiles.append(Tile(ix, iy, pts[used], normals[used], mats))
        if verbose:
            n_road = sum(len(v) for k, v in mats.items() if k.startswith("road_"))
            print(f"  tile {ix:+d},{iy:+d}: {len(used):,} verts, {len(tri):,} tris, road {n_road:,}")
    return tiles


def _beside(tri: np.ndarray, sides: np.ndarray, n: int) -> np.ndarray:
    """Per triangle (counter-clockwise from above): 1 left of one of the sides (pairs of the n points), -1 right of one,
    0 neither."""
    out = np.zeros(len(tri), dtype=np.int8)
    end = np.zeros(n, dtype=bool)
    end[sides] = True
    some = np.flatnonzero(end[tri].sum(axis=1) >= 2)
    for way, at in ((1, sides), (-1, sides[:, ::-1])):
        key = at[:, 0].astype(np.int64) * n + at[:, 1]
        for a, b in ((0, 1), (1, 2), (2, 0)):
            out[some[np.isin(tri[some, a].astype(np.int64) * n + tri[some, b], key)]] = way
    return out


def _vertex_normals(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Area-weighted unit vertex normals in the stage frame, pointing up (+Z)."""
    # work in right-handed (E, N, U) = (X, -Y, Z), then map back
    q = np.column_stack([p[:, 0], -p[:, 1], p[:, 2]])
    fn = np.cross(q[tri[:, 1]] - q[tri[:, 0]], q[tri[:, 2]] - q[tri[:, 0]])
    at = tri.ravel()
    vn = np.column_stack([np.bincount(at, np.repeat(fn[:, k], 3), len(p)) for k in range(3)])
    vn[:, 1] *= -1  # back to stage frame (Y south)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)
