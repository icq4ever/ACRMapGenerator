"""Procedural roadside: ditches, guardrails and retaining walls placed by rules on the terrain beside the road.

Plausible, not surveyed. No open data maps ditches or guardrails (docs/data-sources.md), so the rules read the LiDAR
terrain model across the road at every centreline sample (2 m), on each side, from the road edge outward:

- **ditch** (cuneta) on the cut side: the ground 2-5 m beyond the edge stands CUT_RISE m or more above the edge. The
  verge becomes a shallow rounded trough (export/terrain_mesh.py VergeProfile: cosine curves from the edge down to the
  bottom and up to the terrain), faded in and out over DITCH_TAPER m at the ends of a run (a deeper ditch already in
  the terrain stays). Its size follows the real terrain: about ditch_depth_m deep, more where the cut beside it rises
  higher or the road is steeper (more water to carry: DITCH_SIZE_*), wandering a little, its bottom further out the
  deeper it is (DITCH_OM). A placed run can set its own depth. The ditch is lined (ditch_finish, or the run's own
  finish: concrete, gravel or earth, unlined): its verge triangles get their own ground material (verge_look), which the builder
  draws with that texture (a gravel one beside a dirt road in that road's soil). A concrete lining drives as concrete (hard
  and smooth: ditch_concrete_hard), a gravel one as the verge. Its outer lip is held low in front of a low bank, and of any cut beside tarmac (Plan.lip_hold).
- **guardrail** where the ground falls guardrail_drop_m or more within DROP_REACH m of the edge; on the outside of a
  tight bend (radius under guardrail_bend_radius_m) where it falls guardrail_bend_drop_m; above the sea
  (guardrail_sea: the ground SEA_OFFSETS out at SEA_LEVEL or lower, the road SEA_ROAD_ABOVE higher, falling
  SEA_MIN_DROP within DROP_REACH); and over bridges (both sides). The verge there becomes a level shoulder (fading
  out over SHOULDER_TAPER m beyond the run), and a W-beam on posts stands GUARD_OFFSET m beyond the edge. At both
  ends the beam slopes down into the ground over GUARD_RAMP m (a sloped end, abatimiento).
- **parapet** (pretil): a low stone wall instead of the guardrail above the sea (parapets on), PARAPET_HEIGHT above
  the road, its face PARAPET_FOOT m beyond the edge on the same level shoulder, reaching down to the ground behind.
- **railing** on a bridge, at the deck's edge: on a side with a pavement (RAILING_PAVED), or where the point cloud shows
  an open railing RAILING_FROM high or more (process/bridge_guards.py); a measured wall is a parapet there. Each as high
  as measured, in place of the guardrail. One placed by hand has a style (bars, rails, guarded: bars behind a guardrail,
  wall_bars: on a low wall), a colour and a height (export/railings.py).
- **concrete_block** (malecones): worn white concrete blocks with gaps between them, where the parapet would stand, on
  the same level shoulder; placed by hand only (concrete_blocks.py makes them).
- **retaining wall** at the foot of a cut steeper than wall_min_slope_deg right next to the road, its face at the
  verge's outer edge (behind the ditch), as high as the slope behind it rises (WALL_*). Its top is one even line
  along the run (wall_top): at least WALL_TOP_MIN above the road, also where the wall stands lower than the road.
- **rockface**: such a cut that is bare rock (the scenery step's rock_lookup at its foot, or steeper than
  rockface_min_slope_deg) gets no masonry but the game's own boulders (ROCKS) side by side along its foot, about as
  high as the wall would be, each turned at random, with a box collider a little inside it.

Runs are cleaned along the road (short gaps closed, short pieces dropped) and nothing is placed where a side road
leaves. Guardrails, parapets, railings, walls and rockfaces go into the Stage IR as `objects` in the builder's object format (templates + instances,
box colliders, render prototypes in render/objects.glb), the same path DR2 objects take; ditches only change the
ground. The guardrail template names the game's own guardrail mesh and material (acr_render), which the builder draws
instead of the home-made mesh when it can read the game. Small variations (the ditches' depth and width) come from a
generator seeded by the stage, so a rebuild gives the same result.
"""

from __future__ import annotations

import json
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt, maximum_filter1d, median_filter, uniform_filter1d
from scipy.spatial import cKDTree

from ..core.curve import arc_length, left_normals, resample
from ..core.surfaces import PAVEMENT_MATERIALS
from ..process.pavements import LOWERED_M, RAMP_M, WIDTHS
from . import bridge_gap, concrete_blocks, game_assets, railings
from .game_assets import GameMesh
from .ir_objects import box, collider, game_mesh, quads, quat, template, unique_ids, yaw_quat
from .terrain_mesh import (
    DITCH_RISE,
    GRADE_REACH,
    GRADE_SLOPE,
    LIP_FULL,
    LIP_NONE,
    VERGE,
    VERGE_MID,
    PavementProfile,
    VergeProfile,
)

STEP = 2.0  # m between the samples the rules read (the centreline's spacing)
OFFSETS = np.arange(0.5, 8.01, 0.5)  # m beyond the road edge where the terrain is read
CUT_RISE = 0.5  # m: ground this far above the edge, 2-5 m out (median), is a cut: ditch side
CUT_BAND = (2.0, 5.0)
DROP_REACH = 6.0  # m beyond the edge where a drop counts
DROP_BAND = (1.0, DROP_REACH)
WALL_FOOT = VERGE  # m beyond the edge: the wall's face (the verge's outer row)
WALL_SLOPE_RUN = 1.5  # m beyond the foot over which the cut's slope is measured
WALL_MIN_RISE = 1.2  # m the cut must rise over that run as well
WALL_BACK = 1.0  # m behind the face where the wall's top meets the slope
WALL_TOP_EXTRA = 0.3  # m the wall stands above the slope there
WALL_HEIGHT = (0.8, 3.0)  # m, clipped
WALL_SINK = 0.3  # m the wall reaches below its foot (no gap on uneven ground)
WALL_THICK = 0.6  # m
WALL_SEG = 2.0  # m per wall piece
WALL_TOP_SMOOTH = 12.0  # m along the road over which a wall's top line is evened out
WALL_TOP_MIN = 0.6  # m: a wall's top at least this far above the road's edge (one whose foot is lower too)
WALL_SHOW = 0.3  # m: ... and at least this far above the ground at its face
GUARD_OFFSET = VERGE_MID  # m beyond the edge: the guardrail's post line (on the level shoulder)
SHOULDER_DZ = -0.03  # m: the shoulder under a guardrail, relative to the edge
GUARD_SEG = 4.0  # m per guardrail piece (post spacing); shorter in bends (MAX_SAG)
FINE = 0.5  # m between the points a run's pieces are cut from
MAX_SAG = 0.04  # m a straight piece may stray from the curved line it follows
WALL_FOOT_SMOOTH = 9  # points (FINE apart) of running median on a wall's foot height
GUARD_BRIDGE_EXTEND = 6.0  # m of guardrail beyond each end of a bridge
GUARD_END_EXTEND = 4.0  # m a guardrail run is lengthened at each end (its approach)
JUNCTION_GAP = 8.0  # m: nothing within this of a side road (measured from its points beyond the road edge)
DEPTH_VARIATION = 0.12  # ditch depth +-12 %, wandering over ~20 m and ~7 m
OM_VARIATION = 0.08  # m the ditch bottom wanders around its offset (steeper or gentler sides)
DITCH_OM = 0.75  # m beyond the edge: the bottom of a ditch DITCH_REF_DEPTH deep (gentle sides: about 15 degrees)
DITCH_REF_DEPTH = 0.12  # m; a deeper ditch has its bottom further out (by the square root of the depth ratio) ...
DITCH_OM_RANGE = (0.5, 1.0)  # m ... within this, leaving the outer side at least 0.5 m to climb to the terrain
# (m the ground 2-5 m beyond the edge stands above it, size factor): a higher cut sheds more water into the ditch
DITCH_SIZE_CUT = ((0.5, 1.5, 3.5), (0.8, 1.0, 1.3))
DITCH_SIZE_GRADE = ((0.02, 0.10), (1.0, 1.15))  # (road grade, factor): water runs faster down a steep road
DITCH_SIZE_SMOOTH = 20.0  # m along the road over which the size is evened out
DITCH_FINISHES = (
    "concrete",
    "gravel",
    "earth",
)  # linings; the terrain mesh material of a lined ditch is ditch_<finish>
NOISE_KNOTS = ((20.0, 0.6), (7.0, 0.4))  # (m between random knots, weight): the wandering
DITCH_TAPER = 6.0  # m over which a ditch fades in and out at the ends of its run
SHOULDER_TAPER = 6.0  # m beyond a guardrail run over which its level shoulder fades out
# The start's marshals stand beside the road from where the car starts, about 116 m before the start line, to 4 m past
# the line (the builder's Marshals.cs), at most 0.9 m beyond the edge: level ground there, no ditch
START_AREA = (120.0, 8.0)  # m before and after the start line
START_OM = 1.0  # m beyond the edge the ground is level there (then up or down to the terrain at VERGE)
GUARD_RAMP = 8.0  # m of sloped end at each end of a guardrail run (at most a third of the run)
FALL_M = 6.0  # m along the road: a fall this long beside a drive keeps its barrier
FALL_GAP_M = 5.0  # m: gaps shorter than this do not end it
GUARD_RAMP_DROP = 0.8  # m the beam's base sinks over the ramp: its top (0.75 m) ends in the ground
# (close gaps shorter than, drop runs shorter than) in metres along the road
CLEAN = {
    "ditch": (6.0, 10.0),
    "guardrail": (12.0, 16.0),
    "wall": (6.0, 8.0),
    "parapet": (12.0, 16.0),
    "rockface": (6.0, 8.0),
}
BEND_SMOOTH = 20.0  # m along the road over which its curvature is evened out (the bend rule)
SEA_OFFSETS = np.arange(8.0, 40.01, 4.0)  # m beyond the edge where the sea is looked for (no data there: not sea)
SEA_LEVEL = 1.0  # m above sea level (the terrain model's heights) or lower: the sea, or its shore
SEA_ROAD_ABOVE = 3.0  # m above sea level: the road's edge at least this high
SEA_MIN_DROP = 1.0  # m the ground must also fall within DROP_REACH of the edge
PARAPET_FOOT = 0.5  # m beyond the edge: the parapet's face (on the level shoulder)
PARAPET_HEIGHT = 0.8  # m: its top above the road's edge
PARAPET_THICK = 0.45  # m
RAILING_FROM = 0.9  # m: what is measured that high at a bridge's edge and is no wall is a railing, pavement or not
RAILING_PAVED = 1.0  # m of pavement a side of a bridge has at least to get a railing rather than a guardrail
RAILING_SHARE = 0.5  # of the bridge, there
GAME_SPARE = 1.04  # the line at the bridge's edge can be this much longer than the road, outside a bend
AT_BACK = 0.1  # m from a pavement's back edge, or the deck's, to the middle of a railing
PARAPET_SEG = 2.0  # m per parapet piece
PARAPET_SINK = 0.3  # m below the lowest ground under it
PARAPET_TALL = 4.0  # m from its top to its base at most (a cliff below it: the rest is the cliff)
ROCK_PROBE = (0.5, 1.5, 2.5)  # m beyond a wall's foot where bare rock is looked for
ROCK_SCALE = (1.5, 4.0)  # a boulder's scale (its mesh at its own size times this)
ROCK_MAX_PLAN = 5.0  # m: a boulder's plan size at most
ROCK_SINK = 0.25  # of a boulder's height in the ground
ROCK_STEP = 0.7  # the next boulder this much of the last one's length along (they overlap)
ROCK_COLLIDER = 0.85  # the collider's size, of the boulder's bounding box
STRIP_VARIATION = 0.2  # the edge strip's width +-20 %, wandering (NOISE_KNOTS)
STRIP_MAX = 0.48  # m: the strip at most this wide (narrower than the verge's middle row less terrain_mesh.STRIP_ROOM)
SIDES = {"left": 1.0, "right": -1.0}


def _half_widths(hw) -> dict[str, np.ndarray]:
    """Each side's half width per sample (m from the line to that side's edge): hw is (left, right), as the road's
    edges are measured or drawn on each side on its own (process/centreline.stage_edges), or one array for both."""
    if isinstance(hw, tuple):
        return {"left": np.asarray(hw[0], dtype=float), "right": np.asarray(hw[1], dtype=float)}
    a = np.asarray(hw, dtype=float)
    return {"left": a, "right": a}


GUARD_TEMPLATE, WALL_TEMPLATE, PARAPET_TEMPLATE = "acrmg_guardrail", "acrmg_retaining_wall", "acrmg_parapet"
RAILING_TEMPLATE = "acrmg_railing_"  # + the mesh and the colour (railings.template)
ROCK_TEMPLATE = "acrmg_rockface_"  # + the boulder's name
# The game's big boulders (Props/Nature): name -> (package, extent along the mesh's x and its y, bottom and top, the
# centre of its plan in its frame (x, y); m, from the LOD0 bounds (acr-ref export); LOD0 triangles). Origin at the
# foot, z up, bottoms a little below it.
ROCKS = {
    "ForestBoulderVecsch2qx": ("/Game/Props/Nature/ForestBoulderVecsch2qx/SM_ForestBoulderVecsch2qx",
                               1.217, 0.914, -0.065, 0.685, 0.014, 0.052, 776),
    "ForestBoulderWe2rbgvaw": ("/Game/Props/Nature/ForestBoulderWe2rbgvaw/SM_ForestBoulderWe2rbgvaw",
                               1.349, 1.434, -0.069, 1.068, -0.014, -0.079, 2092),
    "ForestBoulderWfstchwaw": ("/Game/Props/Nature/ForestBoulderWfstchwaw/SM_ForestBoulderWfstchwaw",
                               2.416, 2.148, -0.208, 1.449, 0.063, 0.036, 1342),
    "ForestBoulderWgosajs": ("/Game/Props/Nature/ForestBoulderWgosajs/SM_ForestBoulderWgosajs",
                             1.281, 0.936, -0.065, 0.840, 0.001, 0.042, 1610),
    "ForestBoulderWgprbiq": ("/Game/Props/Nature/ForestBoulderWgprbiq/SM_ForestBoulderWgprbiq",
                             0.999, 0.759, -0.100, 0.530, -0.001, 0.012, 564),
    "ForestBoulderWgprbjf": ("/Game/Props/Nature/ForestBoulderWgprbjf/SM_ForestBoulderWgprbjf",
                             0.816, 0.797, -0.069, 0.583, -0.001, -0.002, 622),
}  # fmt: skip
ROCKS = {n: GameMesh(*v) for n, v in ROCKS.items()}
# The game's own guardrail (builder: acr_render): a 4 m piece, posts at 2 and 4 m, the W-beam (0.43-0.73 m high) on the
# +z side in its frame. Turned half round about y and moved 4 m along: posts at 0 and 2 m on the post line (z = 0) and
# the beam towards the road (-z), as our own mesh; consecutive pieces share no post.
GUARD_GAME = {
    "mesh": "/Game/Props/Guardrails/MetalGuardrailA/SM_MetalGuardrailASimpleCenter",
    "material": "/Game/Props/Guardrails/MetalGuardrailA/MI_MetalGuardrailA",
    "transform": {"position": [4.0, 0.0, -0.25], "rotation": [0.0, 1.0, 0.0, 0.0], "scale": None, "matrix": None},
}
GUARD_WALL, WALL_WALL = "PM_WallMetalGuardrail", "PM_WallRock"  # ACR wall materials (registered)
BLOCK_WALL = "PM_WallConcrete"


