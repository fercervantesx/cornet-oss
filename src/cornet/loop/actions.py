"""What the agent's tools call to act: mouse and keyboard on the main thread, the accessibility tool, the user's browser, pages in
Cornet's window, labels found on screen, and fresh screenshots."""

import importlib
import threading
import time

from AppKit import NSWorkspace
from Foundation import NSURL
from ApplicationServices import AXIsProcessTrusted

from cornet import launch, tracing
from cornet.agent import exclusions
from cornet.agent.observe import thumbnail
from cornet.app.pages import artifact
from cornet.loop.capture import capture, capture_region, encode, front_app_name, max_edge, to_points, widened
from cornet.loop.perform import perform, run_arrange
from cornet.loop.state import DESK
from cornet.tools import browser, browser_agent, coding, ocr, scripting
from cornet.tools.desktop import DesktopError

PHONE_FRAME_EVERY = 1.0   # seconds between the browser frames sent to the phone: it needs a glimpse, not a video


class ActionsMixin:
    """The callbacks VoiceLoop (voice_loop.py) gives the Cornet agent to act and to look."""

    def arrange(self, action: str, data: dict) -> str:
        return self.run_on_main(run_arrange, action, data)

    def desktop_act(self, action: str, data: dict) -> str:
        # Presses and typing through the accessibility tree. They are semantic (no cursor, no focus), so they run here,
        # not on the main thread. Failures come back as text for the model, which decides whether a retry is safe.
        if self.interrupt.is_set():
            return "stopped: the user pressed Esc"
        if not AXIsProcessTrusted():
            return "not done: Cornet needs Accessibility permission (System Settings > Privacy & Security > Accessibility)"
        try:
            if action == "press_control":
                return DESK.click(data["ref"])
            if action == "scroll_to":
                return DESK.scroll_to(data["ref"])
            if action == "choose_option":
                return DESK.select(data["ref"], data["option"])
            if action == "set_value":
                return DESK.set_value(data["ref"], data["value"])
            return DESK.type_text(data["ref"], data["text"])
        except DesktopError as error:
            if error.retry_safe:
                return f"not done ({error}). Nothing happened: read_app again and retry."
            return f"may or may not have happened ({error}). Check with read_app before trying again."

    def show_page(self, title: str, html: str) -> str:
        # A page Cornet wrote, in a window that cannot reach out (artifact.py, artifact_window.py).
        try:
            wrapped = artifact.wrap(html, title)
        except artifact.ArtifactError as problem:
            return f"not shown: {problem}"
        path = artifact.save(wrapped, title)

        def open_window() -> None:
            from cornet.app.pages import artifact_window
            artifact_window.shared().show(title, wrapped)

        self.run_on_main(open_window)
        if self.ask_ui is not None:
            self.run_on_main(self.ask_ui.note_page, title, path.name)   # a row in the conversation that opens it again
        time.sleep(1.5)   # let its script run, then ask it what went wrong
        found, answered = [], threading.Event()
        self.run_on_main(lambda: importlib.import_module("cornet.app.pages.artifact_window").shared().errors(lambda messages: (found.extend(messages), answered.set())))
        answered.wait(3)
        shown = f"shown in a window on the Mac (kept as {path.name})"
        if found:
            return shown + ". But its script reported errors, so it is probably broken; fix them and call show_page again: " + "; ".join(found[:4])[:600]
        return shown

    def take_over_browser(self, phone: bool = False) -> None:
        """The person took over from the preview: Cornet stops where it is (as for Esc: two hands on one page would fight) and the page it was on
        is opened in their own browser, on the Mac, or, from the phone, sent to the phone to open there."""
        self.interrupt.set()

        def open_page() -> None:
            url = browser_agent.current_url()   # a command to the browser: not on the main thread
            tracing.event("take_over", opened=bool(url), phone=phone)
            if not url:
                if phone and self.remote_server is not None:
                    self.remote_server.notify("error", text="there is no page open to take over")
            elif phone:
                if self.remote_server is not None:
                    self.remote_server.notify("page", url=url)
            else:
                self.run_on_main(lambda: NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url)))
        threading.Thread(target=open_page, daemon=True).start()

    def show_browser_frame(self, jpeg: bytes) -> None:
        """A frame of Cornet's browser for the card and, thinned out, for the phone."""
        if self.state["card"] and self.ask_ui is not None:
            self.run_on_main(self.ask_ui.show_preview, jpeg)
        if self.state["remote_on"] and self.remote_server is not None and time.monotonic() - self.state.get("phone_frame", 0.0) >= PHONE_FRAME_EVERY:
            self.state["phone_frame"] = time.monotonic()
            self.remote_server.notify("preview", jpeg=jpeg)

    def browser_op(self, op: str, data: dict) -> str:
        # The browser tools: the user's own browser, in the tab asked for, through its AppleScript support (browser.py).
        if not self.get_settings().get("browser_tools", True):
            return "browser tools are switched off in Cornet's settings: use the screen and the app's controls"
        if launch.DEV_PROVIDERS and self.get_settings().get("browser_agent") and browser_agent.find_binary():   # Cornet's own browser first (tools/browser_agent.py); the person's own only when it must (a refusal)
            browser_agent.PREVIEW = self.show_browser_frame if (self.state["card"] and self.ask_ui is not None) or self.state["remote_on"] else None
            if self.state["card"] and self.ask_ui is not None:
                self.ask_ui.take_over = self.take_over_browser   # the card's "take over" button
            try:
                return browser_agent.run(op, data)
            except (browser.BrowserError, KeyError, ValueError, IndexError) as problem:
                return f"not done: {problem}"
        running = [app.localizedName() for app in NSWorkspace.sharedWorkspace().runningApplications()]
        app = browser.pick_browser(front_app_name(), running, self.get_settings().get("browser", ""))
        if exclusions.blocked(app):
            return exclusions.REFUSE_APP.format(app)
        if app is None and op == "open":
            app = browser.default_browser()   # nothing is running: the Mac's default browser if Cornet can drive it, else Safari
        if app is None:
            return "no supported browser is open (Safari, Chrome, Edge, Brave or Arc): open one first"
        try:
            if op == "tabs":
                rows = browser.tabs(app)
                return f"{app}: " + ("\n".join(f"window {w} tab {t}: {title} - {url}" for w, t, title, url in rows) or "no tabs open")
            if op == "snapshot":
                text, _ = browser.snapshot(app)
                return text
            if op == "text":
                return browser.run_js(app, browser.TEXT_JS)
            if op == "open":
                browser.open_url(app, data["url"], bool(data.get("new_tab", True)))
                browser.wait_loaded(app)
                return f"opened {data['url']} in {app}"
            if op == "switch":
                browser.switch(app, int(data["window"]), int(data["tab"]))
                return f"tab {data['tab']} of window {data['window']} is in front"
            result = browser.run_js(app, browser.action_js(op, data))
            if (problem := browser.action_result(result)):
                return problem
            if op == "click":
                browser.wait_loaded(app, seconds=4.0)   # a click may have started loading another page
            if op == "click":   # where the click led: the model checks its own step, as a person would glance at the tab
                try:
                    return f"done ({result}). The page is now: {browser.run_js(app, browser.PAGE_JS)}"
                except browser.BrowserError:
                    pass
            return f"done ({result})"
        except browser.BrowserError as problem:
            return f"not done: {problem}"
        except (KeyError, ValueError) as problem:
            return f"not done: {problem}"

    def locate_label(self, text: str):
        # Where a named target is on the screen, as (x, y in screen points, what it is), or None: the accessibility tree first,
        # the words on the screen (OCR) second. The same lookup click_label uses, for the pointer.
        spot = DESK.locate(text, front_app_name()) if DESK.available() else None
        if spot is not None:
            return spot[0], spot[1], str(spot[2])
        hits = ocr.find(self.fresh_jpeg(), text)
        if not hits:
            return None
        line, fx, fy = hits[0]
        width, height = self.state["shown"]
        x, y = to_points(fx * width, fy * height, self.state["shown"], self.state["mon"], {"coord_space": "abs_resized"})
        return x, y, line

    def click_label(self, text: str) -> str:
        # A target named by its label: the accessibility tree first (any app has one), the words on the screen second (OCR).
        spot = DESK.locate(text, front_app_name()) if DESK.available() else None
        if spot is not None:
            result = self.run_on_main(perform, "click_screen", {"x": spot[0], "y": spot[1]}, self.state["shown"], self.state["mon"], self.state["profile"], self.interrupt.is_set)
            return result or f"clicked {spot[2]}"
        jpeg = self.fresh_jpeg()
        hits = ocr.find(jpeg, text)
        if not hits:
            return None
        line, fx, fy = hits[0]
        width, height = self.state["shown"]
        x, y = to_points(fx * width, fy * height, self.state["shown"], self.state["mon"], {"coord_space": "abs_resized"})
        result = self.run_on_main(perform, "click_screen", {"x": x, "y": y}, self.state["shown"], self.state["mon"], self.state["profile"], self.interrupt.is_set)
        return result or f"clicked the words {line!r}"

    def act(self, action: str, data: dict) -> str | None:
        if action == "code_task":
            if not self.get_settings().get("coding_sessions", False):
                return "coding sessions are switched off in Cornet's settings"
            if self.bridge is None:
                return "Cornet's connection for coding sessions is not running"
            folder, options = coding.resolve_project(str(data.get("project", "")))
            if folder is None:
                return "no project of that name under ~/dev" + (f" (did you mean {', '.join(options)}?)" if options else "")
            return coding.run(folder, str(data.get("task", "")), self.bridge.arm, self.bridge.disarm, self.interrupt.is_set)
        if action == "run_script":
            if not self.get_settings().get("scripting", True):
                return "scripts are switched off in Cornet's settings: use the screen and the app's controls"
            if scripting.classify(str(data.get("language", "")), str(data.get("code", "")), True).level == "blocked":
                return "not allowed"   # the gate already refused these; this is the last line of defence
            return scripting.run(str(data["language"]), str(data["code"]), str(data.get("restart", "")))
        if action == "click_label":
            return self.click_label(data["text"]) or "no control or visible text matched that label: check the spelling, scroll, or look again"
        if action in ("press_control", "type_into", "scroll_to", "choose_option", "set_value"):
            return self.desktop_act(action, data)
        return self.run_on_main(perform, action, data, self.state["shown"], self.state["mon"], self.state["profile"], self.interrupt.is_set)

    def fresh_jpeg(self) -> bytes:
        # A fresh capture for the check after an action: the region the no-talk conversation framed, or the screen.
        hidden = exclusions.showing(self.get_settings().get("excluded_apps"))
        if hidden:   # every later capture in a request, not only the first of a round, honours the excluded apps
            raise exclusions.AppShowing(hidden)
        if self.state.get("last_rect"):
            rect, monitor_index = self.state["last_rect"]
            img, mon = capture_region(widened(rect, monitor_index), monitor_index)   # the framed region and the whole front window
        else:
            img, mon = capture()
        jpeg, shown = encode(img, max_edge(self.state["profile"]))
        if self.state["remote_on"] and self.remote_server is not None:
            self.send_to_phone(jpeg)   # the phone watches the check too
        self.state.update(shown=shown, mon=mon)
        return jpeg

    def probe(self):
        # A small grey picture of the screen (or the framed region), cheap enough to take before and after every action.
        try:
            if self.state.get("last_rect"):
                rect, monitor_index = self.state["last_rect"]
                image, _ = capture_region(widened(rect, monitor_index), monitor_index)
            else:
                image, _ = capture()
            return thumbnail(image)
        except Exception:
            return None
