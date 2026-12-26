"""Cornet menu bar app: status item, settings window, voice loop on a background thread."""

import faulthandler
import multiprocessing
import os
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path

# The bundled Python has no certificate store of its own, so on a Mac without a developer's OpenSSL every https call
# (the model, the update check) fails with CERTIFICATE_VERIFY_FAILED. macOS always ships this file.
if os.path.exists("/etc/ssl/cert.pem"):
    os.environ.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")

from AppKit import (
    NSScreen,
    NSAlert,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSMenu,
    NSMenuItem,
    NSStatusBar,
    NSVariableStatusItemLength,
    NSWorkspace,
)
from Foundation import NSObject, NSURL
from PyObjCTools import AppHelper

from cornet.app.card.ask_overlay import AskOverlay
from cornet.loop.voice_loop import voice_loop
from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
from ApplicationServices import AXIsProcessTrusted
from cornet.app.draw_overlay import DrawOverlay
from Quartz import CGPreflightListenEventAccess, CGPreflightScreenCaptureAccess
from cornet.app.notch import make_overlay, screen_under_cursor
from cornet.app.notice_card import NoticeCards
from cornet.settings import load_settings, save_settings
from cornet.app.settings_window.window import SettingsWindow
from cornet.workflows import bus


class Handler(NSObject):
    # Attributes (overlay, status_item, status_menu_item, settings_window) are set after alloc().init().

    def setStatus_(self, text):
        self.status_menu_item.setTitle_("ready" if text == "working-end" else text)
        self.overlay.update(text)
        if getattr(self, "guide", None):
            self.guide.status(text)   # the welcome window's last step follows what the voice loop is doing

    def screensChanged_(self, notification):
        """A display was connected or removed (or the arrangement changed): every window Cornet keeps on screen is placed again for the
        displays that exist now, so nothing stays where a display that is gone used to be."""
        for name, fix in (("notch", lambda: self.overlay.place(screen_under_cursor())),
                          ("drawing", lambda: self.drawing.set_screen(1)),
                          ("card", lambda: self.ask_ui.relayout(animate=False) if self.ask_ui.bubble is not None and self.ask_ui.bubble.isVisible() else None),
                          ("notices", lambda: self.notices.layout())):
            try:
                fix()
            except Exception as problem:
                log_startup(f"screens changed: {name}: {problem}")
        log_startup(f"screens changed: {len(NSScreen.screens())} display(s)")

    def setCaption_(self, text):
        self.overlay.caption(text)

    def openLicenses_(self, sender):
        # The notices ship inside the app (beside models.toml); when running from source there is nothing to open.
        from cornet.paths import ROOT
        path = ROOT / "THIRD_PARTY_NOTICES.txt"
        if path.exists():
            NSWorkspace.sharedWorkspace().openFile_(str(path))

    def sendDiagnostics_(self, sender):
        # A zip of the logs and versions, secrets removed, on the Desktop and selected in Finder. Nothing is sent anywhere.
        from cornet.app import diagnostics
        try:
            bundle = diagnostics.make_bundle(Path.home() / "Desktop")
        except OSError as problem:
            alert = NSAlert.alloc().init()
            alert.setMessageText_("Could not make the diagnostics file")
            alert.setInformativeText_(str(problem))
            alert.runModal()
            return
        NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(bundle))])

    def checkForUpdates_(self, sender):
        from cornet.app import updater
        if not updater.check_for_updates():
            alert = NSAlert.alloc().init()
            alert.setMessageText_("Updates are not set up in this build")
            alert.runModal()

    def toggleLogin_(self, sender):
        # Open at login, through the system's own switch (it also appears in System Settings > General > Login Items).
        from cornet.app import login_item
        try:
            login_item.set_enabled(login_item.status() != "enabled")
        except login_item.LoginItemError as problem:
            alert = NSAlert.alloc().init()
            alert.setMessageText_("Could not change Open at Login")
            alert.setInformativeText_(str(problem))
            alert.runModal()
        sender.setState_(1 if login_item.status() == "enabled" else 0)

    def connectClaude_(self, sender):
        # Installs the cornet-away command, Claude Code's hooks and the skill that arms a session. It edits
        # ~/.claude/settings.json (with a backup), so it says what it will do and waits for a yes.
        from cornet.tools import harness
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Let Claude Code ping you through Cornet?")
        alert.setInformativeText_(
            "Cornet will add a small command (~/.cornet/bin/cornet-away), three hooks (Stop, Notification, PermissionRequest) "
            "to ~/.claude/settings.json (a backup is kept), and a skill that lets you arm one session by saying "
            "\"I'm going afk, ping me through Cornet\".\n\nNothing happens in a session you did not arm.")
        alert.addButtonWithTitle_("Connect")
        alert.addButtonWithTitle_("Cancel")
        if alert.runModal() != 1000:   # NSAlertFirstButtonReturn
            return
        try:
            result = "\n".join(harness.install())
        except (OSError, ValueError) as problem:   # unreadable or malformed settings.json: nothing was half-written
            result = f"Could not connect: {problem}"
        done = NSAlert.alloc().init()
        done.setMessageText_("Claude Code")
        done.setInformativeText_(result)
        done.runModal()

    def openSettings_(self, sender):
        self.settings_window.show()

    def menuNeedsUpdate_(self, menu):
        # The Recent Conversations and Recent Pages submenus are filled each time they open, with the newest first.
        import time
        from cornet import conversations
        menu.removeAllItems()
        if str(menu.title()) == "Recent Pages":
            from cornet.app.pages import artifact
            pages = artifact.recent(10)
            if not pages:
                empty = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("No pages yet", None, "")
                empty.setEnabled_(False)
                menu.addItem_(empty)
            for name, title, saved in pages:
                item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(f"{title}  ({time.strftime('%b %d, %H:%M', time.localtime(saved))})", "openPage:", "")
                item.setTarget_(self)
                item.setRepresentedObject_(name)
                menu.addItem_(item)
            return
        found = conversations.recent(10)
        if not found:
            empty = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("No conversations yet", None, "")
            empty.setEnabled_(False)
            menu.addItem_(empty)
        for conversation_id, title, updated in found:
            when = time.strftime("%b %d, %H:%M", time.localtime(updated))
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(f"{title}  ({when})", "openConversation:", "")
            item.setTarget_(self)
            item.setRepresentedObject_(conversation_id)
            menu.addItem_(item)

    def openPage_(self, sender):
        from cornet.app.pages import artifact
        from cornet.app.pages import artifact_window
        loaded = artifact.load(str(sender.representedObject()))
        if loaded is not None:
            artifact_window.shared().show(*loaded)

    def openConversation_(self, sender):
        self.ask_ui.reopen_conversation(str(sender.representedObject()))

    def openLastConversation_(self, sender):
        """The most recent conversation, on the card and ready for a reply; with none yet, an empty card."""
        from cornet import conversations
        found = conversations.recent(1)
        if found:
            self.ask_ui.reopen_conversation(found[0][0])
        else:
            self.ask_ui.new_session_card()

    def newSession_(self, sender):
        self.ask_ui.new_session_card()


