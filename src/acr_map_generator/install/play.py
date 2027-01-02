"""Test play (8 · Install): the game opened straight at the service park of an installed stage, or of one of its variants,
with the car, weather and start time chosen in the app, without its logos and menus.

The builder makes a small pak of that one session (builder/scripts/play-session.ps1; how it works:
builder/docs/play-session.md). It must not stay in the game: the next start from Steam has to be the normal one. So it is
kept in the work folder, linked into ~mods (a junction) as the game is started, and the link is taken away as soon as the
game holds the pak open, about two seconds later; the game goes on reading it. A link left behind (the app ended in those
seconds) is taken away when the app starts and ends, and before the next session (clean).

The session is offline: no time is uploaded. The game is started through Steam, as its own shortcut does."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path

from .. import weather
from ..core import paths
from ..core.files import run_text, write_atomic
from ..job import check_cancelled
from . import folders, gamewatch, jobs, needs, status

APP_ID = 3917090  # Assetto Corsa Rally on Steam
LINK = f"{folders.PREFIX}_play"  # the junction in ~mods; the install scripts leave the prefix's folders alone
PAK = f"{LINK}_9_P"
OPEN_TIMEOUT_S = 120  # Steam may have to start first
# What the builder needs to make a session's pak (needs.requirements' keys; the Windows package has no rows for the tools):
# less than for an install
NEEDS = ("game", "pwsh", "dotnet", "work", "retoc")

# The game's cars as its table has them (game 1.0, DT_Cars): row, make, name, year, hp, driven wheels, and the group the
# page lists them by. Shown until the installed game's own are read (read_cars), and when they cannot be.
CARS = [
    dict(zip(("id", "make", "name", "year", "hp", "drive", "group"), c))
    for c in (
        ("AlfaRomeoGTA1300", "Alfa Romeo", "GTA 1300 Junior", 1972, 163, "rear", "historic"),
        ("AlpineA110", "Alpine", "A110 1.8", 1973, 185, "rear", "historic"),
        ("AudiQuattroGr4", "Audi", "Quattro Gr.4", 1981, 320, "four", "historic"),
        ("CitroenXsaraWRC", "Citroën", "Xsara WRC", 2003, 310, "four", "wrc"),
        ("Fiat124Abarth", "Fiat", "124 Abarth Rally 16V", 1974, 200, "rear", "historic"),
        ("Fiat131Abarth", "Fiat", "131 Abarth", 1976, 245, "rear", "historic"),
        ("HyundaiI20NRally2", "Hyundai", "i20 Rally2", 2021, 290, "four", "rally2"),
        ("LanciaFulviaHF", "Lancia", "Fulvia Coupé HF", 1970, 165, "front", "historic"),
        ("LanciaStratosHF", "Lancia", "Stratos HF", 1976, 250, "rear", "historic"),
        ("LanciaRally037Evo2", "Lancia", "Rally 037 Evoluzione 2", 1984, 325, "rear", "groupB"),
        ("LanciaDeltaS4", "Lancia", "Delta S4", 1986, 450, "four", "groupB"),
        ("LanciaDeltaIntegraleEvo", "Lancia", "Delta Integrale Evoluzione", 1992, 365, "four", "groupA"),
        ("LanciaDeltaS4Evo2", "Lancia", "Delta S4 Evo2 Italtecnica", 2021, 700, "four", "groupB"),
        ("MiniCooperS1275", "Mini", "Cooper S", 1964, 115, "front", "historic"),
        ("Peugeot306IIMaxiKitCar", "Peugeot", "306 II Maxi", 1997, 300, "front", "kitCar"),
        ("Peugeot206", "Peugeot", "206 WRC", 1999, 300, "four", "wrc"),
        ("Peugeot208Rally4", "Peugeot", "208 Rally4", 2020, 208, "front", "rally2"),
        ("SkodaFabiaRSRally2", "Škoda", "Fabia RS Rally2", 2022, 289, "four", "rally2"),
        ("SubaruImprezaS3", "Subaru", "Impreza S3", 1993, 300, "four", "groupA"),
        ("VWPoloGTIR5", "Volkswagen", "Polo GTI R5", 2018, 272, "four", "rally2"),
    )
]
CARS_TABLE = "/Game/Data/Database/Main/CarSelection/DT_Cars"
MAKES = {"AlfaRomeo": "Alfa Romeo", "Citroen": "Citroën", "Skoda": "Škoda"}  # the table has the makes' row names
DRIVES = {"Rear": "rear", "Front": "front", "Four": "four"}
# the game's car classes put together; a car of another class has no group: it is listed with them all
GROUPS = (
    (r"H\d", "historic"),
    (r"WR\d", "wrc"),
    (r"Rally\d", "rally2"),
    (r"B\d|S$", "groupB"),
    (r"A\d", "groupA"),
    (r"K\d", "kitCar"),
)
# The game's weather types (EWeatherType), by the names the page has for them
WEATHERS = {
    "clear": 0,
    "lightClouds": 1,
    "heavyClouds": 2,
    "lightFog": 3,
    "heavyFog": 4,
    "lightRain": 5,
    "heavyRain": 6,
    "storm": 7,
    "lightSnow": 8,
    "heavySnow": 9,
    "blizzard": 10,
}
SNOW = ("lightSnow", "heavySnow", "blizzard")
PREFERRED = "play_car"  # settings.json: the car every project's Test play starts with; not set: the project's last one
DEFAULT = {"variant": "", "car": "AlpineA110", "weather": "clear", "hour": 10.0, "wet": 0.0}


def weathers(region: str | None) -> list[str]:
    """The weather types a stage of this game region can have. The game replaces one the region does not have (snow at a
    Mediterranean stage became light fog), so it is not offered."""
    snows = weather.REGIONS.get(region or weather.TEMPLATE, weather.REGIONS[weather.TEMPLATE])["snow"] > 0
    return [w for w in WEATHERS if snows or w not in SNOW]


# --- the cars, read from the installed game ---


def _cars_file() -> Path | None:
    work = folders.work_dir()
    return work / "acr" / "play" / "cars.json" if work else None


def _kept_cars() -> dict:
    """The cars read last, {"game": the build they are of, "cars": [...]}; empty when none were."""
    f = _cars_file()
    try:
        kept = json.loads(f.read_text(encoding="utf-8")) if f else {}
        return kept if all(set(CARS[0]) <= set(c) for c in kept["cars"]) and kept["cars"] else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def cars() -> list[dict]:
    """The game's cars: those read from it last, else the ones known (CARS)."""
    return _kept_cars().get("cars") or CARS


