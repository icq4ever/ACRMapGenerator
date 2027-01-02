"""A project's route: one GeoJSON file per stage, <project>/<stage>/<stage>.route.geojson (docs/projects.md).

Each file is a FeatureCollection (RFC 7946, WGS84 lon / lat) with the stage's own properties at the top
("properties": schema, code, place, colour, whether it has side roads) and its features, each with a "role":

    route        the stage's line, LineString, in driving order (one)
    mark         a timing point or surface change, Point, named as in a route file without the stage code
                 ("start", "split", "TarmacSmooth", "stop")
    side_road    a side road from its junction to the tape, LineString, named "<name> <surface>"
    side_zone    a zone where side roads reach "length_m", Polygon
    edge         the road's left or right edge drawn by hand ("side"), LineString along the whole stage, with the
                 "vertices" it was drawn through (core/road_edges.py)

The app reads a project as a route file of format "acrmg" (core/trace.read_trace on <project>.acrmg): one stage
folder per stage, named by its code with its place as the folder's description, as a route file the app saved before
0.4.0 had them. Save writes every stage's file (write_project), with what it has that this app does not read (a newer
app's: core/newer.py). Route files (KML, KMZ, GPX, GeoJSON) are only read, by Import.

The line is the road: the build uses it as the stage's centre line as it is (read_line). It is kept to THIN_M: a point
that lies within THIN_M of the straight line between its neighbours adds nothing and is left out (thin).
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from . import newer
from .trace import (
    SIDE_ROADS_FOLDER,
    Mark,
    SideZone,
    TraceError,
    TraceFile,
    TraceLine,
    TracePoint,
    classify,
    pick_trace,
    stage_code,
    stage_entries,
)

SUFFIX = ".route.geojson"  # <stage>/<stage>.route.geojson
SCHEMA = "acrmg/route"
VERSION = 1
THIN_M = 0.1  # m: the line is kept to this (thin)
SIDE_FOLDER = "sideRoads"  # the stage's side roads, as a sub-folder of its own in the TraceFile
assert SIDE_FOLDER.casefold() == SIDE_ROADS_FOLDER


def route_file(stage_folder: Path) -> Path:
    return stage_folder / f"{stage_folder.name}{SUFFIX}"


def read_line(stage_folder: Path) -> list[tuple[float, float]]:
    """The stage's line (lon, lat each, in driving order) from its route file."""
    path = route_file(stage_folder)
    where = f"{stage_folder.name}/{path.name}"
    if not path.is_file():
        raise FileNotFoundError(f"{where}: no route file (draw or import the stage's line in the app, then Save)")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        raise TraceError(f"{where}: {e}") from None
    for f in doc.get("features") or []:
        g = f.get("geometry") or {}
        if (f.get("properties") or {}).get("role") == "route" and g.get("type") == "LineString":
            line = [_pos(x, where) for x in g.get("coordinates") or []]
            if len(line) >= 2:
                return line
    raise TraceError(f'{where}: no line (a feature with the role "route", two points or more)')


def thin(coords, tol: float = THIN_M) -> list[tuple[float, float]]:
    """The line (lon, lat each) without the points that lie within `tol` m of the straight line between the points
    kept either side of them (Douglas-Peucker, in metres around the line's first point). The ends stay."""
    import numpy as np

    pts = [(float(c[0]), float(c[1])) for c in coords]
    if len(pts) < 3:
        return pts
    a = np.array(pts)
    k = 111320.0
    xy = np.column_stack([(a[:, 0] - a[0, 0]) * k * np.cos(np.radians(a[0, 1])), (a[:, 1] - a[0, 1]) * k])
    keep = np.zeros(len(a), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(a) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        d = xy[j] - xy[i]
        n = float(np.hypot(*d))
        rel = xy[i + 1 : j] - xy[i]
        dist = np.abs(d[0] * rel[:, 1] - d[1] * rel[:, 0]) / n if n > 1e-9 else np.hypot(rel[:, 0], rel[:, 1])
        w = int(dist.argmax())
        if dist[w] > tol:
            m = i + 1 + w
            keep[m] = True
            stack += [(i, m), (m, j)]
    return [pts[i] for i in np.flatnonzero(keep)]


def stage_folders(project: Path) -> list[Path]:
    """The stage folders of a project that have a route file, in stage order (ss2 before ss10)."""

    def key(p: Path):
        return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p.name)]

    if not project.is_dir():
        return []
    return sorted(
        (p for p in project.iterdir() if p.is_dir() and not p.name.startswith((".", "_")) and route_file(p).is_file()),
        key=key,
    )


def _pos(c, where: str) -> tuple[float, float]:
    try:
        lon, lat = float(c[0]), float(c[1])
    except (TypeError, ValueError, IndexError):
        raise TraceError(f"{where}: not a lon / lat position: {c!r}") from None
    return lon, lat


