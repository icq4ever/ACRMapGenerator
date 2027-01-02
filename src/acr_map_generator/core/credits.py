"""A stage's CREDITS.md: who made it, the tool, the stage design's licence and the open data's attribution, in one
file that goes with the stage (the Stage IR folder, and next to the stage's files in the game's ~mods). Written for
people: Markdown that reads as plain text too (no tables)."""

from __future__ import annotations

import re
from pathlib import Path

from . import manifest
from .stage import LICENCES, PERSONAL, Stage, read_location_author, read_project_licence, read_project_meta

FILE = "CREDITS.md"
TERMS_URL = f"{manifest.TOOL_URL}/blob/main/TERMS.md"

# what a layer kind is used for, in the list of open data (kinds not listed: their own name)
USES = {
    "terrain": "terrain",
    "terrain_fine": "terrain",
    "terrain_vista": "distant terrain",
    "terrain_beyond": "terrain beyond the border",
    "canopy": "trees",
    "tree_heights": "trees",
    "tree_heights_roofs": "trees",
    "pointcloud": "road surface and side roads",
    "imagery": "ground colour",
    "landcover": "ground cover",
    "landuse": "fields, meadows and forest on the ground",
    "roads": "finding the route",
    "structures": "telling the bridges and tunnels",
}


def _author(stage: Stage, project: Path) -> dict:
    """The project's [author], else the stage file's [source] author: {name, email?, url?} ({} without a name)."""
    a = read_location_author(project)
    if a.get("name"):
        return a
    s = stage.config.source
    return {k: v for k, v in (("name", s.author), ("email", s.author_email), ("url", s.author_url)) if v}


def open_data(layers: dict) -> list[dict]:
    """The open data of a stage, one item per attribution (layers that share one are listed together): {attribution,
    title, used_for, licence?, url?}."""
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
    return [
        {"attribution": attribution, "title": ", ".join(sorted(e["titles"])), "used_for": e["uses"]}
        | {k: e[k] for k in ("licence", "url") if e[k]}
        for attribution, e in sorted(by.items())
    ]


def _open_data(layers: dict) -> list[str]:
    """open_data as CREDITS.md lists it: the attribution, the data and what it is used for, the licence and its link."""
    out = []
    for e in open_data(layers):
        item = f"- **{e['attribution']}**  \n  {e['title']}: used for {', '.join(e['used_for'])}."
        if "licence" in e or "url" in e:
            item += "  \n  " + " ".join(
                x for x in (f"Licence: {e['licence']}." if "licence" in e else "", e.get("url", "")) if x
            )
        out.append(item)
    return out


