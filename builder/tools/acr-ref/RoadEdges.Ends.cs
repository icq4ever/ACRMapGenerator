using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// Where a gravel ditch begins and ends its gravel runs out in a tongue along the road's edge, instead of stopping at its full width
/// on a line square across (the generator fades the ditch's depth there over 6 m, not its lining). Before anything is
/// worn, the lining's triangles are cut along that tongue's ragged outline, and what is beyond it is drawn as the ground
/// around it. So the ditch's outer edge (FindDitches) is the outline, round the tip too, and the road's own strip is kept from
/// covering the tongue (Narrow): it is all ditch gravel a little inside the outline, where the ditch's strip takes over.
/// Only the linings with a section [textured.ditch_<lining>] (gravel; concrete keeps its end), and only ends that meet ground: one
/// at a side road, at another lining or where the mesh ends stays as it is. Only how it is drawn.
internal sealed partial class RoadEdges
{
    /// A lining's sides along the road (Side), and by its chains how long the tongue is at their beginning and end (cm, 0: none)
    /// and how wide the lining is there.
    internal sealed class Ends
    {
        public required RoadEdges Side;
        public readonly List<(float first, float last, float width)> Of = new();
        public float Ragged;
        /// The sides by their two corners, as the lining has them.
        public readonly Dictionary<(Vector3, Vector3), int> At = new();

        /// From the tips of the chain's tongues to a place along it: how far (cm), and each one's length.
        IEnumerable<(float t, float length)> Tips(int chain, float along)
        {
            var (first, last, _) = Of[chain];
            if (first > 0) yield return (along, first);
            if (last > 0) yield return (Side.Length(chain) - along, last);
        }

        /// How far from the road the gravel goes at t from a tip (cm): as wide as the lining `length` from it, and from there on
        /// soon wider than any: a ditch may be wider in its middle than where its tongues were measured.
        static float Wide(float t, float length, float width)
        {
            float x = Math.Clamp(1 - Full * t / length, 0, 1);
            return width * Over * (1 - MathF.Pow(x, Round)) + Widen * MathF.Max(0, t - length);
        }
        /// Over: a little wider than the lining at its full length, so that the two lines meet at an angle. Round: 1 a wedge, more a rounder tongue.
        /// Widen: per cm beyond its length; more, and Refine would miss sides the outline crosses (Beyond is steeper than a distance then).
        const float Over = 1.04f, Round = 1.8f, Widen = 0.5f;
        static readonly float Full = 1 - MathF.Pow(1 - 1 / Over, 1 / Round);

        /// How far (cm) a point is beyond the outline, below 0 in the gravel; near: its nearest side.
        public float Beyond(Vector3 v, (float dist, int seg) near)
        {
            int chain = Side._segs[near.seg].Chain; float along = Side.To(near.seg, XY(v)).along, beyond = -Reach;
            foreach (var (t, length) in Tips(chain, along))
            {
                // ragged but at the very tip, on the road's edge, and where it is the lining's own outer side
                float even = MathF.Min(1, 5 * t / length) * Math.Clamp(2 * (1 - Full * t / length), 0, 1);
                beyond = MathF.Max(beyond, near.dist - Wide(t, length, Of[chain].width) - even * Ragged * RoadEdges.Ragged(v, 2));
            }
            return beyond;
        }

        /// How far out (cm) the road's strip may go at a place of side `seg`, its outer band from `from` to `to`: Inside short of the
        /// outline, but at least a share Least of its own, beyond the road's edge still; towards the tip further again, where there is no more room for the ditch's strip.
        public float Room(int seg, Vector2 p, float from, float to)
        {
            int chain = Side._segs[seg].Chain; float along = Side.To(seg, p).along, room = float.MaxValue;
            foreach (var (t, length) in Tips(chain, along))
                if (t < length) room = MathF.Min(room, MathF.Max(from + Least * (to - from), Wide(t, length, Of[chain].width) - Inside) + Reach * MathF.Max(0, 1 - t / Nose) * MathF.Max(0, 1 - t / Nose));
            return room;
        }
        const float Inside = 45, Least = 0.45f, Nose = 60;

