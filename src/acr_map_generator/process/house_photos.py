"""What the walls of the houses beside the road are of, from photos of their fronts ([scenery] houses = "photos"): the
buildings provider's photo of a building (core/registry.BuildingsProvider.photo; Spain's Catastro has one of each).

Only the houses the driver sees well are asked for (within PHOTO_M of the road's edge, the nearest MOST), one at a time
with a pause, and nothing more once the server refuses or fails. A photo is looked at in memory and dropped: what is
kept is one of LOOKS and how sure it is (build/house_photos/looks.json), so a house is asked for once.

A small image network (DINOv2-small of Meta, Apache 2.0, as Xenova publishes it for ONNX: MODEL_URL) turns a photo into
numbers, and a linear model (house_photos.json) those into a look. It was fitted on 495 photos of 41 places labelled by
eye; on places left out of the fit the material was right in 90 % of the photos, and in 96 % of those with SURE or more
(82 % of them). White or coloured plaster: right in 88 %. A photo without a house in it (a gate, trees) comes out
unsure, and that house takes the look of the nearest one that is sure (BORROW_M), as do those not asked for.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
from pathlib import Path

import numpy as np
import requests

from ..core import registry
from ..core.files import write_atomic
from ..core.paths import app_data_dir
from ..core.registry import USER_AGENT
from ..job import check_cancelled

LOOKS = ("white", "colour", "stone", "brick")  # white plaster, plaster of another colour, stone, brick
PHOTO_M = 25.0  # m from the road's edge
MOST = 40  # photos a stage
PAUSE_S = 1.5  # between two photos
SURE = 0.7  # of the material (either plaster together)
BORROW_M = 300.0

MODEL_SHA256 = "3afdc8bc63b50558d6e5770f5b799bb82455c2311183a2de43803f343a29d917"
MODEL_URL = ("https://huggingface.co/Xenova/dinov2-small/resolve/"
             "c2bb04a51fab207c420665f1946016107bffc701/onnx/model_quantized.onnx")  # fmt: skip
WEIGHTS = Path(__file__).with_suffix(".json")
SIDE = 224  # px, what the network takes
LONG = 400  # px, a photo's long side
FOOT = 0.88  # of its height: below is the street


class NoModel(Exception):
    """The network cannot be used here: its runtime is not installed, or it could not be fetched."""


def model_path() -> Path:
    """The network in the app's folder, fetched the first time (24 MB) and checked."""
    from ..core.laz import download

    path = app_data_dir() / "models" / f"dinov2-small-{MODEL_SHA256[:8]}.onnx"
    if not path.is_file():
        print("  fetching the network that looks at the photos (24 MB, once)", flush=True)
        new = download(MODEL_URL, path.with_suffix(".new"), user_agent=USER_AGENT, timeout=60)
        if hashlib.sha256(new.read_bytes()).hexdigest() != MODEL_SHA256:
            new.unlink()
            raise NoModel("the network fetched is not the one expected")
        new.replace(path)
    return path


