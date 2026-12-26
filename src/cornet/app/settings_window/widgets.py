"""The controls every Settings tab is built from (labels, checkboxes, popups, text fields), Stack (which places them top to bottom),
and the layout measures they share."""

import math

from AppKit import NSButton, NSColor, NSMakeRect, NSPopUpButton, NSSecureTextField, NSTextField, NSView

from cornet.app import fonts


WIDTH, HEIGHT = 700, 560
SIDEBAR_WIDTH = 180
PANEL_X, PANEL_Y = SIDEBAR_WIDTH, 52  # panels sit above the Save row
PANEL_W, PANEL_H = WIDTH - SIDEBAR_WIDTH, HEIGHT - PANEL_Y
MARGIN = 24                      # one margin on both sides of every panel, and above its first section
FULL_W = PANEL_W - 2 * MARGIN
GAP = 16                         # between two columns, and between a control and the button beside it
COL_W = (FULL_W - GAP) / 2       # two columns of this width ...
RIGHT_X = MARGIN + COL_W + GAP   # ... the second one starts here
CONTROL_H = 26                   # popups, text fields and buttons
CHECK_H = 20                     # checkboxes
ROW_GAP = 10                     # between rows inside a section
SECTION_GAP = 24                 # before each section header after the first
NUMBER_W = 120                   # a field for a number (seconds, a port)
PERMISSION_STATUS_W = 90        # "Not granted" / "Granted", right-aligned
HEADING_H = 38                  # a tab's page heading in the display serif, and the space under it
TAB_TITLES: dict[int, str] = {}  # id of a tab's view -> its heading (the view is made in core.py panel(), the layout reads it here)
BUTTON_INSET = 6                # a push button's bezel sits this far inside its frame: buttons start at MARGIN - 6 to line up


def label(text: str, x: float, y: float, w: float = 420, h: float = 20, size: float = 13,
          quiet: bool = False, weight: float = 0.0, display: bool = False) -> NSTextField:
    field = NSTextField.labelWithString_(text)
    field.setFrame_(NSMakeRect(x, y, w, h))
    field.setFont_(fonts.serif(size) if display else fonts.sans(size, "semibold" if weight >= 0.3 else "medium" if weight > 0 else "regular"))
    if quiet:  # captions and notes sit back from the controls they describe
        field.setTextColor_(NSColor.secondaryLabelColor())
    field.setUsesSingleLineMode_(False)
    field.setLineBreakMode_(0)  # wrap long text instead of cutting it off
    return field


def caption(text: str, x: float, y: float, w: float = COL_W) -> NSTextField:
    return label(text, x, y, w, 16, size=12, quiet=True)


def text_height(field: NSTextField, width: float, room: str = "") -> float:
    """The height `field` needs at this width for its text, or for `room` (the longest text it will show later) if that is taller."""
    def need(text: str) -> float:
        field.setStringValue_(text)
        return math.ceil(field.cell().cellSizeForBounds_(NSMakeRect(0, 0, width, 10_000)).height)
    current = str(field.stringValue())
    height = max(need(current), need(room) if room else 0)
    field.setStringValue_(current)
    return height


def checkbox(title: str, target=None, action: str | None = None) -> NSButton:
    box = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, CHECK_H))
    box.setButtonType_(3)  # checkbox
    box.setTitle_(title)
    if action:
        box.setTarget_(target)
        box.setAction_(action)
    return box


def push_button(title: str, target, action: str) -> NSButton:
    button = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, 90, CONTROL_H))
    button.setTitle_(title)
    button.setTarget_(target)
    button.setAction_(action)
    return button


def button_width(button: NSButton) -> float:
    return max(90, math.ceil(button.cell().cellSize().width) + 4)   # the title's room, never narrower than the others


def popup(titles=(), target=None, action: str | None = None) -> NSPopUpButton:
    menu = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, COL_W, CONTROL_H), False)
    menu.addItemsWithTitles_(list(titles))
    if action:
        menu.setTarget_(target)
        menu.setAction_(action)
    return menu


