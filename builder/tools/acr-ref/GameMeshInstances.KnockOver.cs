using System.Buffers.Binary;
using System.Numerics;
using System.Text;
using System.Text.Json.Nodes;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): templates with `knock_over: true` (ACRMapGenerator's rally signs, cones, barriers): the
/// game's own loose props, which the car knocks over, instead of a picture of them it drives through.
///
/// The game's stages place such a prop as an actor of its own, BC_PhysicsActor_C (Hafren South has 257: signs, cones):
/// a StaticMeshActor with a PhysicsActorComponent, whose StaticMeshComponent simulates (Chaos, profile PhysicsActor,
/// asleep until something hits it). The level's BC_PhysicsActorsManager_C, which stays in the stages built on Hafren,
/// looks after them. Here each instance gets the same three exports in the gameplay cell, with the properties and native
/// data of Hafren's (cell DPWD6NY7TAW3DBARDMEKGLFYU), its mesh, materials, place and turn.
///
/// What is knocked over falls on Unreal's collision, which a stage built here does not have (the car drives on the
/// Kunos BakedData, the ground drawn has no collision): without any it would drop out of the world. So the ground around
/// each one (Reach) is laid with tiles: an invisible box per cell of a Tile-wide lattice, its top on the ground drawn
/// (the corners' mean height and slope), all of them in one HierarchicalInstancedStaticMeshComponent of the engine's
/// cube, the root of an actor of its own. The car does not feel them.
///
/// A template's `mass_kg` is its mass in place of the mesh's (Munster's branches that hold the barbed wire: 150 kg), as
/// the game's own: bOverrideMass and MassInKgOverride in the mesh's BodyInstance.
///
/// Only instances that would be placed by reference; the others, and IRs without the field, build as before.
internal sealed partial class GameMeshInstances
{
    const string KnockPackage = "/Game/Data/Environments/Common/BC_PhysicsActor", KnockClass = "BC_PhysicsActor_C";
    const string KnockActor = "AcrMgKnockOver", KnockGround = "AcrMgKnockOverGround", Cube = "/Engine/BasicShapes/Cube";
    const double Tile = 300, Reach = 1500, Thick = 100, Sink = 1, Steepest = 1.2;   // cm; Steepest: rise per cm, a wall beyond it

    readonly List<(string mesh, string? material, Instance inst)> _knock = new();
    List<double[]>? _tiles;   // the ground under them, laid before the cell is written (LayGround)
    HashSet<string> _knockTemplates = [];
    Dictionary<string, double> _knockMass = [];

    /// The IR's templates that the car knocks over.
    public static HashSet<string> KnockOverTemplates(JsonNode? objects) =>
        [.. (objects?["templates"] as JsonObject ?? []).Where(t => t.Value?["knock_over"] is JsonValue v && v.TryGetValue<bool>(out var on) && on).Select(t => t.Key)];

    /// The knock_over templates' mass_kg, where they have one (a number > 0).
    public static Dictionary<string, double> KnockOverMasses(JsonNode? objects) => KnockOverTemplates(objects)
        .Where(t => objects!["templates"]![t]!["mass_kg"] is not null).ToDictionary(t => t, t => objects!["templates"]![t]!["mass_kg"] is JsonValue v && v.TryGetValue<double>(out var kg) && kg > 0
            ? kg : throw new InvalidDataException($"{t}: mass_kg is not a number > 0"));

    public void KnockOver(JsonNode? objects) { _knockTemplates = KnockOverTemplates(objects); _knockMass = KnockOverMasses(objects); }

    /// Takes an instance of a knock_over template (TryAdd's checks done); false: not one, or sheared.
    bool TakeKnockOver(string mesh, string? material, string template, string id, double[] m)
    {
        if (!_knockTemplates.Contains(template) || Trs(m) is not { } t || TrsError(m, t, Info(mesh)) > 0.5) return false;
        _knock.Add((mesh, material, new(template, id, m)));
        _knockIds.Add(id);
        return true;
    }

    /// Takes an instance as one the car knocks over, or says why not: TryAdd's checks, then a knock_over template and
    /// no shear; never placed as a component instead (a drive's own objects, Visuals.AddDriveObjects).
    public bool TryKnockOver(string mesh, string? material, string template, string id, double[] m, out string why)
    {
        why = !_knockTemplates.Contains(template) ? "not a knock_over template" : Refusal(mesh, material, m);
        if (why.Length == 0 && !TakeKnockOver(mesh, material, template, id, m)) why = "the transform is not location / rotation / scale (shear)";
        return why.Length == 0;
    }

    /// Lays the ground under what was taken so far, for a cell written once the visuals' sections are gone (a drive's
    /// own objects: Variants.Drive.Finish). ground: the visuals sections of the ground drawn.
    public void LayGround(IReadOnlyList<ProcMesh.Section> ground) =>
        _tiles = Tiles(ground, _knock.Select(k => new V3(k.inst.M[12], k.inst.M[13], k.inst.M[14])).ToList());

    /// Writes the actors and the tiles under them into the gameplay cell and adds them to the level's actors; the report
    /// (null: none). ground: the visuals sections of the ground drawn; null: the ground laid before (LayGround).
    public JsonObject? WriteKnockOver(LegacyPackage cell, TypeMappings mappings, IReadOnlyList<ProcMesh.Section>? ground)
    {
        if (_knock.Count == 0) return null;
        var props = new Props(mappings);
        int splines = Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportClass(e) == "SplinesActor");
        int level = cell.ExportOuter(splines) - 1;
        if (cell.ExportClass(level) != "Level") throw new InvalidDataException("the SplinesActor's outer is not the level");
        int Package(string path) => cell.FindOrAddImport("/Script/CoreUObject", "Package", 0, path);
        int Class(string script, string cls) => cell.FindOrAddImport("/Script/CoreUObject", "Class", Package(script), cls);
        int Asset(string path, string cls) => cell.FindOrAddImport("/Script/Engine", cls, Package(path), path[(path.LastIndexOf('/') + 1)..]);

        foreach (var name in new[] { KnockActor, "PhysicsActor", PoleActor, "PhysicsActorComponent", "StaticMeshComponent0", KnockGround }) cell.AddExportName(name);   // before an import brings one in as a header-only name
        int bp = Package(KnockPackage), actorClass = cell.FindOrAddImport("/Script/Engine", "BlueprintGeneratedClass", bp, KnockClass);
        int actorCdo = cell.FindOrAddImport(KnockPackage, KnockClass, bp, "Default__" + KnockClass);
        int meshClass = Class("/Script/Engine", SmcClass), meshTemplate = cell.FindOrAddImport("/Script/Engine", SmcClass, actorCdo, "StaticMeshComponent0");
        int physClass = Class("/Script/acr", "PhysicsActorComponent");
        int physTemplate = cell.FindOrAddImport("/Script/acr", "PhysicsActorComponent", actorClass, "PhysicsActor_GEN_VARIABLE");

        // a tape's poles are the game's own class for them (GameMeshInstances.Tape.cs)
        int poleClass = Class("/Script/acr", PoleClass), poleCdo = cell.FindOrAddImport("/Script/acr", PoleClass, Package("/Script/acr"), "Default__" + PoleClass);
        int polePhys = cell.FindOrAddImport("/Script/acr", "PhysicsActorComponent", poleCdo, "PhysicsActorComponent"), poleMesh = cell.FindOrAddImport("/Script/Engine", SmcClass, poleCdo, "StaticMeshComponent0");

        var actors = new List<int>();
        var list = new JsonArray();
        foreach (var ((mesh, material, inst), n) in _knock.Select((k, n) => (k, n)))
        {
            var over = Overrides(material, Info(mesh), m => Asset(m, MaterialClass(m)));
            int meshImport = Asset(mesh, "StaticMesh");
            bool pole = _poleIds.Contains(inst.Id);
            var (cls, cdo, physT, meshT) = pole ? (poleClass, poleCdo, polePhys, poleMesh) : (actorClass, actorCdo, physTemplate, meshTemplate);
            int actor = cell.AddExport(cls, cdo, level + 1, pole ? PoleActor : KnockActor, n + 1, 0x8, false, []);
            int phys = cell.AddExport(physClass, physT, actor, pole ? "PhysicsActorComponent" : "PhysicsActor", 0, pole ? 0x40008u : 0, false, pole ? props.PoleComponent() : props.PhysicsActorComponent());
            int comp = cell.AddExport(meshClass, meshT, actor, "StaticMeshComponent0", 0, 0x40008, false, props.KnockOverMesh(meshImport, over, Trs(inst.M)!.Value, _knockMass.GetValueOrDefault(inst.Template)));
            cell.SetExportData(actor - 1, pole ? props.PoleActorData(phys, comp, inst.Id) : props.KnockOverActor(phys, comp, inst.Id));
            cell.SetExportDeps(actor - 1, [], [phys, comp], pole ? [cls, cdo] : [cls, cdo, meshT], [level + 1]);
            cell.SetExportDeps(phys - 1, [], [], [physT, physClass], [actor]);
            cell.SetExportDeps(comp - 1, [], [meshImport, .. (over ?? []).Where(x => x != 0).Distinct()], [meshT, meshClass], [actor]);
            if (pole) _poles[inst.Id] = (actor, comp, inst.M);
            actors.Add(actor - 1);
            list.Add(new JsonObject { ["export"] = cell.ExportName(actor - 1), ["id"] = inst.Id, ["template"] = inst.Template, ["mesh"] = mesh });
        }

        var tapes = WriteTapes(cell, props, level, actors);

        var tiles = ground is not null ? Tiles(ground, _knock.Select(k => new V3(k.inst.M[12], k.inst.M[13], k.inst.M[14])).ToList())
                  : _tiles ?? throw new InvalidOperationException("knock-over: no ground laid under them (LayGround)");
        if (tiles.Count > 0)
        {
            int actorBase = Class("/Script/Engine", "Actor"), actorBaseCdo = cell.FindOrAddImport("/Script/Engine", "Actor", Package("/Script/Engine"), "Default__Actor");
            int hism = Class("/Script/Engine", HismClass), hismCdo = cell.FindOrAddImport("/Script/Engine", HismClass, Package("/Script/Engine"), "Default__" + HismClass);
            var info = new MeshInfo { Path = Cube, Lod0Vertices = 24, LodCount = 1, Extent = [50, 50, 50], Radius = 50 * Math.Sqrt(3) };   // the engine's: 1 m, its origin in its middle
            var tree = Tree.Build(tiles, info, Math.Clamp(16384 / info.Lod0Vertices, 1, 1024));
            int cube = Asset(Cube, "StaticMesh");
            int actor = cell.AddExport(actorBase, actorBaseCdo, level + 1, KnockGround, 0, 0x8, false, []);
            int comp = cell.AddExport(hism, hismCdo, actor, KnockGround, 0, 0x8, false,
                                      props.Hism(cube, null, 0, tree.Order.Select(k => tiles[k]).ToList(), tree, info, Seed(KnockGround), solid: true));
            cell.SetExportData(actor - 1, props.GroundActor(comp));
            cell.SetExportDeps(actor - 1, [], [comp], [actorBase, actorBaseCdo], [level + 1]);
            cell.SetExportDeps(comp - 1, [], [cube], [hism, hismCdo], [actor]);
            actors.Add(actor - 1);
        }
        cell.AddExportDeps(level, "CBS", actors.Select(a => a + 1));
        cell.SetExportData(level, RaceSectors.WithActors(cell, level, [splines], actors));
        Console.WriteLine($"visuals: {_knock.Count} objects the car knocks over, {tapes?.Count ?? 0} lengths of tape it breaks, {tiles.Count} tiles of ground under them");
        return new JsonObject { ["instances"] = _knock.Count, ["ground_tiles"] = tiles.Count, ["tile_m"] = Tile / 100, ["reach_m"] = Reach / 100, ["list"] = list, ["tapes"] = tapes };
    }

    /// The boxes (matrices of the 1 m cube) whose tops are the ground within Reach of the places (UE cm).
    static List<double[]> Tiles(IReadOnlyList<ProcMesh.Section> ground, List<V3> places)
    {
        var cells = new SortedDictionary<(int x, int y), (double d, double z)>();   // each with its nearest place: how far (squared), how high
        int r = (int)Math.Ceiling(Reach / Tile);
        foreach (var p in places)
        {
            int cx = (int)Math.Floor(p.X / Tile), cy = (int)Math.Floor(p.Y / Tile);
            for (int x = cx - r; x <= cx + r; x++)
                for (int y = cy - r; y <= cy + r; y++)
                {
                    double d = Math.Pow((x + 0.5) * Tile - p.X, 2) + Math.Pow((y + 0.5) * Tile - p.Y, 2);
                    if (d <= Reach * Reach && !(cells.TryGetValue((x, y), out var c) && c.d <= d)) cells[(x, y)] = (d, p.Z);
                }
        }
        // the lattice's corners in use: the height of the place nearest them, and of the ground nearest to that (a road
        // over another one)
        var at = new Dictionary<(int x, int y), (double d, double z)>();
        foreach (var ((x, y), c) in cells)
            foreach (var k in new[] { (x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1) })
                if (!at.TryGetValue(k, out var known) || c.d < known.d) at[k] = c;
        var z = at.Keys.ToDictionary(k => k, _ => double.NaN);
        foreach (var s in ground)
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]], c = s.Pos[(int)s.Idx[t + 2]];
                int x1 = (int)Math.Floor(Math.Max(a.X, Math.Max(b.X, c.X)) / Tile), y1 = (int)Math.Floor(Math.Max(a.Y, Math.Max(b.Y, c.Y)) / Tile);
                for (int x = (int)Math.Ceiling(Math.Min(a.X, Math.Min(b.X, c.X)) / Tile); x <= x1; x++)
                    for (int y = (int)Math.Ceiling(Math.Min(a.Y, Math.Min(b.Y, c.Y)) / Tile); y <= y1; y++)
                    {
                        if (!z.TryGetValue((x, y), out double known)) continue;
                        double px = x * Tile, py = y * Tile, d = ((double)b.Y - c.Y) * (a.X - c.X) + ((double)c.X - b.X) * (a.Y - c.Y);
                        if (Math.Abs(d) < 1e-6) continue;
                        double u = ((b.Y - c.Y) * (px - c.X) + (c.X - b.X) * (py - c.Y)) / d, v = ((c.Y - a.Y) * (px - c.X) + (a.X - c.X) * (py - c.Y)) / d;
                        if (u < -1e-6 || v < -1e-6 || u + v > 1 + 1e-6) continue;
                        double h = u * a.Z + v * b.Z + (1 - u - v) * c.Z;
                        double near = at[(x, y)].z;
                        if (!(Math.Abs(h - near) >= Math.Abs(known - near))) z[(x, y)] = h;
                    }
            }
        var tiles = new List<double[]>();
        foreach (var (x, y) in cells.Keys)
        {
            double h00 = z[(x, y)], h10 = z[(x + 1, y)], h01 = z[(x, y + 1)], h11 = z[(x + 1, y + 1)];
            double gx = (h10 + h11 - h00 - h01) / 2 / Tile, gy = (h01 + h11 - h00 - h10) / 2 / Tile;
            if (!(Math.Abs(gx) <= Steepest && Math.Abs(gy) <= Steepest)) continue;   // a wall, or no ground (NaN)
            V3 X = Unit(new(1, 0, gx)), N = Unit(new(-gx, -gy, 1)), Y = new(N.Y * X.Z - N.Z * X.Y, N.Z * X.X - N.X * X.Z, N.X * X.Y - N.Y * X.X);
            double sx = Tile * Math.Sqrt(1 + gx * gx) / 100, sy = Tile * Math.Sqrt(1 + gy * gy) / 100, sz = Thick / 100;
            var o = new V3((x + 0.5) * Tile, (y + 0.5) * Tile, (h00 + h10 + h01 + h11) / 4) - N * (Thick / 2 + Sink);
            tiles.Add([X.X * sx, X.Y * sx, X.Z * sx, 0, Y.X * sy, Y.Y * sy, Y.Z * sy, 0, N.X * sz, N.Y * sz, N.Z * sz, 0, o.X, o.Y, o.Z, 1]);
        }
        return tiles;
        static V3 Unit(V3 v) => v * (1 / v.Length);
    }

    /// Tiles on two sheets of ground over each other, 0 and 6 m up, for a prop on either (StageSelfTest.Fork.cs).
    internal static string? SelfTestTiles()
    {
        var s = new ProcMesh.Section();
        foreach (float z in new[] { 0f, 600f })
        {
            uint b = (uint)s.Pos.Count;
            s.Pos.AddRange([new(-3000, -3000, z), new(3000, -3000, z), new(3000, 3000, z), new(-3000, 3000, z)]);
            s.Idx.AddRange([b, b + 1, b + 2, b, b + 2, b + 3]);
        }
        foreach (double z in new[] { 0.0, 600.0 })
        {
            var tops = Tiles([s], [new V3(50, 50, z + 5)]).Select(m => Apply(m, 0, 0, 50).Z).ToList();
            if (tops.Count == 0 || tops.Any(t => Math.Abs(t - (z - Sink)) > 1e-6)) return $"prop at {z} cm: {tops.Count} tiles at {string.Join(", ", tops.Distinct().Take(3))}";
        }
        return Tiles([s], [new V3(20000, 0, 0)]).Count == 0 ? null : "tiles where there is no ground";
    }

    sealed partial class Props
    {
        static byte[] Str(string s) => [.. I32(s.Length + 1), .. Encoding.Latin1.GetBytes(s), 0];

        /// An actor's label as its data has it (ActorData), to find it by.
        public static byte[] Label(string id) => Str(id);

        /// As every one of Hafren's: made by the blueprint's construction script (CreationMethod 1), then two empty int32.
        public byte[] PhysicsActorComponent() =>
            [.. Scripted("PhysicsActorComponent").Bytes(), .. new byte[8]];

        /// A component made by its blueprint's construction script.
        Block Scripted(string cls) => new Block(this, cls).Set("UCSSerializationIndex", "IntProperty", null)
            .Set("bNetAddressable", "BoolProperty", [1]).Set("CreationMethod", "EnumProperty", [1]);

        /// The mesh, its place and turn, its mass if not the mesh's (0: the mesh's); the rest (simulates, asleep, its
        /// profile) is the template's. Without a shadow: a floodlight's, whose own light is under it.
        public byte[] KnockOverMesh(int mesh, int[]? over, TrsValue t, double mass = 0, bool shadow = true)
        {
            var b = new Block(this, SmcClass).Set("StaticMesh", "ObjectProperty", I32(mesh))
                .Set("RelativeLocation", "StructProperty", Doubles(t.Location.X, t.Location.Y, t.Location.Z))
                .Set("RelativeRotation", "StructProperty", Doubles(t.Pitch, t.Yaw, t.Roll));
            if (Math.Max(Math.Abs(t.Scale.X - 1), Math.Max(Math.Abs(t.Scale.Y - 1), Math.Abs(t.Scale.Z - 1))) > 1e-4)
                b.Set("RelativeScale3D", "StructProperty", Doubles(t.Scale.X, t.Scale.Y, t.Scale.Z));
            if (over is not null) b.Set("OverrideMaterials", "ArrayProperty", Ints(over));
            if (!shadow) b.Set("CastShadow", "BoolProperty", null);
            // as Munster's branch poles, without the MaxAngularVelocity of 3599.9998 they all have (the editor's 3600
            // deg/s back from radians, every pole of Sisteron's too, with no mass of its own)
            if (mass > 0) b.Set("BodyInstance", "StructProperty", new Block(this, "BodyInstance")
                .Set("MassInKgOverride", "FloatProperty", BitConverter.GetBytes((float)mass)).Set("bOverrideMass", "BoolProperty", [1]).Bytes());
            return [.. b.Bytes(), .. SmcNative];
        }

        /// The blueprint's one property (PhysicsActor, slot 0: it is not in the usmap) comes before StaticMeshActor's.
        public byte[] KnockOverActor(int phys, int comp, string id) => ActorData(id, id,
            new(0, I32(phys)), new(Own("StaticMeshComponent"), I32(comp)), new(Own("RootComponent"), I32(comp)),
            new(Own("bCanBeInCluster", "BoolProperty"), null), new(Own("BlueprintCreatedComponents", "ArrayProperty"), Ints([phys])));

        int Own(string prop, string type = "ObjectProperty") => Slot("StaticMeshActor", prop, type).slot + 1;

        public byte[] GroundActor(int comp) => PlainActor(KnockGround, comp);

        /// An engine Actor whose one component is its root.
        public byte[] PlainActor(string name, int comp) => ActorData(name, name,
            new(Slot("Actor", "RootComponent", "ObjectProperty").slot, I32(comp)), new(Slot("Actor", "InstanceComponents", "ArrayProperty").slot, Ints([comp])));

        /// An actor's properties, then what Hafren's have after them: no object guid, the label (null: none),
        /// two guids (the first the actor's own; the second empty).
        static byte[] ActorData(string id, string? label, params KeyValuePair<int, byte[]?>[] values)
        {
            var v = values.OrderBy(x => x.Key).ToList();
            using var ms = new MemoryStream();
            using var w = new BinaryWriter(ms);
            Unv.WriteHeader(w, v.Select(x => new Unv.Slot(x.Key, x.Value is null)).ToList());
            foreach (var x in v) if (x.Value is not null) w.Write(x.Value);
            w.Write(0); w.Write(1); w.Write(label is null ? I32(0) : Str(label));
            w.Write(System.Security.Cryptography.MD5.HashData(Encoding.UTF8.GetBytes("AcrMg:" + id)));
            w.Write(new byte[16]);
            return ms.ToArray();
        }
    }

    // ---------------- offline check (stage-check) ----------------

    /// Reads the actors back from the cell: one per instance of the IR's knock_over templates that the report lists,
    /// in the level, with its two components, its mesh, its place and its mass as the IR has them; and the ground's tiles.
    /// instances: those the cell holds (default the IR's shared objects.instances; a drive's own: its drive_objects),
    /// with the main's templates; pad: the service park's, which they were settled on (ServiceParkObjects).
    public static int CheckKnockOver(LegacyPackage cell, StageBuild.Ir ir, StageBuild.Placement pl, JsonNode? report, Func<DefaultFileProvider> openGame, TextWriter w,
                                     JsonArray? instances = null, ServicePark.Pad? pad = null, string what = "")
    {
        if (report?["list"] is not JsonArray listed) return 0;
        using var game = openGame();
        var props = new Props(game.MappingsForGame!);
        var exports = Enumerable.Range(0, cell.ExportCount).ToList();
        int level = exports.Single(e => cell.ExportClass(e) == "Level");
        var inLevel = cell.ExportDeps(level).Where(d => d.kind == "CBS").Select(d => d.index).ToHashSet();
        var actors = exports.Where(e => cell.ExportClass(e) is KnockClass or PoleClass).ToDictionary(cell.ExportName);
        var children = exports.ToLookup(cell.ExportOuter);
        var byId = (instances ?? ir.Objects["instances"]!.AsArray()).ToDictionary(i => i!["id"]!.GetValue<string>(), i => i!);
        var known = KnockOverTemplates(ir.Objects);
        var masses = KnockOverMasses(ir.Objects);
        V3 Ue(Vector3 v) => pl.ToUe([v.X, v.Y, v.Z]);
        double worst = 0;
        var problems = new List<string>();
        foreach (var x in listed)
        {
            string name = x!["export"]!.GetValue<string>(), id = x["id"]!.GetValue<string>(), mesh = x["mesh"]!.GetValue<string>();
            if (!actors.TryGetValue(name, out int a) || !inLevel.Contains(a + 1)) { problems.Add($"{name}: not in the level"); continue; }
            var comps = children[a + 1].ToDictionary(cell.ExportName);
            if (comps.Count != 2 || !comps.ContainsKey(cell.ExportClass(a) == PoleClass ? "PhysicsActorComponent" : "PhysicsActor") || !comps.TryGetValue("StaticMeshComponent0", out int c)) { problems.Add($"{name}: components {string.Join(", ", comps.Keys)}"); continue; }
            var r = Parse(props, SmcClass, cell.GetExportData(c));
            string path = r.Mesh < 0 ? cell.ImportName(-cell.ImportOuter(-r.Mesh - 1) - 1) : "";
            if (r.Error is not null || path != mesh || r.Matrices.Count != 1) { problems.Add($"{name}: mesh {path} {r.Error}"); continue; }
            if (!byId.TryGetValue(id, out var inst) || !known.Contains(inst["template"]!.GetValue<string>())) { problems.Add($"{name}: {id} is not one the IR knocks over"); continue; }
            double kg = masses.GetValueOrDefault(inst["template"]!.GetValue<string>());
            if (r.OverrideMass != kg > 0 || Math.Abs(r.MassKg - kg) > 1e-3) { problems.Add($"{name}: mass {(r.OverrideMass ? $"{r.MassKg} kg" : "the mesh's")}, the IR has {(kg > 0 ? $"{kg} kg" : "the mesh's")}"); continue; }
            var place = ObjectColliders.Trs(ir.Objects["templates"]![inst["template"]!.GetValue<string>()]?["acr_render"]?["transform"]);
            var mi = ObjectColliders.Trs(inst["transform"]);
            ServiceParkObjects.Settle(pad, ref mi, Ue);
            var exp = UeMatrix(place * mi, Ue);
            foreach (var (px, py, pz) in new[] { (0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (0.0, 0.0, 100.0) })
                worst = Math.Max(worst, (Apply(r.Matrices[0], px, py, pz) - Apply(exp, px, py, pz)).Length);
        }
        int groundOf = exports.FindIndex(e => cell.ExportClass(e) == HismClass && cell.ExportName(e) == KnockGround);
        var tiles = groundOf < 0 ? null : Parse(props, HismClass, cell.GetExportData(groundOf));
        bool ok = problems.Count == 0 && worst <= 1 && actors.Count == listed.Count && tiles is { Error: null } && tiles.Matrices.Count == report["ground_tiles"]!.GetValue<int>();
        w.WriteLine($"{Advisory.Verdict(ok, "knock over", out var bad)} {what}objects the car knocks over: {listed.Count - problems.Count} of {listed.Count} actors in the level as the IR places them, with the mass it gives " +
                    $"(max {worst:0.###} cm), {tiles?.Matrices.Count ?? 0} tiles of ground under them {tiles?.Error}" + (problems.Count > 0 ? $"; {string.Join("; ", problems.Take(5))}" : ""));
        return (bad ? 1 : 0) + CheckTapes(cell, ir, props, report, inLevel, Ue, w);
    }

    /// Which of the ids an actor of the cell the car knocks over is named by (its label: the IR instance id).
    public static List<string> Holding(LegacyPackage cell, IEnumerable<string> ids)
    {
        var data = Enumerable.Range(0, cell.ExportCount).Where(e => cell.ExportClass(e) is KnockClass or PoleClass).Select(cell.GetExportData).ToList();
        return [.. ids.Where(id => data.Any(d => d.AsSpan().IndexOf(Props.Label(id)) >= 0))];
    }
}
