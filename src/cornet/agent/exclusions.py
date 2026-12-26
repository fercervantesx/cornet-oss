"""Apps the person told Cornet to ignore (Settings > Privacy).

An excluded app (1) is never named to any AI service: it is left out of the installed-app lists sent to the models, so it cannot be
opened or switched to by name, and (2) is never looked at: while one of its windows is showing on screen Cornet takes no screenshot,
reads no controls and does nothing, and says so. The window check is by app, not by area: any visible window of an excluded app
stops Cornet looking, because a screenshot of the screen would include it.
"""

from __future__ import annotations

import unicodedata

from cornet.agent import fastpath

REFUSAL = {"en": "I can't look at the screen while {} is showing: you excluded it in Settings > Privacy. Close or hide it and ask again.",
           "es": "No puedo mirar la pantalla mientras {} esté visible: lo excluiste en Ajustes > Privacidad. Ciérralo u ocúltalo y vuelve a pedirlo."}


class AppShowing(Exception):
    """An excluded app has a window on screen, so nothing may capture the screen (raised where a screenshot would be taken)."""

    def __init__(self, app: str) -> None:
        super().__init__(app)
        self.app = app


REFUSE_APP = "Not allowed: {} is excluded in Settings > Privacy, so Cornet does not read it, open it or act in it."
REFUSE_LOOK = "I can't look at the screen while {} is showing: it is excluded in Settings > Privacy. Tell the person to close or hide it."


def blocked(name: str | None) -> bool:
    """True when `name` is one of the apps excluded for the request in progress (set by apply())."""
    return bool(name) and norm(name) in fastpath.EXCLUDED


def clean(names) -> list[str]:
    """The list as the person typed it: trimmed, no empty lines, no repeats (ignoring case)."""
    seen, out = set(), []
    for name in names or []:
        name = " ".join(str(name).split())
        key = norm(name)
        if name and key not in seen:
            seen.add(key)
            out.append(name)
    return out


def norm(name: str) -> str:
    return unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode().replace(".app", "").strip()


def is_excluded(name: str, excluded) -> bool:
    key = norm(name)
    return any(norm(e) == key for e in excluded or [])


def apply(excluded) -> None:
    """Called with the setting before each request: the app lists the models see leave these out."""
    fastpath.EXCLUDED = {norm(e) for e in clean(excluded)}


def showing(excluded, windows=None) -> str | None:
    """The first excluded app that has a window on screen, or None. `windows` is for tests: the window list as macOS returns it."""
    if not clean(excluded):
        return None
    if windows is None:
        import Quartz as Q
        windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID)
    for window in windows or []:
        owner = window.get("kCGWindowOwnerName") or ""
        bounds = window.get("kCGWindowBounds") or {}
        if (window.get("kCGWindowLayer") == 0 and window.get("kCGWindowAlpha", 1) > 0 and bounds.get("Width", 1) > 8 and bounds.get("Height", 1) > 8
                and is_excluded(owner, excluded)):
            return owner
    return None
