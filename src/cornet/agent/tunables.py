"""The fenced surface the improvement loop (evals/improve.py) may change: a few hint texts and thresholds of intent.py, and nothing else.
Overrides come from the JSON file named by $CORNET_TUNABLES (unset in every released build, so this does nothing there). Anything outside
this table, or out of range, is ignored: the risk gate, approvals, excluded apps and the eval checks are deliberately not here."""

from __future__ import annotations

import json
import os

TEXTS = ("HINT_VAGUE", "HINT_LONG", "HINT_SHORT")   # at most MAX_TEXT characters each
NUMBERS = {"LONG_AT": (0.3, 0.8), "SHORT_AT": (0.2, 0.6), "HINT_AT": (0.5, 0.9), "HINT_AT_VAGUE": (0.6, 0.95)}
MAX_TEXT = 900


def clean(raw: dict) -> dict:
    """The part of `raw` that is allowed: known keys, texts of sensible size, numbers inside their range."""
    out = {}
    for key, value in (raw or {}).items():
        if key in TEXTS and isinstance(value, str) and 10 <= len(value) <= MAX_TEXT:
            out[key] = value
        elif key in NUMBERS and isinstance(value, (int, float)) and not isinstance(value, bool) and NUMBERS[key][0] <= value <= NUMBERS[key][1]:
            out[key] = float(value)
    return out


def load() -> dict:
    path = os.environ.get("CORNET_TUNABLES")
    if not path:
        return {}
    try:
        with open(path) as handle:
            return clean(json.load(handle))
    except Exception:
        return {}