def text_field(placeholder: str = "") -> NSTextField:
    field = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, COL_W, CONTROL_H))
    field.setPlaceholderString_(placeholder)
    return field


def secure_field(placeholder: str = "") -> NSSecureTextField:
    """A field that shows dots for what is typed or pasted (a key)."""
    field = NSSecureTextField.alloc().initWithFrame_(NSMakeRect(0, 0, COL_W, CONTROL_H))
    field.setPlaceholderString_(placeholder)
    return field


class Stack:
    """Lays a tab out from the top down with one margin and one set of gaps, so no two rows can meet. `top` is the distance
    from the tab's top edge to the next free row; AppKit's y (from the bottom) is worked out when a control is placed."""

    def __init__(self, view: NSView):
        self.view, self.top, self.sections = view, MARGIN, 0
        self.title = TAB_TITLES.get(id(view))   # a tab with a page heading starts below it (core.py panel())
        if self.title:
            self.top = MARGIN + HEADING_H

    def place(self, control, h: float, x: float = MARGIN, w: float = FULL_W, down: float = 0):
        """Put `control` at this row (or `down` points lower), without moving on."""
        control.setFrame_(NSMakeRect(x, PANEL_H - self.top - down - h, w, h))
        self.view.addSubview_(control)
        return control

    def add(self, control, h: float, x: float = MARGIN, w: float = FULL_W, gap: float = ROW_GAP):
        self.place(control, h, x, w)
        self.top += h + gap
        return control

    def section(self, title: str, color=None) -> NSTextField:
        if not self.sections and title == self.title:   # the page heading already says it: the first section does not repeat it
            return label(title, 0, 0, FULL_W, 18, size=13, weight=0.3)
        if self.sections:
            self.top += SECTION_GAP - ROW_GAP
        self.sections += 1
        head = label(title, 0, 0, FULL_W, 18, size=13, weight=0.3)
        if color is not None:
            head.setTextColor_(color)
        return self.add(head, 18, gap=8)

    def text(self, text: str, size: float = 12, room: str = "", x: float = MARGIN, w: float = FULL_W, quiet: bool = True,
             gap: float = ROW_GAP) -> NSTextField:
        """Wrapped text, as tall as it (or `room`, the longest it will say) needs."""
        field = label(text, 0, 0, w, 20, size=size, quiet=quiet)
        return self.add(field, text_height(field, w, room), x, w, gap)

    def check(self, box: NSButton, note: str = "") -> NSButton:
        """A checkbox, with an optional quiet line under its title."""
        if not note:
            return self.add(box, CHECK_H)
        self.add(box, CHECK_H, gap=2)
        self.text(note, size=11, x=MARGIN + 20, w=FULL_W - 20)
        return box

    def fields(self, *columns) -> None:
        """Captioned controls side by side: (caption, control, x, width) each, the caption above its control."""
        for title, control, x, w in columns:
            self.place(caption(title, 0, 0, max(w, COL_W)), 16, x, max(w, COL_W))   # a narrow field keeps a column-wide caption
            self.place(control, CONTROL_H, x, w, down=20)
        self.top += 20 + CONTROL_H + ROW_GAP

    def buttons(self, *buttons, x: float = MARGIN - BUTTON_INSET) -> None:
        """Push buttons in a row from the left margin, each as wide as its title."""
        for button in buttons:
            w = button_width(button)
            self.place(button, CONTROL_H, x, w)
            x += w   # frames touch: the bezels end up 2 * BUTTON_INSET apart
        self.top += CONTROL_H + ROW_GAP

    def with_button(self, control, button, h: float = CONTROL_H) -> None:
        """A control filling the row, and a push button at its right end (Preview, Download, Test)."""
        w = button_width(button)
        right = PANEL_W - MARGIN + BUTTON_INSET
        self.place(button, CONTROL_H, right - w, w)
        self.place(control, h, MARGIN, right - w - GAP + BUTTON_INSET - MARGIN)
        self.top += max(h, CONTROL_H) + ROW_GAP
