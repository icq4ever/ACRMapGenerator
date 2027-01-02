"""import-route: a stage's route, timing points and surface changes from a route file (GPX, KML, KMZ, GeoJSON).

1. The stage's line (line start = where the road begins, line end = after the stop) is the road: the build uses it
   as the centre line as it is.
2. It is matched to the OSM road graph (a cheapest path whose edges cost their length times 1 + (distance to the
   line / MATCH_SIGMA_M)^2, through anchors every ANCHOR_M along it) for what OSM knows about it: the roads it
   follows (OSM `ref`, `route.roads`), their surfaces, and the side roads at its junctions.
3. The stage's placemarks are projected onto the line and checked: timing points -> [timing], surface changes
   -> route.surface and [[route.surfaces]]. Without surface placemarks the surfaces come from OSM tags.
4. [route] (with its surfaces), [timing] and [source] are replaced in <location>/<stage>/<stage>.toml; the reference
   length is kept. A new stage file is made from the template. From a route file (not the project), the stage's
   route file (<stage>/<stage>.route.geojson: line, placemarks, side roads) is written too.

See docs/route-import.md.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree

from ..core import registry
from ..core.area import Area
from ..core.crs import stage_crs
from ..core.curve import arc_length
from ..core.placement import MAX_OFF_M, MIN_AFTER_STOP_M, MIN_RUN_UP_M, project
from ..core.stage import (
    STAGE_ID,
    TEMPLATE,
    RouteConfig,
    StageError,
    Timing,
    build_dir,
    parse_stage,
    project_of,
    read_location,
    read_location_author,
    set_location_author,
    stage_file_for,
    stamp_app_version,
    write_location,
)
from ..core.stage import toml_str as _toml_str
from ..core.surfaces import SURFACES, osm_paved
from ..core.trace import (
    SURFACE_WORDS,
    TIMING_WORDS,
    Mark,
    Trace,
    TraceError,
    pick_trace,
    read_trace,
    stage_labels,
    surface_hint,
)
from ..native_terrain_texturing import start_text
from .route import SNAP_WARN_M, Node, RoadGraph, _dijkstra, _key

MATCH_SIGMA_M = 20.0  # edge cost grows with (distance to trace / sigma)^2
MATCH_MAX_OFF_M = 150.0  # edges further than this from a line trace are left out of the match
ANCHOR_M = 200.0  # the match passes through the road node nearest the trace every this many metres (forces loops)
DENSIFY_M = 5.0
MIN_ROAD_M = 100.0  # a ref is listed in route.roads when the route follows it for at least this long
TRACE_WARN_M = 50.0  # warn when the trace is further than this from the matched route
OFF_ROAD_M = 60.0  # a stretch of the line further than this from the matched route ...
OFF_ROAD_MIN_M = 100.0  # ... over at least this length is not on the road network: import-route stops
FETCH_MARGIN_M = 1000.0  # roads fetched around the trace (as the stage's terrain margin)
RUN_OUT_M = 150.0  # road needed after the finish when there is no stop


class RouteImportError(ValueError):
    pass


class Note(str):
    """A warning or error message that may know where along the route it applies (metres from the line start), so
    a map can show the place. Prints as the plain message."""

    span: tuple[float, float] | None = None


def note(text: str, a: float | None = None, b: float | None = None) -> Note:
    n = Note(text)
    if a is not None:
        n.span = (float(a), float(a if b is None else b))
    return n


# --- geometry helpers ---


def _densify(xy: np.ndarray, step: float = DENSIFY_M) -> np.ndarray:
    out = [xy[:1]]
    for a, b in zip(xy[:-1], xy[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / step)))
        t = np.arange(1, n + 1)[:, None] / n
        out.append(a + (b - a) * t)
    return np.concatenate(out)


def default_crs(lon: float, lat: float, country: str | None = None) -> str:
    """Working CRS for a new stage: the country's official CRS, else the terrain provider's there, else UTM."""
    return stage_crs(lon, lat, country)


# --- matching ---


@dataclass
class Match:
    path: list[Node]
    trace_xy: np.ndarray  # the trace in the working CRS
    trace_to_route_max_m: float
    trace_to_route_p95_m: float
    anchor_snap_m: list[float]
    off_road: list[tuple[float, float, float]] = field(default_factory=list)  # (from_m, to_m, max_off_m) along the line


def _remove_backtracks(path: list[Node]) -> list[Node]:
    """Drop out-and-back spurs (A, B, A -> A), e.g. where an anchor snapped to a side road."""
    out: list[Node] = []
    for n in path:
        if out and out[-1] == n:
            continue
        if len(out) >= 2 and out[-2] == n:
            out.pop()
            continue
        out.append(n)
    return out


def match_trace(features: list[dict], trace_xy: np.ndarray, kind: str) -> Match:
    """Cheapest road path along a trace (kind "line") or through points in order (kind "points")."""
    base = RoadGraph(features, [])
    edges = {}
    for a, nbrs in base.adj.items():
        for b, _, length in nbrs:
            if (b, a) not in edges:
                edges[(a, b)] = length
    pairs = list(edges)
    if not pairs:
        raise RouteImportError("no roads in the fetched area")
    A = np.array([p[0] for p in pairs])
    B = np.array([p[1] for p in pairs])
    L = np.array([edges[p] for p in pairs])

    if kind == "line":
        dense = _densify(trace_xy)
        tree = cKDTree(dense)
        d = np.maximum.reduce([tree.query(A)[0], tree.query((A + B) / 2)[0], tree.query(B)[0]])
        cost = L * (1 + (d / MATCH_SIGMA_M) ** 2)
        keep = d <= MATCH_MAX_OFF_M
        s = arc_length(dense)
        at = np.unique(np.concatenate([np.arange(0, s[-1], ANCHOR_M), [s[-1]]]))
        anchors = dense[np.searchsorted(s, at).clip(0, len(dense) - 1)]
    else:
        dense = trace_xy
        cost, keep = L, np.ones(len(L), dtype=bool)
        anchors = trace_xy

    adj: dict[Node, list[tuple[Node, float, float]]] = {}
    for (a, b), c, ln, k in zip(pairs, cost, L, keep):
        if k:
            adj.setdefault(a, []).append((b, float(c), float(ln)))
            adj.setdefault(b, []).append((a, float(c), float(ln)))
    if not adj:
        raise RouteImportError(f"no road within {MATCH_MAX_OFF_M:.0f} m of the trace")
    nodes = np.array(list(adj))
    ntree = cKDTree(nodes)
    snap_d, idx = ntree.query(anchors)
    anchor_nodes = [(float(nodes[i, 0]), float(nodes[i, 1])) for i in idx]

    path: list[Node] = [anchor_nodes[0]]
    for i, (a, b) in enumerate(zip(anchor_nodes, anchor_nodes[1:])):
        if a == b:
            continue
        try:
            path += _dijkstra(adj, a, b)[1:]
        except RuntimeError:
            raise RouteImportError(
                f"the roads near trace anchors {i + 1} and {i + 2} do not connect"
                f" (OSM gap, or a road missing from OSM within {MATCH_MAX_OFF_M:.0f} m of the trace)"
            ) from None
    path = _remove_backtracks(path)
    if len(path) < 2:
        raise RouteImportError("the trace matches a single road node; is it a loop or too short?")

    route_tree = cKDTree(_densify(np.array(path), 2.0))
    dd = route_tree.query(dense)[0]
    off_road = []
    if kind == "line":  # stretches of the line the matched route does not follow
        s_dense, far = arc_length(dense), dd > OFF_ROAD_M
        i = 0
        while i < len(far):
            if not far[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(far) and far[j + 1]:
                j += 1
            if s_dense[j] - s_dense[i] >= OFF_ROAD_MIN_M:
                off_road.append((float(s_dense[i]), float(s_dense[j]), float(dd[i : j + 1].max())))
            i = j + 1
    snaps = [float(x) for x in snap_d]
    return Match(path, trace_xy, float(dd.max()), float(np.percentile(dd, 95)), snaps, off_road)


# --- roads and waypoints ---


def _edge_tags(features: list[dict]) -> dict[tuple[Node, Node], dict]:
    from .route import _key

    tags = {}
    for f in features:
        pts = [_key(*c[:2]) for c in f["geometry"]["coordinates"]]
        for a, b in zip(pts, pts[1:]):
            tags[(a, b)] = tags[(b, a)] = f["properties"]
    return tags


def _label(props: dict) -> str:
    return props.get("ref") or props.get("name") or props.get("highway") or "road"


def roads_along(path: list[Node], tags: dict) -> list[str]:
    """OSM refs the path follows for at least MIN_ROAD_M, in order of first use."""
    length: dict[str, float] = {}
    for a, b in zip(path, path[1:]):
        for r in (tags.get((a, b), {}).get("ref") or "").split(";"):
            r = r.strip()
            if r:
                length[r] = length.get(r, 0.0) + float(np.hypot(b[0] - a[0], b[1] - a[1]))
    return [r for r, m in length.items() if m >= MIN_ROAD_M]


def road_runs(path: list[Node], tags: dict) -> list[dict]:
    """Consecutive stretches on one road: [{road, from_km, to_km}]."""
    runs, pos = [], 0.0
    for a, b in zip(path, path[1:]):
        seg = float(np.hypot(b[0] - a[0], b[1] - a[1]))
        lab = _label(tags.get((a, b), {}))
        if runs and runs[-1]["road"] == lab:
            runs[-1]["to_km"] = round((pos + seg) / 1000, 2)
        else:
            runs.append({"road": lab, "from_km": round(pos / 1000, 2), "to_km": round((pos + seg) / 1000, 2)})
        pos += seg
    return runs


_HEADER = re.compile(r"^\s*\[\[?\s*([A-Za-z0-9_.\-]+)\s*\]\]?\s*(#.*)?$")


def _blocks(text: str) -> list[tuple[str | None, list[str]]]:
    """Top-level TOML blocks (header name, lines). The comment paragraph right above a header (and the blank
    lines before the header) belong to that header; earlier comments stay with the block above."""
    blocks: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in re.findall(r"[^\n]*\n|[^\n]+", text):  # as TOML has lines: splitlines() also cuts a name at U+2028
        m = _HEADER.match(line)
        if m:
            prev = blocks[-1][1]
            lead: list[str] = []
            while prev and not prev[-1].strip():
                lead.insert(0, prev.pop())
            while prev and prev[-1].lstrip().startswith("#"):
                lead.insert(0, prev.pop())
            while prev and not prev[-1].strip():
                lead.insert(0, prev.pop())
            blocks.append((m.group(1), lead + [line]))
        else:
            blocks[-1][1].append(line)
    return blocks


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")  # not allowed in a TOML comment either


def _point(lat: float, lon: float, note: str = "") -> str:
    """An inline TOML table for a point."""
    return "{ " + f"lat = {lat:.7f}, lon = {lon:.7f}" + (f", note = {_toml_str(note)}" if note else "") + " }"


def route_block(
    roads: list[str],
    length_line: str,
    surface: str,
    surface_note: str,
    surfaces: list[dict],
    comment: list[str],
    look: str | None = None,  # the line start's look (core/surfaces.py ROAD_LOOKS)
) -> str:
    out = [f"# {_CONTROL.sub(' ', c)}\n" for c in comment]
    out += ["[route]\n", f"roads = [{', '.join(_toml_str(r) for r in roads)}]\n", length_line.rstrip("\n") + "\n"]
    out += [
        f"surface = {_toml_str(surface)}" + (f"    # {_CONTROL.sub(' ', surface_note)}" if surface_note else "") + "\n"
    ]
    out += ([f"look = {_toml_str(look)}\n"] if look else []) + ["\n"]
    for c in surfaces:
        out += ["[[route.surfaces]]\n", f"surface = {_toml_str(c['surface'])}\n"]
        out += [f"look = {_toml_str(c['look'])}\n"] if c.get("look") else []
        out += [f"lat = {c['lat']:.7f}\n", f"lon = {c['lon']:.7f}\n", f"note = {_toml_str(c['note'])}\n", "\n"]
    return "".join(out)


def timing_block(timing: dict[str, list[dict]], comment: list[str]) -> str:
    out = [f"# {c}\n" for c in comment] + ["[timing]\n"]
    for role in ("start", "split", "finish", "stop"):
        pts = timing.get(role, [])
        if role == "split" and pts:
            out.append("splits = [\n")
            out += [f"  {_point(p['lat'], p['lon'], p['note'])},\n" for p in pts]
            out.append("]\n")
        elif pts:
            out.append(f"{role} = {_point(pts[0]['lat'], pts[0]['lon'], pts[0]['note'])}\n")
    return "".join(out) + "\n"


def junctions_block(side_roads: list | None) -> str:
    """[junctions] from the route file's sideRoads folder, or "" (no such folder: the build finds them in OSM)."""
    if side_roads is None:
        return ""
    out = [
        "# Side roads from the route file's sideRoads folder (junction to tape): the build uses these, OSM only\n",
        "# suggests. Edit them in the route file.\n",
        "[junctions]\n",
        "from_file = true\n\n",
    ]
    from ..core.trace import split_surface

    for sr in side_roads:
        pts = ", ".join(f"[{lon:.7f}, {lat:.7f}]" for lon, lat in sr.coords)
        name, surface = split_surface(sr.name)
        out.append("[[junctions.side_roads]]\n")
        if name:
            out.append(f"name = {_toml_str(name)}\n")
        if surface:
            out.append(f'surface = "{surface}"\n')
        out.append(f"points = [{pts}]\n\n")
    return "".join(out)


