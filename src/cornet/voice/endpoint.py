"""Finds where one spoken request ends in a live stream of microphone audio.

A phone on a call streams PCM16 chunks; this decides when the speaker has finished (speech was heard, then
`silence_end` seconds of no speech) and hands back the whole utterance for Whisper. Speech is judged by the
Silero voice-activity model that faster-whisper already ships, so a fan or traffic does not count as talking the
way a plain volume threshold would.

Time is counted in samples, never by the clock, so network jitter cannot change what is decided.
"""

from __future__ import annotations

import functools

import numpy as np

SAMPLE_RATE = 16000
WINDOW = 512               # samples per voice decision (32 ms); the Silero model's input size
SPEECH_PROBABILITY = 0.5   # a window above this is speech
START_WINDOWS = 6          # this many speech windows in a row (about 0.2 s) count as someone talking, not a click
CONTEXT_WINDOWS = 48       # about 1.5 s of earlier audio re-read with every new batch, so the model has its context
BATCH_WINDOWS = 6          # new windows needed before the model runs again (about 0.2 s of audio)
PREROLL_SECONDS = 1.5      # audio kept from before speech was recognized, so the first word is not clipped
TAIL_SECONDS = 0.4         # silence kept after the last word
MAX_UTTERANCE_SECONDS = 60.0


@functools.lru_cache(maxsize=1)
def load_vad():
    from faster_whisper.vad import get_vad_model
    return get_vad_model()  # one model session, shared: it only reads


def to_16k(samples: np.ndarray, rate: int) -> np.ndarray:
    # Linear resampling is enough for voice detection and for Whisper.
    if rate == SAMPLE_RATE or samples.size == 0:
        return samples
    n = max(1, int(round(len(samples) * SAMPLE_RATE / rate)))
    return np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples).astype(np.float32)


class Endpointer:
    """Feed it chunks; it returns the finished utterance (float32, 16 kHz) once the speaker stops."""

    def __init__(self, silence_end: float, rate: int = SAMPLE_RATE, vad=None) -> None:
        self.silence_end = silence_end
        self.rate = rate
        self.vad = vad or load_vad()     # callable: 1-D float32 array (multiple of WINDOW) -> probability per window
        self.reset()

    def reset(self) -> None:
        self.audio = np.zeros(0, dtype=np.float32)
        self.judged = 0          # samples at the start of the buffer that the model has already scored
        self.in_a_row = 0        # consecutive speech windows
        self.heard = False       # someone is talking (or was, in this utterance)
        self.last_speech = 0     # sample index just past the last speech window

    def feed(self, pcm16: bytes) -> np.ndarray | None:
        chunk = np.frombuffer(pcm16[: len(pcm16) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
        self.audio = np.concatenate([self.audio, to_16k(chunk, self.rate)])
        whole = len(self.audio) // WINDOW
        first_new = self.judged // WINDOW
        if whole - first_new < BATCH_WINDOWS:
            return None
        context = min(CONTEXT_WINDOWS, first_new)
        segment = self.audio[(first_new - context) * WINDOW: whole * WINDOW]
        probabilities = np.asarray(self.vad(segment)).reshape(-1)[context:]
        for offset, probability in enumerate(probabilities):
            if probability >= SPEECH_PROBABILITY:
                self.in_a_row += 1
                if self.in_a_row >= START_WINDOWS:
                    self.heard = True
                if self.heard:
                    self.last_speech = (first_new + offset + 1) * WINDOW
            else:
                self.in_a_row = 0
        self.judged = whole * WINDOW
        quiet = (self.judged - self.last_speech) / SAMPLE_RATE
        if self.heard and quiet >= self.silence_end:
            return self.finish()
        if len(self.audio) / SAMPLE_RATE >= MAX_UTTERANCE_SECONDS:
            return self.finish() if self.heard else self.drop_old(0)
        if not self.heard:
            self.drop_old(int(PREROLL_SECONDS * SAMPLE_RATE))
        return None

    def drop_old(self, keep: int) -> None:
        # Nobody has spoken yet: remember only the last moments, so waiting costs no memory.
        drop = min(max(0, len(self.audio) - keep), self.judged) // WINDOW * WINDOW  # never past what was scored
        self.audio = self.audio[drop:]
        self.judged -= drop
        self.last_speech = max(0, self.last_speech - drop)
        return None

    def finish(self) -> np.ndarray:
        end = min(len(self.audio), self.last_speech + int(TAIL_SECONDS * SAMPLE_RATE))
        utterance = self.audio[:end].copy()
        self.reset()
        return utterance
