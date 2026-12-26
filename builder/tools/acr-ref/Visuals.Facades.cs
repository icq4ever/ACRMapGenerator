using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the buildings' façades in Visuals.Build: the MIC writer made for them, and their
/// sections (VisualObjects.Facades.cs draws them) with the IR's own atlas through a generated MIC.
internal static partial class Visuals
{
    /// IR stages (textured, no DR2 textures) whose buildings have façades (render/facades.dds: ACRMapGenerator's atlas):
    /// the texture and MIC writer is made for them too, without a ground bake. The same with meshes that have textures of
    /// the IR's own (acr_textures, VisualObjects.Textured.cs) and with tape (Visuals.Strips.cs).
    internal static bool HasFacades(StageBuild.Ir ir, Options opt) =>
        opt.Textured && !opt.Dr2 && (File.Exists(Path.Combine(ir.Dir, "render", "facades.dds")) || VisualObjects.HasTextured(ir.Objects) || HasStrips(ir));

    /// The façade sections (VisualObjects.Facades: "facade:" + the texture's path in the Stage IR folder), each with
    /// that texture through a generated MIC (needs the MIC writer), else the flat concrete colour.
    static void AddFacadeSections(StageBuild.Ir ir, Dictionary<string, ProcMesh.Section> objSecs, List<ProcMesh.Section> sections, List<int> mats,
                                  JsonArray sectionNames, Dr2Materials? dr2, Func<string, string, int> matPath, int flat, JsonObject objRep)
    {
        foreach (var (key, s) in objSecs.Where(kv => kv.Key.StartsWith(VisualObjects.FacadePrefix) && kv.Value.Idx.Count > 0).OrderBy(kv => kv.Key))
        {
            var rel = key[VisualObjects.FacadePrefix.Length..];
            var file = Path.Combine(ir.Dir, rel.Replace('/', Path.DirectorySeparatorChar));
            var name = "facade_" + Path.GetFileNameWithoutExtension(rel);
            bool textured = dr2 is not null && File.Exists(file);
            sections.Add(s); sectionNames.Add($"objects:{key}");
            mats.Add(textured ? matPath(dr2!.Mic(name, dr2.TextureFromFile(file, name)), "MaterialInstanceConstant") : flat);
            objRep[key] = $"{s.Idx.Count / 3} triangles, {s.Pos.Count} vertices, " + (textured ? $"{rel} through a MIC" : dr2 is null ? "flat (no MIC writer)" : $"flat ({rel} not found)");
        }
    }
}
