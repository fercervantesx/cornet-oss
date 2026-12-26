"""Where workflows and their run history live: `workflows.json` (the list, plain JSON, no secrets) and `workflows/runs/<id>/<time>.json` (one record per run) in Application Support."""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from cornet.workflows import model

DIR = Path.home() / "Library/Application Support/Cornet"
FILE = DIR / "workflows.json"
RUNS = DIR / "workflows/runs"
KEEP_RUNS = 40          # run records kept per workflow
KEEP_DAYS = 60


def load(path: Path | None = None) -> list[model.Workflow]:
    try:
        raw = json.loads((path or FILE).read_text())
    except (OSError, ValueError):
        return []
    found = [model.from_json(item) for item in (raw if isinstance(raw, list) else [])]
    return [w for w in found if w is not None]


def save(workflows: list[model.Workflow], path: Path | None = None) -> None:
    """Writes the whole list in one step (a crash cannot leave half a file)."""
    target = path or FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps([w.to_json() for w in workflows], indent=2))
    os.replace(temporary, target)


def upsert(workflow: model.Workflow, path: Path | None = None) -> None:
    items = load(path)
    workflow.created = workflow.created or time.time()
    items = [workflow if w.id == workflow.id else w for w in items] if any(w.id == workflow.id for w in items) else [*items, workflow]
    save(items, path)


def remove(workflow_id: str, path: Path | None = None, runs: Path | None = None) -> None:
    save([w for w in load(path) if w.id != workflow_id], path)
    shutil.rmtree((runs or RUNS) / workflow_id, ignore_errors=True)


def get(workflow_id: str, path: Path | None = None) -> model.Workflow | None:
    return next((w for w in load(path) if w.id == workflow_id), None)


def find_by_name(name: str, path: Path | None = None) -> model.Workflow | None:
    """A workflow by what the person called it: exact (ignoring case and spaces), else the only one whose name contains the words; None when it is ambiguous or unknown."""
    flat = " ".join(name.lower().split())
    items = load(path)
    exact = [w for w in items if " ".join(w.name.lower().split()) == flat]
    if len(exact) == 1:
        return exact[0]
    partial = [w for w in items if flat and flat in " ".join(w.name.lower().split())]
    return partial[0] if len(partial) == 1 else None


def record_run(workflow_id: str, record: dict, runs: Path | None = None, now: float | None = None) -> Path:
    """Saves one run (its result text, actions, questions and answers, outputs, units) and trims the old ones."""
    folder = (runs or RUNS) / workflow_id
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    path = folder / f"{stamp}.json"
    n = 1
    while path.exists():
        n += 1
        path = folder / f"{stamp}-{n}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False))
    files = sorted(folder.glob("*.json"), reverse=True)
    cutoff = (now or time.time()) - KEEP_DAYS * 86400
    for index, old in enumerate(files):
        if index >= KEEP_RUNS or old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)
    return path


def history(workflow_id: str, runs: Path | None = None, limit: int = 20) -> list[dict]:
    """The newest run records of a workflow, newest first."""
    out = []
    for path in sorted(((runs or RUNS) / workflow_id).glob("*.json"), reverse=True)[:limit]:
        try:
            out.append({**json.loads(path.read_text()), "file": path.name})
        except (OSError, ValueError):
            continue
    return out


def runs_today(workflow_id: str, runs: Path | None = None, now: float | None = None) -> int:
    """How many runs started since local midnight (the daily cap)."""
    midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    return sum(1 for r in history(workflow_id, runs, 200) if isinstance(r.get("started"), (int, float)) and r["started"] >= midnight)