def _project_meta(project_file: Path) -> dict:
    try:
        raw = tomllib.loads(project_file.read_text(encoding="utf-8")) if project_file.is_file() else {}
    except tomllib.TOMLDecodeError as e:
        raise TraceError(f"{project_file.name}: {e}") from None
    author = raw.get("author") or {}
    return {
        "name": str((raw.get("location") or {}).get("name") or ""),
        "description": str((raw.get("project") or {}).get("description") or ""),
        "author": {k: str(author[k]) for k in ("name", "email", "url") if author.get(k)},
    }


def read_project(project_file: str | Path) -> TraceFile:
    """A project (its .acrmg file) as a route file: one folder per stage (its code; its place as the folder's
    description), with its line "route", its marks, and its side roads and zones in a sideRoads sub-folder."""
    project_file = Path(project_file)
    project = project_file.parent
    meta = _project_meta(project_file)
    tf = TraceFile(project_file, "acrmg", document=meta["name"])
    tf.meta = {"description": meta["description"], "author": meta["author"], "colors": {}}
    for folder in stage_folders(project):
        path = route_file(folder)
        where = f"{folder.name}/{path.name}"
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
            raise TraceError(f"{where}: {e}") from None
        props = doc.get("properties") or {}
        code = str(props.get("code") or folder.name.upper())
        if code in tf.folders:
            raise TraceError(f"{where}: a second stage with the code {code!r}")
        tf.folders.add(code)
        if props.get("place"):
            tf.folder_descriptions[code] = str(props["place"])
        if props.get("color"):
            tf.meta["colors"][code] = str(props["color"])
        if props.get("side_roads"):
            tf.folders.add(f"{code}/{SIDE_FOLDER}")
        line = None
        skipped = []  # what this app does not read: kept
        for f in doc.get("features") or []:
            p, g = f.get("properties") or {}, f.get("geometry") or {}
            role, c = p.get("role"), g.get("coordinates")
            if role == "route" and g.get("type") == "LineString":
                line = [_pos(x, where) for x in c or []]
            elif role == "mark" and g.get("type") == "Point":
                name = str(p.get("name") or "")
                tf.points.append(TracePoint(name, *_pos(c, where), code))
                first, _, rest = name.partition(" ")
                own = rest and first.casefold() == stage_code(code).casefold()  # "SS1 start", as marks_for reads it
                if classify(rest if own else name) is None:
                    skipped.append(f)
            elif role == "side_road" and g.get("type") == "LineString":
                tf.side_roads.append(TraceLine(str(p.get("name") or ""), [_pos(x, where) for x in c or []], code))
            elif role == "side_zone" and g.get("type") == "Polygon" and c:
                ring = [_pos(x, where) for x in c[0]]
                if len(ring) > 1 and ring[0] == ring[-1]:
                    ring = ring[:-1]
                length = float(p.get("length_m") or 0)
                tf.side_zones.append(SideZone(length, ring, code, f"{length:g} m"))
            elif role == "edge" and g.get("type") == "LineString":
                from .road_edges import edge_of

                e = edge_of(p, c)
                if e:
                    tf.road_edges.setdefault(code, []).append(e)
                else:
                    skipped.append(f)
            else:
                skipped.append(f)
        if line is None or len(line) < 2:
            raise TraceError(f'{where}: no line (a feature with the role "route", two points or more)')
        tf.lines.append(TraceLine("route", line, code))
        tf.unread[code] = newer.unread(doc, skipped)
    return tf


def _ll(c) -> list[float]:
    return [round(float(c[0]), 7), round(float(c[1]), 7)]


def stage_document(
    code: str,
    place: str,
    color: str | None,
    coords,
    marks: list[Mark],
    side_roads: list[tuple[str, list]] | None,
    side_zones: list[tuple[float, list]] | None,
    road_edges: list[dict] | None = None,
) -> dict:
    """One stage's route file, as a dict to write as JSON."""
    line = {"type": "LineString", "coordinates": [_ll(c) for c in thin(coords)]}
    feats = [{"type": "Feature", "properties": {"role": "route"}, "geometry": line}]
    for m in marks:
        feats.append(
            {
                "type": "Feature",
                "properties": {"role": "mark", "name": m.name},
                "geometry": {"type": "Point", "coordinates": _ll((m.lon, m.lat))},
            }
        )
    for name, c in side_roads or []:
        feats.append(
            {
                "type": "Feature",
                "properties": {"role": "side_road", "name": name},
                "geometry": {"type": "LineString", "coordinates": [_ll(x) for x in c]},
            }
        )
    for length, ring in side_zones or []:
        closed = [_ll(x) for x in ring] + [_ll(ring[0])] if ring else []
        feats.append(
            {
                "type": "Feature",
                "properties": {"role": "side_zone", "length_m": float(length)},
                "geometry": {"type": "Polygon", "coordinates": [closed]},
            }
        )
    for e in road_edges or []:
        feats.append(
            {
                "type": "Feature",
                "properties": {
                    "role": "edge",
                    "side": e["side"],
                    "vertices": [_ll(x) for x in e.get("vertices") or []],
                },
                "geometry": {"type": "LineString", "coordinates": [_ll(x) for x in e["coords"]]},
            }
        )
    props = {"schema": SCHEMA, "version": VERSION, "code": code, "place": place}
    if color:
        props["color"] = color
    props["side_roads"] = side_roads is not None
    return {"type": "FeatureCollection", "properties": props, "features": feats}


