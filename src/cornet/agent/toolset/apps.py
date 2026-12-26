"""Tools that open apps and links, arrange windows, run scripts and hand work to a coding session."""

import time

from strands import tool

from cornet.agent import exclusions, fastpath
from cornet.agent.toolset.common import allowed_url


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def run_script(language: str, code: str, purpose: str, restart: str = "") -> str:
        """Do something with a script instead of clicking, where the system or an app offers one. language is applescript or jxa
        (control an app that has scripting: Finder, Mail, Notes, Safari, Calendar, Music...), defaults (one `defaults` command to
        read or change a preference, such as `read com.apple.dock autohide` or `write com.apple.dock autohide -bool true`) or
        shortcuts (`list` or `run <name>` for a shortcut the user made). purpose is a short phrase saying what it is for, shown to
        the user. restart is Dock, Finder or SystemUIServer, to restart it after a preference change so it takes effect. Reading
        runs at once; anything that changes something asks the user first; shell commands, administrator rights, passwords and
        the network are not allowed. Returns what the script printed."""
        return cornet.observed("ran", lambda: cornet.act_fn("run_script", {"language": language, "code": code, "purpose": purpose, "restart": restart}),
                                key=("run_script", language.lower(), code))

    @tool
    def code_task(project: str, task: str) -> str:
        """Hand a software development task to Claude Code, which builds, runs and fixes things in a project's folder: building an
        app, installing it on a phone with adb, running tests, fixing a bug. project is the folder name under the user's dev folder
        (for example imprtr). task is what to do in the user's own words, with the details a developer needs (which device, which
        branch). Always asks the user first, and each command Claude Code wants to run comes to them as an Approve / Deny card. It
        can take minutes. Returns what the session reported. Use it only for development work, never for things the screen,
        a script or the browser can do."""
        return cornet.observed("ran", lambda: cornet.act_fn("code_task", {"project": project, "task": task}), key=("code_task", project.lower(), task))

    @tool
    def open_app(name: str) -> str:
        """Open an application by name. Needs the user's confirmation."""
        if fastpath.norm(name).replace(".app", "").strip() in fastpath.EXCLUDED:
            return "Not opened: the person excluded that app in Settings > Privacy, so Cornet does not open or look at it."
        cornet.act_fn("open_app", {"name": name})
        wanted = fastpath.norm(name).replace(" ", "")
        front = ""
        for _ in range(8):   # the app comes to the front on its own a moment later: look for it, up to two seconds
            time.sleep(0.25)
            front = cornet.front_app() or ""
            try:   # macOS's own answer, which does not depend on the app having an on-screen window
                from AppKit import NSWorkspace
                active = NSWorkspace.sharedWorkspace().frontmostApplication()
                active_name = str(active.localizedName()) if active is not None else ""
            except Exception:
                active_name = ""
            for seen in (active_name, front):
                flat = fastpath.norm(seen).replace(" ", "")
                if seen and wanted and (wanted in flat or flat in wanted):
                    cornet.opened_ok += 1   # the code has seen it: a plain "open it" request needs no further check
                    cornet.last_opened = seen
                    return f"opened: {seen} is now in front"
        try:
            similar = [app for app in fastpath.matching_apps(name, fastpath.app_names()) if fastpath.norm(app) != fastpath.norm(name)]
        except Exception:
            similar = []
        hint = f" Apps with a similar name: {', '.join(similar)}: if the person meant one of those, open it instead." if similar else ""
        return (f"opened {name}, but it is not in front (the front app is {front or 'unknown'}); it may have no window, or live in the menu bar.{hint}")

    @tool
    def open_url(url: str) -> str:
        """Open a web link (http or https) in the browser, or a System Settings page (x-apple.systempreferences:...), at once.
        The quickest way to a settings page: Bluetooth is x-apple.systempreferences:com.apple.BluetoothSettings. Needs the
        user's confirmation."""
        if not allowed_url(url):
            return "Not opened: only web links and System Settings pages can be opened this way."
        cornet.act_fn("open_url", {"url": url})
        time.sleep(1.0)
        return "opened"

    @tool
    def tile_windows(left_app: str, right_app: str) -> str:
        """Put two apps side by side: left_app fills the left half of the screen and right_app the right half.
        Opens an app if it is not running."""
        for name in (left_app, right_app):
            if exclusions.blocked(name):
                return exclusions.REFUSE_APP.format(name)
        return cornet.arrange_fn("tile", {"left": left_app, "right": right_app})

    @tool
    def place_window(app: str, side: str) -> str:
        """Move an app's window to the left half or the right half of the screen, or maximize it.
        side is left, right or maximize."""
        if exclusions.blocked(app):
            return exclusions.REFUSE_APP.format(app)
        return cornet.arrange_fn("place", {"app": app, "side": side})

    return [run_script, code_task, open_app, open_url, tile_windows, place_window]
