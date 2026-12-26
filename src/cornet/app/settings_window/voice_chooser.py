"""The control that picks how Cornet speaks: a menu of the voices (voice_models.py), a button that plays a short sample of the one chosen,
a Download button for a voice that needs files, a progress bar, and a plain warning when this Mac is short of memory for it. Used by the
first-run guide and by Settings > Voice, so both look and behave the same.

Choosing a voice that is ready uses it at once ("voice_model" in settings); choosing one that needs a download shows its size and any memory
warning, and it is used when the download finishes. "auto" (the default) means this Mac's own voice."""

from __future__ import annotations

import threading

import objc
from AppKit import NSButton, NSMakeRect, NSObject, NSPopUpButton, NSProgressIndicator
from PyObjCTools import AppHelper

from cornet.voice import speech_models
from cornet.voice import voice_models
from cornet.settings import load_settings, save_settings

STATUS_H = 58            # four lines of 11-point status text
HEIGHT = STATUS_H + 6 + 26 + 8 + 26   # status, the bar and button row, the menu
AUTO = "Automatic: this Mac's voice"
SAMPLE_TEXT = {"en": "Done. The Reports folder now exists on the Desktop.", "es": "Listo. La carpeta Informes ya está en el Escritorio."}


def describe(v: voice_models.Voice) -> str:
    problem = voice_models.runtime_problem(v)
    if problem:
        return f"{v.name}, not in this version yet"
    if v.files and not voice_models.installed(v):
        return f"{v.name}, {v.mb} MB download"
    return v.name


class VoiceChooser(NSObject):
    @objc.python_method
    def build(self, parent, x: float, y: float, width: float, label, caption):
        """Add the controls inside the box from (x, y) (lower-left) up to HEIGHT. From the top: the menu, the bar with Play sample and Download, the status."""
        self.voices = voice_models.VOICES
        self.popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(x, y + HEIGHT - 26, width, 26), False)
        self.popup.setTarget_(self)
        self.popup.setAction_("changed:")
        parent.addSubview_(self.popup)
        self.play = NSButton.alloc().initWithFrame_(NSMakeRect(x - 6, y + STATUS_H + 6, 130, 26))
        self.play.setTitle_("Play sample")
        self.play.setTarget_(self)
        self.play.setAction_("sample:")
        parent.addSubview_(self.play)
        self.button = NSButton.alloc().initWithFrame_(NSMakeRect(x + width - 124, y + STATUS_H + 6, 130, 26))
        self.button.setTarget_(self)
        self.button.setAction_("press:")
        parent.addSubview_(self.button)
        self.bar = NSProgressIndicator.alloc().initWithFrame_(NSMakeRect(x + 134, y + STATUS_H + 12, width - 280, 14))
        self.bar.setIndeterminate_(False)
        self.bar.setMinValue_(0.0)
        self.bar.setMaxValue_(1.0)
        self.bar.setHidden_(True)
        parent.addSubview_(self.bar)
        self.status = label("", x, y, width, STATUS_H, size=11, quiet=True)
        parent.addSubview_(self.status)
        self.cancel = threading.Event()
        self.working = False
        self.reload()
        return HEIGHT

    @objc.python_method
    def reload(self) -> None:
        chosen = load_settings().get("voice_model", voice_models.DEFAULT)
        self.popup.removeAllItems()
        self.popup.addItemsWithTitles_([AUTO] + [describe(v) for v in self.voices])
        for i, v in enumerate(self.voices):
            if voice_models.runtime_problem(v):
                self.popup.itemAtIndex_(i + 1).setEnabled_(False)   # it cannot be chosen until this version can run it
        index = next((i + 1 for i, v in enumerate(self.voices) if v.id == chosen and not voice_models.runtime_problem(v)), 0)
        self.popup.selectItemAtIndex_(index)
        self.refresh()

    @objc.python_method
    def current(self):
        index = self.popup.indexOfSelectedItem()
        return None if index <= 0 else self.voices[index - 1]

    @objc.python_method
    def refresh(self) -> None:
        v = self.current()
        if self.working:
            return
        if v is None:
            self.button.setHidden_(True)
            self.play.setHidden_(True)
            self.status.setStringValue_("Cornet speaks with this Mac's own voice.")
            return
        ready = voice_models.installed(v) and not voice_models.runtime_problem(v)
        self.button.setHidden_(ready or not v.files)
        self.button.setTitle_("Download")
        self.play.setHidden_(v.kind != "system" and not v.samples)
        warning = voice_models.memory_warning(v)
        problem = voice_models.runtime_problem(v)
        self.status.setStringValue_("\n".join(x for x in (v.note + (f"  {v.credit}" if v.credit else ""), warning, f"This voice {problem}." if problem else "") if x))

    def changed_(self, sender) -> None:
        v = self.current()
        if v is None:
            save_settings({**load_settings(), "voice_model": "auto"})
        elif voice_models.installed(v) and not voice_models.runtime_problem(v):
            save_settings({**load_settings(), "voice_model": v.id})
        self.refresh()

    def sample_(self, sender) -> None:
        v = self.current()
        if v is not None:
            threading.Thread(target=self.speak_sample, args=(v,), daemon=True, name="voice-sample").start()

    @objc.python_method
    def speak_sample(self, v) -> None:
        from cornet.voice import playback
        try:
            if v.kind == "system":
                from cornet.voice import system_voice as voice
                for lang in ("en", "es"):
                    samples, rate = voice.SystemVoice().create(SAMPLE_TEXT[lang], lang)
                    playback.play(samples, rate, None, lambda: False, lambda: None, lambda piece, fraction: None)
                return
            import wave
            import numpy as np
            for lang, _ in v.samples:
                path = voice_models.sample_path(v, lang)
                if path is None:
                    continue
                with wave.open(str(path)) as wav:
                    data = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
                    playback.play(data, wav.getframerate(), None, lambda: False, lambda: None, lambda piece, fraction: None)
        except Exception as problem:
            message = f"Could not play the sample: {problem}"
            AppHelper.callAfter(lambda: self.status.setStringValue_(message))

    def press_(self, sender) -> None:
        if self.working:
            self.cancel.set()
            return
        v = self.current()
        if v is None:
            return
        self.working = True
        self.cancel.clear()
        self.bar.setHidden_(False)
        self.bar.setDoubleValue_(0.0)
        self.button.setTitle_("Cancel")
        self.button.setHidden_(False)
        threading.Thread(target=self.run, args=(v,), daemon=True, name="voice-download").start()

    @objc.python_method
    def run(self, v) -> None:
        def progress(fraction: float, text: str) -> None:
            AppHelper.callAfter(lambda: (self.bar.setDoubleValue_(fraction), self.status.setStringValue_(text)))
        try:
            voice_models.download(v, progress, self.cancel.is_set)
            save_settings({**load_settings(), "voice_model": v.id})
            message = f"{v.name} is ready and in use."
        except speech_models.Cancelled:
            message = "Download cancelled. It continues from here next time."
        except Exception as problem:
            message = f"The download did not finish: {problem}"
        AppHelper.callAfter(lambda: self.finish(message))

    @objc.python_method
    def finish(self, message: str) -> None:
        self.working = False
        self.bar.setHidden_(True)
        self.reload()
        self.status.setStringValue_(message)
