from datetime import datetime
from zoneinfo import ZoneInfo

from cornet.workflows import model, schedule

NY = ZoneInfo("America/New_York")


def wf(**kw):
    return model.Workflow("wf_1", "Morning", tz="America/New_York", **kw)


def test_the_next_runs_follow_the_days_and_times_in_the_workflows_own_zone():
    w = wf(days=[0, 1, 2, 3, 4], times=["07:00", "17:30"])
    friday_noon = datetime(2026, 12, 4, 12, 0, tzinfo=NY)                       # a Friday
    runs = schedule.next_runs(w, friday_noon, 3)
    assert [r.astimezone(NY).strftime("%a %H:%M") for r in runs] == ["Fri 17:30", "Mon 07:00", "Mon 17:30"]    # the weekend is skipped
    assert schedule.describe(w, friday_noon) == "Next: today, 5:30 PM"
    assert schedule.describe(wf(days=[], times=["07:00"]), friday_noon) == "No time is set."


def test_a_time_the_clock_skips_runs_just_after_the_gap_and_a_repeated_hour_runs_once():
    spring = wf(days=[6], times=["02:30"])        # Sunday 8 March 2026: 02:00 jumps to 03:00 in New York
    run = schedule.next_runs(spring, datetime(2026, 3, 8, 0, 0, tzinfo=NY), 1)[0].astimezone(NY)
    assert (run.month, run.day, run.hour) == (3, 8, 3)
    autumn = wf(days=[6], times=["01:30"])        # Sunday 1 November 2026: 01:30 happens twice
    runs = schedule.occurrences(autumn, datetime(2026, 11, 1, 0, 0, tzinfo=NY), datetime(2026, 11, 2, 0, 0, tzinfo=NY))
    assert len(runs) == 1 and runs[0].fold == 0 or runs[0].astimezone(NY).fold == 0


def test_a_missed_time_runs_once_when_it_is_recent_and_is_only_reported_when_it_is_old():
    w = wf(days=[0, 1, 2, 3, 4], times=["07:00"], late_ok_min=120)
    last = datetime(2026, 12, 3, 8, 0, tzinfo=NY)                                # the last time it looked: Thursday 8:00
    assert schedule.check(w, datetime(2026, 12, 4, 6, 59, tzinfo=NY), last) is None                       # nothing due yet
    kind, when = schedule.check(w, datetime(2026, 12, 4, 7, 0, 5, tzinfo=NY), last)
    assert kind == "run" and when.astimezone(NY).hour == 7
    assert schedule.check(w, datetime(2026, 12, 4, 8, 30, tzinfo=NY), last)[0] == "run"                  # woke at 8:30, 90 minutes late: still run
    assert schedule.check(w, datetime(2026, 12, 4, 10, 0, tzinfo=NY), last)[0] == "missed"               # woke at 10:00, three hours late
    long_gone = datetime(2026, 12, 1, 8, 0, tzinfo=NY)
    kind, when = schedule.check(w, datetime(2026, 12, 4, 7, 5, tzinfo=NY), long_gone)
    assert kind == "run" and when.astimezone(NY).day == 4                                                # three mornings missed: the newest only, never a burst


def test_a_hand_edited_file_cannot_crash_the_app_and_bad_schedules_are_named():
    assert model.from_json({"id": "x", "name": "  "}) is None and model.from_json("nope") is None and model.from_json({"name": "A"}) is None
    w = model.from_json({"id": "wf_a", "name": "A", "days": [0, 9, "x", True], "times": ["07:00", "25:99", "7am"], "policy": "root", "enabled": "yes", "instructions": 5})
    assert w.days == [0] and w.times == ["07:00"] and w.policy == "ask_phone" and w.enabled is False and w.instructions == "5"
    assert model.problems(wf(instructions="x", days=[1], times=["07:00", "07:10"])) == ["Times must be at least 15 minutes apart."]
    assert model.problems(wf()) == ["Say what it should do."]
