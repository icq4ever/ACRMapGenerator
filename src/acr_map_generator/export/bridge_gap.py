"""The open space under a bridge: the road's band of the terrain mesh as a slab of its own, the ground going on below.

The terrain mesh has one height per place. Along a bridged span its road band is therefore taken off the ground
(open_runs says where, split does it): the band stays as the deck's top, with an underside and sides, and its
triangles are laid a second time at the ground's own height, joined to the ground beside them. At both ends of the
opening the ground comes up to the deck: the abutment. The ground's layer keeps the mesh's sides, so it stays closed.
"""

from __future__ import annotations

import numpy as np

THICK = 0.8  # m from the road to the deck's underside
OPEN_FROM = 2.0  # m from the road down to the ground: less is a culvert, or the foot of an abutment, and stays closed
MIN_ROWS = 6  # rows of the band (1 m apart): a shorter opening stays closed

RIM = 0.05  # m inside the verge's outer edge: surely on the deck
BESIDE = 0.35  # m beyond the verge: what stands there, a fence, is still level with the deck

TOP, GROUND, DECK = 0, 1, 2  # what a triangle is: as the mesh had it, ground under or beside a deck, a deck's own


def runs_of(mask: np.ndarray) -> list[tuple[int, int]]:
    """The runs of at least MIN_ROWS True: (first, last)."""
    d = np.diff(np.r_[False, mask, False].astype(int))
    return [(a, b - 1) for a, b in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)) if b - a >= MIN_ROWS]


def open_rows(at: np.ndarray, deck: np.ndarray, ground: np.ndarray, spans: list[tuple[float, float]]) -> np.ndarray:
    """Per row of the band (at: m along the road) whether it is on a bridged span, clear of the ground all across.
    deck: the road's height per row and column; ground: the terrain's under each."""
    on = np.zeros(len(at), dtype=bool)
    for a, b in spans:
        on |= (at >= a) & (at <= b)
    with np.errstate(invalid="ignore"):
        return on & (deck.min(axis=1) - ground.max(axis=1) >= OPEN_FROM)


def stand_height(
    mesh, xy: np.ndarray, near: np.ndarray, off: np.ndarray, verge: float, rim: np.ndarray, edge: np.ndarray
) -> np.ndarray:
    """The height things stand at beside the road, at xy (E, N): the mesh's (MeshGround) nearest to `near`, the
    ground's, but the deck's where the space under it is open. off: m beyond the road's edge; verge: its width; rim:
    the places on the verge nearest to xy (inwards by RIM); edge: the height of the road's edge."""
    z = mesh.height(xy, near)
    by = np.flatnonzero(off <= verge + BESIDE)
    deck = mesh.height(rim[by], edge[by])
    with np.errstate(invalid="ignore"):
        z[by] = np.where(deck - z[by] >= OPEN_FROM, deck, z[by])
    return z


def split(
    pts: np.ndarray, tri: np.ndarray, band: np.ndarray, ground: np.ndarray, runs: list[tuple[int, int]]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The mesh (pts, tri) with its band open under the runs of rows -> points, triangles and what each is (TOP,
    GROUND, DECK). band: (rows, columns) the band's points in pts; ground: the terrain's height under them. The first
    triangles are the ones given, in their order."""
    tri, kind = tri.copy(), np.zeros(len(tri), dtype=np.int8)
    new_pts, new_tri, new_kind, n = [pts], [], [], len(pts)
    for r0, r1 in runs:
        ids, under = band[r0 : r1 + 1], ground[r0 : r1 + 1]
        rows, cols = ids.shape
        of = np.full(n, -1, dtype=np.int64)  # the run's own number of each point, -1: not in it
        of[ids.ravel()] = np.arange(rows * cols)
        t = of[tri]
        col = t % cols
        # three points of one outer side: a sliver in the bend, beside the deck
        beside = (col == col[:, :1]).all(axis=1) & np.isin(col[:, 0], (0, cols - 1))
        deck = (t >= 0).all(axis=1) & ~beside

        low = ids.copy()  # the ground's layer: the band's own points at both ends
        low[1:-1] = n + np.arange((rows - 2) * cols).reshape(rows - 2, cols)
        p = pts[ids[1:-1].ravel()].copy()
        p[:, 2] = under[1:-1].ravel()
        n += len(p)
        bottom = n + np.arange(rows * cols)
        q = pts[ids.ravel()].copy()
        q[:, 2] -= THICK
        n += len(q)
        new_pts += [p, q]

        low = low.ravel()
        by = ~deck & (t >= 0).any(axis=1) & (low[t] != tri).any(axis=1, where=t >= 0)
        tri[by] = np.where(t[by] >= 0, low[t[by]], tri[by])
        kind[by] = GROUND

        top = t[deck]
        edge = np.vstack([top[:, [0, 1]], top[:, [1, 2]], top[:, [2, 0]]])
        key, back = edge[:, 0] * rows * cols + edge[:, 1], edge[:, 1] * rows * cols + edge[:, 0]
        a, b = edge[~np.isin(key, back)].T
        up = ids.ravel()
        sides = np.vstack([np.column_stack([up[b], up[a], bottom[a]]), np.column_stack([up[b], bottom[a], bottom[b]])])
        for part, what in ((low[top], GROUND), (bottom[top[:, ::-1]], DECK), (sides, DECK)):
            new_tri.append(part)
            new_kind.append(np.full(len(part), what, dtype=np.int8))
    return np.vstack(new_pts), np.vstack([tri, *new_tri]), np.concatenate([kind, *new_kind])
