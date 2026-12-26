"""Settings > Skills: the skills Cornet knows (built in, and your own), each with the icon of its app and an on/off switch."""

from __future__ import annotations

import objc
from AppKit import (NSImage, NSImageScaleProportionallyUpOrDown, NSImageView, NSMakeRect, NSObject, NSScrollView,
                    NSSwitch, NSView, NSWorkspace)

from cornet.agent import skills
from cornet.settings import load_settings, save_settings

ROW_H = 58
ICON = 36
LIST_H = 4 * ROW_H + 2   # four rows are visible; the list scrolls


def icon_for(apps) -> NSImage:
    """The icon of the first of these apps that is installed, else a puzzle piece."""
    workspace = NSWorkspace.sharedWorkspace()
    for name in apps:
        path = workspace.fullPathForApplication_(name)
        if path:
            image = workspace.iconForFile_(path)
            image.setSize_((ICON, ICON))
            return image
    fallback = NSImage.imageWithSystemSymbolName_accessibilityDescription_("puzzlepiece.extension", "skill")
    return fallback or NSImage.alloc().init()


def build_rows(builtin, user, disabled) -> list[dict]:
    """What the list shows, in order: the skills that come with Cornet, then the person's own. Pure, so it can be tested."""
    rows = [{"id": s.id, "name": s.name, "apps": s.apps, "text": s.body, "tag": "Built in", "on": s.id not in disabled} for s in builtin]
    rows += [{"id": s.id, "name": s.name, "apps": s.apps, "text": s.body, "tag": "Yours", "on": s.id not in disabled} for s in user]
    return rows


class SkillsList(NSObject):
    @objc.python_method
    def build(self, parent, x: float, y: float, width: float, label):
        self.label_factory = label
        self.scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(x, y, width, LIST_H))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setBorderType_(1)   # NSLineBorder
        parent.addSubview_(self.scroll)
        self.width = width
        self.reload()
        return LIST_H

    @objc.python_method
    def reload(self) -> None:
        everything = skills.load()
        off = frozenset(load_settings().get("skills_off", []))
        self.rows = build_rows([s for s in everything if s.source == "built-in"], [s for s in everything if s.source == "user"], off)
        document = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, self.width - 18, max(LIST_H - 4, ROW_H * max(1, len(self.rows)))))
        total = document.frame().size.height
        for index, row in enumerate(self.rows):
            self.add_row(document, index, row, total - (index + 1) * ROW_H)
        if not self.rows:
            document.addSubview_(self.label_factory("No skills yet.", 12, total - 30, 300, 20, size=12, quiet=True))
        self.scroll.setDocumentView_(document)
        document.scrollPoint_((0, total))   # start at the top

    @objc.python_method
    def add_row(self, document, index: int, row: dict, y: float) -> None:
        w = self.width - 18
        view = NSImageView.alloc().initWithFrame_(NSMakeRect(10, y + (ROW_H - ICON) / 2, ICON, ICON))
        view.setImage_(icon_for(row["apps"]))
        view.setImageScaling_(NSImageScaleProportionallyUpOrDown)
        document.addSubview_(view)
        right = 52 + 70
        document.addSubview_(self.label_factory(row["name"], 56, y + ROW_H - 24, w - 56 - right, 18, size=13, weight=0.3))
        line = self.label_factory(f"{row['tag']}: " + row["text"], 56, y + 4, w - 56 - right, 28, size=11, quiet=True)
        line.setMaximumNumberOfLines_(2)
        line.setLineBreakMode_(4)   # truncate the tail
        document.addSubview_(line)
        toggle = NSSwitch.alloc().initWithFrame_(NSMakeRect(w - 58, y + (ROW_H - 22) / 2, 48, 22))
        toggle.setState_(1 if row["on"] else 0)
        toggle.setTag_(index)
        toggle.setTarget_(self)
        toggle.setAction_("toggle:")
        document.addSubview_(toggle)

    def toggle_(self, sender) -> None:
        row = self.rows[sender.tag()]
        settings = load_settings()
        off = set(settings.get("skills_off", []))
        (off.discard if sender.state() == 1 else off.add)(row["id"])
        save_settings({**settings, "skills_off": sorted(off)})
