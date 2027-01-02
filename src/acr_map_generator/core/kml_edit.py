"""Route files written back as KML with stages' placemarks replaced (the GUI's edits).

From a KML or KMZ the document is kept as it is (folders, styles, notes, other placemarks): only the placemarks of
the edited stages are removed and the new ones added, in the stage's folder (or, for a stage that is a named line,
at the top with the stage code: "SS1 start"). A GPX or GeoJSON file becomes a new KML: one folder per stage with
its line ("route") and placemarks.
"""

from __future__ import annotations

import html
import io
import os
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from .trace import (
    SIDE_ROADS_FOLDER,
    Mark,
    StageEntry,
    TraceError,
    TraceFile,
    _base,
    _fold,
    _route_owner,
    _side_owner,
    pick_trace,
    stage_code,
    stage_entries,
)

KML_NS = "http://www.opengis.net/kml/2.2"
for _prefix, _uri in {
    "": KML_NS,
    "gx": "http://www.google.com/kml/ext/2.2",
    "atom": "http://www.w3.org/2005/Atom",
    "xal": "urn:oasis:names:tc:ciq:xsdschema:xAL:2.0",
}.items():
    ET.register_namespace(_prefix, _uri)


def _k(tag: str) -> str:
    return f"{{{KML_NS}}}{tag}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


@dataclass
class StageEdit:
    label: str  # the stage, as stage_labels() names it
    marks: list[Mark] | None = None  # its placemarks now (None: unchanged)
    coords: list[tuple[float, float]] | None = None  # its line now, lon / lat (None: unchanged)
    color: str | None = None  # its line colour now, "#rrggbb" (None: unchanged)
    name: str | None = None  # its new name, e.g. "SS3 Maurines" (None: unchanged)
    place: str | None = None  # its place, the folder's description (None: unchanged)
    new: bool = False  # a stage not in the file yet: written as a new folder (line "route" and its placemarks)
    # its side roads now, (name, [(lon, lat), ...]) each, written as its "sideRoads" sub-folder (None: unchanged)
    side_roads: list[tuple[str, list[tuple[float, float]]]] | None = None
    # its side-road zones, (length m, outer ring [(lon, lat), ...]) each, polygons in the same folder
    side_zones: list[tuple[float, list[tuple[float, float]]]] | None = None
    deleted: bool = False  # Delete stage (GUI): left out of the project on Save, its folder into the recycle bin
    # the road's edges drawn, [{side, coords, vertices: [(lon, lat), ...]}] (None: unchanged; a project only)
    road_edges: list[dict] | None = None
    unread: dict | None = None  # what its route file has that the app does not read (core/newer.py)


SIDE_ROAD_COLOR = "#ff8a3d"  # the side roads' line colour in the file (as the app draws them)


def _side_roads_folder(roads: list[tuple[str, list[tuple[float, float]]]], zones=None) -> ET.Element:
    """A stage's "sideRoads" sub-folder: one line per side road, from the junction to the tape, and the zones that
    set their length (polygons named "150 m")."""
    folder = ET.Element(_k("Folder"))
    ET.SubElement(folder, _k("name")).text = "sideRoads"
    ET.SubElement(
        folder, _k("description")
    ).text = "Side roads at this stage's junctions, each from the junction to where it is taped off (ACR Map Generator)"
    for name, coords in roads:
        pm = ET.SubElement(folder, _k("Placemark"))
        ET.SubElement(pm, _k("name")).text = name or "side road"
        _set_line_color(pm, SIDE_ROAD_COLOR)
        ls = ET.SubElement(pm, _k("LineString"))
        ET.SubElement(ls, _k("tessellate")).text = "1"
        ET.SubElement(ls, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in coords)
    for length, ring in zones or []:
        pm = ET.SubElement(folder, _k("Placemark"))
        ET.SubElement(pm, _k("name")).text = f"{length:g} m"
        st = ET.SubElement(pm, _k("Style"))
        ls = ET.SubElement(st, _k("LineStyle"))
        ET.SubElement(ls, _k("color")).text = "ff3d8aff"  # aabbggrr: the side roads' orange
        ET.SubElement(ls, _k("width")).text = "2"
        ps = ET.SubElement(st, _k("PolyStyle"))
        ET.SubElement(ps, _k("color")).text = "333d8aff"
        poly = ET.SubElement(pm, _k("Polygon"))
        ring_el = ET.SubElement(ET.SubElement(poly, _k("outerBoundaryIs")), _k("LinearRing"))
        closed = list(ring) + [ring[0]]
        ET.SubElement(ring_el, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in closed)
    return folder


