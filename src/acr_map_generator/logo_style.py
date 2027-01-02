"""The style of a location's generated logo in the game's menu: the builder's rally plate (scripts/menu-location-logos.ps1)
drawn on one of its backgrounds, builder/assets/rally-plate/banner-round-<style>.png, with "RALLY" and the location's
name. A location with a logo.png of its own (export.menu_images) shows that instead: put in the plate of the style
(scripts/location-logo-frame.ps1, with or without the ACRMG band), or fitted as it is (scripts/location-logo-png.ps1).

The choices are the project's, saved in its file's [location]: logo_style (without one, DEFAULT), logo_frame and
logo_tag (written only when false; both on by default), and logo_zoom, logo_x, logo_y (the image in the plate made
larger or smaller, moved and turned: logo_rotate; written only when not 1, 0, 0, 0), and logo_background (#rrggbb behind its transparent parts; without
one, the style's plate colour). Install passes them to the builder (gen-ir-spec.ps1 -LogoStyle, -LogoFrame,
-LogoNoTag, -LogoZoom, -LogoOffsetX, -LogoOffsetY, -LogoBackground), and logo_text, logo_text_colour ("RALLY" and the
location's name over it, white or black: -LogoText, -LogoTextColour) and logo_text_y (the text moved down by pixels
of the plate: -LogoTextOffsetY). An own logo and these choices can be kept as one of "my templates" in the app's
data folder, to use for other locations (save_template, apply_template). The car's rally plates follow the style;
the door's wide banner has a border in its rim colour unless [location] plate_border is false (-PlateNoBorder).

What 7 · Menu changes waits in the project's _menu_draft/ until the project is saved (save_draft, from the app's Save,
with the menu's pictures: menu_pictures.save_draft): logo.json with the [location] lines written (_set) and the images
chosen ("chosen", kept there as logo.png and plate.png) or taken away ("removed"). The app shows the draft over what
is saved (draft=True); install, its status and the build use what is saved.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

from . import chosen_image
from .core.english import in_english

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULT = "charcoal-gold"
# style -> its name in English (the app's locales name them too: menu.logo.style.<style>); the order the app shows
STYLES: dict[str, str] = {
    "charcoal-gold": "Charcoal and gold",
    "green-gold": "Green and gold",
    "navy-white": "Navy and white",
    "petrol-white": "Petrol and white",
    "burgundy-gold": "Burgundy and gold",
    "maroon-white": "Maroon and white",
    "charcoal-orange": "Charcoal and orange",
    "purple-gold": "Purple and gold",
    "brown-gold": "Brown and gold",
    "slate-white": "Slate and white",
    "orange-white": "Orange and white",
}


def check(choice: str) -> str:
    """A choice as kept: one of STYLES; ValueError otherwise."""
    if choice in STYLES:
        return choice
    raise ValueError(f"logo style {choice!r}: one of {', '.join(STYLES)}")


def style(location: dict) -> str:
    """The style a location's logo gets: its [location] logo_style, or DEFAULT."""
    return check(location.get("logo_style") or DEFAULT)


def own_used(location: dict) -> bool:
    """Whether an own logo.png, if there is one, is used: [location] logo_own is false when a style was picked over it
    (the image is kept, Install passes -NoOwnLogo)."""
    return location.get("logo_own", True) is not False


def frame_style(location: dict) -> str:
    """The style whose frame an own logo is put in: [location] logo_frame_style (picked in the image's editor, apart
    from the style tiles), else the logo's style."""
    fs = location.get("logo_frame_style")
    return fs if fs in STYLES else style(location)


def install_style(location: dict) -> str:
    """The style Install passes (-LogoStyle): the frame's while an own logo is used in the plate, else the logo's. The
    car's rally plates follow it."""
    if own_used(location) and location.get("logo_frame", True) is not False and location.get("logo_frame_style"):
        return frame_style(location)
    return style(location)


def location_keys(project: Path, draft: bool = False) -> dict:
    """The project file's [location] keys of the logo, the rally plates and the own tile's crop (logo_*, plate_*,
    tile_*: menu_pictures.py), as they are saved (draft: with 7 · Menu's draft over them)."""
    return {k: v for k, v in _location(project, draft).items() if k.startswith(("logo_", "plate_", "tile_"))}


def write_own_used(project: Path, used: bool) -> bool:
    """Use the own logo.png (the key goes) or the style picked over it (logo_own = false); True when the file changed."""
    line = None if used else "logo_own = false  # a style picked over the own logo.png, which is kept\n"
    return _set(project, {"logo_own": line})


