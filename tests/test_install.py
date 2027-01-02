"""8 · Install (install/): names, spec options, what is installed, and the job that runs the builder. No PowerShell,
builder or game: the commands run here are Python."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import fake_stage

from acr_map_generator import install


def test_acr_ids_are_the_location_and_stage_names():
    assert install.acr_id("perafort", "perafort_ss1") == "AcrMgPerafortSS1"
    assert install.acr_id("perafort", "perafort_col_de_lès") == "AcrMgPerafortColDeLes"
    assert install.acr_id("la_fauge", "la_fauge_ss12") == "AcrMgLaFaugeSS12"
    assert install.acr_id("3valls", "3valls_ss1") == "AcrMg3vallsSS1"


def test_spec_options_from_the_location():
    assert install.spec_options({"id": "perafort", "name": "Perafort", "country": "ES"}) == {
        "location_row": "AcrMgPerafort",
        "country": "ES",
        "weather": "Greece",  # auto: by the Mediterranean
        "logo_style": "charcoal-gold",  # the generated logo's, by default
        "logo_own": True,  # an own logo.png used when there is one
        "logo_frame": True,  # an own logo.png in the plate, by default
        "logo_tag": True,  # with its ACRMG band
        "logo_zoom": 1.0,  # covering the plate
        "logo_x": 0.0,
        "logo_y": 0.0,
        "logo_rotate": 0.0,
        "logo_background": None,  # the style's plate colour
        "logo_text": False,
        "logo_text_colour": "white",
        "logo_text_y": 0.0,
        "plate_border": True,  # the door's rally plate banner with its border
        "plate_options": "style=charcoal-gold",  # how an own plate.png is drawn: in the logo's style
        "edge_posts": False,  # the builder's check of the road's width: off unless the project file asks
        "tile": {"zoom": 1.0, "x": 0.5, "y": 0.5},  # an own tile.png's crop: the largest, centred
        "tile_png": None,  # no project folder for it: the template's tile
    }
    assert install.spec_options({"id": "x", "name": "X", "edge_posts": True})["edge_posts"] is True
    assert install.spec_options({"id": "x", "name": "X", "plate_border": False})["plate_border"] is False
    assert install.spec_options({"id": "x", "name": "X", "country": "ES", "weather": "Sweden"})["weather"] == "Sweden"
    assert install.spec_options({"id": "x", "name": "Côte d'Or"})["location_row"] == "AcrMgCoteDOr"
    assert install.spec_options({"id": "x", "name": "?"})["location_row"] == ""  # no name: gen-ir-spec refuses it


@pytest.mark.parametrize(
    ("lat", "lon", "country", "hours"),
    [
        (58.15, 26.70, "EE", 3),  # Estonia, summer time
        (41.5, 1.5, "ES", 2),  # Catalonia: Central European summer time, not the longitude's 0
        (28.1, -15.4, "ES", 1),  # the Canaries: their own zone
        (-39.7, 176.9, "NZ", 13),  # New Zealand in January (its summer)
        (52.3, -3.4, "GB", 1),
        (-31.4, -64.4, "AR", -3),
        (37.1, -3.6, None, 2),  # no country: the nearest zone of any
    ],
)
def test_the_sky_takes_the_legal_time_of_the_place(lat, lon, country, hours):
    assert install.sky_time_zone(lat, lon, country) == hours


def test_the_stage_start_from_its_stage_ir(tmp_path):
    (tmp_path / "stage.json").write_text(json.dumps({"coordinates": {"start_geo": {"lat": 58.1, "lon": 26.7}}}))
    assert install.start_geo(tmp_path) == (58.1, 26.7)
    sky = install.stage_sky(tmp_path, "EE")  # what the app shows: the place, the date and the legal time
    assert sky == {"lat": 58.1, "lon": 26.7, "date": "2025-07-15", "utc_offset": 3.0}
    (tmp_path / "stage.json").write_text("{}")
    assert install.start_geo(tmp_path) is None
    assert install.stage_sky(tmp_path) is None  # the host's sky


def test_spec_arguments(tmp_path, monkeypatch):
    monkeypatch.setattr(install.folders, "work_dir", lambda: tmp_path / "work")
    args = install.spec_args(Path("ir"), "AcrMgPerafortSS1", {"location_row": "AcrMgPerafort", "country": "ES"})
    assert args[args.index("-Id") + 1] == "AcrMgPerafortSS1"
    assert args[args.index("-ContentRoot") + 1] == install.CONTENT_ROOT
    assert args[args.index("-OutDir") + 1] == str(tmp_path / "work" / "acr" / "specs-ir")
    assert "-SkySection" not in args  # the builder takes the sun of the stage's own place
    assert "-SkyTimeZone:-3" in install.spec_args(Path("ir"), "X", {}, -3.0)  # one argument: not read as a parameter
    assert "-Template" not in args
    assert "-Weather" not in args  # the template's
    args = install.spec_args(Path("ir"), "X", {"weather": "Greece"})
    assert args[args.index("-Weather") + 1] == "Greece"
    assert "-EdgePosts" not in args  # off by default
    assert "-ReplayCameras" in args  # always (#2)
    assert "-EdgePosts" in install.spec_args(Path("ir"), "X", {"edge_posts": True})
    assert not any(a.startswith("-Description") for a in args)  # no text: gen-ir-spec's own
    # the info box as one argument: a text starting with "-" is not read as a parameter name
    assert "-Description:-a text. Made with ACR Map Generator." in install.spec_args(
        Path("ir"), "X", {"description": "-a text. Made with ACR Map Generator."}
    )


def test_spec_options_with_the_stages_carry_the_info_box(tmp_path, monkeypatch):
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.install import stage_spec

    project = tmp_path / "perafort"
    project.mkdir()
    stage_mod.location_file(project).write_text(
        '[location]\nname = "Perafort"\n[author]\nname = "A. Maker"\n[project]\ndescription = "Two roads."\n',
        encoding="utf-8",
    )
    ir = tmp_path / "ir"
    ir.mkdir()
    (ir / "stage.json").write_text(json.dumps({"sources": {"attribution": ["© ICGC, CC BY 4.0"]}}), encoding="utf-8")
    monkeypatch.setattr(stage_mod, "project_dir", lambda _id: project)
    monkeypatch.setattr(stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(stage_spec, "ir_folder", lambda st: ir if st.name == "perafort_ss1" else None)
    loc = {"id": "perafort", "name": "Perafort", "country": "ES"}
    assert "description" not in install.spec_options(loc)  # without the stages: gen-ir-spec's own
    got = install.spec_options(loc, ["perafort_ss1", "perafort_ss2"])["description"]
    assert got == "Two roads. Made by A. Maker. Made with ACR Map Generator. Data: © ICGC, CC BY 4.0."


def test_the_work_folder_is_chosen_in_the_settings(tmp_path, monkeypatch):
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRXS_WORK", raising=False)
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    assert install.work_dir() is None  # no default without the game: it must be on its drive
    assert install.read_state() == {}
    with pytest.raises(RuntimeError, match="not chosen"):
        install.specs_dir()
    monkeypatch.setenv("ACRXS_WORK", str(tmp_path / "env"))
    assert install.work_dir() == tmp_path / "env"
    paths.save_settings({"builder_work": str(tmp_path / "chosen")})
    assert install.work_dir() == tmp_path / "chosen"


def test_the_work_folder_has_a_default_on_the_games_drive(tmp_path, monkeypatch):
    from acr_map_generator.core import paths

    game = tmp_path / "game"
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    default = paths.app_data_dir() / "builder"
    assert install.work_dir() == default and install.work_problem(default, game) is None
    assert install.read_state() == {} and install.lost_stages() == [] and install.old_named() == []
    assert not default.exists()  # looked at only: made by the first job
    monkeypatch.setattr(install.folders, "same_drive", lambda a, b: False)
    assert install.work_dir() is None
    paths.save_settings({"builder_work": str(tmp_path / "chosen")})
    assert install.work_dir() == tmp_path / "chosen"


def test_the_default_work_folder_stays_once_it_was_used(tmp_path, monkeypatch):
    """The game moved to another drive, or not found: its stages are still told, with what is wrong."""
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRXS_WORK", raising=False)
    default, game = paths.app_data_dir() / "builder", tmp_path / "game"
    state = install.folders.state_path(default)
    state.parent.mkdir(parents=True)
    state.write_text('{"ids": ["AcrMgXT"]}', encoding="utf-8")
    monkeypatch.setattr(install.folders, "same_drive", lambda a, b: False)
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    assert install.work_dir() == default and install.read_state()["ids"] == ["AcrMgXT"]
    assert "not on the game's drive" in install.work_problem(default, game)
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    assert install.work_dir() == default


def test_a_default_work_folder_left_unused_is_not_taken_as_used(tmp_path, monkeypatch):
    """Change... makes the default folder to open in it: another one chosen then leaves nothing in it."""
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRXS_WORK", raising=False)
    default, game = paths.app_data_dir() / "builder", tmp_path / "game"
    default.mkdir(parents=True)
    assert install.bring_along(default, tmp_path / "chosen", game) == []
    assert not any(default.iterdir())
    monkeypatch.setattr(install.folders, "same_drive", lambda a, b: False)
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    assert install.work_dir() is None


def test_a_whole_drive_is_no_work_folder(tmp_path, monkeypatch):
    from acr_map_generator.core import paths
    from acr_map_generator.gui.api import Api

    monkeypatch.setattr(install.folders, "game_dir", lambda: tmp_path / "game")
    monkeypatch.setattr(install.folders, "same_drive", lambda a, b: True)  # a temporary folder can be on another one
    assert "whole drive" in Api().set_builder_work(tmp_path.anchor)["error"]
    assert "builder_work" not in paths.load_settings()


@pytest.mark.skipif(sys.platform == "win32", reason="drive letters there")
def test_the_same_drive_is_the_same_file_system(tmp_path, monkeypatch):
    assert install.same_drive(tmp_path / "not" / "made", tmp_path)
    monkeypatch.setattr(install.folders, "_device", lambda p: 1 if p.name == "game" else 2)
    assert not install.same_drive(tmp_path / "work", tmp_path / "game")


def test_the_builder_folder_is_chosen_from_the_current_one(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from acr_map_generator.gui.api import Api

    pytest.importorskip("webview")
    seen, work, game = [], tmp_path / "work", tmp_path / "game"
    api = Api()
    api._window = SimpleNamespace(create_file_dialog=lambda kind, directory: seen.append(directory))
    monkeypatch.setattr(install, "game_dir", lambda: game)
    monkeypatch.setattr(install, "work_dir", lambda: work)
    api.choose_builder_work()
    assert seen.pop() == str(work) and work.is_dir()  # not made yet: made, or Windows opens another one
    monkeypatch.setattr(install, "work_dir", lambda: None)
    api.choose_builder_work()
    assert seen.pop() == str(Path(game).resolve().anchor)
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(install, "work_dir", lambda: tmp_path / "file" / "work")  # cannot be made
    api.choose_builder_work()
    assert seen.pop() == str(Path(game).resolve().anchor)


def test_the_game_folder_chosen_in_the_settings_is_used(tmp_path, monkeypatch):
    from acr_map_generator import codriver
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRMG_ACR_DIR", raising=False)
    bank = tmp_path / "game" / codriver.BANK
    bank.parent.mkdir(parents=True)
    bank.write_bytes(b"")
    paths.save_settings({"acr_dir": str(tmp_path / "game")})
    assert codriver.find_game() == tmp_path / "game"


@pytest.fixture
def builder(tmp_path, monkeypatch):
    """A game folder with ~mods and a builder work folder; the stages' Stage IRs are in tmp_path/ir/<stage id>."""
    game, work = tmp_path / "game", tmp_path / "work"
    install.mods_dir(game).mkdir(parents=True)
    install.dist_dir(work).mkdir(parents=True)
    install.specs_dir(work).mkdir(parents=True)
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)

    def ir_folder(st):
        f = tmp_path / "ir" / st.name
        return f if (f / "stage.json").is_file() else None

    monkeypatch.setattr(install.stage_spec, "read_stage", lambda sid: (fake_stage(sid), None))
    monkeypatch.setattr(install.stage_spec, "ir_folder", ir_folder)
    return tmp_path


