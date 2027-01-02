# Projects

A project is one location (a menu entry in the game) and its stages, in one folder. Everything you make for it, and
everything the app fetches and builds from it, is in that folder.

## The idea

- **A location** is a place in the game's menu ("La Fauge", France). **A project is one location**: one folder, one
  project file, any number of stages.
- **A stage** is one special stage of it (SS1, SS2, ...): a code, a place (its menu name, "Maurines") and **one
  line**. The line is the road, in the stage's route file: drawn on the map along OSM roads, or imported from a route
  file (KML, KMZ, GPX, GeoJSON), then refined by hand. The build follows it as it is. Start, splits, finish, stop,
  surface changes and side roads are placed along it.
- **The data is fetched around the line**: terrain (LiDAR), OSM roads, canopy height, point cloud, aerial imagery,
  each kept in the stage's `build/` folder. A line moved later only downloads again where it moved more than 10 m.
- **The steps** follow the work, each from what the one before made:

```
                      you                                  the app
 1 Route      draw the line, its marks ───── Fetch ───► data around the line, centre line measured on it
 2 Terrain    surfaces and their look,  ◄──────────────  roadside, trees and buildings found in the data
              roadside runs
 3 Props      move, add, remove props   ◄──────────────  guardrails, rally-day signs, tape, spectators placed by rules
 4 Pacenotes  change, add, remove calls ◄──────────────  calls computed from the centre line
 5 Cameras    move, lock, turn off      ◄──────────────  replay cameras placed where they see the car
 6 Build                                     ─────────► Stage IR: ground, scenery, road, gates, calls, cameras, menu
 7 Menu       logo, rally plates        ◄──────────────  what the game's menu will show, from the Stage IRs
 8 Install                                   ─────────► the builder makes the ACR mod from the Stage IR
```

- **What is yours** is small (the route files, the stage files, your pacenote changes, images): keep it, share it.
  **What the app makes** is large and can always be made again: the data fetched (a cache) and the Stage IRs (the
  results).

## The work folder

The app keeps your things in the work folder: by default `ACR Map Generator` in your user folder on Windows
(`%USERPROFILE%\ACR Map Generator`, outside the folders OneDrive syncs by default) and in `Documents` on Linux and
macOS. Projects are kept in its `Projects` folder (the projects folder); it will also hold data shared by all
projects. The app's **Settings** shows the work folder and changes it; **Open** starts in the projects folder.
When the old work folder has projects, the app asks whether to **move** them to the new one's `Projects` or **copy**
them (all of each project, builds included); nothing is changed when that fails half-way. The command line reads the
same setting.

Its `.keys` folder holds your author's key, which signs the stage packs you export ([acrmgpack.md](acrmgpack.md)). It
is never part of a project or a pack. **Never share this folder or a backup of the key with anyone**: whoever has the
key can publish packs as you. It goes along when Settings changes the work folder; a new one that has a key of
its own keeps that. Give the key a password when others can read the folder (a shared PC, a synced folder).

The login to ACRMG Hub (Settings) is not in the work folder: it is in the app data folder, on Windows encrypted for your
Windows user, and goes along with nothing.

The **builder work folder** (Settings) is another one: where Install builds the stages. When it is changed, the stages in
the game are taken into the new one too (hard links, so they take no more room), and the old one stays as it is. An
install stops when a stage is in the game and the folder has no whole build of it: it would take that stage out. Its path
cannot have `,` `;` `[` or `]` in it: the builder's scripts do not read them.

A project opened from another folder works where it is, and the app remembers it.

**From 0.5.0:** projects used to go in the work folder itself, and Settings chose that folder (the projects folder).
A folder chosen before is now the work folder. Projects still at its top are listed as before, and the app asks once,
when it opens, whether to move them into its `Projects`.

## Layout

