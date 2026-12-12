using System.Numerics;

namespace AcrRef;

/// fork extension: stage-selftest's checks of how the sections are drawn (UvWrap.cs), called from Run.
internal static partial class StageSelfTest
{
    /// UvWrap on a 120 m strip of 1 m quads 3 km from the origin at 4 m a repeat, with the road's other UV channels: every
    /// triangle keeps its corners, its UV differences and its UVs' fraction of a repeat; as 16-bit floats none is coarse
    /// (all were before); every per-vertex list stays full; a second pass changes nothing.
    static void UvWrapTest(Action<bool, string> check)
    {
        var s = new ProcMesh.Section { BoxRepeatCm = 400 };
        for (int i = 0; i <= 120; i++)
            for (int j = 0; j <= 2; j++)
            {
                var p = new Vector3(300000 + i * 100, -280000 + j * 100, i * 3 % 7);
                s.Pos.Add(p); s.Nrm.Add(Vector3.UnitZ); s.Tan.Add(Vector3.UnitX); s.TanFlip.Add(j == 1); s.Colors.Add((uint)s.Pos.Count);
                s.Uv.Add(new Vector2(p.X, p.Y) / 400);
                s.Uv1.Add(new Vector2(j / 2f, p.X / 780)); s.Uv2.Add(new Vector2(0.5f + j, p.X / 10000)); s.Uv3.Add(new Vector2(0.5f - j, p.X / 10000));
            }
        for (uint i = 0; i < 120; i++)
            for (uint j = 0; j < 2; j++) { uint a = i * 3 + j; s.Idx.AddRange([a, a + 1, a + 3, a + 1, a + 4, a + 3]); }
        var corners = s.Idx.Select(v => ((int)v, s.Pos[(int)v], s.Uv[(int)v], s.Uv1[(int)v], s.Uv2[(int)v], s.Uv3[(int)v], s.Colors[(int)v])).ToList();
        int n0 = s.Pos.Count, coarse0 = UvWrap.Coarse(s).coarse;
        int copied = UvWrap.Wrap(s, 16, 4);
        static bool Whole(float d, float by) => Math.Abs(d / by - MathF.Round(d / by)) < 1e-3f;
        bool same = true;
        for (int k = 0; k < s.Idx.Count; k++)
        {
            int v = (int)s.Idx[k]; var (_, p, u0, u1, u2, u3, c) = corners[k];
            int v0 = (int)s.Idx[k - k % 3]; var first = corners[k - k % 3];   // the triangle's first corner
            same &= s.Pos[v] == p && s.Colors[v] == c && s.Uv1[v].X == u1.X && s.Uv2[v].X == u2.X && s.Uv3[v].X == u3.X
                    && Whole(u0.X - s.Uv[v].X, 16) && Whole(u0.Y - s.Uv[v].Y, 16) && Whole(u1.Y - s.Uv1[v].Y, 16)
                    && Whole(u2.Y - s.Uv2[v].Y, 4) && Whole(u3.Y - s.Uv3[v].Y, 4)
                    && Vector2.Distance(s.Uv[v] - s.Uv[v0], u0 - first.Item3) < 1e-3f;
        }
        bool full = new[] { s.Nrm.Count, s.Tan.Count, s.TanFlip.Count, s.Colors.Count, s.Uv.Count, s.Uv1.Count, s.Uv2.Count, s.Uv3.Count }.All(n => n == s.Pos.Count);
        int coarse = UvWrap.Coarse(s).coarse, again = UvWrap.Wrap(s, 16, 4);
        check(same && full && copied == s.Pos.Count - n0 && copied > 0 && copied < n0 / 10 && coarse0 == s.Idx.Count / 3 && coarse == 0 && again == 0,
              $"UvWrap: {s.Idx.Count / 3} triangles 3 km out shifted by whole repeats ({copied} of {n0} vertices copied), {coarse0} -> {coarse} coarse as 16-bit floats, a second pass copies {again}");
    }
}
