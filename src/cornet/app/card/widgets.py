"""The windows and views the card is made of: the card and panel windows, the region picker's view, the text field delegates (Return,
Esc, typing), the turns view, and modal panels that cannot trap the app."""

import AppKit
from AppKit import (NSApplication, NSBackingStoreBuffered, NSBezierPath, NSButton, NSColor, NSEvent, NSFloatingWindowLevel,
    NSImage, NSImageSymbolConfiguration, NSMakeRect, NSPanel, NSTextField, NSView, NSVisualEffectView, NSWindow,
    NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel)
from Foundation import NSDate, NSObject, NSRunLoop, NSRunLoopCommonModes, NSTimer

from cornet.app import selfhide
from cornet.app.card.style import BUBBLE_WIDTH, CARD_RADIUS, DIM_ALPHA, EDGE, font, round_off, TEXT_COLOR

GLASS = getattr(AppKit, "NSGlassEffectView", None)   # Liquid Glass, macOS 26 and later; before it, the blurred material of the time


class ModalPanel(NSPanel):
    # Borderless panels refuse the key window by default; the selection dialog needs typed keys.
    def canBecomeKeyWindow(self) -> bool:
        return True


class KeyBubble(NSWindow):
    # Same rule for bubbles with typed input: a plain borderless window can never take keyboard focus.
    def canBecomeKeyWindow(self) -> bool:
        return True


def glass_pane(frame_rect, radius: float, surface=None):
    """A pane of Liquid Glass (the regular variant, the one for panels with text) and the plain view to put things on, which is its content
    view: the glass keeps what is on it legible as it adapts to what is behind it, and handles Reduce Transparency and Increase Contrast. Before
    macOS 26: the blurred popover material, with the same view on it. `surface` may be a view of the caller's. Returns (pane, surface)."""
    bounds = NSMakeRect(0, 0, frame_rect.size.width, frame_rect.size.height)
    surface = surface if surface is not None else NSView.alloc().initWithFrame_(bounds)
    if GLASS is not None:
        pane = GLASS.alloc().initWithFrame_(frame_rect)
        pane.setCornerRadius_(radius)
        pane.setContentView_(surface)
        return pane, surface
    pane = NSVisualEffectView.alloc().initWithFrame_(frame_rect)
    pane.setMaterial_(6)                 # popover
    pane.setBlendingMode_(0)             # blur what is behind the window
    pane.setState_(1)                    # active, even when the window is not key
    pane.setWantsLayer_(True)
    pane.layer().setCornerRadius_(radius)
    pane.layer().setCornerCurve_("continuous")
    pane.layer().setMasksToBounds_(True)
    surface.setAutoresizingMask_(2 | 16)  # follows the pane as the card grows
    pane.addSubview_(surface)
    return pane, surface


def card_window(frame_rect) -> NSWindow:
    # The answer card: a borderless window that is one pane of glass with the system shadow, in the style of a macOS notification. Its parts
    # go on window.surface; it follows the system appearance, light or dark.
    window = KeyBubble.alloc().initWithContentRect_styleMask_backing_defer_(
        frame_rect, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
    window.setReleasedWhenClosed_(False)   # Python owns it: AppKit releasing it on close would leave a dangling reference
    window.setHasShadow_(True)
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())
    window.setLevel_(NSFloatingWindowLevel)
    window.setHidesOnDeactivate_(False)
    selfhide.register(window)   # NSWindowSharingNone: screenshots leave the card out, or the agent reads (and clicks) its own words on it
    window.setCollectionBehavior_(1 | 256)  # join all spaces, show over full-screen apps
    pane, window.surface = glass_pane(NSMakeRect(0, 0, frame_rect.size.width, frame_rect.size.height), CARD_RADIUS)
    window.setContentView_(pane)   # the content view always fills the window, so the glass grows with the card
    return window


def settle_shadow(window, after: float = 0.3) -> None:
    """Has the window server measure the window's shadow again once the glass has been drawn (and a resize has ended): measured any
    sooner, a borderless window's shadow takes the square shape of its frame."""
    def again(_timer) -> None:
        window.invalidateShadow()
    NSRunLoop.currentRunLoop().addTimer_forMode_(NSTimer.timerWithTimeInterval_repeats_block_(after, False, again), NSRunLoopCommonModes)


class Fill(NSView):
    """A rounded fill or outline in system colours (a bubble, the reply box). A layer's colour is fixed when it is set, so it is set again
    here, each time the appearance changes (light, dark, Increase Contrast): AppKit calls updateLayer then, with that appearance current."""
    fill = None
    border = None
    radius = 0.0

    def wantsUpdateLayer(self) -> bool:
        return True

    def updateLayer(self) -> None:
        layer = self.layer()
        layer.setBackgroundColor_(self.fill.CGColor() if self.fill is not None else None)
        layer.setBorderColor_(self.border.CGColor() if self.border is not None else None)
        layer.setBorderWidth_(1.0 if self.border is not None else 0.0)
        layer.setCornerRadius_(self.radius)
        layer.setCornerCurve_("continuous")   # Apple's continuous corners, not circular arcs


