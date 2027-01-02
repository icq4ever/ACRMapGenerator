"""Fetch (step 1): what a stage's data covers for its line as it is now."""

import json

from acr_map_generator import builds, pipeline
from acr_map_generator.builds import map_views
from acr_map_generator.core import route_store
from acr_map_generator.core.stage import load_stage


def test_fetch_view_none_then_current_then_the_stretch_moved(example_location, monkeypatch):
    folder = example_location("ss1")
    line = route_store.read_line(folder)
    # no data yet: the whole line is missing
    v = builds.fetch_view("x_t", line)
    assert v["state"] == "none" and len(v["missing"]) == 1

    # the data fetched around this line: nothing missing
    st = load_stage("x_t")
    reach = st.area.data_dir / "reach" / "reach.geojson"
    reach.parent.mkdir(parents=True, exist_ok=True)
    coords = [list(p) for p in st.reach]
    reach.write_text(json.dumps({"features": [{"geometry": {"coordinates": coords}}]}), encoding="utf-8")
    monkeypatch.setattr(pipeline, "status", lambda s: [{"step": n, "state": "ok"} for n in pipeline.FETCH_STEPS])
    v = builds.fetch_view("x_t", line)
    assert (v["state"], v["missing"], v["todo"]) == ("current", [], [])
    assert [r["step"] for r in v["steps"]] == list(pipeline.FETCH_STEPS)
    assert v["have"] == list(pipeline.FETCH_STEPS)  # what the views are made from

    # the trees and buildings: never found is to fetch, out of date is the build's
    for how, todo in (("missing", ["scenery"]), ("stale", [])):
        rows = [{"step": n, "state": how if n == "scenery" else "ok"} for n in pipeline.FETCH_STEPS]
        monkeypatch.setattr(pipeline, "status", lambda s, rows=rows: rows)
        assert builds.fetch_view("x_t", line)["todo"] == todo
    monkeypatch.setattr(pipeline, "status", lambda s: [{"step": n, "state": "ok"} for n in pipeline.FETCH_STEPS])

    # a stretch moved about 25 m (not saved yet): that stretch has no data
    moved = [(lon + (0.0003 if 100 <= i < 120 else 0.0), lat) for i, (lon, lat) in enumerate(line)]
    v = builds.fetch_view("x_t", moved)
    assert v["state"] == "update" and v["missing"]
    assert all(len(seg) > 1 for seg in v["missing"])


def test_the_road_photos_a_server_left_out_can_be_fetched_again(example_location, monkeypatch):
    folder = example_location("ss1")
    line = route_store.read_line(folder)
    st = load_stage("x_t")
    reach = st.area.kind_dir("reach") / "reach.geojson"
    coords = [list(p) for p in st.reach]
    reach.write_text(json.dumps({"features": [{"geometry": {"coordinates": coords}}]}), encoding="utf-8")
    rows = [
        {"step": n, "state": "stale", "waiting": True} if n == "road_photos" else {"step": n, "state": "ok"}
        for n in pipeline.FETCH_STEPS
    ]
    monkeypatch.setattr(pipeline, "status", lambda s: rows)
    v = builds.fetch_view("x_t", line)
    assert (v["state"], v["todo"], v["can_fetch"]) == ("current", [], True) and v["road_photos_failed"]["title"]
    # not while the same server is known to be down: the Fetch would ask it for the imagery first
    monkeypatch.setattr(map_views, "_imagery_fallback_view", lambda st: {"failed": "ign_bdortho", "made": "sentinel2"})
    v = builds.fetch_view("x_t", line)
    assert v["state"] == "current" and "can_fetch" not in v and "road_photos_failed" not in v


def test_fetch_runs_the_data_steps_and_the_centre_line_only():
    names = pipeline._closure(list(pipeline.FETCH_STEPS))
    assert set(names) == set(pipeline.FETCH_STEPS) and "centreline" in names
    assert not {"surface", "package", "stage_ir"} & set(names)


def test_providers_load_once_for_every_thread(monkeypatch):
    # the app calls from several threads: none may see the providers half registered
    import threading

    from acr_map_generator.core import registry

    monkeypatch.setattr(registry, "_loaded", False)
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(len(registry.providers("terrain")))) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert seen and min(seen) > 0


def test_tiles_of_an_earlier_line_are_kept_for_the_map(tmp_path):
    from acr_map_generator.process.corridor import kept_tiles

    for n in ("tile_1_2.tif", "tile_3_4.tif", "tile_x.tif", "other.tif"):
        (tmp_path / n).write_bytes(b"")
    now = [{"file": "tile_1_2.tif", "ix": 1, "iy": 2}]
    assert kept_tiles(tmp_path, "tile_", now) == [{"file": "tile_3_4.tif", "ix": 3, "iy": 4}]


def test_a_point_cloud_tile_written_again_keeps_what_it_held(tmp_path):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from acr_map_generator.process.pointcloud import _keep_old

    def write(f, v):
        with rasterio.open(
            f, "w", driver="GTiff", width=2, height=1, count=1, dtype="float32", transform=from_origin(0, 1, 1, 1)
        ) as d:
            d.write(np.array([v], np.float32), 1)

    def read(f):
        with rasterio.open(f) as r:
            return r.read(1)[0].tolist()

    f, old = tmp_path / "int_0_0.tif", tmp_path / "old_int_0_0.tif"
    _keep_old(f, old)  # nothing there yet: nothing kept
    assert not old.exists()
    write(f, [1.0, np.nan])
    _keep_old(f, old)
    assert read(old)[0] == 1.0
    write(f, [np.nan, 2.0])  # the next line's
    _keep_old(f, old)
    assert read(old) == [1.0, 2.0]  # both earlier lines'


