using System.Numerics;

namespace AcrRef;

internal sealed partial class RoadEdges
{
    /// stage-selftest: a gravel road `width` cm wide and 30 m long between dead straight edges in grass of two textures, one triangle of
    /// it with all its corners on the edge, its strip cut as Cut does. Whatever the strip's material draws, neither of its
    /// borders may be a straight line: every 3 m of them are at least 8 cm deep across the line fitted to them, and cross it twice. It is all
    /// road (U 0) on the inner border and all ground on the outer one, no area is lost or drawn twice, and no side is left open
    /// or meets a vertex in its middle. Null, or what is wrong.
    internal static string? SelfTest(float width, float ragged = 30)
    {
        if (Straight([1, 1, 1, 1], ragged) is { } bad && ragged > 0) return bad;
        if (Straight([1, 1, 2, 3], 30) is null) return "the mix of the game's roadsides, which covers the inner line with grass, is not refused";
        float half = width / 2;
        float[] across = [-600, -half - 150, -half, 0, half, half + 150, 600];
        var road = new ProcMesh.Section(); ProcMesh.Section[] grass = [new(), new()];
        Vector3 At(int i, int j) => new(i * 50, across[j], 0);
        void Tri(ProcMesh.Section s, Vector3 a, Vector3 b, Vector3 c)
        {
            foreach (var p in new[] { a, b, c }) { s.Idx.Add((uint)s.Pos.Count); s.Pos.Add(p); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(default); }
        }
        for (int i = 0; i < 60; i++)
            for (int j = 0; j + 1 < across.Length; j++)
            {
                var s = j is 2 or 3 ? road : grass[i / 10 % 2];
                if (i == 30 && j == 3)   // a tip of the grass up to the middle of the road
                {
                    Tri(road, At(i, j), At(i + 1, j), At(i + 1, j + 1)); Tri(grass[0], At(i, j), At(i + 1, j + 1), At(i, j + 1));
                    continue;
                }
                Tri(s, At(i, j), At(i + 1, j), At(i + 1, j + 1)); Tri(s, At(i, j), At(i + 1, j + 1), At(i, j + 1));
            }
        static float Area(ProcMesh.Section s)
        {
            float sum = 0;
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]] - a, c = s.Pos[(int)s.Idx[t + 2]] - a;
                float one = (b.X * c.Y - b.Y * c.X) / 2;
                if (one < 0) return float.NaN;   // turned over
                sum += one;
            }
            return sum;
        }
        float before = Area(road) + grass.Sum(Area);

        var e = Between([road], grass, []);
        foreach (var s in e._segs) (s.Style, s.Look) = (s.Ground ? 0 : -1, 0);   // the strip's two ends: no grass there
        var file = Path.GetTempFileName();
        Toml cfg;
        try
        {
            File.WriteAllText(file, "[textured]\nroad_edge_along_m = 3.84\nroad_edge_wander_every_m = 2.5\nroad_edge_mask_m = 2\n");
            cfg = Toml.Load(file);
        }
        finally { File.Delete(file); }
        var band = new Band("", null, new Stones("", 0, null, "road"), -45, 85, 0, 0, ragged, 25);
        var drawn = new Dictionary<(int, int, int), Drawn>();
        e.CutAll([("", cfg, road)], [(grass[0], 0), (grass[1], 1)], [[band]], drawn, (_, look) => look);
        if (drawn.Count != 2) return $"{drawn.Count} strips";
        ProcMesh.Section[] all = [road, .. grass, .. drawn.Values.Select(d => d.S)];
        float after = all.Sum(Area);
        if (!(MathF.Abs(after - before) < 1e-4f * before)) return $"{before / 1e4:0.000} m2 of road and grass became {after / 1e4:0.000}";

        static bool Outline(Vector3 p) => p.X is < 0.01f or > 2999.99f || MathF.Abs(p.Y) > 599.99f;

        // the strip's borders: U on them, and how straight they are away from the tip
        var lines = new Dictionary<(bool outer, bool left, int part), List<Vector2>>();
        var sides = new Dictionary<(Vector3, Vector3), (float, float)>();
        foreach (var d in drawn.Values)
            for (int t = 0; t < d.S.Idx.Count; t++)
            {
                int u = (int)d.S.Idx[t], v = (int)d.S.Idx[t % 3 == 2 ? t - 2 : t + 1]; Vector3 a = d.S.Pos[u], b = d.S.Pos[v];
                if (!sides.Remove((b, a))) sides[(a, b)] = (d.S.Uv[u].X, d.S.Uv[v].X);
            }
        foreach (var ((a, b), (u, v)) in sides)
        {
            if (a.X is < 300 or >= 2700 or >= 1450 and <= 1600) continue;   // the strip's ends (no grass there), the tip
            bool outer = u + v > Full;
            if (MathF.Abs(u - (outer ? Full : 0)) > 1e-3f || MathF.Abs(v - (outer ? Full : 0)) > 1e-3f) return $"U {u:0.###} and {v:0.###} on the strip's border at {a}";
            var key = (outer, a.Y < 0, (int)(a.X / 300));
            if (key.Item3 != 5) (lines.TryGetValue(key, out var l) ? l : lines[key] = new()).Add(XY(a));
        }
        if (lines.Count != 28) return $"a border in {lines.Count} of 28 places";
        foreach (var (key, l) in lines)
        {
            l.Sort((a, b) => a.X.CompareTo(b.X));
            float mx = l.Average(p => p.X), my = l.Average(p => p.Y), slope = l.Sum(p => (p.X - mx) * (p.Y - my)) / l.Sum(p => (p.X - mx) * (p.X - mx));
            var off = l.Select(p => p.Y - my - slope * (p.X - mx)).ToList();
            float deep = off.Max() - off.Min(); int turns = Enumerable.Range(1, off.Count - 1).Count(i => off[i] > 0 != off[i - 1] > 0);
            if (deep < 8 || turns < 2) return $"a straight {(key.outer ? "outer" : "inner")} line at {key.part * 3} m: {deep:0.0} cm deep, crossing the line fitted to it {turns} times in 3 m";
        }

        // every side once each way round, but for the outline
        var open = new HashSet<(Vector3, Vector3)>();
        foreach (var s in all) foreach (var (a, b) in Edges(s)) if (!open.Remove((b, a)) && !open.Add((a, b))) return $"a side drawn twice at {a}";
        if (open.Any(x => !Outline(x.Item1) || !Outline(x.Item2))) return $"{open.Count(x => !Outline(x.Item1) || !Outline(x.Item2))} open sides: {string.Join(", ", open.Where(x => !Outline(x.Item1) || !Outline(x.Item2)).Take(4))}";
        return null;
    }

    /// stage-selftest: a road with a strip of two bands (tarmac's) and beside it, in the ground, a sliver within Snap of the line
    /// between them. mixed: with a gravel road elsewhere in the stage, so that all is put together again (Join). The sliver is
    /// in one of the bands, no side of it left open. Null, or what is wrong.
    internal static string? SliverSelfTest(bool mixed)
    {
        ProcMesh.Section road = new(), grass = new(), gravel = new(), beyond = new();
        void Mesh(ProcMesh.Section s, float x, (float x, float y)[] at, params uint[] idx)
        {
            uint n = (uint)s.Pos.Count;
            foreach (var p in at) { s.Pos.Add(new(x + p.x, p.y, 0)); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(default); }
            foreach (uint i in idx) s.Idx.Add(n + i);
        }
        // 2 m of it, and 3 m either way to where the road and the ground end
        (float, float)[] inside = [(0, -300), (800, -300), (800, 0), (500, 0), (300, 0), (0, 0)], ground = [(0, 0), (300, 0), (500, 0), (800, 0), (500, 5), (400, 4.8f), (300, 5), (800, 300), (0, 300)];
        uint[] roads = [0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 5], grounds = [1, 2, 5, 2, 4, 5, 4, 6, 5, 6, 1, 5, 2, 3, 4, 3, 7, 4, 4, 7, 8, 4, 8, 6, 6, 8, 0, 0, 1, 6];
        Mesh(road, 0, inside, roads); Mesh(grass, 0, ground, grounds);
        Mesh(gravel, 5000, inside, roads); Mesh(beyond, 5000, ground, grounds);
        var file = Path.GetTempFileName();
        Toml cfg;
        try
        {
            File.WriteAllText(file, "[textured]\nroad_edge_along_m = 3.84\nroad_edge_wander_every_m = 2.5\nroad_edge_mask_m = 2\n");
            cfg = Toml.Load(file);
        }
        finally { File.Delete(file); }
        var e = Between(mixed ? [road, gravel] : [road], mixed ? [grass, beyond] : [grass], []);
        foreach (var s in e._segs) (s.Style, s.Look) = (s.Ground ? s.A.X < 2500 ? 0 : 1 : -1, 0);
        List<Band> two = [new("", "", null, -40, 5, 0, 0), new("", null, new Stones("", 0, null), 5, 70, 20, 0)], one = [new("", null, new Stones("", 0, null, "road"), -45, 85, 0, 0, 30, 25)];
        var drawn = new Dictionary<(int, int, int), Drawn>();
        if (mixed) e.CutAll([("", cfg, road), ("", cfg, gravel)], [(grass, 0), (beyond, 0)], [two, one], drawn, (_, look) => look);
        else e.CutAll([("", cfg, road)], [(grass, 0)], [two], drawn, (_, look) => look);
        var tip = new Vector3(400, 4.8f, 0); var open = new HashSet<(Vector3, Vector3)>();
        foreach (var s in drawn.Values.Select(d => d.S).Append(road).Append(grass))
            foreach (var (a, b) in Edges(s).Where(x => x.Item1 == tip || x.Item2 == tip)) if (!open.Remove((b, a))) open.Add((a, b));
        return !drawn.Values.Any(d => d.S.Pos.Contains(tip)) ? "no strip at the sliver" : open.Count > 0 ? $"{open.Count} open sides at the sliver's tip" : null;
    }

    /// stage-selftest: a gravel road 3 m wide with two ditches 1.5 m wide, 12 m and 30 m long, the second one's end at a side road and
    /// its middle 2.95 m wide, from 2.5 m beyond the tongue. Their
    /// gravel runs out (RunOut): where a ditch meets the ground at its end no more than 60 cm of its gravel's border is
    /// within 50 cm of it, it gets no wider towards its ends than at 1 m steps before, and is as wide as it was in its middle, where
    /// none of it is taken. The
    /// side road's end stays. No area is lost, drawn twice or turned over, by that nor by the strips of the road and the ditch after
    /// it, and that leaves no side open. Null, or what is wrong.
    internal static string? EndsSelfTest(float end)
    {
        float[] across = [-600, -150, 0, 150, 180, 210, 240, 270, 300, 445, 600];
        ProcMesh.Section road = new(), grass = new(), ditch = new();
        bool Ditch(int i) => i is >= 5 and < 17 or >= 25 and < 55;
        void Tri(ProcMesh.Section s, params Vector3[] corners)
        {
            foreach (var p in corners) { s.Idx.Add((uint)s.Pos.Count); s.Pos.Add(p); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(default); }
        }
        for (int i = 0; i < 60; i++)
            for (int j = 0; j + 1 < across.Length; j++)
            {
                var s = j is 1 or 2 || j > 2 && i is >= 55 and < 59 ? road : j is > 2 and < 8 && Ditch(i) || j == 8 && i is >= 33 and < 47 ? ditch : grass;
                Vector3 a = new(i * 100, across[j], 0), b = new(i * 100 + 100, across[j], 0), c = new(i * 100 + 100, across[j + 1], 0), d = new(i * 100, across[j + 1], 0);
                Tri(s, a, b, c); Tri(s, a, c, d);
            }
        ProcMesh.Section[] three = [road, grass, ditch];
        string? Surface(IEnumerable<ProcMesh.Section> all, bool closed, string after)
        {
            double sum = 0; var open = new HashSet<(Vector3, Vector3)>();
            foreach (var s in all)
            {
                for (int t = 0; t + 2 < s.Idx.Count; t += 3)
                {
                    Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]] - a, c = s.Pos[(int)s.Idx[t + 2]] - a;
                    float one = (b.X * c.Y - b.Y * c.X) / 2;
                    if (one < 0) return $"a triangle turned over at {a} after {after}";
                    sum += one;
                }
                foreach (var (a, b) in Edges(s)) if (!open.Remove((b, a)) && !open.Add((a, b))) return $"a side drawn twice at {a} after {after}";
            }
            const double want = 6000d * 1200;
            if (Math.Abs(sum - want) > 1e-5 * want) return $"{want / 1e4:0.000} m2 became {sum / 1e4:0.000} after {after}";
            static bool Outline(Vector3 p) => p.X is < 0.01f or > 5999.99f || MathF.Abs(p.Y) > 599.99f;
            return closed && open.Any(x => !Outline(x.Item1) || !Outline(x.Item2)) ? $"open sides at {open.First(x => !Outline(x.Item1) || !Outline(x.Item2))} after {after}" : null;
        }

        var file = Path.GetTempFileName();
        Toml cfg;
        try
        {
            File.WriteAllText(file, FormattableString.Invariant($"[textured]\nditch_end_m = {end}\nditch_end_share = 0.4\nditch_end_ragged_m = 0.2\nroad_edge_detail_m = 0.25\nroad_edge_along_m = 3.84\nroad_edge_wander_every_m = 2.5\nroad_edge_mask_m = 2\n"));
            cfg = Toml.Load(file);
        }
        finally { File.Delete(file); }
        var (ends, _, left) = RunOut(ditch, [road], grass, [], cfg);
        if (Surface(three, true, "the ends") is { } bad) return bad;
        // the gravel's border with the ground near each end, and its width on the way there
        foreach (var (tip, on) in new[] { (500f, 1), (1700f, -1), (2500f, 1) })
        {
            float square = Between([ditch], [grass], [])._segs.Where(x => x.Ground && (x.A.X - tip) * on < 50 && (x.B.X - tip) * on < 50 && MathF.Abs(x.A.X - tip) < 200).Sum(x => Vector2.Distance(XY(x.A), XY(x.B)));
            if (square > 60) return $"cut off square: {square:0} cm of the gravel's border at the end at {tip / 100:0} m";
            float before = 0;
            foreach (int k in new[] { 1, 2, 3, 4 })
            {
                float wide = ditch.Idx.Select(v => ditch.Pos[(int)v]).Where(p => (p.X - tip) * on is var t && t > k * 100 - 60 && t < k * 100 + 40).Select(p => p.Y - 150).DefaultIfEmpty(0).Max();
                if (wide < before - 25 || k == 1 && wide > 100) return $"{wide:0} cm of gravel {k} m from the end at {tip / 100:0} m, {before:0} cm before";
                before = wide;
            }
        }
        foreach (var (x, y) in new[] { (1100f, 300f), (4000, 445), (5500, 300) })
            if (!ditch.Idx.Any(v => ditch.Pos[(int)v] is var p && MathF.Abs(p.X - x) < 1 && p.Y == y)) return $"the gravel is no longer {(y - 150) / 100} m wide at {x / 100:0} m";
        double middle = 0;
        for (int t = 0; t + 2 < ditch.Idx.Count; t += 3)
        {
            Vector3 a = ditch.Pos[(int)ditch.Idx[t]], b = ditch.Pos[(int)ditch.Idx[t + 1]], c = ditch.Pos[(int)ditch.Idx[t + 2]];
            if (MathF.Min(a.X, MathF.Min(b.X, c.X)) >= 3399.9f) middle += Vector3.Cross(b - a, c - a).Z / 2;
        }
        const double all = 2100d * 150 + 1300 * 145;
        if (Math.Abs(middle - all) > 1e-4 * all) return $"{(all - middle) / 1e4:0.00} m2 of gravel taken from the ditch's middle";
        if (ends is null || left != 1) return $"{left} ends left as they were, not the one at the side road";

        // the strips of the road, then of the ditch
        var drawn = new Dictionary<(int, int, int), Drawn>(); var edge = new Dictionary<(int, int, int), Drawn>();
        var e = Between([road], [grass, ditch], []); e.MeetTongues(ends);
        foreach (var s in e._segs) (s.Style, s.Look) = (s.Ground ? 0 : -1, 0);
        e.BesideTongues([new("grass", grass, null, 0), new("gravel", ditch, null, 0)]);
        var at = Between([ditch], [grass], [], ends);
        foreach (var s in at._segs) (s.Style, s.Look) = (s.Ground ? 0 : -1, 0);
        e.CutAll([("", cfg, road)], [(grass, 0), (ditch, 1)], [[new Band("", null, new Stones("", 0, null, "road"), -45, 85, 0, 0, 30, 25)]], drawn, (_, look) => look);
        if (Surface([.. three, .. drawn.Values.Select(d => d.S)], true, "the road's strip") is { } lost) return lost;
        at.CutAll([("", cfg, ditch)], [(grass, 0)], [[new Band("", null, new Stones("", 0, null), -30, 60, 0, 15, 15, 25)]], edge, (_, look) => look);
        if (edge.Count != 1) return $"{edge.Count} strips along the ditch";
        // round the tips too: gravel and grass meet nowhere but at the side road's corner
        float bare = Between([ditch], [grass], [])._segs.Where(x => x.Ground && x.A.X < 5400).Sum(x => Vector2.Distance(XY(x.A), XY(x.B)));
        if (bare > 5) return $"{bare:0} cm of the gravel's border without a strip";
        return Surface([.. three, .. drawn.Values.Select(d => d.S), .. edge.Values.Select(d => d.S)], false, "the ditch's strip");
    }
}
