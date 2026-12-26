"""Skills: short, checked notes shown to the model only when they matter (see skills/README.md): an app skill while that app is in front, a task skill
when the person's own words match its `triggers` (a regular expression), so know-how for a kind of task (writing a reply, researching prices, drawing
on a canvas) does not ride in every request. Text only: nothing in a skill is run. Built-in skills ship in the app; a person's own go in
Application Support/Cornet/skills."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from cornet.paths import ROOT

from cornet import tracing

USER = Path.home() / "Library/Application Support/Cornet/skills"
MAX_BODY = 1500      # characters of one skill
MAX_LOADED = 2       # app skills added to one round, so a busy app cannot fill the prompt
MAX_TASK = 2         # task skills added to a request: their own room, so app skills cannot starve them


@dataclass(frozen=True)
class Skill:
    id: str   # the folder name
    name: str
    apps: tuple[str, ...]
    body: str
    version: int = 1
    verified: str = ""
    source: str = "built-in"
    triggers: str = ""   # a regular expression over the person's words (case-insensitive); empty for a skill that is only about apps


def parse(text: str, source: str = "built-in", folder_id: str = "") -> Skill | None:
    """A skill from SKILL.md text, or None when it has no front matter, no apps and no triggers (or a trigger that is not a regular expression), or no body."""
    lines = text.strip().splitlines()
    if len(lines) < 3 or lines[0].strip() != "---" or "---" not in [line.strip() for line in lines[1:]]:
        return None
    end = [line.strip() for line in lines[1:]].index("---") + 1
    fields = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().lower()] = value.split("#")[0].strip()
    body = " ".join(" ".join(lines[end + 1:]).split())[:MAX_BODY]
    apps = tuple(a.strip() for a in fields.get("apps", "").split(",") if a.strip())
    triggers = fields.get("triggers", "")
    try:
        re.compile(triggers)
    except re.error:
        return None
    if not (apps or triggers) or not body or not fields.get("name"):
        return None
    try:
        version = int(fields.get("version", "1"))
    except ValueError:
        version = 1
    return Skill(folder_id, fields["name"], apps, body, version, fields.get("verified", ""), source, triggers)


def load(dirs: list[tuple[Path, str]] | None = None) -> list[Skill]:
    found: list[Skill] = []
    for folder, source in dirs or [(ROOT / "skills", "built-in"), (USER, "user")]:
        for path in sorted(folder.glob("*/SKILL.md")) if folder.is_dir() else []:
            try:
                skill = parse(path.read_text(encoding="utf-8"), source, path.parent.name)
            except OSError:
                skill = None
            if skill is not None:
                found.append(skill)
    return found


_cache: list[Skill] | None = None
disabled = lambda: frozenset()   # ids the person turned off (set by the app from settings)


def reload() -> None:
    global _cache
    _cache = None


def all_skills() -> list[Skill]:
    global _cache
    if _cache is None:
        _cache = load()
    return _cache


def note(app: str | None, skills: list[Skill] | None = None, request: str = "") -> str:
    """What to add to a message: the notes of the skills for the app in front, and, when `request` (the person's words, never text from the screen: a page
    must not choose what guidance loads) is given, the notes of the skills whose triggers match it. "" when none apply."""
    off = disabled()
    pool = [s for s in (all_skills() if skills is None else skills) if s.id not in off]
    by_app = [s for s in pool if app and app.lower() in (a.lower() for a in s.apps)][:MAX_LOADED]
    by_words = [s for s in pool if request and s.triggers and s not in by_app and re.search(s.triggers, request, re.IGNORECASE)][:MAX_TASK]
    if not by_app and not by_words:
        return ""
    tracing.event("skills", app=app, names=[s.name for s in by_app], task=[s.name for s in by_words])
    return ("".join(f"\n\nNote about {app} ({s.name}): {s.body}" for s in by_app)
            + "".join(f"\n\nGuidance for this request ({s.name}): {s.body}" for s in by_words))
