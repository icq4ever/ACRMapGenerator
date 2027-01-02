"""France (with Corsica) and La Réunion: the BD TOPO's woods, scrub, water and cemeteries, the farm parcels of the RPG, the protected
wetlands and peat bogs (BCAE 2), the BD Forêt's grassland and the BD CARTO's rock and scree, as polygons.

IGN's Géoplateforme WFS (no account, no key). No map of France has all of it: the BD TOPO draws what is wooded and
nothing between, the RPG (Registre parcellaire graphique) is the parcels farmers declare for the EU's aid, each with its
crop. The grass of the high mountains that nobody declares is in the BD Forêt. Ground in none of them (roads, villages,
gardens, some of the rock) has no class.

They overlap, so each sort has its level, set by what stands there on the LiDAR canopy height (nine places, 144 km²) and
on the aerial photo, from the top:

- water (no class): the wetlands' zones and the pastures go over ponds and lagoons. A pond drained and sown for a year, as
  in the Dombes, has no class either: of 11 large ones declared as fields there, the photo shows 5 under water;
- what is ploughed, sown or planted: such a parcel in a wood is a wood felled since the map was drawn, the rest of the
  overlap the crowns at its edge (half of it has trees). Not over a grove (Bois), which is drawn tree by tree;
- the BD TOPO's woods and scrub: a pasture's parcel goes over the groves in it, a mountain one over whole forests (trees
  on 68 to 86 % of where the two meet);
- wetlands, then pastures;
- rock, scree and glaciers (no class) over the summer pastures (SPH) and the BD Forêt's grass only, whose outlines, up to
  1400 ha, take in whole mountainsides. From 25 ha: smaller scree stays meadow;
- the BD TOPO's vineyards and orchards, older and coarser than the parcels', and the BD Forêt.

A permanent pasture where a wood was felled stays a wood: nothing in the maps tells it from a wooded one.

RPG.LATEST is the last edition (2025 in December 2026), one parcel an object. 1 to 3 s a layer. As with IGN's WMS, a
request is at times never answered while the same one asked again is: the first try is short.

La Réunion has the same maps but for the BD Forêt V2, the mainland's alone. Its sugar cane is a field, its banana groves
are planted ground under tall leaves, and are drawn as one too.

Licence: Etalab Licence Ouverte 2.0, which asks for the source and its date. IGN serves them all; the RPG is made by the
ASP (Agence de services et de paiement), the BCAE 2 zones by the ministry of agriculture.
"""

from __future__ import annotations

from dataclasses import replace

from ...core.land_cover import CLEAR, FIELD, VINEYARD
from ...core.registry import SourceInfo, register
from ..ign import MAINLAND, REUNION
from .outlines import Layer
from .wfs import WfsLandUse

# BD TOPO zone_de_vegetation, `nature` (all there are in December 2026; some overseas only)
VEGETATION = {
    "Bois": "forest",  # a grove
    "Forêt fermée de feuillus": "forest_broadleaf",
    "Forêt fermée mixte": "forest",
    "Forêt fermée de conifères": "forest_conifer",
    "Peupleraie": "forest_broadleaf",  # poplars
    "Forêt ouverte": "scrub",  # single trees (10-40 % of the ground) over grass and bushes
    "Lande ligneuse": "scrub",
    "Lande herbacée": "meadow",
    "Haie": "",  # hedges: too narrow for the ground's triangles in the game
    "Vigne": VINEYARD,
    "Verger": "meadow",
    "Houblonnière": FIELD,  # hops
    "Rizière": FIELD,
    # overseas
    "Canne à sucre": FIELD,
    "Bananeraie": FIELD,
    "Zone arborée": "forest",
    "Mangrove": "",
}
# BD Forêt V2, `tfv_g11`: only its grassland, which the BD TOPO has not; the rest of it is in the BD TOPO, newer
FOREST_MAP = {
    "Formation herbacée": "meadow",
    **dict.fromkeys(
        (
            "Forêt fermée feuillus",
            "Forêt fermée conifères",
            "Forêt fermée mixte",
            "Forêt fermée sans couvert arboré",
            "Forêt ouverte feuillus",
            "Forêt ouverte conifères",
            "Forêt ouverte mixte",
            "Forêt ouverte sans couvert arboré",
            "Peupleraie",
            "Lande",
        ),
        "",
    ),
}

# BD TOPO surface_hydrographique, `nature`
WATER = {
    **dict.fromkeys(
        (
            "Canal",
            "Ecoulement canalisé",
            "Ecoulement naturel",
            "Estuaire",
            "Glacier, névé",
            "Inconnue",
            "Lac",
            "Lagune",
            "Mare",
            "Plan d'eau de gravière",
            "Plan d'eau de mine",
            "Ravine",
            "Retenue",
            "Retenue-barrage",
            "Retenue-bassin portuaire",
            "Retenue-digue",
            "Réservoir-bassin",
            "Réservoir-bassin d'orage",
            "Réservoir-bassin piscicole",
        ),
        CLEAR,
    ),
    "Marais": "wetland",
    **dict.fromkeys(("Conduit buse", "Conduit forcé", "Mangrove"), ""),  # in a pipe; overseas
}
# BD TOPO limite_terre_mer, `niveau`: the shore's lines, the sea on their left (export/water.py); no ground's class
SHORE = dict.fromkeys(("Plus hautes eaux", "Plus basses eaux", ""), "")
# BD CARTO occupation_du_sol, `nature`: only what is bare in the high mountains, from 25 ha; the rest is better elsewhere
SMALL_SCALE = {
    **dict.fromkeys(("Rocher, éboulis", "Glacier, névé"), CLEAR),
    **dict.fromkeys(
        (
            "Broussailles",
            "Bâti",
            "Carrière, décharge",
            "Eau libre",
            "Forêt",
            "Mangrove",
            "Marais salant",
            "Marais, tourbière",
            "Prairie",
            "Sable, gravier",
            "Vigne, verger",
            "Zone d'activités",
        ),
        "",
    ),
}


