"""The files of the user's installed game, for the app's 3D view and the command line (game-files): read with the builder's
acr-textures into the app data folder, game-textures/. Nothing of the game is in this repository, a project, a Stage IR or
a stage pack.

Any file of the game can be asked for, by (WANTED):
- its package, /Game/..., /Engine/... or /<plugin>/...: a texture as a .dds file, which the page gives to the graphics card
  as it is, a mesh or a material as a .model one, with what its materials are (model_materials);
- its package and .json: all that is read in it, whatever it is;
- its own path, acr/Content/....uasset, Engine/Config/....ini (find has them all): its bytes.
No other file of this PC has such a name. Each is read when it is first asked for, and again when the game's build
changes. The game is never started for it: until an install, or remote mode, made the usmap of this build, the ones kept
are all there is, and `why` says what is missing. It takes none of an install's locks: it writes only its own tool's
folder, and an install can run meanwhile."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from ..builds.ground_look import road_files
from ..core import paths
from ..core.files import run_text, write_atomic
from ..native_terrain_texturing import TEXTURES as GROUND_TEXTURES
from . import folders, lock, needs, prebuilt

_, _road_textures = road_files()
TEXTURES: frozenset[str] = frozenset(GROUND_TEXTURES | _road_textures)  # read at their full size
MODEL_PX = 1024  # the largest side of any other texture: a stage's models have some hundred of them
MAGIC = b"ACRM"
MODEL_FORMAT = "models 2"  # what a .model file holds (Model.cs): those kept with another are read again

SHA = re.compile(r"[0-9a-f]{64}")
WANTED = re.compile(r"(/[\w-]+){2,}(\.json)?|[\w-]+(/[\w-][\w.-]*)+")
MOST = 1 << 30  # bytes: the largest files of the game, a stage's virtual textures, have some 800 MB
FIND_MOST = 1000  # files named at once
_sound: set[tuple[Path, int]] = set()  # the files drop_damaged found right, with the time they were written
reading = threading.Lock()  # one reading at a time in this app
READ_S = 240  # for a BATCH of files
BATCH = 50
TOOL = "acr-textures"
OODLE = "oodle-data-shared.dll"
BUILD_S = (
    240  # the tool's build from the source tree: its NuGet packages are there already, as an install needs the same
)


@dataclass
class Found:
    """The files there are, by what was asked for (WANTED), and why some are not there or may be of an older game: "" (nothing
    to say), "game", "prepare" or "failed" (`detail`); from another PC also "noAnswer", "unpaired", "version"."""

    files: dict[str, Path] = field(default_factory=dict)
    why: str = ""
    detail: str = ""


@dataclass
class Names:
    """Files of the game found by their name: [what to ask for, bytes], FIND_MOST at most, of `total`; `why` as Found's."""

    files: list[list] = field(default_factory=list)
    total: int = 0
    why: str = ""
    detail: str = ""


def folder() -> Path:
    return paths.app_data_dir() / "game-textures"


def _index() -> dict[str, list]:
    """The files kept: {path: [SHA-256, bytes, the game's build it was read from, with MODEL_FORMAT for a .model]}."""
    try:
        kept = json.loads((folder() / "index.json").read_text(encoding="utf-8")).items()
    except (OSError, ValueError, AttributeError):
        return {}
    return {p: v for p, v in kept if WANTED.fullmatch(p) and is_entry(v)}


def is_entry(v) -> bool:
    return (
        isinstance(v, list)
        and [type(x) for x in v] == [str, int, str]
        and bool(SHA.fullmatch(v[0]))
        and 0 < v[1] <= MOST
    )


def _file(path: str, entry: list) -> Path:
    """Named by its content too: one read again has another address, and is never written over while the page loads it."""
    return folder() / f"{path.rsplit('/', 1)[-1]}-{entry[0][:12]}{_suffix(path, entry[2])}"


def _suffix(path: str, game: str) -> str:
    """game: what the file is kept as (_index)."""
    if not path.startswith("/"):
        return ".raw"
    return ".json" if path.endswith(".json") else ".model" if " models " in game else ".dds"


def _there(path: str, entry: list) -> bool:
    try:
        return _file(path, entry).stat().st_size == entry[1]
    except OSError:
        return False


def _known(wanted: Iterable[str]) -> list[str]:
    return [p for p in dict.fromkeys(wanted) if WANTED.fullmatch(p)]


def model_materials(file: Path) -> list[dict]:
    """What a .model file says of its materials: [{textures: {parameter: /Game/ path}, ...}] (acr-textures' Model.cs)."""
    try:
        return _materials(file, file.stat().st_mtime_ns)
    except OSError:
        return []


@cache
def _materials(file: Path, written: int) -> list[dict]:
    """written: when, as a damaged file is written again under the same name."""
    try:
        with open(file, "rb") as f:
            magic, size = struct.unpack("<4sI", f.read(8))
            found = json.loads(f.read(size))["materials"] if magic == MAGIC else []
        return [m for m in found if isinstance(m["textures"], dict)]
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return []


