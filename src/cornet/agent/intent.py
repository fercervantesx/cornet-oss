"""What the person wants from this request: to be told or shown something (explain), to have it done (act), or neither (other).

Decided once per request, before the agent starts. "explain" with enough certainty keeps the agent's action tools away for this
request; everything else (act, other, unsure, no answer) runs the full agent. The decision comes from TypeSafe's Jev model (a hosted
decision model, about 150 ms, a tiny fraction of a cent) when the person has put their own key in the Keychain (account "typesafe");
without a key, or when the call fails or is slow, the plain rules in agent.is_explanation_request decide. Measured on 76 real requests and 701 written ones: evals notes in the commit message.

Why it is asymmetric: a request wrongly kept in explain mode cannot act, so the bar for explain is high and everything unsure runs the full agent. Callers decide on the raw probabilities
(`metadata.probabilities`), never on the True/False answer; Strands' own TypeSafeDecisionModel is not used because it cannot send criteria, a structured state, images or use its own key
handling. The decision model never names an app (code does: agent/fastpath.py). A big job can still be read as "explain" (0.82 for the sound-library request): see `long_task`.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace

from cornet.agent import jevmodel
from cornet.agent import jevnet
from cornet.agent import localjev
from cornet import tracing
from cornet.agent import tunables

URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-latest"
TIMEOUT = 0.6          # seconds: slower than this and the rules decide
LOCAL_TIMEOUT = 3.0    # a model on this Mac answers each question in about 0.1 s but one engine slot at a time: the ten questions are cut to the two that decide something
LOCAL_SUB_QUESTIONS = ("chat",)
EXPLAIN_AT = 0.6       # P(explain) needed to keep the action tools away; chosen on measured data (see the commit message)
ASK_AT = 0.35          # explain and act both at least this likely: ask which one instead of guessing (about 4% of real requests)
CHAT_AT = 0.7          # P(only a greeting or small talk) needed to answer without looking at the screen
LONG_AT, SHORT_AT = 0.5, 0.4   # P(long reply) at or above this: put it on the card and say little; at or below: say one or two short sentences
LONG_TASK_AT = 0.85   # P(a big job) needed to start it as a project without asking
REACT_AT = 0.6         # P(the chosen kind of message) needed to put its emoji on the message
HINT_AT = 0.7          # a yes/no sub-question this sure adds a one-line hint for the agent
QUESTION = "What does the person want from the assistant in the `state`?"
CRITERIA = {
    "explain": "The person wants to be told or shown something and will do any doing themselves: how to do something, what or where "
               "something is, what something means, what to write or put in a field or form (help with the information or the wording, "
               "when they will fill it in themselves), an explanation, demonstration or animation of how something works, an opinion, or "
               "whether something is possible. Nothing on the computer should change.",
    "act": "The person tells the assistant to do something on the computer itself, including polite requests such as 'can you save it' "
           "or 'could you click Save': click, type, open, close, create, delete, rename, fill in a form for them, play something, "
           "change a setting, build or convert something (a model, an app, a document).",
    "other": "Not a new task: a greeting, thanks, a bare yes or no or 'go ahead', a short follow-up or question about what was just said, "
             "a complaint or correction about something the assistant just did, or a garbled fragment.",
}


SUB_QUESTIONS = {
    "wants_page": "The person in the `state` explicitly asks for an animation, a 3D model, a simulation, a chart or a prototype to be shown or built for them. A question about something on their own screen, or a request to draw in an app, is not this.",
    "chat": "The `state` is only a greeting, thanks, goodbye, small talk, or a question about the assistant itself (who it is, what it can do), "
            "and can be answered completely in words without looking at the screen or at any app. A request about anything on the computer, "
            "a follow-up that depends on what was just said or shown, or a question about the world is not this.",
    "long_answer": "The reply the person in the `state` wants is long: a draft or a piece of writing, a list of several things, steps to follow, code, a comparison, or an explanation that takes more than a few sentences. A fact, a yes or no, a name, a number, one instruction or one sentence of help is not this.",
    "vague": "The request in the `state` does not say what to do: it is only a name or a fragment (a device, a file, a word), a pronoun with nothing it refers to, or too incomplete to act on without guessing what the person wants done with it. A clear instruction, even a short one, is not this.",
    "pointing": "The person in the `state` asks to be shown or pointed at places on their screen: where to click, which buttons or items to press, or 'show me how' to do something that is visible on the screen. Being told in words only, or having it done for them, is not this.",
    "about_screen": "The request in the `state` is about something that is visible on the person's screen right now: what a thing is or says, where something is, what to click or press, how to use what they are looking at, or what is wrong with it. A request about the world in general, a greeting, or one that just names a task with nothing on the screen to refer to is not this.",
    "long_task": "The request in the `state` is a big job that will take many steps and a long time to finish on its own, such as making a whole library, collection, website, report or set of things, or research followed by making something from it. A quick action, a question, a small edit or a single item is not this.",
    "form_help": "The person in the `state` is asking about filling in a form, an application or a document: what to write in it or how to complete it.",
}
REACTION_QUESTION = "Which kind of message is the `state`, and does it deserve an emoji reaction from the assistant?"
REACTIONS = {"celebrate": "🎉", "music": "🎵", "art": "🎨", "code": "💻", "research": "🔎", "task": "👍"}   # the kinds that get one; "none" is the rest
REACTION_CRITERIA = {
    "none": "Anything else: a quick command (open, close, click, type something), a question, a follow-up, a correction, a bare yes or no, a fragment.",
    "celebrate": "The person thanks the assistant, praises it, or shares good news (they finished something, it worked, they passed, won, bought or launched something) with nothing to do or answer.",
    "music": "A substantial request about sound, music or audio: making, finding or editing it (a sound library, a track, a jingle, sound effects).",
    "art": "A substantial request about pictures, design, video or visual material: making or finding images, a logo, a layout, a video.",
    "code": "A substantial request to build or fix software: a script, an app, a website, a tool.",
    "research": "A substantial request to find out or compare things across the web or the person's files: research, shopping, a report.",
    "task": "Any other substantial job with several steps that the assistant will carry out (organise, write up, set up, produce something), not a quick command.",
}
ACT_CLEAR = 0.9   # an act score from this up is an instruction: hints that turn it into a lesson (what to write in a form) are not added
HINT_LONG = ("The reply is long. Write it out in full in one `say` call: it appears on the card and only its first sentence is read aloud, "
             "so make that first sentence say what it is.")
HINT_SHORT = "Answer aloud in one or two short sentences. Do not list or enumerate."
HINT_LONG_SILENT = "The reply is long. Write it out in full in one `say` call: it appears on the card, and nothing is read aloud."   # a typed request: the answer is only read
HINT_SHORT_SILENT = "Keep the answer short. Do not list or enumerate."
HINT_VAGUE = ("The request is only a name or a fragment. Look at the screen and work out the one thing the person most likely wants done with it (a device "
              "name in a Bluetooth list means connect it, a file name means open it), say it in one sentence with set_goal, then do it with controls, not "
              "guessed clicks. If two readings are both plausible and the screen does not settle it, call ask_user with a short question and two or three "
              "answers to tap, instead of guessing.")
HINT_AT_FOR = {"vague": 0.85}   # a bare name scores 0.93 and up, a clear instruction 0.24 or less; "what does this do?" scores about 0.65 and is not vague
_T = tunables.load()   # evals only: the improvement loop's candidate wording and thresholds (tunables.py); empty in a release
LONG_AT, SHORT_AT, HINT_AT = _T.get("LONG_AT", LONG_AT), _T.get("SHORT_AT", SHORT_AT), _T.get("HINT_AT", HINT_AT)
HINT_LONG, HINT_SHORT, HINT_VAGUE = _T.get("HINT_LONG", HINT_LONG), _T.get("HINT_SHORT", HINT_SHORT), _T.get("HINT_VAGUE", HINT_VAGUE)
HINT_AT_FOR = {"vague": _T.get("HINT_AT_VAGUE", HINT_AT_FOR["vague"]), "pointing": 0.45, "about_screen": 0.5}   # pointing: wanted phrases score 0.5 to 0.87, none of 8 others above 0.35
HINTS = {
    "vague": HINT_VAGUE,
    "pointing": ("The person wants to be shown on the screen, not told in a long text. Look at the screen, work out every place they would use, in order, and go "
                 "through all of them one at a time: point_label or point_at with one short sentence about it in `say`. Do not stop after the first one."),
    "about_screen": ("The answer is about something on the screen: point at it while you say it (point_label or point_at with the sentence in `say`), "
                     "each thing you refer to, instead of describing where it is. Do not answer about what is on the screen without pointing at it."),
    "wants_page": "The person wants something shown as a page or animation: look up the facts first (web_search, read_page), then build it with show_page.",
    "form_help": "This is about a form: tell the person what to write and why, one field at a time; do not fill anything in unless they ask you to.",
}


CHAT_RULES = re.compile(
    r"^\W*(?:(?:hey|hi|hello|hola|oye|buenas|buenos d[ií]as|buenas tardes|buenas noches|good (?:morning|afternoon|evening|night)|howdy|yo|"
    r"thanks|thank you|thx|gracias|muchas gracias|bye|goodbye|adi[oó]s|hasta luego|how are you|how's it going|what's up|c[oó]mo est[aá]s|"
    r"qu[eé] tal|who are you|qui[eé]n eres|what can you do|test|testing|cornet)\b[\s,.!?¡¿]*)+$", re.IGNORECASE)


def is_chat(text: str) -> bool:
    """A bare greeting, thanks or small talk, by the rules: nothing to look at, so no screen and no tools."""
    return bool(CHAT_RULES.match(text.strip())) and len(text.split()) <= 6


@dataclass(frozen=True)
class Decision:
    explain: bool          # keep the action tools away for this request
    label: str             # explain, act, other, or "rules"
    p_explain: float | None
    source: str            # "jev" or "rules"
    ms: int
    p_act: float | None = None
    ask: bool = False      # explain and act are both plausible: ask which one the person means
    hints: tuple[str, ...] = ()   # one-line hints for the agent from the yes/no sub-questions
    chat: bool = False     # only a greeting, thanks or small talk: answer in words, no screenshot, no tools
    long_task: bool = False   # a big job to carry out as a project (projects/): started at once
    reaction: str = ""        # the emoji Jev chose for the message (REACTIONS), "" for none: a reaction is for the moments below, never for a quick command or a question


HANDLED_AS = {"explained": "answered in words only: the assistant told the person what to do and did not do it",
              "acted": "the assistant did it on the computer", "other": "a short reply or a question back"}
DELEGATES = re.compile(r"\b(i (actually |really )?(want|need) you to|you (do|write|make|fill|type|send|open|click|draft) (it|that|this)|do it( for me| yourself)?|"
                       r"for me\b|just do it|go ahead( and)?|quiero que (t[uú] )?|hazlo|h[aá]zmelo|escr[ií]belo|ponlo)\b|^\W*(hey,? )?(no|nope)\b[\s,.!]", re.IGNORECASE)


FOLLOW_UP = re.compile(r"^\W*(no|nope|yes|yeah|ok|okay|actually|hey,? no|but|so|then|s[ií]|vale|pero|entonces)\b|\b(write|put|type|do|make|add|fill|send|open|click|save|paste|insert|escribe|ponlo|haz) (it|that|this|them)\b", re.IGNORECASE)


def is_follow_up(text: str) -> bool:
    """Does this request lean on the one before it? Short replies, corrections, "do it for me" and words like "it" or "that". Only then is
    the earlier turn shown to Jev: shown with every request it cost accuracy (74 of 76 real requests right alone, 67 and 70 with an unrelated turn)."""
    return len(text.split()) <= 4 or bool(DELEGATES.search(text)) or bool(FOLLOW_UP.search(text))


def state_for(text: str, context: dict | None):
    """What Jev is shown: the words alone, or (after an earlier request) the words with the earlier request and how it was handled: a
    "no, I want you to write it" after an explanation reads as act only when the explanation is known. Measured on the cases that went wrong
    in a real session: alone 0.30 and 0.46 for act, with the earlier turn 0.74 and 0.69."""
    if not context or not is_follow_up(text):
        return text
    return {"request": text, "previous_request": str(context.get("request", ""))[:300], "previous_handling": HANDLED_AS.get(context.get("handling"), HANDLED_AS["other"])}


def reaction_from(answer: dict | None) -> str:
    """The emoji for Jev's reading of the message: its top choice when it is a kind that gets one and it is sure enough, else nothing."""
    try:
        kind = answer["choice"]
        return REACTIONS.get(kind, "") if float(answer["probabilities"].get(kind, 0.0)) >= REACT_AT else ""
    except (KeyError, TypeError, ValueError):
        return ""


