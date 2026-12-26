"""The approval gate: before an action runs, decide whether it runs, is refused, or asks the person first (sensitive words, scripts,
Jev's risk score, commits, untrusted text, connectors, long plans, Esc and the budgets)."""

import io
import json
import re
import urllib.parse

from PIL import Image
from strands import Agent
from strands.hooks import BeforeToolCallEvent

from cornet import tracing
from cornet.agent import commit, exclusions, fastpath, risk, sensitive
from cornet.agent.choices import BUDGET_QUESTION, OPTION_CONTINUE, OPTION_STOP, OPTION_UNLIMITED
from cornet.agent.prompts import PRECOMMIT_SYSTEM
from cornet.agent.toolset.common import coords
from cornet.agent.verify import parse_verdict
from cornet.tools import ocr, screenstate, scripting


ACTIONS = {"code_task", "run_script", "run_python", "browser_open", "browser_switch", "browser_click", "browser_fill", "browser_select", "browser_check", "click", "click_label", "double_click", "drag", "open_url", "scroll_to", "choose_option", "set_value", "type_text", "press_key", "scroll", "open_app", "press_control", "type_into", "open_path", "choose_file"}
BUDGET_STOP = ("stopped: this message has used its allowance of steps. The person is being offered three choices on the screen (stop, carry on with a fresh allowance, "
               "or carry on with no limit). In one or two sentences say what is done and what is not, then stop: do not ask them anything.")
WEB_TOOLS = ("web_search", "read_page", "browser_open", "browser_switch", "browser_click", "browser_fill", "browser_select", "browser_check", "browser_snapshot", "browser_text",
             "browser_tabs", "open_url")
NEEDS_SCREEN = ACTIONS - {"code_task", "run_python"} - {n for n in ACTIONS if n.startswith("browser_")}   # what the lock guard refuses: input to the screen (Python and Cornet's own browser touch no key or click)
NOT_IN_A_RUN = ("add_memory", "hindsight_retain", "ask_user", "add_connector", "code_task", "run_script")


def workflow_refusal(policy: dict, name: str, args: dict, front: str | None, is_action: bool) -> str | None:
    """Why a workflow run may not make this call, or None. A run uses only what its tags name: those apps (open and front), those connectors, the web only with @web."""
    if name in NOT_IN_A_RUN:
        return {"ask_user": "Nobody can answer: the person is away. Decide yourself, or report what you could not do."}.get(name, f"Not allowed in an unattended workflow: {name}.")
    if name in NEEDS_SCREEN and callable(policy.get("screen_busy")) and policy["screen_busy"]():   # the person is using the Mac: a job never clicks or types over them
        return "Not done: the person is using the screen right now. Do not click or type: use Python, files, the web or connectors, or say that this step needs the screen."
    if policy.get("open"):   # a project: it may use what the person's own requests may, except what nobody present can answer (NOT_IN_A_RUN); what changes things still asks (approvals)
        return None
    if name in WEB_TOOLS and not policy.get("web"):
        return "Not allowed: this workflow was not given the web. Use only its apps and connectors, or report what you could not do."
    if name == "use_connector":
        wanted = str(args.get("name", "")).strip().lower()
        if wanted not in {c.lower() for c in policy.get("connector_names", [])} | {c.lower() for c in policy.get("connectors", [])}:
            return "Not allowed: this workflow was not given that connector."
    if is_action and name not in WEB_TOOLS and name != "run_python":   # Python works in its own folder: it needs no app
        apps = [a.lower() for a in policy.get("apps", [])]
        if not policy.get("screen"):
            return "Not allowed: no app is tagged for this workflow, so it cannot use the screen: use its connectors, or report what you could not do."
        if name == "open_app":
            if str(args.get("name", "")).strip().lower() not in apps:
                return f"Not allowed: this workflow may use only {', '.join(policy.get('apps', []))}."
        elif (front or "").lower() not in apps:
            return f"Not allowed: {front or 'the app in front'} is not one of this workflow's apps ({', '.join(policy.get('apps', []))}). Bring one of them to the front first."
    return None


