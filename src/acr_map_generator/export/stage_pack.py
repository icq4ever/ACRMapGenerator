"""Export of a stage pack (.acrmgpack, docs/acrmgpack.md): a location with the stages its author picks, from their Stage
IRs as built, signed. `plan` says what can go in, `export` writes it; the project is only read, but for the uids and
revisions kept in it (core/share.py)."""

from __future__ import annotations

import base64
import functools
import hashlib
import io
import json
import lzma
import re
import zipfile
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from .. import logo_style, menu_pictures, weather
from ..core import credits, ir_level, manifest, paths, sealing, share, signing
from ..core.english import in_english
from ..core.files import beside
from ..core.rally import marshals_on
from ..core.stage import (
    LICENCES,
    PERSONAL,
    Stage,
    load_stage,
    project_of,
    read_edge_posts,
    read_location,
    read_location_author,
    read_project_meta,
    stage_exists,
    stage_files,
)
from ..job import check_cancelled
from . import pack_zip
from .road_marks import PICTURE

SCHEMA, VERSION = "acrmg/pack", 1
ACCESS = (FREE, SUPPORTER) = ("free", "supporter")  # whom a location is for: everyone, or those who support ACRMG
SUFFIX = ".acrmgpack"
MB, GB = 1 << 20, 1 << 30
MAX_JSON, MAX_FILE, MAX_STAGE, MAX_ALL, MAX_PACK = 8 * MB, 512 * MB, 2 * GB, 20 * GB, 8 * GB
MAX_FILES = 50_000
MAX_POINTS = 500  # of a stage's line and of its height profile
LEFT_OUT = ("roadside.geojson", "menu", credits.FILE)  # of a Stage IR: see "The file"; the last two are written anew
BAKE = (
    "render/ground_bake/"  # the aerial photo: most of a Stage IR's size, not read with the game's own ground textures
)
KINDS = (".json", ".glb", ".dds", ".gz")  # what else a Stage IR has
PATH = re.compile(r"[A-Za-z0-9_\-./]{1,200}")


# why something cannot go into a pack, for its author; the page has them in its language (locales: pack.problem.<code>)
PROBLEMS = {
    "unreadable": "{path} cannot be read ({error}): build the stage again",
    "incomplete": "{path} has not what an .acrmgpack file needs ({error}): build the stage again",
    "not_built": "not built yet: build it first",
    "old_build": "built by an older version of the app: build it once more",
    "renamed": "built under another name ({name}): build it again",
    "country": "built with another country: build it again",
    "variants": "its variants changed since it was built: build it again",
    "no_site_key": ".acrmgpack files for those who support ACRMG cannot be made yet",
    "no_pacenotes": "it has no pacenotes",
    "variant_no_pacenotes": "its variant {variant} has no pacenotes",
    "no_author": "who made it is not set: give your name or a nickname (1 · Route, Location)",
    "no_licence": "the stage design has no licence: choose one (1 · Route, Location)",
    "strange_file": "{path}: not a file of a Stage IR. Take it out of the folder, or build the stage again",
    "no_stages": "choose the stages to export: at least one, all of this project",
    "many_stages": "too much for one .acrmgpack file: export fewer stages",
    "big_file": "{path} is {size} MB: a file in an .acrmgpack is {most} MB at most",
    "big_stage": "{folder} is {size} GB: a stage in an .acrmgpack is {most} GB at most",
    "changed": "{path} changed while the .acrmgpack file was written: export it again",
}


class PackError(ValueError):
    """Why a pack cannot be written: one of PROBLEMS, with its values; stage: the one it is about."""

    def __init__(self, code: str, stage: str = "", **values):
        self.code, self.stage, self.values = code, stage, {k: str(v) for k, v in values.items()}
        text = PROBLEMS[code].format(**self.values)
        super().__init__(f"{stage}: {text}" if stage else text)


def problem_of(e: Exception | None) -> dict | None:
    """An error for the page: {code, stage, values, text}; code None for one that is not of PROBLEMS."""
    if e is None:
        return None
    if isinstance(e, PackError):
        return {"code": e.code, "stage": e.stage, "values": e.values, "text": str(e)}
    return {"code": None, "stage": "", "values": {}, "text": in_english(str(e)) or type(e).__name__}


