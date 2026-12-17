using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages, ACRMapGenerator): the native ground's classes mixed into each other (ground_blend in
/// [native_ground]) instead of one texture a section, parted by a line. The classes that mix (the default, the land cover
/// map's, the dirt of the banks) are cut as before, so the road's edge finds each in its own texture (RoadEdges); then
/// their triangles are put together again and every vertex gets the share of each texture there:
///   - by the map: each class's share falls over blend_border_m across its border,
///   - by the slope: the banks' over blend_slope_deg around their threshold,
///   - a class's second texture in patches about patch_m wide, and the grass in patches through the other classes.
/// The material (Dr2Materials.GroundMic) lays its textures over each other by the vertex colour: the default class's first
/// texture in R, 255 everywhere, and three more in G, B and A. Each texture keeps its channel on the whole stage, so that
/// sections with other textures meet without a step: where a channel's texture changes, its share is 0. Textures
/// that meet get channels of their own; where three channels are too few, a margin of the ground is left between them.
/// Only how the ground is drawn: no triangle is moved, added or left out.
internal static partial class NativeGround
{
    /// How the game draws a texture ([ground_look.<name>]); Mean: the texture's own colour (linear).
    internal sealed record Look(double TileM, float Saturation, float[] Tint, float Specular, float Normal, float[]? Mean);

    internal sealed record Blend(double BorderM, double SlopeDeg, double Patches, double PatchM, IReadOnlyDictionary<string, Look> Looks)
    {
        /// A texture's look; one without an entry in its own colour, as dark as the others are seen on average.
        public Look Of(string texture, double tileM) => Looks.GetValueOrDefault(ObjectName(texture)) ?? new Look(tileM, 1, [1, 1, 1], 0.1f, 1, null);
    }

    static string ObjectName(string path) => path[(path.LastIndexOf('/') + 1)..];

    /// What [native_ground] says of mixing; null: a texture a section, as without the key.
    static Blend? BlendOf(Toml t)
    {
        const string of = "native_ground", look = "ground_look.";
        if (!t[of].TryGetValue("ground_blend", out var on) || on is not true and not (double and not 0)) return null;
        float[] Rgb(string s, string key) => t.Arr(s, key).Select(Convert.ToSingle).ToArray();
        var looks = t.Sections().Where(s => s.StartsWith(look)).ToDictionary(s => s[look.Length..], s =>
            new Look(t.Num(s, "tile_m"), (float)t.Num(s, "saturation"), Rgb(s, "tint"), (float)t.Num(s, "specular"), (float)t.Num(s, "normal"), Rgb(s, "mean")));
        return new Blend(Math.Max(0.5, t.Num(of, "blend_border_m")), Math.Max(0.5, t.Num(of, "blend_slope_deg")), Math.Clamp(t.Num(of, "blend_patches"), 0, 1),
                         Math.Max(1, t.Num(of, "blend_patch_m")), looks);
    }

    /// How much of the patches of the ground a texture takes, by how near the two are in colour: 1 the same, 0 from twice as
    /// bright on in red or green, where a patch would be a blot (dark grass in a pale straw field).
    internal static float Near(Look a, Look b)
    {
        if (a.Mean is null || b.Mean is null) return 1;
        static float Seen(Look l, int c)
        {
            float grey = 0.2126f * l.Mean![0] + 0.7152f * l.Mean[1] + 0.0722f * l.Mean[2];
            return MathF.Max(1e-4f, l.Tint[c] * (grey + (l.Mean[c] - grey) * l.Saturation));
        }
        float apart = MathF.Max(MathF.Abs(MathF.Log2(Seen(a, 0) / Seen(b, 0))), MathF.Abs(MathF.Log2(Seen(a, 1) / Seen(b, 1))));
        return Math.Clamp(1 - apart, 0, 1);
    }

    const string Steep = "_steep";

    /// The classes with those that mix marked (Mixed: their first two textures), each in its first texture at the game's repeat.
    /// Not the steepest class; the one below it up to `steepest` only: where that one starts later, the faces between are a
    /// class of their own (its name + "_steep"), drawn as rock is.
    static void MarkMixed(Dictionary<string, Class> classes, Blend blend, double steepest)
    {
        var slopes = classes.Values.Where(c => c.SlopeDeg is not null).Select(c => c.SlopeDeg!.Value).ToList();
        foreach (var c in classes.Values.ToList())
        {
            if (c.Material is not null || c.Codes.Length > 0) continue;
            // laid from above, so never the steepest class, and the others only up to `steepest`
            if (c.SlopeDeg is { } deg)
            {
                if (deg >= steepest || !slopes.Any(s => s > deg)) continue;
                if (!slopes.Any(s => s > deg && s <= steepest)) classes.TryAdd(c.Name + Steep, c with { Name = c.Name + Steep, Textures = c.Textures[..1], SlopeDeg = steepest });
            }
            classes[c.Name] = c with { Textures = c.Textures[..1], Mixed = c.Textures.Take(2).ToArray(), TileM = blend.Of(c.Textures[0], c.TileM).TileM };
        }
    }