def cars_of(rows: dict) -> list[dict]:
    """The cars of the game's table (DT_Cars' rows as acr-ref exports them), by make and year. One without a name is left
    out; a make, class or drive that is not known yet does not stop the others."""
    out = []
    for row, r in rows.items():
        try:
            make = r["Manufacturer"]["Row"]
            name = (r["Name"].get("LocalizedString") or r["Name"].get("SourceString") or "").strip()
            year, hp = int(r["ModelYear"]), int(r["Power"])
            drive, of = (r.get("WheelDrive") or {}).get("Row"), str((r.get("Class") or {}).get("Row"))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not name:
            continue
        make = MAKES.get(make, make)
        group = next((g for pattern, g in GROUPS if re.match(pattern, of)), None)
        name = name.removeprefix(f"{make} ")  # "Mini Cooper S", of Mini
        out.append(dict(zip(CARS[0], (row, make, name, year, hp, DRIVES.get(drive), group))))

    def plain(s: str) -> str:
        return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().casefold()

    return sorted(out, key=lambda c: (plain(c["make"]), c["year"], c["name"]))


def read_cars() -> list[dict]:
    """The installed game's cars, read from its table with acr-ref and kept until the game's build changes. It needs what
    installing a stage leaves in the work folder (acr-ref, the usmap of this build): without them, or when the table cannot
    be read, the cars there are (cars). A few seconds the first time: asked for apart from play_states."""
    game, work = folders.game_dir(), folders.work_dir()
    tool = work / "bin" / "acr-ref" / "acr-ref.exe" if work else None
    if game is None or not tool or not tool.is_file():
        return cars()
    usmap, _ = needs.usmap(game, work)
    if usmap is None or _kept_cars().get("game") == usmap.stem:
        return cars()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "cars.json"
        args = [str(tool), "export", CARS_TABLE, "--game", str(game), "--usmap", str(usmap), "--out", str(out)]
        try:
            run_text(args, timeout=60, check=True, creationflags=needs.NO_WINDOW)
            rows = json.loads(out.read_text(encoding="utf-8-sig"))[0]["Rows"]
        except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError):
            return cars()
    found = cars_of(rows) if isinstance(rows, dict) else []
    if found:
        _cars_file().parent.mkdir(parents=True, exist_ok=True)
        write_atomic(_cars_file(), json.dumps({"game": usmap.stem, "cars": found}, indent=1, ensure_ascii=False))
    return cars()


