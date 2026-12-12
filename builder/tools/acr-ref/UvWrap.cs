using System.Numerics;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension, IR stages (Ir.FromProducer) with [textured] uv_wrap_repeats in config/visuals.toml: the tiling
/// sections' UVs kept near zero. A ProceduralMeshComponent hands its UVs to the GPU as 16-bit floats, whatever the export
/// holds: their step grows with the value (1/2 at 512-1024 repeats), so a ground projected from world positions (3 km at
/// 4 m a repeat = 750) and a road measured from the start (16 km at 3.84 m = 4200) are drawn with their vertices' UVs
/// rounded to metres, as long streaks. Here each triangle's UVs lose a whole number of texture repeats, which the texture
/// does not show, so that they stay within about uv_wrap_repeats / 2; a vertex on the border between two shifts is
/// copied. Shifts are multiples of uv_wrap_repeats (16), so a material that samples at a half, a quarter ... of the UV
/// meets itself at the borders too. Positions, normals and tangents are copied as they are.
///   UV0: both axes. UV1..UV3 (the road's): V only, as their U runs across the road (0..1 edge to edge, the trajectory)
///   and is no tiling coordinate; UV2 / UV3 (road_traj_along_m a repeat) by uv_wrap_trajectory_repeats.
/// Without the key, or for DR2 stages, nothing changes.
internal static class UvWrap
{
    /// The largest step two neighbouring UVs may be apart by rounding, in repeats, for the cell check: 1/64, the 16-bit
    /// float's step below 32 (6 cm on a 4 m texture).
    const float MaxStep = 1f / 64;

    static bool On(bool producer, Toml cfg) => producer && cfg["textured"].ContainsKey("uv_wrap_repeats");

    /// The sections drawn with tiling textures: the box-projected ones, the ground, the road and its other looks.
    static bool Tiles(ProcMesh.Section s, string name) =>
        s.BoxRepeatCm is not null || name is "road" or "vista" || name.StartsWith("terrain") || name.StartsWith("road:") || name.StartsWith("ground:");

    /// Wraps the tiling sections, in place. Called before the objects (their room in the export counts the copies) and on
    /// the finished list: wrapped triangles stay as they are. Returns what it did for the build report, or null.
    public static JsonObject? Apply(bool producer, Toml cfg, IReadOnlyList<ProcMesh.Section> sections, JsonArray names)
    {
        if (!On(producer, cfg)) return null;
        float rep = (float)cfg.Num("textured", "uv_wrap_repeats"), traj = (float)cfg.Num("textured", "uv_wrap_trajectory_repeats");
        long before = 0, added = 0; int n = 0;
        for (int i = 0; i < sections.Count; i++)
        {
            if (!Tiles(sections[i], names[i]!.GetValue<string>())) continue;
            n++; before += sections[i].Pos.Count; added += Wrap(sections[i], rep, traj);
        }
        return new JsonObject { ["repeats"] = rep, ["trajectory_repeats"] = traj, ["sections"] = n, ["vertices"] = before, ["vertices_copied"] = added };
    }

