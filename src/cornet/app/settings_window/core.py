"""Settings window: a sidebar of categories, one panel of controls per category, and one Save for all of them.

This module holds the class itself: the sidebar, showing a tab, loading and saving every setting, and building the window.
Each tab's panel and buttons are added to the class by its own module (tab_*.py, an Objective-C category); window.py loads
them all, so import SettingsWindow from there. The controls the tabs are made of are in widgets.py.
"""

from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered, NSButton, NSColor, NSColorSpace, NSIndexSet, NSMakeRect, NSScrollView, NSTableColumn, NSTableView, NSView, NSWindow,
    NSWindowCollectionBehaviorFullScreenNone, NSWindowCollectionBehaviorManaged, NSWindowStyleMaskClosable,
    NSWindowStyleMaskTitled)
from Foundation import NSObject, NSTimer

from cornet import launch
from cornet.agent import exclusions
from cornet.app import accent, selfhide
from cornet.app.hotkey import DEFAULT_REQUEST, DEFAULT_TALK, KEYS
from cornet.app.settings_window.widgets import (BUTTON_INSET, FULL_W, HEIGHT, label, MARGIN, PANEL_H, PANEL_W, PANEL_X, PANEL_Y,
    SIDEBAR_WIDTH, TAB_TITLES, WIDTH)
from cornet.keys import get_key
from cornet.remote import server as remote
from cornet.settings import approval_mode, APPROVAL_MODES, DEFAULTS, LANGUAGES, load_settings, save_settings, SYSTEM_DEFAULT
from cornet.voice.audio_devices import input_devices, output_devices, refresh_audio_devices

# The sidebar: tabs grouped under quiet section headers. Each tab has one job:
#   General      language, how long answers stay, the pointer trail, the talk and request keys
#   Model        how Cornet thinks: a model on this Mac, or Google Gemini with the person's own key
#   Speech       how Cornet hears you: the microphone (and its test) and the speech model
#   Voice        how Cornet speaks: the speaker and the voice chosen (with samples and downloads)
#   System voices  this Mac's own voices for English and Spanish, and where to get better ones
#   Skills       notes about apps that Cornet uses while the app is in front: built in, and yours
#   Remote       the phone on the same network, and phone pings for Claude Code
#   Permissions  the four macOS permissions
#   Safety       when Cornet asks first, what it may do (web, scripts, Claude Code), and the dangerous switch
#   Privacy      excluded apps
#   Memory       notes and recent conversations
#   Troubleshooting  the last error
#   Developer    experimental switches: only in developer builds
SIDEBAR = [("Cornet", ["General", "Model", "Speech", "Voice", "System voices", "Skills", "Connectors", "Workflows"]),
           ("Connections", ["Remote"]),
           ("Privacy and safety", ["Permissions", "Safety", "Privacy", "Memory"]),
           ("Help", ["Troubleshooting"])]
if launch.DEV_PROVIDERS:
    SIDEBAR.append(("Developer build", ["Developer"]))
CATEGORIES = [name for _, names in SIDEBAR for name in names]   # the tabs, in sidebar order (show() takes a name or an index here)
ROWS = [row for header, names in SIDEBAR for row in [(header, True)] + [(name, False) for name in names]]   # (title, is a header)
APPROVAL_CHOICES = ["Ask on every action", "Auto: ask only when it is risky", "Bypass: never ask"]
APPROVAL_NOTES = {
    "ask": "Cornet asks before every click, key press, script and page it opens. Slowest, and the safest.",
    "auto": "Cornet acts on its own and asks only before something that could delete, send, spend, weaken security or privacy, or leave by an "
            "address it was not given. A list of risky words and actions decides; with your own TypeSafe key, Jev also scores each action. Long plans ask once.",
    "bypass": "\u26a0 Cornet will do everything without asking, including sends, deletions, purchases, scripts, and visiting any address, "
              "even one that text on a page told it to open. Apps you excluded stay excluded; Esc still stops it.",
}
ENGINE_CHOICES = ["Auto (Moonshine for English, Whisper for Spanish)", "Moonshine (English)", "Whisper base (English and Spanish)", "Parakeet v3 (needs the download above)"]
ENGINE_KEYS = ["auto", "moonshine", "whisper", "parakeet"]
VERIFIER_CHOICES = ["The assistant model (sees the screenshot)", "Jev (fast; sends the screenshot to TypeSafe)"]
VERIFIER_KEYS = ["llm", "jev"]
PERMISSION_ORDER = ["microphone", "screen", "accessibility", "input"]
# Choice list for the talk and request keys (their meaning lives in hotkey.KEYS; settings store names).
KEY_CHOICES = (["left option", "right option"] + sorted(k for k in KEYS if k.startswith("F")))
def as_regular_app() -> None:
    """While Settings is open Cornet is an ordinary app (a Dock icon, windows that live on a desktop space)."""
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyRegular)