def write_frame_style(project: Path, choice: str) -> bool:
    """Keep the own logo's frame style in the project file's [location] (logo_frame_style); True when it changed."""
    choice = check(choice)
    return _set(project, {"logo_frame_style": f'logo_frame_style = "{choice}"  # the frame the own logo is put in\n'})


ZOOM_MIN = 0.1  # the image in the plate at least this share of covering it (smaller: the background around it)
ZOOM_MAX = 8.0  # and at most this much larger
TEXT_Y_MAX = 150.0  # the text moved up or down at most these pixels of the 800x352 plate
OFFSET_MAX = 4.0  # its centre moved at most this many times the plate's inside (the builder holds it covering anyway)


def _num(v, default: float, lo: float, hi: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, x)) if x == x else default  # NaN: the default


def frame_options(location: dict) -> dict:
    """How an own logo is shown: frame (put in the plate) and tag (with its ACRMG band), from [location] logo_frame
    and logo_tag, both on without them; zoom (ZOOM_MIN to ZOOM_MAX, 1: covering the plate), x and y (the centre moved by a share of the plate's
    inside), from logo_zoom, logo_x and logo_y; rotate (degrees, clockwise), from logo_rotate; background (#rrggbb, None: the style's plate colour), from
    logo_background; text ("RALLY" and the name over it) and text_colour (white or black), from logo_text and
    logo_text_colour."""
    bg = location.get("logo_background")
    return {
        "frame": location.get("logo_frame", True) is not False,
        "tag": location.get("logo_tag", True) is not False,
        "zoom": _num(location.get("logo_zoom", 1), 1.0, ZOOM_MIN, ZOOM_MAX),
        "x": _num(location.get("logo_x", 0), 0.0, -OFFSET_MAX, OFFSET_MAX),
        "y": _num(location.get("logo_y", 0), 0.0, -OFFSET_MAX, OFFSET_MAX),
        "rotate": _num(location.get("logo_rotate", 0), 0.0, -180.0, 180.0),
        "background": bg.lower() if isinstance(bg, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", bg) else None,
        "text": location.get("logo_text") is True,
        "text_colour": "black" if location.get("logo_text_colour") == "black" else "white",
        "text_y": _num(location.get("logo_text_y", 0), 0.0, -TEXT_Y_MAX, TEXT_Y_MAX),
    }


def plate_border(location: dict) -> bool:
    """Whether the door's rally plate banner has its border in the style's rim colour: [location] plate_border, on
    without it."""
    return location.get("plate_border", True) is not False


def write_plate_border(project: Path, border: bool) -> bool:
    """Keep plate_border in the project file's [location] (on: the key goes); True when the file changed."""
    line = None if border else "plate_border = false  # the door's rally plate banner without its border\n"
    return _set(project, {"plate_border": line})


# own images of the car's plates, apart from the logo: part -> what it is (the project's <part>.png, [location] <part>_*).
# The round sticker is the location's logo, an own one too: only the door's wide banner has one of its own
PARTS = {"plate": "the door banner's image"}
# the builder's option keys (gen-ir-spec.ps1 -PlateOptions, "key=value;...") and their defaults
PART_DEFAULTS = {"tag": True, "zoom": 1.0, "x": 0.0, "y": 0.0, "rotate": 0.0, "background": None,
                 "text": False, "text_colour": "white", "text_y": 0.0}  # fmt: skip


def _part(part: str) -> str:
    if part not in PARTS:
        raise ValueError(f"{part!r}: one of {', '.join(PARTS)}")
    return part


def part_options(location: dict, part: str) -> dict:
    """How an own image of the car's plates is shown, from [location] <part>_* (as frame_options; always in its frame),
    and style: the frame's, <part>_style or else the logo's install_style."""
    prefix = f"{_part(part)}_"
    o = frame_options({"logo_" + k[len(prefix) :]: v for k, v in location.items() if k.startswith(prefix)})
    o["frame"] = True
    st = location.get(f"{part}_style")
    o["style"] = st if st in STYLES else install_style(location)
    return o


def part_args(location: dict, part: str) -> str:
    """The builder's -PlateOptions: "key=value;..." of the options that are not the default, and the
    style."""
    o = part_options(location, part)
    out = [f"style={o['style']}"]
    for k, d in PART_DEFAULTS.items():
        v = o[k]
        if v is None or v == d or (k in ("text_colour", "text_y") and not o["text"]):
            continue
        out.append(f"{k}={str(v).lower() if isinstance(v, bool) else v}")
    return ";".join(out)


SPEC_NAMES = {"tag": "Tag", "style": "Style", "zoom": "Zoom", "x": "OffsetX", "y": "OffsetY",
              "rotate": "Rotate", "background": "Background", "text": "Text", "text_colour": "TextColour",
              "text_y": "TextOffsetY"}  # fmt: skip


def part_spec(args: str) -> dict:
    """part_args as gen-ir-spec.ps1 writes them into the spec's Location.Plate (without Png)."""
    out: dict = {}
    for kv in filter(None, args.split(";")):
        k, v = kv.split("=", 1)
        if v in ("true", "false"):
            out[SPEC_NAMES[k]] = v == "true"
        elif k in ("style", "background", "text_colour"):
            out[SPEC_NAMES[k]] = v
        else:
            out[SPEC_NAMES[k]] = float(v)
    return out


def part_file(project: Path, part: str, draft: bool = False) -> Path | None:
    """The project's own image of a plate (<part>.png), if there is one (draft: 7 · Menu's draft over it)."""
    return _image(project, f"{_part(part)}.png", draft)


def write_part(project: Path, part: str, style: str | None = None, **opts) -> bool:
    """Keep how an own plate image is shown (write_frame's options) and its frame's style; True when it changed."""
    changed = write_frame(project, **{"frame": True, "tag": True, **opts}, part=_part(part))
    if style is not None:
        line = f'{part}_style = "{check(style)}"  # the frame of {PARTS[part]}\n'
        changed = _set(project, {f"{part}_style": line}) or changed
    return changed


def save_part(project: Path, part: str, src: Path | None = None, data_url: str | None = None) -> Path:
    """An image chosen for a plate, into the draft as <part>.png (as save_own / save_own_png)."""
    name = f"{_part(part)}.png"
    return save_own_png(project, data_url, name) if data_url else save_own(project, src, name)


def remove_part(project: Path, part: str) -> bool:
    """Take a plate's own image away and its keys (the style's banner is used again), into the draft; True when
    there was one."""
    keys = _location(project, draft=True)
    _set(project, {k: None for k in keys if k.startswith(f"{_part(part)}_") and k != "plate_border"})
    return _drop_image(project, f"{_part(part)}.png")


def plates_key(project: Path | None, loc: dict | None = None, draft: bool = True) -> str:
    """What the car's plates are drawn from (the style, the border, the own logo in use as the round sticker, each own
    image's file, time and options); loc: the project's [location] as read, if it was; draft: as 7 · Menu shows it."""
    if project is None:
        return ""
    loc = _location(project, draft) if loc is None else loc
    parts = [install_style(loc), str(plate_border(loc))]
    own = own_logo(project, draft)
    parts.append(f"{own}:" + own_key(own, frame_style(loc), frame_options(loc)) if own and own_used(loc) else "-")
    for part in PARTS:
        f = part_file(project, part, draft)
        parts.append(f"{f}:{f.stat().st_mtime}:{part_args(loc, part)}" if f else "-")
    return "|".join(parts)


def _own_copy(image: str | Path, folder: Path) -> str:
    """A copy of one of the project's images in a preview's temporary folder, to draw from: PowerShell takes seconds,
    and a Save meanwhile moves the image out of the draft (or cannot, the file being read)."""
    folder.mkdir(exist_ok=True)
    return str(shutil.copyfile(image, folder / Path(image).name))


def plate_previews(
    builder: Path, name: str, style: str = DEFAULT, border: bool = True, project: Path | None = None, draft: bool = True
) -> dict[str, str]:
    """The car's rally plate banners with this location name, as the builder draws them (scripts/rally-plates.ps1),
    with the project's own logo in use as the round sticker and its own door banner image if any: {"round": ...,
    "wide": ...} PNG data URLs."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        loc = {"Row": "Preview", "Name": name, "Plates": True, "LogoStyle": check(style)}
        if not border:
            loc["PlateBorder"] = False
        if project is not None:
            loc.update(logo_spec(project, draft))
            if "LogoPng" in loc:
                loc["LogoPng"] = _own_copy(loc["LogoPng"], tmp_dir / "own")
            f = part_file(project, "plate", draft)
            if f is not None:
                loc["Plate"] = {
                    "Png": _own_copy(f, tmp_dir / "own"),
                    **part_spec(part_args(_location(project, draft), "plate")),
                }
        (tmp_dir / "spec.json").write_text(json.dumps({"Location": loc}, ensure_ascii=False), encoding="utf-8")
        out = tmp_dir / "out"
        _pwsh(["-File", str(builder / "scripts" / "rally-plates.ps1"), "-Specs", str(tmp_dir / "spec.json"),
               "-Out", str(out)], "drawing the rally plates")  # fmt: skip
        return {
            k: "data:image/png;base64," + base64.b64encode((out / f"Preview.{k}.png").read_bytes()).decode("ascii")
            for k in ("round", "wide")
        }


def logo_spec(project: Path, draft: bool = True) -> dict:
    """The own logo in use as gen-ir-spec.ps1 writes it into the spec's Location (LogoPng and, put in the plate,
    LogoFrame with its Logo* options); {} without one. draft: as 7 · Menu shows it."""
    loc = _location(project, draft)
    own = own_logo(project, draft)
    if own is None or not own_used(loc):
        return {}
    o = frame_options(loc)
    out: dict = {"LogoPng": str(own)}
    if o["frame"]:
        out.update(LogoFrame=True, LogoTag=o["tag"], LogoZoom=o["zoom"], LogoOffsetX=o["x"], LogoOffsetY=o["y"],
                   LogoRotate=o["rotate"])  # fmt: skip
        if o["text"]:
            out.update(LogoText=True, LogoTextColour=o["text_colour"], LogoTextOffsetY=o["text_y"])
        if o["background"]:
            out["LogoBackground"] = o["background"]
    return out


def plate_colour(builder: Path, style: str) -> str:
    """The style's plate colour (builder/assets/rally-plate/styles.json): behind an own logo's transparent parts unless
    another is picked."""
    styles = json.loads((builder / "assets" / "rally-plate" / "styles.json").read_text(encoding="utf-8"))
    return styles[check(style)]["plate"]


def _location(project: Path, draft: bool = False) -> dict:
    """The project file's [location] as saved (draft: with 7 · Menu's draft lines over it)."""
    from .core.stage import location_file

    path = location_file(project)
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    if draft and (lines := read_draft(project)["lines"]) and "[location]\n" in text:
        text = _apply(text, lines)
    return tomllib.loads(text).get("location") or {}


def read_frame(project: Path, draft: bool = True) -> dict:
    """The project file's frame_options (draft: as 7 · Menu shows them)."""
    return frame_options(_location(project, draft))