def _ir(root: Path, stage_id: str, when: float) -> Path:
    f = root / "ir" / stage_id
    f.mkdir(parents=True)
    (f / "stage.json").write_text("{}", encoding="utf-8")
    os.utime(f / "stage.json", (when, when))
    return f


def _container(acr: str, folder: Path, when: float | None = None) -> None:
    """A stage's whole container: its three files."""
    for ext in (".utoc", ".ucas", ".pak"):
        f = install.container(acr, folder).with_suffix(ext)
        f.write_bytes(b"built")
        if when is not None:
            os.utime(f, (when, when))


def _installed(
    root: Path,
    acr: str,
    ir: Path,
    when: float,
    sky: str | None = None,
    park: bool = True,
    posts: bool | None = False,
    record: bool = True,
    location: dict | None = None,
) -> None:
    """sky: a sky.toml section, as installed before the sky followed the stage; None: the stage's own (spec Sky).
    park: False as installed before the service park. posts: the spec's EdgePosts (None: none, as before it).
    record: what it was built from, without the Stage IR's content (as of another folder: its dates count)."""
    work, mods = root / "work", install.mods_dir(root / "game")
    spec = {"Id": acr, "IrDir": str(ir), "Level": f"/Game/AcrMg/Stages/{acr}/{acr}"}
    spec["Location"] = {"Row": "AcrMgPerafort", "Template": "Alsace", "Plates": True, **(location or {})}
    if posts is not None:
        spec["EdgePosts"] = posts
    if park:
        spec["ServicePark"] = "MonteCarloServicePark"
    if sky:
        spec["SkySection"] = sky
    else:
        spec["Sky"] = {"Latitude": 41.3, "Longitude": 1.1, "TimeZone": 2, "Year": 2025, "Month": 7, "Day": 15}
    spec_file = install.specs_dir(work) / f"{acr.lower()}.json"
    spec_file.write_text(json.dumps(spec), encoding="utf-8")
    os.utime(spec_file, (when - 10, when - 10))  # written before its container was built
    for folder in (install.dist_dir(work), mods):
        _container(acr, folder, when)
    if record:
        rec = install.content_dir(work) / f"{acr.lower()}.json"
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(json.dumps({"ir": "", "builder": install.builder_content()}), encoding="utf-8")
    state = install.state_path(work)
    ids = json.loads(state.read_text(encoding="utf-8"))["ids"] if state.is_file() else []
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"ids": [*ids, acr], "registry": "zz_acrmg_registry_1_P"}), encoding="utf-8")


def test_what_is_installed(builder):
    now = time.time()
    opts = {"location_row": "AcrMgPerafort", "country": "ES"}
    ir1 = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "AcrMgPerafortSS1", ir1, now - 50)  # installed after the IR
    ir2 = _ir(builder, "perafort_ss2", now)
    _installed(builder, "AcrMgPerafortSS2", ir2, now - 50)  # the IR built again since
    _ir(builder, "perafort_ss3", now)  # an IR, not installed
    ir5 = _ir(builder, "perafort_ss5", now - 100)
    _installed(builder, "AcrMgPerafortSS5", ir5, now - 50, sky="spain")  # with the country's sky, as before
    ir6 = _ir(builder, "perafort_ss6", now - 100)
    _installed(builder, "AcrMgPerafortSS6", ir6, now - 50)
    os.utime(
        install.specs_dir(builder / "work") / "acrmgperafortss6.json", (now - 20, now - 20)
    )  # built, not installed
    ir7 = _ir(builder, "perafort_ss7", now - 100)
    _installed(builder, "AcrMgPerafortSS7", ir7, now - 50, park=False)  # before the service park
    stages = [(f"SS{i}", f"perafort_ss{i}") for i in (1, 2, 3, 4, 5, 6, 7)]
    got = install.stage_states(stages, "perafort", opts)
    assert got["SS1"]["state"] == "installed"
    assert got["SS1"]["acr_id"] == "AcrMgPerafortSS1"
    assert got["SS2"]["state"] == "outdated"
    assert got["SS2"]["why"] == ["the Stage IR was built again"]
    assert got["SS3"]["state"] == "none"
    assert got["SS4"]["state"] == "no_ir"
    assert got["SS5"]["state"] == "outdated"
    assert got["SS5"]["why"] == ["the sky now follows the stage's place"]
    assert got["SS6"]["state"] == "outdated"
    assert got["SS6"]["why"] == ["built again, not installed yet"]
    assert got["SS7"]["state"] == "outdated"
    assert got["SS7"]["why"] == ["a service park now stands at the start"]
    # a new info box: every stage of the location is out of date (the menu takes one stage's text)
    boxed = install.stage_states([("SS1", "perafort_ss1")], "perafort", {**opts, "description": "New text."})
    assert boxed["SS1"]["state"] == "outdated" and boxed["SS1"]["why"] == ["the menu's info box changed"]
    install.container("AcrMgPerafortSS1", install.mods_dir(builder / "game")).unlink()  # taken out of ~mods by hand
    assert install.stage_states(stages[:1], "perafort", opts)["SS1"]["state"] == "none"


def test_a_stage_ir_written_again_the_same_is_not_out_of_date(builder, monkeypatch):
    now, work = time.time(), builder / "work"
    ir = _ir(builder, "perafort_ss1", now - 100)
    (ir / "render").mkdir()
    (ir / "render" / "vista.glb").write_bytes(b"glb")
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50)
    rec = install.ir_record(ir, "AcrMgPerafortSS1", work)  # as its container's build started
    os.replace(rec, install.content_dir(work) / "acrmgperafortss1.json")  # as keep spec leaves it
    state = lambda: install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]  # noqa: E731
    assert state()["state"] == "installed"
    for f in (ir / "stage.json", ir / "render" / "vista.glb"):  # stage_ir writes the same bytes again, later
        f.write_bytes(f.read_bytes())
        os.utime(f, (now, now))
    assert state()["state"] == "installed"
    with monkeypatch.context() as m:  # the new dates were recorded: nothing read again
        m.setattr(install.status, "ir_content", lambda *a: pytest.fail("read again"))
        assert state()["state"] == "installed"
    (ir / "render" / "vista.glb").write_bytes(b"glb2")  # another IR
    row = state()
    assert row["state"] == "outdated" and row["why"] == ["the Stage IR was built again"]
    rec = {"ir": "", "builder": install.builder_content()}  # no content kept: by the dates
    (install.content_dir(work) / "acrmgperafortss1.json").write_text(json.dumps(rec), encoding="utf-8")
    (ir / "render" / "vista.glb").write_bytes(b"glb")
    os.utime(ir / "stage.json", (now - 100, now - 100))
    assert state()["state"] == "installed"
    os.utime(ir / "stage.json", (now, now))
    assert state()["state"] == "outdated"


def test_a_stage_built_with_another_builder_is_out_of_date(builder, monkeypatch, tmp_path):
    now, work = time.time(), builder / "work"
    ir = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50)
    tool = tmp_path / "builder"  # a builder of our own to change
    (tool / "tools" / "acr-ref").mkdir(parents=True)
    (tool / "docs").mkdir()
    code = tool / "tools" / "acr-ref" / "Visuals.cs"
    code.write_bytes(b"a\nb\n")
    monkeypatch.setattr(install.folders, "BUILDER", tool)
    os.replace(install.ir_record(ir, "AcrMgPerafortSS1", work), install.content_dir(work) / "acrmgperafortss1.json")
    state = lambda: install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]  # noqa: E731
    assert state()["state"] == "installed"
    code.write_bytes(b"a\r\nb\r\n")  # the same, of a clone with CRLF
    (tool / "docs" / "x.md").write_text("x")  # nothing a container is made of
    (tool / "tools" / "acr-ref" / "obj").mkdir()
    (tool / "tools" / "acr-ref" / "obj" / "Gen.cs").write_text("x")  # its own build output
    assert state()["state"] == "installed"
    os.utime(ir / "stage.json", (now, now))  # the Stage IR written again the same: the builder's record stays
    assert state()["state"] == "installed" and state()["state"] == "installed"
    code.write_bytes(b"a\nc\n")
    row = state()
    assert row["state"] == "outdated" and row["why"] == ["the builder was updated"]
    os.replace(
        install.ir_record(ir, "AcrMgPerafortSS1", work), install.content_dir(work) / "acrmgperafortss1.json"
    )  # installed
    assert state()["state"] == "installed"
    (install.content_dir(work) / "acrmgperafortss1.json").unlink()  # installed before anything was recorded
    os.utime(ir / "stage.json", (now - 100, now - 100))
    assert state()["why"] == ["the builder was updated"]


def test_every_part_of_the_builder_that_is_watched_is_there():
    assert all(any(install.BUILDER.glob(g)) for g in install.BUILDER_SOURCES)


def test_the_build_records_the_stage_ir_it_is_built_from(builder, monkeypatch):
    job = _install_job(builder, monkeypatch, ["perafort_ss1"])
    work = builder / "work"
    (_, build, start), (_, keep, keep_step) = job.plan[1], job.plan[2]
    assert (build, keep) == ("build", "keep spec")
    spec = install.pending_dir(work) / "acrmgperafortss1.json"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("{}")  # what gen-ir-spec wrote
    command = start()  # as the build starts
    assert "mods/additive/build.ps1" in " ".join(command).replace("\\", "/")
    pending = install.content_dir(work) / "acrmgperafortss1.pending.json"
    rec = json.loads(pending.read_text(encoding="utf-8"))
    ir = builder / "ir" / "perafort_ss1"
    assert rec["ir"] == str(ir.resolve()) and rec["content"] == install.ir_content(ir)
    assert rec["builder"] == install.builder_content()
    keep_step()
    assert not pending.exists() and (install.content_dir(work) / "acrmgperafortss1.json").is_file()


def test_stages_whose_acr_ids_differ_only_in_case_are_refused(builder):
    work, now = builder / "work", time.time()

    def ir(stage: str) -> Path:  # <project>/<stage>/stage_ir/<IR id>/
        f = builder / "perafort" / stage / "stage_ir" / "full"
        f.mkdir(parents=True)
        (f / "stage.json").write_text("{}", encoding="utf-8")
        return f

    ss1, ss_1 = ir("ss1"), ir("ss_1")
    assert install.clash([("perafort_ss1", ss1, "AcrMgPerafortSS1")], work) is None
    both = [("perafort_ss1", ss1, "AcrMgPerafortSS1"), ("perafort_ss_1", ss_1, "AcrMgPerafortSs1")]
    assert "perafort_ss1 and perafort_ss_1" in install.clash(both, work)
    _installed(builder, "AcrMgPerafortSS1", ss1, now)
    assert install.clash([("perafort_ss1", ss1, "AcrMgPerafortSS1")], work) is None  # itself, installed again
    assert "perafort_ss_1" in install.clash([("perafort_ss_1", ss_1, "AcrMgPerafortSs1")], work)
    shutil.rmtree(builder / "perafort" / "ss1")  # the stage installed first is gone from its project: its id is free
    assert install.clash([("perafort_ss_1", ss_1, "AcrMgPerafortSs1")], work) is None