def source_block(file: str, line: str, note: str, author: dict | None = None) -> str:
    out = ["[source]\n", f"file = {_toml_str(file)}\n"]
    if line:
        out.append(f"line = {_toml_str(line)}\n")
    out += [f"imported = {dt.date.today().isoformat()}\n", f"note = {_toml_str(note)}\n"]
    for key, field_ in (("name", "author"), ("email", "author_email"), ("url", "author_url")):
        if (author or {}).get(key):
            out.append(f"{field_} = {_toml_str(author[key])}\n")
    out.append("\n")
    return "".join(out)


def length_line(text: str) -> str:
    """The [route] length_km line of a stage file (also when commented out), or ""."""
    for name, lines in _blocks(text):
        if name == "route":
            return next((ln for ln in lines if re.match(r"^\s*#?\s*length_km\s*=", ln)), "")
    return ""


def replace_blocks(text: str, new: dict[str, str]) -> str:
    """Stage-file text with each table family in `new` ("route" = [route], [[route.waypoints]], [[route.surfaces]];
    "timing"; "source"; ...) replaced by its text, together with the comments right above them. A family that is
    not in the file goes in before [terrain] (or at the end)."""

    def family(name: str | None) -> str | None:
        return next((f for f in new if name == f or (name or "").startswith(f + ".")), None)

    out, placed, after = "", set(), False

    def put(block: str) -> None:
        nonlocal out, after
        out = out.rstrip("\n") + "\n\n" + block if out.strip() else block
        after = True

    for name, lines in _blocks(text):
        fam = family(name)
        if fam is not None:
            if fam not in placed:
                put(new[fam])
                placed.add(fam)
            continue
        if name == "terrain":
            for f in new:
                if f not in placed:
                    put(new[f])
                    placed.add(f)
        if after:  # the inserted block ends with a blank line already
            lines = list(lines)
            while lines and not lines[0].strip():
                lines.pop(0)
            after = False
        out += "".join(lines)
    for f in new:
        if f not in placed:
            put(new[f])
    return out


