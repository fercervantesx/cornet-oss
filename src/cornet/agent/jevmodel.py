"""Jev as a Strands decision model. DecisionModel (Strands) is the maintained base: it validates the questions, opens the standard `decision`
span, times the call and returns one result shape. What Strands' own TypeSafeDecisionModel cannot say is kept here, on TypeSafe's wire format:
a description for every choice (`criteria`), a structured `state` the questions refer to by name, screenshots (`assets`), and the address and credential
(jevnet). Callers decide on the probabilities in `metadata.probabilities`, not on the True/False or Uncertain answer, so
their thresholds (0.85 vague, 0.3 alert risk ...) keep working. If Strands' TypeSafe model gains these, this file shrinks to the routing."""

from __future__ import annotations

import asyncio
import concurrent.futures
import time

from strands.decisions import DecisionModel, DecisionResult
from strands.decisions.types import DecisionMetadata

from cornet.agent import jevnet
from cornet.agent import localjev

NO_INSTRUCTIONS = "(see the choices)"   # a choice question may have only criteria; Strands wants a question text, so this stands in and is not sent


def to_question(wire: dict) -> dict:
    """A TypeSafe wire question ({"type": "noul"|"choice", "instructions", "criteria"}) as a Strands Question, criteria kept."""
    text = wire.get("instructions") or NO_INSTRUCTIONS
    if wire["type"] == "noul":
        return {"question": text, "choices": "boolean"}
    return {"question": text, "choices": list(wire["criteria"]), "criteria": wire["criteria"]}


def to_wire(question: dict) -> dict:
    instructions = {} if question["question"] == NO_INSTRUCTIONS else {"instructions": question["question"]}
    if question["choices"] == "boolean":
        return {"type": "noul", **instructions}
    return {"type": "choice", **instructions, "criteria": question.get("criteria") or {c: None for c in question["choices"]}}


class JevDecisionModel(DecisionModel):
    def __init__(self, key, url: str = jevnet.TYPESAFE_URL, timeout: float = 8.0, model: str = "jev-latest") -> None:
        self.key, self.url, self.timeout, self.model = key, url, timeout, model

    async def _ask(self, state, questions, *, assets: dict | None = None, **kwargs) -> DecisionResult:
        body = {"model": self.model, "state": state, "questions": {q: to_wire(v) for q, v in questions.items()}}
        if assets:
            body["assets"] = assets
        started = time.perf_counter()
        raw = await asyncio.to_thread(jevnet.post, body, self.key, self.url, self.timeout)
        answers, probabilities, confidence = {}, {}, {}
        for qid, question in questions.items():
            got = raw[qid]
            if question["choices"] == "boolean":
                p = float(got["noul"])
                answers[qid], probabilities[qid], confidence[qid] = p >= 0.5, {"true": p, "false": 1 - p}, abs(2 * p - 1)
            else:
                chosen = got["choice"]
                probabilities[qid] = {c: float(v) for c, v in got.get("probabilities", {}).items()}
                answers[qid], confidence[qid] = chosen, probabilities[qid].get(chosen, 0.0)
        return DecisionResult(answers=answers, metadata=DecisionMetadata(
            latency_ms=round((time.perf_counter() - started) * 1000), provider_name="typesafe", model_id=self.model,
            probabilities=probabilities, confidence=confidence))


def ask_wire(body: dict, key, url: str, timeout: float) -> dict:
    """Answers to a request body in TypeSafe's shape ({"q": {"noul": p}} or {"q": {"choice": c, "probabilities": {...}}}), asked through the
    decision model so Strands validates and traces it. Blocking and safe to call from any thread, with or without an event loop of its own.
    A localjev.Local key sends the questions to Cornet's own engine on this Mac instead (setting "local_decisions")."""
    if isinstance(key, localjev.Local):
        return localjev.ask_wire(body, key.url, timeout)
    questions = {q: to_question(v) for q, v in body["questions"].items()}
    model = JevDecisionModel(key, url, timeout, body.get("model", "jev-latest"))
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        result = pool.submit(lambda: asyncio.run(model.ask(body["state"], questions, assets=body.get("assets")))).result()
    out = {}
    for qid, question in questions.items():
        probs = result.metadata.probabilities[qid]
        out[qid] = {"type": "noul", "noul": probs["true"]} if question["choices"] == "boolean" else {"type": "choice", "choice": result.answers[qid], "probabilities": probs}
    return out
