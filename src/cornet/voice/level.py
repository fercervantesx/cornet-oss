"""Loudness of the audio Cornet is hearing or playing right now, 0 to 1, for the notch waveform.

Audio threads call push(); the notch reads current() on its own timer. A plain float is enough: a stale or torn
read only changes one frame of an animation.
"""

import numpy as np

_value = 0.0
GAIN = 6.0  # speech RMS is about 0.02 to 0.2; this spreads it over the bars


def push(samples) -> None:
    global _value
    samples = np.asarray(samples, dtype="float32")
    rms = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
    _value = min(1.0, (rms * GAIN) ** 0.7)


def current() -> float:
    return _value


def reset() -> None:
    global _value
    _value = 0.0
