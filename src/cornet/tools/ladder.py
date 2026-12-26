"""Escalation ladders: a tool that can fail in a way another route might survive tries the routes itself, cheapest first, before it reports a failure.

A route returns an Outcome. When it fails, its `kind` says why: "blocked" (the site refuses a machine reader, a bot check), "slow" (no answer in time), "empty" (a page
that is only script, or nothing worth reading), "error" (something else), or "missing" (it does not exist: no other route will find it, so the ladder stops there).
The ladder climbs on every kind but "missing". If every route fails, `failure` writes what the model reads: the kind, what was tried, and what to do next, so the
model starts from a decision and not from a bare error. The same shape suits any tool: read a page, open a page, find a file."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

CLIMB = {"blocked", "slow", "empty", "error"}   # every kind but "missing"


@dataclass
class Outcome:
    ok: bool
    text: str = ""
    kind: str = ""     # why it failed (see above); "" when it worked
    detail: str = ""   # the exact error, for the person who reads the trace


def climb(routes: list[tuple[str, Callable[[], Outcome]]]) -> tuple[Outcome, list[str]]:
    """Runs the routes in order until one works or one says the thing does not exist. (the last outcome, the names of the routes that ran)"""
    tried: list[str] = []
    outcome = Outcome(False, kind="error", detail="no route")
    for name, route in routes:
        tried.append(name)
        outcome = route()
        if outcome.ok or outcome.kind not in CLIMB:
            break
    return outcome, tried


NEXT = {   # what to do next, by kind (model-facing)
    "missing": "That page does not exist. Do not guess another address: find the real one with web_search, or an article, a review or a retailer that states what you need.",
    "blocked": "That site refuses automated readers. Find the same facts elsewhere with web_search (an article, a review, another seller), or open the page in the person's own "
               "browser with open_url and read the screen with the screen tools.",
    "slow": "The site did not answer in time. Try another source for the same facts, or the same address once more later.",
    "empty": "The page has no readable text for a machine (it may need a login, or be mostly pictures or script). Find the facts in another source with web_search.",
    "error": "The page could not be opened. Try another source for the same facts with web_search.",
}


def failure(outcome: Outcome, tried: list[str], subject: str = "that page") -> str:
    """The reply for a tool that is out of routes."""
    steps = f" (tried: {', '.join(tried)})" if len(tried) > 1 else ""
    return f"Could not read {subject}{steps}: {outcome.kind or 'error'}. {NEXT.get(outcome.kind, NEXT['error'])}"
