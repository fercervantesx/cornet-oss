"""The welcome window: the first run, one thing at a time. The terms, how Cornet thinks (a model on this Mac, or a Gemini key of the person's own),
then each of the four permissions (explained just before macOS asks, ticked when granted), and a first try. Nothing asks anything before its step.
On later launches the same window opens only when the terms changed, how Cornet thinks is not set up (the key is gone) or a permission is missing,
shows just that, and closes itself.

The window is a web view (pages/welcome_page.py) that draws what this module tells it; the choosing of steps and the words are plain functions
(steps, current, done, page_state) so they can be tested without a window. The real work (the macOS prompts) is in permissions.py, the model
download in agent/local_model.py and the key check in loop/providers.py."""

from __future__ import annotations

import threading
import time
import webbrowser

import objc
import WebKit  # noqa: F401  (loads the WKScriptMessageHandler protocol the bridge adopts)
from AppKit import NSApp, NSApplication, NSBackingStoreBuffered, NSColor, NSMakeRect, NSObject, NSRunLoop, NSTimer, NSWindow
from Foundation import NSRunLoopCommonModes
from PyObjCTools import AppHelper

from cornet.agent import chatgpt_auth, local_model
from cornet.app import accent, legal, permissions, selfhide
from cornet.app.pages import welcome_page
from cornet.app.pages.artifact_window import Guard
from cornet.errors import provider_refusal, UserError
from cornet.keys import get_key, set_key
from cornet.loop import providers
from cornet.settings import load_settings, PROVIDER_EXAMPLES, save_settings

ORDER = ("microphone", "accessibility", "input", "screen")
STEPS = ("welcome", "think", *ORDER, "try")   # "think" right after the terms: a model download then runs while the permissions are granted
W, H = 600, 640

# step -> words. {key} is the talk key; "after" is the button once macOS has been asked (or refused before) and only the person can go on.
COPY = {
    "welcome": {"title": "Hi, I'm Cornet.", "body": "Hold a key, say what you want, and I'll do it on your Mac.",
                "primary": "Continue", "secondary": "Quit"},
    "think": {"title": "Choose how I think.",
              "body": "I need an AI model to understand what you say and what's on your screen. You can change this later in Settings.",
              "primary": "", "secondary": "Not now"},
    "microphone": {"title": "First, let me hear you.",
                   "body": "I only listen while you hold {key}. Your Mac will ask next: choose Allow.",
                   "primary": "Allow microphone", "after": "Open System Settings", "wait": "Waiting for you to choose Allow…"},
    "accessibility": {"title": "Let me click and type for you.",
                      "body": "So I can press buttons, type and use menus when you ask. Your Mac will open Settings: switch Cornet on, then come back here.",
                      "primary": "Allow Accessibility", "after": "Open System Settings", "wait": "Waiting for you to switch Cornet on…"},
    "input": {"title": "Hear {key} from any app.",
              "body": "So I notice it even when you're in another app. I only react to my own keys. Your Mac will open Settings: switch Cornet on under Input Monitoring, then come back here.",
              "primary": "Allow keyboard access", "after": "Open System Settings", "wait": "Waiting for you to switch Cornet on under Input Monitoring…"},
    "screen": {"title": "Now, let me see what you see.",
               "body": "So I know where to click. This is the last one: Cornet reopens once, and you pick up right here.",
               "primary": "Allow Screen Recording", "after": "Reopen Cornet", "wait": "Switch Cornet on in System Settings, then reopen it."},
    "try": {"title": "Try it.", "body": "Hold {key} and say “Open Notes”. Prefer typing? Press F4.", "primary": "", "secondary": "Skip"},
    "done": {"title": "You're all set.",
             "body": "I live in your menu bar. Hold {key} whenever you need me. You can change how I sound in Settings.",
             "primary": "Start using Cornet", "secondary": ""},
}
EYEBROW = {"welcome": "Welcome", "think": "How I think", "try": "Try it", "done": "All set"}
KEY_CAPS = {"left option": ("⌥", "Left Option"), "right option": ("⌥", "Right Option")}


def done(step: str, settings: dict, granted: dict[str, bool], ready: bool) -> bool:
    if step == "welcome":
        return not legal.needed(settings)
    if step in granted:
        return granted[step]
    if step == "think":
        return ready   # a Gemini key is saved, or the model on this Mac is downloaded (or its download has started)
    return bool(settings.get("tried"))