def fill_view(frame_rect, fill=None, border=None, radius: float = 12.0) -> Fill:
    view = Fill.alloc().initWithFrame_(frame_rect)
    view.fill, view.border, view.radius = fill, border, radius
    view.setWantsLayer_(True)
    view.setNeedsDisplay_(True)
    return view


def symbol(name: str, description: str, size: float = 12.0, weight: float = 0.23):
    """An SF Symbol at the given point size and weight (0.23 is medium), with its description for VoiceOver."""
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, description)
    config = NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    return image.imageWithSymbolConfiguration_(config) if image is not None else None


def icon_button(name: str, description: str, target, action: str) -> NSButton:
    """A round button with a symbol, like a notification's close button: a standard control, so it takes the system's look (a fill on
    the glass), its hover and its press."""
    button = NSButton.buttonWithImage_target_action_(symbol(name, description, 11, 0.3), target, action)
    button.setBezelStyle_(7)          # NSBezelStyleCircular
    button.setControlSize_(1)         # small
    button.setToolTip_(description)
    button.setAccessibilityLabel_(description)
    button.setFrameSize_(button.fittingSize())
    return button


def kind_window(cls, frame_rect, dark=0.12) -> NSWindow:
    window = cls.alloc().initWithContentRect_styleMask_backing_defer_(
        frame_rect, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
    window.setReleasedWhenClosed_(False)
    window.setHasShadow_(True)
    window.setOpaque_(False)
    window.setBackgroundColor_(NSColor.clearColor())  # the layer below paints the rounded panel
    window.setLevel_(NSFloatingWindowLevel)
    window.setHidesOnDeactivate_(False)
    window.setCollectionBehavior_(1 | 256)  # join all spaces, show over full-screen apps
    round_off(window, dark)
    return window


def floating_panel(frame) -> NSPanel:
    panel = ModalPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        frame, NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
        NSBackingStoreBuffered, False)
    panel.setReleasedWhenClosed_(False)
    panel.setOpaque_(False)
    panel.setBackgroundColor_(NSColor.clearColor())
    panel.setLevel_(NSFloatingWindowLevel)
    panel.setHidesOnDeactivate_(False)
    panel.setCollectionBehavior_(1 | 256)
    return panel


def plain_field(frame_rect, size: float = 15) -> NSTextField:
    field = NSTextField.alloc().initWithFrame_(frame_rect)
    field.setBordered_(False)
    field.setDrawsBackground_(False)  # the dark bubble shows through; no white input box
    field.setFocusRingType_(1)  # NSFocusRingTypeNone
    field.setTextColor_(TEXT_COLOR)
    field.setFont_(font(size))
    return field


class SelectionView(NSView):
    # box receives the dialog's outcome ({"code", "rect"}); it is set up by choose_region below.

    def drawRect_(self, frame_rect):
        NSColor.colorWithCalibratedWhite_alpha_(0.0, DIM_ALPHA).setFill()
        NSBezierPath.fillRect_(self.bounds())
        if self.current:
            area = NSBezierPath.bezierPathWithRect_(self.current)
            NSColor.colorWithCalibratedWhite_alpha_(1.0, 0.1).setFill()
            area.fill()
            NSColor.colorWithCalibratedRed_green_blue_alpha_(0.25, 0.55, 1.0, 1.0).set()
            area.setLineWidth_(EDGE)
            area.stroke()

    def repaint(self) -> None:
        width = min(BUBBLE_WIDTH + 40, self.bounds().size.width - 40)
        self.hint.setFrame_(
            NSMakeRect(max(20, (self.bounds().size.width - width) / 2), 24, width,
                       36))   # two lines always: the hint must not be cut off while a drag is in progress
        self.setNeedsDisplay_(True)

    def mouseDown_(self, event):
        self.start = self.convertPoint_fromView_(event.locationInWindow(), None)
        self.current = None
        self.repaint()

    def mouseDragged_(self, event):
        self.current = self.drag_rect(event)
        self.repaint()

    def mouseUp_(self, event):
        rect = self.drag_rect(event)
        whole = rect.size.width < 6 and rect.size.height < 6  # a click instead of a drag: full screen
        self.box["code"] = 2 if whole else 1
        self.box["rect"] = None if whole else rect
        NSApplication.sharedApplication().stopModalWithCode_(self.box["code"])

    def drag_rect(self, event):
        end = self.convertPoint_fromView_(event.locationInWindow(), None)
        return NSMakeRect(min(self.start.x, end.x), min(self.start.y, end.y),
                          abs(end.x - self.start.x), abs(end.y - self.start.y))

    def keyDown_(self, event):
        if event.keyCode() == 53:  # esc
            self.box["code"] = 0
            NSApplication.sharedApplication().stopModalWithCode_(0)
        elif event.keyCode() == 36 and not event.isARepeat():  # enter: the whole screen
            self.box.update(code=2, rect=None)
            NSApplication.sharedApplication().stopModalWithCode_(2)

    def acceptsFirstResponder(self) -> bool:
        return True  # keyDown_ needs the view to receive key events

    def acceptsFirstMouse_(self, event) -> bool:
        return True  # the first click must start the drag, not only make the overlay active


