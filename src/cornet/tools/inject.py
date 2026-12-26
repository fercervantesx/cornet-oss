"""Mouse and keyboard input for Cornet's actions: clicks, typing, key presses and scrolling as macOS events.

This replaces pynput (LGPL, which a closed paid app should not bundle). Events are posted with Quartz, the same way
pynput did it, and need Accessibility permission. Call it from the main thread: the keyboard-layout lookup below
uses an API that aborts the process anywhere else (the reason pynput's own listener had to be dropped).

Typed text is sent as Unicode, so it comes out right on any keyboard layout. Shortcuts (cmd+s) need the real key, so
letters are looked up in the user's current layout, with a US table as the fallback.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import math
import random
import threading
import time
from collections.abc import Callable

import Quartz as Q

from cornet.app.hotkey import INJECTED

MOVE_PAUSE = 0.05     # seconds between moving the cursor and pressing, so the app under it sees the hover first
CLICK_HOLD = 0.03     # seconds the button stays down
FOCUS_WAIT = 0.35     # seconds after a focusing click before a drag begins
TYPE_PAUSE = 0.004    # seconds between typed characters
GLIDE_SPEED = 2600     # pixels per second the cursor travels when Cornet moves it
GLIDE_MIN, GLIDE_MAX = 0.22, 0.65   # seconds: the shortest and longest glide
GLIDE_FPS = 120
TAKEOVER = 8          # pixels the real cursor may differ from where Cornet put it before the user is taken to have grabbed it
SCROLL_PIXELS = 10    # pixels per unit of "amount", as pynput scrolled

NAMED_KEYS = {
    "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 51, "esc": 53, "escape": 53,
    "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119, "page_up": 116, "page_down": 121,
    "forward_delete": 117,
    # spellings models use for the same keys
    "arrow_left": 123, "arrow_right": 124, "arrow_down": 125, "arrow_up": 126, "arrowleft": 123, "arrowright": 124,
    "arrowdown": 125, "arrowup": 126, "pageup": 116, "pagedown": 121, "del": 51, "ret": 36,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}
# Key codes of the US layout, the fallback when the current layout cannot be read.
US_KEYS = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14,
    "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27,
    "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
    "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
}
MODIFIERS = {
    "cmd": Q.kCGEventFlagMaskCommand, "command": Q.kCGEventFlagMaskCommand,
    "shift": Q.kCGEventFlagMaskShift,
    "alt": Q.kCGEventFlagMaskAlternate, "option": Q.kCGEventFlagMaskAlternate, "opt": Q.kCGEventFlagMaskAlternate,
    "ctrl": Q.kCGEventFlagMaskControl, "control": Q.kCGEventFlagMaskControl,
}
RETURN, TAB = 36, 48

_layout_keys: dict[str, int] | None = None
_layout_lock = threading.Lock()


def flags_for(modifiers: list[str]) -> int:
    unknown = [m for m in modifiers if m.lower() not in MODIFIERS]
    if unknown:
        raise ValueError(f"unknown modifier {unknown[0]!r}; use cmd, shift, alt or ctrl")
    flags = 0
    for modifier in modifiers:
        flags |= MODIFIERS[modifier.lower()]
    return flags


def layout_keys() -> dict[str, int]:
    """Character -> key code for the current layout (an ASCII-capable one, so shortcuts work on any input source).
    Built once. Falls back to the US table if the layout cannot be read."""
    global _layout_keys
    with _layout_lock:
        if _layout_keys is None:
            try:
                _layout_keys = _read_layout() or dict(US_KEYS)
            except Exception:
                _layout_keys = dict(US_KEYS)
        return _layout_keys


def _read_layout() -> dict[str, int]:
    carbon_path, core_path = ctypes.util.find_library("Carbon"), ctypes.util.find_library("CoreFoundation")
    if not carbon_path or not core_path:
        return {}   # no layout API: the caller falls back to the US table
    carbon = ctypes.cdll.LoadLibrary(carbon_path)
    core = ctypes.cdll.LoadLibrary(core_path)
    carbon.TISCopyCurrentASCIICapableKeyboardLayoutInputSource.restype = ctypes.c_void_p
    carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
    carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    carbon.LMGetKbdType.restype = ctypes.c_uint32
    core.CFDataGetBytePtr.restype = ctypes.c_void_p
    core.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
    core.CFRelease.argtypes = [ctypes.c_void_p]
    carbon.UCKeyTranslate.restype = ctypes.c_int32
    carbon.UCKeyTranslate.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32,
                                      ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong,
                                      ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_uint16)]
    source = carbon.TISCopyCurrentASCIICapableKeyboardLayoutInputSource()
    if not source:
        return {}
    try:
        data = carbon.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData"))
        layout = core.CFDataGetBytePtr(data) if data else None
        if not layout:
            return {}
        keyboard_type = carbon.LMGetKbdType()
        found: dict[str, int] = {}
        for code in range(0, 127):
            dead = ctypes.c_uint32()
            length = ctypes.c_ulong()
            chars = (ctypes.c_uint16 * 4)()
            status = carbon.UCKeyTranslate(layout, code, 3, 0, keyboard_type, 1, ctypes.byref(dead), 4,
                                           ctypes.byref(length), chars)   # 3 = display; modifiers 0 = no shift
            if status == 0 and length.value == 1:
                character = chr(chars[0]).lower()
                if character.isprintable() and character not in found:
                    found[character] = code
        return found
    finally:
        core.CFRelease(source)


def key_code(name: str) -> int:
    """The key code for a key name: "enter", "f5", "left", or a single character such as "s"."""
    lowered = name.lower()
    if lowered in NAMED_KEYS:
        return NAMED_KEYS[lowered]
    if len(lowered) == 1:
        code = layout_keys().get(lowered, US_KEYS.get(lowered))
        if code is not None:
            return code
    raise ValueError(f"unknown key {name!r}: use a letter, digit, enter, tab, space, esc, backspace, an arrow, home, end, "
                     "page_up, page_down or f1 to f12")


def _post(event) -> None:
    Q.CGEventSetIntegerValueField(event, Q.kCGEventSourceUserData, INJECTED)   # so the key listener ignores Cornet's own presses
    Q.CGEventPost(Q.kCGHIDEventTap, event)


def press_key(name: str, modifiers: list[str] | None = None) -> None:
    flags = flags_for(modifiers or [])
    code = key_code(name)
    for pressed in (True, False):
        event = Q.CGEventCreateKeyboardEvent(None, code, pressed)
        Q.CGEventSetFlags(event, flags)
        _post(event)
        time.sleep(CLICK_HOLD if pressed else 0)


def type_text(text: str) -> None:
    for character in text:
        if character in "\r\n":
            press_key("enter")
        elif character == "\t":
            press_key("tab")
        else:
            units = len(character.encode("utf-16-le")) // 2   # UTF-16 units: an emoji is two
            for pressed in (True, False):
                event = Q.CGEventCreateKeyboardEvent(None, 0, pressed)
                Q.CGEventKeyboardSetUnicodeString(event, units, character)
                _post(event)
        time.sleep(TYPE_PAUSE)


def move_cursor(x: float, y: float, kind=None) -> None:
    """Move the cursor; `kind` is kCGEventLeftMouseDragged while the button is held down in a drag."""
    _post(Q.CGEventCreateMouseEvent(None, kind or Q.kCGEventMouseMoved, (round(x), round(y)), Q.kCGMouseButtonLeft))


def cursor_position() -> tuple[float, float]:
    where = Q.CGEventGetLocation(Q.CGEventCreate(None))
    return where.x, where.y


def glide(x: float, y: float, cancelled: Callable[[], bool] = lambda: False, kind=None, straight: bool = False) -> bool:
    """Drag the cursor to (x, y) along a gentle arc, easing in and out, instead of jumping. False if it was stopped (Esc) or
    the user took hold of the mouse part way, in which case the cursor is left where the user has it."""
    sx, sy = cursor_position()
    distance = math.hypot(x - sx, y - sy)
    if distance < 4:
        move_cursor(x, y)
        return True
    duration = min(max(distance / GLIDE_SPEED, GLIDE_MIN), GLIDE_MAX)
    bend = 0 if straight else distance * 0.05 * random.uniform(0.5, 1.0) * random.choice((-1, 1))   # how far the middle of the path leaves the straight line
    cx, cy = (sx + x) / 2 - (y - sy) / distance * bend, (sy + y) / 2 + (x - sx) / distance * bend
    steps = max(3, round(duration * GLIDE_FPS))
    last = (sx, sy)
    for i in range(1, steps + 1):
        if cancelled():
            return False
        here = cursor_position()
        if math.hypot(here[0] - last[0], here[1] - last[1]) > TAKEOVER:
            return False
        t = i / steps
        e = t * t * (3 - 2 * t)   # smoothstep: slow start, slow arrival
        px = (1 - e) ** 2 * sx + 2 * (1 - e) * e * cx + e * e * x
        py = (1 - e) ** 2 * sy + 2 * (1 - e) * e * cy + e * e * y
        move_cursor(px, py) if kind is None else move_cursor(px, py, kind)
        last = (round(px), round(py))
        time.sleep(duration / steps)
    return True


def topmost_owner(windows: list[dict], x: float, y: float, own_pid: int) -> int | None:
    """The process that owns the frontmost ordinary window containing the point (windows are listed front to back), ignoring our own."""
    for window in windows:
        bounds = window.get("kCGWindowBounds") or {}
        if (window.get("kCGWindowLayer") == 0 and window.get("kCGWindowAlpha", 1) > 0 and window.get("kCGWindowOwnerPID") != own_pid
                and bounds.get("X", 0) <= x < bounds.get("X", 0) + bounds.get("Width", 0) and bounds.get("Y", 0) <= y < bounds.get("Y", 0) + bounds.get("Height", 0)):
            return window.get("kCGWindowOwnerPID")
    return None


def needs_focus(x: float, y: float) -> bool:
    """True when the point is in a window of an app that is not the one in front: a press there only brings the app forward and a drag
    that starts on it does not begin, so a person clicks the item first."""
    import os
    from AppKit import NSWorkspace
    windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID) or []
    owner = topmost_owner(list(windows), x, y, os.getpid())
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    return owner is not None and front is not None and owner != front.processIdentifier()


def drag(x1: float, y1: float, x2: float, y2: float, cancelled: Callable[[], bool] = lambda: False) -> None:
    """Press at (x1, y1), drag in a straight line to (x2, y2) and let go: draws a shape, moves an item, drags a slider or a
    window edge. The button is always released, even if the drag is stopped part way. When the item is in an app that is not in front, it is
    clicked once first (selecting it and bringing the app forward), as a person would: the drag then starts at once."""
    if not glide(round(x1), round(y1), cancelled):
        return
    time.sleep(MOVE_PAUSE)
    try:
        focus = needs_focus(round(x1), round(y1))
    except Exception:
        focus = False   # without the window list the drag still runs as before
    if focus:
        for kind in (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            event = Q.CGEventCreateMouseEvent(None, kind, (round(x1), round(y1)), Q.kCGMouseButtonLeft)
            Q.CGEventSetIntegerValueField(event, Q.kCGMouseEventClickState, 1)
            _post(event)
            time.sleep(CLICK_HOLD)
        time.sleep(FOCUS_WAIT)   # the app comes forward and settles before the real press
    start = (round(x1), round(y1))
    down = Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDown, start, Q.kCGMouseButtonLeft)
    Q.CGEventSetIntegerValueField(down, Q.kCGMouseEventClickState, 1)
    _post(down)
    try:
        time.sleep(CLICK_HOLD)
        glide(round(x2), round(y2), cancelled, kind=Q.kCGEventLeftMouseDragged, straight=True)
    finally:
        here = cursor_position()
        _post(Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseUp, (round(here[0]), round(here[1])), Q.kCGMouseButtonLeft))


def click(x: float, y: float, cancelled: Callable[[], bool] = lambda: False, clicks: int = 1) -> bool:
    """Glide to (x, y) in global points and left-click there (`clicks` times in a row: 2 is a double-click). Nothing is
    clicked if the glide was stopped or taken over; False then, True once clicked."""
    point = (round(x), round(y))
    if not glide(*point, cancelled):
        return False
    time.sleep(MOVE_PAUSE)
    for count in range(1, clicks + 1):
        for kind in (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            event = Q.CGEventCreateMouseEvent(None, kind, point, Q.kCGMouseButtonLeft)
            Q.CGEventSetIntegerValueField(event, Q.kCGMouseEventClickState, count)   # the app counts clicks from this
            _post(event)
            time.sleep(CLICK_HOLD)
    return True


def scroll(amount: int) -> None:
    """Scroll the window under the cursor. Positive scrolls up, negative down."""
    _post(Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 1, int(amount) * SCROLL_PIXELS))
