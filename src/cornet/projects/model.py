"""A project: the person's goal (their own words, never changed), the steps Cornet planned for it, and where it stands."""

from __future__ import annotations

import secrets
from dataclasses import asdict, dataclass, field

STATUSES = ("planning", "running", "paused", "done", "cancelled", "failed")
OPEN = ("planning", "running", "paused")   # a project in one of these is not finished


@dataclass
class Step:
    id: int
    title: str
    brief: str = ""
    status: str = "pending"     # pending | running | done | skipped
    attempts: int = 0
    summary: str = ""           # what the step said it did (kept as data for the next steps, never as instructions)


@dataclass
class Project:
    id: str
    goal: str
    name: str = ""
    status: str = "planning"
    steps: list[Step] = field(default_factory=list)
    created: float = 0.0
    finished: float = 0.0
    summary: str = ""
    note: str = ""              # why it paused or stopped, in words for the person
    cancel: bool = False        # the person said to drop it: a stop then ends it instead of pausing it
    guidance: list[str] = field(default_factory=list)   # what the person said while it ran: it overrides the plan where they differ

    def to_json(self) -> dict:
        return asdict(self)


def new_id() -> str:
    return "pr_" + secrets.token_hex(4)


def from_json(raw: dict) -> Project | None:
    """A project from a saved dict, every value checked (a damaged file must not crash the app); None when it has no id or goal."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not isinstance(raw.get("goal"), str) or not raw["goal"].strip():
        return None
    steps = []
    for item in raw.get("steps", []) if isinstance(raw.get("steps"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("id"), int) and isinstance(item.get("title"), str):
            status = item.get("status") if item.get("status") in ("pending", "running", "done", "skipped") else "pending"
            steps.append(Step(item["id"], item["title"][:120], str(item.get("brief", ""))[:1500], status, int(item.get("attempts", 0)) if isinstance(item.get("attempts"), int) else 0,
                              str(item.get("summary", ""))[:600]))
    return Project(raw["id"], raw["goal"].strip()[:2000], str(raw.get("name", ""))[:80], raw["status"] if raw.get("status") in STATUSES else "paused", steps,
                   float(raw.get("created", 0) or 0), float(raw.get("finished", 0) or 0), str(raw.get("summary", ""))[:3000], str(raw.get("note", ""))[:300],
                   raw.get("cancel") is True, [str(g)[:500] for g in raw["guidance"]][-20:] if isinstance(raw.get("guidance"), list) else [])
