"""The Mac's display, for a phone driving Cornet while its owner is away.

An asleep display is not active, so there is nothing to photograph. Cornet wakes it for a request (`caffeinate -u` tells
macOS the user is back) and, because a woken display would otherwise stay lit for its whole idle timeout, puts it back
to sleep once Cornet has been quiet for a while, but only if nobody has touched the keyboard or mouse since. A display
someone is using is never switched off, and a display that was already awake is never touched.
"""

from __future__ import annotations

import subprocess
import threading
import time

import mss

WAKE_SECONDS = 6.0     # how long to wait for a sleeping display to come back
SLEEP_AFTER = 90.0     # seconds after Cornet last used a display it woke before it is put back to sleep
QUIET_SECONDS = 60.0   # the keyboard and mouse must have been idle this long for Cornet to switch the display off


def displays_active() -> int:
    with mss.mss() as sct:
        return len(sct.monitors) - 1   # monitor 0 is all displays together; the real ones follow


def idle_seconds() -> float:
    # Seconds since the last real keyboard, mouse or trackpad event (declared activity such as caffeinate -u is not one).
    import Quartz as Q
    return float(Q.CGEventSourceSecondsSinceLastEventType(Q.kCGEventSourceStateCombinedSessionState,
                                                          Q.kCGAnyInputEventType))


class Display:
    def __init__(self, active=displays_active, run=subprocess.run, idle=idle_seconds,
                 wake_seconds: float = WAKE_SECONDS, sleep_after: float = SLEEP_AFTER) -> None:
        self._active, self._run, self._idle = active, run, idle
        self.wake_seconds, self.sleep_after = wake_seconds, sleep_after
        self.woke = False             # Cornet turned the display on and has not yet let it sleep again
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()

    def ensure_awake(self) -> bool:
        """True once a display is active, waking a sleeping one if need be."""
        if self._active() >= 1:
            return True
        self._run(["caffeinate", "-u", "-t", "3"], check=False)
        deadline = time.monotonic() + self.wake_seconds
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if self._active() >= 1:
                self.woke = True
                return True
        return False

    def used(self) -> None:
        """Call after each use. If Cornet woke the display, it is put to sleep after SLEEP_AFTER quiet seconds."""
        if not self.woke:
            return
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.sleep_after, self._sleep_if_untouched)
            self._timer.daemon = True
            self._timer.start()

    def _sleep_if_untouched(self) -> None:
        if self.woke and self._idle() >= QUIET_SECONDS:
            self._run(["pmset", "displaysleepnow"], check=False)
        self.woke = False   # either asleep again, or someone is at the Mac now and the display is theirs


DISPLAY = Display()
