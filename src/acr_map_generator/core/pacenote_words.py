"""The words of Assetto Corsa Rally's co-driver (rows of /Game/Data/Pacenote/Config/DT_PacenoteTokens_EA, game
build 26756580) that can go with a corner call, by the game's own categories. Directions, distances and
conjunctions are made by the pacenote step itself; pauses, events and numbers are the game's.

A call is the game's tokens one after the other: [conjunction] corner [plus/minus] [corner shape] [cut] [warnings]
[road / landmarks] ("Into Right3 Minus Tightens DontCut OverCrest"). The game picks the recordings of common pairs
("Into-Crest", "Right2-DontCut") itself. Grades, cuts and plus/minus have their own choices in the app; the words
below go after them. Calls are written and read as the game shows and says them: the grade first, then the side
("2R", "two right"). Notes: devnote/pacenote-tokens.md (local)."""

from __future__ import annotations

# the rules of the automatic calls (export/pacenotes.py): 0 no crests nor gentle bends (before 0.10.0), 1 those of
# 0.10.0 (crests, gentle bends), 2 grades, crests and long corners from the game's tarmac and gravel stages
RULES = 2

# The corner grades (the game's Directions): value -> (label, spoken, game token, has a side). {Dir} is Left or
# Right; a label gets L or R after it ("2R", "KinkL"); "{dir}" in spoken is left or right. Fastest first.
GRADES: dict[str, tuple[str, str, str, bool]] = {
    "6": ("6", "six {dir}", "{Dir}6", True),
    "5": ("5", "five {dir}", "{Dir}5", True),
    "4": ("4", "four {dir}", "{Dir}4", True),
    "3": ("3", "three {dir}", "{Dir}3", True),
    "2": ("2", "two {dir}", "{Dir}2", True),
    "1": ("1", "one {dir}", "{Dir}1", True),
    "flat": ("Flat", "flat {dir}", "{Dir}Flat", True),
    "kink": ("Kink", "kink {dir}", "{Dir}Kink", True),
    "square": ("SQ", "square {dir}", "{Dir}Square", True),
    "hairpin": ("HP", "hairpin {dir}", "{Dir}HP", True),
    "acute_hairpin": ("aHP", "acute hairpin {dir}", "{Dir}AcuteHP", True),
    "open_hairpin": ("oHP", "open hairpin {dir}", "{Dir}OpenHP", True),
    "sudden": ("Sud", "sudden {dir}", "Sudden{Dir}", True),
    # special corners: more than one bend in one call
    "kinks": ("Kinks", "kinks", "Kinks", False),
    "kinks_starting": ("Kinks", "kinks starting {dir}", "KinksStarting{Dir}", True),
    "left_right": ("L-R", "left right", "LeftRight", False),
    "right_left": ("R-L", "right left", "RightLeft", False),
    "chicane": ("Chic", "{dir} chicane", "{Dir}Chicane", True),
    "chicane_entry": ("ChicIn", "{dir} chicane entry", "{Dir}ChicaneEntry", True),
}
# the order the app lists them in: gentlest to tightest, then sudden, then the special ones (a JSON object with "1".."6"
# keys loses its order in the page, so the list goes with it)
GRADE_ORDER = (
    "flat", "kink", "6", "5", "4", "3", "2", "1", "square", "open_hairpin", "hairpin", "acute_hairpin", "sudden",
    "kinks", "kinks_starting", "left_right", "right_left", "chicane", "chicane_entry",
)  # fmt: skip
SPECIAL_GRADES = ("kinks", "kinks_starting", "left_right", "right_left", "chicane", "chicane_entry")