def read(project: Path, draft: bool = True) -> str:
    """The project file's choice (DEFAULT when none is written; draft: as 7 · Menu shows it)."""
    return str(_location(project, draft).get("logo_style") or DEFAULT)


def write(project: Path, choice: str) -> bool:
    """Keep the choice in the project file's [location] (DEFAULT: the key goes); True when the file changed."""
    choice = check(choice)
    line = f'logo_style = "{choice}"  # the generated menu logo\'s style (default: {DEFAULT})\n'
    return _set(project, {"logo_style": None if choice == DEFAULT else line})


def write_frame(
    project: Path,
    frame: bool,
    tag: bool,
    zoom: float = 1.0,
    x: float = 0.0,
    y: float = 0.0,
    background: str | None = None,
    rotate: float = 0.0,
    text: bool = False,
    text_colour: str = "white",
    text_y: float = 0.0,
    part: str = "logo",
) -> bool:
    """Keep frame_options in the project file's [location] (on, 1, 0 and None: the key goes); True when the file
    changed. A background that is not #rrggbb is refused. part: the logo's keys (logo_*) or an own image's of the
    car's plates (PARTS: plate_*)."""
    if background and not re.fullmatch(r"#[0-9a-fA-F]{6}", background):
        raise ValueError(f"logo background {background!r}: #rrggbb")
    if text_colour not in ("white", "black"):
        raise ValueError(f"logo text colour {text_colour!r}: white or black")
    o = frame_options({"logo_zoom": zoom, "logo_x": x, "logo_y": y, "logo_rotate": rotate, "logo_text_y": text_y})
    text_y = round(o["text_y"], 1)
    zoom, x, y, rotate = round(o["zoom"], 4), round(o["x"], 4), round(o["y"], 4), round(o["rotate"], 2)
    lines: dict[str, str | None] = {
        "logo_frame": None
        if frame
        else "logo_frame = false  # an own logo.png fitted as it is, not put in the plate\n",
        "logo_tag": None if tag else "logo_tag = false  # an own logo.png put in the plate without its ACRMG band\n",
        "logo_zoom": None if zoom == 1 else f"logo_zoom = {zoom}  # the own logo's size, 1: covering the plate\n",
        "logo_x": None if x == 0 else f"logo_x = {x}  # the own logo's centre moved right, by the plate's width\n",
        "logo_y": None if y == 0 else f"logo_y = {y}  # the own logo's centre moved down, by the plate's height\n",
        "logo_rotate": None if rotate == 0 else f"logo_rotate = {rotate}  # the own logo turned clockwise, degrees\n",
        "logo_background": None
        if not background
        else f'logo_background = "{background.lower()}"  # behind the own logo\'s transparent parts\n',
        "logo_text": "logo_text = true  # RALLY and the location's name over the own logo\n" if text else None,
        "logo_text_colour": 'logo_text_colour = "black"  # the text over the own logo\n'
        if text and text_colour == "black"
        else None,
        "logo_text_y": f"logo_text_y = {text_y}  # the text moved down, pixels of the plate (up when negative)\n"
        if text and text_y
        else None,
    }
    if part != "logo":
        what = PARTS[part]
        lines = {
            k.replace("logo_", f"{part}_", 1): None
            if v is None
            else v.replace("logo_", f"{part}_", 1).replace("an own logo.png", what).replace("own logo", what)
            for k, v in lines.items()
        }
    return _set(project, lines)