# a key with a one-line string: in "..." an escaped quote (\") is part of the value
_KEY_LINE = re.compile(r"""^(\s*)([A-Za-z_]+)(\s*=\s*)("(?:[^"\\]|\\.)*"(?!")|'[^']*'(?!'))(.*)$""")


def set_keys(text: str, table: str, values: dict[str, str]) -> str:
    """Stage-file text with string keys of one table set (the key lines replaced, comments kept)."""
    out = []
    for name, lines in _blocks(text):
        if name == table:
            for i, ln in enumerate(lines):
                m = _KEY_LINE.match(ln.rstrip("\n"))
                if m and m.group(2) in values:
                    lines[i] = f"{m.group(1)}{m.group(2)}{m.group(3)}{_toml_str(values[m.group(2)])}{m.group(5)}\n"
        out.append("".join(lines))
    return "".join(out)


def set_crs(text: str, crs: str) -> str:
    """Stage-file text with [terrain] crs set: the key, or the table, is added where the file has none."""
    if "crs" in tomllib.loads(text).get("terrain", {}):
        return set_keys(text, "terrain", {"crs": crs})
    key = f"crs = {_toml_str(crs)}\n"
    out, found = [], False
    for name, lines in _blocks(text):
        if name == "terrain" and not found:
            found = True
            at = next(i for i, ln in enumerate(lines) if _HEADER.match(ln))
            lines[at] = lines[at].rstrip("\n") + "\n"
            lines.insert(at + 1, key)
        out.append("".join(lines))
    text = "".join(out)
    return text if found else f"{text.rstrip()}\n\n[terrain]\n{key}"


DEFAULT_LENGTH_LINE = (
    "# length_km = 0.0     # published timed length (start to finish); the route step reports the difference"
)
DEFAULT_SURFACE = "GravelHard"
MAX_GAME_SPLITS = 5  # the most the game's own stages have (6 sectors, Bollène); more is allowed, with a warning
START_SURFACE_M = 25.0  # a surface placemark this close to the line start sets route.surface
MIN_SURFACE_M = 50.0  # warn about shorter surface stretches


@dataclass
class PlacedMark:
    mark: Mark
    s: float  # metres along the line
    off: float  # metres from it
    lon: float  # projected onto the line
    lat: float


def place_marks(marks: list[Mark], path: list[Node], t: Transformer, inv: Transformer) -> list[PlacedMark]:
    route = _densify(np.array(path), 1.0)
    s_route = arc_length(route)
    out = []
    for m in marks:
        x, y = t.transform(m.lon, m.lat)
        s, d = project(np.array([[x, y]]), route, s_route)
        q = np.array([np.interp(s[0], s_route, route[:, 0]), np.interp(s[0], s_route, route[:, 1])])
        lon, lat = inv.transform(*q)
        out.append(PlacedMark(m, float(s[0]), float(d[0]), lon, lat))
    return sorted(out, key=lambda p: p.s)


def check_marks(placed: list[PlacedMark], length: float) -> tuple[list[str], list[str]]:
    """Errors and warnings for a stage's placemarks along a route of `length` metres (docs/route-import.md).
    Errors only where the import cannot tell what was meant (a placemark off the route, two starts, timing out of
    order); everything it can fix itself is a warning."""
    errors, warnings = [], []
    for p in placed:
        if p.off > MAX_OFF_M:
            errors.append(note(f"{p.mark.name!r} is {p.off:.0f} m from the route (at most {MAX_OFF_M:.0f})", p.s))
    timing = [p for p in placed if p.mark.timing]
    by = {r: [p for p in timing if p.mark.timing == r] for r in ("start", "split", "finish", "stop")}
    for r in ("start", "finish", "stop"):
        if len(by[r]) > 1:
            text = f"{len(by[r])} {r} placemarks: " + ", ".join(repr(p.mark.name) for p in by[r])
            errors.append(note(text, by[r][0].s, by[r][-1].s))
    if len(by["split"]) > MAX_GAME_SPLITS:
        text = (
            f"{len(by['split'])} split placemarks: the game's own stages have at most {MAX_GAME_SPLITS};"
            " more may work, check the split times in the game"
        )
        warnings.append(note(text, by["split"][0].s, by["split"][-1].s))
    elif len(by["split"]) == 1:
        text = (
            "one split placemark: ignored, the build puts two at 1/3 and 2/3 (a stage of two sectors is not built yet)"
        )
        warnings.append(note(text, by["split"][0].s))
    rank = {"start": 0, "split": 1, "finish": 2, "stop": 3}
    seq = [p.mark.timing for p in timing]
    if seq != sorted(seq, key=rank.__getitem__):
        text = "timing placemarks out of order along the route: " + " < ".join(seq)
        errors.append(note(text, timing[0].s, timing[-1].s))
    # the calls and the build need road there (core/placement.py): an error, with what to do
    if by["start"] and by["start"][0].s < MIN_RUN_UP_M:
        text = (
            f"only {by['start'][0].s:.0f} m of road before the start (need {MIN_RUN_UP_M:.0f}):"
            " move the start forward, or draw the line further back"
        )
        errors.append(note(text, 0.0, by["start"][0].s))
    if by["stop"] and length - by["stop"][0].s < MIN_AFTER_STOP_M:
        text = (
            f"only {length - by['stop'][0].s:.0f} m of road after the stop (need {MIN_AFTER_STOP_M:.0f}):"
            " move the stop back, or draw the line further on"
        )
        errors.append(note(text, by["stop"][0].s, length))
    if by["finish"] and not by["stop"] and length - by["finish"][0].s < RUN_OUT_M:
        text = f"only {length - by['finish'][0].s:.0f} m after the finish and no stop"
        warnings.append(note(text, by["finish"][0].s, length))
    surf = []  # surface changes only: a placemark repeating the surface before it changes nothing
    for p in placed:
        if p.mark.surface and (not surf or p.mark.surface != surf[-1].mark.surface):
            surf.append(p)
    for a, b in zip(surf, [*surf[1:], None]):
        end = b.s if b else length
        if end - a.s < MIN_SURFACE_M:
            warnings.append(note(f"{a.mark.name!r}: surface stretch of only {end - a.s:.0f} m", a.s, end))
    return errors, warnings


# --- route plan: OSM roads where there are some, the drawn line where there are none ---

FREE_STEP_M = 20.0  # point spacing where the route follows the drawn line
MIN_ROAD_PIECE_M = 30.0  # shorter on-road pieces between off-road stretches are followed as drawn too


@dataclass
class Plan:
    path: list[Node]  # road nodes and (off-road) drawn points, in driving order
    free: list[bool]  # free[i]: path[i] is reached from path[i - 1] by a straight line; free[0]: path[0] is no node
    off_road: list[tuple[float, float]]  # (from_m, to_m) along the line where it is followed as drawn
    trace_to_route_max_m: float
    trace_to_route_p95_m: float
    end_snap_m: tuple[float, float]  # line start / end to the nearest road node (on-road ends only)


