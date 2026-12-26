"""Background clicks through the Cua Driver SDK (MIT, https://github.com/trycua/cua), loaded in this process (developer experiment:
Settings > Developer > "Background input with Cua Driver").

The driver delivers a click to one exact window without moving the pointer, bringing the app forward or changing Spaces, so a window behind
others (or in another app than the one the person is using) can be clicked while they keep working. Running inside Cornet means macOS
treats it as Cornet: the permissions Cornet already has are the ones it uses, and there is no daemon or second app.

Clicks, drags, scrolling, typing and key presses go through here. When the driver refuses (a window it cannot address safely, web content that
ignores background events), the function says False and the caller does what it always did. Product telemetry stays off: this module never
enables it.

Keys and typing need a window to go to. It is the window of the last click, drag or scroll made here (for a minute), or else the app in front."""

from __future__ import annotations

import asyncio
import json
import math
import os
import threading
import time

from cornet import tracing

ENABLED = False          # set from Settings (loop/request.py) for each request
CALL_TIMEOUT = 20        # seconds for one driver call
WEB_APPS = {"Safari", "Google Chrome", "Microsoft Edge", "Brave Browser", "Arc", "Chromium", "Firefox", "Opera"}   # their pages take no mouse event the driver sends in the background: it says ok and nothing happens
TARGET_SECONDS = 60      # how long the window of the last pointer action stays the target of typing and keys
KEYS = {"enter": "return", "esc": "escape", "backspace": "delete", "page_up": "pageup", "page_down": "pagedown"}   # Cornet's names -> the driver's
MODIFIERS = {"alt": "option", "command": "cmd", "control": "ctrl"}
WHEEL_PIXELS = 40        # one wheel notch, in the pixels Cornet's scroll amounts are counted in (inject.SCROLL_PIXELS per unit)
_target: tuple[int, int, float] | None = None   # (pid, window_id, when) of the last window this module acted on
_lock = threading.Lock()
_loop: asyncio.AbstractEventLoop | None = None
_driver = None


def available() -> bool:
    try:
        import cua_driver  # noqa: F401
        return True
    except ImportError:
        return False


def enable(on: bool) -> None:
    global ENABLED
    ENABLED = bool(on) and available()


def _start():
    """The driver and the event loop it lives on, made the first time they are needed (its calls are async)."""
    global _loop, _driver
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, daemon=True, name="cua-driver").start()
        if _driver is None:
            import cua_driver
            _driver = cua_driver.CuaDriver.create(embedded=True)   # without this the SDK uses the CuaDriver.app daemon when one is installed: its own permissions and its big cursor
    return _loop, _driver


def call(tool: str, args: dict) -> tuple[bool, dict]:
    """(worked, answer): one driver tool, by its MCP name. A refusal or an error is `worked` False with whatever the driver said."""
    loop, driver = _start()
    result = asyncio.run_coroutine_threadsafe(driver.call_tool(tool, json.dumps(args)), loop).result(CALL_TIMEOUT)
    try:
        answer = json.loads(result.structured_json or result.raw_json or "{}")
    except ValueError:
        answer = {}
    return (not result.is_error and not answer.get("refusal") and answer.get("effect") != "refused"), answer


def window_at(windows: list[dict], x: float, y: float, own_pid: int) -> dict | None:
    """The frontmost ordinary window of another app under this screen point (points, top-left origin), or None."""
    under = [w for w in windows if w.get("layer", 0) == 0 and w.get("pid") != own_pid and w.get("is_on_screen", True)
             and w["bounds"]["x"] <= x < w["bounds"]["x"] + w["bounds"]["width"] and w["bounds"]["y"] <= y < w["bounds"]["y"] + w["bounds"]["height"]
             and w["bounds"]["height"] > 40]   # menu-bar strips and the like are not what a click is aimed at
    return min(under, key=lambda w: w.get("z_index", 0)) if under else None


