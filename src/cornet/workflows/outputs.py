"""The finishing steps of a workflow (`#` tags): Cornet's own code, in the order written, on the final answer. A failed run sends its failure line to the steps that tell the person
(send-to-app, notify) and skips the rest."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from cornet.workflows.actions import ACTIONS

TELLS = ("send-to-app", "notify")      # the steps that still run when the run failed: the person must hear that it did
SAVE_ROOT = Path.home() / "Documents/Cornet Workflows"


@dataclass
class Sinks:
    notify: Callable[[str, str], None]          # (title, body): a Mac notification
    phone: Callable[[str, str], bool]           # (title, body): to a connected phone; False when none is connected
    copy: Callable[[str], None]
    speak: Callable[[str], None]
    save_root: Path = SAVE_ROOT


def words(outputs: list[dict]) -> str:
    """"send the result to your phone and show a Mac notification" for the prompt."""
    parts = [ACTIONS[o["name"]][0] for o in outputs if o["name"] in ACTIONS]
    return " and ".join(parts) if parts else "keep the result in its history"


def short(text: str, limit: int = 220) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


def deliver(outputs: list[dict], name: str, result: str, ok: bool, sinks: Sinks, now: float | None = None) -> list[dict]:
    """Runs the steps. Returns what happened to each: [{"name", "status": "done" | "skipped" | "failed", "note"}]."""
    done = []
    body = result if ok else f"Did not finish: {result or 'nothing came back.'}"
    for step in outputs:
        kind = step["name"]
        if not ok and kind not in TELLS:
            done.append({"name": kind, "status": "skipped", "note": "the run did not finish"})
            continue
        try:
            if kind == "notify":
                sinks.notify(name, short(body))
            elif kind == "send-to-app":
                if sinks.phone(name, body[:1500]):
                    done.append({"name": kind, "status": "done", "note": ""})
                    continue
                sinks.notify(name, short(body))
                done.append({"name": kind, "status": "done", "note": "no phone is connected: shown as a Mac notification instead"})
                continue
            elif kind == "copy":
                sinks.copy(result)
            elif kind == "speak":
                sinks.speak(short(result, 600))
            elif kind == "save-file":
                folder = Path(step["param"]).expanduser() if step.get("param") else sinks.save_root / (re.sub(r"[^\w .-]", "", name).strip() or "workflow")
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / (time.strftime("%Y-%m-%d %H%M", time.localtime(now)) + ".md")
                path.write_text(f"# {name}\n\n{result}\n")
                done.append({"name": kind, "status": "done", "note": str(path)})
                continue
            else:
                done.append({"name": kind, "status": "skipped", "note": "not available yet"})
                continue
            done.append({"name": kind, "status": "done", "note": ""})
        except Exception as problem:
            done.append({"name": kind, "status": "failed", "note": f"{type(problem).__name__}: {problem}"[:120]})
    return done