def _road_distance(features: list[dict], pts: np.ndarray) -> np.ndarray:
    segs = [_densify(np.array(f["geometry"]["coordinates"], dtype=float)[:, :2], 10.0) for f in features]
    return cKDTree(np.concatenate(segs)).query(pts)[0]


def plan_route(features: list[dict], trace_xy: np.ndarray, kind: str) -> Plan:
    """Match the line to OSM roads. Stretches further than OFF_ROAD_M from any road for OFF_ROAD_MIN_M or more are
    followed as drawn (a point every FREE_STEP_M); the rest is matched piece by piece (match_trace)."""
    if kind != "line":
        m = match_trace(features, trace_xy, kind)
        snaps = (m.anchor_snap_m[0], m.anchor_snap_m[-1])
        return Plan(m.path, [False] * len(m.path), [], m.trace_to_route_max_m, m.trace_to_route_p95_m, snaps)
    dense = _densify(trace_xy)
    s = arc_length(dense)
    far = _road_distance(features, dense) > OFF_ROAD_M
    runs, i = [], 0
    while i < len(far):
        if far[i]:
            j = i
            while j + 1 < len(far) and far[j + 1]:
                j += 1
            if s[j] - s[i] >= OFF_ROAD_MIN_M:
                runs.append((i, j))
            i = j + 1
        else:
            i += 1
    pieces, pos = [], 0
    for a, b in runs:
        if a > pos:
            pieces.append(["road", pos, a - 1])
        pieces.append(["free", a, b])
        pos = b + 1
    if pos < len(dense):
        pieces.append(["road", pos, len(dense) - 1])
    for p in pieces:  # tiny road pieces between off-road stretches: follow as drawn
        if p[0] == "road" and (p[2] - p[1] < 2 or s[p[2]] - s[p[1]] < MIN_ROAD_PIECE_M) and len(pieces) > 1:
            p[0] = "free"

    path: list[Node] = []
    free: list[bool] = []
    snaps = [0.0, 0.0]
    step = max(1, int(round(FREE_STEP_M / DENSIFY_M)))
    for k, (kind_, a, b) in enumerate(pieces):
        sub = dense[a : b + 1]
        if kind_ == "road":
            m = match_trace(features, sub, "line")
            if k == 0:
                snaps[0] = m.anchor_snap_m[0]
            if k == len(pieces) - 1:
                snaps[1] = m.anchor_snap_m[-1]
            p = m.path[1:] if path and path[-1] == m.path[0] else m.path
            free += [bool(path)] + [False] * (len(p) - 1)  # reached from a drawn point: straight line
            path += p
        else:
            pts = list(sub[::step])
            if not np.allclose(pts[-1], sub[-1]):
                pts.append(sub[-1])
            for q in pts:
                node = _key(float(q[0]), float(q[1]))
                if not path or path[-1] != node:
                    path.append(node)
                    free.append(True)
    route = _densify(np.array(path), 2.0)
    dd = cKDTree(route).query(dense)[0]
    off = [(float(s[a]), float(s[b])) for kind_, a, b in pieces if kind_ == "free"]
    return Plan(path, free, off, float(dd.max()), float(np.percentile(dd, 95)), (snaps[0], snaps[1]))


def split_start_surface(placed: list[PlacedMark], surface: str | None) -> tuple[str, str, list[PlacedMark], str | None]:
    """(surface at the line start, where it came from, the later surface placemarks, the line start's look)."""
    changes = [p for p in placed if p.mark.surface]
    if changes and changes[0].s <= START_SURFACE_M:
        return changes[0].mark.surface, f"from {changes[0].mark.name!r}", changes[1:], changes[0].mark.look
    note = "--surface" if surface else "default; no surface placemark at the line start"
    return surface or DEFAULT_SURFACE, note, changes, None


def route_segments(path: list[Node], surfaces: SurfacePlan, placed: list[PlacedMark]) -> list[tuple[np.ndarray, str]]:
    """The route cut into pieces for the check view: "runup" (before the start), each surface, "runout" (after
    the finish)."""
    r = _densify(np.array(path), 2.0)
    s = arc_length(r)
    start = next((p.s for p in placed if p.mark.timing == "start"), None)
    finish = next((p.s for p in placed if p.mark.timing == "finish"), None)
    changes = sorted((c["s"], c["surface"]) for c in surfaces.changes)

    def style(at: float) -> str:
        if start is not None and at < start:
            return "runup"
        if finish is not None and at > finish:
            return "runout"
        return next((sf for a, sf in reversed(changes) if a <= at), surfaces.start)

    cuts = sorted({0.0, float(s[-1]), *(x for x in (start, finish) if x is not None), *(a for a, _ in changes)})
    pieces: list[tuple[float, float, str]] = []
    for a, b in zip(cuts, cuts[1:]):
        st = style((a + b) / 2)
        if pieces and pieces[-1][2] == st:
            pieces[-1] = (pieces[-1][0], b, st)
        elif b > a:
            pieces.append((a, b, st))
    out = []
    for a, b, st in pieces:
        k = (s > a) & (s < b)
        ends = [np.array([np.interp(x, s, r[:, 0]), np.interp(x, s, r[:, 1])]) for x in (a, b)]
        out.append((np.vstack([ends[0], r[k], ends[1]]), st))
    return out


# --- surfaces from OSM (used when the route file has no surface placemark) ---

PAVED_SURFACE = "TarmacSmooth"


@dataclass
class SurfacePlan:
    """The surface at the line start and the changes along the route ("from here on")."""

    source: str  # "placemarks", "--surface" or "OSM"
    start: str
    start_note: str
    changes: list[dict]  # {surface, lat, lon, note, s}, a placemark's {look} too
    start_look: str | None = None  # the line start's look (core/surfaces.py ROAD_LOOKS), None: its kind's own

    def at(self, s: np.ndarray) -> np.ndarray:
        out = np.full(len(s), self.start, dtype=object)
        for c in self.changes:
            out[s >= c["s"]] = c["surface"]
        return out


def osm_surfaces(path: list[Node], tags: dict, inv: Transformer, gravel: str) -> SurfacePlan:
    """Paved / unpaved runs along the route from OSM tags, as stage-file surfaces (`PAVED_SURFACE` / `gravel`).
    Runs shorter than MIN_SURFACE_M (a bridge, a junction) join the run before; stretches without an OSM way
    (followed as drawn) keep the surface before them."""
    runs: list[list] = []  # [paved, from_s, to_s, label, why]
    pos = 0.0
    for a, b in zip(path, path[1:]):
        seg = float(np.hypot(b[0] - a[0], b[1] - a[1]))
        props = tags.get((a, b), {})
        paved, why = osm_paved(props)
        if paved is None and runs:
            paved, why = runs[-1][0], runs[-1][4]
        elif paved is None:
            paved, why = True, "no OSM road"
        if runs and runs[-1][0] == paved:
            runs[-1][2] = pos + seg
        else:
            runs.append([paved, pos, pos + seg, _label(props), why])
        pos += seg
    merged: list[list] = []
    for r in runs:
        if merged and (r[2] - r[1] < MIN_SURFACE_M or merged[-1][0] == r[0]):
            merged[-1][2] = r[2]
        else:
            merged.append(r)
    if len(merged) > 1 and merged[0][2] - merged[0][1] < MIN_SURFACE_M:
        merged[1][1] = 0.0
        merged.pop(0)
    route = _densify(np.array(path), 1.0)
    s_route = arc_length(route)

    def name(r):
        return PAVED_SURFACE if r[0] else gravel

    changes = []
    for r in merged[1:]:
        lon, lat = inv.transform(
            float(np.interp(r[1], s_route, route[:, 0])), float(np.interp(r[1], s_route, route[:, 1]))
        )
        note = f"OSM: {r[3]} ({r[4]}), {r[1] / 1000:.2f} km"
        changes.append({"surface": name(r), "lat": lat, "lon": lon, "note": note, "s": r[1]})
    first = merged[0]
    return SurfacePlan("OSM", name(first), f"from OSM: {first[3]} ({first[4]})", changes)


