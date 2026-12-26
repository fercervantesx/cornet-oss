"""What `@` can name: the apps installed on this Mac (with their bundle ids), the connectors that are on, and `@web`. Suggestions are ranked the way a mention list is: names that
start with what was typed, then words of a name that start with it, then names that contain it; a connector goes just above the app it belongs to."""

from __future__ import annotations

import plistlib
from dataclasses import dataclass
from pathlib import Path

from cornet.agent import exclusions, fastpath
from cornet.tools import connectors
from cornet.workflows.actions import ACTIONS

FOLDERS = (Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"), Path("/System/Applications/Utilities"), Path.home() / "Applications")
MAX_SUGGESTIONS = 8


@dataclass
class Entry:
    kind: str              # "app", "connector" or "web"
    id: str                # bundle id, connector id, or "web"
    label: str             # the name shown
    note: str = ""         # "app, needs the Mac unlocked" / "connector, works while locked"
    path: str = ""         # an app's folder, for its icon
    belongs_to: tuple[str, ...] = ()   # a connector's apps (lower-case names)


_apps_cache: list[Entry] | None = None


def apps(folders=None, refresh: bool = False) -> list[Entry]:
    """Installed apps with a bundle id, cached for the session."""
    global _apps_cache
    if _apps_cache is not None and folders is None and not refresh:
        return _apps_cache
    found: dict[str, Entry] = {}
    for folder in folders or FOLDERS:
        for app in sorted(folder.glob("*.app")) if folder.exists() else []:
            try:
                info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
            except (OSError, ValueError):
                continue
            ident = str(info.get("CFBundleIdentifier") or "")
            name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem)
            if ident and ident not in found and not info.get("LSUIElement") and not info.get("LSBackgroundOnly"):
                found[ident] = Entry("app", ident, name, "app, needs the Mac unlocked", str(app))
    result = sorted(found.values(), key=lambda e: e.label.lower())
    if folders is None:
        _apps_cache = result
    return result


def entries(app_list: list[Entry] | None = None, connector_list=None) -> list[Entry]:
    out = [e for e in (app_list if app_list is not None else apps()) if not exclusions.blocked(e.label)]
    for c in (connector_list if connector_list is not None else connectors.load()):
        if c.enabled:
            out.append(Entry("connector", c.id, c.name, "connector, works while the Mac is locked", belongs_to=tuple(a.lower() for a in c.apps)))
    out.append(Entry("web", "web", "Web", "search and read web pages, works while locked"))
    return out


def _rank(entry: Entry, query: str) -> int | None:
    name = entry.label.lower()
    if not query:
        return 3
    if name.startswith(query):
        return 0
    if any(word.startswith(query) for word in name.replace("-", " ").split()):
        return 1
    return 2 if query in name else None


def suggest(query: str, pool: list[Entry] | None = None) -> list[Entry]:
    """Up to eight entries for what follows an `@`, best first; a connector sits just above the app it belongs to."""
    query = query.strip().lower()
    ranked = sorted(((r, e) for e in (pool if pool is not None else entries()) if (r := _rank(e, query)) is not None), key=lambda x: (x[0], x[1].kind != "connector", x[1].label.lower()))
    chosen = [e for _, e in ranked][:MAX_SUGGESTIONS]
    ordered: list[Entry] = []
    for entry in chosen:
        if entry.kind == "app":
            for c in [x for x in chosen if x.kind == "connector" and entry.label.lower() in x.belongs_to and x not in ordered]:
                ordered.append(c)
        if entry not in ordered:
            ordered.append(entry)
    return ordered


def actions_for(query: str) -> list[tuple[str, str, str, bool]]:
    """For what follows a `#`: (name, what it does, parameter rule, available), best first."""
    query = query.strip().lower()
    rows = [(name, what, param, ready) for name, (what, param, ready) in ACTIONS.items() if name.startswith(query) or query in name]
    return sorted(rows, key=lambda r: (not r[3], not r[0].startswith(query), r[0]))


def state(kind: str, ident: str, pool: list[Entry] | None = None) -> str:
    """For validate(): "ok", "missing" or "excluded" for an app or connector tag."""
    if kind == "web":
        return "ok"
    entry = next((e for e in (pool if pool is not None else entries(connector_list=connectors.load())) if e.kind == kind and e.id == ident), None)
    if entry is None:
        all_apps = apps() if kind == "app" else []
        known = next((e for e in all_apps if e.id == ident), None)
        return "excluded" if known is not None and exclusions.blocked(known.label) else "missing"
    return "ok"


def label_of(kind: str, ident: str, pool: list[Entry] | None = None) -> str:
    """The current name of an app or connector (its stored label is refreshed from this when a workflow is loaded)."""
    entry = next((e for e in (pool if pool is not None else entries()) if e.kind == kind and e.id == ident), None)
    return entry.label if entry else ""


def installed_names() -> dict:
    return fastpath.installed()
