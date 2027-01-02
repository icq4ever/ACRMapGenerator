"""Reading COPC (Cloud Optimized Point Cloud) files over HTTP: only the points near a line, for any point cloud
provider that serves COPC.LAZ (IGN LiDAR HD in France; swisstopo, NRCan and others elsewhere).

A COPC file keeps its points in an octree of compressed chunks with an index, and the server answers HTTP Range
requests, so only the chunks within a band of the line are read. Requests are spaced `gap` s apart (a provider's
server limit), up to `workers` of them waiting for their answers at once, neighbouring chunks are merged into one
request (further apart where the requests are spaced and the connection is fast), and every chunk is cached on disk on
its own (a line moved reads the chunks it read before from the disk, and asks only for the others).

Points are read as LAS point formats 6 to 10: the first 30 bytes, which they share (x, y, z, intensity, returns,
classification), whatever comes after (RGB, NIR, waveform). Classes follow ASPRS: 2 is ground.
"""

from __future__ import annotations

import hashlib
import json
import queue
import struct
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import lazrs
import numpy as np
import requests

from ..job import check_cancelled
from .registry import USER_AGENT

MERGE_GAP = 256 * 1024  # bytes: chunks closer than this are fetched in one request
# Where the requests are spaced, reading on to a chunk further away can cost less than the next request's turn. What
# lies between is thrown away: no more than the last of these (bytes), for the server's sake.
WIDER_GAPS = tuple(n * 1024 * 1024 for n in (0.5, 1, 2))
LONGEST = 32 * 1024 * 1024  # bytes: a request is not made longer than this to reach a chunk beyond merge_gap
PATIENCE = 60  # s a request is asked again while the server says they are too many
SPEED_BYTES = 256 * 1024  # an answer shorter than this does not tell the connection's speed
HEAD_BYTES = 65536  # header and VLRs (COPC info, LAZ VLR) fit in this
# A server (the Géoplateforme) sometimes never answers a request (about 1 in 10 at times) while the same one asked again comes
# at once: a request with no byte for this long is asked again straight away, not after 120 s.
READS = (15, 15, 60, 120)  # the read timeout of each try (s): a range begins in about 1 s; later tries wait longer
KEPT_DAYS = 30  # a list of files kept on disk is asked for again after that: for those published since


def _point_dtype(record_len: int) -> np.dtype:
    """LAS point formats 6-10: their common first 30 bytes, the rest of a record_len-byte record skipped."""
    base = [
        ("X", "<i4", 0),
        ("Y", "<i4", 4),
        ("Z", "<i4", 8),
        ("intensity", "<u2", 12),
        ("returns", "u1", 14),  # return number (low 4 bits), number of returns (high 4 bits)
        ("classification", "u1", 16),
    ]
    return np.dtype(
        {"names": [n for n, _, _ in base], "formats": [f for _, f, _ in base], "offsets": [o for *_, o in base],
         "itemsize": record_len}
    )  # fmt: skip


@dataclass
class Points:
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    intensity: np.ndarray
    classification: np.ndarray
    last_return: np.ndarray  # bool

    @staticmethod
    def concat(parts: list[Points]) -> Points:
        if not parts:
            e = np.empty(0)
            return Points(e, e, e, e.astype(np.uint16), e.astype(np.uint8), e.astype(bool))
        return Points(*(np.concatenate([getattr(p, f) for p in parts]) for f in Points.__dataclass_fields__))


def _path(cache: Path, url: str, rng: tuple[int, int] | None = None, params: dict | None = None) -> Path:
    key = hashlib.sha1(repr((url, rng, sorted((params or {}).items()))).encode()).hexdigest()
    return cache / f"{key}.bin"


def _put(f: Path, data: bytes) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(f)


def _has_files(listing: bytes) -> bool:
    """Whether a provider's list of files (GeoJSON) has any. ValueError: it is no such list (a server's error text)."""
    try:
        return bool(json.loads(listing)["features"])
    except (KeyError, TypeError):
        raise ValueError("no list of files") from None


