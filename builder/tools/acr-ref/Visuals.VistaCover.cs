using System.Numerics;

namespace AcrRef;

/// fork extension, IR stages (Ir.FromProducer) with [vista] cover_sink_m in config/visuals.toml: which triangles of the
/// vista the drawn ground hides. The base rule drops every triangle in a 100 m cell the ground touches (exclude_cell_m),
/// which leaves a ring without ground up to 130 m wide where the ground ends inside a cell: from the road, the hills
/// beyond it float over the sky. Here such a triangle goes only when ground is drawn over all of it too, so the vista
/// reaches under the ground's edge. The vertices the ground covers are lowered by cover_sink_m: the vista's grid is
/// coarser than the ground's and would show through it.
internal static partial class Visuals
{
    sealed class VistaCover
    {
        const float Step = 300;   // UE cm between the points of a triangle the cover is looked up at
        readonly PlanMask _drawn;
        readonly float _sink;
        public int Sunk;

        internal VistaCover(PlanMask drawn, float sinkCm) { _drawn = drawn; _sink = sinkCm; }

        public static VistaCover? For(bool producer, Toml cfg, PlanMask drawn) =>
            producer && cfg["vista"].ContainsKey("cover_sink_m") ? new VistaCover(drawn, (float)cfg.Num("vista", "cover_sink_m") * 100) : null;

        /// A vertex the ground covers, lowered as it is added. Hides looks at the plan only, so the order does not matter.
        public void Sink(ref Vector3 p)
        {
            if (_drawn[p]) { p.Z -= _sink; Sunk++; }
        }

        /// Whether ground is drawn over all of a triangle.
        public bool Hides(Vector3 a, Vector3 b, Vector3 c)
        {
            if (!_drawn[a] || !_drawn[b] || !_drawn[c]) return false;   // most of the vista ends here
            static float Plan(Vector3 p, Vector3 q) => new Vector2(p.X - q.X, p.Y - q.Y).Length();
            int n = Math.Max(1, (int)MathF.Ceiling(MathF.Max(Plan(a, b), MathF.Max(Plan(b, c), Plan(c, a))) / Step));
            for (int i = 0; i <= n; i++)
                for (int j = 0; j <= n - i; j++)
                    if (!_drawn[(a * i + b * j + c * (n - i - j)) / n]) return false;
            return true;
        }
    }

    /// stage-selftest: ground over a 100 m square with a hole in it: a triangle all over ground goes; one across its edge,
    /// one past it and one around the hole (its corners covered) stay; only covered vertices go down.
    internal static void VistaCoverTest(Action<bool, string> check)
    {
        double x = (StageBuild.PhysMinX + 100) * 100, y = (StageBuild.PhysMinZ + 100) * 100;
        Vector3 P(double mx, double my) => new((float)(x + mx * 100), (float)(y + my * 100), 5000);
        var drawn = new PlanMask(100);
        void Quad(double x0, double y0, double x1, double y1) { drawn.Add(P(x0, y0), P(x1, y0), P(x1, y1)); drawn.Add(P(x0, y0), P(x1, y1), P(x0, y1)); }
        Quad(0, 0, 100, 40); Quad(0, 60, 100, 100); Quad(0, 40, 40, 60); Quad(60, 40, 100, 60);   // a 20 m hole in the middle
        var cover = new VistaCover(drawn, 100);
        bool ok = cover.Hides(P(5, 5), P(30, 5), P(5, 30)) && !cover.Hides(P(80, 5), P(120, 5), P(80, 30))
                  && !cover.Hides(P(120, 5), P(150, 5), P(120, 30)) && !cover.Hides(P(20, 20), P(90, 45), P(45, 90));
        Vector3 inside = P(5, 5), outside = P(150, 5);
        cover.Sink(ref inside); cover.Sink(ref outside);
        check(ok && inside.Z == 4900 && outside.Z == 5000 && cover.Sunk == 1, "VistaCover: only triangles the ground covers whole are dropped; covered vertices 1 m down");
    }
}
