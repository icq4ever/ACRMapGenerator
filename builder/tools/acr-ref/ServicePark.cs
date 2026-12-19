using System.Buffers.Binary;
using System.Globalization;
using System.Numerics;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.UObject;

namespace AcrRef;

/// (fork extension) The service park of an IR stage (the spec's ServicePark, `stage-build --service-park <Loc>ServicePark`;
/// gen-ir-spec.ps1 picks the park of the road look's location): the location's own park level
/// (/Game/Levels/<Loc>ServicePark: the park alone around its origin, no sky, no World Partition; each stage of the game
/// embeds a copy of it) is added to the stage's persistent level as an always-loaded streaming level, placed beside the
/// start of the road on a flattened pad, instead of Hafren South's embedded park ~3 km from where the route is placed.
/// - plan (before the cell is built): the park's pad is the box around its floor-level actors (+ PadMarginM). Its yaw
///   and position (24 x 24 directions, 5 m steps) put the park's target point nearest the first gate with the pad at
///   least BlendM + ClearanceM from every gate point. Its height is the median ground (collision mesh, else vista) over
///   the box, which keeps cut and fill small.
/// - visuals: the terrain and vista sections are flattened to the pad's height inside the box and blended back to the
///   ground over BlendM (smoothstep); normals are recomputed there. Inside the pad the ground is drawn with
///   [textured] service_park_texture. The BakedData collision is levelled the same way (StageBuild.BuildBaked), so the
///   car stands level with the park.
/// - persistent level: a LevelStreamingAlwaysLoaded export (WorldAsset, LevelTransform, visible, loaded, blocking) in
///   UWorld.StreamingLevels (native array, empty in Hafren); Hafren's embedded park is hidden (actors in HostParkBox);
///   its target points (service park, refuel zone, music) are moved onto the new park's, so either copy the game finds
///   is the right one.
/// - park level: a copy written to the stage's tree with what was placed on its own 3 km terrain tile hidden (the tile,
///   wind turbines, trees, grass, foliage, the radio tower, the props below the park's floor); `relocate` moves it to
///   /Game/<Root>/Stages/<Id>/<Id>ServicePark. `service-park-survey` lists what each park keeps and hides.
internal static class ServicePark
{
    const double PadEdgeM = 3, PadMarginM = 8, BlendM = 40, ClearanceM = 10, FloorBandM = 4, PadDropM = 0.03;
    // Hafren South's embedded park and refuel zone in its persistent level (UE metres).
    static readonly (double minX, double maxX, double minY, double maxY) HostParkBox = (3150, 3350, 700, 1300);
    static readonly string[] TargetPointClasses = ["ServiceParkTargetPoint", "BC_RefuelZoneTargetPoint_C", "BC_MusicTargetPoint_C"];
    // What stood on the park level's own terrain, hidden with it: the terrain tile (named per location), foliage, trees,
    // grass, far props, and the snow layers of the buildings hidden as below the floor (see BelowFloor)
    static readonly string[] ParkHideClasses = ["BC_MyhTurbineA_C", "InstancedFoliageActor", "PCGPartitionActor"];
    static readonly Regex TerrainTile = new(@"^SM_\w*(ServicePark_?Terrain|TerrainServicePark)");
    static readonly Regex[] ParkHideMeshes = [TerrainTile,
        new(@"^SM_(Spruce|Larch|Beech|AleppoPine|Silverbirch|Blackpine|Baretree|Willow)"), new(@"^SM_(WildGrass|GreengrassLong|DryStrawGrass|Drygrass)"),
        new(@"^SM_MonSisRadioTower"), new(@"^SM_Swe\w*[A-Za-z0-9]Snow$")];
    const string StreamingName = "ServiceParkStreaming";

    internal sealed record Actor(string Name, string Cls, double X, double Y, double Z, double Yaw);

    /// The flattened pad (UE metres): the box [X0, X1] x [Y0, Y1] in the park's frame (yaw, then translation), at Z.
    internal sealed record Pad(double Yaw, double Tx, double Ty, double Z, double X0, double X1, double Y0, double Y1)
    {
        public double Dist(double x, double y)
        {
            var (lx, ly) = Rot(x - Tx, y - Ty, -Yaw);
            double dx = Math.Max(Math.Max(X0 - lx, 0), lx - X1), dy = Math.Max(Math.Max(Y0 - ly, 0), ly - Y1);
            return Math.Sqrt(dx * dx + dy * dy);
        }
        /// Height of the deformed ground (UE metres) for ground at z: the pad inside the box, a smoothstep back to z over BlendM.
        public double Height(double x, double y, double z)
        {
            double d = Dist(x, y);
            if (d >= BlendM) return z;
            double t = d / BlendM, s = t * t * (3 - 2 * t);
            return Z - PadDropM + (z - (Z - PadDropM)) * s;
        }
    }

