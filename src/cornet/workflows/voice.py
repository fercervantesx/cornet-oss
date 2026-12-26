"""What can be said about workflows: open the window, run a saved one, turn one off. Nothing is created by voice, and turning one on is done in the window (it is a decision, with its schedule in view).

The words are matched against the names of the saved workflows, so "run the morning meetings" is a workflow only when there is one by that name; any other "run ..." goes to the agent as before."""

from __future__ import annotations

import re
from dataclasses import dataclass

from cornet.workflows import model, store

OPEN = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:open|show|abre|abrir|muestra)\s+(?:me\s+)?(?:my\s+|the\s+|mis\s+|los\s+)?workflows?(?:\s+(?:window|settings|ventana))?\W*$", re.IGNORECASE)
RUN = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:run|start|do|execute|ejecuta|corre)\s+(?:the\s+|my\s+|el\s+)?(?:workflow\s+)?(.+?)(?:\s+workflow)?\W*$", re.IGNORECASE)
OFF = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:turn off|disable|pause|stop|desactiva|apaga|pausa)\s+(?:the\s+|my\s+|el\s+)?(?:workflow\s+)?(.+?)(?:\s+workflow)?\W*$", re.IGNORECASE)
ON = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:turn on|enable|activate|activa|enciende)\s+(?:the\s+|my\s+|el\s+)?(?:workflow\s+)?(.+?)(?:\s+workflow)?\W*$", re.IGNORECASE)


@dataclass
class Command:
    what: str                      # "open" | "run" | "off" | "on"
    workflow: model.Workflow | None = None


def norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def resolve(name: str, items: list[model.Workflow]) -> model.Workflow | None:
    """The one workflow this name means: the same words, or the only one whose name contains them."""
    wanted = norm(name)
    if not wanted:
        return None
    exact = [w for w in items if norm(w.name) == wanted]
    if exact:
        return exact[0]
    partial = [w for w in items if wanted in norm(w.name) or norm(w.name) in wanted]
    return partial[0] if len(partial) == 1 else None


def parse(text: str, items: list[model.Workflow] | None = None) -> Command | None:
    if OPEN.match(text):
        return Command("open")
    items = store.load() if items is None else items
    for what, pattern in (("run", RUN), ("off", OFF), ("on", ON)):
        m = pattern.match(text)
        if m and (found := resolve(m[1], items)) is not None:
            return Command(what, found)
    return None
