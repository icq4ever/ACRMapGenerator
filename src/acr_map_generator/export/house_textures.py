"""The textures of the houses built from outlines (export/houses.py): the openings of their walls in one atlas, and
their roofs. Drawn here (no game art, no photos), written to the Stage IR's render/ folder as BC1.

The atlas (WALLS) has COLS cells across, each one bay (facades.BAY_M) by one storey (facades.FLOOR_M), and two rows per
wall: its ground floor over its upper floors. The walls are those of the stage's [scenery] houses, "plaster",
"stone" or "photos" (some of each, by what a house's photo shows: LOOKS), then the shed's (SHED). The shed's ground floor uses few of its cells: the first four are plain colours
(SWATCHES), for what stands out of a wall. It is written as two square halves (HALVES): the builder drops the mips over
2048 a side.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.spatial import cKDTree

from .dds import write_bc1_dds
from .facades import BAY_M, CELL, FLOOR_M, GLASS, IRON, _Canvas, _shade

COLS = 8
MATERIAL_BYTES = 290_000  # what the material the builder makes for each texture adds to the installed stage
WALLS = "walls"  # the atlas, as a face names it: in_half says which file
HALVES = ("render/house_walls_0.dds", "render/house_walls_1.dds")
FLAT = "render/house_roof_flat.dds"
SHEET = "render/house_roof_sheet.dds"
# clay tiles by age and light: (the roof's colour on an aerial photo is set against them)
TILES = ((201, 146, 108), (184, 122, 88), (160, 112, 88), (148, 124, 104))
TILE_M = (1.9, 2.2)  # m a tile texture covers along the eaves and down the roof
FLAT_M = 4.0
SEED = 20261223

# the cells of a ground floor ...
DOOR, GATE, GRILLE, SMALL, BARE, SHOP, SHUTTER, ENTRANCE = range(COLS)
# ... and of an upper floor (BARE too)
WINDOW, BLIND, LITTLE, BALCONY, _, GLAZED, LONG_BALCONY, PAIR = range(COLS)
SWATCHES = {
    "wood": (0, (86, 60, 42)),
    "iron": (1, (46, 46, 48)),
    "tile": (2, (150, 98, 72)),
    "pale": (3, (222, 220, 212)),
}

WOODS = ((92, 58, 36), (70, 44, 30), (128, 84, 48), (62, 74, 62))
BLINDS = ((96, 66, 44), (200, 196, 186), (84, 112, 82), (120, 86, 56))
STONE_FRAME = 1.13  # dressed stone: lighter than the wall
MORTAR = (198, 186, 160)
STONE_M = 0.19  # m: a rubble stone, about
BRICK_M = (0.27, 0.075)  # m: a brick with its joint
# (ground floor, upper floors): ("plain" | "rubble" | "brick", colour)
PLASTER = (
    (("plain", (222, 214, 196)), ("plain", (232, 226, 210))),
    (("plain", (204, 184, 148)), ("plain", (216, 198, 162))),
    (("plain", (226, 226, 220)), ("plain", (236, 235, 229))),
    (("rubble", (172, 156, 128)), ("plain", (214, 190, 152))),
    (("plain", (196, 160, 124)), ("plain", (208, 172, 136))),
    (("plain", (206, 200, 188)), ("plain", (218, 212, 200))),
    (("rubble", (176, 161, 132)), ("rubble", (184, 168, 138))),
)
STONE = (
    (("rubble", (180, 164, 132)), ("rubble", (188, 172, 140))),
    (("rubble", (164, 152, 130)), ("rubble", (170, 158, 136))),
    (("rubble", (172, 152, 120)), ("rubble", (182, 162, 128))),
    (("rubble", (176, 161, 132)), ("plain", (208, 188, 152))),
    (("rubble", (156, 146, 128)), ("rubble", (164, 154, 136))),
    (("rubble", (172, 156, 128)), ("plain", (222, 212, 190))),
    (("rubble", (186, 166, 130)), ("rubble", (194, 174, 138))),
)
PHOTOS = (
    PLASTER[2],
    PLASTER[5],
    PLASTER[1],
    PLASTER[4],
    STONE[0],
    STONE[2],
    (("plain", (178, 170, 156)), ("brick", (158, 98, 74))),
)
LOOKS = {"white": (0, 1), "colour": (2, 3), "stone": (4, 5), "brick": (6,), None: (0, 1, 2, 3)}  # of PHOTOS' walls
STYLES = {"plaster": PLASTER, "stone": STONE, "photos": PHOTOS}
SHED = len(PLASTER)  # the wall after the style's own
ROWS = 2 * (SHED + 1)


def tile_texture(k: int) -> str:
    return f"render/house_roof_tile_{k}.dds"


def _rubble(rng, rgb) -> np.ndarray:
    """A cell of rubble masonry that tiles across its edges: stones of uneven size and tint (the nearest of scattered
    points, wider than high) in mortar, as light on the whole as `rgb`."""
    n = int(BAY_M * FLOOR_M / STONE_M**2)
    p = rng.uniform(0, 1, (n, 2))
    size = np.array([BAY_M, FLOOR_M * 1.35])  # flatter than wide
    for _ in range(2):  # pushed apart: fewer slivers
        _, i = cKDTree(p * size, boxsize=size).query(p * size, k=2)
        away = p - p[i[:, 1]]
        p = (p + 0.12 * (away - np.round(away))) % 1.0
    u = (np.arange(CELL) + 0.5) / CELL
    q = np.stack(np.meshgrid(u, u), axis=-1) * size
    d, i = cKDTree(p * size, boxsize=size).query(q.reshape(-1, 2), k=2)
    tint = 1.0 + rng.normal(0, 0.10, n)[:, None] + rng.normal(0, 0.008, (n, 3))
    stone = np.asarray(rgb, float) * tint[i[:, 0]].reshape(CELL, CELL, 3)
    k = np.clip(((d[:, 1] - d[:, 0]).reshape(CELL, CELL) - 0.012) / 0.03, 0, 1)[..., None]  # joints a few cm wide
    a = np.asarray(MORTAR, float) * 0.93 * (1 - k) + stone * k
    return (a * (np.asarray(rgb, float) / a.mean((0, 1)))).astype(np.float32)


def _brick(rng, rgb) -> np.ndarray:
    """A cell of brickwork that tiles across its edges, each course half a brick off the last, as light on the whole as
    `rgb`."""
    n, m = round(BAY_M / BRICK_M[0]), round(FLOOR_M / BRICK_M[1] / 2) * 2
    u = (np.arange(CELL) + 0.5) / CELL
    row, y = np.divmod(u * m, 1)
    x = (u[None, :] * n + 0.5 * (row[:, None] % 2)) % n
    joint = (y[:, None] < 0.16) | (x % 1 < 0.05)
    tint = 1.0 + rng.normal(0, 0.07, (m, n))[row.astype(int)[:, None], x.astype(int)]
    a = np.where(joint[..., None], np.asarray(MORTAR, float) * 0.9, np.asarray(rgb, float) * tint[..., None])
    return (a * (np.asarray(rgb, float) / a.mean((0, 1)))).astype(np.float32)


class _Wall:
    """Two rows of cells: a wall's ground floor (row 0) and its upper floors (row 1). Metres from the cell's lower
    left corner."""

    def __init__(self, rng, ground, upper, frame, wood, plinth, blind):
        self.cv = _Canvas()
        self.cv.px = np.zeros((2 * CELL, COLS * CELL, 3), np.float32)
        self.wood, self.blind, self.framed = wood, blind, frame is not None
        self.under = (ground[1], upper[1])
        self.frame = frame or _shade(upper[1], 0.93)
        for row, (sort, rgb) in enumerate((ground, upper)):
            made = {"rubble": _rubble, "brick": _brick}.get(sort)
            cell = made(rng, rgb) if made else np.full((CELL, CELL, 3), rgb, np.float32)
            self.cv.px[row * CELL : (row + 1) * CELL] = np.tile(cell, (1, COLS, 1))
        # blotches and grain, one tile for every cell: the cells join in any order
        g = gaussian_filter(rng.normal(0, 1, (CELL, CELL)), 30, mode="wrap")
        fine = gaussian_filter(rng.normal(0, 1, (CELL, CELL)), 2.5, mode="wrap")
        self.cv.px *= (1 + 0.05 * np.tile(g / np.abs(g).max() + 0.4 * fine / np.abs(fine).max(), (2, COLS)))[..., None]
        y = np.linspace(FLOOR_M, 0, CELL)
        if plinth is not None:
            self.cv.px[:CELL][y < 0.95] = plinth
        self.cv.px[:CELL] *= (1 - 0.28 * np.exp(-y / 0.22))[:, None, None]  # damp at the foot of the wall

    def hole(self, col, row, x0, x1, y0, y1, fill, sill=True):
        w = 0.14
        if self.framed or not sill:
            self.cv.rect(col, row, x0 - w, y0 - (0 if y0 == 0 else w * 0.6), x1 + w, y1 + w * 1.3, self.frame)
        self.cv.rect(col, row, x0, y0, x1, y1, fill)
        if sill and y0 > 0:  # and its shadow
            self.cv.rect(col, row, x0 - 0.12, y0 - 0.09, x1 + 0.12, y0, _shade(self.frame, 1.03))
            self.cv.rect(col, row, x0 - 0.12, y0 - 0.14, x1 + 0.12, y0 - 0.09, _shade(self.under[row], 0.72))

    def recess(self, col, row, x0, x1, y0, y1):
        """The shadow the wall's thickness casts into an opening."""
        a = self.cv.px[row * CELL : (row + 1) * CELL, col * CELL : (col + 1) * CELL]
        sx, sy = CELL / BAY_M, CELL / FLOOR_M
        left, right, top, foot = int(x0 * sx), int(x1 * sx), int((FLOOR_M - y1) * sy), int((FLOOR_M - y0) * sy)
        a[top : top + int(0.17 * sy), left:right] *= 0.42
        a[top:foot, left : left + int(0.09 * sx)] *= 0.55

    def casement(self, col, row, x0, x1, y0, y1, down=0.0):
        """A window of two leaves; down: the part its blind covers."""
        cv, mid, half = self.cv, (x0 + x1) / 2, y0 + (y1 - y0) * 0.5
        cv.rect(col, row, x0, y0, x1, y1, self.wood)
        for a, b in ((x0 + 0.07, mid - 0.035), (mid + 0.035, x1 - 0.07)):
            cv.rect(col, row, a, y0 + 0.08, b, y1 - 0.07, GLASS)
            cv.rect(col, row, a, half + 0.08, b, y1 - 0.07, _shade(GLASS, 1.35))
            cv.rect(col, row, a, half + 0.02, b, half + 0.06, self.wood)
        if down:
            foot = y1 - (y1 - y0) * down
            cv.rect(col, row, x0 + 0.02, foot, x1 - 0.02, y1, self.blind)
            cv.lines(col, row, x0 + 0.02, x1 - 0.02, foot, y1, 0.07, 0.018, _shade(self.blind, 0.82))

    def window(self, col, row, x0, x1, y0, y1, down=0.0, sill=True):
        self.hole(col, row, x0, x1, y0, y1, GLASS, sill)
        self.casement(col, row, x0, x1, y0, y1, down)
        self.recess(col, row, x0, x1, y0, y1)

    def planks(self, col, x0, x1, y1):
        self.hole(col, 0, x0, x1, 0, y1, self.wood, False)
        self.cv.bars(col, 0, x0 + 0.16, x1 - 0.05, 0, y1, 0.16, 0.018, _shade(self.wood, 0.6))

    def draw(self) -> np.ndarray:
        cv = self.cv
        self.planks(DOOR, 1.2, 2.2, 2.15)
        self.recess(DOOR, 0, 1.2, 2.2, 0, 2.15)
        self.planks(GATE, 0.45, 2.95, 2.45)
        cv.rect(GATE, 0, 1.68, 0, 1.72, 2.45, _shade(self.wood, 0.45))
        self.recess(GATE, 0, 0.45, 2.95, 0, 2.45)
        self.window(GRILLE, 0, 1.2, 2.2, 0.95, 2.2)
        cv.bars(GRILLE, 0, 1.16, 2.24, 0.9, 2.25, 0.13, 0.025, IRON)
        for y in (1.2, 1.6, 2.0):
            cv.rect(GRILLE, 0, 1.14, y, 2.26, y + 0.025, IRON)
        self.hole(SMALL, 0, 1.4, 2.0, 1.45, 2.05, GLASS)
        self.recess(SMALL, 0, 1.4, 2.0, 1.45, 2.05)
        for col, sign in ((SHOP, _shade(self.wood, 1.1)), (SHUTTER, (176, 60, 48))):
            cv.rect(col, 0, 0.15, 0, 3.25, 2.85, (138, 134, 126))
            cv.rect(col, 0, 0.35, 0, 3.05, 2.35, (64, 66, 70))
            cv.rect(col, 0, 0.35, 2.4, 3.05, 2.8, sign)
        cv.rect(SHOP, 0, 0.45, 0.45, 2.1, 2.28, (58, 68, 78))
        cv.rect(SHOP, 0, 2.2, 0.05, 2.95, 2.28, (70, 82, 92))
        cv.lines(SHUTTER, 0, 0.4, 3.0, 0, 2.35, 0.09, 0.03, (126, 128, 130))
        for col in (SHOP, SHUTTER):
            self.recess(col, 0, 0.35, 3.05, 0, 2.35)
        self.hole(ENTRANCE, 0, 0.95, 2.45, 0, 2.6, (60, 64, 68), False)
        for x in (1.05, 1.74):
            cv.rect(ENTRANCE, 0, x, 0.05, x + 0.61, 2.1, (74, 86, 96))
        cv.rect(ENTRANCE, 0, 1.05, 2.18, 2.35, 2.52, (84, 96, 106))
        self.recess(ENTRANCE, 0, 0.95, 2.45, 0, 2.6)

        self.window(WINDOW, 1, 1.2, 2.2, 0.85, 2.2)
        self.window(BLIND, 1, 1.2, 2.2, 0.85, 2.2, 0.55)
        self.window(LITTLE, 1, 1.4, 2.0, 1.2, 1.9)
        self.window(BALCONY, 1, 1.2, 2.2, 0.13, 2.3, 0.3, sill=False)
        cv.rect(GLAZED, 1, 0.6, 0, 2.8, 2.6, (226, 226, 222))
        for k in range(6):
            for y in (0.95, 1.78):
                cv.rect(GLAZED, 1, 0.68 + 0.35 * k, y, 0.98 + 0.35 * k, y + 0.75, _shade(GLASS, 1.25))
        self.window(LONG_BALCONY, 1, 0.5, 1.5, 0.13, 2.3, 0.5, sill=False)
        self.window(LONG_BALCONY, 1, 2.0, 2.9, 0.95, 2.3, 0.2, sill=False)
        for x, down in ((0.45, 0.25), (2.05, 0.6)):
            self.window(PAIR, 1, x, x + 0.9, 0.9, 2.2, down)
        return cv.px


