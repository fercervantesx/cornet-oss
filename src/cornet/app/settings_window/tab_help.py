"""Settings > Troubleshooting (the last error, to copy or clear) and the Developer tab of developer builds."""

import objc
from AppKit import NSPasteboard, NSPasteboardTypeString, NSView

from cornet.app.settings_window.core import SettingsWindow, VERIFIER_CHOICES
from cornet.app.settings_window.widgets import checkbox, FULL_W, MARGIN, popup, push_button, Stack
from cornet.settings import load_settings, save_settings


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Troubleshooting and Settings > Developer."""

    def copyError_(self, sender):
        pasteboard = NSPasteboard.generalPasteboard()
        pasteboard.clearContents()
        pasteboard.setString_forType_(self.error_box.stringValue(), NSPasteboardTypeString)

    def clearError_(self, sender):
        save_settings({**load_settings(), "last_error": ""})
        self.error_box.setStringValue_("No errors yet.")

    @objc.python_method
    def developer_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Experiments")
        self.fast_box = s.check(checkbox("Run simple commands without the agent"), "Off: only log what it would have done.")
        self.intent_box = s.check(checkbox("Decide explain or act with Jev before the agent starts"))
        self.ask_box = s.check(checkbox("Ask a question when it is unsure whether to explain or act"))
        self.cua_box = s.check(checkbox("Background input with Cua Driver (experimental)"), "Input goes to the target window without moving your pointer.")
        self.hindsight_box = s.check(checkbox("Memory with Hindsight (experimental)"), "Needs a server on localhost:8899.")
        self.browser_agent_box = s.check(checkbox("Browse in Cornet's own browser first (experimental)"), "No setup; sites that block bots need your browser.")
        self.verifier_popup = popup(VERIFIER_CHOICES)
        s.fields(("Check that a task is done with", self.verifier_popup, MARGIN, FULL_W))
        self.dev_note = s.text("", room="No TypeSafe key in the Keychain (account \"typesafe\"): these switches do nothing without it. "
                                        "Live commands: hold the talk key and say commands one after another; the rest goes to the agent when you let go. Changes apply at your next request.")
        return view

    @objc.python_method
    def troubleshooting_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Last error")
        self.error_box = s.text("", quiet=False, room="\n".join(["X"] * 6))
        self.error_box.setSelectable_(True)
        self.error_box.setUsesSingleLineMode_(False)
        self.error_box.setMaximumNumberOfLines_(6)
        self.error_box.setLineBreakMode_(0)
        s.buttons(push_button("Copy", self, "copyError:"), push_button("Clear", self, "clearError:"))
        s.text("Errors are kept here and never stop Cornet.", size=11)
        return view
