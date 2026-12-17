using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension, IR stages: the road's edge drawn as the game's own stages draw it, worn from the road into the grass,
/// instead of one triangle's material ending and the next one's beginning on a straight line.
/// The game's road meshes have a strip of 2 m between the road and the terrain (SM_MonteCarloS2SisteronTrack0001_Road_0):
/// UV0 U runs 0 (road side) to 1 (outer side), V along the road; UV1.. and the vertex colour are the road's. The
/// "SideInner" materials there (IsTrim, UseTrimMasks) read a mask by that UV0: the first texture (the asphalt) ends at
/// about U 0.2 on an uneven line, and the second is there alone from about 0.4.
/// Here the triangles from road_edge_inset_m inside the road's edge to road_edge_width_m further out are taken from their
/// sections, cut along lines beside the edge, and drawn in sections of their own. Nothing is laid over the ground: it is the
/// same surface cut elsewhere. Two bands, each with the mask's uneven line in it (a look has either or both):
///   road_edge = "<material>": the game's own edge material, asphalt into loose stones, the line on the road's edge, so the
///     road keeps its width ("road:edge_<style>");
///   road_edge_ground = "<texture>": that texture (the stones, or a gravel road's own gravel; road_edge_ground_tint,
///     road_edge_ground_tile_m) into the ground beside it, the line road_edge_rim_m out from the edge (0: on it), in a copy of
///     the game's edge material with the two textures changed (Dr2Materials.EdgeMic; "road:verge_<style>_<ground>"). Only
///     with the native ground: each of its textures gets a strip of its own, worn into that same texture, so the strip
///     ends in what lies beside it. The strip is narrow: the material draws from above and would smear on a bank.
/// A gravel road is not worn into anything first: with road_edge_blend = true instead of the two, one band thins the road's own
/// material out into the ground beside it, in a copy of the game's gravel roadside made a child of that material
/// (Dr2Materials.EdgeRoadMic, the same "road:verge_<style>_<ground>"): all road on its inner line (UV0 U 0), all ground on its
/// outer one. What that shader does (read from the cooked one): the share of ground is by U and the height (_L, blue) of the
/// GROUND's texture, not the gravel's, and it does not read UV3. road_edge_blend_mix is its ExternalBlendingParams (r, g, b, a):
///   share = sat(2 t - 0.5), t = sat((h - 0.5) b + 0.5) a - 1 + 2 sat((U - 0.5) g + 0.5) r
/// With a = 1 the height only holds the ground back: none of it under U 0.125, nothing else from 0.875 on, whatever the
/// texture. The game's own 3 lets a high one (T_Uncut_Grass) cover the road from U 0 on: grass at full along the inner line.
/// Its gravel is the road's, but not by itself the same look: how coarse it is goes by UV1 U there, and on the road, up to 4.4 m
/// from the driven line, by UV2 U instead (RoadHeight_UseTrajectoryUV, off in the roadside). The strip's UV1 U is what the road goes by (AsRoad).
/// The sections' own borders are ragged besides, so that no material, whatever it draws, shows a ruler's line: where a strip is cut
/// out of a gravel road, a gravel ditch and the ground, its lines go up to road_edge_ragged_m either way by a noise of the
/// place (RoadEdges.Ragged.cs). Asphalt's strip (road_edge) is the game's own material, whose mask is on its own lines: cut straight.
/// Where a stage's road has such an edge, the codes of road_edge_open_codes (the verge, an earth ditch) are drawn as the
/// ground around them instead of as a band of their own (OpenGround): grass begins beside the stones.
/// A gravel ditch's outer edge is worn into the bank the same way (FindDitches), after the road's: the lining in the road's
/// place, its gravel into the ground's texture in the game's edge material, by the keys of [textured.ditch_<lining>]. Where the
/// ditch begins and ends its gravel runs out along the road first (RoadEdges.Ends.cs).
/// The lines wander along the road besides the mask's own unevenness (road_edge_wear_m, road_edge_wander_m).
/// The edge is where a road triangle (or a painted line's) meets ground, side roads' too. It gets no strip beside the linings of
/// road_edge_not_over (a concrete ditch), on the triangles where the road's look changes (RoadLooks' line), nor beside a look without
/// either key. Only how it is drawn: the car drives on each triangle's own surface code. Without the keys nothing changes.
internal sealed partial class RoadEdges
{
    /// How far (cm) from an edge a vertex's distance is looked for; further is all the same to the strip.
    const float Reach = 600;
    /// A vertex this near (cm) to a cut is on it: no slivers.
    const float Snap = 1, RaggedSnap = 3;

