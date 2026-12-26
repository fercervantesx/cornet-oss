"""One request, from its words to the answer: intent, the fast path, the agent's rounds."""

import functools
import re
import threading
import time
from collections.abc import Callable

from AppKit import NSWorkspace

from cornet import launch, tracing
from cornet.agent import exclusions, ledger, fastpath, hindsight_memory, intent, jev_check, memory, orchestrate, request_rules, risk, skills
from cornet.agent.core import Cornet
from cornet.agent.request_rules import is_explanation_request, WANTS_CONNECTOR
from cornet.errors import UserError
from cornet.loop.capture import capture, capture_region, controls_note, encode, front_app_name, image_note, max_edge, region_note, widened
from cornet.loop.providers import ask_consent, has_consent, profile_for
from cornet.loop.state import DESK

from cornet.tools import browser_agent, cua_input, pointer_trail, spatial, web
from cornet.tools import ownfiles


LANGUAGE_NAMES = {"en": "English", "es": "Spanish"}
MAX_ROUNDS = 4  # ponytail: fixed; how many times the screen is re-captured within one request
FOLLOW_UP = "The screen has changed. Continue the request if it is not finished."
OPENED = {"en": "Opened {}.", "es": "Abrí {}."}
CLOSED = {"en": "Closed {}.", "es": "Cerré {}."}
STILL_OPEN = {"en": "I asked {} to quit, but it is still open: it may be waiting for you to answer a question first.",
              "es": "Le pedí a {} que se cierre, pero sigue abierta: quizá espera que respondas algo antes."}
CLARIFY = {"en": "Do you want me to do it for you, or show you how?", "es": "¿Quieres que lo haga por ti, o prefieres que te muestre cómo?"}
REPLY_ONLY = re.compile(r"^\W*(?:(?:ok(?:ay)?|yes|yeah|yep|sure|please|just|go ahead|do it|do that|do so|act|act on it|actually|explain|explain it|show me|"
                        r"s[ií]|claro|vale|hazlo|h[aá]zlo|adelante|dale|expl[ií]calo|solo|por favor)\b[\s,.!]*)+$", re.IGNORECASE)


def job_plan(question: str, **_ignored) -> orchestrate.Plan:
    """A step of an unattended job is a task to carry out: no intent decision, no fast path, no question back."""
    return orchestrate.Plan("agent", explain=False)


def foreground(run):
    """Counts the person's own requests running, so a job knows when the screen is theirs. A job's own process() is not one."""
    @functools.wraps(run)
    def counted(self, *args, **kwargs):
        if getattr(self, "parent", None) is not None:
            return run(self, *args, **kwargs)
        self.foreground_requests += 1
        try:
            return run(self, *args, **kwargs)
        finally:
            self.foreground_requests -= 1
    return counted


def task_with_reply(reply: str, previous: str, answered_question: bool) -> str:
    """What a follow-up is checked against. "Do it" says nothing about the task: it is the earlier request, and so is the answer to a
    question Cornet just asked. Anything with content of its own is a request on its own."""
    if previous and (answered_question or REPLY_ONLY.match(reply)):
        return f"{previous} ({reply.strip()})"
    return reply


