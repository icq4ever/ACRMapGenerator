"""IGN requests try again after a timeout or a dropped connection, not only after an error answer."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
import requests

from acr_map_generator.sources.imagery import ign_bdortho
from acr_map_generator.sources.terrain import ign_lidarhd


class _Resp:
    def __init__(self, content: bytes, ctype: str = "image/geotiff", status: int = 200):
        self.content, self.status_code, self.ok = content, status, status == 200
        self.headers = {"content-type": ctype}
        self.text = ""


def _geotiff() -> bytes:
    buf = BytesIO()
    with rasterio.open(buf, "w", driver="GTiff", width=2, height=2, count=1, dtype="float32") as dst:
        dst.write(np.full((1, 2, 2), 7.0, dtype=np.float32))
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)


def _flaky(monkeypatch, module, answer):
    calls = []

    def get(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ReadTimeout("slow")
        if len(calls) == 2:
            raise requests.ConnectionError("dropped")
        return answer

    monkeypatch.setattr(module.requests, "get", get)
    return calls


def test_wms_tile_retries_after_timeout(monkeypatch):
    calls = _flaky(monkeypatch, ign_lidarhd, _Resp(_geotiff()))
    tile = ign_lidarhd._get_tile(0, 0, 1, 1, 2, 2, "LAYER", "EPSG:2154")
    assert len(calls) == 3 and float(tile[0, 0]) == 7.0


def test_wms_tile_gives_up_after_four_timeouts(monkeypatch):
    def get(*a, **k):
        raise requests.ReadTimeout("slow")

    monkeypatch.setattr(ign_lidarhd.requests, "get", get)
    with pytest.raises(RuntimeError, match="after 4 tries"):
        ign_lidarhd._get_tile(0, 0, 1, 1, 2, 2, "LAYER", "EPSG:2154")


def test_bdortho_retries_after_timeout(monkeypatch):
    calls = _flaky(monkeypatch, ign_bdortho, _Resp(b"jpeg", "image/jpeg"))
    assert ign_bdortho.IgnBdOrtho().fetch_jpeg((0, 0, 1, 1), 2) == b"jpeg"
    assert len(calls) == 3


def test_copc_reader_retries_after_timeout(monkeypatch, tmp_path):
    from acr_map_generator.core import copc

    calls = _flaky(monkeypatch, copc, _Resp(b"chunk", "application/octet-stream"))
    assert copc.Reader().get("https://example.invalid/a.copc.laz", tmp_path, store=False) == b"chunk"
    assert len(calls) == 3


def _timeouts_then(monkeypatch, module, answer, n=2):
    """requests.get raising ReadTimeout n times, then the answer; the timeouts passed and the pauses made."""
    seen = {"timeouts": [], "sleeps": []}

    def get(*a, **k):
        seen["timeouts"].append(k.get("timeout"))
        if len(seen["timeouts"]) <= n:
            raise requests.ReadTimeout("no answer")
        return answer

    monkeypatch.setattr(module.requests, "get", get)
    monkeypatch.setattr("time.sleep", lambda s: seen["sleeps"].append(s))
    return seen


def test_a_wms_request_with_no_answer_is_asked_again_at_once(monkeypatch):
    """The Géoplateforme sometimes never answers one request: not 120 s for it, nor a pause before the next try."""
    seen = _timeouts_then(monkeypatch, ign_lidarhd, _Resp(_geotiff()))
    ign_lidarhd._get_tile(0, 0, 1, 1, 2, 2, "LAYER", "EPSG:2154")
    assert seen["timeouts"] == [(10, r) for r in ign_lidarhd.WMS_READS[:3]] and ign_lidarhd.WMS_READS[0] <= 30
    assert seen["sleeps"] == []
    seen = _timeouts_then(monkeypatch, ign_bdortho, _Resp(b"jpeg", "image/jpeg"))
    assert ign_bdortho.IgnBdOrtho().fetch_jpeg((0, 0, 1, 1), 2) == b"jpeg"
    assert seen["timeouts"] == [(10, r) for r in ign_bdortho.WMS_READS[:3]] and ign_bdortho.WMS_READS[0] <= 30
    assert seen["sleeps"] == []


def test_a_copc_range_with_no_answer_is_asked_again_at_once(monkeypatch, tmp_path):
    from acr_map_generator.core import copc

    seen = _timeouts_then(monkeypatch, copc, _Resp(b"chunk", "application/octet-stream"))
    assert copc.Reader().get("https://example.invalid/a.copc.laz", tmp_path, store=False) == b"chunk"
    assert seen["timeouts"] == [(10, r) for r in copc.READS[:3]] and copc.READS[0] <= 30
    assert seen["sleeps"] == []  # gap 0: no wait between requests either


def test_a_slow_render_still_has_a_long_try():
    """A busy server may take over 20 s to render a WMS image: the later tries wait as long as before (120 s)."""
    from acr_map_generator.core import copc

    for reads in (ign_lidarhd.WMS_READS, ign_bdortho.WMS_READS, copc.READS):
        assert reads[0] <= 30 and max(reads) >= 120


def test_a_dropped_connection_or_a_busy_server_still_waits_before_the_next_try(monkeypatch, tmp_path):
    from acr_map_generator.core import copc

    sleeps = []
    answers = [
        requests.ConnectionError("dropped"),
        _Resp(b"", "text/html", 429),
        _Resp(b"chunk", "application/octet-stream"),
    ]

    def get(*a, **k):
        x = answers.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    monkeypatch.setattr(copc.requests, "get", get)
    # a clock that only the sleeps move
    clock = SimpleNamespace(monotonic=lambda: float(sum(sleeps)), sleep=sleeps.append)
    monkeypatch.setattr(copc, "time", clock)
    assert copc.Reader().get("https://example.invalid/a.copc.laz", tmp_path, store=False) == b"chunk"
    assert sleeps[0] == 5 and sum(sleeps) == 10  # one dropped, then the first pause for too many requests
