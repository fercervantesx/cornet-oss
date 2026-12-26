import numpy as np

from cornet.voice import endpoint
from cornet.voice.endpoint import SAMPLE_RATE, WINDOW, Endpointer


def loud_means_speech(segment: np.ndarray) -> np.ndarray:
    # Stand-in for the Silero model: a window is speech when it is loud. Real timing, no model download.
    return (np.abs(segment.reshape(-1, WINDOW)).mean(axis=1) > 0.05).astype(np.float32)


def pcm(seconds: float, level: float, rate: int = SAMPLE_RATE) -> bytes:
    samples = np.full(int(seconds * rate), level, dtype=np.float32)
    return (samples * 32767).astype("<i2").tobytes()


def stream(ep: Endpointer, parts: list[tuple[float, float]], rate: int = SAMPLE_RATE, chunk: float = 0.1):
    """Feeds (seconds, level) parts in 0.1 s chunks. Returns (utterance or None, seconds fed when it ended)."""
    fed = 0.0
    for seconds, level in parts:
        for _ in range(int(round(seconds / chunk))):
            result = ep.feed(pcm(chunk, level, rate))
            fed += chunk
            if result is not None:
                return result, fed
    return None, fed


def test_ends_after_the_pause_following_speech():
    ep = Endpointer(silence_end=1.0, vad=loud_means_speech)
    utterance, fed = stream(ep, [(0.5, 0.0), (1.0, 0.3), (3.0, 0.0)])
    assert utterance is not None
    assert 2.4 <= fed <= 2.8, fed  # speech ends at 1.5 s, the pause needs 1.0 s more
    seconds = len(utterance) / SAMPLE_RATE
    assert 1.5 <= seconds <= 2.0, seconds  # quiet before + the words + a short tail, not the whole pause


def test_waiting_for_speech_never_ends_and_never_grows():
    ep = Endpointer(silence_end=1.0, vad=loud_means_speech)
    utterance, _ = stream(ep, [(20.0, 0.0)])
    assert utterance is None
    assert len(ep.audio) / SAMPLE_RATE <= endpoint.PREROLL_SECONDS + 0.5  # only the last moments are kept


def test_a_click_is_not_speech():
    ep = Endpointer(silence_end=0.5, vad=loud_means_speech)
    utterance, _ = stream(ep, [(1.0, 0.0), (0.06, 0.4), (3.0, 0.0)])
    assert utterance is None  # shorter than START_WINDOWS: someone tapping the phone is not a request


def test_the_pause_must_last_the_whole_silence_time():
    ep = Endpointer(silence_end=1.5, vad=loud_means_speech)
    utterance, _ = stream(ep, [(1.0, 0.3), (1.0, 0.0), (1.0, 0.3), (0.5, 0.0)])
    assert utterance is None  # a one-second breath between sentences does not end the request


def test_other_sample_rates_are_resampled():
    ep = Endpointer(silence_end=0.5, rate=48000, vad=loud_means_speech)
    utterance, _ = stream(ep, [(0.3, 0.0), (1.0, 0.3), (2.0, 0.0)], rate=48000)
    assert utterance is not None and 1.2 <= len(utterance) / SAMPLE_RATE <= 2.0


def test_the_real_model_hears_silence_as_silence():
    ep = Endpointer(silence_end=0.5)   # the Silero model that ships with faster-whisper
    utterance, _ = stream(ep, [(5.0, 0.0)])
    assert utterance is None and not ep.heard
