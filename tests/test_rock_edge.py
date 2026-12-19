"""The terrain mesh cut along the rock's edge (export/rock_edge.py)."""

from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.export import rock_edge
from acr_map_generator.export.rock_edge import cut
from acr_map_generator.export.stage_ir import _rock_split
from acr_map_generator.export.terrain_mesh import triangulate

NONE = np.zeros(0, int)


def ground(step: float, side: float = 48.0):
    """A square of hilly ground, its corners step m apart: (positions, triangles)."""
    g = np.arange(0.0, side + step, step)
    x, y = (a.ravel() for a in np.meshgrid(g, g))
    return np.column_stack([x, y, 3 * np.sin(x / 5) + y]), triangulate(np.column_stack([x, y]))


def areas(pos, tri):
    """Each triangle's normal, as long as twice its area."""
    return np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])


def disc(x, y):
    return np.hypot(x - 24.3, y - 23.8) < 11.0


@pytest.mark.parametrize("step", [1.0, 2.0, 4.0])
def test_the_rock_ends_where_it_ends_not_at_the_triangles(step):
    pos, tri = ground(step)
    p, t, rock = cut(pos, tri, NONE, disc)
    assert (p[: len(pos)] == pos).all()
    plan = lambda p, t: np.abs(areas(p * [1, 1, 0], t)[:, 2]) / 2  # noqa: E731
    assert plan(p, t[rock]).sum() == pytest.approx(np.pi * 11**2, rel=0.03)
    # the edge, the sides with rock on one side only, runs along the circle
    sides = lambda t: {tuple(sorted(s)) for a, b, c in t.tolist() for s in ((a, b), (b, c), (c, a))}  # noqa: E731
    edge = np.array(sorted(sides(t[rock]) & sides(t[~rock])))
    off = np.abs(np.hypot(*(p[edge].reshape(-1, 3)[:, :2] - [24.3, 23.8]).T) - 11.0)
    assert off.max() <= rock_edge.END * np.sqrt(2) * min(step, rock_edge.LONG)


def test_the_ground_keeps_its_shape_and_has_no_gaps():
    pos, tri = ground(4.0)
    p, t, rock = cut(pos, tri, NONE, disc)
    assert rock.any() and not rock.all()
    was, now = areas(pos, tri), areas(p, t)
    assert np.linalg.norm(now, axis=1).sum() == pytest.approx(np.linalg.norm(was, axis=1).sum())
    assert now.sum(axis=0) == pytest.approx(was.sum(axis=0))
    assert (np.sign(now[:, 2]) == np.sign(was[0, 2])).all()  # every part faces up as its triangle did
    # no slivers: at the least, END of two sides of a quarter of a triangle
    assert np.linalg.norm(now, axis=1).min() > 0.99 * np.linalg.norm(was, axis=1).min() / 4 * rock_edge.END**2
    # a side belongs to two triangles, or to one on the square's border
    a, b = np.sort(np.stack([t, np.roll(t, -1, axis=1)], -1).reshape(-1, 2), axis=1).T
    side, n = np.unique(np.column_stack([a, b]), axis=0, return_counts=True)
    assert n.max() == 2
    q = p[side[n == 1]]
    assert (((q == 0) | (q == 48))[:, :, :2].all(axis=1).any(axis=1)).all()


def test_two_tiles_get_the_same_points_on_the_side_they_share():
    pos, tri = ground(4.0)
    west = pos[tri][:, :, 0].mean(axis=1) < 24
    on_line = []
    for k in (west, ~west):  # the corners in another order in each tile
        own = np.unique(tri[k])[:: 1 if k is west else -1]
        new = np.zeros(len(pos), int)
        new[own] = np.arange(len(own))
        p = cut(pos[own], new[tri[k]], NONE, disc)[0]
        on_line.append(sorted(map(tuple, p[p[:, 0] == 24.0])))
    assert on_line[0] == on_line[1] and len(on_line[0]) > 13


def test_a_strip_between_the_corners_is_not_missed():
    pos, tri = ground(4.0)
    p, t, rock = cut(pos, tri, NONE, lambda x, y: np.abs(x - 22.0) < 0.8)
    assert np.abs(areas(p * [1, 1, 0], t[rock])[:, 2]).sum() / 2 > 0.5 * 1.6 * 48


def test_no_side_shared_with_the_road_is_cut():
    pos, tri = ground(1.0, 12.0)
    road = pos[tri][:, :, 0].mean(axis=1) < 5
    p, t, rock = cut(pos, tri[~road], tri[road].ravel(), lambda x, y: y > 6.4)
    assert rock.any()
    assert (p[len(pos) :, 0] > 5).all() and (p[t[rock]][:, :, 0] > 5).all()


def test_big_tiles_do_not_mix_up_their_sides():
    """Two corners' numbers do not fit in 32 bits together, and the triangles come in 32."""
    pos, tri = ground(1.0, 48.0)
    far = 70_000
    p, t, _ = cut(np.vstack([np.zeros((far, 3)), pos]), (tri + far).astype(np.int32), NONE, disc)
    q, u, _ = cut(pos, tri, NONE, disc)
    assert (p[t] == q[u]).all()


def test_only_the_rocky_slopes_cut_the_mesh():
    pos, tri = ground(4.0)
    mats = {"terrain": tri[10:], "verge": tri[:10]}

    class At:
        decides = True

        def __call__(self, e, n):
            return disc(e, n)

    same = lambda x, y: (x, y)  # noqa: E731
    out, p = _rock_split(mats, pos, same, At())
    assert len(p) > len(pos) and len(out["ground_rock"]) and out["verge"] is mats["verge"]
    out, p = _rock_split(mats, pos, same, disc)  # the rock the scenery step found: whole triangles, as ever
    assert p is pos and len(out["terrain"]) + len(out["ground_rock"]) == len(tri) - 10


def test_no_rock_is_looked_for_in_a_mesh_that_will_be_made_again():
    from scipy.spatial import cKDTree

    from acr_map_generator.export.stage_ir import DEFAULT_SURFACES, _collision

    pos = np.array([[0.0, 0, 0], [4, 0, 0], [0, 4, 0], [4, 4, 0]])
    tile = SimpleNamespace(positions=pos, materials={"terrain": np.array([[0, 1, 2], [1, 3, 2]])})
    frame = SimpleNamespace(to_proj=lambda x, y: (x, y))
    asked = []

    def rock(e, n):
        asked.append(len(e))
        return np.ones(len(e), bool)

    def made(most):
        return _collision([tile], cKDTree([[0.0, 0.0]]), frame, rock, DEFAULT_SURFACES, None, most)[1]

    assert sum(map(len, made(1).values())) == 2 and not asked  # over it: fit_terrain makes it again
    assert set(made(2)) == set(made(None)) == {"GroundRock"} and len(asked) == 2
