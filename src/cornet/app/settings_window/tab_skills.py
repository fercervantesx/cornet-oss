"""Settings > Skills and Connectors: what Cornet can use beyond the screen (the lists are skills_ui.py and connectors_ui.py)."""

import objc
from AppKit import NSMakeRect, NSView, NSWorkspace
from Foundation import NSURL

from cornet.app.settings_window.core import SettingsWindow
from cornet.app.settings_window.widgets import BUTTON_INSET, FULL_W, label, push_button, Stack


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Skills and Settings > Connectors."""

    @objc.python_method
    def skills_panel(self) -> NSView:
        """What Cornet knows about particular apps (skills.py): each skill is a short note about one app, shown to the model only while that app is in front."""
        from cornet.app.settings_window.skills_ui import LIST_H, SkillsList
        view = self.panel()
        s = Stack(view)
        s.section("Skills")
        s.text("A skill is a short note Cornet would otherwise get wrong: about one app (read only while it is in front) or a kind of task (read only when "
               "your request is about it), so it costs nothing the rest of the time. Skills are plain text: nothing in them is ever run.")
        holder = s.add(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, LIST_H)), LIST_H, w=FULL_W + BUTTON_INSET)
        self.skills_list = SkillsList.alloc().init()
        self.skills_list.build(holder, 0, 0, FULL_W, label)
        s.buttons(push_button("Open my skills folder", self, "openSkills:"))
        s.text("Your own skills are folders with a SKILL.md in that folder; the format is described in skills/README.md in the app's source. Changes apply at your next request.", size=11)
        return view

    @objc.python_method
    def connectors_panel(self) -> NSView:
        """Outside services Cornet can use (MCP servers): see connectors.py."""
        from cornet.app.settings_window.connectors_ui import ConnectorsList, LIST_H
        view = self.panel()
        s = Stack(view)
        s.section("Connectors")
        s.text("A connector lets Cornet use an outside service: it reads from it, and changes things in it only after asking you. Its tools are loaded "
               "only when the app in front belongs to it or your request names it, so a connector costs nothing the rest of the time. What a service "
               "sends back goes to your model provider like anything else on your screen, and Cornet treats it as untrusted text.")
        height = LIST_H + 44
        holder = s.add(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, height)), height, w=FULL_W + BUTTON_INSET)
        self.connectors_list = ConnectorsList.alloc().init()
        self.connectors_list.build(holder, 0, 0, FULL_W, label)
        s.text("Only add services you trust: a connector can read whatever the service lets it read. Access tokens are kept in your Keychain.", size=11)
        return view

    def openSkills_(self, sender):
        from cornet.agent import skills
        skills.USER.mkdir(parents=True, exist_ok=True)
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(skills.USER)))
