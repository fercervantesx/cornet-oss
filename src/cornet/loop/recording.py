"""Listening after the talk key: one request until a pause (record), live mode with Whisper windows (record_stream) or Moonshine
(record_moonshine), and the words Whisper should prefer. They read the loop's key events and stop on INTERRUPT."""

import os
import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

from cornet.agent import exclusions
from cornet.agent.core import installed_apps
from cornet.loop.state import INTERRUPT
from cornet.voice import level
from cornet.voice.audio_devices import SILENCE_RMS, open_input, resample, usable_input


DEFAULT_SILENCE_END = 1.5  # seconds of quiet after speech that end the listening; Settings can change it
NO_SPEECH_WAIT = 8.0       # seconds to wait for the first word before giving up
MAX_RECORD = 60.0          # longest single request
SPOKEN_NAMES = ["Cornet", "Strudel", "Figma Slides", "Figma", "Langfuse", "Google Chrome", "Chrome", "Safari", "Outlook", "Vercel", "Slack", "Notion", "Claude",
                "Xcode", "Terminal", "Spotify", "Finder", "System Settings"]   # names a small speech model otherwise spells wrong


def hotwords() -> str:
    """Words Whisper should prefer when it is unsure: product names and the apps installed on this Mac (kept short, it is a hint).
    Excluded apps are left out each time it is asked: the list of installed apps is read once, the exclusions can change."""
    names = [n for n in dict.fromkeys([*SPOKEN_NAMES, *installed_apps()]) if not exclusions.blocked(n)]
    return ", ".join(names)[:700]


def record(events: queue.Queue, mic: str | None, silence_end: float = DEFAULT_SILENCE_END, hold: bool = False) -> np.ndarray | None:
    # Called after the talk key was pressed. Listens until the speaker pauses for silence_end seconds, until the
    # key is pressed again, or at the length cap. Returns None when Esc (or the request key) cancelled it.
    # hold=True is push-to-talk: it listens until the key is let go ("up"), whatever the pauses, up to the length cap.
    chunks = []
    stream, rate = open_input(usable_input(mic),
                              lambda indata, *_: (chunks.append(indata.copy()), level.push(indata)))
    heard, quiet_since, began, cancel_pending, cancelled = False, None, time.monotonic(), False, False
    while True:
        try:
            event = events.get(timeout=0.1)
        except queue.Empty:
            event = None
        now = time.monotonic()
        if event == "up" and hold:   # the talk key was let go: that is all
            break
        if event == "down":  # a second press means "that is all"; its INTERRUPT must not cancel the turn
            INTERRUPT.clear()
            break
        if event in ("request", "followup"):
            events.put(event)  # another flow was asked for: stop listening and let the loop handle it
            cancelled = True
            break
        if INTERRUPT.is_set():
            # Esc, or the first half of a second press (INTERRUPT is set a moment before "down" arrives).
            if cancel_pending:
                cancelled = True
                break
            cancel_pending = True
            continue
        if not chunks:
            continue
        tail, frames = [], 0
        for chunk in reversed(chunks):  # the last fifth of a second of audio
            tail.append(chunk)
            frames += len(chunk)
            if frames >= rate // 5:
                break
        if float(np.sqrt(np.mean(np.concatenate(tail) ** 2))) >= SILENCE_RMS:
            heard, quiet_since = True, None
        else:
            quiet_since = quiet_since or now
            if heard and not hold and now - quiet_since >= silence_end:
                break
        if (not heard and not hold and now - began > NO_SPEECH_WAIT) or now - began > MAX_RECORD:
            break
    stream.stop()
    stream.close()
    level.reset()
    if cancelled:
        return None
    return resample(np.concatenate(chunks)[:, 0], rate) if chunks else np.zeros(0, dtype="float32")


FILLER = {"you", "thank you", "thanks", "thanks for watching", "bye", "gracias", "okay", "ok", "uh", "um", "hmm", "mm"}   # not commands
GREETING_WORDS = {"hey", "hi", "hello", "cornet", "ok", "okay", "oye", "hola", "please", "por", "favor", "and", "then", "y", "luego", "the"}
STREAM_MIN = 0.4      # seconds of new speech before the first look at it
STREAM_WINDOW = 12.0  # a stretch that long with no command in it is let go


