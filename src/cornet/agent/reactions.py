"""The emoji Cornet puts on the person's message the moment it is taken in, only where one fits: thanks, praise or good news. An instruction, a question
or a one-word answer gets none (these are only the plain rules for when Jev, which picks the emoji, did not answer: agent/intent.py REACTIONS)."""

import re

CELEBRATE = re.compile(r"\b(thanks|thank you|thx|gracias|great (job|work)|nice (job|work)|well done|awesome|perfect|love it|"
                       r"(i|we) (got|finished|passed|won|made it|did it|shipped|launched)|it worked|it works now|good news)\b", re.IGNORECASE)


def for_request(request: str, explaining: bool) -> str | None:
    """🎉 for thanks, praise or good news; nothing otherwise. A message that also asks a question or gives an instruction is left alone: the answer matters more."""
    request = request.strip()
    if not request or explaining or "?" in request or len(request.split()) > 8:
        return None
    return "🎉" if CELEBRATE.search(request) else None