def _wall(rng, k: int, ground, upper) -> np.ndarray:
    rubble = ground[0] == "rubble"
    frame = _shade(upper[1], STONE_FRAME) if rubble else (None, (140, 138, 134), _shade(upper[1], 1.1))[k % 3]
    plinth = None if rubble else ((150, 146, 140), None, _shade(upper[1], 0.72), (128, 124, 120))[k % 4]
    return _Wall(rng, ground, upper, frame, WOODS[k % 4], plinth, BLINDS[k % 4]).draw()


def _shed(rng) -> np.ndarray:
    """Ribbed panels, with a shutter; the swatches in its first cells."""
    c = ("plain", (202, 203, 199))
    px = _Wall(rng, c, c, None, (150, 152, 150), (150, 149, 145), (200, 200, 196)).draw()
    x = np.tile((np.arange(CELL) + 0.5) / CELL * BAY_M, COLS)
    px = px * (1 - 0.10 * (x % 0.34 < 0.07) - 0.05 * (x % 0.34 > 0.27))[None, :, None]
    for col, rgb in SWATCHES.values():
        px[:CELL, col * CELL : (col + 1) * CELL] = rgb
    return px


def walls(style: str) -> np.ndarray:
    """The atlas of a style, ROWS * CELL x COLS * CELL x 3 uint8 (the same every time: seeded)."""
    rng = np.random.default_rng(SEED)
    px = np.vstack([*(_wall(rng, k, g, u) for k, (g, u) in enumerate(STYLES[style])), _shed(rng)])
    return np.clip(np.rint(px), 0, 255).astype(np.uint8)