class FirstDelegate(NSObject):
    """NSTextField delegate for the modal first request: Enter submits, Esc cancels."""
    done = False

    def control_textView_doCommandBySelector_(self, control, text_view, selector):
        command = str(getattr(selector, "selector", selector))
        if "insertNewline" in command:
            self.done = True
            shift = bool((NSApplication.sharedApplication().currentEvent().modifierFlags() if NSApplication.sharedApplication().currentEvent() else 0) & (1 << 17))
            NSApplication.sharedApplication().stopModalWithCode_(3 if shift else 1)   # Shift+Return: send it without a screenshot
            return True
        if "cancelOperation" in command:
            self.done = False
            NSApplication.sharedApplication().stopModalWithCode_(0)
            return True
        return False


class FollowDelegate(NSObject):
    """NSTextField delegate for follow-ups inside the conversation bubble. Enter hands the typed
    text to the owner (which queues it for the voice loop); Esc dismisses the bubble. It also
    tracks focus: the event tap must know when Esc belongs to the field and not to the agent."""
    owner = None

    def controlTextDidBeginEditing_(self, notification):
        if self.owner is not None:
            self.owner.typing = True

    def controlTextDidEndEditing_(self, notification):
        if self.owner is not None:
            self.owner.typing = False

    def controlTextDidChange_(self, notification):
        if self.owner is not None:
            self.owner.field_changed()

    def control_textView_doCommandBySelector_(self, control, text_view, selector):
        command = str(getattr(selector, "selector", selector))
        if "insertNewline" in command and self.owner is not None:
            shift = bool(NSEvent.modifierFlags() & (1 << 17))
            if shift or command == "insertNewlineIgnoringFieldEditor:":   # Shift or Option + Return: a new line, not a send
                text_view.insertNewlineIgnoringFieldEditor_(None)
                return True
            self.owner.followup_submitted()
            return True
        if "cancelOperation" in command and self.owner is not None:
            if not self.owner.working:   # while Cornet works, Esc stops the work (loop/voice_loop.py on_escape_key) and leaves the card as it is
                self.owner.dismiss()
            return True
        return False


CONTINUE_WINDOW = 1800.0   # a request typed within this long of the last one carries on the same conversation
MODAL_TIMEOUT = 45.0   # seconds a region picker may sit with nothing done (no key, no mouse) before it closes itself
TYPING_IDLE = 10.0    # the same for the typing bar: any key press starts the count again; what was typed is kept for next time
ESC = 53


def run_modal(window, idle: float | None = None, outcome: dict | None = None) -> int:
    """Run a window as the app's modal session, with two ways out that do not depend on the window having keyboard focus: Esc
    pressed anywhere (a modal session greys out the whole menu bar, so a stuck one would otherwise trap the user), and a timeout.
    Returns the code the window ended with, or 0 (cancelled) when it was ended from outside. The timeout counts from the last key or
    mouse activity, not from when the window opened, so someone who is typing is never cut off; `outcome["idle"]` says it closed for that."""
    app = NSApplication.sharedApplication()
    idle = MODAL_TIMEOUT if idle is None else idle

    def stop(*_):
        app.stopModalWithCode_(0)

    def timed_out(*_):
        if outcome is not None:
            outcome["idle"] = True
        stop()

    def on_key(event):
        timer.setFireDate_(NSDate.dateWithTimeIntervalSinceNow_(idle))   # any activity starts the wait again
        if event.type() == 10 and event.keyCode() == ESC:
            stop()
            return None   # swallowed: it was meant for this overlay
        return event

    timer = NSTimer.timerWithTimeInterval_repeats_block_(idle, False, timed_out)
    NSRunLoop.currentRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
    local = NSEvent.addLocalMonitorForEventsMatchingMask_handler_((1 << 10) | (1 << 1) | (1 << 2) | (1 << 6) | (1 << 5), on_key)   # keys and the mouse in this app
    glob = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(1 << 10, lambda event: on_key(event))   # key down in any other app
    try:
        return app.runModalForWindow_(window)
    finally:
        timer.invalidate()
        NSEvent.removeMonitor_(local)
        NSEvent.removeMonitor_(glob)


class TurnsView(NSView):
    """The conversation: top to bottom, what the user said in a message bubble and what Cornet said as plain text."""

    def isFlipped(self) -> bool:
        return True
