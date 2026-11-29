# Stage file format (`acrmg/stage` version 1)

A stage is one TOML file, `stages/<id>.toml`. The file name is the stage id (lowercase letters, digits,
underscores). The models in `src/acr_map_generator/core/stage.py` are the source of truth; this page explains them.
Make a file with `import-route <id> <route file>` ([route-import.md](route-import.md)) or `new <id>` (copies
[`stages/_template.toml`](../stages/_template.toml)), then `validate <id>`.

The format is ACRMG's own and follows **Assetto Corsa Rally's** own structure: a menu location, a stage, three timed
sectors and a stop zone. Surfaces use ACR's physical material names. It replaces an earlier format that was
modelled on rally-maps.com stage pages (see [From the deprecated format](#from-the-deprecated-format)).

## How it maps to ACR

| Stage file | ACR |
|---|---|
| `[location]` | `DT_TracksLocations` row: menu location, country, surface category |
| `[stage]` | `DT_Tracks` / `DT_TracksVariants` row: the stage's menu name |
| `[timing] start` | `RaceSector0`: start line; the car waits and the start trigger stands just before it |
| `[timing] splits` | `RaceSector1`, `RaceSector2`: ACR always has three sectors, so two splits |
| `[timing] finish` | `RaceSector3`: flying finish |
| `[timing] stop` | `BC_EndSequenceTrigger`: stop zone, stop marshal, post-race camera |
| `route.surface`, `[[route.surfaces]]` | physical materials `PM_SurfaceTarmacSmooth`, `PM_SurfaceGravelHard`, `PM_SurfaceGravelFine` |
| (computed) | `Length`, `Elevation`, `ElevationAtStart`, `AverageRoadWidness`, `StartLocation`, the surface mix and the three `Sectors[]` |

Values ACR shows in the menu are measured at build time from the LiDAR road, not typed in.

## Example: route file to stage file

The route file [`examples/lozere_maurines.kml`](../examples/lozere_maurines.kml) has one folder per stage, as
drawn in Google Earth: the folder names the stage, the line in it is just `route`, and the placemarks need no stage
code (shortened):

```xml
<Folder><name>SS1 Maurines</name>
  <Placemark><name>route</name>         <LineString><coordinates>3.1020524,44.8677097,0 ...</coordinates></LineString></Placemark>
  <Placemark><name>GravelFine</name>    <Point><coordinates>3.1020524,44.8677097,0</coordinates></Point></Placemark>
  <Placemark><name>start</name>         <Point><coordinates>3.1012628,44.8676445,0</coordinates></Point></Placemark>
  <Placemark><name>TarmacSmooth</name>  <Point><coordinates>3.0928984,44.8660435,0</coordinates></Point></Placemark>
  <Placemark><name>split</name>         <Point><coordinates>3.0875086,44.8676926,0</coordinates></Point></Placemark>
  <Placemark><name>split</name>         <Point><coordinates>3.0850395,44.8782850,0</coordinates></Point></Placemark>
  <Placemark><name>finish</name>        <Point><coordinates>3.0855985,44.8851119,0</coordinates></Point></Placemark>
  <Placemark><name>stop</name>          <Point><coordinates>3.0840193,44.8853474,0</coordinates></Point></Placemark>
</Folder>
```

`uv run acr-map-generator import-route lozere_maurines examples/lozere_maurines.kml` turns it into
[`stages/lozere_maurines.toml`](../stages/lozere_maurines.toml) (shortened; comments mark who filled in what):

```toml
schema = "acrmg/stage"
version = 1
notes = "..."                      # by hand

[location]                         # by hand
id = "lozere"
name = "Lozère"
country = "FR"

[stage]
name = "Maurines"                  # import: stage name after the stage code (folder "SS1 Maurines")
title = "SS1 Maurines (example)"   # import: folder name (edited by hand)

[event]
code = "SS1"                       # import: first word of the folder name

[source]                           # import
file = "lozere_maurines.kml"
line = "SS1 Maurines"
imported = 2026-11-29

[route]
roads = ["D 413", "D 13"]          # import: OSM refs along the matched route
length_km = 4.41                   # by hand: published timed length
surface = "GravelFine"             # import: 'GravelFine' at the line start

[[route.waypoints]]                # import: OSM road nodes (line start, line end)
name = "line start (Chemin des Espagnols)"
lat = 44.8677097
lon = 3.1020524

[[route.waypoints]]
name = "line end (Rue du Champ Grand)"
lat = 44.8856526
lon = 3.0831990

[[route.surfaces]]                 # import: 'TarmacSmooth'
surface = "TarmacSmooth"
lat = 44.8660435
lon = 3.0928984

[timing]                           # import: 'start' / 'split' x 2 / 'finish' / 'stop'
start = { lat = 44.8676445, lon = 3.1012628 }
splits = [
  { lat = 44.8676926, lon = 3.0875086 },
  { lat = 44.8782850, lon = 3.0850395 },
]
finish = { lat = 44.8851119, lon = 3.0855985 }
stop = { lat = 44.8853474, lon = 3.0840193 }

[terrain]                          # template defaults
crs = "EPSG:2154"

[export.package]                   # by hand
id = "Maurines"

[export.stage_ir]                  # template: the stage id
id = "lozere_maurines"
```

## Who fills in what

| Field | Filled by | From |
|---|---|---|
| `[route] roads`, `[[route.waypoints]]` | `import-route` | the line, matched to OSM roads |
| `[route] surface`, `[[route.surfaces]]` | `import-route` | `<code> TarmacSmooth / GravelHard / GravelFine` placemarks (or `--surface`) |
| `[timing]` | `import-route` | `<code> start / split / finish / stop` placemarks |
| `[source]` | `import-route` | the file and the stage's folder or line name |
| `[stage] name`, `title`; `[event] code` | `import-route` (new file only) | the stage's folder name (or line name) `<code> <place>` |
| `[location]` id, name, country | **you** | the menu location (the importer cannot know it) |
| `[location] surface` | you, optional | default: measured |
| `[event]` name, year, date; `notes`; `[[links]]` | you, optional | |
| `[route] length_km` | you, optional | the published timed length, for comparison |
| `[export.package] id` | **you** | package folder name |
| `[terrain]`, `[export.stage_ir]` | template | edit only to change the CRS, margin, IR id or variants |
| length, elevations, width, surface mix, sectors | the build | measured from LiDAR, never in the file |

Running `import-route` again on an existing stage replaces only `[route]`, `[timing]` and `[source]`, so your
fields stay. A new stage file keeps `TODO` in the "you" fields until you fill them in; `validate` lists them.

## Tables

### Top level

| Key | |
|---|---|
| `schema`, `version` | `"acrmg/stage"`, `1` |
| `notes` | free text about the real stage; never used for geometry |

### `[location]`: the menu location

| Key | |
|---|---|
| `id` | lowercase id; `locations/<id>/` holds its logo and tile ([menu-images.md](menu-images.md)) |
| `name` | menu name, e.g. "Lozère" |
| `country` | ISO 3166-1 alpha-2, e.g. "FR" |
| `surface` | optional menu category: `Gravel`, `Tarmac` or `Snow`. Default: the longer of Gravel / Tarmac over the timed length |

Stages with the same location are listed together.

### `[stage]`

| Key | |
|---|---|
| `name` | menu name: places only, no event trademarks |
| `title` | internal name, may mention the event |

### `[event]` (optional)

The real event: `name`, `year`, `code` (stage code, e.g. "SS1"), `date`.

### `[source]` (written by `import-route`)

Where the route came from: `file` (file name only, never a local path), `line` (the line's name), `imported`
(date), `note`.

### `[route]`

| Key | |
|---|---|
| `roads` | OSM `ref`s the route follows, preferred by the router |
| `length_km` | optional published timed length (start to finish); the route step prints the difference |
| `surface` | surface at the line start, one of the surfaces below, e.g. `TarmacSmooth`, `GravelHard`, `GravelFine` |
| `[[route.waypoints]]` | `name`, `lat`, `lon`, `link`. In driving order: the line start, junctions where the route could go another way, the line end. `link = "road"` (default): snapped to an OSM road node and reached along OSM roads. `link = "line"`: used where it is and reached by a straight line, for stretches OSM has no road for (the LiDAR centreline step still finds the road there) |
| `[[route.surfaces]]` | `surface`, `lat`, `lon`, `note`: the surface **from this point on**, until the next change |

The route runs from the **line start**, where the road begins in the game, to the **line end**. The road before
the start line is the run-up, and the road after the stop is what is left of the road. Waypoints snap to OSM road
nodes. `import-route` writes exact nodes.

Surfaces are ACR's registered physical materials (`PM_Surface<name>`), named as the game names them. The table is
`src/acr_map_generator/core/surfaces.py`; which stock stages use which, and every material in the game, are on the
wiki page [Surfaces](https://github.com/icq4ever/ACRMapGenerator/wiki/Surfaces).

| Value | Menu category | Co-driver call | Used by the stock stages |
|---|---|---|---|
| `TarmacSmooth` | Tarmac | `OnAsphalt` | Alsace, Monte Carlo, the tarmac stretch of Greece Elatia |
| `GravelHard` | Gravel | `OnGravel` | Wales (Hafren North, Hafren South) |
| `GravelFine` | Gravel | `OnGravel` | Greece (Elatia, Loutraki) |
| `Concrete`, `Cobblestones` | Tarmac | `OnConcrete`, `OnAsphalt` | none as a road |
| `Sand`, `Rock`, `Grass`, `GrassGreece`, `GrassWales`, `GrassFinland` | Gravel | `OnGravel` | off the road (Rock: Greece Loutraki) |
| `SnowSweden`, `DeepSnowSweden`, `SnowBankSweden`, `DeepSnowLivigno`, `IceLivigno` | Snow | `OnSnow` / `OnIce` | Sweden (Fredriksberg) |

For a gravel road choose by the stock stage it is like: Welsh forest roads → `GravelHard`, Greek roads → `GravelFine`.

### `[timing]`

Points as `{ lat, lon, note }`. Every key is optional.

| Key | Default when missing |
|---|---|
| `start` | 80 m after the line start |
| `splits` | none or two; none = at 1/3 and 2/3 of the timed length |
| `finish` | 150 m before the line end |
| `stop` | the game's distance after the finish (the host stage's) |

At build time the start is moved forward to the first spot with 30 m of straight, level (< 5 %) and wide
(≥ 5 m) road on both sides, because ACR's start procedure doesn't trigger on a bend. This changes the timed length.
With a `start`, the whole road from the line start is kept. Without one, 80 m of run-up are kept. With a `stop`, the
whole road to the line end is kept; without one, 150 m after the finish.

### `[terrain]`, `[[links]]`, `[export]`

| Table | |
|---|---|
| `[terrain]` | `crs` (working CRS, metres), `resolution` (DTM cell size), `margin` (fetch area around the waypoints), `sources` (provider per data kind) |
| `[[links]]` | `title`, `url`: reference pages about the real stage, carried into the exports, never fetched |
| `[export.package]` | `id`, `road_width` (fallback) |
| `[export.stage_ir]` | `id`, `surfaces` (mesh material → surface code overrides), `[[variants]]` (`full`, sections, `fit_host`) |

## Placement and checks

Timing and surface points are stored as coordinates, so they stay where they are when the route or the centreline
is rebuilt. Each build projects them onto the LiDAR centreline.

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
| waypoints from start to finish | waypoints from the line start (run-up included) to the line end; `[timing] start` / `finish` if they are not the ends |
| `route.length_km` (reference length) | `route.length_km` = published timed length |
| `[reference]` (e.g. `rally_maps`) | removed; use `notes`, `[event]` and `[[links]]` |

`stages/tdc1998_ss8_muracciole_noceta.toml` was converted this way. It keeps its waypoints and builds the same
route, gates and timing.
