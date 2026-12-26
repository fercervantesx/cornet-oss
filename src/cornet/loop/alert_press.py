"""Pressing a button of an alert and making sure it worked: a prompt that is still open after the press has not been dealt with, whatever the press reported.

A system prompt (a permission asked by macOS itself) may ignore a synthetic click, so each way of pressing is followed by a look: the next way is tried only if the alert is still there, and when none works the person is told which button to click (alerts.md)."""

from __future__ import annotations

import subprocess
import time
from typing import Callable

SCRIPT = '''tell application "System Events"
  tell process "{owner}"
    repeat with w in windows
      try
        click button "{label}" of w
        return "ok"
      end try
      try
        click button "{label}" of sheet 1 of w
        return "ok"
      end try
    end repeat
  end tell
end tell
return "none"'''


def quote(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def system_events_press(owner: str, label: str) -> None:
    """Clicks the button through System Events (accessibility), which reaches system prompts a click at a point may not. Raises when it found nothing to click."""
    result = subprocess.run(["osascript", "-e", SCRIPT.format(owner=quote(owner), label=quote(label))], capture_output=True, text=True, timeout=8)
    if result.returncode != 0 or result.stdout.strip() != "ok":
        raise RuntimeError(result.stderr.strip() or "no such button")


def press_until_gone(strategies: list[tuple[str, Callable[[], None]]], gone: Callable[[], bool], settle: float = 0.7, sleep=time.sleep) -> str | None:
    """The name of the first way of pressing after which the alert is gone, or None when none of them closed it."""
    for name, press in strategies:
        try:
            press()
        except Exception:
            continue
        sleep(settle)
        if gone():
            return name
    return None