        /// Whether a side is along a tongue.
        public bool Along(Vector3 a, Vector3 b) =>
            At.TryGetValue((a, b), out int i) && Tips(Side._segs[i].Chain, Side._segs[i].From + Vector2.Distance(XY(a), XY(b)) / 2).Any(x => x.t < x.length);
    }

    /// Set while the linings' tongues are cut: their outline in place of a strip's lines (Field).
    Ends? _outline;

    float Length(int chain) => _segs[_chains[chain][^1]] is var s ? s.From + Vector2.Distance(XY(s.A), XY(s.B)) : 0;

    /// The linings with a section [textured.ditch_<lining>], each with its config.
    static IEnumerable<(GroundLooks.Lining lining, Toml cfg)> Ditches(StageBuild.Ir ir, Toml cfg, Visuals.Options opt, Dictionary<string, GroundLooks.Lining> linings)
    {
        if (!ir.FromProducer || !opt.Textured || opt.Dr2 || opt.Ground != "collision" || opt.NativeGround is null) yield break;
        if (Key(cfg, "road_edge") is null && Key(cfg, "road_edge_ground") is null && !Blends(cfg["textured"])) yield break;
        foreach (var l in linings.Values.Distinct().Where(l => l.Section.Idx.Count > 0).OrderBy(l => l.Name))
        {
            var own = Toml.Load(opt.ConfigPath!);
            if (own.Overlay("textured", "textured.ditch_" + l.Name)) yield return (l, own);
        }
    }

    /// Cuts the ditches' ends out of their linings into the terrain, by the lining's name. Before Find and FindDitches, which take them.
    public static Dictionary<string, Ends> RunOut(StageBuild.Ir ir, Toml cfg, Visuals.Options opt, ProcMesh.Section road, ProcMesh.Section terrain,
                                                  Dictionary<string, GroundLooks.Lining> linings, JsonObject report)
    {
        var all = new Dictionary<string, Ends>();
        foreach (var (l, own) in Ditches(ir, cfg, opt, linings))
        {
            if (Cm(own, "ditch_end_m") <= 0) continue;
            var others = linings.Values.Distinct().Where(x => x != l).ToList();
            var (ends, m2, left) = RunOut(l.Section, [road, .. others.Where(x => x.Name == "paint").Select(x => x.Section)], terrain, [.. others.Select(x => x.Section)], own);
            if (ends is not null) all[l.Name] = ends;
            int n = ends?.Of.Sum(x => (x.first > 0 ? 1 : 0) + (x.last > 0 ? 1 : 0)) ?? 0;
            report["ditch_ends_" + l.Name] = new JsonObject { ["tongues"] = n, ["left"] = left, ["ground_m2"] = Math.Round(m2, 1) };
            Console.WriteLine($"visuals: ditch ends: {l.Name}: {n} run out along the road, {m2:0.0} m2 of them now ground; {left} left as they are (no ground beyond)");
        }
        return all;
    }

