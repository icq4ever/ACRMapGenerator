"""The buildings of the Spanish cadastre (Dirección General del Catastro, INSPIRE BU): the outline of every part of a
building and its storeys above the ground, the building's use and the year it was built. No heights: the scenery step
takes them from the storeys. A building without a declared use is left out: not a house (a dam, a reservoir).

A WFS without a key (GML only, no paging). It refuses a box of 2 x 2 km and takes about 10 s an answer whatever the
box, so the ground is asked for in squares of TILE m, twice each (the parts, then the buildings they are of), and
each square is kept once read (cache). The Basque Country and Navarre have
cadastres of their own: the service has nothing there.

Licence (INSPIRE licence of the DG del Catastro, v1.0, July 2016): commercial use of what is made from the data, once
transformed into a different work, naming the source; the original data may not be passed on. So the outlines stay in
the stage's build folder and only the shapes made from them go into a stage; what is made from them must not be called
"cartografía catastral". https://www.catastro.hacienda.gob.es/webinspire/documentos/Licencia.pdf

Each building in the data carries the address of a photo of its front (bu-ext2d:documentLink). Asked in 2017, the
cadastre said the photos may be looked at to take a fact from them, naming the source, and never published
(https://wiki.openstreetmap.org/wiki/File:Autorizacion_fotos_fachadas_catastro.pdf). It blocks an address that asks for
too much, for about 10 days: process/house_photos.py asks for few, slowly, and stops at the first refusal.
"""

from __future__ import annotations

import json
import math
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from pyproj import Transformer

from ...core.area import Area
from ...core.files import write_atomic
from ...core.registry import USER_AGENT, SourceInfo, register

URL = "https://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx"
PHOTO_URL = "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfLibres/OVCFotoFachada.svc/RecuperarFotoFachadaGet"
SERVED = ("EPSG:25829", "EPSG:25830", "EPSG:25831")  # what it is asked in; another CRS is reprojected
TILE = 500  # m
WORKERS = 2  # squares asked for at once
TRIES = 3
GML = "{http://www.opengis.net/gml/3.2}"


def _ring(ring: ET.Element) -> list[list[float]]:
    v = [float(x) for x in ring.find(f".//{GML}posList").text.split()]
    return [[v[i], v[i + 1]] for i in range(0, len(v) - 1, 2)]


def parse(gml: bytes) -> list[dict]:
    """The parts in an answer: [{"id", "building", "floors", "rings": [outer, holes...]}], coordinates as asked for.
    A part of several polygons gives one item each."""
    root = ET.fromstring(gml)
    if root.tag.endswith("ExceptionReport"):
        raise ValueError("the cadastre's service refused: " + " ".join("".join(root.itertext()).split())[:200])
    out = []
    for part in root.iter():
        if not part.tag.endswith("}BuildingPart"):
            continue
        ref = next((e.text for e in part.iter() if e.tag.endswith("}localId") and e.text), "")
        floors = next((e.text for e in part.iter() if e.tag.endswith("}numberOfFloorsAboveGround") and e.text), None)
        for poly in part.iter(f"{GML}PolygonPatch"):
            rings = [_ring(r) for tag in ("exterior", "interior") for r in poly.findall(f"{GML}{tag}")]
            if rings and len(rings[0]) >= 4:
                out.append({"id": ref, "building": ref.split("_")[0], "rings": rings,
                            "floors": int(floors) if floors and re.fullmatch(r"\s*\d+\s*", floors) else None})  # fmt: skip
    return out


def parse_buildings(gml: bytes) -> dict[str, dict]:
    """The buildings in an answer: {reference: {"use": the declared use ("residential", "industrial", "agriculture",
    "office", "retail", "publicServices"; None: none declared), "year": the year built, None when not stated}}."""
    root = ET.fromstring(gml)
    if root.tag.endswith("ExceptionReport"):
        raise ValueError("the cadastre's service refused: " + " ".join("".join(root.itertext()).split())[:200])
    out = {}
    for b in root.iter():
        if not b.tag.endswith("}Building"):
            continue

        def text(tag, b=b):
            return next((e.text.strip() for e in b.iter() if e.tag.endswith("}" + tag) and e.text), "")

        use = re.sub(r"^[\d_]+", "", text("currentUse"))  # "1_residential", "4_1_office"
        year = re.match(r"\d{4}", text("beginning"))
        out[text("localId")] = {"use": use or None, "year": int(year[0]) if year else None}
    return out


