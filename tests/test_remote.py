"""The game on another PC (remote/): a real server on 127.0.0.1, the app that draws beside it in the same process. The
builder's scripts are Python ones that write what the builder would; no game, no PowerShell, no network."""

import hashlib
import io
import json
import os
import re
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from acr_map_generator import cli, install
from acr_map_generator.core import paths
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.gui.api import Api
from acr_map_generator.install import game_textures, gamewatch, jobs, needs, play, status
from acr_map_generator.install.installer import Installer, Project
from acr_map_generator.install.project import location as located
from acr_map_generator.install.work_lock import WorkLock
from acr_map_generator.job import Job
from acr_map_generator.native_terrain_texturing import TEXTURES
from acr_map_generator.remote import client, copies, discovery, files, identity, pairing
from acr_map_generator.remote import installer as remote_installer
from acr_map_generator.remote import server as server_mod
from acr_map_generator.remote.installer import RemoteInstaller

ACR = "AcrMgXT"
SHA_OF_NOTHING = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

# the builder's three scripts, for what the app reads of them: the spec, the container, the game's mods folder
SCRIPT = """
import json, os, shutil, sys, time
from pathlib import Path
script, *args = sys.argv[1:]
work, game = Path(os.environ["ACRXS_WORK"]), Path(os.environ["ACR_GAME_DIR"])
dist, mods = work / "acr/additive/dist", game / "acr/Content/Paks/~mods"
at = lambda name: args[args.index(name) + 1]
if script == "scripts/gen-ir-spec.ps1":
    text = next((a.partition(":")[2] for a in args if a.startswith("-Description:")), "")
    loc = {"Row": at("-LocationRow"), "Description": text, "Template": "Alsace", "Plates": True, "GenLogo": True,
           "LogoStyle": at("-LogoStyle")}
    spec = {"Id": at("-Id"), "IrDir": at("-Ir"), "Location": loc, "EdgePosts": "-EdgePosts" in args, "Sky": {},
            "ServicePark": "P", "Weather": at("-Weather"), "Level": "/Game/AcrMg/Stages/x",
            "Variants": [{"Row": at("-Id") + "FullForward"}]}
    for key, arg in (("VisualStyle", "-VisualStyle"), ("VisualStyles", "-VisualStyles")):
        if arg in args:
            spec[key] = at(arg)
    Path(at("-OutDir")).mkdir(parents=True, exist_ok=True)
    (Path(at("-OutDir")) / f"{at('-Id').lower()}.json").write_text(json.dumps(spec))
elif script == "mods/additive/build.ps1":
    ir = Path(json.loads(Path(at("-Stages")).read_text())["IrDir"])
    print("building from", (ir / "render/ground.bin").read_text())
    while (work / "hold").exists():
        time.sleep(0.02)
    if (work / "fail").exists():
        print("FAIL the road has a hole")
        sys.exit(5)
    dist.mkdir(parents=True, exist_ok=True)
    for ext in (".utoc", ".ucas", ".pak"):
        (dist / f"zz_acrmg_s_{Path(at('-Stages')).stem}_P{ext}").write_text("container")
else:
    for f in mods.glob("zz_acrmg_*"):
        f.unlink()
    for f in dist.glob("zz_acrmg_*") if "-Uninstall" not in args else []:
        if script != "all" or any(a.startswith(f.name.split("_s_")[1].split("_P.")[0]) for a in args):
            shutil.copy2(f, mods / f.name)
            os.utime(mods / f.name)
    ids = [json.loads((work / "acr/specs-ir" / a).read_text())["Id"] for a in args if a.endswith(".json")]
    (work / "acr/install/state.json").write_text(json.dumps({"ids": ids}))
"""


@pytest.fixture
def game_pc(tmp_path, monkeypatch):
    """The PC with the game: a game folder, a builder work folder, and what the builder does."""
    game, work = tmp_path / "game", tmp_path / "work"
    install.mods_dir(game).mkdir(parents=True)
    work.mkdir()
    script = tmp_path / "builder.py"
    script.write_text(SCRIPT, encoding="utf-8")
    run = [sys.executable, str(script)]
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)
    monkeypatch.setattr(jobs, "pwsh", lambda name, *args: [*run, name, *args])
    monkeypatch.setattr(jobs, "pwsh_call", lambda name, *args, stages=(): [*run, "all", *(f.name for f in stages)])
    ok = [{"key": "game", "ok": True, "title": "Assetto Corsa Rally", "detail": str(game), "settings": True}]
    monkeypatch.setattr(needs, "requirements", lambda: ok)
    monkeypatch.setattr(needs, "usmap", lambda game, work: (None, False))
    monkeypatch.setattr(needs, "game_running", lambda: False)
    monkeypatch.setattr(remote_installer, "POLL_S", 0.02)
    monkeypatch.setattr(remote_installer, "AGAIN_S", 0.02)
    monkeypatch.setattr(client, "LOOK_AGAIN_S", 0.0)
    monkeypatch.setattr(discovery, "find", lambda seconds=2.0, ident=None: [])
    return work


def start(port: int = 0) -> server_mod.Server:
    s = server_mod.Server(port, identity.Identity(), log=lambda line: None, host="127.0.0.1")
    s.live = set()  # the connections open: closed with it, as when the program ends
    finish = s.finish_request

    def finish_request(request, address):
        s.live.add(request.dup())
        finish(request, address)

    s.finish_request = finish_request
    threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
    return s


def stop(s: server_mod.Server) -> None:
    import socket

    s.shutdown()
    s.server_close()
    for c in s.live:
        try:
            c.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        c.close()


@pytest.fixture
def server(game_pc):
    s = start()
    yield s
    stop(s)


@pytest.fixture
def there(server):
    """The app that draws, paired with the PC."""
    port = server.server_address[1]
    return RemoteInstaller(client.pair(["127.0.0.1"], port, server.pairer.key))


@pytest.fixture
def project(example_location):
    """The project x with its stage t, built."""
    folder = example_location()
    write_ir(folder, "one")
    location = {**stage_mod.read_location(folder.parent), "id": "x"}
    return Project(located(location), [("T", "x_t")])


def write_ir(folder: Path, ground: str) -> Path:
    stage = stage_mod.load_stage("x_t")
    ir = folder / "stage_ir" / stage.config.export.stage_ir.variant_id(stage.config.export.stage_ir.variants[0])
    (ir / "render").mkdir(parents=True, exist_ok=True)
    head = {"name": stage.config.stage.name, "length_m": 5000, "location": {"surface": "Tarmac"}}
    (ir / "stage.json").write_text(json.dumps(head), encoding="utf-8")
    (ir / "render" / "ground.bin").write_text(ground, encoding="utf-8")
    return ir


def run(job) -> dict:
    job.start().wait(30)
    return job.snapshot()


def copy_of(work: Path) -> Path:
    (app,) = [p for p in copies.root(work).iterdir() if p.is_dir()]
    return app / "x"


# --- a stage, from the other PC ---


def test_a_stage_is_installed_updated_and_taken_out_from_the_other_pc(there, project, game_pc, tmp_path):
    assert there.states(project)["stages"]["T"]["state"] == "none"
    assert not copies.root(game_pc).exists()  # looking makes no copy
    log = []
    s = run(there.install_job(project, ["T"], log.append))
    assert s["state"] == "done", log
    assert [x["step"] for x in s["steps"]] == ["send files", "spec", "build", "keep spec", "credits", "install"]
    assert "  building from one" in "\n".join(log)  # the builder's own words, here
    assert install.container(ACR, install.mods_dir(tmp_path / "game")).is_file()
    spec = json.loads((install.specs_dir(game_pc) / f"{ACR.lower()}.json").read_text())
    assert Path(spec["IrDir"]).is_relative_to(copy_of(game_pc))

    row = there.states(project)["stages"]["T"]
    assert (row["state"], row.get("why")) == ("installed", None)
    assert "credits" not in row  # the installed file is on the other PC
    assert there.spec(project, "T")["text"]

    write_ir(tmp_path / "projects" / "x" / "t", "two")
    row = there.states(project)["stages"]["T"]
    assert (row["state"], row["why"]) == ("outdated", ["the Stage IR was built again"])
    log.clear()
    assert run(there.install_job(project, ["T"], log.append))["state"] == "done"
    assert "  building from two" in "\n".join(log)
    assert there.states(project)["stages"]["T"]["state"] == "installed"

    assert run(there.uninstall_job(project, ["T"], log.append))["state"] == "done"
    assert there.states(project)["stages"]["T"]["state"] == "none"


