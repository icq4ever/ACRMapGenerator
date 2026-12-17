using System.Numerics;

namespace AcrRef;

/// The ragged borders of a gravel road's and a gravel ditch's strip (RoadEdges.cs): where they run (Field), the triangles they cross
/// in small for it (Refine), and those put together again along them (Join), so the mesh has no more corners than the lines.
internal sealed partial class RoadEdges
{
    /// A section to cut: which of the grounds it is (null: a road), and per vertex its nearest edge and its Field.
    sealed class Part(ProcMesh.Section s, int? ground)
    {
        public readonly ProcMesh.Section S = s;
        public readonly int? Ground = ground;
        public readonly List<(float dist, int seg)> Near = new();
        public readonly List<float> D = new();
        /// How much steeper than the distance D is there (Narrow).
        public readonly List<float> Steep = new();
        /// Never cut, only given the corners on its sides that its neighbours' cuts make.
        public bool Left;
        /// The vertices made on its sides by the cuts.
        public readonly Dictionary<(int, int, float), uint> Added = new();
        /// Its triangles as they were, and which of them each is a part of now (Refine).
        public readonly uint[] Whole = [.. s.Idx];
        public readonly List<int> Of = [.. Enumerable.Range(0, s.Idx.Count / 3)];
        /// What those parts were cut into, by the triangle as it was: a ring of vertices, and which strip takes it (null: the section keeps it).
        public readonly List<((int style, int band, int look)? to, int[] ring)>?[] Rings = new List<((int, int, int)?, int[])>?[s.Idx.Count / 3];
    }

    void CutAll(IReadOnlyList<(string style, Toml cfg, ProcMesh.Section s)> roads, IReadOnlyList<(ProcMesh.Section s, int look)> grounds,
                List<List<Band>> bands, Dictionary<(int, int, int), Drawn> drawn, Func<int, int, int> lookOf,
                IReadOnlyList<ProcMesh.Section>? around = null, Toml? cfg = null)
    {
        var parts = roads.Select(r => new Part(r.s, null)).Concat(grounds.Select(g => new Part(g.s, g.look)))
                         .Concat((around ?? []).Select(s => new Part(s, 0) { Left = true })).ToList();
        IReadOnlyList<Toml> cfgs = cfg is null ? [.. roads.Select(r => r.cfg)] : [cfg];
        foreach (var p in parts) Measure(p, bands);
        Pieces? pieces = bands.Any(b => b.Any(x => x.Ragged > 0)) ? new() : null;
        if (pieces is not null) Refine(parts, bands);
        foreach (var p in parts) CutSection(p, cfgs, bands, drawn, lookOf, pieces);
        if (pieces is not null) Join(parts, cfgs, bands, drawn, pieces);
    }

    /// The nearest edge and Field of the section's vertices that have none yet.
    void Measure(Part p, List<List<Band>> bands)
    {
        int from = p.D.Count;
        var found = new ((float dist, int seg) near, float d, float steep)[p.S.Pos.Count - from];
        Parallel.For(0, found.Length, i =>
        {
            var v = p.S.Pos[from + i]; var near = Nearest(v);
            float d = Field(v, near, p.Ground is null, bands, out float steep);
            if (near.seg >= 0 && _segs[near.seg].Style is >= 0 and var style && bands[style][0] is { Ragged: > 0 } b)
                d = MathF.Abs(d - b.Lo) < RaggedSnap ? b.Lo : MathF.Abs(d - b.Hi) < RaggedSnap ? b.Hi : d;
            found[i] = (near, d, steep);
        });
        foreach (var (near, d, steep) in found) { p.Near.Add(near); p.D.Add(d); p.Steep.Add(steep); }
    }

    /// A point's signed distance from its edge (cm, the road's side below 0), less what a ragged strip's lines are off there:
    /// the strip is where this is from Lo to Hi. The same for a point of two sections, as it goes by the place alone.
    float Field(Vector3 v, (float dist, int seg) near, bool road, List<List<Band>> bands, out float steep)
    {
        float d = road ? -near.dist : near.dist; steep = 1;
        if (near.seg < 0 || _segs[near.seg].Style is not (>= 0 and var style)) return d;
        if (_outline is not null) return _outline.Beyond(v, near);
        var (from, to) = (bands[style][^1].Lo, bands[style][^1].Hi);
        if (Narrow(near, v, from, to) is < 1 and var less && d > from) { d = from + (d - from) / less; steep = 1 / less; }
        if (bands[style][0].Ragged is not (> 0 and var ragged)) return d;
        float f = Math.Clamp((d - bands[style][0].Lo) / (bands[style][^1].Hi - bands[style][0].Lo), 0, 1);
        return d - ragged * ((1 - f) * Ragged(v, 0) + f * Ragged(v, 1));
    }

