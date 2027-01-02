"""What a built stage looks like on the map: the LiDAR centre line with its width and grade, the timing points and
where the start goes (built_view), the Stage IR (ir_view), the point cloud, terrain, surface, canopy and land cover
images, the fetch preview and the road's edges."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer

from .. import pipeline
from ..core import manifest
from ..core.curve import arc_length, left_normals
from ..core.files import beside, read_feature, read_line
from ..core.stage import load_stage
from . import view_cache

GRADE_BASE = 20.0  # m over which the grade is measured


SUGGEST_M = 1.5  # m: the LiDAR suggestion differs from the line by more than this: offered as a stretch


SUGGEST_PAD = 10.0  # m of the line kept at both ends of an offered stretch (it joins the line there)


CHECK_OFF_M = 4.0  # m from the OSM road: a stretch worth checking when the point cloud shows no road there


def built_view(stage_id: str, start_lonlat: tuple[float, float] | None = None) -> dict:
    """The built stage for the map: the LiDAR centre line (lon, lat) with per-point distance, height, width,
    grade and confidence; the timing points on it; the start as the build places it, and why.

    start_lonlat: the start placemark as it is now (moved in the app since the stage file was written); the start
    is judged from there at once, and "pending" says a build is needed to use it."""
    from ..core.placement import PlacementError, place_points, place_timing
    from ..export import stage_ir as ir

    st = load_stage(stage_id)
    status = pipeline.status(st)
    path = manifest.layer_path(st.area, "centreline")
    out: dict = {"stage_id": stage_id, "status": status, "built": path is not None and path.exists()}
    if not out["built"]:
        return out
    feats = json.loads(path.read_text(encoding="utf-8"))["features"]
    feat = feats[0]
    sug_feat = next((f for f in feats[1:] if f["properties"].get("role") == "lidar_suggestion"), None)
    props = feat["properties"]
    cl = np.array(feat["geometry"]["coordinates"], dtype=float)
    n = len(cl)
    s = arc_length(cl)
    hw = np.array(props.get("half_width_m", np.full(n, 3.0)), dtype=float)
    half = GRADE_BASE / 2
    grade = (np.interp(s + half, s, cl[:, 2]) - np.interp(s - half, s, cl[:, 2])) / (
        np.minimum(s + half, s[-1]) - np.maximum(s - half, 0)
    )
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    lon, lat = inv.transform(cl[:, 0], cl[:, 1])

    def at(m: float) -> dict:
        return {
            "m": round(float(m), 1),
            "lon": round(float(np.interp(m, s, lon)), 7),
            "lat": round(float(np.interp(m, s, lat)), 7),
        }

    timing: dict = {}
    start: dict = {}
    try:
        plan = place_timing(st, cl[:, :2], s)
    except PlacementError as e:
        plan = None
        timing["error"] = str(e)
    if plan is not None:
        requested = plan.start if plan.start is not None else 0.0
        pending, off_road = False, None
        if start_lonlat is not None:
            try:
                (moved,) = place_points(st, [tuple(start_lonlat)], cl[:, :2], s, what="start")
                pending = plan.start is None or abs(moved - plan.start) > 1.0
                requested = moved
            except PlacementError as e:
                off_road = str(e)  # judged from the stage file's start meanwhile
        if plan.finish is not None:
            finish = plan.finish
        else:
            finish = ir.default_finish(float(s[-1]), requested)
        timing = {
            "splits": [at(x) for x in plan.splits],
            "finish": at(finish),
            "finish_given": plan.finish is not None,
            "stop": at(plan.stop) if plan.stop is not None else None,
        }
        req = max(requested, ir.RUN_UP)
        start = {
            "requested": at(requested),
            "requested_given": plan.start is not None or start_lonlat is not None,
            "pending": pending,
            "off_road": off_road,
            "check": _check_json(ir.start_check(s, cl, hw, req)),
            "rules": {
                "plain_m": ir.START_PLAIN,
                "max_sag_m": ir.START_MAX_SAG,
                "max_grade": ir.START_MAX_GRADE,
                "min_width_m": ir.START_MIN_WIDTH,
                "search_m": ir.START_SEARCH,
            },
        }
        given = start["requested_given"]
        m, note = ir.place_start(s, cl, hw, requested, given)
        start["at"] = at(m)
        start["moved_m"] = round(m - requested, 1)
        start["note"] = note
        start["at_check"] = _check_json(ir.start_check(s, cl, hw, max(m, ir.RUN_UP)))
        c = start["check"]
        if not (c["straight"] and c["level"] and c["wide"]):
            # where the rule would put it: the first plain spot after the placemark, else the first straight, level one
            try:
                x = ir._plain_start(s, cl, hw, requested)
                start["plain_alternative"] = {**at(x), "check": _check_json(ir.start_check(s, cl, hw, x))}
            except ValueError:
                for x in np.arange(req, min(requested + ir.START_SEARCH, s[-1] - ir.START_PLAIN), 5.0):
                    cx = ir.start_check(s, cl, hw, float(x))
                    if cx["straight"] and cx["level"]:
                        start["plain_alternative"] = {**at(x), "check": _check_json(cx)}
                        break
    # the stretches worth checking against the imagery

    def arr(key, default=0):
        return np.array(props.get(key, np.full(n, default)), dtype=float)

    offset, low_c, seen, trees = (
        np.abs(arr("offset_m")),
        arr("low_confidence") > 0,
        arr("road_seen") > 0,
        arr("under_trees") > 0,
    )

    def runs(mask, min_len):
        out_, i = [], 0
        while i < n:
            if mask[i]:
                j = i
                while j < n and mask[j]:
                    j += 1
                if s[j - 1] - s[i] >= min_len:
                    out_.append((i, j - 1))
                i = j
            else:
                i += 1
        return out_

    checks = []
    for kind, mask, min_len, text in (
        (
            "off",
            (offset > CHECK_OFF_M) & ~seen,
            20.0,
            "the terrain suggests the road {max:.0f} m to the side",
        ),
        ("low", low_c, 30.0, "no clear road bed under the line"),
        ("trees", trees, 100.0, "under trees: check the line against the terrain"),
    ):
        for i, j in runs(mask, min_len):
            checks.append(
                {
                    "kind": kind,
                    "from_m": round(float(s[i]), 1),
                    "to_m": round(float(s[j]), 1),
                    "text": text.format(max=float(offset[i : j + 1].max())),
                    "coords": [[round(float(lon[k]), 7), round(float(lat[k]), 7)] for k in range(i, j + 1, 2)],
                }
            )
    checks.sort(key=lambda c: c["from_m"])

    # the LiDAR suggestion: the road bed the terrain search finds (advice only), and the stretches where it differs
    suggestion, suggested = None, []
    if sug_feat is not None:
        from scipy.spatial import cKDTree

        sug = np.array(sug_feat["geometry"]["coordinates"], dtype=float)[:, :2]
        slon, slat = inv.transform(sug[:, 0], sug[:, 1])
        suggestion = {"lon": np.round(slon, 7).tolist(), "lat": np.round(slat, 7).tolist()}
        ss = arc_length(sug)
        dense = np.arange(0, ss[-1], 0.5)
        sd = np.column_stack([np.interp(dense, ss, sug[:, 0]), np.interp(dense, ss, sug[:, 1])])
        d, k = cKDTree(sd).query(cl[:, :2])
        for i, j in runs(d > SUGGEST_M, 20.0):
            a = max(0, int(np.searchsorted(s, s[i] - SUGGEST_PAD)))
            b = min(n - 1, int(np.searchsorted(s, s[j] + SUGGEST_PAD)))
            ka, kb = int(k[i]), int(k[j])
            mid = sd[min(ka, kb) : max(ka, kb) + 1 : 4]
            pts = np.vstack([cl[a, :2], mid if ka <= kb else mid[::-1], cl[b, :2]])
            pts = _thin(pts, 0.25)
            plon, plat = inv.transform(pts[:, 0], pts[:, 1])
            suggested.append(
                {
                    "from_m": round(float(s[i]), 1),
                    "to_m": round(float(s[j]), 1),
                    "max_m": round(float(d[i : j + 1].max()), 1),
                    "points": [[round(float(x), 7), round(float(y), 7)] for x, y in zip(plon, plat)],
                }
            )

    # junctions: the side roads that leave the route (OSM, first metres), to see and check on the map
    junctions = []
    jpath = manifest.layer_path(st.area, "junctions")
    if jpath is not None and jpath.exists():
        for f in json.loads(jpath.read_text(encoding="utf-8"))["features"]:
            a = np.array(f["geometry"]["coordinates"], dtype=float)
            jlon, jlat = inv.transform(a[:, 0], a[:, 1])
            junctions.append({**f["properties"], "lon": np.round(jlon, 7).tolist(), "lat": np.round(jlat, 7).tolist()})

    # what the game gets: the Stage IR, if it was made from this centre line
    steps = {r["step"]: r for r in out["status"]}
    ir_paths = [q for q in view_cache.ir_paths(st) if q.exists()]
    ir_time = max((q.stat().st_mtime for q in ir_paths), default=None)
    out.update(
        {
            "centreline_time": path.stat().st_mtime,
            "ir_time": ir_time,
            # made from this centre line: the Stage IR step is built from the centre line's record (fingerprints)
            "ir_current": bool(ir_paths) and steps.get("stage_ir", {}).get("state") == "ok",
            "checks": checks,
            "suggestion": suggestion,
            "suggested": suggested,
            "junctions": junctions,
            "stats": {k: v for k, v in props.items() if not isinstance(v, list) or k == "elevation_m"},
            "structures": props.get("structures", []),
            "line": {
                "lon": np.round(lon, 7).tolist(),
                "lat": np.round(lat, 7).tolist(),
                "m": np.round(s, 1).tolist(),
                # S, where the page counts its distances from (along.js)
                "start_m": start["at"]["m"] if start else 0.0,
                "z": np.round(cl[:, 2], 1).tolist(),
                "width": np.round(2 * hw, 2).tolist(),
                "grade": np.round(grade, 4).tolist(),
                "low": [int(v) for v in props.get("low_confidence", np.zeros(n))],
                "seen": [int(v) for v in props.get("road_seen", np.zeros(n))],
                "trees": [int(v) for v in props.get("under_trees", np.zeros(n))],
            },
            "timing": timing,
            "start": start,
        }
    )
    return out


def _check_json(c: dict) -> dict:
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}


def drive_file(full: Path, j: dict, drive: str) -> Path | None:
    """The stage.json of one of the stage's [[variants]] (drive: its name) beside the full stage's Stage IR (full: its
    stage.json, j: read): as the full one lists it (export/variants.py), when that file is there. None: not built."""
    entry = next((v for v in j.get("variants") or [] if v.get("name") == drive), None)
    p = beside(full.parent, entry["file"]) if entry and entry.get("file") else None
    return p if p is not None and p.is_file() else None


def drive_steep(gates: list[dict]) -> tuple[list[dict], float | None]:
    """A variant's steep gate steps and its largest grade between gates, worked out from its own gates as the build
    does for the full stage (export/stage_ir.py, MAX_GRADE): its stage.json has none of its own."""
    from ..export.stage_ir import MAX_GRADE

    if len(gates) < 2:
        return [], None
    d = np.array([g["distance"] for g in gates], dtype=float)
    z = np.array([g["crossing"][1] for g in gates], dtype=float)
    gr = np.abs(np.diff(z)) / np.maximum(np.diff(d), 1e-6)
    steep = [{"distance": round(float(d[i]), 1), "grade": round(float(gr[i]), 3)} for i in np.where(gr > MAX_GRADE)[0]]
    return steep, round(float(gr.max()), 4)


def drive_structures(full: dict, j: dict) -> list[dict]:
    """The full stage's bridged spans on a variant's road (j: its stage.json), in its metres the way it is driven:
    its road's ends are on the full stage's scale (variant.road_m, export/variants.py), the spans as ir_view reads
    them there; a span partly on its road is cut at its ends."""
    a = (j.get("variant") or {}).get("road_m")
    if not a:
        return []
    start, back = a[0], bool(j["variant"].get("reverse"))
    end = float(j.get("total_distance_m") or abs(a[1] - a[0]))
    out = []
    for s in full.get("structures", []):
        lo, hi = (start - s["to_m"], start - s["from_m"]) if back else (s["from_m"] - start, s["to_m"] - start)
        if hi < 0 or lo > end:
            continue
        out.append({**s, "from_m": round(max(lo, 0.0), 1), "to_m": round(min(hi, end), 1)})
    return out


def ir_view(stage_id: str, variant: str | None = None, drive: str | None = None) -> dict:
    """The Stage IR the build made, for the map: the road edges from the gates, the timing gates, the end trigger
    box, surface stretches, steep gate steps, bridged spans and the pacenote calls (lon, lat), and a summary.

    variant: the Stage IR folder ([export.stage_ir] variants, the first by default). drive: one of the stage's
    [[variants]] (by name) instead of the full stage: its own stage.json (export/variants.py), with the full one's
    terrain, credits and bridges ("drive_built": False before Build made it)."""
    st = load_stage(stage_id)
    paths = [p for p in view_cache.ir_paths(st) if p.exists()]
    out: dict = {"stage_id": stage_id, "variants": [p.parent.name for p in paths], "exists": bool(paths)}
    if not paths:
        return out
    path = next((p for p in paths if p.parent.name == variant), paths[0])
    out["credits"] = (path.parent / "CREDITS.md").is_file()  # built before the credits were written: none
    j = json.loads(path.read_text(encoding="utf-8"))
    full = j  # the level: terrain, credits and bridges are the full stage's, whichever drive is shown
    if drive:
        dp = drive_file(path, j, drive)
        out["drive"] = drive
        if dp is None:
            return {**out, "drive_built": False}
        out["drive_built"] = True
        j = json.loads(dp.read_text(encoding="utf-8"))
        out["drive_reverse"] = bool((j.get("variant") or {}).get("reverse"))
    o = j["coordinates"]["origin"]
    inv = Transformer.from_crs(o["crs"], "EPSG:4326", always_xy=True)

    def lonlat(pts) -> list[list[float]]:
        a = np.asarray(pts, dtype=float).reshape(-1, 3)
        lon, lat = inv.transform(o["easting"] + a[:, 0], o["northing"] - a[:, 2])
        return np.column_stack([np.round(lon, 7), np.round(lat, 7)]).tolist()

    gates = j["gates"]
    gd = np.array([g["distance"] for g in gates])
    left = lonlat([g["left"] for g in gates])
    right = lonlat([g["right"] for g in gates])
    mid = lonlat([g["crossing"] for g in gates])
    start_d = next((t["distance"] for t in j["timing"] if t["type"] == "start"), 0.0)

    def along(a: float, b: float) -> list[list[float]]:
        k = np.nonzero((gd >= a - 1e-6) & (gd <= b + 1e-6))[0]
        return [mid[i] for i in k]

    def point(d: float) -> list[float]:
        i = int(np.clip(np.searchsorted(gd, d), 0, len(gd) - 1))
        return mid[i]

    # steep gate steps, joined into stretches (gate steps are ~10 m)
    steep = []
    steps = drive_steep(gates)[0] if drive else j.get("validation", {}).get("steep_gate_steps", [])
    for x in steps:
        if steep and x["distance"] - steep[-1]["to"] <= 15.0:
            steep[-1]["to"] = x["distance"]
            steep[-1]["max_grade"] = max(steep[-1]["max_grade"], x["grade"])
        else:
            steep.append({"from": x["distance"] - 10.0, "to": x["distance"], "max_grade": x["grade"]})
    for x in steep:
        x["coords"] = along(x["from"], x["to"])

    # pacenote calls: the tokens of one call read together ("4R DC 110"), as the game shows them
    from ..export.pacenotes import call_label

    calls: dict[int, dict] = {}
    for t in j.get("pacenotes", {}).get("tokens", []):
        c = calls.setdefault(
            t["call"], {"call": t["call"], "gate_distance": t["gate_distance"], "words": [], "kinds": []}
        )
        c["words"].append(call_label(t))
        c["kinds"].append(t["kind"])
    for c in calls.values():
        c["text"] = " ".join(c.pop("words"))
        c["km"] = round((c["gate_distance"] - start_d) / 1000, 3) + 0.0  # no -0.0
        c["at"] = point(c["gate_distance"])

    triggers = []
    for t in j.get("triggers", []):
        p, f = np.asarray(t["position"], float), np.asarray(t["forward"], float)
        w, _, length = t["size_whl"]
        side = np.array([-f[2], 0.0, f[0]])  # horizontal, square to forward
        corners = [p + f * (length / 2) * a + side * (w / 2) * b for a, b in ((1, 1), (1, -1), (-1, -1), (-1, 1))]
        triggers.append(
            {
                "name": t["name"],
                "type": t["type"],
                "polygon": lonlat(corners),
                **{k: t[k] for k in ("distance", "distance_from_finish") if k in t},
            }
        )

    val = j.get("validation", {})
    max_grade = drive_steep(gates)[1] if drive else val.get("max_grade")
    # a drive: its gates are the full stage's, those on its road (the same spacing)
    spacing = full.get("respawn", {}).get("median_gate_spacing_m")
    out.update(
        {
            "variant": path.parent.name,
            "path": str(dp if drive else path),
            "built_at": (dp if drive else path).stat().st_mtime,
            "summary": {
                "name": j.get("name"),
                "length_m": j.get("length_m"),
                "total_distance_m": j.get("total_distance_m"),
                "track_type": j.get("track_type"),
                "gates": len(gates),
                "gate_spacing_m": spacing,
                "surface_mix": j.get("surface_mix", {}),
                "max_grade": max_grade,
                "steep_steps": len(steps),
                "collision_triangles": full.get("collision", {}).get("triangles"),
                "ground_tiles": (full.get("ground_bake") or {}).get("tiles"),
                "calls": len(calls),
                "start_line": val.get("start_line"),  # the start line's grade and width, as the build measured it
            },
            "edges": {"left": left, "right": right},
            "gates": [[left[i], right[i], round(float(gd[i]), 1)] for i in range(len(gates))],
            "timing": [
                {
                    "type": t["type"],
                    "split_id": t.get("split_id"),
                    "km": round(t.get("distance_from_start", 0.0) / 1000, 3),
                    "line": lonlat([t["left"], t["right"]]),
                }
                for t in j["timing"]
            ],
            "triggers": triggers,
            "surfaces": [
                {
                    **{k: s[k] for k in ("surface", "code")},
                    "look": s.get("look"),  # the stretch's look (None: its kind's own, or an IR from before)
                    "from_km": round(s["from_start_m"] / 1000, 3),
                    "to_km": round(s["to_start_m"] / 1000, 3),
                    "coords": along(s["from"], s["to"]),
                }
                for s in j.get("surface_segments", [])
            ],
            "start_m": start_d,  # steep and structures are along the gates: from the first one
            "steep": steep,
            "structures": [
                {**s, "coords": along(s["from_m"], s["to_m"])}
                for s in (drive_structures(full, j) if drive else j.get("structures", []))
            ],
            "calls": sorted(calls.values(), key=lambda c: c["call"]),
        }
    )
    return out


def pointcloud_view(stage_id: str) -> dict:
    """The point cloud's ground intensity for the map: one grey PNG per tile (made once into <stage>/build/viewer/),
    with its corners in lon/lat, and how much was read. A cell with no ground point (under trees: few reach the
    ground) takes the mean of its GAP_BLOCK x GAP_BLOCK block, half transparent; transparent where that is empty too."""

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "pointcloud")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    lo, hi = meta.get("intensity_p5_p95") or (0.0, 1.0)
    viewer = view_cache.Viewer(st, "pointcloud")
    out_dir = viewer.dir
    tiles = []
    for s in meta.get("sheets", []):  # whole files a provider downloaded (Estonia): under the road's tiles
        src = beside(index.parent, s["file"])
        if not src.exists():
            continue
        png = out_dir / f"pcs_{src.stem}.png"

        def make_sheet(src=src):
            import rasterio

            with rasterio.open(src) as r:
                v = r.read(1)
            filled = _block_fill(v, GAP_BLOCK)
            g = np.clip((filled - lo) / max(hi - lo, 1e-6), 0, 1)
            rgba = np.zeros((*v.shape, 4), np.uint8)
            rgba[..., :3] = (np.nan_to_num(g) * 255).astype(np.uint8)[..., None]
            rgba[..., 3] = np.where(np.isfinite(v), 255, np.where(np.isfinite(filled), 150, 0))  # as the road's own
            return rgba

        fresh = viewer.current(png, src)
        tiles.append(
            view_cache.overlay(png, None if fresh else make_sheet, (s["x0"], s["y1"]), float(s["res"]), st.area.crs)
        )
        if not fresh:
            viewer.made(png)
    for t in meta.get("kept", []) + meta["tiles"]:  # around an earlier line first, under the line now
        src = beside(index.parent, t["file"])
        if not src.exists():
            continue
        old = "old_" if t["file"].startswith("old_") else ""
        png = out_dir / f"pc3_{old}{t['ix']}_{t['iy']}.png"  # 3: warped to the map's projection

        def make(src=src):
            import rasterio

            with rasterio.open(src) as r:
                v = r.read(1)
            filled = _block_fill(v, GAP_BLOCK)
            g = np.clip((filled - lo) / max(hi - lo, 1e-6), 0, 1)
            rgba = np.zeros((*v.shape, 4), np.uint8)
            rgba[..., :3] = (np.nan_to_num(g) * 255).astype(np.uint8)[..., None]
            rgba[..., 3] = np.where(np.isfinite(v), 255, np.where(np.isfinite(filled), 150, 0))
            return rgba

        fresh = viewer.current(png, src)
        x0, y1 = t["ix"] * meta["tile_m"], (t["iy"] + 1) * meta["tile_m"]
        tiles.append(view_cache.overlay(png, None if fresh else make, (x0, y1), float(meta["res"]), st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "stats": {
            k: meta.get(k)
            for k in ("route_km", "open_km", "ground_points", "tiles", "requests", "bytes", "band_m", "res")
        },
    }


GAP_BLOCK = 4  # cells (2 m at 0.5 m): the block whose mean fills an empty cell in the point cloud view


def _block_fill(v: np.ndarray, k: int) -> np.ndarray:
    """v with each NaN cell set to the mean of the finite cells in its k x k block (NaN where there are none)."""
    h, w = v.shape
    hp, wp = -(-h // k) * k, -(-w // k) * k
    p = np.full((hp, wp), np.nan, np.float32)
    p[:h, :w] = v
    b = p.reshape(hp // k, k, wp // k, k)
    ok = np.isfinite(b)
    n = ok.sum(axis=(1, 3))
    mean = np.where(n > 0, np.where(ok, b, 0).sum(axis=(1, 3)) / np.maximum(n, 1), np.nan)
    m = np.repeat(np.repeat(mean, k, axis=0), k, axis=1)[:h, :w]
    return np.where(np.isfinite(v), v, m).astype(np.float32)


def _shade(z: np.ndarray, res: float) -> np.ndarray:
    """Hillshade for seeing a road bed: light from the north-west and the north-east (so a cut shows whichever way
    the road runs), relief exaggerated 2x, 0..1."""
    dy, dx = np.gradient(z * 2.0, res)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    alt = np.radians(40.0)
    out = 0.0
    for az in (315.0, 45.0):
        out = out + np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(np.radians(az) - aspect)
    return np.clip(out / 2, 0, 1)


def terrain_view(stage_id: str) -> dict:
    """The 0.5 m LiDAR terrain along the route, shaded (trees and buildings removed: road cuts, banks and ditches
    show), one PNG per corridor tile made once into <stage>/build/viewer/, with its corners in lon/lat."""
    import rasterio

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "terrain_fine")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    viewer = view_cache.Viewer(st, "corridor")
    out_dir = viewer.dir
    tiles = []
    for t in meta.get("kept", []) + meta["tiles"]:  # around an earlier line first, under the line now
        src = beside(index.parent, t["file"])
        if not src.exists():
            continue
        png = out_dir / f"hs3_{t['ix']}_{t['iy']}.png"  # 3: warped to the map's projection
        with rasterio.open(src) as r:
            b, res = r.bounds, abs(r.transform.a)

            def make(r=r):
                z = r.read(1).astype(np.float64)
                if r.nodata is not None:
                    z[z == r.nodata] = np.nan
                ok = np.isfinite(z)
                g = _shade(np.where(ok, z, np.nanmean(z) if ok.any() else 0.0), abs(r.transform.a))
                rgba = np.zeros((*z.shape, 4), np.uint8)
                rgba[..., :3] = (g * 255).astype(np.uint8)[..., None]
                rgba[..., 3] = np.where(ok, 255, 0)
                return rgba

            fresh = viewer.current(png, src)
            tiles.append(view_cache.overlay(png, None if fresh else make, (b.left, b.top), res, st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "res": meta.get("res"),
        "buffer_m": meta.get("buffer_m"),
    }


CANOPY_SHOW_M = 0.5  # vegetation lower than this is not drawn (grass, crops)


CANOPY_FULL_M = 20.0  # the darkest green from this height on


def surface_view(stage_id: str) -> dict:
    """The road surface (process/surface.py) for the map: one PNG per tile, each road cell in its surface's colour (the
    route's colours), transparent elsewhere (made once into <stage>/build/viewer/), with its corners in lon/lat."""
    import rasterio

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "surface")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    from ..preview import surface_color

    # a cell holds 1 + the index of its surface in meta["surfaces"] (0: not road); an index from before has no names
    names = meta.get("surfaces") or ["road"]
    lut = np.zeros((256, 4), np.uint8)
    for k, name in enumerate(names, start=1):
        hexc = surface_color(name) if name != "road" else "#ff8a3d"
        lut[k] = (int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16), 170)
    viewer = view_cache.Viewer(st, "surface")
    out_dir = viewer.dir
    tiles = []
    for t in meta["tiles"]:
        src = beside(index.parent, t["file"])
        png = out_dir / f"sf3_{t['ix']}_{t['iy']}.png"  # sf3: by surface, warped to the map's projection

        def make(src=src):
            with rasterio.open(src) as r:
                return lut[r.read(1)]

        fresh = viewer.current(png, src if src.stat().st_mtime >= index.stat().st_mtime else index)
        x0, y1 = t["ix"] * meta["tile_m"], (t["iy"] + 1) * meta["tile_m"]
        with rasterio.open(src) as r:
            res = abs(r.transform.a)
        tiles.append(view_cache.overlay(png, None if fresh else make, (x0, y1), res, st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "road_m2": meta.get("road_m2"),
        "surfaces": [{"surface": n, "color": surface_color(n) if n != "road" else "#ff8a3d"} for n in names],
    }


def canopy_colours(h: np.ndarray) -> np.ndarray:
    """RGBA for canopy heights (m): transparent below CANOPY_SHOW_M, light green for shrubs, darker green for taller
    trees (CANOPY_FULL_M and more darkest); trees over the road threshold (process/canopy.CANOPY_H) more opaque."""
    from ..process.canopy import CANOPY_H

    t = np.clip((np.nan_to_num(h) - CANOPY_SHOW_M) / (CANOPY_FULL_M - CANOPY_SHOW_M), 0, 1)[..., None]
    low, high = np.array([186, 228, 150]), np.array([18, 92, 34])
    rgba = np.zeros((*h.shape, 4), np.uint8)
    rgba[..., :3] = (low + (high - low) * t).astype(np.uint8)
    show = np.isfinite(h) & (h >= CANOPY_SHOW_M)
    rgba[..., 3] = np.where(show, np.where(h >= CANOPY_H, 210, 120), 0)
    return rgba


def canopy_view(stage_id: str) -> dict:
    """The canopy height model along the route (vegetation height above the ground, IGN LiDAR HD MNH) for the map:
    one PNG per tile (made once into <stage>/build/viewer/), green by height, with its corners in lon/lat."""
    import rasterio

    from ..process.canopy import CANOPY_H

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "canopy")
    if index is None or not index.exists():
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    viewer = view_cache.Viewer(st, "canopy")
    out_dir = viewer.dir
    tiles = []
    for t in meta.get("kept", []) + meta["tiles"]:  # around an earlier line first, under the line now
        src = beside(index.parent, t["file"])
        if not src.exists():
            continue
        png = out_dir / f"cv3_{t['ix']}_{t['iy']}.png"  # 3: warped to the map's projection
        with rasterio.open(src) as r:
            b, res = r.bounds, abs(r.transform.a)

            def make(r=r):
                h = r.read(1).astype(np.float64)
                if r.nodata is not None:
                    h[h == r.nodata] = np.nan
                return canopy_colours(h)

            fresh = viewer.current(png, src)
            tiles.append(view_cache.overlay(png, None if fresh else make, (b.left, b.top), res, st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "res": meta.get("res"),
        "buffer_m": meta.get("buffer_m"),
        "tree_m": CANOPY_H,
        "show_m": CANOPY_SHOW_M,
        "full_m": CANOPY_FULL_M,
    }


# the land cover classes' colours on the map (core/land_cover.CLASSES), told apart over an aerial photo too
COVER_COLOURS = {
    "soil": "#8a5a3b",
    "straw": "#ffd23c",
    "crop": "#4fd04f",
    "meadow": "#b9f27c",
    "forest": "#0f6b3a",
    "forest_conifer": "#0a3f46",
    "forest_broadleaf": "#3a8f1f",
    "scrub": "#a58a2a",
    "yard": "#ff7fc4",
    "wetland": "#38b6d8",
    "sealed": "#c9ccd6",
    "unsealed": "#e0a070",
}
COVER_ALPHA = 130  # the background shows through: to check the classes against the photo


def land_cover_view(stage_id: str) -> dict:
    """What the ground beside the road is (process/ground_classes.py) for the map: one PNG per tile, each class in its
    colour (made once into <stage>/build/viewer/), with its corners in lon/lat; the classes there are, most first, with
    their hectares; the source's title. `failed`: its server did not answer for some of it at the last Fetch."""
    import rasterio

    from ..process import groundcover, landuse

    st = load_stage(stage_id)
    index = manifest.layer_path(st.area, "ground_classes")
    if index is None:
        return {"stage_id": stage_id, "exists": False}
    meta = json.loads(index.read_text(encoding="utf-8"))
    lut = np.zeros((256, 4), np.uint8)
    for k, name in enumerate(meta["classes"]):
        if c := COVER_COLOURS.get(name):
            lut[k] = (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16), COVER_ALPHA)
    viewer = view_cache.Viewer(st, "ground_classes")
    tiles = []
    for t in meta["tiles"]:
        src = beside(index.parent, t["file"])
        png = viewer.dir / f"lc_{t['ix']}_{t['iy']}.png"

        def make(src=src):
            with rasterio.open(src) as r:
                return lut[r.read(1)]

        fresh = viewer.current(png)
        origin = (t["ix"] * meta["tile_m"], (t["iy"] + 1) * meta["tile_m"])
        tiles.append(view_cache.overlay(png, None if fresh else make, origin, meta["cell_m"], st.area.crs))
        if not fresh:
            viewer.made(png)
    viewer.save()
    by = sorted(((n, a) for n, a in meta["area_m2"].items() if n in COVER_COLOURS), key=lambda x: -x[1])
    return {
        "stage_id": stage_id,
        "exists": True,
        "tiles": tiles,
        "classes": [{"class": n, "color": COVER_COLOURS[n], "ha": round(a / 10000, 1)} for n, a in by],
        "band_m": meta["band_m"],
        "title": meta["title"],
        "failed": landuse.failed(st.area) is not None or bool(groundcover.failed(st.area)),
    }


