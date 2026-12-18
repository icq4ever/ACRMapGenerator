"""The stage's other ways to drive it ([[variants]]): a part of it, the other direction, or both.

The game lists a stage's variants together, on one level: the same ground, road and scenery, each with its own timing
points, road splines, calls and menu images. So the Stage IR is built once, for the full stage, and each variant adds a
file with only what driving it needs, <IR>/variants/<name>/stage.json: the same fields as stage.json, in the same frame, without
the ground and the objects (docs/stage-ir.md, "Variants of one level").

A reversed variant is the road read from its other end (reversed_road): its left is the road's right, its distances count from
the end. Everything after that is made as for any stage (export/stage_ir.py).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ..core.placement import TimingPlan
from ..core.variants import as_driven, place

DIR = "variants"  # in the Stage IR's folder: <name>/stage.json each
BEFORE = 150.0  # m of road before the start line: the game's own car stands up to 127 m before it (Hafren South)


def reversed_road(road):
    """The road driven from its end: its vertices, half widths, crossfall and distances turned round."""
    from .stage_ir import _Road

    return _Road(
        feat=road.feat,
        cl=road.cl[::-1],
        hl=road.hr[::-1],
        hr=road.hl[::-1],
        hw=road.hw[::-1],
        cf=-road.cf[::-1],  # the left edge is the one that was the right
        zcorr=road.zcorr[::-1],
        s=road.s[-1] - road.s[::-1],
    )


def reversed_runs(runs: list[dict], length: float) -> list[dict]:
    """Stretches (from_m, to_m along the road) as they come from its other end."""
    return [{**r, "from_m": length - r["to_m"], "to_m": length - r["from_m"]} for r in reversed(runs)]


@dataclass
class Drive:
    """A variant placed on the road: the road as it is driven and the part of it used, in its own metres."""

    variant: object  # core.stage.StageVariant
    road: object  # stage_ir._Road
    sec: object  # stage_ir._Section


def place_variant(stage, road, main, variant) -> Drive:
    """The variant's timing points on the road the full stage is built with (main: its section). PlacementError: they are
    out of order, or the road built leaves no room for them."""
    from .stage_ir import RUN_OUT, _Section, place_start

    length = float(road.s[-1])
    mine = reversed_road(road) if variant.reverse else road
    lo, hi = as_driven((main.s0, main.s1), length, variant.reverse)
    main_plan = TimingPlan(main.start, [], main.finish, main.plan.stop)
    at = place(stage, variant, mine.cl[:, :2], mine.s, main_plan, (main.s0, main.s1))
    splits = [m for n, m in at.items() if n.startswith("split")]
    start, finish, stop = at["start"], at["finish"], at.get("stop")

    _, note = place_start(mine.s, mine.cl, mine.hw, start, given=True)
    if note:
        print(f"  {variant.name}: {note}")
    plan = TimingPlan(start, splits, finish, stop)
    if not splits:
        splits = [start + (finish - start) * k / 3 for k in (1, 2)]
    s0 = max(lo, start - BEFORE)
    s1 = min(hi, (finish if stop is None else stop) + RUN_OUT)
    return Drive(variant, mine, _Section(plan, start, start, splits, finish, s0, s1))


def place_variants(stage, road, main) -> list[Drive]:
    return [place_variant(stage, road, main, v) for v in stage.config.variants]


def write_variants(
    stage, out: Path, ir: dict, full, runs: list[dict], drives: list[Drive], frame, codes: dict[str, str]
) -> list[dict]:
    """Each variant's <out>/variants/<name>/stage.json; returns the main file's `variants` list. ir, full: the full stage's
    stage.json and its part of the road (_Section); runs: the stretches along the whole route; frame: its frame, every
    variant's too; codes: mesh material -> surface code."""
    return [_write(stage, out, ir, full, runs, d, frame, codes) for d in drives]


def _write(stage, out: Path, ir: dict, full, runs: list[dict], d: Drive, frame, codes: dict[str, str]) -> dict:
    from . import stage_ir as base
    from .pacenotes import make_pacenotes, road_grip
    from .pacenotes import summary as pacenote_summary

    v, road, sec = d.variant, d.road, d.sec
    s, cl = road.s, road.cl
    length = float(s[-1])
    x, y = frame.to_stage(cl[:, 0], cl[:, 1])
    st = np.column_stack([x, y, cl[:, 2]])
    g = base._gates(road, sec, st)
    if v.reverse:
        runs = reversed_runs(runs, length)
    edits = [*([] if v.reverse else stage.config.pacenotes.edits), *v.pacenotes]
    crests = stage.config.pacenotes.crests
    pacenotes = make_pacenotes(
        np.column_stack([st[:, 0], -st[:, 1]]),
        s,
        sec.start,
        sec.finish,
        sec.s0,
        edits=base._pacenote_edits(stage, frame, edits),
        z=st[:, 2] if crests else None,
        grip=road_grip(runs, s),
        gentle=crests,
    )
    mine = base.cut_runs(runs, sec.s0, sec.s1)
    menu = stage.menu_surface(base.cut_runs(mine, sec.start, sec.finish))
    lon, lat = Transformer.from_crs(stage.area.crs, "EPSG:4326", always_xy=True).transform(
        np.interp(sec.start, s, cl[:, 0]), np.interp(sec.start, s, cl[:, 1])
    )
    # its road's ends on the full stage's gates[].distance scale: from past to when it is driven the other way
    on_full = [round((length - m if v.reverse else m) - full.s0, 3) for m in (sec.s0, sec.s1)]
    doc = {
        "schema": ir["schema"],
        "version": ir["version"],
        "id": f"{ir['id']}_{v.name}",
        "name": v.label.strip() or f"{ir['name']} ({v.title})",
        "variant": {"name": v.name, "label": v.title, "reverse": v.reverse, "of": ir["id"], "road_m": on_full},
        "location": ir["location"],
        "length_m": round(sec.finish - sec.start, 3),
        "total_distance_m": round(sec.s1 - sec.s0, 3),
        "track_type": ir["track_type"],
        "direction": "reverse" if v.reverse else "forwards",
        "coordinates": {**ir["coordinates"], "start_geo": {"lat": round(lat, 7), "lon": round(lon, 7)}},
        "centreline": g.crossing.round(3).tolist(),
        "gates": base._gate_list(g),
        "timing": base._timing(sec, g),
        "pacenotes": pacenotes,
        "triggers": base._triggers(road, sec, g, st),
        "surface_mix": menu["mix_pct"],
        "surface_segments": base.surface_segments(mine, sec.s0, sec.start, sec.finish, codes),
        "validation": {"start_line": base._start_check(road, sec, g)},
    }
    folder = out / DIR / v.name
    folder.mkdir(parents=True)
    (folder / "stage.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    print(
        f"  variant {v.name} ({v.title}): {doc['length_m'] / 1000:.2f} km{' in reverse' if v.reverse else ''}, "
        f"{len(g.d)} gates; pacenotes: {pacenote_summary(pacenotes)}"
    )
    return {
        "name": v.name,
        "label": v.title,
        "reverse": v.reverse,
        "length_m": doc["length_m"],
        "file": f"{DIR}/{v.name}/stage.json",
    }
