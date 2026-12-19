using System.Numerics;
using System.Text.Json.Nodes;
using CUE4Parse.FileProvider;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): colliders in the shape of one of the game's own meshes. A shape of `kind` "mesh" names it
/// in `acr_mesh` {mesh, lod} (docs/stage-ir.md): the car hits the mesh's triangles at that LOD, as it does the game's own
/// rocks, instead of a box around them (ACRMapGenerator's big rocks and boulders, where a box's corner stands clear of
/// the stone). The meshes are read from the player's game once per build, before ObjectColliders.Build, and only for a
/// stage that has such shapes; nothing of them is shipped in the IR.
///
/// The triangles go with the cones' into the mesh colliders after the ground (StageBuild), wound as the ground's: one
/// side, the outer one, so an open mesh (a rock sunk into a slope has no underside) is solid from outside. Vertices the
/// mesh splits for its UVs are joined, so the surface is one piece.
internal static class ObjectMeshColliders
{
    const string Kind = "mesh";

    /// A mesh in the template's frame (metres, y up), wound counter-clockwise from outside.
    internal sealed record Hull(Vector3[] Pos, uint[] Tris);

    static readonly Dictionary<(string, int), Hull> Hulls = [];

    /// Reads the meshes the objects' shapes name. openGame: the player's game files, opened only if there are any.
    public static void Read(JsonNode? objects, Func<DefaultFileProvider> openGame)
    {
        Hulls.Clear();
        var named = (objects?["templates"]?.AsObject() ?? []).SelectMany(t => t.Value!["bodies"]!.AsArray())
            .SelectMany(b => b!["shapes"]!.AsArray()).Where(s => s!["kind"]!.GetValue<string>() == Kind).Select(s => Named(s!)).Distinct().ToList();
        if (named.Count == 0) return;
        using var game = openGame();
        foreach (var (mesh, lod) in named)
        {
            var d = GameMesh.Load(game, mesh, lod);
            Hulls[(mesh, lod)] = Join(d.Pos, d.Idx);
        }
        Console.WriteLine($"objects: {named.Count} game meshes as colliders, {Hulls.Values.Min(h => h.Tris.Length / 3)} to {Hulls.Values.Max(h => h.Tris.Length / 3)} triangles");
    }

    static (string mesh, int lod) Named(JsonNode shape)
    {
        var a = shape["acr_mesh"] ?? throw new InvalidDataException("a shape of kind mesh needs acr_mesh {mesh, lod}");
        return (a["mesh"]!.GetValue<string>(), a["lod"]?.GetValue<int>() ?? 0);
    }

    /// The mesh with its vertices at one place joined (0.1 mm) and the triangles that leaves without area dropped.
    internal static Hull Join(Vector3[] pos, uint[] idx)
    {
        var at = new Dictionary<(int, int, int), uint>();
        var to = new uint[pos.Length];
        var kept = new List<Vector3>();
        for (int i = 0; i < pos.Length; i++)
        {
            var q = pos[i] * 1e4f;
            var key = ((int)MathF.Round(q.X), (int)MathF.Round(q.Y), (int)MathF.Round(q.Z));
            if (!at.TryGetValue(key, out to[i])) { at[key] = to[i] = (uint)kept.Count; kept.Add(pos[i]); }
        }
        var tris = new List<uint>(idx.Length);
        for (int t = 0; t + 2 < idx.Length; t += 3)
        {
            uint a = to[idx[t]], b = to[idx[t + 1]], c = to[idx[t + 2]];
            if (a != b && b != c && a != c) tris.AddRange([a, b, c]);
        }
        return new(kept.ToArray(), tris.ToArray());
    }

    /// Fills s (ObjectColliders.Build) from a shape of kind "mesh"; m: the shape's frame to the IR's.
    public static void Fill(ObjectColliders.Shape s, JsonNode shape, Matrix4x4 m, StageBuild.Placement pl)
    {
        if (m.GetDeterminant() <= 0) throw new InvalidDataException($"{s.Template} {s.Instance}: a mesh collider cannot be mirrored");
        var hull = Hulls[Named(shape)];
        s.MeshPhysics = new(hull.Pos.Length);
        foreach (var v in hull.Pos)
        {
            var w = Vector3.Transform(v, m);
            var p = pl.ToPhysics(w.X, w.Y, w.Z);
            s.MeshPhysics.Add(new((float)p.X, (float)p.Y, (float)p.Z));
            s.FootprintUe.Add(new V3(p.X * 100, p.Z * 100, p.Y * 100));
        }
        s.MeshTris = [.. hull.Tris];
    }

    /// Whether the shape is one of these: its triangles are there once (a cone's are in both windings).
    public static bool Is(ObjectColliders.Shape s) => s.Kind == Kind;

    /// The square of the ground's grid (size m) the shape stands in, whose rocks go in one mesh collider as its ground
    /// does; the cones all in one, as before.
    public static (int, int) Cell(ObjectColliders.Shape s, double size) =>
        Is(s) ? ((int)Math.Floor(s.MeshPhysics![0].X / size), (int)Math.Floor(s.MeshPhysics[0].Z / size)) : default;

    /// The shape's triangles for BakedData. flip: the host's ground is wound the other way round (StageBuild).
    public static IEnumerable<uint> Tris(ObjectColliders.Shape s, bool flip) =>
        flip && Is(s) ? s.MeshTris!.Chunk(3).SelectMany(t => new[] { t[0], t[2], t[1] }) : s.MeshTris!;
}