    internal sealed class Plan
    {
        public required string Park;
        public required double Yaw, Tx, Ty, Tz;
        public required Pad Pad;
        public required JsonObject Report;
        internal List<Actor> ParkActors = [], HostActors = [];
    }

    /// Root-component locations (UE metres) and yaw of a level's actors, read from the game.
    static List<Actor> Actors(CUE4Parse.FileProvider.DefaultFileProvider p, string levelPath)
    {
        var exports = p.LoadPackage(levelPath).GetExports().ToList();
        var res = new List<Actor>();
        foreach (var a in exports.Where(e => e.Outer?.Name.ToString() == "PersistentLevel" && e.TryGetValue(out FPackageIndex _, "RootComponent")))
        {
            var root = a.GetOrDefault<FPackageIndex>("RootComponent")?.ResolvedObject?.Load();
            if (root is null) continue;
            var at = root.GetOrDefault<FVector>("RelativeLocation");
            var rot = root.GetOrDefault<FRotator>("RelativeRotation");
            res.Add(new(a.Name, a.ExportType, at.X / 100, at.Y / 100, at.Z / 100, rot.Yaw));
        }
        return res;
    }

    static (double x, double y) Rot(double x, double y, double yawDeg)
    {
        double r = yawDeg * Math.PI / 180, c = Math.Cos(r), s = Math.Sin(r);
        return (x * c - y * s, x * s + y * c);
    }

    /// The park's target point, the height of its floor (median of the actors standing near the target point's height)
    /// and the box (park frame, UE metres) around the actors on that floor plus a margin.
    static (Actor tp, double floorZ, List<Actor> floor, (double x0, double x1, double y0, double y1) box) PadLocal(List<Actor> parkActors)
    {
        var tps = parkActors.Where(a => a.Cls == "ServiceParkTargetPoint").ToList();
        if (tps.Count != 1) throw new InvalidDataException($"{tps.Count} ServiceParkTargetPoint actors, expected 1");
        var tp = tps[0];
        var near = parkActors.Where(a => !ParkHideClasses.Contains(a.Cls) && Math.Abs(a.X - tp.X) < 800 && Math.Abs(a.Y - tp.Y) < 800).ToList();
        var nearFloor = near.Where(a => Math.Abs(a.Z - tp.Z) < FloorBandM).Select(a => a.Z).OrderBy(z => z).ToList();
        double floorZ = nearFloor[nearFloor.Count / 2];
        var floor = near.Where(a => Math.Abs(a.Z - floorZ) < FloorBandM).ToList();
        return (tp, floorZ, floor, (floor.Min(a => a.X) - PadMarginM, floor.Max(a => a.X) + PadMarginM, floor.Min(a => a.Y) - PadMarginM, floor.Max(a => a.Y) + PadMarginM));
    }

    /// Meshes and blueprints standing more than FloorBandM below the park's floor: on the park level's own terrain around
    /// it (hidden), so they would float or sink on the stage's ground.
    static HashSet<string> BelowFloor(List<Actor> parkActors, double floorZ) =>
        parkActors.Where(a => (a.Cls == "StaticMeshActor" || a.Cls.StartsWith("BC_")) && a.Z < floorZ - FloorBandM).Select(a => a.Name).ToHashSet();