def test_an_installed_stage_whose_ir_is_gone_stops_the_install_before_the_builds(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "requirements", lambda: [])
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, None))
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    work, now = builder / "work", time.time()
    ss1, ss2 = _ir(builder, "perafort_ss1", now), _ir(builder, "perafort_ss2", now)
    _installed(builder, "AcrMgPerafortSS1", ss1, now)
    _installed(builder, "AcrMgOldSS8", builder / "moved" / "ss8", now)  # its project moved since
    assert "AcrMgOldSS8" in install.lost_ir(work, set())
    assert install.lost_ir(work, {"acrmgoldss8"}) is None  # written again first
    with pytest.raises(RuntimeError, match="AcrMgOldSS8.*install it again from its project"):
        install.install_job([("perafort_ss2", ss2, "AcrMgPerafortSS2")], {}, log=lambda line: None)
    with pytest.raises(RuntimeError, match="AcrMgOldSS8"):
        install.uninstall_job(["AcrMgPerafortSS1"], log=lambda line: None)
    install.uninstall_job(["AcrMgOldSS8"], log=lambda line: None)  # taking it out is what fixes it
    assert install.lost_stages(work) == [{"id": "AcrMgOldSS8", "ir": str(builder / "moved" / "ss8")}]
    (builder / "moved" / "ss8").mkdir(parents=True)
    (builder / "moved" / "ss8" / "stage.json").write_text("{}", encoding="utf-8")
    assert install.lost_ir(work, set()) is None


@pytest.mark.parametrize("running", [False, True])
def test_the_game_is_looked_for_once(builder, monkeypatch, running):
    """The row and its detail are of the same look: the game may close between two."""
    looks = []
    monkeypatch.setattr(install.needs, "_run", lambda args, **kw: None)
    monkeypatch.setattr(install.needs, "game_running", lambda: looks.append(1) or running)
    closed = [r for r in install.requirements() if r["key"] == "closed"]
    assert len(looks) == 1
    assert [(r["ok"], bool(r["detail"])) for r in closed] == [(not running, running)]


def test_stages_deleted_from_their_project_are_taken_out_from_the_app(builder, monkeypatch):
    """Two of them: each alone is refused for the other, and neither has a row in the open project."""
    from acr_map_generator.gui.api import Api

    monkeypatch.setattr(install.needs, "requirements", lambda: [])
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, None))
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.InstallJob, "start", lambda self: self)  # its steps are not run
    work, now = builder / "work", time.time()
    _installed(builder, "AcrMgPerafortSS1", _ir(builder, "perafort_ss1", now), now)
    for acr in ("AcrMgPerafortSS2", "AcrMgPerafortSS3"):
        _installed(builder, acr, builder / "deleted" / acr, now)
    api = Api()
    lost = [s["id"] for s in api.install_states()["lost"]]  # no project open: shown all the same
    assert lost == ["AcrMgPerafortSS2", "AcrMgPerafortSS3"]
    assert "AcrMgPerafortSS3" in api.uninstall_lost(["AcrMgPerafortSS2"])["error"]
    assert "AcrMgPerafortSS1" in api.uninstall_lost(["AcrMgPerafortSS1"])["error"]  # its Stage IR is there
    assert api.uninstall_lost(lost)["kind"] == "uninstall"
    steps = api._install.plan
    assert "acrmgperafortss1.json" in steps[0][2]()[-1] and "acrmgperafortss2" not in steps[0][2]()[-1]
    steps[1][2]()
    assert install.lost_stages(work) == []


def test_a_stage_file_that_does_not_load_is_shown(builder, monkeypatch):
    monkeypatch.setattr(
        install.stage_spec, "read_stage", lambda sid: (None, "roadside: Extra inputs are not permitted")
    )
    row = install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]
    assert row["state"] == "no_ir"
    assert "roadside" in row["error"]


def _job(kind, steps, tmp_path, lines):
    return install.InstallJob(kind, steps, env=dict(os.environ), cwd=tmp_path, log=lines.append).start()


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_the_job_runs_its_steps_in_order(tmp_path):
    lines, seen = [], []
    job = _job(
        "install",
        [
            ("s1", "spec", py("print('wrote spec')")),
            ("s1", "build", lambda: seen.append("built")),
            (None, "install", py("print('installed é')")),
        ],
        tmp_path,
        lines,
    )
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "done"
    assert [s["status"] for s in snap["steps"]] == ["done", "done", "done"]
    assert seen == ["built"]
    assert "  wrote spec" in lines
    assert any("installed" in ln for ln in lines)


def test_a_failed_step_ends_the_job(tmp_path):
    lines = []
    job = _job(
        "install", [("s1", "spec", py("import sys; sys.exit(2)")), (None, "install", py("print(1)"))], tmp_path, lines
    )
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "failed"
    assert [s["status"] for s in snap["steps"]] == ["failed", "waiting"]
    assert "exit code 2" in snap["error"]


# mods/additive/build.ps1 stopped by acr-ref stage-build's checks (Vissi SS1, 2026-12-18): its FAIL line, then the error
# PowerShell writes for the script's throw (colour codes taken out by _decode)
VISSI = [
    "PASS replay cameras: 51 of 51 in place, 51 in the actor's list",
    "FAIL replay cameras: 1.8 to 5.0 m from the road's edge (needs 1.9 to 60 m: camera 5 at 1.8 m, from 620 m)",
    "PASS respawn walls: min clearance to the DR2 road edges 10.94 m (>= 3 m)",
    'stage-check: 1 FAIL, in the report\'s "checks" (E:/w/acr/additive/stage-vississ1.report.json)',
    "Exception: C:\\app\\builder\\mods\\additive\\build.ps1:56",
    "Line |",
    '  56 |  …  if ($LASTEXITCODE -ne 0) { throw "$exe failed ($LASTEXITCODE)$(Get-E …',
    "     |                                ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~",
    "     | E:\\w\\bin\\acr-ref\\acr-ref.exe failed (5)",
]


def test_failure_reasons_are_the_builders_fail_lines():
    assert install.jobs.failure_reasons(VISSI) == [
        "replay cameras: 1.8 to 5.0 m from the road's edge (needs 1.9 to 60 m: camera 5 at 1.8 m, from 620 m)"
    ]
    # without a FAIL line: the message of the error that stopped the script, its lines joined
    assert install.jobs.failure_reasons([ln for ln in VISSI if not ln.startswith("FAIL")] + ["     | second line"]) == [
        "E:\\w\\bin\\acr-ref\\acr-ref.exe failed (5) second line"
    ]
    assert install.jobs.failure_reasons(["building...", "done"]) == []


def test_a_failed_build_says_why(tmp_path):
    out = "\n".join(VISSI)
    job = _job(
        "install",
        [
            ("vissi_ss1", "spec", py("print('spec')")),
            ("vissi_ss1", "build", py(f"import sys; print({out!r}); sys.exit(1)")),
            (None, "install", py("print(1)")),
        ],
        tmp_path,
        lines := [],
    )
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "failed"
    assert (snap["failed_stage"], snap["failed_step"]) == ("vissi_ss1", "build")
    assert snap["reasons"] == [VISSI[1][5:]]
    assert snap["error"] == f"vissi_ss1: build failed (exit code 1): {VISSI[1][5:]}"
    assert f"  {VISSI[1]}" in lines  # the log keeps all the output
    assert lines[-1] == f"FAILED: {snap['error']}"


def test_a_failed_step_of_the_app_says_why(tmp_path):
    def keep():
        raise OSError("the spec cannot be moved")

    job = _job("install", [("s1", "keep spec", keep)], tmp_path, [])
    job.wait(30)
    snap = job.snapshot()
    assert (snap["failed_stage"], snap["failed_step"], snap["reasons"]) == (
        "s1",
        "keep spec",
        ["the spec cannot be moved"],
    )


def test_check_out_of_date_is_not_a_failure(tmp_path):
    job = _job("check", [(None, "check", py("import sys; print('out of date'); sys.exit(3)"))], tmp_path, [])
    job.wait(30)
    assert job.snapshot()["state"] == "done"
    assert job.snapshot()["exit_code"] == 3


def test_cancel_stops_the_running_step(tmp_path):
    job = _job(
        "install", [("s1", "build", py("import time; time.sleep(60)")), (None, "install", py("print(1)"))], tmp_path, []
    )
    time.sleep(0.5)
    job.cancel()
    job.wait(30)
    snap = job.snapshot()
    assert snap["state"] == "cancelled"
    assert snap["steps"][1]["status"] == "waiting"


@pytest.mark.parametrize("step", ["install", "uninstall"])
def test_cancel_lets_a_removal_reach_its_end(tmp_path, step):
    """Once the stage is out of ~mods, its spec and container go too: the next install would put it back."""
    seen, started = [], tmp_path / "started"
    code = f"import pathlib, time; pathlib.Path({str(started)!r}).touch(); time.sleep(1)"
    job = _job("uninstall", [(None, step, py(code)), (None, "remove", lambda: seen.append("removed"))], tmp_path, [])
    while not started.exists() and job.running:
        time.sleep(0.02)
    job.cancel()
    job.wait(30)
    assert job.snapshot()["state"] == "done"
    assert seen == ["removed"]


def test_cancel_before_the_install_step_leaves_the_game_alone(tmp_path):
    job = install.InstallJob("install", [], env=dict(os.environ), cwd=tmp_path)
    job.insert(0, (None, "credits", lambda: job.cancel()))  # pressed during a step that ends well
    job.insert(1, (None, "install", py("print(1)")))
    job.start().wait(30)
    snap = job.snapshot()
    assert (snap["state"], snap["steps"][1]["status"]) == ("cancelled", "waiting")


def test_an_install_step_that_fails_after_cancel_says_why(tmp_path):
    started = tmp_path / "started"
    code = f"import pathlib, sys, time; pathlib.Path({str(started)!r}).touch(); time.sleep(1); "
    code += "print('FAIL the level cannot be loaded'); sys.exit(1)"
    job = _job("install", [(None, "install", py(code))], tmp_path, [])
    while not started.exists() and job.running:
        time.sleep(0.02)
    job.cancel()
    job.wait(30)
    snap = job.snapshot()
    assert (snap["state"], snap["failed_step"]) == ("failed", "install")
    assert snap["reasons"] == ["the level cannot be loaded"]


def test_the_mappings_are_read_on_any_game_build_then_checked(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: "10.0.100")
    monkeypatch.setattr(install.needs, "requirements", lambda: [])  # acr-mappings is there
    job = install.fix_job("mappings", log=lambda line: None)
    assert [name for _, name, _ in job.plan] == ["check tool", "mappings", "validate"]
    tool, dump, validate = (command for _, _, command in job.plan)
    assert dump[1] == "dump" and "--allow-build-mismatch" in dump and "--force" in dump
    assert validate[1] == "validate"
    assert Path(validate[validate.index("--tool") + 1]).parent == Path(tool[tool.index("-o") + 1])