# --- what a stage's Stage IR says ---


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PackError("unreadable", path=path, error=e) from None


@functools.lru_cache(maxsize=32)
def _ir(path: str, mtime: int) -> dict:
    """What a pack takes of a stage.json, a variant's too (read once per version of the file: some are over 100 MB)."""
    d = _read(Path(path))
    corners = bool((d.get("pacenotes") or {}).get("tokens"))
    start, finish = (next(t for t in d["timing"] if t["type"] == k) for k in ("start", "finish"))
    a, b = start["gate"], finish["gate"]
    origin = d["coordinates"]["origin"]
    at = [g["distance"] - start["distance"] for g in d["gates"][a : b + 1]]
    return {
        "builder": ir_level.of(d),
        "id": d["id"],
        "name": d["name"],
        "country": d["location"]["country"],
        "length_m": d["length_m"],
        "surface_mix": d.get("surface_mix") or {},
        "difficulty": d.get("difficulty"),
        "splits": sum(t["type"] == "time" for t in d["timing"]),
        "pacenotes": corners,
        "line": _line(d["centreline"][a : b + 1], origin),
        "to_stop": _to_stop(d, b, origin),
        "elevation": _elevation(at, [p[1] for p in d["centreline"][a : b + 1]]),
        "variants": d.get("variants") or [],
    }


def _ir_of(path: Path) -> dict:
    try:
        return _ir(str(path), path.stat().st_mtime_ns)
    except OSError as e:
        raise PackError("unreadable", path=path, error=e) from None
    except (KeyError, IndexError, StopIteration, TypeError) as e:
        raise PackError("incomplete", path=path, error=repr(e)) from None


def _line(points: list, origin: dict) -> list[list[float]]:
    """The road's points (IR x east, y up, z south) as [lon, lat], MAX_POINTS at most: those its shape needs."""
    from pyproj import Transformer

    from ..core.route_store import thin

    to_geo = Transformer.from_crs(origin["crs"], "EPSG:4326", always_xy=True)
    lon, lat = to_geo.transform([origin["easting"] + p[0] for p in points], [origin["northing"] - p[2] for p in points])
    line = list(zip(lon, lat, strict=True))
    tol = 0.5
    out = thin(line, tol)
    while len(out) > MAX_POINTS:
        tol *= 1.5
        out = thin(line, tol)
    return [[round(x, 6), round(y, 6)] for x, y in out]


def _to_stop(d: dict, finish: int, origin: dict) -> list[list[float]] | None:
    """The road from the finish gate to the stop (its trigger, export/stage_ir.py), whose place is the last point; None
    for a stage without one."""
    stop = next((t for t in d.get("triggers") or [] if str(t.get("name")).startswith("EndSequenceTrigger")), None)
    if stop is None:
        return None
    gates = d["gates"]
    road = [
        d["centreline"][i] for i in range(finish, len(gates)) if i == finish or gates[i]["distance"] < stop["distance"]
    ]
    return _line([*road, stop["position"]], origin)


def _elevation(at: list[float], z: list[float]) -> dict:
    n = min(len(at), MAX_POINTS)
    pick = [round(i * (len(at) - 1) / (n - 1)) for i in range(n)] if n > 1 else [0]
    return {
        "min_m": round(min(z), 1),
        "max_m": round(max(z), 1),
        "profile": [[round(at[i], 1), round(z[i], 1)] for i in pick],
    }


# --- what can go in ---


