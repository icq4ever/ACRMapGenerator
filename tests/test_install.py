"""8 · Install (install/): names, spec options, what is installed, and the job that runs the builder. No PowerShell,
builder or game: the commands run here are Python."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from acr_map_generator import install


def test_acr_ids_are_the_location_and_stage_names():
    assert install.acr_id("perafort", "perafort_ss1") == "PerafortSS1"
    assert install.acr_id("perafort", "perafort_col_de_lès") == "PerafortColDeLes"
    assert install.acr_id("la_fauge", "la_fauge_ss12") == "LaFaugeSS12"
    assert install.acr_id("3valls", "3valls_ss1") == "Amg3vallsSS1"  # starts with a letter


def test_spec_options_from_the_location():
    assert install.spec_options({"id": "perafort", "name": "Perafort", "country": "ES"}) == {
        "location_row": "Perafort",
        "country": "ES",
        "weather": "Greece",  # auto: by the Mediterranean
        "edge_posts": False,  # the builder's check of the road's width: off unless the project file asks
    }
    assert install.spec_options({"id": "x", "name": "X", "edge_posts": True})["edge_posts"] is True
    assert install.spec_options({"id": "x", "name": "X", "country": "ES", "weather": "Sweden"})["weather"] == "Sweden"
    assert install.spec_options({"id": "x", "name": "Côte d'Or"})["location_row"] == "CoteDOr"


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
    args = install.spec_args(Path("ir"), "PerafortSS1", {"location_row": "Perafort", "country": "ES"})
    assert args[args.index("-Id") + 1] == "PerafortSS1"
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
    monkeypatch.setattr(stage_spec, "ir_folder", lambda sid: ir if sid == "perafort_ss1" else None)
    loc = {"id": "perafort", "name": "Perafort", "country": "ES"}
    assert "description" not in install.spec_options(loc)  # without the stages: gen-ir-spec's own
    got = install.spec_options(loc, ["perafort_ss1", "perafort_ss2"])["description"]
    assert got == "Two roads. Made by A. Maker. Made with ACR Map Generator. Data: © ICGC, CC BY 4.0."


def test_the_work_folder_is_chosen_in_the_settings(tmp_path, monkeypatch):
    from acr_map_generator.core import paths

    monkeypatch.delenv("ACRXS_WORK", raising=False)
    assert install.work_dir() is None  # no default: the user chooses it
    assert install.read_state() == {}
    with pytest.raises(RuntimeError, match="not chosen"):
        install.specs_dir()
    monkeypatch.setenv("ACRXS_WORK", str(tmp_path / "env"))
    assert install.work_dir() == tmp_path / "env"
    paths.save_settings({"builder_work": str(tmp_path / "chosen")})
    assert install.work_dir() == tmp_path / "chosen"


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

    def ir_folder(stage_id):
        f = tmp_path / "ir" / stage_id
        return f if (f / "stage.json").is_file() else None

    monkeypatch.setattr(install.stage_spec, "ir_folder", ir_folder)
    return tmp_path


def _ir(root: Path, stage_id: str, when: float) -> Path:
    f = root / "ir" / stage_id
    f.mkdir(parents=True)
    (f / "stage.json").write_text("{}", encoding="utf-8")
    os.utime(f / "stage.json", (when, when))
    return f


def _installed(
    root: Path,
    acr: str,
    ir: Path,
    when: float,
    sky: str | None = None,
    park: bool = True,
    posts: bool | None = False,
    record: bool = True,
) -> None:
    """sky: a sky.toml section, as installed before the sky followed the stage; None: the stage's own (spec Sky).
    park: False as installed before the service park. posts: the spec's EdgePosts (None: none, as before it).
    record: what it was built from, without the Stage IR's content (as of another folder: its dates count)."""
    work, mods = root / "work", install.mods_dir(root / "game")
    spec = {"Id": acr, "IrDir": str(ir), "Location": {"Row": "Perafort", "Template": "Alsace"}}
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
        f = install.container(acr, folder)
        f.write_bytes(b"")
        os.utime(f, (when, when))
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
    opts = {"location_row": "Perafort", "country": "ES"}
    ir1 = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "PerafortSS1", ir1, now - 50)  # installed after the IR
    ir2 = _ir(builder, "perafort_ss2", now)
    _installed(builder, "PerafortSS2", ir2, now - 50)  # the IR built again since
    _ir(builder, "perafort_ss3", now)  # an IR, not installed
    ir5 = _ir(builder, "perafort_ss5", now - 100)
    _installed(builder, "PerafortSS5", ir5, now - 50, sky="spain")  # with the country's sky, as before
    ir6 = _ir(builder, "perafort_ss6", now - 100)
    _installed(builder, "PerafortSS6", ir6, now - 50)
    os.utime(install.specs_dir(builder / "work") / "perafortss6.json", (now - 20, now - 20))  # built, not installed
    ir7 = _ir(builder, "perafort_ss7", now - 100)
    _installed(builder, "PerafortSS7", ir7, now - 50, park=False)  # before the service park
    stages = [(f"SS{i}", f"perafort_ss{i}") for i in (1, 2, 3, 4, 5, 6, 7)]
    got = install.stage_states(stages, "perafort", opts)
    assert got["SS1"]["state"] == "installed"
    assert got["SS1"]["acr_id"] == "PerafortSS1"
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
    install.container("PerafortSS1", install.mods_dir(builder / "game")).unlink()  # taken out of ~mods by hand
    assert install.stage_states(stages[:1], "perafort", opts)["SS1"]["state"] == "none"