def surface_disagreements(plan: SurfacePlan, osm: SurfacePlan, length: float) -> list[str]:
    """Stretches of at least MIN_SURFACE_M where the placemarks' tarmac / gravel differs from OSM's."""
    s = np.arange(0.0, length, 5.0)
    if not len(s):
        return []
    mine, theirs = plan.at(s), osm.at(s)
    cat = {n: SURFACES[n].category for n in SURFACES}
    diff = np.array([cat[a] != cat[b] and {cat[a], cat[b]} <= {"Tarmac", "Gravel"} for a, b in zip(mine, theirs)])
    out, i = [], 0
    while i < len(s):
        if not diff[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(s) and diff[j + 1]:
            j += 1
        if s[j] - s[i] + 5.0 >= MIN_SURFACE_M:
            text = (
                f"{s[i] / 1000:.2f}-{(s[j] + 5) / 1000:.2f} km: the placemarks say {mine[i]}, OSM says"
                f" {'tarmac' if cat[theirs[i]] == 'Tarmac' else 'gravel'}"
            )
            out.append(note(text, s[i], s[j] + 5.0))
        i = j + 1
    return out


# --- one stage: analyse, report, write ---


@dataclass
class RouteAnalysis:
    """Everything import-route works out for one stage, before anything is written."""

    stage_id: str
    trace_file: Path
    trace: Trace
    desc: str
    crs: str
    t: Transformer
    inv: Transformer
    xy: np.ndarray  # the line, projected: the road
    features: list[dict]
    plan: Plan  # the line matched to OSM roads: what OSM knows about it (roads, surfaces, side roads)
    tags: dict
    roads: list[str]
    graph: RoadGraph
    placed: list[PlacedMark]
    runs: list[dict]
    surfaces: SurfacePlan
    osm: SurfacePlan
    warnings: list[str]
    errors: list[str]
    route_km: float  # the line's length
    build_dir: Path | None = None  # the stage's build folder (<project>/<stage>/build/): the roads and check views

    def timing(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for p in self.placed:
            if p.mark.timing:
                note = f"{p.mark.name}, {p.s / 1000:.2f} km"
                out.setdefault(p.mark.timing, []).append({"lat": p.lat, "lon": p.lon, "note": note})
        return out

    @property
    def path(self) -> list[Node]:
        """The line as route nodes (working CRS)."""
        return [(float(x), float(y)) for x, y in self.xy]


ROADS_CACHE_DAYS = 7  # an import reuses roads it fetched for the same area this recently


def _cached_roads(provider, area: Area, log) -> list[dict]:
    """The provider's roads for `area`, reused from <stage>/build/import/ when the same area (bbox, CRS, provider
    parameters) was fetched within ROADS_CACHE_DAYS. Re-importing a stage, or a GUI reopening a file, then needs
    no download."""
    import contextlib
    import io

    from ..core import fetched

    source = provider.info.id
    out_dir = area.kind_dir("import")
    path = out_dir / f"{source}.geojson"
    request = {
        "bbox": [round(v, 5) for v in (area.west, area.south, area.east, area.north)],
        "crs": area.crs,
        "params": getattr(provider, "params", {}),
    }
    old = out_dir / f"{source}.request.json"  # 0.2.0: the request beside the data, its age the data file's time
    if old.exists():
        try:
            if path.exists():
                fetched.put(out_dir, source, json.loads(old.read_text(encoding="utf-8")), path.stat().st_mtime)
            old.unlink()
        except (OSError, ValueError):
            pass
    rec = fetched.get(out_dir, source) if path.exists() else None
    if rec and rec.get("request") == request and fetched.age_days(rec) < ROADS_CACHE_DAYS:
        log(f"roads: {provider.info.title}, fetched {fetched.age_days(rec) * 24:.0f} h ago (cached)")
        return json.loads(path.read_text(encoding="utf-8"))["features"]
    log(
        f"roads: {provider.info.title} (downloading: can take a few minutes; busy or unreachable servers are retried, then the next server is tried)"
    )

    class _Lines(io.TextIOBase):  # the provider's progress lines go to `log` too
        def write(self, s: str) -> int:
            for line in s.splitlines():
                if line.strip():
                    log(line)
            return len(s)

    if log is print:  # already on the console
        path = provider.fetch(area, out_dir)
    else:
        with contextlib.redirect_stdout(_Lines()):
            path = provider.fetch(area, out_dir)
    fetched.put(out_dir, source, request)  # the project's record: a copied or unzipped project keeps its cache's age
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def load_stage(stage_id: str, location_id: str | None = None) -> tuple[Path, bool, str]:
    """The stage file's path (<location>/<stage>/<stage>.toml), whether it is new, and its text (the template's for
    a new one)."""
    if not STAGE_ID.match(stage_id):
        raise StageError(f"stage id {stage_id!r} must match {STAGE_ID.pattern}")
    path = stage_file_for(stage_id, location_id)
    created = not path.exists()
    text = (
        TEMPLATE.read_text(encoding="utf-8").replace("{{stage_id}}", stage_id) if created else path.read_text("utf-8")
    )
    return path, created, text


def _stage_trace(stage_id, trace_file, pick, use_points, reverse, crs, coords, use_trace, location_id, country):
    """The stage file, its table, the route file, the stage's trace (its line `coords` when given) and its working
    CRS: what analyse_route and stage_roads start from."""
    stage_file, created, text = load_stage(stage_id, location_id)
    raw = tomllib.loads(text)
    tf = read_trace(trace_file)
    trace: Trace = use_trace or pick_trace(tf, pick=pick, use_points=use_points, reverse=reverse)
    if coords is not None:
        if len(coords) < 2:
            raise RouteImportError(f"{stage_id}: the line needs at least two points")
        trace.coords = [(float(lon), float(lat)) for lon, lat in coords]
    lon0, lat0 = trace.coords[0]
    if not crs and (created or not raw.get("terrain", {}).get("crs")):
        country = country or (read_location(project_of(stage_file)) or {}).get("country") or country_at(lon0, lat0)
        crs = default_crs(lon0, lat0, country)
    return stage_file, raw, tf, trace, crs or raw["terrain"]["crs"]


def fetch_margin(raw: dict) -> float:
    """How far around a stage's line its roads are fetched (m), from its stage file's table."""
    return float(raw.get("terrain", {}).get("margin", FETCH_MARGIN_M))


def _roads_for(stage_id: str, stage_file: Path, raw: dict, xy: np.ndarray, crs: str, log) -> list[dict]:
    """The OSM roads around the line (`xy` in `crs`) plus the stage's margin: from the cache, else downloaded."""
    margin = fetch_margin(raw)
    inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    x0, y0 = xy.min(axis=0) - margin
    x1, y1 = xy.max(axis=0) + margin
    lons, lats = zip(*(inv.transform(x, y) for x in (x0, x1) for y in (y0, y1)))
    area = Area(stage_id, stage_id, min(lons), min(lats), max(lons), max(lats), crs, 1.0, root=build_dir(stage_file))
    return _cached_roads(registry.select("roads", area), area, log)


def stage_roads(
    stage_id: str,
    trace_file: str | Path,
    *,
    pick: str | None = None,
    reverse: bool = False,
    coords: list[tuple[float, float]] | None = None,
    use_trace: Trace | None = None,
    location_id: str | None = None,
    country: str | None = None,
    log=print,
) -> list[dict]:
    """The OSM roads analyse_route would load for the stage (the same area), to pass it as `features`: a caller can
    download them first, without holding what analyse_route's caller holds (the GUI's session lock, #220)."""
    stage_file, raw, _, trace, crs = _stage_trace(
        stage_id, trace_file, pick, False, reverse, None, coords, use_trace, location_id, country
    )
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xy = np.array([t.transform(lon, lat) for lon, lat in trace.coords])
    return _roads_for(stage_id, stage_file, raw, xy, crs, log)


def analyse_route(
    stage_id: str,
    trace_file: str | Path,
    *,
    pick: str | None = None,
    use_points: bool = False,
    reverse: bool = False,
    surface: str | None = None,
    gravel: str = DEFAULT_SURFACE,
    crs: str | None = None,
    roads_file: str | Path | None = None,
    features: list[dict] | None = None,
    marks: list[Mark] | None = None,
    coords: list[tuple[float, float]] | None = None,
    use_trace: Trace | None = None,  # a stage that is not in the file yet (drawn in the GUI)
    location_id: str | None = None,  # the stage's location (its folder), for a stage file not made yet
    country: str | None = None,  # the location's country, for the working CRS (default: its location.toml)
    log=print,
) -> RouteAnalysis:
    """Match one stage of a route file to OSM roads and place its placemarks. Writes nothing (the roads download
    is cached under <stage>/build/import/). Surfaces: the placemarks if there are any, else `surface` for the whole
    stage, else OSM (tarmac / `gravel`). `features`: OSM roads already loaded (in the stage's CRS), e.g. from an
    earlier analysis of the same stage. `marks`, `coords`: the stage's placemarks and line (lon, lat) instead of the file's (edited in the GUI)."""
    stage_file, raw, tf, trace, crs = _stage_trace(
        stage_id, trace_file, pick, use_points, reverse, crs, coords, use_trace, location_id, country
    )
    if marks is not None:
        trace.marks, trace.unknown = list(marks), []
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    xy = np.array([t.transform(lon, lat) for lon, lat in trace.coords])
    log(f"trace: {tf.path.name} ({tf.format}), {trace.description}, {len(xy)} points, CRS {crs}")
    if trace.marks:
        log("placemarks: " + ", ".join(repr(m.name) for m in trace.marks))
    if trace.skipped:
        log("not used: " + ", ".join(repr(n) for n in trace.skipped))
    for n in trace.unknown:
        hint = surface_hint(n)
        if hint:
            log(f"  WARNING: {n!r} is ignored: surface placemarks use the stage file's names; write {hint}")
        else:
            log(
                f"  WARNING: {n!r} has this stage's code but is not a placemark name, so it is ignored. Names:"
                f" {', '.join(sorted(set(TIMING_WORDS.values())))}; surfaces {', '.join(SURFACE_WORDS.values())}"
            )

    # roads around the trace
    if features is not None:
        pass
    elif roads_file:
        fc = json.loads(Path(roads_file).read_text(encoding="utf-8"))
        rcrs = ((fc.get("crs") or {}).get("properties") or {}).get("name")
        if rcrs and rcrs != crs:
            raise RouteImportError(f"{roads_file} is in {rcrs}, the stage works in {crs}")
        features = fc["features"]
    else:
        features = _roads_for(stage_id, stage_file, raw, xy, crs, log)

    plan = plan_route(features, xy, trace.kind)
    desc = " ".join(f"{tf.path.name}, {trace.description}".split())  # names from the file may hold newlines
    tags = _edge_tags(features)
    roads = roads_along(plan.path, tags)
    graph = RoadGraph(features, roads)
    warnings: list[str] = []

    # placemarks on the line (the road)
    line = [(float(x), float(y)) for x, y in xy]
    placed = place_marks(trace.marks, line, t, inv)
    route_len = float(arc_length(xy)[-1])
    errors, mark_warnings = check_marks(placed, route_len)
    warnings += mark_warnings
    if sum(p.mark.timing == "split" for p in placed) == 1:
        placed = [p for p in placed if p.mark.timing != "split"]  # one split: the build puts two at 1/3 and 2/3

    # surfaces: the placemarks, else --surface for the whole stage, else OSM
    osm = osm_surfaces(plan.path, tags, inv, gravel)
    dense = _densify(xy, 1.0)
    for c in osm.changes:  # where OSM's changes are along the line
        c["s"] = float(project(np.array([t.transform(c["lon"], c["lat"])]), dense, arc_length(dense))[0][0])
    if any(p.mark.surface for p in placed):
        start_surface, start_note, later, start_look = split_start_surface(placed, surface)
        if not surface and start_note.startswith("default"):  # no placemark at the line start: OSM's surface there
            start_surface, start_note = osm.start, f"{osm.start_note}; no surface placemark at the line start"
        changes, current = [], (start_surface, start_look)
        for p in later:
            if (p.mark.surface, p.mark.look) == current:  # the same again: nothing changes there, so it is left out
                continue
            note_p = f"{p.mark.name}, {p.s / 1000:.2f} km"
            changes.append(
                {"surface": p.mark.surface, "look": p.mark.look, "lat": p.lat, "lon": p.lon, "note": note_p, "s": p.s}
            )
            current = (p.mark.surface, p.mark.look)
        surfaces = SurfacePlan("placemarks", start_surface, start_note, changes, start_look)
        warnings += [note(f"surface: {d}", *d.span) for d in surface_disagreements(surfaces, osm, route_len)]
    elif surface:
        surfaces = SurfacePlan("--surface", surface, "--surface", [])
    else:
        surfaces = osm

    return RouteAnalysis(
        stage_id, tf.path, trace, desc, crs, t, inv, xy, features, plan, tags, roads, graph, placed,
        road_runs(plan.path, tags), surfaces, osm, warnings, errors, route_len / 1000, build_dir(stage_file),
    )  # fmt: skip


def package_id(stage_id: str) -> str:
    """The [export.package] id ([A-Za-z0-9]+) for a stage id: "la_fauge_ss1" -> "LaFaugeSs1"."""
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z0-9]+", stage_id) if p) or "Stage"


def set_stage_names(text: str, label: str, place: str | None = None) -> str:
    """Stage-file text with [stage] name, title and [event] code from the stage's name in the route file: "SS1
    Maurines" (or the folder "SS1" with the place "Maurines") gives name "Maurines", title "SS1 Maurines", code "SS1"."""
    code, _, rest = label.partition(" ")
    where = place or rest.strip()
    full = f"{code} {where}" if where and where != rest.strip() else label
    text = set_keys(text, "stage", {"name": where or label, "title": full})
    return set_keys(text, "event", {"code": code}) if where else text


def named_in_folder(folder: str, label: str, place: str | None) -> tuple[str, str | None]:
    """A stage's name and place in a route file, with the code its folder is found by: the app takes a stage's folder
    from its code (stage_id_for). "Test road" in ss1 -> "SS1 Test road": the whole name is its place, but for another
    stage code before it ("SS8 Maurines" -> "SS1 Maurines"). As given when the code is the folder's already."""
    from ..core.route_store import _code_place

    if (
        slug(_code_place(label, place)[0]) or "stage"
    ) == folder:  # "stage": a code without Latin letters (stage_id_for)
        return label, place
    code, _, rest = label.strip().partition(" ")
    own = rest.strip() if re.fullmatch(r"[A-Za-z]{2}\d+", code) else label.strip()  # SS8, ES3, TC1; not a road's D21
    where = (place or "").strip()
    if not where or where == rest.strip():  # none of its own: read from the name, without its first word
        where = own
    return f"{folder.upper()} {where}".strip(), where or None


def stage_text(
    a: RouteAnalysis,
    text: str,
    created: bool,
    location: dict[str, str] | None,
    path: Path,
    title: str | None = None,  # the stage's name if renamed (GUI), else the line / folder name
    place: str | None = None,  # the stage's place if edited (GUI), else the folder description / name after the code
    author: dict | None = None,  # the route file's author: {name, email, url}
    check: bool = True,
    crs: str | None = None,  # the working CRS asked for (--crs): an existing stage takes it too
) -> str:
    """The stage file with [route], [timing] and [source] replaced (and, for a new file, names filled in). check: the
    whole file checked too (the stage file before and after), as it is written; without, only the tables written (to
    compare it with the file, Session.route_changed)."""
    comment = [
        f"From `import-route` ({a.desc}): the line is {a.route_km:.2f} km, from the line start to the line end;",
        "it is in the stage's route file and the build uses it as the road's centre line.",
    ]
    sp = a.surfaces
    blocks = {
        "route": route_block(
            a.roads,
            length_line(text) or DEFAULT_LENGTH_LINE,
            sp.start,
            sp.start_note,
            sp.changes,
            comment,
            sp.start_look,
        ),
        "source": source_block(  # the author here too: a stage file shared alone keeps its credit (CC BY-SA)
            a.trace_file.name, title or a.trace.name, "The line is the road: the build follows it as drawn.", author
        ),
        "junctions": junctions_block(a.trace.side_roads),
    }
    timing = a.timing()
    if timing:
        s_of = {p.mark.timing: p.s for p in a.placed if p.mark.timing}
        info = []
        if "start" in s_of:
            info.append(f"run-up {s_of['start']:.0f} m")
        if "start" in s_of and "finish" in s_of:
            info.append(f"timed {(s_of['finish'] - s_of['start']) / 1000:.2f} km")
        if "finish" in s_of and "stop" in s_of:
            info.append(f"stop {s_of['stop'] - s_of['finish']:.0f} m after the finish")
        blocks["timing"] = timing_block(timing, [f"Timing from the placemarks: {', '.join(info)}."] if info else [])
    else:
        blocks["timing"] = "[timing]\n\n"
    new_text = replace_blocks(text, blocks)
    name = title or a.trace.name
    unnamed = tomllib.loads(text).get("stage", {}).get("name") == "TODO"  # made by `new`: the template's
    if (created or title or unnamed) and name:  # a new file, or a stage renamed in the app
        where = place if place is not None else (None if title else a.trace.place)
        new_text = set_stage_names(new_text, *named_in_folder(path.stem, name, where))
    if re.search(r'(?m)^\[export\.package\]\s*\nid = "TODO"', new_text):  # the template's: named after the stage
        new_text = set_keys(new_text, "export.package", {"id": package_id(a.stage_id)})
    if created or crs:  # the stage's working CRS: the one asked for, else its country's (core.crs)
        new_text = set_crs(new_text, crs or a.crs)
    if created:
        new_text = start_text(new_text, (read_location(project_of(path)) or location or {}).get("country"))

    # checks: the result parses and the written tables are valid
    new_raw = tomllib.loads(new_text)
    RouteConfig.model_validate(new_raw["route"])
    Timing.model_validate(new_raw.get("timing", {}))
    if not check:
        return new_text
    loc = read_location(project_of(path)) or location  # the project file's [location], or the one it will get
    try:
        parse_stage(text, str(path), loc)
        complete = True
    except StageError:
        complete = False  # a new or half-filled stage (TODOs left): only the written tables are checked
    if complete:
        parse_stage(new_text, str(path), loc)
    return new_text


def report(a: RouteAnalysis, log=print) -> None:
    p = a.plan
    log(f"OSM: the line within {p.trace_to_route_p95_m:.1f} m of OSM roads (95 %), max {p.trace_to_route_max_m:.1f} m")
    if p.trace_to_route_max_m > TRACE_WARN_M:
        log(
            f"  <-- the line is up to {p.trace_to_route_max_m:.0f} m from OSM roads: road names and surfaces may be off"
        )
    for end, d in (("start", p.end_snap_m[0]), ("end", p.end_snap_m[1])):
        if d > SNAP_WARN_M:
            log(f"  <-- line {end} is {d:.0f} m from the nearest road node")
    log(f"length: {a.route_km:.2f} km")
    log("roads: " + (", ".join(a.roads) or "- (no OSM refs)"))
    log("along: " + ", ".join(f"{r['road']} {r['from_km']}-{r['to_km']}" for r in a.runs))
    log(f"  surface from the line start: {a.surfaces.start} ({a.surfaces.start_note})")
    for c in a.surfaces.changes if a.surfaces.source == "OSM" else []:
        log(f"  {c['s'] / 1000:6.2f} km  {c['surface']} ({c['note']})")
    for pm in a.placed:
        what = " + ".join(x for x in (pm.mark.timing, pm.mark.surface) if x)
        log(f"  {pm.s / 1000:6.2f} km  {pm.mark.name!r}: {what} ({pm.off:.1f} m off the line)")
    for w in a.warnings:
        log(f"  warning: {w}")


def view_marks(a: RouteAnalysis, placed: list[PlacedMark] | None = None) -> list[dict]:
    return [
        {
            "name": f"{p.mark.name} ({p.s / 1000:.2f} km)",
            "lat": p.lat,
            "lon": p.lon,
            "xy": a.t.transform(p.lon, p.lat),
            "kind": p.mark.timing or "surface",
        }
        for p in (a.placed if placed is None else placed)
    ]


def write_views(a: RouteAnalysis) -> list[Path]:
    """Check views (not part of the stage): <stage>/build/import/route.png and route.html (OSM map)."""
    from ..preview import render_import, render_import_html

    view_dir = (a.build_dir or build_dir(stage_file_for(a.stage_id))) / "import"
    title = f"{a.stage_id}: {a.desc}"
    vm = view_marks(a)
    segments = route_segments(a.path, a.surfaces, a.placed)
    return [
        render_import(
            a.features, a.xy, np.array(a.plan.path), [], view_dir / "route.png", title, marks=vm, segments=segments,
            crs=a.crs,
        ),
        render_import_html(a.trace.coords, a.trace.coords, [], view_dir / "route.html", title, marks=vm),
    ]  # fmt: skip


@dataclass
class ImportResult:
    stage_path: Path
    created: bool
    written: bool
    text: str
    analysis: RouteAnalysis
    views: list[Path]

    # the fields callers used before RouteAnalysis existed
    @property
    def roads(self) -> list[str]:
        return self.analysis.roads

    @property
    def marks(self) -> list[PlacedMark]:
        return self.analysis.placed

    @property
    def route_km(self) -> float:
        return self.analysis.route_km


def import_route(
    stage_id: str,
    trace_file: str | Path,
    *,
    pick: str | None = None,
    use_points: bool = False,
    reverse: bool = False,
    surface: str | None = None,
    gravel: str = DEFAULT_SURFACE,
    crs: str | None = None,
    roads_file: str | Path | None = None,
    dry_run: bool = False,
    location: dict[str, str] | None = None,  # [location] keys for a new stage file (id, name, country)
    analysis: RouteAnalysis | None = None,  # already analysed (the GUI): the other route options are not used
    title: str | None = None,  # the stage's name if renamed (GUI)
    place: str | None = None,  # the stage's place if edited (GUI)
    author: dict | None = None,  # the route file's author (GUI; else read from the KML)
    log=print,
) -> ImportResult:
    location_id = (location or {}).get("id")
    path, created, text = load_stage(stage_id, location_id)
    a = analysis or analyse_route(
        stage_id, trace_file, pick=pick, use_points=use_points, reverse=reverse, surface=surface, gravel=gravel,
        crs=crs, roads_file=roads_file, location_id=location_id, country=(location or {}).get("country"), log=log,
    )  # fmt: skip
    if a.errors:
        views = write_views(a)
        raise RouteImportError(f"{a.desc}:\n  " + "\n  ".join(a.errors) + f"\n  See {views[1]}.")
    if author is None and a.trace_file.suffix.lower() in (".kml", ".kmz", ".acrmg"):
        from ..core.kml_edit import read_author

        author = read_author(read_trace(a.trace_file))
    new_text = stage_text(a, text, created, location, path, title, place, author, crs=crs)
    report(a, log)
    views = write_views(a)
    log("check: " + "  ".join(str(v) for v in views))

    written = not dry_run
    if written:
        project = project_of(path)
        made = write_location(project, {"id": project.name, **(location or {})}, author)  # a new one only
        if made:
            log(f"created {made}")
        elif author and not read_location_author(project):  # the location's author, when it has none yet
            set_location_author(project, author)
        stamp_app_version(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new_text, encoding="utf-8", newline="\n")
        log(f"{'created' if created else 'updated'} {path}")
        if a.trace_file.suffix.lower() != ".acrmg":  # from a route file: the stage's line goes in its route file
            log(f"wrote {write_stage_route(path.parent, a.trace, title or a.trace.name, place)}")
        if created:
            log(f"fill in the TODOs, then: validate {stage_id} / build {stage_id}")
        else:
            log(f"next: build {stage_id}")
    return ImportResult(path, created, written, new_text, a, views)


def write_stage_route(folder: Path, trace: Trace, name: str, place: str | None = None) -> Path:
    """The stage's route file (<stage>/<stage>.route.geojson) from one stage of a route file: its line, its
    placemarks and its side roads."""
    from ..core.files import write_atomic
    from ..core.route_store import _code_place, _dumps, route_file, stage_document

    place = place if place is not None else trace.place
    named = _code_place(name, place)[0]  # as in the file: its placemarks have it
    code, place = _code_place(*named_in_folder(folder.name, name, place))
    marks = []
    for m in trace.marks:  # named without the stage code (the route file is the stage's)
        words = m.name.split()
        if len(words) > 1 and words[0].casefold() in (named.casefold(), code.casefold()):
            words = words[1:]
        marks.append(Mark(" ".join(words), m.lon, m.lat, m.timing, m.surface, m.look))
    side = [(sr.name, list(sr.coords)) for sr in trace.side_roads] if trace.side_roads is not None else None
    zones = [(z.length_m, list(z.coords)) for z in trace.side_zones] if trace.side_roads is not None else None
    doc = stage_document(code, place, None, trace.coords, marks, side, zones)
    out = route_file(folder)
    write_atomic(out, _dumps(doc))
    return out


# --- a whole file: one location, one stage per folder ---


def slug(text: str) -> str:
    """Lowercase ASCII id: "Lozère" -> "lozere", "SS1" -> "ss1"."""
    import unicodedata

    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_.lower()).strip("_")