@dataclass(frozen=True)
class LineProp:
    """A line of the game's own pieces along the road, placed by hand only (no rule places it): the mesh repeated
    every `seg` m, standing on the ground `offset` m beyond the edge, a box collider `height` x `thick` (template
    frame: x along the line from 0 to seg, y up, z across)."""

    mesh: str  # the game's StaticMesh package (acr-ref mesh-uv: its bounds)
    shift: float  # m added along its x so the piece runs from 0 to seg (the mesh's own x0, negated)
    seg: float  # m per piece
    offset: float  # m beyond the edge: the line it stands on
    height: float  # m: the collider's
    thick: float  # m: the collider's, across
    sink: float  # m into the ground (its foot below the ground there)
    shape_class: str
    wall: str = GUARD_WALL  # the collider's ACR wall material
    feet: float = 0.0  # m to either side of its line: its feet, on the ground both (0: posts in the ground)
    post: str | None = None  # the game's StaticMesh of a post standing at each piece's ends (its own template), or none
    post_height: float = 0.0  # m: the post's collider


# Measured with acr-ref mesh-uv: the Alsace wire fence module is 2.0 m (x 0..2, a dark green post at x 0, hexagonal
# wire netting, 1.7 m high); Livigno's wooden fence a piece every 3.0 m (a post at x 0, two rough log rails to x 3.23
# that run into the next post, 1.2 m high, the post 0.25 m into the ground; pieces are cut FINE apart); the service park's crowd barrier 2.1 m (x -1.1..1.0,
# feet +-0.3 m, 1.1 m high), a piece every 2.0 m so they meet. The barbed wire net (Saverne's field fence, the only
# place the game has it): a 4.03 m panel (x -0.07..3.96, square netting 0.32..1.1 m and one barbed strand on top,
# 1.22 m) with a 0.98 m squared wooden post (base at 0) at each end, the post and the panel's origin on the same
# ground point as there (no shift: the panel reaches 7 cm behind its post), a piece every 4.0 m. Beyond the verge: they stand on the ground, not on the shoulder.
LINE_PROPS = {
    "wire_fence": LineProp(
        "/Game/Props/AlsaceProps/FenceModularA/SM_FenceModularPole2Module2m1", 0.0, 2.0, VERGE + 0.3, 1.7, 0.1, 0.05,
        "sArmco",
    ),
    "wooden_fence": LineProp(
        "/Game/Props/LivignoProps/ItaLivModualarFencingD/SM_ItaLivModualarFencingD1", 0.0, 3.0, VERGE + 0.3, 1.2, 0.3,
        0.0, "sLogWood", "PM_WallWoodTreeTrunks",
    ),
    "crowd_barrier_line": LineProp(
        "/Game/Props/ServicePark/CrowdBarrier1/SM_CrowdBarrier", 1.05, 2.0, VERGE, 1.1, 0.6, 0.0, "sArmco", feet=0.3
    ),
    "barbed_net": LineProp(
        "/Game/Props/Fences/SmallFencesA/SM_SmallFencesSquareNet", 0.0, 4.0, VERGE + 0.3, 1.22, 0.1, 0.0, "sArmco",
        post="/Game/Props/Fences/SmallFencesA/SM_SM_SmallFencesWoodSqPole", post_height=0.98,
    ),
}  # fmt: skip
POST_TEMPLATE = "_post"  # LINE_TEMPLATE + kind + this: a line prop's post
POST_SIZE = 0.12  # m: a post's collider, square
# m: a piece goes lower than the ground at its middle by this much at most, so that its lower foot is on the ground
FEET_DROP = 0.3
LINE_TEMPLATE = "acrmg_line_"  # + the kind
# the rally day's tape along the road, by hand only: its line here, its poles and tape with the rally day's own
# (rally_objects.py stage_objects).
TAPE_LINE = "tape_line"
TAPE_OFFSET = VERGE + 0.3  # m beyond the edge, as the fences, unless the run says
TAPE_STEP = 4.0  # m along the road between the line's points: a pole at each
# the game's barbed wire tape on branches or wooden posts, as the tape (rally_objects.py stage_objects); m between two
# poles at most, by what they are: the game's median span on Munster's branches and on Sisteron's posts
BARBED_WIRE = "barbed_wire"
BARBED_GAP = {"branch": 6.2, "post": 4.3}
# the game's orange safety netting on wooden stakes, as the tape; m between two stakes at most: the game's median span
SAFETY_NET = "safety_net"
NET_GAP = 6.0
# concrete blocks (malecones) along the edge, on the level shoulder a parapet has, a gap between each two
CONCRETE_BLOCK = "concrete_block"
BLOCK_TEMPLATE = "acrmg_concrete_block_"  # + the variant (concrete_blocks.VARIANTS)
BLOCK_JITTER = (0.05, 0.04, 1.5)  # m along, m outward, degrees turned: at most, set down by hand
EXACT_KINDS = ("pavement", "dropped_kerb")  # built to where their ends are, not to the line's nearest sample
LINE_KINDS = (*LINE_PROPS, TAPE_LINE, BARBED_WIRE, SAFETY_NET, CONCRETE_BLOCK)  # placed by hand only
# m: a ditch's lip held down (Plan.lip_hold) fades out as the terrain GRADE_REACH m behind it comes within this much of
# the graded slope's top there, so the slope always meets the terrain before its reach ends
LIP_MEET = 0.5
# beside tarmac (Plan.lip_slope): the graded slope is this much steeper (rise per m) than just meets the terrain, which
# the mesh samples a little smoothed along the road (banks.BankGround)
LIP_SLOPE_SPARE = 0.05
SHARP_M = 0.05  # m along the road over which a pavement begins and ends, at a kerb already down to the road
OTHER_LEG = 0.5  # m: ground this much nearer to another part of the road than to its own sample is beside that part


@dataclass
class Plan:
    """What goes where along the road, per side ("left" / "right"), at the centreline samples."""

    s: np.ndarray  # m along the centreline
    ditch_depth: dict[str, np.ndarray]  # m below the edge, 0 = no ditch
    ditch_om: dict[str, np.ndarray]  # m beyond the edge: the ditch bottom
    ditch_w: dict[str, np.ndarray]  # 0..1: the ditch faded in and out at the ends of a run
    guardrail: dict[str, np.ndarray]  # bool
    wall_height: dict[str, np.ndarray]  # m above the foot, 0 = no wall
    excluded: dict[str, np.ndarray]  # bool: side road mouths
    runs: list[dict] = field(default_factory=list)  # {kind, side, from_m, to_m}, a ditch's {finish} too
    ditch_finish: dict[str, np.ndarray] = field(default_factory=dict)  # lining per sample (object), None = no ditch
    parapet: dict[str, np.ndarray] = field(default_factory=dict)  # bool
    railing: dict[str, np.ndarray] = field(default_factory=dict)  # bool
    blocks: dict[str, np.ndarray] = field(default_factory=dict)  # bool: concrete blocks
    bridge: np.ndarray | None = None  # bool: on a bridged span
    rockface: dict[str, np.ndarray] = field(default_factory=dict)  # m above the foot, 0 = none
    concrete_hard: bool = False  # a concrete-lined ditch drives as concrete ([roadside] ditch_concrete_hard)
    edge_strip: dict[str, np.ndarray] = field(default_factory=dict)  # m of gravel strip along the edge (empty: none)
    # m: the terrain above the edge VERGE m out, and VERGE + GRADE_REACH m out (NaN: none), per side and sample
    lip_rise: dict[str, np.ndarray] = field(default_factory=dict)
    lip_far: dict[str, np.ndarray] = field(default_factory=dict)
    tarmac: np.ndarray | None = None  # 0..1 per sample: the road is tarmac, faded over a change (None: none is)
    # rise per m of the slope from a held lip up to the terrain (NaN: none meets it, or no ditch near), per side and sample (_lip_need)
    lip_need: dict[str, np.ndarray] = field(default_factory=dict)
    level: dict[str, np.ndarray] = field(default_factory=dict)  # bool: level ground for the start's marshals
    # (left, right) the pavements for terrain_mesh, or None: none; and m each is wide per side and sample
    pavement: tuple[PavementProfile, PavementProfile] | None = None
    paved: dict[str, np.ndarray] = field(default_factory=dict)

    def lip_hold(self) -> tuple[tuple[np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray]]:
        """((left, right) hold, (left, right) grade) per sample for terrain_mesh.HeldGround: along a ditch, how much of
        the way its outer lip is held down (its taper; full where the terrain there is LIP_FULL m or less above the
        edge, none from LIP_NONE m: a cut into a hill as it is; none either where the graded slope would not meet the
        terrain GRADE_REACH m behind the lip, a steep bank behind a low one; full at any height where a wall or
        rockface stands in front of the cut; full at any height beside tarmac too, the slope behind as steep as it
        takes: lip_slope) and whether the ground behind is graded (1) or left as it is (0, behind a wall or rockface).
        Not at side road mouths."""
        n = len(self.s)
        hold, grade = [], []
        for side in ("left", "right"):
            ditch = (self.ditch_depth[side] > 0) & ~self.excluded[side]
            cover = (self.wall_height[side] > 0) | (self.rockface.get(side, np.zeros(n)) > 0)
            rise = self.lip_rise.get(side, np.full(n, np.nan))
            low = np.clip((LIP_NONE - np.nan_to_num(rise, nan=LIP_NONE)) / (LIP_NONE - LIP_FULL), 0.0, 1.0)
            far = self.lip_far.get(side, np.full(n, np.nan))
            top = DITCH_RISE + GRADE_REACH * GRADE_SLOPE  # the graded slope's height at its reach
            low *= np.clip((top - np.nan_to_num(far, nan=np.inf)) / LIP_MEET, 0.0, 1.0)
            if self.tarmac is not None:
                low = np.maximum(low, np.where(np.isnan(self.lip_need[side]), 0.0, self.tarmac))
            hold.append(np.where(ditch, np.clip(self.ditch_w[side], 0.0, 1.0) * np.where(cover, 1.0, low), 0.0))
            grade.append(np.where(cover, 0.0, 1.0))
        return (hold[0], hold[1]), (grade[0], grade[1])

    def lip_slope(self) -> tuple[np.ndarray, np.ndarray] | None:
        """(left, right) the graded slope behind a held lip (rise per m) per sample for terrain_mesh.HeldGround: beside
        tarmac as steep as it takes to meet the terrain, GRADE_SLOPE at least, evened out along the road and never
        below what a sample needs; GRADE_SLOPE elsewhere. None: no tarmac, GRADE_SLOPE everywhere."""
        if self.tarmac is None:
            return None
        out = []
        for side in ("left", "right"):
            need = np.maximum(np.nan_to_num(self.lip_need[side], nan=0.0) + LIP_SLOPE_SPARE, GRADE_SLOPE)
            need = uniform_filter1d(maximum_filter1d(need, 3, mode="nearest"), 3, mode="nearest")
            out.append(np.where(self.tarmac > 0, need, GRADE_SLOPE))
        return out[0], out[1]

    def edge_strip_widths(self) -> tuple[np.ndarray, np.ndarray] | None:
        """(left, right) the edge strip's width per sample for terrain_mesh, or None (no strip)."""
        return (self.edge_strip["left"], self.edge_strip["right"]) if self.edge_strip else None

    def verge_look(self, styles=None) -> tuple[np.ndarray, np.ndarray]:
        """(left, right) terrain mesh material per sample for terrain_mesh's verge: ditch_<finish> along a lined ditch
        (ditch_concrete_hard for concrete that drives as concrete; a gravel one beside a dirt road in that road's soil:
        core/surfaces.py DIRT_DITCHES), None elsewhere (the plain verge). styles: the builder's style of the road per
        sample (export/pebbles.py drawn_styles), None: not known."""
        from ..core.surfaces import DIRT_DITCHES

        n = len(self.s)
        beside = np.full(n, None, dtype=object) if styles is None else np.asarray(styles, dtype=object)
        out = []
        for side in ("left", "right"):
            f = self.ditch_finish.get(side, np.full(n, None, dtype=object))
            hard = {"concrete": "ditch_concrete_hard"} if self.concrete_hard else {}
            out.append(np.array([None if x is None else DIRT_DITCHES[st] if x == "gravel" and st in DIRT_DITCHES
                                 else hard.get(x, f"ditch_{x}") for x, st in zip(f, beside)], dtype=object))  # fmt: skip
        return out[0], out[1]

    def verge_mid(self) -> tuple[VergeProfile, VergeProfile]:
        """(left, right) verge profile per sample for terrain_mesh: the ditches (rounded, wandering, faded at the ends
        of a run), the level shoulder under guardrails and in the start area (fading out beyond them), nothing elsewhere."""
        out = []
        n_fade = int(round(SHOULDER_TAPER / STEP))
        for side in ("left", "right"):
            dz, om, w = np.full(len(self.s), np.nan), np.full(len(self.s), VERGE_MID), np.zeros(len(self.s))
            d = self.ditch_depth[side] > 0
            dz[d], om[d], w[d] = -self.ditch_depth[side][d], self.ditch_om[side][d], self.ditch_w[side][d]
            none = np.zeros(len(self.s), dtype=bool)  # a shoulder under all three:
            g = self.guardrail[side] | self.parapet.get(side, none) | self.blocks.get(side, none)
            g = g | self.railing.get(side, none)
            lev = self.level.get(side, np.zeros(len(self.s), dtype=bool)) & ~d & ~g
            dz[lev], om[lev], w[lev] = SHOULDER_DZ, START_OM, 1.0
            if self.excluded[side].any():  # fading out towards a side road's mouth, whose verge is the plain one
                w[lev] = np.minimum(distance_transform_edt(~self.excluded[side]) / (n_fade + 1), 1.0)[lev]
            free = ~d & ~g & ~lev & ~self.excluded[side]
            for a, b in _runs(g | lev):
                for k in range(1, n_fade + 1):  # beyond each end, while nothing else is there
                    for i in (a - k, b + k):
                        if 0 <= i < len(g) and free[i] and 1 - k / (n_fade + 1) > w[i]:
                            mid = START_OM if lev[a if i < a else b] else VERGE_MID
                            dz[i], om[i], w[i] = SHOULDER_DZ, mid, 1 - k / (n_fade + 1)
            dz[g], om[g], w[g] = SHOULDER_DZ, VERGE_MID, 1.0
            out.append(VergeProfile(dz, om, w))
        return out[0], out[1]

    def summary(self) -> dict:
        tot: dict[str, float] = {}
        for r in self.runs:
            tot[r["kind"]] = tot.get(r["kind"], 0.0) + r["to_m"] - r["from_m"]
        return {k: round(v, 1) for k, v in sorted(tot.items())}


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Index runs [a, b] (inclusive) of True."""
    m = np.r_[False, mask, False].astype(np.int8)
    d = np.diff(m)
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0] - 1))


def _alike(mask: np.ndarray, *values: np.ndarray) -> list[tuple[int, int]]:
    """The runs of the mask, cut where one of the values changes: one ends where the next begins."""
    out = []
    for a, b in _runs(mask):
        cuts = [k for k in range(a + 1, b + 1) if any(v[k] != v[k - 1] for v in values)]
        out += zip([a, *cuts], [*cuts, b])
    return out


def clean(mask: np.ndarray, step: float, close_m: float, min_m: float) -> np.ndarray:
    """Close gaps shorter than close_m between runs, then drop runs shorter than min_m."""
    out = mask.copy()
    runs = _runs(out)
    for (_, b0), (a1, _) in zip(runs, runs[1:]):
        if (a1 - b0 - 1) * step < close_m:
            out[b0 + 1 : a1] = True
    for a, b in _runs(out):
        if (b - a + 1) * step < min_m:
            out[a : b + 1] = False
    return out


def _extend(mask: np.ndarray, n: int, stop: np.ndarray) -> np.ndarray:
    """Lengthen each run by n samples at both ends, not into stop."""
    out = mask.copy()
    for a, b in _runs(mask):
        for i in range(a - 1, max(a - n, 0) - 1, -1):
            if stop[i]:
                break
            out[i] = True
        for i in range(b + 1, min(b + n, len(mask) - 1) + 1):
            if stop[i]:
                break
            out[i] = True
    return out


def _band(lo: float, hi: float) -> np.ndarray:
    return (OFFSETS >= lo - 1e-9) & (OFFSETS <= hi + 1e-9)


def _at(o: float) -> int:
    return int(np.argmin(np.abs(OFFSETS - o)))


def _seed(name: str) -> int:
    return zlib.crc32(name.encode("utf-8"))


def _wander(rng, s: np.ndarray) -> np.ndarray:
    """Smooth random values in about -1..1 along s: NOISE_KNOTS octaves of random knots, linearly interpolated."""
    out = np.zeros(len(s))
    for spacing, weight in NOISE_KNOTS:
        knots = np.arange(0, s[-1] + spacing, spacing)
        out += weight * np.interp(s, knots, rng.uniform(-1.0, 1.0, len(knots)))
    return out


def _taper(mask: np.ndarray, n: int) -> np.ndarray:
    """0..1 per sample: 1 inside the runs of mask, rising over n samples from each end (cosine), 0 outside."""
    w = np.zeros(len(mask))
    for a, b in _runs(mask):
        k = np.arange(b - a + 1)
        edge = np.minimum(k, b - a - k) + 1  # samples from the nearer end, 1-based
        w[a : b + 1] = 0.5 - 0.5 * np.cos(np.pi * np.clip(edge / (n + 1), 0.0, 1.0))
    return w


def _lip_need(p: np.ndarray, rise: np.ndarray, hw: np.ndarray, tree: cKDTree) -> np.ndarray:
    """Per sample: the rise per m of a slope from a ditch's held lip (DITCH_RISE at VERGE) that has met the terrain
    GRADE_REACH m behind it, or NaN (no data, no room). p: (n, OFFSETS, 2) the points beside the road on one side, rise
    their height above the edge (NaN: no data), hw m to that edge, tree the centre line's. Between two legs of a
    hairpin the slope must have met it where the ground is nearer the other leg: only the nearer one's lip counts."""
    k = np.where((OFFSETS > VERGE) & (OFFSETS <= VERGE + GRADE_REACH))[0]
    o, z = OFFSETS[k], rise[:, k]
    other = np.zeros(z.shape, dtype=bool)
    # where the furthest point is beside its own sample, so are the nearer ones
    far = np.where(tree.query(p[:, k[-1]])[0] < hw + o[-1] - OTHER_LEG)[0]
    d = tree.query(p[np.ix_(far, k)].reshape(-1, 2))[0].reshape(len(far), len(k))
    other[far] = d < hw[far, None] + o - OTHER_LEG
    first = np.where(other.any(axis=1), other.argmax(axis=1), len(k))  # the first point beside another leg
    row, last = np.arange(len(p)), np.maximum(first - 1, 0)
    top = np.maximum(z[row, last], z[row, np.minimum(first, len(k) - 1)])
    return np.where(first > 0, np.maximum(top - DITCH_RISE, 0.0) / (o[last] - VERGE), np.nan)


