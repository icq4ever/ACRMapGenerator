using System.Buffers.Binary;
using Newtonsoft.Json;

namespace AcrAdditive;

/// One ported stage as the registry sees it (work/acr/specs/*.json, generated).
internal sealed class StageSpec
{
    public string Id = "";                 // DT_Levels and DT_Tracks row; prefix rows with "AcrXs" to stay clear of vanilla keys
    public string Level = "";              // package of the stage's own level, e.g. /Game/AcrXs/Stages/AcrXsTest/AcrXsTest
    public string? Stage;                  // DR2 stage id (work/ir/<Stage>); null for clone-only prototypes
    public string? IrDir;                  // Stage IR folder from another producer (no DR2 data); read instead of <ir-root>/<Stage>
    public LocationSpec Location = new();
    public TrackSpec Track = new();
    public List<VariantSpec> Variants = new();
    public MenuSpec? Menu;                 // generated menu images (docs/menu-images.md); null = the template's
    public string? Weather = null;         // fork extension: the game region whose weather the stage draws from (Weather.cs); null = the template's

    public sealed class MenuSpec
    {
        public bool Images;                // route map, track map and elevation textures (stage container) + DT_TracksTextures rows
        public string? Art;                // with Images: DR2 loading art (work/dr2/menu-art/<Art>.tpk) for the backdrop, banner and lobby images
        public double? ElevationOffset;    // metres added to DR2 heights for the menu's min / max / start elevation (DR2 Y is not altitude); null = keep the template's
    }

    public sealed class LocationSpec
    {
        public string Row = "Wales";       // existing DT_TracksLocations row, or a new one when Template is set
        public string? Template;           // new location: copy this row
        public string? Name;               // new location: display name (culture-invariant)
        public string? Description;
        public string? Country;            // new location: DT_Countries row (default: template's)
        public string? Tile;               // new location: vanilla DT_TracksLocationsBackgrounds row (main-menu tile); null = generated from TileArt
        public string? Logo;               // new location: vanilla DT_TracksLocationsLogos row; null = generated when GenLogo
        public string? TileArt;            // new location: DR2 loading art (work/dr2/menu-art/.../<TileArt>.tpk) for a generated tile
        public bool GenLogo;               // new location: rally plate logo drawn by scripts/menu-location-logos.ps1 (<logo dir>/<Row>.png)
        public string? LogoPng;            // new location: own logo image (any size; build.ps1 fits it into <logo dir>/<Row>.png, scripts/location-logo-png.ps1)
        public string? Surface;            // Gravel / Tarmac / Snow: location SurfaceTypesData and every variant's surfaces + tyres (MenuLocations.Surfaces)
        [JsonIgnore] public string Root = DefaultRoot;   // content root of the owning spec (set by Load), for the generated tile / logo
    }

    public const string DefaultRoot = "/Game/AcrXs";

    /// Content root the stage's own packages live under, taken from Level (/Game/<Root>/Stages/<Id>/<Id>), e.g. /Game/AcrXs.
    /// Menu textures and generated location images go under the same root, so another fork can use its own (e.g. /Game/AcrMg).
    [JsonIgnore]
    public string Root
    {
        get
        {
            var parts = Level.Split('/', StringSplitOptions.RemoveEmptyEntries);
            return parts.Length >= 2 && parts[0] == "Game" ? $"/Game/{parts[1]}" : DefaultRoot;
        }
    }

    public sealed class TrackSpec
    {
        public string Template = "";       // DT_Tracks row to copy (textures, weather, temperature)
        public string Name = "";
    }

    public sealed class VariantSpec
    {
        public string Row = "";
        public string Template = "";       // DT_TracksVariants row to copy (surface, textures, AI cars data, weather config, data layers)
        public string Name = "";
        public string? StageName;
        public float? Length;              // km, menu only (the HUD uses the route spline)
        public List<string>? DataLayers;   // DT_DataLayers rows; default: the template's
        public GeoSpec? Start;             // fork extension: the stage's start in degrees, the menu's StartLocation (MenuInfo.cs); null = the template's
        public string? Ir;                 // fork extension: a variant of the IR (its stage.json `variants` name); null = the full stage

        /// fork extension: the kind of a menu image of its own ("MapSmall", "reverse_MapSmall"), in its package and row names.
        public string Kind(string kind) => Ir is null ? kind : $"{Ir}_{kind}";
    }

