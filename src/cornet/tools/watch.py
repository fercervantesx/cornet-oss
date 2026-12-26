"""Waiting for something on the screen to finish, without the model: the screen is read every few seconds (OCR and a small picture of it) and the
model is only asked again when what it waits for has happened, or the time is up."""

import io
import time

import numpy as np
from PIL import Image

from cornet.agent.observe import thumbnail
from cornet.tools import ocr

EVERY = 3.0          # seconds between two looks
STILL_FOR = 4.0      # seconds the screen must not change to count as finished
CHANGED = 0.002      # the share of the picture that may differ and still be "not changed" (a blinking cursor, a clock)
MAX_SECONDS = 180


def watch(screen, text: str = "", gone: bool = False, still: bool = False, seconds: int = 60, stopped=lambda: False,
          sleep=time.sleep, clock=time.monotonic, progress=lambda note: None) -> str:
    """What happened: the words appeared (or went), the screen stopped changing, or the time ran out. `screen()` returns a JPEG."""
    seconds = max(5, min(int(seconds), MAX_SECONDS))
    started = clock()
    last, quiet_since = None, None
    while not stopped():
        jpeg = screen()
        if text:
            hits = ocr.find(jpeg, text, 1)
            if bool(hits) != gone:
                return f"done after {round(clock() - started)} s: " + (f"{text!r} is on the screen ({hits[0][0]!r})" if hits else f"{text!r} is no longer on the screen")
        if still:
            now = thumbnail(Image.open(io.BytesIO(jpeg)))
            if last is not None and (np.abs(now - last) > 24).mean() < CHANGED:
                quiet_since = quiet_since if quiet_since is not None else clock()
                if clock() - quiet_since >= STILL_FOR:
                    return f"done after {round(clock() - started)} s: the screen has stopped changing"
            else:
                quiet_since = None
            last = now
        if clock() - started >= seconds:
            what = (f"{text!r} is still {'on' if gone else 'not on'} the screen" if text else "the screen is still changing")
            return f"not done after {seconds} s: {what}. Wait again, or look and decide what to do."
        progress(f"Waiting ({round(clock() - started)} s)")
        sleep(EVERY)
    return "stopped: the person pressed Esc"
