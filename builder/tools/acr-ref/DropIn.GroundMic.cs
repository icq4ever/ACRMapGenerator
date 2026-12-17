using System.Buffers.Binary;

namespace AcrRef;

/// fork extension (IR stages): the material the native ground's classes are mixed in (NativeGround.Blend.cs), and the road
/// edge's materials (EdgeMic, EdgeRoadMic) in the same colours.
internal sealed partial class Dr2Materials
{
    /// A texture of the mixed ground: with its maps (null: flat), its repeat and how the game draws it.
    internal sealed record GroundLayer(string Colour, NativeGround.ReliefMaps? Maps, double TileM, NativeGround.Look Look);

    /// The vertex values for none of a layer, the least of it, the most and all of it (ground_mic_mix).
    public float[] GroundMix => _cfg.Arr("dr2_textures", "ground_mic_mix") is { Length: 4 } a ? a.Select(Convert.ToSingle).ToArray() : throw new InvalidDataException("[dr2_textures] ground_mic_mix: four numbers");

    /// A copy of the game's service park ground (ground_mic_template) with four other textures, by the vertex colour's R, G, B
    /// and A over each other; null: that layer keeps the template's, for sections that do not use it. It lays them from
    /// straight above by the world's metres, whatever the UVs.
    public string GroundMic(string name, IReadOnlyList<GroundLayer?> layers)
    {
        if (_mics.TryGetValue(name, out var known)) return known;
        const string sec = "dr2_textures";
        var tpl = _cfg.Str(sec, "ground_mic_template");
        var pkg = new LegacyPackage(LegacyFile(tpl));
        var path = $"{_root}/Mat/MI_{Clean(name)}";
        static string Obj(string p) => p[(p.LastIndexOf('/') + 1)..];
        int Find(string n) => pkg.FindName(n) is var i and >= 0 ? i : throw new InvalidDataException($"{tpl}: name {n} not found");
        void Put(int i, string to)   // two names change places rather than one being there twice
        {
            int j = pkg.FindName(to); string from = pkg.Names[i];
            if (i == j) return;
            pkg.RenameName(i, to);
            if (j >= 0) pkg.RenameName(j, from);
        }
        string[] Names(string key) => _cfg.Arr(sec, key).Cast<string>().ToArray();
        var (colours, normals, packed) = (Names("ground_mic_textures"), Names("ground_mic_normals"), Names("ground_mic_packed"));
        // a texture's package and object name by where the template has them, looked up before any is changed
        var places = new List<(int at, string to)>();
        for (int i = 0; i < layers.Count; i++)
        {
            if (layers[i] is not { } l) continue;
            var dir = colours[i][..(colours[i].LastIndexOf('/') + 1)];
            foreach (var (from, to) in new[] { (colours[i], l.Colour), (dir + normals[i], l.Maps?.Normal ?? Normal()), (dir + packed[i], l.Maps?.Orm ?? Orm()) })
                places.AddRange([(Find(from), to), (Find(Obj(from)), Obj(to))]);
        }
        // a flat map several layers share can be there only once: the others keep the template's
        var given = new HashSet<string>();
        foreach (var (at, to) in places) if (given.Add(to)) Put(at, to);
        foreach (var (from, to) in Names("ground_mic_spare").Zip(Names("ground_mic_spare_to"))) Put(Find(from), to);
        foreach (var (p, v) in Names("ground_mic_set").Zip(_cfg.Arr(sec, "ground_mic_set_values"))) SetParameter(pkg, tpl, p, Convert.ToSingle(v));
        var gain = _cfg.Arr(sec, "ground_mic_gain").Select(Convert.ToSingle).ToArray(); var shine = _cfg.Arr(sec, "ground_mic_specular").Select(Convert.ToSingle).ToArray();
        for (int i = 0; i < layers.Count; i++)
        {
            if (layers[i] is not { Look: var look } l) continue;
            string m = $"Material{i + 1}";
            SetParameter(pkg, tpl, m + "AlbedoControls", 1 / gain[i], look.Saturation, 1, 0);
            SetParameter(pkg, tpl, m + "Tint", [.. look.Tint, 1]);
            SetParameter(pkg, tpl, m + "Size", (float)l.TileM);
            SetParameter(pkg, tpl, m + "NormalIntensity", look.Normal);
            SetParameter(pkg, tpl, m + "Specular", look.Specular * shine[i]);
        }
        Put(Find(pkg.ExportName(0)), Obj(path));
        Put(Find(pkg.PackageName), path);
        pkg.SetPackageName(path);
        pkg.SaveTo(PackageFile(path));
        Log.Add($"{path}: {string.Join(", ", layers.Select((l, i) => $"{"RGBA"[i]} {l?.Colour ?? "-"}"))}");
        return _mics[name] = path;
    }

