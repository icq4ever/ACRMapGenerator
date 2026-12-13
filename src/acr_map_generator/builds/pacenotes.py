"""The pacenotes of a built stage: the calls for the map, and the store of their edits (the draft, saved versions,
what each was based on)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ..core import manifest
from ..core.curve import arc_length
from ..core.files import read_feature, read_line
from ..core.stage import load_stage
from . import view_cache


def pacenote_view(stage_id: str) -> dict:
    """The co-driver's calls for the map (the app's Pacenotes step): computed from the line the build uses, as the Stage IR
    export does, with the stage file's edits. Each corner with its span (lon, lat), its middle point and the point
    where it is read; the edits themselves (the deleted calls show there)."""
    from ..core.pacenote_words import (
        CHANGES,
        CUTS,
        GRADE_ORDER,
        GRADES,
        LENGTHS,
        PACENOTE_WORDS,
        PLUS_MINUS,
        PRE_WORDS,
        SPECIAL_GRADES,
        modifier_words,
    )
    from ..core.placement import PlacementError, place_timing
    from ..core.stage import PacenoteEdit
    from ..export import stage_ir as ir
    from ..export.pacenotes import make_pacenotes

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {"stage_id": stage_id, "built": False}
    draft = pacenote_draft(stage_id)  # the edits not saved yet, when there are
    in_use = [PacenoteEdit.model_validate(e) for e in draft] if draft is not None else st.config.pacenotes.edits
    feat = read_feature(path)
    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    n = len(cl)
    s = arc_length(cl)
    hw = np.array(feat["properties"].get("half_width_m", np.full(n, 3.0)), dtype=float)
    try:
        plan = place_timing(st, cl[:, :2], s)
    except PlacementError as e:
        return {"stage_id": stage_id, "built": True, "error": str(e)}
    requested = plan.start if plan.start is not None else 0.0
    start, _ = ir.place_start(s, cl, hw, requested, plan.start is not None)
    if plan.finish is not None:
        finish = plan.finish
    else:
        finish = float(s[-1]) - ir.RUN_OUT if s[-1] - ir.RUN_OUT > requested + ir.RUN_OUT else float(s[-1])
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    edits = []
    for k, e in enumerate(in_use):
        x, y = fwd.transform(*e.at)
        edits.append({**e.model_dump(exclude={"at"}), "xy": (float(x), float(y)), "index": k})
    pn = make_pacenotes(cl[:, :2], s, start, finish, 0.0, edits=edits)

    def ll(m) -> list[float]:
        m = np.atleast_1d(np.asarray(m, dtype=float))
        lon, lat = inv.transform(np.interp(m, s, cl[:, 0]), np.interp(m, s, cl[:, 1]))
        return [[round(float(a), 7), round(float(b), 7)] for a, b in zip(lon, lat)]

    # the same places in the Stage IR's frame (x east, z south, metres from its origin), for the 3D drive
    origin = _ir_origin(st)

    def xz(m) -> list[list[float]]:
        if origin is None:
            return []
        m = np.atleast_1d(np.asarray(m, dtype=float))
        x = np.interp(m, s, cl[:, 0]) - origin[0]
        z = -(np.interp(m, s, cl[:, 1]) - origin[1])
        return [[round(float(a), 2), round(float(b), 2)] for a, b in zip(x, z)]

    from ..export.pacenotes import link_words

    link_words(pn["tokens"])  # "into" / "and" between the corners of a call, as the builder says them
    calls = []
    for tok in pn["tokens"]:
        c = {k: v for k, v in tok.items() if k not in ("corner_start_gate", "corner_end_gate")}
        c["read"] = ll(tok["gate_distance"])[0]
        c["read_xz"] = (xz(tok["gate_distance"]) or [None])[0]
        if tok["kind"] in ("corner", "note"):  # a note: words alone, at its place
            a, b = start + tok["corner_start_m"], start + tok["corner_end_m"]
            span = np.linspace(a, b, max(2, int((b - a) / 2) + 1))
            c["coords"] = ll(span)
            c["coords_xz"] = xz(span)
            c["s0_m"], c["s1_m"] = round(a, 1), round(b, 1)  # along the line (as gate_distance): the 3D drive's hint
            c["mid"] = ll((a + b) / 2)[0]
            c["at_m"] = round((a + b) / 2, 1)
        else:
            c["at_m"] = round(float(tok["gate_distance"]), 1)
        calls.append(c)
    # the surface along the road (route.surface and its changes, as the build uses them): one tag where each starts
    surfaces = [
        {"from_m": round(r["from_m"], 1), "surface": r["surface"], "at": ll(r["from_m"])[0]}
        for r in st.surface_runs(0.0, float(s[-1]), cl[:, :2], s)
    ]
    along = np.arange(0, s[-1], 4.0)
    return {
        "stage_id": stage_id,
        "built": True,
        "line": ll(along),
        "line_xz": xz(along),  # empty without a Stage IR
        # the timeline under the map: heights of those points (m) and where the stage starts and ends on it (m)
        "line_z": [round(float(z), 1) for z in np.interp(along, s, cl[:, 2])],
        "start_m": round(float(start), 1),
        "finish_m": round(float(finish), 1),
        "start": ll(start)[0],
        "finish": ll(finish)[0],
        # the stop zone's place (the stage file's stop placemark), where the car stops after the finish; None: none
        "stop_m": round(float(plan.stop), 1) if plan.stop is not None else None,
        "stop": ll(plan.stop)[0] if plan.stop is not None else None,
        "calls": calls,
        "edits": [{**e.model_dump(), "index": k} for k, e in enumerate(in_use)],
        "words": PACENOTE_WORDS,
        # the grades (value: [label, spoken, game token, has a side]), cuts and plus / minus, as the game has them
        "grades": GRADES,
        "special_grades": SPECIAL_GRADES,
        "grade_order": GRADE_ORDER,
        "pre_words": PRE_WORDS,
        # every corner modifier in the order said: value -> [label, spoken, game tokens]; and the shape choices
        "mods": {**modifier_words(), "late": ("Late", "late", ("Late",))},
        "lengths": LENGTHS,
        "changes": CHANGES,
        "cuts": CUTS,
        "plus_minus": PLUS_MINUS,
        "surfaces": surfaces,
        "based_on": (based := pacenote_based_on(stage_id)),  # the named version the edits in use come from
        # the edits shown differ from that version (Keep as version keeps them under a name)
        "changed": _changed_from_version(stage_id, based, in_use),
        "unsaved": draft is not None,  # changes not saved yet (the draft): Save puts them in use
    }


def _ir_origin(st) -> tuple[float, float] | None:
    """The first Stage IR's origin (easting, northing) in the stage's CRS, or None before one is built."""
    for p in view_cache.ir_paths(st):
        if p.exists():
            o = json.loads(p.read_text(encoding="utf-8"))["coordinates"]["origin"]
            return float(o["easting"]), float(o["northing"])
    return None


def pacenote_guess(stage_id: str, lonlat: tuple[float, float]) -> dict:
    """The bend of the line the build uses at a point: a new call's direction and grade (export/pacenotes.guess_corner)."""
    from ..export.pacenotes import guess_corner

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {}
    cl = read_line(path).astype(float)
    s = arc_length(cl)
    x, y = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True).transform(*lonlat)
    return guess_corner(cl[:, :2], s, (float(x), float(y)))


