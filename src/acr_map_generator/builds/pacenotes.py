"""The pacenotes of a built stage: the calls for the map, and the store of their edits (the ones in use, and the draft
of the changes not saved yet)."""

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


def pacenote_view(stage_id: str, variant: str | None = None) -> dict:
    """The co-driver's calls for the map (the app's Pacenotes step): computed from the line the build uses, as the Stage IR
    export does, with the stage file's edits. Each corner with its span (lon, lat), its middle point and the point
    where it is read; the edits themselves (the deleted calls show there). variant: one of the stage's [[variants]] (by
    name) instead of the full stage: its line as it is driven (turned round for the other direction), from its start to its
    finish, with its own edits (and, driven the same way, the full stage's under them, as export/variants.py has it)."""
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
    from ..core.placement import PlacementError, TimingPlan, place_timing
    from ..core.stage import PacenoteEdit
    from ..export import stage_ir as ir
    from ..export.pacenotes import make_pacenotes, road_grip

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {"stage_id": stage_id, "built": False}
    draft = pacenote_draft(stage_id)  # the edits not saved yet, when there are
    in_use = [PacenoteEdit.model_validate(e) for e in draft] if draft is not None else st.config.pacenotes.edits
    crests = pacenote_crests(stage_id, st)
    drives = [{"name": v.name, "title": v.title, "reverse": v.reverse} for v in st.config.variants]
    # "variants": the stage's other ways to drive it ([[variants]]), each one's calls its own
    built = {"stage_id": stage_id, "built": True, "variants": drives}
    mine = next((v for v in st.config.variants if v.name == variant), None)
    if variant and mine is None:
        return {**built, "error": f"no variant {variant!r}"}
    feat = read_feature(path)
    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    n = len(cl)
    s = arc_length(cl)
    hw = np.array(feat["properties"].get("half_width_m", np.full(n, 3.0)), dtype=float)
    try:
        plan = place_timing(st, cl[:, :2], s)
    except PlacementError as e:
        return {**built, "error": str(e)}
    requested = plan.start if plan.start is not None else 0.0
    start, _ = ir.place_start(s, cl, hw, requested, plan.start is not None)
    finish = plan.finish if plan.finish is not None else ir.default_finish(float(s[-1]), requested)
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    runs = st.surface_runs(0.0, float(s[-1]), cl[:, :2], s)
    stop = plan.stop
    base = []  # a variant driven the same way: the full stage's edits, under its own (no index: not its own to change)
    if mine is not None:
        try:
            kept = ir.kept_road(float(s[-1]), start, finish, plan.start is not None, stop)
            cl, hw, s, at = _variant_drive(st, mine, cl, hw, s, TimingPlan(start, [], finish, stop), kept)
        except PlacementError as e:
            return {**built, "error": str(e)}
        start, finish, stop = at["start"], at["finish"], at.get("stop")
        if mine.reverse:
            from ..export.variants import reversed_runs

            runs = reversed_runs(runs, float(s[-1]))
        else:
            base = [{**e.model_dump(exclude={"at"}), "xy": fwd.transform(*e.at)} for e in in_use]
        in_use = [PacenoteEdit.model_validate(e) for e in variant_edits(stage_id, st).get(mine.name, [])]
    edits = list(base)
    for k, e in enumerate(in_use):
        x, y = fwd.transform(*e.at)
        edits.append({**e.model_dump(exclude={"at"}), "xy": (float(x), float(y)), "index": k})
    z = cl[:, 2] if crests else None
    pn = make_pacenotes(
        cl[:, :2], s, start, finish, 0.0, edits=edits, z=z, grip=road_grip(runs, s), gentle=crests
    )  # fmt: skip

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
    surfaces = [{"from_m": round(r["from_m"], 1), "surface": r["surface"], "at": ll(r["from_m"])[0]} for r in runs]
    along = np.arange(0, s[-1], 4.0)
    return {
        **built,
        "line": ll(along),
        "line_xz": xz(along),  # empty without a Stage IR
        # the timeline under the map: heights of those points (m) and where the stage starts and ends on it (m)
        "line_z": [round(float(z), 1) for z in np.interp(along, s, cl[:, 2])],
        "start_m": round(float(start), 1),
        "finish_m": round(float(finish), 1),
        "start": ll(start)[0],
        "finish": ll(finish)[0],
        # the stop zone's place (the stage file's stop placemark), where the car stops after the finish; None: none
        "stop_m": round(float(stop), 1) if stop is not None else None,
        "stop": ll(stop)[0] if stop is not None else None,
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
        "crests": crests,  # crests and jumps among the automatic calls (not in calls edited before there were any)
        "versions": pacenote_versions(stage_id),  # the list: this one's name and place, and the others
        "unsaved": draft is not None,  # changes not saved yet (the draft): Save puts them in use
        "variant": None if mine is None else {"name": mine.name, "title": mine.title, "reverse": mine.reverse},
    }


