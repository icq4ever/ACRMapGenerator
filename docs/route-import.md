# Route import

`import-route` writes a stage's route, timing points and surface changes from a route file, so you don't have to
pick coordinates by hand. How to draw the file (lines, placemark names) is on the wiki page
[Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files). The stage file it writes is described
in [stage-format.md](stage-format.md), with an example from route file to stage file
([`tests/fixtures/la_fauge/la_fauge.kml`](../tests/fixtures/la_fauge/la_fauge.kml), folder `SS1` (description `Maurines`) → [`tests/fixtures/la_fauge/ss1/ss1.toml`](../tests/fixtures/la_fauge/ss1/ss1.toml)).
Stages go in the location's project: `<project>/<stage>/<stage>.toml` and its route file `<stage>.route.geojson`,
whose line the build follows as the road ([projects.md](projects.md)); in the app, New project (from a route file) makes the project.

```
uv run acr-map-generator import-route --all lozere.kml               # every stage of the file: lozere/ss1/ss1.toml, ...
uv run acr-map-generator import-route lozere_ss1 lozere.kml --pick SS1  # one stage, into lozere/ss1/ss1.toml
uv run acr-map-generator import-route --all lozere.kml --dry-run     # print the stage files, write nothing
```

**One file is one location, one folder is one stage**, as in the game's menu (a location such as Wales lists its
stages):

| Route file | Game | Example |
|---|---|---|
| the file (its document name) | location | `Lozère` |
| a folder | stage | `SS1` with the description `Maurines` (or the name `SS1 Maurines`) |
| the line in the folder + its placemarks | the road (as drawn), timing, surfaces | `route`, `start`, `GravelFine` |

`--all` imports every folder as `<location>/<stage code>/<stage code>.toml` in the projects folder (stage id
`<location>_<stage code>`) and, for a new location, writes its project file `<location>.acrmg`: the name from the file's document name (or `--location`), the id
from that name (or `--prefix`), the country from the position where it can (France) or `--country`. A line without
any placemark is taken for a liaison and skipped. An existing project file is kept, and existing stage files keep
their `[stage]` and the rest; only `[route]`, `[timing]`, `[junctions]` and `[source]` are replaced. One stage
(`import-route <id> <file>`) goes to the location folder its id starts with.

## Formats

| Format | Read | Typical source |
|---|---|---|
| GPX (`.gpx`) | tracks (`trk`/`trkseg`), routes (`rte`), waypoints (`wpt`) | BRouter, GraphHopper, Komoot, Garmin, Strava, a GPS recording |
| KML (`.kml`) | `LineString`, `gx:Track`, `Point`, also inside `MultiGeometry` and folders | Google Earth, Google My Maps, uMap |
| KMZ (`.kmz`) | the KML inside (`doc.kml`, else the top-level `.kml`) | Google Earth, Google My Maps |
| GeoJSON (`.geojson`, `.json`) | `LineString`, `MultiLineString`, `Point`, `GeometryCollection` | uMap, geojson.io, overpass turbo, QGIS |

GeoJSON must be WGS84 lon/lat (RFC 7946). A file in another CRS is refused. Heights, timestamps, descriptions and
styles are ignored. Files over 64 MB are refused.

## Lines and placemarks

- **Every line is a stage**, drawn in driving order from where the road begins (the **line start**, 80+ m before the
  start line) to past the stop (the **line end**). Its name is `<stage code> <place>`, e.g. `SS1 Maurines`.
- With several lines, choose one with `--pick` (stage code such as `SS1`, the full name, or the 1-based number
  from the list the command prints). Parts of one GPX track or GeoJSON MultiLineString are joined (within 50 m;
  a part drawn the other way is flipped).
