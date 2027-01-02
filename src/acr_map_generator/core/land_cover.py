"""The classes of the ground beside the road as the map has it (fields, meadows, forest, ...): one list, shared by the
providers of kind "landuse", the ground_classes step, the app's map and what reads their result.

The names are the interface: a raster holds the index of its class in the list written beside it, so a class added
here later leaves what was made before readable."""

from __future__ import annotations

# "": no class, the ground as it is drawn without a map (water, rock, sand, quarries and other open land too, for now).
# "forest": mixed, or a map that does not say of what
CLASSES = (
    "",
    "soil",
    "straw",
    "crop",
    "meadow",
    "forest",
    "forest_conifer",
    "scrub",
    "yard",
    "wetland",
    "forest_broadleaf",
    "sealed",
    "unsealed",
)
# "sealed": tarmac and paving (streets, car parks, squares); "unsealed": gravel and bare earth between houses
# the woods of one kind of tree -> that kind (export/scenery.py: the trees found there are of it)
TREE_KIND = {"forest_broadleaf": "broadleaf", "forest_conifer": "conifer"}
# what a provider calls arable land: the ground_classes step makes it "crop" or "straw" by the aerial photo
FIELD = "field"
# ... and vineyards: between the rows there is grass ("meadow") or bare earth ("soil"), by the photo too
VINEYARD = "vineyard"
# ... and what has no class whatever it lies on (a pond in a wetland, scree in a pasture). "" lets what is below show
CLEAR = "clear"
