"""Settings > Speech: the microphone, its test, and the speech model Cornet hears you with."""

import threading

import numpy as np
import objc
import sounddevice as sd
from AppKit import NSMakeRect, NSView
from PyObjCTools import AppHelper
from faster_whisper import WhisperModel

from cornet import launch
from cornet.app.settings_window.core import ENGINE_CHOICES, SettingsWindow
from cornet.app.settings_window.widgets import BUTTON_INSET, caption, checkbox, FULL_W, label, MARGIN, popup, push_button, Stack
from cornet.settings import SYSTEM_DEFAULT
from cornet.voice.audio_devices import input_devices, input_rate, mic_access_problem, resample, SILENCE_RMS, usable_input


def record_on_main(seconds: int, device, rate: int) -> np.ndarray:
    # Starting the device must happen on the main thread (macOS aborts otherwise), but it returns at once.
    # Waiting for the recording does not touch the device, so it runs on the calling thread and the window stays live.
    done = threading.Event()
    box = {}

    def start():
        try:
            box["audio"] = sd.rec(seconds * rate, samplerate=rate, channels=1, dtype="float32", device=device)
        except Exception as e:  # re-raised on the calling thread
            box["error"] = e
        finally:
            done.set()

    AppHelper.callAfter(start)
    done.wait()
    if "error" in box:
        raise box["error"]
    sd.wait()
    return box["audio"]


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Speech."""

    def testMicrophone_(self, sender):
        # Records four seconds from the selected microphone, then shows the level and what was heard.
        mic = self.mic_popup.titleOfSelectedItem()
        device = usable_input(None if mic == SYSTEM_DEFAULT else mic)
        self.test_button.setEnabled_(False)
        self.test_result.setStringValue_("Recording for 4 seconds, say something…")

        def work():
            try:
                rate = input_rate(device)
                audio = resample(record_on_main(4, device, rate)[:, 0], rate)
                rms, peak = float(np.sqrt(np.mean(audio ** 2))), float(np.abs(audio).max())
                level = f"Level: peak {peak:.2f}, average {rms:.3f}"
                if rms == 0 and mic_access_problem():  # recording first lets macOS ask for access
                    text = mic_access_problem()
                elif rms < SILENCE_RMS:
                    text = f"{level}\nToo quiet to be speech. Check the input level in System Settings > Sound."
                else:
                    if getattr(self, "stt", None) is None:
                        self.stt = WhisperModel("base", device="cpu", compute_type="int8")
                    segments, _ = self.stt.transcribe(audio, language=None, vad_filter=True)
                    heard = " ".join(seg.text for seg in segments).strip() or "(nothing recognized)"
                    text = f"{level}\nHeard: {heard}"
            except Exception as e:  # shown in the window
                text = f"Test failed: {e}"
            AppHelper.callAfter(self.show_test_result, text)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def show_test_result(self, text):
        self.test_result.setStringValue_(text)
        self.test_button.setEnabled_(True)

    @objc.python_method
    def speech_panel(self) -> NSView:
        """The speech Cornet understands from you (the Voice tab is the voice it speaks with): pick the speech model, download it if it is not on this Mac yet (speech_chooser.py)."""
        from cornet.app.settings_window.speech_chooser import HEIGHT as CHOOSER_H, SpeechChooser
        view = self.panel()
        s = Stack(view)
        s.section("Microphone")
        self.mic_popup = popup([SYSTEM_DEFAULT, *input_devices()])
        self.test_button = push_button("Test microphone (4 s)", self, "testMicrophone:")
        s.with_button(self.mic_popup, self.test_button)
        self.test_result = s.text("", size=11, room="Level: peak 0.00, average 0.000\nToo quiet to be speech. Check the input level in "
                                                  "System Settings > Sound.")
        self.test_result.setMaximumNumberOfLines_(3)

        s.section("Speech model")
        s.text("Pick the model that turns your voice into text. Models run on this Mac and are downloaded once, when you choose them.")
        # The chooser lays itself out from its lower-left corner; its button's bezel inset reaches past the width it is given.
        holder = s.add(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, CHOOSER_H)), CHOOSER_H, w=FULL_W + BUTTON_INSET)
        self.speech_chooser = SpeechChooser.alloc().init()
        self.speech_chooser.build(holder, 0, 0, FULL_W, label, caption)
        s.text("The model above also reads your whole request when no command ran live.", size=11)
        self.live_box = s.check(checkbox("Live commands"), "Hold the talk key and say commands; simple ones (open an app) run as you speak.")
        if launch.DEV_PROVIDERS:   # the engine that hears you as you speak is chosen here, next to the models (developer builds)
            self.engine_popup = popup(ENGINE_CHOICES)
            s.fields(("Engine that hears you as you speak", self.engine_popup, MARGIN, FULL_W))
        return view
