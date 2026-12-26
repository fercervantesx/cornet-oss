"""Web pages in Cornet's own browser, driven by agent-browser (github.com/vercel-labs/agent-browser, Vercel Labs, Apache-2.0).

A native command-line tool that controls Chrome over the DevTools Protocol and reads a page as an accessibility tree with a ref (`@e3`) for each element.
Cornet runs it against a browser of its own: nothing to turn on in the person's Chrome and no permission prompt, so a request from the phone works with nobody
at the Mac. It keeps one profile folder, so a site the person has signed in to in it stays signed in. Sites that refuse automated browsers (eBay is one) do not
open here; those need the person's own browser, which is the other set of browser tools (browser.py). The tools the model sees are the same.

Why: a site that refuses the isolated browser makes the tool reply tell the model to open the address in the person's own browser (`WALL`); brand and retailer pages work, marketplaces are
unreliable. Tools recover before they report; the model-level poke (`core._should_poke`) is only the backstop, and it fires on a structural signal (a failed route), not on words: the
word-based trigger fired in every run, even ones that ended well. Only the tab Cornet opened is ever listed, it is closed after the request, and every action still goes through the approval
gate. Chrome shows "Allow remote debugging?" once per Chrome run, so the first request after a restart needs a click."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from cornet.paths import ROOT
from cornet.tools import browser, ladder

SESSION = "cornet"
REAL_SESSION = "cornet-real"   # the person's own Chrome, when it has remote debugging on: a tab Cornet opens and owns, never theirs
DEVTOOLS_PORT_FILE = Path.home() / "Library/Application Support/Google/Chrome/DevToolsActivePort"   # Chrome writes it while remote debugging is on
ACTIVE = ["isolated"]   # which browser the next command goes to: "isolated" (Cornet's own) or "real" (a tab of the person's Chrome, after a site refused the first)
PROFILE = Path.home() / "Library/Application Support/Cornet/browser"   # cookies and logins live here
READER_SESSION = "cornet-read"   # reading a page for its text (web.read_page) has a browser of its own, so it never disturbs the page being worked on
READER_PROFILE = Path.home() / "Library/Application Support/Cornet/browser-read"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")   # used when installed: no 190 MB browser to download
MAX_CHARS = 6000
CALL_SECONDS = 60
ENV = {"AGENT_BROWSER_NO_VERSION_CHECK": "1",   # the one request it makes by itself (a Chrome security-news lookup) stays off
       "AGENT_BROWSER_STREAM_QUALITY": "55", "AGENT_BROWSER_STREAM_MAX_WIDTH": "960", "AGENT_BROWSER_STREAM_MAX_HEIGHT": "600"}   # live frames for the card: small
CHALLENGE = ("just a moment", "checking your browser", "verifying you are human")   # a bot check that clears by itself in a few seconds
BLOCKED = ("access denied", "captcha", "verify you are human", "unusual traffic", "pardon our interruption", "error page", "are you a robot", "blocked")
PREVIEW = None   # set by the loop while a card is showing: called with a small JPEG of the page, live while the browser works
PREVIEW_EVERY = 0.7   # the fallback, one screenshot after a step, when the live stream is not available
FRAME_EVERY = 0.15    # at most about seven live frames a second reach the card
IDLE_SECONDS = 25     # the stream closes this long after the last browser step
_last_preview = [0.0]


NOT_FOUND = ("page not found", "404", "not found", "doesn't exist", "does not exist")   # in the page's title or first words
MISSING = (" That address does not exist. Do not guess another one: find the real page with web_search, or an article, a review or a retailer that "
           "states what you need.")
WALL = (" This site refuses automated browsers (it shows an error or a check). Do not try it again here: open the same address in the person's own browser "
        "with open_url and carry on there with the screen tools (read_app, read_text, find_text, click_label).")


def find_binary() -> str | None:
    """The agent-browser executable: an override, the copy in the app bundle, the copy fetched for development, or PATH."""
    override = os.environ.get("AGENT_BROWSER_BIN")
    candidates = [Path(override)] if override else []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates += [base / "agent-browser" / "agent-browser", Path(sys.executable).parent.parent / "Resources" / "agent-browser" / "agent-browser"]
    candidates.append(ROOT / "vendor" / "agent-browser" / "agent-browser")
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return shutil.which("agent-browser")


def real_available() -> bool:
    """True when the person's Chrome is running with remote debugging switched on (chrome://inspect), so a tab of it can be driven."""
    return DEVTOOLS_PORT_FILE.is_file()


