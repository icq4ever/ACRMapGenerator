# Architecture

How the code is organised, how a stage is built, and the rules for extending it.
For the methods themselves (centreline, width, mesh, ...) see [how-it-works.md](how-it-works.md).

## Scope

```
open data (LiDAR, OSM, ...) ──► generator (src/) ──► Stage IR ──► builder (builder/) ──► ACR stage mod
```

- **Generator (`src/`, Python):** fetching open geodata, extracting the road and its profile, building physics
  ground and scenery, writing Stage IR (and the stage package for previews). It never touches game files.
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
    trace.py       route files (GPX / KML / KMZ / GeoJSON): stage lines and placemark names (import-route)
    route_store.py a project's route: one <stage>/<stage>.route.geojson per stage, read as a route file
    placement.py   timing and surface points on a centreline (metres along it), with checks
    registry.py    data kinds, Provider protocol and each kind's (GridProvider, PointCloudProvider, ImageryProvider),
                   provider selection
    copc.py        reading COPC point clouds over HTTP near a line (any provider that serves COPC.LAZ)
    warp.py        grids from rasters in any CRS (write_grid), canopy as surface minus terrain (difference)
    manifest.py    <stage>/build/manifest.json: layers, licences, attribution, step fingerprints
    raster.py      bilinear DTM sampling, LayeredRaster, load_terrain()
  sources/<kind>/<provider>.py   one module per data provider, self-registering
    terrain/ign_lidarhd.py       IGN LiDAR HD MNT via Géoplateforme WMS-R
    terrain/wales_lidar.py       Welsh Government LiDAR DTM (1 m, one COG for Wales); canopy/wales_lidar.py: DSM - DTM
    terrain/copernicus_dem.py    Copernicus DEM GLO-30 (30 m, surface model), anywhere: the fallback
    roads/overpass.py            OSM roads via Overpass
    imagery/ign_bdortho.py       IGN BD ORTHO aerial imagery (20 cm) via Géoplateforme WMS-R
    imagery/sentinel2.py         Copernicus Sentinel-2 true colour (10 m, anywhere), clearest scenes via Earth Search
  process/
    route.py       the stage's line (its route file) for the build, and the reach (the line the data is fetched around)
    route_import.py  import-route: route file -> the stage's route file (line, marks); roads, timing, surfaces in the
                     stage file;
                     analyse_route() computes (RouteAnalysis), report() / stage_text() / write_views() print and
                     write; surfaces from OSM tags when the file has no surface placemark
    corridor.py    0.5 m DTM tiles around the route
    junctions.py   junctions along the route: the side roads that leave it, their first 40 m (OSM)
    canopy.py      canopy height tiles along the route (road under trees)
    pointcloud.py  ground intensity of the LiDAR point cloud along the route (0.5 m tiles)
    surface.py     road surface as an area: grown from the OSM lines over the point cloud (first cut)
    vista.py       25 m DTM ~5 km around the route
    imagery.py     aerial imagery tiles around the route (two tiers, no finer than the source; projected grid, cached JPEG)
    centreline.py  LiDAR road centreline, width, crossfall, bridges
  export/
    terrain_mesh.py  road-adaptive, tiled, crack-free terrain mesh
    stage_ir.py      Stage IR (stage.json, collision.glb), sections, start rule
    vista.py         distant scenery mesh
    ground_bake.py   ground colour tiles for the IR (render/ground_bake, schema ground_bake/1); dds.py BC1 writer
    package.py       stage package; images.py menu images; gltf.py minimal glb writer
    kml.py           the built stages out to a clean KML (refined centre lines, start, finish, stop) to share
  pipeline.py      ordered build steps with fingerprints (the API for the CLI and a future web UI)
  builds.py        the GUI's builds: BuildJob (pipeline.build in a background thread, progress, cancel) and
                   built_view (LiDAR centre line, width, grade, timing, where the start goes)
  session.py       a project (or a route file being imported) turned into stage files (stages, outlines, per-stage preview data, write),
                   shared by the CLI and the GUI; analyses and OSM roads cached per stage
  cli.py           command line
  gui/             desktop GUI (optional extra `gui`): app.py opens a pywebview window on web/index.html,
                   api.py is what the page calls (plain data in and out, errors as {"error": ...});
                   web/ is plain HTML/CSS/JS with Leaflet and three.js vendored in web/vendor/ (no build step);
                   files.py serves a Stage IR's files to the page's 3D view (127.0.0.1, registered folders only)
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
   licence, attribution, and for a national service `country`, WGS84 `envelope` and the `crs` it serves),
   `covers(area)` (cheap, no network; usually `self.info.covers(area)`) and `fetch(area, out_dir)`, then what its
   kind's protocol in `core/registry.py` asks for:
   - terrain and canopy (`GridProvider`): `fetch_bbox(bbox, res, out, crs)`, a float32 grid over a bbox in the
     stage's CRS (corridor, vista and canopy steps). Sources in another CRS or in many files: `core/warp.write_grid`;
     a canopy from a surface and a terrain model: `core/warp.difference`.
   - point cloud (`PointCloudProvider`): `tiles(bbox, cache)` and `read_near(url, pts, band, cache)`, classified
     points (ASPRS, 2 = ground) near the line. COPC: `core/copc.Reader` (its `gap` is the server's request limit).
     `SourceInfo.density` (points/m²) sets the grid it is read into (0.5 m, or 1 m under 8 points/m²).
   - imagery (`ImageryProvider`): `fetch_jpeg(bbox, px, crs)`; `SourceInfo.res` (m per pixel) keeps it from being
     fetched finer than it is. A national provider may also declare backgrounds for the app's map
     (`SourceInfo.map_layers`, `registry.MapLayer`: name, web map tile URL, attribution); they are listed while the
     map is over its envelope. The one with `sharpest` set is what B shows there, lies over Sentinel-2 in
     "Aerial / satellite", and where it has a tile the app makes no Sentinel-2 tile.
2. Call `register(...)` at module level and import the module in `sources/<kind>/__init__.py`.
   Selection tries providers with an envelope (national) before those without (worldwide fallbacks: Copernicus
   DEM, Sentinel-2), each group in import order.
3. A new kind goes into `registry.KINDS` first.

A stage can pin a provider per kind in `[terrain] sources = {terrain = "..."}`; otherwise the first
registered provider that covers the area is used. Nothing outside `sources/` names a provider or a country.
The working CRS of a stage (`core/crs.py`, `stage_crs`) is the official CRS of its location's country
(`NATIONAL_CRS`, e.g. Lambert-93 in France, TM35FIN in Finland), so national data is used as it comes and a
national provider added later serves stages made before it; else the CRS of the terrain provider at its start;
else the UTM zone. A new stage's country, when not given, comes from the providers' envelopes
(`registry.country_at`).
Canopy, point cloud, surface and imagery are optional steps: where no provider covers the stage they are skipped
and the steps after them fall back (no canopy: side roads trimmed by sight; no point cloud: the centre line from
the DTM alone; no imagery: no ground bake). Terrain and roads are required.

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
| `[location]` | menu location (ACR `DT_TracksLocations`): id, name, country, optional surface category |
| `[stage]` | menu name (no event trademarks), internal title |
| `[event]`, `[source]` | the real event; where the route came from |
| `[route]` | road refs, published timed length, surface at the line start, `[[route.surfaces]]` changes (the line itself is in the stage's route file) |
| `[timing]` | start, two splits, finish, stop (ACR `RaceSector0..3` and the stop zone), as points |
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
| terrain | – | base DTM for the stage area |
| roads | – | OSM roads for the stage area |
| route | – | the stage's line from its route file (`route/guide.geojson`): the road the build follows |
| reach | – | the line the data is fetched around (`reach/reach.geojson`): the line when it was last fetched, kept while the line stays within 10 m of it, so refining the line downloads nothing again |
| side_candidates | roads, reach | side roads that may be kept: the route file's sideRoads folder, else OSM's to 200 m, cut at forks; paths off |
| canopy | reach, side_candidates | canopy height tiles within 25 m of the route (IGN LiDAR HD MNH, 1 m) and 25 m around the side roads |
| junctions | terrain, reach, side_candidates, canopy | the side roads kept: the route file's as drawn; OSM's from 40 m on cut where they go into the woods (canopy) or out of sight of the junction (terrain) |
| corridor | reach, junctions | 0.5 m DTM tiles within 60 m of the route and 25 m around the side roads |
| pointcloud | reach, canopy, junctions | ground intensity within 20 m of the route and the kept side roads (IGN LiDAR HD COPC, only the chunks near the road, 1 request/s, cached; the centre line uses it where the road is open) |
| surface | route, junctions, pointcloud | road surface as an area (0.5 m mask tiles): grown from the route and side roads over the ground intensity; a band along the line where there are few ground points |
| vista | reach | 25 m DTM ~5 km around the route |
| imagery | reach | aerial imagery around the route |
| centreline | terrain, route, corridor, canopy, pointcloud | the line every 2 m with heights, width, crossfall, bridges from LiDAR; the LiDAR search as a suggestion |
| package | terrain, corridor, centreline | stage package |
| stage_ir | terrain, corridor, vista, imagery, centreline, surface | Stage IR, one folder per variant |

Each step's **fingerprint** hashes its parameters (stage-file sections and module constants), the fingerprints
of its dependencies, and, for processing steps, the source of the modules that compute it. A step is skipped
when its fingerprint and outputs are unchanged. Download steps leave the code out, so code edits never trigger
re-downloads. Fingerprints live in `manifest.json` under `steps`.

API: `pipeline.build(stage_id, targets=None, force=False, on_event=callback)`, `pipeline.status(stage_id)`.
Results are plain dicts and progress is reported through `on_event`, so a web front end can call the same functions.

A new processing step goes into `pipeline.STEPS` with its params, deps and code files, otherwise fingerprints go stale.

## Conventions

- **Shipped geometry comes from LiDAR, not OSM.** OSM-derived layers are flagged `osm_derived: true` in the
  manifest (e.g. `route`) and must not end up in exports. OSM attributes (e.g. surface tags) are suggestions only.
- **Structure first.** New open data goes in as a provider of a data kind, never as a one-off fetch script.
- **Licences.** Code is MIT OR Apache-2.0, stage files CC BY-SA 4.0 ([licensing.md](licensing.md)).
  Every provider must allow commercial use of derived content and states its terms in `SourceInfo`.
  IGN: Etalab 2.0 (attribute IGN). OSM: ODbL (attribute OpenStreetMap contributors).
- **Privacy.** HTTP clients send a generic `User-Agent: acr-map-generator/0.1`. No personal data in requests.
- **Units and frames.** Metres throughout. Working CRS for France/Corsica: EPSG:2154 (Lambert-93).
  Stage frame: X east, Y south, Z up (UE's left-handed frame). Stage IR / glTF: x east, y up, z south.
- **Python** via `uv` (3.12). On Windows the system `python` is the Store stub, so don't use it.
- **Git.** No AI attribution trailers (`Co-Authored-By`) in commits or PR descriptions.
- **`builder/` is a subtree.** Never mix `builder/` changes and other changes in one commit, so builder fixes can be
  split out (`git subtree split --prefix=builder`) and sent upstream as PRs from the fork
  [icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages). Merge PRs that touch `builder/` with a
  merge commit (no squash or rebase). Upstream changes:
  `git subtree pull --prefix=builder https://github.com/cherrymcgerry/acr-extrastages main`.
