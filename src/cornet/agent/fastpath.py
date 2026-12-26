"""A fast path for requests that are one simple command ("open Chrome"): Jev decides, code checks, and no agent runs.

Call 1 asks Jev two questions at once: is this ONE simple command, and which kind. For opening or switching to an app, the app is
then found in code, never guessed: its name (or its name in another language, or a known alias) must appear in the request as a
whole word, or the request goes to the agent. Anything unsure goes to the agent too. Measured on 200 labelled requests (see the
commit message): 97% of what it took was right, about 67% of the simple commands were taken, at about 0.3 s.

Modes (setting "fastpath", developer builds only): "off", "shadow" (decide and log, but always run the agent: the default, to learn
how it would have done on real use) and "on" (act for open/switch app; the other operations stay in shadow).
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from cornet.agent import jevmodel
from cornet.agent import jevnet
from cornet.agent import localjev
from cornet import tracing

URL = "https://api.typesafe.ai/v1/systemone"
TIMEOUT = 0.8
SINGLE_AT, OP_AT = 0.5, 0.8      # measured: "single step?" answers sit lower than choices, so its bar is lower
OP_AT_APP = 0.5                  # opening or quitting an app whose exact name is in the request: the name is evidence, so the operation needs less (news: app or website?)
OPS = {
    "open_app": "Open an app, switch to it or bring it to the front.",
    "quit_app": "Quit or close a whole app named in the request ('close Messages', 'quit Slack', 'cierra Spotify').",
    "place_window": "Move one named app's window to the left half or the right half of the screen, or make it fill the screen ('Slack on the left', 'maximize Chrome').",
    "tile_windows": "Put two named apps side by side, one on each half of the screen ('Slack and Chrome side by side', 'Chrome left, Notes right').",
    "close_window": "Close only the front window or tab, when the request says window, tab, or 'this' / 'this one'.",
    "menu_command": "Run a command that exists in an app's menus: copy, paste, undo, redo, select all, save, export as PDF, new tab, new window, print, bold, find, zoom, full screen.",
    "open_url": "Open a website or a web address.",
    "scroll": "Scroll the page or document up, down, to the top or to the bottom.",
    "system_setting": "Change the volume, mute, brightness, dark mode, Wi-Fi, Bluetooth or do not disturb.",
    "llm": "Anything else: two or more steps, choosing among things on screen, writing or reading content, editing or drawing, forms, something vague or that depends on context, or something complex or risky.",
}
SINGLE = ("The `state` can be done completely by ONE simple command: opening, switching to or quitting an app, closing the front window, "
          "running a menu command, opening a website, scrolling, changing a system setting, or putting a window on a side of the screen or two apps side by side. Two or more steps, choosing among things on "
          "screen, or anything that involves writing, reading or editing content is not this.")
MULTI_STEP = re.compile(r"\b(and then|then|and|until|after|before|y luego|luego|despu[eé]s|hasta que|y)\b", re.IGNORECASE)   # a second step hides behind these
ALIASES = {"chrome": "Google Chrome", "code": "Visual Studio Code", "vscode": "Visual Studio Code", "word": "Microsoft Word",
           "excel": "Microsoft Excel", "teams": "Microsoft Teams", "powerpoint": "Microsoft PowerPoint", "zoom": "zoom.us",
           "settings": "System Settings", "preferences": "System Settings", "ajustes": "System Settings", "ajustes del sistema": "System Settings"}
STOP_WORDS = {"app", "the", "pro", "for", "mac", "inc", "studio", "edition", "community", "desktop",
              "del", "los", "las", "con", "por", "para", "una", "uno", "que", "and", "new", "cornet"}   # "cornet" is the assistant: "hey cornet" never names the Cornet app   # words that appear in names and in ordinary requests
CORE = Path("/System/Library/CoreServices")
CORE_APPS = {"Finder"}
HANDLED = {"open_app", "quit_app", "place_window", "tile_windows"}   # in "on" mode only these act; the rest are decided and logged

_names: dict[str, set[str]] | None = None
PRIMARY: dict[str, set[str]] = {}   # the words of an app's own name, without the names it has in other languages (for scoring "the whole name was said")


def norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def words(text: str, stem: bool = False) -> set[str]:
    """Whole words. With stem=True a plural counts as its singular (notes = note), used only when no exact word matched."""
    found = re.findall(r"[a-z0-9]+", norm(text))
    return {w[:-1] if stem and len(w) >= 5 and w.endswith("s") else w for w in found}


def installed(folders=None) -> dict[str, set[str]]:
    """{app name: the whole words that name it}, in every language the app ships a name in, so "calculadora" finds Calculator."""
    folders = folders or (Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
                          Path("/System/Applications/Utilities"), Path.home() / "Applications", CORE)
    found: dict[str, set[str]] = {}
    for folder in folders:
        for app in sorted(folder.glob("*.app")) if folder.exists() else []:
            if folder == CORE and app.stem not in CORE_APPS:   # CoreServices holds hundreds of background helpers: only the apps people open
                continue
            names = {app.stem}
            loctable = app / "Contents/Resources/InfoPlist.loctable"   # system apps keep every language's name in one file
            if loctable.exists():
                try:
                    import plistlib
                    table = plistlib.loads(loctable.read_bytes())
                    for language, info in table.items():
                        if language.startswith(("es", "en")):
                            names.update(str(info[k]) for k in ("CFBundleDisplayName", "CFBundleName") if info.get(k))
                except Exception:
                    pass
            for lproj in ("es.lproj", "Spanish.lproj", "es_419.lproj", "es_MX.lproj", "en.lproj", "English.lproj"):
                strings = app / "Contents/Resources" / lproj / "InfoPlist.strings"
                if strings.exists():
                    try:
                        from Foundation import NSDictionary
                        info = NSDictionary.dictionaryWithContentsOfFile_(str(strings)) or {}
                        names.update(str(info[k]) for k in ("CFBundleDisplayName", "CFBundleName") if info.get(k))
                    except Exception:
                        pass
            found[app.stem] = {w for name in names for w in words(name) if (len(w) >= 3 or len(words(name)) == 1) and w not in STOP_WORDS}
            PRIMARY[app.stem] = {w for w in words(app.stem) if (len(w) >= 3 or len(words(app.stem)) == 1) and w not in STOP_WORDS} or found[app.stem]   # "TV" is a whole name of two letters
    return found


EXCLUDED: set[str] = set()   # normalised names of the apps the person excluded (exclusions.py): never listed, never matched


NEVER_QUIT = {"cornet", "finder", "dock", "systemuiserver", "loginwindow"}


def running() -> dict[str, set[str]]:
    """{app name: its whole words} for the apps running now that have a Dock icon (what "close Messages" can mean), without Cornet,
    Finder and the apps the person excluded."""
    try:
        from AppKit import NSApplicationActivationPolicyRegular, NSWorkspace
        names = [str(app.localizedName()) for app in NSWorkspace.sharedWorkspace().runningApplications()
                 if app.activationPolicy() == NSApplicationActivationPolicyRegular and app.localizedName()]
    except Exception:
        return {}
    return {name: {w for w in words(name) if (len(w) >= 3 or len(words(name)) == 1) and w not in STOP_WORDS} or words(name)
            for name in names if norm(name).replace(".app", "") not in EXCLUDED and norm(name) not in NEVER_QUIT}


def app_names() -> dict[str, set[str]]:
    """The installed apps (read once), without the ones the person excluded."""
    global _names
    if _names is None:
        _names = installed()
    if not EXCLUDED:
        return _names
    return {app: w for app, w in _names.items() if norm(app).replace(".app", "") not in EXCLUDED}


def named_in_order(text: str, apps: dict[str, set[str]]) -> list[str]:
    """Every app whose whole name (or alias) is in the request, in the order they are said: for a request that names two ("Slack and
    Chrome side by side"). An app that is only part of another's name does not count twice."""
    tokens = re.findall(r"[a-z0-9]+", norm(text))
    hits: list[tuple[int, int, str]] = []
    for app, ws in apps.items():
        whole = PRIMARY.get(app) or words(app) or ws
        where = [tokens.index(w) for w in whole if w in tokens]
        if whole and len(where) == len(whole):
            hits.append((min(where), -len(whole), app))
    for alias, app in ALIASES.items():
        if app in apps and alias in tokens and not any(h[2] == app for h in hits):
            hits.append((tokens.index(alias), -1, app))
    hits.sort()
    kept: list[str] = []
    for _, _, app in hits:
        if not any(set(words(app)) < set(words(other)) for other in kept + [h[2] for h in hits if h[2] != app]):
            kept.append(app)
    return kept


def matching_apps(text: str, apps: dict[str, set[str]]) -> list[str]:
    """The installed apps the request names, exactly: whole words of the name, or an alias. Not the closest: if none, the request is
    not about an app we have (open gmail is a website, not Mail) and the agent decides. The app with the most of its name words in
    the request wins (microsoft word: Word, not also Excel), an exact word wins over a plural ("clocks" finds Clocks, not also
    Clock), and only a tie returns several."""
    def best(said: set[str], names: dict[str, set[str]]) -> list[str]:
        # most name words said first, then the share of the name said: "spotify" is all of Spotify and a quarter of Studio by Spotify Labs
        scores = {app: (len(said & w), len(said & PRIMARY.get(app, w)) / len(PRIMARY.get(app, w) or w)) for app, w in names.items() if said & w}
        top = max(scores.values(), default=(0, 0))
        return sorted(app for app, score in scores.items() if score == top)
    said = words(text)
    found = best(said, apps)
    for alias, app in ALIASES.items():
        if app in apps and (alias in said or (" " in alias and norm(alias) in norm(text))) and app not in found:
            found = [app] if not found else found + [app]
    if not found:
        found = best(words(text, stem=True), {app: {x for w in ws for x in words(w, stem=True)} for app, ws in apps.items()})
    return sorted(set(found))


OPEN_VERBS = [("switch", "to"), ("go", "to"), ("cambia", "a"), ("cambiate", "a"), ("ve", "a"), ("open",), ("launch",), ("start",),
              ("abre",), ("abrir",), ("abra",), ("lanza",), ("inicia",)]


def split_commands(words: list[tuple[str, float, float]]) -> list[tuple[int, int]]:
    """A running transcript, as (word, start, end) in order, split into command candidates: each begins at an opening verb ("open",
    "switch to", "abre"...) and runs to the next verb or the end. Words before the first verb ("hey cornet") are not a command."""
    tokens = [norm(w).strip(" .,!?¿¡;:") for w, _, _ in words]
    starts = []
    for i in range(len(tokens)):
        for verb in OPEN_VERBS:
            if tuple(tokens[i:i + len(verb)]) == verb:
                starts.append(i)
                break
    joiners = {"and", "then", "also", "y", "luego", "tambien", "despues", ""}   # the "and then" between two commands belongs to neither
    spans = []
    for k, a in enumerate(starts):
        b = starts[k + 1] if k + 1 < len(starts) else len(tokens)
        while b > a + 1 and tokens[b - 1] in joiners:
            b -= 1
        spans.append((a, b))
    return spans


def commands_ready(words: list[tuple[str, float, float]], window_seconds: float, final: bool,
                   apps: dict[str, set[str]]) -> tuple[list[tuple[str, float]], list[str]]:
    """Which commands in the running transcript are complete, as ([(text, end of its last word in seconds)], words before the first
    command). A command followed by another one is complete. The last one is complete when the key has been let go, or when it names
    exactly one app and its last word ended before the end of the audio (so the word was not cut off by it)."""
    spans = split_commands(words)
    ready = []
    for k, (a, b) in enumerate(spans):
        text, end = " ".join(w for w, _, _ in words[a:b]), words[b - 1][2]
        if k == len(spans) - 1 and not final and (end > window_seconds - 0.35 or len(matching_apps(text, apps)) != 1):
            break
        ready.append((text, end))
    before = [w for w, _, _ in words[:spans[0][0]]] if spans and ready else []
    return ready, before


@dataclass(frozen=True)
class Route:
    op: str                 # one of OPS
    fast: bool              # sure enough to act without the agent (for the operations that act)
    single_p: float
    op_p: float
    app: str | None = None
    why: str = ""
    ms: int = 0
    side: str = ""                 # place_window: left, right or maximize; tile_windows: the side the app named first gets
    apps: tuple = ()               # tile_windows: the two apps, in the order they were said


def build(text: str, names: list[str], open_now: list[str] | None = None) -> dict:
    """The request body for Jev: the words, and the apps installed on this Mac, so "news" or "music" can be told from a website. Measured on
    labelled requests: with the list, websites sent to open_app fell from 14 of 26 to 0, and apps taken rose from 46 to 60 of 62."""
    questions = {"single": {"type": "noul", "instructions": SINGLE.replace("The `state`", "`request`")},
                 "op": {"type": "choice", "criteria": OPS,
                        "instructions": "Which kind of command is `request`? Choose open_app only when the thing it names is one of "
                                        "`installed_apps` (the apps installed on this Mac), and quit_app only when it is one of `running_apps` "
                                        "(the apps open now). If it names a website or an online service that is not in `installed_apps`, "
                                        "choose open_url."}}
    questions["side"] = {"type": "choice", "criteria": {"left": "The left half of the screen.", "right": "The right half of the screen.",
                                                         "maximize": "The whole screen."},
                         "instructions": "Where does the window go in `request`? (If it puts two apps side by side, answer left.)"}
    questions["first"] = {"type": "choice", "criteria": {"left": "The app named first goes on the left.", "right": "The app named first goes on the right."},
                          "instructions": "When `request` puts two apps side by side, which side does the app named FIRST in `request` get? Answer left if it does not say."}
    state = {"request": text, "installed_apps": names}
    if open_now is not None:
        state["running_apps"] = open_now
    return {"model": "jev-latest", "state": state, "questions": questions}


def _ask_jev(text: str, key: str) -> dict:
    return jevmodel.ask_wire(build(text, sorted(app_names()), sorted(running())), key, URL, TIMEOUT)


def route(text: str, key: str | None, apps: dict[str, set[str]] | None = None, ask=_ask_jev) -> Route | None:
    started = time.time()
    found = _route(text, key, apps, ask)
    if found is not None:
        tracing.span("jev.fastpath", "CHAIN", text, {"op": found.op, "fast": found.fast, "app": found.app, "single_p": round(found.single_p, 2),
                                                    "op_p": round(found.op_p, 2), "why": found.why}, started, found.ms)
    return found


def _route(text: str, key: str | None, apps: dict[str, set[str]] | None = None, ask=_ask_jev) -> Route | None:
    """None when there is no key or the call fails: the agent runs as usual."""
    if not key or isinstance(key, localjev.Local):   # a model on this Mac answers only intent until each decision is measured on it (agent/localjev.py): the rules decide this one
        return None
    started = time.time()
    try:
        answers = ask(text, key)
    except Exception as problem:
        tracing.event("fastpath", status="error", why=f"{type(problem).__name__}: {problem}"[:100])
        return None
    op = answers["op"]["choice"]
    single_p, op_p = float(answers["single"]["noul"]), float(answers["op"]["probabilities"].get(op, 0.0))
    ms = round((time.time() - started) * 1000)
    pool = (running() if apps is None else apps) if op in ("quit_app", "place_window", "tile_windows") else (apps if apps is not None else app_names())   # quitting: the apps open now
    named_app = op in ("open_app", "quit_app", "place_window") and len(matching_apps(text, pool)) == 1 or (
        op == "tile_windows" and len(named_in_order(text, pool)) == 2)
    if op == "llm" or single_p < SINGLE_AT or op_p < (OP_AT_APP if named_app else OP_AT):
        return Route(op, False, single_p, op_p, why="not sure it is one simple command", ms=ms)
    if MULTI_STEP.search(text) and op in ("scroll", "open_app", "quit_app", "place_window", "tile_windows"):
        # "open Safari and search": a second step hides behind a joining word. Only the plain joiner "and"/"y" inside a name is let through.
        said = norm(text)
        if re.search(r"\b(then|until|after|before|luego|despues|hasta que)\b", said) or re.search(r"\b(and|y)\b\s+(search|play|open|abre|busca|pon|click|type|write|scroll)", said):
            return Route(op, False, single_p, op_p, why="a second step is joined on", ms=ms)
    app = None
    if op == "tile_windows":
        pair = named_in_order(text, pool)
        if len(pair) != 2:
            return Route(op, False, single_p, op_p, why="needs exactly two apps", ms=ms)
        first = answers.get("first", {}).get("choice", "left")
        left, right = (pair[0], pair[1]) if first != "right" else (pair[1], pair[0])
        return Route(op, True, single_p, op_p, left, "ok", ms, side=first, apps=(left, right))
    if op == "place_window":
        found = matching_apps(text, pool)
        side = answers.get("side", {}).get("choice", "")
        if len(found) != 1 or side not in ("left", "right", "maximize"):
            return Route(op, False, single_p, op_p, why="no single app or side", ms=ms)
        return Route(op, True, single_p, op_p, found[0], "ok", ms, side=side)
    if op in ("open_app", "quit_app"):
        found = matching_apps(text, pool)
        if len(found) != 1:
            return Route(op, False, single_p, op_p, why="no app" if not found else f"several apps: {', '.join(found[:3])}", ms=ms)
        app = found[0]
    return Route(op, True, single_p, op_p, app, "ok", ms)