def test_the_weather_there_is_the_one_shown_here(there, project, game_pc):
    """Auto goes by the latitude in a country it does not know, and the copy has not all that the app knows it from."""
    f = stage_mod.location_file(stage_mod.project_dir("x"))
    f.write_text(re.sub(r'country = ".*"', 'country = "PL"', f.read_text(encoding="utf-8")), encoding="utf-8")
    here = Project({**project.location, "country": "PL", "lat": 58.0}, project.stages)
    assert run(there.install_job(here, ["T"], lambda line: None))["state"] == "done"
    spec = json.loads((install.specs_dir(game_pc) / f"{ACR.lower()}.json").read_text())
    assert spec["Weather"] == "Sweden"
    assert there.states(here)["stages"]["T"]["state"] == "installed"
    with pytest.raises(RuntimeError, match="not a latitude"):
        there._link.call("states", project="x", stages=["x_t"], lat="north")


@pytest.fixture
def played(game_pc, monkeypatch):
    """Test play on the PC with the game, but for Windows, the builder's script and Steam: what they were given."""
    seen = {}
    new = {**play.CARS[0], "id": "New", "name": "New"}  # in the game there, not known here
    monkeypatch.setattr(play, "_ready", lambda: install.folders.game_dir())
    monkeypatch.setattr(play, "cars", lambda: [*play.CARS, new])
    monkeypatch.setattr(play, "read_cars", play.cars)
    monkeypatch.setattr(gamewatch, "pids", lambda: [])
    monkeypatch.setattr(play, "open_game", lambda game, pak, log: seen.update(pak=pak))
    builder = jobs.pwsh

    def pwsh(name, *args):
        if name != "scripts/play-session.ps1":
            return builder(name, *args)
        a = seen["args"] = dict(zip(args[::2], args[1::2]))
        make = "import sys; from pathlib import Path; p = Path(sys.argv[1]); p.mkdir(parents=True); (p / sys.argv[2]).touch()"
        return [sys.executable, "-c", make, a["-Out"], f"{play.PAK}.utoc"]

    monkeypatch.setattr(jobs, "pwsh", pwsh)
    return seen


def test_test_play_opens_the_game_on_the_other_pc(there, project, played, tmp_path):
    with pytest.raises(RuntimeError, match="no copy"):
        there.play_offered(project, "T")
    run(there.install_job(project, ["T"], lambda line: None))
    has = there.play_offered(project, "T")
    assert [v["name"] for v in has["variants"]] == [""] and has["weathers"]
    assert "New" in {c["id"] for c in there.cars()}
    choice = {"variant": "", "car": "New", "weather": "clear", "hour": 9.5, "wet": 0.2}
    assert play.write_choice(None, "x_t", choice, there.cars()) == choice
    s = run(there.play_job(project, "T", choice, lambda line: None))
    assert (s["kind"], s["state"], [x["step"] for x in s["steps"]]) == ("play", "done", ["prepare", "open"])
    assert (played["args"]["-Track"], played["args"]["-Car"]) == (f"{ACR}FullForward", "New")
    assert played["pak"] is not None


def test_the_window_plays_on_the_other_pc_and_keeps_the_choice_here(there, project, played, monkeypatch):
    run(there.install_job(project, ["T"], lambda line: None))
    api = Api()
    api._session = SimpleNamespace(location=project.location, log=[])
    monkeypatch.setattr(api, "_installer", lambda: there)
    monkeypatch.setattr(api, "_project", lambda: project)
    assert api.test_play_options("T")["choice"] == play.DEFAULT
    assert "New" in {c["id"] for c in api.test_play_cars()}
    api.test_play("T", {**play.DEFAULT, "car": "New", "weather": "storm"})
    api._install.wait(30)
    assert api.install_status()["state"] == "done"
    assert played["args"]["-Car"] == "New"
    choice = api.test_play_options("T")["choice"]
    assert (choice["car"], choice["weather"]) == ("New", "storm")


@pytest.mark.parametrize("choice", [None, "x", {"car": ["x"]}, {"variant": "'; calc", "car": "x"}])
def test_a_session_that_is_not_one_opens_nothing(there, project, played, choice):
    run(there.install_job(project, ["T"], lambda line: None))
    assert run(there.play_job(project, "T", choice, lambda line: None))["state"] == "failed"
    assert not played


def test_another_app_s_stage_is_not_played(there, project, played, monkeypatch):
    run(there.install_job(project, ["T"], lambda line: None))
    from acr_map_generator.remote.service import Service

    monkeypatch.setattr(Service, "_taken", lambda self, acr, folder: "a project of PC 2")
    with pytest.raises(RuntimeError, match="PC 2"):
        there.play_offered(project, "T")
    assert run(there.play_job(project, "T", play.DEFAULT, lambda line: None))["state"] == "failed"
    assert not played


def test_only_what_changed_is_sent(there, project, game_pc, tmp_path, monkeypatch):
    sent = []
    send = client.Link.send
    monkeypatch.setattr(client.Link, "send", lambda self, path, *a: sent.append(path.name) or send(self, path, *a))
    run(there.install_job(project, ["T"], lambda line: None))
    assert {"x.acrmg", "t.toml", "t.route.geojson", "stage.json", "ground.bin"} <= set(sent)
    sent.clear()
    run(there.install_job(project, ["T"], lambda line: None))
    assert sent == []
    ir = write_ir(tmp_path / "projects" / "x" / "t", "two")
    (ir / "render" / "more.bin").write_text("more", encoding="utf-8")
    run(there.install_job(project, ["T"], lambda line: None))
    assert sorted(sent) == ["ground.bin", "more.bin"]
    (ir / "render" / "more.bin").unlink()
    run(there.install_job(project, ["T"], lambda line: None))
    assert not list(copy_of(game_pc).rglob("more.bin"))


def test_a_transfer_cut_short_goes_on_where_it_was(there, project, game_pc, monkeypatch):
    sent, send = [], client.Link.send

    def cut(self, path, *a):
        if len(sent) == 2:
            raise client.NoAnswer("the cable")
        sent.append(path.name)
        return send(self, path, *a)

    monkeypatch.setattr(client.Link, "send", cut)
    s = run(there.install_job(project, ["T"], lambda line: None))
    assert (s["state"], s["error"]) == ("failed", "the cable")
    assert not copy_of(game_pc).exists()  # nothing in the copy until all of it is there
    first = list(sent)
    monkeypatch.setattr(client.Link, "send", lambda self, path, *a: sent.append(path.name) or send(self, path, *a))
    assert run(there.install_job(project, ["T"], lambda line: None))["state"] == "done"
    assert not set(first) & set(sent[2:])


def test_step_8_opened_during_a_transfer_leaves_it_alone(there, project, tmp_path, monkeypatch):
    run(there.install_job(project, ["T"], lambda line: None))
    folder = tmp_path / "projects" / "x"
    (write_ir(folder / "t", "two") / "render" / "more.bin").write_text("more", encoding="utf-8")
    send, seen = client.Link.send, []

    def and_look(self, *a):
        send(self, *a)
        if not seen:
            (folder / "logo.png").write_bytes(b"new")
            seen.append(there.states(project)["stages"]["T"]["state"])

    monkeypatch.setattr(client.Link, "send", and_look)
    s = run(there.install_job(project, ["T"], lambda line: None))
    assert (s["state"], seen) == ("done", ["outdated"]), s["error"]


def test_a_small_change_keeps_what_arrived_of_a_transfer_cut_short(there, project, game_pc, tmp_path, monkeypatch):
    run(there.install_job(project, ["T"], lambda line: None))
    folder = tmp_path / "projects" / "x"
    (write_ir(folder / "t", "two") / "render" / "more.bin").write_text("more", encoding="utf-8")
    sent, send = [], client.Link.send

    def cut(self, path, *a):
        if sent:
            raise client.NoAnswer("the cable")
        sent.append(path.name)
        send(self, path, *a)

    monkeypatch.setattr(client.Link, "send", cut)
    assert run(there.install_job(project, ["T"], lambda line: None))["state"] == "failed"
    monkeypatch.setattr(client.Link, "send", lambda self, path, *a: sent.append(path.name) or send(self, path, *a))
    (folder / "logo.png").write_bytes(b"new")
    there.states(project)
    assert run(there.install_job(project, ["T"], lambda line: None))["state"] == "done"
    assert len(sent) == len(set(sent)) == 3  # the logo, and each file of the Stage IR once


