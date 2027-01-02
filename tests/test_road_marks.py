"""The painted lines as decals (export/road_marks.py) and their texture's file (export/dds.py BC3)."""

from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.core.stage import RoadLinesConfig
from acr_map_generator.core.surfaces import mesh_codes
from acr_map_generator.export import road_marks as rm
from acr_map_generator.export.dds import encode_alpha, write_bc3_dds
from acr_map_generator.export.mesh_ground import MeshGround
from acr_map_generator.export.road_lines import plan_lines

ORIGIN = (1000.0, 5000.0)


def road(length=100.0, half=3.0, slope=0.05):
    """A straight road to the east, climbing: its line, and the ground of its two triangles."""
    x = np.arange(0, length + 1, 1.0)
    cl = np.column_stack([1000 + x, np.full(len(x), 5000.0), slope * x])
    z = [0, 0, slope * length, slope * length]
    pos = np.column_stack([[0, 0, length, length], z, [half, -half, half, -half]])
    return cl, MeshGround(pos, {"TSD+": np.array([[0, 2, 1], [1, 2, 3]])}, ORIGIN)


def laid(marks, cl, ground):
    return rm.drape(marks, ground, lambda p: np.interp(p[:, 0], cl[:, 0], cl[:, 2]))


def area(pos, tri):
    return (
        0.5 * np.linalg.norm(np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]), axis=1).sum()
    )


def test_the_rules_lines_lie_just_above_the_road():
    cl, ground = road()
    plan = plan_lines(cl, np.full(len(cl), 3.0), "TarmacSmooth", RoadLinesConfig())
    marks = rm.planned(plan, cl, np.full(len(cl), 3.0))
    assert marks.paints() == [("white", 1)] and {k for k, *_ in marks.lines} == {"edge", "centre"}
    pos, nrm, uv, tri = laid(marks, cl, ground)
    assert np.allclose(pos[:, 1] - 0.05 * pos[:, 0], rm.LIFT, atol=1e-6)
    assert (nrm[:, 1] > 0.99).all()
    edges = pos[np.abs(pos[:, 2]) > 1]
    assert np.allclose([np.abs(edges[:, 2]).max(), np.abs(edges[:, 2]).min()], [2.85, 2.73])
    dashes = sum(np.hypot(*np.diff(p, axis=0).T).sum() for k, p, *_ in marks.lines if k == "centre")
    assert dashes == pytest.approx(8 * 3.5, abs=0.6)
    painted = (200 + dashes) * plan.width
    assert area(pos, tri) == pytest.approx(painted * np.hypot(1, 0.05), rel=0.01)


def test_the_uvs_are_metres_in_the_paints_own_column():
    cl, ground = road()
    at = [np.array([[1010.0, 4998.0 + w], [1040.0, 4998.0 + w]]) for w in rm.WEARS]
    marks = rm.Marks([rm.Line("edge", p, 0.3, w) for p, w in zip(at, rm.WEARS, strict=True)])
    pos, _, uv, tri = laid(marks, cl, ground)
    wear = np.rint(2.0 - pos[:, 2]).astype(int)  # the lines are 1 m apart
    column = uv[:, 0] * len(rm.WEARS)
    assert (np.floor(column) + 1 == wear).all() and (np.abs(column % 1 - 0.5) < 0.5 - rm.MARGIN).all()
    along = np.ptp(uv[tri][:, :, 1], axis=1) * rm.REPEAT
    assert np.allclose(along, rm.STEP)
    assert np.abs(uv[:, 1]).max() <= 2.01  # small: the graphics card holds them as 16-bit numbers
    a, b, c = (uv[tri[:, k]] * (len(rm.WEARS) * (rm.COLUMN + 2 * rm.MARGIN), rm.REPEAT) for k in range(3))
    u, v = b - a, c - a
    assert 0.5 * np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]).sum() == pytest.approx(area(pos, tri), rel=0.01)


def test_paint_holds_on_paved_roads_only():
    prims = dict.fromkeys(("TSD+", "Cobblestones", "Concrete", "GD0+", "GM0+", "GRS+", "SnowSweden", "VergeEdge"), 0)
    assert set(rm.paved(prims, mesh_codes())) == {"TSD+", "Cobblestones", "Concrete"}


def test_what_is_off_the_road_is_left_out_and_every_triangle_faces_up():
    cl, ground = road()
    across = np.array([[1050.0, 5000.0], [1050.0, 5010.0]])
    pos, nrm, _, tri = laid(rm.Marks([rm.Line("edge", across, 0.5)]), cl, ground)
    assert pos[:, 2].min() >= -3.0 and len(tri) > 4
    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    assert (face[:, 1] > 0).all()
    empty = laid(rm.Marks(), cl, ground)
    assert len(empty[0]) == len(empty[3]) == 0


