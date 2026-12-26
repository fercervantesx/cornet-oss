"""The welcome window's choices and words (app/onboarding.py): plain functions, no window."""
import pytest

from cornet.app import legal, onboarding
from cornet.app.pages import welcome_page

NONE = {name: False for name in onboarding.ORDER}
ALL = {name: True for name in onboarding.ORDER}
AGREED = {"agreed_terms": legal.TERMS_VERSION}


def pick(wanted, cursor, settings, granted, ready=False):
    return onboarding.current(wanted, cursor, lambda s: onboarding.done(s, settings, granted, ready))


def test_the_first_run_goes_terms_then_how_cornet_thinks_then_one_permission_at_a_time_then_a_try():
    wanted = onboarding.steps({}, NONE)
    assert wanted == ["welcome", "think", "microphone", "accessibility", "input", "screen", "try"]
    assert pick(wanted, "", {}, NONE) == "welcome"
    assert pick(wanted, "screen", {}, NONE) == "welcome"            # nothing else before the terms, whatever the saved step says
    assert pick(wanted, "", AGREED, NONE) == "think"                # before the permissions: a model download then runs while they are granted
    assert pick(wanted, "", AGREED, NONE, ready=True) == "microphone"
    assert pick(wanted, "", AGREED, {**NONE, "microphone": True}, ready=True) == "accessibility"


def test_a_step_already_done_is_not_shown_and_a_put_off_one_is_not_asked_again_at_once():
    wanted = onboarding.steps({}, NONE)
    assert pick(wanted, "screen", AGREED, {**ALL, "screen": True}, ready=True) == "try"        # after the Screen Recording reopen it picks up where it was
    assert pick(wanted, "microphone", AGREED, NONE) == "microphone"                           # "Not now" on how I think moved the cursor on
    assert pick(wanted, "try", {**AGREED, "tried": True}, ALL, ready=True) is None
    assert pick(wanted, "done", AGREED, NONE) is None


def test_how_cornet_thinks_is_ready_with_a_saved_gemini_key_or_a_model_that_is_here_or_coming(monkeypatch, tmp_path):
    from cornet import settings
    from cornet.agent import local_model
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    keys = {}
    monkeypatch.setattr(onboarding, "get_key", lambda account: keys.get(account))
    assert not onboarding.Onboarding.think_ready()                                      # nothing chosen
    settings.save_settings({"provider": "gemini", "model_id": "gemini-flash-lite-latest"})
    assert not onboarding.Onboarding.think_ready()                                      # chosen, but no key saved
    keys["gemini"] = "k"
    assert onboarding.Onboarding.think_ready()
    settings.save_settings({"provider": "local", "model_id": "gemma-4-e2b"})
    model = local_model.find("gemma-4-e2b")
    running, here = [False], [False]
    monkeypatch.setattr(local_model, "downloaded", lambda m: here[0])
    monkeypatch.setattr(local_model.SERVER, "running", lambda m=None: running[0])
    assert not onboarding.Onboarding.think_ready()
    running[0] = True                                                                   # the download has started
    assert onboarding.Onboarding.think_ready()
    running[0], here[0] = False, True
    assert onboarding.Onboarding.think_ready() and model.id == "gemma-4-e2b"


def test_the_think_step_offers_a_model_on_this_mac_and_a_gemini_key():
    state = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False, key_note=("Checking your key…", "wait"))
    copy, think = state["copy"], state["think"]
    assert copy["title"] == "Choose how I think." and copy["eyebrow"] == "How I think" and copy["secondary"] == "Not now" and not copy["primary"]
    assert think["local"]["looking"] and think["local"]["models"] == [] and "Ollama" in think["local"]["none"]
    assert think["local"]["own"].startswith("Or download Gemma 4") and think["local"]["ollama"] == "Set up Ollama"
    assert think["gemini"]["status"] == "Checking your key…" and think["gemini"]["field"] == "Paste your key" and think["gemini"]["button"] == "Save"
    assert "Google" in think["gemini"]["body"] and "Google charges you, not Cornet" in think["fine"]
    assert onboarding.page_state(onboarding.STEPS, "microphone", AGREED, NONE, False)["think"] is None


