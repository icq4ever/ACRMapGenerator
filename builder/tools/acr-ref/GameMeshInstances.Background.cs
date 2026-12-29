using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension: the background's trees, as the game's own stages have them (Hafren South, Loutraki, Munster, Bollene):
/// its trees kept at their billboard LOD however near (ForcedLodModel 3 on the HierarchicalInstancedStaticMeshComponents
/// of its HLODs) and, farther, upright cards with a treeline on them (BP_TreelinesContainer: a plain InstancedStaticMesh
/// Component, two triangles an instance and no cluster tree, which casts no shadow).
///
/// A template says so in its acr_render: forced_lod (UE's ForcedLodModel: 1 = LOD0, 3 = the billboards; 0 or absent: by
/// distance), cast_shadow (false: none) and hierarchical (false: the plain component). The instances of a mesh drawn in
/// different ways are in components of their own.
/// `background: true` on the template: its instances may stand outside the physics bounds, as the vista does, where nothing
/// solid is built; only for decor (no colliders).
internal sealed partial class GameMeshInstances
{
    /// How the instances of a component are drawn; default: as the mesh is.
    internal readonly record struct Look(int ForcedLod, bool NoShadow, bool Plain) : IComparable<Look>
    {
        public int CompareTo(Look o) => (ForcedLod, NoShadow, Plain).CompareTo((o.ForcedLod, o.NoShadow, o.Plain));
        public override string ToString() => string.Join(", ", new[] { ForcedLod > 0 ? $"LOD{ForcedLod - 1} forced" : "", NoShadow ? "no shadow" : "", Plain ? "not hierarchical" : "" }.Where(x => x.Length > 0));
    }

    public static Look LookOf(JsonNode? template)
    {
        var r = template?["acr_render"];
        int lod = r?["forced_lod"] is JsonValue v ? v.GetValue<int>() : 0;
        if (lod < 0) throw new InvalidDataException($"acr_render.forced_lod {lod}: 0 (by distance) or 1 and up");
        bool Off(string key) => r?[key] is JsonValue s && !s.GetValue<bool>();
        return new Look(lod, Off("cast_shadow"), Off("hierarchical"));
    }

    /// Whether a template's instances may be outside the physics bounds.
    public static bool Background(JsonNode? template) =>
        template?["background"] is JsonValue v && v.GetValue<bool>()
        && (template["decor"] is JsonValue d && d.GetValue<bool>() && template["bodies"]?.AsArray().Any(b => b?["shapes"]?.AsArray().Count > 0) != true
            ? true : throw new InvalidDataException("background: true is for decor without shapes only"));

    /// The vertices of the LOD the game draws nearest: what the instances of a leaf of the cluster tree are counted by.
    static int DrawnVertices(MeshInfo info, Look look)
    {
        if (look.ForcedLod == 0) return info.Lod0Vertices;
        if (look.ForcedLod > info.LodCount) throw new InvalidDataException($"{info.Path}: forced LOD{look.ForcedLod - 1} of {info.LodCount}");
        return Math.Max(1, info.LodVertices[look.ForcedLod - 1]);
    }

    /// stage-check: the component read back is drawn as every one of its instances' template says.
    static string? LookProblem(Parsed r, string cls, IEnumerable<JsonNode?> templates)
    {
        var got = new Look(r.ForcedLod, r.NoShadow, cls == IsmClass);
        return templates.Select(LookOf).Distinct().Where(w => w != got).Select(w => $"drawn as '{got}', the IR says '{w}'").FirstOrDefault();
    }

    const string IsmClass = "InstancedStaticMeshComponent";
    public const string IsmPrefix = "AcrMgISM_";

    sealed partial class Props
    {
        /// The plain component: Hism without what its cluster tree needs, laid out as Hafren's own treelines are.
        public byte[] Ism(int mesh, int[]? over, int attach, List<double[]> m, int seed, (int start, int end)? cull, uint[] custom, Look look)
        {
            var b = new Block(this, IsmClass)
                .Set("InstancingRandomSeed", "IntProperty", I32(seed))
                .Set("bDisableCollision", "BoolProperty", [1])
                .Set("StaticMesh", "ObjectProperty", I32(mesh))
                .Set("AttachParent", "ObjectProperty", I32(attach))
                .Set("CreationMethod", "EnumProperty", [3]);   // EComponentCreationMethod::Instance
            using var ms = new MemoryStream();
            using var w = new BinaryWriter(ms);
            Finish(b, w, m, over, cull, custom, look);
            return ms.ToArray();
        }

        /// What both instanced components have: how they are drawn, then the instances after the properties.
        static void Finish(Block b, BinaryWriter w, List<double[]> m, int[]? over, (int start, int end)? cull, uint[] custom, Look look)
        {
            if (cull is { } c) b.Set("InstanceStartCullDistance", "IntProperty", I32(c.start)).Set("InstanceEndCullDistance", "IntProperty", I32(c.end));   // GameMeshInstances.Cull.cs
            if (look.ForcedLod > 0) b.Set("ForcedLodModel", "IntProperty", I32(look.ForcedLod));
            if (look.NoShadow) b.Set("CastShadow", "BoolProperty", null);
            if (custom.Length > 0) b.Set("NumCustomDataFloats", "IntProperty", I32(custom.Length / m.Count));   // GameMeshInstances.CustomData.cs
            if (over is not null) b.Set("OverrideMaterials", "ArrayProperty", Ints(over));
            w.Write(b.Bytes());
            w.Write(IsmNative);
            w.Write(128); w.Write(m.Count);
            foreach (var x in m) foreach (var v in x) w.Write(v);
            WriteCustom(w, custom);   // none: an empty array
            w.Write(0);
        }
    }
}
