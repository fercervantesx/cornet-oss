"""Settings > General: language, how long answers stay, the pointer trail, recordings, the talk and request keys."""

import objc
from AppKit import NSColorWell, NSView

from cornet.app.settings_window.core import KEY_CHOICES, SettingsWindow
from cornet.app.settings_window.widgets import checkbox, COL_W, MARGIN, NUMBER_W, popup, RIGHT_X, Stack, text_field
from cornet.settings import LANGUAGES


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > General."""

    @objc.python_method
    def general_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Language and answers")
        self.language_popup = popup([name for name, _ in LANGUAGES])
        self.timeout_field = text_field("0 = stays until you close it")
        s.fields(("Language", self.language_popup, MARGIN, COL_W), ("Answer clears after (seconds)", self.timeout_field, RIGHT_X, COL_W))
        self.trail_box = s.check(checkbox("Follow my pointer while I talk: point at things and say \"this\" or \"here\""))
        self.recordings_box = s.check(checkbox("Show Cornet in screen recordings"),
                                      "For filming a demo: Cornet's notch and cards then appear in recordings and your screenshots (never in Cornet's own).")

        s.section("Talk and request keys")
        self.talk_popup = popup(KEY_CHOICES)
        self.request_popup = popup(KEY_CHOICES)
        s.fields(("Talk key", self.talk_popup, MARGIN, COL_W), ("Request key", self.request_popup, RIGHT_X, COL_W))
        self.hold_box = s.check(checkbox("Hold to talk (push-to-talk): speak while the key is held"),
                                "Otherwise press the talk key once and speak: Cornet stops after the pause, or when you press "
                                "the key again. Esc cancels.")
        self.silence_field = text_field("1.5")
        self.accent_well = NSColorWell.alloc().initWithFrame_(((0, 0), (60, 26)))   # the colour of the dot and its trail
        s.fields(("Pause to stop (seconds)", self.silence_field, MARGIN, NUMBER_W), ("Accent color: the dot and its trail", self.accent_well, RIGHT_X, 60))
        s.text("F-keys need \"Use F1, F2, etc. keys as standard function keys\" turned on in Keyboard settings.", size=11)
        return view