    /// An edge segment from A to B, the ground beside it taking a strip or not; its place in its chain, how far along (cm);
    /// the ditch whose tongue lies along it and which of that one's sides it is (RoadEdges.Ends.cs).
    sealed class Seg { public Vector3 A, B; public bool Ground; public int Style = -1, Look = -1; public int Chain = -1, At; public float From; public Ends? Beside; public int Side; }

    readonly List<Seg> _segs = new();
    readonly List<List<int>> _chains = new();
    readonly Dictionary<(int, int), List<int>> _cells = new();
    HashSet<string> _not = [];
    /// A ditch's outer edges, its tongues' outline among them.
    bool _tongues;

    /// A section of the ground and what it is drawn in (null: not a tiling texture known here).
    internal sealed record Ground(string Name, ProcMesh.Section Section, string? Texture, double TileM);
    /// Road: the road's own material instead of a texture, the ground's gain in it and how the two mix (ExternalBlendingParams).
    internal sealed record Stones(string Texture, double TileM, float[]? Tint, string? Road = null, double Gain = 1, float[]? Blend = null);
    /// The material of stones worn into a ground, by the strip's name; null: there is none.
    internal delegate string? Mic(string name, Stones stones, Ground ground);

    static string? Key(Toml cfg, string key) => cfg["textured"].TryGetValue(key, out var v) && v is string { Length: > 0 } s ? s : null;
    static bool Blends(IReadOnlyDictionary<string, object> keys) => keys.TryGetValue("road_edge_blend", out var v) && v is true;
    static float Cm(Toml cfg, string key) => (float)cfg.Num("textured", key) * 100;

    /// The road's edges, before the road is split by look. Null without a road_edge in any look (or for DR2 stages).
    public static RoadEdges? Find(StageBuild.Ir ir, Toml cfg, Visuals.Options opt, ProcMesh.Section road, ProcMesh.Section terrain,
                                  Dictionary<string, GroundLooks.Lining> linings, Dictionary<string, Ends> ends)
    {
        if (!ir.FromProducer || !opt.Textured || opt.Dr2 || opt.Ground != "collision") return null;
        if (!cfg.Sections().Any(s => s.StartsWith("textured") && (cfg[s].ContainsKey("road_edge") || cfg[s].ContainsKey("road_edge_ground") || Blends(cfg[s])))) return null;
        var not = Names(cfg, "road_edge_not_over");
        var looks = linings.Values.Distinct().ToList();
        // a painted line's triangles are road
        var e = Between(looks.Where(l => l.Name == "paint").Select(l => l.Section).Prepend(road),
                        looks.Where(l => !not.Contains(l.Name)).Select(l => l.Section).Prepend(terrain), not);
        foreach (var x in ends.Values) e.MeetTongues(x);
        return e;
    }

    /// The linings with a section [textured.ditch_<lining>], each with its config and its edges with the ground; none without
    /// the native ground, or beside a road whose own edge is not worn.
    public static List<(GroundLooks.Lining lining, Toml cfg, RoadEdges edges)> FindDitches(StageBuild.Ir ir, Toml cfg, Visuals.Options opt,
        ProcMesh.Section terrain, Dictionary<string, GroundLooks.Lining> linings, Dictionary<string, Ends> ends)
    {
        var not = Names(cfg, "road_edge_not_over");
        var found = new List<(GroundLooks.Lining, Toml, RoadEdges)>();
        foreach (var (l, own) in Ditches(ir, cfg, opt, linings))
        {
            HashSet<string> beside = [.. not, .. linings.Values.Select(x => x.Name)];   // the ground itself only, not another lining
            found.Add((l, own, Between([l.Section], [terrain], beside, ends.GetValueOrDefault(l.Name))));
        }
        return found;
    }

    /// The edges the triangles of `inner` have on their outside, and which of them `outer` meets. tongues: without the road's
    /// side of them, so that nothing but their outline is near there.
    static RoadEdges Between(IEnumerable<ProcMesh.Section> inner, IEnumerable<ProcMesh.Section> outer, HashSet<string> not, Ends? tongues = null)
    {
        var e = new RoadEdges { _not = not, _tongues = tongues is not null };
        // the edges one inner triangle has and no other, in its direction
        var open = new Dictionary<(Vector3, Vector3), bool>();
        foreach (var s in inner)
            foreach (var (a, b) in Edges(s)) { if (!open.Remove((b, a))) open[(a, b)] = false; }
        // the ground's triangles run the same way round, so along a shared edge the other way
        foreach (var s in outer)
            foreach (var (a, b) in Edges(s)) if (open.ContainsKey((b, a))) open[(b, a)] = true;
        foreach (var ((a, b), ground) in open.Where(x => tongues is null || x.Value || !tongues.Along(x.Key.Item1, x.Key.Item2))) e._segs.Add(new Seg { A = a, B = b, Ground = ground });
        e.Chain();
        e.Index();
        return e;
    }

