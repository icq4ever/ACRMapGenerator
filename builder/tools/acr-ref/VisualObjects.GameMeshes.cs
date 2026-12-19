using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;
using System.Text.RegularExpressions;

namespace AcrRef;

/// fork extension (IR stages): the game meshes a template's acr_render names, read for VisualObjects.Build, and the
/// instances of them placed by reference (GameMeshInstances) instead of copied into the visuals mesh.
internal static partial class VisualObjects
{
    /// Prefix of the sections of game meshes named by a template's acr_render: "acr:" + the game material path the
    /// section is drawn with.
    public const string AcrPrefix = "acr:";

    sealed partial record Mesh
    {
        public bool Game { get; init; }          // an acr_render game mesh
        public Attr? Own { get; init; }          // its own vertex data (per-section materials)
        // by reference: the game mesh's path, acr_render.material (null: its own), acr_render.transform, its vertices in
        // the template frame before that transform, and the vertices the copy uses
        public string? GamePath { get; init; }
        public string? GameMaterial { get; init; }
        public Matrix4x4 Place { get; init; } = Matrix4x4.Identity;
        public Vector3[] Raw { get; init; } = [];
        public uint[] Used { get; init; } = [];
        // acr_render.lod above 0: LOD0's vertices and triangles in the template frame, which the game draws for an
        // instance placed by reference (the corridor is checked on it before one is)
        public (Vector3[] Pos, uint[] Idx, Vector3 Min, Vector3 Max)? Lod0 { get; init; }
    }

    /// A game mesh's own vertex data in the template frame (GameMesh.Data, placed by acr_render.transform).
    sealed record Attr(Vector3[] Nrm, Vector3[] Tan, float[] TanSign, Vector2[][] UvExtra, uint[]? Colour);

    /// Game meshes (acr_render) have their own per-instance limit, [objects] max_game_mesh_triangles (default
    /// max_mesh_triangles).
    static int MaxGameTriangles(Toml cfg, int maxMeshTris) =>
        cfg["objects"].ContainsKey("max_game_mesh_triangles") ? (int)cfg.Num("objects", "max_game_mesh_triangles") : maxMeshTris;

    /// Sections of a game mesh whose material matches [objects] game_mesh_skip_materials (impostor cards) are not drawn.
    static Regex[] SkipMaterials(Toml cfg) =>
        cfg["objects"].ContainsKey("game_mesh_skip_materials")
            ? cfg.Arr("objects", "game_mesh_skip_materials").Cast<string>().Select(x => new Regex(x)).ToArray() : [];

