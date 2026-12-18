"""The stage's other ways to drive it ([[variants]]): shorter, and the other direction (a straight road, plain numbers)."""

import json
import tomllib

import numpy as np
import pytest
from test_stage import CL, VALID, S, _at, _stage

from acr_map_generator.core.placement import PlacementError, TimingPlan
from acr_map_generator.core.stage import StageError, parse_stage
from acr_map_generator.core.variants import STOP_ROOM
from acr_map_generator.export import stage_ir, variants


def _road() -> stage_ir._Road:
    """The 3 km road due north: 2 m wide on its left, 3 m on its right, climbing 1 %, leaning."""
    n = len(S)
    cl = np.column_stack([CL, 100 + S * 0.01])
    hl, hr = np.full(n, 2.0), np.full(n, 3.0)
    return stage_ir._Road({"properties": {}}, cl, hl, hr, (hl + hr) / 2, np.full(n, 0.02), np.zeros(n), S)


def _main(start=200.0, finish=2700.0, stop=2800.0, s0=0.0, s1=2950.0) -> stage_ir._Section:
    plan = TimingPlan(start, [], finish, stop)
    return stage_ir._Section(plan, start, start, [1000.0, 1800.0], finish, s0, s1)


def _variant(text: str) -> str:
    return f"[[variants]]\n{text}\n"


def _placed(text: str, main=None) -> variants.Drive:
    return variants.place_variants(_stage(_variant(text)), _road(), main or _main())[0]


def test_a_short_one_keeps_the_stages_direction():
    d = _placed(f'name = "short"\nstart = {_at(1000)}\nfinish = {_at(2000)}')
    assert (d.sec.start, d.sec.finish) == (pytest.approx(1000, abs=0.1), pytest.approx(2000, abs=0.1))
    assert d.sec.splits == [pytest.approx(1333.3, abs=0.2), pytest.approx(1666.7, abs=0.2)]
    assert d.sec.s0 == pytest.approx(850, abs=0.1) and d.sec.s1 == pytest.approx(2150, abs=0.1)
    assert d.sec.plan.stop is None  # its finish moved: the full stage's stop is not its own
    d = _placed(f'name = "second_half"\nstart = {_at(1500)}')  # the rest as the full stage
    assert (d.sec.finish, d.sec.plan.stop, d.sec.s1) == (2700.0, 2800.0, 2950.0)


def test_the_other_direction_by_itself():
    """Without points: from the full stage's finish to its start, each moved where the road leaves too little room."""
    d = _placed('name = "reverse"\nreverse = true')
    assert d.sec.start == 300.0  # the full stage's finish, 300 m from the road's end; 250 m of road built before it
    assert d.sec.finish == 2800.0 and d.sec.s1 == 2950.0  # its start, 2800 m from there, 200 m of road after it
    short = _placed('name = "reverse"\nreverse = true', _main(start=90.0, finish=2950.0, stop=None, s1=3000.0))
    assert short.sec.start == 80.0  # 50 m of road past the finish: the start stands 80 m in
    assert short.sec.finish == 3000.0 - STOP_ROOM


def test_a_short_one_in_reverse():
    d = _placed(f'name = "x"\nreverse = true\nstart = {_at(2000)}\nfinish = {_at(1000)}')
    assert (d.sec.start, d.sec.finish) == (pytest.approx(1000, abs=0.1), pytest.approx(2000, abs=0.1))


@pytest.mark.parametrize(
    ("text", "says"),
    [
        (f'name = "x"\nstart = {_at(2000)}\nfinish = {_at(1000)}', "out of order along the route"),
        (f'name = "x"\nreverse = true\nstart = {_at(1000)}\nfinish = {_at(2000)}', "out of order from the route's end"),
        (f'name = "x"\nstart = {_at(40)}', "40 m of the stage's road before its start"),
        (f'name = "x"\nfinish = {_at(2900)}', "50 m of the stage's road after its finish"),
        (f'name = "x"\nfinish = {_at(300)}', "100 m from start to finish"),
        (f'name = "x"\nreverse = true\nstart = {_at(2900)}', "50 m of the stage's road before its start"),
        (f'name = "x"\nstart = {_at(1000, off=60)}', "further than 30 m"),
    ],
)
def test_points_that_do_not_fit_are_said(text, says):
    with pytest.raises(PlacementError, match=says):
        _placed(text, _main(stop=None) if "2900)}" in text else None)


