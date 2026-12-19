using System.Numerics;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.Texture;

namespace AcrRef;

/// fork extension (IR stages, ACRMapGenerator): the native ground's relief. Each of the game's tiling textures the
/// native ground draws with (T_TallGrass_00_BC, T_Stones_On_Soil_B, T_Rock_Surface_rmshykp0_2K_D, ...) has two siblings
/// beside it: _L (occlusion, roughness, metal; TC_Masks, BC1) and _N (the normal map; TC_Normalmap, BC5), none of them
/// virtual. The game's own ground and concrete MIs of M_Simple take all three. With `relief = true` in [native_ground]
/// each section's MIC takes them too (Dr2Materials.Mic on relief_mic_template, whose Simple_Metallic 0 keeps the _L's
/// blue channel, 80-160 on the terrain textures, from making the ground metal), and its vertices get tangents along
/// the box-projected UVs.
///
/// Tangents: a normal map is read in the frame (T, (N x T) * sign, N). On the game's own meshes (SM_WalesS4HafrenSouth
/// Terrain0000/0001, the Hafren road, the guardrail, Monte Carlo's town stairs: every triangle) T follows +dP/dU and
/// (N x T) * sign follows +dP/dV, sign -1 where the tangent's bFlipTangentY is set. Each box-projected triangle's
/// dP/dU and dP/dV are summed per vertex (BoxUv gives every vertex one projection plane), T is dP/dU made
/// perpendicular to the vertex normal, and the flip is set where N x T points against dP/dV (the mirrored faces).
internal static partial class NativeGround
{
    /// The game's ORM (_L) and normal (_N) textures beside a base colour texture.
    internal sealed record ReliefMaps(string Orm, string Normal);

    static readonly Regex BaseSuffix = new("_(BC|B|C|D)$", RegexOptions.Compiled);

    /// `relief` in [native_ground] (the stage's [stage] over it); off when the key is absent (configs before it).
    public static bool ReliefOn(Config cfg)
    {
        var t = Toml.Load(cfg.Path);
        t.Overlay("native_ground", "stage");
        return t["native_ground"].TryGetValue("relief", out var v) && v is true;
    }

    /// The siblings of each base colour texture, checked in the game files: both there, Texture2D, not virtual, linear,
    /// the normal map BC5. A texture without usable siblings gets null (drawn flat, as without relief) and a line in why.
    public static Dictionary<string, ReliefMaps?> FindReliefMaps(IEnumerable<string> textures, DefaultFileProvider game, JsonObject why)
    {
        var found = new Dictionary<string, ReliefMaps?>();
        foreach (var tex in textures.Distinct())
        {
            var stem = BaseSuffix.Replace(tex, "");
            if (stem == tex) { found[tex] = null; why[tex] = "the name has no _BC/_B/_C/_D suffix"; continue; }
            string orm = stem + "_L", normal = stem + "_N";
            string? bad = Bad(game, orm, normal: false) ?? Bad(game, normal, normal: true);
            found[tex] = bad is null ? new ReliefMaps(orm, normal) : null;
            if (bad is not null) why[tex] = bad;
        }
        return found;
    }

    static string? Bad(DefaultFileProvider game, string path, bool normal)
    {
        var file = GameMesh.PackagePath(path);
        if (!game.Files.ContainsKey(file)) return $"{path}: not in the game files";
        UTexture2D? t;
        try { t = game.LoadPackage(file).GetExports().OfType<UTexture2D>().FirstOrDefault(); }
        catch (Exception e) { return $"{path}: {e.GetType().Name} {e.Message}"; }
        if (t?.PlatformData is not { } pd || pd.Mips.Length == 0) return $"{path}: no Texture2D with mips";
        if (pd.VTData is not null) return $"{path}: virtual texture";
        if (t.SRGB) return $"{path}: sRGB (a mask or normal map is linear)";
        if (normal && pd.PixelFormat.ToString() != "PF_BC5") return $"{path}: {pd.PixelFormat}, not a BC5 normal map";
        return null;
    }

