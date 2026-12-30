"""Pacenotes on synthetic roads: corners found, direction and severity, robust to centreline jitter."""

import numpy as np
import pytest

from acr_map_generator.export.pacenotes import make_pacenotes, severity


def _road(segments, step=0.5):
    """segments: [("straight", length) | ("arc", radius, degrees_left_positive)] -> (plan points, distances)"""
    pts, h = [np.zeros(2)], 0.0
    for seg in segments:
        if seg[0] == "straight":
            for _ in range(int(seg[1] / step)):
                pts.append(pts[-1] + step * np.array([np.cos(h), np.sin(h)]))
        else:
            r, deg = seg[1], seg[2]
            n = int(abs(np.radians(deg)) * r / step)
            dh = np.radians(deg) / n
            for _ in range(n):
                h += dh
                pts.append(pts[-1] + step * np.array([np.cos(h), np.sin(h)]))
    p = np.array(pts)
    return p, np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


ROAD = [("straight", 300), ("arc", 40, 90), ("straight", 250), ("arc", 6, -170), ("straight", 300)]


def _corners(p, s):
    pn = make_pacenotes(p, s, 100.0, s[-1] - 100.0, 0.0)
    return [t for t in pn["tokens"] if t["kind"] == "corner"], pn


def test_two_corners_direction_and_severity():
    corners, pn = _corners(*_road(ROAD))
    assert [c["direction"] for c in corners] == ["left", "right"]
    assert corners[1]["severity"] == "hairpin"
    assert pn["tokens"][-1]["kind"] == "finish"
    # read points come before their corners, on the gate scale (origin 0 here)
    assert all(c["gate_distance"] <= 100 + c["corner_start_m"] for c in corners)


def test_jitter_adds_no_corners():
    p, s = _road(ROAD)
    rng = np.random.default_rng(1)
    noisy = p + rng.normal(0, 0.2, p.shape)  # LiDAR-like lateral jitter
    assert len(_corners(noisy, s)[0]) == len(_corners(p, s)[0])


def test_severity_scale():
    assert severity(10, 200) == "6"
    assert severity(20, 80) == "4"
    assert severity(90, 20) == "2"
    assert severity(170, 6) == "hairpin"
    assert severity(170, 14) == "hairpin"  # smoothing widens hairpins
    assert severity(90, 12) == "1"  # no automatic square
    # a wide bend that turns a lot is a 1, a tight one a hairpin a little sooner; snow and earlier calls as they were
    assert (severity(150, 18), severity(150, 18, earlier=True)) == ("1", "hairpin")
    assert (severity(121, 10.7), severity(121, 10.7, earlier=True)) == ("hairpin", "1")


def test_long_chains_are_split():
    # eight short S-bends 30 m apart: one call would drift, so they must be split
    segs = [("straight", 300)]
    for i in range(8):
        segs += [("arc", 30, 60 if i % 2 else -60), ("straight", 30)]
    segs += [("straight", 300)]
    p, s = _road(segs)
    corners, _ = _corners(p, s)
    per_call = {}
    for c in corners:
        per_call.setdefault(c["call"], []).append(c)
    assert len(corners) >= 6
    assert max(len(v) for v in per_call.values()) <= 4


def _bend_road():
    # 400 m straight, a 90° left bend of radius 30 m, then 400 m straight (east/north plan)
    a = np.column_stack([np.arange(0, 400, 2.0), np.zeros(200)])
    th = np.linspace(0, np.pi / 2, 30)
    b = np.column_stack([400 + 30 * np.sin(th), 30 - 30 * np.cos(th)])
    c = np.column_stack([np.full(200, 430.0), 30 + np.arange(2, 402, 2.0)])
    plan = np.vstack([a, b, c])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(plan, axis=0).T))]
    return plan, s


def test_hand_edits_change_delete_and_add_calls():
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    corners = lambda pn: [t for t in pn["tokens"] if t["kind"] == "corner"]  # noqa: E731
    auto = corners(make_pacenotes(plan, s, 0.0, s[-1], 0.0))
    assert len(auto) == 1 and auto[0]["direction"] == "left" and not auto[0]["edited"]
    bend = (421.0, 9.0)  # a point on the bend
    edited = corners(
        make_pacenotes(
            plan,
            s,
            0.0,
            s[-1],
            0.0,
            edits=[{"xy": bend, "severity": "hairpin", "cut": "dont_cut", "plus_minus": "minus", "index": 0}],
        )
    )
    assert (
        edited[0]["severity"] == "hairpin"
        and edited[0]["modifiers"] == ["minus", "dont_cut"]
        and edited[0]["edit_index"] == 0
    )
    assert corners(make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[{"xy": bend, "delete": True}])) == []
    added = corners(
        make_pacenotes(
            plan, s, 0.0, s[-1], 0.0, edits=[{"xy": (200.0, 0.0), "add": True, "severity": "6", "direction": "right"}]
        )
    )
    assert [(t["direction"], t["severity"]) for t in added] == [
        ("right", "6"),
        ("left", auto[0]["severity"]),
    ]  # in road order
    assert added[0]["added"] and abs(added[0]["corner_start_m"] - 190.0) <= 2.0


def test_a_call_added_past_the_finish_is_left_out():
    # a shorter variant keeps the full stage's edits: one added beyond its finish (or before its start) is not its call
    plan, s = _bend_road()
    add = [{"xy": (200.0, 0.0), "add": True, "severity": "6", "direction": "right"}]
    toks = make_pacenotes(plan, s, 300.0, s[-1], 0.0, edits=add)["tokens"]
    assert not any(t.get("added") for t in toks if t["kind"] == "corner")
    toks = make_pacenotes(plan, s, 0.0, 150.0, 0.0, edits=add)["tokens"]
    assert not any(t.get("added") for t in toks if t["kind"] == "corner")
    assert all(t["gate_distance"] <= 150.0 for t in toks)


def test_an_inherited_edit_just_before_the_start_is_not_the_first_corners():
    # a shorter variant starting at the bend: the full stage's change of a corner 6 m before its start would land on
    # its first corner (within EDIT_SNAP); it is not the variant's, so that corner keeps its found call
    plan, s = _bend_road()
    edit = {"xy": (394.0, 0.0), "severity": "hairpin"}

    def corners(e):
        return [t for t in make_pacenotes(plan, s, 400.0, s[-1], 0.0, edits=[e])["tokens"] if t["kind"] == "corner"]

    first = corners({**edit, "inherited": True})[0]
    assert first["severity"] == "2" and not first["edited"]
    # the stage's own edits (the full stage's, or the variant's in "Calls of") snap as before
    assert corners(edit)[0]["severity"] == "hairpin"


