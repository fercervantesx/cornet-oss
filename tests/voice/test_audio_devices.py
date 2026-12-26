"""Microphones and speakers (voice/audio_devices.py)."""



# The rescan test goes first: the microphone tests below leave fake streams (which have no `active`) in
# audio_devices._inputs until they are garbage-collected, and refresh_audio_devices() declines to restart while it
# cannot read them. In the old test_cornet.py many other tests ran in between.
def test_audio_devices_are_rescanned_only_when_nothing_is_recording_or_playing(monkeypatch):
    from cornet.voice import playback
    from cornet.voice import audio_devices
    calls = []
    monkeypatch.setattr(audio_devices.sd, "_terminate", lambda: calls.append("stop"))
    monkeypatch.setattr(audio_devices.sd, "_initialize", lambda: calls.append("start"))
    assert audio_devices.refresh_audio_devices() and calls == ["stop", "start"]            # idle: restarted, so new headphones are listed
    busy = type("Stream", (), {"active": True})()
    audio_devices._inputs.add(busy)
    calls.clear()
    assert not audio_devices.refresh_audio_devices() and calls == []                       # a microphone stream is open: left alone
    audio_devices._inputs.discard(busy)
    monkeypatch.setattr(playback, "_playing", True)
    assert not audio_devices.refresh_audio_devices() and calls == []                       # speech is playing: left alone


def test_an_unusable_microphone_falls_back_to_the_default(monkeypatch):
    from cornet.voice import audio_devices
    opened = []

    class PickyStream:
        def __init__(self, samplerate, channels, dtype, device, callback):
            if device == "MacBook Pro Microphone":   # listed, but off with the lid closed
                raise audio_devices.sd.PortAudioError("Internal PortAudio error [PaErrorCode -9986]")
            opened.append(device)

        def start(self):
            pass

    monkeypatch.setattr(audio_devices.sd, "InputStream", PickyStream)
    monkeypatch.setattr(audio_devices, "input_rate", lambda device: 16000)
    stream, rate = audio_devices.open_input("MacBook Pro Microphone", lambda *a: None)
    assert opened == [None] and rate == 16000   # the system default was used instead


def test_no_working_microphone_explains_instead_of_leaking_a_portaudio_code(monkeypatch):
    import pytest
    from cornet.voice import audio_devices

    class Dead:
        def __init__(self, *a, **k):
            raise audio_devices.sd.PortAudioError("Internal PortAudio error [PaErrorCode -9986]")

    monkeypatch.setattr(audio_devices.sd, "InputStream", Dead)
    monkeypatch.setattr(audio_devices, "input_rate", lambda device: 16000)
    with pytest.raises(RuntimeError, match="lid closed"):
        audio_devices.open_input("MacBook Pro Microphone", lambda *a: None)


def test_a_microphone_that_fails_its_first_start_is_opened_on_the_second_try(monkeypatch):
    from cornet.voice import audio_devices
    starts = []

    class SlowToWake:
        def __init__(self, samplerate, channels, dtype, device, callback):
            pass

        def start(self):
            starts.append(1)
            if len(starts) == 1:   # a webcam's microphone, the first time after it was plugged in
                raise audio_devices.sd.PortAudioError("Internal PortAudio error [PaErrorCode -9986]")

    monkeypatch.setattr(audio_devices.sd, "InputStream", SlowToWake)
    monkeypatch.setattr(audio_devices, "input_rate", lambda device: 48000)
    monkeypatch.setattr(audio_devices.time, "sleep", lambda seconds: None)
    stream, rate = audio_devices.open_input(None, lambda *a: None)
    assert rate == 48000 and len(starts) == 2                                      # not an error for the person: the retry opened it