def test_the_think_step_lists_the_models_this_mac_can_run_and_only_the_ones_that_can_see_the_screen():
    from cornet.agent import local_model
    gemma = local_model.Model("ollama:gemma4:12b", "gemma4:12b (Ollama)", "", "", 7.7, "ollama", ("completion", "vision", "audio", "tools"))
    text_only = local_model.Model("ollama:llama3:8b", "llama3:8b (Ollama)", "", "", 4.7, "ollama", ("completion",))
    state = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False, installed=[gemma, text_only])
    rows = state["think"]["local"]["models"]
    assert [r["name"] for r in rows] == ["gemma4:12b (Ollama)", "llama3:8b (Ollama)"]
    assert rows[0]["usable"] and rows[0]["size"] == "7.7 GB" and not rows[0]["using"]
    assert not rows[1]["usable"] and "Can't see the screen" in rows[1]["note"]
    assert not state["think"]["local"]["looking"]


def test_a_model_pulled_in_ollama_is_listed_without_a_restart_and_an_old_ollama_that_says_nothing_is_allowed(monkeypatch):
    from cornet.agent import local_model
    monkeypatch.setattr(local_model, "ollama_tags", lambda: [{"name": "qwen3.5:9b", "size": 7.6e9, "capabilities": ["vision", "tools"]},
                                                              {"name": "old:1b", "size": 1e9}])
    monkeypatch.setattr(local_model, "strata_models", lambda: [])
    monkeypatch.setattr(local_model, "served_models", lambda engine: [])
    found = {m.id: m for m in local_model.installed()}
    assert "ollama:qwen3.5:9b" in found and local_model.can_look(found["ollama:qwen3.5:9b"])
    assert local_model.can_look(found["ollama:old:1b"]) and found["ollama:old:1b"].caps == ()


def test_picking_an_installed_model_saves_it_and_finishes_the_step(monkeypatch, tmp_path):
    from cornet import settings
    from cornet.agent import local_model
    guide, _ = make_guide(monkeypatch, tmp_path)
    gemma = local_model.Model("ollama:gemma4:12b", "gemma4:12b (Ollama)", "", "", 7.7, "ollama", ("vision", "tools"))
    guide.installed_models = [gemma]
    guide.pick_model("ollama:not-installed")
    assert settings.load_settings().get("provider") != "local" and not guide.ready   # only what is listed can be picked
    guide.pick_model("ollama:gemma4:12b")
    assert settings.load_settings()["provider"] == "local" and settings.load_settings()["model_id"] == "ollama:gemma4:12b" and guide.ready
    state = onboarding.page_state(onboarding.STEPS, "think", settings.load_settings(), NONE, True, installed=[gemma])
    assert state["think"]["local"]["models"][0]["using"] is True


def test_the_welcome_step_asks_for_a_continue_and_the_think_step_ticks_when_done():
    welcome = onboarding.page_state(onboarding.STEPS, "welcome", {}, NONE, False)
    assert welcome["copy"]["title"] == "Hi, I'm Cornet." and welcome["copy"]["primary"] == "Continue" and welcome["copy"]["secondary"] == "Quit"
    assert "no servers and no account" in welcome["fine"]
    ticked = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, True, just_done=True)
    assert ticked["status"] == "✓  Ready" and ticked["status_kind"] == "ok" and ticked["done"]["think"]


def test_a_model_already_set_up_is_shown_as_set_up_on_the_first_run_and_waits_for_continue():
    set_up = {**AGREED, "provider": "gemini"}
    assert "think" in onboarding.steps({}, ALL, ready=True)                  # the first run shows every step, the model's too
    state = onboarding.page_state(onboarding.STEPS, "think", set_up, NONE, True, installed=[])
    assert state["think"]["gemini"]["using"] and state["think"]["gemini"]["status"] == "✓  Your key is saved" and state["status"] == ""   # said in its card
    assert not state["think"]["chatgpt"]["using"] and not state["think"]["local"]["using"]
    assert state["copy"]["primary"] == "Continue" and state["copy"]["act"] == "think_ok"
    chatgpt = onboarding.page_state(onboarding.STEPS, "think", {**AGREED, "provider": "chatgpt", "model_id": "gpt-6-luna"}, NONE, True)["think"]["chatgpt"]
    assert chatgpt["using"] and chatgpt["status"] == "✓  Signed in · gpt-6-luna" and chatgpt["kind"] == "ok" and chatgpt["button"] == "Sign in again"
    waiting = onboarding.page_state(onboarding.STEPS, "think", {**AGREED, "provider": "chatgpt"}, NONE, True, chatgpt_note=("Waiting…", "wait"))["think"]["chatgpt"]
    assert waiting["status"] == "Waiting…" and waiting["button"] == "Cancel"                    # what is happening now wins over the saved state
    other = onboarding.page_state(onboarding.STEPS, "think", {**AGREED, "provider": "anthropic", "model_id": "claude-haiku-5-5"}, NONE, True)
    assert other["status"].startswith("✓  Anthropic") and not any(other["think"][c]["using"] for c in ("local", "gemini", "chatgpt"))   # no card: the line below says it
    assert onboarding.using_line({"provider": "local", "model_id": ""}).startswith("On this Mac: ") and onboarding.using_line({}) == ""