def test_a_stage_ir_written_again_the_same_is_not_out_of_date(builder, monkeypatch):
    now, work = time.time(), builder / "work"
    ir = _ir(builder, "perafort_ss1", now - 100)
    (ir / "render").mkdir()
    (ir / "render" / "vista.glb").write_bytes(b"glb")
    _installed(builder, "PerafortSS1", ir, now - 50)
    rec = install.ir_record(ir, "PerafortSS1", work)  # as its container's build started
    os.replace(rec, install.content_dir(work) / "perafortss1.json")  # as keep spec leaves it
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
    (install.content_dir(work) / "perafortss1.json").write_text(json.dumps(rec), encoding="utf-8")
    (ir / "render" / "vista.glb").write_bytes(b"glb")
    os.utime(ir / "stage.json", (now - 100, now - 100))
    assert state()["state"] == "installed"
    os.utime(ir / "stage.json", (now, now))
    assert state()["state"] == "outdated"


def test_a_stage_built_with_another_builder_is_out_of_date(builder, monkeypatch, tmp_path):
    now, work = time.time(), builder / "work"
    ir = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "PerafortSS1", ir, now - 50)
    tool = tmp_path / "builder"  # a builder of our own to change
    (tool / "tools" / "acr-ref").mkdir(parents=True)
    (tool / "docs").mkdir()
    code = tool / "tools" / "acr-ref" / "Visuals.cs"
    code.write_bytes(b"a\nb\n")
    monkeypatch.setattr(install.folders, "BUILDER", tool)
    os.replace(install.ir_record(ir, "PerafortSS1", work), install.content_dir(work) / "perafortss1.json")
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
    os.replace(install.ir_record(ir, "PerafortSS1", work), install.content_dir(work) / "perafortss1.json")  # installed
    assert state()["state"] == "installed"
    (install.content_dir(work) / "perafortss1.json").unlink()  # installed before anything was recorded
    os.utime(ir / "stage.json", (now - 100, now - 100))
    assert state()["why"] == ["the builder was updated"]


def test_every_part_of_the_builder_that_is_watched_is_there():
    assert all(any(install.BUILDER.glob(g)) for g in install.BUILDER_SOURCES)


