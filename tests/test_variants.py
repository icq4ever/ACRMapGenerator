"""The stage's other ways to drive it ([[variants]]): shorter, and the other direction (a straight road, plain numbers)."""

import json
import tomllib

import numpy as np
import pytest
from test_stage import CL, VALID, S, _at, _stage

from acr_map_generator.core.placement import PlacementError, TimingPlan
from acr_map_generator.core.stage import MAX_VARIANTS, StageError, parse_stage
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
        (
            "".join(_variant(f'name = "v{i}"\nreverse = true') for i in range(MAX_VARIANTS + 1)),
            f"at most {MAX_VARIANTS}",
        ),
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


def test_every_new_variant_gets_a_name_up_to_the_most():
    text = _set("", *({"reverse": True} for _ in range(MAX_VARIANTS)))
    names = [v["name"] for v in tomllib.loads(text)["variants"]]
    assert names == ["reverse", *(f"reverse_{i}" for i in range(2, MAX_VARIANTS + 1))]


def test_a_new_variant_does_not_take_a_removed_ones_calls():
    from acr_map_generator.core.variants import set_text

    text = (
        '[[variants]]\nname = "reverse"\nreverse = true\n\n[[variants.pacenotes]]\nat = [2.5, 48.5]\nseverity = "4"\n'
    )
    got = tomllib.loads(_set(text, {"reverse": True}))["variants"]  # removed, and a new one added in the same edit
    assert got == [{"name": "reverse_2", "reverse": True}]
    # nor a name calls are kept under in the pacenotes file (reserved), the removed one's long gone from the text
    got = tomllib.loads(set_text("", [{"reverse": True}], reserved={"reverse"}))["variants"]
    assert got == [{"name": "reverse_2", "reverse": True}]


def test_a_removed_one_comes_back_with_its_calls_on_undo():
    from acr_map_generator.core.variants import set_text

    calls = [{"at": [2.5, 48.5], "severity": "4"}]
    text = '[[variants]]\nname = "reverse"\nlabel = "Down"\nreverse = true\n\n[[variants.pacenotes]]\nat = [2.5, 48.5]\nseverity = "4"\n'
    was = tomllib.loads(text)["variants"]
    gone = set_text(text, [], reserved={"reverse"})  # removed; its calls kept under its name in the pacenotes file
    assert "variants" not in tomllib.loads(gone)
    # Ctrl+Z: the same one as the app had it, its name, label and calls with it, though the name is reserved
    back = set_text(
        gone, [{"name": "reverse", "label": "Down", "reverse": True, "pacenotes": calls}], reserved={"reverse"}
    )
    assert tomllib.loads(back)["variants"] == was
    # one the text still has keeps the calls it has there, not those it is given
    same = set_text(text, [{"name": "reverse", "reverse": True, "pacenotes": []}])
    assert tomllib.loads(same)["variants"][0]["pacenotes"] == calls
    # a new one (no name) takes none of what it is given
    new = set_text(gone, [{"reverse": True, "pacenotes": calls}], reserved={"reverse"})
    assert tomllib.loads(new)["variants"] == [{"name": "reverse_2", "reverse": True}]


_SIGN = {"kind": "start", "at": [2.5, 48.5], "heading": 10.0}


def test_a_variants_own_rally_day_items_stay_with_its_name():
    from acr_map_generator.core.variants import set_rally, set_text

    text = (
        '[[variants]]\nname = "reverse"\nreverse = true\n\n[[variants]]\nname = "short"\nreverse = true\nlabel = "S"\n'
    )
    mine = set_rally(text, "reverse", [_SIGN, {"kind": "ambulance", "at": [2.6, 48.5], "heading": 0.0}])
    got = tomllib.loads(mine)["variants"]
    assert [x["kind"] for x in got[0]["rally"]] == ["start", "ambulance"] and "rally" not in got[1]
    assert parse_stage(VALID.replace("[export.stage_ir]", mine + "\n[export.stage_ir]")).variants[0].rally[0].kind
    assert tomllib.loads(set_rally(mine, "reverse", []))["variants"][0]["rally"] == []  # emptied: kept as such
    assert "rally" not in tomllib.loads(set_rally(mine, "reverse", None))["variants"][0]  # none placed
    # Route's edits (a label, a point) keep the text's, whatever they are given
    edited = tomllib.loads(set_text(mine, [{"name": "reverse", "reverse": True, "label": "Down", "rally": []}]))
    assert [x["kind"] for x in edited["variants"][0]["rally"]] == ["start", "ambulance"]
    # removed, then brought back by Undo with the items view() gave
    gone = set_text(mine, [])
    back = set_text(gone, [{"name": "reverse", "reverse": True, "rally": got[0]["rally"]}])
    assert tomllib.loads(back)["variants"][0]["rally"] == got[0]["rally"]
    # a new one takes none, though it is given some
    new = set_text(gone, [{"reverse": True, "rally": got[0]["rally"]}])
    assert tomllib.loads(new)["variants"] == [{"name": "reverse", "reverse": True}]
    with pytest.raises(StageError, match="no variant 'long'"):
        set_rally(text, "long", [])
    with pytest.raises(StageError, match="spectator, tape stand once for every drive"):
        set_rally(
            text, "reverse", [{"kind": "spectator", "at": [2.5, 48.5]}, {"kind": "tape", "line": [[2, 48], [2.1, 48]]}]
        )


