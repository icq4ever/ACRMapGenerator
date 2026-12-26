"""Write src/acr_map_generator/core/borders.geojson: the borders of every country and state a provider serves
(SourceInfo.region, else its country; and SourceInfo.without), from Natural Earth 1:10m (public domain, naturalearthdata.com).

    uv run --with shapely python scripts/make_borders.py [folder with the Natural Earth GeoJSON files]

Without a folder the two files (about 55 MB) are downloaded into the app's cache. Each border is grown about 2 km
(BUFFER) and then cut back by every other country (and, for a state, the other states of its country): coasts reach
out to sea, so a coastal road stays inside, while land borders stay as Natural Earth draws them. Then simplified
(TOLERANCE) and rounded, to keep the file small. Run it again after adding a provider for a new country or state.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import requests
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from acr_map_generator.core import paths, registry  # noqa: E402

NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
COUNTRIES = "ne_10m_admin_0_countries.geojson"
STATES = "ne_10m_admin_1_states_provinces.geojson"
BUFFER = 0.02  # degrees, out to sea
TOLERANCE = 0.003  # degrees
DIGITS = 4
# parts left out of a border: where the provider has no right to serve (USGS: Alaska's imagery is licensed)
LEAVE_OUT = {"US": ("US-AK",)}
OUT = ROOT / "src" / "acr_map_generator" / "core" / "borders.geojson"


def _read(folder: Path, name: str) -> list[dict]:
    f = folder / name
    if not f.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        print(f"downloading {name}")
        r = requests.get(NE + name, timeout=600)
        r.raise_for_status()
        f.write_bytes(r.content)
    return json.loads(f.read_text(encoding="utf-8"))["features"]


def _round(geom: dict) -> dict:
    def ring(r):
        out = []
        for x, y in r:
            p = [round(x, DIGITS), round(y, DIGITS)]
            if not out or p != out[-1]:
                out.append(p)
        return out

    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return {"type": "MultiPolygon", "coordinates": [[ring(r) for r in p] for p in polys]}


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else paths.cache_dir() / "natural_earth"
    countries = {}
    for f in _read(folder, COUNTRIES):
        code = f["properties"]["ISO_A2_EH"]  # ISO_A2 is "-99" for France and Norway
        countries.setdefault(code, []).append(shape(f["geometry"]))
    countries = {k: unary_union(v) for k, v in countries.items()}
    states = {}
    # a region Natural Earth draws as several states, by its ISO 3166-2 code -> theirs: Spain's autonomous
    # communities are drawn as their provinces (ES-CT: ES-B, ES-GI, ES-L, ES-T; "region_cod" ES.CT)
    regions: dict[str, set[str]] = {}
    for f in _read(folder, STATES):
        code = f["properties"]["iso_3166_2"]
        states.setdefault(code, []).append(shape(f["geometry"]))
        region = (f["properties"].get("region_cod") or "").replace(".", "-")
        if region and region != code:
            regions.setdefault(region, set()).add(code)
    states = {k: unary_union(v) for k, v in states.items()}

    infos = [p.info for p in registry.providers() if p.info.country]
    wanted = sorted({i.border for i in infos} | {k for i in infos for k in i.without})
    features = []
    for key in wanted:
        if "-" in key:
            members = {key} if key in states else regions[key]
            geom, country = unary_union([states[m] for m in members]), key.split("-")[0]
            others = [g for k, g in states.items() if k not in members and k.startswith(country + "-")]
        else:
            geom, country = countries[key], key
            others = []
        for part in LEAVE_OUT.get(key, ()):
            geom = geom.difference(states[part])
            others.append(states[part])
        others += [g for k, g in countries.items() if k != country]
        near = geom.buffer(BUFFER)
        cut = unary_union([g for g in others if g.intersects(near)])
        grown = near.difference(cut).simplify(TOLERANCE, preserve_topology=True)
        features.append({"type": "Feature", "properties": {"key": key}, "geometry": _round(mapping(grown))})
        print(f"{key}: {len(json.dumps(features[-1])) // 1000} kB")
    OUT.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "source": "Natural Earth 1:10m admin-0 and admin-1 (public domain), scripts/make_borders.py",
                "features": features,
            },
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{OUT.relative_to(ROOT)}: {OUT.stat().st_size // 1000} kB")


if __name__ == "__main__":
    main()
