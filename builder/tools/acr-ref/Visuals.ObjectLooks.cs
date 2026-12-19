using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): game meshes drawn as the ground they stand in. A template's `acr_render` with `look`
/// "<name>" (docs/stage-ir.md) is drawn with that ground look of config/visuals.toml ([textured] ground_<name>_texture,
/// box-projected every ground_<name>_tile_m: GroundLooks.cs) instead of the mesh's own materials: ACRMapGenerator's big
/// rocks, whose own textures are one photograph of one place in Monte Carlo, stand in the rock of their slope. Copied
/// into the visuals mesh, one section per look (there is no such material to place them by reference with).
internal static partial class VisualObjects
{
    /// Prefix of the sections of game meshes drawn with a ground look: "look:" + its name.
    public const string LookPrefix = "look:";

    /// The game mesh of an acr_render with a look, as the template's mesh: its surface in one piece (normals from the
    /// faces, smooth over the UV seams) in the look's section.
    static void AddLookMesh(string tname, JsonObject ar, string look, Func<string, int, GameMesh.Data> gameMesh,
                            Dictionary<string, Mesh> meshes, Dictionary<string, ProcMesh.Section> sec, JsonObject report)
    {
        var path = ar["mesh"]!.GetValue<string>();
        var d = gameMesh(path, ar["lod"] is JsonValue lv ? lv.GetValue<int>() : 0);
        var place = ObjectColliders.Trs(ar["transform"]);
        if (place.GetDeterminant() <= 0) throw new InvalidDataException($"{tname}: acr_render.transform mirrors (determinant < 0); use a rotation");
        var hull = ObjectMeshColliders.Join(d.Pos, d.Idx);
        var pos = hull.Pos.Select(p => Vector3.Transform(p, place)).ToArray();
        var (mn, mx) = (pos.Aggregate(Vector3.Min), pos.Aggregate(Vector3.Max));
        meshes[tname] = new Mesh(pos, hull.Tris, mn, mx, new Vector2[pos.Length], Enumerable.Repeat(LookPrefix + look, hull.Tris.Length / 3).ToArray()) { Game = true };
        sec.TryAdd(LookPrefix + look, new ProcMesh.Section());
        report[tname] = $"{path} LOD{d.Lod} of {d.LodCount} ({hull.Tris.Length / 3} triangles, {mx.X - mn.X:0.00} x {mx.Y - mn.Y:0.00} x {mx.Z - mn.Z:0.00} m in the template frame) with the ground look {look}";
    }
}

internal static partial class Visuals
{
    /// The looks' sections (VisualObjects.LookPrefix): box-projected as the ground of that look and, where the stage has
    /// any, in its very material (so with its relief); else the look's texture flat.
    static void AddLookSections(Dictionary<string, ProcMesh.Section> objSecs, Toml cfg, List<ProcMesh.Section> sections, List<int> mats,
                                JsonArray sectionNames, Dr2Materials? dr2, Func<string, string, int> matPath, int flat, JsonObject objRep)
    {
        var rep = new JsonObject();
        foreach (var (key, s) in objSecs.Where(kv => kv.Key.StartsWith(VisualObjects.LookPrefix) && kv.Value.Idx.Count > 0).OrderBy(kv => kv.Key))
        {
            var look = key[VisualObjects.LookPrefix.Length..];
            var uv = BoxUv(s, (float)(cfg.Num("textured", $"ground_{look}_tile_m") * 100));
            NativeGround.CreasedTangents(s);
            int ground = sectionNames.Select(n => n!.GetValue<string>()).ToList().IndexOf(GroundLooks.SectionPrefix + look);
            int mat = ground >= 0 ? mats[ground]
                : dr2 is null ? flat : matPath(dr2.Mic("look_" + look, cfg.Str("textured", $"ground_{look}_texture")), "MaterialInstanceConstant");
            sections.Add(s); mats.Add(mat); sectionNames.Add($"objects:{key}");
            rep[look] = $"{s.Idx.Count / 3} triangles, {(ground >= 0 ? "the ground's material" : dr2 is null ? "flat colour" : "its texture, flat")}; {uv}";
        }
        if (rep.Count > 0) objRep["looks"] = rep;
    }
}
