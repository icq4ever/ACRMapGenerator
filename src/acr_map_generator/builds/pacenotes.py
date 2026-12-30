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
    finish, with its own edits (and under them the full stage's, or driven the other way those of the stage's reverse, as
    export/variants.py has it)."""
    from ..core.pacenote_words import (
        CHANGES,
        CUTS,
        GRADE_ORDER,
        GRADES,
        LENGTHS,
        PACENOTE_WORDS,
        PLUS_MINUS,
        PRE_WORDS,
        RULES,
        SPECIAL_GRADES,
        modifier_words,
    )
    from ..core.placement import PlacementError, TimingPlan
    from ..core.stage import PacenoteEdit
    from ..export import stage_ir as ir
    from ..export.pacenotes import make_pacenotes, road_grip, snowy
    from ..export.road_hints import add_hints

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {"stage_id": stage_id, "built": False}
    draft = pacenote_draft(stage_id)  # the edits not saved yet, when there are
    in_use = [PacenoteEdit.model_validate(e) for e in draft] if draft is not None else st.config.pacenotes.edits
    rules = pacenote_rules(stage_id, st)
    shown = app_variants(st)
    drives = [{"name": v.name, "title": v.title, "reverse": v.reverse} for v in shown]
    # "variants": the stage's other ways to drive it ([[variants]]), each one's calls its own
    built = {"stage_id": stage_id, "built": True, "variants": drives}
    mine = next((v for v in shown if v.name == variant), None)
    if variant and mine is None:
        return {**built, "error": f"no variant {variant!r}"}
    feat = read_feature(path)
    try:
        cl, hw, s, plan, start, finish = _timed_road(st, feat)
    except PlacementError as e:
        return {**built, "error": str(e)}
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    runs = st.surface_runs(0.0, float(s[-1]), cl[:, :2], s)
    stop, splits = plan.stop, plan.splits
    base = []  # the edits a variant takes, under its own (no index: not its own to change)
    if mine is not None:
        try:
            kept = ir.kept_road(float(s[-1]), start, finish, plan.start is not None, stop)
            main = TimingPlan(start, [], finish, stop)
            turned = _full_turned(st, shown, cl, hw, s, main, kept) if mine.reverse else None
            cl, hw, s, at = _variant_drive(st, mine, cl, hw, s, main, kept)
        except PlacementError as e:
            return {**built, "error": str(e)}
        start, finish, stop = at["start"], at["finish"], at.get("stop")
        splits = [m for name, m in at.items() if name.startswith("split")]
        if mine.reverse:
            from ..export.variants import reversed_runs

            runs = reversed_runs(runs, float(s[-1]))
        own = {k: [PacenoteEdit.model_validate(e) for e in v] for k, v in variant_edits(stage_id, st).items()}
        if mine.reverse:  # the stage's reverse has its own alone
            in_use = own.get(turned.name, []) if turned is not None and turned is not mine else []
        # those outside its start and finish are not its calls (export/pacenotes.apply_edits)
        base = [{**e.model_dump(exclude={"at"}), "xy": fwd.transform(*e.at), "inherited": True} for e in in_use]
        in_use = own.get(mine.name, [])
    edits = list(base)
    for k, e in enumerate(in_use):
        x, y = fwd.transform(*e.at)
        edits.append({**e.model_dump(exclude={"at"}), "xy": (float(x), float(y)), "index": k})
    z = cl[:, 2] if rules else None
    grip = road_grip(runs, s)
    pn = make_pacenotes(
        cl[:, :2], s, start, finish, 0.0, edits=edits, z=z, grip=grip, gentle=rules > 0, rules=rules,
        close=_close_along(st, cl[:, :2], s) if rules >= 2 else [], runs=runs,
    )  # fmt: skip
    hints = []
    if rules >= 2:
        width = _road_width(st, path, feat)
        slope, doubtful = (
            np.array(feat["properties"].get(k, np.zeros(len(width)))) for k in ("crossfall", "low_confidence")
        )
        slope = np.where(doubtful > 0, np.nan, slope)
        if mine is not None and mine.reverse:
            width, slope = width[::-1], -slope[::-1]
        hints = add_hints(pn["tokens"], cl[:, :2], s, start, finish, grip, width, slope, edits)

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
        "splits_m": sorted(round(float(m), 1) for m in splits),  # those given: empty without any
        "start": ll(start)[0],
        "finish": ll(finish)[0],
        # the stop zone's place (the stage file's stop placemark), where the car stops after the finish; None: none
        "stop_m": round(float(stop), 1) if stop is not None else None,
        "stop": ll(stop)[0] if stop is not None else None,
        # a variant: where its road ends, as its build cuts it (its finish or stop and the run-out after it), the 3D
        # drive's end on the full stage's line; None for the full stage (its Stage IR's line ends there)
        "end_m": None if mine is None else round(min(float(s[-1]), (finish if stop is None else stop) + ir.RUN_OUT), 1),
        "calls": calls,
        # words the road suggests where there is no call (export/road_hints.py); those at a call are in it, "suggest_words"
        "hints": [{**h, "at": ll(h["at_m"])[0]} for h in hints],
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
        "rules": rules,  # the automatic calls' rules (core/pacenote_words.py RULES): calls edited before keep theirs
        # changed by hand under earlier rules than the latest, which would call some of its road otherwise
        "older": rules < RULES and bool(in_use) and (rules == 0 or not snowy(grip).all()),
        "versions": pacenote_versions(stage_id),  # the list: this one's name and place, and the others
        "memo": pacenote_memo(stage_id),  # the note before the stage, printed under the header
        "unsaved": draft is not None,  # changes not saved yet (the draft): Save puts them in use
        "variant": None if mine is None else {"name": mine.name, "title": mine.title, "reverse": mine.reverse},
        # a variant built (its own stage.json): the 3D drive goes on its road, as Build's does; None for the full stage
        "drive_built": None if mine is None else _drive_built(st, mine.name),
    }


def app_variants(st) -> list:
    """The stage's [[variants]] (st: the stage as saved, already read) as 1 · Route has them now: with its changes not
    saved yet (the Terrain draft), so the Pacenotes step lists a variant added there before Save and no longer one
    removed."""
    from ..core.stage import with_terrain_draft

    return with_terrain_draft(st).config.variants


def _variant_drive(st, v, cl, hw, s, main, built: tuple[float, float]):
    """A variant on the line the build uses (cl, hw, s; main, built: the full stage's points and the road built, on it):
    the line as the variant is driven (turned round for the other direction), its half widths and metres, and its points
    along it {start, split 1.., finish, stop?} (core/variants.place)."""
    from ..core.variants import place

    if v.reverse:
        cl, hw, s = cl[::-1].copy(), hw[::-1].copy(), s[-1] - s[::-1]
    return cl, hw, s, place(st, v, cl[:, :2], s, main, built)


def _timed_road(st, feat: dict) -> tuple:
    """The stage's line (feat: the centreline feature) with its start and finish as the build places them: the line, its
    half widths, its distances, the timing (core/placement.place_timing; PlacementError when a mark is off the road), the
    start and the finish."""
    from ..core.placement import place_timing
    from ..export import stage_ir as ir

    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    s = arc_length(cl)
    hw = np.array(feat["properties"].get("half_width_m", np.full(len(cl), 3.0)), dtype=float)
    plan = place_timing(st, cl[:, :2], s)
    requested = plan.start if plan.start is not None else 0.0
    start, _ = ir.place_start(s, cl, hw, requested, plan.start is not None)
    finish = plan.finish if plan.finish is not None else ir.default_finish(float(s[-1]), requested)
    return cl, hw, s, plan, start, finish


def pacenote_carried(stage_id: str) -> dict:
    """The full stage's edits in use (the draft's, when there are) for the latest automatic calls instead of the ones they
    were made on (export/pacenotes.carry_edits): {"edits", "look": [m along the line, ...] the places to look at by
    hand}. Changes nothing: the app makes a version of them."""
    from ..core.stage import PacenoteEdit
    from ..export.pacenotes import carry_edits, road_grip

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        raise ValueError(f"{stage_id}: no road line yet")
    cl, _, s, _, start, finish = _timed_road(st, read_feature(path))
    draft = pacenote_draft(stage_id)
    edits = [PacenoteEdit.model_validate(e) for e in draft] if draft is not None else st.config.pacenotes.edits
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    there = [{**e.model_dump(), "xy": tuple(float(v) for v in fwd.transform(*e.at))} for e in edits]
    points = {e["xy"] for e in there}
    runs = st.surface_runs(0.0, float(s[-1]), cl[:, :2], s)
    was = pacenote_rules(stage_id, st)
    out, look = carry_edits(cl[:, :2], s, start, finish, there, cl[:, 2], road_grip(runs, s), was, runs)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    for e in out:
        xy = e.pop("xy")
        if xy not in points:  # moved onto its corner
            e["at"] = tuple(round(float(v), 7) for v in inv.transform(*xy))
    return {"edits": _norm_edits(out), "look": look}


def _full_turned(st, shown, cl, hw, s, main, built: tuple[float, float]):
    """The variant that is the stage's reverse (core/variants.full_turned), or None; as _variant_drive."""
    from ..core.placement import PlacementError
    from ..core.variants import full_turned

    def at(v):
        try:
            return _variant_drive(st, v, cl, hw, s, main, built)[3]
        except PlacementError:
            return None

    return full_turned(((v, at(v)) for v in shown if v.reverse), main, built, float(s[-1]))