    /// The textures of one section's channels G, B and A.
    internal sealed record Mix(string[] Textures, ProcMesh.Section Section);

    /// The sections of the classes that mix (by their parts after the road's edge is cut out), each with its textures.
    /// line: places that keep one texture (the line the road's edge ends on, in that texture), the mix beside them coming up over LineRings triangles.
    internal static List<Mix> Mixed(Config cfg, IEnumerable<(Class cls, ProcMesh.Section s)> parts, Cover? cover, IReadOnlyDictionary<Vector3, string> line, JsonObject report)
    {
        var blend = cfg.Blend!; var def = cfg.Classes[cfg.Default];
        string ground = def.Mixed![0];
        // one mesh again: a vertex per place
        var at = new Dictionary<Vector3, int>(); var pos = new List<Vector3>(); var nrm = new List<Vector3>(); var idx = new List<int>();
        foreach (var (_, s) in parts)
            foreach (uint v in s.Idx)
            {
                if (!at.TryGetValue(s.Pos[(int)v], out int i)) { at[s.Pos[(int)v]] = i = pos.Count; pos.Add(s.Pos[(int)v]); nrm.Add(s.Nrm[(int)v]); }
                idx.Add(i);
            }
        if (idx.Count == 0) return [];
        int n = pos.Count;

        // the classes in play: the map's and the slope's
        var flat = new List<Class> { def }; float[][]? far = null;
        if (cover is not null)
        {
            var of = cover.Names.Select(x => cfg.Classes.GetValueOrDefault(x) is { Mixed: not null } c ? c : def).ToArray();
            flat.AddRange(of.Distinct().Where(c => c != def).OrderBy(c => c.Name, StringComparer.Ordinal));
            far = Smoothed(Distances(cover, of.Select(c => flat.IndexOf(c)).ToArray(), flat.Count, pos.Select(cover.ToIr).ToArray()), idx);
        }
        var steep = cfg.BySlope.Reverse().Where(c => c.Mixed is not null).ToList();
        var deg = Slopes(nrm, idx);

        var near = flat.Concat(steep).Select(c => Near(blend.Of(c.Mixed![0], c.TileM), blend.Of(ground, def.TileM))).ToArray();
        // each texture's share of each vertex, but the ground's own
        var names = flat.Concat(steep).SelectMany(c => c.Mixed!).Where(t => t != ground).Distinct().ToList(); int m = names.Count;
        var share = new float[n][];
        Parallel.For(0, n, i =>
        {
            var p = pos[i]; var mine = new float[m];
            var cls = new float[flat.Count + steep.Count]; float rest = 1;
            for (int k = steep.Count - 1; k >= 0; k--)
            {
                float up = Ramp((deg[i] - (float)steep[k].SlopeDeg!.Value) / (float)blend.SlopeDeg);
                cls[flat.Count + k] = rest * up; rest *= 1 - up;
            }
            if (far is null) cls[0] = rest;
            else
            {
                float sum = 0;
                for (int k = 0; k < flat.Count; k++)
                {
                    float other = CoverReachM; for (int j = 0; j < flat.Count; j++) if (j != k) other = MathF.Min(other, far[i][j]);
                    sum += cls[k] = Ramp((other - far[i][k]) / (float)blend.BorderM);
                }
                for (int k = 0; k < flat.Count; k++) cls[k] = sum > 0 ? rest * cls[k] / sum : k == 0 ? rest : 0;
            }
            double thin = blend.Patches * Step(0.35, 0.7, Patches(cfg.Seed + 101, p, blend.PatchM)), second = Step(0.3, 0.7, Patches(cfg.Seed + 211, p, cfg.PatchM));
            for (int k = 0; k < cls.Length; k++)
            {
                if (cls[k] <= 0) continue;
                var c = k < flat.Count ? flat[k] : steep[k - flat.Count];
                // the patches only inside a class: two on one border would be four textures in one place
                float inside = Math.Clamp((cls[k] - 0.7f) / 0.3f, 0, 1);
                float b = c.Mixed!.Length > 1 ? cls[k] * inside * (float)second : 0, a = cls[k] - b;
                if (c.Mixed[0] != ground) a *= 1 - inside * near[k] * (float)thin;
                if (names.IndexOf(c.Mixed[0]) is var ia and >= 0) mine[ia] += a;
                if (b > 0 && names.IndexOf(c.Mixed[1]) is var ib and >= 0) mine[ib] += b;
            }
            share[i] = mine;
        });
        var held = Line(pos, idx, line, names, ground, share);
        foreach (var s in share) for (int k = 0; k < m; k++) if (s[k] < 0.03f) s[k] = 0;

        var area = new float[idx.Count / 3];
        for (int t = 0; t < area.Length; t++) area[t] = Vector3.Cross(pos[idx[t * 3 + 1]] - pos[idx[t * 3]], pos[idx[t * 3 + 2]] - pos[idx[t * 3]]).Length() / 2e4f;
        var channel = Channels(m, idx, share, area, out var covers);
        double margin = Margins(idx, share, channel, area, held);
        // a triangle's texture in each channel
        var triples = new (int g, int b, int a)[area.Length];
        for (int t = 0; t < area.Length; t++)
        {
            int[] has = [-1, -1, -1];
            for (int k = 0; k < m; k++) if (share[idx[t * 3]][k] + share[idx[t * 3 + 1]][k] + share[idx[t * 3 + 2]][k] > 0) has[channel[k]] = k;
            triples[t] = (has[0], has[1], has[2]);
        }
        var (sets, setOf) = Sets(triples);

        var sections = sets.Select(_ => new ProcMesh.Section()).ToList(); var map = new Dictionary<(int set, int v, int uses), uint>();
        for (int t = 0; t < area.Length; t++)
        {
            int set = setOf[triples[t]]; var s = sections[set]; var (g, b, a) = triples[t];
            int uses = (g >= 0 ? 1 : 0) | (b >= 0 ? 2 : 0);
            for (int e = 0; e < 3; e++)
            {
                int v = idx[t * 3 + e];
                // under a layer that covers all of it: there if the triangle has it, or the ground would show between the two
                float Sum(int c) { float x = 0; for (int k = 0; k < m; k++) if (channel[k] == c) x += share[v][k]; return MathF.Min(1, x); }
                float over = Sum(2), mid = Sum(1), low = Sum(0); int under = 0;
                float Of(float x, float left, int bit) { if (left > 0.02f) return MathF.Min(1, x / left); if ((uses & bit) == 0) return 0; under |= bit; return 1; }
                float vb = Of(mid, 1 - over, 2), va = Of(low, 1 - over - mid, 1);
                if (!map.TryGetValue((set, v, under), out uint at2))
                {
                    map[(set, v, under)] = at2 = (uint)s.Pos.Count;
                    s.Pos.Add(pos[v]); s.Nrm.Add(nrm[v]); s.Uv.Add(Vector2.Zero); s.Colors.Add(Colour(va, vb, over));
                }
                s.Idx.Add(at2);
            }
        }
        report["border_m"] = blend.BorderM; report["ground"] = ground;
        report["channels"] = new JsonObject(Enumerable.Range(0, m).Select(k => KeyValuePair.Create(ObjectName(names[k]), (JsonNode?)"GBA"[channel[k]].ToString())));
        report["texture_m2"] = new JsonObject(Enumerable.Range(0, m).Select(k => KeyValuePair.Create(ObjectName(names[k]), (JsonNode?)Math.Round(covers[k]))));
        report["m2"] = Math.Round(area.Sum(x => (double)x)); report["margins_m2"] = Math.Round(margin, 1);
        string Name(int k) => k < 0 ? "" : names[k];
        return [.. sets.Select((x, i) => new Mix([Name(x.g), Name(x.b), Name(x.a)], sections[i]))];
    }

