using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): objects drawn as they are in render/objects.glb, with textures of the Stage IR's own. A
/// template with `acr_textures` {glb material: texture path in the Stage IR folder} (ACRMapGenerator's houses built from
/// their outlines) keeps its mesh's TEXCOORD_0; each of its materials goes into the section of that texture, a façade
/// section (VisualObjects.Facades.cs: "facade:" + texture), which Visuals gives the texture through a generated MIC. Its
/// colliders are the template's shapes, as any object's.
internal static partial class VisualObjects
{
    /// Whether the IR has objects with textures of its own (acr_textures).
    public static bool HasTextured(JsonNode? objects) =>
        objects?["templates"] is JsonObject t && t.Any(kv => kv.Value?["acr_textures"] is JsonObject);

    sealed class Textured
    {
        readonly Dictionary<string, Dictionary<string, string>> _sections = new();   // template -> glb material -> section

        /// The templates with acr_textures; their sections are made here, before the instances are drawn.
        public Textured(JsonObject templates, Dictionary<string, ProcMesh.Section> sec)
        {
            foreach (var (tname, tpl) in templates)
            {
                if (tpl?["acr_textures"] is not JsonObject t) continue;
                _sections[tname] = t.ToDictionary(kv => kv.Key, kv => FacadePrefix + (kv.Value?.GetValue<string>()
                    ?? throw new InvalidDataException($"{tname}: acr_textures.{kv.Key}: no texture")));
                foreach (var s in _sections[tname].Values) sec.TryAdd(s, new ProcMesh.Section());
            }
        }

        public bool Has(string tname) => _sections.ContainsKey(tname);

        /// The instance drawn (true), or not such a template (false: drawn as before).
        public bool Draw(string tname, Mesh mesh, Matrix4x4 m, Dictionary<string, ProcMesh.Section> sec, Func<Vector3, Splines.V3> ue)
        {
            if (!_sections.TryGetValue(tname, out var of)) return false;
            foreach (var material in mesh.TriMaterial.Distinct())
                if (!of.ContainsKey(material)) throw new InvalidDataException($"{tname}: acr_textures has no texture for the glb material {material}");
            AddMeshSplit(t => sec[of[mesh.TriMaterial[t]]], _ => false, mesh, m, ue);
            return true;
        }
    }
}
