from cornet.app import notify


def test_a_notification_falls_back_to_a_card_outside_the_app_and_never_raises():
    shown = []
    notices = type("N", (), {"show": lambda self, ident, title, text, ask: shown.append((title, text, ask))})()
    n = notify.Notifier(notices, real=False)
    n.ensure_permission()                                     # nothing to ask for outside the bundle
    n.post("Morning meetings", "Two meetings today.")
    assert shown == [("Morning meetings", "Two meetings today.", False)]
    calls = []

    def flaky(fn, *args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("no centre")
        return fn(*args)
    broken = notify.Notifier(notices, run_on_main=flaky, real=True)
    broken.post("X", "y")                                      # the real path failing is not an error: the same words appear on a card
    assert broken.real is False and shown[-1] == ("X", "y", False)
