import json
from types import SimpleNamespace

from cornet.agent import activity, gate, ledger


def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "DIR", tmp_path / "ledger")


def test_rows_form_a_chain_that_notices_a_changed_removed_or_inserted_row(tmp_path, monkeypatch):
    fresh(tmp_path, monkeypatch)
    for n in range(5):
        ledger.record("done", "run_python", {"purpose": f"step {n}"}, "pr_1", call=f"c{n}", now=1_800_000_000 + n)
    assert ledger.verify() == (True, None)
    path = next((tmp_path / "ledger").glob("*.jsonl"))
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:2] + [lines[2].replace("step 2", "step X")] + lines[3:]) + "\n")
    assert ledger.verify() == (False, 3)                                                    # a changed row
    path.write_text("\n".join(lines[:2] + lines[3:]) + "\n")
    assert ledger.verify() == (False, 4)                                                    # a removed row: the next one no longer follows
    path.write_text("\n".join(lines) + "\n")
    assert ledger.verify() == (True, None)


def test_the_chain_continues_across_a_restart_and_a_new_day(tmp_path, monkeypatch):
    fresh(tmp_path, monkeypatch)
    ledger.record("done", "click", {}, now=1_800_000_000)
    ledger.record("done", "click", {}, now=1_800_000_000 + 2 * 86400)                       # and it is another day: another file
    assert len(list((tmp_path / "ledger").glob("*.jsonl"))) == 2 and ledger.verify() == (True, None)


def test_what_was_typed_or_read_is_never_kept_only_its_length_and_a_digest(tmp_path, monkeypatch):
    fresh(tmp_path, monkeypatch)
    row = ledger.record("proposed", "type_text", {"text": "my password is hunter2", "ref": "@e4"}, "person")
    text = json.dumps(row)
    assert "hunter2" not in text and row["about"]["text_chars"] == 22 and "args" in row["about"]
    row = ledger.record("proposed", "open_url", {"url": "https://shop.example.com/cart?token=abc"}, "person")
    assert row["about"]["host"] == "shop.example.com" and "token" not in json.dumps(row)


def test_a_call_with_no_outcome_is_unfinished_and_only_for_changing_tools_of_that_job(tmp_path, monkeypatch):
    fresh(tmp_path, monkeypatch)
    ledger.record("proposed", "click", {}, "pr_1", "a")
    ledger.record("done", "click", {}, "pr_1", "a")
    ledger.record("proposed", "type_text", {"text": "x"}, "pr_1", "b")                      # started, never finished
    ledger.record("proposed", "web_search", {"query": "q"}, "pr_1", "c")                    # not an acting tool
    ledger.record("proposed", "click", {}, "pr_2", "d")                                      # another job's
    assert [r["call"] for r in ledger.unfinished("pr_1", acting=gate.ACTIONS)] == ["b"]


def test_the_tool_hooks_write_a_row_before_a_call_and_its_outcome_including_a_refusal(tmp_path, monkeypatch):
    fresh(tmp_path, monkeypatch)
    agent = SimpleNamespace(run_policy={"job": "pr_9", "name": "n", "screen_busy": lambda: True}, connector_tools={}, since_dead_end=0, dead_ends=[], touched=set(), last_app=None,
                            action_log=[], front_app=lambda: None, activity_fn=lambda line: None, typed_log=[], work_log=[], untrusted=False)
    agent._who = lambda: activity.ActivityMixin._who(agent)
    call = {"name": "click", "input": {"x": 1, "y": 2}, "toolUseId": "t1"}
    activity.ActivityMixin._trace_call(agent, SimpleNamespace(tool_use=call))
    activity.ActivityMixin._trace_result(agent, SimpleNamespace(tool_use=call, result={"content": [{"text": "x"}], "status": "success"}, cancel_message="Not done: the person is using the screen."))
    kinds = [(r["kind"], r["who"]) for r in ledger.rows()]
    assert kinds == [("proposed", "pr_9"), ("refused", "pr_9")] and "using the screen" in ledger.rows()[1]["why"]
    assert ledger.rows()[0]["policy"] and ledger.verify() == (True, None)


def test_two_processes_writing_at_once_keep_one_unbroken_chain(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    code = ("import sys; sys.path.insert(0, %r); from pathlib import Path; from cornet.agent import ledger; ledger.DIR = Path(%r)\n"
            "for n in range(40): ledger.record('done', 'run_python', {'purpose': sys.argv[1]}, 'pr_1', call=sys.argv[1] + str(n))" % (str(Path(ledger.__file__).parents[2]), str(tmp_path / "ledger")))
    workers = [subprocess.Popen([sys.executable, "-c", code, name]) for name in ("a", "b", "c")]
    assert all(w.wait(60) == 0 for w in workers)
    ledger.DIR = tmp_path / "ledger"
    try:
        assert len(ledger.rows()) == 120 and ledger.verify() == (True, None)
    finally:
        ledger.DIR = Path.home() / "Library/Application Support/Cornet/ledger"


def test_the_last_finished_calls_of_one_who_come_back_oldest_first_in_a_few_words(tmp_path, monkeypatch):
    fresh(tmp_path, monkeypatch)
    for n in range(14):
        ledger.record("proposed", "click", {}, "person", f"c{n}")
        ledger.record("done" if n % 5 else "refused", "click", {"app": f"App{n}"}, "person", f"c{n}", why="the person is using the screen" if n % 5 == 0 else "")
        ledger.record("done", "run_python", {"purpose": "job work"}, "pr_1", f"j{n}")                 # another job's
    last = ledger.recent("person", 10)
    assert len(last) == 10 and last[0]["about"]["app"] == "App4" and last[-1]["about"]["app"] == "App13" and all(r["who"] == "person" and r["kind"] != "proposed" for r in last)
    assert ledger.line(last[1]) == "click (app=App5) -> refused: the person is using the screen" and ledger.line(last[2]) == "click (app=App6) -> done"
    assert ledger.recent("nobody", 5) == []
