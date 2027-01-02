"""The 3D view's trees and houses as the game's own models (gui/web/game_models3d.js), as far as it goes without a graphics
card: the .model files read, what of a material is drawn, and which places get the model instead of the simple shape."""

import json
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "acr_map_generator" / "gui" / "web"

RUN = """
import fs from "node:fs";
import * as THREE from "THREE_URL";
import * as g from "./game_models3d.mjs";
import * as c from "./ground_cover3d.mjs";
const read = (f) => { const b = fs.readFileSync(f); return g.parseModel(b.buffer.slice(b.byteOffset, b.byteOffset + b.length)); };
const tried = (f) => { try { read(f); return "read"; } catch (e) { return e.message; } };
const model = read("house.model"), tree = read("tree.model"), old = read("old.model");
const at = (x, z, radius = 10, levels = [{ triangles: 1000 }, { triangles: 400, screen: 0.3 }, { triangles: 2, screen: 0.1 }]) => ({ x, y: 0, z, radius, levels });
const options = { triangles: 1e6 };
const xs = (places, triangles = 1e6) => [...g.nearest(places, { x: 0, y: 0, z: 0 }, { x: 0, y: 0, z: -1 }, 0.7, 1.5, triangles)].map(([p, level]) => [p.x, p.z, level]).sort((a, b) => b[1] - a[1]);

const boxes = new THREE.InstancedMesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial(), 3);
const shown = () => Array.from({ length: boxes.count }, (_, i) => { const m = new THREE.Matrix4(); boxes.getMatrixAt(i, m); return m.elements[14]; });
const places = [["/Game/H", -10], ["/Game/H", -2000], ["/Game/T", -20]].map(([path, z], i) => {
  const matrix = new THREE.Matrix4().makeTranslation(0, 0, z);
  boxes.setMatrixAt(i, matrix);
  return { path, x: 0, y: 0, z, house: path === "/Game/H", matrix, shapes: [{ mesh: boxes, i }] };
});
places.push({ ...places[0], path: "/Game/U", shapes: [] });
const parent = new THREE.Group(), camera = new THREE.PerspectiveCamera(60, 1.5, 0.3, 20000);
const models = new Map([["/Game/H", model], ["/Game/T", tree], ["/Game/U", read("unread.model")]]);
const drawn = g.gameModels(models, new Map([["/Game/T_Wall", new THREE.Texture()]]), places, parent); // no picture of the tree's
const steps = [shown()], picks = [];
let now = options;
const step = () => { camera.updateMatrixWorld(); drawn.choose(camera, now.triangles); steps.push(shown()); picks.push(drawn.picked); };
step();
camera.position.z = -1950;
step();
camera.position.z = -1955; // too little to choose again
step();
camera.rotation.y = Math.PI;
camera.position.z = -1900;
step();
camera.fov = 170; // no nearer, but wider: smaller too
camera.position.z = -1950;
camera.rotation.y = 0;
step();
const hit = (x) => new THREE.Raycaster(new THREE.Vector3(x, 2, -1900), new THREE.Vector3(0, 0, -1)).intersectObjects(parent.children).map((h) => h.distance);
const hits = [hit(3), hit(500)];
parent.children[0].visible = true;
const simpleBefore = boxes.count, back = drawn.above({ x: 0, z: 0 }, 180), above = parent.children[0].children;
const map = { simple: shown(), seen: above.filter((m) => m.isMesh && m.visible).length, drawn: above.filter((m) => m.isGroup && m.visible).flatMap((m) => m.children.map((x) => [x.geometry.index.count, x.count])) };
back();
map.after = [boxes.count === simpleBefore, above.filter((m) => m.isMesh && m.visible).length, above.some((m) => m.isGroup && m.visible)];

const files = new Map([["/Game/Car", read("car.model")], ["/Game/Blue", read("blue.model")], ["/Game/Stone", read("tree.model")], ["/Game/Leaf", read("blue.model")], ["/Game/Two", read("two.model")]]);
const wanted = [{ mesh: "/Game/Car", materials: [null, "/Game/Blue"] }, { mesh: "/Game/Car", materials: [null] }, { mesh: "/Game/Two", materials: ["/Game/Blue", null] }, { mesh: "/Game/Stone", materials: ["/Game/Leaf"] }, { mesh: "/Game/Car", materials: ["/Game/NotThere"] }];
const dressed = Object.fromEntries([...g.dressed(wanted, files)].map(([k, m]) => [k, m.materials.map((x) => x.name)]));

const rows = Float32Array.from([[0, 10], [0, 100], [0, 400], [1, 10]].flatMap(([mesh, z]) => [mesh, 0, 0, z, 0, 0, 0, 1, 1, 1, 1]));
const offset = new THREE.Vector3(0, 0, 0), eye = new THREE.PerspectiveCamera(60, 1.5, 0.3, 20000), field = new THREE.Group();
const grass = c.groundCover(new Map([["/Game/H|", model], ["/Game/T|", tree]]), new Map([["/Game/T_Wall", new THREE.Texture()]]), [{ meshes: [{ mesh: "/Game/H", materials: [null] }, { mesh: "/Game/T", materials: [null] }], rows, offset }], field);
const near = [];
for (const [z, most] of [[0, 1e6], [3, 1e6], [390, 1e6], [0, 2]]) { eye.position.z = z; eye.updateMatrixWorld(); near.push([grass.choose(eye, most), grass.group.children[0].count]); }
const cover = { drawn: grass.drawn, near, meshes: grass.group.children.length };
grass.dispose();
cover.left = field.children.length;
const levels = [...models.keys()].map((k) => places.find((p) => p.path === k).levels?.map((l) => [l.triangles, l.screen ?? null]) ?? null);
now = { triangles: 0 };
const inView0 = parent.children[0].children.filter((m) => m.isMesh).map((m) => m.count);
step();
const inView = parent.children[0].children.filter((m) => m.isMesh).map((m) => m.count);
drawn.dispose();
steps.push(shown());

// one of two houses put 7 m to the side, as a rally item dragged (rally_edit3d.js), beside a tree that has no model
const aside = new THREE.InstancedMesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial(), 3), yard = new THREE.Group();
const stood = [["/Game/T", -20], ["/Game/H", -10], ["/Game/H", -12]].map(([path, z], i) => {
  const matrix = new THREE.Matrix4().makeTranslation(0, 0, z);
  aside.setMatrixAt(i, matrix);
  return { path, x: 0, y: 0, z, house: true, matrix, shapes: [{ mesh: aside, i }] };
});
const theirs = g.gameModels(models, new Map([["/Game/T_Wall", new THREE.Texture()]]), stood, yard), front = new THREE.PerspectiveCamera(60, 1.5, 0.3, 20000);
const xOf = (mesh, i) => { const m = new THREE.Matrix4(); mesh.getMatrixAt(i, m); return m.elements[12]; };
const models3d = () => yard.children[0].children.filter((m) => m.isMesh && m.count).flatMap((m) => m.userData.places.map((p, i) => [stood.indexOf(p), xOf(m, i)])).sort();
const put = (i, x) => theirs.move(aside, i, new THREE.Matrix4().makeTranslation(x, 0, stood[i].z), new THREE.Matrix4().makeTranslation(x, 0, 0));
front.updateMatrixWorld();
theirs.choose(front, 1e6);
const move = { before: models3d(), simple: [...aside.userData.shown] };
move.known = [put(1, 5), put(1, 7), put(0, 3), theirs.move(boxes, 0, new THREE.Matrix4(), new THREE.Matrix4())];
theirs.choose(front, 1e6);
move.after = models3d();
move.shape = xOf(aside, 0);
move.placeOf = [0, 1].map((i) => stood.indexOf(theirs.placeOf(aside, i)));
theirs.dispose();
move.end = [0, 1, 2].map((i) => xOf(aside, i)).concat(aside.count, "shown" in aside.userData);
// other places, as the items made again: with the models there, as many as there is room for
const spot = (path, z) => ({ path, x: 0, y: 0, z, house: true, matrix: new THREE.Matrix4().makeTranslation(0, 0, z), shapes: [] });
const other = new THREE.Group(), few = g.gameModels(models, new Map([["/Game/T_Wall", new THREE.Texture()]]), [-10, -12].map((z) => spot("/Game/H", z)), other);
move.again = [[spot("/Game/H", -30)], ["/Game/H", "/Game/H", "/Game/H"].map((p, i) => spot(p, -30 - i)), [spot("/Game/U", -30)]].map((list) => {
  const all = few.again(list);
  few.choose(front, 1e6);
  return [all, few.drawn, other.children[0].children.filter((m) => m.isMesh).reduce((n, m) => n + m.count, 0)];
});
few.dispose();
console.log(JSON.stringify({
  model: [model.name, [...model.position], [...model.normal], [...model.uv], [...model.index]],
  bad: [tried("cut.model"), tried("html.model")],
  looks: [...model.materials, ...tree.materials].map(g.lookOf),
  more: [...read("car.model").materials, ...read("stone.model").materials, ...read("grass.model").materials].map(g.lookOf),
  textures: g.texturesOf(models),
  view: xs([at(0, -30), at(0, 100), at(5, 30), at(0, -49), at(0, -51), at(0, -149), at(0, -151), at(0, -9000), at(0, -300, 40)]),
  most: [1500, 1300, 5, 0].map((n) => xs([at(0, -47), at(0, -45), at(0, -46)], n)),
  heavy: xs([at(0, -45, 10, [{ triangles: 900 }]), at(0, -900)], 500),
  old: [old.lighter.length, old.index.length], lighter: model.lighter.map((l) => [l.screen, [...l.position], [...l.index]]), levels,
  map, move, dressed, cover, drawn: drawn.drawn, steps, picks, inView: [...inView0, ...inView], hits, left: parent.children.length,
}));
"""

