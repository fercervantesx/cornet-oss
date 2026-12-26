"""Which actions always ask (agent/sensitive.py)."""


def test_only_sensitive_actions_always_ask():
    from cornet.agent.sensitive import reason
    assert reason("press_control", {}, "button 'Send'") and reason("press_control", {}, "menu item 'Empty Trash'")
    assert reason("press_control", {}, "button 'Save'") is None and reason("press_control", {}, "button 'Bold'") is None
    assert reason("type_into", {"text": "x"}, "secure text field 'Password'")
    assert reason("type_into", {"text": "4242 4242 4242 4242"}, "text field 'Notes'")
    assert reason("type_into", {"text": "hello"}, "text field 'Notes'") is None
    assert reason("press_key", {"key": "q", "modifiers": ["command"]}) and reason("press_key", {"key": "return", "modifiers": ["cmd"]})
    assert reason("press_key", {"key": "s", "modifiers": ["cmd"]}) is None and reason("press_key", {"key": "return"}) is None
    assert reason("open_app", {"name": "Mail"}) is None and reason("click", {"x": 1, "y": 2}) is None