def test_a_stage_deleted_from_the_project_can_be_taken_out(there, project, game_pc, tmp_path):
    import shutil

    run(there.install_job(project, ["T"], lambda line: None))
    shutil.rmtree(tmp_path / "projects" / "x" / "t")
    out = there.states(Project(project.location, []))  # the project's only one: no stage left
    assert all(q["ok"] for q in out["requirements"])
    assert [s["id"] for s in out["lost"]] == [ACR]
    assert run(there.uninstall_lost_job([ACR], lambda line: None))["state"] == "done"
    assert there.states(Project(project.location, []))["lost"] == []


def test_a_job_that_ended_is_told_after_another_apps_started(there, project, server, game_pc):
    (game_pc / "hold").touch()
    job = there.install_job(project, ["T"], lambda line: None).start()
    wait_for(lambda: job.snapshot()["step"] == "build")
    service = server.service
    with service._lock:  # the first app hears nothing meanwhile
        (game_pc / "hold").unlink()
        service.job.wait(30)
        service.check({"id": "b", "name": "B"}, {"job": "1"})
    job.wait(30)
    assert job.snapshot()["state"] == "done", job.snapshot()["error"]


def test_a_failed_build_says_why_here(there, project, game_pc):
    (game_pc / "fail").touch()
    s = run(there.install_job(project, ["T"], lambda line: None))
    assert (s["state"], s["failed_stage"], s["reasons"]) == ("failed", "x_t", ["the road has a hole"])


def wait_for(what, seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.01)


def test_an_install_going_on_is_found_again_by_the_app_started_again(there, project, game_pc):
    (game_pc / "hold").touch()
    job = there.install_job(project, ["T"], lambda line: None).start()
    wait_for(lambda: job.snapshot()["step"] == "build")
    assert job.goes_on
    other = RemoteInstaller(client.machine())
    assert other.found_job(print) is None  # not asked yet
    other.states(project)
    log = []
    found = other.found_job(log.append).start()
    (game_pc / "hold").unlink()
    found.wait(30)
    assert found.snapshot()["state"] == "done"
    assert "x_t: spec" in log  # its log from the start
    job.wait(30)
    assert other.found_job(print) is None


def test_the_connection_lost_does_not_stop_the_install(there, project, server, game_pc, monkeypatch):
    (game_pc / "hold").touch()
    log = []
    job = there.install_job(project, ["T"], log.append).start()
    wait_for(lambda: job.snapshot()["step"] == "build")
    call = client.Link.call

    def cut(*args, **kw):
        raise client.NoAnswer("the cable")

    monkeypatch.setattr(client.Link, "call", cut)
    wait_for(lambda: any("was lost" in line for line in log))
    assert job.running
    monkeypatch.setattr(client.Link, "call", call)
    (game_pc / "hold").unlink()
    job.wait(30)
    assert job.snapshot()["state"] == "done"
    assert sum("answers again" in line for line in log) == 1


def test_the_command_line_does_not_wait_for_ever(there, project, game_pc, monkeypatch):
    (game_pc / "hold").touch()
    job = there.install_job(project, ["T"], lambda line: None)
    job.patience = 0.1
    job.start()
    wait_for(lambda: job.snapshot()["step"] == "build")

    def cut(*args, **kw):
        raise client.NoAnswer("the cable")

    with monkeypatch.context() as m:
        m.setattr(client.Link, "call", cut)
        job.wait(10)
    (game_pc / "hold").unlink()
    s = job.snapshot()
    assert s["state"] == "failed" and "no longer answers" in s["error"]


def test_only_the_stage_named_is_taken_out(there, project, game_pc):
    run(there.install_job(project, ["T"], lambda line: None))
    (game_pc / "acr/install/state.json").write_text(json.dumps({"ids": ["AcrMgXSS1"]}))
    both = Project({"id": "x"}, [("a", "x_ss1"), ("b", "x_ss_1")])  # AcrMgXSS1 and AcrMgXSs1
    assert there.recorded(both) == {"x_ss1"}
    with pytest.raises(RuntimeError, match="small letters"):
        there.uninstall_job(Project({"id": "x"}, [("a", "x_SS1")]), ["a"], lambda line: None)


def test_a_name_taken_there_is_known_before_anything_is_sent(there, project, game_pc, tmp_path, monkeypatch):
    own = tmp_path / "own" / "x" / "t" / "stage_ir" / "full"
    own.mkdir(parents=True)
    (own / "stage.json").write_text("{}")
    install.specs_dir(game_pc).mkdir(parents=True)
    (install.specs_dir(game_pc) / f"{ACR.lower()}.json").write_text(json.dumps({"Id": ACR, "IrDir": str(own)}))
    assert "PC with the game" in there.states(project)["stages"]["T"]["taken"]  # no copy there yet
    monkeypatch.setattr(client.Link, "send", lambda *a: pytest.fail("sent"))
    assert "taken by a project" in run(there.install_job(project, ["T"], print))["error"]
    for bad in (["../x"], "x", [1]):
        with pytest.raises(RuntimeError, match="not a list of names"):
            there._link.call("taken", ids=bad)


def test_the_game_open_there_is_known_before_anything_is_sent(there, project, monkeypatch):
    monkeypatch.setattr(needs, "game_running", lambda: True)
    monkeypatch.setattr(client.Link, "send", lambda *a: pytest.fail("sent"))
    assert "the game is running" in run(there.install_job(project, ["T"], print))["error"]


def test_no_answer_does_not_say_that_the_game_is_closed(there, project, monkeypatch):
    monkeypatch.setattr(needs, "game_running", lambda: True)
    there.states(project)
    assert there.game_running() is True
    call = client.Link.call

    def cut(*args, **kw):
        raise client.NoAnswer("the cable")

    monkeypatch.setattr(client.Link, "call", cut)
    assert there.game_running() is None
    monkeypatch.setattr(client.Link, "call", call)
    monkeypatch.setattr(remote_installer, "SILENT_S", 0.0)
    there._silent = 0.0
    assert there.game_running() is True  # asked again, without step 8 opened again


def test_an_install_in_the_window_there_leaves_the_states(there, project, game_pc, tmp_path):
    run(there.install_job(project, ["T"], lambda line: None))
    (tmp_path / "projects" / "x" / "logo.png").write_bytes(b"new")
    with WorkLock(game_pc):
        out = there.states(project)
    assert out["stages"]["T"]["state"] == "installed"


def test_a_file_refused_says_why(there, tmp_path, monkeypatch):
    import hashlib

    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * 20_000_000)
    monkeypatch.setattr(copies.Copies, "free", lambda self: 10)
    with pytest.raises(RuntimeError, match="no room left"):
        there._link.send(big, hashlib.sha256(big.read_bytes()).hexdigest(), 20_000_000, lambda n: None)
    assert there._link.call("status") == {}  # and the connection is good for the next call


def test_remote_mode_closed_during_an_install_is_said(there, project, server, game_pc):
    (game_pc / "hold").touch()
    job = there.install_job(project, ["T"], lambda line: None).start()
    wait_for(lambda: job.snapshot()["step"] == "build")
    port, old = server.server_address[1], server.service.job
    stop(server)
    again = start(port)
    try:
        job.wait(30)
        assert "remote mode was closed" in job.snapshot()["error"]
    finally:
        stop(again)
        old.cancel()
        old.wait(30)


def test_cancel_stops_it_there(there, project, server, game_pc):
    (game_pc / "hold").touch()
    job = there.install_job(project, ["T"], lambda line: None).start()
    wait_for(lambda: job.snapshot()["step"] == "build")
    job.cancel()
    job.wait(30)
    assert job.snapshot()["state"] == "cancelled"
    assert server.service.job.state == "cancelled"


def test_cancel_while_the_files_go_starts_no_install(there, project, server, game_pc, monkeypatch):
    send, jobs_there = client.Link.send, server.service

    def slow(self, *a):
        job.cancel()
        return send(self, *a)

    monkeypatch.setattr(client.Link, "send", slow)
    job = there.install_job(project, ["T"], lambda line: None)
    assert run(job)["state"] == "cancelled"
    assert not job.goes_on and jobs_there.job is None and not copy_of_any(game_pc)


def copy_of_any(work: Path) -> list[Path]:
    return list(copies.root(work).glob("*/x"))