def curvature(xy: np.ndarray, s: np.ndarray, smooth_m: float = BEND_SMOOTH, step: float = STEP) -> np.ndarray:
    """A line's curvature per point (1/m, > 0 turning left), evened out over smooth_m m (points about step m apart)."""
    if len(xy) < 3:
        return np.zeros(len(xy))
    d = np.gradient(xy, axis=0)
    heading = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    k = np.gradient(heading) / np.maximum(np.gradient(s), 1e-6)
    return uniform_filter1d(k, max(3, int(round(smooth_m / step)) | 1), mode="nearest")


def along(cl: np.ndarray, s: np.ndarray, xy: np.ndarray, tree: cKDTree | None = None):
    """Per point of xy (E, N), against the nearest stretch of the centreline (cl: E, N; s: metres along it): metres along
    it, metres left of it (negative: right), metres from it. By the two stretches at the nearest sample (tree: the
    samples', when at hand), so for a line as densely sampled as the built one."""
    p = np.atleast_2d(np.asarray(xy, float))[:, :2]
    c = cl[:, :2]
    j = (cKDTree(c) if tree is None else tree).query(p)[1]
    best = np.full(len(p), np.inf)
    m, lat = np.zeros(len(p)), np.zeros(len(p))
    for a in (np.maximum(j - 1, 0), np.minimum(j, len(s) - 2)):
        a0, ab = c[a], c[a + 1] - c[a]
        t = np.clip(((p - a0) * ab).sum(1) / np.maximum((ab**2).sum(1), 1e-12), 0, 1)
        q = p - (a0 + ab * t[:, None])
        d = np.hypot(q[:, 0], q[:, 1])
        on = d < best
        best = np.where(on, d, best)
        m = np.where(on, s[a] + t * (s[a + 1] - s[a]), m)
        lat = np.where(on, np.copysign(d, ab[:, 0] * q[:, 1] - ab[:, 1] * q[:, 0]), lat)
    return m, lat, best


def side_road_mouths(cl: np.ndarray, hw, side_roads) -> dict[str, np.ndarray]:
    """Per side ("left" / "right"): the centreline samples (cl: E, N) where a side road leaves, within JUNCTION_GAP of
    a point 2 m beyond the edge (hw: as plan_roadside's), measured from the side roads' points beyond the road's edge
    (not the part on the road itself)."""
    hws = _half_widths(hw)
    out = {side: np.zeros(len(cl), dtype=bool) for side in SIDES}
    if not len(side_roads):
        return out
    pts = []
    for line in side_roads:
        pts.append(resample(line, 1.0)[1])
    pts = np.vstack(pts)
    d_cl, j_cl = cKDTree(cl[:, :2]).query(pts)
    pts = pts[d_cl > np.maximum(hws["left"], hws["right"])[j_cl] + 1.0]
    if not len(pts):
        return out
    tree, left = cKDTree(pts), left_normals(cl)
    for side, sg in SIDES.items():
        probe = cl[:, :2] + left * (sg * (hws[side] + 2.0))[:, None]
        out[side] = tree.query(probe, distance_upper_bound=JUNCTION_GAP)[0] < JUNCTION_GAP
    return out


def pavement_profile(runs) -> PavementProfile:
    """One side's pavements (process/pavements.Run) for the terrain mesh: the kerb at its height, down and up again at each
    lowered stretch, and down to the road at both ends."""
    out = [np.zeros((0, 4))]
    end = -np.inf
    for r in sorted(runs, key=lambda r: r.from_m):
        a, b = max(r.from_m, end), r.to_m
        if b - a < 2 * RAMP_M + 0.2:
            continue
        end = b + 2 * SHARP_M
        at = [a, a + RAMP_M, b - RAMP_M, b, *(v for d in r.drops for v in d[:4])]
        s = np.unique(np.clip(at, a, b).round(3))
        kerb = np.interp(s, [a, a + RAMP_M, b - RAMP_M, b], [LOWERED_M, r.height_m, r.height_m, LOWERED_M])
        for d in r.drops:
            x = np.maximum.accumulate(np.array(d[:4]) + (0.0, 1e-6, 2e-6, 3e-6))
            kerb = np.minimum(kerb, np.interp(s, x, [r.height_m, d.height_m, d.height_m, r.height_m]))
        back = np.interp(s, [a, a + RAMP_M, b - RAMP_M, b], [LOWERED_M, r.height_m, r.height_m, LOWERED_M])
        wide = np.full(len(s), min(WIDTHS, key=lambda w: abs(w - r.width_m)))
        rows = np.column_stack([s, kerb, back, wide])
        out += [[[a - SHARP_M, 0, 0, 0]], rows, [[b + SHARP_M, 0, 0, 0]]]
    return PavementProfile(*np.vstack(out).T, tuple((r.from_m, r.to_m, PAVEMENT_MATERIALS[r.surface]) for r in runs))


def no_ditch_span(start_m: float) -> tuple[float, float]:
    """(from, to) m along the line without a ditch round the start line: START_AREA and room for its level ground to
    fade out."""
    return start_m - START_AREA[0] - SHOULDER_TAPER, start_m + START_AREA[1] + SHOULDER_TAPER


def dug_runs(runs: list[dict], start_m: float) -> list[dict]:
    """The placed runs as the build digs them: the ditches cut off at no_ditch_span, the others as they are."""
    lo, hi = no_ditch_span(start_m)
    out = []
    for r in runs:
        if r["kind"] != "ditch":
            out.append(r)
            continue
        a, b = sorted((r["from_m"], r["to_m"]))
        out += [r | {"from_m": x, "to_m": y} for x, y in ((a, min(b, lo)), (max(a, hi), b)) if y > x]
    return out


def _open(barrier: np.ndarray, s: np.ndarray, drops, falls: np.ndarray, bridge: np.ndarray) -> np.ndarray:
    """The barrier with the pavement's lowered kerbs (drops) left open, each whole: but for one with a fall behind most of
    it, for a fall of FALL_M in a longer one and for what is on a bridge. What a drive leaves of a run, hardly longer than
    its ends, goes too, unless it stands by such a fall or on a bridge."""
    long = lambda on: clean(on, STEP, FALL_GAP_M, FALL_M)  # noqa: E731
    out, long_fall = barrier.copy(), long(falls)
    for d in drops:
        whole = (s > d.from_m - STEP) & (s < d.to_m + STEP)
        if whole.any() and falls[whole].mean() <= 0.5:
            out &= ~whole | long(falls & whole) | bridge
    for a, b in _runs(barrier):
        if out[a : b + 1].all():
            continue
        for i, j in _runs(out[a : b + 1]):
            piece = slice(a + i, a + j + 1)
            if (j - i + 1) * STEP < 2 * GUARD_RAMP and not (
                long_fall[piece].sum() * STEP >= FALL_M or bridge[piece].any()
            ):
                out[piece] = False
    return out