WALL = {
    "name": "MI_Wall",
    "blend": "BLEND_Opaque",
    "twoSided": False,
    "clip": 0.333,
    "textures": {"Tex Color": "/Game/T_Wall", "Tex Normal": "/Game/T_Wall_N"},
    "scalars": {"Tiling M": 2, "Global_ColorIntensity": 1.5},
    "colours": {"Color Mult": [0.5, 1, 0.2, 0]},
}
UNREAD = {"name": "MI_Unread", "parents": [], "error": "it could not be read", "textures": {}, "scalars": {}}
GLASS = {"name": "MI_Glass", "blend": "BLEND_Translucent", "textures": {"T_Noises_M": "/Game/T_N"}, "scalars": {}}
LEAF = {
    "name": "MI_Leaf",
    "blend": "BLEND_Masked",
    "twoSided": True,
    "clip": 0.25,
    "textures": {"ColorOpacity": "/Game/T_Leaf"},
    "scalars": {"BaseColorIntensity": 2},
    "colours": {},
}


PAINT = {
    "name": "MI_White",
    "parents": ["/Game/M_Main"],
    "blend": "BLEND_Opaque",
    "textures": {
        "Color_UDIM_1001": "/Game/T_Car",
        "Masks_UDIM_1001": "/Game/T_Car_ID",
        "Color_UDIM_1002": "/Game/T_Car2",
        "Masks_UDIM_1002": "/Game/T_Car2_ID",
    },
    "scalars": {},
    "colours": {"BodyColor(R)": [0.5, 0, 0, 0]},
}
BLUE = PAINT | {"name": "MI_Blue", "colours": {"BodyColor(R)": [0, 0, 1, 0]}}
WINDOW = {
    "name": "MI_Window",
    "parents": ["/Game/M_Glass"],
    "blend": "BLEND_Translucent",
    "textures": {"BaseColor": "/Game/T_Misc"},
    "scalars": {},
}
STONE = {
    "name": "MI_Stone",
    "blend": "BLEND_Opaque",
    "textures": {"Simple_BaseColor_Texture": "/Game/T_Rock"},
    "scalars": {"Simple_Tile_U": 3},
    "colours": {"Simple_AlbedoControls": [0.5, 0.25, 2, 0], "Simple_BaseColorTintMultiply": [1, 0.5, 1, 1]},
}
GREY = {
    "name": "MI_Grass",
    "parents": ["/Game/M_GrassNew"],
    "blend": "BLEND_Masked",
    "textures": {"ColorOpacity": "/Game/T_Grey", "ColorVariation": "/Game/T_Green"},
    "scalars": {"ColorVariation Tile": 750},
    "switches": {"Use Color Variation": True},
}


