# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). The version is in `pyproject.toml`.

## [Unreleased]

### Added

- App icon: a folded map (forest, river, roads) with a roadbook tulip and the call R3 (`assets/icon/`: SVG
  sources and PNGs); the GUI window and its page use it, and the README shows it.
- GUI (preview, `uv run --extra gui acr-map-generator-gui [file]`): a route file as a folder tree (location,
  stages, line and placemarks) and a map of all its stages, matched to OSM roads in the background; per stage the
  route coloured by surface, OSM's surfaces, timing badges (S, 1, 2, F, STOP) and surface tags, warnings, the
  stage file preview and writing it. OpenStreetMap, IGN aerial and IGN infrared backgrounds; keys R (route),
  M (marks), B (background), Space held (hide the overlays), D (tape measure, snapping to the route and giving the
  distance along it). Warnings and errors that know their place show it on the map when clicked. Resizable side
  panel.
- GUI editing: E edits a stage's placemarks (drag to move, right-click to delete, click the map to add start,
  split, finish, stop or a surface), L its line (drag points, drag the middle points to add one, right-click to
  delete); every change is matched to the roads again; Ctrl+Z undoes. "Save KML…" writes the route file with the
  edits (`core/kml_edit.py`: from a KML or KMZ only the edited stages' placemarks and line change; folders, styles
  and notes stay), "Write stage file" uses them too. Surface colours close to the real surface (dark grey tarmac,
  dark / light brown gravel, pale grey snow) on a contrasting casing; the drawn line as an optional layer.
- GUI saving: "Save" (Ctrl+S) writes the edits into the open KML or KMZ (the first time the file as it was is
  kept as `<name>.bak`), "Save as…" to a new file, which the window then works on. A click on a placemark while
  editing changes its kind (timing or surface) or deletes it. The browser's own right-click menu and reload keys
  are off (they would lose unsaved edits). The window keeps its own browser data in
  `%LOCALAPPDATA%/ACRMapGenerator/webview` (settings such as the panel width persist).