def test_the_road_turned_round():
    road = _road()
    back = variants.reversed_road(road)
    assert back.s[0] == 0 and np.all(np.diff(back.s) > 0)
    assert np.allclose(back.cl[0], road.cl[-1])
    assert back.hl[0] == 3.0 and back.hr[0] == 2.0  # its left is the road's right
    sec = _placed('name = "reverse"\nreverse = true').sec
    frame = stage_ir.Frame(float(CL[0, 0]), float(CL[0, 1]))
    x, y = frame.to_stage(back.cl[:, 0], back.cl[:, 1])
    g = stage_ir._gates(back, sec, np.column_stack([x, y, back.cl[:, 2]]))  # checks the side of `right` itself
    x, y = frame.to_stage(road.cl[:, 0], road.cl[:, 1])
    m = _main()
    f = stage_ir._gates(road, m, np.column_stack([x, y, road.cl[:, 2]]))
    # the same edges of the same road: a reversed gate's left is the forward gate's right, its height too
    i, j = g.at(1500.0), f.at(1500.0)
    assert np.allclose(g.left[i], f.right[j], atol=0.01) and np.allclose(g.right[i], f.left[j], atol=0.01)


def test_surfaces_in_the_order_they_are_driven():
    runs = [
        {"from_m": 0.0, "to_m": 1000.0, "surface": "TarmacSmooth"},
        {"from_m": 1000.0, "to_m": 3000.0, "surface": "GravelFine"},
    ]
    assert variants.reversed_runs(runs, 3000.0) == [
        {"from_m": 0.0, "to_m": 2000.0, "surface": "GravelFine"},
        {"from_m": 2000.0, "to_m": 3000.0, "surface": "TarmacSmooth"},
    ]


def test_the_files_written(tmp_path):
    text = _variant('name = "reverse"\nlabel = "Coast to hill"\nreverse = true') + _variant(
        f'name = "short_one"\nstart = {_at(1000)}\nfinish = {_at(2000)}'
    )
    lon_lat = f'[[route.surfaces]]\nsurface = "GravelFine"\n{_at(1000)[2:-2].replace(", ", chr(10))}\n'
    st = _stage(lon_lat + text)
    frame = stage_ir.Frame(float(CL[0, 0]), float(CL[0, 1]))
    ir = {"schema": "acrxs/stage-ir", "version": 2, "id": "t", "name": "T", "location": {}, "track_type": "point_to_point",
          "coordinates": {"frame": "f"}}  # fmt: skip
    runs = st.surface_runs(0.0, float(S[-1]), CL[:, :2], S)
    drives = variants.place_variants(st, _road(), _main())
    listed = variants.write_variants(st, tmp_path, ir, _main(), runs, drives, frame, stage_ir.DEFAULT_SURFACES)
    assert [(x["name"], x["label"], x["reverse"]) for x in listed] == [
        ("reverse", "Coast to hill", True),
        ("short_one", "Short one", False),
    ]
    back = json.loads((tmp_path / listed[0]["file"]).read_text(encoding="utf-8"))
    assert back["name"] == "Coast to hill" and back["length_m"] == 2500.0 and back["direction"] == "reverse"
    assert len(back["gates"]) == len(back["centreline"])
    assert back["timing"][0]["type"] == "start" and back["timing"][-1]["distance_from_start"] == 2500.0
    north = [p[2] for p in back["centreline"]]  # z = south: it drives south
    assert all(b > a for a, b in zip(north, north[1:]))
    assert [x["surface"] for x in back["surface_segments"]] == ["GravelFine", "TarmacSmooth"]
    assert json.loads((tmp_path / listed[1]["file"]).read_text(encoding="utf-8"))["name"] == "T (Short one)"
    short = json.loads((tmp_path / listed[1]["file"]).read_text(encoding="utf-8"))
    # where each is on the full stage's road, by its distances: the reversed one from past to when
    assert back["variant"]["road_m"][0] - back["variant"]["road_m"][1] == pytest.approx(
        back["total_distance_m"], abs=0.01
    )
    a, b = short["variant"]["road_m"]
    assert a == pytest.approx(1000 - variants.BEFORE - _main().s0, abs=1) and b - a == pytest.approx(
        short["total_distance_m"]
    )
    assert short["length_m"] == pytest.approx(1000, abs=0.1) and {x["surface"] for x in short["surface_segments"]} == {
        "TarmacSmooth",
        "GravelFine",
    }


