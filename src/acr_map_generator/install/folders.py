"""Where the builder's things are: the game's folder, the builder's work folder (chosen in Settings) and the specs,
containers and state in it, the game's ~mods."""

from __future__ import annotations

import os
from pathlib import Path

from ..core import paths

PREFIX = "zz_acrmg"  # the containers' file prefix: only <PREFIX>_* files in ~mods are written or removed
CONTENT_ROOT = "AcrMg"  # the stages' packages: /Game/AcrMg/Stages/<id>/
# the start of every stage id and location row in the game's menu tables: a row name is a table's key, so a stage or
# location of another stage tool (or the game's own) with the same name would clash with ours (issue #433)
ROW_PREFIX = CONTENT_ROOT
BUILDER = paths.INSTALL_DIR / "builder"


def game_dir() -> Path | None:
    """The Assetto Corsa Rally folder: the one chosen in Settings, else found (codriver.find_game)."""
    from ..codriver import find_game

    return find_game()


WORK_NOT_CHOSEN = "the builder's work folder is not chosen: choose one on the game's drive in Settings"


def work_dir() -> Path | None:
    """The builder's work folder: the one chosen in Settings, else ACRXS_WORK; None until one is chosen. There is no
    default: it holds several GB and must be on the game's drive, and the app's own folder is read only (the next
    version replaces it)."""
    chosen = paths.load_settings().get("builder_work") or os.environ.get("ACRXS_WORK")
    return Path(chosen) if chosen else None


def set_game_dir(folder: str | None) -> None:
    """The game's folder, kept in the settings (None: found in the Steam libraries again)."""
    from ..codriver import BANK

    s = paths.load_settings()
    if folder:
        if not (Path(folder) / BANK).exists():
            raise ValueError(f"{folder} is not an Assetto Corsa Rally folder (no {BANK.parts[0]}/Content in it)")
        s["acr_dir"] = str(Path(folder).resolve())
    else:
        s.pop("acr_dir", None)
    paths.save_settings(s)


def set_work_dir(folder: str | None) -> None:
    """The builder's work folder, kept in the settings (None: none chosen). The stages in the game are taken into the new
    one (moved.bring_along), or its first install would take them out of the game."""
    from . import moved

    s = paths.load_settings()
    if folder:
        work = Path(folder).resolve()
        problem = work_problem(work, game_dir())
        if problem:
            raise ValueError(problem)
        moved.bring_along(work_dir(), work, game_dir())  # first: a failure changes nothing
        s["builder_work"] = str(work)
    else:
        s.pop("builder_work", None)
    paths.save_settings(s)


def in_app_folder(folder: Path) -> bool:
    return Path(folder).resolve().is_relative_to(paths.INSTALL_DIR.resolve())


# What the builder's scripts cannot have in the work folder's path: they take a list of specs as one text with , or ;
# between, and PowerShell reads [ ] in a path as a pattern.
UNREADABLE = frozenset(",;[]")


def work_problem(work: Path | None, game: Path | None) -> str | None:
    """Why the builder cannot work in this folder, None when it can."""
    if work is None:
        return WORK_NOT_CHOSEN
    if in_app_folder(work):
        return f"{work} is in the app's own folder, which is read only: choose another one on the game's drive"
    if UNREADABLE.intersection(str(work)):
        return (
            f"{work} has a character in its path that the builder cannot use (one of {' '.join(sorted(UNREADABLE))}): "
            "choose another one on the game's drive"
        )
    if game is not None and not same_drive(work, game):
        return f"{work} is not on the game's drive ({game}): the builder hard-links the game's files"
    return None


def require_work() -> Path:
    """The chosen work folder, or what to do about it as an error."""
    work = work_dir()
    problem = work_problem(work, None)
    if problem:
        raise RuntimeError(problem)
    return work


def same_drive(a: Path, b: Path) -> bool:
    return Path(a).resolve().drive.lower() == Path(b).resolve().drive.lower()


def specs_dir(work: Path | None = None) -> Path:
    return (work or require_work()) / "acr" / "specs-ir"


def dist_dir(work: Path | None = None) -> Path:
    return (work or require_work()) / "acr" / "additive" / "dist"


def pending_dir(work: Path | None = None) -> Path:
    """Where a stage's new spec is written and built from; it goes to specs_dir once its container is built."""
    return (work or require_work()) / "acr" / "install" / "pending"


def content_dir(work: Path | None = None) -> Path:
    """Per installed stage, the content of the Stage IR its container was built from (status.ir_record), <acr id>.json."""
    return (work or require_work()) / "acr" / "install" / "ir-content"


def kept_dir(work: Path | None = None) -> Path:
    """Per installed stage, what the menu tables take of the Stage IR it was built from (kept.keep), <acr id>/."""
    return (work or require_work()) / "acr" / "install" / "ir-kept"


def menu_specs_dir(work: Path | None = None) -> Path:
    """The installed stages' specs as the install step reads them (kept.menu_specs), written again for each install."""
    return (work or require_work()) / "acr" / "install" / "specs-menu"


def state_path(work: Path | None = None) -> Path:
    return (work or require_work()) / "acr" / "install" / "state.json"


def container(acr: str, folder: Path) -> Path:
    """A stage's container (its .utoc; .ucas and .pak beside it)."""
    return folder / f"{PREFIX}_s_{acr.lower()}_P.utoc"


def built(acr: str, folder: Path) -> bool:
    """Whether a stage's whole container is in the folder: one with a file missing or empty stops the install of every
    stage, as the builder reads them all."""
    utoc = container(acr, folder)
    try:
        return all(utoc.with_suffix(ext).stat().st_size > 0 for ext in (".utoc", ".ucas", ".pak"))
    except OSError:
        return False


def credits_file(acr: str, folder: Path) -> Path:
    """A stage's CREDITS.md beside its container: named like it, so the install links it into ~mods with the
    container (<prefix>_s_<id>_P.*) and the uninstall takes it out with it, and whoever shares the files has it."""
    return folder / f"{PREFIX}_s_{acr.lower()}_P.CREDITS.md"


def mods_dir(game: Path) -> Path:
    return game / "acr" / "Content" / "Paks" / "~mods"
