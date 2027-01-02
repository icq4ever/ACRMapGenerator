"""The stages in the game when the builder's work folder is changed. Every install takes the app's files out of ~mods and
links what the work folder has, so a new folder that knows nothing of them took every earlier stage out of the game."""

from __future__ import annotations

import contextlib
import os
import shutil
from pathlib import Path

from . import folders, lock, status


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
    was built from, what the menu takes of it, and the install record. The old folder stays as it is. The ACR ids."""
    if old is None or game is None or not folders.state_path(old).is_file() or old.resolve() == new.resolve():
        return []
    mods = folders.mods_dir(game)
    with lock.held(old), lock.held(new) if new.is_dir() else contextlib.nullcontext():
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
            kept = folders.kept_dir(old) / acr.lower()
            if kept.is_dir():
                shutil.rmtree(folders.kept_dir(new) / acr.lower(), ignore_errors=True)
                shutil.copytree(kept, folders.kept_dir(new) / acr.lower())
            folders.specs_dir(new).mkdir(parents=True, exist_ok=True)
            shutil.copy2(folders.specs_dir(old) / name, folders.specs_dir(new) / name)
        if ids:
            folders.state_path(new).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folders.state_path(old), folders.state_path(new))
    return ids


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
