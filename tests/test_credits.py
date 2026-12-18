"""A stage's CREDITS.md (core/credits.py): who made it, the tool, the design's licence and the open data, written by
Build into the Stage IR and by Install beside the stage's files; the design's licence in the project file."""

import json
import time

from acr_map_generator import install
from acr_map_generator.core import credits
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.stage import load_stage

IGN = {
    "title": "IGN LiDAR HD MNT (50 cm)",
    "licence": "Etalab Licence Ouverte 2.0",
    "attribution": "© IGN – LiDAR HD (Etalab 2.0)",
    "url": "https://geoservices.ign.fr/lidarhd",
}
OSM = {
    "title": "OpenStreetMap roads (Overpass API)",
    "licence": "ODbL 1.0",
    "attribution": "© OpenStreetMap contributors (ODbL)",
    "url": "https://www.openstreetmap.org/copyright",
}


def _stage(example_location, layers: dict | None = None):
    example_location("ss1")
    stage = load_stage("x_t")
    stage.area.data_dir.mkdir(parents=True, exist_ok=True)
    m = {"area": stage.area.name, "layers": layers if layers is not None else {}}
    (stage.area.data_dir / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return stage


def test_the_credits_name_the_stage_its_author_the_tool_and_the_open_data(example_location):
    stage = _stage(
        example_location,
        {"terrain": IGN, "canopy": {**IGN, "title": "IGN LiDAR HD MNH"}, "roads": OSM, "centreline": {}},
    )
    text = credits.stage_credits(stage, "zz_acrmg_s_x_t_P.*")
    assert text.startswith(f"# {stage.config.stage.name} (T) — La Fauge (FR)\n")
    assert "- **Made by** Yi donghoon — icq4ever@gmail.com — https://studio42.kr\n" in text  # the project's [author]
    assert "- **Made with** ACR Map Generator" in text and "https://github.com/icq4ever/ACRMapGenerator" in text
    # one item per attribution: the IGN layers together, what each is used for, the licence and its link
    assert text.count("© IGN – LiDAR HD (Etalab 2.0)") == 1
    assert "IGN LiDAR HD MNH, IGN LiDAR HD MNT (50 cm): used for terrain, trees." in text
    assert "Licence: ODbL 1.0. https://www.openstreetmap.org/copyright" in text
    assert "(zz_acrmg_s_x_t_P.*)" in text and "TERMS.md" in text
    assert "|" not in text  # no tables: it reads as plain text too


def test_the_design_licence_is_named_when_the_project_has_one(example_location):
    stage = _stage(example_location)
    project = stage.path.parent.parent
    assert stage_mod.read_project_licence(project) == "CC BY-SA 4.0"  # the example's
    assert stage_mod.set_project_licence(project, "")  # none
    assert stage_mod.read_project_licence(project) == ""
    assert "Licence:" not in credits.stage_credits(stage)
    assert stage_mod.set_project_licence(project, "CC BY-SA 4.0")
    assert not stage_mod.set_project_licence(project, "CC BY-SA 4.0")  # the same: the file is left as it is
    assert "Licence: CC BY-SA 4.0 — https://creativecommons.org/licenses/by-sa/4.0/" in credits.stage_credits(stage)
    assert "## Open data" not in credits.stage_credits(stage)  # nothing fetched yet


def test_an_unknown_licence_is_refused(example_location):
    stage = _stage(example_location)
    try:
        stage_mod.set_project_licence(stage.path.parent.parent, "All rights reserved")
    except stage_mod.StageError as e:
        assert "unknown licence" in str(e)
    else:
        raise AssertionError("an unknown licence was taken")


def test_without_the_projects_author_the_stage_files_and_no_email_when_none(example_location):
    stage = _stage(example_location)
    project = stage.path.parent.parent
    stage_mod.set_location_author(project, None)
    stage.config.source.author, stage.config.source.author_email, stage.config.source.author_url = "Someone", "", ""
    text = credits.stage_credits(stage)
    assert "- **Made by** Someone\n" in text
    assert ", by Someone." in text


def test_the_description_is_in_the_credits_and_kept_with_the_licence(example_location):
    stage = _stage(example_location)
    project = stage.path.parent.parent
    from acr_map_generator.process.route_import import replace_blocks

    path = stage_mod.location_file(project)
    block = stage_mod.project_block("Roads of the Lozère", "CC BY-SA 4.0")
    path.write_text(replace_blocks(path.read_text(encoding="utf-8"), {"project": block}), encoding="utf-8")
    stage_mod.set_project_licence(project, "CC BY 4.0")
    assert stage_mod.read_project_meta(project) == {"description": "Roads of the Lozère", "licence": "CC BY 4.0"}
    assert "\nRoads of the Lozère\n" in credits.stage_credits(stage)
    stage_mod.set_project_licence(project, "")
    assert stage_mod.read_project_meta(project) == {"description": "Roads of the Lozère"}


def test_a_new_project_starts_with_the_default_licence():
    text = stage_mod.location_text({"id": "x", "name": "X", "country": "FR"})
    import tomllib

    assert tomllib.loads(text)["project"]["licence"] == stage_mod.DEFAULT_LICENCE == "CC BY-SA 4.0"


def test_the_examples_designs_are_cc_by_sa():
    import tomllib
    import zipfile
    from pathlib import Path

    zips = list((Path(__file__).resolve().parents[1] / "examples").glob("*.zip"))
    assert zips
    for f in zips:
        with zipfile.ZipFile(f) as z:
            for name in (n for n in z.namelist() if n.endswith(".acrmg")):
                assert tomllib.loads(z.read(name).decode())["project"]["licence"] == "CC BY-SA 4.0", name


def test_install_writes_the_credits_beside_the_stages_files(example_location, tmp_path):
    stage = _stage(example_location, {"terrain": IGN})
    work = tmp_path / "work"
    install.dist_dir(work).mkdir(parents=True)
    path = install.credits_file("XT", install.dist_dir(work))
    assert path.name == "zz_acrmg_s_xt_P.CREDITS.md"  # named like the container: linked into ~mods with it
    install.write_credits("x_t", "XT", work)()
    text = path.read_text(encoding="utf-8")
    assert "(zz_acrmg_s_xt_P.*)" in text and "© IGN – LiDAR HD" in text
    assert stage.name == "x_t"


def test_the_install_page_shows_the_credits_of_a_stage_installed_with_them(example_location, tmp_path, monkeypatch):
    _stage(example_location)
    game, work = tmp_path / "game", tmp_path / "work"
    mods = install.mods_dir(game)
    mods.mkdir(parents=True)
    acr = install.stage_spec.acr_id("x", "x_t")
    install.container(acr, mods).write_bytes(b"")
    monkeypatch.setattr(install.folders, "game_dir", lambda: game)
    monkeypatch.setattr(install.folders, "work_dir", lambda: work)
    monkeypatch.setattr(install.status, "read_state", lambda work=None: {"ids": [acr]})
    row = install.stage_states([("T", "x_t")], "x", {})["T"]
    assert row["installed_at"] <= time.time() and "credits" not in row  # installed before the credits
    install.credits_file(acr, mods).write_text("# credits", encoding="utf-8")
    assert install.stage_states([("T", "x_t")], "x", {})["T"]["credits"] is True


def test_the_install_page_offers_the_stage_irs_credits_too(example_location, tmp_path, monkeypatch):
    """A stage not installed, or installed before the credits were written: its Stage IR's CREDITS.md (Build's)."""
    stage = _stage(example_location)
    monkeypatch.setattr(install.folders, "game_dir", lambda: None)
    monkeypatch.setattr(install.folders, "work_dir", lambda: None)
    ir = tmp_path / "ir"
    ir.mkdir()
    monkeypatch.setattr(install.stage_spec, "ir_folder", lambda stage_id: ir)
    monkeypatch.setattr(install.stage_spec, "ir_head", lambda ir: None)
    assert "ir_credits" not in install.stage_states([("T", "x_t")], "x", {})["T"]
    credits.write(stage, ir / credits.FILE)
    row = install.stage_states([("T", "x_t")], "x", {})["T"]
    assert row["ir_credits"] is True and "credits" not in row


def test_the_info_box_takes_short_credits():
    est = "Elevation data 18.12.2026, Republic of Estonia Land and Spatial Development Board (https://geoportaal.maaruum.ee/x)"
    assert credits.short_attribution(est) == "Elevation data, Republic of Estonia Land and Spatial Development Board"
    fr = "© IGN – BD TOPO, BD CARTO; Ministère de l'Agriculture/IGN – BCAE 2; 17.12.2026 (Etalab 2.0)"
    assert (
        credits.short_attribution(fr)
        == "© IGN – BD TOPO, BD CARTO; Ministère de l'Agriculture/IGN – BCAE 2 (Etalab 2.0)"
    )
    assert credits.short_attribution("© OpenStreetMap contributors (ODbL)") == "© OpenStreetMap contributors (ODbL)"
    assert credits.short_attribution("Data https://example.org/x, Maker") == "Data, Maker"


def test_the_info_box_names_the_project_its_author_the_tool_and_the_data(tmp_path):
    project = tmp_path / "vissi"
    project.mkdir()
    attr = [
        "Orthophoto 17.12.2026, Board (https://b.ee/l)",
        "© OpenStreetMap contributors (ODbL)",
        "Elevation data 18.12.2026, Board (https://b.ee/l)",
        "Orthophoto 18.12.2026, Board (https://b.ee/l)",
    ]
    # no project file: the tool and the data only, each maker once, sorted (the stages' order changes nothing), a
    # date of another download changes nothing
    assert (
        credits.menu_text(project, attr)
        == credits.menu_text(project, attr[::-1])
        == (
            "Made with ACR Map Generator. Data: Board: Elevation data, Orthophoto; © OpenStreetMap contributors (ODbL)."
        )
    )
    stage_mod.location_file(project).write_text(
        '[location]\nname = "Vissi"\n[author]\nname = "A. Maker"\nemail = "a@example.org"\n'
        '[project]\ndescription = """Forest roads\nof the south!"""\n',
        encoding="utf-8",
    )
    text = credits.menu_text(project, attr[2:] + ["ICGC orthophoto, CC BY 4.0", "ICGC elevation, CC BY 4.0"])
    assert text == (  # one line, its own end kept; a licence is no maker
        "Forest roads of the south! Made by A. Maker — a@example.org. Made with ACR Map Generator. "
        "Data: Board: Elevation data, Orthophoto; ICGC elevation, CC BY 4.0; ICGC orthophoto, CC BY 4.0."
    )
