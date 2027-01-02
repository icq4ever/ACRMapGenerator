"""The pictures of the game's menu a project gives of its own (#457, docs/menu-images.md): the location's tile and each
stage's art, and where each is cropped.

- **tile**: the location's portrait card on the main menu (406 x 737), the project's `tile.png`;
- **art**: a stage's backdrop (1325 x 922), banner (1720 x 448) and lobby picture (170 x 100), all cropped from its
  `<stage>/<stage>.art.png`.

Each slot takes the largest crop of its shape, made smaller by a zoom (1 to 8) and centred on (x, y), shares of the
image's width and height, held inside the image: the builder's MenuArt.Placed. One centre and zoom for an image, so
7 · Menu draws each crop as a frame over it. Kept in the project file's [location] (tile_zoom, tile_x, tile_y) and the
stage file's [install] art = { zoom, x, y }, written only when not the default.

Install passes the files themselves (export.menu_images.find: local/ first, then the project's) and their placement to
gen-ir-spec.ps1, so a new picture needs no new Stage IR. Without one, the template's pictures stay (Wales').

What 7 · Menu changes waits in the project's _menu_draft/ until the project is saved (save_draft, from the app's Save,
as Terrain's draft): the images chosen, and draft.json with each picture's state ("chosen", "removed") and placement.
Install uses what is saved. The folder starts with "_", so a project's zip leaves it out (core/pack.py)."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from . import chosen_image, logo_style

# kind -> the slots cropped from it: (name, width, height), as the builder's Menu.Images / MenuLocations.Tile
SLOTS = {
    "tile": (("tile", 406, 737),),
    "art": (("backdrop", 1325, 922), ("banner", 1720, 448), ("lobby", 170, 100)),
}
DEFAULT = {"zoom": 1.0, "x": 0.5, "y": 0.5}
ZOOM_MAX = 8.0
PREVIEW_SIDE = 1600  # the picture 7 · Menu moves the frames over
DRAFT_DIR = logo_style.DRAFT_DIR  # 7 · Menu's changes not saved yet, in the project folder (the logo's too)


def _kind(kind: str) -> str:
    if kind not in SLOTS:
        raise ValueError(f"{kind!r}: one of {', '.join(SLOTS)}")
    return kind


def placement(d: dict | None) -> dict:
    """zoom (1 to ZOOM_MAX), x and y (0 to 1) from a dict that may have any of them; the defaults for the others or
    for a value that is not a number."""
    out = dict(DEFAULT)
    for k, (lo, hi) in (("zoom", (1.0, ZOOM_MAX)), ("x", (0.0, 1.0)), ("y", (0.0, 1.0))):
        try:
            v = float((d or {}).get(k, out[k]))
        except (TypeError, ValueError):
            continue
        if v == v:  # NaN: the default
            out[k] = round(min(hi, max(lo, v)), 4)
    return out


def tile_placement(location: dict) -> dict:
    """The tile's placement from the project file's [location] tile_zoom, tile_x, tile_y."""
    return placement({k: location[f"tile_{k}"] for k in DEFAULT if f"tile_{k}" in location})


def art_placement(st) -> dict:
    """A stage's art placement from its stage file's [install] art (st: its core.stage.Stage; None, without a stage
    file: the default)."""
    return placement(st.config.install.art) if st is not None else dict(DEFAULT)


def write_tile(project: Path, zoom: float, x: float, y: float) -> bool:
    """Keep the tile's placement in the project file's [location] (the default: the keys go); True when it changed."""
    p = placement({"zoom": zoom, "x": x, "y": y})
    notes = {"zoom": "the tile's crop made smaller by this (1 to 8)", "x": "its centre, a share of the image's width",
             "y": "its centre, a share of the image's height"}  # fmt: skip
    return logo_style._set_saved(
        project, {f"tile_{k}": None if v == DEFAULT[k] else f"tile_{k} = {v!r}  # {notes[k]}\n" for k, v in p.items()}
    )


def art_text(text: str, zoom: float, x: float, y: float) -> str:
    """Stage-file text with [install] art set (the default: the key goes; the table goes when it has nothing else)."""
    import tomllib

    from .core.stage import install_block
    from .process.route_import import replace_blocks

    p = placement({"zoom": zoom, "x": x, "y": y})
    inst = {k: v for k, v in (tomllib.loads(text).get("install") or {}).items() if k != "art"}
    art = {k: v for k, v in p.items() if v != DEFAULT[k]}
    if art:
        inst["art"] = art
    return replace_blocks(text, {"install": install_block(inst)})


def write_art(stage_id: str, zoom: float, x: float, y: float) -> None:
    """Keep a stage's art placement in its stage file's [install] (through the app's one stage-file lock)."""
    from .core.stage import edit_stage_file, stage_file_for

    edit_stage_file(stage_file_for(stage_id), lambda text: art_text(text, zoom, x, y))


def tile_file(project: Path) -> Path:
    """Where the project's own tile is kept."""
    return project / "tile.png"


def art_file(stage_file: Path) -> Path:
    """Where a stage's own art is kept: beside its stage file, <stage>.art.png."""
    return stage_file.with_name(f"{stage_file.stem}.art.png")


def found(kind: str, project: Path, stage_file: Path | None = None) -> tuple[Path, str] | None:
    """The picture Install uses and where it is: (path, "local") from local/ in the app data folder (put there by hand,
    private), else (path, "project"); None: the template's. stage_file: the stage's, for its art."""
    if _kind(kind) == "tile":
        name, own = "tile.png", tile_file(project)
    else:
        if stage_file is None:
            raise ValueError("a stage's art needs its stage file")
        name, own = art_file(stage_file).name, art_file(stage_file)
    for p, origin in ((logo_style.local_image(project, name), "local"), (own, "project")):
        if p.is_file():
            return p, origin
    return None


def for_stage(st) -> tuple[Path | None, dict]:
    """A stage's art as Install passes it (st: its core.stage.Stage): (its file or None, its placement)."""
    from .core.stage import project_of

    hit = found("art", project_of(st.path), st.path)
    return (hit[0] if hit else None), art_placement(st)


def save(dst: Path, src: Path | None = None, data_url: str | None = None) -> Path:
    """An image chosen as a menu picture, kept as dst: an 8-bit RGB PNG (what the builder reads), at most
    chosen_image.MAX_SIDE on its longer side. src: a file chosen_image.read reads; data_url: a PNG the app drew (an
    SVG)."""
    from PIL import Image

    if data_url is not None:
        head, _, body = data_url.partition(",")
        if head != "data:image/png;base64":
            raise ValueError("not a PNG data URL")
        im = Image.open(io.BytesIO(base64.b64decode(body, validate=True)))
        im.thumbnail((chosen_image.MAX_SIDE, chosen_image.MAX_SIDE), Image.Resampling.LANCZOS)
    else:
        im = chosen_image.read(src)
    if im.has_transparency_data:
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, (0, 0, 0))  # transparent parts black: the game's pictures are opaque
        flat.paste(im, mask=im.getchannel("A"))
        im = flat
    return chosen_image.save_png(im.convert("RGB"), dst)


