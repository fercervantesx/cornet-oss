"""Cornet: capture the screen, let the agent decide what to say and do, speak and point.

VoiceLoop is the loop itself: run() waits for the keys, the card and the phone. Its parts are mixins in the modules beside it:
listening.py (speech-to-text, live mode), output.py (speech, captions, the card), pointing.py (pointer and drawings),
actions.py (what the agent's tools call), approvals.py (asking the person), request.py (process(): one request, and the fast
path), remote_turns.py (the phone). Text mode, which prints answers, is cli.py.
"""

import queue
import threading
import time
from collections.abc import Callable

import numpy as np
from PyObjCTools import AppHelper

from cornet import conversations, tracing
from cornet.agent import exclusions, orchestrate, skills
from cornet.agent.model import brief_report, build_model
from cornet.app import permissions
from cornet.app.hotkey import DEFAULT_REQUEST, DEFAULT_TALK, TalkKeyWatcher, listen_allowed
from cornet.error_log import log_exception
from cornet.errors import describe as describe_error, PermissionNeeded, provider_refusal
from cornet.loop.actions import ActionsMixin
from cornet.loop.approvals import ApprovalsMixin
from cornet.loop.capture import capture, capture_region, cursor_monitor
from cornet.loop.handoff import HandoffMixin
from cornet.loop.listening import ListeningMixin
from cornet.loop.output import OutputMixin
from cornet.loop.pointing import PointingMixin
from cornet.loop.providers import profile_for
from cornet.loop.recording import DEFAULT_SILENCE_END, hotwords, moonshine_model, record
from cornet.loop.remote_turns import RemoteMixin
from cornet.loop.project_runs import ProjectMixin
from cornet.loop.workflow_runs import WorkflowMixin
from cornet.loop.workshop import WorkshopMixin
from cornet.loop.request import RequestMixin
from cornet.loop.speaking import guess_language, PLAYBACK, speak, VOICES
from cornet.loop.state import INTERRUPT
from cornet.remote import server as remote
from cornet.settings import approval_mode
from cornet.tools import harness
from cornet.voice.audio_devices import mic_access_problem, refresh_audio_devices, SILENCE_RMS, usable_output
from cornet.voice.listener import Listener
from cornet.voice.speech_queue import SpeechQueue
from cornet.voice.system_voice import SystemVoice
from cornet.voice.voice_engines import RoutedVoice


