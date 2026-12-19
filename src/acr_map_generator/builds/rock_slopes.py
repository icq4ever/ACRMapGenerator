"""The map's view of the rocky slopes (process/rock_slopes.py): which steep ground beside the road is rock with the
Terrain step's choices, saved or not."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ..core import manifest
from ..core.stage import load_stage_terrain

COLOURS = ((0, 0, 0, 0), (64, 120, 255, 120), (224, 72, 40, 190))  # the map's: nothing, steep but not rock, rock
READS = ("corridor", "centreline", "junctions", "scenery")  # the steps whose output it is made from
VERSION = 1  # raised when the same ground and choices make other pictures (a change of the code)
NEAR_M = 60.0  # m from the road's edge: the figures count the ground this near

_lock = threading.Lock()  # one view at a time: a slider moved again waits, then finds the ground read already
_last: tuple[str, object] | None = None  # (what it was read from, its Slopes), for the last stage looked at


def _sources(st) -> str:
    """What the steep ground was found from: those steps as built, and the road's edges drawn by hand."""
    from ..core.road_edges import read_edges

    steps = manifest.load(st.area).get("steps", {})
    made = [(s, (r := steps.get(s) or {}).get("fingerprint"), r.get("built_at")) for s in READS]
    return json.dumps([str(st.path), made, read_edges(st.path)])


def rock_slopes_view(stage_id: str) -> dict:
    """The rocky slopes as map overlays: one PNG per tile with steep ground, rock in one colour and the rest of it in
    another (into <stage>/build/viewer/, kept while nothing they come from changes), and how much there is of each
    within NEAR_M of the road (`steep_m2`, `rock_m2`). `version` changes with the pictures."""
    from ..process.rock_slopes import Slopes

    global _last
    with _lock:
        st = load_stage_terrain(stage_id)
        made = {"stage_id": stage_id, "exists": False}
        if any(manifest.layer_path(st.area, k) is None for k in ("terrain_fine", "centreline")):
            return made
        from ..core.rock_slopes import WHERE, RockSlopesConfig

        cfg = st.config.rock_slopes or RockSlopesConfig()
        sources = _sources(st)
        version = hashlib.sha256(f"{VERSION}|{sources}|{cfg.model_dump_json(include=WHERE)}".encode()).hexdigest()[:12]
        folder = st.area.data_dir / "viewer"
        folder.mkdir(parents=True, exist_ok=True)
        index = folder / "rock_slopes.json"
        try:
            kept = json.loads(index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        if kept.get("version") != version or not all((folder / t["file"]).is_file() for t in kept["tiles"]):
            if _last is None or _last[0] != sources:
                _last = (sources, Slopes(st))
            kept = {"version": version, **_draw(_last[1], cfg, folder, st.area.crs)}
            index.write_text(json.dumps(kept), encoding="utf-8")
    tiles = [{**{k: v for k, v in t.items() if k != "file"}, "path": str(folder / t["file"])} for t in kept["tiles"]]
    return {**made, "exists": True, **kept, "tiles": tiles, "near_m": NEAR_M}


def _draw(slopes, cfg, folder: Path, crs: str) -> dict:
    """The tiles' pictures and the areas."""
    from PIL import Image

    from ..process.rock_slopes import on_cores

    tiles = [(t, f) for t, f in slopes.faces(cfg.min_slope_deg).items() if len(f.row)]
    if not tiles:
        return {"tiles": [], "steep_m2": 0, "rock_m2": 0}
    # each tile's corners on the map (EPSG:3857), all at once: its top left, top right and bottom left
    x, y = np.array([f.origin for _, f in tiles]).T
    size = np.array([f.shape[0] * f.res for _, f in tiles])
    to_map = Transformer.from_crs(crs, "EPSG:3857", always_xy=True)
    u, v = to_map.transform(np.stack([x, x + size, x], 1), np.stack([y, y, y - size], 1))
    palette = [c for colour in COLOURS for c in colour[:3]]
    clear = bytes(colour[3] for colour in COLOURS)

    def one(k: int) -> tuple:
        (ix, iy), faces = tiles[k]
        rock = faces.rock(cfg)
        # A tile is so small that the map's projection only turns and scales it: each picture cell takes the ground
        # cell under it, found from the corners.
        n = faces.shape[0]
        right = np.array([u[k, 1] - u[k, 0], v[k, 1] - v[k, 0]]) / n  # a ground cell to the right, on the map (m)
        down = np.array([u[k, 2] - u[k, 0], v[k, 2] - v[k, 0]]) / n  # and one down
        ends_u = u[k, 0] + n * np.array([0, right[0], down[0], right[0] + down[0]])
        ends_v = v[k, 0] + n * np.array([0, right[1], down[1], right[1] + down[1]])
        west, east, south, north = ends_u.min(), ends_u.max(), ends_v.min(), ends_v.max()
        step = np.hypot(*right)
        w, h = max(round((east - west) / step), 1), max(round((north - south) / step), 1)
        du = west + (np.arange(w) + 0.5) * (east - west) / w - u[k, 0]
        dv = north - (np.arange(h)[:, None] + 0.5) * (north - south) / h - v[k, 0]
        back = np.linalg.inv(np.column_stack([right, down]))
        col = np.floor(back[0, 0] * du + back[0, 1] * dv).astype(np.int32)
        row = np.floor(back[1, 0] * du + back[1, 1] * dv).astype(np.int32)
        cells = np.pad(faces.steep().astype(np.uint8) + rock, 1)  # nothing all round, for what falls off the tile
        picture = Image.fromarray(cells[np.clip(row + 1, 0, n + 1), np.clip(col + 1, 0, n + 1)], "P")
        picture.putpalette(palette)
        name = f"rock_slopes_{ix}_{iy}.png"
        picture.save(folder / name, transparency=clear)
        near = faces.edge_m <= NEAR_M
        return name, (west, south, east, north), near.sum(), rock[faces.row, faces.col][near].sum()

    made = on_cores(one, range(len(tiles)))
    west, south, east, north = np.array([m[1] for m in made]).T
    to_lonlat = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    (lon0, lat0), (lon1, lat1) = to_lonlat.transform(west, south), to_lonlat.transform(east, north)
    cell = slopes.res**2
    return {
        "tiles": [
            {
                "file": m[0],
                "south_west": [float(lat0[k]), float(lon0[k])],
                "north_east": [float(lat1[k]), float(lon1[k])],
            }
            for k, m in enumerate(made)
        ],
        "steep_m2": round(float(sum(m[2] for m in made)) * cell),
        "rock_m2": round(float(sum(m[3] for m in made)) * cell),
    }
