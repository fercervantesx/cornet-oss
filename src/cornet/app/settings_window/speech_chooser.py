"""The control that picks how Cornet hears you: a menu of the speech models (speech_models.py), a button that downloads the one chosen,
and a progress bar. Used by the first-run guide and by Settings > Speech, so both look and behave the same.

Choosing an installed model uses it at once; choosing one that is not installed shows its size and a Download button, and it is used
when the download finishes. The setting is "speech_model": "auto" (the default: Whisper small) or a model id.
"""

from __future__ import annotations

import threading

import objc
from AppKit import NSButton, NSMakeRect, NSObject, NSPopUpButton, NSProgressIndicator
from PyObjCTools import AppHelper

from cornet.voice import speech_models
from cornet.settings import load_settings, save_settings

STATUS_H = 44            # three lines of 11-point status text
HEIGHT = STATUS_H + 6 + 26 + 8 + 26   # status, the bar and button row, the menu


def describe(model: speech_models.Model) -> str:
    return f"{model.name}{', installed' if speech_models.installed(model) else f', {model.mb} MB download'}"


class SpeechChooser(NSObject):
    @objc.python_method
    def build(self, parent, x: float, y: float, width: float, label, caption):
        """Add the controls to `parent` inside the box from (x, y) (its lower-left corner) up to HEIGHT; returns the height used.
        From the top: the menu, then the progress bar with the Download button at its right, then three lines of status."""
        self.models = speech_models.MODELS
        self.popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(x, y + HEIGHT - 26, width, 26), False)
        self.popup.setTarget_(self)
        self.popup.setAction_("changed:")
        parent.addSubview_(self.popup)
        self.button = NSButton.alloc().initWithFrame_(NSMakeRect(x + width - 124, y + STATUS_H + 6, 130, 26))   # the bezel lines up with the menu's edge
        self.button.setTarget_(self)
        self.button.setAction_("press:")
        parent.addSubview_(self.button)
        self.bar = NSProgressIndicator.alloc().initWithFrame_(NSMakeRect(x, y + STATUS_H + 12, width - 140, 14))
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
        """Fill the menu from what is installed now, and select what is in use."""
        chosen = load_settings().get("speech_model", "auto")
        chosen = speech_models.DEFAULT if chosen == "auto" else chosen   # what is really in use
        self.popup.removeAllItems()
        self.popup.addItemsWithTitles_([describe(m) for m in self.models])
        index = next((i for i, m in enumerate(self.models) if m.id == chosen), 0)
        self.popup.selectItemAtIndex_(index)
        self.refresh()

    @objc.python_method
    def current(self) -> speech_models.Model:
        return self.models[max(0, self.popup.indexOfSelectedItem())]

    @objc.python_method
    def refresh(self) -> None:
        model = self.current()
        if self.working:
            return
        ready = speech_models.installed(model)
        self.button.setHidden_(ready)
        self.button.setTitle_("Download")
        self.status.setStringValue_(model.note + (f"  {model.credit}" if model.credit else ""))

    def changed_(self, sender) -> None:
        model = self.current()
        if speech_models.installed(model):
            save_settings({**load_settings(), "speech_model": model.id})   # an installed model is used at once
        self.refresh()

    def press_(self, sender) -> None:
        if self.working:
            self.cancel.set()
            return
        model = self.current()
        self.working, self.target = True, model
        self.cancel.clear()
        self.bar.setHidden_(False)
        self.bar.setDoubleValue_(0.0)
        self.button.setTitle_("Cancel")
        self.button.setHidden_(False)
        threading.Thread(target=self.run, args=(model,), daemon=True, name="speech-download").start()

    @objc.python_method
    def run(self, model: speech_models.Model) -> None:
        def progress(fraction: float, text: str) -> None:
            AppHelper.callAfter(lambda: (self.bar.setDoubleValue_(fraction), self.status.setStringValue_(text)))
        try:
            speech_models.download(model, progress, self.cancel.is_set)
            save_settings({**load_settings(), "speech_model": model.id})
            message = f"{model.name} is ready and in use."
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