def _thin(pts: np.ndarray, tol: float) -> np.ndarray:
    """Douglas-Peucker: the points that keep the polyline within tol m."""
    if len(pts) < 3:
        return pts
    keep = np.zeros(len(pts), dtype=bool)
    keep[[0, -1]] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ab = pts[b] - pts[a]
        n_ = np.hypot(*ab) or 1e-9
        d = np.abs(ab[0] * (pts[a + 1 : b, 1] - pts[a, 1]) - ab[1] * (pts[a + 1 : b, 0] - pts[a, 0])) / n_
        i = int(d.argmax())
        if d[i] > tol:
            keep[a + 1 + i] = True
            stack += [(a, a + 1 + i), (a + 1 + i, b)]
    return pts[keep]


def fetch_view(stage_id: str, line: list[tuple[float, float]], answers: dict | None = None) -> dict:
    """What the stage's data covers (the app's Fetch): `state` none (nothing fetched), update (a fetch step out of
    date, or the line now strays more than REACH_M from the line the data was fetched around) or current; `missing`:
    the stretches of the line ([[lon, lat], ...] each) farther than that from it, so not covered.

    `imagery_fallback`: where the imagery came from Sentinel-2 because its national server failed ({"failed",
    "made", "title", "res"}). Fetching it again is something to do only once that server answers again: `answers`
    (provider id -> True / False, what the app found); not known or False: the imagery is not counted to fetch.
    `can_fetch`: a Fetch gets something the stage goes without meanwhile, though the state is current.
    `landuse_failed`: the same for the land use, where its server failed ({"failed", "title"}): the stage goes without it
    meanwhile. With "again" (process/landuse.failed) it is not counted to fetch, whatever the server answers."""
    from scipy.spatial import cKDTree

    from ..core import registry
    from ..core import stage as stage_mod

    never = [
        {"step": n, "state": "missing", "reason": "never fetched", "doc": pipeline.BY_NAME[n].doc}
        for n in pipeline.FETCH_STEPS
        if n not in ("landuse", "ground_classes") or _landuse_served(line)
    ]
    whole = {
        "state": "none",
        "missing": [[list(c) for c in line]] if len(line) > 1 else [],
        "todo": [],
        "steps": never,
        "have": [],
    }
    if stage_mod.stage_path(stage_id) is None or len(line) < 2:
        return whole
    st = load_stage(stage_id)
    every = pipeline.status(st)
    have = [r["step"] for r in every if r["state"] in ("ok", "stale")]  # made once at least: its view can show
    none = [r["step"] for r in every if r["state"] == "n/a"]  # no provider here (e.g. canopy in a country without)
    steps = [r for r in every if r["step"] in pipeline.FETCH_STEPS and r["state"] != "n/a"]
    rows = {r["step"]: r["state"] for r in steps}
    reach = st.area.data_dir.joinpath(*stage_mod.REACH_FILE)
    if not reach.is_file() or all(v == "missing" for v in rows.values()):
        return {**whole, "todo": list(rows), "steps": steps, "have": have, "none": none}
    ref = read_line(reach)[:, :2]
    fwd = Transformer.from_crs("EPSG:4326", st.area.crs, always_xy=True)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)
    ll = np.asarray(line, dtype=float)
    xy = np.column_stack(fwd.transform(ll[:, 0], ll[:, 1]))

    def dense(a: np.ndarray, step: float) -> np.ndarray:
        s = arc_length(a)
        t = np.union1d(s, np.arange(0, s[-1], step))
        return np.column_stack([np.interp(t, s, a[:, 0]), np.interp(t, s, a[:, 1])])

    pts = dense(xy, 2.0)
    off = cKDTree(dense(ref, 0.5)).query(pts)[0] > stage_mod.REACH_M
    missing, a = [], None
    for i, o in enumerate(np.r_[off, False]):
        if o and a is None:
            a = max(i - 1, 0)
        elif not o and a is not None:
            seg = pts[a : min(i + 1, len(pts))]
            lon, lat = inv.transform(seg[:, 0], seg[:, 1])
            missing.append([[round(float(x), 7), round(float(y), 7)] for x, y in zip(lon, lat)])
            a = None
    # the trees and buildings, the pavements: to fetch when never found; out of date (the road's edges drawn since), the
    # build does it
    todo = [
        k
        for k, v in rows.items()
        if v != "ok" and (k not in ("scenery", "tree_heights", "pavements") or v == "missing")
    ]
    fb = _imagery_fallback_view(st)
    if fb and "imagery" in todo:
        fb["answers"] = (answers or {}).get(fb["failed"])
        if not fb["answers"]:
            todo.remove("imagery")
    waiting = {r["step"] for r in steps if r.get("waiting")}
    more = waiting & {"groundcover", "pavements"}  # the next Fetch gets them, no reason for one
    todo = [k for k in todo if k not in more]
    down = _landuse_failed_view(st) if "landuse" in waiting else None
    if down:
        down["answers"] = (answers or {}).get(down["failed"])
        if not down["answers"] or down.get("again"):
            todo.remove("landuse")
    state = "update" if missing or todo else "current"
    out = {"state": state, "missing": missing, "todo": todo, "steps": steps, "have": have, "none": none}
    if more or rows.get("pavements") == "stale":
        out["can_fetch"] = True
    if fb:
        out["imagery_fallback"] = fb
    if down:
        out["landuse_failed"] = down
    if "groundcover" in waiting:
        out["groundcover_failed"] = {"title": registry.select("groundcover", st.area).info.title}
    return out


