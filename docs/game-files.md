# The files of your installed game

`acr-map-generator game-files` finds and reads the files of the Assetto Corsa Rally installed on your PC, or on your
other PC when 8 · Install goes there ([remote-mode.md](remote-mode.md), which has to be on there): to look for something
to place on a stage, and to see how it is made. It needs what 8 · Install prepares (the tools and the game's mappings),
and says so when something is missing. It never starts the game, and writes nothing in it.

```
acr-map-generator game-files find fence sm_             each of these words in the path; * and ? as in a file's name
acr-map-generator game-files extract /Game/Props/Walls/ConcreteWallA/SM_ConcreteWallA1 --out somewhere
```

| Asked for | What comes |
|---|---|
| `/Game/...`, `/Engine/...`, `/<plugin>/...` | what the 3D view draws: a texture as `.dds` (1024 pixels at most, but for those of the ground and the roads), a mesh of `/Game/` or a material as `.model` |
| the same and `.json` | all that is read in it: a material's parameters, a mesh's slots, a level's actors |
| a path as `acr/Content/....uasset`, `Engine/Config/....ini` | the file itself, as the game has it |

`find` gives the names to ask for, 1000 at most, with their bytes. The package's own file, for its bytes, is its name
with `/Game/` written `acr/Content/` and `.uasset` (a level: `.umap`) at its end.

What was read is kept in `game-textures/` of the app data folder, on both PCs when the game is on the other one, and
read again when the game's build changes. Some files have several hundred MB: delete that folder to have the room back,
what is needed is read again.

They are the game's, and stay on your own PCs: never in the repository, a project or a pack.
