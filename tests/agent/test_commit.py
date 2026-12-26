from cornet.agent import commit


def test_final_buttons_are_recognised_by_their_names():
    assert commit.commits("button 'Send request'") and commit.commits("Place order") and commit.commits("Pay now")
    assert not commit.commits("button 'Cancel'") and not commit.commits("Full name") and not commit.commits("")


def test_return_in_a_browser_form_field_sends_the_form():
    assert commit.return_submits("Safari", 'StandardWindow "Contact"; focus: TextField "Email" = "a@b.c"')
    assert commit.return_submits("Safari", 'StandardWindow "Contact"; focus: PopUpButton "Country" = "Mexico"')
    assert not commit.return_submits("Safari", 'StandardWindow "Contact"; focus: TextArea "Message"')   # Return there is a new line
    assert not commit.return_submits("Finder", 'StandardWindow "Desktop"; focus: TextField "name"')    # not a web form


def test_the_gate_holds_back_a_send_when_the_form_is_incomplete(monkeypatch):
    from cornet.agent import gate
    from cornet.agent import prompts
    from cornet.agent.core import Cornet

    class Desk:
        def available(self): return True
        def describe(self, ref): return "button 'Send request'"
        def snapshot(self, app=None, region=None, everything=False, max_lines=0): return 'textfield "Full name" = "Ana Torres"'
        def where(self): return ""

    class Checker:
        def __call__(self, messages): return "- name: done\n- newsletter: not done\nRESULT: NO - The newsletter box is not ticked."

    real = gate.Agent   # the check before a commit builds its checker in gate.py
    monkeypatch.setattr(gate, "Agent", lambda **kw: Checker() if kw.get("system_prompt") == prompts.PRECOMMIT_SYSTEM else real(**kw))
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True,
                    stopped=lambda: False, desk=Desk(), front_app=lambda: "Safari")
    cornet.request = "Fill the form with Ana Torres, tick the newsletter and send it"
    event = type("E", (), {"tool_use": {"name": "press_control", "input": {"ref": "@s:e1"}}, "cancel_tool": None})()
    assert cornet._gate_commit(event, "press_control", {"ref": "@s:e1"}) is True
    assert "newsletter box is not ticked" in event.cancel_tool and cornet.commit_refusals == 1


def test_the_browser_tools_find_tabs_and_snapshot_a_page():
    import json
    import types
    from cornet.tools import browser

    def run(cmd, input, capture_output, text, timeout):
        if "every tab" in input or "count of tabs" in input:
            out = "1\t1\tForm\thttps://a.test/form\n1\t2\tMail\thttps://b.test/\n"
        else:
            out = json.dumps({"title": "Contact request", "url": "https://a.test/form", "elements": [
                {"ref": "r1", "tag": "input", "type": "text", "name": "Full name", "value": ""},
                {"ref": "r2", "tag": "select", "name": "Country", "value": "Choose", "options": ["Mexico", "Spain"]},
                {"ref": "r3", "tag": "input", "type": "checkbox", "name": "Newsletter", "checked": False},
                {"ref": "r4", "tag": "button", "name": "Send request"}, {"ref": "r5", "tag": "canvas", "name": "drawing surface 800x600"}]})
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    assert browser.tabs("Safari", run) == [(1, 1, "Form", "https://a.test/form"), (1, 2, "Mail", "https://b.test/")]
    text, names = browser.snapshot("Safari", run)
    assert '@r2 select "Country" = "Choose" options ["Mexico", "Spain"]' in text and "@r3 checkbox \"Newsletter\" [unchecked]" in text
    assert names["r4"] == "button 'Send request'" and "drawing surface" in names["r5"]
    assert browser.pick_browser("Finder", ["Finder", "Google Chrome"]) == "Google Chrome" and browser.pick_browser("Safari", []) == "Safari"
    assert browser.pick_browser("Finder", ["Finder"]) is None