def steps(settings: dict, granted: dict[str, bool], ready: bool = True) -> list[str]:
    """What the window goes through. The first run: everything, how Cornet thinks too (shown as set up when it is). Later: only what is
    missing (empty = show nothing), and that includes how Cornet thinks only when it is no longer set up: with no key (deleted) and no
    model, Cornet cannot answer."""
    if not settings.get("onboarded"):
        return list(STEPS)
    return [s for s in ("welcome", "think", *ORDER) if not done(s, settings, granted, ready)]


def current(wanted: list[str], cursor: str, is_done) -> str | None:
    """The step to show: the terms first while they are not agreed, then the first not-done step at or after the cursor (a step the
    person put off with "Not now" is behind it). None: nothing is left."""
    if cursor == "done":
        return None
    if "welcome" in wanted and not is_done("welcome"):
        return "welcome"
    start = wanted.index(cursor) if cursor in wanted else 0
    return next((s for s in wanted[start:] if not is_done(s)), None)


def using_line(settings: dict) -> str:
    """What is set up to answer, in a few words, for the model step when it already is."""
    provider, model_id = settings.get("provider"), settings.get("model_id", "")
    if provider == "local":
        return f"On this Mac: {local_model.find(model_id).name}"
    if provider == "gemini":
        return "Google Gemini, with your key"
    if provider == "chatgpt":
        return f"Your ChatGPT plan: {model_id}"
    from cornet.settings import PROVIDERS
    name = next((n for n, code in PROVIDERS if code == provider), "")
    return f"{name}: {model_id}" if model_id else name


def key_cap(name: str) -> tuple[str, str]:
    return KEY_CAPS.get(name, ("", name.upper() if name.startswith("F") else name.title()))


def talk_state(status: str) -> str:
    if status.startswith("loading"):
        return "loading"
    if status.startswith("listening"):
        return "listening"
    if status in ("thinking", "speaking") or status.startswith("working"):
        return "thinking"
    return "ready"


GEMINI_FINE = ("Free keys have daily limits. If you turn on billing at Google, Google charges you, not Cornet. "
               "On the free tier Google may use what you send to improve its products.")


CHATGPT_BODY = ("Use the AI in your ChatGPT plan. Sign in with your ChatGPT account; no key needed. Needs ChatGPT Go, Plus, Pro or Business. "
                "Your screenshots and what you ask go to OpenAI.")


def think_view(model, key_note: tuple[str, str], model_note: tuple[str, str], chatgpt_note: tuple[str, str] = ("", ""),
               installed: list | None = None, using: str = "", active: str = "", chatgpt_model: str = "") -> dict:
    """The cards of the "think" step. Each note is (a line under its card, "wait" | "ok" | ""). Never holds the key or a token.
    While the ChatGPT sign-in waits for the browser ("wait"), its button cancels it. `installed` is what this Mac can run now (None: not looked
    at yet), `using` the model saved, `model` the one Cornet downloads itself when the person asks for it. `active` is the card already set up
    ("local", "gemini", "chatgpt" or ""): it is marked, and says so in its own status line unless something newer is to be said there."""
    waiting = chatgpt_note[1] == "wait"
    if active == "chatgpt" and not chatgpt_note[0]:
        chatgpt_note = (f"✓  Signed in · {chatgpt_model}" if chatgpt_model else "✓  Signed in", "ok")
    if active == "gemini" and not key_note[0]:
        key_note = ("✓  Your key is saved", "ok")
    if active == "local" and not model_note[0]:
        model_note = ("✓  In use", "ok")

    def row(m) -> dict:
        level, sentence = local_model.fit(m)
        usable = local_model.can_look(m)
        note = "Can't see the screen: Cornet needs a model that can see images and use tools." if not usable else "" if level == "ok" else sentence
        return {"id": m.id, "name": m.name, "size": f"{m.gb:.1f} GB" if m.gb else "", "using": m.id == using, "usable": usable, "note": note}

    return {"local": {"title": "On this Mac", "status": model_note[0], "kind": model_note[1], "looking": installed is None, "using": active == "local",
                      "pick": "Choose a model…",
                      "models": [row(m) for m in installed or []],
                      "body": "Private and free: nothing leaves your Mac. I'm slower this way, and I make more mistakes.",
                      "none": "No model on this Mac yet. Ollama, LM Studio and other apps run them: install one, download a model in it, and it shows up here by itself. "
                              "Other apps can serve one too: load a model there, and if it asks for an API key, paste it in Settings > Model.",
                      "ollama": "Set up Ollama", "more": "Get more models in Ollama",
                      "own": f"Or download {model.name} into Cornet ({model.gb:.1f} GB)"},
            "gemini": {"title": "With Google Gemini", "button": "Save", "status": key_note[0], "kind": key_note[1], "using": active == "gemini",
                       "field": "Paste a new key to replace it" if active == "gemini" else "Paste your key",
                       "body": "Faster and smarter. You use your own free key from Google, and Google answers. Your screenshots and what you ask go to Google.",
                       "link": "Get my free key",
                       "step1": ": sign in with your Google account and press Create API key (that's Google's name for it).",
                       "step2": "2. Copy the key and paste it here."},
            "chatgpt": {"title": "With your ChatGPT plan", "body": CHATGPT_BODY, "using": active == "chatgpt",
                        "button": "Cancel" if waiting else "Sign in again" if active == "chatgpt" else chatgpt_auth.SIGN_IN,
                        "act": "chatgpt_cancel" if waiting else "chatgpt", "status": chatgpt_note[0], "kind": chatgpt_note[1]},
            "fine": GEMINI_FINE, "other": "Use another AI provider…"}   # Claude, OpenAI, OpenRouter or a server of the person's own: in Settings