def crops(photo: bytes) -> np.ndarray:
    """A photo as the network takes it: squares side by side over it, but for the street at its foot: (n, 3, SIDE,
    SIDE)."""
    from PIL import Image, ImageOps

    # an end-of-picture mark more: many of the Catastro's lack their last bytes, and Pillow refuses those
    with Image.open(io.BytesIO(photo + b"\xff\xd9")) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
    k = LONG / max(im.size)
    im = im.resize([max(SIDE, round(v * k)) for v in im.size], Image.Resampling.BICUBIC)
    wide, high = im.width - SIDE, max(SIDE, int(im.height * FOOT)) - SIDE
    xs = sorted({0, wide // 2, wide}) if im.width > 300 else [wide // 2]
    ys = sorted({0, high // 2, high}) if high + SIDE > 330 else sorted({0, high})
    a = np.stack([np.asarray(im.crop((x, y, x + SIDE, y + SIDE)), np.float32) for y in ys for x in xs]) / 255
    return ((a - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])).transpose(0, 3, 1, 2)


class Eye:
    """The network and the linear model."""

    def __init__(self):
        try:
            import onnxruntime
        except ImportError as e:
            raise NoModel("onnxruntime is not installed (uv sync --extra gui)") from e
        self.net = onnxruntime.InferenceSession(str(model_path()), providers=["CPUExecutionProvider"])
        w = json.loads(WEIGHTS.read_text(encoding="utf-8"))
        self.looks, self.bias, self.weights = w["looks"], np.array(w["bias"]), np.array(w["weights"])

    def look(self, photo: bytes) -> tuple[str, float]:
        """One of LOOKS, and how sure its material is (0-1)."""
        t = self.net.run(None, {"pixel_values": crops(photo)})[0]  # (crops, 1 + patches, 384)
        v = np.concatenate([t[:, 0], t[:, 1:].mean(axis=1)], axis=1).mean(axis=0).astype(float)
        z = self.weights @ (v / np.linalg.norm(v)) + self.bias
        e = np.exp(z - z.max())
        p = dict(zip(self.looks, e / e.sum()))
        plaster = p["white"] + p["colour"]
        sure, name = max((plaster, "white" if p["white"] > p["colour"] else "colour"),
                         (p["stone"], "stone"), (p["brick"], "brick"))  # fmt: skip
        return name, round(float(sure), 3)


def version() -> str:
    """Of the network and the linear model: what was seen with others is looked at again."""
    return hashlib.sha256(WEIGHTS.read_bytes() + MODEL_SHA256.encode()).hexdigest()[:16]


def _file(stage) -> Path:
    return stage.area.data_dir / "house_photos" / "looks.json"  # not kind_dir: reading must not make the folder


def _read(stage) -> dict:
    try:
        return json.loads(_file(stage).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def looks(stage) -> dict[str, str | None]:
    """{building id: one of LOOKS, or None}, as the step left them; empty before it."""
    return _read(stage).get("looks", {})


def failed(stage) -> dict | None:
    """Why the step did not see every photo it should: {"failed": what failed, "left": how many photos}, or None."""
    d = _read(stage)
    return {"failed": d["failed"], "left": d["left"]} if d.get("failed") else None


def to_ask(houses: list[dict], edge) -> list[str]:
    """The ids of the houses to look at, the nearest the road's edge first. edge(points) -> m from it."""
    away = [min(float(np.min(edge(np.asarray(p["ring"])))) for p in b["parts"]) for b in houses]
    near = sorted((d, i) for i, (d, b) in enumerate(zip(away, houses)) if d <= PHOTO_M and not b["shed"])
    return [houses[i]["id"] for _, i in near[:MOST]]


def ask(ids: list[str], seen: dict[str, list], photo, title: str, eye=None) -> dict:
    """Look at the photos of the buildings not in `seen` yet, adding to it [one of LOOKS or None, how sure]. photo(id)
    -> its bytes, None where there is none, or a requests error when the server refuses or fails: no more are asked for
    then. Returns {} or {"failed": what failed (title: the server's), "left": how many were not looked at}."""
    ids = [r for r in ids if r not in seen]
    if not ids:
        return {}
    print(f"  photos of {len(ids)} houses, one at a time (about {len(ids) * (PAUSE_S + 1):.0f} s)", flush=True)
    try:
        sees = (eye or Eye)()
    except (OSError, NoModel) as e:  # OSError: requests' own too
        print(f"  WARNING: the image network: {e}")
        return {"failed": "The image network", "left": len(ids)}
    for i, ref in enumerate(ids):
        if i:
            time.sleep(PAUSE_S)
        check_cancelled()
        try:
            data = photo(ref)
        except requests.RequestException as e:
            print(f"  WARNING: {title}: {e}")
            return {"failed": title, "left": len(ids) - i}
        try:
            seen[ref] = list(sees.look(data)) if data else [None, 0.0]
        except (OSError, ValueError):  # not a picture
            seen[ref] = [None, 0.0]
    return {}


def spread(houses: list[dict], seen: dict[str, list]) -> dict[str, str | None]:
    """Each house's look: its own where its photo is sure, else that of the nearest one that is, within BORROW_M."""
    from scipy.spatial import cKDTree

    sure = [b for b in houses if seen.get(b["id"], (None, 0.0))[1] >= SURE]
    if not sure:
        return {b["id"]: None for b in houses}
    middle = lambda bs: np.array([np.mean(b["parts"][0]["ring"], axis=0) for b in bs])  # noqa: E731
    d, k = cKDTree(middle(sure)).query(middle(houses))
    out = {b["id"]: seen[sure[j]["id"]][0] if far <= BORROW_M else None for b, far, j in zip(houses, d, k)}
    return out | {b["id"]: seen[b["id"]][0] for b in sure}


def look_at_houses(stage) -> Path:
    """The house_photos step: the walls' look of each house the scenery step planned (looks.json)."""
    from .houses import load
    from .scenery import EdgeDistance, _road

    provider = registry.select("buildings", stage.area)
    houses, was = load(stage.area.data_dir / "scenery"), _read(stage)
    seen = was.get("seen", {}) if was.get("by") == version() else {}
    ci = _road(stage)
    out = _file(stage)
    out.parent.mkdir(parents=True, exist_ok=True)
    short = {}
    try:
        short = ask(
            to_ask(houses, EdgeDistance(ci["cl"], ci["hw"], ci["s"])), seen, provider.photo, provider.info.title
        )
    finally:  # cancelled too: a photo is asked for once
        told = spread(houses, seen)
        write_atomic(out, json.dumps({"by": version(), "seen": seen, "looks": told, **short}))
    print(
        f"  {len(seen)} photos seen, {sum(v is not None for v in told.values())} of {len(houses)} houses told by them"
    )
    return out
