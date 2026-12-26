"""The no-talk flow for Cornet: drag a region on screen, type the request, read the answer as text.

Everything here runs on the AppKit main thread (the voice loop calls in through run_on_main).
The selection and first input are modal panels, so while they are up the rest of the app waits,
exactly like the spoken flow waits for the microphone. The conversation bubble after that is
persistent: follow-up messages arrive through the field at its bottom, submitted turns look like
user messages in the transcript, and the bubble shows a spinner while the agent works.

The bubble hides itself after the answer timeout from Settings, but staying on the pointer or
being used (key window while typing) holds it up; once left, a short grace period applies.

This module holds the class, its state and the typed flow's start (pick a region, type the request). The rest of the card is
added to the class by conversation.py, progress.py and layout.py (Objective-C categories); ask_overlay.py loads them all, so
import AskOverlay from there. Its windows and views are in widgets.py, its measures and colours in style.py.
"""

import queue
import time
import uuid
from typing import ClassVar

from AppKit import NSApplication, NSColor, NSFloatingWindowLevel, NSMakeRect, NSScreen, NSTextField, NSView
from Foundation import NSObject

from cornet.app.card.style import font, INTRO, light_hint
from cornet.app.card.widgets import (CONTINUE_WINDOW, FirstDelegate, floating_panel, glass_pane, kind_window, ModalPanel, plain_field,
    run_modal, SelectionView, settle_shadow, TYPING_IDLE)