def _ask_jev(text: str, key: str, context: dict | None = None) -> dict:
    """One request, several questions (the choice and the yes/no sub-questions), answered in parallel. Returns the answers."""
    questions = {"intent": {"type": "choice", "instructions": QUESTION, "criteria": CRITERIA}}
    local = isinstance(key, localjev.Local)
    questions.update({name: {"type": "noul", "instructions": words} for name, words in SUB_QUESTIONS.items() if not local or name in LOCAL_SUB_QUESTIONS})
    if not local:
        questions["reaction"] = {"type": "choice", "instructions": REACTION_QUESTION, "criteria": REACTION_CRITERIA}
    return jevmodel.ask_wire({"model": MODEL, "state": state_for(text, context), "questions": questions}, key, URL, LOCAL_TIMEOUT if local else TIMEOUT)


def decide(text: str, rules, key: str | None = None, ask=_ask_jev, context: dict | None = None) -> Decision:
    decision = _decide(text, rules, key, ask, context)
    if context and context.get("handling") == "explained" and (decision.explain or decision.ask) and DELEGATES.search(text):
        # The last answer was only an explanation and the person now says they want it done: that is act, whatever the scores say.
        tracing.event("intent_override", why="delegation after an explanation", was=decision.label)
        return replace(decision, explain=False, ask=False, label="act", hints=())   # and the form hint ("do not fill anything in") no longer applies
    return decision


