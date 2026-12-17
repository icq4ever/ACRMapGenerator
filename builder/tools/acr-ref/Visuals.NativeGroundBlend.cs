using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the native ground's mixed sections in the visuals (ground_blend, NativeGround.Blend.cs): their
/// materials, the report and the cell's check.
internal static partial class Visuals
{
    const string MixedName = "mixed_";

    /// The sections of the classes that mix, off `parts`; nothing without ground_blend. edges: the road edge's strips.
    static void MixedSections(NativeGround.Config ng, SortedDictionary<(string cls, int variant), ProcMesh.Section> parts, NativeGround.Cover? cover,
        IEnumerable<RoadEdges.Strip> edges, NativeRelief relief, Dr2Materials dr2, Func<string, string, int> matPath,
        List<(string name, ProcMesh.Section s, int mat)> secs, JsonArray list, JsonObject rep)
    {
        if (ng.Blend is not { } blend) return;
        var mine = parts.Where(p => ng.Classes[p.Key.cls].Mixed is not null).ToList();
        var report = new JsonObject();
        // the ground each strip ends in, by its name's end (EdgeGrounds)
        var line = new Dictionary<Vector3, string>();
        foreach (var strip in edges)
            if (ng.Classes.Values.FirstOrDefault(c => c.Mixed is not null && strip.Name.EndsWith($"_{c.Name}_0")) is { } c) foreach (var p in strip.Section.Pos) line.TryAdd(p, c.Mixed![0]);
        var mixed = NativeGround.Mixed(ng, mine.Select(p => (ng.Classes[p.Key.cls], p.Value)), cover, line, report);
        foreach (var p in mine) parts.Remove(p.Key);
        if (mixed.Count == 0) return;
        rep["mixed"] = report;
        string ground = ng.Classes[ng.Default].Mixed![0];
        // each texture's repeat where its entry gives none: its class's
        var tiles = ng.Classes.Values.Where(c => c.Mixed is not null).SelectMany(c => c.Mixed!.Select(t => (t, c.TileM))).GroupBy(x => x.t).ToDictionary(g => g.Key, g => g.First().TileM);
        var all = mixed.SelectMany(m => m.Textures).Where(t => t.Length > 0).Distinct().ToList();
        Dr2Materials.GroundLayer Layer(string t) => blend.Of(t, tiles[t]) is var look ? new(t, relief.Maps(t), look.TileM * ng.TileScale, look) : null!;
        // how each is drawn, for the check of the written materials (CheckMixed)
        report["looks"] = new JsonObject(all.Append(ground).Distinct().Order(StringComparer.Ordinal).Select(Layer).Select(l => KeyValuePair.Create(l.Colour, (JsonNode?)new JsonObject
        {
            ["tile_m"] = l.TileM, ["tint"] = new JsonArray([.. l.Look.Tint.Select(x => (JsonNode?)x)]), ["saturation"] = l.Look.Saturation, ["normal"] = l.Look.Normal,
            ["maps"] = l.Maps is { } m ? new JsonArray(m.Orm, m.Normal) : null,
        })));
        var mix = dr2.GroundMix;
        for (int i = 0; i < mixed.Count; i++)
        {
            var (textures, s) = mixed[i];
            for (int v = 0; v < s.Colors.Count; v++) s.Colors[v] = Range(s.Colors[v], mix);
            // a channel the section does not use: a texture the ground has anyway, not one more of the template's
            var layers = new List<Dr2Materials.GroundLayer?> { Layer(ground) };
            foreach (var t in textures) layers.Add(t.Length > 0 ? Layer(t) : null);
            foreach (int k in Enumerable.Range(1, 3).Where(k => layers[k] is null))
                if (all.FirstOrDefault(t => layers.All(l => l?.Colour != t)) is { } other) layers[k] = Layer(other);
            string name = $"{NativeGround.SectionPrefix}{MixedName}{i}";
            double tile = layers[0]!.TileM;
            var uv = BoxUv(s, (float)(tile * 100));   // the material reads them for its base only, which R = 255 covers
            foreach (var n in s.Nrm) s.Tan.Add(Vector3.UnitX - n * n.X is var x && x.LengthSquared() > 1e-6f ? Vector3.Normalize(x) : Vector3.Zero);   // along the world's X, as its textures lie: their normal maps'
            secs.Add((name, s, matPath(dr2.GroundMic($"native_{MixedName}{i}", layers), "MaterialInstanceConstant")));
            list.Add(new JsonObject { ["name"] = name, ["class"] = "mixed", ["look"] = ground, ["channels"] = new JsonArray([.. textures.Select(t => (JsonNode?)t)]),
                                      ["tile_m"] = tile, ["triangles"] = s.Idx.Count / 3, ["uv"] = uv, ["relief"] = false });
        }
        Console.WriteLine($"visuals: native ground mixed: {string.Join(", ", report["channels"]!.AsObject().Select(x => $"{x.Key} {x.Value}"))} over {ground[(ground.LastIndexOf('/') + 1)..]} " +
                          $"in {mixed.Count} sections; {report["margins_m2"]} of {report["m2"]} m2 left as margins between two textures of one channel");
    }

