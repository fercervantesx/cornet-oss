"""Showing things on the screen: the pointer's flight (timed with the sentence about it), drawings, and the trail of where the
person's own pointer went while they talked."""

import time

from AppKit import NSScreen

from cornet import tracing
from cornet.loop.capture import cursor_monitor, to_points, to_screen_strokes


class PointingMixin:
    """The pointer and drawing layer for VoiceLoop (voice_loop.py)."""

    def fly(self, px: float, py: float, label: str) -> None:
        # The pointer starts its flight and the tool returns at once, so the sentence that follows is spoken while the pointer
        # is there. A second pointing that comes too soon waits until the first has been on show for a moment, so several in a
        # row are each seen and not just the last.
        started = self.state.get("say_started")
        if started is not None:   # the sentence just before this pointing: fly when it starts being heard, not before
            deadline = time.monotonic() + 20
            while not started.wait(0.05) and not self.interrupt.is_set() and time.monotonic() < deadline:
                pass
        with self.pointing:
            self.interrupt.wait(max(0.0, self.point_free[0] - time.monotonic()))
            landed = self.run_on_main(self.drawing.fly_to, px, py, label or "here") or 0.5
            self.point_free[0] = time.monotonic() + landed + 1.2

    def point(self, x: int, y: int, label: str = "") -> None:
        # The pointer flies on the overlay; the real cursor stays put. Without the overlay, nothing is shown.
        px, py = to_points(x, y, self.state["shown"], self.state["mon"], self.state["profile"])
        tracing.event("pointer", model=(x, y), screen_point=(round(px), round(py)), shown=self.state["shown"],
                      monitor={k: round(v) if isinstance(v, float) else v for k, v in self.state["mon"].items()})
        if self.drawing is not None:
            self.align_drawing_with_capture()
            self.fly(px, py, label)

    def draw(self, strokes: list) -> None:
        if self.drawing is None:
            return
        self.align_drawing_with_capture()
        self.run_on_main(self.drawing.draw, to_screen_strokes(strokes, self.state["shown"], self.state["mon"], self.state["profile"]))

    def clear(self) -> None:
        if self.drawing is not None:
            self.run_on_main(self.drawing.clear)

    def align_drawing_with_capture(self) -> None:
        # Screenshots come from the display under the mouse; keep the drawing layer on that same display.
        if self.drawing is not None:
            self.run_on_main(self.drawing.set_screen, self.state["mon"].get("index", 1))

    def screen_index_at(self, px: float, py: float) -> int:
        # The monitor number (as the drawing layer counts them) of the display holding a point in global top-left coordinates.
        screens = NSScreen.screens()
        cocoa_y = screens[0].frame().size.height - py
        for index, screen in enumerate(screens, start=1):
            f = screen.frame()
            if f.origin.x <= px < f.origin.x + f.size.width and f.origin.y <= cocoa_y < f.origin.y + f.size.height:
                return index
        return 1

    def point_screen(self, px: float, py: float, label: str = "") -> None:
        # The pointer flies to a spot given in screen points (an accessibility control's position), not image coordinates.
        tracing.event("pointer", control_point=(round(px), round(py)), display=self.screen_index_at(px, py))
        if self.drawing is not None:
            self.run_on_main(self.drawing.set_screen, self.screen_index_at(px, py))
            self.fly(px, py, label)

    def display_geometry(self, index: int) -> dict:
        """A display's top-left in global points (the space the pointer is reported in) and its size in points."""
        screens = NSScreen.screens()
        frame = screens[min(index, len(screens)) - 1].frame()
        primary = screens[0].frame().size.height
        return {"origin": (frame.origin.x, primary - (frame.origin.y + frame.size.height)), "size": (frame.size.width, frame.size.height)}

    def start_trail(self, settings: dict) -> None:
        self.state["trailing"] = False
        if self.drawing is not None and settings.get("pointer_trail", True) and not self.state["remote_on"]:
            self.run_on_main(self.drawing.start_trail)
            self.state["trailing"] = True

    def end_trail(self) -> None:
        """Stops recording the pointer once the person has finished speaking; process() uses it if the words point at something."""
        if self.state.get("trailing") and self.drawing is not None:
            self.state["trailing"] = False
            self.state["trail"] = {"samples": self.run_on_main(self.drawing.stop_trail), "monitor": cursor_monitor()}
