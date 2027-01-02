"""Projects made with a newer app (core/newer.py): what this one does not know is kept, and one it would build wrong is
read-only."""

import json
import shutil

import pytest
from browser_page import use
from conftest import EXAMPLE

from acr_map_generator.core import newer, paths
from acr_map_generator.core import stage as stage_mod

ISLAND = {
    "type": "Feature",
    "properties": {"role": "island", "kerb_m": 0.1, "top": {"kind": "grass"}},
    "geometry": {"type": "Polygon", "coordinates": [[[6.1, 45.1, 3], [6.2, 45.1, 3], [6.2, 45.2, 3], [6.1, 45.1, 3]]]},
}


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    return p


def _route(project, stage="ss1"):
    return project / stage / f"{stage}.route.geojson"


def _read(project, stage="ss1"):
    return json.loads(_route(project, stage).read_text(encoding="utf-8"))


def _change(project, change, stage="ss1"):
    doc = _read(project, stage)
    change(doc)
    _route(project, stage).write_text(json.dumps(doc), encoding="utf-8")
    return doc


def _session(project):
    from acr_map_generator.session import Session

    return Session(project / "la_fauge.acrmg")


def _of(doc, role):
    return [f for f in doc["features"] if f["properties"]["role"] == role]


def _add_side_roads(doc):
    """Three of the example's side roads, named A, B and B, each with an id and a property of a newer app's."""
    sides = _of(doc, "side_road")[:3]
    doc["features"] = [f for f in doc["features"] if f["properties"]["role"] != "side_road"] + sides
    for i, name in enumerate(["A Gravel", "B Gravel", "B Gravel"]):
        sides[i]["id"] = f"side{i}"
        sides[i]["properties"].update(name=name, width_m=3 + i)


def _mark(version):
    return lambda doc: doc["properties"].update(needs_version=version)


def test_save_keeps_what_it_does_not_know(project):
    cobbles = {
        "type": "Feature",
        "properties": {"role": "mark", "name": "CobbleWet"},
        "geometry": {"type": "Point", "coordinates": [6.1, 45.1]},
    }

    def change(doc):
        doc["name"] = "from a GIS"
        doc["properties"]["lighting"] = ["night"]
        doc["features"].insert(0, ISLAND)
        doc["features"].append(cobbles)
        _of(doc, "route")[0]["properties"]["lanes"] = 2
        _of(doc, "mark")[0]["properties"]["sign"] = "big"
        _add_side_roads(doc)

    _change(project, change)
    s = _session(project)
    assert s.needs == ""
    s.set_color("SS1", "#112233")
    for _ in range(2):  # the second Save starts from what the first wrote
        s.save()
        doc = _read(project)
        assert _of(doc, "island") == [ISLAND] and doc["name"] == "from a GIS"
        assert doc["properties"]["lighting"] == ["night"] and doc["properties"]["color"] == "#112233"
        assert [f for f in _of(doc, "mark") if f["properties"]["name"] == "CobbleWet"] == [cobbles]
        assert _of(doc, "route")[0]["properties"]["lanes"] == 2
        assert [f["properties"].get("sign") for f in _of(doc, "mark")].count("big") == 1
        sides = _of(doc, "side_road")
        assert [(f["id"], f["properties"]["width_m"]) for f in sides] == [("side0", 3), ("side1", 4), ("side2", 5)]
        s.set_color("SS1", "#112233")


def test_a_project_without_anything_new_is_written_as_before(project):
    s = _session(project)
    s.set_color("SS2", "#112233")
    s.save()
    for stage in ("ss1", "ss2", "ss3"):
        doc = _read(project, stage)
        assert set(doc) == newer.KNOWN_TOP and set(doc["properties"]) <= newer.KNOWN_STAGE
        for f in doc["features"]:
            assert set(f) == newer.KNOWN_FEATURE and set(f["properties"]) == newer.KNOWN_ROLE[f["properties"]["role"]]


def test_what_is_kept_follows_a_change(project):
    sides = [f["geometry"]["coordinates"] for f in _of(_change(project, _add_side_roads), "side_road")]
    s = _session(project)
    roads = [[*sides[0][:-1], [sides[0][-1][0] + 0.0001, sides[0][-1][1]]], sides[2]]  # A redrawn, the first B deleted
    s.set_side_roads("SS1", [{"name": n, "coords": c} for n, c in zip(["A Gravel", "B TarmacSmooth"], roads)])
    s.save()
    got = {f["properties"]["name"]: f["properties"].get("width_m") for f in _of(_read(project), "side_road")}
    assert got == {"A Gravel": 3, "B TarmacSmooth": 5}  # by its name, and by its place; the deleted one's gone


