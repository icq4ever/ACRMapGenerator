using CUE4Parse.MappingsProvider;

namespace AcrRef;

/// fork extension (Variants.cs): a plain actor that owns what is drawn, in the level a stage's variants share.
internal sealed partial class GameMeshInstances
{
    public const string StageActor = "AcrMgStage";

    /// The actor the components placed by reference belong to: the stage's own where there is one, else the gameplay
    /// cell's SplinesActor.
    static (int actor, string cls) Owner(LegacyPackage cell)
    {
        int own = Enumerable.Range(0, cell.ExportCount).FirstOrDefault(e => cell.ExportName(e) == StageActor && cell.ExportClass(e) == "Actor", -1);
        return own >= 0 ? (own, "Actor") : (Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportClass(e) == "SplinesActor"), "SplinesActor");
    }

    /// Adds it to the cell's level, at the origin: an engine Actor with a SceneComponent as its root, a copy of the
    /// SplinesActor's (no properties).
    public static void AddStageActor(LegacyPackage cell, TypeMappings mappings)
    {
        int splines = Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportClass(e) == "SplinesActor"), level = cell.ExportOuter(splines) - 1;
        int root = Enumerable.Range(0, cell.ExportCount).Single(e => cell.ExportOuter(e) == splines + 1 && cell.ExportName(e) == "Root");
        int p = 0;
        if (cell.ExportClass(root) != "SceneComponent" || Unv.ReadHeader(cell.GetExportData(root), ref p).Count != 0)
            throw new NotSupportedException($"{cell.ExportName(splines)}.Root is not a SceneComponent without properties");
        cell.AddExportName(StageActor);
        int engine = cell.FindOrAddImport("/Script/CoreUObject", "Package", 0, "/Script/Engine");
        int Cls(string c) => cell.FindOrAddImport("/Script/CoreUObject", "Class", engine, c);
        int Cdo(string c) => cell.FindOrAddImport("/Script/Engine", c, engine, "Default__" + c);
        int cls = Cls("Actor"), cdo = Cdo("Actor"), scene = Cls("SceneComponent"), sceneCdo = Cdo("SceneComponent");
        int actor = cell.AddExport(cls, cdo, level + 1, StageActor, 0, 0x8, false, []);
        int comp = cell.AddExport(scene, sceneCdo, actor, "Root", 0, 0x8, false, (byte[])cell.GetExportData(root).Clone());
        cell.SetExportData(actor - 1, new Props(mappings).PlainActor(StageActor, comp));
        cell.SetExportDeps(actor - 1, [], [comp], [cls, cdo], [level + 1]);
        cell.SetExportDeps(comp - 1, [], [], [scene, sceneCdo], [actor]);
        cell.AddExportDeps(level, "CBS", [actor]);
        cell.SetExportData(level, RaceSectors.WithActors(cell, level, [splines], [actor - 1]));
    }
}
