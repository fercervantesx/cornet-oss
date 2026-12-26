from cornet.agent import alerts
from cornet.loop import alert_press


def test_the_next_way_is_tried_only_while_the_alert_is_still_there():
    seen = []
    state = {"open": True}

    def first():
        seen.append("press")                       # reports success but does nothing: a system prompt ignoring a synthetic click

    def second():
        seen.append("accessibility")
        state["open"] = False

    worked = alert_press.press_until_gone([("press", first), ("accessibility", second)], lambda: not state["open"], settle=0, sleep=lambda s: None)
    assert worked == "accessibility" and seen == ["press", "accessibility"]
    state["open"] = True
    assert alert_press.press_until_gone([("press", first)], lambda: not state["open"], settle=0, sleep=lambda s: None) is None   # nothing closed it: the person is told
    assert alert_press.press_until_gone([("boom", lambda: 1 / 0), ("ok", second)], lambda: not state["open"], settle=0, sleep=lambda s: None) == "ok"   # a way that raises is skipped


def test_the_person_saying_allow_is_consent_and_a_longer_sentence_is_not():
    for yes in ("Allow", "yeah allow", "Click allow", "Allow all of them", "Maybe press return"[:0] + "ok", "Please allow it"):
        assert alerts.user_said_allow(yes), yes
    for no in ("Allow me to explain how this works", "don't allow", "why can't you click allow", "Maybe press return"):
        assert not alerts.user_said_allow(no), no
    assert alerts.user_said_allow("Allow\n(You were interrupted in the middle of the earlier request: ...)")


def test_a_terminal_window_and_a_big_window_are_not_alerts():
    def window(owner, w, h):
        return {"kCGWindowOwnerName": owner, "kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowBounds": {"X": 0, "Y": 0, "Width": w, "Height": h}, "kCGWindowName": "", "kCGWindowNumber": 7}
    task = window("Finder", 1200, 800)
    assert alerts.foreign_alert({"finder"}, (1512, 982), [window("Terminal", 600, 400), task]) is None
    assert alerts.foreign_alert({"finder"}, (1512, 982), [window("SomeApp", 1000, 700), task]) is None
    assert alerts.foreign_alert({"finder"}, (1512, 982), [window("UserNotificationCenter", 260, 220), task]).owner == "UserNotificationCenter"
