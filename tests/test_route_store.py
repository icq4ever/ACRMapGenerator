"""A project's route as one GeoJSON file per stage (core/route_store.py)."""

import json
import re
import shutil
import zipfile

import pytest
from conftest import EXAMPLE

from acr_map_generator.core import route_store
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.trace import pick_trace, read_trace, stage_entries


def _project(tmp_path):
    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    return p


def test_a_stage_renamed_or_gone_leaves_no_route_file(tmp_path):
    from acr_map_generator.session import Session

    p = _project(tmp_path)
    s = Session(p / "la_fauge.acrmg")
    s.rename("SS3", "SS4")  # its stage folder moves first (apply_moves), then Save writes its route file
    s.apply_moves()
    s.save()
    assert [f.name for f in route_store.stage_folders(p)] == ["ss1", "ss2", "ss4"]
    assert not (p / "ss3").exists() and (p / "ss4" / "ss4.toml").is_file()
    doc = json.loads((p / "ss4" / "ss4.route.geojson").read_text(encoding="utf-8"))
    assert doc["properties"]["code"] == "SS4" and doc["properties"]["place"] == "Chambon"


def test_project_description_and_new_stage(tmp_path):
    from acr_map_generator.session import Session

    p = stage_mod.new_project("Lozère", "FR")
    s = Session(stage_mod.project_route_file(p))
    assert s.stages == []
    s.add_stage("SS1 Mende", [[3.5, 44.5], [3.51, 44.51]])
    s.edit_location(description="Spring rally")
    s.save()
    s2 = Session(p / "lozere.acrmg")
    assert [st.label for st in s2.stages] == ["SS1"] and s2.location_description == "Spring rally"
    assert s2.outline("SS1")["place"] == "Mende" and s2.location["country"] == "FR"


def test_the_example_opens_as_it_is(tmp_path):
    from acr_map_generator.session import Session

    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(stage_mod.project_route_file(p))
    assert [(st.label, st.stage_id, st.marks) for st in s.stages] == [
        ("SS1", "la_fauge_ss1", 8),
        ("SS2", "la_fauge_ss2", 11),
        ("SS3", "la_fauge_ss3", 11),
    ]
    assert (p / "la_fauge.kml").is_file()  # the route file it was imported from: not the project's, left alone


@pytest.mark.parametrize("suffix", ["kml", "kmz"])
def test_export_kml_imports_as_the_same_location(tmp_path, suffix):
    from acr_map_generator.core.kml_edit import line_colors, read_author
    from acr_map_generator.session import Session

    p = tmp_path / "projects" / "la_fauge"
    shutil.copytree(EXAMPLE, p)
    s = Session(stage_mod.project_route_file(p))
    s.set_place("SS3", "Chambon bis")  # edits not saved go too
    out = s.export_kml(tmp_path / f"out.{suffix}")
    kml, mine = read_trace(out), read_trace(p / "la_fauge.acrmg")
    assert kml.document == "La Fauge" and read_author(kml)["name"] == read_author(mine)["name"]
    assert [(e.label, e.place) for e in stage_entries(kml)][2] == ("SS3", "Chambon bis")
    assert line_colors(kml) == dict.fromkeys(["SS1", "SS2", "SS3"], "#fbc02d")  # all orange, chosen or not
    for e in stage_entries(mine):
        a, b = pick_trace(mine, pick=e.label), pick_trace(kml, pick=e.label)
        assert a.coords == b.coords
        order = ["start", "split", "finish", "stop"]
        timing = sorted((m for m in a.marks if m.timing), key=lambda m: order.index(m.timing))
        placed = [m for m in b.marks if m.timing != "split" or any(m.lon == x.lon for x in timing)]
        assert [(m.timing, m.lon, m.lat) for m in timing] == [(m.timing, m.lon, m.lat) for m in placed]
        assert sum(m.timing == "split" for m in b.marks) >= 2  # the build's own where the stage has none
        assert not any(m.surface for m in b.marks)  # the surface tags stay in the project too
        assert a.side_roads and not b.side_roads  # the side roads stay in the project


def test_export_kmz_has_the_badges_and_tells_about_the_stages(tmp_path):
    from acr_map_generator.session import Session

    p = _project(tmp_path)
    s = Session(p / "la_fauge.acrmg")
    s.edit_location(description="Spring <rally>")
    s.edit_author("Someone", "someone@example.com", "https://example.com")
    out = s.export_kml(tmp_path / "out.kmz")
    with zipfile.ZipFile(out) as z:
        kml = z.read("doc.kml").decode("utf-8")
        icons = set(re.findall(r"<href>(.*?)</href>", kml))
        assert icons and icons == set(z.namelist()) - {"doc.kml"}
    assert set(re.findall(r"<styleUrl>#(.*?)</styleUrl>", kml)) == set(re.findall(r'<Style id="(.*?)"', kml))
    assert (
        kml.count("Length: ") == kml.count("Surface: ") == 9
    )  # each stage: on its line, its start and in the document's list
    assert re.findall(r"<width>(.*?)</width>", kml) == ["6"] * 3
    assert kml.count("Author: Someone someone@example.com https://example.com") == 7
    assert Session(out).location_description == "Spring <rally>"  # the list is not taken for the user's own text


