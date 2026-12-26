from cornet.projects import model, runner, store


def make(tmp_path, replies, stop_after=None):
    """A fake agent: each run says the next reply."""
    said, runs = [], []

    def run_agent(request, screen, policy):
        runs.append((request, screen, policy))
        said.clear()
        said.append(replies.pop(0))
    ctx = runner.Context(run_agent, lambda: list(said), lambda: stop_after is not None and len(runs) >= stop_after, lambda t, b: None, root=tmp_path)
    return ctx, runs


PLAN = '[{"title": "Research", "brief": "find references"}, {"title": "Make", "brief": "make it"}, {"title": "Check", "brief": "check all"}]'


def test_a_project_is_planned_then_done_step_by_step_with_a_fresh_run_each(tmp_path):
    ctx, runs = make(tmp_path, ["Here: " + PLAN, "DONE: found 3", "DONE: made 5 files", "DONE: all pass"])
    project = runner.execute(model.Project("pr_1", "build a sound library", created=1.0), ctx)
    assert project.status == "done" and [s.status for s in project.steps] == ["done"] * 3 and len(runs) == 4
    assert "found 3" in runs[2][0] and runs[0][1] is False and runs[1][1] is False and runs[1][2]["open"]   # the second step sees the first one's report; no step sends screenshots
    assert store.get("pr_1", tmp_path).status == "done"


def test_a_blocked_step_is_tried_once_more_then_skipped_and_three_misses_pause_it(tmp_path):
    ctx, runs = make(tmp_path, [PLAN, "BLOCKED: no network", "BLOCKED: still none", "DONE: made", "DONE: checked"])
    project = runner.execute(model.Project("pr_2", "g", created=1.0), ctx)
    assert [s.status for s in project.steps] == ["skipped", "done", "done"] and project.status == "done"
    ctx, runs = make(tmp_path, [PLAN] + ["no idea"] * 6)
    stalled = runner.execute(model.Project("pr_3", "g", created=2.0), ctx)
    assert stalled.status == "paused" and "did not finish" in stalled.note


def test_stop_pauses_without_losing_the_finished_steps_and_a_second_call_carries_on(tmp_path):
    ctx, runs = make(tmp_path, [PLAN, "DONE: one"], stop_after=2)
    first = runner.execute(model.Project("pr_4", "g", created=1.0), ctx)
    assert first.status == "paused" and [s.status for s in first.steps] == ["done", "pending", "pending"]
    ctx, runs = make(tmp_path, ["DONE: two", "DONE: three"])
    again = runner.execute(store.get("pr_4", tmp_path), ctx)
    assert again.status == "done" and len(runs) == 2                      # nothing already done is repeated


def test_an_unreadable_plan_becomes_one_step_and_damaged_files_are_skipped(tmp_path):
    ctx, runs = make(tmp_path, ["I will just do it", "DONE: ok"])
    project = runner.execute(model.Project("pr_5", "small goal", created=1.0), ctx)
    assert len(project.steps) == 1 and project.status == "done"
    (tmp_path / "pr_9").mkdir()
    (tmp_path / "pr_9" / "project.json").write_text("{not json")
    assert [p.id for p in store.load_all(tmp_path)] == ["pr_5"]


def test_the_verdict_is_found_anywhere_in_what_the_step_said():
    assert runner.result_of(["Looking at the files", "DONE: made 48 files", "Anything else?"]) == ("DONE", "made 48 files")
    assert runner.result_of(["BLOCKED: no network"]) == ("BLOCKED", "no network") and runner.result_of(["just chatting"]) == ("", "just chatting") and runner.result_of([]) == ("", "")


def test_what_the_person_says_while_it_runs_goes_into_every_later_step(tmp_path):
    ctx, runs = make(tmp_path, [PLAN, "DONE: one", "DONE: two", "DONE: three"])
    project = model.Project("pr_6", "g", created=1.0, guidance=["make them shorter", "no drones"])
    runner.execute(project, ctx)
    assert "make them shorter" in runs[1][0] and "no drones" in runs[3][0] and "overrides" not in runs[0][0].split("\n")[0]
    assert model.from_json(project.to_json()).guidance == ["make them shorter", "no drones"]


def test_actions_left_unfinished_by_a_crash_are_named_in_the_next_steps_brief_and_the_screen_check_is_in_every_policy(tmp_path):
    ctx, runs = make(tmp_path, [PLAN, "DONE: one", "DONE: two", "DONE: three"])
    ctx.uncertain = lambda project_id: ["type_text (name=Wormhole)"] if project_id == "pr_7" else []
    ctx.screen_busy = lambda: False
    runner.execute(model.Project("pr_7", "g", created=1.0), ctx)
    assert "nobody knows whether they finished" in runs[1][0] and "type_text (name=Wormhole)" in runs[1][0]
    assert all(callable(policy.get("screen_busy")) and policy["job"] == "pr_7" for _, _, policy in runs)   # the planning run and every step carry the screen check and the job key
