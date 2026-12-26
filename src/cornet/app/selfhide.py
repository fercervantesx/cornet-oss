"""Cornet's own windows (the notch, the answer card, the pointer and drawing overlays) are hidden from every screen capture, so the model never
reads or clicks its own words. That also hides them from a screen recording. "Show Cornet in screen recordings" (Settings > General) lifts
this for filming: the windows become capturable and Cornet's own screenshots leave them out by asking for every on-screen window except
its own (the window list of this process excluded), so the model still never sees them."""

from __future__ import annotations

import os

windows: list = []   # PyObjC windows cannot be weakly referenced; the newest few are kept so the setting can reach them
enabled = False   # True: Cornet's windows show in recordings


def register(window) -> None:
    """Hide a Cornet window from capture (or show it, when the recording setting is on)."""
    windows.append(window)
    del windows[:-40]
    window.setSharingType_(1 if enabled else 0)   # 0 NSWindowSharingNone, 1 NSWindowSharingReadOnly


def sync(settings: dict) -> None:
    global enabled
    enabled = bool(settings.get("show_in_recordings"))
    for window in list(windows):
        window.setSharingType_(1 if enabled else 0)


class Shot:
    """What mss's grab gives back, so the callers do not change: .size and .rgb."""
    def __init__(self, size, rgb):
        self.size, self.rgb = size, rgb


def grab(left: float, top: float, width: float, height: float) -> Shot:
    """The screen area as pixels with every window of this process left out. Same units as mss's monitors."""
    from Quartz import (CGDataProviderCopyData, CGImageGetBytesPerRow, CGImageGetDataProvider, CGImageGetHeight, CGImageGetWidth, CGRectMake,
                        CGWindowListCopyWindowInfo, CGWindowListCreateImageFromArray, kCGNullWindowID, kCGWindowImageDefault, kCGWindowListOptionOnScreenOnly,
                        kCGWindowNumber, kCGWindowOwnerPID)
    import numpy as np
    mine = os.getpid()
    ids = [w[kCGWindowNumber] for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID) if w[kCGWindowOwnerPID] != mine]
    image = CGWindowListCreateImageFromArray(CGRectMake(left, top, width, height), ids, kCGWindowImageDefault)
    if image is None:
        raise RuntimeError("the screen could not be captured")
    w, h, stride = CGImageGetWidth(image), CGImageGetHeight(image), CGImageGetBytesPerRow(image)
    data = np.frombuffer(CGDataProviderCopyData(CGImageGetDataProvider(image)), dtype=np.uint8).reshape(h, stride // 4, 4)[:, :w]   # BGRA
    return Shot((w, h), np.ascontiguousarray(data[:, :, 2::-1]).tobytes())