def test_a_variants_own_cameras_stay_with_its_name():
    """5 · Cameras (#537): a variant's own cameras set by hand, in its [[variants]] entry; none: the full stage's."""
    from acr_map_generator.core.replay import ReplayConfig, hand_of
    from acr_map_generator.core.variants import set_rally, set_replay, set_text

    text = '[[variants]]\nname = "reverse"\nreverse = true\n\n[[variants]]\nname = "short"\nreverse = true\n'
    hand = ReplayConfig(cameras=[{"at": (2.5, 48.5), "over_road": 3.0}], off=[(2.6, 48.5)])
    mine = set_replay(text, "reverse", hand)
    got = tomllib.loads(mine)["variants"]
    assert ReplayConfig(**got[0]["replay"]) == hand and "replay" not in got[1]
    with_rally = set_rally(mine, "reverse", [_SIGN])  # its rally items, beside its cameras
    assert ReplayConfig(**tomllib.loads(with_rally)["variants"][0]["replay"]) == hand
    cfg = parse_stage(VALID.replace("[export.stage_ir]", with_rally + "\n[export.stage_ir]"))
    assert hand_of(cfg, "reverse") == hand and hand_of(cfg, "short") is cfg.replay and hand_of(cfg) is cfg.replay
    # emptied (Place all again): its own, none set; None: the full stage's again
    assert tomllib.loads(set_replay(mine, "reverse", ReplayConfig()))["variants"][0]["replay"] == {}
    assert "replay" not in tomllib.loads(set_replay(mine, "reverse", None))["variants"][0]
    # Route's edits keep it; removed, then brought back by Undo with what view() gave; a new one takes none
    edited = tomllib.loads(set_text(mine, [{"name": "reverse", "reverse": True, "label": "Down"}]))
    assert ReplayConfig(**edited["variants"][0]["replay"]) == hand
    gone = set_text(mine, [])
    back = set_text(gone, [{"name": "reverse", "reverse": True, "replay": got[0]["replay"]}])
    assert tomllib.loads(back)["variants"][0]["replay"] == got[0]["replay"]
    assert "replay" not in tomllib.loads(set_text(gone, [{"reverse": True, "replay": got[0]["replay"]}]))["variants"][0]
    with pytest.raises(StageError, match="no variant 'long'"):
        set_replay(text, "long", hand)


def test_the_apps_view_gives_a_variants_own_items_for_undo():
    from acr_map_generator.core.variants import set_rally, view

    st = _stage(set_rally(_variant('name = "reverse"\nreverse = true'), "reverse", [_SIGN]))
    coords = [[_pt(m)["lon"], _pt(m)["lat"]] for m in range(0, 3001, 100)]
    (seen,) = view(st.config.variants, coords, [], st.area.crs)["variants"]
    assert seen["rally"] == [_SIGN]
    (none,) = view(_stage(_variant('name = "reverse"\nreverse = true')).config.variants, coords, [], st.area.crs)[
        "variants"
    ]
    assert none["rally"] is None


def test_the_app_refuses_what_the_build_would():
    with pytest.raises(StageError, match="full stage"):
        _set("", {"reverse": False})
    with pytest.raises(StageError, match=f"at most {MAX_VARIANTS}"):
        _set("", *({"reverse": True} for _ in range(MAX_VARIANTS + 1)))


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
    assert back["pacenotes"] == [] and tight["pacenotes"] == []
    st = _stage(
        _variant('name = "reverse"\nreverse = true\n\n[[variants.pacenotes]]\nat = [2.5, 48.5]\nseverity = "4"')
    )
    (seen,) = view(st.config.variants, coords, marks, st.area.crs)["variants"]
    assert seen["pacenotes"] == [{"at": [2.5, 48.5], "severity": "4"}]  # as set_text takes them back (Undo of Remove)


def test_one_split_is_kept_while_they_are_added_and_left_out_by_the_build(capsys):
    # the app adds a variant's splits one at a time; one alone is built as none, as the full stage's one placemark
    st = _stage(_variant(f'name = "x"\nreverse = true\nsplits = [{_at(1000)}]'))
    assert len(st.config.variants[0].splits) == 1
    sec = _placed(f'name = "x"\nreverse = true\nsplits = [{_at(1000)}]').sec
    assert sec.plan.splits == []
    assert sec.splits == pytest.approx([sec.start + (sec.finish - sec.start) * k / 3 for k in (1, 2)])
    assert "one split: left out" in capsys.readouterr().out


