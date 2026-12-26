import queue
import threading

import pytest

from cornet.loop import handoff


class FakeLoop(handoff.HandoffMixin):
    def __init__(self):
        self.events = queue.Queue()
        self.state = {}
        self.settings = {"language": "auto"}
        self.ask_ui = None
        self.processed = []

    def get_settings(self):
        return self.settings

    def status(self, text):
        pass

    def caption(self, text):
        pass

    def process(self, question, capture_fn, settings, screenshot=True, mode=None):
        self.processed.append((question, mode, dict(self.state)))
        self.handoff_sink.append("Click the blue Create client button.")   # what output.say would add while Cornet speaks


def test_a_handed_off_request_runs_on_the_loop_and_its_answer_goes_back_to_the_caller():
    loop = FakeLoop()
    threading.Thread(target=lambda: loop.run_handoff(loop.events.get(timeout=5)), daemon=True).start()
    assert loop.handoff_ask("Show me Create client", "guide") == "Click the blue Create client button."
    question, mode, state = loop.processed[0]
    assert mode == "guide" and "Do not click, type or change anything yourself" in question and question.startswith("Show me Create client")
    assert state["silent"] is False                   # a walkthrough is spoken as well as shown
    assert loop.handoff_sink is None                  # nothing keeps collecting after the request


def test_a_failure_in_the_request_is_reported_to_the_caller_not_raised_in_the_loop(monkeypatch):
    loop = FakeLoop()
    monkeypatch.setattr(handoff, "log_exception", lambda where: None)
    loop.process = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("model unreachable"))
    threading.Thread(target=lambda: loop.run_handoff(loop.events.get(timeout=5)), daemon=True).start()
    assert "could not do that: model unreachable" in loop.handoff_ask("do it", "ask")


def test_looking_is_refused_while_an_excluded_app_is_showing(monkeypatch):
    loop = FakeLoop()
    monkeypatch.setattr(handoff.exclusions, "showing", lambda excluded: "Mail")
    with pytest.raises(ValueError, match="excluded"):
        loop.handoff_look()