def test_an_inherited_crest_word_before_the_start_clears_no_crest_of_its_own():
    # a variant starting at 200 m, a crest 50 m inside it; the full stage's "Jump" 2 m before its start is not called
    # in it, so it does not take the place of that crest either
    plan, s = _bend_road()
    z = _hump(s, 250.0, 0.2)
    jump = {"xy": (198.0, 0.0), "extras": ["Jump"]}

    def notes(edits):
        return [
            t["extras"]
            for t in make_pacenotes(plan, s, 200.0, s[-1], 0.0, z=z, edits=edits)["tokens"]
            if t["kind"] == "note"
        ]

    assert notes([]) == [["OverCrest"]]
    assert notes([{**jump, "inherited": True}]) == [["OverCrest"]]
    assert notes([jump]) == []  # the stage's own: the crest near it is the same place, as before


def test_a_removal_takes_the_found_corner_not_a_call_added_beside_it():
    # a call added by hand on the found bend, then the found one removed (several times, as repeated clicks did):
    # the removal must take the found corner, never the added call, or the found one comes back as a zombie
    plan, s = _bend_road()
    bend = (421.0, 9.0)
    added = {"xy": bend, "add": True, "severity": "5", "direction": "right", "index": 0}
    removals = [{"xy": bend, "delete": True, "index": k} for k in (1, 2, 3)]
    toks = [
        t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[added, *removals])["tokens"] if t["kind"] == "corner"
    ]
    assert [(t["severity"], t.get("added"), t["edit_index"]) for t in toks] == [("5", True, 0)]


def test_words_after_a_corner_and_a_moved_call():
    import pytest
    from pydantic import ValidationError

    from acr_map_generator.core.stage import PacenoteEdit
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    bend = (421.0, 9.0)
    toks = [
        t
        for t in make_pacenotes(
            plan,
            s,
            0.0,
            s[-1],
            0.0,
            edits=[
                {
                    "xy": bend,
                    "extras": ["AtJunction", "Narrows"],
                    "length": "long",
                    "change": "tighten2_late",
                    "cut": "dont_cut",
                }
            ],
        )["tokens"]
        if t["kind"] == "corner"
    ]
    assert toks[0]["extras"] == ["Narrows", "AtJunction"]  # the game's order: the corner's details first
    assert toks[0]["modifiers"] == ["long", "tighten2", "late", "dont_cut"]  # its shape, then the cut
    with pytest.raises(ValidationError):
        PacenoteEdit(at=(3.0, 44.0), extras=["Banana"])
    # a moved call: removed where it was found, added where it was dropped, with its grade
    moved = [{"xy": bend, "delete": True}, {"xy": (200.0, 0.0), "add": True, "severity": "3", "direction": "left"}]
    toks = [t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=moved)["tokens"] if t["kind"] == "corner"]
    assert [(t["severity"], round(t["corner_start_m"])) for t in toks] == [("3", 190)]


def test_words_on_either_side_of_the_corner():
    from acr_map_generator.core.stage import PacenoteEdit

    plan, s = _bend_road()
    bend = (421.0, 9.0)

    def words(ed):
        tok = next(t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[ed])["tokens"] if t["kind"] == "corner")
        return tok.get("pre", []), tok.get("extras", [])

    # as chosen: before it in that order; after it, its shape first. A brake after it is an early call for the next
    # corner, as the game's "Right4 Brake | Into Left3"
    assert words({"xy": bend, "pre": ["Caution"], "extras": ["Brake", "Narrows"]}) == (
        ["Caution"],
        ["Narrows", "Brake"],
    )
    assert words({"xy": bend, "pre": ["OverCrest", "Caution"]}) == (["OverCrest", "Caution"], [])
    # an edit written before words had a side: its warnings go before the corner, as they were said
    old = PacenoteEdit.model_validate({"at": [3.0, 44.0], "extras": ["OverCrest", "Brake", "Caution"]})
    assert (old.pre, old.extras) == (["Caution", "Brake"], ["OverCrest"])
    # one with its sides (pre given, even empty) stays as it is
    new = PacenoteEdit.model_validate({"at": [3.0, 44.0], "pre": [], "extras": ["OverCrest", "Brake"]})
    assert (new.pre, new.extras) == ([], ["OverCrest", "Brake"])


def test_a_call_added_by_hand_gets_the_bend_there():
    from acr_map_generator.export.pacenotes import guess_corner

    plan, s = _bend_road()
    g = guess_corner(plan, s, (421.0, 9.0))  # on the 90° left bend, radius 30 m
    assert g["direction"] == "left" and 40 <= g["angle"] <= 100 and g["severity"] in ("2", "3")
    mirrored = plan * [1, -1]  # the same road turning right
    assert guess_corner(mirrored, s, (421.0, -9.0))["direction"] == "right"


def test_edits_live_beside_the_stage_file(example_location):

    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    stages = example_location()
    before = (stages / "t.toml").read_text(encoding="utf-8")
    edits = [{"at": [3.09, 44.87], "severity": "3", "extras": ["AtJunction"]}, {"at": [3.1, 44.88], "delete": True}]
    builds.set_pacenote_edits("x_t", edits)
    assert (stages / "t.toml").read_text(encoding="utf-8") == before  # the stage file is left alone
    assert len(stage_mod.load_stage("x_t").config.pacenotes.edits) == 2  # the build reads them from beside it
    (stages / "t.pacenotes.fast.json").write_text('{"schema": "acrmg/pacenotes", "edits": []}', encoding="utf-8")
    assert len(stage_mod.load_stage("x_t").config.pacenotes.edits) == 2  # a version an earlier app kept: not read


def test_a_warning_put_after_the_corner_reads_back_after_it(example_location):
    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    example_location()
    builds.set_pacenote_edits("x_t", [{"at": [3.09, 44.87], "pre": [], "extras": ["OverCrest", "Brake"]}])
    e = stage_mod.load_stage("x_t").config.pacenotes.edits[0]
    assert (e.pre, e.extras) == ([], ["OverCrest", "Brake"])  # not moved before it, as an edit of before would be


def test_changes_wait_for_save(example_location):
    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    def in_use():
        return [e.severity for e in stage_mod.load_stage("x_t").config.pacenotes.edits]

    example_location()
    one = [{"at": [3.09, 44.87], "severity": "3"}]
    four = [{"at": [3.09, 44.87], "severity": "4"}]
    builds.change_pacenote_edits("x_t", one)
    assert in_use() == [] and builds.unsaved_pacenotes() == ["x_t"]  # the build does not see it before Save
    assert builds.save_pacenote_drafts(["x_t"]) == ["x_t"]  # the app's Save
    assert in_use() == ["3"] and builds.unsaved_pacenotes() == []
    builds.change_pacenote_edits("x_t", four)
    builds.save_pacenote_drafts(["x_t"])
    assert in_use() == ["4"]


def test_a_change_back_to_the_edits_in_use_drops_the_draft(example_location):
    from acr_map_generator import builds

    example_location()
    one = [{"at": [3.09, 44.87], "severity": "3"}]
    builds.change_pacenote_edits("x_t", one)
    assert builds.pacenote_draft("x_t") is not None
    builds.change_pacenote_edits("x_t", [])  # Ctrl+Z: as saved
    assert builds.pacenote_draft("x_t") is None and builds.unsaved_pacenotes() == []


