"""Building and placing the card: its window and turns, the transcript to copy, its size and place on the display, the strip it shrinks to
while Cornet acts (card/compact.py), and the watcher that keeps it from hiding while the pointer is on it."""

import re
import time
from math import ceil

import objc
from AppKit import (NSAnimationContext, NSAttributedString, NSButton, NSColor, NSEvent, NSFont, NSFontAttributeName,
    NSForegroundColorAttributeName, NSImage, NSImageView, NSMakeRect, NSMutableAttributedString, NSParagraphStyleAttributeName,
    NSPointInRect, NSProgressIndicator, NSScreen, NSScrollView, NSTextField)
from Foundation import NSData, NSTimer
from Quartz import CAMediaTimingFunction

from cornet.app.card.core import AskOverlay
from cornet.app.card import compact
from cornet.app.card.style import (ACCENT, BOTTOM_PAD, BUBBLE_FILL, BUBBLE_MAX, BUBBLE_PAD_X, BUBBLE_PAD_Y, BUBBLE_WIDTH, CARD_MARGIN,
    FAINT, FIELD_FILL, FIELD_H, FIELD_RADIUS, font, GAP, HEADER_H, HEIGHT_CAP, HOVER_GRACE, light_hint, MUTED, plan_style,
    reduce_motion, reduce_transparency, SPIN_H, TEXT_COLOR, TEXT_W, TOP_PAD, TURN_GAP, turn_style)
from cornet.app.card.widgets import card_window, fill_view, FollowDelegate, icon_button, plain_field, settle_shadow, symbol, TurnsView

ROW_GAP = 6   # between stacked buttons
EASE = (0.2, 0.9, 0.25, 1.0)   # the card's resizes: quick out, long settle, close to the system's own springs


