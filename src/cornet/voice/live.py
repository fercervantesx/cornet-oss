"""Live commands: the logic that turns a running transcript into actions while the talk key is still held.

The speech recogniser (Moonshine, on this Mac, streaming) reports lines of text that grow and get corrected as the person speaks.
This class reads those updates. Each command in a line ("open slack", "switch to chrome") runs as soon as it is complete: followed by
another command, or settled (its text has stopped changing for IDLE seconds), or the line has ended. A command that names no single app
yet is waited for, since the name may still be coming. It is never run twice, and what is not a simple command is kept for the agent.
No audio and no model in here, so it can be tested with a clock and a list of updates.
"""

from __future__ import annotations

import time
from typing import Callable

from cornet.agent import fastpath

IDLE = 0.5   # seconds without a change to the text before the last command is taken as said
STABLE = 0.25   # seconds a command inside the line must read the same before it runs: the recogniser revises its guesses at first
FILLER = {"you", "thank you", "thanks", "thanks for watching", "bye", "gracias", "okay", "ok", "uh", "um", "hmm", "mm", "oh"}
GREETING = {"hey", "hi", "hello", "cornet", "ok", "okay", "oye", "hola", "please", "por", "favor", "and", "then", "y", "luego", "the", "oh"}


def _same(text: str) -> str:
    return " ".join(fastpath.norm(text).replace(".", " ").replace(",", " ").replace("!", " ").replace("?", " ").split())


class LiveCommands:
    def __init__(self, apps: dict[str, set[str]], run: Callable[[str], str | None], now: Callable[[], float] = time.monotonic) -> None:
        self.apps, self.run, self.now = apps, run, now   # run(text) -> what it did (an app name), or None: not for us, the agent gets it
        self.lines: dict[int, dict] = {}
        self.opened: list[str] = []

    def _drop_before(self, line: dict) -> None:
        """A command was understood: everything heard before it (stray or misheard words, earlier lines) is dropped, not kept for the agent."""
        for earlier in self.lines.values():
            earlier["left"].clear()
            if earlier is line:
                break

    def update(self, line_id: int, text: str, completed: bool = False) -> None:
        line = self.lines.setdefault(line_id, {"text": "", "changed": self.now(), "done": 0, "closed": False, "kept": False, "left": [], "seen": {}, "last": ""})
        if _same(text) != _same(line["text"]):   # punctuation and capitals changing is not the words changing
            line["text"], line["changed"] = text, self.now()
        else:
            line["text"] = text
        line["closed"] = line["closed"] or completed
        self._advance(line)

    def tick(self) -> None:
        for line in self.lines.values():
            if not line["closed"]:
                self._advance(line)

    def finish(self) -> str:
        """The key was let go: everything left is settled. Returns what is for the agent, as one request ("" when nothing is)."""
        for line in self.lines.values():
            line["closed"] = True
            self._advance(line)
        text = " ".join(part for line in self.lines.values() for part in line["left"]).strip()   # in the order it was said (the recogniser's line ids are not sequential)
        return "" if fastpath.norm(text).strip(" .!?,") in FILLER else text

    def _advance(self, line: dict) -> None:
        words = [(w, 0.0, 0.0) for w in line["text"].split()]
        spans = fastpath.split_commands(words)
        settled = line["closed"] or self.now() - line["changed"] >= IDLE
        if not spans:
            if line["closed"] and not line["kept"] and words:
                line["kept"] = True
                line["left"].append(line["text"])
            return
        texts = [" ".join(w for w, _, _ in words[a:b]) for a, b in spans]
        for k, text in enumerate(texts):   # every command is timed from the moment it first reads like this
            if _same(line["seen"].get(k, ("",))[0]) != _same(text):
                line["seen"][k] = (text, self.now())
        for k in range(line["done"], len(spans)):
            a, b = spans[k]
            text, seen = texts[k], line["seen"][k]
            if k == len(spans) - 1:   # the one still being said
                if not settled or (not line["closed"] and len(fastpath.matching_apps(text, self.apps)) != 1):
                    break   # not settled yet, or the app's name may still be coming
            elif not line["closed"] and self.now() - seen[1] < STABLE:
                break   # followed by another command, but its own words are still being corrected
            if k == 0 and a > 0 and not line["kept"]:   # words before the first command: a greeting, or something for the agent
                line["kept"] = True
                before = [w for w, _, _ in words[:a]]
                if any(fastpath.norm(w).strip(" .,!?") not in GREETING for w in before):
                    line["left"].append(" ".join(before))   # dropped again just below if the command that follows is understood
            if fastpath.norm(text).strip(" .,!?") == line["last"]:   # the same command again straight away: a repeated guess, not a request
                if k == len(spans) - 1:
                    break   # at the end of the line it may still be corrected into something else: keep the slot open
                line["done"] = k + 1
                continue
            line["last"] = fastpath.norm(text).strip(" .,!?")
            done = self.run(text)
            if done:
                self._drop_before(line)
                self.opened.append(done)
            else:
                line["left"].append(text)
            line["done"] = k + 1
