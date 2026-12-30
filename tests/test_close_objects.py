"""What stands right at the road's edge in a Stage IR (export/close_objects.py)."""

import json

import numpy as np

from acr_map_generator.export.close_objects import close_objects as _close_objects


def close_objects(path):
    return _close_objects(json.loads(path.read_text(encoding="utf-8")), path.parent)


def _box(width, height, length, at=(0.0, 0.0, 0.0), **more):
    shape = {
        "kind": "box",
        "dimensions": {"width": width, "height": height, "length": length, "shell": 0.0},
        "transform": {"position": list(at), "rotation": [0, 0, 0, 1]},
    }
    return {"bodies": [{"shapes": [shape]}], **more}


def _ir(folder, things, **left_out):
    """A road 200 m to the east, 6 m wide, at height 10, its left (north) edge at z -3."""
    x = np.linspace(0, 200, 201)
    tree = {"kind": "cylinder", "dimensions": {"radius": 0.2, "height": 3.0}, "transform": _box(1, 1, 1)["bodies"][0]["shapes"][0]["transform"]}  # fmt: skip
    ir = {
        "road_line": [[v, 10.0, 0.0, 6.0] for v in x],
        "centreline": [[v, 10.0, 0.0] for v in x[::10]],
        "gates": [{"distance": v, "left": [v, 10.0, -3.0], "right": [v, 10.0, 3.0]} for v in x[::10]],
        "total_distance_m": 200.0,
        "coordinates": {"origin": {"easting": 5000.0, "northing": 7000.0}},
        "objects": {
            "templates": {
                "rail": _box(4.0, 0.8, 0.3, (2.0, 0.4, 0.0)),
                "tree": {"bodies": [{"shapes": [tree]}]},
                "grass": _box(1, 1, 1, decor=True),
                "sign": _box(1, 1, 1, on_road=True),
            },
            "instances": [
                {"template": n, "transform": {"position": list(p), "rotation": q, "scale": None}} for n, p, q in things
            ],
        },
    }
    path = folder / "stage.json"
    path.write_text(json.dumps({k: v for k, v in ir.items() if k not in left_out}), encoding="utf-8")
    return path


FLAT = [0.0, 0.0, 0.0, 1.0]


def test_only_what_stands_at_the_edge(tmp_path):
    path = _ir(
        tmp_path,
        [
            ("rail", (50, 10, -3.35), FLAT),  # its face 0.2 m from the left edge
            ("rail", (100, 10, -3.6), FLAT),  # 0.45 m: not close
            ("tree", (150, 11.5, 3.3), FLAT),  # its trunk 0.1 m from the right edge
            ("grass", (20, 10, 3.1), FLAT),
            ("sign", (30, 10, 3.1), FLAT),
            ("rail", (170, 7, -3.2), FLAT),  # below the road
        ],
    )
    c = close_objects(path)
    m = c["at"][:, 0] - 5000
    left = c["side"] == 1
    assert m[left].min() >= 49 and m[left].max() <= 55 and np.allclose(c["gap"][left], 0.2)
    assert np.allclose(m[~left], 150, atol=1) and abs(c["gap"][~left].min() - 0.1) < 0.02
    assert np.allclose(c["at"][:, 1], 7000) and np.allclose(c["ahead"], [1, 0])


def test_a_turned_object_is_measured_by_its_end(tmp_path):
    across = [0.0, np.sin(np.pi / 4), 0.0, np.cos(np.pi / 4)]  # its 4 m go from z -3.25 to -7.25
    c = close_objects(_ir(tmp_path, [("rail", (50, 10, -3.25), across)]))
    assert abs(c["gap"].min() - 0.25) < 0.01 and set(c["side"]) == {1}


def test_an_ir_without_the_roads_line_or_objects_has_none(tmp_path):
    assert close_objects(_ir(tmp_path, [("rail", (50, 10, -3.35), FLAT)], road_line=0)) is None
    assert close_objects(_ir(tmp_path, [])) is None
