"""Pacenotes from the road geometry, in the Stage IR `pacenotes.tokens` format.

The builder (acr-extrastages, `stage-build --pacenote-map`) maps each token to an ACR pacenote row. It places the
corner's row and length from the built road itself, so a token only needs its kind, direction, severity and the
point where a co-driver would read it (`gate_distance`, on the IR's gate-distance scale).

Method:
- **Smoothing**: the LiDAR centreline is smoothed with a Gaussian of SMOOTH_M first. Its ±0.2 m lateral jitter otherwise
  shows up as extra "corners" (SS8 section: 155 corners raw, 97 at 8 m, 84 at 12 m, where short S-bends start to merge).
  The calibration below was made on a smooth driving spline, so this brings the input closer to it.
- **Corners**: on a 2 m resampling of the centreline, runs whose radius over a ±5 m window is below MAX_RADIUS, with
  the same turn direction, merged across gaps under 10 m, and kept when they turn at least MIN_TURN. Direction comes
  from the heading change in plan (counter-clockwise from above = left).
- **Calibration**: against the stock calls of the four Assetto Corsa Rally tarmac stages (Bollène, Sisteron, Munster,
  Saverne), both directions: 966 graded corners and 58 hairpins on each stage's driving spline, with the same
  smoothing and window as here (`scripts/pacenote_calibration.py`).
- **Severity**: score = sqrt(turn in degrees) / minimum radius in m, cut at SCORE_CUTS (fitted on the stock call
  spans: 58 % exact, 95 % within one step; leave-one-stage-out 53 % / 95 %). Hairpin: turn ≥ 125° and radius < 20 m (HAIRPINS_1);
  the smoothing widens hairpins to 10–15 m, so a tighter radius test misses them. No automatic "square": stock tables
  have 2 in 1000 corners and a radius/angle rule only produced false ones.
- **End to end** (this detector and severity on the stock splines, against the calls): 84 % of the called corners
  found at 96 % precision; grade 46 % exact, 89 % within one step, bias −0.25 step (a detected run can span two
  called corners and takes the tighter radius); 56 of 58 hairpins. The previous rule (radius 140 m, 20°, cuts from one
  stage, hairpin < 8 m): 67 % found, 32 % / 75 %, bias −0.62, 3 of 58 hairpins. Missed corners are mostly 5s and 6s
  turning under 12°. SS8: about 11 corners/km (Monte Carlo stock stages: 11-13/km).
- **Calls**: corners less than LINK m apart form one call (the builder says "into" / "and"), with at most MAX_LINKED
  corners and none starting more than CALL_REACH m past the read point: the builder walks a call's corners along the
  road, so long chains drift onto the wrong bends. A straight of 40 m or
  more after a call is added as a distance subcall. All subcalls of a call share the read point, LEAD m before its
  first corner. A finish token is read 50 m before the finish line.
- **Hairpin kinds, as candidates** (the same stock tables, 58 hairpin rows): an open hairpin is wider (min radius
  13-18 m, median 15) than a hairpin (9-15, median 10), an acute one tighter (7-8, 3 rows only). A hairpin found with
  a radius of OPEN_HP_RADIUS m or more is offered as an open hairpin: 10 of 11 open hairpins come out right, but so do
  8 of 41 plain ones, so it is a suggestion on the call, not its grade. Acute ones are not offered: 3 rows are too few,
  and the La Fauge lines measure most hairpins under 7.5 m (4 of 5 on SS1 would have been "acute").
- **The gentle bends** (`gentle`): 70 % of the stock 6s, and nearly all kinks and flats, turn less than MIN_TURN. With
  GENTLE_RADIUS and GENTLE_TURN instead, on the stock splines: 98 % of the calls found (6s 90 % from 22 %, flats 69 %
  from 19 %, kinks 95 % from 42 %) at 93 % precision. **Kinks**: gentle bends one way and the other, close together, are
  one call; of 19 such places on the stock stages 10 are called so, 4 have a call for each bend. **Flat**: the gentlest
  bends (score under FLAT_SCORE). The stock calls name the same bends 6 or flat (there 10 and 4), so this one is a
  choice of words, not a measure.
- **Crests and jumps**: where the road falls away under the car. The measure is how much of its weight the car would
  lose: v² · dg / (CREST_M · g), with dg the grade lost over CREST_M m either side and v a speed estimated from the
  bends and the surface (`_speed`). On the stock stages with heights (8 directions, 97 km, 52 crest, jump and bump
  calls) it tells the called crests from the others better than the shape alone (area under the curve 0.79 against
  0.62); the game calls few of them, and not only by this, so the cuts are set to find the plain ones. A crest in a
  corner is words after it ("right 4, over crest"), one on a straight a call of its own. Words chosen by hand win.
- **The rules on tarmac and gravel since RULES 2**, from the four tarmac and four gravel stock tracks, both ways (about
  1,700 corners, `gentle` on, this detector's own spans; a track is always judged with the values the other seven give).
  Snow is as it was: only two stock tracks have it, and they grade the same bend lower.
  - *Grades*: SCORE_CUTS, 67 % exact and 98 % within one step (SCORE_CUTS_1: 64 %). The same bend of the stock
    stages has the same grade both ways in 66 %, so there is little more to gain.
  - *Hairpins* (HAIRPINS): a wide bend that turns a lot is a 1 for the game, not a hairpin. Of its 74 hairpins 69 are
    found, and 9 other corners are called so (HAIRPINS_1: 71 and 23, 8 of them the game's 1s).
  - *Crests*: the grade lost over CREST_LONG_M either side, not CREST_M: a crest a co-driver calls is longer than 30 m.
    Of the crests found so, about 7 in 10 are called on the stock stages, and 4 in 10 of the called ones are found
    (CREST_CUTS: 4 of 168). They are "over crest", in a corner or not, as nearly all of the stock ones are; what
    CREST_CUTS finds stays, and its jumps are still jumps.
  - *Joining words*: "into" a corner tighter than the one before it, "and" to one as fast or faster (_joined): right for
    85 % of the game's into / and, where the distance between them (into_max_m) is for 49 %. Corners JOIN_M apart or
    more have their distance said, 40 m at least. All kinds of joint together: 70 % as in the game, 40 % before. A
    corner that begins a call only because the last one was full gets its word too, as 6 in 10 of the game's do.
  - *Two corners the same way* (split_corners): where the road opens between them they were one call. With SPLIT_VALLEY
    and SPLIT_TURN, 155 of the game's 186 pairs with less than 40 m between are two (108 before); of the corners parted
    6 in 10 are two in the game.
  - *On gravel, on asphalt* (new_surfaces()): where the stage's surface changes, in the corner there or alone on a
    straight, as the game's one stage with both says it (6 times).
  - *Long*: a corner that keeps at least half its tightest curvature for LONG_M; 7 in 10 of them are long or very long
    on the stock stages, where those are 18 % of the corners.
  - *Tightens and opens* (corner_change()): the corner's second half turns CHANGE_SAID degrees more or less than its
    first, without its easy way in and out (under CHANGE_CORE of its tightest curvature; with them "opens" is
    right 4 times in 10). Of 1,648 corners it says 28 "tightens", 93 % right (some kind of "tightens"), and 28 "opens",
    79 %: few of the game's (7 % and 18 %), which says them of much smaller differences too. From CHANGE_MAYBE they
    are only offered, and so is "tightens" by tightens(): where the corner's tightest point and its curvature's middle
    lie along it, its length, radius and turn, weighed by a logistic fit. About 7 in 10 of those offered are called so.
    The grade said with them is the first part's (first_part()), as in the game's "left 4, tighten 2": of 29 corners
    said to tighten 14 have the game's grade so, 6 with the whole corner's. "Opens" is the same either way (20 of 29).
    By CHANGE_GRADES or more the end is said too ("left 4, tighten 2"): the game's in 6 of the 7 where it says one. A
    corner that opens so much is two (opens_to()): the game has no word for it and says most of them "opens".
  - *Don't cut, as a suggestion* (`close`): something solid within 0.3 m of the road's edge on the inside of a hairpin or a
    1 to 4 (export/close_objects.py). A warning for the driver, not the game's habit: on its own stages, with something solid
    within 0.6 m there, "don't cut" is said in 18 % of the corners (8 % of all), and trees make no difference.
  Calls changed by hand under earlier rules keep those (core/stage.py PacenotesConfig.rules).
"""

