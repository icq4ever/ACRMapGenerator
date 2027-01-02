"""One install at a time on a builder work folder: the app's windows and its remote mode (remote/) are processes of their
own, and an install rewrites the specs, the containers and the menu tables the others read."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Self

BUSY = (
    "another install is running on the PC with the game (the app's window, or its remote mode): wait until it is done"
)


class FileLock:
    """A lock between processes, and threads, held by an open file: the system lets it go once every process that has it
    open ended, however it did."""

    def __init__(self, path: Path, busy: str, wait: float = 0.0):
        self.path = path
        self._busy = busy
        self._wait = wait
        self._held: int | None = None  # a file descriptor; on Windows a handle

    def acquire(self) -> None:
        """Take the lock; held for longer than `wait` seconds, raise RuntimeError(busy)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        until = time.monotonic() + self._wait
        while True:
            try:
                self._held = _open(self.path)
                return
            except OSError:
                if time.monotonic() >= until:
                    raise RuntimeError(self._busy) from None
                time.sleep(0.02)

    def release(self) -> None:
        if self._held is not None:
            _close(self._held)
            self._held = None

    def popen(self, args: list[str], **kwargs) -> subprocess.Popen:
        """Start a process that holds the lock too, until it ends. Not those it starts: some of .NET's stay for long."""
        if sys.platform != "win32":
            return subprocess.Popen(args, pass_fds=() if self._held is None else (self._held,), **kwargs)
        proc = subprocess.Popen(args, **kwargs)
        if self._held is not None:
            import _winapi

            try:
                me = _winapi.GetCurrentProcess()
                _winapi.DuplicateHandle(me, self._held, int(proc._handle), 0, False, _winapi.DUPLICATE_SAME_ACCESS)
            except OSError:  # it has ended already
                pass
        return proc

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


class WorkLock(FileLock):
    def __init__(self, work: Path):
        # the wait: on Windows an antivirus looking at the file holds it for a moment
        super().__init__(Path(work) / "acr" / "install" / "app.lock", BUSY, wait=0.5)


if sys.platform == "win32":
    import _winapi

    OPEN_ALWAYS = 4

    def _open(path: Path) -> int:
        """Open and shared with no one: a second open fails."""
        access = _winapi.GENERIC_READ | _winapi.GENERIC_WRITE
        return _winapi.CreateFile(str(path), access, 0, 0, OPEN_ALWAYS, 0, 0)

    _close = _winapi.CloseHandle
else:
    import fcntl

    def _open(path: Path) -> int:
        fd = os.open(path, os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise
        return fd

    _close = os.close
