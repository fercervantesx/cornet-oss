import math

import pytest

from cornet.agent import jevmodel, localjev
from cornet.agent import local_model

BODY = {"model": "jev-latest", "state": {"request": "empty the trash"},
        "questions": {"destroys": {"type": "noul", "instructions": "It deletes for good."},
                      "intent": {"type": "choice", "instructions": "Which?", "criteria": {"explain": "tell", "act": "do", "other": "else"}}}}


def reply(**letter_logprobs):
    """What llama-server answers for max_tokens=1 with logprobs: the likeliest first tokens, the letters among them."""
    return {"choices": [{"logprobs": {"content": [{"top_logprobs": [{"token": t, "logprob": math.log(p)} for t, p in letter_logprobs.items()]}]}}]}


def test_a_yes_no_question_gets_the_probability_of_the_yes_letter(monkeypatch):
    sent = []
    monkeypatch.setattr(localjev, "_post", lambda url, body, timeout: sent.append(body) or reply(A=0.6, B=0.2, **{"<|channel>": 0.1}))
    answer = localjev.answer("http://x", BODY["state"], BODY["questions"]["destroys"], 1.0)
    assert answer["type"] == "noul" and answer["noul"] == pytest.approx(0.75)   # 0.6 of the 0.8 on the two letters: the thought-start token is left out
    assert sent[0]["max_tokens"] == 1 and sent[0]["chat_template_kwargs"] == {"enable_thinking": False}   # a thought first would leave the letters meaningless


def test_a_choice_question_gets_its_options_as_letters_and_names_back(monkeypatch):
    sent = []
    monkeypatch.setattr(localjev, "_post", lambda url, body, timeout: sent.append(body) or reply(B=0.7, A=0.1, C=0.2))
    answer = localjev.answer("http://x", BODY["state"], BODY["questions"]["intent"], 1.0)
    assert answer["choice"] == "act" and answer["probabilities"] == pytest.approx({"explain": 0.1, "act": 0.7, "other": 0.2})
    system, user = sent[0]["messages"][0]["content"], sent[0]["messages"][1]["content"]
    assert "A. tell" in system and "empty the trash" in user and "A. tell" not in user   # the options with the question, the state alone after them


def test_no_option_letter_among_the_first_tokens_is_an_error_not_a_guess(monkeypatch):
    monkeypatch.setattr(localjev, "_post", lambda url, body, timeout: reply(**{"<|channel>": 0.99}))
    with pytest.raises(ValueError):
        localjev.answer("http://x", BODY["state"], BODY["questions"]["destroys"], 1.0)


def test_ask_wire_with_a_local_key_asks_every_question_on_this_mac_and_never_the_network(monkeypatch):
    monkeypatch.setattr(localjev, "_post", lambda url, body, timeout: reply(A=0.9, B=0.1, C=0.0001))
    monkeypatch.setattr(jevmodel.jevnet, "post", lambda *a, **k: pytest.fail("a local key must not reach TypeSafe"))
    answers = jevmodel.ask_wire(BODY, localjev.Local("http://127.0.0.1:1"), "unused", 1.0)
    assert set(answers) == {"destroys", "intent"} and answers["destroys"]["noul"] == pytest.approx(0.9)
    assert answers["intent"]["choice"] == "explain"


def test_the_local_key_is_used_only_when_the_setting_is_on_and_the_engine_is_running(monkeypatch):
    from cornet.loop.approvals import ApprovalsMixin
    settings = {"local_decisions": True, "provider": "local"}
    probe = type("P", (ApprovalsMixin,), {"get_settings": lambda self: settings})()
    monkeypatch.setattr(local_model.SERVER, "running", lambda model=None: False)
    assert probe.jev_key() is None                                   # engine not running: the rules decide, as with every local model
    monkeypatch.setattr(local_model.SERVER, "running", lambda model=None: True)
    monkeypatch.setattr(local_model.SERVER, "port", 5555)
    assert probe.jev_key() == localjev.Local("http://127.0.0.1:5555") and probe.jev_shot() is None   # no picture is taken for it
    settings["local_decisions"] = False
    assert probe.jev_key() is None


def test_intent_asks_a_local_engine_only_the_two_questions_that_decide_something(monkeypatch):
    from cornet.agent import intent
    asked = []

    def fake(body, key, url, timeout):
        asked.append((sorted(body["questions"]), timeout))
        return {"intent": {"type": "choice", "choice": "explain", "probabilities": {"explain": 0.9, "act": 0.05, "other": 0.05}}, "chat": {"type": "noul", "noul": 0.1}}

    monkeypatch.setattr(intent.jevmodel, "ask_wire", fake)
    decision = intent.decide("what does this error mean", lambda text: False, localjev.Local("http://x"))
    assert asked == [(["chat", "intent"], intent.LOCAL_TIMEOUT)] and decision.source == "jev" and decision.explain


def test_decisions_not_yet_measured_on_a_local_model_stay_with_the_rules():
    from cornet.agent import alerts, fastpath, jev_check, risk
    key, never = localjev.Local("http://x"), lambda *a, **k: pytest.fail("a local key must not be asked this yet")
    assert risk.score("empty the trash", "click_label", {"label": "Empty"}, "button Empty Trash", key, ask=never) is None
    assert fastpath._route("open Safari", key, apps={}, ask=never) is None
    assert jev_check.completed("open Safari", None, "Safari is in front", "", key) is None
    alert = alerts.Alert("Finder", "Move to Trash?", [("@b0", "Cancel"), ("@b1", "OK")])
    assert alerts.judge(alert, "tidy up", key, ask=never).ok is False
    assert alerts.carry_on(alert, "tidy up", key, ask=never) == ("@b1", "OK")   # the plain rule: the last button that is not a way of backing out