@pytest.mark.parametrize(
    ("fix", "missing"), [("mappings", "mappings_tool"), ("extract", "usmap"), ("extract", "retoc")]
)
def test_a_fix_waits_for_the_rows_it_needs_first(builder, monkeypatch, fix, missing):
    """Extract before the mappings stopped in acr-ref on C:\\Dumper-7\\... (#484): the job is refused, naming the row,
    and the row says what it waits for, for the page to grey its button."""
    reqs = [
        {"key": k, "ok": k != missing, "title": k.upper(), "detail": f"{k} detail"}
        for k in ("pwsh", "dotnet", "retoc", "mappings_tool", "usmap")
    ]
    monkeypatch.setattr(install.needs, "requirements", lambda: reqs)
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: "10.0.100")
    assert install.needs.blocked(reqs, fix)["key"] == missing
    with pytest.raises(RuntimeError, match=f"{missing.upper()} is needed first: {missing} detail"):
        install.fix_job(fix, log=lambda line: None)
    for r in reqs:
        r["ok"] = True
    assert install.needs.blocked(reqs, fix) is None


def test_the_rows_with_a_fix_name_what_they_wait_for(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: None)
    reqs = {r["key"]: r for r in install.requirements()}
    assert reqs["usmap"]["after"] == ["dotnet", "mappings_tool"]
    assert "usmap" in reqs["legacy"]["after"]
    assert all(r.get("after") is None for r in reqs.values() if not r.get("fix"))


SLOW = object()


def _said(monkeypatch, answers: dict) -> list:
    """The programs answer by their name: their output, their exit code, or SLOW; one not in `answers` does not start."""
    asked = []

    def run(args, **kw):
        name = Path(args[0]).stem
        asked.append((name, args[1]))
        got = answers.get(name)
        if callable(got):
            got = got(args[1])
        if got is None:
            raise FileNotFoundError(args[0])
        if got is SLOW:
            raise subprocess.TimeoutExpired(args, kw["timeout"])
        return subprocess.CompletedProcess(
            args, got if isinstance(got, int) else 0, got if isinstance(got, str) else "", ""
        )

    monkeypatch.setattr(install.needs, "run_text", run)
    monkeypatch.setattr(install.needs, "_versions", {})
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    return asked


def _tools(tmp_path, monkeypatch, *names: str) -> None:
    """These programs in the PATH, and no other."""
    there = {n: tmp_path / "path" / f"{n}.exe" for n in names}
    (tmp_path / "path").mkdir()
    for f in there.values():
        f.write_bytes(b"")
    monkeypatch.setattr(install.needs.shutil, "which", lambda n, path=None: str(there[n]) if n in there else None)


CARGO = "cargo 1.93.0 (abc 2026-11-01)\nrelease: 1.93.0\nhost: x86_64-pc-windows-{}\n"


def test_the_tools_are_run_for_their_versions(builder, monkeypatch):
    bin_dir = builder / "work" / "bin" / "bin"
    bin_dir.mkdir(parents=True)
    for n in ("retoc", "acr-mappings"):
        (bin_dir / f"{n}.exe").write_bytes(b"")
    _tools(builder, monkeypatch, "pwsh", "dotnet")
    no_version = lambda option: 2 if option == "--version" else "Usage"  # noqa: E731
    said = {
        "pwsh": "PowerShell 7.7.1",
        "dotnet": "10.0.405 [C:\\sdk]",
        "retoc": no_version,
        "acr-mappings": "acr-mappings 0.1.0",
    }
    asked = _said(monkeypatch, said)
    reqs = {r["key"]: r for r in install.requirements()}
    assert all(reqs[k]["ok"] for k in ("pwsh", "dotnet", "retoc", "mappings_tool"))
    assert reqs["pwsh"]["detail"].startswith("7.7.1 (")
    assert reqs["mappings_tool"]["detail"] == f"0.1.0 ({bin_dir / 'acr-mappings.exe'})"
    assert reqs["retoc"]["detail"] == str(bin_dir / "retoc.exe")  # it runs, and does not tell its version
    assert "cargo" not in reqs and "cpp" not in reqs  # nothing to build
    install.requirements()
    assert asked.count(("pwsh", "--version")) == 1  # not run again while its file is the same


def test_a_tool_that_does_not_run_is_missing(builder, monkeypatch):
    retoc = builder / "work" / "bin" / "bin" / "retoc.exe"
    retoc.parent.mkdir(parents=True)
    retoc.write_bytes(b"")
    _tools(builder, monkeypatch, "pwsh")
    _said(monkeypatch, {"pwsh": "PowerShell 6.2.0", "retoc": 0xC000001D})
    reqs = {r["key"]: r for r in install.requirements()}
    assert not reqs["pwsh"]["ok"]  # too old
    assert not reqs["retoc"]["ok"] and reqs["retoc"]["detail"] == f"{retoc} does not run"
    assert reqs["retoc"]["command"].endswith(" --force")  # cargo would leave it as it is
    assert not reqs["mappings_tool"]["ok"] and "--force" not in reqs["mappings_tool"]["command"]


def test_a_tool_slow_to_answer_is_taken(builder, monkeypatch):
    bin_dir = builder / "work" / "bin" / "bin"
    bin_dir.mkdir(parents=True)
    for n in ("retoc", "acr-mappings"):
        (bin_dir / f"{n}.exe").write_bytes(b"")
    _tools(builder, monkeypatch, "pwsh")
    answers = {"pwsh": SLOW, "retoc": SLOW, "acr-mappings": lambda option: SLOW if option == "--help" else 2}
    _said(monkeypatch, answers)
    reqs = {r["key"]: r for r in install.requirements()}
    assert all(reqs[k]["ok"] for k in ("pwsh", "retoc", "mappings_tool")) and "cargo" not in reqs
    assert reqs["retoc"]["detail"] == str(bin_dir / "retoc.exe")
    answers["retoc"] = "retoc_cli 0.1.5"  # asked again: it answers now
    assert {r["key"]: r for r in install.requirements()}["retoc"]["detail"].startswith("0.1.5 (")


def test_rust_without_a_toolchain_is_told_from_no_rust(builder, monkeypatch):
    def row():
        return next(r for r in install.requirements() if r["key"] == "cargo")

    _tools(builder, monkeypatch, "cargo", "rustup")
    _said(monkeypatch, {"cargo": 1})
    cargo = builder / "path" / "cargo.exe"
    assert not row()["ok"] and row()["detail"] == f"{cargo} does not run"
    assert row()["command"] == "rustup default stable"
    _said(monkeypatch, {"cargo": SLOW})
    assert row()["ok"] and row()["detail"] == str(cargo)
    monkeypatch.setattr(install.needs.shutil, "which", lambda n, path=None: str(cargo) if n == "cargo" else None)
    _said(monkeypatch, {"cargo": 1})  # not rustup's
    assert "Rustlang.Rustup" in row()["command"]
    monkeypatch.setattr(install.needs.shutil, "which", lambda n, path=None: None)
    assert row()["detail"] == "not found" and "Rustlang.Rustup" in row()["command"]


@pytest.mark.parametrize(
    ("said", "ok"),
    [
        ({}, {"cargo": False, "cpp": False}),
        ({"cargo": 1}, {"cargo": False, "cpp": False}),  # rustup with no toolchain
        ({"cargo": CARGO.format("msvc")}, {"cargo": True, "cpp": False}),
        ({"cargo": CARGO.format("msvc"), "vswhere": "17.14.1\n"}, {"cargo": True, "cpp": True}),
        ({"cargo": CARGO.format("msvc"), "vswhere": "\n"}, {"cargo": True, "cpp": False}),  # without the C++ part
        ({"cargo": CARGO.format("gnu")}, {"cargo": True}),
    ],
)
def test_what_builds_the_tools_is_listed_before_them(builder, monkeypatch, said, ok):
    _tools(builder, monkeypatch, *(["cargo"] if said else []))
    _said(monkeypatch, said)
    reqs = install.requirements()
    assert {r["key"]: r["ok"] for r in reqs if r["key"] in ("cargo", "cpp")} == ok
    keys = [r["key"] for r in reqs]
    assert keys.index("cargo") < keys.index("retoc")
    if ok["cargo"]:
        assert reqs[keys.index("cargo")]["detail"] == "1.93.0"
    assert all(r["command"].startswith("winget install") for r in reqs if r["key"] in ok)
    if "cpp" in ok:  # winget passes it to Build Tools that are there without their C++ part
        assert " --force --override " in reqs[keys.index("cpp")]["command"]


def test_the_mappings_need_the_dotnet_sdk(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: None)
    with pytest.raises(RuntimeError, match="NET SDK"):
        install.fix_job("mappings", log=lambda line: None)


@pytest.mark.parametrize(
    ("validated", "taken", "ok"), [(None, True, False), ({"ok": True}, True, True), ({"ok": False}, False, False)]
)
def test_mappings_that_failed_the_check_are_not_taken(tmp_path, monkeypatch, validated, taken, ok):
    tool = tmp_path / "bin" / "bin" / "acr-mappings.exe"
    tool.parent.mkdir(parents=True)
    tool.write_bytes(b"")
    usmap = tmp_path / "1.usmap"
    usmap.write_bytes(b"")
    usmap.with_suffix(".json").write_text(json.dumps({"validated": validated}))
    done = subprocess.CompletedProcess([], 0, stdout=f"{usmap}\n")
    monkeypatch.setattr(install.needs, "_run", lambda args: done)
    assert install.needs.usmap(tmp_path, tmp_path) == (usmap if taken else None, ok)


def test_uninstall_takes_the_stage_out_and_installs_the_rest(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, False))
    now = time.time()
    _installed(builder, "AcrMgPerafortSS1", _ir(builder, "perafort_ss1", now), now)
    _installed(builder, "AcrMgPerafortSS2", _ir(builder, "perafort_ss2", now), now)
    work = builder / "work"
    (install.specs_dir(work) / "lefthere01.json").write_text("{}")  # a spec never built (left from work by hand)
    lines: list[str] = []
    job = install.uninstall_job(["AcrMgPerafortSS1"], log=lines.append)
    command = job.plan[0][2]()[-1]  # SS2 is installed again, only SS2
    assert command.endswith(
        f"-Prefix '{install.PREFIX}' -Stages '{install.menu_specs_dir(work) / 'acrmgperafortss2.json'}'"
    )
    assert any("lefthere01.json: no whole container" in line for line in lines)
    job.plan[1][2]()  # the "remove" step, after the install: a failed one leaves SS1 listed
    assert not (install.specs_dir(work) / "acrmgperafortss1.json").exists()
    assert not install.container("AcrMgPerafortSS1", install.dist_dir(work)).exists()
    assert (install.specs_dir(work) / "acrmgperafortss2.json").exists()
    install.container("AcrMgPerafortSS1", install.mods_dir(builder / "game")).unlink()  # as the install did
    last = install.uninstall_job(["AcrMgPerafortSS2"], log=lambda line: None)
    assert last.plan[0][1] == "uninstall"
    assert last.plan[0][2][-1] == "-Uninstall"


def _install_job(builder, monkeypatch, stage_ids: list[str]) -> install.InstallJob:
    """install_job for these stages (ACR id: AcrMg and the stage id in PascalCase), with nothing missing."""
    monkeypatch.setattr(install.needs, "requirements", lambda: [])
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, False))
    monkeypatch.setattr(install.stage_spec, "road_look", lambda st: "auto")
    stages = [(s, _ir(builder, s, time.time()), "AcrMg" + s.title().replace("_", "")) for s in stage_ids]
    return install.install_job(stages, {}, log=lambda line: None)


