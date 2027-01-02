"""The copies of another PC's projects, on the PC with the game: <builder work folder>/acr/remote/<app>/<project>/, laid out
as projects, so that install reads them as its own. They stay: each install builds the menu's tables again from every
installed stage's Stage IR.

A file arrives in .incoming/ by its content's hash, and goes to its place once all of them are there (commit): a transfer
cut short goes on where it was, and never leaves half a file in a copy."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import BinaryIO

from ..core.files import write_atomic
from ..core.stage import IR_DIR, is_project
from ..install import folders, work_lock
from .files import SHA, Digests, Hashes, checked, ir_of, is_id

INCOMING = ".incoming"
MACHINE = ".machine.json"  # {name}: the PC the copies are of, which stays when it is no longer paired
CHUNK = 1 << 20
KEEP_FREE = 1 << 30  # left free on the drive
WAIT_S = 7 * 86400  # what arrived for a transfer never finished is kept this long


def root(work: Path) -> Path:
    return work / "acr" / "remote"


class Copies:
    """The copies of one app's projects."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.incoming = folder / INCOMING

    def project(self, project: str) -> Path:
        if not is_id(project):
            raise ValueError(f"{project!r}: not a project's name")
        return self.folder / project

    def held(self, project: str) -> list[str]:
        """The stage folders whose Stage IR is in the copy."""
        return sorted({p.parents[2].name for p in self.project(project).glob(f"*/{IR_DIR}/*/stage.json")})

    def _files(self, project: str, irs: set[str], stages: set[str]) -> dict[str, Path]:
        """What the copy has, but the Stage IRs of the project's stages that are not in irs."""
        top = self.project(project)
        found = {f.relative_to(top).as_posix(): f for f in top.rglob("*") if f.is_file()}
        return {rel: f for rel, f in found.items() if (s := ir_of(rel)) is None or s in irs or s not in stages}

    def compare(self, project: str, digests: Digests, irs: list[str], stages: list[str]) -> dict:
        """What differs between the copy and the project: {missing: to send, or arrived and not in place, stale: no
        longer in the project}. stages: all the project's; irs: those whose Stage IR is in digests, the others' are not
        looked at."""
        checked(project, digests)
        hashes = Hashes(self.folder / ".hashes.json")
        have = hashes.digests(self._files(project, set(irs), set(stages)))
        hashes.save()
        return {
            "missing": [rel for rel, d in digests.items() if have.get(rel) != d],
            "stale": [rel for rel in have if rel not in digests],
        }

    def to_send(self, digests: Digests, rels: list[str]) -> list[str]:
        """Of these files, one path for each content that has not arrived yet."""
        first = {digests[rel][1]: rel for rel in reversed(rels)}
        return [rel for sha, rel in first.items() if not self._arrived(sha, digests[rel][0])]

    def _arrived(self, sha: str, size: int) -> bool:
        p = self.incoming / sha
        return p.is_file() and p.stat().st_size == size

    def free(self) -> int:
        """The bytes that can still be written."""
        at = self.folder
        while not at.exists():
            at = at.parent
        return max(0, shutil.disk_usage(at).free - KEEP_FREE)

    def take(self, sha: str, size: int, source: BinaryIO) -> None:
        """A file's content, whole and as announced, or nothing."""
        if not SHA.fullmatch(sha):
            raise ValueError("not a hash")
        if size > self.free():
            raise OSError("no room left on the drive of the builder's work folder")
        self.incoming.mkdir(parents=True, exist_ok=True)
        part = self.incoming / f"{uuid.uuid4().hex}.part"
        h, left = hashlib.sha256(), size
        try:
            with open(part, "wb") as f:
                while left:
                    data = source.read(min(CHUNK, left))
                    if not data:
                        raise ConnectionError("the transfer was cut")
                    h.update(data)
                    f.write(data)
                    left -= len(data)
            if h.hexdigest() != sha:
                raise ValueError("the file did not arrive as it was sent")
            os.replace(part, self.incoming / sha)
        finally:
            part.unlink(missing_ok=True)

    def commit(self, project: str, digests: Digests, irs: list[str], stages: list[str], name: str) -> None:
        """Make the copy the project as announced: what arrived goes to its place, what is no longer in it goes. Not
        while an install reads the copies."""
        with work_lock.WorkLock(self.folder.parents[2]):
            diff = self.compare(project, digests, irs, stages)
            gone = [rel for rel in diff["missing"] if not self._arrived(digests[rel][1], digests[rel][0])]
            if gone:
                raise RuntimeError(f"{len(gone)} files have not arrived, {gone[0]} for one")
            top = self.project(project)
            top.mkdir(parents=True, exist_ok=True)
            write_atomic(self.folder / MACHINE, json.dumps({"name": name}))
            left = [digests[rel][1] for rel in diff["missing"]]
            for rel in diff["missing"]:
                sha = digests[rel][1]
                left.remove(sha)
                to = top / rel
                to.parent.mkdir(parents=True, exist_ok=True)
                source = self.incoming / sha
                if sha in left:  # another file of the same content comes after
                    source = Path(shutil.copyfile(source, self.incoming / f"{sha}.copy"))
                os.replace(source, to)
            for rel in diff["stale"]:
                (top / rel).unlink()
                _tidy((top / rel).parent, top)
            self._forget_old()

    def _forget_old(self) -> None:
        for p in self.incoming.glob("*"):
            if time.time() - p.stat().st_mtime > WAIT_S:
                p.unlink(missing_ok=True)