def test_the_note_before_the_stage_waits_for_save_and_stays_with_every_version(example_location):
    from acr_map_generator import builds
    from acr_map_generator.builds.pacenotes import KEEP, MEMO_MAX, pacenote_memo

    example_location()
    one = [{"at": [3.09, 44.87], "severity": "3"}]
    builds.change_pacenote_edits("x_t", [], KEEP, KEEP, "  Wet patch after the fence\r\n")
    assert pacenote_memo("x_t") == "Wet patch after the fence"  # shown before Save, trimmed, one kind of line end
    assert builds.unsaved_pacenotes() == ["x_t"]
    builds.change_pacenote_edits("x_t", [], KEEP, KEEP, "")  # back as saved: the draft goes
    assert builds.pacenote_draft("x_t") is None
    builds.change_pacenote_edits("x_t", [], KEEP, KEEP, "Wet patch after the fence")
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_memo("x_t") == "Wet patch after the fence" and builds.unsaved_pacenotes() == []
    # a change of the calls, or another version put in use, keeps it (KEEP); it is the stage's, not a version's
    builds.change_pacenote_edits("x_t", one)
    builds.change_pacenote_edits("x_t", [], {"name": "Fast", "at": 0, "others": [{"name": "Mine", "edits": one}]})
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_memo("x_t") == "Wet patch after the fence"
    builds.change_pacenote_edits("x_t", [], KEEP, KEEP, "x" * (MEMO_MAX + 50))
    assert len(pacenote_memo("x_t")) == MEMO_MAX


def test_edits_of_before_take_the_cut_and_drop_gone_words():
    from acr_map_generator.core.stage import PacenoteEdit

    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "dont_cut": True, "extras": ["AtJunction", "Dont", "Pole"]})
    assert e.cut == "dont_cut" and e.extras == ["AtJunction"]
    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "extras": ["SmallCut", "OverCrest"]})
    assert e.cut == "small_cut" and e.extras == ["OverCrest"]
    assert PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True, "severity": "kinks"}).severity == "kinks"
    with pytest.raises(ValueError):
        PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True, "severity": "kink"})  # a side is needed
    with pytest.raises(ValueError):
        PacenoteEdit.model_validate({"at": [3.0, 44.0], "severity": "7"})


def test_call_labels_are_the_games():
    from acr_map_generator.export.pacenotes import call_label

    c = {
        "kind": "corner",
        "severity": "3",
        "direction": "right",
        "modifiers": ["minus", "dont_cut"],
        "extras": ["OverCrest"],
    }
    assert call_label(c) == "3R- DC OverCrest"
    assert call_label({"kind": "corner", "severity": "kinks", "direction": "left"}) == "Kinks"
    assert call_label({"kind": "corner", "severity": "kink", "direction": "left"}) == "KinkL"


def test_wide_hairpins_are_offered_as_open_ones():
    from acr_map_generator.export.pacenotes import hairpin_kind

    assert hairpin_kind(170, 15.0) == "open_hairpin"
    assert hairpin_kind(170, 10.0) is None  # a plain hairpin
    assert hairpin_kind(170, 7.0) is None  # acute ones are not offered (too few in the stock tables)
    assert hairpin_kind(60, 15.0) is None  # not a hairpin at all
    assert (hairpin_kind(170, 18.0), hairpin_kind(170, 18.0, earlier=True)) == (None, "open_hairpin")


def test_a_wide_bend_is_a_hairpin_only_in_earlier_calls_and_on_snow():
    plan, s = _road([("straight", 300), ("arc", 18.5, 160), ("straight", 300)])

    def first(**k):
        return next(
            t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True, **k)["tokens"] if t["kind"] == "corner"
        )

    now, before = first(), first(rules=1)
    assert 17.5 < now["min_radius_m"] < 20 and now["severity"] == "1" and "suggest" not in now
    assert before["severity"] == "hairpin" and before["suggest"] == "open_hairpin"
    assert first(grip=np.full(len(s), 0.5))["severity"] == "hairpin"


def test_linked_corners_say_into_or_and_as_the_builder_does():
    from acr_map_generator.export.pacenotes import into_max_m, link_words

    lim = into_max_m()
    toks = [
        {"call": 1, "kind": "corner", "corner_start_m": 0.0, "corner_end_m": 20.0},
        {"call": 1, "kind": "corner", "corner_start_m": 20.0 + lim - 1, "corner_end_m": 60.0},
        {"call": 1, "kind": "corner", "corner_start_m": 60.0 + lim + 5, "corner_end_m": 100.0},
        {"call": 2, "kind": "corner", "corner_start_m": 101.0, "corner_end_m": 120.0},
    ]
    link_words(toks)
    assert [t.get("link") for t in toks] == [None, "into", "and", None]


def _two_bends(gap):
    # 300 m straight, a 90° left bend (r 30 m), gap m straight, a 90° right bend (r 30 m), 300 m straight
    pts, h, p = [], 0.0, np.zeros(2)

    def go(length, turn=0.0, r=30.0):
        nonlocal h, p
        n = int(length / 2)
        for _ in range(n):
            if turn:
                h += turn / n
            p = p + 2.0 * np.array([np.cos(h), np.sin(h)])
            pts.append(p.copy())

    go(300)
    go(np.pi / 2 * 30, np.pi / 2)
    go(gap)
    go(np.pi / 2 * 30, -np.pi / 2)
    go(300)
    plan = np.array(pts)
    return plan, np.r_[0, np.cumsum(np.hypot(*np.diff(plan, axis=0).T))]


def test_the_link_to_the_next_corner_can_be_chosen():
    plan, s = _two_bends(70.0)
    base = make_pacenotes(plan, s, 0.0, s[-1], 0.0)
    corners = [tk for tk in base["tokens"] if tk["kind"] == "corner"]
    assert len(corners) >= 2
    first = corners[0]
    k = int(round((first["corner_start_m"] + first["corner_end_m"]) / 2 / 2.0))
    xy = (float(np.interp(k * 2.0, s, plan[:, 0])), float(np.interp(k * 2.0, s, plan[:, 1])))
    linked = make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[{"xy": xy, "link_next": "and", "index": 0}])
    second = [tk for tk in linked["tokens"] if tk["kind"] == "corner"][1]
    assert second["call"] == 1 and second["subcall"] == 2 and second["link"] == "and"
    apart = make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[{"xy": xy, "link_next": "none", "index": 0}])
    assert [tk for tk in apart["tokens"] if tk["kind"] == "corner"][1]["call"] == 2