def build_menu(handler: Handler) -> NSMenu:
    menu = NSMenu.alloc().init()

    handler.status_menu_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Starting…", None, "")
    handler.status_menu_item.setEnabled_(False)
    menu.addItem_(handler.status_menu_item)
    menu.addItem_(NSMenuItem.separatorItem())

    settings = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Settings…", "openSettings:", ",")
    settings.setTarget_(handler)
    menu.addItem_(settings)
    last = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Open Last Conversation", "openLastConversation:", "")
    last.setTarget_(handler)
    menu.addItem_(last)
    fresh = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("New Session", "newSession:", "")
    fresh.setTarget_(handler)
    menu.addItem_(fresh)
    recent = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Recent Conversations", None, "")
    recent_menu = NSMenu.alloc().initWithTitle_("Recent Conversations")
    recent_menu.setDelegate_(handler)
    recent.setSubmenu_(recent_menu)
    menu.addItem_(recent)
    pages = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Recent Pages", None, "")
    pages_menu = NSMenu.alloc().initWithTitle_("Recent Pages")
    pages_menu.setDelegate_(handler)
    pages.setSubmenu_(pages_menu)
    menu.addItem_(pages)
    licenses = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Open Source Licenses…", "openLicenses:", "")
    licenses.setTarget_(handler)
    menu.addItem_(licenses)
    claude = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Connect Claude Code…", "connectClaude:", "")
    claude.setTarget_(handler)
    menu.addItem_(claude)
    menu.addItem_(NSMenuItem.separatorItem())
    login = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Open at Login", "toggleLogin:", "")
    login.setTarget_(handler)
    try:
        from cornet.app import login_item
        login.setState_(1 if login_item.status() == "enabled" else 0)
    except Exception:   # running from source: the switch only exists for the app bundle
        pass
    menu.addItem_(login)
    updates = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Check for Updates…", "checkForUpdates:", "")
    updates.setTarget_(handler)
    menu.addItem_(updates)
    diagnostics = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Send Diagnostics…", "sendDiagnostics:", "")
    diagnostics.setTarget_(handler)
    menu.addItem_(diagnostics)
    menu.addItem_(NSMenuItem.separatorItem())

    menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Quit Cornet", "terminate:", "q"))
    return menu


