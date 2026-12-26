"""The browser preview on the card, expanded: click the small picture to see Cornet's browser larger (it keeps moving while Cornet works), with a
button to take over: the page opens in the person's own browser and Cornet stops, so they can carry on by hand."""

import objc
from AppKit import (NSButton, NSFloatingWindowLevel, NSImage, NSImageView, NSMakeRect, NSPanel, NSWindowStyleMaskClosable, NSWindowStyleMaskResizable,
                    NSWindowStyleMaskTitled, NSWindowStyleMaskUtilityWindow)
from Foundation import NSData

from cornet.app.card.core import AskOverlay

BAR = 44   # the strip under the picture that holds the button


class AskOverlay(objc.Category(AskOverlay)):
    """Expanding the preview and taking over from it."""

    @objc.python_method
    def _preview_image(self, jpeg: bytes):
        return NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(jpeg, len(jpeg))) if jpeg else None

    def expandPreview_(self, sender) -> None:
        panel = getattr(self, "expanded", None)
        if panel is not None and panel.isVisible():
            panel.makeKeyAndOrderFront_(None)
            return
        image = self._preview_image(getattr(self, "preview_data", b""))
        if image is None:
            return
        width, height = 960.0, 600.0 + BAR
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, width, height), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable | NSWindowStyleMaskUtilityWindow, 2, False)
        panel.setTitle_("Cornet's browser")
        panel.setLevel_(NSFloatingWindowLevel)
        panel.setReleasedWhenClosed_(False)
        view = NSImageView.alloc().initWithFrame_(NSMakeRect(0, BAR, width, height - BAR))
        view.setImageScaling_(3)   # proportionally, up or down
        view.setAutoresizingMask_(2 | 16)   # grows with the window
        view.setImage_(image)
        button = NSButton.alloc().initWithFrame_(NSMakeRect(width - 214, 8, 204, 28))
        button.setTitle_("Open in my browser and take over")
        button.setBezelStyle_(1)
        button.setTarget_(self)
        button.setAction_("takeOver:")
        button.setAutoresizingMask_(1)   # stays at the right edge
        button.setToolTip_("Opens this page in your own browser and stops Cornet, so you can carry on by hand")
        panel.contentView().addSubview_(view)
        panel.contentView().addSubview_(button)
        panel.center()
        panel.makeKeyAndOrderFront_(None)
        self.expanded, self.expanded_view = panel, view

    def takeOver_(self, sender) -> None:
        if getattr(self, "take_over", None) is not None:
            self.take_over()   # the voice loop opens the page and stops the work (loop/actions.py); it answers from its own thread
        panel = getattr(self, "expanded", None)
        if panel is not None:
            panel.orderOut_(None)

    @objc.python_method
    def refresh_expanded(self, jpeg: bytes) -> None:
        """A new frame for the expanded view, when it is open."""
        panel, view = getattr(self, "expanded", None), getattr(self, "expanded_view", None)
        if panel is not None and view is not None and panel.isVisible():
            image = self._preview_image(jpeg)
            if image is not None:
                view.setImage_(image)