def test_point_cloud_chunks_read_before_are_not_asked_again(tmp_path, monkeypatch):
    from acr_map_generator.core import copc

    blob = bytes(range(256)) * 40  # the file: 10240 bytes
    asked = []

    class R:
        status_code = 206

        def __init__(self, a, b):
            self.content = blob[a:b]

    def get(url, params=None, headers=None, timeout=None):
        a, b = (int(v) for v in headers["Range"][6:].split("-"))
        asked.append((a, b + 1))
        return R(a, b + 1)

    monkeypatch.setattr(copc.requests, "get", get)
    reader = copc.Reader(gap=0, merge_gap=0)
    first = [(0, 100, 1), (100, 50, 1), (1000, 200, 1)]
    got = reader.chunks("u", tmp_path, first)
    assert asked == [(0, 150), (1000, 1200)] and got.cached == 0
    assert got.data[100] == blob[100:150] and got.data[1000] == blob[1000:1200]
    asked.clear()
    moved = [(100, 50, 1), (150, 50, 1), (1000, 200, 1)]  # the line moved: one chunk new
    got = reader.chunks("u", tmp_path, moved)
    assert asked == [(150, 200)] and got.cached == 2
    assert got.data[150] == blob[150:200]


def test_point_cloud_cache_of_merged_requests_is_split(tmp_path, monkeypatch):
    from acr_map_generator.core import copc

    blob = bytes(range(200))
    copc._put(copc._path(tmp_path, "u", (0, 150)), blob[:150])  # as cached before: one file for the request
    monkeypatch.setattr(copc.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    got = copc.Reader(merge_gap=0).chunks("u", tmp_path, [(0, 100, 1), (100, 50, 1)])
    assert got.cached == 2 and got.data[100] == blob[100:150]
    assert not copc._path(tmp_path, "u", (0, 150)).exists() and copc._path(tmp_path, "u", (100, 150)).exists()


class _Server:
    """Answers byte ranges of `blob` after `slow` s; when each request came, and how many waited at once."""

    def __init__(self, blob: bytes, slow: float, busy: tuple[int, ...] = ()):
        import threading

        self.blob, self.slow, self.busy = blob, slow, busy
        self.came: list[float] = []
        self.now = self.most = 0
        self.lock = threading.Lock()

    def get(self, url, params=None, headers=None, timeout=None):
        import time
        from types import SimpleNamespace

        with self.lock:
            n = len(self.came)
            self.came.append(time.monotonic())
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(self.slow)
        with self.lock:
            self.now -= 1
        if n in self.busy:
            return SimpleNamespace(status_code=429, content=b"")
        a, b = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        return SimpleNamespace(status_code=206, content=self.blob[a : b + 1])


def test_point_cloud_requests_do_not_wait_for_the_one_before(tmp_path, monkeypatch):
    """Spaced as the server asks, a slow answer does not hold up the next request; no more than `workers` wait."""
    from acr_map_generator.core import copc

    blob = bytes(range(200)) * 5
    need = [(i * 100, 100, 1) for i in range(10)]
    server = _Server(blob, slow=0.4)
    monkeypatch.setattr("requests.get", server.get)
    got = copc.Reader(gap=0.05, merge_gap=-1, workers=4).chunks("u", tmp_path, need)
    assert got.data == {no: blob[no : no + size] for no, size, _ in need} and got.requests == 10
    assert min(b - a for a, b in zip(server.came, server.came[1:])) > 0.045
    assert server.most == 4
    again = copc.Reader(workers=4).chunks("u", tmp_path, need)
    assert again.data == got.data and again.cached == 10  # all kept on the disk


def test_too_many_requests_holds_them_all(tmp_path, monkeypatch):
    from acr_map_generator.core import copc

    reader = copc.Reader(gap=0.01, merge_gap=-1, workers=3)
    held = []
    monkeypatch.setattr(reader, "_pause", held.append)
    server = _Server(bytes(500), slow=0.0, busy=(1,))
    monkeypatch.setattr("requests.get", server.get)
    got = reader.chunks("u", tmp_path, [(i * 100, 100, 1) for i in range(5)])
    assert held == [5] and len(got.data) == 5 and len(server.came) == 6  # the refused one asked again


def test_a_pause_is_for_every_request(monkeypatch):
    import time

    from acr_map_generator.core import copc

    reader = copc.Reader()
    reader._pause(0.2)
    t0 = time.monotonic()
    reader._turn()
    assert time.monotonic() - t0 >= 0.19


def test_a_failed_request_stops_the_rest(tmp_path, monkeypatch):
    import pytest

    from acr_map_generator.core import copc

    reader = copc.Reader(merge_gap=-1, workers=2)
    asked = []

    def get(url, cache, rng, store):
        asked.append(rng)
        raise RuntimeError("point cloud request failed")

    monkeypatch.setattr(reader, "get", get)
    with pytest.raises(RuntimeError):
        reader.chunks("u", tmp_path, [(i * 100, 100, 1) for i in range(200)])
    assert len(asked) < 200
