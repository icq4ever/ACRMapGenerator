namespace AcrRef;

/// fork extension (IR stages): the material the painted lines are drawn in (RoadMarks.cs).
internal sealed partial class Dr2Materials
{
    /// A copy of the game's road markings (road_marks_mic_template, a deferred decal) with `paint` as its colour and opacity
    /// texture and flat maps, as its own maps follow its own texture's strips.
    public string MarksMic(string name, string paint)
    {
        if (_mics.TryGetValue(name, out var known)) return known;
        const string sec = "dr2_textures";
        var tpl = _cfg.Str(sec, "road_marks_mic_template");
        if (!File.Exists(LegacyFile(tpl))) throw new FileNotFoundException($"{name}: no {LegacyFile(tpl)}: the painted lines are drawn in a copy of {tpl}, which mods/additive/build.ps1 takes from the installed game");
        var pkg = new LegacyPackage(LegacyFile(tpl));
        var path = $"{_root}/Mat/MI_{Clean(name)}";
        static string Obj(string p) => p[(p.LastIndexOf('/') + 1)..];
        void Rename(string from, string to)
        {
            if (pkg.FindName(from) is not (var i and >= 0)) throw new InvalidDataException($"{tpl}: name {from} not found");
            pkg.RenameName(i, to);
        }
        var old = _cfg.Arr(sec, "road_marks_mic_textures").Cast<string>().ToArray();
        foreach (var (from, to) in old.Zip([paint, Orm(), Normal()])) { Rename(from, to); Rename(Obj(from), Obj(to)); }
        Rename(pkg.ExportName(0), Obj(path));
        Rename(pkg.PackageName, path);
        pkg.SetPackageName(path);
        pkg.SaveTo(PackageFile(path));
        Log.Add($"{path}: {tpl} with {paint}");
        return _mics[name] = path;
    }
}
