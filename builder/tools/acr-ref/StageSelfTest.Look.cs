using System.IO.Compression;
using System.Numerics;

namespace AcrRef;

/// fork extension: stage-selftest's checks of how the sections are drawn (UvWrap.cs, RoadEdges.cs, NativeGround.Cover.cs), called from Run.
internal static partial class StageSelfTest
{
    /// UvWrap on a 120 m strip of 1 m quads 3 km from the origin at 4 m a repeat, with the road's other UV channels: every
    /// triangle keeps its corners, its UV differences and its UVs' fraction of a repeat; as 16-bit floats none is coarse
    /// (all were before); every per-vertex list stays full; a second pass changes nothing.
    static void UvWrapTest(Action<bool, string> check)
    {
        var s = new ProcMesh.Section { BoxRepeatCm = 400 };
        for (int i = 0; i <= 120; i++)
            for (int j = 0; j <= 2; j++)
            {
                var p = new Vector3(300000 + i * 100, -280000 + j * 100, i * 3 % 7);
                s.Pos.Add(p); s.Nrm.Add(Vector3.UnitZ); s.Tan.Add(Vector3.UnitX); s.TanFlip.Add(j == 1); s.Colors.Add((uint)s.Pos.Count);
                s.Uv.Add(new Vector2(p.X, p.Y) / 400);
                s.Uv1.Add(new Vector2(j / 2f, p.X / 780)); s.Uv2.Add(new Vector2(0.5f + j, p.X / 10000)); s.Uv3.Add(new Vector2(0.5f - j, p.X / 10000));
            }
        for (uint i = 0; i < 120; i++)
            for (uint j = 0; j < 2; j++) { uint a = i * 3 + j; s.Idx.AddRange([a, a + 1, a + 3, a + 1, a + 4, a + 3]); }
        var corners = s.Idx.Select(v => ((int)v, s.Pos[(int)v], s.Uv[(int)v], s.Uv1[(int)v], s.Uv2[(int)v], s.Uv3[(int)v], s.Colors[(int)v])).ToList();
        int n0 = s.Pos.Count, coarse0 = UvWrap.Coarse(s).coarse;
        int copied = UvWrap.Wrap(s, 16, 4);
        static bool Whole(float d, float by) => Math.Abs(d / by - MathF.Round(d / by)) < 1e-3f;
        bool same = true;
        for (int k = 0; k < s.Idx.Count; k++)
        {
            int v = (int)s.Idx[k]; var (_, p, u0, u1, u2, u3, c) = corners[k];
            int v0 = (int)s.Idx[k - k % 3]; var first = corners[k - k % 3];   // the triangle's first corner
            same &= s.Pos[v] == p && s.Colors[v] == c && s.Uv1[v].X == u1.X && s.Uv2[v].X == u2.X && s.Uv3[v].X == u3.X
                    && Whole(u0.X - s.Uv[v].X, 16) && Whole(u0.Y - s.Uv[v].Y, 16) && Whole(u1.Y - s.Uv1[v].Y, 16)
                    && Whole(u2.Y - s.Uv2[v].Y, 4) && Whole(u3.Y - s.Uv3[v].Y, 4)
                    && Vector2.Distance(s.Uv[v] - s.Uv[v0], u0 - first.Item3) < 1e-3f;
        }
        bool full = new[] { s.Nrm.Count, s.Tan.Count, s.TanFlip.Count, s.Colors.Count, s.Uv.Count, s.Uv1.Count, s.Uv2.Count, s.Uv3.Count }.All(n => n == s.Pos.Count);
        int coarse = UvWrap.Coarse(s).coarse, again = UvWrap.Wrap(s, 16, 4);
        check(same && full && copied == s.Pos.Count - n0 && copied > 0 && copied < n0 / 10 && coarse0 == s.Idx.Count / 3 && coarse == 0 && again == 0,
              $"UvWrap: {s.Idx.Count / 3} triangles 3 km out shifted by whole repeats ({copied} of {n0} vertices copied), {coarse0} -> {coarse} coarse as 16-bit floats, a second pass copies {again}");
    }

    /// The strip a gravel road is worn into the grass with (RoadEdges.SelfTest.cs), and that the test sees a straight one.
    static void RoadEdgesTest(Action<bool, string> check)
    {
        foreach (float width in new[] { 220f, 300, 700 })
        {
            var problem = RoadEdges.SelfTest(width);
            check(problem is null, $"road edges: both borders of a {width / 100:0.0} m gravel road's strip are ragged, all road on the inner one and all ground on the outer, nothing lost or open" + (problem is null ? "" : $": {problem}"));
        }
        var straight = RoadEdges.SelfTest(300, ragged: 0);
        check(straight is not null && straight.StartsWith("a straight"), $"road edges: cut straight, the same strip is refused: {straight ?? "no problem seen"}");
        foreach (bool mixed in new[] { false, true })
        {
            var sliver = RoadEdges.SliverSelfTest(mixed);
            check(sliver is null, $"road edges: a sliver on the line between asphalt's two strips{(mixed ? ", with a gravel road in the stage," : "")} is drawn in one of them" + (sliver is null ? "" : $": {sliver}"));
        }
        var ends = RoadEdges.EndsSelfTest(5.5f);
        check(ends is null, "road edges: a gravel ditch's gravel runs out at its ends, but not at a side road, its strip round the tip, nothing lost, doubled or open" + (ends is null ? "" : $": {ends}"));
        var square = RoadEdges.EndsSelfTest(0);
        check(square is not null && square.StartsWith("cut off square"), $"road edges: left as the generator made it, the same ditch is refused: {square ?? "no problem seen"}");
    }

