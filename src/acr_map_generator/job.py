"""A job the app runs in a background thread (a build, an install): its state, the stage and step it is on, how long it
took, and a cancel its work checks between steps, and in a long
download (check_cancelled). BuildJob (builds/build_job.py) and InstallJob (install/jobs.py) are ones."""

from __future__ import annotations

import contextvars
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from typing import Self

from .core.english import in_english


class Cancelled(Exception):
    """Raised by a job's work when it sees the job cancelled."""


_cancel_of: ContextVar[threading.Event | None] = ContextVar("acrmg_cancel", default=None)  # of this thread's job


def check_cancelled() -> None:
    """Raise Cancelled when the job this thread works for is cancelled; nothing outside a job (the command line).
    For a step's downloads, before it writes its results."""
    cancel = _cancel_of.get()
    if cancel is not None and cancel.is_set():
        raise Cancelled()


class Job:
    """A job's state: waiting, then running, then done, failed or cancelled. A job runs `_run` in its thread and adds
    what else the app shows of it to the snapshot (`_more`)."""

    thread_name = "acrmg-job"

    def __init__(self, log: Callable[[str], None] | None = None):
        out = log or (lambda line: None)
        self.log = lambda line: out(in_english(line))
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = "waiting"  # running, done, failed, cancelled
        self.stage: str | None = None
        self.step: str | None = None
        self.started = time.time()
        self.finished: float | None = None

    def start(self) -> Self:
        self.state = "running"
        self._thread = threading.Thread(
            target=contextvars.copy_context().run, args=(self._work,), name=self.thread_name, daemon=True
        )
        self._thread.start()
        return self

    @property
    def running(self) -> bool:
        return self.state == "running"

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def cancel(self) -> None:
        self._cancel.set()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "state": self.state,
                "running": self.running,
                "cancelling": self.running and self._cancel.is_set(),
                "stage": self.stage,
                "step": self.step,
                **self._more(),
                "seconds": round((self.finished or time.time()) - self.started, 1),
            }

    def _more(self) -> dict:
        """What else the snapshot holds (called with the lock held)."""
        return {}

    def _work(self) -> None:
        _cancel_of.set(self._cancel)  # in the thread's own copy of the context
        self._run()

    def _run(self) -> None:
        raise NotImplementedError