class VoiceLoop(ListeningMixin, OutputMixin, PointingMixin, ActionsMixin, ApprovalsMixin, RequestMixin, RemoteMixin, HandoffMixin, WorkshopMixin, WorkflowMixin, ProjectMixin):
    """Cornet's main loop: one per app session, created by voice_loop(). run() loads the speech models, then waits for the talk
    key, the request key, the card and the phone, and hands each request to process(). Its state (the per-turn `state` dict, the
    Cornet agent, the speech queue, the remote server) lives on the instance, so every part reads the same objects."""
    interrupt = INTERRUPT        # the person's stop (Esc, the talk key, the phone): a job has its own (loop/job_host.py)
    foreground_requests = 0      # the person's own requests running now (loop/request.py foreground)

    def __init__(self, get_settings: Callable[[], dict], on_status: Callable[[str], None],
                 on_caption: Callable[[str], None], run_on_main: Callable = lambda fn, *args: fn(*args),
                 on_error: Callable[[str], None] = print, drawing=None,
                 profile: dict | None = None, ask_ui=None, notices=None):
        # run_on_main runs keyboard and mouse actions on the AppKit main thread; the app passes one in.
        # ask_ui (AskOverlay) enables the no-talk flow: select a region, type the request, read the answer.
        # notices (NoticeCards) shows what a coding harness tells the user, in sessions the user armed (harness.py).
        self.get_settings = get_settings
        self.on_status = on_status
        self.on_caption = on_caption
        self.run_on_main = run_on_main
        self.on_error = on_error
        self.drawing = drawing
        self.profile = profile
        self.ask_ui = ask_ui
        self.notices = notices

    def resolve(self, waiter: dict, yes: bool) -> None:
        waiter["yes"] = yes
        waiter["event"].set()

    def on_escape_key(self) -> None:
        # Esc stops whatever Cornet is doing, at any time, whoever has the keyboard: the reply box included. Only when nothing is
        # running does it belong to the box (which closes the card) or close an answer that is showing.
        busy = self.ask_ui is not None and (self.ask_ui.working or self.ask_ui.spins)
        what = orchestrate.escape_action(
            working=bool(self.ask_ui is not None and self.ask_ui.working), spins=bool(self.ask_ui is not None and self.ask_ui.spins),
            typing=bool(self.ask_ui is not None and self.ask_ui.typing),
            bubble_visible=bool(self.ask_ui is not None and self.ask_ui.bubble is not None and self.ask_ui.bubble.isVisible()),
            approval_pending=bool(self.pending.get("waiter")))
        if what == "box":
            return   # the reply box has it (its delegate closes the card)
        if what == "dismiss" and self.ask_ui is not None:
            self.ask_ui.dismiss()   # an answer is showing and nothing is running: Esc closes the card
            return
        INTERRUPT.set()  # stops speech and any action sequence
        waiter = self.pending.get("waiter")
        if waiter is not None:
            self.resolve(waiter, False)  # esc also declines a pending action
        if busy and self.ask_ui is not None:
            self.ask_ui.stop_thinking(self.state["answer_timeout"], True)   # the card says so at once; a model call already under way finishes unseen

    def on_return_key(self) -> None:
        waiter = self.pending.get("waiter")
        if waiter is not None and self.ask_ui is not None and self.ask_ui.approval_key_ok():
            self.resolve(waiter, True)  # enter approves a pending action, but only while the approval card has the keyboard

    def steer_message(self, text: str) -> None:
        """A message typed on the card while a request runs goes to the running agent (agent/steering.py); the card shows it as the person's once taken."""
        if self.cornet is not None and self.ask_ui is not None:
            ui = self.ask_ui
            self.cornet.steer(text, lambda: AppHelper.callAfter(ui.steer_taken, text))

    def steer_or_queue(self, command: dict) -> None:
        # A request from the phone while a turn is running steers it: the turn stops at once (like Esc), and the message is the next
        # request, which the agent reads as a redirection. Nothing more is spent on a direction the user has just left.
        if command.get("type") == "request" and self.state["remote_on"]:
            command["steer"] = True
            INTERRUPT.set()
        self.events.put(command)

    def watch(self, server: remote.RemoteServer) -> None:
        # Server thread into the event loop: remote commands queue beside the key events.
        while True:
            remote.dispatch_command(server.commands.get(), self.remote_command, INTERRUPT.set, self.steer_or_queue)

    def ensure_watcher(self, settings: dict) -> bool:
        # The talk and request keys come from Settings; a change rebuilds the event tap.
        keys = (settings.get("talk_key") or DEFAULT_TALK, settings.get("request_key") or DEFAULT_REQUEST)
        if keys == self.watcher_keys:
            return True
        if not listen_allowed():   # no tap yet, so no system prompt: the loop looks again every 2 s and makes it once allowed
            if self.watcher_keys != "waiting":
                self.watcher_keys = "waiting"
                self.status("waiting for Input Monitoring")
            return True
        if self.watcher is not None:
            self.run_on_main(self.watcher.stop)
        self.watcher = TalkKeyWatcher(
            keys[0], keys[1],
            on_talk_pressed=lambda: (INTERRUPT.set(), self.events.put("down")),
            on_talk_released=lambda: self.events.put("up") if (self.get_settings().get("talk_mode") == "hold" or self.get_settings().get("live_commands")) else None,   # push-to-talk and live commands end on release; otherwise on a pause
            on_request_pressed=lambda: (INTERRUPT.set(), self.events.put("request")),
            on_escape=self.on_escape_key, on_return=self.on_return_key)
        try:
            self.run_on_main(self.watcher.start)
        except RuntimeError as problem:
            if str(problem) != getattr(self, "watcher_problem", None):   # said once, not every 2 s while the loop tries again
                self.watcher_problem = str(problem)
                self.on_error(str(problem))
                self.status("error: keyboard not available")
            self.watcher, self.watcher_keys = None, None
            return False
        self.watcher_keys = keys
        self.status("ready: press the talk key to speak, or the request key to type")
        return True

    def run(self) -> None:
        # Per-turn state the agent's tools read. The voice loop fills it in before each turn.
        self.state = {"card": False, "shown": None, "mon": None, "profile": None, "lang": "en", "mic": None, "confirm": False, "plan_steps": 5,
                      "forced": "auto", "silent": False, "answer_timeout": 0, "last_rect": None, "said": False,
                      "web": False, "remote_on": False, "call": False, "call_language": "es"}
        self.pending = {}  # while text confirmation waits: {"waiter": {"event", "yes"}}
        self.remote_server: remote.RemoteServer | None = None  # bound early: the methods read it
                                                               # before ensure_remote (farther down) runs

        self.whispers: dict = {}   # loaded Whisper models by size
        self.engines: dict = {}    # loaded on-Mac speech engines by model id (Parakeet)

        skills.disabled = lambda: frozenset(self.get_settings().get("skills_off", []))
        self.status("loading models")   # the model is multilingual (language is detected); "base" was fast but misheard Spanish and product names
        if self.chosen_speech() in ("auto", "whisper-small", "whisper-base"):
            self.main_whisper()   # loaded now, so the first request is not slower; Parakeet loads when it is first used
        # What the user said: the model the person chose in the first-run guide or Settings > Speech (Parakeet or Whisper on this Mac); Whisper small by default.
        self.listener = Listener(self.main_whisper, words=hotwords, engine=self.speech_engine, guess=guess_language, live=self.live_parakeet)
        # This Mac's own voices, or the one chosen in Settings > Voice (Kokoro, Chatterbox: downloaded, run on this Mac).
        self.tts = RoutedVoice(SystemVoice(), lambda: self.get_settings().get("voice_model", "auto"))
        threading.Thread(target=self.tts.warm, daemon=True, name="voice-warm").start()   # a heavy local voice loads now, not on the first sentence

        self.bridge = None
        if self.notices is not None:
            def to_phone(kind: str, **fields) -> None:
                if self.remote_server is not None:
                    self.remote_server.notify(kind, **fields)

            self.bridge = harness.Bridge(show=lambda *card: self.run_on_main(self.notices.show, *card), close=lambda i: self.run_on_main(self.notices.close, i),
                                         phone=to_phone, settings=self.get_settings,
                                         brief=lambda project, text: brief_report(build_model(self.state.get("profile") or profile_for(self.get_settings())), project, text),
                                         ask_cornet=self.handoff_ask, look=self.handoff_look)
            self.notices.handlers.append(lambda card_id, yes: self.bridge.finish(card_id, None, "mac") if yes is None else self.bridge.answer(card_id, yes, "mac"))
            try:
                harness.Endpoint(self.bridge).start()
            except OSError as problem:   # the port is taken (another Cornet?): the rest of the app still works
                self.on_error(f"coding-harness pings are off: {problem}")

        self.speech = SpeechQueue(lambda text, lang, started: speak(text, self.tts, lang, self.caption, started), INTERRUPT.is_set,
                                  lambda: self.status("speaking"), lambda why: log_exception("speech"))

        self.pointing = threading.Lock()
        self.point_free = [0.0]   # when the last pointer has been on show long enough to read; the next one waits until then

        self.alert_seen: dict = {}

        if self.get_settings().get("live_commands") and self.get_settings().get("language", "auto") != "es":
            threading.Thread(target=lambda: moonshine_model(), daemon=True, name="moonshine-model").start()   # fetch the model before it is needed

        self.events: queue.Queue = queue.Queue()

        self.awake = {"proc": None}

        self.exchange_notes: list = []   # what finished jobs have to tell the person's own conversation, put in at their next request
        self.start_workflows()
        self.resume_projects()   # a project that was running when the app quit carries on (loop/project_runs.py)   # the clock of the scheduled workflows and the notifier (loop/workflow_runs.py)

        if self.ask_ui is not None:
            # The conversation bubble tells the loop about typed follow-ups through this callback.
            self.ask_ui.notify = lambda: self.events.put("followup")
            self.ask_ui.steer_text = self.steer_message   # a message typed while Cornet works reaches the running agent
        self.cornet = None
        self.built_for = None
        self.watcher = None
        self.watcher_keys = None

        while True:
            # The tap must exist before waiting for events: the events arrive through it, so building it
            # after the first wait would deadlock. It is rebuilt here when the keys change in Settings.
            if not self.ensure_watcher(self.get_settings()):   # tried again in 2 s: a permission granted meanwhile needs no restart
                time.sleep(2.0)
                continue
            try:
                event = self.events.get(timeout=2.0)  # wake up without an event too: Settings-driven state
            except queue.Empty:                  # (the remote server) is set up with each idle pass
                event = None
            self.settings = self.get_settings()
            self.state["mic"] = self.settings.get("mic")
            self.state["confirm"] = approval_mode(self.settings) == "ask"
            self.state["plan_steps"] = max(1, int(self.settings.get("plan_steps", 5)))
            self.state["web"] = bool(self.settings.get("web_access", False))
            try:  # how long a pause ends the listening; kept to a sensible range
                self.state["silence_end"] = min(6.0, max(0.5, float(self.settings.get("silence_end") or DEFAULT_SILENCE_END)))
            except (TypeError, ValueError):
                self.state["silence_end"] = DEFAULT_SILENCE_END
            self.tts.refresh()   # a voice downloaded since the last request is available now
            self.tts.prefer(self.settings.get("voice_en", ""), self.settings.get("voice_es", ""))
            try:  # 0 or a bad value keeps the answer on screen until the next one arrives
                self.state["answer_timeout"] = max(0, int(self.settings.get("answer_timeout") or 0))
            except (TypeError, ValueError):
                self.state["answer_timeout"] = 0
            refresh_audio_devices()   # headphones put on since the last request must be found (a few milliseconds, and only when nothing is playing or recording)
            PLAYBACK["device"] = usable_output(self.settings.get("output"))
            exclusions.apply(self.settings.get("excluded_apps"))   # every request: the app lists the models see leave the excluded apps out
            self.ensure_remote(self.settings)
            self.state["silent"] = event in ("request", "followup")
            if self.ask_ui is not None:
                self.ask_ui.written = self.state["silent"]   # typed on the card: the answer is written there (card/compact.py)
            self.state["card"] = self.ask_ui is not None
            try:  # every failure below is reported in settings, and the loop goes back to ready
                if event == "down":
                    INTERRUPT.clear()
                    self.status("listening")
                    if self.ask_ui is not None:
                        self.run_on_main(self.ask_ui.dismiss)  # a new turn starts with no old answer on screen
                    self.start_trail(self.settings)
                    live = bool(self.settings.get("live_commands"))
                    if live:   # hold the key, speak commands, watch them run; the rest goes to the agent on release
                        forced = self.settings.get("language", "auto")
                        config = self.profile or profile_for(self.settings)
                        question, heard = self.live_session(self.settings)
                        self.end_trail()
                        self.state["forced"] = forced
                        self.state["lang"] = forced if forced != "auto" else (heard if heard in VOICES else "en")
                        if not question:
                            if self.ask_ui is not None:
                                self.run_on_main(self.ask_ui.dismiss)   # only commands were said: the line that showed what was heard goes away
                            self.status("ready")
                            continue
                    else:
                        audio = record(self.events, self.state["mic"], self.state["silence_end"], hold=self.settings.get("talk_mode") == "hold")
                        self.end_trail()
                        if audio is None:  # cancelled with Esc or another key: nothing to report
                            self.status("ready")
                            continue
                        if audio.size == 0 or float(np.sqrt(np.mean(audio ** 2))) < SILENCE_RMS:
                            # Too quiet to be speech; transcribing it gives filler such as "You".
                            self.on_error(mic_access_problem() or "no speech heard (input level too low): check the "
                                                             "microphone's input level in System Settings > Sound")
                            self.status("ready")
                            continue
                        forced = self.settings.get("language", "auto")
                        config = self.profile or profile_for(self.settings)
                        tracing.configure(self.settings.get("trace", ""))
                        tracing.hold_audio(audio)
                        question, heard = self.listener.transcribe(audio, forced)
                        self.state["forced"] = forced
                        self.state["lang"] = forced if forced != "auto" else (heard if heard in VOICES else "en")
                        if not question:
                            self.status("ready")
                            continue
                    print(f"you: {question}")
                    self.caption(f"You: {question}")
                    if self.ask_ui is not None:   # what you said, and then the answer, on the card
                        self.on_caption(f"You: {question}")   # the card is only a strip while Cornet acts: what you said stays on the notch
                        self.run_on_main(self.ask_ui.open_request, question)
                        self.run_on_main(self.ask_ui.show_thinking)
                    self.state["last_rect"] = None   # a spoken request sees the whole screen: the region of an earlier typed one is not its frame
                    self.process(question, capture, self.settings)
                    if self.ask_ui is not None:
                        self.end_card()
                        if self.get_settings().get("keep_history", True):
                            conversations.save(self.ask_ui.conversation_id, self.ask_ui.turns)
                elif event == "request" and self.ask_ui is not None:
                    # The no-talk flow: pick a region, type the request, read the answer as text.
                    INTERRUPT.clear()
                    self.run_on_main(self.ask_ui.dismiss)
                    self.status("asking")
                    selection = self.run_on_main(self.ask_ui.choose_region, cursor_monitor())
                    if selection is None or INTERRUPT.is_set():
                        self.status("ready")
                        continue
                    rect, monitor_index = selection
                    typed = self.run_on_main(self.ask_ui.typed_request, rect, monitor_index)
                    if not typed or INTERRUPT.is_set():
                        self.status("ready")
                        continue
                    print(f"you: {typed}")
                    self.state["last_rect"] = (rect, monitor_index)
                    self.run_on_main(self.ask_ui.open_request, typed)
                    self.run_on_main(self.ask_ui.show_thinking)
                    config = self.profile or profile_for(self.settings)
                    self.caption(f"You: {typed}")
                    self.process(typed, lambda rect=rect, monitor_index=monitor_index:
                                 capture_region(rect, monitor_index), self.settings, screenshot=not self.ask_ui.typed_without_screenshot)
                    self.answered(f"request: {typed[:40]}")
                elif event == "followup" and self.ask_ui is not None:
                    # A follow-up typed into the answer bubble continues the same conversation.
                    INTERRUPT.clear()  # a typed reply starts a fresh turn, no old interruption pending
                    typed = self.run_on_main(self.ask_ui.take_followup)
                    if not typed:
                        continue
                    print(f"you: {typed}")
                    self.run_on_main(self.ask_ui.show_thinking)
                    config = self.profile or profile_for(self.settings)
                    attached = self.ask_ui.take_attachment()   # a selection picked from the card: for this message only
                    before_attached = self.state.get("last_rect")
                    if attached:
                        self.state["last_rect"] = attached
                    if self.state.get("last_rect"):
                        rect, monitor_index = self.state["last_rect"]
                        shot = lambda rect=rect, monitor_index=monitor_index: capture_region(rect, monitor_index)
                    else:   # a conversation opened from the menu has no framed region: the whole screen it is continued on
                        shot = lambda: capture()
                    self.process(typed, shot, self.settings)
                    if attached:
                        self.state["last_rect"] = before_attached
                    self.answered(f"followup: {typed[:40]}")
                elif isinstance(event, dict) and event.get("type") == "workflow":   # a workflow came due, or the person ran one (loop/workflow_runs.py)
                    self.run_workflow(event)
                elif isinstance(event, dict) and event.get("type") == "project":   # a big job: its plan and steps (loop/project_runs.py)
                    self.run_project(event)
                elif isinstance(event, dict) and event.get("type") == "handoff":   # a Claude Code session handed Cornet a request (loop/handoff.py)
                    self.run_handoff(event)
                elif isinstance(event, dict):  # a remote command from the phone
                    self.remote_command(event)
                else:
                    continue
            except Exception as e:  # one failed turn should not stop the loop: record it, then go back to ready
                log_exception("voice loop")
                self.drain_speech()   # what the failed turn already queued is spoken (or dropped) now, not in front of the next request
                self.on_error(describe_error(e))
                if self.ask_ui is not None:   # the card must never be left spinning: say what went wrong
                    refused = provider_refusal(e)
                    text = refused or describe_error(e)
                    link = permissions.settings_link(e.name) if isinstance(e, PermissionNeeded) else (   # a row that opens what the sentence sends the person to
                        ("Open Settings", "cornet-settings:Model") if "Settings > Model" in text else None)
                    self.run_on_main(self.ask_ui.show_failure, text if refused or not self.state["silent"] else f"stopped: {text}", link)
                self.status("ready")
                continue
            self.status("ready")


def voice_loop(get_settings: Callable[[], dict], on_status: Callable[[str], None],
               on_caption: Callable[[str], None], run_on_main: Callable = lambda fn, *args: fn(*args),
               on_error: Callable[[str], None] = print, drawing=None,
               profile: dict | None = None, ask_ui=None, notices=None) -> None:
    """Runs Cornet until the app quits (on a background thread: app/menubar.py run_voice)."""
    VoiceLoop(get_settings, on_status, on_caption, run_on_main, on_error, drawing, profile, ask_ui, notices).run()
