"""Every module whose code shapes a step's output is in the step's code= list, so changing it builds the step again.

A step is built again when its parameters, its inputs or its code= modules change (pipeline._fingerprint). The lists
are kept by hand, so this follows each listed module's imports inside the package (those inside functions too) and
fails on one that is not listed. Modules that only read and write files, hold the stage file's model (its values are
hashed through the step's parameters) or register the data sources are not followed: UNTRACKED, each with why.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from acr_map_generator import pipeline

PKG = Path(pipeline.__file__).parent

UNTRACKED = {
    # the stage file's model and where things are kept: its values reach the steps through their parameters
    "core/stage.py": "the stage file's model (its values are in the steps' parameters)",
    "core/replay.py": "the stage file's [replay] model, a variant's too (in the replay_cameras step's parameters)",
    "core/area.py": "the stage's area and folders",
    "core/paths.py": "folders",
    "core/files.py": "reading and writing files",
    "core/manifest.py": "the record of what was made",
    "core/credits.py": "the stage's CREDITS.md, not its content (Install writes it again from the project as it is)",
    "core/fetched.py": "download cache",
    "job.py": "the cancel a download checks",
    "core/route_store.py": "the route file",
    "core/kml_edit.py": "the route file (KML)",
    "core/trace.py": "reading a GPS trace",
    "process/route_import.py": "importing a route (the side roads' paved rule, osm_paved, lives here too)",
    "preview.py": "the app's preview pictures",
    "native_terrain_texturing.py": "the install's ground look (not an export)",
    # the data sources: a step names its provider's module as "{kind}" in code=
    "core/registry.py": "the data sources",
    "core/borders.py": "which country a point is in (picks the data sources)",
    "core/crs.py": "the stage's projection",
    "core/copc.py": "reading COPC point clouds",
    "core/warp.py": "the grids the data sources write, and which tile of theirs is empty",
    "gui/satellite.py": "satellite tile grid (imagery fallback)",
}


def _imports(rel: str) -> set[str]:
    """The package modules `rel` imports, at the top or inside its functions."""
    tree = ast.parse((PKG / rel).read_text(encoding="utf-8"))
    here = Path(rel).parent.parts
    out = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.ImportFrom):
            continue
        if n.level:
            base = list(here[: len(here) - (n.level - 1)])
        elif n.module and n.module.startswith("acr_map_generator"):
            base = []
        else:
            continue
        mod = base + [p for p in (n.module or "").split(".") if p and p != "acr_map_generator"]
        for parts in ([mod] if n.module else []) + [mod + [a.name] for a in n.names]:
            f = "/".join(parts) + ".py"
            if (PKG / f).exists():
                out.add(f)
    return out


def _untracked_imports(step: pipeline.Step) -> dict[str, str]:
    """{module not in code=: the listed module that imports it}, following the listed ones' imports."""
    listed = {f for f in step.code if not f.startswith("{")}
    missing: dict[str, str] = {}
    todo = list(listed)
    while todo:
        f = todo.pop()
        for m in _imports(f):
            if m in listed or m in missing or m in UNTRACKED or m.startswith("sources/"):
                continue
            missing[m] = f
            todo.append(m)
    return missing


@pytest.mark.parametrize("step", [s for s in pipeline.STEPS if s.code], ids=lambda s: s.name)
def test_a_steps_code_list_holds_what_it_runs(step):
    missing = _untracked_imports(step)
    assert not missing, f"{step.name}: add to code= (or to UNTRACKED, saying why): " + ", ".join(
        f"{m} (imported by {by})" for m, by in sorted(missing.items())
    )


def test_untracked_modules_exist():
    assert not [f for f in UNTRACKED if not (PKG / f).exists()]