from __future__ import annotations

import math
from itertools import groupby

import numpy as np

from ..core.pacenote_words import RULES

STEP_M = 2.0  # resampling
SMOOTH_M = 8.0  # Gaussian sigma (m along the road) applied to the centreline before measuring curvature
WINDOW_M = 5.0  # curvature window (± m)
MAX_RADIUS = 200.0  # corners: radius below this (140 m left no room for 5s and 6s)
MIN_TURN = 12.0  # degrees: the stock tables call bends down to ~10°; smaller turns are mostly residue
MERGE_GAP = 10.0  # m between same-direction runs to merge
# a corner is two (rules 2) where its curvature falls between two peaks under this part of the lesser one, each turning
SPLIT_VALLEY = 0.5
SPLIT_TURN = 8.0  # degrees or more
GENTLE_RADIUS = 400.0  # m: MAX_RADIUS and MIN_TURN with the gentle bends
GENTLE_TURN = 5.0  # degrees
FLAT_SCORE = 0.010  # a gentle bend scoring less (severity()) is "flat"
KINK_TURN = 13.0  # degrees: kinks are bends turning no more than this, no tighter than KINK_RADIUS,
KINK_RADIUS = 90.0  # m
KINK_GAP = 20.0  # m: ... one way and the other, less than this apart
SCORE_CUTS = [(0.546, "1"), (0.233, "2"), (0.100, "3"), (0.046, "4"), (0.019, "5")]  # else "6"
SCORE_CUTS_1 = [(0.716, "1"), (0.208, "2"), (0.091, "3"), (0.036, "4"), (0.017, "5")]  # rules 0 and 1, and snow
LONG_M = 90.0  # m at half its tightest curvature or more: the corner is "long"
# a hairpin turns so many degrees or more with a radius (m, on the smoothed line) under this: either pair is enough
HAIRPINS = ((130.0, 17.5), (120.0, 12.0))
HAIRPINS_1 = ((125.0, 20.0),)  # rules 0 and 1, and snow
OPEN_HP_RADIUS = 13.0  # m: a hairpin this wide or wider may be an open hairpin (a suggestion)
CUT_GRADES = frozenset({"1", "2", "3", "4", "hairpin"})  # the corners a car cuts: "don't cut" is offered in these
LEAD = 90.0  # m: read point before a call's first corner
LINK = 40.0  # m: corners closer than this form one call (rules 0 and 1, snow, and beside words alone)
JOIN_M = 22.0  # m: ... on tarmac and gravel (rules 2); from here the distance is said
# the distances the game's co-driver says (m), as the builder has them (config/pacenote-map.toml, straight_values_m)
SAID_M = (40, 50, 60, 70, 80, 90, 100, 130, 150, 170, 200, 250, 300, 350, 400)
LONG_STRAIGHT = 500.0  # m: from here the builder says a long straight, not its metres
MAX_LINKED = 4  # corners per call at most
CALL_REACH = 150.0  # m: a call ends before a corner that starts further than this past its read point
FINISH_LEAD = 50.0  # m
EDIT_SNAP = 15.0  # m: a hand edit applies to the corner whose span is within this of its point (along the road)
ADDED_HALF = 10.0  # m: an added call's corner spans this either side of its point
WORDS_HALF = 4.0  # m: an added call of words alone (no corner) spans this either side of its point
CREST_M = 15.0  # m either side of a crest: the grade lost over it
CREST_SMOOTH_M = 3.0  # Gaussian sigma (m along the road) applied to the heights
CREST_MIN_DROP = 0.015  # grade lost (rise / run): less is not a crest, at any speed
CREST_APART = 40.0  # m: the strongest crest within this either side is the one called
CREST_IN_CORNER = 10.0  # m: a crest this near a corner's span goes with the corner
CREST_HAND_M = 60.0  # m: no automatic crest (or new surface) this near one called by hand
SURFACE_MIN = 20.0  # m: a shorter stretch of another surface is not called
# the share of the car's weight lost at the crest -> the words: in a corner, alone
CREST_CUTS = [(0.65, "OverJump", "Jump"), (0.55, "JumpMaybe", "JumpMaybe"), (0.40, "OverCrest", "Crest")]
# corner_change(): the second half of a corner turns so many degrees more ("tightens") or less ("opens") than its first
CHANGE_CORE = 0.3  # of its tightest curvature: the corner without its easy way in and out
CHANGE_SAID = 15.0  # degrees: said
CHANGE_MAYBE = 10.0  # degrees: a suggestion
CHANGE_GRADES = 2  # grades or more between its two parts: "tightens" says to which, and one that opens is two corners
# tightens(): the weights of the tightest point's and the curvature's middle place along the corner (0-1), and of the
# logarithms of its length (m), tightest radius (m) and turn (degrees); then the constant
TIGHTENS = (3.73, 0.98, 0.81, 0.67, 1.53, -15.70)
CREST_LONG_M = 35.0  # m either side of a crest, on tarmac and gravel (rules 2)
OVER_CREST = 0.11  # the share of the weight lost over CREST_LONG_M: from here "over crest"
JUMP_CUT = CREST_CUTS[1][0]  # over CREST_M: from here one of the jumps
GRIP = {"Tarmac": 0.95, "Gravel": 0.7, "Snow": 0.5}  # the speed estimate's grip, by the surface's category
TOP_SPEED = 45.0  # m/s
ACCEL, BRAKE = 4.0, 7.0  # m/s²