def _variant_drive(st, v, cl, hw, s, main, built: tuple[float, float]):
    """A variant on the line the build uses (cl, hw, s; main, built: the full stage's points and the road built, on it):
    the line as the variant is driven (turned round for the other direction), its half widths and metres, and its points
    along it {start, split 1.., finish, stop?} (core/variants.place)."""
    from ..core.variants import place

    if v.reverse:
        cl, hw, s = cl[::-1].copy(), hw[::-1].copy(), s[-1] - s[::-1]
    return cl, hw, s, place(st, v, cl[:, :2], s, main, built)


def _ir_origin(st) -> tuple[float, float] | None:
    """The first Stage IR's origin (easting, northing) in the stage's CRS, or None before one is built."""
    for p in view_cache.ir_paths(st):
        if p.exists():
            o = json.loads(p.read_text(encoding="utf-8"))["coordinates"]["origin"]
            return float(o["easting"]), float(o["northing"])
    return None


def pacenote_guess(stage_id: str, lonlat: tuple[float, float], variant: str | None = None) -> dict:
    """The bend of the line the build uses at a point: a new call's direction and grade (export/pacenotes.guess_corner);
    variant: the [[variants]] one it is for, whose direction is the other way when it is driven from the end."""
    from ..export.pacenotes import guess_corner

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {}
    cl = read_line(path).astype(float)
    s = arc_length(cl)
    x, y = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True).transform(*lonlat)
    if any(v.name == variant and v.reverse for v in st.config.variants):
        cl = cl[::-1].copy()
        s = arc_length(cl)
    return guess_corner(cl[:, :2], s, (float(x), float(y)))


KEEP = object()  # set_pacenote_edits: the other versions stay as they are
MAX_VERSIONS = 20


def pacenote_versions(stage_id: str) -> dict:
    """The stage's versions of its calls (the app's list): {"name": of the one in use ("": none given), "at": its place
    in the list, "others": [{"name", "edits", "crests"}, ...]}, from the edits not saved yet when there are, else the
    saved ones. The build reads the one in use only."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return _saved_versions(stage_id) if data is None else _norm_versions(data)


def _saved_versions(stage_id: str) -> dict:
    from ..core.stage import pacenotes_path, read_pacenotes_file

    return _norm_versions(read_pacenotes_file(pacenotes_path(stage_id)))


def _norm_versions(v: dict | None) -> dict:
    v = v or {}
    others = [
        {"name": str(o.get("name") or ""), "edits": _norm_edits(o.get("edits")), "crests": _crests_of(o)}
        for o in v.get("others") or []
    ]
    if len(others) >= MAX_VERSIONS:
        raise ValueError(f"{MAX_VERSIONS} versions of a stage's pacenotes at most")
    return {
        "name": str(v.get("name") or ""),
        "at": min(max(int(v.get("at") or 0), 0), len(others)),
        "others": others,
    }


def _crests_of(data: dict) -> bool:
    from ..core.stage import PacenotesConfig

    return PacenotesConfig.model_validate({k: data[k] for k in ("edits", "crests") if k in data}).crests


def pacenote_crests(stage_id: str, st=None) -> bool:
    """Whether the stage's automatic calls have crests and jumps: of the edits not saved yet when there are, else of
    the ones in use (core/stage.py PacenotesConfig.crests). st: the stage, when the caller has it loaded."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return (st or load_stage(stage_id)).config.pacenotes.crests if data is None else _crests_of(data)


