"""What an action did to the screen, and the refusals of actions that did nothing (agent/observe.py)."""


def test_actions_report_what_they_changed_on_the_screen(monkeypatch):
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    from cornet.agent.observe import describe_change
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 0)
    blank = np.full((100, 160), 240, dtype=np.int16)
    dialog = blank.copy(); dialog[30:60, 40:120] = 20                    # a window opens in the middle
    assert describe_change(blank, blank)[1] == "No visible change on the screen."
    share, words = describe_change(blank, dialog)
    assert "changed" in words and "x 250-750" in words and "y 300-600" in words and 0.1 < share < 0.2
    assert "Most of the screen" in describe_change(blank, np.zeros_like(blank))[1]
    frames = iter([blank, blank, blank, blank, dialog])                  # before, after, (second wait) after; then before, after
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, probe=lambda: next(frames))
    assert cornet.observed("clicked", lambda: None).startswith("clicked. No visible change on the screen.")
    assert "The screen changed" in cornet.observed("clicked", lambda: None)


def test_an_action_that_changed_nothing_is_not_repeated_blindly(monkeypatch):
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 0)
    blank = np.full((100, 160), 240, dtype=np.int16)
    changed = blank.copy(); changed[20:70, 20:100] = 0
    frames = iter([blank, blank, blank,          # click 1: nothing happens
                   blank, changed])              # a different click: the screen changes
    ran = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, probe=lambda: next(frames))
    assert "No visible change" in cornet.observed("clicked", lambda: ran.append(1), key=("click", 700, 200))
    refused = cornet.observed("clicked", lambda: ran.append(2), key=("click", 700, 200))
    assert refused.startswith("Not done") and ran == [1]                                  # the repeat never ran
    assert "changed" in cornet.observed("clicked", lambda: ran.append(3), key=("click", 300, 300)) and ran == [1, 3]


def test_guessing_stops_after_a_run_of_actions_that_changed_nothing(monkeypatch):
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 0)
    blank = np.full((100, 160), 240, dtype=np.int16)
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, probe=lambda: blank)
    ran = []
    for n in range(observe.STALL_LIMIT):   # different spots, none does anything
        cornet.observed("clicked", lambda: ran.append(n), key=("click", n, n))
    refused = cornet.observed("clicked", lambda: ran.append("late"), key=("click", 900, 900))
    assert refused.startswith("Not done") and "read_app" in refused and "late" not in ran
    cornet.observed("done", lambda: ran.append("control"), key=("press_control", "@a:e1"))   # a control reference is still allowed
    assert "control" in ran
    cornet.stalled = 0                                                                        # reading the controls lifts the stop
    cornet.observed("clicked", lambda: ran.append("again"), key=("click", 901, 901))
    assert "again" in ran


def test_repeating_a_refused_action_ends_the_round(monkeypatch):
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 0)
    blank = np.full((100, 160), 240, dtype=np.int16)
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, probe=lambda: blank)
    cancelled = []
    cornet.runner = type("R", (), {"cancel": lambda self, **kw: cancelled.append(kw)})()
    key = ("click", 435, 260)
    cornet.observed("clicked", lambda: None, key=key)           # does nothing: remembered
    answers = [cornet.observed("clicked", lambda: None, key=key) for _ in range(observe.REFUSED_LIMIT)]
    assert answers[0].startswith("Not done") and answers[-1].startswith("Stop:") and cancelled and cornet.looked


def test_a_slow_app_that_answers_after_the_usual_wait_is_not_reported_as_unchanged(monkeypatch):
    # Figma opened a template panel about two seconds after the click, and "No visible change" made a click that had worked look failed.
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 1.0); monkeypatch.setattr(observe, "POLL", 0.25)
    monkeypatch.setattr(observe.time, "sleep", lambda seconds: None)
    blank = np.full((100, 160), 240, dtype=np.int16)
    panel = blank.copy(); panel[10:90, 10:70] = 0
    frames = iter([blank, blank, blank, blank, blank, panel])             # before; after; the second wait; two quiet polls; then the panel appears
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False, probe=lambda: next(frames))
    assert "The screen changed" in cornet.observed("clicked", lambda: None, key=("click", 98, 169)) and not cornet.misses   # and it is not remembered as a click that did nothing


def test_select_all_after_a_click_that_did_not_move_focus_is_refused(monkeypatch):
    """The Confluence trace: a click on the title left focus in the body, then Cmd+A and typing replaced the body."""
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    from cornet.agent.toolset.mouse_and_keys import tools
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 0)
    blank = np.full((100, 160), 240, dtype=np.int16)
    pressed = []

    class Desk:
        focus = 'Window "Page"; focus: TextArea "Body"'
        def where(self): return self.focus
        def focused_role(self): return "AXTextArea"
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda action, data: pressed.append(action), confirm=lambda r: True,
                    stopped=lambda: False, probe=lambda: blank)
    cornet.desk = Desk()
    click, press_key = (next(t for t in tools(cornet) if t.tool_name == name) for name in ("click", "press_key"))
    click(x=500, y=250)                                                          # nothing changed and focus stayed in the body
    assert press_key(key="a", modifiers=["cmd"]).startswith("Not done: the last click did not move the keyboard focus") and "press_key" not in pressed
    Desk.focus = 'Window "Page"; focus: TextField "Title"'                      # the click did land: select all is fine
    assert not press_key(key="a", modifiers=["cmd"]).startswith("Not done") and "press_key" in pressed


def test_a_change_is_placed_in_percent_for_a_model_that_points_in_pixels_of_its_image():
    import numpy as np
    from cornet.agent.observe import describe_change
    blank = np.full((100, 160), 240, dtype=np.int16)
    dialog = blank.copy(); dialog[30:60, 40:120] = 20                    # the same window as the test above
    assert "x 250-750, y 300-600" in describe_change(blank, dialog)[1]   # 0-1000, the scale of Gemma and Gemini
    words = describe_change(blank, dialog, percent=True)[1]
    assert "x 25%-75%, y 30%-60%" in words and "250" not in words


def test_an_action_reports_its_effect_in_the_scale_the_model_points_in(monkeypatch):
    import numpy as np
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    monkeypatch.setattr(observe, "SETTLE", 0); monkeypatch.setattr(observe, "SETTLE_AGAIN", 0); monkeypatch.setattr(observe, "SETTLE_SLOW", 0)
    blank = np.full((100, 160), 240, dtype=np.int16)
    dialog = blank.copy(); dialog[30:60, 40:120] = 20
    for space, said in (("norm1000", "x 250-750, y 300-600"), ("abs_resized", "x 25%-75%, y 30%-60%")):
        frames = iter([blank, dialog])
        cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": space, "max_edge": 1568},
                        say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                        stopped=lambda: False, probe=lambda: next(frames))
        assert said in cornet.observed("clicked", lambda: None)
