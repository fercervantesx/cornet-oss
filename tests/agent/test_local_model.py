"""Models on this Mac (agent/local_model.py)."""

import pytest


def test_local_models_say_whether_this_mac_can_run_them_and_the_agent_never_downloads():
    from cornet.agent import local_model
    from cornet.agent.local_model import CATALOG, SERVER, fit, find, label
    assert [fit(m, 32)[0] for m in CATALOG] == ["ok", "ok", "ok", "ok"]
    assert [fit(m, 16)[0] for m in CATALOG] == ["ok", "ok", "tight", "no"]
    assert [fit(m, 8)[0] for m in CATALOG] == ["tight", "no", "no", "no"]
    assert "not enough memory" in label(find("gemma-4-26b"), 16) and "memory" not in label(find("gemma-4-e4b"), 16)
    assert find("gemma4:12b").id == local_model.DEFAULT_MODEL      # an old Ollama name falls back to the default
    local_model.CACHE = __import__("pathlib").Path("/nonexistent-cornet-cache")
    with pytest.raises(ValueError, match="not downloaded"):
        SERVER.ensure(find("gemma-4-e4b"))


def test_models_installed_in_ollama_are_listed_each_time_and_answered_by_its_server(monkeypatch):
    from cornet.agent import local_model
    from cornet.agent.model import build_model
    monkeypatch.setattr(local_model, "ollama_tags", lambda: [{"name": "qwen3.5:9b", "size": 6_600_000_000}])
    monkeypatch.setattr(local_model, "strata_models", lambda: [])
    monkeypatch.setattr(local_model, "served_models", lambda engine: [])
    listed = local_model.all_models()
    assert listed[:len(local_model.CATALOG)] == local_model.CATALOG and listed[-1].id == "ollama:qwen3.5:9b"
    ollama = listed[-1]
    assert ollama.engine == "ollama" and local_model.downloaded(ollama) and "installed in Ollama" in local_model.label(ollama, 64)
    assert local_model.find(ollama.id).engine == "ollama"      # a saved choice is known without asking Ollama
    assert build_model({"provider": "local", "model_id": ollama.id}).base_url == local_model.OLLAMA
    monkeypatch.setattr(local_model, "ollama_tags", lambda: [])    # Ollama stopped, or the model removed: the picker drops it and the agent says why
    assert local_model.all_models() == local_model.CATALOG
    with pytest.raises(ValueError, match="not in Ollama"):
        build_model({"provider": "local", "model_id": ollama.id})


def test_strata_is_found_from_its_processes_and_lists_what_the_key_opens(monkeypatch):
    from cornet.agent import local_model
    from cornet.agent.model import build_model
    keys = {"strata": "k1"}
    app = {"asks_for_key": True}
    models = [{"id": "qwen4-35b-a3b", "architecture": {"input_modalities": ["text", "image"]}}, {"id": "qwen4", "alias_of": "qwen4-35b-a3b"}]

    def fetch(base, path, key=None, timeout=1.5):   # the engine (18500) has a key of its own; the app (47831) takes the one made in Strata; 60552 refuses
        if base == "http://127.0.0.1:47831" and path == "/v1/models" and (key == "k1" or not app["asks_for_key"]):
            return 200, {"data": models}
        return 401, {}
    monkeypatch.setattr(local_model, "fetch", fetch)
    monkeypatch.setattr(local_model, "strata_ports", lambda: [18500, 47831, 60552])
    monkeypatch.setattr(local_model.keys, "get_key", lambda account: keys.get(account))
    monkeypatch.setattr(local_model, "ollama_tags", lambda: [])
    found = local_model.strata_models()
    assert [m.id for m in found] == ["strata:qwen4-35b-a3b"]                 # an alias is not listed twice
    assert local_model.can_look(found[0]) and "running in Strata" in local_model.label(found[0], 64)
    assert local_model.strata_connection() == ("http://127.0.0.1:47831", "k1")
    built = build_model({"provider": "local", "model_id": found[0].id})
    assert built.client_args["base_url"] == "http://127.0.0.1:47831/v1" and built.client_args["api_key"] == "k1"
    keys["strata"] = "old-key"                                              # a key that Strata does not take
    assert local_model.strata_models() == []
    with pytest.raises(ValueError, match="not available in Strata"):
        build_model({"provider": "local", "model_id": found[0].id})
    keys.clear()                                                            # no key saved, and Strata asks for one
    assert local_model.strata_models() == [] and local_model.strata_connection() is None
    app["asks_for_key"] = False                                             # Strata with no API key: nothing to paste
    assert [m.id for m in local_model.strata_models()] == ["strata:qwen4-35b-a3b"] and local_model.strata_connection() == ("http://127.0.0.1:47831", "")
    monkeypatch.setattr(local_model, "strata_ports", lambda: [])            # Strata is not running
    assert local_model.strata_models() == []


