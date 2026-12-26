"""Where projects live: one folder each under Application Support (`project.json`, a journal, and `work/` that the agent's Python and files use for the whole project)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from cornet.projects import model

DIR = Path.home() / "Library/Application Support/Cornet/projects"


def folder(project_id: str, root: Path | None = None) -> Path:
    base = (root or DIR) / project_id
    (base / "work" / "in").mkdir(parents=True, exist_ok=True)
    (base / "work" / "out").mkdir(parents=True, exist_ok=True)
    return base


def save(project: model.Project, root: Path | None = None) -> None:
    """Written to a temporary file and moved into place, so a crash in the middle leaves the last good copy."""
    base = folder(project.id, root)
    temporary = base / "project.json.tmp"
    temporary.write_text(json.dumps(project.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, base / "project.json")


def load_all(root: Path | None = None) -> list[model.Project]:
    found = []
    for path in sorted((root or DIR).glob("*/project.json")) if (root or DIR).is_dir() else []:
        try:
            project = model.from_json(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if project is not None:
            found.append(project)
    return sorted(found, key=lambda p: p.created)


def get(project_id: str, root: Path | None = None) -> model.Project | None:
    return next((p for p in load_all(root) if p.id == project_id), None)


def journal(project_id: str, what: str, root: Path | None = None, **fields) -> None:
    """One line per thing that happened, newest last: a record of the run for the person and for finding out what went wrong."""
    with open(folder(project_id, root) / "journal.jsonl", "a", encoding="utf-8") as out:
        out.write(json.dumps({"at": time.time(), "what": what, **fields}, ensure_ascii=False) + "\n")