```
ACR Map Generator/              the work folder
  .keys/                        your author's key: author.pem, and author.pub, its public half
  Projects/                     the projects folder
    la_fauge/                     a project (folder name = location id)
      la_fauge.acrmg                the project file: [location] id, menu name, country; [author]; [install]; app_version
      logo.png, tile.png            the location's menu images (optional, docs/menu-images.md)
      .manifest.json                what was downloaded for the project, from where and when (hidden)
      _cache/                       what the stages share and the app can make again (a cache)
        lidar/                        the LiDAR point cloud files its stages downloaded, and near/ (the points kept by the road)
        draw/                         roads for drawing on the map
        terrain/                      terrain files you downloaded by hand (Spain, data-sources.md; its LiDAR goes in lidar/)
      ss1/                          a stage: stage id la_fauge_ss1
        ss1.route.geojson             its route: the line, its marks, its side roads, the road's edges drawn (see below)
        ss1.toml                      the stage file: timing, surfaces, side roads, settings (docs/stage-format.md)
        ss1.art.png                   its menu art (optional)
        ss1.pacenotes.json            its pacenotes changed by hand
        build/                        the cache: what Fetch and Build download and compute
          manifest.json                 each step's fingerprint, licences and attribution (what is out of date)
          terrain/ terrain_fine/        LiDAR terrain: the stage area, and 0.5 m along the line ("corridor")
          terrain_vista/                25 m terrain ~5 km around (the distant scenery)
          roads/ route/ reach/          OSM roads; the line as the build reads it; the line the data was fetched around
          side_candidates/ junctions/   side roads: those that may be kept, those kept
          canopy/ pointcloud/ imagery/  canopy height, LiDAR ground intensity (read from the project's _cache/lidar/), aerial imagery
          landuse/ ground_classes/      the land use outlines (where the country's map is read: France, Estonia, Spain); the ground's classes
          centreline/                   the centre line measured on the data: width, profile, the LiDAR suggestion
          scenery/                      the trees and buildings found in the point cloud, or the trees from a map of heights ([scenery] on)
          surface/ package/             Build: the road surface as an area; the stage package (optional)
          viewer/ import/               pictures for the app's map, what the 3D view reads of a build
        stage_ir/<IR id>/             the results: the Stage IR the builder reads (docs/stage-ir.md), with its CREDITS.md
      ss2/
      ...
```

`terrain/` to `scenery/` are what **Fetch** makes; `surface/`, `package/` and `stage_ir/` what **Build** makes.
The tile folders keep what was fetched around an earlier line too (shown on the map, not used by the build).

Outside the projects, the app data folder (`%LOCALAPPDATA%\ACRMapGenerator` on Windows) has the settings, the
co-driver's voices (`codriver/`) and the app's own cache.

A project made with an app before 0.8.0 had `_lidar/` and `_draw/` beside its stages: they move into `_cache/` when
the project opens in the app, which says so once (a build or a fetch from the command line moves each as it first
uses it): a rename, instant whatever the size, with their download records. An older app
opening the project afterwards finds neither and downloads again.

Three rules:

1. **A project is a folder** with `<folder name>.acrmg` in it.
2. **A stage is a folder** in the project with `<folder name>.toml` in it. Its **stage id** is
   `<project>_<stage>`: `la_fauge/ss1/ss1.toml` is `la_fauge_ss1`. Commands take the stage id
   (`build la_fauge_ss1`).
3. **Files that belong to a stage start with its name** (`ss1.pacenotes.json`, `ss1.art.png`).

Names: lowercase letters, digits and `_`.

What is yours and what the app makes again:

