"""Distant scenery ring (Stage IR render/vista.glb): a coarse terrain mesh far around the route.

The ACR builder draws only the collision corridor near the road. Without a vista the stage floats in the sky,
seen from the service park and the intro cameras. It drops the vista triangles the corridor covers whole and draws the
rest, also those across its edge, with the host's terrain material.

Mesh: one global grid whose spacing grows with distance from the route (ZONES), Delaunay-triangulated in one
piece, plus a vertical skirt SKIRT m deep hanging from the outer edge so its underside never shows sky.
Heights: the base DTM where it exists, the coarse terrain_vista layer beyond.

Under the drawn corridor the grid is the coarsest: the builder drops those triangles, so they are never seen but
would count against MAX_TRIANGLES. A route long enough to exceed it all the same takes the next LADDER step.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.spatial import cKDTree

from ..core import manifest
from ..core.raster import LayeredRaster, Raster, open_raster
from .terrain_mesh import Frame, triangulate

ZONES = ((750.0, 16), (3000.0, 32), (float("inf"), 64))  # (max distance from route, grid spacing m)
# Tried in order while the mesh exceeds MAX_TRIANGLES: the fine band narrows first (the far terrain is seen less),
# then the grid coarsens. Every spacing is a multiple of the base grid's (ZONES[0]); the outer edge keeps ZONES[-1]'s.
LADDER = (
    ZONES,
    ((500.0, 16), (3000.0, 32), (float("inf"), 64)),
    ((350.0, 16), (3000.0, 32), (float("inf"), 64)),
    ((3000.0, 32), (float("inf"), 64)),
    ((750.0, 32), (float("inf"), 64)),
    ((750.0, 32), (3000.0, 64), (float("inf"), 128)),
)
SKIRT = 300.0  # m
MAX_TRIANGLES = 600_000


def distant_ground(area) -> tuple[Raster, Raster | LayeredRaster]:
    """The terrain_vista layer, and the same with the base DTM where it exists."""
    vista_path = manifest.layer_path(area, "terrain_vista")
    base_path = manifest.layer_path(area, "terrain")
    if vista_path is None:
        raise FileNotFoundError(f"no terrain_vista layer; run: build {area.name}")
    far = open_raster(vista_path)
    # the base DTM is shared with the corridor mesh's (load_terrain): read once
    return far, LayeredRaster(far, [open_raster(base_path)]) if base_path else far


def build_vista(
    area,
    frame: Frame,
    route_xy: np.ndarray,
    cover_xy: np.ndarray | None = None,
    cover_m: float = 0.0,
    max_triangles: int = MAX_TRIANGLES,
    sea=None,
) -> tuple[np.ndarray, np.ndarray]:
    """route_xy: full centreline in the stage frame. cover_xy, cover_m: the drawn corridor, as the points it is
    measured from (the exported part's) and its radius. sea: far_sea.FarSea, which the ground is put
    down under, or None. Returns (positions (n, 3) stage frame, triangles (m, 3))."""
    far, dem = distant_ground(area)

    g = ZONES[-1][1]
    h, w = far.z.shape
    e0, e1 = far.x0 + far.res, far.x0 + w * far.dx - far.res
    n1, n0 = far.y0 - far.res, far.y0 + h * far.dy + far.res
    (x_lo, x_hi), (y_hi, y_lo) = frame.to_stage(np.array([e0, e1]), np.array([n0, n1]))
    x_lo, y_lo = np.ceil(x_lo / g) * g, np.ceil(y_lo / g) * g
    x_hi, y_hi = np.floor(x_hi / g) * g, np.floor(y_hi / g) * g

    fine = ZONES[0][1]
    gx, gy = np.meshgrid(np.arange(x_lo, x_hi + 1e-9, fine), np.arange(y_lo, y_hi + 1e-9, fine))
    gx, gy = gx.ravel(), gy.ravel()
    seg = np.hypot(*np.diff(route_xy, axis=0).T)
    s = np.r_[0, np.cumsum(seg)]
    t = np.arange(0, s[-1], 10.0)
    tree = cKDTree(np.column_stack([np.interp(t, s, route_xy[:, 0]), np.interp(t, s, route_xy[:, 1])]))
    grid = np.column_stack([gx, gy])
    d, _ = tree.query(grid, workers=-1)
    if cover_xy is None or cover_m <= 0:
        d_cov = np.full(d.shape, np.inf)
    else:  # measured as the corridor is: from the same points, inf beyond its radius
        d_cov, _ = cKDTree(cover_xy).query(grid, distance_upper_bound=cover_m, workers=-1)
    edge = (gx == x_lo) | (gx == x_hi) | (gy == y_lo) | (gy == y_hi)

    def z_at(px: np.ndarray, py: np.ndarray) -> np.ndarray:
        e, n = frame.to_proj(px, py)
        z = dem.sample(e, n)
        return z if sea is None else sea.lowered(e, n, z)

    pts, tri, step = fit_mesh(gx, gy, d, d_cov, edge, cover_m, z_at, max_triangles)
    if step:
        print(
            f"  vista: grid {_describe(LADDER[step])} (the usual {_describe(ZONES)} exceeds {max_triangles:,} triangles)"
        )
    return pts, tri


def fit_mesh(
    gx: np.ndarray,
    gy: np.ndarray,
    d: np.ndarray,
    d_cov: np.ndarray,
    edge: np.ndarray,
    cover_m: float,
    z_at: Callable[[np.ndarray, np.ndarray], np.ndarray],
    max_triangles: int,
) -> tuple[np.ndarray, np.ndarray, int]:
    """The first LADDER step whose mesh has at most max_triangles: (points, triangles, step index).

    gx, gy: the base grid (stage frame, ZONES[0] spacing); d, d_cov: their distance to the route and to the drawn
    corridor's points; edge: the grid's outer edge. z_at(x, y): heights, NaN where there is none."""
    ix, iy = np.round(gx).astype(np.int64), np.round(gy).astype(np.int64)
    g = ZONES[-1][1]
    outer = edge & (ix % g == 0) & (iy % g == 0)
    z = np.full(gx.shape, np.nan)
    sampled = np.zeros(gx.shape, dtype=bool)
    best = None
    for step, zones in enumerate(LADDER):
        keep = grid_points(ix, iy, d, d_cov, zones, cover_m) | outer
        new = keep & ~sampled
        z[new] = z_at(gx[new], gy[new])
        sampled |= new
        keep &= ~np.isnan(z)
        # Delaunay gives 2n - h - 2 triangles for n points, h of them on the hull, and the skirt 2h more: a lower
        # bound of 2n - 2 skips a step without triangulating it
        n = int(keep.sum())
        if 2 * n - 2 > max_triangles and step < len(LADDER) - 1:
            continue
        pts = np.column_stack([gx[keep], gy[keep], z[keep]])
        pts, tri = mesh(pts)
        best = (pts, tri, step)
        if len(tri) <= max_triangles:
            return best
    raise RuntimeError(f"vista has {len(best[1]):,} triangles (max {max_triangles:,}) even on the coarsest LADDER step")


def grid_points(ix: np.ndarray, iy: np.ndarray, d: np.ndarray, d_cov: np.ndarray, zones, cover_m: float) -> np.ndarray:
    """Which base-grid points (integer stage-frame metres) a zone set keeps, the outer edge left aside.

    Within cover_m of the drawn corridor's points, less the zone set's coarsest spacing, every triangle touching a
    point lies under the corridor (a triangle spans at most about that spacing), so the builder drops it: coarsest
    there."""
    far = zones[-1][1]
    sp = np.full(d.shape, far, dtype=np.int64)
    for dmax, spc in reversed(zones[:-1]):
        sp[d < dmax] = spc
    sp[d_cov < cover_m - far] = far
    return (ix % sp == 0) & (iy % sp == 0)


def mesh(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Delaunay in plan, counter-clockwise from above, plus the outward skirt SKIRT m deep on the outer edge."""
    tri = triangulate(pts[:, :2])  # counter-clockwise from above, no joggle (terrain_mesh)

    # Skirt: hang every outer boundary edge down by SKIRT m, facing outward
    ed = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1).astype(np.int64)
    key, cnt = np.unique(ed[:, 0] * len(pts) + ed[:, 1], return_counts=True)  # one integer per edge: a fast unique
    key = key[cnt == 1]
    boundary = np.column_stack([key // len(pts), key % len(pts)])
    low = np.arange(len(pts), len(pts) + len(boundary) * 2).reshape(-1, 2)
    low_pts = (
        np.vstack([pts[boundary[:, 0]], pts[boundary[:, 1]]]).reshape(2, -1, 3).transpose(1, 0, 2).reshape(-1, 3).copy()
    )
    low_pts[:, 2] -= SKIRT
    pts = np.vstack([pts, low_pts])
    sk = np.vstack(
        [
            np.column_stack([boundary[:, 0], boundary[:, 1], low[:, 1]]),
            np.column_stack([boundary[:, 0], low[:, 1], low[:, 0]]),
        ]
    )
    centre = pts[:, :2].mean(axis=0)
    # outward check in a right-handed (E, N, U) frame
    q = np.column_stack([pts[:, 0], -pts[:, 1], pts[:, 2]])
    nrm = np.cross(q[sk[:, 1]] - q[sk[:, 0]], q[sk[:, 2]] - q[sk[:, 0]])
    mid = q[sk].mean(axis=1)
    out = (mid[:, 0] - centre[0]) * nrm[:, 0] + (mid[:, 1] + centre[1]) * nrm[:, 1]
    sk[out < 0] = sk[out < 0][:, [0, 2, 1]]
    return pts, np.vstack([tri, sk])


def _describe(zones) -> str:
    return ", ".join(f"{spc} m" + ("" if dmax == float("inf") else f" to {dmax:.0f} m") for dmax, spc in zones)
