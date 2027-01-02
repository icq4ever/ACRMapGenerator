### Fixed

- **A long bridge no longer takes the road down to the river** (#616): over about 60 m, each end of the bridge was taken
  as a short bridge of its own, and the road ran on the water between them (the Loire at Sully: 11 m too low). The road
  now follows the bridge's deck where the LiDAR point cloud has it. A bridge over the road does not lift it. A finished
  stage is out of date at its next Build, which reads its point cloud again from the project's cache.
