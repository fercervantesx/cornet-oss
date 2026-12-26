"""Claude Code (or another coding harness) reaching the user through Cornet, only in sessions the user armed.

A session is armed when the user tells it to ("I'm going afk, ping me through Cornet"): the session runs
`cornet-away on`, which registers its id here. Claude Code's hooks (Stop, Notification, PermissionRequest) call
`cornet-away hook` for every session, but a session that was not armed gets an empty answer at once, so a normal chat
never fires anything.

For an armed session a hook becomes a card on the Mac. If nobody answers (or dismisses it) within the phone delay, the
same message goes to the phone. A permission request waits for an Approve or Deny from either place; silence returns no
decision, which leaves Claude Code's own prompt in the terminal. Hook text is shown as plain text and never acted on.

Everything here is local: the endpoint listens on 127.0.0.1 and wants the token Cornet wrote to its support folder.
"""

from __future__ import annotations

import base64
import json
import math
import os
import secrets
import select
import socket
import socketserver
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable

RUN = Path.home() / ".cornet"   # short on purpose: a Unix socket path must stay under about 100 characters

PHONE_AFTER = 60.0          # seconds a card waits before the same message goes to the phone
ASK_WAIT = 540.0            # a permission waits this long for an answer; the hook's own limit is 600 s
NOTICE_TTL = 3600.0         # an unanswered notice disappears after an hour
MAX_TEXT = 400              # characters of hook text shown on a card
MAX_ASK = 400               # an Approve card must show the whole request; longer ones are left to the terminal
ARM_TTL = 12 * 3600.0       # an armed session disarms itself after this long
HANDOFF_TTL = 4 * 3600.0    # what the user allowed through the MCP server (cornet-mcp) lasts this long, for that session only
CONNECT_WAIT = 120.0        # the Allow card for a new connection waits this long
MAX_REQUEST = 4000          # characters of a request handed to Cornet
ASK_TIMEOUT = 600.0         # a handed-off request gets this long
MAX_PHONE_AFTER = 86400.0
MAX_BODY = 1_000_000
BRIEF_WAIT = 7.0               # seconds Cornet gets to put a report in its own words; the hook's limit is 10
NEEDS_YOU = ("permission_prompt", "elicitation_dialog", "agent_needs_input")   # idle_prompt repeats what Stop said


@dataclass
class Session:
    id: str
    project: str
    socket: str = ""                      # where Claude Code takes messages for this session (phase 2)
    permissions: bool = False             # also answer this session's permission prompts
    phone: bool | None = None             # None: follow Settings
    phone_after: float | None = None      # None: follow Settings
    armed_at: float = field(default_factory=time.time)
    handoff_until: float = 0.0            # the user allowed this session to hand requests to Cornet and have it look, until then


@dataclass
class Card:
    id: str
    session: Session
    text: str
    ask: bool                             # wants Approve / Deny, and the hook is waiting for it
    done: threading.Event = field(default_factory=threading.Event)
    yes: bool | None = None
    on_phone: bool = False
    timers: list = field(default_factory=list)


def clean(text: str) -> str:
    """Text safe to show a person: newlines become a visible mark, and control or invisible characters (bidi overrides,
    zero-width) are written out as <U+XXXX>, so what is displayed cannot hide or reorder part of a command."""
    out = []
    for character in str(text or ""):
        if character in "\r\n":
            out.append(" ⏎ ")
        elif unicodedata.category(character) in ("Cc", "Cf"):
            out.append(f"<U+{ord(character):04X}>")
        else:
            out.append(character)
    return "".join(out)


def shorten(text: str, limit: int = MAX_TEXT) -> str:
    text = clean(text).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def describe_permission(payload: dict) -> tuple[str, bool]:
    """What Claude Code wants to do, as one line a person can judge, and whether that line shows all of it.
    Only a complete description may be offered for approval: an Approve button over a cut-off command could approve
    the part nobody saw."""
    tool, args = clean(payload.get("tool_name", "a tool")), payload.get("tool_input") or {}
    if "command" in args:
        detail = str(args["command"])
    elif "file_path" in args:
        detail = str(args["file_path"])
        for key in ("content", "new_string", "new_source"):
            if key in args:
                detail += f" ({len(str(args[key]))} characters of new text)"
                break
    elif args:
        detail = json.dumps(args, ensure_ascii=False, sort_keys=True)
    else:
        detail = ""
    text = clean(f"Allow {tool}: {detail}" if detail else f"Allow {tool}?")
    return text, len(text) <= MAX_ASK


def decision(yes: bool) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                   "decision": {"behavior": "allow" if yes else "deny"}}}