def _variants(ir: Path, *names: str) -> None:
    """The Stage IR written with these variants, those before gone."""
    shutil.rmtree(ir / "variants", ignore_errors=True)
    for n in names:
        (ir / "variants" / n).mkdir(parents=True)
        (ir / "variants" / n / "stage.json").write_text(json.dumps({"name": n, "objects": [1]}), encoding="utf-8")
    stage = {"name": "SS2", "objects": {"instances": [1]}, "variants": [{"name": n} for n in names]}
    (ir / "stage.json").write_text(json.dumps(stage), encoding="utf-8")


def _spec(work: Path, acr: str, **more) -> Path:
    f = install.specs_dir(work) / f"{acr.lower()}.json"
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), **more}), encoding="utf-8")
    return f


def _menu_spec(job, i: int, acr: str) -> dict:
    """The installed stage's spec as the job's step i gives it to the install script."""
    what = job.plan[i][2]
    f = install.menu_specs_dir() / f"{acr.lower()}.json"
    assert str(f) in (what() if callable(what) else what)[-1]
    return json.loads(f.read_text(encoding="utf-8"))


def test_a_stage_built_again_with_another_variant_does_not_stop_the_others(builder, monkeypatch):
    work, now = builder / "work", time.time()
    ir, logo = _ir(builder, "other_ss2", now), builder / "logo.png"
    logo.write_bytes(b"logo")
    _variants(ir, "short")
    _installed(builder, "AcrMgOtherSS2", ir, now, location={"LogoPng": str(logo), "Plate": {"Png": str(logo)}})
    spec = _spec(work, "AcrMgOtherSS2", Variants=[{"Row": "Full"}, {"Row": "Short", "Ir": "short"}])
    before = spec.read_bytes()
    install.keep_missing(work, set(), print)  # as its own install leaves it
    _variants(ir, "reverse", "short")  # built again with one more; not installed
    got = _menu_spec(_install_job(builder, monkeypatch, ["perafort_ss1"]), -1, "AcrMgOtherSS2")
    kept = Path(got["IrDir"])
    assert kept == install.kept_dir(work) / "acrmgotherss2" and got["Location"]["LogoPng"] == str(logo)
    stage = json.loads((kept / "stage.json").read_text(encoding="utf-8"))
    assert stage == {"name": "SS2", "variants": [{"name": "short"}]}  # as installed, without its objects
    assert json.loads((kept / "variants/short/stage.json").read_text(encoding="utf-8")) == {"name": "short"}
    assert (
        spec.read_bytes() == before
    )  # the installed spec still names the project's: what is out of date is told by it
    # its project deleted, the images too: the others are still installed and taken out
    shutil.rmtree(ir)
    logo.unlink()
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    got = _menu_spec(install.uninstall_job(["AcrMgPerafortSS3"], log=print), 0, "AcrMgOtherSS2")
    assert (
        Path(got["Location"]["LogoPng"]).read_bytes() == Path(got["Location"]["Plate"]["Png"]).read_bytes() == b"logo"
    )
    assert [s["id"] for s in install.lost_stages(work)] == ["AcrMgOtherSS2"]  # still offered to take out
    install.remove_ids(work, {"acrmgotherss2"}, print)
    assert not kept.exists()


def test_a_stage_installed_before_anything_was_kept(builder, monkeypatch):
    """Kept from its Stage IR as it is now, with the variants it has in the game; one gone since is said first."""
    work, now = builder / "work", time.time()
    ir = _ir(builder, "other_ss2", now)
    _variants(ir, "reverse")
    _installed(builder, "AcrMgOtherSS2", ir, now)
    _spec(work, "AcrMgOtherSS2", Variants=[{"Row": "Full"}])
    got = _menu_spec(_install_job(builder, monkeypatch, ["perafort_ss1"]), -1, "AcrMgOtherSS2")
    assert json.loads((Path(got["IrDir"]) / "stage.json").read_text(encoding="utf-8"))["variants"] == []
    # its spec written since by a version that keeps nothing: what was kept is another build's
    _spec(work, "AcrMgOtherSS2", Variants=[{"Row": "Full"}, {"Row": "Short", "Ir": "short"}])
    with pytest.raises(RuntimeError, match="AcrMgOtherSS2 was built again without short.*install it again"):
        _install_job(builder, monkeypatch, ["perafort_ss2"])
    install.keep_missing(work, {"acrmgotherss2"}, print)  # itself installed again: nothing to say


def test_what_is_kept_follows_the_build(builder, monkeypatch):
    """Kept as the build starts, the installed one only once it is built."""
    work = builder / "work"
    job = _install_job(builder, monkeypatch, ["perafort_ss1"])
    _variants(builder / "ir" / "perafort_ss1", "short")
    spec = install.pending_dir(work) / "acrmgperafortss1.json"
    spec.parent.mkdir(parents=True)
    spec.write_text(json.dumps({"Id": "AcrMgPerafortSS1", "Variants": [{"Ir": "short"}]}), encoding="utf-8")
    job.plan[1][2]()  # the build starts
    assert not (install.kept_dir(work) / "acrmgperafortss1").exists()
    _variants(builder / "ir" / "perafort_ss1", "reverse")  # built again meanwhile
    job.plan[2][2]()  # keep spec
    installed = install.specs_dir(work) / "acrmgperafortss1.json"
    d = install.kept_ir(installed, work)
    assert json.loads((d / "stage.json").read_text(encoding="utf-8"))["variants"] == [{"name": "short"}]
    assert [f.name for f in install.kept_dir(work).iterdir()] == ["acrmgperafortss1"]


def test_a_location_renamed_in_the_menu_keeps_what_was_kept(builder, monkeypatch):
    """A pack's location of the same name in the game: the project's gets (dev), and its Stage IR can still go."""
    from acr_map_generator.install import jobs

    work, now = builder / "work", time.time()
    ir, pack = _ir(builder, "other_ss2", now), _ir(builder, "pack_ss1", now)
    for acr, d in [("AcrMgOtherSS2", ir), ("AcrMgPackSS1", pack)]:
        _installed(builder, acr, d, now, location={"Name": "Alpha"})
    install.ir_record(pack, "AcrMgPackSS1", work, {"kind": "pack"})
    content = install.content_dir(work)
    (content / "acrmgpackss1.pending.json").replace(content / "acrmgpackss1.json")
    got = _menu_spec(_install_job(builder, monkeypatch, ["perafort_ss1"]), -1, "AcrMgOtherSS2")
    assert (got["Location"]["Name"], got["Location"]["PlateName"]) == ("Alpha (dev)", "Alpha")
    assert Path(got["IrDir"]) == install.kept_dir(work) / "acrmgotherss2"
    shutil.rmtree(ir)
    assert jobs.lost_ir(work, set()) is None


def test_a_stage_whose_container_is_there_is_kept_too(builder, monkeypatch):
    """install_items with nothing to build (a pack's stage): only its spec is new, and what the tables take is kept."""
    from acr_map_generator.install import jobs

    work, ir = builder / "work", _ir(builder, "pack_ss1", time.time())
    _install_job(builder, monkeypatch, ["perafort_ss1"])  # what the builder needs is there
    item = jobs.Item("pack_ss1", ir, "AcrMgPackSS1", lambda d: [], lambda: None, {"kind": "pack"}, build=False)
    job = jobs.install_items([("pack_ss1", ir, "AcrMgPackSS1")], lambda w: [item], print)
    assert [n for _, n, _ in job.plan] == ["spec", "record", "keep spec", "credits", "install"]
    spec = install.pending_dir(work) / "acrmgpackss1.json"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text(json.dumps({"Id": "AcrMgPackSS1"}), encoding="utf-8")
    job.plan[1][2]()
    job.plan[2][2]()
    assert install.kept_ir(install.specs_dir(work) / "acrmgpackss1.json", work) is not None


def test_the_install_takes_a_stage_installed_for_the_first_time(builder, monkeypatch):
    job = _install_job(builder, monkeypatch, ["perafort_ss1"])  # no spec yet: gen-ir-spec writes it
    work = builder / "work"
    (install.specs_dir(work) / "acrmgperafortss1.json").write_text("{}")  # what the job's spec and build steps leave
    _container("AcrMgPerafortSS1", install.dist_dir(work))
    stage, name, what = job.plan[-1]
    assert name == "install"
    command = what()  # made when the step starts
    assert command[-1].endswith(f"-Stages '{install.menu_specs_dir(work) / 'acrmgperafortss1.json'}'")


def test_a_stage_whose_build_does_not_finish_keeps_its_spec(builder, monkeypatch):
    """Three stages: the first built, the second's build failing, the third not reached (from #81)."""
    job = _install_job(builder, monkeypatch, ["s_one", "s_two", "s_three"])
    work = builder / "work"
    installed = install.specs_dir(work)
    (installed / "acrmgsone.json").write_text("old s1", encoding="utf-8")
    (installed / "acrmgstwo.json").write_text("old s2", encoding="utf-8")
    assert [n for _, n, _ in job.plan] == ["spec", "build", "keep spec", "credits"] * 3 + ["install"]

    def gen_ir_spec(acr):  # what gen-ir-spec.ps1 writes
        f = install.pending_dir(work) / f"{acr}.json"
        return py(f"import os; os.makedirs({str(f.parent)!r}, exist_ok=True); open({str(f)!r}, 'w').write('new')")

    fake = {
        ("s_one", "spec"): gen_ir_spec("acrmgsone"),
        ("s_one", "build"): py("pass"),
        ("s_two", "spec"): gen_ir_spec("acrmgstwo"),
        ("s_two", "build"): py("raise SystemExit(1)"),
        ("s_three", "spec"): gen_ir_spec("acrmgsthree"),
        ("s_three", "build"): py("pass"),
        **{(s, "credits"): py("pass") for s in ("s_one", "s_two", "s_three")},  # no stage files here
        (None, "install"): py("pass"),
    }
    plan = [(s, n, fake.get((s, n), what)) for s, n, what in job.plan]  # the keep spec steps as they are
    run = install.InstallJob("install", plan, env=dict(os.environ), cwd=builder, log=lambda line: None).start()
    run.wait(30)
    assert run.snapshot()["state"] == "failed"
    assert (installed / "acrmgsone.json").read_text(encoding="utf-8") == "new"  # built: the spec of its new container
    assert (installed / "acrmgstwo.json").read_text(encoding="utf-8") == "old s2"  # its build failed: as before
    assert not (installed / "acrmgsthree.json").exists()  # never got there, and had none


def test_check_needs_something_installed(builder):
    with pytest.raises(RuntimeError, match="nothing installed"):
        install.check_job(log=lambda line: None)


def test_the_builder_output_is_read_without_colours():
    assert install._decode("\x1b[32;1mName\x1b[0m  Thiérache".encode()) == "Name  Thiérache"
    # not UTF-8: the console's code page (a Windows tool's output: cp437, cp850, cp949 by the Windows language)
    import codecs

    try:
        oem = codecs.lookup("oem").name
    except LookupError:
        return  # Windows only
    word = "café" if "é".encode(oem, errors="ignore") else "카페"
    assert install._decode(word.encode(oem)) == word