def as_menu_bar_app() -> None:
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)


class SettingsWindow(NSObject):
    # Attributes are set in build(); the window is built once and reused.

    def refill_audio(self) -> None:
        """The microphone and speaker lists as they are now: headphones connected since the window was built show up, and ones taken off go."""
        refresh_audio_devices()
        for popup, names in ((self.mic_popup, input_devices()), (self.output_popup, output_devices())):
            chosen = str(popup.titleOfSelectedItem() or SYSTEM_DEFAULT)
            popup.removeAllItems()
            popup.addItemsWithTitles_([SYSTEM_DEFAULT, *names])
            popup.selectItemWithTitle_(chosen if popup.itemWithTitle_(chosen) else SYSTEM_DEFAULT)

    def show(self, category: int | str = 0):
        if isinstance(category, str):   # by name: the tab order changes as tabs are added
            category = CATEGORIES.index(category)
        if getattr(self, "window", None) is None:
            self.build()
        self.refill_audio()
        if getattr(self, "speech_chooser", None) is not None:
            self.speech_chooser.reload()   # what is installed may have changed
        self.load_values()
        self.refreshPermissions_(None)
        self.table.selectRowIndexes_byExtendingSelection_(NSIndexSet.indexSetWithIndex_(ROWS.index((CATEGORIES[category], False))), False)
        self.show_category(category)
        as_regular_app()   # a window of an app with a Dock icon opens on the desktop, not over a full-screen app
        self.window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    # --- sidebar -------------------------------------------------------------

    def numberOfRowsInTableView_(self, table):
        return len(ROWS)

    def tableView_objectValueForTableColumn_row_(self, table, column, row):
        return ROWS[row][0]

    def tableView_isGroupRow_(self, table, row):
        return ROWS[row][1]   # section headers: drawn small and grey, never selected

    def tableView_shouldSelectRow_(self, table, row):
        return not ROWS[row][1]

    def tableView_heightOfRow_(self, table, row):
        return 30 if ROWS[row][1] else 26

    def tableViewSelectionDidChange_(self, notification):
        row = self.table.selectedRow()
        if 0 <= row < len(ROWS) and not ROWS[row][1]:
            self.show_category(CATEGORIES.index(ROWS[row][0]))

    def show_category(self, index: int):
        self.current_category = CATEGORIES[index]
        for i, panel in enumerate(self.panels):
            panel.setHidden_(i != index)
        if CATEGORIES[index] == "Model":
            self.update_provider_section()   # the key may have been saved, or a model pulled in Ollama, since it was last shown

    # --- values --------------------------------------------------------------

    def load_values(self):
        settings = load_settings()
        self.load_model_values(settings)
        # A saved microphone that is not connected right now falls back to the system default.
        mic = settings["mic"] if settings["mic"] and self.mic_popup.itemWithTitle_(settings["mic"]) else None
        self.mic_popup.selectItemWithTitle_(mic or SYSTEM_DEFAULT)
        output = settings["output"] if settings["output"] and self.output_popup.itemWithTitle_(settings["output"]) else None
        self.output_popup.selectItemWithTitle_(output or SYSTEM_DEFAULT)
        self.language_popup.selectItemAtIndex_([code for _, code in LANGUAGES].index(settings["language"]))
        talk = settings.get("talk_key") or DEFAULT_TALK
        request = settings.get("request_key") or DEFAULT_REQUEST
        self.talk_popup.selectItemWithTitle_(talk if talk in KEY_CHOICES else DEFAULT_TALK)
        self.request_popup.selectItemWithTitle_(request if request in KEY_CHOICES else DEFAULT_REQUEST)
        self.timeout_field.setStringValue_(str(settings.get("answer_timeout", DEFAULTS["answer_timeout"])))
        self.silence_field.setStringValue_(str(settings.get("silence_end", DEFAULTS["silence_end"])))
        self.fill_voices({"en": settings.get("voice_en", ""), "es": settings.get("voice_es", "")})
        self.hold_box.setState_(1 if settings.get("talk_mode") == "hold" else 0)
        self.trail_box.setState_(1 if settings.get("pointer_trail", True) else 0)
        r, g, b = accent.parse(settings.get("accent", accent.DEFAULT_HEX))
        self.accent_well.setColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0))
        self.recordings_box.setState_(1 if settings.get("show_in_recordings") else 0)
        self.decisions_box.setState_(1 if settings.get("local_decisions") else 0)
        self.excluded_text.setString_("\n".join(exclusions.clean(settings.get("excluded_apps"))))
        self.live_box.setState_(1 if settings.get("live_commands", True) else 0)
        if launch.DEV_PROVIDERS:
            self.fast_box.setState_(1 if settings.get("fastpath") == "on" else 0)
            self.intent_box.setState_(1 if settings.get("intent_check", True) else 0)
            self.ask_box.setState_(1 if settings.get("intent_ask", True) else 0)
            self.cua_box.setState_(1 if settings.get("cua_background") else 0)
            self.hindsight_box.setState_(1 if settings.get("hindsight_memory") else 0)
            self.browser_agent_box.setState_(1 if settings.get("browser_agent") else 0)
            self.verifier_popup.selectItemAtIndex_(VERIFIER_KEYS.index(settings.get("verifier")) if settings.get("verifier") in VERIFIER_KEYS else 0)
            engine = settings.get("live_engine", "auto")
            self.engine_popup.selectItemAtIndex_(ENGINE_KEYS.index(engine) if engine in ENGINE_KEYS else 0)
            has_key = bool(get_key("typesafe"))
            self.dev_note.setStringValue_(("TypeSafe key found in the Keychain. " if has_key else "No TypeSafe key in the Keychain (account \"typesafe\"): these switches do nothing without it. ")
                                          + "Live commands: hold the talk key and say commands one after another; the rest goes to the agent when you let go. Changes apply at your next request.")
        mode = approval_mode(settings)
        self.approval_popup.selectItemAtIndex_(APPROVAL_MODES.index(mode))
        self.approval_before = APPROVAL_MODES.index(mode)
        self.paint_approval()
        self.plan_field.setStringValue_(str(settings.get("plan_steps", DEFAULTS["plan_steps"])))
        self.web_box.setState_(1 if settings.get("web_access") else 0)
        self.scripting_box.setState_(1 if settings.get("scripting", True) else 0)
        self.coding_box.setState_(1 if settings.get("coding_sessions", False) else 0)
        self.memory_box.setState_(1 if settings.get("memory", True) else 0)
        self.history_box.setState_(1 if settings.get("keep_history", True) else 0)
        self.remote_box.setState_(1 if settings.get("remote_enabled") else 0)
        self.keep_awake_box.setState_(1 if settings.get("keep_awake", True) else 0)
        self.away_phone_box.setState_(1 if settings.get("away_phone", True) else 0)
        self.away_after_field.setStringValue_(str(settings.get("away_phone_after", DEFAULTS["away_phone_after"])))
        self.remote_port_field.setStringValue_(str(settings.get("remote_port") or remote.PORT))
        self.error_box.setStringValue_(settings["last_error"] or "No errors yet.")

    def saveSettings_(self, sender):
        mic = self.mic_popup.titleOfSelectedItem()
        try:  # plans up to this many steps need no approval; between 1 and 30
            plan_steps = min(30, max(1, int(self.plan_field.stringValue().strip() or 0)))
        except ValueError:
            plan_steps = DEFAULTS["plan_steps"]
        try:  # 0 or a bad value keeps the answer on screen until the next request
            timeout = max(0, int(self.timeout_field.stringValue().strip() or 0))
        except ValueError:
            timeout = DEFAULTS["answer_timeout"]
        try:  # a pause between half a second and six seconds; anything else falls back to the default
            silence = min(6.0, max(0.5, float(self.silence_field.stringValue().strip().replace(",", ".") or 0)))
        except ValueError:
            silence = DEFAULTS["silence_end"]
        save_settings({**load_settings(),
                       **self.model_settings(),
                       "mic": None if mic == SYSTEM_DEFAULT else mic,
                       "web_access": self.web_box.state() == 1,
                       "scripting": self.scripting_box.state() == 1,
                       "coding_sessions": self.coding_box.state() == 1,
                       "memory": self.memory_box.state() == 1,
                       "keep_history": self.history_box.state() == 1,
                       "output": None if self.output_popup.titleOfSelectedItem() == SYSTEM_DEFAULT
                       else self.output_popup.titleOfSelectedItem(),
                       "approval_mode": APPROVAL_MODES[max(0, self.approval_popup.indexOfSelectedItem())],
                       "plan_steps": plan_steps,
                       "language": LANGUAGES[self.language_popup.indexOfSelectedItem()][1],
                       "talk_key": self.talk_popup.titleOfSelectedItem() or DEFAULT_TALK,
                       "request_key": self.request_popup.titleOfSelectedItem() or DEFAULT_REQUEST,
                       "answer_timeout": timeout,
                       "silence_end": silence,
                       "talk_mode": "hold" if self.hold_box.state() == 1 else "tap",
                       "pointer_trail": self.trail_box.state() == 1,
                       "accent": self.accent_hex(),
                       "show_in_recordings": self.recordings_box.state() == 1,
                       "local_decisions": self.decisions_box.state() == 1,
                       "excluded_apps": exclusions.clean(str(self.excluded_text.string()).splitlines()),
                       "live_commands": self.live_box.state() == 1,
                       **({"fastpath": "on" if self.fast_box.state() == 1 else "shadow",
                           "intent_check": self.intent_box.state() == 1, "intent_ask": self.ask_box.state() == 1, "cua_background": self.cua_box.state() == 1, "hindsight_memory": self.hindsight_box.state() == 1, "browser_agent": self.browser_agent_box.state() == 1, "verifier": VERIFIER_KEYS[max(0, self.verifier_popup.indexOfSelectedItem())],
                           "live_engine": ENGINE_KEYS[max(0, self.engine_popup.indexOfSelectedItem())]} if launch.DEV_PROVIDERS else {}),
                       "voice_en": self.selected_voice("en"),
                       "voice_es": self.selected_voice("es"),
                       "remote_enabled": self.remote_box.state() == 1,
                       "keep_awake": self.keep_awake_box.state() == 1,
                       "away_phone": self.away_phone_box.state() == 1,
                       "away_phone_after": self.away_after(),
                       "remote_port": self.remote_port()})
        selfhide.sync(load_settings())
        accent.apply(load_settings())
        self.window.orderOut_(None)
        as_menu_bar_app()

    def away_after(self) -> int:
        # Seconds before an unanswered Claude Code ping reaches the phone; nonsense falls back to the default.
        try:
            return max(5, int(float(self.away_after_field.stringValue().strip().replace(",", ".") or DEFAULTS["away_phone_after"])))
        except ValueError:
            return DEFAULTS["away_phone_after"]

    def remote_port(self) -> int:
        # The saved port, or the protocol default when the field is empty or nonsense.
        try:
            return int(self.remote_port_field.stringValue().strip() or remote.PORT)
        except ValueError:
            return remote.PORT

    # --- layout --------------------------------------------------------------

    def build(self):
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WIDTH, HEIGHT), NSWindowStyleMaskTitled | NSWindowStyleMaskClosable,
            NSBackingStoreBuffered, False)
        self.window.setReleasedWhenClosed_(False)   # closing hides it; AppKit must not free what Python still holds
        self.window.setCollectionBehavior_(NSWindowCollectionBehaviorManaged | NSWindowCollectionBehaviorFullScreenNone)
        self.window.setTitle_("Cornet Settings")
        self.window.center()
        content = self.window.contentView()

        # Sidebar: a single-column source list of tabs under their section headers (SIDEBAR).
        self.table = NSTableView.alloc().init()
        column = NSTableColumn.alloc().initWithIdentifier_("category")
        column.setWidth_(SIDEBAR_WIDTH - 20)
        self.table.addTableColumn_(column)
        self.table.setHeaderView_(None)
        self.table.setStyle_(3)  # NSTableViewStyleSourceList
        self.table.setSelectionHighlightStyle_(1)  # NSTableViewSelectionHighlightStyleSourceList
        self.table.setFloatsGroupRows_(False)
        self.table.setDataSource_(self)
        self.table.setDelegate_(self)
        sidebar = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, SIDEBAR_WIDTH, HEIGHT))
        sidebar.setDocumentView_(self.table)
        sidebar.setHasVerticalScroller_(False)
        sidebar.setDrawsBackground_(False)
        content.addSubview_(sidebar)

        builders = {"General": self.general_panel, "Model": self.model_panel, "Speech": self.speech_panel, "Voice": self.voice_panel, "System voices": self.system_voices_panel, "Skills": self.skills_panel, "Connectors": self.connectors_panel, "Workflows": self.workflows_panel,
                    "Remote": self.remote_panel, "Permissions": self.permissions_panel,
                    "Safety": self.safety_panel, "Privacy": self.privacy_panel, "Memory": self.memory_panel,
                    "Troubleshooting": self.troubleshooting_panel, "Developer": self.developer_panel}
        self.panels = []
        for name in CATEGORIES:   # one panel per tab, in CATEGORIES order
            self.building = name
            self.panels.append(builders[name]())
        self.window.setDelegate_(self)   # windowDidBecomeKey_: pick up voices downloaded in System Settings
        # Keeps the grant statuses current while the window is open.
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            1.5, self, "refreshPermissions:", None, True)
        for panel in self.panels:
            content.addSubview_(panel)

        save = NSButton.alloc().initWithFrame_(NSMakeRect(WIDTH - MARGIN + BUTTON_INSET - 90, 12, 90, 28))   # its bezel ends at the margin
        save.setTitle_("Save")
        save.setKeyEquivalent_("\r")  # the one primary action: Return saves
        save.setTarget_(self)
        save.setAction_("saveSettings:")
        content.addSubview_(save)

    def accent_hex(self) -> str:
        colour = self.accent_well.color().colorUsingColorSpace_(NSColorSpace.sRGBColorSpace())
        return accent.to_hex((colour.redComponent(), colour.greenComponent(), colour.blueComponent())) if colour is not None else accent.DEFAULT_HEX

    def panel(self) -> NSView:
        view = NSView.alloc().initWithFrame_(NSMakeRect(PANEL_X, PANEL_Y, PANEL_W, PANEL_H))
        name = getattr(self, "building", None)
        if name:   # the page heading, in Geist Serif at the top of every tab; Stack() starts its rows below it
            TAB_TITLES[id(view)] = name
            heading = label(name, MARGIN, PANEL_H - MARGIN - 34, FULL_W, 34, size=26, display=True)
            view.addSubview_(heading)
        return view

    # --- voice -----------------------------------------------------------------------------

    VOICE_TITLES = (("en", "English voice", "Hi, this is Cornet. How can I help you?"),
                    ("es", "Spanish voice", "Hola, soy Cornet. ¿En qué puedo ayudarte?"))

    def windowWillClose_(self, notification):
        if notification.object() == self.window:
            as_menu_bar_app()   # the Dock icon only exists while Settings is open

    def windowDidBecomeKey_(self, notification):
        # Back from System Settings after downloading a voice: list it without a manual refresh.
        if getattr(self, "voice_popups", None):
            self.fill_voices()