def _norm_edits(edits) -> list[dict]:
    from ..core.stage import PacenoteEdit

    return [PacenoteEdit.model_validate(e).model_dump() for e in edits or []]


def variant_edits(stage_id: str, st=None) -> dict[str, list[dict]]:
    """Each variant's calls changed by hand ({name: edits}): of the edits not saved yet when there are, else the ones in use
    (the pacenotes file's "variants", else the stage file's [[variants.pacenotes]]). st: the stage, when the caller has it
    loaded."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return _saved_variant_edits(st or load_stage(stage_id)) if data is None else _norm_variants(data.get("variants"))


def _saved_variant_edits(st) -> dict[str, list[dict]]:
    return {v.name: [e.model_dump() for e in v.pacenotes] for v in st.config.variants}


def _norm_variants(variants: dict | None) -> dict[str, list[dict]]:
    return {str(k): _norm_edits(v) for k, v in (variants or {}).items()}


def change_variant_pacenote_edits(stage_id: str, name: str, edits: list[dict]) -> Path | None:
    """A variant's calls changed in the app (the Pacenotes step showing it): into the edits not saved yet, as
    change_pacenote_edits; the full stage's edits, its versions and its crests stay as they are."""
    st = load_stage(stage_id)
    if name not in {v.name for v in st.config.variants}:
        raise ValueError(f"{stage_id}: no variant {name!r}")
    draft = pacenote_draft(stage_id)
    full = draft if draft is not None else [e.model_dump() for e in st.config.pacenotes.edits]
    return change_pacenote_edits(stage_id, full, variants={**variant_edits(stage_id, st), name: edits}, st=st)


def pacenote_draft(stage_id: str) -> list[dict] | None:
    """The pacenote edits not saved yet (<stage>.pacenotes.~draft.json beside the stage file), or None."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return None if data is None else data.get("edits", [])


def change_pacenote_edits(
    stage_id: str, edits: list[dict], versions=KEEP, crests=KEEP, variants=KEEP, st=None
) -> Path | None:
    """An edit in the app: into the edits not saved yet (the draft, <stage>.pacenotes.~draft.json), for the app's one
    Save (save_pacenote_drafts) to put in use. Back to the edits in use (Ctrl+Z): the draft goes, None. variants: each
    variant's edits ({name: edits}, variant_edits). st: the stage, when the caller has it loaded."""
    st = st or load_stage(stage_id)
    versions = pacenote_versions(stage_id) if versions is KEEP else _norm_versions(versions)
    crests = pacenote_crests(stage_id, st) if crests is KEEP else bool(crests)
    variants = variant_edits(stage_id, st) if variants is KEEP else _norm_variants(variants)
    saved = st.config.pacenotes
    same = _norm_edits(edits) == _norm_edits(saved.edits) and crests == saved.crests
    if same and versions == _saved_versions(stage_id) and variants == _saved_variant_edits(st):
        discard_pacenote_draft(stage_id)
        return None
    return set_pacenote_edits(stage_id, edits, draft=True, versions=versions, crests=crests, variants=variants)


def discard_pacenote_draft(stage_id: str) -> None:
    """The edits not saved are dropped: the saved ones show again."""
    from ..core.stage import pacenotes_draft_path

    pacenotes_draft_path(stage_id).unlink(missing_ok=True)


