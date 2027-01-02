"""Test play (install/play.py, install/gamewatch.py): the session chosen, the stage and its
variants found in the game, and the start with
its link in ~mods. No game, Steam, PowerShell or builder: what they would do is put in their place."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from acr_map_generator import install
from acr_map_generator.core import paths
from acr_map_generator.install import gamewatch, jobs, needs, play
from acr_map_generator.job import Cancelled

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "acr_map_generator" / "gui" / "web"
windows = pytest.mark.skipif(os.name != "nt", reason="the game is played on Windows only")


@pytest.fixture
def game(tmp_path, monkeypatch):
    """A game folder with ~mods and a work folder; the game closed, nothing missing."""
    root, work = tmp_path / "game", tmp_path / "work"
    for d in (install.mods_dir(root), install.dist_dir(work), install.specs_dir(work)):
        d.mkdir(parents=True)
    monkeypatch.setattr(install.folders, "game_dir", lambda: root)
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)
    monkeypatch.setattr(play.needs, "requirements", lambda: [])
    monkeypatch.setattr(gamewatch, "pids", lambda: [])
    return root


ACR = "AcrMgPerafortSS4"


def _put_in(tmp_path, weather: str | None = "Greece", listed: bool = True, variants: tuple = ()) -> Path:
    """The stage installed as ACR, with these variants besides the full stage; returns its spec's file."""
    ir = tmp_path / "projects" / "perafort" / "ss4" / "stage_ir" / "perafort_ss4"
    ir.mkdir(parents=True, exist_ok=True)
    ours = [{"name": v, "label": v.capitalize(), "file": f"variants/{v}/stage.json"} for v in variants]
    (ir / "stage.json").write_text(json.dumps({"variants": ours}), encoding="utf-8")
    work = tmp_path / "work"
    rows = [{"Row": f"{ACR}FullForward"}, *({"Row": f"{ACR}_{v}", "Ir": v} for v in variants)]
    spec = {"Id": ACR, "IrDir": str(ir), "Variants": rows}
    if weather:
        spec["Weather"] = weather
    f = install.specs_dir(work) / f"{ACR.lower()}.json"
    f.write_text(json.dumps(spec), encoding="utf-8")
    os.utime(f, (1000, 1000))
    container = install.container(ACR, install.mods_dir(tmp_path / "game"))
    container.write_bytes(b"")
    os.utime(container, (2000, 2000))
    state = install.state_path(work)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"ids": [ACR] if listed else []}), encoding="utf-8")
    return f


# --- the choice ---


def test_a_choice_that_is_not_known_goes_back_to_the_default():
    assert play.clean_choice(None) == play.DEFAULT
    c = play.clean_choice({"variant": 3, "car": "Tractor", "weather": "hail", "hour": "x", "wet": 7, "more": 1})
    assert c == {**play.DEFAULT, "wet": 1.0}
    assert play.clean_choice({"hour": float("nan")})["hour"] == play.DEFAULT["hour"]
    assert play.clean_choice({"hour": 24})["hour"] < 24


def test_the_choice_is_kept_per_project_and_the_variant_per_stage(tmp_path):
    a, b, moved = (tmp_path / n for n in ("a", "b", "moved"))
    mine = {"variant": "short", "car": "AudiQuattroGr4", "weather": "storm", "hour": 20.5, "wet": 0.4}
    assert play.write_choice(a, "a_ss1", mine) == mine
    assert play.read_choice(a, "a_ss1") == mine
    assert play.read_choice(a, "a_ss2") == {**mine, "variant": ""}
    play.write_choice(a, "a_ss2", {**mine, "variant": "reverse", "hour": 9})
    assert play.read_choice(a, "a_ss1") == {**mine, "hour": 9.0}
    assert play.read_choice(b, "a_ss1") == play.DEFAULT
    paths.moved_project(a, moved)
    assert play.read_choice(moved, "a_ss1")["variant"] == "short"
    assert play.read_choice(a, "a_ss1") == play.DEFAULT