def remove(path: Path) -> bool:
    """Take a menu picture away (the template's is used again); True when there was one."""
    if path.is_file():
        path.unlink()
        return True
    return False


def preview(path: Path) -> dict:
    """The picture for 7 · Menu to move the frames over: {url (a JPEG data URL, at most PREVIEW_SIDE), w, h (the
    image's own size), key (changes with the file)}."""
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
        small = im.convert("RGB")
        small.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        small.save(buf, format="JPEG", quality=85)
    st = path.stat()
    return {
        "url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
        "w": w,
        "h": h,
        "key": f"{st.st_mtime_ns}:{st.st_size}",
    }


def crop(sw: int, sh: int, w: int, h: int, p: dict) -> tuple[float, float, float, float]:
    """The crop of a w x h slot in an sw x sh image placed by p: (x, y, width, height) in the image's pixels, as the
    builder's MenuArt.Placed takes it."""
    p = placement(p)
    ta, sa = w / h, sw / sh
    cw, ch = (sh * ta, sh) if sa > ta else (sw, sw / ta)
    cw, ch = cw / p["zoom"], ch / p["zoom"]
    x = min(max(p["x"] * sw - cw / 2, 0), sw - cw)
    y = min(max(p["y"] * sh - ch / 2, 0), sh - ch)
    return x, y, cw, ch