    /// Where a parameter's value is in a material instance's export data (SetParameter's), -1: not there.
    static int ValueAt(LegacyPackage pkg, string parameter)
    {
        if (pkg.FindName(parameter) is not (var name and >= 0)) return -1;
        var key = new byte[13]; BinaryPrimitives.WriteInt32LittleEndian(key, name); key[8] = 2; key.AsSpan(9).Fill(0xFF);
        return pkg.GetExportData(0).AsSpan().IndexOf(key) is var p and >= 0 ? p + 13 : -1;
    }

    static bool Reads(LegacyPackage pkg, string parameter, int from, float[] want) =>
        ValueAt(pkg, parameter) is var p and >= 0 && want.Select((x, i) => Math.Abs(BitConverter.ToSingle(pkg.GetExportData(0), p + (from + i) * 4) - x) < 1e-3f).All(x => x);
    internal static bool Reads(string file, string parameter, params float[] want) => Reads(new LegacyPackage(file), parameter, 0, want);

    /// What is not in a written GroundMic as `layers` (R, G, B, A; null: not looked at) say, read back from the file: empty if all is.
    /// A texture another container holds has no name after a round trip of ours alone: only its numbers are compared then.
    internal static List<string> GroundMicProblems(string file, IReadOnlyList<GroundLayer?> layers)
    {
        var pkg = new LegacyPackage(file); var bad = new List<string>(); var data = pkg.GetExportData(0);
        int At(string parameter) => ValueAt(pkg, parameter);
        bool Is(string parameter, int from, params float[] want) => Reads(pkg, parameter, from, want);
        string? Texture(string parameter)
        {
            if (At(parameter) is not (var p and >= 0) || BitConverter.ToInt32(data, p) is not (var i and < 0) || -i > pkg.ImportCount) return "none";
            return pkg.ImportClassName(-i - 1) == "Texture2D" && pkg.ImportName(-i - 1) is var n && n != "UnknownExport" ? n : null;
        }
        for (int i = 0; i < layers.Count; i++)
        {
            if (layers[i] is not { } l) continue;
            string m = $"Material{i + 1}", stem = l.Colour[(l.Colour.LastIndexOf('/') + 1)..];
            foreach (var (part, want) in new[] { ("Color", l.Colour), ("Normal", l.Maps?.Normal), ("Packed", l.Maps?.Orm) })
                if (want is not null && Texture(m + part) is { } drawn && drawn != want[(want.LastIndexOf('/') + 1)..]) bad.Add($"{"RGBA"[i]} draws {drawn}, not {stem}'s");
            if (!Is(m + "Size", 0, (float)l.TileM) || !Is(m + "Tint", 0, l.Look.Tint) || !Is(m + "AlbedoControls", 1, l.Look.Saturation) || !Is(m + "NormalIntensity", 0, l.Look.Normal)) bad.Add($"{"RGBA"[i]} not as {stem} is drawn");
        }
        return bad;
    }

    readonly HashSet<string> _graded = new();

    /// The ground in a road edge's material (EdgeMic's or EdgeRoadMic's, as written) as the mixed ground beside it draws the same
    /// texture. plain: the gain that material was given for M_Simple's plain texture x 1.5.
    public void GradeEdge(string path, bool road, double plain, NativeGround.Look look)
    {
        if (!_graded.Add(path)) return;
        var pkg = new LegacyPackage(PackageFile(path)); float gain = (float)(plain / 1.5);
        if (road)   // EdgeRoadMic: a terrain layer of its own
        {
            int spare = pkg.FindName(_cfg.Str("dr2_textures", "ground_mic_edge_spare"));
            if (spare < 0) throw new InvalidDataException($"{path}: no ground_mic_edge_spare");
            pkg.RenameName(spare, "Material1Tint");
            SetParameter(pkg, path, "Material1AlbedoControls", gain, look.Saturation, 1, 0);
            SetParameter(pkg, path, "Material1Tint", [.. look.Tint, 1]);
            SetParameter(pkg, path, "Material1Specular", look.Specular);
            SetParameter(pkg, path, "Material1NormalIntensity", look.Normal);
        }
        else   // EdgeMic: its trim has a tint only, so the saturation as it changes the texture's mean colour
        {
            var mean = look.Mean ?? [1, 1, 1]; float grey = 0.2126f * mean[0] + 0.7152f * mean[1] + 0.0722f * mean[2];
            float Tint(int c) => gain * look.Tint[c] * (grey + (mean[c] - grey) * look.Saturation) / mean[c];
            SetParameter(pkg, path, "Base_Tint_Exterior", Tint(0), Tint(1), Tint(2));
            SetParameter(pkg, path, "Trim_SpecularExteriorNear", look.Specular);
            SetParameter(pkg, path, "TrimExtNormalStrength", look.Normal);
        }
        pkg.SaveTo(PackageFile(path));
    }

    string PackageFile(string path) => Path.Combine(_outRoot, "acr", "Content", path["/Game/".Length..].Replace('/', Path.DirectorySeparatorChar) + ".uasset");
}
