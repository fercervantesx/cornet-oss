"""Settings storage (settings.py)."""


def test_settings_saved_on_a_removed_provider_move_to_gemini(tmp_path, monkeypatch):
    import json
    from cornet import settings
    path = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS", path)
    for old in ("bedrock", "gemini-live"):
        path.write_text(json.dumps({"provider": old, "model_id": "whatever", "region": "eu-west-1"}))
        loaded = settings.load_settings()
        assert (loaded["provider"], loaded["model_id"]) == ("gemini", settings.PROVIDER_EXAMPLES["gemini"])
        assert "region" not in loaded
    path.write_text(json.dumps({"provider": "ollama", "model_id": "gemma4:12b"}))   # Ollama is gone: its users get the built-in engine
    assert (settings.load_settings()["provider"], settings.load_settings()["model_id"]) == ("local", settings.PROVIDER_EXAMPLES["local"])
    assert [code for _, code in settings.PROVIDERS] == ["local:llama", "local:ollama", "local:strata", "local:lmstudio", "local:llamacpp", "local:jan", "local:vllm",
                                                         "gemini", "anthropic", "openai", "chatgpt", "openrouter", "custom"]
    path.write_text(json.dumps({"provider": "anthropic", "model_id": "claude-haiku-5-5"}))   # Claude is offered again: a saved choice of it stays
    loaded = settings.load_settings()
    assert (loaded["provider"], loaded["model_id"], loaded["base_url"]) == ("anthropic", "claude-haiku-5-5", "")


def test_settings_saved_on_cornet_cloud_or_fireworks_start_unchosen_so_the_guide_asks_again(tmp_path, monkeypatch):
    import json
    from cornet import settings
    path = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS", path)
    assert settings.DEFAULTS["provider"] == ""
    for old in ("cornet-cloud", "fireworks"):
        path.write_text(json.dumps({"provider": old, "model_id": "gemini-flash-lite-latest"}))
        assert settings.load_settings()["provider"] == ""
    path.write_text(json.dumps({"provider": "gemini", "model_id": "gemini-flash-latest"}))
    assert settings.load_settings()["provider"] == "gemini"


def test_cornets_own_browser_is_the_first_choice_for_the_browser_tools_not_the_persons_own():
    from cornet import settings
    assert settings.DEFAULTS["browser_agent"] is True   # the person's own browser is reached only after a site refuses Cornet's (the handoff), never first