class RequestMixin:
    """One request for VoiceLoop (voice_loop.py): process() and the fast path that answers simple commands without the agent."""

    def recent_turn(self) -> dict | None:
        """The request before this one and how it was handled, if it was a few minutes ago (a follow-up such as "no, do it for me" needs it)."""
        last = self.state.get("last_turn")
        return last if last and time.time() - last["at"] < 600 else None

    @foreground
    def process(self, question: str, capture_fn: Callable, settings: dict, screenshot: bool = True, mode: str | None = None) -> None:
        # One user request through the agent; capture_fn hands over a fresh screenshot for every round.
        config = self.profile or profile_for(settings)
        if not config["provider"]:   # the first-run guide's choice was put off
            raise UserError("Choose how Cornet thinks in Settings > Model.")
        if not has_consent(settings, config["provider"], config.get("base_url", "")):
            if self.state["remote_on"]:   # nobody may be at the Mac to answer a dialog: say what to do instead of waiting
                raise UserError("Allow Cornet to send screenshots to your chosen model once, on the Mac "
                                 "(make a request there), then try again from the phone.")
            if not self.run_on_main(ask_consent, config["provider"]):
                raise UserError("Cornet needs your OK to send screenshots to the model you chose (Settings > Model), "
                               "or use a local model to keep everything on this Mac.")
            settings["consented"] = [*settings.get("consented", []), config["provider"]]
        self.state["profile"] = config
        cua_input.enable(launch.DEV_PROVIDERS and settings.get("cua_background", False))   # developer experiment: clicks delivered by the Cua Driver SDK
        exclusions.apply(settings.get("excluded_apps"))   # the app lists the models see leave the excluded apps out
        tracing.configure(settings.get("trace", ""))   # a developer trace of what the model sees and does (tracing.py)
        web.browser_reader = browser_agent.read_text if (launch.DEV_PROVIDERS and settings.get("browser_agent") and browser_agent.find_binary()) else None   # read_page climbs to it
        hindsight = bool(launch.DEV_PROVIDERS and settings.get("hindsight_memory"))   # developer experiment: Hindsight in place of the notes
        if self.cornet is None or self.built_for != (config["provider"], config["model_id"], config["api_key"], config.get("base_url"), settings.get("memory", True), config.get("explain_model_id"), tuple(exclusions.clean(settings.get("excluded_apps"))), settings.get("verifier") == "jev", hindsight):
            self.cornet = Cornet(config, say=self.say, point=self.point, act=self.act, confirm=self.confirm, stopped=self.interrupt.is_set,
                                 clarify=self.clarify, alert_fn=self.alert_check, card=self.card_text, react=self.react,
                                 skip_approvals=self.approvals_bypassed,
                                 risk_judge=lambda request, name, args, described, done=(): risk.score(request, name, args, described, self.jev_key(), shot=self.jev_shot(),
                                                                         earlier=(self.recent_turn() or {}).get("request", ""), done=done),
                                 confirm_required=lambda: self.state["confirm"], plan_steps=lambda: self.state["plan_steps"],
                                 progress=self.progress, draw=self.draw, clear=self.clear,
                                 arrange=self.arrange, web_enabled=lambda: self.state["web"], screen=lambda: self.fresh_jpeg(),
                                 desk=DESK, point_screen=self.point_screen, locate=self.locate_label, browser=self.browser_op, page=self.show_page, result=self.show_result,
                                 image=lambda prompt, aspect, reference: self.make_image(self.cornet.work(), prompt, aspect, reference),
                                 files=lambda names, note: self.show_files(self.cornet.work(), names, note),
                                 python=lambda code, purpose: self.run_python(self.cornet.work(), code, purpose),
                                 bring=lambda source: self.bring_file(self.cornet.work(), source),
                                 memory=memory.manager() if settings.get("memory", True) and not hindsight else None,
                                 hindsight=hindsight_memory.tools(settings.get("hindsight_url", "")) if hindsight else None, probe=self.probe, front_app=front_app_name, reasoning=self.thinking, activity=self.doing,
                                 jev_judge=(lambda request, jpeg, facts, actions: jev_check.completed(request, jpeg, facts, actions, self.jev_key())) if launch.DEV_PROVIDERS and settings.get("verifier") == "jev" else None)
            self.built_for = (config["provider"], config["model_id"], config["api_key"], config.get("base_url"), settings.get("memory", True), config.get("explain_model_id"), tuple(exclusions.clean(settings.get("excluded_apps"))), settings.get("verifier") == "jev", hindsight)
            self.cornet.work_fixed = getattr(self, "work_fixed", None)   # a job keeps one folder for all its steps (loop/job_host.py)
        if self.ask_ui is not None:   # the card's conversation decides what the model remembers
            fresh, earlier = self.ask_ui.take_reset(), self.ask_ui.take_restore()
            if fresh:
                self.cornet.new_session()
                self.state.pop("last_turn", None)   # a new conversation starts with no earlier request
            if earlier:
                self.cornet.restore(earlier)
            if self.ask_ui.conversation_id:
                self.cornet.set_session(self.ask_ui.conversation_id)   # the trace viewer's session is the conversation you can reopen
        if self.state.get("live_done"):   # commands already run live by voice: the agent should know what is open
            self.cornet.note_exchange("(voice commands)", "Done: opened " + ", ".join(self.state.pop("live_done")) + ".")
        while not self.state.get("run_policy") and self.exchange_notes:   # what a finished job made: the person's conversation learns it now
            self.cornet.note_exchange(*self.exchange_notes.pop(0))
        self.cornet.run_policy = self.state.get("run_policy")   # an unattended workflow run: what it may use and how approvals go (workflows/runner.py)
        self.cornet.set_call(self.state["call_language"] if self.state["call"] else None)  # a call has its own system prompt
        self.cornet.set_style("spoken" if self.answer_is_spoken() else "text")  # and an answer that is only read can be fuller
        self.status("thinking")
        if (alert_answer := self.take_alert_choice(question)) is not None:   # the person tapped what to do about an alert: do it, then carry on
            question = alert_answer
        if mode is None and not self.state.get("run_policy") and (self.workflow_command(question) or self.project_command(question)):   # open, run or turn off a saved workflow by name (workflows/voice.py)
            return
        self.state["spoken"] = []
        text = question
        tracing.start(question, early=True)   # the folder of this request opens now, so the intent decision below is recorded in it
        self.state["explain"], hints = None, ()   # decided once per request, then kept for its follow-up rounds
        asked_before = self.state.pop("just_asked", False)
        task = task_with_reply(question, self.state.get("last_task", ""), asked_before)
        self.state["last_task"] = task
        key = self.jev_key()   # the person's own TypeSafe key; None without one: the rules decide
        fast_mode = self.get_settings().get("fastpath", "shadow") if key else "off"   # (not `mode`: that is the Claude Code hand-off parameter above)
        trail = self.state.pop("trail", None)   # only the request it was recorded for
        pointed = trail if trail and settings.get("pointer_trail", True) and pointer_trail.moved(trail["samples"]) else None
        if pointed is not None:
            tracing.event("pointed", samples=len(pointed["samples"]), path=round(pointer_trail.path_length(pointed["samples"])))
        chosen = (job_plan if self.state.get("run_policy") else orchestrate.plan)(question, dev=key is not None, intent_on=self.get_settings().get("intent_check", True),
                                  ask_on=self.get_settings().get("intent_ask", True), asked_before=asked_before, fast_mode=fast_mode, key=key,
                                  rules=is_explanation_request, decide=intent.decide, route=fastpath.route, pointed=pointed is not None,
                                  context=self.recent_turn(), files_recent=bool(ownfiles.note()))
        if emoji := orchestrate.reaction_for(chosen, question, mode):
            self.react(emoji)   # thanks, praise or good news: the message carries a reaction at once (Jev decides; the plain rules when it did not answer)
        if chosen.project and mode is None and not self.state.get("run_policy"):   # a big job: planned and started at once, left to run (loop/project_runs.py)
            line = {"en": "This is a big job, so I am making a plan and starting. You can stop it at any time.", "es": "Es un trabajo grande: hago un plan y empiezo. Puedes pararlo cuando quieras."}
            lang = self.state["lang"] if self.state["lang"] in line else "en"
            self.state["said"] = False
            self.say(line[lang], lang)
            self.cornet.note_exchange(question, line[lang])
            self.drain_speech()
            self.start_project(question)
            return
        if mode is not None:   # a Claude Code hand-off: "guide" only explains and points, "ask" is a request to carry out (loop/handoff.py)
            chosen.kind, chosen.explain = "agent", mode == "guide"
        if chosen.kind in ("chat", "clarify") or chosen.explain:
            if mode is None and WANTS_CONNECTOR.search(question):   # "can you integrate with X?" is a request to do it, not small talk or a question about Cornet: the action agent has the tool
                chosen.kind, chosen.explain = "agent", False
        self.state["last_turn"] = {"request": question, "at": time.time(),
                                   "handling": "explained" if chosen.explain else "other" if chosen.kind in ("chat", "clarify") else "acted"}
        self.state["explain"], hints = chosen.explain, chosen.hints
        # What task skills may match: the person's own words and the decision model's tags (<wants_page>), never text from the screen or a page.
        skill_words = question + "".join(f" <{name}>" for name, hint in intent.HINTS.items() if hint in hints)
        if not settings.get("tried") and not self.state.get("run_policy"):   # the first request ever made: the welcome guide ticks its last step
            from cornet.settings import load_settings, save_settings
            save_settings({**load_settings(), "tried": True})
        prior_rect, crop_active = self.state.get("last_rect"), False
        framed = None if capture_fn is capture else prior_rect   # a whole-screen request (spoken, handoff, job) has no framed region to grow
        if chosen.kind == "clarify":
            # Explain and act are both plausible: one short question instead of a guess. The answer comes as the next request.
            lang = self.state["lang"] if self.state["lang"] in CLARIFY else "en"
            self.state["said"] = False
            self.say(CLARIFY[lang], lang)
            self.cornet.note_exchange(question, CLARIFY[lang])
            self.state["just_asked"] = True
            self.drain_speech()
            return
        self.state["said"], self.state["card_last"] = False, ""  # the no-talk flow checks this after the turn: did anything get shown? (card_last: the full answer on the card, see output.py)
        self.state["say_started"] = None   # no sentence is waiting to be heard
        if chosen.kind == "chat":   # a greeting or thanks: answered in words, with no screenshot and no tools
            said = self.cornet.chat(question)
            self.remember(question, said)
            self.drain_speech()
            return
        if chosen.shadow:   # decide and log, in the background: the agent runs regardless
            threading.Thread(target=lambda: self._log_route(fastpath.route(question, key), fast_mode), daemon=True).start()
        elif chosen.found is not None:
            self._log_route(chosen.found, fast_mode)
            if chosen.kind == "fast" and (self.fast_arrange(chosen.found, question) if chosen.found.op in ("place_window", "tile_windows")
                                          else (self.fast_quit if chosen.found.op == "quit_app" else self.fast_open)(chosen.found.app, question)):
                return   # done without the agent

        self.state["thought"] = ""
        forced = settings.get("language", "auto")
        self.state["forced"] = forced
        if forced != "auto":  # the user chose the reply language, so say it to the model
            text = f"{question}\n(Reply in {LANGUAGE_NAMES[self.state['lang']]}. )"
        if not self.state.get("run_policy") and (recap := self.cornet.recap.note(actions=[ledger.line(r) for r in ledger.recent("person", 10)])):   # what was done and said lately: the history window may have lost it
            text += f"\n({recap})"
        if made := ownfiles.note():   # where the files Cornet made lately are (tools/ownfiles.py): "them" and "the files" are known without a search
            text += f"\n({made})"
        if hints:
            hints = hints if self.answer_is_spoken() else intent.for_silent(hints)   # a typed request is answered on the card: nothing is read aloud
            text += "\n(" + " ".join(hints) + ")"
        for round_index in range(MAX_ROUNDS):
            hidden = exclusions.showing(settings.get("excluded_apps"))
            if hidden:   # an app the person excluded is on screen: no screenshot, no reading, no action
                lang = self.state["lang"] if self.state["lang"] in exclusions.REFUSAL else "en"
                tracing.event("excluded_app_showing", app=hidden)
                self.state["said"] = False
                self.say(exclusions.REFUSAL[lang].format(hidden), lang)
                break
            overview, point_note = None, ""
            if crop_active and round_index >= 1:   # after the first round the agent sees the whole screen again
                self.state["last_rect"], crop_active = prior_rect, False
            if framed and round_index >= 1:   # after the first look the framed region grows to the whole front window: an action's result, or work that moved to another app, is seen
                self.state["last_rect"] = (widened(*framed), framed[1])
            if pointed is not None and round_index == 0:
                geo = self.display_geometry(pointed["monitor"])
                rect = pointer_trail.box(pointed["samples"], geo["size"], geo["origin"])
                if rect is not None:
                    crop, mon = capture_region(rect, pointed["monitor"])
                    full, _ = capture(pointed["monitor"])
                    img = spatial.annotate(crop, pointed["samples"], rect, geo["origin"], mon["scale"])
                    overview = spatial.overview(full, rect, geo["size"], pointed["samples"], geo["origin"])
                    self.state["last_rect"], crop_active = (rect, pointed["monitor"]), True
                    point_note = "\n" + spatial.note(len(pointer_trail.dwells(pointed["samples"])))
                    tracing.event("spatial", rect=list(rect), marks=len(pointer_trail.dwells(pointed["samples"])), samples=len(pointed["samples"]))
            if overview is None:
                img, mon = capture_region(*self.state["last_rect"]) if framed and round_index >= 1 else capture_fn()  # the screen as it is for each round
            jpeg, shown = encode(img, max_edge(config))
            if not screenshot and round_index == 0:   # sent without a screenshot: the picture is taken (so clicks can still be placed) but not shown to the model
                sent, shot_note = None, " (No screenshot is attached: the user chose to send this as text. Call look if you need to see the screen.)"
            else:
                sent, shot_note = jpeg, image_note(shown, config)
            if self.state["remote_on"] and self.remote_server is not None:
                self.send_to_phone(jpeg)  # the phone sits at the desk
            self.state.update(shown=shown, mon=mon)
            self.status("thinking")
            skill_note = skills.note(front_app_name(), request=skill_words if round_index == 0 else "")   # task skills once, at the start of the request
            looked = self.cornet.turn(sent, f"{text}\n{shot_note}{region_note(self.state.get('last_rect'))}{point_note}{controls_note(DESK, menus=round_index == 0)}{skill_note}{self.cornet.tried_note()}", task=task,
                                      first=round_index == 0, explain=self.state.get("explain"), final=round_index == MAX_ROUNDS - 1, overview=overview)
            if self.cornet.opened_only() and request_rules.is_open_only(question) and not self.interrupt.is_set():
                # Nothing but "open it", and the code saw it come to the front: done. No further round (the agent would look again and
                # open it a second time), and a plain line if the agent said nothing.
                if not self.state["said"]:
                    lang = self.state["lang"] if self.state["lang"] in OPENED else "en"
                    self.say(OPENED[lang].format(self.cornet.last_opened), lang)
                break
            if not looked or self.interrupt.is_set() or self.cornet.over_budget():
                break
            text = f"{FOLLOW_UP}\nThe request, unchanged: {question}"   # the history is trimmed on long tasks: the request must always be in front of the model
        if crop_active:
            self.state["last_rect"] = prior_rect
        if not self.state.get("run_policy"):
            self.cornet.recap.finish(question, " ".join(self.state.get("spoken", [])), [ledger.line(r) for r in ledger.recent("person", 10)], summarize=bool(settings.get("memory_summary", True)))
        self.remember(question, " ".join(self.state.get("spoken", [])))
        self.drain_speech()   # the turn ends when the last sentence has been heard

    def remember(self, question: str, said: str) -> None:
        """What the person said that is worth keeping goes into the long-term memory, in the background (agent/memory.py)."""
        if self.cornet.memory_on and not self.state.get("run_policy"):
            memory.remember(self.cornet.memory_writer, question, said, trusted=not self.cornet.untrusted)

    def _log_route(self, found, mode: str) -> None:
        if found is not None:
            tracing.event("fastpath", mode=mode, op=found.op, fast=found.fast, app=found.app, single_p=round(found.single_p, 2),
                          op_p=round(found.op_p, 2), why=found.why, ms=found.ms)

    def fast_open(self, app: str, question: str) -> bool:
        """Opens or switches to an app without the agent. True when it is done and the front app confirms it; False hands the request to the agent."""
        lang = self.state["lang"] if self.state["lang"] in OPENED else "en"
        if self.state["confirm"] and not self.confirm([{"action": "open_app", "input": {"name": app}}]):
            return True   # the person said no: nothing to do, and nothing for the agent to do either
        self.act("open_app", {"name": app})
        for _ in range(8):   # the app takes a moment to come to the front
            active = NSWorkspace.sharedWorkspace().frontmostApplication()   # macOS's own answer: no window needed
            now = next((name for name in (str(active.localizedName()) if active is not None else "", front_app_name() or "")
                        if name and (self.norm_app(app) in self.norm_app(name) or self.norm_app(name) in self.norm_app(app))), "")
            if now:
                line = OPENED[lang].format(app)
                self.state["said"] = False
                self.say(line, lang)
                self.cornet.note_exchange(question, line)
                self.drain_speech()
                tracing.event("fastpath_done", op="open_app", app=app)
                return True
            time.sleep(0.25)
        tracing.event("fastpath_failed", op="open_app", app=app, front=front_app_name())
        return False   # the agent takes over and sees what happened

    def fast_arrange(self, route, question: str) -> bool:
        """Puts one window on a side of the screen, or two windows side by side, without the agent. False hands the request to the agent."""
        lang = self.state["lang"] if self.state["lang"] in OPENED else "en"
        try:
            if route.op == "tile_windows":
                done = self.arrange("tile", {"left": route.apps[0], "right": route.apps[1]})
            else:
                done = self.arrange("place", {"app": route.app, "side": route.side})
        except Exception as problem:
            tracing.event("fastpath_failed", op=route.op, app=route.app, why=f"{type(problem).__name__}: {problem}"[:100])
            return False
        line = ("Done: " if lang == "en" else "Listo: ") + str(done)
        self.state["said"] = False
        self.say(line, lang)
        self.cornet.note_exchange(question, line)
        self.drain_speech()
        tracing.event("fastpath_done", op=route.op, app=route.app, side=route.side)
        return True

    def fast_quit(self, app: str, question: str) -> bool:
        """Quits a running app without the agent, the way Cmd+Q would (the app may still ask about unsaved work). True once handled: closed,
        or still open and said so. Never the front-app guess: the app is found by its exact name among the apps that are running."""
        lang = self.state["lang"] if self.state["lang"] in CLOSED else "en"
        target = next((a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.localizedName() and self.norm_app(str(a.localizedName())) == self.norm_app(app)), None)
        if target is None:
            return False   # not running any more (or not found): the agent sees how things stand
        if self.state["confirm"] and not self.confirm([{"action": "press_key", "input": {"key": "q", "modifiers": ["cmd"]}}]):
            return True
        target.terminate()
        for _ in range(12):
            if target.isTerminated():
                line = CLOSED[lang].format(app)
                break
            time.sleep(0.25)
        else:
            line = STILL_OPEN[lang].format(app)
        self.state["said"] = False
        self.say(line, lang)
        self.cornet.note_exchange(question, line)
        self.drain_speech()
        tracing.event("fastpath_done", op="quit_app", app=app, closed=target.isTerminated())
        return True

    def norm_app(self, name: str) -> str:
        return fastpath.norm(name).replace(" ", "")
