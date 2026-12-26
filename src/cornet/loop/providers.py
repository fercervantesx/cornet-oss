"""The model a request goes to: the profile built from Settings (models.toml for the command line), the one-time consent to send
screenshots off this Mac, and the check of a provider's key."""

import json
import tomllib

from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from cornet.keys import get_key
from cornet.paths import ROOT
from cornet.settings import BASE_URLS, PROVIDER_EXAMPLES


CONFIG = ROOT / "models.toml"
GEMINI_KEY_PAGE = "https://aistudio.google.com/apikey"   # where a person makes a free Gemini key
KEY_PAGES = {"anthropic": "https://console.anthropic.com/settings/keys", "openai": "https://platform.openai.com/api-keys",
             "openrouter": "https://openrouter.ai/keys"}   # where the person makes the key of each of the others
KEYED = ("gemini", "anthropic", "openai", "openrouter", "custom")   # providers with a key in the Keychain (a custom server may have none)
LOCAL_HOSTS = ("localhost", "127.0.0.1")   # a custom server at one of these runs on this Mac


def load_profile(name: str) -> dict:
    return tomllib.loads(CONFIG.read_text())[name]


def profile_names() -> list[str]:
    return list(tomllib.loads(CONFIG.read_text()))


def coord_space_for(provider: str, model_id: str) -> str:
    """Gemma and Gemini answer on a 0-1000 scale, and so does a local model; Claude and OpenAI-style models answer in pixels of the image they were shown.
    OpenRouter and a custom server may host Gemini or Gemma, which still answer on the 0-1000 scale: their name says so."""
    name = model_id.lower()
    return "norm1000" if provider in ("local", "gemini", "") or "gemini" in name or "gemma" in name else "abs_resized"


def profile_for(settings: dict) -> dict:
    # The model comes from the settings window: a provider, a model name, and the person's own key kept in the Keychain (none for a local model).
    provider = settings["provider"]
    profile = {"provider": provider, "model_id": settings["model_id"], "explain_model_id": settings.get("explain_model_id", ""),
               "coord_space": coord_space_for(provider, settings["model_id"]), "max_edge": 1568,
               "api_key": get_key(provider) if provider in KEYED else None}
    if provider == "custom":
        profile["base_url"] = settings.get("base_url", "").strip()
    return profile


def check_key(provider: str, key: str, base_url: str = "") -> tuple[list[str], str]:
    """(the model ids the provider lists, "") when it accepts the key, else ([], one sentence for the person). It asks only for the list of
    models, which costs nothing; Settings fills its model menu from the same answer. A custom server may take no key."""
    name = {"anthropic": "Anthropic", "openai": "OpenAI", "openrouter": "OpenRouter"}.get(provider)
    try:
        if provider == "anthropic":
            import anthropic
            ids = [model.id for model in anthropic.Anthropic(api_key=key, base_url=BASE_URLS["anthropic"], timeout=10, max_retries=0).models.list(limit=100).data]
        else:
            base = (BASE_URLS.get(provider) or base_url).strip().rstrip("/")
            if not base.startswith(("http://", "https://")):
                return [], "Type the server's address first, for example http://localhost:1234/v1."
            ids = [model["id"] for model in _get(f"{base}/models", key)["data"]]
            if provider == "openai":   # the list holds sound, picture and embedding models too
                ids = [i for i in ids if not any(word in i for word in ("embed", "whisper", "tts", "dall-e", "moderation", "transcribe", "realtime", "audio", "image"))]
        return sorted(set(ids)), ""
    except (ValueError, KeyError, TypeError):
        return [], "That address answered, but not like an OpenAI-compatible server. Check it: it usually ends in /v1."
    except Exception as problem:
        code = getattr(problem, "code", None)
        code = code if isinstance(code, int) else getattr(problem, "status_code", None)
        if code in (401, 403):
            return [], f"{name or 'The server'} didn't accept that key. Copy it again and paste it here."
        if code == 404 and provider == "custom":
            return [], "That address didn't answer like an OpenAI-compatible server. Check it: it usually ends in /v1."
        return [], f"I can't reach {name or 'the server'} right now. Check your internet (or that the server is running) and try again."


def _get(url: str, key: str):
    with urlopen(Request(url, headers={"Authorization": f"Bearer {key}"} if key else {}), timeout=10) as reply:
        return json.load(reply)


def check_gemini_key(key: str) -> str:
    """"" when Google accepts the key, else one sentence for the person. Asks Google for a model, which costs nothing."""
    from google import genai
    try:
        genai.Client(api_key=key, http_options={"timeout": 10_000}).models.get(model=PROVIDER_EXAMPLES["gemini"])
        return ""
    except Exception as problem:
        code = getattr(problem, "code", None)
        if code in (400, 401, 403) or "API key not valid" in str(problem):
            return "Google didn't accept that key. Copy it again and paste it here."
        return "I can't reach Google right now. Check your internet and try again."


def has_consent(settings: dict, provider: str, base_url: str = "") -> bool:
    """Screenshots of the user's screen leave this Mac for every provider except a local model, and a custom server on this Mac
    (localhost or 127.0.0.1): ask once per provider."""
    on_this_mac = provider == "local" or (provider == "custom" and urlsplit(base_url).hostname in LOCAL_HOSTS)
    return on_this_mac or provider in settings.get("consented", [])


def destination_of(provider: str) -> str:
    """Who receives the screenshots, in the consent question."""
    from cornet.settings import PROVIDERS
    if provider == "local":
        return "a model on this Mac"
    return {"gemini": "Google Gemini", "chatgpt": "OpenAI (your ChatGPT plan)"}.get(provider) or next((name for name, code in PROVIDERS if code == provider), provider)


def ask_consent(provider: str) -> bool:
    """The one-time question (main thread). A yes is remembered in settings."""
    from AppKit import NSAlert
    from cornet.settings import load_settings, save_settings
    destination = destination_of(provider)
    alert = NSAlert.alloc().init()
    alert.setMessageText_("Send screenshots to the model?")
    alert.setInformativeText_(
        f"To see your screen, Cornet sends screenshots of it, and what you ask, to {destination}. They can show anything "
        "on your screen, including private things. Choose a local model in Settings to keep everything on this Mac.")
    alert.addButtonWithTitle_("Allow")
    alert.addButtonWithTitle_("Don't allow")
    if alert.runModal() != 1000:   # NSAlertFirstButtonReturn
        return False
    saved = load_settings()
    save_settings({**saved, "consented": [*saved.get("consented", []), provider]})
    return True