def test_words_go_where_the_game_says_them():
    from acr_map_generator.export.pacenotes import _words, call_label

    w = _words(["SlowDown", "Narrows"], ["Caution", "Brake"])
    assert w == {"pre": ["Caution", "Brake"], "extras": ["Narrows", "SlowDown"]}  # the shape first after the corner
    tok = {
        "kind": "corner",
        "severity": "hairpin",
        "direction": "left",
        "modifiers": ["long", "opens", "dont_cut"],
        **w,
    }
    assert call_label(tok) == "Caution Brake HPL Long Opens DC Narrows SlowDown"


def test_shape_words_of_before_become_the_shape():
    from acr_map_generator.core.stage import PacenoteEdit

    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "extras": ["Long", "Tighten2", "Late", "AtJunction", "Opens"]})
    assert (e.length, e.change, e.extras) == ("long", "tighten2_late", ["AtJunction"])


def test_every_grade_is_listed_once_in_order():
    from acr_map_generator.core.pacenote_words import GRADE_ORDER, GRADES

    assert sorted(GRADE_ORDER) == sorted(GRADES) and GRADE_ORDER[:3] == ("flat", "kink", "6")


def test_a_call_of_words_alone_has_no_corner():
    from acr_map_generator.core.stage import PacenoteEdit
    from acr_map_generator.export.pacenotes import call_label, link_words, make_pacenotes

    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True, "extras": ["Caution", "Jump"]})
    assert e.severity is None and (e.pre, e.extras) == (["Caution"], ["Jump"])
    with pytest.raises(ValueError):
        PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True})  # neither a corner nor words
    plan, s = _bend_road()
    pn = make_pacenotes(
        plan, s, 0.0, s[-1], 0.0, edits=[{"xy": (200.0, 0.0), "add": True, "pre": ["Caution"], "extras": ["Jump"]}]
    )
    note = [t for t in pn["tokens"] if t["kind"] == "note"]
    assert len(note) == 1 and "severity" not in note[0] and "direction" not in note[0]
    assert note[0]["pre"] == ["Caution"] and note[0]["extras"] == ["Jump"] and note[0]["added"]
    assert (
        abs(note[0]["corner_start_m"] - 196.0) <= 2.0 and len([t for t in pn["tokens"] if t["kind"] == "corner"]) == 1
    )
    assert call_label(note[0]) == "Caution Jump"
    # linked to a corner in its call: "caution, jump, into 6R"
    pn = make_pacenotes(
        plan, s, 0.0, s[-1], 0.0,
        edits=[{"xy": (200.0, 0.0), "add": True, "extras": ["Jump"], "link_next": "into"},
               {"xy": (210.0, 0.0), "add": True, "severity": "6", "direction": "right"}],
    )  # fmt: skip
    link_words(pn["tokens"])
    first = [t for t in pn["tokens"] if t["kind"] in ("note", "corner")][:2]
    assert [t["kind"] for t in first] == ["note", "corner"] and first[0]["call"] == first[1]["call"]
    assert first[1]["link"] == "into"


def test_versions_of_a_stages_calls(example_location):
    from acr_map_generator import builds
    from acr_map_generator.builds.pacenotes import MAX_VERSIONS, pacenote_versions
    from acr_map_generator.core import stage as stage_mod

    def in_use():
        return [e.severity for e in stage_mod.load_stage("x_t").config.pacenotes.edits]

    example_location()
    mine = [{"at": [3.09, 44.87], "severity": "3"}]
    five = [{"at": [3.09, 44.87], "severity": "5"}]
    builds.set_pacenote_edits("x_t", mine)
    assert pacenote_versions("x_t") == {"name": "", "at": 0, "others": []}
    # a new one in use, the other beside it; nothing in use changes before Save
    both = {"name": "자동", "at": 1, "others": [{"name": "Mine", "edits": mine, "crests": False}]}
    builds.change_pacenote_edits("x_t", [], both, True)
    assert in_use() == ["3"]
    builds.save_pacenote_drafts(["x_t"])
    v = pacenote_versions("x_t")
    assert in_use() == [] and (v["name"], v["at"], v["others"][0]["name"]) == ("자동", 1, "Mine")
    assert v["others"][0]["edits"][0]["severity"] == "3" and v["others"][0]["rules"] == 0
    # a change that says nothing of the others leaves them
    builds.change_pacenote_edits("x_t", five)
    builds.save_pacenote_drafts(["x_t"])
    assert in_use() == ["5"] and pacenote_versions("x_t") == v
    # the same edits without the other version is a change to save; back to it, none
    builds.change_pacenote_edits("x_t", five, None)
    assert builds.unsaved_pacenotes() == ["x_t"] and pacenote_versions("x_t")["others"] == []
    builds.change_pacenote_edits("x_t", five, v)
    assert builds.unsaved_pacenotes() == []
    with pytest.raises(ValueError, match="versions"):
        builds.change_pacenote_edits("x_t", five, {"others": [{"name": str(k)} for k in range(MAX_VERSIONS)]})


def test_gentle_bends():
    """6s, flats and kinks: only when asked for, so calls changed by hand before them stay as they were."""
    road = [("straight", 300), ("arc", 180, 10), ("straight", 300), ("arc", 300, -8), ("straight", 300)]
    road += [
        ("arc", 130, 10),
        ("straight", 12),
        ("arc", 130, -10),
        ("straight", 12),
        ("arc", 130, 10),
        ("straight", 300),
    ]
    plan, s = _road(road)
    call = lambda **k: [  # noqa: E731
        (t["severity"], t["direction"])
        for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, **k)["tokens"]
        if t["kind"] == "corner"
    ]
    assert call() == []
    assert call(gentle=True) == [("6", "left"), ("flat", "right"), ("kinks_starting", "left")]
    # a tight corner is graded as before
    plan, s = _road(ROAD)
    assert call(gentle=True) == call()


def _hump(s, at, drop):
    """Heights with a crest at `at`: up to it and down after, `drop` of grade lost there, level far away."""
    up = drop / 2
    return np.interp(s, [at - 80.0, at, at + 80.0], [0.0, 80.0 * up, 0.0])


def _notes(pn):
    return [t for t in pn["tokens"] if t["kind"] == "note"]