def test_the_paint_wears_from_one_column_to_the_next():
    a = rm.paint_picture([("white", w) for w in rm.WEARS], 256)[..., 3].astype(float) / 255
    means = [a[:, c].mean() for c in np.array_split(np.arange(256), 3)]
    assert means[0] > 0.8 > means[1] > 0.5 > means[2] > 0.15
    assert a[:, [0, 255]].max() == 0  # clear at the borders


def ruled(cl, half=3.0, **keys):
    """The rules' lines of a tarmac road, `half` m wide to each side."""
    hw = np.full(len(cl), half)
    return rm.planned(plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig(**keys)), cl, hw)


def length(marks, kind):
    return sum(np.hypot(*np.diff(x.points, axis=0).T).sum() for x in marks.lines if x.kind == kind)


def arc(radius, turn=np.pi):
    a = np.arange(0, turn, 1.0 / radius)
    return np.column_stack([radius * np.sin(a), radius * (1 - np.cos(a)), 0 * a])


def test_no_line_of_one_pass_lies_in_the_road_of_another():
    x = np.arange(0.0, 100.0, 2.0)
    there = np.column_stack([x, 0 * x, 0 * x])
    beside = there[::-1] + [0, 0.6, 0]
    loop = there[-1] + np.column_stack(
        [20 * np.sin(np.linspace(0, np.pi, 30)), 20.0 * np.linspace(0, 1, 30), np.zeros(30)]
    )
    away = loop + [0, 200, 0]
    cl = np.vstack([there, loop[1:], away, [[150, 300, 0], [-100, 300, 0], [-100, 0.6, 0]], beside[::-1]])
    for line in ruled(cl).lines:
        p = line.points[(line.points[:, 0] > 5) & (line.points[:, 0] < 90) & (np.abs(line.points[:, 1]) < 5)]
        if line.kind == "edge" and len(p):
            assert p[:, 1].max() < -2.7 or p[:, 1].min() > 3.3  # outside both passes only
    x = np.arange(-50.0, 50.5, 2.0)
    over = np.vstack([np.column_stack([x, 0 * x]), [[200, 0], [200, 200], [0, 200]], np.column_stack([0 * x, x[::-1]])])
    for line in ruled(np.column_stack([over, np.zeros(len(over))])).lines:
        if line.kind == "edge":
            assert np.abs(line.points).max(axis=1).min() > 2.2  # none across the other road, where they cross


@pytest.mark.parametrize("apart", [0.0, 0.1, 0.19, 1.0])
def test_a_road_driven_twice_has_one_centre_line_and_one_line_at_each_edge(apart):
    x = np.arange(0.0, 200.0, 2.0)
    way = np.array([[260, 0], [260, 90], [-60, 90], [-60, apart]], float)
    cl = np.vstack([np.column_stack([x, 0 * x]), way, np.column_stack([x, 0 * x + apart])])
    marks = ruled(np.column_stack([cl, np.zeros(len(cl))]), solid_radius_m=0)
    at = np.arange(20, 180, 0.25)
    edge, centre = np.zeros(len(at), int), np.zeros(len(at), int)
    for line in marks.lines:
        p = line.points[np.argsort(line.points[:, 0])]
        if np.abs(p[:, 1]).max() < 5:
            on = (at >= p[0, 0]) & (at < p[-1, 0])
            (edge if line.kind == "edge" else centre)[on] += 1
    assert (edge == 2).all() and centre.max() == 1 and centre.mean() == pytest.approx(3.5 / 12.5, abs=0.03)


def test_uneven_halves_and_a_side_road_on_the_left():
    x = np.arange(0.0, 201.0, 2.0)
    cl = np.column_stack([x, 0 * x, 0 * x])
    hw = (np.full(len(x), 4.0), np.full(len(x), 2.0))
    side = np.array([[100.0, 0.0], [100.0, 60.0]])
    plan = plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig(), side_roads=[side])
    marks = rm.planned(plan, cl, hw)
    y = {
        k: np.unique(np.concatenate([x.points[:, 1] for x in marks.lines if x.kind == k]).round(3))
        for k in ("edge", "centre")
    }
    assert y["edge"].tolist() == [-1.79, 3.79] and y["centre"].tolist() == [1.0]
    left = [x.points[:, 0] for x in marks.lines if x.kind == "edge" and x.points[0, 1] > 0]
    assert len(left) == 2 and left[0].max() < 99 and left[1].min() > 101
    assert sum(x.kind == "edge" for x in marks.lines) == 3
    starts = np.array([x.points[0, 0] for x in marks.lines if x.kind == "centre"])
    assert np.allclose(starts % 12.5, 0)


