"""The clock of the workflows: every half minute it asks which scheduled times have come due since it last looked, and queues one run for each workflow that has one. Looking often and
remembering when it last looked (in a small file) is what makes sleep, a closed lid, a quit app and a clock change all the same case: the next look finds what came due meanwhile.
A workflow that was waiting for an unlock runs as soon as the Mac is unlocked."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from cornet.workflows import schedule, store

POLL_SECONDS = 30
FILE = store.DIR / "workflows_clock.json"


class Scheduler:
    def __init__(self, post: Callable[[dict], None], missed: Callable, locked: Callable[[], bool], paused: Callable[[], bool], load=store.load, now=lambda: datetime.now().astimezone(),
                 file: Path = FILE) -> None:
        self.post, self.missed, self.locked, self.paused, self.load, self.now, self.file = post, missed, locked, paused, load, now, file
        self.stop = threading.Event()
        self.checked = self._read() or self.now()

    def _read(self) -> datetime | None:
        try:
            return datetime.fromtimestamp(float(json.loads(self.file.read_text())["checked"])).astimezone()
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write(self, when: datetime) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({"checked": when.timestamp()}))
        except OSError:
            pass

    def tick(self) -> list[tuple[str, str]]:
        """One look. Returns what it queued: [(workflow id, "run" | "unlock" | "missed")]."""
        now = self.now()
        queued = []
        if not self.paused():
            for w in self.load():
                if not w.enabled:
                    continue
                if w.last_run.get("status") == "waiting" and not self.locked():
                    self.post({"type": "workflow", "id": w.id, "trigger": "unlock"})
                    queued.append((w.id, "unlock"))
                    continue
                due = schedule.check(w, now, self.checked)
                if due is None:
                    continue
                kind, when = due
                if kind == "run":
                    self.post({"type": "workflow", "id": w.id, "trigger": "schedule", "when": when.timestamp()})
                else:
                    self.missed(w, when)
                queued.append((w.id, kind))
        self.checked = now
        self._write(now)
        return queued

    def run(self) -> None:
        while not self.stop.wait(POLL_SECONDS):
            try:
                self.tick()
            except Exception:   # a bad file or a failing callback must not stop the clock
                from cornet.error_log import log_exception
                log_exception("workflow scheduler")

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True, name="cornet-workflows").start()


def retry_later(post: Callable[[dict], None], workflow_id: str, seconds: float) -> threading.Timer:
    """A run that was postponed (the person was using the Mac) is tried again later."""
    timer = threading.Timer(seconds, lambda: post({"type": "workflow", "id": workflow_id, "trigger": "retry"}))
    timer.daemon = True
    timer.start()
    return timer


__all__ = ["Scheduler", "retry_later", "time"]