def _project_text(project: Path) -> tuple[Path, str]:
    from .core.stage import location_file

    path = location_file(project)
    if not path.is_file():
        raise FileNotFoundError(f"{path}: no project file: save the project first")
    text = path.read_text(encoding="utf-8")
    if "[location]\n" not in text:
        raise ValueError(f"{path}: no [location] table")
    return path, text


def _set_saved(project: Path, lines: dict[str, str | None]) -> bool:
    """Each key's line in the project file's [location], after its country (None: the key goes); True when the file
    changed."""
    path, text = _project_text(project)
    new = _apply(text, lines)
    if new == text:
        return False
    path.write_text(new, encoding="utf-8", newline="\n")
    return True


def _set(project: Path, lines: dict[str, str | None]) -> bool:
    """Each key's line, as _set_saved writes it, into 7 · Menu's draft (a line that is then what is saved goes from
    it); True when what the app shows changed."""
    _path, text = _project_text(project)
    d = read_draft(project)
    before = _apply(text, d["lines"])
    d["lines"].update(lines)
    saved = tomllib.loads(text).get("location") or {}
    for key, line in list(d["lines"].items()):
        if (tomllib.loads(_apply(text, {key: line})).get("location") or {}).get(key) == saved.get(key):
            del d["lines"][key]
    _write_draft(project, d)
    return _apply(text, d["lines"]) != before


