# Roadmap

ACR Map Generator turns open geodata (LiDAR, OpenStreetMap, aerial imagery) into Assetto Corsa Rally stages. The
plan is one desktop app that takes a stage from a route drawn on a map to the game, in eight steps:

```
(1) Route ── (2) Terrain ── (3) Props ── (4) Pacenotes ── (5) Cameras ── (6) Menu ── (7) Build ── (8) Install
```

Each step also has a command-line form, so stages can be made and rebuilt without the app.

## Done

- **Data pipeline.** IGN LiDAR HD terrain, OSM roads and IGN aerial imagery as pluggable providers per data kind, a
  provenance manifest, a fingerprinted `build` that only reruns what changed (`status`, `list`).
- **Road from LiDAR.** The stage's line is the road (drawn along OSM, refined by hand); its width, crossfall, height
  and bridges are measured on the LiDAR terrain, whose own road-bed search (Viterbi over DTM cross-sections) is a
  suggestion to refine by; a road-adaptive, crack-free terrain mesh around it.
- **Stage IR** for the builder: sections and variants, start rule, timing, surfaces, distant scenery, ground colour
  from aerial imagery, pacenotes calibrated on the stock tarmac stages.
- **Builder in the repository** (`builder/`, a fork of ACR Extra Stages): builds a Stage IR into an ACR mod with its
  own menu entry, installed next to other stage mods.
- **In game.** Tour de Corse 1998 SS8 (10.6 km section) built and driven start to finish (2026-11-15).
- **Stage file format** `acrmg/stage` v1, modelled on the game's tables ([stage-format.md](stage-format.md)).
- **Route files** (KML, KMZ, GPX, GeoJSON): one file is a location, one folder a stage; placemarks for start,
  splits, finish, stop and surface changes; `import-route --all` ([route-import.md](route-import.md)).
- **Surfaces** from the game's own physical materials (wiki: Surfaces); without surface placemarks they come from
  OSM's tags.
- **Countries besides France** (0.6.0): Wales, Estonia and Catalonia with their own terrain (and canopy and point
  cloud where published), and anywhere else Copernicus GLO-30 terrain and Sentinel-2 imagery as lower-quality
  fallbacks ([data-sources.md](data-sources.md)).
- **Scenery** from the classified point cloud: trees and buildings placed where the LiDAR has them.

## Now: the app

| Step | What it does | State |
|---|---|---|
| **1. Route** | Draw stages on the map (clicks joined along the roads) or make a project from a route file; start / splits / finish / stop, surfaces and side roads; Fetch the data around each line and refine the line over LiDAR and aerial imagery; save the project (each stage's route file). | done (0.4.0) |
| **2. Terrain** | Per stage the road's surfaces and their look in the game per stretch, painted lines, the ground's look, and the ditches, walls and rockfaces beside the road: placed by rules on the LiDAR terrain (Place by terrain), then moved, added or removed on the map (over the map, the terrain shaded, the canopy, the point cloud or the last build); trees and buildings. | done (0.6.0, its tools on the map in 0.7.0) |
| **3. Props** | What stands along the road: guardrails and parapets, placed by terrain or by hand as in Terrain. Rally-day props (junction arrows, bales, corner cutting) to come. | along the road: done; rally day: planned |
| **4. Pacenotes** | The co-driver's calls computed from the fetched centre line, on the map: change, add or remove calls, words only a person knows (caution, jump, over crest), surface calls; versions kept under a name; drive the stage top-down or in 3D with the calls (3D builds the Stage IR first when needed). | done |
| **5. Cameras** | The replay's TV cameras on the map, each with the road it films and where the car is out of its sight: move one, put it on the other side or at another height, lock it, turn it off, and the others are placed again round it; play the stage on the map or through the camera in use (`[replay]` in the stage file). | done (0.10.0) |
| **6. Menu** | Location logo and tile, stage artwork, descriptions and credits ([menu-images.md](menu-images.md)). The build already makes the menu images; no app step yet. | planned |
| **7. Build** | The Stage IR per stage with progress; surface and Stage IR on the map, a 3D view. | done |
| **8. Install** | Build the mod with the builder and install it (per stage or all, uninstall, check: on each stage's row); what the builder needs, with the mappings and the host level made from the app; per stage installed / out of date; listed in the menu under the project's name, with the sun of the stage's own place. | done |

Around the steps (0.7.0): a project bar with one Save for every step (each step's changes wait in a draft until
then), the elevation under the map in every step, and the log in a panel at the bottom.

Then: a Windows installer on GitHub Releases, so the app runs without installing Python (built by CI for each
release; #98: the builder's tools prebuilt in it).

## Next

- **More stages from the same roads:** stage families (stages sharing roads, terrain fetched once); for a stage's variants
  (shorter, the other direction), rally signs placed for each.
- **Road realism:** side-road stubs at junctions, verge material from aerial imagery and land cover (grass beside
  tarmac, gravel at tracks and lay-bys), track limits from the measured road edges, bridge decks and railings.
- **Visual detail:** trees where there is no point cloud (from the canopy height model), the game's own ground
  textures instead of the aerial photo (#113), building façades (#111), imagery on the distant scenery.
- **Sharing:** `release <id>`, a versioned zip per stage (Stage IR, stage file, attribution, licence).
- **Stage quality report** per build: length and elevation against the reference, width, low-confidence stretches,
  bridges, map thumbnails.

## Later

- **More countries** with their own data, Finland next (see [data-sources.md](data-sources.md) and #38); the
  fallbacks (Copernicus GLO-30, Sentinel-2) already cover the rest, at lower quality.
- **Own LiDAR capture** for places without open data, as local data providers
  ([architecture.md](architecture.md#local-and-own-data-planned)).
- **A shared catalogue** of stages.
- **The app's stack.** For now the app is Python with a web UI loosely put on top (pywebview), chosen to develop
  quickly. It needs reworking later: a cleaner UI (a component framework, one map engine for 2D and 3D), and the
  heavy steps (point cloud, centre line, meshes) in Rust, possibly the whole app in the end (Tauri, keeping the web
  UI).
