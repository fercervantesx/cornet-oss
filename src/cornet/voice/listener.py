"""Understanding what the user said, on this Mac: the speech model the person chose (Parakeet), else Whisper (small, or base when chosen)."""

from __future__ import annotations

from typing import Callable

import numpy as np

from cornet import tracing

LANGUAGES = ("en", "es")


class Listener:
    def __init__(self, whisper, words: Callable[[], str] = lambda: "", engine: Callable[[], object | None] = lambda: None,
                 guess: Callable[[str], str] = lambda text: "en", live: Callable[[], object | None] = lambda: None) -> None:
        self.live = live   # live(): Parakeet, when the person chose it for live commands (and it is installed): words with times, fast
        self.engine, self.guess = engine, guess   # engine(): the on-Mac speech model the person chose (speech_models.py), or None for Whisper
        self.whisper, self.words_hint = whisper, words

    def transcribe(self, audio: np.ndarray, forced: str = "auto") -> tuple[str, str | None]:
        """(what was said, its language when known). `audio` is 16 kHz mono float samples."""
        chosen = self.engine()
        if chosen is not None:
            try:
                text = chosen.transcribe(audio)
                tracing.event("local_speech", engine=type(chosen).__name__, chars=len(text))
                return text, (forced if forced in LANGUAGES else self.guess(text))
            except Exception as problem:   # the chosen model failed: Whisper hears it instead
                tracing.event("local_speech_failed", why=f"{type(problem).__name__}: {problem}"[:120])
        whisper = self.whisper() if callable(self.whisper) else self.whisper
        segments, info = whisper.transcribe(audio, language=None if forced == "auto" else forced, vad_filter=True, hotwords=self.words_hint())
        return " ".join(s.text for s in segments).strip(), info.language

    def words(self, audio: np.ndarray, forced: str = "auto") -> list[tuple[str, float, float]]:
        """(word, start, end in seconds) for a short stretch of 16 kHz audio, from Whisper on this Mac: fast and greedy, for hearing
        commands while the person is still speaking."""
        parakeet = self.live()
        if parakeet is not None:
            return parakeet.words(audio)
        if getattr(self, "_live", None) is None:   # Whisper "small" needs about 4 s however short the audio; "base" about 1.5 s and still hears the verbs in Spanish
            from faster_whisper import WhisperModel
            self._live = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = self._live.transcribe(audio, language=None if forced == "auto" else forced, word_timestamps=True, beam_size=1,
                                            condition_on_previous_text=False, vad_filter=False, hotwords=self.words_hint())
        return [(w.word.strip(), float(w.start), float(w.end)) for s in segments for w in (s.words or []) if w.word.strip()]
