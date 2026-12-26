"""One conversation with the agent: its history, prompts by style and call, memory, restoring, and what it says while it acts
(agent/core.py, history.py, prompts.py)."""

from cornet.agent.history import is_idle
from cornet.agent.history import strip_old_images


def test_strip_old_images_keeps_text():
    messages = [
        {"role": "user", "content": [{"image": {"format": "jpeg", "source": {"bytes": b"x"}}}, {"text": "hi"}]},
        {"role": "assistant", "content": [{"text": "hello"}]},
    ]
    strip_old_images(messages)
    assert messages[0]["content"] == [{"text": "[earlier screenshot omitted]"}, {"text": "hi"}]
    assert messages[1]["content"] == [{"text": "hello"}]


def test_idle_reset_rule():
    assert not is_idle(0.0, 1000.0)  # first turn: nothing to reset
    assert not is_idle(1000.0, 1200.0)  # 200 s of silence
    assert not is_idle(1000.0, 2500.0)  # 25 minutes: still the same conversation
    assert is_idle(1000.0, 3000.0)  # 33 minutes of silence


def test_the_answer_style_follows_where_the_answer_goes():
    from cornet.agent.prompts import CALL_PROMPTS, STYLES
    from cornet.agent.core import Cornet
    from cornet.loop.providers import load_profile
    cornet = Cornet(load_profile("gemma-local") | {"provider": "gemini", "api_key": "x"}, say=lambda *a: None, point=lambda *a: None, act=lambda *a: None,
                    confirm=lambda reasons: True, stopped=lambda: False)
    assert STYLES["spoken"] in cornet.agent.system_prompt and STYLES["text"] not in cornet.agent.system_prompt   # safe default
    cornet.set_style("text")
    for agent in (cornet.agent, cornet.explainer):
        assert STYLES["text"] in agent.system_prompt and STYLES["spoken"] not in agent.system_prompt
    assert "as fully as the question deserves" in cornet.agent.system_prompt
    cornet.set_call("es")   # a call is spoken: its rules and the spoken style go together, and survive a style change
    cornet.set_style("spoken")
    assert STYLES["spoken"] in cornet.agent.system_prompt and CALL_PROMPTS["es"] in cornet.agent.system_prompt
    cornet.set_call(None)
    assert CALL_PROMPTS["es"] not in cornet.agent.system_prompt and STYLES["spoken"] in cornet.agent.system_prompt


def test_call_mode_adds_its_instructions_to_the_system_prompt():
    from cornet.agent.prompts import CALL_PROMPTS
    from cornet.agent.core import Cornet
    from cornet.loop.providers import load_profile
    cornet = Cornet(load_profile("gemma-local") | {"provider": "gemini", "api_key": "x"}, say=lambda *a: None, point=lambda *a: None, act=lambda *a: None,
                    confirm=lambda reasons: True, stopped=lambda: False)
    normal, normal_explainer = cornet.agent.system_prompt, cornet.explainer.system_prompt
    assert "llamada" not in normal
    assert "THIS REQUEST IS A TASK" in normal and "THIS REQUEST IS A QUESTION" in normal_explainer   # each kind of request has its own note
    cornet.set_call("es")
    for agent in (cornet.agent, cornet.explainer):  # both share the call instructions
        assert CALL_PROMPTS["es"] in agent.system_prompt and "algo más" in agent.system_prompt
    cornet.set_call(None)
    assert cornet.agent.system_prompt == normal and cornet.explainer.system_prompt == normal_explainer


def test_memory_notes_are_kept_in_a_folder_and_can_be_forgotten(tmp_path):
    from cornet.agent import memory
    from cornet.agent.core import Cornet
    manager = memory.manager(tmp_path)
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, memory=manager)
    for agent in (cornet.agent, cornet.explainer):   # the explainer shares the conversation, so it shares the notes
        assert {"search_memory", "add_memory"} <= set(agent.tool_registry.registry)
    assert "search_memory" in cornet.agent.system_prompt and "Never save passwords" in cornet.agent.system_prompt
    (tmp_path / "memory" / "cornet").mkdir(parents=True)
    (tmp_path / "memory" / "cornet" / "name.md").write_text("# Name\nSam")
    memory.forget(tmp_path)
    assert not (tmp_path / "memory").exists()