def short_attribution(text: str, dates: bool = False) -> str:
    """An attribution as the game's info box gives it: names of the data and their makers, without links or the date
    the data was fetched ("Elevation data 18.12.2026, Board (https://...)" -> "Elevation data, Board"); with dates,
    the date kept, as a licence that asks for it wants it wherever the data is credited (Estonia's)."""
    t = re.sub(r"\s*\(https?://[^)]*\)", "", text)
    t = re.sub(r"\bhttps?://[^\s,;)]+", "", t)
    if not dates:
        t = re.sub(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b", "", t)
    t = re.sub(r"\s+([,;])", r"\1", t)
    t = re.sub(r"[,;]\s*(?=\()", " ", t)  # a separator the date stood after: "BCAE 2; 17.12.2026 (Etalab 2.0)"
    t = re.sub(r"[,;]\s*(?=[,;]|$)", "", t)
    return re.sub(r"\s{2,}", " ", t).strip(" ,;")


_LICENCE = re.compile(r"(?i)\b(cc|odbl|etalab|licen[cs]e|ogl|public domain)\b")


def _by_maker(items: list[str]) -> list[str]:
    """Data of one maker named once: "Elevation data, Board" and "Orthophoto, Board" -> "Board: Elevation data,
    Orthophoto", in the place of the first. A last part that reads as a licence ("© ICGC, CC BY 4.0") is no maker."""

    def split(s: str) -> tuple[str, str] | None:
        m = re.fullmatch(r"([^;©]+), ([^,;©]+)", s)
        return (m.group(1), m.group(2)) if m and not _LICENCE.search(m.group(2)) else None

    makers: dict[str, list[str]] = {}
    for s in items:
        if dm := split(s):
            makers.setdefault(dm[1], []).append(dm[0])
    out: list[str] = []
    for s in items:
        dm = split(s)
        if dm and len(makers[dm[1]]) > 1:
            joined = f"{dm[1]}: {', '.join(makers[dm[1]])}"
            if joined not in out:
                out.append(joined)
        else:
            out.append(s)
    return out


def menu_text(project: Path, attributions: list[str]) -> str:
    """The location's info box in the game's menu (DT_TracksLocations HistoryAndTrivia), one text for all its stages:
    the project's description, who made it (as CREDITS.md: name, email, url), the tool, then the open data's credit
    (attributions: its stages' Stage IRs' sources.attribution), short and sorted, so the stages' order changes nothing
    (the full credit is in CREDITS.md). One paragraph: the game's box is not known to break lines."""
    return info_text(read_project_meta(project).get("description") or "", [read_location_author(project)], attributions)


def info_text(description: str, authors: list[dict], attributions: list[str]) -> str:
    """menu_text's words, from what a project or a stage pack gives of them."""

    def sentence(s: str) -> str:
        s = " ".join(s.split())
        return s if not s or s[-1] in ".!?…" else s + "."

    parts = []
    if description:
        parts.append(sentence(description))
    for author in authors:
        if author.get("name"):
            who = " — ".join(author[k] for k in ("name", "email", "url") if author.get(k))
            parts.append(sentence("Made by " + who))
    parts.append(sentence(manifest.TOOL_CREDIT))
    data = sorted({s for s in (short_attribution(str(a)) for a in attributions if a) if s})
    if data:
        parts.append("Data: " + "; ".join(_by_maker(data)) + ".")
    return " ".join(p for p in parts if p)


def stage_credits(
    stage: Stage,
    files: str | None = None,
    pack: bool = False,
    email: bool = True,
    licence: str | None = None,
    licence_open: str | None = None,
) -> str:
    """The stage's CREDITS.md. files: the name pattern of the stage's files in the game (e.g. zz_acrmg_s_<id>_P.*),
    named in "Sharing this stage". pack: as it goes in a stage pack, without the app's version (pack.json has it), so
    that a new version of the app alone does not make a new revision of the stage. email: with the author's. licence: in place of
    the project's. licence_open: the one it has once its author opens it to everyone on ACRMG Hub."""
    from .paths import app_version

    project = stage.path.parent.parent
    loc = stage.config.location
    author = _author(stage, project)
    if not email:
        author.pop("email", None)
    meta = read_project_meta(project)
    licence = read_project_licence(project) if licence is None else licence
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
    version = "" if pack else app_version()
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
    if licence_open:
        url = LICENCES.get(licence_open)
        lines.append(
            "That is while the stage is only for those who support ACRMG. Once its author opens it to everyone on ACRMG"
            f" Hub, its licence is {licence_open}" + (f" ({url})" if url else "") + ", also for whoever has it already."
        )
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
        "- In a video, a stream or pictures of the stage, write the tool and the open data above in the description.",
        *(
            [
                "- For your own use: install it and drive it. Do not pass on or upload the .acrmgpack file or the game files made from it."
            ]
            + (
                [
                    "- Once it is open to everyone, its other licence above says what you may do with the stage. The game"
                    " files (.pak, .ucas, .utoc) are not to be shared then either: they hold the game's own assets and"
                    " conflict with other mods."
                ]
                if licence_open
                else []
            )
            if licence == PERSONAL
            else [
                "- Do not share the game files (.pak, .ucas, .utoc): they hold the game's own assets and conflict with other"
                " mods. Share the stage's design or its Stage IR.",
                "- Free to share otherwise. Selling needs permission first.",
            ]
        ),
        f"- Terms of use: {TERMS_URL}",
    ]
    return "\n".join(lines) + "\n"


HASHTAGS = "#AssettoCorsaRally #ACRMG #ACRMapGenerator"


def video_text(stage: Stage) -> str:
    """The stage's credits for a video's, a stream's or pictures' description (#438): a few plain lines to paste, short
    as the game's info box gives them (each maker named once, the dates a licence asks for kept; each licence's link
    once), the full
    credit staying in CREDITS.md; then hashtags. The author by name and website, not email: a description is read by
    many. No Markdown, and no angle brackets: YouTube refuses them in a description."""
    project = stage.path.parent.parent
    loc = stage.config.location
    author = _author(stage, project)
    licence = read_project_licence(project)
    place = f"{loc.name} ({loc.country})" if loc.country else loc.name
    lines = [f"{stage.config.stage.name}, {place}: a rally stage for Assetto Corsa Rally."]
    if author:
        lines.append("Made by " + " — ".join(author[k] for k in ("name", "url") if author.get(k)))
    lines.append(f"{manifest.TOOL_CREDIT}, an open-source tool: {manifest.TOOL_URL}")
    if licence:
        url = LICENCES.get(licence)
        lines.append(f"Stage design: {licence}" + (f" {url}" if url else ""))
    osm = "© OpenStreetMap contributors (ODbL)"  # the route's, always
    full = [
        str(x["attribution"]) for x in (manifest.load(stage.area).get("layers") or {}).values() if x.get("attribution")
    ]
    full = [a for a in full if "openstreetmap" not in a.lower()]
    data = _by_maker(sorted({s for s in (short_attribution(a, dates=True) for a in full) if s}))
    links = sorted({u for a in full for u in re.findall(r"\((https?://[^)\s]+)\)", a)})
    lines.append("Data: " + "; ".join([osm, *data]) + "." + (" Licence: " + " ".join(links) if links else ""))
    lines += ["", HASHTAGS]
    return "\n".join(re.sub(r"[<>]", "", s) for s in lines) + "\n"


def write(stage: Stage, path: Path, files: str | None = None) -> Path:
    path.write_text(stage_credits(stage, files), encoding="utf-8", newline="\n")
    return path