def test_install_asks_for_a_project_first():
    from acr_map_generator.gui.api import Api

    api = Api(None)
    assert api.install(["SS1"]) == {"error": "open a project first"}
    assert api.uninstall(["SS1"]) == {"error": "open a project first"}


def test_what_the_menu_shows(builder):
    ir = builder / "ir" / "perafort_ss1"
    ir.mkdir(parents=True)
    ir_json = {"name": "Coll de Lilla", "length_m": 7480.8, "location": {"name": "Perafort, ES", "surface": "Tarmac"}}
    (ir / "stage.json").write_text(json.dumps(ir_json), encoding="utf-8")
    location = {"id": "perafort", "name": "Perafort, ES", "country": "ES"}
    options = install.spec_options(location)
    rows = install.stage_states([("SS1", "perafort_ss1")], "perafort", options)
    assert {k: rows["SS1"][k] for k in ("name", "length_km", "surface")} == {
        "name": "Coll de Lilla",
        "length_km": 7.48,
        "surface": "Tarmac",
    }
    assert install.menu_location(location, options, rows) == {
        "name": "Perafort",
        "row": "AcrMgPerafort",  # up to the comma, as the menu name
        "country": "ES",
        "surfaces": ["Tarmac"],
        "weather": "Greece",
        "logo_style": "charcoal-gold",
    }
    assert rows["SS1"]["weather"] == "Greece"


@pytest.mark.parametrize(("width", "narrow"), [(4.2, True), (4.5, False), (4.72, False)])
def test_a_start_narrower_than_the_rule_is_marked(builder, width, narrow):
    ir = builder / "ir" / "perafort_ss1"
    ir.mkdir(parents=True)
    ir_json = {"name": "SS1", "validation": {"start_line": {"grade": 0.01, "width_m": width}}}
    (ir / "stage.json").write_text(json.dumps(ir_json), encoding="utf-8")
    row = install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]
    assert install.start_min_width() == 4.5  # Wales' stages average 4.5 m
    assert ("start_narrow_m" in row) is narrow
    if narrow:
        assert row["start_narrow_m"] == width


def test_a_variants_narrow_start_is_marked_with_its_name(builder):
    ir = builder / "ir" / "perafort_ss1"
    (ir / "variants" / "short").mkdir(parents=True)
    start = {"validation": {"start_line": {"grade": 0.01, "width_m": 5.1}}}
    variants = [{"name": "short", "label": "Short", "file": "variants/short/stage.json"}]
    (ir / "stage.json").write_text(json.dumps({"name": "SS1", **start, "variants": variants}), encoding="utf-8")
    narrow = {"validation": {"start_line": {"grade": 0.01, "width_m": 3.9}}}
    (ir / "variants" / "short" / "stage.json").write_text(json.dumps(narrow), encoding="utf-8")
    row = install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]
    assert row["start_narrow_m"] == 3.9
    assert row["start_narrow_of"] == "Short"


def _ir_of(folder: Path, surface: str, segments: list[tuple[str, float]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    at, segs = 0.0, []
    for name, metres in segments:
        segs.append({"surface": name, "from": at, "to": at + metres})
        at += metres
    ir = {"name": "SS1", "location": {"surface": surface}, "surface_segments": segs}
    (folder / "stage.json").write_text(json.dumps(ir), encoding="utf-8")
    return folder


def test_the_road_look_by_surface_or_chosen(tmp_path):
    fine = _ir_of(tmp_path / "fine", "Gravel", [("GravelFine", 5000), ("GravelHard", 1000), ("TarmacSmooth", 9000)])
    hard = _ir_of(tmp_path / "hard", "Gravel", [("GravelHard", 7000)])
    tarmac = _ir_of(tmp_path / "tarmac", "Tarmac", [("TarmacSmooth", 7000)])
    assert install.road_style(fine) == "gravel_fine"  # mostly GravelFine of its gravel: the Greek stages' road
    assert install.road_style(hard) is None  # by the menu surface: Hafren's
    assert install.road_style(fine, "wales") == "gravel_hard"
    assert install.road_style(hard, "greece") == "gravel_fine"
    # one look as written before the looks per kind meant the gravel's: "greece" is Loutraki's gravel only (#100)
    assert install.road_style(tarmac, "greece") is None
    assert install.road_style(tarmac, {"Tarmac": "greece"}) == "tarmac_greece"  # Elatia's asphalt, asked by kind
    assert install.road_style(tarmac, "wales") is None  # no Welsh asphalt: the builder's own
    assert install.road_style(hard, "montecarlo") is None
    # a look per kind: the one of the stage's surface (the longest) is built
    both = {"Tarmac": "alsace", "Gravel": "wales"}
    assert install.road_style(tarmac, both) == "tarmac_alsace"
    assert install.road_style(fine, both) == "gravel_hard"
    assert install.road_style(fine, {"Tarmac": "alsace"}) == "gravel_fine"  # no gravel look: by its surface
    args = install.spec_args(Path("ir"), "X", {}, None, "gravel_fine", out_dir=tmp_path)
    assert args[args.index("-VisualStyle") + 1] == "gravel_fine"
    assert "-VisualStyles" not in args


def test_a_mixed_road_gets_each_kinds_look(tmp_path):
    # a tarmac stage with gravel stretches: the gravel's look besides the stage's (its main kind keeps road_style's)
    mixed = _ir_of(tmp_path / "mixed", "Tarmac", [("TarmacSmooth", 6000), ("GravelHard", 2000), ("TarmacSmooth", 1000)])
    assert install.road_styles(mixed, {"Tarmac": "alsace_dark", "Gravel": "elatia"}) == "Gravel=gravel_elatia"
    assert install.road_styles(mixed) == "Gravel=gravel_hard"  # auto: Hafren's gravel
    assert install.road_styles(mixed, "greece") == "Gravel=gravel_fine"  # one look for every kind it has
    fine = _ir_of(tmp_path / "fine", "Tarmac", [("TarmacSmooth", 6000), ("GravelFine", 2000)])
    assert install.road_styles(fine) == "Gravel=gravel_fine"  # auto, mostly GravelFine: Loutraki's
    assert install.road_styles(mixed, {"Gravel": "dirt_red"}) == "Gravel=gravel_dirt_red"
    hard = _ir_of(tmp_path / "hard", "Gravel", [("GravelHard", 6000)])
    assert install.road_style(hard, {"Gravel": "dirt"}) == "gravel_dirt"
    snowy = _ir_of(tmp_path / "snowy", "Gravel", [("GravelHard", 6000), ("SnowSweden", 1000), ("TarmacSmooth", 500)])
    assert install.road_styles(snowy, {"Snow": "vargasen"}) == "Snow=snow_vargasen,Tarmac=tarmac"
    one = _ir_of(tmp_path / "one", "Tarmac", [("TarmacSmooth", 7000)])
    assert install.road_styles(one, {"Gravel": "elatia"}) is None  # one kind: the whole road in road_style's
    args = install.spec_args(
        Path("ir"), "X", {}, None, "tarmac_alsace_dark", out_dir=tmp_path, styles="Gravel=gravel_elatia"
    )
    assert args[args.index("-VisualStyles") + 1] == "Gravel=gravel_elatia"


def test_the_road_look_is_kept_in_the_stage_file(tmp_path, monkeypatch):
    import tomllib

    from acr_map_generator.core import stage as stage_mod

    f = tmp_path / "ss1.toml"
    original = (  # a stage file that loads: each edit is checked
        'schema = "acrmg/stage"\nversion = 1\n\n[location]\nid = "x"\nname = "X"\ncountry = "ES"\n\n'
        '[stage]\nname = "T"\n\n[route]\nsurface = "GravelHard"\n\n[terrain]\nresolution = 1.0\n'
    )
    f.write_text(original, encoding="utf-8")
    monkeypatch.setattr(stage_mod, "stage_file_for", lambda stage_id: f)
    install.set_road_look("ss1", "Gravel", "greece")
    install.set_road_look("ss1", "Tarmac", "alsace")
    got = tomllib.loads(f.read_text(encoding="utf-8"))["install"]
    assert got == {"road_look": {"Tarmac": "alsace", "Gravel": "greece"}}
    assert stage_mod.InstallConfig.model_validate(got).road_look == {"Tarmac": "alsace", "Gravel": "greece"}
    install.set_road_look("ss1", "Tarmac", "auto")  # that kind goes, the other stays
    assert tomllib.loads(f.read_text(encoding="utf-8"))["install"] == {"road_look": {"Gravel": "greece"}}
    install.set_road_look("ss1", "Gravel", "auto")  # the section goes
    assert f.read_text(encoding="utf-8") == original
    with pytest.raises(ValueError):
        install.set_road_look("ss1", "Gravel", "sweden")
    with pytest.raises(ValueError):  # a tarmac look for gravel
        install.set_road_look("ss1", "Gravel", "alsace")


def test_the_road_look_waits_for_another_stage_file_edit(tmp_path, monkeypatch):
    """Install's road look and Terrain's edits (Session) write the same file: one at a time, not one undoing the other."""
    import threading

    from acr_map_generator.core import stage as stage_mod

    f = tmp_path / "ss1.toml"
    f.write_text("x", encoding="utf-8")
    monkeypatch.setattr(stage_mod, "stage_file_for", lambda stage_id: f)
    seen = []
    monkeypatch.setattr(stage_mod, "set_look", lambda text, look: seen.append(text) or text)
    monkeypatch.setattr(stage_mod, "parse_stage_file", lambda text, path: None)
    with stage_mod._EDIT:  # an edit from Terrain under way
        th = threading.Thread(target=install.set_road_look, args=("ss1", "Gravel", "greece"))
        th.start()
        th.join(0.3)
        assert th.is_alive() and not seen
        f.write_text("y", encoding="utf-8")  # what that edit wrote
    th.join(5)
    assert seen == ["y"]  # read after it, not before


def test_a_stage_installed_with_another_road_look_is_out_of_date(builder):
    now = time.time()
    ir = _ir_of(builder / "ir" / "perafort_ss1", "Gravel", [("GravelFine", 7000)])
    os.utime(ir / "stage.json", (now - 100, now - 100))
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50)  # built before the look followed the surface: no VisualStyle
    got = install.stage_states([("SS1", "perafort_ss1")], "perafort", {"location_row": "AcrMgPerafort"})
    assert got["SS1"]["road_style"] == "gravel_fine"
    assert got["SS1"]["why"] == ["the road's look changed"]


def test_a_stage_installed_with_another_weather_is_out_of_date(builder):
    now = time.time()
    ir = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50)  # no Weather in its spec: its template's, Wales'
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "AcrMgPerafort"}
    assert install.stage_states(stages, "perafort", {**opts, "weather": "Wales"})["SS1"]["state"] == "installed"
    got = install.stage_states(stages, "perafort", {**opts, "weather": "Greece"})
    assert got["SS1"]["why"] == ["the weather changed"]


def test_the_work_folder_is_not_in_the_apps_folder(tmp_path, monkeypatch):
    from acr_map_generator.core import paths

    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: None)
    for work in (None, paths.INSTALL_DIR / "builder" / "work"):
        monkeypatch.setattr(install.folders, "work_dir", lambda w=work: w)
        assert install.work_problem(work, None)
        reqs = {r["key"]: r for r in install.requirements()}
        assert not reqs["work"]["ok"] and "retoc" not in reqs  # nothing else is looked for in it
    assert install.work_problem(tmp_path / "work", None) is None


