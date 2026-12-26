"""Operating apps through their accessibility trees, with the agent-desktop CLI (Vercel Labs, Apache-2.0).

Instead of looking at a picture and guessing pixel coordinates, the agent reads a text snapshot of an app's controls, each
with a reference (@s3f:e12), and acts on a reference. By default the tool acts semantically (an accessibility "press"):
it does not move the cursor or take focus. Every action reports whether it was delivered and whether repeating it is safe.

This module wraps the command line: it finds the binary, runs one command, and turns the JSON answer into either a short
text tree for the model or a DesktopError that says whether a retry is safe.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from cornet.paths import ROOT

TIMEOUT = 30.0        # seconds for one command
MAX_DEPTH = 24       # web pages nest deeply; the default of 10 hid the fields of a form inside an article
MAX_LINES = 300       # longest tree handed to the model; more is cut with a note on how to narrow it


class DesktopError(RuntimeError):
    def __init__(self, code: str, message: str = "", suggestion: str = "", retry_safe: bool = False, delivery: str = ""):
        text = f"{code}: {message}" if message else code
        super().__init__(text + (f" ({suggestion})" if suggestion else ""))
        self.code = code
        self.suggestion = suggestion
        self.retry_safe = retry_safe   # True only when the action certainly did not happen
        self.delivery = delivery       # "not_delivered", "delivered_unverified", ...


def find_binary() -> str | None:
    """The agent-desktop executable: an override, the copy in the app bundle, the copy fetched for development, or PATH."""
    override = os.environ.get("AGENT_DESKTOP_BIN")
    candidates = [Path(override)] if override else []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates += [base / "agent-desktop" / "agent-desktop", Path(sys.executable).parent.parent / "Resources" / "agent-desktop" / "agent-desktop"]
    candidates.append(ROOT / "vendor" / "agent-desktop" / "agent-desktop")
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return shutil.which("agent-desktop")


def outcome(data: dict) -> str:
    """One line for the model about what an action did, including whether repeating it would be safe."""
    disposition = data.get("disposition") or {}
    delivery = disposition.get("delivery", "delivered")
    if delivery == "delivered_unverified":
        return "done, but not verified: look at the app before repeating or reporting it"
    if delivery == "delivered":
        return "done"
    return f"{delivery}"


class Desktop:
    def __init__(self, binary: str | None = None, run=subprocess.run) -> None:
        self.binary = binary if binary is not None else find_binary()
        self._run = run
        self.names: dict[str, str] = {}   # ref -> "button 'Save'" from recent snapshots, to describe actions to the user

    def available(self) -> bool:
        return bool(self.binary)

    def call(self, *args: str, timeout: float = TIMEOUT) -> dict:
        """Runs one command and returns its data, or raises DesktopError."""
        if not self.binary:
            raise DesktopError("UNAVAILABLE", "the agent-desktop tool is not installed")
        try:
            done = self._run([self.binary, *args], capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise DesktopError("TIMEOUT", f"{args[0]} took longer than {timeout:.0f} s", delivery="delivered_unverified") from error
        try:
            envelope = json.loads(done.stdout)
        except ValueError as error:
            raise DesktopError("BAD_OUTPUT", (done.stderr or done.stdout or "no output")[:200].strip()) from error
        if not envelope.get("ok"):
            failure = envelope.get("error") or {}
            disposition = failure.get("disposition") or {}
            raise DesktopError(failure.get("code", "ERROR"), failure.get("message", ""), failure.get("suggestion", ""),
                               retry_safe=disposition.get("retry") == "safe", delivery=disposition.get("delivery", ""))
        return envelope.get("data") or {}

    # --- reading ---------------------------------------------------------------------------

    def render(self, data: dict, max_lines: int = MAX_LINES) -> str:
        """A snapshot as short indented text: `@ref role "name" = "value" [states]`, one control per line."""
        lines: list[str] = []
        away: list[bool] = []   # per line: is the control outside the visible part of the window (a long page below the fold)

        def walk(node: dict, depth: int) -> None:
            ref, name, value = node.get("ref_id"), node.get("name") or "", node.get("value")
            # Layout wrappers (a web page is full of unnamed groups) say nothing and cost a line each: look through them.
            wrapper = node.get("role") in ("group", "generic", "unknown", "section") and not name and value in (None, "")
            shown = bool(ref or name or value not in (None, "")) and not wrapper
            if shown:
                parts = [ref] if ref else []
                parts.append(node.get("role") or "element")
                if name:
                    parts.append(json.dumps(name, ensure_ascii=False))
                if value not in (None, ""):
                    parts.append("= " + json.dumps(str(value), ensure_ascii=False))
                if node.get("states"):
                    parts.append("[" + ", ".join(node["states"]) + "]")
                lines.append("  " * depth + " ".join(parts))
                away.append("offscreen" in (node.get("states") or []))
                if ref:
                    self.names[ref] = f"{node.get('role', 'element')} {name!r}" if name else str(node.get("role", "element"))
            for child in node.get("children", []):
                walk(child, depth + 1 if shown else depth)

        walk(data.get("tree") or {}, 0)
        window = (data.get("window") or {}).get("title", "")
        header = f"{data.get('app', '?')}" + (f', window "{window}"' if window else "") + \
                 f" (snapshot {data.get('snapshot_id', '?')}, {data.get('ref_count', 0)} controls)"
        if len(lines) > max_lines:
            # Over budget: what is on screen first (in page order), then as much of the rest as fits.
            seen = sum(1 for off in away if not off)
            room, taken, keep = max(0, max_lines - seen), 0, []
            for line, off in zip(lines, away):
                if not off and taken < max_lines:
                    keep.append(line)
                    taken += 1
                elif off and room > 0:
                    keep.append(line)
                    room -= 1
            hidden = len(lines) - len(keep)
            lines = keep[:max_lines] + ([f"... {hidden} more controls outside the visible area or beyond the limit: scroll_to a control, "
                                         "read one part with read_app(region=<ref>), or use find_control"] if hidden else [])
        if data.get("complete") is False:
            lines.append("(the tree was cut short by the app; read a smaller region)")
        return "\n".join([header, *lines])

    def front_window(self, app: str) -> str | None:
        """The id of the app's window the user is working in: the focused one that accessibility can read, else the largest one it
        can. `--app` alone may pick a toolbar or helper window that has no content (Chrome has several)."""
        try:
            data = self.call("list-windows", "--app", app)
        except DesktopError:
            return None
        windows = data if isinstance(data, list) else data.get("windows", [])
        readable = [w for w in windows if w.get("accessible") and w.get("visible", True) and not w.get("minimized")]
        focused = [w for w in readable if w.get("is_focused")]
        pool = focused or sorted(readable, key=lambda w: -(w.get("bounds", {}).get("width", 0) * w.get("bounds", {}).get("height", 0)))
        return pool[0]["id"] if pool else None

    def select(self, ref: str, option: str) -> str:
        """Choose an option in a dropdown by its text."""
        return outcome(self.call("select", ref, option))

    def set_value(self, ref: str, value: str) -> str:
        """Set a control's value directly: a slider (as the number its listing shows), a stepper, a field."""
        return outcome(self.call("set-value", ref, str(value)))

    EDITABLE = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXTextView"}
    NOT_EDITABLE = {"AXWebArea", "AXScrollArea", "AXGroup", "AXButton", "AXLink", "AXStaticText", "AXImage", "AXRadioButton",
                    "AXCheckBox", "AXList", "AXRow", "AXCell", "AXOutline", "AXToolbar", "AXTabGroup", "AXMenuItem", "AXPopUpButton"}

    def focused_role(self) -> str | None:
        """The accessibility role of what has keyboard focus in the front app (None when it cannot be told)."""
        try:
            from AppKit import NSWorkspace
            from ApplicationServices import AXUIElementCopyAttributeValue, AXUIElementCreateApplication, kAXFocusedUIElementAttribute, kAXRoleAttribute
            front = NSWorkspace.sharedWorkspace().frontmostApplication()
            error, element = AXUIElementCopyAttributeValue(AXUIElementCreateApplication(front.processIdentifier()), kAXFocusedUIElementAttribute, None)
            if error or element is None:
                return None
            error, role = AXUIElementCopyAttributeValue(element, kAXRoleAttribute, None)
            return str(role) if not error and role else None
        except Exception:
            return None

    def insert_text(self, text: str) -> bool:
        """Put text into the focused field the way a paste would (over the selection), through accessibility. Unlike typed key events,
        this reaches fields that ignore them (Finder's rename box, many native fields). False when the field does not take it, in which
        case the caller types the keys instead."""
        try:
            import time
            from AppKit import NSWorkspace
            from ApplicationServices import (AXUIElementCopyAttributeValue as get, AXUIElementCreateApplication,
                                             AXUIElementIsAttributeSettable as settable, AXUIElementSetAttributeValue as put)
            app = AXUIElementCreateApplication(NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier())
            error, focus = get(app, "AXFocusedUIElement", None)
            if error or focus is None:
                return False
            error, ok = settable(focus, "AXSelectedText", None)
            if error or not ok:
                return False
            before = get(focus, "AXValue", None)[1]
            if put(focus, "AXSelectedText", text):
                return False
            time.sleep(0.05)
            return get(focus, "AXValue", None)[1] != before   # the field really changed: some apps accept the call and ignore it
        except Exception:
            return False

    def where(self) -> str:
        """Where the keyboard is, in words: the front app's focused window and the control with focus (its role, name and the start
        of its value). Told after each action, so the model sees that a dialog opened or what a key went into without parsing pixels."""
        try:
            from AppKit import NSWorkspace
            from ApplicationServices import AXUIElementCopyAttributeValue as get, AXUIElementCreateApplication
            app = AXUIElementCreateApplication(NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier())

            def attr(element, name):
                error, value = get(element, name, None)
                return None if error or value is None else value

            window, focus = attr(app, "AXFocusedWindow"), attr(app, "AXFocusedUIElement")
            parts = []
            if window is not None:
                kind = str(attr(window, "AXSubrole") or attr(window, "AXRole") or "window")
                parts.append(f'{kind.removeprefix("AX")} "{attr(window, "AXTitle") or ""}"')
            if focus is not None:
                name = attr(focus, "AXTitle") or attr(focus, "AXDescription") or ""
                secure = "Secure" in str(attr(focus, "AXSubrole") or "") or "Secure" in str(attr(focus, "AXRole") or "")
                value = "" if secure else str(attr(focus, "AXValue") or "")[:40]   # never the contents of a password field
                parts.append(f'focus: {str(attr(focus, "AXRole") or "").removeprefix("AX")} "{name}"' + (f' = "{value}"' if value else ""))
            return "; ".join(parts)
        except Exception:
            return ""

    def scroll_to(self, ref: str) -> str:
        """Bring a control into view (exact, with no mouse wheel)."""
        return outcome(self.call("scroll-to", ref))

    def snapshot(self, app: str | None = None, region: str | None = None, everything: bool = False,
                 max_lines: int = MAX_LINES) -> str:
        """The controls of an app's front window (interactive ones, or everything including plain text)."""
        args = ["snapshot", "--compact", "--max-depth", str(MAX_DEPTH)]
        if not everything:
            args.append("-i")
        if app:
            window = None if region else self.front_window(app)
            args += ["--window-id", window] if window else ["--app", app]
        if region:
            args += ["--root", region]
        return self.render(self.call(*args), max_lines) + ("" if region else self.overlays(app, everything))

    OVERLAYS = (("sheet", "A sheet is open on the window (a Save, Open or confirmation panel)"),
                ("alert", "An alert is open"), ("popover", "A popover is open"))

    def overlays(self, app: str | None, everything: bool = False) -> str:
        """Sheets, alerts and popovers are not part of the window's own tree, so a window snapshot never shows them, and a
        model that cannot see the Save panel's buttons guesses at it. Their controls, listed after the window's, with what
        pressing Return does. Empty when none is open."""
        found = []
        for surface, title in self.OVERLAYS:
            args = ["snapshot", "--compact", "--max-depth", str(MAX_DEPTH), "--surface", surface] + ([] if everything else ["-i"]) + (["--app", app] if app else [])
            try:
                body = self.render(self.call(*args), 60)
            except DesktopError:
                continue   # none of this kind is open
            if "controls)" in body and " 0 controls)" not in body.splitlines()[0]:
                found.append(f"\n\n{title}: act on it first (Return presses its highlighted button).\n{body}")
        return "".join(found)

    TEXT_ROLES = {"statictext", "heading", "link", "cell", "textfield", "textarea", "text", "listitem", "row", "label", "button",
                  "menuitem", "tab", "checkbox", "radiobutton", "image"}

    def text(self, app: str | None = None, region: str | None = None, limit: int = 300) -> str:
        """The words and numbers visible in an app's window, in reading order, exactly as the app has them (no pictures, no
        guessing from pixels). Plain text is left out of the control lists the model gets, so this is how it reads a page or a
        dashboard. `region` is a reference from an earlier read, to read only that part."""
        args = ["snapshot", "--compact", "--max-depth", str(MAX_DEPTH)] + (["--app", app] if app else []) + (["--root", region] if region else [])
        data = self.call(*args)
        lines: list[str] = []

        def walk(node: dict) -> None:
            name, value = (node.get("name") or "").strip(), node.get("value")
            shown = str(value).strip() if value not in (None, "") else ""
            text = shown if shown and shown != name else name
            if text and node.get("role") in self.TEXT_ROLES and node.get("role") != "image":
                lines.append(text if shown in ("", name) else f"{name}: {shown}")
            for child in node.get("children", []):
                walk(child)

        walk(data.get("tree") or {})
        lines = [line for i, line in enumerate(lines) if i == 0 or line != lines[i - 1]]   # a label and its text often repeat
        cut = [f"... {len(lines) - limit} more lines: read one region with read_text(region=<ref>)"] if len(lines) > limit else []
        return "\n".join([f"{data.get('app', '?')} text (snapshot {data.get('snapshot_id', '?')})", *lines[:limit], *cut])

    def outline(self, app: str | None = None, per_menu: int = 14, limit: int = 1100) -> str:
        """The app's menu bar as one short block: each menu with the names of its first items. The model sees what the app
        can do before it decides how, and looks the rest up with menus()."""
        args = ["snapshot", "--compact", "--surface", "menubar"] + (["--app", app] if app else [])
        data = self.call(*args)
        parts: list[str] = []

        def items(node: dict) -> list[str]:
            names = []
            for child in node.get("children", []):
                if child.get("role") == "menu":
                    names += items(child)
                elif child.get("role") == "menuitem" and child.get("name"):
                    names.append(child["name"])
            return names

        for top in (data.get("tree") or {}).get("children", []):   # the menu bar is a menu whose items are the menus
            if top.get("role") == "menuitem" and top.get("name") and top["name"] != "Apple":
                names = items(top)
                parts.append(f"{top['name']}: " + ", ".join(names[:per_menu]) + (", ..." if len(names) > per_menu else ""))
        return "\n".join(parts)[:limit]

    def menus(self, query: str = "", app: str | None = None, limit: int = 40) -> str:
        """The menu bar of an app (the front app when none is named) as paths, `@ref File > Export As > PDF`. Every Mac app
        has its commands here, so it is the one place to look for a command by name. `query` keeps the paths that contain
        all of its words."""
        args = ["snapshot", "--compact", "--surface", "menubar"] + (["--app", app] if app else [])
        data = self.call(*args)
        found: list[str] = []

        def walk(node: dict, path: list[str]) -> None:
            name = node.get("name") or ""
            here = path + [name] if name and node.get("role") in ("menubaritem", "menuitem", "menu") and name != (path[-1] if path else None) else path
            children = node.get("children", [])
            if node.get("role") == "menuitem" and node.get("ref_id") and not any(c.get("role") == "menu" for c in children):
                found.append(f"{node['ref_id']} {' > '.join(here)}" + (f" [{', '.join(s for s in node['states'] if s != 'offscreen')}]" if [s for s in node.get("states", []) if s != "offscreen"] else ""))
                self.names[node["ref_id"]] = f"menu item {' > '.join(here)!r}"
            for child in children:
                walk(child, here)

        walk(data.get("tree") or {}, [])
        words = query.lower().split()
        hits = [line for line in found if all(w in line.lower() for w in words)]
        if not hits:
            return f"no menu item matches {query!r} in {data.get('app', 'the front app')}" if query else "this app has no menu items"
        more = [f"... {len(hits) - limit} more: add words to the query"] if len(hits) > limit else []
        return "\n".join([f"{data.get('app', '?')} menu bar", *hits[:limit], *more])

    def find(self, role: str | None = None, name: str | None = None, text: str | None = None, app: str | None = None,
             limit: int = 25) -> str:
        """Controls matching a role, a name or some text, with their screen positions. Only controls you can act on."""
        args = ["find"]
        for flag, value in (("--role", role), ("--name", name), ("--text", text), ("--app", app)):
            if value:
                args += [flag, value]
        data = self.call(*args)
        found = [match for match in data.get("matches", []) if match.get("ref_id")]   # the rest are containers
        lines = []
        for match in found[:limit]:
            ref, label = match["ref_id"], match.get("name") or match.get("text") or ""
            line = " ".join(part for part in (ref, match.get("role", "element"), json.dumps(label, ensure_ascii=False) if label else "") if part)
            if match.get("value") not in (None, ""):
                line += " = " + json.dumps(str(match["value"]), ensure_ascii=False)
            box = match.get("bounds")
            if box:
                line += f"  at x {box['x']:.0f}, y {box['y']:.0f}, {box['width']:.0f} by {box['height']:.0f}"
            lines.append(line)
            self.names[ref] = f"{match.get('role', 'element')} {label!r}" if label else str(match.get("role", "element"))
        if not lines:
            return "no controls matched"
        more = f"\n... {len(found) - limit} more" if len(found) > limit else ""
        return f"{len(found)} matching controls (snapshot {data.get('snapshot_id', '?')}):\n" + "\n".join(lines) + more

    CLICKABLE = {"button", "textfield", "textarea", "searchfield", "checkbox", "radiobutton", "popupbutton", "combobox", "menuitem",
                 "link", "tab", "switch", "slider", "menubutton", "disclosuretriangle", "cell", "row"}

    def locate(self, label: str, app: str | None = None) -> tuple[float, float, str] | None:
        """Where a control with this name is, as the middle of its box in screen points, with a description; None when no
        actionable control carries the name. The exact name wins, then the shortest name that contains it."""
        wanted = label.strip().lower()
        if not wanted:
            return None
        best = None
        for flag in ("--name", "--text"):
            try:
                data = self.call("find", flag, label, *(["--app", app] if app else []))
            except DesktopError:
                continue
            for match in data.get("matches", []):
                box, name = match.get("bounds"), str(match.get("name") or match.get("text") or "").strip()
                role = str(match.get("role", "")).lower().removeprefix("ax")
                if not box or not match.get("ref_id") or role not in self.CLICKABLE or wanted not in name.lower():
                    continue
                cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                if not self.on_screen(cx, cy):
                    continue
                rank = (name.lower() != wanted, len(name))
                if best is None or rank < best[0]:
                    best = (rank, cx, cy, f"{role} {name!r}")
            if best:
                break
        return (best[1], best[2], best[3]) if best else None

    def bounds(self, ref: str) -> tuple[float, float, float, float]:
        """(x, y, width, height) of a control in screen points, top-left origin."""
        box = self.call("get", ref, "--property", "bounds").get("value") or {}
        return float(box["x"]), float(box["y"]), float(box["width"]), float(box["height"])

    def on_screen(self, x: float, y: float) -> bool:
        """Is this point (screen points, top-left origin) inside one of the displays?"""
        try:
            from AppKit import NSScreen
            top = NSScreen.screens()[0].frame().size.height
            return any(f.origin.x <= x < f.origin.x + f.size.width and f.origin.y <= top - y < f.origin.y + f.size.height
                       for f in (s.frame() for s in NSScreen.screens()))
        except Exception:
            return True   # cannot tell: do not stand in the way

    def read(self, ref: str) -> str:
        """What a person reads at a control: its text, or its value."""
        value = self.call("get", ref, "--property", "text").get("value")
        return "" if value is None else str(value)

    def describe(self, ref: str) -> str:
        return self.names.get(ref, ref)

    # --- acting ----------------------------------------------------------------------------

    def click(self, ref: str) -> str:
        return outcome(self.call("click", ref))

    def type_text(self, ref: str, text: str) -> str:
        return outcome(self.call("type", ref, text))

    def press(self, combo: str) -> str:
        return outcome(self.call("press", combo))

    def scroll(self, ref: str, direction: str = "down", amount: int = 3) -> str:
        return outcome(self.call("scroll", ref, "--direction", direction, "--amount", str(amount)))

    def permissions(self) -> dict:
        return self.call("permissions")