def test_the_build_records_the_stage_ir_it_is_built_from(builder, monkeypatch):
    job = _install_job(builder, monkeypatch, ["perafort_ss1"])
    work = builder / "work"
    (_, build, start), (_, keep, keep_step) = job.plan[1], job.plan[2]
    assert (build, keep) == ("build", "keep spec")
    command = start()  # as the build starts
    assert "mods/additive/build.ps1" in " ".join(command).replace("\\", "/")
    pending = install.content_dir(work) / "perafortss1.pending.json"
    rec = json.loads(pending.read_text(encoding="utf-8"))
    ir = builder / "ir" / "perafort_ss1"
    assert rec["ir"] == str(ir.resolve()) and rec["content"] == install.ir_content(ir)
    assert rec["builder"] == install.builder_content()
    (install.pending_dir(work) / "perafortss1.json").parent.mkdir(parents=True, exist_ok=True)
    (install.pending_dir(work) / "perafortss1.json").write_text("{}")  # what gen-ir-spec wrote
    keep_step()
    assert not pending.exists() and (install.content_dir(work) / "perafortss1.json").is_file()


def test_stages_whose_acr_ids_differ_only_in_case_are_refused(builder):
    work, now = builder / "work", time.time()

    def ir(stage: str) -> Path:  # <project>/<stage>/stage_ir/<IR id>/
        f = builder / "perafort" / stage / "stage_ir" / "full"
        f.mkdir(parents=True)
        (f / "stage.json").write_text("{}", encoding="utf-8")
        return f

    ss1, ss_1 = ir("ss1"), ir("ss_1")
    assert install.clash([("perafort_ss1", ss1, "PerafortSS1")], work) is None
    both = [("perafort_ss1", ss1, "PerafortSS1"), ("perafort_ss_1", ss_1, "PerafortSs1")]
    assert "perafort_ss1 and perafort_ss_1" in install.clash(both, work)
    _installed(builder, "PerafortSS1", ss1, now)
    assert install.clash([("perafort_ss1", ss1, "PerafortSS1")], work) is None  # itself, installed again
    assert "perafort_ss_1" in install.clash([("perafort_ss_1", ss_1, "PerafortSs1")], work)
    shutil.rmtree(builder / "perafort" / "ss1")  # the stage installed first is gone from its project: its id is free
    assert install.clash([("perafort_ss_1", ss_1, "PerafortSs1")], work) is None


def test_an_installed_stage_whose_ir_is_gone_stops_the_install_before_the_builds(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "requirements", lambda: [])
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, None))
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    work, now = builder / "work", time.time()
    ss1, ss2 = _ir(builder, "perafort_ss1", now), _ir(builder, "perafort_ss2", now)
    _installed(builder, "PerafortSS1", ss1, now)
    _installed(builder, "OldSS8", builder / "moved" / "ss8", now)  # its project moved since
    assert "OldSS8" in install.lost_ir(work, set())
    assert install.lost_ir(work, {"oldss8"}) is None  # written again first
    with pytest.raises(RuntimeError, match="OldSS8.*install it again from its project"):
        install.install_job([("perafort_ss2", ss2, "PerafortSS2")], {}, log=lambda line: None)
    with pytest.raises(RuntimeError, match="OldSS8"):
        install.uninstall_job(["PerafortSS1"], log=lambda line: None)
    install.uninstall_job(["OldSS8"], log=lambda line: None)  # taking it out is what fixes it
    assert install.lost_stages(work) == [{"id": "OldSS8", "ir": str(builder / "moved" / "ss8")}]
    (builder / "moved" / "ss8").mkdir(parents=True)
    (builder / "moved" / "ss8" / "stage.json").write_text("{}", encoding="utf-8")
    assert install.lost_ir(work, set()) is None


@pytest.mark.parametrize("running", [False, True])
def test_the_game_is_looked_for_once(builder, monkeypatch, running):
    """Each look runs tasklist (0.25 s), and the Install page asks every time it is shown."""
    looks = []
    monkeypatch.setattr(install.needs, "_run", lambda args: None)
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
    _installed(builder, "PerafortSS1", _ir(builder, "perafort_ss1", now), now)
    for acr in ("PerafortSS2", "PerafortSS3"):
        _installed(builder, acr, builder / "deleted" / acr, now)
    api = Api()
    lost = [s["id"] for s in api.install_states()["lost"]]  # no project open: shown all the same
    assert lost == ["PerafortSS2", "PerafortSS3"]
    assert "PerafortSS3" in api.uninstall_lost(["PerafortSS2"])["error"]
    assert "PerafortSS1" in api.uninstall_lost(["PerafortSS1"])["error"]  # its Stage IR is there
    assert api.uninstall_lost(lost)["kind"] == "uninstall"
    steps = api._install.plan
    assert "perafortss1.json" in steps[1][2][-1] and "perafortss2" not in steps[1][2][-1]
    steps[0][2]()
    assert install.lost_stages(work) == []


