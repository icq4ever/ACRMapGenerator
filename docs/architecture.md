# Architecture

How the code is organised, how a stage is built, and the rules for extending it.
For the methods themselves (centreline, width, mesh, ...) see [how-it-works.md](how-it-works.md).

## Scope

```
open data (LiDAR, OSM, ...) ──► generator (src/) ──► Stage IR ──► builder (builder/) ──► ACR stage mod
```

- **Generator (`src/`, Python):** fetching open geodata, extracting the road and its profile, building physics
  ground and scenery, writing Stage IR (and the stage package for previews). It makes stages from open data only, never
  from game files. The app around it is in `src/` too: it runs the builder to install stages, and reads the co-driver's
  voices from the user's own game.
- **Builder (`builder/`, .NET / PowerShell):** everything that touches game files (cooking, baked physics, menu
  tables, paks, install). It is ACR Extra Stages (cherrymcgerry) from my fork, included as a git subtree, and
  reads only the Stage IR from the generator. Keeping the IR as the only interface means the generator only ever
  handles open data.

## Code layout

```
src/acr_map_generator/
  core/
    area.py        Area: WGS84 bbox -> projected grid
    stage.py       stage file schema (pydantic), load/validate/new
    planting.py    the stage file's [planting]: the trees and shrubs planted by hand
    replay.py      the stage file's [replay]: the replay's cameras set by hand and turned off
    rally.py       the stage file's [rally] (the rally day): its schema, kinds and text
    variants.py    the stage file's [[variants]] (other ways to drive the stage): where their points fall, the checks, the text
    trace.py       route files (GPX / KML / KMZ / GeoJSON): stage lines and placemark names (import-route)
    route_store.py a project's route: one <stage>/<stage>.route.geojson per stage, read as a route file
    placement.py   timing and surface points on a centreline (metres along it), with checks
    section.py     how much of the line is built: the road kept before the start and after the finish or stop
    curve.py       the line for the build: a smooth curve through the drawn vertices, slips of the drawing dropped
    registry.py    data kinds, Provider protocol and each kind's (GridProvider, PointCloudProvider, ImageryProvider),
                   provider selection
    copc.py        reading COPC point clouds over HTTP near a line (any provider that serves COPC.LAZ)
    laz.py         reading a whole LAZ/LAS file from the disk (point clouds without an index), in batches, only the
                   fields used; near_kept: the points near a line, without the coordinates of all, kept in
                   <project>/_cache/lidar/near/, so a later build whose line moved less than KEEP_MARGIN m reads them
                   instead of the whole file (the same points), and one with the same line and band takes the last
                   read's selection of them (<file>.<n>.sel)
    warp.py        grids from rasters in any CRS (write_grid), canopy as surface minus terrain (difference)
    manifest.py    <stage>/build/manifest.json: layers, licences, attribution, step fingerprints
    land_cover.py  the classes of the ground beside the road (field, meadow, forest, ...): one list, the names are the interface
    raster.py      bilinear DTM sampling, LayeredRaster, load_terrain()
    tiles.py       a tile of a grid with its neighbours round it
    reach.py       whether a country's servers answer from here, for the providers that name theirs (SourceInfo.hosts)
    borders.py     the borders of the countries and states providers serve (borders.geojson, from Natural Earth)
  sources/<kind>/<provider>.py   one module per data provider, self-registering
    ign.py                       the parts of France IGN's providers serve (mainland, La Réunion): envelope, projection, layer names
    terrain/ign_lidarhd.py       IGN LiDAR HD MNT via Géoplateforme WMS-R
    terrain/wales_lidar.py       Welsh Government LiDAR DTM (1 m, one COG for Wales); canopy/wales_lidar.py: DSM - DTM
    terrain/estonia_maaruum.py   Maa- ja Ruumiamet DTM (1 m, 5 km sheets by download link); canopy/estonia_maaruum.py: nDSM;
                                 pointcloud/estonia_maaruum.py: LAZ per 1 km sheet, downloaded whole (core/laz.py)
    terrain/poland_gugik.py      GUGiK NMT (1 m, WCS), where its servers answer (#550); canopy/poland_gugik.py: NMPT - NMT;
                                 pointcloud/poland_gugik.py: LAZ per map sheet, found in a WFS index
    swisstopo.py                 Switzerland's files from swisstopo's STAC: the newest year of each 1 km tile;
                                 terrain/switzerland_swisstopo.py: swissALTI3D (0.5 m COG); canopy/: surface - terrain;
                                 pointcloud/: swissSURFACE3D, COPC read near the road, else a zipped LAS downloaded whole
    terrain/japan_gsi.py         GSI elevation tiles (Japan): 1 m, 5 m or 10 m, the finest at each place, joined without a step
    terrain/icgc_met.py          ICGC LiDAR terrain model of Catalonia (50 cm, 1 m, 5 m: one COG each)
    terrain/spain_mdt.py         IGN MDT05, the rest of Spain (5 m, a WCS asked for ArcGrid: its GeoTIFF has whole metres)
    cnig.py                      Spain's files the user downloads: what a stage lacks, links to the site's search, their folders
                                 (the project's _cache/terrain/ and lidar/); read by terrain/spain_mdt50.py (50 cm, the 5 m model where no sheet is)
                                 and pointcloud/spain_pnoa.py (LAZ per 1 km tile, a provider per UTM zone)
    pointcloud/icgc_lidar.py     ICGC LiDAR Territorial 2021-2023 (25 pts/m², classified LAZ per 1 km sheet, downloaded whole)
    treeheight/meta_chm.py      Canopy Height Maps v2 (worldwide, estimated): trees where there is no point cloud
    landcover/icgc_mcsc.py       ICGC Cobertes del Sòl 2024 (1 m land cover COG): the kind of tree ([scenery])
    landuse/outlines.py          what the land use providers share: layers, their classes and which lies on top, layers at once
    landuse/wfs.py, gml_wfs.py, ogc_api.py   the servers they are read from: a WFS with JSON, one with GML only, an OGC API
    landuse/france_ign.py        BD TOPO, BD CARTO, farm parcels (RPG), BD Forêt, wetlands (BCAE 2) from IGN's Géoplateforme WFS
    landuse/estonia_etak.py      Estonian Topographic Database (ETAK, WFS): outlines of fields, meadows, forest, yards, wetland
    landuse/spain_siose.py       SIOSE AR land cover (INSPIRE WFS, GML) and the crops declared in SIGPAC (OGC API)
    groundcover/ign_cosia.py     IGN CoSIA: sealed and unsealed ground and buildings, told from the 20 cm photos (WMS-R picture)
    terrain/copernicus_dem.py    Copernicus DEM GLO-30 (30 m, surface model), anywhere: the fallback
    roads/overpass.py            OSM roads via Overpass
    imagery/ign_bdortho.py       IGN BD ORTHO aerial imagery (20 cm) via Géoplateforme WMS-R
    imagery/aerials.py           national aerial imagery from web map tiles, one row per country (AERIALS)
    imagery/sentinel2.py         Copernicus Sentinel-2 true colour (10 m, anywhere), clearest scenes via Earth Search
  process/
    route.py       the stage's line (its route file) for the build, and the reach (the line the data is fetched around)
    route_import.py  import-route: route file -> the stage's route file (line, marks); roads, timing, surfaces in the
                     stage file;
                     analyse_route() computes (RouteAnalysis), report() / stage_text() / write_views() print and
                     write; surfaces from OSM tags when the file has no surface placemark
    draw.py        the app's lines along the OSM roads (Drawer): the legs of a stage being drawn or extended, and those
                   either side of a point dragged. Only the line they make is kept (the stage's route file): opening or
                   building a stage never looks for a way along the roads again
    corridor.py    0.5 m DTM tiles around the route
    shafts.py      the false shafts in the terrain data, filled (end of the terrain and corridor steps)
    junctions.py   junctions along the route: the side roads that leave it, their first 40 m (OSM)
    canopy.py      canopy height tiles along the route (road under trees); from the point cloud where there is no model or its server fails
    pointcloud.py  ground intensity of the LiDAR point cloud along the route (0.5 m tiles)
    surface.py     road surface as an area: grown from the OSM lines over the point cloud (first cut)
    vista.py       25 m DTM ~5 km around the route
    imagery.py     aerial imagery tiles around the route (two tiers, no finer than the source; projected grid, cached JPEG)
    landuse.py     the land use outlines along the route, kept by 4 km squares; a server that is down stops nothing
    groundcover.py  where the ground is sealed, unsealed or built on (0.5 m, 80 m either side), kept by 256 m tiles
    pavements.py   pavements and their lowered kerbs, measured in the point cloud, with:
    bridge_guards.py how high what stands at a bridge's edges is, and whether it is a wall
    bridge_spans.py  the piers and arches under a bridge
    pavement_surface.py  what each is made of, from the ground cover and the aerial photo
    ground_classes.py  the ground's classes (1 m tiles) from those outlines, a field's by the aerial photo
    tree_cover.py  where trees stand close together, from the point cloud files there: for ground the map is not sure of
    centreline.py  LiDAR road centreline, width, crossfall, bridges
  export/
    terrain_mesh.py  road-adaptive, tiled, crack-free terrain mesh
    bridge_gap.py    the open space under a bridge in it: the deck as a slab, the ground below
    bridge_under.py  the piers and arches drawn there
    road_outline.py  the smooth outline of the road found as an area (side roads, widenings), for the terrain mesh
    banks.py         the ground beside the road averaged along it (BankGround), and where the mesh takes rows along a bank
    stage_ir.py      Stage IR (stage.json, collision.glb), sections, start rule
    variants.py      the stage's [[variants]] in the Stage IR: the same road, shorter or read from its other end
    vista.py         distant scenery mesh
    ground_bake.py   ground colour tiles for the IR (render/ground_bake, schema ground_bake/1); dds.py BC1 writer
    land_cover.py    the land cover map for the IR (render/land_cover, schema land_cover/1) from the ground_classes tiles
    ir_objects.py    what the IR's objects are made of, roadside and scenery alike: quaternions, templates and their
                     colliders, the game's meshes (acr_render), boxes for the previews
    rally.py         the rally day by its rules ([rally]): signs, tape, barriers, ambulance, spectators; rally_objects.py
                     its IR objects and the tape's texture; rally_view.py the same for the app's map
    mesh_ground.py   heights on the collision mesh as built, for what is put on it piece by piece (the rally day)
    replay_cameras.py  the replay's cameras beside the road, where they see the car (replay/cameras.json, schema
                     replay_cameras/1), from the Stage IR as written, round those set by hand ([replay]); each variant's own
                     too, round its own ([[variants]] replay)
    facades.py       the building boxes' façade atlas (render/facades.dds, procedural) and their acr_facade
    concrete_blocks.py  the roadside's concrete blocks: their shapes and texture (render/concrete_block.dds, procedural)
    package.py       stage package; images.py menu images; gltf.py minimal glb writer
    stage_pack.py    a location's built stages as one signed file to share (docs/acrmgpack.md); pack_zip.py its ZIP writer
    kml.py           the built stages out to a clean KML (refined centre lines, start, finish, stop) to share
  pipeline.py      ordered build steps with fingerprints (the API for the CLI and a future web UI)
  native_terrain_texturing.py  [native_ground]: the ground in the game's own textures instead of the aerial imagery
                   (the choices of game textures, the stage file's table, Install's -NativeGround for the builder)
  weather.py       the weather in the game: the region whose weather the stages draw from ([location] weather in the
                   project file, auto by the climate; Install's -Weather for the builder)
  builds/          the GUI's builds and views of a built stage: build_job.py (BuildJob: pipeline.build in a
                   background thread, progress, cancel), view_cache.py (Viewer: an image remade only when its step
                   was built again; map overlays), map_views.py (built_view: LiDAR centre line, width, grade,
                   timing, where the start goes; the IR, point cloud, terrain, surface, canopy, land cover, road edges),
                   scene3d.py (the 3D view's scene), rally_draft.py (the rally day in it as it is now, on the last
                   build's ground), ground_look.py (its Ground look's colours and textures), pacenotes.py (the calls for the map, their
                   edits and versions),
                   replay.py (the replay's cameras, placed again at each change by hand),
                   pack_job.py (PackJob: 8 · Install's Export .acrmgpack in a background thread)
  install/         8 · Install: the ACR mod built by builder/ and installed in the game; folders.py (the game, the
                   builder's work folder, ~mods), project.py (a project's stages as the
                   install takes them, for the app and the command line), stage_spec.py (a stage's ACR id, sky, weather, road look, the spec's
                   arguments), needs.py (what the builder needs), status.py (what is installed; out of date when its
                   Stage IR's content is not the one built, or the builder's is not, acr/install/ir-content/; lost when
                   its Stage IR is gone; old_named: built before the AcrMg prefix, taken out before anything is
                   installed again), kept.py (what the menu tables take of the Stage IR a stage was built from,
                   acr/install/ir-kept/: every install makes the tables from all the stages, whatever their projects are
                   now),
                   jobs.py (InstallJob: the builder's scripts one after the other; a failed one says why, from the
                   builder's FAIL lines or its error: failure_reasons),
                   lock.py (one install at a time, of this app or ACRMG Hub),
                   play.py (Test play: the session chosen, its pak made by builder/scripts/play-session.ps1 and linked
                   into ~mods only while the game opens), gamewatch.py (whether the game runs, holds a file open),
                   game_textures.py (the files of the game, for the 3D view and game-files, read from the user's own install by
                   the builder's acr-textures into game-textures/ in the app data folder: nothing of the game in the repo)
  job.py           Job, the background job BuildJob and InstallJob share (state, step, cancel, snapshot)
  session.py       a project (or a route file being imported) turned into stage files (stages, outlines, per-stage preview data, write),
                   shared by the CLI and the GUI; analyses and OSM roads cached per stage
  cli.py           command line
  gui/             desktop GUI (optional extra `gui`): app.py opens a pywebview window on web/index.html,
                   api.py is what the page calls (plain data in and out, errors as {"error": ...}), common.py its part
                   that ACRMG Hub has too (the shared settings, the install job);
                   web/ is plain HTML/CSS/JS with Leaflet, three.js and i18next vendored in web/vendor/ (no build step);
                   its scripts share one global scope, loaded in index.html's order (app.js lists them);
                   handover.py gives a file opened while the app is open to that window (Windows, a named pipe);
                   files.py serves a Stage IR's files to the page's 3D view (127.0.0.1, registered folders only)
                   and the map's national aerial tiles through tile_cache.py (on disk in the app data folder's
                   tiles/, asked again after 90 days, 2 GB at most: the oldest go first)
  preview.py       hillshade preview PNG
  codriver.py      the game's co-driver voice for the app's 3D drive: found in the user's own install, extracted by
                   tools/codriver-voice into codriver/voiceNN/ in the app data folder (nothing of the game in the repo)
scripts/blender_view_package.py   Blender viewer (runs inside Blender)
tools/codriver-voice/   .NET tool (Fmod5Sharp): the pacenote FMOD bank -> .ogg per voice
locations/         the stage template and the stage files' licence (0.2.0 work found here is moved into projects)
examples/          shared projects: route files and stage files (CC BY-SA 4.0), laid out as projects (docs/projects.md)
tests/             offline tests on synthetic data
builder/           IR -> ACR stage mod builder (ACR Extra Stages fork, git subtree; own docs in builder/docs/)
```