    /// One lining's: the tongues (null: none), the m2 given to the terrain, and the ends left as they were.
    static (Ends? ends, double m2, int left) RunOut(ProcMesh.Section lining, IEnumerable<ProcMesh.Section> roads, ProcMesh.Section terrain,
                                                    IReadOnlyList<ProcMesh.Section> others, Toml cfg)
    {
        var side = new RoadEdges();
        side._segs.AddRange(Between([lining], roads, [])._segs.Where(s => s.Ground).Select(s => new Seg { A = s.A, B = s.B, Ground = true, Style = 0 }));
        side.Chain(); side.Index();
        var ends = new Ends { Side = side, Ragged = Cm(cfg, "ditch_end_ragged_m") };
        for (int i = 0; i < side._segs.Count; i++) ends.At[(side._segs[i].A, side._segs[i].B)] = i;

        // the lining's sides with the terrain, onwards and back
        Dictionary<Vector3, Vector3> on = new(), back = new();
        foreach (var s in Between([lining], [terrain], [])._segs.Where(s => s.Ground)) { on[s.A] = s.B; back[s.B] = s.A; }
        // how wide the lining is, by each tongue
        var wide = new float[side._chains.Count, 2]; var most = new float[side._chains.Count]; int left = 0;
        for (int c = 0; c < most.Length; c++) most[c] = MathF.Min(Cm(cfg, "ditch_end_m"), (float)cfg.Num("textured", "ditch_end_share") * side.Length(c));
        foreach (var p in lining.Idx.Distinct().Select(i => lining.Pos[(int)i]))
            if (side.Nearest(p) is { seg: >= 0 } near)
            {
                int c = side._segs[near.seg].Chain; float along = side.To(near.seg, XY(p)).along;
                if (along <= most[c]) wide[c, 0] = MathF.Max(wide[c, 0], near.dist);
                if (side.Length(c) - along <= most[c]) wide[c, 1] = MathF.Max(wide[c, 1], near.dist);
            }
        for (int c = 0; c < most.Length; c++)
        {
            bool first = side.Free(c, true, back), last = side.Free(c, false, on);
            if (side._segs[side._chains[c][0]].A == side._segs[side._chains[c][^1]].B) first = last = false;   // all round
            else left += (first ? 0 : 1) + (last ? 0 : 1);
            ends.Of.Add((first ? most[c] : 0, last ? most[c] : 0, MathF.Max(wide[c, 0], wide[c, 1])));
        }
        if (ends.Of.All(x => x.first <= 0 && x.last <= 0)) return (null, 0, left);

        // the ground's triangles at the lining, for the corners the outline makes on the lining's outer side
        var own = lining.Idx.Select(i => lining.Pos[(int)i]).ToHashSet();
        var around = new List<(ProcMesh.Section from, ProcMesh.Section s, List<uint> rest)>();
        foreach (var s in others.Prepend(terrain))
        {
            var close = new bool[s.Pos.Count];
            Parallel.For(0, close.Length, i => close[i] = own.Contains(s.Pos[i]));
            var part = new ProcMesh.Section(); part.Pos.AddRange(s.Pos); part.Nrm.AddRange(s.Nrm); part.Uv.AddRange(s.Uv);
            var rest = new List<uint>(s.Idx.Count);
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
                (close[(int)s.Idx[t]] || close[(int)s.Idx[t + 1]] || close[(int)s.Idx[t + 2]] ? part.Idx : rest).AddRange([s.Idx[t], s.Idx[t + 1], s.Idx[t + 2]]);
            if (part.Idx.Count == 0) continue;
            Compact(part); around.Add((s, part, rest));
        }
        // the sides of the lining no triangle of the road or the ground meets: before, and then new ones
        RoadEdges Without()
        {
            var e = new RoadEdges();
            e._segs.AddRange(Between([lining], [.. roads, terrain, .. others], [])._segs.Where(s => !s.Ground));
            e.Index();
            return e;
        }
        var before = Without();
        side._outline = ends;
        var drawn = new Dictionary<(int, int, int), Drawn>();
        List<List<Band>> bands = [[new Band("", null, null, 0, 1e6f, 0, 0, 1, MathF.Max(5, Cm(cfg, "road_edge_detail_m")))]];
        side.CutAll([], [(lining, 0)], bands, drawn, (_, _) => 0, [.. around.Select(x => x.s)], cfg);
        double m2 = 0;
        if (drawn.TryGetValue((0, 0, 0), out var given))
        {
            // as the terrain's own vertices have them
            for (int i = 0; i < given.S.Pos.Count; i++) given.S.Uv[i] = new(given.S.Pos[i].X / 400, given.S.Pos[i].Y / 400);
            for (int t = 0; t + 2 < given.S.Idx.Count; t += 3)
                m2 += Vector3.Cross(given.S.Pos[(int)given.S.Idx[t + 1]] - given.S.Pos[(int)given.S.Idx[t]], given.S.Pos[(int)given.S.Idx[t + 2]] - given.S.Pos[(int)given.S.Idx[t]]).Length() / 2e4;
            Append(terrain, given.S);
        }
        foreach (var (from, s, rest) in around)
        {
            // the terrain has the tongues' ground after its own triangles by now
            var tongues = from == terrain && given is not null ? from.Idx.Skip(from.Idx.Count - given.S.Idx.Count).ToList() : [];
            from.Idx.Clear(); from.Idx.AddRange(rest); from.Idx.AddRange(tongues);
            Append(from, s);
            Compact(from);
        }
        double without = Without()._segs.Where(s => before.Nearest((s.A + s.B) / 2).dist > 1).Sum(s => Vector2.Distance(XY(s.A), XY(s.B)));
        if (without > 5) Console.WriteLine($"WARN visuals: ditch ends: {without / 100:0.0} m of the gravel's new outline meets no ground: hard lines there");
        return (ends, m2, left);
    }