def build_edit_menu() -> NSMenu:
    # Menu bar apps have no main menu, so Cmd+V has nothing to route through. This hidden Edit menu supplies it.
    main_menu = NSMenu.alloc().init()
    edit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Edit", None, "")
    edit = NSMenu.alloc().initWithTitle_("Edit")
    for title, action, key in [("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"),
                               ("Select All", "selectAll:", "a")]:
        edit.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key))
    edit_item.setSubmenu_(edit)
    main_menu.addItem_(edit_item)
    return main_menu


def run_on_main(fn, *args):
    # Keyboard and mouse calls must run on the AppKit main thread (macOS aborts otherwise).
    done = threading.Event()
    box = {}

    def run():
        try:
            box["result"] = fn(*args)
        except Exception as e:  # re-raised on the calling thread below
            box["error"] = e
        finally:
            done.set()

    AppHelper.callAfter(run)
    done.wait()
    if "error" in box:
        raise box["error"]
    return box.get("result")


LOG_LIMIT = 1_000_000  # bytes; a log past this is moved aside at the next launch


def rotate(path: Path, limit: int = LOG_LIMIT) -> None:
    # One generation is enough for diagnosing a bad launch: path becomes path.old, replacing the previous one.
    try:
        if path.exists() and path.stat().st_size > limit:
            path.replace(path.with_name(path.name + ".old"))
    except OSError:
        pass  # a log that cannot be trimmed must not stop the app


def log_startup(text: str) -> None:
    path = Path.home() / "Library/Application Support/Cornet/startup.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")


def record_error(text: str) -> None:
    # Keep the last error in settings so it can be copied from the settings window.
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_settings({**load_settings(), "last_error": f"{stamp}  {text}"})


def run_voice(handler: Handler) -> None:
    def status(text: str) -> None:
        handler.performSelectorOnMainThread_withObject_waitUntilDone_("setStatus:", text, False)

    def caption(text: str) -> None:
        handler.performSelectorOnMainThread_withObject_waitUntilDone_("setCaption:", text, False)

    try:
        voice_loop(load_settings, status, caption, run_on_main, record_error, drawing=handler.drawing,
                   ask_ui=handler.ask_ui, notices=handler.notices)
    except Exception as e:  # show failures (e.g. missing permission) in the menu bar
        status(f"error: {e}")


CRASH_LOG = Path.home() / "Library/Application Support/Cornet/crash.log"
_crash_log = None  # the open file stays referenced for the life of the process


def watch_for_crashes() -> None:
    # macOS crash reports name the native frames but never the Python line. On a hard crash (bad memory, or the
    # SIGTRAP PyObjC dies with when it touches a freed Objective-C object) this writes the Python stack of every
    # thread here, then lets the process die as usual so the system crash report is still produced.
    global _crash_log
    try:
        CRASH_LOG.parent.mkdir(parents=True, exist_ok=True)
        rotate(CRASH_LOG)
        rotate(CRASH_LOG.parent / "startup.log")
        _crash_log = open(CRASH_LOG, "a")
        _crash_log.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S} pid {os.getpid()}\n")
        _crash_log.flush()
        faulthandler.enable(file=_crash_log, all_threads=True)
        faulthandler.register(signal.SIGTRAP, file=_crash_log, all_threads=True, chain=True)
    except OSError as problem:  # diagnostics must never stop the app from starting
        print(f"crash log unavailable: {problem}")


