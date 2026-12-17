# How it works

The methods behind each step, with the numbers measured on the first stage
(Muracciole – Noceta, Corsica, 16.5 km). For code structure see [architecture.md](architecture.md).

## The line

Each stage's line is in its route file. It is drawn in the app along OSM roads (Route) and refined on the LiDAR
terrain, point cloud and aerial imagery (Build), or imported. The build follows it through every vertex as drawn: it is the road. The
data (terrain tiles, canopy, point cloud, imagery, side roads) is fetched around it; while the line stays within
10 m of the line it was fetched around, nothing is downloaded again. Import prints the OSM surface tags along the
line as a suggestion for `[[route.surfaces]]`.

**A smooth curve through the vertices.** A line drawn along OSM roads is a polygon: on Perafort its vertices are 9-12 m
apart (up to 200 m on straights) and 67-248 of them per stage turn by more than 10° at once (up to 46° in 2 m on SS4),
so the road's edges and mesh had corners. The build follows a centripetal Catmull-Rom curve through every vertex (the
curve the app draws through moved vertices; `core/curve.py`): it passes through each vertex as drawn and rounds the
corners between them. A segment longer than 25 m is held straight but for 10 m at each end, or the curve leaves a long
straight beside a hairpin drawn as one corner by up to 10 m (SS2); with that, no point is more than 1.7 m off the
drawn line, 0.85 m on SS4. A vertex where the line turns back on itself (170° or more, both segments under 20 m: the
line goes out a few metres and straight back) is a slip of the drawing that folds the mesh, and is dropped (3 on
Perafort). On SS4 the curvature changes 6x less steeply (p95), the sharpest turn per 2 m went from 44° to 30°.

## Centreline (LiDAR)

Every 2 m the DTM is cut perpendicular to the line (±12 m, 0.5 m steps). Each candidate centre is scored by
how much a 4 m window around it looks like a road bed: level across (low cross slope) and planar (low residual).
A Viterbi pass picks the cheapest smooth sequence of offsets over the whole stage (max 1.5 m change per 2 m).

On SS8 the centreline sits on average 0.9 m from the OSM line (p95 2.5 m). The OSM line had >10% cross slope on
15% of samples, i.e. it often lay on the verge or the cut slope. The LiDAR centreline has 2.6%.

## Road width

The road deck (below) is extended sideways. On each side, the edge is the first offset where the DTM leaves it
by more than 10 cm on two consecutive samples (cut slope, ditch or drop-off). A side without an edge mirrors
the other side. The width is filtered along the road with a **25th percentile over 21 m**, then lightly smoothed,
because a road is only as wide as its narrow spots. A median filter spread narrow sections and was worse than a
fixed width. The centreline then moves to the middle of the measured road.

**Edges from the imagery: on unless turned off.** The measured edges are a guide: the edges drawn by hand (Route,
W) start from them, and a side not drawn keeps them. Imagery differs by region: on La Fauge SS1 (IGN, France) 40 %
of the image's edges looked like shadows, against 7-10 % on Perafort. A stage whose imagery does not help takes the
terrain's edges only with `[route] edges_from_imagery = false`.

**Shadows in the imagery.** Where the imagery shows a clear edge the road takes it. A tree's shadow across the road shows
as a sharper edge than the road's own: on Perafort SS1-SS4, with a shadow on the road side the image's edge was over
0.75 m inside the terrain's on 41-79 % of the sections (10-28 % in the sun). Catalonia has no canopy model, so nothing
told the road was under trees. A shadow keeps the colour of what it falls on and darkens it, grass and trees change it:
an edge with pixels of the road's colour (r, g, b / sum within 0.03) at under 0.6 times its brightness on 30 % of the
metres around it is a shadow's, and the terrain's edge is kept there (8 % of the edges on SS4). Without the colour test
70 % of the edges looked like shadows (dark green verges).