_WIDTH: dict[Path, tuple] = {}  # a centreline -> (the files it was worked out from, the road's width along it)


def _road_width(st, path: Path, feat: dict) -> np.ndarray:
    """The road's width along the centreline (path; feat: its feature), as the build has it. Kept until either file
    changes: crossing the edges drawn by hand takes over half a second on a long stage."""
    from ..core.route_store import route_file
    from ..process.centreline import stage_edges

    pkg = st.config.export.package
    key = (_stamp(path), _stamp(route_file(st.path.parent)), pkg and pkg.road_width)
    if _WIDTH.get(path, (None,))[0] != key:
        _WIDTH[path] = (key, sum(stage_edges(st, feat)))
    return _WIDTH[path][1]


def _stamp(path: Path) -> tuple[int, int] | None:
    """What tells a file has been written again; None: there is none."""
    if not path.is_file():
        return None
    file = path.stat()
    return file.st_mtime_ns, file.st_size


def _close_along(st, line: np.ndarray, s: np.ndarray) -> list[tuple[float, int, float]]:
    """What stands right at the road's edge in the last Stage IR (export/close_objects.py), along the line as it is
    driven: [(m, side: 1 left / -1 right, m from the edge)]. None before one is built."""
    from scipy.spatial import cKDTree

    path = next((p for p in view_cache.ir_paths(st) if p.exists()), None)
    c = path and view_cache.ir_close(path)
    if not c or not len(c["gap"]):
        return []
    away, i = cKDTree(line).query(c["at"])
    same = (np.gradient(line, axis=0)[i] * c["ahead"]).sum(1) > 0  # a variant may drive it the other way
    side = np.where(same, c["side"], -c["side"])
    on = away < CLOSE_LINE_M
    return [(float(m), int(a), float(g)) for m, a, g in zip(s[i][on], side[on], c["gap"][on], strict=True)]