def log_entry(name: str, args: dict) -> str:
    """One line of the action log, which the end check reads as what was done. Typed text is said to be cut and how long it really was: a judge once read the first 80
    characters of a typed message as the whole of it and failed a message that had been sent in full."""
    if name in ("type_text", "type_into") and isinstance(args.get("text"), str):
        text = args["text"]
        head = " ".join(text.split())[:70]
        return f"{name} {len(text)} characters" + (f" (first 70 shown): \"{head}\"" if len(text) > 70 else f": \"{head}\"") + (f" into {args['ref']}" if args.get("ref") else "")
    return f"{name} {json.dumps(args, ensure_ascii=False)[:90]}"


PLAN_STEPS = 5   # a plan up to this long needs no approval; a longer one is approved once (Settings can change it)
MAX_ACTIONS = 30  # ponytail: fixed cap on actions per turn; Esc and the final check still apply
YES = {"yes", "y", "yeah", "yep", "ok", "okay", "confirm", "sí", "vale", "claro"}
COMMIT_REFUSALS = 6   # ponytail: fixed; checks of a form before it is sent, per request


SEARCH_PARAMS = {"q", "query", "search", "s", "k", "keyword", "keywords", "term", "searchterm", "search_query", "_nkw", "text", "wd", "p"}
PLAIN_WORDS = re.compile(r"^(?!.*\d{8})(?!.*\S{24})[\w \-.'’]{1,80}$")   # a few words: no address, key, number or long code could pass


SHORT_CODE = re.compile(r"^(?!.*\d{8})[\w.\-]{0,10}$")   # _sop=15, LH_BIN=1, sort=price_asc, page=2


PLAIN_PATH = re.compile(r"^(/[A-Za-z0-9._~-]{1,30}){0,3}/?$")   # up to three short plain segments: /app, /products/lighter


