using System.Buffers.Binary;
using System.Text;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// (fork extension) A stage's variants (stage.json `variants`, docs/ir-stages.md "Variants"): a shorter one, the other
/// direction, listed together under one track as the game's own are. They share the level, and with it the collision,
/// the sky and everything drawn; each has its own gameplay cell (road splines, start, sectors, finish, stop, respawn
/// walls, gantries) and its own pace notes.
///
/// How the game picks one: the variant's row names the data layers to load (DT_TracksVariants DataLayers), and a World
/// Partition cell loads while one of its layers is active. Hafren South has four layers (gameplay and rally props of
/// its two directions) and for each of them one cell, not spatially loaded, with that layer alone: four places for a
/// gameplay cell (Slots). Every one is made from the forward gameplay cell, as the only one of a stage without
/// variants is; the rest of Hafren's cells get a layer that no variant loads.
///
/// What is drawn is in that gameplay cell for a stage without variants. Here it would be needed in each, hundreds of MB
/// a time, so it goes to a level of its own, always loaded (SharedLevel; as the marshals' and the service park's are),
/// owned by a plain actor (GameMeshInstances.StageActor) instead of the gameplay actors, which are taken out of it.
///
/// The marshals (Marshals.BuildDrives): each variant's at its own start and stop, in two more cells loaded with its layer
/// alone. Hafren's other cells are loaded by distance to their square of its grid, and a longer stage lies mostly outside
/// that grid: the ones taken are made like the gameplay cells, not spatially loaded, in the grid's top level (Unspatial).
internal static class Variants
{
    const string World = "WalesS4HafrenSouth", HostCell = "22VG0QIP9ATUQI633K86KWPFP";
    const string Table = "DT_PacenoteHafrenSouthForward", TablePackage = "/Game/Data/Pacenote/Tables/" + Table;
    const string SharedName = "StageVisuals";
    public const string SharedLevel = $@"acr\Content\Levels\{World}\{SharedName}";
    /// A layer name that is none of the level's: nothing activates it.
    const string NoLayer = "DataLayer_AcrMgNone";

    /// Hafren's cells and layers, in the order the variants take them; DataLayers: the layer's row in DT_DataLayers,
    /// which the spec's variant row names (gen-ir-spec.ps1 has the same list).
    static readonly (string cell, string layer)[] Slots =
    [
        (HostCell, "DataLayer_BE01CD964559FE7DF04AF19AE47AF47A"),                      // HafrenSouthFullForwardGameplayActors
        ("7FF9A0XR2HIRJVFZU6AEAFHMU", "DataLayer_B42F85194792839167406C971316902E"),   // HafrenSouthFullReverseGameplayActors
        ("1LS8FPM8JIMX697U3QIPKC01K", "DataLayer_E8A330AF4A39FA1008DA5DB320303166"),   // HafrenSouthFullForwardRallyProps
        ("BGX49LHZC23L8K2N5YQKY2TIG", "DataLayer_C2CDF8EA4FD154BD45E63F93ACB7BD69"),   // HafrenSouthFullReverseRallyProps
    ];

    /// One way to drive the stage: the first is the full stage (its Ir the main one), the rest its variants.
    internal sealed class Drive(StageBuild.Ir ir, string name, int slot)
    {
        public readonly StageBuild.Ir Ir = ir;
        public readonly string Name = name;
        public bool Full => slot == 0;
        public string CellName => Slots[slot].cell;
        public string Layer => Slots[slot].layer;
        /// Its gameplay cell and pace note table under a legacy root.
        public string Cell => $@"acr\Content\Levels\{World}\_Generated_\{CellName}";
        public string Pacenote => Full ? HostPaths.Pacenote : $@"acr\Content\Levels\{World}\{TableName}";
        string TableName => Full ? Table : "DT_Pacenote_" + Name;

        /// Its start and finish gantries, taken while the visuals were built (PlaceGates), written into its cell.
        public GameMeshInstances? Gates;
        public JsonObject? GatesReport;
        /// Its road as its gameplay cell has it (StageBuild.BuildCell), for its marshals.
        public StageBuild.CellInfo? Info;
        public RoadCorridor? Road;
        /// Hafren's cells that hold its marshals (Marshals.BuildDrives), each with the box they stand in (UE cm).
        public readonly Dictionary<string, (V3 lo, V3 hi)> MarshalCells = [];

