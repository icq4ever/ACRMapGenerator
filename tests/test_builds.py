"""BuildJob (the GUI's background build) and the start check, without downloads: pipeline.build is replaced."""

import threading
import time

import numpy as np
import pytest

from acr_map_generator import builds, pipeline
from acr_map_generator.export.stage_ir import start_check


def fake_build(steps, *, fail=None, delay=0.0, prints=()):
    def build(stage_id, targets=None, force=False, on_event=None):
        res = []
        for name in steps:
            on_event({"step": name, "event": "start", "reason": "never built"})
            for line in prints:
                print(line)
            time.sleep(delay)
            if name == fail:
                on_event({"step": name, "event": "error", "error": "boom", "traceback": ""})
                res.append({"step": name, "status": "failed", "error": "boom"})
                return res
            on_event({"step": name, "event": "done", "seconds": 0.0, "output": ""})
            res.append({"step": name, "status": "built", "seconds": 0.0})
        return res

    return build


def test_job_builds_every_stage_and_captures_progress(monkeypatch):
    monkeypatch.setattr(pipeline, "build", fake_build(["terrain", "centreline"], prints=["  tile 3/8"]))
    prepared, lines = [], []
    job = builds.BuildJob(["a", "b"], prepare=prepared.append, log=lines.append).start()
    job.wait(5)
    snap = job.snapshot()
    assert snap["state"] == "done" and not snap["running"]
    assert prepared == ["a", "b"]
    assert snap["steps"] == {
        "a": {"terrain": "built", "centreline": "built"},
        "b": {"terrain": "built", "centreline": "built"},
    }
    assert "  tile 3/8" in lines  # the step's prints go to the log, not the console
    assert any(x.startswith("a: terrain") for x in lines)


def test_a_fetch_is_told_from_a_build_of_some_steps():
    def fetch(targets):
        return builds.BuildJob(["a"], targets=targets).snapshot()["fetch"]

    assert fetch(list(pipeline.FETCH_STEPS)) and not fetch(["stage_ir"]) and not fetch(None)


def test_progress_is_read_from_the_prints():
    job = builds.BuildJob(["a"])
    job._line("  40/120")
    assert job.progress == [40, 120]


@pytest.mark.parametrize(
    ("line", "progress"),
    [
        ("  tile 3/8", [3, 8]),
        ("  NAME (3/14): 1,200 points", [3, 14]),  # scenery
        ("  tile NAME (3/14): 5 requests, 2.0 MB (4/9 chunks read before)", [3, 14]),  # pointcloud
        ("  canopy from the point cloud: NAME (3/14), 1,200 points", [3, 14]),
        ("  x_t: terrain mesh, part 3/10", [3, 10]),  # stage_ir
        ("  5 requests, 2.0 MB (4/9 chunks read before)", None),
        ("  canopy: asking for 900 x 800 m at once (1/1): can take several minutes", None),
        ("  short: one split: left out, two at 1/3 and 2/3 (a stage of two sectors is not built yet)", None),
        ("  WARNING: splits are not between the start and the finish; using 1/3 and 2/3 of the way", None),
        ("  Overpass https://host/a/1/2 busy (429), retrying in 5 s", None),
    ],
)
def test_only_the_steps_counters_are_progress(line, progress):
    job = builds.BuildJob(["a"])
    job._line(line)
    assert job.progress == progress


def test_the_bar_does_not_stand_full_once_the_files_are_read():
    job = builds.BuildJob(["a"])
    job._line("  A (1/2): 1,200 points")
    assert job.progress == [1, 2]
    job._line("  B (2/2): 900 points")
    assert job.progress is None


def test_a_failed_stage_does_not_stop_the_next(monkeypatch):
    calls = []

    def build(stage_id, targets=None, force=False, on_event=None):
        calls.append(stage_id)
        return fake_build(["terrain"], fail="terrain" if stage_id == "a" else None)(
            stage_id, force=force, on_event=on_event
        )

    monkeypatch.setattr(pipeline, "build", build)
    job = builds.BuildJob(["a", "b"]).start()
    job.wait(5)
    snap = job.snapshot()
    assert calls == ["a", "b"]
    assert snap["state"] == "failed"
    assert snap["errors"] == {"a": "terrain: boom"}
    assert snap["steps"]["b"] == {"terrain": "built"}


def test_cancel_stops_before_the_next_step(monkeypatch):
    monkeypatch.setattr(pipeline, "build", fake_build(["terrain", "roads", "route"], delay=0.3))
    job = builds.BuildJob(["a", "b"]).start()
    time.sleep(0.1)
    job.cancel()
    job.wait(5)
    snap = job.snapshot()
    assert snap["state"] == "cancelled"
    assert snap["steps"]["a"] == {"terrain": "built"}  # the running step finished, the next did not start
    assert snap["steps"]["b"] == {}


