"""Cornet's voice: macOS's own speech synthesizer (AVSpeechSynthesizer).

Offline, free, and nothing to license: it replaces Kokoro, whose phonemizer and espeak-ng are GPL. Speech is
rendered to samples (not spoken straight away), so Cornet can pace captions to the audio, play it on the output
device chosen in Settings, and send it to the phone on a call.

The best voices are not installed by default. Every user can add Enhanced and Premium voices under System Settings >
Accessibility > Spoken Content > System Voice > Manage Voices; this picks the best installed voice for the language.
"""

from __future__ import annotations

import re
import threading
import time

import numpy as np

# Cornet's language codes -> voice language tags, most wanted first (the first tag with an installed voice wins).
TAGS = {
    "en": ("en-US", "en-GB", "en"),
    "es": ("es-MX", "es-US", "es-ES", "es"),
}
SYNTH_TIMEOUT = 30.0   # seconds to wait for a sentence to be rendered
REFRESH_SECONDS = 30.0  # how stale the installed-voice list may get: a voice downloaded meanwhile is picked up
TIER = {1: "Basic", 2: "Enhanced", 3: "Premium"}
SETTINGS_PANE = "x-apple.systempreferences:com.apple.Accessibility-Settings.extension?SpokenContent"
# Only Apple's natural voices are used. Their identifiers start with com.apple.voice.; everything else on a Mac is a
# robotic "eloquence" voice or a joke voice from the 1990s (Albert, Bells, Zarvox, ...). Alex is the one old exception.
NATURAL_PREFIX = "com.apple.voice."
NATURAL_LEGACY = ("com.apple.speech.synthesis.voice.alex",)


def is_natural(voice) -> bool:
    identifier = voice.identifier().lower()
    return identifier.startswith(NATURAL_PREFIX) or identifier in NATURAL_LEGACY


def natural_voices(voices, language: str) -> list:
    """Every installed natural voice for 'en' or 'es', the ones Cornet would pick first at the top."""
    found = []
    for rank, tag in enumerate(TAGS[language]):
        for v in voices:
            if is_natural(v) and (v.language() == tag or (tag == language and v.language().startswith(language + "-"))):
                if v not in [seen for _, _, seen in found]:
                    found.append((rank, -v.quality(), v))
    return [v for _, _, v in sorted(found, key=lambda item: (item[0], item[1], item[2].name()))]


def label_for(voice) -> str:
    # What the Settings menu shows: "Paulina, Mexico: Basic" (the region is the part after the dash).
    region = voice.language().split("-", 1)[1] if "-" in voice.language() else voice.language()
    name = re.sub(r"\s*\((Enhanced|Premium)\)\s*$", "", voice.name())   # Apple already writes the tier into some names
    return f"{name} ({region}), {TIER.get(voice.quality(), 'Basic')}"


def pick_voice(voices, language: str, preferred: str = ""):
    """The voice to use for 'en' or 'es'. A voice the user chose wins while it is still installed; otherwise the
    best installed natural one: the closest region first, then the highest quality."""
    if preferred:
        for v in natural_voices(voices, language):
            if v.identifier() == preferred:
                return v
    for tag in TAGS[language]:
        matches = [v for v in voices
                   if is_natural(v)
                   and (v.language() == tag or (tag == language and v.language().startswith(language + "-")))]
        if matches:
            # quality: 1 default, 2 enhanced, 3 premium. The name breaks ties the same way every time.
            return sorted(matches, key=lambda v: (-v.quality(), v.name()))[0]
    return None


def installed_voices() -> list:
    from AVFoundation import AVSpeechSynthesisVoice
    return list(AVSpeechSynthesisVoice.speechVoices())


_previewer = None   # kept alive: a synthesizer that is released stops speaking


