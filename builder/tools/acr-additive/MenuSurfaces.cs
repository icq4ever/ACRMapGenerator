using System.Buffers.Binary;
using Newtonsoft.Json.Linq;

namespace AcrAdditive;

/// fork extension, IR stages: the menu's surface split of a stage whose road has several surface kinds (a tarmac stage
/// with a gravel stretch), from the Stage IR's surface_mix (% of the timed length per ACR category) and
/// surface_segments, instead of the vanilla surface stage's 100 %:
///   - the variant's SurfaceTypes (the stage card's split), as Elatia's {Gravel 85, Tarmac 15};
///   - each of its sectors' SurfaceType: the kind of most of that sector;
///   - a new location's SurfaceTypesData (the location's info box): its stages' split weighted by their length.
/// A stage of one kind keeps the vanilla surface stage's split, but its sectors get its kind: without this they kept
/// the clone template's (Hafren South's Gravel) also on a Tarmac or Snow stage. This is every stage with a
/// Location.Surface, IR and DR2 (config/stages.toml: France, Germany, Spain Tarmac, Sweden Snow); only a stage without
/// one (DR2 Greece, Wales) keeps the template's values as before.
/// The bytes are checked first against the game's own mixed rows (Elatia's variant, Greece's location): when they do
/// not encode the same way the values are left as they were, with a message.
internal static class MenuSurfaces
{
    static readonly string[] Kinds = ["Gravel", "Tarmac", "Snow"];   // rows of DT_SurfaceTypes

    /// The Stage IR's surface_mix as (kind, %) by share, largest first; null unless it has two kinds or more (atLeast).
    public static List<(string kind, double pct)>? Mix(string? stageJson, int atLeast = 2)
    {
        if (stageJson is null || !File.Exists(stageJson)) return null;
        if (IrJson.Load(stageJson)["surface_mix"] is not JObject mix) return null;
        var list = mix.Properties().Where(p => Kinds.Contains(p.Name) && (double)p.Value > 0)
            .Select(p => (kind: p.Name, pct: (double)p.Value)).OrderByDescending(x => x.pct).ToList();
        return list.Count >= atLeast ? list : null;
    }

    /// A variant's split, of one kind too, when the stage is mixed; null otherwise (the template's is right).
    static List<(string kind, double pct)>? Of(StageSpec s, StageSpec.VariantSpec v, string? irRoot) =>
        Mix(s.StageJson(irRoot)) is null ? null : Mix(s.VariantJson(v, irRoot), atLeast: 1);

    /// The stage's length (m) and every kind's % of it (surface_mix), for a location's split; null without surface_mix.
    public static (double length, List<(string kind, double pct)> mix)? Share(string? stageJson)
    {
        if (stageJson is null || !File.Exists(stageJson)) return null;
        var j = IrJson.Load(stageJson);
        if (j["surface_mix"] is not JObject mix) return null;
        var list = mix.Properties().Where(p => Kinds.Contains(p.Name)).Select(p => (p.Name, (double)p.Value)).ToList();
        return list.Count == 0 ? null : ((double?)j["length_m"] ?? 0, list);
    }

    /// The kind of a surface (ACR physical material name), as gen-ir-spec.ps1 reads it.
    static string KindOf(string surface) =>
        System.Text.RegularExpressions.Regex.IsMatch(surface, "(?i)asphalt|tarmac|concrete|cobble|paved") ? "Tarmac"
        : System.Text.RegularExpressions.Regex.IsMatch(surface, "(?i)snow|ice") ? "Snow" : "Gravel";

    /// Each sector's kind: the one of most of [ends[i-1], ends[i]] (metres from the start line, StageRoute.SectorEnds).
    public static string[] SectorKinds(string stageJson, double[] ends, string fallback)
    {
        var segs = (IrJson.Load(stageJson)["surface_segments"] as JArray ?? [])
            .Select(x => (from: (double)x["from_start_m"]!, to: (double)x["to_start_m"]!, kind: KindOf((string?)x["surface"] ?? ""))).ToList();
        return ends.Select((end, i) =>
        {
            double start = i == 0 ? 0 : ends[i - 1];
            return segs.GroupBy(x => x.kind).Select(g => (kind: g.Key, m: g.Sum(x => Math.Max(0, Math.Min(end, x.to) - Math.Max(start, x.from)))))
                .Where(x => x.m > 0).OrderByDescending(x => x.m).Select(x => x.kind).FirstOrDefault() ?? fallback;
        }).ToArray();
    }

