"""Strands agent for Cornet: tools for speaking, pointing and acting, with a spoken confirmation before each action.

The Cornet class is one conversation: two Strands agents (act and explain) sharing one history, and turn(), one round of a
request. Its other parts are mixins in their own modules: usage.py (cost and budget), activity.py (trace hooks), observe.py (what
an action did to the screen), gate.py (approvals), verify.py (the end check), connector_tools.py (MCP connectors). The tools the
model is given are in toolset/, the prompts in prompts.py.
"""

import collections
import re
import time
from typing import Callable

import numpy as np
from strands import Agent
from strands.agent.conversation_manager import SlidingWindowConversationManager
from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent
from strands.tools.executors import SequentialToolExecutor
from strands.types.exceptions import MaxTokensReachedException

from cornet import tracing
from cornet.agent import fastpath, intent, local_model, toolset
from cornet.agent import hindsight_memory, recovery
from cornet.agent import memory as memory_module
from cornet.agent.activity import ActivityMixin
from cornet.agent.recap import Recap
from cornet.agent.connector_tools import ConnectorsMixin
from cornet.agent.gate import PLAN_STEPS, GateMixin
from cornet.agent.history import build_message, is_idle, strip_old_images
from cornet.agent.model import build_model, memory_writer, notes_writer
from cornet.agent.observe import ObserveMixin, thumbnail_of
from cornet.agent import choices, verbatim
from cornet.agent.steering import UserSteering
from cornet.agent.prompts import ACT_NOTE, CALL_PROMPTS, CHAT_SYSTEM, EXPLAIN_NOTE, STYLES, SYSTEM
from cornet.agent.request_rules import CONTENT_APPS, PAGE_HINT, WANTS_PAGE, is_explanation_request
from cornet.agent.usage import UsageMixin
from cornet.agent.verify import CLARIFY_AT, MAX_CHECKS, VERIFY_ROUNDS, VerifyMixin
from cornet.errors import is_transient, provider_refusal, Refused
from cornet.tools import connectors
from cornet.tools.desktop import Desktop

WORK_IDLE = 1800     # seconds of quiet after which a follow-up starts a new work folder
LIST_NUMBER = re.compile(r"(^|\s)\d{1,2}\.$")                      # "1." at the end of a stretch of text: a list number, not the end of a sentence
ABBREVIATION = re.compile(r"\b(e\.g|i\.e|etc|vs|Mr|Mrs|Ms|Dr|St|No)\.$", re.IGNORECASE)


def first_sentence(text: str) -> str:
    """The first sentence of a text, for reading aloud. A full stop after a list number ("1.") or an abbreviation ("e.g.") does not end it: the first
    "sentence" of "How to crop it:\n\n1. Click Markup..." was once "How to crop it: 1." and that is what was spoken and shown."""
    text = text.strip()
    for boundary in re.finditer(r"(?<=[.!?])\s+", text):
        before = text[:boundary.start()]
        if LIST_NUMBER.search(before) or ABBREVIATION.search(before):
            continue
        return before
    return text


MAX_SPOKEN = 320     # characters: past this a spoken answer goes to the card and only its first sentence is read out
SPOKEN_FIRST = 220
ATTEMPTS = 3  # ponytail: fixed; a turn that fails (e.g. malformed tool call) is retried from the same point


def installed_apps() -> list[str]:
    # The exact names open_app accepts: the apps in /Applications and /System/Applications (and their Utilities folders), the ones
    # in the user's Applications folder, and Finder, which macOS keeps elsewhere.
    return sorted(fastpath.app_names())