@pytest.mark.parametrize(
    ("text", "says"),
    [
        (_variant('name = "x"'), "is the full stage"),
        (_variant('name = "full"\nreverse = true'), "'full' is the stage itself"),
        (_variant('name = "a"\nreverse = true') * 2, "duplicate variant names"),
        ("".join(_variant(f'name = "v{i}"\nreverse = true') for i in range(4)), "at most 3"),
        (_variant(f'name = "x"\nreverse = true\nsplits = [{_at(1000)}]'), "no splits, or two or more"),
    ],
)
def test_stage_files_that_are_refused(text, says):
    with pytest.raises(StageError, match=says):
        parse_stage(VALID.replace("[export.stage_ir]", text + "[export.stage_ir]"))


def test_a_stage_without_variants_is_not_built_again():
    from acr_map_generator.pipeline import _stage_params

    assert "variants" not in _stage_params(_stage(""))
    assert _stage_params(_stage(_variant('name = "r"\nreverse = true')))["variants"][0]["name"] == "r"


# --- the app's editing (core/variants.py) ---


def _set(text: str, *vs: dict) -> str:
    from acr_map_generator.core.variants import set_text

    return set_text(text, list(vs))


def _pt(m: float) -> dict:
    return tomllib.loads(f"p = {_at(m)}")["p"]


def test_the_app_writes_them_into_the_stage_file():
    base = '[route]\nsurface = "x"  # kept\n\n[terrain]\n'
    text = _set(
        base,
        {"reverse": True, "label": ""},
        {"reverse": False, "label": 'A "short" one', "start": _pt(1000), "finish": _pt(2000)},
    )
    got = tomllib.loads(text)["variants"]
    assert [v["name"] for v in got] == ["reverse", "short"]  # named by what they are
    assert got[0] == {"name": "reverse", "reverse": True}
    assert got[1]["label"] == 'A "short" one' and got[1]["start"] == pytest.approx(_pt(1000))
    assert "# kept" in text and text.index("[[variants]]") < text.index("[terrain]")
    again = _set(text, *got, {"reverse": True})
    assert [v["name"] for v in tomllib.loads(again)["variants"]] == ["reverse", "short", "reverse_2"]
    turned = {"start": _pt(2000), "splits": [], "finish": _pt(1000), "turned_of": "short"}
    back = tomllib.loads(_set(text, got[1], {"reverse": True, **turned}))["variants"][1]
    assert back["name"] == "short_reverse" and "turned_of" not in back
    assert tomllib.loads(_set(again)) == tomllib.loads(base)  # none: the tables go
    assert _set(base) == base


def test_calls_changed_by_hand_stay_with_their_variant():
    text = (
        '[[variants]]\nname = "reverse"\nreverse = true\n\n[[variants.pacenotes]]\nat = [2.5, 48.5]\nseverity = "4"\n'
    )
    got = tomllib.loads(_set(text, {"name": "reverse", "reverse": True, "label": "Down"}))["variants"]
    assert got == [
        {"name": "reverse", "reverse": True, "label": "Down", "pacenotes": [{"at": [2.5, 48.5], "severity": "4"}]}
    ]


