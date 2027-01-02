<img src="assets/icon/acrmg.svg" alt="" width="96" align="right">

# ACR Map Generator

**English** | [한국어](README.ko.md)

Builds rally stages for **Assetto Corsa Rally** from real roads, with open geodata: airborne LiDAR terrain and
OpenStreetMap roads. Made so that anyone can build the stages they want to drive, share them and enjoy them
together.

[![The app's Pacenotes step in 3D: the car before a hairpin on a forest road, seen from above, the calls ahead, one pacenote being changed, the list of pacenotes on the left, the stage's height below](docs/media/app-pacenotes-3d.jpg)](docs/media/app-pacenotes-3d.jpg)

> [!CAUTION]
> ## Never run a command from an issue that the maintainer has not confirmed
>
> **PowerShell, bash, zsh or any other terminal:** if a comment on the issues page tells you to paste a command, do not
> run it unless the maintainer (**icq4ever**, marked **Owner**) wrote it or confirmed it there. A comment has already
> been posted here that passed malware off as a fix.

## Download

**[Download the latest release](https://github.com/icq4ever/ACRMapGenerator/releases/latest)**: the file
`ACRMapGenerator-<version>-windows-x64-setup.exe` (Windows 10/11, 64-bit). Free.

1. **Run the installer.** It installs for you only, with no administrator rights, in
   `%LOCALAPPDATA%\Programs\ACR Map Generator`. Windows SmartScreen may warn that the publisher is unknown (the
   installer is not signed): More info, Run anyway.
2. **Open the app, then Settings** (top right) and check the folders. The **builder work folder** must be chosen
   before you put stages in the game, **on the same drive as the game**.
3. **To put stages in the game** (step 8, Install), your PC also needs PowerShell 7 (free). The installer's last page
   links it, and Install says when it is missing.

A new version installs over the old one, and the app tells you when one is out. Updating or uninstalling leaves
your projects and settings as they are. More help: [Getting started](https://github.com/icq4ever/ACRMapGenerator/wiki/App#getting-started-windows)
on the wiki.

> **In short**
>
> - **Free.** The app is free to use, under its [terms of use](TERMS.md).
> - **Keep the credits.** A stage you share, and a video, stream or pictures of one, credit ACR Map Generator and
>   the open data. Each stage's CREDITS.md holds both.
> - **Do not share the game files (pak).** They hold the game's own assets and conflict with other mods. Share the
>   stage's design instead.
> - **Selling needs permission first.** Ask in an issue. The supporter option of ACRMG Hub is not
>   selling and needs none.
> - **Unofficial fan tool.** Not affiliated with or endorsed by the game's makers. Stages are for offline,
>   single-player play.
>
> The full text: [Credit and licences](#credit-and-licences) and [Disclaimer](#disclaimer) below, the
> [terms of use](TERMS.md) and [docs/licensing.md](docs/licensing.md).

## How it works

One project is one location in the game's menu, and its stages are Routes on the map. The app is designed to take
them into the game in eight steps:

| Step | What you do |
|---|---|
| **1. Route** | Draw a stage on the map along the roads, or start from a KML or GPX. Place the start, splits, finish and stop, then **Fetch** the data around it and refine the line |
| **2. Terrain** | The road's surfaces and look, the ground, the ditches, walls and rockfaces beside the road, the trees and buildings |
| **3. Props** | Guardrails and fences, and the rally event's items: signs, tape, barriers, marshals and spectators, placed by safety rules; trees planted by hand |
| **4. Pacenotes** | Pacenotes suggested from the road: edit them yourself, and check them by driving the stage in 2D or 3D |
| **5. Cameras** | The replay's cameras beside the road, placed where they see the car: move one, put it on the other side or higher, turn it off, and watch the stage from them |
| **6. Build** | Makes each stage's **Stage IR** (the stage as data) |
| **7. Menu** | The location's logo, tile and stage pictures, the cars' rally plates, and what the game's menu will show: each stage's length, start, sectors and surfaces |
| **8. Install** | Builds the stage mod from the Stage IR with your own installed copy of Assetto Corsa Rally, and installs it next to other stage mods. **Test play** opens the game straight at an installed stage's service park. **Export .acrmgpack…** puts built stages in one signed file to share |

For what the app makes, see [What ACRMG makes](docs/glossary.md#what-acrmg-makes).<br/>
For each step in detail, see [the app on the wiki](https://github.com/icq4ever/ACRMapGenerator/wiki/App).<br/>
For an example, unzip `la_fauge.zip` (four stages in France) from the app's `examples` folder into your projects
folder, then open `la_fauge.acrmg` in it.

## Where it works

![Map of where the app has detailed data: LiDAR terrain, trees and buildings in France, Catalonia, Estonia, Poland and Switzerland; the country's own terrain in Wales, Japan and the rest of Spain (from files you download by hand, with trees and buildings); its own aerial imagery in Czechia, Austria, the USA and Québec; everywhere else works too, with worldwide data](docs/media/coverage.svg)

The terrain comes from the country's own open LiDAR in **France** (Corsica and La Réunion included), **Wales**, **Estonia**,
**Switzerland** and **Catalonia**, in most of **Japan** (1 m, else 5 m or 10 m), in the rest of **Spain** at 50 cm, from files you download by hand, and elsewhere from a 30 m worldwide model, which is rougher. The map and the ground's colour use the
country's own aerial imagery in France, Switzerland, Austria, Spain, Czechia, Estonia, the USA, Japan and Québec,
and satellite imagery elsewhere. All of it: [docs/data-sources.md](docs/data-sources.md#what-the-tool-uses).

## Status

Still in development, but tested all the way, from drawing a Route on the map to driving the stage in the game, with
the location's own logo, tile, stage pictures and rally plates in the game's menu. Each release improves how the stages
look.<br/>
For what changed, see the [CHANGELOG](CHANGELOG.md); for what is next, the [roadmap](docs/roadmap.md).

## Credit and licences

- **The app is free under its [terms of use](TERMS.md),** which the installer asks you to accept.
- **Each stage's CREDITS.md** holds every credit the stage needs: who made it, the tool ("Made with ACR Map
  Generator" and this repository's link, also shown in the game's location info box), the design's licence and the
  open data's attribution, e.g. **© IGN – LiDAR HD (Etalab 2.0)** and **© OpenStreetMap contributors (ODbL)**. The
  Build and Install steps write it next to the stage's files.
- **When you share a stage,** include its CREDITS.md, and where you publish it (download page, release notes or
  description) name ACR Map Generator with a link here, and the open data. The data's licences require their
  credit; it is not optional. Removing the tool's credit breaks the terms and ends your right to use the official
  builds. Free distribution needs nothing more. Selling needs permission first: ask in an issue. The supporter option
  of ACRMG Hub is not selling and needs none.
- **Do not share the game files made from a stage** (`.pak`, `.ucas`, `.utoc`): they hold Assetto Corsa Rally's own
  assets, and conflict with other mods. Share its design or its Stage IR: each player's PC builds the stage with its
  own copy of the game.
- **In a video, a stream or pictures of a stage,** write the same credits in the description.
- **Sharing a stage's design** (the location's name, Export, Project as a zip) lets others build from it. The original author's
  details and the design's licence are kept as they are.
- The code's and the designs' licences: [Licence](#licence) below. Everything: [docs/licensing.md](docs/licensing.md).

## Thanks to open data

This tool exists because public bodies and communities open their data to everyone. Our thanks to the European
Union and ESA for Copernicus; to the national and regional mapping agencies that publish their LiDAR and aerial
imagery: IGN (France), the Welsh Government, Maa- ja Ruumiamet (Estonia), ICGC (Catalonia), swisstopo, basemap.at,
IGN / CNIG and FEGA (Spain), ČÚZK (Czechia), USGS, GSI (Japan) and the Government of Québec; and to the OpenStreetMap
contributors. Please respect their work: credit each source as its licence requires, and go easy on their free
services (see [Disclaimer](#disclaimer)).

## Disclaimer

- **Unofficial.** This is a fan-made tool. It is not affiliated with or endorsed by Kunos Simulazioni,
  Supernova Games, 505 Games, the FIA/WRC, or the organisers of any rally. Assetto Corsa Rally and all event
  names are trademarks of their respective owners.
- **Not for real-world use.** Stages recreate real roads from open data, so they can differ from the real thing. Do
  not use them for navigation. These roads are open to traffic outside closed rally events, so respect local laws.
- **Game mods at your own risk.** Building and installing a stage uses your own copy of the game. Mods can stop
  working after game updates, and how they may be shared is governed by the game's terms. Back up before installing.
- **Offline, single-player.** Stages are meant for offline, single-player play. Stay out of online, leaderboard and
  competitive modes while modded stages are installed.
- **Be kind to data services.** The maps and data the app uses are all free services run by public bodies and
  communities ([the full list](docs/data-sources.md#what-the-tool-uses)). The app caches what it downloads and fetches
  again only where needed, keeps to the gap between requests a service sets, and waits and retries when a server is
  busy. Still, avoid forced re-downloads and large batch runs.
- **No warranty.** The software is provided "as is" (see the licences).

## Support

This tool is open source and free, but it is the work of its developer's time, passion and effort. Support goes to
development time, testing in the game, and keeping up the tools it needs.

- [GitHub Sponsors](https://github.com/sponsors/icq4ever)
- [Ko-fi](https://ko-fi.com/studio42)
- Kakao Pay: <br/>
<img src="assets/kakaoDonation.jpg" alt="Kakao Pay" width="160">

Besides donating, you can help like this:

- Star the repository, and share the stages you make together with their credits.
- If you make stages, you can share them on [ACRMG Hub](https://hub.acrmg.com) as supporter stages: only people who
  support ACRMG on Ko-fi can install them. Free is the default, and the choice is yours: you can also open them to
  supporters first, and make them free for everyone later. The support goes to ACRMG's development and servers, not to
  the stage's author ([terms](TERMS.md#stages-for-supporters-on-acrmg-hub)).
- When something goes wrong, tell us in an [issue](https://github.com/icq4ever/ACRMapGenerator/issues) with the log.
- If you know of open LiDAR or aerial imagery in your country or any other, tell us in [#38](https://github.com/icq4ever/ACRMapGenerator/issues/38).

---

## For developers

```
open data (LiDAR, OSM) ──► generator ──► Stage IR ──► builder ──► ACR stage mod ──► installed next to other stage mods
                           (src/)                     (builder/)
```

With this one repository, a real road becomes a stage you can drive in the game. The **generator** (`src/`,
Python) makes the road's shape, the physics ground the car drives on, the gates, the timing points (splits) and the
distant terrain from open data, and writes them as a **Stage IR**. The **builder** (`builder/`) builds the Stage IR
into an ACR stage mod with its own menu entry and installs it alongside other stage mods. The generator makes
stages from open data only, never from game files. The builder runs on your PC with your own copy of the game. No game
files are part of this repository.

This project is developed with the help of AI coding assistants. Every change is reviewed by the maintainer.

### Run from source

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the dependencies on first run). The app runs on
Windows and Linux; on Linux, `--extra gui` brings Qt WebEngine and Piper for the co-driver's voice in Drive.

```
uv run --extra gui acr-map-generator-gui [project]       # the app
uv run acr-map-generator import-route --all rally.kml   # or the command line: stage files from a KML/KMZ/GPX/GeoJSON route
uv run acr-map-generator new rally --name Rally --country FR   # or a new project,
uv run acr-map-generator import-route rally_ss1 road.gpx       # then a stage in it from its route file
uv run acr-map-generator list                            # all stages, by id: <project>_<stage>, e.g. rally_ss1
uv run acr-map-generator validate rally_ss1              # check a stage file (docs/stage-format.md)
uv run acr-map-generator build rally_ss1                 # download data and run every step
uv run acr-map-generator status rally_ss1                # what is built, what is out of date
uv run acr-map-generator install rally_ss1               # put one stage in the game
uv run acr-map-generator install --all rally             # all the stages built in the project rally
uv run acr-map-generator uninstall rally_ss1             # take one stage out of the game
uv run acr-map-generator uninstall --all rally           # all the stages of the project rally
```

`install` does what 8 · Install does, with the folders chosen in the app's Settings, and needs what that step lists;
`install` and `uninstall` act on the other PC when the game is on one ([docs/remote-mode.md](docs/remote-mode.md)). `list`,
`status`, `install` and `uninstall` take `--json`, for scripts. The Windows installer has the same commands, as
`acr-map-generator.exe` in the app's folder.

`build` only reruns what changed. Editing the line rebuilds the centre line and everything after it; while it stays
within 10 m of where the data was fetched, nothing is downloaded again. Projects live in the projects folder (by
default `ACR Map Generator\Projects` in your user folder); what is in a project folder: [docs/projects.md](docs/projects.md).

Drive's co-driver reads the calls with a Windows voice (on Linux a [Piper](https://github.com/OHF-Voice/piper1-gpl)
voice), or with the game's own co-driver once extracted from your install (from the source tree this needs the .NET SDK; the
recordings stay on your machine):

```
uv run acr-map-generator codriver-voice            # the English co-drivers; --list shows every voice in the bank
uv run --extra gui acr-map-generator tts-voice     # Linux: a British Piper voice; --list shows the English ones
```

You can also make a stage package to look at the meshes in detail. Add `[export.package]` with an `id` to the stage
file and the build makes it. The package opens in [Blender](https://www.blender.org/) and holds a camera that follows
the stage from the car's view (Space to play).

```
blender --python scripts/blender_view_package.py -- <project>/<stage>/build/package/<package id>
```

### Building into ACR

`builder/` builds a Stage IR into an ACR stage mod on your PC, using your own copy of the game. It comes from
[icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages), a fork of
[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages) by cherrymcgerry (MIT OR Apache-2.0), which adds
building from a Stage IR without any DR2 data, menu registration from the IR, pacenotes and installing next to other
stage mods. The original repository's licence files and notices are in `builder/`.

The app's step 8 runs the commands below for you, and the Windows package has the builder's tools ready. From the source
tree, or by hand, you need Windows, the game, the
[.NET 10 SDK](https://dotnet.microsoft.com/), [PowerShell 7](https://github.com/PowerShell/PowerShell),
[Rust](https://rustup.rs/) with the Visual Studio C++ Build Tools (for retoc and the mappings tool) and git. The
builder reuses the game's files through hard links, so its work folder (`ACRXS_WORK`) must be **on the game's drive**.
One-time setup:
[builder/docs/ir-stages.md](builder/docs/ir-stages.md#one-time-setup).

```powershell
$env:ACR_GAME_DIR = '<ACR dir>'
$env:ACRXS_WORK   = '<folder on the game drive>'
$env:ACR_USMAP    = "$env:ACRXS_WORK\mappings\<build>.usmap"
cd builder
pwsh -File scripts\gen-ir-spec.ps1 -Ir <project>\<stage>\stage_ir\<id> -Id AcrMg<Name> -LocationRow AcrMg<Location> -ContentRoot AcrMg   # spec from the IR
pwsh -File mods\additive\build.ps1 -Stages $env:ACRXS_WORK\acr\specs-ir -Prefix zz_acrmg -Verify      # build
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg                                             # install (game closed)
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg -Check                                      # still current?
```

Start the stage id and the location row with `AcrMg`, as the app does: the app takes a spec under `/Game/AcrMg`
without it for one of its own stages from before the prefix, and asks to take it out (#433).

Stages from this tool are packed as `zz_acrmg_*` under `/Game/AcrMg`. Menu name, location, country flag, surface,
length, logo and the route/elevation images come from the IR's `stage.json`. Install stacks ACRMG's menu tables on
top of every other installed stage mod (e.g. Sando, Thiérache); run it again after adding, updating or removing
another stage mod, or after a game update. Logos with event or federation marks go in the git-ignored `local/`
folder, never in the repository ([docs/menu-images.md](docs/menu-images.md)).

#### More
- [builder/docs/ir-stages.md](builder/docs/ir-stages.md) (setup, spec options, build, install)
- [builder/docs/other-mods.md](builder/docs/other-mods.md) (living next to other stage mods)
- [builder/docs/stage-ir.md](builder/docs/stage-ir.md#irs-from-other-producers-no-dr2-data) (IR contract, "IRs from other producers")
- [docs/stage-ir.md](docs/stage-ir.md#building-with-acr-extrastages)

### Documentation

- [docs/glossary.md](docs/glossary.md): what ACRMG makes, and the words used for the map and the data
- [docs/architecture.md](docs/architecture.md): code layout, pipeline, adding data sources, stage files, conventions
- [docs/projects.md](docs/projects.md): projects, the projects folder and what is in it, moving a project
- [docs/game-files.md](docs/game-files.md): find and read the files of your installed game
- [docs/stage-format.md](docs/stage-format.md): the stage file (`acrmg/stage`), modelled on ACR's tables
- [docs/route-import.md](docs/route-import.md): a stage's route, timing and surfaces from a GPX / KML / KMZ / GeoJSON file
- [docs/remote-mode.md](docs/remote-mode.md): the game on another PC than the one you draw on
- [docs/how-it-works.md](docs/how-it-works.md): centreline, road width and profile, bridges, terrain mesh, vista
- [docs/stage-ir.md](docs/stage-ir.md): the Stage IR export and building it with acr-extrastages
- [docs/acrmgpack.md](docs/acrmgpack.md): the stage pack (`.acrmgpack`), a location's stages in one file to share
- [docs/stage_package.md](docs/stage_package.md): stage package format
- [docs/data-sources.md](docs/data-sources.md): the open data used, the LiDAR survey and data decisions
- [docs/roadmap.md](docs/roadmap.md): status and next steps
- [docs/menu-images.md](docs/menu-images.md): menu logo, tile and stage art (format, layout, rights)
- [docs/licensing.md](docs/licensing.md): licences of this repo, the source data and built stages
- [builder/docs/ir-stages.md](builder/docs/ir-stages.md), [builder/docs/other-mods.md](builder/docs/other-mods.md):
  building and installing IR stages with the builder
- [CONTRIBUTING.md](CONTRIBUTING.md): how to add stages, data sources and code
- [CHANGELOG.md](CHANGELOG.md), [SECURITY.md](SECURITY.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## Licence

- Code and docs: MIT OR Apache-2.0, at your option ([LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE)).
- `builder/`: ACR Extra Stages (cherrymcgerry), MIT OR Apache-2.0, under its own licence files in `builder/`.
- Stage definitions (project files, stage files and routes, `examples/`): [CC BY-SA 4.0](locations/LICENSE).
- The name "ACR Map Generator" and its logo: not covered by the code licences. A modified version you distribute must use a different name, and may say it is based on ACR Map Generator.
- Official builds (the installer): free to use, under the [terms of use](TERMS.md); what to credit and when: [Credit and licences](#credit-and-licences) above.
- Stages built with this tool also carry their source data licences. See [docs/licensing.md](docs/licensing.md). Following them, and the game's terms, is the responsibility of whoever distributes a stage ([terms of use](TERMS.md#your-responsibility)).