def test_the_preferred_car_goes_before_a_projects_last(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    play.write_choice(a, "a_ss1", {"car": "AudiQuattroGr4", "weather": "storm"})
    assert play.preferred_car() is None
    other = next(c["id"] for c in play.cars() if c["id"] not in ("AudiQuattroGr4", play.DEFAULT["car"]))
    assert play.prefer_car(other) == other
    for project in (a, b, None):  # one never played, and none, too
        assert play.read_choice(project, "a_ss1")["car"] == other
    assert play.read_choice(a, "a_ss1")["weather"] == "storm"
    play.write_choice(a, "a_ss1", {"car": "AudiQuattroGr4"})  # another for once
    assert play.preferred_car() == play.read_choice(a, "a_ss1")["car"] == other
    with pytest.raises(ValueError, match="no such car"):
        play.prefer_car("Tractor")
    assert play.prefer_car(None) is None
    assert play.read_choice(a, "a_ss1")["car"] == "AudiQuattroGr4" and play.read_choice(b, "b_ss1") == play.DEFAULT
    paths.save_settings({**paths.load_settings(), play.PREFERRED: "Gone"})  # no longer in the game
    assert play.preferred_car() is None and play.read_choice(a, "a_ss1")["car"] == "AudiQuattroGr4"


def test_nothing_is_kept_without_a_project():
    assert play.write_choice(None, "a_ss1", {"weather": "storm"})["weather"] == "storm"
    assert play.read_choice(None, "a_ss1") == play.DEFAULT
    assert "play" not in paths.load_settings()


def test_snow_is_offered_where_the_region_has_it():
    assert not set(play.SNOW) & set(play.weathers("Greece"))
    assert set(play.SNOW) <= set(play.weathers("Wales"))
    assert play.weathers(None) == play.weathers("Wales")  # the template's
    assert play.weathers("a region of another version") == play.weathers("Wales")


def test_the_page_has_a_word_for_every_car_group_drive_and_weather():
    for lang in ("en", "es", "fr", "ko"):
        words = json.loads((WEB / "locales" / lang / "play.json").read_text(encoding="utf-8"))
        for c in play.CARS:
            assert f"play.group.{c['group']}" in words
            assert f"play.drive.{c['drive']}" in words
        assert all(f"play.weather.{w}" in words for w in play.WEATHERS)


def test_the_script_and_the_app_agree():
    script = (ROOT / "builder" / "scripts" / "play-session.ps1").read_text(encoding="utf-8")
    assert f"'{play.PAK}.utoc'" in script
    assert f"-in {', '.join(map(str, jobs.NOT_CHECKED))})" in script
    program = (ROOT / "builder" / "tools" / "acr-play" / "Program.cs").read_text(encoding="utf-8")
    assert all(f"return {code};" in program for code in jobs.NOT_CHECKED)
    page = (WEB / "play.js").read_text(encoding="utf-8")
    assert f"{list(jobs.NOT_CHECKED)}.includes(j.exit_code)" in page
    assert len({c["id"] for c in play.CARS}) == len(play.CARS) == 20


def _dotnet_builds_it() -> bool:
    """Whether this PC has a .NET SDK new enough for the builder's tools."""
    if not shutil.which("dotnet"):
        return False
    project = (ROOT / "builder" / "tools" / "acr-play" / "AcrPlay.csproj").read_text(encoding="utf-8")
    needed = int(re.search(r"<TargetFramework>net(\d+)", project).group(1))
    sdks = subprocess.run(["dotnet", "--list-sdks"], capture_output=True, text=True).stdout
    return any(int(v) >= needed for v in re.findall(r"^(\d+)\.", sdks, re.M))


@pytest.mark.skipif(not _dotnet_builds_it(), reason="needs the .NET SDK")
def test_a_name_ending_in_a_number_is_written_as_the_game_keeps_it(tmp_path):
    # AcrMgX_reverse_2 written whole is a row the game does not have: it crashed on the way to the service park
    kept = {
        "AcrMgXFullForward": ("AcrMgXFullForward", 0),
        "AcrMgX_reverse": ("AcrMgX_reverse", 0),
        "AcrMgX_reverse_2": ("AcrMgX_reverse", 3),
        "AcrMgX_0": ("AcrMgX", 1),
        "AcrMgX_02": ("AcrMgX_02", 0),
        "AcrMgX_v2": ("AcrMgX_v2", 0),
        "AcrMgX_2147483646": ("AcrMgX", 2147483647),
        "AcrMgX_99999999999": ("AcrMgX_99999999999", 0),
    }
    # built from a copy: the builder's own build folders stay as they are
    tools = tmp_path / "tools"
    for tool in ("acr-play", "acr-ref"):
        shutil.copytree(ROOT / "builder" / "tools" / tool, tools / tool, ignore=shutil.ignore_patterns("bin", "obj"))
    project, out = tools / "acr-play" / "AcrPlay.csproj", tmp_path / "bin"
    publish = ["dotnet", "publish", project, "-c", "Release", "--nologo", "-o"]
    built = subprocess.run([*publish, out], capture_output=True)
    assert built.returncode == 0, built.stdout.decode(errors="replace")
    assert (out / "acr-play.exe").is_file()
    assert not list(out.glob("*.dll"))  # one file: Smart App Control checks each DLL by itself (#573)
    run = [out / "acr-play.exe"]
    if sys.platform != "win32":  # the .exe is Windows': the same code as a .dll, which any .NET runs
        apart = tmp_path / "apart"
        built = subprocess.run([*publish, apart, "-p:PublishSingleFile=false"], capture_output=True)
        assert built.returncode == 0, built.stdout.decode(errors="replace")
        run = ["dotnet", apart / "acr-play.dll"]
    said = subprocess.run([*run, "names", *kept], capture_output=True, text=True, check=True)
    assert said.stdout.splitlines() == [f"{text} {number}" for text, number in kept.values()]


# --- the game's cars ---


def _row(make: str, name: str, year: int, hp: int, drive: str, of: str) -> dict:
    """A row of the game's car table as acr-ref exports it, what the app reads of it."""
    return {
        "Manufacturer": {"Table": "Manufacturers", "Row": make},
        "Name": {"Key": "x", "SourceString": name, "LocalizedString": name},
        "ModelYear": year,
        "Power": hp,
        "WheelDrive": {"Table": "WheelDrives", "Row": drive},
        "Class": {"Table": "CarsClasses", "Row": of},
    }


CLASS = {"historic": "H2", "wrc": "WR20Evo1", "rally2": "Rally4", "groupB": "S", "groupA": "A8_Evo3", "kitCar": "K11"}


def _table() -> dict:
    """The table of the game the known cars are from (CARS), in another order."""
    makes = {v: k for k, v in play.MAKES.items()}
    drives = {v: k for k, v in play.DRIVES.items()}
    return {
        c["id"]: _row(
            makes.get(c["make"], c["make"]), c["name"], c["year"], c["hp"], drives[c["drive"]], CLASS[c["group"]]
        )
        for c in reversed(play.CARS)
    }


def test_the_cars_of_the_game_known_come_out_as_they_are_written_here():
    assert play.cars_of(_table()) == play.CARS


def test_a_car_new_in_the_game_is_listed_whatever_is_not_known_of_it():
    rows = {**_table(), "New": _row("Lada", "Lada VFTS", 1983, 160, "Six", "Z1"), "Bad": {"Name": None}, "None": None}
    new = [c for c in play.cars_of(rows) if c["id"] not in {x["id"] for x in play.CARS}]
    assert new == [
        {"id": "New", "make": "Lada", "name": "VFTS", "year": 1983, "hp": 160, "drive": None, "group": None},
    ]


@pytest.fixture
def table(tmp_path, game, monkeypatch):
    """acr-ref in the work folder, put in its place: writes the table it is given and counts its calls."""
    tool = tmp_path / "work" / "bin" / "acr-ref" / "acr-ref.exe"
    tool.parent.mkdir(parents=True)
    tool.write_bytes(b"")
    t = {"rows": _table(), "build": "100", "calls": 0}

    def export(args, **kw):
        t["calls"] += 1
        if t["rows"] is None:
            raise subprocess.CalledProcessError(2, args)
        Path(args[args.index("--out") + 1]).write_text(json.dumps([{"Rows": t["rows"]}]), encoding="utf-8")

    monkeypatch.setattr(play, "run_text", export)
    monkeypatch.setattr(play.needs, "usmap", lambda g, w: (Path(f"{t['build']}.usmap") if t["build"] else None, True))
    return t


def test_the_cars_are_read_once_for_each_version_of_the_game(table):
    table["rows"]["New"] = _row("Lada", "VFTS", 1983, 160, "Rear", "B2")
    assert "New" not in {c["id"] for c in play.cars()}  # not read yet
    assert "New" in {c["id"] for c in play.read_cars()}
    assert play.read_cars() == play.cars() and table["calls"] == 1
    assert play.clean_choice({"car": "New"})["car"] == "New"
    table["build"] = "101"
    del table["rows"]["New"]
    assert play.read_cars() == play.CARS and table["calls"] == 2


@pytest.mark.parametrize("gone", ["table", "usmap", "tool", "kept"])
def test_cars_that_cannot_be_read_leave_those_there_are(tmp_path, table, gone):
    if gone == "table":
        table["rows"] = None
    elif gone == "usmap":  # after an update, until the mappings of the new version are made
        table["build"] = None
    elif gone == "tool":
        (tmp_path / "work" / "bin" / "acr-ref" / "acr-ref.exe").unlink()
    else:
        table["rows"] = None
        kept = tmp_path / "work" / "acr" / "play" / "cars.json"
        kept.parent.mkdir(parents=True)
        kept.write_text('{"game": "100", "cars": [{"id": "Half"}]}', encoding="utf-8")
    assert play.read_cars() == play.CARS


# --- the stage ---


def _installed(tmp_path):
    return play.installed(ACR, tmp_path / "work", tmp_path / "game")


def test_an_installed_stage_has_a_row_for_each_way_to_drive_it(tmp_path, game):
    _put_in(tmp_path, variants=("short", "reverse"))
    assert _installed(tmp_path) == {
        "id": ACR,
        "weather": "Greece",
        "variants": [
            {"name": "", "label": "", "row": f"{ACR}FullForward"},
            {"name": "short", "label": "Short", "row": f"{ACR}_short"},
            {"name": "reverse", "label": "Reverse", "row": f"{ACR}_reverse"},
        ],
    }


def test_a_variant_no_longer_in_the_stage_ir_is_shown_by_its_name(tmp_path, game):
    _put_in(tmp_path, variants=("short",))
    (tmp_path / "projects/perafort/ss4/stage_ir/perafort_ss4/stage.json").unlink()
    assert _installed(tmp_path)["variants"][1]["label"] == "short"


def test_a_spec_newer_than_the_game_s_stage_offers_the_full_stage_only(tmp_path, game):
    """An install that failed after the spec was written: its variants are not in the game yet."""
    os.utime(_put_in(tmp_path, variants=("short",)), (3000, 3000))
    assert [v["name"] for v in _installed(tmp_path)["variants"]] == [""]


@pytest.mark.parametrize("gone", ["not listed", "container", "spec", "broken"])
def test_a_stage_not_in_the_game_is_not_installed(tmp_path, game, gone):
    spec = _put_in(tmp_path, listed=gone != "not listed")
    if gone == "container":
        install.container(ACR, install.mods_dir(game)).unlink()
    elif gone == "spec":
        spec.unlink()
    elif gone == "broken":
        spec.write_text("{", encoding="utf-8")
    assert _installed(tmp_path) is None
    with pytest.raises(RuntimeError, match="not in the game"):
        play.offered(ACR)


def test_the_dialog_starts_from_the_last_choice_that_is_still_there(tmp_path, game):
    project = tmp_path / "projects" / "perafort"
    _put_in(tmp_path, variants=("short",))
    play.write_choice(project, "p_ss4", {"variant": "short", "weather": "storm"})
    o = play.options(project, "p_ss4", play.offered(ACR))
    assert (o["choice"]["variant"], o["choice"]["weather"]) == ("short", "storm")
    assert o["variants"] == [{"name": "", "label": ""}, {"name": "short", "label": "Short"}]
    assert "heavySnow" not in o["weathers"]
    _put_in(tmp_path)  # installed again without it
    play.write_choice(project, "p_ss4", {"variant": "short", "weather": "heavySnow"})
    o = play.options(project, "p_ss4", play.offered(ACR))
    assert (o["choice"]["variant"], o["choice"]["weather"]) == ("", "clear")


# --- the job ---


def _steps(monkeypatch):
    """The steps made: the script's arguments, and what the game was opened with."""
    seen = {}
    monkeypatch.setattr(
        jobs, "pwsh", lambda script, *args: seen.update(script=script, args=dict(zip(args[::2], args[1::2])))
    )
    monkeypatch.setattr(play, "open_game", lambda game, pak, log: seen.update(pak=pak))
    return seen


@windows
@pytest.mark.parametrize("variant, row", [("", f"{ACR}FullForward"), ("short", f"{ACR}_short")])
def test_a_session_is_prepared_with_what_was_chosen_then_opened(tmp_path, game, monkeypatch, variant, row):
    _put_in(tmp_path, variants=("reverse", "short"))
    seen = _steps(monkeypatch)
    choice = {"variant": variant, "car": "AlpineA110", "weather": "heavyRain", "hour": 20.5, "wet": 0.8}
    job = play.play_job("p_ss4", ACR, choice, print)
    prepare, open_it = (what for _, _, what in job.plan)
    prepare()
    a = seen["args"]
    assert (a["-Track"], a["-Car"], a["-Weather"]) == (row, "AlpineA110", "6")
    assert (a["-Hour"], a["-Wetness"], a["-Snow"]) == ("20.5000", "0.800", "0.000")
    out = Path(a["-Out"])
    out.mkdir(parents=True)
    (out / f"{play.PAK}.utoc").write_bytes(b"")
    open_it()
    assert seen["pak"] == out


@windows
@pytest.mark.parametrize("code", jobs.NOT_CHECKED)
def test_a_changed_game_is_opened_with_its_menus(tmp_path, game, monkeypatch, code):
    _put_in(tmp_path)
    seen, lines = _steps(monkeypatch), []
    monkeypatch.setattr(jobs, "pwsh", lambda *a: [sys.executable, "-c", f"import sys; sys.exit({code})"])
    job = play.play_job("p_ss4", ACR, {}, lines.append).start()
    job.wait(30)
    snap = job.snapshot()
    assert (snap["state"], snap["exit_code"], seen["pak"]) == ("done", code, None)
    assert any("opened with its menus" in ln for ln in lines)


@windows
def test_snow_lies_on_the_road_instead_of_water(tmp_path, game, monkeypatch):
    _put_in(tmp_path, weather=None)
    seen = _steps(monkeypatch)
    play.play_job("p_ss4", ACR, {"weather": "heavySnow", "wet": 0.6}, print).plan[0][2]()
    assert (seen["args"]["-Wetness"], seen["args"]["-Snow"]) == ("0.000", "0.600")


@windows
def test_what_the_installed_stage_does_not_have_is_refused(tmp_path, game):
    _put_in(tmp_path)
    with pytest.raises(RuntimeError, match="Greece"):
        play.play_job("p_ss4", ACR, {"weather": "blizzard"}, print)
    with pytest.raises(RuntimeError, match="variant short"):
        play.play_job("p_ss4", ACR, {"variant": "short"}, print)


@windows
def test_no_second_game(tmp_path, game, monkeypatch):
    _put_in(tmp_path)
    monkeypatch.setattr(gamewatch, "pids", lambda: [7])
    with pytest.raises(RuntimeError, match="close it first"):
        play.play_job("p_ss4", ACR, {}, print)


@windows
def test_what_is_missing_or_not_installed_is_said_before_the_start(tmp_path, game, monkeypatch):
    with pytest.raises(RuntimeError, match="not in the game"):
        play.play_job("p_ss4", ACR, {}, print)
    reqs = [
        {"key": "blender", "title": "Blender", "ok": False, "detail": "not found"},  # an install's, not a session's
        {"key": "dotnet", "title": ".NET SDK", "ok": False, "detail": "not found"},
    ]
    assert [r["key"] for r in play.missing(reqs)] == ["dotnet"]
    monkeypatch.setattr(play.needs, "requirements", lambda: reqs)
    _put_in(tmp_path)
    with pytest.raises(RuntimeError, match="NET SDK"):
        play.play_job("p_ss4", ACR, {}, print)


# --- the link in ~mods ---


@pytest.fixture
def pak(tmp_path):
    d = tmp_path / "work" / "acr" / "play" / "sessions" / "1"
    d.mkdir(parents=True)
    for ext in ("pak", "ucas", "utoc"):
        (d / f"{play.PAK}.{ext}").write_bytes(b"x")
    return d


@windows
def test_the_link_is_there_while_the_game_opens_and_gone_after(game, pak, monkeypatch):
    link, seen = install.mods_dir(game) / play.LINK, []
    monkeypatch.setattr(play, "launch", lambda: seen.append((link / f"{play.PAK}.utoc").is_file()))
    monkeypatch.setattr(gamewatch, "held_by_game", lambda f: bool(seen))
    play.open_game(game, pak, print)
    assert seen == [True]
    assert not os.path.lexists(link)
    assert len(list(pak.iterdir())) == 3  # what it led to stays


@windows
@pytest.mark.parametrize("ends", ["no steam", "not opened", "cancelled"])
def test_the_link_is_gone_when_the_game_does_not_open(game, pak, monkeypatch, ends):
    def launch():
        if ends == "no steam":
            raise RuntimeError("Steam was not found")

    def cancelled():
        if ends == "cancelled":
            raise Cancelled()

    monkeypatch.setattr(play, "launch", launch)
    monkeypatch.setattr(play, "check_cancelled", cancelled)
    monkeypatch.setattr(play, "OPEN_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gamewatch, "held_by_game", lambda f: False)
    with pytest.raises((RuntimeError, Cancelled)):
        play.open_game(game, pak, print)
    assert list(install.mods_dir(game).iterdir()) == []
    assert len(list(pak.iterdir())) == 3


@windows
def test_another_window_of_the_app_may_take_the_link_out_first(game, pak, monkeypatch):
    monkeypatch.setattr(play, "launch", lambda: None)
    monkeypatch.setattr(gamewatch, "held_by_game", lambda f: play.clean(game) or True)
    play.open_game(game, pak, print)
    assert list(install.mods_dir(game).iterdir()) == []


@windows
def test_a_link_left_behind_is_taken_out_and_nothing_else(game, pak):
    import _winapi

    mods = install.mods_dir(game)
    (mods / "zz_acrmg_s_perafortss4_P.utoc").write_bytes(b"")
    assert play.clean() is False
    _winapi.CreateJunction(str(pak), str(mods / play.LINK))
    assert play.clean() is True
    assert [f.name for f in mods.iterdir()] == ["zz_acrmg_s_perafortss4_P.utoc"]
    assert len(list(pak.iterdir())) == 3


def test_a_folder_of_that_name_with_files_in_it_is_not_deleted(game):
    d = install.mods_dir(game) / play.LINK
    d.mkdir()
    (d / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(OSError):
        play.clean()
    assert (d / "mine.txt").is_file()


# --- the game's process ---


@windows
def test_who_holds_a_file_open(tmp_path, monkeypatch):
    f = tmp_path / "a.pak"
    f.write_bytes(b"x")
    monkeypatch.setattr(gamewatch, "pids", lambda: [os.getpid()])
    assert gamewatch.held_by_game(f) is False
    with f.open("rb"):
        assert gamewatch.held_by_game(f) is True
        monkeypatch.setattr(gamewatch, "pids", lambda: [])
        assert gamewatch.held_by_game(f) is False
    assert gamewatch.held_by_game(tmp_path / "none") is False


@pytest.mark.parametrize("running", [[], [7]])
def test_install_and_test_play_see_the_same_game(monkeypatch, running):
    monkeypatch.setattr(gamewatch, "pids", lambda: running)
    assert needs.game_running() is bool(running)