def test_crests_and_jumps_are_found_from_the_heights():
    from acr_map_generator.export.pacenotes import GRIP, make_pacenotes

    plan, s = _bend_road()
    call = lambda z, **k: make_pacenotes(plan, s, 0.0, s[-1], 0.0, z=z, **k)  # noqa: E731
    assert _notes(call(np.zeros(len(s)))) == [] == _notes(make_pacenotes(plan, s, 0.0, s[-1], 0.0))
    crest, jump = _notes(call(_hump(s, 250.0, 0.035))), _notes(call(_hump(s, 250.0, 0.2)))
    assert [t["extras"] for t in crest + jump] == [["OverCrest"], ["Jump"]]
    # by the earlier rules: only the sharp ones, "crest" when alone; and on snow still so
    sharp = lambda z, **k: [t["extras"] for t in _notes(call(z, **k))]  # noqa: E731
    snow = np.full(len(s), GRIP["Snow"])
    assert sharp(_hump(s, 250.0, 0.035), rules=1) == [["Crest"]]
    assert sharp(_hump(s, 250.0, 0.026)) == [["OverCrest"]] and sharp(_hump(s, 250.0, 0.026), rules=1) == []
    assert sharp(_hump(s, 250.0, 0.026), grip=snow) == []
    assert abs((jump[0]["corner_start_m"] + jump[0]["corner_end_m"]) / 2 - 250.0) <= 4.0
    assert not jump[0]["edited"] and "added" not in jump[0]
    # the same crest right after the standing start is nothing: the car is slow there
    assert _notes(call(_hump(s, 30.0, 0.07))) == []
    # in the bend it goes with the corner, after it
    pn = call(_hump(s, 424.0, 0.9))
    corner = next(t for t in pn["tokens"] if t["kind"] == "corner")
    assert corner["extras"] == ["OverJump"] and not corner["edited"] and _notes(pn) == []


def test_hand_edits_win_over_the_automatic_crests():
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    z = _hump(s, 250.0, 0.2)
    call = lambda z, *e: make_pacenotes(plan, s, 0.0, s[-1], 0.0, z=z, edits=list(e))  # noqa: E731
    here = {"xy": (250.0, 0.0), "index": 0}
    assert _notes(call(z, {**here, "delete": True})) == [] == _notes(call(z, {**here, "no_words": True}))
    changed = _notes(call(z, {**here, "extras": ["OverCrest"]}))
    assert [t["extras"] for t in changed] == [["OverCrest"]] and changed[0]["edit_index"] == 0
    assert [t["extras"] for t in _notes(call(z, {**here, "link_next": "none"}))] == [["Jump"]]
    # a crest called by hand near it: the same place, called once
    near = _notes(call(z, {"xy": (215.0, 0.0), "add": True, "extras": ["Jump"], "index": 0}))
    assert len(near) == 1 and near[0]["added"]
    # other words near it don't take it away
    assert len(_notes(call(z, {"xy": (215.0, 0.0), "add": True, "extras": ["KeepMiddle"], "index": 0}))) == 2
    # made a corner
    toks = call(z, {**here, "severity": "6", "direction": "left"})["tokens"]
    assert [t["extras"] for t in toks if t["kind"] == "corner" and t["severity"] == "6"] == [["OverJump"]]
    # a corner's words: kept when only its grade changes, gone when there are to be none
    z, bend = _hump(s, 424.0, 0.9), {"xy": (421.0, 9.0), "index": 0}
    corner = lambda *e: next(t for t in call(z, *e)["tokens"] if t["kind"] == "corner")  # noqa: E731
    assert corner({**bend, "severity": "5"})["extras"] == ["OverJump"]
    assert "extras" not in corner({**bend, "no_words": True})
    assert corner({**bend, "extras": ["AtJunction"]})["extras"] == ["AtJunction"]


def test_the_grip_follows_the_surface():
    from acr_map_generator.export.pacenotes import GRIP, road_grip

    runs = [{"from_m": 0.0, "surface": "TarmacSmooth"}, {"from_m": 50.0, "surface": "GravelHard"}]
    g = road_grip(runs, np.array([0.0, 49.0, 50.0, 90.0]))
    assert g.tolist() == [GRIP["Tarmac"]] * 2 + [GRIP["Gravel"]] * 2


def test_calls_edited_before_there_were_crests_stay_as_they_were(example_location):
    import json

    from acr_map_generator import builds
    from acr_map_generator.builds.pacenotes import pacenote_rules, pacenote_versions
    from acr_map_generator.core.pacenote_words import RULES

    stages = example_location()
    mine = [{"at": [3.09, 44.87], "severity": "3"}]
    assert pacenote_rules("x_t") == RULES  # nothing by hand: the latest automatic calls
    builds.change_pacenote_edits("x_t", mine)
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_rules("x_t") == RULES  # a first edit keeps them
    # changed by hand when there were crests but no "rules" yet: those of then
    then = {"schema": "acrmg/pacenotes", "version": 1, "stage": "x_t", "crests": True, "edits": mine}
    (stages / "t.pacenotes.json").write_text(json.dumps(then), encoding="utf-8")
    assert pacenote_rules("x_t") == 1
    builds.change_pacenote_edits("x_t", mine + [{"at": [3.1, 44.88], "delete": True}])
    builds.save_pacenote_drafts(["x_t"])
    saved = json.loads((stages / "t.pacenotes.json").read_text(encoding="utf-8"))
    assert pacenote_rules("x_t") == 1 == saved["rules"] and saved["crests"] is True
    old = {"schema": "acrmg/pacenotes", "version": 1, "stage": "x_t", "edits": mine}
    (stages / "t.pacenotes.json").write_text(json.dumps(old), encoding="utf-8")
    assert not pacenote_rules("x_t")
    builds.change_pacenote_edits("x_t", mine + [{"at": [3.1, 44.88], "delete": True}])
    assert not pacenote_rules("x_t")
    # generated again: the new set has them, the earlier one beside it does not
    builds.change_pacenote_edits(
        "x_t", [], {"name": "New", "at": 1, "others": [{"edits": mine, "crests": False}]}, None
    )
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_rules("x_t") == RULES and pacenote_versions("x_t")["others"][0]["rules"] == 0


def test_a_corner_tight_for_long_is_long():
    from acr_map_generator.export.pacenotes import GRIP

    plan, s = _road([("straight", 300), ("arc", 60, 120), ("straight", 300), ("arc", 60, -40), ("straight", 300)])
    here = {"xy": tuple(plan[int(np.argmin(np.abs(s - 360.0)))]), "index": 0}

    def mods(*edits, **k):
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True, edits=list(edits), **k)["tokens"]
        return [t["modifiers"] for t in toks if t["kind"] == "corner"]

    assert mods() == [["long"], []]
    assert mods(rules=1) == [[], []] == mods(grip=np.full(len(s), GRIP["Snow"]))
    # by hand: another length, none at all, or something else changed
    assert mods({**here, "length": "very_long"})[0] == ["very_long"]
    assert mods({**here, "length": "none"})[0] == []
    assert mods({**here, "plus_minus": "minus", "cut": "dont_cut"})[0] == ["minus", "long", "dont_cut"]
    assert mods({**here, "severity": "hairpin"})[0] == []


def test_the_grades_of_snow_and_of_earlier_rules():
    from acr_map_generator.export.pacenotes import GRIP, guess_corner

    # between the limits of 2 and 3 of the earlier rules and of these
    plan, s = _road([("straight", 300), ("arc", 40, 80), ("straight", 300)])
    snow = np.full(len(s), GRIP["Snow"])

    def grade(**k):
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, **k)["tokens"]
        return next(t["severity"] for t in toks if t["kind"] == "corner")

    assert (grade(), grade(rules=1), grade(grip=snow)) == ("3", "2", "2")
    xy = tuple(plan[int(np.argmin(np.abs(s - 328.0)))])
    assert guess_corner(plan, s, xy)["severity"] >= guess_corner(plan, s, xy, snow)["severity"]


