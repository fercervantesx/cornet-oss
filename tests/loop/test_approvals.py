"""How Cornet words an action when it asks, and the yes it listens for (loop/approvals.py)."""

from cornet.loop.approvals import YES


def test_yes_regex_accepts_accentless_spanish():
    assert YES.search("sí")
    assert YES.search("si")  # Whisper often transcribes sí as si
    assert YES.search("Yeah, ok")
    assert not YES.search("no")


def test_every_action_the_agent_can_take_can_be_described_for_a_confirmation():
    from cornet.agent import gate
    from cornet.loop import approvals
    for action in sorted(gate.ACTIONS):
        for lang in ("en", "es"):
            text = approvals.describe({"action": action, "input": {"ref": "r1", "text": "t", "option": "o", "value": "1", "name": "n", "url": "https://x.test",
                                                                 "key": "a", "x": 1, "y": 2, "on": True, "window": 1, "tab": 2}, "label": "button 'Send request'"}, lang)
            assert isinstance(text, str) and text and "{" not in text, (action, lang, text)


def test_a_key_press_with_null_modifiers_does_not_crash_the_safety_check():
    from cornet.loop import approvals
    from cornet.agent import sensitive
    assert sensitive.reason("press_key", {"key": "return", "modifiers": None}) is None
    assert sensitive.reason("press_key", {"key": "q", "modifiers": ["cmd"]}) is not None
    assert "return" in approvals.describe({"action": "press_key", "input": {"key": "return", "modifiers": None}}, "en")


def test_declining_on_the_phone_declines_and_only_a_yes_approves():
    import threading
    from types import SimpleNamespace
    from cornet.loop.approvals import ApprovalsMixin
    from cornet.loop.state import INTERRUPT

    def ask(answer):
        INTERRUPT.clear()
        sent = []
        loop = SimpleNamespace(state={"remote_on": True, "lang": "en"}, pending={}, interrupt=INTERRUPT, remote_server=SimpleNamespace(notify=lambda kind, **f: sent.append((kind, f.get("text")))))

        def phone():   # the phone taps once the confirm_request has gone out and the Mac is waiting
            while not loop.pending.get("waiter"):
                pass
            waiter = loop.pending["waiter"]
            waiter["yes"] = answer
            waiter["event"].set()
        threading.Thread(target=phone, daemon=True).start()
        return ApprovalsMixin.confirm(loop, [{"action": "open_app", "input": {"name": "Notes"}}]), sent
    approved, sent = ask(True)
    assert approved is True and ("status", "acting") in sent
    declined, sent = ask(False)
    assert declined is False and any(kind == "status" and "declined" in text for kind, text in sent)