    /// The land cover map (NativeGround.Cover.cs): read from an IR's files, a wrong one refused; then four classes and one the
    /// config does not have in Voronoi cells over a jittered 80 m grid of 1 m, one corner of it already dirt by its slope: the
    /// area is kept, every inner side has its two triangles, none is turned over, the dirt stays as it is, and each other
    /// triangle over 1 m from a border is in its cell's class. Then patches hardly larger than the triangles, where several
    /// classes meet in one: no ground twice, no side open.
    static void LandCoverTest(Action<bool, string> check)
    {
        const int n = 80;
        string[] names = ["", "a", "b", "c", "unknown"];
        var rnd = new Random(5);
        var sites = Enumerable.Range(0, 25).Select(i => (x: rnd.NextDouble() * n, z: rnd.NextDouble() * n, c: i % names.Length)).ToArray();
        int At(double x, double z) => sites.MinBy(s => (s.x - x) * (s.x - x) + (s.z - z) * (s.z - z)).c;
        var cells = new byte[n * n]; for (int i = 0; i < cells.Length; i++) cells[i] = (byte)At(i % n + 0.5, i / n + 0.5);

        NativeGround.Config cfg; NativeGround.Cover cover; bool read, refused = true;
        var dir = Directory.CreateTempSubdirectory("acr-ref-land-cover-").FullName;
        try
        {
            string classes = string.Concat(new[] { "a", "b", "c", "d", "e", "grass", "dirt" }.Select(c => $"class_{c} = [\"/Game/x\"]\ntile_{c}_m = 4\n"));
            NativeGround.Config Conf(string name, string stage)
            {
                var path = Path.Combine(dir, name); File.WriteAllText(path, $"[native_ground]\ndefault = \"grass\"\nland_cover = false\n{classes}[stage]\n{stage}\n");
                return NativeGround.Load(path);
            }
            cfg = Conf("on.toml", "land_cover = 1");
            read = cfg.LandCover && Conf("word.toml", "land_cover = \"on\"").LandCover && Conf("case.toml", "land_cover = \"True\"").LandCover && !Conf("none.toml", "").LandCover && !Conf("zero.toml", "land_cover = 0").LandCover;
            var manifest = NativeGround.Cover.ManifestIn(dir); var folder = Path.GetDirectoryName(manifest)!; Directory.CreateDirectory(folder);
            using (var z = new GZipStream(File.Create(Path.Combine(folder, "cover.u8.gz")), CompressionLevel.Fastest)) z.Write(cells);
            File.WriteAllText(Path.Combine(folder, "plain.gz"), "not gzip");
            string Manifest(string w, string grid = "cover.u8.gz", string none = "\"\"") =>
                $"{{\"schema\":\"land_cover/1\",\"grid\":\"{grid}\",\"width\":{w},\"height\":{n},\"cell_m\":1.0,\"min_x\":0,\"min_z\":0,\"classes\":[{none},\"a\",\"b\",\"c\",\"unknown\"]}}";
            File.WriteAllText(manifest, Manifest($"{n}"));
            cover = NativeGround.Cover.Load(manifest, p => (p.X / 100.0, p.Y / 100.0));
            read &= cover.Cells.AsSpan().SequenceEqual(cells) && cover.Names.SequenceEqual(names) && cover.Unknown(cfg).SequenceEqual(["unknown"]);
            // another size, a number that is not whole, a name that is null, no grid, a grid that is not gzip, half a manifest
            foreach (var bad in new[] { Manifest($"{n - 1}"), Manifest($"{n + 1}"), Manifest($"{n}.0"), Manifest($"{n}", none: "null"), Manifest($"{n}", "none.gz"),
                                        Manifest($"{n}", "plain.gz"), Manifest($"{n}")[..50] })
            {
                File.WriteAllText(manifest, bad);
                try { NativeGround.Cover.Load(manifest, cover.ToIr); refused = false; }
                catch (Exception e) { refused &= e is InvalidDataException && e.Message.Contains(manifest); }
            }
            try { Conf("wrong.toml", "land_cover = \"yes\""); refused = false; } catch (ArgumentException) { }
        }
        finally { Directory.Delete(dir, true); }
        check(read && refused, $"land cover: map and land_cover key read ({read}), broken ones refused by name ({refused})");

        ProcMesh.Section s = new(); List<NativeGround.Class> cls = [];
        void Ground(float side)   // n x n squares of side m, a corner of dirt
        {
            s = new(); cls = [];
            for (int y = 0; y <= n; y++)
                for (int x = 0; x <= n; x++)
                {
                    bool rim = x == 0 || y == 0 || x == n || y == n; float J() => rim ? 0 : (float)(rnd.NextDouble() - 0.5) * 0.6f;
                    s.Pos.Add(new Vector3((x + J()) * side * 100, (y + J()) * side * 100, (float)rnd.NextDouble() * side * 30)); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(Vector2.Zero);
                }
            for (uint y = 0; y < n; y++)
                for (uint x = 0; x < n; x++)
                {
                    uint a = y * (n + 1) + x; s.Idx.AddRange([a, a + 1, a + n + 1, a + 1, a + n + 2, a + n + 1]);
                    var c = cfg.Classes[x < 20 && y < 20 ? "dirt" : "grass"]; cls.Add(c); cls.Add(c);
                }
        }
        int Open()   // inner sides without their second triangle
        {
            var open = new HashSet<(uint, uint)>(); float far = s.Pos.Max(p => p.X);
            for (int t = 0; t < s.Idx.Count; t += 3)
                for (int k = 0; k < 3; k++) { uint a = s.Idx[t + k], b = s.Idx[t + (k + 1) % 3]; if (!open.Remove((b, a))) open.Add((a, b)); }
            bool Rim(uint i) => s.Pos[(int)i] is var p && (p.X < 0.1f || p.Y < 0.1f || p.X > far - 0.1f || p.Y > far - 0.1f);
            return open.Count(e => !Rim(e.Item1) || !Rim(e.Item2));
        }
        double Area(string? of) => Enumerable.Range(0, cls.Count).Where(t => of is null || cls[t].Name == of).Sum(t =>
            (double)Vector3.Cross(s.Pos[(int)s.Idx[t * 3 + 1]] - s.Pos[(int)s.Idx[t * 3]], s.Pos[(int)s.Idx[t * 3 + 2]] - s.Pos[(int)s.Idx[t * 3]]).Length() / 2e4);
        Ground(1);
        double all = Area(null), dirt = Area("dirt"); int n0 = cls.Count;
        NativeGround.ApplyCover(cfg, cover, s, cls);
        int inner = Open(), turned = 0, wrong = 0, seen = 0;
        for (int t = 0; t < s.Idx.Count; t += 3)
        {
            Vector3 p = s.Pos[(int)s.Idx[t]], q = s.Pos[(int)s.Idx[t + 1]], r = s.Pos[(int)s.Idx[t + 2]]; if (Vector3.Cross(q - p, r - p).Z < 0) turned++;
            var m = (p + q + r) / 300; int c = At(m.X, m.Y);
            if (cls[t / 3].Name == "dirt" || new[] { (1, 0), (-1, 0), (0, 1), (0, -1) }.Any(d => At(m.X + d.Item1, m.Y + d.Item2) != c)) continue;
            seen++; if (cls[t / 3].Name != (cfg.Classes.ContainsKey(names[c]) ? names[c] : "grass")) wrong++;
        }
        check(inner == 0 && turned == 0 && wrong == 0 && seen > n0 / 2 && cls.Count > n0 && Math.Abs(Area(null) - all) < all * 1e-5 && Math.Abs(Area("dirt") - dirt) < dirt * 1e-5,
              $"land cover: {n0} -> {cls.Count} triangles cut along the map's borders, {inner} inner sides open, {turned} turned over, {wrong} of {seen} in another class, " +
              $"area {all:0.00} -> {Area(null):0.00} m2, dirt {dirt:0.00} -> {Area("dirt"):0.00} m2");

        const int wide = n * 3;
        var small = Enumerable.Range(0, 4000).Select(_ => (x: rnd.NextDouble() * wide, z: rnd.NextDouble() * wide, c: (byte)rnd.Next(6))).ToArray();
        var many = new byte[wide * wide]; for (int i = 0; i < many.Length; i++) many[i] = small.MinBy(p => (p.x - i % wide) * (p.x - i % wide) + (p.z - i / wide) * (p.z - i / wide)).c;
        Ground(3); all = Area(null);
        NativeGround.ApplyCover(cfg, cover with { Names = ["", "a", "b", "c", "d", "e"], Cells = many, W = wide, H = wide }, s, cls);
        inner = Open();
        check(inner == 0 && cls.Count > n0 && Math.Abs(Area(null) - all) < all * 1e-6, $"land cover: {small.Length} small patches on triangles of 3 m: {inner} inner sides open, area {all:0.00} -> {Area(null):0.00} m2");
    }
}