def _smooth(a: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing along axis 0 (sigma in samples), edge-padded so the ends stay put."""
    if sigma <= 0:
        return a
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(a, [(r, r), (0, 0)], mode="edge")
    return np.column_stack([np.convolve(pad[:, j], k, mode="valid") for j in range(a.shape[1])])


def severity(turn_deg: float, min_radius: float, earlier: bool = False) -> str:
    """A corner's grade. earlier: by the limits of rules 0 and 1, which snow keeps."""
    turn = abs(turn_deg)
    if any(turn >= least and min_radius < radius for least, radius in (HAIRPINS_1 if earlier else HAIRPINS)):
        return "hairpin"
    score = math.sqrt(turn) / max(min_radius, 1.0)
    return next((v for cut, v in (SCORE_CUTS_1 if earlier else SCORE_CUTS) if score >= cut), "6")


def hairpin_kind(turn_deg: float, min_radius: float, earlier: bool = False) -> str | None:
    """For a hairpin: "open_hairpin" when its radius says it may be one (a suggestion), else None."""
    if severity(turn_deg, min_radius, earlier) == "hairpin" and min_radius >= OPEN_HP_RADIUS:
        return "open_hairpin"
    return None


def _core(bend: np.ndarray) -> np.ndarray:
    """A corner's curvature without its easy way in and out."""
    tight = np.flatnonzero(bend >= CHANGE_CORE * bend.max())
    return bend[tight[0] : tight[-1] + 1]


def first_part(bend: np.ndarray, turn_deg: float, change: str) -> tuple[float, float]:
    """The turn (degrees) and radius (m) that grade a corner said to change ("4 tightens"): the number is for how it
    begins, the word for the rest. Its first half as if it went on so, by its usual radius when it tightens (its
    tightest is already the change) and by its tightest when it opens."""
    core = _core(bend)
    first = core[: max(len(core) // 2, 1)]
    turn = min(2 * math.degrees(float(first.sum()) * STEP_M), abs(turn_deg))
    return turn, 1 / float(np.median(first) if change.startswith("tighten") else first.max())


def opens_to(bend: np.ndarray, turn_deg: float, min_radius: float) -> tuple[int, str, str] | None:
    """Where a corner that opens by CHANGE_GRADES or more is two, and the grade of each: its own, then what it opens to.
    The place parts its curvature in the two that are most even."""
    grade = severity(turn_deg, min_radius)
    if len(bend) < 4 or not turn_deg or not grade.isdigit() or turns_later(bend) > -CHANGE_SAID:
        return None
    after = severity(*first_part(bend[::-1], turn_deg, "tightens"))  # its last part, as the first of the way back
    if int(after) - int(grade) < CHANGE_GRADES:
        return None
    turned = np.degrees(np.cumsum(bend) * STEP_M)
    at = np.flatnonzero((turned >= SPLIT_TURN) & (turned[-1] - turned >= SPLIT_TURN))
    at = at[at > int(bend.argmax())]
    if not len(at):
        return None
    return int(min(at, key=lambda m: bend[:m].var() * m + bend[m:].var() * (len(bend) - m))), grade, after


def turns_later(bend: np.ndarray) -> float:
    """How many degrees more a corner turns in its second half than in its first (less than 0: fewer), by its curvature
    (1/m) every STEP_M. Without its easy way in and out (under CHANGE_CORE of its tightest), which hide the difference."""
    core = _core(bend)
    half = max(len(core) // 2, 1)
    return math.degrees(float(core[-half:].sum() - core[:half].sum()) * STEP_M)


def corner_change(bend: np.ndarray, turn_deg: float, min_radius: float) -> tuple[str | None, bool]:
    """How a corner changes, "tightens" or "opens" (None: neither), and whether to say it (else only a suggestion).
    bend: its curvature (1/m) every STEP_M."""
    if len(bend) < 4 or not turn_deg:
        return None, False
    later = turns_later(bend)
    if abs(later) >= CHANGE_MAYBE:
        return "tightens" if later > 0 else "opens", abs(later) >= CHANGE_SAID
    return ("tightens" if tightens(bend, turn_deg, min_radius) else None), False


def tightens(bend: np.ndarray, turn_deg: float, min_radius: float) -> bool:
    """Whether a corner's shape says it may tighten, for corner_change()."""
    along = np.linspace(0.0, 1.0, len(bend))
    peak, middle = along[int(bend.argmax())], float((along * bend).sum() / bend.sum())
    logs = [math.log(x) for x in ((len(bend) - 1) * STEP_M, max(min_radius, 1.0), abs(turn_deg))]
    return sum(w * x for w, x in zip(TIGHTENS, [peak, middle, *logs, 1.0], strict=True)) > 0


# the grades from the tightest, for _joined()
RANKS = {"acute_hairpin": 0, "hairpin": 0, "open_hairpin": 0, "square": 1, **{g: int(g) for g in "123456"}}
RANKS |= {"kinks": 6, "kinks_starting": 6, "kink": 7, "flat": 7}


def _joined(before: str, grade: str) -> str | None:
    """How a corner follows the one just before it, by their grades: "into" a tighter one, else "and". None for the
    special ones: how near they are decides (link_words)."""
    if before not in RANKS or grade not in RANKS:
        return None
    return "into" if RANKS[grade] < RANKS[before] else "and"


def _bends(plan: np.ndarray, s: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The road's heading (rad), curvature (1/m, + = left) and radius (m) at each point."""
    head = np.unwrap(np.arctan2(np.gradient(plan[:, 1]), np.gradient(plan[:, 0])))
    a = np.clip(np.searchsorted(s, s - WINDOW_M), 0, len(s) - 1)
    b = np.clip(np.searchsorted(s, s + WINDOW_M), 0, len(s) - 1)
    span = s[b] - s[a]
    k = np.where(span > 1, (head[b] - head[a]) / np.maximum(span, 1e-9), 0.0)
    return head, k, np.where(np.abs(k) > 1e-6, 1 / np.maximum(np.abs(k), 1e-9), 1e9)


def road_grip(runs: list[dict], s: np.ndarray) -> np.ndarray:
    """The grip at each distance for the speed estimate, from the stage's surface runs (Stage.surface_runs)."""
    from ..core.surfaces import SURFACES

    out = np.full(len(s), GRIP["Tarmac"])
    for r in runs:
        out[s >= r["from_m"]] = GRIP[SURFACES[r["surface"]].category]
    return out


def _speed(radius: np.ndarray, grip: np.ndarray, i0: int) -> np.ndarray:
    """A rally car's speed (m/s) at each point, roughly: what the bends and the grip allow, from standing at i0."""
    v2 = np.minimum(TOP_SPEED**2, grip * 9.81 * np.minimum(radius, 1e5))
    v2[i0] = 0.0
    steps = STEP_M * np.arange(len(v2) - i0)
    gained, lost = 2 * ACCEL * steps, 2 * BRAKE * steps  # v² from i0 on, and back from the end
    ahead = np.minimum.accumulate(v2[i0:] - gained) + gained
    v2[i0:] = (np.minimum.accumulate(ahead[::-1] - lost) + lost)[::-1]
    return np.sqrt(np.maximum(v2, 0.0))


def find_crests(
    plan: np.ndarray, s: np.ndarray, z: np.ndarray, grip: np.ndarray, i0: int, i1: int, rules: int = RULES
) -> list[tuple[int, float, str, str]]:
    """The crests the car feels between i0 and i1, points every STEP_M as in find_corners: [(i, share of the car's
    weight lost there over CREST_M, the word in a corner, the word alone)]."""
    z = _smooth(np.asarray(z, dtype=float)[:, None], CREST_SMOOTH_M / STEP_M)[:, 0]
    v2 = _speed(_bends(plan, s)[2], grip, i0) ** 2
    n = int(round(CREST_APART / STEP_M))

    def tops(span: float, cut: float) -> tuple[np.ndarray, list[int]]:
        drop = (2 * z - np.interp(s - span, s, z) - np.interp(s + span, s, z)) / span
        lost = v2 * drop / span / 9.81
        h = int(math.ceil(span / STEP_M))
        return lost, [
            i
            for i in range(max(i0, h), min(i1, len(s) - 1 - h) + 1)
            if lost[i] >= cut and drop[i] >= CREST_MIN_DROP and lost[i] == lost[max(i - n, 0) : i + n + 1].max()
        ]

    lost, sharp = tops(CREST_M, CREST_CUTS[-1][0])
    out = [(i, float(lost[i]), *next(w for cut, *w in CREST_CUTS if lost[i] >= cut)) for i in sharp]
    if rules < 2:
        return out
    snow = snowy(grip)
    out = [c if snow[c[0]] or c[1] >= JUMP_CUT else (*c[:2], "OverCrest", "OverCrest") for c in out]
    out += [
        (i, float(lost[i]), "OverCrest", "OverCrest")
        for i in tops(CREST_LONG_M, OVER_CREST)[1]
        if not snow[i] and all(abs(i - k) > n for k in sharp)
    ]
    return sorted(out)


def new_surfaces(runs: list[dict]) -> list[tuple[float, str]]:
    """Where the road goes from tarmac to gravel or back: [(m along the stage, the co-driver's word)]. runs:
    Stage.surface_runs. Not to or from snow, and not for a stretch under SURFACE_MIN."""
    from ..core.surfaces import SURFACES

    said = {"Tarmac": "OnAsphalt", "Gravel": "OnGravel"}
    out, last = [], None
    for kind, stretch in groupby(runs, key=lambda r: SURFACES[r["surface"]].category):
        first, *more = stretch
        if kind == last or (more or [first])[-1]["to_m"] - first["from_m"] < SURFACE_MIN:
            continue
        if last in said and kind in said:
            out.append((float(first["from_m"]), said[kind]))
        last = kind
    return out


def snowy(grip: np.ndarray) -> np.ndarray:
    return grip < (GRIP["Snow"] + GRIP["Gravel"]) / 2


def _is_crest_word(w: str) -> bool:
    return "Crest" in w or "Jump" in w


def _hand_words(ed: dict) -> bool:
    """The edit says the call's words (or that there are none): the automatic ones don't apply."""
    return bool(ed.get("pre") or ed.get("extras") or ed.get("no_words"))


def find_corners(
    plan: np.ndarray, s: np.ndarray, i0: int, i1: int, gentle: bool = False
) -> list[tuple[int, int, float, float]]:
    """plan: (n, 2) east/north points every STEP_M; s: distances; gentle: the gentlest bends too.
    -> [(i_start, i_end, turn_deg, min_radius_m)]"""
    head, k, radius = _bends(plan, s)
    curvy = radius < (GENTLE_RADIUS if gentle else MAX_RADIUS)

    runs, i = [], i0
    while i <= i1:
        if not curvy[i]:
            i += 1
            continue
        j, sign = i, np.sign(k[i])
        while j + 1 <= i1 and curvy[j + 1] and np.sign(k[j + 1]) == sign:
            j += 1
        runs.append([i, j, sign])
        i = j + 1
    merged: list[list] = []
    for r in runs:
        if merged and merged[-1][2] == r[2] and s[r[0]] - s[merged[-1][1]] < MERGE_GAP:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    out = []
    for i, j, _ in merged:
        turn = math.degrees(head[j] - head[i]) if j > i else math.degrees(k[i] * 10)
        if abs(turn) >= (GENTLE_TURN if gentle else MIN_TURN):
            out.append((i, j, turn, float(radius[i : j + 1].min())))
    return out


def split_corners(
    corners: list, bends: tuple[np.ndarray, np.ndarray, np.ndarray], whole: np.ndarray
) -> tuple[list, dict]:
    """Two bends the same way with the road opening between them, found as one corner: one each, as the game calls them.
    And one that opens a lot (opens_to). corners: find_corners'; bends: _bends of the same line; whole: where they stay
    as found. -> (the corners, the grades of the spans parted because they open)"""
    head, k, radius = bends
    out, left, graded = [], corners[::-1], {}

    def part(a: int, b: int) -> tuple[int, int, float, float]:
        return a, b, math.degrees(head[b] - head[a]), float(radius[a : b + 1].min())

    while left:
        corner = i, j, turned, rmin = left.pop()
        if whole[(i + j) // 2]:
            out.append(corner)
            continue
        c, h = np.abs(k[i : j + 1]), head[i : j + 1]
        # the lesser of the peaks before and after each point, and the lesser of the turns
        peak = np.minimum(np.maximum.accumulate(c), np.maximum.accumulate(c[::-1])[::-1])
        turn = np.degrees(np.minimum(np.abs(h - h[0]), np.abs(h[-1] - h)))
        dip = np.where(turn >= SPLIT_TURN, c / np.maximum(peak, 1e-9), 1.0)
        m = i + int(np.argmin(dip))
        if dip[m - i] < SPLIT_VALLEY:
            left += [part(m, j), part(i, m)]  # the first one is looked at next
        elif opens := opens_to(c, turned, rmin):
            m = i + opens[0]
            graded[i, m], graded[m, j] = opens[1:]
            out += [part(i, m), part(m, j)]
        else:
            out.append(corner)
    return out, graded


def join_kinks(corners: list[tuple[int, int, float, float]], s: np.ndarray) -> tuple[list, set[tuple[int, int]]]:
    """Gentle bends one way and the other, close together, as one call with the first one's side.
    -> (the corners, the spans of those that are kinks)"""
    out, kinks, n = [], set(), 0
    mild = [abs(turn) <= KINK_TURN and rmin >= KINK_RADIUS for _, _, turn, rmin in corners]
    while n < len(corners):
        m = n
        while (
            mild[m]
            and m + 1 < len(corners)
            and mild[m + 1]
            and corners[m][2] * corners[m + 1][2] < 0
            and s[corners[m + 1][0]] - s[corners[m][1]] < KINK_GAP
        ):
            m += 1
        i, j, turn, rmin = corners[n]
        if m > n:
            j, rmin = corners[m][1], min(c[3] for c in corners[n : m + 1])
            kinks.add((i, j))
        out.append((i, j, turn, rmin))
        n = m + 1
    return out, kinks


GUESS_HALF = 20.0  # m either side of a point: the bend that guesses a new call's direction and grade


def guess_corner(
    plan: np.ndarray, s: np.ndarray, xy: tuple[float, float], grip: np.ndarray | None = None, rules: int = RULES
) -> dict:
    """The bend of the road at a point (a call added by hand): direction from the heading change over GUESS_HALF m
    either side, grade as the detection would give it (severity()), the turn and the tightest radius there. grip:
    road_grip at s (tarmac without it)."""
    t = np.arange(0.0, s[-1] + 1e-6, STEP_M)
    p = _smooth(np.column_stack([np.interp(t, s, plan[:, 0]), np.interp(t, s, plan[:, 1])]), SMOOTH_M / STEP_M)
    k = int(np.argmin(np.hypot(p[:, 0] - xy[0], p[:, 1] - xy[1])))
    h = int(round(GUESS_HALF / STEP_M))
    a, b = max(k - h, 1), min(k + h, len(t) - 2)
    head = np.unwrap(np.arctan2(np.gradient(p[:, 1]), np.gradient(p[:, 0])))
    turn = float(np.degrees(head[b] - head[a]))
    w = max(1, int(round(WINDOW_M / STEP_M)))
    radii = [
        (t[min(i + w, len(t) - 1)] - t[max(i - w, 0)])
        / max(abs(head[min(i + w, len(t) - 1)] - head[max(i - w, 0)]), 1e-6)
        for i in range(a, b + 1)
    ]
    rmin = float(min(radii)) if radii else 1e6
    snow = grip is not None and bool(snowy(np.interp(t[k : k + 1], s, grip))[0])
    return {
        "direction": "left" if turn > 0 else "right",
        "severity": severity(turn, rmin, rules < 2 or snow),
        "angle": int(round(abs(turn))),
        "min_radius_m": round(min(rmin, 9999.0), 1),
    }


def _index_at(p: np.ndarray, xy: tuple[float, float]) -> int:
    """The point of the line nearest a hand edit's."""
    return int(np.argmin(np.hypot(p[:, 0] - xy[0], p[:, 1] - xy[1])))


def _spans(corners: list, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where each corner starts and ends (m along the road)."""
    ij = np.array([c[:2] for c in corners], dtype=int).reshape(-1, 2)
    return t[ij[:, 0]], t[ij[:, 1]]


def _nearest(spans: tuple[np.ndarray, np.ndarray], m: float) -> int | None:
    """Which corner a hand edit m along the road is on: the one whose span is nearest, within EDIT_SNAP; on a tie, the
    one whose middle is."""
    a, b = spans
    if not len(a):
        return None
    away = np.maximum(np.maximum(a - m, m - b), 0.0)
    if away.min() > EDIT_SNAP:
        return None
    ties = np.flatnonzero(away == away.min())[::-1]  # the last one, when their middles are as near too
    return int(ties[np.argmin(np.abs(m - (a[ties] + b[ties]) / 2))])


def apply_edits(
    corners: list, t: np.ndarray, p: np.ndarray, edits: list[dict], within: tuple[float, float] | None = None
) -> list:
    """Hand edits (dicts with "xy" in the plan's frame, and severity / direction / cut / plus_minus / delete) on the detected
    corners: each goes to the detected corner whose span [start, end] along the road is nearest its point (within
    EDIT_SNAP; on a tie, the one whose middle is nearest). A call added by hand is its own edit (the app changes it by
    its index), so the others never land on it: a removal next to one would take it instead of the found corner, which
    stays. An edit on a corner already removed stays there (it does not move on to the next one). within: the start and
    finish (m along the road); a call added outside them is left out (a shorter variant keeps the full stage's edits),
    and so is any edit of the full stage's that a variant inherits ("inherited") with its point outside them: it would
    land on the variant's first or last corner. Returns [(i, j, turn, rmin, edit or None)], deleted corners left out."""
    out = [(*c, None) for c in corners]  # the detected corners; added ones come after
    spans = _spans(corners, t)
    for e in edits:
        k = _index_at(p, e["xy"])
        se = t[k]
        if e.get("inherited") and within is not None and not within[0] <= se <= within[1]:
            continue
        if e.get("add"):  # a corner the detection missed, ADDED_HALF m either side of the point
            if within is not None and not within[0] <= se <= within[1]:
                continue
            h = int(round((ADDED_HALF if e.get("severity") else WORDS_HALF) / STEP_M))
            turn = 1.0 if e.get("direction") == "left" else -1.0
            out.append((max(k - h, 0), min(k + h, len(t) - 1), turn, 0.0, e))
            continue
        best = _nearest(spans, se)
        if best is not None and not (out[best][4] or {}).get("delete"):
            i, j, turn, rmin, _ = out[best]
            out[best] = (i, j, turn, rmin, e)
    return sorted((c for c in out if not (c[4] and c[4].get("delete"))), key=lambda c: c[0])


def _detect(plan, s, start_m: float, finish_m: float, z, grip, gentle: bool, rules: int, runs=()) -> tuple:
    """The calls the road has by itself (make_pacenotes' arguments): the distances every STEP_M and the smoothed line there,
    where the rules before 2 hold, the calls [(i, j, turn, rmin)] (turn 0: words alone), the spans of those that are
    kinks, of those with a crest, with its words, of those where the surface changes, with theirs, and of the parts of
    a corner that opens a lot, with their grades."""
    t = np.arange(0.0, s[-1] + 1e-6, STEP_M)
    p = _smooth(np.column_stack([np.interp(t, s, plan[:, 0]), np.interp(t, s, plan[:, 1])]), SMOOTH_M / STEP_M)
    i0 = int(np.searchsorted(t, start_m))
    i1 = int(np.searchsorted(t, finish_m, side="right") - 1)
    found = find_corners(p, t, i0, i1, gentle)
    mu = np.full(len(t), GRIP["Tarmac"]) if grip is None else np.interp(t, s, grip)
    earlier = np.full(len(t), True) if rules < 2 else snowy(mu)  # where the rules before 2 hold
    opened: dict[tuple[int, int], str] = {}
    if rules >= 2:
        found, opened = split_corners(found, _bends(p, t), earlier)
    kinks: set[tuple[int, int]] = set()
    if gentle:
        found, kinks = join_kinks(found, t)
    near, h = int(round(CREST_IN_CORNER / STEP_M)), int(round(WORDS_HALF / STEP_M))

    def span_at(i: int, calls: list) -> tuple[int, int]:
        """The call at a point, or a place of its own there."""
        d, n = min(((max(c[0] - i, i - c[1], 0), n) for n, c in enumerate(calls)), default=(near + 1, -1))
        return calls[n][:2] if d <= near else (max(i - h, 0), min(i + h, len(t) - 1))

    crests: dict[tuple[int, int], tuple] = {}  # a found call's span -> its crest: a corner's, or one alone
    if z is not None:
        for i, *crest in find_crests(p, t, np.interp(t, s, z), mu, i0, i1, rules):
            span = span_at(i, found)
            crests[span] = max(tuple(crest), crests.get(span, (0.0, "", "")))
        found = _with_places(found, crests)
    onto: dict[tuple[int, int], list[str]] = {}  # ... -> the surfaces that begin there
    if rules >= 2:
        for m, word in new_surfaces(runs):
            if start_m < m < finish_m:
                onto.setdefault(span_at(int(round(m / STEP_M)), found), []).append(word)
        found = _with_places(found, onto)
    return t, p, earlier, found, kinks, crests, onto, opened


def _with_places(found: list, spans) -> list:
    """The calls and, as calls of words alone (turn 0), the spans that are none of theirs."""
    return sorted(found + [(*x, 0.0, 0.0) for x in set(spans) - {c[:2] for c in found}])


def carry_edits(
    plan: np.ndarray,
    s: np.ndarray,
    start_m: float,
    finish_m: float,
    edits: list[dict],
    z: np.ndarray,
    grip: np.ndarray | None,
    before: int,
    runs: list[dict] = (),
) -> tuple[list[dict], list[float]]:
    """Hand edits made on the automatic calls of the rules `before`, for the ones of RULES (the rest as make_pacenotes
    takes it): each stays on its corner, and its point ("xy") moves only when it would fall on another.
    - A corner added where those rules found none is a change of the one found there now: it is not called twice.
    - A corner that is two now: a removal takes both; another edit is on the one that has more of it, and the place is
      told.
    - Two corners that are one now: the second one's edit adds its own; a removal of one of them is left out. Told too.
    -> (the edits, the places to look at by hand: m along the stage)"""
    t, p, _, old, *_ = _detect(plan, s, start_m, finish_m, z if before else None, grip, before > 0, before)
    new = _detect(plan, s, start_m, finish_m, z, grip, True, RULES, runs)[3]
    was, now = _spans(old, t), _spans(new, t)
    was_turn, now_turn = (np.array([c[2] for c in x], dtype=float) for x in (old, new))

    def meet(spans, turns, a: float, b: float) -> np.ndarray:
        """The corners (no crests alone) that touch a to b."""
        return (turns != 0) & (spans[0] <= b) & (spans[1] >= a)

    places = [float(t[_index_at(p, e["xy"])]) for e in edits]
    acts: dict[int, int] = {}  # an earlier corner -> which of its edits counts, as in apply_edits
    for n, (e, m) in enumerate(zip(edits, places, strict=True)):
        o = None if e.get("add") else _nearest(was, m)
        if o is not None and not (o in acts and edits[acts[o]].get("delete")):
            acts[o] = n
    corner_of = {n: o for o, n in acts.items()}

    out, look, taken = [], [], set()  # taken: the corners of now with an edit
    for number, (e, m) in enumerate(zip(edits, places, strict=True)):
        n = _nearest(now, m)
        if e.get("add"):
            a, b, turn = m - ADDED_HALF, m + ADDED_HALF, {"left": 1, "right": -1}.get(e.get("direction"), 0)
            if e.get("severity") and n is not None and n not in taken:
                here = meet(now, now_turn, a, b) & (now_turn * turn > 0)
                if here[n] and not (meet(was, was_turn, a, b) & (was_turn * turn > 0)).any():
                    taken.add(n)
                    e = {**e, "add": False}
            out.append(e)
            continue
        if number not in corner_of:
            continue  # another edit of its corner counts, or it had none
        o = corner_of[number]
        i, j, turn, rmin = old[o]
        # the call found now where that one was, also when the edit's point is nearer to another
        shared = np.minimum(t[j], now[1]) - np.maximum(t[i], now[0])
        if turn:
            shared = np.where(now_turn != 0, shared, -1.0)
        if len(new) and shared.max() >= 0:
            most = int(np.flatnonzero(shared == shared.max())[-1])
            if most != n:
                n = most
                e = {**e, "xy": tuple(p[(max(i, new[n][0]) + min(j, new[n][1])) // 2].tolist())}
        removed = bool(e.get("delete"))
        if n is None:
            if not removed:
                look.append(m)
            continue
        rest = []  # the other parts of a corner that is more than one now
        if turn * now_turn[n] > 0:
            middle = (now[0] + now[1]) / 2
            parts = np.flatnonzero((turn * now_turn > 0) & (t[i] <= middle) & (middle <= t[j]))
            rest = [new[k] for k in parts if k != n]
        if removed:
            others = [k for k in np.flatnonzero(meet(was, was_turn, now[0][n], now[1][n])) if k != o]
            if not turn and now_turn[n]:  # a crest alone, in a corner now: its words go, not the corner
                e = {**e, "delete": False, "no_words": True}
                rest = []
            elif n in taken or any(k not in acts or not edits[acts[k]].get("delete") for k in others):
                look.append(m)
                continue
        elif n in taken:  # two that are one now: this one's own call, when it says something
            look.append(m)
            e = {**e, "add": True}
            if turn:
                e["severity"] = e.get("severity") or severity(turn, rmin, True)
                e["direction"] = e.get("direction") or ("left" if turn > 0 else "right")
            elif not (e.get("extras") or e.get("pre")):
                continue
        elif rest:
            look.append(m)
        taken.add(n)
        out.append(e)
        if removed:
            out += [{**e, "xy": tuple(p[(c[0] + c[1]) // 2].tolist())} for c in rest]
    return out, [round(m, 1) for m in look]


def make_pacenotes(
    plan: np.ndarray,
    s: np.ndarray,
    start_m: float,
    finish_m: float,
    gate_origin_m: float,
    edits: list | None = None,
    z: np.ndarray | None = None,
    grip: np.ndarray | None = None,
    gentle: bool = False,
    rules: int = RULES,
    close: list[tuple[float, int, float]] = (),
    runs: list[dict] = (),
) -> dict:
    """plan: (n, 2) centreline east/north; s: its distances (m along the stage).
    start_m / finish_m: the start and finish lines (m along the stage); gate_origin_m: the stage distance of gate 0,
    so that gate_distance = stage distance − gate_origin_m. edits: hand changes, see apply_edits. z: the road's heights
    at s, for the crests and jumps (none without them); grip: road_grip at s (tarmac without it). gentle: the
    gentlest bends too (6s, flats, kinks). rules: the grades, crests and long corners as of RULES.
    close: what stands at the road's edge, [(m along the stage, side: 1 left / -1 right, m from the edge)], for the
    "don't cut" suggestions. runs: the stage's surface runs (Stage.surface_runs), for "on gravel" and "on asphalt" where it
    changes. Returns the IR `pacenotes` object."""
    t, p, earlier, found, kinks, crests, onto, opened = _detect(
        plan, s, start_m, finish_m, z, grip, gentle, rules, runs
    )
    corners = apply_edits(found, t, p, edits or [], (start_m, finish_m))
    # a crest or a jump called by hand, or a new surface: the automatic ones near it are the same place; one a variant
    # inherits from outside its start and finish is not called in it (apply_edits), so it clears none of its own
    for of, theirs in ((crests, _is_crest_word), (onto, {"OnAsphalt", "OnGravel"}.__contains__)):
        by_hand = [
            m
            for e in edits or []
            if any(theirs(w) for w in [*(e.get("pre") or []), *(e.get("extras") or [])])
            for m in [t[_index_at(p, e["xy"])]]
            if not (e.get("inherited") and not start_m <= m <= finish_m)
        ]
        for a, b in [k for k in of if any(t[k[0]] - CREST_HAND_M < m < t[k[1]] + CREST_HAND_M for m in by_hand)]:
            del of[a, b]

    def grade(i: int, j: int, turn: float, rmin: float) -> str:
        if (i, j) in kinks:
            return "kinks_starting"
        if (i, j) in opened:
            return opened[i, j]
        if gentle and math.sqrt(abs(turn)) / max(rmin, 1.0) < FLAT_SCORE:
            return "flat"
        return severity(turn, rmin, bool(earlier[(i + j) // 2]))

    bend = np.abs(_bends(p, t)[1])

    stands = np.array(sorted(close), dtype=float).reshape(-1, 3)  # in order along the road
    inside = {way: stands[stands[:, 1] == side] for way, side in (("left", 1), ("right", -1))}

    def close_in(i: int, j: int, direction: str) -> float | None:
        """How near the edge the nearest thing on the corner's inside is."""
        at = inside[direction]
        a, b = np.searchsorted(at[:, 0], t[i]), np.searchsorted(at[:, 0], t[j], side="right")
        return float(at[a:b, 2].min()) if b > a else None

    def is_long(i: int, j: int, grade: str) -> bool:
        if earlier[(i + j) // 2] or not grade.isdigit():
            return False
        k = bend[i : j + 1]
        on = np.flatnonzero(k >= k.max() / 2)
        return (on[-1] - on[0]) * STEP_M >= LONG_M

    def changing(c, whole: str, ed: dict) -> tuple[str, str | None, bool]:
        """The grade to say of a corner graded `whole`, how it changes by itself (None: it does not, or that is chosen
        by hand) and whether to say so. One said to change has its first part's grade; one that only may, its own."""
        i, j, turn, rmin, _ = c
        by_hand, change, sure = ed.get("severity"), None, False
        if not ed.get("change") and (by_hand or whole).isdigit() and (i, j) not in opened:
            change, sure = corner_change(bend[i : j + 1], turn, rmin)
        told = change or ed.get("change") or "none"
        if told == "none" or not whole.isdigit():
            return by_hand or whole, change, sure
        begins = by_hand or severity(*first_part(bend[i : j + 1], turn, told))
        if change == "tightens" and int(begins) - int(whole) >= CHANGE_GRADES:
            change = f"tighten{whole}"
        return begins if sure or not change else by_hand or whole, change, sure

    def said(c) -> bool:
        """A call found by its words alone (turn 0) with neither a grade nor words left is none."""
        ed = c[4] or {}
        if c[2] or ed.get("severity"):
            return True
        return bool(ed.get("pre") or ed.get("extras")) or (
            (c[:2] in crests or c[:2] in onto) and not ed.get("no_words")
        )

    corners = [c for c in corners if said(c)]

    def wordless(c) -> bool:
        """Words alone, no corner: a crest on a straight, or added so."""
        ed = c[4] or {}
        return not ed.get("severity") and bool(ed.get("add") or not c[2])

    def apart(a, b) -> float:
        """From how many metres between two calls they are not joined, and their distance is said."""
        return LINK if earlier[b[0]] or wordless(a) or wordless(b) else JOIN_M

    groups: list[list] = []
    # The builder places a call's corners by walking the road from the read point, so long chains drift: one missed
    # or extra bend shifts every later subcall. Keep calls short and within reach of their read point.
    for c in corners:
        g = groups[-1] if groups else None
        asked = ((g[-1][4] or {}).get("link_next")) if g else None  # chosen by hand on the corner before
        if g and asked in ("into", "and") and len(g) < MAX_LINKED:
            groups[-1].append(c)
        elif (
            g
            and asked != "none"
            and t[c[0]] - t[g[-1][1]] < apart(g[-1], c)
            and len(g) < MAX_LINKED
            and t[c[0]] - (t[g[0][0]] - LEAD) <= CALL_REACH
        ):
            groups[-1].append(c)
        else:
            groups.append([c])

    def gate(d: float) -> float:
        return round(float(d - gate_origin_m), 2)

    tokens = []
    last = None  # the call before and, when it was a corner, its grade
    for gi, g in enumerate(groups):
        read = max(t[g[0][0]] - LEAD, start_m)
        base = {
            "call": gi + 1,
            "gate_distance": gate(read),
            "distance_m": round(float(read - start_m), 1),
            "modifiers": [],
        }
        sub = 0
        for c in g:
            i, j, turn, rmin, ed = c
            sub += 1
            ed = ed or {}
            behind, last = last, (c, None)
            # chosen by hand on the call before; it stands when that one filled its call too
            asked = ((behind[0][4] or {}).get("link_next")) if behind else None
            follows = behind is not None and t[i] - t[behind[0][1]] < apart(behind[0], c)
            asked_link = asked if asked in ("into", "and") and (sub > 1 or (follows and not earlier[i])) else None
            pre, extras = ed.get("pre") or [], ed.get("extras") or []
            alone = wordless(c)
            if not ed.get("add") and not _hand_words(ed):
                crest = [crests[i, j][2 if alone else 1]] if (i, j) in crests else []
                extras = crest + onto.get((i, j), [])
            if alone:
                # words alone, no corner ("caution, jump"; a crest on a straight): a "note" token at its place
                tokens.append(
                    {
                        **base,
                        "subcall": sub,
                        "kind": "note",
                        **_words(extras, pre),
                        **({"link": asked_link} if asked_link and sub > 1 else {}),
                        "edited": bool(ed),
                        **({"edit_index": ed["index"]} if "index" in ed else {}),
                        **({"added": True} if ed.get("add") else {}),
                        "corner_start_m": round(float(t[i] - start_m), 1),
                        "corner_end_m": round(float(t[j] - start_m), 1),
                        "corner_start_gate": gate(t[i]),
                        "corner_end_gate": gate(t[j]),
                    }
                )
                continue
            offer = not ed.get("add") and not earlier[(i + j) // 2]
            whole = grade(i, j, turn, rmin)
            said_grade, change, sure = changing(c, whole, ed) if offer else (ed.get("severity") or whole, None, False)
            # the next one follows the grade this one ends as
            last = (c, ed.get("severity") or whole)
            link = asked_link
            # joined in its call, or first of its own only because the last one was full
            if link is None and not earlier[i] and behind and behind[1] and (sub > 1 or (follows and asked != "none")):
                link = _joined(behind[1], said_grade)
            side = ed.get("direction") or ("left" if turn > 0 else "right")
            near = close_in(i, j, side) if offer and not ed.get("cut") and said_grade in CUT_GRADES else None
            shape = ed
            if not ed.get("add") and not ed.get("length") and is_long(i, j, said_grade):
                shape = {**ed, "length": "long"}
            if sure:
                shape = {**shape, "change": change}
            tokens.append(
                {
                    **base,
                    "subcall": sub,
                    "kind": "corner",
                    "direction": side,
                    "severity": said_grade,
                    # a hairpin that may be an open / acute one: offered in the app, not the grade
                    **(
                        {"suggest": k}
                        if not ed.get("severity")
                        and not ed.get("add")
                        and (k := hairpin_kind(turn, rmin, bool(earlier[(i + j) // 2])))
                        else {}
                    ),
                    # a corner that may tighten or open: offered too, until how it changes is chosen ("none": it does not)
                    **({"suggest_change": change} if change and not sure else {}),
                    # something solid right at the inside edge: offered, until a cut is chosen ("none": no warning)
                    **({"suggest_cut": "dont_cut", "close_m": round(max(near, 0.0), 2)} if near is not None else {}),
                    # after the corner, in the game's order: plus / minus, its length, how it changes, the cut
                    "modifiers": _modifiers(shape),
                    # the words: "pre" said before the corner, "extras" after it (its shape first), as chosen; a
                    # warning after it is an early call for the corner after; a crest found there when none are chosen
                    **_words(extras, pre),
                    # the conjunction: chosen on the corner before, or by the grades (the builder says it instead of
                    # its own rule)
                    **({"link": link} if link else {}),
                    "edited": bool(ed),
                    **({"edit_index": ed["index"]} if "index" in ed else {}),
                    **({"added": True} if ed.get("add") else {}),
                    "angle": int(round(abs(turn))),
                    "corner_start_m": round(float(t[i] - start_m), 1),
                    "corner_end_m": round(float(t[j] - start_m), 1),
                    # the corner's span on the gate scale: the builder places the row here instead of searching
                    "corner_start_gate": gate(t[i]),
                    "corner_end_gate": gate(t[j]),
                    "min_radius_m": round(rmin, 1),
                }
            )
        if gi + 1 < len(groups):
            gap = t[groups[gi + 1][0][0]] - t[g[-1][1]]
            if gap >= apart(g[-1], groups[gi + 1][0]):
                sub += 1
                metres = round(gap / 10) * 10
                if not earlier[groups[gi + 1][0][0]] and gap < LONG_STRAIGHT:
                    metres = min(SAID_M, key=lambda m: abs(m - gap))
                tokens.append({**base, "subcall": sub, "kind": "distance", "distance_call_m": float(metres)})
    fin = finish_m - FINISH_LEAD
    tokens.append(
        {"call": len(groups) + 1, "subcall": 1, "kind": "finish", "gate_distance": gate(fin),
         "distance_m": round(float(fin - start_m), 1), "modifiers": []}
    )  # fmt: skip
    return {
        "source": "geometry (acr-map-generator, LiDAR centreline)",
        "distance_origin": "start_line",
        "start_gate_distance": gate(start_m),
        "finish_call_distance_m": round(float(fin - start_m), 1),
        "tokens": tokens,
        "raw": [],
    }


def _modifiers(ed: dict) -> list[str]:
    """The corner token's modifiers (builder: [modifiers] in config/pacenote-map.toml), in the order they are said."""
    change = ed.get("change") if ed.get("change") != "none" else None  # "none": it does not, so not suggested
    late = bool(change) and change[:7] == "tighten" and change[7:8].isdigit() and change.endswith("_late")
    change_mods = [change[: -len("_late")], "late"] if late else ([change] if change else [])
    length = ed.get("length") if ed.get("length") != "none" else None  # "none": not even the automatic one
    cut = ed.get("cut") if ed.get("cut") != "none" else None  # "none": not suggested either
    return [m for m in (ed.get("plus_minus"), length, *change_mods, cut) if m]


def _words(extras: list[str], pre: list[str] = ()) -> dict:
    """An edit's words as the token has them: pre before the corner, as chosen; extras after it, its shape first."""
    from ..core.pacenote_words import order_words

    turn, rest = order_words(extras)
    return {**({"pre": list(pre)} if pre else {}), **({"extras": turn + rest} if turn or rest else {})}


def into_max_m() -> float:
    """The builder's rule for corners linked in one call: a gap below this (m) is "Into", else "And"
    (builder/config/pacenote-map.toml, [layout] into_max_m)."""
    import tomllib

    from ..core.paths import INSTALL_DIR

    path = INSTALL_DIR / "builder" / "config" / "pacenote-map.toml"
    try:
        return float(tomllib.loads(path.read_text(encoding="utf-8"))["layout"]["into_max_m"])
    except (OSError, KeyError, ValueError):
        return 15.0


def link_words(tokens: list[dict]) -> None:
    """Each corner linked to the one before it in its call gets "link": "into" or "and", as the builder will say it (those
    without one yet: rules 0 and 1, snow, and words alone)."""
    limit = into_max_m()
    prev = None
    for tok in tokens:
        spots = ("corner", "note")
        linked = tok["kind"] in spots and prev is not None and prev["call"] == tok["call"] and prev["kind"] in spots
        if linked and "link" not in tok:  # a link chosen by hand stays
            tok["link"] = "into" if tok["corner_start_m"] - prev["corner_end_m"] < limit else "and"
        prev = tok


def call_label(tok: dict) -> str:
    """A corner as the game shows it: the grade first, then the side ("2R", "HPL", "KinkR"), then plus / minus, the
    cut (DC for don't cut) and the words after it. Other tokens: the distance, or the kind."""
    from ..core.pacenote_words import PLUS_MINUS, grade_label, modifier_words

    if tok["kind"] == "corner":
        mods = tok.get("modifiers", [])
        words = {**modifier_words(), "late": ("Late", "late", ("Late",))}
        pm = "".join(PLUS_MINUS[m][0] for m in mods if m in PLUS_MINUS)
        cut = [words[m][0] for m in mods if m in words and m not in PLUS_MINUS]
        from ..core.pacenote_words import order_words

        turn, rest = order_words(tok.get("extras", []))
        return " ".join([*tok.get("pre", []), grade_label(tok["severity"], tok["direction"]) + pm, *cut, *turn, *rest])
    if tok["kind"] == "note":
        return " ".join([*tok.get("pre", []), *tok.get("extras", [])])
    if tok["kind"] == "distance":
        return str(int(tok["distance_call_m"]))
    return tok["kind"]


def summary(p: dict) -> str:
    kinds: dict[str, int] = {}
    for tok in p["tokens"]:
        key = call_label({**tok, "modifiers": [], "extras": []}) if tok["kind"] == "corner" else tok["kind"]
        kinds[key] = kinds.get(key, 0) + 1
    calls = len({tok["call"] for tok in p["tokens"]})
    linked = sum(1 for tok in p["tokens"] if tok["kind"] == "corner" and tok["subcall"] > 1)
    corners = sum(1 for tok in p["tokens"] if tok["kind"] == "corner")
    return f"{len(p['tokens'])} tokens in {calls} calls: {corners} corners ({linked} linked), {kinds.get('distance', 0)} distances"