def test_exported_surfaces_are_those_between_start_and_finish(tmp_path):
    from acr_map_generator.core.trace import Mark
    from acr_map_generator.session import Session

    s = Session(stage_mod.project_route_file(stage_mod.new_project("Test", "FR")))
    s.add_stage("SS1", [[3.0, 44.5], [3.1, 44.5]])
    _, st = route_store.project_stages(s._parsed(), s._stage_edits(), "test")[0]
    names = [("TarmacSmooth", 3.0), ("start", 3.02), ("GravelHard", 3.04), ("finish", 3.08)]
    st.marks = [Mark(n, x, 44.5, n if n.islower() else None, None if n.islower() else n) for n, x in names]
    info = s._stage_info("test_ss1", st)
    assert info.timed and [n for n, _ in info.surfaces] == ["GravelHard", "TarmacSmooth"]
    assert info.surfaces[0][1] == pytest.approx(2 * info.surfaces[1][1], rel=0.01)
    assert sum(m for _, m in info.surfaces) == pytest.approx(info.length_m)
    assert [x for x, _ in info.auto_splits] == pytest.approx([3.04, 3.06], abs=1e-4)
    st.marks += [Mark("split", x, 44.5, "split", None) for x in (3.03, 3.05)]
    assert s._stage_info("test_ss1", st).auto_splits == []  # its own two are used


def test_thin_keeps_the_line_to_a_tenth_of_a_metre():
    # a straight line every metre with a 0.3 m bump in it: the straight points go, the bump and the ends stay
    k = 111320.0
    pts = [(3.0 + i / k, 44.0) for i in range(101)]
    pts[50] = (pts[50][0], 44.0 + 0.3 / k)
    thin = route_store.thin(pts)
    assert thin[0] == pts[0] and thin[-1] == pts[-1] and pts[50] in thin and len(thin) == 5
    assert route_store.thin(pts, tol=0.5) == [pts[0], pts[-1]]


def test_the_build_follows_the_line_and_fetches_around_it_while_it_stays_close(example_location):
    import numpy as np
    from pyproj import Transformer

    from acr_map_generator.process.route import build_reach, build_route

    folder = example_location("ss2")
    st = stage_mod.load_stage("x_t")
    line = route_store.read_line(folder)
    assert st.line == tuple(line)
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    xy = np.array([fwd.transform(*p) for p in line])
    feat = json.loads(build_route(st).read_text(encoding="utf-8"))["features"][0]
    guide = np.array(feat["geometry"]["coordinates"])
    # the line as drawn, not snapped: a smooth curve through every vertex (core/curve.py), close to it in between
    from acr_map_generator.core.curve import drop_reversals

    kept = drop_reversals(xy)[0]
    assert max(np.hypot(*(guide[:, :2] - p).T).min() for p in kept) < 1e-3
    assert feat["properties"]["curve_off_line_m"]["max"] < 3.0
    build_reach(st)

    def moved(dx):  # the line moved dx m east, saved
        doc = json.loads(route_store.route_file(folder).read_text(encoding="utf-8"))
        inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
        for f in doc["features"]:
            if f["properties"]["role"] == "route":
                f["geometry"]["coordinates"] = [list(inv.transform(x + dx, y)) for x, y in xy]
        route_store.route_file(folder).write_text(json.dumps(doc), encoding="utf-8")
        return stage_mod.load_stage("x_t")

    near = moved(stage_mod.REACH_M - 2)
    assert near.reach == st.reach and near.area == st.area  # nothing to fetch again
    far = moved(stage_mod.REACH_M + 2)
    assert far.reach != st.reach and far.area != st.area


def test_a_stage_deleted_is_struck_until_save_then_its_folder_goes_to_the_recycle_bin(tmp_path, monkeypatch):
    import sys
    import types

    from acr_map_generator.session import Session

    p = _project(tmp_path)
    (p / "ss2" / "ss2.pacenotes.json").write_text("{}", encoding="utf-8")
    binned = []
    bin_ = types.ModuleType("send2trash")  # the GUI's dependency, not installed for the tests
    bin_.send2trash = lambda path: (binned.append(path), shutil.rmtree(path))
    monkeypatch.setitem(sys.modules, "send2trash", bin_)
    s = Session(p / "la_fauge.acrmg")
    s.delete_stage("SS2")
    assert s.outline("SS2")["deleted"] and "SS2" in s.edited
    s.keep_stage("SS2")  # taken back
    assert not s.outline("SS2")["deleted"] and "SS2" not in s.edited
    s.delete_stage("SS2")
    s.save()
    assert binned == [str(p / "ss2")]  # the whole folder: its pacenotes, its build
    assert [st.label for st in Session(p / "la_fauge.acrmg").stages] == ["SS1", "SS3"]


def test_a_new_stage_deleted_is_dropped_at_once(tmp_path):
    from acr_map_generator.session import Session

    p = _project(tmp_path)
    s = Session(p / "la_fauge.acrmg")
    s.add_stage("SS4", [[3.5, 44.5], [3.51, 44.51]])
    s.delete_stage("SS4")
    assert [st.label for st in s.stages] == ["SS1", "SS2", "SS3"] and not s.edited