def test_the_app_refuses_what_the_build_would():
    with pytest.raises(StageError, match="full stage"):
        _set("", {"reverse": False})
    with pytest.raises(StageError, match="at most 3"):
        _set("", *({"reverse": True} for _ in range(4)))


def test_the_apps_view_places_them_as_the_build_does():
    from acr_map_generator.core.variants import view

    st = _stage(
        _variant('name = "reverse"\nreverse = true')
        + _variant(f'name = "x"\nstart = {_at(1000)}\nfinish = {_at(1100)}')
    )
    coords = [[_pt(m)["lon"], _pt(m)["lat"]] for m in range(0, 3001, 100)]
    marks = [{"timing": n, **_pt(m)} for n, m in (("start", 200), ("finish", 2700), ("stop", 2800))]
    back, tight = view(st.config.variants, coords, marks, st.area.crs)["variants"]
    built = _placed('name = "reverse"\nreverse = true').sec
    assert back["length_m"] == pytest.approx(built.finish - built.start, abs=1)
    assert back["points"]["start"] == pytest.approx([_pt(2700)["lon"], _pt(2700)["lat"]], abs=1e-5)
    assert back["line"][0] == pytest.approx(back["points"]["start"]) and back["given"] == [] and back["error"] is None
    assert tight["given"] == ["start", "finish"] and "100 m from start to finish" in tight["error"]


def test_they_wait_in_the_draft_until_save():
    from acr_map_generator.core.stage import with_terrain

    base = '[route]\nsurface = "x"\n\n[terrain]\n'
    draft = _set(base, {"reverse": True})
    assert tomllib.loads(with_terrain(base, draft))["variants"] == [{"name": "reverse", "reverse": True}]
    assert tomllib.loads(with_terrain(draft, base)) == tomllib.loads(base)  # taken out in the draft: out on Save


# --- their calls in the Pacenotes step ---


def _with_centreline(folder, monkeypatch):
    """The example stage with its line as the one the build uses (the manifest's centreline), in the stage's CRS."""
    import json

    from pyproj import Transformer

    from acr_map_generator.builds import pacenotes as bp
    from acr_map_generator.core import stage as stage_mod

    st = stage_mod.load_stage("x_t")
    route = json.loads((folder / "t.route.geojson").read_text(encoding="utf-8"))
    lonlat = next(f for f in route["features"] if f["geometry"]["type"] == "LineString")["geometry"]["coordinates"]
    t = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    xyz = [[*t.transform(p[0], p[1]), 0.0] for p in lonlat]
    path = folder / "centreline.geojson"
    feature = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": xyz}, "properties": {}}
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}))
    monkeypatch.setattr(bp.manifest, "layer_path", lambda area, kind: path)