CLOSE_LINE_M = 3.0  # m: the line has moved further than this from the built road: what stood there says nothing


def _ir_origin(st) -> tuple[float, float] | None:
    """The first Stage IR's origin (easting, northing) in the stage's CRS, or None before one is built."""
    for p in view_cache.ir_paths(st):
        if p.exists():
            return view_cache.ir_origin(p)
    return None


def _drive_built(st, name: str) -> bool:
    """Whether Build made the [[variants]] one's own stage.json beside the first Stage IR (map_views.drive_file): the
    3D drive then goes on its road, either way."""
    from .map_views import drive_file

    for p in view_cache.ir_paths(st):
        if p.exists():
            return drive_file(p, {"variants": view_cache.ir_variants(p)}, name) is not None
    return False


def pacenote_guess(stage_id: str, lonlat: tuple[float, float], variant: str | None = None) -> dict:
    """The bend of the line the build uses at a point: a new call's direction and grade (export/pacenotes.guess_corner);
    variant: the [[variants]] one it is for, whose direction is the other way when it is driven from the end."""
    from ..export.pacenotes import guess_corner, road_grip

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    if path is None or not path.exists():
        return {}
    cl = read_line(path).astype(float)
    s = arc_length(cl)
    grip = road_grip(st.surface_runs(0.0, float(s[-1]), cl[:, :2], s), s)
    x, y = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True).transform(*lonlat)
    if any(v.name == variant and v.reverse for v in app_variants(st)):
        cl = cl[::-1].copy()
        s = arc_length(cl)
        grip = grip[::-1]
    return guess_corner(cl[:, :2], s, (float(x), float(y)), grip, pacenote_rules(stage_id, st))


