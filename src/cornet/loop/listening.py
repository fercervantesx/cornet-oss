"""Hearing the person: the speech models (Whisper, Parakeet), and live mode, where commands run while the talk key is
still held."""

import re
import time

import numpy as np
from faster_whisper import WhisperModel

from cornet import tracing
from cornet.agent import fastpath, orchestrate
from cornet.agent.request_rules import is_explanation_request
from cornet.error_log import log_exception
from cornet.loop.recording import FILLER, GREETING_WORDS, record_moonshine, record_stream, whisper_cached
from cornet.voice import speech_models
from cornet.voice.audio_devices import resample


class ListeningMixin:
    """Speech-to-text and live mode for VoiceLoop (voice_loop.py)."""

    def hear(self, text: str) -> None:
        # What is being heard as it is said (live mode): a faint line on the card while the key is held.
        if self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_thought, text)
        else:
            self.on_caption(text)

    def whisper_for(self, size: str):
        """Whisper `size` as a WhisperModel: from the models folder when it was downloaded there (the chooser), else from the Hugging Face cache or,
        on a clean Mac, downloaded now, saying so in the notch."""
        if size not in self.whispers:
            ours = speech_models.folder(speech_models.BY_ID[f"whisper-{size}"])
            source = str(ours) if speech_models.installed(speech_models.BY_ID[f"whisper-{size}"]) else size
            if source == size and not whisper_cached(size):   # a clean Mac: the speech model downloads once, and the notch should say so
                self.status(f"first launch: downloading the speech model (about {'480' if size == 'small' else '145'} MB), one time")
            try:
                self.whispers[size] = WhisperModel(source, device="cpu", compute_type="int8")
            except Exception as problem:
                self.on_error("the speech model could not be downloaded: Cornet needs an internet connection the first time it starts "
                              f"({type(problem).__name__}). Connect and open Cornet again.")
                raise
        return self.whispers[size]

    def chosen_speech(self) -> str:
        return self.get_settings().get("speech_model", "auto")

    def speech_engine(self):
        """The on-Mac model the person chose, if it is not Whisper: loaded once, None when it is not installed or fails to load."""
        choice = self.chosen_speech()
        if choice != "parakeet-v3":
            return None
        if choice not in self.engines:
            self.engines[choice] = speech_models.load(choice)
            if self.engines[choice] is None:
                tracing.event("local_speech_failed", why=f"{choice} is not installed or could not load")
        return self.engines[choice]

    def live_parakeet(self):
        """Parakeet for live commands, when the person chose it for them and it is installed (the same loaded copy as the main model)."""
        if self.get_settings().get("live_engine") != "parakeet":
            return None
        if "parakeet-v3" not in self.engines:
            self.engines["parakeet-v3"] = speech_models.load("parakeet-v3")
        return self.engines["parakeet-v3"]

    def main_whisper(self):
        return self.whisper_for("base" if self.chosen_speech() == "whisper-base" else "small")

    def live_command(self, text: str, key: str | None) -> str | None:
        """One command heard in live mode ("open slack"). Runs it when the fast path is sure of it (open or switch to an app, the app
        named exactly) and returns the app; None hands the words to the agent after the key is let go."""
        found = orchestrate.live_route(text, key, self.state["confirm"], is_explanation_request)
        if found is None:
            return None
        self.act("open_app", {"name": found.app})
        if not self.get_settings().get("tried"):   # a live command is a first request too: the welcome window's last step ticks
            from cornet.settings import load_settings, save_settings
            save_settings({**load_settings(), "tried": True})
        tracing.event("live_phrase", text=text, handled=True, op=found.op, app=found.app, ms=found.ms)
        return found.app

    def live_session(self, settings: dict) -> tuple[str, str | None]:
        """Hold the talk key and speak commands one after another: what you say is transcribed continuously, each "open ..." that is
        complete and sure runs at once and is cut out of what is being listened to, so you can go straight on. What was not a simple
        command comes back as one request for the agent once the key is let go. Developer builds only."""
        tracing.configure(settings.get("trace", ""))
        tracing.start("live commands")
        key = self.jev_key()
        forced = settings.get("language", "auto")
        apps = fastpath.app_names()
        engine = settings.get("live_engine", "auto")
        if engine == "parakeet" and self.live_parakeet() is None:   # chosen but not downloaded (or it would not load): the usual engine hears instead
            tracing.event("live_fallback", why="Parakeet is not installed")
            engine = "auto"
        spanish_now = forced == "es" or (engine == "auto" and forced == "auto" and self.state.get("lang") == "es")   # the last request was in Spanish
        if engine == "moonshine" or (engine == "auto" and not spanish_now and forced in ("auto", "en")):   # Moonshine streams English as it is said; Spanish (and any failure) uses Whisper, further down
            try:
                from cornet.voice import live
                commands = live.LiveCommands(apps, lambda text: (lambda done: (done and self.hear(f"{text}  \u2192  {done}"), done)[1])(self.live_command(text, key)))
                kept: dict = {}
                if not record_moonshine(self.events, self.state["mic"], commands, self.caption, kept):
                    return "", None
                text = commands.finish()
                if commands.opened:
                    self.state["live_done"] = commands.opened
                elif text.strip() and kept.get("chunks"):
                    # Nothing was run live: the whole recording is one request for the agent. The live reader is fast but rough (names, rare
                    # words); the same recording read once more by the main speech model is what the agent should get.
                    try:
                        audio = resample(np.concatenate(kept["chunks"]), kept["rate"])
                        better, heard = self.listener.transcribe(audio, forced)
                        tracing.event("live_refined", live=text, refined=better, language=heard)
                        if better.strip():
                            return better, (heard if heard in ("en", "es") else "en")
                    except Exception as problem:   # the live text is still a request
                        log_exception("live refine")
                        tracing.event("live_refine_failed", why=f"{type(problem).__name__}: {problem}"[:100])
                spanish = re.search(r"[¿¡ñáéíóú]|\b(abre|cierra|puedes|por favor)\b", text.lower())
                return text, ("es" if spanish else "en")
            except Exception as problem:   # no model, no network for the first download, a library problem: Whisper reads it instead
                log_exception("moonshine")
                tracing.event("live_fallback", why=f"{type(problem).__name__}: {problem}"[:120])
        opened, leftovers, last_seen = [], [], {"text": None}

        def step(window: np.ndarray, final: bool) -> float:
            started = time.monotonic()
            words = self.listener.words(window, forced)
            tracing.event("live_step", window_s=round(len(window) / 16000, 1), decode_ms=round((time.monotonic() - started) * 1000), words=len(words), final=final)
            if not words:
                return 0.0
            if not final:
                self.hear(" ".join(w for w, _, _ in words))   # what is being heard, as it comes
            ready, before = fastpath.commands_ready(words, len(window) / 16000, final, apps)
            if not fastpath.split_commands(words):
                if final:
                    leftovers.append(" ".join(w for w, _, _ in words))
                return words[-1][2] if final else 0.0
            any_done = False
            for text, _ in ready:
                done = self.live_command(text, key)
                if done:
                    any_done = True
                    leftovers.clear()   # what was heard before an understood command is dropped
                    opened.append(done)
                    self.hear(f"{text}  \u2192  {done}")
                else:
                    leftovers.append(text)
            if ready and not any_done and any(fastpath.norm(w).strip(" .,!?") not in GREETING_WORDS for w in before):
                leftovers.insert(0, " ".join(before))   # something said before the first command goes to the agent
            return ready[-1][1] + 0.05 if ready else 0.0
        ok = record_stream(self.events, self.state["mic"], step)
        if opened:
            self.state["live_done"] = opened
        if not ok:
            return "", None
        text = " ".join(leftovers).strip()
        if fastpath.norm(text).strip(" .!?,") in FILLER:   # Whisper invents "Thank you." from silence
            text = ""
        spanish = re.search(r"[¿¡ñáéíóú]|\b(abre|cierra|puedes|por favor|el|la|los)\b", text.lower())
        return text, ("es" if spanish else "en")