def test_a_stage_file_that_does_not_load_is_shown(builder, monkeypatch):
    def broken(stage_id):
        raise ValueError("roadside: Extra inputs are not permitted")

    monkeypatch.setattr(install.stage_spec, "ir_folder", broken)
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


def test_the_mappings_are_read_on_any_game_build_then_checked(builder, monkeypatch):
    monkeypatch.setattr(install.needs, "game_running", lambda: False)
    monkeypatch.setattr(install.needs, "dotnet_sdk", lambda: "10.0.100")
    job = install.fix_job("mappings", log=lambda line: None)
    assert [name for _, name, _ in job.plan] == ["check tool", "mappings", "validate"]
    tool, dump, validate = (command for _, _, command in job.plan)
    assert dump[1] == "dump" and "--allow-build-mismatch" in dump and "--force" in dump
    assert validate[1] == "validate"
    assert Path(validate[validate.index("--tool") + 1]).parent == Path(tool[tool.index("-o") + 1])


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
    _installed(builder, "PerafortSS1", _ir(builder, "perafort_ss1", now), now)
    _installed(builder, "PerafortSS2", _ir(builder, "perafort_ss2", now), now)
    work = builder / "work"
    (install.specs_dir(work) / "lefthere01.json").write_text("{}")  # a spec never built (left from work by hand)
    lines: list[str] = []
    job = install.uninstall_job(["PerafortSS1"], log=lines.append)
    command = job.plan[1][2][-1]  # SS2 is installed again, only SS2
    assert command.endswith(f"-Prefix '{install.PREFIX}' -Stages '{install.specs_dir(work) / 'perafortss2.json'}'")
    assert any("lefthere01.json: no container" in line for line in lines)
    job.plan[0][2]()  # the "remove" step
    assert not (install.specs_dir(work) / "perafortss1.json").exists()
    assert not install.container("PerafortSS1", install.dist_dir(work)).exists()
    assert (install.specs_dir(work) / "perafortss2.json").exists()
    last = install.uninstall_job(["PerafortSS2"], log=lambda line: None)
    assert last.plan[1][1] == "uninstall"
    assert last.plan[1][2][-1] == "-Uninstall"


def _install_job(builder, monkeypatch, stage_ids: list[str]) -> install.InstallJob:
    """install_job for these stages (ACR id: the stage id in PascalCase), with nothing missing."""
    monkeypatch.setattr(install.needs, "requirements", lambda: [])
    monkeypatch.setattr(install.needs, "usmap", lambda game, work: (None, False))
    monkeypatch.setattr(install.stage_spec, "road_look", lambda stage_id: "auto")
    stages = [(s, _ir(builder, s, time.time()), s.title().replace("_", "")) for s in stage_ids]
    return install.install_job(stages, {}, log=lambda line: None)


def test_the_install_takes_a_stage_installed_for_the_first_time(builder, monkeypatch):
    job = _install_job(builder, monkeypatch, ["perafort_ss1"])  # no spec yet: gen-ir-spec writes it
    work = builder / "work"
    (install.specs_dir(work) / "perafortss1.json").write_text("{}")  # what the job's spec and build steps leave
    install.container("PerafortSS1", install.dist_dir(work)).write_bytes(b"")
    stage, name, what = job.plan[-1]
    assert name == "install"
    command = what()  # made when the step starts
    assert command[-1].endswith(f"-Stages '{install.specs_dir(work) / 'perafortss1.json'}'")


