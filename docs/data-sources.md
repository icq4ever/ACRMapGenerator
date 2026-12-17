# Data sources

Survey of open data for real-world rally stages, and the decisions behind what this tool uses.
Currently implemented: IGN LiDAR HD (terrain, canopy height, point cloud) and BD ORTHO (aerial imagery) in France,
the national 1 m terrain and canopy height of Wales and Estonia, the ICGC's 50 cm terrain in Catalonia,
Copernicus DEM (30 m) terrain elsewhere,
OpenStreetMap (roads) everywhere, national aerial imagery in the countries of [Aerial imagery](#aerial-imagery)
below, and Copernicus Sentinel-2 (10 m true colour, from Earth Search on AWS) as the imagery wherever no aerial
imagery serves. Other countries: [#38](https://github.com/icq4ever/ACRMapGenerator/issues/38).

## What the tool uses

| Data | Source | Licence |
|---|---|---|
| Terrain (0.5–25 m) | IGN LiDAR HD (France incl. Corsica) | Etalab Licence Ouverte 2.0 |
| Terrain and vegetation height in Wales (1 m) | Welsh Government LiDAR 2020-2023 (DataMapWales) | Open Government Licence v3.0 |
| Terrain, vegetation height and road surface in Estonia (1 m) | Maa- ja Ruumiamet elevation models (DTM, nDSM) and classified LiDAR point cloud (the board's geoportal) | the board's open data licence (commercial use allowed, with the source and date) |
| Terrain in Catalonia (50 cm) | ICGC LiDAR terrain model 2021-2023 | CC BY 4.0 |
| Terrain elsewhere (30 m, a surface model) | Copernicus DEM GLO-30 (AWS) | Copernicus WorldDEM-30 licence (see [licensing](licensing.md)) |
| Road surface area, side roads (~34 points/m²) | IGN LiDAR HD classified point clouds | Etalab Licence Ouverte 2.0 |
| Vegetation height (50 cm) | IGN LiDAR HD canopy height model (MNH) | Etalab Licence Ouverte 2.0 |
| Land cover in Estonia (fields, meadows, forest, yards, wetland) | Estonian Topographic Database, ETAK (Maa- ja Ruumiamet) | the board's open data licence (commercial use allowed, with the source and date) |
| Roads (route finding only) | OpenStreetMap via Overpass | ODbL |
| Ground colour (20 cm) | IGN BD ORTHO aerial imagery | Etalab Licence Ouverte 2.0 |
| Ground colour, map background (10–50 cm, Switzerland, Austria, Spain, Czechia, Estonia, USA, Japan, Québec) | The countries' own aerial imagery ([below](#aerial-imagery)) | each its own (commercial use allowed, with attribution) |
| Ground colour, map background (10 m, elsewhere) | Copernicus Sentinel-2 satellite imagery (Earth Search on AWS) | Copernicus Sentinel data (commercial use allowed, with attribution) |
| Map background in the app (not in the stages) | OpenStreetMap standard tiles (tile.openstreetmap.org) | ODbL data, tiles under the OSM Foundation's tile usage policy |
| Place search in the app (Ctrl+F, Suggest) | Nominatim (nominatim.openstreetmap.org): one request a second, as its usage policy asks | ODbL |

Shipped road geometry is measured from LiDAR; OSM is used only to find the route. The attribution each stage
needs is listed in its `build/manifest.json` ([licensing.md](licensing.md)).

## Why not Street View / Naver / Kakao Roadview

- All three providers' terms forbid bulk extraction, offline storage and derivative 3D models.
  Google Photorealistic 3D Tiles has the same restriction.
- The data is also technically weak for driving surfaces. Panoramas are about 10 m apart, all shot from the
  road centre, and absent on rural forest roads. Photogrammetry or 3DGS reconstructions smear road camber and
  surface detail.
- **Decision:** street-level imagery is a visual reference at most. Geometry comes from open LiDAR/DEM.

## Open LiDAR sources (WRC-relevant)

| Rally | Country | Source | Notes |
|---|---|---|---|
| Monte-Carlo, Tour de Corse | FR | IGN **LiDAR HD** (cartes.gouv.fr, Géoplateforme) | ~10 pts/m², classified; MNT 50 cm; Etalab 2.0. **Implemented.** |
| Finland | FI | NLS file service | 0.5–5 pts/m², CC BY 4.0 |
| Estonia | EE | Maa- ja Ruumiamet geoportal: DTM 1 m per 5 km sheet, nDSM 1 m per 1 km sheet, LAZ per 1 km | open data licence (source and date). **Implemented** (terrain, canopy, point cloud): files by the geoportal's download links, the sheet worked out from L-EST97; the LAZ has no index, so a sheet is downloaded whole (about 4 points/m² on the regular flights; the scenery finds trees from 3.0, #207) |
| Sweden | SE | Lantmäteriet | check licence/coverage |
| Poland | PL | Geoportal GUGiK | nationwide point cloud |
| Latvia | LV | LĢIA | check |
| Catalunya | ES | ICGC (3rd LiDAR coverage 2021-2023), CNIG (PNOA LiDAR) | ICGC: 8+ pts/m², classified, LAZ in 1 km sheets (not COPC); MET 50 cm / 1 m / 5 m as one COG each for Catalonia (EPSG:25831); CC BY 4.0. **ICGC MET implemented** (terrain); **LiDAR Territorial implemented** (point cloud: 25 pts/m², classes 2-6, 8, 12, 75-77; trees and buildings) and **Cobertes del Sòl 2024** (land cover, 1 m COG: the kind of tree). |
| Sardegna | IT | Sardinia regional geoportal | partial, check |
| Central Europe | CZ/AT/DE | ČÚZK DMR 5G, Austrian states, some German states | ~1 m |
| Wales | UK | DataMapWales, Environment Agency | up to 25 cm, OGL |
| Japan | JP | Shizuoka point-cloud DB, GSI 5 m DEM | regional |
| New Zealand | NZ | LINZ / OpenTopography | CC BY 4.0 |

Also: Switzerland swissSURFACE3D, Slovenia, Norway hoydedata.no, Denmark, USGS 3DEP, OpenTopography (global catalogue).
Korea is restricted: NGII LiDAR needs an application or security review, and only a 5 m DEM is generally open.

Trees and buildings (`[scenery]`) need classified points (vegetation 3/4/5, building 6) at 4 pts/m² or more,
checked 2026-12: **France** IGN LiDAR HD (classes 3-6, COPC, ~10-65 pts/m²; IRC ortho and BD Forêt for kinds),
**Catalonia** ICGC (above), **Estonia** Maa- ja Ruumiamet (5 = all vegetation, 6 = the topographic map's building
outlines, ~4 pts/m²): supported. **Rest of Spain** CNIG PNOA-LiDAR 3rd coverage (2022-2026: classes 3/4/5 at 1 and
3 m, 6, ~5 pts/m², 2 x 2 km LAZ; not yet a provider; the 2nd coverage, 0.5-2 pts/m², is too thin; Mapa Forestal de
España for kinds). **Wales**: no point cloud open (DSM - DTM only: trees could come from the canopy height, buildings
from OSM; not done). Copernicus elsewhere: not enough.

Point density matters. About 0.5 pts/m² is enough for terrain shape but not road detail. At 10 pts/m² or more,
road edges, ditches and berms are visible.

Other French sources for later detail: IGN BD ORTHO / ORTHO HR aerial imagery (20 cm), LiDAR HD canopy height
(MNH) and classified point clouds (vegetation, buildings), BD TOPO (buildings, walls). All under Etalab 2.0.
Coastal Corsica: Shom "Lidar Corsica 2017–2018" (open, attribution).

Stage routes and elevation profiles for reference: rally-maps.com. It blocks automated fetches, so read it by
hand and take geometry from LiDAR/OSM.

## Aerial imagery

Aerial imagery colours the ground of a built stage (the ground bake) and is the app's map background. Outside France
it comes from the countries' own web map tiles: one row each in `sources/imagery/aerials.py` (`AERIALS`), which
gives both the map background and Fetch (the tiles over a stage gathered in EPSG:3857 at the zoom the resolution
asks for, then warped to the stage's CRS). A service goes in only when its publisher's own terms allow commercial
use (stages may be sold), with no key or account; checked 2026-12-06:

| Area | Service | Pixel | Licence (where it is stated) | Attribution | Notes |
|---|---|---|---|---|---|
| Switzerland | swisstopo SWISSIMAGE (WMTS) | 10 cm | swisstopo free geodata: "may be ... used commercially", for the geoservices too ([terms](https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices)) | © swisstopo | fair use ([FSDI terms](https://www.geo.admin.ch/en/general-terms-of-use-fsdi)): an app's requests are fine, no bulk harvesting |
| Austria | basemap.at orthophoto | 30 cm | CC BY 4.0, private and commercial ([basemap.at](https://basemap.at/)) | Datenquelle: basemap.at | |
| Spain | IGN PNOA-MA (TMS) | 25 cm | CC BY 4.0 scne.es, products and services ([IGN licence](https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf)) | PNOA-MA CC BY 4.0 scne.es; in built stages "Obra derivada de PNOA-MA ..." | |
| Czechia | ČÚZK orthophoto (ArcGIS tiles) | 25 cm | network services open, "commercially and non-commercially" ([ČÚZK terms](https://www.cuzk.gov.cz/Predpisy/Podminky-poskytovani-prostor-dat-a-sitovych-sluzeb/Podminky-poskytovani-sitovych-sluzeb-CUZK.aspx)); the orthophoto itself CC BY 4.0 | © ČÚZK – on-line | the service may cut off heavy users |
| Estonia | Maa- ja Ruumiamet orthophoto (the board's WMTS, layer `foto`; its WMS stamps the board's name over the picture) | 40 cm | open data licence, commercial use and redistribution ([licence](https://geoportaal.maaruum.ee/opendata-licence)) | Orthophoto *dd.mm.yyyy*, Republic of Estonia Land and Spatial Development Board, with the licence link; the date is the day of Fetch (`{date}` in the row's credit) | the agency said (2025-11) it may lower the resolution, add a delay and ask for a login: check again if Fetch fails there |
| USA (not Alaska) | USGS The National Map, imagery only (mostly NAIP) | ~1 m, tiles to zoom 16 (~2 m) | U.S. public domain ([USGS](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits)) | U.S. Geological Survey, The National Map | Alaska's imagery in the service is licensed: left out of the border |
| Japan | GSI seamless photo | 50 cm | Public Data License 1.0, commercial use allowed ([GSI](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html)) | 出典：国土地理院; built stages also say they were processed | |
| Québec | MRNF continuous imagery (WMTS) | 25 cm | CC BY 4.0 on Données Québec for "Imagerie orthorectifiée du Québec" ([dataset](https://www.donneesquebec.ca/recherche/dataset/imagerie-orthorectifiee-du-quebec)) | © Gouvernement du Québec (MRNF) | **not confirmed**: the tile service is not listed with that dataset and names no licence; it may hold partners' imagery. Taken in on the dataset's licence (2026-12-06); to confirm with the MRNF |

Not taken: Wales (no open aerial imagery: Sentinel-2), Denmark and Finland (key needed), New Zealand (key needed),
and the countries whose terms are non-commercial or unclear. The survey of candidates is kept outside the
repository.

**Which one serves where.** Each row's area is a border: Natural Earth's 1:10m countries and states (public domain),
in `core/borders.geojson`, made by `scripts/make_borders.py` with the coasts grown about 2 km out to sea. A stage
gets the imagery of the border its area's centre is in; the app lists a country's background, and B and the
attribution follow it, while the map's centre is inside. Natural Earth's land borders are about 1 km off, so a stage
on a border may name its provider in its stage file (`[terrain] sources = {imagery = "..."}`, the ids in
`aerials.py`). Where a national server fails during Fetch, the stage gets Sentinel-2 instead, with a warning; the
manifest names the source used and `fallback_from` the one that failed. The imagery step then stays out of date
("made from sentinel2: ... did not answer"): `build` and Update try the national server first again, and once it
gives the imagery the Stage IR is made again with it. The app asks that server for one tile in the background when
the project opens and when the stage is selected (each server at most every 10 minutes); while it does not answer,
the imagery is not counted as something to fetch, and once it does, Route's checks say so and Fetch turns orange.

**Adding a country:** check the licence as above, add a row to `AERIALS` (URL template, `scheme`: `xyz`, `tms` for
y counted from the bottom, `nrw` for zooms counted from 5, `wms` with its `layer`; the last zoom the server has;
the attribution), run `uv run --with shapely python scripts/make_borders.py` for its border (a state: `region`,
ISO 3166-2), and add it to the table here.

## Land cover

What the ground beside the road is comes from a country's own topographic map, as outlines (kind `landuse`). Today
**Estonia**: ETAK, the Estonian Topographic Database, from the board's WFS
(`https://gsavalik.envir.ee/geoserver/etak/ows`, no key; checked 2026-12-16). Its areas leave no gaps and do not overlap.

| ETAK | Class |
|---|---|
| Põld (arable) | field: green or straw, by the aerial photo |
| Rohumaa (grassland), Haljasala (green area), Aianduslik maa (orchards, gardens), sports grounds, airfields | meadow |
| Mets | forest |
| Põõsastik | scrub |
| Eraõu, Tootmisõu (yards), cemeteries, harbours, landfills | yard |
| Madalsoo, Soovik, Raba, Õõtsik, Roostik, abandoned peat fields | wetland |
| Turbaväli (peat being cut) | soil |
| Muu lage (other open land), sand, stones, quarries, waste land; water, roads, buildings; Puittaimede rida (rows of trees, hedges: lines) | none |

- **The service is slow at times**: 1 to 3 s a layer as a rule, up to 26 s now and then, so a request waits 90 s. An
  answer holds 5000 objects at most; the next come with `STARTINDEX`.
- **The map does not say what grows in a field.** The app takes the field's median colour on the aerial photo, 5 m in
  from its outline: red/green under 0.985 is green, up to 1.03 green but not sure, over it ripe or harvested. Ploughed
  soil is not told by colour: where that was tried, every field it named was a mown hayfield or standing cereal. Where
  less than half of a field, or fewer than 400 pixels, are on the photo, it is green.
- **A server that is down** stops neither Fetch nor Build: the stage goes without, the log says so, and no credit is
  written for data that did not come. The app asks the server in the background, as for the imagery above, and offers
  Fetch again only once every layer answers. Where they do and the Fetch fails all the same, it is offered again after a
  day. A Build does not wait for the server; `build <stage> --to landuse` asks it.

**Adding a country:** its licence must allow commercial use; a module in `sources/landuse/`
([architecture.md](architecture.md#data-kinds-and-providers)). Not taken: Estonia's field parcels with the declared crop
(PRIA, CC BY-SA 3.0) and OpenStreetMap's land use (ODbL), whose terms for a stage made from them are not settled.

## Place search

Route's search box on the map (Ctrl+F) looks a name up in OpenStreetMap's
[Nominatim](https://nominatim.org) (OSM data, ODbL, credited on the map already); a position typed in ("58.03, 26.48")
is not sent anywhere. As its [usage policy](https://operations.osmfoundation.org/policies/nominatim/) asks: on Enter
only (no search while typing), one request a second at most, the app's name in the User-Agent, answers cached
(`gui/places.py`).

A stage's **Suggest** (Route, beside its Place) asks Nominatim's reverse lookup for the village or town at the line's
start and at its finish (two requests, on the click only, cached) and offers "Start – Finish" and each name alone.

## Prior art

- Assetto Corsa (original): jcrr's Tour de Corse and Muracciole–Vezzani stages (method unknown).
- RBR / RallySimFans: real-world stages, including photogrammetry.
- ACR official: laser-scanned real stages.
- BeamNG: Pikes Peak LIDAR Edition; MapNG (real-world terrain generator); EarthNG.
- acr-extrastages: DiRT Rally 2.0 → ACR stage converter; its Stage IR is ACRMG's output format.

## Own capture (future, e.g. Korean roads)

- **Vehicle-mounted DIY (recommended):** Livox Mid-360 (~$750, 360°, ~40 m, built-in IMU)
  + u-blox ZED-F9P RTK (~$250) with **NGII VRS NTRIP corrections (free in Korea)** + 360 camera
  + mini PC running ROS2 and FAST-LIO2 / LIO-SAM / GLIM. Roughly ₩2–3M total.
- Handheld: Mandeye (open-source, Mid-360 based), XGRIDS Lixel, FJD Trion, Leica BLK2GO (high-end).
- Phone LiDAR (iPhone Pro) has only ~5 m range, so it suits props and not roads.
- Drones: photogrammetry (DJI consumer) or Zenmuse L2 (expensive). Korean flight and aerial-photo permits are required.
- Post-processing: CloudCompare, PDAL, LAStools, Blender.
