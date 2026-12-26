"""The audio level the notch's waveform shows (voice/level.py)."""


def test_level_follows_loudness():
    from cornet.voice import level
    import numpy as np
    level.push(np.zeros(480, dtype="float32"))
    assert level.current() == 0.0
    level.push(np.full(480, 0.05, dtype="float32"))
    quiet = level.current()
    level.push(np.full(480, 0.4, dtype="float32"))
    assert 0 < quiet < level.current() <= 1.0  # louder audio gives a higher level, capped at 1
    level.reset()
    assert level.current() == 0.0