def _apply(text: str, lines: dict[str, str | None]) -> str:
    """The project file's text with each key's line in its [location], after its country (None: the key goes)."""
    head, sep, rest = text.partition("[location]\n")
    end = re.search(r"(?m)^\[", rest)  # the next table
    body, tail = (rest[: end.start()], rest[end.start() :]) if end else (rest, "")
    for key, line in lines.items():
        body = re.sub(rf"(?m)^{key} = .*\n", "", body)
        if line is not None:
            body = re.sub(r"(?m)^(country = .*\n)", lambda m, line=line: m.group(1) + line, body, count=1)
            if line not in body:
                body = body.rstrip("\n") + "\n" + line + ("\n" if tail else "")
    return head + sep + body + tail


DRAFT_DIR = "_menu_draft"  # 7 · Menu's changes not saved yet, in the project folder (menu_pictures.py's too)
DRAFT_FILE = "logo.json"
IMAGES = ("logo.png", "plate.png")  # the project's own images the draft keeps


def read_draft(project: Path) -> dict:
    """The logo's draft: {"lines": key -> its line or None, "images": name -> "chosen" or "removed"}."""
    try:
        d = json.loads((project / DRAFT_DIR / DRAFT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"lines": dict(d.get("lines") or {}), "images": dict(d.get("images") or {})}


def _write_draft(project: Path, d: dict) -> None:
    folder = project / DRAFT_DIR
    if d["lines"] or d["images"]:
        folder.mkdir(exist_ok=True)
        (folder / DRAFT_FILE).write_text(json.dumps(d, indent=1), encoding="utf-8")
        return
    (folder / DRAFT_FILE).unlink(missing_ok=True)
    tidy_draft(project)


def tidy_draft(project: Path) -> None:
    """The draft's folder taken away once nothing is in it."""
    try:
        (project / DRAFT_DIR).rmdir()
    except OSError:
        pass


def has_draft(project: Path) -> bool:
    """Whether the logo or the plates have changes not saved yet."""
    d = read_draft(project)
    return bool(d["lines"] or d["images"])


def _image(project: Path, name: str, draft: bool) -> Path | None:
    """The project's image (name), the draft's over it if draft."""
    if draft:
        state = read_draft(project)["images"].get(name)
        if state == "removed":
            return None
        if state == "chosen" and (p := project / DRAFT_DIR / name).is_file():
            return p
    p = project / name
    return p if p.is_file() else None


def _choose_image(project: Path, name: str) -> None:
    d = read_draft(project)
    d["images"][name] = "chosen"
    _write_draft(project, d)


def _drop_image(project: Path, name: str) -> bool:
    """An image taken away, into the draft (one chosen in the draft goes); True when there was one."""
    had = _image(project, name, draft=True) is not None
    (project / DRAFT_DIR / name).unlink(missing_ok=True)
    d = read_draft(project)
    if (project / name).is_file():
        d["images"][name] = "removed"
    else:
        d["images"].pop(name, None)
    _write_draft(project, d)
    return had


def save_draft(project: Path) -> bool:
    """The logo's and the plates' changes into the project: the lines into its file, each image chosen in place of
    the project's (removed: the project's goes); the draft gone. True when there were some."""
    d = read_draft(project)
    if not (d["lines"] or d["images"]):
        return False
    if d["lines"]:
        _set_saved(project, d["lines"])
    for name, state in d["images"].items():
        src = project / DRAFT_DIR / name
        if state == "chosen" and src.is_file():
            src.replace(project / name)
        elif state == "removed":
            (project / name).unlink(missing_ok=True)
    discard_draft(project)
    return True


def discard_draft(project: Path) -> bool:
    """Drop the logo's and the plates' changes not saved; True when there were some."""
    had = has_draft(project)
    for name in IMAGES:
        (project / DRAFT_DIR / name).unlink(missing_ok=True)
    _write_draft(project, {"lines": {}, "images": {}})
    return had


COPIED_LOCAL = "_local"  # in a copy of a project from another PC (remote/): that PC's local/ images of it


def local_image(project: Path, name: str) -> Path:
    """Where a location's private menu image is, put there by hand: local/ in the app data folder; for a copy of
    another PC's project, what that PC has there."""
    from .core.stage import copied_projects
    from .export.menu_images import LOCAL

    return project / COPIED_LOCAL / name if copied_projects() else LOCAL / "locations" / project.name / name


def own_logo(project: Path, draft: bool = False) -> Path | None:
    """The location's own logo.png, as the Stage IR export takes it (export.menu_images): local/ first, then the
    project folder (draft: 7 · Menu's draft over it). With one, the style is not used."""
    p = local_image(project, "logo.png")
    return p if p.is_file() else _image(project, "logo.png", draft)


def info(project: Path | None) -> dict:
    """For the app: the choice (a choice the app does not know, the project file edited by hand, is shown as DEFAULT
    with the error; Install refuses it), every style and the location's own logo if it has one: its file and where it
    is ("project": the app put it there and can take it away; "local": put there by hand, private)."""
    choice = read(project) if project is not None else DEFAULT
    try:
        check(choice)
        error = None
    except ValueError as e:
        choice, error = DEFAULT, str(e)
    own = own_logo(project, draft=True) if project is not None else None
    opts = read_frame(project) if project is not None else frame_options({})
    where = None if own is None else ("project" if own.parent in (project, project / DRAFT_DIR) else "local")
    shown = _location(project, draft=True) if project is not None else {}
    loc = {**shown, "logo_style": choice}  # an unknown one as the default
    fstyle = frame_style(loc)
    return {
        "choice": choice,
        "own_used": own is not None and own_used(loc),
        "frame_style": fstyle,
        "default": DEFAULT,
        "error": error,
        "styles": STYLES,
        "own": str(own) if own else None,
        "own_where": where,
        "own_key": own_key(own, fstyle, opts) if own else None,
        "plate_border": plate_border(shown),
        "plates_key": plates_key(project, loc),
        **{
            part: {
                "file": str(f) if (f := part_file(project, part, True) if project is not None else None) else None,
                "key": f"{f.stat().st_mtime}|{part_args(loc, part)}" if f else None,
                **part_options(loc, part),
            }
            for part in PARTS
        },
        **opts,
    }


def own_key(own: Path, choice: str, opts: dict) -> str:
    """What the own logo's preview is drawn from: the image's time, the style and the frame options."""
    return f"{own.stat().st_mtime}|{choice}|{opts['frame']}|{opts['tag']}|{opts['zoom']}|{opts['x']}|{opts['y']}|{opts['rotate']}|{opts['background']}|{opts['text']}|{opts['text_colour']}|{opts['text_y']}"


def _pwsh(args: list[str], what: str) -> None:
    run = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )  # fmt: skip
    if run.returncode != 0:
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", run.stderr or run.stdout)  # PowerShell's colours
        raise RuntimeError(f"{what} failed: {in_english(text.strip()[-400:])}")


