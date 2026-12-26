"""Cornet's own windows (the answer card, the notch, a page window) must never catch a click Cornet makes for the person.

The screenshots the model sees leave Cornet's windows out, so a button under the card looks free; a real click there would land on the card. For
the length of a click, drag or scroll, any of Cornet's windows over its points stop taking the mouse, then take it again."""

from contextlib import contextmanager

from AppKit import NSApp, NSRunLoop, NSScreen
from Foundation import NSDate
from PyObjCTools import AppHelper

SETTLE = 0.08         # seconds the run loop runs after the windows are told to ignore the mouse: the window server takes the change on a later turn, and the glide that follows blocks this thread
AWAY_FOR = 2.0        # seconds a window that caught a click anyway stays hidden, so the click can be made again
RESTORE_AFTER = 0.3   # seconds: the event is routed a moment after it is posted, so the windows wait a little before taking the mouse again


def over(frame: tuple[float, float, float, float], points: list[tuple[float, float]], primary_height: float) -> bool:
    """Whether any point (screen points, top-left origin) lies in a window frame (x, y, width, height; cocoa, bottom-left origin)."""
    x, y, width, height = frame
    return any(x <= px <= x + width and y <= primary_height - py <= y + height for px, py in points)


def settle(seconds: float = SETTLE) -> None:
    """Lets the main run loop turn for a moment, so what was just changed on a window reaches the window server before the mouse is used."""
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(seconds))


def caught(held: list, keyed: set) -> list:
    """The held windows that became the key window while the click was made: the click landed on them, whatever the flag said."""
    return [w for w in held if w.isKeyWindow() and id(w) not in keyed]


def get_out_of_the_way(windows: list, later=AppHelper.callLater, seconds: float = AWAY_FOR) -> None:
    for window in windows:
        window.orderOut_(None)
    later(seconds, lambda: [w.orderFrontRegardless() for w in windows])


@contextmanager
def click_through(points: list[tuple[float, float]], windows=None, primary_height: float | None = None, later=AppHelper.callLater, wait=settle):
    """Makes Cornet's visible windows over these points ignore the mouse until the action is done. Runs on the main thread."""
    if windows is None:
        windows = list(NSApp.windows()) if NSApp is not None else []
    if primary_height is None:
        primary_height = NSScreen.screens()[0].frame().size.height
    held = []
    for window in windows:
        frame = window.frame()
        if window.isVisible() and not window.ignoresMouseEvents() and over((frame.origin.x, frame.origin.y, frame.size.width, frame.size.height), points, primary_height):
            window.setIgnoresMouseEvents_(True)
            held.append(window)
    if held:
        wait()
    try:
        yield held
    finally:
        if held:
            later(RESTORE_AFTER, lambda: [w.setIgnoresMouseEvents_(False) for w in held])