def _norm_edits(edits) -> list[dict]:
    from ..core.stage import PacenoteEdit

    return [PacenoteEdit.model_validate(e).model_dump() for e in edits or []]


def pacenote_draft(stage_id: str) -> list[dict] | None:
    """The pacenote edits not saved yet (<stage>.pacenotes.~draft.json beside the stage file), or None."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return None if data is None else data.get("edits", [])


def pacenote_based_on(stage_id: str) -> str | None:
    """The named version the edits in use are (saved or loaded last), or None. A file written before versions were
    tracked says none: then the version with the same edits, if one has them."""
    from ..core.stage import pacenotes_path, read_pacenote_edits, read_pacenotes_file

    try:
        data = read_pacenotes_file(pacenotes_path(stage_id))
    except ValueError:
        return None
    if data is None:
        return None
    if data.get("based_on"):
        return data["based_on"]
    mine = _norm_edits(data.get("edits"))
    for v in sorted(pacenote_versions(stage_id), key=lambda v: -v["modified"]):
        try:
            if _norm_edits(read_pacenote_edits(stage_id, v["name"])) == mine:
                return v["name"]
        except ValueError:
            continue
    return None


def _changed_from_version(stage_id: str, name: str | None, edits) -> bool:
    """Whether these edits differ from the named version's (no version: whether there are any)."""
    from ..core.stage import read_pacenote_edits

    mine = _norm_edits([e.model_dump() if hasattr(e, "model_dump") else e for e in edits])
    if not name:
        return bool(mine)
    try:
        theirs = read_pacenote_edits(stage_id, name)
    except ValueError:
        return True
    return theirs is None or _norm_edits(theirs) != mine


