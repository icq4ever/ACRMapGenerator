# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- IR stages (fork extension): the rock of ACRMapGenerator's rocky slopes, `GroundRockCliff`, `GroundRockSurface` and
  `GroundRockLichen` (physics `PM_SurfaceRock`, as `GroundRock`), each in a rock texture of the game's (Monte Carlo's
  `T_RockCliffOmfpv0_B` and `T_RockSurfaceSbcjgap0_B`, the shared `T_LichenedRockVclkdculw_B`, every 4 m):
  `ground_look_<code>` in `config/visuals.toml`. A stage without those codes builds as before.
- IR stages (fork extension): colliders in the shape of the game's own meshes, a shape of `kind` `mesh` with `acr_mesh`
  {`mesh`, `lod`} (`ObjectMeshColliders.cs`), and game meshes drawn with a ground look, `acr_render.look`
  (`Visuals.ObjectLooks.cs`): ACRMapGenerator's big rocks, which the car hits as they look and which have the rock of
  their slope. A stage without either builds byte for byte as before.
- Menu (fork extension): an IR stage's own start location in the menu's `StartLocation`, from `coordinates.start_geo`, in
  place of Hafren South's 52°27'N 3°41'W (spec `Variants[].Start` in degrees, written by `gen-ir-spec.ps1`; `MenuInfo.cs`).
  `GeoCoordinates` is int64 degrees x 360000; the encoding is checked first by a round trip of the template's own value,
  else the template's stays, with a message; so does a start that is not a place (not finite, or past ±90 / ±180). `verify`
  checks it. DR2-ported stages (`gen-stage-specs.ps1`) have no `Start` and keep the template's (#412).

### Fixed

