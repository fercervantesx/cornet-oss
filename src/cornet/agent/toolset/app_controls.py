"""Tools that read and operate an app through its accessibility tree (references such as @s3f:e12), and find words on the screen."""

import functools
import io

from PIL import Image
from strands import tool

from cornet.agent import verbatim
from cornet.agent import exclusions, writing
from cornet.agent.toolset import common
from cornet.agent.toolset.common import qualified
from cornet.tools import ocr
from cornet.tools.desktop import DesktopError


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""
    excluded_app = functools.partial(common.excluded_app, cornet)
    unavailable = functools.partial(common.unavailable, cornet)

    @tool
    def scroll_to(ref: str) -> str:
        """Bring a control into view by its reference from read_app: exact, unlike scrolling by an amount. Use it for
        controls the list marks as outside the visible area, such as the rest of a long web page."""
        if (problem := unavailable()):
            return problem
        return cornet.observed("done", lambda: cornet.act_fn("scroll_to", {"ref": qualified(ref)}), key=("scroll_to", ref))

    @tool
    def choose_option(ref: str, option: str) -> str:
        """Choose an option in a dropdown (a combobox or select) by its reference from read_app and the option's text. Exact:
        use it instead of clicking through the list. Needs the user's confirmation."""
        if (problem := unavailable()):
            return problem
        return cornet.observed("done", lambda: cornet.act_fn("choose_option", {"ref": qualified(ref), "option": option}), key=("choose_option", ref, option))

    @tool
    def set_value(ref: str, value: str) -> str:
        """Set a slider, stepper or other value control by its reference from read_app: exact, unlike dragging. A slider's
        value is the number its listing shows (read_app writes it after the control, often between 0 and 1: 0 is the
        minimum and 1 the maximum). Set it, then read_app again to confirm. Needs the user's confirmation."""
        if (problem := unavailable()):
            return problem
        return cornet.observed("done", lambda: cornet.act_fn("set_value", {"ref": qualified(ref), "value": value}), key=("set_value", ref, value))

    @tool
    def read_app(app: str = "", region: str = "") -> str:
        """List the controls of an app's front window as text, one per line: a reference such as @s3f:e12, the
        kind of control, its name, its value and its state. app is the app's name (empty for the app in front).
        region is a reference from an earlier read, to read only that part of a large window."""
        if (problem := unavailable()):
            return problem
        if (refused := excluded_app(app)):
            return refused
        try:
            text = cornet.desk.snapshot(app or None, qualified(region) or None)
        except DesktopError as error:
            return f"could not read the app: {error}"
        cornet.acted_since_look = False   # reading the app is a way of checking what an action did
        cornet.stalled = 0                # and a new view of the controls ends a run of blind guesses
        return text

    @tool
    def read_text(app: str = "", region: str = "") -> str:
        """Read the words and numbers visible in an app's window as exact text, in reading order. Use it whenever the task
        needs what a page, document or dashboard says (figures, labels, names): it is exact, unlike reading pixels, and it
        works for web pages in browsers. app is empty for the app in front. region is a reference from read_app, to read
        only one part of a long page (scroll first if the content you need is not on screen)."""
        if (problem := unavailable()):
            return problem
        if (refused := excluded_app(app)):
            return refused
        try:
            cornet.untrusted = True
            return cornet.desk.text(app or None, qualified(region) or None)
        except DesktopError as error:
            return f"could not read the text: {error}"

    @tool
    def find_text(text: str) -> str:
        """Find where words are on the screen (OCR). Returns the exact coordinates, in the scale of the image, of each line
        that contains the text: a button label, a file name, a link. Click those coordinates with click: far more exact than
        aiming by eye. Use it for anything with a visible label that read_app does not list."""
        if cornet.screen is None:
            return "the screen cannot be searched here"
        try:
            jpeg = cornet.screen()
        except exclusions.AppShowing as hidden:
            return exclusions.REFUSE_LOOK.format(hidden.app)
        hits = ocr.find(jpeg, text)
        if not hits:
            return f"No line on the screen contains {text!r}. Check the spelling, scroll, or look at the screen again."
        width, height = Image.open(io.BytesIO(jpeg)).size
        scale = (1000, 1000) if cornet.profile.get("coord_space") == "norm1000" else (width, height)
        return "\n".join(f"{line!r} at x={round(x * scale[0])}, y={round(y * scale[1])}" for line, x, y in hits)

    @tool
    def find_menu(query: str = "", app: str = "") -> str:
        """Look up a command in an app's menu bar by name, for example 'bold' or 'export pdf'. Every Mac app keeps its
        commands there, so this works in apps you know nothing about. Returns menu paths with a reference each; press one
        with press_control. app is empty for the app in front. With no query it lists the commands."""
        if (problem := unavailable()):
            return problem
        if (refused := excluded_app(app)):
            return refused
        try:
            cornet.stalled = 0
            return cornet.desk.menus(query, app or None)
        except DesktopError as error:
            return f"could not read the menus: {error}"

    @tool
    def find_control(text: str = "", role: str = "", app: str = "") -> str:
        """Find controls by their text or kind (for example role button) in an app's window. Returns references and
        positions. Use it when read_app is too long to scan."""
        if (problem := unavailable()):
            return problem
        if (refused := excluded_app(app)):
            return refused
        try:
            return cornet.desk.find(role=role or None, text=text or None, app=app or None)
        except DesktopError as error:
            return f"could not search: {error}"

    @tool
    def press_control(ref: str) -> str:
        """Press a button, menu item, checkbox or other control by its reference from read_app. Exact, and the mouse
        does not move. Needs the user's confirmation."""
        if (problem := unavailable()):
            return problem
        return cornet.observed("done", lambda: cornet.act_fn("press_control", {"ref": qualified(ref)}), key=("press_control", ref))

    @tool
    def type_into(ref: str, text: str, prose: bool = False) -> str:
        """Type text into a text field by its reference from read_app. Set prose=true for writing of your own, as for
        type_text; leave it false for exact text. Needs the user's confirmation."""
        if (problem := unavailable()):
            return problem
        text = verbatim.exact(text, cornet.verbatim)   # as above: the dictated text, not a rewrite
        text = writing.clean(text) if prose and text != cornet.verbatim else text
        return cornet.observed("done", lambda: cornet.act_fn("type_into", {"ref": qualified(ref), "text": text}), key=("type_into", ref, text))

    return [scroll_to, choose_option, set_value, read_app, read_text, find_text, find_menu, find_control, press_control, type_into]
