"""The agreement shown on the first launch (and again whenever the terms change): the license and the privacy notes, and in plain words
what leaves the Mac. The welcome window (onboarding.py) shows it as its first step; a yes is stored as the version agreed to."""

from __future__ import annotations

from cornet.settings import load_settings, save_settings

TERMS_VERSION = "oss-2"   # bump when LICENSE or docs/PRIVACY.md change in a way people must accept again
REPO = "https://github.com/fercervantesx/cornet-oss"   # the public repository
TERMS_URL = REPO + "/blob/main/LICENSE"
PRIVACY_URL = REPO + "/blob/main/docs/PRIVACY.md"

SUMMARY = ("Cornet looks at your screen and clicks and types for you, so it can make mistakes: check what matters.\n\n"
           "Cornet has no servers and no account. What you say is turned into text on this Mac. To answer, Cornet sends screenshots and what you "
           "ask to the AI you choose: a model on this Mac (nothing leaves it), or a service you pick and give your own key or ChatGPT sign-in to "
           "(Google Gemini, Anthropic, OpenAI, OpenRouter, or a server of your own). That service receives them, under its own terms. "
           "Apps you exclude in Settings > Privacy are never captured.\n\n"
           "Cornet is free, open-source software, provided as is, without warranty.")


def needed(settings: dict) -> bool:
    return settings.get("agreed_terms") != TERMS_VERSION


def agree() -> None:
    save_settings({**load_settings(), "agreed_terms": TERMS_VERSION})