def test_a_renamed_stage_keeps_it_and_a_deleted_one_leaves_nothing(project, monkeypatch):
    import sys
    import types

    bin_ = types.ModuleType("send2trash")  # the GUI's dependency, not installed for the tests
    bin_.send2trash = shutil.rmtree
    monkeypatch.setitem(sys.modules, "send2trash", bin_)
    for stage in ("ss1", "ss3"):
        _change(project, lambda doc: doc["features"].append(ISLAND), stage)
    s = _session(project)
    s.rename("SS3", "SS4")
    s.delete_stage("SS1")
    s.save_all(move=True)
    assert _of(_read(project, "ss4"), "island") == [ISLAND] and not _route(project).exists()
    assert not _of(_read(project, "ss2"), "island")


@pytest.mark.parametrize("this, needed, read_only", [
    ("0.16.0", "0.17.0", True), ("0.17.0", "0.17.0", False), ("0.17.0-beta", "0.17.0", False),
    ("0.18.1", "0.17.0", False), ("0.9.0", "0.10.0", True), ("", "0.17.0", False),
])  # fmt: skip
def test_which_versions_it_is_read_only_for(project, monkeypatch, this, needed, read_only):
    monkeypatch.setattr(paths, "app_version", lambda: this)
    _change(project, _mark(needed), "ss2")
    assert newer.needs(project) == (needed if read_only else "")


def test_the_mark_in_the_project_file_and_the_highest_of_several(project):
    f = project / "la_fauge.acrmg"
    f.write_text('needs_version = "98.0"\n' + f.read_text(encoding="utf-8"), encoding="utf-8")
    assert newer.needs(project) == "98.0"
    _change(project, _mark("99.0.0"), "ss3")
    assert newer.needs(project) == "99.0.0"


def _splits(doc):
    return [f for f in _of(doc, "mark") if f["properties"]["name"] == "split"]


def _edit_marks(project, change):
    """The stage's marks as the page sends them, changed, then saved."""
    s = _session(project)
    marks = s.outline("SS1")["marks"]
    change(marks)
    s.set_marks("SS1", marks)
    s.save()
    return _read(project)


def _signed(doc):
    first, second = _splits(doc)[:2]
    first["properties"]["sign"] = "big"


def test_of_two_of_a_name_the_one_changed_keeps_its_own(project):
    _change(project, _signed)

    def move(marks):
        m = next(m for m in marks if m["name"] == "split")
        m["lon"] += 0.0001

    assert [f["properties"].get("sign") for f in _splits(_edit_marks(project, move))] == ["big", None]


def test_of_two_of_a_name_the_one_deleted_gives_nothing_to_the_other(project):
    _change(project, _signed)
    doc = _edit_marks(project, lambda marks: marks.remove(next(m for m in marks if m["name"] == "split")))
    assert [f["properties"].get("sign") for f in _splits(doc)] == [None]


def test_two_marks_in_one_place_and_a_name_it_only_half_knows(project):
    def change(doc):
        start = next(f for f in _of(doc, "mark") if f["properties"]["name"] == "start")
        for name in ("GravelHard", "CobbleWet split"):
            mark = json.loads(json.dumps(start))
            mark["properties"].update(name=name, wet=True)
            doc["features"].append(mark)

    _change(project, change)
    s = _session(project)
    s.set_color("SS1", "#112233")
    s.save()
    wet = [f["properties"]["name"] for f in _of(_read(project), "mark") if f["properties"].get("wet")]
    assert wet == ["GravelHard", "CobbleWet split"]


def _files(project):
    return {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()}


