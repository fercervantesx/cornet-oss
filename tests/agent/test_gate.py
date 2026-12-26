"""The approval gate (agent/gate.py)."""


def test_the_gate_asks_only_for_sensitive_actions_and_long_plans():
    from types import SimpleNamespace
    from cornet.agent.core import Cornet

    class Desk:
        def available(self): return True
        def describe(self, ref): return {"@a": "button 'Send'", "@b": "button 'Save'"}[ref]

    asked = []

    def event(name, **args):
        def interrupt(kind, reason):
            asked.append((kind, reason["action"]))
            return answers.pop(0) if answers else "yes"
        return SimpleNamespace(tool_use={"name": name, "input": args}, cancel_tool=None, interrupt=interrupt)

    answers = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, desk=Desk(), plan_steps=lambda: 3)
    cornet.explaining = False

    def run(name, **args):
        e = event(name, **args)
        cornet._gate(e)
        return e

    run("plan", steps=["a", "b"]); run("press_control", ref="@b"); run("type_text", text="hello")
    assert asked == []                                              # a short plan and ordinary actions: no questions
    run("press_control", ref="@a")
    assert asked == [("confirm-action", "press_control")]           # Send always asks
    answers.append("no")
    assert run("press_control", ref="@a").cancel_tool and len(asked) == 2   # and a no stops it
    asked.clear(); cornet.calls = 0; cornet.task_calls = 0
    answers.append("no")
    assert run("plan", steps=list("abcde")).cancel_tool and asked == [("confirm-plan", "plan")]   # a long plan asks once; no = stop
    asked.clear(); cornet.calls = 3; cornet.task_calls = 3
    run("press_key", key="s", modifiers=["cmd"])                    # the fourth action without an approved plan
    assert asked == [("confirm-plan", "continue")]
    run("press_key", key="s", modifiers=["cmd"]); run("press_key", key="s", modifiers=["cmd"])
    assert len(asked) == 1                                          # approved once for the rest of the turn
    cornet.confirm_required = lambda: True
    run("press_control", ref="@b")
    assert asked[-1] == ("confirm-action", "press_control")         # the strict setting asks about everything


def test_refs_urls_and_a_user_who_moved_to_another_app():
    from cornet.agent.core import Cornet
    from cornet.agent.toolset.common import allowed_url, qualified
    assert qualified("s1:e19") == "@s1:e19" and qualified("@s1:e19") == "@s1:e19" and qualified("") == ""
    assert allowed_url("https://fireworks.ai/") and allowed_url("x-apple.systempreferences:com.apple.BluetoothSettings")
    assert not allowed_url("tel:+18885551212") and not allowed_url("facetime://x") and not allowed_url("file:///etc/passwd")
    front = ["System Settings"]
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    front_app=lambda: front[0])
    cornet.last_app = "System Settings"
    assert not cornet.user_moved_on()                       # still in the same app
    front[0] = "Ghostty"
    assert cornet.user_moved_on()                           # the user went elsewhere: no more checking, no more acting
    from types import SimpleNamespace
    event = SimpleNamespace(tool_use={"name": "click", "input": {"x": 1, "y": 2}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
    cornet.explaining = False; cornet.calls = 0
    cornet._gate(event)
    assert event.cancel_tool and "switched to another app" in event.cancel_tool          # an action is refused, with the reason
    event2 = SimpleNamespace(tool_use={"name": "open_app", "input": {"name": "Notes"}}, cancel_tool=None, interrupt=lambda *a, **k: "yes")
    cornet._gate(event2)
    assert event2.cancel_tool is None                                                    # opening an app is how a task moves on
