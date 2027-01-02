"""The painted lines of the stage, read in the aerial photos: <stage>/build/road_marks/marks.json (schema road_marks/1,
docs/stage-format.md), which the export lays on the road (export/road_marks.py) in place of the rules' lines.

Read on paved road only, in this order, since each tells the next where not to look: the pedestrian crossings
(paint_crossings.py), the stage's centre line and its arrows (paint_lines.py), the islands (paint_islands.py), the edges,
the stop and give-way lines (paint_junctions.py), the side roads' centre lines.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

from ..core import manifest
from ..core.stage import Stage
from . import paint_crossings, paint_islands, paint_junctions, paint_lines
from .paint_lines import OFF, Strip, unroll
from .paint_road import Road
from .road_photos import Photos

SCHEMA = "road_marks/1"
FINE = 0.1  # m between the points a line is cut at
LEAST = 0.3  # m of line left that is still drawn
NO_CENTRE = ("service", "living_street")  # OSM classes of side roads that are not looked at


def read_paint(stage: Stage) -> Path:
    photos = Photos.of(stage)
    lines, shapes, hidden, unseen = [], [], [], np.zeros((0, 2))
    if photos:
        road = Road.of(stage)
        lines, shapes, hidden = read(road, photos)
        unseen = road.cl[~photos.has(road.cl, paint_lines.SEEN)]
    out = stage.area.data_dir / "road_marks" / "marks.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    marks = {
        "schema": SCHEMA,
        "crs": stage.area.crs,
        "read": photos is not None,
        "unseen": np.round(unseen, 1).tolist(),
        "hidden": [{"wear": int(wear), "points": np.round(p, 3).tolist()} for p, wear in hidden],
        "lines": [
            {"kind": kind, "width": width, "wear": int(wear), "points": np.round(p, 3).tolist()}
            for kind, p, width, wear in lines
        ],
        "shapes": [
            {"kind": kind, "wear": int(wear), "along": np.round(d, 4).tolist(), "triangles": np.round(t, 3).tolist()}
            for kind, t, d, wear in shapes
        ],
    }
    part = out.with_suffix(".part")
    part.write_text(json.dumps(marks), encoding="utf-8")
    part.replace(out)
    inputs = ["road_photos", "roads", "centreline", "surface", "junctions"]
    manifest.record_derived(stage.area, "road_marks", out, inputs=inputs, osm_derived=True)
    return out


def read(road: Road, photos: Photos) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """(lines [(kind, points, width, wear)], shapes [(kind, triangles, along, wear)], hidden [(points, wear)]: where the
    stage's centre line goes on under trees, not told how)."""
    main = unroll(road.cl, photos, *_main_road(road))
    if main is None:
        return [], [], []
    sides = [s for line in road.sides if (s := _side_strip(line, road, photos)) is not None]
    junctions = road.junctions()
    pictures = [_picture(j, road, photos) for j in junctions]
    crossings = _crossings(main, sides, pictures, road, photos)
    on_crossing = lambda p: _any(crossings, p)  # noqa: E731

    line, evidence = paint_lines.main_centre(main, on_crossing)
    crossed = on_crossing(main.centre + main.normal * line.track[:, None])
    shapes, line, taken = paint_lines.arrows(main, line, crossed)
    line.runs = [q for q in line.runs if crossed[q[0] : q[1]].mean() < 0.5]
    taken |= crossed
    other = taken.copy()
    islands = paint_islands.along(main, other)
    for island in islands:
        on_it = island.holds(line.track)
        line.runs = paint_lines.off_rows(line.runs, on_it)
        taken |= on_it
    on_island = lambda p: np.any([x.covers(main, p) for x in islands], axis=0) if islands else np.zeros(len(p), bool)  # noqa: E731
    line = paint_lines.fill_holes(line, evidence, taken)
    as_read = line.track
    line, hidden = paint_lines.under_trees(main, line, evidence, taken)
    met = np.zeros(len(main), bool)
    for island in islands:
        met |= island.beside(line.track)
    line = paint_lines.laid(main, line, evidence.seen_middle, met)
    for island in islands:
        line.runs = paint_lines.off_rows(line.runs, island.holds(line.track + line.aside))
    with_line = lambda p: paint_lines.moved(main, line.aside, p)  # noqa: E731
    from_read = line.track + line.aside - as_read  # the arrows' place, also where the line goes on under trees
    shapes = [(kind, paint_lines.moved(main, from_read, p), along, wear) for kind, p, along, wear in shapes]
    hidden = [(with_line(p), wear) for p, wear in hidden]
    centre = main.centre + main.normal * line.track[:, None]
    bars, stubs = _bars(junctions, pictures, road, photos, crossings, centre[::5], on_island)

    edges = [x for x in paint_lines.edge_dashes(main, line) if on_island(x[1]).mean() < 0.3]
    cut = paint_lines.draw(main, line) + edges
    for island in islands:
        drawn, whole = paint_islands.draw(main, island, other)
        cut += drawn
        shapes += whole
    blocked = lambda p: _any(crossings, p) | _near([(b.a, b.b) for b in bars], p, 0.3)  # noqa: E731
    for strip, way in sides:
        if way.get("highway") in NO_CENTRE:
            continue
        if (found := paint_lines.side_centre(strip, blocked)) is not None:
            for _, p, width, wear in paint_lines.draw(strip, paint_lines.evened(found)):
                clear = lambda q: ~(road.on_stage(q) | _near(stubs, q, 0.7))  # noqa: E731
                cut += [("side centre", q, width, wear) for q in _keep(p, clear)]
    for a, b, wear in stubs:
        own = road.on_stage(np.array([(a + b) / 2]))[0]
        parts = [np.array([a, b])]
        if own:
            on_line = _near_line(centre, parts[0])
            parts = paint_lines.unpainted(main, line, a, b) if on_line else [with_line(parts[0])]
        ends = np.array([a, b])
        to = [x for x in bars if any(np.hypot(*(s - (a + b) / 2)) < 0.1 for s in x.starts)]
        to = to or [x for x in bars if _near([(x.a, x.b)], ends, 1.5).any()]
        kind = min(to, key=lambda x: _away(x, ends)).centre if to else None
        cut += [(kind or ("centre" if own else "side centre"), p, paint_lines.WIDTH, wear) for p in parts]
    lines = [
        (kind, q, width, wear) for kind, p, width, wear in cut for q in _keep(p, lambda q: ~_any(crossings, q, 0.25))
    ]
    for bar in bars:
        lines = paint_junctions.join(bar, lines, lambda q: _any(crossings, q, 0.25), photos)
    lines += [m for b in bars for m in paint_junctions.draw(b, photos)]
    lines += [m for c in crossings for m in c.marks()]
    n = {k: sum(x[0] == k for x in lines) for k in ("crossing", "give way", "stop")}
    print(
        f"  road marks: {len(crossings)} crossings ({n['crossing']} bands), {n['stop']} stop lines, "
        f"{len(bars) - n['stop']} give-way lines, {sum(x[0] == 'arrow' for x in shapes)} arrows, {len(islands)} islands"
    )
    off_crossings = lambda q: ~_any(crossings, q, 0.25)  # noqa: E731
    return lines, shapes, [(q, wear) for p, wear in hidden for q in _keep(p, off_crossings)]


def _away(bar, p: np.ndarray) -> float:
    """m from the bar to the nearest of the points p."""
    t = np.clip((p - bar.a) @ bar.way, 0, bar.long)[:, None]
    return float(np.hypot(*(p - bar.a - t * bar.way).T).min())


def _near_line(line: np.ndarray, p: np.ndarray) -> bool:
    """Whether the points p are all on the line's own path."""
    return bool((cKDTree(line).query(p)[0] < paint_lines.SAME).all())


def _main_road(road: Road):
    def width(c, n, t):
        return np.interp(t, road.s, road.left), np.interp(t, road.s, road.right)

    def read(c, t):
        return np.interp(t, road.s, road.paved.astype(float)) > 0.9

    return width, read


def _side_strip(line: np.ndarray, road: Road, photos: Photos) -> tuple[Strip, dict] | None:
    def width(c, n, t):
        on = road.on(c[:, None] + OFF[None, :, None] * n[:, None])
        mid, half = len(OFF) // 2, []
        for way in (1, -1):
            reach = np.argmin(np.c_[on[:, mid::way], np.zeros(len(on), bool)], axis=1) * 0.1
            reach = np.where(reach > 0, np.minimum(reach, 4.5), 2.5)
            reach = np.array([np.median(reach[max(0, i - 25) : i + 26]) for i in range(len(reach))])
            half.append(gaussian_filter1d(reach, 10))
        return half[0], half[1]

    strip = unroll(line, photos, width, lambda c, t: road.away(c) & road.on(c, 1.0))
    return (strip, road.ways.mostly(line)) if strip is not None and strip.read.any() else None


def _picture(j, road: Road, photos: Photos):
    points, white = photos.grid(j.at, paint_crossings.AROUND)
    return points, white, road.on(points, 0.5)


def _crossings(main, sides, pictures, road, photos) -> list[paint_crossings.Crossing]:
    filters = paint_crossings.crossing_filters()
    found = paint_crossings.along(main)
    for strip, _ in sides:
        found += paint_crossings.along(strip, paint_crossings.SIDE_REACH)
    found = paint_crossings.apart(found, 3.5)
    more = [c for p in pictures if p[2].any() for c in paint_crossings.anywhere(*p, filters)]
    more.sort(key=lambda c: -c.fit)
    found = paint_crossings.apart(found + more, 3.0)
    fitted = [paint_crossings.fit(c, photos, road) for c in found]
    fitted = [c for c in fitted if c is not None and paint_crossings.believed(c)]
    out: list[paint_crossings.Crossing] = []
    for c in sorted(fitted, key=lambda c: -c.fit):
        if (whole := paint_crossings.across_road(c, photos, road, out)) is not None:
            out.append(whole)
    return out


def _bars(junctions, pictures, road, photos, crossings, centre, on_island):
    filters, tree = paint_junctions.bar_filters(), cKDTree(centre)
    edge = int((paint_crossings.AROUND - paint_junctions.AROUND) / 0.2)
    k = slice(edge, -edge)
    bars, far, whose, stubs = [], [], [], []
    for j, (points, white, on) in zip(junctions, pictures, strict=True):
        found = paint_junctions.candidates(j, points[k, k], white[k, k], on[k, k], photos, filters)
        near = [c for c in crossings if np.hypot(*(c.middle - j.at)) < 60]
        wide, thin = paint_junctions.across_arms(found, photos, road, near)
        for bar in wide:
            if on_island(np.linspace(bar.a, bar.b, 9)).mean() > 0.5:
                continue
            again = [i for i, o in enumerate(bars) if _near([(o.a, o.b)], bar.middle[None], 0.6)[0]]
            other = [i for i in again if whose[i] is not j and (bar.like(bars[i]) or bars[i].like(bar))]
            away = float(np.hypot(*(bar.middle - j.arms[bar.arm[1]].line[0])))
            for i in other:
                bars[i].starts += bar.starts
            other = [i for i in other if away < far[i]]
            if again and not other:
                continue
            if paint_junctions.believed(bar, j, road, (tree, centre), near):
                if not other:
                    other = [len(bars)]
                    bars, far, whose = [*bars, bar], [*far, away], [*whose, j]
                for i in other:  # the nearest junction is the one it is for
                    bars[i].arm, far[i], whose[i] = bar.arm, away, j
                    paint_junctions.set_traffic(bars[i], j)
        kept = [b for b in bars if np.hypot(*(b.middle - j.at)) < 40]
        for a, b, wear in thin:
            ends = np.array([a, b])
            if (
                _near([(o.a, o.b) for o in kept], ends, 1.5).any()
                and not _near([x[:2] for x in stubs], ends, 0.7).all()
                and on_island(np.linspace(a, b, 9)).mean() < 0.5
            ):
                stubs.append((a, b, wear))
    return bars, stubs


def _any(crossings, p: np.ndarray, grow: float = 0.0) -> np.ndarray:
    out = np.zeros(len(p), bool)
    for c in crossings:
        near = np.hypot(*(p - c.middle).T) < 25
        if near.any():
            out[near] |= c.holds(p[near], grow)
    return out


def _near(segments, p: np.ndarray, reach: float) -> np.ndarray:
    """Whether the points p are within `reach` m of one of the segments [(a, b, ...)]."""
    out = np.zeros(len(p), bool)
    for a, b, *_ in segments:
        d = b - a
        t = np.clip((p - a) @ d / max(d @ d, 1e-9), 0, 1)
        out |= np.hypot(*(p - a - t[:, None] * d).T) < reach
    return out


def _keep(points: np.ndarray, clear) -> list[np.ndarray]:
    """The parts of a line where clear(points) holds."""
    s = np.r_[0, np.hypot(*np.diff(points, axis=0).T).cumsum()]
    if s[-1] < LEAST:
        return []
    t = np.linspace(0, s[-1], max(2, int(np.ceil(s[-1] / FINE)) + 1))
    fine = np.column_stack([np.interp(t, s, points[:, k]) for k in (0, 1)])
    ok = clear(fine)
    if ok.all():
        return [points]
    out = []
    d = np.flatnonzero(np.diff(np.r_[0, ok.astype(np.int8), 0]))
    for a, b in zip(d[::2], d[1::2], strict=True):
        if t[b - 1] - t[a] >= LEAST:
            inner = points[(s > t[a]) & (s < t[b - 1])]
            out.append(np.vstack([fine[a], inner, fine[b - 1]]))
    return out
