"""Route traces from files: GPX, KML, KMZ and GeoJSON, as WGS84 lon/lat. The input of `import-route`.

A file holds lines (GPX tracks and routes, KML LineString / gx:Track, GeoJSON LineString / MultiLineString) and
named points (GPX waypoints, KML and GeoJSON Points). Each line is a stage, named "<stage code> <place>"; its
placemarks ("<stage code> start", "... TarmacSmooth") are timing points and surface changes. `pick_trace()` returns one
stage. A line only chooses roads; its geometry is never stored or exported (see docs/route-import.md).

In KML, a stage folder may hold two sub-folders: "route" (the stage's line and placemarks, as if they were in the stage
folder itself) and "sideRoads" (lines of the side roads at its junctions, each from the junction to the tape; not
stages; a line's last word may be its surface, "Chemin du Col GravelHard"). Polygons in sideRoads are zones: their
name gives the side roads' length in them ("150 m"). Folder names are matched ignoring case, spaces, "_" and "-".
"""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .surfaces import ROAD_LOOKS, SURFACE_NAMES, looks_for

FORMATS = {".gpx": "gpx", ".kml": "kml", ".kmz": "kmz", ".geojson": "geojson", ".json": "geojson", ".acrmg": "acrmg"}
MAX_BYTES = 64 * 1024 * 1024  # larger files (or KMZ members) are refused
JOIN_M = 50.0  # lines whose ends are this close are joined into one trace
SIDE_ROADS_FOLDER = "sideroads"  # a stage's sub-folder of side roads (matched by _fold)
ROUTE_FOLDER = "route"  # a stage's sub-folder holding its line and placemarks
SIDE_JOIN_M = 30.0  # a side road starts (or ends) this close to its stage's line
BRANCH_M = 3.0  # or this close to another side road of it: a branch (the build joins it there: process/junctions.py)


class TraceError(ValueError):
    pass


LonLat = tuple[float, float]


@dataclass
class TraceLine:
    name: str
    coords: list[LonLat]
    folder: str = ""  # KML folder path ("" outside folders / in other formats)

    @property
    def length_m(self) -> float:
        return path_length_m(self.coords)


@dataclass
class TracePoint:
    name: str
    lon: float
    lat: float
    folder: str = ""


@dataclass
class SideZone:
    """A polygon in a stage's sideRoads folder: the side roads whose junction is in it reach length_m."""

    length_m: float
    coords: list[LonLat]  # the outer ring, lon / lat
    folder: str = ""  # the stage folder it belongs to
    name: str = ""


ZONE_LENGTH = re.compile(r"(\d+(?:\.\d+)?)\s*m\b", re.IGNORECASE)


def zone_length(name: str) -> float | None:
    """The length a zone's name gives ("150 m", "side roads 80m"), or None."""
    m = ZONE_LENGTH.search(name)
    return float(m.group(1)) if m else None


@dataclass
class TraceFile:
    path: Path
    format: str
    lines: list[TraceLine] = field(default_factory=list)
    points: list[TracePoint] = field(default_factory=list)
    document: str = ""  # the file's own name (KML Document, GPX metadata): the location when a file is one location
    folder_descriptions: dict[str, str] = field(default_factory=dict)  # KML folder path -> its description
    side_roads: list[TraceLine] = field(default_factory=list)  # lines in sideRoads folders; folder = the stage's
    folders: set[str] = field(default_factory=set)  # every KML folder path, empty ones too
    side_zones: list[SideZone] = field(default_factory=list)  # polygons in sideRoads folders
    meta: dict = field(default_factory=dict)  # a project (format "acrmg"): description, author, colors (by code)
    # a project's road edges drawn, by stage code: [{side, coords, vertices: [(lon, lat), ...]}] (core/road_edges.py)
    road_edges: dict[str, list[dict]] = field(default_factory=dict)
    # what a project's route files have that the app does not read, by stage code (core/newer.py)
    unread: dict[str, dict] = field(default_factory=dict)