    /// A share of 0..1 as the channel's value before the material's own range (Visuals.Range maps it: ground_mic_mix), BGRA with R full.
    static uint Colour(float g, float b, float a)
    {
        static uint Byte(float x) => (uint)MathF.Round(Math.Clamp(x, 0, 1) * 255);
        return Byte(b) | Byte(g) << 8 | 255u << 16 | Byte(a) << 24;
    }

    /// 0..1 over a width of 1 around 0.
    static float Ramp(float x) => Math.Clamp(x + 0.5f, 0, 1);
    static double Step(double from, double to, double x) => Smooth(Math.Clamp((x - from) / (to - from), 0, 1));

    /// Seeded noise, 0..1, about 0.5 on average, in patches about size m wide with ragged rims (two octaves).
    static double Patches(int salt, Vector3 cm, double size)
    {
        double One(double every, int s)
        {
            double gx = cm.X / (every * 100), gy = cm.Y / (every * 100); int ix = (int)Math.Floor(gx), iy = (int)Math.Floor(gy);
            double fx = Smooth(gx - ix), fy = Smooth(gy - iy);
            return Lerp(Lerp(Hash(ix, iy, s), Hash(ix + 1, iy, s), fx), Lerp(Hash(ix, iy + 1, s), Hash(ix + 1, iy + 1, s), fx), fy);
        }
        return One(size, salt * 7919) * 0.7 + One(size / 2.7, salt * 7919 + 1) * 0.3;
    }

