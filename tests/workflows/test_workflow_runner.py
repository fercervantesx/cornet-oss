
import pytest

from cornet.workflows import model, outputs, runner, store

OK = lambda kind, ident: "ok"   # noqa: E731


class World:
    def __init__(self, tmp_path, said=("Two meetings today: 9:00 stand-up and 14:00 review.",), locked=False, idle=9999.0, fails=False, stopped=False, phone=True):
        self.path, self.runs = tmp_path / "workflows.json", tmp_path / "runs"
        self.log, self.requests, self.said_text, self.fails = [], [], list(said), fails
        sinks = outputs.Sinks(notify=lambda t, b: self.log.append(("notify", t, b)), phone=lambda t, b: self.log.append(("phone", t, b)) or phone,
                              copy=lambda text: self.log.append(("copy", text)), speak=lambda text: self.log.append(("speak", text)), save_root=tmp_path / "saved")
        self.ctx = runner.Context(run_agent=self.run_agent, said=lambda: self.said_text, sinks=sinks, locked=lambda: locked, idle=lambda: idle, stopped=lambda: stopped, state=OK,
                                  label=lambda kind, ident: {"com.microsoft.Outlook": "Outlook"}.get(ident, ""), path=self.path, runs=self.runs, alert=lambda t, b: self.log.append(("alert", t, b)))

    def run_agent(self, request, screen, policy):
        self.requests.append((request, screen, policy))
        if self.fails:
            raise RuntimeError("the connector timed out")


def workflow(world, text="Open @[app:com.microsoft.Outlook|Outlook], list today's meetings, then #[send-to-app] #[notify]", **kw):
    w = model.Workflow("wf_a", "Morning meetings", instructions=text, enabled=True, **kw)
    store.upsert(w, world.path)
    return w


def test_a_run_gives_the_agent_the_words_a_note_and_its_own_policy_then_delivers_in_order_and_writes_history(tmp_path):
    world = World(tmp_path)
    w = workflow(world)
    record = runner.execute(w, "schedule", world.ctx)
    request, screen, policy = world.requests[0]
    assert request.startswith("Open Outlook, list today's meetings") and "Unattended workflow \"Morning meetings\"" in request and "You may use only: Outlook" in request
    assert "send the result to your phone and show a Mac notification" in request and screen is True and policy["mode"] == "ask_phone" and policy["apps"] == ["Outlook"]
    assert record["status"] == "done" and [o["name"] for o in record["outputs"]] == ["send-to-app", "notify"] and world.log[0][0] == "phone" and world.log[1][0] == "notify"
    assert store.history("wf_a", world.runs)[0]["result"].startswith("Two meetings") and store.get("wf_a", world.path).last_run["status"] == "done"


def test_a_failed_run_still_tells_the_person_and_skips_the_other_steps_and_a_preview_delivers_nothing(tmp_path):
    world = World(tmp_path, fails=True, said=())
    w = workflow(world, "Open @[app:com.microsoft.Outlook|Outlook] #[notify] #[copy]")
    record = runner.execute(w, "schedule", world.ctx)
    assert record["status"] == "failed" and "timed out" in record["error"]
    assert [(o["name"], o["status"]) for o in record["outputs"]] == [("notify", "done"), ("copy", "skipped")] and world.log == [("notify", "Morning meetings", "Did not finish: the connector timed out")]
    quiet = World(tmp_path / "q")
    record = runner.execute(workflow(quiet), "manual", quiet.ctx, preview=True)
    assert record["status"] == "done" and record["outputs"] == [] and quiet.log == [] and quiet.requests[0][2]["mode"] == "read_only" and "show it to the person" in quiet.requests[0][0]


@pytest.mark.parametrize("kw, status, why", [({"locked": True}, "waiting", "locked"), ({"idle": 5.0}, "postponed", "using the Mac")])
def test_a_screen_run_waits_for_an_unlock_and_for_the_person_to_stop_using_the_mac(tmp_path, kw, status, why):
    world = World(tmp_path, **kw)
    record = runner.execute(workflow(world), "schedule", world.ctx)
    assert record["status"] == status and why in record["why"] and world.requests == [] and any(entry[0] == "alert" for entry in world.log)
    if status == "postponed":
        assert record["retry_in"] == runner.POSTPONE_SECONDS


def test_a_connector_only_run_goes_ahead_while_locked_and_the_daily_limit_and_pause_are_kept(tmp_path):
    world = World(tmp_path, locked=True, idle=1.0)
    w = workflow(world, "@[connector:google_calendar|Google Calendar] today #[notify]", max_runs_day=2)
    assert runner.execute(w, "schedule", world.ctx)["status"] == "done" and world.requests[0][1] is False       # no app tagged: no screen needed
    runner.execute(w, "schedule", world.ctx)
    third = runner.execute(w, "schedule", world.ctx)
    assert third["status"] == "skipped" and "daily limit" in third["why"] and len(world.requests) == 2
    assert runner.execute(w, "manual", world.ctx)["status"] == "done"                                          # a run the person asked for ignores the daily limit
    world.ctx.paused = lambda: True
    assert runner.execute(w, "schedule", world.ctx)["status"] == "skipped"


def test_only_if_changed_skips_the_steps_when_the_result_is_the_same_and_a_bad_text_never_runs(tmp_path):
    world = World(tmp_path)
    w = workflow(world, "Open @[app:com.microsoft.Outlook|Outlook] #[notify]", only_if_changed=True)
    assert runner.execute(w, "schedule", world.ctx)["outputs"][0]["status"] == "done"
    again = runner.execute(store.get("wf_a", world.path), "manual", world.ctx)
    assert again["outputs"][0]["status"] == "skipped" and len([e for e in world.log if e[0] == "notify"]) == 1
    world.said_text = ["Three meetings today."]
    assert runner.execute(store.get("wf_a", world.path), "manual", world.ctx)["outputs"][0]["status"] == "done"
    broken = workflow(World(tmp_path / "b"), "#[notify]")
    bad = World(tmp_path / "c")
    record = runner.execute(broken, "schedule", bad.ctx)
    assert record["status"] == "failed" and bad.requests == [] and "Say what Cornet should do" in record["why"]


def test_the_save_file_step_writes_a_note_in_the_fixed_folder_and_the_word_list_reads_naturally(tmp_path):
    world = World(tmp_path)
    record = runner.execute(workflow(world, "@[web:web|Web] weather #[save-file] #[speak]"), "schedule", world.ctx)
    saved = list((tmp_path / "saved" / "Morning meetings").glob("*.md"))
    assert record["status"] == "done" and len(saved) == 1 and "Two meetings" in saved[0].read_text() and ("speak", "Two meetings today: 9:00 stand-up and 14:00 review.") in world.log
    assert outputs.words([{"name": "notify"}, {"name": "copy"}]) == "show a Mac notification and copy the result" and outputs.words([]) == "keep the result in its history"