@dataclass
class Trace:
    coords: list[LonLat]  # driving order
    kind: str  # "line" (dense, the roads follow it) or "points" (sparse, the route passes through them)
    description: str  # what was taken from the file, for messages and the stage-file comment
    name: str  # the line's name ("" for points)
    marks: list  # Mark: the stage's timing and surface placemarks
    skipped: list[str]  # placemark names that were not used (other stages, notes)
    unknown: list[str] = field(default_factory=list)  # skipped names with this stage's code: misspelt?
    place: str = ""  # the stage's place (menu name): its folder's description, else the name after the code
    side_roads: list[TraceLine] | None = None  # its sideRoads folder's lines (None: it has no such folder)
    side_zones: list[SideZone] = field(default_factory=list)  # its sideRoads folder's zones


def distance_m(a: LonLat, b: LonLat) -> float:
    """Great-circle distance (spherical earth), good enough for joining and lengths."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1.0, h)))


def path_length_m(coords: list[LonLat]) -> float:
    return sum(distance_m(a, b) for a, b in zip(coords, coords[1:]))


def _lonlat(raw, where: str) -> LonLat:
    """(lon, lat) from the first two values of `raw` (numbers or strings), checked for range."""
    try:
        lon, lat = float(raw[0]), float(raw[1])
    except (TypeError, ValueError, IndexError, KeyError):
        raise TraceError(f"{where}: bad coordinate {raw!r}") from None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):  # also false for NaN
        raise TraceError(f"{where}: coordinate out of range (lon {lon}, lat {lat})")
    return (lon, lat)


def _dedup(coords: list[LonLat]) -> list[LonLat]:
    out: list[LonLat] = []
    for c in coords:
        if not out or c != out[-1]:
            out.append(c)
    return out


# --- readers ---


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el: ET.Element, name: str) -> ET.Element | None:
    return next((c for c in el if _local(c.tag) == name), None)


def _text(el: ET.Element, name: str) -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None else ""


def _xml(data: bytes, source: str) -> ET.Element:
    # ElementTree never fetches external entities; expat limits entity expansion.
    try:
        return ET.fromstring(data)
    except ET.ParseError as e:
        raise TraceError(f"{source}: not valid XML ({e})") from None


def _gpx_pt(el: ET.Element, source: str) -> LonLat:
    return _lonlat((el.get("lon"), el.get("lat")), f"{source}: <{_local(el.tag)}>")


def read_gpx(data: bytes, source: str) -> tuple[list[TraceLine], list[TracePoint], str]:
    root = _xml(data, source)
    lines, points = [], []
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "trk":
            name = _text(el, "name") or f"track {len(lines) + 1}"
            segs = [s for s in el if _local(s.tag) == "trkseg"]
            for i, seg in enumerate(segs):
                coords = [_gpx_pt(p, source) for p in seg if _local(p.tag) == "trkpt"]
                lines.append(TraceLine(name if len(segs) == 1 else f"{name} #{i + 1}", coords))
        elif tag == "rte":
            name = _text(el, "name") or f"route {len(lines) + 1}"
            lines.append(TraceLine(name, [_gpx_pt(p, source) for p in el if _local(p.tag) == "rtept"]))
        elif tag == "wpt":
            lon, lat = _gpx_pt(el, source)
            points.append(TracePoint(_text(el, "name"), lon, lat))
    meta = _child(root, "metadata")
    return lines, points, (_text(meta, "name") if meta is not None else "")


def _kml_coords(text: str, source: str) -> list[LonLat]:
    return [_lonlat(tup.split(","), f"{source}: KML coordinates") for tup in (text or "").split()]


def _placemarks(el: ET.Element, folder: str = ""):
    """(Placemark, folder path) in document order; folders are KML Folders (Google My Maps layers)."""
    for c in el:
        tag = _local(c.tag)
        if tag == "Placemark":
            yield c, folder
        elif tag == "Folder":
            name = _text(c, "name") or "folder"
            yield from _placemarks(c, f"{folder}/{name}" if folder else name)
        elif tag in ("Document", "kml"):
            yield from _placemarks(c, folder)


def read_kml(data: bytes, source: str) -> tuple[list[TraceLine], list[TracePoint], str]:
    root = _xml(data, source)
    lines, points = [], []
    for pm, folder in _placemarks(root) if _local(root.tag) != "Placemark" else [(root, "")]:
        name = _text(pm, "name") or f"placemark {len(lines) + len(points) + 1}"
        found: list[list[LonLat]] = []
        for g in pm.iter():
            tag = _local(g.tag)
            if tag == "LineString":
                found.append(_kml_coords(_text(g, "coordinates"), source))
            elif tag == "Track":  # gx:Track: <gx:coord>lon lat alt</gx:coord>
                coords = []
                for c in g:
                    if _local(c.tag) == "coord":
                        coords.append(_lonlat((c.text or "").split(), f"{source}: gx:coord"))
                found.append(coords)
            elif tag == "Point":
                for lon, lat in _kml_coords(_text(g, "coordinates"), source)[:1]:
                    points.append(TracePoint(name, lon, lat, folder))
        for i, coords in enumerate(found):
            lines.append(TraceLine(name if len(found) == 1 else f"{name} #{i + 1}", coords, folder))
    doc = root if _local(root.tag) == "Document" else _child(root, "Document")
    return lines, points, (_text(doc, "name") if doc is not None else "")


def read_kmz(data: bytes, source: str) -> tuple[list[TraceLine], list[TracePoint], str]:
    import io

    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise TraceError(f"{source}: not a KMZ (zip) file") from None
    kmls = [i for i in z.infolist() if i.filename.lower().endswith(".kml")]
    if not kmls:
        raise TraceError(f"{source}: no .kml inside the KMZ")
    # the main document is doc.kml by convention, else the first .kml at the top level
    member = next((i for i in kmls if i.filename.lower() == "doc.kml"), None) or min(
        kmls, key=lambda i: (i.filename.count("/"), i.filename)
    )
    if member.file_size > MAX_BYTES:
        raise TraceError(f"{source}: {member.filename} is larger than {MAX_BYTES // 2**20} MB")
    return read_kml(z.read(member), f"{source}:{member.filename}")


def read_geojson(data: bytes, source: str) -> tuple[list[TraceLine], list[TracePoint], str]:
    try:
        doc = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise TraceError(f"{source}: not valid JSON ({e})") from None
    crs = (((doc.get("crs") or {}).get("properties") or {}).get("name") or "") if isinstance(doc, dict) else ""
    if crs and not any(k in crs.upper() for k in ("4326", "CRS84")):
        raise TraceError(f"{source}: GeoJSON in {crs}; only WGS84 lon/lat (RFC 7946) is read")
    lines, points = [], []

    def pos(c) -> LonLat:
        return _lonlat(c, f"{source}: GeoJSON position")

    def geom(g: dict, name: str) -> None:
        t = g.get("type")
        if t == "LineString":
            lines.append(TraceLine(name, [pos(c) for c in g.get("coordinates", [])]))
        elif t == "MultiLineString":
            parts = g.get("coordinates", [])
            for i, part in enumerate(parts):
                lines.append(TraceLine(name if len(parts) == 1 else f"{name} #{i + 1}", [pos(c) for c in part]))
        elif t == "Point":
            lon, lat = pos(g.get("coordinates"))
            points.append(TracePoint(name, lon, lat))
        elif t == "GeometryCollection":
            for sub in g.get("geometries", []):
                geom(sub, name)

    def feature(f: dict) -> None:
        props = f.get("properties") or {}
        name = str(props.get("name") or props.get("title") or f"feature {len(lines) + len(points) + 1}")
        if f.get("geometry"):
            geom(f["geometry"], name)

    if not isinstance(doc, dict):
        raise TraceError(f"{source}: not a GeoJSON object")
    if doc.get("type") == "FeatureCollection":
        for f in doc.get("features", []):
            feature(f)
    elif doc.get("type") == "Feature":
        feature(doc)
    else:
        geom(doc, "geometry")
    return lines, points, str(doc.get("name") or "")


READERS = {"gpx": read_gpx, "kml": read_kml, "kmz": read_kmz, "geojson": read_geojson}


def read_trace(path: str | Path) -> TraceFile:
    path = Path(path)
    fmt = FORMATS.get(path.suffix.lower())
    if fmt is None:
        raise TraceError(f"{path.name}: unknown format; supported: {', '.join(sorted(FORMATS))}")
    if fmt == "acrmg":  # a project: its stages' route files (core/route_store.py)
        from .route_store import read_project

        return read_project(path)
    if path.stat().st_size > MAX_BYTES:
        raise TraceError(f"{path.name}: larger than {MAX_BYTES // 2**20} MB")
    data = path.read_bytes()
    lines, points, document = READERS[fmt](data, path.name)
    lines = [TraceLine(ln.name, _dedup(ln.coords), ln.folder) for ln in lines]
    descriptions, folders = _folder_descriptions(data, fmt) if fmt in ("kml", "kmz") else ({}, set())
    stage_lines, side = [], []
    for ln in lines:
        if len(ln.coords) < 2:
            continue
        owner = _side_owner(ln.folder)
        if owner is not None:
            side.append(TraceLine(ln.name, ln.coords, owner))
        else:
            stage_lines.append(TraceLine(ln.name, ln.coords, _route_owner(ln.folder)))
    points = [TracePoint(p.name, p.lon, p.lat, _route_owner(p.folder)) for p in points if _side_owner(p.folder) is None]
    zones = []
    for name, ring, folder in _kml_polygons(data, fmt) if fmt in ("kml", "kmz") else []:
        owner = _side_owner(folder)
        length = zone_length(name)
        if owner is not None and length is not None and len(ring) >= 3:
            zones.append(SideZone(length, ring, owner, name))
    return TraceFile(path, fmt, stage_lines, points, document, descriptions, side, folders, zones)


def _kml_polygons(data: bytes, fmt: str) -> list[tuple[str, list[LonLat], str]]:
    """(name, outer ring, folder path) of every KML Polygon."""
    root = _kml_root(data, fmt)
    if root is None:
        return []
    out = []
    for pm, folder in _placemarks(root):
        name = _text(pm, "name")
        for g in pm.iter():
            if _local(g.tag) == "outerBoundaryIs":
                ring = next((r for r in g.iter() if _local(r.tag) == "LinearRing"), None)
                if ring is not None:
                    coords = _kml_coords(_text(ring, "coordinates"), "polygon")
                    if len(coords) > 1 and coords[0] == coords[-1]:
                        coords = coords[:-1]
                    out.append((name, coords, folder))
    return out


def _kml_root(data: bytes, fmt: str) -> ET.Element | None:
    """The parsed KML (a KMZ's doc.kml), or None when it does not parse."""
    if fmt == "kmz":
        import io

        with zipfile.ZipFile(io.BytesIO(data)) as z:
            kmls = [i for i in z.infolist() if i.filename.lower().endswith(".kml")]
            member = next((i for i in kmls if i.filename.lower() == "doc.kml"), None) or min(
                kmls, key=lambda i: (i.filename.count("/"), i.filename)
            )
            data = z.read(member)
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def _fold(name: str) -> str:
    return re.sub(r"[\s_-]+", "", name).casefold()


def _side_owner(folder: str) -> str | None:
    """The stage folder of a sideRoads folder path ("SS1/sideRoads" -> "SS1"), None outside one."""
    parts = folder.split("/") if folder else []
    for i, p in enumerate(parts):
        if _fold(p) == SIDE_ROADS_FOLDER:
            return "/".join(parts[:i])
    return None


def _route_owner(folder: str) -> str:
    """A stage's "route" sub-folder counts as the stage folder itself ("SS1/route" -> "SS1")."""
    head, _, last = folder.rpartition("/")
    return head if head and _fold(last) == ROUTE_FOLDER else folder


def side_roads_of(tf: TraceFile, line: TraceLine, stages: list[TraceLine]) -> list[TraceLine] | None:
    """The side roads of a stage: the lines of the sideRoads folder in its folder that start or end within
    SIDE_JOIN_M of its line (of the nearest stage line, when a folder holds several), and those that branch off one of
    them, however far from the line (#748). In the file's order. None: no such folder."""
    if not any(_side_owner(f) == line.folder for f in tf.folders):
        return None
    mine, rest = [], []  # indices, to keep the file's order
    for n, sr in enumerate(tf.side_roads):
        if sr.folder != line.folder:
            continue
        near = [
            (min(_to_line(sr.coords[0], st.coords), _to_line(sr.coords[-1], st.coords)), i)
            for i, st in enumerate(stages)
            if st.folder == line.folder
        ]
        d, i = min(near)
        if d > SIDE_JOIN_M:
            rest.append(n)
        elif stages[i] is line:
            mine.append(n)
    new = mine
    while new and rest:  # the branches of those found last
        ends = np.array([p[:2] for n in rest for p in (tf.side_roads[n].coords[0], tf.side_roads[n].coords[-1])])
        near = _near_lines(ends, [tf.side_roads[n].coords for n in new], BRANCH_M).reshape(-1, 2).any(axis=1)
        new = [n for n, yes in zip(rest, near) if yes]
        rest = [n for n, yes in zip(rest, near) if not yes]
        mine = mine + new
    return [tf.side_roads[n] for n in sorted(mine)]


def _near_lines(points: np.ndarray, lines: list[list[LonLat]], within_m: float) -> np.ndarray:
    """Which points (lon, lat) are within so many metres of one of the polylines (local flat approximation)."""
    k = np.array([111_320.0 * math.cos(math.radians(points[:, 1].mean())), 110_540.0])
    c = [np.array([p[:2] for p in line], dtype=float) * k for line in lines if len(line) > 1]
    if not c:
        return np.zeros(len(points), dtype=bool)
    a, d = np.concatenate([x[:-1] for x in c]), np.concatenate([np.diff(x, axis=0) for x in c])
    len2 = np.maximum((d**2).sum(axis=1), 1e-12)
    out = []
    for p in points * k:
        t = np.clip(((p - a) * d).sum(axis=1) / len2, 0.0, 1.0)
        out.append(((a + t[:, None] * d - p) ** 2).sum(axis=1).min() <= within_m**2)
    return np.array(out)


def _to_line(p: LonLat, coords: list[LonLat]) -> float:
    """Distance (m) from p to a polyline (local flat approximation)."""
    kx = 111_320.0 * math.cos(math.radians(p[1]))
    best = math.inf
    for (x0, y0), (x1, y1) in zip(coords, coords[1:]):
        ax, ay = (x0 - p[0]) * kx, (y0 - p[1]) * 110_540.0
        bx, by = (x1 - p[0]) * kx, (y1 - p[1]) * 110_540.0
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def _folder_descriptions(data: bytes, fmt: str) -> tuple[dict[str, str], set[str]]:
    """KML folder path -> the folder's description (plain text; HTML tags dropped), and every folder path."""
    if fmt == "kmz":
        import io

        with zipfile.ZipFile(io.BytesIO(data)) as z:
            kmls = [i for i in z.infolist() if i.filename.lower().endswith(".kml")]
            member = next((i for i in kmls if i.filename.lower() == "doc.kml"), None) or min(
                kmls, key=lambda i: (i.filename.count("/"), i.filename)
            )
            data = z.read(member)
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return {}, set()
    out: dict[str, str] = {}
    paths: set[str] = set()

    def walk(el: ET.Element, path: str) -> None:
        for c in el:
            tag = _local(c.tag)
            if tag == "Folder":
                name = _text(c, "name") or "folder"
                p = f"{path}/{name}" if path else name
                paths.add(p)
                desc = re.sub(r"<[^>]+>", " ", _text(c, "description"))
                desc = " ".join(desc.split())
                if desc:
                    out[p] = desc
                walk(c, p)
            elif tag in ("Document", "kml"):
                walk(c, path)

    walk(root, "")
    return out, paths


# --- choosing the stage line ---


def _describe(lines: list[TraceLine]) -> str:
    return "\n".join(f"  {i + 1}. {ln.name!r}: {ln.length_m / 1000:.2f} km" for i, ln in enumerate(lines))


def _base(name: str) -> str:
    """Line name without the part suffix the readers add (" #2")."""
    return re.sub(r" #\d+$", "", name)


def stage_code(line_name: str) -> str:
    """The stage code of a line: the first word of its name ("SS1 Maurines" -> "SS1")."""
    words = line_name.split()
    return words[0] if words else ""


def _stages(tf: TraceFile) -> list[TraceLine]:
    """One line per stage: parts of one track / MultiLineString (same name + " #n") joined in order."""
    groups: dict[tuple[str, str], list[TraceLine]] = {}  # parts of one line: same folder and same name
    for ln in tf.lines:
        groups.setdefault((ln.folder, _base(ln.name)), []).append(ln)
    out = []
    for (_, name), parts in groups.items():
        if len(parts) == 1:
            out.append(TraceLine(name, parts[0].coords, parts[0].folder))
            continue
        coords = _chain(parts)
        if coords is None:
            raise TraceError(f"{tf.path.name}: the parts of {name!r} do not join end to end")
        out.append(TraceLine(name, coords, parts[0].folder))
    return out


def _chain(lines: list[TraceLine]) -> list[LonLat] | None:
    """Lines in file order joined end to end (each one flipped if needed), or None if they do not connect."""
    out = list(lines[0].coords)
    for i, ln in enumerate(lines[1:]):
        c = ln.coords
        if i == 0 and min(distance_m(out[0], c[0]), distance_m(out[0], c[-1])) + 1e-9 < min(
            distance_m(out[-1], c[0]), distance_m(out[-1], c[-1])
        ):
            out.reverse()  # the first part was drawn the other way round
        if distance_m(out[-1], c[0]) <= JOIN_M:
            out += c
        elif distance_m(out[-1], c[-1]) <= JOIN_M:
            out += c[::-1]
        else:
            return None
    return _dedup(out)


def _pick(stages: list[TraceLine], pick: str, source: str) -> TraceLine:
    if pick.isdigit() and 1 <= int(pick) <= len(stages):
        return stages[int(pick) - 1]
    key = pick.casefold()
    hits = (
        [ln for ln in stages if ln.name.casefold() == key]
        or [ln for ln in stages if stage_code(ln.name).casefold() == key]
        or [ln for ln in stages if ln.folder and ln.folder.rsplit("/", 1)[-1].casefold() == key]
        # "SS1 Maurines" for a folder named "SS1" (the place in its description, as the app saves it): by the code
        or [
            ln
            for ln in stages
            if ln.folder and " " in key and ln.folder.rsplit("/", 1)[-1].casefold() == stage_code(key).casefold()
        ]
    )
    if len(hits) == 1:
        return hits[0]
    why = "matches several lines" if hits else "matches no line"
    raise TraceError(f"{source}: --pick {pick!r} {why}; lines in the file:\n{_describe(stages)}")


# --- placemark names (docs/route-import.md) ---

TIMING_WORDS = {
    "start": "start",
    "ss": "start",
    "départ": "start",
    "depart": "start",
    "split": "split",
    "finish": "finish",
    "ff": "finish",
    "arrivée": "finish",
    "arrivee": "finish",
    "stop": "stop",
}
# surfaces: exactly the stage file's names (ACR's physical materials), case aside; no aliases
SURFACE_WORDS = {s.casefold(): s for s in SURFACE_NAMES}
LOOK_WORDS = {k.casefold(): k for k in ROAD_LOOKS}  # a surface stretch's look: "GravelHard wales"
# names that are not accepted but clearly mean a surface (e.g. from the earlier rules): the import says what to use
SURFACE_HINTS = {
    "tarmac": "TarmacSmooth",
    "asphalt": "TarmacSmooth",
    "gravel": "GravelHard (like Wales) or GravelFine (like Greece)",
    "loose": "GravelFine",
    "gravel_loose": "GravelFine",
    "dirt": "GravelHard dirt (a dirt road's look: dirt, dirt_stony, dirt_dark, dirt_red)",
}


def split_surface(name: str) -> tuple[str, str | None]:
    """A side road's name and its surface: the last word when it is a surface name ("Chemin du Col GravelHard" ->
    ("Chemin du Col", "GravelHard")), else (name, None)."""
    words = name.split()
    if words and words[-1].casefold() in SURFACE_WORDS:
        return " ".join(words[:-1]), SURFACE_WORDS[words[-1].casefold()]
    return name.strip(), None


def surface_hint(name: str) -> str | None:
    """What to write instead of a surface-like word in a placemark name, or None."""
    words = ["dirt" if w.startswith(("dirt_", "dirt-")) else w for w in name.casefold().split()]
    return next((SURFACE_HINTS[w] for w in words if w in SURFACE_HINTS), None)


@dataclass
class Mark:
    """A placemark that means something for the stage: a timing point and / or a surface change."""

    name: str  # as in the file
    lon: float
    lat: float
    timing: str | None  # start, split, finish, stop
    surface: str | None  # a surface name (core/surfaces.py), e.g. TarmacSmooth, GravelHard, GravelFine
    look: str | None = None  # a surface change's look (core/surfaces.py ROAD_LOOKS), e.g. wales; None: its kind's own


def classify(name: str) -> tuple[str | None, str | None, str | None] | None:
    """(timing, surface, look) for a placemark name without its stage code, or None if it is not one of ours.
    Every word must be known: "start", "start GravelHard", "stop control", "TarmacSmooth", "GravelHard wales" (a look
    only with a surface that takes it: core/surfaces.py looks_for)."""
    words = name.casefold().replace("stop control", "stop").split()
    if not words:
        return None
    timing = surface = look = None
    for w in words:
        if w in TIMING_WORDS and timing is None:
            timing = TIMING_WORDS[w]
        elif w in SURFACE_WORDS and surface is None:
            surface = SURFACE_WORDS[w]
        elif w in LOOK_WORDS and look is None:
            look = LOOK_WORDS[w]
        else:
            return None
    if look is not None and (surface is None or look not in looks_for(surface)):
        return None
    return timing, surface, look


def marks_for(
    tf: TraceFile, line: TraceLine, n_stages: int, folder_alone: bool = False
) -> tuple[list[Mark], list[str], list[str]]:
    """Placemarks of a stage line: "<code> <name>" with the line's stage code; without a code too when the file
    has one stage, or when the line is the only one in its KML folder and the placemark is in that folder.
    Returns the marks, the names that were skipped (other stages, notes), and among those the ones with this
    stage's code (likely a misspelt placemark name, e.g. "SS1 tarmac" for "SS1 TarmacSmooth")."""
    code = stage_code(line.name).casefold()
    marks, skipped, unknown = [], [], []
    for p in tf.points:
        words = p.name.split()
        rest = None
        own = bool(words) and words[0].casefold() == code and len(words) > 1
        if own:
            rest = " ".join(words[1:])
        elif n_stages == 1 or (folder_alone and p.folder == line.folder):
            rest = p.name
        got = classify(rest) if rest is not None else None
        if got is None:
            skipped.append(p.name)
            if own or (rest is not None and surface_hint(rest)):
                unknown.append(p.name)
        else:
            marks.append(Mark(p.name, p.lon, p.lat, *got))
    return marks, skipped, unknown


@dataclass
class StageEntry:
    label: str  # the folder name for the only line in a folder, else the line name
    line: TraceLine
    alone: bool  # the only line in its KML folder: the folder is the stage
    code: str  # stage code, e.g. "SS1"
    place: str = ""  # the place (menu name): the folder's description ("SS1" + "Maurines"), else after the code


def stage_entries(tf: TraceFile) -> list[StageEntry]:
    """The stages of a file, in file order, as pick_trace names them."""
    stages = _stages(tf)
    out = []
    for ln in stages:
        alone = bool(ln.folder) and sum(x.folder == ln.folder for x in stages) == 1
        label = ln.folder.rsplit("/", 1)[-1] if alone else ln.name
        out.append(StageEntry(label, ln, alone, stage_code(label), stage_place(tf, ln, alone, label)))
    return out


def stage_place(tf: TraceFile, line: TraceLine, alone: bool, label: str) -> str:
    """A stage's place: its folder's description when the folder is the stage (folder "SS1", description
    "Maurines"), else what follows the stage code in its name ("SS1 Maurines")."""
    if alone and tf.folder_descriptions.get(line.folder):
        return tf.folder_descriptions[line.folder]
    return label.partition(" ")[2].strip()


def stage_labels(tf: TraceFile) -> list[str]:
    """The stages of a file, as pick_trace names them: the folder name for the only line in a folder, else the
    line name. In file order."""
    return [e.label for e in stage_entries(tf)]


def pick_trace(tf: TraceFile, pick: str | None = None, use_points: bool = False, reverse: bool = False) -> Trace:
    """The stage to import: its line in driving order (one line in the file, or --pick by stage code, name or
    1-based number) and its placemarks; or, with `use_points` or no line at all, the file's points in order."""
    if use_points or not tf.lines:
        if len(tf.points) < 2:
            raise TraceError(f"{tf.path.name}: no line and fewer than two points to follow")
        coords = [(p.lon, p.lat) for p in tf.points]
        if reverse:
            coords.reverse()
        return Trace(coords, "points", f"{len(coords)} points" + (", reversed" if reverse else ""), "", [], [], [])
    stages = _stages(tf)
    if pick is not None:
        ln = _pick(stages, pick, tf.path.name)
    elif len(stages) == 1:
        ln = stages[0]
    else:
        raise TraceError(f"{tf.path.name}: {len(stages)} stage lines; choose one with --pick:\n{_describe(stages)}")
    alone = bool(ln.folder) and sum(x.folder == ln.folder for x in stages) == 1
    # the only line in a KML folder: the folder names the stage ("SS1 Maurines"), the line may be called anything
    label = ln.folder.rsplit("/", 1)[-1] if alone else ln.name
    marks, skipped, unknown = marks_for(tf, TraceLine(label, ln.coords, ln.folder), len(stages), alone)
    coords = list(ln.coords)
    desc = f"folder {label!r}" if alone else f"line {ln.name!r}"
    if reverse:
        coords.reverse()
        desc += ", reversed"
    side = side_roads_of(tf, ln, stages)
    zones = [z for z in tf.side_zones if z.folder == ln.folder] if side is not None else []
    return Trace(coords, "line", desc, label, marks, skipped, unknown, stage_place(tf, ln, alone, label), side, zones)
