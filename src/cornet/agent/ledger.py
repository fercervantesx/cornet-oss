"""The ledger: one row for every tool call Cornet makes or is refused, in order, each row carrying the hash of the one before it.

What it is for: "what did Cornet do while I was away, and why was something refused?", and resuming a job after a crash without repeating an action whose result is unknown (`unfinished`).
A row says who (the person's own request, or a job's id), which tool, a safe description of the arguments (never typed text, never a page's words), the outcome (done, failed, refused with the
reason), and the hash of the job's policy. Rows are appended and synced one at a time to `~/Library/Application Support/Cornet/ledger/<day>.jsonl`; `verify` finds the first row that was
changed, removed or inserted. It does not stop someone with access to the Mac from rewriting the whole chain: it makes an accidental or partial change visible, which is what an audit of an
agent needs."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

DIR = Path.home() / "Library/Application Support/Cornet/ledger"
KEEP_DAYS = 90
QUIET = {"say", "plan", "set_goal", "look", "wait", "wait_until", "react"}   # chatter: written only when refused or failed
SAFE_KEYS = ("purpose", "name", "app", "key", "action", "language", "aspect", "source", "path", "title")   # short words about what a call is for, never what it types or reads
GENESIS = "0" * 16
_lock = threading.Lock()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def describe(name: str, args: dict) -> dict:
    """What a call was about, safe to keep: a few short fields, the host of an address, the length (not the words) of text, and a digest of the whole argument set."""
    args = args if isinstance(args, dict) else {}
    out = {k: str(args[k])[:60] for k in SAFE_KEYS if args.get(k) not in (None, "")}
    if isinstance(args.get("url"), str):
        out["host"] = urlparse(args["url"]).hostname or ""
    for key in ("text", "code", "value", "query", "prompt"):
        if isinstance(args.get(key), str):
            out[f"{key}_chars"] = len(args[key])
    out["args"] = digest(json.dumps(args, sort_keys=True, default=str))
    return out


def row_hash(row: dict) -> str:
    return digest(json.dumps({k: v for k, v in row.items() if k != "hash"}, sort_keys=True, ensure_ascii=False, default=str))


def _file(now: float) -> Path:
    return DIR / (time.strftime("%Y-%m-%d", time.localtime(now)) + ".jsonl")


def _last_row() -> dict | None:
    """The newest row on disk, read from the end of the newest file: another process (a test, a script) may have written since this one last did."""
    files = sorted(DIR.glob("*.jsonl")) if DIR.is_dir() else []
    for path in reversed(files):
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 8192))
            lines = [line for line in handle.read().splitlines() if line.strip()]
        if lines:
            try:
                return json.loads(lines[-1])
            except ValueError:
                return None
    return None


def record(kind: str, tool: str, args: dict | None = None, who: str = "person", call: str = "", why: str = "", policy: str = "", now: float | None = None) -> dict | None:
    """Appends one row (kind: proposed | done | failed | refused | asked | approved | declined). Never raises: an audit failure must not stop the work."""
    try:
        with _lock:
            at = time.time() if now is None else now
            DIR.mkdir(parents=True, exist_ok=True)
            with open(DIR / ".lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)   # one writer at a time across processes: the last row is read and the next one written under the lock
                return _append(kind, tool, args, who, call, why, policy, at)
    except OSError:
        return None


def _append(kind: str, tool: str, args: dict | None, who: str, call: str, why: str, policy: str, at: float) -> dict:
    last = _last_row()
    previous, seq = (last["hash"], last["seq"]) if last else (GENESIS, 0)
    row = {"seq": seq + 1, "at": round(at, 3), "kind": kind, "who": who, "tool": tool, "call": call, "about": describe(tool, args or {}), "why": why[:300], "policy": policy, "prev": previous}
    row["hash"] = row_hash(row)
    with open(_file(at), "a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
        out.flush()
        os.fsync(out.fileno())
    return row


def recent(who: str = "person", count: int = 10) -> list[dict]:
    """The last `count` finished calls of `who` (done, failed or refused), oldest first, read from the end of the newest files."""
    found: list[dict] = []
    for path in reversed(sorted(DIR.glob("*.jsonl")) if DIR.is_dir() else []):
        with open(path, "rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            start = max(0, size - 65536)
            handle.seek(start)
            lines = handle.read().splitlines()
        for text in reversed(lines[1:] if start else lines):   # the first line of a tail may be cut
            try:
                row = json.loads(text)
            except ValueError:
                continue
            if row.get("who") == who and row.get("kind") in ("done", "failed", "refused"):
                found.append(row)
                if len(found) >= count:
                    return found[::-1]
    return found[::-1]


def line(row: dict) -> str:
    """One call in a few words for the model: the tool, what it was about, and how it ended (a refusal or failure with its reason)."""
    about = ", ".join(f"{k}={v}" for k, v in row["about"].items() if k not in ("args",) and not k.endswith("_chars"))
    ended = row["kind"] + (f": {' '.join(row['why'].split())[:90]}" if row["kind"] != "done" and row.get("why") else "")
    return f"{row['tool']}" + (f" ({about})" if about else "") + f" -> {ended}"


def rows(since: float = 0.0) -> list[dict]:
    found = []
    for path in sorted(DIR.glob("*.jsonl")) if DIR.is_dir() else []:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("at", 0) >= since:
                found.append(row)
    return found


def verify() -> tuple[bool, int | None]:
    """(True, None) when every row's hash matches its content and the one before it; else (False, seq of the first row that does not)."""
    previous = None
    for row in rows():
        if row_hash(row) != row.get("hash") or (previous is not None and row.get("prev") != previous["hash"]) or (previous is not None and row.get("seq") != previous["seq"] + 1):
            return False, row.get("seq")
        previous = row
    return True, None


def unfinished(who: str, since: float = 0.0, acting: frozenset | set = frozenset()) -> list[dict]:
    """Calls of `who` that were proposed, are of a kind that changes things, and have no outcome row: the app quit in the middle of them, and what they did is unknown."""
    finished = {r["call"] for r in rows(since) if r["kind"] in ("done", "failed", "refused") and r.get("call")}
    return [r for r in rows(since) if r["kind"] == "proposed" and r["who"] == who and r["tool"] in acting and r.get("call") and r["call"] not in finished]


def prune(now: float | None = None) -> None:
    cutoff = (time.time() if now is None else now) - KEEP_DAYS * 86400
    for path in DIR.glob("*.jsonl") if DIR.is_dir() else []:
        if path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