def _stage_problem(st: Stage) -> PackError | None:
    """Why a stage cannot go into a pack as it is now; None when it can."""
    from ..install.stage_spec import ir_folder, renamed

    ir = ir_folder(st)
    if ir is None:
        return PackError("not_built")
    try:
        head = _ir_of(ir / "stage.json")
        if head["builder"] is None:
            return PackError("old_build")
        if renamed(st, head["name"]):
            return PackError("renamed", name=head["name"])
        if head["id"] != ir.name and stage_exists(head["id"]):  # renumbered since: another stage has that id now
            return PackError("renamed", name=head["id"])
        if head["country"] != st.config.location.country:
            return PackError("country")
        if [v["name"] for v in head["variants"]] != [v.name for v in st.config.variants]:
            return PackError("variants")
        if not head["pacenotes"]:
            return PackError("no_pacenotes")
        for v in head["variants"]:
            if not _ir_of(beside(ir, v["file"]))["pacenotes"]:
                return PackError("variant_no_pacenotes", variant=v["label"])
        _ir_files(st, ir)
    except PackError as e:
        return e
    return None


def _stale(st: Stage) -> bool:
    """Whether the stage changed since it was built: its pack would have it as it was."""
    from .. import pipeline

    return any(r["state"] in ("stale", "missing") and not r.get("waiting") for r in pipeline.status(st))


def _stages(project: Path) -> list[tuple[str, Path]]:
    """The project's stages in order (ss2 before ss10): (stage id, its file)."""

    def key(x):
        return [(int(t), "") if t.isdigit() else (-1, t) for t in re.split(r"(\d+)", x[1].stem) if t]

    return sorted(((sid, f) for sid, f in stage_files().items() if project_of(f) == project), key=key)


def _authors(project: Path) -> dict:
    author = read_location_author(project)
    if author.get("name"):
        return author
    for _, f in _stages(project):  # an older project: each stage's own [source] author
        author = credits._author(load_stage(f), project)
        if author.get("name"):
            return author
    return {}


def plan(project: Path) -> dict:
    """What the export would find: {problem (of the project: nothing can be exported), author, email (whether the author
    gave one), key (the author's key: fingerprint or None, and whether it is backed_up), licence, stages: [{id, folder, name, problem, stale (changed since its build), bytes (unpacked)}], revision (the last exported, 0: none), access (whom that one was for), supporter (whether one can be made
    for those who support ACRMG)}."""
    from ..install.stage_spec import ir_folder

    rows = []
    for sid, f in _stages(project):
        row = {"id": sid, "folder": f.stem, "name": f.stem.upper(), "problem": None, "stale": False, "bytes": 0}
        try:
            st = load_stage(f)
            row["name"] = st.config.stage.name
            row["problem"] = problem_of(_stage_problem(st))
            if row["problem"] is None:
                row["stale"] = _stale(st)
                row["bytes"] = sum(p.stat().st_size for _, p in _ir_files(st, ir_folder(st)))
        except (ValueError, OSError) as e:  # a stage file that does not load: the others still can
            row["problem"] = problem_of(e)
        rows.append(row)
    try:
        author = _authors(project)
        problem = problem_of(_project_problem(project, author))
        rec = share.read(share.location_share(project))
    except (ValueError, OSError) as e:
        author, problem, rec = {}, problem_of(e), None
    return {
        "problem": problem,
        "author": author.get("name", ""),
        "email": bool(author.get("email")),
        "key": key_state(),
        "licence": read_project_meta(project).get("licence", ""),
        "stages": rows,
        "revision": rec["revision"] if rec else 0,
        "supporter": bool(sealing.site_key()),
        "access": rec["access"] if rec and rec.get("access") in ACCESS else FREE,
    }


def key_state() -> dict:
    """The author's key for the page: {fingerprint (None: none yet, or one that cannot be read), locked
    (its password was not given yet), backed_up, missing (the fingerprint of the key that was here and is gone), folder,
    error}."""
    gone = signing.missing()
    at = {"folder": str(signing.key_path().parent), "missing": signing.fingerprint(gone) if gone else None}
    try:
        f = signing.fingerprint(signing.public_key()) if signing.has_key() else None
        return {"fingerprint": f, "locked": signing.locked(), "backed_up": signing.backed_up(), "error": None, **at}
    except signing.PasswordNeeded:  # its public half is gone: named again once it is unlocked
        return {"fingerprint": None, "locked": True, "backed_up": False, "error": None, **at}
    except signing.SigningError as e:
        return {"fingerprint": None, "locked": False, "backed_up": False, "error": str(e), **at}