def country_at(lon: float, lat: float) -> str | None:
    """ISO country for a point where we can tell cheaply (a national provider's envelope), else None."""
    return registry.country_at(lon, lat)


@dataclass
class FileStage:
    label: str  # folder or line name, e.g. "SS1 Maurines"
    stage_id: str  # <location>_<stage>: <location>/<stage>/<stage>.toml
    marks: int  # placemarks of this stage (0: a liaison, or a route still to be marked)


@dataclass
class FilePlan:
    """A whole route file: one location, one stage per folder (or line)."""

    trace_file: Path
    location: dict[str, str]  # [location] keys for new stage files
    stages: list[FileStage]


def stage_id_for(loc_id: str, label: str) -> str:
    """The stage file id of a stage: <location id>_<stage code>, e.g. "lozere_ss1" for "SS1 Maurines"."""
    code, _, place = label.partition(" ")
    return f"{loc_id}_{slug(code if place.strip() else label) or 'stage'}"


def plan_file(
    trace_file: str | Path, *, location: str | None = None, prefix: str | None = None, country: str | None = None
) -> FilePlan:
    """The location (the file's name, or `location`) and a stage id per stage line:
    <location id>_<stage code>, e.g. lozere_ss1."""
    tf = read_trace(trace_file)
    name = location or tf.document or ""
    loc_id = prefix or slug(name) or slug(tf.path.stem)
    if tf.format == "acrmg":  # a project: its own [location], unless renamed (`location`)
        own = read_location(tf.path.parent) or {}
        name = location or own.get("name") or name
        loc_id = prefix or (slug(location) if location else own.get("id") or tf.path.parent.name)
        country = country or own.get("country")
    first = tf.lines[0].coords[0] if tf.lines else (tf.points[0].lon, tf.points[0].lat) if tf.points else None
    there = country_at(*first) if first else None  # a new project's empty route file has no point yet
    loc = {"id": loc_id}
    if name:
        loc["name"] = name
    if country or there:
        loc["country"] = country or there
    stages, used = [], set()
    for label in stage_labels(tf):
        trace = pick_trace(tf, pick=label)
        sid = stage_id_for(loc_id, label)
        base, n = sid, 2
        while sid in used:
            sid, n = f"{base}_{n}", n + 1
        used.add(sid)
        stages.append(FileStage(label, sid, len(trace.marks)))
    return FilePlan(tf.path, loc, stages)