def test_a_variants_calls_are_its_own(example_location, monkeypatch):
    from acr_map_generator import builds
    from acr_map_generator.builds import pacenotes as bp
    from acr_map_generator.core import stage as stage_mod

    folder = example_location()
    toml = folder / "t.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[[variants]]\nname = "reverse"\nreverse = true\n', encoding="utf-8"
    )
    _with_centreline(folder, monkeypatch)
    full, back = builds.pacenote_view("x_t"), builds.pacenote_view("x_t", "reverse")
    assert full["variants"] == [{"name": "reverse", "title": "Reverse", "reverse": True}] and full["variant"] is None
    assert back["variant"]["reverse"] and not back.get("error") and back["calls"]
    assert back["line"][0] == pytest.approx(full["line"][-1], abs=1e-4)  # driven from the end
    length = len(full["line_z"]) * 4
    assert back["start_m"] >= length - full["finish_m"] - 5  # its start where the full stage finishes
    assert builds.pacenote_view("x_t", "nope")["error"] == "no variant 'nope'"

    # a corner turns the other way driven from the end, and a new call there says so
    c = next(c for c in full["calls"] if c["kind"] == "corner" and c["angle"] > 40)
    ahead, behind = bp.pacenote_guess("x_t", tuple(c["mid"])), bp.pacenote_guess("x_t", tuple(c["mid"]), "reverse")
    assert {ahead["direction"], behind["direction"]} == {"left", "right"}

    # its edits: in the draft until Save, then beside the stage file; the full stage's calls stay as they were
    mine = [{"at": c["mid"], "severity": "1"}]
    bp.change_variant_pacenote_edits("x_t", "reverse", mine)
    assert builds.unsaved_pacenotes() == ["x_t"] and stage_mod.load_stage("x_t").config.variants[0].pacenotes == []
    back = builds.pacenote_view("x_t", "reverse")
    assert [e["severity"] for e in back["edits"]] == ["1"]
    assert any(x.get("edit_index") == 0 and x["severity"] == "1" for x in back["calls"])
    assert not any(x.get("edited") for x in builds.pacenote_view("x_t")["calls"])
    builds.save_pacenote_drafts(["x_t"])
    assert [e.severity for e in stage_mod.load_stage("x_t").config.variants[0].pacenotes] == ["1"]
    assert stage_mod.load_stage("x_t").config.pacenotes.edits == []
    bp.change_variant_pacenote_edits("x_t", "reverse", [])
    assert builds.unsaved_pacenotes() == ["x_t"]
    bp.change_variant_pacenote_edits("x_t", "reverse", mine)  # back as saved (Ctrl+Z): no draft
    assert builds.unsaved_pacenotes() == []
    # the full stage's own changes keep the variant's
    builds.change_pacenote_edits("x_t", [{"at": c["mid"], "severity": "6"}])
    builds.save_pacenote_drafts(["x_t"])
    cfg = stage_mod.load_stage("x_t").config
    assert [e.severity for e in cfg.pacenotes.edits] == ["6"]
    assert [e.severity for e in cfg.variants[0].pacenotes] == ["1"]


