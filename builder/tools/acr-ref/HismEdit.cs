using System.Buffers.Binary;
using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// (fork extension) Hierarchical instanced static mesh components in a legacy (retoc to-legacy) level package:
/// the host's PCG-stamped tree containers, refilled with a stage's own trees.
///
/// Export layout (verified on HISM_SM_SpruceWales0x in WalesS4HafrenSouth.umap, UE 5.6):
///   unversioned properties, among them SortedInstances / InstanceReorderTable (int32[N], tree order <-> instance
///   index, each the other's inverse), NumBuiltInstances, InstanceCountToRender, BuiltInstanceBounds (FBox3d, local)
///   ... int32 128, int32 N, N x FMatrix (double 4x4, rows X*s, Y*s, Z*s, translation; component space)   PerInstanceSMData
///   int32 4, int32 0 (PerInstanceSMCustomData, empty), int32 0
///   int32 64, int32 M, M x FClusterNode {f32 BoundMin[3], int FirstChild, f32 BoundMax[3], int LastChild,
///                                        int FirstInstance, int LastInstance, f32 MinScale[3], f32 MaxScale[3]}
///   Nodes in breadth-first order, children contiguous, leaves one instance each (children -1), instance indices in
///   tree order. The host trees: root -> 16 -> ... -> leaves.
///
///   hism-probe <legacy .umap> [--filter regex] [--hex a-b,...]   bulk-array headers of each HISM export
internal static class HismEdit
{
    public static int Probe(Options o)
    {
        var path = o.Positional.FirstOrDefault() ?? throw new ArgumentException("hism-probe <legacy .umap>");
        var pkg = new LegacyPackage(path);
        var rx = o.Filter is { } f ? new System.Text.RegularExpressions.Regex(f) : null;
        int shown = 0;
        for (int e = 0; e < pkg.ExportCount; e++)
        {
            if (pkg.ExportClass(e) != "HierarchicalInstancedStaticMeshComponent") continue;
            var name = pkg.ExportName(e);
            if (rx is not null && !rx.IsMatch(name)) continue;
            var d = pkg.GetExportData(e);
            int outer = pkg.ExportOuter(e);
            Console.WriteLine($"[{e}] {name} in {(outer > 0 ? pkg.ExportName(outer - 1) : "?")}: {d.Length} bytes");
            if (Locate(d) is { } t) Console.WriteLine($"     instances {t.N} @{t.At}, cluster nodes {t.Nodes} @{t.TreeAt}");
            if (o.Named.TryGetValue("hex", out var hx))
                foreach (var r in hx.Split(','))
                {
                    var ab = r.Split('-').Select(int.Parse).ToArray();
                    Console.WriteLine($"     hex {ab[0]}..{ab[1]}: {Convert.ToHexString(d.AsSpan(ab[0], ab[1] - ab[0]))}");
                }
            if (++shown >= (o.Limit ?? 3)) break;
        }
        return 0;
    }

    /// hism-fill-test <legacy .umap> <actor>/<component> <root x,y,z,yaw> <mesh ox,oy,oz,ex,ey,ez> <count>: Fill with
    /// `count` random trees in a 2 km square around the root, in memory (nothing written). For checking the edit.
    public static int FillTest(Options o)
    {
        var p = o.Positional;
        var pkg = new LegacyPackage(p[0]);
        float[] F(string s) => s.Split(',').Select(x => float.Parse(x, System.Globalization.CultureInfo.InvariantCulture)).ToArray();
        var tg = p[1].Split('/'); var r = F(p[2]); var m = F(p[3]);
        var t = new Target(tg[0], tg[1], new Vector3(r[0], r[1], r[2]), r[3], new Vector3(m[0], m[1], m[2]), new Vector3(m[3], m[4], m[5]));
        var rng = new Random(1);
        // <count> random trees, or a JSON file of [X, Y, Z cm, scale, yaw deg] in world UE space
        var trees = int.TryParse(p[4], out int count)
            ? Enumerable.Range(0, count).Select(_ => new Tree(t.RootLocation + new Vector3(rng.NextSingle() * 2e5f - 1e5f, rng.NextSingle() * 2e5f - 1e5f, 0),
                                                               0.6f, rng.NextSingle() * 360)).ToList()
            : JsonNode.Parse(File.ReadAllText(p[4]))!.AsArray().Select(x => x!.AsArray().Select(v => v!.GetValue<float>()).ToArray())
                .Select(a => new Tree(new Vector3(a[0], a[1], a[2]), a[3], a[4])).ToList();
        var (e, rep) = Fill(pkg, t, trees);
        Console.WriteLine(rep.ToJsonString());
        var d = pkg.GetExportData(e);
        Console.WriteLine(Locate(d) is { } tl ? $"re-located: {tl.N} instances, {tl.Nodes} nodes" : "re-locate FAILED");
        return 0;
    }

