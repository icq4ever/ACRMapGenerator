using System.Numerics;

namespace AcrRef;

/// fork extension: stage-selftest's checks of the fork's own code, called from Run.
internal static partial class StageSelfTest
{
    /// The export's size counted before it is written (Visuals: the cell's 2 GiB; decor budget in bytes).
    static void SectionBytesTest(Action<bool, string> check)
    {
        var sectionBytes = ProcMesh.CheckSectionBytes();
        check(sectionBytes.Length == 0, "ProcMesh.SectionBytes = the bytes WriteSection writes" + (sectionBytes.Length > 0 ? $": {sectionBytes}" : ""));
    }

    /// The ground laid under what the car knocks over: under a bridge the road below for what stands there, the bridge's
    /// for what stands on it, and none where there is no ground (GameMeshInstances.KnockOver.cs).
    static void KnockGroundTest(Action<bool, string> check)
    {
        var problem = GameMeshInstances.SelfTestTiles();
        check(problem is null, "ground under what the car knocks over: on the road its prop stands on, over or under a bridge" + (problem is null ? "" : $": {problem}"));
    }

    /// The instances' custom data (the spectators' clothes): written and read back as the IR has it (GameMeshInstances.CustomData.cs).
    static void CustomDataTest(Action<bool, string> check)
    {
        var problem = GameMeshInstances.SelfTestCustomData();
        check(problem is null, "instances' custom data: the IR's bits, in the instances' order" + (problem is null ? "" : $": {problem}"));
    }

    /// A tape's ties on scaled poles, in the pole mesh's frame not scaled, as the game's are; with --barbed-cell <a legacy
    /// cell of Munster's>, its barbed wire written again is its bytes (GameMeshInstances.Tape.cs).
    static void TapeTest(Options o, Action<bool, string> check)
    {
        var local = GameMeshInstances.SelfTestLocal();
        check(local is null, "tape ties: a scaled, turned pole's tie back in its mesh's frame, not scaled" + (local is null ? "" : $": {local}"));
        if (o.Named.GetValueOrDefault("barbed-cell") is not { } cell) return;
        var barbed = GameMeshInstances.SelfTestBarbed(cell, o.Usmap);
        check(barbed is null, "barbed wire: the game's tapes written again from their values are their bytes" + (barbed is null ? "" : $": {barbed}"));
    }

    /// More race sectors than the host has (RaceSectors.cs): the host's four grown to eight, saved and read again.
    static void RaceSectorsTest(string root, string usmap, Action<bool, string> check)
    {
        var problem = RaceSectors.SelfTest(HostPaths.Resolve(root, HostPaths.Cell), usmap);
        check(problem is null, "race sectors: the host's four grown to eight, each with its index and components of its own" + (problem is null ? "" : $": {problem}"));
    }

    /// The living crowd: how people are put in groups; with --crowd-cell <a legacy cell of the game's with spectators>, its
    /// people written again from their values are their bytes (Crowd.cs).
    static void CrowdTest(Options o, Action<bool, string> check)
    {
        var groups = Crowd.SelfTestGroups();
        check(groups is null, "crowd: groups of those near each other, a long one in parts" + (groups is null ? "" : $": {groups}"));
        if (o.Named.GetValueOrDefault("crowd-cell") is not { } cell) return;
        var list = Crowd.SelfTestList(cell, o.Usmap);
        check(list is null, "crowd: up to 100 groups, each in the level's actor list" + (list is null ? "" : $": {list}"));
        var baked = Crowd.SelfTest(cell, o.Usmap, out int people);
        check(baked is null, $"crowd: the game's {people} people written again from their values are their bytes" + (baked is null ? "" : $": {baked}"));
    }

