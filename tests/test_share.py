"""The uids and revisions of stage packs (core/share.py), and the builder's level in the Stage IR (core/ir_level.py)."""

import json
import shutil

import pytest

from acr_map_generator.core import ir_level, share
from acr_map_generator.core import stage as stage_mod


def _records(folder):
    return share.ensure_location(folder.parent), share.ensure_stage(folder / f"{folder.name}.toml")


def test_a_uid_is_made_once_and_kept(example_location):
    folder = example_location()
    loc, st = _records(folder)
    assert share.UID.fullmatch(loc["uid"]) and share.UID.fullmatch(st["uid"]) and loc["uid"] != st["uid"]
    assert loc["revision"] == st["revision"] == 0
    assert _records(folder) == (loc, st)
    stage_mod.load_stage("x_t")  # the files beside it do not get in the way


def test_a_renamed_stage_and_project_keep_theirs(example_location):
    folder = example_location()
    loc, st = _records(folder)
    stage_mod.move_stage("x_t", "x_ss4")
    stage_mod.move_location("x", "y")
    moved = folder.parent.parent / "y" / "ss4"
    loc2, st2 = _records(moved)
    assert (loc2["uid"], st2["uid"]) == (loc["uid"], st["uid"])
    assert (loc2["of"], st2["of"]) == ("y", "y_ss4")


def test_a_copied_stage_gets_a_new_uid_and_starts_again(example_location):
    folder = example_location()
    _, st = _records(folder)
    path = share.stage_share(folder / "t.toml")
    share.exported(path, st, "abc")
    copy = folder.parent / "u"
    shutil.copytree(folder, copy)
    for f in list(copy.iterdir()):
        f.rename(f.with_name("u" + f.name[1:]))
    new = share.ensure_stage(copy / "u.toml")
    assert new["uid"] != st["uid"] and new["revision"] == 0
    assert share.ensure_stage(folder / "t.toml")["uid"] == st["uid"]


def test_a_copied_project_gets_new_uids(example_location):
    folder = example_location()
    loc, st = _records(folder)
    copy = folder.parent.parent / "z"
    shutil.copytree(folder.parent, copy)
    (copy / "x.acrmg").rename(copy / "z.acrmg")
    loc2, st2 = _records(copy / "t")
    assert loc2["uid"] != loc["uid"] and st2["uid"] != st["uid"]
    assert _records(folder) == (loc, st)


def test_the_revision_goes_up_only_with_other_content(example_location):
    path = share.stage_share(example_location() / "t.toml")
    rec = share.ensure_stage(path.with_name("t.toml"))
    assert share.next_revision(rec, "a") == 1
    rec = share.exported(path, rec, "a")
    assert rec["revision"] == 1 and share.next_revision(rec, "a") == 1 and share.next_revision(rec, "b") == 2
    share.exported(path, rec, "a")
    assert share.read(path)["revision"] == 1
    share.exported(path, rec, "b")
    assert share.read(path)["revision"] == 2


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[]",
        "{}",
        json.dumps({"schema": "acrmg/share", "version": 2, "uid": "", "of": "x", "revision": 1, "content": ""}),
        json.dumps({"schema": "acrmg/share", "version": 1, "uid": "X", "of": "x", "revision": 1, "content": ""}),
    ],
)
def test_a_file_that_cannot_be_read_is_never_replaced(example_location, text):
    project = example_location().parent
    path = share.location_share(project)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(share.ShareError):
        share.ensure_location(project)
    assert path.read_text(encoding="utf-8") == text


def test_the_level_of_a_stage_ir():
    assert 1 <= ir_level.OLDEST <= ir_level.LEVEL and 1 <= ir_level.NEEDS <= ir_level.LEVEL
    assert ir_level.of({"builder": ir_level.written()}) == ir_level.written()
    assert ir_level.written()["needs"] == 1 and ir_level.written(road_marks=True)["needs"] == 2
    for b in (None, 1, {}, {"made_for": 1}, {"made_for": True, "needs": 1}, {"made_for": 1, "needs": 2}):
        assert ir_level.of({"builder": b}) is None
    assert ir_level.of({}) is None