    /// Tangents along a box-projected section's UVs (UV0 as BoxUv writes it, UE cm): fills Tan and TanFlip.
    public static void BoxTangents(ProcMesh.Section s)
    {
        int n = s.Pos.Count;
        var du = new Vector3[n];
        var dv = new Vector3[n];
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2];
            var (pu, pv) = Derivatives(s.Pos[a], s.Pos[b], s.Pos[c], s.Uv[a], s.Uv[b], s.Uv[c]);
            du[a] += pu; du[b] += pu; du[c] += pu;
            dv[a] += pv; dv[b] += pv; dv[c] += pv;
        }
        s.Tan.Clear(); s.TanFlip.Clear();
        for (int i = 0; i < n; i++)
        {
            var nrm = s.Nrm[i];
            var tan = du[i] - nrm * Vector3.Dot(nrm, du[i]);
            float len = tan.Length();
            if (len < 1e-6f || float.IsNaN(len)) { s.Tan.Add(Vector3.Zero); s.TanFlip.Add(false); continue; }   // zero: derived from the normal
            tan /= len;
            s.Tan.Add(tan);
            s.TanFlip.Add(Vector3.Dot(Vector3.Cross(nrm, tan), dv[i]) < 0);
        }
    }

    /// One triangle in so many may have a corner's tangent the other way (the cell's check): the odd crease.
    public const int WrongOneIn = 10000;

    /// BoxTangents, and where the section has more creases than the check lets pass (the broken rock of ACRMapGenerator's
    /// rocky slopes: 336 of 296,000 triangles of Perafort SS8's), each corner whose tangent, the sum of its triangles',
    /// falls the other way for one of them is given to that triangle as a vertex of its own, with that triangle's
    /// tangent. A section within the limit is left as BoxTangents makes it.
    public static void CreasedTangents(ProcMesh.Section s)
    {
        BoxTangents(s);
        var (triangles, wrong, _) = CheckTangents(s);
        if (wrong <= triangles / WrongOneIn) return;
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2];
            var (pu, pv) = Derivatives(s.Pos[a], s.Pos[b], s.Pos[c], s.Uv[a], s.Uv[b], s.Uv[c]);
            if (pu == Vector3.Zero) continue;
            for (int k = 0; k < 3; k++)
            {
                int v = (int)s.Idx[t + k];
                if (Along(s, v, pu, pv)) continue;
                var nrm = s.Nrm[v];
                var tan = pu - nrm * Vector3.Dot(nrm, pu);
                if (!(tan.Length() > 1e-3f * pu.Length())) continue;   // the face across its own normal: no tangent fits
                tan = Vector3.Normalize(tan);
                s.Idx[t + k] = (uint)s.Pos.Count;
                s.Pos.Add(s.Pos[v]); s.Nrm.Add(nrm); s.Uv.Add(s.Uv[v]);
                s.Tan.Add(tan); s.TanFlip.Add(Vector3.Dot(Vector3.Cross(nrm, tan), pv) < 0);
            }
        }
    }

    /// dP/dU and dP/dV of a triangle (zero for a triangle with degenerate UVs).
    static (Vector3 du, Vector3 dv) Derivatives(Vector3 p0, Vector3 p1, Vector3 p2, Vector2 t0, Vector2 t1, Vector2 t2)
    {
        Vector3 e1 = p1 - p0, e2 = p2 - p0;
        Vector2 d1 = t1 - t0, d2 = t2 - t0;
        float det = d1.X * d2.Y - d2.X * d1.Y;
        if (Math.Abs(det) < 1e-12f) return (Vector3.Zero, Vector3.Zero);
        return ((e1 * d2.Y - e2 * d1.Y) / det, (e2 * d1.X - e1 * d2.X) / det);
    }

    /// The cell's check of a relief section as written: on every regular triangle, each vertex with a tangent
    /// perpendicular to its normal, along +dP/dU, and (N x T) * sign along +dP/dV (the game's own meshes' frame).
    /// Irregular triangles are left out and counted: their vertex normals stray more than 60 degrees from the face, or
    /// point against it (a fold in the terrain mesh), where no tangent frame along the UVs exists (Perafort SS4: 33 of
    /// 1.79 M triangles). Returns (regular triangles, wrong, left out).
    public static (int triangles, int wrong, int irregular) CheckTangents(ProcMesh.Section s)
    {
        // which way the faces' winding points against the vertex normals (the same for the whole section)
        long agree = 0;
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
            agree += Vector3.Dot(Face(s, t), s.Nrm[(int)s.Idx[t]]) >= 0 ? 1 : -1;
        float side = agree >= 0 ? 1 : -1;
        int nTri = 0, wrong = 0, irregular = 0;
        for (int t = 0; t + 2 < s.Idx.Count; t += 3)
        {
            int a = (int)s.Idx[t], b = (int)s.Idx[t + 1], c = (int)s.Idx[t + 2];
            var (pu, pv) = Derivatives(s.Pos[a], s.Pos[b], s.Pos[c], s.Uv[a], s.Uv[b], s.Uv[c]);
            if (pu == Vector3.Zero) continue;
            var fn = Face(s, t) * side;
            if (fn == Vector3.Zero || Vector3.Dot(s.Nrm[a], fn) < 0.5f || Vector3.Dot(s.Nrm[b], fn) < 0.5f || Vector3.Dot(s.Nrm[c], fn) < 0.5f) { irregular++; continue; }
            nTri++;
            if (!Along(s, a, pu, pv) || !Along(s, b, pu, pv) || !Along(s, c, pu, pv)) wrong++;
        }
        return (nTri, wrong, irregular);
    }

    /// Whether vertex i's tangent is perpendicular to its normal, along +dP/dU, and (N x T) * sign along +dP/dV.
    static bool Along(ProcMesh.Section s, int i, Vector3 pu, Vector3 pv)
    {
        var tan = i < s.Tan.Count ? s.Tan[i] : Vector3.Zero;
        var nrm = s.Nrm[i];
        float sign = i < s.TanFlip.Count && s.TanFlip[i] ? -1 : 1;
        return tan != Vector3.Zero && Math.Abs(Vector3.Dot(tan, nrm)) < 0.02f
               && Vector3.Dot(tan, pu) > 0 && Vector3.Dot(Vector3.Cross(nrm, tan) * sign, pv) > 0;
    }

    /// A triangle's unit face normal (zero for a degenerate one), in the winding's own direction.
    static Vector3 Face(ProcMesh.Section s, int t)
    {
        var p0 = s.Pos[(int)s.Idx[t]];
        var n = Vector3.Cross(s.Pos[(int)s.Idx[t + 1]] - p0, s.Pos[(int)s.Idx[t + 2]] - p0);
        float len = n.Length();
        return len > 0 ? n / len : Vector3.Zero;
    }
}