**A consistent road.** Each side measured on its own let the edges move apart, one in and the other out (an S in a
straight road), and the width changed by over 1 m in 10 m on 10-15 % of SS1-SS4, mostly where an edge switched between
the imagery and the terrain (9-19 times per km, up to 2.4 m at once). Now an edge moves from one source to the other
over 21 m, and the width and the road's middle are kept apart: the width is the median of 61 m and narrows or widens
by at most 0.5 m in 20 m (the narrow spots kept, ramped into), the middle is smoothed over 15 m. On SS4: width changes
over 1 m in 10 m 11.8 % -> 0, edges moving opposite ways 4.9 % -> 0.25 %, the middle's wobble (p95) 0.58 -> 0.25 m.

SS8: median 5.8 m (4.7–7.0 m). Road edges more than 20 cm off the 0.5 m DTM: 18% with a fixed 6 m, 2.9% measured.

**Road under trees.** Under a closed canopy few laser pulses reach the ground (on La Fauge SS1, 0.2 ground points
per m² on the road against 26 in the open), so the DTM there is interpolated and its flattest strip can be well off
the road. Where the canopy height model (IGN LiDAR HD MNH) shows trees over 3 m on at least half of the 6 m across
the OSM line, the search stays within 4 m of it with a stronger pull towards it. On the three La Fauge stages the
mean offset from OSM under trees went from 2.0–3.4 m to 0.5–0.8 m, and no covered sample is more than 4 m off.
The centreline file marks these samples (`under_trees`).

