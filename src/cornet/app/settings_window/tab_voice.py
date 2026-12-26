"""Settings > Voice and System voices: the speaker, the voice Cornet speaks with, and this Mac's own voices."""

import objc
from AppKit import NSMakeRect, NSView, NSWorkspace
from Foundation import NSURL

from cornet.app.settings_window.core import SettingsWindow
from cornet.app.settings_window.widgets import (BUTTON_INSET, caption, CONTROL_H, FULL_W, label, popup, push_button,
    Stack)
from cornet.settings import SYSTEM_DEFAULT
from cornet.voice import system_voice as voice
from cornet.voice.audio_devices import output_devices


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Voice and Settings > System voices."""

    @objc.python_method
    def voice_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Speaker")
        self.output_popup = popup([SYSTEM_DEFAULT, *output_devices()])
        s.add(self.output_popup, CONTROL_H)

        s.section("Cornet's voice")
        s.text("Pick the voice Cornet speaks with and play a sample first. Some voices are downloaded once, when you choose them; a Mac "
               "with little memory is warned before a heavy one.")
        from cornet.app.settings_window.voice_chooser import HEIGHT as VOICE_H, VoiceChooser
        holder = s.add(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, VOICE_H)), VOICE_H, w=FULL_W + BUTTON_INSET)
        self.voice_chooser = VoiceChooser.alloc().init()
        self.voice_chooser.build(holder, 0, 0, FULL_W, label, caption)

        return view

    @objc.python_method
    def system_voices_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("This Mac's voices")
        self.voice_popups, self.voice_ids = {}, {}
        for row, (code, title, _sample) in enumerate(self.VOICE_TITLES):
            s.add(caption(title, 0, 0, FULL_W), 16, gap=4)
            menu = popup()
            preview = push_button("Preview", self, "previewVoice:")
            preview.setTag_(row)
            s.with_button(menu, preview)
            self.voice_popups[code] = menu
        self.voice_hint = s.text("", size=11, room="Only Basic voices are installed for English and Spanish. Enhanced and Premium voices "
                                 "sound much more natural and are free: tap the button below, then System Voice, Manage Voices, and "
                                 "download one. It appears here when you come back.")
        s.buttons(push_button("Get better voices…", self, "openVoiceSettings:"), push_button("Refresh voices", self, "refreshVoices:"))

        return view

    @objc.python_method
    def selected_voice(self, code: str) -> str:
        # The identifier chosen for a language; "" means "the best installed", which is also the fallback.
        popup, ids = getattr(self, "voice_popups", {}).get(code), getattr(self, "voice_ids", {}).get(code, [""])
        index = popup.indexOfSelectedItem() if popup is not None else 0
        return ids[index] if 0 <= index < len(ids) else ""

    @objc.python_method
    def fill_voices(self, chosen: dict | None = None) -> None:
        # Lists what is installed right now. chosen maps a language to the identifier to select; without it,
        # whatever is selected stays selected (a refresh must not move the user's choice).
        installed = voice.installed_voices()
        basic_only = []
        for code, popup in self.voice_popups.items():
            wanted = (chosen or {}).get(code) if chosen is not None else self.selected_voice(code)
            options = voice.natural_voices(installed, code)
            self.voice_ids[code] = [""] + [v.identifier() for v in options]
            popup.removeAllItems()
            popup.addItemsWithTitles_(["Automatic (best installed)"] + [voice.label_for(v) for v in options])
            popup.selectItemAtIndex_(self.voice_ids[code].index(wanted) if wanted in self.voice_ids[code] else 0)
            if not options or max(v.quality() for v in options) < 2:
                basic_only.append("English" if code == "en" else "Spanish")
        if basic_only:
            self.voice_hint.setStringValue_(
                f"Only Basic voices are installed for {' and '.join(basic_only)}. Enhanced and Premium voices sound "
                "much more natural and are free: tap the button below, then System Voice, Manage Voices, and "
                "download one. It appears here when you come back.")
        else:
            self.voice_hint.setStringValue_("Enhanced or Premium voices are installed. More are available with the button "
                                            "below (System Voice, Manage Voices).")

    def previewVoice_(self, sender):
        code, _title, sample = self.VOICE_TITLES[sender.tag()]
        identifier = self.selected_voice(code)
        if not identifier:   # Automatic: the voice Cornet would use
            best = voice.pick_voice(voice.installed_voices(), code)
            identifier = best.identifier() if best is not None else ""
        if identifier:
            voice.preview(identifier, sample)

    def openVoiceSettings_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(voice.SETTINGS_PANE))

    def refreshVoices_(self, sender):
        self.fill_voices()
