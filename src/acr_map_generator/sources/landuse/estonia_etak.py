"""ETAK, the Estonian Topographic Database: fields, grassland, forest, yards and wetland of Estonia as polygons.

The Land and Spatial Development Board's WFS (GeoServer, no account, no key), one layer per sort of land, in EPSG:3301.
Where a layer has an area, `tyyp_tekst` says which sort it is (CLASSES). The areas leave no gaps and do not overlap.
Layers that give no class are not asked for: water, roads, buildings, and the lines (rows of trees, hedges), too narrow
for the ground's triangles in the game.

Usually 1 to 3 s a layer, at times up to 26 s, an empty one too: TIMEOUT_S is long. An answer holds 5000 objects at
most, the next ones come with STARTINDEX.

Licence: the board's open data licence (1 January 2025): commercial use and redistribution allowed, with the source and
the date the data was obtained named, and a link to the licence.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import requests

from ...core.area import Area
from ...core.land_cover import FIELD
from ...core.registry import USER_AGENT, SourceInfo, register
from ..terrain.estonia_maaruum import CRS, ENVELOPE, LICENCE, LICENCE_URL, to_lest

URL = "https://gsavalik.envir.ee/geoserver/etak/ows"
TIMEOUT_S = (10, 90)  # to connect, to answer
PAGE = 5000  # objects per answer, the server's cap
WORKERS = 3  # layers asked for at once

# layer -> its sorts of land (tyyp_tekst) -> the class (core/land_cover.py); "": known, no class of its own yet
CLASSES: dict[str, dict[str, str]] = {
    "e_301_muu_kolvik_a": {"Haljasala": "meadow", "Jäätmaa": ""},  # green area, waste land
    "e_301_muu_kolvik_ka": {
        "Karjäär": "",  # quarry
        "Kalmistu": "yard",  # cemetery
        "Sadam": "yard",  # harbour
        "Prügila": "yard",  # landfill
        "Spordikompleks": "meadow",  # sports ground
        "Lennuväli": "meadow",  # airfield
    },
    "e_302_ou_a": {"Eraõu": "yard", "Tootmisõu": "yard"},  # private, commercial
    "e_303_haritav_maa_a": {"Põld": FIELD, "Aianduslik maa": "meadow"},  # arable; orchards and gardens
    "e_304_lage_a": {"Rohumaa": "meadow", "Muu lage": "", "Liivane ala": "", "Klibune ala": ""},
    "e_305_puittaimestik_a": {"Mets": "forest", "Põõsastik": "scrub"},
    "e_306_margala_a": {"Madalsoo": "wetland", "Soovik": "wetland", "Raba": "wetland", "Õõtsik": "wetland"},
    "e_306_margala_ka": {"Roostik": "wetland"},  # reeds
    "e_307_turbavali_a": {"Turbaväli": "soil", "Mahajäetud turbaväli": "wetland"},  # peat cut now, and no longer
}


class EstoniaEtak:
    info = SourceInfo(
        id="ee_etak",
        kind="landuse",
        title="Estonian Topographic Database (ETAK)",
        coverage="Estonia",
        licence=LICENCE,
        attribution="Estonian Topographic Database {date}, Republic of Estonia Land and Spatial Development Board "
        f"({LICENCE_URL})",
        url="https://geoportaal.maaruum.ee/eng/spatial-data/estonian-topographic-database-p305.html",
        country="EE",
        envelope=ENVELOPE,
    )
    params = {"layers": sorted(CLASSES)}  # what is fetched: another list fetches again

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("fetched along the route only: process/landuse.py")

    def features(self, bbox: tuple[float, float, float, float], crs: str) -> list[dict]:
        out = [f for got in self._each(self._layer, to_lest(bbox, crs)) for f in got]
        if crs != CRS:
            from rasterio.warp import transform_geom

            for f in out:
                f["geometry"] = transform_geom(CRS, crs, f["geometry"])
        return out

    def _each(self, ask, *args) -> list:
        """ask(layer, *args) of every layer, WORKERS at once. The first that fails ends it, its layer noted: the layers not
        asked for yet are left, as each could wait as long again."""
        failed = Event()

        def one(layer: str):
            if failed.is_set():
                return None
            try:
                return ask(layer, *args)
            except Exception as e:
                failed.set()
                e.add_note(f"layer {layer}")
                raise

        with ThreadPoolExecutor(WORKERS) as pool:
            return list(pool.map(one, self.params["layers"]))

    def _layer(self, layer: str, box: tuple[float, float, float, float]) -> list[dict]:
        out: list[dict] = []
        while True:
            page = self._get(
                {
                    "REQUEST": "GetFeature",
                    "TYPENAMES": f"etak:{layer}",
                    "OUTPUTFORMAT": "application/json",
                    "SRSNAME": CRS,
                    "BBOX": ",".join(f"{v:.1f}" for v in box) + f",{CRS}",
                    "COUNT": PAGE,
                    "STARTINDEX": len(out),
                }
            )
            got = page["features"]
            out += got
            if not got or len(out) >= int(page.get("numberMatched") or 0):
                break
        return [
            {
                "id": f"{layer}.{f['properties']['etak_id']}",
                "layer": layer,
                "type": f["properties"].get("tyyp_tekst") or "",
                "geometry": f["geometry"],
            }
            for f in out
            if f.get("geometry")
        ]

    def _get(self, params: dict, timeout=TIMEOUT_S) -> dict:
        """The service's answer, asked for a second time where it says it failed (not where it did not answer)."""
        for last in (False, True):
            r = requests.get(
                URL,
                params={"SERVICE": "WFS", "VERSION": "2.0.0", **params},
                headers={"User-Agent": USER_AGENT},
                timeout=timeout,
            )
            if r.status_code < 500 or last:
                break
        r.raise_for_status()
        return r.json()  # an error told with 200 is XML: a ValueError

    def classify(self, feature: dict) -> str | None:
        return CLASSES.get(feature["layer"], {}).get(feature["type"])

    def answers(self, bbox: tuple[float, float, float, float], crs: str, timeout: float = 30.0) -> bool:
        """Every layer is asked, for one object: a layer renamed, or failing alone, fails the whole Fetch."""
        try:
            self._each(self._probe, to_lest(bbox, crs), timeout)
        except (requests.RequestException, ValueError, KeyError):
            return False
        return True

    def _probe(self, layer: str, box: tuple[float, float, float, float], timeout: float) -> None:
        self._get(
            {
                "REQUEST": "GetFeature",
                "TYPENAMES": f"etak:{layer}",
                "OUTPUTFORMAT": "application/json",
                "SRSNAME": CRS,
                "BBOX": ",".join(f"{v:.1f}" for v in box) + f",{CRS}",
                "COUNT": 1,
            },
            timeout,
        )["features"]  # none there is an answer too


register(EstoniaEtak())
