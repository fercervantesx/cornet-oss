"""The Settings window: import SettingsWindow from here.

The class itself (sidebar, load and save, building the window) is in core.py. Each tab adds its panel and its buttons' actions to
the class from a module of its own, as an Objective-C category (objc.Category), so the buttons' selectors are real Objective-C
methods (methods inherited from a plain Python mixin are not registered by PyObjC, so a button would do nothing; a method whose name is not a selector needs @objc.python_method). A category exists only once
its module has been imported, so those modules must be imported before a window is built: this module imports them all, and core.py imports none of them (no import cycle). To add a tab: write its
tab_<name>.py like the others, import it here, add its name to core.SIDEBAR and its builder to SettingsWindow.build().
"""

from cornet.app.settings_window import (  # noqa: F401 (each one adds its tab's methods to SettingsWindow)
    tab_general, tab_help, tab_model, tab_permissions, tab_privacy, tab_remote, tab_skills, tab_speech, tab_voice, tab_workflows)
from cornet.app.settings_window.core import SettingsWindow

__all__ = ["SettingsWindow"]