    /// One section's triangles shifted; returns the vertices copied. The first triangle at a vertex sets its shift in
    /// place; a triangle with another shift takes a copy.
    public static int Wrap(ProcMesh.Section s, float rep, float traj)
    {
        int n0 = s.Pos.Count;
        if (s.Uv.Count != n0 || n0 == 0) return 0;
        bool u1 = s.Uv1.Count == n0, u2 = s.Uv2.Count == n0, u3 = s.Uv3.Count == n0,
             nrm = s.Nrm.Count == n0, tan = s.Tan.Count == n0, flip = s.TanFlip.Count == n0, col = s.Colors.Count == n0;
        var (o0, o1, o2, o3) = (s.Uv.ToArray(), u1 ? s.Uv1.ToArray() : [], u2 ? s.Uv2.ToArray() : [], u3 ? s.Uv3.ToArray() : []);
        var first = new Shift[n0]; var set = new bool[n0];
        var copies = new Dictionary<(uint v, Shift k), uint>();
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            uint a = s.Idx[t], b = s.Idx[t + 1], c = s.Idx[t + 2];
            int Steps(float x, float y, float z, float by) => (int)MathF.Round((x + y + z) / 3 / by);
            var k = new Shift(Steps(o0[a].X, o0[b].X, o0[c].X, rep), Steps(o0[a].Y, o0[b].Y, o0[c].Y, rep),
                              u1 ? Steps(o1[a].Y, o1[b].Y, o1[c].Y, rep) : 0,
                              u2 ? Steps(o2[a].Y, o2[b].Y, o2[c].Y, traj) : 0, u3 ? Steps(o3[a].Y, o3[b].Y, o3[c].Y, traj) : 0);
            for (int j = 0; j < 3; j++)
            {
                uint v = s.Idx[t + j];
                if (set[v] && first[v] == k) continue;
                if (!set[v])
                {
                    set[v] = true; first[v] = k;
                    s.Uv[(int)v] = o0[v] - new Vector2(k.U0, k.V0) * rep;
                    if (u1) s.Uv1[(int)v] = o1[v] - new Vector2(0, k.V1 * rep);
                    if (u2) s.Uv2[(int)v] = o2[v] - new Vector2(0, k.V2 * traj);
                    if (u3) s.Uv3[(int)v] = o3[v] - new Vector2(0, k.V3 * traj);
                    continue;
                }
                if (!copies.TryGetValue((v, k), out var nv))
                {
                    copies[(v, k)] = nv = (uint)s.Pos.Count;
                    s.Pos.Add(s.Pos[(int)v]); s.Uv.Add(o0[v] - new Vector2(k.U0, k.V0) * rep);
                    if (nrm) s.Nrm.Add(s.Nrm[(int)v]);
                    if (tan) s.Tan.Add(s.Tan[(int)v]);
                    if (flip) s.TanFlip.Add(s.TanFlip[(int)v]);
                    if (col) s.Colors.Add(s.Colors[(int)v]);
                    if (u1) s.Uv1.Add(o1[v] - new Vector2(0, k.V1 * rep));
                    if (u2) s.Uv2.Add(o2[v] - new Vector2(0, k.V2 * traj));
                    if (u3) s.Uv3.Add(o3[v] - new Vector2(0, k.V3 * traj));
                }
                s.Idx[t + j] = nv;
            }
        }
        return copies.Count;
    }

    /// A triangle's shift per wrapped coordinate, in steps of its repeats.
    readonly record struct Shift(int U0, int V0, int V1, int V2, int V3);

    /// A section's triangles, and those whose UV0 the 16-bit float rounds in steps over MaxStep. A triangle larger than
    /// the wrap reaches further out, but there a step is nothing to its size.
    internal static (int triangles, int coarse) Coarse(ProcMesh.Section s)
    {
        static float Far(Vector2 p) => MathF.Max(MathF.Abs(p.X), MathF.Abs(p.Y));
        var uv = CollectionsMarshal.AsSpan(s.Uv);
        var idx = CollectionsMarshal.AsSpan(s.Idx);
        int bad = 0;
        for (int t = 0; t + 2 < idx.Length; t += 3)
        {
            Vector2 a = uv[(int)idx[t]], b = uv[(int)idx[t + 1]], c = uv[(int)idx[t + 2]];
            float step = Step(MathF.Max(Far(a), MathF.Max(Far(b), Far(c))));
            if (step > MaxStep && step > MathF.Max(Far(b - a), MathF.Max(Far(c - a), Far(c - b))) / 64) bad++;
        }
        return (idx.Length / 3, bad);
    }

    /// The 16-bit float's step at a value.
    static float Step(float x) => x == 0 ? 0 : MathF.ScaleB(1, MathF.ILogB(x) - 10);

    /// stage-check (the sections as read back from the cell): the tiling ones hold UVs the GPU's 16-bit floats draw
    /// without streaks.
    public static void Check(IReadOnlyList<ProcMesh.Section> sections, IReadOnlyList<string>? names, JsonNode? visualsReport, Action<bool, string> check)
    {
        if (visualsReport?["uv_wrap"] is null || names is null) return;
        long n = 0, bad = 0; int secs = 0;
        for (int i = 0; i < sections.Count && i < names.Count; i++)
        {
            if (!Tiles(sections[i], names[i])) continue;
            var (t, b) = Coarse(sections[i]);
            n += t; bad += b; secs++;
        }
        check(bad == 0 && n > 0, $"visuals: tiling UVs near zero: {bad} of {n} triangles in {secs} sections rounded by more than 1/{1 / MaxStep:0} of a repeat as 16-bit floats");
    }
}
