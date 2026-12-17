using System.IO.Compression;
using System.Numerics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages, ACRMapGenerator): the native ground's classes from a land cover map (`land_cover` in
/// [native_ground], the IR's render/land_cover/manifest.json): a field, a meadow or a forest floor each in its own
/// texture. Only what the surface code and the slope leave to the default class is asked of the map; without the key or
/// the file nothing changes.
/// The borders run through the triangles, not along their sides: each vertex has, for every class, how far (m) the
/// class's nearest cell is, and the class that is nearest has the ground. The classes are cut off one after another, each
/// where it is nearer than all that come after it, and a cut on a triangle's side is the same point for both triangles.
/// Only how the ground is drawn, as NativeGround.Borders.cs.
internal static partial class NativeGround
{
    /// How far (m) a class's cells are looked for: more than the longest triangle side within the IR's corridor.
    const int CoverReachM = 12;
    /// A vertex whose two nearest classes are this near (m) to each other is on their border: no slivers.
    const float CoverSnapM = 0.05f;

    /// A class raster in the IR's frame: row 0 the north edge (min_z), a byte per cell, its class's place in Names ("": the
    /// default). Outside the grid a point takes the cell at the rim.
    internal sealed record Cover(string[] Names, byte[] Cells, int W, int H, double MinX, double MinZ, double CellM, Func<Vector3, (double x, double z)> ToIr)
    {
        public static string ManifestIn(string irDir) => Path.Combine(irDir, "render", "land_cover", "manifest.json");

        /// The map; anything wrong with its files is an InvalidDataException that names the manifest.
        public static Cover Load(string manifest, Func<Vector3, (double x, double z)> toIr)
        {
            try { return Read(manifest, toIr); }
            catch (Exception e) when (e is JsonException or IOException or UnauthorizedAccessException) { throw new InvalidDataException($"{manifest}: {e.Message}", e); }
            catch (InvalidDataException e) when (!e.Message.StartsWith(manifest, StringComparison.Ordinal)) { throw new InvalidDataException($"{manifest}: the grid is not gzip: {e.Message}", e); }
        }

        static Cover Read(string manifest, Func<Vector3, (double x, double z)> toIr)
        {
            var j = JsonNode.Parse(File.ReadAllText(manifest)) as JsonObject ?? throw new InvalidDataException($"{manifest}: not a JSON object");
            T As<T>(JsonNode? v, string key) => v is null ? throw new InvalidDataException($"{manifest}: no {key}") : v is JsonValue x && x.TryGetValue(out T? t) ? t
                : throw new InvalidDataException($"{manifest}: {key}: {v.ToJsonString()} is not {(typeof(T) == typeof(int) ? "a whole number" : typeof(T) == typeof(double) ? "a number" : "a text")}");
            T Get<T>(string key) => As<T>(j[key], key);
            if (Get<string>("schema") is var schema && schema != "land_cover/1") throw new InvalidDataException($"{manifest}: schema {schema} (expected land_cover/1)");
            var names = (j["classes"] as JsonArray ?? throw new InvalidDataException($"{manifest}: no classes")).Select((x, i) => As<string>(x, $"classes[{i}]")).ToArray();
            int w = Get<int>("width"), h = Get<int>("height"); double cell = Get<double>("cell_m");
            if (w < 1 || h < 1 || !(cell > 0) || (long)w * h > Array.MaxLength) throw new InvalidDataException($"{manifest}: {w} x {h} cells of {cell} m");
            var cells = new byte[w * h];
            using (var grid = new GZipStream(File.OpenRead(Path.Combine(Path.GetDirectoryName(manifest)!, Get<string>("grid"))), CompressionMode.Decompress))
                if (grid.ReadAtLeast(cells, cells.Length, false) < cells.Length || grid.ReadByte() >= 0)
                    throw new InvalidDataException($"{manifest}: the grid does not hold {w} x {h} cells");
            if (cells.Max() is var top && top >= names.Length) throw new InvalidDataException($"{manifest}: a cell of class {top}, {names.Length} classes");
            return new Cover(names, cells, w, h, Get<double>("min_x"), Get<double>("min_z"), cell, toIr);
        }

        /// The map's classes the config does not have: drawn as the default.
        public string[] Unknown(Config cfg) => Names.Where(n => n.Length > 0 && !cfg.Classes.ContainsKey(n)).ToArray();
    }

    /// Whether a value of land_cover asks for the map: true, a number but 0, or "on" / "true" (the spec's values, in any
    /// case); a text that is neither those nor "off" / "false" is refused.
    static bool CoverOn(string path, object? v) => (v is string s ? s.ToLowerInvariant() : v) switch
    {
        null or false or 0.0 or "" or "0" or "off" or "false" => false,
        true or double or "1" or "on" or "true" => true,
        _ => throw new ArgumentException($"{path}: land_cover = {v} is neither on nor off"),
    };

