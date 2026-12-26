"""Cards for what a coding harness tells the user (harness.py): a notice to dismiss, or a request to Approve / Deny.

The same pane of glass as the answer card. They stack up from the bottom-right of the display under the cursor, so
they never cover the answer card at the top-right, and they never take keyboard focus. Main thread only.
"""

import time

from AppKit import (
    NSButton,
    NSMakeRect,
    NSScreen,
    NSTextField,
)
from Foundation import NSObject

from cornet.app.card.style import ACCENT, BUBBLE_WIDTH, CARD_MARGIN, font, TEXT_COLOR
from cornet.app.card.widgets import card_window, icon_button, settle_shadow
from cornet.app.notch import screen_under_cursor

PAD = 16
GAP = 10
BODY_W = BUBBLE_WIDTH - 2 * PAD
BODY_MAX = 130        # tallest a notice is before it is cut
ASK_BODY_MAX = 280    # a request to approve is shown whole: harness.MAX_ASK characters always fit here
CLICK_DELAY = 0.6     # seconds an Approve / Deny card ignores clicks, so a click aimed at something else cannot land on it
HEADER_H = 30
BUTTONS_H = 40
BUTTON_W = 96


class Buttons(NSObject):
    # The target of the cards' buttons (a plain class cannot be one); it forwards to NoticeCards.
    def answer_(self, sender) -> None:
        self.owner.pressed(str(sender.identifier()), bool(sender.tag()))

    def dismiss_(self, sender) -> None:
        self.owner.pressed(str(sender.identifier()), None)


class NoticeCards:
    def __init__(self) -> None:
        self.cards = {}                  # id -> window, oldest first
        self.shown = {}                  # id -> (when shown, is it an Approve / Deny card)
        self.handlers = []               # each takes (card id, True/False; None for a dismissal) and returns True if the card was its own
        self.buttons = Buttons.alloc().init()
        self.buttons.owner = self

    def show(self, card_id: str, title: str, text: str, ask: bool) -> None:
        body = NSTextField.wrappingLabelWithString_(text)
        body.setFont_(font(13))
        body.setTextColor_(TEXT_COLOR)
        body.setPreferredMaxLayoutWidth_(BODY_W)
        size = body.sizeThatFits_((BODY_W, 10000))
        body_h = min(size.height, ASK_BODY_MAX if ask else BODY_MAX)
        height = PAD + HEADER_H + body_h + (BUTTONS_H if ask else 0) + PAD

        window = card_window(NSMakeRect(0, 0, BUBBLE_WIDTH, height))
        view = window.surface   # on the glass
        name = NSTextField.labelWithString_(title)
        name.setFont_(font(13, 0.3))   # semibold, a notification's title
        name.setTextColor_(TEXT_COLOR)
        name.setFrame_(NSMakeRect(PAD, height - PAD - 20, BODY_W - 28, 18))
        body.setFrame_(NSMakeRect(PAD, PAD + (BUTTONS_H if ask else 0), BODY_W, body_h))
        for part in (name, body):
            view.addSubview_(part)

        if ask:   # two standard buttons, Approve the prominent one, side by side at the bottom right like a notification's actions
            for index, (label, yes) in enumerate((("Deny", False), ("Approve", True))):
                x = BUBBLE_WIDTH - PAD - BUTTON_W * (2 - index) - 8 * (1 - index)
                button = NSButton.buttonWithTitle_target_action_(label, self.buttons, "answer:")
                button.setControlSize_(3)   # large: a capsule on macOS 26
                if yes:
                    button.setBezelColor_(ACCENT)
                    if hasattr(button, "setTintProminence_"):
                        button.setTintProminence_(2)   # NSTintProminencePrimary (macOS 26): filled with the accent, never via Return
                button.setTag_(1 if yes else 0)
                button.setIdentifier_(card_id)
                button.setFrame_(NSMakeRect(x, PAD, BUTTON_W, button.fittingSize().height))
                view.addSubview_(button)
        else:
            close = icon_button("xmark", "Dismiss", self.buttons, "dismiss:")
            close.setFrameOrigin_((BUBBLE_WIDTH - 12 - close.frame().size.width, height - 12 - close.frame().size.height))
            close.setIdentifier_(card_id)
            view.addSubview_(close)

        self.cards[card_id] = window
        self.shown[card_id] = (time.monotonic(), ask)
        window.setAlphaValue_(0.0)
        window.orderFrontRegardless()
        window.animator().setAlphaValue_(1.0)
        settle_shadow(window)
        self.layout()

    def layout(self) -> None:
        screen = screen_under_cursor() or NSScreen.mainScreen()
        area = screen.visibleFrame()
        y = area.origin.y + CARD_MARGIN
        for window in self.cards.values():
            height = window.frame().size.height
            window.setFrame_display_(NSMakeRect(area.origin.x + area.size.width - BUBBLE_WIDTH - CARD_MARGIN, y, BUBBLE_WIDTH, height), True)
            y += height + GAP

    def close(self, card_id: str) -> None:
        window = self.cards.pop(card_id, None)
        if window is not None:
            window.orderOut_(None)
            self.layout()

    def pressed(self, card_id: str, yes) -> None:
        shown_at, ask = self.shown.get(card_id, (0.0, False))
        if ask and time.monotonic() - shown_at < CLICK_DELAY:
            return   # too soon after it appeared to be a deliberate click
        self.close(card_id)
        self.shown.pop(card_id, None)
        for handler in self.handlers:
            if handler(card_id, yes):
                break
