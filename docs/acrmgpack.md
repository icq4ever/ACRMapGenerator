# Stage pack format (`.acrmgpack`)

> **Status: draft, version 1.** ACRMG writes it (`acr-map-generator pack <project>`) and ACRMG Hub (`acrmg-hub`) checks and installs it.

A pack is one location with its stages in one file, to download, install and drive. It holds each stage's
[Stage IR](stage-ir.md), who made it, the licences, and a hash of every file. There are no game files in it: the stages
are built on the player's PC with their own copy of the game (#243).

- One pack is one location (a project, a rally) with the stages its author picks, and each stage with all its variants.
  SS1 can be shared while SS2 is still being made.
- It is for installing only. A stage cannot be opened or changed from it: for that, its author shares the design
  (the location's panel, Project as a zip).
- It is data. Nothing in it is ever run.
- It installs without a network connection and without any site, unless it is [sealed](#sealed-packs).

**ACR Map Generator (ACRMG) writes packs; ACRMG Hub reads and installs them.** This page is the format's one reference,
for both and for any site that lists packs. Here the file is called a pack for short; the apps call it by its extension,
as "pack" is too easily taken for the game's own `.pak` files.

## The file

A ZIP file named `<location>-v<revision>.acrmgpack`, e.g. `corsica-v3.acrmgpack`. The name is only for people: a reader
takes nothing from it. People see the revision as the version ("version 3"); in `pack.json`, `version` is the format's.

```
pack.json                     what the pack is, and the hash of every other file
pack.sig                      the author's signature (see "Signature")
preview/                      what a list of packs shows: logo.png, tile.jpg
location/                     the location's own pictures, those it has: logo.png, plate.png, tile.png
stages/<stage>/               a stage's Stage IR, one folder a stage
  stage.json
  collision.glb
  CREDITS.md
  render/...                  vista.glb, objects.glb, facades.dds, ground_bake/, land_cover/
  replay/cameras.json
  variants/<name>/...         stage.json, replay/cameras.json
  menu/art.png                the stage's own picture
```

- `pack.json` is the first entry, at the very start of the file, and `pack.sig` the second, right after it. So what a pack
  is can be shown, and its signature checked, after reading only the start. Their local headers have their sizes: no data
  descriptor.
- The pictures in `preview/` come right after `pack.sig`, for the same reason.
- `pack.json`, `pack.sig`, `preview/` and each `CREDITS.md` are compressed with Deflate, so any ZIP program opens them. The other
  files use LZMA (ZIP method 14), with a dictionary of 8 MiB. A reader takes Stored, Deflate and LZMA, and no other method.
- ZIP64 is used where the size asks for it. No ZIP encryption (a [sealed pack](#sealed-packs) has its own), no split archives, no entries for folders.

The author picks the stages at the export: all those with a Stage IR, unless some are taken out. Every stage and every
variant has pacenotes: one without is not exported. What differs from the Stage IR folders:

- `roadside.geojson` is left out: it is for checking a stage on a map, and nothing reads it to install one.
- `render/ground_bake/`, the aerial photo and two thirds of a Stage IR's size, goes in only where the stage uses it: not
  with `native_ground` in its `settings`, as the builder then draws the ground in the game's own textures.
  `stage.json`'s `ground_bake` still names it.
- The pictures are those 8 · Install would use at that moment, since a new picture needs no new Build. The location's
  are in the pack once, and the installer puts them in each stage's `menu/`. `stage.json`'s `menu` is not used.
- `preview/` has two small pictures, made at the export as the game's menu shows them: `logo.png` (485 x 218, the author's
  own logo or the one drawn in the style chosen) and `tile.jpg` (the location's portrait picture as it is cropped, 406 x
  737 or up to twice that). Each is there when it can be made: a location without its own tile has no `tile.jpg`. They are for
  showing only, never installed.
- Pictures from `local/` are private and never go in. The export says which ones it left out.
- `CREDITS.md` is written again from the project as it is now, as Install does, with the author's email only when it is
  ticked at the export (off by default): a pack is public. The app's version is in `pack.json` only, so that a new version
  of the app does not make a new revision of every stage.

Every other file is copied byte for byte.

## `pack.json`

UTF-8 JSON, 8 MB at most. An example, shortened:

```json
{
  "schema": "acrmg/pack",
  "version": 1,
  "made_with": {"name": "ACR Map Generator", "version": "0.14.0", "url": "https://github.com/icq4ever/ACRMapGenerator"},
  "made_at": "2026-12-28T09:30:00Z",
  "revision": 3,
  "location": {
    "uid": "c1f0a5de-2f0b-4a55-8a3e-6b1f6f0f2b11",
    "id": "corsica", "name": "Corsica", "country": "FR", "description": "...",
    "settings": {"weather": "Alsace", "logo_style": "green-gold"}
  },
  "authors": [{"name": "A nickname", "url": "https://example.org"}],
  "licence": {"name": "CC BY-SA 4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"},
  "terms": "https://github.com/icq4ever/ACRMapGenerator/blob/main/TERMS.md",
  "stages": [
    {
      "uid": "5b0c3c0e-6a53-4c1e-9d0e-0f6f3d1a7c42",
      "revision": 2,
      "folder": "ss8",
      "id": "corsica_ss8", "name": "Muracciole - Noceta", "code": "SS8",
      "builder": {"made_for": 1, "needs": 1},
      "length_m": 10580.2,
      "surface_mix": {"Tarmac": 100},
      "difficulty": {"level": 7, "band": "Medium", "width_m": 4.5, "corners_per_km": 9.1},
      "splits": 2,
      "start": [9.1712, 42.1650], "finish": [9.2051, 42.1934],
      "line": [[9.1712, 42.1650], [9.1720, 42.1661]],
      "to_stop": [[9.2051, 42.1934], [9.2070, 42.1941]],
      "elevation": {"min_m": 561.0, "max_m": 910.0, "profile": [[0, 640.2], [21.2, 641.0]]},
      "variants": [
        {
          "name": "reverse", "label": "Reversed", "reverse": true, "length_m": 10492.7,
          "start": [9.2049, 42.1931], "finish": [9.1715, 42.1652], "line": [[9.2049, 42.1931], [9.2040, 42.1925]]
        }
      ],
      "open_data": [
        {"attribution": "© IGN", "title": "LiDAR HD", "used_for": ["terrain"], "licence": "Etalab 2.0", "url": "https://..."}
      ],
      "settings": {"marshals": true}
    }
  ],
  "files": [
    {"path": "location/logo.png", "size": 837674, "sha256": "..."},
    {"path": "stages/ss8/collision.glb", "size": 36152156, "sha256": "..."}
  ]
}
```

**The pack**

| Field | Meaning |
|---|---|
| `schema`, `version` | `acrmg/pack` and the format's version, a whole number |
| `made_with`, `made_at` | the app that wrote the pack, and when (UTC) |
| `revision` | the pack's revision ([below](#ids-and-revisions)) |
| `location` | the location in the game's menu: its `uid`, `id`, `name`, `country` (ISO 3166-1 alpha-2), optional `description`, optional `access`, and `settings` |
| `authors` | who made it, at least one: `name`, `url` when the project has one, and `email` only when the author ticks it at the export. A list, so that whoever changes the stages later can be added |
| `licence` | what whoever gets the pack may do with it: the stage design's licence, or [Personal use only](licensing.md#personal-use-only) in a pack for `supporter`. A pack is not written without one |
| `licence_open` | only in a pack for `supporter`: the stage design's licence, which the pack has once its author opens the location to everyone on ACRMG Hub. As `licence`. Left out when that is Personal use only too |
| `terms` | the terms of use |
| `stages` | the stages, in the project's order, at least one |
| `files` | every entry but `pack.json` and `pack.sig`: path, size in bytes, SHA-256 in lowercase hexadecimal; sorted by path |

`access` is whom the author shares the location with: `free` (everyone, and the same as leaving it out) or `supporter`
(those who support ACRMG with a donation). A site that lists packs takes it at the first listing; if the author changes it
there later, the site's counts. A program that meets a value it does not know says that it needs an update, and does not install
the pack.

**A stage**

| Field | Meaning |
|---|---|
| `uid`, `revision` | which stage it is, and which revision of it |
| `folder` | its folder in `stages/`: lowercase letters, digits and `_` |
| `id`, `name`, `code` | the stage's id, its name in the menu, and its code (`SS8`, optional) |
| `builder` | which builders can build it ([below](#older-and-newer-versions)) |
| `length_m`, `surface_mix`, `difficulty` | from `stage.json`; `difficulty` is optional |
| `splits` | how many split times it has |
| `start`, `finish` | `[lon, lat]`, WGS 84 |
| `line` | the road from start to finish, `[lon, lat]`, 500 points at most |
| `to_stop` | optional: the road from the finish to the stop, as `line`; its last point is the stop |
| `elevation` | lowest and highest point, and the height along the road: `[metres from the start, metres above sea level]`, 500 points at most |
| `variants` | the other ways to drive it, each with its own `start`, `finish`, `line` and `to_stop`; `[]` without any |
| `authors` | optional: its own, when they are not the pack's |
| `open_data` | the open data it is made from, as in `CREDITS.md`: `attribution`, `title`, `used_for`, and `licence` and `url` where known |
| `settings` | what its install needs that is not in the Stage IR |

This is enough to show a pack without opening its Stage IRs: the location, its stages and their variants, a map with
their roads, and the height along each. A program makes its links to a map site (Google Maps, OpenStreetMap) itself, from
`start`: the pack holds none.

What a stage repeats from its `stage.json` is for showing. The game gets `stage.json`'s, and the installer refuses a pack
in which `id`, `name`, `country`, `length_m` or the variants' names differ between the two.

A field a reader does not know is ignored. A missing field is an error, unless the tables call it optional.

### Settings

Install takes some choices from the project and the stage file, not from the Stage IR. They go in under the names they
have there ([stage-format.md](stage-format.md)), so that a stage is installed as its author made it:

| In `settings` of | Keys |
|---|---|
| the location | `weather` (the region itself, never `auto`), `logo_own`, `logo_style`, the other `logo_*` and `plate_*` keys, the tile's placement, `edge_posts` |
| a stage | `road_look`, `native_ground`, `marshals`, `crowd`, the art's placement |

`crowd` is the season the living spectators are dressed for (`autumn`, `winter` or `summer`), worked out at the export
from `[rally] living_crowd`, the weather and the road. Left out: they are still figures, or there are none.

A key left out has its default. The reader checks the values as ACRMG checks its project files, and never passes on a
key it does not know.

## Ids and revisions

Names are not enough: two people may both make "Corsica SS1", and both stages must fit in one game.

- **`uid`**: a random UUID (version 4, lowercase, with hyphens; a reader takes no other form), one for the location and
  one for each stage. They are made at the first export, kept in the project (`share.json`, and `<stage>.share.json` beside
  each stage file) and never change, also when the project or a stage is renamed. A copy of a project or of a stage gets
  new ones, where ACRMG sees both.
- **`revision`**: a whole number from 1, one for the pack and one for each stage. The export raises it when the content
  differs from the last export's. A published revision never changes: a fix is a new one.

The game's internal names of an installed pack are the usual ones plus `x` and the first 8 digits of the uid:
`AcrMgCorsicaSS8x5b0c3c0e`, in the location `AcrMgCorsicaxc1f0a5de`. The menu does not show them. So a pack's
location is listed beside one of the same name from a project of your own, or from another author. While both are in the game,
the project's has "(dev)" after its name in the menu. The game does not show
a pack's version: ACRMG Hub does. Should two ids still be the same, the installer says so before it installs anything.

When a location is there already, the installer compares each stage by its uid:

| The stage in the pack | ACRMG Hub |
|---|---|
| a higher revision | offers the update; only these stages are built again |
| the same revision, same files | leaves it |
| the same revision, other files | warns: a revision does not change |
| a lower revision | asks before going back |
| installed, but not in this pack | leaves it installed: the author may have exported only some stages |

A pack with a known uid but other authors is said to be so, and asked about before anything is replaced.

## Hashes

| Hash | Where | What it shows |
|---|---|---|
| of each file | `files` in `pack.json` | the pack is complete and not damaged |
| of the whole pack | not in the pack: the export shows it, and a site lists it | it is the file that was listed |

Whoever changes a pack can also write new hashes into it. That it was not altered is shown by the hash of the whole
pack, from a place you trust, or by its author's signature. Neither says that a pack is safe: that is what the checks
below are for.

## Signature

Every pack is signed by its author. ACRMG signs at the export, ACRMG Hub checks the signature before it installs, and a
pack without one, or with a wrong one, is refused.

- ACRMG makes the author's key in Settings, or at the first export, with a password when the author gives one, and asks
  to save a backup of it: the same file, with the same password. The **private key** stays in the author's work folder
  (`.keys/author.pem`, beside `Projects`) and in that backup: ACRMG never sends it anywhere, and it is never in a pack.
- `pack.sig` (64 KB at most) holds the signature and the **public key**, so a pack is checked without a network
  connection. The signature is over the exact bytes of `pack.json`, and so over the whole pack, since the hash of every
  file is in there. What is signed also names its purpose, a pack: a signature made for something else, such as
  registering a key on a site, never counts as a pack's, nor the other way round.
- To register the key on ACRMG Hub, ACRMG signs `acrmg-hub-key-v1`, the site's address and the account's ID, each with a
  line feed after it. It puts that text together itself and signs nothing a site gives it for this.
- A signature shows that the same key signed two packs. It shows neither who a person is nor who made the stages first:
  anyone can sign a pack again with a key of their own. When a new version of a location is signed with another key than
  the one installed, ACRMG Hub says so and asks first.

An author can change to a new key, in ACRMG:

- **After a loss**, the old public key is kept as a former one on the site that lists the packs, and what it signed stays
  good.
- **After a theft**, it is marked as revoked there, with the author logged in: the key alone is not enough for that. The
  author's listed packs must then be signed again. ACRMG does it for all of them in the same step, from their
  `pack.json`, and only the new signatures go to the site: the pack files stay where they are, unchanged, and so do the
  stages, their revisions and what is installed.

Before it signs a `pack.json` that comes from a site, ACRMG checks its old signature and shows the author which packs and
versions it is about to sign: with a stolen key, someone else may have made one of them. Where the author still has the
pack, ACRMG compares the two.

A pack that is not listed anywhere can be signed again only in its file, which must then be passed on again. A listed
pack's file is never changed: its hash would no longer be the listed one.

For a listed pack, ACRMG Hub takes the site's signature over the one in the file. It refuses a pack whose only signature
is by a revoked key. Whether a key is revoked can only be known with a network connection: without one, the signature in
the file counts.

`pack.sig` is UTF-8 JSON:

```json
{
  "schema": "acrmg/signature",
  "version": 1,
  "algorithm": "ed25519",
  "public_key": "<the 32 bytes, base64>",
  "signature": "<the 64 bytes, base64>"
}
```

The signature is Ed25519 (RFC 8032) over the ASCII text `acrmg-pack-v1`, one line feed (byte 0A), then the bytes of
`pack.json` as they are in the pack. Base64 is the standard alphabet with padding. An `algorithm` or a `version` the
reader does not know is refused as made with a newer app.

## Sealed packs

A location for `supporter` is sealed: whoever finds the file can see what it is, but only ACRMG Hub can install it, once the
hub's site says it is for them. A pack for everyone never is.

- Sealed are the files in `stages/`, but each `CREDITS.md` and `render/ground_bake/`: the aerial photo is open data nearly
  as it came. These, `pack.json`, `pack.sig`, `preview/` and `location/` can be read as in any pack.
- One random 32-byte key a pack, made at each export. A sealed file is compressed as a ZIP's LZMA entry is, encrypted
  with AES-256-GCM, its path as the additional data, and stored (ZIP method 0) as the 12-byte nonce, then the ciphertext
  with its tag. In `files`, `size` and `sha256` are those of the plain file, so they are checked after opening it.
- `pack.json` has the key in `sealed`, encrypted for the site:

| Field | Meaning |
|---|---|
| `to` | which key of the site's: the first 16 hex digits of the SHA-256 of its public key (X25519, 32 bytes) |
| `key` | base64 of the key encrypted with HPKE (RFC 9180, base mode, single shot): DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, AES-256-GCM; the encapsulated key, then the ciphertext. No additional data; `info` is `acrmg-pack-seal-v1` and a line feed, the author's public key (32 bytes, the one in the file's `pack.sig`), and the location's `uid` |

  So the key of one pack is worth nothing in another author's or for another location.
- While its location is for `supporter`, a sealed pack's licence is [Personal use only](licensing.md#personal-use-only),
  whatever the project's is. Once the author opens the location to everyone on the site, it is the one in `licence_open`,
  without a new export, also for whoever has the pack already. A pack without `licence_open` stays Personal use only.
- When the author makes the location for `supporter` again, who got it under `licence_open` keeps the rights it gave.
- The site gives the key of a location that has become free to everyone. One for everyone cannot be sealed afterwards
  without a new export.
- It protects the file, not what is installed from it: the game reads its files in the clear.

## Checks

ACRMG Hub makes all of them, wherever a pack came from, before it uses anything of it. The first that fails refuses the
pack, with the reason. It unpacks into a new temporary folder, moved into place only once everything has passed.

**The archive**

- Entries are `pack.json`, `pack.sig`, in that order, and exactly the files in `files`: none missing, none more, none twice.
  Each is in `preview/`, in `location/` or in the folder of a stage in `stages`.
- A path has the characters `A-Z a-z 0-9 _ - . /` only, no empty, `.` or `..` part, no part that ends in a dot, no
  Windows device name (`con`, `nul`, `com1`, ...), and 200 characters at most. No two paths differ only in case.
- The signature is there and is right for this `pack.json`.
- No links or other special entries, no comments, and no extra fields but ZIP64's.
- The entries follow one another from the first byte of the file, then the directory, then its end: nothing between,
  before or after them.
- An entry's name, method and sizes are the same in its local header and in the central directory, and no entry has a
  data descriptor: every reader sees the same pack.
- An LZMA entry's dictionary is 64 MiB at most, read from its properties before unpacking: the entry decides how much
  memory unpacking takes, and Python's `zipfile` sets no limit.
- In a sealed pack, every file that is to be sealed is stored, and opens with the pack's key.
- The sizes are counted while unpacking, not taken from the ZIP's headers. There must be room on the disk first.

| Limit | |
|---|---|
| the pack file | 8 GB |
| all files, unpacked | 20 GB |
| one stage, unpacked | 2 GB |
| one file, unpacked | 512 MB |
| number of files | 50,000 |

**The files**: only these, and each must be what its name says.

| Files | Check |
|---|---|
| `.json` | parses as UTF-8 JSON |
| `.glb` | glTF 2.0 binary with its buffers inside: no `uri` |
| `.dds` | BC1 (`DXT1`), or BC3 (`DXT5`: `render/road_marks.dds`, which has an alpha); the size fits its width, height and mip levels |
| `.png` | decodes; 8192 pixels a side at most |
| `preview/logo.png`, `preview/tile.jpg` | PNG, JPEG; 1 MB and 2048 pixels a side at most. The only files in `preview/`, and the only `.jpg` |
| `CREDITS.md` | UTF-8 text, 256 KB at most; every stage has one |
| `render/land_cover/cover.u8.gz` | gzip that unpacks to exactly `width` × `height` bytes of its `manifest.json`, 256 MB at most |

`cover.u8.gz` is the only compressed file allowed inside a pack: the builder reads it as it is. It is one grid of
numbers, not an archive.

**What the files say**

- Each file named in a `stage.json` (but in its `menu`, and in `ground_bake` where the pack has no photo) or in a manifest is a relative path inside that stage's folder
  and is in the pack.
- A stage without `native_ground` in its `settings` has `render/ground_bake/`, when its `stage.json` names it.
- Each game asset named is a path under `/Game/` with no `..`.
- Names of variants are lowercase letters, digits and `_`.
- Each `stage.json`, a variant's too, has pacenotes: its `pacenotes.tokens` is not empty.
- Text from a pack is shown as plain text, never as HTML, and never becomes part of a command line's code. Links open
  only when they start with `https://` or `http://`.

A site that lists packs needs only `pack.json`, `pack.sig`, the pictures of `preview/`, and the whole pack's hash and
size, not the pack itself. It checks these files by the same rules, the pictures against their hashes in `pack.json`; the pack's own files are checked by ACRMG Hub, before it installs.

ACRMG Hub trusts such a site no more than a pack. What it says of a pack is checked as a `pack.json` is; the file must
have the size and SHA-256 listed, and is then checked as any other. Links and redirects are followed over https only.

## Older and newer versions

A pack that cannot be installed properly is refused, with a reason a player can act on.

The builder has a **level**, a whole number raised with each change of the Stage IR that matters to it. Build writes it
into `stage.json` (`builder`); a Stage IR from before that is built again before its export. In `stage.json` and in
`pack.json`, a stage's `builder` has:

- `made_for`: the level its Stage IR was made for;
- `needs`: the lowest level that still builds it properly.

| The pack | ACRMG Hub says |
|---|---|
| `version` higher than it knows, or `needs` higher than its builder's level | made with a newer app: update ACRMG Hub |
| `made_for` lower than the oldest level its builder still reads | made with an old app (which one): ask its author for a new version |

Old packs are read for as long as possible: that oldest level is raised only when a change to the builder leaves no other
way. `version` goes up only for a change an older reader would get wrong; a new optional field does not raise it.

## Installing

ACRMG installs the stages of your own projects, ACRMG Hub those of packs, and both do it through one shared install
manager: one record of what is installed, one builder work folder, one file prefix (`zz_acrmg`). Installing from one app
leaves the other's stages in the game. The record says where each stage came from, a project or a pack.
Only one of them installs at a time: the other says so.

When a pack changes the location itself (its name, logo, tile or text), the stages of it installed before get that too,
without being built again.

ACRMG Hub keeps the installed stages' files in a folder its user chooses, and with them the location's last `pack.json` and
previews, to show what is in the game without the pack's file.

## Sizes

Six stages of a real location in Spain, 7 to 18 km (ACRMG 0.13.0): 149 to 322 MB each unpacked. All six are about 680 MB
with Deflate. Of the 10.3 km one:

| | Unpacked | Deflate |
|---|---|---|
| `render/ground_bake/` (the aerial photo) | 64 MB | 55 MB |
| `collision.glb` | 36 MB | 16 MB |
| `stage.json` | 82 MB | 13 MB |
| `menu/` | 5 MB | 5 MB |
| the rest | 5 MB | 2 MB |
| **all** | **193 MB** | **91 MB** |

With LZMA it is 71 MB, 22 % smaller, and unpacks in about 3 s. Writing `stage.json` without spaces would save 0.3 MB of
the pack, so it stays as it is.
