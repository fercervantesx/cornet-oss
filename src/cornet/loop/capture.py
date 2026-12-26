"""Screenshots and what goes with them to the model (the front app's controls, a note on the region and the coordinate scale), and
mapping the model's coordinates back to points on the screen."""

import io
import os

import Quartz as Q
import mss
from AppKit import NSEvent, NSScreen
from PIL import Image

from cornet.app import selfhide
from cornet.app.permissions import screen_problem
from cornet.errors import PermissionNeeded
from cornet.remote.display import DISPLAY
from cornet.tools.desktop import Desktop, DesktopError


def cursor_monitor() -> int:
    # The mss monitor index (1-based) of the display under the mouse; the primary display is 1.
    mouse = NSEvent.mouseLocation()
    for index, screen in enumerate(NSScreen.screens(), start=1):
        frame = screen.frame()
        if frame.origin.x <= mouse.x < frame.origin.x + frame.size.width and \
                frame.origin.y <= mouse.y < frame.origin.y + frame.size.height:
            return index
    return 1


def capture(monitor: int | None = None) -> tuple[Image.Image, dict]:
    # Without Screen Recording access the screenshot would show only the desktop, so refuse instead.
    if screen_problem():
        raise PermissionNeeded("screen", screen_problem())
    if not DISPLAY.ensure_awake():
        raise RuntimeError("this Mac has no active display: if it is asleep, wake or unlock it; a Mac mini with no monitor "
                           "needs one attached (an HDMI dummy plug works)")
    monitor = cursor_monitor() if monitor is None else monitor
    with mss.mss() as sct:
        monitor = max(1, min(monitor, len(sct.monitors) - 1))   # macOS and mss can disagree as displays come and go
        mon = dict(sct.monitors[monitor], index=monitor)
        shot = selfhide.grab(mon["left"], mon["top"], mon["width"], mon["height"]) if selfhide.enabled else sct.grab(mon)
    DISPLAY.used()   # a display Cornet woke goes back to sleep once it has been quiet for a while
    return Image.frombytes("RGB", shot.size, shot.rgb), mon


MIN_WINDOW = 100          # points: a window smaller than this (a palette, a stray panel) is not the one the work is in
SCREEN_TEXT_CHARS = 2500   # how much of the window's exact text rides along with the first screenshot of a request
CONTROLS_LINES = int(os.environ.get("CORNET_CONTROLS_LINES") or 200)   # the front app's controls handed to the model with each screenshot; read_app reads more (the variable is for evals)


def max_edge(profile: dict) -> int:
    """The longest side of a screenshot sent to the model; the profile's, unless an eval sets CORNET_MAX_EDGE to try a smaller one."""
    try:
        return min(int(os.environ["CORNET_MAX_EDGE"]), profile["max_edge"])
    except (KeyError, ValueError):
        return profile["max_edge"]


def front_app_name() -> str | None:
    # The app the user is working in: the topmost ordinary window that is not Cornet's own (Cornet's cards and overlays
    # can be active while the user is still working in another app).
    windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements,
                                           Q.kCGNullWindowID)
    for window in windows or []:
        if window.get("kCGWindowLayer") == 0 and window.get("kCGWindowOwnerPID") != os.getpid() \
                and window.get("kCGWindowAlpha", 1) > 0:
            return window.get("kCGWindowOwnerName")
    return None


def controls_note(desk: Desktop | None, app: str | None = None, menus: bool = False) -> str:
    """The controls of the front app, as text for the model to act on. Empty when there is nothing to offer."""
    if desk is None or not desk.available():
        return ""
    name = app or front_app_name()
    if not name:
        return ""
    try:
        text = desk.snapshot(name, max_lines=CONTROLS_LINES)
    except DesktopError:
        return ""   # an app with no readable window: the screenshot still works
    outline = words = ""
    if menus:   # once per request: what the app can do (its menu bar) and what its window says, exactly
        try:
            outline = desk.outline(name)
        except DesktopError:
            pass
        try:
            words = "\n".join(desk.text(name, limit=80).splitlines()[1:])[:SCREEN_TEXT_CHARS]
        except DesktopError:
            pass
    return (f"\n\nControls of the front app, for press_control and type_into (read_app refreshes them):\n{text}"
            + (f"\n\nMenus of {name} (first items of each; find_menu looks up any command and gives its reference):\n{outline}" if outline else "")
            + (f"\n\nText visible in the window, exact (read_text reads more or other parts):\n{words}" if words else ""))


def region_note(last_rect, screen: tuple[float, float] | None = None) -> str:
    """Where the picture the model sees sits on the whole screen, when it is only a region of it (a drag in type mode). The model
    then knows what it cannot see and how big the screen is; its coordinates stay those of the picture."""
    if not last_rect:
        return ""
    (x, y, w, h), index = last_rect
    sw, sh = screen or (points_width(index), NSScreen.screens()[min(index, len(NSScreen.screens())) - 1].frame().size.height)
    if w >= sw * 0.98 and h >= sh * 0.98:
        return ""   # the whole screen: nothing to add
    horizontal = "left" if x + w / 2 < sw / 3 else "right" if x + w / 2 > 2 * sw / 3 else "middle"
    vertical = "top" if y + h / 2 < sh / 3 else "bottom" if y + h / 2 > 2 * sh / 3 else "middle"
    return (f"\n(This picture is only a region of the screen: {w:.0f}x{h:.0f} points, {x:.0f} from the left and {y:.0f} from the top "
            f"of a {sw:.0f}x{sh:.0f}-point display (about {100 * w * h / (sw * sh):.0f}% of it, toward the {vertical} {horizontal}). "
            "Everything outside it, such as the menu bar and the Dock, is not shown.)")