def test_a_new_one_the_other_way_takes_the_full_stages_splits_turned_round():
    # as the game's own reversed stages: the same splits, numbered in the order they are driven
    from acr_map_generator.core.variants import view

    st = _stage("")
    coords = [[_pt(m)["lon"], _pt(m)["lat"]] for m in range(0, 3001, 100)]
    timing = (("start", 200), ("split", 1000), ("split", 2000), ("finish", 2700), ("stop", 2800))
    marks = [{"timing": n, **_pt(m)} for n, m in timing] + [{"timing": None, "surface": "Tarmac", **_pt(1500)}]
    got = view(st.config.variants, coords, marks, st.area.crs)["full_turned_splits"]
    want = [_pt(m) for m in (2000, 1000)]
    assert [p["lon"] for p in got] == pytest.approx([p["lon"] for p in want], abs=1e-5)
    assert [p["lat"] for p in got] == pytest.approx([p["lat"] for p in want], abs=1e-5)
    no_splits = [x for x in marks if x["timing"] != "split"]
    assert view(st.config.variants, coords, no_splits, st.area.crs)["full_turned_splits"] == []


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


def test_the_road_tilts_the_other_way_for_the_other_direction(example_location, monkeypatch):
    """Bad camber is suggested in the same corners both ways: the road's slope and the corner both turn round."""
    import json

    from acr_map_generator import builds

    folder = example_location()
    toml = folder / "t.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[[variants]]\nname = "reverse"\nreverse = true\n', encoding="utf-8"
    )
    _with_centreline(folder, monkeypatch)
    path = folder / "centreline.geojson"
    line = json.loads(path.read_text(encoding="utf-8"))
    points = len(line["features"][0]["geometry"]["coordinates"])
    line["features"][0]["properties"]["crossfall"] = [0.08] * points  # the left side higher
    path.write_text(json.dumps(line), encoding="utf-8")

    def tilted(variant=None):
        calls = [c for c in builds.pacenote_view("x_t", variant)["calls"] if c["kind"] == "corner"]
        assert {c["direction"] for c in calls} == {"left", "right"}
        return {c["direction"] for c in calls if any(h["word"] == "BadCamber" for h in c.get("suggest_words", []))}

    assert tilted() == {"left"} and tilted("reverse") == {"right"}


def test_an_edge_drawn_by_hand_changes_the_width_the_calls_go_by(example_location, monkeypatch):
    import json

    from pyproj import Transformer

    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    folder = example_location()
    _with_centreline(folder, monkeypatch)

    def words():
        view = builds.pacenote_view("x_t")
        return {h["word"] for h in [*view["hints"], *(h for c in view["calls"] for h in c.get("suggest_words", []))]}

    assert not words() & {"Narrows", "Widens"}
    # half way, for some 150 m, the left edge 0.4 m from the line and the right one where it was
    view = builds.pacenote_view("x_t")
    k = len(view["line"]) // 2
    route = folder / "t.route.geojson"
    data = json.loads(route.read_text(encoding="utf-8"))
    t = Transformer.from_crs("EPSG:4326", stage_mod.load_stage("x_t").area.crs, always_xy=True)
    xy = np.column_stack(t.transform(*np.array(view["line"][k : k + 38]).T))
    ahead = np.gradient(xy, axis=0)
    left = np.column_stack([-ahead[:, 1], ahead[:, 0]]) / np.hypot(*ahead.T)[:, None]
    edge = np.column_stack(t.transform(*(xy + 0.4 * left).T, direction="INVERSE"))
    data["features"].append(
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": edge.tolist()},
            "properties": {"role": "edge", "side": "left"},
        }
    )
    route.write_text(json.dumps(data), encoding="utf-8")
    assert {"Narrows", "Widens"} <= words()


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
    assert all(full["start_m"] < m < full["finish_m"] for m in full["splits_m"]) and back["splits_m"] == []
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

    # removed in Route (the stage file without it): its name stays taken while calls are kept under it, for a new one
    # to get another and not those calls
    toml.write_text(toml.read_text(encoding="utf-8").split("[[variants]]")[0], encoding="utf-8")
    assert stage_mod.load_stage("x_t").config.variants == [] and bp.variant_edit_names("x_t") == {"reverse"}