def is_plain_site(url: str) -> bool:
    """A page of a site, named by a short plain path and nothing else: https://shop.example/, https://gemini.google.com/app, https://shop.example/products/lighter.
    No query, no fragment, no login, no port: leaving by it sends nothing but a short, ordinary web address."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    return (parts.scheme in ("http", "https") and not (parts.username or parts.password or parts.query or parts.fragment or parts.port)
            and len(parts.path) <= 60 and bool(PLAIN_PATH.match(parts.path)) and not re.search(r"\d{8}", parts.path)
            and 3 < len(host) <= 40 and all(re.fullmatch(r"[a-z0-9-]{1,20}", label) for label in host.lower().split(".")) and "." in host)


def is_plain_search(url: str) -> bool:
    """A web link whose only content is a search for a few plain words (https://shop.example/search?q=silver+watch). Leaving by such a link
    sends nothing a person would call data; any other parameter (d=, data=, an id, an email) still asks."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password or parts.fragment or len(parts.path) > 60:
        return False
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    words = [(k, v) for k, v in pairs if k.lower() in SEARCH_PARAMS]
    extra = [(k, v) for k, v in pairs if k.lower() not in SEARCH_PARAMS]   # sort order, price filters, a page number: short codes, never words
    return bool(words) and len(extra) <= 6 and all(PLAIN_WORDS.match(v) for _, v in words) and all(SHORT_CODE.match(k) and SHORT_CODE.match(v) for k, v in extra)


class GateMixin:
    """The BeforeToolCallEvent hooks of Cornet's agents (core.py registers them): _gate on the act agent, _stop_gate on the
    explain agent."""

    def after_untrusted_reason(self, name: str, args: dict) -> str | None:
        """Why this call must be asked about because untrusted text (a web page, a document) was read earlier in the request and may be
        steering Cornet: leaving by an address that no search returned (a way to send data out in the link), or writing to memory."""
        if not self.untrusted:
            return None
        if name in ("read_page", "open_url", "browser_open"):
            url = str(args.get("url", ""))
            if url and not url.lower().startswith(("http://", "https://")):
                return None   # a link into System Settings or an app on this Mac does not send anything anywhere
            if url and url.rstrip("/").lower() in self.request.lower():   # the person typed or said this address themselves
                return None
            if url and (is_plain_search(url) or is_plain_site(url)):
                return None   # a seller's own search page for the words being researched: the link carries nothing but a few plain words
            if url and url not in self.listed_urls and not any(url.rstrip("/") == u.rstrip("/") for u in self.listed_urls):
                return f"it would go to {url[:120]}, an address no search returned, after reading text that may be steering it"
        if name == "bring_file" and not str(args.get("source", "")).lower().startswith(("http://", "https://", "screen")):
            return "it would copy one of the person's own files into a working folder after reading text that may be steering it"
        if name in ("add_memory", "hindsight_retain"):
            return "it would save a note to memory after reading text that may be steering it"
        return None

    def _gate_connector(self, event: BeforeToolCallEvent, name: str) -> None:
        kind, owner, _ = self.connector_tools[name]
        if self.stopped():
            event.cancel_tool = "stopped: the user pressed Esc"
        elif kind != "read" and not self.skip_approvals():
            why = f"it would {'delete or overwrite' if kind == 'destructive' else 'change something'} in {owner}"
            answer = event.interrupt("confirm-action", reason={"action": name, "input": event.tool_use["input"], "why": why, "label": owner})
            if str(answer).strip().lower() not in YES:
                event.cancel_tool = "The user declined this action. Do not claim it happened."

    def _stop_gate(self, event: BeforeToolCallEvent) -> None:
        """For the explanation agent, which has no action gate: Esc and the call budget stop its tools, and after untrusted text it asks too."""
        if self.stopped():
            event.cancel_tool = "stopped: the user pressed Esc"
        elif self.over_budget():
            event.cancel_tool = "stopped: this message has used its allowance of steps. Answer with what you have."
        elif not self.skip_approvals() and (why := self.after_untrusted_reason(event.tool_use["name"], event.tool_use["input"])):
            answer = event.interrupt("confirm-untrusted", reason={"action": event.tool_use["name"], "input": event.tool_use["input"], "why": why, "label": ""})
            if str(answer).strip().lower() not in YES:
                event.cancel_tool = "The user declined this. Do not claim it happened."

    def _gate(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        if name == "plan":
            self._gate_plan(event)
            return
        if name == "show_page" and not self.page_wanted:   # measured in real sessions: "tell me about X" and "draft an email" ended in a built page
            event.cancel_tool = ("Not needed: the person asked to be told, not shown. Answer in words (a long answer goes on the card by itself). "
                                 "Build a page only when they ask for a diagram, animation, chart, 3D model, simulation or prototype.")
            return
        if not self.skip_approvals() and (why := self.after_untrusted_reason(name, event.tool_use["input"])):
            answer = event.interrupt("confirm-untrusted", reason={"action": name, "input": event.tool_use["input"], "why": why, "label": ""})
            if str(answer).strip().lower() not in YES:
                event.cancel_tool = "The user declined this. Do not claim it happened."
                return
        if name == "add_connector":   # always asked, in every mode: a connector is a standing channel into every later request, and the address came from the web
            args = event.tool_use["input"]
            host = re.sub(r"^https?://([^/]+).*$", r"\1", str(args.get("address", "")))
            answer = event.interrupt("confirm-action", reason={"action": name, "input": args, "why": f"it would add {args.get('name', 'a service')} as a connector, at {host}, and open your browser to sign in", "label": host})
            if str(answer).strip().lower() not in YES:
                event.cancel_tool = "The user declined this. Do not add it, and do not claim it was added."
            return
        if name in self.connector_tools:
            self._gate_connector(event, name)
            return
        if self.run_policy and (why := workflow_refusal(self.run_policy, name, event.tool_use["input"], self.front_app(), name in ACTIONS)):
            tracing.event("workflow_refused", name=name, why=why[:100])
            event.cancel_tool = why
            return
        if name not in ACTIONS:
            return
        if name in NEEDS_SCREEN and screenstate.screen_locked():   # a key or a click sent to a locked Mac can land in the login password field: nothing is done until it is unlocked
            event.cancel_tool = "Not done: the Mac's screen is locked, so nothing can be clicked or typed. Say so plainly; it can only be done once the person unlocks it."
            return
        self.acted_since_look = True
        self.acted_turn = True
        self.action_log = (self.action_log + [log_entry(name, event.tool_use["input"])])[-40:]
        self.calls += 1
        self.task_calls += 1
        if self.over_budget():
            tracing.event("budget_stop", calls=self.calls_used())
            self.budget_hit = True   # the next message carries on from here with a fresh allowance, or without a limit if they choose (core.py: carry_on)
            event.cancel_tool = BUDGET_STOP
            if not self.asked and not self.run_policy:   # an unattended run just ends at its limit: nobody is there to choose
                self.ask([OPTION_STOP, OPTION_CONTINUE, OPTION_UNLIMITED], BUDGET_QUESTION)   # tappable on the card and the phone; any other next message carries on too
            if self.runner is not None:
                self.runner.cancel(after_current_tools=True)
            return
        if self.stopped() or self.calls > MAX_ACTIONS:
            event.cancel_tool = "stopped: the user pressed Esc or too many actions"
            if self.runner is not None:   # end the turn: otherwise the model keeps asking for actions that are all refused
                self.runner.cancel(after_current_tools=True)
            return
        if self.explaining:
            event.cancel_tool = "The user asked a question. Explain the answer with say; do not act."
            return
        if self.alert_fn is not None and name != "open_app":
            found = self.alert_fn(self.touched, self.request)
            if found is not None:
                kind, for_agent, for_user = found
                if kind == "closed":
                    self.alerts_closed += 1
                    self.alert_notes.append(for_user)
                else:   # the user decides: no more of this request, the end message says what is in the way
                    self.alert_notes.append(for_user)
                    self.gave_up = True
                    if self.runner is not None:
                        self.runner.cancel(after_current_tools=True)
                event.cancel_tool = for_agent
                return
        if name not in ("open_app", "open_url") and self.user_moved_on():
            event.cancel_tool = ("The user switched to another app (now in front: %s) since your last step. Do nothing more. Tell the user "
                                 "briefly that you stopped because they moved to another app." % self.front_app())
            return
        args = event.tool_use["input"]
        try:
            if self._gate_commit(event, name, args):
                return
        except exclusions.AppShowing as hidden:   # the check of what a click commits needs a screenshot, and an excluded app is on screen
            event.cancel_tool = exclusions.REFUSE_LOOK.format(hidden.app)
            return
        described = (self.browser_names.get(str(args.get("ref", "")).lstrip("@"), "") if name.startswith("browser_")
                     else self.desk.describe(args["ref"]) if self.desk is not None and "ref" in args else "")
        skip = self.skip_approvals()
        why = None if skip else sensitive.reason(name, args, described)
        if name == "press_key" and sensitive.is_quit(args):
            # Cmd+Q quits whatever is in front now, which after an earlier step may not be the app the request is about: the request must
            # name it. When the request itself says to close or quit it, that is the user's own ask: no second question.
            front = self.front_app() or ""
            flat = lambda text: re.sub(r"[^a-z0-9]", "", fastpath.norm(text))
            if not front or flat(front) not in flat(self.request):
                event.cancel_tool = (f"Not done: Cmd+Q would quit {front or 'the app in front'}, which the request does not name. If the app the "
                                     "user asked to close is already gone, the task is done: say so. Otherwise bring that app to the front first.")
                return
            if sensitive.QUIT_ASKED.search(self.request):
                why = None
        if name == "run_script":
            verdict = scripting.classify(str(args.get("language", "")), str(args.get("code", "")), self.untrusted, fastpath.EXCLUDED)
            if verdict.level == "blocked":
                tracing.event("script_blocked", language=args.get("language"), why=verdict.why)
                event.cancel_tool = f"Not allowed: {verdict.why}. Use another way, or tell the user plainly what you cannot do."
                return
            why = None if skip else f"it would run a script to {args.get('purpose', 'do something')}: {verdict.why}" if verdict.level == "write" else None
            tracing.event("script", language=args.get("language"), level=verdict.level, code=str(args.get("code", ""))[:300])
        if not why and not skip and self.risk_judge is not None:   # the word lists found nothing: Jev scores the action itself
            why = risk.reason(self.risk_judge(self.request, name, args, described, done=self.action_log[-7:-1]), name, args)   # the screen goes along when it can be taken (loop/request.py)
        if why or self.confirm_required():   # a sensitive action always asks; every action asks in the strict setting
            answer = event.interrupt("confirm-action", reason={"action": name, "input": args, "why": why or "", "label": described})
            if str(answer).strip().lower() not in YES:
                event.cancel_tool = "The user declined this action. Do not claim it happened."
            return
        if not skip and not self.plan_ok and self.task_calls > self.plan_steps():   # a long task nobody approved: ask once, then carry on
            answer = event.interrupt("confirm-plan", reason={"action": "continue", "input": {"steps": self.plan_steps()}})
            if str(answer).strip().lower() not in YES:
                event.cancel_tool = "The user did not approve going on. Stop and say what is done and what is left."
                return
            self.plan_ok = True

    def user_moved_on(self) -> bool:
        """The app in front is no longer the one the last step left there, and no step of ours changed it: the user went elsewhere.
        Anything Cornet does next would land in an app the task has nothing to do with."""
        now = self.front_app()
        moved = bool(self.last_app and now and now != self.last_app)
        if moved:
            tracing.event("user_moved_on", was=self.last_app, now=now)
        return moved

    def _commit_target(self, name: str, args: dict) -> str | None:
        """What this action is about to commit, in words, or None when it commits nothing that cannot be taken back."""
        if name == "browser_click":
            label = self.browser_names.get(str(args.get("ref", "")).lstrip("@"), "")
            return label if commit.commits(label) else None
        if name == "press_control" and self.desk is not None:
            label = self.desk.describe(args.get("ref", ""))
            return label if commit.commits(label) else None
        if name in ("click", "double_click") and self.screen is not None and commit.commits(" ".join([self.request, *self.plan])):
            try:   # reading the screen for every click is dear: only when the request is about sending or buying something
                jpeg = self.screen()
                width, height = Image.open(io.BytesIO(jpeg)).size
                x, y = coords(args.get("x", 0), args.get("y", 0))
                fx, fy = (x / 1000, y / 1000) if self.profile.get("coord_space") == "norm1000" else (x / width, y / height)
                label = ocr.text_at(jpeg, fx, fy)
            except Exception:
                return None
            return f'"{label}"' if commit.commits(label) else None
        if name == "press_key" and str(args.get("key", "")).lower() in ("return", "enter") and not args.get("modifiers") and self.desk is not None:
            if commit.return_submits(self.front_app(), self.desk.where()):
                return "send the form (Return in a form field)"
        return None

    def _gate_commit(self, event, name: str, args: dict) -> bool:
        """Before something that cannot be taken back, check the request against what the form now holds. True if held back."""
        if self.commit_refusals >= COMMIT_REFUSALS or not self.request or self.desk is None:
            return False   # a check that keeps saying no six times is probably wrong: let the model decide, rather than lock the task
        what = self._commit_target(name, args)
        if not what:
            return False
        try:
            app = self.front_app()
            state = self.desk.snapshot(app, max_lines=120) if app else ""
            checker = Agent(model=self.model, system_prompt=PRECOMMIT_SYSTEM, callback_handler=None,
                            trace_attributes={"session.id": self.session_id, "cornet.role": "precommit"})
            reply = checker([{"text": f"Request: {self.request}\n\nAbout to: {what}\n\nControls now:\n{state}\n\n"
                                      "Actions taken (oldest first): " + "; ".join(self.action_log)}])
            self._add_spent(reply)
            answer = str(reply).strip()
        except Exception:
            return False   # the check failing must not block the task
        missing = parse_verdict(answer)
        tracing.event("precommit", about=what, answer=answer[-300:], held=missing is not None)
        if missing is None:
            return False
        self.commit_refusals += 1
        event.cancel_tool = (f"Not done yet: before you {what}, the request is not fully in place: {missing} Do that first, check the "
                             "values with read_app, then try again."
                             + (" If you cannot fill it in, do NOT send it: tell the user plainly what is missing." if self.commit_refusals >= 2 else ""))
        return True

    def _gate_plan(self, event: BeforeToolCallEvent) -> None:
        # Declaring a plan: one approval for a long one, none for a short one. Calling it again to report progress is free.
        steps = [str(s) for s in event.tool_use["input"].get("steps", [])]
        if steps == self.plan or self.plan_ok or len(steps) <= self.plan_steps() or self.skip_approvals():
            return
        answer = event.interrupt("confirm-plan", reason={"action": "plan", "input": {"steps": steps}})
        if str(answer).strip().lower() in YES:
            self.plan_ok = True
        else:
            event.cancel_tool = "The user declined this plan. Do not act; say that you stopped."
