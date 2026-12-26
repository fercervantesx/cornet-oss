"""Model profiles, the check of a Gemini key, and consent to send screenshots (loop/providers.py)."""

import pytest

from cornet.loop.providers import load_profile


def test_profiles_load():
    assert load_profile("small-local")["model_id"] == "gemma-4-e4b"


def test_consent_is_needed_for_every_provider_except_a_local_model():
    from cornet.loop.providers import has_consent
    assert has_consent({}, "local")
    assert not has_consent({}, "gemini")
    assert has_consent({"consented": ["gemini"]}, "gemini")


def test_a_profile_carries_the_persons_own_gemini_key_and_nothing_for_a_model_on_this_mac(monkeypatch):
    from cornet.loop import providers
    from cornet.settings import DEFAULTS
    asked = []
    monkeypatch.setattr(providers, "get_key", lambda account: asked.append(account) or "my-key")
    gemini = providers.profile_for({**DEFAULTS, "provider": "gemini", "model_id": "gemini-flash-latest"})
    assert gemini["api_key"] == "my-key" and asked == ["gemini"] and gemini["model_id"] == "gemini-flash-latest"
    assert gemini["coord_space"] == "norm1000" and "base_url" not in gemini
    local = providers.profile_for({**DEFAULTS, "provider": "local", "model_id": "gemma-4-12b"})
    assert local["api_key"] is None and local["coord_space"] == "norm1000" and asked == ["gemini"]   # no Keychain read for a local model
    assert providers.profile_for(DEFAULTS)["api_key"] is None and asked == ["gemini"]                # nothing chosen yet


def test_a_gemini_key_is_checked_with_google_and_the_answer_is_a_sentence_for_the_person(monkeypatch):
    import sys
    from types import SimpleNamespace
    from cornet.loop import providers

    class Refused(Exception):
        code = 400
    outcome = {"raise": None}

    class Models:
        def get(self, model):
            if outcome["raise"]:
                raise outcome["raise"]

    made = []
    fake = SimpleNamespace(Client=lambda api_key, http_options: made.append((api_key, http_options)) or SimpleNamespace(models=Models()))
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake))
    monkeypatch.setitem(sys.modules, "google.genai", fake)
    assert providers.check_gemini_key("good") == "" and made == [("good", {"timeout": 10_000})]
    outcome["raise"] = Refused("API key not valid. Please pass a valid API key.")
    assert "didn't accept that key" in providers.check_gemini_key("bad")
    outcome["raise"] = OSError("no network")
    assert "can't reach Google" in providers.check_gemini_key("any")


def test_a_refused_key_and_a_rate_limit_each_get_their_own_sentence_whichever_library_carried_them():
    from cornet.errors import provider_refusal

    class Refused(Exception):
        def __init__(self, code):
            super().__init__("x")
            self.code = code
    assert "Settings > Model" in provider_refusal(Refused(403)) and "Settings > Model" in provider_refusal(Refused(401))
    assert "free keys have low limits" in provider_refusal(Refused(429))
    assert "Settings > Model" in provider_refusal(ValueError("400 INVALID_ARGUMENT. API key not valid. Please pass a valid API key."))
    wrapped = RuntimeError("the model failed")
    wrapped.__cause__ = Refused(429)
    assert "limiting" in provider_refusal(wrapped)                          # the model library wraps the original
    assert provider_refusal(ValueError("boom")) is None and provider_refusal(None) is None


def test_a_profile_for_each_other_provider_carries_its_key_and_the_scale_its_models_answer_in(monkeypatch):
    from cornet.loop import providers
    from cornet.settings import DEFAULTS
    asked = []
    monkeypatch.setattr(providers, "get_key", lambda account: asked.append(account) or f"key-of-{account}")
    for provider, model in (("anthropic", "claude-haiku-5-5"), ("openai", "gpt-x"), ("openrouter", "anthropic/claude-x"), ("custom", "some-vlm")):
        profile = providers.profile_for({**DEFAULTS, "provider": provider, "model_id": model, "base_url": " http://host:1/v1 "})
        assert profile["api_key"] == f"key-of-{provider}" and profile["coord_space"] == "abs_resized" and profile["model_id"] == model
        assert profile.get("base_url") == ("http://host:1/v1" if provider == "custom" else None)   # the others have their addresses fixed (settings.BASE_URLS)
    assert asked == ["anthropic", "openai", "openrouter", "custom"]
    for provider, model in (("openrouter", "google/gemini-2.5-flash"), ("custom", "gemma-3-12b-it"), ("openai", "Gemma-x")):   # Gemini and Gemma answer on 0-1000 wherever they are served
        assert providers.profile_for({**DEFAULTS, "provider": provider, "model_id": model})["coord_space"] == "norm1000"
    monkeypatch.setattr(providers, "get_key", lambda account: None)   # a custom server may have no key
    assert providers.profile_for({**DEFAULTS, "provider": "custom", "model_id": "m"})["api_key"] is None


