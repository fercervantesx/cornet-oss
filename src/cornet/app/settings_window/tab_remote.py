"""Settings > Remote: the phone on the same network (the pairing code, the token, the remote server) and phone pings for Claude Code."""

import threading

import objc
from AppKit import (NSApplication, NSBackingStoreBuffered, NSData, NSImage, NSImageView, NSMakeRect, NSView, NSWindow,
    NSWindowCollectionBehaviorFullScreenNone, NSWindowCollectionBehaviorManaged, NSWindowStyleMaskClosable,
    NSWindowStyleMaskTitled)
from PyObjCTools import AppHelper

from cornet.app.settings_window.core import SettingsWindow
from cornet.app.settings_window.widgets import (checkbox, CONTROL_H, FULL_W, GAP, label, MARGIN, NUMBER_W, push_button, Stack,
    text_field, text_height)
from cornet.keys import get_key, set_key
from cornet.remote import server as remote


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Remote."""

    @objc.python_method
    def remote_panel(self) -> NSView:
        view = self.panel()
        s = Stack(view)
        s.section("Phone")
        self.remote_box = s.check(checkbox("Allow remote control from a phone"))
        self.remote_port_field = text_field(str(remote.PORT))
        port_w, status_w = NUMBER_W, FULL_W - NUMBER_W - GAP
        self.remote_token_status = label("", 0, 0, status_w, 30, size=11, quiet=True)
        status_h = text_height(self.remote_token_status, status_w, "No pairing token yet (created the first time Remote is saved)\nX")
        s.place(self.remote_token_status, status_h, MARGIN + port_w + GAP, status_w, down=20)   # beside the port field
        s.fields(("Port", self.remote_port_field, MARGIN, port_w))
        s.top += max(0, status_h - CONTROL_H)
        s.buttons(push_button("Show pairing code…", self, "showPairing:"), push_button("Rotate pairing token", self, "rotateToken:"))
        s.text("A paired phone sends spoken or typed requests and watches the agent work: "
               "the phone shows a screenshot for every step and Approve/Decline for every "
               "action. The Mac stays silent on remote turns; answers appear on the phone.", size=11, gap=4)
        s.text("Connects over the home network, or anywhere through Tailscale when you run it.", size=11)
        self.keep_awake_box = s.check(checkbox("Keep this Mac awake (the display can still sleep)"))

        s.section("Claude Code")
        self.away_phone_box = s.check(checkbox("Tell my phone when a Claude Code ping goes unanswered"))
        self.away_after_field = text_field("60")
        s.fields(("After (seconds)", self.away_after_field, MARGIN + 20, NUMBER_W))
        return view

    @objc.python_method
    def prepare_pairing(self, port: int) -> None:
        """Runs on a worker thread: reading the Keychain and probing the network can wait, and none of that may happen on the main
        thread, where waiting freezes the whole app."""
        try:
            url = remote.mac_url(port)
            token = get_key("remote") or remote.new_token()  # a first view creates the token too
            if get_key("remote") is None:
                set_key("remote", token)
            result = (url, token, "")
        except (OSError, RuntimeError) as problem:
            result = (None, "", f"Could not start a pairing: {problem}")
        AppHelper.callAfter(self.pairing_ready, result)

    @objc.python_method
    def pairing_ready(self, result) -> None:
        self.pairing_busy = False
        url, token, error = result
        if error:
            self.remote_token_status.setStringValue_(error)
        elif url is None:
            self.remote_token_status.setStringValue_("No pairing code: neither Tailscale nor the LAN answered")
        else:
            self.remote_token_status.setStringValue_("")
            self.show_pair_qr(remote.pairing_payload(url, token), f"{url}\n{token}")

    @objc.python_method
    def show_pair_qr(self, payload: str, note: str) -> None:
        png = remote.qr_png(payload)
        image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
        if getattr(self, "pair_window", None) is None:
            self.build_pair_window()
        self.pair_image_view.setImage_(image)
        self.pair_text.setStringValue_(note)
        self.pair_window.center()
        self.pair_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def showPairing_(self, sender):
        # One window: the QR (what the phone scans) and the same payload as text, for typed entry. The slow parts run off the
        # main thread (prepare_pairing), and pairing_ready shows the window when they are done.
        if getattr(self, "pairing_busy", False):
            return
        self.pairing_busy = True
        self.remote_token_status.setStringValue_("Preparing the pairing code…")
        threading.Thread(target=self.prepare_pairing, args=(self.remote_port(),), daemon=True, name="cornet-pair-prepare").start()

    @objc.python_method
    def build_pair_window(self) -> None:
        self.pair_window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 300, 400), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False)
        self.pair_window.setReleasedWhenClosed_(False)
        self.pair_window.setCollectionBehavior_(NSWindowCollectionBehaviorManaged | NSWindowCollectionBehaviorFullScreenNone)
        self.pair_window.setTitle_("Pair a phone")
        content = self.pair_window.contentView()
        self.pair_image_view = NSImageView.alloc().initWithFrame_(NSMakeRect(38, 140, 224, 224))
        content.addSubview_(self.pair_image_view)
        self.pair_text = label("", 16, 70, 268, 60, size=10, quiet=True)
        self.pair_text.setSelectable_(True)
        self.pair_text.setLineBreakMode_(0)  # a long token wraps instead of being cut off
        content.addSubview_(self.pair_text)
        content.addSubview_(label("Scan with the Cornet app, or type both lines.", 16, 46, 268, 16,
                                  size=10, quiet=True))

    def rotateToken_(self, sender):
        # A fresh token invalidates every paired phone: only the new QR connects.
        set_key("remote", remote.new_token())
        self.remote_token_status.setStringValue_("New pairing token saved; pair again")

    @objc.python_method
    def token_status_line(self) -> str:
        return ("Pairing token saved in the Keychain" if get_key("remote")
                else "No pairing token yet (created the first time Remote is saved)")
