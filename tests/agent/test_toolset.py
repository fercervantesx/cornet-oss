"""Tools as the model calls them (agent/toolset/)."""


def test_prose_cornet_writes_is_tidied_and_dictated_text_is_not():
    from cornet.agent import writing
    assert writing.clean("Thanks for the update — it’s “great”. I hope this helps!") == "Thanks for the update, it's \"great\"."
    assert writing.clean("Ship it 🚀 today – then rest.") == "Ship it today, then rest."
    assert writing.clean("Let me know if you need anything else.") == ""             # a chatbot closer is all there was
    from cornet.agent.core import Cornet
    typed = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda action, data: typed.append(data["text"]),
                    confirm=lambda r: True, stopped=lambda: False)
    tools = {t.tool_name: t for t in cornet.agent.tool_registry.registry.values()}
    tools["type_text"]("ok — dictated, “exact”")                                      # prose=false: untouched
    tools["type_text"]("ok — written by me, “tidy”", prose=True)
    assert typed == ["ok — dictated, “exact”", "ok, written by me, \"tidy\""]


def test_typing_with_no_field_focused_is_refused_once_and_pixel_models_get_pixel_coordinates():
    from cornet.agent.core import Cornet
    from cornet.tools.desktop import Desktop

    class Desk(Desktop):
        role = "AXWebArea"
        def __init__(self): super().__init__(binary="unused")
        def available(self): return True
        def focused_role(self): return self.role

    typed = []
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda action, data: typed.append(data["text"]),
                    confirm=lambda r: True, stopped=lambda: False, desk=Desk())
    tools = {t.tool_name: t for t in cornet.agent.tool_registry.registry.values()}
    first = tools["type_text"]("hello world")
    assert first.startswith("Not typed") and typed == []                     # a page in focus would only have scrolled
    tools["type_text"]("hello world")
    assert typed == ["hello world"]                                          # the same text again is deliberate
    cornet.desk.role = "AXTextArea"
    tools["type_text"]("something else")
    assert typed[-1] == "something else"                                     # a text field has focus: typed at once
    from cornet.loop.providers import profile_for
    assert profile_for({"provider": "local", "model_id": "m"})["coord_space"] == "norm1000"


def test_pointing_at_a_control_below_the_fold_scrolls_it_into_view_first(monkeypatch):
    from cornet.agent import observe
    from cornet.agent.core import Cornet
    from cornet.tools.desktop import Desktop
    monkeypatch.setattr(observe, "SETTLE", 0)

    class Desk(Desktop):
        y = 5000.0                                     # far below the bottom of any display
        scrolled = 0
        def __init__(self): super().__init__(binary="unused")
        def available(self): return True
        def bounds(self, ref): return (100.0, self.y, 200.0, 30.0)
        def describe(self, ref): return "text field 'Q25'"
        def on_screen(self, x, y): return y < 1000
        def scroll_to(self, ref): self.scrolled += 1; self.y = 400.0; return "ok"

    flown = []
    desk = Desk()
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    desk=desk, point_screen=lambda x, y, label: flown.append((x, y)))
    tools = {t.tool_name: t for t in cornet.agent.tool_registry.registry.values()}
    assert tools["point_at"]("@s:e15") == "pointed"
    assert desk.scrolled == 1 and flown == [(200.0, 415.0)]          # scrolled first, then flew to where it really is
