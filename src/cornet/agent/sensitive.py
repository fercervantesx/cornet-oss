"""Which actions always ask, even though Cornet otherwise acts on its own (agent/gate.py _gate).

A deliberately cautious guess from what the action names: the words on a control (from the accessibility tree), the keys
pressed, the text typed. It can be wrong both ways; the "ask before every action" setting is the way to be strict, and Esc
always stops. Clicks by screen position say nothing about their target, so they are not classified here.
"""

import re

# Words on a control or menu item that mean something hard to undo, or that leaves the Mac.
RISKY = re.compile(
    r"\b(send|delete|remove|erase|trash|empty|discard|buy|purchase|pay|order|checkout|subscribe|submit|post|publish|share|"
    r"invite|transfer|withdraw|donate|uninstall|install|format|reset|restart|shut ?down|log ?out|sign ?out|quit|force quit|"
    r"unlock|allow access|grant|authorize|confirm payment|place order|reply all|forward)\b", re.IGNORECASE)
SECRET_FIELD = re.compile(r"\b(password|passcode|pin|cvv|cvc|security code|card number|credit card|ssn|social security|secret|token)\b", re.IGNORECASE)
CARD_NUMBER = re.compile(r"\b(?:\d[ -]?){13,19}\b")
# Keys that delete or send or quit in nearly every app.
RISKY_KEYS = {("q", ("cmd",)), ("delete", ("cmd",)), ("backspace", ("cmd",)), ("delete", ("cmd", "shift")),
              ("return", ("cmd",)), ("enter", ("cmd",)), ("q", ("cmd", "shift")), ("q", ("cmd", "option"))}


QUIT_ASKED = re.compile(r"\b(close|quit|exit|kill|shut down|cierra|cerrar|cierre|salir|sal de|termina)\b", re.IGNORECASE)


def is_quit(data: dict) -> bool:
    """Cmd+Q (or Cmd+Option+Q, Cmd+Shift+Q), the keys that quit the front app."""
    key, mods = _combo(str(data.get("key", "")), (data.get("modifiers") or []))
    return key == "q" and "cmd" in mods


def _combo(key: str, modifiers) -> tuple[str, tuple]:
    mods = tuple(sorted({"command": "cmd", "control": "ctrl", "alt": "option", "opt": "option"}.get(m.lower(), m.lower()) for m in modifiers))
    return key.lower(), mods


def reason(action: str, data: dict, described: str = "") -> str | None:
    """Why this action must be asked about, or None. `described` is the control's text, for press_control and type_into."""
    if action == "code_task":   # a coding agent can run anything in a project: the user always decides
        return f"it would start a coding session in {data.get('project', 'a project')} to {str(data.get('task', ''))[:140]}"
    if action in ("press_control", "browser_click") and RISKY.search(described):
        return f"it would {described}"
    if action in ("type_into", "browser_fill"):
        if SECRET_FIELD.search(described):
            return f"it would type into {described}"
        if CARD_NUMBER.search(str(data.get("text", ""))):
            return "it would type what looks like a card number"
    if action == "type_text" and CARD_NUMBER.search(str(data.get("text", ""))):
        return "it would type what looks like a card number"
    if action == "press_key":
        key, mods = _combo(str(data.get("key", "")), (data.get("modifiers") or []))
        if any(key == k and set(mods) == set(m) for k, m in RISKY_KEYS):
            return f"it would press {'+'.join([*mods, key])}"
    return None