# Cut (one per corner, after its shape): value -> (label, spoken, game token)
CUTS: dict[str, tuple[str, str, str]] = {
    "dont_cut": ("DC", "don't cut", "DontCut"),
    "cut": ("Cut", "cut", "Cut"),
    "small_cut": ("sCut", "small cut", "SmallCut"),
    "big_cut": ("bCut", "big cut", "BigCut"),
    "cut_in": ("CutIn", "cut in", "CutIn"),
}
# Plus / minus on the grade, right after the corner ("3 minus")
PLUS_MINUS: dict[str, tuple[str, str, str]] = {"plus": ("+", "plus", "Plus"), "minus": ("-", "minus", "Minus")}
# The corner's shape, after the grade and before the cut (the game's own stages: "Long DontCut" 24, "Tightens
# DontCut" 22, never the other way): its length, then how it changes ("Long Opens" 30, "Long TightensLate" 24,
# "Long Tighten2 Late" 10). value -> (label, spoken, game tokens)
LENGTHS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "short": ("Short", "short", ("Short",)),
    "long": ("Long", "long", ("Long",)),
    "very_long": ("VeryLong", "very long", ("VeryLong",)),
}
CHANGES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "tightens": ("Tightens", "tightens", ("Tightens",)),
    "tightens_late": ("TightensLate", "tightens late", ("TightensLate",)),
    "opens": ("Opens", "opens", ("Opens",)),
    "opens_late": ("OpensLate", "opens late", ("OpensLate",)),
    "tighten1": ("Tighten1", "tightens one", ("Tighten1",)),
    "tighten2": ("Tighten2", "tightens two", ("Tighten2",)),
    "tighten3": ("Tighten3", "tightens three", ("Tighten3",)),
    "tighten4": ("Tighten4", "tightens four", ("Tighten4",)),
    "tighten5": ("Tighten5", "tightens five", ("Tighten5",)),
    "tighten1_late": ("Tighten1 Late", "tightens one late", ("Tighten1", "Late")),
    "tighten2_late": ("Tighten2 Late", "tightens two late", ("Tighten2", "Late")),
    "tighten3_late": ("Tighten3 Late", "tightens three late", ("Tighten3", "Late")),
    "tighten4_late": ("Tighten4 Late", "tightens four late", ("Tighten4", "Late")),
    "tighten5_late": ("Tighten5 Late", "tightens five late", ("Tighten5", "Late")),
}