    /// The default class's triangles of w given the map's classes, cut along their borders (cls: a class per triangle).
    internal static void ApplyCover(Config cfg, Cover cover, ProcMesh.Section w, List<Class> cls)
    {
        var def = cfg.Classes[cfg.Default];
        // several of the map's classes may be one here; one the config does not have is the default
        var of = cover.Names.Select(n => cfg.Classes.GetValueOrDefault(n) ?? def).ToArray();
        var list = cover.Cells.Distinct().Select(b => of[b]).Distinct().OrderBy(c => c == def).ThenBy(c => c.Name, StringComparer.Ordinal).ToList();
        if (list.Count == 1 && list[0] == def) return;
        int m = list.Count; var place = of.Select(c => list.IndexOf(c)).ToArray();

        var at = new Dictionary<Vector3, int>(); var id = new List<int>(w.Pos.Count); var first = new List<int>();
        int Id(int i) { if (!at.TryGetValue(w.Pos[i], out int k)) { at[w.Pos[i]] = k = first.Count; first.Add(i); } return k; }
        for (int i = 0; i < w.Pos.Count; i++) id.Add(Id(i));
        var f = Distances(cover, place, m, first.Select(i => cover.ToIr(w.Pos[i])).ToArray());
        f = Smoothed(f, w.Idx.Select(i => id[(int)i]).ToList());
        var far = f.ToList();   // grows with the cuts' vertices

        // how much nearer class k is than every class after it: the same for a vertex whichever triangle asks
        float Lead(int v, int k)
        {
            float next = float.MinValue; for (int j = k + 1; j < m; j++) next = MathF.Max(next, -far[v][j]);
            float g = -far[v][k] - next; return k == m - 1 ? 1 : MathF.Abs(g) < CoverSnapM ? 0 : g;
        }
        var made = new Dictionary<(int, int, int), uint>(); var on = new Dictionary<(int, int), uint>();   // on: the cut on a side
        uint Between(uint p, uint q, int k)
        {
            if (id[(int)p] > id[(int)q]) (p, q) = (q, p);
            int i = id[(int)p], j = id[(int)q];
            if (made.TryGetValue((i, j, k), out uint known)) return known;
            float a = Lead(i, k), t = a / (a - Lead(j, k)); uint v = (uint)w.Pos.Count;
            w.Pos.Add(Vector3.Lerp(w.Pos[(int)p], w.Pos[(int)q], t));
            w.Nrm.Add(Vector3.Normalize(Vector3.Lerp(w.Nrm[(int)p], w.Nrm[(int)q], t)));
            w.Uv.Add(Vector2.Lerp(w.Uv[(int)p], w.Uv[(int)q], t));
            id.Add(far.Count); far.Add(far[i].Zip(far[j], (x, y) => x + (y - x) * t).ToArray());
            on.TryAdd((i, j), v); return made[(i, j, k)] = v;
        }
        var parts = new List<(List<uint> part, Class c)>(cls.Count);
        void Fan(List<uint> part, Class c) { if (part.Count > 2) parts.Add((part, c)); }
        int Nearest(int v) { int b = 0; for (int j = 1; j < m; j++) if (far[v][j] < far[v][b]) b = j; return b; }
        var todo = new Stack<(List<uint> part, int k)>();   // a piece, and the first class not yet cut off it
        for (int t = 0; t + 2 < w.Idx.Count; t += 3)
        {
            var part = new List<uint> { w.Idx[t], w.Idx[t + 1], w.Idx[t + 2] };
            if (cls[t / 3] != def) { Fan(part, cls[t / 3]); continue; }
            int n0 = Nearest(id[(int)part[0]]);
            if (n0 == Nearest(id[(int)part[1]]) && n0 == Nearest(id[(int)part[2]])) { Fan(part, list[n0]); continue; }
            todo.Push((part, 0));
            while (todo.TryPop(out var piece))
            {
                part = piece.part;
                for (int k = piece.k; k < m && part.Count > 2; k++)
                {
                    var g = part.Select(v => Lead(id[(int)v], k)).ToArray();
                    if (g.All(x => x <= 0)) continue;
                    if (g.All(x => x >= 0)) { Fan(part, list[k]); break; }
                    // what an earlier cut left may have the class at two places: one cut would draw the ground between
                    // them twice, so it is cut triangle by triangle (a triangle's border has only two ends)
                    if (Enumerable.Range(0, part.Count).Count(e => g[e] == 0 || g[e] * g[(e + 1) % part.Count] < 0) > 2)
                    {
                        for (int e = 1; e + 1 < part.Count; e++) todo.Push(([part[0], part[e], part[e + 1]], k));
                        break;
                    }
                    List<uint> mine = new(5), rest = new(5);
                    for (int e = 0; e < part.Count; e++)
                    {
                        int h = (e + 1) % part.Count;
                        if (g[e] >= 0) mine.Add(part[e]);
                        if (g[e] <= 0) rest.Add(part[e]);
                        if (g[e] * g[h] < 0) { uint c = Between(part[e], part[h], k); mine.Add(c); rest.Add(c); }
                    }
                    Fan(mine, list[k]); part = rest;
                }
            }
        }
        // a side cut for the piece across it (a third class there, or the slope's classes) takes the same point here
        w.Idx.Clear(); cls.Clear();
        void Side(List<uint> ring, uint a, uint b)
        {
            int i = id[(int)a], j = id[(int)b];
            if (i != j && on.TryGetValue(i < j ? (i, j) : (j, i), out uint c)) { Side(ring, a, c); Side(ring, c, b); } else ring.Add(a);
        }
        float Least(List<uint> r, int s)   // the smallest triangle of the fan from s
        {
            float least = float.MaxValue; Vector3 P(int e) => w.Pos[(int)r[(s + e) % r.Count]];
            for (int e = 1; e + 1 < r.Count; e++) least = MathF.Min(least, Vector3.Cross(P(e) - P(0), P(e + 1) - P(0)).LengthSquared());
            return least;
        }
        foreach (var (part, c) in parts)
        {
            var ring = new List<uint>(part.Count); for (int e = 0; e < part.Count; e++) Side(ring, part[e], part[(e + 1) % part.Count]);
            int s = ring.Count > 3 ? Enumerable.Range(0, ring.Count).MaxBy(x => Least(ring, x)) : 0;
            for (int e = 1; e + 1 < ring.Count; e++) { w.Idx.Add(ring[s]); w.Idx.Add(ring[(s + e) % ring.Count]); w.Idx.Add(ring[(s + e + 1) % ring.Count]); cls.Add(c); }
        }
    }

