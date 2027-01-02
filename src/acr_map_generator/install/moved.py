"""The stages in the game when the builder's work folder is changed. Every install takes the app's files out of ~mods and
links what the work folder has, so a new folder that knows nothing of them took every earlier stage out of the game."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from pathlib import Path

from ..core.files import write_atomic
from . import folders, kept, lock, status, work_lock


def _link(src: Path, dst: Path) -> None:
    """src at dst too: a hard link (a container is large, and keeps its date), a copy where there can be none."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if dst.samefile(src):
            return
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _files(acr: str, folder: Path) -> list[Path]:
    return sorted(folder.glob(f"{folders.PREFIX}_s_{acr.lower()}_P.*"))


def bring_along(old: Path | None, new: Path, game: Path | None) -> list[str]:
    """Give the new work folder what the old one has of each stage that is in the game: its spec, its container, what it
    was built from, what the menu takes of it, and the install record; of another PC's stage, the copy of its project too
    (remote/copies.py). The old folder stays as it is. The ACR ids."""
    if old is None or game is None or not old.is_dir() or old.resolve() == new.resolve():
        return []
    mods = folders.mods_dir(game)
    with contextlib.ExitStack() as held:
        for work in [old, new] if new.is_dir() else [old]:
            held.enter_context(lock.held(work))
            held.enter_context(work_lock.WorkLock(work))
        ids = [a for a in status.read_state(old).get("ids") or [] if folders.container(a, mods).is_file()]
        ids = [a for a in ids if (folders.specs_dir(old) / f"{a.lower()}.json").is_file()]
        for acr in ids:
            name = f"{acr.lower()}.json"
            built = folders.built(acr, folders.dist_dir(old))
            for f in _files(acr, folders.dist_dir(old) if built else mods):
                _link(f, folders.dist_dir(new) / f.name)
            # copies: the app writes these again in place
            record = folders.content_dir(old) / name
            if record.is_file():
                folders.content_dir(new).mkdir(parents=True, exist_ok=True)
                shutil.copy2(record, folders.content_dir(new) / name)
            menu = folders.kept_dir(old) / acr.lower()
            if menu.is_dir():
                shutil.rmtree(folders.kept_dir(new) / acr.lower(), ignore_errors=True)
                shutil.copytree(menu, folders.kept_dir(new) / acr.lower())
            folders.specs_dir(new).mkdir(parents=True, exist_ok=True)
            shutil.copy2(folders.specs_dir(old) / name, folders.specs_dir(new) / name)
        _bring_copies(ids, old, new)
        if ids:
            folders.state_path(new).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folders.state_path(old), folders.state_path(new))
    return ids


def _bring_copies(ids: list[str], old: Path, new: Path) -> None:
    """The copies of another PC's projects that these stages were installed from, and the paths into them."""
    from ..remote import copies

    was, now = copies.root(old).resolve(), copies.root(new)

    def there(v):
        if isinstance(v, dict):
            return {k: there(x) for k, x in v.items()}
        if isinstance(v, list):
            return [there(x) for x in v]
        if isinstance(v, str) and Path(v).is_absolute() and Path(v).resolve().is_relative_to(was):
            return str(now / Path(v).resolve().relative_to(was))
        return v

    brought = set()
    for acr in ids:
        ir = status.spec_ir(acr, old)
        if ir is None or not ir.is_relative_to(was):
            continue
        app, project = ir.relative_to(was).parts[:2]
        if (app, project) not in brought:
            brought.add((app, project))
            shutil.rmtree(now / app / project, ignore_errors=True)
            machine = was / app / copies.MACHINE
            for f in [machine, *(was / app / project).rglob("*")]:
                if f.is_file():
                    _link(f, now / f.relative_to(was))
        spec = folders.specs_dir(new) / f"{acr.lower()}.json"
        kept.renamed(spec, there(json.loads(spec.read_text(encoding="utf-8-sig"))), new)
        record = folders.content_dir(new) / spec.name
        if record.is_file():
            write_atomic(record, json.dumps(there(json.loads(record.read_text(encoding="utf-8")))))


def unknown(work: Path, game: Path, but: set[str]) -> str | None:
    """Why an install would take stages out of the game unasked, None when it would not: their containers are in ~mods,
    and this work folder has no whole build of them (status.installed_with leaves those out). `but`: the ACR ids
    (lowercase) that are installed or taken out now."""
    mods, start, end = folders.mods_dir(game), f"{folders.PREFIX}_s_", "_P"
    there = {f.stem[len(start) : -len(end)].lower() for f in mods.glob(f"{start}*{end}.utoc")}
    lost = sorted(
        a
        for a in there - but
        if not (folders.specs_dir(work) / f"{a}.json").is_file() or not folders.built(a, folders.dist_dir(work))
    )
    if not lost:
        return None
    return (
        f"these stages are in the game, but the builder work folder {work} has no whole build of them, so the install "
        f"would take them out: {', '.join(lost)}. Choose the work folder they were installed from in Settings, or install "
        f"them again together with this one. To give them up, delete their files ({start}<id>{end}.*) from {mods}"
    )
