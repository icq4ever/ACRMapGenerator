# Data sources

Survey of open data for real-world rally stages, and the decisions behind what this tool uses.
Currently implemented: IGN LiDAR HD (terrain, canopy height, point cloud) and BD ORTHO (aerial imagery) in France and La Réunion,
the national 1 m terrain and canopy height of Wales and Estonia, swisstopo's terrain, canopy height and point cloud in Switzerland, the ICGC's 50 cm terrain in Catalonia, GSI's terrain in Japan (1 m, else 5 m or 10 m),
Copernicus DEM (30 m) terrain elsewhere,
OpenStreetMap (roads) everywhere, national aerial imagery in the countries of [Aerial imagery](#aerial-imagery)
below, and Copernicus Sentinel-2 (10 m true colour, from Earth Search on AWS) as the imagery wherever no aerial
imagery serves. Other countries: [#38](https://github.com/icq4ever/ACRMapGenerator/issues/38).

## What the tool uses

| Data | Source | Licence |
|---|---|---|
| Terrain (0.5–25 m) | IGN LiDAR HD (France incl. Corsica, La Réunion) | Etalab Licence Ouverte 2.0 |
| Terrain and vegetation height in Wales (1 m) | Welsh Government LiDAR 2020-2023 (DataMapWales) | Open Government Licence v3.0 |
| Terrain, vegetation height and road surface in Estonia (1 m) | Maa- ja Ruumiamet elevation models (DTM, nDSM) and classified LiDAR point cloud (the board's geoportal) | the board's open data licence (commercial use allowed, with the source and date) |
| Terrain (50 cm), vegetation height and classified point cloud (12 points/m² and more) in Switzerland | swisstopo swissALTI3D, swissSURFACE3D Raster and swissSURFACE3D ([below](#switzerland)) | swisstopo free geodata (commercial use allowed, "© swisstopo") |
| Terrain in Japan (1 m, else 5 m or 10 m) | GSI elevation tiles ([below](#japan)) | Public Data License 1.0 (commercial use allowed, with the credit) |
| Terrain in Catalonia (50 cm) | ICGC LiDAR terrain model 2021-2023 | CC BY 4.0 |
| Terrain in the rest of Spain (5 m) | IGN / CNIG terrain model MDT05 (WCS) | CC BY 4.0 |
| The same at 50 cm, and its point cloud (~5 points/m²): files the user downloads | CNIG MDT50cm and PNOA-LiDAR, 3rd coverage 2022-2025 ([below](#spain-files-downloaded-by-hand)) | CC BY 4.0 |
| Terrain elsewhere (30 m, a surface model) | Copernicus DEM GLO-30 (AWS) | Copernicus WorldDEM-30 licence (see [licensing](licensing.md)) |
| Road surface area, side roads (~34 points/m²) | IGN LiDAR HD classified point clouds | Etalab Licence Ouverte 2.0 |
| Vegetation height (50 cm) | IGN LiDAR HD canopy height model (MNH) | Etalab Licence Ouverte 2.0 |
| Vegetation height in Catalonia and the rest of Spain (1 m) | made by the app from the classified point cloud above | as the point cloud's |
| Tree height elsewhere (about 1 m, estimated from satellite images, not measured) | Canopy Height Maps v2, Meta and World Resources Institute (AWS) | CC BY 4.0 |
| Land cover in France (fields, meadows, vineyards, forest, scrub, wetland) | IGN BD TOPO, BD CARTO, BD Forêt V2, the farm parcels (RPG, by the ASP) and the protected wetlands (BCAE 2, by the ministry of agriculture) | Etalab Licence Ouverte 2.0 |
| Land cover in Estonia (fields, meadows, forest, yards, wetland) | Estonian Topographic Database, ETAK (Maa- ja Ruumiamet) | the board's open data licence (commercial use allowed, with the source and date) |
| Land cover in Spain (fields, orchards and vineyards, meadows, forest, scrub, yards, wetland) | SIOSE AR, reference year 2017 (IGN and the regions), and the crops farmers declare in SIGPAC (FEGA) | CC BY 4.0, both |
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
| Poland | PL | Geoportal GUGiK | nationwide LAZ, 4-20 pts/m², a 1 m terrain model (NMT) and a surface model (NMPT); free for any use, no named licence. The servers seem to answer only from the EU (checked 2026-12-23, [#548](https://github.com/icq4ever/ACRMapGenerator/discussions/548)). **Tried on one real stage; used where the servers answer**: [Poland](#poland) |
| Latvia | LV | LĢIA | check |
| Catalunya | ES | ICGC (3rd LiDAR coverage 2021-2023), CNIG (PNOA LiDAR) | ICGC: 8+ pts/m², classified, LAZ in 1 km sheets (not COPC); MET 50 cm / 1 m / 5 m as one COG each for Catalonia (EPSG:25831); CC BY 4.0. **ICGC MET implemented** (terrain); **LiDAR Territorial implemented** (point cloud: 25 pts/m², classes 2-6, 8, 12, 75-77; trees and buildings) and **Cobertes del Sòl 2024** (land cover, 1 m COG: the kind of tree). |
| Sardegna | IT | Sardinia regional geoportal | partial, check |
| Central Europe | CZ/AT/DE | ČÚZK DMR 5G, Austrian states, some German states | ~1 m |
| Wales | UK | DataMapWales, Environment Agency | up to 25 cm, OGL |
| Japan | JP | GSI elevation tiles (1 m in most of it, else 5 m or 10 m), Shizuoka point-cloud DB | **GSI's tiles implemented** (terrain): [Japan](#japan) |
| New Zealand | NZ | LINZ / OpenTopography | CC BY 4.0 |

Also: Switzerland (**implemented**, [below](#switzerland)), Slovenia, Norway hoydedata.no, Denmark, USGS 3DEP, OpenTopography (global catalogue).
South Korea: no source in the app; sharing what is made from the national data needs a review first ([below](#south-korea)).

Trees and buildings (`[scenery]`) need classified points (vegetation 3/4/5, building 6) at 4 pts/m² or more,
checked 2026-12: **France** IGN LiDAR HD (classes 3-6, COPC, ~10-65 pts/m²; IRC ortho and BD Forêt for kinds),
**Catalonia** ICGC (above), **Estonia** Maa- ja Ruumiamet (5 = all vegetation, 6 = the topographic map's building
outlines, ~4 pts/m²): supported. **Rest of Spain** ([by hand](#spain-files-downloaded-by-hand)) CNIG PNOA-LiDAR 3rd coverage (2022-2026: classes 3/4/5 at 1 and
3 m, 6, ~5 pts/m², LAZ in 1 x 1 km tiles; no direct links, so the user downloads the files,
[#63](https://github.com/icq4ever/ACRMapGenerator/issues/63); the 2nd coverage, 0.5-2 pts/m², is too thin; Mapa
Forestal de España for kinds). **Poland** GUGiK ([below](#poland)): trees and buildings found on one real stage. **Switzerland** swisstopo ([below](#switzerland)): 5 = all vegetation as the app reads it, 6, 12 pts/m² or more: supported. **Wales**: no point cloud open: trees only, from the canopy height (below).

### Trees without a point cloud

Where no point cloud covers a stage, its trees come from a map of tree heights (`process/tree_heights.py`): trees only,
no buildings and no ground cover. The better map is taken:

1. **The country's measured canopy height** (Wales: DSM - DTM, 1 m): a tree at each peak, and the woods filled between
   them. A surface model has roofs in it: flat patches, and what the map below sees no tree near, get none.
2. **Canopy Height Maps v2** (Meta and World Resources Institute, CC BY 4.0, worldwide): heights estimated from
   satellite images by a model trained on airborne LiDAR. One GeoTIFF per level 10 web map tile, whole metres,
   `s3://dataforgood-fb-data/forests/v2/global/dinov3_global_chm_v2_ml3/chm/<quadkey>.tif`, no account. The woods are
   filled at about 200 trees a hectare, each as high as the map says there. It is used for the trees only, not to tell
   which road is under trees: it shows trees over most narrow roads.

Checked on four stages with measured heights, 1 to 20 m from the road's edge (2026-12-31):

| Stage | Ground under trees: measured / v2 | Measured tree cover v2 finds | Median height where both have trees: measured / v2 | Trees placed: point cloud / measured heights / v2 |
|---|---|---|---|---|
| France, Vercors | 25% / 23% | 73% | 11.6 / 12.0 m | 1,078 / 1,237 / 902 |
| France, Alps foothills | 20% / 20% | 71% | 11.7 / 12.0 m | 673 / 1,227 / 1,162 |
| Switzerland, Valais | 12% / 9% | 41% | 10.0 / 7.0 m | 377 / 367 / 173 |
| Wales | 34% / 33% | 82% | 11.2 / 8.0 m | none / 1,676 / 1,091 |

So the woods are about where they are; single trees and rows are often missing, and in the mountains more than half.
Roofs in Wales, on 69 buildings beside one stage: 22 trees still stand on 13 of them.

### Spain: files downloaded by hand

The CNIG's [download centre](https://centrodedescargas.cnig.es/CentroDescargas/) gives its finest data to a person only.
The app downloads nothing from it and reads no order file (`.jnlp`) of it: the user downloads the files on the site and
puts them, names unchanged, in the project's `_cache/terrain/` and `_cache/lidar/`, for all its stages. For another project there, copy them.

- **MDT50cm, 3rd coverage** (GeoTIFF per 1:5000 sheet, about 3.6 x 2.3 km): the terrain. A sheet is known by its cells and
  its place, not by its name. Fetch needs them for the whole road and 60 m either side: a cell of the 5 m model is wider
  than the road. That model fills only the ground further out, and the distance; there can be a step of some decimetres
  where a sheet ends. The 3rd coverage is still being published: where the site has no sheet yet, **Fetch with 5 m there**
  goes on after a warning (`coarse = true` in the stage file's `[terrain]` table), and the sheets are taken once they
  are in the folder. A stage whose file names its own terrain (`sources = { terrain = "es_ign_mdt05" }` or
  `"copernicus_dem30"` in its `[terrain]` table) is fetched without them.
- **LiDAR, 3rd coverage** (LAZ per 1 x 1 km tile, 40-90 MB): the point cloud, for the road's surface, trees and buildings. Fetch works
  without it, but where a tile is missing there are no trees or buildings, so a finished stage needs it.

1 · Route says how many of a stage's files are there (for the terrain in the Canaries, whose sheets the app does not know,
how much of the road has them); **Files to download…** there lists what is missing, the tiles with the most of the road first, and opens the site's search at it, by
plain links. While it is open it looks at the folders every 2 seconds: a file put there is counted once it is copied whole,
and **Fetch** appears when the road's terrain is complete. Catalonia is not concerned: the ICGC's data is downloaded by the app.

Point density matters. About 0.5 pts/m² is enough for terrain shape but not road detail. At 10 pts/m² or more,
road edges, ditches and berms are visible.

Other French sources for later detail: IGN BD ORTHO / ORTHO HR aerial imagery (20 cm), LiDAR HD canopy height
(MNH) and classified point clouds (vegetation, buildings), BD TOPO (buildings, walls). All under Etalab 2.0.
Coastal Corsica: Shom "Lidar Corsica 2017–2018" (open, attribution).

Stage routes and elevation profiles for reference: rally-maps.com. It blocks automated fetches, so read it by
hand and take geometry from LiDAR/OSM.

### Poland

GUGiK's terrain (1 m, by WCS), canopy height (surface minus terrain) and classified point cloud (LAZ per map sheet, found
in its WFS index). They were written without reaching the servers, which seem to answer only from the EU. A user in Poland
made a whole stage with them (Kosocicka, 1.7 km in the south of Kraków, 2026-12-24): Fetch and Build went through, with
885 trees and 350 building pieces. The data took about 28 minutes, most of it the point cloud (files of 65 to 97 MB).
Not checked yet: how the terrain's heights (KRON86) and those of the newer point clouds (EVRF2007), about 0.2 m apart, fit
together, and the canopy made from the point cloud here. Please say how other places went in
[#550](https://github.com/icq4ever/ACRMapGenerator/issues/550).

The app asks the servers whether they answer when the map is zoomed in there, or when a stage there needs them, and the
Log says what it found (`core/reach.py`; any provider can name its servers for this, `SourceInfo.hosts`):

- They answer: these sources are used. That is remembered, so a server that is down later stops the Fetch with an error
  and does not turn the stage to coarser data.
- They do not: the stage is built from the worldwide 30 m terrain, without a canopy or a point cloud. They are asked
  again after an hour, or when the app is started again.
- They answer, but a request gets nothing back: it is asked three times, waiting 480 s each. The Log names each such
  request, and any that took over 10 s. The surface model took about 4 minutes for each request, small or large
  (2026-12-24), so the canopy's tiles are asked for together. Where it still fails, the canopy is made from the point cloud
  (`sources/canopy/from_pointcloud.py`).

To use the worldwide terrain in any case, name it in the stage file (it leaves the canopy and the point cloud as they
are):

```toml
[terrain]
sources = { terrain = "copernicus_dem30" }
```

### Switzerland

swisstopo's elevation data, in 1 x 1 km tiles, listed by its STAC API (no account). A tile is flown again every few years: the
newest year is used. All of it is in LV95 (EPSG:2056), heights in LN02.

- **Terrain**: swissALTI3D, 0.5 m, read only where it is needed.
- **Canopy height**: the surface model (swissSURFACE3D Raster, 0.5 m) minus the terrain.
- **Point cloud**: swissSURFACE3D, with ground (2), vegetation (3) and buildings (6). Its 3 is all the
  vegetation, not only the low: the app reads it as 5. The tiles seen from
  2025 on are COPC files: only what lies near the road is read. The older ones are zipped LAS files without an index, so a tile
  the road comes near is downloaded whole: 138 to 203 MB in the Jura and near Bern, 437 to 626 MB at Champex in the Valais (2026-12-31).
  They are kept, zipped, in the project's `_cache/lidar/`, so each is downloaded once.

The intensity's scale differs from one tile to the next (3 to 13 near Bern, 25 000 to 50 000 in the COPC tiles). The road is
told from the ground beside it by that intensity, so the files a stage crosses are first brought to one scale, by the
brightness of the road in each.

The data ends at the border. A stage near it, and the distance around one, has the worldwide 30 m terrain beyond (the Log says
so, and the stage credits it). A road that crosses the border is rough there.

### Japan

The terrain comes from the [elevation tiles](https://maps.gsi.go.jp/development/ichiran.html) of GSI, the national mapping
agency ([#726](https://github.com/icq4ever/ACRMapGenerator/issues/726)): PNG web map tiles,
`https://cyberjapandata.gsi.go.jp/xyz/<set>/{z}/{x}/{y}.png`, no account. They give the height of the ground, without
buildings; GSI's pages do not say how trees are treated. The finest set with a value is used at each place:

| Set | Cell | Made from | Last zoom | Best there is, share of the land |
|---|---|---|---|---|
| `dem1a_png` | 1 m | airborne laser | 17 | about 74% |
| `dem5a_png` | 5 m | airborne laser | 15 | about 18% |
| `dem5b_png`, `dem5c_png` | 5 m | aerial photographs | 15 | under 2% |
| `dem_png` | 10 m | contour lines | 14 | about 7% |

(Counted on the tiles of zoom 8, pixels of some 500 m, 2026-12-31.) The Log says how much of a stage came from each.

- **Where one set ends,** the next one is brought to its height, less and less over 20 m, so that no step crosses the road.
  At three places the 1 m and 5 m models were mostly within 0.5 m of each other, the 5 m and 10 m ones within 11 m.
- **On 5 m and 10 m ground** the shape of the land is right, but a cell is as wide as the road: no ditches or camber.
- **The sea** has no tiles: the worldwide 30 m model there, credited too.
- **Trees** come from estimated heights ([how](#trees-without-a-point-cloud)); **buildings** need a point cloud, not there yet.

**Terms** (GSI's pages as we read them; they do not mention games):

- GSI [lists](https://maps.gsi.go.jp/development/ichiran.html) the elevation tiles, like the seamless photo, under "not
  Basic Survey Results, usable with the credit only" (基本測量成果以外で出典の記載のみで利用可能なもの): no application.
  Its [Q&A](https://www.gsi.go.jp/LAW/2930-qa.html) (Q1-19) says the same of making maps from such tiles.
- The [site's terms](https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html) apply, PDL 1.0: commercial use and
  changes allowed. The credit must say that the data was processed; their example for these tiles is
  「地理院タイル（標高タイル（基盤地図情報数値標高モデル））を加工して作成」.
- The original files (基盤地図情報) from GSI's download site are Basic Survey Results. Relief maps and 3D models
  [made from them](https://www.gsi.go.jp/LAW/2930-sample.html) need approval under the Survey Act (測量法, article 30).
  So a provider should read the tiles, not those files.

Shizuoka and Hyōgo publish data of their own (CC BY; Shizuoka's point cloud is ODbL in the centre and west). Whether the
Survey Act asks for an approval there is still to be checked.

### South Korea

The app has no source for Korean data: a stage there uses the worldwide data. The public DEM of the National Geographic
Information Institute (NGII) is 90 m, coarser than Copernicus; finer elevation, point clouds and georeferenced orthophotos
fall under the national spatial data security rules (surveyed 2026-12-19).

I asked NGII, an institute of the Ministry of Land, Infrastructure and Transport (국토교통부), about using its
elevation, orthophotos and aerial LiDAR. Its answer (December 2026):

- **Use**: allowed, commercial or not, with the source named. Individuals may apply for the aerial LiDAR too.
- **Distribution** of what is made from it, free or paid: a publication review first (Act on the Establishment and
  Management of Spatial Data, Art. 15 (4)), by the Spatial Information Quality Management Institute
  ([SIQMS](https://www.siqms.or.kr)), which also says whether a work needs it.
- **A site people abroad can download from**: counts as taking the data out of the country, and needs an export permission
  review. A 3D model made from the data counts too, LiDAR included.
- **The program**: not an export as long as it is developed with other countries' open data only. Developed with NGII's
  data, it would need the export review as well.
- **Credit**: NGII (국토지리정보원) named where users see it.

I am going to ask whether ACRMG's stages need the publication review, the export permission review or both. Until that is
answered, these are not allowed:

- NGII data, or anything made from it, in this repository, its tests, examples or installers.
- A provider for it. What "developed with" covers (test data too?) has to be asked as well.
- Sharing a stage made from it: its Stage IR and stage pack hold the terrain with its real position and heights.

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

### Painted lines

Reading the road's painted lines ([stage-format.md](stage-format.md), `[road_lines] from_photos`) needs photos of 25 cm
per pixel or finer (`process/road_photos.py`, `MAX_RES`; the search was set at 20 cm) and the country's own rules for its
paint (colour, length and beat of the dashes: `READ` lists the sources whose rules the search knows). The road has to be
paved, and side roads to be in OpenStreetMap. Trees, shadows and a photo that is off the road's line cost lines.

| Area | Photos | Lines read |
|---|---|---|
| France incl. Corsica | 20 cm | yes; tried on two stages |
| La Réunion | 20 cm | yes; not tried |
| Switzerland | 10 cm | no: its rules are to be added |
| Spain, Czechia, Québec | 25 cm | no: their rules are to be added, and the photos are at the limit |
| Austria, Estonia, Japan, USA | 30 cm and coarser | no: too coarse |
| elsewhere | 10 m | no: satellite imagery |

Where they are not read, the lines are placed by the rules.

## Land cover

What the ground beside the road is comes from a country's own maps, as outlines (kind `landuse`). Today France, Estonia and
Spain. The class list, the fetch, the raster, the Stage IR and the game's textures are the same for every country; a
country adds where its outlines are and which class each of its sorts of land has.

**The map does not say what is seen in a field.** The app takes the field's median colour on the aerial photo, 5 m in
from its outline: red/green under 0.985 is green, up to 1.03 green but not sure, over it ripe or harvested. Ploughed
soil is not told by colour: where that was tried, every field it named was a mown hayfield or standing cereal. Where
less than half of a field, or fewer than 400 pixels, are on the photo, it is green. A **vineyard** under 0.985 has grass
between its rows (meadow), any other bare earth (soil): of 8 parcels each, those in Alsace have 0.78 to 0.95, those in
Languedoc and Provence 0.99 to 1.07.

**A server that is down** stops neither Fetch nor Build: the stage goes without, the log says so, and no credit is
written for data that did not come. The app asks the server in the background, as for the imagery above, and offers
Fetch again only once every layer answers. Where they do and the Fetch fails all the same, it is offered again after a
day. A Build does not wait for the server; `build <stage> --to landuse` asks it.

### France

With Corsica; of the overseas departments La Réunion only, [below](#la-réunion). From IGN's Géoplateforme WFS (`https://data.geopf.fr/wfs/ows`, no key;
checked 2026-12-17). No map of France has all of it, so seven layers are laid over each other, the upper ones first (but crops, vines
and sown grass lie over the woods, below):

| Layer | Sorts of land | Class |
|---|---|---|
| `BDTOPO_V3:cimetiere` | cemeteries | yard |
| `BDTOPO_V3:surface_hydrographique` | lakes, ponds, lagoons, rivers, reservoirs | none, whatever lies below |
| `BDTOPO_V3:zone_de_vegetation` | Forêt fermée mixte, Bois | forest |
| | Forêt fermée de feuillus, Peupleraie | forest (broadleaf) |
| | Forêt fermée de conifères | forest (conifer) |
| | Forêt ouverte (single trees over grass and bushes), Lande ligneuse | scrub |
| | Lande herbacée | meadow |
| | Haie (hedges) | none |
| `TOURBIERES_ZONES-HUMIDES.BCAE:bcae` | tourbière, zone humide effective | wetland |
| `surface_hydrographique` again | Marais (marsh) | wetland |
| `RPG.LATEST:parcelles_graphiques` | cereals, maize, oil crops, vegetables, ... | field: green or ripe, by the aerial photo |
| | permanent and temporary grass (PPH, PTR), pasture with bushes (SPH), hay of clover and lucerne, fallow, orchards, olives | meadow |
| | rough grazing, mostly bushes (SPL, SIN) | scrub |
| | vines (VRC) | meadow or soil, by the aerial photo |
| | grazed oak and chestnut woods (CEE, CAE), chestnuts (CTG), planted wood | forest |
| | reeds; runs of pigs and poultry | wetland; soil |
| | not farmed this year (SNE), greenhouses, salt pans | none |
| `BDCARTO_V5:occupation_du_sol` | Rocher, éboulis; Glacier, névé: over summer pastures (SPH) and the BD Forêt's grass only | none, whatever lies below |
| `zone_de_vegetation` again | Vigne, Verger: older and coarser than the parcels | as vines, orchards |
| `LANDCOVER.FORESTINVENTORY.V2:formation_vegetale` (BD Forêt V2) | Formation herbacée: the grass of the high mountains | meadow |

- **Woods and parcels overlap.** Which lies on top was set by the LiDAR canopy height, at nine places (144 km²). A
  pasture's parcel goes over the groves in it and a mountain one over whole forests: where the two meet, 68 to 86 % has
  trees, so the wood is drawn on it. A field, vineyard or sown grass inside a wood is one felled since the wood was mapped
  (at La Fauge outlines of 2014): there the parcel is drawn, except over a grove (Bois). A wood felled for a permanent
  pasture stays forest: the maps do not tell it from a wooded pasture.
- **Water** lies over all but cemeteries: the wetland zones take in whole ponds and lagoons (in 2 x 2 km of the Camargue,
  236 of 283 ha of water would be wetland). A pond drained and sown for a year, as in the Dombes, has no class either: of
  11 large ones declared as fields there, the photo shows 5 under water.
- **Rock and scree in the high mountains** are inside the summer pastures, parcels of hundreds of hectares. The BD CARTO
  takes out what is larger than 25 ha, with coarse outlines: at the Col du Galibier (2 x 2 km) 87 of 324 ha of meadow.
  Smaller scree and bare slopes are still drawn as meadow.
- **What has no class:** 9 % of the ground within 280 m of La Fauge SS1 and SS2, 3.5 % on Corsica SS8. Most of it is roads,
  hedges, buildings and the gardens around them; open ground that nobody declares is 0.4 to 1.5 % of the whole. It is more where little is
  farmed or wooded: towns, water, large areas of rock.
- **The service** takes 1 to 3 s a layer, 3 to 5 s a square of 4 km. A request is at times not answered; after 20 s it
  is asked again. The RPG is the last edition there (2025 today): what a field has is what was declared for that year.
- Not taken: OCS GE (not on the WFS for the whole country), the rock outcrops farmers declare beside the RPG
  (`surfaces_non_agricoles`: finer than the BD CARTO, but served under its year, the last one only: the next edition
  would fail every Fetch), the BD TOPO's sports grounds and zones of activity (next to
  nothing on the stages it was tried on, and no class that looks like them).

### La Réunion

IGN's data covers the island too (#687; asked 2026-12-31), under the same licence and on the same services, but in its own
projection: RGR92 / UTM 40S (EPSG:2975), with layers of their own for the terrain and the canopy height
(`...RGR92UTM40S`). What differs from one territory to the next is in `sources/ign.py`.

- **LiDAR HD:** terrain and canopy height at 50 cm, and the classified point cloud in COPC tiles of 1 km.
- **BD ORTHO:** the same layer as in France.
- **Land cover:** BD TOPO, BD CARTO, the farm parcels (RPG) and the wetlands (BCAE 2, 64 ha). The BD Forêt V2 has nothing
  there and is not asked for. Sugar cane and banana groves (BD TOPO) are fields.
- **Its country is `RE`**, its own ISO code, so the sky is on the island's time (UTC+4). The game has no flag for it and
  shows France's. Auto picks the temperate plants, Alsace's ground and Greece's weather, the game's warmest and the only one
  without snow: the game has nothing tropical. A project whose country is `FR` gets the same data and time there, but France's
  weather and plants.
- **A stage made there before** (0.14.1 or older) is in EPSG:32740, which IGN's data does not come in: write `crs = "EPSG:2975"`
  in its stage file's `[terrain]`, then Fetch.

The other overseas departments (Guadeloupe, Martinique, Guyane, Mayotte) have not been checked.

### Estonia

ETAK, the Estonian Topographic Database, from the board's WFS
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

The service is slow at times: 1 to 3 s a layer as a rule, up to 26 s now and then, so a request waits 90 s.

### Spain

With Catalonia, the Balearics and the Canaries. Two sources (no key; checked 2026-12-26), the declared crops over the map:

| Source | What | Class |
|---|---|---|
| Water of SIOSE AR | rivers, lakes, reservoirs, pools, the sea | none, whatever lies below; a river's parcel can be a wood (below) |
| SIGPAC `cultivo_declarado` | cereals, sunflower, pulses, vegetables, fallow, stubble | field: green or ripe, by the aerial photo |
| | olives, vines, almonds, citrus and other fruit, nuts | grass or bare earth between the rows (meadow or soil), by the aerial photo |
| | lucerne, clover, sown grass | meadow |
| | planted woods | forest |
| SIOSE AR | bosque mixto; de frondosas; de coníferas | forest; forest (broadleaf); forest (conifer) |
| | matorral, combinación de vegetación | scrub, or forest where trees have half of it |
| | wetlands, bogs, salt marshes | wetland |
| SIGPAC again | permanent pasture; with bushes | meadow; scrub |
| SIOSE AR again | cultivo herbáceo | field |
| | fruit trees, olives, vines | as above, by the photo |
| | prado, pastizal, parks | meadow |
| | buildings, industry, farms, harbours | yard |
| | roads, bare ground, rock, beaches, quarries, greenhouses, airports, salt pans | none |

- **SIOSE AR** follows the parcels of the land register, so its outlines are as fine as fields, and leaves no gaps. Its
  classes are the CODIIGE codes, 46 of them. It is of 2017: what was sown, planted or felled since comes from the
  declarations. From the IDEE's INSPIRE WFS (`https://servicios.idee.es/wfs-inspire/ocupacion-suelo`, layer
  `lcv:LandCoverUnit`), which gives GML only. It says 503 when asked for several things at once, so it is asked for one
  page at a time, and again after a wait. A page's `numberMatched` is the page's own count: a page that is not full is the last.
- **SIGPAC** is the land parcel system for the EU's farm aid. The declared crops of the current year, by 1068 crop codes, from
  FEGA's OGC API - Features (`https://sigpac-hubcloud.es/ogcapi`), 250 objects an answer. The parcels themselves (`recintos`)
  come without their use there, so they are not asked for.
- **Looked at** over the aerial photo in eight places of 1 km² (Castellón, Jaén, Asturias, Navarre, Galicia, Tenerife,
  Mallorca, Catalonia): fields, terraces, woods, scrub and villages lie where the photo has them. Not right: a wood
  felled after 2017 stays a wood where the map has it as one, and open ground in a town (streets, squares) has no class.
- **Woods the map does not have**: SIOSE has pine woods as scrub (330), and a dry ravine 50 m wide as a watercourse
  (511: the land register's whole parcel). Its scrub, mixtures (340, 260), bare ground (354) and watercourses are
  therefore checked against the LiDAR point cloud, and are forest where trees over 3 m stand close together (half of the
  22 m around; `process/tree_cover.py`). On a 1 km stage in Castellón that is 17 ha more, and they lie on the woods of the
  photo. Only files the stage has are read: where none is, the map stands as it is.
- **Time**: SIOSE gives about 100 outlines a second, so Spain is asked by squares of 1 km, not 4: the 6 squares of a 1 km
  stage in Castellón took 50 s. They are kept, as everywhere.
- Not taken: SIOSE's edition of 2020 (not on the service), the land use layer of the same WFS (what land is used for, not
  what is on it), Catalonia's own land cover (`icgc_mcsc.py`: a raster, used for the kinds of trees).

### Adding a country

1. Its licence must allow commercial use.
2. A WFS: a module in `sources/landuse/` as `estonia_etak.py`, importing it in `__init__.py`. It is data only: the
   licence, credit and area (`SourceInfo`), the URL and CRS, and per layer its name, the properties that name an object
   (`""`: the answer's own id) and its sort of land, and a table from the sorts to the classes (`core/land_cover.py`; `FIELD` and `VINEYARD` are told by
   the photo). Layers that overlap get a `level` each. `wfs.py` and `outlines.py` do the rest: pages, a second try, several layers at once.
   Not a GeoServer: the same module on `LandUseMap` (`outlines.py`), each layer with the `service` it comes from, as
   `spain_siose.py`: `GmlWfs` for a WFS that gives GML only (most INSPIRE services), with a function that reads the sort of
   land, `OgcApi` for an OGC API - Features. A server of another kind is a new `Service` beside them, for every country.
   Else the functions of `LandUseProvider` ([architecture.md](architecture.md#data-kinds-and-providers)).
3. List every sort of land the source has, also those without a class: `""` where what lies below
   shows, `CLEAR` where nothing may (water, rock). One not listed is warned of at each build.
   Sorts that are often a wood in truth (scrub, bare ground) go in the layer's `unsure`: the point cloud decides there, if
   its provider has `whole_files` (Spain and Catalonia now).
4. A country without a provider of any kind yet needs its border (`scripts/make_borders.py`).
5. Look at the classes over the aerial photo (the map's Land cover view), then add the source here, in
   [licensing.md](licensing.md#source-data) and in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). A test
   (`test_every_land_cover_source_is_credited`) fails where one of the three does not name it.

No text in the app names the countries: the tick box, the steps and the views go by the provider's area.

Not taken: Estonia's field parcels with the declared crop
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