    /// For each point and class, how far (m, at most CoverReachM) the class's nearest cell is: between the four cells around it.
    static float[][] Distances(Cover c, int[] place, int m, (double x, double z)[] at)
    {
        int reach = (int)Math.Ceiling(CoverReachM / c.CellM); float cap = CoverReachM;
        var d = at.Select(_ => new float[m]).ToArray();
        for (int k = 0; k < m; k++)
        {
            // how many rows away the class is in each cell's column, then across the columns around a cell
            var up = new ushort[c.Cells.Length]; int kk = k;
            Parallel.For(0, c.W, x =>
            {
                int run = reach + 1;
                for (int y = 0; y < c.H; y++) { run = place[c.Cells[y * c.W + x]] == kk ? 0 : Math.Min(run + 1, reach + 1); up[y * c.W + x] = (ushort)run; }
                run = reach + 1;
                for (int y = c.H - 1; y >= 0; y--) { run = up[y * c.W + x] == 0 ? 0 : Math.Min(run + 1, reach + 1); if (run < up[y * c.W + x]) up[y * c.W + x] = (ushort)run; }
            });
            float Cell(int x, int y)
            {
                x = Math.Clamp(x, 0, c.W - 1); y = Math.Clamp(y, 0, c.H - 1); int best = int.MaxValue;
                for (int i = Math.Max(0, x - reach); i <= Math.Min(c.W - 1, x + reach); i++)
                { int v = up[y * c.W + i]; if (v <= reach) best = Math.Min(best, v * v + (i - x) * (i - x)); }
                return best == int.MaxValue ? cap : Math.Min(cap, (float)(Math.Sqrt(best) * c.CellM));
            }
            Parallel.For(0, at.Length, i =>
            {
                double gx = (at[i].x - c.MinX) / c.CellM - 0.5, gy = (at[i].z - c.MinZ) / c.CellM - 0.5;
                int x = (int)Math.Floor(gx), y = (int)Math.Floor(gy); float fx = (float)(gx - x), fy = (float)(gy - y);
                d[i][kk] = (Cell(x, y) * (1 - fx) + Cell(x + 1, y) * fx) * (1 - fy) + (Cell(x, y + 1) * (1 - fx) + Cell(x + 1, y + 1) * fx) * fy;
            });
        }
        return d;
    }

    /// Each vertex's distances averaged once with its neighbours': the cells' steps taken out of the borders.
    static float[][] Smoothed(float[][] f, List<int> idx)
    {
        int n = f.Length, m = n > 0 ? f[0].Length : 0; var near = new HashSet<int>[n]; for (int i = 0; i < n; i++) near[i] = new(8);
        for (int t = 0; t + 2 < idx.Count; t += 3)
            for (int e = 0; e < 3; e++) { near[idx[t + e]].Add(idx[t + (e + 1) % 3]); near[idx[t + (e + 1) % 3]].Add(idx[t + e]); }
        var s = new float[n][];
        Parallel.For(0, n, i =>
        {
            var v = new float[m];
            foreach (int j in near[i].Order()) for (int k = 0; k < m; k++) v[k] += f[j][k];
            for (int k = 0; k < m; k++) v[k] = near[i].Count > 0 ? (f[i][k] + v[k] / near[i].Count) / 2 : f[i][k];
            s[i] = v;
        });
        return s;
    }
}