def test_a_corner_that_changes_has_the_number_of_its_first_part():
    """The words say the rest: "4 tightens", "4 tightens 2", and one that opens from a 2 to a 4 is two corners."""

    def corners(*arcs, edit=None, **k):
        plan, s = _road([("straight", 300), *arcs, ("straight", 300)])
        edits = [{"xy": tuple(plan[int(np.argmin(np.abs(s - 330.0)))]), "index": 0, **edit}] if edit else []
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True, edits=edits, **k)["tokens"]
        return [(c["severity"], c["modifiers"]) for c in toks if c["kind"] == "corner"]

    wide, tight = ("arc", 120, 25), ("arc", 50, 40)
    # by one: the word alone, after the first part's number; opening, that is the tight one
    assert corners(wide, tight, edit={"change": "none"}) == [("3", [])]
    assert corners(wide, tight) == [("4", ["tightens"])] and corners(tight, wide) == [("3", ["opens"])]
    # by two or more: to which number, or two corners
    wide, tighter = ("arc", 90, 35), ("arc", 35, 60)
    assert corners(wide, tighter) == [("4", ["tighten2"])]
    assert corners(tighter, wide) == [("2", []), ("4", [])]
    # only offered: the whole corner's number, until it is accepted
    some = (("arc", 70, 30), ("arc", 35, 40))
    (offered,), (accepted,) = corners(*some), corners(*some, edit={"change": "tightens"})
    assert offered[1] == [] and accepted[1] == ["tightens"] and int(accepted[0]) > int(offered[0])
    # a number chosen by hand stays, and it is the one the end is told from
    assert corners(wide, tighter, edit={"severity": "3"}) == [("3", ["tightens"])]
    # the next corner follows the number it ends as: a 3 after "4 tightens 2" is no tighter
    plan, s = _road([("straight", 300), wide, tighter, ("straight", 14), ("arc", 50, -50), ("straight", 300)])
    toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True)["tokens"]
    assert [(c["severity"], c.get("link")) for c in toks if c["kind"] == "corner"] == [("4", None), ("3", "and")]
    # snow and the calls of earlier rules are as they were
    for arcs in ((wide, tighter), (tighter, wide)):
        assert corners(*arcs, rules=1) == [("2", [])]


def test_a_corner_that_turns_more_at_its_end_tightens_and_less_opens():
    from acr_map_generator.export.pacenotes import GRIP

    def corner(arcs, *edits, **k):
        plan, s = _road([("straight", 300), *arcs, ("straight", 300)])
        if k.pop("snow", False):
            k["grip"] = np.full(len(s), GRIP["Snow"])
        edits = [{"xy": tuple(plan[int(np.argmin(np.abs(s - 330.0)))]), "index": 0, **e} for e in edits]
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True, edits=edits, **k)["tokens"]
        c = next(t for t in toks if t["kind"] == "corner")
        return c["modifiers"], c.get("suggest_change")

    # by more than 15 degrees: said
    much = [("arc", 120, 25), ("arc", 50, 40)]
    assert corner(much) == (["tightens"], None) and corner(much[::-1]) == (["opens"], None)
    # an easy way in does not hide it; a corner the same all along does neither
    assert corner([("arc", 250, 20), *much[::-1]]) == (["opens"], None) and corner([("arc", 50, 60)]) == ([], None)
    # by more than 10: only offered
    some = [("arc", 70, 30), ("arc", 35, 40)]
    assert corner(some) == ([], "tightens") and corner(some[::-1]) == ([], "opens")
    # its tightest point late, the halves nearly the same: "tightens" is offered too, "opens" is not
    late = [("arc", 200, 25), ("arc", 50, 50)]
    assert corner(late) == ([], "tightens") and corner(late[::-1]) == ([], None)
    for road in (much, some):
        assert corner(road, rules=1) == ([], None) == corner(road, snow=True)
        # another thing changed by hand leaves it; another change, none, or a grade without shape words does not
        said, offered = corner(road)
        assert corner(road, {"cut": "dont_cut"}) == ([*said, "dont_cut"], offered)
        assert corner(road, {"change": "opens_late"}) == (["opens_late"], None)
        assert corner(road, {"change": "none"}) == ([], None) == corner(road, {"severity": "hairpin"})


def test_dont_cut_is_suggested_with_something_at_the_inside_edge():
    plan, s = _road([("straight", 300), ("arc", 40, 80), ("straight", 300), ("arc", 200, -20), ("straight", 300)])
    here = {"xy": tuple(plan[int(np.argmin(np.abs(s - 328.0)))]), "index": 0}

    def corners(*edits, close=((328.0, 1, 0.21), (330.0, 1, 0.12)), **k):
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True, edits=list(edits), close=close, **k)["tokens"]
        return [t for t in toks if t["kind"] == "corner"]

    first = corners()[0]
    assert first["suggest_cut"] == "dont_cut" and first["close_m"] == 0.12 and first["modifiers"] == []
    assert "suggest_cut" not in corners(close=[(328.0, -1, 0.1)])[0]  # on the outside
    assert "suggest_cut" not in corners(close=[(250.0, 1, 0.1)])[0]  # before the corner
    assert "suggest_cut" not in corners(rules=1)[0]
    assert "suggest_cut" not in corners(close=[(690.0, -1, 0.1)])[1]  # too fast a corner to cut
    for cut in ("dont_cut", "none"):
        c = corners({**here, "cut": cut})[0]
        assert "suggest_cut" not in c and c["modifiers"] == [m for m in [cut] if m != "none"]


def _joints(plan, s, **k):
    toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True, **k)["tokens"]
    return [(t["severity"], t.get("link"), t["subcall"]) if t["kind"] == "corner" else t["distance_call_m"]
            for t in toks if t["kind"] != "finish"]  # fmt: skip


def test_into_a_tighter_corner_and_to_one_as_fast_or_faster():
    plan, s = _road([("straight", 300), ("arc", 120, 40), ("arc", 25, -90), ("arc", 25, 90), ("arc", 120, -40), ("straight", 300)])  # fmt: skip
    joints = _joints(plan, s)
    grades = [int(g) for g, _, _ in joints]
    assert grades[0] > grades[1] and grades[2] < grades[3]
    assert [link for _, link, _ in joints] == [None, "into", "into" if grades[2] < grades[1] else "and", "and"]
    # snow and earlier calls: the builder's own rule, by the distance
    for old in ({"rules": 1}, {"grip": np.full(len(s), 0.5)}):
        assert all(x[1] is None for x in _joints(plan, s, **old))


