"""Jev as the judge of "is the request done?" (Settings > Developer > Verifier: Jev). It looks at the screenshot the LLM verifier would look at
and answers yes or no with a probability; when no, it picks the likeliest reason from a closed list, and each reason has a fixed hint for the
agent. Developer builds with a TypeSafe key only; any failure hands the check back to the LLM verifier. Images are an experimental feature
of the API (the header below turns them on)."""

from __future__ import annotations

import base64
import time

from cornet.agent import jevmodel
from cornet.agent import jevnet
from cornet.agent import localjev
from cornet import tracing

URL = "https://api.typesafe.ai/v1/systemone"
TIMEOUT = 8.0
QUESTION = ("The request in `request` has been completely carried out, as `screen` and `facts` show now. If any part of it is not visible "
            "as done, or the screen shows an error, a dialog still waiting, or a different app, the answer is no.")


MISSING = {   # the usual ways a request is not finished: Jev picks the likeliest, the agent can be given the matching remedy
    "dialog_open": "A dialog, sheet, menu or popup is still open and waiting for an answer.",
    "wrong_app": "A different app or window is in front than the one the request is about.",
    "value_wrong": "A field, slider, setting or text shows a different value than the request asked for.",
    "not_selected": "The item the request is about is not selected, ticked, chosen, or switched on or off as asked.",
    "error_shown": "An error message or a warning is showing.",
    "still_loading": "Something is still loading or in progress.",
    "wrong_target": "The last keys, typing or clicks went to a different element than the request needs (for example a search field, another pane or another window had the focus).",
    "wrong_pane": "A scroll or drag moved a different pane or area than the one the request is about.",
    "nothing_changed": "The screen looks unchanged: the action seems to have had no effect.",
    "partly_done": "Part of the request is done and another part is not done yet.",
    "not_visible": "The result is not visible on this screen: it may be scrolled out of view or somewhere else.",
    "other": "None of the above.",
}


TEXT_QUESTION = QUESTION.replace("`screen` and `facts` show", "`facts` and `actions_taken` show").replace("The request in `request`", "The request in `request`")


def build(request: str, jpeg: bytes | None, facts: str, actions: str = "") -> dict:
    """The check as one request. With no picture (`jpeg` None) it is judged from the facts and the actions alone."""
    ref = "screen-1"
    state = {"request": request, "facts": facts.strip() or "none"}
    if jpeg is not None:
        state["screen"] = ref
    if actions:
        state["actions_taken"] = actions
    body = {"model": "jev-latest", "state": state,
            "questions": {"done": {"type": "noul", "instructions": QUESTION if jpeg is not None else TEXT_QUESTION},
                          "missing": {"type": "choice", "criteria": MISSING,
                                      "instructions": "If the request in `request` is not finished, what is most likely missing or wrong, as "
                                                      + ("`screen` shows now?" if jpeg is not None else "`facts` and `actions_taken` show now?")}}}
    if jpeg is not None:
        body["assets"] = {ref: {"type": "image", "format": "jpg", "data_base64": base64.b64encode(jpeg).decode()}}
    return body


def completed(request: str, jpeg: bytes | None, facts: str, actions: str, key: str | None) -> dict | None:
    """{"p": P(done), "missing": the likeliest reason it is not, "missing_p": its probability}, or None (no key, a failure, too slow).
    Never raises."""
    if not key or isinstance(key, localjev.Local):   # a model on this Mac answers only intent until each decision is measured on it (agent/localjev.py): the rules decide this one
        return None
    started = time.time()
    try:
        answers = jevmodel.ask_wire(build(request, jpeg, facts, actions), key, URL, TIMEOUT)
        p = float(answers["done"]["noul"])
        missing = answers["missing"]["choice"]
        result = {"p": p, "missing": missing, "missing_p": float(answers["missing"]["probabilities"].get(missing, 0.0))}
        tracing.event("jev_check", p_done=round(p, 3), missing=missing, ms=round((time.time() - started) * 1000))
        tracing.span("jev.verify", "EVALUATOR", request, {"p_done": round(p, 3), "missing": missing, "missing_p": round(result["missing_p"], 2)},
                     started, (time.time() - started) * 1000, **{"eval.name": "request completed"})
        return result
    except Exception as problem:
        tracing.event("jev_check", error=f"{type(problem).__name__}: {problem}"[:120])
        return None


USER_REASON = {   # the same reasons as REMEDY, said to the person (REMEDY is an instruction for the model and is never read out to them)
    "dialog_open": "a dialog is still waiting for an answer",
    "wrong_app": "a different app is in front than the one you meant",
    "value_wrong": "a value on the screen is not what you asked for",
    "not_selected": "I could not see it selected or switched as you asked",
    "error_shown": "an error or a warning is showing",
    "still_loading": "something still looks like it is loading",
    "wrong_target": "my last keys or clicks may have gone to the wrong place",
    "wrong_pane": "I may have moved a different area than the one you meant",
    "nothing_changed": "the screen looks unchanged",
    "partly_done": "only part of it looks done",
    "not_visible": "I cannot see the result on this screen",
    "other": "",
}

REMEDY = {   # what the agent is told for each reason (agent/verify.py _verify)
    "dialog_open": "A dialog, sheet or popup is still open. Read it with read_app, answer it, then look again.",
    "wrong_app": "A different app is in front than the one the request is about. Bring that app to the front once. If it has no window or cannot be reached, stop and tell the user plainly; do not open other apps to look for it.",
    "value_wrong": "A value on the screen is not what was asked. Look at the field or setting and set it again.",
    "not_selected": "The item is not selected, ticked or switched as asked. Select or toggle it, then look again.",
    "error_shown": "An error or a warning is showing. Read it and fix what it says.",
    "still_loading": "It is still loading. Wait a moment, then look again.",
    "wrong_target": "The keys or clicks went to the wrong element. Look at where the focus is, click or select the element you mean, then act again.",
    "wrong_pane": "That moved a different pane. Aim the scroll at the pane you mean (scroll with x and y; to=top or to=bottom goes all the way).",
    "nothing_changed": "The last action seems to have had no effect. Try another way: a menu command, or a control by its reference.",
    "partly_done": "Only part of the request is done. Finish the part that is left.",
    "not_visible": "The result is not visible on this screen. Scroll, or go to where it should be.",
    "other": "The request does not look finished. Look at the screen and finish it.",
}
DONE_AT = 0.5   # P(done) at or above this counts as finished


def verdict(result: dict | None) -> tuple[bool, str] | None:
    """(finished, what is missing) from completed()'s answer, or None when Jev gave none (the LLM verifier decides then)."""
    if result is None:
        return None
    if result["p"] >= DONE_AT:
        return True, ""
    return False, REMEDY.get(result["missing"], REMEDY["other"])
