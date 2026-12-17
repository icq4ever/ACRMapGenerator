using System.Numerics;

namespace AcrRef;

/// fork extension (IR stages): the native ground's classes by slope parted along smooth lines (smooth_borders = true in
/// [native_ground]). By whole triangles grass met dirt on a saw-toothed line, each tooth a terrain triangle. Here every
/// vertex has a slope (of its normal, averaged with its neighbours' slope_smooth times), and the triangles the class's
/// threshold runs through are cut along it. A patch of a class under min_patch_m2 goes to the class around it.
/// Only how the ground is drawn: the cuts lie in the triangles' own planes, the surface codes are the car's as before.
internal static partial class NativeGround
{
    /// A vertex whose slope is this near (degrees) to a threshold is on it: no slivers.
    const float SnapDeg = 0.4f;

    /// What [native_ground] says of the borders; null: by whole triangles, as without the key.
    sealed record Borders(int Smooth, double MinPatchM2);

    static Borders? BordersOf(Config cfg)
    {
        var t = Toml.Load(cfg.Path);
        t.Overlay("native_ground", "stage");
        var s = t["native_ground"];
        if (!s.TryGetValue("smooth_borders", out var on) || on is not true) return null;
        double Num(string key, double other) => s.TryGetValue(key, out var v) && v is double d ? d : other;
        return new Borders((int)Num("slope_smooth", 2), Num("min_patch_m2", 6));
    }

    /// Classify with the borders cut smooth.
    static SortedDictionary<(string cls, int variant), ProcMesh.Section> ClassifySmooth(Config cfg, ProcMesh.Section s, Borders how, Cover? cover = null)
    {
        // one place, one vertex: the collision mesh has a vertex per surface code
        var at = new Dictionary<Vector3, int>(); var id = new int[s.Pos.Count]; var first = new List<int>();
        for (int i = 0; i < id.Length; i++)
            if (!at.TryGetValue(s.Pos[i], out id[i])) { at[s.Pos[i]] = id[i] = first.Count; first.Add(i); }
        int n = first.Count;
        var near = new HashSet<int>[n]; for (int i = 0; i < n; i++) near[i] = new();
        var area = new double[n];
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            int p = (int)s.Idx[t], q = (int)s.Idx[t + 1], r = (int)s.Idx[t + 2];
            int a = id[p], b = id[q], c = id[r];
            near[a].Add(b); near[a].Add(c); near[b].Add(a); near[b].Add(c); near[c].Add(a); near[c].Add(b);
            double third = Vector3.Cross(s.Pos[q] - s.Pos[p], s.Pos[r] - s.Pos[p]).Length() / 2 / 1e4 / 3;
            area[a] += third; area[b] += third; area[c] += third;
        }
        var nrm = first.Select(i => s.Nrm[i]).ToArray();
        for (int k = 0; k < how.Smooth; k++)
        {
            var next = new Vector3[n];
            for (int i = 0; i < n; i++)
            {
                var sum = Vector3.Zero; foreach (int j in near[i]) sum += nrm[j];
                var v = nrm[i] + (near[i].Count > 0 ? sum / near[i].Count : Vector3.Zero);
                next[i] = v == Vector3.Zero ? nrm[i] : Vector3.Normalize(v);
            }
            nrm = next;
        }
        var steps = cfg.BySlope.Reverse().ToList();   // gentlest first
        float Limit(int k) => k < 0 ? float.MinValue : k < steps.Count ? (float)steps[k].SlopeDeg!.Value : float.MaxValue;
        var deg = nrm.Select(v => (float)(Math.Acos(Math.Clamp(Math.Abs(v.Z), 0, 1)) * 180 / Math.PI)).ToArray();
        for (int k = 0; k < steps.Count; k++)
        {
            float lim = Limit(k);
            Swallow(deg, near, area, how.MinPatchM2, d => d >= lim, lim - SnapDeg * 2);   // a speck of the class
            Swallow(deg, near, area, how.MinPatchM2, d => d < lim, lim + SnapDeg * 2);    // and a hole in it
            for (int i = 0; i < n; i++) if (MathF.Abs(deg[i] - lim) < SnapDeg) deg[i] = lim;
        }