def main() -> None:
    if "--selftest" in sys.argv:   # a signed-bundle check, no windows: see selftest.py
        from cornet.app import selftest
        sys.exit(selftest.main())
    watch_for_crashes()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # menu bar only, no Dock icon
    app.setMainMenu_(build_edit_menu())

    handler = Handler.alloc().init()
    handler.status_menu_item = None
    try:
        from cornet.app import updater
        updater.start()   # does nothing unless this build embeds Sparkle (CORNET_SPARKLE=1)
    except Exception as problem:
        log_startup(f"updater: {problem}")
    handler.overlay = make_overlay()  # the notch UI on whichever display is in use
    handler.overlay.on_stop = lambda: bus.stop_jobs and bus.stop_jobs()   # the stop icon on the notch while a job runs: stops the jobs, not the person's own request
    handler.drawing = DrawOverlay()
    handler.ask_ui = AskOverlay.alloc().init()
    handler.notices = NoticeCards()
    handler.settings_window = SettingsWindow.alloc().init()
    bus.open_settings = lambda tab="Workflows": run_on_main(handler.settings_window.show, tab)
    handler.settings_window.notices = handler.notices   # the Allow / Deny card for a phone that wants to pair
    from AppKit import NSApplicationDidChangeScreenParametersNotification, NSNotificationCenter
    NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(handler, "screensChanged:", NSApplicationDidChangeScreenParametersNotification, None)

    handler.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    handler.status_item.button().setTitle_("Cornet")
    handler.status_item.setMenu_(build_menu(handler))

    # Nothing asks macOS for anything here: each permission is asked for in its own step of the welcome window (onboarding.py), just after it
    # says why. Everything about permissions is written to startup.log, so a launch can be diagnosed afterwards.
    log_startup("launch: mic status = " + str(AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio))
                + f"; pid {os.getpid()}; exe {sys.executable}")
    log_startup(f"accessibility trusted={AXIsProcessTrusted()}, input monitoring={CGPreflightListenEventAccess()}")
    try:   # the accessibility tool: found inside the app, and allowed to read other apps from here?
        from cornet.tools.desktop import Desktop
        tool = Desktop()
        log_startup("agent-desktop: " + (f"{tool.binary}, {tool.permissions()}" if tool.available() else "NOT FOUND"))
    except Exception as problem:
        log_startup(f"agent-desktop check failed: {problem}")
    from cornet.app import selfhide
    from cornet.app import accent
    accent.apply(load_settings())   # the dot and trail colour, before the drawing overlay is made
    selfhide.sync(load_settings())   # before any window is made: shows Cornet in screen recordings when that is on
    from cornet.app import legal, onboarding
    log_startup(f"screen recording granted={CGPreflightScreenCaptureAccess()}")
    started: list = []

    def start_voice() -> None:   # once the terms are agreed, never before: nothing is heard or sent until then
        if not started:
            started.append(True)
            threading.Thread(target=run_voice, args=(handler,), daemon=True).start()

    handler.guide = None
    if not legal.needed(load_settings()):
        start_voice()
    if onboarding.steps(load_settings(), onboarding.Onboarding.granted(), onboarding.Onboarding.think_ready()):   # the first run, new terms or a missing permission: one welcome window
        handler.guide = onboarding.Onboarding(handler, start_voice)
        AppHelper.callAfter(handler.guide.show)   # "onboarded" is saved when it is finished, not when it opens: quitting in the middle (macOS asks for a reopen after Screen Recording) shows it again where it was
    elif hasattr(handler.overlay, "greet"):
        AppHelper.callLater(0.6, handler.overlay.greet)   # the name in the notch, once, when the app has started
    app.run()


if __name__ == "__main__":
    multiprocessing.freeze_support()  # frozen app: worker processes must not re-run main()
    main()
