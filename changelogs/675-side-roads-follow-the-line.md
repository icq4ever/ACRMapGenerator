### Fixed

- **1 · Route: the side roads were not filled in again when the stage's line changed** (#675): a line made longer had none on
  its new part, closed in the game by the ground beside the road. Those from OSM and not edited nor saved now follow the line.
  Those of your own stay, and **+OSM** says at how many junctions OSM has side roads that the list lacks, also in the
  bar at the bottom when a change of the line in Route or Build adds some. OSM's roads are loaded again for a line that
  goes well beyond the first one: until the app was closed, **Refill** and **+OSM** found nothing there.