    /// service-park-survey <legacy root> <park>...: per park level, its target point and pad, and what its actors stand on
    /// and reference (meshes), split by whether the park hide rules take them.
    public static int Survey(Options o)
    {
        using var p = Program.Open(o);
        foreach (var park in o.Positional.Skip(1))
        {
            Console.WriteLine($"==== {park}");
            var actors = Actors(p, $"acr/Content/Levels/{park}.umap");
            var byName = actors.ToDictionary(a => a.Name);
            var (tp, floorZ, floor, box) = PadLocal(actors);
            Console.WriteLine($"target point ({tp.X:0.#}, {tp.Y:0.#}, {tp.Z:0.##}) yaw {tp.Yaw:0}; floor Z {floorZ:0.##} from {floor.Count} actors; pad X {box.x0:0}..{box.x1:0}, Y {box.y0:0}..{box.y1:0}");
            foreach (var c in TargetPointClasses) Console.WriteLine($"  {c}: {actors.Count(a => a.Cls == c)}");
            var pkg = new LegacyPackage(HostPaths.Resolve(o.Positional[0], $@"acr\Content\Levels\{park}"));
            var plan = new Scenery.Plan([], [], "", ParkHideClasses.ToHashSet(), ParkHideMeshes);
            var hidden = Scenery.HiddenActors(pkg, plan, BelowFloor(actors, floorZ)).ToDictionary(h => h.actor, h => h.rule);
            string DepName(int i) => i > 0 ? pkg.ExportName(i - 1) : i < 0 ? pkg.ImportName(-i - 1) : "";
            var rows = new SortedDictionary<string, List<double>>();
            foreach (var (a, comps) in Scenery.LevelActors(pkg))
            {
                var meshes = comps.SelectMany(c => pkg.ExportDeps(c)).Select(dp => DepName(dp.index)).Where(n => n.StartsWith("SM_")).Distinct().ToList();
                string what = pkg.ExportClass(a) + (meshes.Count > 0 ? " " + string.Join("+", meshes.Select(m => Regex.Replace(m, @"\d+$", "")).Distinct().Take(3)) : "");
                string key = (hidden.TryGetValue(a, out var rule) ? "HIDE " : "keep ") + what;
                if (!rows.TryGetValue(key, out var zs)) rows[key] = zs = [];
                zs.Add(byName.TryGetValue(pkg.ExportName(a), out var la) ? la.Z - floorZ : double.NaN);
            }
            foreach (var (k, zs) in rows)
            {
                var ok = zs.Where(z => !double.IsNaN(z)).ToList();
                Console.WriteLine($"  {zs.Count,4} {k}" + (ok.Count > 0 ? $"  dZ {ok.Min():0.#}..{ok.Max():0.#} m" : ""));
            }
            Console.WriteLine($"  terrain tile hidden: {hidden.Values.Any(r => TerrainTile.IsMatch(r.Split(' ').Last()))}");
        }
        return 0;
    }

