"""Plays one spoken sentence. Speech used to go out through sd.play, whose audio callback is Python code: every few milliseconds the sound card
asks for more samples and the callback needs the interpreter's lock, so any other thread holding it (a speech decode, tracing, JSON) makes
the card run dry and the voice crackles. Here the samples are handed over with blocking writes (PortAudio copies them in with the lock released) through a
generous buffer, peaks are limited, the start and end are faded by a few milliseconds, and any underrun is counted and traced, so a
crackle leaves evidence."""

from __future__ import annotations

import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd

from cornet import tracing

FADE_SECONDS = 0.006
PEAK = 0.98
PIECE_SECONDS = 1 / 30   # the unit of a write: also how often the waveform and captions are told what is playing

IDLE_SECONDS = 20   # the stream stays open this long after the last sentence: closing a device is what makes the speaker pop
TAIL_SECONDS = 0.15

_playing = False
_stream = None
_key = None
_idle: threading.Timer | None = None
_lock = threading.RLock()   # one sentence at a time, and the stream is not closed under a sentence


def active() -> bool:
    """True while a sentence is being played."""
    return _playing


def close() -> None:
    """Closes the output stream (idle timeout, device refresh, quit). Safe to call any time."""
    global _stream, _key, _idle
    with _lock:
        if _idle is not None:
            _idle.cancel()
            _idle = None
        stream, _stream, _key = _stream, None, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass


def _open(rate: int, device):
    global _stream, _key
    key = (rate, str(device))
    if _stream is not None and _key == key and _stream.active:
        return _stream
    close()
    _stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", device=device, latency="high")
    _stream.start()
    _key = key
    return _stream


def _after_sentence() -> None:
    global _idle
    if _idle is not None:
        _idle.cancel()
    _idle = threading.Timer(IDLE_SECONDS, close)
    _idle.daemon = True
    _idle.start()


def prepare(samples: np.ndarray, rate: int) -> np.ndarray:
    """Mono float32 within [-PEAK, PEAK] and faded in and out, so nothing clips and the first and last sample are not a click."""
    out = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1).copy()
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > PEAK:
        out *= PEAK / peak
    n = min(int(rate * FADE_SECONDS), out.size // 2)
    if n:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        out[:n] *= ramp
        out[-n:] *= ramp[::-1]
    return out


def play(samples: np.ndarray, rate: int, device, interrupted: Callable[[], bool], on_start: Callable[[], None],
         on_piece: Callable[[np.ndarray, float], None]) -> dict:
    """Blocks until the audio has been heard (or `interrupted`). `on_piece(piece, fraction_played)` is called for each 1/30 s as it is queued.
    Returns {"underruns": n, "seconds": s, "peak": p, "rate": r, "device": d}."""
    global _playing
    audio = prepare(samples, rate)
    stats = {"underruns": 0, "seconds": round(len(audio) / rate, 2), "peak": round(float(np.max(np.abs(samples))) if len(samples) else 0.0, 2),
             "rate": rate, "device": str(device)}
    if not audio.size:
        return stats
    piece = max(1, int(rate * PIECE_SECONDS))
    with _lock:
        _playing = True
        try:
            stream = _open(rate, device)
            on_start()
            for i in range(0, len(audio), piece):
                if interrupted():
                    close()   # an aborted stream cannot be reused
                    return stats
                chunk = audio[i:i + piece]
                on_piece(chunk, i / len(audio))
                ran_dry = stream.write(chunk.reshape(-1, 1))   # True: the card ran out of samples before this write
                if ran_dry and i:   # the first write after a pause always reports it: the open stream was only playing silence
                    stats["underruns"] += 1
            stream.write(np.zeros((int(rate * TAIL_SECONDS), 1), dtype=np.float32))   # silence after the voice; the stream itself stays open
        except Exception:
            close()
            raise
        finally:
            _playing = False
            _after_sentence()
    if stats["underruns"]:
        tracing.event("playback_underruns", **stats)
    return stats
