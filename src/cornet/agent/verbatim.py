"""Exact wording. When the person says "reply with this: ..." or "type: ..." the words after it are theirs and go in as they are.

In a real case the request was `Ok let's reply with this: 1. Yes, allow cornet to read alerts any way possible. 2. If we're on the allow/skip permissions mode - Cornet should
automatically deal with them.` and what Cornet typed into the other session was its own rewrite (`type_text(prose=true)`): "let Cornet read alerts", "deal with those permission
alerts automatically". The change of one phrase ("deal with them" to "deal with those permission alerts") narrowed what was asked. So: the dictated text is found in the request,
the model is told to type it exactly, and when it types something that is plainly that text reworded, the person's own words are typed instead."""

import difflib
import re

INTRO = re.compile(r"\b(reply|respond|answer|write|type|say|send|tell\b[^:\n]{0,40}|paste|enter|put)\b[^:\n]{0,50}\b(this|these|the following|exactly|word for word|verbatim|as follows)\b[^:\n]{0,15}:\s*",
                   re.IGNORECASE)
QUOTED = re.compile(r"\b(say|type|write|reply|respond|send|paste|tell\b[^\"“\n]{0,30})\b[^\"“\n]{0,40}[\"“]([^\"”]{12,1200})[\"”]", re.IGNORECASE)
SAME_AT = 0.55   # how alike (0 to 1) two texts must be for the typed one to be taken as the dictated one reworded


def payload(request: str) -> str | None:
    """The text the person dictated inside their request, or None when they did not give any."""
    found = INTRO.search(request)
    text = request[found.end():].strip() if found else ((QUOTED.search(request) or [None, None, None])[2] or "").strip()
    return text if 3 <= len(text.split()) <= 250 else None


def _plain(text: str) -> str:
    return " ".join(re.sub(r"^\s*\d+[.)]\s*", "", line).strip() for line in text.lower().replace("’", "'").splitlines())


def same_message(typed: str, dictated: str) -> bool:
    """Whether `typed` is the dictated text, reworded or not (so the dictated text can be typed in its place), and not something else the request needs typed."""
    return difflib.SequenceMatcher(None, _plain(typed), _plain(dictated)).ratio() >= SAME_AT


def exact(typed: str, dictated: str | None) -> str:
    """What to type: the dictated text when `typed` is that text in other words, else `typed` itself."""
    return dictated if dictated and typed != dictated and same_message(typed, dictated) else typed


NOTE = ("\n(The person dictated the exact text to use; type it exactly as given, with its numbering, line breaks and every word, and do not rewrite, shorten, reorder or merge it. "
        "Their text:\n{}\n)")
