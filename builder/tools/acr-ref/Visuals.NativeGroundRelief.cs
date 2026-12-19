using System.Text.Json.Nodes;
using CUE4Parse.FileProvider;

namespace AcrRef;

/// fork extension (IR stages): the native ground's relief in the visuals (NativeGround.Relief.cs): which textures get
/// the game's ORM and normal map, their MICs and tangents, and the cell's check of the tangents. Visuals.NativeGround.cs
/// calls it once per section.
internal static partial class Visuals
{
    /// The relief maps of the textures the native ground draws (null each: drawn flat): off without `relief = true`
    /// in [native_ground] or the game files. Writes rep["relief"].
    sealed class NativeRelief
    {
        readonly Dictionary<string, NativeGround.ReliefMaps?> _maps;
        readonly Dr2Materials _dr2;

        NativeRelief(Dictionary<string, NativeGround.ReliefMaps?> maps, Dr2Materials dr2) { _maps = maps; _dr2 = dr2; }

        /// The textures of the classes drawn in tiling textures (not a game material) and of the [textured] ground looks.
        public static NativeRelief Find(NativeGround.Config ng, IEnumerable<string> classes, IEnumerable<GroundLooks.Lining> looks,
            Dr2Materials dr2, Func<DefaultFileProvider>? openGame, JsonObject rep)
        {
            var list = classes.Distinct().Select(c => ng.Classes[c]).Where(c => c.Material is null).SelectMany(c => c.Mixed ?? c.Textures)
                              .Concat(looks.Select(l => l.Texture)).Distinct().ToList();
            var r = new JsonObject();
            rep["relief"] = r;
            NativeRelief Flat(string why) { r["summary"] = why; return new(list.ToDictionary(t => t, _ => (NativeGround.ReliefMaps?)null), dr2); }
            if (!NativeGround.ReliefOn(ng)) return Flat("off ([native_ground] relief)");
            if (openGame is null) return Flat("off (no game files)");
            var flat = new JsonObject();
            using var game = openGame();
            var found = NativeGround.FindReliefMaps(list, game, flat);
            r["summary"] = $"{found.Values.Count(m => m is not null)} of {found.Count} textures with the game's ORM and normal map";
            r["maps"] = new JsonObject(found.Where(x => x.Value is not null).Select(x =>
                KeyValuePair.Create(x.Key, (JsonNode?)new JsonObject { ["orm"] = x.Value!.Orm, ["normal"] = x.Value.Normal })));
            if (flat.Count > 0) r["flat"] = flat;
            return new(found, dr2);
        }

        /// Whether the texture is drawn with its relief maps.
        public bool On(string texture) => _maps.GetValueOrDefault(texture) is not null;

        /// The texture's relief maps, null: flat.
        public NativeGround.ReliefMaps? Maps(string texture) => _maps.GetValueOrDefault(texture);

        /// The section's MIC: with the texture's ORM and normal map (and the section's tangents along its box UVs, which
        /// BoxUv has written), else flat as before.
        public string Mic(string name, string texture, ProcMesh.Section s)
        {
            if (_maps.GetValueOrDefault(texture) is not { } m) return _dr2.Mic(name, texture);
            NativeGround.CreasedTangents(s);
            return _dr2.Mic(name, texture, m.Orm, m.Normal);
        }
    }

    /// The cell's check of the relief sections' tangents, section by section (CheckNativeGround).
    sealed class ReliefTally
    {
        int _secs, _tri, _wrong, _irregular;
        readonly List<string> _bad = [];   // the sections with wrong tangents: name, wrong of regular triangles

        /// A section as listed in the build report (its "relief" flag) and as read from the cell.
        public void Add(JsonObject listed, ProcMesh.Section s)
        {
            if (listed["relief"]?.GetValue<bool>() != true) return;   // tangents along the box UVs, as the game's own meshes have them
            var (t, w, i) = NativeGround.CheckTangents(s);
            _secs++; _tri += t; _wrong += w; _irregular += i;
            if (w > 0) _bad.Add($"{listed["name"]} {w} of {t}");
        }

        public void Check(Action<bool, string> c)
        {
            if (_secs == 0) return;
            // a vertex's tangent is summed over its triangles, so at a crease one of them can fall the other way (Perafort SS4: 12)
            c(_tri > 0 && _wrong <= _tri / NativeGround.WrongOneIn, $"visuals: native ground relief: {_secs} sections with the game's ORM and normal map, tangents along +U and " +
                                                  $"(N x T) * sign along +V on {_tri - _wrong} of {_tri} triangles ({_irregular} folded or sharply bent left out)" +
                                                  (_bad.Count > 0 ? $"; wrong: {string.Join(", ", _bad)}" : ""));
        }
    }
}