def test_the_pc_off_leaves_the_stages_shown(there, project, server):
    stop(server)
    out = there.states(project)
    assert [(q["key"], q["ok"]) for q in out["requirements"]] == [("remote", False)]
    row = out["stages"]["T"]
    assert row["state"] == "unknown" and row["length_km"] == 5.0
    assert there.game_running() is None


def test_two_versions_do_nothing_together(there, project, monkeypatch):
    monkeypatch.setattr(server_mod.paths, "app_version", lambda: "0.13.0")
    hello = there._link.hello
    monkeypatch.setattr(there._link, "hello", lambda: {**hello(), "version": "0.12.9"})
    out = there.states(project)
    version = next(q for q in out["requirements"] if q["key"] == "version")
    assert not version["ok"] and version["say"]["key"] == "install.req.version.there"
    s = run(there.uninstall_job(project, ["T"], lambda line: None))
    assert s["state"] == "failed" and "0.12.9" in s["error"]


@pytest.mark.parametrize(
    ("here", "other", "old"),
    [
        ("0.13.0", "0.13.0", None),
        ("0.9.0", "0.13.0", "here"),
        ("0.13.0", "0.9.0", "there"),
        ("0.13.0", "?", "there"),
        ("0.14.0-beta.2", "0.14.0", "here"),
        ("0.14.0", "0.14.0-beta", "there"),
        ("0.14.0-beta.3", "0.14.1", "here"),
        ("0.14.0-beta", "0.14.0-beta.2", "here"),
        ("0.14.0-beta.2", "0.13.0", "there"),
    ],
)
def test_the_version_to_update(monkeypatch, here, other, old):
    monkeypatch.setattr(paths, "app_version", lambda: here)
    got = client.differs({"version": other, "protocol": 1})
    assert (got and got["old"]) == old


# --- whose stage it is ---


def test_a_stage_of_the_gaming_pc_with_the_same_name_is_not_touched(there, project, game_pc, tmp_path, monkeypatch):
    own = tmp_path / "own" / "x" / "t" / "stage_ir" / "full"
    own.mkdir(parents=True)
    (own / "stage.json").write_text("{}")
    install.specs_dir(game_pc).mkdir(parents=True)
    spec = install.specs_dir(game_pc) / f"{ACR.lower()}.json"
    spec.write_text(json.dumps({"Id": ACR, "IrDir": str(own)}))
    install.container(ACR, install.mods_dir(tmp_path / "game")).touch()
    install.state_path(game_pc).parent.mkdir(parents=True)
    install.state_path(game_pc).write_text(json.dumps({"ids": [ACR]}))
    monkeypatch.setattr(there, "_ready", lambda wanted: None)  # refused there too, whatever the app looked at
    for job in (there.install_job(project, ["T"], print), there.uninstall_job(project, ["T"], print)):
        assert "taken by a project of the PC with the game" in run(job)["error"]
    row = there.states(project)["stages"]["T"]
    assert row["state"] == "none" and "PC with the game" in row["taken"]
    assert spec.is_file()


def test_the_stages_of_the_other_pc_go_along_to_another_work_folder(there, project, game_pc, tmp_path, monkeypatch):
    game, now = tmp_path / "game", {"work": game_pc}
    monkeypatch.setattr(install.folders, "work_dir", lambda: now["work"])
    run(there.install_job(project, ["T"], lambda line: None))
    (old,) = copies.listed(game_pc)
    for new in (tmp_path / "work2", game_pc):  # and back, over what was left there
        new.mkdir(exist_ok=True)
        assert install.moved.bring_along(now["work"], new, game) == [ACR]
        now["work"] = new
        assert copies.listed(new) == [old]
        spec = install.specs_dir(new) / f"{ACR.lower()}.json"
        assert status.spec_ir(ACR, new).is_relative_to(copies.root(new)) and install.kept_ir(spec, new)
        assert there.states(project)["stages"]["T"]["state"] == "installed"
        s = run(there.install_job(project, ["T"], lambda line: None))
        assert s["state"] == "done", s["error"]
    assert run(there.uninstall_job(project, ["T"], lambda line: None))["state"] == "done"
    assert not install.container(ACR, install.mods_dir(game)).exists()


def test_the_work_folder_stays_while_an_install_runs(there, project, game_pc, tmp_path):
    run(there.install_job(project, ["T"], lambda line: None))
    with WorkLock(game_pc), pytest.raises(RuntimeError, match="another install is running"):
        install.moved.bring_along(game_pc, tmp_path / "work2", tmp_path / "game")


def test_a_copy_goes_once_its_stages_are_out_of_the_game(there, project, game_pc):
    run(there.install_job(project, ["T"], lambda line: None))
    (c,) = copies.listed(game_pc)
    assert (c["project"], c["installed"]) == ("x", [ACR]) and c["bytes"] > 0
    with pytest.raises(RuntimeError, match="still in the game"):
        copies.delete(game_pc, c["app"], "x")
    api = Api()
    client.use(False)  # the window of the PC with the game: no other one
    assert api.uninstall_copy(c["app"], "x")["kind"] == "uninstall"
    api._install.wait(30)
    assert api.remote_delete_copy(c["app"], "x")["copies"] == []
    assert not copy_of(game_pc).exists()
    with pytest.raises(RuntimeError, match="no such copy"):
        copies.delete(game_pc, "..", "x")


# --- getting ready ---

PAKS = ("global.utoc", "pakchunk0-Windows.utoc", "other_P.utoc")


@pytest.fixture
def bare(game_pc, monkeypatch):
    """The PC with the game, its mappings and its base files not made yet. The jobs' commands make them."""
    game, legacy = install.folders.game_dir(), game_pc / needs.LEGACY_MARK
    for name in PAKS:
        (game / "acr/Content/Paks" / name).write_bytes(b"1")
    usmap = game_pc / "mappings" / "1.usmap"
    did = []

    def requirements():
        return [
            {"key": "usmap", "ok": usmap.is_file(), "title": "Mappings", "detail": "none", "fix": "mappings"},
            {"key": "legacy", "ok": legacy.is_file(), "title": "Host level", "detail": "", "fix": "extract"},
            {"key": "closed", "ok": not needs.game_running(), "title": "The game closed", "detail": ""},
        ]

    def steps(what, game, work, env):
        def mappings():
            did.append("mappings")
            usmap.parent.mkdir(exist_ok=True)
            usmap.write_text("")

        def extract():
            while (work / "hold").exists():
                time.sleep(0.02)
            did.append("extract")
            legacy.parent.mkdir(parents=True, exist_ok=True)
            legacy.write_text("")
            stamp(work, game)

        return [(None, what, {"mappings": mappings, "extract": extract}[what])]

    monkeypatch.setattr(needs, "requirements", requirements)
    monkeypatch.setattr(jobs, "_fix_steps", steps)
    return SimpleNamespace(work=game_pc, game=game, did=did)


def stamp(work, game):
    of = [f"{f.stem} {f.stat().st_size}" for f in (game / "acr/Content/Paks").glob("*.utoc") if f.name != PAKS[2]]
    (work / needs.LEGACY_STAMP).write_text(json.dumps({"vanilla": True, "containers": of}))


def looked(server, again=False):
    p = server_mod.Preparation(server.service, again)
    p.look()
    if server.service.job:
        server.service.job.wait(10)
    return p


def test_remote_mode_makes_what_is_missing_once(bare, server):
    assert looked(server).settled
    assert bare.did == ["mappings", "extract"]
    looked(server)
    assert bare.did == ["mappings", "extract"]
    looked(server, again=True)
    assert bare.did == ["mappings", "extract"] * 2


def test_a_game_update_has_its_base_files_made_again(bare, server):
    looked(server)
    (bare.game / "acr/Content/Paks" / PAKS[2]).write_bytes(b"another mod")
    assert needs.to_prepare(needs.requirements()) == []
    (bare.game / "acr/Content/Paks" / PAKS[1]).write_bytes(b"longer")
    assert needs.to_prepare(needs.requirements()) == ["extract"]
    looked(server)
    assert needs.to_prepare(needs.requirements()) == []
    (bare.work / needs.LEGACY_STAMP).unlink()  # an extraction stopped before its end
    assert needs.to_prepare(needs.requirements()) == ["extract"]


def test_it_waits_for_the_game_to_be_closed(bare, server, monkeypatch, capsys):
    monkeypatch.setattr(needs, "game_running", lambda: True)
    p = server_mod.Preparation(server.service)
    p.look()
    p.look()
    assert not p.settled and not bare.did and capsys.readouterr().out.count("close the game") == 1
    monkeypatch.setattr(needs, "game_running", lambda: False)
    p.look()
    server.service.job.wait(10)
    assert p.settled and bare.did == ["mappings", "extract"]