        /// The pace note table's package and object under this variant's name (below the level's folder: relocated with it).
        public void NameTable(LegacyPackage pkg)
        {
            if (Full) return;
            string to = $"/Game/Levels/{World}/{TableName}";
            Rename(pkg, TablePackage, to);
            Rename(pkg, Table, TableName);
            pkg.SetPackageName(to);
        }

        /// The host gameplay cell as this variant's: its pace note table, its gantries, the cell's own name.
        public void Finish(LegacyPackage cell, string usmap, JsonObject report)
        {
            if (Gates is { Count: > 0 })
            {
                var rep = GatesReport!["by_reference"]!.DeepClone().AsObject();
                foreach (var (k, v) in Gates.Write(cell, ReplayCameras.Mappings(usmap))) rep[k] = v?.DeepClone();
                report["gantries"] = rep;
            }
            if (Full) return;
            Rename(cell, TablePackage, $"/Game/Levels/{World}/{TableName}");
            Rename(cell, Table, TableName);
            RenameCell(cell, HostCell, CellName);
        }
    }

    /// A copy of one of Hafren's cells as another of them: its names, its package and the level's runtime cell.
    internal static void RenameCell(LegacyPackage cell, string fromCell, string toCell)
    {
        if (fromCell.Length != toCell.Length) throw new ArgumentException($"cell names {fromCell} and {toCell} differ in length");
        var names = cell.Names.ToList();
        int renamed = 0;
        for (int i = 0; i < names.Count; i++)
            if (names[i].Contains(fromCell)) { cell.RenameName(i, names[i].Replace(fromCell, toCell)); renamed++; }
        cell.SetPackageName($"/Game/Levels/{World}/_Generated_/{toCell}");
        // the level's WorldPartitionRuntimeCell: a string in its data, the names equally long
        byte[] from = Encoding.ASCII.GetBytes(fromCell), to = Encoding.ASCII.GetBytes(toCell);
        int level = Marshals.Level(cell), paths = 0;
        var d = (byte[])cell.GetExportData(level).Clone();
        for (int at = d.AsSpan().IndexOf(from); at >= 0; at = d.AsSpan().IndexOf(from)) { to.CopyTo(d, at); paths++; }
        if (renamed == 0 || paths != 1) throw new InvalidDataException($"the cell {fromCell} names itself {renamed} times and its runtime cell {paths} times (expected 1 or more, and 1)");
        cell.SetExportData(level, d);
    }

    static void Rename(LegacyPackage pkg, string from, string to)
    {
        int i = pkg.FindName(from);
        if (i < 0) throw new InvalidDataException($"{pkg.PackageName}: no name {from}");
        pkg.RenameName(i, to);
    }

    /// The full stage and its variants; null: a stage without variants, built as ever.
    public static List<Drive>? Load(StageBuild.Ir main)
    {
        if (main.Json["variants"] is not JsonArray { Count: > 0 } listed) return null;
        if (listed.Count >= Slots.Length) throw new InvalidDataException($"{listed.Count} variants besides the full stage: the host level has room for {Slots.Length - 1}");
        var all = new List<Drive> { new(main, "full", 0) };
        foreach (var v in listed)
        {
            string name = v!["name"]!.GetValue<string>();
            if (name.Length == 0 || !name.All(c => char.IsAsciiLetterOrDigit(c) || c == '_') || all.Any(d => d.Name == name)) throw new InvalidDataException($"variant name '{name}'");
            all.Add(new(StageBuild.Ir.LoadVariant(main, Path.Combine(main.Dir, v["file"]!.GetValue<string>())), name, all.Count));
        }
        return all;
    }

    /// The layer that hides Hafren's cells: the last slot's while no variant has it, else none of the level's.
    static string Hidden(List<Drive> drives) => drives.Count < Slots.Length ? Slots[^1].layer : NoLayer;

    /// config/scenery.toml's cells for these variants: each one's gameplay cell loads, and its marshals' cells with its layer
    /// alone (marshals: cell -> layer, as the report has them; default: the drives' MarshalCells); no other cell does.
    public static Scenery.Plan Cells(Scenery.Plan plan, List<Drive> drives, Dictionary<string, string>? marshals = null) =>
        plan with
        {
            KeepCells = [.. drives.Select(d => d.CellName)], ReverseLayers = [Hidden(drives)], HiddenLayer = Hidden(drives),
            SetLayers = marshals ?? drives.SelectMany(d => d.MarshalCells.Keys.Select(c => (c, d.Layer))).ToDictionary(x => x.c, x => x.Layer),
        };