def _project_problem(project: Path, author: dict) -> PackError | None:
    if not author.get("name"):
        return PackError("no_author")
    if not read_project_meta(project).get("licence"):
        return PackError("no_licence")
    weather.region(read_location(project) or {})  # ValueError: one the app does not know
    return None


# --- the files ---


def _ir_files(st: Stage, ir: Path) -> list[tuple[str, Path]]:
    """The files of a stage's Stage IR that go in, by their path in it. Without the aerial photo when its ground is drawn
    in the game's own textures: the builder takes one or the other (builder/mods/additive/build.ps1)."""
    ground = st.config.native_ground
    photo = ground is None or not ground.enabled
    out = []
    for p in sorted(ir.rglob("*")):
        rel = p.relative_to(ir)
        if rel.parts[0] in LEFT_OUT or rel.as_posix() == PICTURE or p.is_dir():
            continue
        if p.is_symlink() or p.suffix not in KINDS or not PATH.fullmatch(rel.as_posix()):
            raise PackError("strange_file", path=p)
        if not photo and rel.as_posix().startswith(BAKE):
            continue
        out.append((rel.as_posix(), p))
    return out


def _pictures(project: Path, location: dict) -> tuple[list[tuple[str, Path]], list[str]]:
    """The location's own pictures as Install uses them, and the private ones (local/) that stay out."""
    from .menu_images import LOCAL

    use = {"logo.png": logo_style.own_used(location), "plate.png": True, "tile.png": True}
    files = [(f"location/{n}", project / n) for n, used in use.items() if used and (project / n).is_file()]
    private = LOCAL / "locations" / project.name
    return files, [str(private / n) for n, used in use.items() if used and (private / n).is_file()]


def _previews(project: Path, location: dict) -> tuple[dict[str, bytes], bool]:
    """The two small pictures a list of packs shows, made as the game's menu has them: the logo, own or drawn in its
    style, and the location's own tile, cropped (without one: none, the game's own is not ours to share). Never a private
    one (local/). And whether the logo could be drawn: that takes PowerShell 7, as Install does."""
    from ..install import folders
    from ..install.stage_spec import menu_name

    out: dict[str, bytes] = {}
    own, name = project / "logo.png", menu_name(location)
    try:
        if logo_style.own_used(location) and own.is_file():
            opts = logo_style.frame_options(location)
            url = logo_style.own_preview(folders.BUILDER, own, logo_style.frame_style(location), **opts, name=name)
        else:
            style = logo_style.style(location)
            url = logo_style.previews(folders.BUILDER, name, (style,))[style]
        out["preview/logo.png"] = base64.b64decode(url.partition(",")[2])
    except (OSError, RuntimeError, ValueError, KeyError):
        pass
    tile = menu_pictures.tile_file(project)
    if tile.is_file():
        out["preview/tile.jpg"] = _tile_preview(tile, menu_pictures.tile_placement(location))
    return out, "preview/logo.png" in out


def _tile_preview(tile: Path, placement: dict) -> bytes:
    from PIL import Image

    _, w, h = menu_pictures.SLOTS["tile"][0]
    with Image.open(tile) as im:
        x, y, cw, ch = menu_pictures.crop(*im.size, w, h, placement)
        k = max(1.0, min(2.0, cw / w))  # twice the menu's size where the picture has it
        small = im.convert("RGB").resize(
            (round(w * k), round(h * k)), Image.Resampling.LANCZOS, box=(x, y, x + cw, y + ch)
        )
    buf = io.BytesIO()
    small.save(buf, format="JPEG", quality=85, optimize=True)
    return buf.getvalue()


def _order(files: dict) -> list[str]:
    """The entries after pack.sig: the previews, so that a list has them from the pack's start, then by path."""
    return sorted(files, key=lambda n: (not n.startswith("preview/"), n))


