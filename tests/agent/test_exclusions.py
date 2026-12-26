from cornet.agent import exclusions
from cornet.agent import fastpath

WINDOWS = [{"kCGWindowOwnerName": "Slack", "kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowBounds": {"Width": 900, "Height": 700}},
           {"kCGWindowOwnerName": "1Password", "kCGWindowLayer": 0, "kCGWindowAlpha": 1, "kCGWindowBounds": {"Width": 400, "Height": 600}},
           {"kCGWindowOwnerName": "Dock", "kCGWindowLayer": 20, "kCGWindowAlpha": 1, "kCGWindowBounds": {"Width": 1500, "Height": 80}}]


def test_the_list_is_cleaned_and_names_match_ignoring_case_accents_and_dot_app():
    assert exclusions.clean(["  1Password ", "", "1password", "Notas"]) == ["1Password", "Notas"]
    assert exclusions.is_excluded("1Password.app", ["1password"]) and not exclusions.is_excluded("Slack", ["1password"])


def test_cornet_stops_looking_while_an_excluded_app_has_a_window_showing():
    assert exclusions.showing(["1Password"], WINDOWS) == "1Password"
    assert exclusions.showing(["Keychain Access"], WINDOWS) is None            # not on screen: nothing to refuse
    assert exclusions.showing([], WINDOWS) is None
    hidden = [{**WINDOWS[1], "kCGWindowAlpha": 0}, {**WINDOWS[1], "kCGWindowBounds": {"Width": 2, "Height": 2}}]
    assert exclusions.showing(["1Password"], hidden) is None                    # invisible or tiny windows do not count


def test_an_excluded_app_is_left_out_of_every_app_list_the_models_see(monkeypatch):
    monkeypatch.setattr(fastpath, "_names", {"Slack": {"slack"}, "1Password": {"1password"}})
    exclusions.apply(["1Password"])
    try:
        assert list(fastpath.app_names()) == ["Slack"]
        assert fastpath.matching_apps("open 1password", fastpath.app_names()) == []   # so the fast path cannot open it by name
        assert fastpath.build("open slack", sorted(fastpath.app_names()))["state"]["installed_apps"] == ["Slack"]
    finally:
        exclusions.apply([])
    assert sorted(fastpath.app_names()) == ["1Password", "Slack"]


def _cornet(**overrides):
    from cornet.agent.core import Cornet
    desk = type("D", (), {"available": lambda self: True, "snapshot": lambda self, app, region=None: f"controls of {app}",
                          "text": lambda self, app=None, region=None: "words", "menus": lambda self, q, app=None: "menus",
                          "find": lambda self, **k: "found", "where": lambda self: "front window", "describe": lambda self, ref: "x"})()
    return Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                  say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                  desk=desk, front_app=lambda: "Finder", **overrides)


def test_the_tools_that_read_another_app_refuse_an_excluded_one_and_the_screen_checks_stop_while_it_shows():
    cornet = _cornet()
    tools = cornet.explainer.tool_registry.registry
    exclusions.apply(["1Password"])
    try:
        for name, args in (("read_app", {"app": "1Password"}), ("read_text", {"app": "1password"}), ("find_menu", {"app": "1Password.app"}),
                           ("find_control", {"text": "x", "app": "1Password"})):
            assert "excluded in Settings > Privacy" in tools[name](**args), name
        assert tools["read_app"](app="Finder") == "controls of Finder"                      # other apps still work
        cornet.front_app = lambda: "1Password"
        assert "excluded" in tools["read_app"]()                                          # no name: the app in front counts
    finally:
        exclusions.apply([])


def test_a_capture_blocked_by_an_excluded_app_stops_ocr_and_the_end_check():
    def blocked_screen():
        raise exclusions.AppShowing("1Password")
    cornet = _cornet(screen=blocked_screen)
    assert "1Password is showing" in cornet.explainer.tool_registry.registry["find_text"](text="Save")
    assert "1Password is showing" in cornet._verify("save the file")                       # the check says why instead of looking


def test_a_script_that_names_an_excluded_app_is_blocked_and_hotwords_leave_it_out(monkeypatch):
    from cornet.tools import scripting
    excluded = {"1password"}
    assert scripting.classify("applescript", 'tell application "1Password" to get name of every window', False, excluded).level == "blocked"
    assert scripting.classify("applescript", 'tell application "System Events" to tell process "1Password 7" to get name', False, excluded).level != "blocked"
    assert scripting.classify("jxa", 'Application("1Password").windows()', False, excluded).level == "blocked"
    assert scripting.classify("applescript", 'tell application "Finder" to get name of every window', False, excluded).level == "read"
    from cornet.loop import recording
    monkeypatch.setattr(recording, "installed_apps", lambda: ["Slack", "1Password"])
    exclusions.apply(["1Password"])
    try:
        assert "1Password" not in recording.hotwords() and "Slack" in recording.hotwords()
    finally:
        exclusions.apply([])
    assert "1Password" in recording.hotwords()