def call(*args: str, timeout: int = CALL_SECONDS, real: bool | None = None, reader: bool = False) -> tuple[bool, str]:
    """(worked, what it printed) for one agent-browser command, in Cornet's own browser or, when `real` (default: after a refusal), in a tab of the person's
    Chrome. Failures print a line starting with a cross."""
    binary = find_binary()
    if binary is None:
        raise browser.BrowserError("Cornet's own browser is not installed in this build")
    real = ACTIVE[0] == "real" if real is None else real
    where = (["--session", READER_SESSION, "--profile", str(READER_PROFILE)] + (["--executable-path", str(CHROME)] if CHROME.is_file() else []) if reader else
             ["--session", REAL_SESSION, "--auto-connect"] if real
             else ["--session", SESSION, "--profile", str(PROFILE)] + (["--executable-path", str(CHROME)] if CHROME.is_file() else []))
    command = [binary] + where + list(args)
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env={**os.environ, **ENV})
    except subprocess.TimeoutExpired:
        return False, f"the browser did not answer within {timeout} s"
    text = ((done.stdout or "") + (done.stderr or "")).strip()
    return done.returncode == 0 and not text.lstrip().startswith("✗"), text


def need(*args: str, timeout: int = CALL_SECONDS) -> str:
    """The output of a command that must work. If the browser itself is missing (no Chrome installed), it is downloaded once and the command is tried again."""
    ok, text = call(*args, timeout=timeout)
    if not ok and re.search(r"install|not found.*(chrome|browser)|no (chrome|browser)", text, re.IGNORECASE) and not CHROME.is_file():
        call("install", timeout=600)   # Chrome for Testing, about 190 MB, once
        ok, text = call(*args, timeout=timeout)
    if not ok:
        raise browser.BrowserError(text.lstrip("✗ ").strip()[:300] or "the browser command failed")
    return text


def page() -> str:
    title = call("get", "title")[1].splitlines()[-1:] or [""]
    url = call("get", "url")[1].splitlines()[-1:] or [""]
    return f"{title[0]} ({url[0]})"


def page_state(reader: bool = False) -> str:
    """What the page in the browser is: "" (a real page), "check" (a bot check that does not clear), "wall" (an error or refusal page) or "missing" (not found).
    A bot check that clears by itself gets a few seconds."""
    for _ in range(6):
        title = call("get", "title", reader=reader)[1].lower()
        if not any(marker in title for marker in CHALLENGE):
            break
        time.sleep(2)
    else:
        return "check"
    title, words = call("get", "title", reader=reader)[1].lower(), call("read", reader=reader)[1].lower()[:600]
    if any(marker in title or marker in words for marker in BLOCKED):
        return "wall"
    if any(marker in title for marker in NOT_FOUND) or any(marker in words[:160] for marker in NOT_FOUND):
        return "missing"
    return ""


def settle() -> str:
    """After a page opens in the working browser: what the model should know about it (nothing when it is fine)."""
    return {"check": " It is still showing a bot check: if it stays, open the address in the person's own browser with open_url and carry on there with the screen tools.",
            "wall": WALL, "missing": MISSING}.get(page_state(), "")


def read_text(url: str) -> ladder.Outcome:
    """Reads a page in a browser of its own (headless Chrome: it runs scripts and passes simple checks that refuse a plain fetch): its text, or why not."""
    ok, text = call("open", url, reader=True, timeout=75)
    if not ok and "did not answer" not in text:
        time.sleep(2)
        ok, text = call("open", url, reader=True, timeout=75)   # a browser that is still starting (or closing from the last read) answers the second time
    if not ok:
        return ladder.Outcome(False, kind="slow" if "did not answer" in text else "error", detail=text.lstrip("✗ ")[:120])
    state = page_state(reader=True)
    if state in ("check", "wall"):
        return ladder.Outcome(False, kind="blocked", detail=state)
    if state == "missing":
        return ladder.Outcome(False, kind="missing", detail="page not found")
    ok, words = call("read", reader=True, timeout=40)
    words = words.strip()
    if not ok or len(words) < 80:
        return ladder.Outcome(False, kind="empty", detail=words[:80])
    return ladder.Outcome(True, words)