    internal sealed record Tail(int At, int N, int TreeAt, int Nodes);

    /// The PerInstanceSMData header: int32 128, int32 N, then the custom-data / flag gap and the cluster tree ending the export.
    internal static Tail? Locate(byte[] d)
    {
        for (int i = d.Length - 8; i >= 0; i--)
        {
            if (BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i)) != 128) continue;
            int n = BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i + 4));
            long gap = i + 8 + 128L * n;
            if (n <= 0 || gap + 20 > d.Length) continue;
            if (BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan((int)gap)) != 4 || BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan((int)gap + 4)) != 0) continue;
            int treeAt = (int)gap + 12;
            if (BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(treeAt)) != 64) continue;
            int m = BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(treeAt + 4));
            if (treeAt + 8 + 64L * m != d.Length) continue;
            return new Tail(i, n, treeAt, m);
        }
        return null;
    }

    /// One tree in world UE cm: base position, height scale (uniform), yaw in degrees.
    internal readonly record struct Tree(Vector3 At, float Scale, float YawDeg);

    internal sealed record Target(string Actor, string Component, Vector3 RootLocation, float RootYawDeg, Vector3 MeshOrigin, Vector3 MeshExtent);

    /// Refills the target HISM with the trees (at most its current instance count; the rest are parked as tiny copies of
    /// the first tree). Returns the component's export index and a report.
    internal static (int export, JsonObject report) Fill(LegacyPackage pkg, Target t, IReadOnlyList<Tree> trees)
    {
        int e = Enumerable.Range(0, pkg.ExportCount).Single(i => pkg.ExportClass(i) == "HierarchicalInstancedStaticMeshComponent"
                                                               && pkg.ExportName(i) == t.Component
                                                               && pkg.ExportOuter(i) > 0 && pkg.ExportName(pkg.ExportOuter(i) - 1) == t.Actor);
        var d = pkg.GetExportData(e);
        var tail = Locate(d) ?? throw new InvalidDataException($"{t.Component}: PerInstanceSMData / ClusterTree layout not found");
        int n = tail.N;
        if (trees.Count == 0) throw new ArgumentException("no trees");
        // layout guard: every original matrix has a (0, 0, 0, 1) last column and a uniform-ish positive scale
        for (int k = 0; k < n; k++)
        {
            int at = tail.At + 8 + 128 * k;
            double M(int i) => BinaryPrimitives.ReadDoubleLittleEndian(d.AsSpan(at + 8 * i));
            if (M(3) != 0 || M(7) != 0 || M(11) != 0 || M(15) != 1 || M(10) <= 0)
                throw new InvalidDataException($"{t.Component}: instance {k} is not a row-major FMatrix with translation in row 3");
        }
        // more trees than slots: the instance arrays grow (properties resized below); fewer: the rest are parked
        int n0 = n;
        n = Math.Max(n0, trees.Count);
        int used = trees.Count;

        // component space: inverse of the root's yaw rotation and location
        float ry = -t.RootYawDeg * MathF.PI / 180;
        Vector3 ToLocal(Vector3 w)
        {
            var p = w - t.RootLocation;
            return new Vector3(p.X * MathF.Cos(ry) - p.Y * MathF.Sin(ry), p.X * MathF.Sin(ry) + p.Y * MathF.Cos(ry), p.Z);
        }
        var inst = new List<(Vector3 pos, float s, float yaw)>(n);
        for (int k = 0; k < n; k++)
        {
            var tr = k < used ? trees[k] : trees[0] with { Scale = 1e-3f };
            inst.Add((ToLocal(tr.At), tr.Scale, tr.YawDeg - t.RootYawDeg));
        }
        // instance boxes (component space): the mesh box rotated in yaw (as its bounding circle in plan) and scaled
        float planR = MathF.Sqrt(t.MeshExtent.X * t.MeshExtent.X + t.MeshExtent.Y * t.MeshExtent.Y) + new Vector2(t.MeshOrigin.X, t.MeshOrigin.Y).Length();
        (Vector3 lo, Vector3 hi) Box(int k)
        {
            var (p, s, _) = inst[k];
            var lo = new Vector3(p.X - planR * s, p.Y - planR * s, p.Z + (t.MeshOrigin.Z - t.MeshExtent.Z) * s);
            var hi = new Vector3(p.X + planR * s, p.Y + planR * s, p.Z + (t.MeshOrigin.Z + t.MeshExtent.Z) * s);
            return (lo, hi);
        }

        // cluster tree, top down: each node splits its instances (sorted on the longest axis) into up to 16 parts
        var order = Enumerable.Range(0, n).ToArray();
        var nodes = new List<(int first, int last, int firstChild, int lastChild)>();
        var queue = new Queue<int>();
        nodes.Add((0, n - 1, -1, -1)); queue.Enqueue(0);
        while (queue.Count > 0)
        {
            int ni = queue.Dequeue();
            var (first, last, _, _) = nodes[ni];
            int count = last - first + 1;
            if (count == 1) continue;
            var lo = new Vector3(float.MaxValue); var hi = new Vector3(float.MinValue);
            for (int k = first; k <= last; k++) { lo = Vector3.Min(lo, inst[order[k]].pos); hi = Vector3.Max(hi, inst[order[k]].pos); }
            var ext = hi - lo;
            Func<int, float> key = ext.X >= ext.Y ? k => inst[k].pos.X : k => inst[k].pos.Y;
            Array.Sort(order, first, count, Comparer<int>.Create((a, b) => key(a).CompareTo(key(b))));
            int parts = Math.Min(16, count), fc = nodes.Count;
            for (int p = 0; p < parts; p++)
            {
                int a = first + (int)((long)count * p / parts), b = first + (int)((long)count * (p + 1) / parts) - 1;
                nodes.Add((a, b, -1, -1)); queue.Enqueue(nodes.Count - 1);
            }
            nodes[ni] = (first, last, fc, fc + parts - 1);
        }
        // breadth-first by construction (children appended in queue order), so child ranges are contiguous

        // properties: tree order is the instance order now, so both permutation tables become the identity (resized to
        // n), and NumBuiltInstances / InstanceCountToRender (the only other int32 == n0 outside them) become n
        var tableAt = IntArrays(d, tail.At, n0).ToList();
        if (tableAt.Count != 2) throw new InvalidDataException($"{t.Component}: found {tableAt.Count} int32[{n0}] permutation arrays, expected 2 (SortedInstances, InstanceReorderTable)");
        var counts = new List<int>();
        for (int i = 0; i + 4 <= tail.At; i++)
        {
            if (tableAt.Any(a => i >= a && i < a + 4 + 4 * n0)) continue;
            if (BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i)) == n0) counts.Add(i);
        }
        if (counts.Count != 2) throw new InvalidDataException($"{t.Component}: found {counts.Count} int32 == {n0} outside the tables, expected 2 (NumBuiltInstances, InstanceCountToRender)");
        var props = new MemoryStream();
        int pos = 0;
        foreach (var (at, isTable) in tableAt.Select(a => (a, true)).Concat(counts.Select(c => (c, false))).OrderBy(x => x.Item1))
        {
            props.Write(d, pos, at - pos);
            var b = new byte[4];
            BinaryPrimitives.WriteInt32LittleEndian(b, n); props.Write(b);
            if (isTable)
            {
                for (int k = 0; k < n; k++) { BinaryPrimitives.WriteInt32LittleEndian(b, k); props.Write(b); }
                pos = at + 4 + 4 * n0;
            }
            else pos = at + 4;
        }
        props.Write(d, pos, tail.At - pos);
        var propBytes = props.ToArray();
        int tables = tableAt.Count;

        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        w.Write(propBytes);
        w.Write(128); w.Write(n);
        foreach (int k in order)
        {
            var (p, s, yaw) = inst[k];
            float a = yaw * MathF.PI / 180, c = MathF.Cos(a) * s, sn = MathF.Sin(a) * s;
            double[] m = [c, sn, 0, 0, -sn, c, 0, 0, 0, 0, s, 0, p.X, p.Y, p.Z, 1];
            foreach (var v in m) w.Write(v);
        }
        w.Write(4); w.Write(0); w.Write(0);
        w.Write(64); w.Write(nodes.Count);
        Vector3 rootLo = default, rootHi = default;
        var nodeBoxes = new (Vector3 lo, Vector3 hi, float smin, float smax)[nodes.Count];
        for (int ni = nodes.Count - 1; ni >= 0; ni--)   // children come after their parent: fill bottom up
        {
            var (first, last, fc, lc) = nodes[ni];
            Vector3 lo, hi; float smin, smax;
            if (fc < 0) { (lo, hi) = Box(order[first]); smin = smax = inst[order[first]].s; }
            else
            {
                lo = new Vector3(float.MaxValue); hi = new Vector3(float.MinValue); smin = float.MaxValue; smax = float.MinValue;
                for (int ci = fc; ci <= lc; ci++)
                {
                    lo = Vector3.Min(lo, nodeBoxes[ci].lo); hi = Vector3.Max(hi, nodeBoxes[ci].hi);
                    smin = Math.Min(smin, nodeBoxes[ci].smin); smax = Math.Max(smax, nodeBoxes[ci].smax);
                }
            }
            nodeBoxes[ni] = (lo, hi, smin, smax);
        }
        for (int ni = 0; ni < nodes.Count; ni++)
        {
            var (first, last, fc, lc) = nodes[ni];
            var (lo, hi, smin, smax) = nodeBoxes[ni];
            w.Write(lo.X); w.Write(lo.Y); w.Write(lo.Z); w.Write(fc);
            w.Write(hi.X); w.Write(hi.Y); w.Write(hi.Z); w.Write(lc);
            w.Write(first); w.Write(last);
            w.Write(smin); w.Write(smin); w.Write(smin); w.Write(smax); w.Write(smax); w.Write(smax);
            if (ni == 0) { rootLo = lo; rootHi = hi; }
        }
        var outData = ms.ToArray();

        // the built bounds = the root box
        var oldBuilt = OriginalBuiltBounds(d, tail);
        int boxes = ReplaceBox(outData, propBytes.Length, oldBuilt, (rootLo, rootHi));
        int cached = ReplaceCachedBounds(outData, propBytes.Length, oldBuilt, (rootLo, rootHi), t);
        if (boxes != 1) throw new InvalidDataException($"{t.Component}: BuiltInstanceBounds matched {boxes} times, expected 1");
        if (IntArrays(outData, propBytes.Length, n).Count() != 2) throw new InvalidDataException($"{t.Component}: permutation tables damaged by the bounds edits");
        if (cached != 3) throw new InvalidDataException($"{t.Component}: found {cached} CachedBounds values, expected 3 (2 world, 1 local)");
        pkg.SetExportData(e, outData);
        bool untagged = ClearTag(pkg, pkg.ExportOuter(e) - 1, "ServicePark");
        var lo3 = trees.Take(used).Aggregate(new Vector3(float.MaxValue), (a, x) => Vector3.Min(a, x.At));
        var hi3 = trees.Take(used).Aggregate(new Vector3(float.MinValue), (a, x) => Vector3.Max(a, x.At));
        Console.WriteLine($"trees: {used} of {trees.Count} trees into {t.Actor}.{t.Component} ({n} instances, {n - used} parked), " +
                          $"{nodes.Count} cluster nodes, {d.Length} -> {outData.Length} bytes");
        return (e, new JsonObject
        {
            ["component"] = $"{t.Actor}.{t.Component}", ["instances"] = n, ["host_instances"] = n0, ["trees"] = used, ["trees_given"] = trees.Count,
            ["parked"] = n - used, ["cluster_nodes"] = nodes.Count, ["tables_rewritten"] = tables, ["built_bounds_rewritten"] = boxes,
            ["cached_bounds_rewritten"] = cached, ["service_park_tag_removed"] = untagged,
            ["world_min_cm"] = $"{lo3.X:0},{lo3.Y:0},{lo3.Z:0}", ["world_max_cm"] = $"{hi3.X:0},{hi3.Y:0},{hi3.Z:0}",
        });
    }

    /// Offsets (before `limit`) of int32 count n followed by a permutation of 0..n-1.
    static IEnumerable<int> IntArrays(byte[] d, int limit, int n)
    {
        for (int i = 0; i + 4 + 4L * n <= limit; i++)
        {
            if (BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i)) != n) continue;
            var seen = new bool[n]; bool ok = true;
            for (int k = 0; k < n && ok; k++)
            {
                int v = BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i + 4 + 4 * k));
                ok = v >= 0 && v < n && !seen[v]; if (ok) seen[v] = true;
            }
            if (ok) { yield return i; i += 4 * n; }
        }
    }

    /// The host's BuiltInstanceBounds = the original root cluster node's box (floats), stored as doubles in the properties.
    static (Vector3 lo, Vector3 hi) OriginalBuiltBounds(byte[] d, Tail tail)
    {
        int r = tail.TreeAt + 8;
        float F(int o) => BinaryPrimitives.ReadSingleLittleEndian(d.AsSpan(r + o));
        return (new Vector3(F(0), F(4), F(8)), new Vector3(F(16), F(20), F(24)));
    }

    /// The host's PCG stamps carry the actor tag "ServicePark" (the game may switch such actors off on a stage): an actor
    /// whose Tags array is exactly [tag] gets an empty array (TArray&lt;FName&gt; int32 1, FName {index, 0} -> int32 0).
    static bool ClearTag(LegacyPackage pkg, int actor, string tag)
    {
        int ni = pkg.Names.ToList().IndexOf(tag);
        if (ni < 0) return false;
        var d = pkg.GetExportData(actor);
        var hits = new List<int>();
        for (int i = 0; i + 12 <= d.Length; i++)
            if (BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i)) == 1 && BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i + 4)) == ni &&
                BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(i + 8)) == 0) hits.Add(i);
        if (hits.Count != 1) throw new InvalidDataException($"{pkg.ExportName(actor)}: {hits.Count} candidate Tags arrays [{tag}], expected 1");
        int at = hits[0];
        var o = new byte[d.Length - 8];
        d.AsSpan(0, at).CopyTo(o);
        BinaryPrimitives.WriteInt32LittleEndian(o.AsSpan(at), 0);
        d.AsSpan(at + 12).CopyTo(o.AsSpan(at + 4));
        pkg.SetExportData(actor, o);
        return true;
    }

    /// CachedBounds[3] (UE 5.6 USceneComponent, FBoxSphereBounds = 7 doubles: origin, extent, radius): two world-space
    /// values and one component-space value, kept with a transform hash. The renderer culls the component with them, so
    /// left alone they keep the refilled trees culled at the host's original spot. Recognised by the old built bounds:
    /// the local one equals them as centre/extent; the world ones share their Z extent (the root only yaws).
    static int ReplaceCachedBounds(byte[] d, int limit, (Vector3 lo, Vector3 hi) old, (Vector3 lo, Vector3 hi) now, Target t)
    {
        Vector3 oc = (old.lo + old.hi) / 2, oe = (old.hi - old.lo) / 2;
        Vector3 nc = (now.lo + now.hi) / 2, ne = (now.hi - now.lo) / 2;
        // world box: the 8 corners of the new local box, yawed and moved by the root
        float a = t.RootYawDeg * MathF.PI / 180;
        var wlo = new Vector3(float.MaxValue); var whi = new Vector3(float.MinValue);
        for (int k = 0; k < 8; k++)
        {
            var p = new Vector3((k & 1) != 0 ? now.hi.X : now.lo.X, (k & 2) != 0 ? now.hi.Y : now.lo.Y, (k & 4) != 0 ? now.hi.Z : now.lo.Z);
            var w = new Vector3(p.X * MathF.Cos(a) - p.Y * MathF.Sin(a), p.X * MathF.Sin(a) + p.Y * MathF.Cos(a), p.Z) + t.RootLocation;
            wlo = Vector3.Min(wlo, w); whi = Vector3.Max(whi, w);
        }
        Vector3 wc = (wlo + whi) / 2, we = (whi - wlo) / 2;
        int count = 0;
        for (int i = 0; i + 56 <= limit; i++)
        {
            double D(int k) => BinaryPrimitives.ReadDoubleLittleEndian(d.AsSpan(i + 8 * k));
            double ex = D(3), ey = D(4), ez = D(5), r = D(6);
            if (!(ex > 0 && ey > 0 && Math.Abs(ez - oe.Z) <= 1) || !double.IsFinite(D(0) + D(1) + D(2))) continue;
            double len = Math.Sqrt(ex * ex + ey * ey + ez * ez);
            if (!(r >= len * 0.5 && r <= len * 1.5)) continue;
            bool local = Math.Abs(D(0) - oc.X) < 1 && Math.Abs(D(1) - oc.Y) < 1 && Math.Abs(D(2) - oc.Z) < 1 &&
                         Math.Abs(ex - oe.X) < 1 && Math.Abs(ey - oe.Y) < 1;
            var (c, e) = local ? (nc, ne) : (wc, we);
            double[] v = [c.X, c.Y, c.Z, e.X, e.Y, e.Z, e.Length()];
            for (int k = 0; k < 7; k++) BinaryPrimitives.WriteDoubleLittleEndian(d.AsSpan(i + 8 * k), v[k]);
            count++; i += 55;
        }
        return count;
    }

    /// Replaces each FBox3d (6 doubles: min xyz, max xyz) before `limit` that matches `old` within 1 cm. Returns how many.
    static int ReplaceBox(byte[] d, int limit, (Vector3 lo, Vector3 hi) old, (Vector3 lo, Vector3 hi) now)
    {
        int count = 0;
        for (int i = 0; i + 48 <= limit; i++)
        {
            double D(int k) => BinaryPrimitives.ReadDoubleLittleEndian(d.AsSpan(i + 8 * k));
            // written as "all within 1 cm" so a NaN (any unaligned window over int data can read as one) never matches
            if (!(Math.Abs(D(0) - old.lo.X) <= 1 && Math.Abs(D(1) - old.lo.Y) <= 1 && Math.Abs(D(2) - old.lo.Z) <= 1 &&
                  Math.Abs(D(3) - old.hi.X) <= 1 && Math.Abs(D(4) - old.hi.Y) <= 1 && Math.Abs(D(5) - old.hi.Z) <= 1)) continue;
            double[] v = [now.lo.X, now.lo.Y, now.lo.Z, now.hi.X, now.hi.Y, now.hi.Z];
            if (Environment.GetEnvironmentVariable("ACRREF_DEBUG") is not null)
                Console.WriteLine($"  box @{i}: {string.Join(",", Enumerable.Range(0, 6).Select(k => D(k).ToString("0.##")))}");
            for (int k = 0; k < 6; k++) BinaryPrimitives.WriteDoubleLittleEndian(d.AsSpan(i + 8 * k), v[k]);
            count++; i += 47;
        }
        return count;
    }
}