    // ---------------- the marshals' cells ----------------

    const string CellDataClass = "WorldPartitionRuntimeCellDataSpatialHash", HashClass = "WorldPartitionRuntimeSpatialHash";

    /// Hafren's cells loaded by distance, by name: none is loaded in a stage with variants, so the marshals can have them.
    internal static List<string> SpareCells(string legacy)
    {
        var pkg = new LegacyPackage(HostPaths.Resolve(legacy, Scenery.Persistent));
        return [.. Enumerable.Range(0, pkg.ExportCount).Where(e => pkg.ExportClass(e) == Scenery.CellExportClass && Scenery.SpatiallyLoaded(pkg.GetExportData(e)))
            .Select(pkg.ExportName).Order(StringComparer.Ordinal)];
    }

    /// The grid's lists of cells in the runtime hash's data: where each starts (its count) and its cells (exports). A list is
    /// a count and as many references to cells; every cell of the level has to be in exactly one.
    static (int hash, List<(int at, List<int> cells)> lists) CellLists(LegacyPackage pkg)
    {
        int hash = Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportClass(e) == HashClass);
        var cells = Enumerable.Range(0, pkg.ExportCount).Where(e => pkg.ExportClass(e) == Scenery.CellExportClass).ToHashSet();
        var d = pkg.GetExportData(hash);
        int I(int at) => at + 4 <= d.Length ? BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(at)) : -1;
        var lists = new List<(int, List<int>)>();
        for (int p = 0; p + 8 <= d.Length; p++)
        {
            int n = I(p);
            if (n < 1 || n > cells.Count || !cells.Contains(I(p + 4) - 1)) continue;
            var l = Enumerable.Range(1, n).Select(k => I(p + 4 * k) - 1).ToList();
            if (!l.All(cells.Contains)) continue;
            lists.Add((p, l));
            p += 4 * n + 3;
        }
        var all = lists.SelectMany(l => l.Item2).ToList();
        if (all.Count != cells.Count || !cells.SetEquals(all)) throw new InvalidDataException($"the grid lists {all.Count} cells, {all.Distinct().Count()} of the level's {cells.Count}");
        return (hash, lists);
    }

    /// Whether the cell is loaded by its data layers alone: not spatially loaded, in the same list as the gameplay cells.
    internal static bool IsUnspatial(LegacyPackage pkg, string cell)
    {
        int c = pkg.FindExport(cell, Scenery.CellExportClass), host = pkg.FindExport(HostCell, Scenery.CellExportClass);
        return !Scenery.SpatiallyLoaded(pkg.GetExportData(c)) && CellLists(pkg).lists.Any(l => l.cells.Contains(c) && l.cells.Contains(host));
    }

    /// The cell as the gameplay cells are: not spatially loaded, its data theirs (the grid's top level) but for the bounds
    /// of what it holds (UE cm), and moved from its square's list to theirs.
    static void Unspatial(LegacyPackage pkg, string cell, V3 lo, V3 hi)
    {
        int c = pkg.FindExport(cell, Scenery.CellExportClass), host = pkg.FindExport(HostCell, Scenery.CellExportClass);
        pkg.SetExportData(c, Scenery.NotSpatial(pkg.GetExportData(c)));
        pkg.SetExportData(CellDataOf(pkg, cell), (byte[])pkg.GetExportData(CellDataOf(pkg, HostCell)).Clone());
        SetContentBounds(pkg, cell, lo, hi);
        var (hash, lists) = CellLists(pkg);
        var from = lists.Single(l => l.cells.Contains(c));
        var to = lists.Single(l => l.cells.Contains(host));
        if (from.at == to.at) return;
        var d = pkg.GetExportData(hash).ToList();
        byte[] Int(int v) => BitConverter.GetBytes(v);
        void Out() { d.RemoveRange(from.at + 4 + 4 * from.cells.IndexOf(c), 4); Set(from.at, from.cells.Count - 1); }
        void In() { d.InsertRange(to.at + 4 + 4 * to.cells.Count, Int(c + 1)); Set(to.at, to.cells.Count + 1); }
        void Set(int at, int v) { var b = Int(v); for (int k = 0; k < 4; k++) d[at + k] = b[k]; }
        if (from.at > to.at) { Out(); In(); } else { In(); Out(); }   // the later one first: the other's place holds
        pkg.SetExportData(hash, [.. d]);
    }

    /// Where the values of a cell's data start, by slot: Position (0, a vector), Extent (1, a float), ContentBounds (2, a box:
    /// two vectors and IsValid), GridName (4), Priority (5), HierarchicalLevel (6); CellBounds (3) the game's have not.
    static Dictionary<int, int> CellData(byte[] d)
    {
        int p = 0;
        var at = new Dictionary<int, int>();
        foreach (var s in Unv.ReadHeader(d, ref p))
        {
            if (s.Zero) continue;
            at[s.Index] = p;
            p += s.Index switch { 0 => 24, 1 => 4, 2 => 49, 4 => 8, 5 or 6 => 4, _ => throw new InvalidDataException($"cell data slot {s.Index}") };
        }
        if (p > d.Length) throw new InvalidDataException("cell data shorter than its values");
        return at;   // after them, the cell's own data: a zero int and a name for debugging (WalesS4HafrenSouth_MainGrid_L0_X-3_Y2)
    }

    static int CellDataOf(LegacyPackage pkg, string cell)
    {
        int c = pkg.FindExport(cell, Scenery.CellExportClass);
        return Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportClass(e) == CellDataClass && pkg.ExportOuter(e) == c + 1);
    }

    /// A cell's content bounds (UE cm), and whether its data has them.
    internal static (V3 lo, V3 hi)? ContentBounds(LegacyPackage pkg, string cell)
    {
        var d = pkg.GetExportData(CellDataOf(pkg, cell));
        if (!CellData(d).TryGetValue(2, out int at)) return null;
        double D(int k) => BinaryPrimitives.ReadDoubleLittleEndian(d.AsSpan(at + 8 * k));
        return (new V3(D(0), D(1), D(2)), new V3(D(3), D(4), D(5)));
    }

    /// Sets a cell's content bounds (UE cm), what the game knows of where its actors are.
    static void SetContentBounds(LegacyPackage pkg, string cell, V3 lo, V3 hi)
    {
        int e = CellDataOf(pkg, cell);
        var d = (byte[])pkg.GetExportData(e).Clone();
        if (!CellData(d).TryGetValue(2, out int at)) throw new InvalidDataException($"the cell {cell} has no content bounds");
        double[] v = [lo.X, lo.Y, lo.Z, hi.X, hi.Y, hi.Z];
        for (int k = 0; k < 6; k++) BinaryPrimitives.WriteDoubleLittleEndian(d.AsSpan(at + 8 * k), v[k]);
        pkg.SetExportData(e, d);
    }

    // ---------------- the shared level ----------------

    /// The host gameplay cell ready for Visuals.Build: the gameplay actors (returned) to take out once it has run, and
    /// the actor that owns what is drawn.
    public static List<int> BeforeVisuals(LegacyPackage cell, Options o)
    {
        int level = Marshals.Level(cell), splines = Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportClass(e) == "SplinesActor");
        var gameplay = RaceSectors.Actors(cell, level, [splines]).Where(a => cell.ExportClass(a) != "WorldSettings").ToList();
        GameMeshInstances.AddStageActor(cell, ReplayCameras.Mappings(o.Usmap));
        return gameplay;
    }

    /// Saves the cell with the visuals as the shared level.
    public static void SaveShared(LegacyPackage cell, List<int> gameplay, string outRoot, string usmap)
    {
        Marshals.AsLevel(cell, SharedName, HostCell, ReplayCameras.Mappings(usmap));
        Marshals.RemoveActors(cell, gameplay);
        cell.SaveTo(Path.Combine(outRoot, SharedLevel + ".umap"));
    }

    /// Streams the shared level in from the stage's persistent level (after the edits that read it from the host's), and
    /// has the marshals' cells loaded by their layer alone.
    public static void Stream(string outRoot, List<Drive> drives)
    {
        var dest = Path.Combine(outRoot, Scenery.Persistent + ".umap");
        var pkg = new LegacyPackage(File.Exists(dest) ? dest : throw new InvalidOperationException("a stage with variants needs --scenery (its cells' data layers)"));
        ServicePark.AddStreamingLevel(pkg, $"/Game/Levels/{World}/{SharedName}", World, SharedName + "Streaming", 0, 0, 0, 0);
        foreach (var d in drives)
            foreach (var (cell, (lo, hi)) in d.MarshalCells) Unspatial(pkg, cell, lo, hi);
        pkg.SaveTo(dest);
    }

    // ---------------- offline check (stage-check) ----------------

    /// The shared level holds what is drawn and no gameplay; each variant's cell is under its own name with its own layer,
    /// tells the game which cell it is and reads its own pace notes.
    public static int Check(string root, List<Drive> drives, string usmap, TextWriter w)
    {
        int fail = 0;
        void C(bool ok, string msg) { w.WriteLine($"{(ok ? "PASS" : "FAIL")} {msg}"); if (!ok) fail++; }
        var persistent = new LegacyPackage(HostPaths.Resolve(root, Scenery.Persistent));
        int Count(Func<int, bool> f) => Enumerable.Range(0, persistent.ExportCount).Count(f);

        var shared = new LegacyPackage(HostPaths.Resolve(root, SharedLevel));
        var listed = Actors(shared);
        var gameplay = listed.Where(a => shared.ExportClass(a) is not ("WorldSettings" or "Actor") && !shared.ExportName(a).StartsWith("AcrMg")).Select(shared.ExportName).ToList();
        C(listed.Any(a => shared.ExportName(a) == GameMeshInstances.StageActor) && gameplay.Count == 0,
          $"variants: {SharedName} has {listed.Count} actors, none of them the gameplay's{(gameplay.Count > 0 ? ": " + string.Join(", ", gameplay.Take(5)) : "")}");
        C(Count(e => persistent.ExportName(e) == SharedName + "Streaming" && persistent.ExportClass(e) == "LevelStreamingAlwaysLoaded") == 1,
          $"variants: {SharedName} streamed in by the persistent level");
        string Hash(Drive d) => Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(Path.ChangeExtension(HostPaths.Resolve(root, d.Pacenote), ".uexp"))));
        foreach (var d in drives)
        {
            var cell = new LegacyPackage(HostPaths.Resolve(root, d.Cell));
            int e = Enumerable.Range(0, persistent.ExportCount).Single(x => persistent.ExportClass(x) == Scenery.CellExportClass && persistent.ExportName(x) == d.CellName);
            var layers = Scenery.CellLayers(persistent, persistent.GetExportData(e));
            C(layers.SequenceEqual([d.Layer]) && drives.Count(x => x.Layer == d.Layer) == 1 && d.Layer != Hidden(drives), $"variants: {d.Name} loads with {string.Join(", ", layers)} alone");
            var strange = drives.Where(x => x != d).Where(x => cell.Names.Any(n => n.Contains(x.CellName))
                || cell.GetExportData(Marshals.Level(cell)).AsSpan().IndexOf(Encoding.ASCII.GetBytes(x.CellName)) >= 0).Select(x => x.CellName).ToList();
            C(strange.Count == 0 && cell.GetExportData(Marshals.Level(cell)).AsSpan().IndexOf(Encoding.ASCII.GetBytes(d.CellName)) >= 0,
              $"variants: {d.Name}'s cell names itself {d.CellName}{(strange.Count > 0 ? $" and {string.Join(", ", strange)}" : "")}");
            string table = new LegacyPackage(HostPaths.Resolve(root, d.Pacenote)).PackageName;
            C(cell.FindName(table) >= 0 && drives.Where(x => x != d).All(x => cell.FindName(new LegacyPackage(HostPaths.Resolve(root, x.Pacenote)).PackageName) < 0),
              $"variants: {d.Name}'s cell reads {table} ({Hash(d)[..8]})");
        }
        return fail;
    }

    static List<int> Actors(LegacyPackage pkg)
    {
        int level = Marshals.Level(pkg);
        var stage = Enumerable.Range(0, pkg.ExportCount).Single(e => pkg.ExportName(e) == GameMeshInstances.StageActor && pkg.ExportClass(e) == "Actor");
        return RaceSectors.Actors(pkg, level, [stage]);
    }
}
