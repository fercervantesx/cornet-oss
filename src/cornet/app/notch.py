"""Status display that grows out of the camera notch, like a Dynamic Island.

The black shape starts exactly as big as the notch, so at rest it cannot be told from the hardware. Listening,
thinking, speaking and errors grow it downward with a small indicator and a label; captions fill the space below. It
grows and shrinks on a spring, and its top corners curve out into the screen's edge as the hardware notch's own do.
Same calls as overlay.Overlay (update, caption). It appears on the display under the cursor when a turn starts.

A screen without a hardware notch (an external monitor) has no black cutout to grow out of: there, a black shape
hanging from the top edge would be a fake notch. It gets what macOS 26 itself shows at the top of such a screen: a
small floating capsule of Liquid Glass under the menu bar (like the volume and brightness HUDs), with the same
indicator and label on it, in the system's colours for the glass, so it reads in light and dark mode. Invisible at rest.
"""

import random
import time

from AppKit import (
    NSAppearance,
    NSAppearanceNameDarkAqua,
    NSBackingStoreBuffered,
    NSColor,
    NSFont,
    NSImageSymbolConfiguration,
    NSImageView,
    NSMakeRect,
    NSPanel,
    NSPointInRect,
    NSRunLoop,
    NSAnimationContext,
    NSEvent,
    NSScreen,
    NSTextField,
    NSTimer,
    NSView,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from Quartz import (
    CABasicAnimation,
    CALayer,
    CAMediaTimingFunction,
    CAShapeLayer,
    CASpringAnimation,
    CATransaction,
    CACurrentMediaTime,
    CGPathAddCurveToPoint,
    CGPathAddLineToPoint,
    CGPathCloseSubpath,
    CGPathCreateMutable,
    CGPathMoveToPoint,
)

from Foundation import NSRunLoopCommonModes

from cornet.app import fonts
from cornet.app import selfhide
from cornet.voice import level
from cornet.app.card.style import font, reduce_motion
from cornet.app.card.widgets import glass_pane, symbol
from cornet.app.draw_overlay import BuddyTicker
from cornet.app.overlay import LABELS, LOOK, cg, state_for

WINDOW_W, WINDOW_H = 460, 170   # room for the largest state; the black shape inside is smaller
BAR_MIN, BAR_MAX = 3, 20          # bar height range in points
BAR_WEIGHTS = (0.6, 0.85, 1.0, 0.85, 0.6)  # the middle bars move most, so the wave peaks in the centre
WINGS = {"listening": 100, "thinking": 100, "speaking": 120, "error": 130, "working": 130}   # how far each side of the notch the shape reaches
CAPTION_LINES = 3
SIDE = 22                       # inner margin of the shape
STATUS_WINDOW_LEVEL = 26        # above the menu bar (24) so the shape can cover the notch's edge
GREET_WING = 84                 # how far each side of the notch the shape reaches while the name is shown at startup
GREET_STEPS = (0.0, 0.35, 1.9, 2.5)   # seconds after the start: the shape opens, the name fades in, the name fades out, the shape closes
VIRTUAL_W, VIRTUAL_H = 185, 32  # a screen with no hardware notch gets one this size, the same as a MacBook Pro's
SHOULDER = 6                    # the open shape's top corners curve out into the screen's top edge, as the hardware notch's do
SPRING = (0.5, 0.16)            # (perceptual duration in seconds, bounce) of the shape's spring, close to the Dynamic Island's
CAPSULE_H = 36                  # the glass capsule on a screen without a notch: one row
CAPSULE_GAP = 6                 # between the menu bar and the capsule
CAPSULE_PAD = 14                # inner margin of the capsule
CAPSULE_CAPTION_W = 320         # the capsule's width while it holds a caption
INDICATOR_W = 30                # the bars or dots, on the left of the label
EASE = (0.2, 0.9, 0.25, 1.0)    # the capsule's resizes: quick out, long settle


def screen_under_cursor():
    # Where the user is working: the same display the screenshots are taken from.
    point = NSEvent.mouseLocation()
    for screen in NSScreen.screens():
        frame = screen.frame()
        if frame.origin.x <= point.x < frame.origin.x + frame.size.width and \
                frame.origin.y <= point.y < frame.origin.y + frame.size.height:
            return screen
    return NSScreen.mainScreen() or NSScreen.screens()[0]


def notch_geometry(screen) -> tuple[float, float, float, bool]:
    # (centre x in global points, width, height, is_real) of the notch. The real one is measured from the free areas
    # left and right of it; a screen without one gets a virtual notch at the top centre.
    frame = screen.frame()
    if screen.safeAreaInsets().top > 0:
        left, right = screen.auxiliaryTopLeftArea(), screen.auxiliaryTopRightArea()
        width = frame.size.width - left.size.width - right.size.width
        return frame.origin.x + left.size.width + width / 2, width, screen.safeAreaInsets().top, True
    return frame.origin.x + frame.size.width / 2, VIRTUAL_W, VIRTUAL_H, False


def clock_text(seconds: float) -> str:
    """The stopwatch: 3:07, or 1:02:09 after an hour."""
    seconds = int(max(0, seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def notch_path(width: float, height: float, radius: float, shoulder: float):
    """The black shape, hanging from the window's top edge at its centre: straight sides, round bottom corners, and top corners that curve
    out into the edge (concave). Always the same run of curves, whatever the sizes, so a spring can morph one shape into another."""
    left, right, top = (WINDOW_W - width) / 2, (WINDOW_W + width) / 2, WINDOW_H
    bottom = top - height
    radius = max(0.0, min(radius, width / 2, height - shoulder))
    k = 0.55 * radius   # control point offset for a quarter circle
    path = CGPathCreateMutable()
    CGPathMoveToPoint(path, None, left - shoulder, top)
    CGPathAddCurveToPoint(path, None, left - shoulder * 0.45, top, left, top - shoulder * 0.55, left, top - shoulder)
    CGPathAddLineToPoint(path, None, left, bottom + radius)
    CGPathAddCurveToPoint(path, None, left, bottom + radius - k, left + radius - k, bottom, left + radius, bottom)
    CGPathAddLineToPoint(path, None, right - radius, bottom)
    CGPathAddCurveToPoint(path, None, right - radius + k, bottom, right, bottom + radius - k, right, bottom + radius)
    CGPathAddLineToPoint(path, None, right, top - shoulder)
    CGPathAddCurveToPoint(path, None, right, top - shoulder * 0.55, right + shoulder * 0.45, top, right + shoulder, top)
    CGPathCloseSubpath(path)
    return path


class StopView(NSView):
    """The one place on the notch that takes a click: the Stop label while a job runs. Everything else lets the click through to what is below."""

    def hitTest_(self, point):
        mine = self.superview().convertPoint_toView_(point, self) if self.superview() is not None else point
        return self if self.stop_rect is not None and NSPointInRect(mine, self.stop_rect) else None

    def mouseDown_(self, event) -> None:
        if self.on_stop is not None:
            self.on_stop()


class TopDown(NSView):
    """The capsule's content: laid out from its top, so the row stays put while the capsule grows downward for a caption."""

    def isFlipped(self) -> bool:
        return True


class Notch:
    def __init__(self, screen=None):
        screen = screen or screen_under_cursor()
        self.centre_x, self.notch_w, self.notch_h, self.real = notch_geometry(screen)
        self.capsule_top = self.capsule_y(screen)
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            self.window_frame(screen), NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
        self.panel.setReleasedWhenClosed_(False)   # Python owns it
        self.panel.setLevel_(STATUS_WINDOW_LEVEL)
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(NSColor.clearColor())
        self.panel.setHasShadow_(False)
        self.panel.setIgnoresMouseEvents_(True)   # the shape never takes a click from the menu bar or the app below
        selfhide.register(self.panel)             # NSWindowSharingNone: screenshots leave Cornet's own windows out
        self.panel.setCollectionBehavior_(1 | 256)  # join all spaces, show over full-screen apps

        view = StopView.alloc().initWithFrame_(NSMakeRect(0, 0, WINDOW_W, WINDOW_H))
        view.stop_rect, view.on_stop = None, None
        self.view = view
        view.setWantsLayer_(True)
        self.root = view.layer()
        self.panel.setContentView_(view)

        self.shape = CAShapeLayer.layer()   # the black body, hanging from the top edge so it grows downward
        self.shape.setFrame_(((0, 0), (WINDOW_W, WINDOW_H)))
        self.shape.setFillColor_(NSColor.blackColor().CGColor())
        self.root.addSublayer_(self.shape)

        # a screen without a notch: the glass capsule, with what it shows on it (its content view), hidden until a turn starts
        self.capsule, self.surface = glass_pane(NSMakeRect(0, 0, CAPSULE_H * 2, CAPSULE_H), CAPSULE_H / 2,
                                                TopDown.alloc().initWithFrame_(NSMakeRect(0, 0, CAPSULE_H * 2, CAPSULE_H)))
        self.surface.setWantsLayer_(True)
        self.capsule.setAlphaValue_(0.0)
        view.addSubview_(self.capsule)

        self.indicator = CALayer.layer()   # holds the bars or dots; rebuilt per state
        self.label = self.text_field(13, 0.3)
        self.caption_field = self.text_field(13, 0.0)
        self.caption_field.setMaximumNumberOfLines_(CAPTION_LINES)
        self.clock = self.text_field(13, 0.23)   # the stopwatch of a running job, on the right of the notch
        self.clock.setFont_(NSFont.monospacedDigitSystemFontOfSize_weight_(13, 0.23))   # the digits do not shift as the seconds tick
        self.stop_label = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, 20, 20))   # the stop control: a white square on a red disc
        self.stop_label.setImage_(symbol("stop.circle.fill", "Stop", 17, 0.23).imageWithSymbolConfiguration_(
            NSImageSymbolConfiguration.configurationWithPaletteColors_([NSColor.whiteColor(), NSColor.systemRedColor()])))
        self.stop_label.setAlphaValue_(0.0)
        self.job_goal, self.job_started, self.shown_seconds = "", None, -1
        self.on_stop = None   # set by the app: stops the job (the same as Esc)
        self.wordmark = NSTextField.labelWithString_("Cornet")   # the name in the display serif, shown once when the app starts
        self.wordmark.setFont_(fonts.serif(18))
        self.wordmark.setTextColor_(NSColor.labelColor())
        self.wordmark.setAlphaValue_(0.0)
        self.greeting = 0   # counts greetings, so a turn that begins during one can cancel what is left of it
        self.stage = None
        self.attach()
        self.collapse()

        self.bars = []
        self.heard = 0.0   # the smoothed loudness the bars show
        self.ticker = BuddyTicker.alloc().init()
        self.ticker.callback = self.tick
        self.timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(1 / 30, self.ticker, "tick:", None, True)
        # Common modes, like the pointer's timer: it must keep running during Space swipes and menu tracking.
        NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer, NSRunLoopCommonModes)

        self.panel.orderFrontRegardless()   # stays in, black on black, while idle
        self.state: str | None = None
        self.shown = False
        self.caption_text = ""

    # --- where it sits ---------------------------------------------------------------

    def window_frame(self, screen):
        frame = screen.frame()
        return NSMakeRect(self.centre_x - WINDOW_W / 2, frame.origin.y + frame.size.height - WINDOW_H,
                          WINDOW_W, WINDOW_H)

    def capsule_y(self, screen) -> float:
        # The capsule's top edge in the window: just under the menu bar (none, when the menu bar hides itself).
        menu_bar = max(0.0, screen.frame().origin.y + screen.frame().size.height - screen.visibleFrame().origin.y - screen.visibleFrame().size.height)
        return WINDOW_H - min(menu_bar, 60.0) - CAPSULE_GAP

    def place(self, screen) -> None:
        # Move to a display: its notch (real or virtual) sets where the shape grows from.
        self.centre_x, self.notch_w, self.notch_h, self.real = notch_geometry(screen)
        self.capsule_top = self.capsule_y(screen)
        self.panel.setFrame_display_(self.window_frame(screen), False)
        self.attach()

    def attach(self) -> None:
        """The row and the caption go where this screen shows them: on the black shape (in the dark appearance, white on black), or on the
        capsule's glass (in the system's appearance, which the glass adapts to)."""
        stage = self.view if self.real else self.surface
        if stage is self.stage:
            return
        self.stage = stage
        self.view.setAppearance_(NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua) if self.real else None)
        self.shape.setHidden_(not self.real)
        self.capsule.setHidden_(self.real)
        self.indicator.removeFromSuperlayer()
        stage.layer().addSublayer_(self.indicator)
        for part in (self.label, self.caption_field, self.clock, self.stop_label, self.wordmark):
            part.removeFromSuperview()
            stage.addSubview_(part)

    def collapse(self) -> None:
        # At rest: exactly the hardware notch, which cannot be told from it. Without one, the capsule shrinks and is gone.
        if self.real:
            self.resize(self.notch_w, self.notch_h, 8, 0.0)
        else:
            self.move_capsule(self.small_capsule(), 0.0)

    # --- drawing ---------------------------------------------------------------------

    def text_field(self, size: float, weight: float) -> NSTextField:
        field = NSTextField.labelWithString_("")
        field.setFont_(font(size, weight))
        field.setTextColor_(NSColor.labelColor())
        field.setLineBreakMode_(0)
        field.setUsesSingleLineMode_(False)
        field.setAlphaValue_(0.0)
        return field

    def resize(self, width: float, height: float, radius: float, shoulder: float = SHOULDER) -> None:
        # The black shape morphs to the new size on a spring (a short ease with Reduce Motion), from wherever it is now.
        path = notch_path(width, height, radius, shoulder)
        current = self.shape.presentationLayer() or self.shape
        if reduce_motion():
            anim = CABasicAnimation.animationWithKeyPath_("path")
            anim.setDuration_(0.2)
            anim.setTimingFunction_(CAMediaTimingFunction.functionWithName_("easeOut"))
        else:
            anim = CASpringAnimation.alloc().initWithPerceptualDuration_bounce_(*SPRING)
            anim.setKeyPath_("path")
            anim.setDuration_(anim.settlingDuration())
        anim.setFromValue_(current.path() or path)
        anim.setToValue_(path)
        CATransaction.begin()
        CATransaction.setDisableActions_(True)
        self.shape.setPath_(path)
        self.shape.addAnimation_forKey_(anim, "path")
        CATransaction.commit()

    def small_capsule(self):
        return NSMakeRect((WINDOW_W - CAPSULE_H * 2) / 2, self.capsule_top - CAPSULE_H, CAPSULE_H * 2, CAPSULE_H)

    def capsule_rect(self, width: float, height: float):
        return NSMakeRect((WINDOW_W - width) / 2, self.capsule_top - height, width, height)

    def move_capsule(self, rect, alpha: float) -> None:
        # The glass grows or shrinks about its top centre and fades in or out (only fades with Reduce Motion).
        if alpha > 0 and self.capsule.alphaValue() == 0:   # appearing: it opens out of a small capsule at its place
            self.capsule.setFrame_(self.small_capsule() if not reduce_motion() else rect)
        NSAnimationContext.beginGrouping()
        context = NSAnimationContext.currentContext()
        context.setDuration_(0.0 if reduce_motion() and alpha > 0 else 0.38)
        context.setTimingFunction_(CAMediaTimingFunction.alloc().initWithControlPoints____(*EASE))
        if not reduce_motion() or alpha > 0:
            self.capsule.animator().setFrame_(rect)
        NSAnimationContext.endGrouping()
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(0.2 if alpha > 0 else 0.25)
        self.capsule.animator().setAlphaValue_(alpha)
        NSAnimationContext.endGrouping()

    def fade_in(self, view_or_layer, delay: float) -> None:
        # Fades in after `delay`, so the words appear once the shape has grown under them, not before.
        if isinstance(view_or_layer, NSView):
            view_or_layer.setAlphaValue_(1.0)
            view_or_layer = view_or_layer.layer()
            if view_or_layer is None:
                return
        view_or_layer.setOpacity_(1.0)
        anim = CABasicAnimation.animationWithKeyPath_("opacity")
        anim.setFromValue_(0.0)
        anim.setToValue_(1.0)
        anim.setBeginTime_(CACurrentMediaTime() + delay)
        anim.setDuration_(0.2)
        anim.setFillMode_("backwards")
        view_or_layer.addAnimation_forKey_(anim, "fade-in")

    def build_indicator(self, state: str, x: float, y: float) -> None:
        # Bars wave for listening and speaking, dots pulse for thinking, one red dot for an error.
        CATransaction.begin()
        CATransaction.setDisableActions_(True)
        self.indicator.setSublayers_(None)
        CATransaction.commit()
        colour = cg(LOOK[state][0][0])
        self.bars = []
        if state in ("listening", "speaking"):
            for i in range(len(BAR_WEIGHTS)):
                bar = CALayer.layer()
                bar.setBackgroundColor_(colour)
                bar.setCornerRadius_(1.5)
                bar.setBounds_(((0, 0), (3, BAR_MIN)))
                bar.setPosition_((x + 3 + i * 6, y))
                self.indicator.addSublayer_(bar)
                self.bars.append(bar)
        elif state in ("thinking", "working"):
            for i in range(3):
                dot = CALayer.layer()
                dot.setBackgroundColor_(colour)
                dot.setCornerRadius_(3)
                dot.setBounds_(((0, 0), (6, 6)))
                dot.setPosition_((x + 4 + i * 11, y))
                pulse = CABasicAnimation.animationWithKeyPath_("opacity")
                pulse.setFromValue_(0.25)
                pulse.setToValue_(1.0)
                pulse.setDuration_(0.5)
                pulse.setAutoreverses_(True)
                pulse.setRepeatCount_(float("inf"))
                pulse.setBeginTime_(CACurrentMediaTime() + i * 0.17)
                pulse.setFillMode_("backwards")
                dot.addAnimation_forKey_(pulse, "pulse")
                self.indicator.addSublayer_(dot)
        else:
            dot = CALayer.layer()
            dot.setBackgroundColor_(colour)
            dot.setCornerRadius_(4.5)
            dot.setBounds_(((0, 0), (9, 9)))
            dot.setPosition_((x + 5, y))
            self.indicator.addSublayer_(dot)

    def tick(self) -> None:
        if self.job_started is not None and self.state == "working":
            seconds = int(time.time() - self.job_started)
            if seconds != self.shown_seconds:   # the text changes once a second, not thirty times
                self.shown_seconds = seconds
                self.clock.setStringValue_(clock_text(seconds))
        # Bars follow the audio level: they jump up at once and fall back more slowly.
        if not self.bars:
            return
        target = level.current()
        self.heard = target if target > self.heard else self.heard * 0.8 + target * 0.2
        CATransaction.begin()
        CATransaction.setDisableActions_(True)   # every frame is set directly; no easing between frames
        for bar, weight in zip(self.bars, BAR_WEIGHTS):
            height = BAR_MIN + (BAR_MAX - BAR_MIN) * min(1.0, self.heard * weight * random.uniform(0.75, 1.0))
            bar.setBounds_(((0, 0), (3, height)))
        CATransaction.commit()

    def caption_height(self, text_w: float) -> float:
        if not self.caption_text:
            return 0.0
        self.caption_field.setStringValue_(self.caption_text)
        return min(self.caption_field.cell().cellSizeForBounds_(NSMakeRect(0, 0, text_w, 1000)).height, CAPTION_LINES * 17)

    def layout(self) -> None:
        # Sizes the shape (or the capsule) for the current state and caption, and places the row and the caption on it.
        state = self.state or "listening"
        working = state == "working"
        self.label.setStringValue_(LABELS[state])
        if working:
            self.clock.setStringValue_(clock_text(time.time() - self.job_started) if self.job_started else "0:00")
        stop = self.layout_notch(state) if self.real else self.layout_capsule(state)
        if working:   # the only part that takes a click
            self.view.stop_rect, self.view.on_stop = stop, self.press_stop
            self.fade_in(self.clock, 0.12)
            self.fade_in(self.stop_label, 0.16)
        else:
            self.clock.setAlphaValue_(0.0)
            self.stop_label.setAlphaValue_(0.0)
            self.view.stop_rect = None
        self.panel.setIgnoresMouseEvents_(not working)   # clicks are taken only on the Stop label (StopView.hitTest_)

    def layout_notch(self, state: str):
        # The black shape: the indicator left of the notch, the label right of it, the caption under both. Returns the stop rect.
        width = self.notch_w + 2 * WINGS[state]
        text_w = width - 2 * SIDE
        caption_h = self.caption_height(text_w)
        height = self.notch_h + (caption_h + 14 if caption_h else 0)
        self.resize(width, height, 20 if caption_h else 14)
        left = (WINDOW_W - width) / 2 + SIDE
        row_y = WINDOW_H - self.notch_h / 2   # the row sits level with the notch: indicator on its left, label on its right
        self.build_indicator(state, left, row_y)
        stop = None
        if state == "working":   # one row: the dots and "Working" left of the notch, the stopwatch and the stop icon right of it
            right = (WINDOW_W + self.notch_w) / 2 + 12
            self.label.setFrame_(NSMakeRect(left + 36, row_y - 9, WINGS[state] - 36 - SIDE, 18))
            self.clock.setFrame_(NSMakeRect(right, row_y - 9, 56, 18))
            self.stop_label.setFrame_(NSMakeRect(right + 60, row_y - 10, 20, 20))
            stop = NSMakeRect(right + 56, row_y - 13, 28, 26)
        else:
            self.label.setFrame_(NSMakeRect((WINDOW_W + self.notch_w) / 2 + 12, row_y - 9, WINGS[state] - 12 - SIDE / 2, 18))
        self.caption_field.setFrame_(NSMakeRect(left, WINDOW_H - height + 12, text_w, caption_h))
        self.caption_field.setHidden_(not caption_h)
        return stop

    def layout_capsule(self, state: str):
        # The glass capsule: indicator and label side by side (no camera to leave room for), the stopwatch and stop at its end, the caption
        # under them. Positions are in the capsule, from its top. Returns the stop rect, in the window.
        label_w = self.label.fittingSize().width
        width = CAPSULE_PAD + INDICATOR_W + 8 + label_w + CAPSULE_PAD + 2
        if state == "working":
            width += 18 + 44 + 8 + 20
        caption_h = self.caption_height(CAPSULE_CAPTION_W - 2 * CAPSULE_PAD)
        if caption_h:
            width = max(width, CAPSULE_CAPTION_W)
        height = CAPSULE_H + (caption_h + 10 if caption_h else 0)
        rect = self.capsule_rect(width, height)
        self.move_capsule(rect, 1.0)
        row_y = CAPSULE_H / 2
        self.build_indicator(state, CAPSULE_PAD, row_y)
        self.label.setFrame_(NSMakeRect(CAPSULE_PAD + INDICATOR_W + 8, row_y - 9, label_w + 2, 18))
        stop = None
        if state == "working":
            self.clock.setFrame_(NSMakeRect(width - CAPSULE_PAD - 20 - 8 - 44, row_y - 9, 44, 18))
            self.clock.setAlignment_(2)   # right, next to the stop control
            self.stop_label.setFrame_(NSMakeRect(width - CAPSULE_PAD - 20, row_y - 10, 20, 20))
            stop = NSMakeRect(rect.origin.x + width - CAPSULE_PAD - 24, rect.origin.y + height - CAPSULE_H + 4, 28, 28)
        self.caption_field.setFrame_(NSMakeRect(CAPSULE_PAD, CAPSULE_H - 4, width - 2 * CAPSULE_PAD, caption_h))
        self.caption_field.setHidden_(not caption_h)
        return stop

    # --- the Overlay interface -------------------------------------------------------

    def press_stop(self) -> None:
        if self.on_stop is not None:
            self.on_stop()

    def update(self, text: str) -> None:
        if text.startswith("working:"):   # a job (a workflow or a project) began: the goal stays on the notch until "working-end"
            self.job_goal = text[len("working:"):].strip()
            if self.job_started is None:   # a second job joining a running one does not restart the stopwatch
                self.job_started, self.shown_seconds = time.time(), -1
        elif text == "working-end":
            self.job_started, self.job_goal = None, ""
            self.hide()
            return
        state = state_for(text)
        if self.job_started is not None and state in (None, "thinking", "speaking"):
            state = "working"   # the steps inside a job (thinking, speaking, ready) do not take the notch from it
        if state is None:
            self.hide()
            return
        if state == "listening":
            self.caption_text = ""   # a new turn starts with no old captions
        self.state = state
        if self.greeting:
            self.greeting += 1   # a greeting still running stops here
            self.wordmark.setAlphaValue_(0.0)
        was_shown = self.shown
        if not self.shown:
            self.place(screen_under_cursor())   # where the user is working now, for the whole turn
            self.shown = True
        self.layout()
        delay = 0.0 if was_shown else 0.16   # opening: the words wait for the shape
        self.fade_in(self.indicator, delay)
        self.fade_in(self.label, delay)
        if self.caption_text:
            self.fade_in(self.caption_field, delay + 0.04)

    def greet(self) -> None:
        """Once at startup: the shape opens to both sides of the notch, the name fades in beside it in Geist Serif, holds, fades out and the
        shape closes again. A turn that starts meanwhile takes over (update() ends the greeting)."""
        from PyObjCTools import AppHelper
        if self.shown:
            return
        self.greeting += 1
        token = self.greeting
        self.place(screen_under_cursor())
        self.shown = True
        if self.real:
            self.resize(self.notch_w + 2 * GREET_WING, self.notch_h, 14)
            self.wordmark.setFrame_(NSMakeRect((WINDOW_W + self.notch_w) / 2 + 12, WINDOW_H - self.notch_h / 2 - 12, GREET_WING - 12, 24))
        else:   # the name alone on the capsule, centred
            width = self.wordmark.fittingSize().width + 2 * CAPSULE_PAD + 8
            self.move_capsule(self.capsule_rect(width, CAPSULE_H), 1.0)
            self.wordmark.setFrame_(NSMakeRect(CAPSULE_PAD + 4, CAPSULE_H / 2 - 12, width - 2 * CAPSULE_PAD - 8, 24))

        def fade_name(to: float, seconds: float) -> None:
            if token != self.greeting:
                return
            NSAnimationContext.beginGrouping()
            NSAnimationContext.currentContext().setDuration_(seconds)
            self.wordmark.animator().setAlphaValue_(to)
            NSAnimationContext.endGrouping()

        def close() -> None:
            if token == self.greeting and self.state is None:
                self.hide()
        AppHelper.callLater(GREET_STEPS[1], fade_name, 1.0, 0.7)
        AppHelper.callLater(GREET_STEPS[2], fade_name, 0.0, 0.6)
        AppHelper.callLater(GREET_STEPS[3], close)

    def caption(self, text: str) -> None:
        if self.job_started is not None:   # a running job shows only its state: no captions
            return
        self.caption_text = text
        if self.state is not None:
            self.layout()
            self.fade_in(self.caption_field, 0.0)

    def hide(self) -> None:
        # Done: the content fades, then the shape shrinks back into the notch and disappears with it.
        if not self.shown:
            return
        self.shown = False
        self.state = None
        self.caption_text = ""
        for view in (self.label, self.caption_field, self.wordmark, self.clock, self.stop_label):
            view.setAlphaValue_(0.0)
        self.view.stop_rect = None
        self.panel.setIgnoresMouseEvents_(True)
        CATransaction.begin()
        CATransaction.setDisableActions_(True)   # gone at once: a removed layer otherwise fades out, outside the shrinking shape
        self.indicator.setSublayers_(None)
        CATransaction.commit()
        self.bars = []
        self.collapse()


def make_overlay():
    return Notch()   # the same notch on every screen: real where there is one, virtual elsewhere