    /// Uneven by the place, about -1 to 1: teeth of 10 to 30 cm, bays of half a metre and a slow wander.
    static float Ragged(Vector3 p, int line) =>
        0.5f * Noise(p.X / 28, p.Y / 28, line * 3) + 0.3f * Noise(p.X / 70, p.Y / 70, line * 3 + 1) + 0.3f * Noise(p.X / 250, p.Y / 250, line * 3 + 2);

    static float Noise(float x, float y, int seed)
    {
        int i = (int)MathF.Floor(x), j = (int)MathF.Floor(y); float u = x - i, v = y - j;
        u = u * u * (3 - 2 * u); v = v * v * (3 - 2 * v);
        float Row(int k) => Random(i, k, seed) * (1 - u) + Random(i + 1, k, seed) * u;
        return Row(j) * (1 - v) + Row(j + 1) * v;
    }

    static bool Before(Vector3 a, Vector3 b) => a.X != b.X ? a.X < b.X : a.Y != b.Y ? a.Y < b.Y : a.Z < b.Z;

    /// For the ragged lines to be found on (Join puts back together what they do not cross):
    /// halves the sides such a line may cross until they are at most its Detail long, and the triangles at them. A side is judged
    /// by its two ends alone, so the triangles on both sides of it, of any two sections, are cut alike. One with a triangle of these
    /// sections on one side only (a concrete ditch beyond it, a look's line) is left as it is, and then the triangle's sides under
    /// three quarters of it too, or it would be halved for ever beside it.
    void Refine(List<Part> parts, List<List<Band>> bands)
    {
        static (Vector3, Vector3) Side(Vector3 a, Vector3 b) => Before(a, b) ? (a, b) : (b, a);
        var shared = new Dictionary<(Vector3, Vector3), int>();
        var todo = new List<int>[parts.Count];
        for (int i = 0; i < parts.Count; i++)
        {
            var (p, s) = (parts[i], parts[i].S); todo[i] = new();
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2];
                if (p.Near[a].seg < 0 && p.Near[b].seg < 0 && p.Near[c].seg < 0) continue;
                todo[i].Add(t);
                foreach (var side in new[] { Side(s.Pos[a], s.Pos[b]), Side(s.Pos[b], s.Pos[c]), Side(s.Pos[c], s.Pos[a]) })
                    shared[side] = shared.GetValueOrDefault(side) + 1;
            }
        }
        int StyleOf(Part p, int v) => p.Near[v].seg is >= 0 and var seg ? _segs[seg].Style : -1;
        bool Crossed(Part p, int a, int b)
        {
            int style = StyleOf(p, a);
            if (style < 0 || style != StyleOf(p, b) || bands[style][0] is not { Ragged: > 0 } of) return false;
            float length = Vector3.Distance(p.S.Pos[a], p.S.Pos[b]);
            if (length <= of.Detail) return false;
            // the ends' distances to the line together no more than the side is long (and a fifth, for the line's teeth)
            float To(float line) => MathF.Abs(p.D[a] - line) + MathF.Abs(p.D[b] - line);
            return MathF.Min(To(of.Lo), To(of.Hi)) < 1.2f * length * MathF.Max(p.Steep[a], p.Steep[b]);
        }
        bool any = true;
        for (int pass = 0; any && pass < 10; pass++)
        {
            any = false;
            // a triangle none of whose sides is crossed is never halved
            for (int i = 0; i < parts.Count; i++)
            {
                var (p, idx) = (parts[i], parts[i].S.Idx);
                todo[i].RemoveAll(t => !Crossed(p, (int)idx[t], (int)idx[t + 1]) && !Crossed(p, (int)idx[t + 1], (int)idx[t + 2]) && !Crossed(p, (int)idx[t + 2], (int)idx[t]));
            }
            for (bool more = true; more;)
            {
                more = false;
                for (int i = 0; i < parts.Count; i++)
                    foreach (int t in todo[i])
                    {
                        Vector3 a = parts[i].S.Pos[(int)parts[i].S.Idx[t]], b = parts[i].S.Pos[(int)parts[i].S.Idx[t + 1]], c = parts[i].S.Pos[(int)parts[i].S.Idx[t + 2]];
                        (Vector3, Vector3)[] sides = [Side(a, b), Side(b, c), Side(c, a)];
                        float whole = sides.Max(x => shared[x] != 2 ? Vector3.Distance(x.Item1, x.Item2) : 0);
                        if (whole == 0) continue;
                        foreach (var x in sides) if (shared[x] == 2 && Vector3.Distance(x.Item1, x.Item2) < 0.75f * whole) { shared[x] = 1; more = true; }
                    }
            }
            for (int i = 0; i < parts.Count; i++)
            {
                var (p, s) = (parts[i], parts[i].S); var next = new List<int>(); var middle = new Dictionary<(int, int), int>();
                int Half(int a, int b)   // the vertex halfway, -1: not to be halved
                {
                    var key = (Math.Min(a, b), Math.Max(a, b));
                    if (middle.TryGetValue(key, out int m)) return m;
                    if (!Crossed(p, a, b) || shared.GetValueOrDefault(Side(s.Pos[a], s.Pos[b])) != 2)
                        return middle[key] = -1;
                    m = s.Pos.Count;
                    var at = (s.Pos[a] + s.Pos[b]) / 2;
                    Insert(s, a, b, 0.5f, at, Unit(s.Nrm[a] + s.Nrm[b]));
                    shared[Side(s.Pos[a], at)] = shared[Side(at, s.Pos[b])] = 2;
                    return middle[key] = m;
                }
                foreach (int t in todo[i])
                {
                    int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2], ab = Half(a, b), bc = Half(b, c), ca = Half(c, a);
                    if (ab < 0 && bc < 0 && ca < 0) continue;
                    bool first = true;
                    void Add(int x, int y, int z)
                    {
                        int to = first ? t : s.Idx.Count;
                        if (first) (s.Idx[t], s.Idx[t + 1], s.Idx[t + 2]) = ((uint)x, (uint)y, (uint)z);
                        else { s.Idx.AddRange([(uint)x, (uint)y, (uint)z]); p.Of.Add(p.Of[t / 3]); }
                        first = false; next.Add(to);
                        foreach (var (q, r) in new[] { (x, y), (y, z), (z, x) }) shared.TryAdd(Side(s.Pos[q], s.Pos[r]), 2);   // the new ones, inside
                    }
                    if (ab >= 0 && bc >= 0 && ca >= 0) { Add(a, ab, ca); Add(ab, b, bc); Add(ca, bc, c); Add(ab, bc, ca); continue; }
                    // turned so that the side left whole, or the only one halved, is the last (z, x)
                    for (int k = 0; k < 2 && !(ab >= 0 && bc >= 0 || ab < 0 && bc < 0); k++) (a, b, c, ab, bc, ca) = (b, c, a, bc, ca, ab);
                    if (ab < 0) { Add(a, b, ca); Add(ca, b, c); continue; }
                    Add(ab, b, bc);
                    if (Vector3.DistanceSquared(s.Pos[a], s.Pos[bc]) < Vector3.DistanceSquared(s.Pos[ab], s.Pos[c])) { Add(a, ab, bc); Add(a, bc, c); }
                    else { Add(a, ab, c); Add(ab, bc, c); }
                }
                Measure(p, bands);
                any |= next.Count > 0;
                todo[i] = next;
            }
        }
    }

    /// What the small triangles were cut into (Part.Rings). On: where the lines cross a side, from its end that is Before the other.
    sealed class Pieces
    {
        public readonly Dictionary<(Vector3, Vector3), SortedDictionary<float, (Vector3 p, float d)>> On = new();

        public void Add(Part p, int triangle, (int, int, int)? to, int[] ring)
        {
            if (ring.Length < 3) return;
            (p.Rings[p.Of[triangle]] ??= new(1)).Add((to, ring));
        }

        public void Add(Part p, int triangle, (int, int, int)? to, List<Corner> ring)
        {
            foreach (var c in ring.Where(c => c.I != c.J))
            {
                var side = (p.S.Pos[c.I], p.S.Pos[c.J]);
                (On.TryGetValue(side, out var l) ? l : On[side] = new())[c.S] = (c.P, c.D);
            }
            Add(p, triangle, to, ring.Select(c => At(p, c)).ToArray());
        }

        public static int At(Part p, Corner c)
        {
            int v = (int)Vertex(p.S, c, p.Added);
            if (v == p.D.Count) p.D.Add(c.D);
            return v;
        }
    }

    /// Each triangle of the sections whole again but for the lines in it: its pieces of a strip, or of none, as one area, without the
    /// corners Refine made, those of the lines that are nearly straight, and those on its own sides that no line needs, on
    /// either side of them.
    void Join(List<Part> parts, IReadOnlyList<Toml> cfgs, List<List<Band>> bands,
              Dictionary<(int, int, int), Drawn> drawn, Pieces pieces)
    {
        bool Cut(Part p, int a, int b) => pieces.On.ContainsKey(Before(p.S.Pos[a], p.S.Pos[b]) ? (p.S.Pos[a], p.S.Pos[b]) : (p.S.Pos[b], p.S.Pos[a]));
        var needed = new HashSet<Vector3>();
        var all = new List<(Part p, int t, Dictionary<(int, int), (int, int, int)?> sides)>();
        foreach (var p in parts)
        {
            for (int t = 0; t * 3 < p.Whole.Length; t++)
            {
                var sides = new Dictionary<(int, int), (int, int, int)?>();
                var own = p.Rings[t]!;
                if (own is [(null, { Length: 3 } r)] && !Cut(p, r[0], r[1]) && !Cut(p, r[1], r[2]) && !Cut(p, r[2], r[0])) { all.Add((p, t, sides)); continue; }   // no line near it
                foreach (var (to, ring) in own)
                    for (int k = 0; k < ring.Length; k++)
                    {
                        int from = ring[k], end = ring[(k + 1) % ring.Length];
                        Vector3 a = p.S.Pos[from], b = p.S.Pos[end]; bool turn = !Before(a, b);
                        if (pieces.On.TryGetValue(turn ? (b, a) : (a, b), out var on))
                        {
                            int i = turn ? end : from, j = turn ? from : end;
                            foreach (var (f, (at, d)) in turn ? on.Reverse() : on)
                            {
                                int v = Pieces.At(p, new Corner(i, j, f, at, Unit(Vector3.Lerp(p.S.Nrm[i], p.S.Nrm[j], f)), d));
                                One(from, v); from = v;
                            }
                        }
                        One(from, end);
                        void One(int x, int y)
                        {
                            if (sides.TryGetValue((y, x), out var other) && other == to) sides.Remove((y, x));
                            else sides[(x, y)] = to;
                        }
                    }
                // a corner on the triangle's own sides where two areas meet
                var into = new Dictionary<int, (int, int, int)?>();
                foreach (var ((x, y), to) in sides) if (!sides.ContainsKey((y, x))) into[y] = to;
                foreach (var ((x, y), to) in sides)
                    if (into.TryGetValue(x, out var before) && (before != to || sides.ContainsKey((y, x)))) needed.Add(p.S.Pos[x]);
                all.Add((p, t, sides));
            }
        }
        // each triangle by itself, then drawn in their order
        var cuts = new (int seg, List<((int, int, int)? to, List<(int, int, int)> triangles)> areas)[all.Count];
        Parallel.For(0, all.Count, i => cuts[i] = Areas(all[i].p, all[i].t, all[i].sides));
        var keep = parts.ToDictionary(p => p, _ => new List<uint>());
        foreach (var ((p, _, _), (seg, areas)) in all.Zip(cuts))
        {
            foreach (var (area, triangles) in areas)
                foreach (var (a, b, c) in triangles)
                    if (area is not { } to) keep[p].AddRange([(uint)a, (uint)b, (uint)c]);
                    else Draw(drawn[to], cfgs[to.Item1], bands[to.Item1], to.Item2, seg, [Of(a), Of(b), Of(c)]);
            Corner Of(int v) => new(v, v, 0, p.S.Pos[v], Unit(p.S.Nrm[v]), p.D[v]);
        }
        foreach (var (p, idx) in keep) { p.S.Idx.Clear(); p.S.Idx.AddRange(idx); Compact(p.S); }

        (int, List<((int, int, int)?, List<(int, int, int)>)>) Areas(Part p, int t, Dictionary<(int, int), (int, int, int)?> sides)
        {
            int[] own = [(int)p.Whole[t * 3], (int)p.Whole[t * 3 + 1], (int)p.Whole[t * 3 + 2]];
            if (sides.Count == 0) return (-1, [(null, [(own[0], own[1], own[2])])]);
            var pos = p.S.Pos;
            // the corners that can go: the triangle's sides' that no line needs, and a line's that is within 1.5 cm of its neighbours'
            var gone = new HashSet<int>(); var beside = new Dictionary<int, List<int>>(); var rim = new HashSet<int>();
            foreach (var (x, y) in sides.Keys)
                if (sides.ContainsKey((y, x))) (beside.TryGetValue(x, out var l) ? l : beside[x] = new()).Add(y);
                else { rim.Add(x); rim.Add(y); }
            foreach (int v in rim) if (!own.Contains(v) && !needed.Contains(pos[v])) gone.Add(v);
            if (beside.Count == 0 && rim.All(v => own.Contains(v) || gone.Contains(v)) && sides.Values.First() is null) return (-1, [(null, [(own[0], own[1], own[2])])]);
            var plain = gone.ToHashSet();
            var passed = new Dictionary<(int, int), List<int>>();
            foreach (int v in beside.Keys.Order().ToList())
            {
                if (rim.Contains(v) || beside[v] is not { Count: 2 } two || beside[two[0]].Contains(two[1])) continue;
                int x = two[0], y = two[1];
                List<int> over = [v, .. passed.GetValueOrDefault(Pair(x, v), []), .. passed.GetValueOrDefault(Pair(v, y), [])];
                if (over.Any(o => Off(pos[o], pos[x], pos[y]) > Flat)) continue;
                gone.Add(v); passed[Pair(x, y)] = over;
                beside[x].Remove(v); beside[x].Add(y); beside[y].Remove(v); beside[y].Add(x); beside.Remove(v);
            }
            // the plane the triangle is seen best from, its corners counter-clockwise there
            var n = Vector3.Cross(pos[own[1]] - pos[own[0]], pos[own[2]] - pos[own[0]]); var m = Vector3.Abs(n);
            Vector2 Flat2(int v) { var q = pos[v]; return m.Z >= m.X && m.Z >= m.Y ? new(n.Z < 0 ? -q.X : q.X, q.Y) : m.X >= m.Y ? new(n.X < 0 ? -q.Y : q.Y, q.Z) : new(n.Y < 0 ? -q.Z : q.Z, q.X); }
            int seg = Nearest((pos[own[0]] + pos[own[1]] + pos[own[2]]) / 3).seg;
            var areas = sides.GroupBy(x => x.Value, x => x.Key).ToList();
            var cut = areas.Select(a => RingCut.Triangles(a, gone, Flat2)).ToList();
            if (cut.Any(c => !c.good)) cut = areas.Select(a => RingCut.Triangles(a, plain, Flat2)).ToList();   // a line that crossed another without a corner
            if (cut.Any(c => !c.good))   // a few in a stage, where a line touches itself: the small pieces as they are
                cut = areas.Select(a => (p.Rings[t]!.Where(x => x.to == a.Key).SelectMany(x => Enumerable.Range(1, x.ring.Length - 2).Select(k => (x.ring[0], x.ring[k], x.ring[k + 1]))).ToList(), true)).ToList();
            return (seg, areas.Zip(cut, (a, c) => (a.Key, c.triangles)).ToList());
        }

        static (int, int) Pair(int x, int y) => (Math.Min(x, y), Math.Max(x, y));
        static float Off(Vector3 p, Vector3 a, Vector3 b)
        {
            var d = b - a; float len2 = d.LengthSquared();
            return Vector3.Distance(p, a + d * (len2 > 0 ? Math.Clamp(Vector3.Dot(p - a, d) / len2, 0, 1) : 0));
        }
    }

    /// A line's corner this near (cm) to the line without it is left out.
    const float Flat = 1.5f;
}
