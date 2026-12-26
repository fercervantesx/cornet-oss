"""Requests and calls from the phone."""

import io
import os
import re
import subprocess
import threading
from types import SimpleNamespace

import numpy as np
from PIL import Image

from cornet.agent.observe import thumbnail
from cornet.remote import ui_spec
from cornet.error_log import log_exception
from cornet.errors import describe as describe_error, provider_refusal
from cornet.keys import get_key
from cornet.loop.capture import capture
from cornet.loop.providers import profile_for
from cornet.loop.recording import DEFAULT_SILENCE_END
from cornet.loop.speaking import guess_language, VOICES
from cornet.loop.state import INTERRUPT
from cornet.remote import server as remote
from cornet.voice.audio_devices import resample, SILENCE_RMS


GREETINGS = {"es": "Hola, soy Cornet. ¿En qué te ayudo?", "en": "Hi, this is Cornet. How can I help you?"}   # only when the model cannot write one


def phone_failure_text(error: BaseException) -> str:
    """What the phone is told about a failed turn: the model service's refusal of the key or its limit in plain words, else the error."""
    return provider_refusal(error) or describe_error(error)


STEER_NOTE = "\n(You were interrupted in the middle of the earlier request: the user is redirecting you with this message. Follow it; what you were doing may no longer apply.)"


TYPED_YES = re.compile(r"^\W*(yes|yeah|yep|ok|okay|sure|go ahead|do it|approve|confirm|sí|si|vale|claro|dale)\W*$", re.IGNORECASE)
TYPED_NO = re.compile(r"^\W*(no|nope|cancel|stop|don'?t|decline|deny|no gracias|cancela|para)\W*$", re.IGNORECASE)


def typed_answer(text: str) -> bool | None:
    """True or False when the whole message is a plain yes or no, else None (a real request). Used only while an approval is waiting."""
    if TYPED_YES.match(text or ""):
        return True
    return False if TYPED_NO.match(text or "") else None


def steer_note(earlier: str) -> str:
    """The note for a message sent while a request was running. A short reply ("yes", "the second one") means nothing without that request, so it goes along."""
    earlier = " ".join(str(earlier or "").split())[:300]
    return STEER_NOTE if not earlier else STEER_NOTE[:-1] + f' The earlier request was: "{earlier}". A short message may be an answer to it.)'