def entries(wanted: Iterable[str]) -> dict[str, list]:
    """Those of the wanted textures that are there already, as _index has them: what another PC has to know of them."""
    have = _index()
    return {p: have[p] for p in _known(wanted) if p in have and _there(p, have[p])}


def kept(wanted: Iterable[str]) -> dict[str, Path]:
    return {p: _file(p, v) for p, v in entries(wanted).items()}


def drop_damaged(wanted: Iterable[str]) -> None:
    """Delete the kept files that no longer have their content, for them to be read again. Each is checked once by this
    app, and again when it was written since."""
    for path, entry in entries(wanted).items():
        file = _file(path, entry)
        try:
            seen = file, file.stat().st_mtime_ns
            if seen in _sound:
                continue
            if _sha(file) == entry[0]:
                _sound.add(seen)
            else:
                file.unlink()
        except OSError:
            continue


def by_sha(sha: str) -> Path | None:
    """The kept file with this content, None without one."""
    same = [p for p, v in _index().items() if v[0] == sha]
    drop_damaged(same)
    return next(iter(kept(same).values()), None)


def missing(wanted: Iterable[str], game: str) -> list[str]:
    """The wanted textures not kept from this build of the game."""
    have = entries(wanted)
    return [p for p in _known(wanted) if p not in have or have[p][2] not in (game, _as_model(game))]


def _as_model(game: str) -> str:
    """What a .model file read from this build of the game is kept as; any other, as the build alone."""
    return f"{game} {MODEL_FORMAT}"


def keep(new: dict[str, tuple[Path, str]]) -> None:
    """Take in the files read ({path: its file, moved from there, and what it is kept as}), each in place of the one
    kept before: one that could not be read again stays."""
    with lock.waited(folder() / "index.lock", "another app is keeping textures", wait=30):
        have = _index()
        for path, (file, game) in new.items():
            sha = _sha(file)
            have[path] = [sha, file.stat().st_size, game]
            if not _there(path, have[path]):
                shutil.move(file, _file(path, have[path]))
        write_atomic(folder() / "index.json", json.dumps(have, indent=1))
        now = {_file(p, v).name for p, v in have.items()}
        for path, (_, game) in new.items():
            for old in folder().glob(f"{path.rsplit('/', 1)[-1]}-*{_suffix(path, game)}"):
                if old.name not in now:
                    old.unlink(missing_ok=True)


def incoming() -> tempfile.TemporaryDirectory:
    """Where new ones are written before `keep` takes them: beside the others, on the same drive."""
    folder().mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=folder(), prefix="new-", ignore_cleanup_errors=True)


def read(wanted: Iterable[str], log: Callable[[str], None] = print) -> Found:
    """The wanted textures, those not kept from this build of the game read from it. A few seconds the first time."""
    wanted = _known(wanted)
    with reading:
        why, detail = _read(wanted, log)
    return Found(kept(wanted), why, detail)


def find(text: str, log: Callable[[str], None] = print) -> Names:
    """The files of the game with each of these words in their path (* and ? as in a file's name, capitals or not): a
    package by its /Game/... name, any other file by its own path."""
    with reading:
        game, work, usmap, why = _game()
        if why:
            return Names(why=why)
        listed = folder() / "files" / f"{usmap.stem}.txt"  # of this build of the game: asked of it once
        try:
            if not listed.is_file():
                tool = _tool(work, log)
                if tool is None:
                    return Names(why="prepare")
                with incoming() as tmp:
                    said = _run(tool, game, work, usmap, "--files", str(Path(tmp) / "files.txt"))
                    if said.returncode != 0:
                        return Names(why="failed", detail=_first(said.stderr or said.stdout))
                    shutil.rmtree(listed.parent, ignore_errors=True)
                    listed.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(Path(tmp) / "files.txt", listed)
            lines = listed.read_text(encoding="utf-8").splitlines()
        except (OSError, RuntimeError, subprocess.SubprocessError) as e:
            return Names(why="failed", detail=str(e))
    words = [re.compile(fnmatch.translate(f"*{w}*")) for w in text.lower().split()]
    found = []
    for line in lines:
        path, _, size = line.rpartition("\t")
        name = _package(path)
        if all(w.match(path.lower()) or w.match(name.lower()) for w in words):
            found.append([name, int(size)])
    return Names(sorted(found)[:FIND_MOST], len(found))


def _package(path: str) -> str:
    """The package of a game's file: acr/Content/Props/SM_A.uasset is /Game/Props/SM_A. Any other file: its own path."""
    m = re.fullmatch(r"(?:(acr|Engine)|.+/([\w-]+))/Content/(.+)\.(?:uasset|umap)", path)
    if not m:
        return path
    name = f"/{ {'acr': 'Game'}.get(m[1], m[1]) or m[2] }/{m[3]}"
    return name if WANTED.fullmatch(name) else path


