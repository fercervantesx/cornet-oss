"""Floating status pill: a glow around its edge shows listening, thinking, speaking and error states."""

from cornet.app import selfhide
from AppKit import (
    NSBackingStoreBuffered,
    NSBezierPath,
    NSColor,
    NSFloatingWindowLevel,
    NSFont,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSTextField,
    NSView,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from Quartz import CABasicAnimation, CAKeyframeAnimation, CACurrentMediaTime, CALayer, CAShapeLayer

WIDTH, HEIGHT = 360, 60  # the pill
PAD = 14  # room around the pill for the glow to spill into
DONE_COLOR = (0.3, 0.9, 0.5)
# state -> (glow colours cycled smoothly, seconds per cycle); None colours means a fixed colour
LOOK = {
    "listening": ([(0.35, 0.6, 1.0), (0.25, 0.85, 1.0)], 1.8),
    "thinking": ([(0.75, 0.5, 1.0), (0.45, 0.6, 1.0)], 2.4),
    "speaking": ([(0.3, 0.9, 0.5), (0.2, 0.8, 0.8)], 1.6),
    "error": ([(1.0, 0.35, 0.35)], 0),
    "working": ([(0.35, 0.6, 1.0), (0.45, 0.6, 1.0)], 2.4),
}
LABELS = {"listening": "Listening", "thinking": "Thinking", "speaking": "Speaking", "error": "Error", "working": "Working"}


def cg(rgb):
    return NSColor.colorWithCalibratedRed_green_blue_alpha_(*rgb, 1.0).CGColor()


def rounded(x, y, w, h, r):
    return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, h), r, r).CGPath()


def fade(layer, start: float, duration: float, frm: float, to: float) -> None:
    anim = CABasicAnimation.animationWithKeyPath_("opacity")
    anim.setFromValue_(frm)
    anim.setToValue_(to)
    anim.setBeginTime_(start)
    anim.setDuration_(duration)
    anim.setFillMode_("both")  # hold the start value until the delay ends, then the end value
    anim.setRemovedOnCompletion_(False)
    layer.setOpacity_(to)
    layer.addAnimation_forKey_(anim, "fade")


def state_for(text: str) -> str | None:
    # Map the voice loop's status text to an overlay state. None means hide.
    if text.startswith("error"):
        return "error"
    if text.startswith("listening"):
        return "listening"
    if text == "thinking":
        return "thinking"
    if text == "speaking":
        return "speaking"
    if text.startswith("working:"):
        return "working"
    return None