- **Placemarks** belong to the line whose stage code they start with: `SS1 start`, `SS1 TarmacSmooth`. When the file has
  one line, names without the code count too, and so do names in a **KML folder** that holds a single line (one
  folder per stage in Google Earth; Google My Maps layers are folders). Then the **folder** names the stage
  (`SS1 Maurines`: stage code `SS1`, name `Maurines`; or the folder `SS1` with the description `Maurines`) and the
  line can be called anything, e.g. `route`. `--pick` also takes the folder name. Every word after the code must be one of these (case does not
  matter):

  | Words | Meaning |
  |---|---|
  | `start`, `ss` (`départ`) | start line |
  | `split` | split (none or two) |
  | `finish`, `ff` (`arrivée`) | flying finish |
  | `stop`, `stop control` | stop zone |
  | `TarmacSmooth` | tarmac from here on |
  | `GravelHard` | gravel from here on (like Wales) |
  | `GravelFine` | fine gravel from here on (like Greece) |
  | `Rock` | rock (a gravel-type surface) from here on |
  | `SnowSweden`, `DeepSnowSweden`, `SnowBankSweden`, `DeepSnowLivigno`, `IceLivigno` | snow or ice from here on |
  | `Concrete`, `Cobblestones` | concrete, cobblestones from here on (see below) |
  | `Grass`, `GrassGreece`, `GrassWales`, `GrassFinland`, `Sand` | grass, sand from here on (not for a road) |

  All 16 are ACR's own surfaces; [stage-format.md](stage-format.md) lists their menu category, co-driver call and
  which stock stages use them. Not every one suits a road: the game treats `Concrete` as a kerb (keep it to short
  stretches), `Cobblestones` looks unfinished in 0.7, and grass and sand are marked "not a valid track".

  Surface names are exactly the stage file's (ACR's physical materials); there are no aliases such as `tarmac` or
  `loose`.

  Surface placemarks are optional: without any, the surfaces come from OSM (tarmac and gravel, see step 6 below).
  Mark them where OSM is wrong or where you want the other gravel.

  A surface word can be followed by a **look**: the road's look in the game from here on, one of the game's own
  stages' for that surface's kind or a dirt road (`GravelHard wales`, `TarmacSmooth alsace_dark`, `GravelFine elatia`). Tarmac:
  `montecarlo`, `alsace`, `alsace_dark`, `greece`; gravel: `wales`, `greece`, `elatia`,
  and as dirt roads `dirt`, `dirt_stony`, `dirt_dark`, `dirt_red` (`GravelFine dirt`); snow: `vargasen`. The look
  is only how the road is drawn: it drives as its surface. Without a look the stretch takes its kind's own (the
  builder's: Monte Carlo's asphalt; Hafren's gravel, or Loutraki's for a stage that is mostly `GravelFine`). Only
  `TarmacSmooth`, `GravelHard`, `GravelFine` and `SnowSweden` take a look. A placemark that repeats both the
  surface and the look before it is left out.

  A timing word and a surface word can share a name (`SS1 start GravelHard`). Other placemarks are listed as
  "not used" and ignored, so notes on the map are fine.
- **Sub-folders of a stage folder (KML):** `route` holds the stage's line and placemarks, as if they were in the
  stage folder itself. `sideRoads` holds the **side roads** at its junctions, one line each from the junction to
  where the road is taped off (the drawn length is the tape; either direction). They are not stages; they go to the
  stage file's `[junctions]`. Folder names are matched ignoring case, spaces, `_` and `-`. A stage without a
  `sideRoads` folder gets its side roads from OSM at build time. The app (Route) fills a stage without the folder
  from OSM and shows them, again when its line changes, until they are edited or saved; Save writes the folder into the
  file. A side road's surface is the last word of its
  name (`Chemin du Col GravelHard`). A **polygon** in `sideRoads` named with a length (`150 m`) is a zone: the side
  roads whose junction is in it reach that length (the app traces them along OSM; Z draws one).
- **No line, or `--points`:** the points in file order are the route (start, via points, finish). The roads
  between them are the shortest, so put a point wherever the route could go two ways.
- `--reverse` drives the line the other way. Surface placemarks mean "from here on" in the drawn direction, so a
  reversed stage usually needs its own placemarks.

## What it does

