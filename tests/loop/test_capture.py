"""Screenshots, the notes that go with them, and mapping the model's coordinates to the screen (loop/capture.py)."""

import io
from PIL import Image
from cornet.loop.capture import capture_region
from cornet.loop.capture import encode
from cornet.loop.capture import to_points
from cornet.loop.providers import load_profile


def test_encode_caps_long_edge():
    # ponytail: only check that oversize images are shrunk; the rest is library behaviour
    jpeg, shown = encode(Image.new("RGB", (4000, 2000)), 1568)
    assert max(Image.open(io.BytesIO(jpeg)).size) == 1568
    assert shown == (1568, 784)


def test_to_points_centre_maps_to_centre():
    # The centre of the shown image is the centre of the primary screen, whatever its size (1x scale here)
    from AppKit import NSScreen
    w, h = NSScreen.screens()[0].frame().size.width, NSScreen.screens()[0].frame().size.height
    mon = {"left": 0, "top": 0, "width": w, "height": h}
    x, y = to_points(784, 392, (1568, 784), mon, load_profile("small-local") | {"coord_space": "abs_resized"})
    assert (round(x), round(y)) == (round(w / 2), round(h / 2))


def test_to_points_norm1000():
    from AppKit import NSScreen
    w, h = NSScreen.screens()[0].frame().size.width, NSScreen.screens()[0].frame().size.height
    mon = {"left": 0, "top": 0, "width": w, "height": h}
    x, y = to_points(500, 500, (1568, 784), mon, {"coord_space": "norm1000"})
    assert (round(x), round(y)) == (round(w / 2), round(h / 2))


def test_capture_region_full_screen_matches_monitor():
    # A full-screen region must frame the monitor exactly: no crop offset for pointing or drawing.
    import mss
    from AppKit import NSScreen
    from cornet.app.permissions import screen_problem
    if screen_problem():
        return  # a grab without Screen Recording sees only the desktop; the math still holds, skip
    w = NSScreen.screens()[0].frame().size.width
    h = NSScreen.screens()[0].frame().size.height
    img, mon = capture_region((0.0, 0.0, w, h), 1)
    with mss.mss() as sct:
        whole = sct.monitors[1]
    assert abs(mon["left"] - whole["left"]) < 2 and abs(mon["top"] - whole["top"]) < 2
    assert abs(mon["width"] - whole["width"]) < 2 and abs(mon["height"] - whole["height"]) < 2
    assert img.size == (round(mon["width"]), round(mon["height"]))


def test_capture_with_no_display_explains_instead_of_crashing(monkeypatch):
    import pytest
    from cornet.loop import capture

    class Asleep:
        def ensure_awake(self):
            return False

    monkeypatch.setattr(capture, "DISPLAY", Asleep())
    monkeypatch.setattr(capture, "screen_problem", lambda: None)
    with pytest.raises(RuntimeError, match="no active display"):
        capture.capture()


def test_a_dragged_region_points_where_the_model_pointed():
    # The centre of a small region of a 2x display: the old scale came from the region's width and sent the pointer off the screen.
    region = {"left": 600.0, "top": 400.0, "width": 1000.0, "height": 600.0, "index": 1, "scale": 2.0}   # pixels; a 500 x 300 point region at (300, 200)
    x, y = to_points(500, 300, (1000, 600), region, {"coord_space": "abs_resized"})
    assert (round(x), round(y)) == (550, 350)


def test_the_model_is_told_where_a_dragged_region_sits_on_the_screen():
    from cornet.loop.capture import region_note
    screen = (1728.0, 1117.0)
    note = region_note(((1100.0, 80.0, 560.0, 400.0), 1), screen)
    assert "560x400 points" in note and "1100 from the left and 80 from the top" in note and "1728x1117" in note
    assert "top right" in note and "menu bar" in note and "12%" in note
    assert region_note(((0.0, 0.0, 1728.0, 1117.0), 1), screen) == ""       # the whole screen: nothing to say
    assert region_note(None, screen) == ""


