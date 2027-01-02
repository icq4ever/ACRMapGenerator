"""The painted lines as decals (export/road_marks.py) and their texture's file (export/dds.py BC3)."""

import json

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
    assert {k for k, *_ in marks.lines} == {"edge", "centre"}
    pos, nrm, uv, tri = laid(marks, cl, ground)
    assert np.allclose(pos[:, 1] - 0.05 * pos[:, 0], rm.LIFT, atol=1e-6)
    assert (nrm[:, 1] > 0.99).all()
    edges = pos[np.abs(pos[:, 2]) > 1]
    assert np.allclose([np.abs(edges[:, 2]).max(), np.abs(edges[:, 2]).min()], [2.85, 2.73])
    dashes = sum(np.hypot(*np.diff(p, axis=0).T).sum() for k, p, *_ in marks.lines if k == "centre")
    assert dashes == pytest.approx(8 * 3.5, abs=0.6)
    painted = (200 + dashes) * plan.width
    assert area(pos, tri) == pytest.approx(painted * np.hypot(1, 0.05), rel=0.01)


def test_the_uvs_are_metres_in_the_wears_own_column():
    cl, ground = road()
    line = np.array([[1010.0, 5000.0], [1040.0, 5000.0]])
    for wear in rm.WEARS:
        pos, _, uv, tri = laid(rm.Marks([("stop", line, 0.5, wear)]), cl, ground)
        column = uv[:, 0] * len(rm.WEARS)
        assert (column >= wear - 1 + rm.MARGIN).all() and (column <= wear - rm.MARGIN).all()
        assert np.abs(uv[:, 1]).max() <= 2.01  # small: the graphics card holds them as 16-bit numbers
        a, b, c = (uv[tri[:, k]] * (len(rm.WEARS) * (rm.COLUMN + 2 * rm.MARGIN), rm.REPEAT) for k in range(3))
        u, v = b - a, c - a
        assert 0.5 * np.abs(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]).sum() == pytest.approx(area(pos, tri), rel=0.01)


def test_paint_holds_on_paved_roads_only():
    prims = dict.fromkeys(("TSD+", "Cobblestones", "Concrete", "GD0+", "GM0+", "GRS+", "SnowSweden", "VergeEdge"), 0)
    assert set(rm.paved(prims, mesh_codes())) == {"TSD+", "Cobblestones", "Concrete"}


def test_what_is_off_the_road_is_left_out_and_every_triangle_faces_up():
    cl, ground = road()
    arrow = np.array(
        [[[1010.0, 4999.9], [1016, 4999.9], [1016, 5000.1]], [[1010, 4999.9], [1016, 5000.1], [1010, 5000.1]]]
    )
    across = np.array([[1050.0, 5000.0], [1050.0, 5010.0]])
    pos, nrm, _, tri = laid(rm.Marks([("stop", across, 0.5, 1)], [("arrow", arrow, (1, 0), 2)]), cl, ground)
    assert pos[:, 2].min() >= -3.0 and len(tri) > 4
    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    assert (face[:, 1] > 0).all()
    empty = laid(rm.Marks(), cl, ground)
    assert len(empty[0]) == len(empty[3]) == 0


def test_a_stages_own_marks_are_read_in_its_crs(tmp_path):
    f = tmp_path / "marks.json"
    assert rm.read_marks(f, "EPSG:2154") is None
    line = {"kind": "centre", "width": 0.12, "wear": 3, "points": [[0, 0], [3, 0]]}
    f.write_text(json.dumps({"schema": rm.SCHEMA, "crs": "EPSG:2154", "lines": [line], "shapes": []}))
    marks = rm.read_marks(f, "EPSG:2154")
    assert marks.lines[0][0] == "centre" and marks.lines[0][3] == 3
    with pytest.raises(ValueError):
        rm.read_marks(f, "EPSG:25830")


def test_the_paint_wears_from_one_column_to_the_next():
    a = rm.paint_picture(256)[..., 3].astype(float) / 255
    means = [a[:, c].mean() for c in np.array_split(np.arange(256), 3)]
    assert means[0] > 0.8 > means[1] > 0.5 > means[2] > 0.15
    assert a[:, [0, 255]].max() == 0  # clear at the borders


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
