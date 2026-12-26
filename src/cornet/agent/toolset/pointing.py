"""Tools that show the person something on the screen without touching any app: the pointer and drawings."""

import functools
import time

from strands import tool

from cornet.agent import observe
from cornet.agent.toolset import common
from cornet.agent.toolset.common import coords, qualified
from cornet.tools.desktop import DesktopError


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""
    unavailable = functools.partial(common.unavailable, cornet)

    @tool
    def point(x: int, y: int, label: str = "", say: str = "", language: str = "") -> str:
        """Point at x, y in the image you were given. A blue pointer flies there and shows the short label.
        Does not click and does not move the mouse. say is an optional sentence to speak about it: it starts first and the pointer
        flies while it is heard (language: en or es)."""
        target = coords(x, y)
        if say:
            cornet._tell(say, language)
        cornet.point_fn(*target, label)
        cornet.pointed += 1
        return "pointed"

    @tool
    def draw(strokes: list[dict]) -> str:
        """Paint a temporary overlay on the user's screen to point things out to them. It never draws inside an app and leaves
        nothing behind: to draw a shape in a drawing app, pick the app's tool and use drag. strokes is a list of:
        a line {"points": [[x, y], ...]} drawn as a smooth curve (add "arrow_end": true for an arrowhead at the
        last point, or "closed": true to loop back to the first point, for squares or circles), or
        text {"text": "1", "at": [x, y]}. Coordinates use the scale stated in the note that comes with each image."""
        cornet.draw_fn(strokes)
        return "drawn"

    @tool
    def clear_drawings() -> str:
        """Remove everything drawn on the screen."""
        cornet.clear_fn()
        return "cleared"

    @tool
    def point_label(text: str, label: str = "", say: str = "", language: str = "") -> str:
        """Point at something you can name: a button, field, link, menu item or any visible word, by its label. The pointer
        lands exactly on it: it is looked up in the app's controls first and in the words on the screen second, like
        click_label, so there are no coordinates to guess. Prefer it to point whenever the target has a name. Does not click.
        say is an optional sentence to speak about it: it starts first and the pointer flies while it is heard (language: en or es)."""
        spot = cornet.locate_fn(text)
        if spot is None:   # nothing is said about something that cannot be shown
            return f"Nothing on the screen is labelled {text!r}: check the spelling, scroll, or use point_at with a reference."
        if say:
            cornet._tell(say, language)
        cornet.point_screen(spot[0], spot[1], label or spot[2])
        cornet.pointed += 1
        return "pointed"

    @tool
    def point_at(ref: str, label: str = "", say: str = "", language: str = "") -> str:
        """Point at a control by its reference from read_app: the pointer lands exactly on it. Does not click.
        say is an optional sentence to speak about it: it starts first and the pointer flies while it is heard (language: en or es)."""
        if (problem := unavailable()):
            return problem
        try:
            x, y, width, height = cornet.desk.bounds(qualified(ref))
            if not cornet.desk.on_screen(x + width / 2, y + height / 2):   # below the fold: its position is off the screen
                cornet.desk.scroll_to(qualified(ref))
                time.sleep(observe.SETTLE)   # read at call time: the one setting observed() uses too
                x, y, width, height = cornet.desk.bounds(qualified(ref))
                if not cornet.desk.on_screen(x + width / 2, y + height / 2):
                    return "That control is outside the visible area and could not be scrolled into view: scroll the page, then try again."
        except DesktopError as error:
            return f"could not find that control: {error}"
        if say:
            cornet._tell(say, language)
        cornet.point_screen(x + width / 2, y + height / 2, label or cornet.desk.describe(ref))
        cornet.pointed += 1
        return "pointed"

    return [point, draw, clear_drawings, point_label, point_at]