def test_a_read_only_project_is_shown_and_not_changed(project):
    from acr_map_generator import pipeline
    from acr_map_generator.gui.api import Api

    _change(project, _mark("99.0.0"))
    stage_mod.terrain_draft_path("la_fauge_ss2").write_text(  # left by an app that did not know the mark
        (project / "ss2" / "ss2.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    before = _files(project)
    api = Api()
    info = api.open_file(str(project))
    assert info["read_only"] == "99.0.0" and len(info["stages"]) == 3
    assert "left_unsaved" not in info and info["terrain_unsaved"] == []  # nothing to ask about: it cannot be saved
    assert api.outline("SS1")["trace"]
    for answer in (
        api.set_marks("SS1", []),
        api.edit_location("Other"),
        api.rename("SS1", "SS9"),
        api.save(),
        api.build(["SS1"]),
        api.fetch(["SS1"]),
        api.install(["SS1"]),
        api.discard_unsaved(),
        api.export_kml(),
    ):
        assert answer["read_only"] == "99.0.0" and "99.0.0" in answer["error"]
    assert api._session.edited == [] and not api._session.location_edited

    s = _session(project)  # not through the app's calls
    s.set_color("SS1", "#112233")
    for write in (
        s.save,
        s.save_all,
        lambda: s.write("SS1"),
        lambda: pipeline.build("la_fauge_ss1"),
        lambda: stage_mod.new_stage("la_fauge_ss9"),
    ):
        with pytest.raises(newer.NewerProject):
            write()
    assert _files(project) == before


def test_a_read_only_project_closes_without_asking(project, monkeypatch):
    from acr_map_generator.gui import app
    from acr_map_generator.gui.api import Api

    _change(project, _mark("99.0.0"))
    api = Api()
    api.open_file(str(project))
    api._session._side["SS1"] = []  # filled in from OSM to show the stage (Session._fill_side_roads)
    assert app.closing_need(api) is None


def test_the_command_line_refuses_it_with_a_message(project, monkeypatch, capsys):
    from acr_map_generator import cli

    _change(project, _mark("99.0.0"))
    before = _files(project)
    for args in (["build", "la_fauge_ss1"], ["install", "la_fauge_ss1"], ["pack", "la_fauge"], ["new", "la_fauge_ss9"]):
        monkeypatch.setattr("sys.argv", ["acr-map-generator", *args])
        with pytest.raises(SystemExit) as e:
            cli.main()
        assert "99.0.0" in capsys.readouterr().out + str(e.value), args
    assert _files(project) == before


# The page's calls that leave the open project as it is. A new call of the Api is either here or marked @_changes.
LEAVES_IT = set(
    """
info choose_file choose_import import_route open_file new_project welcome welcome_seen check_update
set_check_updates settings set_view3d choose_work_dir set_work_dir old_projects move_old_projects close_app outline
outlines looks roadside_view rally_view rally_scene variants planting replay_view scenery native_ground scenery_view
draw_snap drawing_line draw_country draw_leg draw_roads draw_through save_logo_template logo_templates
delete_logo_template own_logo_preview own_logo_layers plate_previews part_layers logo_previews export_kml
pack_project preview stage_text build_states fetch_states site_files open_site_files search_place stage_names
warm_satellite imagery_check landuse_check build_status build_cancel install_states menu_preview menu_picture
open_credits open_ir_credits video_credits install_spec uninstall uninstall_lost old_named_stages remove_old_named
install_check pack_plan pack_status pack_cancel pack_show pack_hub pack_share key_state key_make key_unlock
key_backup key_restore hub_key_state hub_key_register hub_key_end key_replace hub_sign_again test_play_options
test_play_cars test_play_prefer test_play built_view ir_view pacenote_view pacenote_guess backgrounds reach_check
terrain_view surface_view road_edges canopy_view land_cover_view pointcloud_view scene3d ground_textures
codriver_voices speak voices fetch_voices stop_speaking log
""".split()
)


def test_every_call_that_changes_the_project_is_refused():
    from acr_map_generator.gui.api import Api

    for name, fn in vars(Api).items():
        if name.startswith("_") or not callable(fn) or getattr(fn, "changes", False):
            continue
        assert name in LEAVES_IT, f"{name}: mark it @_changes, or list it here when it leaves the open project as it is"


def _read_only_page(tmp_path, script):
    """The page with project A opened read-only, through the app's own answer to Open."""
    return use(
        tmp_path,
        """
  const refuse = () => ({ error: "no", read_only: "99.0.0" });
  for (const name of ["set_line", "set_road_edges"]) app.answers[name] = refuse;
  await openProject("A");
  const info = { ...state.file, read_only: "99.0.0" };
  app.answers.open_file = () => info;
  state.file = null;
  await openFile(await api("open_file", "A"));
  await pickStage("SS1");
"""
        + script,
    )


def test_the_page_opens_it_read_only_and_puts_a_refused_change_back(tmp_path):
    banner, disabled, before, after, status, selected, dirty = _read_only_page(
        tmp_path,
        """
  const before = state.stage.trace[0][1];
  await commitLineEdit((c) => { c[0][1] += 0.01; }).catch(() => {});
  await wait(1000);
  return [$("file-warnings").textContent, $("save").disabled, before, state.stage.trace[0][1], $("status").textContent,
    state.stage.label, anyEdits()];""",
    )
    assert "99.0.0" in banner and "read-only" in banner and disabled and not dirty
    assert before == after and "99.0.0" in status and selected == "SS1"


def test_the_page_forgets_refused_edges_and_line_points(tmp_path):
    drawn, verts = _read_only_page(
        tmp_path,
        """
  edgeEdit.label = "SS1";
  await edgeEdit.save([{ side: "left", coords: [[42, 9], [42.1, 9.1]], vertices: [[42, 9], [42.1, 9.1]] }]).catch(() => {});
  Object.assign(build, { verts: [{ lat: 1, lng: 1 }], vertsKey: "SS1" });
  await wait(1000);
  return [edgeEdit.drawn.length, build.verts.length];""",
    )
    assert drawn == 0 and verts == 0
