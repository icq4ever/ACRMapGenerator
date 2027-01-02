# Glossary

The map and data terms used in this repository, and where each one shows up in ACRMG.
([한국어](glossary.ko.md))

## What ACRMG makes

Four things, from the stage you design to the stage you drive. Each step of the app uses what the step before made.

| | What it is | Made by | Where it is | Size |
|---|---|---|---|---|
| **1. The stage's design** (the project) | what you make: the line, timing, surfaces, side roads, the roadside's look, props, pacenotes, menu images. The project file (`.acrmg`), each stage's route file (`.route.geojson`) and stage file (`.toml`), your pacenote changes | you, in steps 1 to 5 and 7, kept by Save | the project folder | small |
| **2. The downloaded data** (the cache) | the open data fetched around each line (LiDAR terrain and point cloud, canopy height, aerial imagery, OSM roads) and what is computed from it | Fetch (step 1) and Build | the project's `_cache/`, each stage's `build/` | hundreds of MB a stage |
| **3. The Stage IR** (the build's result) | the stage as data: ground, road, scenery, timing gates, calls and menu, with the data's attribution and the tool's credit. No game files in it | Build (step 6) | each stage's `stage_ir/` | about 100 to 300 MB a stage |
| **4. The stage mod** (the files installed) | the files the game loads (`zz_acrmg_*`), made from the Stage IR by the builder with your own copy of the game, so they hold the game's own assets too | Install (step 8) | the builder work folder, installed into the game's `Paks\~mods` | |

- **To share a stage for others to change or build**, share its design (1): a click on the location's name in
  the tree, then Export, Project as a zip makes one zip of it, without the downloaded data or the builds. Whoever opens it fetches and builds it again.
- **The downloaded data (2)** is never shared: anyone can download it again, and it can be deleted at the cost of
  downloading it again (for Spain, by hand).
- **The Stage IR (3)** is the stage as built, ready for the builder: it makes the same stage on any PC with the game.
- **The stage mod (4)** is what players drive. It is not shared ([terms of use](../TERMS.md)): it holds the game's
  assets, and conflicts with other mods. Share 1 or 3, and each player's PC builds its own.

What applies to each when shared: [licensing.md](licensing.md). The folders in detail: [projects.md](projects.md#layout).

## How the data fits together

```
 inputs in GPS coordinates                    the stage's working CRS (metres)           outputs
 route file (KML, KMZ, GPX)  ─ converted ─┐
 OSM roads                   ─ converted ─┤
                                          ├─► one CRS: centre line, width,     ─► Stage IR: local metres
 national data: DTM, point   ─ as is ─────┘    surface, woods, terrain mesh         around an origin (ACR)
 cloud, canopy height, aerial                                                    ─► app map: back to GPS
 imagery (country's CRS, metres)                                                     coordinates
```

- Route files and OSM come in GPS coordinates (degrees). They are converted point by point into the working CRS.
- National data comes in the country's official CRS, already in metres. The working CRS is that CRS, so this data
  is used as it comes.
- The Stage IR is in local metres around an origin, so stages from different countries are the same to ACR.

## Coordinates

The same place has different numbers depending on the coordinate system. ACRMG meets two kinds.

| Coordinates | Unit | Typical | Where ACRMG uses them |
|---|---|---|---|
| Longitude, latitude | degrees | WGS84 (`EPSG:4326`) | route files (the stages' lines), OSM roads, the app's map |
| Projected | metres | national CRSs, UTM | national data, all computing in a stage build |

### Basic terms

**CRS (coordinate reference system)**
: The rule that says which place on Earth a pair of numbers (x, y) means. A number is only meaningful with its
  CRS, so ACRMG records the CRS of every layer (`manifest.json`, GeoTIFF headers).

**EPSG code**
: The registry number of a CRS. Stage files name their CRS this way: `[terrain] crs = "EPSG:2154"`.

**WGS84**
: The worldwide longitude/latitude CRS of GPS (`EPSG:4326`). One degree of longitude has a different length at
  each latitude (111 km at the equator, 52 km in central Finland), so it is not usable for distances.

**Projected CRS**
: A CRS that flattens one region onto a plane, with x and y in metres. Distortion is small only inside that
  region, so there is one per country or per zone.

**UTM (Universal Transverse Mercator)**
: A worldwide system of 60 zones, each 6° of longitude wide, each its own projected CRS (`EPSG:326xx` north,
  `327xx` south).

**Datum, ETRS89**
: The model of the Earth a CRS is tied to. WGS84 is the worldwide one; ETRS89 is the European one, fixed to the
  Eurasian plate as it was in 1989, so places in Europe keep their coordinates while the plate drifts (about
  2.5 cm a year). The two differ by under 1 m today. Most European national CRSs are built on ETRS89.

**Reprojection**
: Moving a grid (a raster) to another CRS: a new grid is built and its values interpolated, so a little detail is
  lost (points convert exactly). ACRMG uses national data in its own CRS, so it does not reproject it.

### Working CRS

A stage is built in one projected CRS (`[terrain] crs`). When the stage file does not name one, it is, in order:

1. the official CRS of the location's country (`[location] country`), where the stage's start lies in that
   CRS's area of use (not in overseas territories, for example);
2. the terrain provider's CRS;
3. the UTM zone of the start.

National data comes in the country's official CRS, so with 1 it is read as it comes.

### National CRSs

The source is `NATIONAL_CRS` in [`core/crs.py`](../src/acr_map_generator/core/crs.py); this table follows it.
Countries with several EPSG codes use ETRS89 / UTM officially; a stage uses the zone its start lies in.

| Country | CRS | EPSG | Agency |
|---|---|---|---|
| Austria (AT) | MGI / Austria Lambert | 31287 | BEV |
| Belgium (BE) | ETRS89 / Belgian Lambert 2008 | 3812 | NGI |
| Croatia (HR) | HTRS96 / Croatia TM | 3765 | DGU |
| Czechia (CZ) | S-JTSK / Krovak East North | 5514 | ČÚZK |
| Estonia (EE) | Estonian Coordinate System of 1997 | 3301 | Maa- ja Ruumiamet |
| Finland (FI) | EUREF-FIN / TM35FIN | 3067 | NLS |
| France (FR) | RGF93 / Lambert-93 (mainland, Corsica) | 2154 | IGN |
| Germany (DE) | ETRS89 / UTM 32N, 33N | 25832, 25833 | AdV, state survey offices |
| Greece (GR) | GGRS87 / Greek Grid | 2100 | Ktimatologio |
| Ireland (IE) | IRENET95 / Irish Transverse Mercator | 2157 | Tailte Éireann |
| Italy (IT) | ETRS89 / UTM 32N, 33N | 25832, 25833 | IGM |
| La Réunion (RE) | RGR92 / UTM 40S | 2975 | IGN |
| Latvia (LV) | LKS-92 / Latvia TM | 3059 | LĢIA |
| Lithuania (LT) | LKS94 / Lithuania TM | 3346 | NŽT |
| New Zealand (NZ) | NZGD2000 / NZTM2000 | 2193 | LINZ |
| Norway (NO) | EUREF89 / UTM 32N, 33N, 35N | 25832, 25833, 25835 | Kartverket |
| Poland (PL) | ETRF2000-PL / CS92 | 2180 | GUGiK |
| Portugal (PT) | ETRS89 / Portugal TM06 (mainland) | 3763 | DGT |
| Slovenia (SI) | Slovenia 1996 / Slovene National Grid | 3794 | GURS |
| Spain (ES) | ETRS89 / UTM 29N, 30N, 31N (mainland) | 25829, 25830, 25831 | IGN-CNIG |
| Sweden (SE) | SWEREF99 TM | 3006 | Lantmäteriet |
| Switzerland (CH) | CH1903+ / LV95 | 2056 | swisstopo |
| United Kingdom (GB) | OSGB36 / British National Grid | 27700 | Ordnance Survey |

## Terrain and LiDAR

**LiDAR**
: Laser scanning, usually from an aircraft: millions of laser pulses give the 3D position of what they hit
  (ground, trees, roofs). Most national elevation data now comes from it.

**Point cloud**
: The raw LiDAR result: a set of 3D points, often classified (ground, vegetation, building) and with the
  strength of each return (intensity). ACRMG reads the ground intensity along the road to find the paved
  surface (`pointcloud` layer; IGN's comes as COPC files).

**DTM (digital terrain model)**
: A grid of bare-ground heights: trees and buildings removed. The base of the stage: terrain mesh, road centre
  line, width and slope. ACRMG layers: `terrain` (1 m, whole stage), `terrain_fine` (0.5 m, around the road),
  `terrain_vista` (25 m, about 5 km around). IGN calls it MNT.

**DSM (digital surface model)**
: Heights of the top surface, tree tops and roofs included. Not used directly.

**DEM (digital elevation model)**
: The general term for a height grid; usually the same as a DTM.

**Canopy height**
: DSM minus DTM: how high the vegetation stands above the ground. ACRMG uses it to tell roads under trees,
  where the DTM is less reliable, from open roads (`canopy` layer; IGN calls it MNH).

**Raster, GeoTIFF**
: A raster is a grid of values (heights, colours). A GeoTIFF is an image file whose pixels hold such values and
  whose header holds its CRS and position. ACRMG caches DTM, canopy and intensity tiles as GeoTIFFs.

**Aerial imagery (orthophoto)**
: Aerial photographs corrected so that they line up with the map. ACRMG bakes them into the ground colour
  (`imagery` layer; IGN BD ORTHO in France).

**Resolution**
: The size of one grid cell, e.g. 0.5 m. A road needs about 1 m or finer; 30 m worldwide data is only good for
  distant scenery.

## ACRMG

**Data kind**
: One sort of data: terrain, roads, imagery, canopy, pointcloud, landcover, landuse, groundcover (`registry.KINDS`).

**Provider**
: One source of one data kind, usually a national open-data service, e.g. `ign_lidarhd` (terrain, France) or
  `overpass` (roads, worldwide). It declares its country, area, CRS and licence (`SourceInfo`); a stage uses
  the first provider that covers it. See [architecture.md](architecture.md#data-kinds-and-providers).

**Fallback**
: Worldwide data used where a country has no provider for a kind (planned, #38). Converted into the stage's
  working CRS when fetched.

**Layer**
: One fetched or computed dataset of a stage in `data/<stage>/`, listed in its `manifest.json` with its
  provider, licence and CRS.

**Stage IR**
: The intermediate representation ACRMG writes for the ACR builder (`out/<location>/stage_ir/<id>/`): meshes,
  centre line, timing, pacenotes, in local metres around an origin. See [stage-ir.md](stage-ir.md).
