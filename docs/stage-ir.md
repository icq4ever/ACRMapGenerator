# Stage IR export

The hand-off to ACR. A Stage IR is one folder per stage in the intermediate format defined by
[acr-extrastages](https://github.com/cherrymcgerry/acr-extrastages) (`docs/stage-ir.md` there, schema
`acrxs/stage-ir` version 2). acr-extrastages' builder (`acr-ref stage-build`) turns it into an ACR mod:
baked physics (ACR's car physics reads a pre-baked collision asset, not mesh collision), gameplay cell,
menu registration and pak.

```
uv run acr-map-generator build <stage>                     # includes the stage_ir step
uv run acr-map-generator stage-ir <stage>                  # every configured variant
uv run acr-map-generator stage-ir <stage> --fit-host       # one-off: longest section fitting the host level
uv run acr-map-generator stage-ir <stage> --from-m A --to-m B
```

Output: `<project>/<stage>/stage_ir/<id>/` (in the stage's folder):

| File | When |
|---|---|
| `stage.json` | always |
| `collision.glb` | always: the physics ground, also drawn |
| `CREDITS.md` | always: who made the stage, the tool, the design's licence and the open data, for people (not read by the builder; [licensing.md](licensing.md#creditsmd-the-credits-that-go-with-a-stage)) |
| `render/vista.glb` | when the `vista` step has run |
| `render/ground_bake/` | when the `imagery` step has run (the aerial photo on the ground) |
| `render/land_cover/` | when the `ground_classes` step has made a map (only where a country's map is read: France, Estonia, Spain) |
| `render/objects.glb` | with `[roadside]` or `[scenery]`: one mesh per object template |
| `render/facades.dds` | when a building is drawn with façades (`[scenery]`) |
| `roadside.geojson` | with `[roadside]`: what was placed, for checking in a GIS or the app (not read by the builder) |
| `replay/cameras.json` | always, by the `replay_cameras` step that follows (not by `stage-ir` alone): the replay's cameras |
| `menu/<kind>.png` | when the stage has menu images ([menu-images.md](menu-images.md)) |

## What ACRMG writes

The builder reads (`StageBuild.Ir.Load`): `id`, `name`, `length_m`, `total_distance_m`, `centreline` with one gate
per point, `timing` (type, gate, distance), optional `triggers`, and `collision` {bounds, triangles, meshes}.

| Field | Source in ACRMG |
|---|---|
| frame | stage frame converted to x east, y up, z south (right-handed, metres, glTF convention), absolute elevation |
| `road_line[]` | `[x, y, z, width]` every metre: the same line as a smooth curve (an ACRMG extension). The builder lays the road's picture along it, wheel lines and gravel: along the gates, 10 m apart, a hairpin would be a corner |
| `centreline`, `gates[]` | LiDAR centreline every 10 m (plus exact timing points). `left`/`right` from the measured width and crossfall; `right` = cross(forward, +Y), checked on export |
| `timing[]` | start (moved to a plain stretch, see below), the splits (`type` `time`: the stage's, or two at thirds when it gives none), finish |
| `respawn` | gate based (`method: gates`; `median_gate_spacing_m`: the gates' median spacing, about 10 m) |
| `collision.glb` | the terrain mesh (light spacing) within 250 m of the exported centreline, positions only, one primitive per surface code. Road is the route's band plus the road found as an area (side roads, junction corners, widenings: the surface step), each with its surface. With `[scenery]` ground cover, terrain triangles on bare rock are `GroundRock` (`PM_SurfaceRock`). With `[roadside]`, the gravel strip along the road's edge is `VergeEdge` (`PM_SurfaceGravelHard`) and a concrete-lined ditch `DitchConcreteHard` (`PM_SurfaceTarmacSmooth`; `DitchConcrete`, `PM_SurfaceGravelHard`, with `ditch_concrete_hard = false`) |
| `render/road_marks.glb` | with `[road_lines]` (on by default), the painted lines on the tarmac: strips of paint 8 mm above the road's triangles, UV0 in `render/road_marks.dds` (BC3; `road_marks.png` beside it is the app's 3D view's, not in a stage pack), which has a column for each colour there is (white, yellow) at its level of wear (1 clear to 5 nearly gone; 1 by the rules) and repeats every 4 m along the line (`export/road_marks.py`); `stage.json` names them in `road_marks` |
| `render/vista.glb` | distant scenery ring (when the `vista` step has run), listed in `render[]` as kind `vista` |
| `render/ground_bake/` | ground colour from aerial imagery (when the `imagery` step has run): `manifest.json` (schema `ground_bake/1`) and one BC1 DDS per tile. High tier 25 cm/px within 100 m of the road, low tier 1 m/px over the corridor; never finer than the imagery source (Sentinel-2: one 10 m/px tier, `low`; the manifest lists the tiers used). `stage.json` `ground_bake` has the summary |
| `render/land_cover/` | what the ground is, a class per 1 m cell (`export/land_cover.py`): `manifest.json` (schema `land_cover/1`: grid size, corner in IR coordinates, class names, source) and `cover.u8.gz`, the cells row by row from the north-west corner. The ground_classes step's map over the collision mesh's box, with the cells within 2 m of the drawn road (side roads too) left without a class and areas under 30 m² given to what is around them. Format: [builder/docs/stage-ir.md](../builder/docs/stage-ir.md). `stage.json` `land_cover` has the summary (the source, m² per class); without a map there is neither the folder nor the key |
| `replay/cameras.json` | the replay's TV cameras beside the road (`export/replay_cameras.py`, schema `replay_cameras/1`; format: [builder/docs/stage-ir.md](../builder/docs/stage-ir.md)). They are placed on the Stage IR as written: the ground of `collision.glb` and the size and place of every object, on a 1 m grid within 60 m of the road. Places and hand-overs are chosen together, so that the line from the camera in use to the car (1 m over the road) is free on as much of the road as can be, then as in the game's own stages: about 150 m of road a camera (70 to 260), 6 m from the centre line, 2 m up. Grass, signs' tapes and what is lower than 0.6 m hide nothing; a tree is a cone with air under it. The cameras of the stage file's `[replay]` stand where they were put (`fixed`: which one of `cameras`), the others round them; `by_hand` is that table as it was, `left_out` those of it that cannot stand where they are |
| `pacenotes` | `tokens[]`, the co-driver's calls made from the centreline, with the stage file's `[[pacenotes.edits]]` applied (`export/pacenotes.py`; format below) |
| `objects` | with `[roadside] enabled` ([stage-format.md](stage-format.md#roadside-optional-off-unless-enabled-prototype)): guardrail, parapet and retaining-wall pieces in the DR2 object layout (templates `acrmg_guardrail` / `acrmg_parapet` / `acrmg_retaining_wall`, each with one box shape; instances with a transform scaled along the piece; the guardrail's sloped ends are pieces tilted down into the ground), wire and wooden fences, barbed wire nets and crowd barriers as the game's own pieces (`acrmg_line_wire_fence` / `acrmg_line_wooden_fence` / `acrmg_line_barbed_net` / `acrmg_line_crowd_barrier_line`: `acr_render` {`mesh` the game's wire fence module or crowd barrier, `material` null, `lod` 0}, a box collider over each piece; instances one per piece, on the ground; the barbed wire net's posts their own template, `acrmg_line_barbed_net_post`, an instance at both ends of every panel, upright), concrete blocks (`acrmg_concrete_block_<n>`, a template per variant with one box shape `sConcrete` / `PM_WallConcrete` and `acr_texture`, the path of the texture its mesh is drawn in with its own UVs, `render/concrete_block.dds`; instances not scaled), and rockfaces as the game's boulders (`acrmg_rockface_<mesh>`: `acr_render` {`mesh` a `/Game/Props/Nature/ForestBoulder...` mesh, `material` null, `lod` 0, `position` centring its plan}, a box collider `sStoneRough` / `PM_WallRock` 85 % of its bounds; instances turned about y and scaled uniformly). Meshes in `render/objects.glb`, one per template (a boulder's is its bounding box; a fence's or barrier's its look in simple bars: the 3D view draws them); the guardrail template also names the game's own mesh and material in `acr_render` (a fork extension), which the builder draws instead. `roadside.geojson` beside it is for checking only. `null` otherwise. The ditches are not objects: they are carved into the verge of `collision.glb` With `[scenery] enabled` (the same block, merged): trees, one template per game tree mesh (`acrmg_tree_<mesh>`: `acr_render` {`mesh` `/Game/Foliage/Trees/...`, `material` null = the mesh's own, `lod` 0}, a trunk cylinder `sSolidTreeLeafy` / `PM_WallWoodTreeTrunks`; instances turned about y and scaled uniformly), buildings, one template per game house (`acrmg_house_<mesh>`: `acr_render` {`mesh` a house of the game's stages, `material` null, `lod` 0, `position` centring it} and a box collider `sConcrete` / `PM_WallConcrete`; instances scaled per axis to the piece) or, where no house fits, `acrmg_building` (a unit box with its base at the origin, scaled to length x height x width), and ground cover: grass tufts, bushes and stones as decor templates (`acrmg_decor_<mesh>`: `"decor": true`, an `acr_render`, bodies with no shapes; drawn, never solid: a fork extension). `objects.scenery` says how many, what was left out (too far, too close, over the limit: the nearest the road kept, more of them when the builder places the game's meshes by reference, `by_reference`, read from its `config/visuals.toml`) and `mod_bytes`, about what they add to the installed stage (trees, houses, ground cover, total; ~200 bytes an instance by reference, its triangles copied). Far trees (`[scenery] far_trees_m`, only when the builder places the game's meshes by reference): trees past `max_distance_m` as decor templates (`acrmg_decor_<tree>`, no collider), instances `far_tree_<n>`; `objects.scenery.far_trees` counts them. Placed by reference, the trees more than 30 m from the road's edge (`export/scenery.py` `DISTANT_M`, not a setting) have a cap of their own (`CAPS_BY_REFERENCE`: 100,000, the others 30,000); `objects.scenery.distant_trees` counts them. Trunk colliders go to the nearest 30,000 within `max_distance_m`: a tree within it but past that cap is drawn as decor too (`acrmg_decor_<tree>`, `far_tree_<n>`, no collider); `objects.scenery.tree_colliders` counts the trees with one. Buildings of two storeys or more are drawn with façades: templates `acrmg_building_facade_<n>` carry `acr_facade` (the atlas `render/facades.dds`, a bay and a storey in metres, the atlas cells; the builder's fork extension, [builder/docs/stage-ir.md](../builder/docs/stage-ir.md)); `objects.scenery.facades` and `game_houses` count the buildings drawn each way. `objects.runs`: the roadside's line runs as placed (kind, side, `from_m` / `to_m` on the gate-distance scale, ...), for the app; the builder ignores them. Every instance `id` is unique (the builder keys them by id): a roadside piece whose name repeats another's (two runs of a kind on a side starting in the same metre) gets `-2`, `-3`, ... |
| `triggers` | the stop zone when the stage file has a `[timing] stop`: one `VehicleBox` named `EndSequenceTriggerBox` (position, forward, `size_whl`); empty otherwise |

Surface codes and ACR physical materials (the table is `src/acr_map_generator/core/surfaces.py`). The mesh
material of a road stretch is `road_<surface>`. The surfaces the first stages used keep the DR2-style codes of
acr-extrastages `config/surface-map.toml`; every other surface uses its name as the code. The builder takes each
mesh's `acr_asset_path` from the IR, so it needs no table of its own for these.

| Mesh material | Code | ACR physical material |
|---|---|---|
| road_TarmacSmooth | `TSD+` | PM_SurfaceTarmacSmooth |
| road_GravelHard | `GD0+` | PM_SurfaceGravelHard |
| road_GravelFine | `GM0+` | PM_SurfaceGravelFine |
| road_<other surface>, e.g. road_SnowSweden | the name, e.g. `SnowSweden` | PM_Surface<name>, e.g. PM_SurfaceSnowSweden |
| verge | `DB0+` | PM_SurfaceGravelHard |
| terrain | `GRS+` | PM_SurfaceGrass |

Override per stage in `[export.stage_ir] surfaces`. The builder rejects materials that are not registered in ACR.

Extensions:
- `structures`: bridged spans on the road (ignored by the builder, kept for the record).
- `surface_segments`: road surface per stretch, on the gate-distance scale and from the start line. `surface` is the
  ACR surface name (`TarmacSmooth`, `GravelHard`, `GravelFine`, ...). `look` is the stretch's road look
  ([stage-format.md](stage-format.md#road-looks), e.g. `alsace_dark`) and `style` the builder's
  `[textured.<style>]` for it (`tarmac_alsace_dark`); both null for a stretch on its kind's own look. The builder
  takes the longest `surface` for the menu and draws each stretch's road in its `style` (`RoadLooks.cs`).
- `surface_mix`: percent of the timed length per ACR menu category, e.g. `{"Tarmac": 76, "Gravel": 24}`.
- `location.surface`: the menu category (`[location] surface`, or the longest one).
- `difficulty`: the menu's difficulty, estimated from the pacenotes (`export/difficulty.py`, #415): `level` 1-10 and
  its `band` (Easy 1-3, Medium 4-7, Hard 8-10), with its inputs `tight_per_km` (calls of severity 1 and 2, hairpins,
  open hairpins, squares), `corners_per_km`, `snow_share`, `changes` (surface kind changes) and `width_m` (the median
  gate width); `inferred` names the terms not yet checked against the game's gravel or snow stages. Fitted on the
  game's own stages: seven of nine exact, all within one step. null without pacenotes.
- `validation`: max grade between gates, steep steps (> 20%), start-line grade and width, CCW ratio.
  `ground_height_at_gates` is fixed (the gates and the road deck come from the same profile, so it has nothing to
  measure). `validation.start_line.width_m` is read by the app's Install step: it warns when the start is narrower
  than the game may start a stage on (#90), the stage's or one of its variants' (each variant's file has its own).
- `menu`: the menu images copied to `menu/` and where each came from (`local` ones are never released).
- `builder`: the builder's level this Stage IR is made for (`core/ir_level.py`): `made_for`, and `needs`, the lowest level
  that still builds it properly (2 with `road_marks`, else 1). For [stage packs](acrmgpack.md#older-and-newer-versions); the builder ignores it.
- `sources.section_m`, `sources.requested_start_m`: the exported section and the start asked for, in stage metres.

## Sections and variants

`[[export.stage_ir.variants]]` defines what to export: the full stage (`name = "full"`), a section
(`from_m`/`to_m`), or `fit_host = true`, the longest section whose gates fit the host level's safe region.
A section gets 80 m of run-up and 150 m of run-out on the real road.

This is a Stage IR each, and so a level each in the game. The ways to drive one level are the stage's own `[[variants]]`:

### Variants of one level

With [`[[variants]]`](stage-format.md#variants-optional-written-by-the-app) in the stage file, the full stage's Stage IR lists them in `variants`
(`{name, label, reverse, length_m, file}`) and holds a file for each, `variants/<name>/stage.json`. It has the fields that
driving it needs, as in the main `stage.json` and in the same frame: `centreline`, `gates`, `timing`, `pacenotes`, `triggers`, `length_m`,
`surface_mix`, `surface_segments`, `coordinates.start_geo`, `validation`, `difficulty` (its own, from its calls and gates); and `variant` (`{name, label, reverse, of, road_m}`, the last its road's two ends on the full
stage's `gates[].distance`, from past to when it is reversed). The `replay_cameras` step writes each one's own replay cameras beside it,
`variants/<name>/replay/cameras.json`, along the road it drives and in its direction, round its own set by hand (its
`replay`; without, the full stage's `[replay]`). A reversed one's gates and
distances run the way it is driven, so its `left` is the full stage's `right`. The collision, the render data and the objects are the main file's
only, but for each drive's own rally day items. With the rally day on, the control signs with the canopy tent, the
radio and medical points, the vehicles, the course marking and the chicanes (the kinds of `core.rally.DRIVE_KINDS`) are each drive's
own, seen only when it is driven, as placed in 3 · Props with that drive chosen; the build places none of them by the
rules. The main file's `drive_objects` (`{instances}`, entries as in `objects.instances`) holds the full stage's (its
`[rally] objects` of those kinds), and they are not in its `objects`; each variant's file has `drive_objects` with its
own (its `[[variants]] rally`, those beside the part of the road it is built with; ids `rally_<variant>_<kind>_<i>`),
`[]` for one with none placed. Their templates are in the main file's `objects.templates`. The tape, the barriers,
the parked vehicles and the spectators stay in `objects`, for every drive. A stage without variants, or
with none of those kinds placed for any drive, has no `drive_objects`. Sections (`from_m`/`to_m`) have none. How the
builder makes them: `builder/docs/ir-stages.md`, "Variants".

## Building with acr-extrastages

```
generator (src/)                  builder (builder/, run from that folder)
build <stage> ──► <stage>/stage_ir/<id>/ ──► scripts/gen-ir-spec.ps1 -Ir <IR folder> -Id <AcrId>      → stage spec (.json)
                                 ──► mods/additive/build.ps1 -Stages <specs> -Prefix zz_acrmg  → zz_acrmg_* paks
                                 ──► scripts/install-ir-stages.ps1 -Prefix zz_acrmg            → game's ~mods
```

The building happens on the player's PC, because it needs the player's own copy of the game. The builder in
`builder/` is ACR Extra Stages, which upstream builds DiRT Rally 2.0 stages only. My fork
([icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages), included here as a git subtree) adds an IR
mode for IRs from other producers. A stage spec with `IrDir` is built without the DR2-only options, and
`scripts/gen-ir-spec.ps1` writes that spec from the IR's `stage.json`. `-Id` is the ACR row/package name: letters
and digits, starting with a letter. ACRMG starts every stage id and location row with `AcrMg` (e.g. `AcrMgCorsicaSS8`
in the location `AcrMgCorsica`), because a row name is a table's key and another stage tool's row of the same name
would clash with ours (#433). Stages from this producer go under `/Game/AcrMg` in
`zz_acrmg_*` containers, and install stacks their menu tables on top of other installed stage mods. Setup, options
and install: [builder/docs/ir-stages.md](../builder/docs/ir-stages.md), [builder/docs/other-mods.md](../builder/docs/other-mods.md).

Status (2026-11-15): the Muracciole–Noceta 10.6 km section builds as `AmgMurNoc01` with all offline checks passing.
The menu shows location "Corsica" (France flag, Tarmac), the IR name, 10.58 km, elevations 561–910 m and
generated route map / height profile. It is installed and drove start to finish in game with pacenotes.

### The producer contract

The authoritative contract is [builder/docs/stage-ir.md](../builder/docs/stage-ir.md#irs-from-other-producers-no-dr2-data),
section **"IRs from other producers (no DR2 data)"**.
Summary for this producer:

| IR key | Used for | ACRMG writes |
|---|---|---|
| `schema`, `version` | must be `acrxs/stage-ir`, ≥ 2 | yes |
| `name` | track and stage name in the menu | `[stage] name` (+ section range) |
| `length_m` | menu length | yes |
| `coordinates`, `y` | placement; `y` is **absolute elevation** for the menu's min / max / start elevation | yes |
| `coordinates.start_geo` | the menu's start location (`StartLocation`), and the sky: `gen-ir-spec.ps1` picks the sun for the start's latitude and longitude (fork extension) | yes |
| `centreline`, `gates`, `timing` | placement, splines, start / splits / finish, respawn, menu maps and height profile | yes (start / splits / finish from `[timing]` when set) |
| `triggers[]` `EndSequenceTrigger*` | stop zone, stop marshal and post-race camera; without it they go at the host's distance after the finish | from `[timing] stop` |
| `collision` + `collision.glb`, `surfaces[]` | physics ground; material names are surface codes mapped to `PM_*` | yes |
| `location.name` | menu location: the text before the first comma ("Corsica, FR" → "Corsica") | `[location] name` as written (the country is `location.country`, shown by its flag); was `"<name>, <country>"` |
| `location.country` | flag (ISO 3166 alpha-2) | yes |
| `surface_mix` | two kinds or more: the menu's split for the stage and its location, and each sector's surface (the kind of most of it); otherwise every sector shows the stage's surface (`location.surface`, else the longest `surface_segments`) | yes (an ACRMG extension) |
| `surface_segments[]` | the longest `surface` picks the menu surface and the vanilla location copied for it; each stretch's `style` is the road look it is drawn in | yes (an ACRMG extension; `style` from `[route] look` and `[[route.surfaces]] look`) |
| `difficulty.level` | the stage's menu difficulty (`DifficultyLevel`); a new location's is the mean of its stages' rounded half up, in its band (fork extension, `MenuDifficulty.cs`). Without it: Hafren South's 7, and the location's template's | yes (an ACRMG extension) |
| `difficulty.width_m` | the menu's "Road Width" (`AverageRoadWidness`), to 0.1 m (fork extension, `MenuRoadWidth.cs`). Without it: Hafren South's 4.5 m | yes (an ACRMG extension) |
| `sources.attribution[]` | the open data's credit in the location's info box, short: without links or download dates, a maker's data named once (`core/credits.py` `menu_text`, from every stage of the project) | from the manifest |
| `sources.credit` | the builder's own info box, when it is given none (ACRMG gives its own, which says "Made with ACR Map Generator") | yes |
| `render/vista.glb` | distant terrain ring | when the `vista` step ran |
| `render/ground_bake/manifest.json` | ground colour tiles on the collision ground (fork extension) | when the `imagery` step ran |
| `render/land_cover/manifest.json` | the open ground in a texture per class, with `[native_ground] land_cover` (fork extension) | where a land use source serves the stage (France, Estonia, Spain) |
| `pacenotes.tokens[]` | co-driver calls (format below); **without them the stage has no calls** | yes (from the centreline) |
| `objects` + `render/objects.glb` | box colliders (`PM_WallMetalGuardrail`, `PM_WallRock`) and the drawn pieces: a template's `acr_render` {`mesh`, `material`, `transform`} is drawn with that game mesh and material (the guardrails: `SM_MetalGuardrailASimpleCenter`, `MI_MetalGuardrailA`; `materials`: one per slot of the mesh), an `acr_texture` (a DDS in the Stage IR folder) is that texture for the template's own mesh and UVs (the concrete blocks), an `acr_strip` {`texture`, `height_m`, `repeat_m`, `line`} as a band along a line (the rally day's tape, `render/rally_tape.dds`; the barbed wire's top wire, 2 cm, `render/barbed_wire.dds`; the safety netting, 0.8 m, `render/safety_net.dds`) or, with `acr_tape` {`poles`, `ties`, `material`, `tension`}, as the game's own tape between its poles, which the car breaks (with `class` in place of `material`: that tape actor class with its own material, the barbed wire's `/Game/Data/Environments/Common/BC_LargeTapeActorBarbedWireFence`, tension 0.6; without it the narrow tape, `BC_NarrowTapeActor`). `[roadside]` barbed_wire runs: one tape template each, `acrmg_rally_barbed_<n>`, its `ties` at its poles' tops (the pole's foot plus its rotation times its height), on knocked-over poles `acrmg_rally_barbed_branch_110` / `_130` / `_150` (the game's `SM_OldTreeBranchWgquchfs_Rotated` scaled 1.1 / 1.3 / 1.5, raised half its length) or `acrmg_rally_barbed_post` (`SM_SmallFencesPole4` with the Sisteron wood in `materials`), each instance turned and leant its own way; `[roadside]` safety_net runs: one tape template each, `acrmg_rally_net_<n>`, class `/Game/Data/Environments/Common/BC_LargeTapeActor`, its `ties` 1 m up its stakes (`acrmg_rally_stake`, the tape's), each turned and leant its own way; a template's `mass_kg` (the branches': 150) is the mass of a loose prop in place of the game's own, the rest with game textures by wall class (`builder/config/visuals.toml` `object_<class>_texture`); the rally day's templates (`acrmg_rally_*`) have `on_road: true`: the builder keeps them where they are, on the road too; those with `knock_over: true` are loose props the car knocks over; the loose stones on gravel and along asphalt (`acrmg_pebblesmerge_*`, `acrmg_stones_and_pebbles_pack_*`) have `on_surface: true`: low decor that may lie on the road | with `[roadside]`, `[scenery]` or `[rally] enabled` |

Ignored by the build (kept for ACRMG's own use): `structures`, `links`, `validation`, `land_cover` (the summary), `sources` beyond
`attribution`, `location.id` / `surface` / `archive` / `route_index`.

### Pacenotes format

`pacenotes.tokens[]`, one object per call, in driving order:

| field | meaning |
|---|---|
| `call`, `subcall` | ordering: `call` increases along the route, `subcall` orders the parts of one call (from 1) |
| `gate_distance` | where the call is read, on the **`gates[].distance` scale** (not from the start line), typically 50–150 m before the corner |
| `kind` | `corner`, `note`, `distance` or `finish`. A `note` is words alone with no corner (`pre` / `extras`, e.g. "caution, jump", "keep middle"), added by hand or a crest found on a straight; it has the span fields and may carry a `link`, but no `direction`, `severity` or `modifiers`. The builder writes it as a row of its words at its span |
| `direction`, `severity` | corners: `left` / `right`; `"6"` (fastest) … `"1"`, `"square"`, `"hairpin"` |
| `distance_call_m` | distances: the spoken distance (20 / 30 become "And", 40+ become DistNN) |
| `pre` | corners, optional: words the co-driver says before the corner (the edit's `pre`, as chosen; mostly `Caution`, `Brake`, `HeavyBrake`, `Handbrake`, as in the game's own stages); `extras` then holds the words after it, the corner's shape first. The builder writes them before the corner, after the conjunction ("Into Caution Right3") |
| `link` | corners, optional: the conjunction chosen for this corner after the one before it in its call (`into` / `and`); the builder says it instead of its own rule (`[conjunction]` in `config/pacenote-map.toml`) |
| `modifiers` | optional, after the corner in this order: `plus` / `minus`, its length (`short`, `long`, `very_long`), how it changes (`tightens`, `tightens_late`, `opens`, `opens_late`, `tighten1`..`tighten5`, then `late` for "tightens two late"), then a cut (`dont_cut`, `cut`, `small_cut`, `big_cut`, `cut_in`); the builder's `config/pacenote-map.toml` maps them |
| `distance_m` | optional, metres from the start line (report only) |
| `corner_start_gate`, `corner_end_gate` | corners: the corner's span on the gate scale. The fork places the row there instead of searching the geometry; without them it walks the road from the read point |
| `extras` | corners, optional: more of the game's co-driver words after the corner (`DT_PacenoteTokens_EA` row names, from `[[pacenotes.edits]] extras`, or a crest or jump found there). The builder writes them as they are, after the corner's modifiers ("Right3 Tightens OverCrest") |
| `corner_start_m`, `corner_end_m`, `angle`, `min_radius_m` | corners: the same span from the start line, and the measured turn and radius (report only) |

Without spans, the builder finds each corner by walking the built road from the read point. A corner it doesn't see
then shifts every later call by one bend (seen on SS8). With the spans, each corner row is placed exactly.

### Menu images

Optional files, copied into `menu/` when the stage has them (any size, cover-cropped): `menu/logo.png` (location
plate, 485 × 218, transparent), `menu/tile.png` (portrait location tile, 406 × 737), `menu/art.png` (landscape
≥ 1920 × 1080, no text near the edges). The builder uses all three (`gen-ir-spec.ps1`): the logo as the new
location's logo, the tile as its main-menu card and the art cropped into the stage's backdrop, banner and lobby
thumbnail. ACR Map Generator's Install passes the project's own files and where to crop them instead
([menu-images.md](menu-images.md)).
Stages sharing a location should ship the same logo and tile. Where they come from in this repository:
[menu-images.md](menu-images.md). The route map, track map and height profile in the menu are made by the builder
from the centreline.

### Constraints

- The host level is Hafren South. Its physics world is 2.75 × 3.0 km in plan and only **229 m high**. Mountain
  stages exceed that height regardless of length, so the builder always runs with `--bounds 1` (enlarged world).
  It worked in game for the 10.6 km Muracciole section, whose world was enlarged to ~2.9 × 4.7 km × 775 m.
- Visual budget: the builder also draws the visible ground from `collision.glb`, with a 3 M triangle limit per
  stage. That is why the IR uses the lighter mesh spacing (SS8 full: 2.16 M + 0.32 M vista).
- Known limitation: the builder lays respawn walls by reusing the host's ~830 wall pieces. That covers only part
  of a long stage's contour (12 of 33 km on the full SS8).

Verified so far with upstream commit `387a4db` (0.1.0-beta.1) through an external wrapper. The fork's IR mode replaces
that wrapper.

## Start line rule

ACR's start procedure did not trigger on a start placed in a 20° bend on a 4.3 m road; later starts without these
conditions worked. A `start` placemark is used where it is (with a warning when the road is not plain); without one,
the export moves the start forward to the first spot with 30 m of straight (≤ 0.75 m off the 60 m chord), level (< 5%), wide (≥ 4.5 m) road on
either side, after at least 80 m of run-up. SS8: full stage start 0 → 210 m; section start 5150 → 5370 m.