def test_a_stage_whose_build_does_not_finish_keeps_its_spec(builder, monkeypatch):
    """Three stages: the first built, the second's build failing, the third not reached (from #81)."""
    job = _install_job(builder, monkeypatch, ["s_one", "s_two", "s_three"])
    work = builder / "work"
    installed = install.specs_dir(work)
    (installed / "sone.json").write_text("old s1", encoding="utf-8")
    (installed / "stwo.json").write_text("old s2", encoding="utf-8")
    assert [n for _, n, _ in job.plan] == ["spec", "build", "keep spec", "credits"] * 3 + ["install"]

    def gen_ir_spec(acr):  # what gen-ir-spec.ps1 writes
        f = install.pending_dir(work) / f"{acr}.json"
        return py(f"import os; os.makedirs({str(f.parent)!r}, exist_ok=True); open({str(f)!r}, 'w').write('new')")

    fake = {
        ("s_one", "spec"): gen_ir_spec("sone"),
        ("s_one", "build"): py("pass"),
        ("s_two", "spec"): gen_ir_spec("stwo"),
        ("s_two", "build"): py("raise SystemExit(1)"),
        ("s_three", "spec"): gen_ir_spec("sthree"),
        ("s_three", "build"): py("pass"),
        **{(s, "credits"): py("pass") for s in ("s_one", "s_two", "s_three")},  # no stage files here
        (None, "install"): py("pass"),
    }
    plan = [(s, n, fake.get((s, n), what)) for s, n, what in job.plan]  # the keep spec steps as they are
    run = install.InstallJob("install", plan, env=dict(os.environ), cwd=builder, log=lambda line: None).start()
    run.wait(30)
    assert run.snapshot()["state"] == "failed"
    assert (installed / "sone.json").read_text(encoding="utf-8") == "new"  # built: the spec of its new container
    assert (installed / "stwo.json").read_text(encoding="utf-8") == "old s2"  # its build failed: as before
    assert not (installed / "sthree.json").exists()  # never got there, and had none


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
        "row": "Perafort",  # up to the comma, as the menu name
        "country": "ES",
        "surfaces": ["Tarmac"],
        "weather": "Greece",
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
    _installed(builder, "PerafortSS1", ir, now - 50)  # built before the look followed the surface: no VisualStyle
    got = install.stage_states([("SS1", "perafort_ss1")], "perafort", {"location_row": "Perafort"})
    assert got["SS1"]["road_style"] == "gravel_fine"
    assert got["SS1"]["why"] == ["the road's look changed"]


def test_a_stage_installed_with_another_weather_is_out_of_date(builder):
    now = time.time()
    ir = _ir(builder, "perafort_ss1", now - 100)
    _installed(builder, "PerafortSS1", ir, now - 50)  # no Weather in its spec: its template's, Wales'
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "Perafort"}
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
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "Perafort"}
    _installed(builder, "PerafortSS1", ir, now - 50, posts=False)
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"
    got = install.stage_states(stages, "perafort", {**opts, "edge_posts": True})
    assert got["SS1"]["why"] == ["the edge posts changed"]
    _installed(builder, "PerafortSS1", ir, now - 50, posts=None)  # built before they were off by default: it has them
    got = install.stage_states(stages, "perafort", opts)
    assert got["SS1"]["why"] == ["the edge posts are now off unless asked for"]
    assert install.stage_states(stages, "perafort", {**opts, "edge_posts": True})["SS1"]["state"] == "installed"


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
    stages, opts = [("SS1", "perafort_ss1")], {"location_row": "Perafort"}
    _installed(builder, "PerafortSS1", ir, now - 50)  # a spec without Marshals: none
    asked = {"on": False}
    monkeypatch.setattr(install.stage_spec, "marshals", lambda sid: asked["on"])
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"
    asked["on"] = True
    assert install.stage_states(stages, "perafort", opts)["SS1"]["why"] == ["the marshals changed"]
    spec_file = install.specs_dir(builder / "work") / "perafortss1.json"
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    spec_file.write_text(json.dumps({**spec, "Marshals": True}), encoding="utf-8")
    os.utime(spec_file, (now - 60, now - 60))
    assert install.stage_states(stages, "perafort", opts)["SS1"]["state"] == "installed"
