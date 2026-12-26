from cornet.agent import orchestrate, request_rules as rules
from cornet.projects import model, voice


def test_big_making_requests_and_explicit_asks_are_projects_but_quick_ones_and_questions_are_not():
    assert rules.is_long_task("I need a whole library of sounds for my promotional videos, as close as you can get to Marathon")
    assert rules.is_long_task("make a complete collection of icons for the app") and rules.is_long_task("do this overnight please")
    assert rules.is_long_task("research this and build it as a project")
    for plain in ("open Safari", "summarize the whole book on this page", "how do I make a library in Xcode?", "read the entire collection page", "what is a sound library?"):
        assert not rules.is_long_task(plain)


def test_a_plan_marks_a_project_unless_the_request_is_an_explanation():
    kwargs = dict(dev=False, intent_on=False, ask_on=False, asked_before=False, fast_mode="off", key=None, rules=rules.is_explanation_request)
    assert orchestrate.plan("create a whole library of sounds for my videos", **kwargs).project
    assert not orchestrate.plan("open Mail", **kwargs).project


def test_project_commands_and_the_status_line():
    assert [voice.parse(t) for t in ("resume the project", "cancel my project", "how is the project going?", "open Mail")] == ["resume", "cancel", "status", None]
    p = model.Project("pr_1", "sound library", name="Sound library", status="paused", steps=[model.Step(1, "a", status="done"), model.Step(2, "b")], note="Stopped at step 2 of 2.")
    assert voice.status_line(p) == "Sound library: paused, 1 of 2 steps. Stopped at step 2 of 2." and voice.status_line(None) == "There is no project."
    assert voice.latest([p, model.Project("pr_2", "x", status="done")]) is p


def test_a_big_job_the_decision_model_read_as_a_question_is_still_a_project():
    from cornet.agent import intent
    read_as_question = lambda q, r, k: intent.Decision(True, "explain", 0.82, "jev", 5, 0.17, False, (), long_task=True)   # noqa: E731  (what the live service said for the sound-library request)
    plan = orchestrate.plan("I need a whole library of sounds", dev=True, intent_on=True, ask_on=True, asked_before=False, fast_mode="off", key="k", rules=lambda q: False, decide=read_as_question)
    assert plan.project and plan.explain is False