KEEP = object()  # set_pacenote_edits: the other versions stay as they are
MAX_VERSIONS = 20


def pacenote_versions(stage_id: str) -> dict:
    """The stage's versions of its calls (the app's list): {"name": of the one in use ("": none given), "at": its place
    in the list, "others": [{"name", "edits", "rules"}, ...]}, from the edits not saved yet when there are, else the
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
        {"name": str(o.get("name") or ""), "edits": _norm_edits(o.get("edits")), "rules": _rules_of(o)}
        for o in v.get("others") or []
    ]
    if len(others) >= MAX_VERSIONS:
        raise ValueError(f"{MAX_VERSIONS} versions of a stage's pacenotes at most")
    return {
        "name": str(v.get("name") or ""),
        "at": min(max(int(v.get("at") or 0), 0), len(others)),
        "others": others,
    }


def _rules_of(data: dict) -> int:
    from ..core.stage import PacenotesConfig

    return PacenotesConfig.model_validate({k: data[k] for k in ("edits", "crests", "rules") if k in data}).rules


def _norm_rules(rules: int | None) -> int:
    from ..core.pacenote_words import RULES

    return RULES if rules is None else min(max(int(rules), 0), RULES)


def pacenote_rules(stage_id: str, st=None) -> int:
    """The rules of the stage's automatic calls (core/pacenote_words.py RULES): of the edits not saved yet when there are,
    else of the ones in use (core/stage.py PacenotesConfig.rules). st: the stage, when the caller has it loaded."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return (st or load_stage(stage_id)).config.pacenotes.rules if data is None else _rules_of(data)


MEMO_MAX = 600  # characters: a few lines under the printed notes' header


def pacenote_memo(stage_id: str) -> str:
    """The stage's note before the stage ("remember the wet patch after the fence"), printed under the header of its
    pacenotes: one per stage, whichever version is in use. Of the edits not saved yet when there are, else saved."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return _saved_memo(stage_id) if data is None else _norm_memo(data.get("memo"))


def _saved_memo(stage_id: str) -> str:
    from ..core.stage import pacenotes_path, read_pacenotes_file

    return _norm_memo((read_pacenotes_file(pacenotes_path(stage_id)) or {}).get("memo"))


def _norm_memo(memo) -> str:
    return str(memo or "").replace("\r\n", "\n").strip()[:MEMO_MAX]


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


def variant_edit_names(stage_id: str) -> set[str]:
    """The names variants' calls changed by hand are kept under, saved or not, a removed variant's too (core.variants.set_text
    gives a new variant none of them)."""
    from ..core.stage import pacenotes_draft_path, pacenotes_path, read_pacenotes_file

    files = (read_pacenotes_file(pacenotes_path(stage_id)), read_pacenotes_file(pacenotes_draft_path(stage_id)))
    return {str(k) for data in files if data for k in data.get("variants") or {}}


def _saved_variant_edits(st) -> dict[str, list[dict]]:
    return {v.name: [e.model_dump() for e in v.pacenotes] for v in st.config.variants}


def _norm_variants(variants: dict | None) -> dict[str, list[dict]]:
    return {str(k): _norm_edits(v) for k, v in (variants or {}).items()}


def change_variant_pacenote_edits(stage_id: str, name: str, edits: list[dict], memo=KEEP) -> Path | None:
    """A variant's calls changed in the app (the Pacenotes step showing it): into the edits not saved yet, as
    change_pacenote_edits; the full stage's edits, its versions and its rules stay as they are. memo: the note before
    the stage (one for the stage and its variants), changed while the variant is shown."""
    st = load_stage(stage_id)
    if name not in {v.name for v in app_variants(st)}:
        raise ValueError(f"{stage_id}: no variant {name!r}")
    draft = pacenote_draft(stage_id)
    full = draft if draft is not None else [e.model_dump() for e in st.config.pacenotes.edits]
    return change_pacenote_edits(
        stage_id, full, memo=memo, variants={**variant_edits(stage_id, st), name: edits}, st=st
    )


def pacenote_draft(stage_id: str) -> list[dict] | None:
    """The pacenote edits not saved yet (<stage>.pacenotes.~draft.json beside the stage file), or None."""
    from ..core.stage import pacenotes_draft_path, read_pacenotes_file

    data = read_pacenotes_file(pacenotes_draft_path(stage_id))
    return None if data is None else data.get("edits", [])


def change_pacenote_edits(
    stage_id: str, edits: list[dict], versions=KEEP, rules=KEEP, memo=KEEP, variants=KEEP, st=None
) -> Path | None:
    """An edit in the app: into the edits not saved yet (the draft, <stage>.pacenotes.~draft.json), for the app's one
    Save (save_pacenote_drafts) to put in use. Back to the edits in use (Ctrl+Z): the draft goes, None. variants: each
    variant's edits ({name: edits}, variant_edits). st: the stage, when the caller has it loaded."""
    st = st or load_stage(stage_id)
    versions = pacenote_versions(stage_id) if versions is KEEP else _norm_versions(versions)
    rules = pacenote_rules(stage_id, st) if rules is KEEP else _norm_rules(rules)
    memo = pacenote_memo(stage_id) if memo is KEEP else _norm_memo(memo)
    variants = variant_edits(stage_id, st) if variants is KEEP else _norm_variants(variants)
    saved = st.config.pacenotes
    same = _norm_edits(edits) == _norm_edits(saved.edits) and rules == saved.rules and memo == _saved_memo(stage_id)
    if same and versions == _saved_versions(stage_id) and variants == _saved_variant_edits(st):
        discard_pacenote_draft(stage_id)
        return None
    return set_pacenote_edits(stage_id, edits, draft=True, versions=versions, rules=rules, memo=memo, variants=variants)