    /// TMap<FDBReference, float> SurfaceTypes: int32 removed (0), int32 count, then each key (DT_SurfaceTypes row) and its %.
    public static byte[] SurfaceTypes(DbTable vars, IEnumerable<(string kind, double pct)> mix)
    {
        var l = mix.ToList();
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        w.Write(0); w.Write(l.Count);
        foreach (var (kind, pct) in l) { w.Write(vars.DbRef("SurfaceTypes", kind)); w.Write((float)pct); }
        return ms.ToArray();
    }

    /// TArray<FSurfaceTypeData {SurfaceType, Percentage 0..1}> SurfaceTypesData, each element with the header of the
    /// template's first element (`like`: the bytes of a vanilla SurfaceTypesData).
    public static byte[] SurfaceTypesData(DbTable locs, IEnumerable<(string kind, double fraction)> mix, byte[] like, Schema schema, string elementStruct)
    {
        int p = 4;
        var slots = AcrRef.Unv.ReadHeader(like, ref p);
        int typeIdx = schema.IndexOf(elementStruct, "SurfaceType"), pctIdx = schema.IndexOf(elementStruct, "Percentage");
        if (slots.Count != 2 || slots.Any(s => s.Zero) || slots[0].Index != typeIdx || slots[1].Index != pctIdx)
            throw new InvalidDataException("SurfaceTypesData: the template element is not {SurfaceType, Percentage}");
        var l = mix.ToList();
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        w.Write(l.Count);
        foreach (var (kind, fraction) in l)
        {
            AcrRef.Unv.WriteHeader(w, slots);
            w.Write(locs.DbRef("SurfaceTypes", kind)); w.Write((float)fraction);
        }
        return ms.ToArray();
    }

    /// The sectors (TArray<FTrackSector>) with each SurfaceType set to kinds[i]; the count must match.
    public static byte[] SectorSurfaces(byte[] bytes, string[] kinds, DbTable vars, Schema schema, CUE4Parse.MappingsProvider.PropertyType arrayType)
    {
        int p = 0;
        int n = BinaryPrimitives.ReadInt32LittleEndian(bytes); p += 4;
        if (n != kinds.Length) throw new InvalidDataException($"template has {n} sectors, the stage {kinds.Length}");
        var st = arrayType.InnerType!.StructType!;
        int typeIdx = schema.IndexOf(st, "SurfaceType");
        using var ms = new MemoryStream();
        int copied = 0;
        for (int i = 0; i < n; i++)
        {
            bool done = false;
            foreach (var slot in AcrRef.Unv.ReadHeader(bytes, ref p))
            {
                if (slot.Zero) continue;
                int at = p;
                schema.SkipProperty(bytes, ref p, schema.Property(st, slot.Index), vars.Package);
                if (slot.Index != typeIdx) continue;
                ms.Write(bytes, copied, at - copied);
                ms.Write(vars.DbRef("SurfaceTypes", kinds[i]));
                copied = p; done = true;
            }
            if (!done) throw new InvalidDataException($"sector {i} has no serialized SurfaceType");
        }
        if (p != bytes.Length) throw new InvalidDataException("sector array has trailing bytes");
        ms.Write(bytes, copied, bytes.Length - copied);
        return ms.ToArray();
    }

    /// Each sector's SurfaceType row (TArray<FTrackSector>), null for a sector that has none serialized.
    public static string?[] SectorKindsOf(byte[] bytes, DbTable vars, Schema schema, CUE4Parse.MappingsProvider.PropertyType arrayType)
    {
        int p = 0;
        int n = BinaryPrimitives.ReadInt32LittleEndian(bytes); p += 4;
        var st = arrayType.InnerType!.StructType!;
        int typeIdx = schema.IndexOf(st, "SurfaceType");
        var kinds = new string?[n];
        for (int i = 0; i < n; i++)
            foreach (var slot in AcrRef.Unv.ReadHeader(bytes, ref p))
            {
                if (slot.Zero) continue;
                int at = p;
                schema.SkipProperty(bytes, ref p, schema.Property(st, slot.Index), vars.Package);
                if (slot.Index == typeIdx) kinds[i] = vars.ReadDbRef(bytes, ref at).row;
            }
        return kinds;
    }