def test_a_full_call_gives_the_next_one_its_joining_word():
    bends = [("arc", 40, 60 * (-1) ** n) for n in range(9)]
    plan, s = _road([("straight", 300), *bends, ("straight", 300)])
    joints = _joints(plan, s)
    firsts = [n for n, (_, _, sub) in enumerate(joints) if sub == 1]
    assert len(joints) == 9 and len(firsts) >= 3
    assert joints[0][1] is None and all(link in ("into", "and") for _, link, _ in joints[1:])
    assert [x[1] for x in _joints(plan, s, rules=1) if x[2] == 1] == [None] * len(firsts)
    # a call of its own by hand: nothing said between them
    n = firsts[1] - 1
    toks = [t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, gentle=True)["tokens"] if t["kind"] == "corner"]
    k = int(np.argmin(np.abs(s - (toks[n]["corner_start_m"] + toks[n]["corner_end_m"]) / 2)))
    own = _joints(plan, s, edits=[{"xy": tuple(plan[k]), "index": 0, "link_next": "none"}])
    assert own[n + 1][1] is None and own[n + 1][2] == 1
    # the word chosen by hand stands there too, whatever the grades say: here the first call is full, with 4 corners
    mids = [int(np.argmin(np.abs(s - (c["corner_start_m"] + c["corner_end_m"]) / 2))) for c in toks]
    for word in ("into", "and"):
        by_hand = [{"xy": tuple(plan[k]), "index": n, "link_next": word} for n, k in enumerate(mids[:4])]
        assert _joints(plan, s, edits=by_hand)[4][1:] == (word, 1)


def test_a_short_straight_is_said_as_a_distance_the_game_has():
    import tomllib

    from acr_map_generator.core.paths import INSTALL_DIR
    from acr_map_generator.export.pacenotes import SAID_M

    layout = tomllib.loads((INSTALL_DIR / "builder/config/pacenote-map.toml").read_text(encoding="utf-8"))["layout"]
    assert list(SAID_M) == layout["straight_values_m"]

    def between(metres, **k):
        road = [("straight", 300), ("arc", 30, 90), ("straight", metres), ("arc", 30, -90), ("straight", 300)]
        return [x for x in _joints(*_road(road), **k)[1:-1] if isinstance(x, float)]

    assert between(20) == [] and between(45) == [40.0] and between(45, rules=1) == []
    assert between(135) == [100.0] and between(135, rules=1) == [110.0]  # the co-driver has no 110


def test_changes_by_hand_are_carried_to_the_newer_automatic_calls():
    from acr_map_generator.export.pacenotes import carry_edits

    # a tight corner, a gentle one the first rules do not find, and two the same way that are one now
    plan, s = _road(
        [("straight", 300), ("arc", 30, 90), ("straight", 200), ("arc", 250, -10), ("straight", 200)]
        + [("arc", 150, 30), ("arc", 240, 14), ("arc", 150, 30), ("straight", 300)]
    )
    z = np.zeros(len(s))

    def corners(edits, rules, **k):
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=edits, rules=rules, gentle=rules > 0, **k)["tokens"]
        return [t for t in toks if t["kind"] == "corner"]

    def at(c):
        return tuple(plan[int(np.argmin(np.abs(s - (c["corner_start_m"] + c["corner_end_m"]) / 2)))])

    old, new = corners([], 0), corners([], 2)
    assert len(old) == 3 and len(new) == 3  # the gentle one more, and the last two as one
    first = {"xy": at(old[0]), "cut": "cut"}
    added = {"xy": at(new[1]), "add": True, "severity": "5", "direction": "right"}
    edits, look = carry_edits(plan, s, 0.0, s[-1], [first, added], z, None, 0)
    assert edits == [first, {**added, "add": False}] and look == []
    now = corners(edits, 2)
    assert len(corners([first, added], 2)) == 4 and len(now) == 3  # as they were, the gentle one would be there twice
    assert "cut" in now[0]["modifiers"] and now[1]["severity"] == "5"
    # one of the two that are one now taken away: it stays, and the place is told
    edits, look = carry_edits(plan, s, 0.0, s[-1], [{"xy": at(old[2]), "delete": True}], z, None, 0)
    assert edits == [] and len(look) == 1 and old[2]["corner_start_m"] <= look[0] <= old[2]["corner_end_m"]
    # both changed: both still said
    both = [{"xy": at(old[1]), "severity": "2"}, {"xy": at(old[2]), "severity": "square"}]
    edits, look = carry_edits(plan, s, 0.0, s[-1], both, z, None, 0)
    assert [t["severity"] for t in corners(edits, 2)][-2:] == ["2", "square"] and len(look) == 1
    # both taken away: gone
    edits, look = carry_edits(plan, s, 0.0, s[-1], [{**e, "delete": True} for e in both], z, None, 0)
    assert len(corners(edits, 2)) == 2


def test_two_corners_the_same_way_with_a_short_straight_are_two_calls():
    from acr_map_generator.export.pacenotes import carry_edits

    def corners(road, edits=(), rules=2, **k):
        plan, s = road
        toks = make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=list(edits), rules=rules, gentle=rules > 0, **k)["tokens"]
        return [t for t in toks if t["kind"] == "corner"]

    two = _road([("straight", 200), ("arc", 60, 45), ("straight", 20), ("arc", 60, 45), ("straight", 200)])
    now = corners(two)
    assert [t["direction"] for t in now] == ["left", "left"] and now[0]["severity"] == now[1]["severity"]
    assert now[1]["link"] == "and" and now[0]["corner_end_m"] == now[1]["corner_start_m"]
    assert len(corners(two, rules=1)) == 1  # calls changed by hand on the earlier ones keep it
    assert len(corners(two, grip=np.full(len(two[1]), 0.5))) == 1  # snow is as it was
    # one bend all along, and one that only eases a little, stay one
    assert len(corners(_road([("straight", 200), ("arc", 60, 100), ("straight", 200)]))) == 1
    eases = [("straight", 200), ("arc", 60, 45), ("arc", 90, 20), ("arc", 60, 45), ("straight", 200)]
    assert len(corners(_road(eases))) == 1

    # changes by hand made when they were one: a removal takes both, another is on one of them and the place is told
    plan, s = two
    old = corners(two, rules=1)[0]
    at = tuple(plan[int(np.argmin(np.abs(s - (old["corner_start_m"] + old["corner_end_m"]) / 2)))])
    z = np.zeros(len(s))
    edits, look = carry_edits(plan, s, 0.0, s[-1], [{"xy": at, "delete": True}], z, None, 1)
    assert corners(two, edits) == [] and look == []
    edits, look = carry_edits(plan, s, 0.0, s[-1], [{"xy": at, "cut": "cut"}], z, None, 1)
    assert sum("cut" in t["modifiers"] for t in corners(two, edits)) == 1 and len(look) == 1