class Overlay:
    def __init__(self):
        screen = NSScreen.screens()[0].visibleFrame()
        size_w, size_h = WIDTH + 2 * PAD, HEIGHT + 2 * PAD
        x = screen.origin.x + (screen.size.width - size_w) / 2
        y = screen.origin.y + 40 - PAD
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, y, size_w, size_h),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setReleasedWhenClosed_(False)   # Python owns it
        self.panel.setLevel_(NSFloatingWindowLevel)
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(NSColor.clearColor())
        self.panel.setHasShadow_(False)  # the glow replaces the window shadow
        self.panel.setIgnoresMouseEvents_(True)
        selfhide.register(self.panel)  # NSWindowSharingNone: screenshots leave Cornet's own windows out  # never intercepts clicks
        self.panel.setCollectionBehavior_(1 | 256)  # join all spaces, show over full-screen apps

        view = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, size_w, size_h))
        view.setWantsLayer_(True)
        self.root = view.layer()
        self.panel.setContentView_(view)

        self.pill = CALayer.layer()
        self.pill.setFrame_(((PAD, PAD), (WIDTH, HEIGHT)))
        self.pill.setCornerRadius_(HEIGHT / 2)
        self.pill.setMasksToBounds_(True)
        self.pill.setBackgroundColor_(NSColor.colorWithCalibratedWhite_alpha_(0.1, 0.88).CGColor())
        self.root.addSublayer_(self.pill)

        self.glow = CAShapeLayer.layer()
        self.glow.setFrame_(((0, 0), (size_w, size_h)))
        self.glow.setPath_(rounded(PAD + 1.5, PAD + 1.5, WIDTH - 3, HEIGHT - 3, HEIGHT / 2 - 1.5))
        self.glow.setFillColor_(None)
        self.glow.setLineWidth_(2.5)
        self.glow.setShadowRadius_(10)
        self.glow.setShadowOpacity_(1.0)
        self.glow.setShadowOffset_((0, 0))
        self.root.addSublayer_(self.glow)

        # The streak that runs along the top edge once Cornet is done.
        self.sweep = CAShapeLayer.layer()
        self.sweep.setFrame_(((0, 0), (size_w, size_h)))
        line = NSBezierPath.bezierPath()
        line.moveToPoint_((PAD + HEIGHT / 2, PAD + HEIGHT - 1.5))
        line.lineToPoint_((PAD + WIDTH - HEIGHT / 2, PAD + HEIGHT - 1.5))
        self.sweep.setPath_(line.CGPath())
        self.sweep.setFillColor_(None)
        self.sweep.setLineWidth_(3)
        self.sweep.setLineCap_("round")
        self.sweep.setStrokeColor_(cg(DONE_COLOR))
        self.sweep.setShadowColor_(cg(DONE_COLOR))
        self.sweep.setShadowRadius_(8)
        self.sweep.setShadowOpacity_(1.0)
        self.sweep.setShadowOffset_((0, 0))
        self.sweep.setStrokeEnd_(0.0)
        self.sweep.setOpacity_(0.0)
        self.root.addSublayer_(self.sweep)

        self.label = NSTextField.labelWithString_("")
        self.label.setFrame_(NSMakeRect(PAD + 24, PAD + (HEIGHT - 40) / 2, WIDTH - 48, 40))
        self.label.setUsesSingleLineMode_(False)
        self.label.setMaximumNumberOfLines_(2)
        self.label.setLineBreakMode_(0)  # wrap long captions onto a second line
        self.label.setFont_(NSFont.systemFontOfSize_(13))
        self.label.setTextColor_(NSColor.whiteColor())
        view.addSubview_(self.label)

        self.root.setOpacity_(0.0)
        self.panel.orderFrontRegardless()  # stays ordered in, fully transparent while idle
        self.shown = False
        self.state = None
        self.state_label = ""
        self.caption_text = None

    def refresh(self) -> None:
        self.label.setStringValue_(self.caption_text or self.state_label)
        # Size the label to its text and centre it in the pill; a taller frame would hold the text at its top.
        text_h = min(self.label.cell().cellSizeForBounds_(NSMakeRect(0, 0, WIDTH - 48, 1000)).height, 40)
        self.label.setFrame_(NSMakeRect(PAD + 24, PAD + (HEIGHT - text_h) / 2, WIDTH - 48, text_h))

    def caption(self, text: str) -> None:
        self.caption_text = text
        self.refresh()

    def update(self, text: str) -> None:
        state = state_for(text)
        if state is None:
            self.hide()
            return
        if state != self.state:
            self.paint(state)
            self.state = state
        if state == "listening":
            self.caption_text = None  # a new turn starts with no old captions
        self.state_label = LABELS[state]
        self.refresh()
        if not self.shown:
            self.show()

    def paint(self, state: str) -> None:
        colours, cycle = LOOK[state]
        cgs = [cg(c) for c in colours] + [cg(colours[0])]  # loop back to the start colour
        self.glow.removeAllAnimations()
        self.glow.setStrokeColor_(cgs[0])
        self.glow.setShadowColor_(cgs[0])
        if cycle:
            for key in ("strokeColor", "shadowColor"):
                anim = CAKeyframeAnimation.animationWithKeyPath_(key)
                anim.setValues_(cgs)
                anim.setDuration_(cycle)
                anim.setRepeatCount_(float("inf"))
                self.glow.addAnimation_forKey_(anim, key)
            pulse = CABasicAnimation.animationWithKeyPath_("opacity")
            pulse.setFromValue_(0.65)
            pulse.setToValue_(1.0)
            pulse.setDuration_(cycle / 2)
            pulse.setAutoreverses_(True)
            pulse.setRepeatCount_(float("inf"))
            self.glow.addAnimation_forKey_(pulse, "pulse")

    def show(self) -> None:
        self.shown = True
        self.root.removeAllAnimations()
        self.glow.removeAllAnimations()
        self.sweep.removeAllAnimations()
        self.sweep.setStrokeEnd_(0.0)
        self.sweep.setOpacity_(0.0)
        self.glow.setOpacity_(1.0)
        fade(self.root, CACurrentMediaTime(), 0.18, 0.0, 1.0)

    def hide(self) -> None:
        if not self.shown:
            return
        self.shown = False
        self.state = None
        now = CACurrentMediaTime()
        self.glow.removeAllAnimations()
        # Done: the green streak runs along the top, then the glow fades, then the pill does.
        streak = CABasicAnimation.animationWithKeyPath_("strokeEnd")
        streak.setFromValue_(0.0)
        streak.setToValue_(1.0)
        streak.setDuration_(0.35)
        streak.setFillMode_("forwards")
        streak.setRemovedOnCompletion_(False)
        self.sweep.setStrokeEnd_(1.0)
        self.sweep.setOpacity_(1.0)
        self.sweep.addAnimation_forKey_(streak, "streak")
        fade(self.glow, now + 0.35, 0.3, 1.0, 0.0)
        fade(self.sweep, now + 0.35, 0.3, 1.0, 0.0)
        fade(self.root, now + 0.7, 0.3, 1.0, 0.0)