PACENOTE_WORDS: dict[str, tuple[str, ...]] = {
    "Warnings": (
        "Caution",
        "Yes",
        "Hidden",
        "Blind",
        "Brake",
        "HeavyBrake",
        "Handbrake",
        "BadCamber",
        "FlatOut",
        "Slippery",
        "KeepLeft",
        "KeepRight",
        "KeepMiddle",
        "KeepIn",
        "KeepOut",
        "CautionInside",
        "CautionOutside",
        "Sudden",
        "Immediate",
        "Late",
        "Early",
        "SlowDown",
    ),
    "TurnDetails": (
        "ShortMale",
        "LongMale",
        "Narrows",
        "NarrowsOutside",
        "NarrowsInside",
        "NarrowsLeft",
        "NarrowsRight",
        "Widens",
        "WidensOutside",
        "WidensInside",
        "WidensLeft",
        "WidensRight",
    ),
    "RoadDetails": (
        "SmallCrest",
        "BigCrest",
        "Crest",
        "OverCrest",
        "FlatCrest",
        "JumpMaybe",
        "JumpSmall",
        "OverJumpSmall",
        "JumpBig",
        "OverBigJump",
        "Jump",
        "OverJump",
        "Hole",
        "Plus",
        "Minus",
        "Holes",
        "Inside",
        "Outside",
        "Bump",
        "OverBump",
        "Bumps",
        "OverBumps",
        "Dip",
        "IntoDip",
        "BigDip",
        "Ford",
        "Ditch",
        "DitchInside",
        "DitchOutside",
        "Rough",
        "Loose",
        "Gravel",
        "OnGravel",
        "Asphalt",
        "OnAsphalt",
        "Snow",
        "OnSnow",
        "Ice",
        "OnIce",
        "SnowAndIce",
        "OnSnowAndIce",
        "Concrete",
        "OnConcrete",
        "Pavement",
        "OnPavement",
        "LoseGravel",
        "OnLooseGravel",
        "Cobbles",
        "OnCobbles",
        "Pothole1",
        "Pothole2",
        "Potholes1",
        "Potholes2",
        "Rock",
        "Rocks",
        "RocksInside",
        "RocksOutside",
        "Wet",
        "Mud",
    ),
    "Landmarks": (
        "AtTheHouse",
        "AtTheCrossroad",
        "Crossroad",
        "AfterCrossroad",
        "AtJunction",
        "Junction",
        "AfterJunction",
        "AtTheRoundabout",
        "Roundabout",
        "LogsOutside",
        "LogsInside",
        "Logs",
        "ThreesOutside",
        "ThreesInside",
        "Threes",
        "TreeOutside",
        "TreeInside",
        "Tree",
        "OverBridge",
        "Bridge",
        "UnderBridge",
        "ThroughGate",
        "Gate",
        "AtTheGate",
        "AtTheRail",
        "Downhill",
        "UpHill",
        "Up",
        "Down",
        "Water",
        "WaterSplash",
        "ThroughWater",
        "Tunnel",
        "ThroughTunnel",
        "Ruts",
        "Barrel",
        "Tyres",
        "Bale",
        "AroundBarrel",
        "AroundTyres",
        "AroundBale",
        "AroundSign",
        "AroundSigns",
        "AtTheBarrel",
        "AtTheTyres",
        "AtThePoles",
        "AtTheBale",
        "AtTheSigns",
        "Signs",
        "AfterTheSigns",
        "AtTheSign",
        "Sign",
        "AfterTheSign",
    ),
    # the way to take at a junction (the game files them under Directions; stock: "And Left5 OverCrest GoStraight")
    "Directions": (
        "GoLeft",
        "GoRight",
        "GoStraight",
    ),
}
ALL_WORDS: frozenset[str] = frozenset(w for ws in PACENOTE_WORDS.values() for w in ws)
# words that used to be in the lists: the cut ones have their own choice now; the others were a fragment ("Dont") or
# have no recording ("Pole", "AroundPole": only "Poles" / "AroundPoles" are recorded)
# Where the game says a word (its own stages: Caution 114 before the corner / 14 after, Brake 78 / 42, every other
# word after): a word chosen goes to this side unless put on the other one (the edit's pre / extras). These go
# before the corner, in this order ("caution, brake": 18 times in the game); after a corner, a warning is an early
# call for the corner after ("Right4 Brake | Into Left3", 21 times in the game's 8 stock tables).
PRE_WORDS = ("Caution", "Brake", "HeavyBrake", "Handbrake")


def order_words(words: list[str]) -> tuple[list[str], list[str]]:
    """The words after a corner as the game says them: (its shape, first; the others, after the cut), each in the
    order chosen ("hairpin left, opens, don't cut, slow down")."""
    turn = set(PACENOTE_WORDS["TurnDetails"])
    return [w for w in words if w in turn], [w for w in words if w not in turn]


MOVED_WORDS = {"DontCut": "dont_cut", "Cut": "cut", "SmallCut": "small_cut", "BigCut": "big_cut", "CutIn": "cut_in"}
# words that are the corner's shape now (length / change), for edits written before
LENGTH_WORDS = {v[2][0]: k for k, v in LENGTHS.items()}
CHANGE_WORDS = {v[2][0]: k for k, v in CHANGES.items() if len(v[2]) == 1}


def modifier_words() -> dict[str, tuple[str, str, tuple[str, ...]]]:
    """Every modifier of a corner token, in the order they go after it: plus / minus, length, change, cut.
    value -> (label, spoken, game tokens)."""
    return {
        **{k: (v[0], v[1], (v[2],)) for k, v in PLUS_MINUS.items()},
        **LENGTHS,
        **CHANGES,
        **{k: (v[0], v[1], (v[2],)) for k, v in CUTS.items()},
    }


DROPPED_WORDS = frozenset({"Dont", "Pole", "AroundPole"})


def grade_label(severity: str, direction: str | None) -> str:
    """'2R', 'KinkL', 'Kinks' (no side)."""
    label, _, _, side = GRADES.get(severity, (severity, "", "", True))
    return f"{label}{('L' if direction == 'left' else 'R') if side else ''}"