    /// Each vertex's slope (degrees), its normal averaged twice with its neighbours': a laser scan's bumps are no banks.
    static float[] Slopes(List<Vector3> nrm, List<int> idx)
    {
        var v = nrm.ToArray();
        for (int k = 0; k < 2; k++)
        {
            var sum = new Vector3[v.Length]; var by = new int[v.Length];
            for (int t = 0; t + 2 < idx.Count; t += 3)
                for (int e = 0; e < 3; e++)
                {
                    int i = idx[t + e]; sum[i] += v[idx[t + (e + 1) % 3]] + v[idx[t + (e + 2) % 3]]; by[i] += 2;
                }
            for (int i = 0; i < v.Length; i++) if (v[i] + sum[i] / Math.Max(1, by[i]) is var x && x != Vector3.Zero) v[i] = Vector3.Normalize(x);
        }
        return v.Select(x => (float)(Math.Acos(Math.Clamp(Math.Abs(x.Z), 0, 1)) * 180 / Math.PI)).ToArray();
    }

    /// A channel (0 G, 1 B, 2 A) for each texture, so that as little ground as can be has two textures of one channel: the largest
    /// first, each where it clashes least, then moved as long as that helps.
    static int[] Channels(int m, List<int> idx, float[][] share, float[] area, out double[] covers)
    {
        var meet = new double[m, m]; covers = new double[m]; var here = new List<int>(m);
        for (int t = 0; t < area.Length; t++)
        {
            here.Clear();
            for (int k = 0; k < m; k++)
                if (share[idx[t * 3]][k] + share[idx[t * 3 + 1]][k] + share[idx[t * 3 + 2]][k] is var s and > 0) { here.Add(k); covers[k] += area[t] * s / 3; }
            for (int i = 0; i < here.Count; i++) for (int j = i + 1; j < here.Count; j++) { meet[here[i], here[j]] += area[t]; meet[here[j], here[i]] += area[t]; }
        }
        var of = Enumerable.Repeat(-1, m).ToArray(); var big = covers;
        double Clash(int k, int c) { double x = 0; for (int j = 0; j < m; j++) if (j != k && of[j] == c) x += meet[k, j]; return x; }
        int Best(int k) => Enumerable.Range(0, 3).MinBy(c => Clash(k, c));   // level: the first
        var order = Enumerable.Range(0, m).OrderByDescending(k => big[k]).ThenBy(k => k).ToList();
        foreach (int k in order) of[k] = Best(k);
        for (bool moved = true; moved;)
        {
            moved = false;
            foreach (int k in order) if (Best(k) is var c && Clash(k, c) < Clash(k, of[k]) - 1e-6) { of[k] = c; moved = true; }
        }
        return of;
    }

    const int LineRings = 4;

    /// The shares at the places of `line` all its texture's, and less so over the next LineRings triangles. Returns that texture
    /// for each vertex on it (-1: none, or the ground's).
    static int[] Line(List<Vector3> pos, List<int> idx, IReadOnlyDictionary<Vector3, string> line, List<string> names, string ground, float[][] share)
    {
        var of = new int[pos.Count]; var ring = new int[pos.Count]; Array.Fill(ring, LineRings);   // of: its texture, -1 the ground's
        bool any = false; var held = new int[pos.Count]; Array.Fill(held, -1);
        for (int v = 0; v < ring.Length; v++)
            if (line.TryGetValue(pos[v], out var t) && (t == ground ? -1 : names.IndexOf(t)) is var k && (k >= 0 || t == ground)) { of[v] = held[v] = k; ring[v] = 0; any = true; }
        if (!any) return held;
        for (int r = 1; r < LineRings; r++)
            for (int t = 0; t < idx.Count; t += 3)
                for (int e = 0; e < 3; e++)
                    if (ring[idx[t + e]] == r - 1)
                        for (int o = 1; o < 3; o++) if (idx[t + (e + o) % 3] is var v && ring[v] > r) { ring[v] = r; of[v] = of[idx[t + e]]; }
        for (int v = 0; v < ring.Length; v++)
        {
            float own = 1 - ring[v] / (float)LineRings; if (own <= 0) continue;
            for (int k = 0; k < names.Count; k++) share[v][k] = share[v][k] * (1 - own) + (k == of[v] ? own : 0);
        }
        return held;
    }

