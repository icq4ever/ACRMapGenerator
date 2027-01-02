"""What the builder needs (Install's checklist): the game, PowerShell 7, .NET SDK 10, the work folder, retoc,
acr-mappings (and, to build these two, Rust and the C++ tools), the usmap of the game's build, the host level, the game
closed. A tool is run for its version, so one that is there and does not run is not taken. The Windows package has the
tools finished (prebuilt.py): no .NET SDK, Rust, retoc or acr-mappings to look for."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from ..core.files import run_text
from . import folders, gamewatch, prebuilt

LEGACY_MARK = Path(
    "acr/legacy-vanilla/acr/Content/Environments/WalesS4HafrenSouth/DataAssets/DA_WalesS4HafrenSouthBakedData.uasset"
)
VSWHERE = ("Microsoft Visual Studio", "Installer", "vswhere.exe")
LEGACY_STAMP = Path("acr/legacy-vanilla/.source.json")  # the game's containers it came from (mods/common/vanilla.ps1)
VANILLA = re.compile(r"(global|pakchunk\d+(optional)?-Windows)\.utoc")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Slow(Exception):
    """A program that started and has not answered in time."""


def _run(args: list[str], tell_slow: bool = False) -> subprocess.CompletedProcess | None:
    """None when it does not start, nor answer in time (tell_slow: Slow raised for this one)."""
    try:
        return run_text(args, timeout=20, check=False, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        if tell_slow:
            raise Slow from None
        return None
    except (OSError, subprocess.SubprocessError):
        return None


_versions: dict[tuple, str] = {}  # of the tools that ran, by their file: asked again when it changes


def tool_version(exe: str | Path) -> str | None:
    """The tool's version by itself (--version), "" when it runs and does not tell, or is slow to (an antivirus looks at
    it, the PC is busy: asked again the next time); None when it is not there or does not run."""
    try:
        st = os.lstat(exe)  # the Store's pwsh is an alias that cannot be followed
    except OSError:
        return None
    key = (str(exe), st.st_mtime_ns, st.st_size)
    if key not in _versions:
        try:
            r = _run([str(exe), "--version"], tell_slow=True)
            if r is not None and r.returncode != 0:  # one without the option
                r = _run([str(exe), "--help"], tell_slow=True)
                found = None
            else:
                found = r and re.search(r"\d+\.\d+[\w.+-]*", r.stdout)
        except Slow:
            return ""
        if r is None or r.returncode != 0:
            return None
        _versions[key] = found.group() if found else ""
    return _versions[key]


def _tool(exe: str | Path) -> tuple[bool, str]:
    """Whether the tool runs, and its row's detail: its version and where it is."""
    version = tool_version(exe)
    if version is None:
        return False, f"{exe} does not run" if os.path.lexists(exe) else str(exe)
    return True, f"{version} ({exe})" if version else str(exe)


def cargo() -> tuple[Path, str | None, str] | None:
    """Where cargo is, Rust's version (None: it does not run, "": it is slow to tell) and the system it builds for
    ("x86_64-pc-windows-msvc", "" when not known); None without cargo. Looked for where rustup puts it too: an app open
    since before does not have it in its PATH."""
    home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    exe = shutil.which("cargo") or shutil.which("cargo", path=str(home / "bin"))
    if exe is None:
        return None
    try:
        r = _run([exe, "--version", "--verbose"], tell_slow=True)
    except Slow:
        return Path(exe), "", ""
    if r is None or r.returncode != 0:
        return Path(exe), None, ""
    said = dict(ln.split(": ", 1) for ln in r.stdout.splitlines() if ": " in ln)
    return Path(exe), said.get("release", "").strip(), said.get("host", "").strip()


