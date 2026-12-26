"""The microphones and speakers: listing them (PortAudio restarted so newly connected ones appear), opening the microphone with a
fallback to the default, and resampling to Whisper's 16 kHz."""

import time
import weakref

import numpy as np
import sounddevice as sd
from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

from cornet.voice import playback


SAMPLE_RATE = 16000  # ponytail: fixed; Whisper wants 16 kHz mono
SILENCE_RMS = 0.01  # below this average level, a recording is treated as silence
_inputs = weakref.WeakSet()   # the microphone streams Cornet has open: PortAudio must not be restarted under one


def refresh_audio_devices() -> bool:
    """PortAudio lists the audio devices once, when it starts, so headphones connected later are missing from every list until it is started
    again (which takes a few milliseconds). It is only restarted when nothing is recording or playing, because a stream open across the
    restart would be left pointing at nothing. True if it was restarted."""
    try:
        if any(stream.active for stream in _inputs):
            return False
        try:
            if playback.active():   # speech is playing
                return False
            playback.close()   # the idle output stream would be left pointing at nothing by the restart
        except RuntimeError:
            pass
        sd._terminate()
        sd._initialize()
        return True
    except Exception:
        return False


def input_devices() -> list[str]:
    names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0]
    return list(dict.fromkeys(names))  # unique, in system order


def mic_access_problem() -> str | None:
    # macOS gives silence, not an error, when Cornet has no microphone access. This says so explicitly.
    if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 3:  # 3 = authorized
        return None
    return ("Cornet has no microphone access: System Settings > Privacy & Security > Microphone, "
            "switch Cornet on")


def output_devices() -> list[str]:
    names = [d["name"] for d in sd.query_devices() if d["max_output_channels"] > 0]
    return list(dict.fromkeys(names))


def usable_output(name: str | None) -> str | None:
    # A speaker that is unplugged falls back to the system default output.
    return name if name in output_devices() else None


def usable_input(mic: str | None) -> str | None:
    # A microphone that is unplugged (e.g. Bluetooth headphones) falls back to the system default.
    names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0]
    return mic if mic in names else None


def input_rate(device: str | None) -> int:
    # Open the microphone at its own rate: some devices refuse 16 kHz with an internal PortAudio error.
    return int(sd.query_devices(device, "input")["default_samplerate"])


def open_input(device: str | None, on_audio) -> tuple["sd.InputStream", int]:
    # Opens and starts the microphone chosen in Settings. macOS can refuse a microphone that is listed but unusable (the
    # built-in one with the lid closed, a headset another app holds), so the system default is tried before giving up.
    failure = None
    for candidate in ([device, None] if device is not None else [None]):
        for attempt in (1, 2):   # some microphones (a webcam's, a phone's) fail the first start after being plugged in and open on the second
            try:
                rate = input_rate(candidate)
                stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32", device=candidate, callback=on_audio)
                _inputs.add(stream)
                stream.start()
                return stream, rate
            except sd.PortAudioError as error:
                failure = error
                time.sleep(0.3)
    raise RuntimeError(f"could not open the microphone ({failure}). With the Mac's lid closed its built-in microphone "
                       "is off: connect another one, or choose it in Settings.") from failure


def resample(audio: np.ndarray, rate: int) -> np.ndarray:
    # Whisper wants 16 kHz; linear resampling is enough for speech.
    if rate == SAMPLE_RATE or audio.size == 0:
        return audio.astype(np.float32)
    n = int(len(audio) * SAMPLE_RATE / rate)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
