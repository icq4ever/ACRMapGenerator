"""IGN CoSIA (Couverture du Sol par Intelligence Artificielle): what covers the ground, told from the BD ORTHO photos at
20 cm, as a picture from the Géoplateforme's WMS-R.

The picture has a colour per class. Its edges are smoothed, so a pixel takes the class of the nearest colour, and none
where no class's is near. Of the classes only three are read: sealed and unsealed ground, and buildings.
Licence: Etalab Licence Ouverte 2.0 (attribution: IGN).
"""

from __future__ import annotations

import io
import time
from pathlib import Path

import numpy as np
import requests

from ...core.area import Area
from ...core.registry import BUILT, SEALED, UNSEALED, USER_AGENT, SourceInfo, register
from ..ign import MAINLAND
from ..imagery.ign_bdortho import WMS_URL

CRS = MAINLAND.crs

# the editions, newest first: a department is in each of them about every three years
LAYERS = ("IGNF_COSIA_2021-2023", "IGNF_COSIA_2017-2020")
COLOURS = {SEALED: (166, 170, 183), UNSEALED: (152, 119, 82), BUILT: (206, 112, 121)}
NEAR = 25.0  # of the 442 between black and white: no further from a class's colour than this
WMS_READS = (20, 120)  # s waited for an answer: most come within 5 s, one drawn for the first time can take a minute
TRIES = 4  # where the server answers with an error or drops the connection
BUSY_WAIT = (10.0, 60.0)  # s waited where it says there are too many requests, unless it names a time; and at most
NOTHING = (255, 255, 255)  # outside the edition's departments


def classes_of(rgb: np.ndarray) -> np.ndarray:
    """(h, w, 3) picture -> (h, w) uint8: SEALED, UNSEALED, BUILT, or 0 for anything else."""
    codes = np.array(list(COLOURS), np.uint8)
    d = np.stack([np.linalg.norm(rgb.astype(np.float32) - c, axis=-1) for c in COLOURS.values()], axis=-1)
    return np.where(d.min(axis=-1) <= NEAR, codes[d.argmin(axis=-1)], 0).astype(np.uint8)


class IgnCosia:
    info = SourceInfo(
        id="ign_cosia",
        kind="groundcover",
        title="IGN CoSIA (20 cm land cover)",
        coverage="France incl. Corsica",
        licence="Etalab Licence Ouverte 2.0",
        attribution="© IGN – CoSIA (Etalab 2.0)",
        url="https://geoservices.ign.fr/cosia",
        country="FR",
        envelope=MAINLAND.envelope,
        crs=CRS,
        res=0.2,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("read by tiles along the route: see process/groundcover.py")

    def fetch_classes(self, bbox: tuple[float, float, float, float], px: int, crs: str) -> np.ndarray:
        """The classes over bbox, (px, px) uint8, north up; each place from the newest edition that has it."""
        if crs != CRS:
            raise ValueError(f"CoSIA is served in {CRS}, not {crs}")
        from PIL import Image

        rgb = np.full((px, px, 3), NOTHING, np.uint8)
        for layer in LAYERS:
            empty = (rgb == NOTHING).all(axis=2)
            if not empty.any():
                break
            with Image.open(io.BytesIO(_picture(layer, bbox, px))) as im:
                rgb[empty] = np.asarray(im.convert("RGB"))[empty]
        return classes_of(rgb)


def _picture(layer: str, bbox, px: int) -> bytes:
    params = {
        "SERVICE": "WMS",
        "VERSION": "1.3.0",
        "REQUEST": "GetMap",
        "LAYERS": layer,
        "STYLES": "",
        "CRS": CRS,
        "BBOX": ",".join(str(v) for v in bbox),
        "WIDTH": px,
        "HEIGHT": px,
        "FORMAT": "image/png",
    }
    why, slow = None, 0
    for attempt in range(TRIES):
        wait = 2.0 * (attempt + 1)
        try:
            r = requests.get(WMS_URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=(10, WMS_READS[slow]))
        except requests.RequestException as e:
            why = e
            # a picture that stops coming half way is a ConnectionError or, cut short, a ChunkedEncodingError; a server
            # that takes no connection a Timeout
            if isinstance(e, requests.ReadTimeout) or "Read timed out" in str(e):
                slow += 1
                if slow == len(WMS_READS):
                    break
                continue
        else:
            if r.ok and r.headers.get("content-type", "").startswith("image/"):
                return r.content
            why = requests.HTTPError(f"{r.status_code}: {r.text[:200]}")
            if r.status_code == 429:
                wait = _busy_wait(r.headers.get("retry-after"))
        if attempt < TRIES - 1:
            time.sleep(wait)
    raise requests.RequestException(f"CoSIA did not answer after {attempt + 1} tries: {why!r}")


def _busy_wait(said: str | None) -> float:
    """s to wait after "too many requests": what the server says (Retry-After, in seconds), within BUSY_WAIT's most."""
    try:
        return min(max(float(said), 1.0), BUSY_WAIT[1])
    except (TypeError, ValueError):
        return BUSY_WAIT[0]


register(IgnCosia())