def _put_side_roads(stage_folder: ET.Element, roads: list[tuple[str, list[tuple[float, float]]]], zones=None) -> None:
    """Replace the stage folder's sideRoads sub-folder(s) with one holding `roads` and `zones`."""
    for c in [c for c in stage_folder if _local(c.tag) == "Folder" and _fold(_name(c)) == SIDE_ROADS_FOLDER]:
        stage_folder.remove(c)
    stage_folder.append(_side_roads_folder(roads, zones))


def _placemark(name: str, lon: float, lat: float) -> ET.Element:
    pm = ET.Element(_k("Placemark"))
    ET.SubElement(pm, _k("name")).text = name
    pt = ET.SubElement(pm, _k("Point"))
    ET.SubElement(pt, _k("coordinates")).text = f"{lon:.7f},{lat:.7f},0"
    return pm


def _point_of(pm: ET.Element) -> tuple[float, float] | None:
    """The placemark's Point (lon, lat), or None for a line or anything else."""
    pt = next((g for g in pm.iter() if _local(g.tag) == "Point"), None)
    coords = next((c for c in pt if _local(c.tag) == "coordinates"), None) if pt is not None else None
    try:
        lon, lat = (float(v) for v in (coords.text or "").split(",")[:2])
    except (AttributeError, ValueError):
        return None
    return lon, lat


def _name(el: ET.Element) -> str:
    c = next((c for c in el if _local(c.tag) == "name"), None)
    return (c.text or "").strip() if c is not None else ""


def _folders(el: ET.Element, path: str = ""):
    """(Folder element, folder path) like trace._placemarks names them."""
    for c in el:
        tag = _local(c.tag)
        if tag == "Folder":
            p = f"{path}/{_name(c) or 'folder'}" if path else (_name(c) or "folder")
            yield c, p
            yield from _folders(c, p)
        elif tag in ("Document", "kml"):
            yield from _folders(c, path)


def _placemarks(el: ET.Element, folder: str = ""):
    """(Placemark, folder path), as trace._placemarks walks them."""
    for c in el:
        tag = _local(c.tag)
        if tag == "Placemark":
            yield c, folder
        elif tag == "Folder":
            name = _name(c) or "folder"
            yield from _placemarks(c, f"{folder}/{name}" if folder else name)
        elif tag in ("Document", "kml"):
            yield from _placemarks(c, folder)


LINE_TAGS = ("LineString", "Track", "MultiGeometry", "MultiTrack")


def _line_placemarks(root: ET.Element, entry: StageEntry) -> list[ET.Element]:
    """The placemark(s) holding a stage's line (a line split in parts has several); in its folder or its "route"
    sub-folder, never in its sideRoads folder."""
    found = []
    for pm, folder in _placemarks(root):
        if _side_owner(folder) is not None or _route_owner(folder) != entry.line.folder:
            continue
        if not any(_local(g.tag) in ("LineString", "Track") for g in pm.iter()):
            continue
        if entry.alone or _base(_name(pm)) == _base(entry.line.name):
            found.append(pm)
    return found


def _replace_line(root: ET.Element, parents: dict, entry: StageEntry, coords) -> None:
    """The stage's line placemark(s) become one placemark with a LineString of `coords`."""
    found = _line_placemarks(root, entry)
    if not found:
        raise TraceError(f"the line of {entry.label!r} was not found in the file")
    first, rest = found[0], found[1:]
    for g in [g for g in first if _local(g.tag) in LINE_TAGS]:
        first.remove(g)
    ls = ET.SubElement(first, _k("LineString"))
    ET.SubElement(ls, _k("tessellate")).text = "1"
    ET.SubElement(ls, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in coords)
    for pm in rest:
        parents[pm].remove(pm)


