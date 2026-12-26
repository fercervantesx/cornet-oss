"""How Cornet writes prose of its own into a field, a document or a terminal.

The rules are a short version of the pattern categories in the Humanizer skill (github.com/blader/humanizer, MIT), kept small.
`clean` applies the few that can be done mechanically, to text the model marked as prose it wrote
(never to what the user dictated, or to code, commands, paths or URLs).
"""

import re

# The rules for prose Cornet writes itself are the writing-prose skill (skills/writing-prose), loaded when the request is about writing. This one stays on
# in every request: what the person dictated, and code, commands, paths, URLs and numbers, is typed exactly.
DICTATION = "Type exactly what the user dictated, and code, commands, paths, URLs, numbers and search queries, word for word. "

_DASH = re.compile(r"\s*[—–]\s*")   # em and en dashes used as connectors
_CLOSERS = re.compile(r"\s*(?:I hope this helps[^.!\n]*[.!]?|Let me know if you (?:need|have|would like|want)[^.!\n]*[.!]?|"
                      r"Feel free to (?:reach out|ask)[^.!\n]*[.!]?)\s*$", re.IGNORECASE)


def clean(text: str) -> str:
    """The mechanical part: straight quotes, no dash connectors, no chatbot closer, no stray emoji. Word choice is the model's job."""
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    text = _DASH.sub(", ", text)
    text = _CLOSERS.sub("", text)
    text = re.sub(r"[\U0001F300-\U0001FAFF☀-➿️]", "", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()