def change_pacenote_edits(stage_id: str, edits: list[dict]) -> Path | None:
    """An edit in the app: into the edits not saved yet (the draft, <stage>.pacenotes.~draft.json), for the app's one
    Save (save_pacenote_drafts) to put in use. Back to the edits in use (Ctrl+Z): the draft goes, None."""
    from ..core.stage import load_stage

    if _norm_edits(edits) == _norm_edits(load_stage(stage_id).config.pacenotes.edits):
        discard_pacenote_draft(stage_id)
        return None
    return set_pacenote_edits(stage_id, edits, draft=True)


def revert_pacenotes(stage_id: str) -> None:
    """Back to the named version the edits in use come from; a draft goes too. Raises without one (there is
    nothing to go back to: Ctrl+Z undoes a change)."""
    name = pacenote_based_on(stage_id)
    if not name:
        raise ValueError("no named version to go back to: Save as keeps one")
    load_pacenote_version(stage_id, name)


def discard_pacenote_draft(stage_id: str) -> None:
    """The edits not saved are dropped: the saved ones show again."""
    from ..core.stage import pacenotes_draft_path

    pacenotes_draft_path(stage_id).unlink(missing_ok=True)


def save_pacenotes(stage_id: str, name: str) -> Path:
    """Save: the edits shown (the draft, else the ones in use) written as the named version
    <stage>.pacenotes.<name>.json (new, or over it) and put in use (<stage>.pacenotes.json, which the build
    reads); the draft goes."""
    from ..core.stage import load_stage

    edits = pacenote_draft(stage_id)
    if edits is None:
        edits = [e.model_dump() for e in load_stage(stage_id).config.pacenotes.edits]
    out = set_pacenote_edits(stage_id, edits, name=name)
    set_pacenote_edits(stage_id, edits, based_on=name)
    discard_pacenote_draft(stage_id)
    return out


def set_pacenote_edits(
    stage_id: str, edits: list[dict], name: str | None = None, based_on: str | None = None, draft: bool = False
) -> Path:
    """Write the stage's pacenote edits (each {at: [lon, lat], severity?, direction?, cut?, plus_minus?, extras?, delete?,
    add?}) to <stage>.pacenotes.json beside its stage file, the ones in use (the next Stage IR export applies them;
    based_on names the version they are), or, with a name, to a named version, <stage>.pacenotes.<name>.json, or
    with draft, to the edits not saved yet (<stage>.pacenotes.~draft.json). Edits still in the stage file
    ([[pacenotes.edits]], the earlier place) move out of it."""
    from ..core.files import write_atomic
    from ..core.pacenote_words import PRE_WORDS
    from ..core.stage import PacenoteEdit, pacenotes_draft_path, pacenotes_path, parse_stage_file, stage_path
    from ..process.route_import import replace_blocks

    checked = [PacenoteEdit.model_validate(e) for e in edits]
    if draft:
        based_on = pacenote_based_on(stage_id)
    rows = []
    for e in checked:
        d = {"at": [round(e.at[0], 7), round(e.at[1], 7)]}
        d.update({k: v for k, v in e.model_dump(exclude={"at"}).items() if v not in (None, False, [])})
        if not e.pre and any(w in PRE_WORDS for w in e.extras):  # a warning put after: read back as it is
            d["pre"] = []
        rows.append("    " + json.dumps(d, ensure_ascii=False))
    head = {
        "schema": "acrmg/pacenotes",
        "version": 1,
        "stage": stage_id,
        **({"name": name} if name else {}),
        **({"based_on": based_on} if based_on and not name else {}),
        **({"draft": True} if draft else {}),
        "note": "The co-driver's calls changed by hand (the app's Pacenotes step): the corner at each point.",
    }
    body = "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in head.items())
    edits_text = ("\n" + ",\n".join(rows) + "\n  ") if rows else ""
    text = "{\n" + body + '  "edits": [' + edits_text + "]\n}\n"
    out = pacenotes_draft_path(stage_id) if draft else pacenotes_path(stage_id, name)
    write_atomic(out, text)
    if name is None and not draft:  # the earlier place: [[pacenotes.edits]] in the stage file goes
        path = stage_path(stage_id)
        toml = path.read_text(encoding="utf-8")
        if "[[pacenotes." in toml:
            new = replace_blocks(toml, {"pacenotes": ""}).rstrip("\n") + "\n"
            parse_stage_file(new, path)
            write_atomic(path, new)
    return out


