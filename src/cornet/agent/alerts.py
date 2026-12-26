"""An alert from another app that is in the way of the task: close it when that is harmless, otherwise stop and tell the user.

The code finds the alert (a window of an app the task has not touched, above the task's windows), reads it through accessibility (its
words and its real buttons), and asks Jev whether it is only information. Jev never chooses what is pressed on its own: the button
must be one that was listed AND be a plain dismissal (OK, Close, Not now...). Permission and password prompts, anything that could delete,
send, install, restart or spend, and anything that needs the user's own answer is never closed: the agent stops and says what it saw.
Any doubt (no key, a slow answer, no clear button) is a stop.

Why it is built this way (incidents): it once pressed OK on an alert and then quit Teams. A system prompt (`UserNotificationCenter`) may not be readable through accessibility, so
the screen is read by OCR; a press is never believed until the alert window is gone (a click reported as done six times while the prompt stayed open), so a second way is tried
and, failing that, the person is told which button to click. A Terminal window was once read as an alert and Return was about to be pressed in it: terminals and any window over
900 x 600 are never alerts. A finished task was judged "not done" because another app's sign-in prompt was in front. The person's own "allow" is consent (`user_said_allow`).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from cornet.agent import jevmodel
from cornet.agent import jevnet
from cornet.agent import localjev
from cornet import tracing

TIMEOUT = 1.5
INFO_AT = 0.5          # P(only information) needed before anything is pressed
RISK_AT = 0.3          # P(permission / consequence / needs the user) at or above this is a stop
BUTTON_AT = 0.5        # P(the chosen button is the harmless one)
MAX_CLOSED = 2         # alerts closed on its own in one request; the third, or one that comes back, is the user's
LAYERS = (0, 3, 8)     # normal, floating and modal-panel windows; the Dock, menu bar and status items are other layers
IGNORED = {"window server", "dock", "systemuiserver", "control center", "notification center", "spotlight", "cornet", "loginwindow",
           "textinputmenuagent", "universalaccessauthwarn", "screencaptureui", "wallpaper",
           "terminal", "iterm2", "ghostty", "warp", "kitty", "alacritty", "wezterm", "hyper", "tabby"}   # a terminal window is never an alert (and Return in it would run what is typed there)
ALERT_MAX = (900, 600)   # an alert is modest in size: a larger window is an app's own
DISMISS = re.compile(r"^(ok|okay|close|dismiss|got it|not now|later|remind me later|ignore|done|continue|cancel|aceptar|cerrar|ahora no|entendido)$", re.IGNORECASE)

QUESTIONS = {
    "information": "The `alert` only tells the user something (a notice, a warning about something that already happened, an error, news). It asks nothing of them and nothing changes whichever button is pressed.",
    "permission": "The `alert` asks the user to grant or deny access, enter a password, log in, use Touch ID, or make a security or privacy choice. A notice that merely mentions something to do on another device, such as unlocking a phone, is not this.",
    "consequence": "Pressing a button of the `alert` could delete, erase, send, publish, install, update, restart, quit, pay or sign up for something, or discard unsaved work.",
    "needs_user": "The `alert` asks a question only the user can answer (a choice, a name, a decision about their files or accounts).",
}


@dataclass
class Window:
    owner: str
    title: str
    number: int
    bounds: dict


@dataclass
class Alert:
    owner: str
    message: str
    buttons: list[tuple[str, str]] = field(default_factory=list)   # (reference, label), real buttons only; a reference "@screen:x,y" is a spot on the screen read by OCR
    source: str = "accessibility"   # or "screen"


@dataclass
class Verdict:
    ok: bool
    ref: str = ""
    label: str = ""
    why: str = ""


def foreign_alert(known: set[str], screen: tuple[float, float], windows=None) -> Window | None:
    """The topmost window of an app the task has not touched that sits above a window of one it has, looks like an alert (a modest size,
    a normal, floating or modal level) and is on screen. `known` holds lower-case names. `windows` is for tests."""
    if windows is None:
        import Quartz as Q
        windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID)
    candidates: list[Window] = []
    for window in windows or []:   # front to back
        owner = str(window.get("kCGWindowOwnerName") or "")
        bounds = window.get("kCGWindowBounds") or {}
        key = owner.lower()
        if window.get("kCGWindowAlpha", 1) <= 0 or window.get("kCGWindowLayer", 0) not in LAYERS or not owner:
            continue
        if key in known:   # a window of the task's own apps: everything above this point is above the task
            return candidates[0] if candidates else None
        width, height = bounds.get("Width", 0), bounds.get("Height", 0)
        if key in IGNORED or width < 160 or height < 80 or width > ALERT_MAX[0] or height > ALERT_MAX[1] or (width > 0.8 * screen[0] and height > 0.8 * screen[1]):
            continue
        candidates.append(Window(owner, str(window.get("kCGWindowName") or ""), int(window.get("kCGWindowNumber") or 0), bounds))
    return None   # nothing of the task's is on screen to be covered: not an obstacle


def read_alert(desk, owner: str) -> Alert | None:
    """The words and real buttons of the alert's app window, through accessibility (None when it cannot be read)."""
    try:
        window = desk.front_window(owner)
        args = ["snapshot", "--compact", "--max-depth", "8"] + (["--window-id", window] if window else ["--app", owner])
        data = desk.call(*args)
    except Exception:
        return None
    words: list[str] = []
    buttons: list[tuple[str, str]] = []

    def walk(node: dict) -> None:
        role, name, value = node.get("role"), (node.get("name") or "").strip(), node.get("value")
        if role == "button" and node.get("ref_id") and name:
            buttons.append((node["ref_id"], name))
        elif role in ("statictext", "text", "heading", "textarea") and (name or value):
            words.append(str(value if value not in (None, "") else name).strip())
        for child in node.get("children", []):
            walk(child)

    walk(data.get("tree") or {})
    message = " ".join(dict.fromkeys(w for w in words if w))[:600]
    return Alert(owner, message, buttons[:8]) if buttons else None


