# Roadmap

ACR Map Generator turns open geodata (LiDAR, OpenStreetMap, aerial imagery) into Assetto Corsa Rally stages. The
plan is one desktop app that takes a stage from a route drawn on a map to the game, in five steps:

```
(1) Route ── (2) Build ── (3) Pacenotes ── (4) Menu ── (5) Install
```

Each step also has a command-line form, so stages can be made and rebuilt without the app.

## Done

- **Data pipeline.** IGN LiDAR HD terrain, OSM roads and IGN aerial imagery as pluggable providers per data kind, a
  provenance manifest, a fingerprinted `build` that only reruns what changed (`status`, `list`).
- **Road from LiDAR.** OSM is only a search guide: the road bed is found in DTM cross-sections (Viterbi), with its
  width, crossfall and bridges; a road-adaptive, crack-free terrain mesh around it.
- **Stage IR** for the builder: sections and variants, start rule, timing, surfaces, distant scenery, ground colour
  from aerial imagery, pacenotes calibrated on the stock tarmac stages.
- **Builder in the repository** (`builder/`, a fork of ACR Extra Stages): builds a Stage IR into an ACR mod with its
  own menu entry, installed next to other stage mods.
- **In game.** Tour de Corse 1998 SS8 (10.6 km section) built and driven start to finish (2026-11-15).
- **Stage file format** `acrmg/stage` v1, modelled on the game's tables ([stage-format.md](stage-format.md)).
- **Route files** (KML, KMZ, GPX, GeoJSON): one file is a location, one folder a stage; placemarks for start,
  splits, finish, stop and surface changes; `import-route --all` ([route-import.md](route-import.md)).
- **Surfaces** from the game's own physical materials (wiki: Surfaces). Without surface placemarks they will come
  from OSM's tags (PR #14).

## Now: the app

| Step | What it does | State |
|---|---|---|
| **1. Route** | Open a route file or draw stages on the map (clicks joined along the roads), set start / splits / finish / stop and surfaces, match to OSM, check, save the KML and write the stage files. Location name, description and author live in the KML. | done on the `feature/gui` branch |
| **2. Build** | Run the build per stage with progress; show the LiDAR centre line on the map with the road width, slope, low-confidence stretches and where the start really goes; elevation profile. | next |
| **3. Pacenotes** | The co-driver's calls from the LiDAR centre line on the map: change a corner's grade, add calls only a person knows (caution, jump, over crest), surface calls from the surface changes. Kept in the stage file. | planned |
| **4. Menu** | Location logo and tile, stage artwork, descriptions and credits ([menu-images.md](menu-images.md)). | planned |
| **5. Install** | Build the mod with the builder, install it, show what is installed. | planned |

Then: a Windows download (zip) on GitHub Releases, so the app runs without installing Python.

## Next

- **More stages from the same roads:** reverse variants (the same road driven the other way) and stage families
  (stages sharing roads, terrain fetched once).
- **Road realism:** side-road stubs at junctions, verge material from aerial imagery and land cover (grass beside
  tarmac, gravel at tracks and lay-bys), track limits from the measured road edges, bridge decks and railings.
- **Visual detail:** trees from the canopy height model (the biggest gap), imagery on the distant scenery, buildings
  in villages.
- **Sharing:** `release <id>`, a versioned zip per stage (Stage IR, stage file, attribution, licence).
- **Stage quality report** per build: length and elevation against the reference, width, low-confidence stretches,
  bridges, map thumbnails.

## Later

- **More countries**, in this order: Spain / Catalunya, Wales, Finland, Estonia (see
  [data-sources.md](data-sources.md)), and a global fallback (Copernicus GLO-30) marked as lower quality.
- **Own LiDAR capture** for places without open data, as local data providers
  ([architecture.md](architecture.md#local-and-own-data-planned)).
- **A shared catalogue** of stages.
