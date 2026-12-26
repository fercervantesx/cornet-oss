"""Window placement through the Accessibility API: put an app's front window on the left, right or full screen."""

import subprocess
import time

from AppKit import NSRunningApplication, NSScreen, NSWorkspace
from ApplicationServices import (
    AXUIElementCopyAttributeValue,
    AXUIElementCreateApplication,
    AXUIElementSetAttributeValue,
    AXValueCreate,
    kAXValueTypeCGPoint,
    kAXValueTypeCGSize,
)
from Quartz import CGPoint, CGSize

WAIT_SECONDS = 10  # how long to wait for a newly opened app to show a window
POLL_SECONDS = 0.25


def find_app(name: str) -> NSRunningApplication | None:
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.localizedName() and app.localizedName().lower() == name.lower():
            return app
    return None


def standard_window(name: str):
    # The app's first real window (scroll areas and other non-window elements are skipped), or None.
    app = find_app(name)
    if app is None:
        return None
    _, windows = AXUIElementCopyAttributeValue(AXUIElementCreateApplication(app.processIdentifier()), "AXWindows", None)
    for window in windows or []:
        _, subrole = AXUIElementCopyAttributeValue(window, "AXSubrole", None)
        if subrole == "AXStandardWindow":
            return window
    return None


def front_window(name: str):
    # Returns the app's window, asking the app for one (or launching it) if it has none.
    window = standard_window(name)
    if window is not None:
        return window
    subprocess.run(["open", "-a", name], check=True)
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        window = standard_window(name)
        if window is not None:
            return window
        time.sleep(POLL_SECONDS)
    raise RuntimeError(f"{name} did not open a window within {WAIT_SECONDS} seconds")


def usable_area() -> tuple[float, float, float, float]:
    # The visible screen (below the menu bar, above the Dock), in the top-left-origin coordinates Accessibility uses.
    screen = NSScreen.screens()[0]
    frame, visible = screen.frame(), screen.visibleFrame()
    top = frame.size.height - (visible.origin.y + visible.size.height)
    return visible.origin.x, top, visible.size.width, visible.size.height


def move(window, x: float, y: float, w: float, h: float) -> None:
    AXUIElementSetAttributeValue(window, "AXPosition", AXValueCreate(kAXValueTypeCGPoint, CGPoint(x, y)))
    AXUIElementSetAttributeValue(window, "AXSize", AXValueCreate(kAXValueTypeCGSize, CGSize(w, h)))


def place_window(app: str, side: str) -> str:
    # side is left, right or maximize; the app's window fills that half (or the whole usable screen).
    x, y, w, h = usable_area()
    window = front_window(app)
    if side == "left":
        move(window, x, y, w / 2, h)
    elif side == "right":
        move(window, x + w / 2, y, w / 2, h)
    elif side == "maximize":
        move(window, x, y, w, h)
    else:
        raise ValueError(f"unknown side {side!r}; use left, right or maximize")
    return f"{app} placed {side}"


def tile_windows(left_app: str, right_app: str) -> str:
    x, y, w, h = usable_area()
    move(front_window(left_app), x, y, w / 2, h)
    move(front_window(right_app), x + w / 2, y, w / 2, h)
    return f"{left_app} on the left, {right_app} on the right"
