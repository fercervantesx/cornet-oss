"""Settings > Permissions: the four macOS permissions, each with its status and a button to grant it."""

import objc
from AppKit import NSColor, NSView

from cornet.app.permissions import is_granted, PERMISSIONS, request, reveal_app
from cornet.app.settings_window.core import PERMISSION_ORDER, SettingsWindow
from cornet.app.settings_window.widgets import (BUTTON_INSET, CONTROL_H, FULL_W, GAP, label, MARGIN, PANEL_W,
    PERMISSION_STATUS_W, push_button, Stack)


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Permissions."""

    @objc.python_method
    def permissions_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        self.permission_statuses = {}
        self.grant_buttons = {}
        s.section("What Cornet needs")
        s.text("Cornet needs these four permissions. Screen Recording takes effect after you "
               "quit and reopen Cornet.")
        # Each row: the permission and why on the left; its status and Grant at the right (refreshPermissions_ moves the status
        # left of Grant while Grant shows).
        text_w = FULL_W - PERMISSION_STATUS_W - 90 - 2 * GAP
        for index, name in enumerate(PERMISSION_ORDER):
            title, _pane, reason = PERMISSIONS[name]
            s.top += 4
            grant = push_button("Grant", self, "grantPermission:")
            grant.setTag_(index)
            s.place(grant, CONTROL_H, PANEL_W - MARGIN + BUTTON_INSET - 90, 90, down=-3)
            self.grant_buttons[name] = grant
            status = label("", 0, 0, PERMISSION_STATUS_W, 18, size=12, weight=0.2)
            status.setAlignment_(1)  # right-aligned, ending at the margin or at the Grant button
            s.place(status, 18, PANEL_W - MARGIN - PERMISSION_STATUS_W, PERMISSION_STATUS_W, down=1)
            self.permission_statuses[name] = status
            s.add(label(title, 0, 0, text_w, 20, weight=0.3), 20, w=text_w, gap=2)
            s.text(reason, size=11, w=text_w)
        s.top += 4
        s.buttons(push_button("Show Cornet in Finder", self, "revealApp:"))
        return view

    def grantPermission_(self, sender):
        request(PERMISSION_ORDER[sender.tag()])
        self.refreshPermissions_(None)

    def revealApp_(self, sender):
        reveal_app()

    def refreshPermissions_(self, timer):
        # A granted permission shows only its status at the right edge; a missing one shows the Grant button
        # there, with the status just to its left.
        for name, status in self.permission_statuses.items():
            granted = is_granted(name)
            status.setStringValue_("Granted" if granted else "Not granted")
            status.setTextColor_(NSColor.systemGreenColor() if granted else NSColor.systemOrangeColor())
            self.grant_buttons[name].setHidden_(granted)
            frame = status.frame()
            frame.origin.x = PANEL_W - MARGIN - PERMISSION_STATUS_W - (0 if granted else 90 - 2 * BUTTON_INSET + GAP)
            status.setFrame_(frame)
        self.remote_token_status.setStringValue_(self.token_status_line())