@pytest.mark.parametrize("name", ["ACR, mods", "ACR; mods", "ACR [work]"])
def test_a_work_folder_the_scripts_cannot_read_is_refused(tmp_path, name):
    assert f"{tmp_path / name} has a character in its path" in install.work_problem(tmp_path / name, None)


@pytest.mark.parametrize("name", ["Jean's mods", "Jean\u2019s mods", "ACR (work) & more $x"])
def test_a_work_folder_with_other_signs_is_taken(tmp_path, name):
    assert install.work_problem(tmp_path / name, None) is None


def test_the_work_folders_problem_reaches_settings(builder, monkeypatch):
    api, saved = _settings_api(builder, monkeypatch)
    assert "has a character in its path" in api.set_builder_work(str(builder / "ACR [work]"))["error"]
    assert saved["builder_work"] == str(builder / "work")
    monkeypatch.setattr(install, "work_dir", lambda: builder / "ACR [work]")  # chosen before it was refused
    assert "has a character in its path" in api._install_settings()["builder_work_problem"]


def test_the_road_look_from_the_stretches(tmp_path):
    """A Stage IR with a look per stretch (its segments' style): the main style is the one most of its surface is drawn
    with; the stage file's road_look is not read; the other kinds' own looks only for stretches without one."""
    ir = tmp_path / "mixed"
    ir.mkdir()
    segs = [
        {"surface": "GravelHard", "from": 0, "to": 3000, "look": "elatia", "style": "gravel_elatia"},
        {"surface": "GravelHard", "from": 3000, "to": 4000, "look": None, "style": None},
        {"surface": "TarmacSmooth", "from": 4000, "to": 5000, "look": "alsace", "style": "tarmac_alsace"},
    ]
    (ir / "stage.json").write_text(
        json.dumps({"name": "SS1", "location": {"surface": "Gravel"}, "surface_segments": segs}), encoding="utf-8"
    )
    assert install.road_style(ir) == "gravel_elatia"
    assert install.road_style(ir, {"Gravel": "wales"}) == "gravel_elatia"  # the stretches decide
    assert [(x["look"], x["style"]) for x in install.looks_used(ir)][0] == ("elatia", "gravel_elatia")
    assert install.road_styles(ir, {"Tarmac": "montecarlo"}) == "Tarmac=tarmac"  # the kind's own, for none set


def test_an_install_record_that_cannot_be_read_is_listed_as_missing(tmp_path, monkeypatch):
    work = tmp_path / "work"
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: None)
    state = install.state_path(work)
    assert install.status.state_problem(work) is None  # none yet: nothing to say
    state.parent.mkdir(parents=True)
    state.write_text('{"ids": ["A"]}', encoding="utf-8")
    assert install.status.state_problem(work) is None and "state" not in {r["key"] for r in install.requirements()}
    state.write_text('{"ids": ["A"', encoding="utf-8")  # cut short
    assert install.read_state(work) == {}  # every stage shows as not installed...
    reqs = {r["key"]: r for r in install.requirements()}
    assert not reqs["state"]["ok"] and str(state) in reqs["state"]["detail"]  # ...and the Install step says why


def test_a_stage_installed_with_other_edge_posts_is_out_of_date(builder):
    now = time.time()
    ir = _ir(builder, "perafort_ss1", now - 100)
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "AcrMgPerafort"}
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50, posts=False)
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"
    got = install.stage_states(stages, "perafort", {**opts, "edge_posts": True})
    assert got["SS1"]["why"] == ["the edge posts changed"]
    _installed(
        builder, "AcrMgPerafortSS1", ir, now - 50, posts=None
    )  # built before they were off by default: it has them
    got = install.stage_states(stages, "perafort", opts)
    assert got["SS1"]["why"] == ["the edge posts are now off unless asked for"]
    assert install.stage_states(stages, "perafort", {**opts, "edge_posts": True})["SS1"]["state"] == "installed"


def test_a_stage_installed_without_or_with_other_rally_plates_is_out_of_date(builder):
    now = time.time()
    ir = _ir(builder, "perafort_ss1", now - 100)
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "AcrMgPerafort", "logo_style": "charcoal-gold"}
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50, location={"Plates": False})  # installed before them
    assert install.stage_states(stages, "perafort", opts)["SS1"]["why"] == [
        "the cars now carry the location's rally plates"
    ]
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50, location={"PlateBorder": False})
    assert install.stage_states(stages, "perafort", {**opts, "plate_border": False})["SS1"]["state"] == "installed"
    assert install.stage_states(stages, "perafort", opts)["SS1"]["why"] == ["the door plate's border changed"]
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50, location={"LogoPng": "x.png", "LogoStyle": "navy-white"})
    got = install.stage_states(stages, "perafort", opts)["SS1"]["why"]
    assert "the rally plates' style changed" in got  # an own logo fitted as it is: the plates still follow the style
    args = install.spec_args(builder / "ir", "AcrMgX", {"plate_border": False})
    assert "-PlateNoBorder" in args and "-PlateNoBorder" not in install.spec_args(builder / "ir", "AcrMgX", {})
    args = install.spec_args(builder / "ir", "AcrMgX", {"plate_options": "style=navy-white;zoom=1.5"})
    assert args[args.index("-PlateOptions") + 1] == "style=navy-white;zoom=1.5"
    assert "-NoOwnLogo" in install.spec_args(builder / "ir", "AcrMgX", {"logo_own": False})  # a style over the image


def test_the_edge_posts_are_kept_in_the_project_file(tmp_path):
    import tomllib

    from acr_map_generator.core import stage as stage_mod

    folder = tmp_path / "perafort"
    folder.mkdir()
    f = stage_mod.location_file(folder)
    original = stage_mod.location_text({"id": "perafort", "name": "Perafort", "country": "ES"})
    f.write_text(original, encoding="utf-8")
    assert stage_mod.read_edge_posts(folder) is False
    assert stage_mod.set_edge_posts(folder, True)
    assert stage_mod.read_edge_posts(folder) is True
    assert tomllib.loads(f.read_text(encoding="utf-8"))["location"]["name"] == "Perafort"  # the rest as it was
    assert not stage_mod.set_edge_posts(folder, True)  # no change
    assert stage_mod.set_edge_posts(folder, False)  # the table goes
    assert f.read_text(encoding="utf-8") == original


def test_a_stage_installed_with_other_marshals_is_out_of_date(builder, monkeypatch):
    """[rally] marshals is put in at the install: ticking it shows the stage as to install again."""
    now = time.time()
    ir = _ir(builder, "perafort_ss1", now - 100)
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "AcrMgPerafort"}
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50)  # a spec without Marshals: none
    asked = {"on": False}
    monkeypatch.setattr(install.stage_spec, "marshals", lambda st: asked["on"])
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"
    asked["on"] = True
    assert install.stage_states(stages, "perafort", opts)["SS1"]["why"] == ["the marshals changed"]
    spec_file = install.specs_dir(builder / "work") / "acrmgperafortss1.json"
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    spec_file.write_text(json.dumps({**spec, "Marshals": True}), encoding="utf-8")
    os.utime(spec_file, (now - 60, now - 60))
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"


def test_a_stage_installed_with_another_crowd_is_out_of_date(builder, monkeypatch):
    now = time.time()
    ir = _ir(builder, "perafort_ss1", now - 100)
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "AcrMgPerafort"}
    _installed(builder, "AcrMgPerafortSS1", ir, now - 50)  # a spec without Crowd
    asked = {"crowd": None}
    monkeypatch.setattr(install.stage_spec, "crowd", lambda st: asked["crowd"])
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"
    asked["crowd"] = "autumn"
    assert install.stage_states(stages, "perafort", opts)["SS1"]["why"] == ["the living crowd changed"]


def test_the_stages_built_before_the_prefix_are_found(builder):
    now = time.time()
    _installed(builder, "AcrMgPerafortSS1", _ir(builder, "perafort_ss1", now - 100), now)
    assert install.old_named() == []
    _installed(builder, "PerafortSS2", _ir(builder, "perafort_ss2", now - 100), now)
    _installed(builder, "Amg3vallsSS1", builder / "deleted" / "3valls_ss1", now)  # its Stage IR gone too
    specs = install.specs_dir(builder / "work")
    (specs / "broken.json").write_text("{", encoding="utf-8")  # not known as the app's
    (specs / "mytool1.json").write_text(json.dumps({"Id": "MyTool1", "Level": "/Game/MyTool/Stages/MyTool1/MyTool1"}))
    assert install.old_named() == ["Amg3vallsSS1", "PerafortSS2"]
    old = {"Id": "AcrMgX", "Level": "/Game/AcrMg/Stages/AcrMgX/AcrMgX", "Location": {"Row": "Acr"}}  # "acr", "mg_x"
    (specs / "acrmgx.json").write_text(json.dumps(old))
    assert install.old_named() == ["AcrMgX", "Amg3vallsSS1", "PerafortSS2"]


def test_nothing_is_installed_while_stages_built_before_the_prefix_are_there(builder, monkeypatch):
    now = time.time()
    _installed(builder, "PerafortSS1", _ir(builder, "perafort_ss1", now - 100), now)
    with pytest.raises(RuntimeError, match="PerafortSS1"):
        _install_job(builder, monkeypatch, ["perafort_ss2"])


def test_the_stages_built_before_the_prefix_are_taken_out_together(builder, monkeypatch):
    from acr_map_generator.gui.api import Api

    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, None))
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.InstallJob, "start", lambda self: self)  # its steps are not run
    work, now = builder / "work", time.time()
    _installed(builder, "AcrMgPerafortSS1", _ir(builder, "perafort_ss1", now), now)
    _installed(builder, "PerafortSS2", _ir(builder, "perafort_ss2", now), now)
    _installed(builder, "LaFaugeSS1", builder / "deleted" / "la_fauge_ss1", now)  # another project's, its IR gone
    api = Api(None)  # no project open
    assert api.old_named_stages() == {"ids": ["LaFaugeSS1", "PerafortSS2"]}
    assert api.remove_old_named()["kind"] == "uninstall"
    (_, name, command), (_, remove, step) = api._install.plan
    assert (name, remove) == ("install", "remove")
    assert command()[-1].endswith(
        f"-Stages '{install.menu_specs_dir(work) / 'acrmgperafortss1.json'}'"
    )  # only the new one
    step()
    assert not (install.specs_dir(work) / "perafortss2.json").exists()
    assert not (install.specs_dir(work) / "lafaugess1.json").exists()
    assert (install.specs_dir(work) / "acrmgperafortss1.json").exists()
    assert api.old_named_stages() is None
    assert "no stage" in api.remove_old_named()["error"]


def _count_reads(monkeypatch) -> list[str]:
    from acr_map_generator.core import stage as stage_mod

    reads, real = [], stage_mod.parse_stage_file
    monkeypatch.setattr(stage_mod, "parse_stage_file", lambda text, path: reads.append(path.name) or real(text, path))
    return reads


def test_a_stage_is_read_once_for_its_state_and_an_edit_is_seen_the_next_time(example_location, monkeypatch):
    f = example_location() / "t.toml"
    reads = _count_reads(monkeypatch)
    state = lambda: install.stage_states([("T", "x_t")], "x", {})["T"]  # noqa: E731
    assert state()["road_looks"] == {}
    assert reads == ["t.toml"]
    install.set_road_look("x_t", "Tarmac", "greece")
    del reads[:]
    assert state()["road_looks"] == {"Tarmac": "greece"}
    assert reads == ["t.toml"]
    f.write_text("nonsense", encoding="utf-8")
    assert "TOML syntax" in state()["error"]