    /// fork extension: the file a variant's length, route, sectors and surfaces are read from.
    public string? VariantJson(VariantSpec v, string? irRoot) =>
        v.Ir is null || StageJson(irRoot) is not { } json ? StageJson(irRoot) : Path.Combine(Path.GetDirectoryName(json)!, "variants", v.Ir, "stage.json");

    /// fork extension: stage-build makes every variant the IR lists, each with a data layer of its own, so the spec must have them all.
    public void CheckVariants(string? irRoot)
    {
        if (StageJson(irRoot) is not { } json || !File.Exists(json)) return;
        var built = (IrJson.Load(json)["variants"] as Newtonsoft.Json.Linq.JArray ?? []).Select(x => (string)x["name"]!).ToList();
        if (!Variants.Where(v => v.Ir is not null).Select(v => v.Ir!).SequenceEqual(built) || Variants.Count(v => v.Ir is null) != 1)
            throw new InvalidDataException($"{Id}: the spec's variants are not those of {json} ({(built.Count == 0 ? "none" : string.Join(", ", built))}); write it again (scripts\\gen-ir-spec.ps1)");
        if (built.Count > 0 && (Variants.Any(v => v.DataLayers is not { Count: > 0 }) || Variants.SelectMany(v => v.DataLayers!).GroupBy(x => x).Any(g => g.Count() > 1)))
            throw new InvalidDataException($"{Id}: each variant needs a data layer of its own");
    }

    public sealed class GeoSpec
    {
        public double Latitude;
        public double Longitude;
    }

    /// Loads a spec. Stage display names are not stored in the (committed) specs: a ported stage's empty Track.Name /
    /// Variants[].Name / StageName are filled from the user's own DR2 localisation, i.e. the `name` of work/ir/<Stage>/stage.json
    /// (written by `dr2-extract stage-ir` from the installed game's language_eng.lng), when `irRoot` is given. An IrDir spec reads
    /// the `name` of <IrDir>/stage.json the same way, with or without `irRoot`.
    public static StageSpec Load(string path, string? irRoot = null)
    {
        var s = JsonConvert.DeserializeObject<StageSpec>(File.ReadAllText(path)) ?? throw new InvalidDataException(path);
        s.Location.Root = s.Root;
        if (irRoot is not null || s.IrDir is not null) s.ResolveNames(irRoot);
        return s;
    }

    /// The stage's IR file: <IrDir>/stage.json, else <irRoot>/<Stage>/stage.json; null when neither is known.
    public string? StageJson(string? irRoot) =>
        IrDir is not null ? Path.Combine(IrDir, "stage.json")
        : Stage is not null && irRoot is not null ? Path.Combine(irRoot, Stage, "stage.json")
        : null;

    public void ResolveNames(string? irRoot)
    {
        if (Track.Name.Length > 0 && Variants.All(v => v.Name.Length > 0)) return;
        if (StageJson(irRoot) is not { } json) return;
        if (!File.Exists(json))
            throw new FileNotFoundException(IrDir is not null ? $"{Id}: no stage.json in IrDir {IrDir}"
                : $"{Id}: stage names come from the DR2 localisation in {json} (run scripts\\prepare-stage-data.ps1)");
        var name = ((string?)IrJson.Load(json)["name"])?.Trim();   // fork extension: without the scenery's objects, read once (IrJson.cs)
        if (string.IsNullOrEmpty(name))
            throw new InvalidDataException(IrDir is not null ? $"{json}: no stage name"
                : $"{json}: no stage name (DR2 language_eng.lng has no lng_<location>_route_<n> entry)");
        // track card: the stage name without the Forward / Reverse / Sprint suffix (the location already shows the country)
        if (Track.Name.Length == 0)
            Track.Name = System.Text.RegularExpressions.Regex.Replace(System.Text.RegularExpressions.Regex.Replace(name, @"\s+(Forward|Reverse)$", ""), @"\s+Sprint$", "");
        foreach (var v in Variants)
        {
            var own = v.Ir is null ? name : ((string?)IrJson.Load(VariantJson(v, irRoot)!)["name"])?.Trim() is { Length: > 0 } vn ? vn : $"{name} ({v.Ir})";   // fork extension
            if (v.Name.Length == 0) v.Name = own;
            if (string.IsNullOrEmpty(v.StageName)) v.StageName = own;
        }
    }
}