def discard_pacenote_draft(stage_id: str) -> None:
    """The edits not saved are dropped: the saved ones show again."""
    from ..core.stage import pacenotes_draft_path

    pacenotes_draft_path(stage_id).unlink(missing_ok=True)


def set_pacenote_edits(
    stage_id: str, edits: list[dict], draft: bool = False, versions=KEEP, rules=KEEP, memo=KEEP, variants=KEEP
) -> Path:
    """Write the stage's pacenote edits (each {at: [lon, lat], severity?, direction?, cut?, plus_minus?, extras?, no_words?,
    delete?, add?}) to <stage>.pacenotes.json beside its stage file, the ones in use (the next Stage IR export applies them), or
    with draft, to the edits not saved yet (<stage>.pacenotes.~draft.json). Edits still in the stage file
    ([[pacenotes.edits]], the earlier place) move out of it. versions: the list of versions (pacenote_versions),
    None for none but this. rules: the automatic calls' (None: the latest). memo: the note before the stage
    (pacenote_memo), one for every version. variants: each [[variants]] one's edits ({name: edits}, variant_edits),
    written for all of them: they take the place of the stage file's [[variants.pacenotes]]."""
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
    rules = pacenote_rules(stage_id) if rules is KEEP else _norm_rules(rules)
    memo = pacenote_memo(stage_id) if memo is KEEP else _norm_memo(memo)
    variants = variant_edits(stage_id) if variants is KEEP else _norm_variants(variants)
    head = {
        "schema": "acrmg/pacenotes",
        "version": 1,
        "stage": stage_id,
        **({"draft": True} if draft else {}),
        "note": "The co-driver's calls changed by hand (the app's Pacenotes step): the corner at each point.",
        "crests": rules > 0,  # what an app from before "rules" reads
        "rules": rules,
        **({"memo": memo} if memo else {}),
    }
    body = "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in head.items())
    text = "{\n" + body + '  "edits": [' + rows_of(edits) + "]"
    if versions["name"]:
        text += f',\n  "name": {json.dumps(versions["name"], ensure_ascii=False)}'
    if versions["others"]:  # the versions not in use: the build does not read them
        text += f',\n  "at": {versions["at"]},\n  "others": ['
        text += ", ".join(
            f'{{"name": {json.dumps(o["name"], ensure_ascii=False)}, "crests": {json.dumps(o["rules"] > 0)}, "rules": {o["rules"]}, "edits": ['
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
