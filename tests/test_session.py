import json
import tomllib
from collections import defaultdict

import numpy as np
import pytest
from pyproj import Transformer

from acr_map_generator.core.stage import StageError
from acr_map_generator.core.surfaces import osm_paved
from acr_map_generator.process import route_import
from acr_map_generator.session import Session

X0, Y0 = 700000.0, 6400000.0  # Lambert-93, in France
TO_LL = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)


def _ll(x, y):
    lon, lat = TO_LL.transform(X0 + x, Y0 + y)
    return f"{lon:.7f},{lat:.7f}"


def _saved(res) -> dict:
    """The stage file after Save: the Terrain step's edits (its draft) put into it, then read."""
    from acr_map_generator.core import stage as stage_mod

    stage_mod.save_terrain(stage_mod.stage_id_of(res.stage_path))
    return tomllib.loads(res.stage_path.read_text(encoding="utf-8"))


def _files(tmp_path, surface_marks=()):
    """A 2 km road along y = 0: D 1 (secondary, tarmac) to x = 1000, then a track. One stage folder."""
    xs = np.arange(0, 2001, 50.0)
    roads = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:2154"}},
        "features": [
            {
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "LineString", "coordinates": [[X0 + x, Y0] for x in part]},
            }
            for props, part in (
                ({"highway": "secondary", "ref": "D 1"}, xs[xs <= 1000]),
                ({"highway": "track", "name": "Chemin"}, xs[xs >= 1000]),
            )
        ],
    }
    marks = [("start", 200), ("finish", 1800), ("stop", 1900), *surface_marks]
    placemarks = "".join(
        f"<Placemark><name>{n}</name><Point><coordinates>{_ll(x, 0)}</coordinates></Point></Placemark>"
        for n, x in marks
    )
    kml = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Testville</name>