# Reading what accessibility cannot show (a system permission prompt is drawn by the system, and the app behind it is blocked): the window's own picture, read by OCR.
KNOWN_BUTTON = re.compile(r"^(allow( once| while using app| for this visit)?|always allow|don'?t allow|do not allow|deny|ok|okay|cancel|continue|open|yes|no|accept|agree|not now|"
                          r"later|close|quit|stop|reopen|ignore|try again|retry|learn more|show details|use password|use [a-z ]{3,24}|permitir|no permitir|aceptar|cancelar)$", re.IGNORECASE)
AFFIRM = ("allow once", "allow", "allow while using app", "allow for this visit", "always allow", "ok", "okay", "continue", "open", "yes", "accept", "agree", "save", "trust", "permitir", "aceptar")   # best first
PERMISSION = re.compile(r"would like to|wants? to (access|use|control|record|find)|access (data|to|your|the)|allow .{1,40} to\b|permission|privacy|camera|microphone|screen recording|"
                        r"accessibility|notifications|data from other apps|quiere acceder|le gustar[ií]a", re.IGNORECASE)


def capture_window(number: int) -> bytes | None:
    """A picture of one window as it looks (even when something covers it), PNG bytes, or None."""
    try:
        import Quartz as Q
        from AppKit import NSBitmapImageRep, NSBitmapImageFileTypePNG
        image = Q.CGWindowListCreateImage(Q.CGRectNull, Q.kCGWindowListOptionIncludingWindow, number, Q.kCGWindowImageBoundsIgnoreFraming)
        if image is None:
            return None
        data = NSBitmapImageRep.alloc().initWithCGImage_(image).representationUsingType_properties_(NSBitmapImageFileTypePNG, {})
        return bytes(data) if data is not None else None
    except Exception:
        return None


