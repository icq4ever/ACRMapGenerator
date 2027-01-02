### Changed

- **Faster LiDAR point cloud in France** (#688): it is now read at the address IGN has for reading parts of files, which
  takes more requests than the one for whole files. 3 km of road near Sully took 12 s instead of 65. Stages in France are
  built again once, from what is on the disk; where the LiDAR download was deleted, it is downloaded again.
