"""Painted lines on the tarmac (export/road_lines.py) and the codes of the newer ground materials."""

import numpy as np

from acr_map_generator.core.stage import RoadLinesConfig, RoadsideConfig
from acr_map_generator.core.surfaces import code_materials, mesh_codes
from acr_map_generator.export import road_lines as rl

OX, OY = 500_000.0, 4_500_000.0


def straight(length: float = 400.0, hw: float = 3.0):
    x = np.arange(0.0, length + 1e-9, 2.0)
    return np.column_stack([OX + x, np.full(len(x), OY)]), np.full(len(x), hw)


def arc(radius: float, length: float = 300.0, hw: float = 3.0):
    a = np.arange(0.0, length / radius, 2.0 / radius)
    cl = np.column_stack([OX + radius * np.sin(a), OY + radius * (1 - np.cos(a))])
    return cl, np.full(len(a), hw)


def test_a_straight_tarmac_road_gets_edges_and_a_dashed_centre():
    cl, hw = straight()
    lines = rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig())
    assert lines.left.all() and lines.right.all()
    assert (lines.centre == rl.STYLE["dashed"]).all()
    assert lines.dash == 3.5 and lines.gap == 9.0 and lines.width == 0.12 and lines.inset == 0.15
    assert "centre 400 m dashed" in rl.summary(lines, cl)


def test_no_lines_off_tarmac_or_turned_off():
    cl, hw = straight()
    assert rl.plan_lines(cl, hw, "GravelHard", RoadLinesConfig()) is None
    assert rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig(enabled=False)) is None
    # a mixed stage: lines on its tarmac only
    surf = np.where(np.arange(len(cl)) < 100, "TarmacSmooth", "GravelFine")
    lines = rl.plan_lines(cl, hw, surf, RoadLinesConfig())
    assert lines.left[:100].all() and not lines.left[100:].any() and not lines.centre[100:].any()


def test_a_narrow_road_has_no_centre_line():
    cl, hw = straight(hw=2.2)  # 4.4 m: under centre_min_width_m
    lines = rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig())
    assert lines.left.all() and not lines.centre.any()
    wide = rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig(centre_min_width_m=4.0))
    assert wide.centre.all()


def test_the_centre_line_is_solid_through_tight_bends():
    cl, hw = arc(60.0)
    lines = rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig())
    assert (lines.centre == rl.STYLE["solid"]).all()
    gentle = rl.plan_lines(*arc(400.0), "TarmacSmooth", RoadLinesConfig())
    assert (gentle.centre == rl.STYLE["dashed"]).all()
    # a straight, a tight bend, a straight: solid through the bend and SOLID_EXTEND m either side
    a = np.arange(0.0, np.pi / 2, 2.0 / 50.0)
    bend = np.column_stack([200 + 50 * np.sin(a), 50 * (1 - np.cos(a))])
    run_in = np.column_stack([np.arange(0.0, 200.0, 2.0), np.zeros(100)])
    run_out = bend[-1] + np.column_stack([np.zeros(100), np.arange(2.0, 202.0, 2.0)])
    cl = np.vstack([run_in, bend, run_out]) + [OX, OY]
    lines = rl.plan_lines(cl, np.full(len(cl), 3.0), "TarmacSmooth", RoadLinesConfig())
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl, axis=0).T))]
    solid = s[lines.centre == rl.STYLE["solid"]]
    assert 200 - rl.SOLID_EXTEND - 15 < solid.min() < 200 and 278 < solid.max() < 278 + rl.SOLID_EXTEND + 15
    assert (lines.centre[s < 150] == rl.STYLE["dashed"]).all() and (lines.centre[s > 340] == rl.STYLE["dashed"]).all()
    # or one style all along
    assert not rl.plan_lines(cl, np.full(len(cl), 3.0), "TarmacSmooth", RoadLinesConfig(centre="none")).centre.any()


def test_the_edge_line_breaks_where_a_side_road_leaves():
    cl, hw = straight()
    side = np.array([[OX + 200.0, OY], [OX + 200.0, OY + 60.0]])  # leaves to the left (north) at 200 m
    lines = rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig(), side_roads=[side])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(cl, axis=0).T))]
    assert not lines.left[(s > 195) & (s < 205)].any() and lines.left[(s < 180) | (s > 220)].all()
    assert lines.right.all() and lines.centre.all()  # the other edge and the centre line go on


def test_codes_of_the_new_ground_materials():
    codes, pms = mesh_codes(), code_materials()
    assert codes["ditch_concrete_hard"] == "DitchConcreteHard" and pms["DitchConcreteHard"] == "PM_SurfaceTarmacSmooth"
    assert codes["verge_edge"] == "VergeEdge" and pms["VergeEdge"] == "PM_SurfaceGravelHard"
    assert codes["road_line"] == "RoadLine" and pms["RoadLine"] == "PM_SurfaceTarmacSmooth"
    assert pms["DitchConcrete"] == "PM_SurfaceGravelHard"  # the soft one stays as it was


def test_defaults():
    rs = RoadsideConfig()
    assert rs.ditch_concrete_hard and rs.parapets and rs.rockfaces and rs.guardrail_sea
    assert rs.guardrail_bend_radius_m == 80.0 and rs.guardrail_bend_drop_m == 1.0 and rs.edge_strip_m == 0.4
    assert RoadLinesConfig().enabled and RoadLinesConfig().centre == "auto"


def test_changing_the_painted_lines_makes_the_stage_ir_stale(example_location):
    """[road_lines] is in the stage_ir step's parameters, and its code (export/road_lines.py) in its code list."""
    from acr_map_generator import pipeline
    from acr_map_generator.core import stage as stage_mod

    stages = example_location()
    step = pipeline.BY_NAME["stage_ir"]
    assert "export/road_lines.py" in step.code
    before = step.params(stage_mod.load_stage("x_t"))
    text = (stages / "t.toml").read_text(encoding="utf-8")
    (stages / "t.toml").write_text(text + "\n[road_lines]\nenabled = false\n", encoding="utf-8")
    assert step.params(stage_mod.load_stage("x_t")) != before


def test_no_edge_line_along_a_kerb():
    cl, hw = straight()
    paved = {"left": np.arange(len(cl)) < 50, "right": np.zeros(len(cl), bool)}
    lines = rl.plan_lines(cl, hw, "TarmacSmooth", RoadLinesConfig(), paved=paved)
    assert not lines.left[:50].any() and lines.left[50:].all() and lines.right.all()
    assert (lines.centre == rl.STYLE["dashed"]).all()