**Road seen in the point cloud.** In the open the terrain can be ambiguous too: a mown field beside the road is as
flat as the road. The classified point cloud (IGN LiDAR HD, COPC) has each point's laser **intensity**, and asphalt
reflects much less than grass. Along the whole route the build reads the chunks within 20 m of the road
(about 30 MB per km of road, at the service's 1 request per second; cached) and averages the intensity of ground,
last-return points into 0.5 m tiles. The search then favours a road-wide strip that is darker than *both* sides
(asphalt) or lighter than both (gravel); a field edge differs from one side only and earns nothing. On La Fauge SS1
the share of the centreline more than 4 m from OSM went from 14.3 % to 2.9 %, and at the field of issue #17 the
line moved from 6.3 m off onto the asphalt (0.7 m from OSM). The road showed in the intensity on 54 % of SS1; under
trees there are too few ground points (0.2 per m² against 26 in the open): the search ignores the intensity there,
and the app's Point cloud view fills those stretches from 2 m blocks, faintly, for reference only.

**The search only advises.** The line itself is the stage's line as drawn and refined; the LiDAR search (terrain,
canopy, point cloud as described above) is kept as a suggestion, shown in the app as a blue dashed line with the
stretches where it differs by more than 1.5 m. "Use" moves the line onto the suggestion in that stretch. The terrain
gives the heights, width, crossfall and bridges along the line. Reason: on La Fauge SS1 the terrain search moved the
line off a correct OSM road onto a mown field (issue #17), and a wrong automatic move is harder to notice than a
wrong line you can see and refine. Where the search cannot settle it (a road under trees, gravel next to dry grass,
a tight hairpin), the app lists the stretches worth a look (more than 4 m off with no road in the point cloud, no
road bed, under trees).

## Road profile: planar deck

The road surface is a plane per cross-section: **centre height + crossfall × lateral offset**.
- Centre height: DTM at the centreline, bridged (below), smoothed over 3 m along the road.
- Crossfall: least-squares slope of the DTM within ±2 m of the centre, clamped to ±10%, smoothed over 8 m.

Sampling each road row from the DTM independently left 30% of 10 m sections with road vertices >25 cm off a
flat cross-section (edges on cut slopes or drop-offs). With the deck: none, apart from one 4 m-radius hairpin
where the metric does not apply. Crossfall median 2.7%, p95 7%.

## Bridges and culverts

The DTM is bare earth: bridges are removed, so the road drops into the gap below them (up to 8.8 m on SS8).
Wherever the longitudinal grade between samples exceeds 25%, nearby steep steps are merged into one structure
and the profile is replaced by a straight span. Spans are recorded as `structures` (10 on SS8), and the same
height fill is applied to the road band of the terrain mesh. Max grade after repair: 10%.

## Fine terrain corridor

The base DTM (1 m) covers the stage area. The corridor step fetches 0.5 m DTM tiles (256 m, 2 m overlap) within
60 m of the route; `load_terrain()` layers them over the base. Centreline, width and mesh heights all sample
through it. SS8: 105 tiles, 28 M cells, ~6 min to fetch, cached afterwards.

The grid is 0.5 m whatever the provider. Where its own model is coarser (Wales and Estonia 1 m, Copernicus DEM
30 m: each terrain provider states it, `SourceInfo.res`) the corridor is that model interpolated, with no finer
detail, and the step's log says so (`warning: ... is a 30 m model: the corridor at 0.5 m interpolates it`).

## Land cover

Where a country's topographic map is read (Estonia), every 1 m cell within 280 m of the route gets a class: field,
meadow, forest, scrub, yard, wetland, or none (water, the road, other open land). The outlines are the map's
(`process/landuse.py`), drawn onto the grid by `process/ground_classes.py`; hedges and rows of trees, which are lines
there, are left out: too narrow for the ground's triangles in the game, they would show here and there only.

**A field's state is read from the aerial photo**, as the map only knows that it is a field: the median of its pixels, 5 m
in from the outline, so one field has one class and a shadow on it does not count. Green, or ripe and harvested; never
bare soil, which colour does not tell from ripe cereal. It is the state on the day of the photo, and a field the map has
as one while two crops stand on it gets one class. On Vissi SS1 (Estonia) 51 fields meet the corridor: 14 ripe or
harvested, 37 green, 5 of them not sure and one too small to tell. `index.json` keeps each field's colour and why.

The app's map shows the classes (Land cover, in Route and Terrain). The build puts them in the Stage IR
(`export/land_cover.py`) as one grid over the ground mesh, with two changes. Cells within 2 m of the drawn road have no
class, so that a field does not start at the road's edge. Areas under 30 m², a few triangles, go to what is around
them. On Vissi SS1 that is 2880 x 4256 cells, 115 KB. With `[native_ground] land_cover` the builder draws each class in
its own game texture ([stage-format.md](stage-format.md#native_ground-optional-off-unless-enabled)).

## Terrain mesh

Vertices:
- **Road band** (road + 1.5 m verge each side): 7 rows parallel to the centreline every 1 m, at offsets
  scaled by the local half width, so road edges are real mesh edges. Road rows take the deck height. Verge rows
  take the terrain height, so the verge blends from the deck edge into the terrain.
- **Banks** (Stage IR): where the ground just beyond the verge is steep or has a ditch, 7 more rows parallel to the
  centreline, 2 to 6 m beyond the road edge, in place of the grid, so a cut's face and crest follow the road instead
  of stepping along the grid. The terrain beside the road is averaged along it (1.5 m, never across it), all of it
  up to 6 m beyond the edge and none from 9 m; the trees and roadside objects stand on the same ground
  (`export/banks.py`).
- **Elsewhere:** a global integer grid whose spacing grows with distance from the road. Package: 1 m within 40 m,
  4 m to 200 m, 16 m beyond. Stage IR (lighter, see below): 1 m to 15 m, 2 m to 60 m, 4 m to 200 m, 16 m beyond;
  a stage whose terrain would exceed 3 M triangles (a long one) takes 8 m from 60 to 200 m, and its log says so.

The grid is global and tiles are 1024 m (a multiple of every spacing), so neighbouring tiles produce identical
edge vertices and the mesh is crack-free. Normals of shared edge vertices are summed across tiles, so there are no
shading seams. Each tile is Delaunay-triangulated, not with qhull's joggle (QJ): in a big tile that left gaps.
Triangles are classified by centroid distance to the centreline: `road_<surface>` (per surface stretch), `verge`,
`terrain`. Road found as an area takes the verge only where it goes on past its outer side (a side road's mouth, a
widening), and never a lined ditch nor the 6 m beyond the road's edge behind one, side roads' mouths apart.

That area (the surface step) is what the LiDAR's ground intensity shows as bright as the road, joined to it, within 7 m
of the line. Dry soil and rock can be as bright, so it must be level with the road too: more than 2.5 m from the line,
no steeper than 20°, and no further above or below the road at the nearest line point than 0.25 m plus 8 cm per metre
from the line. And fields can be as bright as a gravel road for kilometres: where three quarters of the ground 8 to 16 m
from the lines, further off than a road reaches, look like the road too (averaged over about 15 m), the intensity is not
used, and the road is its measured width. On Vissi SS1 (Estonia) that is all of it: the area was 14 m wide where the road
is 5 m.

SS8 package: 56 tiles, 1.75 M vertices, 3.47 M triangles. Road |mesh − DTM| median 1.5 cm, p95 7 cm.

## Distant scenery (vista)

A 25 m DTM ~5 km around the route (one WMS request) feeds one mesh. It uses a global grid of 16 m within 750 m of
the route, 32 m to 3 km and 64 m beyond, the base DTM where it exists, one Delaunay piece, and a 300 m
outward-facing skirt on the outer edge so its underside never shows sky. SS8: 15 × 13 km, ~318 k triangles,
peaks up to 2,196 m. The builder drops its triangles where the drawn corridor covers them whole (those across its edge
stay, their covered corners 1 m lower, so there is no gap between the two), so under the corridor (within 250 m less the
coarsest spacing of the exported part) the grid is 64 m: those triangles are never seen. The mesh is capped at
600,000 triangles; a route long enough to exceed it all the same takes the next step of a ladder (the 16 m band
narrowed to 500 m, then 350 m, then coarser grids), and the export says which. Perafort SS7 (34.8 km): 516,471
triangles on the usual grid, 602,893 before the corridor was made coarse.

## Start line

ACR's start procedure (countdown, start trigger) failed on a start placed in a 20° bend on a 4.3 m wide road.
Later starts without these conditions worked, so a `start` placemark is used where it is (the build warns when the
road there is not plain). Without one, exports move the start forward to the first spot with 30 m of road on either
side that is straight (≤ 0.75 m off the 60 m chord), level (< 5%) and wide (≥ 4.5 m), with at least 80 m of run-up
behind it.

## Pacenotes

Corners come from the centreline, smoothed with an 8 m Gaussian first: the LiDAR line's ±0.2 m jitter otherwise reads
as extra corners. Runs with a radius under 400 m over a ±5 m window that turn at least 5° become corners (200 m and 12°
in calls changed by hand before 0.10.0, which stay as they were): on the game's own stages this finds 98 % of the calls,
90 % of the 6s instead of 22 %. Gentle bends one way and the other, less than 20 m apart, are called as kinks, and the
gentlest bends flat; the game's authors call these 6 as often as flat. Severity
comes from sqrt(turn°) / min radius, with cut points calibrated against stock ACR calls; hairpins and squares are
detected separately. Corners less than 40 m apart are linked into one call, at most 4 per call, and none more than
150 m past the read point. The builder walks a call's corners along the built road, so a long chain drifts onto the
wrong bends. A straight of 40 m or more adds a distance call, and calls are read 90 m before the corner.

Crests and jumps come from the road's heights: the grade lost over 15 m either side, and a speed estimated from the
bends and the surface, give the share of its weight the car would lose there (v² · dg / (15 m · g)). From 0.40 it is a
crest, from 0.55 "jump, maybe", from 0.65 a jump. On the game's own stages this tells the called crests from the others
better than the shape alone, but the game's authors call few of them and by feel, so it is a first version to look
through, not a copy of theirs.

SS8 section, checked by the builder against the built road: the first version (10° minimum, unbounded chains) had
2 of 145 calls on the wrong bend, both in one 8-corner chain. Now there are 60 calls, 70 corners (at most 2 per call)
and 37 distances.

## Road surfaces

`[route] surface` is the surface at the line start, and each `[[route.surfaces]]` point changes it from there on
(placed on the centreline at build time). Road triangles are split into `road_<surface>` per stretch
(`road_TarmacSmooth`, `road_GravelHard`, ...), which map to IR surface codes (`TSD+`, `GD0+`, ...; see
[stage-ir.md](stage-ir.md)). The verge is `DB0+`, the terrain `GRS+`. The builder draws every surface code the IR's `surface_segments`
gives as road, however short its stretch.