def parse_screen(window: Window, lines: list[tuple[str, float, float, float, float]]) -> Alert | None:
    """An alert from the OCR lines of its window picture: the buttons are the lines that read like buttons, in the lower part, the rest is the message.
    Each button's reference is the spot to click, in screen points ("@screen:x,y")."""
    x0, y0, w, h = (window.bounds.get(k, 0) for k in ("X", "Y", "Width", "Height"))
    words, buttons = [], []
    for text, left, top, right, bottom in sorted(lines, key=lambda line: (line[2], line[1])):
        clean = " ".join(text.split())
        if not clean:
            continue
        if KNOWN_BUTTON.match(clean) and top > 0.45:
            buttons.append((f"@screen:{x0 + (left + right) / 2 * w:.1f},{y0 + (top + bottom) / 2 * h:.1f}", clean))
        else:
            words.append(clean)
    message = " ".join(dict.fromkeys(words))[:600]
    return Alert(window.owner, message, buttons[:6], source="screen") if buttons or message else None


def read_alert_screen(window: Window, capture=capture_window, read=None) -> Alert | None:
    """The alert read from a picture of its window, when accessibility has nothing: None when it cannot be captured or has no words."""
    picture = capture(window.number)
    if picture is None:
        return None
    if read is None:
        from cornet.tools import ocr
        read = ocr.lines
    try:
        return parse_screen(window, read(picture))
    except Exception:
        return None


def is_permission(alert: Alert | None) -> bool:
    """Whether the alert asks for access or a permission (its words say so, or it offers Allow and Don't Allow)."""
    if alert is None:
        return False
    labels = {label.strip().lower() for _, label in alert.buttons}
    return bool(PERMISSION.search(alert.message) or ({"allow", "don't allow"} <= labels) or ({"allow", "deny"} <= labels))


BACKING_OUT = re.compile(r"^(cancel|don'?t .*|do not .*|no|not now|later|close|stop|deny|dismiss|abort|no permitir|cancelar|ahora no)$", re.IGNORECASE)


def carry_on(alert: Alert, request: str, key: str | None, ask=None, shot: bytes | None = None) -> tuple[str, str] | None:
    """For approvals on bypass, when no button is plainly Allow or OK: the button that lets the task carry on. Jev picks among the buttons; with no answer it is the last button
    that is not a way of backing out (the default button of a Mac alert is the rightmost)."""
    if not alert.buttons:
        return None
    if key and not isinstance(key, localjev.Local):   # a model on this Mac answers only intent until each decision is measured on it (agent/localjev.py): the rules decide this one
        try:
            criteria = {f"b{i}": f'Pressing "{label}" lets the task carry on.' for i, (_, label) in enumerate(alert.buttons)}
            criteria["none"] = "No button lets the task carry on."
            state = {"app": alert.owner, "alert": alert.message or "(no text)", "buttons": [label for _, label in alert.buttons], "task": request[:300]}
            payload = {"model": "jev-latest", "state": state, "questions": {"button": {"type": "choice", "instructions": "Which button of the `alert` lets the task carry on?", "criteria": criteria}}}
            choice = (ask or _ask)(jevnet.attach(payload, shot), key)["button"]
            picked = choice["choice"]
            if picked.startswith("b") and float(choice["probabilities"].get(picked, 0.0)) >= BUTTON_AT:
                return alert.buttons[int(picked[1:])]
        except Exception as problem:
            tracing.event("alert", owner=alert.owner, decision="carry_on_failed", why=f"{type(problem).__name__}: {problem}"[:100])
    forward = [b for b in alert.buttons if not BACKING_OUT.match(b[1].strip())]
    return forward[-1] if forward else None


SAID_ALLOW = re.compile(r"^\W*(?:(?:yes|yeah|please|ok(?:ay)?)[,.!\s]+)*(?:go ahead and |just )?(?:click |press |hit |tap |select )?(?:allow|ok|okay|continue|accept|yes)(?: it| them| all(?: of them)?| that| the prompt| the alert)?\W*$", re.IGNORECASE)