class AskOverlay(NSObject):
    # bubble parts are built lazily; this object lives on the main thread.
    bubble = None          # conversation window (transcript + spinner + follow-up field)
    transcript = None
    spin = None            # the animated "thinking" label
    dots_timer = None
    dot = 0
    spins = False
    working = False        # a request is running: what is typed now is shown faint, given to the running agent at its next step, and sent as a request only if the agent has not taken it
    written = False        # the request was typed on the card, so its answer is written there, not heard: the card stays whole, not the faded strip
    steer_text = None      # set by the voice loop: hands a message typed while Cornet works to the running agent (agent/steering.py)
    page_names: ClassVar[list] = []   # file names of the page rows on the card, by position
    queued: ClassVar[list] = []   # messages typed while Cornet was busy, oldest first
    can_reply = True       # the reply box shows only when there is an answer to reply to
    conversation_id = None   # the conversation on the card (saved under this name)
    last_activity = 0.0
    reset_agent = False    # the next request must start the model from nothing
    restore_turns = None   # an earlier conversation the model must be given back before the next request
    field = None
    turns: ClassVar[list] = []  # list of (role, text) with role "user" or "assistant"; replaced per flow
    attached = None   # (rect, monitor) the person selected from the card: goes with the next request they send
    draft = ""   # words typed in the request bar when it closed for being idle: put back the next time it opens
    typed_without_screenshot = False   # the last request was sent with Shift+Enter: no screenshot goes with it
    followups = queue.Queue()  # typed follow-up requests waiting for the voice loop
    notify = None          # set by the voice loop: raises a "followup" event
    typing = False         # the follow-up field holds focus (plain bool: read from other threads)
    watcher = None         # repeating timer that hides the answer (hover aware)
    hide_at = 0.0
    out_since = None
    last_pos = (400.0, 200.0)   # where the typed first request sat
    last_top = None             # top edge (cocoa y) the bubble frame anchors to

    # --- first question: the two modal dialogs -------------------------------

    def choose_region(self, monitor_index: int) -> tuple | None:
        # A dimmed overlay over the chosen display; the drag paints the selection rectangle.
        screens = NSScreen.screens()
        if not screens:
            return None
        screen = screens[max(0, min(monitor_index, len(screens)) - 1)]
        box, view, window = self._selection_dialog(screen)
        while True:
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            window.makeKeyAndOrderFront_(None)   # key from the start: the drag and Esc work without a first click
            window.makeFirstResponder_(view)
            code = run_modal(window)
            window.orderOut_(None)
            if code == 1:
                rect = box["rect"]
                if rect.size.width >= 6 and rect.size.height >= 6:
                    top = screen.frame().origin.y + screen.frame().size.height
                    return (rect.origin.x, top - rect.origin.y - rect.size.height,
                            rect.size.width, rect.size.height), monitor_index
                continue  # a stray tiny drag: choose again
            if code == 2:  # Enter: the whole screen, as a rectangle the capture can crop
                size = screen.frame().size
                return (0.0, 0.0, size.width, size.height), monitor_index
            return None  # Esc cancels

    def typed_request(self, rect: tuple, monitor_index: int) -> str | None:
        # A small input bar under the selection, a capsule of glass like Spotlight's; Enter submits, Esc cancels.
        screens = NSScreen.screens()
        if rect is None or not screens:
            screen = screens[0]
            under = screen.frame().origin.y + screen.frame().size.height - 60  # near the display top
        else:
            screen = screens[max(0, min(monitor_index, len(screens)) - 1)]
            over = screen.frame().origin.y + screen.frame().size.height
            under = over - rect[1] - rect[3] + 12  # cocoa y of a point just below the selection
        width = min(560.0, screen.frame().size.width - 240.0)
        x = max(screen.frame().origin.x + 12,
                min(screen.frame().origin.x + screen.frame().size.width - width - 12,
                    screen.frame().origin.x + rect[0] if rect else screen.frame().midX - width / 2))   # rect[0] is inside the display
        frame = NSMakeRect(x, under, width, self.first_height())
        panel = floating_panel(frame)
        panel.setHasShadow_(True)
        pane, view = glass_pane(NSMakeRect(0, 0, width, self.first_height()), self.first_height() / 2)
        holder = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, width, self.first_height()))   # clipped to the capsule: in a modal session the
        holder.setWantsLayer_(True)                                                                # glass otherwise tints its window's square corners
        holder.layer().setCornerRadius_(self.first_height() / 2)
        holder.layer().setCornerCurve_("continuous")
        holder.layer().setMasksToBounds_(True)
        holder.addSubview_(pane)
        panel.setContentView_(holder)
        field = plain_field(NSMakeRect(20, (self.first_height() - 22) / 2, width - 40, 22), 15)   # one line, centred in the capsule
        field.cell().setScrollable_(True)
        self.first_delegate = FirstDelegate.alloc().init()  # delegates are weakly held; keep one
        field.setDelegate_(self.first_delegate)
        field.setPlaceholderAttributedString_(light_hint("Ask anything. Enter sends with a screenshot, Shift+Enter without.", 15))
        if self.draft:   # what was being typed when the bar closed on its own
            field.setStringValue_(self.draft)
        view.addSubview_(field)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        panel.makeKeyAndOrderFront_(None)
        settle_shadow(panel)   # the shadow follows the capsule, not the window's square frame
        panel.makeFirstResponder_(field)
        outcome: dict = {}
        code = run_modal(panel, TYPING_IDLE, outcome)
        panel.orderOut_(None)
        self.last_pos = (frame.origin.x, frame.origin.y)
        self.last_top = frame.origin.y + frame.size.height + 10  # where the bubble top edge starts
        typed = str(field.stringValue()).strip()
        self.draft = typed if outcome.get("idle") and typed else ""   # closed for being idle: keep the words for next time; sent or cancelled: gone
        self.typed_without_screenshot = code == 3
        return typed if code in (1, 3) else None

    def first_height(self) -> float:
        return 48.0

    def _selection_dialog(self, screen: NSScreen) -> tuple:
        if not hasattr(self, "pick") or self.pick is None:
            self.pick = {"view": None, "window": None}
        # The dimmer must cover the display the cursor is on now, not the one used last time.
        if self.pick.get("view") is not None:
            self.pick["view"].current = None   # the last selection must not show before the next drag
            self.pick["view"].repaint()
        if self.pick.get("window") is not None:
            self.pick["window"].setFrame_display_(screen.frame(), True)
            self.pick["view"].setFrame_(NSMakeRect(0, 0, screen.frame().size.width, screen.frame().size.height))
        if self.pick.get("window") is None:
            window = kind_window(ModalPanel, screen.frame(), dark=0)  # the view itself paints the dim
            window.setFrame_display_(screen.frame(), True)
            layer = window.contentView().layer()
            layer.setBackgroundColor_(NSColor.clearColor().CGColor())
            layer.setCornerRadius_(0)  # a full-screen dimmer has no visible corners
            self.pick["window"] = window
            window.setLevel_(NSFloatingWindowLevel)
            window.setCollectionBehavior_(1 | 256)
            window.setHasShadow_(False)
            view = SelectionView.alloc().initWithFrame_(NSMakeRect(0, 0, screen.frame().size.width, screen.frame().size.height))
            view.box = self.pick
            view.hint = NSTextField.labelWithString_(INTRO)
            view.hint.setTextColor_(NSColor.whiteColor())
            view.hint.setFont_(font(13))
            view.hint.setAlignment_(2)  # centered
            view.addSubview_(view.hint)
            view.current = None
            self.pick["view"] = view
            window.setContentView_(view)
        return self.pick["view"].box, self.pick["view"], self.pick["window"]

    # --- the conversation bubble ---------------------------------------------

    def open_request(self, text: str) -> None:
        """A request typed at the Mac: it carries on the last conversation when that was recent, else it starts a new one."""
        continuing = bool(self.turns) and self.conversation_id is not None and time.time() - self.last_activity < CONTINUE_WINDOW
        if not continuing:
            self.conversation_id, self.turns, self.reset_agent = uuid.uuid4().hex, [], True
        self.turns = [turn for turn in self.turns if turn[0] != "thought"]   # what was heard while the key was held is now the request
        self.begin_conversation(text, keep=True)

    # --- hover-aware hiding ---------------------------------------------------

