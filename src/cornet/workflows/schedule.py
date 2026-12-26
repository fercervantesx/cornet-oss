"""When a workflow is due: the next times, and what to do about a time that has passed (the Mac was asleep, the app was closed). Pure functions of a workflow and a clock,
so the daylight-saving cases can be tested."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from cornet.workflows.model import Workflow


def zone(workflow: Workflow):
    """The workflow's time zone; this Mac's own when none is set or the name is not known."""
    try:
        return ZoneInfo(workflow.tz) if workflow.tz else datetime.now().astimezone().tzinfo
    except Exception:
        return datetime.now().astimezone().tzinfo


def at(day: datetime, hhmm: str, tz) -> datetime:
    """A local wall-clock time on a day, as an aware datetime. A time that does not exist (the hour skipped when clocks go forward) runs at the first valid moment
    after it; a time that happens twice (clocks go back) runs the first time."""
    hour, minute = int(hhmm[:2]), int(hhmm[3:])
    naive = datetime(day.year, day.month, day.day, hour, minute)
    local = naive.replace(tzinfo=tz, fold=0)
    back = local.astimezone(timezone.utc).astimezone(tz)
    if (back.hour, back.minute) != (hour, minute):   # skipped by the clock change: the converted time is where it landed after the gap
        return back
    return local


def occurrences(workflow: Workflow, start: datetime, end: datetime) -> list[datetime]:
    """Every scheduled time from `start` (included) up to `end` (excluded), oldest first."""
    tz = zone(workflow)
    first, last = start.astimezone(tz), end.astimezone(tz)
    found = []
    for offset in range((last.date() - first.date()).days + 1):
        day = first + timedelta(days=offset)
        if day.weekday() in workflow.days:
            for hhmm in workflow.times:
                when = at(day, hhmm, tz)
                if start <= when < end:
                    found.append(when)
    return sorted(found)


def next_runs(workflow: Workflow, now: datetime, count: int = 3) -> list[datetime]:
    """The next `count` scheduled times after `now` (for the line "Next: tomorrow 7:00 AM" and for the scheduler to sleep until)."""
    if not workflow.days or not workflow.times:
        return []
    found: list[datetime] = []
    window = 8
    while len(found) < count and window <= 400:
        found = occurrences(workflow, now, now + timedelta(days=window))
        window *= 2
    return found[:count]


def check(workflow: Workflow, now: datetime, last_checked: datetime) -> tuple[str, datetime] | None:
    """What to do about times that have come due since `last_checked`: ("run", when) for the newest one that is still within `late_ok_min`, ("missed", when) when only
    older ones are left, None when nothing came due. One run, never a burst: three missed mornings do not run three times."""
    due = occurrences(workflow, last_checked, now + timedelta(seconds=1))
    if not due:
        return None
    newest = due[-1]
    if (now - newest).total_seconds() <= workflow.late_ok_min * 60:
        return "run", newest
    return "missed", newest


def describe(workflow: Workflow, now: datetime) -> str:
    """"Next: tomorrow, Tue 7:00 AM" for the editor, or why there is none."""
    upcoming = next_runs(workflow, now, 1)
    if not upcoming:
        return "No time is set."
    when = upcoming[0].astimezone(zone(workflow))
    today = now.astimezone(zone(workflow)).date()
    day = "today" if when.date() == today else "tomorrow" if (when.date() - today).days == 1 else when.strftime("%a %b %-d")
    return f"Next: {day}, {when.strftime('%a %-I:%M %p') if day == 'tomorrow' else when.strftime('%-I:%M %p')}"
