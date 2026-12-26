"""The end check, its verdicts and limits, and the budget of model calls (agent/verify.py, usage.py)."""


def test_the_checkers_last_line_decides():
    from cornet.agent.verify import parse_verdict
    checklist = "- name: done\n- email: done\n- newsletter: not done\n"
    assert parse_verdict(checklist + "RESULT: NO - The newsletter box is not ticked.") == "The newsletter box is not ticked."
    assert parse_verdict("- name: done\nRESULT: YES") is None
    assert parse_verdict("YES") is None and parse_verdict("NO\nThe form is empty.") == "The form is empty."
    assert parse_verdict("RESULT: NO") == "I could not finish this."


def test_what_already_failed_is_told_each_round_and_the_checks_have_a_limit(monkeypatch):
    from cornet.agent import verify
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    assert cornet.tried_note() == ""
    cornet.failed = {("click", 435, 260): 5, ("press_key", "return", ()): 1}
    note = cornet.tried_note()
    assert "click 435, 260 (x5)" in note and note.index("click") < note.index("press_key") and "Do not repeat" in note
    monkeypatch.setattr(cornet, "_verify", lambda request: "The newsletter box is not ticked.")
    answers = [cornet._checked("r") for _ in range(verify.MAX_CHECKS + 2)]
    assert answers[0] == "The newsletter box is not ticked." and answers[-1] == "The newsletter box is not ticked." and cornet.checks == verify.MAX_CHECKS + 2


def test_a_request_has_a_budget_of_model_calls(monkeypatch):
    from cornet.agent import usage
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    assert not cornet.over_budget()
    cornet.spent["calls"] = usage.MAX_MODEL_CALLS + 1                 # the end checks alone can use it up
    assert cornet.over_budget() and cornet._checked("r") == "I could not confirm that this is finished."