def plan_roadside(
    dtm,
    cl: np.ndarray,  # (n, 3) E, N, deck height
    hw,  # (left, right) m from the line to each side's edge per sample (or one array for both)
    crossfall: np.ndarray,  # rise per m towards the left
    cfg,  # core.stage.RoadsideConfig
    structures: list[dict] = (),
    side_roads: list[np.ndarray] = (),  # side road lines (E, N)
    seed: str = "",
    runs: list[dict] | None = None,  # placed runs {kind, side, from_m, to_m}: where they go instead of the rules
    # (a ditch's depth_m and finish, when set: its own depth and lining)
    rock_at=None,  # (E, N) -> bool: bare rock (process.scenery.rock_lookup), or None: by the slope alone
    rule_kinds: set[str] | None = None,  # with runs: these kinds by the rules (cfg's toggles), the others as placed
    tarmac: np.ndarray | None = None,  # bool per sample: the road is tarmac (None: none): Plan.lip_hold
    start_m: float | None = None,  # the start line: no ditch in START_AREA round it, placed or not (None: anywhere)
    pavements: dict | None = None,  # per side the pavements there (process/pavements.Run): no ditch, wall or shoulder
    walked: dict | None = None,  # the pavements that say which bridges have a railing, where `pavements` has none
    guards: dict | None = None,  # per side what was measured at the bridges' edges (process/bridge_guards.Guard)
) -> Plan:
    """Where the ditches, guardrails, parapets, walls and rockfaces go along the road and how they are shaped. By the
    rules, or where `runs` puts them (placed once by the rules and edited since: core.stage.RoadsideRun); either way
    the ditches' size (unless a run sets its depth), the walls' and rockfaces' height and the shoulder under
    guardrails and parapets come from the terrain there. The kinds turned on in cfg are the ones the rules place;
    placed runs are built whatever their kind (the toggles choose what Generate places, not what is built). With
    `rule_kinds`, only those kinds come from the rules and the others from `runs` (Place by terrain for some kinds:
    a ditch placed by the rules keeps clear of the guardrails as placed)."""
    n = len(cl)
    s = arc_length(cl)
    hws = _half_widths(hw)

    def placed(kind: str) -> bool:
        """The kind comes from the placed runs, not the rules."""
        return runs is not None and (rule_kinds is None or kind not in rule_kinds)

    def given(kind: str, side: str, key: str | None = None):
        """Where the runs of a kind lie on a side (bool per sample); with key, also that key's value per sample
        (object, None where a run leaves it unset; a later run wins where runs overlap)."""
        m, v = np.zeros(n, dtype=bool), np.full(n, None, dtype=object)
        for r in runs or ():
            if r["kind"] == kind and r["side"] == side:
                a, b = sorted((r["from_m"], r["to_m"]))
                k = (s >= a - 1e-6) & (s <= b + 1e-6)
                m |= k
                if key is not None:
                    v[k] = r.get(key)
        return m if key is None else (m, v)

    # the road's grade, evened out along the road: a ditch beside a steep road carries more water
    win = max(3, int(round(DITCH_SIZE_SMOOTH / STEP)) | 1)
    grade = uniform_filter1d(np.abs(np.gradient(cl[:, 2], s)) if n > 1 else np.zeros(n), win, mode="nearest")

    left = left_normals(cl)
    kappa = curvature(cl[:, :2], s)  # the outside of a tight bend
    bridge = np.zeros(n, dtype=bool)
    for st in structures:
        bridge |= (s >= st["from_m"]) & (s <= st["to_m"])

    mouths = side_road_mouths(cl, hw, side_roads)
    area = no_ditch = np.zeros(n, dtype=bool)
    if start_m is not None:
        a, b = start_m - START_AREA[0], start_m + START_AREA[1]
        area = (s >= a) & (s <= b)
        lo, hi = no_ditch_span(start_m)
        no_ditch = (s >= lo) & (s <= hi)

    pavement, paved = None, {side: np.zeros(n) for side in SIDES}
    if pavements and any(pavements.values()):
        pavement = tuple(pavement_profile(pavements[side]) for side in ("left", "right"))
        paved = {side: p.at(s)[2] for side, p in zip(("left", "right"), pavement)}
    seen = {
        side: pavement_profile((walked or {}).get(side, [])).at(s)[2] if (walked or {}).get(side) else 0.0
        for side in SIDES
    }

    rng = np.random.default_rng(_seed(seed))
    min_slope = np.tan(np.radians(cfg.wall_min_slope_deg))
    rock_slope = np.tan(np.radians(cfg.rockface_min_slope_deg))
    ditch, ditch_om, ditch_w, ditch_fin, guard, wall, excluded = {}, {}, {}, {}, {}, {}, {}
    parapet, railing, blocks, rockface, lip_rise, lip_far, lip_need = {}, {}, {}, {}, {}, {}, {}
    guard_high = {}  # per sample the measured height of what stands at a bridge's edge, or None
    tree = on_tarmac = None
    if tarmac is not None and np.any(tarmac):  # faded in and out where the surface changes, as a ditch at its ends
        win_t = int(round(DITCH_TAPER / STEP)) | 1
        on_tarmac = uniform_filter1d(np.asarray(tarmac, dtype=float), win_t, mode="nearest").round(6)
        tree = cKDTree(cl[:, :2])
    for side, sg in SIDES.items():
        h = hws[side]
        edge = cl[:, :2] + left * (sg * h)[:, None]
        z_edge = cl[:, 2] + crossfall * sg * h
        p = edge[:, None, :] + (sg * left)[:, None, :] * OFFSETS[None, :, None]
        zs = dtm.sample(p[..., 0].ravel(), p[..., 1].ravel()).reshape(n, len(OFFSETS))
        rise = zs - z_edge[:, None]  # (n, offsets): terrain above the road edge
        lip_rise[side] = rise[:, int(np.argmin(np.abs(OFFSETS - VERGE)))].copy()
        lip_far[side] = rise[:, int(np.argmin(np.abs(OFFSETS - VERGE - GRADE_REACH)))].copy()
        valid = ~np.isnan(rise).any(axis=1)
        near = np.where(np.isnan(rise), np.inf, rise)[:, _band(*DROP_BAND)].min(axis=1)  # lowest with data
        rise = np.where(np.isnan(rise), 0.0, rise)
        drop_min = rise[:, _band(*DROP_BAND)].min(axis=1)

        ex = mouths[side]
        excluded[side] = ex
        pav = paved[side] > 0
        unknown = ex | ~valid
        stop = unknown | pav

        # above the sea: the ground well beyond the edge at sea level, the road high above it, falling beside it
        sea = falls = np.zeros(n, dtype=bool)
        if (cfg.guardrails or cfg.parapets) and cfg.guardrail_sea and not (placed("guardrail") and placed("parapet")):
            q = edge[:, None, :] + (sg * left)[:, None, :] * SEA_OFFSETS[None, :, None]
            zq = dtm.sample(q[..., 0].ravel(), q[..., 1].ravel()).reshape(n, len(SEA_OFFSETS))
            low = np.where(np.isnan(zq), np.inf, zq).min(axis=1) <= SEA_LEVEL
            sea = low & (near <= -SEA_MIN_DROP) & (z_edge >= SEA_ROAD_ABOVE) & ~np.isnan(zs[:, 0]) & ~ex & ~bridge
            falls = sea.copy()
            sea = clean(sea, STEP, *CLEAN["parapet"])
        drop = drop_min <= -cfg.guardrail_drop_m
        if cfg.guardrail_bend_radius_m > 0:  # the outside of a tight bend: a smaller fall is enough
            outside = sg * kappa <= -1.0 / cfg.guardrail_bend_radius_m
            drop |= outside & (drop_min <= -cfg.guardrail_bend_drop_m)
        drives = [d for r in (pavements or {}).get(side, ()) for d in r.drops]

        blk = blocks[side] = given(CONCRETE_BLOCK, side)  # by hand only: the rules keep off them
        par = np.zeros(n, dtype=bool)
        if placed("parapet"):
            par = given("parapet", side)
        elif cfg.parapets:  # (a guardrail as placed keeps its place: one or the other)
            par = _extend(sea, int(round(GUARD_END_EXTEND / STEP)), ex) & ~ex & ~bridge
            if placed("guardrail") or blk.any():
                par = clean(par & ~given("guardrail", side) & ~blk, STEP, *CLEAN["parapet"])
            par = _open(par, s, drives, drop | falls, bridge)
        measured = [(g, (s >= g.from_m) & (s <= g.to_m)) for g in (guards or {}).get(side, ())]
        if cfg.parapets and not placed("parapet"):
            held = blk | ex | (given("guardrail", side) if placed("guardrail") else False)
            held = held | (given("railing", side) if placed("railing") else False)
            for g, on in measured:
                if g.wall:
                    par = par | (on & ~held)
        parapet[side] = par

        rail = np.zeros(n, dtype=bool)
        if placed("railing"):
            rail = given("railing", side)
        elif cfg.railings:
            taken = par | blk | (given("guardrail", side) if placed("guardrail") else False)
            for st in structures:
                on = (s >= st["from_m"]) & (s <= st["to_m"])
                there = [g for g, k in measured if (k & on).any()]
                walked_on = (
                    on.any() and (np.maximum(paved[side], seen[side])[on] >= RAILING_PAVED).mean() >= RAILING_SHARE
                )
                if any(g.wall for g in there):
                    continue
                if walked_on or any(g.height_m >= RAILING_FROM for g in there):
                    rail |= on & ~taken & ~ex
        railing[side] = rail
        guard_high[side] = np.full(n, None, dtype=object)
        for g, on in measured:
            guard_high[side][on] = g.height_m

        bridge_guard = np.zeros(n, dtype=bool)
        for st in structures:
            on, held = (s >= st["from_m"]) & (s <= st["to_m"]), rail | par
            bridge_guard |= on & ~held
            for end, before in zip(np.flatnonzero(on)[[0, -1]] if on.any() else (), (True, False)):
                if not held[end]:  # an approach, but to a railing or a parapet
                    far = (st["from_m"] - s) if before else (s - st["to_m"])
                    bridge_guard |= (far > 0) & (far <= GUARD_BRIDGE_EXTEND)

        g = np.zeros(n, dtype=bool)
        if placed("guardrail"):
            g = given("guardrail", side)
        elif cfg.guardrails:
            g = clean(drop & ~unknown & ~bridge, STEP, *CLEAN["guardrail"])
            if not cfg.parapets:
                g |= sea
            g = _extend(g | bridge_guard, int(round(GUARD_END_EXTEND / STEP)), unknown) & ~ex
            g = clean(g & ~par & ~rail & ~blk, STEP, 0.0, CLEAN["guardrail"][1])
            g = _open(g, s, drives, drop | falls, bridge)
            beside = np.convolve(g, [1, 0, 1], "same") > 0
            g |= bridge & (rail | par) & beside  # up to a railing or a parapet, without a hole
        guard[side] = g

        d, om, dw = np.zeros(n), np.full(n, VERGE_MID), np.zeros(n)
        fin = np.full(n, None, dtype=object)
        depth_var, om_var = _wander(rng, s), _wander(rng, s)  # drawn for every side, so turning ditches off on one
        if cfg.ditches or placed("ditch"):  # side does not change the other's
            cut_rise = np.median(rise[:, _band(*CUT_BAND)], axis=1)
            want, fin = np.full(n, None, dtype=object), np.full(n, None, dtype=object)
            if placed("ditch"):
                k, want = given("ditch", side, "depth_m")
                fin = given("ditch", side, "finish")[1]
                k &= (
                    ~g & ~par & ~rail & ~blk & ~no_ditch & ~pav
                )  # the guardrail's (parapet's, blocks') level shoulder wins, and the start area's
            else:
                k = (
                    clean(
                        (cut_rise >= CUT_RISE) & ~stop & ~bridge & ~g & ~par & ~rail & ~blk & ~no_ditch,
                        STEP,
                        *CLEAN["ditch"],
                    )
                    & ~no_ditch
                    & ~blk
                )
            size = np.interp(cut_rise, *DITCH_SIZE_CUT) * np.interp(grade, *DITCH_SIZE_GRADE)
            size = uniform_filter1d(median_filter(size, size=win, mode="nearest"), win, mode="nearest")
            auto = cfg.ditch_depth_m * size * (1.0 + DEPTH_VARIATION * depth_var)
            own = np.array([np.nan if x is None else float(x) for x in want])
            d = np.where(k, np.where(np.isnan(own), auto, own), 0.0)
            reach = DITCH_OM * np.sqrt(np.maximum(d, 1e-6) / DITCH_REF_DEPTH) + OM_VARIATION * om_var
            om = np.where(k, np.clip(reach, *DITCH_OM_RANGE), VERGE_MID)
            dw = _taper(k, int(round(DITCH_TAPER / STEP)))
            fin = np.where(k, np.where(fin == None, cfg.ditch_finish, fin), None)  # noqa: E711 (object array)
        ditch[side], ditch_om[side], ditch_w[side], ditch_fin[side] = d, om, dw, fin
        if tree is not None:
            # along the ditches and the 3 samples past their ends that lip_slope and HeldGround even out over
            k, lip_need[side] = maximum_filter1d(d > 0, 7, mode="nearest"), np.full(n, np.nan)
            lip_need[side][k] = _lip_need(p[k], zs[k] - z_edge[k, None], h[k], tree)

        h, hr = np.zeros(n), np.zeros(n)
        if cfg.walls or cfg.rockfaces or placed("wall") or placed("rockface"):
            foot = rise[:, _at(WALL_FOOT)]
            up = rise[:, _at(WALL_FOOT + WALL_SLOPE_RUN)] - foot
            steep = (up / WALL_SLOPE_RUN >= min_slope) & (up >= WALL_MIN_RISE)
            none = np.zeros(n, dtype=bool)
            pw, pr_ = placed("wall"), placed("rockface")
            if pw and pr_:
                kw, kr = given("wall", side), given("rockface", side)
            else:  # a steep cut: a rockface where it is bare rock (or steeper still), a wall elsewhere
                gw = given("wall", side) if pw else none  # the one placed: kept, and the other kept off it
                gr = given("rockface", side) if pr_ else none
                k = clean(steep & ~stop & ~bridge & ~g & ~par & ~rail & ~blk & ~gw & ~gr, STEP, *CLEAN["wall"])
                kr = none
                if pr_:
                    kr = gr
                elif cfg.rockfaces:
                    rocky = up / WALL_SLOPE_RUN >= rock_slope
                    if rock_at is not None:
                        for o in ROCK_PROBE:
                            pr = edge + (sg * left) * (WALL_FOOT + o)
                            rocky |= np.asarray(rock_at(pr[:, 0], pr[:, 1]), dtype=bool)
                    kr = clean(k & rocky, STEP, *CLEAN["rockface"])
                if pw:
                    kw = gw
                else:
                    kw = clean(k & ~kr, STEP, 0.0, CLEAN["wall"][1]) if cfg.walls else none
            top = rise[:, _at(WALL_FOOT + WALL_BACK)] - foot + WALL_TOP_EXTRA
            hh = np.clip(top, *WALL_HEIGHT)
            for a, b in _runs(kw) + _runs(kr):  # one height trend per run: a running median over ~10 m
                seg = hh[a : b + 1].copy()
                hh[a : b + 1] = [np.median(seg[max(0, i - 2) : i + 3]) for i in range(len(seg))]
            kw, kr = kw & ~pav, kr & ~pav  # one placed before the pavement stood where it is now
            h, hr = np.where(kw, hh, 0.0), np.where(kr & ~kw, hh, 0.0)
        wall[side], rockface[side] = h, hr

    strip = {}  # the edge strip, wandering (its own random numbers: the others stay as they were)
    if cfg.edge_strip_m > 0:
        srng = np.random.default_rng(_seed(f"{seed} edge strip"))
        for side in SIDES:
            strip[side] = np.clip(cfg.edge_strip_m * (1.0 + STRIP_VARIATION * _wander(srng, s)), 0.05, STRIP_MAX)
    plan = Plan(
        s, ditch, ditch_om, ditch_w, guard, wall, excluded, ditch_finish=ditch_fin, parapet=parapet, blocks=blocks,
        railing=railing, bridge=bridge,
        rockface=rockface, concrete_hard=cfg.ditch_concrete_hard, edge_strip=strip, lip_rise=lip_rise,
        lip_far=lip_far, tarmac=on_tarmac, lip_need=lip_need,
        level={side: area & ~mouths[side] for side in SIDES}, pavement=pavement, paved=paved,
    )  # fmt: skip
    for side in SIDES:
        for kind, mask in (
            ("ditch", ditch[side] > 0),
            ("guardrail", guard[side]),
            ("parapet", parapet[side]),
            ("railing", railing[side]),
            ("wall", wall[side] > 0),
            ("rockface", rockface[side] > 0),
        ):
            own = {}  # what the placed ones say of themselves
            if kind in ("railing", "parapet"):
                keys = ("height_m", *(("style", "color") if kind == "railing" else ()))
                own = (
                    {key: given(kind, side, key)[1] for key in keys} if placed(kind) else {"height_m": guard_high[side]}
                )
            for a, b in _alike(mask, *own.values()):
                r = {"kind": kind, "side": side, "from_m": float(s[a]), "to_m": float(s[b])}
                if kind == "ditch":
                    r["finish"] = ditch_fin[side][a]
                r |= {key: v[a] for key, v in own.items() if v[a] is not None}
                plan.runs.append(r)
    for side, found in (pavements or {}).items():
        for r in found:
            size = {"height_m": round(r.height_m, 2), "width_m": round(r.width_m, 1), "surface": r.surface}
            plan.runs.append({"kind": "pavement", "side": side, "from_m": r.from_m, "to_m": r.to_m, **size})
            for d in r.drops:
                plan.runs.append({"kind": "dropped_kerb", "side": side, "from_m": d.low_from_m, "to_m": d.low_to_m})
    for r in runs or ():  # lines of the game's pieces: as placed (no rule places them)
        if r["kind"] in LINE_KINDS:
            a, b = sorted((r["from_m"], r["to_m"]))
            plan.runs.append({"kind": r["kind"], "side": r["side"], "from_m": float(a), "to_m": float(b)})
            if r.get("offset_m") is not None:
                plan.runs[-1]["offset_m"] = float(r["offset_m"])
            if r.get("color"):
                plan.runs[-1]["color"] = r["color"]
            if r.get("poles"):
                plan.runs[-1]["poles"] = r["poles"]
    plan.runs.sort(key=lambda r: (r["from_m"], r["side"], r["kind"]))
    return plan