class AskOverlay(objc.Category(AskOverlay)):
    """Building and placing the card."""

    @objc.python_method
    def _ensure_bubble(self) -> None:
        if self.bubble is not None and self.bubble.contentView() is not None:
            return
        self.bubble = card_window(NSMakeRect(0, 0, BUBBLE_WIDTH, 100))
        self.glancing = False   # the card is the faded strip (card/compact.py)
        view = self.bubble.surface   # what is on the glass goes in its content view

        # header: the name, and round buttons with symbols, as on a notification
        self.title = NSTextField.labelWithString_("Cornet")
        self.title.setFont_(font(13, 0.3))   # semibold, like a notification's title
        self.title.setTextColor_(MUTED)
        self.close_button = icon_button("xmark", "Close", self, "closeCard:")

        # the conversation scrolls: a long answer must not run over the reply field
        self.transcript = TurnsView.alloc().initWithFrame_(NSMakeRect(0, 0, TEXT_W, 20))
        self.scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(16, 52, BUBBLE_WIDTH - 32, 20))
        self.scroll.setDrawsBackground_(False)
        self.scroll.setBorderType_(0)
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setAutohidesScrollers_(True)
        self.scroll.setDocumentView_(self.transcript)

        self.spin = NSProgressIndicator.alloc().initWithFrame_(NSMakeRect(16, 0, 16, 16))   # a small, faded spinner while it works
        self.spin.setStyle_(1)   # NSProgressIndicatorStyleSpinning
        self.spin.setIndeterminate_(True)
        self.spin.setControlSize_(1)   # small
        self.spin.setDisplayedWhenStopped_(False)
        self.spin.setAlphaValue_(0.6)

        # the reply field sits in a softly filled, rounded box, concentric with the card's corners
        self.field_h = FIELD_H
        self.field_box = fill_view(NSMakeRect(16, BOTTOM_PAD, BUBBLE_WIDTH - 32, FIELD_H), FIELD_FILL, None, FIELD_RADIUS)
        self.field = plain_field(NSMakeRect(10, 4, BUBBLE_WIDTH - 32 - 20, FIELD_H - 8), 13)
        self.field.setLineBreakMode_(0)   # a long reply wraps onto more lines, and the box grows to hold them
        self.field.cell().setWraps_(True)
        self.field.cell().setScrollable_(False)
        self.field.setUsesSingleLineMode_(False)
        self.field.setPlaceholderAttributedString_(light_hint("Reply to continue…"))
        self.field_delegate = FollowDelegate.alloc().init()  # delegates are weakly held; keep one
        self.field_delegate.owner = self
        self.new_button = icon_button("square.and.pencil", "New conversation", self, "newChat:")   # start a new conversation
        self.field.setDelegate_(self.field_delegate)
        self.field_box.addSubview_(self.field)
        self.attach_button = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, 24, 24))   # a selection to send with the next message
        self.attach_button.setBordered_(False)
        self.attach_button.setTarget_(self)
        self.attach_button.setAction_("attachSelection:")
        self.field_box.addSubview_(self.attach_button)
        self.paint_attach()

        self.glance_words = NSTextField.labelWithString_("")   # the strip: the newest words, and under them the newest action
        self.glance_words.setFont_(font(13, 0.23))
        self.glance_words.setTextColor_(TEXT_COLOR)
        self.glance_words.setLineBreakMode_(4)   # truncate the tail
        self.glance_action = NSTextField.labelWithString_("")
        self.glance_action.setFont_(font(12))
        self.glance_action.setTextColor_(MUTED)
        self.glance_action.setLineBreakMode_(4)
        for part in (self.title, self.close_button, self.new_button, self.scroll, self.spin, self.field_box, self.glance_words, self.glance_action):
            view.addSubview_(part)
            if part in (self.glance_words, self.glance_action):
                part.setHidden_(True)

    @objc.python_method
    def build_turns(self) -> float:
        """Lay the conversation out inside the transcript view and return its height. Each message of the user is a rounded
        bubble on the right; consecutive replies, plans and thoughts of Cornet are one block of plain text on the left."""
        for view in list(self.transcript.subviews()):
            view.removeFromSuperview()
        y, self.newest_top = 0.0, 0.0
        blocks, replies = [], []
        badges: dict[int, str] = {}   # block number of a bubble -> the emoji reaction on it
        waiting = 0
        self.page_names = []
        self.link_urls = []
        for turn in self.turns:
            if turn[0] == "link":
                if replies:
                    blocks.append(("text", replies)); replies = []
                label, _, address = turn[1].partition("\n")
                blocks.append(("link", (label, len(self.link_urls))))
                self.link_urls.append(address)
            elif turn[0] == "suggest":
                if replies:
                    blocks.append(("text", replies)); replies = []
                blocks.append(("suggest", turn[1].split("\n")))
            elif turn[0] == "page":
                if replies:
                    blocks.append(("text", replies)); replies = []
                title, _, name = turn[1].partition("\n")
                blocks.append(("page", (title, len(self.page_names))))
                self.page_names.append(name)
            elif turn[0] == "reaction":
                if blocks and blocks[-1][0] == "bubble":
                    badges[len(blocks) - 1] = turn[1]
            elif turn[0] == "preview":
                if replies:
                    blocks.append(("text", replies)); replies = []
                blocks.append(("preview", getattr(self, "preview_data", b"")))
            elif turn[0] == "files":
                if replies:
                    blocks.append(("text", replies)); replies = []
                blocks.append(("files", turn[1]))
            elif turn[0] in ("user", "queued"):
                if replies:
                    blocks.append(("text", replies)); replies = []
                if turn[0] == "queued":
                    blocks.append(("queued", (turn[1], waiting)))
                    waiting += 1
                else:
                    blocks.append(("bubble", turn[1]))
            else:
                replies.append(turn)
        if replies:
            blocks.append(("text", replies))
        for block, (kind, content) in enumerate(blocks):
            if kind == "preview":   # what Cornet's browser shows now, refreshed as it works
                image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(content, len(content))) if content else None
                if image is None:
                    continue
                size = image.size()
                height = min(230.0, TEXT_W * size.height / max(size.width, 1.0))
                view = NSImageView.alloc().initWithFrame_(NSMakeRect(0, y, TEXT_W, height))
                view.setImage_(image)
                self.preview_view = view   # live frames replace its image without laying the card out again
                view.setImageScaling_(3)   # proportionally, up or down
                view.setWantsLayer_(True)
                view.layer().setCornerRadius_(12)
                view.layer().setCornerCurve_("continuous")
                view.layer().setMasksToBounds_(True)
                view.addSubview_(fill_view(NSMakeRect(0, 0, TEXT_W, height), None, NSColor.separatorColor(), 12))   # a hairline edge, for a white page
                hit = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, TEXT_W, height))   # a click opens it larger, with the button to take over
                hit.setTransparent_(True)
                hit.setTarget_(self)
                hit.setAction_("expandPreview:")
                hit.setToolTip_("Click to see it larger, or to take over")
                view.addSubview_(hit)
                self.transcript.addSubview_(view)
                y += height + TURN_GAP
                continue
            if kind == "files":   # what Cornet made, with ways to open and save it (card/files.py)
                y += self.files_block(content, y) + TURN_GAP
                continue
            if kind == "suggest":   # answers to pick from: stacked full-width buttons, like an alert's
                for position, option in enumerate(content):
                    y += self.row_button(option, None, position, "pickSuggestion:", None, y) + ROW_GAP
                y += TURN_GAP - ROW_GAP
                continue
            if kind in ("page", "link"):
                title, position = content
                page = kind == "page"
                image = symbol("doc.richtext" if page else "arrow.up.forward.app", "Page" if page else "Link", 12)
                y += self.row_button(("Open page: " if page else "") + title, image, position, "openPage:" if page else "openLink:",
                                     "Open this page again" if page else "Open in your browser", y) + TURN_GAP
                continue
            if kind in ("bubble", "queued"):
                position = None
                if kind == "queued":
                    content, position = content
                label = NSTextField.wrappingLabelWithString_(content)
                label.setFont_(font(13))
                label.setTextColor_(TEXT_COLOR)
                label.setPreferredMaxLayoutWidth_(TEXT_W * BUBBLE_MAX - 2 * BUBBLE_PAD_X)
                size = label.sizeThatFits_((TEXT_W * BUBBLE_MAX - 2 * BUBBLE_PAD_X, 10000))
                width, height = ceil(size.width) + 2 * BUBBLE_PAD_X, ceil(size.height) + 2 * BUBBLE_PAD_Y
                waiting = position is not None   # waiting in line: faint with an outline, and a click takes it back to edit or cancel
                holder = fill_view(NSMakeRect(TEXT_W - width, y, width, height), None if waiting else BUBBLE_FILL,
                                   NSColor.separatorColor() if waiting else None, min(15.0, height / 2))
                if waiting:
                    label.setTextColor_(MUTED)
                label.setFrame_(NSMakeRect(BUBBLE_PAD_X, BUBBLE_PAD_Y, width - 2 * BUBBLE_PAD_X, height - 2 * BUBBLE_PAD_Y))
                holder.addSubview_(label)
                if position is not None:
                    hit = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, width, height))
                    hit.setTransparent_(True)
                    hit.setTag_(position)
                    hit.setTarget_(self)
                    hit.setAction_("editQueued:")
                    hit.setToolTip_("Waiting for Cornet to finish. Click to take it back and edit or cancel it.")
                    holder.addSubview_(hit)
                self.transcript.addSubview_(holder)
                if block in badges:   # an emoji reaction, hanging off the bubble's lower corner like a chat's (beside it, so it is not clipped)
                    pill = fill_view(NSMakeRect(TEXT_W - width - 10, y + height - 13, 28, 22), NSColor.controlBackgroundColor(),
                                     NSColor.separatorColor(), 11)
                    face = NSTextField.labelWithString_(badges[block])
                    face.setFont_(NSFont.systemFontOfSize_(13))
                    face.setFrame_(NSMakeRect(5, 2, 20, 18))
                    pill.addSubview_(face)
                    self.transcript.addSubview_(pill)
            else:
                attributed = self.transcript_text(content)
                height = max(20.0, ceil(attributed.boundingRectWithSize_options_((TEXT_W, 100000.0), 1).size.height))
                text = NSTextField.alloc().initWithFrame_(NSMakeRect(0, y, TEXT_W, height))
                text.setBordered_(False)
                text.setDrawsBackground_(False)
                text.setEditable_(False)
                text.setSelectable_(True)
                text.setLineBreakMode_(0)  # NSLineBreakByWordWrapping
                text.setUsesSingleLineMode_(False)
                text.setAttributedStringValue_(attributed)
                self.transcript.addSubview_(text)
                self.newest_top = y   # where the newest reply starts, for scrolling to it
            y += height + TURN_GAP
        return max(20.0, y - TURN_GAP)

    @objc.python_method
    def row_button(self, title: str, image, tag: int, action: str, tip, y: float) -> float:
        """A full-width row on the card that is a standard button (a capsule on macOS 26): adds it at `y` and returns its height, which is
        the control's own."""
        button = NSButton.buttonWithTitle_target_action_(title, self, action)
        button.setControlSize_(3)   # large
        button.cell().setLineBreakMode_(4)   # a long title is cut at its end, not wrapped
        if image is not None:
            button.setImage_(image)
            button.setImagePosition_(7)   # leading
        button.setTag_(tag)
        if tip:
            button.setToolTip_(tip)
        height = button.fittingSize().height
        button.setFrame_(NSMakeRect(0, y, TEXT_W, height))
        self.transcript.addSubview_(button)
        return height

    @objc.python_method
    def transcript_text(self, turns=None) -> NSAttributedString:
        # The user's request reads like a notification's subtitle (quiet); Cornet's answer is the body.
        out = NSMutableAttributedString.alloc().init()
        turns = self.turns if turns is None else turns
        last = len(turns) - 1
        for i, (role, text) in enumerate(turns):
            if role in ("reaction", "preview"):   # drawn as a badge and a picture, not as words
                continue
            user = role == "user"
            if not user:   # the card already spaces paragraphs; a blank line on top of that leaves a hole
                text = re.sub(r"\n{2,}", "\n", text)
            face = font(12 if user else 13)
            attrs = {NSFontAttributeName: face,
                     NSForegroundColorAttributeName: MUTED if user else TEXT_COLOR,
                     NSParagraphStyleAttributeName: turn_style(user)}
            if role == "thought":   # the newest words are the clearest; older ones fade away
                shown = NSMutableAttributedString.alloc().initWithString_attributes_(text, attrs)
                n = len(text)
                for start in range(0, n, 6):
                    alpha = 0.16 + 0.6 * (start + 6) / n
                    shown.addAttribute_value_range_(NSForegroundColorAttributeName,
                                                    TEXT_COLOR.colorWithAlphaComponent_(alpha), (start, min(6, n - start)))
                out.appendAttributedString_(shown)
            elif role == "did":   # the record of what Cornet did, kept after the answer: quiet, all rows equally clear
                rows = NSMutableAttributedString.alloc().initWithString_attributes_(
                    "\n".join("\u203a  " + row for row in text.split("\n")),
                    {**attrs, NSFontAttributeName: font(12), NSParagraphStyleAttributeName: plan_style(),
                     NSForegroundColorAttributeName: MUTED})
                out.appendAttributedString_(rows)
            elif role == "tool":   # while it works: the older rows are fainter, the newest is clear
                text = "\n".join(text.split("\n")[-4:])
                rows = NSMutableAttributedString.alloc().initWithString_attributes_(
                    "\n".join("\u203a  " + row for row in text.split("\n")),
                    {**attrs, NSFontAttributeName: font(12), NSParagraphStyleAttributeName: plan_style()})
                lines = text.split("\n")
                start = 0
                for index, row in enumerate(lines):
                    length = len(row) + 3
                    alpha = 0.25 + 0.4 * (index + 1) / len(lines)   # the newest as clear as the secondary label colour
                    rows.addAttribute_value_range_(NSForegroundColorAttributeName,
                                                   TEXT_COLOR.colorWithAlphaComponent_(alpha), (start, length))
                    start += length + 1
                out.appendAttributedString_(rows)
            elif role == "plan":   # the dot of a finished step is in the accent colour, an open one is quiet
                rows = NSMutableAttributedString.alloc().initWithString_attributes_(text, {**attrs, NSParagraphStyleAttributeName: plan_style()})
                start = 0
                for line in text.split("\n"):
                    rows.addAttribute_value_range_(NSForegroundColorAttributeName, ACCENT if line.startswith("●") else FAINT, (start, 1))
                    start += len(line) + 1
                out.appendAttributedString_(rows)
            else:
                shown = NSMutableAttributedString.alloc().initWithString_attributes_(text, attrs)
                if compact.ASKING in text:   # the keys that answer a question: quieter than the question itself
                    at = len(text[:text.index(compact.ASKING)].encode("utf-16-le")) // 2   # NSString counts UTF-16 units
                    shown.addAttribute_value_range_(NSForegroundColorAttributeName, MUTED, (at, shown.length() - at))
                out.appendAttributedString_(shown)
            if i < last:
                out.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(
                    "\n", {NSFontAttributeName: face}))
        return out

    @objc.python_method
    def card_area(self):
        # The usable part of the display in use (below the menu bar, clear of the Dock).
        screen = getattr(self, "card_screen", None) or NSScreen.mainScreen() or NSScreen.screens()[0]
        return screen.visibleFrame()

    @objc.python_method
    def height_cap(self) -> float:
        # Tall enough for a real answer on a big screen, never taller than the screen can hold.
        return max(HEIGHT_CAP, min(self.card_area().size.height - 2 * CARD_MARGIN, 820.0))

    @objc.python_method
    def card_frame(self, height: float):
        area = self.card_area()
        x = area.origin.x + area.size.width - BUBBLE_WIDTH - CARD_MARGIN
        top = area.origin.y + area.size.height - CARD_MARGIN
        return NSMakeRect(x, top - height, BUBBLE_WIDTH, height)   # pinned to the top-right; grows downward

    @objc.python_method
    def show_newest(self, transcript_h: float, visible_h: float) -> None:
        # A long answer is read from its first line: scroll to the start of the newest reply, or to the end while the
        # model is still working on what was just asked.
        furthest = max(0.0, transcript_h - visible_h)
        flipped = bool(self.transcript.isFlipped())   # flipped: y counts down from the top, so the top is 0
        newest_reply = bool(self.turns) and self.turns[-1][0] != "user" and furthest > 0.0
        if newest_reply:
            lead = float(self.newest_top)   # how far down the page the newest reply begins
            offset = min(furthest, lead) if flipped else min(furthest, max(0.0, furthest - lead))
        else:
            offset = furthest if flipped else 0.0    # the end of the conversation
        clip = self.scroll.contentView()
        clip.scrollToPoint_((0, offset))
        self.scroll.reflectScrolledClipView_(clip)

    @objc.python_method
    def set_glance(self, on: bool) -> None:
        """Turns the card into the faded strip that lets the mouse through (while Cornet acts), or back into the whole, solid card."""
        if on == self.glancing:
            return
        self.glancing = on
        for part in (self.title, self.close_button, self.new_button, self.scroll, self.spin, self.field_box):
            part.setHidden_(on)
        self.glance_words.setHidden_(not on)
        self.glance_action.setHidden_(not on)
        self.bubble.setIgnoresMouseEvents_(on)
        faded = compact.FADED_SOLID if reduce_transparency() else compact.FADED   # Reduce Transparency: the strip stays readable
        self.bubble.animator().setAlphaValue_(faded if on else 1.0)

    @objc.python_method
    def move_card(self, frame, animate: bool) -> None:
        """The card to its new size: eased when it is on screen, at once otherwise. Even "at once" goes through the animator, with no
        duration, so that it replaces a resize still on its way instead of being undone by it when that one ends."""
        NSAnimationContext.beginGrouping()
        context = NSAnimationContext.currentContext()
        duration = 0.3 if animate and self.bubble.isVisible() and not reduce_motion() else 0.0
        context.setDuration_(duration)
        context.setTimingFunction_(CAMediaTimingFunction.alloc().initWithControlPoints____(*EASE))
        self.bubble.animator().setFrame_display_(frame, True)
        NSAnimationContext.endGrouping()
        self.bubble.invalidateShadow()
        settle_shadow(self.bubble, duration + 0.05)

    def relayout(self, animate: bool = True) -> None:
        glance = compact.is_compact(self.working, self.turns, self.written)
        self.set_glance(glance)
        if glance:
            words, action = compact.summary(self.turns)
            self.glance_words.setStringValue_(words)
            self.glance_action.setStringValue_(action)
            self.move_card(self.card_frame(compact.HEIGHT), animate)
            self.glance_words.setFrame_(NSMakeRect(16, compact.HEIGHT - 12 - 18, BUBBLE_WIDTH - 32, 18))
            self.glance_action.setFrame_(NSMakeRect(16, 12, BUBBLE_WIDTH - 32, 18))
            return
        transcript_h = self.build_turns()
        # The reply box exists when there is something to reply to, and while Cornet works, so a message can wait in line.
        reply = (getattr(self, "can_reply", True) and not self.spins) or (self.working and self.spins)
        self.field.setPlaceholderAttributedString_(light_hint(
            "Type to queue a message…" if self.working else "Ask something…" if not self.turns else "Selection attached: now type your message…" if self.attached else "Reply to continue…"))
        field_block = self.field_h + 10 if reply else 0
        field_top = BOTTOM_PAD + field_block
        chrome = TOP_PAD + HEADER_H + GAP + (SPIN_H if self.spins else 0) + field_block + BOTTOM_PAD
        height = min(self.height_cap(), chrome + transcript_h)
        visible_h = height - chrome
        self.move_card(self.card_frame(height), animate)   # growing downward eases rather than jumps
        header_y = height - TOP_PAD - HEADER_H
        self.title.setFrame_(NSMakeRect(16, header_y + 2, 220, 18))
        size = self.close_button.frame().size   # the control's own size; both buttons are centred on the header line
        self.close_button.setFrameOrigin_((BUBBLE_WIDTH - 12 - size.width, header_y + (HEADER_H - size.height) / 2))
        self.new_button.setFrameOrigin_((BUBBLE_WIDTH - 12 - 2 * size.width - 6, header_y + (HEADER_H - size.height) / 2))
        self.field_box.setFrame_(NSMakeRect(16, BOTTOM_PAD, BUBBLE_WIDTH - 32, self.field_h))
        self.field.setFrame_(NSMakeRect(10, 4, BUBBLE_WIDTH - 32 - 20 - 30, self.field_h - 8))
        self.attach_button.setFrame_(NSMakeRect(BUBBLE_WIDTH - 32 - 30, (self.field_h - 24) / 2, 24, 24))
        self.field_box.setHidden_(not reply)
        spin_h = SPIN_H if self.spins else 0
        self.spin.setFrame_(NSMakeRect(16, field_top + 2, 16, 16))
        self.spin.setHidden_(not self.spins)
        self.scroll.setFrame_(NSMakeRect(16, field_top + spin_h, BUBBLE_WIDTH - 32, visible_h))
        self.transcript.setFrame_(NSMakeRect(0, 0, TEXT_W, transcript_h))
        self.show_newest(transcript_h, visible_h)

    @objc.python_method
    def start_watcher(self, timeout: float) -> None:
        # 0 keeps the answer until the next request; otherwise hide after `timeout`, but hovering
        # (or typing in) the bubble holds it, with a short grace period once the pointer leaves.
        self.stop_watcher()
        if timeout and timeout > 0:
            self.hide_at = time.monotonic() + timeout
            self.out_since = None
            self.watcher = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                0.25, self, "watchHover:", None, True)

    def watchHover_(self, timer) -> None:
        now = time.monotonic()
        sticky = self.bubble is not None and self.bubble.isVisible() and (
            self.bubble.isKeyWindow() or
            NSPointInRect(NSEvent.mouseLocation(), self.bubble.frame()))
        if sticky:
            self.hide_at = now + HOVER_GRACE  # hovered over: keep it up until it is released
            self.out_since = None
            return
        if self.out_since is None:
            self.out_since = now
        if now >= max(self.hide_at, self.out_since + HOVER_GRACE):
            self.dismiss()

    @objc.python_method
    def stop_watcher(self) -> None:
        if self.watcher is not None:
            self.watcher.invalidate()
            self.watcher = None
        self.out_since = None