    /// Where the park goes: placement, pad and height (before the cell's visuals, which flatten the pad).
    public static Plan MakePlan(Options o, StageBuild.Ir ir, StageBuild.Placement pl, string park)
    {
        var report = new JsonObject { ["level"] = $"/Game/Levels/{park}" };
        List<Actor> parkActors, hostActors;
        using (var p = Program.Open(o))
        {
            parkActors = Actors(p, $"acr/Content/Levels/{park}.umap");
            hostActors = Actors(p, Scenery.PersistentLevel);
        }

        // ---- the pad in the park's own frame: the box around the actors standing on its floor
        var (tp, floorZ, floor, (bx0, bx1, by0, by1)) = PadLocal(parkActors);
        report["pad_local_m"] = $"X {bx0:0}..{bx1:0}, Y {by0:0}..{by1:0} ({floor.Count} floor actors), floor Z {floorZ:0.##}";

        // ---- placement (UE metres)
        V2 Ue(double[] d) { var u = pl.ToUe(d); return new(u.X / 100, u.Y / 100); }
        var pts = ir.Gates.SelectMany(g => new[] { Ue(g.crossing), Ue(g.left), Ue(g.right) }).ToArray();
        var g0 = Ue(ir.Gates[0].crossing);
        double need = BlendM + ClearanceM;
        (double yaw, double tx, double ty, double r)? best = null;
        for (double r = 25; r <= 1000 && best is null; r += 5)
            for (int fi = 0; fi < 24 && best is null; fi++)
            {
                double phi = fi * 15 * Math.PI / 180, px = g0.X + r * Math.Cos(phi), py = g0.Y + r * Math.Sin(phi);
                for (int yi = 0; yi < 24 && best is null; yi++)
                {
                    double yaw = yi * 15;
                    var (ox, oy) = Rot(tp.X, tp.Y, yaw);
                    var probe = new Pad(yaw, px - ox, py - oy, 0, bx0, bx1, by0, by1);
                    if (pts.All(q => probe.Dist(q.X, q.Y) >= need)) best = (yaw, probe.Tx, probe.Ty, r);
                }
            }
        if (best is not { } b) throw new InvalidOperationException($"service park: no place within 1 km of the first gate keeps the pad {need} m from the road");

        // ---- height: median ground over the box (10 m grid)
        var ground = new GroundSampler(ir, pl);
        var heights = new List<double>();
        for (double lx = bx0; lx <= bx1; lx += 10)
            for (double ly = by0; ly <= by1; ly += 10)
            {
                var (wx, wy) = Rot(lx, ly, b.yaw);
                if (ground.At(b.tx + wx, b.ty + wy) is { } z) heights.Add(z);
            }
        double padZ = heights.Count > 0 ? heights.OrderBy(z => z).ElementAt(heights.Count / 2) : pl.ToUe(ir.Gates[0].crossing).Z / 100;
        double tz = padZ - floorZ;
        var (tpx, tpy) = Rot(tp.X, tp.Y, b.yaw);
        report["placement"] = new JsonObject
        {
            ["yaw_deg"] = b.yaw, ["translation_m"] = $"{b.tx:0.##}, {b.ty:0.##}, {tz:0.##}",
            ["target_point_m"] = $"{b.tx + tpx:0.##}, {b.ty + tpy:0.##}, {tp.Z + tz:0.##}", ["from_first_gate_m"] = b.r,
            ["pad_z_m"] = Math.Round(padZ, 2),
            ["ground_over_pad_m"] = heights.Count > 0 ? $"{heights.Min():0.#}..{heights.Max():0.#} ({heights.Count} samples)" : "no ground: first gate road height",
            ["blend_m"] = BlendM, ["clearance_from_road_m"] = need,
        };
        Console.WriteLine($"service park: {park} yaw {b.yaw} deg, target point {b.r} m from the first gate, pad at {padZ:0.#} m " +
                          $"(ground {(heights.Count > 0 ? $"{heights.Min():0.#}..{heights.Max():0.#}" : "?")} m)");
        return new Plan
        {
            Park = park, Yaw = b.yaw, Tx = b.tx, Ty = b.ty, Tz = tz, Report = report,
            Pad = new Pad(b.yaw, b.tx, b.ty, padZ, bx0, bx1, by0, by1), ParkActors = parkActors, HostActors = hostActors,
        };
    }

    /// Flattens the ground sections (terrain*, vista; positions in UE cm) to the pad; recomputes the normals there.
    internal static JsonObject FlattenGround(Pad pad, IList<ProcMesh.Section> sections, JsonArray names)
    {
        var rep = new JsonObject();
        var ground = new List<(ProcMesh.Section s, string name, bool[] moved)>();
        for (int si = 0; si < sections.Count && si < names.Count; si++)
        {
            var name = names[si]!.GetValue<string>();
            if (!(name.StartsWith("terrain") || name == "vista")) continue;
            var s = sections[si];
            var moved = new bool[s.Pos.Count];
            int n = 0;
            double maxCut = 0, maxFill = 0;
            for (int i = 0; i < s.Pos.Count; i++)
            {
                var p = s.Pos[i];
                double z = p.Z / 100, nz = pad.Height(p.X / 100, p.Y / 100, z);
                if (nz == z) continue;
                maxCut = Math.Max(maxCut, z - nz); maxFill = Math.Max(maxFill, nz - z);
                s.Pos[i] = new Vector3(p.X, p.Y, (float)(nz * 100));
                moved[i] = true; n++;
            }
            ground.Add((s, name, moved));
            if (n > 0) rep[name] = $"{n} vertices, cut up to {maxCut:0.#} m, fill up to {maxFill:0.#} m";
        }
        foreach (var part in ground.GroupBy(x => x.name == "vista"))
        {
            // normals of every vertex of a triangle that has a moved vertex: area-weighted up-facing face normals. Fork extension:
            // over all the ground's sections together, or the light breaks where two of its textures meet (NativeGround.Weld)
            var sum = new Dictionary<Vector3, Vector3>();
            foreach (var (s, _, moved) in part.Where(x => rep.ContainsKey(x.name)))
                for (int t = 0; t + 2 < s.Idx.Count; t += 3)
                    if (moved[s.Idx[t]] || moved[s.Idx[t + 1]] || moved[s.Idx[t + 2]])
                        for (int k = 0; k < 3; k++) sum[s.Pos[(int)s.Idx[t + k]]] = Vector3.Zero;
            if (sum.Count == 0) continue;
            var touched = part.Select(x => (x.s, x.name, x.moved, at: x.s.Pos.ConvertAll(sum.ContainsKey))).Where(x => x.at.Contains(true)).ToList();
            foreach (var (s, _, _, at) in touched)
                for (int t = 0; t + 2 < s.Idx.Count; t += 3)
                {
                    int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2];
                    if (!(at[a] || at[b] || at[c])) continue;
                    var cr = Vector3.Cross(s.Pos[b] - s.Pos[a], s.Pos[c] - s.Pos[a]);
                    if (cr.Z < 0) cr = -cr;
                    foreach (int v in (ReadOnlySpan<int>)[a, b, c]) if (at[v]) sum[s.Pos[v]] += cr;
                }
            foreach (var (s, name, moved, at) in touched)
            {
                for (int i = 0; i < s.Pos.Count; i++)
                    if (at[i] && i < s.Nrm.Count) s.Nrm[i] = sum[s.Pos[i]] is var v && v != Vector3.Zero ? Vector3.Normalize(v) : Vector3.UnitZ;
                var reproj = rep.ContainsKey(name) ? NativeGround.ReprojectBox(s, moved) : null;   // fork extension: box UVs on the moved triangles' new planes (NativeGround.Reproject.cs)
                if (s.TanFlip.Count == s.Pos.Count && s.Tan.Count == s.Pos.Count) NativeGround.CreasedTangents(s);   // fork extension: a relief section's tangents follow its box UVs again (NativeGround.Relief.cs)
                else if (s.Tan.Count > 0) s.Tan.Clear();   // derived from the normals when empty
                if (reproj is not null) rep[name] = $"{rep[name]}; {reproj}";   // fork extension: what ReprojectBox did (NativeGround.Reproject.cs)
            }
        }
        return rep;
    }

    /// Moves the ground triangles over the pad (centroid within PadEdgeM of its box) out of the terrain and vista sections
    /// into one section with plan UVs every tileCm (positions in UE cm).
    internal static ProcMesh.Section CutPad(Pad pad, IList<ProcMesh.Section> sections, JsonArray names, float tileCm)
    {
        var res = new ProcMesh.Section();
        for (int si = 0; si < sections.Count && si < names.Count; si++)
        {
            var name = names[si]!.GetValue<string>();
            if (!(name.StartsWith("terrain") || name == "vista")) continue;
            var s = sections[si];
            var keep = new List<uint>(s.Idx.Count);
            var map = new Dictionary<uint, uint>();
            uint V(uint i)
            {
                if (map.TryGetValue(i, out var j)) return j;
                var p = s.Pos[(int)i];
                res.Pos.Add(p); res.Nrm.Add(i < s.Nrm.Count ? s.Nrm[(int)i] : Vector3.UnitZ); res.Uv.Add(new Vector2(p.X / tileCm, p.Y / tileCm));
                return map[i] = (uint)(res.Pos.Count - 1);
            }
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                var (a, b, c) = (s.Idx[t], s.Idx[t + 1], s.Idx[t + 2]);
                var g = (s.Pos[(int)a] + s.Pos[(int)b] + s.Pos[(int)c]) / 3;
                if (pad.Dist(g.X / 100, g.Y / 100) <= PadEdgeM) { res.Idx.Add(V(a)); res.Idx.Add(V(b)); res.Idx.Add(V(c)); }
                else { keep.Add(a); keep.Add(b); keep.Add(c); }
            }
            s.Idx = keep;
        }
        return res;
    }