    /// Does SectorSurfaces give back the game's own sectors (the surface stages', Hafren South's...) byte for byte when it
    /// writes the kinds they have? A round trip, so a mod whose copy of the tables wins does not break it.
    public static bool SectorSelfCheck(Dictionary<string, DbTable> t, Schema schema)
    {
        var vars = t["TracksVariants"];
        int idx = schema.IndexOf("DBTrackVariant", "Sectors");
        var type = schema.Property("DBTrackVariant", idx);
        var rows = MenuLocations.Surfaces.Values.Select(x => x.variant).Append("WelesS4HafrenSouthFullForward").Distinct().Where(vars.Has).ToList();
        if (rows.Count == 0) { Console.WriteLine("menu sectors: no vanilla rows to check the encoding against; sectors kept as the template's"); return false; }
        foreach (var row in rows)
        {
            bool ok;
            try
            {
                var b = vars[row].Get(idx).Bytes;
                var kinds = SectorKindsOf(b, vars, schema, type);
                ok = kinds.Length > 0 && kinds.All(k => k is not null) && SectorSurfaces(b, kinds!, vars, schema, type).AsSpan().SequenceEqual(b);
            }
            catch (Exception) { ok = false; }   // not serialized, or bytes it cannot read: the template's sectors stay
            if (!ok) { Console.WriteLine($"menu sectors: the encoding does not match the game's own ({row}); sectors kept as the template's"); return false; }
        }
        return true;
    }

    /// Do SurfaceTypes and SurfaceTypesData encode the game's own mixed rows as they are? (Elatia's variant, Greece's location)
    public static bool SelfCheck(Dictionary<string, DbTable> t, Schema schema)
    {
        var vars = t["TracksVariants"]; var locs = t["TracksLocations"];
        int vIdx = schema.IndexOf("DBTrackVariant", "SurfaceTypes"), lIdx = schema.IndexOf("DBTrackLocation", "SurfaceTypesData");
        const string variant = "GreeceS3ElatiaFullForward", location = "Greece";
        if (!vars.Has(variant) || !locs.Has(location)) { Console.WriteLine("menu surfaces: no Elatia / Greece rows to check the encoding against"); return false; }
        var v = vars[variant].Get(vIdx).Bytes;
        bool okV = SurfaceTypes(vars, [("Gravel", 85), ("Tarmac", 15)]).AsSpan().SequenceEqual(v);
        var lb = locs[location].Get(lIdx).Bytes;
        var elem = schema.Property("DBTrackLocation", lIdx).InnerType!.StructType!;
        bool okL = SurfaceTypesData(locs, [("Gravel", 0.78999996f), ("Tarmac", 0.21f)], lb, schema, elem).AsSpan().SequenceEqual(lb);
        if (!okV || !okL) Console.WriteLine($"menu surfaces: the encoding does not match the game's own ({(okV ? "" : "Elatia's SurfaceTypes ")}{(okL ? "" : "Greece's SurfaceTypesData")}); surfaces kept as the template's");
        return okV && okL;
    }