def _tidy(folder: Path, top: Path) -> None:
    """The folders left empty, up to top."""
    while folder != top:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def _link(p: Path) -> bool:
    return p.is_symlink() or p.is_junction()


def _name(folder: Path) -> str:
    try:
        return str(json.loads((folder / MACHINE).read_text(encoding="utf-8"))["name"])
    except (OSError, ValueError, KeyError, TypeError):
        return folder.name


def installed_from(folder: Path, work: Path) -> list[str]:
    """The ACR ids of the stages whose spec was made from a Stage IR in this folder."""
    out = []
    for f in sorted(folders.specs_dir(work).glob("*.json")):
        try:
            spec = json.loads(f.read_text(encoding="utf-8-sig"))
            if spec.get("IrDir") and Path(spec["IrDir"]).resolve().is_relative_to(folder.resolve()):
                out.append(str(spec.get("Id") or f.stem))
        except (OSError, ValueError, AttributeError):
            continue
    return out


def machine_of(ir: Path, work: Path) -> str | None:
    """The PC whose copy a Stage IR is in; None when it is in one of this PC's own projects."""
    try:
        return _name(root(work) / ir.resolve().relative_to(root(work).resolve()).parts[0])
    except (ValueError, IndexError):
        return None


def listed(work: Path | None) -> list[dict]:
    """Every copy on this PC: {app, machine, project, bytes, installed: the ACR ids of its stages in the game}."""
    if work is None or not root(work).is_dir():
        return []
    out = []
    for app in sorted(p for p in root(work).iterdir() if p.is_dir() and not _link(p)):
        for p in sorted(p for p in app.iterdir() if p.is_dir() and is_project(p) and not _link(p)):
            out.append(
                {
                    "app": app.name,
                    "machine": _name(app),
                    "project": p.name,
                    "bytes": sum(f.stat().st_size for f in p.rglob("*") if f.is_file()),
                    "installed": installed_from(p, work),
                }
            )
    return out


def find(work: Path | None, app: str, project: str) -> tuple[Path, dict]:
    """A copy's folder, and what listed says of it."""
    for c in listed(work):
        if (c["app"], c["project"]) == (app, project):
            return root(work) / app / project, c
    raise RuntimeError("no such copy on this PC")


def delete(work: Path | None, app: str, project: str) -> None:
    """Delete a copy, once none of its stages is in the game."""
    folder, _ = find(work, app, project)
    with work_lock.WorkLock(work):
        still = installed_from(folder, work)
        if still:
            raise RuntimeError(f"still in the game: {', '.join(still)}: take them out first")
        shutil.rmtree(folder)
