"""Sentences spoken one after another on their own thread, so the agent can go on (point, look) while one is being heard."""

from __future__ import annotations

import queue
import threading
from typing import Callable


class SpeechQueue:
    def __init__(self, speak_one: Callable[[str, str, Callable], None], interrupted: Callable[[], bool],
                 on_speaking: Callable[[], None], on_error: Callable[[str], None]):
        self.items: queue.Queue = queue.Queue()
        self.speak_one, self.interrupted, self.on_speaking, self.on_error = speak_one, interrupted, on_speaking, on_error
        threading.Thread(target=self._run, daemon=True, name="speaker").start()

    def put(self, text: str, lang: str, started: threading.Event) -> None:
        self.items.put((text, lang, started))

    def drain(self) -> None:
        """Waits until everything queued has been spoken (or dropped because of Esc)."""
        self.items.join()

    def _run(self) -> None:
        while True:
            text, lang, started = self.items.get()
            try:
                if not self.interrupted():   # Esc drops what is waiting
                    self.on_speaking()
                    self.speak_one(text, lang, started.set)
            except Exception as problem:   # one sentence failing must not end the speaker
                self.on_error(f"{type(problem).__name__}: {problem}")
            finally:
                started.set()
                self.items.task_done()