<Folder><name>SS1 Test</name>
<Placemark><name>route</name><LineString><coordinates>{" ".join(_ll(x, 0) for x in np.arange(0, 2001, 100.0))}</coordinates></LineString></Placemark>
{placemarks}
</Folder></Document></kml>"""
    (tmp_path / "roads.geojson").write_text(json.dumps(roads), encoding="utf-8")
    (tmp_path / "test.kml").write_text(kml, encoding="utf-8")
    return tmp_path / "test.kml", tmp_path / "roads.geojson"


def test_osm_paved():
    assert osm_paved({"highway": "secondary"}) == (True, "highway=secondary")
    assert osm_paved({"highway": "track"}) == (False, "highway=track")
    assert osm_paved({"highway": "track", "tracktype": "grade1"})[0] is True
    assert osm_paved({"highway": "unclassified", "surface": "gravel"}) == (False, "surface=gravel")
    assert osm_paved({"highway": "track", "surface": "asphalt"}) == (True, "surface=asphalt")
    assert osm_paved({}) == (None, "no OSM road")


def test_surfaces_from_osm_without_placemarks(tmp_path):
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    assert [(st.label, st.stage_id, st.marks) for st in s.stages] == [("SS1 Test", "testville_ss1", 3)]
    p = s.preview("SS1 Test")
    assert p["errors"] == [] and p["surfaces"]["source"] == "OSM"
    assert p["surfaces"]["start"] == "TarmacSmooth"
    (change,) = p["surfaces"]["changes"]
    assert change["surface"] == "GravelHard" and abs(change["km"] - 1.0) < 0.01 and "highway=track" in change["note"]
    assert s.preview("SS1 Test", gravel="GravelFine")["surfaces"]["changes"][0]["surface"] == "GravelFine"
    assert [m["timing"] for m in p["marks"]] == ["start", "finish", "stop"]
    assert {seg["style"] for seg in p["segments"]} == {"runup", "TarmacSmooth", "GravelHard", "runout"}


def test_placemarks_decide_and_osm_differences_are_reported(tmp_path):
    kml, roads = _files(tmp_path, surface_marks=[("GravelFine", 0)])
    p = Session(kml, roads_file=roads).preview("testville_ss1")
    assert p["surfaces"]["source"] == "placemarks" and p["surfaces"]["start"] == "GravelFine"
    assert p["surfaces"]["changes"] == []
    assert p["osm_surfaces"]["start"] == "TarmacSmooth"  # still there to compare
    (w,) = [w for w in p["warnings"] if "placemarks say GravelFine, OSM says tarmac" in w["text"]]
    assert w["from_km"] < 0.1 and abs(w["to_km"] - 1.0) < 0.02  # the stretch: the tarmac road, 0-1 km


def test_a_new_stage_file_takes_the_routes_crs(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    monkeypatch.setattr(
        route_import, "default_crs", lambda lon, lat, country=None: "EPSG:32631"
    )  # UTM 31N, not the template's
    to_utm = Transformer.from_crs("EPSG:2154", "EPSG:32631", always_xy=True)
    gj = json.loads(roads.read_text(encoding="utf-8"))  # the roads in the stage's CRS
    gj["crs"]["properties"]["name"] = "EPSG:32631"
    for f in gj["features"]:
        f["geometry"]["coordinates"] = [list(to_utm.transform(x, y)) for x, y in f["geometry"]["coordinates"]]
    roads.write_text(json.dumps(gj), encoding="utf-8")
    res = Session(kml, roads_file=roads).write("SS1 Test")
    assert tomllib.loads(res.stage_path.read_text(encoding="utf-8"))["terrain"]["crs"] == "EPSG:32631"


def test_write_stage_file(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    res = Session(kml, roads_file=roads).write("SS1 Test")
    folder = tmp_path / "projects" / "testville"  # the project: the route file's name
    assert res.stage_path == folder / "ss1" / "ss1.toml"  # stage id testville_ss1
    raw = tomllib.loads((folder / "ss1" / "ss1.toml").read_text(encoding="utf-8"))
    project = tomllib.loads((folder / "testville.acrmg").read_text(encoding="utf-8"))
    loc = project["location"]
    assert project["schema"] == "acrmg/project" and "app_version" in project
    assert "location" not in raw and loc["name"] == "Testville" and loc["id"] == "testville"
    assert res.written and raw["stage"]["title"] == "SS1 Test"
    assert raw["route"]["surface"] == "TarmacSmooth" and raw["route"]["roads"] == ["D 1"]
    assert [c["surface"] for c in raw["route"]["surfaces"]] == ["GravelHard"]
    assert set(raw["timing"]) == {"start", "finish", "stop"}


def test_unknown_stage(tmp_path):
    kml, roads = _files(tmp_path)
    with pytest.raises(KeyError):
        Session(kml, roads_file=roads).stage("SS9")


def test_edit_marks_and_save_kml(tmp_path):
    from acr_map_generator.core.trace import TraceError, pick_trace, read_trace

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    before = s.preview("SS1 Test")
    assert [m["timing"] for m in before["marks"]] == ["start", "finish", "stop"]

    o = s.outline("SS1 Test")
    marks = [{"name": m["name"], "lon": m["lon"], "lat": m["lat"]} for m in o["marks"]]
    lon, lat = (float(v) for v in _ll(600, 0).split(","))
    marks.append({"name": "GravelFine", "lon": lon, "lat": lat})  # a surface change at 600 m
    s.set_marks("SS1 Test", marks)
    assert s.outline("SS1 Test")["edited"] and s.edited == ["SS1 Test"]
    p = s.preview("SS1 Test")
    assert p["surfaces"]["source"] == "placemarks"
    assert [c["surface"] for c in p["surfaces"]["changes"]] == ["GravelFine"]

    with pytest.raises(TraceError):
        s.set_marks("SS1 Test", [{"name": "tarmac", "lon": lon, "lat": lat}])

    out = s.save_kml(tmp_path / "edited.kml")
    tf = read_trace(out)
    assert tf.document == "Testville"  # the rest of the document is kept
    again = pick_trace(tf, pick="SS1 Test")
    assert sorted(m.name for m in again.marks) == ["GravelFine", "finish", "start", "stop"]
    assert len(again.coords) == 21  # the line is untouched


def test_edit_line_and_save_kml(tmp_path):
    from acr_map_generator.core.trace import pick_trace, read_trace

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    line = [[float(v) for v in _ll(x, 0).split(",")] for x in np.arange(0, 2001, 250.0)]  # 9 points, same road
    line.insert(5, [float(v) for v in _ll(1100, 0).split(",")])  # a point added between 1000 and 1250 m
    s.set_line("SS1 Test", line)
    o = s.outline("SS1 Test")
    assert o["edited"] and len(o["trace"]) == 10 and abs(o["length_km"] - 2.0) < 0.01
    assert s.preview("SS1 Test")["errors"] == []  # matched again from the new line

    tf = read_trace(s.save_kml(tmp_path / "line.kml"))
    assert len(pick_trace(tf, pick="SS1 Test").coords) == 10
    assert len(pick_trace(tf, pick="SS1 Test").marks) == 3  # placemarks untouched


def test_save_writes_the_apps_copy_and_leaves_the_route_file(tmp_path):
    import zipfile

    from acr_map_generator.core.trace import pick_trace, read_trace

    kml, roads = _files(tmp_path)
    original = kml.read_bytes()
    s = Session(kml, roads_file=roads)
    o = s.outline("SS1 Test")
    s.set_marks("SS1 Test", [{"name": m["name"], "lon": m["lon"], "lat": m["lat"]} for m in o["marks"][:2]])  # no stop
    project = tmp_path / "projects" / "testville"
    copy = project / "testville.acrmg"  # the project
    assert s.save() == copy
    assert kml.read_bytes() == original  # the route file opened is only read
    assert s.edited == [] and s.trace_file == copy  # saved: the session works on the project, edits cleared
    assert [m.timing for m in pick_trace(read_trace(copy), pick="SS1 Test").marks] == ["start", "finish"]
    route = json.loads((project / "ss1" / "ss1.route.geojson").read_text(encoding="utf-8"))
    assert route["properties"]["schema"] == "acrmg/route" and route["properties"]["code"] == "SS1"
    assert [f["properties"]["role"] for f in route["features"]] == ["route", "mark", "mark"]
    assert s.save_path == copy  # saved again: into the project itself
    s.set_marks("SS1 Test", [{"name": m["name"], "lon": m["lon"], "lat": m["lat"]} for m in o["marks"][:1]])
    s.save()
    assert [m.timing for m in pick_trace(read_trace(copy), pick="SS1 Test").marks] == ["start"]
    assert not list(project.glob("*.kml"))  # no route file of its own any more

    # a KMZ is read the same
    kmz = tmp_path / "test.kmz"
    with zipfile.ZipFile(kmz, "w") as z:
        z.writestr("doc.kml", original)
        z.writestr("files/icon.png", b"png")
    s = Session(kmz, roads_file=roads)
    s.set_marks("SS1 Test", [{"name": "start", "lon": o["marks"][0]["lon"], "lat": o["marks"][0]["lat"]}])
    assert s.save() == copy
    assert [m.timing for m in pick_trace(read_trace(copy), pick="SS1 Test").marks] == ["start"]


def test_a_renamed_location_moves_with_its_stages_and_data(tmp_path, monkeypatch):
    import json

    from acr_map_generator.core import stage as stage_mod

    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")  # testville/ss1/ss1.toml, stage id testville_ss1
    s.save()
    old = tmp_path / "projects" / "testville"
    (old / "ss1" / "build").mkdir(parents=True)  # its build, as a build leaves it
    (old / "ss1" / "ss1.pacenotes.json").write_text(json.dumps({"schema": "acrmg/pacenotes", "stage": "testville_ss1"}))
    (old / "ss1" / "stage_ir" / "testville_ss1").mkdir(parents=True)  # its Stage IR

    s.edit_location("Lozère 2026")
    assert s.pending_move == ("testville", "lozere_2026")
    with pytest.raises(stage_mod.StageError):
        s.write("SS1 Test")  # not before the move: it would start a second location
    s.move_location()
    new = tmp_path / "projects" / "lozere_2026"
    assert not old.exists() and (new / "ss1" / "ss1.toml").is_file() and (new / "ss1" / "build").is_dir()
    assert (new / "lozere_2026.acrmg").is_file() and not (new / "testville.acrmg").exists()
    st = stage_mod.load_stage("lozere_2026_ss1")
    assert st.config.location.id == "lozere_2026" and st.config.location.name == "Lozère 2026"
    assert st.config.export.stage_ir.id == "lozere_2026_ss1"  # the Stage IR id followed the stage id
    assert json.loads((new / "ss1" / "ss1.pacenotes.json").read_text())["stage"] == "lozere_2026_ss1"
    assert (new / "ss1" / "stage_ir" / "lozere_2026_ss1").is_dir()  # the Stage IR folder follows its id
    assert s.save() == new / "lozere_2026.acrmg" and s.trace_file == new / "lozere_2026.acrmg"
    assert (new / "ss1" / "ss1.route.geojson").is_file() and s.pending_move is None


def test_a_repeated_surface_is_left_out_quietly(tmp_path):
    kml, roads = _files(tmp_path, surface_marks=[("GravelFine", 0), ("GravelHard", 500), ("GravelHard", 530)])
    p = Session(kml, roads_file=roads).preview("SS1 Test")
    assert [c["surface"] for c in p["surfaces"]["changes"]] == ["GravelHard"]  # one change, the repeat left out
    assert not any("repeats" in w["text"] or "surface stretch" in w["text"] for w in p["warnings"])


def test_line_colour_read_and_saved(tmp_path):
    from acr_map_generator.core.kml_edit import line_colors
    from acr_map_generator.core.trace import read_trace

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    assert s.outline("SS1 Test")["color"] is None  # no style in the file
    s.set_color("SS1 Test", "#FBC02D")
    assert s.outline("SS1 Test")["color"] == "#fbc02d" and s.edited == ["SS1 Test"]
    s.save()
    assert line_colors(read_trace(s.trace_file)) == {"SS1": "#fbc02d"}  # in the stage's route file


def test_rename_a_stage(tmp_path):
    from acr_map_generator.core.trace import TraceError, pick_trace, read_trace, stage_entries, stage_labels

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.rename("SS1 Test", "SS3 Test")
    o = s.outline("SS1 Test")  # the label stays the file's until saved
    assert o["name"] == "SS3 Test" and o["stage_id"] == "testville_ss3" and o["edited"]
    assert "SS3 Test" in s.stage_text("SS1 Test")  # [stage] title / [source] use the new name
    s.save()
    tf = read_trace(s.trace_file)
    assert (
        stage_labels(tf) == ["SS3"] and len(pick_trace(tf, pick="SS3 Test").marks) == 3
    )  # saved as "SS3", place "Test"
    assert [e.place for e in stage_entries(tf)] == ["Test"]

    # a stage that is a named line: its line and its placemarks' stage code change
    pts = "".join(
        f"<Placemark><name>SS1 {n}</name><Point><coordinates>{_ll(x, 0)}</coordinates></Point></Placemark>"
        for n, x in (("start", 200), ("finish", 1800))
    )
    line = " ".join(_ll(x, 0) for x in np.arange(0, 2001, 100.0))
    named = tmp_path / "named.kml"
    named.write_text(
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>Testville</name>'
        f"<Placemark><name>SS1 Somewhere</name><LineString><coordinates>{line}</coordinates></LineString></Placemark>"
        f"{pts}</Document></kml>",
        encoding="utf-8",
    )
    s = Session(named, roads_file=roads)
    with pytest.raises(TraceError):
        s.rename("SS1 Somewhere", "  ")
    s.rename("SS1 Somewhere", "SS4 Somewhere")
    s.save()
    tf = read_trace(s.trace_file)
    assert stage_labels(tf) == ["SS4"] and [e.place for e in stage_entries(tf)] == ["Somewhere"]  # a folder now
    assert sorted(m.name for m in pick_trace(tf, pick="SS4").marks) == ["finish", "start"]


def test_add_a_new_stage_and_save(tmp_path):
    from acr_map_generator.core.trace import TraceError, pick_trace, read_trace, stage_entries, stage_labels

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    line = [[float(v) for v in _ll(x, 0).split(",")] for x in np.arange(0, 2001, 200.0)]
    with pytest.raises(TraceError):
        s.add_stage("SS1 Test", line)  # the name is taken
    label = s.add_stage("SS2 Return", line)
    assert [st.stage_id for st in s.stages] == ["testville_ss1", "testville_ss2"]
    o = s.outline(label)
    assert o["new"] and o["in_folder"] and o["marks"] == [] and o["edited"]
    pts = {n: [float(v) for v in _ll(x, 0).split(",")] for n, x in (("start", 300), ("finish", 1700))}
    s.set_marks(label, [{"name": n, "lon": lon, "lat": lat} for n, (lon, lat) in pts.items()])
    p = s.preview(label)
    assert p["errors"] == [] and [m["timing"] for m in p["marks"]] == ["start", "finish"]

    s.save()
    tf = read_trace(s.trace_file)
    assert stage_labels(tf) == ["SS1", "SS2"]  # saved as code + place (the folder description)
    assert [e.place for e in stage_entries(tf)] == ["Test", "Return"]
    assert sorted(m.name for m in pick_trace(tf, pick="SS2 Return").marks) == ["finish", "start"]
    assert len(pick_trace(tf, pick="SS1 Test").marks) == 3  # the other stage untouched

    s.add_stage("SS3 Gone", line)
    s.remove_stage("SS3 Gone")
    assert [st.label for st in s.stages] == ["SS1", "SS2"] and s.edited == []  # the folders as saved


def test_without_a_start_placemark_the_start_surface_is_osms(tmp_path):
    kml, roads = _files(tmp_path, surface_marks=[("GravelFine", 1500)])  # only a change, on the track
    p = Session(kml, roads_file=roads).preview("SS1 Test")
    sp = p["surfaces"]
    assert sp["source"] == "placemarks" and sp["start"] == "TarmacSmooth" and "OSM" in sp["start_note"]
    assert [c["surface"] for c in sp["changes"]] == ["GravelFine"]


def test_rename_the_location(tmp_path):
    from acr_map_generator.core.trace import read_trace

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.edit_location("Lozère", "Roads of the Margeride, between Saint-Chély and the Truyère.")
    assert s.location["name"] == "Lozère" and s.location["id"] == "lozere" and s.location_edited
    assert [st.stage_id for st in s.stages] == ["lozere_ss1"]
    s.save()
    assert read_trace(s.trace_file).document == "Lozère" and not s.location_edited and s.location["id"] == "lozere"
    assert s.location_description == "Roads of the Margeride, between Saint-Chély and the Truyère."


def test_stage_place_is_the_folder_description(tmp_path):
    from acr_map_generator.core.trace import pick_trace, read_trace, stage_entries

    kml, roads = _files(tmp_path)
    text = kml.read_text(encoding="utf-8").replace(
        "<Folder><name>SS1 Test</name>", "<Folder><name>SS1</name><description>Testplace</description>"
    )
    kml.write_text(text, encoding="utf-8")
    tf = read_trace(kml)
    (e,) = stage_entries(tf)
    assert (e.label, e.code, e.place) == ("SS1", "SS1", "Testplace")
    assert pick_trace(tf, pick="SS1").place == "Testplace"

    s = Session(kml, roads_file=roads)
    assert s.outline("SS1")["place"] == "Testplace"
    t = s.stage_text("SS1")
    assert 'name = "Testplace"' in t and 'title = "SS1 Testplace"' in t

    s.set_place("SS1", "Elsewhere")
    assert s.outline("SS1")["place"] == "Elsewhere" and s.edited == ["SS1"]
    s.save()
    assert stage_entries(read_trace(s.trace_file))[0].place == "Elsewhere"


def test_author_in_the_kml_and_the_stage_file(tmp_path):
    from acr_map_generator.core.kml_edit import read_author
    from acr_map_generator.core.trace import TraceError, read_trace

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    assert s.author == {}
    with pytest.raises(TraceError):
        s.edit_author("", "a@b.c")  # an email without a name
    s.edit_author("Rally Mapper")  # email and website are optional
    assert s.author == {"name": "Rally Mapper"} and s.location_edited
    assert 'author = "Rally Mapper"' in s.stage_text("SS1 Test") and "author_email" not in s.stage_text("SS1 Test")
    s.edit_author("Rally Mapper", "mapper@example.org", "https://example.org/rally")
    s.save()
    assert read_author(read_trace(s.trace_file)) == {
        "name": "Rally Mapper",
        "email": "mapper@example.org",
        "url": "https://example.org/rally",
    }
    t = s.stage_text("SS1 Test")  # read back from the file
    assert 'author_email = "mapper@example.org"' in t and 'author_url = "https://example.org/rally"' in t
    tomllib.loads(t)


def test_line_in_a_route_folder_is_edited_and_side_roads_stay(tmp_path):
    from acr_map_generator.core.trace import pick_trace, read_trace

    kml, roads = _files(tmp_path)
    text = kml.read_text(encoding="utf-8")
    side = f"<Placemark><name>Chemin</name><LineString><coordinates>{_ll(1000, 0)} {_ll(1000, 30)}</coordinates></LineString></Placemark>"
    text = text.replace("<Placemark><name>route</name>", "<Folder><name>route</name><Placemark><name>route</name>", 1)
    text = text.replace(
        "</LineString></Placemark>\n",
        f"</LineString></Placemark></Folder>\n<Folder><name>sideRoads</name>{side}</Folder>\n",
        1,
    )
    kml.write_text(text, encoding="utf-8")
    s = Session(kml, roads_file=roads)
    assert [st.label for st in s.stages] == ["SS1 Test"]
    line = [[float(v) for v in _ll(x, 0).split(",")] for x in np.arange(0, 2001, 250.0)]
    s.set_line("SS1 Test", line)
    t = pick_trace(read_trace(s.save_kml(tmp_path / "out.kml")), pick="SS1 Test")
    assert len(t.coords) == 9  # the route folder's line was the one replaced
    assert [sr.name for sr in t.side_roads] == ["Chemin"]  # and the side road is still there


def test_side_roads_filled_from_osm_then_saved_into_a_sideroads_folder(tmp_path):
    from acr_map_generator.core.trace import pick_trace, read_trace

    kml, roads = _files(tmp_path)
    fc = json.loads(roads.read_text(encoding="utf-8"))
    fc["features"] += [
        {
            "type": "Feature",
            "properties": {"highway": "unclassified", "name": "Chemin du Col"},
            "geometry": {"type": "LineString", "coordinates": [[X0 + 500, Y0], [X0 + 500, Y0 + 60]]},
        },
        {
            "type": "Feature",
            "properties": {"highway": "path"},
            "geometry": {"type": "LineString", "coordinates": [[X0 + 700, Y0], [X0 + 700, Y0 - 50]]},
        },
    ]
    # (D 1 has a node every 50 m, so both side roads start on a route node)
    roads.write_text(json.dumps(fc), encoding="utf-8")
    s = Session(kml, roads_file=roads)
    assert s.outline("SS1 Test")["side_roads"] is None  # not known before the roads are matched
    p = s.preview("SS1 Test")
    sr = p["side_roads"]
    assert sr["source"] == "osm" and [r["name"] for r in sr["roads"]] == ["Chemin du Col"]  # the path is left out
    assert sr["roads"][0]["surface"] == "TarmacSmooth"  # an unclassified road with no surface tag: paved
    assert "SS1 Test" in s.edited  # filled in: an edit to save

    text = s.stage_text("SS1 Test")
    j = tomllib.loads(text)["junctions"]
    assert j["from_file"] is True  # the stage file gets them before any save
    assert j["side_roads"][0]["name"] == "Chemin du Col" and j["side_roads"][0]["surface"] == "TarmacSmooth"

    t = pick_trace(read_trace(s.save_kml(tmp_path / "out.kml")), pick="SS1 Test")
    assert [r.name for r in t.side_roads] == ["Chemin du Col TarmacSmooth"]  # the surface as the name's last word
    assert abs(t.side_roads[0].length_m - 40.0) < 0.5  # the first 40 m
    road = p["side_roads"]["roads"][0]
    s.set_side_roads("SS1 Test", [{**road, "surface": "gravelfine"}])  # surface changed in the app
    assert s.preview("SS1 Test")["side_roads"]["roads"][0]["surface"] == "GravelFine"
    s.set_side_roads("SS1 Test", [])  # all removed: an empty folder, no side roads
    t = pick_trace(read_trace(s.save_kml(tmp_path / "none.kml")), pick="SS1 Test")
    assert t.side_roads == []


def test_a_new_stage_removed_leaves_nothing_for_another_of_its_name(tmp_path):
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    line = [[float(v) for v in _ll(x, 0).split(",")] for x in (0, 500, 1000)]
    s.add_stage("SS9", line)
    s.set_side_roads("SS9", [{"name": "Side", "surface": None, "coords": line[:2]}])
    s.set_road_edges("SS9", [{"side": "left", "coords": line, "vertices": line}])
    s.remove_stage("SS9")
    assert s.edited == []
    s.add_stage("SS9", line)
    assert s.outline("SS9")["side_roads"] is None and s.road_edges("SS9") is None


def test_side_road_zones_and_lengths(tmp_path):
    from acr_map_generator.core.trace import pick_trace, read_trace

    kml, roads = _files(tmp_path)
    fc = json.loads(roads.read_text(encoding="utf-8"))
    fc["features"].append(
        {
            "type": "Feature",
            "properties": {"highway": "unclassified", "name": "Chemin du Col"},
            "geometry": {
                "type": "LineString",
                "coordinates": [[X0 + 500, Y0], [X0 + 500, Y0 + 30], [X0 + 500, Y0 + 90]],
            },
        }
    )
    roads.write_text(json.dumps(fc), encoding="utf-8")
    s = Session(kml, roads_file=roads)

    def lengths():
        return [
            round(sum(distance(a, b) for a, b in zip(r["coords"], r["coords"][1:])))
            for r in s.preview("SS1 Test")["side_roads"]["roads"]
        ]

    def distance(a, b):
        from acr_map_generator.core.trace import distance_m

        return distance_m(tuple(a), tuple(b))

    assert lengths() == [40]
    ring = [[float(v) for v in _ll(x, y).split(",")] for x, y in ((450, -50), (550, -50), (550, 50), (450, 50))]
    s.set_side_zones("SS1 Test", [{"length_m": 75, "coords": ring}])
    assert lengths() == [75]  # traced again along OSM to the zone's length
    s.set_side_road_length("SS1 Test", 0, 20)
    assert lengths() == [20]  # one road set by hand

    t = pick_trace(read_trace(s.save_kml(tmp_path / "zones.kml")), pick="SS1 Test")
    assert [z.length_m for z in t.side_zones] == [75.0] and len(t.side_zones[0].coords) == 4  # a polygon "75 m"
    assert round(t.side_roads[0].length_m) == 20


@pytest.mark.parametrize("project", [True, False])
def test_saved_side_road_zones_stay_when_a_side_road_is_edited(tmp_path, project):
    """In a project's route files and in a KML."""
    from acr_map_generator.core.trace import pick_trace, read_trace

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.preview("SS1 Test")
    ring = [[float(v) for v in _ll(x, y).split(",")] for x, y in ((450, -50), (550, -50), (550, 50), (450, 50))]
    s.set_side_zones("SS1 Test", [{"length_m": 75, "coords": ring}])
    first = s.save() if project else s.save_kml(tmp_path / "zones.kml")

    def zones(file):
        tf = read_trace(file)
        return [z.length_m for z in pick_trace(tf).side_zones]

    assert zones(first) == [75.0]
    label = s.stages[0].label
    road = {"name": "By hand", "surface": None, "coords": ring[:2]}
    s.set_side_roads(label, [road])
    assert zones(s.save() if project else s.save_kml(tmp_path / "again.kml")) == [75.0]
    s.restore_side_roads(label, [road], [])  # Ctrl+Z of drawing the zone: none again
    assert zones(s.save() if project else s.save_kml(tmp_path / "none.kml")) == []