def save_own(project: Path, src: Path, name: str = "logo.png") -> Path:
    """The image chosen as the location's own logo, into 7 · Menu's draft as logo.png (any format Pillow reads, its
    transparency kept: chosen_image.read; name: another of the project's images); saved, it is
    <project>/logo.png, shared with the project's stages, as their files are."""
    im = chosen_image.read(src)  # first: one that cannot be read leaves no draft folder
    (project / DRAFT_DIR).mkdir(exist_ok=True)
    dst = chosen_image.save_png(im, project / DRAFT_DIR / name)
    _choose_image(project, name)
    return dst


def save_own_png(project: Path, data_url: str, name: str = "logo.png") -> Path:
    """A PNG given as a data URL (the app's drawing of an SVG), into the draft as logo.png (or name)."""
    head, _, body = data_url.partition(",")
    if head != "data:image/png;base64":
        raise ValueError("not a PNG data URL")
    data = base64.b64decode(body, validate=True)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    (project / DRAFT_DIR).mkdir(exist_ok=True)
    tmp = project / DRAFT_DIR / f"{name}.part"
    tmp.write_bytes(data)
    dst = project / DRAFT_DIR / name
    tmp.replace(dst)
    _choose_image(project, name)
    return dst


def remove_own(project: Path) -> bool:
    """Take the project's own logo.png away (the styles are used again, its frame style and logo_own go), into the
    draft; True when there was one."""
    _set(project, {"logo_own": None, "logo_frame_style": None})
    return _drop_image(project, "logo.png")