def points_width(screen_index: int) -> float:
    # A display's width in points (mss sees pixels, which differ by the Retina factor).
    screens = NSScreen.screens()
    return screens[min(screen_index, len(screens)) - 1].frame().size.width


def front_window_rect(index: int) -> tuple | None:
    """The topmost window that is not Cornet's, as x, y, w, h in points inside display `index` (top-left origin), cut to the display. None when no
    window of a usable size is on it."""
    screens = NSScreen.screens()
    frame = screens[min(index, len(screens)) - 1].frame()
    left_of, top_of = frame.origin.x, screens[0].frame().size.height - (frame.origin.y + frame.size.height)   # the display's top-left in global points
    windows = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID)
    for window in windows or []:
        if window.get("kCGWindowLayer") != 0 or window.get("kCGWindowOwnerPID") == os.getpid() or window.get("kCGWindowAlpha", 1) <= 0:
            continue
        box = window["kCGWindowBounds"]
        left, top = max(box["X"] - left_of, 0), max(box["Y"] - top_of, 0)
        right, bottom = min(box["X"] + box["Width"] - left_of, frame.size.width), min(box["Y"] + box["Height"] - top_of, frame.size.height)
        if right - left >= MIN_WINDOW and bottom - top >= MIN_WINDOW:
            return left, top, right - left, bottom - top
    return None


def widened(rect: tuple, index: int) -> tuple:
    """The region a person framed, grown to take in the whole front window: after the first look the agent must see what an action did even when the
    work has moved to another app, and a crop made for the first picture no longer shows it."""
    window = front_window_rect(index)
    if window is None:
        return rect
    x, y = min(rect[0], window[0]), min(rect[1], window[1])
    return x, y, max(rect[0] + rect[2], window[0] + window[2]) - x, max(rect[1] + rect[3], window[1] + window[3]) - y


def capture_region(rect: tuple, screen_index: int) -> tuple[Image.Image, dict]:
    # A screenshot of just a region: rect is x, y, w, h in points inside that display, top-left origin.
    # The returned mon frames the crop itself, so pointing and drawing keep working inside it.
    if screen_problem():
        raise PermissionNeeded("screen", screen_problem())
    with mss.mss() as sct:
        mon = dict(sct.monitors[min(screen_index, len(sct.monitors) - 1)], index=screen_index)
    scale = mon["width"] / points_width(screen_index)
    left, top = mon["left"] + rect[0] * scale, mon["top"] + rect[1] * scale
    width, height = rect[2] * scale, rect[3] * scale
    area = {"left": round(left), "top": round(top), "width": max(1, round(width)), "height": max(1, round(height))}
    if selfhide.enabled:
        shot = selfhide.grab(area["left"], area["top"], area["width"], area["height"])
    else:
        with mss.mss() as sct:
            shot = sct.grab(area)
    crop = {"left": left, "top": top, "width": width, "height": height, "index": screen_index, "scale": scale}
    return Image.frombytes("RGB", shot.size, shot.rgb), crop


def image_note(shown: tuple[int, int], profile: dict) -> str:
    # Tells the model the size of the image it sees and the scale its coordinates must use.
    if profile["coord_space"] == "norm1000":
        scale = "Give point and click coordinates on a 0 to 1000 scale across the image (0,0 top-left, 1000,1000 bottom-right)."
    else:
        scale = "Give point and click coordinates in pixels of this image (0,0 top-left)."
    return f"(The image is {shown[0]}x{shown[1]} pixels. {scale})"


def encode(img: Image.Image, max_edge: int) -> tuple[bytes, tuple[int, int]]:
    img.thumbnail((max_edge, max_edge))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue(), img.size


def to_points(x: float, y: float, shown: tuple[int, int], mon: dict, profile: dict) -> tuple[float, float]:
    # Map the model's coordinates to macOS points (global, top-left origin).
    sw, sh = shown
    if profile["coord_space"] == "norm1000":
        x, y = x / 1000 * sw, y / 1000 * sh
    elif profile["coord_space"] == "norm1":
        x, y = x * sw, y * sh
    # abs_resized: already pixels of the shown image
    px, py = x * mon["width"] / sw, y * mon["height"] / sh  # back to capture pixels
    # Retina factor: 2 on a 2x display, 1 otherwise. A region carries the display's factor itself: its own width says nothing about it.
    scale = mon.get("scale") or mon["width"] / points_width(mon.get("index", 1))
    return mon["left"] / scale + px / scale, mon["top"] / scale + py / scale


def to_screen_strokes(strokes: list, shown: tuple[int, int], mon: dict, profile: dict) -> list:
    # Convert the agent's image coordinates to screen points, for the drawing layer.
    out = []
    for stroke in strokes:
        if "text" in stroke:
            x, y = to_points(*stroke["at"], shown, mon, profile)
            out.append({"text": str(stroke["text"]), "at": (x, y)})
        else:
            pts = [to_points(x, y, shown, mon, profile) for x, y in stroke["points"]]
            out.append({"points": pts, "closed": stroke.get("closed", False),
                        "arrow_end": stroke.get("arrow_end", False)})
    return out