class Bridge:
    """Armed sessions, the cards they raise, and who answered. UI and phone are passed in, so this has no AppKit."""

    def __init__(self, show: Callable[[str, str, str, bool], None], close: Callable[[str], None],
                 phone: Callable[..., None], settings: Callable[[], dict] = dict, ask_wait: float = ASK_WAIT,
                 brief: Callable[[str, str], str | None] | None = None,
                 ask_cornet: Callable[[str, str], str] | None = None, look: Callable[[], bytes | None] | None = None) -> None:
        self.show, self.close, self.phone, self.settings, self.ask_wait = show, close, phone, settings, ask_wait
        self.ask_cornet, self.look = ask_cornet, look   # hand a request to Cornet's agent (text, mode) -> its answer; a picture of the screen
        self.brief = brief   # Cornet's own words for what a session reported (project, text) -> text, or None to show it as it came
        self.sessions: dict[str, Session] = {}
        self.connect_wait = CONNECT_WAIT
        self.cards: dict[str, Card] = {}
        self.lock = threading.Lock()

    # --- arming ----------------------------------------------------------------------------

    def arm(self, request: dict) -> str:
        sid = request.get("session_id")
        if not isinstance(sid, str) or not sid:
            raise ValueError("a session id is needed")
        after = request.get("phone_after")
        phone = request.get("phone")
        valid_after = isinstance(after, (int, float)) and not isinstance(after, bool) and math.isfinite(after) and 0 <= after <= MAX_PHONE_AFTER
        session = Session(sid, shorten(request.get("project") or "a session", 60), str(request.get("socket") or ""),
                          bool(request.get("permissions")), phone if isinstance(phone, bool) else None,
                          float(after) if valid_after else None)
        with self.lock:
            self.sessions[sid] = session
        return f"armed {session.project}" + (" (permission prompts too)" if session.permissions else "")

    def briefed(self, session: Session, raw: str, fallback: str) -> str:
        """What Cornet tells the user about what the session reported: its own words, from a model with no tools (the text is only read,
        never acted on). Slow or failing: the report as it came, because a hook must answer within its limit."""
        if self.brief is None:
            return fallback
        found: list = []
        def work() -> None:
            try:
                found.append(self.brief(session.project, raw))
            except Exception:
                pass   # the report as it came

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        worker.join(BRIEF_WAIT)
        text = found[0] if found and isinstance(found[0], str) else ""
        return shorten(text.strip()) if text.strip() else fallback

    def tell(self, request: dict) -> str:
        """The tool a session calls to reach the user: only an armed session (the user asked for it). Cornet puts it in its own words,
        on the Mac's card and on the phone at once (unless the session was armed without the phone)."""
        with self.lock:
            session = self.sessions.get(str(request.get("session_id")))
        if session is None:
            raise ValueError("this session is not armed: the user has to ask for pings first")
        raw = clean(str(request.get("text") or "")).strip()
        if not raw:
            raise ValueError("there is nothing to tell")
        self.raise_card(session, self.briefed(session, shorten(raw, 1500), shorten(raw)), ask=False, now=True)
        return "told"

    def disarm(self, sid: str) -> str:
        with self.lock:
            gone = self.sessions.pop(sid, None)
        with self.lock:
            mine = [c for c in self.cards.values() if c.session.id == sid]
        for card in mine:
            self.finish(card.id, None, "session")
        return f"disarmed {gone.project}" if gone else "was not armed"

    def status(self) -> str:
        with self.lock:
            names = [f"{s.project}{' +permissions' if s.permissions else ''}" for s in self.sessions.values()]
        return "armed: " + ", ".join(names) if names else "no session is armed"

    # --- hooks -----------------------------------------------------------------------------

    # --- handing requests to Cornet (cornet-mcp) ---------------------------------------------

    def connect(self, request: dict) -> str:
        """The user's consent for one session: a card asks, and nothing else in this section works until it is answered Allow. The yes lasts
        HANDOFF_TTL and covers that session only. Asking again while it lasts costs nothing."""
        sid = request.get("session_id")
        if not isinstance(sid, str) or not sid:
            raise ValueError("a session id is needed")
        with self.lock:
            held = self.sessions.get(sid)
        if held is not None and held.handoff_until > time.time():
            return "connected"
        permissions = bool(request.get("permissions"))
        project = shorten(request.get("project") or "a session", 60)
        phone, after = request.get("phone"), request.get("phone_after")
        session = Session(sid, project, str(request.get("socket") or ""), permissions, phone if isinstance(phone, bool) else None,
                          float(after) if isinstance(after, (int, float)) and not isinstance(after, bool) and math.isfinite(after) and 0 <= after <= MAX_PHONE_AFTER else None)
        card = self.raise_card(session, f"Let {project} use Cornet? It can ping you, hand Cornet a request, and see your screen. "
                                        "Anything Cornet then does for it still asks you first." + (" It would also answer its permission prompts here." if permissions else ""),
                               ask=True, now=True)
        card.done.wait(self.connect_wait)
        if card.yes is not True:
            self.finish(card.id, None, "timeout")
            raise ValueError("the user did not allow it")
        session.handoff_until = time.time() + HANDOFF_TTL
        with self.lock:
            self.sessions[sid] = session
        return f"connected {session.project}"

    def allowed(self, request: dict) -> Session:
        with self.lock:
            session = self.sessions.get(str(request.get("session_id")))
        if session is None or session.handoff_until <= time.time():
            raise ValueError("this session is not connected: call cornet_away first and the user is asked")
        return session

    def ask(self, request: dict) -> str:
        """A request handed to Cornet's own agent. mode "guide": it only explains and points; "ask": the normal agent, whose actions still ask the user."""
        self.allowed(request)
        mode = str(request.get("mode") or "ask")
        text = clean(str(request.get("text") or "")).strip()
        if mode not in ("guide", "ask") or not text or len(text) > MAX_REQUEST or self.ask_cornet is None:
            raise ValueError("a request of at most %d characters and a mode (guide or ask) are needed" % MAX_REQUEST)
        return self.ask_cornet(text, mode)

    def see(self, request: dict) -> str:
        """A picture of the screen (base64 JPEG) for a connected session; refused while an excluded app is showing."""
        self.allowed(request)
        if self.look is None:
            raise ValueError("looking is not available")
        picture = self.look()
        if not picture:
            raise ValueError("Cornet could not take a picture of the screen")
        return base64.b64encode(picture).decode()

    def hook(self, payload: dict, alive: Callable[[], bool] = lambda: True) -> dict:
        """The answer for one Claude Code hook call: {} unless this session is armed and a decision is made.
        `alive` says whether Claude Code is still waiting for this answer (it is not once the user answered in the terminal)."""
        with self.lock:
            session = self.sessions.get(str(payload.get("session_id")))
            if session is not None and time.time() - session.armed_at > ARM_TTL:
                del self.sessions[session.id]
                session = None
        if session is None:
            return {}
        event = payload.get("hook_event_name")
        if event == "Stop":
            if not payload.get("stop_hook_active"):
                said = str(payload.get("last_assistant_message") or "done")
                self.raise_card(session, self.briefed(session, "Finished its turn. Its last message: " + said[:1500], "Finished: " + shorten(said)), ask=False)
        elif event == "Notification":
            kind = payload.get("notification_type")
            if kind in NEEDS_YOU and not (kind == "permission_prompt" and session.permissions):
                said = str(payload.get("message") or kind)
                self.raise_card(session, self.briefed(session, "Needs the user. Its message: " + said[:1500], "Needs you: " + shorten(said)), ask=False)
        elif event == "PermissionRequest" and session.permissions:
            text, complete = describe_permission(payload)
            if not complete:   # never put Approve over a request nobody can read in full
                self.raise_card(session, f"{shorten(text, 120)} … too long to review here: answer in the terminal.", ask=False)
                return {}
            card = self.raise_card(session, text, ask=True)
            deadline = time.time() + self.ask_wait
            while not card.done.wait(1.0):
                if time.time() > deadline or not alive():   # nobody answered, or the terminal got there first
                    break
            if card.yes is None:
                self.finish(card.id, None, "timeout")
                return {}
            return decision(card.yes)
        return {}

    # --- cards -----------------------------------------------------------------------------

    def raise_card(self, session: Session, text: str, ask: bool, now: bool = False) -> Card:
        card = Card(uuid.uuid4().hex[:12], session, text, ask)
        with self.lock:
            self.cards[card.id] = card
        self.show(card.id, session.project, text, ask)
        settings = self.settings()
        wants_phone = session.phone if session.phone is not None else settings.get("away_phone", True)
        after = session.phone_after if session.phone_after is not None else float(settings.get("away_phone_after", PHONE_AFTER))
        if wants_phone:
            self.timer(card, 0.0 if now else after, self.to_phone)
        if not ask:
            self.timer(card, NOTICE_TTL, lambda c: self.finish(c.id, None, "expired"))
        return card

    def timer(self, card: Card, seconds: float, fn: Callable[[Card], object]) -> None:
        timer = threading.Timer(seconds, lambda: fn(card) if not card.done.is_set() else None)
        timer.daemon = True
        card.timers.append(timer)
        timer.start()

    def to_phone(self, card: Card) -> None:
        with self.lock:
            if card.id not in self.cards:   # answered while the timer fired: nothing to tell the phone
                return
            card.on_phone = True
        self.phone("notice", id=card.id, text=f"{card.session.project}: {card.text}", ask=card.ask)

    def finish(self, card_id: str, yes: bool | None, source: str) -> bool:
        """An answer (True/False), or a dismissal / timeout (None), from the Mac or the phone. The first one wins."""
        with self.lock:
            card = self.cards.pop(card_id, None)
        if card is None:
            return False
        card.yes = yes
        card.done.set()
        for timer in card.timers:
            timer.cancel()
        if source != "mac":
            self.close(card.id)
        if card.on_phone:   # also when the phone itself answered: the record kept for reconnecting phones must clear
            self.phone("notice_end", id=card.id)
        return True

    def answer(self, card_id: str, yes: bool, source: str, encrypted: bool = True) -> bool:
        """`encrypted` is False for a phone on the plain LAN connection: it may deny or dismiss, but not approve a permission
        (that connection can be sniffed, and an approval runs a command)."""
        card = self.cards.get(card_id)
        if card is not None and card.ask and yes and not encrypted:
            return False
        return self.finish(card_id, yes if card is not None and card.ask else None, source)


