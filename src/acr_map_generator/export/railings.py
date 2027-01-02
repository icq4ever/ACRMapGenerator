"""What stands at a bridge's edge: the game's nearest piece (pick, of game_assets.BRIDGE_GUARDS), else meshes of our own,
in a metal of the game's (METAL, a template's acr_material) or in the colours of one small picture (its acr_texture).
The game has no upright bars nor heavy barrier that repeat along a bridge: those are always our own.

A mesh of our own is 1 m high and SEG long, x along it, the road at -z; a piece is stretched to its height. The styles a run can
have (core.stage.RoadsideRun): `bars` and `rails` are meshes of their own; `guarded` is bars behind the game's
guardrail, `wall_bars` bars on a low wall (roadside.build_objects puts these together)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .dds import write_bc1_dds
from .game_assets import BRIDGE_GUARDS

SEG = 2.0  # m per piece, a post at both ends
THICK = 0.12  # m
HEIGHT = 1.0  # m above what it stands on: 1 to 1.1 m on most large bridges in the point cloud
LOW_WALL = 0.45  # m: the wall under `wall_bars`
STYLES = {"bars": "bars", "rails": "rails", "guarded": "bars", "wall_bars": "bars"}  # style -> its mesh
METAL = "/Game/Props/AlsaceProps/SaverneCityGuardrailA/MI_SaverneCityGuardrailA"  # a town railing's light grey
METAL_SCALE = 1 / 4.41  # of its UV0 per m, as on the game's railing; its cleanest strip: u 0.01 to 0.14, v from 0.2
# sRGB, as the viewer's railing_<colour> (viewer3d.js); without a colour: METAL
COLOURS = {
    "white": (226, 226, 220),
    "green": (62, 98, 78),
    "blue": (44, 92, 160),
    "turquoise": (52, 150, 160),
    "red": (158, 52, 46),
    "yellow": (206, 176, 78),
}
TEXTURE = "render/railings.dds"
STRETCH = (0.55, 1.5)  # how much a piece of the game's is stretched to the height, at most
SIZE, BAND = 256, 32  # px: the picture, a colour's band


def pick(style: str, height: float, colour: str | None = None) -> str | None:
    """The game's piece (its name in BRIDGE_GUARDS) a guard is drawn with: of the style's, the nearest in height; None
    when none is near, or when a colour is asked for (the game's pieces have their own)."""
    if colour is not None:
        return None
    near = [
        (abs(np.log(height / m.top)), name)
        for name, m in BRIDGE_GUARDS.items()
        if style in m.styles and STRETCH[0] <= height / m.top <= STRETCH[1]
    ]
    return min(near)[1] if near else None


def game_piece(name: str) -> dict:
    """How the builder draws that piece in a template's frame (acr_render): from 0 to its seg along x, 1 m high, the
    middle of its depth at z = 0, the road at -z."""
    m = BRIDGE_GUARDS[name]
    across = m.squeeze * sum(m.depth) / 2
    return {
        "mesh": m.path,
        "material": None,
        "lod": 0,
        "transform": {
            "position": [round(-m.start, 4), 0.0, round(-across, 4)],
            "rotation": [0.0, 0.0, 0.0, 1.0],
            "scale": [1.0, round(1 / m.top, 5), m.squeeze],
            "matrix": None,
        },
    }


def depth(name: str) -> float:
    """m across the road, as that piece of the game's is drawn."""
    m = BRIDGE_GUARDS[name]
    return round((m.depth[1] - m.depth[0]) * m.squeeze, 3)


def stand_in(name: str) -> tuple[list[tuple], str]:
    """That piece for the previews without the game's files: boxes as `boxes`, over its own length, and a material."""
    m = BRIDGE_GUARDS[name]
    d = depth(name) / 2
    if "wall" in m.styles:
        return [(0, m.seg, 0.0, 1.0, -d, d)], "parapet_stone"
    bars = np.arange(0.1, m.seg, 0.13)
    return [
        (0, m.seg, 0.0, 0.4, -d, d),
        (0, m.seg, 0.95, 1.0, -0.03, 0.03),
        *((x - 0.01, x + 0.01, 0.4, 0.96, -0.01, 0.01) for x in bars),
    ], "parapet_stone"


def template(style: str | None, colour: str | None) -> str:
    """The name of the pieces of a railing, after roadside.RAILING_TEMPLATE."""
    return f"{STYLES[style or 'bars']}_{colour or 'metal'}"


def templates() -> list[str]:
    return [f"{m}_{c}" for m in ("bars", "rails") for c in ("metal", *COLOURS)]


def boxes(mesh: str) -> list[tuple]:
    """(x0, x1, y0, y1, z0, z1) of a mesh's parts."""
    if mesh == "bars":  # upright bars between two rails, a flat handrail on top
        bars = np.linspace(0, SEG, 17)[1:-1]
        return [
            (0, SEG, 0.95, 1.0, -0.045, 0.045),
            (0, SEG, 0.10, 0.14, -0.02, 0.02),
            *((x - 0.01, x + 0.01, 0.12, 0.96, -0.01, 0.01) for x in bars),
            *((x - 0.035, x + 0.035, -0.05, 0.96, -0.035, 0.035) for x in (0.0, SEG)),
        ]
    return [  # a heavy bridge barrier: three rails on the road's side of strong posts
        *((0, SEG, y - 0.055, y + 0.055, -0.12, -0.02) for y in (0.36, 0.65, 0.945)),
        *((x - 0.06, x + 0.06, -0.05, 0.97, -0.02, 0.12) for x in (0.0, SEG)),
    ]


def dress(name: str) -> dict:
    """What the builder draws that template's mesh in."""
    return {"acr_material": METAL} if name.endswith("_metal") else {"acr_texture": TEXTURE}


def uv(mesh: str, colour: str, pos: np.ndarray, nrm: np.ndarray) -> np.ndarray:
    """Of `boxes(mesh)` as one mesh: the middle of the colour's band; the metal at the game's own scale, along each part's
    length, each from another place of the picture's cleanest strip."""
    if colour != "metal":
        return np.tile([0.5, (list(COLOURS).index(colour) + 0.5) * BAND / SIZE], (len(pos), 1))
    parts = pos.reshape(len(boxes(mesh)), -1, 3)
    low, size = parts.min(axis=1, keepdims=True), np.ptp(parts, axis=1)
    along = np.repeat(size.argmax(axis=1), parts.shape[1])
    out = np.abs(nrm).argmax(axis=1)
    across = np.where(out == along, (along + 2) % 3, 3 - along - out)  # an end's: either of its sides
    at = ((parts - low) * METAL_SCALE).reshape(-1, 3)
    row = np.arange(len(pos))
    shift = np.repeat(np.arange(len(parts)) * 0.618 % 1, parts.shape[1])
    return np.column_stack([0.015 + 0.09 * shift + at[row, across], 0.25 + 0.25 * shift + at[row, along]])


def write_texture(ir_dir: Path) -> int:
    """TEXTURE in the Stage IR folder; its size in bytes."""
    img = np.zeros((SIZE, SIZE, 3), np.uint8)
    for k, rgb in enumerate(COLOURS.values()):
        img[k * BAND : (k + 1) * BAND] = rgb
    path = Path(ir_dir) / TEXTURE
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_bc1_dds(path, img)
