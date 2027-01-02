"""IGN LiDAR HD classified point clouds (COPC.LAZ, 1 km tiles, ~34 points/m²) from the Géoplateforme.

A tile is ~175 MB, so only the chunks near the road are read (core/copc.py). The tile list comes from the WFS layer
IGNF_LIDAR-HD_METADONNEE:metadata (`url_npl`). It gives the download service's addresses (whole files: 10 requests per
second); parts of files are asked for at the partial download service's (PARTIAL: 200 per second,
https://cartes.gouv.fr/aide/fr/guides-utilisateur/utiliser-les-services-de-la-geoplateforme/limites-d-usage/),
REQUEST_GAP s between them, WORKERS at most waiting for their answers at once.
Licence: Etalab Licence Ouverte 2.0 (attribution: IGN). Notes: devnote/research/2026-11-29-pointcloud.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ...core.area import Area
from ...core.copc import Points, Reader
from ...core.registry import SourceInfo, register
from ..ign import MAINLAND, TERRITORIES, Territory

WFS_URL = "https://data.geopf.fr/wfs/ows"
TILE_LAYER = "IGNF_LIDAR-HD_METADONNEE:metadata"
WHOLE, PARTIAL = "://data.geopf.fr/telechargement/", "://data.geopf.fr/chunk/telechargement/"
REQUEST_GAP = 0.1  # s between requests: far below the server's limit, for its sake
WORKERS = 6  # an answer can take 4 s, and 15 s are lost where none comes: the next ones do not wait for it


def _address(listed: str) -> str:
    """Where the parts of a file are asked for. https: the list can give http://, where the server may not answer."""
    return listed.replace("http://", "https://", 1).replace(WHOLE, PARTIAL, 1)


_reader = Reader(gap=REQUEST_GAP, workers=WORKERS, address=_address)


class IgnLidarHDPointCloud:
    def __init__(self, territory: Territory = MAINLAND):
        self.info = SourceInfo(
            id="ign_lidarhd_copc" + territory.suffix,
            kind="pointcloud",
            title="IGN LiDAR HD classified point cloud (COPC)",
            coverage=f"{territory.coverage} (progressive national coverage)",
            licence="Etalab Licence Ouverte 2.0",
            attribution="© IGN – LiDAR HD (Etalab 2.0)",
            url="https://geoservices.ign.fr/lidarhd",
            country=territory.country,
            region=territory.region,
            envelope=territory.envelope,
            crs=territory.crs,
            density=10.0,  # the programme's minimum (about 34 measured on La Fauge)
            # ASPRS 3, 4, 5 vegetation (split at 0.5 and 1.5 m), 6 building (IGN LiDAR HD spec): trees and buildings ([scenery])
            classes=(2, 3, 4, 5, 6),
        )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("the point cloud is read along the road only: process/pointcloud.py")

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The 1 km tiles over a bbox in the territory's CRS: [{"name", "url", "points", "acquired"}]."""
        inv = Transformer.from_crs(self.info.crs, "EPSG:4326", always_xy=True)
        # all around the box, not from two corners: its sides are turned against north away from 3 degrees east
        lon0, lat0, lon1, lat1 = inv.transform_bounds(*bbox)
        params = {
            "SERVICE": "WFS",
            "VERSION": "2.0.0",
            "REQUEST": "GetFeature",
            "TYPENAMES": TILE_LAYER,
            "OUTPUTFORMAT": "application/json",
            "BBOX": f"{lat0},{lon0},{lat1},{lon1},urn:ogc:def:crs:EPSG::4326",
        }
        feats = json.loads(_reader.get(WFS_URL, cache, params=params))["features"]
        return [
            {
                "name": f["properties"]["coordonnees_nw"],
                "url": f["properties"]["url_npl"],
                "points": f["properties"].get("nombre_points"),
                "acquired": f["properties"].get("date_debut_acquisition"),
            }
            for f in feats
            if f["properties"].get("url_npl")
        ]

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The tile's points whose octree chunk lies within `band` m of any of the points (in the territory's CRS, a
        line sampled every few metres), and what it cost."""
        return _reader.read_near(tile_url, pts, band, cache)


for _t in TERRITORIES:
    register(IgnLidarHDPointCloud(_t))