def made_of(style: str, wall: int, floor: int = 1) -> str:
    """What a wall's ground floor (0) or upper floors are of: "plain", "rubble", "brick", or "sheet" (the shed's)."""
    return "sheet" if wall == SHED else STYLES[style][wall][min(floor, 1)][0]


def cell_uv(col: int, row: int) -> tuple[float, float, float, float]:
    """u0, v0, u1, v1 of a cell (v down the image), 1.5 texels in so its neighbours do not bleed."""
    e = 1.5 / CELL
    return (col + e) / COLS, (row + e) / ROWS, (col + 1 - e) / COLS, (row + 1 - e) / ROWS


def in_half(uv: list[tuple[float, float]]) -> tuple[str, list[tuple[float, float]]]:
    """The file a face of the atlas is in (one wall's cells: never across the two halves), and its uv there."""
    k = int(sum(v for _, v in uv) / len(uv) * 2)
    return HALVES[k], [(u, 2 * v - k) for u, v in uv]


def tiles(k: int) -> np.ndarray:
    """A roof of clay tiles (TILE_M), 256 x 256: eight channels across, six courses down; it repeats both ways."""
    rng = np.random.default_rng(SEED + 1)
    x = (np.arange(256) + 0.5) / 256
    u, v = np.meshgrid(x, x)
    s = 0.62 + 0.38 * np.abs(np.sin(u * np.pi * 8)) ** 0.7
    s *= np.where((v * 6) % 1 < 0.12, 0.72, 1.0)
    s *= rng.normal(1, 0.07, (6, 8))[(v * 6).astype(int), (u * 8).astype(int)]
    hue = 1 + rng.normal(0, 0.012, (6, 8, 3))[(v * 6).astype(int), (u * 8).astype(int)]
    a = np.asarray(TILES[k], float) * hue * s[..., None] / s.mean()
    return np.clip(np.rint(a), 0, 255).astype(np.uint8)