def test_missing_side_road_branches_are_added_from_osm(tmp_path):
    kml, roads = _files(tmp_path)
    fc = json.loads(roads.read_text(encoding="utf-8"))
    for coords, name in (
        ([[X0 + 500, Y0], [X0 + 500, Y0 + 15]], "Trunk"),  # a side road that forks 15 m in
        ([[X0 + 500, Y0 + 15], [X0 + 470, Y0 + 45]], "West"),
        ([[X0 + 500, Y0 + 15], [X0 + 530, Y0 + 45]], "East"),
    ):
        fc["features"].append(
            {
                "type": "Feature",
                "properties": {"highway": "unclassified", "name": name},
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        )
    roads.write_text(json.dumps(fc), encoding="utf-8")
    s = Session(kml, roads_file=roads)
    sr = s.preview("SS1 Test")["side_roads"]["roads"]
    assert sorted(r["name"] for r in sr) == ["East", "Trunk", "West"]  # cut at the fork: each piece its own road
    s.set_side_roads("SS1 Test", [r for r in sr if r["name"] == "West"])  # a list missing the rest
    assert s.add_missing_side_roads("SS1 Test") == 2
    assert sorted(r["name"] for r in s.preview("SS1 Test")["side_roads"]["roads"]) == ["East", "Trunk", "West"]
    assert s.add_missing_side_roads("SS1 Test") == 0  # nothing more


def test_lengthening_a_side_road_follows_every_branch(tmp_path):
    from acr_map_generator.core.trace import distance_m

    kml, roads = _files(tmp_path)
    fc = json.loads(roads.read_text(encoding="utf-8"))
    for coords, name in (
        ([[X0 + 500, Y0], [X0 + 500, Y0 + 20]], "Rue"),  # forks 20 m in: a short spur left, the road straight on
        ([[X0 + 500, Y0 + 20], [X0 + 485, Y0 + 30]], "Impasse"),
        ([[X0 + 500, Y0 + 20], [X0 + 500, Y0 + 300]], "Chemin"),
    ):
        fc["features"].append(
            {
                "type": "Feature",
                "properties": {"highway": "unclassified", "name": name},
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        )
    roads.write_text(json.dumps(fc), encoding="utf-8")
    s = Session(kml, roads_file=roads)
    pieces = {r["name"]: r for r in s.preview("SS1 Test")["side_roads"]["roads"]}
    assert set(pieces) == {"Rue", "Impasse", "Chemin"}  # cut at the fork: Rue to it, then each branch from it

    def got():
        return {
            r["name"]: (
                round(sum(distance_m(tuple(p), tuple(q)) for p, q in zip(r["coords"], r["coords"][1:]))),
                r["surface"],
            )
            for r in s.preview("SS1 Test")["side_roads"]["roads"]
        }

    # a list missing Chemin, the spur set to gravel by hand. Rue's length is the reach from its start: 60 m takes its
    # branches (back from OSM) 40 m on past the fork; the spur keeps its surface, on its piece only
    s.set_side_roads("SS1 Test", [pieces["Rue"], {**pieces["Impasse"], "surface": "GravelFine"}])
    s.set_side_road_length("SS1 Test", 0, 60)
    assert got() == {"Rue": (20, "TarmacSmooth"), "Impasse": (18, "GravelFine"), "Chemin": (40, "TarmacSmooth")}
    # one branch lengthened: that piece only (its own length), the spur and its surface untouched
    k = next(i for i, r in enumerate(s.preview("SS1 Test")["side_roads"]["roads"]) if r["name"] == "Chemin")
    s.set_side_road_length("SS1 Test", k, 120)
    assert got() == {"Rue": (20, "TarmacSmooth"), "Impasse": (18, "GravelFine"), "Chemin": (120, "TarmacSmooth")}


def test_a_side_road_that_starts_on_a_side_road_is_saved(tmp_path):
    """#748: only those within 30 m of the stage's line came back from the file, and the next Save left the rest out."""
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    x, y = s.preview("SS1 Test")["route"][5][:2]
    m = 1 / 110_540

    def road(name, *points):
        return {"name": name, "surface": "", "coords": [[x + dx * m, y + dy * m] for dx, dy in points]}

    drawn = [
        road("Third", (60, 160), (60, 82)),  # drawn towards the second, and before it in the list
        road("First", (0, 0), (0, 100)),
        road("Second", (0, 80), (100, 80)),
        road("Far", (300, 400), (300, 500)),  # on nothing: the build leaves it out too
    ]
    s.set_side_roads("SS1 Test", drawn)
    for _ in range(2):  # saved, read, saved again
        s.save()
        assert [r["name"] for r in s.preview("SS1 Test")["side_roads"]["roads"]] == ["Third", "First", "Second"]


def test_the_apps_copy_of_a_route_file():
    from pathlib import Path

    from acr_map_generator.session import work_path

    assert work_path(Path("d/La Fauge.kml")) == Path("d/La Fauge.acrmg.kml")
    assert work_path(Path("d/La Fauge.acrmg.kml")) == Path("d/La Fauge.acrmg.kml")  # already the app's
    assert work_path(Path("d/route.gpx")) == Path("d/route.acrmg.kml")
    assert work_path(Path("d/route.kmz"), kmz=True) == Path("d/route.acrmg.kmz")
    assert work_path(Path("d/route.acrmg.kmz"), kmz=True) == Path("d/route.acrmg.kmz")


def test_opening_the_route_file_again_opens_the_saved_one(tmp_path):
    from acr_map_generator.gui.api import Api

    kml, roads = _files(tmp_path)
    assert Api().open_file(str(kml))["saved"] is False  # not saved as the project's yet: Save is offered
    s = Session(kml, roads_file=roads)
    o = s.outline("SS1 Test")
    s.set_marks("SS1 Test", [{"name": m["name"], "lon": m["lon"], "lat": m["lat"]} for m in o["marks"][:2]])
    saved = s.save()
    api = Api()
    info = api.open_file(str(kml))  # the route file as first opened, from where it is
    assert info["file"] == str(saved) and info["opened_instead_of"] == kml.name  # the edits saved before
    assert info["saved"]  # the project's own route file: nothing to save until an edit
    info = api.open_file(str(saved))
    assert info["file"] == str(saved) and "opened_instead_of" not in info


def test_the_route_file_opening_the_saved_project_says_its_caches_moved(tmp_path):
    """#266: opening the route file makes a session for it first, which moves an older project's caches, then opens
    the project's saved copy instead: the notice comes with that one."""
    from acr_map_generator.gui.api import Api

    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    o = s.outline("SS1 Test")
    s.set_marks("SS1 Test", [{"name": m["name"], "lon": m["lon"], "lat": m["lat"]} for m in o["marks"][:2]])
    saved = s.save()
    (saved.parent / "_lidar").mkdir()  # as an app before 0.8.0 left it
    info = Api().open_file(str(kml))
    assert info["opened_instead_of"] == kml.name and "_lidar/" in info["notice"]
    assert not (saved.parent / "_lidar").exists()


def test_the_locations_author_follows_the_route_files(tmp_path, monkeypatch):
    from acr_map_generator.core import stage as stage_mod

    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.edit_author("Rally Mapper", "", "https://example.org/rally")
    s.write("SS1 Test")  # a new location: the project file with the author
    folder = tmp_path / "projects" / "testville"
    assert stage_mod.read_location_author(folder) == {"name": "Rally Mapper", "url": "https://example.org/rally"}
    assert 'author = "Rally Mapper"' in (folder / "ss1" / "ss1.toml").read_text(encoding="utf-8")  # the stage file too
    s.edit_author("Rally Mapper", "mapper@example.org", "https://example.org/rally")
    s.save()  # Save carries the route file's author into the project file
    assert stage_mod.read_location_author(folder)["email"] == "mapper@example.org"
    raw = tomllib.loads((folder / "testville.acrmg").read_text(encoding="utf-8"))
    assert raw["location"]["id"] == "testville" and raw["author"]["name"] == "Rally Mapper"


def test_a_renamed_stage_moves_with_its_files_and_data(tmp_path, monkeypatch):
    import json

    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.gui.api import Api

    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")  # testville/ss1/ss1.toml, stage id testville_ss1
    s.save()
    project = tmp_path / "projects" / "testville"
    folder = project / "ss1"
    (folder / "ss1.pacenotes.json").write_text(json.dumps({"schema": "acrmg/pacenotes", "stage": "testville_ss1"}))
    (folder / "ss1.art.png").write_bytes(b"png")
    (folder / "build").mkdir(parents=True)
    (folder / "stage_ir" / "testville_ss1").mkdir(parents=True)

    s.rename("SS1 Test", "SS4 Test")
    assert s.planned_moves() == {"from": "testville", "to": "testville", "stages": [["testville_ss1", "testville_ss4"]]}
    with pytest.raises(stage_mod.StageError):
        s.write("SS4 Test")  # not before the move: it would start a second stage
    api = Api()
    api._session = s
    assert api.save()["confirm_move"]["stages"] == [["testville_ss1", "testville_ss4"]]  # asked first
    api.save(False, True)
    assert not folder.exists()
    folder = project / "ss4"
    assert (folder / "ss4.toml").is_file() and (folder / "ss4.art.png").is_file() and (folder / "build").is_dir()
    assert json.loads((folder / "ss4.pacenotes.json").read_text())["stage"] == "testville_ss4"
    assert (folder / "stage_ir" / "testville_ss4").is_dir()
    st = stage_mod.load_stage("testville_ss4")
    assert st.config.export.stage_ir.id == "testville_ss4" and s.planned_moves() is None
    s.write("SS4 Test")  # the stage file written again: its names follow the new one
    st = stage_mod.load_stage("testville_ss4")
    assert st.config.event.code == "SS4" and st.config.stage.title == "SS4 Test"


def test_a_stages_picture_not_saved_yet_follows_its_rename_and_its_locations(tmp_path, monkeypatch):
    from PIL import Image

    from acr_map_generator import menu_pictures
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.export import menu_images

    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    monkeypatch.setattr(menu_images, "LOCAL", tmp_path / "local")
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")
    s.save()
    src = tmp_path / "photo.png"
    Image.new("RGB", (300, 200), (200, 10, 10)).save(src)
    project = tmp_path / "projects" / "testville"
    menu_pictures.draft_choose(project, "art", "testville_ss1", src=src)
    menu_pictures.draft_place(project, "art", "testville_ss1", {"zoom": 2})
    s.rename("SS1 Test", "SS4 Test")
    assert s.save_all(move=True)["menu"] == ["art:testville_ss4"]
    assert (project / "ss4" / "ss4.art.png").is_file() and not (project / menu_pictures.DRAFT_DIR).exists()
    assert stage_mod.load_stage("testville_ss4").config.install.art == {"zoom": 2.0}

    menu_pictures.draft_place(project, "art", "testville_ss4", {"zoom": 3})
    stage_mod.move_location("testville", "newtown")
    assert list(menu_pictures.read_draft(tmp_path / "projects" / "newtown")) == ["art:newtown_ss4"]


def test_import_makes_a_project_and_leaves_the_file(tmp_path):
    from acr_map_generator.gui.api import Api

    kml, _ = _files(tmp_path)
    before = kml.read_bytes()
    api = Api()
    info = api.import_route(str(kml), "Test Ville", "FR")
    p = tmp_path / "projects" / "test_ville"
    assert info["file"] == str(p / "test_ville.acrmg") and [s["stage_id"] for s in info["stages"]] == ["test_ville_ss1"]
    assert (p / "test_ville.acrmg").is_file() and kml.read_bytes() == before
    assert "error" in api.import_route(str(kml), "Test Ville", "FR")  # the name is taken
    assert "error" in api.open_file(str(p / ".manifest.json"))  # Open takes a project or a route file only


def test_road_edges_drawn_are_saved_in_the_route_file(tmp_path, monkeypatch):
    from acr_map_generator.core.road_edges import read_edges

    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    kml, roads = _files(tmp_path)
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")
    s.save()
    stage = tmp_path / "projects" / "testville" / "ss1" / "ss1.toml"
    line = {"side": "left", "coords": [[2.0, 46.0], [2.001, 46.0]], "vertices": [[2.0, 46.0], [2.001, 46.0]]}
    s.set_road_edges("SS1", [line])
    assert s.edited == ["SS1"] and read_edges(stage) == []  # not written yet
    s.revert("SS1")
    assert s.edited == [] and s.road_edges("SS1") is None  # dropped
    s.set_road_edges("SS1", [line])
    s.save()
    assert s.edited == [] and read_edges(stage) == [line]  # Save writes them
    s.set_color("SS1", "#ff0000")
    s.save()
    assert read_edges(stage) == [line]  # saved again for another edit: kept


def test_a_stage_file_that_does_not_read_leaves_the_terrain_step_working(tmp_path, monkeypatch):
    """Session.looks: one broken stage file gives that stage the defaults and its error, instead of failing for all."""
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    res.stage_path.write_text("[install\nroad_look = ", encoding="utf-8")
    row = s.looks()["SS1 Test"]
    assert row["file"] and row["error"] and res.stage_path.name in row["error"]
    assert row["guardrails"] is False and row["road_lines"] is True  # the defaults


def test_road_and_roadside_choices_before_and_after_the_stage_file(tmp_path, monkeypatch):
    from acr_map_generator.core import stage as stage_mod

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    assert s.looks()["SS1 Test"] == {
        "road_look": {},
        "guardrails": False,
        "parapets": False,
        "ditches": False,
        "walls": False,
        "rockfaces": False,
        "pavements": False,
        "railings": False,
        "road_lines": True,
        "advanced": stage_mod.ADVANCED_DEFAULTS,
        "file": False,
        "surfaces": [],
        "placed": None,
        "error": None,
    }
    # no stage file yet: kept, then written with it
    assert s.set_look("SS1 Test", {"road_look": {"Tarmac": "alsace_dark"}, "guardrails": True})["file"] is False
    assert s.set_look("SS1 Test", {"road_look": {"Gravel": "elatia"}})["road_look"] == {
        "Tarmac": "alsace_dark",
        "Gravel": "elatia",
    }
    adv = s.set_look("SS1 Test", {"advanced": {"roadside": {"guardrail_sea": False, "ditch_finish": "earth"}}})[
        "advanced"
    ]
    assert adv["roadside"] == stage_mod.ADVANCED_DEFAULTS["roadside"] | {
        "guardrail_sea": False,
        "ditch_finish": "earth",
    }
    res = s.write("SS1 Test")
    raw = _saved(res)
    assert raw["install"]["road_look"] == {"Tarmac": "alsace_dark", "Gravel": "elatia"}
    assert raw["roadside"] == {
        "enabled": True,
        "guardrails": True,
        "parapets": False,
        "ditches": False,
        "walls": False,
        "rockfaces": False,
        "pavements": False,
        "railings": False,
        "guardrail_sea": False,
        "ditch_finish": "earth",
    }
    assert "road_lines" not in raw  # the default (on): not written
    # with a stage file: on Save, and a rebuild of the file keeps it
    look = s.set_look("SS1 Test", {"ditches": True, "guardrails": False})
    assert look["file"] and look["ditches"] and not look["guardrails"]
    assert look["road_look"] == {"Tarmac": "alsace_dark", "Gravel": "elatia"}
    assert look["surfaces"] == ["Tarmac", "Gravel"]  # D 1, then the track
    res = s.write("SS1 Test")
    raw = _saved(res)
    assert raw["roadside"]["ditches"] and not raw["roadside"]["guardrails"]
    assert raw["install"]["road_look"] == {"Tarmac": "alsace_dark", "Gravel": "elatia"}
    # no painted lines: [road_lines] enabled = false, into the file on Save
    assert not s.set_look("SS1 Test", {"road_lines": False})["road_lines"]
    assert _saved(res)["road_lines"] == {"enabled": False}
    assert s.set_look("SS1 Test", {"road_lines": True})["road_lines"]
    # advanced settings: into the file on Save, None back to the default
    adv = s.set_look("SS1 Test", {"advanced": {"road_lines": {"solid_radius_m": 90}}})["advanced"]
    assert adv["road_lines"]["solid_radius_m"] == 90 and not adv["roadside"]["guardrail_sea"]
    assert _saved(res)["road_lines"]["solid_radius_m"] == 90
    adv = s.set_look(
        "SS1 Test",
        {
            "advanced": {
                "road_lines": {"solid_radius_m": None},
                "roadside": {"guardrail_sea": None, "ditch_finish": None},
            }
        },
    )
    adv = adv["advanced"]
    assert adv == stage_mod.ADVANCED_DEFAULTS
    with pytest.raises(Exception, match="edge_strip_m"):
        s.set_look("SS1 Test", {"advanced": {"roadside": {"edge_strip_m": 3}}})
    with pytest.raises(Exception, match="road_look"):
        s.set_look("SS1 Test", {"road_look": "moon"})
    with pytest.raises(Exception, match="road_look"):
        s.set_look("SS1 Test", {"road_look": {"Gravel": "alsace"}})
    # one kind back to auto, the other kept
    assert s.set_look("SS1 Test", {"road_look": {"Tarmac": "auto"}})["road_look"] == {"Gravel": "elatia"}


def test_roadside_runs_edited_from_the_app(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    with pytest.raises(Exception, match="Fetch"):
        s.roadside_view("SS1 Test")  # no stage file yet
    res = s.write("SS1 Test")
    v = s.roadside_view("SS1 Test")
    assert v["built"] is False and v["runs"] is None  # no centre line before Fetch: nothing to place along
    with pytest.raises(Exception, match="no roadside kind"):  # none ticked yet (the app shows every kind off)
        s.roadside_generate("SS1 Test")
    s.set_look("SS1 Test", {"walls": True})
    with pytest.raises(Exception, match="centre line"):
        s.roadside_generate("SS1 Test")
    s.set_look("SS1 Test", {"walls": False})
    run = {"kind": "wall", "side": "left", "start": [_lonlat(300)[0], _lonlat(300)[1]], "end": list(_lonlat(500))}
    assert s.looks()["SS1 Test"]["placed"] is None  # the rules at build
    s.set_roadside_runs("SS1 Test", [run])
    placed = {
        "ditch": 0,
        "guardrail": 0,
        "parapet": 0,
        "wall": 1,
        "rockface": 0,
        "wire_fence": 0,
        "wooden_fence": 0,
        "barbed_net": 0,
        "crowd_barrier_line": 0,
        "tape_line": 0,
        "barbed_wire": 0,
        "safety_net": 0,
        "concrete_block": 0,
        "pavement": 0,
        "dropped_kerb": 0,
        "railing": 0,
    }
    assert s.looks()["SS1 Test"]["placed"] == placed  # Build's panel says so
    raw = _saved(res)
    assert raw["roadside"]["runs"] == [{"kind": "wall", "side": "left", "start": run["start"], "end": run["end"]}]
    s.write("SS1 Test")  # the stage file written again from the route: the runs stay
    raw = _saved(res)
    assert len(raw["roadside"]["runs"]) == 1
    # a ditch's own depth and lining (the app's ditch panel) go into the stage file; unset ones are not written
    ditch = {
        "kind": "ditch",
        "side": "right",
        "start": run["start"],
        "end": run["end"],
        "depth_m": 0.2,
        "finish": "gravel",
    }
    s.set_roadside_runs("SS1 Test", [run | {"depth_m": None, "finish": None}, ditch])
    raw = _saved(res)
    assert raw["roadside"]["runs"] == [
        {"kind": "wall", "side": "left", "start": run["start"], "end": run["end"]},
        ditch,
    ]
    # a barbed wire's poles too, the GUI's keys it does not know left out
    barbed = {"kind": "barbed_wire", "side": "left", "start": run["start"], "end": run["end"], "poles": "post"}
    s.set_roadside_runs("SS1 Test", [barbed | {"color": None, "i": 3}])
    assert _saved(res)["roadside"]["runs"] == [barbed]
    assert s.looks()["SS1 Test"]["placed"]["barbed_wire"] == 1
    s.set_roadside_runs("SS1 Test", None)
    assert "runs" not in _saved(res)["roadside"]


def test_a_variant_removed_and_brought_back_by_undo(tmp_path, monkeypatch):
    from acr_map_generator.core import stage as stage_mod

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    calls = [{"at": [round(c, 7) for c in _lonlat(300)], "severity": "4"}]
    # its calls changed by hand, saved: in the stage file, and kept under its name in the pacenotes file
    res.stage_path.write_text(
        res.stage_path.read_text(encoding="utf-8")
        + '\n[[variants]]\nname = "reverse"\nlabel = "Down"\nreverse = true\n\n[[variants.pacenotes]]\n'
        + f'at = {calls[0]["at"]}\nseverity = "4"\n',
        encoding="utf-8",
    )
    pacenotes = {"schema": "acrmg/pacenotes", "version": 1, "edits": [], "variants": {"reverse": calls}}
    stage_mod.pacenotes_path(stage_mod.stage_id_of(res.stage_path)).write_text(json.dumps(pacenotes), encoding="utf-8")
    (was,) = s.variants("SS1 Test")["variants"]
    assert was["pacenotes"] == calls and was["title"] == "Down"
    raw = {"name": "reverse", "label": "Down", "reverse": True, "pacenotes": was["pacenotes"]}  # as the app keeps it
    assert s.set_variants("SS1 Test", [])["variants"] == []  # Remove
    (back,) = s.set_variants("SS1 Test", [raw])["variants"]  # Ctrl+Z: the same one, its calls with it
    keys = ("name", "title", "reverse", "pacenotes", "points")
    assert {k: back[k] for k in keys} == {k: was[k] for k in keys}
    assert _saved(res)["variants"] == [{"name": "reverse", "label": "Down", "reverse": True, "pacenotes": calls}]
    s.set_variants("SS1 Test", [])
    (new,) = s.set_variants("SS1 Test", [{"reverse": True}])["variants"]  # a new one: neither its name nor its calls
    assert new["name"] == "reverse_2" and new["pacenotes"] == []


def test_a_new_variant_gets_the_corner_cut_poles_as_its_own(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")

    def pole(m):
        lon, lat = _lonlat(m)
        return {"kind": "corner_cut", "at": [round(lon, 7), round(lat, 7)], "heading": 90.0}

    def own(name=None):
        return json.loads(json.dumps(s.rally_view("SS1 Test", name)))["objects"]

    full = [pole(300), pole(400)]
    s.set_rally("SS1 Test", {"objects": [*full, {**pole(300), "kind": "start"}]})
    s.set_variants("SS1 Test", [{"reverse": True}])
    assert own("reverse") == full  # the poles alone, as they stand: they face no way
    # its own from then on, either way
    s.set_rally("SS1 Test", {"objects": full[:1]}, "reverse")
    assert len(own()) == 3
    s.set_rally("SS1 Test", {"objects": [*full, pole(500)]})
    assert own("reverse") == full[:1]
    # the other direction of a variant: that one's; those there already are not given any again
    lon, lat = _lonlat(250)
    back = {"name": "reverse", "reverse": True}  # as the app keeps them
    forward = {"reverse": False, "start": {"lat": lat, "lon": lon}}
    s.set_variants("SS1 Test", [back, forward | {"turned_of": "reverse"}])
    forward["name"] = "reverse_forward"
    assert own("reverse_forward") == full[:1] and own("reverse") == full[:1]
    s.set_rally("SS1 Test", {"objects": []}, "reverse")
    s.set_variants("SS1 Test", [back, forward])
    assert own("reverse") == []
    # removed and brought back by Undo: as it was
    was = [v | {"rally": own(v["name"])} for v in (back, forward)]
    s.set_variants("SS1 Test", [])
    s.set_variants("SS1 Test", was)
    assert own("reverse") == [] and own("reverse_forward") == full[:1]


def test_the_rally_day_edited_from_the_app(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    v = s.rally_view("SS1 Test")
    assert (v["built"], v["placed"], v["objects"]) == (False, False, [])  # no centre line before Fetch
    lon, lat = _lonlat(300)
    bale = {"kind": "bale_left", "at": [round(lon, 7), round(lat, 7)], "heading": 90.0}
    v = s.set_rally("SS1 Test", {"objects": [bale | {"layer": None}], "max_spectators": 40})
    assert v["placed"] and v["objects"][0]["kind"] == "bale_left" and v["config"]["max_spectators"] == 40
    s.write("SS1 Test")  # the stage file written again from the route: they stay
    assert _saved(res)["rally"] == {"max_spectators": 40, "objects": [bale]}
    s.set_rally("SS1 Test", {"objects": None, "max_spectators": None})
    assert "rally" not in _saved(res)
    # a variant's own: in its [[variants]] entry, the shared ones seen beside them
    sign = {"kind": "no_public", "at": bale["at"], "heading": 90.0}
    s.set_rally("SS1 Test", {"objects": [sign]})
    s.set_variants("SS1 Test", [{"reverse": True}])
    v = json.loads(json.dumps(s.rally_view("SS1 Test", "reverse")))  # as the app has it
    assert v["drives"] == [{"name": "reverse", "title": "Reverse", "reverse": True}] and v["drive"] == "reverse"
    assert (v["placed"], v["objects"], v["shared"]) == (False, [], [sign])
    assert s.rally_view("SS1 Test")["shared"] == [] and s.rally_view("SS1 Test")["objects"][0]["kind"] == "no_public"
    start = {"kind": "start", "at": sign["at"], "heading": 180.0}
    v = s.set_rally("SS1 Test", {"objects": [start | {"layer": None}]}, "reverse")
    assert v["placed"] and json.loads(json.dumps(v["objects"])) == [start]
    saved = _saved(res)
    assert saved["variants"][0]["rally"] == [start] and saved["rally"]["objects"] == [sign]
    with pytest.raises(StageError, match="settings are the full stage's"):
        s.set_rally("SS1 Test", {"objects": [], "max_spectators": 10}, "reverse")
    with pytest.raises(StageError, match="stand once for every drive"):
        s.set_rally("SS1 Test", {"objects": [sign]}, "reverse")
    with pytest.raises(ValueError, match="full stage chosen"):
        s.place_rally("SS1 Test", ["spectator"], None, "reverse")
    with pytest.raises(StageError, match="no variant 'long'"):
        s.rally_view("SS1 Test", "long")
    # the full stage's own start: the variant sees it faded, beside what every drive shares (#530)
    full_start = {"kind": "start", "at": sign["at"], "heading": 0.0}
    s.set_rally("SS1 Test", {"objects": [sign, full_start]})
    v = json.loads(json.dumps(s.rally_view("SS1 Test", "reverse")))
    assert (v["objects"], v["shared"], v["others"]) == ([start], [sign], [full_start])
    assert s.rally_view("SS1 Test")["others"] == []
    s.set_rally("SS1 Test", {"objects": [sign]})
    assert s.set_rally("SS1 Test", {"objects": None}, "reverse")["placed"] is False
    s.set_variants("SS1 Test", [])
    s.set_rally("SS1 Test", {"objects": None})
    tree = {"at": [round(lon, 7), round(lat, 7)], "kind": "conifer", "height": 12.0}
    assert s.set_planting("SS1 Test", [tree])["trees"] == [tree | {"at": tuple(tree["at"])}]
    s.write("SS1 Test")
    assert _saved(res)["planting"] == {"trees": [tree]}
    s.set_planting("SS1 Test", [])
    assert "planting" not in _saved(res)
    at = [round(lon, 7), round(lat, 7)]
    s.set_replay("SS1 Test", {"cameras": [{"at": at, "over_road": 3.5}], "off": [at]})
    s.write("SS1 Test")
    assert _saved(res)["replay"] == {"cameras": [{"at": at, "over_road": 3.5}], "off": [at]}
    s.set_replay("SS1 Test", {"cameras": [], "off": []})
    assert "replay" not in _saved(res)


def test_auto_place_keeps_the_other_kinds_runs(tmp_path, monkeypatch):
    """Auto-place (Generate) replaces the runs of the kinds ticked; a kind not ticked keeps its runs (put by hand)."""
    from acr_map_generator.export import roadside as rs_mod

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    wall = {"kind": "wall", "side": "left", "start": list(_lonlat(300)), "end": list(_lonlat(500))}
    old = {"kind": "guardrail", "side": "right", "start": list(_lonlat(100)), "end": list(_lonlat(200))}
    s.set_look("SS1 Test", {"guardrails": True, "walls": False})
    s.set_roadside_runs("SS1 Test", [wall, old])
    new = {"kind": "guardrail", "side": "left", "start": list(_lonlat(50)), "end": list(_lonlat(150))}
    monkeypatch.setattr(rs_mod, "generate_runs", lambda st, kinds=None: [new])
    monkeypatch.setattr(rs_mod, "roadside_view", lambda st: {})
    s.roadside_generate("SS1 Test")
    assert _saved(res)["roadside"]["runs"] == [wall, new]


def test_place_by_terrain_replaces_only_the_kinds_given(tmp_path, monkeypatch):
    """Place by terrain for some kinds: theirs replaced whatever is ticked, the other kinds' runs kept."""
    from acr_map_generator.export import roadside as rs_mod

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    wall = {"kind": "wall", "side": "left", "start": list(_lonlat(300)), "end": list(_lonlat(500))}
    old = {"kind": "guardrail", "side": "right", "start": list(_lonlat(100)), "end": list(_lonlat(200))}
    s.set_look("SS1 Test", {"guardrails": True, "walls": True})  # both ticked: only the kinds given count
    s.set_roadside_runs("SS1 Test", [wall, old])
    ditch = {"kind": "ditch", "side": "left", "start": list(_lonlat(50)), "end": list(_lonlat(150))}
    asked = []
    monkeypatch.setattr(rs_mod, "generate_runs", lambda st, kinds=None: asked.append(kinds) or [ditch])
    monkeypatch.setattr(rs_mod, "roadside_view", lambda st: {})
    s.roadside_generate("SS1 Test", ["ditch", "wall"])
    assert asked == [["ditch", "wall"]]
    assert _saved(res)["roadside"]["runs"] == [old, ditch]  # the wall replaced (by none), the guardrail kept


def test_a_runs_own_values_stay_when_the_runs_are_edited(tmp_path, monkeypatch):
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    ends = {"side": "left", "start": list(_lonlat(300)), "end": list(_lonlat(500))}
    runs = [
        {"kind": "pavement", **ends, "height_m": 0.12, "width_m": 2.0, "surface": "cobbles"},
        {"kind": "dropped_kerb", **ends, "height_m": 0.0},
        {"kind": "railing", **ends, "height_m": 1.1, "style": "rails", "color": "green"},
    ]
    s.set_roadside_runs("SS1 Test", runs)
    s.set_look("SS1 Test", {"walls": True})  # writes the table again
    assert _saved(res)["roadside"]["runs"] == runs


def test_place_by_terrain_leaves_out_pavements_not_measured(tmp_path, monkeypatch):
    from acr_map_generator.export import roadside as rs_mod

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    mine = {"kind": "pavement", "side": "left", "start": list(_lonlat(300)), "end": list(_lonlat(500))}
    s.set_roadside_runs("SS1 Test", [mine])
    st = s._roadside_stage("SS1 Test")
    assert rs_mod.placeable(st, ["ditch", "pavement", "dropped_kerb"]) == {"ditch"}
    with pytest.raises(ValueError, match="pavements"):
        rs_mod.placeable(st, ["pavement", "dropped_kerb"])
    monkeypatch.setattr(rs_mod, "generate_runs", lambda st, kinds=None: [])
    monkeypatch.setattr(rs_mod, "measurable", lambda st: True)
    view = s.roadside_generate("SS1 Test", ["ditch", "pavement"])
    assert view["left_out"] == ["pavement"] and view["to_measure"]
    view = s.roadside_generate("SS1 Test", ["ditch"])
    assert view["left_out"] == [] and not view["to_measure"]
    assert _saved(res)["roadside"]["runs"] == [mine]  # nothing to put in its place


@pytest.mark.parametrize("kind", ["pavement", "dropped_kerb"])
def test_one_kind_alone_turns_on_the_choice_it_shares(tmp_path, monkeypatch, kind):
    """[roadside] pavements is for the pavements and their lowered kerbs: either one asked for places them."""
    from acr_map_generator.core import raster
    from acr_map_generator.export import roadside as rs_mod
    from acr_map_generator.export import stage_ir
    from acr_map_generator.process import centreline

    class Planned(Exception):
        pass

    def plan(*a, **k):
        raise Planned(a[4].pavements)

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")
    line = np.array([[0.0, 0.0], [2.0, 0.0]])
    inputs = defaultdict(lambda: None, cl=line, s=line[:, 0], hw=np.array([3.0, 3.0]))
    monkeypatch.setattr(centreline, "centreline_inputs", lambda st: inputs)
    monkeypatch.setattr(raster, "load_terrain", lambda area: None)
    monkeypatch.setattr(stage_ir, "start_line", lambda st: 0.0)
    monkeypatch.setattr(rs_mod, "placeable", lambda st, kinds: kinds)
    monkeypatch.setattr(rs_mod, "_kerbed", lambda st, pavements, along, hw: hw)
    monkeypatch.setattr(rs_mod, "runs_in_metres", lambda *a: ([], []))
    monkeypatch.setattr(rs_mod, "plan_roadside", plan)
    with pytest.raises(Planned) as got:
        rs_mod.generate_runs(s._roadside_stage("SS1 Test"), [kind])
    assert got.value.args == (True,)


def _lonlat(x):
    lon, lat = TO_LL.transform(X0 + x, Y0)
    return [round(lon, 7), round(lat, 7)]


def test_a_surface_placemark_s_look_goes_into_the_stage_file(tmp_path, monkeypatch):
    """A surface placemark named with a look ("GravelFine elatia") gives its stretch that look in the stage file; the
    same surface with another look is a change of its own."""
    kml, roads = _files(tmp_path, surface_marks=[("GravelFine elatia", 0), ("GravelFine greece", 1000)])
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    res = s.write("SS1 Test")
    raw = _saved(res)["route"]
    assert raw["surface"] == "GravelFine" and raw["look"] == "elatia"
    assert [(x["surface"], x.get("look")) for x in raw["surfaces"]] == [("GravelFine", "greece")]


def test_terrain_edits_wait_for_save_in_a_draft(tmp_path, monkeypatch):
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.gui.api import Api

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    api = Api()  # no window: the session alone
    api._session = s
    s.save()
    res = s.write("SS1 Test")
    sid = s.stage("SS1 Test").stage_id
    before = res.stage_path.read_text(encoding="utf-8")
    run = {"kind": "wall", "side": "left", "start": list(_lonlat(300)), "end": list(_lonlat(500))}
    s.set_look("SS1 Test", {"walls": True, "road_lines": False})
    s.set_roadside_runs("SS1 Test", [run])
    s.set_scenery("SS1 Test", {"enabled": True})

    # the stage file as it was; the app shows the edits, and says they wait for Save
    assert res.stage_path.read_text(encoding="utf-8") == before
    assert stage_mod.terrain_draft_path(sid).is_file()
    look = s.looks()[s.stage("SS1 Test").label]
    assert look["walls"] and not look["road_lines"] and look["placed"]["wall"] == 1
    assert s.scenery("SS1 Test")["config"]["enabled"] is True
    assert api._file_info()["terrain_unsaved"] == [sid]

    # the stage file written again meanwhile (a Fetch): its new text stays, the Terrain tables come from the draft
    res = s.write("SS1 Test")
    marked = res.stage_path.read_text(encoding="utf-8") + "\n# written again\n"
    res.stage_path.write_text(marked, encoding="utf-8")
    assert "error" not in api.save()
    raw = tomllib.loads(res.stage_path.read_text(encoding="utf-8"))
    assert raw["roadside"]["walls"] is True and len(raw["roadside"]["runs"]) == 1
    assert raw["road_lines"]["enabled"] is False and raw["scenery"]["enabled"] is True
    assert "# written again" in res.stage_path.read_text(encoding="utf-8")
    assert not stage_mod.terrain_draft_path(sid).exists() and api._file_info()["terrain_unsaved"] == []


def test_the_edits_go_on_while_the_roads_download(tmp_path, monkeypatch):
    """The OSM roads are downloaded outside the session's lock (#220): a line edited meanwhile does not wait for
    them, downloads() says what is coming, and the analysis then uses the roads downloaded once."""
    import threading

    from acr_map_generator import session as session_mod

    kml, roads = _files(tmp_path)
    features = json.loads(roads.read_text(encoding="utf-8"))["features"]
    started, release, calls = threading.Event(), threading.Event(), []

    def slow_roads(stage_id, trace_file, **kw):
        calls.append(stage_id)
        started.set()
        assert release.wait(10)
        return features

    monkeypatch.setattr(session_mod, "stage_roads", slow_roads)
    s = Session(kml)  # no roads file: the roads are downloaded
    out = {}
    t = threading.Thread(target=lambda: out.update(p=s.preview("SS1 Test")))
    t.start()
    assert started.wait(10)
    assert [d["stage"] for d in s.downloads()] == ["SS1 Test"]
    done = threading.Event()  # an edit meanwhile: the lock is free
    threading.Thread(target=lambda: (s.set_color("SS1 Test", "#123456"), done.set())).start()
    assert done.wait(2), "an edit waited for the download"
    release.set()
    t.join(10)
    assert out["p"]["errors"] == [] and out["p"]["surfaces"]["start"] == "TarmacSmooth"
    assert s.downloads() == [] and calls == ["testville_ss1"]
    s.preview("SS1 Test", gravel="GravelFine")  # another analysis: the roads already here
    assert calls == ["testville_ss1"]


def test_a_place_changed_goes_into_the_stage_file_too(tmp_path):
    """The menu shows the stage file's [stage] name: a place changed in the app goes there as well as into the route
    file."""
    import shutil

    from conftest import EXAMPLE

    from acr_map_generator.core import stage as stage_mod

    p = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(p / "la_fauge.acrmg")
    s.set_place("SS3", "Chambon Haut")
    s.save()
    text = (p / "ss3" / "ss3.toml").read_text(encoding="utf-8")
    assert 'name = "Chambon Haut"' in text and 'title = "SS3 Chambon Haut"' in text
    assert stage_mod.load_stage("la_fauge_ss3").config.stage.name == "Chambon Haut"
    assert 'name = "Maurines"' in (p / "ss1" / "ss1.toml").read_text(encoding="utf-8")  # the others as they were


def test_names_with_double_quotes_are_saved_again_and_again(tmp_path):
    """A place or a project name with " in it: every later Save leaves files that open."""
    import shutil

    from conftest import EXAMPLE

    from acr_map_generator.core import stage as stage_mod

    p = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(p / "la_fauge.acrmg")
    s.edit_location('La "Fauge"', "")
    s.set_place("SS3", 'Col "du Nord"')
    file = s.save()
    for place in ("Maurines", 'Le "Bas"'):  # another stage's place: SS3's is written again as it is
        s.set_place("SS1", place)
        file = s.save()
    assert stage_mod.load_stage("la_fauge_ss3").config.stage.name == 'Col "du Nord"'
    assert stage_mod.load_stage("la_fauge_ss1").config.stage.name == 'Le "Bas"'
    s.edit_location("La Fauge", "")
    file = s.save()
    assert Session(file).location["name"] == "La Fauge"


def test_a_stage_file_left_behind_is_put_right_on_any_save(tmp_path):
    """An app before 0.8.0 changed only the route file: the next Save puts the stage file's name right, with no place
    changed; a stage file already right is not written."""
    import shutil

    from conftest import EXAMPLE

    from acr_map_generator.core import stage as stage_mod

    p = stage_mod.PROJECTS_DIR / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    ss3 = p / "ss3" / "ss3.toml"
    ss3.write_text(
        ss3.read_text(encoding="utf-8")
        .replace('name = "Chambon"', 'name = "ddf"', 1)
        .replace("SS3 Chambon", "SS3 ddf"),
        encoding="utf-8",
        newline="\n",
    )
    ss1 = (p / "ss1" / "ss1.toml").read_bytes()
    Session(p / "la_fauge.acrmg").save()
    text = ss3.read_text(encoding="utf-8")
    assert 'name = "Chambon"' in text and 'title = "SS3 Chambon"' in text
    assert (p / "ss1" / "ss1.toml").read_bytes() == ss1


def test_the_looks_read_each_stage_file_once_and_a_change_answers_for_its_stage(tmp_path, monkeypatch):
    """2 · Terrain (#552): looks() checks each stage file once; set_look answers with that stage's row only (its file
    checked as it is written, then read once), not every stage's again."""
    from acr_map_generator.core import stage as stage_mod

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")
    reads, real = [], stage_mod.parse_stage_file
    monkeypatch.setattr(stage_mod, "parse_stage_file", lambda text, path: reads.append(path.name) or real(text, path))
    s.looks()
    assert len(reads) == len(s.stages)
    del reads[:]
    row = s.set_look("SS1 Test", {"guardrails": True})
    assert len(reads) == 2  # the write's check, then its row: whatever the other stages
    assert row["guardrails"] is True and row == s.looks()["SS1 Test"]


def test_whether_the_route_changed_is_told_without_checking_the_whole_file_again(tmp_path, monkeypatch):
    """1 · Route and 6 · Build (#552): route_changed compares the stage file as it would be written with the file, so
    the whole file is not checked again on every edit; written (stage_text, Save), it is."""
    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    s.write("SS1 Test")
    checks, real = [], route_import.parse_stage
    monkeypatch.setattr(route_import, "parse_stage", lambda *a, **k: checks.append(1) or real(*a, **k))
    assert s.route_changed("SS1 Test") is False
    assert checks == []
    s.stage_text("SS1 Test")
    assert len(checks) == 2  # the file before and after


def test_changes_not_saved_left_are_asked_about_at_the_next_open_and_dropped_on_dont_save(tmp_path, monkeypatch):
    """#542: a project opened with drafts left (the app stopped) says so (left_unsaved); discard_unsaved drops each
    stage's pacenote and Terrain drafts and 7 · Menu's, and the project shows as last saved."""
    from acr_map_generator import menu_pictures
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.gui.api import Api

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    s.save()
    s.write("SS1 Test")
    sid = s.stage("SS1 Test").stage_id
    project = stage_mod.project_dir(s.location["id"])
    api = Api()
    api._session = s
    assert "left_unsaved" not in api.open_file(str(project))  # nothing left: not asked

    s = api._session
    s.set_look("SS1 Test", {"walls": True})  # a Terrain draft
    stage_mod.pacenotes_draft_path(sid).write_text("{}", encoding="utf-8")
    menu_pictures._write_draft(project, {"tile": {"image": "removed", "placement": dict(menu_pictures.DEFAULT)}})
    info = api.open_file(str(project))  # as at the next start
    assert info["left_unsaved"] == {"pacenotes": [sid], "terrain": [sid], "menu": True}

    r = api.discard_unsaved()
    assert not stage_mod.terrain_draft_path(sid).exists() and not stage_mod.pacenotes_draft_path(sid).exists()
    f = r["file"]
    assert f["terrain_unsaved"] == [] and f["pacenotes_unsaved"] == [] and f["menu_unsaved"] is False
    assert "left_unsaved" not in api.open_file(str(project))


def test_dont_save_drops_a_rename_not_saved_and_the_drafts_under_the_old_names(tmp_path, monkeypatch):
    """#542: a rename not saved has the ids changed already, the drafts still under the old ones: Don't save reads
    the project again from its file first, so the rename goes and its drafts are found and dropped. The project open
    reopened where it moved (the work folder changed) does not ask about its own drafts."""
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.gui.api import Api

    kml, roads = _files(tmp_path)
    monkeypatch.setattr(route_import, "write_views", lambda a: [tmp_path / "route.png", tmp_path / "route.html"])
    s = Session(kml, roads_file=roads)
    s.save()
    s.write("SS1 Test")
    sid = s.stage("SS1 Test").stage_id
    project = stage_mod.project_dir(s.location["id"])
    api = Api()
    api.open_file(str(project))
    s = api._session
    s.set_look("SS1 Test", {"walls": True})
    assert "left_unsaved" not in api.open_file(str(project), False)  # reopened where it moved: its own drafts
    s = api._session
    s.edit_location(name="Somewhere Else")
    assert s.location["id"] != project.name and s.planned_moves()

    api.discard_unsaved()
    assert not stage_mod.terrain_draft_path(sid).exists()
    assert api._session.location["id"] == project.name and not api._session.location_edited
