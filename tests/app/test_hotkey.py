"""The talk and request keys (app/hotkey.py)."""


def test_hotkey_role_to_key_mapping():
    from cornet.app.hotkey import TalkKeyWatcher
    watcher = TalkKeyWatcher("left option", "F4", lambda: None, lambda: None, lambda: None,
                             lambda: None, lambda: None)
    assert watcher.triggers[58] == ("talk", True)  # flags-style: press/release via flags changes
    assert watcher.triggers[118] == ("request", False)  # plain key: press/release via down/up