# --- the session chosen, kept per project in the app's settings ---


def clean_choice(choice: dict | None, among: list[dict] | None = None) -> dict:
    """A choice as kept: variant (its name, "" the full stage), known car and weather, hour 0-24, wet (how wet the road is
    at the start, or how much snow lies on it when it snows) 0-1; the default for what is not. among: the game's cars,
    when it is on another PC (here and below)."""
    c = {**DEFAULT, **{k: v for k, v in (choice or {}).items() if k in DEFAULT}}

    def number(key: str, top: float) -> float:
        try:
            v = float(c[key])
        except (TypeError, ValueError):
            return DEFAULT[key]
        return min(max(v, 0.0), top) if v == v else DEFAULT[key]

    return {
        "variant": c["variant"] if isinstance(c["variant"], str) else "",
        "car": c["car"] if c["car"] in _ids(among) else DEFAULT["car"],
        "weather": c["weather"] if c["weather"] in WEATHERS else DEFAULT["weather"],
        "hour": number("hour", 23.99),
        "wet": number("wet", 1.0),
    }


def _ids(among: list[dict] | None) -> set[str]:
    return {x["id"] for x in (cars() if among is None else among)}


def preferred_car(among: list[dict] | None = None) -> str | None:
    """The car kept as the preferred one; None without one, or when the game does not have it."""
    car = paths.load_settings().get(PREFERRED)
    return car if car in _ids(among) else None


def prefer_car(car: str | None, among: list[dict] | None = None) -> str | None:
    """Keep a car as the preferred one, for every project (None: none any more)."""
    if car is not None and car not in _ids(among):
        raise ValueError(f"no such car in the game: {car}")
    s = paths.load_settings()
    s.pop(PREFERRED, None)
    if car:
        s[PREFERRED] = car
    paths.save_settings(s)
    return preferred_car(among)


def read_choice(project: Path | None, stage_id: str, among: list[dict] | None = None) -> dict:
    """The choice made last: the car, weather, time and road of the project's, the variant of this stage's. The
    preferred car, when there is one, goes before the project's last."""
    s = paths.load_settings()
    kept = s.get("play", {}).get(str(Path(project).resolve()), {}) if project else {}
    if car := preferred_car(among):
        kept = {**kept, "car": car}
    return clean_choice({**kept, "variant": (kept.get("variants") or {}).get(stage_id, "")}, among)


def write_choice(project: Path | None, stage_id: str, choice: dict, among: list[dict] | None = None) -> dict:
    """Keep the choice (without a project, a route file not saved as one yet, nothing is kept)."""
    choice = clean_choice(choice, among)
    if project:
        s = paths.load_settings()
        every = s.setdefault("play", {})
        key = str(Path(project).resolve())
        variants = {**(every.get(key, {}).get("variants") or {}), stage_id: choice["variant"]}
        every[key] = {**{k: v for k, v in choice.items() if k != "variant"}, "variants": variants}
        paths.save_settings(s)
    return choice


# --- the stage ---


