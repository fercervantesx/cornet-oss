"""Settings storage and the lists the settings window offers. API keys live in the Keychain, not here."""

import json

from pathlib import Path

SETTINGS = Path.home() / "Library/Application Support/Cornet/settings.json"
DEFAULTS = {"workflows_paused": False, "memory_summary": True,   # running notes of the conversation, written by a small model call after each request (agent/recap.py)
             "provider": "", "model_id": "gemini-flash-lite-latest",   # "" = not chosen yet: the first-run guide asks (Settings > Model changes it)
            "base_url": "",   # the address of the "custom" provider: an OpenAI-compatible server (Settings > Model)
            "mic": None, "output": None,
            "approval_mode": "ask", "plan_steps": 5,   # "ask" (every action, the default), "auto" (only the risky ones, Jev scores them) or "bypass" (nothing); see approval_mode()
              # off: only sensitive actions and plans longer than plan_steps ask (agent/gate.py _gate)
            "language": "auto", "last_error": "", "tried": False,   # tried: a first request was made (the welcome guide's last step)
            "onboarded": False, "onboarding_step": "",   # the welcome window was finished; the step it last showed (it resumes there after a restart)
            "talk_key": "left option", "request_key": "F4", "answer_timeout": 0, "web_access": False, "scripting": True, "coding_sessions": False,
            "silence_end": 1.5,   # seconds of quiet that end the listening; mic None = the system default
            "excluded_apps": [],   # apps Cornet ignores (exclusions.py, Settings > Privacy)
            "voice_model": "auto",   # Settings > Voice: which voice Cornet speaks with (voice_models.py); auto = this Mac's own
            "skills_off": [],   # ids of skills the person switched off (Settings > Skills)
            "show_in_recordings": False,   # Settings > General: Cornet's own windows appear in screen recordings (selfhide.py); off, they are hidden from every capture
            "accent": "#408CFF",   # Settings > General: the colour of the dot and its trail
            "pointer_trail": True,   # Settings > General: a trail follows the pointer while you talk, and where it went is context for a request that says "this"
            "local_decisions": False,   # the small decision questions (explain or act, risk, alerts, is it done) go to Cornet's own model engine when it is running (agent/localjev.py), instead of TypeSafe or the rules alone
            "verifier": "llm",   # who checks that a task is done: "llm" (the assistant model) or "jev" (developer builds; sends the check screenshot to TypeSafe, jev_check.py)
            "live_commands": True, "live_engine": "auto",   # live speech engine: "auto" (Moonshine for English, Whisper when the last request was Spanish or the language is Spanish), "moonshine", "whisper"
             "intent_check": True, "intent_ask": True, "hindsight_memory": False, "browser_agent": True, "hindsight_url": "http://localhost:8899", "cua_background": False, "fastpath": "on",   # developer-only switches (Settings > Developer)
            "talk_mode": "tap",   # "tap": press the talk key, listening ends on a pause or a second press; "hold": push-to-talk, listening ends when the key is let go
            "remote_enabled": False, "remote_port": 8567, "keep_awake": True,   # remote port matches PROTOCOL.md (remote.PORT)
            "voice_en": "", "voice_es": "",   # a macOS voice identifier, "" = the best installed
            "keep_history": True, "memory": True,   # Cornet keeps notes between conversations (memory.py)
            "away_phone": True, "away_phone_after": 60,   # coding-harness pings: also tell the phone, after this many seconds
            "consented": []}   # providers the user agreed may receive screenshots (a local model runs here, so it needs none)