def pacenote_versions(stage_id: str) -> list[dict]:
    """The named versions of a stage's pacenote edits: [{name, edits (count), modified}]."""
    from ..core.stage import stage_path

    out = []
    path = stage_path(stage_id)
    if path is None:
        return out
    prefix = f"{path.stem}.pacenotes."
    for f in sorted(path.parent.glob(f"{prefix}*.json")):
        name = f.name[len(prefix) : -len(".json")]
        if not name or name.startswith("~"):  # ~draft: the edits not saved yet
            continue
        try:
            n = len(json.loads(f.read_text(encoding="utf-8")).get("edits", []))
        except (OSError, ValueError):
            n = None
        out.append({"name": name, "edits": n, "modified": f.stat().st_mtime})
    return out


def load_pacenote_version(stage_id: str, name: str) -> Path:
    """Put a named version in use: its edits become the stage's (<stage>.pacenotes.json); the edits not saved
    (the draft) go."""
    from ..core.stage import read_pacenote_edits

    edits = read_pacenote_edits(stage_id, name)
    if edits is None:
        raise FileNotFoundError(f"no pacenote version {name!r} for {stage_id}")
    out = set_pacenote_edits(stage_id, edits, based_on=name)
    discard_pacenote_draft(stage_id)
    return out


def delete_pacenote_version(stage_id: str, name: str) -> None:
    """A named version deleted (<stage>.pacenotes.<name>.json). The edits in use stay as they are; when they came from
    that version they no longer name it (Back has nothing to go back to until a version is kept again)."""
    from ..core.stage import pacenotes_path, read_pacenotes_file

    path = pacenotes_path(stage_id, name)
    if not path.exists():
        raise FileNotFoundError(f"no pacenote version {name!r} for {stage_id}")
    path.unlink()
    data = read_pacenotes_file(pacenotes_path(stage_id))
    if data is not None and data.get("based_on") == name:
        set_pacenote_edits(stage_id, data.get("edits", []))


def save_pacenote_drafts(stage_ids: list[str]) -> list[str]:
    """The app's Save (Ctrl+S), for the pacenotes: each of these stages' edits not saved yet (a draft) put in use and
    written over the named version they come from, when there is one (Save as writes a new one). Returns the stage
    ids."""
    from ..core.stage import pacenotes_draft_path, stage_exists

    done = []
    for sid in stage_ids:
        if not stage_exists(sid) or not pacenotes_draft_path(sid).exists():
            continue
        edits, based = pacenote_draft(sid) or [], pacenote_based_on(sid)
        if based:
            set_pacenote_edits(sid, edits, name=based)
        set_pacenote_edits(sid, edits, based_on=based)
        discard_pacenote_draft(sid)
        done.append(sid)
    return done


def unsaved_pacenotes() -> list[str]:
    """The stages with pacenote edits not saved (a draft)."""
    from ..core.stage import stage_files

    return sorted(sid for sid, f in stage_files().items() if f.with_name(f"{f.stem}.pacenotes.~draft.json").exists())
