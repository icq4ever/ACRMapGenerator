using System.Numerics;
using System.Text.Json.Nodes;
using CUE4Parse.MappingsProvider;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): what a stage has for the night (ACRMapGenerator's floodlights and fireworks), as actors of
/// the gameplay cell with the exports, properties and native data the game's own have.
///
/// A template with `acr_light` beside its acr_render: a portable floodlight. The game's (Hafren South's service park) is a
/// StaticMeshActor of the lamp's mesh and, on its own, a RectLight under the lamp, there straight down. Each has an
/// EnvLitEntityControllerBase of the type Rally: the level's BC_EnvironmentLightsManager_C, the host's, switches those on
/// from 19:00 to 7:00. Not their tag, ServicePark: the light is not the service park's.
///
/// A template with `acr_fireworks`: BC_Fireworks_C (Bollene, Sisteron and Vargasen have 39), nothing to be seen on the
/// ground. It sends up `count` shells, one of its `systems` each, `interval_s` apart, once the car goes by its trigger: a
/// SplineEventTrigger, the child actor of its SpawnTrigger, which finds its own place along the road from where it
/// stands (the instance's `trigger`). At what time of day it does is the game's own choice (bUseManualSpawnRange, not set).
internal sealed partial class GameMeshInstances
{
    const string LampActor = "AcrMgFloodlight", LampLight = "AcrMgFloodlightLight", LitController = "EnvLitEntityControllerBase";
    const string FireworksPackage = "/Game/Effects/Fireworks/Blueprints/BC_Fireworks", FireworksClass = "BC_Fireworks_C", FireworksActor = "AcrMgFireworks";
    const string Triggers = "SplineEventTrigger", TriggerActor = "AcrMgFireworksTrigger";
    const byte RallyLit = 2;   // EEnvLitEntityType::Rally

    /// acr_light: where the light is in the mesh's own frame (m; x, y, z up), which way it looks there, and what it gives.
    sealed record Lamp(V3 At, V3 Aim, double Candela, double RadiusM, double Temperature, double SizeM)
    {
        public static Lamp Of(string template, JsonNode n)
        {
            double Num(string k) => n[k] is JsonValue v && v.TryGetValue<double>(out var d) && d > 0 ? d : throw new InvalidDataException($"{template}: acr_light.{k} is not a number > 0");
            V3 Three(string k) => (n[k] as JsonArray)?.Select(x => x!.GetValue<double>()).ToArray() is { Length: 3 } v ? new V3(v[0] * 100, v[1] * 100, v[2] * 100) : throw new InvalidDataException($"{template}: acr_light.{k} is not three numbers");
            var aim = n["aim"] is null ? Down : Three("aim");
            if (aim is { X: 0, Y: 0, Z: 0 }) throw new InvalidDataException($"{template}: acr_light.aim is no direction");
            return new(Three("at"), aim, Num("candela"), Num("radius_m"), Num("temperature_k"), Num("size_m"));
        }

        static readonly V3 Down = new(0, 0, -100);

        /// Where the light is and its pitch and yaw (degrees), for a lamp with this matrix.
        public (V3 at, double pitch, double yaw) Place(double[] m)
        {
            V3 at = Apply(m, At.X, At.Y, At.Z), to = Apply(m, At.X + Aim.X, At.Y + Aim.Y, At.Z + Aim.Z);
            double x = to.X - at.X, y = to.Y - at.Y, z = to.Z - at.Z, flat = Math.Sqrt(x * x + y * y);
            return flat < 1e-6 * Math.Abs(z) ? (at, z < 0 ? -90 : 90, Trs(m)!.Value.Yaw) : (at, Math.Atan2(z, flat) * 180 / Math.PI, Math.Atan2(y, x) * 180 / Math.PI);
        }
    }

    /// acr_fireworks: the shells (Niagara systems of the game), how many and how far apart.
    sealed record Show(string[] Systems, int Count, double IntervalS)
    {
        public static Show Of(string template, JsonNode n)
        {
            var systems = (n["systems"] as JsonArray ?? []).Select(s => s!.GetValue<string>()).ToArray();
            int count = n["count"]!.GetValue<int>();
            double interval = n["interval_s"]!.GetValue<double>();
            return systems.Length > 0 && count > 0 && interval > 0 ? new(systems, count, interval) : throw new InvalidDataException($"{template}: acr_fireworks needs systems, a count and an interval_s");
        }
    }

    static Dictionary<string, T> Night<T>(JsonNode? objects, string key, Func<string, JsonNode, T> of) =>
        (objects?["templates"] as JsonObject ?? []).Where(t => t.Value?[key] is not null).ToDictionary(t => t.Key, t => of(t.Key, t.Value![key]!));

    readonly List<(string mesh, string? material, Instance inst)> _lamps = new();
    Dictionary<string, Lamp> _lampTemplates = [];

    public void Night(JsonNode? objects) => _lampTemplates = Night(objects, "acr_light", Lamp.Of);

    /// Takes an instance of an acr_light template (TryAdd's checks done); false: not one, or sheared (drawn with no light).
    bool TakeLamp(string mesh, string? material, string template, string id, double[] m)
    {
        if (!_lampTemplates.ContainsKey(template) || Trs(m) is not { } t || TrsError(m, t, Info(mesh)) > 0.5) return false;
        _lamps.Add((mesh, material, new(template, id, m)));
        return true;
    }

    /// Writes the lamps taken and the IR's fireworks into the gameplay cell; the report, with what was left out and why
    /// (null: the IR has neither). ue: the stage's frame to UE cm; inside: whether a place is within the physics bounds.
    public JsonObject? WriteNight(LegacyPackage cell, TypeMappings mappings, JsonNode objects, Func<Vector3, V3> ue, Func<Vector3, bool> inside)
    {
        var shows = Night(objects, "acr_fireworks", Show.Of);
        if (_lampTemplates.Count == 0 && shows.Count == 0) return null;
        var taken = _lamps.Select(l => l.inst.Id).ToHashSet();
        var left = new JsonObject();
        var fire = new List<(string id, Show show, V3 at, V3 trigger)>();
        foreach (var inst in objects["instances"]!.AsArray())
        {
            string id = inst!["id"]!.GetValue<string>(), template = inst["template"]!.GetValue<string>();
            if (_lampTemplates.ContainsKey(template) && !taken.Contains(id)) left[id] = "not placed, or not by reference: no light";
            if (!shows.TryGetValue(template, out var show)) continue;
            var m = ObjectColliders.Trs(inst["transform"]);
            var trigger = Point(inst["trigger"]) ?? throw new InvalidDataException($"{id}: fireworks without a trigger (x, y, z)");
            if (!ServiceParkObjects.Settle(ServiceParkObjects.Pad, ref m, ue)) left[id] = "on the service park's pad";
            else if (!inside(m.Translation) || !inside(trigger)) left[id] = "outside the physics bounds";
            else fire.Add((id, show, ue(m.Translation), ue(trigger)));
        }
        var lamps = new JsonArray();
        var list = new JsonArray();
        if (_lamps.Count + fire.Count > 0)
        {
            var props = new Props(mappings);
            int splines = Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportClass(e) == "SplinesActor");
            int level = cell.ExportOuter(splines) - 1;
            // before an import brings one in as a header-only name
            if (_lamps.Count > 0) foreach (var name in new[] { LampActor, LampLight, LitController, "StaticMeshComponent0", "LightComponent0" }) cell.AddExportName(name);
            if (fire.Count > 0) foreach (var name in new[] { FireworksActor, "Billboard", "SpawnTrigger", "ReplayComponent", "DefaultSceneRoot", TriggerActor, "Root", "SplineLocations" }) cell.AddExportName(name);
            var im = new Imports(cell);
            var actors = new List<int>();
            foreach (var (mesh, material, inst) in _lamps) lamps.Add(WriteLamp(cell, props, im, level, actors, mesh, material, inst, lamps.Count + 1));
            foreach (var (id, show, at, trigger) in fire)
                list.Add(new JsonObject { ["export"] = WriteFireworks(cell, props, im, level, actors, show, id, at, trigger, list.Count + 1), ["id"] = id });
            cell.AddExportDeps(level, "CBS", actors.Select(a => a + 1));
            cell.SetExportData(level, RaceSectors.WithActors(cell, level, [splines], actors));
        }
        Console.WriteLine($"visuals: {lamps.Count} floodlights with their light, {list.Count} fireworks" + (left.Count > 0 ? $" ({left.Count} left out, see the report)" : ""));
        var report = new JsonObject { ["floodlights"] = lamps, ["fireworks"] = list, ["left_out"] = left };
        if (ServiceParkObjects.Pad is { } pad) report["service_park_pad"] = ServiceParkObjects.ToJson(pad);   // for the check
        return report;
    }

    static Vector3? Point(JsonNode? n) => n is JsonArray { Count: 3 } a ? new Vector3(a[0]!.GetValue<float>(), a[1]!.GetValue<float>(), a[2]!.GetValue<float>()) : null;

    /// The cell's imports by what they are.
    sealed class Imports(LegacyPackage cell)
    {
        public int Package(string path) => cell.FindOrAddImport("/Script/CoreUObject", "Package", 0, path);
        public int Class(string script, string cls) => cell.FindOrAddImport("/Script/CoreUObject", "Class", Package(script), cls);
        public int Cdo(string script, string cls) => cell.FindOrAddImport(script, cls, Package(script), "Default__" + cls);
        public int Sub(string script, string cls, int outer, string name) => cell.FindOrAddImport(script, cls, outer, name);
        /// A component of a native class's default object, as the game's cells import it.
        public int Part(int cdo, string name) => cell.FindOrAddImport("/Script/CoreUObject", "Object", cdo, name);
        public int Asset(string script, string cls, string path) => cell.FindOrAddImport(script, cls, Package(path), path[(path.LastIndexOf('/') + 1)..]);
    }

    const string Engine = "/Script/Engine", Acr = "/Script/acr";

    JsonObject WriteLamp(LegacyPackage cell, Props props, Imports im, int level, List<int> actors, string mesh, string? material, Instance inst, int n)
    {
        var lamp = _lampTemplates[inst.Template];
        var t = Trs(inst.M)!.Value;
        int meshImport = im.Asset(Engine, "StaticMesh", mesh);
        var over = Overrides(material, Info(mesh), m => im.Asset(Engine, MaterialClass(m), m));
        int body = Lit("StaticMeshActor", LampActor, "StaticMeshComponent", "StaticMeshComponent0", props.KnockOverMesh(meshImport, over, t, shadow: false), [meshImport, .. (over ?? []).Where(x => x != 0).Distinct()],
                       (comp, lit) => props.LampActorData(comp, lit, inst.Id));
        int light = Lit("RectLight", LampLight, "RectLightComponent", "LightComponent0", props.LampLightData(lamp, lamp.Place(inst.M)), [],
                        (comp, lit) => props.LampLightActorData(comp, lit, inst.Id + "_light"));
        return new JsonObject { ["export"] = cell.ExportName(body - 1), ["light"] = cell.ExportName(light - 1), ["id"] = inst.Id, ["mesh"] = mesh };

        // an actor of one component, its root, and the controller that switches it
        int Lit(string cls, string name, string compClass, string compName, byte[] data, int[] assets, Func<int, int, byte[]> actorData)
        {
            int c = im.Class(Engine, cls), cdo = im.Cdo(Engine, cls), cc = im.Class(Engine, compClass), part = im.Part(cdo, compName);
            int lc = im.Class(Acr, LitController), lcdo = im.Cdo(Acr, LitController);
            int actor = cell.AddExport(c, cdo, level + 1, name, n, 0x8, false, []);
            int comp = cell.AddExport(cc, part, actor, compName, 0, 0x40008, false, data);
            int lit = cell.AddExport(lc, lcdo, actor, LitController, 0, 0x8, false, props.LitControllerData());
            cell.SetExportData(actor - 1, actorData(comp, lit));
            cell.SetExportDeps(actor - 1, [], [comp, lit], [c, cdo], [level + 1]);
            cell.SetExportDeps(comp - 1, [], assets, [cc, part], [actor]);
            cell.SetExportDeps(lit - 1, [], [], [lc, lcdo], [actor]);
            actors.Add(actor - 1);
            return actor;
        }
    }

    static string WriteFireworks(LegacyPackage cell, Props props, Imports im, int level, List<int> actors, Show show, string id, V3 at, V3 trigger, int n)
    {
        int bp = im.Package(FireworksPackage), cls = im.Sub(Engine, "BlueprintGeneratedClass", bp, FireworksClass), cdo = im.Sub(FireworksPackage, FireworksClass, bp, "Default__" + FireworksClass);
        int[] systems = [.. show.Systems.Select(s => im.Asset("/Script/Niagara", "NiagaraSystem", s))];
        int scene = im.Class(Engine, "SceneComponent"), rootT = im.Sub(Engine, "SceneComponent", cls, "DefaultSceneRoot_GEN_VARIABLE");
        int child = im.Class(Engine, "ChildActorComponent"), childT = im.Sub(Engine, "ChildActorComponent", cls, "SpawnTrigger_GEN_VARIABLE");
        int card = im.Class(Engine, "BillboardComponent"), cardT = im.Sub(Engine, "BillboardComponent", cls, "Billboard_GEN_VARIABLE");
        int replay = im.Class(Acr, "FireworksReplayComponent"), replayT = im.Sub(Acr, "FireworksReplayComponent", cdo, "ReplayComponent");
        int cat = im.Sub(Acr, Triggers, childT, "SpawnTrigger_GEN_VARIABLE_SplineEventTrigger_CAT"), catRoot = im.Sub(Engine, "SceneComponent", cat, "Root"), catLoc = im.Sub(Acr, "SplineLocationsComponent", cat, "SplineLocations");
        int trig = im.Class(Acr, Triggers), trigCdo = im.Cdo(Acr, Triggers), loc = im.Class(Acr, "SplineLocationsComponent");
        int trigRootT = im.Part(trigCdo, "Root"), trigLocT = im.Part(trigCdo, "SplineLocations");

        int actor = cell.AddExport(cls, cdo, level + 1, FireworksActor, n, 0x8, false, []);
        int root = cell.AddExport(scene, rootT, actor, "DefaultSceneRoot", 0, 0, false, props.FireworksRoot(at));
        int spawn = cell.AddExport(child, childT, actor, "SpawnTrigger", 0, 0, false, []);
        int icon = cell.AddExport(card, cardT, actor, "Billboard", 0, 0, false, props.MadeByScript("BillboardComponent", root));
        int rep = cell.AddExport(replay, replayT, actor, "ReplayComponent", 0, 0x40008, false, props.Bare("FireworksReplayComponent"));
        int trigA = cell.AddExport(trig, trigCdo, level + 1, TriggerActor, n, 0x900000, false, []);
        int trigR = cell.AddExport(scene, trigRootT, trigA, "Root", 0, 0x40000, false, props.TriggerRoot(spawn));
        int trigL = cell.AddExport(loc, trigLocT, trigA, "SplineLocations", 0, 0x40000, false, props.Bare("SplineLocationsComponent"));
        cell.SetExportData(actor - 1, props.FireworksData(icon, spawn, root, rep, (float)show.IntervalS, show.Count, systems, id));
        cell.SetExportData(spawn - 1, props.MadeByScript("ChildActorComponent", root, trigA, trigger));
        cell.SetExportData(trigA - 1, props.TriggerData(trigR, trigL, spawn, cell.AddExportName("OnChildActorDestroyed"), id));
        cell.SetExportDeps(actor - 1, [], [icon, spawn, root, .. systems.Distinct(), rep], [cls, cdo, replayT], [level + 1]);
        cell.SetExportDeps(root - 1, [], [], [rootT, scene], [actor]);
        cell.SetExportDeps(spawn - 1, [], [trigA, root], [childT, cat, catRoot, catLoc, child], [actor]);
        cell.SetExportDeps(icon - 1, [], [root], [cardT, card], [actor]);
        cell.SetExportDeps(rep - 1, [], [], [replayT, replay], [actor]);
        cell.SetExportDeps(trigA - 1, [], [trigR, trigL, spawn], [trig, trigCdo], [level + 1]);
        cell.SetExportDeps(trigR - 1, [], [spawn], [scene, trigRootT], [trigA]);
        cell.SetExportDeps(trigL - 1, [], [], [loc, trigLocT], [trigA]);
        actors.Add(actor - 1);
        actors.Add(trigA - 1);
        return cell.ExportName(actor - 1);
    }

    sealed partial class Props
    {
        static byte[] F32(double v) => BitConverter.GetBytes((float)v);
        static byte[] Xyz(V3 v) => Doubles(v.X, v.Y, v.Z);

        /// A component with no properties, then two empty int32. Its header is one fragment that skips all it has (UE's
        /// FUnversionedHeaderBuilder, which keeps the first one; 127 at most), and the last.
        public byte[] Bare(string cls) => [.. BitConverter.GetBytes((ushort)(Math.Min(127, UnvSlots.Of(mappings, cls).Count()) | 0x100)), .. new byte[8]];

        // ---- the floodlight ----

        public byte[] LampActorData(int comp, int lit, string id) => ActorData(id, id,
            new(Slot("StaticMeshActor", "StaticMeshComponent", "ObjectProperty").slot, I32(comp)), new(Slot("StaticMeshActor", "RootComponent", "ObjectProperty").slot, I32(comp)),
            new(Slot("StaticMeshActor", "InstanceComponents", "ArrayProperty").slot, Ints([lit])));

        public byte[] LampLightData(Lamp l, (V3 at, double pitch, double yaw) place) => [.. new Block(this, "RectLightComponent")
            .Set("SourceWidth", "FloatProperty", F32(l.SizeM * 100)).Set("SourceHeight", "FloatProperty", F32(l.SizeM * 100)).Set("BarnDoorAngle", "FloatProperty", F32(45))
            .Set("IntensityUnits", "EnumProperty", [1])   // ELightUnits::Candelas
            .Set("AttenuationRadius", "FloatProperty", F32(l.RadiusM * 100)).Set("Temperature", "FloatProperty", F32(l.Temperature)).Set("bUseTemperature", "BoolProperty", [1])
            .Set("Intensity", "FloatProperty", F32(l.Candela)).Set("RelativeLocation", "StructProperty", Xyz(place.at)).Set("RelativeRotation", "StructProperty", Doubles(place.pitch, place.yaw, 0))
            .Set("Mobility", "EnumProperty", [2]).Bytes(), .. new byte[8]];

        public byte[] LampLightActorData(int comp, int lit, string id) => ActorData(id, id,
            new(Slot("RectLight", "RectLightComponent", "ObjectProperty").slot, I32(comp)), new(Slot("RectLight", "LightComponent", "ObjectProperty").slot, I32(comp)),
            new(Slot("RectLight", "SpawnCollisionHandlingMethod", "EnumProperty").slot, [1]), new(Slot("RectLight", "RootComponent", "ObjectProperty").slot, I32(comp)),
            new(Slot("RectLight", "InstanceComponents", "ArrayProperty").slot, Ints([lit])));

        public byte[] LitControllerData() =>
            [.. new Block(this, LitController).Set("Type", "EnumProperty", [RallyLit]).Set("CreationMethod", "EnumProperty", [3]).Bytes(), .. new byte[8]];

        // ---- the fireworks ----

        /// The blueprint's three properties (Billboard, SpawnTrigger, DefaultSceneRoot) come before its native class's: it is
        /// a blueprint, which a usmap has only if the game had it loaded.
        const int FireworksOwn = 3;
        int Fire(string prop, string type) => Slot("FireworksActor", prop, type).slot + FireworksOwn;

        public byte[] FireworksData(int icon, int spawn, int root, int replay, float interval, int count, int[] systems, string id) => ActorData(id, id,
            new(0, I32(icon)), new(1, I32(spawn)), new(2, I32(root)), new(Fire("SpawnInterval", "FloatProperty"), BitConverter.GetBytes(interval)),
            new(Fire("NumToSpawn", "IntProperty"), I32(count)), new(Fire("PossibleSystems", "ArrayProperty"), Ints(systems)), new(Fire("ReplayCmp", "ObjectProperty"), I32(replay)),
            new(Fire("RootComponent", "ObjectProperty"), I32(root)), new(Fire("BlueprintCreatedComponents", "ArrayProperty"), Ints([root, spawn, icon])));

        public byte[] FireworksRoot(V3 at) => [.. Scripted("SceneComponent").Set("RelativeLocation", "StructProperty", Xyz(at)).Bytes(), .. new byte[8]];

        /// A component on the fireworks' root; with a child actor, its trigger at `at` (the blueprint has it absolute: in the world).
        public byte[] MadeByScript(string cls, int root, int child = 0, V3? at = null)
        {
            var b = Scripted(cls).Set("AttachParent", "ObjectProperty", I32(root));
            if (at is { } p) b.Set("ChildActor", "ObjectProperty", I32(child)).Set("RelativeLocation", "StructProperty", Xyz(p));
            return [.. b.Bytes(), .. new byte[8]];
        }

        public byte[] TriggerRoot(int spawn) => [.. new Block(this, "SceneComponent").Set("AttachParent", "ObjectProperty", I32(spawn)).Bytes(), .. new byte[8]];

        /// The child actor: no label, and its component told when it is destroyed.
        public byte[] TriggerData(int root, int locations, int spawn, int onDestroyed, string id) => ActorData(id + "_trigger", null,
            new(Slot(Triggers, "RootSceneComponent", "ObjectProperty").slot, I32(root)), new(Slot(Triggers, "SplineLocationsComponent", "ObjectProperty").slot, I32(locations)),
            new(Slot(Triggers, "RootComponent", "ObjectProperty").slot, I32(root)), new(Slot(Triggers, "ParentComponent", "WeakObjectProperty").slot, I32(spawn)),
            new(Slot(Triggers, "OnDestroyed", "MulticastDelegateProperty").slot, [.. I32(1), .. I32(spawn), .. I32(onDestroyed), .. I32(0)]));

        /// The fireworks' interval, count and systems as its data has them.
        public (float interval, int count, int[] systems) ReadFireworks(byte[] d)
        {
            int p = 0;
            var at = new Dictionary<int, int>();   // slot -> where its value is
            foreach (var s in Unv.ReadHeader(d, ref p).Where(s => !s.Zero).ToList())
            {
                at[s.Index] = p;
                p += s.Index < FireworksOwn ? 4 : ValueSize("FireworksActor", s.Index - FireworksOwn, d, p);
            }
            int systems = at[Fire("PossibleSystems", "ArrayProperty")];
            return (BitConverter.ToSingle(d, at[Fire("SpawnInterval", "FloatProperty")]), BitConverter.ToInt32(d, at[Fire("NumToSpawn", "IntProperty")]), IntArray(d, ref systems));
        }
    }

    // ---------------- offline checks (stage-check, stage-selftest) ----------------

    /// Reads them back: each floodlight and fireworks the IR has is in the level or left out for a reason the report gives,
    /// the lamp and its light where the IR puts them and with what it gives, both switched with the rally's lights; the
    /// fireworks with their shells, their place and their trigger's.
    public static int CheckNight(LegacyPackage cell, StageBuild.Ir ir, StageBuild.Placement pl, JsonNode? report, string usmap, TextWriter w)
    {
        var lampOf = Night(ir.Objects, "acr_light", Lamp.Of);
        var showOf = Night(ir.Objects, "acr_fireworks", Show.Of);
        if (lampOf.Count == 0 && showOf.Count == 0) return 0;   // an IR with no objects at all, too
        string Template(JsonNode? i) => i!["template"]!.GetValue<string>();
        var wanted = ir.Objects["instances"]!.AsArray().Where(i => lampOf.ContainsKey(Template(i)) || showOf.ContainsKey(Template(i))).ToDictionary(i => i!["id"]!.GetValue<string>(), i => i!);
        if (wanted.Count == 0) return 0;
        if (report is null) { w.WriteLine($"floodlights and fireworks: none of {wanted.Count} built, nothing is placed by reference (game_mesh_by_reference)"); return 0; }
        var pad = ServiceParkObjects.FromJson(report["service_park_pad"]);
        var mappings = ReplayCameras.Mappings(usmap);
        var props = new Props(mappings);
        var exports = Enumerable.Range(0, cell.ExportCount).ToList();
        int level = Marshals.Level(cell);
        var inLevel = cell.ExportDeps(level).Where(d => d.kind == "CBS").Select(d => d.index).ToHashSet();
        var children = exports.ToLookup(cell.ExportOuter);
        var byName = exports.Where(e => cell.ExportName(e) is var n && (n.StartsWith(LampActor) || n.StartsWith(FireworksActor))).ToDictionary(cell.ExportName);   // LampLight too
        V3 Ue(Vector3 v) => pl.ToUe([v.X, v.Y, v.Z]);
        V3 Place(int e) => V3.From(UnvEdit.Triple(cell.GetExportData(e), mappings, cell.ExportClass(e), "RelativeLocation"));
        float Num(int e, string owner, string prop) => UnvEdit.Value(cell.GetExportData(e), mappings, "RectLightComponent", owner, prop) is { } b ? BitConverter.ToSingle(b) : float.NaN;
        double worst = 0;
        var problems = new List<string>();
        void Off(V3 a, V3 b) => worst = Math.Max(worst, (a - b).Length);
        int? Part(int actor, string cls) => children[actor + 1].Where(c => cell.ExportClass(c) == cls).Select(c => (int?)c).SingleOrDefault();
        bool Lit(int actor) => Part(actor, LitController) is { } c && cell.GetExportData(c).AsSpan().SequenceEqual(props.LitControllerData());
        bool Here(string name, out int e) => byName.TryGetValue(name, out e) && inLevel.Contains(e + 1);
        int lamps = 0, fires = 0;
        var seen = new HashSet<string>();
        foreach (var x in report["floodlights"] as JsonArray ?? [])
        {
            string id = x!["id"]!.GetValue<string>();
            if (!seen.Add(id) || !wanted.TryGetValue(id, out var inst) || !lampOf.TryGetValue(Template(inst), out var lamp)) { problems.Add($"{id}: not a floodlight of the IR"); continue; }
            if (!Here(x["export"]!.GetValue<string>(), out int a) || !Here(x["light"]!.GetValue<string>(), out int b) || Part(a, SmcClass) is not { } mesh || Part(b, "RectLightComponent") is not { } light) { problems.Add($"{id}: not in the level with its light"); continue; }
            var at = ObjectColliders.Trs(ir.Objects["templates"]![Template(inst)]!["acr_render"]!["transform"]);
            var m = ObjectColliders.Trs(inst["transform"]);
            ServiceParkObjects.Settle(pad, ref m, Ue);
            var M = UeMatrix(at * m, Ue);
            Off(Place(mesh), Apply(M, 0, 0, 0));
            var (where, pitch, yaw) = lamp.Place(M);
            Off(Place(light), where);
            var turn = UnvEdit.Triple(cell.GetExportData(light), mappings, cell.ExportClass(light), "RelativeRotation");
            (string owner, string prop, double value)[] gives = [("LightComponentBase", "Intensity", lamp.Candela), ("LocalLightComponent", "AttenuationRadius", lamp.RadiusM * 100),
                ("LightComponent", "Temperature", lamp.Temperature), ("RectLightComponent", "SourceWidth", lamp.SizeM * 100), ("RectLightComponent", "SourceHeight", lamp.SizeM * 100)];
            if (gives.Any(g => !(Math.Abs(Num(light, g.owner, g.prop) - g.value) <= 1e-3))   // NaN: not set
                || Math.Abs(turn[0] - pitch) > 0.1 || Math.Abs(Math.IEEERemainder(turn[1] - yaw, 360)) > 0.1) problems.Add($"{id}: not the light the IR gives it");
            else if (!Lit(a) || !Lit(b)) problems.Add($"{id}: not switched with the rally's lights");
            else lamps++;
        }
        foreach (var x in report["fireworks"] as JsonArray ?? [])
        {
            string id = x!["id"]!.GetValue<string>();
            if (!seen.Add(id) || !wanted.TryGetValue(id, out var inst) || !showOf.TryGetValue(Template(inst), out var show)) { problems.Add($"{id}: not fireworks of the IR"); continue; }
            if (!Here(x["export"]!.GetValue<string>(), out int a) || Part(a, "SceneComponent") is not { } root || Part(a, "ChildActorComponent") is not { } spawn) { problems.Add($"{id}: not in the level with its trigger"); continue; }
            int child = BitConverter.ToInt32(UnvEdit.Value(cell.GetExportData(spawn), mappings, "ChildActorComponent", "ChildActorComponent", "ChildActor") ?? new byte[4]) - 1;
            if (child < 0 || cell.ExportClass(child) != Triggers || !inLevel.Contains(child + 1)) { problems.Add($"{id}: its trigger is not in the level"); continue; }
            var m = ObjectColliders.Trs(inst["transform"]);
            ServiceParkObjects.Settle(pad, ref m, Ue);
            Off(Place(root), Ue(m.Translation));
            Off(Place(spawn), Ue(Point(inst["trigger"])!.Value));
            var (interval, count, systems) = props.ReadFireworks(cell.GetExportData(a));
            var paths = systems.Select(s => cell.ImportName(-cell.ImportOuter(-s - 1) - 1));
            if (count != show.Count || Math.Abs(interval - show.IntervalS) > 1e-3 || !paths.SequenceEqual(show.Systems)) problems.Add($"{id}: not the shells the IR gives it");
            else fires++;
        }
        foreach (var (id, _) in report["left_out"] as JsonObject ?? []) seen.Add(id);
        problems.AddRange(wanted.Keys.Except(seen).Select(id => $"{id}: not built"));
        bool ok = problems.Count == 0 && worst <= 1;
        w.WriteLine($"{Advisory.Verdict(ok, "night props", out var bad)} floodlights and fireworks: {lamps} floodlights with their light and {fires} fireworks with their trigger as the IR has them, of {wanted.Count} (max {worst:0.###} cm)"
                    + (report["left_out"] is JsonObject { Count: > 0 } lo ? $", {lo.Count} left out" : "") + (problems.Count > 0 ? $"; {string.Join("; ", problems.Take(5))}" : ""));
        return bad ? 1 : 0;
    }

    static bool Same(byte[] mine, byte[] theirs, int tail = 0) =>   // but for the last `tail` bytes (an actor's guids)
        mine.Length == theirs.Length && mine.AsSpan(0, mine.Length - tail).SequenceEqual(theirs.AsSpan(0, theirs.Length - tail));

    /// The host's own floodlights' lights (its persistent level) written again from their values: their bytes.
    internal static string? SelfTestLamps(LegacyPackage level, string usmap)
    {
        var mappings = ReplayCameras.Mappings(usmap);
        var props = new Props(mappings);
        int n = 0;
        foreach (int e in Enumerable.Range(0, level.ExportCount))
        {
            if (level.ExportClass(e) == LitController && !level.GetExportData(e).AsSpan().SequenceEqual(props.LitControllerData())) return $"the controller {e}: not the same";
            if (level.ExportClass(e) != "RectLightComponent") continue;
            var d = level.GetExportData(e);
            float V(string owner, string prop) => UnvEdit.Value(d, mappings, "RectLightComponent", owner, prop) is { } b ? BitConverter.ToSingle(b) : 0;
            if (V("RectLightComponent", "SourceWidth") != 100) continue;   // the one on a desk
            var turn = UnvEdit.Triple(d, mappings, "RectLightComponent", "RelativeRotation");
            var lamp = new Lamp(default, default, V("LightComponentBase", "Intensity"), V("LocalLightComponent", "AttenuationRadius") / 100.0, V("LightComponent", "Temperature"), 1);
            if (!Same(props.LampLightData(lamp, (V3.From(UnvEdit.Triple(d, mappings, "RectLightComponent", "RelativeLocation")), turn[0], turn[1])), d)) return $"{level.ExportName(e)} ({e}): not the same";
            n++;
        }
        return n > 0 ? null : "no floodlight in the host's level";
    }

    /// The game's fireworks (a legacy cell of Bollene's) written again from their values: their bytes, but for the guids.
    internal static string? SelfTestFireworks(string cellPath, string usmap)
    {
        var cell = new LegacyPackage(cellPath);
        var mappings = ReplayCameras.Mappings(usmap);
        var props = new Props(mappings);
        var children = Enumerable.Range(0, cell.ExportCount).ToLookup(cell.ExportOuter);
        int n = 0;
        foreach (int a in Enumerable.Range(0, cell.ExportCount).Where(e => cell.ExportClass(e) == FireworksClass))
        {
            int Of(int actor, string name) => children[actor + 1].Single(c => cell.ExportName(c) == name);
            V3 At(int c) => V3.From(UnvEdit.Triple(cell.GetExportData(c), mappings, cell.ExportClass(c), "RelativeLocation"));
            int root = Of(a, "DefaultSceneRoot"), spawn = Of(a, "SpawnTrigger"), icon = Of(a, "Billboard"), replay = Of(a, "ReplayComponent");
            int trigger = BitConverter.ToInt32(UnvEdit.Value(cell.GetExportData(spawn), mappings, "ChildActorComponent", "ChildActorComponent", "ChildActor")!) - 1;
            int tRoot = Of(trigger, "Root"), tLoc = Of(trigger, "SplineLocations");
            var (interval, count, systems) = props.ReadFireworks(cell.GetExportData(a));
            var data = cell.GetExportData(a);
            var mine = props.FireworksData(icon + 1, spawn + 1, root + 1, replay + 1, interval, count, systems, "");
            int own = mine.Length - 32 - 4 - 1;   // before the label (its length, its end) and the guids
            var rootMine = props.FireworksRoot(At(root));
            (string what, bool same)[] parts =
            [
                (FireworksClass, mine.AsSpan(0, own).SequenceEqual(data.AsSpan(0, own))),
                ("its root", rootMine.AsSpan(0, rootMine.Length - 8).SequenceEqual(cell.GetExportData(root).AsSpan(0, rootMine.Length - 8))),   // some have, after it, which properties were set by hand
                ("SpawnTrigger", Same(props.MadeByScript("ChildActorComponent", root + 1, trigger + 1, At(spawn)), cell.GetExportData(spawn))),
                ("Billboard", Same(props.MadeByScript("BillboardComponent", root + 1), cell.GetExportData(icon))),
                ("ReplayComponent", Same(props.Bare("FireworksReplayComponent"), cell.GetExportData(replay))),
                ("the trigger", Same(props.TriggerData(tRoot + 1, tLoc + 1, spawn + 1, cell.FindName("OnChildActorDestroyed"), ""), cell.GetExportData(trigger), 32)),
                ("the trigger's root", Same(props.TriggerRoot(spawn + 1), cell.GetExportData(tRoot))),
                ("the trigger's locations", Same(props.Bare("SplineLocationsComponent"), cell.GetExportData(tLoc))),
            ];
            if (parts.Where(p => !p.same).Select(p => p.what).ToList() is { Count: > 0 } bad) return $"{cell.ExportName(a)}: {string.Join(", ", bad)} not the same";
            n++;
        }
        return n > 0 ? null : $"no {FireworksClass} in {Path.GetFileName(cellPath)}";
    }
}
