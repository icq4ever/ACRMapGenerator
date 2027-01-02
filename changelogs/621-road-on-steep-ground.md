### Fixed

- **On steep ground, the road is no longer put on a bridge that is not there, nor under the ground** (#621): several steep
  steps near each other were taken as one structure, and a straight line from the first to the last could run many
  metres over a valley or through a hill. A line longer than 70 m now needs a bridge on OpenStreetMap, and one that goes
  under the ground a tunnel. Fetch reads the bridges and tunnels of the stage's area once (a small download of its own).