def test_dashes_keep_their_beat_from_one_run_to_the_next_however_short():
    x = np.arange(0.0, 201.0, 2.0)
    cl = np.column_stack([x, 0 * x, 0 * x])
    surface = np.where((x > 60) & (x < 75), "GravelHard", "TarmacSmooth")
    plan = plan_lines(cl, np.full(len(x), 3.0), surface, RoadLinesConfig(edges=False, dash_m=0.2, gap_m=1.0))
    starts = np.array([x.points[0, 0] for x in rm.planned(plan, cl, np.full(len(x), 3.0)).lines])
    assert len(starts) > 140 and np.abs((starts[starts > 80] + 0.01) % 1.2).max() < 0.02


def test_the_inner_line_of_a_hairpin_does_not_fold_back():
    edges = np.vstack([x.points for x in ruled(arc(2.5)).lines if x.kind == "edge"])
    assert np.hypot(edges[:, 0], edges[:, 1] - 2.5).min() > 5
    assert length(ruled(arc(8.0)), "edge") == pytest.approx(np.pi * (8 - 2.79 + 8 + 2.79), rel=0.05)


def test_a_line_at_the_very_edge_stays_on_the_mesh():
    marks = ruled(arc(40.0), edge_inset_m=0.0)
    d = np.concatenate([np.hypot(x.points[:, 0], x.points[:, 1] - 40) for x in marks.lines if x.kind == "edge"])
    assert np.allclose(np.abs(d - 40), 3 - rm.EDGE - 0.06, atol=0.02)


def test_the_centre_line_has_no_gap_where_its_kind_changes():
    x = np.arange(0.0, 201.0, 2.0)
    cl = np.column_stack([x, 0 * x, 0 * x])
    plan = plan_lines(cl, np.full(len(cl), 3.0), "TarmacSmooth", RoadLinesConfig(edges=False, dash_m=10, gap_m=0.001))
    plan.centre[30:60] = 2
    marks = rm.planned(plan, cl, np.full(len(cl), 3.0))
    ends = sorted((x.points[0, 0], x.points[-1, 0]) for x in marks.lines)
    assert max(b[0] - a[1] for a, b in zip(ends, ends[1:])) < 0.01 and ends[-1][1] == 200


def test_a_yellow_centre_line_has_a_column_of_its_own():
    cl, ground = road()
    marks = ruled(cl, centre_colour="yellow")
    assert marks.paints() == [("white", 1), ("yellow", 1)]
    assert marks.summary().startswith("edge 200 m, yellow centre ")
    pos, _, uv, _ = laid(marks, cl, ground)
    paint = rm.paint_picture(marks.paints(), 256)
    drawn = paint[(uv[:, 1] % 1 * 256).astype(int), (uv[:, 0] * 256).astype(int)].astype(int)
    assert ((drawn[:, 0] - drawn[:, 2] > 100) == (np.abs(pos[:, 2]) < 1)).all()
    many = [(c, w) for c in rm.COLOURS for w in rm.WEARS]
    assert rm.paint_picture(many, 64).shape == (128, 128, 4)


def test_the_3d_view_gets_the_lines_addresses(monkeypatch):
    from acr_map_generator import builds
    from acr_map_generator.gui import api

    scene = {"exists": True, "dir": "x", "collision": "c.glb", "vista": None, "ground": None,
             "road_marks": {"file": "render/road_marks.glb", "picture": rm.PICTURE}}  # fmt: skip
    monkeypatch.setattr(builds, "ir_scene", lambda *a: dict(scene))
    monkeypatch.setattr(api, "stage_exists", lambda sid: True)
    me = SimpleNamespace(
        _session=SimpleNamespace(stage=lambda key: SimpleNamespace(stage_id="x_t")),
        _file_server=lambda: SimpleNamespace(url=lambda d: "http://here/"),
    )
    got = api.Api.scene3d(me, "x")
    assert got["road_marks"] == {"file": "http://here/render/road_marks.glb", "picture": f"http://here/{rm.PICTURE}"}


def test_bc3_keeps_the_alpha(tmp_path):
    alpha = np.tile(np.linspace(0, 255, 16).astype(np.uint8), (16, 1))
    blocks = encode_alpha(alpha)
    steps = blocks[:, 2:].astype(np.uint64) @ (1 << (8 * np.arange(6, dtype=np.uint64)))
    code = (steps[:, None] >> (3 * np.arange(16, dtype=np.uint64))) & 7
    hi, lo = blocks[:, :1].astype(float), blocks[:, 1:2].astype(float)
    share = np.where(code == 0, 0, np.where(code == 1, 7, code.astype(float) - 1)) / 7
    back = (hi + (lo - hi) * share).reshape(4, 4, 4, 4).transpose(0, 2, 1, 3).reshape(16, 16)
    assert np.abs(back - alpha).max() <= 4
    size = write_bc3_dds(tmp_path / "x.dds", np.dstack([np.full((16, 16, 3), 200, np.uint8), alpha]))
    data = (tmp_path / "x.dds").read_bytes()
    assert data[84:88] == b"DXT5" and size == len(data) == 128 + 16 * (16 + 4 + 1 + 1 + 1)