def cpp_tools() -> str | None:
    """The version of the Visual Studio, or of its Build Tools, that has the C++ tools; None without one."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"), *VSWHERE)
    part = "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"
    r = _run([str(vswhere), "-latest", "-products", "*", "-requires", part, "-property", "installationVersion"])
    return (r.stdout.strip() or None) if r is not None and r.returncode == 0 else None


def game_running() -> bool:
    return bool(gamewatch.pids())


def usmap(game: Path | None, work: Path) -> tuple[Path | None, bool]:
    """The usmap of the installed game build in the work folder, and whether acr-mappings validated it. One that failed
    the validation is as none; one never validated (made by hand) is taken."""
    tool = prebuilt.mappings_tool(work)
    if game is None or not tool.is_file():
        return None, False
    r = _run([str(tool), "path", "--unvalidated", "--game", str(game), "--cache-dir", str(work / "mappings")])
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None, False
    found = Path(r.stdout.strip().splitlines()[-1].strip())
    try:
        result = json.loads(found.with_suffix(".json").read_text(encoding="utf-8")).get("validated")
    except (OSError, ValueError):
        result = None
    validated = bool(result and result.get("ok"))
    if result and not validated:
        return None, False
    return (found if found.is_file() else None), validated


def legacy_outdated(game: Path, work: Path) -> bool:
    """Whether the host level was extracted from other game files than those there now: after a game update."""
    try:
        there = {
            f"{f.stem} {f.stat().st_size}"
            for f in (game / "acr" / "Content" / "Paks").iterdir()
            if VANILLA.fullmatch(f.name)
        }
    except OSError:
        return False
    if not there:
        return False
    try:
        of = json.loads((work / LEGACY_STAMP).read_text(encoding="utf-8-sig"))["containers"]
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return {of} != there if isinstance(of, str) else set(of or []) != there


def dotnet_sdk() -> str | None:
    """The newest .NET SDK 10 or later, None when there is none."""
    exe = shutil.which("dotnet")
    r = _run([exe, "--list-sdks"]) if exe else None
    if r is None:
        return None
    versions = [ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()]
    ok = [v for v in versions if v.split(".")[0].isdigit() and int(v.split(".")[0]) >= 10]
    return ok[-1] if ok else None


# The rows a fix job needs first, by their key. Reading the mappings runs acr-mappings and checks them with acr-additive
# (.NET); extracting runs retoc and acr-ref (.NET, PowerShell), and acr-ref reads the game's files with the mappings:
# without them it looked for a Dumper-7 file in C:\Dumper-7 and stopped on a path the user had never heard of (#484).
# Rows that are not there (the Windows package has the tools) hold nothing up.
FIX_AFTER = {
    "mappings": ["dotnet", "mappings_tool"],
    "extract": ["pwsh", "dotnet", "retoc", "usmap"],
}


def _add_rust(add: Callable[..., None]) -> None:
    """The rows of what builds retoc and acr-mappings: Rust, and the C++ tools it links with (not a -gnu one)."""
    exe, version, host = cargo() or (None, None, "")
    # rustup's cargo without a toolchain: installing rustup again would not give it one
    no_toolchain = exe is not None and version is None and shutil.which("rustup", path=str(exe.parent)) is not None
    add(
        "cargo",
        version is not None,
        "Rust (cargo)",
        "not found" if exe is None else f"{exe} does not run" if version is None else version or str(exe),
        command="rustup default stable" if no_toolchain else "winget install --id Rustlang.Rustup --source winget",
    )
    if host and not host.endswith("-msvc"):
        return
    cpp = cpp_tools()
    add(
        "cpp",
        cpp is not None,
        "Visual Studio C++ Build Tools",
        cpp or "not found",
        # --force: with the Build Tools there and not their C++ part, winget would only look for an update
        command="winget install --id Microsoft.VisualStudio.2022.BuildTools --source winget --force --override "
        '"--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"',
    )


def requirements() -> list[dict]:
    """What the builder needs, each {key, ok, title, detail, fix?, command?}: `fix` names a job the app can run
    (fix_job), `command` is what to run by hand. A row with `fix` also has `after`: the keys of the rows its job
    needs first (FIX_AFTER)."""
    game, work = folders.game_dir(), folders.work_dir()
    out = []

    def add(key: str, ok: bool, title: str, detail: str = "", **more) -> None:
        out.append({"key": key, "ok": bool(ok), "title": title, "detail": detail, **more})

    def add_closed() -> None:
        running = game_running()
        add("closed", not running, "The game closed", "Assetto Corsa Rally is running" if running else "")

    add(
        "game",
        game is not None,
        "Assetto Corsa Rally",
        str(game) if game else "not found: choose its folder in Settings",
        settings=True,
    )
    pwsh = shutil.which("pwsh")
    runs, detail = _tool(pwsh) if pwsh else (False, "not found")
    add(
        "pwsh",
        runs and int((tool_version(pwsh) or "7").split(".")[0]) >= 7,
        "PowerShell 7",
        detail,
        command="winget install --id Microsoft.PowerShell --source winget",
    )
    finished = prebuilt.there()
    if not finished:
        sdk = dotnet_sdk()
        add(
            "dotnet",
            sdk is not None,
            ".NET SDK 10",
            sdk or "not found",
            command="winget install --id Microsoft.DotNet.SDK.10 --source winget",
        )
    problem = folders.work_problem(work, game)
    add(
        "work",
        game is not None and problem is None,
        "Builder work folder on the game's drive",
        problem or str(work),
        settings=True,
    )
    if work is None or folders.in_app_folder(work):  # the rest is in the work folder
        add_closed()
        return out
    bin_dir = work / "bin"
    if not finished:
        retoc, mappings = bin_dir / "bin" / "retoc.exe", bin_dir / "bin" / "acr-mappings.exe"
        retoc_runs, retoc_detail = _tool(retoc)
        mappings_runs, mappings_detail = _tool(mappings)
        if not (retoc_runs and mappings_runs):  # only to build them
            _add_rust(add)
        add(
            "retoc",
            retoc_runs,
            "retoc",
            retoc_detail,
            command=f'cargo install --git https://github.com/trumank/retoc retoc_cli --root "{bin_dir}"'
            + (" --force" if retoc.is_file() else ""),  # cargo leaves one that is there
        )
        add(
            "mappings_tool",
            mappings_runs,
            "acr-mappings",
            mappings_detail,
            command=f'cargo install --path "{folders.BUILDER / "tools" / "acr-mappings"}" --root "{bin_dir}" --locked'
            + (" --force" if mappings.is_file() else ""),
        )
    found, validated = usmap(game, work)
    add(
        "usmap",
        found is not None,
        "Mappings (usmap) of the game's build",
        (f"{found}{'' if validated else ' (not validated)'}" if found else "none for this game build")
        + "; reading them starts the game and closes it",
        fix="mappings",
        after=FIX_AFTER["mappings"],
    )
    add(
        "legacy",
        (work / LEGACY_MARK).is_file(),
        "Host level extracted from the game",
        str(work / "acr" / "legacy-vanilla"),
        fix="extract",
        after=FIX_AFTER["extract"],
    )
    from .status import state_problem  # here: status reads the stage files, needs is read at start

    problem = state_problem(work) if work else None
    if problem:  # only when it cannot be read: the install script would stop on it
        add("state", False, "The install record", problem)
    add_closed()
    return out


# the fix job that makes a row's piece
FIXED_BY = {"usmap": "mappings", "legacy": "extract"}


def to_prepare(reqs: list[dict], again: bool = False) -> list[str]:
    """The fix jobs that these requirements ask for, in their order: what is missing, or of another game version.
    again: both, whatever is there."""
    ok = {r["key"]: r["ok"] for r in reqs}
    game, work = folders.game_dir(), folders.work_dir()
    if ok.get("legacy") and game and work and legacy_outdated(game, work):
        ok["legacy"] = False
    return [fix for key, fix in FIXED_BY.items() if key in ok and (again or not ok[key])]


def blocked(reqs: list[dict], fix: str) -> dict | None:
    """The first missing row that the fix job `fix` needs first (FIX_AFTER), None when it can run."""
    after = FIX_AFTER.get(fix, [])
    return next((r for r in reqs if r["key"] in after and not r["ok"]), None)


def ready(reqs: list[dict]) -> str | None:
    """None when everything needed to build and install is there, else what is missing (the first one)."""
    missing = [r for r in reqs if not r["ok"]]
    return f"{missing[0]['title']}: {missing[0]['detail']}" if missing else None