def test_later_launches_show_only_what_is_missing():
    seen = {**AGREED, "onboarded": True}
    assert onboarding.steps(seen, ALL) == []
    assert onboarding.steps(seen, {**ALL, "screen": False}) == ["screen"]            # how Cornet thinks is set up: it is not asked again
    assert onboarding.steps({"agreed_terms": "old", "onboarded": True}, ALL) == ["welcome"]


def test_later_launches_ask_how_cornet_thinks_again_when_it_is_no_longer_set_up():
    seen = {**AGREED, "onboarded": True}
    assert onboarding.steps(seen, ALL, ready=False) == ["think"]            # the key was deleted, or the model is gone
    assert onboarding.steps(seen, ALL, ready=True) == []


def test_every_permission_step_says_why_and_says_what_happens_next():
    from cornet.app import permissions
    for name in onboarding.ORDER:
        state = onboarding.page_state(onboarding.STEPS, name, AGREED, NONE, True)
        assert permissions.PERMISSIONS[name][0].lower() in (state["copy"]["primary"] + state["copy"]["title"] + state["copy"]["body"]).lower()
        assert "Your Mac" in state["copy"]["body"] or "reopens" in state["copy"]["body"]   # what happens next
        assert state["copy"]["act"] == "allow" and state["copy"]["secondary"] == "Not now"
        asked = onboarding.page_state(onboarding.STEPS, name, AGREED, NONE, False, asked=True)
        assert asked["copy"]["act"] == ("reopen" if name == "screen" else "settings") and asked["status_kind"] == "wait"
    assert "2 of 4" in onboarding.page_state(onboarding.STEPS, "accessibility", AGREED, NONE, False)["copy"]["eyebrow"]


def test_screen_recording_granted_in_this_run_asks_for_one_reopen():
    state = onboarding.page_state(onboarding.STEPS, "screen", AGREED, ALL, False, restart=True)
    assert state["copy"]["act"] == "reopen" and "reopen" in state["copy"]["primary"].lower()


def test_the_talk_key_is_named_on_its_cap_and_in_the_words():
    assert onboarding.key_cap("right option") == ("⌥", "Right Option")
    assert onboarding.key_cap("F5") == ("", "F5")
    state = onboarding.page_state(onboarding.STEPS, "try", {**AGREED, "talk_key": "right option"}, ALL, True)
    assert "Right Option" in state["copy"]["body"] and state["key"] == ["⌥", "Right Option"]


def test_the_try_step_follows_the_voice_loop():
    assert [onboarding.talk_state(t) for t in ("loading models", "listening", "thinking", "ready: press the talk key")] == ["loading", "listening", "thinking", "ready"]
    assert onboarding.page_state(onboarding.STEPS, "try", AGREED, ALL, True, talk="listening")["status"] == "I'm listening…"


def test_the_page_reaches_nothing_outside_and_is_drawn_in_the_dot_colour(monkeypatch):
    monkeypatch.setattr(welcome_page, "three_source", lambda: "var THREE={};")   # the library's own comments name its website
    html = welcome_page.page("#408CFF", [(0, 4), (4, 0)], [(0, 0), (1, 1)])
    assert "http" not in html.replace("http-equiv", "") and "messageHandlers.cornet" in html and "function render" in html and "#408CFF" in html


