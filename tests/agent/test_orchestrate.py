from types import SimpleNamespace

from cornet.agent import orchestrate
from cornet.agent.orchestrate import escape_action, plan


def jev(explain=False, ask=False, hints=()):
    return lambda text, rules, key: SimpleNamespace(source="jev", explain=explain, ask=ask, hints=hints)


def kwargs(**over):
    base = dict(dev=True, intent_on=True, ask_on=True, asked_before=False, fast_mode="on", key="k", rules=lambda q: False,
                decide=jev(), route=lambda q, k: None)
    return base | over


def test_a_release_build_goes_straight_to_the_agent():
    seen = []
    result = plan("open Chrome", **kwargs(dev=False, decide=lambda *a: seen.append(a), route=lambda *a: seen.append(a)))
    assert result.kind == "agent" and result.explain is None and not seen


def test_intent_asks_one_question_unless_it_was_just_asked():
    assert plan("hmm", **kwargs(decide=jev(ask=True))).kind == "clarify"
    assert plan("hmm", **kwargs(decide=jev(ask=True), asked_before=True)).kind == "agent"
    assert plan("hmm", **kwargs(decide=jev(ask=True), ask_on=False)).kind == "agent"


def test_intent_sets_explain_and_hints_and_an_explanation_skips_the_fast_path():
    called = []
    result = plan("what is this", **kwargs(decide=jev(explain=True, hints=("be brief",)), route=lambda *a: called.append(a)))
    assert result.explain is True and result.hints == ("be brief",) and not called


def test_the_fast_path_takes_a_single_open_and_shadow_only_logs():
    found = SimpleNamespace(fast=True, op="open_app", app="Slack")
    assert plan("open Slack", **kwargs(route=lambda q, k: found)).kind == "fast"
    assert plan("open Slack", **kwargs(route=lambda q, k: SimpleNamespace(fast=True, op="scroll", app=None))).kind == "agent"
    assert plan("open Slack", **kwargs(route=lambda q, k: SimpleNamespace(fast=False, op="llm", app=None))).kind == "agent"
    shadow = plan("open Slack", **kwargs(fast_mode="shadow", route=lambda q, k: 1 / 0))
    assert shadow.kind == "agent" and shadow.shadow


def test_escape_stops_anything_running_whoever_has_the_keyboard():
    idle = dict(working=False, spins=False, typing=False, bubble_visible=False, approval_pending=False)
    assert escape_action(**idle) == "stop"                                           # nothing on screen: it still sets the interrupt
    assert escape_action(**idle | {"typing": True}) == "box"                          # the reply box has it
    assert escape_action(**idle | {"bubble_visible": True}) == "dismiss"              # an answer is showing
    assert escape_action(**idle | {"typing": True, "working": True}) == "stop"        # queued message being typed while it works: stop, not box
    assert escape_action(**idle | {"bubble_visible": True, "spins": True}) == "stop"
    assert escape_action(**idle | {"typing": True, "approval_pending": True}) == "stop"


def test_a_live_phrase_runs_only_when_the_route_is_sure_and_nothing_is_strict():
    found = SimpleNamespace(fast=True, op="open_app", app="Slack", why="")
    never = lambda *a: 1 / 0
    assert orchestrate.live_route("open slack", "k", False, lambda t: False, route=lambda t, k: found) is found
    assert orchestrate.live_route("open slack", None, False, lambda t: False, route=never) is None
    assert orchestrate.live_route("open slack", "k", True, lambda t: False, route=never) is None     # ask-before-every-action
    assert orchestrate.live_route("what is slack", "k", False, lambda t: True, route=never) is None  # an explanation request
    assert orchestrate.live_route("open slack", "k", False, lambda t: False, route=lambda t, k: SimpleNamespace(fast=False, op="llm", app=None, why="x")) is None
    assert orchestrate.live_route("open slack", "k", False, lambda t: False, route=lambda t, k: None) is None


def test_the_speech_queue_speaks_in_order_drops_on_interrupt_and_survives_an_error():
    import threading
    from cornet.voice.speech_queue import SpeechQueue
    spoken, stop, errors = [], {"on": False}, []

    def say(text, lang, started):
        if text == "boom":
            raise RuntimeError("tts")
        spoken.append(text)

    queue = SpeechQueue(say, lambda: stop["on"], lambda: None, errors.append)
    for text in ("one", "boom", "two"):
        queue.put(text, "en", threading.Event())
    queue.drain()
    assert spoken == ["one", "two"] and len(errors) == 1
    stop["on"] = True
    started = threading.Event()
    queue.put("three", "en", started)
    queue.drain()
    assert spoken == ["one", "two"] and started.is_set()          # dropped, and whoever waits for it to start is released


def test_a_greeting_or_thanks_is_answered_in_words_with_no_screen():
    from cornet.agent import intent
    for text in ("hi", "Hey Cornet!", "hola", "thanks", "gracias", "good morning", "how are you?", "buenos días Cornet"):
        assert intent.is_chat(text), text
    for text in ("hi can you open Slack", "thanks, now close it", "what is this", "hello world program in python", "do it"):
        assert not intent.is_chat(text), text
    assert plan("hi", **kwargs(decide=lambda *a: 1 / 0)).kind == "chat"                     # rules: Jev is not even asked
    assert plan("hi", **kwargs(dev=False)).kind == "chat"                                     # nor in a release build
    asked = SimpleNamespace(source="jev", explain=False, ask=False, hints=(), chat=True)
    assert plan("what's up with you lately", **kwargs(decide=lambda *a: asked)).kind == "chat"   # Jev: nothing here needs the screen
    assert plan("open Slack", **kwargs(decide=jev())).kind == "agent"


def test_a_pointed_request_skips_the_greeting_shortcut_and_the_fast_path_but_still_decides_explain_or_act():
    found = SimpleNamespace(fast=True, op="open_app", app="Slack")
    asked = []
    decide = lambda *a: (asked.append(1), SimpleNamespace(source="jev", explain=True, ask=False, hints=(), chat=True))[1]
    result = plan("open Slack", **kwargs(decide=decide, route=lambda q, k: found, pointed=True))
    assert asked and result.kind == "agent" and result.explain is True and result.found is None     # intent asked; not chat, not fast
    assert plan("thanks", **kwargs(decide=jev(), pointed=True)).kind == "agent"                    # not a greeting when pointing at something