    /// With --pacenote-map <config/pacenote-map.toml>: the distances before and after a call without a corner (a crest on a
    /// straight) each become a row and are counted so; stage-check refuses a build whose distances are lost (#729).
    static void NoteDistanceTest(Options o, Action<bool, string> check)
    {
        if (o.Named.GetValueOrDefault("pacenote-map") is not { } map) return;
        Pacenotes.Dr2Token Corner(int call, double at) => new(call, 1, at - 90, "corner", "left", "4", null, [], CornerStartGate: at, CornerEndGate: at + 20);
        Pacenotes.Dr2Token Note(int call, double at) => new(call, 1, at - 90, "note", null, null, null, [], CornerStartGate: at, CornerEndGate: at + 10, Extras: ["Crest"]);
        Pacenotes.Dr2Token Dist(int call, double at, double metres) => new(call, 2, at - 90, "distance", null, null, metres, []);
        // corner 200-220, 100 m, crest 320-330, 60 m, corner 390-410, 80 m, crest 490-500, then the finish at 700
        List<Pacenotes.Dr2Token> tokens = [Corner(1, 200), Dist(1, 200, 100), Note(2, 320), Dist(2, 320, 60), Corner(3, 390), Dist(3, 390, 80), Note(4, 490),
                                           new(5, 1, 650, "finish", null, null, null, [])];
        var line = Curvature.FromPoints(Enumerable.Range(0, 1000).Select(i => ((double)i, 0.0)).ToList());
        var report = new System.Text.Json.Nodes.JsonObject();
        var rows = Pacenotes.Generate(tokens, x => x, line, 100, 700, 800, Toml.Load(map), report);
        var d = report["distance_calls"]!;
        int used = d["rows_called_with_dr2_value"]!.GetValue<int>(), lost = d["dr2_dropped_corner_not_adjacent"]!.GetValue<int>(), doubled = d["dr2_superseded"]!.GetValue<int>();
        var said = rows.SelectMany(r => r.Tokens).Where(t => t.StartsWith("Dist")).ToList();
        bool inOrder = string.Join(" ", said).Contains("Dist100 Dist60 Dist80");
        check(used == 3 && lost == 0 && doubled == 0 && inOrder,
              $"pacenotes: the distances round calls without a corner: {used} of 3 a row, {lost} dropped, {doubled} superseded ({string.Join(" ", said)})");
    }

    /// A mesh in a texture of its own (VisualObjects.OwnTexture.cs).
    static void OwnTextureTest(Action<bool, string> check)
    {
        var bad = VisualObjects.OwnTextureSelfTest();
        check(bad is null, "acr_texture: a mesh drawn with its own UVs in its texture's section" + (bad is null ? "" : $": {bad}"));
    }

    /// The ground levelled for the service park (ServicePark.FlattenGround): where two of its sections meet, on the slope
    /// round the pad too, both have the same normal, so the light does not break between their textures.
    static void PadLightTest(Action<bool, string> check)
    {
        static Vector3 Point(int i, int j) => new(i * 200, j * 200, 500 * MathF.Sin(i * 0.2f) * MathF.Cos(j * 0.17f));
        var parts = new[] { new ProcMesh.Section(), new ProcMesh.Section() };   // in turns, 5 cells wide
        var ids = new Dictionary<(int, int, int), uint>();
        const int N = 60;
        for (int j = 0; j < N; j++)
            for (int i = 0; i < N; i++)
            {
                int of = i / 5 % 2; var s = parts[of];
                uint At(int x, int y)
                {
                    if (ids.TryGetValue((of, x, y), out var v)) return v;
                    s.Pos.Add(Point(x, y)); s.Nrm.Add(Vector3.UnitZ); s.Uv.Add(Vector2.Zero);
                    return ids[(of, x, y)] = (uint)s.Pos.Count - 1;
                }
                s.Idx.AddRange([At(i, j), At(i, j + 1), At(i + 1, j), At(i + 1, j), At(i, j + 1), At(i + 1, j + 1)]);
            }
        var rep = ServicePark.FlattenGround(new ServicePark.Pad(0, 60, 60, 8, -15, 15, -15, 15), parts, new System.Text.Json.Nodes.JsonArray("terrain:a", "terrain:b"));
        var other = new Dictionary<Vector3, Vector3>();
        for (int i = 0; i < parts[0].Pos.Count; i++) other[parts[0].Pos[i]] = parts[0].Nrm[i];
        int shared = 0, broken = 0;
        for (int i = 0; i < parts[1].Pos.Count; i++)
            if (other.TryGetValue(parts[1].Pos[i], out var n)) { shared++; if (Vector3.Distance(n, parts[1].Nrm[i]) > 1e-4f) broken++; }
        check(rep.Count == 2 && shared > 0 && broken == 0, $"service park pad: {broken} of {shared} points shared by two ground sections with a normal of their own in each");
    }