# ---- objects (Stage IR) -------------------------------------------------------------------------------------------


def _merge(*parts) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pos, nrm, tri, off = [], [], [], 0
    for p, n, t in parts:
        pos.append(p)
        nrm.append(n)
        tri.append(t + off)
        off += len(p)
    return np.vstack(pos), np.vstack(nrm), np.vstack(tri)


# W-beam cross-section (y up, z across; the road at -z): bottom edge to top edge, 0.31 m tall, top 0.75 m
W_PROFILE = np.array([(0.44, -0.12), (0.50, -0.20), (0.565, -0.14), (0.625, -0.14), (0.69, -0.20), (0.75, -0.12)])
POST = (0.05, -0.40, 0.70)  # half width, bottom, top (m)


def guardrail_mesh(length: float = GUARD_SEG) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One guardrail piece in template space: x along the rail 0..length, y up from the ground, the road at -z.
    A W-beam (both faces) on a spacer and a post at each end."""
    faces = []
    for (y0, z0), (y1, z1) in zip(W_PROFILE, W_PROFILE[1:]):
        dy, dz = y1 - y0, z1 - z0
        n = np.array([0.0, dz, -dy]) / np.hypot(dy, dz)  # in (x, y, z): faces the road (-z) side
        if n[2] > 0:
            n = -n
        front = [(0, y0, z0), (length, y0, z0), (length, y1, z1), (0, y1, z1)]
        faces.append((tuple(n), front))
        faces.append((tuple(-n), front[::-1]))
    beam = quads(faces)
    w, yb, yt = POST
    parts = [beam]
    for x in (0.0, length):
        parts.append(box(x - w, x + w, yb, yt, -w, w))
        parts.append(box(x - w, x + w, 0.50, 0.69, -0.12, -w))  # spacer
    return _merge(*parts)


def _tube(a, b, r: float, sides: int = 8, r1: float | None = None, caps: bool = True):
    """A round bar from a to b (radius r at a, r1 at b), smooth normals; its ends closed unless caps is off."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    r1 = r if r1 is None else r1
    d = b - a
    d /= np.linalg.norm(d)
    u = np.cross(d, [0.0, 1.0, 0.0] if abs(d[1]) < 0.9 else [1.0, 0.0, 0.0])
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    ang = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.cos(ang)[:, None] * u + np.sin(ang)[:, None] * v  # (sides, 3) outward
    pos = np.vstack([a + r * ring, b + r1 * ring])
    nrm = np.vstack([ring, ring])
    k = np.arange(sides)
    k1 = (k + 1) % sides
    tri = np.vstack([np.c_[k, k1, k1 + sides], np.c_[k, k1 + sides, k + sides]])
    tri = (
        tri[:, [0, 2, 1]]
        if np.dot(np.cross(pos[tri[0, 1]] - pos[tri[0, 0]], pos[tri[0, 2]] - pos[tri[0, 0]]), nrm[0]) < 0
        else tri
    )
    parts = [(pos, nrm, tri)]
    if caps:
        for c, rr, n in ((a, r, -d), (b, r1, d)):
            cp = np.vstack([c, c + rr * ring])
            ct = np.c_[np.zeros(sides, int), k + 1, k1 + 1]
            if np.dot(np.cross(cp[ct[0, 1]] - cp[0], cp[ct[0, 2]] - cp[0]), n) < 0:
                ct = ct[:, [0, 2, 1]]
            parts.append((cp, np.tile(n, (sides + 1, 1)), ct))
    return _merge(*parts)


def _bent(points, r: float, sides: int = 6):
    """A tube along a polyline (its corners joined by short pieces)."""
    return _merge(*(_tube(p, q, r, sides) for p, q in zip(points, points[1:])))


def line_prop_mesh(kind: str, seg: float) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray], str]:
    """A line prop's stand-in for the previews (the builder draws the game's mesh): one piece in template space, x
    along the line 0..seg, y up from the ground, its own look in simple round bars, and its preview material."""
    bars = []
    if kind == "wire_fence":  # a round dark green post with a cap, the netting as a coarse grid of wires
        bars.append(_tube((0, -0.1, 0), (0, 1.67, 0), 0.025, 8))
        for y in np.arange(0.05, 1.66, 0.16):
            bars.append(box(0.0, seg, y - 0.006, y + 0.006, -0.006, 0.006))
        for x in np.arange(0.16, seg - 0.01, 0.16):
            bars.append(box(x - 0.006, x + 0.006, 0.05, 1.65, -0.006, 0.006))
        return _merge(*bars), "fence_wire"
    if kind == "wooden_fence":  # a round post leaning a little, two rough logs from it to the next, thinner at the end
        rng = np.random.default_rng(7)
        bars.append(_tube((0, -0.25, 0), (0.02, 1.2, 0.01), 0.075, 9, 0.065))
        for y, dy in ((0.5, -0.05), (1.0, -0.08)):
            z = -0.15
            pts = [(0.0, y, z)]
            for x in (seg / 3, 2 * seg / 3):  # a log is not straight
                pts.append((x, y + dy * x / seg + rng.uniform(-0.02, 0.02), z + rng.uniform(-0.02, 0.02)))
            pts.append((seg + 0.1, y + dy, z))
            for (p, q), (r0, r1) in zip(zip(pts, pts[1:]), ((0.07, 0.065), (0.065, 0.06), (0.06, 0.055))):
                bars.append(_tube(p, q, r0, 9, r1))
        return _merge(*bars), "fence_wood"
    if kind == "crowd_barrier_line":  # a tube frame with rounded top corners, uprights, two splayed feet, hooks
        x0, x1, top, low, rc = 0.05, seg - 0.05, 1.05, 0.15, 0.12
        arc = np.linspace(0, np.pi / 2, 4)
        left = [(x0 + rc - rc * np.cos(t), top - rc + rc * np.sin(t), 0.0) for t in arc]
        right = [(x1 - rc + rc * np.sin(t), top - rc + rc * np.cos(t), 0.0) for t in arc]
        frame = [(x0, 0.02, 0.0), *left, *right, (x1, 0.02, 0.0)]
        bars.append(_bent(frame, 0.02, 8))
        bars.append(_tube((x0, low, 0), (x1, low, 0), 0.016, 6, caps=False))
        n = int((x1 - x0) / 0.12)
        for x in np.linspace(x0, x1, n + 1)[1:-1]:
            bars.append(_tube((x, low, 0), (x, top, 0), 0.009, 5, caps=False))
        for x in (x0, x1):  # feet: a flat bar across, splayed
            bars.append(_bent([(x, 0.02, -0.3), (x, 0.06, 0.0), (x, 0.02, 0.3)], 0.015, 6))
        for y in (0.3, 0.8):  # the hooks that join it to the next
            bars.append(_bent([(x1, y, 0), (x1 + 0.06, y, 0), (x1 + 0.06, y - 0.05, 0)], 0.008, 5))
        return _merge(*bars), "barrier_metal"
    if kind == "barbed_net":  # square netting from 0.32 to 1.1 m, one barbed strand on top (its posts: post_mesh)
        for y in np.arange(0.32, 1.11, 0.13):
            bars.append(box(0.0, seg, y - 0.005, y + 0.005, -0.005, 0.005))
        for x in np.arange(0.0, seg - 0.01, 0.15):
            bars.append(box(x - 0.005, x + 0.005, 0.32, 1.1, -0.005, 0.005))
        bars.append(box(0.0, seg, 1.21, 1.22, -0.006, 0.006))
        for x in np.arange(0.1, seg, 0.12):  # its barbs
            bars.append(box(x - 0.02, x + 0.02, 1.2, 1.23, -0.02, 0.02))
        return _merge(*bars), "fence_wire"
    return box(0, seg, 0, 1.0, -0.05, 0.05), "guardrail_metal"


def post_mesh(height: float) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray], str]:
    """A line prop's post for the previews (the builder draws the game's): a squared wooden post, its base at 0."""
    h = POST_SIZE / 2 * 0.8
    return box(-h, h, 0.0, height, -h, h), "fence_wood"


def wall_mesh(length: float = WALL_SEG, thick: float = WALL_THICK) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One wall (or parapet) piece in template space: x along the wall 0..length, y 0..1 (scaled to the height), the
    face to the road at z = 0, the wall behind it (+z)."""
    return box(0.0, length, 0.0, 1.0, 0.0, thick)


def rock_mesh(name: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A boulder's stand-in for the previews (the builder draws the game's): its bounding box in template space."""
    r = ROCKS[name]
    return box(-r.ex / 2, r.ex / 2, r.z0, r.top, -r.ey / 2, r.ey / 2)


def templates() -> dict:
    """Object templates in the builder's format (docs/stage-ir.md "objects"): one static body, one box collider."""

    def tpl(name, dims, centre, shape_class, wall, game=None):
        dims = {"width": dims[0], "height": dims[1], "length": dims[2]}
        return template(
            name, "acr-map-generator roadside", [collider(name, "box", dims, centre, shape_class, wall)], game
        )

    def block(name):
        cb = concrete_blocks
        dims, centre = (cb.LENGTH, cb.HEIGHT + cb.FOOTING, cb.THICK), (0.0, (cb.HEIGHT - cb.FOOTING) / 2, 0.0)
        return {**tpl(name, dims, centre, "sConcrete", BLOCK_WALL), "acr_texture": cb.TEXTURE}

    return {
        # a concrete block: a box as large, footing and all; drawn with its own picture (the builder's acr_texture)
        **{BLOCK_TEMPLATE + str(i): block(BLOCK_TEMPLATE + str(i)) for i in range(len(concrete_blocks.VARIANTS))},
        # collider: the whole rail height from the ground, thick enough not to tunnel through
        GUARD_TEMPLATE: tpl(
            GUARD_TEMPLATE, (GUARD_SEG, 0.8, 0.32), (GUARD_SEG / 2, 0.35, -0.11), "sArmco", GUARD_WALL, GUARD_GAME
        ),
        WALL_TEMPLATE: tpl(
            WALL_TEMPLATE, (WALL_SEG, 1.0, WALL_THICK), (WALL_SEG / 2, 0.5, WALL_THICK / 2), "sConcrete", WALL_WALL
        ),
        PARAPET_TEMPLATE: tpl(
            PARAPET_TEMPLATE,
            (PARAPET_SEG, 1.0, PARAPET_THICK),
            (PARAPET_SEG / 2, 0.5, PARAPET_THICK / 2),
            "sStone",
            WALL_WALL,
        ),
        **{
            RAILING_TEMPLATE + k: {
                **tpl(
                    RAILING_TEMPLATE + k,
                    (railings.SEG, 1.0, railings.THICK),
                    (railings.SEG / 2, 0.5, 0.0),
                    "sArmco",
                    GUARD_WALL,
                ),
                **railings.dress(k),
            }
            for k in railings.templates()
        },
        # a piece of the game's at a bridge's edge, 1 m high as ours: a box over it
        **{
            RAILING_TEMPLATE + k: tpl(
                RAILING_TEMPLATE + k,
                (m.seg, 1.0, max(railings.depth(k), railings.THICK)),
                (m.seg / 2, 0.5, 0.0),
                *(
                    ("sConcrete", BLOCK_WALL)
                    if "wall" in m.styles or "wall_bars" in m.styles
                    else ("sArmco", GUARD_WALL)
                ),
                railings.game_piece(k),
            )
            for k, m in game_assets.BRIDGE_GUARDS.items()
        },
        # a line of the game's pieces: its mesh moved to run from 0 to seg, a box over the whole piece
        **{
            LINE_TEMPLATE + k: tpl(
                LINE_TEMPLATE + k,
                (lp.seg, lp.height, lp.thick),
                (lp.seg / 2, lp.height / 2, 0.0),
                lp.shape_class,
                lp.wall,
                game_mesh(lp.mesh, position=(lp.shift, 0.0, 0.0)),
            )
            for k, lp in LINE_PROPS.items()
        },
        # a line prop's post: the game's mesh, its base at the origin, a square box over it
        **{
            LINE_TEMPLATE + k + POST_TEMPLATE: tpl(
                LINE_TEMPLATE + k + POST_TEMPLATE,
                (POST_SIZE, lp.post_height, POST_SIZE),
                (0.0, lp.post_height / 2, 0.0),
                "sLogWood",
                "PM_WallWoodTreeTrunks",
                game_mesh(lp.post),
            )
            for k, lp in LINE_PROPS.items()
            if lp.post
        },
        # a boulder: the game's mesh, its plan centred on the origin; a box a little inside its bounds
        **{
            ROCK_TEMPLATE + n: tpl(
                ROCK_TEMPLATE + n,
                (ex * ROCK_COLLIDER, (top - z0) * ROCK_COLLIDER, ey * ROCK_COLLIDER),
                (0.0, (z0 + top) / 2, 0.0),
                "sStoneRough",
                WALL_WALL,
                game_mesh(path, position=(-cx, 0.0, -cy)),
            )
            for n, (path, ex, ey, z0, top, cx, cy, _tris) in ROCKS.items()
        },
    }


