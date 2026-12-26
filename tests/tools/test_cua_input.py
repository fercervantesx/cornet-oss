from cornet.tools import cua_input

WINDOWS = [
    {"app_name": "Slack", "pid": 10, "window_id": 1, "layer": 0, "z_index": 1, "is_on_screen": True, "bounds": {"x": 0, "y": -32, "width": 2560, "height": 32}},
    {"app_name": "Slack", "pid": 10, "window_id": 2, "layer": 0, "z_index": 3, "is_on_screen": True, "bounds": {"x": 0, "y": 0, "width": 2560, "height": 1080}},
    {"app_name": "Calculator", "pid": 20, "window_id": 3, "layer": 0, "z_index": 2, "is_on_screen": True, "bounds": {"x": 100, "y": 100, "width": 230, "height": 408}},
    {"app_name": "Cornet", "pid": 99, "window_id": 4, "layer": 0, "z_index": 0, "is_on_screen": True, "bounds": {"x": 0, "y": 0, "width": 2560, "height": 1080}},
    {"app_name": "Overlay", "pid": 30, "window_id": 5, "layer": 25, "z_index": 0, "is_on_screen": True, "bounds": {"x": 0, "y": 0, "width": 2560, "height": 1080}},
]


def test_the_window_under_a_point_is_the_frontmost_ordinary_window_of_another_app():
    assert cua_input.window_at(WINDOWS, 150, 150, own_pid=99)["window_id"] == 3          # Calculator is in front of Slack there
    assert cua_input.window_at(WINDOWS, 1500, 900, own_pid=99)["window_id"] == 2         # only Slack is there; Cornet's own window and the overlay layer are skipped
    assert cua_input.window_at(WINDOWS, 5000, 5000, own_pid=99) is None


def test_a_click_is_sent_in_window_local_pixels_and_falls_back_when_the_driver_refuses(monkeypatch):
    sent = []

    def fake_call(tool, args):
        sent.append((tool, args))
        if tool == "list_windows":
            return True, {"windows": WINDOWS}
        if tool == "get_window_state":
            return True, {"screenshot_scale": 2.0}
        return refuse is False, {}
    refuse = False
    monkeypatch.setattr(cua_input, "call", fake_call)
    monkeypatch.setattr(cua_input, "ENABLED", True)
    monkeypatch.setattr(cua_input.os, "getpid", lambda: 99)   # Cornet's own windows are never the target
    assert cua_input.click(150, 160) is True
    assert sent[-1] == ("click", {"pid": 20, "window_id": 3, "x": 100, "y": 120})        # (150-100)*2, (160-100)*2
    assert cua_input.click(150, 160, clicks=2) and sent[-1][1]["count"] == 2
    refuse = True
    assert cua_input.click(150, 160) is False                                             # the caller then clicks the ordinary way
    monkeypatch.setattr(cua_input, "ENABLED", False)
    sent.clear()
    assert cua_input.click(150, 160) is False and sent == []                              # switched off: the driver is never asked


def _driver(monkeypatch):
    sent = []

    def fake_call(tool, args):
        sent.append((tool, args))
        if tool == "list_windows":
            return True, {"windows": WINDOWS}
        if tool == "get_window_state":
            return True, {"screenshot_scale": 2.0}
        if tool == "get_cursor_position":
            return True, {"x": 150, "y": 160}
        return True, {}
    monkeypatch.setattr(cua_input, "call", fake_call)
    monkeypatch.setattr(cua_input, "ENABLED", True)
    monkeypatch.setattr(cua_input, "_target", None)
    monkeypatch.setattr(cua_input.os, "getpid", lambda: 99)
    return sent


def test_a_drag_and_a_scroll_go_to_the_window_under_their_point_in_its_own_pixels(monkeypatch):
    sent = _driver(monkeypatch)
    assert cua_input.drag(110, 110, 200, 300)
    assert sent[-1] == ("drag", {"pid": 20, "window_id": 3, "from_x": 20, "from_y": 20, "to_x": 200, "to_y": 400})
    assert cua_input.scroll(-30, 150, 160)
    assert sent[-1][0] == "scroll" and sent[-1][1]["direction"] == "down" and sent[-1][1]["amount"] == 8 and (sent[-1][1]["x"], sent[-1][1]["y"]) == (100, 120)
    assert cua_input.scroll(5)                                    # no point given: where the pointer is (150, 160)
    assert sent[-1][1]["direction"] == "up" and sent[-1][1]["window_id"] == 3


def test_typing_and_keys_go_to_the_window_last_acted_on_and_otherwise_to_the_app_in_front(monkeypatch):
    sent = _driver(monkeypatch)
    assert cua_input.type_text("hello") and sent[-1] == ("type_text", {"text": "hello", "scope": "desktop"})   # nothing acted on yet: the front app
    assert cua_input.press_key("enter") and sent[-1] == ("press_key", {"key": "return", "scope": "desktop"})
    cua_input.click(150, 160)                                      # Calculator becomes the target
    assert cua_input.type_text("7") and sent[-1] == ("type_text", {"text": "7", "pid": 20, "window_id": 3})
    assert cua_input.press_key("s", ["cmd"]) and sent[-1] == ("hotkey", {"keys": ["cmd", "s"], "pid": 20, "window_id": 3})
    assert cua_input.press_key("backspace", ["alt"]) and sent[-1][1]["keys"] == ["option", "delete"]
    monkeypatch.setattr(cua_input, "_target", (20, 3, 0.0))       # a long time ago: back to the app in front
    assert cua_input.type_text("x") and sent[-1][1] == {"text": "x", "scope": "desktop"}


def test_a_driver_that_raises_never_stops_the_ordinary_path(monkeypatch):
    _driver(monkeypatch)
    monkeypatch.setattr(cua_input, "call", lambda tool, args: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr("cornet.error_log.log_exception", lambda where: None)
    assert cua_input.click(150, 160) is False and cua_input.type_text("x") is False and cua_input.press_key("a") is False


def test_a_background_click_draws_nothing_and_leaves_the_pointer_alone(monkeypatch):
    sent = []

    def fake_call(tool, args):
        sent.append(tool)
        if tool == "list_windows":
            return True, {"windows": WINDOWS}
        if tool == "get_window_state":
            return True, {"screenshot_scale": 2.0}
        return True, {}
    monkeypatch.setattr(cua_input, "call", fake_call)
    monkeypatch.setattr(cua_input, "ENABLED", True)
    monkeypatch.setattr(cua_input.os, "getpid", lambda: 99)
    assert cua_input.click(150, 160)
    assert sent == ["list_windows", "get_window_state", "click"]   # the one click: no cursor or overlay calls


def test_a_browser_page_is_never_clicked_in_the_background(monkeypatch):
    """The driver says ok to a click a browser page ignores, so the click would be lost without a word: pages get the ordinary mouse."""
    browser = [{"app_name": "Google Chrome", "pid": 40, "window_id": 6, "layer": 0, "z_index": 0, "is_on_screen": True, "bounds": {"x": 0, "y": 0, "width": 1000, "height": 800}}]
    sent = _driver(monkeypatch)
    monkeypatch.setattr(cua_input, "call", lambda tool, args: (sent.append(tool) or True, {"windows": browser} if tool == "list_windows" else {}))
    assert cua_input.click(50, 50) is False and cua_input.drag(50, 50, 80, 80) is False and cua_input.scroll(10, 50, 50) is False
    assert "click" not in sent and "drag" not in sent and "scroll" not in sent

