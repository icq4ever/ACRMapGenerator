using System.Numerics;

namespace AcrRef;

/// fork extension (RoadEdges.Ragged.cs): an area given by its sides, each with the area on its left, cut into triangles at its
/// own corners only. Holes and several parts are allowed. Each time the ear with the best shape goes first.
internal static class RingCut
{
    /// sides: from corner to corner; gone: corners to leave out; at: a corner's place in the plane. good: none turned over, no area lost.
    public static (List<(int, int, int)> triangles, bool good) Triangles(IEnumerable<(int from, int to)> sides, HashSet<int> gone, Func<int, Vector2> at)
    {
        var outs = new Dictionary<int, List<int>>();
        foreach (var (a, b) in sides) (outs.TryGetValue(a, out var l) ? l : outs[a] = new()).Add(b);
        var place = new Dictionary<int, Vector2>();
        Vector2 P(int v) => place.TryGetValue(v, out var q) ? q : place[v] = at(v);

        var rings = new List<List<int>>();
        while (outs.Count > 0)
        {
            int first = outs.Keys.Min(), v = first, last = -1; var ring = new List<int>();
            do
            {
                if (!outs.TryGetValue(v, out var next)) break;
                // where the area touches itself in a corner: the next side to the left, so that it stays one part
                int to = next.Count == 1 || last < 0 ? next[0] : next.MinBy(x => Turn(P(last) - P(v), P(x) - P(v)));
                next.Remove(to); if (next.Count == 0) outs.Remove(v);
                ring.Add(v); (last, v) = (v, to);
            } while (v != first);
            ring.RemoveAll(gone.Contains);
            if (ring.Count >= 3) rings.Add(ring);
        }
        var found = new List<(int, int, int)>();
        float want = rings.Sum(r => Area(r, P));
        var parts = rings.Where(r => Area(r, P) > 0).ToList();
        foreach (var hole in rings.Where(r => Area(r, P) <= 0))
        {
            if (Area(hole, P) == 0) continue;
            // joined to the part it is in by the shortest way that crosses nothing
            var part = parts.Where(r => Inside(P(hole[0]), r, P)).MinBy(r => Area(r, P));
            if (part is null) continue;
            var way = (from i in Enumerable.Range(0, part.Count) from j in Enumerable.Range(0, hole.Count)
                       orderby Vector2.DistanceSquared(P(part[i]), P(hole[j])) select (i, j)).FirstOrDefault(w => !new[] { part, hole }.Any(r =>
                           Enumerable.Range(0, r.Count).Any(k => Cross(P(part[w.i]), P(hole[w.j]), P(r[k]), P(r[(k + 1) % r.Count])))), (i: -1, j: 0));
            if (way.i < 0) continue;
            part.InsertRange(way.i + 1, [.. hole.Skip(way.j), .. hole.Take(way.j + 1), part[way.i]]);
        }
        foreach (var r in parts) Ears(r, P, found);
        // a hole left out, or a part drawn over itself: the triangles have not the rings' area
        float got = 0; bool turned = false;
        foreach (var t in found) { float d = Det(P(t.Item1), P(t.Item2), P(t.Item3)); got += d; turned |= d <= 0; }
        return (found, !turned && MathF.Abs(got - want) <= 1 + 1e-3f * want);
    }

    /// The angle from the way back to the way on, clockwise: the smallest is the sharpest turn to the left.
    static float Turn(Vector2 back, Vector2 on)
    {
        float a = MathF.Atan2(on.X * back.Y - on.Y * back.X, Vector2.Dot(on, back));
        return a <= 0 ? a + MathF.Tau : a;
    }

    static float Det(Vector2 a, Vector2 b, Vector2 c) => (b.X - a.X) * (c.Y - a.Y) - (b.Y - a.Y) * (c.X - a.X);

    static float Area(List<int> r, Func<int, Vector2> p)
    {
        float sum = 0; var o = p(r[0]);
        for (int k = 1; k + 1 < r.Count; k++) sum += Det(o, p(r[k]), p(r[k + 1]));
        return sum;
    }

    static bool Inside(Vector2 q, List<int> r, Func<int, Vector2> p)
    {
        bool odd = false;
        for (int k = 0; k < r.Count; k++)
        {
            Vector2 a = p(r[k]), b = p(r[(k + 1) % r.Count]);
            if (a.Y > q.Y != b.Y > q.Y && q.X < a.X + (b.X - a.X) * (q.Y - a.Y) / (b.Y - a.Y)) odd = !odd;
        }
        return odd;
    }

    static bool Cross(Vector2 a, Vector2 b, Vector2 c, Vector2 d) =>
        a != c && a != d && b != c && b != d && Det(a, b, c) > 0 != Det(a, b, d) > 0 && Det(c, d, a) > 0 != Det(c, d, b) > 0;

    static void Ears(List<int> r, Func<int, Vector2> p, List<(int, int, int)> found)
    {
        while (r.Count > 3)
        {
            int best = -1; float shape = float.MinValue;
            for (int strict = 1; strict >= 0 && best < 0; strict--)   // none without another corner in it: rounding; the best of any
                for (int k = 0; k < r.Count; k++)
                {
                    int i = r[(k + r.Count - 1) % r.Count], j = r[k], l = r[(k + 1) % r.Count];
                    Vector2 a = p(i), b = p(j), c = p(l); float det = Det(a, b, c);
                    float q = det / (Vector2.DistanceSquared(a, b) + Vector2.DistanceSquared(b, c) + Vector2.DistanceSquared(c, a) + 1e-6f);
                    if (q <= shape || strict == 1 && (q < 1e-3f || r.Any(v => v != i && v != j && v != l && In(p(v), a, b, c)))) continue;
                    (best, shape) = (k, q);
                }
            found.Add((r[(best + r.Count - 1) % r.Count], r[best], r[(best + 1) % r.Count]));
            r.RemoveAt(best);
        }
        if (r.Count == 3) found.Add((r[0], r[1], r[2]));
    }

    /// In the triangle or within Near of its sides: a corner on the side an ear would leave makes a triangle without height there.
    static bool In(Vector2 q, Vector2 a, Vector2 b, Vector2 c)
    {
        bool Left(Vector2 x, Vector2 y) => Det(x, y, q) >= -Near * Vector2.Distance(x, y);
        return q != a && q != b && q != c && Left(a, b) && Left(b, c) && Left(c, a);
    }

    /// (cm)
    const float Near = 0.2f;
}