def model(name: str, materials: list[dict], lighter: bool | None = True) -> bytes:
    """Three vertices, a triangle for each material, two uv channels and a colour, as acr-textures' Model.cs writes; with a
    version of its first material alone, one uv and no colour (lighter=None: a file that says nothing of any)."""
    sections = [{"first": 3 * i, "count": 3, "material": i} for i in range(len(materials))]
    n = 3 * len(materials)
    head = {"name": name, "vertices": 3, "indices": n, "uvs": 2, "colour": True}
    more = {"vertices": 3, "indices": 3, "uvs": 1, "colour": False, "sections": sections[:1], "screen": 0.25}
    head |= {} if lighter is None else {"lighter": [more] if lighter else [], "picture": 0}
    text = json.dumps({**head, "sections": sections, "materials": [{"colours": {}, **m} for m in materials]}).encode()
    text += b" " * (-len(text) % 4)
    arrays = struct.pack("<18f12f3I", *range(18), *range(100, 112), 0, 0, 0) + struct.pack(
        f"<{n}I", *[0, 1, 2] * (n // 3)
    )
    if lighter:
        arrays += struct.pack("<18f6f3I", *range(18), *range(6), 2, 1, 0)
    return b"ACRM" + struct.pack("<I", len(text)) + text + arrays


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    at = tmp_path_factory.mktemp("js")
    three = (WEB / "vendor" / "three" / "three.module.min.js").as_uri()
    for name in ("ground_textures3d", "game_models3d", "ground_cover3d"):
        js = (WEB / f"{name}.js").read_text(encoding="utf-8")
        js = js.replace('from "three"', f'from "{three}"')
        js = js.replace("./ground_textures3d.js", "./ground_textures3d.mjs").replace(
            "./game_models3d.js", "./game_models3d.mjs"
        )
        (at / f"{name}.mjs").write_text(js, encoding="utf-8")
    house = model("SM_House", [WALL, GLASS])
    for name, data in {
        "house": house,
        "tree": model("SM_Tree", [LEAF], lighter=False),
        "old": model("SM_Old", [WALL], lighter=None),
        "unread": model("SM_Unread", [UNREAD]),
        "car": model("SM_Car", [WINDOW, PAINT]),
        "two": model("SM_Two", [PAINT, PAINT]),
        "blue": model("MI_Blue", [BLUE]),
        "stone": model("SM_Stone", [STONE]),
        "grass": model("SM_Grass", [GREY, GREY | {"switches": {"Use Color Variation": False}}]),
        "cut": house[:-4],
        "html": b"<!doctype html>" * 20,
    }.items():
        (at / f"{name}.model").write_bytes(data)
    (at / "run.mjs").write_text(RUN.replace("THREE_URL", three), encoding="utf-8")
    out = subprocess.run([node, "run.mjs"], cwd=at, capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_model_is_read_with_its_first_uv(got):
    name, position, normal, uv, index = got["model"]
    assert name == "SM_House" and position == list(range(9)) and normal == list(range(9, 18))
    assert uv == list(range(100, 106)) and index == [0, 1, 2, 0, 1, 2]
    assert got["bad"] == ["a model cut short", "not a model"]


def test_a_material_is_drawn_in_its_colour_texture(got):
    wall, glass, leaf = got["looks"]
    assert wall["texture"] == "/Game/T_Wall" and wall["tiling"] == 2 and wall["clip"] == 0 and not wall["twoSided"]
    assert wall["tint"] == pytest.approx([0.75, 1.5, 0.3])
    assert glass["texture"] is None and glass["glass"] and not wall["glass"]
    assert leaf["texture"] == "/Game/T_Leaf" and leaf["clip"] == 0.25 and leaf["twoSided"] and leaf["tint"] == [2, 2, 2]
    assert got["textures"] == ["/Game/T_Wall", "/Game/T_Leaf"]


def test_a_models_lighter_versions_are_read(got):
    ((screen, position, index),) = got["lighter"]
    assert screen == 0.25 and position == list(range(9)) and index == [2, 1, 0]
    assert got["old"] == [0, 3]  # a file without any


def test_each_in_view_is_as_detailed_as_in_the_game(got):
    """Lighter once it takes less of the view than the model says, however far; one beside the camera wherever it looks."""
    beside, *ahead = got["view"]
    assert beside == [5, 30, 0]
    assert ahead == [[0, z, n] for z, n in ((-30, 0), (-49, 0), (-51, 1), (-149, 1), (-151, 2), (-300, 1), (-9000, 2))]


def test_the_triangles_go_to_those_that_look_largest(got):
    enough, less, pictures, none = got["most"]
    assert enough == [[0, -45, 0], [0, -46, 1], [0, -47, 2]]
    assert less == [[0, -45, 0], [0, -46, 2], [0, -47, 2]]
    assert pictures == [[0, -45, 2], [0, -46, 2]] and none == []
    assert got["heavy"] == [[0, -900, 2]]  # one too heavy does not keep the others out


def test_a_simple_shape_goes_only_where_the_game_model_is(got):
    # not the tree, one of its textures is not there, nor the one whose material could not be read
    assert got["drawn"] == 2
    start, first, there, same, behind, back, off, end = got["steps"]
    assert end == [-10, -2000, -20]  # as they were made
    assert start == off == [-20, -10, -2000]  # the one that has no model first
    assert behind == [-20, -2000]  # it looks the other way
    assert first == [-20] and there == same == back == [-20, -10]
    first, there, same, behind, back, off = got["picks"]  # as many numbers as sets drawn
    assert 0 < first < there == same < behind < back < off
    assert got["inView"] == [0, 1, 0, 0]  # the lighter one, then no triangle left for any
    assert got["levels"] == [[[2, None], [1, 0.25]], None, None] and got["left"] == 0


def test_a_model_goes_where_its_simple_shape_is_put(got):
    move = got["move"]
    assert move["before"] == [[1, 0], [2, 0]] and move["simple"] == [0]  # two models, and the tree's simple shape
    assert move["known"] == [True, True, True, False]  # not a shape of another view
    assert move["after"] == [[1, 7], [2, 0]]  # from where it was placed, not from where it was last
    assert move["shape"] == 3 and move["placeOf"] == [-1, 1]
    assert move["again"] == [[True, 1, 1], [False, 2, 2], [False, 0, 0]]
    assert move["end"] == [3, 7, 0, 3, False]  # without the models, the shapes are where they were put


def test_a_click_finds_a_model_by_its_box(got):
    (near, *_), missed = got["hits"]
    assert near == pytest.approx(92) and missed == []


def test_each_of_the_games_base_materials_gives_its_colours(got):
    window, car, stone, grass, plain = got["more"]
    assert window["glass"] and window["texture"] is None
    assert [car[k] for k in ("texture", "mask", "next", "nextMask")] == [
        f"/Game/T_Car{n}" for n in ("", "_ID", "2", "2_ID")
    ]
    assert car["paint"] == [[0.5, 0, 0]] + [[1, 1, 1]] * 5
    assert stone["texture"] == "/Game/T_Rock" and stone["tiling"] == 3
    assert stone["tint"] == [0.5, 0.25, 0.5] and (stone["saturation"], stone["power"]) == (0.25, 2)
    assert (grass["hue"], grass["across"]) == ("/Game/T_Green", 7.5) and "hue" not in plain


def test_a_model_takes_the_materials_it_is_placed_with(got):
    # the one of its kind, whatever its slot; not drawn as long as one is not there
    assert got["dressed"] == {
        "/Game/Car||/Game/Blue": ["MI_Window", "MI_Blue"],
        "/Game/Car|": ["MI_Window", "MI_White"],
        "/Game/Two|/Game/Blue|": ["MI_Blue", "MI_White"],  # one given, for one of the two
        "/Game/Stone|/Game/Leaf": ["MI_Blue"],
    }


def test_the_map_from_above_has_the_models_and_not_their_simple_shapes(got):
    # the house in its square at its lightest, and the tree that has no model as its shape
    assert got["map"] == {"simple": [-20], "seen": 0, "drawn": [[3, 1]], "after": [True, 2, False]}


def test_grass_and_stones_are_drawn_around_the_camera_only(got):
    cover = got["cover"]
    assert cover["near"] == [[4, 2], [4, 2], [2, 1], [2, 1]]
    assert cover["meshes"] == 1 and cover["drawn"] == 0  # one of its meshes has no picture
    assert cover["left"] == 0