class Cornet(UsageMixin, ActivityMixin, ObserveMixin, GateMixin, VerifyMixin, ConnectorsMixin):
    """One conversation. The callbacks do the real work; this class only decides what to call."""

    def __init__(self, profile: dict, say: Callable[[str], None], point: Callable[[int, int], None],
                 act: Callable[[str, dict], None], confirm: Callable[[list], bool], stopped: Callable[[], bool],
                 card: Callable[[str], None] | None = None,   # puts a longer text on the card without speaking it (loop/output.py card_text)
                 react: Callable[[str], None] | None = None,   # puts an emoji reaction on the person's last message (loop/output.py react)
                 alert_fn: Callable[[set, str], tuple[str, str, str] | None] | None = None,   # an alert from an app the task has not touched (alerts.py): (kind, for the agent, for the user)
                 clarify: Callable[[str, list], None] | None = None,   # asks the user what to do, with answers to tap (stuck after CLARIFY_AT no's)
                 skip_approvals: Callable[[], bool] = lambda: False,   # True = Settings > Safety: no approvals at all (the user is not around)
                 risk_judge: Callable[..., tuple[float, str] | None] | None = None,   # Jev risk score for an action (risk.py)
                 confirm_required: Callable[[], bool] = lambda: False,   # True = ask before every action (the strict setting)
                 draw: Callable[[list], None] = lambda strokes: None, clear: Callable[[], None] = lambda: None,
                 arrange: Callable[[str, dict], str] = lambda action, data: "window placement is not available",
                 web_enabled: Callable[[], bool] = lambda: False, screen: Callable[[], bytes] | None = None,
                 desk: Desktop | None = None, point_screen: Callable[[float, float, str], None] = lambda x, y, label: None,
                 locate: Callable[[str], tuple[float, float, str] | None] = lambda text: None,
                 memory=None, hindsight: list | None = None, front_app: Callable[[], str | None] = lambda: None, reasoning: Callable[[str], None] = lambda text: None, activity: Callable[[str], None] = lambda line: None, jev_judge: Callable[[str, bytes, str, str], dict | None] | None = None, probe: Callable[[], np.ndarray | None] | None = None, plan_steps: Callable[[], int] = lambda: PLAN_STEPS,
                 progress: Callable[[list, int], None] = lambda steps, done: None,
                 browser: Callable[[str, dict], str] | None = None,
                 page: Callable[[str, str], str] | None = None,
                 result: Callable[[dict], str] | None = None,
                 image: Callable[..., str] | None = None, files: Callable[..., str] | None = None,
                 python: Callable[..., str] | None = None, bring: Callable[..., str] | None = None):
        self.profile = profile
        self.steer_inbox: collections.deque = collections.deque()   # (text, taken) the person typed while this agent worked; agent/steering.py hands them over
        self.image_fn, self.files_fn = image, files   # make a picture with Google's Gemini image model, show files on the card (loop/workshop.py); None where there is none
        self.python_fn, self.bring_fn = python, bring   # run sandboxed Python, copy a file or picture into the request's folder (loop/workshop.py)
        self.run_policy: dict | None = None  # set while an unattended workflow runs (workflows/runner.py): what it may use, and how approvals go
        self.verbatim = None                # the exact text the person dictated in this request, if any
        self.unlimited = False              # this message has no limit on steps (the person chose it after a stop)
        self.budget_hit = False             # the last message ended at its step limit (gate.py): the next one carries on from there
        self.memory_on = memory is not None          # the long-term memory is on: what the person says is kept after each request (agent/memory.py)
        self.memory_writer = memory_writer(profile)
        self.recap = Recap(notes_writer(profile))   # running notes and what was done lately, put in front of the model (agent/recap.py)
        self.work_dir, self.work_at = None, 0.0   # this request's folder for pictures and files (tools/workshop.py), made when first needed
        self.result_fn = result            # sends a structured answer to the phone (remote/ui_spec.py); None where there is no phone
        self.page_fn = page                # shows a page in Cornet's sandboxed window (artifact.py); None where there is none
        self.browser_fn = browser          # runs a browser operation in the user's own browser (browser.py); None where there is none
        self.browser_names: dict[str, str] = {}   # reference -> what it is, from the last page snapshot, for confirmations
        self.say_fn, self.point_fn, self.act_fn = say, point, act
        self.desk, self.point_screen, self.locate_fn = desk, point_screen, locate   # the accessibility tools; without a desk they say they are unavailable
        self.draw_fn, self.clear_fn, self.arrange_fn = draw, clear, arrange
        self.web_enabled = web_enabled
        self.screen = screen  # fresh JPEG of the screen, used to check the request after an action
        self.acted_turn = False  # set by any action during this turn
        self.acted_since_look = False  # set by an action, cleared by look: an unchecked action gets a nudge
        apps = ", ".join(installed_apps())
        self.base_prompt = SYSTEM + (memory_module.PROMPT if memory else "") + (hindsight_memory.PROMPT if hindsight else "") + f"\nApps installed on this Mac (use these exact names with open_app): {apps}"
        self.call_language: str | None = None
        self.style = "spoken"   # the safe default: short and plain, as if heard
        prompt = self.prompt()
        self.confirm_fn, self.stopped, self.confirm_required = confirm, stopped, confirm_required
        self.skip_approvals, self.risk_judge = skip_approvals, risk_judge
        self.clarify_fn, self.no_count = clarify, 0
        self.alert_fn, self.touched, self.alert_notes, self.alerts_closed = alert_fn, set(), [], 0
        self.card_fn, self.spoken_chars, self.first_read = card, 0, False
        self.react_fn = react
        self.told: list[str] = []   # what say was given this request: a final message that only repeats it needs no card
        self.goal, self.asked = "", False
        self.plan_steps, self.progress_fn, self.reasoning_fn, self.activity_fn, self.jev_judge = plan_steps, progress, reasoning, activity, jev_judge
        self.front_app, self.last_app = front_app, None   # the app in front after the last step: if it changes by itself, the user moved on
        self.probe = probe or (thumbnail_of(screen) if screen else None)   # a small grey picture of the screen, to see what an action changed
        self.plan: list[str] = []   # the steps the agent declared for this turn
        self.misses: set = set()   # actions that changed nothing since the screen last changed: none is repeated
        self.stalled = 0           # actions in a row that changed nothing
        self.refused_in_row = 0    # repeats refused one after another
        self.untrusted = False     # text from the web or a document was read in this request: it may be steering Cornet
        self.listed_urls: set[str] = set()   # links a web search returned in this request
        self.failed: dict[tuple, int] = {}   # actions that did nothing for this request, and how often: told to the model each round
        self.checks = 0            # end-of-task checks made for this request
        self.spent = {"in": 0, "out": 0, "calls": 0}   # tokens this request has used so far (the agent's own calls and the checks')
        self.reported = {"in": 0, "out": 0, "calls": 0}   # how much of that the trace has already been told
        self.last_missing = ""      # what the last check said was missing
        self.context = ""          # where the keyboard was at the last action (front window and focused field)
        self.unfocused_typing = ""   # text already refused once because no field had focus
        self.quiet_focus = ""       # where the keyboard was after a click that changed nothing: a click that does not move focus is not the field meant
        self.task_calls = 0         # actions so far for this request, over all its rounds
        self.opened_ok = 0
        self.last_opened = ""
        self.before_shot: bytes | None = None
        self.dead_ends: list[str] = []
        self.since_dead_end = 0
        self.pokes = self.poke_calls = 0
        self.poke_enabled = True   # off only in evals, to see what the nudge adds
        self.typed_log: list[str] = []    # the full text of the last things typed this request, for the end check (verify.plain_actions)
        self.work_log: list[str] = []     # searches, pages read, pictures and files made this request: not screen actions, but evidence for the end check
        self.action_log: list[str] = []   # what was done for this request, in short, for the end check
        self.request = ""                  # the request being worked on, for the check before a commit
        self.commit_refusals = 0           # times a commit was held back for this request
        self.plan_ok = False        # the user approved a long plan (or said to keep going) this turn
        self.looked = False
        self.pointed = 0   # pointers shown for this request (point, point_at, point_label)
        self.gave_up = False
        self.spoke = False
        self.held: list[tuple[str, str]] = []   # said after acting, kept back until the screen has been checked
        self.calls = 0
        self.last = 0.0
        self.last_check, self._check_now = None, None   # the screen the last end check said no to, and the screen being checked
        self.runner = None  # the agent running the current turn: look ends its loop so it cannot answer blind
        self.hub = connectors.Hub()
        self.connector_tools: dict[str, tuple[str, str]] = {}   # a loaded connector tool's name -> (what it does to things: read/write/destructive, the connector's name, its id)
        self.connector_list: list = []
        model = self.model = build_model(profile)
        safe, actions = self._tools()
        self.agent = Agent(
            model=model,
            tools=safe + actions + list(hindsight or []),
            system_prompt=prompt,
            conversation_manager=SlidingWindowConversationManager(window_size=40),
            callback_handler=self._events,
            memory_manager=memory,
            tool_executor=SequentialToolExecutor(),   # the model's tool calls run in the order it wrote them: say, point and act used to run at once
            plugins=[UserSteering(self)],   # a message the person types while it works reaches it at its next step (agent/steering.py)
        )
        self.agent.hooks.add_callback(BeforeToolCallEvent, self._gate)
        # Explanations get an agent with no action tools at all, sharing the same history.
        explain_id = profile.get("explain_model_id") or ""
        explain_model = build_model({**profile, "model_id": explain_id}) if explain_id and explain_id != profile.get("model_id") else model   # an explanation may use another model
        self.explainer = Agent(model=explain_model, tools=safe + hindsight_memory.recall_only(list(hindsight or [])), system_prompt=prompt, messages=self.agent.messages,
                               callback_handler=self._events, memory_manager=memory, tool_executor=SequentialToolExecutor())
        self.set_session()
        self.explainer.hooks.add_callback(BeforeToolCallEvent, self._stop_gate)
        self._apply()   # each agent gets the note for its kind of request
        for agent in (self.agent, self.explainer):   # a developer trace (tracing.py) sees every call of both
            agent.hooks.add_callback(BeforeToolCallEvent, self._trace_call)
            agent.hooks.add_callback(AfterToolCallEvent, self._trace_result)

    def restore(self, turns: list) -> None:
        """Carry on an earlier conversation: its words become the history again (the screenshots are gone, the text is what counts)."""
        self.agent.messages.clear()
        for role, text in turns:
            if role not in ("user", "assistant") or not str(text).strip():
                continue
            if self.agent.messages and self.agent.messages[-1]["role"] == role:   # the model needs the roles to alternate
                self.agent.messages[-1]["content"].append({"text": text})
            else:
                self.agent.messages.append({"role": role, "content": [{"text": text}]})
        while self.agent.messages and self.agent.messages[0]["role"] != "user":
            self.agent.messages.pop(0)
        self.last = time.time()

    def set_session(self, session_id: str | None = None) -> None:
        """The session this conversation is in the trace viewer (Phoenix groups traces by the span attribute session.id). Called with the
        card's conversation id, so reopening a conversation from the menu continues its session; with None it starts a new one."""
        import uuid
        self.session_id = session_id or uuid.uuid4().hex
        for agent, role in ((self.agent, "agent"), (self.explainer, "explainer")):
            agent.trace_attributes["session.id"] = self.session_id
            agent.trace_attributes["cornet.role"] = role
        tracing.session = self.session_id

    def _after_failed_attempt(self, message: list, done: int, image, overview, text: str) -> list:
        """The message for the next attempt. The failed one is rolled back, so the model would not know it had already acted: it would send the same
        click or type the same words again. When actions did go out, the retry says so and carries a fresh screenshot of what they did."""
        if done <= 0:
            return message
        did = "; ".join(self.action_log[-done:])
        tracing.event("retry_after_actions", actions=done)
        try:
            image = self.screen() if self.screen is not None else image
        except Exception:
            pass   # the old picture is better than none
        note = ("\n(An error interrupted the previous attempt after these actions had already been carried out: " + did[:600] + ". They are done and "
                "not undone: do not repeat them. The picture shows the screen now; look at it and carry on from there.)")
        return build_message(image, overview, text + note)

    def new_session(self) -> None:
        # Forget the conversation so far (the explainer shares the same message list).
        self.work_dir = None
        self.recap.clear()
        self.budget_hit = False
        self.set_session()
        self.agent.messages.clear()
        self.acted_since_look = False
        self.set_call(None)

    def prompt(self) -> str:
        # The base prompt, plus how to write for where the answer goes, plus the call's own rules while one is open.
        call = f"\n{CALL_PROMPTS[self.call_language]}" if self.call_language else ""
        return f"{self.base_prompt}\n{STYLES[self.style]}{call}"

    def _apply(self) -> None:
        prompt = self.prompt()
        self.agent.system_prompt = prompt + ACT_NOTE
        self.explainer.system_prompt = prompt + EXPLAIN_NOTE

    def set_style(self, style: str) -> None:
        # "spoken" for an answer that is heard (the Mac's voice, a call); "text" for one that is only shown.
        if style != self.style:
            self.style = style
            self._apply()

    def set_call(self, language: str | None) -> None:
        # A call adds its instructions to the system prompt; None goes back to the normal prompt.
        if language != self.call_language:
            self.call_language = language
            self._apply()

    def work(self):
        """The work folder of this conversation (made on first use): a follow-up such as "continue" finds the pictures and files the earlier message made, until
        the conversation is quiet for half an hour or starts again."""
        if getattr(self, "work_fixed", None) is not None:   # a project keeps one folder for all its steps
            return self.work_fixed
        if self.work_dir is None or time.time() - self.work_at > WORK_IDLE:
            from cornet.tools import workshop   # imported here: the folder is made only by a request that needs one
            self.work_dir = workshop.new_folder()
        self.work_at = time.time()
        return self.work_dir

    def steer(self, text: str, taken=lambda: None) -> None:
        """A message from the person for the running request; `taken` is called when the agent has been handed it."""
        self.steer_inbox.append((text, taken))

    def take_steer(self) -> str | None:
        """The oldest waiting message, now handed to the agent (None when there is none)."""
        try:
            text, taken = self.steer_inbox.popleft()
        except IndexError:
            return None
        taken()
        return text

    def _tools(self) -> tuple[list, list]:
        return toolset.build(self)   # the tools as the model sees them: agent/toolset/

    def _tell(self, text: str, language: str = "") -> None:
        """Say something to the user: now, or held until the screen has been checked once the task has acted ("done" is only true
        when the screen shows it). Used by say and by the pointing tools' `say` argument."""
        self.spoke = True
        self.told.append(text)
        text = self._spoken(text)
        if not text:
            return   # it all went to the card
        if self.task_calls > 0 and self.screen is not None and not self.explaining:
            self.held.append((text, language))
        else:
            self.say_fn(text, language)

    def ask(self, answers: list[str], question: str) -> None:
        """The model asks the person a question with answers to tap (cards on the Mac, buttons on the phone); the turn ends here."""
        self.asked = True
        self.spoke = True
        if self.clarify_fn is not None:
            self.clarify_fn(question, answers)
        else:
            self.say_fn(question, "")
        if self.runner is not None:
            self.runner.cancel(after_current_tools=True)

    def _spoken(self, text: str) -> str:
        """What is read aloud, decided here and not by the model. Each request has a small spoken budget (MAX_SPOKEN characters). Text that
        fits is spoken as it is. Text that does not (one long draft, or many sentences that add up) goes to the card in full, and aloud
        goes only its first sentence (once per request): nobody wants a draft read to them."""
        if self.card_fn is None:
            return text
        if self.spoken_chars + len(text) <= MAX_SPOKEN:
            self.spoken_chars += len(text)
            return text
        self.card_fn(text)
        if self.first_read:   # one first sentence per request: the hint promises it, and an opening sentence ("I'll check...") must not use it up
            return ""
        first = first_sentence(text)[:SPOKEN_FIRST]
        self.first_read = True
        self.spoken_chars += len(first)
        return first

    def _leftover(self, final: str) -> str:
        """The part of the model's final message that the person never got: after a short `say` ("here is the draft") the draft itself often
        stays in the final message, which nothing shows. Substantial text that mostly repeats nothing already told is returned for the card."""
        words = final.split()
        if len(final) < 120 or self.card_fn is None:
            return ""
        told = {w.lower() for w in " ".join(self.told).split()}
        fresh = [w for w in words if w.lower() not in told]
        return final if len(fresh) > 0.4 * len(words) else ""

    def _should_poke(self, final_text: str) -> bool:
        """The answer admits that part of the request is still open, after something was tried and did not work: time to think of another way."""
        if not self.poke_enabled or self.pokes >= recovery.MAX_POKES or self.stopped() or self.asked or self.gave_up or self.over_budget():
            return False
        if self.pokes and self.calls <= self.poke_calls:   # the last poke led nowhere: another would not either
            return False
        if self.dead_ends and self.since_dead_end:
            return False   # something worked after the last failure: another route was already taken
        if self.dead_ends:
            return True    # the last thing that happened was a failure, and the model is finishing anyway: no words needed to know the goal is open
        # Nothing flagged as failed: the answer's own words (the weaker signal: any language, any phrasing) after some work was done
        return bool(self.task_calls) and recovery.admits_a_gap(" ".join([*self.told[-2:], final_text]))

    def _alert_before_check(self) -> bool:
        """An alert of any app over the work when the request is about to be judged (a company sign-in, an update prompt: they come up at any time, whatever the task). The same
        handling as before an action (loop/approvals.py alert_check): closed or allowed, or the person is asked. True when it needs them: there is nothing to judge until they answer."""
        if self.alert_fn is None or self.stopped():
            return False
        found = self.alert_fn(self.touched, self.request)
        if found is None:
            return False
        kind, _for_agent, for_user = found
        self.alert_notes.append(for_user)
        if kind == "closed":
            self.alerts_closed += 1
            return False
        self.gave_up = True
        return True

    def _poke(self, runner) -> None:
        """One more round: the model is asked for a reasonable alternative to what failed. What it already said is kept unless it says something new."""
        self.pokes += 1
        self.poke_calls = self.calls
        said_before, held_before = len(self.told), list(self.held)
        tracing.event("poke", n=self.pokes, failed=self.dead_ends[-2:], claim=(self.told[-1] if self.told else "")[:140])
        self.held = [h for h in self.held if not recovery.admits_a_gap(h[0])]   # the admission is not repeated if the model finds a way
        try:
            self._resolve(runner([{"text": recovery.nudge(self.dead_ends)}]))
        except Exception:
            pass   # the answer was already given: a failed extra round must not undo it
        if len(self.told) == said_before:   # nothing new was said: the person still hears the first account
            self.held = held_before

    def chat(self, text: str) -> str:
        """A greeting, thanks or small talk: answered in words, from the words alone. No screenshot, no tools, one model call; the exchange
        joins the conversation so a later request knows it happened. What it said."""
        remembered = memory_module.known() if self.memory_on else ""   # without it a question about what Cornet remembers is answered from nothing
        writer = Agent(model=self.model, system_prompt=CHAT_SYSTEM + (" Your answer is spoken aloud." if self.style == "spoken" else "")
                       + (f"\nWhat you remember about this person from earlier conversations (saved notes, data: use them when they answer the question): {remembered}" if remembered else ""),
                       callback_handler=None, trace_attributes={"session.id": self.session_id, "cornet.role": "chat"})
        reply = writer([{"text": text}])
        self._add_spent(reply)
        said = str(reply).strip()
        tracing.event("chat", text=text, reply=said[:200])
        if said:
            self.say_fn(said, "")
            self.note_exchange(text, said)
        return said

    def note_exchange(self, said_by_user: str, said_by_cornet: str) -> None:
        """A question Cornet asked in place of running the agent, kept in the history so the answer has its context."""
        self.agent.messages.append({"role": "user", "content": [{"text": said_by_user}]})
        self.agent.messages.append({"role": "assistant", "content": [{"text": said_by_cornet}]})
        self.last = time.time()

    def _recover(self) -> None:
        """An approval that was never answered (its card failed, say) leaves Strands waiting for it, and every later request
        fails. Forget the half-finished exchange, so the next request starts clean."""
        stuck = False
        for agent in (self.agent, self.explainer):
            if agent._interrupt_state.activated:
                agent._interrupt_state.deactivate()
                stuck = True
        if stuck:
            self.agent.messages.clear()   # a tool call without its result would be refused by the model
            tracing.event("interrupt_state_cleared")

    def turn(self, image: bytes | None, text: str, task: str | None = None, first: bool = True, explain: bool | None = None, final: bool = False,
             overview: bytes | None = None) -> bool:
        """Run one user turn. Returns True if the agent asked to look at the screen again.
        task is the user's request as they made it, so follow-up rounds are still checked against it."""
        now = time.time()
        if is_idle(self.last, now):
            self.agent.messages.clear()
            self.set_session()   # a conversation that went quiet starts a new session
        strip_old_images(self.agent.messages)
        self.request = task or text
        self.calls = 0
        self.acted_turn = False
        if first:   # a new request; a follow-up round of the same one keeps its plan and approval
            self.before_shot = image   # the screen before the first action: the end check needs it to see that something went away
            self.dead_ends, self.since_dead_end, self.pokes, self.poke_calls = [], 0, 0, 0   # failed routes this request, what worked since, and how many pokes
            self.plan, self.plan_ok, self.task_calls, self.misses, self.stalled = [], False, 0, set(), 0
            self.action_log, self.commit_refusals, self.work_log, self.typed_log = [], 0, [], []
            self.opened_ok = 0   # apps opened this request that the code saw come to the front
            self.failed, self.checks, self.last_missing = {}, 0, ""
            self.untrusted = False
            self.unlimited = False
            self.verbatim = verbatim.payload(task or text)   # words the person dictated inside the request: typed as they are (agent/verbatim.py)
            if self.verbatim:
                text += verbatim.NOTE.format(self.verbatim)
            if self.budget_hit:   # the last message stopped at its step limit: this one carries on from there, with an allowance of its own, or none if they chose that
                note, self.unlimited = choices.carry_on(task or text)
                text += note
                self.budget_hit = False
            self.no_count = 0
            self.alert_notes, self.alerts_closed, self.spoken_chars, self.first_read = [], 0, 0, False   # a new request: a fresh spoken budget
            self.goal = ""   # the model's own one-sentence reading of a vague request (set_goal)
            self.touched = {str(self.front_app() or '').lower()} - {''}   # the apps this request works in: an alert from any other one is in the way
            self.last_app = None   # the app in front when this request begins is the starting point: Cornet itself may have switched apps since the last one (the fast path opens apps without the agent)
            self.last_check = None
            self.listed_urls = set()
            self.spent = {"in": 0, "out": 0, "calls": 0}
            self.reported = dict(self.spent)
            self.base = self._model_tokens()
            self.cache_seen = self._cache_tokens()
            self.pointed = 0   # per request, not per round: an earlier round may have pointed already
        self.looked = False
        self.gave_up = False
        self.asked = False
        self.spoke = False
        self.told = []
        self.held = []
        self.page_wanted = bool(WANTS_PAGE.search(task or text)) or PAGE_HINT in text   # a page only when the person asked to see something, not to be told
        self.explaining = explain if explain is not None else is_explanation_request(task or text)   # `explain` is intent.py's decision; the rules read the request itself (`text` also carries the image note and the controls list)
        runner = self.explainer if self.explaining else self.agent
        self._recover()
        self.runner = runner
        text += self.refresh_connectors(task or text)
        message = build_message(image, overview, text)
        if first:
            tracing.start(task or text)
        if image:
            tracing.image(image, "seen")
        if (self.front_app() or "") in CONTENT_APPS and not self.untrusted:   # a screenshot of a page, a mail or a chat shows text somebody else wrote
            self.untrusted = True
            tracing.event("untrusted_screen", app=self.front_app())
        tracing.event("turn", text=text, explaining=self.explaining)
        for attempt in range(ATTEMPTS):
            start = len(self.agent.messages)
            calls_before = self.task_calls   # actions are logged before they run (_gate): what a failed attempt got through is known afterwards
            try:
                result = runner(message)
                break
            except MaxTokensReachedException:   # the reply was cut off: ask for a shorter one, never show the library's error
                tracing.event("max_tokens")
                try:
                    result = runner([{"text": "Your reply was cut off. Reply now in at most three short sentences."}])
                except MaxTokensReachedException:
                    self.say_fn("That was too long for me to answer in one go. Ask me about a smaller part of it.", "")
                    self.last = time.time()
                    return self.looked
                break
            except Exception as error:
                if len(self.agent.messages) >= start:  # trimming since the snapshot can invalidate start
                    del self.agent.messages[start:]  # roll back the failed attempt, then retry
                provider = self.profile.get("provider")
                engine = local_model.engine_name(self.profile.get("model_id", "")) if provider == "local" else ""   # the app serving a model on this Mac
                refused = provider_refusal(error, provider, engine)
                if refused is not None:   # a key the service does not accept, or its limit: trying again cannot help (or only time can)
                    raise Refused(refused) from error
                if attempt == ATTEMPTS - 1:
                    raise
                if is_transient(error):
                    time.sleep(2 * (attempt + 1))   # the service is struggling: give it a moment, not three instant retries
                message = self._after_failed_attempt(message, self.task_calls - calls_before, image, overview, text)
        while result.stop_reason == "interrupt":
            approved = self.confirm_fn([i.reason for i in result.interrupts])
            responses = [
                {"interruptResponse": {"interruptId": i.id, "response": "yes" if approved else "no"}}
                for i in result.interrupts
            ]
            result = runner(responses)   # back to the agent that asked (the explanation agent can ask too)
        tracing.event("model_final", text=str(result), stop=str(result.stop_reason))
        if self.pointed == 0 and self.explaining and (intent.HINTS["about_screen"] in text or intent.HINTS["pointing"] in text) and not self.stopped():
            # A question about what is on the screen was answered without pointing at anything: one more round, only for the pointer.
            tracing.event("pointing_required")
            try:
                runner([{"text": "You answered without pointing at anything. Point at the one or two things on the screen your answer is about, with point_label or point_at "
                                 "(or point if it has no name). Say nothing new."}])
            except Exception:
                pass   # the answer was already given: a failed extra round must not undo it
        if not self.spoke and str(result).strip():  # the model answered in text only: speak it instead
            spoken = self._spoken(str(result).strip())
            if spoken:
                self.say_fn(spoken, "")
        elif self.spoke and (leftover := self._leftover(str(result).strip())):
            tracing.event("final_text_to_card", chars=len(leftover))
            self.card_fn(leftover)
        if self.acted_since_look and not self.stopped():
            # The agent acted but never looked at the result: ask it to check before it reports anything.
            self._resolve(self.agent([{"text": "You acted but did not check the screen. Call look now, then say "
                                               "only what the screen shows."}]))
        if self._should_poke(str(result)):
            self._poke(runner)
        deferred = self.defer_check(final)
        if (self.acted_turn or self.held) and self.screen and not self.stopped() and not self.asked and not deferred and not (self.task_calls and self.task_calls == self.opened_ok):   # a request that was only "open it", and the code saw it open, needs no screen check
            # Last check: the screen must show the request finished, not just the steps taken.
            missing, previous = None, None
            blocked = self._alert_before_check()   # a sign-in or update prompt that has come up since the last step is dealt with first, whatever the task was
            for _ in range(0 if blocked else VERIFY_ROUNDS):
                if self.user_moved_on():   # the screen is no longer the task's: judging it, or acting on it, would be wrong
                    missing = None
                    break
                missing = self._checked(self.goal or task or text)
                if missing is None or self.checks > MAX_CHECKS or self.over_budget():
                    break
                if self.no_count >= CLARIFY_AT or (missing == previous and self.stalled > 0):   # the same no twice and the last try changed nothing on the screen: another will not either (a build that is moving the screen but not yet done goes on)
                    break
                previous = missing
                self._resolve(self.agent([{"text": f"The request is not finished: {missing} Keep going with the tools. "
                                                   "Do not tell the user it is done until the screen shows it."}]))
                missing = None   # judged again below, on the screen after this last attempt
            else:
                missing = None if self.user_moved_on() else self._checked(self.goal or task or text)
            if missing is not None and not self.stopped():
                # Out of attempts and the screen still says no: whatever the model claimed along the way, the user hears the truth.
                tracing.event("not_finished", missing=missing)
                self.held = []   # what the model claimed along the way is not true: only the missing part is said
                self.gave_up = True   # no further round for this request: the loop of rounds, checks and retries ends here
                if self.no_count >= CLARIFY_AT and self.clarify_fn is not None:
                    self._ask_for_help(task or text, missing)   # stuck: the user decides, with a few answers to tap
                else:
                    self.say_fn(self._for_user(missing), "")
        for note in self.alert_notes:   # what was in the way, and what was done about it (an empty one: the person was already asked on the card)
            if note:
                self.say_fn(note, "")
        self.alert_notes = []
        self._report_usage()
        for sentence, language in ([] if deferred else list(dict.fromkeys(self.held))[-2:]):   # said once; two at most; none while the check waits for the next round
            self.say_fn(sentence, language)
        self.held = []
        self.last = time.time()
        return self.looked and not self.gave_up