    /// Highest ground surface (UE metres) at a point: the IR's collision mesh, else its vista; triangles bucketed on a 25 m grid.
    sealed class GroundSampler
    {
        readonly List<(Splines.V3 a, Splines.V3 b, Splines.V3 c)> _tris = [];
        readonly Dictionary<(int, int), List<int>> _grid = [];
        readonly int _collisionCount;
        const double Cell = 25;

        public GroundSampler(StageBuild.Ir ir, StageBuild.Placement pl)
        {
            Add(Path.Combine(ir.Dir, "collision.glb"), ir, pl);
            _collisionCount = _tris.Count;
            Add(Path.Combine(ir.Dir, "render", "vista.glb"), ir, pl);
        }

        void Add(string path, StageBuild.Ir ir, StageBuild.Placement pl)
        {
            if (!File.Exists(path)) return;
            foreach (var prim in new Glb(path).Primitives())
            {
                var v = prim.Positions;
                Splines.V3 U(uint i) { var u = pl.ToUe([v[i * 3], v[i * 3 + 1], v[i * 3 + 2]]); return new(u.X / 100, u.Y / 100, u.Z / 100); }
                for (int t = 0; t + 2 < prim.Indices.Length; t += 3)
                {
                    var tri = (U(prim.Indices[t]), U(prim.Indices[t + 1]), U(prim.Indices[t + 2]));
                    int id = _tris.Count;
                    _tris.Add(tri);
                    int x0 = (int)Math.Floor(Math.Min(tri.Item1.X, Math.Min(tri.Item2.X, tri.Item3.X)) / Cell), x1 = (int)Math.Floor(Math.Max(tri.Item1.X, Math.Max(tri.Item2.X, tri.Item3.X)) / Cell);
                    int y0 = (int)Math.Floor(Math.Min(tri.Item1.Y, Math.Min(tri.Item2.Y, tri.Item3.Y)) / Cell), y1 = (int)Math.Floor(Math.Max(tri.Item1.Y, Math.Max(tri.Item2.Y, tri.Item3.Y)) / Cell);
                    for (int gx = x0; gx <= x1; gx++)
                        for (int gy = y0; gy <= y1; gy++)
                        {
                            if (!_grid.TryGetValue((gx, gy), out var l)) _grid[(gx, gy)] = l = [];
                            l.Add(id);
                        }
                }
            }
        }