def flat_roof() -> np.ndarray:
    rng = np.random.default_rng(SEED + 2)
    g = gaussian_filter(rng.normal(0, 1, (256, 256)), 18, mode="wrap")
    f = gaussian_filter(rng.normal(0, 1, (256, 256)), 0.8, mode="wrap")
    s = 1 + 0.08 * g / np.abs(g).max() + 0.10 * f / np.abs(f).max()
    return np.clip(np.rint(np.array([178.0, 172.0, 162.0]) * s[..., None]), 0, 255).astype(np.uint8)


def sheet_roof() -> np.ndarray:
    """Ribbed metal sheets, the ribs down the roof."""
    x = (np.arange(256) + 0.5) / 256 * 12 % 1
    s = 1 - 0.16 * (x < 0.14) + 0.05 * (x > 0.86)
    return np.clip(np.rint(np.array([176.0, 178.0, 176.0]) * np.tile(s, (256, 1))[..., None]), 0, 255).astype(np.uint8)


def write(ir_dir: Path, style: str, used: set[str]) -> int:
    """The textures used (their paths in the Stage IR folder) written there; their size in bytes."""
    half = ROWS * CELL // 2
    atlas = walls(style) if used & set(HALVES) else None
    make = {t: lambda k=k: atlas[k * half : (k + 1) * half] for k, t in enumerate(HALVES)}
    make |= {FLAT: flat_roof, SHEET: sheet_roof}
    make |= {tile_texture(k): lambda k=k: tiles(k) for k in range(len(TILES))}
    (Path(ir_dir) / "render").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:  # the encoder is most of what the houses take to build
        return sum(pool.map(lambda t: write_bc1_dds(Path(ir_dir) / t, make[t]()), sorted(used)))