def args(kind: str, path: Path | None, p: dict) -> list[str]:
    """gen-ir-spec.ps1's arguments for a picture: -TilePng / -ArtPng with the file, or none (the template's even when
    the Stage IR still has a copy), and its placement where not the default."""
    name = {"tile": "Tile", "art": "Art"}[_kind(kind)]
    if path is None:
        return [f"-{name}Png", "none"]
    out = [f"-{name}Png", str(path)]
    p = placement(p)
    for k in DEFAULT:
        if p[k] != DEFAULT[k]:
            out.append(f"-{name}{k.capitalize()}:{p[k]!r}")  # one argument: as the logo's
    return out


def spec_changed(block: dict, kind: str, path: Path | None, p: dict) -> bool:
    """Whether an installed spec shows another picture than the project's (path, None: the template's) or crops it
    another way. block: the spec's Menu (art) or Location (tile)."""
    name = {"tile": "Tile", "art": "Art"}[_kind(kind)]
    got = block.get(f"{name}Png")
    if path is None:
        return bool(got)
    if not got:
        return True
    have = placement({k: block[f"{name}{k.capitalize()}"] for k in DEFAULT if f"{name}{k.capitalize()}" in block})
    if have != placement(p):
        return True
    try:
        return Path(got).read_bytes() != path.read_bytes()
    except OSError:
        return True


# --- 7 · Menu's changes not saved yet: <project>/_menu_draft/ (draft.json and the images chosen) ---


def _entry_key(kind: str, stage_id: str | None) -> str:
    if _kind(kind) == "art" and not stage_id:
        raise ValueError("a stage's art needs its stage")
    return "tile" if kind == "tile" else f"art:{stage_id}"


def _draft_image(project: Path, key: str) -> Path:
    return project / DRAFT_DIR / (key.replace(":", "_") + ".png")


