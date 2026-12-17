"""The classes of the ground beside the road as the map has it (fields, meadows, forest, ...): one list, shared by the
providers of kind "landuse", the ground_classes step, the app's map and what reads their result.

The names are the interface: a raster holds the index of its class in the list written beside it, so a class added
here later leaves what was made before readable."""

from __future__ import annotations

# "": no class, the ground as it is drawn without a map (water, rock, sand, quarries and other open land too, for now)
CLASSES = ("", "soil", "straw", "crop", "meadow", "forest", "forest_conifer", "scrub", "yard", "wetland")
# what a provider calls arable land: the ground_classes step makes it "crop" or "straw" by the aerial photo
FIELD = "field"
