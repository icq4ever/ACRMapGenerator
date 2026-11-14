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
        int used = Math.Min(n, trees.Count);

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

        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        w.Write(d, 0, tail.At);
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

        // properties: tree order is the instance order now, so both tables are the identity; the built bounds = root box
        int tables = 0;
        foreach (int at in IntArrays(outData, tail.At, n))
        {
            for (int k = 0; k < n; k++) BinaryPrimitives.WriteInt32LittleEndian(outData.AsSpan(at + 4 + 4 * k), k);
            tables++;
        }
        if (tables != 2) throw new InvalidDataException($"{t.Component}: found {tables} int32[{n}] permutation arrays, expected 2 (SortedInstances, InstanceReorderTable)");
        int boxes = ReplaceBox(outData, tail.At, OriginalBuiltBounds(d, tail), (rootLo, rootHi));
        pkg.SetExportData(e, outData);
        var lo3 = trees.Take(used).Aggregate(new Vector3(float.MaxValue), (a, x) => Vector3.Min(a, x.At));
        var hi3 = trees.Take(used).Aggregate(new Vector3(float.MinValue), (a, x) => Vector3.Max(a, x.At));
        Console.WriteLine($"trees: {used} of {trees.Count} trees into {t.Actor}.{t.Component} ({n} instances, {n - used} parked), " +
                          $"{nodes.Count} cluster nodes, {d.Length} -> {outData.Length} bytes");
        return (e, new JsonObject
        {
            ["component"] = $"{t.Actor}.{t.Component}", ["instances"] = n, ["trees"] = used, ["trees_given"] = trees.Count,
            ["parked"] = n - used, ["cluster_nodes"] = nodes.Count, ["tables_rewritten"] = tables, ["built_bounds_rewritten"] = boxes,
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

    /// Replaces each FBox3d (6 doubles: min xyz, max xyz) before `limit` that matches `old` within 1 cm. Returns how many.
    static int ReplaceBox(byte[] d, int limit, (Vector3 lo, Vector3 hi) old, (Vector3 lo, Vector3 hi) now)
    {
        int count = 0;
        for (int i = 0; i + 48 <= limit; i++)
        {
            double D(int k) => BinaryPrimitives.ReadDoubleLittleEndian(d.AsSpan(i + 8 * k));
            if (Math.Abs(D(0) - old.lo.X) > 1 || Math.Abs(D(1) - old.lo.Y) > 1 || Math.Abs(D(2) - old.lo.Z) > 1 ||
                Math.Abs(D(3) - old.hi.X) > 1 || Math.Abs(D(4) - old.hi.Y) > 1 || Math.Abs(D(5) - old.hi.Z) > 1) continue;
            double[] v = [now.lo.X, now.lo.Y, now.lo.Z, now.hi.X, now.hi.Y, now.hi.Z];
            for (int k = 0; k < 6; k++) BinaryPrimitives.WriteDoubleLittleEndian(d.AsSpan(i + 8 * k), v[k]);
            count++; i += 47;
        }
        return count;
    }
}
