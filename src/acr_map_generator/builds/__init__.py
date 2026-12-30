"""Stage builds as the GUI runs them: a background BuildJob around pipeline.build, and what a built stage looks
like on the map and in the 3D view.

    job = BuildJob(["lozere_ss1"], log=print).start()
    job.snapshot()      # {"running": True, "stage": ..., "step": "corridor", "progress": [40, 120], ...}
    job.cancel()        # stops before the next step (a step that is running finishes)
    built_view("lozere_ss1")

The package, by what it does:
- build_job: BuildJob, pipeline.build in a background thread with its prints sent to the job's log;
- view_cache: what the views share: Viewer (an image remade only when what it was made from changed), overlay (a
  georeferenced PNG for the map), the stage's Stage IR files;
- map_views: the map's views of a built stage (the centre line, the Stage IR, the point cloud, terrain, surface and
  canopy and land cover images, the fetch preview, the road's edges);
- scene3d: the 3D view's scene of a Stage IR (ground texture, trees, buildings, roadside);
- rally_draft: the rally day in it as the stage has it now, not built yet;
- pacenotes: the calls for the map and the store of their edits (draft, saved versions);
- replay: the replay's cameras, placed again at each change by hand.

Each module calls the others through their module (view_cache.Viewer(...)), so a test replaces a function in the
module that has it.
"""

from .build_job import BuildJob
from .map_views import (
    _block_fill,
    built_view,
    canopy_colours,
    canopy_view,
    fetch_view,
    ir_view,
    land_cover_view,
    pointcloud_view,
    road_edges_view,
    surface_view,
    terrain_view,
)
from .pacenotes import (
    change_pacenote_edits,
    discard_pacenote_draft,
    pacenote_carried,
    pacenote_draft,
    pacenote_guess,
    pacenote_view,
    save_pacenote_drafts,
    set_pacenote_edits,
    unsaved_pacenotes,
)
from .rally_draft import rally_scene
from .replay import replay_view
from .scene3d import GROUND_PX, _ground_texture, ir_roadside, ir_scene, ir_scenery

__all__ = [
    "GROUND_PX",
    "BuildJob",
    "_block_fill",
    "_ground_texture",
    "built_view",
    "canopy_colours",
    "canopy_view",
    "change_pacenote_edits",
    "discard_pacenote_draft",
    "fetch_view",
    "ir_roadside",
    "ir_scene",
    "ir_scenery",
    "ir_view",
    "land_cover_view",
    "pacenote_carried",
    "pacenote_draft",
    "pacenote_guess",
    "pacenote_view",
    "pointcloud_view",
    "rally_scene",
    "replay_view",
    "road_edges_view",
    "save_pacenote_drafts",
    "set_pacenote_edits",
    "surface_view",
    "terrain_view",
    "unsaved_pacenotes",
]