def _crops(codes: str, name: str) -> dict[str, str]:
    return dict.fromkeys(codes.split(), name)


SOWN_GRASS = "PTR MLG LUZ TRE SAI LOT MLF MLC VES GRA"  # for a few years, between crops
# the RPG's crop codes, `code_cultu` (layer RPG.LATEST:codes_cultures, all 144 of the 2025 edition)
CROPS = {
    # cereals, maize, rice, oil and protein crops, beets, vegetables, flowers, herbs, lavender, tree nurseries
    **_crops(
        "BTH BTP MID MIS ORH ORP AVH AVP BDH BDP CAG CAH EPE MCR MCS MLT SGH SGP SOG SRS TTH TTP RIZ "
        "CZH CZP TRN ARA LIH LIP OAG OEI OHR SOJ FEV FVL FVP LDH LDP MPC PAG PHF PHI PHS PPR LEC PCH "
        "CHV CSE LIF AFG CPL GES MOH AAR AME ARP BTN CML FNU HBL LAV MOT PPP PRF PSL TAB VNL PME CSA "
        "AIL ART CAR CCN CEL CHU EPI FLA FLP FRA HPC LBF MDI MLO NVT OIG PHF POR POT PTC PVP RDI TOM TBT "
        "CID CIT MSW PEP PEV SHD",
        FIELD,
    ),
    # grass, hay of clover and lucerne, fallow land and strips of grass, orchards (the ground under the trees)
    **_crops("PPH SPH JAC JNO BOR BTA BFS", "meadow"),
    **_crops(SOWN_GRASS, "meadow"),
    **_crops("AGR CBT PFR PRU PVT PWT VRG NOS NOX OLI TRU", "meadow"),
    **_crops("VRC", VINEYARD),
    **_crops("SPL SIN", "scrub"),  # rough grazing, mostly bushes; the same not used this year
    **_crops("CAE CEE CTG TCR", "forest_broadleaf"),  # grazed chestnut and oak woods, chestnuts, coppice
    **_crops("SBO", "forest"),  # planted wood
    **_crops("SAG", "wetland"),  # reeds
    **_crops("SNU", "soil"),  # runs of pigs and poultry
    # not farmed this year (yards, heaps, works), greenhouses, salt pans; plantations overseas
    **_crops("SNE CSS MRS ACP ANA BCA BEF CAC", ""),
}
# what cannot stand in a wood: over the BD TOPO's
TILLED = {k for k, name in CROPS.items() if name in (FIELD, VINEYARD)} | set(SOWN_GRASS.split())


class FranceIgn(WfsLandUse):
    info = SourceInfo(
        id="ign_bdtopo_rpg",
        kind="landuse",
        title="IGN BD TOPO, BD CARTO, BD Forêt, farm parcels (RPG) and wetlands (BCAE 2)",
        coverage=MAINLAND.coverage,
        licence="Etalab Licence Ouverte 2.0",
        attribution="© IGN – BD TOPO, BD CARTO, BD Forêt; ASP/IGN – RPG; Ministère de l'Agriculture/IGN – BCAE 2; "
        "{date} (Etalab 2.0)",
        url="https://geoservices.ign.fr/bdtopo",
        country="FR",
        envelope=MAINLAND.envelope,
    )
    url = "https://data.geopf.fr/wfs/ows"
    crs = MAINLAND.crs
    layers = (
        Layer("LANDCOVER.FORESTINVENTORY.V2:formation_vegetale", "id", "tfv_g11", FOREST_MAP, level=0),
        # named by the answer's own id: the property that does (num_parcel) had another name in the edition before
        Layer(
            "RPG.LATEST:parcelles_graphiques",
            "",
            "code_cultu",
            CROPS,
            level=4,
            levels={"SPH": 2, **dict.fromkeys(TILLED, 7)},
        ),
        Layer("BDCARTO_V5:occupation_du_sol", "cleabs", "nature", SMALL_SCALE, level=3),
        Layer(
            "TOURBIERES_ZONES-HUMIDES.BCAE:bcae",
            "",
            "type_zone",
            {"tourbière": "wetland", "tourbiere": "wetland", "zone humide effective": "wetland"},
            level=5,
        ),
        Layer(
            "BDTOPO_V3:zone_de_vegetation",
            "cleabs",
            "nature",
            VEGETATION,
            level=6,
            levels={"Vigne": 1, "Verger": 1, "Bois": 8},
        ),
        Layer("BDTOPO_V3:surface_hydrographique", "cleabs", "nature", WATER, level=9, levels={"Marais": 5}),
        Layer("BDTOPO_V3:limite_terre_mer", "cleabs", "niveau", SHORE),
        Layer("BDTOPO_V3:cimetiere", "cleabs", "", {"": "yard"}, level=10),
    )
    timeouts = ((10, 20), (10, 60))


class ReunionIgn(FranceIgn):
    info = replace(
        FranceIgn.info,
        id=FranceIgn.info.id + REUNION.suffix,
        title="IGN BD TOPO, BD CARTO, farm parcels (RPG) and wetlands (BCAE 2)",
        coverage=REUNION.coverage,
        attribution=FranceIgn.info.attribution.replace(", BD Forêt", ""),
        country=REUNION.country,
        region=REUNION.region,
        envelope=REUNION.envelope,
    )
    crs = REUNION.crs
    layers = tuple(x for x in FranceIgn.layers if not x.typename.startswith("LANDCOVER."))


register(FranceIgn())
register(ReunionIgn())