1. **Roads.** OSM roads around the line (1 km margin, or the stage's `[terrain] margin`) are fetched from Overpass
   into `<stage>/build/import/`. `--roads <file.geojson>` uses a file instead (OSM roads in the working CRS, e.g.
   `<stage>/build/roads/overpass.geojson`).
   In the app, selecting a stage does this when its roads are not there yet. A band over the map says so, for how
   long and what the server last said (busy servers are tried again, then the next one); the download runs beside
   the edits, so the line, the placemarks and the rest can be edited meanwhile, and the line is matched once the
   roads are here.
2. **The line is the road.** The build uses the line as the road's centre line as it is: it is not snapped to OSM
   or smoothed, so draw it along the road (the app's Route step follows OSM roads while you draw; Build refines the
   line on the terrain, the point cloud and the aerial imagery).
3. **Matching.** For what OSM knows about it, the line is matched to the road graph (OSM roads, tracks, and also
   paths and bridleways, which rallies sometimes open). Each road costs its length, plus more the further it is from
   the line, and the match passes the road node nearest the line every 200 m, so a line that crosses itself or
   passes a junction twice keeps its loops. Roads more than 150 m from the line are not used. Short out-and-back
   spurs are removed. Where the line is more than 60 m from any OSM road for 100 m or more, there is no OSM road to
   match: those stretches have no road name or OSM surface.
4. **Roads list.** The OSM `ref`s the line follows for at least 100 m become `route.roads`, in order.
5. **Placemarks.** Each one is projected onto the line and checked (below). Timing points go to `[timing]`.
6. **Surfaces**, in this order:
   - **Surface placemarks**, if the stage has any: they decide everything. One within 25 m of the line start sets
     `route.surface` (without one, OSM's surface at the line start, see below; with `--surface`, that one); the
     others become `[[route.surfaces]]`. Where they say
     tarmac and OSM says gravel (or the other way round) for 50 m or more, the import warns, for a second look.
   - Else **`--surface`**: one surface for the whole stage.
   - Else **OSM**: each road's `surface` tag (asphalt, concrete, sett … → tarmac; gravel, compacted, unpaved,
     dirt … → gravel), or without one its type (`track`, `path`, `bridleway`, `footway` → gravel, unless
     `tracktype=grade1`; every other road → tarmac). Tarmac is `TarmacSmooth`, gravel `--gravel` (default
     `GravelHard`). Stretches under 50 m join the one before; stretches with no OSM road keep the surface before
     them. Each change is written with its reason, e.g. `note = "OSM: Chemin des Espagnols (highway=track), 0.00 km"`.
7. **Stage file.** `[route]` (with its surfaces), `[timing]` and `[source]` are replaced, together
   with the comments right above them. The `length_km` line and the rest of the file are kept. If
   the stage file doesn't exist it is made from the template: `[stage] name` and `title` and `[event] code`
   come from the line name; the working CRS is the country's at the start of the line (or `--crs`); the
   other TODOs are left for you. The stage's route file (`<stage>.route.geojson`: the line, the placemarks, the
   side roads) is written beside it. `--crs` changes the working CRS of a stage that exists too.

It prints how close the line is to OSM's roads (95th percentile and maximum), its length, the roads in order with
their km and each placemark with its distance along the line. It also writes two check views
to `<stage>/build/import/`, also with `--dry-run`:

- `route.png`: OSM roads (grey), the line (red dashes), the roads it was matched to (blue) and the
  placemarks (timing blue, splits red, surfaces amber). No terrain needed.
- `route.html`: the same on OpenStreetMap tiles, to open in a browser (the browser loads the tiles).

## Checks

The import fixes what it can and says so; it stops only where it cannot tell what was meant.

It stops when:

- a placemark is more than **30 m** from the line;
- the timing placemarks are out of order: start < split < split < finish < stop;
- `start`, `finish` or `stop` appears twice, or there are more than two `split`s.

It fixes, with a warning:

- **Short run-up** (less than **80 m** of line before `start`): the build moves the start forward. Draw the line
  further back to keep the start where it is.
- **Short end** (less than **15 m** after `stop`, or **150 m** after `finish` when there is no `stop`): draw the line
  further on.
- **One `split`:** ignored; the build puts two at 1/3 and 2/3 (a stage of two sectors is not built yet).
- **More than 5 `split`s:** kept, with a warning: the game's own stages have at most 5 (6 sectors), and more has
  not been checked in the game yet (#209). Two to five splits need no warning.

It also warns about surface stretches shorter than 50 m and a placemark with the stage's code but an unknown
name. A surface placemark that repeats the surface before it changes nothing and is left out, without a warning
(handy when you are not sure where a surface starts). The build checks the timing again on the line and moves the
start forward to a straight, level spot.

Other things to look at:

- **Line far from OSM's roads** (`<-- the line is up to ... m from OSM roads`): the line runs where OSM has no road,
  or the match took a parallel road: road names and OSM surfaces may be off there. Look at the "along" line and the
  check views.
- **Disconnected roads:** an OSM gap (missing link, a barrier mapped as a break) near the line. Fix OSM, or use
  `--points`.
- **U-turns:** a stage that turns back on the same road is folded into one pass (the out-and-back removal).
  A loop, or a junction passed twice, is kept.

## Where route files may come from

The line is stored (in the stage's route file) and the build follows it as the road, so it carries the rights of
where it came from: draw it yourself (in the app, along OSM roads, which is ODbL) or take it from a source that
allows it (your own GPS recording, OSM-based routing output). A line traced from Google Maps can't be used.
Put the page the route came from in `[[links]]`, as for any reference.

## Not yet

- Google My Maps share links (fetching the map's KML export directly).
- FIT and TCX files. Export GPX from the device software instead.