    static HashSet<string> Names(Toml cfg, string key) =>
        cfg["textured"].TryGetValue(key, out var v) && v is object[] names ? names.OfType<string>().ToHashSet() : [];

    /// With the native ground and a worn edge on the stage's own road look: the codes drawn as the ground around them.
    public static void OpenGround(Dictionary<string, GroundLooks.Lining> linings, Toml cfg, Visuals.Options opt)
    {
        if (opt.NativeGround is null || opt.Ground != "collision" || Key(cfg, "road_edge_ground") is null && !Blends(cfg["textured"])) return;
        foreach (var code in Names(cfg, "road_edge_open_codes")) linings.Remove(code);
    }

    static IEnumerable<(Vector3, Vector3)> Edges(ProcMesh.Section s)
    {
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]], c = s.Pos[(int)s.Idx[t + 2]];
            yield return (a, b); yield return (b, c); yield return (c, a);
        }
    }

    /// The segments joined end to end into lines, so "along" runs on from one to the next.
    void Chain()
    {
        var from = new Dictionary<Vector3, List<int>>();
        var into = new HashSet<Vector3>();
        for (int i = 0; i < _segs.Count; i++)
        {
            (from.TryGetValue(_segs[i].A, out var l) ? l : from[_segs[i].A] = new()).Add(i);
            into.Add(_segs[i].B);
        }
        foreach (int first in Enumerable.Range(0, _segs.Count).OrderBy(i => into.Contains(_segs[i].A)))   // open ends first, then rings
        {
            if (_segs[first].Chain >= 0) continue;
            var chain = new List<int>(); float at = 0;
            for (int i = first; i >= 0;)
            {
                var s = _segs[i];
                (s.Chain, s.At, s.From) = (_chains.Count, chain.Count, at);
                chain.Add(i); at += Vector2.Distance(XY(s.A), XY(s.B));
                i = from.TryGetValue(s.B, out var next) ? next.Where(k => _segs[k].Chain < 0).DefaultIfEmpty(-1).First() : -1;
            }
            _chains.Add(chain);
        }
    }

    static Vector2 XY(Vector3 v) => new(v.X, v.Y);
    static int Cell(float x) => (int)MathF.Floor(x / Reach);

    void Index()
    {
        for (int i = 0; i < _segs.Count; i++)
        {
            var (a, b) = (XY(_segs[i].A), XY(_segs[i].B));
            var (mn, mx) = (Vector2.Min(a, b), Vector2.Max(a, b));
            for (int x = Cell(mn.X); x <= Cell(mx.X); x++)
                for (int y = Cell(mn.Y); y <= Cell(mx.Y); y++)
                    (_cells.TryGetValue((x, y), out var l) ? l : _cells[(x, y)] = new()).Add(i);
        }
    }

    (float dist, float along) To(int seg, Vector2 p)
    {
        var s = _segs[seg]; var a = XY(s.A); var d = XY(s.B) - a; float len2 = d.LengthSquared();
        float f = len2 > 0 ? Math.Clamp(Vector2.Dot(p - a, d) / len2, 0, 1) : 0;
        return (Vector2.Distance(p, a + d * f), s.From + f * MathF.Sqrt(len2));
    }

    /// The nearest edge within Reach: its distance in plan (cm) and segment, else (Reach, -1).
    (float dist, int seg) Nearest(Vector3 p)
    {
        var q = XY(p); var best = (Reach, -1);
        for (int x = Cell(p.X) - 1; x <= Cell(p.X) + 1; x++)
            for (int y = Cell(p.Y) - 1; y <= Cell(p.Y) + 1; y++)
                if (_cells.TryGetValue((x, y), out var l))
                    foreach (int i in l) if (To(i, q).dist is var d && d < best.Item1) best = (d, i);
        return best;
    }

    /// How far along its edge (cm) a point is: the foot near segment `seg`, along the same line.
    float Along(Vector3 p, int seg)
    {
        var chain = _chains[_segs[seg].Chain]; int at = _segs[seg].At; var best = (dist: float.MaxValue, along: 0f);
        for (int k = Math.Max(0, at - 8); k <= Math.Min(chain.Count - 1, at + 8); k++)
            if (To(chain[k], XY(p)) is var t && t.dist < best.dist) best = t;
        return best.along;
    }

    internal sealed record Strip(string Name, string Material, ProcMesh.Section Section);

    /// A band of the strip: from Lo to Hi out from the edge (cm, inside the road below 0), the mask's line (U Line) at At,
    /// wandering up to Wander either way; its own two lines up to Ragged, their triangles' sides at most Detail long.
    /// Material null: one for each ground (Stones into it).
    sealed record Band(string Name, string? Material, Stones? Stones, float Lo, float Hi, float At, float Wander, float Ragged = 0, float Detail = 0)
    {
        /// The mask's U at a distance from the edge, the line at `at`; a blend's goes evenly from all road to all ground.
        public float U(float d, float at, float mask) =>
            Math.Clamp(Stones?.Road is not null ? Full * (d - Lo) / (Hi - Lo) : Line + (d - at) / mask, 0, 1);
    }

    /// A blend's U where it is all ground, whatever its texture.
    const float Full = 0.9f;

    /// The mask's U where its first texture ends.
    const float Line = 0.2f;
    /// How far inside its own line (cm) the second band takes over from the first: the first is all stones there.
    const float Overlap = 15;

    sealed class Drawn
    {
        public readonly ProcMesh.Section S = new();
        public readonly List<Vector2> Uv = new();    // per corner
        public readonly Dictionary<(Vector3, Vector2), uint> Map = new();
        public readonly List<bool> Rim = new();      // on the strip's outer lines, per vertex
    }

    /// A corner of a cut triangle: its place between the triangle's vertices I and J, its signed distance from the edge
    /// (cm, the road's side below 0; on a ragged strip as Field has it).
    readonly record struct Corner(int I, int J, float S, Vector3 P, Vector3 N, float D);

    /// The share of ground a blend's shader draws, by its ExternalBlendingParams, U and the ground's height there (0 to 1).
    static float Share(float[] mix, float u, float height)
    {
        static float Sat(float x) => Math.Clamp(x, 0, 1);
        return Sat(2 * Sat(Sat((height - 0.5f) * mix[2] + 0.5f) * mix[3] - 1 + 2 * Sat((u - 0.5f) * mix[1] + 0.5f) * mix[0]) - 0.5f);
    }

    /// What would show a straight line beside a gravel road, whatever the ground's texture; null: nothing.
    static string? Straight(float[] mix, float ragged)
    {
        if (mix.Length != 4) return "road_edge_blend_mix has not four values";
        float[] heights = [0, 0.25f, 0.5f, 0.75f, 1];
        if (heights.Max(h => Share(mix, 0, h)) is > 0 and var inner) return $"road_edge_blend_mix: up to {inner:0%} ground on the strip's inner line";
        if (heights.Min(h => Share(mix, Full, h)) is < 1 and var outer) return $"road_edge_blend_mix: down to {outer:0%} ground on the strip's outer line";
        return ragged > 0 ? null : "road_edge_ragged_m is 0: the strip is cut straight";
    }

    /// The look's bands, inner first; none without its keys (or, for the outer one, without the native ground's grass).
    static List<Band> Bands(string style, Toml cfg, Mic mic, IEnumerable<Ground> grounds)
    {
        var first = grounds.First();
        float inset = Cm(cfg, "road_edge_inset_m"), outer = Cm(cfg, "road_edge_width_m") - inset, rim = Cm(cfg, "road_edge_rim_m");
        float ragged = Cm(cfg, "road_edge_ragged_m"), detail = MathF.Max(5, Cm(cfg, "road_edge_detail_m"));
        var bands = new List<Band>();
        if (Blends(cfg["textured"]))
        {
            var own = new Stones("", 0, null, cfg.Str("textured", "road"), cfg.Num("textured", "road_edge_blend_gain"),
                cfg.Arr("textured", "road_edge_blend_mix").Select(Convert.ToSingle).ToArray());
            float from0 = -Cm(cfg, "road_edge_blend_inset_m");
            if (Straight(own.Blend!, ragged) is { } problem) Console.WriteLine($"WARN visuals: road edges: {style}: a straight line beside the road: {problem}");
            if (grounds.Any(g => mic($"edge_{style}_{g.Name}", own, g) is not null))
                bands.Add(new Band("road:verge_" + style, null, own, from0, from0 + Cm(cfg, "road_edge_blend_width_m"), 0, 0, ragged, detail));
            return bands;
        }
        string? edge = Key(cfg, "road_edge"), ground = Key(cfg, "road_edge_ground");
        var stones = ground is null ? null : new Stones(ground, cfg.Num("textured", "road_edge_ground_tile_m"),
            cfg["textured"].TryGetValue("road_edge_ground_tint", out var t) && t is object[] rgb ? rgb.Select(Convert.ToSingle).ToArray() : null);
        var verge = stones is null || mic($"edge_{style}_{first.Name}", stones, first) is null ? null : stones;
        float from = edge is null ? -inset : rim - Overlap;
        if (edge is not null) bands.Add(new Band("road:edge_" + style, edge, null, -inset, verge is null ? outer : from, 0, Cm(cfg, "road_edge_wear_m")));
        if (verge is not null) bands.Add(new Band("road:verge_" + style, null, verge, from, outer, rim, Cm(cfg, "road_edge_wander_m"), edge is null ? ragged : 0, detail));
        return bands;
    }

    /// The strips cut out of the roads (every look's section with its config) and the ground's sections, in place.
    public List<Strip> Cut(StageBuild.Ir ir, StageBuild.Placement pl, IReadOnlyList<(string style, Toml cfg, ProcMesh.Section s)> roads,
                           IReadOnlyList<Ground> grounds, Mic mic, JsonObject report, string what = "road edges")
    {
        var bands = roads.Select(r => Bands(r.style, r.cfg, mic, grounds.Where(g => !_not.Contains(g.Name)))).ToList();
        // the ground at each edge, for the road's side of it
        var ends = _segs.Select(s => s.A).ToHashSet(); var at = new Dictionary<Vector3, int>();
        for (int i = 0; i < grounds.Count; i++)
            if (!_not.Contains(grounds[i].Name))
                foreach (uint v in grounds[i].Section.Idx) if (grounds[i].Section.Pos[(int)v] is var p && ends.Contains(p)) at.TryAdd(p, i);
        foreach (var s in _segs) s.Look = at.GetValueOrDefault(s.A, 0);
        BesideTongues(grounds);
        // an edge's look is that of the road triangle on it: none where the looks are mixed (its triangle was cut up)
        var styleAt = new Dictionary<(Vector3, Vector3), int>();
        for (int i = 0; i < roads.Count; i++)
            if (bands[i].Count > 0)
                foreach (var edge in Edges(roads[i].s)) styleAt[edge] = i;
        foreach (var s in _segs) s.Style = s.Ground && styleAt.TryGetValue((s.A, s.B), out int i) ? i : -1;
        if (_tongues)   // also where the road's strip has taken the triangles on the outline; the ground there as next to it
            foreach (var chain in _chains)
            {
                int last = chain.Select(i => at.GetValueOrDefault(_segs[i].A, -1)).FirstOrDefault(x => x >= 0, 0);
                foreach (var s in chain.Select(i => _segs[i]).Where(s => s.Ground)) (s.Style, s.Look) = (bands[0].Count > 0 ? 0 : -1, last = at.GetValueOrDefault(s.A, last));
            }

        var drawn = new Dictionary<(int style, int band, int look), Drawn>();
        // a ground without a material of its own takes the first one's; beside a blend it gets no strip (-1)
        var mics = new Dictionary<(int style, int look), string?>();
        int LookOf(int style, int look)
        {
            if (bands[style][^1].Stones is not { } stones) return 0;
            if (!mics.TryGetValue((style, look), out var m)) mics[(style, look)] = m = mic($"edge_{roads[style].style}_{grounds[look].Name}", stones, grounds[look]);
            return m is not null ? look : stones.Road is null ? 0 : -1;
        }
        CutAll(roads, [.. grounds.Select((g, i) => (g, i)).Where(x => !_not.Contains(x.g.Name)).Select(x => (x.g.Section, x.i))], bands, drawn, LookOf);

        var result = new List<Strip>(); var rep = new JsonArray();
        foreach (var ((i, b, look), d) in drawn.OrderBy(x => x.Key))
        {
            var band = bands[i][b];
            string name = band.Stones is null ? band.Name : $"{band.Name}_{grounds[look].Name}";
            string material = band.Material ?? mic($"edge_{roads[i].style}_{grounds[look].Name}", band.Stones!, grounds[look])!;
            Normals(d.S, d.Rim);
            RoadUv.Apply(ir, pl, roads[i].cfg, d.S);   // UV1..UV3 and the colour as the road's; it may copy vertices, never triangles
            for (int c = 0; c < d.S.Idx.Count; c++) d.S.Uv[(int)d.S.Idx[c]] = d.Uv[c];   // the strip's own UV0 back
            if (band.Stones?.Road is not null) { AsRoad(d.S, (float)roads[i].cfg.Num("textured", "road_edge_blend_line")); Bare(d.S); }
            Compact(d.S);
            result.Add(new Strip(name, material, d.S));
            rep.Add(new JsonObject { ["name"] = name, ["material"] = material, ["from_m"] = band.Lo / 100, ["to_m"] = band.Hi / 100,
                                     ["triangles"] = d.S.Idx.Count / 3, ["vertices"] = d.S.Pos.Count });
        }
        double Length(Func<Seg, bool> of) => Math.Round(_segs.Where(of).Sum(x => Vector2.Distance(XY(x.A), XY(x.B))) / 100.0);
        var lengths = new JsonObject(Enumerable.Range(0, roads.Count).Select(i => KeyValuePair.Create(roads[i].style, (JsonNode?)Length(x => x.Style == i))));
        double none = Length(x => x.Style < 0);
        report[what.Replace(' ', '_')] = new JsonObject { ["strips"] = rep, ["edge_m"] = lengths, ["edge_without_strip_m"] = none };
        Console.WriteLine($"visuals: {what}: {string.Join(", ", lengths.Select(x => $"{x.Key} {x.Value} m"))}, {none:0} m without a strip; " +
                          string.Join(", ", rep.Select(x => $"{x!["name"]} {x["triangles"]} triangles")));
        return result;
    }

    /// UV1 U as the road's shader has it: UV2's distance from the driven line times `line` (RoadHeight_TrajectoryUVMul), the road's own UV1
    /// from 0.8 to 1 of UV2 on (RoadHeight_TrajectoryUVMaskStart, End). With its own UV1 the strip began with coarser, browner gravel.
    static void AsRoad(ProcMesh.Section s, float line)
    {
        for (int i = 0; i < s.Uv1.Count; i++)
        {
            float off = 0.5f - s.Uv2[i].X, f = Math.Clamp((MathF.Abs(off) - 0.8f) / 0.2f, 0, 1), u = 0.5f + off * line;
            s.Uv1[i] = new(u + (s.Uv1[i].X - u) * f * f * (3 - 2 * f), s.Uv1[i].Y);
        }
    }

    /// A precaution for the cold, not seen in the game yet: where the game sets a frost, the road's shader lays it on everything but the
    /// wheels' line (UV2 U 0.5), the strip's ground too, and the ground beside it, in its own material, has none. Outwards the
    /// strip's UV2 goes to that line. Without frost it changes nothing to be seen.
    static void Bare(ProcMesh.Section s)
    {
        for (int i = 0; i < s.Uv2.Count; i++)
        {
            float f = Math.Clamp(s.Uv[i].X / Full, 0, 1); f = f * f * (3 - 2 * f);
            s.Uv2[i] = new(s.Uv2[i].X + (0.5f - s.Uv2[i].X) * f, s.Uv2[i].Y);
        }
    }

    /// Cuts a section's triangles: what is left of them goes back into it, the rest into the strips. With `pieces` (a ragged
    /// strip) they are only noted there, to be put together again first (Pieces).
    void CutSection(Part p, IReadOnlyList<Toml> cfgs, List<List<Band>> bands,
                    Dictionary<(int, int, int), Drawn> drawn, Func<int, int, int> lookOf, Pieces? pieces)
    {
        var (s, ground, near) = (p.S, p.Ground, p.Near);
        bool road = ground is null;
        var keep = new List<uint>(s.Idx.Count);
        var middles = new (Vector3 at, (float dist, int seg) near)[s.Idx.Count / 3];
        Parallel.For(0, middles.Length, i =>
        {
            var at = (s.Pos[(int)s.Idx[i * 3]] + s.Pos[(int)s.Idx[i * 3 + 1]] + s.Pos[(int)s.Idx[i * 3 + 2]]) / 3;
            middles[i] = (at, Nearest(at));
        });
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            int[] v = [(int)s.Idx[t], (int)s.Idx[t + 1], (int)s.Idx[t + 2]];
            void KeepAll() { if (pieces is not null) pieces.Add(p, t / 3, null, v); else foreach (int i in v) keep.Add((uint)i); }
            var (middle, (dist, seg)) = middles[t / 3];
            int style = seg < 0 ? -1 : _segs[seg].Style;
            if (style < 0) { KeepAll(); continue; }
            var of = bands[style]; float lo = of[0].Lo, hi = of[^1].Hi, width = hi - lo;
            // a corner whose own edge takes no strip (or another look's): this triangle is left whole
            if (v.Any(i => near[i].dist < width && near[i].seg >= 0 && _segs[near[i].seg].Style != style)) { KeepAll(); continue; }
            float Signed(float d)
            {
                if (of[0].Ragged > 0) return d;   // Measure did
                foreach (var b in of) foreach (float cut in new[] { b.Lo, b.Hi }) if (MathF.Abs(d - cut) < Snap) return cut;
                return d;
            }
            var tri = v.Select(i => new Corner(i, i, 0, s.Pos[i], Unit(s.Nrm[i]), Signed(p.D[i]))).ToArray();
            float min = tri.Min(c => c.D), max = tri.Max(c => c.D);
            if (max <= lo || min >= hi || p.Left) { KeepAll(); continue; }
            if (of[0].Stones?.Road is not null && lookOf(style, ground ?? _segs[seg].Look) < 0) { KeepAll(); continue; }
            // every corner on the edge, its middle not: a triangle across the road, not beside its edge
            if (road && min > lo && Field(middle, (dist, seg), road, bands, out _) < lo - (of[0].Ragged > 0 ? of[0].Detail : 0)) { KeepAll(); continue; }
            foreach (var (from, to) in new[] { (float.MinValue, lo), (hi, float.MaxValue) })   // what is left on either side
            {
                var rest = Slice(tri, from, to, of[0].Ragged > 0);
                if (pieces is not null) { pieces.Add(p, t / 3, null, rest); continue; }
                for (int k = 1; k + 1 < rest.Count; k++)
                    foreach (var c in new[] { rest[0], rest[k], rest[k + 1] }) keep.Add(Vertex(s, c, p.Added));
            }
            for (int n = 0; n < of.Count; n++)
            {
                var b = of[n];
                // all three corners on one line (a tip with the edge around it, a sliver beside the line between two bands): whole, in one band
                if (min < max ? max <= b.Lo || min >= b.Hi : min <= b.Lo || min > b.Hi) continue;
                int look = b.Stones is null ? 0 : lookOf(style, ground ?? _segs[seg].Look);
                if (!drawn.TryGetValue((style, n, look), out var to)) drawn[(style, n, look)] = to = new Drawn();
                var part = min < max ? Slice(tri, b.Lo, b.Hi, b.Ragged > 0) : [.. tri];
                if (pieces is not null) { pieces.Add(p, t / 3, (style, n, look), part); continue; }
                Draw(to, cfgs[style], of, n, seg, part);
            }
        }
        if (pieces is not null) return;
        s.Idx.Clear(); s.Idx.AddRange(keep);
        Compact(s);
    }

    /// Draws a piece, a fan of triangles, in the band `n` of those of a look, beside the edge segment `seg`.
    void Draw(Drawn to, Toml cfg, List<Band> of, int n, int seg, List<Corner> part)
    {
        float repeat = Cm(cfg, "road_edge_along_m"), wave = Cm(cfg, "road_edge_wander_every_m"), mask = Cm(cfg, "road_edge_mask_m"), lo = of[0].Lo, hi = of[^1].Hi;
        var b = of[n];
        var ring = part.Select(c =>
        {
            float along = Along(c.P, seg), at = b.At + b.Wander * Wander(along / wave, _segs[seg].Chain * 2 + n);
            return (c, uv: new Vector2(b.U(c.D, at, mask), along / repeat));
        }).ToList();
        for (int k = 1; k + 1 < ring.Count; k++)
            foreach (var (c, uv) in new[] { ring[0], ring[k], ring[k + 1] })
            {
                if (!to.Map.TryGetValue((c.P, uv), out uint i))
                {
                    to.Map[(c.P, uv)] = i = (uint)to.S.Pos.Count;
                    to.S.Pos.Add(c.P); to.S.Nrm.Add(c.N); to.S.Uv.Add(uv); to.Rim.Add(c.D == lo || c.D == hi);
                }
                to.S.Idx.Add(i); to.Uv.Add(uv);
            }
    }

    /// The part of a triangle from `from` to `to` out from the edge, in its own turn; empty when it only touches it.
    static List<Corner> Slice(Corner[] tri, float from, float to, bool ragged)
    {
        var part = new List<Corner>(5);
        if (!tri.Any(c => c.D > from) || !tri.Any(c => c.D < to)) return part;
        for (int k = 0; k < 3; k++)
        {
            Corner p = tri[k], q = tri[(k + 1) % 3];
            if (p.D >= from && p.D <= to) part.Add(p);
            foreach (float cut in p.D < q.D ? new[] { from, to } : [to, from])
            {
                if ((p.D - cut) * (q.D - cut) >= 0 || float.Abs(cut) == float.MaxValue) continue;
                // from the same end whichever triangle asks, so both get the same point (a ragged line's also of two sections)
                var (a, b) = (ragged ? Before(p.P, q.P) : p.I < q.I) ? (p, q) : (q, p);
                float f = (cut - a.D) / (b.D - a.D);
                part.Add(new Corner(a.I, b.I, f, Vector3.Lerp(a.P, b.P, f), Unit(Vector3.Lerp(a.N, b.N, f)), cut));
            }
        }
        return part;
    }

    /// A smooth wander between -1 and 1 along a line (x in waves), the same for the same line.
    static float Wander(float x, int line)
    {
        static float Smooth(float y, int l) { int i = (int)MathF.Floor(y); float f = y - i; f = f * f * (3 - 2 * f); return Random(i, l) * (1 - f) + Random(i + 1, l) * f; }
        return 0.65f * Smooth(x, line) + 0.35f * Smooth(x * 2.3f, line + 7919);
    }

    /// -1 to 1 for a point of a line or a grid.
    static float Random(int i, int line, int seed = 0)
    {
        unchecked
        {
            uint h = (uint)(i * 374761393 + line * 668265263 + seed * 1274126177 + 1442695041);
            h = (h ^ (h >> 13)) * 1274126177u; h ^= h >> 16;
            return (h & 0xFFFFFF) / (float)0x800000 - 1;
        }
    }

    static Vector3 Unit(Vector3 n) => n.LengthSquared() > 0 ? Vector3.Normalize(n) : Vector3.UnitZ;

    /// A corner as a vertex of the section it was cut from: its own, or one between two of them.
    static uint Vertex(ProcMesh.Section s, Corner c, Dictionary<(int, int, float), uint> added)
    {
        if (c.I == c.J) return (uint)c.I;
        if (added.TryGetValue((c.I, c.J, c.S), out uint known)) return known;
        int n = s.Pos.Count;
        Insert(s, c.I, c.J, c.S, c.P, c.N);
        return added[(c.I, c.J, c.S)] = (uint)n;
    }

    /// One more vertex of a section, `f` of the way from its vertex i to j.
    static void Insert(ProcMesh.Section s, int i, int j, float f, Vector3 at, Vector3 normal)
    {
        int n = s.Pos.Count;
        void Mix(List<Vector2> l) { if (l.Count == n) l.Add(Vector2.Lerp(l[i], l[j], f)); }
        Mix(s.Uv); Mix(s.Uv1); Mix(s.Uv2); Mix(s.Uv3);
        if (s.Tan.Count == n) s.Tan.Add(Vector3.Lerp(s.Tan[i], s.Tan[j], f));
        s.Nrm.Add(normal); s.Pos.Add(at);
    }

    /// Drops the vertices no triangle has any more.
    static void Compact(ProcMesh.Section s)
    {
        int n = s.Pos.Count; var to = new int[n]; Array.Fill(to, -1); var order = new List<int>();
        for (int c = 0; c < s.Idx.Count; c++)
        {
            int v = (int)s.Idx[c];
            if (to[v] < 0) { to[v] = order.Count; order.Add(v); }
            s.Idx[c] = (uint)to[v];
        }
        void Pick<T>(List<T> l) { if (l.Count != n) return; var k = order.Select(i => l[i]).ToList(); l.Clear(); l.AddRange(k); }
        Pick(s.Nrm); Pick(s.Uv); Pick(s.Uv1); Pick(s.Uv2); Pick(s.Uv3); Pick(s.Tan); Pick(s.Pos);
    }

    /// The strip's normals smoothed across the road's edge (each side's were its own section's); on its two rims as the
    /// road's and the ground's, so the light does not change there.
    static void Normals(ProcMesh.Section s, List<bool> rim)
    {
        var sum = new Dictionary<Vector3, Vector3>();
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]], c = s.Pos[(int)s.Idx[t + 2]];
            var n = Vector3.Cross(b - a, c - a); if (n.Z < 0) n = -n;
            foreach (var p in new[] { a, b, c }) sum[p] = sum.GetValueOrDefault(p) + n;
        }
        for (int i = 0; i < s.Pos.Count; i++) if (!rim[i]) s.Nrm[i] = Unit(sum[s.Pos[i]]);
    }
}
