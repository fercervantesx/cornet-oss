"""Files Cornet made, on the card: a thumbnail each, with ways to open it, save a copy and find it in Finder (Cornet's work folder is not a place to look for it)."""

import shutil
from pathlib import Path

import objc
from AppKit import NSButton, NSImage, NSImageView, NSMakeRect, NSSavePanel, NSTextField, NSWorkspace
from Foundation import NSURL

from cornet.app.card.core import AskOverlay
from cornet.app.card.style import BUBBLE_FILL, font, MUTED, TEXT_COLOR, TEXT_W
from cornet.app.card.widgets import fill_view

ROW_H = 64
THUMB = 56


class AskOverlay(objc.Category(AskOverlay)):
    """The files rows of the card."""

    @objc.python_method
    def show_files(self, paths: list, note: str) -> None:
        """Files for the person, in the conversation, replacing the earlier set of this request."""
        self.file_paths = [str(p) for p in paths]
        self.turns = [t for t in self.turns if t[0] != "files"]
        self.turns.append(("files", note))
        self._ensure_bubble()
        self.keep_visible("files")
        self.relayout()

    @objc.python_method
    def files_block(self, note: str, y: float) -> float:
        """Adds the rows at `y` in the transcript and returns their height."""
        height = 0.0
        if note:
            label = NSTextField.labelWithString_(note)
            label.setFont_(font(12))
            label.setTextColor_(MUTED)
            label.setFrame_(NSMakeRect(0, y, TEXT_W, 18))
            self.transcript.addSubview_(label)
            height += 22
        for index, path in enumerate(self.file_paths):
            top = y + height
            row = fill_view(NSMakeRect(0, top, TEXT_W, ROW_H), BUBBLE_FILL, None, 14)   # concentric with the thumbnail inside it
            thumb = NSImageView.alloc().initWithFrame_(NSMakeRect(4, 4, THUMB, THUMB))
            thumb.setWantsLayer_(True)
            thumb.layer().setCornerRadius_(10)
            thumb.layer().setCornerCurve_("continuous")
            thumb.layer().setMasksToBounds_(True)
            image = NSImage.alloc().initWithContentsOfFile_(path)
            if image is not None:
                thumb.setImage_(image)
            thumb.setImageScaling_(3)
            row.addSubview_(thumb)
            name = NSTextField.labelWithString_(Path(path).name)
            name.setFont_(font(13, 0.23))
            name.setTextColor_(TEXT_COLOR)
            name.setLineBreakMode_(4)
            name.setFrame_(NSMakeRect(THUMB + 12, 36, TEXT_W - THUMB - 20, 18))
            row.addSubview_(name)
            x = THUMB + 12
            for title, action in (("Open", "openFile:"), ("Save…", "saveFile:"), ("Show in Finder", "revealFile:")):   # small standard buttons
                button = NSButton.buttonWithTitle_target_action_(title, self, action)
                button.setControlSize_(1)   # small
                button.setTag_(index)
                size = button.fittingSize()
                button.setFrame_(NSMakeRect(x, 8, size.width, size.height))
                x += size.width + 6
                row.addSubview_(button)
            self.transcript.addSubview_(row)
            height += ROW_H + 8
        return height

    @objc.python_method
    def _file_at(self, sender):
        index = int(sender.tag())
        return Path(self.file_paths[index]) if 0 <= index < len(self.file_paths) else None

    def openFile_(self, sender) -> None:
        path = self._file_at(sender)
        if path is not None and path.is_file():
            NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(path)))

    def revealFile_(self, sender) -> None:
        path = self._file_at(sender)
        if path is not None and path.is_file():
            NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(path))])

    def saveFile_(self, sender) -> None:
        path = self._file_at(sender)
        if path is None or not path.is_file():
            return
        panel = NSSavePanel.savePanel()
        panel.setNameFieldStringValue_(path.name)
        panel.setDirectoryURL_(NSURL.fileURLWithPath_(str(Path.home() / "Downloads")))
        if panel.runModal() == 1:
            shutil.copyfile(path, str(panel.URL().path()))   # a copy: the one in the work folder goes with the week