    /// The dirt roads' materials (RoadSoil.cs), with --visuals <config/visuals.toml>; without the templates (a legacy root
    /// extracted before them) nothing to do.
    static void RoadSoilTest(string root, Options o, Action<bool, string> check)
    {
        if (o.Named.GetValueOrDefault("visuals") is not { } visuals) return;
        var cfg = Toml.Load(visuals);
        var missing = new[] { "soil_mic_template", "edge_road_mic_template" }.Select(k => cfg.Str("dr2_textures", k)).FirstOrDefault(t => !File.Exists(Path.Combine(root, "acr", "Content", t["/Game/".Length..] + ".uasset")));
        if (missing is null) RoadSoil.SelfTest(root, visuals, check);
        else Console.WriteLine($"SKIP road looks: no {missing} in {root}");
    }

    /// The painted lines' material (RoadMarks.cs), with --visuals <config/visuals.toml>: the game's template with our three
    /// textures and none of its own.
    static void RoadMarksTest(string root, Options o, Action<bool, string> check)
    {
        if (o.Named.GetValueOrDefault("visuals") is not { } visuals) return;
        var cfg = Toml.Load(visuals); var tpl = cfg.Str("dr2_textures", "road_marks_mic_template");
        if (!File.Exists(Path.Combine(root, "acr", "Content", tpl["/Game/".Length..] + ".uasset"))) { Console.WriteLine($"SKIP painted lines: no {tpl} in {root}"); return; }
        var tmp = Directory.CreateTempSubdirectory("acr-ref-marks-").FullName;
        try
        {
            const string at = "/Game/AcrMg/SelfTest";
            var path = new Dr2Materials(cfg, tmp, root, tmp, at).MarksMic("road_marks", at + "/Tex/T_road_marks");
            var pkg = new LegacyPackage(Path.Combine(tmp, "acr", "Content", path["/Game/".Length..] + ".uasset"));
            var textures = Enumerable.Range(0, pkg.ImportCount).Where(i => pkg.ImportClassName(i) == "Texture2D").Select(i => pkg.ImportName(-pkg.ImportOuter(i) - 1)).ToList();
            check(pkg.PackageName == path && textures.Count == 3 && textures.All(t => t.StartsWith(at + "/Tex/")), $"painted lines: a copy of {tpl} with {string.Join(", ", textures)}");
        }
        finally { Directory.Delete(tmp, true); }
    }

    /// Another region's dust and tyre marks put into the host's level (WheelEffects.cs); without the level (a root of the four
    /// packages above only) nothing to do.
    static void WheelEffectsTest(string root, string usmap, Action<bool, string> check)
    {
        var level = Path.Combine(root, Scenery.Persistent + ".umap");
        if (!File.Exists(level)) return;
        var problem = WheelEffects.SelfTest(level, usmap);
        check(problem is null, "wheel effects: Greece's set put into the host's level reads back, every other export as it was" + (problem is null ? "" : $": {problem}"));
    }

    /// The replay's cameras: their values written back as they were, more of them added to the actor (ReplayCameras.cs).
    static void ReplayCamerasTest(string root, string usmap, Action<bool, string> check)
    {
        var problem = ReplayCameras.SelfTest(HostPaths.Resolve(root, HostPaths.Cell), usmap);
        check(problem is null, "replay cameras: the host's values written back are its bytes; a list grown to 80 reads back, the host's own as they were" + (problem is null ? "" : $": {problem}"));
    }