- Menu (fork extension): a stage of one surface kind kept the clone template's Gravel in each sector's `SurfaceType`, so a
  Tarmac or Snow stage's sectors showed gravel in the menu. Every stage with a `Location.Surface` (IR stages, and DR2 France,
  Germany, Spain and Sweden) gets its kind now (`MenuSurfaces.cs`), checked first by a round trip of the game's own sector
  rows; when they do not encode the same way the sectors stay the template's, with a message. `verify` checks each sector's
  surface and accepts that fallback (#411).
- The native ground's relief on much broken rock (fork extension): `stage-check` failed a stage with ACRMapGenerator's
  rocky slopes (Perafort SS8: 383 triangles of 2.83 M with a corner's tangent the wrong way, 282 allowed), so it could
  not be built. Where a section has more of those creases than the check allows, each such corner is now a vertex of
  its own with its triangle's tangent (`NativeGround.CreasedTangents`). Other stages build byte for byte as before.
- IR stages (fork extension): on the ground levelled for the service park each of the ground's sections took its normals
  from its own triangles only, so the light broke where two textures meet. They are joined across the sections now.
  `stage-selftest` covers it.
- `stage-build` (fork extension): its report was written before the checks and looked the same whether they passed or
  not. It now has `"checks"`: `{"done": false}` until they are done, then `"done": true` with the number of failures and
  the `FAIL` lines, written again after them (`StageBuild.cs`). The replay cameras' check names the rule and the cameras
  off it when it fails: `replay cameras: 1.8 to 5.0 m from the road's edge (needs 1.9 to 60 m: camera 5 at 1.8 m, from
  620 m)`.
- IR stages (fork extension): the replay's TV cameras stand beside the stage's road (#2; spec `ReplayCameras`,
  `gen-ir-spec.ps1 -ReplayCameras`, `ReplayCameras.cs`). They were Hafren's, left where they were: hundreds of metres
  from the road and below the ground, the last one for all of the road after 5.5 km. Now they stand where the IR's
  `replay/cameras.json` has them (docs/stage-ir.md), or without that file one about every 150 m, placed as the game's own are, by the
  ground alone. They follow the car and zoom with it. `stage-selftest` and `stage-check` cover it; one from the file can
  stand up to 60 m from the road's edge (set by hand in the app).
- IR stages (fork extension): a tree whose branches reach over the road was drawn as a bare orange post, its trunk's
  collider (#327). It is now drawn as the tree it is; its trunk still has to stand beside the road. Counted in the
  report's `trees_game_mesh_over_road`.

### Changed

- IR stages (fork extension): the native ground's classes are mixed into each other instead of parted by lines
  (`ground_blend` in `config/native-ground.toml`, on; `NativeGround.Blend.cs`, `DropIn.GroundMic.cs`). Fields, meadows, forest
  floor and banks are drawn in copies of the game's service park ground, up to four textures in one by the vertex
  colour, over 9 m at a border of the land cover map and 8 degrees of slope at a bank, with patches inside each where the colours are near, and in the
  repeat, tint, saturation and shine the game's stages draw each texture with (`[ground_look.*]`) instead of the same 1.5 times too bright
  for all. The road's worn edge follows. Same triangles, no more sections than before; the material costs more to
  draw. Rock, the verge and linings stay as they were, and `ground_blend = false` gives the ground of before.
  `stage-selftest` (its materials with `--visuals <config/visuals.toml>`) and `stage-check`, which reads each material back, cover it.
- IR stages (fork extension): the start's marshals stand upright and on the road's level. The one who starts the car was
  beside a narrow road, on ground up to 13 cm lower, and so stood in the road to his ankles once he walked onto it; he
  now always stands at the road's height, 3 m from its centre, and so stops in the middle of it. The others are at most 0.9 m from the edge, nearer where the ground is not level with the road, and lean 2 degrees at most (was 6).
- IR stages (fork extension): where a road's surface changes, its two looks meet on one ragged, slightly oblique line across
  it, as on the game's own stages, instead of mixing in round patches over 30 m (`RoadLooks.cs`; `road_look_wander_m` in
  `config/visuals.toml` in place of `road_look_blend_m` and `road_look_patch_m`). The road's edge keeps its worn strip
  up to the change.

### Added

- IR stages (fork extension): the native ground can follow a land cover map (#360): fields, meadows, forest floor, scrub,
  yards and wetland each in their own game texture, where there was one grass for all. The map is in the IR
  (`render/land_cover`, docs/stage-ir.md), `land_cover` in `config/native-ground.toml` turns it on, and a class of the map without a texture there
  is drawn as the default. The borders are cut smooth through the triangles (`NativeGround.Cover.cs`). Slopes (dirt, rock) and
  surface codes with a look of their own win over the map; the verge beside a road with a worn edge takes the map's class.
  Off by default; without it, or without a map, nothing changes. `stage-selftest` covers it.
- `stage-check` no longer stops at a stage whose only objects are decor (no largest drawn object).
- IR stages (fork extension): the road's UVs follow `road_line` of `stage.json` when it has one, a point every metre, instead of
  the gates 10 m apart (`RoadUv.cs`). In a hairpin the wheel lines turned in one or two sharp corners, up to 108 degrees;
  they now run round it. A side road has its own plain UVs from the road's edge on, without stray triangles of the road's.
  Without `road_line` nothing changes.
- IR stages (fork extension): dirt roads, the styles `gravel_dirt`, `gravel_dirt_stony`, `gravel_dirt_dark` and `gravel_dirt_red`
  (`RoadSoil.cs`, `[textured.gravel_dirt*]` in `config/visuals.toml`): a copy of Elatia's road material with three of the game's
  soil textures in its layers, their relief and their tints; the worn edge takes it too. `mods/additive/build.ps1` takes the
  template from the installed game. `report.json` `road_soil`; `stage-check` reads the materials back, and `stage-selftest` the four styles.
  A gravel ditch beside one (ACRMapGenerator's `DitchDirt`, `DitchDirtStony`, `DitchDirtDark`, `DitchDirtRed`) is drawn in the soil of
  the road's sides (`ground_look_DitchDirt*`, `[textured.ditch_dirt*]` for its worn outer edge) instead of Wales' grey gravel.
- IR stages (fork extension): the dust, the dirt thrown up and the tyre marks of the region the road's gravel is from
  (`WheelEffects.cs`; `wheel_particles`, `skid_material`, `skid_gravel_row` in `config/visuals.toml`). The host's level is
  Hafren South, so Greece's light gravel threw up Wales' dark mud (#345). With `gravel_fine` or `gravel_elatia` the level's
  two actors are set as in Elatia and Loutraki; one set per stage, that of the longer part of its gravel. `stage-check`
  reads them back and `stage-selftest` covers it. Hafren's gravel, asphalt-only and DR2 stages are not changed.
- IR stages (fork extension): decor that lies on the road. A template with `on_surface: true` (ACRMapGenerator's loose
  stones on gravel and along asphalt) is kept on the road where other decor is left out, if it has no collider and stands at most 15 cm
  high as placed (`OnSurface.cs`); the road checks around it stay on, unlike `on_road`'s. `pebble_cull_m`,
  `pebble_cull_paths` in `config/visuals.toml` fade those stones out from 80 to 100 m, as the game does.
- IR stages (fork extension, prototype): the road's edge worn into the ground as on the game's own stages (`RoadEdges.cs`),
  in place of straight lines between road, verge and ditch. A 1.1 m strip along the edge, 0.7 m of it beyond, side roads'
  too, is cut out of the road and the ground and drawn in the game's edge materials: asphalt into loose stones
  (`road_edge` in `config/visuals.toml`, the game's own `...SideInner`), then the stones into the very ground texture
  beside it (`road_edge_ground`, a copy of that material with its textures, tints and tiling changed:
  `Dr2Materials.EdgeMic`; only with the native ground). A gravel road's own gravel thins out into that ground instead
  (`road_edge_blend`, from 0.45 m inside the edge to 0.85 m beyond: the game's gravel roadside copied as a child of the
  stage's road material, so its gravel has the road's textures and tints:
  `Dr2Materials.EdgeRoadMic`; native ground only). It is all road on its inner line and all ground on its
  outer one whatever the ground's texture (`road_edge_blend_mix`; with the values of the game's roadsides a high grass
  stood at full along the inner line), its gravel as coarse as the road's beside it (`road_edge_blend_line`), and both
  lines are ragged in the mesh, up to 0.3 m either way with teeth of 10 to 30 cm (`road_edge_ragged_m`, `road_edge_detail_m`,
  `RoadEdges.Ragged.cs`). That makes a gravel stage some 9 % more triangles and its build about 15 s longer for 7.5 km. The
  build warns of values that would draw a straight line, and `stage-selftest` refuses one. A gravel ditch's outer edge is worn into
  the bank the same way (`[textured.ditch_gravel]`): 0.9 m, 0.3 m of it in the ditch, in a copy of the game's edge material. Where it
  begins and ends its gravel narrows over 5.5 m to a ragged tip on the road's edge, the strip round it too, instead of stopping square
  across; on a short one over at most 0.4 of its length at either end (`RoadEdges.Ends.cs`; `ditch_end_m`, `ditch_end_share`,
  `ditch_end_ragged_m`). An end at a side road or at another lining stays, as do concrete ditches'. Only how it is drawn. Beside such an edge the earth ditch, the gravel
  strip and the verge's gravel are drawn as the ground around them (`road_edge_open_codes`), so no band of another
  texture follows the road; their surface codes, and how they drive, stay. For Monte Carlo's and both Alsace asphalts, and
  Greece's and Hafren's gravels. No strip beside concrete ditches, where two looks are mixed, or beside a look without the keys.
- IR stages (fork extension): gravel looks get the road's second and fourth UVs as the game's road meshes have them
  (`road_uv1_share`, `road_ideal_line_per_m`; `RoadUv.cs`): the road in the middle half of UV1 and, in UV3, the distance
  from the driven line, which its material lays the wheel lines and the coarser gravel at the sides by. Elatia's gravel
  no longer 2.7 times too narrow across.
- IR stages (fork extension, prototype): the native ground's slope classes (grass, dirt, rock) are parted along smooth lines
  instead of the triangles' saw-teeth (`NativeGround.Borders.cs`; `smooth_borders`, `slope_smooth`, `min_patch_m2` in
  `config/native-ground.toml`), small patches going to the class around them, and light passes over the borders between
  surface codes without a crease.
- The marshals at the start and at the stop zone (fork extension, prototype; seen in game on Perafort SS1): a spec with `Marshals`
  (`gen-ir-spec.ps1 -Marshals`; `stage-build --marshals-legacy`, `Marshals.cs`, `UnvEdit.cs`) gets Hafren South's own
  14, among them the one who calls the car to the line and the one who stops it after the finish, with their
  animation triggers, moved to the stage's road. Copies of the two cells they are in are streamed in as levels of the
  stage, as the service park is; `ServicePark.AddStreamingLevel` now adds any number of levels. `stage-check` checks
  them. Without `Marshals` nothing changes.
- IR stages (fork extension): what a rally day puts along the road. A template with `on_road: true` is kept where the
  IR has it, on the road too, with its colliders (chicane bales, cones), and `stage-check` expects it there
  (`OnRoad.cs`); `acr_render.materials` gives a game mesh another material slot by slot (the crowd in the material of a
  pose, the van in an ambulance's livery; `GameMeshInstances.Slots.cs`); `acr_strip` draws a band along a line with a
  texture of the IR's (red and white tape; `VisualObjects.Strips.cs`, `Visuals.Strips.cs`);
  `knock_over: true` places an instance as the game's own loose prop, a `BC_PhysicsActor_C` the car knocks over (signs,
  cones), with invisible ground under it to fall on (`GameMeshInstances.KnockOver.cs`); `acr_tape` on a strip stretches the
  game's own tape (`BC_NarrowTapeActor_C`) between such poles (`TapePoleActor`), which the car breaks
  (`GameMeshInstances.Tape.cs`). IRs without them, and DR2
  stages, build as before.
- More race sectors than the host level has (fork extension, #209): an IR of three splits or more keeps them all.
  `acr-ref stage-build` copies the host's last split `RaceSector` actor (with its `Trigger` and `SplineLocations`)
  for each split past two, numbers the copies (`RaceSector.Index`, which is how the game tells sectors apart) and the
  finish after them, and adds them to the level's actor list (`RaceSectors.cs`); the report lists the copies and
  every sector's index. `acr-additive registry` grows the variant's `Sectors[]` to match. An IR of two splits or
  none builds byte for byte as before.
- The weather of a game region (fork extension): a spec with `Weather` (`gen-ir-spec.ps1 -Weather`: Wales, Greece,
  Alsace, MonteCarlo, Sweden, Livigno; `acr-additive Weather.cs`) gets that region's weather in place of its
  templates' (Wales): the track row's `WeatherTypesDistribution` and `OptimalAirTemperature` and each variant's
  `WeatherConfig`, copied from a vanilla stage of the region. `verify` checks them against the vanilla rows.
- IR stages (fork extension): ACRMapGenerator's earth ditches, `DitchEarth` (unlined, physics `PM_SurfaceGrass`), drawn
  in Greece's trampled soil (`T_TrampledSoil_BC`, every 3 m): `ground_look_DitchEarth` in `config/visuals.toml`.

- IR stages (fork extension): the ground in the game's own tiling textures instead of the aerial imagery, when the
  spec has `NativeGround` (`gen-ir-spec.ps1 -NativeGround`; `stage-build --visuals-native-ground`,
  `config/native-ground.toml`, `NativeGround.cs`, `Visuals.NativeGround.cs`): terrain triangles classed by surface code
  (the verge `DB0+`: Wales' gravel on soil), slope (dirt from 35°, rock from 55°) or the default (grass: Wales' tall
  grass, Monte Carlo's uncut grass), variants in seeded patches, box-projected UVs (no stretching on banks). Only the
  look changes: physics and geometry are byte-identical. `stage-check` checks the sections, that no imagery tile is
  drawn and that no triangle's UVs are stretched. Without `NativeGround` the ground bake is used as before.

- IR stages (fork extension): the native ground's relief (`relief = true` in `config/native-ground.toml`): each texture
  drawn with its own ORM (`_L`) and normal map (`_N`) from the game, as the game's own ground, instead of one flat
  roughness and no normal map. The MICs take `[dr2_textures] relief_mic_template` (`MI_DampMoldyConcreteUgfldhalw`, an
  `M_Simple` child with `Simple_Metallic` 0: the terrain `_L`'s blue channel, 80-160, is no metal), extracted into the
  stage legacy folder by `mods/stage/build.ps1`, the launcher and, for a work folder made before it, `mods/additive/build.ps1`
  (`Confirm-ReliefTemplate`). The sections get tangents along their box-projected UVs, in the frame of the game's own
  meshes (T along +U, (N x T) x sign along +V). A texture whose siblings are missing or not plain BC1 / BC5 is drawn
  flat and named in the report. `stage-check` checks the tangents and names the sections that fail. Where the service
  park's pad levels the ground (`ServicePark.FlattenGround`), a relief section's tangents are made again on the moved
  vertices instead of being dropped (before, they were derived from the normals while the flips stayed: Perafort SS1
  failed the check on 74% of its grass and dirt). `NativeGround.Relief.cs` (the maps and tangents) and
  `Visuals.NativeGroundRelief.cs` (the sections' MICs and the check), both new, with one-line calls from
  `Visuals.NativeGround.cs`; `Dr2Materials.Mic` takes an optional ORM and normal. With `relief = false` the stage is
  byte-identical to before.

- IR stages (fork extension): the grass placed by reference is set up as the game's own grass. Its
  HierarchicalInstancedStaticMesh components are those under `cover_cull_paths` (`/Game/Foliage/GroundCover/`).
  - **Fade-out.** They get `InstanceStartCullDistance` / `InstanceEndCullDistance` from `[objects] cover_cull_m =
    [100, 150]`, as most of the game's grass types (Loutraki: 26 of 32 components; its pebbles 80-100 m). The grass
    meshes have one LOD, so without it every clump in view was drawn at full detail.
  - **No flags.** Not the flags of the game's grass components (`CustomGrassRegistererComponent`: no dynamic
    shadow, no distance field lighting, not in reflection, sky or scene captures, density and cull distance scaling):
    set on these components, the grass went from the stage in the game.
  - **Check and opt-out.** `stage-check` reads the distances back. `GameMeshInstances.Cull.cs` (new); with
    `cover_cull_m = []` the components are byte-identical to before.

- IR stages (fork extension): the IR's objects settled on the service park's ground (`ServiceParkObjects.cs`, new;
  one-line hooks in `StageBuild.cs`, `ObjectColliders.cs`, `VisualObjects.cs`, `Visuals.IrObjects.cs`,
  `GameMeshInstances.cs`). The pad is levelled and the ground blended back around it after the IR placed its trees,
  grass and buildings on the ground as it was, so they floated over the cut and sank in the fill. Now an object within
  5 m of the pad is left out (the park's own buildings stand there), and one in the blend is moved up or down as the
  ground under it, in its colliders and its visuals. The by-reference check expects the same, from the pad the report
  keeps (`by_reference.service_park_pad`). Without a service park nothing changes.

- IR stages (fork extension): buildings with façades. A template with `acr_facade` {`texture`, `bay_m`, `floor_m`,
  `ground`, `window`, `balcony`, `balcony_share`} is drawn as its box with each wall cut into cells a bay wide and a
  storey high (storeys down from the roof, so a building split on a slope keeps its floors level), each cell a piece
  of the IR's own atlas (`render/facades.dds` for ACRMapGenerator) through a generated MIC: the ground floor, windows,
  or balconies up a whole column, picked from the instance id. The roof goes with the concrete objects. The texture
  makes the MIC writer without a ground bake (`Visuals.HasFacades`). `VisualObjects.Facades.cs` and `Visuals.Facades.cs`
  (new); one-line hooks in `VisualObjects.cs`, `Visuals.cs`, `StageBuild.cs`. Without `acr_facade` nothing changes.

- IR stages (fork extension): the start and finish gates are the game's own rally gantry (`SM_RallyGantry6m` .. `9m`
  by the gate's width, `MI_RallyGantryAcr`) placed by reference, instead of the 2 posts and banner, when objects are
  placed by reference (`[markers] gate_game_mesh`, `gate_game_widths_m`, `gate_game_margin_m`, `gate_game_material`;
  `Visuals.GameGates.cs`), its feet lowered to the ground under the lower leg (at most `gate_game_max_sink_m`). `stage-check` checks them against the IR's gates. DR2 stages are not affected.
- IR stages (fork extension): ACRMapGenerator's painted lines (`RoadLine`) and gravel edge strip (`VergeEdge`) drawn
  as linings, `[textured] ground_look_RoadLine = "paint"` (Monte Carlo's `T_Melting_Snow_B`, a near-white that reads
  as worn paint, 2 m tiles) and `ground_look_VergeEdge = "gravel"`; its hard concrete ditch (`DitchConcreteHard`) as
  concrete. `[road] paint_codes` (`["RoadLine"]`): codes drawn with the road where no lining is set for them, not as
  terrain.

### Changed

- IR stages (fork extension): the native ground's class by slope (grass, dirt, rock) is taken from the triangle's
  vertices' smooth normals, not its own face's (`NativeGround.Classify`), so a bank near a threshold is no longer a
  patchwork of single triangles (ACRMapGenerator's Perafort SS7, within 15 m of the road: 13,700 patches of 1-4
  triangles -> 5,200). Only which texture a triangle gets changes.
- IR stages (fork extension): no edge posts by default. The white posts on both gate edges (a check of the road's
  width from the first tests) are drawn only when the spec has `EdgePosts` true (`gen-ir-spec.ps1 -EdgePosts`,
  `stage-build --visuals-edge-posts`, default 1, so DR2 stages keep them); the posts section stays, empty, and
  `stage-check` expects none. `gen-ir-spec.ps1` always writes `EdgePosts`.
- IR stages (fork extension): installing builds the menu tables and verifies them in 12 s instead of 89 s (eight
  stages of 3-35 km): `acr-additive` reads a Stage IR's `stage.json` without its `objects` block, which the menu never
  uses (72 MB in a 35 km stage), and once per run (`IrJson.cs`). The tables and menu pictures are byte for byte the same.
- Internal: the repeat a section's box UVs were projected with is kept on the section (`ProcMesh.Section.BoxRepeatCm`)
  instead of a side table keyed on the section object, which a copied section would have lost without a word (the
  service park's pad would then have left its moved triangles stretched). The build output is byte-identical.

- Internal: `stage-build` reads `stage.json` once (`StageBuild.Ir.Json`); the objects' colliders and
  meshes, the road looks and the pacenotes take it from there instead of reading the file again (six reads before).
  The build output is byte-identical.

- Internal: the unversioned property slots of a class (own properties first, then each super's) are walked in one
  place (`UnvSlots` in `Schema.cs`), with one table of value sizes; Splines, Scenery and the game meshes' instance
  components each had their own, and the size tables had drifted apart (Scenery and the instance components now also
  know 2-byte integers, int-backed enums, `Color`, `Vector2D`, `LinearColor` and `Quat`, where they stopped before).
  The build output is byte-identical.

- Internal: the visuals options go into the report and back out in one place (`Visuals.Options.ToReport` /
  `FromReport`); stage-check read them back by hand and left out the road styles and the native ground (unused by
  the check so far). The build output and stage-check's results are byte-identical.

- A road look per stretch (fork extension, IR stages): a Stage IR whose `surface_segments` carry a `style` has each
  stretch's road drawn in it (`RoadLooks.cs`: each road triangle takes the stretch its centroid projects to on the
  centre line), meeting where it changes as between kinds. `--visuals-road-styles` (`VisualStyles`)
  is then for the stretches without one; an IR without styles is drawn by kind as before.
- IR stages (fork extension): road triangles within `road_follow_max_m` of the centreline whose road-following UV0 is
  stretched past `[textured] road_planar_over_stretch` (1.5x; the mouths of side roads at junctions, the inside of
  tight bends) get world-planar UVs at the same scale, as the side roads further out do (`RoadUvStretch.cs`, one call
  in `RoadUv.cs`; reported as `stretched_planar_triangles`). A stage with many junctions failed `stage-check`'s road
  UV check (92 % of triangles within 1.5x, 95 % needed). DR2 stages are not affected.
- Visuals (fork extension): a ground code with a lining (`ground_look_<code>`) is drawn with it also when it is one
  of the road's codes (a painted centre line lies under the route's centre line, which makes it one); before, the
  road came first. Which section a collision code goes to is now `GroundLooks.Target`, one call in `Visuals.cs`.

- IR stages: the default tarmac road look (`[textured.tarmac]`) is Monte Carlo's asphalt (`MI_SisteronAsphalt1`,
  neutral grey with cracks and tyre marks) instead of Alsace's (`MI_SaverneAsphalt1Simple`); `-VisualStyle
  tarmac_alsace` keeps the old one. DR2 stages are not affected.
- Decor objects (fork extension, IR stages): their budget is in bytes of the visuals export, `[objects]
  max_decor_bytes` (400 MB; it replaces `max_decor_triangles`), and never more than the room the export has left
  after the ground, road, vista and other objects. Each instance is counted before it is drawn, as the export writes
  it (`ProcMesh.VertexSize`; the same numbers as before, without writing the decor twice); the report adds
  `decor_budget_bytes`. Decor placed by reference (`game_mesh_by_reference`) takes none of it and is never dropped
  for it.
- Game meshes by reference (fork extension, IR stages) are on by default: `[objects] game_mesh_by_reference = true` in
  `config/visuals.toml` (`false` copies them into the visuals mesh as before). Only IR stages have game meshes, so DR2
  stages build as before; the report's `by_reference` block is there only when a game mesh was offered.
- The fork's code in upstream files moved to files of its own (partial classes), leaving one call where it was:
  `VisualObjects.GameMeshes.cs` (the game meshes acr_render names, by reference), `VisualObjects.Decor.cs` (decor),
  `Visuals.IrObjects.cs` (reading the game meshes, object textures, the export's 2 GiB check, the decor line),
  `ProcMesh.Bytes.cs` (the export's size before it is written) and `StageSelfTest.Fork.cs` (their self-tests). Builds
  are byte for byte the same.

### Fixed

- The tools run on a CPU without AVX2 and BMI2 (fork extension, #328). The `oodle-data-shared.dll` CUE4Parse downloads does
  not (0xC000001D). There `acr-ref` and `acr-additive` load retoc's `oo2core_9_win64.dll` instead, or an older
  library beside either tool (`OodleFile.cs`). Nothing changes on other CPUs.
- A damaged Oodle library is replaced (fork extension, #292). `acr-ref` and `acr-additive` only looked whether
  `oodle-data-shared.dll` was there, so one cut short or damaged was loaded at every run, and could crash the tool
  (0xC000001D). It is now checked by its SHA-256 before it is loaded (`OodleFile.cs`): another file is downloaded
  again and kept as `.other`; offline it is used as it is, with a warning. A download goes to a file of its own first.
  The build scripts say what 0xC000001D means and what to do (`mods/common/exit-hint.ps1`).
- IR stages (fork extension): a short stretch of another surface is drawn as road (#272). The road was drawn from
  the surface codes under 5 % or more of the centreline, so 340 m of GravelHard on a 7 km tarmac stage (3 %) was
  drawn as the ground, grass where the road is. The codes an IR's `surface_segments` gives are now road whatever
  their share (`RoadSurfaces.For`, `Ir.RoadCodes`). DR2 stages build as before.
- The marshals at the stop (fork extension, prototype): they stand on the road (#233). The group a spec with
  `Marshals` puts at the stop zone stood beside the road, Hafren's open place carried over; now the one who stops
  the car stands at the middle of the road, as the start's stands at its line, and the rest spread across it, their
  place on each side in Hafren compressed into the road, at least 0.8 m from each other (`Marshals.cs`). Without `Marshals` nothing changes.
- IR stages (fork extension): the ground's, walls' and road's textures no longer stretched into streaks. A
  ProceduralMeshComponent draws its UVs as 16-bit floats, so UVs projected from world positions or measured from the
  start were rounded by up to metres. `UvWrap.cs` (new, one-line hooks in `Visuals.cs`) takes whole repeats off them per
  group of triangles, in steps of `[textured] uv_wrap_repeats` (16; the trajectory UVs `uv_wrap_trajectory_repeats`,
  4), copying the vertices on the borders (Perafort PR87 SS8: 4 % more vertices). `stage-check` reads the cell's UVs back
  as 16-bit floats. Without the keys, and for DR2 stages, nothing changes.
- Installing IR stages (fork extension): a stage mod whose container retoc cannot list is now named in a warning.
  Before, it was taken for one without menu tables, so its stages could vanish from the menu without a word. When
  another mod's DT_Levels cannot be read, the warning now says the stacking check was skipped, and the folder it
  was read into is removed either way.
- IR stages (fork extension): no ring without ground between the drawn corridor and the vista. A vista triangle over a
  100 m cell the ground touches is dropped only when the ground covers all of it; covered vertices go down by `[vista]
  cover_sink_m` (1 m), so the coarser vista does not show through the ground. `Visuals.VistaCover.cs` (new). Without the
  key, and for DR2 stages, as before.
- The native ground's relief (fork extension): the MIC template extracted for it is read from `config/visuals.toml`
  (`relief_mic_template`), not kept as a second copy in `scripts/native-ground-lib.ps1`.
- The native ground's relief (fork extension): installing a stage into a work folder made before the relief no
  longer fails at `retoc to-zen` ("unexpected argument"). Extracting the relief's MIC template there
  (`Confirm-ReliefTemplate`) let retoc's output into the stage's mod folder path.
- IR stages (fork extension): where the service park's pad moves box-projected ground (the native ground, the ground
  bake's steep and lining sections)
  (`ServicePark.FlattenGround`), the moved triangles' box UVs are projected again on the plane their normal now
  points along most, so a steep batter's texture is no longer stretched (Perafort SS6: 7,852 triangles stretched,
  the stage check failed; it now passes). `NativeGround.Reproject.cs` (new), with one-line hooks.
- Game meshes by reference and the game's gantry (fork extension) are for IR stages only (`Ir.FromProducer`): a DR2
  stage (`mods/stage/build.ps1`) keeps its copies and its posts and banner whatever `config/visuals.toml` says. The
  export's 2 GiB check (`CheckExportRoom`) runs for IR stages only too.
- The start and finish gantries are placed both or neither (`GameMeshInstances.Refusal` checks both first): one
  refused no longer leaves its gate with the gantry and the posts.
- A game mesh read at a LOD above 0 (`acr_render.lod`) is placed by reference only if its LOD0, which the game draws,
  is clear of the road corridor; else it is copied at the LOD it passed at (`objects.by_reference.copied_lod0_on_road`).
- The vista's exclusion takes the road-look sections (`road:<style>`) too.
- `-Verify`: a mixed stage's `SurfaceTypes` may be the template's when the registry left the split out (its encoding
  check, `MenuSurfaces.SelfCheck`).
- The visuals mesh is measured before it is written (`ProcMesh.SectionBytes`; fork extension): when it would not fit
  in the gameplay cell, whose exports are written together under 2 GiB, `stage-build` stops with a message naming
  the largest sections instead of running out of memory while writing. `stage-selftest` checks the count against
  the writer.
- The road's ground codes of an IR from another producer (fork extension, `stage-build --ir-producer 1`, which
  `build.ps1` passes for a spec with `IrDir`) whose centreline runs over codes other than `[road] surfaces`
  (`RoadSurfaces`) are those found under the centreline itself; the samples 2 m either side still count towards each
  code's share but no longer bring in a code of their own. On a narrow road they landed on the verge (`DB0+`), which
  was then taken for road: its triangles got the road's UVs and `stage-build` failed "road UVs follow the road".
  DR2 stages keep the rule as it was (this fix first applied to them too).
- The visuals check accepts no drawn collider shapes only for an IR from another producer (`--ir-producer 1`), as
  meant; it also let through a DR2 stage built textured without DR2 textures (v1.7) that drew none.
- The ground checks of `stage-build` (raycasts at the gates and every metre along the centreline) no longer
  report a missing ground where a point falls on the edge two triangles share: float32 rounding put such a point
  just outside both (a slack of 1e-4 in the barycentric test). A 0.5 m LiDAR terrain mesh puts many points on edges.
- `acr-ref` reads the slot layout of `DMSplineComponent` (where `SplineCurves` and `MetaData` are) from the
  usmap instead of fixed slots 9 / 7, and steps over fixed-size properties before `SplineCurves`. ACR build
  26756580 has them at 2 / 0, so `stage-build` could not read the CenterSpline there. Without a usmap the old
  slots are used; a usmap that cannot be read is reported as any other error (exit code 2).
- `acr-ref export --out` streams the JSON to the file, so a large package (Sweden Vargåsen's baked collision,
  1.4 GB of JSON) no longer runs out of memory.
- `config/visuals.toml`: the start / finish gates use `MI_WallPlastic` and the `other` objects `MI_WallMetal`.
  ACR 0.7.0 (0.7.0.109370, Steam build 26756580) has no `MI_SurfaceGrass` or `MI_WallBasic`; a stage built with
  them imported a package the game does not have, and the install's check ("all hard imports resolve") refused it.

### Added

- IR stages (fork extension): a template with `acr_render` {`mesh`, `material`, `transform`} in `stage.json` is drawn
  with that game static mesh and material, read from the player's game at build time (`GameMesh.cs`), e.g. the game's
  W-beam guardrail; `acr-ref mesh-uv <mesh> --out f.obj` writes the mesh in a template's frame and prints each
  section's material path. Without `acr_render` nothing changes.
- Trees and other game meshes in their own materials (fork extension, IR stages): `acr_render.material` may be `null`
  (or absent): each section of the mesh is then drawn with the mesh's own material (e.g. a foliage mesh's bark and
  leaf MICs, imported with their own class) and its own normals, tangents and binormal sign, UV0..UV3 and vertex
  colours (the procedural mesh writer takes per-vertex colours and `bFlipTangentY`; `ProcMesh.cs`). `acr_render.lod`
  (optional, default 0) picks the LOD read; past the last one the last. A tree template (trunk shape class) with a game
  mesh is drawn with it instead of trunk prisms, unless it reaches into the road corridor (then its trunk shapes, as a
  render mesh falls back to its colliders); its colliders are kept in BakedData as before. Game meshes have their own
  per-instance limit, `max_game_mesh_triangles` (10000; other render meshes keep `max_mesh_triangles`, 4000), and
  sections whose material matches `game_mesh_skip_materials` (impostor and billboard cards) are not drawn (`[objects]`
  in `config/visuals.toml`). `acr-ref mesh-uv --lod N` shows another LOD and lists every LOD's triangles. A template
  with a `material` is drawn as before; DR2 stages are not affected.
- Decor objects (fork extension, IR stages): a template with `"decor": true`, an `acr_render` game mesh and no shapes
  (`bodies[].shapes` empty), e.g. ACRMapGenerator's grass clumps (`SM_Drygrass04`, `SM_HighGrass_01`, `SM_WildGrass01`)
  and low shrubs (`SM_Boxthorn01`), is drawn with that mesh like the game-mesh trees (its own materials, sections
  matching `game_mesh_skip_materials` left out, the mesh read once per template) and never collides: nothing goes into
  BakedData and nothing is counted as solid. `[objects]` in `config/visuals.toml`: `decor` (true; false: not drawn,
  reported) and `max_decor_triangles` (1500000) for all decor together; over it the instances farthest from the road
  edges are dropped. An instance whose mesh reaches into the road corridor as a solid render mesh may not is dropped,
  never drawn as a proxy. The report's `objects` block gives `decor_instances`, `decor_triangles`,
  `decor_dropped_budget`, `decor_dropped_road`, `decor_dropped_too_heavy`, `decor_export_bytes`, `decor_export_share`
  and a line per template (`decor_templates`) with its export bytes per instance (~100 per vertex with UV0 only: a
  110-triangle grass clump ~21 KB, the 3222-triangle boxthorn ~870 KB). `decor: true` on a template with shapes is
  ignored (listed in `decor_ignored_with_shapes`). Without decor templates nothing changes.
- Game meshes by reference (fork extension, IR stages, off unless asked): with `[objects] game_mesh_by_reference = true`
  in `config/visuals.toml` the game meshes drawn in their own materials (trees, houses, decor) are placed as
  components of the visuals host's `SplinesActor` instead of being copied into the visuals mesh: one
  `HierarchicalInstancedStaticMeshComponent` per (mesh, material override) with a cluster tree built as the engine
  does, or one `StaticMeshComponent` per instance where a material does not allow instancing (the buildings'
  `M_MasterBuildings`). The game then draws them with their own LODs, impostors and wind, and the stage container
  holds no copy of their vertices (Perafort SS1: 1.37 GB container, 5.9 M visuals triangles -> 0.36 GB, 0.56 M
  triangles; 5280 instances in 74 components). Collision stays off (colliders in BakedData as before); the same checks decide which
  instances are drawn; mirrored instances stay in the visuals mesh. `stage-check` reads the components back (matrices
  against the IR, LOD0 handedness, physics bounds, road corridor), `stage-verify` and the new `acr-ref
  game-mesh-verify` read them through CUE4Parse; the report's `objects.by_reference` block lists them per mesh.
  `LegacyPackage` can append exports (`AddExport`, `SetExportDeps`, `FindOrAddImport`), growing the export map,
  depends and preload tables; `stage-selftest` covers it and the cluster tree. Off by default; DR2 stages are not
  affected.
- IR stages with a ground bake (fork extension): an object class with `object_<class>_texture` in `[textured]` of
  `config/visuals.toml` is drawn with that game texture (a new MIC, box-mapped every `object_<class>_tile_m`) instead
  of its flat colour: metal (guardrails), rock (retaining walls), concrete.
- Road looks a spec can ask for with `VisualStyle` (fork extension, IR stages): `[textured.tarmac_montecarlo]`,
  `tarmac_alsace`, `tarmac_alsace_dark`, `tarmac_greece`, `gravel_elatia`, `snow_vargasen` in `config/visuals.toml`.
- A road of several surface kinds drawn with each kind's look (fork extension, IR stages): the spec's `VisualStyles`
  (`gen-ir-spec.ps1 -VisualStyles "Gravel=gravel_elatia"`, `stage-build --visuals-road-styles`) puts the road's
  triangles of each listed kind (by their physical material: Tarmac, Gravel, Snow) in a section of their own with that
  style's road material, UVs and vertex colour (`RoadLooks.cs`); the rest keep `VisualStyle`'s. Without it the road
  is one section as before. Where the surface
  changes: see Changed above.
- Ground drawn with a lining texture of its own by surface code (fork extension, IR stages with a ground bake;
  `GroundLooks.cs`): `ground_look_<code> = "<lining>"` in `[textured]` of `config/visuals.toml` puts the collision
  triangles of that code in a section of their own, "terrain:lining_<lining>", drawn with `ground_<lining>_texture`
  (a new MIC, box-mapped every `ground_<lining>_tile_m`) instead of the ground bake. ACRMapGenerator's lined ditches:
  `DitchConcrete` in Monte Carlo's light grey wall concrete (`T_ConcreteWall01_B`), `DitchGravel` in Wales' brownish
  gravel on soil (`T_GravelOnSoil_00_BC`), 2 m tiles; its bare rock, `GroundRock` (physics `PM_SurfaceRock`), in the
  steep texture (Monte Carlo's `T_Rock_Surface_rmshykp0_2K_D`), 4 m tiles. Without such codes nothing changes; DR2
  stages are not affected.
- The menu's surface split of a stage with several surface kinds (fork extension, IR stages; `MenuSurfaces.cs`, called
  from `registry`): the variant's `SurfaceTypes` (the stage card) from the Stage IR's `surface_mix` (e.g. Tarmac 66,
  Gravel 34, as Elatia's Gravel 85, Tarmac 15), each sector's `SurfaceType` from the kind of most of it, and a new
  location's `SurfaceTypesData` from its stages' split by length. A stage of one kind, or without `surface_mix` (DR2
  stages), keeps the vanilla surface stage's 100 % as before. The bytes are checked first against Elatia's and Greece's
  rows; `verify` accepts the split.

- IR stages' pacenote words reach the game (#88): a corner row says the token's `pre` words before the corner (after
  the conjunction: "Into Caution Right3") and its `extras` after its modifiers ("Right3 Tightens OverCrest"); a `note`
  token (words with no corner) is a row of its own words at its span. They are the game's token names
  (`DT_PacenoteTokens_EA`), written as they are. The stage-build report counts them (`words`, `note_rows`).
- `config/sky.toml`: an `estonia` section (South Estonia, a July afternoon).
- The sky of an IR stage is the sun of its own place: `gen-ir-spec.ps1` writes the spec's `Sky` from the IR's
  `coordinates.start_geo` (a local summer afternoon; the time zone is `-SkyTimeZone`, the legal one ACRMG passes,
  else the longitude's hour), and `mods/additive/build.ps1` passes it as a `[stage]` section of a copy of
  `config/sky.toml`. `-SkySection` still picks a section instead.
- A gravel IR stage that is mostly `GravelFine` (the gravel of ACR's Greek stages; `GravelHard` is Wales') gets the Greek
  gravel road look: `[textured.gravel_fine]` in `config/visuals.toml` (Loutraki's `MI_LoutrakiGravel1`, in the UV layout
  of its road meshes), chosen by `gen-ir-spec.ps1` (`-VisualStyle`, the spec's `VisualStyle`) and passed by
  `mods/additive/build.ps1` as `--visuals-style`. `-VisualStyle gravel_hard` keeps Hafren's gravel road by choice.
- `gen-ir-spec.ps1`: the menu surface (Gravel / Tarmac / Snow) comes from the IR's `location.surface` when the IR gives
  one; otherwise from the longest surface, where cobblestones now count as Tarmac.
- IR `sources.credit` is appended to the location info-box text.
- `acr-ref pacenote-survey --table <table> --cell <cell> --dump <prefix>`: any stock stage's pace-note rows and its
  CenterSpline as CSV, for calibrating pace-note generators outside the tool.
- Every DiRT Rally 2.0 stage that fits (106 of 156, start to finish at most 9 km) can be built.
  The launcher still starts with the recommended 30. In Choose stages, `all` selects every stage
  that fits and `default` restores the 30. The 50 longer stages are listed and cannot be built.

## [0.1.0-beta.1] - Unreleased

First public beta (not yet published). Brings stages from *DiRT Rally 2.0* into *Assetto Corsa
Rally*, built locally on your PC from your own copies of both games.

### Added

- 30 stages across 13 locations (Argentina, Australia, Finland, Monte Carlo, Germany, Greece,
  New Zealand, Poland, Scotland, Spain, Sweden, USA and Wales), listed in `config/stages.toml`.
  Stages appear next to the vanilla ones in the stage menus.
- Per-stage generated menu images (route map, track map, height profile) and loading backdrops.
- Pace notes generated for each stage, using the game's own call tokens.
- Offline verification of every built stage and of the menu registry before installing.
- Installer script that hard-links the generated files into the game's `~mods` folder, and an
  uninstall switch that removes only files this project created (`zz_acrxs_*`).
- Repository hygiene: dual MIT OR Apache-2.0 licensing, third-party notices, contribution and
  security policies, and `scripts/check-repo-content.ps1`, which refuses game-derived files in
  the repository.