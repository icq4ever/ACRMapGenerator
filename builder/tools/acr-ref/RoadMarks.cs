using System.Numerics;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the painted lines of a Stage IR's `road_marks` (docs/stage-ir.md): thin meshes just above the
/// road, drawn as the game draws its own markings, in a decal material: a copy of [dr2_textures] road_marks_mic_template
/// with the IR's paint texture (its alpha: what is left of the paint) and flat maps. One section, SectionName; render only,
/// as every other, and not kept out of the road corridor: it lies on the road.
internal static class RoadMarks
{
    public const string SectionName = "marks";

    /// The two files of a stage's marks; null: it has none, or they are not drawn (without [textured]).
    static (string Mesh, string Texture)? Files(StageBuild.Ir ir, Visuals.Options opt)
    {
        if (!opt.Textured || opt.Dr2 || ir.Json["road_marks"] is not JsonObject m) return null;
        string At(string key) => Path.Combine(ir.Dir, m[key]!.GetValue<string>().Replace('/', Path.DirectorySeparatorChar));
        var (mesh, texture) = (At("file"), At("texture"));
        foreach (var f in new[] { mesh, texture })
            if (!File.Exists(f)) throw new FileNotFoundException($"stage.json has road_marks, but there is no {f}");
        return (mesh, texture);
    }

    /// Whether the stage has marks to draw, so needs the material writer.
    public static bool Used(StageBuild.Ir ir, Visuals.Options opt) => Files(ir, opt) is not null;

    public static void AddSection(StageBuild.Ir ir, StageBuild.Placement pl, Visuals.Options opt, List<ProcMesh.Section> sections, List<int> mats,
                                  JsonArray sectionNames, Dr2Materials? dr2, Func<string, string, int> matPath, JsonObject report)
    {
        if (Files(ir, opt) is not var (mesh, texture) || dr2 is null) return;
        var s = Read(mesh, p => { var u = pl.ToUe(p); return new Vector3((float)u.X, (float)u.Y, (float)u.Z); });
        if (s.Idx.Count == 0) return;
        var mic = dr2.MarksMic("road_marks", dr2.TextureFromFile(texture, "road_marks"));
        sections.Add(s); sectionNames.Add(SectionName); mats.Add(matPath(mic, "MaterialInstanceConstant"));
        report["road_marks"] = new JsonObject { ["triangles"] = s.Idx.Count / 3, ["material"] = mic };
    }

    /// The marks as a section: every triangle facing up, U along the tangent.
    internal static ProcMesh.Section Read(string file, Func<double[], Vector3> ue)
    {
        var s = new ProcMesh.Section();
        foreach (var prim in new Glb(file).Primitives(withUv: true))
        {
            var uv = prim.Uv[0] ?? throw new InvalidDataException($"{file}: no UVs");
            int first = s.Pos.Count;
            for (int i = 0; i < prim.Positions.Length / 3; i++)
            {
                s.Pos.Add(ue([prim.Positions[i * 3], prim.Positions[i * 3 + 1], prim.Positions[i * 3 + 2]]));
                s.Uv.Add(new Vector2(uv[i * 2], uv[i * 2 + 1])); s.Nrm.Add(Vector3.Zero);
            }
            for (int t = 0; t + 2 < prim.Indices.Length; t += 3)
                Visuals.AddTri(s, first + (int)prim.Indices[t], first + (int)prim.Indices[t + 1], first + (int)prim.Indices[t + 2]);
        }
        for (int i = 0; i < s.Nrm.Count; i++) s.Nrm[i] = s.Nrm[i] == Vector3.Zero ? Vector3.UnitZ : Vector3.Normalize(s.Nrm[i]);
        return s;
    }
}