def test_a_claim_made_after_acting_is_spoken_only_once_the_screen_is_checked():
    from cornet.agent.core import Cornet
    said = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda text, language="": said.append(text), point=lambda *a: None, act=lambda *a: None,
                    confirm=lambda r: True, stopped=lambda: False, screen=lambda: b"")
    cornet.explaining = False
    cornet.agent.tool.say(text="Before acting")
    cornet.task_calls = 1
    cornet.agent.tool.say(text="All done")
    assert said == ["Before acting"] and cornet.held == [("All done", "")]   # held back: the check has not run yet


def test_an_unanswered_approval_does_not_poison_the_next_request():
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.agent.messages.append({"role": "assistant", "content": [{"toolUse": {"toolUseId": "t", "name": "click", "input": {}}}]})
    cornet.agent._interrupt_state.activate()                        # an approval card failed before it was answered
    cornet._recover()
    assert not cornet.agent._interrupt_state.activated and cornet.agent.messages == []


def test_a_restored_conversation_gives_the_model_its_history_back():
    from cornet.agent.core import Cornet
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    cornet.restore([("assistant", "stray"), ("user", "one"), ("user", "two"), ("assistant", "answer")])
    assert [m["role"] for m in cornet.agent.messages] == ["user", "assistant"]            # starts with the user, roles alternate
    assert cornet.agent.messages[0]["content"] == [{"text": "one"}, {"text": "two"}]


def test_a_question_is_explained_even_when_the_turn_carries_the_image_note_and_tools_run_in_order():
    from cornet.agent.core import Cornet
    from cornet.agent.request_rules import is_explanation_request
    from strands.tools.executors import SequentialToolExecutor
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    for agent in (cornet.agent, cornet.explainer):
        assert isinstance(agent.tool_executor, SequentialToolExecutor)   # say, point and act used to run all at once
    noted = "how can I save this?\n(The image is 1568x662 pixels. Give point and click coordinates in pixels of this image.)"
    assert not is_explanation_request(noted)              # the old input: the note hid the question mark
    cornet.run_turn = None
    ran = {}
    cornet.explainer = type("A", (), {"_interrupt_state": type("S", (), {"activated": False})(), "messages": cornet.agent.messages,
                                      "__call__": lambda self, *a, **k: ran.setdefault("explainer", True) and None})()
    cornet.agent._interrupt_state.activated = False
    try:
        cornet.turn(b"x", noted, task="how can I save this?")
    except Exception:
        pass   # only the choice of agent matters here
    assert cornet.explaining


def test_a_retry_after_a_failed_attempt_says_which_actions_were_already_carried_out(monkeypatch):
    """The failed attempt is rolled back, so without a note the model would click or type the same thing again."""
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    from cornet.agent import core
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    screen=lambda: b"fresh-screen")
    seen = []

    class Runner:
        messages = cornet.agent.messages
        _interrupt_state = SimpleNamespace(activated=False)
        event_loop_metrics = SimpleNamespace(accumulated_usage={}, cycle_count=0)

        def __call__(self, message):
            seen.append(message)
            if len(seen) == 1:   # the first attempt types a line, then the model call fails
                cornet.task_calls += 1
                cornet.action_log.append('type_text {"text": "hello"}')
                self.messages.append({"role": "user", "content": [{"text": "x"}]})
                raise ConnectionError("Connection error.")
            return SimpleNamespace(stop_reason="end_turn", interrupts=[], __str__=lambda s: "done")
    runner = Runner()
    cornet.agent = runner
    cornet.explainer = runner
    cornet.turn(b"old-screen", "type hello into the box", explain=False)
    assert len(seen) == 2
    first_text = [b["text"] for b in seen[0] if "text" in b][0]
    retry_text = [b["text"] for b in seen[1] if "text" in b][0]
    assert "already been carried out" not in first_text
    assert "already been carried out" in retry_text and 'type_text {"text": "hello"}' in retry_text and "do not repeat" in retry_text
    assert seen[1][0]["image"]["source"]["bytes"] == b"fresh-screen"                       # and the picture is the screen as it is now
    assert len(cornet.agent.messages) == 0 or cornet.agent.messages[0]["content"] != [{"text": "x"}]   # the failed attempt itself stays rolled back
