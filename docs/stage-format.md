# Stage file format (`acrmg/stage` version 1)

A stage is one TOML file in its own folder in the location's project, `<location>/<stage>/<stage>.toml`; the
project file `<location>.acrmg` holds the menu location (`[location]`). The stage id is `<location>_<stage>`
(`la_fauge/ss1/ss1.toml` is `la_fauge_ss1`; lowercase letters, digits, underscores). The layout and how
to get stages there: [projects.md](projects.md). The stage's line is not in this file: it is in its route file
beside it, `<stage>/<stage>.route.geojson` ([projects.md](projects.md#route-files)), and the build follows it as the
road's centre line as it is. The models in `src/acr_map_generator/core/stage.py`
are the source of truth; this page explains them. Make a file with `import-route --all <route file>`
([route-import.md](route-import.md)) or `new <id>` (copies [`locations/_template.toml`](../locations/_template.toml)),
then `validate <id>`.

The format is ACRMG's own and follows **Assetto Corsa Rally's** own structure: a menu location, a stage, three timed
sectors and a stop zone. Surfaces use ACR's physical material names. It replaces an earlier format that was
modelled on rally-maps.com stage pages (see [From the deprecated format](#from-the-deprecated-format)).

## How it maps to ACR

| Stage file | ACR |
|---|---|
| `[location]` (in the project file) | `DT_TracksLocations` row: menu location, country, surface category; the weather's region |
| `[stage]` | `DT_Tracks` / `DT_TracksVariants` row: the stage's menu name |
| `[timing] start` | `RaceSector0`: start line; the car waits and the start trigger stands just before it |
| `[timing] splits` | `RaceSector1` .. `RaceSectorN-1`: none (two at 1/3 and 2/3), or two or more, a sector more than splits; the game's own stages have 2 to 5 (#209) |
| `[timing] finish` | `RaceSectorN`: flying finish |
| `[timing] stop` | `BC_EndSequenceTrigger`: stop zone, stop marshal, post-race camera |
| `route.surface`, `[[route.surfaces]]` | physical materials `PM_SurfaceTarmacSmooth`, `PM_SurfaceGravelHard`, `PM_SurfaceGravelFine` |
| (computed) | `Length`, `Elevation`, `ElevationAtStart`, `AverageRoadWidness`, `StartLocation`, the surface mix and the three `Sectors[]` |

Values ACR shows in the menu are measured at build time from the LiDAR road, not typed in.

## Example: route file to stage file

The route file [`examples/la_fauge/la_fauge.kml`](../examples/la_fauge/la_fauge.kml) has one folder per stage: its name
is the stage code and its description the place (the menu name), the line in it is just `route`, the placemarks need no stage code, and a `sideRoads` folder holds the
side roads (shortened):

```xml
<Folder><name>SS1</name><description>Maurines</description>
  <Placemark><name>route</name>         <LineString><coordinates>3.1069478,44.8680351,0 ...</coordinates></LineString></Placemark>
  <Placemark><name>start</name>         <Point><coordinates>3.1056605,44.8677550,0</coordinates></Point></Placemark>
  <Placemark><name>TarmacSmooth</name>  <Point><coordinates>3.0929007,44.8660401,0</coordinates></Point></Placemark>
  <Placemark><name>split</name>         <Point><coordinates>3.0875168,44.8676995,0</coordinates></Point></Placemark>
  <Placemark><name>split</name>         <Point><coordinates>3.0850540,44.8782800,0</coordinates></Point></Placemark>
  <Placemark><name>finish</name>        <Point><coordinates>3.0856004,44.8851241,0</coordinates></Point></Placemark>
  <Placemark><name>stop</name>          <Point><coordinates>3.0840181,44.8853458,0</coordinates></Point></Placemark>
  <Placemark><name>GravelHard</name>    <Point><coordinates>3.1034553,44.8690438,0</coordinates></Point></Placemark>
  <Placemark><name>TarmacSmooth</name>  <Point><coordinates>3.1069478,44.8680351,0</coordinates></Point></Placemark>
  <Folder><name>sideRoads</name>
    <Placemark><name>tertiary TarmacSmooth</name> <LineString><coordinates>3.1069478,44.8680351,0 ...</coordinates></LineString></Placemark>
    ...
  </Folder>
</Folder>
```

Importing it (the app's Import, or `uv run acr-map-generator import-route --all <route file>`) makes the project
`la_fauge/` and turns each folder into a stage there: its route file (the line, the placemarks, the side roads) and
its stage file. The project file `la_fauge.acrmg`:

```toml
schema = "acrmg/project"
version = 1
app_version = "0.4.0"              # the app that saved the project last

[location]                         # import: the file's name (the KML document), for a new location
id = "la_fauge"
name = "La Fauge"
country = "FR"                     # import: from the position
weather = "Alsace"                 # optional, the app's Location panel: the game region whose weather the
                                   # stages draw from (Wales, Greece, Alsace, MonteCarlo, Sweden, Livigno); none: auto

[author]                           # import, and the app's Save: the route file's author (KML atom:author)
name = "Yi donghoon"
email = "icq4ever@gmail.com"       # optional
url = "https://studio42.kr"        # optional

[install]                          # optional, the app's Install (7)
edge_posts = true                  # the builder's white posts along both road edges, a check of the road's width
                                   # (not real posts); default: none
```

and the first stage, `ss1/ss1.toml` (as in [`examples/la_fauge/ss1/ss1.toml`](../examples/la_fauge/ss1/ss1.toml);
shortened, comments mark who filled in what):

```toml
schema = "acrmg/stage"
version = 1
notes = ""                         # by hand

[stage]
name = "Maurines"                  # import: the folder's description (folder "SS1"), or the name after the code ("SS1 Maurines")
title = "SS1 Maurines"             # import: code and place

[event]
code = "SS1"                       # import: first word of the folder name

[source]                           # import
file = "la_fauge.acrmg"
line = "SS1"
imported = 2026-12-01
author = "Yi donghoon"              # import: the KML's atom:author (with author_email, author_url)

[route]
roads = ["D 413", "D 13"]          # import: OSM refs along the line
# length_km = 0.0                 # by hand: published timed length, when there is one
surface = "TarmacSmooth"           # import: 'TarmacSmooth' at the line start
# edges_from_imagery = false      # by hand: road edges from the terrain only (on: the aerial imagery's where it shows)

[[route.surfaces]]                 # import: 'GravelHard', 'TarmacSmooth' along the line
surface = "GravelHard"
# look = "wales"                   # import: 'GravelHard wales'; none: the kind's own road look
lat = 44.8690471
lon = 3.1034585

[[route.surfaces]]
surface = "TarmacSmooth"
lat = 44.8660435
lon = 3.0928983

[timing]                           # import: 'start' / 'split' x 2 / 'finish' / 'stop'
start = { lat = 44.8677550, lon = 3.1056605 }
splits = [
  { lat = 44.8676926, lon = 3.0875086 },
  { lat = 44.8782850, lon = 3.0850394 },
]
finish = { lat = 44.8851119, lon = 3.0855985 }
stop = { lat = 44.8853474, lon = 3.0840193 }

[junctions]                        # import: the folder sideRoads
from_file = true

[[junctions.side_roads]]
name = "tertiary"
surface = "TarmacSmooth"
points = [[3.1069478, 44.8680351], ...]

[terrain]                          # template defaults
crs = "EPSG:2154"

[export.stage_ir]                  # template: the stage id
id = "la_fauge_ss1"
```

## Who fills in what

| Field | Filled by | From |
|---|---|---|
| the line (route file, not this file) | the app (drawn, imported, refined in Build), `import-route` | the route file's line |
| `[route] roads` | `import-route` | the line, matched to OSM roads |
| `[route] surface`, `[[route.surfaces]]` | `import-route` | surface placemarks; without any, `--surface`, else OSM (tarmac / `--gravel`) |
| `[timing]` | `import-route` | `<code> start / split / finish / stop` placemarks |
| `[source]` | `import-route` | the file, the stage's folder or line name, the file's author |
| `[stage] name`, `title`; `[event] code` | `import-route` (new file only) | the stage's folder name (or line name) `<code> <place>` |
| project file: `[location]` id, name, country | `import-route` (new location), then you | the route file's name and position; the menu name is yours to set |
| project file: `[location] surface` | you, optional | default: measured |
| `[event]` name, year, date; `notes`; `[[links]]` | you, optional | |
| `[route] length_km` | you, optional | the published timed length, for comparison |
| `[export.package] id` | **you**, when you want one | package folder name (optional: the Blender viewer's stage package) |
| `[terrain]`, `[export.stage_ir]` | template | edit only to change the CRS, margin, IR id or variants |
| length, elevations, width, surface mix, sectors | the build | measured from LiDAR, never in the file |

Running `import-route` again on an existing stage replaces only `[route]`, `[timing]`, `[junctions]` and `[source]`,
so your fields stay; an existing project file is left as it is. A new stage file keeps `TODO` in the "you" fields until you fill them in; `validate` lists them.

## Tables

### Top level

| Key | |
|---|---|
| `schema`, `version` | `"acrmg/stage"`, `1` |
| `notes` | free text about the real stage; never used for geometry |

### `[location]`: the menu location (in the project file)

The project holds it once, in its project file `<location>.acrmg` (`schema = "acrmg/project"`, `version = 1`,
`app_version`; 0.2.0 called it `location.toml`, schema `acrmg/location`), for all its stages. A stage file from
before locations had it in the stage file itself; that still reads, as long as it agrees with the project file.

| Key | |
|---|---|
| `id` | lowercase id, the project folder's name (`validate` notes a difference); the folder holds its logo and tile ([menu-images.md](menu-images.md)) |
| `name` | menu name, e.g. "Lozère" |
| `country` | ISO 3166-1 alpha-2, e.g. "FR" |
| `surface` | optional menu category: `Gravel`, `Tarmac` or `Snow`. Default: the longer of Gravel / Tarmac over the timed length |

Stages with the same location are listed together.

The project file also has the location's `[author]` (`name`, optional `email` and `url`): who made its routes, the
route file's author. The import writes it for a new location (and for one without it), and the app's Save keeps it
the same as the route file's. Each stage file has it too, in `[source]` (`author`, `author_email`, `author_url`), so a
stage file shared on its own keeps its credit.

Its `[project]` table holds the location's `description` (the route file's) and `licence`, the licence of the stage
design: `CC BY-SA 4.0` (a new project's), `CC BY 4.0`, `CC0 1.0`, or none. Each stage's `CREDITS.md` names it
([licensing.md](licensing.md#the-stage-designs-licence)).

### `[stage]`

| Key | |
|---|---|
| `name` | menu name: places only, no event trademarks |
| `title` | internal name, may mention the event |

### `[event]` (optional)

The real event: `name`, `year`, `code` (stage code, e.g. "SS1"), `date`.

### `[source]` (written by `import-route`)

Where the route came from: `file` (file name only, never a local path), `line` (the line's name), `imported`
(date), `note`, and who made the route file: `author` (a name or nickname), `author_email` and `author_url` (a
website, a GitHub page; both optional). The author comes from the KML document's `atom:author` (set in the GUI).
They are published with the stage file: leave the email out if it should not be.

### `[route]`

| Key | |
|---|---|
| `roads` | OSM `ref`s the line follows (for reference: the line is the road) |
| `length_km` | optional published timed length (start to finish); the route step prints the difference |
| `surface` | surface at the line start, one of the surfaces below, e.g. `TarmacSmooth`, `GravelHard`, `GravelFine` |
| `look` | optional: the road's look in the game at the line start (see Road looks below); none: its kind's own |
| `[[route.surfaces]]` | `surface`, `look` (optional), `lat`, `lon`, `note`: the surface and look **from this point on**, until the next change |

The line (in the route file) runs from the **line start**, where the road begins in the game, to the **line end**.
The road before the start line is the run-up, and the road after the stop is what is left of the road. The build
uses the line as the road's centre line as it is (not snapped to OSM, not smoothed); only its heights, width and
crossfall come from the terrain.

Surfaces are ACR's registered physical materials (`PM_Surface<name>`), named as the game names them. The table is
`src/acr_map_generator/core/surfaces.py`; which stock stages use which, and every material in the game, are on the
wiki page [Surfaces](https://github.com/icq4ever/ACRMapGenerator/wiki/Surfaces).

| Value | Menu category | Co-driver call | Used by the stock stages | For a road |
|---|---|---|---|---|
| `TarmacSmooth` | Tarmac | `OnAsphalt` | Alsace, Monte Carlo, the tarmac stretch of Greece Elatia | yes |
| `GravelHard` | Gravel | `OnGravel` | Wales (Hafren North, Hafren South) | yes |
| `GravelFine` | Gravel | `OnGravel` | Greece (Elatia, Loutraki) | yes |
| `SnowSweden`, `DeepSnowSweden`, `SnowBankSweden` | Snow | `OnSnow` | Sweden (Vargåsen, Fredriksberg) | yes |
| `DeepSnowLivigno`, `IceLivigno` | Snow | `OnSnow` / `OnIce` | the Livigno ice driving school | yes |
| `Rock` | Gravel | `OnGravel` | loose rocks beside the road (Greece Loutraki), not the road | untested (a gravel-type surface) |
| `Concrete` | Tarmac | `OnConcrete` | roadside kerbs, gutters and walls (Alsace, Monte Carlo), not the road | short stretches only: the game treats it as a kerb (vibration, double tyre wear) |
| `Cobblestones` | Tarmac | `OnAsphalt` | one small object (Alsace Saverne), not the road | experimental: looks unfinished in 0.7 (snow surface type, snow dirt) |
| `Grass`, `GrassGreece`, `GrassWales`, `GrassFinland`, `Sand` | Gravel | `OnGravel` | off the road (verges, fields); `Sand` nowhere | no: marked "not a valid track" in the game |

For a gravel road choose by the stock stage it is like: Welsh forest roads → `GravelHard`, Greek roads → `GravelFine`.
`GravelHard` has a little more grip (0.77 dry against 0.74) and is firmer; `GravelFine` rolls heavier. The settings
of every surface, as read from the game: wiki page
[Surfaces](https://github.com/icq4ever/ACRMapGenerator/wiki/Surfaces#material-settings).

#### Road looks

How a stretch is drawn is separate from how it drives: each stretch of `TarmacSmooth`, `GravelHard`, `GravelFine` or
`SnowSweden` can take a `look`, the road of one of the game's own stages for its surface's kind (the table is
`ROAD_LOOKS` in `core/surfaces.py`). In the route file it is a word after the surface (`GravelHard wales`); in the app,
Terrain's surface stretches and Route's surface placemarks have a look menu beside the surface's.

| Kind | `look` |
|---|---|
| Tarmac | `montecarlo`, `alsace`, `alsace_dark`, `greece` (Elatia's asphalt) |
| Gravel | `wales` (Hafren's), `greece` (Loutraki's), `elatia` |
| Snow | `vargasen` |

A stretch without a look takes its kind's own (the builder's): Monte Carlo's asphalt; Loutraki's gravel for a stage
that is mostly `GravelFine`, else Hafren's. Other surfaces (concrete, cobblestones, rock, grass, deep snow, ice) take
no look. The Stage IR carries each stretch's look and the builder's style for it (`surface_segments`), and the builder
draws each road triangle in its stretch's style.

### `[timing]`

Points as `{ lat, lon, note }`. Every key is optional.

| Key | Default when missing |
|---|---|
| `start` | 80 m after the line start |
| `splits` | none or two; none = at 1/3 and 2/3 of the timed length |
| `finish` | 150 m before the line end |
| `stop` | the game's distance after the finish (the host stage's) |

A `start` is used where it is; the build warns when the road there is not straight, level (< 5 %) and wide
(≥ 4.5 m) for 30 m on both sides (in a first test ACR's start procedure did not trigger on a bend; a start
narrower than 4.5 m did not start either: the app shows it as an error and Install asks first, #90). Without a
`start`, the build moves it forward to the first such spot, which changes the timed length.
With a `start`, the whole road from the line start is kept. Without one, 80 m of run-up are kept. After the `stop`,
at most 150 m of road are kept (the line may run on past it: the rest is not built); without a `stop`, 150 m after
the finish.

### The road's edges: measured, or drawn in the route file (optional, written by the app)

The road's width is measured on each side of the line on its own (Fetch, the centreline step): the edge in the aerial
imagery where it shows (imagery of 50 cm or finer, a clear or steady change of colour, no trees over the road, not a
shadow's), else the edge in the terrain (DTM); at least 3 m wide. `[route] edges_from_imagery = false` takes the
terrain's only, for a stage whose imagery does not help (it differs by region). Where it is still wrong, the left or right edge is drawn in the
app (Route, W), as the line is refined (L): the measured edge is the guide to start from (points on it, dragged, a
smooth curve through them); once changed, the side is the line drawn, all along. Save writes it into the stage's
route file with its line and placemarks, a feature with the role `edge` ([projects.md](projects.md)). The centre
line keeps the edges as measured (`left_m` / `right_m`, and `left_source` / `right_source`: 0 DTM, 1 imagery); the
Stage IR's gates and terrain mesh (and the package's) take a side drawn in their place, where it crosses the line's
cross-sections (within 15 m of the line). A change of them makes Build update the Stage IR; Fetch is not needed.

### Pacenote edits: `<stage>.pacenotes.json` (optional, written by the app)

The co-driver's calls changed by hand (the app's Pacenotes step) live **beside** the stage file, so they can change often
without touching it. The calls are computed from the line the build uses; each edit applies to the corner at its
point (`at`, `[lon, lat]`, within 15 m along the road), so it holds after a new build. The build reads the file when it
is there.

```json
{
  "schema": "acrmg/pacenotes",
  "version": 1,
  "stage": "la_fauge_ss2",
  "edits": [
    {"at": [3.0875622, 44.8883906], "severity": "3", "plus_minus": "minus", "cut": "dont_cut", "extras": ["AtJunction"]},
    {"at": [3.09, 44.89], "add": true, "severity": "5", "direction": "left"},
    {"at": [3.095, 44.895], "delete": true}
  ]
}
```

| key | meaning |
|---|---|
| `severity` | the game's corners: `"6"` (fastest) .. `"1"`, `"flat"`, `"kink"`, `"square"`, `"hairpin"`, `"acute_hairpin"`, `"open_hairpin"`, `"sudden"`; more than one bend: `"kinks"`, `"kinks_starting"`, `"left_right"`, `"right_left"`, `"chicane"`, `"chicane_entry"` (list in `core/pacenote_words.py`, `GRADES`) |
| `direction` | `left` / `right` (not for `kinks`, `left_right`, `right_left`) |
| `plus_minus` | `plus` / `minus` on the grade ("three minus") |
| `length` | the corner's length: `short`, `long`, `very_long` |
| `change` | how it changes: `tightens`, `tightens_late`, `opens`, `opens_late`, `tighten1`..`tighten5` ("tightens two"), `tighten1_late`..`tighten5_late`. Earlier files' shape words among the `extras` move here |
| `link_next` | how the next corner follows: `into` / `and` (in the same call, said so), `none` (a call of its own); not set: by the distance between them |
| `cut` | `dont_cut` (DC), `cut`, `small_cut`, `big_cut`, `cut_in`. Earlier files' `dont_cut: true` reads as `cut: "dont_cut"` |
| `pre` | the co-driver's words **before** the corner, in order ("caution, brake, right 4"): rows of the game's `DT_PacenoteTokens_EA` |
| `extras` | the words **after** the corner, the corner's shape first (`Tightens`, `OverCrest`, `AtJunction`, `OnGravel`, ...; list in `src/acr_map_generator/core/pacenote_words.py`). A warning here (`Brake`, `Caution`) is an early call for the corner after ("right 4, brake, into left 3", as the game's own stages do). Files written before `pre` had every word here: on reading, `Caution`, `Brake`, `HeavyBrake` and `Handbrake` move to `pre`, as they were said. A file keeps `"pre": []` when a warning is put after the corner on purpose |
| `delete` | no call here |
| `add` | a call where none was found: a corner (`severity`, and `direction` when the grade has a side; it spans 10 m either side), or words alone with no `severity` (`extras` needed; it spans 4 m either side) |

A call moved in the app is a `delete` where it was found and an `add` where it was dropped. **Named versions** sit next
to it as `<stage>.pacenotes.<name>.json` (same format, plus `"name"`). In the app, each change goes into
`<stage>.pacenotes.~draft.json` (the build does not read it) until the project's Save puts it in
`<stage>.pacenotes.json`, the edits the build uses, keeping `"based_on": "<name>"` of the version they come from (the
version itself stays as kept). The app's Pacenotes panel shows the two apart: **In use** (the edits the build uses,
how many, the copy they come from and whether they changed since) and **Copies (versions)**, the named versions.
**Save as…** writes the edits in use as a named version (new, or over it) and makes it the one they come from;
**Back** goes back to the copy they come from; **Load** puts a copy in use, and **Delete** deletes a copy's file
(the edits in use stay; when they came from it, they no longer name it). Edits from the earlier place, `[[pacenotes.edits]]` in the stage file, still
load and move to the JSON file the first time the app saves.

### `[junctions]` (optional, written by `import-route` and the app)

The side roads at the route's junctions, each from the junction to where it is taped off. Written from the route
file's `sideRoads` folder ([route-import.md](route-import.md#lines-and-placemarks)); edit them there.

```toml
[junctions]
from_file = true        # the route file has a sideRoads folder: these are the side roads (OSM only suggests)

[[junctions.side_roads]]
name = "Chemin des Espagnols"
points = [[6.0123456, 46.2345678], [6.0127890, 46.2349012]]
```

The end nearer the route (within 30 m) is the junction, so a line may be drawn either way. `from_file = true` with no
`side_roads` means the stage has none. Without `[junctions]` the build finds the side roads in OSM (the first 40 m
of each road that leaves the route; paths and bridleways found but off).

### `[roadside]` (optional, off unless enabled; prototype)

Ditches, guardrails, stone parapets, retaining walls and rockfaces along the road, and a gravel strip at its edge,
placed by rules from the terrain model: plausible, not a survey of what is really there; wire and wooden fences and crowd barriers,
placed by hand only (runs, no rule). Only the stage IR uses it.

The app's Terrain step (2) sets it per stage: one tick box each for guardrails, ditches, walls, parapets and
rockfaces (`enabled` is on while any is on or runs are placed; the other keys stay; a kind the file does not name
is on); its
Advanced settings set `ditch_finish`, `ditch_concrete_hard`, `guardrail_bend_radius_m`, `guardrail_bend_drop_m`, `guardrail_sea`,
`rockface_min_slope_deg` and `edge_strip_m` (Defaults takes them out of the file). A choice made before the stage has
a stage file is written with it. The Terrain step's changes wait for Save in `<stage>.terrain.~draft.toml` beside the
stage file (the build does not read it); Save puts its `[roadside]`, `[road_lines]`, `[scenery]` and `[native_ground]`
into the stage file.
There, each kind's Place by terrain places that kind by the rules (keeping clear of the other kinds as placed: a ditch
leaves a guardrail's shoulder alone, a parapet a guardrail's place) and writes where they go as `runs`, replacing that
kind's runs and keeping the others'; on the map they are then moved (an end dragged along the road), added (the map's tools: Terrain's Roadside, Props' sets) or
removed (right-click; Clear: a whole kind), each change kept until Save. With `runs` the build puts them exactly
there, every kind, whatever is turned on (`runs = []`: none): what is on the map is what is built. Without `runs` the
build places the kinds turned on by the rules itself (a stage file written by hand, or by an older app); the app shows
such a stage as not on the map and offers to place them. A run whose end is now more than 30 m from the road (the line moved a lot) is left
out with a warning. A ditch clicked on the map or in the list shows its depth (by the terrain, or its own) and its
lining (concrete or gravel, or the stage's), kept in its run.

```toml
[roadside]
enabled = true
# ditches = true, guardrails = true, walls = true, parapets = true, rockfaces = true   # turn one kind off
# ditch_depth_m = 0.12        # about this deep below the road edge (0.05-1): more along higher cuts and steeper road
# ditch_finish = "concrete"   # what the ditches are lined with in the game: concrete, gravel or earth (unlined)
# ditch_concrete_hard = true  # a concrete ditch drives as concrete (hard, smooth); false: as the verge (gravel)
# guardrail_drop_m = 2.0      # the ground falls at least this much within 6 m of the edge
# guardrail_bend_radius_m = 80  # ... or, on the outside of a bend tighter than this (0: no such rule),
# guardrail_bend_drop_m = 1.0   #     at least this much
# guardrail_sea = true        # ... and above the sea (a parapet there while parapets are on)
# wall_min_slope_deg = 50     # a cut at least this steep (and 1.2 m high) gets a wall
# rockface_min_slope_deg = 60 # ... boulders instead where it is bare rock or at least this steep
# edge_strip_m = 0.4          # gravel and dirt along the road's edge on the verge, wandering +-20 % (0-0.5; 0: none)
runs = [  # where they go (Terrain: Auto-place, then edited): side of the line's direction, ends (lon, lat) on the road
  { kind = "guardrail", side = "right", start = [1.2609341, 41.1861322], end = [1.2608171, 41.1858451] },
  # a ditch can set its own depth (m below the road edge, 0.05-1) and lining; without them, by the terrain and the stage's
  { kind = "ditch", side = "left", start = [1.2610311, 41.1871776], end = [1.2609854, 41.1863058], depth_m = 0.2, finish = "gravel" },
]
```

Sampled every 2 m on both sides, 0.5 to 8 m beyond the edge:

| Kind | Where | Built as |
|---|---|---|
| ditch | the ground rises beside the road (a cut) | a shallow rounded trough carved into the verge of the terrain mesh (sides of about 15 degrees): it leaves the edge on a gentle curve. Beside a low bank (the ground 1.5 m beyond the edge up to 1 m above the road: a field's edge the terrain model draws spilling towards the road) its outer lip, 1.5 m out, is held 10 cm above the road and the ground behind graded 1:1.5 up to the terrain, within 4 m; the hold fades out to none at 1.5 m (a cut into a hill keeps its ditch as the terrain has it) and where the graded slope would not meet the terrain. Beside tarmac the lip is held 10 cm above the road at any height, the slope behind as much steeper than 1:1.5 as it takes to meet the terrain within 4 m; on a mixed stage this fades in and out over 6 m where the surface changes. In front of a wall or rockface the lip is held at any height, the ground behind as it is (the wall or boulders reach down to it, the boulders as much taller). Not at a side road's mouth. The fences, barriers and scenery beside it stand on that ground, as the mesh draws it. Its size follows the terrain: about `ditch_depth_m` deep, up to 1.3 times that where the cut beside it rises 3.5 m or more, down to 0.8 where it rises 0.5 m, up to 1.15 times along a road steeper than 10 %, evened out over 20 m and wandering ±12 %; the deeper, the further out its bottom (0.75 m at 12 cm, 0.5-1 m). It fades in and out over 6 m at the ends. Lined with concrete or gravel: its verge is drawn with that texture; a concrete one drives as concrete (hard, smooth: `PM_SurfaceTarmacSmooth`; as the verge with `ditch_concrete_hard = false`), a gravel one as the verge |
| guardrail | the ground falls away (a fill or a drop: `guardrail_drop_m` within 6 m), the outside of a bend tighter than `guardrail_bend_radius_m` where it falls `guardrail_bend_drop_m`, above the sea (the ground 8-40 m out at sea level or lower, the road 3 m or more above it, falling 1 m beside it), and on bridges | steel W-beam pieces (posts every 2 m) 0.6 m beyond the edge, on a level shoulder that fades out over 6 m beyond them; the last 8 m at each end slope down into the ground; box colliders. In game: the game's own guardrail mesh and material |
| parapet | above the sea, instead of a guardrail (`parapets`) | a stone parapet (pretil) in 2 m pieces, its face 0.5 m beyond the edge on the same level shoulder, 80 cm above the road, 45 cm thick, down to 30 cm below the lowest ground under it (4 m tall at most); box colliders (`PM_WallRock`), drawn with the builder's rock wall texture |
| wall | a steep cut | stone wall pieces 1.5 m beyond the edge, at the foot of the slope, their top one even line (evened out over 12 m), at least 60 cm above the road; box colliders |
| rockface | a steep cut that is bare rock (found by `[scenery]`'s ground cover in the point cloud) or steeper than `rockface_min_slope_deg` | the game's own boulders (six `ForestBoulder` meshes) side by side along the cut's foot, their front 1.5 m beyond the edge, each turned at random and scaled 1.5-4 times (5 m across at most) to about the height a wall would have, a quarter of it in the ground; a box collider 85 % of each one's bounds (`PM_WallRock`) |
| wire_fence | placed by hand only (Props, Road lines): no rule places it | the game's wire fence, hexagonal netting on dark green posts (`AlsaceProps/FenceModularA`, 2 m modules, 1.7 m high) end to end 1.8 m beyond the edge, beyond the verge, each module standing on the ground under its ends; a box collider over each |
| wooden_fence | placed by hand only (Props, Road lines): no rule places it | the game's wooden fence, two rough log rails on posts (`LivignoProps/ItaLivModualarFencingD`, 1.2 m high), a piece every 3 m, 1.8 m beyond the edge, on the ground; a box collider over each, wood (`sLogWood`) |
| crowd_barrier | placed by hand only (Props, Rally lines): for the rally day | the service park's metal crowd barrier (`ServicePark/CrowdBarrier1`, 2.1 m, 1.1 m high) every 2 m, 1.5 m beyond the edge, on the ground; a box collider over each |

By the rules, side-road mouths are left open and short runs are dropped. Placed runs keep the shapes: a ditch's
depth (unless the run sets its own) and a wall's height still come from the terrain where they are. A lined ditch's
verge triangles have their own surface codes in `collision.glb` (`DitchConcreteHard`: `PM_SurfaceTarmacSmooth`, or
`DitchConcrete` with `ditch_concrete_hard = false`, and `DitchGravel`: `PM_SurfaceGravelHard`, as the verge's; `DitchEarth`, dug in the soil: `PM_SurfaceGrass`, as the ground
beside it) so
that the builder draws them with the lining's texture. The edge strip's (`VergeEdge`, `PM_SurfaceGravelHard`) is
drawn in gravel; a lined ditch keeps its lining there. The pieces go in the IR's `objects`
([stage-ir.md](stage-ir.md)); `roadside.geojson` next to the IR shows the runs and pieces for checking. Known
limits: in towns the rules can mistake a pavement edge for a wall and a street for a cut; tracks that are not in
`[junctions]` or OSM are not left open.

### `[road_lines]` (optional, on by default)

White lines painted on the road's `TarmacSmooth` stretches (not on gravel, snow, concrete or cobbles), plausible, not
surveyed: a continuous line along each edge, broken where a side road leaves, and, where the road is 5 m wide or
more (evened out over 20 m), a centre line, dashed, solid through bends tighter than `solid_radius_m` and 30 m
either side of them. Only the stage IR uses it. The app's Terrain step (2) turns it on and off (Painted lines)
and sets `centre`, `solid_radius_m`, `centre_min_width_m` and `edges` (Advanced settings; a table left with no key
goes); the other keys are set in the file.

```toml
[road_lines]
enabled = true
# edges = true                 # the edge lines
# centre = "auto"              # auto (dashed, solid through tight bends), dashed, solid or none
# centre_min_width_m = 5.0     # a centre line only on a road this wide or wider
# solid_radius_m = 150         # auto: solid where the bend is tighter than this
# width_m = 0.12               # each line's width (0.08-0.3)
# edge_inset_m = 0.15          # the edge lines this far in from the edge
# dash_m = 3.5                 # a dashed line: painted this long,
# gap_m = 9.0                  # then not this long
```

The lines are part of the terrain mesh: its road ribbon gets rows along both sides of every line (the road
triangles between them have the surface code `RoadLine`, physical material `PM_SurfaceTarmacSmooth`, as the
road's), drawn by the builder in a paint texture (`[textured] ground_look_RoadLine`, or as the road without it).
Where the road crosses one of the mesh's 1,024 m tiles' edges, a line can have a gap about a metre long.

### `[scenery]` (optional, off unless enabled)

Trees and buildings beside the road, found in a classified LiDAR point cloud: the real ones, where they really
are. Only the stage IR uses it, and only where the data is good enough: a point cloud provider covers the stage
whose points carry the vegetation classes (ASPRS 4/5) for trees and the building class (6) for buildings, at 4
points/m² or more (`process/scenery.py` `data_support`, and checked again on the points read; what was found is in
`build/scenery/index.json` under `check`). Today: Catalonia (ICGC), France (IGN LiDAR HD) and Estonia (Maa- ja
Ruumiamet; its building class comes from the topographic map's outlines). Elsewhere the app says why not, and the
build places nothing.

The app's Terrain step (2) sets it per stage (the data's status, trees, buildings, ground cover, the distance, the
clearance, the look, how far out and how dense the grass), each change kept until Save. It also shows what they
cost: the LiDAR downloaded on this computer for the project (one download, shared by its stages; with a button that
deletes it: what was found in it stays, so the stages still build; it is downloaded again only when it must be read
again) and about how much the last Stage IR's trees,
houses and ground cover add to the installed stage (the builder copies each one's triangles into the stage: about
1.1 MB a tree, 20 KB a grass tuft).

```toml
[scenery]
enabled = true
# trees = true, buildings = true   # turn one off
# max_distance_m = 60      # near trees (solid) and buildings within this of the road's edge (5-250; the app's "Near
                           # trees and buildings out to": 15, 30, 60, 100, 150, 250): fewer objects, a lighter stage
# far_trees_m = 100        # past max_distance_m, far trees out to this (0-240; 0: none; the app: "Far trees out to",
                           # 100-240): the horizon, found on a 1 m grid,
                           # the game's trees without a collider, placed by reference only
# clearance_m = 0.3        # nothing comes closer to the road's edge (at least 0.30)
# palette = "auto"         # the game's trees, grasses and houses they are drawn with: mediterranean, temperate,
                           # boreal; auto: by country (mediterranean where the country has none yet, the app says so)
# ground_cover = true      # grass, shrubs, stones and rock ground found in the points
# cover_band_m = 12        # grass within this of the road's edge (2-50; the app: 6, 12, 25, 50)
# grass_density = "normal" # sparse (about 1 clump per 5 m² of grass), normal (1 per 2.2 m²), dense (1 per m²);
                           # low plants among them on 0.1, 0.25, 0.4 of the grass
```

**How far the trees go, and how many.** Two settings say where trees go; caps in the code say how many at most.

| From the road's edge | Trees | Trunk the car hits | Kept clear of the road | Buildings |
|---|---|---|---|---|
| up to `max_distance_m` (60 m) | near trees | yes, the nearest 30,000 | yes (`clearance_m`) | yes |
| `max_distance_m` to `far_trees_m` (60-100 m) | far trees | no (decor) | as found | no |
| past `far_trees_m` | none (left out: "too far") | | | |

Far trees only when the builder places the game's meshes by reference (its default); copied into the visuals, there
are none and the trees stop at `max_distance_m`. Then, if more trees were found than the stage can take, the nearest
the road are kept:

- **Placed by reference:** 30,000 trees within 30 m of the road's edge and 100,000 past it (`export/scenery.py`
  `DISTANT_M`, `CAPS_BY_REFERENCE`). The 30 m is not a setting: it is about where the game starts drawing a tree as
  its impostor (7-8 triangles instead of 3,000-7,000), so the trees past it cost the game far less. The trunks the car
  can hit stay the nearest 30,000 within `max_distance_m`; a near tree past that cap is drawn without one.
- **Copied into the visuals:** 800 in all (each adds 0.1-1.4 MB).

A short stage has fewer trees than the caps, and they change nothing. On a long one (Perafort SS7, 117,842 trees) the
near trees alone used to fill the one cap of 30,000, and the far trees were left out whatever `far_trees_m` said.

- **Trees**: one per crown (a local maximum of the height above the ground at least 3 m high), with its height,
  crown and kind (pine, olive, orchard, broadleaf, garden: the land cover's where a land cover provider covers the
  stage, ICGC's Cobertes del Sòl in Catalonia; else by its shape). Drawn with the game's own tree meshes of the
  palette (mediterranean: Aleppo pine, olive, fig, cypress, smoke tree, boxthorn; temperate: the French, Welsh and
  Italian stages' broadleaves and conifers; boreal: the Swedish stages' spruces, pines and birches), the one of its
  kind nearest in height, scaled to it, turned at random; a trunk collider within `max_distance_m`. How many: the
  caps above (placed by reference, `[objects] game_mesh_by_reference`, the builder's default: about 200 bytes each;
  the game draws each tree with its own LODs, as its impostor from about 33-57 m).
- **Buildings**: footprints of points of the building class (or flat-topped surfaces with few vegetation points)
  at least 2.5 m high and 20 m², as oriented boxes as high as found (an L-shaped one is split). Each is drawn as
  the game's own house of the palette's style (the houses of Monte Carlo, Greece, France, Wales, Livigno, Sweden:
  `export/game_assets.py`) whose footprint and height fit it best, scaled 0.75-1.3 to it and set on the lowest
  ground under it; a piece no house fits is a grey box. A concrete collider either way. A box of two storeys or
  more (5 m) that looks like a block of flats has façades instead: windows with roller shutters, balconies and a
  ground floor of shops and doorways, in ochre, off-white or salmon plaster (one per building, by its place). Where
  the land cover has towns (Catalonia), only in a town (old town, Eixample, residential areas: not farms or
  industrial estates) and up to 30 m high; elsewhere 6-25 m deep, up to 19 m high and not a tower. The atlas is drawn
  by the export (`render/facades.dds`, about 0.7 MB in the installed stage; no game pixels).
- **Ground cover** (`ground_cover`): where the ground is free of trees and buildings, low vegetation points (under
  0.6 m, or the land cover's grassland) are grass, those 0.6-3 m shrubs, and bare, steep, rough ground rock. Grass
  is drawn within `cover_band_m` of the road, as dense as `grass_density`, and on the open verge (4 m, not across
  side roads) with the game's grass tufts (dry in the mediterranean palette, green elsewhere) and low plants among
  them (herbs, flowers, creepers; under the trees' crowns leaves and twigs, the flat ones laid on the slope). As in
  the game's own stages: in zones beyond the edge (a denser band of short, flattened grass and litter in the first
  2.5 m, sampled twice as finely, clumps and debris to 6 m, taller grasses to `cover_band_m`, one big sparse grass past it to
  `max_distance_m`), each plant at the game's size for it (many 2-6 times the mesh); a plant too close to the road
  made smaller to clear it, and none on a ditch's verge or on a side road's asphalt. Shrubs within
  `max_distance_m` with the game's boxthorn, both without a collider (decor) and at most 9,000 and 120; loose stones
  on rock, at most 1,500 (by reference: 200,000 grass clumps, which the builder fades out 100-150 m from the camera ([objects] cover_cull_m), 3,000 bushes, 5,000 stones). The terrain's triangles on rock become surface code `GroundRock` (`PM_SurfaceRock`, drawn with a rock
  texture).
- **Clearance**: no tree's, building's, tuft's or stone's plan footprint comes within `clearance_m` (never under
  0.30 m) of the road's edge (the built centre line and its edges, as the roadside's). A tree too close is turned,
  then made smaller (down to 60 %), else left out; a building loses the strip facing the road, else is left out.

The objects go in the IR's `objects` with the roadside's ([stage-ir.md](stage-ir.md)). The point cloud is read
whole tile by tile (ICGC: about 350 MB per 1 km sheet), cached in the project's `_cache/lidar/` folder: stages that pass
near each other download a sheet once (a stage's own `build/pointcloud/cache` from before is moved in at its next
build).

### `[rally]` (optional, on by default)

The rally day along the stage: signs, tape, vehicles, spectators, chicanes (the app's 3 · Props, Rally day;
`core/rally.py`). Without the table, or without `objects`, the build places it by the rules.

```toml
[rally]
max_spectators = 80
seed = 4
objects = [
  { kind = "start", at = [1.1519741, 41.2304537], heading = 148.5 },
  { kind = "tape", line = [[1.1494043, 41.2325004], [1.1496162, 41.2323591]] },
  { kind = "bale_right", at = [1.1496630, 41.2325357], heading = 132.0 },
]
```

| key | default | meaning |
|---|---|---|
| enabled | true | false: nothing of it is built |
| radio_every_m | 2000 | a radio point at least this often, 500 to 10000 m (RFEDA: 2 km) |
| max_spectators | 150 | at most this many spectators, in groups of 4 to 15; 0 to 1000, 0: none. Fewer where there is no safe place |
| seed | 1 | where the groups of spectators go (the same seed, the same places); 0 to 999999 |
| marshals | false | a prototype: the game's own marshals (Hafren South's 14) at the start and at the stop zone, moved to this road by the builder (`gen-ir-spec.ps1 -Marshals`, `builder/docs/ir-stages.md`), with `enabled`. Put in at the install, not in the Stage IR: a change needs installing again (7 · Install shows it), not building |
| objects | by the rules | everything placed, at most 5000: the app writes the whole list on the first change made on the map, and from then on the build uses it as it is (an empty list: nothing). Delete the key to go back to the rules |

An object has `at` (lon, lat) and `heading` (degrees clockwise from north: where a sign is read from, a vehicle's nose, a
person's face); a `tape` has a `line` of two points or more, and the build puts its poles (at each point and every 4 m
at most: the plastic pole on tarmac, the wooden stake in the ground).

| kinds | by the rules |
|---|---|
| start, time_control, zone_end, finish_warning, finish, stop_3, stop_2, stop_1, stop | on both sides of the road, facing the drivers: the clock 25 m before the start, the end of the control 25 m after it; the flying finish with its warning 100 m before; the STOP at `[timing]`'s stop (else 130 m after the finish) with the boards of three, two and one stripe 150, 100 and 50 m before it, closer together when there is less room |
| radio_point, radio_warning, medical_point, medical_warning | radio at the start, the finish and every radio_every_m; medical at the start and, from 15 km on, one per 15 km; those on the way warned 100 m before |
| tape, plastic_barrier, no_public | each side road closed 3 m from the stage's edge, barriers behind the tape, a sign at its ends; the outside of bends under 45 m of radius, where there is ground to stand on; the front of each group of spectators |
| ambulance, intervention_car, service_car | an ambulance and the intervention car by the start's medical point, an ambulance at each other one: level ground 6 to 14 m from the edge, at a side road when there is one. service_car: by hand |
| spectator | 25 m from the edge at the road's level, 10 m when 1 m above it, 3 m when 2 m above; never below the road, outside a bend under 120 m of radius, within 100 m after a crest, in a side road, among trees or on ground steeper than 1 in 2 |
| bale_left, bale_right, chevron_left, chevron_right, cone, hay_bale | by hand only: chicanes and bales, anywhere, on the road too. The bales' arrows point left or right as a driver sees them |

The signs along the road stand beside it where the ground is level with it (within 0.15 m of its edge, no ditch), at most
10 m from where they belong; where it is not, on the asphalt, at its edge. Everything, placed by the rules or by hand,
stands on the ground as built (the collision mesh: ditches, verges and road included), and what has a flat foot lies on
its slope.

As in the game's own stages, the bales and vehicles are solid; signs, cones, plastic barriers and the tape's poles are
loose, so the car knocks them over, and the tape between the poles waves and breaks. The car goes through people. What
the rules had no room for is in the app's panel and the build's log. They are a help to dress a stage for the game, not
a safety plan.

### `[native_ground]` (optional, off unless enabled)

The ground in the game drawn with the game's own tiling textures instead of the aerial imagery (the app's
2 · Terrain, Ground look; `native_terrain_texturing.py`). Only the look: heights, triangles and what the car drives on
stay the same, so a change needs no new build, only installing the stage again (7 · Install says it is out of date).

```toml
[native_ground]
enabled = true
# grass = "green"          # open ground: green (Wales, Monte Carlo), dry (Greece, Wales), lush (Alsace), mossy (Wales)
# dirt = "soil"            # banks: soil (Greece, Monte Carlo), light (Monte Carlo), mud (Alsace)
# rock = "warm"            # the steepest faces: warm (grey), lichen (grey-brown)
# verge = "gravel"         # the strip beside the road: gravel (Wales), pebbles (Greece)
# tile_scale = 1.0         # every texture drawn this much larger (0.25-4; the app: 0.5-2)
# dirt_slope_deg = 35      # ground at least this steep is dirt,
# rock_slope_deg = 55      # ... at least this steep rock (steeper than dirt)
# patch_m = 20             # a class's textures (e.g. two grasses) mixed in patches about this wide (5-200)
# seed = 1                 # which texture goes where
```

Install passes it to the builder (`gen-ir-spec.ps1 -NativeGround`, the builder's `config/native-ground.toml`,
[ir-stages.md](../builder/docs/ir-stages.md)): each terrain triangle of the collision ground is drawn by its surface
code (the verge), its slope or as grass, with box-projected UVs (no stretching on banks or cuttings). The aerial
imagery is still fetched and baked (the menu's top-down view, the app's 3D view); the game's ground no longer shows it.
The lined ditches, rock found by the scenery, the gravel edge strip and the painted lines keep their own textures.

### `[terrain]`, `[[links]]`, `[export]`, `[install]`

| Table | |
|---|---|
| `[terrain]` | `crs` (working CRS, metres; default: the official CRS of the location's country, e.g. EPSG:2154 in France, else the terrain provider's at the start of the line, else the UTM zone), `resolution` (DTM cell size), `margin` (fetch area around the line), `sources` (provider per data kind) |
| `[[links]]` | `title`, `url`: reference pages about the real stage, carried into the exports, never fetched |
| `[export.package]` | optional, off unless present: the stage package for the Blender viewer. `id`, `road_width` (fallback) |
| `[export.stage_ir]` | `id`, `surfaces` (mesh material → surface code overrides), `[[variants]]` (`full`, sections, `fit_host`) |
| `[install]` | no longer written. An older file's `road_look` (one look per surface kind, `{ Tarmac = "alsace_dark", Gravel = "wales" }`, or one look `"greece"`, which meant gravel only) is moved into the stretches' `look` on load ([Road looks](#road-looks)): each stretch without one takes its kind's |

## Placement and checks

Timing and surface points are stored as coordinates, so they stay where they are when the line is refined. Each
build projects them onto the line.

The build stops when:

- a point is more than **30 m** from the road;
- the timing points are out of order: start < split < split < finish < stop;
- there is less than **80 m** of road before the start, or less than **15 m** after the stop;
- `splits` has one entry, or more than two.

Unknown keys and leftover `TODO` values are rejected.

## From the deprecated format

Files with `schema = "acr-map-generator/stage"` are refused with a pointer to this section. To convert one:

| Deprecated | Now |
|---|---|
| `schema = "acr-map-generator/stage"` | `schema = "acrmg/stage"` (`version = 1`) |
| `[stage] country`, `region`, `location` | `[location] country`, `name`, `id` |
| `[stage] display_name` | `[stage] name` |
| `[stage] surface = "asphalt" / "gravel" / "gravel_loose"` | `[route] surface = "TarmacSmooth" / "GravelHard" / "GravelFine"` |
| `[[route.surfaces]] from_km, to_km, surface` | `[[route.surfaces]] surface, lat, lon` at each change (and one back to the main surface after the stretch) |
| waypoints from start to finish | a line from the line start (run-up included) to the line end, in the stage's route file; `[timing] start` / `finish` if they are not the ends |
| `route.length_km` (reference length) | `route.length_km` = published timed length |
| `[reference]` (e.g. `rally_maps`) | removed; use `notes`, `[event]` and `[[links]]` |

The Corsica example ([`examples/corsica/ss8/ss8.toml`](../examples/corsica/ss8/ss8.toml)) was converted this way. Its
line ([`ss8.route.geojson`](../examples/corsica/ss8/ss8.route.geojson)) is the centre line its waypoints built.
