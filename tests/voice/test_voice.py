import threading
import time

import pytest

from cornet.voice import system_voice as voice


class FakeVoice:
    def __init__(self, name, language, identifier, quality=1):
        self._name, self._language, self._identifier, self._quality = name, language, identifier, quality

    name = lambda self: self._name  # noqa: E731
    language = lambda self: self._language  # noqa: E731
    identifier = lambda self: self._identifier  # noqa: E731
    quality = lambda self: self._quality  # noqa: E731


ROBOT = FakeVoice("Grandma", "en-US", "com.apple.eloquence.en-US.Grandma")
JOKE = FakeVoice("Albert", "en-US", "com.apple.speech.synthesis.voice.Albert")
BASIC = FakeVoice("Samantha", "en-US", "com.apple.voice.compact.en-US.Samantha", 1)
PREMIUM = FakeVoice("Zoe", "en-US", "com.apple.voice.premium.en-US.Zoe", 3)
ENHANCED = FakeVoice("Evan", "en-US", "com.apple.voice.enhanced.en-US.Evan", 2)
BRITISH = FakeVoice("Daniel", "en-GB", "com.apple.voice.compact.en-GB.Daniel")
ALEX = FakeVoice("Alex", "en-US", "com.apple.speech.synthesis.voice.Alex")
PAULINA = FakeVoice("Paulina", "es-MX", "com.apple.voice.compact.es-MX.Paulina")
MONICA = FakeVoice("Mónica", "es-ES", "com.apple.voice.compact.es-ES.Monica")


def test_novelty_voices_are_never_chosen():
    assert voice.pick_voice([ROBOT, JOKE], "en") is None
    assert voice.pick_voice([ROBOT, JOKE, BASIC], "en") is BASIC


def test_the_highest_quality_installed_voice_wins():
    assert voice.pick_voice([BASIC, ENHANCED, PREMIUM], "en") is PREMIUM
    assert voice.pick_voice([BASIC, ENHANCED], "en") is ENHANCED


def test_alex_is_the_one_old_voice_that_is_allowed():
    assert voice.pick_voice([JOKE, ALEX], "en") is ALEX


def test_the_preferred_region_beats_a_better_voice_of_another_region():
    assert voice.pick_voice([BRITISH, BASIC], "en") is BASIC          # en-US first
    assert voice.pick_voice([MONICA, PAULINA], "es") is PAULINA       # es-MX first
    assert voice.pick_voice([MONICA], "es") is MONICA                 # otherwise any Spanish


def test_no_voice_for_a_language_gives_none_not_a_wrong_language():
    assert voice.pick_voice([BASIC, PAULINA], "es") is PAULINA
    assert voice.pick_voice([BASIC], "es") is None


def test_a_voice_the_user_chose_wins_while_it_is_installed():
    voices = [BASIC, ENHANCED, PREMIUM]
    assert voice.pick_voice(voices, "en", preferred=BASIC.identifier()) is BASIC   # chosen over a better one
    assert voice.pick_voice(voices, "en", preferred="com.apple.voice.gone.en-US.Ghost") is PREMIUM   # uninstalled: automatic
    assert voice.pick_voice(voices, "en", preferred=PAULINA.identifier()) is PREMIUM   # a Spanish voice cannot speak English
    assert voice.pick_voice([JOKE, ROBOT, BASIC], "en", preferred=JOKE.identifier()) is BASIC   # novelty is never allowed


def test_the_voice_menu_lists_natural_voices_best_first():
    listed = voice.natural_voices([ROBOT, JOKE, BASIC, ENHANCED, PREMIUM, BRITISH], "en")
    assert listed == [PREMIUM, ENHANCED, BASIC, BRITISH]   # US first, best quality first; no novelty voices
    assert voice.natural_voices([BASIC], "es") == []


def test_menu_labels_name_the_region_and_the_tier():
    assert voice.label_for(PREMIUM) == "Zoe (US), Premium"
    assert voice.label_for(PAULINA) == "Paulina (MX), Basic"
    assert voice.label_for(BRITISH) == "Daniel (GB), Basic"
    apple_named = FakeVoice("Angélica (Enhanced)", "es-MX", "com.apple.voice.enhanced.es-MX.Angelica", 2)
    assert voice.label_for(apple_named) == "Angélica (MX), Enhanced"   # the tier is not said twice


def test_the_settings_link_targets_the_accessibility_pane():
    assert voice.SETTINGS_PANE.startswith("x-apple.systempreferences:com.apple.Accessibility-Settings.extension")


def test_the_real_macos_voice_renders_audio_off_the_main_thread():
    pytest.importorskip("AVFoundation")
    from AppKit import NSApplication, NSDate, NSRunLoop
    NSApplication.sharedApplication()
    speaker = voice.SystemVoice()
    if speaker.voice_for("en") is None:
        pytest.skip("no natural English voice installed")
    result = {}

    def work():
        try:
            result["audio"] = speaker.create("Hello from Cornet.", "en")
        except Exception as error:  # reported by the assert below
            result["error"] = error

    worker = threading.Thread(target=work)
    worker.start()
    deadline = time.time() + 30
    while worker.is_alive() and time.time() < deadline:   # the app's main thread runs a run loop; so must this one
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.05))
    assert "error" not in result, result.get("error")
    samples, rate = result["audio"]
    assert rate > 8000 and 0.5 < len(samples) / rate < 6.0 and float(abs(samples).max()) > 0.05


def test_playback_limits_peaks_fades_the_edges_and_keeps_the_length():
    import numpy as np
    from cornet.voice import playback
    loud = np.full(24000, 1.7, dtype=np.float32)
    out = playback.prepare(loud, 24000)
    assert len(out) == 24000 and float(np.max(np.abs(out))) <= playback.PEAK + 1e-6
    assert out[0] == 0.0 and out[-1] == 0.0 and out[12000] > 0.9   # faded at both ends, untouched in the middle


def test_a_long_text_is_cut_at_sentence_ends_into_pieces_that_fit():
    from cornet.voice.voice_engines import chunks
    text = "A sentence that goes on a little. " * 25
    pieces = chunks(text, 280)
    assert len(pieces) >= 3 and all(len(p) <= 280 for p in pieces) and " ".join(pieces) == text.strip()
    assert chunks("Short one. Another.", 280) == ["Short one. Another."]
    assert all(len(p) <= 100 for p in chunks("word " * 200, 100)) and chunks("   ") == []        # one enormous sentence is cut at a space
