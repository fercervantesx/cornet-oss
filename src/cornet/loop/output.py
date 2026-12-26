"""What the person sees and hears: the status line and captions, spoken sentences (or text on the card, or audio sent to the phone),
the card's thinking, activity and plan lines, and the end of a request on the card."""

import threading
import time

from cornet import conversations
from cornet.loop.speaking import strip_markdown
from cornet.loop.state import INTERRUPT
from cornet.loop.speaking import VOICES
from cornet.remote import server as remote


class OutputMixin:
    """Speech, captions and the card for VoiceLoop (voice_loop.py)."""

    def status(self, text: str) -> None:
        # The talk overlay and captions belong to the spoken flow. In the no-talk flow the bubble
        # is the only UI; the menu-bar title keeps its last value until a spoken turn begins.
        # On remote turns the phone reads the same line instead (PROTOCOL.md: status events).
        silent = self.state["silent"] and self.ask_ui is not None
        if self.remote_server is not None and (not silent or self.state["remote_on"]):   # a phone request shows on a card at the Mac, and its status on the phone
            self.remote_server.notify("status", text=text)
        self.on_status(text)   # the notch shows the state, in every flow: listening, thinking, speaking

    def caption(self, text: str) -> None:
        silent = self.state["silent"] and self.ask_ui is not None
        if self.remote_server is not None and (not silent or self.state["remote_on"]):
            self.remote_server.notify("caption", text=text)
        if (self.state["card"] and self.ask_ui is not None) or self.state["remote_on"]:
            return   # words belong on the card (at the Mac) or on the phone, never in the notch
        self.on_caption(text)

    def speech_language(self, language: str) -> str:
        # A language chosen in Settings (not Auto), or fixed by a call, always wins over the sentence's own.
        if self.state["forced"] != "auto":
            return self.state["forced"]
        return language if language in VOICES else self.state["lang"]

    def send_speech(self, text: str, lang: str) -> None:
        # Synthesizes one sentence and sends it to the phone as a WAV (PROTOCOL.md: speech events).
        if not text:
            return
        samples, rate = self.tts.create(text, lang)
        self.remote_server.notify("speech", text=text, wav=remote.encode_wav(samples, rate))

    def say(self, text: str, language: str = "") -> None:
        # The voice follows the sentence's language, so Spanish text is read with a Spanish voice.
        # A language chosen in Settings (not Auto) always wins. In the no-talk flow the answer is
        # shown as text instead of spoken; on a remote turn the phone gets it as a transcript line
        # and the Mac stays silent.
        print(text)
        if not text.strip() or INTERRUPT.is_set():
            return  # nothing shown or spoken (or the person pressed Esc: a late answer is not shown): counted as unsaid, the caller owns the feedback
        self.state["said"] = True
        self.state.setdefault("spoken", []).append(strip_markdown(text))   # for the recap of this conversation (agent/recap.py)
        if self.handoff_sink is not None:   # a Claude Code session is waiting for what Cornet says (loop/handoff.py)
            self.handoff_sink.append(strip_markdown(text))
        if self.state.get("run_policy"):   # an unattended workflow run: what it says is collected (above) and delivered by its steps, never spoken or put on the person's card
            return
        shown = self.already_shown(text)   # the part read aloud of a long answer is already on the card, in full, inside that answer: not a second entry
        if self.state["remote_on"] and self.remote_server is not None:
            if not shown:
                self.remote_server.notify("transcript", role="cornet", text=strip_markdown(text, keep_structure=True))
            if self.state["card"] and self.ask_ui is not None and not shown:   # the same answer on the card at the Mac
                self.run_on_main(self.ask_ui.show_answer, strip_markdown(text, keep_structure=True), self.state["answer_timeout"], True)
            if self.state["call"]:  # on a call the phone is the speaker: it plays the audio, the Mac stays silent
                self.send_speech(strip_markdown(text), self.speech_language(language))
            return
        if self.state["silent"] and self.ask_ui is not None:
            if not shown:
                self.run_on_main(self.ask_ui.show_answer, strip_markdown(text, keep_structure=True), self.state["answer_timeout"], True)   # more may follow: the turn ends in answered()
            return
        if self.ask_ui is not None and not shown:   # spoken aloud and written on the card, which is also the record in Recent conversations
            self.run_on_main(self.ask_ui.show_answer, strip_markdown(text, keep_structure=True), self.state["answer_timeout"], True)
        started = threading.Event()
        self.state["say_started"] = started   # a pointing that follows this sentence flies when it starts being heard
        self.speech.put(text, self.speech_language(language), started)

    def drain_speech(self) -> None:
        """Waits until everything queued has been spoken (or dropped because of Esc)."""
        self.speech.drain()

    def thinking(self, delta: str) -> None:
        # The model's reasoning as it streams: faint, fading text on the card until the answer replaces it (no-talk flow).
        if not (self.state["card"] and self.ask_ui is not None):
            return
        self.state["thought"] = (self.state.get("thought", "") + delta)[-600:]
        now = time.monotonic()
        if now - self.state.get("thought_at", 0.0) > 0.15:   # a few updates a second are enough
            self.state["thought_at"] = now
            self.run_on_main(self.ask_ui.show_thought, self.state["thought"])

    def doing(self, line: str) -> None:
        # What the agent is doing right now, as a short line on the card (no-talk flow): the last few stay in view.
        if self.state["card"] and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_activity, line)

    def progress(self, steps: list, done: int) -> None:
        # The plan the agent is following: a line for the notch and the phone, and rows with dots on the card (no-talk flow).
        self.status("done" if done >= len(steps) else f"step {done + 1} of {len(steps)}: {steps[done]}")
        if self.state["card"] and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_plan, steps, done)

    def react(self, emoji: str) -> None:
        """An emoji on the person's last message: on the card, and on the phone's transcript when it is connected."""
        if self.state.get("remote_on") and self.remote_server is not None:
            self.remote_server.notify("reaction", emoji=emoji)
        if self.state["card"] and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_reaction, emoji)

    def already_shown(self, text: str) -> bool:
        """Whether this text is already on the card, inside the full answer shown a moment ago (the sentence read aloud from a long answer)."""
        clean = strip_markdown(text, keep_structure=True).strip()
        return bool(clean) and clean in self.state.get("card_last", "")

    def card_text(self, text: str) -> None:
        """A longer answer for the screen only: on the card at the Mac and in the phone's transcript, never read aloud."""
        self.state["said"] = True
        clean = strip_markdown(text, keep_structure=True)
        self.state.setdefault("spoken", []).append(clean)   # for the recap of this conversation (agent/recap.py)
        self.state["card_last"] = clean   # what is on the card in full: a sentence read aloud from it is not shown again
        if self.handoff_sink is not None:
            self.handoff_sink.append(clean)
        if self.state.get("run_policy"):
            return
        if self.state["remote_on"] and self.remote_server is not None:
            self.remote_server.notify("transcript", role="cornet", text=clean)
        if self.state["card"] and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_answer, clean, self.state["answer_timeout"], True)
        else:
            print(clean)

    def answer_is_spoken(self) -> bool:
        # Where the answer goes decides how it is written: heard (the Mac's voice, or a call) is short and plain; shown
        # on a screen (typed at the Mac, or on the phone outside a call) can be as full as the question needs.
        if self.state["call"]:
            return True
        if self.state["remote_on"]:
            return False
        return not (self.state["silent"] and self.ask_ui is not None)

    def end_card(self) -> None:
        # After a voiced turn: the spinner stops (an answer that was only pointing at something is not a failure), and the card hides on its timer.
        self.run_on_main(self.ask_ui.stop_thinking, self.state["answer_timeout"], INTERRUPT.is_set())

    def answered(self, origin: str) -> None:
        # After a silent turn: a missing answer must show up in the bubble, not a spinner forever.
        if INTERRUPT.is_set():
            self.run_on_main(self.ask_ui.stop_thinking, self.state["answer_timeout"], True)  # cancelled: end the wait quietly; waiting messages go back to the box
            if self.state["said"] and self.get_settings().get("keep_history", True):
                conversations.save(self.ask_ui.conversation_id, self.ask_ui.turns)
            return
        if self.state["said"]:
            self.run_on_main(self.ask_ui.stop_thinking, self.state["answer_timeout"])   # the turn is over: stop the spinner, start the hide timer, send the next waiting message
            if self.get_settings().get("keep_history", True):
                conversations.save(self.ask_ui.conversation_id, self.ask_ui.turns)   # so it can be opened again from the menu
            return
        self.on_error(f"{origin}: the model did not produce an answer")
        self.run_on_main(self.ask_ui.show_failure, "no answer came back — send the request again")