def test_install_and_menu_read_each_stage_once_per_answer(example_location, monkeypatch):
    """8 · Install and 7 · Menu (#552): the stage is read once and passed to all that is asked of it."""
    from acr_map_generator.install import menu_preview

    example_location()
    reads = _count_reads(monkeypatch)
    read = {"x_t": install.read_stage("x_t")}
    options = install.spec_options({"id": "x", "name": "X"}, ["x_t"], read)
    install.stage_states([("T", "x_t")], "x", options, read)
    menu_preview.preview([("T", "x_t")], {"id": "x", "name": "X"}, options, read)
    assert reads == ["t.toml"]
    assert install.read_stage("x_nope") == (None, None)  # no stage file: the defaults, no error


def test_a_stage_id_two_stage_files_have_is_an_error_of_its_row(monkeypatch):
    """#552: read_stage gives the error (shown on the stage's row) when even finding the stage file fails."""
    from acr_map_generator.core import stage as stage_mod

    def two(sid):
        raise stage_mod.StageError("two stage files have the id 'x_b_c'")

    monkeypatch.setattr(stage_mod, "stage_exists", two)
    assert install.read_stage("x_b_c") == (None, "two stage files have the id 'x_b_c'")


# --- the Windows package's finished tools (install/prebuilt.py, #98) ---


@pytest.fixture
def finished(tmp_path, monkeypatch):
    """A package's prebuilt folder, and a PC with PowerShell but no .NET SDK."""
    package = tmp_path / "app" / "prebuilt"
    for rel in (
        "acr-ref/acr-ref.exe",
        "acr-additive/acr-additive.exe",
        "acr-play/acr-play.exe",
        "acr-textures/acr-textures.exe",
        "codriver-voice/codriver-voice.exe",
        "bin/retoc.exe",
        "bin/acr-mappings.exe",
        "dotnet/host/fxr/10.0.15/hostfxr.dll",
        "dotnet/shared/Microsoft.NETCore.App/10.0.15/coreclr.dll",
    ):
        (package / rel).parent.mkdir(parents=True, exist_ok=True)
        (package / rel).write_bytes(rel.encode())
    monkeypatch.setattr(install.prebuilt, "DIR", package)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: None)
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    return package


def test_with_the_finished_tools_only_powershell_is_asked_for(builder, finished, monkeypatch):
    monkeypatch.setattr(install.needs.shutil, "which", lambda name: None)
    (builder / "work" / install.needs.LEGACY_MARK).parent.mkdir(parents=True)
    (builder / "work" / install.needs.LEGACY_MARK).write_bytes(b"")
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (Path("1.usmap"), True))
    reqs = install.requirements()
    assert [r["key"] for r in reqs] == ["game", "pwsh", "work", "usmap", "legacy", "closed"]
    assert [r["key"] for r in reqs if not r["ok"]] == ["pwsh"]


def test_the_finished_tools_are_put_into_the_work_folder(tmp_path, finished):
    work, lines = tmp_path / "builder work", []
    bin_dir = work / "bin"
    # what an install from the source tree left, and an older version's runtime
    for rel in ("acr-ref/acr-ref.exe", "acr-play/acr-play.exe", "acr-play/sources.txt", "bin/oo2core_9_win64.dll"):
        (bin_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        (bin_dir / rel).write_bytes(b"theirs")
    (bin_dir / "dotnet/shared/Microsoft.NETCore.App/10.0.9").mkdir(parents=True)
    install.prebuilt.place(work, lines.append)
    for f in (f for f in finished.rglob("*") if f.is_file()):
        rel = f.relative_to(finished)
        if rel.parts[0] in ("codriver-voice", "acr-textures"):  # run from the package
            assert not (bin_dir / rel).exists()
        else:
            assert (bin_dir / rel).read_bytes() == f.read_bytes()
    assert (bin_dir / "bin/oo2core_9_win64.dll").read_bytes() == b"theirs"
    assert not (bin_dir / "acr-play/sources.txt").exists()  # the source tree builds its own again
    assert [d.name for d in (bin_dir / "dotnet/shared/Microsoft.NETCore.App").iterdir()] == ["10.0.15"]
    assert len(lines) == 1
    install.prebuilt.place(work, lines.append)
    assert len(lines) == 1  # there already


def test_a_job_with_the_finished_tools_builds_none(builder, finished):
    work = builder / "work"
    env = install.jobs.environment(builder / "game", work, None)
    assert env[install.prebuilt.READY] == "1"
    seen = work / "bin" / "acr-ref" / "acr-ref.exe"
    plan = [(None, "extract", py(f"import os; assert os.path.isfile({str(seen)!r})"))]
    job = install.InstallJob("extract", plan, env=env, cwd=builder, log=lambda line: None)
    job.start()
    job.wait(30)
    assert job.snapshot()["state"] == "done"
    fix = install.fix_job("mappings", log=lambda line: None)
    assert [name for _, name, _ in fix.plan] == ["mappings", "validate"]
    assert fix.plan[0][2][0] == str(finished / "bin" / "acr-mappings.exe")


def test_the_source_tree_builds_its_tools(builder):
    assert not install.prebuilt.there()
    assert install.prebuilt.READY not in install.jobs.environment(builder / "game", builder / "work", None)
    assert install.prebuilt.mappings_tool(builder / "work") == builder / "work/bin/bin/acr-mappings.exe"


def test_the_scripts_leave_the_finished_tools_alone():
    """Every script a job runs that builds a tool asks for the app's variable first."""
    for script in ("mods/additive/build.ps1", "mods/stage/build.ps1", "scripts/play-session.ps1"):
        text = (install.folders.BUILDER / script).read_text(encoding="utf-8")
        assert f"-not $env:{install.prebuilt.READY}" in text.split("dotnet publish")[0], script


def test_two_apps_do_not_install_at_once(tmp_path):
    """ACRMG and ACRMG Hub share the work folder: a job of one is refused while the other's runs, and not after it."""
    env = {**os.environ, "ACRXS_WORK": str(tmp_path)}
    go, ran = threading.Event(), []

    def job(step):
        return install.InstallJob("install", [(None, "x", step)], env=env, cwd=tmp_path, log=lambda line: None).start()

    first = job(lambda: go.wait(30) and None)
    while first.step is None:
        time.sleep(0.01)
    second = job(lambda: ran.append(1))
    second.wait(30)
    assert second.state == "failed" and "is installing" in second.error and not ran
    go.set()
    first.wait(30)
    assert first.state == "done"
    third = job(lambda: ran.append(1))
    third.wait(30)
    assert third.state == "done" and ran


def _settings_api(builder, monkeypatch):
    """The app's settings with the work folder read from them, builder/work chosen."""
    from acr_map_generator.core import paths
    from acr_map_generator.gui.api import Api

    monkeypatch.setenv("LOCALAPPDATA", str(builder / "appdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(builder / "appdata"))
    saved = {"builder_work": str(builder / "work")}
    monkeypatch.setattr(paths, "load_settings", lambda: dict(saved))
    monkeypatch.setattr(paths, "save_settings", lambda s: (saved.clear(), saved.update(s)))
    monkeypatch.setattr(install.folders, "work_dir", lambda: Path(saved["builder_work"]))
    monkeypatch.setattr(install, "work_dir", lambda: Path(saved["builder_work"]))
    monkeypatch.setattr(install, "game_dir", lambda: builder / "game")
    monkeypatch.setattr(Api, "settings", lambda self: dict(saved))
    return Api(), saved


def test_the_stages_in_the_game_go_along_to_another_work_folder(builder, monkeypatch):
    """Each install takes the app's files out of ~mods and links what the work folder has: a new one without the
    earlier stages took them out of the game."""
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, False))
    now = time.time()
    _installed(builder, "AcrMgPerafortSS1", _ir(builder, "perafort_ss1", now), now)
    _installed(builder, "AcrMgPerafortSS2", _ir(builder, "perafort_ss2", now), now)
    old, new = builder / "work", builder / "other"
    install.container("AcrMgPerafortSS2", install.mods_dir(builder / "game")).unlink()  # no longer in the game
    install.keep_missing(old, set(), lambda line: None)
    api, saved = _settings_api(builder, monkeypatch)
    assert "error" not in api.set_builder_work(str(new))
    assert saved["builder_work"] == str(new.resolve())
    spec = install.specs_dir(new) / "acrmgperafortss1.json"
    assert [f.name for f in install.installed_with(new, lambda line: None)] == [spec.name]
    assert install.kept_ir(spec, new) is not None
    row = install.stage_states([("SS1", "perafort_ss1")], "perafort", {})["SS1"]
    assert row["state"] == "installed"
    assert install.read_state(new) == install.read_state(old)
    assert len(install.installed_with(old, lambda line: None)) == 2  # the old folder stays as it is
    install.uninstall_job(["AcrMgPerafortSS1"], log=lambda line: None)  # and it can be taken out from there
    assert "error" not in api.set_builder_work(str(old))
    assert len(install.installed_with(old, lambda line: None)) == 2


def test_a_work_folder_that_does_not_know_the_stages_in_the_game_stops_the_install(builder, monkeypatch):
    """Its earlier folder deleted, or changed by an earlier version of the app."""
    now = time.time()
    monkeypatch.setattr(install.needs, "ready", lambda reqs: None)
    monkeypatch.setattr(install.needs, "requirements", lambda: [])
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, False))
    mods = install.mods_dir(builder / "game")
    install.container("AcrMgPerafortSS1", mods).write_bytes(b"")
    ir = _ir(builder, "perafort_ss2", now)
    with pytest.raises(RuntimeError, match="would take them out: acrmgperafortss1"):
        install.install_job([("perafort_ss2", ir, "AcrMgPerafortSS2")], {}, log=lambda line: None)
    with pytest.raises(RuntimeError, match="acrmgperafortss1"):
        install.uninstall_job(["AcrMgPerafortSS2"], log=lambda line: None)
    install.uninstall_job(["AcrMgPerafortSS1"], log=lambda line: None)  # the one taken out: not in the way


@pytest.mark.parametrize("part", [".utoc", ".ucas", ".pak"])
def test_half_a_container_is_no_build(builder, monkeypatch, part):
    """A build stopped while it was written: another stage's install does not take it along, and does not take the
    stage out of the game for want of it either. Installing the stage again is not in the way."""
    now = time.time()
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, False))
    _installed(builder, "AcrMgPerafortSS1", _ir(builder, "perafort_ss1", now), now)
    work, game = builder / "work", builder / "game"
    assert len(install.installed_with(work, print)) == 1
    assert install.moved.unknown(work, game, set()) is None
    f = install.container("AcrMgPerafortSS1", install.dist_dir(work)).with_suffix(part)
    f.write_bytes(b"")
    for _ in range(2):  # empty, then not there
        assert install.installed_with(work, lambda line: None) == []
        assert "would take them out: acrmgperafortss1" in install.moved.unknown(work, game, set())
        assert install.moved.unknown(work, game, {"acrmgperafortss1"}) is None
        f.unlink(missing_ok=True)
    # another work folder gets the whole one, from the game
    assert install.moved.bring_along(work, builder / "other", game) == ["AcrMgPerafortSS1"]
    assert len(install.installed_with(builder / "other", print)) == 1