        public double? At(double x, double y)
        {
            if (!_grid.TryGetValue(((int)Math.Floor(x / Cell), (int)Math.Floor(y / Cell)), out var ids)) return null;
            double? coll = null, vista = null;
            foreach (int id in ids)
            {
                var (a, b, c) = _tris[id];
                double den = (b.Y - c.Y) * (a.X - c.X) + (c.X - b.X) * (a.Y - c.Y);
                if (Math.Abs(den) < 1e-9) continue;
                double l1 = ((b.Y - c.Y) * (x - c.X) + (c.X - b.X) * (y - c.Y)) / den;
                double l2 = ((c.Y - a.Y) * (x - c.X) + (a.X - c.X) * (y - c.Y)) / den;
                double l3 = 1 - l1 - l2;
                if (l1 < -1e-6 || l2 < -1e-6 || l3 < -1e-6) continue;
                double z = l1 * a.Z + l2 * b.Z + l3 * c.Z;
                if (id < _collisionCount) coll = coll is null ? z : Math.Max(coll.Value, z);
                else vista = vista is null ? z : Math.Max(vista.Value, z);
            }
            return coll ?? vista;
        }
    }

    public static JsonObject Build(Options o, string legacy, string outRoot, Plan plan, string parkLegacy)
    {
        var report = plan.Report;
        string park = plan.Park;
        var parkActors = plan.ParkActors; var hostActors = plan.HostActors;
        var b = (yaw: plan.Yaw, tx: plan.Tx, ty: plan.Ty);
        double tz = plan.Tz;
        var mappings = new FileUsmapTypeMappingsProvider(o.Usmap, StringComparer.OrdinalIgnoreCase).MappingsForGame!;

        // ---- park level copy: what stood on its own terrain tile hidden
        var parkSrc = HostPaths.Resolve(parkLegacy, $@"acr\Content\Levels\{park}");
        var parkPkg = new LegacyPackage(parkSrc);
        RoundTrip(parkPkg, parkSrc);
        var hidePlan = new Scenery.Plan([], [], "", ParkHideClasses.ToHashSet(), ParkHideMeshes);
        var parkHidden = new JsonArray();
        var below = BelowFloor(parkActors, PadLocal(parkActors).floorZ);
        bool terrainHidden = false;
        foreach (var (a, rule, comps) in Scenery.HiddenActors(parkPkg, hidePlan, below))
        {
            var r = Scenery.HideActor(parkPkg, a, comps, mappings, true);
            parkHidden.Add($"{parkPkg.ExportName(a)} ({rule}): {r.Hidden.Count} components{(r.ActorFlag ? ", bHidden" : "")}");
            terrainHidden |= TerrainTile.IsMatch(rule.Split(' ').Last());
        }
        if (!terrainHidden) throw new InvalidDataException($"{park}: no terrain tile to hide");
        report["park_hidden"] = parkHidden;
        SaveWithSidecars(parkPkg, parkSrc, Path.Combine(outRoot, $@"acr\Content\Levels\{park}.umap"));

        // ---- persistent level
        var dest = Path.Combine(outRoot, Scenery.Persistent + ".umap");
        var src = File.Exists(dest) ? dest : HostPaths.Resolve(legacy, Scenery.Persistent);
        var pkg = new LegacyPackage(src);
        var levelActors = Scenery.LevelActors(pkg).ToDictionary(x => pkg.ExportName(x.actor));

        // Hafren's embedded park: hidden, except its target points (moved below)
        var inBox = hostActors.Where(a => a.X >= HostParkBox.minX && a.X <= HostParkBox.maxX && a.Y >= HostParkBox.minY && a.Y <= HostParkBox.maxY
                                          && !TargetPointClasses.Contains(a.Cls)).ToList();
        int hiddenActors = 0, hiddenComps = 0;
        foreach (var a in inBox)
        {
            if (!levelActors.TryGetValue(a.Name, out var la)) throw new InvalidDataException($"{a.Name} not in the persistent level package");
            var r = Scenery.HideActor(pkg, la.actor, la.comps, mappings, true);
            hiddenActors++;
            hiddenComps += r.Hidden.Count;
        }
        report["host_park_hidden"] = new JsonObject { ["actors"] = hiddenActors, ["components"] = hiddenComps,
            ["box_m"] = $"X {HostParkBox.minX}..{HostParkBox.maxX}, Y {HostParkBox.minY}..{HostParkBox.maxY}" };

        // target points onto the new park's
        var moved = new JsonArray();
        foreach (var cls in TargetPointClasses)
        {
            var local = parkActors.Single(a => a.Cls == cls);
            var host = hostActors.Single(a => a.Cls == cls);
            var la = levelActors[host.Name];
            var (lx, ly) = Rot(local.X, local.Y, b.yaw);
            double nx = b.tx + lx, ny = b.ty + ly, nz = local.Z + tz, nyaw = StageBuild.NormDeg(local.Yaw + b.yaw);
            int root = la.comps.Single(c => pkg.ExportName(c) == "SceneComp");
            var d = pkg.GetExportData(root);
            var rc = pkg.ExportClass(root);
            d = UnvEdit.WithTriple(d, mappings, rc, "RelativeLocation", [nx * 100, ny * 100, nz * 100]);
            var rot = UnvEdit.Triple(d, mappings, rc, "RelativeRotation");
            d = UnvEdit.WithTriple(d, mappings, rc, "RelativeRotation", [rot[0], nyaw, rot[2]]);
            pkg.SetExportData(root, d);
            moved.Add($"{cls}: ({host.X:0.#}, {host.Y:0.#}, {host.Z:0.#}) yaw {host.Yaw:0.##} -> ({nx:0.#}, {ny:0.#}, {nz:0.#}) yaw {nyaw:0.##}");
        }
        report["target_points"] = moved;

        // the streaming level
        int e = AddStreamingLevel(pkg, $"/Game/Levels/{park}", park, StreamingName, b.yaw, b.tx * 100, b.ty * 100, tz * 100);
        report["streaming_export"] = $"{pkg.ExportName(e)} ({pkg.ExportClass(e)}), export {e}";
        SaveWithSidecars(pkg, src, dest);
        Console.WriteLine($"service park: Hafren's park hidden ({hiddenActors} actors), {TargetPointClasses.Length} target points moved, {park} streamed in ({pkg.ExportName(e)})");
        return report;
    }