def set_pacenote_edits(
    stage_id: str, edits: list[dict], draft: bool = False, versions=KEEP, crests=KEEP, variants=KEEP
) -> Path:
    """Write the stage's pacenote edits (each {at: [lon, lat], severity?, direction?, cut?, plus_minus?, extras?, no_words?,
    delete?, add?}) to <stage>.pacenotes.json beside its stage file, the ones in use (the next Stage IR export applies them), or
    with draft, to the edits not saved yet (<stage>.pacenotes.~draft.json). Edits still in the stage file
    ([[pacenotes.edits]], the earlier place) move out of it. versions: the list of versions (pacenote_versions),
    None for none but this. crests: crests and jumps among the automatic calls. variants: each [[variants]] one's edits
    ({name: edits}, variant_edits), written for all of them: they take the place of the stage file's [[variants.pacenotes]]."""
    from ..core.files import write_atomic
    from ..core.pacenote_words import PRE_WORDS
    from ..core.stage import PacenoteEdit, pacenotes_draft_path, pacenotes_path, parse_stage_file, stage_path
    from ..process.route_import import replace_blocks

    def rows_of(edits, indent: int = 2) -> str:
        pad = " " * indent
        rows = []
        for e in [PacenoteEdit.model_validate(e) for e in edits]:
            d = {"at": [round(e.at[0], 7), round(e.at[1], 7)]}
            d.update({k: v for k, v in e.model_dump(exclude={"at"}).items() if v not in (None, False, [])})
            if not e.pre and any(w in PRE_WORDS for w in e.extras):  # a warning put after: read back as it is
                d["pre"] = []
            rows.append(f"{pad}  " + json.dumps(d, ensure_ascii=False))
        return ("\n" + ",\n".join(rows) + f"\n{pad}") if rows else ""

    versions = pacenote_versions(stage_id) if versions is KEEP else _norm_versions(versions)
    crests = pacenote_crests(stage_id) if crests is KEEP else bool(crests)
    variants = variant_edits(stage_id) if variants is KEEP else _norm_variants(variants)
    head = {
        "schema": "acrmg/pacenotes",
        "version": 1,
        "stage": stage_id,
        **({"draft": True} if draft else {}),
        "note": "The co-driver's calls changed by hand (the app's Pacenotes step): the corner at each point.",
        "crests": crests,
    }
    body = "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in head.items())
    text = "{\n" + body + '  "edits": [' + rows_of(edits) + "]"
    if versions["name"]:
        text += f',\n  "name": {json.dumps(versions["name"], ensure_ascii=False)}'
    if versions["others"]:  # the versions not in use: the build does not read them
        text += f',\n  "at": {versions["at"]},\n  "others": ['
        text += ", ".join(
            f'{{"name": {json.dumps(o["name"], ensure_ascii=False)}, "crests": {json.dumps(o["crests"])}, "edits": ['
            + rows_of(o["edits"])
            + "]}"
            for o in versions["others"]
        )
        text += "]"
    if variants:  # each variant's own (export/variants.py): not part of the versions
        text += (
            ',\n  "variants": {'
            + ",".join(f"\n    {json.dumps(k)}: [{rows_of(v, 4)}]" for k, v in sorted(variants.items()))
            + "\n  }"
        )
    text += "\n}\n"
    out = pacenotes_draft_path(stage_id) if draft else pacenotes_path(stage_id)
    write_atomic(out, text)
    if not draft:  # the earlier place: [[pacenotes.edits]] in the stage file goes
        path = stage_path(stage_id)
        toml = path.read_text(encoding="utf-8")
        if "[[pacenotes." in toml:
            new = replace_blocks(toml, {"pacenotes": ""}).rstrip("\n") + "\n"
            parse_stage_file(new, path)
            write_atomic(path, new)
    return out


def save_pacenote_drafts(stage_ids: list[str]) -> list[str]:
    """The app's Save, for the pacenotes: each of these stages' edits not saved yet (a draft) put in use. Returns the
    stage ids."""
    from ..core.stage import pacenotes_draft_path, stage_exists

    done = []
    for sid in stage_ids:
        if not stage_exists(sid) or not pacenotes_draft_path(sid).exists():
            continue
        set_pacenote_edits(sid, pacenote_draft(sid) or [])
        discard_pacenote_draft(sid)
        done.append(sid)
    return done


def unsaved_pacenotes() -> list[str]:
    """The stages with pacenote edits not saved (a draft)."""
    from ..core.stage import stage_files

    return sorted(sid for sid, f in stage_files().items() if f.with_name(f"{f.stem}.pacenotes.~draft.json").exists())
