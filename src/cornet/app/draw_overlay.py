"""Full-screen transparent layer for drawings: smooth lines, arrowheads and text, faded out after a few seconds."""

import math
from cornet.app import accent, selfhide

from cornet.tools import inject

from AppKit import (
    NSBackingStoreBuffered,
    NSBezierPath,
    NSColor,
    NSFloatingWindowLevel,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSView,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from AppKit import NSEvent, NSObject, NSRunLoop, NSTimer, NSValue
from Foundation import NSRunLoopCommonModes
from Quartz import CABasicAnimation, CAKeyframeAnimation, CACurrentMediaTime, CALayer, CAShapeLayer, CATextLayer, CATransaction

POINTER_SIZE = 22
POINTER_COLOUR = (0.25, 0.55, 1.0)   # until the accent colour (app/accent.py, Settings > General) says otherwise
POINTER_TIP_ANGLE = math.pi / 2 + math.radians(30)  # direction of the tip; rotation turns it to face the way it flies
BUDDY_OFFSET = (18, -18)  # the resting dot sits just below and right of the real cursor
MORPH_SECONDS = 0.2
# Dot and pointer are both six points, so one shape can animate into the other.
POINTER_POINTS = [(-5.0, 8.66), (-3.78, -0.45), (-2.56, -9.56), (1.25, -2.17), (9.56, -2.56), (2.28, 3.05)]  # tailless arrowhead, tip 30 degrees to the left
DOT_POINTS = [(4 * math.cos(math.radians(angle)), 4 * math.sin(math.radians(angle))) for angle in range(0, 360, 60)]  # the triangle's tip points up in its own box; rotation turns it to face the way it flies
POINTER_OFFSET = (8, 12)  # the pointer lands beside the target, not on top of it, as Clicky does
POINTER_HOLD_SECONDS = 3  # the label stays this long after landing
POINTER_SAMPLES = 60
FLIGHT_KEYS = ("flight-out", "flight-back")   # one key each: with a shared key the return flight deleted the outbound one

STROKE = (1.0, 0.35, 0.2)  # one accent colour for everything drawn
LINE_WIDTH = 4
ARROW_LENGTH = 16
HOLD_SECONDS = 4  # drawings stay this long, then fade


def to_local(x: float, y: float, frame, primary_height: float) -> tuple[float, float]:
    """A point given in global screen points (top-left origin, the primary display's corner at 0,0) as a point inside the layer
    that covers `frame` (a display's Cocoa frame, bottom-left origin): its x, and its y measured up from that display's bottom.
    A second display sits at an offset from the primary, so the global numbers are only right for the primary display."""
    top_of_display = primary_height - (frame.origin.y + frame.size.height)   # the display's top edge, in global top-left y
    return x - frame.origin.x, frame.size.height - (y - top_of_display)


def cg(rgb):
    return NSColor.colorWithCalibratedRed_green_blue_alpha_(*rgb, 1.0).CGColor()


def smooth_path(points: list[tuple[float, float]], closed: bool) -> NSBezierPath:
    # Each interior point becomes a curve control point, and curves join at the midpoints between points.
    # That gives smooth bends instead of sharp corners.
    path = NSBezierPath.bezierPath()
    pts = points + [points[0]] if closed else list(points)
    if len(pts) < 2:
        return path
    path.moveToPoint_(pts[0])
    if len(pts) == 2:
        path.lineToPoint_(pts[1])
        return path

    def quad(start, control, end):
        # Quadratic curve written as the cubic NSBezierPath needs.
        c1 = (start[0] + 2 / 3 * (control[0] - start[0]), start[1] + 2 / 3 * (control[1] - start[1]))
        c2 = (end[0] + 2 / 3 * (control[0] - end[0]), end[1] + 2 / 3 * (control[1] - end[1]))
        path.curveToPoint_controlPoint1_controlPoint2_(end, c1, c2)

    current = pts[0]
    for i in range(1, len(pts) - 1):
        mid = ((pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
        quad(current, pts[i], mid)
        current = mid
    quad(current, pts[-1], pts[-1])
    return path


def arrowhead(tip: tuple[float, float], tail: tuple[float, float]) -> NSBezierPath:
    path = NSBezierPath.bezierPath()
    angle = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    for spread in (math.radians(150), math.radians(-150)):
        end = (tip[0] + ARROW_LENGTH * math.cos(angle + spread), tip[1] + ARROW_LENGTH * math.sin(angle + spread))
        path.moveToPoint_(tip)
        path.lineToPoint_(end)
    return path


class DrawOverlay:
    def __init__(self):
        frame = NSScreen.screens()[0].frame()  # primary display; drawings use the same screen as captures
        self.height = frame.size.height
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            frame,
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setReleasedWhenClosed_(False)   # Python owns it
        self.panel.setLevel_(NSFloatingWindowLevel)
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(NSColor.clearColor())
        self.panel.setHasShadow_(False)
        self.panel.setIgnoresMouseEvents_(True)
        selfhide.register(self.panel)  # NSWindowSharingNone: screenshots leave Cornet's own windows out  # drawings never block clicks
        self.panel.setCollectionBehavior_(1 | 256)  # join all spaces, show over full-screen apps
        view = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, frame.size.width, frame.size.height))
        view.setWantsLayer_(True)
        self.root = view.layer()
        self.panel.setContentView_(view)
        self.panel.orderFrontRegardless()
        self.monitor = 1  # the NSScreen index (1-based) the drawing layer currently covers
        self.drawing = CALayer.layer()
        self.drawing.setFrame_(((0, 0), (frame.size.width, frame.size.height)))
        self.root.addSublayer_(self.drawing)

        self.pointer = CAShapeLayer.layer()  # the buddy: a dot at rest, a pointer while pointing
        self.pointer.setBounds_(((0, 0), (POINTER_SIZE, POINTER_SIZE)))
        self.pointer.setPath_(shape_path(DOT_POINTS).CGPath())
        self.pointer.setFillColor_(cg(POINTER_COLOUR))
        self.pointer.setStrokeColor_(cg(POINTER_COLOUR))
        self.pointer.setLineWidth_(2)
        self.pointer.setLineJoin_("round")
        self.pointer.setPosition_(self.follow_point())
        self.root.addSublayer_(self.pointer)
        self.resting_is_dot = True
        self.samples, self.visual, self.recording, self.trail_t0, self.trail_shown = [], [], False, 0.0, False
        self.trail_layers = []
        for _ in range(self.TRAIL_PIECES):   # the glow is a run of short pieces, each fainter than the one after it
            piece = CAShapeLayer.layer()
            piece.setFillColor_(None)
            piece.setStrokeColor_(cg(POINTER_COLOUR))
            piece.setLineCap_("round")
            piece.setLineJoin_("round")
            piece.setShadowColor_(cg(POINTER_COLOUR))
            piece.setShadowRadius_(7)
            piece.setShadowOpacity_(0.9)
            piece.setShadowOffset_((0, 0))
            piece.setOpacity_(0.0)
            self.root.insertSublayer_below_(piece, self.pointer)
            self.trail_layers.append(piece)

        accent.listen(self.set_accent)   # the dot and the trail take the colour chosen in Settings, now and whenever it changes

        # Re-positions the dot every frame, unless it is busy flying.
        self.busy_until = 0.0
        self.ticker = BuddyTicker.alloc().init()
        self.ticker.callback = self.follow_cursor
        # Added in the common run-loop modes so it keeps running during Space swipes and other gestures;
        # a timer in the default mode pauses while those are in progress, which left the dot stuck.
        follow_timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(1 / 60, self.ticker, "tick:", None, True)
        NSRunLoop.mainRunLoop().addTimer_forMode_(follow_timer, NSRunLoopCommonModes)
        self.follow_timer = follow_timer

        self.pointer_bubble = CALayer.layer()
        self.pointer_bubble.setBackgroundColor_(cg((0.1, 0.1, 0.12)))
        self.pointer_bubble.setCornerRadius_(8)
        self.pointer_bubble.setOpacity_(0.0)
        self.root.addSublayer_(self.pointer_bubble)
        self.pointer_label = CATextLayer.layer()
        self.pointer_label.setFontSize_(13)
        self.pointer_label.setForegroundColor_(cg((1.0, 1.0, 1.0)))
        self.pointer_label.setAlignmentMode_("center")
        self.pointer_label.setContentsScale_(2.0)
        self.pointer_label.setOpacity_(0.0)
        self.root.addSublayer_(self.pointer_label)

    def set_screen(self, index: int) -> None:
        # Screenshots use the display under the mouse, so the drawing layer must move with them or
        # points and strokes would appear scaled and offset on the wrong display.
        screens = NSScreen.screens()
        frame = screens[min(index, len(screens)) - 1].frame()
        current = self.panel.frame()
        if self.monitor == index and current.size.width == frame.size.width \
                and current.size.height == frame.size.height \
                and current.origin.x == frame.origin.x and current.origin.y == frame.origin.y:
            return
        self.monitor = index
        self.panel.setFrame_display_(frame, False)
        self.height = frame.size.height
        self.drawing.setFrame_(((0, 0), (frame.size.width, frame.size.height)))

    def local(self, x: float, y: float) -> tuple[float, float]:
        screens = NSScreen.screens()
        return to_local(x, y, self.panel.frame(), screens[0].frame().size.height if screens else self.height)

    def clear(self) -> None:
        for layer in list(self.drawing.sublayers() or []):
            layer.removeFromSuperlayer()

    def draw(self, strokes: list[dict]) -> None:
        # Points arrive already in screen points, top-left origin. Layers use bottom-left, so y is flipped.
        self.clear()
        group = CALayer.layer()
        group.setFrame_(self.drawing.bounds())
        for stroke in strokes:
            if "text" in stroke:
                x, y = self.local(*stroke["at"])
                layer = CATextLayer.layer()
                layer.setString_(stroke["text"])
                layer.setFontSize_(18)
                layer.setForegroundColor_(cg(STROKE))
                layer.setContentsScale_(2.0)
                layer.setAlignmentMode_("center")
                layer.setFrame_(((x - 14, y - 14), (28, 28)))
                group.addSublayer_(layer)
                continue
            pts = [self.local(x, y) for x, y in stroke["points"]]
            shape = CAShapeLayer.layer()
            shape.setFillColor_(None)
            shape.setStrokeColor_(cg(STROKE))
            shape.setLineWidth_(LINE_WIDTH)
            shape.setLineCap_("round")
            shape.setLineJoin_("round")
            shape.setShadowColor_(cg(STROKE))
            shape.setShadowRadius_(4)
            shape.setShadowOpacity_(0.6)
            shape.setShadowOffset_((0, 0))
            path = smooth_path(pts, stroke.get("closed", False))
            if stroke.get("arrow_end") and len(pts) >= 2:
                path.appendBezierPath_(arrowhead(pts[-1], pts[-2]))
            shape.setPath_(path.CGPath())
            group.addSublayer_(shape)
        self.drawing.addSublayer_(group)
        self.fade_later(group)

    def follow_point(self) -> tuple[float, float]:
        mouse = NSEvent.mouseLocation()
        return (mouse.x + BUDDY_OFFSET[0], mouse.y + BUDDY_OFFSET[1])

    def set_accent(self, rgb) -> None:
        """The colour of the dot and of its trail."""
        colour = cg(rgb)
        self.pointer.setFillColor_(colour)
        self.pointer.setStrokeColor_(colour)
        for piece in self.trail_layers:
            piece.setStrokeColor_(colour)
            piece.setShadowColor_(colour)

    # --- the trail: where the pointer went while the person talked (pointer_trail.py), drawn as a glow that fades behind the dot ---

    TRAIL_SECONDS = 1.4
    TRAIL_PIECES = 22

    def start_trail(self) -> None:
        """Begin recording the pointer (and drawing its trail)."""
        self.samples, self.recording, self.trail_t0 = [], True, CACurrentMediaTime()

    def stop_trail(self) -> list:
        """Stop recording; returns the samples as (seconds, x, y) in screen points, top-left origin. The drawn glow fades out by itself."""
        self.recording = False
        taken, self.samples = self.samples, []
        return taken

    def sample_trail(self) -> None:
        now = CACurrentMediaTime()
        if self.recording:
            x, y = inject.cursor_position()
            last = self.visual[-1] if self.visual else None
            if last is None or abs(last[1] - x) + abs(last[2] - y) >= 2:
                self.visual.append((now, x, y))
                self.samples.append((now - self.trail_t0, x, y))
        self.visual = [p for p in self.visual if now - p[0] <= self.TRAIL_SECONDS]
        if len(self.visual) < 2 and not self.trail_shown:
            return
        CATransaction.begin()
        CATransaction.setDisableActions_(True)
        pieces = self.trail_layers
        if len(self.visual) < 2:
            for layer in pieces:
                layer.setOpacity_(0.0)
            self.trail_shown = False
        else:
            size = max(2, len(self.visual) // len(pieces) + 1)
            for i, layer in enumerate(pieces):
                chunk = self.visual[i * (size - 1): i * (size - 1) + size]
                if len(chunk) < 2:
                    layer.setOpacity_(0.0)
                    continue
                path = NSBezierPath.bezierPath()
                path.moveToPoint_(self.local(chunk[0][1], chunk[0][2]))
                for _, px, py in chunk[1:]:
                    path.lineToPoint_(self.local(px, py))
                layer.setPath_(path.CGPath())
                age = (now - chunk[-1][0]) / self.TRAIL_SECONDS
                layer.setOpacity_(max(0.0, (1 - age)) ** 1.4 * 0.95)
                layer.setLineWidth_(2.0 + 4.0 * max(0.0, 1 - age))
            self.trail_shown = True
        CATransaction.commit()

    def follow_cursor(self) -> None:
        self.sample_trail()
        if CACurrentMediaTime() < self.busy_until:
            return
        for key in FLIGHT_KEYS:   # flights are held after they finish (so the dot does not snap home); let go of them now
            self.pointer.removeAnimationForKey_(key)
        CATransaction.begin()
        CATransaction.setDisableActions_(True)
        self.pointer.setPosition_(self.follow_point())
        CATransaction.commit()

    def morph(self, points: list, begin: float, seconds: float, to_pointer: bool) -> None:
        # Animates the path between the dot and the pointer shape.
        target_path = shape_path(POINTER_POINTS if to_pointer else DOT_POINTS).CGPath()
        anim = CABasicAnimation.animationWithKeyPath_("path")
        anim.setFromValue_(self.pointer.path())
        anim.setToValue_(target_path)
        anim.setBeginTime_(begin)
        anim.setDuration_(seconds)
        # The return morph must not apply before its start, or it would hide the outgoing one.
        anim.setFillMode_("both" if to_pointer else "forwards")
        anim.setRemovedOnCompletion_(False)
        self.pointer.setPath_(target_path)
        # Separate keys: the return morph is added in the same call, and would otherwise replace this one.
        self.pointer.addAnimation_forKey_(anim, "morph-to-pointer" if to_pointer else "morph-to-dot")
        self.resting_is_dot = not to_pointer

    def fly(self, start, end, begin: float, duration: float, aim_along_path: bool, key: str = "flight-out") -> None:
        # Moves the buddy along a curve from start to end. The curve arcs upwards, like Clicky's flight.
        distance = math.hypot(end[0] - start[0], end[1] - start[1])
        lift = min(distance * 0.2, 80)
        control = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + lift)
        positions, angles, times = [], [], []
        for index in range(POINTER_SAMPLES + 1):
            fraction = index / POINTER_SAMPLES
            eased = fraction ** 2 * (3 - 2 * fraction)  # smoothstep: slow start and end
            point = quadratic_point(start, control, end, eased)
            ahead = quadratic_point(start, control, end, min(eased + 0.01, 1.0))
            positions.append(NSValue.valueWithPoint_(point))
            times.append(fraction)
            # Turn to face the direction of travel, then ease back to the resting tilt (0) so it always settles
            # at the same angle, whichever way it arrived.
            travel_angle = math.atan2(ahead[1] - point[1], ahead[0] - point[0]) - POINTER_TIP_ANGLE
            settle = smoothstep(max(0.0, (fraction - 0.7) / 0.3))
            angles.append(math.atan2(math.sin(travel_angle), math.cos(travel_angle)) * (1 - settle))

        self.pointer.removeAnimationForKey_(key)
        flight = CAKeyframeAnimation.animationWithKeyPath_("position")
        flight.setValues_(positions)
        flight.setKeyTimes_(times)
        flight.setCalculationMode_("linear")
        flight.setBeginTime_(begin)
        flight.setDuration_(duration)
        # The outbound flight is held on the target until the return starts; the return does not apply before it begins (it would
        # override the outbound one). follow_cursor removes both when the pointing is over, so the dot can follow the mouse again.
        outbound = key == "flight-out"
        flight.setFillMode_("both" if outbound else "forwards")
        flight.setRemovedOnCompletion_(False)
        self.pointer.addAnimation_forKey_(flight, key)
        self.pointer.setPosition_(end)
        if aim_along_path:
            turn = CAKeyframeAnimation.animationWithKeyPath_("transform.rotation.z")
            turn.setValues_(angles)
            turn.setKeyTimes_(times)
            turn.setBeginTime_(begin)
            turn.setDuration_(duration)
            # Forwards only: before its flight starts, the previous settle angle still applies, not this flight's start.
            turn.setFillMode_("forwards")
            turn.setRemovedOnCompletion_(False)
            # One key per flight, so the return flight does not replace the outgoing rotation.
            self.pointer.addAnimation_forKey_(turn, f"turn-{begin:.3f}")

    def fly_to(self, target_x: float, target_y: float, label: str) -> None:
        # Target arrives in screen points with a top-left origin; layers use bottom-left, so y is flipped.
        # The buddy morphs into a pointer, flies to the target and shows the label, then flies back and
        # becomes a dot again. The real cursor does not move.
        now = CACurrentMediaTime()
        shown = self.pointer.presentationLayer() or self.pointer   # where the dot is on screen now, even mid-flight
        start = (shown.position().x, shown.position().y)
        target = self.local(target_x, target_y)  # the tip lands exactly on the target: no offset
        out_duration = flight_duration(start, target)
        hold_begin = now + MORPH_SECONDS + out_duration
        back_begin = hold_begin + POINTER_HOLD_SECONDS
        home = self.follow_point()
        back_duration = flight_duration(target, home)
        self.busy_until = back_begin + back_duration

        self.morph(POINTER_POINTS, now, MORPH_SECONDS, to_pointer=True)
        for key in FLIGHT_KEYS:   # a pointing still under way is replaced by this one
            self.pointer.removeAnimationForKey_(key)
        self.fly(start, target, now + MORPH_SECONDS, out_duration, aim_along_path=True, key="flight-out")
        self.fly(target, home, back_begin, back_duration, aim_along_path=True, key="flight-back")
        self.morph(DOT_POINTS, back_begin + back_duration, MORPH_SECONDS, to_pointer=False)

        bubble_width, bubble_height = max(60, 8 * len(label) + 20), 24
        bubble_origin = (target[0] + 14, target[1] - bubble_height / 2)
        self.pointer_bubble.setFrame_(((bubble_origin[0], bubble_origin[1]), (bubble_width, bubble_height)))
        self.pointer_label.setString_(label)
        # Text sits in the middle of the bubble; 16 points is one line of 13-point text.
        self.pointer_label.setFrame_(((bubble_origin[0], bubble_origin[1] + (bubble_height - 16) / 2),
                                      (bubble_width, 16)))
        self.pointer_bubble.removeAllAnimations()
        self.pointer_label.removeAllAnimations()
        if not label:   # a pointer with nothing to say (a click shown in the background): no empty bubble
            return MORPH_SECONDS + out_duration
        fade(self.pointer_bubble, hold_begin, 0.15, 0.0, 1.0)
        fade(self.pointer_bubble, back_begin, 0.4, 1.0, 0.0)
        fade(self.pointer_label, hold_begin, 0.15, 0.0, 1.0)
        fade(self.pointer_label, back_begin, 0.4, 1.0, 0.0)
        return MORPH_SECONDS + out_duration   # seconds until the pointer has landed

    def fade_later(self, group: CALayer) -> None:
        # Starts the fade now, after the hold. Drawings are replaced by the next draw() or clear().
        fade = CABasicAnimation.animationWithKeyPath_("opacity")
        fade.setFromValue_(1.0)
        fade.setToValue_(0.0)
        fade.setBeginTime_(CACurrentMediaTime() + HOLD_SECONDS)
        fade.setDuration_(0.6)
        fade.setFillMode_("forwards")
        fade.setRemovedOnCompletion_(False)
        group.addAnimation_forKey_(fade, "fade")


def quadratic_point(start, control, end, t: float) -> tuple[float, float]:
    # Point on a quadratic Bezier curve at t, from 0 to 1.
    inverse = 1 - t
    return (inverse * inverse * start[0] + 2 * inverse * t * control[0] + t * t * end[0],
            inverse * inverse * start[1] + 2 * inverse * t * control[1] + t * t * end[1])


def shape_path(points: list) -> NSBezierPath:
    # A closed shape from points relative to the middle of the buddy's box.
    centre = POINTER_SIZE / 2
    path = NSBezierPath.bezierPath()
    path.moveToPoint_((points[0][0] + centre, points[0][1] + centre))
    for x, y in points[1:]:
        path.lineToPoint_((x + centre, y + centre))
    path.closePath()
    return path


def smoothstep(fraction: float) -> float:
    return fraction * fraction * (3 - 2 * fraction)


def flight_duration(start, end) -> float:
    # Longer flights take longer, within Clicky's bounds of 0.6 to 1.4 seconds.
    return min(max(math.hypot(end[0] - start[0], end[1] - start[1]) / 800, 0.6), 1.4)


class BuddyTicker(NSObject):
    callback = None

    def tick_(self, timer):
        self.callback()


def fade(layer: CALayer, start: float, duration: float, from_value: float, to_value: float) -> None:
    anim = CABasicAnimation.animationWithKeyPath_("opacity")
    anim.setFromValue_(from_value)
    anim.setToValue_(to_value)
    anim.setBeginTime_(start)
    anim.setDuration_(duration)
    anim.setFillMode_("both")  # shows from_value during any delay, then to_value once finished
    anim.setRemovedOnCompletion_(False)
    layer.setOpacity_(to_value)
    layer.addAnimation_forKey_(anim, "fade")