def page_state(wanted: list[str], step: str, settings: dict, granted: dict[str, bool], ready: bool, asked: bool = False, restart: bool = False,
               talk: str = "ready", key_note: tuple[str, str] = ("", ""), model_note: tuple[str, str] = ("", ""), just_done: bool = False,
               chatgpt_note: tuple[str, str] = ("", ""), installed: list | None = None) -> dict:
    """Everything the page draws for one step. `model_note` is the model download's line (the try step shows it while the model is not ready)."""
    key_name = settings.get("talk_key") or "left option"
    key = key_cap(key_name)
    copy = dict(COPY[step])
    for field in ("title", "body"):
        copy[field] = copy[field].format(key=key[1])
    permission = permissions.PERMISSIONS[step][0] if step in ORDER else ""
    nth = [s for s in wanted if s in ORDER]
    copy["eyebrow"] = (f"Permissions · {nth.index(step) + 1} of {len(nth)}" if step in nth else EYEBROW.get(step, ""))
    copy["act"], copy["secondary_act"] = {"welcome": ("agree", "quit"), "think": ("", "later"), "try": ("", "later"),
                                          "done": ("finish", "")}.get(step, ("allow", "later"))
    status, kind = "", ""
    if step in ORDER:
        copy["secondary"] = "Not now"
        if restart:   # granted, and macOS counts it from the next start
            copy["title"], copy["body"], copy["primary"], copy["act"] = "Allowed.", "One quick reopen and Cornet can see your screen. You pick up right where you are.", "Reopen Cornet", "reopen"
        elif asked or permissions.denied(step):
            copy["primary"], copy["act"] = copy["after"], ("reopen" if step == "screen" else "settings")
            status, kind = copy["wait"], "wait"
        if just_done:
            status, kind = f"✓  {permission} is on", "ok"
    elif step == "think" and ready:   # already set up: said so, and the person goes on when they want (or changes it above)
        copy["primary"], copy["act"] = "Continue", "think_ok"
        if settings.get("provider") not in ("local", "gemini", "chatgpt"):   # Claude, OpenAI, OpenRouter, a server: no card of its own
            status, kind = f"✓  {using_line(settings)}", "ok"
    elif step == "try":
        status, kind = {"loading": ("Getting ready…", "wait"), "listening": ("I'm listening…", "wait"), "thinking": ("On it…", "wait")}.get(
            talk, (f"Hold {key[1]} and speak.", ""))
        if model_note[0]:   # a model on this Mac that is still coming down: nothing can be answered before it is here
            status, kind = (f"Still {model_note[0].lower()}", "wait") if model_note[1] == "wait" else model_note
    if just_done and step in ("welcome", "think"):
        status, kind = ("✓  Agreed", "ok") if step == "welcome" else ("✓  Ready", "ok")
    if step == "done":
        copy["secondary"] = ""
    return {"step": step, "steps": wanted, "done": {s: done(s, settings, granted, ready) for s in wanted}, "copy": copy, "key": list(key),
            "permission": permission, "status": status, "status_kind": kind, "talk": talk, "step_done": just_done,
            "think": think_view(local_model.suggested(), key_note, model_note, chatgpt_note, installed,
                                settings.get("model_id", "") if settings.get("provider") == "local" else "",
                                active=settings.get("provider", "") if ready and settings.get("provider") in ("local", "gemini", "chatgpt") else "",
                                chatgpt_model=settings.get("model_id", "") if settings.get("provider") == "chatgpt" else "") if step == "think" else None,
            "fine": legal.SUMMARY if step == "welcome" else ""}


