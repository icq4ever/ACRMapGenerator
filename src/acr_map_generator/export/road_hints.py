"""Words of the co-driver that the road's own measures suggest: where it narrows or widens, or tilts to the outside of
a corner. Only offered in 4 · Pacenotes, marked `?` with what was measured, never said by themselves.

Against the game's eight tarmac and gravel stages (their splines have both edges; 187 km, 2,004 corners):
- *Narrows*: 18 places, 7 of them called so; the game calls 32, many with hardly a change of width.
- *Widens*: 39 places, 3 of its 7.
- *Bad camber*: 23 corners, 3 of its 4 (from 5 %: 44, all 4).
So the measure is right and the word is the stage maker's choice. "Dip" is not among them: the game's 7 are no deeper than
hundreds of places it says nothing of, and it calls none of the 13 deepest.
"""

from __future__ import annotations

import numpy as np

from .pacenotes import (
    CREST_APART,
    EDIT_SNAP,
    SMOOTH_M,
    STEP_M,
    _bends,
    _hand_words,
    _index_at,
    _smooth,
    snowy,
)

WIDTH_CHANGE = 2.5  # m: the road narrows or widens by this or more
NARROW = 5.5  # m: ... to a width of this or less, or from it
WIDTH_BEFORE = (4.0, 40.0)  # m before a point: the width there (its middle value)
WIDTH_AFTER = (4.0, 20.0)  # m after it
BAD_CAMBER = 0.07  # the slope down to the outside, in the tight half of a corner
DOUBT_M = 50.0  # m: no bad camber this near a place where the terrain shows no clear road bed under the line
HINT_AT_CALL = 20.0  # m: a place this near a call goes with it (over EDIT_SNAP: an edit on another finds no call)


def add_hints(
    tokens: list[dict],
    plan: np.ndarray,
    s: np.ndarray,
    start_m: float,
    finish_m: float,
    grip: np.ndarray,
    width: np.ndarray,
    crossfall: np.ndarray,
    edits: list[dict],
) -> list[dict]:
    """tokens: make_pacenotes' for the same road and edits. width (m) and crossfall (rise per metre to the left; NaN
    where the terrain shows no clear road bed: the line may be on the bank beside the road) at s.
    A call the road suggests words for gets "suggest_words": [{"word", what was measured}]; words chosen by hand there
    stand. -> the places without a call: [{"word", "at_m" (m along the stage), what was measured}], less those removed."""
    t = np.arange(0.0, s[-1] + 1e-6, STEP_M)
    p = _smooth(np.column_stack([np.interp(t, s, plan[:, 0]), np.interp(t, s, plan[:, 1])]), SMOOTH_M / STEP_M)
    bend = _bends(p, t)[1]
    on = (t > start_m) & (t < finish_m) & ~snowy(np.interp(t, s, grip))
    calls = [c for c in tokens if c["kind"] in ("corner", "note")]
    a, b = (np.array([start_m + c[k] for c in calls]) for k in ("corner_start_m", "corner_end_m"))
    chosen = [(t[_index_at(p, e["xy"])], e) for e in edits]

    def by_hand(n: int) -> bool:
        """The call's words were chosen by hand: by its own edit, or for a variant the nearest of those it inherits."""
        if not calls[n]["edited"]:
            return False
        own = [
            (max(a[n] - m, m - b[n], 0.0), k)
            for k, (m, e) in enumerate(chosen)
            if e.get("index") == calls[n].get("edit_index")
        ]
        e = edits[min(own)[1]]
        return bool(e.get("add")) or _hand_words(e)

    offered: dict[int, list[dict]] = {}
    tilt, near = np.interp(t, s, crossfall), int(round(DOUBT_M / STEP_M))
    for n, c in enumerate(calls):
        if c["kind"] == "corner" and not c.get("added"):
            i, j = np.searchsorted(t, (a[n], b[n]))
            if np.isnan(tilt[max(i - near, 0) : j + near + 1]).any():
                continue
            k = np.abs(bend[i : j + 1])
            tight = k >= k.max() / 2
            out = float(np.median(tilt[i : j + 1][tight])) * (1 if c["direction"] == "left" else -1)
            if out >= BAD_CAMBER and on[i : j + 1].all():
                offered[n] = [{"word": "BadCamber", "slope_pct": round(100 * out)}]
    alone = []
    for i, word, measured in width_changes(np.interp(t, s, width), on):
        away = np.maximum(np.maximum(a - t[i], t[i] - b), 0.0)
        n = int(away.argmin()) if len(calls) else -1
        if len(calls) and away[n] <= HINT_AT_CALL:
            offered.setdefault(n, []).append({"word": word, **measured})
        elif not any(e.get("delete") and abs(m - t[i]) <= EDIT_SNAP for m, e in chosen):
            alone.append({"word": word, "at_m": round(float(t[i]), 1), **measured})
    for n, hints in offered.items():
        if not by_hand(n):
            calls[n]["suggest_words"] = hints
    return alone


def width_changes(width: np.ndarray, on: np.ndarray) -> list[tuple[int, str, dict]]:
    """Where the road narrows or widens: [(i, word, {"from_m", "to_m"})]. width: m every STEP_M; on: where to look."""
    before, after = _middle(width, *(-m for m in WIDTH_BEFORE[::-1])), _middle(width, *WIDTH_AFTER)
    out = []
    for word, change, narrow in (("Narrows", before - after, after), ("Widens", after - before, before)):
        for i in _strongest(change, on & (change >= WIDTH_CHANGE) & (narrow <= NARROW)):
            out.append((i, word, {"from_m": round(float(before[i]), 1), "to_m": round(float(after[i]), 1)}))
    return out


def _middle(values: np.ndarray, a: float, b: float) -> np.ndarray:
    """The median of the values from a to b metres after each point (less than 0: before it)."""
    i, j = int(round(a / STEP_M)), int(round(b / STEP_M))
    pad = max(abs(i), abs(j))
    wide = np.lib.stride_tricks.sliding_window_view(np.pad(values, pad, mode="edge"), j - i + 1)
    return np.median(wide[pad + i : pad + i + len(values)], axis=1)


def _strongest(values: np.ndarray, ok: np.ndarray, apart: float = CREST_APART) -> list[int]:
    """The points with the highest values among ok, none within `apart` m of a higher one, in order along the road."""
    out: list[int] = []
    found = np.flatnonzero(ok)
    for i in found[np.argsort(-values[found], kind="stable")]:
        if all(abs(i - k) * STEP_M > apart for k in out):
            out.append(int(i))
    return sorted(out)