def test_the_pacenotes_step_lists_them_as_route_has_them_before_save(example_location, monkeypatch):
    from acr_map_generator import builds
    from acr_map_generator.builds import pacenotes as bp
    from acr_map_generator.core import stage as stage_mod

    folder = example_location()
    _with_centreline(folder, monkeypatch)
    # added in Route, not saved: listed, its calls shown and changed, the stage file as it was
    stage_mod.edit_terrain("x_t", lambda text: _set(text, {"reverse": True}))
    assert stage_mod.load_stage("x_t").config.variants == []
    full, back = builds.pacenote_view("x_t"), builds.pacenote_view("x_t", "reverse")
    assert full["variants"] == [{"name": "reverse", "title": "Reverse", "reverse": True}]
    assert back["variant"]["reverse"] and not back.get("error") and back["calls"]
    c = next(c for c in full["calls"] if c["kind"] == "corner" and c["angle"] > 40)
    ahead, behind = bp.pacenote_guess("x_t", tuple(c["mid"])), bp.pacenote_guess("x_t", tuple(c["mid"]), "reverse")
    assert {ahead["direction"], behind["direction"]} == {"left", "right"}
    bp.change_variant_pacenote_edits("x_t", "reverse", [{"at": c["mid"], "severity": "1"}])
    assert [e["severity"] for e in builds.pacenote_view("x_t", "reverse")["edits"]] == ["1"]

    # removed in Route again, not saved: no longer listed, and the one shown says so (the page shows the full stage)
    stage_mod.edit_terrain("x_t", lambda text: _set(text))
    assert builds.pacenote_view("x_t")["variants"] == []
    gone = builds.pacenote_view("x_t", "reverse")
    assert gone["variants"] == [] and gone["error"] == "no variant 'reverse'"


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
    # the drive in 3D stops where its build cuts its road: the run-out after its finish (it has no stop); the full
    # stage's ends where its Stage IR's line does
    from acr_map_generator.export.stage_ir import RUN_OUT

    assert short["end_m"] == pytest.approx(short["finish_m"] + RUN_OUT, abs=0.2) and full["end_m"] is None
    assert short["drive_built"] is False and full["drive_built"] is None  # no Stage IR here: 3D on the full line
    under = next(x for x in short["calls"] if x.get("s0_m") == a["s0_m"])
    assert under["severity"] == "1" and under["edited"] and "edit_index" not in under and short["edits"] == []
    # the full stage's go in marked as taken over: those outside its start and finish are left out (apply_edits)
    from acr_map_generator.export import pacenotes as ep

    seen, make = [], ep.make_pacenotes
    monkeypatch.setattr(ep, "make_pacenotes", lambda *a, **k: seen.append(k["edits"]) or make(*a, **k))
    builds.pacenote_view("x_t", "short")
    assert [e.get("inherited") for e in seen[-1]] == [True]
    bp.change_variant_pacenote_edits("x_t", "short", [{"at": a["mid"], "severity": "2"}])
    over = next(x for x in builds.pacenote_view("x_t", "short")["calls"] if x.get("s0_m") == a["s0_m"])
    assert over["severity"] == "2" and over["edit_index"] == 0  # its own, over the full stage's