    /// The game mesh a template's acr_render names, as the template's mesh (meshes[tname]) with its sections added to sec,
    /// and what was read in report[tname]. With `material` it is drawn in that one material; null or absent, each section
    /// of the mesh in its own (sections matching skipMats left out; nothing left: the template keeps its glb mesh / trunk
    /// shapes). `materials` instead gives each slot its own (GameMeshInstances.Slots.cs).
    static void AddGameMesh(string tname, JsonObject ar, Func<string, int, GameMesh.Data> gameMesh, Regex[] skipMats,
                            Dictionary<string, Mesh> meshes, Dictionary<string, ProcMesh.Section> sec, JsonObject report)
    {
        if (ar["look"] is JsonValue look) { AddLookMesh(tname, ar, look.GetValue<string>(), gameMesh, meshes, sec, report); return; }   // Visuals.ObjectLooks.cs
        var path = ar["mesh"]!.GetValue<string>();
        var mat = ar["material"] is JsonValue mv ? mv.GetValue<string>() : null;   // null / absent = the mesh's own
        var slots = mat is null ? GameMeshInstances.SlotKey(ar) : null;   // or slot by slot (acr_render.materials)
        var list = slots?.Split('|');
        int lod = ar["lod"] is JsonValue lv ? lv.GetValue<int>() : 0;
        var d = gameMesh(path, lod);
        var place = ObjectColliders.Trs(ar["transform"]);
        var pos = d.Pos.Select(p => Vector3.Transform(p, place)).ToArray();
        if (place.GetDeterminant() < 0) throw new InvalidDataException($"{tname}: acr_render.transform mirrors (determinant < 0); use a rotation");
        var idx = d.Idx; string[] triMat; Attr? own = null; string with;
        if (mat is not null)
        {
            triMat = Enumerable.Repeat(AcrPrefix + mat, d.Idx.Length / 3).ToArray();
            with = mat;
        }
        else
        {
            // one section per mesh section, in its own material; skipped sections are left out
            var keepIdx = new List<uint>(); var keepMat = new List<string>(); var used = new List<string>(); var skipped = new List<string>();
            foreach (var sm in d.Sections)
            {
                var ms = sm with { Material = GameMeshInstances.SlotMaterial(list, sm.MaterialIndex) ?? sm.Material };
                if (ms.Material is null || skipMats.Any(r => r.IsMatch(ms.Material))) { skipped.Add($"{ms.Material ?? $"material {ms.MaterialIndex} (none)"}: {ms.NumTriangles} triangles"); continue; }
                for (int t = 0; t < ms.NumTriangles; t++) for (int k = 0; k < 3; k++) keepIdx.Add(d.Idx[ms.FirstIndex + 3 * t + k]);
                keepMat.AddRange(Enumerable.Repeat(AcrPrefix + ms.Material, ms.NumTriangles));
                used.Add($"{ms.Material} ({ms.NumTriangles} triangles)");
            }
            if (keepIdx.Count == 0)   // e.g. a LOD of impostor cards only: the template keeps its glb mesh / trunk shapes
            {
                report[tname] = $"{path} LOD{d.Lod} of {d.LodCount}: nothing to draw ({string.Join("; ", skipped)}), not used";
                return;
            }
            idx = keepIdx.ToArray(); triMat = keepMat.ToArray();
            Matrix4x4.Invert(place, out var inv);
            var nrmM = Matrix4x4.Transpose(inv);
            static Vector3 Unit(Vector3 v) => v.LengthSquared() > 0 ? Vector3.Normalize(v) : v;
            own = new Attr(d.Nrm.Select(n => Unit(Vector3.TransformNormal(n, nrmM))).ToArray(), d.Tan.Select(t => Unit(Vector3.TransformNormal(t, place))).ToArray(),
                           d.TanSign, d.UvExtra, d.Colour);
            with = $"its own materials: {string.Join(", ", used)}" + (skipped.Count > 0 ? $"; not drawn: {string.Join(", ", skipped)}" : "")
                   + $"; LOD{d.Lod} of {d.LodCount}, {d.UvChannels} UV channels (UV0..UV3 kept), {(d.Colour is null ? "no vertex colours" : "vertex colours")}"
                   + $", binormal sign -1 on {idx.Distinct().Count(i => d.TanSign[i] < 0)} of {idx.Distinct().Count()} vertices";
        }
        var mn = new Vector3(float.MaxValue); var mx = new Vector3(float.MinValue);
        foreach (var i in idx) { mn = Vector3.Min(mn, pos[i]); mx = Vector3.Max(mx, pos[i]); }
        (Vector3[], uint[], Vector3, Vector3)? lod0 = null;
        if (d.Lod != 0)
        {
            var d0 = gameMesh(path, 0);
            var p0 = d0.Pos.Select(p => Vector3.Transform(p, place)).ToArray();
            var mn0 = new Vector3(float.MaxValue); var mx0 = new Vector3(float.MinValue);
            foreach (var i in d0.Idx) { mn0 = Vector3.Min(mn0, p0[i]); mx0 = Vector3.Max(mx0, p0[i]); }
            lod0 = (p0, d0.Idx, mn0, mx0);
        }
        meshes[tname] = new Mesh(pos, idx, mn, mx, d.Uv, triMat)
        {
            Game = true, Own = own, GamePath = path, GameMaterial = mat ?? slots, Place = place, Raw = d.Pos, Used = idx.Distinct().ToArray(), Lod0 = lod0,
        };
        foreach (var key in triMat.Distinct()) sec.TryAdd(key, new ProcMesh.Section());
        report[tname] = $"{path} ({idx.Length / 3} triangles, {mx.X - mn.X:0.00} x {mx.Y - mn.Y:0.00} x {mx.Z - mn.Z:0.00} m in the template frame) with {with}";
    }