    /// Where two textures of one channel would meet in a triangle, the ground between them instead, as a margin between two
    /// fields: their shares fall to 0 over the two triangles before it,
    /// but on the road edge's line (held), where only the other gives way. Returns the area (m2) of those triangles.
    static double Margins(List<int> idx, float[][] share, int[] channel, float[] area, int[] held)
    {
        double m2 = 0; int m = channel.Length; var keep = new float[share.Length * 3]; Array.Fill(keep, 1); var stays = held.ToArray();
        for (int t = 0; t < area.Length; t++)
        {
            int[] has = new int[3];
            for (int k = 0; k < m; k++) if (share[idx[t * 3]][k] + share[idx[t * 3 + 1]][k] + share[idx[t * 3 + 2]][k] > 0) has[channel[k]]++;
            if (has.Any(x => x > 1)) m2 += area[t];
            for (int c = 0; c < 3; c++)
            {
                if (has[c] < 2) continue;
                int one = -1; bool two = false;   // the line's textures in this triangle and channel
                for (int e = 0; e < 3; e++) if (held[idx[t * 3 + e]] is var k && k >= 0 && channel[k] == c) { two |= one >= 0 && one != k; one = k; }
                for (int e = 0; e < 3; e++) { int v = idx[t * 3 + e]; keep[v * 3 + c] = 0; if (two && held[v] >= 0 && channel[held[v]] == c) stays[v] = -1; }
            }
        }
        if (m2 == 0) return 0;
        for (int ring = 0; ring < 2; ring++)
        {
            var next = keep.ToArray();
            for (int t = 0; t < idx.Count; t += 3)
                for (int c = 0; c < 3; c++)
                {
                    float least = MathF.Min(keep[idx[t] * 3 + c], MathF.Min(keep[idx[t + 1] * 3 + c], keep[idx[t + 2] * 3 + c])) + 1 / 3f;
                    for (int e = 0; e < 3; e++) if (next[idx[t + e] * 3 + c] > least) next[idx[t + e] * 3 + c] = least;
                }
            keep = next;
        }
        for (int v = 0; v < share.Length; v++) for (int k = 0; k < m; k++) if (stays[v] != k) share[v][k] *= keep[v * 3 + channel[k]];
        return m2;
    }

    /// As few sets of three textures as the triangles' own fit into (-1: that channel is not used there).
    static (List<(int g, int b, int a)> sets, Dictionary<(int, int, int), int> of) Sets((int g, int b, int a)[] triples)
    {
        static int Used((int g, int b, int a) x) => (x.g >= 0 ? 1 : 0) + (x.b >= 0 ? 1 : 0) + (x.a >= 0 ? 1 : 0);
        static bool Fits(int x, int y) => x < 0 || y < 0 || x == y;
        static int Shared(int x, int y) => x >= 0 && x == y ? 1 : 0;
        var sets = new List<(int g, int b, int a)>(); var of = new Dictionary<(int, int, int), int>();
        foreach (var x in triples.GroupBy(x => x).OrderByDescending(g => Used(g.Key)).ThenByDescending(g => g.Count()).ThenBy(g => g.Key).Select(g => g.Key))
        {
            int best = -1, most = -1;
            for (int i = 0; i < sets.Count; i++)
                if (sets[i] is var s && Fits(x.g, s.g) && Fits(x.b, s.b) && Fits(x.a, s.a) && Shared(x.g, s.g) + Shared(x.b, s.b) + Shared(x.a, s.a) is var k && k > most) (best, most) = (i, k);
            if (best < 0) { best = sets.Count; sets.Add(x); }
            else sets[best] = (Math.Max(x.g, sets[best].g), Math.Max(x.b, sets[best].b), Math.Max(x.a, sets[best].a));
            of[x] = best;
        }
        return (sets, of);
    }
}
