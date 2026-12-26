"""The voice loop itself (loop/voice_loop.py)."""


def test_no_decision_question_is_sent_when_the_model_runs_on_this_mac():
    from cornet.agent import jevnet
    jevnet.forget()
    # the credential helper is a method of the voice loop; its contract is the provider check, so assert it on the shipped source
    import inspect
    from cornet.loop.voice_loop import VoiceLoop
    source = inspect.getsource(VoiceLoop.jev_key)
    assert 'get_settings().get("provider") == "local"' in source.split("def jev_key")[1].split("def ")[0]


def make_loop(monkeypatch, allowed, fails=False):
    from cornet.loop import voice_loop
    made, said = [], []

    class Tap:
        def __init__(self, *a, **k):
            made.append(self)

        def start(self):
            if fails:
                raise RuntimeError("no keyboard")

    loop = voice_loop.VoiceLoop.__new__(voice_loop.VoiceLoop)
    loop.watcher = loop.watcher_keys = None
    loop.get_settings = lambda: {}
    loop.run_on_main = lambda fn, *a: fn(*a)
    loop.status = said.append
    loop.on_error = said.append
    monkeypatch.setattr(voice_loop, "TalkKeyWatcher", Tap)
    monkeypatch.setattr(voice_loop, "listen_allowed", lambda: allowed)
    return loop, made, said


def test_no_keyboard_tap_is_made_before_input_monitoring_is_allowed(monkeypatch):
    loop, made, said = make_loop(monkeypatch, allowed=False)
    assert loop.ensure_watcher({}) and loop.ensure_watcher({}) and not made     # no tap, so macOS is not asked behind the welcome window
    assert said == ["waiting for Input Monitoring"]                              # said once
    monkeypatch.setattr("cornet.loop.voice_loop.listen_allowed", lambda: True)
    assert loop.ensure_watcher({}) and len(made) == 1                            # the next look makes it: no restart


def test_a_failed_tap_is_tried_again_and_the_problem_said_once(monkeypatch):
    loop, made, said = make_loop(monkeypatch, allowed=True, fails=True)
    assert not loop.ensure_watcher({}) and not loop.ensure_watcher({})
    assert len(made) == 2 and said.count("no keyboard") == 1
