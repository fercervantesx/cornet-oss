import pytest

from cornet.tools import inject


def test_named_keys_resolve_to_their_codes():
    assert inject.key_code("enter") == inject.key_code("Return") == 36
    assert inject.key_code("esc") == inject.key_code("escape") == 53
    assert inject.key_code("F5") == 96
    assert inject.key_code("arrow_up") == inject.key_code("up") == 126
    assert inject.key_code("pageup") == inject.key_code("page_up") == 116
    assert inject.key_code("delete") == inject.key_code("backspace") == 51   # a Mac's "delete" key is backspace


def test_letters_come_from_the_layout_and_agree_with_the_us_table_on_a_us_layout():
    assert inject.key_code("s") == 1 and inject.key_code("c") == 8 and inject.key_code("S") == 1


def test_unknown_keys_and_modifiers_give_a_clear_error():
    with pytest.raises(ValueError, match="unknown key"):
        inject.key_code("hyper")
    with pytest.raises(ValueError, match="unknown modifier"):
        inject.flags_for(["cmd", "super"])


def test_modifier_flags_combine():
    flags = inject.flags_for(["cmd", "Shift", "option"])
    assert flags == inject.MODIFIERS["cmd"] | inject.MODIFIERS["shift"] | inject.MODIFIERS["alt"]
    assert inject.flags_for([]) == 0


def test_the_us_table_covers_the_letters_and_digits():
    assert all(ch in inject.US_KEYS for ch in "abcdefghijklmnopqrstuvwxyz0123456789")


def test_a_layout_that_cannot_be_read_falls_back_to_the_us_table(monkeypatch):
    monkeypatch.setattr(inject, "_layout_keys", None)
    monkeypatch.setattr(inject, "_read_layout", lambda: (_ for _ in ()).throw(OSError("no layout API")))
    assert inject.layout_keys() == inject.US_KEYS
    monkeypatch.setattr(inject, "_layout_keys", None)   # leave no trace for other tests


def test_cornets_own_key_presses_are_marked_so_the_listener_ignores_them(monkeypatch):
    import Quartz as Q
    from cornet.app import hotkey
    from cornet.tools import inject
    posted = []
    monkeypatch.setattr(Q, "CGEventPost", lambda tap, event: posted.append(event))
    inject.press_key("esc")
    assert posted and all(Q.CGEventGetIntegerValueField(e, Q.kCGEventSourceUserData) == hotkey.INJECTED for e in posted)


def test_the_window_that_would_receive_a_press_is_the_frontmost_one_under_the_point_that_is_not_ours():
    from cornet.tools import inject
    windows = [{"kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowOwnerPID": 1, "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 100, "Height": 100}},    # ours
               {"kCGWindowLayer": 25, "kCGWindowAlpha": 1, "kCGWindowOwnerPID": 2, "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 500, "Height": 500}},   # menu bar level
               {"kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowOwnerPID": 3, "kCGWindowBounds": {"X": 50, "Y": 50, "Width": 200, "Height": 200}},
               {"kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowOwnerPID": 4, "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 800, "Height": 800}}]
    assert inject.topmost_owner(windows, 60, 60, own_pid=1) == 3        # skips our window and the menu-bar layer; the first ordinary window wins
    assert inject.topmost_owner(windows, 600, 600, own_pid=1) == 4
    assert inject.topmost_owner(windows, 900, 900, own_pid=1) is None


def test_the_cursor_glides_to_its_target_and_gives_way_to_the_user(monkeypatch):
    from cornet.tools import inject
    posted = []
    where = {"p": (100.0, 100.0)}
    monkeypatch.setattr(inject, "cursor_position", lambda: where["p"])
    monkeypatch.setattr(inject, "move_cursor", lambda x, y: (posted.append((round(x), round(y))), where.update(p=(round(x), round(y)))))
    monkeypatch.setattr(inject.time, "sleep", lambda s: None)
    assert inject.glide(900, 500) and posted[-1] == (900, 500) and len(posted) > 20          # many small steps, ending on target
    steps = [((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(posted, posted[1:])]
    assert steps[0] < max(steps) and steps[-1] < max(steps)                                   # eases in and out
    posted.clear(); where["p"] = (100.0, 100.0)
    ticks = iter([False, False, False] + [True] * 100)
    assert not inject.glide(900, 500, lambda: next(ticks)) and len(posted) == 3               # Esc stops it mid-way
    posted.clear(); where["p"] = (100.0, 100.0)
    real = inject.move_cursor
    def grabbed(x, y):
        real(x, y)
        if len(posted) == 5:
            where["p"] = (700.0, 50.0)                                                        # the user moves the mouse
    monkeypatch.setattr(inject, "move_cursor", grabbed)
    assert not inject.glide(900, 500) and len(posted) == 5                                    # and Cornet lets go


def test_a_drag_presses_moves_with_the_button_down_and_always_lets_go(monkeypatch):
    import Quartz as Q
    from cornet.tools import inject
    events, where = [], {"p": (10.0, 10.0)}
    monkeypatch.setattr(inject, "_post", lambda event: events.append(Q.CGEventGetType(event)))
    monkeypatch.setattr(inject, "cursor_position", lambda: where["p"])
    monkeypatch.setattr(inject, "move_cursor", lambda x, y, kind=None: (events.append(kind or Q.kCGEventMouseMoved), where.update(p=(round(x), round(y)))))
    monkeypatch.setattr(inject.time, "sleep", lambda s: None)
    monkeypatch.setattr(inject, "needs_focus", lambda x, y: False)   # it reads the real window list: whatever is on screen at (100, 100) decided whether a focusing click came first
    inject.drag(100, 100, 400, 300)
    down, up = events.index(Q.kCGEventLeftMouseDown), len(events) - 1 - events[::-1].index(Q.kCGEventLeftMouseUp)
    assert events.count(Q.kCGEventLeftMouseDown) == 1 and events.count(Q.kCGEventLeftMouseUp) == 1 and down < up
    assert all(e == Q.kCGEventLeftMouseDragged for e in events[down + 1:up]) and up - down > 10      # moves held with the button down
    events.clear(); where["p"] = (10.0, 10.0)
    ticks = iter([False] * 45 + [True] * 100)                                                      # Esc comes after the press, mid-drag
    inject.drag(100, 100, 400, 300, lambda: next(ticks))
    assert events.count(Q.kCGEventLeftMouseDown) == 1 and events.count(Q.kCGEventLeftMouseUp) == 1  # the button is released anyway