def for_silent(hints: tuple) -> tuple:
    """The hints for a request whose answer is only shown (typed): the ones that talk about reading aloud say what is true here instead."""
    swap = {HINT_LONG: HINT_LONG_SILENT, HINT_SHORT: HINT_SHORT_SILENT}
    return tuple(swap.get(h, h) for h in hints)


def _decide(text: str, rules, key: str | None, ask, context: dict | None) -> Decision:
    """`rules(text) -> bool` is the fallback. `key` is the TypeSafe key, or None for rules only."""
    started = time.time()
    if key:
        try:
            answers = ask(text, key) if not context else ask(text, key, context)
            choice = answers["intent"]
            label, p_explain, p_act = choice["choice"], float(choice["probabilities"].get("explain", 0.0)), float(choice["probabilities"].get("act", 0.0))
            hints = tuple(HINTS[name] for name in HINTS if float(answers.get(name, {}).get("noul", 0.0)) >= HINT_AT_FOR.get(name, HINT_AT)
                          and (name != "about_screen" or label == "explain")
                          and not (name == "form_help" and label == "act" and p_act >= ACT_CLEAR))   # "submit the form for Ana..." is an instruction, not a coaching question   # a question about the screen gets pointed at; a task is just done
            chat = float(answers.get("chat", {}).get("noul", 0.0)) >= CHAT_AT and p_act < 0.3
            showing = float(answers.get("pointing", {}).get("noul", 0.0)) >= HINT_AT_FOR["pointing"]
            if "long_answer" in answers and not showing:   # a walk-through on the screen is pointed out loud, not written out on the card
                p_long = float(answers["long_answer"].get("noul", 0.0))
                hints = hints + ((HINT_LONG,) if p_long >= LONG_AT else (HINT_SHORT,) if p_long <= SHORT_AT else ())
            decision = Decision((label == "explain" and p_explain >= EXPLAIN_AT) or (showing and p_act < 0.6), label, round(p_explain, 3), "jev", round((time.time() - started) * 1000),
                                round(p_act, 3), p_explain >= ASK_AT and p_act >= ASK_AT and p_explain < EXPLAIN_AT and not showing, hints, chat=chat,
                                reaction=reaction_from(answers.get("reaction")), long_task=float(answers.get("long_task", {}).get("noul", 0.0)) >= LONG_TASK_AT)
            tracing.event("intent", source="jev", label=label, p_explain=decision.p_explain, p_act=decision.p_act, explain=decision.explain,
                          ask=decision.ask, hints=len(hints), chat=chat, ms=decision.ms)
            tracing.span("jev.intent", "CHAIN", text, {"label": label, "p_explain": decision.p_explain, "p_act": decision.p_act,
                                                      "explain_only": decision.explain, "ask": decision.ask, "hints": len(hints)}, started, decision.ms)
            return decision
        except Exception as problem:   # no network, a slow answer, a bad key, a changed API: the rules decide, the request goes on
            tracing.event("intent", source="rules", why=f"{type(problem).__name__}: {problem}"[:120])
    explain = bool(rules(text))
    return Decision(explain, "explain" if explain else "rules", None, "rules", round((time.time() - started) * 1000))