def test_prints_of_other_threads_are_left_alone(monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "build", fake_build(["terrain"], delay=0.2, prints=["inside"]))
    lines = []
    job = builds.BuildJob(["a"], log=lines.append).start()
    print("outside")
    job.wait(5)
    assert "outside" in capsys.readouterr().out
    assert "inside" in lines


def test_start_check():
    s = np.arange(0, 201, 2.0)
    straight = np.column_stack([s, np.zeros_like(s), s * 0.01])  # 1 % grade
    hw = np.full(len(s), 3.0)
    c = start_check(s, straight, hw, 100.0)
    assert c["straight"] and c["level"] and c["wide"]
    assert abs(c["grade"] - 0.01) < 1e-9
    narrow = start_check(s, straight, np.full(len(s), 2.2), 100.0)
    assert not narrow["wide"] and abs(narrow["width_m"] - 4.4) < 1e-9
    bend = np.column_stack([s, 0.002 * (s - 100) ** 2, np.zeros_like(s)])  # 1.8 m off the chord over 60 m
    assert not start_check(s, bend, hw, 100.0)["straight"]


def test_place_start_keeps_a_placemark_and_moves_otherwise():
    from acr_map_generator.export.stage_ir import place_start

    s = np.arange(0, 1201, 2.0)
    # a bend up to 400 m, then straight and level
    y = np.where(s < 400, 0.002 * (s - 400) ** 2, 0.0)
    cl = np.column_stack([s, y, np.zeros_like(s)])
    hw = np.full(len(s), 3.0)
    start, note = place_start(s, cl, hw, 150.0, given=True)
    assert start == 150.0 and note.startswith("WARNING") and "straight" in note
    start, note = place_start(s, cl, hw, 150.0, given=False)
    assert 400 <= start <= 460 and note.startswith("start moved")
    narrow = np.full(len(s), 2.0)  # 4 m everywhere: no plain spot, the requested point stays
    start, note = place_start(s, cl, narrow, 150.0, given=False)
    assert start == 150.0 and note.startswith("WARNING")


def test_block_fill_fills_empty_cells_from_their_block_only():
    from acr_map_generator.builds import _block_fill

    v = np.full((6, 6), np.nan, np.float32)
    v[0, 0], v[1, 1], v[5, 5] = 10.0, 20.0, 2.0
    f = _block_fill(v, 4)
    assert f[0, 0] == 10.0 and f[1, 1] == 20.0  # measured cells keep their value
    assert f[3, 3] == 15.0  # the mean of its 4 x 4 block
    assert f[4, 4] == 2.0  # the partial block at the edge
    assert np.isnan(f[0, 5])  # a block with no ground point stays empty


def test_canopy_colours_by_height():
    from acr_map_generator.builds import canopy_colours

    c = canopy_colours(np.array([[np.nan, 0.2, 1.5, 5.0, 30.0]]))
    assert c[0, 0, 3] == 0 and c[0, 1, 3] == 0  # no data, grass: not drawn
    assert 0 < c[0, 2, 3] < c[0, 3, 3]  # a shrub fainter than a tree over the road threshold
    assert c[0, 4, 1] < c[0, 3, 1] < c[0, 2, 1]  # taller is darker


def test_cancel_stops_a_point_cloud_download(tmp_path, monkeypatch):
    """Not only between steps: the requests waiting are left, and the step is not a failed one."""
    from types import SimpleNamespace

    from acr_map_generator.core import copc

    asked = threading.Event()

    def get(url, params=None, headers=None, timeout=None):
        asked.set()
        time.sleep(3)
        return SimpleNamespace(status_code=206, content=bytes(100))

    monkeypatch.setattr("requests.get", get)
    reader = copc.Reader(merge_gap=-1, workers=2)
    step = SimpleNamespace(
        name="scenery",
        deps=(),
        optional=lambda st: True,
        run=lambda st: reader.chunks("u", tmp_path, [(i * 100, 100, 1) for i in range(50)]),
    )
    monkeypatch.setattr(
        pipeline, "_resolve", lambda s: SimpleNamespace(area=None, path=tmp_path / "p" / "s" / "s.toml")
    )
    monkeypatch.setattr(pipeline, "_closure", lambda targets: ["scenery"])
    monkeypatch.setattr(pipeline, "BY_NAME", {"scenery": step})
    monkeypatch.setattr(pipeline.manifest, "load", lambda area: {})
    monkeypatch.setattr(pipeline, "_fingerprint", lambda *a: "f")
    monkeypatch.setattr(pipeline, "_state", lambda *a: ("missing", ""))
    job = builds.BuildJob(["a"]).start()
    assert asked.wait(5)
    t0 = time.monotonic()
    job.cancel()
    job.wait(10)
    assert time.monotonic() - t0 < 1.5
    assert job.snapshot()["state"] == "cancelled" and not job.snapshot()["errors"]
