import time

from cornet.workflows import model, store


def test_workflows_are_saved_whole_loaded_back_checked_and_found_by_name(tmp_path):
    path = tmp_path / "workflows.json"
    a = model.Workflow("wf_a", "Morning briefing", instructions="Open @[Outlook|com.microsoft.Outlook]")
    b = model.Workflow("wf_b", "Friday summary")
    store.upsert(a, path)
    store.upsert(b, path)
    a.name = "Morning briefing (weekdays)"
    store.upsert(a, path)                                                       # an edit replaces, it does not add
    names = [w.name for w in store.load(path)]
    assert names == ["Morning briefing (weekdays)", "Friday summary"] and store.load(path)[0].created > 0
    assert store.find_by_name("friday summary", path).id == "wf_b"
    assert store.find_by_name("briefing", path).id == "wf_a"                      # the only one that contains it
    store.upsert(model.Workflow("wf_c", "Evening briefing"), path)
    assert store.find_by_name("briefing", path) is None and store.find_by_name("nothing", path) is None   # two match: no guess
    path.write_text("{ not json")
    assert store.load(path) == []                                               # a damaged file is an empty list, not a crash


def test_run_records_are_kept_newest_first_trimmed_and_counted_for_the_day(tmp_path):
    runs = tmp_path / "runs"
    now = time.time()
    for n in range(store.KEEP_RUNS + 5):
        store.record_run("wf_a", {"started": now - n, "status": "done", "n": n}, runs, now=now - n)
    kept = store.history("wf_a", runs, limit=100)
    assert len(kept) == store.KEEP_RUNS and kept[0]["n"] == 0
    assert store.runs_today("wf_a", runs, now=now) >= 1
    store.remove("wf_a", tmp_path / "w.json", runs)
    assert store.history("wf_a", runs) == []
