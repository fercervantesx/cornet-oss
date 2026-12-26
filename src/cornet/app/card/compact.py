"""The card while Cornet acts: a small, faded strip with only the newest words and the newest action, which lets every mouse event through, so
it never stands between Cornet and what it is clicking. When Cornet is done (or asks to be approved) it is the whole card again, solid, and
its text can be scrolled and copied."""

from __future__ import annotations

FADED = 0.4        # how see-through the strip is: enough to read at a glance, little enough not to draw the eye
FADED_SOLID = 0.85  # the same with Reduce Transparency on: faded is still a hint, but the words must stay easy to read
HEIGHT = 58        # points
WORDS_KEPT = 120   # characters of the newest words
ASKING = "— Enter to approve"


def is_compact(working: bool, turns: list, written: bool = False) -> bool:
    """Whether the card should be the strip: Cornet is working, nothing is waiting for the person's answer, and the answer is heard.
    A request typed on the card is answered on the card, so the card stays whole and readable while it works."""
    asking = bool(turns) and turns[-1][0] == "assistant" and ASKING in turns[-1][1]
    return bool(working) and not asking and not written


def summary(turns: list) -> tuple[str, str]:
    """(the newest words, the newest action) of the request in progress, each as one line."""
    last = max((i for i, turn in enumerate(turns) if turn[0] == "user"), default=-1)
    since = turns[last + 1:]
    words = next((" ".join(text.split()) for role, text in reversed(since) if role in ("assistant", "thought") and text.strip()), "")
    action = next((text.split("\n")[-1] for role, text in reversed(since) if role == "tool" and text.strip()), "")
    if len(words) > WORDS_KEPT:
        words = "…" + words[-WORDS_KEPT:].split(" ", 1)[-1]
    return words or "Working…", ("› " + action) if action else ""
