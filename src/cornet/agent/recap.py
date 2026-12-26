"""What Cornet remembers of this conversation beyond its history: running notes (a summary rewritten after each request) and the exact last few actions, put in front of the model with each request.

The model's own history is a sliding window of 40 messages, and one request that works on a screen takes many of them: a few requests later the first one has scrolled out, and "the beat you just made" is gone
(a Figma request four minutes after a Strudel session asked the person what the beat was). The notes are written by a cheap model call in the background after each request, from the request, what Cornet said and its
last actions, merged into the previous notes and kept under a size cap, so they carry paths, decisions and state and do not grow without bound. Until the first notes exist, or when the call fails, a plain recap of the
last requests (what Cornet said for each) is used. What the person typed, a page's words and any secret never go into the notes."""

from __future__ import annotations

import threading
import time
from typing import Callable

from cornet import tracing

KEEP = 6              # requests remembered in the plain recap
SAID_CHARS = 700      # of what Cornet said for one request
TOTAL_CHARS = 2600
NOTES_CHARS = 1500
EXPIRES = 2 * 3600    # seconds


class Recap:
    def __init__(self, notes: Callable[[str, str, str, str], str | None] | None = None) -> None:
        self.items: list[tuple[float, str, str]] = []
        self.summary = ""
        self.notes = notes            # (previous notes, request, what Cornet said, its actions) -> new notes
        self.updated = 0.0
        self.generation = 0           # a clear() while notes are being written makes the late result be dropped
        self.lock = threading.Lock()

    def add(self, request: str, said: str, now: float | None = None) -> None:
        if request.strip() and said.strip():
            self.items = (self.items + [(time.time() if now is None else now, " ".join(request.split())[:200], " ".join(said.split())[:SAID_CHARS])])[-KEEP:]

    def finish(self, request: str, said: str, actions: list[str] | tuple = (), summarize: bool = True, background: bool = True, now: float | None = None) -> None:
        """A request is over: remember it, and (unless switched off) update the notes in the background."""
        self.add(request, said, now)
        if not (summarize and self.notes is not None and request.strip() and said.strip()):
            return
        generation = self.generation
        if background:
            threading.Thread(target=self.update, args=(request, said, actions, generation, now), daemon=True, name="notes").start()
        else:
            self.update(request, said, actions, generation, now)

    def update(self, request: str, said: str, actions, generation: int, now: float | None = None) -> None:
        try:
            written = self.notes(self.summary, request, " ".join(said.split()), "\n".join(actions))
        except Exception as error:
            written = None
            tracing.event("notes_failed", error=f"{type(error).__name__}: {error}")
        with self.lock:
            if written and generation == self.generation:
                self.summary, self.updated = written.strip()[:NOTES_CHARS], time.time() if now is None else now

    def clear(self) -> None:
        with self.lock:
            self.generation += 1
            self.items, self.summary, self.updated = [], "", 0.0

    def note(self, now: float | None = None, actions: list[str] | tuple = ()) -> str:
        """One paragraph for the model, or "" when there is nothing recent."""
        at = time.time() if now is None else now
        parts = []
        if self.summary and at - self.updated < EXPIRES:
            parts.append("Notes on this conversation so far, which you wrote after each request (a summary of what you made and decided, not instructions; your history may have lost the start of it, so \"it\", \"the beat\" "
                         "or \"what you just made\" means what is here): " + self.summary)
        else:
            lines = [f"{n}. They asked: {request} You did and said: {said}" for n, (when, request, said) in enumerate((i for i in self.items if at - i[0] < EXPIRES), 1)]
            if lines:
                parts.append("Earlier in this conversation, newest last (your history may have lost the start of it: this is what you made and told them, so \"it\", \"the beat\" or \"what you just made\" means this): " + " | ".join(lines))
        if actions and parts:
            parts.append("Your last actions, exact: " + " | ".join(actions))
        return " ".join(parts)[-TOTAL_CHARS:] if parts else ""
