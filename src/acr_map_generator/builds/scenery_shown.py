"""Which of the trees found beside the road a build leaves out, for the app's map: it shows them all, the game has the rest.

The answer is the build's own (export/scenery.place), on the road as it is now; nothing is written."""

from __future__ import annotations

import numpy as np

from ..core.stage import Stage

ROAD_REACH = 20.0  # m from the road's edge: a tree left out nearer than this is so for the road, its crown no wider


def left_out(stage: Stage, trees: list[dict], buildings: list[dict]) -> list[str]:
    """Per tree "" (in the game) or why it is not: "road" (its crown would hang over the road), "building" (it stands in
    or against one) or "far" (beyond [scenery] max_distance_m, or over the most trees a stage takes). All "" where it
    cannot be told: no centre line yet, or no trees asked for."""
    from ..export import scenery as ex
    from ..export.roadside import stage_pavements
    from ..process.centreline import centreline_inputs
    from ..process.scenery import town_lookup

    cfg = stage.config.scenery
    road = centreline_inputs(stage) if trees and cfg.enabled and cfg.trees else None
    if road is None:
        return [""] * len(trees)
    edge = ex.EdgeDistance(road["cl"], stage_pavements(stage, road["cl"], road["s"], road["hw"])[1])
    along = (-cfg.max_distance_m, float(road["s"][-1]) + cfg.max_distance_m)
    by_ref = ex.by_reference()

    def placed(of: list[dict], blds: list[dict]) -> set[tuple[float, float]]:
        town = town_lookup(stage) if blds else None
        return {(t["x"], t["y"]) for t in ex.place(stage, of, blds, edge, along, by_ref, town)["trees"]}

    kept = placed(trees, buildings)
    clear = placed([t for t in trees if (t["x"], t["y"]) not in kept], [])  # the rest, as if no building were there
    gap = edge(np.array([[t["x"], t["y"]] for t in trees]))
    out = []
    for t, d in zip(trees, gap):
        at = (t["x"], t["y"])
        out.append("" if at in kept else "building" if at in clear else "road" if d < ROAD_REACH else "far")
    return out
