"""The tagged text of a workflow: plain words with `@` app tags and `#` action tags. Pure functions, no AppKit, so the rules are tested once and the phone can port them
(tests/workflows/syntax_vectors.json holds the shared cases).

Stored form:   Open @[app:com.microsoft.Outlook|Outlook], list today's meetings #[send-to-app]
Display form:  Open @Outlook, list today's meetings #send-to-app        (tokens are one unit: spans are (start, end, token index) in UTF-16 units, as NSString and JS count)

    app_tag    := "@[" ("app" | "connector" | "web") ":" id "|" label "]"       label percent-encodes % ] |
    action_tag := "#[" name (":" param)? "]"                                    name := [a-z][a-z0-9-]{0,31}; param percent-encoded
    "\\@[" and "\\#[" are a literal "@[" and "#[". A bare @ or # is plain text."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote

from cornet.workflows.actions import ACTIONS

APP_TAG = re.compile(r"@\[(app|connector|web):([^|\]\s]+)\|((?:(?!@\[|#\[)[^\]|])*)\]")   # a label never contains the start of another tag: an unfinished tag does not swallow the next one
ACTION_TAG = re.compile(r"#\[([a-z][a-z0-9-]{0,31})(?::((?:(?!@\[|#\[)[^\]])*))?\]")
MAX_APPS, MAX_ACTIONS, MAX_CHARS = 8, 6, 2000


@dataclass
class Token:
    kind: str                 # "app", "connector", "web" or "action"
    id: str                   # bundle id, connector id, "web", or the action's name
    label: str = ""           # what is displayed for an app tag
    param: str | None = None  # an action's parameter, decoded


@dataclass
class Problem:
    level: str                # "error" blocks saving; "warning" does not
    code: str
    message: str
    token: int | None = None  # index into the tokens, when it is about one


@dataclass
class Parsed:
    segments: list = field(default_factory=list)   # str (plain text) or Token, in order
    errors: list[Problem] = field(default_factory=list)

    @property
    def tokens(self) -> list[Token]:
        return [s for s in self.segments if isinstance(s, Token)]


def u16(text: str) -> int:
    """Length in UTF-16 units: how NSString and JavaScript count."""
    return len(text.encode("utf-16-le")) // 2


def encode(text: str) -> str:
    return text.replace("%", "%25").replace("]", "%5D").replace("|", "%7C")


def parse(stored: str) -> Parsed:
    out, plain, i = Parsed(), [], 0

    def flush() -> None:
        if plain:
            out.segments.append("".join(plain))
            plain.clear()

    while i < len(stored):
        if stored.startswith(("\\@[", "\\#["), i):   # an escaped tag start: literal text
            plain.append(stored[i + 1:i + 3])
            i += 3
            continue
        if stored.startswith("@[", i):
            found = APP_TAG.match(stored, i)
            if found:
                flush()
                out.segments.append(Token(found.group(1), found.group(2), unquote(found.group(3))))
                i = found.end()
                continue
            out.errors.append(Problem("error", "malformed_tag", "A tag is not finished: use @ and pick an app from the list."))
        elif stored.startswith("#[", i):
            found = ACTION_TAG.match(stored, i)
            if found:
                flush()
                out.segments.append(Token("action", found.group(1), "", unquote(found.group(2)) if found.group(2) is not None else None))
                i = found.end()
                continue
            out.errors.append(Problem("error", "malformed_tag", "An action tag is not finished: use # and pick an action from the list."))
        plain.append(stored[i])
        i += 1
    flush()
    return out


def display_of(token: Token) -> str:
    if token.kind == "action":
        return f"#{token.id}" + (f"({token.param})" if token.param else "")
    return "@" + (token.label or token.id)


def to_display(parsed: Parsed) -> tuple[str, list[tuple[int, int, int]]]:
    """The text the person sees, and the span of each token: (start, end, token index)."""
    text, spans, at, index = [], [], 0, 0
    for segment in parsed.segments:
        shown = display_of(segment) if isinstance(segment, Token) else segment
        if isinstance(segment, Token):
            spans.append((at, at + u16(shown), index))
            index += 1
        text.append(shown)
        at += u16(shown)
    return "".join(text), spans


def stored_of(token: Token) -> str:
    if token.kind == "action":
        return f"#[{token.id}" + (f":{encode(token.param)}" if token.param is not None else "") + "]"
    return f"@[{token.kind}:{token.id}|{encode(token.label)}]"


def escape_paste(text: str) -> str:
    """Pasted or typed text never becomes a tag by accident: only an accepted suggestion does."""
    return text.replace("@[", "\\@[").replace("#[", "\\#[")


def from_display(text: str, spans: list[tuple[int, int, int]], tokens: list[Token]) -> str:
    """The stored text for what is in the field: plain parts escaped, tokens written out."""
    units = text.encode("utf-16-le")
    out, at = [], 0
    for start, end, index in sorted(spans):
        out.append(escape_paste(units[at * 2:start * 2].decode("utf-16-le")))
        out.append(stored_of(tokens[index]))
        at = end
    out.append(escape_paste(units[at * 2:].decode("utf-16-le")))
    return "".join(out)


def edit(spans: list[tuple[int, int, int]], selection: tuple[int, int], replacement: str) -> tuple[int, int] | None:
    """The range a change really replaces, or None when it is refused. A change that touches a token takes the whole token (so a backspace deletes it as one unit);
    typing inside a token is refused."""
    start, end = selection
    if start == end and replacement and any(a < start < b for a, b, _ in spans):
        return None
    for a, b, _ in spans:
        if start < b and end > a or (start == end and not replacement and a < start < b):   # the range touches a token (or a caret inside one is deleting)
            start, end = min(start, a), max(end, b)
    return start, end


def prompt_text(parsed: Parsed) -> str:
    """What the model is given: the words, with an app tag as its name (clipped to plain characters: a label is a name someone chose) and action tags removed."""
    parts = []
    for segment in parsed.segments:
        if isinstance(segment, Token):
            parts.append(re.sub(r"[^\w .&'-]", "", segment.label)[:40] if segment.kind != "action" else " ")
        else:
            parts.append(segment)
    text = re.sub(r"[ \t]+", " ", "".join(parts))
    return re.sub(r"\s+([,.;:!?])", r"\1", text).strip()


def uses(parsed: Parsed) -> dict:
    apps = list(dict.fromkeys(t.id for t in parsed.tokens if t.kind == "app"))
    connectors = list(dict.fromkeys(t.id for t in parsed.tokens if t.kind == "connector"))
    return {"apps": apps, "connectors": connectors, "web": any(t.kind == "web" for t in parsed.tokens), "screen": bool(apps)}


def outputs(parsed: Parsed) -> list[dict]:
    seen, out = set(), []
    for token in parsed.tokens:
        if token.kind == "action" and (token.id, token.param) not in seen:
            seen.add((token.id, token.param))
            out.append({"name": token.id, "param": token.param})
    return out


def validate(parsed: Parsed, state=lambda kind, ident: "ok") -> list[Problem]:
    """Everything wrong with the text. `state(kind, id)` says whether an app or connector is "ok", "missing", "excluded" or "signed_out"."""
    found = list(parsed.errors)
    tokens = parsed.tokens
    if not prompt_text(parsed):
        found.append(Problem("error", "no_instructions", "Say what Cornet should do."))
    if sum(len(s) for s in parsed.segments if isinstance(s, str)) > MAX_CHARS:
        found.append(Problem("error", "too_long", f"At most {MAX_CHARS} characters of instructions."))
    if sum(t.kind != "action" for t in tokens) > MAX_APPS:
        found.append(Problem("error", "too_many_apps", f"At most {MAX_APPS} apps."))
    seen_actions: set[tuple] = set()
    for index, token in enumerate(tokens):
        if token.kind == "action":
            known = ACTIONS.get(token.id)
            if known is None:
                found.append(Problem("error", "unknown_action", f"#{token.id} is not an action.", index))
                continue
            if not known[2]:
                found.append(Problem("error", "unavailable_in_v1", f"#{token.id} is coming later.", index))
            elif known[1] == "required" and not token.param:
                found.append(Problem("error", "needs_param", f"#{token.id} needs a value.", index))
            if (token.id, token.param) in seen_actions:
                found.append(Problem("warning", "duplicate_action", f"#{token.id} appears twice: it runs once.", index))
            seen_actions.add((token.id, token.param))
        elif token.kind in ("app", "connector"):
            status = state(token.kind, token.id)
            message = {"missing": f"{token.label or token.id} is not available.", "excluded": f"{token.label or token.id} is excluded in Settings > Privacy.",
                       "signed_out": f"{token.label or token.id} needs signing in again (Settings > Connectors)."}.get(status)
            if message:
                found.append(Problem("error", f"{status}_app", message, index))
    if sum(t.kind == "action" for t in tokens) > MAX_ACTIONS:
        found.append(Problem("error", "too_many_actions", f"At most {MAX_ACTIONS} actions."))
    if not seen_actions and not any(p.level == "error" and p.code == "no_instructions" for p in found):
        found.append(Problem("warning", "no_actions", "Nothing will be sent: the result is only kept in History."))
    return found