    /// The shares in G, B and A as the material's vertex values: mix[0] for none, mix[1] to mix[2] for a part, mix[3] for all.
    /// None and all are near the part's ends rather than 0 and 255, or the mix would be over well before the triangle that ends it.
    internal static uint Range(uint colour, float[] mix)
    {
        uint One(int shift)
        {
            uint x = colour >> shift & 255;
            return (uint)MathF.Round((x == 0 ? mix[0] : x == 255 ? mix[3] : mix[1] + (mix[2] - mix[1]) * x / 255f) * 255) << shift;
        }
        return One(0) | One(8) | colour & 0xFF0000 | One(24);
    }

    /// The road edge's material in the mixed ground's colours, where its ground is one of the textures that mix.
    static string? Graded(Options opt, Dr2Materials dr2, string? path, RoadEdges.Stones stones, RoadEdges.Ground ground)
    {
        if (path is null || opt.NativeGround is null || NativeGround.Load(opt.NativeGround) is not { Blend: { } blend } ng) return path;
        // by its section's name: a ground look may have the same texture, and is drawn plain
        if (!ng.Classes.Values.Any(c => c.Mixed is { } m && m[0] == ground.Texture && ground.Name == c.Name + "_0")) return path;
        dr2.GradeEdge(path, stones.Road is not null, stones.Road is not null ? stones.Gain : 0.75, blend.Of(ground.Texture!, ground.TileM));
        return path;
    }

    /// The cell's check of the mixed sections: a colour for every vertex, R full (the base below is never seen), and (root: where
    /// the packages are) each section's material with the textures of its channels, as the report has both.
    static void CheckMixed(JsonNode? mixed, IEnumerable<(JsonObject listed, ProcMesh.Section s, string mic)> sections, string? root, Action<bool, string> check)
    {
        int n = 0, bare = 0, secs = 0, read = 0; var problems = new List<string>(); var looks = mixed?["looks"] as JsonObject;
        static double Num(JsonNode? x) => double.Parse(x!.ToJsonString(), System.Globalization.CultureInfo.InvariantCulture);
        Dr2Materials.GroundLayer? Want(string t) => t.Length > 0 && looks?[t] is JsonObject l
            ? new(t, l["maps"] is JsonArray m ? new(m[0]!.GetValue<string>(), m[1]!.GetValue<string>()) : null, Num(l["tile_m"]),
                  new(Num(l["tile_m"]), (float)Num(l["saturation"]), l["tint"]!.AsArray().Select(x => (float)Num(x)).ToArray(), 0, (float)Num(l["normal"]), null)) : null;
        foreach (var (listed, s, mic) in sections)
        {
            if (listed["class"]?.GetValue<string>() != "mixed") continue;
            secs++; n += s.Pos.Count;
            bare += s.Colors.Count == s.Pos.Count ? s.Colors.Count(c => (c >> 16 & 255) != 255) : s.Pos.Count;
            if (root is null || looks is null) continue;
            var file = mic.StartsWith("/Game/") ? Path.Combine(root, "acr", "Content", mic["/Game/".Length..].Replace('/', Path.DirectorySeparatorChar) + ".uasset") : "";
            if (!File.Exists(file)) { problems.Add($"{listed["name"]}: no material {mic}"); continue; }
            read++;
            var channels = listed["channels"]!.AsArray().Select(x => x!.GetValue<string>()).ToArray();
            problems.AddRange(Dr2Materials.GroundMicProblems(file, [Want(listed["look"]!.GetValue<string>()), .. channels.Select(Want)]).Select(x => $"{listed["name"]}: {x}"));
        }
        if (secs > 0) check(n > 0 && bare == 0, $"visuals: native ground mixed: {secs} sections, {bare} of {n} vertices without the ground's own texture under the others");
        if (secs > 0 && root is not null && looks is not null) check(problems.Count == 0, $"visuals: native ground mixed: {read} materials with each channel's texture, repeat and colour" + (problems.Count > 0 ? $": {string.Join("; ", problems.Take(5))}" : ""));
    }
}