    /// The registry's part (Registry.Run, after AddMenu): each one-kind stage's sectors, then each mixed IR stage's
    /// variants and sectors, then each new location with a mixed stage.
    public static void Apply(List<StageSpec> specs, Dictionary<string, DbTable> t, Schema schema, string? irRoot)
    {
        OneKindSectors(specs, t, schema, irRoot);
        var mixed = specs.Where(s => Mix(s.StageJson(irRoot)) is not null).ToList();
        if (mixed.Count == 0 || !SelfCheck(t, schema)) return;
        var vars = t["TracksVariants"];
        int surfIdx = schema.IndexOf("DBTrackVariant", "SurfaceTypes"), sectorsIdx = schema.IndexOf("DBTrackVariant", "Sectors");
        foreach (var s in mixed)
        {
            foreach (var v in s.Variants)
            {
                var json = s.VariantJson(v, irRoot)!;   // fork extension: each variant's own split
                var mix = Of(s, v, irRoot)!;
                var kinds = SectorKinds(json, new StageRoute(json).SectorEnds, mix[0].kind);
                var r = vars[v.Row];
                r.Set(surfIdx, SurfaceTypes(vars, mix));
                r.Set(sectorsIdx, SectorSurfaces(r.Get(sectorsIdx).Bytes, kinds, vars, schema, schema.Property("DBTrackVariant", sectorsIdx)));
                Console.WriteLine($"  menu {(v.Ir is null ? s.Id : v.Row)}: surfaces {string.Join(", ", mix.Select(x => $"{x.kind} {x.pct:0}%"))}; sectors {string.Join(", ", kinds)}");
            }
        }

        var locs = t["TracksLocations"];
        int dataIdx = schema.IndexOf("DBTrackLocation", "SurfaceTypesData");
        var elem = schema.Property("DBTrackLocation", dataIdx).InnerType!.StructType!;
        foreach (var g in specs.Where(s => s.Location.Template is not null).GroupBy(s => s.Location.Row))
        {
            if (!g.Any(s => mixed.Contains(s))) continue;
            var shares = g.Select(s => Share(s.StageJson(irRoot))).ToList();
            if (shares.Any(x => x is null)) continue;   // a stage without the IR's split: the location keeps the template's
            double total = shares.Sum(x => x!.Value.length);
            if (total <= 0) continue;
            var split = shares.SelectMany(x => x!.Value.mix.Select(m => (m.kind, m: x.Value.length * m.pct / 100)))
                .GroupBy(x => x.kind).Select(k => (kind: k.Key, fraction: Math.Round(k.Sum(x => x.m) / total, 2)))
                .Where(x => x.fraction > 0).OrderByDescending(x => x.fraction).ToList();
            var row = locs[g.Key];
            row.Set(dataIdx, SurfaceTypesData(locs, split, row.Get(dataIdx).Bytes, schema, elem));
            Console.WriteLine($"  location {g.Key}: surfaces {string.Join(", ", split.Select(x => $"{x.kind} {100 * x.fraction:0}%"))}");
        }
    }

    /// A stage of one kind (Location.Surface, no mixed surface_mix): every sector's SurfaceType is that kind.
    static void OneKindSectors(List<StageSpec> specs, Dictionary<string, DbTable> t, Schema schema, string? irRoot)
    {
        var one = specs.Where(s => s.Location.Surface is not null && Mix(s.StageJson(irRoot)) is null).ToList();
        if (one.Count == 0 || !SectorSelfCheck(t, schema)) return;
        var vars = t["TracksVariants"];
        int idx = schema.IndexOf("DBTrackVariant", "Sectors");
        var type = schema.Property("DBTrackVariant", idx);
        foreach (var s in one)
            foreach (var v in s.Variants)
            {
                var r = vars[v.Row];
                try
                {
                    var b = r.Get(idx).Bytes;
                    int n = BinaryPrimitives.ReadInt32LittleEndian(b);
                    r.Set(idx, SectorSurfaces(b, Enumerable.Repeat(s.Location.Surface!, n).ToArray(), vars, schema, type));
                    Console.WriteLine($"  menu {s.Id}: sectors {s.Location.Surface} x {n}");
                }
                catch (Exception e)   // a hand spec's template whose sectors it cannot read: they stay the template's
                {
                    Console.WriteLine($"  menu {s.Id}: sectors of {v.Row} kept as the template's ({e.Message})");
                }
            }
    }

    /// verify: each sector's SurfaceType row ({Table, Row}), in order.
    public static List<string?> SectorRows(JObject variant) =>
        ((JArray?)variant["Sectors"] ?? []).Select(x => (string?)x["SurfaceType"]?["Row"]).ToList();

    /// verify: the variant's SurfaceTypes as the registry writes it ({Key: {Table, Row}, Value}), null for a stage of one kind.
    public static JArray? ExpectedSurfaceTypes(StageSpec s, StageSpec.VariantSpec v, string? irRoot) =>
        Of(s, v, irRoot) is { } mix
            ? new JArray(mix.Select(x => new JObject { ["Key"] = new JObject { ["Table"] = "SurfaceTypes", ["Row"] = x.kind }, ["Value"] = (double)(float)x.pct }))
            : null;
}