/// Builds the merged database tables for a set of stages: vanilla rows untouched, stage rows appended.
internal static class Registry
{
    const string Db = "acr/Content/Data/Database/Main";
    static readonly (string table, string file, string rowStruct)[] Tables =
    [
        ("Levels", "Common/DT_Levels", "DBLevel"),
        ("Tracks", "TrackSelection/DT_Tracks", "DBTrack"),
        ("TracksVariants", "TrackSelection/DT_TracksVariants", "DBTrackVariant"),
        ("TracksLocations", "TrackSelection/DT_TracksLocations", "DBTrackLocation"),
    ];

    /// Only written when a spec has Menu.Images: new rows pointing at the stage container's menu textures.
    public static readonly (string table, string file, string rowStruct) TexturesTable = ("TracksTextures", "TrackSelection/DT_TracksTextures", "DBTexture");

    public static string TablePath(string root, string file) => Path.Combine(root, Db, file + ".uasset").Replace('/', Path.DirectorySeparatorChar);

    public static bool AnyMenuImages(IEnumerable<StageSpec> specs) => specs.Any(s => s.Menu?.Images == true);

    /// The overridden tables: the four stage tables, DT_TracksTextures with menu images, the location texture tables with generated tiles / logos.
    public static (string table, string file, string rowStruct)[] AllTables(IReadOnlyCollection<StageSpec> specs)
    {
        var t = Tables.ToList();
        if (AnyMenuImages(specs)) t.Add(TexturesTable);
        if (MenuLocations.Any(specs))
            t.AddRange(MenuLocations.All.Where(i => MenuLocations.NewLocations(specs).Any(l => MenuLocations.For(l).Contains(i))).Select(i => (i.Table, i.File, "DBTexture")));
        return t.ToArray();
    }

