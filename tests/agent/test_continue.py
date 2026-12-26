import time
from types import SimpleNamespace

from cornet.agent import choices, gate
from cornet.agent.core import Cornet, WORK_IDLE
from cornet.agent.usage import MAX_MODEL_CALLS, UsageMixin


def test_reaching_the_limit_offers_stop_carry_on_and_no_limit_and_does_not_ask_the_model_to_ask():
    assert "three choices" in gate.BUDGET_STOP and "do not ask them anything" in gate.BUDGET_STOP
    options = [choices.OPTION_STOP, choices.OPTION_CONTINUE, choices.OPTION_UNLIMITED]
    assert len({o.lower() for o in options}) == 3 and all(o.strip() for o in options)
    assert "plan" not in choices.OPTION_UNLIMITED   # there are no plans: nothing else limits the steps


def test_no_magic_word_is_needed_and_only_a_request_for_no_limit_removes_it():
    for words in ("Carry on with a fresh allowance of steps", "keep going", "ok do the dithering now", "continue"):
        note, unlimited = choices.carry_on(words)
        assert note == choices.CONTINUE_NOTE and not unlimited
    for words in (choices.OPTION_UNLIMITED, "no limit please", "carry on without a limit", "remove the cap", "unlimited", "sin límite"):
        note, unlimited = choices.carry_on(words)
        assert note == choices.UNLIMITED_NOTE and unlimited, words
    assert "plan" not in choices.UNLIMITED_NOTE and "going round in circles" in choices.UNLIMITED_NOTE


def test_a_message_with_no_limit_is_never_over_budget():
    spent = SimpleNamespace(unlimited=False, explaining=False, calls_used=lambda: MAX_MODEL_CALLS + 5)
    assert UsageMixin.over_budget(spent) is True
    spent.unlimited = True
    assert UsageMixin.over_budget(spent) is False


def test_a_follow_up_finds_the_work_folder_of_the_message_before_it_until_the_conversation_goes_quiet(tmp_path, monkeypatch):
    from cornet.tools import workshop
    made = []
    real = workshop.new_folder
    monkeypatch.setattr(workshop, "new_folder", lambda *a, **k: made.append(real(tmp_path)) or made[-1])
    cornet = SimpleNamespace(work_dir=None, work_at=0.0, budget_hit=False)
    first = Cornet.work(cornet)
    assert Cornet.work(cornet) == first and len(made) == 1                  # the next message works in the same folder
    cornet.work_at = time.time() - WORK_IDLE - 5
    assert Cornet.work(cornet) != first and len(made) == 2                  # half an hour of quiet: a fresh one


def test_a_real_agent_over_its_limit_stops_the_tool_and_offers_the_three_choices_once():
    from types import SimpleNamespace as NS
    asked = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    clarify=lambda question, answers: asked.append((answers, question)))
    cornet.explaining, cornet.runner, cornet.spent["calls"] = False, None, 99
    event = NS(tool_use={"name": "click", "input": {"x": 1, "y": 2}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
    cornet._gate(event)
    assert event.cancel_tool == gate.BUDGET_STOP and cornet.budget_hit and cornet.asked
    assert asked and asked[0][0] == [choices.OPTION_STOP, choices.OPTION_CONTINUE, choices.OPTION_UNLIMITED]
    cornet._gate(NS(tool_use={"name": "click", "input": {"x": 1, "y": 2}}, cancel_tool=None, interrupt=lambda *a, **k: "yes"))
    assert len(asked) == 1                                                  # offered once, not on every refused tool call


def test_a_list_number_or_an_abbreviation_does_not_end_the_first_sentence_that_is_read_aloud():
    from cornet.agent.core import first_sentence
    how = "To crop this image in Preview:\n\n1. Click the Markup checkbox in the toolbar so the selection tools show.\n2. Choose the Rectangular Selection tool."
    assert first_sentence(how) == "To crop this image in Preview:\n\n1. Click the Markup checkbox in the toolbar so the selection tools show."
    assert first_sentence("Use a tool, e.g. Preview, to crop it. Then save.") == "Use a tool, e.g. Preview, to crop it."
    assert first_sentence("Done. The file is saved.") == "Done." and first_sentence("One sentence only") == "One sentence only"
    assert first_sentence("Is it 3.5 inches? Yes.") == "Is it 3.5 inches?"


def test_the_end_check_is_told_about_searches_and_files_not_only_screen_actions():
    from types import SimpleNamespace as NS
    from cornet.agent.verify import VerifyMixin
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.activity_fn = lambda line: None
    for name, args in (("web_search", {"query": "November jobs report"}), ("read_page", {"url": "https://example.com/a"}), ("generate_image", {"prompt": "a robot"}), ("say", {"text": "hi"})):
        cornet._trace_call(NS(tool_use={"name": name, "input": args}))
    assert cornet.work_log == ["web_search November jobs report", "read_page https://example.com/a", "generate_image a robot"]   # talking is not evidence
    cornet.action_log = ["type_text {}"]
    text = VerifyMixin.plain_actions(cornet)
    assert "type_text" in text and "web_search November jobs report" in text and "not on the screen" in text


def test_an_alert_that_came_up_after_the_work_is_dealt_with_before_the_request_is_judged():
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.request = "send the message"
    assert cornet._alert_before_check() is False                                            # no alert function: nothing to do
    seen = []
    cornet.alert_fn = lambda touched, request: seen.append(request) or ("closed", "pressed Continue", "I pressed Continue on a sign-in prompt.")
    assert cornet._alert_before_check() is False and cornet.alerts_closed == 1 and cornet.alert_notes == ["I pressed Continue on a sign-in prompt."]
    cornet.alert_fn = lambda touched, request: ("stop", "the person was asked", "")
    assert cornet._alert_before_check() is True and cornet.gave_up                          # the person was asked: nothing to judge until they answer
    cornet.alert_fn = lambda touched, request: None
    assert cornet._alert_before_check() is False


def test_nothing_is_clicked_or_typed_while_the_mac_is_locked(monkeypatch):
    from types import SimpleNamespace as NS
    from cornet.tools import screenstate
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.explaining, cornet.runner = False, None
    monkeypatch.setattr(screenstate, "screen_locked", lambda: True)
    event = NS(tool_use={"name": "type_text", "input": {"text": "hunter2"}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
    cornet._gate(event)
    assert event.cancel_tool and "screen is locked" in event.cancel_tool
    look = NS(tool_use={"name": "say", "input": {"text": "hi"}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
    cornet._gate(look)
    assert look.cancel_tool is None                                      # talking and looking still work
    monkeypatch.setattr(screenstate, "screen_locked", lambda: False)
    again = NS(tool_use={"name": "type_text", "input": {"text": "x"}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
    cornet._gate(again)
    assert not (again.cancel_tool and "locked" in again.cancel_tool)
