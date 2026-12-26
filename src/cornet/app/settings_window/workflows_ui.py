"""The list of workflows in Settings > Workflows: a row each with its next time, an on/off switch, Edit, Run now and History; "New workflow…" opens the editor."""

from __future__ import annotations

from datetime import datetime

import objc
from AppKit import NSAlert, NSButton, NSMakeRect, NSObject, NSScrollView, NSSwitch, NSView

from cornet.app.workflow_editor import editor, history
from cornet.workflows import bus, catalog, model, schedule, store, syntax

ROW_H = 54
LIST_H = 4 * ROW_H + 2 + 44


def status_line(w: model.Workflow, now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    last = w.last_run.get("status")
    when = schedule.describe(w, now) if w.enabled else "Off"
    return f"{when}" + (f" · last run: {last}" if last else "")


class WorkflowsList(NSObject):
    @objc.python_method
    def build(self, parent, x: float, y: float, width: float, label):
        self.label_factory, self.width, self.windows = label, width, []
        self.scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(x, y + 44, width, LIST_H - 44))
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setBorderType_(1)
        parent.addSubview_(self.scroll)
        self.status = label("", x, y + 4, width - 170, 34, size=11, quiet=True)
        self.status.setMaximumNumberOfLines_(3)
        parent.addSubview_(self.status)
        new = NSButton.alloc().initWithFrame_(NSMakeRect(x + width - 166, y + 8, 166, 26))
        new.setTitle_("New workflow…")
        new.setTarget_(self)
        new.setAction_("new:")
        parent.addSubview_(new)
        self.reload()

    @objc.python_method
    def reload(self, note: str | None = None) -> None:
        self.items = store.load()
        document = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, self.width - 18, max(LIST_H - 48, ROW_H * max(1, len(self.items)))))
        total = document.frame().size.height
        for index, w in enumerate(self.items):
            self.add_row(document, index, w, total - (index + 1) * ROW_H)
        if not self.items:
            document.addSubview_(self.label_factory("No workflows yet. Make one to have Cornet do something on a schedule.", 12, total - 30, self.width - 40, 20, size=12, quiet=True))
        self.scroll.setDocumentView_(document)
        document.scrollPoint_((0, total))
        if note is not None:
            self.status.setStringValue_(note)

    @objc.python_method
    def add_row(self, document, index: int, w: model.Workflow, y: float) -> None:
        width = self.width - 18
        document.addSubview_(self.label_factory(w.name, 12, y + ROW_H - 21, width - 330, 18, size=13, weight=0.3))
        document.addSubview_(self.label_factory(status_line(w), 12, y + 6, width - 330, 18, size=11, quiet=True))
        toggle = NSSwitch.alloc().initWithFrame_(NSMakeRect(width - 58, y + (ROW_H - 22) / 2, 48, 22))
        toggle.setState_(1 if w.enabled else 0)
        toggle.setTag_(index)
        toggle.setTarget_(self)
        toggle.setAction_("toggle:")
        document.addSubview_(toggle)
        for slot, (title, action) in enumerate((("Edit", "edit:"), ("Run now", "run:"), ("History", "history:"))):
            button = NSButton.alloc().initWithFrame_(NSMakeRect(width - 66 - (3 - slot) * 84, y + (ROW_H - 26) / 2, 80, 26))
            button.setTitle_(title)
            button.setTag_(index)
            button.setTarget_(self)
            button.setAction_(action)
            document.addSubview_(button)

    def toggle_(self, sender) -> None:
        w = self.items[sender.tag()]
        if sender.state() == 1:
            found = model.problems(w) + [p.message for p in syntax.validate(syntax.parse(w.instructions), catalog.state) if p.level == "error"]
            if found:
                sender.setState_(0)
                self.status.setStringValue_(f"{w.name} can't be turned on yet: {found[0]}")
                return
            bus.allow_notifications()
        w.enabled = sender.state() == 1
        store.upsert(w)
        self.reload(f"{w.name} is {'on' if w.enabled else 'off'}.")

    def new_(self, sender) -> None:
        self.open_editor(None)

    def edit_(self, sender) -> None:
        self.open_editor(self.items[sender.tag()])

    @objc.python_method
    def open_editor(self, w: model.Workflow | None) -> None:
        self.windows.append(editor.open_editor(w, on_save=lambda saved: self.reload(f"Saved {saved.name}.")))

    def run_(self, sender) -> None:
        w = self.items[sender.tag()]
        started = bus.run(w.id, "manual")
        self.status.setStringValue_(f"Started {w.name}. It runs when the Mac is free." if started else "Cornet is still starting; try again in a moment.")

    def history_(self, sender) -> None:
        self.windows.append(history.open_history(self.items[sender.tag()], run_again=lambda w: bus.run(w.id, "manual")))

    @objc.python_method
    def confirm_delete(self, w: model.Workflow) -> bool:
        alert = NSAlert.alloc().init()
        alert.setMessageText_(f"Delete \"{w.name}\"?")
        alert.addButtonWithTitle_("Delete")
        alert.addButtonWithTitle_("Cancel")
        return alert.runModal() == 1000