@pytest.mark.skipif(welcome_page.three_source() is None, reason="vendor/three is not here: scripts/fetch_three.sh fetches it")
def test_the_page_draws_its_room_with_three_js_inside_the_page_under_the_strict_policy():
    html = welcome_page.page("#408CFF", [(0, 4), (4, 0)], [(0, 0), (1, 1)])
    policy = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:; img-src data:"
    assert f'content="{policy}"' in html and "<script src" not in html and "REVISION" in html   # three.js, inlined
    assert "function welcomeScene" in html and "welcomeScene(document.getElementById(\"stage\")" in html and '"dotShape": [[0, 4], [4, 0]]' in html
    assert "scene.set(s)" in html and html.count("</script") == html.count("<script")   # the library cannot end its own script early


def test_the_try_step_says_the_model_is_still_coming_down_until_it_is_here():
    state = onboarding.page_state(onboarding.STEPS, "try", AGREED, ALL, True, model_note=("Downloading: 43%", "wait"))
    assert state["status"] == "Still downloading: 43%" and state["status_kind"] == "wait"
    stopped = onboarding.page_state(onboarding.STEPS, "try", AGREED, ALL, True, model_note=("The download stopped: no disk", ""))
    assert stopped["status"] == "The download stopped: no disk"
    assert onboarding.page_state(onboarding.STEPS, "try", AGREED, ALL, True)["status"].startswith("Hold ")      # here: the usual words


def make_guide(monkeypatch, tmp_path):
    """An Onboarding that never opens a window: settings in a temporary file, no Keychain, threads run on the spot."""
    from types import SimpleNamespace
    from cornet import settings
    from cornet.agent import local_model
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(onboarding.permissions, "is_granted", lambda name: False)
    monkeypatch.setattr(onboarding, "AppHelper", SimpleNamespace(callAfter=lambda fn, *a: None))
    monkeypatch.setattr(onboarding, "threading", SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(start=target)))
    kept = {}
    monkeypatch.setattr(onboarding, "get_key", lambda account: kept.get(account))
    monkeypatch.setattr(onboarding, "set_key", lambda account, key: kept.__setitem__(account, key))
    monkeypatch.setattr(local_model.SERVER, "stop", lambda: None)   # the real one touches the pid file in the person's Library
    return onboarding.Onboarding(None, lambda: None), kept


def test_a_pasted_key_is_checked_with_google_kept_in_the_keychain_and_never_shown(monkeypatch, tmp_path):
    import json
    from cornet import settings
    guide, kept = make_guide(monkeypatch, tmp_path)
    assert not guide.ready
    monkeypatch.setattr(onboarding.providers, "check_gemini_key", lambda key: "Google didn't accept that key. Copy it again and paste it here.")
    guide.save_key("AIza-not-valid")
    assert guide.key_note == ("Google didn't accept that key. Copy it again and paste it here.", "") and not guide.ready and kept == {}
    monkeypatch.setattr(onboarding.providers, "check_gemini_key", lambda key: "")
    guide.save_key("AIza-secret-key")
    saved = settings.load_settings()
    assert kept == {"gemini": "AIza-secret-key"} and guide.ready and guide.key_note[1] == "ok"
    assert (saved["provider"], saved["model_id"]) == ("gemini", "gemini-flash-lite-latest") and "gemini" in saved["consented"]   # the step itself says screenshots go to Google
    state = onboarding.page_state(guide.wanted, "think", saved, {name: False for name in onboarding.ORDER}, guide.ready, key_note=guide.key_note, model_note=guide.model_note)
    assert "AIza" not in onboarding.welcome_page.state_json(state) and "AIza" not in json.dumps(guide.key_note)
    guide.save_key("")                                                       # nothing pasted: nothing is asked of Google
    assert guide.key_note[1] == "ok"


def test_pressing_download_chooses_the_model_on_this_mac_and_the_step_is_done_once_it_has_started(monkeypatch, tmp_path):
    from cornet import settings
    from cornet.agent import local_model
    guide, _ = make_guide(monkeypatch, tmp_path)
    monkeypatch.setattr(local_model, "enough_disk", lambda model: True)
    started = []

    def start(model, progress):
        started.append(model.id)
        progress(0.43, "downloading")
        assert guide.model_note == ("Downloading: 43%", "wait") and guide.ready   # the guide goes on while it comes down
    monkeypatch.setattr(local_model.SERVER, "start", start)
    guide.download_model()
    assert started == [local_model.suggested().id] and guide.model_note == ("", "")
    assert settings.load_settings()["provider"] == "local" and settings.load_settings()["model_id"] == started[0]
    monkeypatch.setattr(local_model, "enough_disk", lambda model: False)
    guide.download_model()
    assert "Not enough free disk space" in guide.model_note[0]


