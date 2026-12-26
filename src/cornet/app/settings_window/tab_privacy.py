"""Settings > Safety, Privacy and Memory: when Cornet asks first and what it may do, excluded apps, notes and recent conversations."""

import math

import objc
from AppKit import NSAlert, NSColor, NSMakeRect, NSPopUpButton, NSScrollView, NSTextView, NSView, NSWorkspace
from Foundation import NSURL

from cornet import conversations
from cornet.agent import exclusions, fastpath, memory
from cornet.app import fonts
from cornet.app.settings_window.core import APPROVAL_CHOICES, APPROVAL_NOTES, SettingsWindow
from cornet.app.settings_window.widgets import (caption, checkbox, COL_W, CONTROL_H, FULL_W, label, MARGIN, popup, push_button,
    RIGHT_X, Stack, text_field)
from cornet.settings import APPROVAL_MODES


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Safety, Settings > Privacy and Settings > Memory."""

    @objc.python_method
    def privacy_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Excluded apps")
        s.add(caption("Apps Cornet should ignore (one per line)", 0, 0, FULL_W), 16, gap=4)
        list_h = 96
        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, COL_W, list_h))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(2)
        self.excluded_text = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, COL_W - 4, list_h))
        self.excluded_text.setFont_(fonts.sans(13))
        self.excluded_text.setEditable_(True)
        scroll.setDocumentView_(self.excluded_text)
        self.exclude_popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, COL_W, CONTROL_H), True)
        self.exclude_popup.addItemWithTitle_("Add an installed app…")
        self.exclude_popup.addItemsWithTitles_(sorted(fastpath.installed()))
        self.exclude_popup.setTarget_(self)
        self.exclude_popup.setAction_("addExcluded:")
        s.place(self.exclude_popup, CONTROL_H, RIGHT_X, COL_W)   # beside the list, at its top
        s.add(scroll, list_h, w=COL_W)
        s.text("What excluding an app does:\n"
               "• It is never named to an AI service, so Cornet cannot open or switch to it by name.\n"
               "• While any of its windows is showing, Cornet takes no screenshot, reads no controls and does nothing: "
               "it tells you why. Close or hide the window and ask again. This applies to the whole screen, so even a "
               "request about another app waits.\n"
               "Not covered: what you type or say yourself (if you ask to open it, those words go to the model), and "
               "the app's own data on your Mac. Changes apply at your next request.")
        return view

    def addExcluded_(self, sender):
        title = str(sender.titleOfSelectedItem() or "")
        if title and not title.startswith("Add an installed app"):
            current = [line for line in str(self.excluded_text.string()).splitlines() if line.strip()]
            self.excluded_text.setString_("\n".join(exclusions.clean(current + [title])))

    @objc.python_method
    def safety_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Approvals")
        s.text("Esc stops everything at any time, at every level.")
        self.approval_popup = popup(APPROVAL_CHOICES, self, "approvalChanged:")
        s.fields(("How much Cornet asks", self.approval_popup, MARGIN, FULL_W))
        self.approval_note = s.text("", room=max(APPROVAL_NOTES.values(), key=len))
        self.approval_before = 1
        # "Plans longer than [5] steps ask once": one sentence with the field in it.
        before, after = label("Plans longer than", 0, 0, size=13), label("steps ask once", 0, 0, size=13)
        widths = [math.ceil(field.cell().cellSize().width) + 2 for field in (before, after)]
        self.plan_field = text_field()
        s.place(before, 18, MARGIN, widths[0], down=4)
        s.place(after, 18, MARGIN + widths[0] + 56, widths[1], down=4)
        s.add(self.plan_field, CONTROL_H, MARGIN + widths[0] + 6, 44)

        s.section("What Cornet may do")
        self.web_box = s.check(checkbox("Allow web search and reading"))
        self.scripting_box = s.check(checkbox("Allow scripts (asks before changes)"))
        self.coding_box = s.check(checkbox("Let Cornet start Claude Code sessions"))

        s.section("Deciding")
        self.decisions_box = s.check(checkbox("Decide explain or act with the model on this Mac"),
                                     "Only while Cornet's own model is running. Nothing is sent anywhere; approvals and alerts still follow the word lists.")
        return view

    def approvalChanged_(self, sender) -> None:
        """A new level. Bypass is confirmed first: it removes every question Cornet would ask, and the answer to the alert decides."""
        index = max(0, self.approval_popup.indexOfSelectedItem())
        if APPROVAL_MODES[index] == "bypass" and APPROVAL_MODES[self.approval_before] != "bypass":
            alert = NSAlert.alloc().init()
            alert.setAlertStyle_(2)   # critical: the red caution icon
            alert.setMessageText_("Turn off every approval?")
            alert.setInformativeText_(APPROVAL_NOTES["bypass"] + "\n\nOnly use this for tasks you can afford to get wrong, such as when nobody is at the Mac to approve.")
            alert.addButtonWithTitle_("Cancel")
            alert.addButtonWithTitle_("Bypass everything")
            if alert.runModal() != 1001:   # the second button
                self.approval_popup.selectItemAtIndex_(self.approval_before)
                index = self.approval_before
        self.approval_before = index
        self.paint_approval()

    @objc.python_method
    def paint_approval(self) -> None:
        mode = APPROVAL_MODES[max(0, self.approval_popup.indexOfSelectedItem())]
        self.approval_note.setStringValue_(APPROVAL_NOTES[mode])
        self.approval_note.setTextColor_(NSColor.systemRedColor() if mode == "bypass" else NSColor.secondaryLabelColor())

    @objc.python_method
    def memory_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("What Cornet remembers")
        self.memory_box = s.check(checkbox("Remember things between conversations"))
        self.history_box = s.check(checkbox("Keep recent conversations (Menu bar > Recent Conversations)"))
        s.text("Cornet keeps short notes on this Mac: your name, your preferences, and the steps of tasks that "
               "worked. They are plain text files you can read and edit. Only the notes that match your "
               "request are sent to the model you chose, inside the prompt. Cornet never saves passwords, keys "
               "or card numbers. Recent conversations keep only the words, never screenshots. Changes apply at your "
               "next request.")
        s.buttons(push_button("Open memory folder", self, "openMemory:"), push_button("Forget everything…", self, "forgetMemory:"))
        return view

    def openMemory_(self, sender):
        memory.FOLDER.mkdir(parents=True, exist_ok=True)
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(memory.FOLDER)))

    def forgetMemory_(self, sender):
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Forget everything Cornet remembers?")
        alert.setInformativeText_("This deletes all of Cornet's notes about you and your recent conversations on this Mac. It cannot be undone.")
        alert.addButtonWithTitle_("Forget everything")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() == 1000:   # NSAlertFirstButtonReturn
            memory.forget()
            conversations.forget()
