"""How much of a stage's line is built: the road kept before its start and after its finish or stop."""

from __future__ import annotations

# Without a [timing] start: m of road kept before the start; with one, the road from the line start. After the stop,
# or the finish without one: RUN_OUT m at most (a line may run on for km past the stop, all of it meshed for nothing).
RUN_UP, RUN_OUT = 80.0, 150.0


def default_finish(line_m: float, start: float) -> float:
    """The finish of a stage that gives none: RUN_OUT before the line end, or there when the line is too short for it."""
    return line_m - RUN_OUT if line_m - RUN_OUT > start + RUN_OUT else line_m


def kept_road(line_m: float, start: float, finish: float, start_given: bool, stop: float | None) -> tuple[float, float]:
    """The road built, (from, to) in m along the line: from the line start with a given start, else RUN_UP before it;
    RUN_OUT past the stop, or past the finish without one (never past the line end)."""
    s0 = 0.0 if start_given else max(0.0, start - RUN_UP)
    return s0, min(line_m, (finish if stop is None else stop) + RUN_OUT)