def _at(x: float, y: float) -> tuple[dict, float] | None:
    """(window, scale) for a screen point: the window under it and how many pixels one point is in that window's screenshots. Reads the window
    once, which also registers it with the driver as the capture its coordinates refer to."""
    ok, listing = call("list_windows", {"on_screen_only": True})
    window = window_at(listing.get("windows", []), x, y, os.getpid()) if ok else None
    if window is None:
        return None
    if window.get("app_name") in WEB_APPS:   # the ordinary mouse is the only click a page takes
        tracing.event("cua_skipped", app=window.get("app_name"))
        return None
    ok, state = call("get_window_state", {"pid": window["pid"], "window_id": window["window_id"], "include_accessibility_tree": False, "include_screenshot": True})
    return (window, float(state.get("screenshot_scale") or 1.0)) if ok else None


def _local(window: dict, scale: float, x: float, y: float) -> dict:
    return {"x": round((x - window["bounds"]["x"]) * scale), "y": round((y - window["bounds"]["y"]) * scale)}


def _remember(window: dict) -> None:
    global _target
    _target = (window["pid"], window["window_id"], time.time())


def _where() -> dict:
    """What typing and keys are sent to: the window last acted on a moment ago, else the frontmost app."""
    if _target and time.time() - _target[2] < TARGET_SECONDS:
        return {"pid": _target[0], "window_id": _target[1]}
    return {"scope": "desktop"}


def _guard(action):
    """Runs one driver action; anything unexpected is logged and means False, so an experiment never stops what the ordinary path can do."""
    if not ENABLED:
        return False
    try:
        return bool(action())
    except Exception:
        from cornet.error_log import log_exception
        log_exception("cua_input")
        return False


def click(x: float, y: float, clicks: int = 1) -> bool:
    """Click the window under this screen point (points) in the background. False means nothing was sent: use the ordinary click."""
    def run():
        found = _at(x, y)
        if found is None:
            return False
        window, scale = found
        ok, answer = call("click", {"pid": window["pid"], "window_id": window["window_id"], **_local(window, scale, x, y), **({"count": clicks} if clicks > 1 else {})})
        tracing.event("cua_click", app=window.get("app_name"), ok=ok, answer={k: v for k, v in answer.items() if isinstance(v, (str, int, float, bool))})
        if ok:
            _remember(window)
        return ok
    return _guard(run)


def drag(x1: float, y1: float, x2: float, y2: float) -> bool:
    """Press at the first point, drag and release at the second, in the window under the first (screen points)."""
    def run():
        found = _at(x1, y1)
        if found is None:
            return False
        window, scale = found
        start, end = _local(window, scale, x1, y1), _local(window, scale, x2, y2)
        ok, _ = call("drag", {"pid": window["pid"], "window_id": window["window_id"], "from_x": start["x"], "from_y": start["y"], "to_x": end["x"], "to_y": end["y"]})
        if ok:
            _remember(window)
        return ok
    return _guard(run)


def scroll(amount: int, x: float | None = None, y: float | None = None) -> bool:
    """Scroll the pane under this screen point (or under the pointer when none is given). Positive scrolls up, as inject.scroll does."""
    def run():
        px, py = x, y
        if px is None or py is None:
            _, here = call("get_cursor_position", {})
            px, py = here.get("x"), here.get("y")
        found = _at(px, py)
        if found is None:
            return False
        window, scale = found
        notches = max(1, min(100, math.ceil(abs(amount) * 10 / WHEEL_PIXELS)))
        ok, _ = call("scroll", {"pid": window["pid"], "window_id": window["window_id"], **_local(window, scale, px, py),
                                "direction": "up" if amount > 0 else "down", "amount": notches})
        if ok:
            _remember(window)
        return ok
    return _guard(run)


def type_text(text: str) -> bool:
    """Type into the focused field of the target window without bringing it forward."""
    return _guard(lambda: call("type_text", {"text": text, **_where()})[0])


def press_key(name: str, modifiers: list[str] | None = None) -> bool:
    """One key, or a chord when there are modifiers, to the target window without bringing it forward."""
    def run():
        key = KEYS.get(name.lower(), name.lower())
        mods = [MODIFIERS.get(m.lower(), m.lower()) for m in modifiers or []]
        if mods:
            return call("hotkey", {"keys": [*mods, key], **_where()})[0]
        return call("press_key", {"key": key, **_where()})[0]
    return _guard(run)