def import_all(
    trace_file: str | Path,
    *,
    location: str | None = None,
    prefix: str | None = None,
    country: str | None = None,
    log=print,
    **kw,
) -> list[ImportResult]:
    """Import every stage of a file: the file is one location (its name, or `location`), each folder (or line) one
    stage, written as <location id>/<stage code>/<stage code>.toml (stage id <location id>_<stage code>). Lines without any placemark (liaisons) are skipped.
    A new stage file gets [location] filled in; existing ones keep theirs."""
    fp = plan_file(trace_file, location=location, prefix=prefix, country=country)
    loc = fp.location
    log(f"{fp.trace_file.name}: location {loc.get('name', '-')} (id {loc['id']}), {len(fp.stages)} stage line(s)")
    results, failed = [], []
    for st in fp.stages:
        if not st.marks:
            log(f"\n{st.label}: no placemarks, skipped (a liaison?)")
            continue
        log(f"\n{st.label} -> {st.stage_id}")
        try:
            results.append(import_route(st.stage_id, trace_file, pick=st.label, location=loc, log=log, **kw))
        except (RouteImportError, TraceError, StageError) as e:
            failed.append(st.label)
            log(f"  FAILED: {e}")
    log(f"\n{len(results)} imported" + (f", failed: {', '.join(failed)}" if failed else ""))
    if failed:
        raise RouteImportError(f"{len(failed)} of {len(results) + len(failed)} stages failed: {', '.join(failed)}")
    return results
