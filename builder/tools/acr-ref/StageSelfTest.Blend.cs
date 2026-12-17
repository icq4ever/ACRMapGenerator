using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

internal static partial class StageSelfTest
{
    /// fork extension: the native ground's classes mixed (ground_blend, NativeGround.Blend.cs) on a bumpy ground with a bank
    /// and a land cover map of six classes: the same triangles as before, the sections side by side without a gap and without a
    /// step in any texture's share where they meet, twice the same; without a map and without the key too.
    static void GroundBlendTest(Action<bool, string> check)
    {
        var dir = Directory.CreateTempSubdirectory("acr-ref-ground-blend-").FullName;
        try { GroundBlendTest(check, dir); }
        finally { Directory.Delete(dir, true); }
    }

    /// The mixed ground's material and the road edge's in its colours, written from the game's templates and read back: each
    /// texture with its maps, repeat and colour in its channel, another order noticed. Without the config or a template: not run.
    static void GroundMicTest(string legacy, string? visuals, Action<bool, string> check)
    {
        if (visuals is null) return;
        var cfg = Toml.Load(visuals); string At(string key) => Path.Combine(legacy, "acr", "Content", cfg.Str("dr2_textures", key)["/Game/".Length..] + ".uasset");
        if (new[] { "ground_mic_template", "edge_mic_template", "edge_road_mic_template" }.FirstOrDefault(k => !File.Exists(At(k))) is { } none) { Console.WriteLine($"note: no {At(none)}: the mixed ground's materials not tested"); return; }
        var dir = Directory.CreateTempSubdirectory("acr-ref-ground-mic-").FullName;
        try
        {
            var dr2 = new Dr2Materials(cfg, dir, legacy, dir, "/Game/AcrMgTest");
            Dr2Materials.GroundLayer Layer(int i) => new($"/Game/Test/T_{i}_BC", new($"/Game/Test/T_{i}_L", $"/Game/Test/T_{i}_N"), 1 + i, new(1 + i, 0.5f + i / 10f, [0.6f + i / 10f, 1, 0.9f], 0.1f, 1 + i, [0.2f, 0.1f, 0.05f]));
            Dr2Materials.GroundLayer[] four = [Layer(0), Layer(1), Layer(2), Layer(3)];
            string FileOf(string p) => Path.Combine(dir, "acr", "Content", p["/Game/".Length..] + ".uasset");
            var file = FileOf(dr2.GroundMic("ground", four)); var wrong = Dr2Materials.GroundMicProblems(file, four); int swapped = Dr2Materials.GroundMicProblems(file, [four[0], four[3], four[2], four[1]]).Count;
            check(wrong.Count == 0 && swapped >= 4, $"ground blend: the material has each channel's texture, maps, repeat and colour {string.Join("; ", wrong)}; G and A the other way round gives {swapped} problems");

            Dr2Materials.EdgeLayer stones = new("/Game/Test/T_9_BC", new("/Game/Test/T_9_L", "/Game/Test/T_9_N"), 2), ground = new(four[1].Colour, four[1].Maps!, 2);
            var look = four[1].Look;
            var edge = dr2.EdgeMic("edge", stones, ground); dr2.GradeEdge(edge, false, 0.75, look);
            var road = dr2.EdgeRoadMic("edge_road", "/Game/Test/MI_Road", [0, 0, 0, 0], 0.75, ground); dr2.GradeEdge(road, true, 0.75, look);
            float grey = 0.2126f * 0.2f + 0.7152f * 0.1f + 0.0722f * 0.05f; var tint = new[] { 0.2f, 0.1f, 0.05f }.Select((x, c) => 0.5f * look.Tint[c] * (grey + (x - grey) * look.Saturation) / x).ToArray();
            check(Dr2Materials.Reads(FileOf(edge), "Base_Tint_Exterior", tint) && Dr2Materials.Reads(FileOf(edge), "TrimExtNormalStrength", look.Normal)
                  && Dr2Materials.Reads(FileOf(road), "Material1Tint", look.Tint) && Dr2Materials.Reads(FileOf(road), "Material1AlbedoControls", 0.5f, look.Saturation) && Dr2Materials.Reads(FileOf(road), "Material1Size", 2),
                  "ground blend: both road edge materials draw the ground in the colour of the mixed ground beside them");
        }
        finally { Directory.Delete(dir, true); }
    }

