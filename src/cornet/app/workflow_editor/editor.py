"""The workflow editor window: a name, the tagged instructions (tag_field.py), and a real form for when it runs and what it may do.

Everything the person can change is in a model.Workflow; Save checks it with model.problems and syntax.validate (the same checks the scheduler relies on) and shows what is wrong in words."""

from __future__ import annotations

import queue
import re
import threading
import time
from datetime import datetime

import objc
from AppKit import (NSBackingStoreBuffered, NSButton, NSColor, NSFont, NSMakeRect, NSObject, NSPopUpButton, NSTextField, NSWindow)
from PyObjCTools import AppHelper

from cornet.app.workflow_editor.tag_field import TagField
from cornet.workflows import bus, catalog, model, schedule, store, syntax

W, H, PAD = 640, 760, 20
LATE = [("30 minutes", 30), ("2 hours", 120), ("6 hours", 360), ("not at all", 0)]
POLICY = [("Only look: never change anything", "read_only"), ("Ask me on my phone before changing anything", "ask_phone"), ("Do it without asking", "never_ask")]
TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")


def parse_times(text: str) -> list[str]:
    out = []
    for part in re.split(r"[,;]", text):
        if part.strip():
            m = TIME_RE.match(part)
            out.append(f"{int(m[1]):02d}:{m[2]}" if m and int(m[1]) < 24 and int(m[2]) < 60 else part.strip())
    return sorted(set(out))


def may_line(stored: str) -> str:
    """"This workflow may use Outlook and the web, then send the result to your phone." from the tags."""
    parsed = syntax.parse(stored)
    uses = syntax.uses(parsed)
    names = [catalog.label_of("app", a) or a for a in uses["apps"]] + [catalog.label_of("connector", c) or c for c in uses["connectors"]] + (["the web"] if uses["web"] else [])
    outs = syntax.outputs(parsed)
    use = "This workflow may use " + (", ".join(names) if names else "nothing but Cornet's own knowledge")
    return use + (f", then {len(outs)} finishing step{'s' if len(outs) != 1 else ''}." if outs else ".")


