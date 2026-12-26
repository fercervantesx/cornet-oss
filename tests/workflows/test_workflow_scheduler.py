from datetime import datetime
from zoneinfo import ZoneInfo

from cornet.workflows import model, scheduler

NY = ZoneInfo("America/New_York")


def make(tmp_path, workflows, now, locked=False, paused=False):
    posted, missed = [], []
    clock = {"now": now}
    s = scheduler.Scheduler(posted.append, lambda w, when: missed.append((w.id, when)), lambda: locked, lambda: paused, lambda: workflows, lambda: clock["now"], tmp_path / "clock.json")
    return s, posted, missed, clock


def wf(**kw):
    return model.Workflow("wf_a", "Morning", instructions="x", tz="America/New_York", enabled=True, days=[0, 1, 2, 3, 4], times=["07:00"], **kw)


def test_it_queues_one_run_when_a_time_comes_due_and_remembers_when_it_looked(tmp_path):
    s, posted, missed, clock = make(tmp_path, [wf()], datetime(2026, 12, 4, 6, 59, tzinfo=NY))
    assert s.tick() == [] and posted == []
    clock["now"] = datetime(2026, 12, 4, 7, 0, 20, tzinfo=NY)
    assert s.tick() == [("wf_a", "run")] and posted[0]["trigger"] == "schedule" and posted[0]["id"] == "wf_a"
    clock["now"] = datetime(2026, 12, 4, 7, 1, tzinfo=NY)
    assert s.tick() == [] and len(posted) == 1                                      # not twice
    again = scheduler.Scheduler(posted.append, lambda w, when: None, lambda: False, lambda: False, lambda: [wf()], lambda: datetime(2026, 12, 4, 7, 2, tzinfo=NY), tmp_path / "clock.json")
    assert again.checked.astimezone(NY).minute == 1                                  # a restarted app looks from where it left off


def test_after_sleep_the_next_look_runs_what_is_recent_and_reports_what_is_old(tmp_path):
    s, posted, missed, clock = make(tmp_path, [wf()], datetime(2026, 12, 3, 20, 0, tzinfo=NY))
    clock["now"] = datetime(2026, 12, 4, 8, 15, tzinfo=NY)                           # the Mac woke at 8:15: 75 minutes late
    assert s.tick() == [("wf_a", "run")]
    s2, posted2, missed2, clock2 = make(tmp_path / "b", [wf()], datetime(2026, 12, 3, 20, 0, tzinfo=NY))
    clock2["now"] = datetime(2026, 12, 4, 11, 0, tzinfo=NY)                          # woke at 11: four hours late
    assert s2.tick() == [("wf_a", "missed")] and posted2 == [] and missed2[0][0] == "wf_a"


def test_a_workflow_waiting_for_an_unlock_runs_when_the_mac_is_unlocked_and_pause_and_off_switches_hold(tmp_path):
    waiting = wf()
    waiting.last_run = {"status": "waiting"}
    s, posted, missed, clock = make(tmp_path, [waiting], datetime(2026, 12, 4, 9, 0, tzinfo=NY), locked=True)
    assert s.tick() == [] and posted == []                                           # still locked
    s.locked = lambda: False
    assert s.tick() == [("wf_a", "unlock")] and posted[0]["trigger"] == "unlock"
    s.paused = lambda: True
    assert s.tick() == []
    off = wf()
    off.enabled = False
    s3, posted3, _, clock3 = make(tmp_path / "c", [off], datetime(2026, 12, 4, 6, 0, tzinfo=NY))
    clock3["now"] = datetime(2026, 12, 4, 7, 5, tzinfo=NY)
    assert s3.tick() == [] and posted3 == []