def test_the_page_has_a_masked_field_for_the_key_and_posts_it_once():
    html = welcome_page.page("#408CFF", [(0, 4), (4, 0)], [(0, 0), (1, 1)])
    assert 'id="g-key" type="password"' in html and 'post("save_key",{key:v})' in html and 'post("local")' in html and 'post("get_key")' in html


def test_how_cornet_thinks_is_ready_with_another_providers_key_and_model_or_a_custom_servers_address_and_model(monkeypatch, tmp_path):
    from cornet import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    keys = {}
    monkeypatch.setattr(onboarding, "get_key", lambda account: keys.get(account))
    for provider in ("anthropic", "openai", "openrouter"):
        settings.save_settings({"provider": provider, "model_id": "some-model"})
        assert not onboarding.Onboarding.think_ready()                                  # no key saved yet
        keys[provider] = "k"
        assert onboarding.Onboarding.think_ready()
        settings.save_settings({"provider": provider, "model_id": ""})                  # OpenAI and OpenRouter list models only after the key check
        assert not onboarding.Onboarding.think_ready()
        keys.clear()
    settings.save_settings({"provider": "custom", "model_id": "qwen", "base_url": "http://localhost:1234/v1"})
    assert onboarding.Onboarding.think_ready()                                          # a custom server needs no key
    settings.save_settings({"provider": "custom", "model_id": "qwen", "base_url": "  "})
    assert not onboarding.Onboarding.think_ready()
    settings.save_settings({"provider": "custom", "model_id": "", "base_url": "http://localhost:1234/v1"})
    assert not onboarding.Onboarding.think_ready()


def test_the_think_step_links_to_other_providers_in_its_own_words():
    state = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False)
    assert state["think"]["other"] == "Use another AI provider…"
    assert onboarding.page_state(onboarding.STEPS, "microphone", AGREED, NONE, False)["think"] is None


def test_how_cornet_thinks_is_ready_with_the_chatgpt_plan_when_the_sign_in_may_use_it_and_a_model_is_chosen(monkeypatch, tmp_path):
    from cornet import settings
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    state = {"now": "out"}
    monkeypatch.setattr(onboarding.chatgpt_auth, "status", lambda: state["now"])
    settings.save_settings({"provider": "chatgpt", "model_id": "gpt-x"})
    assert not onboarding.Onboarding.think_ready()                                      # not signed in
    state["now"] = "no_plan"
    assert not onboarding.Onboarding.think_ready()                                      # signed in, but the plan can't be used by apps
    state["now"] = "ready"
    assert onboarding.Onboarding.think_ready()
    settings.save_settings({"provider": "chatgpt", "model_id": ""})
    assert not onboarding.Onboarding.think_ready()


def test_the_think_step_offers_the_chatgpt_plan_in_its_own_words_and_its_button_cancels_while_it_waits():
    card = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False)["think"]["chatgpt"]
    assert card == {"title": "With your ChatGPT plan", "button": "Sign in with ChatGPT", "act": "chatgpt", "status": "", "kind": "", "using": False,
                    "body": "Use the AI in your ChatGPT plan. Sign in with your ChatGPT account; no key needed. Needs ChatGPT Go, Plus, Pro or Business. "
                            "Your screenshots and what you ask go to OpenAI."}
    waiting = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False, chatgpt_note=("Waiting for you in the browser…", "wait"))["think"]["chatgpt"]
    assert (waiting["button"], waiting["act"], waiting["status"], waiting["kind"]) == ("Cancel", "chatgpt_cancel", "Waiting for you in the browser…", "wait")
    free = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False, chatgpt_note=("Signed in, but your plan can't be used by apps.", ""))["think"]["chatgpt"]
    assert free["button"] == "Sign in with ChatGPT" and "can't be used by apps" in free["status"]
    page = welcome_page.page("#336699", [(0, 0), (1, 0), (0, 1)], [(0, 0), (1, 0), (0, 1)])
    assert 'id="c-btn"' in page and "t.chatgpt.act" in page and "grid-column:1/-1" in page


