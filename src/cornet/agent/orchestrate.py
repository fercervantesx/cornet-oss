"""What happens to a request before the agent runs, as a decision with no side effects (loop/request.py process() carries it out).

Pulled out of voice_loop so it can be tested: Jev's intent says explain or act or ask; the fast path may take a single command; the rest
goes to the agent. Also the rule for Esc, which depends on what the card and the agent are doing."""

from __future__ import annotations

from dataclasses import dataclass

from cornet.agent import fastpath, reactions
from cornet.agent import intent, request_rules


@dataclass
class Plan:
    kind: str                       # "chat" (answer in words, no screen), "clarify" (ask one question), "fast" (a single command the code can do), "agent"
    explain: bool | None = None     # intent's decision when Jev gave one, else None (the rules decide in the agent)
    hints: tuple = ()
    shadow: bool = False            # the fast path should be logged in the background, and the agent runs regardless
    found: object = None            # the fast path's route, when it was asked (mode "on")
    reaction: str = ""              # the emoji Jev chose for the message ("" for none)
    project: bool = False           # a big job: carried out as a project (projects/), started at once
    judged: bool = False            # Jev answered (so `reaction` is its word; otherwise the plain rules in agent/reactions.py decide)


def plan(question: str, *, dev: bool, intent_on: bool, ask_on: bool, asked_before: bool, fast_mode: str, key: str | None,
         rules, decide=intent.decide, route=fastpath.route, pointed: bool = False, context: dict | None = None, files_recent: bool = False) -> Plan:
    """`pointed`: the person moved the pointer while talking, so the request is about the screen: no greeting shortcut and no fast path, but
    explain or act is still decided."""
    explain, hints, reaction, judged = None, (), "", False
    project = request_rules.is_long_task(question)
    if not pointed and intent.is_chat(question):   # "hi", "thanks": the rules are enough, in every build
        return Plan("chat")
    if dev and intent_on:
        decision = decide(question, rules, key) if not context else decide(question, rules, key, context=context)
        if decision.source == "jev":
            explain, hints, reaction, judged = decision.explain, decision.hints, getattr(decision, "reaction", ""), True
            project = project or getattr(decision, "long_task", False)
            if getattr(decision, "long_task", False):   # the decision model read the Muse-style request as a question (0.82 explain); a big job to leave alone is a job
                explain = False
            if getattr(decision, "chat", False) and not pointed:   # Jev: nothing here needs the screen
                return Plan("chat", explain, tuple(hints), reaction=reaction, judged=judged)
            if decision.ask and not asked_before and ask_on:
                return Plan("clarify", explain, tuple(hints), reaction=reaction, judged=judged)
    if files_recent and request_rules.is_file_followup(question):   # "where are they?", "open them", "zip those": about files Cornet made, so it acts (a question reading would take its tools away)
        explain = False
    if request_rules.is_research_task(question):   # it needs the browser: the explanation agent has none
        explain = False
    result = Plan("agent", explain, tuple(hints), reaction=reaction, judged=judged, project=bool(project and not explain))
    mode = fast_mode if dev and not pointed else "off"
    if mode != "off" and not (explain or rules(question)):
        if mode == "shadow":
            result.shadow = True
        elif (found := route(question, key)) is not None:
            result.found = found
            if found.fast and found.op in fastpath.HANDLED and found.app:
                result.kind = "fast"
    return result


def reaction_for(chosen: Plan, question: str, handoff: str | None) -> str | None:
    """The emoji for the person's message, or None: Jev's reading of it when it answered, the plain rules when it did not; never for a hand-off from Claude Code."""
    if handoff is not None:
        return None
    if chosen.reaction:
        return chosen.reaction
    return None if chosen.judged else reactions.for_request(question, bool(chosen.explain))


def escape_action(*, working: bool, spins: bool, typing: bool, bubble_visible: bool, approval_pending: bool) -> str:
    """What Esc does: "box" (the reply box owns it and closes the card), "dismiss" (an answer is showing and nothing runs), or "stop"
    (anything running, or an approval waiting, is stopped, whoever has the keyboard)."""
    busy = working or spins
    if typing and not busy and not approval_pending:
        return "box"
    if bubble_visible and not busy and not approval_pending:
        return "dismiss"
    return "stop"


def live_route(text: str, key: str | None, strict: bool, rules, route=fastpath.route):
    """The route for one phrase heard in live mode when it can be run at once (open or switch to an app, named exactly), else None:
    the words go to the agent when the key is let go. `strict` is "ask before every action": nothing runs on its own then."""
    from cornet import tracing
    if not key or strict or rules(text):
        return None
    found = route(text, key)
    if found is None or not (found.fast and found.op in fastpath.HANDLED and found.app):
        tracing.event("live_phrase", text=text, handled=False, op=found.op if found else None, why=found.why if found else "no answer")
        return None
    return found