def _runs(*parts):
    """[(surface, to_m)] -> Stage.surface_runs' stretches."""
    starts = [0.0, *(b for _, b in parts)]
    return [{"from_m": a, "to_m": b, "surface": surface} for a, (surface, b) in zip(starts, parts, strict=False)]


def _said(runs, edits=None, **k):
    p, s = _road([("straight", 400), ("arc", 40, 90), ("straight", 400)])
    pn = make_pacenotes(p, s, 50.0, s[-1] - 50.0, 0.0, edits=edits, gentle=True, runs=runs, **k)
    return [(t["kind"], t.get("extras")) for t in pn["tokens"] if t["kind"] in ("corner", "note")], p


def test_a_new_surface_is_said_where_it_starts():
    corner = ("corner", None)
    # on the straight, by itself; in the corner, with it
    assert _said(_runs(("TarmacSmooth", 200), ("GravelFine", 900)))[0] == [("note", ["OnGravel"]), corner]
    assert _said(_runs(("GravelFine", 430), ("TarmacSmooth", 900)))[0] == [("corner", ["OnAsphalt"])]
    # not for a short stretch, another kind of tarmac, snow, nor in calls of earlier rules
    for runs in (
        _runs(("TarmacSmooth", 200), ("GravelFine", 210), ("TarmacSmooth", 900)),
        _runs(("TarmacSmooth", 200), ("Concrete", 900)),
        _runs(("TarmacSmooth", 200), ("SnowSweden", 900)),
    ):
        assert _said(runs)[0] == [corner]
    assert _said(_runs(("TarmacSmooth", 200), ("GravelFine", 900)), rules=1)[0] == [corner]


def test_a_new_surface_goes_by_hand_as_any_other_word():
    runs = _runs(("TarmacSmooth", 200), ("GravelFine", 900))
    _, p = _said(runs)
    there, near = tuple(p[400]), tuple(p[460])
    assert _said(runs, [{"xy": there, "delete": True}])[0] == [("corner", None)]
    by_hand = [{"xy": near, "add": True, "extras": ["Caution", "OnGravel"]}]
    assert _said(runs, by_hand)[0] == [("note", ["Caution", "OnGravel"]), ("corner", None)]


def _hinted(width=6.0, crossfall=0.0, grip=0.95, edits=()):
    """A straight, a left corner (400 to 463 m) and a straight: (the corner's suggested words, those with no call)."""
    from acr_map_generator.export.road_hints import add_hints

    p, s = _road([("straight", 400), ("arc", 40, 90), ("straight", 400)])
    width, crossfall, grip = (np.broadcast_to(v(s) if callable(v) else v, s.shape) for v in (width, crossfall, grip))
    edits = [{**e, "xy": tuple(p[int(np.searchsorted(s, e["m"]))])} for e in edits]
    a, b = 50.0, float(s[-1]) - 50.0
    tokens = make_pacenotes(p, s, a, b, 0.0, edits=edits, grip=grip, gentle=True)["tokens"]
    alone = add_hints(tokens, p, s, a, b, grip, width, crossfall, edits)
    corner = next(t for t in tokens if t["kind"] == "corner")
    return corner.get("suggest_words"), alone


def test_narrows_and_widens_are_suggested():
    offered, alone = _hinted(width=lambda s: np.where((s > 200) & (s < 300), 4.0, 7.0))
    assert offered is None and [h["word"] for h in alone] == ["Narrows", "Widens"]
    assert [(h["from_m"], h["to_m"]) for h in alone] == [(7.0, 4.0), (4.0, 7.0)]
    assert abs(alone[0]["at_m"] - 200) < 15 and abs(alone[1]["at_m"] - 300) < 15
    assert _hinted(width=lambda s: np.where(s > 430, 4.0, 7.0))[0][0]["word"] == "Narrows"  # in the corner
    assert _hinted(width=lambda s: np.where(s > 200, 7.0, 10.0)) == (None, [])  # wide still
    assert _hinted(width=lambda s: np.where(s > 200, 5.0, 6.5)) == (None, [])  # hardly narrower


def test_bad_camber_is_suggested():
    # a left corner: its left side higher tilts the road to the outside
    assert _hinted(crossfall=0.08) == ([{"word": "BadCamber", "slope_pct": 8}], [])
    assert _hinted(crossfall=-0.08) == (None, []) and _hinted(crossfall=0.06) == (None, [])


def test_no_bad_camber_where_the_road_bed_is_not_clear():
    """The line on the bank beside the road: its slope is the bank's."""
    for doubtful, offered in ((430, None), (370, None), (200, 1)):  # in the corner (400 to 463 m), just before, far
        hints, _ = _hinted(crossfall=lambda s, m=doubtful: np.where(np.abs(s - m) < 3, np.nan, 0.08))
        assert (hints and len(hints)) == offered


def test_words_chosen_at_the_next_corner_are_not_this_ones():
    from acr_map_generator.export.road_hints import add_hints

    p, s = _road([("straight", 300), ("arc", 30, 90), ("straight", 14), ("arc", 30, -90), ("straight", 300)])
    flat = np.zeros(len(s))
    tilt = np.where(s < 354, 0.08, -0.08)  # to the outside in both
    grip = np.full(len(s), 0.95)

    def suggested(*edits):
        edits = [{**e, "xy": tuple(p[int(np.searchsorted(s, e["m"]))])} for e in edits]
        tokens = make_pacenotes(p, s, 50.0, s[-1] - 50.0, 0.0, edits=edits, grip=grip, gentle=True)["tokens"]
        add_hints(tokens, p, s, 50.0, s[-1] - 50.0, grip, flat + 6.0, tilt, edits)
        return [bool(t.get("suggest_words")) for t in tokens if t["kind"] == "corner"]

    assert suggested() == [True, True]
    grade, words = {"m": 325, "severity": "3"}, {"m": 362, "extras": ["Caution"]}  # 10 m or so from the first corner
    assert suggested({**grade, "index": 0}, {**words, "index": 1}) == [True, False]
    assert suggested(grade, words) == [True, False]  # a variant's, from the full stage


def test_what_is_suggested_waits_for_the_stage_maker():
    def narrow(s):
        return np.where(s > 200, 4.0, 7.0)

    at = _hinted(width=narrow)[1][0]["at_m"]
    assert _hinted(width=narrow, edits=[{"m": at, "delete": True}]) == (None, [])  # no
    assert _hinted(width=narrow, edits=[{"m": at, "add": True, "extras": ["Narrows"]}]) == (None, [])  # said
    # the corner's words chosen, or none: not offered again; its grade alone changed: still offered
    assert _hinted(crossfall=0.08, edits=[{"m": 430, "extras": ["BadCamber"]}])[0] is None
    assert _hinted(crossfall=0.08, edits=[{"m": 430, "no_words": True}])[0] is None
    assert _hinted(crossfall=0.08, edits=[{"m": 430, "severity": "3"}])[0]
    assert _hinted(width=narrow, crossfall=0.08, grip=0.3) == (None, [])  # not on snow
