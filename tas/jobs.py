"""Background jobs (downloads, searches) that the page can start, pause, resume and stop."""
from __future__ import annotations

import threading
import time
import traceback
from typing import Callable

from .http import FriendlyError


class Stopped(Exception):
    pass


class Job:
    def __init__(self, kind: str, channel: str, fn: Callable[["Job"], None]):
        self.kind = kind
        self.channel = channel
        self._fn = fn
        self.state = "running"          # running, paused, done, stopped, failed
        self.message = "Starting"
        self.done = 0
        self.total = 0
        self.errors: list[str] = []
        self.result = None
        self.started_at = time.time()
        self.finished_at: float | None = None
        self._resume = threading.Event()
        self._resume.set()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"{kind}-{channel}")

    def start(self):
        self._thread.start()
        return self

    def _run(self):
        try:
            self._fn(self)
            if self.state != "stopped":
                self.state = "done"
        except Stopped:
            self.state = "stopped"
            self.message = "Stopped. Start again any time and it picks up where it left off."
        except FriendlyError as e:
            self.state = "failed"
            self.message = str(e)
        except Exception as e:  # unexpected: keep the app alive and say what happened
            traceback.print_exc()
            self.state = "failed"
            self.message = f"Something went wrong: {e}"
        finally:
            self.finished_at = time.time()

    # Called by the work function between steps
    def checkpoint(self):
        if self._stop.is_set():
            raise Stopped()
        if not self._resume.is_set():
            prev = self.message
            self.state = "paused"
            self.message = "Paused"
            while not self._resume.wait(0.5):
                if self._stop.is_set():
                    raise Stopped()
            self.state = "running"
            self.message = prev

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def progress(self, done: int | None = None, total: int | None = None, message: str | None = None):
        with self._lock:
            if done is not None:
                self.done = done
            if total is not None:
                self.total = total
            if message is not None and self.state == "running":
                self.message = message

    def add_error(self, msg: str):
        with self._lock:
            self.errors.append(msg)
            del self.errors[:-20]

    def pause(self):
        if self.state == "running":
            self._resume.clear()
            self.state = "paused"

    def resume(self):
        self._resume.set()
        if self.state == "paused":
            self.state = "running"

    def stop(self):
        self._stop.set()
        self._resume.set()

    @property
    def active(self) -> bool:
        return self.state in ("running", "paused")

    def eta_seconds(self) -> float | None:
        if not self.done or not self.total or self.state != "running":
            return None
        elapsed = time.time() - self.started_at
        return elapsed / self.done * (self.total - self.done)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "channel": self.channel, "state": self.state, "message": self.message,
            "done": self.done, "total": self.total, "errors": list(self.errors),
            "eta_seconds": self.eta_seconds(),
        }


class JobManager:
    def __init__(self):
        self._jobs: dict[tuple[str, str], Job] = {}
        self._lock = threading.Lock()

    def get(self, kind: str, channel: str) -> Job | None:
        return self._jobs.get((kind, channel))

    def start(self, kind: str, channel: str, fn: Callable[[Job], None]) -> Job:
        with self._lock:
            old = self._jobs.get((kind, channel))
            if old and old.active:
                return old
            job = Job(kind, channel, fn)
            self._jobs[(kind, channel)] = job
            return job.start()

    def all(self) -> list[Job]:
        return list(self._jobs.values())

    def stop_all(self):
        for j in self.all():
            j.stop()
