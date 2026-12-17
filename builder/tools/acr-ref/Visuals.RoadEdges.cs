using System.Text.Json.Nodes;
using CUE4Parse.FileProvider;

namespace AcrRef;

internal static partial class Visuals
{
    /// fork extension (RoadEdges): the ground's sections, each with the texture it is drawn in and its repeat (native ground:
    /// the classes' variants and the ground looks; without it only the sections).
    static List<RoadEdges.Ground> EdgeGrounds(Options opt, ProcMesh.Section terrain, Dictionary<string, GroundLooks.Lining> looks,
                                              SortedDictionary<(string cls, int variant), ProcMesh.Section>? parts)
    {
        var linings = GroundLooks.Used(looks);
        if (parts is null) return [new("terrain", terrain, null, 0), .. linings.Select(l => new RoadEdges.Ground(l.Name, l.Section, null, 0))];
        var ng = NativeGround.Load(opt.NativeGround!);
        // the default class first: what a ground without a usable texture falls back to
        return [.. parts.OrderBy(p => p.Key.cls != ng.Default).Select(p => new RoadEdges.Ground($"{p.Key.cls}_{p.Key.variant}", p.Value,
                        ng.Classes[p.Key.cls].Material is null ? ng.Classes[p.Key.cls].Look(p.Key.variant) : null, ng.Repeat(ng.Classes[p.Key.cls]))),
                .. linings.Where(l => !l.Name.StartsWith(NativeGround.LiningPrefix)).Select(l => new RoadEdges.Ground(l.Name, l.Section, l.Texture, l.TileM))];
    }

    /// fork extension (RoadEdges): the material of a look's stones (or its own road's) worn into the ground beside them, by the strip's name.
    /// Null without the native ground, or where either texture lacks the game's _L and _N maps.
    static RoadEdges.Mic EdgeMics(Options opt, Dr2Materials? dr2, Func<DefaultFileProvider>? openGame)
    {
        var maps = new Dictionary<string, NativeGround.ReliefMaps?>();
        return (name, stones, ground) =>
        {
            if (opt.NativeGround is null || dr2 is null || openGame is null || ground.Texture is null) return null;
            var missing = new[] { stones.Road is null ? stones.Texture : ground.Texture, ground.Texture }.Distinct().Where(t => !maps.ContainsKey(t)).ToList();
            if (missing.Count > 0)
            {
                var why = new JsonObject();
                using var game = openGame();
                foreach (var (t, m) in NativeGround.FindReliefMaps(missing, game, why)) maps[t] = m;
                foreach (var (t, w) in why) Console.WriteLine($"visuals: road edges: {name}: {t} not usable: {w}");
            }
            if (stones.Road is not null) return maps[ground.Texture] is { } g ? Graded(opt, dr2, dr2.EdgeRoadMic(name, stones.Road, stones.Blend!, stones.Gain, new(ground.Texture, g, ground.TileM)), stones, ground) : null;   // Graded: Visuals.NativeGroundBlend.cs
            return maps[stones.Texture] is { } a && maps[ground.Texture] is { } b
                ? Graded(opt, dr2, dr2.EdgeMic(name, new(stones.Texture, a, stones.TileM, stones.Tint), new(ground.Texture, b, ground.TileM)), stones, ground) : null;
        };
    }
}
