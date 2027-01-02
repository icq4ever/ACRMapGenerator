"""Which files of a project go to the PC with the game, by their path in the project ("ss1/ss1.toml"), and their content's
hashes. What install reads, and nothing else: the project file, the stage files, the menu's pictures, the record of the
data's credits, and the Stage IRs. The PC with the game refuses any other path (allowed)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Iterable
from pathlib import Path

from ..core.files import write_atomic
from ..core.stage import BUILD_DIR, IR_DIR, PROJECT_SUFFIX, STAGE_ID
from ..logo_style import COPIED_LOCAL

Digests = dict[str, list]  # {path in the project: [size, SHA-256 of the content]}

PICTURES = ("logo.png", "plate.png", "tile.png")
STAGE_FILES = (".toml", ".route.geojson", ".pacenotes.json", ".art.png")  # after the stage folder's name
CREDITS_RECORD = (BUILD_DIR, "manifest.json")  # what the build used: the stage's CREDITS.md is written from it
SHA = re.compile(r"[0-9a-f]{64}")
# a name Windows can have, in a folder of its own: no path separator, drive, stream, control character or device
NAME = re.compile(r'[^<>:"/\\|?*\x00-\x1f]{1,120}')
DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)
DEPTH = 10


def is_id(name) -> bool:
    """Whether this is a project's or a stage's folder name."""
    return isinstance(name, str) and len(name) <= 80 and bool(STAGE_ID.match(name)) and not DEVICE.fullmatch(name)


def is_stage_id(name) -> bool:
    """Whether this is a stage's id: its project's folder name, "_", its own."""
    return isinstance(name, str) and len(name) <= 161 and bool(STAGE_ID.match(name))


def _plain(name: str) -> bool:
    return bool(NAME.fullmatch(name)) and name[-1] not in ". " and not DEVICE.fullmatch(name)


def allowed(project: str, rel) -> bool:
    """Whether a path is one of a project's files that go: never one out of the copy, nor of another kind."""
    if not isinstance(rel, str) or not is_id(project):
        return False
    parts = rel.split("/")
    if len(parts) > DEPTH or not all(_plain(p) for p in parts):
        return False
    if len(parts) == 1:
        return rel == f"{project}{PROJECT_SUFFIX}" or rel in PICTURES
    if parts[0] == COPIED_LOCAL:
        return len(parts) == 2 and (parts[1] in PICTURES or parts[1].endswith(".art.png"))
    stage, *rest = parts
    if not is_id(stage):
        return False
    if len(rest) == 1:
        return rest[0] in {stage + s for s in STAGE_FILES}
    return tuple(rest) == CREDITS_RECORD or (rest[0] == IR_DIR and len(rest) >= 3)


def ir_of(rel: str) -> str | None:
    """The stage folder a path is a Stage IR's file of; None for the project's other files."""
    parts = rel.split("/")
    return parts[0] if len(parts) > 3 and parts[1] == IR_DIR else None


def light(project: Path, local: Path | None = None) -> dict[str, Path]:
    """The project's files that go, but the Stage IRs. local: the folder of its private menu pictures on this PC."""
    found = {n: project / n for n in (f"{project.name}{PROJECT_SUFFIX}", *PICTURES)}
    for folder in sorted(p for p in project.iterdir() if p.is_dir() and is_id(p.name)):
        for s in STAGE_FILES:
            found[f"{folder.name}/{folder.name}{s}"] = folder / f"{folder.name}{s}"
        found["/".join((folder.name, *CREDITS_RECORD))] = folder.joinpath(*CREDITS_RECORD)
    if local is not None and local.is_dir():
        for p in sorted(local.iterdir()):
            found[f"{COPIED_LOCAL}/{p.name}"] = p
    return {rel: p for rel, p in found.items() if allowed(project.name, rel) and p.is_file()}


def stage_folders(project: Path) -> list[str]:
    """The project's stages, by their folder's name."""
    return sorted(p.name for p in project.iterdir() if is_id(p.name) and (p / f"{p.name}.toml").is_file())


def stage_ir(project: Path, ir: Path) -> dict[str, Path]:
    """The files of a stage's Stage IR folder (<project>/<stage>/stage_ir/<IR id>)."""
    out = {f.relative_to(project).as_posix(): f for f in sorted(ir.rglob("*")) if f.is_file()}
    bad = [rel for rel in out if not allowed(project.name, rel)]
    if bad:
        raise ValueError(f"{bad[0]}: a name Windows cannot have: rename it, or build the stage again")
    return out


class Hashes:
    """Files' SHA-256, read again only when their size or date changed; kept in a file."""

    def __init__(self, store: Path):
        self.store = store
        try:
            self._known = json.loads(store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._known = {}
        self._changed = False
        self._lock = threading.Lock()  # _known, and the file: a job and the page use it at once

    def of(self, path: Path) -> list:
        """[size, SHA-256]."""
        st = path.stat()
        key, now = str(path), [st.st_size, st.st_mtime_ns]
        known = self._known.get(key)
        if known and known[:2] == now:
            return [known[0], known[2]]
        with open(path, "rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        with self._lock:
            self._known[key] = [*now, sha]
            self._changed = True
        return [st.st_size, sha]

    def digests(self, files: dict[str, Path]) -> Digests:
        return {rel: self.of(p) for rel, p in files.items()}

    def save(self) -> None:
        """Keep them, but for files that are gone."""
        with self._lock:
            if not self._changed:
                return
            self._known = {k: v for k, v in self._known.items() if Path(k).is_file()}
            self.store.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(self.store, json.dumps(self._known))
            self._changed = False


def checked(project: str, digests) -> Digests:
    """Digests from the other side, each path and hash looked at; raises ValueError for one that cannot be."""
    if not isinstance(digests, dict):
        raise ValueError("files: not a table")
    for rel, d in digests.items():
        if not allowed(project, rel):
            raise ValueError(f"{rel!r}: not a file of a project")
        ok = isinstance(d, list) and len(d) == 2 and type(d[0]) is int and d[0] >= 0
        if not ok or not isinstance(d[1], str) or not SHA.fullmatch(d[1]):
            raise ValueError(f"{rel!r}: not a size and a hash")
    if len({rel.lower() for rel in digests}) != len(digests):
        raise ValueError("two files whose names differ only in case")
    return digests


def size(digests: Digests, rels: Iterable[str]) -> int:
    """The bytes to send for these files: a content they share goes once."""
    return sum({digests[r][1]: digests[r][0] for r in rels}.values())