def own_preview(  # noqa: PLR0913 - every way the own logo is shown
    builder: Path,
    own: Path,
    style: str = DEFAULT,
    frame: bool = True,
    tag: bool = True,
    zoom: float = 1.0,
    x: float = 0.0,
    y: float = 0.0,
    background: str | None = None,
    rotate: float = 0.0,
    text: bool = False,
    text_colour: str = "white",
    text_y: float = 0.0,
    name: str = "",
) -> str:
    """The own logo as the builder makes the menu's 485x218 logo of it: put in the plate of the style
    (scripts/location-logo-frame.ps1) or fitted as it is (scripts/location-logo-png.ps1). A PNG data URL."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "logo.png"
        if frame:
            args = ["-File", str(builder / "scripts" / "location-logo-frame.ps1"), "-Style", check(style)]
            args += [] if tag else ["-NoTag"]
            args += ["-Zoom", repr(float(zoom)), "-OffsetX", repr(float(x)), "-OffsetY", repr(float(y))]
            args += ["-Background", background] if background else []
            args += [f"-Rotate:{float(rotate)!r}"]  # one argument: a negative value is not read as a parameter
            args += (
                ["-Text", name.upper(), "-TextColour", text_colour, f"-TextOffsetY:{float(text_y)!r}"]
                if text and name
                else []
            )
        else:
            args = ["-File", str(builder / "scripts" / "location-logo-png.ps1")]
        _pwsh([*args, "-In", _own_copy(own, Path(tmp) / "own"), "-Out", str(out)], "drawing the logo")
        return "data:image/png;base64," + base64.b64encode(out.read_bytes()).decode("ascii")


def frame_layers(builder: Path, own: Path, style: str) -> dict:
    """What the app draws the own logo in the plate from while it is moved: the image and the style's frame, band and
    inside mask (builder/assets/rally-plate), as data URLs; the app puts them together as
    scripts/location-logo-frame.ps1 does."""
    assets = builder / "assets" / "rally-plate"
    kind = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".bmp": "bmp"}.get(own.suffix.lower(), "png")

    def url(p: Path, k: str = "png") -> str:
        return f"data:image/{k};base64," + base64.b64encode(p.read_bytes()).decode("ascii")

    style = check(style)
    return {
        "image": url(own, kind),
        "frame": url(assets / f"frame-{style}.png"),
        "band": url(assets / f"band-{style}.png"),
        "mask": url(assets / "frame-mask.png"),
        "plate": plate_colour(builder, style),
        "font": url(assets / "Barlow-Bold.ttf", "font").replace("data:image/font", "data:font/ttf"),
    }


def part_layers(builder: Path, part: str, image: Path, style: str) -> dict:
    """What the app draws an own image of the door's wide banner from while it is moved: the image, the style's ACRMG
    tab (wide-tab-<style>.png) and its plate and rim colours."""
    _part(part)
    assets = builder / "assets" / "rally-plate"
    base = frame_layers(builder, image, style)
    styles = json.loads((assets / "styles.json").read_text(encoding="utf-8"))
    tab = "data:image/png;base64," + base64.b64encode((assets / f"wide-tab-{check(style)}.png").read_bytes()).decode(
        "ascii"
    )
    return {
        "image": base["image"],
        "tab": tab,
        "plate": base["plate"],
        "rim": styles[style]["rim"],
        "font": base["font"],
    }


def previews(builder: Path, name: str, styles: tuple[str, ...] = tuple(STYLES)) -> dict[str, str]:
    """Each style's logo (or those of `styles`) with this location name, as the builder draws it (scripts/menu-location-logos.ps1, run once
    for all of them): style -> PNG data URL. Needs PowerShell 7 (pwsh), as Install does."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        specs = tmp_dir / "specs"
        specs.mkdir()
        for s in styles:
            spec = {"Location": {"Row": s, "Name": name, "GenLogo": True, "LogoStyle": s}}
            (specs / f"{s}.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = tmp_dir / "out"
        run = subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
             str(builder / "scripts" / "menu-location-logos.ps1"), "-Specs", str(specs), "-Out", str(out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
        )  # fmt: skip
        if run.returncode != 0:
            raise RuntimeError(f"menu-location-logos.ps1 failed: {(run.stderr or run.stdout).strip()[-400:]}")
        return {
            s: "data:image/png;base64," + base64.b64encode((out / f"{s}.png").read_bytes()).decode("ascii")
            for s in styles
            if (out / f"{s}.png").is_file()
        }


# "My templates": an own logo kept with how it is shown, to use again for other locations. Kept in the app's data
# folder (core.paths.app_data_dir), not in a project: logo-templates/<id>/ holds logo.png, template.json (its name,
# the style and the frame options) and preview.png (the menu's logo as it was saved, with that location's name).
TEMPLATE_NAME_MAX = 60


def templates_dir() -> Path:
    from .core.paths import app_data_dir

    return app_data_dir() / "logo-templates"


def _template(tid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", tid or ""):
        raise ValueError(f"logo template {tid!r}: no such template")
    d = templates_dir() / tid
    if not (d / "template.json").is_file():
        raise FileNotFoundError(f"logo template {tid!r}: no such template")
    return d


def save_template(project: Path, name: str, preview: str | None = None) -> str:
    """The project's own logo, its style and frame options kept as a template named so (preview: the menu's logo of
    it, a PNG data URL, if the app has it drawn); its id."""
    name = " ".join(str(name).split())[:TEMPLATE_NAME_MAX]
    if not name:
        raise ValueError("a template needs a name")
    own = own_logo(project, draft=True)
    if own is None:
        raise FileNotFoundError("no own logo to keep: choose an image first")
    choice = frame_style(
        _location(project, True) | {"logo_style": read(project) if read(project) in STYLES else DEFAULT}
    )
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "template"
    root = templates_dir()
    root.mkdir(parents=True, exist_ok=True)
    tid, n = slug, 2
    while (root / tid).exists():
        tid, n = f"{slug}-{n}", n + 1
    d = root / tid
    d.mkdir()
    (d / "logo.png").write_bytes(own.read_bytes())
    if preview:
        head, _, body = preview.partition(",")
        data = base64.b64decode(body, validate=True) if head == "data:image/png;base64" else b""
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            (d / "preview.png").write_bytes(data)
    spec = {"name": name, "style": choice, **read_frame(project)}
    (d / "template.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return tid


def list_templates() -> list[dict]:
    """The templates kept, by name: {id, name, style, preview (a PNG data URL or None), and the frame options}. One
    that cannot be read is left out."""
    root = templates_dir()
    out = []
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            spec = json.loads((d / "template.json").read_text(encoding="utf-8"))
            if not (d / "logo.png").is_file():
                continue
            style = spec.get("style") if spec.get("style") in STYLES else DEFAULT
            opts = frame_options({f"logo_{k}": v for k, v in spec.items() if k not in ("name", "style")})
        except (OSError, ValueError, AttributeError):
            continue
        pv = d / "preview.png"
        preview = "data:image/png;base64," + base64.b64encode(pv.read_bytes()).decode("ascii") if pv.is_file() else None
        out.append({"id": d.name, "name": str(spec.get("name") or d.name), "style": style, "preview": preview, **opts})
    return sorted(out, key=lambda t: t["name"].casefold())


def apply_template(project: Path, tid: str) -> None:
    """A template used for the project, into 7 · Menu's draft: its image becomes the project's logo.png, its style
    and frame options the project file's."""
    d = _template(tid)
    spec = json.loads((d / "template.json").read_text(encoding="utf-8"))
    style = spec.get("style") if spec.get("style") in STYLES else DEFAULT
    o = frame_options({f"logo_{k}": v for k, v in spec.items() if k not in ("name", "style")})
    write_frame_style(project, style)
    write_own_used(project, True)
    write_frame(project, o["frame"], o["tag"], o["zoom"], o["x"], o["y"], o["background"], o["rotate"], o["text"],
                o["text_colour"], o["text_y"])  # fmt: skip
    (project / DRAFT_DIR).mkdir(exist_ok=True)
    tmp = project / DRAFT_DIR / "logo.png.part"
    tmp.write_bytes((d / "logo.png").read_bytes())
    tmp.replace(project / DRAFT_DIR / "logo.png")
    _choose_image(project, "logo.png")


def delete_template(tid: str) -> None:
    """A template taken away."""
    d = _template(tid)
    for p in d.iterdir():
        p.unlink()
    d.rmdir()