class Catastro:
    info = SourceInfo(
        id="es_catastro_bu",
        kind="buildings",
        title="Catastro INSPIRE buildings (outlines and storeys)",
        coverage="Spain (not the Basque Country nor Navarre)",
        licence="Catastro INSPIRE licence v1.0 (commercial use once transformed, naming the source)",
        attribution="Made from data of the Dirección General del Catastro (Spain), {date}",
        url="https://www.catastro.hacienda.gob.es/webinspire/index.html",
        country="ES",
        without=("ES-PV", "ES-NA"),  # their own cadastres
        envelope=(-18.3, 27.5, 4.5, 43.9),
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("fetched along the road only: process/scenery.py")

    def outlines(self, boxes: list[tuple[float, float, float, float]], crs: str, cache: Path) -> list[dict]:
        """The building parts in or reaching into any of the boxes (in `crs`), each once."""
        asked = crs if crs in SERVED else "EPSG:25830"
        to = Transformer.from_crs(crs, asked, always_xy=True) if crs != asked else None
        tiles = set()
        for x0, y0, x1, y1 in boxes:
            if to:
                xs, ys = to.transform([x0, x0, x1, x1], [y0, y1, y0, y1])
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            tiles |= {(i, j) for i in range(math.floor(x0 / TILE), math.floor(x1 / TILE) + 1)
                      for j in range(math.floor(y0 / TILE), math.floor(y1 / TILE) + 1)}  # fmt: skip
        with ThreadPoolExecutor(WORKERS) as pool:
            got = list(pool.map(lambda t: self._tile(t, asked, cache), sorted(tiles)))
        seen, out = set(), []
        for p in (p for parts in got for p in parts):
            # not by its number, which changes from one answer to the next
            key = (p["building"], tuple(sorted(map(tuple, p["rings"][0]))))
            if key in seen:  # on the edge of two squares
                continue
            seen.add(key)
            out.append(p)
        if to:
            back = Transformer.from_crs(asked, crs, always_xy=True)
            out = [{**p, "rings": [list(map(list, zip(*back.transform(*zip(*r))))) for r in p["rings"]]} for p in out]
        return out

    def photo(self, building: str) -> bytes | None:
        """The cadastre's photo of a building's front, None where it has none. One try: a server that refuses is not
        asked again."""
        r = requests.get(PHOTO_URL, params={"ReferenciaCatastral": building}, headers={"User-Agent": USER_AGENT},
                         timeout=(10, 30))  # fmt: skip
        r.raise_for_status()
        return r.content if r.headers.get("Content-Type", "").startswith("image/") and len(r.content) > 2000 else None

    def _tile(self, tile: tuple[int, int], crs: str, cache: Path) -> list[dict]:
        i, j = tile
        kept = cache / f"{self.info.id}_{crs[5:]}_{i}_{j}.json"
        if kept.is_file():
            return json.loads(kept.read_text(encoding="utf-8"))
        box = f"{i * TILE},{j * TILE},{(i + 1) * TILE},{(j + 1) * TILE}"
        parts = parse(_ask("BU:BuildingPart", crs, box))
        if parts:
            of = parse_buildings(_ask("BU:Building", crs, box))
            parts = [{**p, **b} for p in parts if (b := of.get(p["building"])) and b["use"]]
        cache.mkdir(parents=True, exist_ok=True)
        write_atomic(kept, json.dumps(parts))
        return parts


def _ask(what: str, crs: str, box: str) -> bytes:
    """The service's answer (GML) for a box; tried TRIES times."""
    params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": what,
              "srsName": crs.replace(":", "::"), "bbox": box}  # fmt: skip
    for k in range(TRIES):
        try:
            r = requests.get(URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=(10, 90))
            r.raise_for_status()
            ET.fromstring(r.content)  # cut short: asked for again
            return r.content
        except (requests.RequestException, ET.ParseError):
            if k == TRIES - 1:
                raise
            time.sleep(3 * (k + 1))
    raise AssertionError("not reached")


register(Catastro())
