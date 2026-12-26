"""The field where a workflow's instructions are written: plain words with `@` app tags and `#` action tags (workflows/syntax.py holds every rule; this file only shows them).

A tag is a coloured run of text carrying its identity in a text attribute: it is edited as one unit (a backspace removes all of it, typing inside it is refused) and what is stored is the
tagged text. Typing `@` or `#` opens a menu of suggestions (type to jump to a name), and the two dropdowns beside the field add the same tags."""

from __future__ import annotations

import uuid

import objc
from AppKit import (NSAttributedString, NSBackgroundColorAttributeName, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName, NSMakeRange, NSMakeRect, NSMenu, NSMenuItem,
                    NSMutableAttributedString, NSObject, NSScrollView, NSTextView)
from PyObjCTools import AppHelper

from cornet.workflows import catalog, syntax

TOKEN_KEY = "CornetTag"
APP_COLOUR = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.25, 0.55, 0.95, 0.22)
ACTION_COLOUR = NSColor.colorWithCalibratedRed_green_blue_alpha_(0.95, 0.60, 0.20, 0.25)


def body_attributes() -> dict:
    return {NSFontAttributeName: NSFont.systemFontOfSize_(13), NSForegroundColorAttributeName: NSColor.labelColor()}


class TagField(NSObject):
    """The text view, its scroll view and the suggestion menu. `changed` (a callable) is told after every edit."""

    @objc.python_method
    def build(self, parent, x: float, y: float, width: float, height: float, changed=lambda: None):
        self.changed, self.registry, self.busy = changed, {}, False
        self.scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(x, y, width, height))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setBorderType_(2)
        self.view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, width - 16, height))
        self.view.setRichText_(True)
        self.view.setAllowsUndo_(True)
        self.view.setAutomaticQuoteSubstitutionEnabled_(False)   # a tag is never touched by smart quotes, dashes or spelling
        self.view.setAutomaticDashSubstitutionEnabled_(False)
        self.view.setAutomaticTextReplacementEnabled_(False)
        self.view.setAutomaticSpellingCorrectionEnabled_(False)
        self.view.setTextContainerInset_((6, 6))
        self.view.setVerticallyResizable_(True)
        self.view.textContainer().setWidthTracksTextView_(True)
        self.view.setTypingAttributes_(body_attributes())
        self.view.setDelegate_(self)
        self.scroll.setDocumentView_(self.view)
        parent.addSubview_(self.scroll)
        return self

    # ---- what the field holds -------------------------------------------------------------------------------------------------

    @objc.python_method
    def snapshot(self) -> tuple[str, list[tuple[int, int, int]], list[syntax.Token]]:
        """The displayed text, the span of each tag in it, and the tags in text order."""
        storage = self.view.textStorage()
        spans, tokens = [], []

        def collect(value, rng, _stop):
            if value is not None and str(value) in self.registry:
                spans.append((rng.location, rng.location + rng.length, len(tokens)))
                tokens.append(self.registry[str(value)])
        storage.enumerateAttribute_inRange_options_usingBlock_(TOKEN_KEY, NSMakeRange(0, storage.length()), 0, collect)
        return str(storage.string()), spans, tokens

    @objc.python_method
    def stored(self) -> str:
        text, spans, tokens = self.snapshot()
        return syntax.from_display(text, spans, tokens)

    @objc.python_method
    def load(self, stored: str) -> None:
        parsed = syntax.parse(stored)
        out = NSMutableAttributedString.alloc().init()
        self.registry.clear()
        for segment in parsed.segments:
            out.appendAttributedString_(self.token_string(segment) if isinstance(segment, syntax.Token) else NSAttributedString.alloc().initWithString_attributes_(segment, body_attributes()))
        self.busy = True
        self.view.textStorage().setAttributedString_(out)
        self.busy = False
        self.view.setTypingAttributes_(body_attributes())
        self.changed()

    @objc.python_method
    def token_string(self, token: syntax.Token) -> NSAttributedString:
        key = uuid.uuid4().hex
        self.registry[key] = token
        attributes = {**body_attributes(), TOKEN_KEY: key, NSBackgroundColorAttributeName: ACTION_COLOUR if token.kind == "action" else APP_COLOUR,
                      NSFontAttributeName: NSFont.boldSystemFontOfSize_(13)}
        return NSAttributedString.alloc().initWithString_attributes_(syntax.display_of(token), attributes)

    # ---- inserting a tag --------------------------------------------------------------------------------------------------------

    @objc.python_method
    def insert(self, token: syntax.Token, replace: tuple[int, int] | None = None) -> None:
        """Puts a tag at the caret (or in `replace`), with a space after it so typing carries on in plain words."""
        sel = self.view.selectedRange()
        rng = replace or (sel.location, sel.location + sel.length)
        text, spans, _ = self.snapshot()
        grown = syntax.edit(spans, rng, "x")
        if grown is None:   # the caret is inside a tag: after it
            inside = next(s for s in spans if s[0] < rng[0] < s[1])
            grown = (inside[1], inside[1])
        piece = NSMutableAttributedString.alloc().init()
        before = text[grown[0] - 1:grown[0]] if grown[0] else " "
        if before and not before.isspace():
            piece.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(" ", body_attributes()))
        piece.appendAttributedString_(self.token_string(token))
        piece.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(" ", body_attributes()))
        self.busy = True
        self.view.textStorage().replaceCharactersInRange_withAttributedString_(NSMakeRange(grown[0], grown[1] - grown[0]), piece)
        self.busy = False
        self.view.setSelectedRange_(NSMakeRange(grown[0] + piece.length(), 0))
        self.view.setTypingAttributes_(body_attributes())
        self.view.window().makeFirstResponder_(self.view) if self.view.window() else None
        self.changed()

    @objc.python_method
    def suggestions_menu(self, kind: str, trigger_at: int | None) -> NSMenu:
        menu = NSMenu.alloc().init()
        if kind == "app":
            for entry in catalog.suggest("")[:40] if trigger_at is not None else catalog.entries():
                item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(f"{entry.label}   ·   {entry.note}", "pickApp:", "")
                item.setTarget_(self)
                item.setRepresentedObject_((entry.kind, entry.id, entry.label, trigger_at))
                menu.addItem_(item)
        else:
            for name, what, param, ready in catalog.actions_for(""):
                item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(f"#{name}   ·   {what}" + ("" if ready else "   (coming later)"), "pickAction:", "")
                item.setTarget_(self)
                item.setEnabled_(ready)
                item.setRepresentedObject_((name, param, trigger_at))
                menu.addItem_(item)
        return menu

    def pickApp_(self, sender) -> None:
        kind, ident, label, trigger_at = sender.representedObject()
        self.insert(syntax.Token(kind, ident, label), (trigger_at, trigger_at + 1) if trigger_at is not None else None)

    def pickAction_(self, sender) -> None:
        name, param, trigger_at = sender.representedObject()
        value = None
        if param != "none":
            value = self.ask_value(name, param)
            if value is None and param == "required":
                return
        self.insert(syntax.Token("action", name, "", value), (trigger_at, trigger_at + 1) if trigger_at is not None else None)

    @objc.python_method
    def ask_value(self, name: str, param: str) -> str | None:
        """The small sheet for an action that takes a value (a folder for #save-file, an address for #email)."""
        from AppKit import NSAlert, NSOpenPanel, NSTextField
        if name == "save-file":
            panel = NSOpenPanel.openPanel()
            panel.setCanChooseDirectories_(True)
            panel.setCanChooseFiles_(False)
            panel.setMessage_("Where should the results be saved? (Cancel for the default folder.)")
            return str(panel.URL().path()) if panel.runModal() == 1 else None
        alert = NSAlert.alloc().init()
        alert.setMessageText_(f"#{name}")
        field = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 280, 24))
        alert.setAccessoryView_(field)
        alert.addButtonWithTitle_("Add")
        alert.addButtonWithTitle_("Cancel")
        return str(field.stringValue()).strip() or None if alert.runModal() == 1000 else None

    def addApp_(self, sender) -> None:
        self.suggestions_menu("app", None).popUpMenuPositioningItem_atLocation_inView_(None, (0, 0), sender) if False else self.pop(self.suggestions_menu("app", None), sender)

    def addAction_(self, sender) -> None:
        self.pop(self.suggestions_menu("action", None), sender)

    @objc.python_method
    def pop(self, menu: NSMenu, anchor) -> None:
        menu.popUpMenuPositioningItem_atLocation_inView_(None, (0, anchor.frame().size.height), anchor)

    # ---- the text view's delegate -----------------------------------------------------------------------------------------------

    def textView_shouldChangeTextInRange_replacementString_(self, view, rng, replacement) -> bool:
        if self.busy:
            return True
        text, spans, _ = self.snapshot()
        replacement = syntax.escape_paste(replacement) if len(replacement) > 1 else replacement
        start = (rng.location, rng.location + rng.length)
        grown = syntax.edit(spans, start, replacement)
        if grown is None:
            return False                                    # typing inside a tag
        if grown != start:                                  # the change touches a tag: it takes all of it
            self.busy = True
            view.textStorage().replaceCharactersInRange_withString_(NSMakeRange(grown[0], grown[1] - grown[0]), replacement)
            self.busy = False
            view.setSelectedRange_(NSMakeRange(grown[0] + len(replacement), 0))
            view.setTypingAttributes_(body_attributes())
            self.changed()
            return False
        if replacement in ("@", "#") and rng.length == 0 and (rng.location == 0 or text[rng.location - 1:rng.location].isspace()):
            at, kind = rng.location, "app" if replacement == "@" else "action"
            AppHelper.callAfter(self.open_menu, kind, at)    # after the character is in, so a closed menu leaves it as plain text
        return True

    @objc.python_method
    def open_menu(self, kind: str, at: int) -> None:
        manager, container = self.view.layoutManager(), self.view.textContainer()
        glyph = manager.glyphRangeForCharacterRange_actualCharacterRange_(NSMakeRange(max(0, at), 1), None)[0]
        box = manager.boundingRectForGlyphRange_inTextContainer_(glyph, container)
        self.suggestions_menu(kind, at).popUpMenuPositioningItem_atLocation_inView_(None, (box.origin.x + 6, box.origin.y + box.size.height + 8), self.view)

    def textDidChange_(self, note) -> None:
        if not self.busy:
            self.view.setTypingAttributes_(body_attributes())
            self.changed()
