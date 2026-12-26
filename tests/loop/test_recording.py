"""Listening after the talk key: pauses, a second press, Esc, push-to-talk, live mode (loop/recording.py)."""


class FakeMic:
    """Stands in for sd.InputStream: 0.05 s blocks, loud for `speech` seconds, then silent."""
    speech = 0.5

    def __init__(self, samplerate, channels, dtype, device, callback):
        self.callback, self.rate, self.running = callback, samplerate, False

    def start(self):
        import threading
        import time
        import numpy as np
        self.running = True

        def feed():
            began = time.monotonic()
            while self.running:
                loud = time.monotonic() - began < FakeMic.speech
                block = np.full((int(self.rate * 0.05), 1), 0.2 if loud else 0.0, dtype="float32")
                self.callback(block)
                time.sleep(0.05)
        threading.Thread(target=feed, daemon=True).start()

    def stop(self):
        self.running = False

    def close(self):
        pass


def with_fake_mic(run):
    # record() is in loop/recording.py and reads usable_input there; open_input() reads input_rate in voice/audio_devices.py
    from cornet.loop import recording
    from cornet.voice import audio_devices
    saved = audio_devices.sd.InputStream, recording.usable_input, audio_devices.input_rate
    audio_devices.sd.InputStream, recording.usable_input, audio_devices.input_rate = FakeMic, lambda mic: None, lambda device: 16000
    recording.INTERRUPT.clear()
    try:
        return run(recording)
    finally:
        audio_devices.sd.InputStream, recording.usable_input, audio_devices.input_rate = saved
        recording.INTERRUPT.clear()


def test_record_stops_after_the_pause():
    import queue
    import time

    def run(recording):
        began = time.monotonic()
        audio = recording.record(queue.Queue(), None, 0.6)
        return audio, time.monotonic() - began
    audio, took = with_fake_mic(run)
    assert audio is not None and 1.0 < took < 2.0, took  # 0.5 s of speech plus the 0.6 s pause


def test_record_second_press_ends_it_without_cancelling():
    import queue
    import threading
    import time

    def run(recording):
        events = queue.Queue()

        def second_press():
            time.sleep(0.4)
            recording.INTERRUPT.set()  # the key watcher sets this just before it queues "down"
            events.put("down")
        threading.Thread(target=second_press, daemon=True).start()
        audio = recording.record(events, None, 5.0)
        return audio, recording.INTERRUPT.is_set()
    audio, interrupted = with_fake_mic(run)
    assert audio is not None and not interrupted


def test_record_escape_cancels():
    import queue
    import threading
    import time

    def run(recording):
        def escape():
            time.sleep(0.4)
            recording.INTERRUPT.set()
        threading.Thread(target=escape, daemon=True).start()
        return recording.record(queue.Queue(), None, 5.0)
    assert with_fake_mic(run) is None


def test_record_gives_up_when_nobody_speaks():
    import queue
    import time
    FakeMic.speech = 0.0

    def run(recording):
        saved = recording.NO_SPEECH_WAIT
        recording.NO_SPEECH_WAIT = 0.8
        try:
            began = time.monotonic()
            audio = recording.record(queue.Queue(), None, 5.0)
            return audio, time.monotonic() - began
        finally:
            recording.NO_SPEECH_WAIT = saved
            FakeMic.speech = 0.5
    audio, took = with_fake_mic(run)
    assert audio is not None and took < 2.0, took


def test_push_to_talk_listens_until_the_key_is_let_go_and_ignores_pauses(monkeypatch):
    import queue, threading, time
    import numpy as np
    from cornet.loop import recording

    class Stream:
        def stop(self): pass
        def close(self): pass

    def fake_input(device, callback):
        def feed():   # a microphone: speech for a fifth of a second, then quiet, in small steps
            began = time.monotonic()
            while time.monotonic() - began < 3:
                loud = time.monotonic() - began < 0.2
                callback(np.ones((800, 1), dtype="float32") * (0.5 if loud else 0.0))
                time.sleep(0.02)
        threading.Thread(target=feed, daemon=True).start()
        return Stream(), 16000
    monkeypatch.setattr(recording, "open_input", fake_input)
    monkeypatch.setattr(recording, "usable_input", lambda mic: None)
    monkeypatch.setattr(recording, "resample", lambda audio, rate: audio)
    began = time.monotonic()
    audio = recording.record(queue.Queue(), None, silence_end=0.1)            # tap mode: the pause ends it
    assert time.monotonic() - began < 1.0 and audio.size > 0
    events = queue.Queue()
    threading.Timer(1.2, lambda: events.put("up")).start()
    began = time.monotonic()
    audio = recording.record(events, None, silence_end=0.1, hold=True)        # hold mode: the pause is ignored, the release ends it
    assert time.monotonic() - began >= 1.1 and audio.size > 0


def test_live_mode_steps_through_the_speech_while_the_key_is_held_and_drops_what_a_command_used(monkeypatch):
    import queue, threading, time
    import numpy as np
    from cornet.loop import recording

    class Stream:
        def stop(self): pass
        def close(self): pass

    def fake_input(device, callback):
        def feed():   # speech all the time: no pause for a pause-based mode to find
            began = time.monotonic()
            while time.monotonic() - began < 5:
                callback(np.ones((800, 1), dtype="float32") * 0.5)
                time.sleep(0.02)
        threading.Thread(target=feed, daemon=True).start()
        return Stream(), 16000
    monkeypatch.setattr(recording, "open_input", fake_input)
    monkeypatch.setattr(recording, "usable_input", lambda mic: None)
    monkeypatch.setattr(recording, "resample", lambda audio, rate: audio)
    calls = []

    def step(window, final):
        calls.append((len(window) / 16000, final, time.monotonic() - began))
        return 0.5 if not final and len(calls) == 2 else 0.0      # the second look finds a command that used the first half second
    events = queue.Queue()
    threading.Timer(1.8, lambda: events.put("up")).start()
    began = time.monotonic()
    ok = recording.record_stream(events, None, step)
    assert ok and calls[-1][1] and not any(c[1] for c in calls[:-1])              # only the last look is final
    assert len([c for c in calls if not c[1]]) >= 2 and calls[0][2] < 1.0           # it looked while the key was still held
    assert calls[2][0] < calls[1][0] + 0.7                                          # the half second used was dropped from the next window


def test_the_speech_model_is_known_to_be_cached_only_when_its_weights_are_there(tmp_path, monkeypatch):
    from cornet.loop import recording
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    assert not recording.whisper_cached("small")
    snap = tmp_path / "hub/models--Systran--faster-whisper-small/snapshots/abc"
    snap.mkdir(parents=True)
    assert not recording.whisper_cached("small")           # a folder without the weights is not a download
    (snap / "model.bin").write_bytes(b"x")
    assert recording.whisper_cached("small") and not recording.whisper_cached("base")