def _dumps(doc: dict) -> str:
    """JSON with one feature per line block and short coordinate lists kept on one line: diffs stay readable."""
    text = json.dumps(doc, indent=1, ensure_ascii=False)
    # [\n  lon,\n  lat\n ] -> [lon, lat]
    return re.sub(r"\[\s+(-?[\d.eE+-]+),\s+(-?[\d.eE+-]+)\s+\]", r"[\1, \2]", text) + "\n"


def _code_place(name: str, place: str | None) -> tuple[str, str]:
    """ "SS1 Maurines" with no place of its own: code "SS1", place "Maurines" (as a route file folder saved by the
    app had them)."""
    code, _, rest = name.strip().partition(" ")
    if place is None or not place.strip():
        return (code, rest.strip()) if rest.strip() else (name.strip(), (place or "").strip())
    return (code if rest.strip() else name.strip()), place.strip()


def project_stages(tf: TraceFile, edits: list, location_id: str) -> list[tuple[str, object]]:
    """Every stage of `tf` with the edits (core.kml_edit.StageEdit; new stages too), whole: (stage id, a StageEdit
    with every field: name = its code, place, colour, line, marks without the stage code, side roads and zones)."""
    from ..process.route_import import stage_id_for
    from .kml_edit import StageEdit, line_colors

    by_label = {e.label: e for e in edits}
    colors = line_colors(tf)
    out: list[tuple[str, StageEdit]] = []
    entries = stage_entries(tf) if tf.lines else []
    for entry in entries:
        ed = by_label.get(entry.label)
        if ed and ed.deleted:
            continue
        tr = pick_trace(tf, pick=entry.label)
        name = (ed.name if ed and ed.name else None) or entry.label
        place = ed.place if ed and ed.place is not None else entry.place
        code, place = _code_place(name, place)
        marks = ed.marks if ed and ed.marks is not None else tr.marks
        plain = []
        for m in marks:
            words = m.name.split()
            if len(words) > 1 and words[0].casefold() in (entry.code.casefold(), code.casefold()):
                words = words[1:]  # the stage code is the folder's
            plain.append(Mark(" ".join(words), m.lon, m.lat, m.timing, m.surface, m.look))
        side = ed.side_roads if ed and ed.side_roads is not None else None
        zones = ed.side_zones if ed and ed.side_roads is not None else None
        if side is None and tr.side_roads is not None:
            side = [(sr.name, list(sr.coords)) for sr in tr.side_roads]
            zones = [(z.length_m, list(z.coords)) for z in tr.side_zones]
        coords = ed.coords if ed and ed.coords is not None else entry.line.coords
        color = (ed.color if ed and ed.color else None) or colors.get(entry.label)
        edges = ed.road_edges if ed and ed.road_edges is not None else tf.road_edges.get(entry.code)
        whole = StageEdit(entry.label, plain, list(coords), color, code, place, True, side, zones, road_edges=edges)
        whole.unread = tf.unread.get(entry.line.folder)
        out.append((stage_id_for(location_id, code), whole))
    for ed in edits:
        if not ed.new:
            continue
        code, place = _code_place(ed.name or ed.label, ed.place)
        marks, coords = list(ed.marks or []), list(ed.coords or [])
        whole = StageEdit(
            ed.label, marks, coords, ed.color, code, place, True, ed.side_roads, ed.side_zones, road_edges=ed.road_edges
        )
        out.append((stage_id_for(location_id, code), whole))
    ids = [sid for sid, _ in out]
    if len(set(ids)) != len(ids):
        raise TraceError(f"two stages would share a folder: {', '.join(sorted({i for i in ids if ids.count(i) > 1}))}")
    return out


def write_project(project: Path, tf: TraceFile, edits: list, location_id: str) -> list[Path]:
    """Every stage of `tf` with the edits (core.kml_edit.StageEdit; new stages too) written as the project's stage
    route files; route files of stages that are no longer there (renamed, removed) are removed. Returns the files."""
    from .files import write_atomic

    newer.check(project)
    written = []
    for sid, st in project_stages(tf, edits, location_id):
        doc = stage_document(
            st.name, st.place, st.color, st.coords, st.marks, st.side_roads, st.side_zones, st.road_edges
        )
        newer.put_back(doc, st.unread)
        stem = sid[len(location_id) + 1 :]
        path = route_file(project / stem)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, _dumps(doc))
        written.append(path)
    keep = {p.resolve() for p in written}
    for folder in stage_folders(project):
        old = route_file(folder)
        if old.resolve() not in keep:
            old.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
    return written