class RemoteMixin:
    """The phone for VoiceLoop (voice_loop.py): its commands and calls, its requests, screenshots sent to it, and the remote
    server kept running."""

    def send_to_phone(self, jpeg: bytes) -> None:
        # A screenshot for the phone, unless the screen is the one it already has (rounds and checks of a request often see the same picture).
        try:
            now = thumbnail(Image.open(io.BytesIO(jpeg)))
        except Exception:
            now = None
        sent = self.state.get("phone_thumb")
        if now is not None and sent is not None and (np.abs(sent - now) > 24).mean() < 0.002:
            return
        self.state["phone_thumb"] = now
        self.remote_server.notify("screenshot", jpeg=jpeg)

    def show_result(self, spec: dict) -> str:
        """The show_result tool: a structured answer for the phone, checked against the catalog the phone draws from."""
        if not self.state["remote_on"] or self.remote_server is None:
            return "no phone is connected: give the answer aloud and on the card instead"
        try:
            ui_spec.validate(spec)
        except ui_spec.BadSpec as problem:
            return f"not shown: {problem}"
        self.remote_server.notify("ui", spec=spec)
        return "shown on the phone"

    def remote_command(self, command: dict) -> None:
        # A command from the phone (dequeued like a key event). A request drives a whole turn;
        # a confirm answers the pending approve/decline; stop behaves like Esc.
        if command["type"] == "interrupt":
            INTERRUPT.set()
            waiter = self.pending.get("waiter")
            if waiter is not None:
                self.resolve(waiter, False)
            return
        if command["type"] == "job_stop":   # the phone's Stop on the job banner: the jobs stop, the person's own request does not
            self.jobs.stop()
            return
        if command["type"] == "job_steer":
            self.remote_server.notify("transcript", role="cornet", text="Got it. I'll tell the project." if self.project_steer(command["text"]) else "No project is running.")
            return
        if command["type"] == "take_over":   # the person will carry on by hand, on the phone: Cornet stops and says which page it was on
            self.take_over_browser(phone=True)
            return
        if command["type"] == "answer":
            if self.bridge is not None:
                self.bridge.answer(command["id"], command["yes"], "phone", encrypted=command.get("encrypted", False))
            return
        if command["type"] == "confirm":
            waiter = self.pending.get("waiter")
            if waiter is not None:
                self.resolve(waiter, command["yes"])
            return
        if command["type"] == "new_session":
            self.state["call"] = False
            INTERRUPT.set()          # whatever was still being said or done stops
            if self.cornet is not None:
                self.cornet.new_session()  # and the agent starts again with no memory of the old conversation
            return
        if command["type"] == "call_start":
            self.start_call(command["language"], command.get("greeting", ""))
            return
        if command["type"] == "call_end":
            self.state["call"] = False   # the phone hung up (or left): turns go back to the Mac's own voice
            INTERRUPT.set()         # and whatever was still being said or done stops
            return
        if command["type"] == "request":
            self.ensure_remote(self.settings)  # in case the server was toggled on since the last tour
            if self.remote_server is None:
                print("remote request ignored: the remote server is off")
                return
            waiter = self.pending.get("waiter")
            if waiter is not None and command.get("source") != "voice" and (answer := typed_answer(command.get("text", ""))) is not None:
                self.resolve(waiter, answer)   # an approval is waiting and the person typed a plain yes or no: that is the answer, not a new request
                return
            self.remote_turn(command)

    def start_call(self, language: str, greeting: str = "") -> None:
        # A call is a run of voice turns held in one language, spoken through the phone. It opens with
        # a greeting so the person on the other end knows Cornet is listening.
        self.ensure_remote(self.settings)
        phone = self.remote_server
        if phone is None:
            print("call ignored: the remote server is off")
            return
        INTERRUPT.clear()
        self.state.update(call=True, call_language=language, remote_on=True, forced=language, lang=language,
                          said=False, card=False)
        try:
            self.status("speaking")
            if not greeting:   # the person did not choose one: the model writes it
                try:
                    from cornet.agent.model import build_model, make_greeting
                    greeting = make_greeting(build_model(self.profile or profile_for(self.settings)), language) or ""
                except Exception:
                    greeting = ""
            self.say(greeting or GREETINGS[language], language)
        except Exception as e:
            log_exception("phone turn")
            phone.notify("error", text=phone_failure_text(e))
        finally:
            self.state["remote_on"] = False
            phone.notify("turn_done")

    def remote_turn(self, command: dict) -> None:
        # One phone-driven turn: no keyboard listening, no laptop speech, screenshots and captions
        # for the phone, and confirmations answered there. Pieces of the spoken flow, silent.
        phone = self.remote_server  # frozen: a torn-down server must not leave half-published turns
        INTERRUPT.clear()
        self.state["remote_on"] = True
        card = False   # no card for the phone or a call: it would cover the screen the agent is reading (the phone has the words)
        self.state["card"] = card
        self.state["phone_thumb"] = None   # a new request starts with a picture for the phone
        self.state["last_rect"] = None   # the phone sees the whole screen, not the region of an earlier typed request
        opened = False
        try:
            self.status("thinking")
            forced = self.state["call_language"] if self.state["call"] else self.settings.get("language", "auto")
            self.state["forced"] = forced
            config = self.profile or profile_for(self.settings)
            audio = resample(command["samples"], command["rate"]) if command["source"] == "voice" else None
            if audio is not None and (audio.size == 0 or float(np.sqrt(np.mean(audio ** 2))) < SILENCE_RMS):
                phone.notify("error", text="the recording is silence: nothing came through")
                return
            # The strands agent path: Whisper on the recording (or the typed text), then process();
            # the answer arrives through say(), which writes the transcript line.
            if audio is not None:
                question, heard = self.listener.transcribe(audio, forced)
                info = SimpleNamespace(language=heard or "en")
            else:
                info, question = None, command["text"]
            if not question:
                phone.notify("error", text="nothing was heard in the recording")
                return
            if forced != "auto":
                self.state["lang"] = forced
            elif info is not None:   # spoken: Whisper detected the language
                self.state["lang"] = info.language if info.language in VOICES else "en"
            else:                    # typed: there is no recording to listen to
                self.state["lang"] = guess_language(question)
            if card:
                self.run_on_main(self.ask_ui.open_request, question)
                self.run_on_main(self.ask_ui.show_thinking)
                opened = True
            self.on_caption(f"You: {question}")   # the notch only: the phone has the message itself (a transcript line), not a second copy as a status
            phone.notify("transcript", role="user", text=question)
            self.process(question + (steer_note(self.state.get("last_task", "")) if command.get("steer") else ""), capture, self.settings)
            if opened:
                self.answered(f"phone: {question[:40]}")
        except Exception as e:  # a failed remote turn ends like any other, and the phone sees why
            log_exception("phone turn")
            phone.notify("error", text=phone_failure_text(e))
        finally:
            if opened and not self.state["said"]:   # a failed turn must not leave the card spinning
                self.run_on_main(self.ask_ui.stop_thinking, self.state["answer_timeout"], True)
            self.state["remote_on"] = False
            if phone is not None:
                phone.notify("turn_done")

    def sync_keep_awake(self, want: bool) -> None:
        # While remote control is on, the Mac does not idle into sleep (a sleeping Mac cannot hear the phone). Only
        # system sleep is held off; the display still sleeps on its own timer. caffeinate ends when Cornet does.
        proc = self.awake["proc"]
        if want and (proc is None or proc.poll() is not None):
            try:
                self.awake["proc"] = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
            except OSError as problem:
                self.on_error(f"could not keep the Mac awake: {problem}")
        elif not want and proc is not None:
            proc.terminate()
            self.awake["proc"] = None

    def ensure_remote(self, settings: dict) -> bool:
        # Start or stop the remote server as Settings asks. It needs the pairing token in the
        # Keychain (account remote); Settings creates it and shows the QR. A stopped server
        # cannot restart, so a toggle off builds a fresh one when it comes back on.
        enabled = bool(settings.get("remote_enabled"))
        self.sync_keep_awake(enabled and bool(settings.get("keep_awake", True)))
        token = get_key("remote")   # made by Settings > Remote > Show pairing code
        if not enabled or not token:   # nothing to serve: a phone has no way in
            if self.remote_server is not None:
                self.remote_server.stop()
                self.remote_server = None
            return True
        try:  # a bad port from Settings only costs this one restart
            port = int(settings.get("remote_port") or remote.PORT)
        except (TypeError, ValueError):
            port = remote.PORT
        if self.remote_server is not None and self.remote_server.port == port and self.remote_server.token == token:
            return True
        if self.remote_server is not None:
            self.remote_server.stop()
            self.remote_server = None
        server = remote.RemoteServer(token, port=port,
                                     silence_end=lambda: self.state.get("silence_end", DEFAULT_SILENCE_END))
        try:
            server.start()
        except RuntimeError as problem:
            self.on_error(str(problem))
            return True
        self.remote_server = server
        threading.Thread(target=lambda: self.watch(server), daemon=True, name="cornet-remote-pump").start()
        return bool(server.thread.is_alive())