# A local model runs on this Mac; every other provider is reached with the person's own key (a custom server may need none).
# DeepSeek is not an entry of its own: its API takes no images and Cornet sends a screenshot every round. It can still be reached
# through OpenRouter or "custom" with a model that does.
# "local:<engine>" entries are the models on this Mac, one entry per engine (agent/local_model.ENGINES); what is saved is provider "local" and the model id.
PROVIDERS = [("Cornet built-in", "local:llama"), ("Ollama", "local:ollama"), ("Strata", "local:strata"), ("LM Studio", "local:lmstudio"),
             ("llama.cpp server", "local:llamacpp"), ("Jan", "local:jan"), ("vLLM", "local:vllm"),
             ("Google Gemini (your key)", "gemini"), ("Anthropic Claude (your key)", "anthropic"),
             ("OpenAI (your key)", "openai"), ("ChatGPT plan", "chatgpt"), ("OpenRouter (your key)", "openrouter"), ("Another OpenAI-compatible server", "custom")]   # "chatgpt": signed in with ChatGPT, no key (agent/chatgpt_auth.py)
PROVIDER_EXAMPLES = {"local": "gemma-4-12b", "gemini": "gemini-flash-lite-latest", "anthropic": "claude-haiku-5-5", "openai": "", "chatgpt": "", "openrouter": "", "custom": ""}   # "": left blank until the key check lists the models
BASE_URLS = {"anthropic": "https://api.anthropic.com", "openai": "https://api.openai.com/v1", "chatgpt": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1"}   # "custom" has the address the person gives (the base_url setting). Always given to the client, so an ANTHROPIC_BASE_URL or OPENAI_BASE_URL in the environment cannot redirect the screenshots
REMOVED_PROVIDERS = ("bedrock", "gemini-live")   # no longer offered: settings that used them move to Gemini


def key_account(provider: str) -> str:
    return provider   # the Keychain account of a provider's key
LANGUAGES = [("Auto-detect", "auto"), ("English", "en"), ("Spanish", "es")]
SYSTEM_DEFAULT = "System default"
OLD_MODELS = {"gemma-local": "gemma4:12b", "qwen-local": "qwen3.5:9b"}  # settings written before providers


def load_settings() -> dict:
    if not SETTINGS.exists():
        return dict(DEFAULTS)
    saved = json.loads(SETTINGS.read_text())
    if "provider" not in saved:  # migrate: settings from the old model-profile popup
        saved["provider"] = "local"
        saved["model_id"] = OLD_MODELS.get(saved.pop("model", ""), DEFAULTS["model_id"])
    if saved["provider"] == "ollama":   # Ollama was replaced by the model engine inside Cornet; its model names are not ours
        saved["provider"], saved["model_id"] = "local", PROVIDER_EXAMPLES["local"]
    if saved["provider"] in ("cornet-cloud", "fireworks"):   # Cornet Cloud is gone: not chosen, so the first-run guide asks again
        saved["provider"] = ""
    if saved["provider"] in REMOVED_PROVIDERS:   # a provider that is gone: Gemini, with the user's Gemini key if they have one
        saved["provider"], saved["model_id"] = "gemini", PROVIDER_EXAMPLES["gemini"]
    for key in ("speech_model", "voice_model"):   # Cornet Cloud's hosted hearing and voice are gone: automatic
        if saved.get(key) == "cloud":
            saved[key] = "auto"
    if saved.get("answer_timeout") == 8:   # the old default: answers now stay until the user closes them
        saved["answer_timeout"] = 0
    saved.pop("region", None)   # only Bedrock used it
    if "approval_mode" not in saved:   # migrate: two checkboxes became one setting with three levels
        saved["approval_mode"] = "bypass" if saved.get("skip_approvals") else "auto" if saved.get("auto_approvals") else "ask"
    return {**DEFAULTS, **saved}


APPROVAL_MODES = ("ask", "auto", "bypass")


def approval_mode(settings: dict) -> str:
    """How much Cornet asks: "ask" before every action, "auto" only before risky ones (a word list and, with your own TypeSafe key, Jev), "bypass" never."""
    mode = settings.get("approval_mode")
    return mode if mode in APPROVAL_MODES else "ask"


def save_settings(settings: dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2))