def wall_top(foot_rel: np.ndarray, height: np.ndarray, step: float) -> np.ndarray:
    """A wall's top along its run, in m above the road's edge: one even line (the planned top, foot + height, smoothed
    over WALL_TOP_SMOOTH m) that never comes lower than WALL_TOP_MIN above the road nor WALL_SHOW above the ground at
    the face. foot_rel: the ground at the face above the road's edge; height: the planned height above the foot
    (Plan.wall_height); step: m between the samples."""
    w = max(3, int(round(WALL_TOP_SMOOTH / step)) | 1)
    want = uniform_filter1d(median_filter(foot_rel + height, size=w, mode="nearest"), w, mode="nearest")
    need = np.maximum(foot_rel + WALL_SHOW, WALL_TOP_MIN)
    # a running mean of a running max over the same window is smooth and never below the values themselves
    floor = uniform_filter1d(maximum_filter1d(need, w, mode="nearest"), w, mode="nearest")
    return np.maximum(want, floor)


def _running_median(v: np.ndarray, n: int) -> np.ndarray:
    h = n // 2
    return np.array([np.median(v[max(0, i - h) : i + h + 1]) for i in range(len(v))])


def pieces(xy: np.ndarray, seg: float) -> list[tuple[int, int]]:
    """Split a line (points FINE m apart) into straight pieces (index pairs) at most seg m long, each short enough
    that the line strays at most MAX_SAG m from it: shorter pieces in tight bends, so a guardrail on the outside of
    a hairpin does not cut its chords into the road."""
    out, i, n = [], 0, len(xy)
    while i < n - 1:
        best = i + 1
        for j in range(i + 2, n):
            c = xy[j] - xy[i]
            length = float(np.hypot(*c))
            if length > seg + 1e-6:
                break
            mid = xy[i + 1 : j] - xy[i]
            sag = np.abs(mid[:, 0] * c[1] - mid[:, 1] * c[0]) / max(length, 1e-9)
            if sag.max() > MAX_SAG:
                break
            best = j
        out.append((i, best))
        i = best
    return out


def feet_height(height, en: np.ndarray, across: np.ndarray, half: float) -> np.ndarray:
    """The height a piece stands at, at points en (E, N): height(points) there, down to the lower of its feet `half` m to
    either side along `across` (unit plan directions), so none hangs in the air, at most FEET_DROP m."""
    mid, a, b = np.split(height(np.vstack([en, en + across * half, en - across * half])), 3)
    return np.clip(np.minimum(a, b), mid - FEET_DROP, mid)


def post_transform(at: np.ndarray, before: np.ndarray, after: np.ndarray) -> dict:
    """Transform of an upright post at `at` (IR frame), its x turned along the line from `before` to `after` (E, N)."""
    d = after - before
    yaw = float(np.arctan2(-d[1], d[0]))  # IR x east, z south: the plan direction (E, N) is (x, -z)
    x = np.array([np.cos(yaw), 0.0, np.sin(yaw)])
    rot = np.column_stack([x, [0.0, 1.0, 0.0], np.cross(x, [0.0, 1.0, 0.0])])
    return {
        "position": np.round(at, 3).tolist(),
        "rotation": np.round(quat(rot), 6).tolist(),
        "scale": None,
        "matrix": None,
    }


def piece_transform(a: np.ndarray, b: np.ndarray, away: np.ndarray, template_len: float, height: float = 1.0) -> dict:
    """Transform of one piece from a to b (IR frame: x east, y up, z south), template x along the piece, y up, +z
    away from the road (the plan direction `away`); scaled to the piece's length (and height)."""
    x = b - a
    length = float(np.linalg.norm(x))
    x = x / length
    up = np.array([0.0, 1.0, 0.0])
    y = up - x * (up @ x)
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    if z @ away < 0:  # +z = cross(x, up) points right of the piece: run it the other way (e.g. on the left side)
        return piece_transform(b, a, away, template_len, height)
    rot = np.column_stack([x, y, z])
    scale = [round(length / template_len, 5), round(height, 4), 1.0]
    return {
        "position": np.round(a, 3).tolist(),
        "rotation": np.round(quat(rot), 6).tolist(),
        "scale": None if scale == [1.0, 1.0, 1.0] else scale,
        "matrix": None,
    }


def _blocks(line: np.ndarray, rng) -> list[tuple[float, np.ndarray, np.ndarray, bool, int]]:
    """Concrete blocks along a run: (m along the line, where its middle stands, its direction along (E, N, unit), whether that is turned
    round, its variant) each. line:
    (n, 2) the middle line they stand on, FINE apart. The blocks keep their length and are spread evenly from end to end,
    their gaps about GAP (measured on this line: in a hairpin it is much shorter than the road's own); each a little out
    of place, half of them turned round, so the variants show their other side too."""
    from .concrete_blocks import GAP, LENGTH, pick

    d = arc_length(line)
    n = max(1, int((d[-1] + GAP) / (LENGTH + GAP) + 0.5))
    if n > 1 and (d[-1] - LENGTH) / (n - 1) < LENGTH + 0.6 * GAP:  # not squeezed: one fewer
        n -= 1
    mid = np.linspace(LENGTH / 2, d[-1] - LENGTH / 2, n) if n > 1 else np.array([d[-1] / 2])

    def on(u):
        return np.array([np.interp(u, d, line[:, 0]), np.interp(u, d, line[:, 1])])

    out = []
    for u, v in zip(mid, pick(rng, n)):
        u = float(np.clip(u + rng.uniform(-1, 1) * BLOCK_JITTER[0], 0.0, d[-1]))
        x = on(min(u + LENGTH / 2, d[-1])) - on(max(u - LENGTH / 2, 0.0))
        turned = bool(rng.random() < 0.5)
        yaw = np.radians(rng.uniform(-1, 1) * BLOCK_JITTER[2]) + np.pi * turned
        c, w = np.cos(yaw), np.sin(yaw)
        x = np.array([c * x[0] - w * x[1], w * x[0] + c * x[1]]) / np.linalg.norm(x)
        out.append((u, on(u), x, turned, int(v)))
    return out


def _boulders(a: float, b: float, rng, height) -> list[tuple[float, str, float, float, float]]:
    """Boulders side by side along a rockface run from a to b (m along the road): (m along it, ROCKS name, yaw from
    the road's direction (rad), scale, half its depth across the road). Each about as high as height(m) (m above the
    foot) once ROCK_SINK of it is in the ground, within ROCK_SCALE and ROCK_MAX_PLAN; the next ROCK_STEP of its
    length along."""
    names = list(ROCKS)
    out, t = [], a
    while t <= b:
        name = names[int(rng.integers(len(names)))]
        r = ROCKS[name]
        ex, ey, z0, top = r.ex, r.ey, r.z0, r.top
        yaw = float(rng.uniform(0.0, 2.0 * np.pi))
        want = float(height(t)) / ((1.0 - ROCK_SINK) * (top - z0)) * float(rng.uniform(0.85, 1.15))
        sc = min(float(np.clip(want, *ROCK_SCALE)), ROCK_MAX_PLAN / max(ex, ey))
        cs, sn = abs(np.cos(yaw)), abs(np.sin(yaw))
        half_l, half_d = sc * (ex * cs + ey * sn) / 2, sc * (ex * sn + ey * cs) / 2
        if not out:
            t = min(a + half_l * ROCK_STEP, (a + b) / 2)
        out.append((t, name, yaw, sc, half_d))
        t += 2 * half_l * ROCK_STEP
    return out


def _parts(r: dict, bridge: bool = False) -> list[dict]:
    """A run as the pieces it is built of: the game's nearest piece (`game`, railings.pick) for a railing, or a parapet
    on a bridge; the railings of two parts, each a run of its own."""
    if r["kind"] == "parapet" and bridge:
        return [{**r, "game": railings.pick("wall", r.get("height_m") or PARAPET_HEIGHT)}]
    if r["kind"] != "railing":
        return [r]
    style, high = r.get("style") or "bars", r.get("height_m") or railings.HEIGHT
    r = {**r, "game": railings.pick(style, high, r.get("color"))}
    if style == "guarded":
        return [r, {**r, "kind": "guardrail", "game": None}]
    if style != "wall_bars" or r["game"]:
        return [r]
    wall = min(railings.LOW_WALL, high / 2)
    return [{**r, "height_m": high - wall, "lift": wall}, {**r, "kind": "parapet", "height_m": wall, "under": True}]