def record_stream(events: queue.Queue, mic: str | None, step: Callable[[np.ndarray, bool], float]) -> bool:
    """Live mode: listens while the talk key is held and calls step(window, final) over and over with the audio not yet used (16 kHz
    mono), without waiting for pauses. step returns how many seconds from the start of the window it used up (a command was found
    there); that audio is dropped, so the person can go straight on to the next command. The last call has final=True, when the key
    is let go. Returns False when Esc (or another flow) cancelled it."""
    chunks: list = []
    stream, rate = open_input(usable_input(mic), lambda indata, *_: (chunks.append(indata.copy()), level.push(indata)))
    began, cancelled, released = time.monotonic(), False, False
    heard_until = 0   # samples already looked at without finding a command: not decoded again until more audio arrives
    while True:
        try:
            event = events.get(timeout=0.05)
        except queue.Empty:
            event = None
        if event == "up":
            released = True
        elif event in ("request", "followup"):
            events.put(event)
            cancelled = True
            break
        if INTERRUPT.is_set():
            cancelled = True
            break
        if time.monotonic() - began > MAX_RECORD:
            released = True
        data = np.concatenate(chunks)[:, 0] if chunks else np.zeros(0, dtype="float32")
        if len(data) - heard_until >= rate * STREAM_MIN or (released and len(data) > 0):
            if released or float(np.sqrt(np.mean(data[-rate:] ** 2))) >= SILENCE_RMS:   # nothing but quiet in the last second: not worth decoding
                used = step(resample(data, rate), released)
                heard_until = len(data)
                if used:
                    cut = min(len(data), int(used * rate))
                    data, heard_until = data[cut:], max(0, heard_until - cut)
                    chunks[:] = [data.reshape(-1, 1)]
                elif len(data) > rate * STREAM_WINDOW:   # a long stretch with no command: let the oldest half go
                    data, heard_until = data[len(data) // 2:], max(0, heard_until - len(data) // 2)
                    chunks[:] = [data.reshape(-1, 1)]
        if released:
            break
    stream.stop()
    stream.close()
    level.reset()
    return not cancelled


_MOON: dict = {}
_MOON_LOCK = threading.Lock()   # the warm-up thread and a first live session must not download the model twice


def moonshine_model() -> tuple[str, object]:
    """The English streaming model of Moonshine (on this Mac). Downloaded on first use, about 270 MB."""
    with _MOON_LOCK:
        if "path" not in _MOON:
            import moonshine_voice
            _MOON["path"], _MOON["arch"] = moonshine_voice.get_model_for_language("en")
        return _MOON["path"], _MOON["arch"]


def record_moonshine(events: queue.Queue, mic: str | None, commands, show: Callable[[str], None], kept: dict | None = None) -> bool:
    """Live mode with Moonshine: the microphone streams into a recogniser that reports the text as it grows; `commands` (live.py) reads
    those updates and runs each command as it is complete. Ends when the talk key is let go. False when Esc (or another flow) cancelled."""
    from moonshine_voice import Transcriber, TranscriptEventListener
    path, arch = moonshine_model()
    transcriber = Transcriber(model_path=path, model_arch=arch, update_interval=0.25)
    updates: queue.Queue = queue.Queue()

    class Listener(TranscriptEventListener):
        def on_line_started(self, event): updates.put((event.line.line_id, event.line.text, False))
        def on_line_text_changed(self, event): updates.put((event.line.line_id, event.line.text, False))
        def on_line_completed(self, event): updates.put((event.line.line_id, event.line.text, True))
    transcriber.add_listener(Listener())
    audio: queue.Queue = queue.Queue()
    stream, rate = open_input(usable_input(mic), lambda indata, *_: (audio.put(indata[:, 0].copy()), level.push(indata)))
    if kept is not None:   # the recording itself, for a second and better reading of it once the key is let go
        kept.update(rate=rate, chunks=[])

    def pump(feed: bool = True) -> None:
        while feed and not audio.empty():
            chunk = audio.get_nowait()
            if kept is not None:
                kept["chunks"].append(chunk)
            transcriber.add_audio(chunk.tolist(), rate)
        while not updates.empty():
            line_id, text, done = updates.get_nowait()
            if text:
                show(text)
            commands.update(line_id, text, done)
        commands.tick()
    transcriber.start()
    began, cancelled, released = time.monotonic(), False, False

    def close_input() -> None:
        try:
            stream.stop()
            stream.close()
        finally:
            level.reset()
    try:
        while not released:
            try:
                event = events.get(timeout=0.03)
            except queue.Empty:
                event = None
            if event == "up":
                released = True
            elif event in ("request", "followup"):
                events.put(event)
                cancelled = True
                break
            if INTERRUPT.is_set():
                cancelled = True
                break
            if time.monotonic() - began > MAX_RECORD:
                released = True
            pump()
        close_input()
        if not cancelled:
            pump()
            transcriber.stop()   # ends the line being spoken: its final text arrives as a completed update
            for _ in range(30):
                time.sleep(0.03)
                pump(feed=False)   # nothing more can be added after stop: only the last text to read
    finally:
        close_input()   # a failure anywhere above must not leave the microphone open and its callback filling memory
    return not cancelled


def whisper_cached(size: str) -> bool:
    """Has this Whisper model been downloaded to this Mac already? (faster-whisper keeps it in the Hugging Face cache.)"""
    home = Path(os.environ.get("HF_HOME") or Path.home() / ".cache/huggingface")
    snapshots = home / "hub" / f"models--Systran--faster-whisper-{size}" / "snapshots"
    return snapshots.is_dir() and any((d / "model.bin").exists() for d in snapshots.iterdir())
