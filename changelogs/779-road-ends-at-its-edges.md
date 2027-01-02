### Fixed

- **The road ends at its edges** (#779, #464): patches of road no longer appear on the grass or soil beside it, where the
  LiDAR sees the ground as bright as the road, such as bare soil or the ground under olive trees. They came also where you
  had drawn the edges by hand (Route, W). Side roads on the map still join. Build again to see it; Fetch is not needed.

### Changed

- **Lay-bys are drawn by hand** (#779): a wider spot beside the road (a passing place, a viewpoint, a bus stop) is no longer
  added by itself from the LiDAR, which can't tell it from bare soil. Draw the road's edge around it (Route, W). A road
  that leaves the stage's and isn't on the map has to be drawn as a side road.