def test_a_short_reversed_one_has_the_stages_reverses_edits_under_its_own(example_location, monkeypatch):
    from acr_map_generator import builds
    from acr_map_generator.builds import pacenotes as bp

    folder = example_location()
    _with_centreline(folder, monkeypatch)
    toml = folder / "t.toml"
    plain = toml.read_text(encoding="utf-8")
    reverse = '\n[[variants]]\nname = "reverse"\nreverse = true\n'
    toml.write_text(plain + reverse, encoding="utf-8")
    back = builds.pacenote_view("x_t", "reverse")
    corners = [c for c in back["calls"] if c["kind"] == "corner"]
    a, b = corners[len(corners) // 4], corners[3 * len(corners) // 4]
    start = back["calls"][back["calls"].index(a) - 1]["read"]
    point = lambda p: f"{{ lat = {p[1]}, lon = {p[0]} }}"  # noqa: E731
    short = f'\n[[variants]]\nname = "short"\nreverse = true\nstart = {point(start)}\nfinish = {point(b["read"])}\n'
    toml.write_text(plain + short + reverse, encoding="utf-8")  # (wherever the reverse is in the list)

    def call(name):
        v = builds.pacenote_view("x_t", name)
        assert not v.get("error")
        return next(c for c in v["calls"] if c.get("s0_m") == a["s0_m"]), v["edits"]

    # the full stage's changes are neither's
    builds.change_pacenote_edits("x_t", [{"at": a["mid"], "severity": "6"}])
    assert not call("reverse")[0]["edited"] and not call("short")[0]["edited"]
    bp.change_variant_pacenote_edits("x_t", "reverse", [{"at": a["mid"], "severity": "1"}])
    under, own = call("short")
    assert under["severity"] == "1" and under["edited"] and "edit_index" not in under and own == []
    bp.change_variant_pacenote_edits("x_t", "short", [{"at": a["mid"], "severity": "2"}])
    over, own = call("short")
    assert over["severity"] == "2" and over["edit_index"] == 0 and len(own) == 1
    kept, own = call("reverse")  # it takes none of the short one's
    assert kept["severity"] == "1" and len(own) == 1
    # without the stage's reverse, its own alone
    bp.change_variant_pacenote_edits("x_t", "short", [])
    toml.write_text(plain + short, encoding="utf-8")
    assert not call("short")[0]["edited"]


def _built_with(monkeypatch, tmp_path, text: str) -> list[list[tuple[str, bool]]]:
    """The edits each variant is built with: (severity, whether taken from another)."""
    from acr_map_generator.export import pacenotes as ep

    st = _stage(text)
    seen, make = [], ep.make_pacenotes
    monkeypatch.setattr(ep, "make_pacenotes", lambda *a, **k: seen.append(k["edits"]) or make(*a, **k))
    ir = {"schema": "acrxs/stage-ir", "version": 2, "id": "t", "name": "T", "location": {}, "track_type": "point_to_point",
          "coordinates": {"frame": "f"}}  # fmt: skip
    runs = st.surface_runs(0.0, float(S[-1]), CL[:, :2], S)
    frame = stage_ir.Frame(float(CL[0, 0]), float(CL[0, 1]))
    drives = variants.place_variants(st, _road(), _main())
    variants.write_variants(st, tmp_path, ir, _main(), runs, drives, frame, stage_ir.DEFAULT_SURFACES)
    return [[(e["severity"], bool(e.get("inherited"))) for e in edits] for edits in seen]


def _edited(text: str, severity: str) -> str:
    return _variant(f'{text}\n\n[[variants.pacenotes]]\nat = [2.5, 48.5]\nseverity = "{severity}"')


def test_the_build_gives_a_short_reversed_one_the_stages_reverses_edits(tmp_path, monkeypatch):
    short = _edited(f'name = "s"\nreverse = true\nstart = {_at(2000)}\nfinish = {_at(1000)}', "2")
    forward = _variant(f'name = "f"\nstart = {_at(1000)}\nfinish = {_at(2000)}')
    reverse = _edited('name = "r"\nreverse = true', "1")
    got = _built_with(monkeypatch, tmp_path / "a", short + forward + reverse)
    assert got == [[("1", True), ("2", False)], [], [("1", False)]]
    assert _built_with(monkeypatch, tmp_path / "b", short + forward) == [[("2", False)], []]


@pytest.mark.parametrize(
    ("given", "has"),
    [
        ([], False),
        ([(True, {})], True),
        ([(False, {"start": 1000.0})], False),
        ([(True, {"start": 2000.0, "finish": 1000.0})], False),
        ([(True, {"start": 2650.0})], True),  # its start dragged a little: still the stage's reverse
        ([(True, {"start": 2500.0})], False),
    ],
)
def test_the_app_knows_whether_the_stage_has_its_reverse(given, has):
    from acr_map_generator.core.variants import view

    ways = "".join(
        _variant(f'name = "v{i}"\nreverse = {str(rev).lower()}\n' + "\n".join(f"{n} = {_at(m)}" for n, m in at.items()))
        for i, (rev, at) in enumerate(given)
    )
    st = _stage(ways)
    coords = [[_pt(m)["lon"], _pt(m)["lat"]] for m in range(0, 3001, 100)]
    # a start so near the road's beginning that the reverse's finish is moved in: it is the stage's reverse all the same
    for start in (200, 20):
        marks = [{"timing": n, **_pt(m)} for n, m in (("start", start), ("finish", 2700))]
        assert view(st.config.variants, coords, marks, st.area.crs)["full_turned"] is has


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


# --- each drive's own rally day items (#512) ---


class _Level:
    """The ground level with the road beside it (_road: climbing 1 % to the north)."""

    def sample(self, e, n):
        return 100 + (np.asarray(n, float) - CL[0, 1]) * 0.01


_BOTH = _variant('name = "reverse"\nreverse = true') + _variant(
    f'name = "short_one"\nstart = {_at(1000)}\nfinish = {_at(2000)}'
)


def _rules():
    """The full stage's rally day by the rules (E, N), its track, what they go by and the drives of _BOTH."""
    from acr_map_generator.core.rally import RallyConfig
    from acr_map_generator.export.rally import Track, Where, place

    road, main, cfg = _road(), _main(), RallyConfig(enabled=True)
    track = Track(road.cl, (road.hl, road.hr), road.cf, _Level())
    where = Where(main.start, main.finish, main.plan.stop, main.s0, main.s1)
    objs, _ = place(track, where, cfg)
    return objs, track, where, variants.place_variants(_stage(_BOTH), road, main)


def _own(d, where, taken=()) -> tuple[list[dict], list[str]]:
    """A drive's own items by the rules along it, as 3 · Props places them (rally.drive_place)."""
    from acr_map_generator.core.rally import DRIVE_KINDS, RallyConfig
    from acr_map_generator.export.rally import Track, drive_place
    from acr_map_generator.export.rally_objects import drive_where

    track = Track(d.road.cl, (d.road.hl, d.road.hr), d.road.cf, _Level())
    return drive_place(track, drive_where(where, d), RallyConfig(enabled=True), DRIVE_KINDS, taken)


def _of(objs: list[dict], kind: str) -> list[dict]:
    return [o for o in objs if o["kind"] == kind]


def test_each_drive_has_its_own_items_at_its_start_and_finish_facing_its_drivers():
    full, _, where, drives = _rules()
    length = float(S[-1])
    for d in drives:
        own, _ = _own(d, where)
        kinds = {o["kind"] for o in own}
        assert {"start", "finish", "stop", "canopy_tent", "radio_point", "medical_point", "ambulance"} <= kinds
        for kind, m in (("start", d.sec.start), ("finish", d.sec.finish)):
            on_road = length - m if d.variant.reverse else m  # N of the road's start: it runs north
            assert all(abs(o["xy"][1] - CL[0, 1] - on_road) < 12 for o in _of(own, kind)), (d.variant.name, kind)
        turned = 180.0 if d.variant.reverse else 0.0  # facing its drivers: the other way round on the reverse
        for o in _of(own, "start"):
            assert abs((o["heading"] - _of(full, "start")[0]["heading"] - turned + 180) % 360 - 180) < 5
        # a radio point on the right as it is driven: east of the road going north, west of it coming back
        east = [o["xy"][0] > CL[0, 0] for o in _of(own, "radio_point")]
        assert all(east) if not d.variant.reverse else not any(east)


def test_a_variants_own_items_keep_clear_of_what_every_drive_shares():
    from acr_map_generator.export.rally import SIGN_GAP

    _, _, where, drives = _rules()
    for d in drives:
        own, _ = _own(d, where)
        # where its signs and vehicles would stand, taken by something every drive has (a junction's tape, say)
        there = np.array([o["xy"] for o in own if o["kind"] in ("start", "finish", "stop", "ambulance")])
        again, _ = _own(d, where, there)
        assert {"start", "finish", "stop", "ambulance"} <= {o["kind"] for o in again}  # moved, not left out
        for o in again:
            gap = np.min(np.hypot(*(there - o["xy"]).T))
            assert gap > (1.0 if o["kind"] in ("ambulance", "intervention_car", "canopy_tent") else SIGN_GAP), o


def test_a_reverse_drive_has_the_roadside_and_bridges_from_the_other_end_on_their_other_side():
    from acr_map_generator.export.rally import Where
    from acr_map_generator.export.rally_objects import drive_where

    main = _main()
    runs = [
        {"kind": "guardrail", "side": "left", "from_m": 100.0, "to_m": 300.0},
        {"kind": "wall", "side": "right", "from_m": 900.0, "to_m": 1000.0, "offset_m": 0.5},
    ]
    bridges = [{"kind": "bridge", "from_m": 500.0, "to_m": 520.0}]
    where = Where(main.start, main.finish, main.plan.stop, main.s0, main.s1, (), runs, bridges)
    rev, short = variants.place_variants(_stage(_BOTH), _road(), main)
    length = float(rev.road.s[-1])
    got = drive_where(where, rev)
    assert got.runs == [
        {"kind": "wall", "side": "left", "from_m": length - 1000, "to_m": length - 900, "offset_m": 0.5},
        {"kind": "guardrail", "side": "right", "from_m": length - 300, "to_m": length - 100},
    ]
    assert got.structures == [{"kind": "bridge", "from_m": length - 520, "to_m": length - 500}]
    sec = rev.sec
    assert (got.start, got.finish, got.stop, got.s0, got.s1) == (sec.start, sec.finish, sec.plan.stop, sec.s0, sec.s1)
    same = drive_where(where, short)  # in the stage's direction: as they are
    assert same.runs == runs and same.structures == bridges and same.start == short.sec.start


def test_on_a_reverse_drive_each_warning_comes_before_what_it_announces():
    _, _, where, (rev, _) = _rules()
    own, _ = _own(rev, where)
    length = float(rev.road.s[-1])

    def at(kind: str) -> list[float]:  # m along the drive: it starts at the road's north end
        return sorted(length - (o["xy"][1] - CL[0, 1]) for o in _of(own, kind))

    for first, then in (("time_control", "start"), ("start", "zone_end"), ("finish_warning", "finish"),
                        ("finish", "stop_3"), ("stop_3", "stop_2"), ("stop_2", "stop_1"), ("stop_1", "stop")):  # fmt: skip
        assert max(at(first)) < max(at(then)) and min(at(first)) < min(at(then)), (first, then)
    assert at("finish_warning")[0] == pytest.approx(rev.sec.finish - 100, abs=25)


def _ids(insts: list[dict]) -> set[str]:
    from acr_map_generator.export import rally_objects as ro

    return {i["template"].removeprefix(ro.PREFIX) for i in insts}


def test_the_exports_counter_goes_on_over_every_stage_ir(monkeypatch, capsys):
    """export_all, the ground flat and its mesh two triangles: each part said as it begins, those with nothing to do
    passed over, and one count for the IRs exported together."""
    from acr_map_generator.builds import BuildJob

    st = _stage('[[export.stage_ir.variants]]\nname = "full"\n'
                '[[export.stage_ir.variants]]\nname = "part"\nfrom_m = 500\nto_m = 1500\n')  # fmt: skip
    pos = np.array([[x, 100.0, z] for z in (1600.0, -1600.0) for x in (-50.0, 50.0)])
    road = np.array([[0, 1, 2], [1, 3, 2]])
    monkeypatch.setattr(stage_ir, "_read_road", lambda stage: _road())
    monkeypatch.setattr(stage_ir, "load_terrain", lambda area: _Level())
    code = stage_ir.DEFAULT_SURFACES[stage_ir.SURFACES["TarmacSmooth"].mesh_material]
    monkeypatch.setattr(stage_ir, "fit_terrain", lambda *a, **k: (pos, {code: road}))
    made = stage_ir.export_all(st)
    assert [json.loads(f.joinpath("stage.json").read_text(encoding="utf-8"))["id"] for f in made] == [
        "test_stage", "test_stage_part"]  # fmt: skip
    job, seen = BuildJob(["a"]), []
    for line in capsys.readouterr().out.splitlines():
        job._line(line)
        if ", part " in line:
            seen.append((line.split(":")[0].strip(), line.split(": ")[1].split(",")[0], job.progress))
    n = len(stage_ir.PARTS)
    counts = [p[0] for *_, p in seen]
    assert counts == sorted(set(counts)) and counts[-1] == 2 * n and {p[1] for *_, p in seen} == {2 * n}
    assert ("test_stage", "terrain mesh", [3, 2 * n]) in seen
    assert ("test_stage_part", "terrain mesh", [n + 3, 2 * n]) in seen
    assert "scenery" not in {part for _, part, _ in seen}  # not asked for: nothing said


def test_the_export_writes_each_drives_own_items_into_its_own_file(tmp_path, capsys):
    """stage_ir._objects, the main stage.json's drive_objects and write_variants: the full stage's own items out of the
    shared objects into the main file's drive_objects, each variant's as placed into its file; none of it without
    variants. The build places none of them by the rules."""
    from acr_map_generator.core.rally import DRIVE_KINDS, RallyConfig, block
    from acr_map_generator.core.variants import set_rally
    from acr_map_generator.export import rally_objects as ro

    full, _, where, (rev, short) = _rules()
    plain = _stage("")
    road, main = _road(), _main()
    origin = (float(CL[0, 0]), float(CL[0, 1]))
    pos = np.array([[x, 100.0, z] for z in (60.0, -3100.0) for x in (-50.0, 50.0)])  # the collision mesh: flat
    mesh = (pos, {"terrain": np.array([[0, 1, 2], [1, 3, 2]])})
    frame = stage_ir.Frame(*origin)
    ir = {"schema": "acrxs/stage-ir", "version": 2, "id": "t", "name": "T", "location": {}, "track_type": "point_to_point",
          "coordinates": {"frame": "f"}}  # fmt: skip
    mine = {ro.PREFIX + k for k in DRIVE_KINDS}

    def export(text: str, out, lists=None, objs=full):
        for name, theirs in (lists or {}).items():
            text = set_rally(text, name, theirs)
        st = _stage(block(RallyConfig(objects=ro.lonlat(plain, objs))) + text)
        drives = variants.place_variants(st, road, main) if text else []
        out.mkdir()
        objects, own = stage_ir._objects(
            st, out, road, main, _Level(), _Level(), None, origin, mesh, [], "Tarmac", drives
        )
        doc = {**ir, "objects": objects, **stage_ir.drive_block(own)}
        if drives:
            runs = st.surface_runs(0.0, float(S[-1]), CL[:, :2], S)
            doc["variants"] = variants.write_variants(
                st, out, doc, main, runs, drives, frame, stage_ir.DEFAULT_SURFACES, own
            )
        files = {v["name"]: json.loads((out / v["file"]).read_text(encoding="utf-8")) for v in doc.get("variants", [])}
        return objects, json.loads(json.dumps(doc)), files

    back = ro.lonlat(plain, _own(rev, where)[0])
    objects, doc, files = export(_BOTH, tmp_path / "with", {"reverse": back})
    said = capsys.readouterr().out
    assert not any(i["template"] in mine for i in objects["instances"])
    assert {"tape", "spectator"} <= set(objects["rally"])  # every drive's
    assert {"start", "canopy_tent", "medical_point", "intervention_car"} <= _ids(doc["drive_objects"]["instances"])
    assert objects["rally"]["start"] == len(_of(full, "start"))  # the full stage's day, counted
    theirs = files["reverse"]["drive_objects"]["instances"]
    assert {"start", "finish", "stop", "canopy_tent", "intervention_car"} <= _ids(theirs)
    assert "ambulance_france" in _ids(theirs)  # the stage's country's livery, as the full stage's
    assert len(theirs) == len(back) + sum(o["kind"] == "ambulance" for o in back)  # (an ambulance has its lights)
    assert all(i["id"].startswith("rally_reverse_") for i in theirs)
    every = [i["id"] for i in objects["instances"]] + [
        i["id"] for f in (doc, *files.values()) for i in f["drive_objects"]["instances"]
    ]
    assert len(every) == len(set(every))
    assert {i["template"] for f in (doc, *files.values()) for i in f["drive_objects"]["instances"]} <= set(
        objects["templates"]
    )
    # one with none placed yet has none of its own, and the build says so
    assert files["short_one"]["drive_objects"]["instances"] == []
    assert "short_one: none of its own signs, points or vehicles placed yet" in said and "reverse: none" not in said

    # the corner cut poles it got when it was made are not placed for it: said all the same
    pole = {"kind": "corner_cut", "at": ro.lonlat(plain, full[:1])[0]["at"], "heading": 0.0}
    export(_BOTH, tmp_path / "poles", {"reverse": [], "short_one": [pole]})
    assert "short_one: none of its own signs, points or vehicles placed yet" in capsys.readouterr().out

    # emptied by hand: none, and nothing said; the full stage's own placed for another drive: said, and left out
    theirs = ro.lonlat(plain, [o for o in full if o["kind"] in DRIVE_KINDS])
    export(_BOTH, tmp_path / "emptied", {"reverse": [], "short_one": theirs})
    said = capsys.readouterr().out
    assert "none of its own" not in said
    assert "short_one: its start signs stand 800 m from its start" in said
    assert "short_one: " in said and "of its own objects left out: not beside its road" in said

    # none of those kinds placed for any drive: no drive_objects anywhere, and nothing said
    objects, doc, files = export(_BOTH, tmp_path / "none", objs=[o for o in full if o["kind"] not in DRIVE_KINDS])
    assert "drive_objects" not in doc and not any("drive_objects" in f for f in files.values())
    assert "none of its own" not in capsys.readouterr().out
    objects, doc, files = export("", tmp_path / "without")
    assert "drive_objects" not in doc and {"start", "finish", "canopy_tent"} <= _ids(objects["instances"])


def test_pacenotes_read_the_stage_once_and_list_a_variant_not_saved_yet(example_location, monkeypatch):
    """4 · Pacenotes (#552): its calls and its variants from the one stage read; a variant added in 1 · Route and not
    saved yet (the Terrain draft) is listed, read from the draft's text."""
    from acr_map_generator import builds
    from acr_map_generator.builds import pacenotes as bp
    from acr_map_generator.core import stage as stage_mod

    folder = example_location()
    _with_centreline(folder, monkeypatch)
    reads, real = [], stage_mod.parse_stage_file
    monkeypatch.setattr(stage_mod, "parse_stage_file", lambda text, path: reads.append(path.name) or real(text, path))
    assert builds.pacenote_view("x_t")["variants"] == []
    bp.pacenote_guess("x_t", (0.0, 0.0))
    assert len(reads) == 2  # once each
    text = stage_mod.terrain_text("x_t") + '\n[[variants]]\nname = "reverse"\nreverse = true\n'
    stage_mod.edit_terrain("x_t", lambda _: text)
    del reads[:]
    assert [v["name"] for v in builds.pacenote_view("x_t")["variants"]] == ["reverse"]
    assert len(reads) == 2  # the stage file, then the draft's text


def test_changes_made_on_an_earlier_apps_calls_go_onto_the_new_ones(example_location, monkeypatch):
    import json

    from acr_map_generator import builds
    from acr_map_generator.builds.pacenotes import pacenote_versions
    from acr_map_generator.core.pacenote_words import RULES

    folder = example_location()
    _with_centreline(folder, monkeypatch)
    assert not builds.pacenote_view("x_t")["older"]  # nothing by hand: the latest already
    builds.change_pacenote_edits("x_t", [], None, 0)
    c = next(c for c in builds.pacenote_view("x_t")["calls"] if c["kind"] == "corner" and c["angle"] > 40)
    mine = [{"at": c["mid"], "severity": "1", "extras": ["Narrows"]}]
    then = {"schema": "acrmg/pacenotes", "version": 1, "stage": "x_t", "edits": mine}
    builds.discard_pacenote_draft("x_t")
    (folder / "t.pacenotes.json").write_text(json.dumps(then), encoding="utf-8")
    view = builds.pacenote_view("x_t")
    assert view["older"] and view["rules"] == 0

    got = builds.pacenote_carried("x_t")
    assert [e["severity"] for e in got["edits"]] == ["1"] and got["look"] == []
    assert builds.pacenote_view("x_t")["older"] and not builds.unsaved_pacenotes()  # nothing changed yet
    first = {"name": "Mine", "edits": mine, "rules": 0}
    builds.change_pacenote_edits("x_t", got["edits"], {"name": "New", "at": 1, "others": [first]}, None)
    view = builds.pacenote_view("x_t")
    assert not view["older"] and view["rules"] == RULES
    now = next(x for x in view["calls"] if x.get("edit_index") == 0)
    assert now["severity"] == "1" and now["extras"] == ["Narrows"] and abs(now["at_m"] - c["at_m"]) < 40
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_versions("x_t")["others"][0]["rules"] == 0  # the first one is there, as it was