def test_what_it_cannot_make_is_said_with_how_to_give_it(server, monkeypatch, capsys):
    rows = [
        {"key": "pwsh", "ok": False, "title": "PowerShell 7", "detail": "not found", "command": "winget it"},
        {"key": "work", "ok": False, "title": "Work folder", "detail": "none", "settings": True},
        {"key": "usmap", "ok": False, "title": "Mappings", "detail": "none", "fix": "mappings"},
    ]
    monkeypatch.setattr(needs, "requirements", lambda: rows)
    assert server_mod.Preparation(server.service).look() is None
    out = capsys.readouterr().out
    assert "winget it" in out and "--work" in out and server.service.job is None


def test_the_app_sees_that_it_gets_ready(bare, there, server, project):
    (bare.work / "hold").write_text("")
    p = server_mod.Preparation(server.service)
    p.look()
    try:
        row = next(q for q in there.states(project)["requirements"] if not q["ok"])
        assert row["key"] == "preparing" and row["say"]["key"] == "install.req.preparing.wait"
        assert client.state(there._link) == "preparing"
        job = there.install_job(project, ["T"], lambda line: None).start()
        job.wait(10)
        assert job.state == "failed" and "getting ready" in job.snapshot()["error"]
    finally:
        (bare.work / "hold").unlink()
    server.service.job.wait(10)
    assert client.state(there._link) == "ok"
    assert all(q["ok"] for q in there.states(project)["requirements"])


def test_the_page_is_answered_while_whole_stage_irs_are_read(there, server):
    """The lock is held all that time: the PC would look off, and an install going on lost."""
    held, done = threading.Event(), threading.Event()

    def read():
        with server.service._lock:
            held.set()
            done.wait(30)

    reading = threading.Thread(target=read)
    reading.start()
    held.wait(10)
    try:
        assert client.state(there._link) == "ok"
        assert there._link.call("status", timeout=client.CONNECT_S) == {}
    finally:
        done.set()
        reading.join()


def test_an_install_makes_what_is_missing_first(bare, there, project):
    assert all(q["ok"] for q in there.states(project)["requirements"])  # nothing to do there by hand
    job = there.install_job(project, ["T"], lambda line: None).start()
    job.wait(20)
    assert job.state == "done", job.snapshot()["error"]
    assert bare.did == ["mappings", "extract"]
    names = [s["step"] for s in job.snapshot()["steps"]]
    assert names.index("mappings") < names.index("extract") < names.index("build")


# --- pairing ---


def test_a_wrong_key_does_not_pair(server):
    port = server.server_address[1]
    with pytest.raises(RuntimeError, match="the key is not the one"):
        client.pair(["127.0.0.1"], port, pairing.new_key())
    with pytest.raises(ValueError, match="8 letters"):
        client.pair(["127.0.0.1"], port, "1234")
    assert client.machine() is None and identity.paired() == {}


def test_the_remote_refuses_an_app_that_does_not_know_the_key(server):
    c = client._Connection("127.0.0.1", server.server_address[1], None)
    nonce = "a" * 32
    client._ask(c, "POST", "/pair", {"nonce": nonce})
    said = {"nonce": nonce, "proof": "0" * 64, "client": "b" * 32, "name": "PC"}
    for _ in range(2):  # and not twice for one nonce
        with pytest.raises(RuntimeError, match="not the one shown"):
            client._ask(c, "POST", "/pair", said)
    assert identity.paired() == {}


def test_the_key_is_never_sent(server, monkeypatch):
    key, said = server.pairer.key, []
    ask = client._ask
    monkeypatch.setattr(client, "_ask", lambda c, m, p, args, *a, **k: said.append(json.dumps(args)) or ask(c, m, p, args, *a, **k))  # fmt: skip
    client.pair(["127.0.0.1"], server.server_address[1], pairing.shown(key).lower())  # as typed: dashes, small letters
    assert said and not any(key in s for s in said)
    client.pair(["127.0.0.1"], server.server_address[1], key)  # good for the next app too


def test_the_key_and_the_pairing_are_there_at_the_next_start(there, server):
    port, key = server.server_address[1], server.pairer.key
    stop(server)
    again = start(port)
    try:
        assert again.pairer.key == key
        assert client.state(client.Link(client.machine())) == "ok"  # the app started again too: read from its file
    finally:
        stop(again)
    new = identity.Identity().pairing_key(new=True)
    assert new != key
    again = start(port)
    try:
        assert again.pairer.key == new
        assert client.state(client.Link(client.machine())) == "ok"  # paired still
        with pytest.raises(RuntimeError, match="the key is not the one"):
            client.pair(["127.0.0.1"], port, key)
    finally:
        stop(again)


def test_a_key_file_that_is_no_key_is_made_again():
    f = identity.folder() / "pairing-key"
    identity.write_private(f, b"\xff\xfe not a key")
    key = identity.Identity().pairing_key()
    assert pairing.typed(key) == key == identity.Identity().pairing_key()


def test_the_page_knows_whether_the_pc_answers(there, server, monkeypatch):
    api = Api()
    port = server.server_address[1]
    got = api.remote_state()
    assert got == {"name": there.machine.name, "where": f"127.0.0.1:{port}", "state": "ok"}
    stop(server)
    assert api.remote_state()["state"] == "down"
    again = start(port)
    try:
        assert api.remote_state()["state"] == "ok"
        monkeypatch.setattr(client, "differs", lambda hello: {"old": ""})
        assert api.remote_state()["state"] == "version"
    finally:
        stop(again)


def test_the_page_knows_that_the_pairing_is_gone(there):
    api = Api()
    (app,) = identity.paired()
    identity.unpair(app)
    assert api.remote_state()["state"] == "unpaired"
    client.use(False)
    assert api.remote_state() == {}  # this PC does step 8