    static void Append(ProcMesh.Section to, ProcMesh.Section s)
    {
        uint n = (uint)to.Pos.Count;
        to.Pos.AddRange(s.Pos); to.Nrm.AddRange(s.Nrm); to.Uv.AddRange(s.Uv);
        foreach (uint i in s.Idx) to.Idx.Add(i + n);
    }

    /// Whether a chain's end (first: its beginning) is the ditch's: the ground goes on round it there, across the ditch. Not where the
    /// road itself turned away across it (a side road), nor where the ground comes in between the two.
    bool Free(int chain, bool first, Dictionary<Vector3, Vector3> next)
    {
        var segs = _chains[chain].Select(i => _segs[i]).ToList(); float all = Length(chain);
        Vector3 tip = first ? segs[0].A : segs[^1].B;
        if (!next.ContainsKey(tip)) return false;
        Vector2 At(float t)   // a place t from the tip
        {
            float along = first ? t : all - t; var s = segs.FindLast(x => x.From <= along) ?? segs[0]; float len = Vector2.Distance(XY(s.A), XY(s.B));
            return Vector2.Lerp(XY(s.A), XY(s.B), len > 0 ? Math.Clamp((along - s.From) / len, 0, 1) : 0);
        }
        float step = MathF.Min(100, all / 4);
        var on = Vector2.Normalize(At(step) - At(2 * step));
        if (Vector2.Dot(Vector2.Normalize(At(0) - At(step / 2)), on) < 0.7f) return false;
        var q = tip;
        for (int k = 0; k < 20 && Vector2.Distance(XY(q), XY(tip)) < 50 && next.TryGetValue(q, out var n); k++) q = n;
        return MathF.Abs(Vector2.Dot(Vector2.Normalize(XY(q) - XY(tip)), on)) < 0.7f;
    }

    /// Notes which of a road's edges have a tongue along them (Narrow).
    void MeetTongues(Ends ends)
    {
        foreach (var s in _segs) if (ends.Along(s.B, s.A)) (s.Beside, s.Side) = (ends, ends.At[(s.B, s.A)]);
    }

    /// Along a tongue the road is worn into the ditch's gravel up to the very tip, where the ground beyond has a corner too.
    void BesideTongues(IReadOnlyList<Ground> grounds)
    {
        var sides = _segs.Where(s => s.Beside is not null).ToDictionary(s => (s.B, s.A));
        if (sides.Count > 0)
            for (int i = 0; i < grounds.Count; i++)
                if (!_not.Contains(grounds[i].Name)) foreach (var side in Edges(grounds[i].Section)) if (sides.TryGetValue(side, out var s)) s.Look = i;
    }

    /// How much closer (below 1) than elsewhere the outer line of a road's strip is at a point, for the tongue beside it.
    /// from, to: the lines of its outer band.
    float Narrow((float dist, int seg) near, Vector3 v, float from, float to)
    {
        if (near.seg < 0 || _segs[near.seg] is not { Beside: { } ends } s) return 1;
        return Math.Clamp((ends.Room(s.Side, XY(v), from, to) - from) / (to - from), 0.05f, 1);
    }
}
