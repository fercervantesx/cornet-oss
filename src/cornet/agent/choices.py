"""What the person is offered when a message reaches its limit of steps, and how a reply is read: stop, carry on with a fresh allowance, or carry on with no limit.
Any other next message carries on with a fresh allowance too: no word is needed."""

import re

BUDGET_QUESTION = "I have used all the steps for this message. What should I do?"
OPTION_STOP = "Stop here and do nothing more"
OPTION_CONTINUE = "Carry on with a fresh allowance of steps"
OPTION_UNLIMITED = "Carry on with no limit on steps"
UNLIMITED = re.compile(r"\b(no|without( a)?|remove( the)?|unlimited)\b.{0,24}\b(limit|cap|budget)\b|\bunlimited\b|\bsin l[ií]mite\b", re.IGNORECASE)

CONTINUE_NOTE = ("\n(Your previous message stopped because it reached its limit of steps, not because of a problem, and the task is not finished. This message has a fresh "
                 "allowance of its own: the limit in the earlier conversation no longer applies. Carry on from where it stopped unless this message says otherwise.)")
UNLIMITED_NOTE = ("\n(Your previous message stopped at its limit of steps and the person chose to carry on with no limit on steps: there is none for this message. "
                  "Carry on from where it stopped, work efficiently, and stop and say so if you find yourself going round in circles.)")


def carry_on(request: str) -> tuple[str, bool]:
    """(the note to add to the message that follows a stop at the step limit, whether it asked for no limit)."""
    unlimited = bool(UNLIMITED.search(request))
    return (UNLIMITED_NOTE if unlimited else CONTINUE_NOTE), unlimited