def installed(acr: str, work: Path | None, game: Path | None) -> dict | None:
    """The stage as it is in the game, by its ACR id: {id, weather, variants}; None when it is not in.
    weather: the game region its weather comes from. variants: the ways to drive it, [{name, label, row}], the full
    stage first (name and label ""), each with its DT_TracksVariants row: the game opens a session by that row. Those of
    the spec it was installed from, so one added since is not among them."""
    if work is None or game is None or acr not in set(status.read_state(work).get("ids") or []):
        return None
    container, spec_file = (
        folders.container(acr, folders.mods_dir(game)),
        folders.specs_dir(work) / f"{acr.lower()}.json",
    )
    try:
        at = container.stat().st_mtime
        spec = json.loads(spec_file.read_text(encoding="utf-8-sig"))
        rows = [(v.get("Ir") or "", v["Row"]) for v in spec["Variants"]]
        if spec_file.stat().st_mtime > at:  # built again and not put in: its variants may not be the installed ones
            rows = rows[:1]
        labels = _labels(Path(spec["IrDir"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not rows:
        return None
    variants = [{"name": n, "label": labels.get(n, n), "row": row} for n, row in rows]
    return {"id": acr, "weather": spec.get("Weather") or weather.TEMPLATE, "variants": variants}


def _labels(ir: Path) -> dict[str, str]:
    """The variants' names as the app shows them, from the Stage IR (export/variants.py)."""
    try:
        doc = json.loads((ir / "stage.json").read_text(encoding="utf-8"))
        return {v["name"]: v.get("label") or v["name"] for v in doc.get("variants") or []}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def missing(reqs: list[dict]) -> list[dict]:
    """Of the builder's requirements, those a session needs and are not there."""
    return [r for r in reqs if r["key"] in NEEDS and not r["ok"]]


def offered(acr: str) -> dict:
    """What the game has to play an installed stage with: its variants, the cars, the weather types of its region."""
    stage = installed(acr, folders.work_dir(), folders.game_dir())
    if stage is None:
        raise RuntimeError("the stage is not in the game: install it first")
    return {
        "variants": [{k: v[k] for k in ("name", "label")} for v in stage["variants"]],
        "cars": cars(),
        "weathers": weathers(stage["weather"]),
    }


def options(project: Path | None, stage_id: str, has: dict) -> dict:
    """What the Test play dialog shows: what the game has (offered), and the choice made last, with what is not there any
    more (a variant, a weather) back to the default."""
    choice = read_choice(project, stage_id, has["cars"])
    if choice["weather"] not in has["weathers"]:
        choice["weather"] = DEFAULT["weather"]
    if choice["variant"] not in {v["name"] for v in has["variants"]}:
        choice["variant"] = ""
    return {**has, "preferred": preferred_car(has["cars"]), "snow": list(SNOW), "choice": choice}


# --- the start ---


def sessions_dir(work: Path) -> Path:
    return work / "acr" / "play" / "sessions"


def clean(game: Path | None = None) -> bool:
    """Take the link out of ~mods when one was left there; True when there was one. Only the link: what it leads to stays
    (os.rmdir takes a junction or an empty folder, never files)."""
    game = game or folders.game_dir()
    link = folders.mods_dir(game) / LINK if game else None
    if link is None or not os.path.lexists(link):
        return False
    os.rmdir(link)
    return True


def clean_left() -> None:
    """clean, as the app or remote mode starts and ends: the game started from Steam would go straight to a session left
    there. Never stops the program."""
    try:
        if clean():
            print("Test play: a session left in the game's mods folder was taken out")
    except Exception as e:  # noqa: BLE001 - no game, a folder that cannot be read
        print(f"Test play: the game's mods folder was not checked ({e})")


def _drop_old(folder: Path) -> None:
    """The paks of earlier sessions, those no game holds open any more."""
    for old in folder.glob("*"):
        shutil.rmtree(old, ignore_errors=True)


def steam_exe() -> Path | None:
    """Steam's own program, as it says in the registry."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            exe = Path(winreg.QueryValueEx(k, "SteamExe")[0])
    except (ImportError, OSError):
        return None
    return exe if exe.is_file() else None


def launch() -> None:
    """Start the game through Steam, as its library does."""
    exe = steam_exe()
    if exe is None:
        raise RuntimeError("Steam was not found: the game is started through it")
    subprocess.Popen([str(exe), "-applaunch", str(APP_ID)], stdin=subprocess.DEVNULL, close_fds=True)


def _wait(done: Callable[[], bool], what: str) -> float:
    """Seconds until done(); RuntimeError after OPEN_TIMEOUT_S, Cancelled when the job is cancelled."""
    t0 = time.monotonic()
    while not done():
        check_cancelled()
        if time.monotonic() - t0 > OPEN_TIMEOUT_S:
            raise RuntimeError(f"{what} in {OPEN_TIMEOUT_S} s: look at Steam's window, it may be asking for something")
        time.sleep(0.05)
    return time.monotonic() - t0


def open_game(game: Path, pak: Path | None, log: Callable[[str], None]) -> None:
    """Start the game: with the session's pak (its folder) linked into ~mods until the game holds it, or as always."""
    clean(game)
    if pak is None:
        launch()
        _wait(lambda: gamewatch.pids() != [], "the game did not open")
        return
    import _winapi

    link = folders.mods_dir(game) / LINK
    held = [pak / f"{PAK}.pak", pak / f"{PAK}.ucas"]  # what the game keeps open; the .utoc is read and closed
    _winapi.CreateJunction(str(pak), str(link))
    try:
        launch()
        took = _wait(lambda: all(gamewatch.held_by_game(f) for f in held), "the game did not open")
    finally:
        clean(game)  # gone already when another window of the app has just started
    log(f"  the game has the session after {took:.1f} s; its link in ~mods is gone again")


def _refuse_open() -> None:
    if gamewatch.pids():
        raise RuntimeError("Assetto Corsa Rally is running: close it first")


def _ready() -> Path:
    if os.name != "nt":
        raise RuntimeError("the game is played on Windows only")
    game = folders.game_dir()
    if game is None:
        raise RuntimeError("Assetto Corsa Rally not found: choose its folder in Settings")
    _refuse_open()
    return game


def play_job(stage_id: str, acr: str, choice: dict, log: Callable[[str], None]) -> jobs.InstallJob:
    """The session's pak made, then the game opened with it. When the game's files are not the ones the session was
    checked with, after a game update, no pak is made: the job's exit_code says so (jobs.NOT_CHECKED) and the game is
    opened as always, with its menus."""
    game, work = _ready(), folders.require_work()
    lacking = missing(needs.requirements())
    if lacking:
        raise RuntimeError(f"{lacking[0]['title']}: {lacking[0]['detail']}")
    choice = clean_choice(choice)
    stage = installed(acr, work, game)
    if stage is None:
        raise RuntimeError("the stage is not in the game: install it first")
    row = next((v["row"] for v in stage["variants"] if v["name"] == choice["variant"]), None)
    if row is None:
        raise RuntimeError(f"the variant {choice['variant']} is not in the game: install the stage again")
    if choice["weather"] not in weathers(stage["weather"]):
        raise RuntimeError(f"the weather of {stage['weather']}'s stages has no {choice['weather']}")
    out = sessions_dir(work) / f"{time.time_ns()}"

    def prepare() -> list[str]:
        _drop_old(sessions_dir(work))
        snow = choice["weather"] in SNOW
        return jobs.pwsh(
            "scripts/play-session.ps1",
            *("-Track", row, "-Car", choice["car"], "-Weather", str(WEATHERS[choice["weather"]])),
            *("-Hour", f"{choice['hour']:.4f}", "-Wetness", f"{0 if snow else choice['wet']:.3f}"),
            *("-Snow", f"{choice['wet'] if snow else 0:.3f}", "-Out", str(out)),
        )

    def open_it() -> None:
        pak = out if (out / f"{PAK}.utoc").is_file() else None
        if pak is None:
            log("  the game has changed since the direct entry was checked: opened with its menus")
        _refuse_open()
        open_game(game, pak, log)

    steps = [(stage_id, "prepare", prepare), (stage_id, "open", open_it)]
    return jobs.InstallJob("play", steps, env=jobs.environment(game, work, None), cwd=folders.BUILDER, log=log)
