"""The conversation on the card: requests typed, spoken or attached, suggestions, pages, starting over or reopening an earlier
conversation, and messages that wait in line while Cornet works."""

import time
import uuid
from math import ceil

import objc
from AppKit import NSAnimationContext, NSApplication, NSAttributedString, NSFontAttributeName, NSImage, NSMakeRect, NSScreen
from Quartz import CAMediaTimingFunction

from cornet import conversations, tracing
from cornet.app.card.core import AskOverlay
from cornet.app.card.style import ACCENT, BUBBLE_WIDTH, FIELD_H, FIELD_MAX, font, MUTED, reduce_motion
from cornet.app.card.widgets import CONTINUE_WINDOW
from cornet.app.notch import screen_under_cursor


class AskOverlay(objc.Category(AskOverlay)):
    """The conversation: what the person sends and what waits to be sent."""

    @objc.python_method
    def note_voiced(self, text: str) -> None:
        """A request spoken at the Mac: it joins the same conversation record as a typed one (same continue-or-start rule), without
        showing the card, so Recent conversations lists voiced requests too."""
        continuing = bool(self.turns) and self.conversation_id is not None and time.time() - self.last_activity < CONTINUE_WINDOW
        if not continuing:
            self.conversation_id, self.turns = uuid.uuid4().hex, []
        self.turns.append(("user", text))
        self.last_activity = time.time()

    @objc.python_method
    def show_suggestions(self, options: list) -> None:
        """Cornet is stuck and has asked: a few answers to pick from, as rows under the question. The box stays open for another."""
        self.turns = [turn for turn in self.turns if turn[0] != "suggest"]
        options = [str(o).strip() for o in options if str(o).strip()][:4]
        if options:
            self.turns.append(("suggest", "\n".join(options)))
        self.last_activity = time.time()
        if self.bubble is not None:
            self.relayout(animate=False)

    def pickSuggestion_(self, sender) -> None:
        """A click on a suggested answer: it is sent as if typed."""
        position = int(sender.tag())
        options = next((t[1].split("\n") for t in reversed(self.turns) if t[0] == "suggest"), [])
        if not 0 <= position < len(options):
            return
        self.field.setStringValue_(options[position])
        self.followup_submitted()

    @objc.python_method
    def note_page(self, title: str, name: str) -> None:
        """A page Cornet showed: a row in the conversation (title and file name) that opens it again."""
        self.turns.append(("page", f"{title}\n{name}"))
        self.last_activity = time.time()
        if self.working and self.bubble is not None:
            self.relayout(animate=False)

    def openPage_(self, sender) -> None:
        """A click on a page row: the page opens again in the page window."""
        position = int(sender.tag())
        if not 0 <= position < len(self.page_names):
            return
        from cornet.app.pages import artifact
        from cornet.app.pages import artifact_window
        loaded = artifact.load(self.page_names[position])
        if loaded is not None:
            artifact_window.shared().show(*loaded)

    @objc.python_method
    def note_spoken(self, text: str) -> None:
        """What Cornet said out loud for a voiced request, kept in the record."""
        self.turns.append(("assistant", text))
        self.last_activity = time.time()

    @objc.python_method
    def paint_attach(self) -> None:
        """The select button: plain when nothing is attached, in the accent colour when a selection will go with the next message."""
        on = self.attached is not None
        symbol = NSImage.imageWithSystemSymbolName_accessibilityDescription_("viewfinder.circle.fill" if on else "viewfinder", "Attach a selection")
        self.attach_button.setImage_(symbol)
        self.attach_button.setContentTintColor_(ACCENT if on else MUTED)
        self.attach_button.setToolTip_("A selection is attached to your next message. Click to remove it." if on else
                                       "Select part of the screen to send with your next message")

    def attachSelection_(self, sender) -> None:
        """Pick part of the screen (the same dimmed picker as the first question): the next message sent from the card carries it."""
        if self.attached is not None:   # a second click takes it off again
            self.attached = None
            self.paint_attach()
            self.relayout(animate=False)
            return
        was_visible = self.bubble is not None and self.bubble.isVisible()
        if was_visible:
            self.bubble.setAlphaValue_(0.0)   # out of the way of the picture being picked from
        try:
            screens = list(NSScreen.screens())
            here = getattr(self, "card_screen", None)
            picked = self.choose_region(next((i + 1 for i, s in enumerate(screens) if here is not None and s == here), 1))
        finally:
            if was_visible:
                self.bubble.setAlphaValue_(1.0)
                self.bubble.orderFrontRegardless()
        if picked is not None:
            self.attached = picked
            tracing.event("attach", rect=[round(v) for v in picked[0]])
        self.paint_attach()
        self.relayout(animate=False)
        self.bubble.makeKeyAndOrderFront_(None)
        self.bubble.makeFirstResponder_(self.field)

    @objc.python_method
    def take_attachment(self):
        """The selection for the message being sent now, once: (rect, monitor) or None."""
        taken, self.attached = self.attached, None
        if self.bubble is not None:
            self.paint_attach()
        return taken

    @objc.python_method
    def new_session_card(self) -> None:
        """A fresh conversation, with the card open and the cursor in its box (the menu's New Session)."""
        self.conversation_id, self.turns, self.reset_agent, self.restore_turns = None, [], True, None
        self.attached, self.can_reply, self.spins, self.working, self.queued = None, True, False, False, []
        self.last_activity = time.time()
        self.card_screen = screen_under_cursor()
        self.fade_token = getattr(self, "fade_token", 0) + 1
        self._ensure_bubble()
        self.paint_attach()
        self.field.setStringValue_("")
        self.relayout(animate=False)
        self.bubble.setAlphaValue_(1.0)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.bubble.makeKeyAndOrderFront_(None)
        self.bubble.makeFirstResponder_(self.field)

    def newChat_(self, sender) -> None:
        """The + button: forget this conversation, so the next request starts from nothing."""
        self.conversation_id, self.turns, self.reset_agent, self.restore_turns = None, [], True, None
        self.dismiss()

    @objc.python_method
    def reopen_conversation(self, conversation_id: str) -> None:
        """Show an earlier conversation again, ready for a reply."""
        turns = conversations.load(conversation_id)
        if not turns:
            return
        self.conversation_id, self.turns, self.restore_turns, self.reset_agent = conversation_id, turns, list(turns), False
        self.can_reply, self.spins = True, False
        self.last_activity = time.time()
        self.card_screen = screen_under_cursor()
        self.fade_token = getattr(self, "fade_token", 0) + 1
        self._ensure_bubble()
        self.relayout(animate=False)
        self.bubble.setAlphaValue_(1.0)
        self.bubble.orderFrontRegardless()

    @objc.python_method
    def take_reset(self) -> bool:
        reset, self.reset_agent = self.reset_agent, False
        return reset

    @objc.python_method
    def take_restore(self):
        restore, self.restore_turns = self.restore_turns, None
        return restore

    @objc.python_method
    def begin_conversation(self, text: str, keep: bool = False) -> None:
        # A no-talk request: the card goes to the top-right of the display in use. keep adds to the transcript already there.
        self.turns = (self.turns + [("user", text)]) if keep else [("user", text)]
        self.last_activity = time.time()
        self.can_reply = False
        while not self.followups.empty():  # leftovers from a cancelled conversation
            self.followups.get_nowait()
        self.stop_watcher()
        self.spins = False
        self.queued = []
        self.typing = False
        self.card_screen = screen_under_cursor()
        self.fade_token = getattr(self, "fade_token", 0) + 1   # cancels a fade-out still on its way
        self._ensure_bubble()
        self.field.setStringValue_("")
        self.relayout(animate=False)
        final = self.bubble.frame()
        self.bubble.setAlphaValue_(0.0)
        self.bubble.setFrame_display_(NSMakeRect(final.origin.x + 36, final.origin.y, final.size.width, final.size.height), False)
        self.bubble.orderFrontRegardless()
        if reduce_motion():   # Reduce Motion: it fades in where it stays
            self.bubble.setFrame_display_(final, False)
        NSAnimationContext.beginGrouping()   # slide in from the right edge, like a notification
        NSAnimationContext.currentContext().setDuration_(0.35)
        NSAnimationContext.currentContext().setTimingFunction_(CAMediaTimingFunction.alloc().initWithControlPoints____(0.2, 0.9, 0.25, 1.0))
        self.bubble.animator().setAlphaValue_(1.0)
        self.bubble.animator().setFrame_display_(final, True)
        NSAnimationContext.endGrouping()

    @objc.python_method
    def field_changed(self) -> None:
        """The box grows (to a limit) as a long reply is typed, so what is typed is never hidden."""
        text = str(self.field.stringValue()) or " "
        attributed = NSAttributedString.alloc().initWithString_attributes_(text, {NSFontAttributeName: font(13)})
        needed = ceil(attributed.boundingRectWithSize_options_((BUBBLE_WIDTH - 32 - 20 - 10, 100000.0), 1).size.height) + 12
        height = float(min(FIELD_MAX, max(FIELD_H, needed)))
        if height != self.field_h:
            self.field_h = height
            self.relayout(animate=False)

    @objc.python_method
    def followup_submitted(self) -> None:
        text = str(self.field.stringValue()).strip()
        if not text:
            return
        self.field.setStringValue_("")
        self.field_h = FIELD_H
        self.turns = [turn for turn in self.turns if turn[0] != "suggest"]   # answered by hand: the suggestions are done
        if self.working:   # Cornet is busy: the message waits, faint, and the running agent is handed it: it reads it at its next step and changes course
            self.queued.append(text)
            self.turns.append(("queued", text))
            self.relayout()
            if self.steer_text is not None:
                self.steer_text(text)
            return
        self.stop_watcher()
        self.last_activity = time.time()
        self.turns.append(("user", text))
        self.spins = True
        self.relayout()
        self.followups.put(text)
        if self.notify is not None:
            self.notify()

    @objc.python_method
    def release_queue(self, interrupted: bool = False) -> None:
        """The request is over. The next waiting message goes out now; but when the user stopped the work, they get their words
        back in the box instead, so nothing runs that they did not just ask for."""
        if not self.queued:
            return
        if interrupted:
            waiting, self.queued = self.queued, []
            self.turns = [turn for turn in self.turns if turn[0] != "queued"]
            self.field.setStringValue_("\n".join(waiting + ([str(self.field.stringValue())] if str(self.field.stringValue()).strip() else [])))
            self.field_changed()
            self.relayout()
            return
        text = self.queued.pop(0)
        index = next((i for i, turn in enumerate(self.turns) if turn[0] == "queued"), None)
        if index is None:
            self.turns.append(("user", text))
        else:
            self.turns[index] = ("user", text)
        self.working = True
        self.spins = True
        self.start_dots()
        self.relayout()
        self.followups.put(text)
        if self.notify is not None:
            self.notify()

    def editQueued_(self, sender) -> None:
        """A click on a waiting message takes it back out of the line and into the box, to change or throw away."""
        position = int(sender.tag())
        if not 0 <= position < len(self.queued):
            return
        text = self.queued.pop(position)
        seen = -1
        for i, turn in enumerate(self.turns):
            if turn[0] == "queued":
                seen += 1
                if seen == position:
                    del self.turns[i]
                    break
        current = str(self.field.stringValue())
        self.field.setStringValue_(text + ("\n" + current if current.strip() else ""))
        self.field_changed()
        self.relayout()
        self.bubble.makeFirstResponder_(self.field)

    @objc.python_method
    def steer_taken(self, text: str) -> None:
        """The running agent read this waiting message and is acting on it: it becomes the person's message in the conversation."""
        if text not in self.queued:
            return
        self.queued.remove(text)
        index = next((i for i, turn in enumerate(self.turns) if turn == ("queued", text)), None)
        if index is not None:
            self.turns[index] = ("user", text)
        self.relayout()

    @objc.python_method
    def take_followup(self) -> str | None:
        # Called by the voice loop after the notified event: the queued follow-up text, if any.
        if self.followups.empty():
            return None
        return self.followups.get_nowait()
