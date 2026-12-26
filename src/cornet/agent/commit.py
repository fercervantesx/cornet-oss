"""Spotting the moment a request is about to be committed: a form sent, an order placed, a post published.

Once it happens the form is gone, so a check afterwards cannot tell what was missing. The agent looks at what the action is about
to do (the control it presses, the word under the click, the Return key inside a browser form) and, for these, checks the request
against the form's contents first (agent/gate.py _gate_commit).
"""

import re

# Words on a control that finish something and cannot be taken back. Narrower than sensitive.RISKY, which also asks the user:
# this list decides when Cornet checks its own work.
COMMIT = re.compile(r"\b(send|submit|post|publish|place order|pay|buy|purchase|check ?out|confirm|register|sign ?up|book|reserve|apply)\b",
                    re.IGNORECASE)
BROWSERS = {"Safari", "Google Chrome", "Firefox", "Arc", "Brave Browser", "Microsoft Edge", "Chromium", "Opera"}
# Return in these, inside a web form, sends the form.
SUBMITTING_FOCUS = ("TextField", "PopUpButton", "ComboBox", "CheckBox", "SearchField", "RadioButton")


def commits(label: str) -> bool:
    return bool(label and COMMIT.search(label))


def return_submits(app: str | None, where: str) -> bool:
    """Pressing Return now would send a web form: a browser in front, and the focus in a field that takes Return as 'send'."""
    return app in BROWSERS and any(f"focus: {role}" in where for role in SUBMITTING_FOCUS)