def test_signing_in_with_chatgpt_in_the_guide_chooses_the_first_model_and_counts_as_the_yes_to_send_screenshots(monkeypatch, tmp_path):
    import threading
    from cornet import settings
    from cornet.agent import local_model
    from cornet.errors import PlanError, UserError
    monkeypatch.setattr(settings, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(local_model.SERVER, "stop", lambda: None)
    monkeypatch.setattr(onboarding.AppHelper, "callAfter", lambda function, *args: function(*args))

    class Now:   # the sign-in runs in a thread: here, at once
        def __init__(self, target, **more):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(onboarding.threading, "Thread", Now)
    guide = object.__new__(onboarding.Onboarding)
    guide.chatgpt_note, guide.model_note, guide.ready, guide.chatgpt_cancel, guide.refresh = ("", ""), ("x", "wait"), False, threading.Event(), lambda: None
    asked = []
    monkeypatch.setattr(onboarding.chatgpt_auth, "sign_in", lambda cancel: asked.append(cancel) or "ready")
    monkeypatch.setattr(onboarding.chatgpt_auth, "models", lambda: [("gpt-first", "GPT First"), ("gpt-second", "GPT Second")])
    guide.sign_in_chatgpt()
    saved = settings.load_settings()
    assert (saved["provider"], saved["model_id"], saved["consented"]) == ("chatgpt", "gpt-first", ["chatgpt"]) and guide.ready and guide.model_note == ("", "")
    assert guide.chatgpt_note[1] == "ok" and "using your ChatGPT plan" in guide.chatgpt_note[0] and asked == [guide.chatgpt_cancel]
    settings.save_settings({"provider": "local", "model_id": "m"})   # a free account: signed in, the plan can't be used
    guide.ready = False
    monkeypatch.setattr(onboarding.chatgpt_auth, "sign_in", lambda cancel: "no_plan")
    guide.sign_in_chatgpt()
    assert guide.chatgpt_note == ("Signed in, but your plan can't be used by apps.", "") and settings.load_settings()["provider"] == "local" and not guide.ready
    for failure, said in ((UserError("You didn't allow Cornet to use your ChatGPT plan."), "You didn't allow"), (PlanError("unreachable"), "can't reach ChatGPT"), (RuntimeError("boom"), "couldn't finish")):
        monkeypatch.setattr(onboarding.chatgpt_auth, "sign_in", lambda cancel, failure=failure: (_ for _ in ()).throw(failure))
        guide.sign_in_chatgpt()
        assert said in guide.chatgpt_note[0] and guide.chatgpt_note[1] == ""
    guide.chatgpt_note = ("Waiting for you in the browser…", "wait")
    monkeypatch.setattr(onboarding.chatgpt_auth, "sign_in", lambda cancel: pytest.fail("a second sign-in while one waits"))
    guide.sign_in_chatgpt()


def test_the_models_of_every_engine_are_listed_with_the_engines_name_and_the_empty_state_names_the_apps():
    from cornet.agent import local_model
    lm = local_model.Model("lmstudio:qwen2-vl-7b", "qwen2-vl-7b (LM Studio)", "", "", 0.0, "lmstudio", ("completion", "vision", "tools"))
    jan = local_model.Model("jan:jan-v1", "jan-v1 (Jan)", "", "", 0.0, "jan")
    state = onboarding.page_state(onboarding.STEPS, "think", {"provider": "local", "model_id": "lmstudio:qwen2-vl-7b"}, NONE, True, installed=[lm, jan])
    rows = state["think"]["local"]["models"]
    assert [(r["name"], r["using"], r["usable"], r["size"]) for r in rows] == [("qwen2-vl-7b (LM Studio)", True, True, ""), ("jan-v1 (Jan)", False, True, "")]
    empty = onboarding.page_state(onboarding.STEPS, "think", AGREED, NONE, False, installed=[])["think"]["local"]
    assert "LM Studio" in empty["none"] and "Strata" not in empty["none"] and empty["ollama"] == "Set up Ollama"