- GUI stage colours: all stages in one colour (default Google Earth's yellow, a view setting), or each in its own:
  the line colour from the KML's styles, changed with a picker in the tree and saved as the line's `LineStyle`.
- GUI stage names: double-click a stage in the tree (or F2) to rename it; saved into the KML (the folder, or the
  line and its placemarks' stage code) and giving the stage file id of the new name.
- GUI new stages: "New stage" (N) asks for a name, then each click on the map adds a point and the leg from the last
  one follows the OSM roads (F: straight lines; Backspace takes a leg back, Enter or a double-click finishes, Esc
  cancels; `process/draw.py`). The new stage is matched like the others and saved into the KML as a new folder.
- GUI surfaces from OSM as placemarks: "Add as placemarks" turns all of OSM's surface changes into placemarks; while
  editing (E), OSM's changes without a placemark show faint and a click adds one. Without a surface placemark at the
  line start, the start surface is OSM's there.
- GUI location: the route file is the location; a click on it in the tree edits its name (the KML document's name;
  the location id and every stage file id follow) and description (the document's description), saved into the file.
- Stage places: a stage folder may be named with the stage code only and give the place in its description
  (folder `SS1`, description `Maurines`). The GUI shows the code in bold and the place light, edits the place in the
  stage panel (saved as the folder's description), and asks a new stage for its code and place.
- Route file author: a name or nickname, and optionally an email and a website, edited in the GUI's location
  panel; saved as the KML document's `atom:author` / `atom:link` and written into the stage files' `[source]`
  (`author`, `author_email`, `author_url`).
- GUI: the app's name and version, a GitHub link (opened in the system browser) and an About box (author,
  repository, licences, data credits) at the top right; a toolbar; a status bar.
- GUI steps: 1 Route, 2 Build, 3 Pacenotes, 4 Menu, 5 Install on the top line (Ctrl+1–5), each with its own toolbar
  below; the stage tree stays. Only Route is there yet; the others say what they will do.
- GUI step 2, Build: "Build stage" / "Build all" write the stage file from the route and run the build in the
  background (progress per step and of the downloads in the status bar and the panel, Cancel stops before the next
  step). The map shows the LiDAR centre line coloured by road width, grade or road bed found, the OSM route dashed,
  bridged spans, the timing points on it and the start as built; the panel says why a start does not fit (straight,
  level, wide enough) and where the first straight, level spot is. The elevation profile under the map follows the
  pointer. The tree marks each stage built, out of date or not built.
- GUI step 2 shows the stage's placemarks (all before a build; the surfaces after, with the timing on the centre
  line), and "Put the start placemark here" moves the start placemark to where the build starts the stage (or to
  the first straight, level spot when none fits); Build again to use it.
- GUI step 2 shows the Stage IR (Show: Stage IR): the road edges and every gate as the game gets them, the timing
  gates, the stop zone, surface stretches, bridged spans, steep gate steps and the pacenote calls; the panel sums it
  up (timed length, surface mix, gates, terrain size, calls) and lists the calls.
- GUI layers box: the backgrounds and "Surfaces from OSM" (R and M toggle the route and the placemarks; the drawn
  line and the all-stages overlay are gone from it); in step 2 it holds Colour by (road width, grade, road bed).
  Step 2's view (Centre line, Stage IR, 3D) is a switch at the top of the map, the same over the 3D view.
- GUI step 2, Show: 3D: the Stage IR's terrain and road (collision mesh) with the aerial imagery draped over it, the
  distant terrain around, the centre line, gates, timing gates and steep gate steps. Orbit with the mouse
  (double-click centres on a spot) or Drive along the centre line at eye height (Space plays / pauses, speed,
  position). The ground texture is made once from the imagery tiles (`data/<stage>/viewer/`). three.js 0.160.0 is
  bundled (MIT). With no stage selected, 3D shows every built stage of the file together.
- GUI line editing (L) extends a line: a click on the map away from it adds a leg from the nearer end (start or
  end) to there, along the roads (F: straight).
- import-route reuses the roads it fetched for the same area within 7 days (`data/<stage>/import/`).
- Overpass: when a server cannot be reached (10 s) or stays busy, the next public instance is tried
  (overpass-api.de, overpass.openstreetmap.fr, overpass.private.coffee, overpass.kumi.systems);
  `ACRMG_OVERPASS_URL` replaces the list.
- import-route takes the surfaces from OSM when the route file has no surface placemark: the `surface` tag, else
  the road type (tracks and paths gravel, other roads tarmac). Tarmac is `TarmacSmooth`, gravel `--gravel`
  (default `GravelHard`); each change notes its reason. With surface placemarks, stretches where they and OSM
  disagree on tarmac / gravel are warned about.
- `session.py`: a route file as a session (stages, per-stage preview data, write), for the CLI and the planned
  GUI. `process/route_import.py` is split into `analyse_route` (computes, writes nothing) and the report, stage
  text and check views.

- Road surfaces: every registered ACR surface a road can be made of can be used in a stage file (16, e.g.
  `SnowSweden`, `IceLivigno`, `Concrete`, `Cobblestones`, `Sand`), not just `TarmacSmooth`, `GravelHard`,
  `GravelFine`. One table (`core/surfaces.py`) gives each surface's menu category, co-driver call and IR code;
  the importer, the CLI, the exports and the check view use it.
- `import-route --all <file>`: one route file is one location, each folder one stage. Every stage is imported as
  `stages/<location>_<code>.toml`; new stage files get `[location]` from the file's document name (or
  `--location`, `--prefix`, `--country`; France is recognised from the position). Lines without placemarks
  (liaisons) are skipped. Lines with the same name in different folders (e.g. `route`) are separate stages.
- import-route is forgiving: a stretch with no OSM road is followed as drawn (`link = "line"` waypoints, also
  understood by the route step); a short run-up or end is extended along the road; one split is ignored. It stops
  only where it cannot tell what was meant. Lines that cross themselves or pass a junction twice keep their loops
  (an anchor every 200 m).
- OSM `path` and `bridleway` ways are fetched too (rallies sometimes open one); the road classes are part of the
  roads step's fingerprint. Overpass requests are retried while the server is busy.
- Check view `route.png` in the style of the docs figures: aerial imagery (IGN BD ORTHO in France) or OSM roads,
  the route coloured by surface, run-up / run-out dashed, placemarks with their distances. The views are also
  written when the import stops.
- `import-route <id> <file>`: a stage's route, timing points and surface changes from a GPX, KML, KMZ or GeoJSON
  route file. Each line is a stage (`--pick SS1`); placemarks named `<code> start / split / finish / stop` and
  `<code> TarmacSmooth / GravelHard / GravelFine` become `[timing]` and surface changes. The line is matched to OSM roads; the road
  refs and the fewest waypoints (OSM nodes) that make the route step follow it are written to the stage file,
  checked by routing them again. Check views `route.png` / `route.html` (OSM map). The line itself is never stored
  (`docs/route-import.md`).
- Stage IR: the stop zone as a `triggers[]` `VehicleBox` `EndSequenceTriggerBox` (the builder places ACR's
  `BC_EndSequenceTrigger` there), `location.surface` and `surface_mix` (menu category and mix).

### Changed

- Start rule: a `start` placemark is used where it is, with a warning when the road there is not straight, level
  and wide (the build used to move it forward, and failed when no such spot came within 1 km). Without a placemark
  the start still moves to the first plain spot. Wide now means 4.5 m (was 5 m).
- Surfaces: the terrain mesh's road materials are named `road_<surface>` (`road_TarmacSmooth`, was
  `road_asphalt`). The IR codes of the first three surfaces (`TSD+`, `GD0+`, `GM0+`) are unchanged.
