"""Settings > Workflows: the saved workflows (the list is workflows_ui.py, the editor is app/workflow_editor/)."""

import objc
from AppKit import NSMakeRect, NSView

from cornet import settings
from cornet.app.settings_window.core import SettingsWindow
from cornet.app.settings_window.widgets import BUTTON_INSET, FULL_W, checkbox, label, Stack


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Workflows."""

    @objc.python_method
    def workflows_panel(self) -> NSView:
        from cornet.app.settings_window.workflows_ui import LIST_H, WorkflowsList
        view = self.panel()
        s = Stack(view)
        s.section("Workflows")
        s.text("A workflow is something Cornet does by itself at set times, for example \"every weekday at 7:00, open Outlook, read me today's meetings and send them to my phone\". "
               "It only uses the apps you tag, and anything that would change something asks on your phone first (or is not done), as you choose for each one. "
               "Screen workflows wait until the Mac is unlocked and you have stopped using it.")
        holder = s.add(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, LIST_H)), LIST_H, w=FULL_W + BUTTON_INSET)
        self.workflows_list = WorkflowsList.alloc().init()
        self.workflows_list.build(holder, 0, 0, FULL_W, label)
        self.workflows_pause = s.check(checkbox("Pause all workflows", self, "pauseWorkflows:"), "Nothing runs on its own while this is on; each one keeps its schedule.")
        self.workflows_pause.setState_(1 if settings.load_settings().get("workflows_paused") else 0)
        return view

    def pauseWorkflows_(self, sender):
        settings.save_settings({**settings.load_settings(), "workflows_paused": sender.state() == 1})
