"""process/pointcloud.fetch_for_scenery: the files the scenery step will read, downloaded with the rest (no network)."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.core import copc
from acr_map_generator.process import pointcloud as pc
from acr_map_generator.process.pointcloud import MARGIN, PAD


class _Whole:
    """A provider that downloads whole files: two tiles, the second 250 m off the line."""

    def __init__(self):
        self.asked = []

    def tiles(self, bbox, cache):
        return [{"url": "near"}, {"url": "far"}]

    def download(self, url, pts, band, cache):
        self.asked.append((url, band))
        return url == "near" or band >= 250


def _stage(**cfg):
    sc = {"enabled": True, "trees": True, "max_distance_m": 150.0, "far_trees_m": 0.0, **cfg}
    return SimpleNamespace(config=SimpleNamespace(scenery=SimpleNamespace(**sc)))


def test_the_band_reaches_the_far_trees():
    line = np.array([[0.0, 0.0], [100.0, 0.0]])
    p = _Whole()
    assert pc.fetch_for_scenery(_stage(), p, line, None) == 1  # no far trees: out to max_distance_m
    assert p.asked[0][1] == pc.SCENERY_SLACK + 150.0 + MARGIN + PAD
    p = _Whole()
    assert pc.fetch_for_scenery(_stage(far_trees_m=240.0), p, line, None) == 2  # out to far_trees_m
    assert p.asked[0][1] == pc.SCENERY_SLACK + 240.0 + MARGIN + PAD
    p = _Whole()
    pc.fetch_for_scenery(_stage(far_trees_m=240.0, trees=False), p, line, None)  # no trees: none far
    assert p.asked[0][1] == pc.SCENERY_SLACK + 150.0 + MARGIN + PAD


def test_nothing_without_scenery_or_whole_files():
    line = np.array([[0.0, 0.0], [100.0, 0.0]])
    assert pc.fetch_for_scenery(_stage(enabled=False), _Whole(), line, None) == 0
    copc = SimpleNamespace(tiles=lambda bbox, cache: [{"url": "x"}])  # reads chunks over HTTP: no download
    assert pc.fetch_for_scenery(_stage(), copc, line, None) == 0


MB = 1024 * 1024


def _lasts(ranges, gap, speed):
    return max(len(ranges) * gap, sum(b - a for a, b in ranges) / speed)


@pytest.mark.parametrize("speed", [MB // 4, MB, 2 * MB, 10 * MB, 50 * MB])
@pytest.mark.parametrize(("size", "hole"), [(MB, 800 * 1024), (300 * 1024, MB), (MB, 2 * MB)])
def test_chunks_are_read_in_wider_requests_only_where_that_ends_sooner(speed, size, hole):
    chunks = [(i * (size + hole), size, 1) for i in range(20)]
    narrow = copc._merge(chunks, copc.MERGE_GAP)
    reader = copc.Reader(gap=1.1)
    assert reader._ranges(chunks) == narrow  # the speed is not known yet
    reader._answers.append((speed, 1.0))
    ranges = reader._ranges(chunks)
    assert _lasts(ranges, 1.1, speed) <= _lasts(narrow, 1.1, speed)
    if speed == 50 * MB:
        assert len(ranges) < 5
    if speed == MB // 4:
        assert ranges == narrow
    free = copc.Reader()  # requests not spaced
    free._answers.append((speed, 1.0))
    assert free._ranges(chunks) == narrow


def test_several_answers_at_once_are_counted():
    """Far from the server (Korea to IGN) one answer comes at 0.7 MB/s, but six come at once."""
    chunks = [(i * 2 * MB, MB, 1) for i in range(20)]
    narrow = copc._merge(chunks, copc.MERGE_GAP)
    far, slow = copc.Reader(gap=1.1, workers=6), copc.Reader(gap=1.1, workers=6)
    far._answers.append((7 * MB, 10.0))
    assert len(far._ranges(chunks)) < len(narrow)
    slow._answers.append((MB, 10.0))  # 0.6 MB/s, shared by the six
    assert slow._ranges(chunks) == narrow


def test_a_request_is_not_made_longer_without_end():
    far = 2 * MB
    chunks = [(i * (MB + far), MB, 1) for i in range(30)]
    ranges = copc._merge(chunks, copc.MERGE_GAP, copc.WIDER_GAPS[-1])
    assert 1 < len(ranges) < 30 and max(b - a for a, b in ranges) <= copc.LONGEST
    assert all(any(a <= no and no + size <= b for a, b in ranges) for no, size, _ in chunks)
    assert len(copc._merge(chunks, copc.MERGE_GAP)) == 30


def test_chunks_read_in_wide_requests_are_the_same_and_kept_one_by_one(tmp_path, monkeypatch):
    """The speed is learnt from the answers, from their first byte, short ones left out."""
    from datetime import timedelta

    blob = np.random.default_rng(1).integers(0, 256, 12 * MB, dtype=np.uint8).tobytes()
    asked = []

    def get(url, params=None, headers=None, timeout=None):
        a, b = (int(v) for v in headers["Range"].removeprefix("bytes=").split("-"))
        asked.append((a, b + 1))
        return SimpleNamespace(status_code=206, content=blob[a : b + 1], elapsed=timedelta(seconds=-10))

    monkeypatch.setattr("requests.get", get)
    reader = copc.Reader(gap=0.01)
    reader.chunks("u", tmp_path, [(0, 1000, 1)])
    assert not reader._answers
    reader.chunks("u", tmp_path, [(0, MB, 1)])
    assert [(n, round(s)) for n, s in reader._answers] == [(MB, 10)]
    reader._answers.clear()
    reader._answers.append((1000 * MB, 1.0))
    asked.clear()
    need = [(i * 3 * MB, MB, 1) for i in range(1, 4)]
    got = reader.chunks("u", tmp_path, need)
    assert asked == [(3 * MB, 10 * MB)] and got.requests == 1
    assert got.data == {no: blob[no : no + size] for no, size, _ in need}
    again = reader.chunks("u", tmp_path, need[1:])
    assert (again.requests, again.cached) == (0, 2)


def test_an_answer_cut_short_is_asked_again(tmp_path, monkeypatch):
    import requests

    answers = [requests.exceptions.ChunkedEncodingError("cut"), SimpleNamespace(status_code=206, content=b"whole")]

    def get(*_, **__):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr("requests.get", get)
    monkeypatch.setattr(copc.time, "sleep", lambda s: None)
    assert copc.Reader().get("u", tmp_path, (0, 5)) == b"whole"


def test_igns_files_are_read_at_the_partial_download_service_and_kept_by_their_listed_address(tmp_path, monkeypatch):
    from acr_map_generator.sources.pointcloud import ign_lidarhd_copc as ign

    asked = []

    def get(url, **_):
        asked.append(url)
        return SimpleNamespace(status_code=206, content=b"points")

    monkeypatch.setattr("requests.get", get)
    for listed in (
        "http://data.geopf.fr/telechargement/download/a.laz",
        "https://data.geopf.fr/telechargement/download/a.laz",
    ):
        assert ign._reader.get(listed, tmp_path, (0, 6)) == b"points"
        assert asked == ["https://data.geopf.fr/chunk/telechargement/download/a.laz"]
        assert copc._path(tmp_path, listed, (0, 6)).exists()  # as the files read before: not downloaded again
        assert ign._reader.get(listed, tmp_path, (0, 6)) == b"points" and len(asked) == 1
        asked.clear()


def test_igns_tile_list_is_asked_for_where_it_is(tmp_path, monkeypatch):
    from acr_map_generator.sources.pointcloud import ign_lidarhd_copc as ign

    asked = []
    answer = SimpleNamespace(status_code=200, content=b'{"features": []}')
    monkeypatch.setattr("requests.get", lambda url, **_: asked.append(url) or answer)
    ign._reader.get(ign.WFS_URL, tmp_path, params={"REQUEST": "GetFeature"})
    assert asked == [ign.WFS_URL]


def _refusing(monkeypatch, until):
    """A server that refuses every request before `until` (s), 0.1 s each, by a clock that only it and the sleeps
    move; the times it was asked at."""
    clock, asked = [1.0], []

    def sleep(s):
        clock[0] += s + 0.001

    def get(*_, **__):
        asked.append(clock[0])
        clock[0] += 0.1
        return SimpleNamespace(status_code=429 if clock[0] < until else 206, content=b"whole")

    monkeypatch.setattr(copc, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr("requests.get", get)
    return asked


def test_a_server_that_always_refuses_is_given_up_and_the_next_request_is_as_patient(tmp_path, monkeypatch):
    asked = _refusing(monkeypatch, float("inf"))
    reader = copc.Reader(gap=0.1)
    for _ in range(2):
        asked.clear()
        with pytest.raises(RuntimeError, match="429"):
            reader.get("u", tmp_path, (0, 5))
        assert len(asked) < 10 and copc.PATIENCE <= asked[-1] - asked[0] < copc.PATIENCE + 20


def test_a_server_that_refuses_for_a_while_is_waited_for(tmp_path, monkeypatch):
    _refusing(monkeypatch, 50)
    assert copc.Reader(gap=0.1).get("u", tmp_path, (0, 5)) == b"whole"


def test_one_pause_is_for_all_the_requests_asked_before_it(monkeypatch):
    clock = [1.0]
    monkeypatch.setattr(copc, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    reader = copc.Reader(gap=0.1)
    asked = [reader._turn()]
    clock[0] = 1.2
    asked.append(reader._turn())
    clock[0] = 1.5
    reader._pause(5, asked[0])
    clock[0] = 3.0
    reader._pause(5, asked[1])
    assert reader._next == 6.5


def test_a_cancelled_build_does_not_wait_for_the_end_of_a_pause(monkeypatch):
    from acr_map_generator import job

    clock, cancel = [1.0], threading.Event()

    def sleep(s):
        clock[0] += s
        cancel.set()

    monkeypatch.setattr(copc, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    reader = copc.Reader()
    reader._pause(5, 1.0)
    token = job._cancel_of.set(cancel)
    try:
        with pytest.raises(job.Cancelled):
            reader._turn()
        assert clock[0] < 2
    finally:
        job._cancel_of.reset(token)


def test_only_refusals_in_a_row_use_up_the_patience(tmp_path, monkeypatch):
    import requests

    clock, answers = [1.0], [429, None, 429, 206]

    def get(*_, **__):
        code = answers.pop(0)
        if code is None:
            clock[0] += 70  # a long download, cut
            raise requests.exceptions.ChunkedEncodingError("cut")
        return SimpleNamespace(status_code=code, content=b"whole")

    monkeypatch.setattr("requests.get", get)
    sleep = lambda s: clock.__setitem__(0, clock[0] + s)  # noqa: E731
    monkeypatch.setattr(copc, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    assert copc.Reader().get("u", tmp_path, (0, 5)) == b"whole"
