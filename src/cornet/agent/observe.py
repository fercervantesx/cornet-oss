"""Seeing what an action did: small grey pictures of the screen before and after, what changed, and the refusals of an action that
already did nothing."""

import io
import time
from typing import Callable

import numpy as np
from PIL import Image

from cornet import tracing


SETTLE = 0.3          # seconds an action gets to show its effect on the screen before the screen is compared
SETTLE_AGAIN = 0.6    # and a second wait when nothing had changed yet (menus and pages are slower than a click)
SETTLE_SLOW = 1.8     # and up to this much more, looked at every POLL seconds, before it is said that nothing changed: a canvas app such as Figma opened a panel after about two seconds, and "no visible change" made the click look failed
POLL = 0.25
CHANGED = 24          # how much a pixel's brightness (0-255) must differ to count as changed
NOTICEABLE = 0.002    # share of the screen that must change before it counts as a visible change
REFUSED_LIMIT = 4   # ponytail: fixed; refusals in a row after which the round is ended
STALL_LIMIT = 3   # ponytail: fixed; this many no-effect actions in a row stop pixel and key guessing until read_app/find_menu is used
GUESSED = {"click", "double_click", "drag", "press_key", "scroll"}   # actions aimed by guesswork, not by a control reference


def thumbnail(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L").resize((160, 100)), dtype=np.int16)


def thumbnail_of(screen: Callable[[], bytes]) -> Callable[[], np.ndarray | None]:
    def probe():
        try:
            return thumbnail(Image.open(io.BytesIO(screen())))
        except Exception:
            return None
    return probe


def describe_change(before: np.ndarray, after: np.ndarray, percent: bool = False) -> tuple[float, str]:
    """(share of the screen that changed, in words). Positions use the 0-1000 scale the model points with, or percent of the
    screen for a model that points in pixels of its image (percent=True): a bare number would read as pixels to it."""
    moved = np.abs(before - after) > CHANGED
    share = float(moved.mean())
    if share < NOTICEABLE:
        return share, "No visible change on the screen."
    ys, xs = np.nonzero(moved)
    h, w = moved.shape
    scale, unit = (100, "%") if percent else (1000, "")
    box = f"x {xs.min() * scale // w}{unit}-{(xs.max() + 1) * scale // w}{unit}, y {ys.min() * scale // h}{unit}-{(ys.max() + 1) * scale // h}{unit}"
    if share > 0.6:
        return share, "Most of the screen changed (a new window or page)."
    return share, f"The screen changed ({max(1, round(share * 100))}% of it), around {box}."


def focus_of(where: str) -> str:
    """The part of a 'Now: ...' description that says where the keyboard is ("focus: ..."), or "" when it does not say."""
    at = where.find("focus: ")
    return where[at:] if at >= 0 else ""


class ObserveMixin:
    """Runs each action for Cornet (core.py) and reports its effect on the screen (self.probe, self.desk)."""

    def tried_note(self) -> str:
        """What already did nothing for this request, for the model to read at the start of each round (empty at the start)."""
        if not self.failed:
            return ""
        worst = sorted(self.failed.items(), key=lambda item: -item[1])[:6]
        items = "; ".join(f"{key[0]} {', '.join(str(part) for part in key[1:])}" + (f" (x{count})" if count > 1 else "") for key, count in worst)
        return f"\n\nAlready tried in this request and it did nothing: {items}. Do not repeat these; choose another way."

    def observed(self, result: str, run: Callable[[], object], key: tuple = ()) -> str:
        """Run an action and report what it did to the screen, so the model learns when a click hit nothing. The same action
        straight after one that changed nothing is not run again: `key` says what counts as the same."""
        context = self.desk.where() if self.desk is not None else ""
        if context != self.context:   # another window or another field: what failed before says nothing about this
            self.context, self.misses, self.stalled = context, set(), 0
        if key and key in self.misses:
            tracing.event("repeat_refused", action=result)
            self.failed[key] = self.failed.get(key, 0) + 1
            self.refused_in_row += 1
            if self.refused_in_row >= REFUSED_LIMIT and self.runner is not None:   # asking again and again is not going to work: start the round over
                self.refused_in_row = 0
                self.runner.cancel(after_current_tools=True)
                self.looked = True   # the next round carries a fresh screen
                return ("Stop: you have asked for this several times and it does nothing. This round is over; on the next one, "
                        "choose a different way (another control, find_menu, a keyboard shortcut) or say what blocks you.")
            return (f"Not done: you already did exactly this and the screen did not change. Look at the screen and try something "
                    "different: another place, a keyboard shortcut, a menu command (find_menu), or say what blocks you.")
        self.refused_in_row = 0
        if self.stalled >= STALL_LIMIT and key and key[0] in GUESSED:
            tracing.event("stall_refused", action=result, stalled=self.stalled)
            return (f"Not done: your last {self.stalled} actions changed nothing, so guessing again will not help. Call read_app "
                    "and act with press_control, type_into or choose_option on a control from the list, or use find_menu. If the "
                    "controls do not show it, say plainly what blocks you instead of trying more.")
        before = self.probe() if self.probe else None
        outcome = run()
        text = result if outcome is None or not str(outcome).strip() else str(outcome)
        if before is None or self.stopped():
            return text
        time.sleep(SETTLE)
        after = self.probe()
        if after is not None and (np.abs(before - after) > CHANGED).mean() < NOTICEABLE:   # nothing yet: slow apps need a moment more
            time.sleep(SETTLE_AGAIN)
            again = self.probe()
            after = again if again is not None else after
            waited = 0.0
            while after is not None and (np.abs(before - after) > CHANGED).mean() < NOTICEABLE and waited < SETTLE_SLOW and not self.stopped():   # still nothing: a slow app may be about to answer
                time.sleep(POLL)
                waited += POLL
                again = self.probe()
                after = again if again is not None else after
        if after is None:
            return text
        share, words = describe_change(before, after, percent=self.profile.get("coord_space") != "norm1000")
        if share < NOTICEABLE:   # remember a miss; forget them all once something changes
            self.stalled += 1
            if key:
                self.misses.add(key)
                self.failed[key] = self.failed.get(key, 0) + 1
        else:
            self.stalled, self.misses = 0, set()
        tracing.event("effect", action=text[:40], changed=round(share, 4))
        self.quiet_focus = focus_of(self.desk.where()) if text.startswith("clicked") and share < NOTICEABLE and self.desk is not None else ""
        hint = " (A click into a text field often looks like this: type with type_into, or check focus. Some apps answer slowly: call look once before you click the same place again, the click may have worked.)" if share < NOTICEABLE and text.startswith("clicked") else ""
        where = self.desk.where() if self.desk is not None else ""
        if text.startswith("clicked") and where and any(f"focus: {role}" in where for role in ("WebArea", "Group", "ScrollArea", "Window")):
            hint = (" The click landed on the page, not on a field or button (the focus is on the page): find the exact spot with "
                    "find_text on its label, or use press_control, then click again.")
        if where and self.action_log:   # so the end check knows what the action did, not only what was asked
            self.action_log[-1] = f"{self.action_log[-1]} => {where} [{words}]"[:320]   # where the keyboard is after it, and what changed on screen
        return f"{text}. {words}{hint}" + (f" Now: {where}." if where else "")