def _game() -> tuple[Path | None, Path | None, Path | None, str]:
    """The game's folder, the work folder and the usmap of the game's build, and why one is missing (Found.why)."""
    game, work = folders.game_dir(), folders.work_dir()
    if game is None:
        return None, work, None, "game"
    usmap = needs.usmap(game, work)[0] if work else None
    return game, work, usmap, "" if usmap else "prepare"


def _run(tool: Path, game: Path, work: Path, usmap: Path, *args: str) -> subprocess.CompletedProcess:
    where = ["--game", str(game), "--usmap", str(usmap), "--oodle", str(_oodle(work))]
    return run_text([str(tool), *where, *args], timeout=READ_S, check=False, creationflags=needs.NO_WINDOW)


def _read(wanted: list[str], log: Callable[[str], None]) -> tuple[str, str]:
    game, work, usmap, why = _game()
    if why:
        return why, ""
    drop_damaged(wanted)
    todo = missing(wanted, usmap.stem)
    if not todo:
        return "", ""
    try:
        tool = _tool(work, log)
        if tool is None:
            return "prepare", ""
        unread = []
        for i in range(0, len(todo), BATCH):  # each kept as it is read: a slow PC goes on from there the next time
            with incoming() as tmp:
                batch, listed = todo[i : i + BATCH], Path(tmp) / "wanted.txt"
                listed.write_text(
                    "".join(f"{p}\t{0 if p in TEXTURES else MODEL_PX}\n" for p in batch), encoding="utf-8"
                )
                said = _run(tool, game, work, usmap, "--out", tmp, "--list", str(listed))
                if said.returncode != 0:
                    return "failed", _first(said.stderr or said.stdout)
                unread += [line for line in said.stdout.splitlines() if line.startswith("unread ")]
                new = {}
                for file in Path(tmp).glob("[0-9]*.*"):
                    path = batch[int(file.stem)]
                    if 0 < file.stat().st_size <= MOST:
                        new[path] = file, _as_model(usmap.stem) if file.suffix == ".model" else usmap.stem
                    else:
                        unread.append(f"unread {path}: it is empty, or larger than {MOST >> 20} MB")
                keep(new)
        for line in unread:
            log(line)
        return ("failed", unread[0][:300]) if unread else ("", "")
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        return "failed", str(e)


def _oodle(work: Path) -> Path:
    """The folder of the tool's Oodle library: a copy of the one an install's tools have, when there is one, for a PC that
    cannot download it (builder/docs/troubleshooting.md). Another one there, the tool's or the user's, is left as it is."""
    own, copied = work / "bin" / TOOL / OODLE, work / "bin" / TOOL / "oodle-copied.txt"
    files = (work / "bin" / t / OODLE for t in ("acr-ref", "acr-additive"))
    file = next((f for f in files if f.is_file()), None)
    if file is None:
        return own.parent
    theirs, mine = _sha(file), _sha(own) if own.exists() else None
    ours = copied.read_text(encoding="utf-8").split() if copied.exists() else []
    if mine == theirs or (mine and mine not in ours):
        return own.parent
    own.parent.mkdir(parents=True, exist_ok=True)
    new = own.with_name(f"{OODLE}.new")
    shutil.copyfile(file, new)
    # the one there and the one coming: whichever is there after a replacement that failed is known as a copy
    write_atomic(copied, "\n".join(filter(None, (mine, theirs))))
    new.replace(own)
    return own.parent


def _sha(file: Path) -> str:
    with open(file, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _tool(work: Path, log: Callable[[str], None]) -> Path | None:
    """acr-textures.exe: the package's own, else the one built into the work folder, built again when its sources changed;
    None without the .NET SDK to build it."""
    if prebuilt.there():
        return prebuilt.DIR / TOOL / f"{TOOL}.exe"
    tools, to = folders.BUILDER / "tools", work / "bin" / TOOL
    exe, built = to / f"{TOOL}.exe", to / "sources.txt"
    sources = [
        *sorted((tools / TOOL).glob("*.cs*")),
        tools / "acr-ref" / "OodleFile.cs",
        tools / "acr-ref" / "GameMesh.cs",
        tools / "Directory.Build.props",
    ]
    now = "\n".join(f"{f.name} {hashlib.sha256(f.read_bytes()).hexdigest()}" for f in sources)
    with lock.waited(work / "bin" / f"{TOOL}.lock", "another app is building acr-textures", wait=BUILD_S):
        if exe.is_file() and built.is_file() and built.read_text(encoding="utf-8") == now:
            return exe
        if needs.dotnet_sdk() is None:
            return None
        log("building acr-textures")
        publish = ["dotnet", "publish", str(tools / TOOL / "AcrTextures.csproj"), "-c", "Release", "-o", str(to)]
        said = run_text([*publish, "--nologo", "-v", "q"], timeout=BUILD_S, check=False, creationflags=needs.NO_WINDOW)
        if said.returncode != 0:
            raise RuntimeError(f"acr-textures could not be built: {_first(said.stdout or said.stderr)}")
        built.write_text(now, encoding="utf-8")
    return exe


def _first(said: str) -> str:
    return next((ln.strip() for ln in said.splitlines() if ln.strip()), "no reason given")[:300]