    readonly record struct V2(double X, double Y);

    // ---------------- package edits ----------------

    /// The package read and saved unchanged gives the same bytes (before any edit: LegacyPackage can write it).
    static void RoundTrip(LegacyPackage pkg, string path)
    {
        var (h, u) = pkg.Save();
        if (!h.AsSpan().SequenceEqual(File.ReadAllBytes(path)) || !u.AsSpan().SequenceEqual(File.ReadAllBytes(Path.ChangeExtension(path, ".uexp"))))
            throw new InvalidDataException($"{path} does not round-trip byte-exactly");
    }

    static void SaveWithSidecars(LegacyPackage pkg, string src, string dest)
    {
        if (!string.Equals(Path.GetFullPath(src), Path.GetFullPath(dest), StringComparison.OrdinalIgnoreCase))
        {
            Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
            foreach (var ext in new[] { ".ubulk", ".uptnl" })
                if (File.Exists(Path.ChangeExtension(src, ext))) File.Copy(Path.ChangeExtension(src, ext), Path.ChangeExtension(dest, ext), true);
        }
        pkg.SaveTo(dest);
    }

    /// Adds a LevelStreamingAlwaysLoaded export named `export` for the level package `package` (its World object `worldName`)
    /// to the persistent level and lists it in UWorld.StreamingLevels, after those added before. Returns the export index.
    internal static int AddStreamingLevel(LegacyPackage pkg, string package, string worldName, string export, double yawDeg, double xCm, double yCm, double zCm)
    {
        int world = Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportClass(e) == "World" && pkg.ExportOuter(e) == 0);
        // UWorld: unversioned properties (ContentBundleManager), the object-guid flag, then the native PersistentLevel,
        // ExtraReferencedObjects (empty) and StreamingLevels (empty in Hafren: 22 bytes; 4 more per level added)
        var wd = pkg.GetExportData(world);
        int had = wd.Length >= 22 ? BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(18)) : -1;
        if (wd.Length != 22 + 4 * had || BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(14)) != 0)
            throw new InvalidDataException($"World export: {wd.Length} bytes ({Convert.ToHexString(wd)}), expected 22 ending in an empty array and the streaming levels");

        int engine = Enumerable.Range(0, pkg.ImportCount).Single(i => pkg.ImportName(i) == "/Script/Engine" && pkg.ImportClassName(i) == "Package");
        const string cls = "LevelStreamingAlwaysLoaded";
        int classIdx = Enumerable.Range(0, pkg.ImportCount).Where(i => pkg.ImportName(i) == cls && pkg.ImportClassName(i) == "Class").Select(i => -i - 1).FirstOrDefault();
        if (classIdx == 0) classIdx = pkg.AddImport("/Script/CoreUObject", "Class", -engine - 1, cls);
        int cdoIdx = Enumerable.Range(0, pkg.ImportCount).Where(i => pkg.ImportName(i) == "Default__" + cls).Select(i => -i - 1).FirstOrDefault();
        if (cdoIdx == 0) cdoIdx = pkg.AddImport("/Script/Engine", cls, -engine - 1, "Default__" + cls);

        // names referenced from the export data (and the export's own name) go into the export-data name range
        // (AddExportName inserts at the end of that range, so the indices written below stay valid when AddExport adds
        // the export's own name)
        int pkgName = pkg.AddExportName(package);
        int assetName = pkg.AddExportName(worldName);

        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        // LevelStreaming slots: 0 WorldAsset, 4 LevelTransform, 7 bShouldBeVisible, 8 bShouldBeLoaded, 11 bShouldBlockOnLoad
        Unv.WriteHeader(w, new[] { 0, 4, 7, 8, 11 }.Select(i => new Unv.Slot(i, false)).ToList());
        w.Write(pkgName); w.Write(0); w.Write(assetName); w.Write(0); w.Write(0);   // FSoftObjectPath: package, asset, sub-path ""
        Unv.WriteHeader(w, new[] { 0, 1, 2 }.Select(i => new Unv.Slot(i, false)).ToList());   // FTransform: Rotation, Translation, Scale3D
        double h = yawDeg * Math.PI / 360;
        foreach (var v in new[] { 0, 0, Math.Sin(h), Math.Cos(h), xCm, yCm, zCm, 1, 1, 1 }) w.Write(v);
        w.Write((byte)1); w.Write((byte)1); w.Write((byte)1);
        w.Write(0);                                                                  // no object guid
        // LegacyPackageExports.cs: returns the package index (1-based); no object flags, not "not for server"
        int e = pkg.AddExport(classIdx, cdoIdx, world + 1, export, 0, 0, false, ms.ToArray()) - 1;
        pkg.SetExportDeps(e, [], [], [classIdx, cdoIdx], [world + 1]);

        var worldDeps = pkg.ExportDeps(world);
        string[] kinds = ["SBS", "CBS", "SBC", "CBC"];
        var lists = kinds.Select(k => worldDeps.Where(x => x.kind == k).Select(x => x.index).ToList()).ToArray();
        lists[1].Add(e + 1);                                                         // created before the World serializes
        pkg.SetExportDeps(world, lists[0], lists[1], lists[2], lists[3]);
        var nd = (byte[])wd.Clone();
        Array.Resize(ref nd, wd.Length + 4);
        BinaryPrimitives.WriteInt32LittleEndian(nd.AsSpan(18), had + 1);
        BinaryPrimitives.WriteInt32LittleEndian(nd.AsSpan(wd.Length), e + 1);
        pkg.SetExportData(world, nd);
        return e;
    }

    /// service-park-probe <legacy root>: the persistent level's header tables, the World export and one World Partition
    /// streaming export (entry fields, preload dependencies, who depends on it).
    public static int Probe(Options o)
    {
        var path = HostPaths.Resolve(o.Positional[0], Scenery.Persistent);
        var pkg = new LegacyPackage(path);
        foreach (var f in pkg.HeaderFieldNames.OrderBy(f => pkg.HeaderField(f))) Console.WriteLine($"  {f,-36} {pkg.HeaderField(f)}");
        Console.WriteLine($"exports {pkg.ExportCount}, imports {pkg.ImportCount}, header tail starts at {pkg.HeaderTailStart}");
        RoundTrip(pkg, path);
        Console.WriteLine("round trip: byte-exact");
        int world = Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportClass(e) == "World" && pkg.ExportOuter(e) == 0);
        int stream = Enumerable.Range(0, pkg.ExportCount).FirstOrDefault(e => pkg.ExportClass(e) is "WorldPartitionLevelStreamingDynamic" or "LevelStreamingAlwaysLoaded");
        string Ref(int i) => i > 0 ? $"export {i - 1} {pkg.ExportName(i - 1)} ({pkg.ExportClass(i - 1)})" : i < 0 ? $"import {-i - 1} {pkg.ImportName(-i - 1)}" : "null";
        var show = new List<int> { world, stream };
        show.AddRange(Enumerable.Range(0, pkg.ExportCount).Where(e => pkg.ExportClass(e) == "LevelStreamingAlwaysLoaded"));
        foreach (int e in show.Distinct())
        {
            var entry = pkg.ExportEntry(e);
            int I(int at) => BinaryPrimitives.ReadInt32LittleEndian(entry.AsSpan(at));
            Console.WriteLine($"export {e} {pkg.ExportName(e)} ({pkg.ExportClass(e)}): class {Ref(I(0))}, super {Ref(I(4))}, template {Ref(I(8))}, outer {Ref(I(12))}, " +
                              $"flags {pkg.ExportFlags(e):X}, data {pkg.GetExportData(e).Length} B");
            Console.WriteLine($"  bytes 44..96: {string.Join(" ", Enumerable.Range(0, 13).Select(k => I(44 + 4 * k)))}");
            foreach (var (kind, _, index) in pkg.ExportDeps(e)) Console.WriteLine($"  {kind} {Ref(index)}");
            var d = pkg.GetExportData(e);
            Console.WriteLine($"  data: {Convert.ToHexString(d.AsSpan(0, Math.Min(d.Length, 160)))}");
        }
        return 0;
    }
}
