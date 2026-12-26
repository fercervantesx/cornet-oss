"""What can be said about a running project: resume a paused one, cancel it, ask how it is going. Starting one is done by asking for something big (agent/request_rules.py, agent/intent.py)."""

from __future__ import annotations

import re

from cornet.projects import model

RESUME = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:resume|continue|carry on with|keep going with|reanuda|contin[uú]a)\s+(?:the\s+|my\s+|el\s+)?(?:project|proyecto)\W*$", re.IGNORECASE)
CANCEL = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:cancel|abandon|drop|forget|cancela)\s+(?:the\s+|my\s+|el\s+)?(?:project|proyecto)\W*$", re.IGNORECASE)
STATUS = re.compile(r"^\W*(?:how(?:'s| is) (?:the\s+|my\s+)?project(?: going)?|(?:project )?status|c[oó]mo va el proyecto)\W*$", re.IGNORECASE)


STOP = re.compile(r"^\W*(?:(?:please|por favor)\s+)?(?:stop|pause|halt|para|detén|deten)\s+(?:the\s+|my\s+|el\s+)?(?:project|job|workflow|proyecto)s?\W*$", re.IGNORECASE)
STEER = re.compile(r"^\W*(?:tell|ask)\s+the\s+(?:project|job)\s+(?:to\s+)?(.+?)\W*$|^\W*for\s+the\s+(?:project|job)[,:]?\s+(.+?)\W*$", re.IGNORECASE | re.DOTALL)


def steer_text(text: str) -> str | None:
    """"tell the project to make them shorter": what to tell the running project, or None."""
    match = STEER.match(text)
    return (match.group(1) or match.group(2)).strip() if match else None


def parse(text: str) -> str | None:
    for what, pattern in (("resume", RESUME), ("cancel", CANCEL), ("stop", STOP), ("status", STATUS)):
        if pattern.match(text):
            return what
    return None


def latest(items: list[model.Project], statuses: tuple = model.OPEN) -> model.Project | None:
    found = [p for p in items if p.status in statuses]
    return found[-1] if found else None


def status_line(project: model.Project | None) -> str:
    if project is None:
        return "There is no project."
    done = sum(s.status in ("done", "skipped") for s in project.steps)
    where = f"{done} of {len(project.steps)} steps" if project.steps else "still planning"
    return f"{project.name or project.goal[:50]}: {project.status}, {where}." + (f" {project.note}" if project.note and project.status != "done" else "")