def test_the_apps_that_serve_models_are_listed_each_with_its_own_address_key_and_abilities(monkeypatch):
    from cornet.agent import local_model
    from cornet.agent.model import build_model
    keys = {}
    asked = []
    pages = {("http://127.0.0.1:1234", "/api/v0/models"): (200, {"data": [
                 {"id": "qwen2-vl-7b", "type": "vlm", "capabilities": ["tool_use"]}, {"id": "llama-3-8b", "type": "llm"},
                 {"id": "nomic-embed", "type": "embeddings"}]}),
             ("http://127.0.0.1:8080", "/v1/models"): (200, {"data": [{"id": "gemma.gguf"}, {"id": "bge-small"}, {"id": "whisper-large"}]}),
             ("http://127.0.0.1:1337", "/v1/models"): (401, {})}                      # Jan asks for a key

    def fetch(base, path, key=None, timeout=1.5):
        asked.append((base, path, key))
        status, body = pages.get((base, path), (0, {}))
        return (200, body) if status == 200 and base == "http://127.0.0.1:1337" and key == "jan-key" else (status, body)
    monkeypatch.setattr(local_model, "fetch", fetch)
    monkeypatch.setattr(local_model.keys, "get_key", lambda account: keys.get(account))
    lm = local_model.served_models("lmstudio")
    assert [m.id for m in lm] == ["lmstudio:qwen2-vl-7b", "lmstudio:llama-3-8b"]          # the embedding model is not offered
    assert local_model.can_look(lm[0]) and not local_model.can_look(lm[1])                  # LM Studio says which take pictures
    assert [m.id for m in local_model.served_models("llamacpp")] == ["llamacpp:gemma.gguf"]  # nothing says: allowed; embeddings and speech are not
    assert local_model.served_models("jan") == [] and local_model.engine_state("jan") == "key"
    assert local_model.engine_state("llamacpp") == "on" and local_model.engine_state("vllm") == "off"
    pages[("http://127.0.0.1:1337", "/v1/models")] = (200, {"data": [{"id": "jan-v1"}]})
    keys["jan"] = "jan-key"
    assert asked and [m.id for m in local_model.served_models("jan")] == ["jan:jan-v1"] and asked[-1] == ("http://127.0.0.1:1337", "/v1/models", "jan-key")
    assert local_model.engine_with_key("jan", "x") == (True, 1) and local_model.engine_with_key("vllm", "x") == (False, None)
    assert local_model.find("lmstudio:qwen2-vl-7b").engine == "lmstudio" and local_model.find("lmstudio:qwen2-vl-7b").name == "qwen2-vl-7b (LM Studio)"
    assert local_model.find("gemma-4-12b").engine == "llama" and local_model.find("vllm:").engine == "llama"   # bare ids are Cornet's own
    assert "running in LM Studio" in local_model.label(lm[0], 64) and "can't see the screen" in local_model.label(lm[1], 64)
    assert local_model.have_text(lm[0]) == "Running in LM Studio." and local_model.downloaded(lm[0])
    monkeypatch.setattr(local_model, "ollama_tags", lambda: [])
    monkeypatch.setattr(local_model, "strata_models", lambda: [])
    assert {m.engine for m in local_model.all_models()} == {"llama", "lmstudio", "llamacpp", "jan"}
    built = build_model({"provider": "local", "model_id": "jan:jan-v1"})                   # answered by Jan's own server, with its key
    assert built.client_args["base_url"] == "http://127.0.0.1:1337/v1" and built.client_args["api_key"] == "jan-key"
    keys.clear()
    pages[("http://127.0.0.1:1337", "/v1/models")] = (401, {})
    with pytest.raises(ValueError, match="not available in Jan.*Settings > Model"):
        build_model({"provider": "local", "model_id": "jan:jan-v1"})
    assert local_model.engine_name("jan:jan-v1") == "Jan" and local_model.engine_name("gemma-4-e2b") == "Cornet built-in"
    assert [(e.name, e.page) for e in local_model.ENGINES.values() if e.page] == [
        ("Ollama", "https://ollama.com/download"), ("LM Studio", "https://lmstudio.ai/download"), ("llama.cpp server", "https://github.com/ggml-org/llama.cpp"),
        ("Jan", "https://jan.ai/download"), ("vLLM", "https://docs.vllm.ai/en/latest/getting_started/installation/")]   # Strata has no page we could confirm