    static void GroundBlendTest(Action<bool, string> check, string dir)
    {
        const int n = 120;
        string[] names = ["", "a", "b", "c", "d", "e"];
        string classes = "class_grass = [\"/Game/grass\", \"/Game/grass2\"]\ntile_grass_m = 4\nclass_dirt = [\"/Game/dirt\"]\ntile_dirt_m = 4\nslope_dirt_deg = 30\n"
            + "class_rock = [\"/Game/rock\"]\ntile_rock_m = 4\nslope_rock_deg = 50\nclass_verge = [\"/Game/verge\"]\ntile_verge_m = 2\ncodes_verge = [\"X0\"]\n"
            + string.Concat(names[1..].Select(c => $"class_{c} = [\"/Game/{c}\"]\ntile_{c}_m = 3\n"));
        NativeGround.Config Conf(string name, string stage)
        {
            var path = Path.Combine(dir, name);
            File.WriteAllText(path, $"[native_ground]\ndefault = \"grass\"\npatch_m = 10\nground_blend = true\nblend_border_m = 5\nblend_slope_deg = 8\nblend_steepest_deg = 60\n"
                + $"blend_patches = 0.5\nblend_patch_m = 18\n{classes}[ground_look.a]\ntile_m = 1.5\nsaturation = 0.8\ntint = [1, 1, 1]\nspecular = 0.1\nnormal = 1\nmean = [0.1, 0.1, 0.1]\n[stage]\n{stage}\n");
            return NativeGround.Load(path);
        }
        NativeGround.Config cfg = Conf("on.toml", ""), off = Conf("off.toml", "ground_blend = false");
        string mixing = string.Join(" ", cfg.Classes.Values.Where(c => c.Mixed is not null).Select(c => c.Name).Order(StringComparer.Ordinal));
        check(mixing == "a b c d dirt e grass" && cfg.Classes["grass"].Variants == 1 && cfg.Classes["a"].TileM == 1.5 && off.Blend is null && off.Classes.Values.All(c => c.Mixed is null) && off.Classes["grass"].Variants == 2,
              $"ground blend: {mixing} mix, not the steepest class nor one with codes; none without the key");

        // rock from later than the material may go: the banks mix up to there, their steeper faces on their own
        var late = Conf("late.toml", "slope_rock_deg = 75");
        string[] by = [.. new[] { 20, 40, 65, 80 }.Select(d => NativeGround.BySlope(late, new Vector3(MathF.Sin(d * MathF.PI / 180), 0, MathF.Cos(d * MathF.PI / 180)))).Select(c => c.Name + (c.Mixed is null ? "" : "*"))];
        check(by.SequenceEqual(["grass*", "dirt*", "dirt_steep", "rock"]) && !cfg.Classes.ContainsKey("dirt_steep"), $"ground blend: with rock from 75 degrees, 20, 40, 65 and 80 are {string.Join(", ", by)} (*: mixed)");
        float[] mix = [0.35f, 0.44f, 0.74f, 0.85f]; uint[] ranged = [.. new uint[] { 0x00FF0000, 0xFFFFFFFF, 0x80FF0180 }.Select(c => Visuals.Range(c, mix))];
        check(ranged.SequenceEqual([0x59FF5959u, 0xD9FFD9D9u, 0x97FF7097u]), $"ground blend: shares of 0, 255 and 128 / 1 / 128 as vertex values {string.Join(", ", ranged.Select(x => x.ToString("X8")))}");
        // patches of the grass in a texture of its colour, none in one twice as bright
        NativeGround.Look Of(float r, float g) => new(3, 1, [1, 1, 1], 0.1f, 1, [r, g, 0.03f]);
        float[] near = [NativeGround.Near(Of(0.1f, 0.1f), Of(0.1f, 0.1f)), NativeGround.Near(Of(0.14f, 0.1f), Of(0.1f, 0.1f)), NativeGround.Near(Of(0.25f, 0.2f), Of(0.1f, 0.1f))];
        check(near[0] == 1 && near[1] is > 0.4f and < 0.6f && near[2] == 0, $"ground blend: patches of the ground by its nearness in colour {string.Join(", ", near.Select(x => x.ToString("0.00")))}");

        var rnd = new Random(3);
        var sites = Enumerable.Range(0, 30).Select(i => (x: rnd.NextDouble() * n, z: rnd.NextDouble() * n, c: i % names.Length)).ToArray();
        var cells = new byte[n * n];
        for (int i = 0; i < cells.Length; i++) cells[i] = (byte)sites.MinBy(s => Math.Pow(s.x - i % n, 2) + Math.Pow(s.z - i / n, 2)).c;
        var cover = new NativeGround.Cover(names, cells, n, n, 0, 0, 1, p => (p.X / 100.0, p.Y / 100.0));

        var ground = new ProcMesh.Section();
        for (int y = 0; y <= n; y++)
            for (int x = 0; x <= n; x++)
            {
                float bank = Math.Clamp(x - 50, 0, 10) * 80f;   // ten metres at 39 degrees
                ground.Pos.Add(new Vector3(x * 100, y * 100, bank + (float)rnd.NextDouble() * 8)); ground.Nrm.Add(x is > 50 and < 60 ? Vector3.Normalize(new(-0.8f, 0, 1)) : Vector3.UnitZ); ground.Uv.Add(Vector2.Zero);
            }
        for (uint y = 0; y < n; y++)
            for (uint x = 0; x < n; x++) { uint a = y * (n + 1) + x; ground.Idx.AddRange([a, a + 1, a + n + 1, a + 1, a + n + 2, a + n + 1]); }
        static string Corner(Vector3 p) => $"{p.X:R} {p.Y:R} {p.Z:R}";
        static List<string> Triangles(IEnumerable<ProcMesh.Section> secs) => secs.SelectMany(s => Enumerable.Range(0, s.Idx.Count / 3).Select(t =>
            string.Join('|', Enumerable.Range(0, 3).Select(k => Corner(s.Pos[(int)s.Idx[t * 3 + k]]))))).Order(StringComparer.Ordinal).ToList();

        var line = ground.Pos.Where(p => p.Y == 6000).ToDictionary(p => p, p => p.X is >= 5000 and <= 6000 ? "/Game/dirt" : names[cells[60 * n + Math.Min((int)p.X / 100, n - 1)]] is var c && c != "" ? "/Game/" + c : "/Game/grass");
        foreach (var map in new[] { cover, null })
        {
            string what = map is null ? "without a map" : "with a map";
            List<(NativeGround.Class, ProcMesh.Section)> Parts() => [.. NativeGround.Classify(cfg, ground, map).Where(p => cfg.Classes[p.Key.cls].Mixed is not null).Select(p => (cfg.Classes[p.Key.cls], p.Value))];
            var parts = Parts(); var report = new JsonObject();
            var mixed = NativeGround.Mixed(cfg, parts, map, line, report); var again = NativeGround.Mixed(cfg, Parts(), map, line, new JsonObject());
            bool same = Triangles(parts.Select(p => p.Item2)).SequenceEqual(Triangles(mixed.Select(m => m.Section)));
            bool twice = mixed.Count == again.Count && mixed.Zip(again).All(x => x.First.Textures.SequenceEqual(x.Second.Textures) && x.First.Section.Idx.SequenceEqual(x.Second.Section.Idx)
                                                                                && x.First.Section.Pos.SequenceEqual(x.Second.Section.Pos) && x.First.Section.Colors.SequenceEqual(x.Second.Section.Colors));
            // what is seen of each texture at a place: A over B over G over R
            var seen = new Dictionary<Vector3, List<Dictionary<string, float>>>(); bool full = true, own = true; var places = new Dictionary<string, HashSet<int>>();
            foreach (var (textures, s) in mixed)
            {
                full &= s.Colors.Count == s.Pos.Count && s.Nrm.Count == s.Pos.Count && s.Uv.Count == s.Pos.Count;
                for (int c = 0; c < 3; c++) if (textures[c] != "") (places.TryGetValue(textures[c], out var at) ? at : places[textures[c]] = []).Add(c);
                for (int v = 0; v < s.Pos.Count; v++)
                {
                    float Part(int shift) => (s.Colors[v] >> shift & 255) / 255f;
                    float g = Part(8), b = Part(0), a = Part(24); full &= Part(16) == 1; float[] share = [g * (1 - b) * (1 - a), b * (1 - a), a];
                    var here = new Dictionary<string, float> { ["/Game/grass"] = (1 - g) * (1 - b) * (1 - a) };
                    for (int c = 0; c < 3; c++) { if (textures[c] != "") here[textures[c]] = share[c]; else own &= share[c] == 0; }
                    (seen.TryGetValue(s.Pos[v], out var l) ? l : seen[s.Pos[v]] = []).Add(here);
                }
            }
            var steps = seen.Values.Where(l => l.Count > 1).Select(l => l.Max(x => l.Max(y => x.Keys.Union(y.Keys).Max(t => Math.Abs(x.GetValueOrDefault(t) - y.GetValueOrDefault(t)))))).ToList();
            double lost = report["margins_m2"]!.GetValue<double>(), of = report["m2"]!.GetValue<double>();
            int stepped = steps.Count(x => x > 0.02f);
            int wrong = map is null ? 0 : seen.Count(x => line.TryGetValue(x.Key, out var t) && x.Value.Any(h => h.GetValueOrDefault(t) < 0.99f));
            check(same && twice && full && own, $"ground blend, {what}: {parts.Count} parts in {mixed.Count} sections, each triangle as it was once ({same}), the same again ({twice}), all over the ground's own texture ({full}), no share for a texture that is not there ({own})");
            check(places.Values.All(c => c.Count == 1) && (map is null || mixed.Count > 1 && steps.Count > 100) && stepped == 0 && lost < 0.1 * of && wrong <= 6,
                  $"ground blend, {what}: each texture in one channel, {stepped} of {steps.Count} places on two sections with a step ({lost} of {of} m2 are margins), {wrong} of {line.Count} places on the road edge's line not in its texture (a margin there)");
        }
        cfg = Conf("plain.toml", "blend_patches = 0");
        // within a class its own texture, over a border a mix: across a straight one between two halves
        var halves = new NativeGround.Cover(["", "a"], [.. Enumerable.Range(0, n * n).Select(i => (byte)(i % n < 30 ? 1 : 0))], n, n, 0, 0, 1, cover.ToIr);
        var split = NativeGround.Mixed(cfg, NativeGround.Classify(cfg, ground, halves).Where(p => cfg.Classes[p.Key.cls].Mixed is not null).Select(p => (cfg.Classes[p.Key.cls], p.Value)), halves, new Dictionary<Vector3, string>(), new JsonObject());
        float Share(float x, string t)
        {
            var l = new List<float>();
            foreach (var (textures, s) in split) if (Array.IndexOf(textures, t) is var c and >= 0)
                for (int v = 0; v < s.Pos.Count; v++) if (Math.Abs(s.Pos[v].X - x * 100) < 1) l.Add((s.Colors[v] >> new[] { 8, 0, 24 }[c] & 255) / 255f);
            return l.Count > 0 ? l.Average() : 0;
        }
        float[] over = [Share(24, "/Game/a"), Share(29, "/Game/a"), Share(30, "/Game/a"), Share(31, "/Game/a"), Share(36, "/Game/a")]; float bankIn = Share(55, "/Game/dirt"), bankOut = Share(70, "/Game/dirt");
        check(over[0] > 0.98f && over[4] < 0.02f && over[1] > over[2] && over[2] > over[3] && over[2] is > 0.3f and < 0.7f && bankIn > 0.95f && bankOut < 0.02f,
              $"ground blend: across a border at 30 m, {string.Join(", ", over.Select(x => x.ToString("0.00")))} at 24, 29, 30, 31 and 36 m; the bank {bankIn:0.00}, beside it {bankOut:0.00}");
    }
}
