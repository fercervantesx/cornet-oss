"""A workflow: something Cornet does on a schedule, unattended.

Its words are one instruction text with tags (`@[Outlook|com.microsoft.Outlook]` for an app or connector it may use, `#[send-to-app]` for a finishing action,
workflows/syntax.py); when it runs, what it may do and where the result goes come from those tags. Everything else here is plain data kept in a JSON file."""

from __future__ import annotations

import re
import secrets
from dataclasses import asdict, dataclass, field

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")   # index 0 is Monday, as in datetime.weekday()
POLICIES = ("read_only", "ask_phone", "never_ask")        # what an unattended run may do: look only; ask on the phone for anything that changes something; never ask
MAX_INSTRUCTIONS = 2000
MAX_RUNS_DAY = 24
MIN_GAP_MINUTES = 15


@dataclass
class Workflow:
    id: str
    name: str
    instructions: str = ""                                  # the tagged text
    days: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])
    times: list[str] = field(default_factory=lambda: ["07:00"])   # "HH:MM", local time
    tz: str = ""                                            # an IANA zone; empty means this Mac's own
    enabled: bool = False                                   # new workflows start off: turning one on is a decision
    policy: str = "ask_phone"
    ask_timeout_min: int = 15                               # how long an unattended run waits for the person's answer on the phone
    max_runs_day: int = 4
    late_ok_min: int = 120                                  # a run missed by less than this is still run (the Mac was asleep, the app was closed)
    run_on_unlock: bool = True                              # a screen workflow that came due while the Mac was locked runs when it is unlocked
    only_if_changed: bool = False
    created: float = 0.0
    last_run: dict = field(default_factory=dict)            # {"at": epoch, "status": "done|failed|missed|stopped|waiting", "summary": first line, "units": n}

    def to_json(self) -> dict:
        return asdict(self)


def new_id(taken: set[str] = frozenset()) -> str:
    while (found := "wf_" + secrets.token_hex(4)) in taken:
        pass
    return found


def from_json(raw: dict) -> Workflow | None:
    """A workflow from a saved dict, with every value checked (a hand-edited file or a newer version must not crash the app); None when it has no id or name."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not isinstance(raw.get("name"), str) or not raw["id"] or not raw["name"].strip():
        return None
    base = Workflow(raw["id"], raw["name"].strip()[:80])
    days = sorted({d for d in raw.get("days", base.days) if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6}) if isinstance(raw.get("days"), list) else base.days
    times = sorted({t for t in raw.get("times", base.times) if isinstance(t, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t)}) if isinstance(raw.get("times"), list) else base.times

    def number(key: str, low: int, high: int, default: int) -> int:
        value = raw.get(key, default)
        return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else default

    base.instructions = str(raw.get("instructions", ""))[:MAX_INSTRUCTIONS]
    base.days, base.times = days, times
    base.tz = raw["tz"] if isinstance(raw.get("tz"), str) else ""
    base.enabled = raw.get("enabled") is True
    base.policy = raw["policy"] if raw.get("policy") in POLICIES else "ask_phone"
    base.ask_timeout_min = number("ask_timeout_min", 1, 120, 15)
    base.max_runs_day = number("max_runs_day", 1, MAX_RUNS_DAY, 4)
    base.late_ok_min = number("late_ok_min", 0, 1440, 120)
    base.run_on_unlock = raw.get("run_on_unlock", True) is not False
    base.only_if_changed = raw.get("only_if_changed") is True
    base.created = float(raw["created"]) if isinstance(raw.get("created"), (int, float)) else 0.0
    base.last_run = raw["last_run"] if isinstance(raw.get("last_run"), dict) else {}
    return base


def problems(workflow: Workflow) -> list[str]:
    """What stops this workflow from being saved or enabled, in words for the person (empty when it is fine)."""
    found = []
    if not workflow.name.strip():
        found.append("It needs a name.")
    if not workflow.instructions.strip():
        found.append("Say what it should do.")
    if not workflow.days:
        found.append("Pick at least one day.")
    if not workflow.times:
        found.append("Pick a time.")
    bad = [t for t in workflow.times if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t)]
    if bad:
        return found + [f"\"{bad[0]}\" is not a time (use 07:00 or 13:30)."]
    stamps = sorted(int(t[:2]) * 60 + int(t[3:]) for t in workflow.times)
    if any(b - a < MIN_GAP_MINUTES for a, b in zip(stamps, stamps[1:])):
        found.append(f"Times must be at least {MIN_GAP_MINUTES} minutes apart.")
    if len(workflow.times) * len(workflow.days) and len(workflow.times) > MAX_RUNS_DAY:
        found.append(f"At most {MAX_RUNS_DAY} times a day.")
    return found