| | | |
|---|---|---|
| `<location>.acrmg`, `<stage>/<stage>.route.geojson`, `<stage>/<stage>.toml`, `<stage>.pacenotes*.json`, images | what you make | small: keep it, share it |
| `<stage>/stage_ir/` | the results | about 100 to 300 MB a stage; the build makes it again |
| `<stage>/build/`, `_cache/`, `.manifest.json` | the cache | hundreds of MB a stage; can be deleted, at the cost of downloading again (by hand for [Spain](data-sources.md#spain-files-downloaded-by-hand)) |
| `zz_acrmg_*` in the builder work folder and the game's `Paks\~mods` | the stage mod | made from the Stage IR by Install, with the game's own assets |

The four, in plain words: [glossary.md](glossary.md#what-acrmg-makes).

## In the app

- **The first stage, with no project open**: **Draw a stage** in the panel on the left (or N), then click along the road; the
  line follows the OSM roads. Done asks the project's name (its country is filled in from the line), makes the project
  and puts the stage into it, as SS1. The steps after Route can be opened once there is a stage.
- **New project**: a name and a country (typed by its name, picked from a list with the flags and ISO codes).
  Empty: the stages are then drawn on the
  map (**+ New stage** under the tree, a right-click on the location, or N). From a route file (KML, KMZ, GPX, GeoJSON) made
  elsewhere: one stage per folder of the file; the file itself is only read, the project keeps its own copy of each
  stage's route.
- **Fetch** (Route) gets a stage's data around its line (terrain, OSM roads, canopy, point cloud, aerial imagery, in
  France, Estonia and Spain the land cover) and measures the line on it: the LiDAR suggestion and the stretches to check are listed under Checks, and the map's
  LiDAR views turn on. With Place trees and buildings ticked (Terrain) it finds them too, so they show on the map before
  a build. It is on for a stage with no data yet, whose line changed, or whose trees were turned on since; data is downloaded again only
  where the line moved more than 10 m from the line it was fetched around (those stretches show as red dashes).
  Edits are saved first.
- **Delete stage** (right-click a stage in the tree): a new stage not saved yet is removed at once. A stage in the
  project is struck through until Save, which puts its whole folder (route, stage file, pacenotes, the data fetched,
  Stage IRs) into the recycle bin; restored from there, it is back when the project opens again. Until Save,
  right-click, Keep stage, takes it back. A folder larger than the recycle bin may be deleted outright by the
  system; a stage installed in the game stays there.
- **Open**: a project's `.acrmg` file. With the app installed on Windows, a double click on the file opens it too. When
  the app is open, its window opens it in place of the project there, asking first about changes not saved.
- **Save** (Ctrl+S) writes the project: each stage's route file, and the pacenote changes (Pacenotes keeps them in
  a draft until then). New, Open and Save are in the project bar at the
  top, over the steps, with the project's name, its stages and "● unsaved" while there are edits to save.
- **Export** is in the location's panel (a click on its name in the tree) and in its right-click menu. **Routes as KML**
  writes every stage's line and timing to one KMZ, to look at in Google My Maps or Google Earth.
- **Project as a zip** (Export, as above) writes the project as saved to one zip, to send to someone (a bug report, a stage
  to build on another computer): what you make, without the results and the cache (`_cache/`,
  `.manifest.json`, each stage's `build/` and `stage_ir/`), pacenote drafts not saved or backups (`*.bak*`). A project
  of 2 GB on disk is a zip of a few hundred kB. Edits not saved are saved first. Who made it always goes with it (the
  project file's `[author]` and the stages' `[source]` author keys): a design shared keeps its original authors.
  Unzipped into
  the projects folder, it opens as it was; Fetch and Build get the data again.
- **What is saved when:**

  | Step | Edits | Saved |
  |---|---|---|
  | Route | line, timing, surface placemarks, side roads, edges drawn by hand, location name and author | on Save |
  | Terrain | surface stretches (the route's surface placemarks) | on Save |
  | Terrain | roadside kinds and runs, painted lines, advanced settings, scenery | on Save (a draft until then) |
  | Pacenotes | calls | on Save (a draft until then) |

  One Save for every step: what waits for it is saved together, whichever step it was made in.
- **Closing, or opening another project** (Open, New project, Import) with changes not saved asks: **Save** (all of
  them into the project), **Don't save** (all dropped, the drafts too: the project opens next time as last saved) or
  **Cancel**, in the app's own dialog. A project opened with drafts left from
  last time (the app stopped or crashed, or an app before 0.12.0 closed it) asks whether to **Restore** them (shown
  again, not saved yet) or **Drop** them.

The location's name (e.g. "La Fauge") is the project's, and the project folder's name is that name as an id
(`la_fauge`). Write it without the country: the country is the project file's `country`, shown by its flag in
the game's menu. A name the game already has for a location of its own (e.g. "Wales") is a location of the project's,
beside the game's: the menu then shows the name twice, so give the project a name of its own (e.g. "Wales Forest").

A stage's place (Route) can be typed, or picked from **Suggest**: the villages at its start and finish, from
OpenStreetMap, as "Start – Finish" or either one.

**Renaming the location** (Route) renames the project folder on the next Save, after you confirm: the stage ids
(`la_fauge_ss1` becomes `lozere_2026_ss1`), the Stage IR ids that were the stage ids and the stages' route files move
with it. **Renaming a stage** (its code, e.g. SS1 to SS4) works the same way: `ss1/ss1.toml` becomes `ss4/ss4.toml`,
with its `ss1.*` files (its route file too), its build, its Stage IRs and its names in the file (`[stage]`, `[event] code`). A stage
already installed in the game stays there under its old name and is not updated any more: remove it there, then
build and install it again.

When a project opens, the app warns when it is in a folder OneDrive syncs (builds are many large files) or was saved
by a newer version of the app.

## A project from a newer app

Projects are passed around, so one can come from a newer version of the app than yours.

- **What your app does not know in a route file is kept.** A feature with another `role`, or a property it does not read,
  is neither shown nor built, and Save writes it back as it was. A property of a feature you change stays with that
  feature; one of a feature you delete goes with it. A side road that no longer reaches the stage's line is left
  out, as before. Apps up to 0.15.3 drop what they do not know on Save.
- **A project your app would build wrong opens read-only.** It is marked `"needs_version": "0.17.0"`, among the
  properties of a stage's route file or at the top of the project file. An app older than that shows the project and says
  which version it needs, but does not change, fetch, build, install or export it, on the command line too. The project
  can still be zipped to pass it on, and looking at it may fill its caches (the OSM roads the map shows). Apps up to
  0.15.3 do not know the mark.

For who adds something to the format: put it in the route file, as a new `role` or a new property, never as another
meaning of one there is, and never as a third coordinate, which is not kept. The stage file (`<stage>.toml`) is strict: an
older app does not load a stage with a key it does not know. Write `needs_version` only where a feature is used that an
older app would build wrong, and take it out again with the last of them.

## Route files

Each stage's route is in its own file, `<stage>/<stage>.route.geojson`: GeoJSON (RFC 7946, WGS84 longitude and
latitude), so any GIS tool reads it. It is a FeatureCollection whose `properties` hold the stage's code (`SS1`), place
(its menu name, `Maurines`), line colour and whether it has side roads of its own, and whose features each have a
`role`:

| `role` | Geometry | |
|---|---|---|
| `route` | LineString | the stage's line in driving order |
| `mark` | Point | a timing point or a surface change, named as in a route file without the stage code: `start`, `split`, `finish`, `stop`, `TarmacSmooth`, `start GravelHard` ([route-import.md](route-import.md)) |
| `side_road` | LineString | a side road from its junction to the tape, named `<name> <surface>` |
| `side_zone` | Polygon | where side roads reach `length_m` |
| `edge` | LineString | the road's left or right edge drawn by hand (`side`, of the driving direction), along the whole stage, with the `vertices` it was drawn through (W in Route; [stage-format.md](stage-format.md)) |

The app writes these files; a route file (KML, KMZ, GPX, GeoJSON) is only read, by New project, which makes a project of
it. The build reads each stage's route file: its line is the road the build follows; Build puts
the rest (timing, surfaces, side roads) in its stage file.

## Moving a project to another computer

Zip its folder and unzip it into the other computer's projects folder. To keep the zip small, leave out the stages'
`build/` and `stage_ir/` and the project's `_cache/`: Fetch and Build make them again. For a project in Spain keep
`_cache/terrain/` and `_cache/lidar/`: you downloaded those files yourself.

## From 0.2.0

0.2.0 kept the work in the source tree: `locations/<location>/` (`location.toml`, the route file, `<stage>.toml`),
`data/<stage>/` and `out/<location>/stage_ir/`. The first start of 0.3.0 moves each location into a project in the
projects folder (`location.toml` becomes `<location>.acrmg`, `data/<stage>/` becomes `<stage>/build/`, the Stage
IRs go into their stage's folder), and the co-driver's recordings and voices and `local/` into the app data folder.
Everything is copied and checked before the old folders are removed; when anything fails, they stay as they were.