    public static int Run(Opts o)
    {
        var legacy = o.Named["legacy"];
        var outRoot = o.Named["out"];
        var irRoot = o.Named.GetValueOrDefault("ir-root");
        var specs = o.Positional.SelectMany(p => Directory.Exists(p) ? Directory.GetFiles(p, "*.json").OrderBy(x => x).ToArray() : new[] { p })
            .Select(p => StageSpec.Load(p, irRoot)).ToList();
        if (specs.Count == 0) throw new ArgumentException("no stage specs");
        foreach (var s in specs)
            if (s.Track.Name.Length == 0 || s.Variants.Any(v => v.Name.Length == 0))
                throw new InvalidOperationException($"{s.Id}: no stage name in the spec and no --ir-root to read it from");
        foreach (var s in specs.Where(s => s.IrDir is not null)) s.CheckVariants(irRoot);   // fork extension
        var schema = new Schema(o.Usmap);
        var tables = AllTables(specs);
        var t = tables.ToDictionary(x => x.table, x => new DbTable(TablePath(legacy, x.file), schema, x.rowStruct));
        // --repair-from <vanilla legacy root>: base tables copied out of another mod can carry imports that the zen -> legacy
        // conversion could not name (/Engine/UnknownPackage); put back the vanilla table's import there (e.g. ST_Track)
        if (o.Named.GetValueOrDefault("repair-from") is { } repairFrom)
            foreach (var (table, file, _) in tables)
            {
                var refPath = TablePath(repairFrom, file);
                if (!File.Exists(refPath)) continue;
                var repaired = t[table].Package.RepairUnknownImports(new AcrRef.LegacyPackage(refPath));
                if (repaired.Count > 0)
                    Console.WriteLine($"{table}: repaired unknown import(s) {string.Join(", ", repaired.Select(i => $"#{i} -> {t[table].Package.ImportName(i)}"))} from the vanilla table");
            }
        var vanillaKeys = t.ToDictionary(kv => kv.Key, kv => kv.Value.Rows.Select(r => r.Key).ToHashSet());

        // Create locations before stages so Template owners need not sort before Row-only peers.
        foreach (var s in specs)
            if (s.Location.Template is not null)
                EnsureLocation(s, t, schema, vanillaKeys);

        foreach (var s in specs) Add(s, t, schema, vanillaKeys);
        foreach (var s in specs.Where(s => s.Menu is not null)) AddMenu(s, t, schema, vanillaKeys, irRoot);
        MenuSurfaces.Apply(specs, t, schema, irRoot);   // fork extension: the sectors' surfaces and a mixed stage's split (MenuSurfaces.cs)
        Weather.Apply(specs, t, schema);                // fork extension: the weather of the stage's region (Weather.cs)
        MenuInfo.Apply(specs, t, schema);               // fork extension: the stage's own start location (MenuInfo.cs)

        foreach (var (table, file, _) in tables)
        {
            var dest = TablePath(outRoot, file);
            t[table].Save(dest);
            Console.WriteLine($"{table}: {vanillaKeys[table].Count} vanilla + {t[table].Rows.Count - vanillaKeys[table].Count} new rows -> {dest}");
        }
        return 0;
    }

    static byte[] CopyValue(DbTable.Row src, int index)
    {
        var v = src.Get(index);
        if (v.Zero) throw new InvalidDataException($"{src.Key}: property {index} is not serialized");
        return (byte[])v.Bytes.Clone();
    }

    static void NewRow(string stageId, string table, string key, Dictionary<string, DbTable> t, Dictionary<string, HashSet<string>> vanilla)
    {
        if (vanilla[table].Contains(key)) throw new InvalidOperationException($"{stageId}: row {key} already exists in vanilla DT {table}");
        if (t[table].Has(key)) throw new InvalidOperationException($"{stageId}: row {key} added twice to {table}");
    }

    /// Creates a DT_TracksLocations row from Location.Template when missing (idempotent across specs).
    static void EnsureLocation(StageSpec s, Dictionary<string, DbTable> t, Schema schema, Dictionary<string, HashSet<string>> vanilla)
    {
        var locs = t["TracksLocations"];
        var locRow = s.Location.Row;
        if (locs.Has(locRow)) return;
        NewRow(s.Id, "TracksLocations", locRow, t, vanilla);
        int I(string type, string prop) => schema.IndexOf(type, prop);
        var l = locs[s.Location.Template!].Clone(locRow);
        l.Set(I("DBTrackLocation", "Name"), DbTable.InvariantText(s.Location.Name ?? locRow));
        l.Set(I("DBTrackLocation", "HistoryAndTrivia"), DbTable.InvariantText(s.Location.Description ?? ""));
        if (s.Location.Country is not null) l.Set(I("DBTrackLocation", "Country"), locs.DbRef("Countries", s.Location.Country));
        if (s.Location.Tile is not null) l.Set(I("DBTrackLocation", "BackgroundImage"), locs.DbRef("TracksLocationsBackgrounds", s.Location.Tile));
        if (s.Location.Logo is not null) l.Set(I("DBTrackLocation", "Logo"), locs.DbRef("TracksLocationsLogos", s.Location.Logo));
        foreach (var img in MenuLocations.For(s.Location))
        {
            var key = MenuLocations.Row(s.Location);
            NewRow(s.Id, img.Table, key, t, vanilla);
            var tex = t[img.Table];
            var row = tex.Rows[0].Clone(key);
            row.Set(I("DBTexture", "Value"), tex.SoftPath(MenuLocations.ObjectPath(s.Location, img.Kind)));
            tex.Rows.Add(row);
            l.Set(I("DBTrackLocation", img.Field), locs.DbRef(img.Table, key));
        }
        if (s.Location.Surface is { } surface)
        {
            int idx = I("DBTrackLocation", "SurfaceTypesData");
            l.Set(idx, CopyValue(locs[MenuLocations.Surfaces[surface].location], idx));
        }
        l.Set(I("DBTrackLocation", "Tracks"), locs.DbRefs([], true));
        l.Set(I("DBTrackLocation", "DefaultVariant"), locs.DbRef("TracksVariants", s.Variants[0].Row));
        locs.Rows.Add(l);
    }

    static void Add(StageSpec s, Dictionary<string, DbTable> t, Schema schema, Dictionary<string, HashSet<string>> vanilla)
    {
        void New(string table, string key) => NewRow(s.Id, table, key, t, vanilla);
        int I(string type, string prop) => schema.IndexOf(type, prop);

        // level
        var levels = t["Levels"];
        New("Levels", s.Id);
        var shortName = s.Level[(s.Level.LastIndexOf('/') + 1)..];
        var lv = levels.Rows[0].Clone(s.Id);
        lv.Set(I("DBLevel", "Value"), levels.SoftPath($"{s.Level}.{shortName}"));
        levels.Rows.Add(lv);

        // location (created in EnsureLocation when Template is set; Row-only peers append to existing)
        var locs = t["TracksLocations"];
        var locRow = s.Location.Row;
        bool newLocation = s.Location.Template is not null;
        if (!locs.Has(locRow))
        {
            if (s.Location.Template is null)
                throw new InvalidOperationException($"{s.Id}: location {locRow} does not exist and no Template to create it");
            EnsureLocation(s, t, schema, vanilla);
        }
        var loc = locs[locRow];
        int tracksIdx = I("DBTrackLocation", "Tracks");
        var tracksList = loc.Get(tracksIdx).Zero ? [] : locs.ReadDbRefs(loc.Get(tracksIdx).Bytes, true);
        tracksList.Add(("Tracks", s.Id));
        loc.Set(tracksIdx, locs.DbRefs(tracksList, true));

        // track
        var tracks = t["Tracks"];
        New("Tracks", s.Id);
        var tr = tracks[s.Track.Template].Clone(s.Id);
        tr.Set(I("DBTrack", "Name"), DbTable.InvariantText(s.Track.Name));
        tr.Set(I("DBTrack", "Asset"), tracks.DbRef("Levels", s.Id));
        tr.Set(I("DBTrack", "Location"), tracks.DbRef("TracksLocations", locRow));
        tr.Set(I("DBTrack", "Variants"), tracks.DbRefs(s.Variants.Select(v => ("TracksVariants", v.Row)), true));
        tracks.Rows.Add(tr);

        // variants
        var vars = t["TracksVariants"];
        foreach (var v in s.Variants)
        {
            New("TracksVariants", v.Row);
            var r = vars[v.Template].Clone(v.Row);
            r.Set(I("DBTrackVariant", "Name"), DbTable.InvariantText(v.Name));
            r.Set(I("DBTrackVariant", "StageName"), DbTable.InvariantText(v.StageName ?? v.Name));
            r.Set(I("DBTrackVariant", "Track"), vars.DbRef("Tracks", s.Id));
            if (v.Length is { } len) r.Set(I("DBTrackVariant", "Length"), BitConverter.GetBytes(len));
            if (s.Location.Surface is { } surface)
            {
                // menu surface split, car-setup default surface and allowed tyres of a vanilla stage on the same surface
                var src = vars[MenuLocations.Surfaces[surface].variant];
                foreach (var f in MenuLocations.VariantSurfaceFields)
                    r.Set(I("DBTrackVariant", f), CopyValue(src, I("DBTrackVariant", f)));
            }
            if (v.DataLayers is { } dl)
            {
                int at = I("DBTrackVariant", "DataLayers");
                // the template's own value is written back the same, or the layout is not what DataLayers() writes
                var own = r.Get(at).Bytes;
                if (own.Length < 12 || !DataLayers(vars, vars.ReadDbRefs(own[4..^8], true)).AsSpan().SequenceEqual(own))
                    throw new InvalidDataException($"{v.Template}: DataLayers is not laid out as expected");
                r.Set(at, DataLayers(vars, dl.Select(x => ("DataLayers", x))));
            }
            vars.Rows.Add(r);
        }
        Console.WriteLine($"stage {s.Id}: level {s.Level}, location {locRow}{(newLocation ? " (new)" : "")}, variants {string.Join(", ", s.Variants.Select(v => v.Row))}");
    }

    /// FTrackVariantDataLayers {Common: FDataLayersList {Value: TSet<FDBReference>}, RaceEventTypes: TMap, empty in every row of the game}.
    static byte[] DataLayers(DbTable vars, IEnumerable<(string table, string row)> layers)
    {
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        AcrRef.Unv.WriteHeader(w, [new(0, false), new(1, false)]);
        AcrRef.Unv.WriteHeader(w, [new(0, false)]);
        w.Write(vars.DbRefs(layers, true));
        w.Write(0L);   // the map: nothing removed, no entries
        return ms.ToArray();
    }

    /// Menu block: texture rows for the stage container's generated images (Menu.Images), the race sector lengths of the
    /// level (StageBuild places RaceSector1/2 at the DR2 splits nearest 1/3 and 2/3) and, with an ElevationOffset, the
    /// min / max / start elevation. Needs the stage IR (--ir-root).
    static void AddMenu(StageSpec s, Dictionary<string, DbTable> t, Schema schema, Dictionary<string, HashSet<string>> vanilla, string? irRoot)
    {
        int I(string type, string prop) => schema.IndexOf(type, prop);
        var m = s.Menu!;
        var stageJson = s.StageJson(irRoot) ?? throw new InvalidOperationException($"{s.Id}: Menu needs IrDir, or Stage and --ir-root");
        var vars = t["TracksVariants"];
        var tracks = t["Tracks"];
        if (m.Images)
        {
            var tex = t["TracksTextures"];
            foreach (var (_, kind) in Menu.Textures(s))   // fork extension: a variant's own too
            {
                var key = Menu.TextureRow(s.Id, kind);
                NewRow(s.Id, "TracksTextures", key, t, vanilla);
                var row = tex.Rows[0].Clone(key);
                row.Set(I("DBTexture", "Value"), tex.SoftPath(Menu.ObjectPath(s.Root, s.Id, kind)));
                tex.Rows.Add(row);
            }
            tracks[s.Id].Set(I("DBTrack", "Map"), tracks.DbRef("TracksTextures", Menu.TextureRow(s.Id, "Map")));
            if (m.Art is not null)
            {
                tracks[s.Id].Set(I("DBTrack", "TrackImage"), tracks.DbRef("TracksTextures", Menu.TextureRow(s.Id, "Backdrop")));
                tracks[s.Id].Set(I("DBTrack", "LobbyTrackImage"), tracks.DbRef("TracksTextures", Menu.TextureRow(s.Id, "Backdrop")));
            }
        }
        int sectorsIdx = I("DBTrackVariant", "Sectors");
        foreach (var v in s.Variants)
        {
            var r = vars[v.Row];
            var route = new StageRoute(s.VariantJson(v, irRoot)!);   // fork extension: each variant's own
            if (m.Images)
            {
                r.Set(I("DBTrackVariant", "MapSmall"), vars.DbRef("TracksTextures", Menu.TextureRow(s.Id, v.Kind("MapSmall"))));
                r.Set(I("DBTrackVariant", "ElevationMap"), vars.DbRef("TracksTextures", Menu.TextureRow(s.Id, v.Kind("Elevation"))));
                if (m.Art is not null)
                {
                    r.Set(I("DBTrackVariant", "VariantImage"), vars.DbRef("TracksTextures", Menu.TextureRow(s.Id, "Banner")));
                    r.Set(I("DBTrackVariant", "LobbyVariantImage"), vars.DbRef("TracksTextures", Menu.TextureRow(s.Id, "Lobby")));
                }
            }
            var ends = route.SectorEnds;
            var km = ends.Select((e, i) => Math.Round((e - (i == 0 ? 0 : ends[i - 1])) / 1000, 1)).ToArray();
            var sectorsType = schema.Property("DBTrackVariant", sectorsIdx);
            var sectorBytes = SectorCount(r.Get(sectorsIdx).Bytes, km.Length, schema, sectorsType, vars.Package);   // fork extension (#209)
            r.Set(sectorsIdx, SectorLengths(sectorBytes, km, schema, sectorsType, vars.Package));
            if (m.ElevationOffset is { } off)
            {
                var e = new byte[16];
                BinaryPrimitives.WriteDoubleLittleEndian(e, Math.Round(route.MinY + off));
                BinaryPrimitives.WriteDoubleLittleEndian(e.AsSpan(8), Math.Round(route.MaxY + off));
                r.Set(I("DBTrackVariant", "Elevation"), e);
                // ElevationAtStart is TOptional<float>: keep the template's set-flag bytes and replace the trailing float
                // (writing a bare float dropped the flag and made the row unreadable)
                int startIdx = I("DBTrackVariant", "ElevationAtStart");
                var cur = r.Get(startIdx);
                if (cur.Zero || cur.Bytes.Length < 5) throw new InvalidDataException($"{v.Row}: template has no ElevationAtStart value to patch");
                var start = (byte[])cur.Bytes.Clone();
                BinaryPrimitives.WriteSingleLittleEndian(start.AsSpan(start.Length - 4), (float)(route.Points[0].y + off));
                r.Set(startIdx, start);
            }
            Console.WriteLine($"  menu {v.Row}: {(m.Images ? "map / elevation images, " : "")}{(m.Images && m.Art is not null ? $"art {m.Art}, " : "")}sectors {string.Join(" + ", km)} km" +
                              (m.ElevationOffset is { } o2 ? $", elevation {route.MinY + o2:0}..{route.MaxY + o2:0} m (start {route.Points[0].y + o2:0})" : ""));
        }
    }

    /// TArray<FTrackSector> with each element's Length (km) replaced; the element count must match (it is the level's 3 sectors).
    /// (fork extension, #209) The template's Sectors[] with `n` entries: the last split's sector (the one before the
    /// last) copied for each more, the array as it is when it already has n. Its lengths and surfaces are set after.
    static byte[] SectorCount(byte[] bytes, int n, Schema schema, CUE4Parse.MappingsProvider.PropertyType arrayType, AcrRef.LegacyPackage pkg)
    {
        int have = BinaryPrimitives.ReadInt32LittleEndian(bytes);
        if (have == n) return bytes;
        if (n < have || have < 2) throw new InvalidDataException($"template has {have} sectors, the level has {n}: only more are made");
        var st = arrayType.InnerType!.StructType!;
        var at = new List<int>();
        int p = 4;
        for (int i = 0; i < have; i++)
        {
            at.Add(p);
            foreach (var slot in AcrRef.Unv.ReadHeader(bytes, ref p))
                if (!slot.Zero) schema.SkipProperty(bytes, ref p, schema.Property(st, slot.Index), pkg);
        }
        if (p != bytes.Length) throw new InvalidDataException("sector array has trailing bytes");
        at.Add(p);
        var copy = bytes.AsSpan(at[have - 2], at[have - 1] - at[have - 2]);
        using var ms = new MemoryStream();
        Span<byte> count = stackalloc byte[4];
        BinaryPrimitives.WriteInt32LittleEndian(count, n);
        ms.Write(count);
        ms.Write(bytes.AsSpan(4, at[have - 1] - 4));
        for (int k = have; k < n; k++) ms.Write(copy);
        ms.Write(bytes.AsSpan(at[have - 1], at[have] - at[have - 1]));
        return ms.ToArray();
    }

    static byte[] SectorLengths(byte[] bytes, double[] km, Schema schema, CUE4Parse.MappingsProvider.PropertyType arrayType, AcrRef.LegacyPackage pkg)
    {
        var d = (byte[])bytes.Clone();
        int p = 0;
        int n = BinaryPrimitives.ReadInt32LittleEndian(d); p += 4;
        if (n != km.Length) throw new InvalidDataException($"template has {n} sectors, the level has {km.Length}");
        var st = arrayType.InnerType!.StructType!;
        int lengthIdx = schema.IndexOf(st, "Length");
        for (int i = 0; i < n; i++)
        {
            bool done = false;
            foreach (var slot in AcrRef.Unv.ReadHeader(d, ref p))
            {
                if (slot.Zero) continue;
                if (slot.Index == lengthIdx) { BinaryPrimitives.WriteSingleLittleEndian(d.AsSpan(p), (float)km[i]); p += 4; done = true; }
                else schema.SkipProperty(d, ref p, schema.Property(st, slot.Index), pkg);
            }
            if (!done) throw new InvalidDataException($"sector {i} has no serialized Length");
        }
        if (p != d.Length) throw new InvalidDataException("sector array has trailing bytes");
        return d;
    }

    /// `dt-selftest --legacy <root>`: every database table round-trips byte for byte, with rows kept raw and re-encoded.
    public static int SelfTest(Opts o)
    {
        var schema = new Schema(o.Usmap);
        int bad = 0;
        foreach (var (table, file, rowStruct) in Tables)
        {
            var a = new DbTable(TablePath(o.Named["legacy"], file), schema, rowStruct);
            var orig = a.Package.GetExportData(0);
            var raw = a.Write();
            foreach (var r in a.Rows) r.Raw = null;
            var enc = a.Write();
            bool ok = raw.AsSpan().SequenceEqual(orig) && enc.AsSpan().SequenceEqual(orig);
            if (!ok) bad++;
            Console.WriteLine($"{table}: {a.Rows.Count} rows, raw {(raw.AsSpan().SequenceEqual(orig) ? "identical" : "DIFFERS")}, re-encoded {(enc.AsSpan().SequenceEqual(orig) ? "identical" : "DIFFERS")}");
        }
        return bad == 0 ? 0 : 3;
    }
}
