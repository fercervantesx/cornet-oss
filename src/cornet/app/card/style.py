"""How the card looks: its measures, colours and the intro line, and the text styles of a turn, a plan and a hint.

The card is a pane of Liquid Glass (macOS 26), like a notification: what sits on it uses the system's semantic colours and fills and the
system font, so it reads in light and dark mode, with Increase Contrast, and over any wallpaper. The one accent is the person's own (System
Settings), kept for the one thing that is on: a finished step, an attached selection."""

from AppKit import (NSAttributedString, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName, NSMutableParagraphStyle,
    NSWorkspace)
from Quartz import CGColorCreateGenericGray


EDGE = 3             # selection rectangle stroke
DIM_ALPHA = 0.25     # how much the rest of the screen is dimmed while selecting
BUBBLE_WIDTH = 360       # about the width of a macOS notification
HEIGHT_CAP = 560
CARD_MARGIN = 12         # from the top and right edges of the screen's usable area (below the menu bar)
TOP_PAD, HEADER_H, GAP, FIELD_H, BOTTOM_PAD, SPIN_H = 14, 22, 8, 30, 14, 24
CARD_RADIUS = 26     # concentric with what is inside: the reply box's corners (FIELD_RADIUS) sit BOTTOM_PAD in from the card's
FIELD_RADIUS = CARD_RADIUS - BOTTOM_PAD
FIELD_MAX = 150   # the reply box grows with what is typed, up to about eight lines
TEXT_W = BUBBLE_WIDTH - 32 - 10   # the answer's width: clear of the scroll bar on the right
HOVER_GRACE = 3.0    # seconds the bubble lingers after the pointer (or focus) leaves it
TEXT_COLOR = NSColor.labelColor()
MUTED = NSColor.secondaryLabelColor()
FAINT = NSColor.tertiaryLabelColor()
ACCENT = NSColor.controlAccentColor()
BUBBLE_FILL = NSColor.tertiarySystemFillColor()   # the person's own messages
FIELD_FILL = NSColor.quaternarySystemFillColor()  # the reply box
INTRO = "Drag over an area, or press Enter for the whole screen. Esc cancels."


def font(size: float, weight: float = 0.0) -> NSFont:
    """The system font (SF Pro): the card, the notch and the notice cards are system UI, not pages."""
    return NSFont.systemFontOfSize_weight_(size, weight)


def reduce_motion() -> bool:
    """Accessibility > Display > Reduce motion: no slides, springs or scaling, only short fades."""
    return bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())


def reduce_transparency() -> bool:
    return bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceTransparency())


def round_off(window, dark: float) -> None:
    # Borderless windows draw square corners; the rounded dark panel is painted by the content
    # layer itself, with the window background transparent behind it.
    content = window.contentView()
    content.setWantsLayer_(True)
    layer = content.layer()
    layer.setBackgroundColor_(CGColorCreateGenericGray(dark, 0.94))
    layer.setCornerRadius_(12)
    layer.setMasksToBounds_(True)


def turn_style(for_user: bool) -> NSMutableParagraphStyle:
    style = NSMutableParagraphStyle.alloc().init()
    style.setParagraphSpacing_(8)   # air between paragraphs and between the question and the answer
    style.setLineSpacing_(2)
    return style


def plan_style() -> NSMutableParagraphStyle:
    style = NSMutableParagraphStyle.alloc().init()
    style.setParagraphSpacing_(5)   # the rows of a plan sit closer together than paragraphs
    style.setHeadIndent_(18.0)      # a step that wraps lines up under its words, not under its dot
    return style


def light_hint(text: str, size: float = 13) -> NSAttributedString:
    # The placeholder, in the system's placeholder colour (it follows light and dark on the glass).
    return NSAttributedString.alloc().initWithString_attributes_(
        text, {NSFontAttributeName: font(size), NSForegroundColorAttributeName: NSColor.placeholderTextColor()})


BUBBLE_PAD_X, BUBBLE_PAD_Y, BUBBLE_MAX = 12, 7, 0.84   # the user's bubble: padding, and the widest it grows (share of the text width)
TURN_GAP = 10
