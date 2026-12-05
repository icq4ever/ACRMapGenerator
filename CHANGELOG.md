# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). The version is in `pyproject.toml`.

## [Unreleased]

### Added

- Wales (#38): the Welsh Government LiDAR (2020-2023, 1 m) for terrain, and for canopy as its surface model minus
  its terrain model; one COG each for all of Wales, read where the stage is. Open Government Licence v3.0.
- Terrain anywhere (#38): Copernicus DEM GLO-30 (30 m) where no national terrain serves, read from the public AWS
  COGs and warped to the stage's CRS. It is a surface model: under trees it gives the tree tops, so a forest road
  comes out too high; a fallback until the country has a provider. Selection now tries national providers (with an
  envelope) before worldwide ones, whatever the import order.
- A stage's terrain tiles, canopy tiles and vista are fetched again when the data source chosen for them changes
  (a country's own data added where Copernicus served, or a provider pinned): the tiles kept from the earlier
  source are dropped (were: kept, and taken for the new source's).
- Imagery outside France: Copernicus Sentinel-2 (10 m true colour, anywhere on land) where no aerial imagery
  serves. Fetch reads only the stage's tiles from the clearest recent scenes (under 5% cloud, sun at least 35° up),
  warped to the stage's CRS; the ground bake uses them as it uses IGN's.
- The map's background "Aerial / satellite" (was "IGN aerial (France)"): IGN's aerial imagery in France, elsewhere
  Sentinel-2, made by the app from the clearest scenes for the tiles in view only (from zoom 11, about 20 km across;
  enlarged past about 10 m a pixel) and kept in the app's cache folder; zoomed out further, the OSM map.
- A country's own backgrounds are in the layers menu while the map is over that country (IGN aerial and infrared in
  France); leaving it with one on goes back to Aerial / satellite. B switches between the map and the sharpest
  imagery there (the country's own aerial where there is one, else Aerial / satellite); was: the next background.

### Changed

- A country's own map backgrounds are declared by its imagery provider (`SourceInfo.map_layers`), no longer written
  into the page: a country added with its aerial imagery gets the layers menu entries, B and "Aerial / satellite"
  without changing the app. France looks the same. Outside a country's area its tiles are no longer asked for (the
  page asked IGN for every tile, and the app checked IGN before making each Sentinel-2 tile anywhere), and its
  attribution is no longer shown there ("© IGN" over Wales).
- No focus box around the map once it is clicked.
- Ready for providers of other countries (#38): each kind's provider methods are written down
  (`core/registry.py`: grids, point clouds, imagery) and take the stage's CRS; reading COPC point clouds is shared
  (`core/copc.py`, LAS point formats 6 to 10, with the server's request limit per provider); grids from rasters in
  another CRS and canopy as surface minus terrain are shared (`core/warp.py`); a point cloud sparser than 8
  points/m² is read into 1 m cells (0.5 m as before for IGN). France gets the same results; the next build runs the
  point cloud step once more (from what it fetched, nothing downloaded) and the steps that use it (surface, centre
  line, Stage IR).
- The map's pictures from the stage's data (terrain, canopy, surface, point cloud) are warped to the map's projection
  when they are made, so they lie where they are on any grid: a national grid turned against north (the British grid
  in Wales, about 1.3°) showed as tiles shifted against each other and the roads. Made again once.
- The map no longer zooms in on a double-click (it did whenever no tool was on): zoom with the wheel or the +/- buttons.
- Imagery is fetched no finer than its source: each tier at the coarser of its own resolution and the source's
  (Sentinel-2: one 10 m tier). France is unchanged (25 cm and 1 m).

- No code outside the data providers assumes France any more ([#38](https://github.com/icq4ever/ACRMapGenerator/issues/38)).
  Providers declare their country, area and CRS. A new stage's working CRS is the official CRS of its location's
  country (a table of 22 countries in `core/crs.py`, e.g. EPSG:3067 in Finland even before a Finnish provider
  exists), else the terrain provider's, else the UTM zone (was: Lambert-93 in a box around France, else UTM).
  `[terrain] crs` may be left out and is then chosen the same way, at the start of the line (was: always EPSG:2154).
  The Stage IR's collision and vista `source` name the
  providers that were used (was: always IGN LiDAR HD). Existing stages rebuild their point cloud (from the cache),
  surface, centre line and Stage IR once.

## [0.4.0] - 2026-12-04

### Added

- [docs/projects.md](docs/projects.md): the idea of a project (location, stages, one line each, the data fetched
  around it, the steps) and what is in each folder, `build/` too.
- The steps in the order of the work: 1 Route, 2 Pacenotes, 3 Menu, 4 Build, 5 Install (Ctrl+1–5); was Route, Build,
  Pacenotes. The calls need only the line as fetched, so they come before the build; Build makes the Stage IR with
  them, last. Pacenotes' 3D and Drive build the stage's Stage IR (its terrain) when it has none or its line changed:
  they ask first, build in the background (about 30 s) and open once it is done; the calls in 3D are the ones being
  edited, not those of the last build.
- Delete stage (right-click a stage in the tree): struck through until Save, which puts the stage's folder into the
  recycle bin (Send2Trash); Keep stage takes it back before that.
- Fetch (Route): gets a stage's data around its line (terrain, OSM roads, canopy, point cloud, aerial imagery) and
  measures the line on it (the centre line step: the LiDAR suggestion and the stretches to check, listed in Route).
  On for a stage with no data yet or whose line changed: the data is downloaded again only where the line moved more
  than 10 m from where it was fetched (red dashes on the map); the stage shows in the tree as ○ (none) or ◐ (to
  update). Fetch all does every stage that needs it. Edits are saved first.
- Route's map views are Build's (Map, Terrain, Canopy, Stage IR, Surface, Point cloud, 3D), each on once the stage
  has what it shows: Fetch for the LiDAR pictures, Build for the road surface and the Stage IR.
- A line moved and fetched again: what was fetched around the earlier line stays on the map (terrain, canopy, point
  cloud); the build uses the data around the line now only. The point cloud's chunks are kept on the disk one by
  one, so a chunk read before is not asked for again (the server takes one request a second); a cache from before
  is split on the next fetch.

### Changed

- Editing the line in Route (L) works as refining it in Build: the vertices are fewer (more in bends), and the
  ones moved are joined by a smooth curve, not straight; the line between untouched ones stays as it was. Its ends
  still extend it (click one, then Shift+click the map).
- Double-click a vertex while editing the line (Route and Build): the line is rounded through it, where it is.
- Redo (Ctrl+Y or Ctrl+Shift+Z) in Route and Build: what Ctrl+Z undid, until the next edit. Undo and redo go on after a
  Save.
- Keys go where the mouse is: over the map, a field, list or button clicked before lets go of the focus, so the map's
  keys work; a checkbox or button clicked does not keep it (Space toggled the last checkbox clicked).
- Fetch buttons are orange while there is something to fetch.
- Route shows the selected stage's elevation under the map once it is fetched (the centre line's, as Build does):
  move over it to see the place on the map, click to go there.
- Route toolbar: Import is in New project (from a route file); New stage is on the location's right-click menu
  (and N); Show all goes (click the location); Export KML is at the right end.
- The line is the road: the build follows the line in the stage's route file as it is (no smoothing, kept to 0.1 m),
  in place of an OSM route through the stage file's waypoints with hand-drawn stretches. `[[route.waypoints]]` and
  `[[centreline.manual]]` are gone (a stage file with them is refused). The LiDAR search stays a suggestion.
- The data is fetched around the line (new step `reach`): while the line stays within 10 m of the line it was
  fetched around, refining it downloads nothing again.
- Build refines the line itself: a moved point or "Use" on a LiDAR suggestion changes the stage's line at once;
  Save keeps it, Update builds it. Build with unsaved changes asks to save first. "Back to automatic" is gone.
- Each stage's route in a file of its own, `<stage>/<stage>.route.geojson` (GeoJSON: its line, its marks, its side
  roads and zones, its code, place and colour; [docs/projects.md](docs/projects.md#route-files)), in place of one
  KML for the whole project (`<location>.acrmg.kml`). 0.3.0 projects are not converted (Import their KML again).
  Route files (KML, KMZ, GPX, GeoJSON) are only read, by Import.
- One Save: Save (Ctrl+S) writes the route and the pacenotes changed in Pacenotes together (over the named version in
  use, else in use only). Pacenotes keeps Save as, Load and Revert; its own Save button goes.
- Export KML writes all the location's stages as one KML, as they are now: one folder per stage with its line (in
  its colour) and its placemarks, without the side roads; Import makes the same project of it again. (Was: the built stages'
  centre lines with start, finish and stop only.)
- The location's description is kept in the project file (`[project] description`).
- `examples/la_fauge/`: the stages' route files, and the route file it was imported from as `la_fauge.kml`.
- Editing a line (L), extending it takes a click on its start or end (now larger points; the one chosen stays chosen
  as the line grows), then a Shift+click on the map, 1 km at most at a time (a farther click says so). Was: any click
  away from the line added a leg along the roads, to whichever end was nearer. A click made to pan or to let go of
  something did it without a word: kilometres, once (la_fauge SS2, 1.95 km before its start).

## [0.3.0] - 2026-12-04

Your work moves out of the source tree into projects ([docs/projects.md](docs/projects.md)). 0.2.0 work is moved in
on the first start.

### Added

- Projects: one folder per location, `<location>/` with its project file `<location>.acrmg` (was `location.toml`; now
  with `app_version`, the app that saved it last), its route file `<location>.acrmg.kml`, and one folder per stage,
  `<stage>/` with `<stage>.toml`, its pacenote files, its build (`build/`, was `data/<stage>/`) and its Stage IRs
  (`stage_ir/<IR id>/`, was `out/<location>/stage_ir/`). Roads for drawing are in `_draw/`.
- The projects folder, outside the source tree: by default `%USERPROFILE%\ACR Map Generator` on Windows (outside
  what OneDrive syncs by default), `~/Documents/ACR Map Generator` on Linux and macOS. A project opened from
  elsewhere works where it is and is remembered. The co-driver's recordings, the Piper voices, local menu images and
  the settings are in the app data folder (Windows `%LOCALAPPDATA%\ACRMapGenerator`).
- 0.2.0 work moved in on the first start (app or command line): each `locations/<location>/` with its `data/` and
  `out/` folders into a project, and `data/codriver/`, `data/tts/`, `local/` into the app data folder. Everything is
  copied and checked (every file, its size) before the old folders are removed; when anything fails, nothing is
  removed and nothing half-made is left.
- App: **New project** (a name and a country), **Import** (a route file, KML, KMZ, GPX or GeoJSON, becomes a new
  project; the file is only read), **Open** (a project's `.acrmg` file; no other file), and **Settings** with the
  projects folder. Changing it asks whether to move or copy the projects there (all of each, builds included);
  refused while a build runs; nothing changes when it fails half-way.
- App: opening a project warns when it is in a folder OneDrive syncs, or was saved by a newer version of the app.
- App: switching to another project with edits not saved asks first.
- The project list, last opened first.
- One record of what was downloaded for a project, and when: `.manifest.json` in the project folder (hidden on
  Windows), in place of a `<source>.request.json` beside each download (old ones are moved in).

### Changed

- Examples are projects: `examples/la_fauge/` (`la_fauge.acrmg`, `la_fauge.acrmg.kml`, `ss1/ss1.toml`, ...) and
  `examples/corsica/`; copy one into the projects folder to use it.
- `locations/` in the source tree keeps only the stage template and the licence.

### Removed

- App: Save as. A project is moved or copied with the projects folder (Settings), or by hand as a zip.

### Added (Linux)

- The app runs on Linux: `--extra gui` installs pywebview's Qt backend there (Qt WebEngine, from wheels), and
  closing with a build running or edits not saved asks first, as on Windows (a Qt message box; was: closed at once).
- The co-driver's voice in step 3's Drive on Linux: the calls read with [Piper](https://github.com/OHF-Voice/piper1-gpl)
  voices, neural text-to-speech run on this machine (`--extra gui` installs it there; `acr-map-generator tts-voice`
  fetches a British voice, northern English male (its recordings CC BY-SA 4.0), into `tts/` in the app data folder,
  about 60 MB, or the ones named; `--list` shows the English ones). Without it, the voice list offers to download it
  from the app.
  Without a Piper voice, [espeak-ng](https://github.com/espeak-ng/espeak-ng) when it is installed. Calls are read one
  after another, as with the Windows voices.

## [0.2.0] - 2026-12-01

### Added

- App, step 1: the location panel's Apply saves at once (was: only into the app, Save to write it). A new name asks
  first, as it moves the location's folder; other edits not saved yet go with it, after a question.
- App: renaming a stage (its code, e.g. SS1 to SS4) moves it on the next Save, after the same confirmation as a
  renamed location: `<stage>.toml` and its `<stage>.*` files, its data, its Stage IR (and the Stage IR id when it was
  the stage id), and its `[stage]` names and `[event] code` (was: a new stage file and data, the old ones left
  behind).
- `location.toml` has the location's `[author]` (name, optional email and url), the route file's author: written by
  the import for a new location (or one without it), kept the same as the route file's by the app's Save. The stage
  files keep it in `[source]` too.
- App: `acr-map-generator-gui <folder>` opens the route file in a location's folder (its saved copy
  `<name>.acrmg.kml` first), e.g. `acr-map-generator-gui locations/fr_la_fauge`.
- App: Save is on for a route file opened that is not the project's saved one yet, even with no edit (it makes
  `locations/<location>/<location>.acrmg.kml`).
- App, Save: the route file goes into the location's folder, `locations/<location>/<location>.acrmg.kml`, with the
  stage files (was: `<name>.acrmg.kml` beside the file opened). Opening a route file whose location has that saved
  file opens the saved one (the file label says so).
- App: renaming the location (its name, so its id) moves it on the next Save, after a confirmation that warns about
  a stage installed in the game under the old name: `locations/<old>/` becomes `locations/<new>/`, and with it the
  stage ids, their `data/` folders, Stage IR ids that were the stage ids, the stage id in the pacenote files and the
  saved route file. Writing a stage file before that Save is refused (it would start a second location).
- The KML files the app writes (Save's `<name>.acrmg.kml`, Export KML) name it in the document's `ExtendedData`:
  `generator` ("ACR Map Generator <version>") and `generator_url`. Other `Data` entries are kept.
- Example `examples/fr_la_fauge/`: a route file with three stages (SS1 Maurines, SS2, SS3) with timing points, surface
  tags and side roads, in place of `examples/lozere_maurines.kml`, and its stage files (with centre line stretches
  drawn by hand, and SS2's pacenote edits), for reference. `stages/lozere_maurines.toml` is gone: the docs'
  route-to-stage example and the tests use `examples/fr_la_fauge/ss1.toml`.
- App, Save: the route file opened is only read; Save writes `<name>.acrmg.kml` beside it (`.acrmg.kmz` for a KMZ,
  a GPX or GeoJSON too) and the app then works on that copy. A copy from an earlier save is replaced only when
  confirmed. (Was: the file itself, with a `.bak`.)
- App: after a build, and after each hand edit of the centre line in step 2, the stage's line in the route (step 1;
  the KML on Save) becomes the built centre line, simplified (0.5 m). The stage file does not change with it, so
  nothing needs building again.
- App step 2: the surface tags can be moved along the built line (drag) or removed (right-click), as in step 1:
  into the route (Save writes the KML), used by the next Update.
- App step 2, Surface view: the centre line the build uses, in yellow over the surface; holding Space hides the lines,
  the surface stays.
- App step 2, drawing the centre line: its two ends can be moved too (the line then starts or ends where they
  are dropped).
- App step 3: a call of words alone, with no corner ("caution, jump", "keep middle"): "words only" when
  adding a call; in the Stage IR a `note` token (not passed to the game by the builder yet). On the cards the words
  before and after a corner are plain (not raised or lowered), and their lines stay even when empty.
- App step 3: the call cards (map and drive) follow the legend too: the notation (→ +, ᴸᵍ4⁻, > DC @Jct /Cr) or the
  words. While playing, the list marks the call the car is at and scrolls to it.
- App step 3: the calls are written in the pacenote notation by default (`!ᴸᵍ4R⁻ → SqL DC /Cr + 5R  100`: → into,
  + and, ⁺ ⁻ plus / minus above, @ places, / ground, short names such as Jct, Cr, KpL; the wiki's Pacenotes page
  explains it). "Spell out (for newcomers)" in the legend writes them as the co-driver says them instead.
- App step 3: while the calls play on the map the car stays in the middle and the map slides under it, smoothly (the
  car moves between the line's points; a move's end only every 0.3 s). Linked corners sit side by side in their card
  ("4R into 3L and 5R").
- App step 3, Map: while the calls play, their cards stack bottom right (the one just passed, the one being read,
  the next two), as Drive's; a right-click opens one. The voice list is in the map's player too, the same as Drive's.
- App step 3: the calls play on the map too (Space or the play button): a car marker goes along the road at the speed of
  its bends, the map follows, and the co-driver reads them. Map and Drive share the voice, the place and the playing:
  switching while it runs goes on from there. On the timeline the car shows on the height line with its height and
  grade.
- App: Export KML (beside Save) writes the file's built stages to a clean KML to share (Google Earth, My Maps): each
  stage's centre line as the build refined it, with its start, finish and stop only (no calls, no surface tags).
- App step 3: Map | 3D | Drive: 3D shows the stage from above with every call on the road (orbit with the mouse);
  the timeline moves the view there; Space starts driving from where it looks.
- App step 3: a timeline under the map and the drive: the stage's height from start to finish with its calls (in their
  grade's colour), the surfaces, start and finish, and the car while driving; move over it to see the place, click
  to go there. Crests and dips before a corner show at a glance.
- App step 1: the legend's side roads row shows or hides them on the map. The About box shows the app's icon.
- Pacenotes: the corner's shape has its own choices beside the cut: length (short, long, very long) and how it
  changes (tightens, opens, late, tightens to 1-5); said after the grade and before the cut, as in the game's own
  stages ("long, tightens late, don't cut"). They go to the game as modifiers; the shape words leave the word lists
  and earlier edits move over.
- Pacenotes are said in the game's order: caution and brake before the corner, then the corner, its shape (opens,
  tightens, long), the cut, and the other words ("caution, brake, hairpin left, opens, don't cut, slow down"),
  counted in the game's own stages. The grade list goes gentlest to tightest: flat, kink, 6 .. 1, square, open
  hairpin, hairpin, acute hairpin, sudden, then the special ones.
- Pacenotes: how the next corner follows a call can be chosen in its box (into, and, or a call of its own); the
  builder says the chosen conjunction. Without a choice, linked corners say into or and by the gap (15 m), as
  the builder does. In the game's own stages into, and and separate calls overlap a lot by distance (straight
  medians 4, 8, 24 m), so it is left to the ear.
- The game's own co-driver in the 3D drive: `acr-map-generator codriver-voice` extracts the recorded calls from your
  Assetto Corsa Rally install (tools/codriver-voice, .NET) into data/codriver/; the voice list then offers "ACR 03"..
  and a call plays as the game's recordings, pairs first ("Into-Right2", "Left4-DontCut") by their place in the
  sentence. GO and "stop at the marshals" too.
- Pacenotes: a hairpin as wide as the open hairpins of the game's own stages (13 m or more) is offered as one: "?" on
  its label and a button in its box. Measured against the stock tables; kinks and flats can't be told from 6s.
- Pacenotes take the game's other corners: flat, kink, acute / open hairpin, sudden, and the special ones with more
  than one bend (kinks, left-right, chicanes); plus / minus on the grade; and the cut as a choice (DC, cut, small,
  big, cut in) instead of a don't-cut box. The word lists lose the cut words (now the choice), "Dont" and two
  words the game has no recording for; earlier edits move over. Notes on the game's tokens: devnote (local).
- Calls are written as the game shows and says them: the grade first, then the side ("2R", "HPL", "SQR"), DC for
  don't cut; on the map, in the list, in 3D, in the build view, and read aloud as "two right".
- App step 3: **Drive** (over the map) runs the stage in 3D with the calls: each corner as a strip on the road in its
  grade's colour with a label, the next three calls as roadbook cards over the road (visual pacenotes; linked
  corners show "into", the call being read is lit), the co-driver's voice if wanted (Windows voices through the app,
  or the page's; the voice can be chosen), and an
  auto speed that slows for the bends. C stops and opens the call there to change it, or adds one (Recce); the
  change goes to the same edits as the map's. Space plays / pauses, ← → jump 50 m.
  The drive starts on the start line; Play there counts down first (3, 2, 1, GO; an option, kept).
  The drive's controls sit in one bar at the bottom, with icons; the roadbook arrows turn on an arc (a hairpin
  comes back beside its stem).
  A minimap in the corner: the stage from above (the aerial imagery, the road, the corners in their colours) around
  the car, turning with it so the way ahead is up; a click on it goes there; it can be turned off.
  Over the finish line: FINISH on the screen, "stop at the marshal" from the co-driver, and the car slows to a stop
  at the end of the road.
- App step 3: the co-driver's words to add after a corner are picked from tabs by category (warnings, turn, road,
  landmarks) or found by typing; the box stays open while words are added.
- App step 3: pacenote changes are not saved at once any more. They wait in a temporary file
  (`stages/<id>.pacenotes.~draft.json`, git-ignored, kept across restarts) until **Save** writes them under the
  version's name (or asks for one) and puts them in use; Save as takes a new name, Revert drops them. The panel says
  which version is in use and whether there are changes not saved; closing the app warns about them.
- App step 3: the surfaces along the road, as the build uses them: a tag where each starts on the map and a row in the
  list of calls ("GravelHard from here"), shown or hidden with a legend checkbox (kept between runs).
- Pacenote edits live beside the stage file, `stages/<id>.pacenotes.json` (they change often; the stage file stays
  as it is), with named versions `stages/<id>.pacenotes.<name>.json`: app step 3 keeps the edits in use under a name
  (Save as) and puts a version back in use (Load, Ctrl+Z undoes). Edits in the stage file move there on the first
  save.
- App step 3: a call's label can be dragged along the road to move the call (grade, direction and words go with
  it); the popup adds the game's own co-driver words after a corner (warnings, turn and road details, landmarks:
  `AtJunction`, `Tightens`, `OverCrest`, `OnGravel`, ... from `DT_PacenoteTokens_EA`), saved as `extras` and written
  to the IR's tokens (the builder does not say them yet).
- App step 3, Pacenotes: the co-driver's calls on the map, computed from the line the build uses, coloured by
  grade and labelled (L4, R2, HP), with the list of calls. A click on a call changes its grade, direction or don't
  cut, or removes it; a click on the road adds a call where none was found. Each change is saved in the stage file
  at once (`[[pacenotes.edits]]`, by the corner's point, so it holds after a new build) and goes into the game
  with the next Update; Ctrl+Z undoes.
- Side roads and junction corners in the game (#20): the surface step labels each road cell with the surface of
  the nearest line (the route's at that point, a side road's own), and the Stage IR's collision mesh makes the road
  found as an area road too, with the 1 m grid around it. No IR or builder change: it is the same mesh with more
  road. La Fauge SS2: 1.12 M triangles (tarmac 65 k, gravel 35 k).
- Side roads as long as they can be seen (#20): a side_candidates step takes OSM's side roads to 200 m, the canopy
  is fetched around them, and the junctions step keeps the first 40 m of each and then cuts where the road goes
  into the woods (trees over 3 m on half its width, 4 m either side) or out of sight of a driver at the junction
  (the terrain in the way). Open, flat country gets long side roads, the woods short ones, with no zone drawn. App
  step 1 fills side roads from the last build's lengths (zones and the route file's own still win).
- GUI: a side road drawn by hand (A, the map's A tool or +Draw on the sideRoads folder), in step 1 and step 2: it
  starts on the route or on a side road (snapped there), then its points; its settings open when it is done.
  Ctrl+Z takes it back (#20).
- Road surface as an area (first cut, #20): a surface step grows the road from the OSM lines (route and side roads)
  over the point cloud's ground intensity, so junction corners, widenings and lay-bys come out as they are; under
  trees (few ground points) a band along the line. GUI: a Surface view in step 2 (on the point cloud) and in step
  1's switch. Switching between step 1 and step 2 keeps the map where it is.
- Side roads are cut where they fork: the piece to the fork, then each branch as a side road of its own from the
  fork, with its own name and surface (a track off a lane gets gravel, the lane keeps tarmac). In the route file a
  line starting on another side road is a branch of it. Lengthening a piece that forks takes its branches on (its
  length is then the reach from its start); a surface set by hand stays on its piece. The settings popup stays
  open after a change (#20). La Fauge SS1: 44 pieces at 22 junctions.
- GUI: Ctrl+Z undoes side-road edits too (remove, surface, length, zones, +OSM, Refill), in step 1 and step 2 (#20).
- GUI step 1: a switch over the map (Map / Terrain / Canopy / Point cloud) shows the built stage's LiDAR pictures
  under the route, one at a time, like step 2's; in step with the layers menu.
- GUI step 2: the side roads shown are the ones the next Update uses (step 1's, edited or not), drawn like in step 1
  and editable the same way: a click opens their settings (surface, length, remove). Without them yet, those of
  the last build show (#20).
- GUI step 1: a click on a side road on the map opens its settings there (surface, length, remove), for every
  side road under the pointer at a fork; the tree opens to it and marks it (#20).
- Lengthening a side road (its length in the tree, or a zone) grows every branch from its junction going its way,
  not just the one it was on: a road that forks into a spur and the road straight on gets both, in place of the
  old ones; a surface set by hand stays (#20).
- Side roads that meet (a triangle junction, two lanes into one road): the road they share is drawn once and the
  later one stops where it joins it; a leg that only leads back to the route over covered roads is dropped. Zones
  set the length when the side roads are found. App step 1: +OSM on the sideRoads folder adds the side roads OSM
  has that the list lacks; Refill fills it again from OSM (zones kept) (#20).
- GUI step 1: the layers menu has the built stage's LiDAR pictures (terrain shaded, vegetation, point cloud) under
  the route, to draw the line and the side roads against them; a stage not built yet says to build it first.
- Side roads that fork within their length: each branch is followed on to the length (one side road per branch,
  from the route's junction; at most 8 per road). La Fauge SS1: 35 side roads at 22 junctions (24 before) (#20).
- GUI step 2, Canopy view: the vegetation along the route from the canopy step (IGN LiDAR HD canopy height), green
  by height (shrubs light, trees darker, nothing under 0.5 m), with the line and the stretches the build treats as
  road under trees.
- Side-road zones and lengths: a polygon in the sideRoads folder named with a length (`150 m`) makes the side
  roads whose junction is in it reach that length, traced again along OSM (open, flat country shows them far). App
  step 1: Z draws a zone (click the corners, close it, give the length), click a zone to change its length,
  right-click to remove it; each side road has its own length in the tree (a hand-drawn one is only cut) (#20).
- Side road surfaces: the last word of a side road's name in the route file (`Chemin du Col GravelHard`), filled in
  from OSM like the route's (surface tag, else the road type); `surface` in `[[junctions.side_roads]]`. The app
  draws each side road in its surface's colour inside an orange casing and has a surface choice per side road in
  the tree (#20).
- GUI step 1: side roads. A stage without a sideRoads folder is filled in from OSM (roads a car can use, first
  40 m) when its roads are matched; they show on the map (orange, a dot at the tape) and in the tree, right-click
  removes one, and Save writes them into the stage's folder as `sideRoads`. Until saved they still go to the stage
  file (#20).
- Route files: a stage folder may hold a `sideRoads` sub-folder (side roads at its junctions, each from the junction
  to the tape) and a `route` sub-folder (its line and placemarks). The side roads go to the stage file's new
  `[junctions]` (`from_file`, `[[junctions.side_roads]]`) and the junctions step uses them instead of OSM (#20).
- Junctions: a junctions step finds where an OSM road leaves the route and keeps that side road's first 40 m
  (to the tape; shorter where it ends). Paths and bridleways are found but off. The point cloud is read
  along the kept side roads too. GUI step 2 draws them (orange; paths dashed grey; a dot at the tape) with a
  legend checkbox. La Fauge SS1 has 22 junctions, SS2 26, SS3 11. Not in the Stage IR yet.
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
- GUI step 2, Point cloud view: the ground intensity along the open road over the map, with the LiDAR centre line
  and the OSM road, to see where the road really is.
- GUI step 2, Terrain view: the 0.5 m LiDAR terrain along the route, shaded (ground only: road cuts, banks and
  ditches show), with the line the build uses and the OSM road. Under a closed canopy the terrain is interpolated
  (large triangles) and shows no road.
- GUI step 2, LiDAR suggestion: the line the terrain search finds, blue dashed on the Centre line and Terrain
  views; the Line panel lists the stretches where it differs from the line by more than 1.5 m, and "Use" makes one
  a hand-drawn stretch.
- GUI step 2, Line: the stretches worth checking (off OSM with no road seen, no road bed, under trees; click to see
  them) and "Draw the line" (L, also in the toolbar): the centre line as vertices, edited like the route line in
  every 2D view (drag a vertex, drag a faint middle point to add one, right-click to delete, Ctrl+Z, "Back to
  automatic"). Each change is saved as hand-drawn stretches and the centre line is computed again at once (about a
  second); Build updates the game files. A note over the map says which line the build uses and when the game files
  (Stage IR) are older than it. R, M and E are hidden in step 2.
- GUI line editing (L) extends a line: a click on the map away from it adds a leg from the nearer end (start or
  end) to there, along the roads (F: straight).
- import-route reuses the roads it fetched for the same area within 7 days (`data/<stage>/import/`).
- Overpass: when a server cannot be reached (10 s) or stays busy, the next public instance is tried
  (overpass-api.de, overpass.openstreetmap.fr, overpass.private.coffee, overpass.kumi.systems);
  `ACRMG_OVERPASS_URL` replaces the list.

### Changed

- The La Fauge example is `examples/la_fauge/` (was `examples/fr_la_fauge/`): its title is "La Fauge", without the
  country, and its stage ids `la_fauge_ss1` .. `ss3`.
- App, Save: a stage folder named "SS1 Maurines" is written as the folder "SS1" with the description "Maurines"
  (the code and the place each in its own field; read back the same). Both shapes are still read; looking a stage up
  by "SS1 Maurines" (`--pick`, the app) still finds the folder "SS1".
- Stage IR `location.name` is the location's name as written (was `"<name>, <country>"`; the builder took the text
  before the comma, so the menu is the same). The country is `location.country`, shown by its flag: leave it out of
  the name.
- The Stage IRs go to `out/<location>/stage_ir/<IR id>/` (was `data/<stage>/stage_ir/<IR id>/`): `out/` holds the
  results, `data/` only the cache, `locations/` what you make. The builder takes the IR folder from there
  (`gen-ir-spec.ps1 -Ir ..\out\<location>\stage_ir\<id>`). Renaming a location moves `out/<location>/` too. To
  move Stage IRs built before: move each `data/<stage>/stage_ir/<IR id>/` to `out/<location>/stage_ir/`, or build
  again.
- **Stage files live in locations.** `stages/<id>.toml` is replaced by `locations/<location>/`: the location's
  `location.toml` (`[location]`: id, menu name, country; schema `acrmg/location`), and one `<stage>.toml` per stage,
  whose stage id is `<location>_<stage>` (`locations/fr_la_fauge/ss1.toml` is `fr_la_fauge_ss1`, as `import-route
  --all` named them already). What belongs to a stage sits beside it and starts with its name
  (`ss2.pacenotes.json`, `ss1.art.png`); the location's `logo.png` and `tile.png` are in the folder too.
  `locations/` is your own workspace and git-ignored (only `_template.toml`, `LICENSE` and `README.md` are tracked);
  stages to share go in `examples/<location>/`, in the same layout. A stage file that still has its own `[location]`
  reads, as long as it agrees with `location.toml`. To move a stage file of before: put it in
  `locations/<location>/` named after the rest of its id, move its `[location]` into that folder's `location.toml`,
  and rename its `data/<id>/` folder if the id changed. `new <id>` takes `--location`.
- The Tour de Corse 1998 SS8 stage is the example `examples/corsica/ss8.toml`, stage id `corsica_ss8` (was
  `tdc1998_ss8_muracciole_noceta`; its Stage IR id `corsica_muracciole_noceta` is unchanged).
- The stage package (terrain glb tiles for the Blender viewer) is optional and off by default: the template has
  `[export.package]` commented out and the stage files here no longer have it, so a build no longer remakes it.
  Add the section with an `id` to get one. The app's 3D view and Drive show the Stage IR; Blender is no longer listed
  as a requirement.
- GUI map tools in three groups (View: route, placemarks; Edit: placemarks, line, add a side road, zone; Tools:
  measure, background), as icons with their key in the corner. While a mode takes the map's clicks a band at the
  bottom of the map says which and how to finish or leave it.
- Downloads stopped half-way leave nothing broken: terrain, canopy and imagery tiles are written beside the file
  and swapped in whole (the point cloud cache already was). GUI: closing the window while a build runs or with
  unsaved edits asks first. Saving keeps the map where it was (it zoomed out to the whole file).
- The fine terrain (corridor) and the canopy are fetched 25 m around the side roads too (the point cloud already
  was), so long side roads (zones) can be measured and seen; the junctions step runs before them (#20).
- GUI start: a web cache folder another window still has open is left whole instead of half deleted (that
  corrupted it, and the page could not load its own scripts: nothing responded). Each folder is moved aside in one
  step, then deleted.
- GUI step 2: the build button says what it does: Build (not built yet), Update (built, something changed since;
  the tooltip lists the steps that will run) or up to date (disabled unless Rebuild all steps is ticked). Build all
  becomes Update all and runs only the stages with something to do.
- The pointcloud step reads the whole route, under trees too (for reference: few ground points reach the ground
  there, and the centre line search still uses the intensity only where the road is open). The Point cloud view
  fills empty cells under trees from 2 m blocks, faintly.
- The centre line follows the OSM route (smoothed) and the hand-drawn stretches; the LiDAR search no longer moves
  it. Its result is kept as a suggestion (a second feature, `lidar_suggestion`, in the centre line file), and the
  terrain still gives the heights, width, crossfall and bridges along the line.
- Centre line under trees: a canopy step fetches the canopy height (IGN LiDAR HD MNH) along the route; where trees
  cover the road, the centre line search stays within 4 m of the OSM line, since the terrain there is interpolated
  from few ground points (issue #17). The centre line marks those samples (`under_trees`).
- Centre line in the open: a pointcloud step reads the LiDAR point cloud (IGN LiDAR HD COPC) near the open road only
  (HTTP ranges, 1 request per second, cached) and keeps the ground intensity in 0.5 m tiles; the search favours a
  road-wide strip darker or lighter than both sides. La Fauge SS1: 14.3 % → 2.9 % of the line more than 4 m off OSM;
  the field of issue #17 is fixed. lazrs (MIT) is a new dependency.
- Hand-drawn centre line: `[[centreline.manual]]` stretches in the stage file (points [lon, lat]) replace the
  automatic line between their ends with a smooth curve (centripetal Catmull-Rom) through the points; heights,
  width and crossfall still come from the terrain. For tight hairpins and roads under trees.
- The manifest and the stage file are written atomically (retried while Windows holds the file for a reader).
- Start rule: a `start` placemark is used where it is, with a warning when the road there is not straight, level
  and wide (the build used to move it forward, and failed when no such spot came within 1 km). Without a placemark
  the start still moves to the first plain spot. Wide now means 4.5 m (was 5 m).

### Fixed

- App step 2, Surface view: every road cell drawn, in its surface's colour (with a legend); only the first surface's
  cells were drawn since the cells were labelled by surface.
- Centre line drawn by hand: an edit right after another (two stretches sharing one vertex) was dropped, and the
  line went back on leaving the drawing.
- App wording: Build and Update make the Stage IR, not "the game files", and do not put anything "in the game" (the
  builder makes the game mod from the Stage IR). A hand-drawn centre line says it is kept in the stage file at once;
  saved pacenotes say Update puts them in the Stage IR.

## [0.1.0] - 2026-12-01

First public version. Builds drivable stages for *Assetto Corsa Rally* from open geodata and writes them as
Stage IR for [acr-extrastages](https://github.com/cherrymcgerry/acr-extrastages).

### Added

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
- Docs: which surfaces suit a road, from the game's material settings (0.7): `Concrete` is a kerb in the game
  (short stretches only), `Cobblestones` looks unfinished, the grasses and `Sand` are not a valid track.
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

### Changed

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
- Pacenotes in the Stage IR (`pacenotes.tokens`), generated from the smoothed LiDAR centreline. Calibrated against
  the stock calls of the four ACR tarmac stages, both directions (`scripts/pacenote_calibration.py`): hairpins are
  called (56 of 58, was 3), fast bends from 12° and radii up to 200 m are found (84 % of stock calls, was 66 %), grades
  within one step 89 % (was 75 %); no automatic "square".
- Docs: menu image format and layout (`docs/menu-images.md`), the acr-extrastages producer contract.
- Tool credit in every export (`sources.credit` / `sources.url` in the Stage IR, `producer.credit` / `producer.url`
  in the package), shown in the ACR location info box; README asks users to keep it.
- Docs: IGN BD ORTHO attribution in the README and `docs/licensing.md`.
