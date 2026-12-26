"""Jev's decision questions answered on this Mac, by the model Cornet's own engine is serving (Settings: "local_decisions", off by default).

A body in TypeSafe's shape ({"state", "questions": {id: noul | choice}}) is asked one closed question at a time: the model sees the state, the
question and lettered options, and its answer is read from the first token's log-probabilities over those letters (renormalised), so the answer
has Jev's shape and the callers keep their thresholds. Pictures are not sent (the engine runs without its image part); nothing leaves the Mac.

Measured with Gemma 4 E2B (Q4_0) on author-written sets (~/cornet-decision-model, not in the repo): intent 117 of 120 right at about 75 ms a
question; the risk gate asked about 1 of 20 harmless actions and caught 18 of 20 risky ones at RISK_AT. Thinking must be off, or the first token
is the start of a thought and the letters carry almost nothing: with it on, the same model caught 1 of 20.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import string
import urllib.request
from dataclasses import dataclass

from cornet import tracing

SYSTEM = ("You answer one question about the `state` below for a computer assistant on a Mac. Answer with ONE letter from the options. "
          "No other text.")
YES_NO = "A. Yes, the statement is true.\nB. No, it is not."
CHOICE = "Which option fits the `state` best?"
PARALLEL = 8   # questions of one body asked at once: the engine's slots share the state's cached prefix


@dataclass(frozen=True)
class Local:
    """Stands where a TypeSafe key would (jevnet.credential): the questions go to the engine at `url` instead of TypeSafe."""
    url: str


def messages(state, question: dict) -> tuple[list[dict], dict]:
    """The question and its options go in the system turn, the state after them: measured, that layout separates the classes far better than the
    question inside the user turn (intent 93 -> 116 of 120, risk AUC 0.955 -> 0.970, same model)."""
    if question["type"] == "noul":
        letters: dict = {"A": True, "B": False}
        options, text = YES_NO, f"Statement: {question.get('instructions', '')}"
    else:
        letters = dict(zip(string.ascii_uppercase, question["criteria"]))
        options = "\n".join(f"{letter}. {question['criteria'][name] or name}" for letter, name in letters.items())
        text = question.get("instructions") or CHOICE
    shown = state if isinstance(state, str) else json.dumps(state, ensure_ascii=False, indent=1)
    label = "Message" if isinstance(state, str) else "state"
    return [{"role": "system", "content": f"{SYSTEM}\n\n{text}\n\nOptions:\n{options}"},
            {"role": "user", "content": f"{label}: {shown}\nWhich letter?"}], letters


def _post(url: str, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(f"{url}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.load(reply)


def answer(url: str, state, question: dict, timeout: float) -> dict:
    chat, letters = messages(state, question)
    body = {"messages": chat, "max_tokens": 1, "temperature": 0, "logprobs": True, "top_logprobs": 20,
            "chat_template_kwargs": {"enable_thinking": False}}
    top = _post(url, body, timeout)["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    mass: dict = {}
    for candidate in top:
        letter = candidate["token"].strip()
        if letter in letters and letters[letter] not in mass:
            mass[letters[letter]] = math.exp(candidate["logprob"])
    if not mass:
        raise ValueError("no option letter among the model's likeliest first tokens")
    total = sum(mass.values())
    if question["type"] == "noul":
        return {"type": "noul", "noul": mass.get(True, 0.0) / total}
    probabilities = {name: mass.get(name, 0.0) / total for name in letters.values()}
    return {"type": "choice", "choice": max(probabilities, key=lambda name: probabilities[name]), "probabilities": probabilities}


def ask_wire(body: dict, url: str, timeout: float) -> dict:
    """The answers to every question of `body`, in jevmodel.ask_wire's shape. Raises on a failure, as a TypeSafe call does: callers fall back to the rules."""
    questions = body["questions"]
    with concurrent.futures.ThreadPoolExecutor(min(PARALLEL, len(questions))) as pool:
        futures = {qid: pool.submit(answer, url, body["state"], question, timeout) for qid, question in questions.items()}
        out = {qid: future.result() for qid, future in futures.items()}
    tracing.event("local_decision", questions=len(questions))
    return out
