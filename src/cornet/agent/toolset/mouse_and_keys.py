"""Tools that click, drag, type, press keys and scroll like a person would (pixel coordinates or a label)."""

from strands import tool

from cornet.agent import verbatim
from cornet.agent import writing
from cornet.agent.observe import focus_of
from cornet.agent.toolset.common import coords
from cornet.tools.desktop import Desktop


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def click(x: int, y: int) -> str:
        """Move the cursor to x, y in the image and click. Needs the user's confirmation."""
        return cornet.observed("clicked", lambda: cornet.act_fn("click", dict(zip("xy", coords(x, y)))),
                                key=("click", *coords(x, y)))

    @tool
    def click_label(text: str) -> str:
        """Click something you can name: a button, a field, a checkbox, a link, a menu item, or any visible word, by its label.
        Exact, and one step: it looks the label up in the app's controls first and in the words on the screen second, so you
        do not have to work out coordinates. Prefer it to click whenever the target has a name. Needs the user's confirmation."""
        return cornet.observed("clicked", lambda: cornet.act_fn("click_label", {"text": text}), key=("click_label", text.lower()))

    @tool
    def drag(x1: int, y1: int, x2: int, y2: int) -> str:
        """Press at x1, y1 in the image, drag in a straight line to x2, y2 and let go. Use it to draw a shape (a rectangle is a
        drag from one corner to the opposite corner, after choosing the shape tool), to move an item, to resize, or to move a
        slider. A shape drawn this way should be clearly visible: make each side at least about a tenth of the image's width
        and of its height, unless the user asked for something small. In a drawing app, choose the shape or arrow tool first, or the drag draws nothing. Needs the user's confirmation."""
        (a, b), (c, d) = coords(x1, y1), coords(x2, y2)
        return cornet.observed("dragged", lambda: cornet.act_fn("drag", {"x1": a, "y1": b, "x2": c, "y2": d}), key=("drag", a, b, c, d))

    @tool
    def double_click(x: int, y: int) -> str:
        """Move the cursor to x, y in the image and double-click. Use it to start editing text on a canvas, a slide or a
        design (a single click only selects the box), or to open a file. Needs the user's confirmation."""
        return cornet.observed("double-clicked", lambda: cornet.act_fn("double_click", dict(zip("xy", coords(x, y)))),
                                key=("double_click", *coords(x, y)))

    @tool
    def type_text(text: str, prose: bool = False) -> str:
        """Type text into the focused field. Set prose=true when you wrote the text yourself as ordinary writing (a message,
        reply, note, or a prompt for another program): it is then tidied by the writing rules. Leave it false for exact text:
        what the user dictated word for word, code, commands, paths, URLs, numbers. Needs the user's confirmation."""
        text = verbatim.exact(text, cornet.verbatim)   # what the person dictated is typed as dictated, whatever the model made of it
        text = writing.clean(text) if prose and text != cornet.verbatim else text
        role = cornet.desk.focused_role() if cornet.desk is not None else None
        if role in Desktop.NOT_EDITABLE and cornet.unfocused_typing != text:
            cornet.unfocused_typing = text   # said once; typing the same text again means it is meant (a canvas editor, say)
            return (f"Not typed: nothing that takes text has focus (focused: {role}). Typing now would only press keys on the page, "
                    "which can scroll it or trigger shortcuts. Click inside the field first, or use type_into with its reference.")
        return cornet.observed("typed", lambda: cornet.act_fn("type_text", {"text": text}), key=("type_text", text))

    @tool
    def press_key(key: str, modifiers: list[str] | None = None) -> str:
        """Press one key such as enter, tab, esc, backspace, space or a letter, optionally with modifiers
        from cmd, shift, alt, ctrl (saving is key s with modifiers cmd). Needs the user's confirmation."""
        mods = [m.lower() for m in modifiers or []]
        if key.lower() == "a" and "cmd" in mods and cornet.quiet_focus and cornet.desk is not None and focus_of(cornet.desk.where()) == cornet.quiet_focus:
            return (f"Not done: the last click did not move the keyboard focus ({cornet.quiet_focus}), so select all would take that field, "
                    "not the one you clicked. Use type_into with the field's reference, or find the field and click it again.")
        return cornet.observed("pressed", lambda: cornet.act_fn("press_key", {"key": key, "modifiers": modifiers or []}),
                                key=("press_key", key.lower(), tuple(sorted(m.lower() for m in modifiers or []))))

    @tool
    def scroll(amount: int = 0, x: int | None = None, y: int | None = None, to: str = "") -> str:
        """Scroll the pane at x, y in the image (the cursor moves there first; without x and y it scrolls whatever is under the cursor now,
        which is often the wrong pane: a sidebar and the content beside it scroll separately, so aim at the one you mean).
        Positive amounts scroll up, negative down; 10 is a small step, 50 about a screenful. To go to the very top or bottom of a list
        or page, do not count steps: pass to="top" or to="bottom" (amount is ignored). Needs the user's confirmation."""
        where = dict(zip("xy", coords(x, y))) if x is not None and y is not None else {}
        edge = to if to in ("top", "bottom") else ""
        return cornet.observed("scrolled", lambda: cornet.act_fn("scroll", {"amount": amount, "edge": edge, **where}),
                                key=("scroll", amount, edge, tuple(where.values())))

    return [click, click_label, drag, double_click, type_text, press_key, scroll]
