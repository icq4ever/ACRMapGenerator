"""A stage's CREDITS.md: who made it, the tool, the stage design's licence and the open data's attribution, in one
file that goes with the stage (the Stage IR folder, and next to the stage's files in the game's ~mods). Written for
people: Markdown that reads as plain text too (no tables)."""

from __future__ import annotations

from pathlib import Path

from . import manifest
from .stage import LICENCES, Stage, read_location_author, read_project_licence, read_project_meta

FILE = "CREDITS.md"
TERMS_URL = f"{manifest.TOOL_URL}/blob/main/TERMS.md"

# what a layer kind is used for, in the list of open data (kinds not listed: their own name)
USES = {
    "terrain": "terrain",
    "terrain_fine": "terrain",
    "terrain_vista": "distant terrain",
    "canopy": "trees",
    "pointcloud": "road surface and side roads",
    "imagery": "ground colour",
    "landcover": "ground cover",
    "landuse": "fields, meadows and forest on the ground",
    "roads": "finding the route",
}


def _author(stage: Stage, project: Path) -> dict:
    """The project's [author], else the stage file's [source] author: {name, email?, url?} ({} without a name)."""
    a = read_location_author(project)
    if a.get("name"):
        return a
    s = stage.config.source
    return {k: v for k, v in (("name", s.author), ("email", s.author_email), ("url", s.author_url)) if v}


def _open_data(layers: dict) -> list[str]:
    """One item per attribution (layers that share one are listed together): the attribution, the data and what it
    is used for, the licence and its link."""
    by: dict[str, dict] = {}
    for kind, layer in layers.items():
        attribution = layer.get("attribution")
        if not attribution:
            continue
        e = by.setdefault(
            attribution, {"titles": [], "uses": [], "licence": layer.get("licence"), "url": layer.get("url")}
        )
        if layer.get("title") and layer["title"] not in e["titles"]:
            e["titles"].append(layer["title"])
        use = USES.get(kind, kind.replace("_", " "))
        if use not in e["uses"]:
            e["uses"].append(use)
    out = []
    for attribution, e in sorted(by.items()):
        item = f"- **{attribution}**  \n  {', '.join(sorted(e['titles']))}: used for {', '.join(e['uses'])}."
        if e["licence"] or e["url"]:
            item += "  \n  " + " ".join(
                x for x in (f"Licence: {e['licence']}." if e["licence"] else "", e["url"] or "") if x
            )
        out.append(item)
    return out


def stage_credits(stage: Stage, files: str | None = None) -> str:
    """The stage's CREDITS.md. files: the name pattern of the stage's files in the game (e.g. zz_acrmg_s_<id>_P.*),
    named in "Sharing this stage"."""
    from .paths import app_version

    project = stage.path.parent.parent
    loc = stage.config.location
    author = _author(stage, project)
    meta = read_project_meta(project)
    licence = read_project_licence(project)
    place = f"{loc.name} ({loc.country})" if loc.country else loc.name
    lines = [
        f"# {stage.config.stage.name} ({stage.path.parent.name.upper()}) — {place}",
        "",
        "A rally stage for Assetto Corsa Rally.",
    ]
    if meta.get("description"):
        lines += ["", meta["description"]]
    lines.append("")
    if author:
        lines.append("- **Made by** " + " — ".join(author[k] for k in ("name", "email", "url") if author.get(k)))
    version = app_version()
    lines.append(f"- **Made with** ACR Map Generator{' ' + version if version else ''} — {manifest.TOOL_URL}")

    lines += [
        "",
        "## Stage design",
        "",
        "The stage's line, timing, surfaces and placements" + (f", by {author['name']}." if author else "."),
    ]
    if licence:
        url = LICENCES.get(licence)
        lines.append(f"Licence: {licence}" + (f" — {url}" if url else ""))
    lines.append("The route follows OpenStreetMap roads: © OpenStreetMap contributors (ODbL).")

    data = _open_data(manifest.load(stage.area).get("layers") or {})
    if data:
        lines += [
            "",
            "## Open data",
            "",
            "The terrain, trees and ground come from open data. Their licences require this credit:",
            "",
        ]
        lines += data

    keep = f"Keep this file with the stage's files ({files})." if files else "Keep this file with the stage's files."
    lines += [
        "",
        "## Sharing this stage",
        "",
        f"- {keep}",
        '- Where you publish the stage, keep the credits above: the tool ("Made with ACR Map Generator" and its link),'
        " the open data and the stage's author.",
        "- Free to share. Selling needs permission first.",
        f"- Terms of use: {TERMS_URL}",
    ]
    return "\n".join(lines) + "\n"


def write(stage: Stage, path: Path, files: str | None = None) -> Path:
    path.write_text(stage_credits(stage, files), encoding="utf-8", newline="\n")
    return path