def _art(st: Stage) -> tuple[Path | None, str | None]:
    """A stage's own picture, and its private one that stays out."""
    from .menu_images import LOCAL

    own = menu_pictures.art_file(st.path)
    private = LOCAL / "locations" / project_of(st.path).name / own.name
    return (own if own.is_file() else None), (str(private) if private.is_file() else None)


def _hash_all(files: dict[str, Path | bytes]) -> dict[str, tuple[int, str]]:
    def one(src: Path | bytes) -> tuple[int, str]:
        check_size = len(src) if isinstance(src, bytes) else src.stat().st_size
        if isinstance(src, bytes):
            return check_size, hashlib.sha256(src).hexdigest()
        with open(src, "rb") as f:
            return check_size, hashlib.file_digest(f, "sha256").hexdigest()

    with ThreadPoolExecutor(pack_zip.WORKERS) as pool:
        return dict(zip(files, pool.map(one, files.values()), strict=True))


# --- pack.json ---


def _location_settings(project: Path, location: dict) -> dict:
    out = {"weather": weather.region(weather.of_project(project, location)), **logo_style.location_keys(project)}
    return out | ({"edge_posts": True} if read_edge_posts(project) else {})


def _stage_settings(st: Stage) -> dict:
    from ..install.stage_spec import crowd

    cfg = st.config
    ground = cfg.native_ground
    art = {k: v for k, v in menu_pictures.art_placement(st).items() if v != menu_pictures.DEFAULT[k]}
    out = {
        "road_look": dict(cfg.install.road_look),
        "native_ground": ground.model_dump(exclude_defaults=True) if ground is not None and ground.enabled else {},
        "marshals": marshals_on(cfg.rally),
        "crowd": crowd(st),
        "art": art,
    }
    return {k: v for k, v in out.items() if v}


def _stage_entry(st: Stage, ir: Path) -> dict:
    """The stage's entry in pack.json, but for its uid and revision."""
    d = _ir_of(ir / "stage.json")
    out = {
        "folder": st.path.stem,
        "id": d["id"],
        "name": d["name"],
        "code": st.config.event.code.strip(),
        "builder": d["builder"],
        "length_m": d["length_m"],
        "surface_mix": d["surface_mix"],
        "difficulty": {
            k: d["difficulty"][k]
            for k in ("level", "band", "width_m", "corners_per_km")
            if (d["difficulty"] or {}).get(k) is not None
        },
        "splits": d["splits"],
        "start": d["line"][0],
        "finish": d["line"][-1],
        "line": d["line"],
        "to_stop": d["to_stop"],
        "elevation": d["elevation"],
        "variants": [],
        "open_data": credits.open_data(manifest.load(st.area).get("layers") or {}),
        "settings": _stage_settings(st),
    }
    for v in d["variants"]:
        of = _ir_of(beside(ir, v["file"]))
        line, to_stop = of["line"], of["to_stop"]
        out["variants"].append(
            {k: v[k] for k in ("name", "label", "reverse", "length_m")}
            | {"start": line[0], "finish": line[-1], "line": line}
            | ({"to_stop": to_stop} if to_stop else {})
        )
    return {k: v for k, v in out.items() if v or k not in ("code", "difficulty", "to_stop")}


def _licence(name: str) -> dict:
    return {"name": name} | ({"url": LICENCES[name]} if name in LICENCES else {})


