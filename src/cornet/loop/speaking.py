"""Speaking one sentence: markdown taken out, captions paged in step with the audio, the waveform fed; and guessing the language of
typed text."""

import re
from collections.abc import Callable

import numpy as np

from cornet import tracing
from cornet.loop.state import INTERRUPT
from cornet.voice import level, playback


VOICES = ("en", "es")  # the languages Cornet speaks; voice/system_voice.py picks the macOS voice for each
PAGE_CHARS = 80  # about two lines in the overlay


def pages(text: str) -> list[str]:
    # Split text into caption pages of about two overlay lines each.
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > PAGE_CHARS:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(line)
    return out


SPANISH_WORDS = {"hola", "gracias", "por", "favor", "abre", "abrir", "cierra", "puedes", "puedo", "qué", "que", "cómo",
                 "como", "dónde", "donde", "el", "la", "los", "las", "una", "un", "con", "para", "esto", "esta", "quiero",
                 "necesito", "busca", "muéstrame", "dime", "ayuda", "pantalla"}


def guess_language(text: str) -> str:
    # Typed text has no recording for Whisper to listen to, so the language is guessed from the words: Spanish when
    # it has Spanish punctuation or letters or a few common Spanish words, English otherwise.
    if any(ch in text for ch in "¿¡ñáéíóúü"):
        return "es"
    words = re.findall(r"[a-záéíóúüñ]+", text.lower())
    return "es" if sum(word in SPANISH_WORDS for word in words) >= 2 or (len(words) == 1 and words[0] in SPANISH_WORDS) else "en"


def strip_markdown(text: str, keep_structure: bool = False) -> str:
    # Safety net for models that ignore the style rules: remove formatting the speech engine would read aloud.
    # keep_structure is for text that is shown, not spoken: paragraph breaks and list lines stay.
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)  # code blocks
    text = re.sub(r"`([^`]*)`", r"\1", text)  # inline code
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # [label](link) -> label
    if keep_structure:
        text = re.sub(r"(?m)^\s*(?:#{1,6}|>+)\s*", "", text)  # headings and quotes lose their marks; bullets and numbers stay
        text = re.sub(r"[*_]+", " ", text)  # emphasis markers
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" ?\n ?", "\n", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()
    text = re.sub(r"(?m)^\s*(?:#{1,6}|>+|[-+]|\d+[.)])\s*", "", text)  # headings, quotes, bullets, items
    text = re.sub(r"[*_]+", " ", text)  # emphasis markers; stray > and # in text are kept
    return re.sub(r"\s+", " ", text).strip()


def speak(text: str, tts, lang: str, on_caption: Callable[[str], None], on_start: Callable[[], None] = lambda: None) -> None:
    """Speaks `text`. `on_start` is called the moment the sound begins (or at once if nothing will be spoken), so a pointer can fly
    while the sentence is heard."""
    try:
        _speak(text, tts, lang, on_caption, on_start)
    finally:
        on_start()   # also when nothing was spoken or it failed: whoever waits for the start must never hang


def _speak(text: str, tts, lang: str, on_caption: Callable[[str], None], on_start: Callable[[], None]) -> None:
    text = strip_markdown(text)
    if not text or INTERRUPT.is_set():
        return
    samples, rate = tts.create(text, lang)
    # Captions advance through the pages in proportion to characters, across the whole audio.
    shown = pages(text)
    weights = [len(page) + 1 for page in shown]
    duration = max(len(samples) / rate, 0.1)
    state = {"current": -1}

    def on_piece(piece: np.ndarray, fraction: float) -> None:
        level.push(piece)   # the waveform follows what is going out now
        target = fraction * sum(weights)
        index, passed = 0, 0
        while index < len(weights) - 1 and passed + weights[index] <= target:
            passed += weights[index]
            index += 1
        if index != state["current"]:
            state["current"] = index
            on_caption(shown[index])
    try:
        stats = playback.play(samples, rate, PLAYBACK["device"], INTERRUPT.is_set, on_start, on_piece)
        tracing.event("spoke", **stats)
    finally:
        level.reset()


PLAYBACK = {"device": None}  # the output device for speech, set from settings at the start of each turn
