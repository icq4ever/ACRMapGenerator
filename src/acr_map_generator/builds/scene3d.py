"""The 3D view's scene of a Stage IR: its ground texture, trees, buildings and roadside, as simple shapes."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from ..core import manifest
from ..core.files import beside
from ..core.planting import planted
from ..core.stage import load_stage, terrain_text
from . import view_cache

GROUND_PX = 8192  # the 3D view's ground texture, longer side
# what a kept scene is made by (_kept_scene)
SCENE_CODE = (
    "builds/scene3d.py",
    "builds/map_views.py",
    "export/game_assets.py",
    "export/pebbles.py",
    "export/scenery.py",
    "install/stage_spec.py",
)


TREE_TEMPLATE = "acrmg_tree"  # the IR's scenery templates: trees, and the buildings (game houses, boxes, façades)


BUILDING_TEMPLATES = ("acrmg_house", "acrmg_building")


def ir_scenery(ir: dict, scenery_dir: Path, by_hand: list[dict] = ()) -> dict:
    """The trees and buildings a Stage IR places, as simple shapes for the 3D view, in IR coordinates: trees
    [[x, y, z, height, crown_r, conifer]] (y the ground under it), buildings [[x, y, z, length, width, angle, height]]
    (y its base, angle about y: the length along (cos, 0, -sin)). Both as the IR has them: a tree of the build's
    scenery/trees.json at an IR tree's place (the IR has the game's mesh, not the tree's measured height); a building
    piece from its IR instance (cut back from the road, split when long): a box's size is its scale, a game house's its
    mesh's extents (game_assets.HOUSES) times its scale. Trees only with the build's scenery; a conifer by the mesh the
    IR has there (a low tree's kind is the export's: export.scenery.low_as_forest), by its kind where that is unknown.
    `models`: every one placed as a mesh of the game's (HOUSES, TREE_MESHES; far trees and shrubs have no simple shape):
    meshes [/Game/ path], at [[mesh, x, y, z, angle, scale x, y, z, its tree above, its building]] (-1: none).
    by_hand: the trees and shrubs planted by hand (core.planting.planted)."""
    from ..export.game_assets import HOUSES
    from ..export.scenery import PLANTED_SHRUBS, TREE_MESHES, conifer_templates, decor_template, house_template

    o = ir["coordinates"]["origin"]
    e0, n0 = o["easting"], o["northing"]
    objects = ir.get("objects") or {}
    inst = objects.get("instances", [])
    out_t, tree_at = [], {}
    try:
        trees = json.loads((scenery_dir / "trees.json").read_text(encoding="utf-8"))["trees"]
    except (OSError, ValueError, KeyError):
        trees = []
    trees = [*trees, *by_hand]
    if trees:
        conifer = conifer_templates()
        low = {decor_template(n) for n in PLANTED_SHRUBS} if by_hand else ()  # a low shrub has no trunk (decor)
        placed = {
            (round(i["transform"]["position"][0], 1), round(i["transform"]["position"][2], 1)): (
                i["transform"]["position"][1],
                conifer.get(i["template"]),
            )
            for i in inst
            if i["template"].startswith(TREE_TEMPLATE) or i["template"] in low
        }
        for t in trees:
            x, z = round(round(t["x"] - e0, 3), 1), round(round(n0 - t["y"], 3), 1)  # rounded as the IR's first
            if (x, z) in placed:
                y, is_conifer = placed[x, z]
                if is_conifer is None:
                    is_conifer = t["kind"] == "conifer"
                tree_at[x, z] = len(out_t)
                out_t.append([x, round(y, 2), z, t["height"], t["crown_r"], is_conifer])
    houses = {house_template(n): v for n, v in HOUSES.items()}
    out_b, building_of = [], {}
    for n, i in enumerate(inst):
        tpl = i["template"]
        if not tpl.startswith(BUILDING_TEMPLATES):
            continue
        tr = i["transform"]
        (x, y, z), (sx, sy, sz), q = tr["position"], tr["scale"], tr["rotation"]
        if tpl in houses:  # the game's house: its extents, as the IR's preview box of it
            m = houses[tpl]
            length, width, height = m.ex * sx, m.ey * sz, m.top * sy
        else:  # a box (or one with façades): the unit box scaled
            length, width, height = sx, sz, sy
        angle = 2 * float(np.arctan2(q[1], q[3]))  # a turn about y (export.ir_objects.yaw_quat)
        building_of[n] = len(out_b)
        out_b.append([x, y, z, round(length, 2), round(width, 2), round(angle, 5), round(height, 2)])
    known = {m.path for m in (*HOUSES.values(), *TREE_MESHES.values())}
    drawn = {k: t["acr_render"] for k, t in objects.get("templates", {}).items() if t.get("acr_render")}
    meshes, at = {}, []
    for n, i in enumerate(inst):
        r = drawn.get(i["template"])
        if r is None or r["mesh"] not in known:
            continue
        tr = i["transform"]
        (x, y, z), (sx, sy, sz), q = tr["position"], tr.get("scale") or (1, 1, 1), tr.get("rotation") or (0, 0, 0, 1)
        a = 2 * float(np.arctan2(q[1], q[3]))
        dx, dy, dz = np.multiply(r["transform"]["position"], (sx, sy, sz))
        c, s = np.cos(a), np.sin(a)
        place = [round(float(v), 3) for v in (x + c * dx + s * dz, y + dy, z - s * dx + c * dz, a, sx, sy, sz)]
        tree = -1 if n in building_of else tree_at.get((round(x, 1), round(z, 1)), -1)
        at.append([meshes.setdefault(r["mesh"], len(meshes)), *place, tree, building_of.get(n, -1)])
    return {"trees": out_t, "buildings": out_b, "models": {"meshes": list(meshes), "at": at}}


def ir_roadside(ir: dict, drive: dict | None = None) -> dict | None:
    """What stands beside the road in a Stage IR (guardrails, walls, rockfaces, fences, the rally day's), for the 3D
    view: the preview meshes' file (render/objects.glb, a node per template) and per template its pieces as
    [x, y, z, qx, qy, qz, qw, sx, sy, sz] (IR coordinates). None when the IR places none. With variants, the own rally day
    items of the drive shown are there too (`drive_objects`, #512): the full stage's, from the main stage.json, or
    those of the variant whose stage.json is `drive`."""
    from ..export import bridge_under
    from ..export import roadside as rs
    from ..export.rally_objects import PREFIX as RALLY

    kinds = (RALLY, rs.GUARD_TEMPLATE, rs.WALL_TEMPLATE, rs.PARAPET_TEMPLATE, rs.BLOCK_TEMPLATE, rs.ROCK_TEMPLATE,
             rs.LINE_TEMPLATE, rs.RAILING_TEMPLATE, bridge_under.TEMPLATE)  # fmt: skip
    obj = ir.get("objects") or {}
    own = ((ir if drive is None else drive).get("drive_objects") or {}).get("instances", [])
    pieces: dict[str, list] = {}
    for i in [*obj.get("instances", []), *own]:
        if not i["template"].startswith(kinds):
            continue
        tr = i["transform"]
        sc = tr.get("scale") or [1.0, 1.0, 1.0]
        pieces.setdefault(i["template"], []).append(
            [round(float(v), 4) for v in (*tr["position"], *tr["rotation"], *sc)]
        )
    file = (obj.get("render") or {}).get("file")
    if not pieces or not file:
        return None
    drawn = {k: _drawn_as(t) for k, t in obj.get("templates", {}).items() if k in pieces}
    return {"file": file, "pieces": pieces, "models": {k: m for k, m in drawn.items() if m}}


def _drawn_as(template: dict) -> dict | None:
    """The game's mesh a template is drawn with, for the 3D view: {mesh, materials (one per slot, None: its own), at: its
    place in the template's frame, as a piece's}; mesh None: the template's own, in a material of the game's. None without
    one, and for a spectator: the pose is an animation's."""
    if own := template.get("acr_material"):
        return {"mesh": None, "materials": [own], "at": [0, 0, 0, 0, 0, 0, 1, 1, 1, 1]}
    r = template.get("acr_render")
    if not r or any(m and "/DA_" in m for m in r.get("materials") or ()):
        return None
    tr = r["transform"]
    at = [*tr["position"], *(tr["rotation"] or (0, 0, 0, 1)), *(tr["scale"] or (1, 1, 1))]
    return {"mesh": r["mesh"], "materials": r.get("materials") or [r.get("material")], "at": at}


def ir_cover(ir: dict, file: Path) -> dict | None:
    """The grass, flowers and stones a Stage IR places, for the 3D view: `meshes` [_drawn_as's], and in `file` 11 numbers
    (float32) for each: its mesh, then its place as ir_roadside's pieces. None when there are none."""
    from ..export import pebbles
    from ..export.game_assets import STONES
    from ..export.scenery import GROUND_COVER

    small = {m.path for m in (*GROUND_COVER.values(), *STONES.values())}
    given = pebbles.materials()
    obj = ir.get("objects") or {}
    drawn, number = [], {}
    for k, t in obj.get("templates", {}).items():
        m = _drawn_as(t)
        if m and (m["mesh"] in small or not given.isdisjoint(m["materials"])):
            number[k] = len(drawn)
            drawn.append(m)
    rows = []
    for i in obj.get("instances", []):
        if (n := number.get(i["template"])) is not None:
            tr = i["transform"]
            rows.append((n, *tr["position"], *tr["rotation"], *(tr.get("scale") or (1, 1, 1))))
    if not rows:
        return None
    file.parent.mkdir(parents=True, exist_ok=True)
    np.asarray(rows, "<f4").tofile(file)
    return {"file": file.name, "meshes": drawn}


def ir_scene(stage_id: str, variant: str | None = None, drive: str | None = None) -> dict:
    """What the 3D view loads for a Stage IR: its folder and files (collision.glb, render/vista.glb), one aerial
    texture for the ground (made from the imagery tiles and kept in <stage>/build/viewer/), and the centre line,
    gates, timing and steep stretches in IR coordinates (x east, y up, z south, metres from the origin).

    drive: one of the stage's [[variants]] (by name): the full stage's level (its terrain, scenery, what stands
    beside the road) with that variant's road, gates, timing and own rally items (its stage.json, export/variants.py);
    "exists": False with "drive" before Build made it."""
    st = load_stage(stage_id)
    paths = [p for p in view_cache.ir_paths(st) if p.exists()]
    if not paths:
        return {"stage_id": stage_id, "exists": False}
    path = next((p for p in paths if p.parent.name == variant), paths[0])
    sc = _kept_scene(st, path, drive)
    if sc is None:
        return {"stage_id": stage_id, "exists": False, "drive": drive}
    ir_dir = path.parent
    o, b, head = sc["origin"], sc.pop("bounds"), sc.pop("head")
    # the ground texture covers the collision mesh: easting / northing of its corners
    area = [
        o["easting"] + b["min"][0],
        o["northing"] - b["max"][2],
        o["easting"] + b["max"][0],
        o["northing"] - b["min"][2],
    ]
    if sc.get("ground_cover"):
        sc["ground_cover"]["path"] = str(st.area.data_dir / "viewer" / sc["ground_cover"].pop("file"))
    ground = _ground_texture(st, area, st.area.data_dir / "viewer" / f"{ir_dir.name}_ground.jpg", path)
    return {
        "stage_id": stage_id,
        "exists": True,
        "variant": ir_dir.name,
        "dir": str(ir_dir),
        "collision": "collision.glb",
        "ground": {"path": str(ground), "bounds_xz": [b["min"][0], b["min"][2], b["max"][0], b["max"][2]]}
        if ground
        else None,
        "drive": drive or None,
        "native_ground": _native_ground(stage_id, st, head, ir_dir),
        **sc,
    }


def _kept_scene(st, path: Path, drive: str | None) -> dict | None:
    """_read_scene, kept in <stage>/build/viewer/ until one of the files it is read from is written again, the trees
    planted by hand change or the code that makes it does: a stage.json is some 100 MB, seconds to read each time the
    3D view opens. The files by their place from there: a project copied elsewhere looks at its own."""
    from ..core.files import write_atomic
    from ..pipeline import _code_hash
    from .map_views import drive_file

    folder = st.area.data_dir / "viewer"
    kept = folder / f"{path.parent.name}{f'_{drive}' if drive else ''}_scene.json"

    def stamp(name: str) -> list | None:
        try:
            s = os.stat(os.path.normpath(folder / name))  # without its "..": on Linux they need the folder there
        except OSError:
            return None  # not there: it may come
        return [s.st_size, s.st_mtime_ns]

    by_hand = planted(st)
    made = {"code": _code_hash(SCENE_CODE), "by_hand": by_hand}
    try:
        old = json.loads(kept.read_text(encoding="utf-8"))
        if {k: old[k] for k in made} == made and all(stamp(f) == s for f, s in old["files"].items()):
            return old["scene"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # none yet, or not one of these: made again
    files = {}

    def read(file: Path) -> dict:
        files[_from(folder, file)] = stamp(_from(folder, file))  # before it is read: a build may be running
        return json.loads(file.read_text(encoding="utf-8"))

    trees = _from(folder, st.area.data_dir / "scenery" / "trees.json")  # ir_scenery's
    files[trees] = stamp(trees)
    j = read(path)
    dj = None
    if drive:
        file = drive_file(path, j, drive)
        if file is None:
            return None
        dj = read(file)
    scene = _read_scene(st, path.parent, j, dj, by_hand)
    cover = kept.with_name(kept.name.replace("_scene.json", "_cover.f32"))
    try:
        scene["ground_cover"] = ir_cover(j, cover)
        files[cover.name] = stamp(cover.name)
    except OSError:
        return scene | {"ground_cover": None}  # the disk is full: without them, and read again the next time
    try:
        folder.mkdir(parents=True, exist_ok=True)
        write_atomic(kept, json.dumps({**made, "files": files, "scene": scene}))
    except OSError:
        pass  # the disk is full, or the file held: read again the next time
    return scene


def _from(folder: Path, file: Path) -> str:
    try:
        return Path(os.path.relpath(file, folder)).as_posix()
    except ValueError:  # on another drive (Windows)
        return str(file)


def _road_line(points: list[list[float]], every_m: float = 2.0) -> list[list[float]]:
    """The Stage IR's road_line ([x, y, z, width] every metre or so) as [x, z, width, metres along], a point every every_m."""
    out, along, last = [], 0.0, None
    for n, (x, _y, z, width) in enumerate(points):
        if last:
            along += float(np.hypot(x - last[0], z - last[1]))
        last = x, z
        if not out or along - out[-1][3] >= every_m or n == len(points) - 1:
            out.append([round(x, 2), round(z, 2), round(width, 2), round(along, 2)])
    return out


def _read_scene(st, ir_dir: Path, j: dict, dj: dict | None, by_hand: list[dict]) -> dict:
    """The part of ir_scene that comes from the Stage IR's stage.json (j) and the variant's (dj), with `bounds` of the
    collision mesh and `head`, what _native_ground needs of it."""
    from ..install.stage_spec import road_style
    from .map_views import drive_steep

    road = dj or j  # the road driven: the variant's, or the full stage's
    o = j["coordinates"]["origin"]
    return {
        "bounds": j["collision"]["bounds"],
        "head": {k: j[k] for k in ("location", "surface_segments") if k in j}
        | {"style": road_style(ir_dir), "road_line": _road_line(j.get("road_line") or [])},
        "origin": {"crs": o["crs"], "easting": o["easting"], "northing": o["northing"]},
        "where": j["coordinates"].get("start_geo"),
        "vista": next((r["file"] for r in j.get("render", []) if r.get("kind") == "vista"), None),
        "centreline": road["centreline"],
        "gates": [[g["left"], g["right"], g["distance"]] for g in road["gates"]],
        "timing": [
            {"type": t["type"], "split_id": t.get("split_id"), "left": t["left"], "right": t["right"]}
            for t in road["timing"]
        ],
        "steep": [
            x["distance"]
            for x in (drive_steep(road["gates"])[0] if dj else j.get("validation", {}).get("steep_gate_steps", []))
        ],
        "length_m": road.get("length_m"),
        "name": road.get("name"),
        # the level's own gates: its Ground look's worn edges are on their scale, whichever road is driven
        "level_gates": [[g["left"], g["right"], g["distance"]] for g in j["gates"]] if dj else None,
        "scenery": ir_scenery(j, st.area.data_dir / "scenery", by_hand),
        "roadside": ir_roadside(j, dj),
    }


def _native_ground(stage_id: str, st, ir: dict, ir_dir: Path) -> dict | None:
    """The stage's Ground look for the 3D view (builds/ground_look.py), `enabled` when the stage has it on (the view
    starts in it then, else in the aerial imagery, and switches between the two). Read from
    the stage file with its Terrain draft (as the Terrain step shows it): Install takes it from the stage file, and the
    Stage IR needs no new build for it. ir: its stage.json, or the part read of it (_read_scene's head). `cover`: the
    land cover map's picture (path, bounds_xz), with land_cover and a map in the Stage IR, else None."""
    from ..native_terrain_texturing import read
    from . import ground_look

    cfg = read(terrain_text(stage_id))
    out = {"enabled": cfg["enabled"]} | ground_look.look(cfg) | ground_look.worn_edges(ir, ir.get("style"))
    out["roads"] = ground_look.roads(ir, ir.get("style"))
    colours = out.pop("cover")
    out["cover"] = ground_look.cover_image(ir_dir, colours, st.area.data_dir / "viewer") if cfg["land_cover"] else None
    return out


def _ground_texture(st, area: list[float], out: Path, ir_json: Path) -> Path | None:
    """One north-up JPEG of the imagery tiles over area (E0, N0, E1, N1): the coarse tier first, then the sharp
    tiles along the road. Remade when the Stage IR was built again."""
    from PIL import Image

    index = manifest.layer_path(st.area, "imagery")
    if index is None or not index.exists():
        return None
    viewer = view_cache.Viewer(st, "stage_ir")
    if viewer.current(out, ir_json):
        viewer.save()
        return out
    idx = json.loads(index.read_text(encoding="utf-8"))
    e0, n0, e1, n1 = area
    scale = GROUND_PX / max(e1 - e0, n1 - n0)  # px per metre
    img = Image.new("RGB", (round((e1 - e0) * scale), round((n1 - n0) * scale)), (96, 110, 80))
    order = {t["name"]: k for k, t in enumerate(idx["tiers"])}
    for t in sorted(idx["tiles"], key=lambda t: -order.get(t["tier"], 0)):  # the coarse tier (listed last) first
        te0, tn0, te1, tn1 = t["bounds"]
        # only the part of the tile over the area: a Sentinel-2 tile is 20 km across, scaled whole to the texture's
        # metres it would be tens of thousands of pixels wide (gigabytes)
        ce0, cn0, ce1, cn1 = max(te0, e0), max(tn0, n0), min(te1, e1), min(tn1, n1)
        x0, y0 = round((ce0 - e0) * scale), round((n1 - cn1) * scale)
        x1, y1 = round((ce1 - e0) * scale), round((n1 - cn0) * scale)
        if x1 - x0 < 1 or y1 - y0 < 1:
            continue
        with Image.open(beside(index.parent, t["file"])) as tile:
            px_m = tile.width / (te1 - te0)  # tile pixels per metre
            box = ((ce0 - te0) * px_m, (tn1 - cn1) * px_m, (ce1 - te0) * px_m, (tn1 - cn0) * px_m)
            part = tile.convert("RGB").resize((x1 - x0, y1 - y0), Image.Resampling.BILINEAR, box=box)
            img.paste(part, (x0, y0))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=85)
    viewer.made(out)
    viewer.save()
    return out