## Data kinds and providers

Data is organised by **kind** (terrain, roads, later imagery, vegetation, buildings). Each kind has
interchangeable **providers**, usually one per national open-data service.

To add a provider:
1. Create `sources/<kind>/<id>.py` with a class exposing `info` (`SourceInfo`: id, kind, title, coverage,
   licence, attribution, and for a national service `country` (or a state's `region`, ISO 3166-2), WGS84
   `envelope` and the `crs` it serves; `hosts` where its servers answer only from some countries: it is then
   selected only where they answer, see `core/reach.py`),
   `covers(area)` (cheap, no network; usually `self.info.covers(area)`) and `fetch(area, out_dir)`, then what its
   kind's protocol in `core/registry.py` asks for:
   - terrain and canopy (`GridProvider`): `fetch_bbox(bbox, res, out, crs)`, a float32 grid over a bbox in the
     stage's CRS (corridor, vista and canopy steps). Sources in another CRS or in many files: `core/warp.write_grid`;
     a canopy from a surface and a terrain model: `core/warp.difference`.
   - point cloud (`PointCloudProvider`): `tiles(bbox, cache)` and `read_near(url, pts, band, cache)`, classified
     points (ASPRS, 2 = ground) near the line. COPC: `core/copc.Reader` (its `gap` is the server's request limit).
     `SourceInfo.density` (points/m²) sets the grid it is read into (0.5 m, or 1 m under 8 points/m²).
     `SourceInfo.min_density` is the fewest points/m², measured along the road, the scenery step finds trees and
     buildings in (0: the default 4, set on IGN LiDAR HD; Estonia states 3.0).
   - imagery (`ImageryProvider`): `fetch_jpeg(bbox, px, crs)`; `SourceInfo.res` (m per pixel) keeps it from being
     fetched finer than it is. A national provider may also declare backgrounds for the app's map
     (`SourceInfo.map_layers`, `registry.MapLayer`: name, web map tile URL and its `scheme`, attribution); they are
     listed while the map's centre is inside its border. The one with `sharpest` set is what B shows there, lies
     over Sentinel-2 in "Aerial / satellite", and where it has a tile the app makes no Sentinel-2 tile. The map asks
     the app for its tiles, not the server: each is fetched once and kept (`gui/tile_cache.py`). Imagery
     served as web map tiles needs no module: a row in `sources/imagery/aerials.py` (see
     [data-sources.md](data-sources.md#aerial-imagery)).
   - land use (`LandUseProvider`): `features(bbox, crs)`, the outlines as the source has them, and `classify(feature)`,
     the class of one (`core/land_cover.py`; `FIELD` for arable land: the photo tells green from ripe; `VINEYARD`). Where the
     source's areas overlap, `level(feature)` says which lie on top. A WFS needs the layers and their classes only
     (`sources/landuse/wfs.py`; `gml_wfs.py` and `ogc_api.py` read other servers, [data-sources.md](data-sources.md#adding-a-country)). Not the kind
     `landcover`: that is a raster of codes the scenery step tells a tree's kind by, and a provider added there would
     make every scenery of its country out of date.
2. Call `register(...)` at module level and import the module in `sources/<kind>/__init__.py`.
   Selection tries providers with an envelope (national) before those without (worldwide fallbacks: Copernicus
   DEM, Sentinel-2), each group in import order.
3. A new kind goes into `registry.KINDS` first.

A stage can pin a provider per kind in `[terrain] sources = {terrain = "..."}`; otherwise the first
registered provider that covers the area is used. Nothing outside `sources/` names a provider or a country.
The working CRS of a stage (`core/crs.py`, `stage_crs`) is the official CRS of its location's country
(`NATIONAL_CRS`, e.g. Lambert-93 in France, TM35FIN in Finland), so national data is used as it comes and a
national provider added later serves stages made before it; else the CRS of the terrain provider at its start;
else the UTM zone. A new stage's country, when not given, comes from the providers' areas
(`registry.country_at`). A national provider's area is its envelope and, inside it, its border (`core/borders.py`,
the country's or the state's): it serves a stage whose area is in the envelope and whose centre is in the border.
A country with a provider needs its border: run `scripts/make_borders.py` (a test checks it).
Canopy, point cloud, surface, imagery, land use and ground classes are optional steps: where no provider covers the stage they are skipped
and the steps after them fall back (no canopy: side roads trimmed by sight; no point cloud: the centre line from
the DTM alone; no imagery: no ground bake; no land use: no land cover). Terrain and roads are required.

`manifest.record()` stores which provider produced each layer, with its licence and attribution. Downstream code finds layers through `manifest.layer_path()`,
never through fixed file names.

### Local and own data (planned)

Not everything will come from a public service. Own LiDAR scans (e.g. a vehicle-mounted rig) and other local
files fit the same model:
- A **local provider** reads user-supplied files instead of downloading, e.g. `sources/terrain/local_scan.py`
  that turns a LAZ point cloud into a DTM. Everything downstream (centreline, width, mesh, Stage IR) is unchanged.
- Dense mobile scans may justify a **`pointcloud` kind** (classified points, road-surface detail) next to
  `terrain`, used where present and falling back to the DTM elsewhere, like the 0.5 m corridor today.
- Stage files would point at the files through provider options (e.g. a path under `[terrain]`). That is a
  schema extension to add when the first local provider exists.
- The licence of own data is the owner's choice. The provider states it in `SourceInfo` like any other source,
  so attribution keeps working.

## Stage files

`<project>/<stage>/<stage>.toml`, schema `acrmg/stage` version 1, described in [stage-format.md](stage-format.md);
the stage id is `<project>_<stage>`, and the project file `<project>.acrmg` holds `[location]`
([projects.md](projects.md)). The models in `core/stage.py` are the single source of truth; its
`stage_files()`, `stage_path()` and `stage_file_for()` are the only places that know the layout. Start from a route
file with `import-route --all <file>` ([route-import.md](route-import.md)) or from `locations/_template.toml`
(`new <id>`).

| Section | Contents |
|---|---|
| `[location]` | menu location (ACR `DT_TracksLocations`): id, name, country, optional surface category, optional weather region |
| `[stage]` | menu name (no event trademarks), internal title |
| `[event]`, `[source]` | the real event; where the route came from |
| `[route]` | road refs, published timed length, surface at the line start, `[[route.surfaces]]` changes (the line itself is in the stage's route file) |
| `[timing]` | start, the splits (none, or two or more), finish, stop (ACR `RaceSector0..N` and the stop zone), as points |
| `[junctions]` | side roads from the route file's `sideRoads` folder |
| `[terrain]` | CRS, base resolution, margin, provider pins |
| `[export.package]` | optional (the Blender viewer's stage package): package id, fallback road width |
| `[export.stage_ir]` | IR id, surface-code overrides, `[[variants]]` (e.g. full and host-fit) |

Points (timing, surface changes) are coordinates, placed on the centreline at build time (`core/placement.py`).
Surfaces use ACR's material names. Unknown keys and leftover `TODO` values are rejected. Bump the schema version for
breaking changes. The deprecated `acr-map-generator/stage` files are refused with a conversion hint.

## Pipeline

`pipeline.py` runs these steps in order:

| Step | Depends on | Output |
|---|---|---|
| terrain | – | base DTM for the stage area, its false shafts filled |
| roads | – | OSM roads for the stage area |
| route | – | the stage's line from its route file (`route/guide.geojson`): the road the build follows |
| reach | – | the line the data is fetched around (`reach/reach.geojson`): the line when it was last fetched, kept while the line stays within 10 m of it, so refining the line downloads nothing again |
| side_candidates | roads, reach | side roads that may be kept: the route file's sideRoads folder, else OSM's to 200 m, cut at forks; paths off |
| canopy | reach, side_candidates | canopy height tiles within 25 m of the route (IGN LiDAR HD MNH, 1 m; made from the point cloud where no canopy model covers the stage) and 25 m around the side roads |
| junctions | terrain, reach, side_candidates, canopy | the side roads kept: the route file's as drawn; OSM's from 40 m on cut where they go into the woods (canopy) or out of sight of the junction (terrain) |
| corridor | reach, junctions | 0.5 m DTM tiles within 60 m of the route and 25 m around the side roads; the false shafts in them and in the base DTM filled |
| pointcloud | reach, canopy, junctions | ground intensity within 20 m of the route and the kept side roads (IGN LiDAR HD COPC, only the chunks near the road, 1 request/s, cached; the centre line uses it where the road is open); with `[scenery]` on, the whole files the scenery step will read (out to `max_distance_m`, or `far_trees_m` where the trees go on past it) are downloaded here too (a prefetch: not in the step's fingerprint, so a change to those distances alone downloads at the next build), so a build downloads nothing |
| surface | terrain, route, junctions, corridor, pointcloud | road surface as an area (0.5 m mask tiles): grown from the route and side roads over the ground intensity, where the ground is level with the road; a band along the line where there are few ground points, or where the ground 8-16 m off is as bright as the road too (gravel between fields) |
| vista | reach | 25 m DTM ~5 km around the route |
| imagery | reach | aerial imagery around the route |
| landuse | reach | outlines of fields, meadows, forest, yards and wetland around the route (France: BD TOPO, RPG; Estonia: ETAK; Spain: SIOSE AR, SIGPAC), by squares of 4 km (Spain 1 km); a server that fails leaves a warning and the squares not there, asked for again by the next Fetch (a build leaves them) |
| groundcover | reach | where the ground within 80 m of the route is sealed, unsealed or built on, a class per 0.5 m cell (France: IGN CoSIA), by tiles of 256 m; a server that fails leaves a warning and the tiles not there, as the land use |
| ground_classes | reach, landuse, imagery, groundcover, pointcloud | a class per 1 m cell within 280 m of the route (256 m tiles); a field's is told by the aerial photo, a wood where the map is not sure (Spain) by the point cloud files there, a town's sealed and unsealed ground by the ground cover. The app's map shows it, the Stage IR holds it (`render/land_cover`) |
| centreline | terrain, route, corridor, canopy, pointcloud | the line every 2 m with heights, width, crossfall, bridges from LiDAR; the LiDAR search as a suggestion |
| pavements | terrain, corridor, centreline, junctions, groundcover, imagery, canopy | the pavements on each side of the road and where their kerbs are lowered, what stands at the edges of its bridges and what carries them, measured in the point cloud (`build/pavements/`); where they go is the stage file's (`[roadside]` runs), placed from these by Terrain |
| scenery | centreline, pointcloud, junctions | trees and buildings within `[scenery] max_distance_m` of the road from a classified point cloud (only with `[scenery]` enabled and a point cloud provider): tree tops, heights, crowns and kinds (land cover), building footprints, grass, shrub and stone samples and bare-rock masks (`cover.json`, `rock_*.npz`); `build/scenery/` |
| package | terrain, corridor, centreline | stage package |
| tree_heights | terrain, corridor, centreline, junctions | in place of `scenery` where no point cloud covers the stage: trees only, from the country's measured canopy height, else the worldwide estimated one (`process/tree_heights.py`); the same files in `scenery/` |
| stage_ir | terrain, corridor, vista, imagery, ground_classes, centreline, surface, junctions, pavements, scenery or tree_heights | Stage IR, one folder per variant (the ground bake's encoded tiles kept in `build/ground_bake/`, encoded again only when their image or the encoder changes) |
| replay_cameras | stage_ir | the replay's cameras of each Stage IR, in its folder (`replay/cameras.json`): where they stand and hand over, and how much of the road they see the car on. Its parameters are the stage file's `[replay]` and each variant's own `replay`, so a camera moved by hand makes this step and the stage's install out of date, not the Stage IR |

Each step's **fingerprint** hashes its parameters (stage-file sections and module constants), the fingerprints
of its dependencies, and, for processing steps, the source of the modules that compute it. A step is skipped
when its fingerprint and outputs are unchanged. Download steps leave the code out, so code edits never trigger
re-downloads; the corridor step lists only what it does to the tiles once here (`shafts.py`), and keeps those fetched. Fingerprints live in `manifest.json` under `steps`.

API: `pipeline.build(stage_id, targets=None, force=False, on_event=callback)`, `pipeline.status(stage_id)`.
Results are plain dicts and progress is reported through `on_event`, so a web front end can call the same functions.
Within a step, the app's bar follows the counters the step prints: a line that ends in `3/8`, or `(3/8): 1,200 points`
(`PROGRESS` in `builds/build_job.py`).

A new processing step goes into `pipeline.STEPS` with its params, deps and code files, otherwise fingerprints go stale.
`tests/test_pipeline_code.py` follows each listed module's imports inside the package and fails on one the list
leaves out. Modules that only keep files, hold the stage file's model (its values reach a step through its params)
or register the data sources are left out on purpose; they are listed in the test with the reason. A step's params
hold the stage-file values it reads: a value read but not hashed leaves its output stale when it changes.

## Conventions

- **Shipped geometry comes from LiDAR, not OSM.** OSM-derived layers are flagged `osm_derived: true` in the
  manifest (e.g. `route`) and must not end up in exports. OSM attributes (e.g. surface tags) are suggestions only.
- **Structure first.** New open data goes in as a provider of a data kind, never as a one-off fetch script.
- **Licences.** Code is MIT OR Apache-2.0, stage files CC BY-SA 4.0 ([licensing.md](licensing.md)).
  Every provider must allow commercial use of derived content and states its terms in `SourceInfo`.
  IGN: Etalab 2.0 (attribute IGN). OSM: ODbL (attribute OpenStreetMap contributors).
- **Privacy.** HTTP clients send a generic `User-Agent: acr-map-generator/0.1`. No personal data in requests, except to
  ACRMG Hub when the user has an account there (`core/account.py`).
- **Units and frames.** Metres throughout. Working CRS for France/Corsica: EPSG:2154 (Lambert-93).
  Stage frame: X east, Y south, Z up (UE's left-handed frame). Stage IR / glTF: x east, y up, z south.
- **Python** via `uv` (3.12). On Windows the system `python` is the Store stub, so don't use it.
- **Git.** No AI attribution trailers (`Co-Authored-By`) in commits or PR descriptions.
- **`builder/` is a subtree.** Never mix `builder/` changes and other changes in one commit, so builder fixes can be
  split out (`git subtree split --prefix=builder`) and sent upstream as PRs from the fork
  [icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages). Merge PRs that touch `builder/` with a
  merge commit (no squash or rebase). Upstream changes:
  `git subtree pull --prefix=builder https://github.com/cherrymcgerry/acr-extrastages main`.
- **The builder's checks** run on GitHub when a change touches `builder/` (`.github/workflows/builder.yml`): its tools are
  built and tested, without the game. No stage is built there.
- **Changing the builder (since 2026-12).** At first `builder/` was kept as close to upstream as possible, so that
  upstream updates would come in cleanly. Upstream has had no commits since 2026-10-24, and the builder here is the one
  that works with ACR 0.7.0 (#72, #83), so it is now changed here where the app needs it (pacenote words #88; each road
  surface drawn with its own material, `RoadLooks.cs`). To keep upstream reachable:
  - new work goes in new files where it can (as `GameMesh.cs`), with one or two calls from the existing ones;
  - each change to upstream's code or config is marked `fork extension`, with what it is for;
  - a new feature is switched on by the spec or the config: without it the builder does what upstream's does, so the
    DR2 stages build as before;
  - `builder/` commits stay on their own (above), so a fix can still go upstream.

  Before an upstream pull, look for the `fork extension` marks in the files it changes.