- Docs: the stock-stage examples for the gravels were swapped. From the game files (0.7): Wales uses `GravelHard`,
  Greece `GravelFine`; no stock stage uses `Concrete` as a road.
- New stage file format `acrmg/stage` version 1, our own and modelled on ACR's tables (`docs/stage-format.md`):
  `[location]` (menu location, country, surface category), `[stage]` (menu name), `[event]`, `[source]`,
  `[timing]` (start, two splits, finish, stop as points), route from the line start (run-up included) to the line
  end, surfaces named as ACR's materials (`TarmacSmooth`, `GravelHard`, `GravelFine`) and given as "from here on"
  points. The earlier `acr-map-generator/stage` format, modelled on rally-maps.com pages, is deprecated: such files
  are refused with a conversion table. SS8 Muracciole – Noceta is converted and builds the same route, gates and
  timing.
- Pace notes in the Stage IR (`pacenotes.tokens`), generated from the smoothed LiDAR centreline. Calibrated against
  the stock calls of the four ACR tarmac stages, both directions (`scripts/pacenote_calibration.py`): hairpins are
  called (56 of 58, was 3), fast bends from 12° and radii up to 200 m are found (84 % of stock calls, was 66 %), grades
  within one step 89 % (was 75 %); no automatic "square".
- Docs: menu image format and layout (`docs/menu-images.md`), the acr-extrastages producer contract.
- Tool credit in every export (`sources.credit` / `sources.url` in the Stage IR, `producer.credit` / `producer.url`
  in the package), shown in the ACR location info box; README asks users to keep it.
- Docs: IGN BD ORTHO attribution in the README and `docs/licensing.md`.

## [0.1.0] - Unreleased

First public version. Builds drivable stages for *Assetto Corsa Rally* from open geodata and writes them as
Stage IR for [acr-extrastages](https://github.com/cherrymcgerry/acr-extrastages).

### Added

- Stage files (`stages/<id>.toml`, schema v1) with a template, validation and `new` / `validate` commands.
- A fingerprinted build pipeline (`build`, `status`, `list`): terrain, roads, route, 0.5 m corridor, vista,
  centreline, package, Stage IR. Only steps whose inputs, parameters or code changed are rebuilt.
- Data providers: IGN LiDAR HD terrain (France incl. Corsica) and OpenStreetMap roads (route finding only).
- LiDAR road centreline with measured road width, planar road deck (clamped crossfall) and bridge repair.
- Road-adaptive, crack-free tiled terrain mesh; distant scenery ring.
- Stage IR export: gates with road edges, timing, collision ground by surface code, full stage and sections,
  a plain start line rule, grade audit, mixed tarmac/gravel stretches.
- Stage package and a Blender viewer with a drive-through camera.
- First stage: Muracciole – Noceta (Corsica, 16.5 km). Its 10.6 km section was driven in game via acr-extrastages.