        var w = new ProcMesh.Section(); w.Pos.AddRange(s.Pos); w.Nrm.AddRange(s.Nrm); w.Uv.AddRange(s.Uv);
        var cls = new List<Class>(); var made = new Dictionary<(int, int, int), uint>();
        uint Between(uint p, uint q, int k)
        {
            if (id[p] > id[q]) (p, q) = (q, p);   // the same point whichever triangle asks
            int i = id[p], j = id[q];
            if (made.TryGetValue((i, j, k), out uint known)) return known;
            float f = (Limit(k) - deg[i]) / (deg[j] - deg[i]);
            uint v = (uint)w.Pos.Count;
            w.Pos.Add(Vector3.Lerp(s.Pos[(int)p], s.Pos[(int)q], f));
            w.Nrm.Add(Vector3.Normalize(Vector3.Lerp(s.Nrm[(int)p], s.Nrm[(int)q], f)));
            w.Uv.Add(Vector2.Lerp(s.Uv[(int)p], s.Uv[(int)q], f));
            return made[(i, j, k)] = v;
        }
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            uint[] v = [s.Idx[t], s.Idx[t + 1], s.Idx[t + 2]]; var d = v.Select(i => deg[id[i]]).ToArray();
            float lo = d.Min(), hi = d.Max();
            for (int k = -1; k < steps.Count; k++)   // the part from threshold k (none: -1) to the next
            {
                float from = Limit(k), to = Limit(k + 1);
                if (hi < from || lo >= to || hi == from && lo < from) continue;   // touching a threshold from below: below it
                var part = new List<uint>(5);
                for (int e = 0; e < 3; e++)
                {
                    int g = (e + 1) % 3;
                    if (d[e] >= from && d[e] <= to) part.Add(v[e]);
                    foreach (int cut in d[e] < d[g] ? new[] { k, k + 1 } : [k + 1, k])
                        if (cut >= 0 && cut < steps.Count && (d[e] < Limit(cut) && d[g] > Limit(cut) || d[e] > Limit(cut) && d[g] < Limit(cut)))
                            part.Add(Between(v[e], v[g], cut));
                }
                for (int e = 1; e + 1 < part.Count; e++)
                {
                    w.Idx.Add(part[0]); w.Idx.Add(part[e]); w.Idx.Add(part[e + 1]);
                    cls.Add(k < 0 ? cfg.Classes[cfg.Default] : steps[k]);
                }
            }
        }
        if (cover is not null) ApplyCover(cfg, cover, w, cls);   // NativeGround.Cover.cs
        int tri = 0;
        return Split(w, (a, b, c) => { var x = cls[tri++]; return (x.Name, VariantAt(cfg, x, w, a, b, c)); });
    }

    /// The connected vertices for which `of` holds, where they cover under min m2 together, set to `to`.
    static void Swallow(float[] deg, HashSet<int>[] near, double[] area, double min, Func<float, bool> of, float to)
    {
        var seen = new bool[deg.Length]; var todo = new Stack<int>(); var small = new List<int>();
        for (int i = 0; i < deg.Length; i++)
        {
            if (seen[i] || !of(deg[i])) continue;
            var patch = new List<int>(); double sum = 0;
            seen[i] = true; todo.Push(i);
            while (todo.Count > 0)
            {
                int v = todo.Pop(); patch.Add(v); sum += area[v];
                foreach (int j in near[v]) if (!seen[j] && of(deg[j])) { seen[j] = true; todo.Push(j); }
            }
            if (sum < min) small.AddRange(patch);
        }
        foreach (int v in small) deg[v] = to;
    }

    /// The sections' normals as if they were one surface: each vertex's from all triangles at its place, whichever section
    /// they are in (sections that meet had each its own triangles only, so the light broke along their border).
    public static void Weld(IEnumerable<ProcMesh.Section> sections)
    {
        var list = sections.ToList(); var sum = new Dictionary<Vector3, Vector3>();
        foreach (var s in list)
            for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            {
                Vector3 a = s.Pos[(int)s.Idx[t]], b = s.Pos[(int)s.Idx[t + 1]], c = s.Pos[(int)s.Idx[t + 2]];
                var up = -Vector3.Cross(b - a, c - a);
                foreach (var p in new[] { a, b, c }) sum[p] = sum.GetValueOrDefault(p) + up;
            }
        foreach (var s in list)
            for (int i = 0; i < s.Pos.Count; i++)
                if (sum.TryGetValue(s.Pos[i], out var v) && v != Vector3.Zero) s.Nrm[i] = Vector3.Normalize(v);
    }
}