def _landuse_served(line: list[tuple[float, float]]) -> bool:
    """Whether a land use provider serves where the line starts: few countries have one, so a stage never fetched does
    not list its steps elsewhere."""
    from ..core import registry

    return bool(line) and any(p.info.contains(*line[0][:2]) for p in registry.providers("landuse"))


def _landuse_failed_view(st) -> dict | None:
    from ..core import registry
    from ..process.landuse import failed

    down = failed(st.area)
    if down is None:
        return None
    try:
        info = registry.get("landuse", down["failed"]).info
    except KeyError:
        return None
    return {"failed": info.id, "title": info.title, **({"again": True} if down.get("again") else {})}


def _imagery_fallback_view(st) -> dict | None:
    from ..core import registry
    from ..process.imagery import fallback

    fb = fallback(st.area)
    if fb is None:
        return None
    try:
        info = registry.get("imagery", fb["failed"]).info
    except KeyError:
        return None
    return {**fb, "title": info.title, "res": info.res}


def road_edges_view(stage_id: str) -> dict:
    """The road's edges for the map: each side as [lat, lon] points along the line, with where each comes from (0 the
    DTM, 1 the imagery, 2 drawn), and the stretches drawn by hand (core/road_edges.py). From the last Fetch."""
    from ..core.road_edges import read_edges
    from ..process.centreline import edges

    st = load_stage(stage_id)
    path = manifest.layer_path(st.area, "centreline")
    drawn = [{k: [[c[1], c[0]] for c in v] if k != "side" else v for k, v in e.items()} for e in read_edges(st.path)]
    if path is None or not path.exists():
        return {"stage_id": stage_id, "built": False, "drawn": drawn}
    feat = read_feature(path)
    props = feat["properties"]
    xy = np.array(feat["geometry"]["coordinates"], dtype=float)[:, :2]
    n = len(xy)
    left_m, right_m = edges(props, n)
    nrm = left_normals(xy)
    inv = Transformer.from_crs(st.area.crs, "EPSG:4326", always_xy=True)

    def side(w: np.ndarray, sign: float) -> list[list[float]]:
        p = xy + nrm * (sign * w)[:, None]
        lon, lat = inv.transform(p[:, 0], p[:, 1])
        return [[round(float(a), 7), round(float(b), 7)] for a, b in zip(lat, lon)]

    return {
        "stage_id": stage_id,
        "built": True,
        "left": side(left_m, 1.0),
        "right": side(right_m, -1.0),
        "left_source": props.get("left_source", [0] * n),
        "right_source": props.get("right_source", [0] * n),
        "drawn": drawn,
    }