class Stream:
    """The live picture: agent-browser serves the page's frames over a WebSocket on a local port (`stream status` says which); this reads them and hands the
    newest to PREVIEW, at most FRAME_EVERY apart, until the browser has been idle for IDLE_SECONDS. A background thread; it never blocks the work."""

    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.last_step = time.monotonic()
        self.frames = 0
        self.generation = 0   # a new browser (the person's Chrome after a refusal) starts a new picture

    def alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def touch(self) -> None:
        self.last_step = time.monotonic()
        if not self.alive():
            self.frames = 0
            self.thread = threading.Thread(target=lambda: asyncio.run(self.read(self.generation)), daemon=True)
            self.thread.start()

    def restart(self) -> None:
        """The browser changed: the old picture ends and a new one starts (the old reader leaves at its next look)."""
        self.generation += 1
        self.thread = None
        self.touch()

    def port(self) -> int | None:
        ok, text = call("stream", "status", "--json", timeout=15)
        try:
            data = json.loads(text[text.index("{"):]) if ok and "{" in text else {}
            data = data.get("data", data)
            return int(data["port"]) if data.get("enabled", True) and data.get("port") else None
        except (ValueError, KeyError, TypeError):
            return None

    async def read(self, generation: int) -> None:
        try:
            from websockets.asyncio.client import connect
        except ImportError:   # an older websockets
            from websockets import connect   # type: ignore[no-redef]
        port = self.port()
        if port is None or PREVIEW is None:
            return
        shown = 0.0
        try:
            async with connect(f"ws://127.0.0.1:{port}", max_size=8_000_000, open_timeout=5) as socket:
                while time.monotonic() - self.last_step < IDLE_SECONDS and PREVIEW is not None and generation == self.generation:
                    try:
                        raw = await asyncio.wait_for(socket.recv(), timeout=2)
                    except asyncio.TimeoutError:
                        continue
                    message = json.loads(raw)
                    now = time.monotonic()
                    if message.get("type") == "frame" and now - shown >= FRAME_EVERY:
                        shown = now
                        self.frames += 1
                        PREVIEW(base64.b64decode(message["data"]))
        except Exception:
            pass   # the stream is a courtesy: the one-picture preview takes over
        finally:
            if generation == self.generation and ACTIVE[0] == "real" and time.monotonic() - self.last_step >= IDLE_SECONDS:
                release_real()   # the request is over: the tab Cornet opened in the person's Chrome goes away


STREAM = Stream()


def show_preview() -> None:
    """A small picture of the page for the card. It never gets in the way of the work."""
    if PREVIEW is None or (STREAM.alive() and STREAM.frames) or time.monotonic() - _last_preview[0] < PREVIEW_EVERY:   # live frames are flowing: no need for a picture
        return
    _last_preview[0] = time.monotonic()
    try:
        from PIL import Image
        path = Path("/tmp") / f"cornet-browser-{os.getpid()}.png"
        if not call("screenshot", str(path), timeout=20)[0]:
            return
        picture = Image.open(path).convert("RGB")
        picture.thumbnail((1000, 1000))
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=70)
        path.unlink(missing_ok=True)
        PREVIEW(out.getvalue())
    except Exception:
        pass


def run(op: str, data: dict) -> str:
    """One browser tool call. The same operations and replies as loop/actions.py gives for the person's own browser."""
    if PREVIEW is not None:
        STREAM.touch()   # the live picture runs while the browser is being used
    try:
        return _run(op, data)
    finally:
        if op not in ("tabs", "text"):
            show_preview()


FILE_PICKER = re.compile(r"\b(upload|attach|choose (a )?file|browse|import|add (a |an )?(photo|image|file|picture))\b", re.IGNORECASE)
PICKER_NOTE = (" If this should open a file picker, none is shown: only the person's own browser can show one, with their files. Open the same page there with open_url "
               "and use the screen tools (find_text or click_label on the button, then the file list), instead of trying other ways here.")


