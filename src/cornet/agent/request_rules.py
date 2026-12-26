"""Rules that read the request's own words: is it a question to explain, does the person want a page, do they want a service
connected; and which apps show text somebody else wrote."""

import re

from cornet.agent import intent


WANTS_CONNECTOR = re.compile(r"\b(?:integrat\w*|connectors?|mcp)\b|\b(?:connect|link|hook up)\s+(?:you|cornet|this)\s+(?:to|with|up)\b", re.IGNORECASE)
CONTENT_APPS = {"Safari", "Google Chrome", "Firefox", "Arc", "Brave Browser", "Microsoft Edge", "Chromium", "Opera", "Mail", "Messages", "Slack",
                "Microsoft Teams", "Discord", "WhatsApp", "Telegram", "Signal", "Microsoft Outlook", "Spark", "Preview", "Notion"}   # apps that show what others wrote
QUESTION_WORDS = ("how", "what", "why", "where", "which", "cómo", "qué", "por qué", "dónde", "cuál")
GREETING = re.compile(r"^(?:(?:hey|hi|hello|ok|okay|so|well|oye|hola|vale|bueno)\b[\s,!.]*)?(?:cornet\b[\s,!.]*)?", re.IGNORECASE)
POLITE = re.compile(r"^(?:(?:please|por favor)\s+)?(?:(?:can|could|would) you|(?:me )?(?:puedes|podr[ií]as|podr[ií]a)|i(?:'d| would) like you to|quiero que me)\s+(?:please\s+)?", re.IGNORECASE)
EXPLAIN_VERBS = ("explain", "tell me", "show me how", "walk me through", "teach me", "describe", "help me understand", "how to ",
                 "explica", "expl\u00edca", "dime", "cu\u00e9ntame", "mu\u00e9strame c\u00f3mo", "ens\u00e9\u00f1ame", "gu\u00edame", "descr\u00edbeme")


# A task of finding things out on the web and comparing sellers ("find me a reasonably priced watch", "is it cheaper on eBay"): it needs the browser, so it is
# handled as a task even when the decision model reads it as a question. What to do once it is one is the web-research skill (skills/web-research),
# which loads on this same pattern.
RESEARCH = re.compile(r"\b(?:find|look\s+for|search\s+for|hunt\s+for|track\s+down|check|compare|get\s+me|busca\w*|encuentra\w*|compara\w*)\b[^?.!]{0,90}?"
                      r"\b(?:price\w*|cheap\w*|cheaper|deals?|for\s+sale|in\s+stock|buy|cost\w*|msrp|best\s+offer|listing\w*|precio\w*|barat\w*|comprar)\b", re.IGNORECASE)


# "Open Safari", "launch the Calculator": a request that is only to open an app. "Open TextEdit, type a note and save it" is not: opening is its first step.
OPEN_VERB = re.compile(r"^\W*(?:(?:please|can you|could you|por favor)\s+)*(?:open|launch|start|abre|abrir|lanza|inicia)\b", re.IGNORECASE)
MORE_THAN_OPENING = re.compile(r"[,;:]|\b(?:and|then|after|so|type|write|save|create|make|click|search|play|go|send|put|add|y|luego|escribe|guarda|crea)\b", re.IGNORECASE)


def is_open_only(text: str) -> bool:
    """True when the whole request is to open an app (and nothing else): only then is "the app came to the front" the end of the task."""
    return bool(OPEN_VERB.match(text)) and not MORE_THAN_OPENING.search(OPEN_VERB.sub("", text, count=1))


def is_research_task(text: str) -> bool:
    return bool(RESEARCH.search(text)) and not text.strip().lower().startswith(("how ", "what is ", "why "))


def is_explanation_request(text: str) -> bool:
    # Questions like "how do I save?" and asks like "can you explain how..." are explained, never acted on. A request to do
    # something ("can you save it?") is not matched here, so it can still act after the user asks.
    t = " ".join(text.strip().lower().split())
    t = GREETING.sub("", t, count=1).lstrip("\u00bf\u00a1 ")
    t = POLITE.sub("", t, count=1).lstrip("\u00bf\u00a1 ")
    if t.endswith("?") and t.startswith(QUESTION_WORDS):
        return True
    return t.startswith(EXPLAIN_VERBS)


LONG_TASK = re.compile(r"\b(as a project|unsupervised|without (?:my |any )?supervision|overnight|while i(?:'m| am) (?:away|out|asleep|gone)|no need to check (?:in )?with me)\b", re.IGNORECASE)
BIG_MAKING = re.compile(r"\b(?:make|create|build|generate|produce|design|compose|put together|prepare|develop|need|want|get me|give me|i'd like|crea|haz|genera|dise[ñn]a|necesito|quiero)\b.{0,60}?\b(?:whole|entire|full|complete|todo un|toda una)\s+(?:\w+\s+)?"
                        r"(?:library|collection|catalog(?:ue)?|kit|pack|suite|series|biblioteca|colecci[oó]n)\b", re.IGNORECASE | re.DOTALL)


def is_long_task(text: str) -> bool:
    """A request that says it is a big job to be left alone with, or asks to make a whole library or collection of something (the plain rules: the decision model adds its own reading where it runs)."""
    return bool(LONG_TASK.search(text) or BIG_MAKING.search(text)) and not is_explanation_request(text)


FILE_FOLLOWUP = re.compile(r"\b(where|find|show|open|share|send|zip|upload|attach|navigate|go to|use|give)\b.{0,60}\b(them|those|it|files?|sounds?|folder|zip|what you made|the (?:library|project))\b|"
                           r"\b(them|those|the files?|the sounds?)\b.{0,40}\b(where|open|share|send|zip|upload)\b", re.IGNORECASE)


def is_file_followup(text: str) -> bool:
    """A request about files that were just made ("where are they?", "zip those", "open the folder"): said to act on them, whatever the question words suggest."""
    return bool(FILE_FOLLOWUP.search(text))


WANTS_PAGE = re.compile(r"\b(animat\w*|3d|three.?d|diagram|chart|graph|plot|simulat\w*|prototype|mock-?up|visuali[sz]\w*|illustrat\w*|interactive|infographic|timeline|slide ?show)\b", re.I)
PAGE_HINT = intent.HINTS["wants_page"]   # the sentence the decision model adds to the request when it scores "wants a page" high