def build_objects(
    plan: Plan,
    dtm,
    cl: np.ndarray,  # (n, 3) E, N, deck height (the plan's samples)
    hw,  # (left, right) half widths per sample, as plan_roadside's
    crossfall: np.ndarray,
    origin: tuple[float, float],  # IR origin (easting, northing)
    s0: float,
    s1: float,
    ground=None,  # the ground as the terrain mesh has it (terrain_mesh.HeldGround), or None: dtm
    built=None,  # the collision mesh (mesh_ground.MeshGround), which the LINE_PROPS stand on, or None: ground
) -> tuple[dict | None, dict, list[dict]]:
    """The IR `objects` block for the exported part s0..s1 (None when nothing is placed there): guardrails, walls and
    parapets in pieces, rockfaces as boulders. The render prototypes
    (template -> (positions, normals, triangles, material[, UVs])) and the runs as lines (E, N) for a preview file. Each
    stands on `ground` (a ditch's lip held down there), its size from the terrain model (dtm); fences and barriers on
    `built`, the ground as it was made (the start's level ground, the verge)."""
    ground = dtm if ground is None else ground
    s = plan.s
    left = left_normals(cl)
    hws = _half_widths(hw)
    ox, oy = origin
    instances, lines = [], []
    used: set[str] = set()

    def at(t, arr):
        return np.interp(t, s, arr)

    def point(t: np.ndarray, sg: float, o) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Plan points o m beyond the edge, the edge height there, and the outward plan direction."""
        lx, ly = at(t, left[:, 0]), at(t, left[:, 1])
        nl = np.hypot(lx, ly)
        lx, ly = lx / nl, ly / nl
        h = at(t, hws["left" if sg > 0 else "right"])
        e = at(t, cl[:, 0]) + sg * lx * (h + o)
        n = at(t, cl[:, 1]) + sg * ly * (h + o)
        z_edge = at(t, cl[:, 2]) + at(t, crossfall) * sg * h
        return np.column_stack([e, n]), z_edge, np.column_stack([sg * lx, sg * ly])

    def sample(g, en: np.ndarray, z_edge: np.ndarray) -> np.ndarray:
        z = g.sample(en[:, 0], en[:, 1])
        return np.where(np.isnan(z), z_edge, z)

    def on_built(en: np.ndarray, t: np.ndarray, sg: float, off: np.ndarray) -> np.ndarray:
        rim, edge, _ = point(t, sg, np.minimum(off, VERGE - bridge_gap.RIM))
        z = sample(ground, en, edge)
        if built is None:
            return z
        on = bridge_gap.stand_height(built, en, z, off, VERGE, rim, edge)
        return np.where(np.isnan(on), z, on)

    def drop(u: float, sg: float) -> float:
        """m the ground at a wall's foot is held down at u (a ditch's lip in front of a rockface)."""
        en, z_edge, _ = point(np.array([u]), sg, WALL_FOOT)
        return float((sample(dtm, en, z_edge) - sample(ground, en, z_edge))[0])

    def ir(en: np.ndarray, z: np.ndarray) -> np.ndarray:
        return np.column_stack([en[:, 0] - ox, z, oy - en[:, 1]])

    def shoulder_dz(t, sg, o):
        """m above the road's edge of what a barrier stands on o m beyond it: the level shoulder, or a pavement."""
        if plan.pavement is None:
            return np.full(len(t), SHOULDER_DZ)
        prof = plan.pavement[0 if sg > 0 else 1]
        return np.where(prof.at(t)[2] > o, prof.height(t, o), SHOULDER_DZ)

    def back(t, sg, thick: float) -> np.ndarray | None:
        """m beyond the road's edge, at each t, of the middle of what stands at the back of a pavement there, on the deck
        where it is on a bridge; None without a pavement."""
        wide = np.zeros(len(t)) if plan.pavement is None else plan.pavement[0 if sg > 0 else 1].at(t)[2]
        paved, on = wide >= RAILING_PAVED, on_bridge(t)
        if paved.mean() < RAILING_SHARE and not (paved & on).any():
            return None
        # the deck goes as far as its pavement, and to VERGE without one; the level ground only to VERGE
        edge = np.where(paved, np.where(on, wide, np.minimum(wide, VERGE)), VERGE)
        for way in (1, -1):  # from a narrow part to a wide one aslant, over the deck
            edge = (np.minimum.accumulate((edge - way * t)[::way]) + way * t[::way])[::way]
        return edge - AT_BACK - thick / 2

    def on_bridge(t) -> np.ndarray:
        return np.zeros(len(t), bool) if plan.bridge is None else np.interp(t, s, plan.bridge.astype(float)) > 0.5

    def meets(side: str, m: float) -> bool:
        ends = (
            q[k]
            for q in plan.runs
            if q["side"] == side and q["kind"] in ("railing", "parapet")
            for k in ("from_m", "to_m")
        )
        return bool(on_bridge(np.array([m]))[0]) and any(abs(x - m) < 0.1 for x in ends)

    pieces_of = [
        part
        for r in plan.runs
        for part in _parts(r, bool(on_bridge(np.linspace(r["from_m"], r["to_m"], 50)).mean() > 0.5))
    ]
    for r in pieces_of:
        if r["kind"] in ("ditch", *EXACT_KINDS):  # in the terrain's own mesh
            continue
        a, b = max(r["from_m"], s0), min(r["to_m"], s1)
        if b - a < 1.0:
            continue
        sg = SIDES[r["side"]]
        if r["kind"] == "rockface":  # boulders side by side along the cut's foot
            rng = np.random.default_rng(_seed(f"rockface {r['side']} {r['from_m']:.0f}"))
            height = plan.rockface[r["side"]]
            run_line = []
            # as high above a held-down lip as above the cut's foot, plus the cut between the two
            tall = lambda u, h=height, sg=sg: at(u, h) + drop(u, sg)  # noqa: E731
            for i, (t, name, yaw, sc, half_d) in enumerate(_boulders(a, b, rng, tall)):
                en, z_edge, away = point(np.array([t]), sg, WALL_FOOT)
                foot = float(sample(ground, en, z_edge)[0])
                c = en[0] + away[0] * half_d  # its front at the foot
                z0, top = ROCKS[name].z0, ROCKS[name].top
                y = foot - ROCK_SINK * (top - z0) * sc - z0 * sc
                tx, ty = at(t + 0.5, cl[:, 0]) - at(t - 0.5, cl[:, 0]), at(t + 0.5, cl[:, 1]) - at(t - 0.5, cl[:, 1])
                tpl = ROCK_TEMPLATE + name
                used.add(tpl)
                instances.append(
                    {
                        "id": f"rockface_{r['side']}_{int(a)}_{i}",
                        "template": tpl,
                        "kind": "basic",
                        "tag": None,
                        "transform": {
                            "position": [round(float(c[0] - ox), 3), round(y, 3), round(float(oy - c[1]), 3)],
                            "rotation": yaw_quat(float(np.arctan2(ty, tx)) + yaw),
                            "scale": [round(sc, 3)] * 3,
                            "matrix": None,
                        },
                    }
                )
                run_line.append(en[0].tolist())
            lines.append({**r, "from_m": a, "to_m": b, "line": run_line})
            continue
        if r["kind"] in (TAPE_LINE, BARBED_WIRE, SAFETY_NET):
            en = tape_points(cl, hw, s, r["side"], a, b, r.get("offset_m"))
            if len(en) > 1:
                lines.append({**r, "from_m": a, "to_m": b, "line": en.tolist()})
            continue
        if r["kind"] == CONCRETE_BLOCK:
            rng = np.random.default_rng(_seed(f"{CONCRETE_BLOCK} {r['side']} {r['from_m']:.0f}"))
            half = concrete_blocks.LENGTH / 2
            t = np.linspace(a, b, max(2, int(np.ceil((b - a) / FINE)) + 1))
            en, _, away = point(t, sg, PARAPET_FOOT + concrete_blocks.THICK / 2)
            # they stand on the level shoulder, by its height just behind their faces (it may fall away further back)
            foot = PARAPET_FOOT + 0.1
            shoulder, _, _ = point(t, sg, foot)
            z, d = on_built(shoulder, t, sg, np.full(len(t), foot)), arc_length(en)
            for i, (u, c, x, turned, v) in enumerate(_blocks(en, rng)):
                c = c + away[np.argmin(np.abs(d - u))] * rng.uniform(0.0, BLOCK_JITTER[1])
                za, zb = np.interp([max(u - half, 0.0), min(u + half, d[-1])], d, z)  # along the grade
                if turned:
                    za, zb = zb, za
                p = ir(np.array([c - x * half, c + x * half]), np.array([za, zb]))
                ax = (p[1] - p[0]) / np.linalg.norm(p[1] - p[0])
                up = np.array([0.0, 1.0, 0.0]) - ax * ax[1]
                up /= np.linalg.norm(up)
                tpl = BLOCK_TEMPLATE + str(v)
                used.add(tpl)
                instances.append(
                    {
                        "id": f"{CONCRETE_BLOCK}_{r['side']}_{int(a)}_{i}",
                        "template": tpl,
                        "kind": "basic",
                        "tag": None,
                        "transform": {
                            "position": np.round(p.mean(axis=0), 3).tolist(),
                            "rotation": np.round(quat(np.column_stack([ax, up, np.cross(ax, up)])), 6).tolist(),
                            "scale": None,
                            "matrix": None,
                        },
                    }
                )
            lines.append({**r, "from_m": a, "to_m": b, "line": en.tolist()})
            continue
        if r["kind"] in LINE_PROPS:  # the game's pieces end to end, each standing on the ground under its ends
            lp = LINE_PROPS[r["kind"]]
            tpl = LINE_TEMPLATE + r["kind"]
            used.add(tpl)
            t = np.linspace(a, b, max(2, int(np.ceil((b - a) / FINE)) + 1))
            o = r.get("offset_m", lp.offset)
            en, _, away = point(t, sg, o)
            t3 = np.tile(t, 3)  # as feet_height asks: the middle, then each foot
            off = np.repeat([o, o + lp.feet, o - lp.feet], len(t))
            z = feet_height(lambda q, t3=t3, sg=sg, off=off: on_built(q, t3, sg, off), en, away, lp.feet)
            p = ir(en, z - lp.sink)
            away3 = np.column_stack([away[:, 0], np.zeros(len(away)), -away[:, 1]])
            cut = pieces(en, lp.seg)
            for i, (ia, ib) in enumerate(cut):
                instances.append(
                    {
                        "id": f"{r['kind']}_{r['side']}_{int(a)}_{i}",
                        "template": tpl,
                        "kind": "basic",
                        "tag": None,
                        "transform": piece_transform(p[ia], p[ib], away3[ia : ib + 1].mean(axis=0), lp.seg),
                    }
                )
            if lp.post:  # a post where each two pieces meet and at both ends, upright, turned along the line
                used.add(tpl + POST_TEMPLATE)
                ends = [cut[0][0], *(ib for _, ib in cut)]
                for i, k in enumerate(ends):
                    instances.append(
                        {
                            "id": f"{r['kind']}_{r['side']}_{int(a)}_post_{i}",
                            "template": tpl + POST_TEMPLATE,
                            "kind": "basic",
                            "tag": None,
                            "transform": post_transform(p[k], en[max(k - 1, 0)], en[min(k + 1, len(en) - 1)]),
                        }
                    )
            lines.append({**r, "from_m": a, "to_m": b, "line": en.tolist()})
            continue
        guard = r["kind"] == "guardrail"
        game = r.get("game")
        railing = r["kind"] == "railing" or game is not None
        tall = r.get("height_m") or (railings.HEIGHT if r["kind"] == "railing" else PARAPET_HEIGHT)
        seg, tpl, sink = {
            "guardrail": (GUARD_SEG, GUARD_TEMPLATE, 0.0),
            "wall": (WALL_SEG, WALL_TEMPLATE, WALL_SINK),
            "parapet": (PARAPET_SEG, PARAPET_TEMPLATE, PARAPET_SINK),
            "railing": (railings.SEG, RAILING_TEMPLATE + railings.template(r.get("style"), r.get("color")), 0.0),
        }[r["kind"]]
        deep = 0.0
        if game is not None:
            m = game_assets.BRIDGE_GUARDS[game]
            seg, tpl, sink, deep = m.seg, RAILING_TEMPLATE + game, 0.0, railings.depth(game)
        used.add(tpl)
        # its sloped ends, but where it meets a railing or a parapet; pieces break where they begin
        ramps = [min(GUARD_RAMP, (b - a) / 3) if guard and not meets(r["side"], m) else 0.0 for m in (a, b)]
        cuts = sorted({a, a + ramps[0], b - ramps[1], b})
        run_line, i = [], 0
        for u0, u1 in zip(cuts, cuts[1:]):
            t = np.linspace(u0, u1, max(2, int(np.ceil((u1 - u0) / FINE)) + 1))
            longest = seg
            if game is not None:  # cut where whole pieces end, each stretched a little rather than one cut short
                t = np.linspace(u0, u1, 4 * max(1, round((u1 - u0) / seg)) + 1)
                longest = 4 * (t[1] - t[0]) * GAME_SPARE
            if guard:
                en, z_edge, away = point(t, sg, GUARD_OFFSET)
                down = zip(ramps, (a + ramps[0] - t, t - (b - ramps[1])))
                sink = sum(np.clip(into / ramp, 0, 1) for ramp, into in down if ramp)
                z = z_edge + shoulder_dz(t, sg, GUARD_OFFSET) - GUARD_RAMP_DROP * sink
            elif r["kind"] == "wall":
                en, z_edge, away = point(t, sg, WALL_FOOT)
                foot = _running_median(sample(dtm, en, z_edge), WALL_FOOT_SMOOTH)
                z = z_edge + wall_top(foot - z_edge, at(t, plan.wall_height[r["side"]]), FINE)  # the even top
                # reaching down to the ground in front, a ditch's lip held down there
                foot = np.minimum(foot, _running_median(sample(ground, en, z_edge), WALL_FOOT_SMOOTH))
            elif railing:
                lift = r.get("lift", 0.0)  # it stands on a wall: over its middle
                o = back(t, sg, PARAPET_THICK if lift else deep)
                if o is None:
                    behind = on_bridge(t).mean() > 0.5 or r.get("style") == "guarded"
                    o = VERGE - AT_BACK - deep / 2 if behind else GUARD_OFFSET
                    o = PARAPET_FOOT + PARAPET_THICK / 2 if lift else o
                en, z_edge, away = point(t, sg, o)
                z = z_edge + shoulder_dz(t, sg, o) + lift
            else:  # parapet: its top following the road, down to the lowest ground under and just behind it
                o = back(t, sg, PARAPET_THICK) if on_bridge(t).mean() > 0.5 or r.get("under") else None
                face = PARAPET_FOOT if o is None else o - PARAPET_THICK / 2
                en, z_edge, away = point(t, sg, face)
                stands = shoulder_dz(t, sg, face)
                z = z_edge + tall + stands - SHOULDER_DZ
                foot = z_edge + stands
                for o in (face + PARAPET_THICK, VERGE):
                    q = point(t, sg, o)[0]
                    zq = ground.sample(q[:, 0], q[:, 1])
                    foot = np.minimum(foot, np.where(np.isnan(zq) | on_bridge(t), foot, zq))
                foot = np.maximum(foot, z - PARAPET_TALL + sink)
            p = ir(en, z)
            away3 = np.column_stack([away[:, 0], np.zeros(len(away)), -away[:, 1]])  # plan (E, N) -> IR (x, -, z)
            for ia, ib in pieces(en, longest):
                if guard or railing:
                    tf = piece_transform(p[ia], p[ib], away3[ia : ib + 1].mean(axis=0), seg, tall if railing else 1.0)
                else:  # hung from the top line, reaching `sink` below the ground at its face
                    x = (p[ib] - p[ia]) / np.linalg.norm(p[ib] - p[ia])
                    up = np.array([0.0, 1.0, 0.0]) - x * x[1]
                    up /= np.linalg.norm(up)
                    high = round(float(((z - foot + sink)[ia : ib + 1]).max() / up[1]), 3)
                    tf = piece_transform(
                        p[ia] - high * up, p[ib] - high * up, away3[ia : ib + 1].mean(axis=0), seg, high
                    )
                instances.append(
                    {
                        "id": f"{r['kind']}_{r['side']}_{int(a)}_{i}",
                        "template": tpl,
                        "kind": "basic",
                        "tag": None,
                        "transform": tf,
                    }
                )
                i += 1
            run_line += en.tolist() if not run_line else en[1:].tolist()
        lines.append({**r, "from_m": a, "to_m": b, "line": run_line})

    meshes = {}
    if GUARD_TEMPLATE in used:
        meshes[GUARD_TEMPLATE] = (*guardrail_mesh(), "guardrail_metal")
    if WALL_TEMPLATE in used:
        meshes[WALL_TEMPLATE] = (*wall_mesh(), "retaining_wall_stone")
    if PARAPET_TEMPLATE in used:
        meshes[PARAPET_TEMPLATE] = (*wall_mesh(PARAPET_SEG, PARAPET_THICK), "parapet_stone")
    for k in railings.templates():
        if RAILING_TEMPLATE + k in used:
            shape, colour = k.split("_")
            mesh = _merge(*(box(*b, bottom=True) for b in railings.boxes(shape)))
            meshes[RAILING_TEMPLATE + k] = (*mesh, f"railing_{colour}", railings.uv(shape, colour, *mesh[:2]))
    for k in game_assets.BRIDGE_GUARDS:  # previews only: the builder draws the game's
        if RAILING_TEMPLATE + k in used:
            mesh, mat = railings.stand_in(k)
            meshes[RAILING_TEMPLATE + k] = (*_merge(*(box(*b, bottom=True) for b in mesh)), mat)
    for i, mat in enumerate(concrete_blocks.MATERIALS):
        if BLOCK_TEMPLATE + str(i) in used:
            pos, nrm, tri, uv = concrete_blocks.block_mesh(i)
            meshes[BLOCK_TEMPLATE + str(i)] = (pos, nrm, tri, mat, uv)
    for k, lp in LINE_PROPS.items():  # previews only: the builder draws the game's
        if LINE_TEMPLATE + k in used:
            mesh, mat = line_prop_mesh(k, lp.seg)
            meshes[LINE_TEMPLATE + k] = (*mesh, mat)
        if LINE_TEMPLATE + k + POST_TEMPLATE in used:
            mesh, mat = post_mesh(lp.post_height)
            meshes[LINE_TEMPLATE + k + POST_TEMPLATE] = (*mesh, mat)
    for n in ROCKS:
        if ROCK_TEMPLATE + n in used:  # previews only: the builder draws the game's
            meshes[ROCK_TEMPLATE + n] = (*rock_mesh(n), "rockface_rock")
    if not instances:
        return None, {}, lines
    unique_ids(instances)  # two runs of a kind on a side starting in the same metre name their pieces alike
    tpls = {k: v for k, v in templates().items() if k in used}
    obj = {
        "sources": {"producer": "acr-map-generator roadside (procedural: rules on the terrain model, not surveyed)"},
        "corridor_m": None,
        "instances_total": len(instances),
        "instances_in_corridor": len(instances),
        "render": {
            "file": "render/objects.glb",
            "materials": None,
            "prototypes": len(meshes),
            "triangles": int(sum(len(m[2]) for m in meshes.values())),
        },
        "templates": tpls,
        "instances": instances,
        "runs": [
            {k: (round(v - s0, 1) if k in ("from_m", "to_m") else v) for k, v in r.items() if k != "line"}
            for r in lines
        ],
    }
    return obj, meshes, lines


def write_preview(path: Path, crs: str, plan: Plan, lines: list[dict], cl: np.ndarray, hw) -> None:
    """GeoJSON of what was placed (working CRS): guardrail / wall lines and ditch lines at their bottom, for a GIS
    or the app."""
    feats = [
        {
            "type": "Feature",
            "properties": {k: v for k, v in r.items() if k != "line"},
            "geometry": {"type": "LineString", "coordinates": np.round(r["line"], 2).tolist()},
        }
        for r in lines
    ]
    left = left_normals(cl)
    hws = _half_widths(hw)
    for r in plan.runs:
        if r["kind"] != "ditch":
            continue
        k = (plan.s >= r["from_m"]) & (plan.s <= r["to_m"])
        sg = SIDES[r["side"]]
        xy = cl[k, :2] + left[k] * (sg * (hws[r["side"]][k] + VERGE_MID))[:, None]
        if len(xy) > 1:
            feats.append(
                {
                    "type": "Feature",
                    "properties": {**r, "depth_m": round(float(plan.ditch_depth[r["side"]][k].mean()), 2)},
                    "geometry": {"type": "LineString", "coordinates": np.round(xy, 2).tolist()},
                }
            )
    path.write_text(
        json.dumps(
            {"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": crs}}, "features": feats}
        ),
        encoding="utf-8",
    )