    /// [objects] game_mesh_by_reference: a game mesh instance placed by reference (GameMeshInstances: a component naming
    /// the game's mesh in the gameplay cell) instead of copied; the copy it replaces is compared with the matrix on the
    /// mesh's own vertices (handedness, frames). Without placer (the switch off) nothing is placed and nothing reported.
    /// lod0Clear: whether a mesh read at a LOD above 0 is clear of the road corridor at LOD0, which the game draws for an
    /// instance by reference; one that is not is copied (at the LOD it passed at) instead.
    sealed class ByReference(GameMeshInstances? placer, Func<Vector3, V3> ue, Func<Mesh, Matrix4x4, bool> lod0Clear)
    {
        readonly SortedDictionary<string, int> templates = new();
        int lod0OnRoad;   // instances copied because their LOD0 reaches into the road corridor
        bool tried;   // a game mesh was offered (a stage without acr_render, e.g. DR2's, reports nothing)

        /// True if the instance is placed by reference (not to be copied): a game mesh the placer takes.
        public bool Place(Mesh mesh, Matrix4x4 m, string tname, string id)
        {
            if (placer is null || mesh.GamePath is null) return false;
            tried = true;
            if (mesh.Lod0 is not null && !lod0Clear(mesh, m)) { lod0OnRoad++; return false; }
            var M = GameMeshInstances.UeMatrix(mesh.Place * m, ue);
            if (!placer.TryAdd(mesh.GamePath, mesh.GameMaterial, tname, id, M, out _)) return false;
            foreach (var i in mesh.Used)
            {
                var r = mesh.Raw[i];
                var dev = (ue(Vector3.Transform(mesh.Pos[i], m)) - GameMeshInstances.Apply(M, r.X * 100, r.Z * 100, r.Y * 100)).Length;
                if (dev > placer.MaxVertexDeviationCm) placer.MaxVertexDeviationCm = dev;
            }
            templates[tname] = templates.GetValueOrDefault(tname) + 1;
            return true;
        }

        /// The instances placed, per template; Visuals adds the components. Only with the switch on and a game mesh
        /// offered, so a report built without either is unchanged.
        public void Report(JsonObject r)
        {
            if (placer is null || !tried) return;
            r["by_reference"] = new JsonObject
            {
                ["placed"] = placer.Summary(),
                ["templates"] = new JsonObject(templates.Select(kv => KeyValuePair.Create(kv.Key, (JsonNode?)kv.Value))),
                ["copied_lod0_on_road"] = lod0OnRoad,
            };
        }
    }

    /// The per-vertex data of the vertex just added (index Pos.Count - 1), after padding the lists for the earlier
    /// vertices of the section that had none (zero tangent = derived from the normal, the section colour).
    static void AddOwn(ProcMesh.Section s, Vector3 tan, bool flip, Vector2 uv1, Vector2 uv2, Vector2 uv3, uint colour)
    {
        int n = s.Pos.Count - 1;
        while (s.Tan.Count < n) s.Tan.Add(Vector3.Zero);
        while (s.TanFlip.Count < n) s.TanFlip.Add(false);
        while (s.Uv1.Count < n) s.Uv1.Add(Vector2.Zero);
        while (s.Uv2.Count < n) s.Uv2.Add(Vector2.Zero);
        while (s.Uv3.Count < n) s.Uv3.Add(Vector2.Zero);
        while (s.Colors.Count < n) s.Colors.Add(s.Color);
        s.Tan.Add(tan); s.TanFlip.Add(flip); s.Uv1.Add(uv1); s.Uv2.Add(uv2); s.Uv3.Add(uv3); s.Colors.Add(colour);
    }
}