class Editor(NSObject):
    @objc.python_method
    def build(self, workflow: model.Workflow | None, on_save):
        self.original, self.on_save = workflow, on_save
        self.workflow = workflow or model.Workflow(model.new_id({w.id for w in store.load()}), "", created=time.time())
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, W, H), 1 | 2 | 8, NSBackingStoreBuffered, False)
        self.window.setTitle_("Workflow" if workflow is None else f"Workflow: {workflow.name}")
        self.window.setReleasedWhenClosed_(False)
        self.view, self.top = self.window.contentView(), PAD

        def place(control, h: float, x: float = PAD, w: float = W - 2 * PAD, gap: float = 8):
            control.setFrame_(NSMakeRect(x, H - self.top - h, w, h))
            self.view.addSubview_(control)
            self.top += h + gap
            return control

        def caption(text: str, h: float = 18, quiet: bool = True, wrap: bool = False):
            field = NSTextField.labelWithString_(text)
            field.setFont_(NSFont.systemFontOfSize_(12) if quiet else NSFont.boldSystemFontOfSize_(13))
            if quiet:
                field.setTextColor_(NSColor.secondaryLabelColor())
            if wrap:
                field.setMaximumNumberOfLines_(3)
            return place(field, h, gap=4)

        def button(title: str, action: str, x: float, y_top: float, w: float = 110):
            b = NSButton.alloc().initWithFrame_(NSMakeRect(x, H - y_top - 26, w, 26))
            b.setTitle_(title)
            b.setTarget_(self)
            b.setAction_(action)
            self.view.addSubview_(b)
            return b

        caption("Name", quiet=False)
        self.name = place(NSTextField.alloc().init(), 24)
        self.name.setPlaceholderString_("Morning meetings")
        caption("What should Cornet do?  Type @ for an app and # for a finishing step.", quiet=False)
        self.field = TagField.alloc().init().build(self.view, PAD, H - self.top - 120, W - 2 * PAD, 120, self.changed)
        self.top += 128
        self.add_app = button("Add app ▾", "addApp:", PAD, self.top)
        self.add_action = button("Add action ▾", "addAction:", PAD + 118, self.top, 120)
        self.add_app.setTarget_(self.field)
        self.add_action.setTarget_(self.field)
        self.top += 34
        self.problems = caption("", 34, quiet=True, wrap=True)
        self.problems.setTextColor_(NSColor.systemRedColor())
        self.may = caption("", 34, wrap=True)
        caption("When", quiet=False)
        self.days = []
        for i, name in enumerate(model.DAYS):
            box = NSButton.alloc().initWithFrame_(NSMakeRect(PAD + i * 78, H - self.top - 22, 74, 22))
            box.setButtonType_(3)
            box.setTitle_(name)
            box.setTarget_(self)
            box.setAction_("formChanged:")
            self.view.addSubview_(box)
            self.days.append(box)
        self.top += 28
        row_top = self.top
        caption_field = NSTextField.labelWithString_("Times (like 07:00, 12:30)")
        caption_field.setFrame_(NSMakeRect(PAD, H - row_top - 18, 170, 18))
        self.view.addSubview_(caption_field)
        self.times = NSTextField.alloc().initWithFrame_(NSMakeRect(PAD + 176, H - row_top - 22, 160, 24))
        self.view.addSubview_(self.times)
        self.times.setDelegate_(self)
        self.tz = NSTextField.alloc().initWithFrame_(NSMakeRect(PAD + 350, H - row_top - 22, 250, 24))
        self.tz.setPlaceholderString_("Time zone (empty: this Mac's)")
        self.tz.setDelegate_(self)
        self.view.addSubview_(self.tz)
        self.top += 32
        self.next = caption("")
        self.late = self.popup_row("If the Mac was off, still run it if it is less than", [t for t, _ in LATE])
        self.policy = self.popup_row("When it needs me", [t for t, _ in POLICY])
        self.top += 2
        self.numbers = {}
        for slot, (key, text, low, high) in enumerate((("ask_timeout_min", "Minutes to wait for me", 1, 120), ("max_runs_day", "Runs a day", 1, 24))):
            self.numbers[key] = self.number_row(text, low, high, PAD + slot * 205)
        self.top += 30
        self.unlock = self.check_row("If it came due while the Mac was locked, run it when I unlock")
        self.changed_only = self.check_row("Only tell me when the result changed since the last run")
        self.preview_note = caption("", 78, wrap=True)
        self.preview_note.setMaximumNumberOfLines_(5)
        self.used = self.top
        self.fits = self.top <= H - 60   # a layout check for the test: the buttons below must not sit on the last row
        self.preview_button = button("Preview", "preview:", PAD, H - 42, 100)
        button("Cancel", "cancel:", W - PAD - 110 - 8 - 80 - 8 - 100, H - 42, 100)
        button("Save", "save:", W - PAD - 110 - 8 - 80, H - 42, 80)
        button("Save and turn on", "saveOn:", W - PAD - 130, H - 42, 130)
        self.load()
        self.window.center()
        self.window.makeKeyAndOrderFront_(None)
        return self

    # ---- small form rows ------------------------------------------------------------------------------------------------------

    @objc.python_method
    def popup_row(self, text: str, titles: list[str]) -> NSPopUpButton:
        label = NSTextField.labelWithString_(text)
        label.setFrame_(NSMakeRect(PAD, H - self.top - 20, 300, 18))
        self.view.addSubview_(label)
        pop = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(PAD + 310, H - self.top - 24, 290, 26), False)
        pop.addItemsWithTitles_(titles)
        self.view.addSubview_(pop)
        self.top += 32
        return pop

    @objc.python_method
    def number_row(self, text: str, low: int, high: int, x: float) -> NSTextField:
        label = NSTextField.labelWithString_(f"{text} ({low}-{high})")
        label.setFrame_(NSMakeRect(x, H - self.top - 20, 150, 18))
        label.setFont_(NSFont.systemFontOfSize_(11))
        self.view.addSubview_(label)
        field = NSTextField.alloc().initWithFrame_(NSMakeRect(x + 152, H - self.top - 22, 48, 24))
        self.view.addSubview_(field)
        return field

    @objc.python_method
    def check_row(self, text: str) -> NSButton:
        box = NSButton.alloc().initWithFrame_(NSMakeRect(PAD, H - self.top - 20, W - 2 * PAD, 20))
        box.setButtonType_(3)
        box.setTitle_(text)
        self.view.addSubview_(box)
        self.top += 26
        return box

    # ---- model <-> form -------------------------------------------------------------------------------------------------------

    @objc.python_method
    def load(self) -> None:
        w = self.workflow
        self.name.setStringValue_(w.name)
        self.field.load(w.instructions)
        for i, box in enumerate(self.days):
            box.setState_(1 if i in w.days else 0)
        self.times.setStringValue_(", ".join(w.times))
        self.tz.setStringValue_(w.tz)
        self.late.selectItemAtIndex_(next((i for i, (_, v) in enumerate(LATE) if v == w.late_ok_min), 1))
        self.policy.selectItemAtIndex_(next((i for i, (_, v) in enumerate(POLICY) if v == w.policy), 1))
        for key, field in self.numbers.items():
            field.setStringValue_(str(getattr(w, key)))
        self.unlock.setState_(1 if w.run_on_unlock else 0)
        self.changed_only.setState_(1 if w.only_if_changed else 0)
        self.refresh()

    @objc.python_method
    def read(self) -> model.Workflow:
        w = model.from_json({**self.workflow.to_json(), "name": str(self.name.stringValue()).strip() or "x"}) or self.workflow
        w.name = str(self.name.stringValue()).strip()
        w.instructions = self.field.stored()
        w.days = [i for i, box in enumerate(self.days) if box.state() == 1]
        w.times = parse_times(str(self.times.stringValue()))
        w.tz = str(self.tz.stringValue()).strip()
        w.late_ok_min = LATE[self.late.indexOfSelectedItem()][1]
        w.policy = POLICY[self.policy.indexOfSelectedItem()][1]
        for key, field in self.numbers.items():
            try:
                setattr(w, key, int(str(field.stringValue()).strip()))
            except ValueError:
                pass
        w.run_on_unlock = self.unlock.state() == 1
        w.only_if_changed = self.changed_only.state() == 1
        return w

    @objc.python_method
    def issues(self, w: model.Workflow) -> list[str]:
        found = model.problems(w)
        found += [p.message for p in syntax.validate(syntax.parse(w.instructions), catalog.state) if p.level == "error"]
        if w.tz:
            try:
                schedule.zone(w)
            except Exception:
                found.append(f"\"{w.tz}\" is not a time zone (like Europe/Madrid).")
        return list(dict.fromkeys(found))

    @objc.python_method
    def refresh(self) -> None:
        w = self.read()
        found = [] if not (w.name or w.instructions) else self.issues(w)
        self.problems.setStringValue_("  ".join(found))
        self.may.setStringValue_(may_line(w.instructions))
        self.next.setStringValue_(schedule.describe(w, datetime.now().astimezone()) if w.days and w.times else "")

    @objc.python_method
    def changed(self) -> None:
        self.refresh()

    def formChanged_(self, sender) -> None:
        self.refresh()

    def controlTextDidChange_(self, note) -> None:
        self.refresh()

    # ---- the buttons ----------------------------------------------------------------------------------------------------------

    @objc.python_method
    def commit(self, turn_on: bool) -> bool:
        w = self.read()
        found = self.issues(w)
        if found:
            self.problems.setStringValue_("  ".join(found))
            return False
        if turn_on:
            w.enabled = True
            bus.allow_notifications()
        store.upsert(w)
        self.workflow = w
        self.on_save(w)
        self.window.close()
        return True

    def save_(self, sender) -> None:
        self.commit(False)

    def saveOn_(self, sender) -> None:
        self.commit(True)

    def cancel_(self, sender) -> None:
        self.window.close()

    def preview_(self, sender) -> None:
        """A dry run: it looks, reads and says what it would send; it changes nothing and delivers nothing. Saved first, because the run reads the saved workflow."""
        w = self.read()
        found = self.issues(w)
        if found:
            self.problems.setStringValue_("  ".join(found))
            return
        store.upsert(w)
        done: queue.Queue = queue.Queue()
        if not bus.run(w.id, "preview", preview=True, done=done):
            self.preview_note.setStringValue_("Cornet is still starting; try again in a moment.")
            return
        self.preview_note.setStringValue_("Previewing… it waits until the Mac is free if it needs the screen.")

        def wait() -> None:
            record = done.get()
            text = (record.get("result") or record.get("why") or record.get("status", "")).strip()
            AppHelper.callAfter(lambda: self.preview_note.setStringValue_(f"Preview ({record.get('status')}): {text[:700]}"))
        threading.Thread(target=wait, daemon=True).start()


OPEN: list[Editor] = []   # a window nobody holds would be released


def open_editor(workflow: model.Workflow | None, on_save=lambda w: None) -> Editor:
    editor = Editor.alloc().init().build(workflow, on_save)
    OPEN.append(editor)
    return editor