# --- the local endpoint ------------------------------------------------------------------------

def client_gone(connection: socket.socket) -> bool:
    """True once the other end hung up (Claude Code kills a hook when the user answers in the terminal)."""
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and connection.recv(1, socket.MSG_PEEK) == b""
    except OSError:
        return True


class UnixHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True

    def server_bind(self) -> None:
        path = self.server_address
        if os.path.exists(path):
            os.unlink(path)   # a leftover from a crash
        old = os.umask(0o177)   # created 0600: the directory is 0700 as well
        try:
            self.socket.bind(path)
        finally:
            os.umask(old)
        self.server_name, self.server_port = "cornet", 0

    def get_request(self):
        request, _ = super().get_request()
        return request, ("local", 0)


class Endpoint:
    """A Unix socket in Cornet's private folder, ~/.cornet (0700), plus a token. Hooks, arm / disarm and status come in here.
    A socket, not a TCP port: another process cannot squat on it, and only this user can reach it."""

    def __init__(self, bridge: Bridge, support: Path = RUN) -> None:
        self.token = secrets.token_urlsafe(24)
        owner = self
        support.mkdir(parents=True, exist_ok=True)
        support.chmod(0o700)
        self.path = support / "bridge.sock"

        class Handler(BaseHTTPRequestHandler):
            timeout = 30   # a stalled client cannot hold a thread for ever

            def log_message(self, format, *args) -> None:   # noqa: A002 - silences the per-request log line
                pass

            def reply(self, code: int, body: str = "") -> None:
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def handle_any(self) -> None:
                sent = self.headers.get("X-Cornet-Token", "").encode("utf-8", "replace")
                if not secrets.compare_digest(sent, owner.token.encode()):
                    return self.reply(403, "wrong token")
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    return self.reply(400, "bad length")
                if not 0 <= size <= MAX_BODY:
                    return self.reply(413 if size > MAX_BODY else 400, "bad length")
                try:
                    body = json.loads(self.rfile.read(size) or b"{}")
                    if not isinstance(body, dict):
                        raise ValueError("an object is expected")
                    if self.path == "/hook":
                        result = bridge.hook(body, alive=lambda: not client_gone(self.connection))
                        return self.reply(200, json.dumps(result) if result else "")
                    if self.path == "/connect":
                        return self.reply(200, bridge.connect(body))
                    if self.path == "/ask":
                        return self.reply(200, bridge.ask(body))
                    if self.path == "/look":
                        return self.reply(200, bridge.see(body))
                    if self.path == "/tell":
                        return self.reply(200, bridge.tell(body))
                    if self.path == "/arm":
                        return self.reply(200, bridge.arm(body))
                    if self.path == "/disarm":
                        return self.reply(200, bridge.disarm(str(body.get("session_id", ""))))
                    if self.path == "/status":
                        return self.reply(200, bridge.status())
                    self.reply(404, "unknown path")
                except (ValueError, TypeError, OverflowError) as problem:
                    self.reply(400, str(problem))

            do_POST = do_GET = handle_any

        self.server = UnixHTTPServer(str(self.path), Handler)
        fd = os.open(support / "bridge.token", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # never briefly world-readable
        with os.fdopen(fd, "w") as f:
            f.write(self.token)

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True, name="cornet-bridge").start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        for name in ("bridge.sock", "bridge.token"):   # nothing stale for a hook to find
            try:
                (self.path.parent / name).unlink()
            except OSError:
                pass


from cornet.tools.harness_install import BIN, CLAUDE_SETTINGS, CLAUDE_SKILL, HOOK_EVENTS, MCP_SCRIPT, SCRIPT, SKILL, install, merge_hooks, write_atomically  # noqa: E402,F401  (where the scripts and the installer live; the app and the tests reach them here)
