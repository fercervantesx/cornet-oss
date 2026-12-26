"""When a route fails, think of another one: the signals that a request ended with part of the goal still open, and the nudge that follows.

Two signals, neither tied to any tool or site. The strong one is structural and needs no words: a tool result that is a dead end (an error, a missing page, a
refusal) and nothing that worked after it, so the model is finishing on a failure. The weak one reads what the person was told for an admission that something
is not done ("I could not find...", "I have not checked..."): English only, so it is a second line. Either way the model gets one more round (at most
MAX_POKES a request) to think of a reasonable alternative and take it; if there is none it says nothing more, and what it already said stands (core.py _poke)."""

from __future__ import annotations

import re

from cornet.agent import prompts

MAX_POKES = 2   # a second poke only when the first led somewhere (it made tool calls)
ADMITS = re.compile(
    r"\b(?:could\s?n[o']t|can[o']t|cannot|can't|unable to|wasn't able|was not able|not able to|did not find|didn't find|haven't (?:checked|found|been able|looked)|"
    r"have not (?:checked|found|been able|looked)|not yet (?:checked|found|looked)|failed to|no results?|isn't available|is not available|don't have (?:a|the) (?:price|answer))\b", re.IGNORECASE)
DEAD_END = re.compile(
    r"(?:^not done:|^error:|\b40[0-9]\b|\b50[0-9]\b|page not found|does not exist|not found|could not open|refuses|blocked|timed out|timeout|no match|unknown ref|is covered by)",
    re.IGNORECASE)


def admits_a_gap(text: str) -> bool:
    return bool(text) and bool(ADMITS.search(text))


def dead_end(text: str) -> bool:
    return bool(DEAD_END.search(" ".join(text.split())[:240]))


def nudge(failed: list[str]) -> str:
    """The model-facing text for one poke, with what failed (at most two lines) so it knows what not to repeat."""
    return prompts.ALTERNATIVES.format(failed=("What did not work: " + "; ".join(failed[-2:])[:300] + ". ") if failed else "")
