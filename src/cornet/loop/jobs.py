"""Jobs: unattended work (a workflow run, a project) on a thread of its own, each with its own stop, so the person can keep talking to Cornet while one runs."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from cornet.error_log import log_exception

MAX_JOBS = 3   # running at once, in the whole app


@dataclass
class Job:
    kind: str                  # "workflow" | "project"
    key: str                   # the workflow's or the project's id: one job per key
    name: str
    stop: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.time)
    feed: list = field(default_factory=list)     # what it did lately, newest last
    project: object = None                       # the model.Project of a project job
    host: object = None                          # its JobHost (loop/job_host.py): where a message for the running step is delivered
    card: bool = False                           # it was started from the card: the card shows its plan and actions
    thread: threading.Thread | None = None


class JobManager:
    def __init__(self, changed: Callable[[list], None] = lambda jobs: None) -> None:
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.changed = changed

    def start(self, kind: str, key: str, name: str, target: Callable[[Job], None]) -> Job | str:
        """Starts `target(job)` on its own thread. A Job, or the reason (a words string) it did not start."""
        with self.lock:
            if key in self.jobs:
                return "that one is already running"
            if len(self.jobs) >= MAX_JOBS:
                return f"{MAX_JOBS} jobs are already running: wait for one to finish or stop one"
            job = Job(kind, key, name)
            job.thread = threading.Thread(target=self.run, args=(job, target), daemon=True, name=f"job-{key}")
            self.jobs[key] = job
        self.changed(self.running())
        job.thread.start()
        return job

    def run(self, job: Job, target: Callable[[Job], None]) -> None:
        try:
            target(job)
        except Exception:
            log_exception(f"job {job.key}")
        finally:
            with self.lock:
                self.jobs.pop(job.key, None)
            self.changed(self.running())

    def running(self, kind: str | None = None) -> list[Job]:
        with self.lock:
            return [j for j in self.jobs.values() if kind is None or j.kind == kind]

    def stop(self, key: str | None = None) -> int:
        """Stops one job, or all of them. How many were told to stop."""
        found = [j for j in self.running() if key is None or j.key == key]
        for job in found:
            job.stop.set()
        return len(found)
