"""Carrying out one approved action with the mouse and keyboard (inject.py), and window placement."""

import subprocess
import time

from ApplicationServices import AXIsProcessTrusted

from cornet import tracing
from cornet.agent import commit
from cornet.loop.capture import front_app_name, to_points
from cornet.loop import click_through as through
from cornet.loop.click_through import click_through
from cornet.loop.state import DESK, INTERRUPT
from cornet.tools import cua_input, inject
from cornet.tools.windows import place_window, tile_windows


MOUSE_TAKEN = ("The click was not made: something else was moving the mouse (the user, or a remote desktop viewer), and Cornet "
               "never clicks while the mouse is being moved. Try again in a moment; if it keeps happening, tell the user.")


EDGE_STEPS, EDGE_AMOUNT = 40, 60   # scrolling to the top or bottom: this many wheel steps of this size (about 24,000 pixels)


def _scroll_in_background(data: dict, shown, mon, profile, stop) -> bool:
    """Developer experiment (tools/cua_input.py): scroll the pane under the target without moving the pointer. False: scroll the ordinary way."""
    point = to_points(data["x"], data["y"], shown, mon, profile) if "x" in data else (None, None)
    if data.get("edge"):   # all the way: runs of big steps, not a guess at how many it takes
        direction = 1 if data["edge"] == "top" else -1
        return all(cua_input.scroll(direction * EDGE_AMOUNT * 4, *point) for _ in range(8) if not stop())
    return cua_input.scroll(data["amount"], *point)


def _points(action: str, data: dict, shown, mon, profile) -> list[tuple[float, float]]:
    """The screen points a mouse action touches (a drag: both ends and the way between), for the windows that must not catch it."""
    if action in ("click", "double_click") or (action == "scroll" and "x" in data):
        return [to_points(data["x"], data["y"], shown, mon, profile)]
    if action == "click_screen":
        return [(data["x"], data["y"])]
    if action == "drag":
        (x1, y1), (x2, y2) = to_points(data["x1"], data["y1"], shown, mon, profile), to_points(data["x2"], data["y2"], shown, mon, profile)
        return [(x1 + (x2 - x1) * i / 8, y1 + (y2 - y1) * i / 8) for i in range(9)]
    return []


def perform(action: str, data: dict, shown: tuple[int, int], mon: dict, profile: dict, stop=None) -> str | None:
    # Runs one confirmed action. Only the agent's tools call this, after the spoken yes. Cornet's own windows over the action's points do not take the mouse meanwhile.
    stop = stop or INTERRUPT.is_set   # a job passes its own stop signal: the person's Esc is not a stop for it
    points = _points(action, data, shown, mon, profile)
    if not points:
        return _perform(action, data, shown, mon, profile, stop)
    with click_through(points) as held:
        keyed = {id(w) for w in held if w.isKeyWindow()}
        result = _perform(action, data, shown, mon, profile, stop)
        if held and result is None and action in ("click", "double_click", "click_screen"):
            time.sleep(0.12)   # the click is routed a moment after it is posted
            if landed := through.caught(held, keyed):   # it hit Cornet's own window (the card) in spite of the flag: say so, and get the window out of the way for the next try
                through.get_out_of_the_way(landed)
                tracing.event("click_landed_on_cornet", points=[list(p) for p in points], windows=len(landed))
                return "The click landed on Cornet's own card, not on the app, so nothing happened there. The card is out of the way for a moment: click the same place again."
        return result


def _perform(action: str, data: dict, shown: tuple[int, int], mon: dict, profile: dict, stop) -> str | None:
    if stop():
        return
    if not AXIsProcessTrusted():
        raise PermissionError("Cornet needs Accessibility permission to act: System Settings > Privacy & Security > Accessibility")
    if action in ("click", "double_click"):
        x, y = to_points(data["x"], data["y"], shown, mon, profile)
        if cua_input.click(x, y, 2 if action == "double_click" else 1):   # developer experiment: delivered in the background, pointer and focus untouched
            return
        tracing.event("click_path", path="mouse")
        if not inject.click(x, y, stop, clicks=2 if action == "double_click" else 1) and not stop():
            return MOUSE_TAKEN
    elif action == "click_screen":   # a spot given in screen points, already resolved from a control's box or recognised text
        if cua_input.click(data["x"], data["y"]):
            return
        tracing.event("click_path", path="mouse")
        if not inject.click(data["x"], data["y"], stop) and not stop():
            return MOUSE_TAKEN
    elif action == "drag":
        x1, y1 = to_points(data["x1"], data["y1"], shown, mon, profile)
        x2, y2 = to_points(data["x2"], data["y2"], shown, mon, profile)
        if not cua_input.drag(x1, y1, x2, y2):
            inject.drag(x1, y1, x2, y2, stop)
    elif action == "type_text":
        # Accessibility insertion reaches fields that ignore key events (Finder's rename box), but in a browser it can land in
        # another window of the same app: there the keys are the reliable way.
        if cua_input.type_text(data["text"]):   # developer experiment: delivered to the target window in the background
            return
        if front_app_name() in commit.BROWSERS or not (DESK is not None and DESK.available() and DESK.insert_text(data["text"])):
            inject.type_text(data["text"])
    elif action == "press_key":
        if not cua_input.press_key(data["key"], (data.get("modifiers") or [])):
            inject.press_key(data["key"], (data.get("modifiers") or []))
    elif action == "scroll":
        if cua_input.ENABLED and _scroll_in_background(data, shown, mon, profile, stop):
            return
        if "x" in data:   # aimed: the pointer goes to the pane first, because the wheel scrolls what is under it
            x, y = to_points(data["x"], data["y"], shown, mon, profile)
            if not inject.glide(x, y, stop) and not stop():
                return MOUSE_TAKEN
            time.sleep(0.15)
        if data.get("edge"):   # all the way: a run of big steps, not a guess at how many it takes
            for _ in range(EDGE_STEPS):
                if stop():
                    break
                inject.scroll(EDGE_AMOUNT if data["edge"] == "top" else -EDGE_AMOUNT)
                time.sleep(0.03)
        else:
            inject.scroll(data["amount"])
    elif action == "open_app":
        subprocess.run(["open", "-a", data["name"]], check=False)
    elif action == "open_url":
        subprocess.run(["open", data["url"]], check=False)


def run_arrange(action: str, data: dict) -> str:
    # Window moves run on the main thread, like keyboard and mouse actions.
    if action == "tile":
        return tile_windows(data["left"], data["right"])
    return place_window(data["app"], data["side"])