def test_an_eval_can_ask_for_a_smaller_screenshot_but_never_a_larger_one(monkeypatch):
    from cornet.loop import capture
    monkeypatch.delenv("CORNET_MAX_EDGE", raising=False)
    assert capture.max_edge({"max_edge": 1568}) == 1568
    monkeypatch.setenv("CORNET_MAX_EDGE", "1280")
    assert capture.max_edge({"max_edge": 1568}) == 1280
    monkeypatch.setenv("CORNET_MAX_EDGE", "4000")
    assert capture.max_edge({"max_edge": 1568}) == 1568
    monkeypatch.setenv("CORNET_MAX_EDGE", "big")
    assert capture.max_edge({"max_edge": 1568}) == 1568


def test_without_screen_recording_the_card_gets_a_sentence_and_a_row_that_opens_the_pane(monkeypatch):
    import pytest
    from cornet import errors
    from cornet.app import permissions
    from cornet.loop import capture
    monkeypatch.setattr(capture, "screen_problem", lambda: "Cornet can't see your screen yet.")
    with pytest.raises(errors.PermissionNeeded) as problem:
        capture.capture()
    assert errors.describe(problem.value) == "Cornet can't see your screen yet." and problem.value.name == "screen"
    label, address = permissions.settings_link(problem.value.name)
    assert label == "Open Screen Recording settings" and address.endswith("Privacy_ScreenCapture")


def _window(pid, x, y, w, h, layer=0, alpha=1):
    return {"kCGWindowLayer": layer, "kCGWindowOwnerPID": pid, "kCGWindowAlpha": alpha, "kCGWindowBounds": {"X": x, "Y": y, "Width": w, "Height": h}}


def test_the_framed_region_grows_to_the_front_window(monkeypatch):
    import os
    from AppKit import NSScreen
    from cornet.loop import capture
    frame = NSScreen.screens()[0].frame()
    wide, high = frame.size.width, frame.size.height
    windows = [_window(os.getpid(), 0, 0, 500, 500),   # Cornet's own card is never the work
               _window(1, 10, 10, 40, 40),             # a palette too small to be the work
               _window(1, 5, 5, 99, 99, layer=25),     # a menu bar item
               _window(1, 300, 100, 99999, 400),       # runs past the display: cut to it
               _window(2, 0, 0, wide, high)]           # behind the one above
    monkeypatch.setattr(capture.Q, "CGWindowListCopyWindowInfo", lambda *args: windows)
    assert capture.front_window_rect(1) == (300, 100, wide - 300, 400)
    assert capture.widened((50, 50, 207, 876), 1) == (50, 50, wide - 50, 876)
    monkeypatch.setattr(capture.Q, "CGWindowListCopyWindowInfo", lambda *args: [])
    assert capture.widened((50, 50, 207, 876), 1) == (50, 50, 207, 876)   # no window to add: the region as framed


def test_an_action_check_looks_at_the_front_window_and_not_only_the_framed_region(monkeypatch):
    from types import SimpleNamespace
    from PIL import Image
    from cornet.loop import actions
    seen = []
    monkeypatch.setattr(actions.exclusions, "showing", lambda excluded: None)
    monkeypatch.setattr(actions, "widened", lambda rect, index: (0, 0, 900, 700))
    monkeypatch.setattr(actions, "thumbnail", lambda image: image)
    monkeypatch.setattr(actions, "capture_region", lambda rect, index: (seen.append(rect) or Image.new("RGB", (90, 70)), {"left": 0, "top": 0, "width": 90, "height": 70}))
    fake = SimpleNamespace(get_settings=lambda: {}, state={"last_rect": ((50, 50, 207, 876), 1), "profile": {"max_edge": 100, "coord_space": "abs_resized"}, "remote_on": False})
    actions.ActionsMixin.fresh_jpeg(fake)
    actions.ActionsMixin.probe(fake)
    assert seen == [(0, 0, 900, 700)] * 2