def opens_file_picker(reference: str) -> bool:
    """Whether the control is a file input or is labelled like one (upload, attach, choose file): a click on it needs the person's own browser."""
    kind = call("get", "attr", reference, "type", timeout=8)
    if kind[0] and kind[1].strip().lower() == "file":
        return True
    label = call("get", "text", reference, timeout=8)
    return bool(label[0] and FILE_PICKER.search(label[1]))


def ref(data: dict) -> str:
    value = str(data["ref"]).lstrip("@")
    if not re.fullmatch(r"e\d+", value):
        raise browser.BrowserError("not a reference from browser_snapshot")
    return "@" + value


def current_url() -> str | None:
    """The address of the page the working browser (Cornet's own, or its tab in the person's Chrome) shows now, or None."""
    try:
        ok, text = call("get", "url", timeout=8)
    except browser.BrowserError:
        return None
    last = text.strip().splitlines()[-1].strip() if text.strip() else ""
    return last if ok and last.startswith(("http://", "https://")) else None


def release_real() -> None:
    """Back to Cornet's own browser, and the tab Cornet opened in the person's Chrome is closed (their other tabs are never touched)."""
    if ACTIVE[0] == "real":
        call("tab", "close", real=True, timeout=20)
        ACTIVE[0] = "isolated"


def open_in_real(url: str) -> str | None:
    """Tries the address in a new tab of the person's own Chrome (a real browser with their history gets past what refused Cornet's own). The reply's
    ending, or None when that is not possible (remote debugging is off, or Chrome did not answer)."""
    if not real_available():
        return None
    ACTIVE[0] = "real"
    try:
        need("tab", "new")
        need("open", url, timeout=90)
    except browser.BrowserError:
        ACTIVE[0] = "isolated"
        return None
    STREAM.restart()   # the live picture follows the page into the person's Chrome
    refused = settle()
    if refused:
        release_real()
        return None
    return (" Cornet's own browser was refused, so it is open in a tab of the person's own Chrome that Cornet opened for itself (their other tabs are not "
            "touched and not visible to you). Work in it the same way.")


def _run(op: str, data: dict) -> str:
    if op == "tabs":
        if ACTIVE[0] == "real":   # the person's other tabs are theirs: only the one Cornet opened is shown
            return "The person's Chrome, Cornet's tab: " + (next((line for line in need("tab").splitlines() if line.startswith("→")), "") or "none")
        return "Cornet's browser: " + (need("tab") or "no tabs open")
    if op == "switch":
        if ACTIVE[0] == "real":
            raise browser.BrowserError("Cornet works only in the tab it opened in the person's Chrome")
        need("tab", f"t{int(data['tab'])}")
        return f"tab {data['tab']} is the one Cornet is working in"
    if op == "snapshot":
        return (f"{page()}\n" + need("snapshot", "-i"))[:MAX_CHARS]
    if op == "text":
        return need("read")[:MAX_CHARS]
    if op == "open":
        release_real()   # a new address starts in Cornet's own browser again
        if data.get("new_tab", True):
            need("tab", "new")   # a blank tab, then a normal open: `tab new <url>` does not wait for the page to load
        need("open", data["url"], timeout=90)
        note = settle()
        if note and (moved := open_in_real(data["url"])) is not None:
            return f"opened {data['url']}." + moved
        return f"opened {data['url']} in Cornet's own browser." + note
    if op == "click":
        picker = ACTIVE[0] != "real" and opens_file_picker(ref(data))   # in the person's own Chrome the picker is real and visible: no note
        need("click", ref(data))
        if picker:
            return f"done. The page is now: {page()}." + PICKER_NOTE
    elif op == "fill":
        need("fill", ref(data), str(data["text"]))
    elif op == "select":
        need("select", ref(data), str(data["option"]), "--by", "label")
    elif op == "check":
        need("check" if data.get("on", True) else "uncheck", ref(data))
    else:
        raise browser.BrowserError(f"{op} is not something Cornet's browser does")
    return f"done. The page is now: {page()}"
