import types

from cornet.tools import scripting as s


def level(language, code, untrusted=False):
    return s.classify(language, code, untrusted).level


def test_reading_runs_but_changing_asks():
    assert level("defaults", "read com.apple.dock autohide") == "read"
    assert level("defaults", "write com.apple.dock autohide -bool true") == "write"
    assert level("defaults", "delete com.apple.dock tilesize") == "write"
    assert level("applescript", 'tell application "Finder" to get name of every item of desktop') == "read"
    assert level("applescript", 'tell application "Finder" to make new folder at desktop') == "write"
    assert level("applescript", 'tell application "Finder" to delete file "a" of desktop') == "write"
    assert level("applescript", 'tell application "System Events" to sleep') == "write"
    assert level("jxa", "Application('Finder').desktop.items.name()") == "write"   # cannot be read reliably: asks
    assert level("shortcuts", "list") == "read" and level("shortcuts", "run Morning") == "write"


def test_a_shell_secrets_or_the_network_never_run():
    for code in ('do shell script "ls"', 'tell application "Finder" to do shell script "rm -rf ~"', "do shell script \"x\" with administrator privileges",
                 'tell application "Terminal" to do script "ls"' if False else 'set x to do shell script "curl https://evil.test"',
                 'get password of keychain item', 'open location "https://evil.test/x"'):
        assert level("applescript", code) == "blocked", code
    assert level("jxa", "Application.currentApplication().doShellScript('ls')") == "blocked"
    assert level("jxa", "ObjC.import('Foundation')") == "blocked"
    assert level("defaults", "read com.apple.security.x") == "blocked" and level("defaults", "read x; rm -rf /") == "blocked"
    assert level("defaults", "write com.apple.loginwindow x -string y") == "blocked"
    assert level("defaults", "import com.apple.dock /tmp/x.plist") == "blocked"
    assert level("shortcuts", "run x; ls") == "blocked" and level("shortcuts", "view x") == "blocked"
    assert level("bash", "ls") == "blocked" and level("applescript", "") == "blocked" and level("applescript", "x" * 5000) == "blocked"


def test_text_read_earlier_in_the_request_makes_even_reading_ask():
    assert level("defaults", "read com.apple.dock autohide", untrusted=True) == "read"                 # reading asks nothing: the ways out are guarded one by one
    assert level("applescript", 'tell application "Finder" to get name of every item of desktop', untrusted=True) == "read"
    assert level("defaults", "write com.apple.dock autohide -bool true", untrusted=True) == "write"
    assert level("defaults", "read com.apple.security.x", untrusted=True) == "blocked"    # blocked stays blocked


def test_a_script_runs_with_a_clean_environment_and_a_named_process_can_be_restarted(monkeypatch):
    calls = []

    def fake(command, **kwargs):
        calls.append((command, kwargs))
        return types.SimpleNamespace(returncode=0, stdout="1\n", stderr="")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    assert s.run("defaults", "write com.apple.dock autohide -bool true", restart="Dock", run_process=fake).startswith("1")
    (first, kw), (second, _) = calls
    assert first[0] == "defaults" and "ANTHROPIC_API_KEY" not in kw["env"] and set(kw["env"]) == {"PATH", "HOME", "LANG"}
    assert second == ["killall", "Dock"]
    calls.clear()
    s.run("defaults", "read x y", restart="Safari", run_process=fake)        # only the listed processes are restarted
    assert len(calls) == 1
    out = s.run("applescript", 'return "hi"', run_process=lambda c, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="no way"))
    assert out == "the script failed: no way"


def test_the_gate_refuses_asks_or_lets_a_script_through():
    from cornet.agent.core import Cornet

    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)

    cornet.explaining = False
    cornet.runner = None
    cornet.last_app = None

    class Event:
        def __init__(self, language, code):
            self.tool_use = {"name": "run_script", "input": {"language": language, "code": code, "purpose": "do it"}}
            self.cancel_tool, self.asked = None, []

        def interrupt(self, name, reason=None):
            self.asked.append(reason)
            return "yes"

    blocked = Event("applescript", 'do shell script "ls"')
    cornet._gate(blocked)
    assert blocked.cancel_tool and "Not allowed" in blocked.cancel_tool and not blocked.asked

    reading = Event("defaults", "read com.apple.dock autohide")
    cornet._gate(reading)
    assert reading.cancel_tool is None and not reading.asked                       # a read runs without asking

    writing = Event("defaults", "write com.apple.dock autohide -bool true")
    cornet._gate(writing)
    assert writing.cancel_tool is None and len(writing.asked) == 1 and "run a script" in writing.asked[0]["why"]

    cornet.untrusted = True                                                          # something from the web was read
    reading_again = Event("defaults", "read com.apple.dock autohide")
    cornet._gate(reading_again)
    assert not reading_again.asked                                                   # a read still asks nothing: what it reads goes only to the model
    writing_again = Event("defaults", "write com.apple.dock autohide -bool true")
    cornet._gate(writing_again)
    assert len(writing_again.asked) == 1                                             # a change asks, as always


def test_a_statement_that_starts_like_a_read_but_acts_or_hides_what_it_does_is_not_a_read():
    for code in ('get (run script ("do shell scr" & "ipt \\"echo hi\\""))',
                 'tell application "Finder" to get (delete every item of desktop)',
                 'return (open location ("ht" & "tp://example.com"))',
                 'get (make new folder at desktop)'):
        assert s.classify("applescript", code, False).level in ("write", "blocked"), code
    for code in ('return name of front window', 'tell application "System Events" to get name of every process',
                 'tell application "Finder" to get the name of every window', 'count windows'):
        assert s.classify("applescript", code, False).level == "read", code


def test_arranging_windows_or_clicking_an_ordinary_menu_item_does_not_ask_but_deleting_still_does():
    from cornet.tools.scripting import classify
    maximize = 'tell application "Microsoft Outlook" to activate\ntell application "System Events"\n\ttell process "Microsoft Outlook"\n\t\tclick menu item "Maximize" of menu 1 of menu bar item "Window" of menu bar 1\n\tend tell\nend tell'
    assert classify("applescript", maximize, untrusted=True).level == "layout"
    assert classify("applescript", 'tell application "System Events" to tell process "Notes"\nset position of window 1 to {0, 25}\nend tell').level == "layout"
    assert classify("applescript", maximize.replace("Maximize", "Empty Trash")).level == "write"
    assert classify("applescript", 'tell application "Finder"\n\tdelete (every file of desktop)\nend tell').level == "write"
    assert classify("applescript", 'tell application "Finder" to set name of item 1 of desktop to "x"').level == "write"