def _main_member(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    """A KMZ's main document: doc.kml by convention, else the first .kml at the top level (as trace.read_kmz)."""
    kmls = [i for i in z.infolist() if i.filename.lower().endswith(".kml")]
    return next((i for i in kmls if i.filename.lower() == "doc.kml"), None) or min(
        kmls, key=lambda i: (i.filename.count("/"), i.filename)
    )


# --- line colours: KML stores them as aabbggrr in a LineStyle, inline or shared (styleUrl, StyleMap, and Google
# Earth's gx:CascadingStyle) ---


def _kml_to_hex(c: str) -> str | None:
    c = (c or "").strip().lstrip("#")
    if len(c) != 8:
        return None
    try:
        int(c, 16)
    except ValueError:
        return None
    return f"#{c[6:8]}{c[4:6]}{c[2:4]}".lower()


def _hex_to_kml(h: str) -> str:
    h = h.strip().lstrip("#")
    if len(h) != 6:
        raise TraceError(f"colour {h!r}: give #rrggbb")
    int(h, 16)
    return f"ff{h[4:6]}{h[2:4]}{h[0:2]}".lower()


def _by_id(root: ET.Element) -> dict[str, ET.Element]:
    out = {}
    for el in root.iter():
        for k, v in el.attrib.items():
            if _local(k) == "id":
                out[v] = el
    return out


def _line_color_of(el: ET.Element, ids: dict, depth: int = 0) -> str | None:
    """The line colour an element gives: a Placemark (inline Style first, then its styleUrl), a Style, a StyleMap
    (its "normal" pair) or a gx:CascadingStyle (its Style)."""
    if el is None or depth > 6:
        return None
    tag = _local(el.tag)
    if tag in ("Style", "CascadingStyle", "Placemark"):
        for st in [el] if tag == "Style" else [c for c in el if _local(c.tag) == "Style"]:
            for ls in (c for c in st if _local(c.tag) == "LineStyle"):
                col = next((c for c in ls if _local(c.tag) == "color"), None)
                if col is not None and _kml_to_hex(col.text):
                    return _kml_to_hex(col.text)
    if tag == "StyleMap":
        for pair in (c for c in el if _local(c.tag) == "Pair"):
            key = next((c.text for c in pair if _local(c.tag) == "key"), "")
            if (key or "").strip() == "normal":
                url = next((c for c in pair if _local(c.tag) == "styleUrl"), None)
                inline = next((c for c in pair if _local(c.tag) == "Style"), None)
                return _line_color_of(inline, ids, depth + 1) or _url_color(url, ids, depth)
    if tag == "Placemark":
        return _url_color(next((c for c in el if _local(c.tag) == "styleUrl"), None), ids, depth)
    return None


def _url_color(url: ET.Element | None, ids: dict, depth: int) -> str | None:
    if url is None or not (url.text or "").strip().startswith("#"):
        return None
    return _line_color_of(ids.get(url.text.strip()[1:]), ids, depth + 1)


def line_colors(tf: TraceFile) -> dict[str, str]:
    """Stage label -> its line colour ("#rrggbb") as the file gives it (KML / KMZ, a project)."""
    if tf.format == "acrmg":
        return dict(tf.meta.get("colors") or {})
    if tf.format not in ("kml", "kmz"):
        return {}
    root = ET.fromstring(_kml_bytes(tf))
    ids = _by_id(root)
    out = {}
    for entry in stage_entries(tf):
        for pm in _line_placemarks(root, entry):
            c = _line_color_of(pm, ids)
            if c:
                out[entry.label] = c
                break
    return out


def _set_line_color(pm: ET.Element, color: str) -> None:
    """An inline LineStyle on the line's placemark (it takes precedence over a shared style)."""
    st = next((c for c in pm if _local(c.tag) == "Style"), None)
    if st is None:
        st = ET.Element(_k("Style"))
        name = next((i for i, c in enumerate(pm) if _local(c.tag) == "name"), -1)
        pm.insert(name + 1, st)
    ls = next((c for c in st if _local(c.tag) == "LineStyle"), None)
    if ls is None:
        ls = ET.SubElement(st, _k("LineStyle"))
    col = next((c for c in ls if _local(c.tag) == "color"), None)
    if col is None:
        col = ET.Element(_k("color"))
        ls.insert(0, col)
    col.text = _hex_to_kml(color)
    if next((c for c in ls if _local(c.tag) == "width"), None) is None:
        ET.SubElement(ls, _k("width")).text = "4"


def _kml_bytes(tf: TraceFile) -> bytes:
    if tf.format == "kmz":
        with zipfile.ZipFile(tf.path) as z:
            return z.read(_main_member(z))
    return tf.path.read_bytes()


def _stage_folder(ed: StageEdit) -> ET.Element:
    """A new stage as a KML folder: its line ("route") and its placemarks."""
    folder = ET.Element(_k("Folder"))
    ET.SubElement(folder, _k("name")).text = ed.name or ed.label
    if ed.place:
        ET.SubElement(folder, _k("description")).text = ed.place
    line = ET.SubElement(folder, _k("Placemark"))
    ET.SubElement(line, _k("name")).text = "route"
    if ed.color:
        _set_line_color(line, ed.color)
    ls = ET.SubElement(line, _k("LineString"))
    ET.SubElement(ls, _k("tessellate")).text = "1"
    ET.SubElement(ls, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in ed.coords or [])
    for m in ed.marks or []:
        folder.append(_placemark(m.name, m.lon, m.lat))
    if ed.side_roads is not None:
        folder.append(_side_roads_folder(ed.side_roads, ed.side_zones))
    return folder


def _edited_document(tf: TraceFile, edits: list[StageEdit]) -> ET.ElementTree:
    root = ET.fromstring(_kml_bytes(tf))
    entries = {e.label: e for e in stage_entries(tf)}
    parents = {c: p for p in root.iter() for c in p}
    doc = root if _local(root.tag) == "Document" else next((c for c in root if _local(c.tag) == "Document"), root)
    folders = dict((p, f) for f, p in _folders(root))
    for ed in edits:
        if ed.new:
            doc.append(_stage_folder(ed))
            _code_and_place(doc[-1])
            continue
        entry = entries[ed.label]
        if ed.coords is not None:
            _replace_line(root, parents, entry, ed.coords)
        if ed.side_roads is not None:
            if not entry.alone:
                raise TraceError(
                    f"{ed.label}: side roads go in the stage's own folder (sideRoads inside it); this stage is a line"
                    " outside a folder of its own"
                )
            _put_side_roads(folders[entry.line.folder], ed.side_roads, ed.side_zones)
        if ed.color is not None:
            for pm in _line_placemarks(root, entry)[:1]:
                _set_line_color(pm, ed.color)
        if ed.marks is None:
            continue
        old = pick_trace(tf, pick=ed.label).marks
        # the stage's placemarks as they were: same name, same point
        for pm in [pm for pm in root.iter() if _local(pm.tag) == "Placemark"]:
            pt = _point_of(pm)
            if pt is None:
                continue
            if any(_name(pm) == m.name and abs(pt[0] - m.lon) < 1e-6 and abs(pt[1] - m.lat) < 1e-6 for m in old):
                parents[pm].remove(pm)
        new_code = stage_code(ed.name) if ed.name else entry.code
        if entry.alone:
            home, prefix = folders[entry.line.folder], ""
        else:
            home, prefix = doc, f"{new_code} "
        for m in ed.marks:
            words = m.name.split()
            if prefix and len(words) > 1 and words[0].casefold() == entry.code.casefold():
                words = words[1:]  # the old stage code: the new one is put in front
            name = prefix + " ".join(words) if prefix else m.name
            home.append(_placemark(name, m.lon, m.lat))
    for ed in edits:
        if ed.place is not None and not ed.new:
            _set_place(folders, entries[ed.label], ed.place, root)
    for ed in edits:
        if ed.name and not ed.new:
            _rename(root, folders, entries[ed.label], ed.name)
    for entry in entries.values():  # every stage folder written as its code, with the place as its description
        if entry.alone:
            _code_and_place(folders[entry.line.folder])
    return ET.ElementTree(root)


def _code_and_place(folder: ET.Element) -> None:
    """A stage folder named "SS1 Maurines" becomes "SS1" with the description "Maurines" (a description it has
    already stays: it is the place, as the reader takes it). Read back the same; the code and the place each in its
    own field, so a place alone or a code with a space in it cannot be taken for the other."""
    n = next((c for c in folder if _local(c.tag) == "name"), None)
    code, _, rest = (n.text or "").strip().partition(" ") if n is not None else ("", "", "")
    if not code or not rest.strip():
        return
    n.text = code
    d = next((c for c in folder if _local(c.tag) == "description"), None)
    if d is None:
        d = ET.Element(_k("description"))
        folder.insert(list(folder).index(n) + 1, d)
    if not (d.text or "").strip():
        d.text = rest.strip()


def _set_place(folders: dict, entry: StageEntry, place: str, root: ET.Element) -> None:
    """A stage's place as its folder's description (or, for a stage that is a named line, the line's)."""
    holders = [folders[entry.line.folder]] if entry.alone else _line_placemarks(root, entry)[:1]
    for el in holders:
        d = next((c for c in el if _local(c.tag) == "description"), None)
        if d is None:
            d = ET.Element(_k("description"))
            name = next((i for i, c in enumerate(el) if _local(c.tag) == "name"), -1)
            el.insert(name + 1, d)
        d.text = place


def _rename(root: ET.Element, folders: dict, entry: StageEntry, new: str) -> None:
    """A stage's new name: its folder's name; or, for a stage that is a named line, the line's name and the stage
    code in front of its placemarks' names."""

    def set_name(el: ET.Element, text: str) -> None:
        n = next((c for c in el if _local(c.tag) == "name"), None)
        if n is None:
            n = ET.Element(_k("name"))
            el.insert(0, n)
        n.text = text

    if entry.alone:
        set_name(folders[entry.line.folder], new)
        return
    for pm in _line_placemarks(root, entry):
        set_name(pm, new)
    old, code = entry.code, stage_code(new)
    if old.casefold() == code.casefold():
        return
    for pm, _ in _placemarks(root):
        words = _name(pm).split()
        if _point_of(pm) is not None and len(words) > 1 and words[0].casefold() == old.casefold():
            set_name(pm, " ".join([code, *words[1:]]))


def _new_document(tf: TraceFile, edits: list[StageEdit]) -> ET.ElementTree:
    by_label = {e.label: e.marks for e in edits if e.marks is not None}
    lines = {e.label: e.coords for e in edits if e.coords is not None}
    colors = {e.label: e.color for e in edits if e.color is not None}
    root = ET.Element(_k("kml"))
    doc = ET.SubElement(root, _k("Document"))
    ET.SubElement(doc, _k("name")).text = tf.document or tf.path.stem
    names = {e.label: e.name for e in edits if e.name}
    places = {e.label: e.place for e in edits if e.place is not None}
    for ed in edits:
        if ed.new:
            doc.append(_stage_folder(ed))
    for entry in stage_entries(tf):
        folder = ET.SubElement(doc, _k("Folder"))
        ET.SubElement(folder, _k("name")).text = names.get(entry.label, entry.label)
        if places.get(entry.label, entry.place):
            ET.SubElement(folder, _k("description")).text = places.get(entry.label, entry.place)
        line = ET.SubElement(folder, _k("Placemark"))
        ET.SubElement(line, _k("name")).text = "route"
        if entry.label in colors:
            _set_line_color(line, colors[entry.label])
        ls = ET.SubElement(line, _k("LineString"))
        coords = lines.get(entry.label, entry.line.coords)
        ET.SubElement(ls, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in coords)
        marks = by_label.get(entry.label, pick_trace(tf, pick=entry.label).marks)
        for m in marks:
            words = m.name.split()
            plain = " ".join(words[1:]) if len(words) > 1 and words[0].casefold() == entry.code.casefold() else m.name
            folder.append(_placemark(plain, m.lon, m.lat))
    return ET.ElementTree(root)


def _doc_of(root: ET.Element) -> ET.Element | None:
    return root if _local(root.tag) == "Document" else next((c for c in root if _local(c.tag) == "Document"), None)


ATOM_NS = "http://www.w3.org/2005/Atom"


def _a(tag: str) -> str:
    return f"{{{ATOM_NS}}}{tag}"


def read_author(tf: TraceFile) -> dict:
    """The KML document's author: {name, email, url} (atom:author with atom:name / atom:email / atom:uri, and an
    atom:link href as the url when there is no atom:uri); {} when there is none or the file is not a KML. A
    project's: its project file's [author]."""
    if tf.format == "acrmg":
        return dict(tf.meta.get("author") or {})
    if tf.format not in ("kml", "kmz"):
        return {}
    doc = _doc_of(ET.fromstring(_kml_bytes(tf)))
    if doc is None:
        return {}
    out = {}
    author = next((c for c in doc if c.tag == _a("author")), None)
    if author is not None:
        for key, tag in (("name", "name"), ("email", "email"), ("url", "uri")):
            el = next((c for c in author if c.tag == _a(tag)), None)
            if el is not None and (el.text or "").strip():
                out[key] = el.text.strip()
    link = next((c for c in doc if c.tag == _a("link")), None)
    if "url" not in out and link is not None and link.get("href"):
        out["url"] = link.get("href").strip()
    return out


def _set_author(root: ET.Element, author: dict) -> None:
    """atom:author (name, and email / uri when given) and atom:link (the url) on the document, after its
    description."""
    doc = _doc_of(root)
    if doc is None:
        return
    for c in [c for c in doc if c.tag in (_a("author"), _a("link"))]:
        doc.remove(c)
    if not author.get("name"):
        return
    at = next((i + 1 for i, c in enumerate(doc) if _local(c.tag) in ("name", "description")), 0)
    el = ET.Element(_a("author"))
    for key, tag in (("name", "name"), ("email", "email"), ("url", "uri")):
        if author.get(key):
            ET.SubElement(el, _a(tag)).text = author[key]
    items = [el]
    if author.get("url"):
        items.append(ET.Element(_a("link"), {"href": author["url"]}))
    for i, item in enumerate(items):
        doc.insert(at + i, item)


def _set_document(root: ET.Element, name: str | None, description: str | None) -> None:
    """The KML document's name and description (the location's, see Session.edit_location)."""
    doc = _doc_of(root)
    if doc is None:
        return
    for tag, text, at in (("name", name, 0), ("description", description, 1)):
        if text is None:
            continue
        el = next((c for c in doc if _local(c.tag) == tag), None)
        if el is None:
            el = ET.Element(_k(tag))
            doc.insert(min(at, len(doc)), el)
        el.text = text


def document_description(tf: TraceFile) -> str:
    """The KML document's description (a project's: its project file's [project] description; empty for other
    formats)."""
    if tf.format == "acrmg":
        return str(tf.meta.get("description") or "")
    if tf.format not in ("kml", "kmz"):
        return ""
    doc = _doc_of(ET.fromstring(_kml_bytes(tf)))
    el = next((c for c in doc if _local(c.tag) == "description"), None) if doc is not None else None
    text = (el.text or "") if el is not None else ""
    return text.partition(STAGES_HEADING)[0].strip()  # without the stage list Export KML adds


# what may follow ExtendedData in a KML Document: its schemas and features
_AFTER_EXTENDED = {"Schema", "Folder", "Document", "Placemark", "NetworkLink", "GroundOverlay", "ScreenOverlay"}
_AFTER_EXTENDED |= {"PhotoOverlay", "Tour"}


def set_generator(root: ET.Element, ns: str = KML_NS) -> None:
    """The document's ExtendedData names the app that wrote the file (generator, generator_url; see
    manifest.tool_generator). Other Data entries are kept; Google Earth keeps them too, other readers ignore them."""
    from .manifest import tool_generator

    doc = _doc_of(root)
    if doc is None:
        return
    k = (lambda t: f"{{{ns}}}{t}") if ns else (lambda t: t)
    ext = next((c for c in doc if _local(c.tag) == "ExtendedData"), None)
    if ext is None:
        ext = ET.Element(k("ExtendedData"))
        at = next((i for i, c in enumerate(doc) if _local(c.tag) in _AFTER_EXTENDED), len(doc))
        doc.insert(at, ext)
    for key, value in tool_generator().items():
        data = next((c for c in ext if _local(c.tag) == "Data" and c.get("name") == key), None)
        if data is None:
            data = ET.SubElement(ext, k("Data"), {"name": key})
        val = next((c for c in data if _local(c.tag) == "value"), None)
        if val is None:
            val = ET.SubElement(data, k("value"))
        val.text = value


def _document(
    tf: TraceFile,
    edits: list[StageEdit],
    document: str | None = None,
    description: str | None = None,
    author: dict | None = None,
) -> bytes:
    known = {e.label for e in stage_entries(tf)}
    for ed in edits:
        if ed.label not in known and not ed.new:
            raise TraceError(f"no stage {ed.label!r} in {tf.path.name}")
    tree = _edited_document(tf, edits) if tf.format in ("kml", "kmz") else _new_document(tf, edits)
    if document or description is not None:
        _set_document(tree.getroot(), document, description)
    if author is not None:
        _set_author(tree.getroot(), author)
    set_generator(tree.getroot())
    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    return buf.getvalue()


@dataclass
class StageInfo:
    """What an exported stage says about itself: its timed length and its surfaces."""

    length_m: float  # start to finish (the whole line without them)
    timed: bool  # it has a start and a finish
    surfaces: list[tuple[str, float]]  # (surface name, metres), longest first; [] when not known
    auto_splits: list[tuple[float, float]] = field(
        default_factory=list
    )  # lon / lat: the build's own two, when it uses those


MARKERS = Path(__file__).with_name("markers")  # the icons, PNG (scripts/make_markers.py)
# a plain .kml holds no pictures: Google's own pins
_PIN = "http://maps.google.com/mapfiles/kml/paddle/{}.png"
_PINS = {"start": "grn-circle", "split": "ylw-circle", "finish": "red-circle", "stop": "red-square"}
LINE_COLOR = "#fbc02d"  # every exported stage line, whatever its colour in the app
LINE_WIDTH = 6  # px, of an exported stage line: seen among the roads with the map zoomed out
_TIMING_ORDER = ("start", "split", "finish", "stop")
# the line before the stage list in an exported document's description; what follows is not the user's own text
STAGES_HEADING = "Stages (ACR Map Generator):"


def _info_lines(info: StageInfo | None) -> list[str]:
    if info is None:
        return []
    out = [f"Length: {info.length_m / 1000:.2f} km" + (" (start to finish)" if info.timed else "")]
    total = sum(m for _, m in info.surfaces)
    if total > 0:
        parts = [f"{name} {m / 1000:.2f} km ({100 * m / total:.0f}%)" for name, m in info.surfaces]
        out.append("Surface: " + ", ".join(parts))
    return out


def _marker_style(icon: str, kmz: bool) -> ET.Element:
    """The shared style of one kind of marker: our icon (in the KMZ), or Google's pin."""
    style = ET.Element(_k("Style"), {"id": icon})
    st = ET.SubElement(style, _k("IconStyle"))
    ET.SubElement(st, _k("scale")).text = "0.8" if kmz else "1"
    href = f"icons/{icon}.png" if kmz else _PIN.format(_PINS[icon.rstrip("0123456789")])
    ET.SubElement(ET.SubElement(st, _k("Icon")), _k("href")).text = href
    units = {"xunits": "fraction", "yunits": "fraction"}
    ET.SubElement(st, _k("hotSpot"), {"x": "0.5", "y": "0.5" if kmz else "0"} | units)
    return style


def _describe(placemark: ET.Element, text: str) -> None:
    told = ET.Element(_k("description"))
    told.text = text
    placemark.insert(1, told)  # after its name


def location_kml(
    stages: list[StageEdit],
    out: str | Path,
    name: str,
    description: str = "",
    author: dict | None = None,
    infos: list[StageInfo] | None = None,
) -> Path:
    """A location's stages as one KML or KMZ (by `out`'s suffix) to look at and share (Export KML): one folder per
    stage, named by its code with its place as the description, holding its line (in orange) and its start,
    splits (the build's own where the stage has none), finish and stop, with the icons of rally stage maps in a KMZ. The
    line's and the start's description tells the place, length, surfaces and author (name, email and site).
    The document's description lists the stages. No surface placemarks and no side roads: imported again, the stages
    take both from OpenStreetMap."""
    out = Path(out)
    kmz = out.suffix.lower() == ".kmz"
    by = " ".join(x for x in ((author or {}).get(k) for k in ("name", "email", "url")) if x)
    root = ET.Element(_k("kml"))
    doc = ET.SubElement(root, _k("Document"))
    ET.SubElement(doc, _k("name")).text = name
    about = ET.SubElement(doc, _k("description"))
    used: list[str] = []
    folders, listed = [], []
    for st, info in zip(stages, infos or [None] * len(stages)):
        title = " ".join(x for x in (st.name or st.label, st.place) if x)
        lines = _info_lines(info)
        listed.append("\n".join([title, *lines]))
        folder = _stage_folder(replace(st, color=LINE_COLOR, marks=None, side_roads=None, side_zones=None))
        line = next(c for c in folder if _local(c.tag) == "Placemark")
        next(c for c in line if _local(c.tag) == "name").text = title
        next(c for c in line.iter() if _local(c.tag) == "width").text = str(LINE_WIDTH)
        # a placemark's description is HTML
        told = "<br>".join(html.escape(x) for x in [title, *lines, *([f"Author: {by}"] if by else [])])
        _describe(line, told)
        marks = [m for m in st.marks or [] if m.timing]
        if info and info.auto_splits:
            marks = [m for m in marks if m.timing != "split"]
            marks += [Mark("split", lon, lat, "split", None) for lon, lat in info.auto_splits]
        splits = 0
        for m in sorted(marks, key=lambda m: _TIMING_ORDER.index(m.timing)):
            icon = m.timing
            if icon == "split":
                splits += 1
                icon = f"split{min(splits, 9)}"
            if icon not in used:
                used.append(icon)
            pm = _placemark(m.timing.capitalize(), m.lon, m.lat)
            url = ET.Element(_k("styleUrl"))
            url.text = f"#{icon}"
            pm.insert(1, url)
            if m.timing == "start":
                _describe(pm, told)
            folder.append(pm)
        folders.append(folder)
    about.text = "\n\n".join(x for x in (description, "\n".join([STAGES_HEADING, *listed])) if x)
    if by:
        about.text += f"\n\nAuthor: {by}"
    for icon in used:
        doc.append(_marker_style(icon, kmz))
    for folder in folders:
        doc.append(folder)
    if by:
        _set_author(root, author)
    set_generator(root)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tmp = out.with_name(out.name + ".tmp")
    if kmz:
        buf = io.BytesIO()
        tree.write(buf, encoding="utf-8", xml_declaration=True)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("doc.kml", buf.getvalue())
            for icon in used:
                z.write(MARKERS / f"{icon}.png", f"icons/{icon}.png")
    else:
        tree.write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, out)
    return out


def save_kml(
    tf: TraceFile,
    edits: list[StageEdit],
    out: str | Path,
    document: str | None = None,  # a new document (location) name
    description: str | None = None,  # a new document (location) description
    author: dict | None = None,  # a new author: {name, email, url}
) -> Path:
    """Write the route file with the edited stages to `out`: a .kml, or a .kmz when the file is one (its other
    members, e.g. icons, are kept). Written to a temporary file first, then moved in place, so `out` may be the
    file itself."""
    out = Path(out)
    suffix = out.suffix.lower()
    if suffix not in (".kml", ".kmz") or (suffix == ".kmz" and tf.format != "kmz"):
        raise TraceError(
            f"{out.name}: the edited route file is written as .kml" + (" or .kmz" if tf.format == "kmz" else "")
        )
    doc = _document(tf, edits, document, description, author)
    tmp = out.with_name(out.name + ".tmp")
    if suffix == ".kml":
        tmp.write_bytes(doc)
    else:
        with zipfile.ZipFile(tf.path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
            member = _main_member(src)
            for info in src.infolist():
                dst.writestr(info, doc if info.filename == member.filename else src.read(info))
    os.replace(tmp, out)
    return out
