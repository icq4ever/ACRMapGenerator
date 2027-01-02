"""Projects made with a newer app. Two things keep this one from harming them:

What the app does not know in a stage's route file (a feature with another role, a property it does not read) is kept
and written back by Save: unread() takes it as the file is read, put_back() puts it into the file written.

A project whose newer parts this app would build wrong says so: "needs_version": "0.17.0", a property of a stage's route
file (beside its code), or a key at the top of the project file. An app older than that opens the project read-only: it
shows it, and changes, builds and installs nothing of it (check). The app that adds such a feature writes the mark, only
where the feature is used, and takes it away with it.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from . import paths

NEEDS = "needs_version"

# what the app reads, and writes itself, in a route file (core/route_store.py)
KNOWN_TOP = {"type", "properties", "features"}
KNOWN_STAGE = {"schema", "version", "code", "place", "color", "side_roads"}
KNOWN_FEATURE = {"type", "properties", "geometry"}
KNOWN_ROLE = {  # role -> its properties
    "route": {"role"},
    "mark": {"role", "name"},
    "side_road": {"role", "name"},
    "side_zone": {"role", "length_m"},
    "edge": {"role", "side", "vertices"},
}
NAMED_BY = {"mark": "name", "side_road": "name", "side_zone": "length_m", "edge": "side"}  # else by where it is


class NewerProject(ValueError):
    """A project that needs a newer app than this one."""


def version_of(v: str) -> tuple[int, ...]:
    """ "0.14.0-beta" -> (0, 14, 0)."""
    return tuple(int(n) for n in re.findall(r"\d+", v.split("+")[0])[:3])


def needs(project: Path) -> str:
    """The app version the project needs when this one is older ("0.17.0"; the highest of its marks), else "". A file
    that cannot be read has no mark: reading the project says what is wrong with it."""
    from .route_store import route_file, stage_folders

    this = version_of(paths.app_version())
    if not this:  # a source tree with no version
        return ""
    marks = []
    try:
        marks.append(tomllib.loads((project / f"{project.name}.acrmg").read_text(encoding="utf-8")).get(NEEDS))
    except (OSError, ValueError):
        pass
    for folder in stage_folders(project):
        try:
            marks.append(
                (json.loads(route_file(folder).read_text(encoding="utf-8")).get("properties") or {}).get(NEEDS)
            )
        except (OSError, ValueError, AttributeError):
            pass
    return max((str(m) for m in marks if m and version_of(str(m)) > this), key=version_of, default="")


def refusal(version: str) -> str:
    return (
        f"This project needs ACR Map Generator {version} or newer (this is {paths.app_version()}): it is read-only "
        "here. Update the app to change, build or install it."
    )


def check(project: Path) -> None:
    """Raise NewerProject when the project needs a newer app: before anything of it is changed or built."""
    version = needs(project)
    if version:
        raise NewerProject(refusal(version))


def _rounded(c):
    """Coordinates as the route file is written (lon, lat to 7 decimals), at any depth."""
    if isinstance(c, (list, tuple)):
        if c and isinstance(c[0], (int, float)):
            return [round(float(x), 7) for x in c[:2]]
        return [_rounded(x) for x in c]
    return c


def _where(feature: dict):
    return _rounded((feature.get("geometry") or {}).get("coordinates"))


def _name(feature: dict):
    p = feature["properties"]
    return p["role"], p.get(NAMED_BY.get(p["role"], ""))


def unread(doc: dict, skipped: list[dict]) -> dict:
    """What a route file has that the app does not read: {"top", "stage": its own keys and properties, "features": the
    features it skipped, whole, "read": [(feature, its unknown properties, its unknown keys)] of those it read}."""
    read = []
    for f in doc.get("features") or []:
        if any(f is s for s in skipped):
            continue
        p = f.get("properties") or {}
        props = {k: v for k, v in p.items() if k not in KNOWN_ROLE[p["role"]]}
        read.append((f, props, {k: v for k, v in f.items() if k not in KNOWN_FEATURE}))
    return {
        "top": {k: v for k, v in doc.items() if k not in KNOWN_TOP},
        "stage": {k: v for k, v in (doc.get("properties") or {}).items() if k not in KNOWN_STAGE},
        "features": list(skipped),
        "read": read,
    }


def put_back(doc: dict, kept: dict | None) -> dict:
    """The route file to write with what unread() kept of the one read. Properties go back to the feature they were
    of: the one in the same place, else (moved, redrawn) the only one left of its name. Every feature read takes its
    place, those with nothing unknown too: what was of one deleted does not go to another of its name."""
    if not kept:
        return doc
    left, waiting = list(doc["features"]), list(kept["read"])

    def same_place(x, f):
        return x["properties"]["role"] == f["properties"]["role"] and _where(x) == _where(f)

    for same in (lambda x, f: _name(x) == _name(f) and same_place(x, f), same_place):
        for was in list(waiting):
            new = next((x for x in left if same(x, was[0])), None)
            if new is not None:
                _give(new, *was[1:])
                left = [x for x in left if x is not new]
                waiting = [w for w in waiting if w is not was]
    for f, props, keys in waiting:
        new = [x for x in left if _name(x) == _name(f)]
        if len(new) == 1 and sum(_name(w[0]) == _name(f) for w in waiting) == 1:
            _give(new[0], props, keys)
    doc["features"] += kept["features"]
    doc["properties"].update(kept["stage"])
    doc.update(kept["top"])
    return doc


def _give(feature: dict, props: dict, keys: dict) -> None:
    feature["properties"].update(props)
    feature.update(keys)
