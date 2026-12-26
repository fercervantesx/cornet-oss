"""Recent conversations, kept on this Mac so the user can open one again and carry on. Only the words (what was asked and what
Cornet answered), never screenshots. Plain JSON, one file each, at most KEEP of them."""

from __future__ import annotations

import json
import time
from pathlib import Path

DIR = Path.home() / "Library/Application Support/Cornet/conversations"
KEEP = 20


def save(conversation_id: str, turns: list) -> None:
    words = [[role, text] for role, text in turns if role in ("user", "assistant", "page", "did") and str(text).strip()]
    if not conversation_id or not any(role == "assistant" for role, _ in words):
        return   # nothing worth reopening yet
    DIR.mkdir(parents=True, exist_ok=True)
    first = next(text for role, text in words if role == "user")
    entry = {"id": conversation_id, "title": " ".join(first.split())[:70], "updated": time.time(), "turns": words}
    path = DIR / f"{conversation_id}.json"
    path.with_suffix(".tmp").write_text(json.dumps(entry, ensure_ascii=False))
    path.with_suffix(".tmp").replace(path)
    for old in sorted(DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
        old.unlink(missing_ok=True)


def recent(limit: int = 10) -> list[tuple[str, str, float]]:
    """(id, title, when it was last used), newest first."""
    found = []
    for path in DIR.glob("*.json") if DIR.exists() else []:
        try:
            entry = json.loads(path.read_text())
            found.append((entry["id"], entry["title"], float(entry["updated"])))
        except (ValueError, KeyError, OSError):
            continue   # a damaged file is skipped, not fatal
    return sorted(found, key=lambda item: -item[2])[:limit]


def load(conversation_id: str) -> list[tuple[str, str]]:
    try:
        entry = json.loads((DIR / f"{conversation_id}.json").read_text())
        return [(role, text) for role, text in entry["turns"]]
    except (ValueError, KeyError, OSError):
        return []


def forget() -> None:
    for path in DIR.glob("*.json") if DIR.exists() else []:
        path.unlink(missing_ok=True)
