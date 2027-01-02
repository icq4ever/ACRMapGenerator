### Added

- **Pavements with their kerbs and lowered kerbs** (#682): Terrain, Roadside has two more kinds, measured in the LiDAR's
  points rather than placed by a rule: pavements, with the kerb's own height and place at the road's edge, and lowered
  kerbs, from where the kerb goes down in front of a drive to where it is up again. The road ends at the kerb found, without
  a painted edge line along it. Both can be added, moved and removed on the map. They need a point cloud with about
  4 ground points per m²; in France the ground behind the kerb has to be sealed on IGN's CoSIA map (a new source, fetched by
  itself) or there have to be buildings on both sides, as elsewhere. Each pavement has a surface (slabs, asphalt, beige
  asphalt, gravel or grass) told from that map and the aerial photo, without what trees hide; click a pavement on the map to
  choose another, cobbles too. A stage that has its roadside placed keeps it: Fetch it, then Place by terrain on the
  Pavements row. To try in the game: how a kerb feels at speed, and the textures.
