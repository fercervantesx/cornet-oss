"""Hand a development task to Claude Code, from Cornet: "install imprtr on my phone with adb".

Cornet stays the voice and the screen; a real coding agent does the building and running, in the project's folder, with its own
tools and its own permission system. The session is armed through the same bridge as `cornet-away` (harness.py), so every
permission request Claude Code makes becomes an Approve / Deny card on the Mac and the phone. Nothing here asks Claude Code to skip
permissions. Projects are looked up only under the folders the user allowed (dev folders), and a run has a time and a money limit.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

ROOTS = [Path.home() / "dev"]
TIMEOUT = 20 * 60          # seconds a session may run
MAX_BUDGET_USD = 5.0       # what one session may spend on the user's Claude account
RESULT_CHARS = 1500
_PATH: list[str] = []


def resolve_project(name: str, roots: list[Path] | None = None) -> tuple[Path | None, list[str]]:
    """The folder a project name means, under the allowed roots: an exact name first, then one that contains it. (folder, []) when
    there is exactly one, (None, candidates) when it is ambiguous or missing."""
    wanted = name.strip().lower().strip("/ ")
    if not wanted or "/" in wanted or wanted.startswith("."):
        return None, []
    found: list[Path] = []
    for root in roots if roots is not None else ROOTS:
        try:
            folders = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
        except OSError:
            continue
        exact = [p for p in folders if p.name.lower() == wanted]
        found += exact or [p for p in folders if wanted in p.name.lower()]
    if len(found) == 1:
        return found[0], []
    return None, sorted(p.name for p in found)[:6]


def login_path() -> str:
    """The PATH of the user's login shell (where adb, flutter, node... are found); an app started from the Dock does not have it."""
    if not _PATH:
        try:
            shell = os.environ.get("SHELL", "/bin/zsh")
            out = subprocess.run([shell, "-lc", "printf %s \"$PATH\""], capture_output=True, text=True, timeout=8).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        _PATH.append(out or "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin")
    return _PATH[0]


def command(task: str, session_id: str, budget: float = MAX_BUDGET_USD) -> list[str]:
    exe = shutil.which("claude", path=login_path()) or str(Path.home() / ".local/bin/claude")
    return [exe, "-p", task, "--session-id", session_id, "--output-format", "stream-json", "--verbose",
            "--permission-mode", "manual", "--max-budget-usd", f"{budget:g}"]


def environment() -> dict[str, str]:
    """Only what a coding session needs; none of Cornet's own settings or keys."""
    return {"HOME": str(Path.home()), "PATH": login_path(), "LANG": "en_US.UTF-8", "USER": os.environ.get("USER", ""),
            "TMPDIR": os.environ.get("TMPDIR", "/tmp")}


def summarise(lines: list[str]) -> str:
    """What the session ended with, from Claude Code's stream of JSON lines (the last result, else the last thing it said)."""
    result, said = None, ""
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            result = event
        elif event.get("type") == "assistant":
            for part in (event.get("message") or {}).get("content", []):
                if isinstance(part, dict) and part.get("type") == "text" and part.get("text", "").strip():
                    said = part["text"].strip()
    if result is None:
        return said[:RESULT_CHARS] or "the coding session ended without a result"
    text = str(result.get("result") or said or "").strip()[:RESULT_CHARS]
    if result.get("is_error"):
        return f"the coding session failed: {text or result.get('subtype', 'unknown error')}"
    cost = result.get("total_cost_usd")
    return (text or "the coding session finished") + (f" (it cost about ${cost:.2f})" if isinstance(cost, (int, float)) and cost else "")


def run(project: Path, task: str, arm: Callable[[dict], object], disarm: Callable[[str], object],
        cancelled: Callable[[], bool] = lambda: False, popen=subprocess.Popen, timeout: float = TIMEOUT, clock=time.monotonic) -> str:
    """Runs one coding session to the end and returns its summary. The session is armed for Cornet's cards while it runs."""
    sid = str(uuid.uuid4())
    arm({"session_id": sid, "project": project.name, "permissions": True})
    lines: queue.Queue = queue.Queue()
    try:
        process = popen(command(task, sid), cwd=str(project), env=environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, text=True, start_new_session=True)
    except OSError as problem:
        disarm(sid)
        return f"could not start Claude Code: {problem}"

    def read() -> None:
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    collected: list[str] = []
    started = clock()
    try:
        while True:
            if cancelled() or clock() - started > timeout:
                stopped = "stopped by the user" if cancelled() else f"stopped after {int(timeout // 60)} minutes"
                process.terminate()
                return f"the coding session was {stopped}. " + summarise(collected)
            try:
                line = lines.get(timeout=0.5)
            except queue.Empty:
                continue
            if line is None:
                break
            collected.append(line)
        process.wait(timeout=10)
        return summarise(collected)
    finally:
        disarm(sid)