    /// GameMeshInstances: appending exports to the host cell. One export (a copy of the SplinesActor's
    /// Root, under a new name, with a new import) is appended and made a dependency of the actor; the saved package
    /// reloads with every original export's entry fields and data unchanged, the new export and both dependency lists
    /// read back, and saving the reloaded package reproduces it byte for byte. Cluster trees over random instances pass
    /// the stage-check tree checks.
    static void AppendTest(string root, Action<bool, string> check)
    {
        var path = HostPaths.Resolve(root, HostPaths.Cell);
        var pkg = new LegacyPackage(path);
        int n0 = pkg.ExportCount, i0 = pkg.ImportCount;
        int actor = Enumerable.Range(0, n0).Single(e => pkg.ExportClass(e) == "SplinesActor");
        int rootComp = Enumerable.Range(0, n0).Single(e => pkg.ExportOuter(e) == actor + 1 && pkg.ExportName(e) == "Root");
        var before = Enumerable.Range(0, n0).Select(e => (pkg.ExportName(e), pkg.ExportClass(e), pkg.ExportOuter(e), pkg.GetExportData(e), pkg.ExportDeps(e).Select(d => (d.kind, d.index)).ToList())).ToList();
        var actorDeps = pkg.ExportDeps(actor).Select(d => (d.kind, d.index)).ToList();
        int engine = pkg.FindImport("/Script/CoreUObject", "Package", 0, "/Script/Engine");
        int cls = pkg.FindOrAddImport("/Script/CoreUObject", "Class", engine, "AcrMgSelfTestClass");
        var data = pkg.GetExportData(rootComp);
        int added = pkg.AddExport(cls, 0, actor + 1, "AcrMgSelfTest", 2, 0, true, data);
        pkg.SetExportDeps(added - 1, [], [rootComp + 1], [cls], [actor + 1]);
        pkg.AddExportDep(actor, "CBS", added);
        var (h, u) = pkg.Save();
        var tmp = Path.Combine(Path.GetTempPath(), $"acrref-selftest-{Environment.ProcessId}");
        Directory.CreateDirectory(tmp);
        try
        {
            var file = Path.Combine(tmp, Path.GetFileName(path));
            File.WriteAllBytes(file, h);
            File.WriteAllBytes(Path.ChangeExtension(file, ".uexp"), u);
            var back = new LegacyPackage(file);
            bool same = Enumerable.Range(0, n0).All(e => back.ExportName(e) == before[e].Item1 && back.ExportClass(e) == before[e].Item2 && back.ExportOuter(e) == before[e].Item3
                && back.GetExportData(e).AsSpan().SequenceEqual(before[e].Item4)
                && (e == actor || back.ExportDeps(e).Select(d => (d.kind, d.index)).SequenceEqual(before[e].Item5)));
            var newDeps = back.ExportDeps(added - 1).Select(d => (d.kind, d.index)).ToList();
            bool appended = back.ExportCount == n0 + 1 && back.ImportCount == i0 + 1 && back.ExportName(added - 1) == "AcrMgSelfTest_1"
                && back.ExportClass(added - 1) == "AcrMgSelfTestClass" && back.ExportOuter(added - 1) == actor + 1 && back.GetExportData(added - 1).AsSpan().SequenceEqual(data)
                && newDeps.SequenceEqual([("CBS", rootComp + 1), ("SBC", cls), ("CBC", actor + 1)])
                && back.ExportDeps(actor).Select(d => (d.kind, d.index)).ToHashSet().SetEquals(actorDeps.Append(("CBS", added)));
            var (h2, u2) = back.Save();
            check(same && appended && h2.AsSpan().SequenceEqual(h) && u2.AsSpan().SequenceEqual(u),
                  $"LegacyPackage appended export: {Path.GetFileName(path)} {n0} -> {back.ExportCount} exports, original exports unchanged, the new one and the actor's dependency on it read back, re-save byte-identical");
        }
        finally { Directory.Delete(tmp, true); }
        var trees = new List<string>();
        bool ok = true;
        foreach (var (count, leaf) in new[] { (1, 1), (6, 1), (56, 1), (200, 79), (3000, 16), (5000, 1) })
        {
            var (problem, nodes) = GameMeshInstances.SelfTestTree(count, leaf, count);
            ok &= problem is null;
            trees.Add($"{count}/{leaf}: {nodes} nodes{(problem is null ? "" : $" ({problem})")}");
        }
        check(ok, $"cluster trees (instances/per leaf: nodes): {string.Join(", ", trees)}");
    }
}