def _content(*parts) -> str:
    """The hash a revision goes by."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _same_pack(path: Path, head: dict) -> bool:
    """Whether the file there is this very pack, whole and by the same author: exporting it again changes nothing, and
    its hash may be listed somewhere already."""

    def same(d: dict) -> dict:  # a sealed pack has another key each time: whom it is sealed for counts
        return {k: v for k, v in d.items() if k not in ("made_at", "made_with", "sealed")} | {
            "sealed": (d.get("sealed") or {}).get("to")
        }

    try:
        with zipfile.ZipFile(path) as z:
            raw = z.read("pack.json")
            return (
                same(json.loads(raw)) == same(json.loads(json.dumps(head)))
                and signing.check_pack(z.read("pack.sig"), raw) == signing.public_key()
                and z.testzip() is None
            )
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, NotImplementedError, lzma.LZMAError, zlib.error):
        return False


def export(
    project: Path,
    stage_ids: list[str],
    folder: Path,
    email: bool = False,
    access: str = FREE,
    progress: Callable[[int, int], None] = lambda done, total: None,
) -> dict:
    """Write <folder>/<location>-v<revision>.acrmgpack with these stages of the project. email: with the author's, in
    pack.json and the credits. access: one of ACCESS, whom the author shares it with. A pack for everyone
    has the project's licence. One for supporters is for their own use, and says which licence it has once its author opens
    it to everyone: the project's. progress(bytes done, of all). Returns {path, revision, bytes, sha256, new_key (the
    author's key was made now: ask to back it up), private (pictures left out), logo (whether its preview could be drawn), same (the pack was there already),
    stages: [{id, revision}]}. PackError says what is missing."""
    from ..install.stage_spec import ir_folder

    if access not in ACCESS:
        raise ValueError(f"access {access!r}: one of {', '.join(ACCESS)}")
    if access != FREE and not sealing.site_key():
        raise PackError("no_site_key")
    project = Path(project)
    author = _authors(project)
    problem = _project_problem(project, author)
    if problem:
        raise problem
    chosen = [(sid, f) for sid, f in _stages(project) if sid in set(stage_ids)]
    if not chosen or len(chosen) != len(set(stage_ids)):
        raise PackError("no_stages")
    location, meta = read_location(project), read_project_meta(project)
    licence_name = meta["licence"] if access == FREE else PERSONAL
    licence_open = meta["licence"] if meta["licence"] != licence_name else None
    files: dict[str, Path | bytes] = {}
    pictures, private = _pictures(project, location)
    files.update(pictures)
    previews, drawn = _previews(project, location)
    files.update(previews)
    entries, records = [], []
    for sid, f in chosen:
        st = load_stage(f)
        problem = _stage_problem(st)
        if problem:
            raise PackError(problem.code, st.config.stage.name, **problem.values)
        ir, base = ir_folder(st), f"stages/{f.stem}/"
        files.update({base + rel: p for rel, p in _ir_files(st, ir)})
        files[base + credits.FILE] = credits.stage_credits(
            st, pack=True, email=email, licence=licence_name, licence_open=licence_open
        ).encode("utf-8")
        art, kept = _art(st)
        if art:
            files[f"{base}menu/art.png"] = art
        private += [kept] if kept else []
        entries.append(_stage_entry(st, ir))
        records.append((sid, share.stage_share(f), share.ensure_stage(f)))
    check_cancelled()
    hashes = _hash_all(files)
    _check_sizes(hashes)
    check_cancelled()

    listed = [{"path": p, "size": hashes[p][0], "sha256": hashes[p][1]} for p in sorted(files)]
    stages, contents = [], []
    for e, (_, _, rec) in zip(entries, records, strict=True):
        base = f"stages/{e['folder']}/"
        mine = [[x["path"][len(base) :], x["sha256"]] for x in listed if x["path"].startswith(base)]
        contents.append(_content({k: v for k, v in e.items() if k != "folder"}, mine))
        stages.append({"uid": rec["uid"], "revision": share.next_revision(rec, contents[-1]), **e})
    loc_rec = share.ensure_location(project)
    licence = _licence(licence_name)
    opened = {"licence_open": _licence(licence_open)} if licence_open else {}
    place = {
        "uid": loc_rec["uid"],
        "id": location["id"],
        "name": location["name"],
        "country": location["country"],
        **({"description": meta["description"]} if meta.get("description") else {}),
        **({"access": access} if access != FREE else {}),
        "settings": _location_settings(project, location),
    }
    authors = [{k: v for k, v in author.items() if k != "email" or email}]
    pictures_in = [[x["path"], x["sha256"]] for x in listed if x["path"].startswith(("location/", "preview/"))]
    content = _content(
        place,
        authors,
        licence,
        pictures_in,
        [[s["uid"], c] for s, c in zip(stages, contents, strict=True)],
        *opened.values(),  # nothing without one: a pack that has none keeps its revision
    )
    revision = share.next_revision(loc_rec, content)
    head = {
        "schema": SCHEMA,
        "version": VERSION,
        "made_with": {"name": paths.APP_NAME, "version": paths.app_version(), "url": manifest.TOOL_URL},
        "made_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "revision": revision,
        "location": place,
        "authors": authors,
        "licence": licence,
        **opened,
        "terms": credits.TERMS_URL,
        "stages": stages,
        "files": listed,
    }
    new_key, key = signing.ensure_key(), None
    if access != FREE:
        key = sealing.new_key()
        head["sealed"] = sealing.wrap(key, signing.public_key(), loc_rec["uid"])
    raw = json.dumps(head, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_JSON:
        raise PackError("many_stages")

    out = Path(folder) / f"{location['id']}-v{revision}{SUFFIX}"
    same = out.is_file() and _same_pack(out, head)
    if not same:
        _write(out, raw, files, hashes, progress, key)
    # the pack is there: now its revisions are taken
    for (_, path, rec), c in zip(records, contents, strict=True):
        share.exported(path, rec, c)
    kept = {k: v for k, v in loc_rec.items() if k != "access"} | ({"access": access} if access != FREE else {})
    share.exported(share.location_share(project), kept, content)
    with open(out, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    return {
        "path": str(out),
        "revision": revision,
        "bytes": out.stat().st_size,
        "sha256": sha,
        "new_key": new_key,
        "private": private,
        "logo": drawn,
        "same": same,
        "stages": [{"id": sid, "revision": s["revision"]} for (sid, _, _), s in zip(records, stages, strict=True)],
    }


def _check_sizes(hashes: dict[str, tuple[int, str]]) -> None:
    by: dict[str, int] = {}
    for path, (size, _) in hashes.items():
        if size > MAX_FILE:
            raise PackError("big_file", path=path, size=f"{size / MB:.0f}", most=MAX_FILE // MB)
        if path.startswith("stages/"):
            name = path.split("/")[1]
            by[name] = by.get(name, 0) + size
    for name, size in by.items():
        if size > MAX_STAGE:
            raise PackError("big_stage", folder=name.upper(), size=f"{size / GB:.1f}", most=MAX_STAGE // GB)
    if sum(s for s, _ in hashes.values()) > MAX_ALL or len(hashes) > MAX_FILES:
        raise PackError("many_stages")


def is_sealed(path: str) -> bool:
    """Whether a file is encrypted in a sealed pack: what a stage is built from, but not its
    credits, nor the aerial photo, which is open data nearly as it came, nor the pictures shown."""
    return path.startswith("stages/") and not path.endswith("/" + credits.FILE) and f"/{BAKE}" not in path


def _write(
    out: Path, raw: bytes, files: dict, hashes: dict, progress: Callable[[int, int], None], key: bytes | None
) -> None:
    """The pack, whole or not at all. key: its stages sealed with it."""
    total = sum(s for s, _ in hashes.values())
    at = 0

    def check(name: str, data: bytes) -> None:
        if name in hashes and hashlib.sha256(data).hexdigest() != hashes[name][1]:
            raise PackError("changed", path=name)

    def done(name: str, size: int) -> None:
        nonlocal at
        check_cancelled()
        at += size if name in hashes else 0
        progress(at, total)

    def seal(name: str, packed: bytes) -> bytes | None:
        return sealing.seal(key, name, packed) if key and is_sealed(name) else None

    def entries():
        yield "pack.json", pack_zip.DEFLATE, raw
        yield "pack.sig", pack_zip.DEFLATE, signing.sign_pack(raw)
        for name in _order(files):
            yield (
                name,
                pack_zip.DEFLATE
                if name.endswith((credits.FILE, ".jpg", "preview/logo.png")) and not (key and is_sealed(name))
                else pack_zip.LZMA,
                files[name],
            )

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    try:
        with open(tmp, "wb") as f:
            pack_zip.write(f, entries(), check, done, seal=seal)
        if tmp.stat().st_size > MAX_PACK:
            raise PackError("many_stages")
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