def _merge(chunks: list[tuple[int, int, int]], gap: int, wide: float = 0) -> list[list[int]]:
    """Byte ranges [a, b) covering the chunks (offset, size, count; sorted), neighbours within `gap` in one, and those
    within `wide` while the range is no longer than LONGEST."""
    merged: list[list[int]] = []
    for no, size, _count in chunks:
        apart = no - merged[-1][1] if merged else 0
        if merged and (apart <= gap or (wide and apart <= wide and no + size - merged[-1][0] <= LONGEST)):
            merged[-1][1] = max(merged[-1][1], no + size)
        else:
            merged.append([no, no + size])
    return merged


@dataclass
class Got:
    data: dict[int, bytes]  # chunk offset -> its bytes
    requests: int
    bytes: int
    cached: int  # chunks read from the disk


class Reader:
    """COPC reading for one server: `gap` s at least from one request to the next, whether or not the one before has
    been answered (`workers` at most at once), chunks within `merge_gap` bytes in one, or further apart (_ranges).
    `address`: a file's listed address -> the one its parts are asked for at; what is kept on disk goes by the listed one,
    so nothing is downloaded again."""

    def __init__(
        self,
        gap: float = 0.0,
        merge_gap: int = MERGE_GAP,
        workers: int = 1,
        address: Callable[[str], str] = lambda listed: listed,
    ) -> None:
        self.gap, self.merge_gap, self.workers, self.address = gap, merge_gap, workers, address
        self._lock = threading.Lock()
        self._next = 0.0  # no request before this (time.monotonic)
        self._paused = float("-inf")  # when the last pause began
        self._answers: deque[tuple[int, float]] = deque(maxlen=16)  # the last ones: bytes, s from the first to the last

    def _turn(self) -> float:
        """Wait for this request's turn, and return when it came."""
        while True:
            check_cancelled()
            with self._lock:
                now = time.monotonic()
                wait = self._next - now
                if wait <= 0:
                    self._next = now + self.gap
                    return now
            time.sleep(min(wait, 0.25))

    def _ranges(self, chunks: list[tuple[int, int, int]]) -> list[list[int]]:
        """The byte ranges to ask for: chunks further apart than `merge_gap` in one where that ends sooner, by the
        longer of the requests' turns and the bytes at the speed of the last answers. That speed is one answer's, and
        `workers` come at once: far from the server each is slow, but not all of them together. On a slow connection
        they share it, so each one's speed falls and the next file is read in narrower ranges again."""
        narrow = _merge(chunks, self.merge_gap)
        with self._lock:
            size, seconds = (sum(v) for v in zip(*self._answers)) if self._answers else (0, 0.0)
        if not self.gap or not size:
            return narrow

        def lasts(ranges: list[list[int]]) -> float:
            return max(len(ranges) * self.gap, sum(b - a for a, b in ranges) * seconds / size / self.workers)

        return min([narrow, *(_merge(chunks, self.merge_gap, wide) for wide in WIDER_GAPS)], key=lasts)

    def _pause(self, seconds: float, asked: float) -> None:
        """No request at all for a while: the server says they are too many. Not again for a request that was `asked`
        before the last pause began: the pause was for it too."""
        with self._lock:
            if asked > self._paused:
                self._paused = time.monotonic()
                self._next = max(self._next, self._paused + seconds)

    def get(
        self, url: str, cache: Path, rng: tuple[int, int] | None = None, params: dict | None = None, store: bool = True
    ) -> bytes:
        """GET (a byte range of) url, cached under cache/ (unless not `store`); never faster than one request per
        `gap` s. With params it is a list of the provider's files: _listing."""
        f = _path(cache, url, rng, params)
        if params:
            return self._listing(url, f, params)
        if f.exists():
            return f.read_bytes()
        data = self._ask(url, rng)
        if store:
            _put(f, data)
        return data

    def _listing(self, url: str, f: Path, params: dict) -> bytes:
        """A list of files, kept in f for KEPT_DAYS: points do not change, but files are published later. One that is
        empty or cannot be read is not kept, and asked for again where it is there. Without a good answer the kept
        one serves, however old."""
        had = f.read_bytes() if f.exists() else None
        if had is not None:
            try:
                had = had if _has_files(had) else None
            except ValueError:
                had = None
            if had and time.time() - f.stat().st_mtime < KEPT_DAYS * 86400:
                return had
        try:
            data = self._ask(url, params=params)
            good = _has_files(data)
        except (RuntimeError, ValueError) as e:
            if had:
                return had
            if isinstance(e, ValueError):
                raise RuntimeError(f"the server's list of point cloud files cannot be read, try again: {url}") from None
            raise
        if good:
            _put(f, data)
        return data if good or not had else had

    def _ask(self, url: str, rng: tuple[int, int] | None = None, params: dict | None = None) -> bytes:
        """The server's answer, asked for again where none comes."""
        headers = {"User-Agent": USER_AGENT}
        if rng:
            headers["Range"] = f"bytes={rng[0]}-{rng[1] - 1}"
        url = self.address(url)
        r, err = None, None
        attempt, refused, since = 0, 0, 0.0  # failed tries; "too many requests" in a row, and since when
        while attempt < len(READS):
            asked = self._turn()
            try:
                r = requests.get(url, params=params, headers=headers, timeout=(10, READS[attempt]))
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as e:
                r, err = None, e
            if r is not None and r.status_code in (200, 206):
                if self.gap and len(r.content) >= SPEED_BYTES:
                    with self._lock:
                        self._answers.append((len(r.content), time.monotonic() - asked - r.elapsed.total_seconds()))
                break
            if r is not None and r.status_code == 429:
                since = since if refused else asked
                if asked - since >= PATIENCE:
                    break
                refused += 1
                self._pause(5 * min(refused, 3), asked)  # the others too
                continue
            attempt, refused = attempt + 1, 0
            if isinstance(err, requests.Timeout) and r is None:
                continue  # no answer: asked again at once (still `gap` s after the last)
            time.sleep(5 * attempt)  # a dropped connection or a server hiccup
        if r is None or r.status_code not in (200, 206):
            status = r.status_code if r is not None else repr(err)
            raise RuntimeError(f"point cloud request failed ({status}): {url}")
        return r.content

    def _each(self, url: str, cache: Path, ranges: list[tuple[int, int]]) -> Iterator[tuple[tuple[int, int], bytes]]:
        """Each byte range and its bytes as they come, `workers` asked for at once; the first error is raised, and no
        more are asked for. Daemon threads, not a ThreadPoolExecutor: Python waits for that one's at its end, so the
        app closed while one waits for its answer would stay."""
        todo: queue.SimpleQueue = queue.SimpleQueue()
        done: queue.SimpleQueue = queue.SimpleQueue()
        stop = threading.Event()
        for rng in ranges:
            todo.put(rng)

        def work() -> None:
            while not stop.is_set():
                try:
                    rng = todo.get_nowait()
                except queue.Empty:
                    return
                try:
                    done.put((rng, self.get(url, cache, rng, store=False), None))
                except Exception as e:  # noqa: BLE001 - raised where the ranges are asked for
                    stop.set()  # no more are asked for
                    done.put((rng, b"", e))

        for _ in range(min(self.workers, len(ranges))):
            threading.Thread(target=work, name="acrmg-copc", daemon=True).start()
        try:
            for _ in ranges:
                while True:
                    check_cancelled()
                    try:
                        rng, blob, err = done.get(timeout=0.25)
                        break
                    except queue.Empty:
                        pass
                if err is not None:
                    raise err
                yield rng, blob
        finally:
            stop.set()

    def chunks(self, url: str, cache: Path, need: list[tuple[int, int, int]]) -> Got:
        """The chunks' bytes: each from the disk when it was read before, the others in as few requests as they merge
        into, then kept on the disk one by one. A cache from before (one file per merged request) is read too, and
        split."""
        data: dict[int, bytes] = {}
        for a, b in _merge(need, self.merge_gap):  # the requests as they were made before chunks were kept one by one
            f = _path(cache, url, (a, b))
            if f.exists() and not any((no, no + size) == (a, b) for no, size, _count in need):  # one chunk: as it is
                blob = f.read_bytes()
                for no, size, _count in need:
                    if a <= no and no + size <= b:
                        data[no] = blob[no - a : no - a + size]
                        _put(_path(cache, url, (no, no + size)), data[no])
                f.unlink()
        for no, size, _count in need:
            f = _path(cache, url, (no, no + size))
            if no not in data and f.exists():
                data[no] = f.read_bytes()
        cached = len(data)
        todo = [c for c in need if c[0] not in data]
        merged = self._ranges(todo)
        for (a, b), blob in self._each(url, cache, [(a, b) for a, b in merged]):
            for no, size, _count in todo:
                if a <= no and no + size <= b:
                    data[no] = blob[no - a : no - a + size]
                    _put(_path(cache, url, (no, no + size)), data[no])
        return Got(data, len(merged), int(sum(b - a for a, b in merged)), cached)

    def read_near(self, url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The file's points whose octree chunk lies within `band` m of any of the points (in the file's CRS, a line
        sampled every few metres), and what it cost."""
        head = self.get(url, cache, (0, HEAD_BYTES))
        hdr_size = struct.unpack_from("<H", head, 94)[0]
        n_vlr = struct.unpack_from("<I", head, 100)[0]
        fmt = head[104] & 0x3F
        record_len = struct.unpack_from("<H", head, 105)[0]
        if not 6 <= fmt <= 10:
            raise ValueError(f"point format {fmt} (COPC has 6 to 8): {url}")
        scale = np.array(struct.unpack_from("<3d", head, 131))
        offset = np.array(struct.unpack_from("<3d", head, 155))
        pos, laszip, info = hdr_size, None, None
        for _ in range(n_vlr):
            user = head[pos + 2 : pos + 18].rstrip(b"\0").decode()
            rid, length = struct.unpack_from("<HH", head, pos + 18)
            body = head[pos + 54 : pos + 54 + length]
            if user == "laszip encoded" and rid == 22204:
                laszip = body
            elif user == "copc" and rid == 1:
                info = struct.unpack_from("<5dQQ", body, 0)
            pos += 54 + length
        if laszip is None or info is None:
            raise ValueError(f"not a COPC file: {url}")
        cx, cy, _cz, half, _spacing, root_off, root_size = info
        nodes, pages = [], [(root_off, root_size)]
        while pages:
            o, n = pages.pop()
            page = self.get(url, cache, (o, o + n))
            for i in range(n // 32):
                d, x, y, _z, no, size, count = struct.unpack_from("<4iQii", page, 32 * i)
                if count == -1:
                    pages.append((no, size))
                elif count > 0:
                    nodes.append((d, x, y, no, size, count))
        need = []  # chunks whose square comes within `band` of the points
        for d, x, y, no, size, count in nodes:
            w = 2 * half / (1 << d)
            x0, y0 = cx - half + x * w, cy - half + y * w
            dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - (x0 + w)), 0)
            dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - (y0 + w)), 0)
            if (np.hypot(dx, dy) <= band).any():
                need.append((no, size, count))
        need.sort()
        got = self.chunks(url, cache, need)
        dtype = _point_dtype(record_len)
        parts = []
        for no, size, count in need:
            out = bytearray(count * record_len)
            lazrs.decompress_points_with_chunk_table(got.data[no], laszip, out, [(count, size)])
            p = np.frombuffer(bytes(out), dtype=dtype)
            r = p["returns"]
            parts.append(
                Points(
                    p["X"] * scale[0] + offset[0],
                    p["Y"] * scale[1] + offset[1],
                    p["Z"] * scale[2] + offset[2],
                    p["intensity"].copy(),
                    p["classification"].copy(),
                    (r & 0x0F) == (r >> 4),
                )
            )
        cost = {"chunks": len(need), "requests": got.requests, "bytes": got.bytes, "cached": got.cached}
        return Points.concat(parts), cost