def preview(voice_identifier: str, text: str, volume: float = 1.0) -> bool:
    """Speaks a sample in a chosen voice. Asynchronous, so it is safe to call from the Settings window."""
    global _previewer
    from AVFoundation import AVSpeechSynthesisVoice, AVSpeechSynthesizer, AVSpeechUtterance
    voice = AVSpeechSynthesisVoice.voiceWithIdentifier_(voice_identifier)
    if voice is None:
        return False
    if _previewer is None:
        _previewer = AVSpeechSynthesizer.alloc().init()
    _previewer.stopSpeakingAtBoundary_(0)   # cut off an earlier sample (0 = immediately)
    utterance = AVSpeechUtterance.speechUtteranceWithString_(text)
    utterance.setVoice_(voice)
    utterance.setVolume_(volume)
    _previewer.speakUtterance_(utterance)
    return True


def pcm_to_samples(buffer) -> tuple[np.ndarray, float]:
    # One rendered chunk as mono float32. Chunks arrive as float32 or int16 depending on the voice.
    frames = int(buffer.frameLength())
    floats = buffer.floatChannelData()
    if floats is not None:
        samples = np.frombuffer(floats[0].as_buffer(frames), dtype=np.float32).copy()
    else:
        ints = buffer.int16ChannelData()[0]
        samples = np.frombuffer(ints.as_buffer(frames), dtype=np.int16).astype(np.float32) / 32768.0
    return samples, float(buffer.format().sampleRate())


class SystemVoice:
    """Renders text to (samples, sample_rate) with the best installed macOS voice."""

    def __init__(self) -> None:
        self._voices: list = []
        self._loaded_at = 0.0
        self._preferred: dict[str, str] = {}
        self._lock = threading.Lock()   # one sentence at a time: a synthesizer renders one utterance at once
        self.refresh()

    def refresh(self, force: bool = False) -> None:
        # Voices downloaded in System Settings while Cornet runs show up here without a restart.
        if force or time.monotonic() - self._loaded_at > REFRESH_SECONDS:
            self._voices = installed_voices()
            self._loaded_at = time.monotonic()

    def prefer(self, english: str = "", spanish: str = "") -> None:
        # The voices chosen in Settings, by identifier; an empty one means "the best installed".
        self._preferred = {"en": english or "", "es": spanish or ""}

    def voice_for(self, language: str):
        return pick_voice(self._voices, language, self._preferred.get(language, ""))

    def create(self, text: str, language: str) -> tuple[np.ndarray, int]:
        from AVFoundation import AVSpeechSynthesizer, AVSpeechUtterance
        voice = self.voice_for(language)
        if voice is None:
            raise RuntimeError(f"no macOS voice is installed for {language!r}: add one in System Settings > "
                               "Accessibility > Spoken Content")
        if not text.strip():
            return np.zeros(0, dtype=np.float32), 22050
        utterance = AVSpeechUtterance.speechUtteranceWithString_(text)
        utterance.setVoice_(voice)
        chunks: list[np.ndarray] = []
        rates: list[float] = []
        state = {"rate": 22050.0, "error": None}
        done = threading.Event()

        def on_buffer(buffer) -> None:
            try:
                if int(buffer.frameLength()) == 0:   # the empty buffer marks the end of the utterance
                    done.set()
                    return
                samples, state["rate"] = pcm_to_samples(buffer)
                chunks.append(samples)
                rates.append(state["rate"])
            except Exception as error:   # a callback must never raise into AVFoundation
                state["error"] = error
                done.set()

        with self._lock:
            synthesizer = AVSpeechSynthesizer.alloc().init()
            synthesizer.writeUtterance_toBufferCallback_(utterance, on_buffer)
            if not done.wait(SYNTH_TIMEOUT):
                raise RuntimeError("the macOS voice did not finish speaking in time")
        if state["error"] is not None:
            raise RuntimeError(f"could not read the macOS voice's audio: {state['error']}")
        if len(set(rates)) > 1:   # buffers of one utterance at different rates would play at the wrong pitch and crackle: bring them to the first rate
            chunks = [c if r == rates[0] else np.interp(np.linspace(0, len(c) - 1, max(1, round(len(c) * rates[0] / r))), np.arange(len(c)), c).astype(np.float32)
                      for c, r in zip(chunks, rates)]
            state["rate"] = rates[0]
        audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        return audio, int(state["rate"])