class Ticker(NSObject):
    callback = None

    def tick_(self, timer):
        if self.callback:
            self.callback()


class Loader(Guard):
    """The page's navigation rules (the artifact window's), and a word when it has loaded."""
    on_load = None

    def webView_didFinishNavigation_(self, view, navigation):
        if self.on_load:
            self.on_load()


class Closer(NSObject):
    controller = None

    def windowShouldClose_(self, window):
        """Only the person's own click on the red button comes here. Not windowWillClose_: macOS also closes the window when it quits Cornet
        itself (the Screen Recording "Quit & Reopen"), and that must not count as the guide having been seen."""
        self.controller.closed()
        return True


class Bridge(NSObject, protocols=[objc.protocolNamed("WKScriptMessageHandler")]):
    controller = None

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        body = message.body()
        self.controller.act(str(body.get("do", "")) if body is not None else "", body)


class Onboarding:
    def __init__(self, handler, start_voice):
        self.handler, self.start_voice = handler, start_voice
        self.window = self.view = self.timer = None
        self.loaded = self.leaving = self.holding = False
        self.cursor = load_settings().get("onboarding_step", "")
        self.asked: set[str] = set()
        self.celebrated: set[str] = set()
        self.ready = self.think_ready()
        self.settled, self.think_ack = self.ready, False   # set up before the window opened: the model step waits for Continue instead of going by
        self.key_note = self.model_note = self.chatgpt_note = ("", "")   # (a line, "wait" | "ok" | ""): under the Gemini card, about the model download, under the ChatGPT card
        self.chatgpt_cancel = None   # set while the ChatGPT sign-in waits for the browser
        self.checking = self.downloading = False
        self.installed_models: list | None = None   # what this Mac can run now, asked in the background while the think step shows
        self.polled_at, self.polling = 0.0, False
        self.talk = "ready"
        self.pushed = ""
        self.last_step = None
        self.last_granted: dict[str, bool] = {}
        self.screen_at_launch = permissions.is_granted("screen")
        self.repair = bool(load_settings().get("onboarded"))
        self.wanted = steps(load_settings(), self.granted(), self.ready)

    @staticmethod
    def granted() -> dict[str, bool]:
        return {name: permissions.is_granted(name) for name in ORDER}

    @staticmethod
    def think_ready() -> bool:
        """Cornet can answer: a Gemini key is saved, or the chosen model on this Mac is downloaded (or its download has started), or another
        provider has what it needs: a key and a model (Anthropic, OpenAI, OpenRouter), or an address and a model (a custom server), or a ChatGPT sign-in that
        may use the plan and a model."""
        settings = load_settings()
        provider = settings.get("provider")
        if provider == "gemini":
            return bool(get_key("gemini"))
        if provider == "local":
            model = local_model.find(settings.get("model_id", ""))
            return local_model.downloaded(model) or local_model.SERVER.running(model)
        if provider in ("anthropic", "openai", "openrouter"):
            return bool(get_key(provider) and settings.get("model_id"))
        if provider == "custom":
            return bool(settings.get("base_url", "").strip() and settings.get("model_id"))
        if provider == "chatgpt":
            return bool(settings.get("model_id")) and chatgpt_auth.status() == "ready"
        return False

    def show(self) -> None:
        from cornet.app.draw_overlay import DOT_POINTS, POINTER_POINTS
        from cornet.app.settings_window.core import as_regular_app
        if not self.wanted:
            return
        style = 1 | 2   # titled, closable
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, W, H), style, NSBackingStoreBuffered, False)
        self.window.setTitle_("Welcome to Cornet")
        self.window.setTitlebarAppearsTransparent_(True)
        self.window.setTitleVisibility_(1)   # hidden
        self.window.setReleasedWhenClosed_(False)
        dark = "Dark" in str(NSApp.effectiveAppearance().name())
        paper = (0x11, 0x11, 0x0F) if dark else (0xFA, 0xF9, 0xF5)   # the page's own background, so there is no flash before it loads
        self.window.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(*(c / 255 for c in paper), 1.0))
        self.window.setAlphaValue_(0.0)
        self.window.center()
        selfhide.register(self.window)   # the model never sees this window during the try
        self.closer = Closer.alloc().init()
        self.closer.controller = self
        self.window.setDelegate_(self.closer)
        config = WebKit.WKWebViewConfiguration.alloc().init()
        config.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
        self.bridge = Bridge.alloc().init()
        self.bridge.controller = self
        config.userContentController().addScriptMessageHandler_name_(self.bridge, "cornet")
        self.view = WebKit.WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, W, H), config)
        self.view.setValue_forKey_(False, "drawsBackground")
        self.guard = Loader.alloc().init()
        self.guard.on_load = self.page_loaded
        self.view.setNavigationDelegate_(self.guard)
        self.view.setUIDelegate_(self.guard)
        self.view.setAutoresizingMask_(18)
        self.window.setContentView_(self.view)
        self.view.loadHTMLString_baseURL_(welcome_page.page(accent.to_hex(accent.current), DOT_POINTS, POINTER_POINTS), None)
        self.ticker = Ticker.alloc().init()
        self.ticker.callback = self.refresh
        self.timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(1.0, self.ticker, "tick:", None, True)
        NSRunLoop.mainRunLoop().addTimer_forMode_(self.timer, NSRunLoopCommonModes)
        as_regular_app()   # a Dock icon to come back to from System Settings

    def page_loaded(self) -> None:
        self.loaded = True
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)
        self.window.animator().setAlphaValue_(1.0)
        self.refresh()

    def is_done(self, step: str, settings: dict, granted: dict[str, bool]) -> bool:
        if step == "think" and self.settled and not self.think_ack:
            return False
        if step == "screen" and not self.screen_at_launch:
            return False   # macOS counts Screen Recording from the next start: until then it is not done
        return done(step, settings, granted, self.ready)

    def refresh(self) -> None:
        if not self.loaded or self.holding or self.leaving or self.window is None:
            return
        settings, granted = load_settings(), self.granted()
        if any(ok and not self.last_granted.get(name, ok) for name, ok in granted.items()):   # allowed in System Settings: come back to the front
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            self.window.makeKeyAndOrderFront_(None)
        self.last_granted = granted
        step = current(self.wanted, self.cursor, lambda s: self.is_done(s, settings, granted)) or "done"
        self.window.setSharingType_(1 if step != "try" or selfhide.enabled else 0)   # 1 ReadOnly: filmable; 0 None: the model never sees it during the try
        if step == "think":
            self.poll_models()
        if self.last_step and step != self.last_step and self.last_step != "done" and self.last_step not in self.celebrated \
                and (self.is_done(self.last_step, settings, granted) or (self.last_step == "screen" and granted["screen"])):
            self.celebrated.add(self.last_step)   # a step finished: its tick shows for a moment before the next one slides in
            self.holding = True
            self.push(page_state(self.wanted, self.last_step, settings, granted, self.ready, just_done=True, talk=self.talk, installed=self.installed_models))
            AppHelper.callLater(0.8, self.release)
            return
        self.last_step = step
        if not self.repair and step != "done" and step != settings.get("onboarding_step"):
            save_settings({**settings, "onboarding_step": step})
        if step == "done" and self.repair:
            self.push(page_state(self.wanted, step, settings, granted, self.ready))
            AppHelper.callLater(1.4, self.finish)
            return
        restart = step == "screen" and granted["screen"] and not self.screen_at_launch
        self.push(page_state(self.wanted, step, settings, granted, self.ready, asked=step in self.asked, restart=restart,
                             talk=self.talk, key_note=self.key_note, model_note=self.model_note, chatgpt_note=self.chatgpt_note,
                             installed=self.installed_models))

    def poll_models(self) -> None:
        """What this Mac can run is asked of Ollama and the cache in the background, about every two seconds while this step shows, so a model
        pulled in Ollama appears in the list by itself. The page is redrawn only when the list changes."""
        if self.polling or time.time() - self.polled_at < 2:
            return
        self.polling, self.polled_at = True, time.time()

        def run() -> None:
            found = local_model.installed()
            changed = found != self.installed_models
            self.installed_models = found
            self.polling = False
            if changed:
                AppHelper.callAfter(self.refresh)

        threading.Thread(target=run, daemon=True, name="cornet-models").start()

    def release(self) -> None:
        self.holding = False
        self.refresh()

    def push(self, state: dict) -> None:
        text = welcome_page.state_json(state)
        if text != self.pushed:
            self.pushed = text
            self.view.evaluateJavaScript_completionHandler_(f"render({text})", None)

    def status(self, text: str) -> None:
        """The voice loop's status (menubar.Handler.setStatus_): the try step follows it."""
        self.talk = talk_state(text)
        self.refresh()

    def act(self, what: str, body=None) -> None:
        step = self.last_step or ""
        if what == "agree":
            legal.agree()
            self.start_voice()   # not before: nothing may be heard or sent until the terms are agreed
        elif what == "quit":
            NSApp.terminate_(None)
        elif what == "terms":
            webbrowser.open(legal.TERMS_URL)
            webbrowser.open(legal.PRIVACY_URL)
        elif what == "allow":
            self.asked.add(step)
            permissions.request(step)
        elif what == "settings":
            permissions.open_settings_pane(step)
            if step == "accessibility":
                permissions.reveal_app()   # a build that is not in the list yet can be dragged in
        elif what == "reopen":
            self.leaving = True
            save_settings({**load_settings(), "onboarding_step": step})
            permissions.relaunch()
        elif what in ("later", "other"):
            if what == "other":
                self.handler.settings_window.show("Model")   # the person chooses there (a key, or a server); this step is put off like "Not now"
            self.cursor = self.wanted[self.wanted.index(step) + 1] if step in self.wanted[:-1] else "done"
        elif what == "think_ok":
            self.think_ack = True
        elif what == "local":
            self.download_model()
        elif what == "ollama":
            webbrowser.open(local_model.OLLAMA_PAGE)
        elif what == "pick":
            self.pick_model(str(body.get("id", "")) if body is not None else "")
        elif what == "get_key":
            webbrowser.open(providers.GEMINI_KEY_PAGE)
        elif what == "save_key":
            self.save_key(str(body.get("key", "")).strip() if body is not None else "")
        elif what == "chatgpt":
            self.sign_in_chatgpt()
        elif what == "chatgpt_cancel" and self.chatgpt_cancel is not None:
            self.chatgpt_cancel.set()
        elif what == "finish":
            self.finish()
        self.refresh()

    def pick_model(self, model_id: str) -> None:
        """The person chose a model this Mac can run (one in Ollama, or one Cornet has downloaded): it is used from now on and the step is done.
        A download of another model that was coming down is cancelled."""
        chosen = next((m for m in self.installed_models or [] if m.id == model_id and local_model.can_look(m)), None)
        if chosen is None:
            return
        if self.downloading:
            local_model.SERVER.stop()   # the download thread then ends with "cancelled", which is not shown as an error
        save_settings({**load_settings(), "provider": "local", "model_id": chosen.id})
        self.model_note = ("", "")
        self.ready = True

    def download_model(self) -> None:
        """Starts the model on this Mac (the download, then loading it) in the background: the guide goes on while it comes down."""
        if self.downloading:
            return
        model = local_model.suggested()
        if not local_model.enough_disk(model):
            self.model_note = (f"Not enough free disk space ({local_model.free_disk_gb():.0f} GB free).", "")
            return
        self.downloading = True
        save_settings({**load_settings(), "provider": "local", "model_id": model.id})   # chosen now: the step is done once the download has started
        self.ready = True
        self.model_note = ("Getting the model ready…", "wait")

        def progress(fraction: float, phase: str) -> None:
            self.model_note = (f"Downloading: {fraction * 100:.0f}%" if phase == "downloading" else "Getting the model ready…", "wait")
            AppHelper.callAfter(self.refresh)

        def run() -> None:
            try:
                local_model.SERVER.start(model, progress)
                self.model_note = ("", "")   # ready
            except Exception as problem:   # shown on the page, not raised
                self.model_note = ("" if str(problem) == "cancelled" else f"The download stopped: {problem}", "")
            self.downloading = False
            AppHelper.callAfter(self.refresh)

        threading.Thread(target=run, daemon=True, name="cornet-first-model").start()

    def save_key(self, key: str) -> None:
        """Checks the pasted key with Google and keeps it in the Keychain. The key is never put in what the page is sent."""
        if self.checking or not key:
            return
        self.checking = True
        self.key_note = ("Checking your key…", "wait")

        def run() -> None:
            problem = providers.check_gemini_key(key)
            if not problem:
                try:
                    set_key("gemini", key)
                    saved = load_settings()   # this step says screenshots go to Google: that is the OK to send them
                    consented = saved.get("consented", [])
                    save_settings({**saved, "provider": "gemini", "model_id": PROVIDER_EXAMPLES["gemini"],
                                   "consented": consented if "gemini" in consented else [*consented, "gemini"]})
                    local_model.SERVER.stop()   # a model on this Mac that was coming down is not wanted now
                    self.model_note = ("", "")
                    self.ready = True
                    self.key_note = ("✓ Your key works. It's kept in your Mac's Keychain.", "ok")
                except Exception:
                    problem = "I couldn't keep the key in your Mac's Keychain. Try again."
            if problem:
                self.key_note = (problem, "")
            self.checking = False
            AppHelper.callAfter(self.refresh)

        threading.Thread(target=run, daemon=True, name="cornet-key-check").start()

    def sign_in_chatgpt(self) -> None:
        """Signs in with ChatGPT in the browser, then picks the first model the plan lists. The card says screenshots go to OpenAI: that is the OK
        to send them. A free account signs in but its plan can't be used: the card says so and the step stays."""
        if self.chatgpt_note[1] == "wait":
            return
        self.chatgpt_cancel = threading.Event()
        self.chatgpt_note = ("Waiting for you in the browser…", "wait")
        cancel = self.chatgpt_cancel

        def run() -> None:
            try:
                if chatgpt_auth.sign_in(cancel) != "ready":
                    self.chatgpt_note = (chatgpt_auth.STATUS_LINES["no_plan"], "")
                else:
                    found = chatgpt_auth.models()
                    if not found:
                        raise UserError("You're signed in, but ChatGPT listed no models for your plan. Try again later, or choose another way.")
                    saved = load_settings()
                    consented = saved.get("consented", [])
                    save_settings({**saved, "provider": "chatgpt", "model_id": found[0][0],
                                   "consented": consented if "chatgpt" in consented else [*consented, "chatgpt"]})
                    local_model.SERVER.stop()   # a model on this Mac that was coming down is not wanted now
                    self.model_note = ("", "")
                    self.ready = True
                    self.chatgpt_note = ("✓ You're using your ChatGPT plan. Manage it in ChatGPT under Settings > Usage.", "ok")
            except UserError as problem:   # shown on the page, not raised
                self.chatgpt_note = (str(problem), "")
            except Exception as problem:
                self.chatgpt_note = (provider_refusal(problem, "chatgpt") or "I couldn't finish signing in with ChatGPT. Try again in a moment.", "")
            AppHelper.callAfter(self.refresh)

        threading.Thread(target=run, daemon=True, name="cornet-chatgpt-sign-in").start()

    def finish(self) -> None:
        if self.window is None or self.leaving:
            return
        self.leaving = True
        save_settings({**load_settings(), "onboarded": True, "onboarding_step": ""})
        if self.timer is not None:
            self.timer.invalidate()
        self.view.configuration().userContentController().removeScriptMessageHandlerForName_("cornet")   # the handler holds this controller
        self.window.orderOut_(None)
        from cornet.app.settings_window.core import as_menu_bar_app
        as_menu_bar_app()
        if hasattr(self.handler.overlay, "greet"):
            self.handler.overlay.greet()   # the name in the notch ends the welcome

    def closed(self) -> None:
        if self.leaving:
            return
        if legal.needed(load_settings()):
            NSApp.terminate_(None)   # closing before agreeing is the same as quitting
        else:
            self.finish()
