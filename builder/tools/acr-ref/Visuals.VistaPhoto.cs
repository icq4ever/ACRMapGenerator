using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages): the vista in one photo from above, as the game's own background terrain is drawn: a copy of
/// Hafren's background material (vista_photo_mic_template) with the Stage IR's render/vista_photo.dds, which covers the bounds of
/// render/vista.glb north up, laid by the vista's UVs. Without the file the vista keeps [textured] vista.
internal static partial class Visuals
{
    static string VistaPhoto(StageBuild.Ir ir) => Path.Combine(ir.Dir, "render", "vista_photo.dds");

    /// The relief finer than the vista's mesh, as a normal map in the frame of its own normals (null: none, drawn flat).
    static string? VistaNormal(StageBuild.Ir ir) => Path.Combine(ir.Dir, "render", "vista_normal.dds") is var f && File.Exists(f) ? f : null;

    /// Whether the vista is drawn in a photo: the texture and MIC writer is made for it too.
    internal static bool HasVistaPhoto(StageBuild.Ir ir, Options opt) => opt.Vista && opt.Textured && !opt.Dr2 && File.Exists(VistaPhoto(ir));

    /// The vista's material with the photo and its relief; its UVs, one over its bounds, and the tangents along them.
    static string DrawVistaPhoto(ProcMesh.Section vista, JsonObject report, StageBuild.Ir ir, Dr2Materials dr2)
    {
        (vista.Uv, vista.Uv1) = (vista.Uv1, new());
        var normal = VistaNormal(ir);
        if (normal is not null) NativeGround.BoxTangents(vista);
        report["photo"] = "render/vista_photo.dds, plan-projected over the vista bounds";
        report["relief"] = normal is not null;
        return dr2.VistaPhotoMic(VistaPhoto(ir), normal);
    }

    /// stage-check: the vista's tangents, when its relief is drawn.
    static void CheckVistaRelief(JsonNode? report, ProcMesh.Section vista, Action<bool, string> c)
    {
        if (report?["relief"]?.GetValue<bool>() != true) return;
        var (tri, wrong, bent) = NativeGround.CheckTangents(vista);
        c(tri > 0 && wrong <= tri / 10000, $"visuals: vista relief: tangents along the photo's UVs on {tri - wrong} of {tri} triangles ({bent} sharply bent left out)");
    }
}

internal sealed partial class Dr2Materials
{
    /// The game's background terrain material with the photo and the normal map (null: flat). Its shader reads the mesh's UVs (WorldPositionUV off).
    public string VistaPhotoMic(string dds, string? normal)
    {
        const string sec = "dr2_textures", name = "vista_photo";
        if (_mics.TryGetValue(name, out var known)) return known;
        var tpl = _cfg.Str(sec, "vista_photo_mic_template");
        var pkg = new LegacyPackage(LegacyFile(tpl));
        var path = $"{_root}/Mat/MI_{name}";
        static string Obj(string p) => p[(p.LastIndexOf('/') + 1)..];
        void Rename(string from, string to)
        {
            int i = pkg.FindName(from);
            if (i < 0) throw new InvalidDataException($"{tpl}: name {from} not found");
            pkg.RenameName(i, to);
        }
        string Tex(string file, bool linear)
        {
            var d = new Dds(file);
            return Texture(Path.GetFileNameWithoutExtension(file), d.Format, linear, d.Width, d.Height, d.Mips, (int)_cfg.Num(sec, "vista_photo_max_size"));
        }
        foreach (var (key, tex) in new[] { ("vista_photo_mic_base_texture", Tex(dds, false)), ("vista_photo_mic_normal_texture", normal is null ? Normal() : Tex(normal, true)) })
        {
            var old = _cfg.Str(sec, key);
            int imp = Enumerable.Range(0, pkg.ImportCount).Single(i => pkg.ImportName(i) == old && pkg.ImportClassName(i) == "Texture2D");
            Rename(pkg.ImportName(-pkg.ImportOuter(imp) - 1), tex);
            Rename(old, Obj(tex));
        }
        SetParameter(pkg, tpl, "UVRotation", 0);   // the UVs are the photo's own already
        SetParameter(pkg, tpl, "UVDivide", 1);
        Rename(pkg.ExportName(0), Obj(path));
        Rename(pkg.PackageName, path);
        pkg.SetPackageName(path);
        pkg.SaveTo(PackageFile(path));
        Log.Add($"{path}: {Path.GetFileName(dds)}{(normal is null ? "" : $" and {Path.GetFileName(normal)}")} in {tpl}");
        return _mics[name] = path;
    }
}