def test_regenerating_the_key_goes_with_remote_mode(monkeypatch, capsys):
    from acr_map_generator import cli

    monkeypatch.setattr(sys, "argv", ["acr-map-generator", "--regenerate-pairing-key"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "goes with --remote" in capsys.readouterr().err
    seen = []
    monkeypatch.setattr(server_mod, "main", lambda port, new_key, refresh: seen.append((new_key, refresh)))
    for extra in ([], ["--regenerate-pairing-key"], ["--refresh-game-data"]):
        monkeypatch.setattr(sys, "argv", ["acr-map-generator", "--remote", *extra])
        cli.main()
    assert seen == [(False, False), (True, False), (False, True)]


def test_the_key_is_twice_four_letters_and_slow_to_try():
    key = pairing.new_key()
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", pairing.shown(key)) and pairing.typed(pairing.shown(key)) == key
    assert pairing._SCRYPT["n"] * pairing._SCRYPT["r"] * 128 >= 32 * 2**20  # what each try costs in memory


def test_a_proof_is_of_the_certificate_seen():
    a = pairing.proof("K" * 8, pairing.REMOTE, "one", "n", "m")
    assert a != pairing.proof("K" * 8, pairing.REMOTE, "two", "n", "m")  # a machine in between has another
    assert a != pairing.proof("K" * 8, pairing.APP, "one", "n", "m")  # and one side's is not the other's


def test_another_certificate_is_told_nothing(there, server, monkeypatch):
    port = server.server_address[1]
    stop(server)
    identity.Identity().pem.unlink()
    other = start(port)
    asked = []
    monkeypatch.setattr(server_mod._Handler, "do_GET", lambda self: asked.append(self.path))
    monkeypatch.setattr(server_mod._Handler, "do_POST", lambda self: asked.append(self.path))
    try:
        with pytest.raises(client.NoAnswer):
            there._link.call("status")
    finally:
        stop(other)
    assert asked == []


def test_an_app_no_longer_paired_is_refused(there, project):
    (app,) = identity.paired()
    identity.unpair(app)
    (q,) = there.states(project)["requirements"]
    assert not q["ok"] and q["say"]["key"] == "install.req.remote.unpaired"


@pytest.mark.parametrize("most", [server_mod.UNREAD_MOST, 0])
def test_an_app_unpaired_during_a_transfer_is_told_so(there, server, tmp_path, monkeypatch, most):
    """Refused while it sends: the answer arrives, or is asked for once the file is cut short."""
    monkeypatch.setattr(server_mod, "UNREAD_MOST", most)
    monkeypatch.setattr(client, "CALL_S", 3.0)  # the wait of a sender that nobody reads
    big = tmp_path / "big.bin"
    big.write_bytes(bytes(24 << 20))
    (app,) = identity.paired()
    identity.unpair(app)
    if not most:  # a small call has its answer whatever is read of a file
        call = client.Link.call
        monkeypatch.setattr(client.Link, "call", lambda *a, **k: monkeypatch.setattr(server_mod, "UNREAD_MOST", 4096) or call(*a, **k))  # fmt: skip
    with pytest.raises(client.NotPaired):
        there._link.send(big, "a" * 64, big.stat().st_size, lambda n: None)


def test_paired_again_in_another_window_step_8_goes_on(server, game_pc):
    port, key = server.server_address[1], server.pairer.key
    client.pair(["127.0.0.1"], port, key)
    api = Api()
    before = api._installer()
    assert api._installer() is before
    client.pair(["127.0.0.1"], port, key)  # the other window: the token of before is refused
    assert [q["ok"] for q in before.states(None)["requirements"]] == [False]
    assert all(q["ok"] for q in api._installer().states(None)["requirements"])


def test_a_pc_whose_address_changed_is_found_again(there, server, monkeypatch):
    from dataclasses import asdict, replace

    m = there.machine
    client._keep(machine=asdict(replace(m, port=1)))
    link = client.Link(client.machine())
    here = {"id": m.id, "name": m.name, "addresses": ["127.0.0.1"], "port": m.port, "version": ""}
    monkeypatch.setattr(discovery, "find", lambda seconds=2.0, ident=None: [here])
    assert link.call("game_running") == {"running": False}
    assert client.machine().port == m.port  # and kept


def test_the_files_of_the_pairing_are_the_users_only(there):
    for name in ("certificate.pem", "paired.json", "game_pc.json"):
        f = identity.folder() / name
        assert sys.platform == "win32" or f.stat().st_mode & 0o077 == 0, name
    assert there.machine.token not in (identity.folder() / "paired.json").read_text()


# --- what the PC with the game refuses ---


def test_nothing_is_done_for_an_app_not_paired(server, game_pc):
    port = server.server_address[1]
    for method, path in (("POST", "/call/states"), ("PUT", f"/file/{SHA_OF_NOTHING}")):
        for token in ("", "guess"):
            with pytest.raises(client.NotPaired):
                client._ask(client._Connection("127.0.0.1", port, None), method, path, {}, token)
    assert not copies.root(game_pc).exists()


@pytest.mark.parametrize(
    "rel",
    [
        "../x.acrmg", "/etc/passwd", "C:/x", "t/../../y", "t\\..\\x", "t/stage_ir/a/../../../../y", "t/stage_ir/a/b:c",
        "t/stage_ir/a/nul.txt", "t/stage_ir/a/b.", "t/stage_ir/a//b", "other.acrmg", "run.ps1", "t/run.ps1", "t/build/x",
        "t/stage_ir/x", "_local/x.ps1", "", "t/stage_ir/a/" + "b" * 200, None, 3,
    ],
)  # fmt: skip
def test_a_path_out_of_the_copy_is_refused(there, rel, game_pc):
    assert not files.allowed("x", rel)
    if isinstance(rel, str):
        with pytest.raises(RuntimeError, match="not a file of a project"):
            there._link.call("commit", project="x", files={rel: [0, SHA_OF_NOTHING]}, irs=[], stages=[])
    assert not copies.root(game_pc).exists() or not list(copies.root(game_pc).rglob("*.*"))


@pytest.mark.parametrize("project", ["..", "../x", "", "X", "con", "a/b", None])
def test_a_project_is_a_name(there, project):
    with pytest.raises(RuntimeError, match="not a"):
        there._link.call("compare", project=project, files={}, irs=[], stages=[])


def test_a_call_that_is_none_of_its_own_is_refused(there):
    for name in ("take", "__init__", "fix", "_start"):
        with pytest.raises(RuntimeError, match="not something remote mode does"):
            there._link.call(name)


def test_a_file_that_is_not_what_was_said_is_not_kept(there, tmp_path, game_pc):
    f = tmp_path / "f"
    f.write_text("not that")
    with pytest.raises(RuntimeError, match="did not arrive as it was sent"):
        there._link.send(f, SHA_OF_NOTHING, 8, lambda n: None)
    assert not [p for p in copies.root(game_pc).rglob("*") if p.is_file()]


# --- one install at a time ---


def test_the_window_and_remote_mode_do_not_install_at_once(there, project, game_pc):
    with WorkLock(game_pc):
        s = run(there.install_job(project, ["T"], lambda line: None))
        assert s["state"] == "failed" and "another install is running" in s["error"]
    assert run(there.install_job(project, ["T"], lambda line: None))["state"] == "done"
    with WorkLock(game_pc):  # let go once done
        pass


# --- the page's API ---


def test_the_page_installs_there_once_paired(server, project, game_pc, monkeypatch):
    api = Api()
    assert api.settings()["remote"] == {"on": False, "name": None, "where": ""}
    assert "remote" not in api.install_states()
    r = api.remote_pair(f"127.0.0.1:{server.server_address[1]}", None, server.pairer.key)
    assert r["remote"]["on"] and r["remote"]["name"]
    api._session = SimpleNamespace(
        location=project.location, stages=[SimpleNamespace(label="T", stage_id="x_t")], log=[], latitude=lambda: 44.5
    )
    assert api.install_states()["remote"] == {"name": r["remote"]["name"]}
    assert "another PC" in api.install_fix("extract")["error"]
    assert api.install(["T"])["kind"] == "install"
    assert "an install is running" in api.remote_use(False)["error"]
    api._install.wait(30)
    out = api.install_states()
    assert out["job"]["state"] == "done" and out["stages"]["T"]["state"] == "installed"
    assert api._session.log
    assert api.remote_use(False)["remote"]["on"] is False
    assert "remote" not in api.install_states()  # this PC again
    assert api.remote_forget()["remote"]["name"] is None
    assert identity.paired() == {}


def test_the_command_line_installs_there_too(server, project, game_pc, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "migrate_old_work", lambda: None)
    for name in ("install_job", "uninstall_job"):
        monkeypatch.setattr(install, name, lambda *a, **kw: pytest.fail("not on this PC"))

    def go(*args):
        monkeypatch.setattr(sys, "argv", ["acr-map-generator", *args])
        try:
            cli.main()
        except SystemExit as e:
            return e.code, capsys.readouterr().out
        return 0, capsys.readouterr().out

    m = client.pair(["127.0.0.1"], server.server_address[1], server.pairer.key)
    client.use(True)
    container = install.container(ACR, install.mods_dir(tmp_path / "game"))
    code, out = go("uninstall", "x_t")
    assert code == 1 and "not installed: x_t" in out
    code, out = go("install", "x_t")
    assert code == 0 and f"on {m.name}" in out and container.is_file(), out
    odd = stage_mod.project_dir("x") / "SS2" / "SS2.toml"  # a name that the other PC does not take
    odd.parent.mkdir()
    odd.write_text("", encoding="utf-8")
    code, out = go("install", "--all", "x")
    assert code == 0 and "left out: x_SS2" in out, out
    whole = Project(project.location, [*project.stages, ("odd", "x_SS2")])
    assert RemoteInstaller(m).states(whole)["stages"]["T"]["state"] == "installed"
    container.unlink()  # ~mods emptied by hand: still in the install's record
    stage_mod.location_file(stage_mod.project_dir("x")).write_text("[location", encoding="utf-8")
    monkeypatch.setattr(
        needs, "requirements", lambda: [{"key": "dotnet", "ok": False, "title": ".NET", "detail": "no"}]
    )
    state = game_pc / "acr/install/state.json"
    state.write_text(json.dumps({"ids": [ACR, "AcrMgXSS2"]}))  # SS2 was ss2 when it was installed
    code, out = go("uninstall", "--all", "x")
    assert code == 0 and "left out: x_SS2" in out and not install.read_state(game_pc)["ids"], out
    stop(server)
    code, out = go("uninstall", "x_t")
    assert code == 1 and "does not answer" in out


def test_the_projects_of_a_copy_are_apart(tmp_path, example_location):
    example_location()
    other = tmp_path / "copies"
    with stage_mod.projects_in(other):
        assert stage_mod.project_dirs() == [] and stage_mod.project_dir("x") == other / "x"
        assert not stage_mod.stage_exists("x_t")
        seen = []

        class J(Job):
            def _run(self):
                seen.append(stage_mod.project_dir("x"))

        J().start().wait(5)
    assert seen == [other / "x"]  # a job started inside has them too
    assert stage_mod.stage_exists("x_t")


def test_the_network_changing_does_not_stop_remote_mode(monkeypatch, capsys):
    turns = []

    class Announcer:
        def __init__(self, *a):
            turns.append(0)
            if len(turns) == 1:
                raise OSError("no adapter")

        def refresh(self):
            turns.append(1)
            if len(turns) == 5:
                raise KeyboardInterrupt
            if len(turns) == 3:
                raise OSError("no adapter")

        def close(self):
            pass

    made = start()
    monkeypatch.setattr(discovery, "Announcer", Announcer)
    monkeypatch.setattr(server_mod, "REFRESH_S", 0)
    monkeypatch.setattr(server_mod, "Server", lambda port, ident: made)
    server_mod.main()
    assert len(turns) == 5
    assert capsys.readouterr().out.count("no adapter") == 2


def test_a_file_being_read_is_replaced_a_moment_later(monkeypatch):
    replace, tries = identity.os.replace, []

    def busy(*a):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("in use")
        replace(*a)

    monkeypatch.setattr(identity.os, "replace", busy)
    monkeypatch.setattr(identity.time, "sleep", lambda s: None)
    f = identity.folder() / "paired.json"
    identity.write_private(f, b'{"a": {}}')
    assert identity.paired() == {"a": {}}

    def unreadable(*a, **k):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "read_text", unreadable)
    with pytest.raises(PermissionError):  # not "no app is paired"
        identity.paired()


def test_the_adapters_are_looked_at_again_when_an_address_changes(monkeypatch):
    import zeroconf

    did = []

    class Zeroconf:
        def __init__(self, **k):
            pass

        def __getattr__(self, name):
            return lambda *a: did.append(name)

    monkeypatch.setattr(zeroconf, "Zeroconf", Zeroconf)
    at = ["192.168.1.2"]
    monkeypatch.setattr(discovery, "addresses", lambda: list(at))
    a = discovery.Announcer("i" * 32, "PC", "1", 1)
    a.refresh()
    at[0] = "192.168.1.3"
    a.refresh()
    a.refresh()
    assert did == ["register_service", "update_interfaces", "update_service"]


def test_apps_paired_at_once_are_all_kept():
    ids = [identity.Identity() for _ in range(2)]  # as two processes: nothing shared but the files
    threads = [threading.Thread(target=ids[i % 2].pair, args=(f"{i}" * 32, f"PC {i}")) for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(identity.paired()) == 8


def test_hashes_are_kept_while_others_are_made(tmp_path):
    made = [tmp_path / f"{i}.bin" for i in range(600)]
    for f in made:
        f.write_bytes(f.name.encode())
    hashes, wrong = files.Hashes(tmp_path / "hashes.json"), []

    def make(part):
        try:
            for f in part:
                hashes.of(f)
                hashes.save()
        except Exception as e:  # noqa: BLE001 - any is the failure looked for
            wrong.append(e)

    threads = [threading.Thread(target=make, args=(made[i::4],)) for i in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert wrong == []
    assert len(json.loads((tmp_path / "hashes.json").read_text())) == 600


def test_a_removal_refused_leaves_the_running_install_its_files(there, project, game_pc):
    run(there.install_job(project, ["T"], lambda line: None))
    menu = install.menu_specs_dir(game_pc)
    before = {f.name: f.stat().st_mtime_ns for f in menu.iterdir()}
    assert before
    with WorkLock(game_pc), pytest.raises(RuntimeError, match="another install is running"):
        install.uninstall_job([ACR], log=print).start()
    assert {f.name: f.stat().st_mtime_ns for f in menu.iterdir()} == before


HOLDS = """
import subprocess, sys
from pathlib import Path
from acr_map_generator.install.work_lock import WorkLock
held = WorkLock(Path(sys.argv[1]))
held.acquire()
child = held.popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=sys.stdin)
print("started", flush=True)
"""


def test_the_script_that_writes_in_mods_keeps_the_work_folder_after_the_app(tmp_path):
    import subprocess

    app = subprocess.Popen(
        [sys.executable, "-c", HOLDS, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert app.stdout.readline().strip() == "started"
    app.wait(20)  # the app is gone, its script goes on: it ends with its stdin
    with pytest.raises(RuntimeError, match="another install is running"):
        WorkLock(tmp_path).acquire()
    app.stdin.close()
    app.stdout.close()
    wait_for(lambda: _free(tmp_path))


def _free(work: Path) -> bool:
    try:
        with WorkLock(work):
            return True
    except RuntimeError:
        return False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' job objects")
def test_the_builder_ends_with_the_app(tmp_path):
    import subprocess

    code = """
import subprocess, sys
from acr_map_generator.install import tied
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.DEVNULL)
tied.tie(child)
print(child.pid, flush=True)
"""
    pid = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30).stdout.strip()
    assert pid

    def gone():
        said = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return pid not in said

    wait_for(gone, 10)


def test_only_the_steps_that_can_stop_are_tied_to_the_app(monkeypatch, tmp_path):
    tied = []
    monkeypatch.setattr(jobs.tied, "tie", lambda proc: tied.append(1))
    for step, n in (("build", 1), ("install", 1), ("uninstall", 1), ("mappings", 1), ("spec", 2)):
        job = install.InstallJob("x", [(None, step, [sys.executable, "-c", ""])], env=dict(os.environ), cwd=tmp_path)
        assert run(job)["state"] == "done"
        assert len(tied) == n, step


def test_long_names_are_taken():
    from acr_map_generator.remote import service

    project, stage = "p" * 80, "s" * 80
    assert files.is_id(project) and files.is_id(stage)
    assert service._ids({"stages": [f"{project}_{stage}"]}, "stages")
    with pytest.raises(ValueError):
        service._ids({"stages": [f"{project}_{stage}s"]}, "stages")


def test_a_file_that_cannot_be_read_here_leaves_step_8_shown(there, project, monkeypatch):
    run(there.install_job(project, ["T"], lambda line: None))

    def gone(self, path):
        raise FileNotFoundError(f"{path.name} is gone")

    monkeypatch.setattr(files.Hashes, "of", gone)
    out = there.states(project)
    assert [q["key"] for q in out["requirements"] if not q["ok"]] == ["remote_files"]
    assert out["stages"]["T"]["state"] == "unknown"


def test_a_pairing_that_cannot_be_kept_leaves_the_key_good(server, monkeypatch):
    port, key, write = server.server_address[1], server.pairer.key, identity.write_private

    def full(*a):
        raise OSError("no space left")

    monkeypatch.setattr(identity, "write_private", full)
    with pytest.raises(RuntimeError, match="no space left"):
        client.pair(["127.0.0.1"], port, key)
    monkeypatch.setattr(identity, "write_private", write)
    assert client.pair(["127.0.0.1"], port, key).port == port


def test_an_announce_that_fails_leaves_nothing_open(monkeypatch):
    import zeroconf

    did = []

    class Zeroconf:
        def __init__(self, **k):
            pass

        def register_service(self, info):
            raise zeroconf.NonUniqueNameException

        def close(self):
            did.append("closed")

    monkeypatch.setattr(zeroconf, "Zeroconf", Zeroconf)
    with pytest.raises(zeroconf.NonUniqueNameException):
        discovery.Announcer("i" * 32, "PC", "1", 1)
    assert did == ["closed"]


def test_an_address_as_typed():
    assert client.parse(" 192.168.1.20 ") == ("192.168.1.20", 47600)
    assert client.parse("gaming-pc:5000") == ("gaming-pc", 5000)
    for bad in ("", "http://pc", "pc:x", "pc:99999", "a b"):
        with pytest.raises(ValueError):
            client.parse(bad)


def test_the_installer_here_and_there_have_the_same_calls():
    calls = {n for n in vars(Installer) if not n.startswith("_")}
    assert calls <= set(dir(RemoteInstaller))
    assert status.spec_ir("none", Path("nowhere")) is None


# --- the files of the game ---

T_ONE, T_TWO = sorted(TEXTURES)[:2]


@pytest.fixture
def textured(tmp_path, monkeypatch):
    """The game there has T_ONE and T_TWO, read from it when they are asked for (`build`: the game's); each PC keeps its
    own, the one with the game being the server's threads."""
    main = threading.current_thread()
    pc = SimpleNamespace(build="1", asked=0, app=tmp_path / "app-textures", game=tmp_path / "game-textures")

    def read(wanted, log=print):
        pc.asked += 1
        todo = game_textures.missing(wanted, pc.build)
        with game_textures.incoming() as tmp:
            new = {}
            for p in todo:
                new[p] = Path(tmp) / p.rsplit("/", 1)[-1], pc.build
                new[p][0].write_bytes(f"{p} {pc.build}".encode())
            game_textures.keep(new)
        return game_textures.Found(game_textures.kept(wanted))

    monkeypatch.setattr(game_textures, "folder", lambda: pc.app if threading.current_thread() is main else pc.game)
    monkeypatch.setattr(game_textures, "read", read)
    return pc


def test_the_ground_textures_come_from_the_other_pc_once(there, textured, monkeypatch):
    fetched = []
    fetch = client.Link.fetch
    monkeypatch.setattr(client.Link, "fetch", lambda self, sha, *a: (fetched.append(sha), fetch(self, sha, *a))[1])
    got = there.game_textures([T_ONE, T_TWO])
    assert got.why == "" and set(got.files) == {T_ONE, T_TWO}
    assert got.files[T_ONE].parent == textured.app
    assert got.files[T_ONE].read_bytes() == f"{T_ONE} 1".encode()
    there.game_textures([T_ONE, T_TWO])
    assert len(fetched) == 2
    textured.build = "2"
    assert there.game_textures([T_ONE]).files[T_ONE].read_bytes() == f"{T_ONE} 2".encode()


def test_a_reading_there_does_not_hold_up_the_rest(there, textured, monkeypatch):
    go, asked = threading.Event(), threading.Event()
    read = game_textures.read

    def slow(wanted, log=print):
        asked.set()
        assert go.wait(20)
        return read(wanted)

    monkeypatch.setattr(game_textures, "read", slow)
    view = threading.Thread(target=there.game_textures, args=([T_ONE],))
    view.start()
    try:
        assert asked.wait(10)
        t = time.monotonic()
        there._link.hello()  # as a job's progress and its Cancel do
        assert time.monotonic() - t < 5
    finally:
        go.set()
        view.join()


def test_the_textures_kept_are_shown_with_the_other_pc_off(there, server, textured):
    files_ = there.game_textures([T_ONE]).files
    stop(server)
    got = there.game_textures([T_ONE, T_TWO])
    assert got.files == files_ and got.why == "noAnswer"


def test_another_version_there_gives_no_texture(there, textured, monkeypatch):
    monkeypatch.setattr(remote_installer, "differs", lambda hello: True)
    assert there.game_textures([T_ONE]).why == "version" and textured.asked == 0


def test_a_texture_damaged_on_the_way_is_not_kept(there, textured, monkeypatch):
    there.game_textures([T_TWO])
    send = server_mod.shutil.copyfileobj
    monkeypatch.setattr(server_mod.shutil, "copyfileobj", lambda f, to, n: send(io.BytesIO(f.read()[::-1]), to, n))
    got = there.game_textures([T_ONE, T_TWO])
    assert got.why == "failed" and "damaged" in got.detail and set(got.files) == {T_TWO}


@pytest.mark.parametrize("batch", [1, 50])
def test_one_that_cannot_be_had_does_not_lose_the_others(there, textured, monkeypatch, batch):
    monkeypatch.setattr(game_textures, "BATCH", batch)
    fetch = client.Link.fetch

    def first_fails(self, sha, size, to):
        if sha == hashlib.sha256(f"{T_ONE} 1".encode()).hexdigest():
            raise RuntimeError("the texture came damaged: try again")
        fetch(self, sha, size, to)

    monkeypatch.setattr(client.Link, "fetch", first_fails)
    got = there.game_textures([T_ONE, T_TWO])
    assert set(got.files) == {T_TWO} and got.why == "failed" and "damaged" in got.detail


def test_what_was_read_there_before_the_connection_is_lost_is_kept(there, textured, monkeypatch):
    monkeypatch.setattr(game_textures, "BATCH", 1)
    call, asked = client.Link.call, []

    def lost(self, name, **kw):
        if name == "textures":
            asked.append(kw["wanted"])
            if len(asked) == 2:
                raise client.NoAnswer("lost")
        return call(self, name, **kw)

    monkeypatch.setattr(client.Link, "call", lost)
    got = there.game_textures([T_ONE, T_TWO])
    assert set(got.files) == {T_ONE} and got.why == "noAnswer"
    assert set(there.game_textures([T_ONE, T_TWO]).files) == {T_ONE, T_TWO}


def test_any_file_of_the_game_comes_from_the_other_pc(there, textured):
    wanted = ["/Game/Props/SM_Any", "/Game/Props/SM_Any.json", "acr/Content/Props/SM_Any.uasset"]
    got = there.game_textures(wanted)
    assert got.why == "" and [got.files[p].read_bytes() for p in wanted] == [f"{p} 1".encode() for p in wanted]
    assert [got.files[p].suffix for p in wanted[1:]] == [".json", ".raw"]


def test_a_model_is_a_model_here_too(there, textured):
    textured.build = f"1 {game_textures.MODEL_FORMAT}"
    got = there.game_textures(["/Game/Props/SM_Any"])
    assert got.files["/Game/Props/SM_Any"].suffix == ".model"


def test_a_file_larger_than_a_piece_comes_whole(there, server, textured, tmp_path):
    data = os.urandom((5 << 20) + 3)
    (tmp_path / "large").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    server.service.texture = lambda asked: tmp_path / "large" if asked == sha else None
    there._link.fetch(sha, len(data), tmp_path / "got")
    assert (tmp_path / "got").read_bytes() == data
    assert there._link.hello()["name"]  # the connection is still good


def test_a_file_that_cannot_be_written_here_is_not_a_pc_that_does_not_answer(there, textured, monkeypatch):
    class Full(io.FileIO):
        def write(self, data):
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(client, "open", lambda p, mode, buffering: Full(p, mode), raising=False)
    got = there.game_textures([T_ONE])
    assert got.why == "failed" and "No space left" in got.detail


def test_the_command_line_gets_what_is_kept_with_the_other_pc_off(there, server, textured, monkeypatch, capsys):
    there.game_textures([T_ONE])
    stop(server)
    monkeypatch.setattr(cli, "migrate_old_work", lambda: None)

    def run(*args, fails=True):
        monkeypatch.setattr("sys.argv", ["acr-map-generator", "game-files", *args])
        with pytest.raises(SystemExit) if fails else nullcontext():
            cli.main()
        return capsys.readouterr()

    assert run("extract", T_ONE, fails=False).out.startswith(f"{T_ONE}\t")
    got = run("extract", T_ONE, T_TWO)
    assert got.out.startswith(f"{T_ONE}\t") and f"not read: {T_TWO}" in got.err and "does not answer" in got.err
    assert "does not answer" in run("find", "sm_").err


def test_the_files_of_the_game_there_are_found(there, monkeypatch):
    found = game_textures.Names([["/Game/Props/SM_Any", 12]], 1)
    monkeypatch.setattr(game_textures, "find", lambda text: found if text == "sm_ any" else None)
    assert there.find_files("sm_ any") == found
    with pytest.raises(RuntimeError, match="text"):
        there.find_files("")


def test_nothing_but_the_files_of_the_game_can_be_asked_for(there, textured, tmp_path):
    there.game_textures([T_ONE])
    link = there._link
    got = link.call("textures", wanted=["../../secret", "C:/Windows/win.ini", "/Game/../../x", T_ONE])
    assert set(got["textures"]) == {T_ONE}  # what is none does not hold up the rest
    with pytest.raises((RuntimeError, ValueError)):
        link.call("textures", wanted="all")
    for sha in (SHA_OF_NOTHING, "../index.json", "index.json", "%2e%2e/index.json"):
        with pytest.raises(RuntimeError, match="404"):
            link.fetch(sha, 100, tmp_path / "got")
    assert not (tmp_path / "got").read_bytes()


def test_an_app_no_longer_paired_gets_no_texture(there, textured, tmp_path):
    there.game_textures([T_ONE])
    sha, size, _ = game_textures.entries([T_ONE])[T_ONE]
    (app,) = identity.paired()
    identity.unpair(app)
    with pytest.raises(client.NotPaired):
        there._link.fetch(sha, size, tmp_path / "got")
    assert there.game_textures([T_TWO]).why == "unpaired"