def read_draft(project: Path) -> dict:
    """The draft's entries: "tile" or "art:<stage id>" -> {image: "chosen", "removed" or None, placement}."""
    try:
        return json.loads((project / DRAFT_DIR / "draft.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_draft(project: Path, d: dict) -> None:
    folder = project / DRAFT_DIR
    if not d:  # the pictures' files go; the logo's draft stays (logo_style.read_draft)
        for f in (folder / "draft.json", folder / "tile.png", *folder.glob("art_*.png")):
            f.unlink(missing_ok=True)
        logo_style.tidy_draft(project)
        return
    folder.mkdir(exist_ok=True)
    (folder / "draft.json").write_text(json.dumps(d, indent=1), encoding="utf-8")


def has_draft(project: Path) -> bool:
    """Whether 7 · Menu has changes not saved yet: its pictures', the logo's or the plates' (logo_style.has_draft)."""
    return bool(read_draft(project)) or logo_style.has_draft(project)


def draft_choose(
    project: Path, kind: str, stage_id: str | None, src: Path | None = None, data_url: str | None = None
) -> dict:
    """An image chosen, into the draft (kept as save keeps it), its placement the default, which it returns."""
    key = _entry_key(kind, stage_id)
    (project / DRAFT_DIR).mkdir(exist_ok=True)
    try:
        save(_draft_image(project, key), src=src, data_url=data_url)
    except Exception:
        logo_style.tidy_draft(project)  # not an image: no empty draft folder left
        raise
    d = read_draft(project)
    d[key] = {"image": "chosen", "placement": dict(DEFAULT)}
    _write_draft(project, d)
    return dict(DEFAULT)


def draft_place(project: Path, kind: str, stage_id: str | None, p: dict) -> dict:
    """A picture's placement, into the draft; the entry goes when it is then what is saved. Returns the placement."""
    key = _entry_key(kind, stage_id)
    p = placement(p)
    d = read_draft(project)
    e = d.get(key) or {"image": None}
    e["placement"] = p
    if e.get("image") is None and p == _saved_placement(project, kind, stage_id):
        d.pop(key, None)
    else:
        d[key] = e
    _write_draft(project, d)
    return p


def draft_remove(project: Path, kind: str, stage_id: str | None) -> None:
    """A picture taken away, into the draft (an image chosen in the draft goes too)."""
    key = _entry_key(kind, stage_id)
    _draft_image(project, key).unlink(missing_ok=True)
    d = read_draft(project)
    d[key] = {"image": "removed", "placement": dict(DEFAULT)}
    _write_draft(project, d)


def draft_follow(project: Path, old_id: str, new_id: str) -> None:
    """A stage's id changed (it or its location renamed: core.stage): what the draft has of its art goes on under the
    new one, or Save would leave it out as a stage no longer there."""
    d = read_draft(project)
    old, new = f"art:{old_id}", f"art:{new_id}"
    if old not in d:
        return
    image = _draft_image(project, old)
    if image.is_file():
        image.replace(_draft_image(project, new))
    d[new] = d.pop(old)
    _write_draft(project, d)


def discard_draft(project: Path) -> bool:
    """Drop 7 · Menu's changes not saved, the logo's and the plates' too; True when there were some."""
    had = has_draft(project)
    _write_draft(project, {})
    logo_style.discard_draft(project)
    return had


def _saved_placement(project: Path, kind: str, stage_id: str | None, st=None) -> dict:
    """What is saved of a picture's placement. st: the stage, when the caller has it read (else read here)."""
    from .core.stage import load_stage, read_location

    if kind != "art":
        return tile_placement(read_location(project) or {})
    if st is None and stage_id is not None:
        try:
            st = load_stage(stage_id)
        except FileNotFoundError:  # no stage file (or route file) yet: the default
            st = None
    return art_placement(st)


def shown(kind: str, project: Path, stage_id: str | None = None, st=None) -> dict:
    """A picture as 7 · Menu shows it, the draft over what is saved: {path (None: the template's), origin ("local",
    "project", "draft" or None), placement, unsaved}. A picture in local/ stays: it is taken away there by hand. st:
    the stage, when the caller has it read."""
    from .core.stage import stage_path

    stage_file = stage_path(stage_id) if kind == "art" else None
    if kind == "art" and stage_file is None:
        return {"path": None, "origin": None, "placement": dict(DEFAULT), "unsaved": False}
    hit = found(kind, project, stage_file)
    path, origin = (hit[0], hit[1]) if hit else (None, None)
    key = _entry_key(kind, stage_id)
    e = read_draft(project).get(key)
    if not e:
        return {
            "path": path,
            "origin": origin,
            "placement": _saved_placement(project, kind, stage_id, st),
            "unsaved": False,
        }
    if origin != "local" and e.get("image") == "chosen":
        path, origin = _draft_image(project, key), "draft"
    elif origin != "local" and e.get("image") == "removed":
        path, origin = None, None
    return {"path": path, "origin": origin, "placement": placement(e.get("placement")), "unsaved": True}


def save_draft(project: Path) -> list[str]:
    """7 · Menu's changes into the project: each image chosen in place of the project's (removed: the project's goes)
    and each placement into the project file or the stage file; the draft gone. A stage no longer there is skipped.
    The logo's and the plates' changes too (logo_style.save_draft). Returns the entries saved ("tile",
    "art:<stage id>", "logo")."""
    from .core.stage import stage_path

    done = []
    for key, e in read_draft(project).items():
        kind, _, sid = key.partition(":")
        if kind == "tile":
            dst = tile_file(project)
        else:
            f = stage_path(sid)
            if f is None:
                continue
            dst = art_file(f)
        image = _draft_image(project, key)
        if e.get("image") == "chosen" and image.is_file():
            image.replace(dst)
        elif e.get("image") == "removed":
            remove(dst)
        p = placement(e.get("placement"))
        if kind == "tile":
            write_tile(project, **p)
        else:
            write_art(sid, **p)
        done.append(key)
    _write_draft(project, {})
    if logo_style.save_draft(project):
        done.append("logo")
    return done