def test_a_short_one_driven_the_same_way_has_the_full_stages_edits_under_its_own(example_location, monkeypatch):
    from acr_map_generator import builds
    from acr_map_generator.builds import pacenotes as bp

    folder = example_location()
    _with_centreline(folder, monkeypatch)
    full = builds.pacenote_view("x_t")
    corners = [c for c in full["calls"] if c["kind"] == "corner"]
    a, b = corners[len(corners) // 4], corners[3 * len(corners) // 4]
    start, finish = full["calls"][full["calls"].index(a) - 1]["read"], b["read"]
    toml = folder / "t.toml"
    point = lambda p: f"{{ lat = {p[1]}, lon = {p[0]} }}"  # noqa: E731
    text = f'\n[[variants]]\nname = "short"\nstart = {point(start)}\nfinish = {point(finish)}\n'
    toml.write_text(toml.read_text(encoding="utf-8") + text, encoding="utf-8")
    builds.change_pacenote_edits("x_t", [{"at": a["mid"], "severity": "1"}])
    short = builds.pacenote_view("x_t", "short")
    assert not short.get("error") and short["start_m"] > full["start_m"] and short["finish_m"] < full["finish_m"]
    under = next(x for x in short["calls"] if x.get("s0_m") == a["s0_m"])
    assert under["severity"] == "1" and under["edited"] and "edit_index" not in under and short["edits"] == []
    bp.change_variant_pacenote_edits("x_t", "short", [{"at": a["mid"], "severity": "2"}])
    over = next(x for x in builds.pacenote_view("x_t", "short")["calls"] if x.get("s0_m") == a["s0_m"])
    assert over["severity"] == "2" and over["edit_index"] == 0  # its own, over the full stage's


def _view(*given, start=200.0, finish=2700.0, stop=None):
    """core.variants.view on the 3 km line: each given is (reverse, {point: m along the route})."""
    from pyproj import Transformer

    from acr_map_generator.core import variants as cv
    from acr_map_generator.core.stage import StageVariant

    t = Transformer.from_crs("EPSG:25831", "EPSG:4326", always_xy=True)

    def lonlat(m):
        return [float(c) for c in t.transform(350000.0, 4560000.0 + m)]

    def point(m):
        return dict(zip(("lon", "lat"), lonlat(m)))

    vs = [
        StageVariant(name=f"v{i}", reverse=rev, **{n: [point(x) for x in m] if n == "splits" else point(m) for n, m in at.items()})
        for i, (rev, at) in enumerate(given)
    ]  # fmt: skip
    main = {"start": start, "finish": finish, "stop": stop}
    marks = [{"timing": n} | point(m) for n, m in main.items() if m is not None]
    seen = cv.view(vs, [lonlat(m) for m in range(0, 3001, 10)], marks, "EPSG:25831")
    assert seen["full_m"] == pytest.approx(finish - start, abs=0.5)
    got = seen["variants"]
    back = Transformer.from_crs("EPSG:4326", "EPSG:25831", always_xy=True)
    for v in got:
        t = v["turned"]
        v["turned_m"] = [
            back.transform(p["lon"], p["lat"])[1] - 4560000.0 for p in (t["start"], *t["splits"], t["finish"])
        ]
        v["limits_m"] = {n: [x * 3000 for x in r] for n, r in v["limits"].items()}
    return got


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("stop", [None, 2800.0])
@pytest.mark.parametrize("splits", [[], [1300.0, 1700.0]])
def test_a_point_dragged_to_its_limit_can_be_built(reverse, stop, splits):
    at = {"start": 2000.0, "finish": 1000.0} if reverse else {"start": 1000.0, "finish": 2000.0}
    if splits:
        at["splits"] = splits[::-1] if reverse else splits
    (v,) = _view((reverse, at), stop=stop)
    assert v["error"] is None and set(v["limits"]) == set(v["points"])
    for n, ends in v["limits_m"].items():
        assert ends[0] < ends[1]
        for m in ends:
            moved = dict(at)
            if n.startswith("split"):
                moved["splits"] = [m if i == int(n[6:]) - 1 else x for i, x in enumerate(at["splits"])]
            else:
                moved[n] = m
            assert _view((reverse, moved), stop=stop)[0]["error"] is None, (n, m)


def test_limits_reach_the_ends_of_the_road():
    (v,) = _view((False, {"start": 1000.0, "finish": 2000.0}))
    assert v["limits_m"]["start"] == pytest.approx([90, 1790], abs=1)  # 80 m of road before it, 200 m to the finish
    assert v["limits_m"]["finish"] == pytest.approx(
        [1210, 2700], abs=1
    )  # the road is built 150 m past 2700: 140 after it
    (v,) = _view((False, {"start": 2500.0, "finish": 1000.0}))
    assert v["error"] and v["limits_m"]["start"] == pytest.approx([90, 790], abs=1)  # back to where it can be built
    (v,) = _view((False, {"start": 1000.0, "finish": 200.0}))  # no place before that finish: along the whole road
    assert v["error"] and v["limits_m"]["start"] == pytest.approx([90, 2700], abs=1)


def test_the_same_part_the_other_way():
    (v,) = _view((False, {"start": 1000.0, "finish": 2000.0, "splits": [1300.0, 1700.0]}))
    assert v["turned_m"] == pytest.approx([2000, 1700, 1300, 1000], abs=0.5)
    assert not v["has_turned"]
    # one that starts near the road's beginning: turned, its finish needs more road after it
    (v,) = _view((False, {"start": 90.0, "finish": 2000.0}))
    assert v["turned_m"][-1] == pytest.approx(150, abs=0.5)
    turned = {"start": v["turned_m"][0], "finish": v["turned_m"][-1]}
    a, b = _view((False, {"start": 90.0, "finish": 2000.0}), (True, turned))
    assert b["error"] is None and a["has_turned"] and b["has_turned"]
    (v,) = _view((True, {}))
    assert v["has_turned"]  # the stage itself