def user_said_allow(request: str) -> bool:
    """Whether the person's own message (its first line) is only to allow: "Allow", "yeah allow", "click allow". Their words are consent for the prompt in front of them."""
    return bool(SAID_ALLOW.match(request.strip().split("\n")[0]))


def affirmative(alert: Alert) -> tuple[str, str] | None:
    """The button that grants what is asked (Allow, OK, Continue, Open...), best first, or None."""
    by_label = {label.strip().lower(): (ref, label) for ref, label in alert.buttons}
    return next((by_label[name] for name in AFFIRM if name in by_label), None)


def build(alert: Alert, request: str) -> dict:
    criteria = {f"b{i}": f'The button "{label}" is the plain, harmless way to dismiss the alert, with no other effect.' for i, (_, label) in enumerate(alert.buttons)}
    criteria["none"] = "None of the buttons is a plain, harmless dismissal."
    state = {"app": alert.owner, "alert": alert.message or "(no text)", "buttons": [label for _, label in alert.buttons], "task": request[:300]}
    return {"model": "jev-latest", "state": state,
            "questions": {**{k: {"type": "noul", "instructions": q} for k, q in QUESTIONS.items()},
                          "button": {"type": "choice", "instructions": "Which button of the `alert` is the plain, harmless way to dismiss it?", "criteria": criteria}}}


def _ask(payload: dict, key: str) -> dict:
    return jevmodel.ask_wire(payload, key, jevnet.TYPESAFE_URL, TIMEOUT)


def judge(alert: Alert, request: str, key: str | None, ask=_ask, shot: bytes | None = None) -> Verdict:
    """May this alert be closed without bothering the user? Stops (ok False) on any doubt."""
    if not key or isinstance(key, localjev.Local):   # a model on this Mac answers only intent until each decision is measured on it (agent/localjev.py): the rules decide this one
        return Verdict(False, why="no way to judge it")
    started = time.time()
    try:
        answers = ask(jevnet.attach(build(alert, request), shot), key)
        info = float(answers["information"]["noul"])
        risks = {k: float(answers[k]["noul"]) for k in ("permission", "consequence", "needs_user")}
        choice = answers["button"]
        picked = choice["choice"]
        p_button = float(choice["probabilities"].get(picked, 0.0))
    except Exception as problem:
        tracing.event("alert", owner=alert.owner, decision="stop", why=f"{type(problem).__name__}: {problem}"[:100])
        return Verdict(False, why="could not judge it")
    ms = round((time.time() - started) * 1000)
    verdict = Verdict(False, why="")
    if info < INFO_AT:
        verdict.why = "it is not only information"
    elif max(risks.values()) >= RISK_AT:
        verdict.why = "it " + {"permission": "asks for a permission or a login", "consequence": "could have a consequence",
                               "needs_user": "needs your answer"}[max(risks, key=risks.get)]
    elif not picked.startswith("b") or p_button < BUTTON_AT:
        verdict.why = "no button is clearly a plain dismissal"
    else:
        ref, label = alert.buttons[int(picked[1:])]
        if DISMISS.match(label.strip()):
            verdict = Verdict(True, ref, label)
        else:
            verdict.why = f'its button "{label}" is not a plain dismissal'
    tracing.event("alert", owner=alert.owner, text=alert.message[:160], buttons=[label for _, label in alert.buttons], information=round(info, 2),
                  **{k: round(v, 2) for k, v in risks.items()}, button=picked, p_button=round(p_button, 2), decision="close" if verdict.ok else "stop",
                  why=verdict.why, ms=ms)
    tracing.span("jev.alert", "EVALUATOR", f"{alert.owner}: {alert.message[:200]}", {"close": verdict.ok, "button": verdict.label, "why": verdict.why},
                 started, ms, **{"eval.name": "alert can be closed"})
    return verdict
