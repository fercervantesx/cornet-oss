"""A workflow's History: its recent runs, newest first, with what each did and where the result went; "Run again" starts it now."""

from __future__ import annotations

import time

import objc
from AppKit import (NSBackingStoreBuffered, NSButton, NSFont, NSMakeRect, NSObject, NSScrollView, NSTextView, NSWindow)

from cornet.workflows import store


def format_run(record: dict) -> str:
    at = time.strftime("%a %b %-d, %-I:%M %p", time.localtime(record.get("started", 0)))
    head = f"{at} · {record.get('status', '?')} · {record.get('trigger', '')}" + (" · preview" if record.get("preview") else "")
    lines = [head]
    if record.get("why"):
        lines.append(f"  {record['why']}")
    if record.get("result"):
        lines.append("  " + str(record["result"]).strip().replace("\n", "\n  ")[:1200])
    for out in record.get("outputs", []):
        lines.append(f"  → {out.get('action', '')}: {out.get('status', out.get('detail', ''))}")
    return "\n".join(lines)


class HistoryWindow(NSObject):
    @objc.python_method
    def build(self, workflow, run_again):
        self.workflow, self.run_again = workflow, run_again
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, 620, 560), 1 | 2 | 8, NSBackingStoreBuffered, False)
        self.window.setTitle_(f"History: {workflow.name}")
        self.window.setReleasedWhenClosed_(False)
        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(16, 56, 588, 488))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(1)
        self.text = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, 570, 488))
        self.text.setEditable_(False)
        self.text.setFont_(NSFont.systemFontOfSize_(12))
        scroll.setDocumentView_(self.text)
        self.window.contentView().addSubview_(scroll)
        again = NSButton.alloc().initWithFrame_(NSMakeRect(16, 16, 110, 28))
        again.setTitle_("Run again")
        again.setTarget_(self)
        again.setAction_("again:")
        self.window.contentView().addSubview_(again)
        self.reload()
        self.window.center()
        self.window.makeKeyAndOrderFront_(None)
        return self

    @objc.python_method
    def reload(self) -> None:
        runs = store.history(self.workflow.id, limit=30)
        self.text.setString_("\n\n".join(format_run(r) for r in runs) or "No runs yet.")

    def again_(self, sender) -> None:
        self.run_again(self.workflow)


def open_history(workflow, run_again):
    return HistoryWindow.alloc().init().build(workflow, run_again)