def test_a_custom_server_on_this_mac_needs_no_consent_and_every_other_provider_asks_once():
    from cornet.loop.providers import has_consent
    for address in ("http://localhost:1234/v1", "http://127.0.0.1:8000/v1", "HTTP://LOCALHOST/v1"):
        assert has_consent({}, "custom", address)
    for address in ("https://api.groq.com/openai/v1", "http://192.168.1.20:1234/v1", "http://localhost.example.com/v1", ""):
        assert not has_consent({}, "custom", address)
    assert has_consent({"consented": ["custom"]}, "custom", "https://api.groq.com/openai/v1")
    assert not has_consent({"consented": ["openai"]}, "anthropic") and not has_consent({}, "openrouter", "http://localhost:1/v1")   # only a custom server may be local
    assert has_consent({"consented": ["openrouter"]}, "openrouter")


def test_a_key_is_checked_by_asking_the_provider_for_its_models_and_the_answer_is_a_sentence_for_the_person(monkeypatch):
    import io
    import sys
    from types import SimpleNamespace
    from urllib.error import HTTPError, URLError
    from cornet.loop import providers
    seen, outcome = [], {"body": b'{"data": [{"id": "gpt-b"}, {"id": "text-embedding-3"}, {"id": "gpt-a"}, {"id": "whisper-1"}, {"id": "gpt-a"}]}', "raise": None}

    def urlopen(request, timeout):
        seen.append((request.full_url, request.get_header("Authorization"), timeout))
        if outcome["raise"]:
            raise outcome["raise"]
        return io.BytesIO(outcome["body"])
    monkeypatch.setattr(providers, "urlopen", urlopen)
    assert providers.check_key("openai", "sk-1") == (["gpt-a", "gpt-b"], "")   # sorted, and without the models that are not chat models
    assert seen == [("https://api.openai.com/v1/models", "Bearer sk-1", 10)]
    assert providers.check_key("openrouter", "k")[0] == ["gpt-a", "gpt-b", "text-embedding-3", "whisper-1"] and seen[-1][0] == "https://openrouter.ai/api/v1/models"
    assert providers.check_key("custom", "", "http://localhost:1234/v1/")[1] == "" and seen[-1][:2] == ("http://localhost:1234/v1/models", None)   # no key, no header
    outcome["raise"] = HTTPError("u", 401, "Unauthorized", {}, None)
    models, problem = providers.check_key("openai", "bad")
    assert models == [] and "OpenAI didn't accept that key" in problem
    assert "The server didn't accept that key" in providers.check_key("custom", "bad", "http://x/v1")[1]
    outcome["raise"] = HTTPError("u", 404, "Not Found", {}, None)
    assert "didn't answer like an OpenAI-compatible server" in providers.check_key("custom", "", "http://x/v1")[1]
    outcome["raise"] = URLError("refused")
    assert "can't reach the server" in providers.check_key("custom", "", "http://localhost:1/v1")[1]
    assert "can't reach OpenRouter" in providers.check_key("openrouter", "k")[1]
    outcome["raise"], outcome["body"] = None, b"<html>not json</html>"
    assert "not like an OpenAI-compatible server" in providers.check_key("custom", "", "http://x")[1]
    assert "address first" in providers.check_key("custom", "", "")[1] and "address first" in providers.check_key("custom", "", "localhost:1234")[1]

    class Refused(Exception):
        status_code = 401
        code = "invalid_api_key"   # the Anthropic library's own errors carry a text here and the number in status_code
    made, listed = [], {"raise": None}

    class Models:
        def list(self, limit):
            if listed["raise"]:
                raise listed["raise"]
            return SimpleNamespace(data=[SimpleNamespace(id="claude-b"), SimpleNamespace(id="claude-a")])
    fake = SimpleNamespace(Anthropic=lambda api_key, base_url, timeout, max_retries: made.append((api_key, base_url, timeout, max_retries)) or SimpleNamespace(models=Models()))
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    assert providers.check_key("anthropic", "k") == (["claude-a", "claude-b"], "") and made == [("k", "https://api.anthropic.com", 10, 0)]
    listed["raise"] = Refused()
    assert "Anthropic didn't accept that key" in providers.check_key("anthropic", "k")[1]
    listed["raise"] = OSError("no network")
    assert "can't reach Anthropic" in providers.check_key("anthropic", "k")[1]


def test_the_chatgpt_plan_has_no_key_answers_in_pixels_and_sends_screenshots_to_openai_after_one_yes(monkeypatch):
    from cornet.loop import providers
    from cornet.settings import DEFAULTS
    monkeypatch.setattr(providers, "get_key", lambda account: pytest.fail("the plan has no key to read"))
    profile = providers.profile_for({**DEFAULTS, "provider": "chatgpt", "model_id": "gpt-x"})
    assert profile["api_key"] is None and profile["coord_space"] == "abs_resized" and profile["model_id"] == "gpt-x" and "base_url" not in profile
    assert providers.destination_of("chatgpt") == "OpenAI (your ChatGPT plan)" and providers.destination_of("gemini") == "Google Gemini"
    assert providers.destination_of("openrouter") == "OpenRouter (your key)"
    assert not providers.has_consent({}, "chatgpt") and not providers.has_consent({}, "chatgpt", "http://localhost:1/v1")
    assert providers.has_consent({"consented": ["chatgpt"]}, "chatgpt")
