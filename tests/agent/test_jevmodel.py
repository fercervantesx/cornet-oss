from cornet.agent import jevmodel
from cornet.agent import jevnet

RAW = {"yes": {"type": "noul", "noul": 0.93}, "pick": {"type": "choice", "choice": "b", "probabilities": {"a": 0.2, "b": 0.8}}}


def test_the_question_wire_format_round_trips_with_criteria_and_without_instructions():
    choice = {"type": "choice", "criteria": {"a": "first", "b": "second"}}
    assert jevmodel.to_wire(jevmodel.to_question(choice)) == choice
    both = {"type": "choice", "instructions": "Which?", "criteria": {"a": "x"}}
    assert jevmodel.to_wire(jevmodel.to_question(both)) == both
    assert jevmodel.to_wire(jevmodel.to_question({"type": "noul", "instructions": "Is it?"})) == {"type": "noul", "instructions": "Is it?"}


def test_answers_keep_their_raw_probabilities_and_the_screen_and_state_reach_the_wire(monkeypatch):
    sent = []
    monkeypatch.setattr(jevnet, "post", lambda body, key, url, timeout: sent.append(body) or RAW)
    body = {"model": "jev-latest", "state": {"request": "tidy", "screen": "screen-1"}, "assets": {"screen-1": {"type": "image"}},
            "questions": {"yes": {"type": "noul", "instructions": "Is it?"}, "pick": {"type": "choice", "instructions": "Which?", "criteria": {"a": "x", "b": "y"}}}}
    assert jevmodel.ask_wire(body, "k", jevnet.TYPESAFE_URL, 1.0) == RAW
    assert sent[0]["state"] == body["state"] and sent[0]["assets"] == body["assets"] and sent[0]["questions"] == body["questions"]