# ---- placed runs: generated once by the rules, edited in the app (core.stage.RoadsideRun) --------------------------


def _metres(stage, cl: np.ndarray, s: np.ndarray) -> list[tuple[float, float, float]]:
    """Per stage-file run: (from_m, to_m) along cl and the further end's distance from it."""
    from pyproj import Transformer

    runs = stage.config.roadside.runs or []
    if not runs:
        return []
    t = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    ends = np.array([p for r in runs for p in (r.start, r.end)], dtype=float)
    x, y = t.transform(ends[:, 0], ends[:, 1])
    m, _, d = along(cl, s, np.column_stack([x, y]))
    own = np.repeat([r.kind in EXACT_KINDS for r in runs], 2)
    exact = m
    # each end on its nearest sample: an end written with 7 decimals comes back a little off the sample it was placed
    # at, and one just short of it would leave that sample out of the run
    j = np.clip(np.searchsorted(s, m), 1, len(s) - 1)
    m = np.where(own, exact, np.where(m - s[j - 1] < s[j] - m, s[j - 1], s[j]))
    return [
        (float(min(m[2 * i], m[2 * i + 1])), float(max(m[2 * i], m[2 * i + 1])), float(max(d[2 * i], d[2 * i + 1])))
        for i in range(len(runs))
    ]


def runs_in_metres(stage, cl: np.ndarray, s: np.ndarray) -> tuple[list[dict], list[str]]:
    """The stage file's placed runs as {kind, side, from_m, to_m, depth_m, finish, offset_m, color, poles} along cl, and a note for each one left out (an end
    further than MAX_OFF_M from the road: the line moved a lot since they were placed)."""
    from ..core.placement import MAX_OFF_M

    out, skipped = [], []
    for r, (a, b, far) in zip(stage.config.roadside.runs or [], _metres(stage, cl, s)):
        if far > MAX_OFF_M:
            skipped.append(f"{r.kind} on the {r.side} ({far:.0f} m from the road)")
        else:
            out.append(
                {"kind": r.kind, "side": r.side, "from_m": a, "to_m": b, "depth_m": r.depth_m, "finish": r.finish,
                 "offset_m": r.offset_m, "color": r.color, "poles": r.poles, "height_m": r.height_m, "width_m": r.width_m,
                 "surface": r.surface, "style": r.style}
            )  # fmt: skip
    return out, skipped


def _lonlat(stage, cl: np.ndarray, s: np.ndarray, m: np.ndarray) -> np.ndarray:
    from pyproj import Transformer

    inv = Transformer.from_crs(stage.area.crs, "EPSG:4326", always_xy=True)
    lon, lat = inv.transform(np.interp(m, s, cl[:, 0]), np.interp(m, s, cl[:, 1]))
    return np.column_stack([lon, lat])


def tape_points(
    cl: np.ndarray, hw, s: np.ndarray, side: str, a: float, b: float, offset: float | None, step: float = TAPE_STEP
) -> np.ndarray:
    """Where a tape_line (or barbed_wire, safety_net) from a to b (m along cl) has its poles (n, 2: E, N): `offset` m beyond the
    road's edge on its side (hw: the half widths, as plan_roadside's), `step` m along the road apart at most. Inside a
    tight bend the line would turn back on itself: the points nearer to the road than that are left out."""
    off = TAPE_OFFSET if offset is None else float(offset)
    hws = _half_widths(hw)
    t = np.linspace(a, b, max(2, int(np.ceil((b - a) / step)) + 1))
    left = left_normals(cl)
    n = np.column_stack([np.interp(t, s, left[:, 0]), np.interp(t, s, left[:, 1])])
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    out = np.interp(t, s, hws[side]) + off
    p = np.column_stack([np.interp(t, s, cl[:, 0]), np.interp(t, s, cl[:, 1])])
    p += ((1.0 if side == "left" else -1.0) * out)[:, None] * n
    m, lat, d = along(cl, s, p)
    half = np.where(lat >= 0, np.interp(m, s, hws["left"]), np.interp(m, s, hws["right"]))
    return p[d - half > off - 0.3]


def tape_lines(stage, cl: np.ndarray, hw, s: np.ndarray, s0: float, s1: float) -> list[dict]:
    """The stage's tape_line runs on the part s0..s1 of the road, as the rally day's tapes, its barbed_wire runs, as the
    game's barbed wire on their poles, and its safety_net runs, as the game's safety netting on its stakes
    (rally_objects.build; run: the index among them)."""
    out = []
    for i, r in enumerate(runs_in_metres(stage, cl, s)[0] if stage.config.roadside.runs else []):
        a, b = max(r["from_m"], s0), min(r["to_m"], s1)
        if r["kind"] == TAPE_LINE and b > a:
            line = tape_points(cl, hw, s, r["side"], a, b, r["offset_m"])
            if len(line) > 1:
                out.append({"kind": "tape", "line": line, "color": r["color"]})
        elif r["kind"] == BARBED_WIRE and b > a:
            poles = r["poles"] or "branch"
            line = tape_points(cl, hw, s, r["side"], a, b, r["offset_m"], BARBED_GAP[poles])
            if len(line) > 1:
                out.append({"kind": BARBED_WIRE, "line": line, "poles": poles, "run": i})
        elif r["kind"] == SAFETY_NET and b > a:
            line = tape_points(cl, hw, s, r["side"], a, b, r["offset_m"], NET_GAP)
            if len(line) > 1:
                out.append({"kind": SAFETY_NET, "line": line, "run": i})
    return out


def stage_pavements(stage, cl: np.ndarray, s: np.ndarray, hw) -> tuple[dict, tuple]:
    """(the pavements the stage's build has per side, the road's edges with them); none while its [roadside] is off or
    has the kind off and none placed."""
    from ..process.pavements import load_pavements, stretches

    cfg = stage.config.roadside
    none = {name: [] for name in SIDES}
    if not cfg.built or (cfg.runs is None and not cfg.pavements):
        return none, hw
    placed = None if cfg.runs is None else runs_in_metres(stage, cl, s)[0]
    sides = stretches(load_pavements(stage.area), placed)
    return sides, _kerbed(stage, sides, s, hw)


def _kerbed(stage, sides: dict, s: np.ndarray, hw) -> tuple:
    """The road's edges at the pavements' kerbs, those drawn by hand as they are."""
    from ..core import manifest
    from ..core.files import read_feature
    from ..process.centreline import edges
    from ..process.pavements import kerbed_edges

    if not any(sides.values()):
        return hw
    feat = read_feature(manifest.layer_path(stage.area, "centreline"))
    raw = edges(feat["properties"], len(s), 3.0)
    by_hand = tuple(~np.isclose(a, b) for a, b in zip(hw, raw)) if "left_m" in feat["properties"] else None
    return kerbed_edges(sides, s, hw, by_hand)


def placeable(stage, kinds) -> set[str]:
    """Of the run kinds asked for, those that can be placed now: the pavements only once they are measured. ValueError
    where nothing is left, saying why."""
    from ..process.pavements import load_pavements

    kinds = set(kinds)
    if not kinds & set(EXACT_KINDS) or load_pavements(stage.area) is not None:
        return kinds
    if left := kinds - set(EXACT_KINDS):
        return left
    if not measurable(stage):
        raise ValueError(f"{stage.name}: no point cloud here to find pavements in: add them by hand")
    raise ValueError(f"{stage.name}: pavements not measured yet: Fetch the stage first (Route)")


def measurable(stage) -> bool:
    """Whether a point cloud is served here to find pavements in."""
    from ..core import registry

    try:
        registry.select("pointcloud", stage.area)
    except LookupError:
        return False
    return True


def generate_runs(stage, kinds=None) -> list[dict]:
    """The runs the rules place for the stage now, as stage-file runs {kind, side, start: [lon, lat], end: [lon,
    lat]}: the ends on the centre line. Without `kinds`: the kinds turned on in its [roadside]. With `kinds` (run
    kinds: ditch, guardrail, parapet, wall, rockface): those, whatever is ticked, and only those returned; the other
    kinds as placed in the stage file (none placed: none), so a ditch keeps clear of the guardrails on the map."""
    from ..core.raster import load_terrain
    from ..core.stage import ROADSIDE_KIND_TOGGLE, ROADSIDE_TOGGLES
    from ..process.junctions import side_road_lines

    rs = stage.config.roadside
    if kinds is None:
        cfg = rs.model_copy(update={"runs": None})
        # the kinds as the app shows them: none while [roadside] is missing or off (its kinds' own defaults are on)
        if not cfg.enabled or not any(getattr(cfg, k) for k in ROADSIDE_TOGGLES):
            raise ValueError(f"{stage.name}: no roadside kind is turned on: tick the kinds to place first (Terrain)")
    else:
        kinds = set(kinds)
        if not kinds or not kinds <= ROADSIDE_KIND_TOGGLE.keys():
            raise ValueError(f"{stage.name}: roadside kinds to place: some of {', '.join(ROADSIDE_KIND_TOGGLE)}")
        kinds = placeable(stage, kinds)
        asked = {ROADSIDE_KIND_TOGGLE[k] for k in kinds}
        cfg = rs.model_copy(
            update={"runs": None, "enabled": True} | {t: t in asked for t in ROADSIDE_KIND_TOGGLE.values()}
        )
    from ..process.centreline import centreline_inputs

    c = centreline_inputs(stage)
    if c is None:
        raise ValueError(f"{stage.name}: no centre line yet: Fetch the stage first (Route)")
    from ..process.pavements import load_guards, load_pavements, stretches
    from ..process.scenery import rock_at
    from .stage_ir import start_line

    others = pavements = None
    if kinds is not None:
        others = [r for r in runs_in_metres(stage, c["cl"], c["s"])[0] if r["kind"] not in kinds]
    if cfg.pavements or others:
        pavements = stretches(load_pavements(stage.area), others, kinds)
        c["hw"] = _kerbed(stage, pavements, c["s"], c["hw"])
    plan = plan_roadside(
        load_terrain(stage.area),
        c["cl"],
        c["hw"],
        c["cf"],
        cfg,
        c["structures"],
        side_road_lines(stage),
        stage.name,
        runs=others,
        rock_at=rock_at(stage),
        rule_kinds=kinds,
        start_m=start_line(stage),
        pavements=pavements,
        walked=load_pavements(stage.area),
        guards=load_guards(stage.area),
    )
    if kinds is not None:
        plan.runs = [r for r in plan.runs if r["kind"] in kinds]
    if not plan.runs:
        return []
    ends = _lonlat(stage, c["cl"], c["s"], np.array([m for r in plan.runs for m in (r["from_m"], r["to_m"])]))
    return [
        {"kind": r["kind"], "side": r["side"], "start": ends[2 * i].tolist(), "end": ends[2 * i + 1].tolist()}
        | ({"height_m": r["height_m"]} if r["kind"] in ("railing", "parapet") and "height_m" in r else {})
        for i, r in enumerate(plan.runs)
    ]


def roadside_view(stage) -> dict:
    """The stage's roadside for the app's map: the built centre line (lat, lon, m, left_m / right_m to each side's
    edge), and the placed runs
    along it (their index in the stage file, from_m / to_m, length) or None while the build would place them by the
    rules (not generated yet)."""
    from ..process.centreline import centreline_inputs

    c = centreline_inputs(stage)
    rs = stage.config.roadside
    out: dict = {
        "built": c is not None,
        "kinds": {
            "ditch": rs.ditches,
            "guardrail": rs.guardrails,
            "parapet": rs.parapets,
            "railing": rs.railings,
            "wall": rs.walls,
            "rockface": rs.rockfaces,
            "pavement": rs.pavements,
            "dropped_kerb": rs.pavements,
        },
        "offsets": {
            "ditch": VERGE_MID,
            "guardrail": GUARD_OFFSET,
            "parapet": PARAPET_FOOT,
            "railing": VERGE - AT_BACK,
            "wall": WALL_FOOT,
            "rockface": WALL_FOOT,
            "pavement": 0.0,
            "dropped_kerb": 0.0,
            **{k: lp.offset for k, lp in LINE_PROPS.items()},
            TAPE_LINE: TAPE_OFFSET,
            BARBED_WIRE: TAPE_OFFSET,
            SAFETY_NET: TAPE_OFFSET,
            CONCRETE_BLOCK: PARAPET_FOOT,
        },
        "ditch": {
            "depth_m": rs.ditch_depth_m,
            "finish": rs.ditch_finish,
        },  # a ditch's depth (about) and lining unless set
        "runs": None,
    }
    if c is None:
        return out
    c["hw"] = stage_pavements(stage, c["cl"], c["s"], c["hw"])[1]
    ll = _lonlat(stage, c["cl"], c["s"], c["s"])
    out["line"] = {
        "lat": np.round(ll[:, 1], 7).tolist(),
        "lon": np.round(ll[:, 0], 7).tolist(),
        "m": np.round(c["s"], 1).tolist(),
        "left_m": np.round(c["hw"][0], 2).tolist(),  # to each side's edge
        "right_m": np.round(c["hw"][1], 2).tolist(),
    }
    out["bridges"] = [[round(b["from_m"], 1), round(b["to_m"], 1)] for b in c["structures"]]
    if rs.runs is not None:
        from ..core.placement import MAX_OFF_M
        from ..process.pavements import load_pavements, placed

        found = load_pavements(stage.area) or {}
        told = lambda r, a, b: (  # noqa: E731
            {"surface_found": placed({"from_m": a, "to_m": b}, found.get(r.side, [])).surface}
            if r.kind == "pavement"
            else {}
        )
        out["runs"] = [  # the stage file's order: an edit names a run by its index
            {"i": i, **r.model_dump(), "from_m": round(a, 1), "to_m": round(b, 1), "off_road": far > MAX_OFF_M}
            | told(r, a, b)
            for i, (r, (a, b, far)) in enumerate(zip(rs.runs, _metres(stage, c["cl"], c["s"])))
        ]
    return out
