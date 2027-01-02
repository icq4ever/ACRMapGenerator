using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): a template with `acr_texture` (a BC1 DDS with mips, its path in the Stage IR folder:
/// ACRMapGenerator's concrete blocks) is drawn as its render mesh with the mesh's own UVs (TEXCOORD_0) in that texture. It
/// goes into the section of that texture, as the façades do ("facade:" + texture: Visuals.Facades.cs gives it the texture
/// through a generated MIC); templates that name the same file share it. With `acr_material` instead (a `/Game/...`
/// MaterialInstanceConstant) it goes into that game material's section, as a game mesh's
/// does (AcrPrefix).
internal static partial class VisualObjects
{
    static string? OwnTexture(JsonNode? tpl) => tpl?["acr_texture"] is JsonValue v ? v.GetValue<string>() : null;

    static string? OwnMaterial(JsonNode? tpl) => tpl?["acr_material"] is JsonValue v ? v.GetValue<string>() : null;

    /// Whether a template of the IR's objects has an acr_texture.
    internal static bool HasOwnTexture(JsonNode? objects) => objects?["templates"] is JsonObject t && t.Any(kv => OwnTexture(kv.Value) is not null);

    /// Whether one has an acr_material.
    static bool HasOwnMaterial(JsonNode? objects) => objects?["templates"] is JsonObject t && t.Any(kv => OwnMaterial(kv.Value) is not null);

    /// A triangle of a template with an acr_texture goes into that texture's section with its own UVs, one of a template
    /// with an acr_material into that material's (without the game's materials: left to the others, as one of a template
    /// with neither); null when so, else what is wrong.
    internal static string? OwnTextureSelfTest()
    {
        var objects = JsonNode.Parse("{\"templates\": {\"a\": {\"acr_texture\": \"render/x.dds\"}, \"b\": {}}}")!;
        if (!HasOwnTexture(objects) || HasOwnTexture(JsonNode.Parse("{\"templates\": {\"b\": {}}}"))) return "HasOwnTexture";
        var sec = new Dictionary<string, ProcMesh.Section>();
        var own = new OwnTextures(objects["templates"]!.AsObject(), sec, true);
        Vector2[] uv = [new(0.1f, 0.2f), new(0.3f, 0.2f), new(0.1f, 0.4f)];
        var mesh = new Mesh([Vector3.Zero, Vector3.UnitX, Vector3.UnitY], [0, 1, 2], Vector3.Zero, Vector3.One, uv, ["m"]);
        V3 Ue(Vector3 v) => new(v.X * 100, v.Z * 100, v.Y * 100);
        if (own.Draw("b", mesh, Matrix4x4.Identity, sec, Ue) || !own.Draw("a", mesh, Matrix4x4.Identity, sec, Ue)) return "which templates are drawn";
        var s = sec[FacadePrefix + "render/x.dds"];
        if (sec.Count != 1 || s.Idx.Count != 3 || s.Pos.Count != 3) return "the section's triangle";
        if (!s.Uv.SequenceEqual(uv)) return "its UVs";
        var metal = JsonNode.Parse("{\"templates\": {\"c\": {\"acr_material\": \"/Game/X/MI_X\"}}}")!;
        if (!HasOwnMaterial(metal) || HasOwnMaterial(objects) || HasOwnTexture(metal)) return "HasOwnMaterial";
        foreach (var game in new[] { true, false })
        {
            sec.Clear();
            bool drawn = new OwnTextures(metal["templates"]!.AsObject(), sec, game).Draw("c", mesh, Matrix4x4.Identity, sec, Ue);
            if (drawn != game || sec.Count != (game ? 1 : 0)) return "acr_material: whether it is drawn";
            if (game && !(sec[AcrPrefix + "/Game/X/MI_X"] is { Idx.Count: 3 } g && g.Uv.SequenceEqual(uv))) return "acr_material: the section's triangle";
        }
        var water = JsonNode.Parse("{\"w\": {\"decor\": true, \"acr_material\": \"/Game/X/MI_W\", \"bodies\": [{\"shapes\": []}]},"
            + "\"solid\": {\"decor\": true, \"acr_material\": \"/Game/X/MI_W\", \"bodies\": [{\"shapes\": [{}]}]},"
            + "\"grass\": {\"decor\": true, \"bodies\": [{\"shapes\": []}]}, \"rail\": {\"acr_material\": \"/Game/X/MI_W\"}}")!.AsObject();
        sec.Clear();
        var decor = new OwnTextures(water, sec, true);
        foreach (var (name, drawn) in new[] { ("w", true), ("solid", false), ("grass", false), ("rail", false) })
            if (decor.DrawDecor(name, water[name], mesh, Matrix4x4.Identity, sec, Ue) != drawn) return $"decor: whether {name} is drawn";
        if (sec[AcrPrefix + "/Game/X/MI_W"].Idx.Count != 3) return "decor: the section's triangle";
        return null;
    }

    sealed class OwnTextures
    {
        readonly Dictionary<string, string> _section = new();

        /// The templates with acr_texture or, when the game's materials can be used (gameMaterials), acr_material; their
        /// sections are made here, before the instances are drawn.
        public OwnTextures(JsonObject templates, Dictionary<string, ProcMesh.Section> sec, bool gameMaterials)
        {
            foreach (var (tname, tpl) in templates)
            {
                var key = gameMaterials && OwnMaterial(tpl) is { } material ? AcrPrefix + material : OwnTexture(tpl) is { } file ? FacadePrefix + file : null;
                if (key is not null) sec.TryAdd(_section[tname] = key, new ProcMesh.Section());
            }
        }

        /// The instance drawn in its texture or material (true), or not such a template (false: drawn as before).
        public bool Draw(string tname, Mesh mesh, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue)
        {
            if (!_section.TryGetValue(tname, out var key)) return false;
            AddMeshSplit(_ => sec[key], _ => false, mesh, m, ue);
            return true;
        }

        /// The same for an instance without a collider (`decor: true`, no shapes: ACRMapGenerator's water). It is drawn wherever it is, over or under the road, and whatever [objects] decor is.
        public bool DrawDecor(string tname, JsonNode? tpl, Mesh? mesh, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, V3> ue) =>
            mesh is { Game: false } && tpl?["decor"] is JsonValue v && v.TryGetValue<bool>(out var on) && on
            && tpl["bodies"]?.AsArray().Any(b => b?["shapes"]?.AsArray().Count > 0) != true && Draw(tname, mesh, m, sec, ue);
    }
}
