"""Remote control: a phone joins Cornet as a second head. The Mac keeps the agent, models and keys;
the phone sends voice or text and watches captions and a screenshot for every step.

The message rules live in PROTOCOL.md, the contract with the mobile app. v1 is a direct
connection: the phone talks to this Mac over the home LAN, or over a mesh network the user
already runs, so plain ws:// stays private.

The server runs one asyncio loop on its own thread (the pattern live.py uses for Gemini Live).
The voice loop calls notify() from its thread and polls `commands` for what the phone sends.
A stopped server cannot start again: build a new one (Settings constructs one per toggle).
"""

from __future__ import annotations

import asyncio
import io
import json
import queue
import secrets
import socket
import subprocess
import threading
import wave
from collections import deque

import numpy as np
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.protocol import State

PROTOCOL_VERSION = 1
PORT = 8567
HELLO_TIMEOUT = 5.0            # seconds for the phone's hello after connecting
MAX_VOICE_BYTES = 20_000_000   # about ten minutes of 16 kHz mono; a longer recording is refused
MAX_TEXT_CHARS = 2000
MAX_CHUNK_BYTES = 262_144      # one streamed audio chunk; phones send a tenth of a second or so at a time
LISTEN_RATES = (8000, 48000)   # sample rates a phone may stream at (it reports what its microphone really gives)
TRANSCRIPT_TURNS = 40          # transcript lines replayed to a phone that reconnects

CALL_LANGUAGES = ("es", "en")  # the languages a call can be held in
DEFAULT_CALL_LANGUAGE = "es"

CLOSE_TIMEOUT = 4001           # hello never arrived
MAX_GREETING_CHARS = 200
CLOSE_FRAME = 4002             # unparseable message, bad framing, or voice without its recording
CLOSE_TOKEN = 4003             # token mismatch
CLOSE_TAKEN = 4500             # another phone connected and took over


class ProtocolError(ValueError):
    pass


def new_token() -> str:
    # 64 hex characters; the mobile app stores this once from the Settings QR (PROTOCOL.md).
    return secrets.token_hex(32)


def pairing_payload(url: str, token: str) -> str:
    # What the Settings QR encodes: the URL to connect to, then the token, one per line.
    return f"{url.strip()}\n{token.strip()}"


def parse_pairing_payload(payload: str) -> tuple[str, str]:
    lines = [line.strip() for line in payload.strip().splitlines() if line.strip()]
    if len(lines) != 2:
        raise ProtocolError("the pairing payload must be two lines: url and token")
    return lines[0], lines[1]


def mac_url(port: int = PORT) -> str | None:
    # The ws:// URL that pairs a phone with this Mac: Tailscale first (it crosses NAT and works
    # everywhere), then the LAN address, then mDNS by hostname. None when none of them answers.
    def first_line(command: list) -> str | None:
        try:
            result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=3)
            for line in result.stdout.splitlines():
                if line.strip():
                    return line.strip()
        except Exception:
            return None
        return None

    address = first_line(["tailscale", "ip", "-4"]) or first_line(["ipconfig", "getifaddr", "en0"]) \
        or socket.gethostname().strip()
    if address and not address.endswith(".local") and "." not in address:
        address = f"{address}.local"  # mDNS: every Mac answers to its bare hostname's .local name
    return f"ws://{address}:{port}" if address else None


def qr_png(payload: str) -> bytes:
    # PNG bytes of the pairing QR code; the Settings window shows this and the app scans it.
    import qrcode  # only needed when a QR is actually drawn

    image = qrcode.make(payload)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def looks_like_jpeg(blob: bytes) -> bool:
    return blob[:3] == b"\xff\xd8\xff"


def looks_like_wav(blob: bytes) -> bool:
    return len(blob) > 12 and blob[:4] == b"RIFF" and blob[8:12] == b"WAVE"


def encode_wav(samples: np.ndarray, rate: int) -> bytes:
    # Float samples (-1..1, what Kokoro produces) as the PCM16 mono WAV the phone plays.
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buffer.getvalue()


def decode_voice(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    # The phone records PCM16 mono WAV; stdlib wave parses it, and the transcription path
    # resamples any rate for Whisper (cornet.resample).
    if not looks_like_wav(wav_bytes):
        raise ProtocolError("voice recordings must be WAV (RIFF) frames")
    try:
        with wave.open(io.BytesIO(wav_bytes)) as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            data = w.readframes(w.getnframes())
    except (wave.Error, EOFError, OSError) as e:
        raise ProtocolError(f"unreadable WAV: {e}") from e
    if channels != 1 or width != 2:
        raise ProtocolError("voice recordings must be mono PCM16")
    samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, rate


# --- client frames into commands -----------------------------------------------------------------

def parse_client(frame: str | bytes) -> dict:
    """One incoming frame as a command dict, or ProtocolError (the phone is told and closed)."""
    if isinstance(frame, bytes):
        if not looks_like_wav(frame):
            raise ProtocolError("binary frames are voice recordings: send a WAV (PCM16 mono)")
        if len(frame) > MAX_VOICE_BYTES:
            raise ProtocolError("the voice recording is too long")
        samples, rate = decode_voice(frame)
        return {"type": "audio", "samples": samples, "rate": rate}
    try:
        msg = json.loads(frame)
    except ValueError as e:
        raise ProtocolError("messages are JSON") from e
    if not isinstance(msg, dict) or "type" not in msg:
        raise ProtocolError("messages are objects with a type")
    kind = msg.get("type")
    if kind == "hello":
        token = msg.get("token")
        if not isinstance(token, str) or not token:
            raise ProtocolError("hello needs a token")
        return {"type": "hello", "token": token}
    if kind == "request":
        source = msg.get("source")
        if source == "text":
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ProtocolError("a typed request needs text")
            if len(text) > MAX_TEXT_CHARS:
                raise ProtocolError("the request is too long")
            return {"type": "request", "source": "text", "text": text.strip()}
        if source == "voice":
            return {"type": "request", "source": "voice"}
        raise ProtocolError("request source is text or voice")
    if kind == "confirm":
        yes = msg.get("yes")
        if not isinstance(yes, bool):
            raise ProtocolError("a confirm needs a yes boolean")
        return {"type": "confirm", "yes": yes}
    if kind == "answer":
        card, yes = msg.get("id"), msg.get("yes")
        if not isinstance(card, str) or not card or not isinstance(yes, bool):
            raise ProtocolError("an answer needs the notice's id and a yes boolean")
        return {"type": "answer", "id": card, "yes": yes}
    if kind == "interrupt":
        return {"type": "interrupt"}
    if kind == "listen_start":
        rate = msg.get("rate", 16000)
        if isinstance(rate, bool) or not isinstance(rate, int) or not LISTEN_RATES[0] <= rate <= LISTEN_RATES[1]:
            raise ProtocolError("listen_start needs the stream's sample rate, 8000 to 48000")
        return {"type": "listen_start", "rate": rate}
    if kind == "listen_end":
        return {"type": "listen_end"}
    if kind == "call_start":
        language = msg.get("language", DEFAULT_CALL_LANGUAGE)
        if language not in CALL_LANGUAGES:
            raise ProtocolError(f"a call is held in one of {', '.join(CALL_LANGUAGES)}")
        greeting = msg.get("greeting", "")
        if not isinstance(greeting, str) or len(greeting) > MAX_GREETING_CHARS:
            raise ProtocolError(f"a greeting is text of at most {MAX_GREETING_CHARS} characters")
        return {"type": "call_start", "language": language, "greeting": greeting.strip()}
    if kind == "call_end":
        return {"type": "call_end"}
    if kind == "new_session":
        return {"type": "new_session"}
    if kind == "take_over":
        return {"type": "take_over"}
    if kind == "job_stop":   # stop the running jobs (a workflow or a project); the person's own request is not one
        return {"type": "job_stop"}
    if kind == "job_steer":
        text = msg.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_GREETING_CHARS * 5:
            raise ProtocolError("a job_steer needs the words to tell the job")
        return {"type": "job_steer", "text": text.strip()}
    raise ProtocolError(f"unknown message type {kind!r}")


ACT_NOW = ("confirm", "interrupt", "answer", "take_over", "job_stop", "job_steer")        # the turn in progress is waiting on these, so they cannot queue behind it
STOP_FIRST = ("new_session", "call_end")  # stop what is running at once; the rest happens once the turn has ended


def dispatch_command(command: dict, act_now, stop, later) -> None:
    # Where a phone command goes. The voice loop handles queued commands one at a time between turns, so a
    # confirmation or an interrupt that waited in that queue would arrive only after the very turn it is for.
    if command["type"] in ACT_NOW:
        act_now(command)
        return
    if command["type"] in STOP_FIRST:
        stop()
    later(command)


# --- events out to the phone ---------------------------------------------------------------------
# Events are built through this spec, so a typo in the voice loop fails here instead of drifting
# the wire contract: listed fields only, `turn` always, JPEG bytes only as screenshot data.

_SPECS = {
    "status": ("text",),
    "caption": ("text",),
    "transcript": ("role", "text"),
    "screenshot": (),
    "preview": (),     # a frame of Cornet's own browser, like a screenshot but live and never replayed
    "page": ("url",),
    "ui": ("spec",),   # a structured answer (remote/ui_spec.py) for the phone to draw  # the address of the page Cornet's browser was on, in answer to take_over
    "confirm_request": ("text",),
    "notice": ("id", "text", "ask"),
    "notice_end": ("id",),
    "speech": ("text",),
    "heard": (),
    "suggestions": ("options",),
    "reaction": ("emoji",),
    "progress": ("title", "steps", "feed"),   # what a running job is doing: its plan with each step's state, and its latest actions
    "turn_done": (),
    "error": ("text",),
}


BINARY_FIELDS = {"jpeg": ("screenshot", "preview"), "wav": ("speech",)}  # field -> the event kinds that carry it


def make_event(kind: str, turn: int, **fields) -> dict:
    if kind not in _SPECS:
        raise ValueError(f"unknown event kind {kind!r}")
    event = {"type": kind, "turn": turn}
    for name, value in fields.items():
        if name in BINARY_FIELDS:
            if kind not in BINARY_FIELDS[name]:
                raise ValueError(f"{kind} events do not take {name!r}")
            event[name] = value  # kept on the event; serialize_event sends it as its own binary frame
            continue
        if name not in _SPECS[kind]:
            raise ValueError(f"{kind} events do not take {name!r}")
        event[name] = value
    missing = [name for name in _SPECS[kind] if name not in event]
    if missing:
        raise ValueError(f"{kind} events need {missing[0]!r}")
    return event


def serialize_event(event: dict) -> list[str | bytes]:
    # A screenshot is its JSON frame followed by the JPEG binary frame; a speech event is its JSON frame
    # followed by the WAV binary frame the phone plays (PROTOCOL.md: framing).
    for kind, key in (("screenshot", "jpeg"), ("preview", "jpeg"), ("speech", "wav")):
        if event["type"] == kind and key in event:
            out = {name: value for name, value in event.items() if name != key}
            return [json.dumps(out), event[key]]
    return [json.dumps(event)]


# --- what a reconnecting phone gets told ---------------------------------------------------------

class Conversation:
    # The durable record a phone gets on reconnect: the running transcript and, if an action is
    # still waiting for approval, its request. Captions and screenshots are streaming-only and
    # are not replayed; the mobile app rebuilds last turn's outline from the transcript alone.

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.transcript: deque = deque(maxlen=TRANSCRIPT_TURNS)
        self.pending_confirm: dict | None = None
        self.notices: dict[str, dict] = {}     # open notices from a coding harness, by id (PROTOCOL.md: notice)
        self.last_status: dict | None = None

    def record(self, event: dict) -> None:
        kind = event["type"]
        with self.lock:
            if kind == "transcript":
                self.transcript.append(event)
            elif kind == "confirm_request":
                self.pending_confirm = dict(event)
            elif kind == "notice":
                self.notices[event["id"]] = dict(event)
            elif kind == "notice_end":
                self.notices.pop(event["id"], None)
            elif kind in ("turn_done", "error"):
                self.pending_confirm = None
            elif kind == "status":
                self.last_status = dict(event)

    def reset(self) -> None:
        # A new session: nothing of the old conversation is replayed to a phone that reconnects.
        with self.lock:
            self.transcript.clear()
            self.pending_confirm = None
            self.last_status = None

    def clear_pending(self) -> None:
        with self.lock:
            self.pending_confirm = None

    def welcome(self) -> dict:
        with self.lock:
            out = {"type": "welcome", "protocol": PROTOCOL_VERSION,
                   "transcript": list(self.transcript)}
            if self.pending_confirm is not None:
                out["confirm_request"] = dict(self.pending_confirm)
            if self.notices:
                out["notices"] = list(self.notices.values())
            if self.last_status is not None:
                # Welcome replays the status line's words only: PROTOCOL.md defines welcome's
                # `status` as a string, and the whole event here would nest objects down the wire.
                out["status"] = str(self.last_status.get("text", ""))
            return out


# --- the server ----------------------------------------------------------------------------------

class RemoteServer:
    """Owns one asyncio loop on its own thread.

    Voice loop side (any thread): poll `.commands` (queue of dicts) and call `notify()`
    (thread-safe). Phone side: one connection at a time; a second hello closes the first with
    CLOSE_TAKEN, so re-opening the app always wins.
    """

    def __init__(self, token: str, port: int = PORT, host: str = "", silence_end=lambda: 1.5,
                 endpointer=None) -> None:
        # host "" binds all interfaces; the interface chosen for the QR comes from app.py
        # through the pair() helper there, not from here.
        self.token = token
        self.silence_end = silence_end          # seconds of quiet that end a streamed request; read at each start
        self._endpointer_factory = endpointer   # tests pass one with a stand-in voice detector
        self._endpointer = None                 # judging the stream, until the request ends
        self._streaming = False                 # between listen_start and listen_end: binary frames are PCM chunks
        self.host = host
        self.port = port
        self.bound_port = port   # the real port after an ephemeral (0) bind, set again in _main
        self.commands: queue.Queue = queue.Queue()
        self.conversation = Conversation()
        self.turn = 0               # Mac-assigned number per accepted request (PROTOCOL.md)
        self.screenshot_id = 0      # id 1, 2, ..., only grows (PROTOCOL.md)
        self._last_voice: tuple[np.ndarray, int] | None = None  # the phone's last binary frame
        self._current: ServerConnection | None = None
        self._state_lock = threading.Lock()
        self._send_lock: asyncio.Lock | None = None
        self.loop = asyncio.new_event_loop()
        self._stop_event = asyncio.Event()
        self._ready = threading.Event()
        self._startup_error: Exception | None = None
        self.thread = threading.Thread(target=self._run, daemon=True, name="cornet-remote")

    def start(self) -> None:
        self.thread.start()
        self._ready.wait(timeout=5)
        if self._startup_error is not None:
            raise RuntimeError(f"the remote server could not start: {self._startup_error}")

    def stop(self) -> None:
        # Called from any thread; safe to call twice. Never-run or already-gone servers are ignored.
        if not self.thread.is_alive() or not self._ready.is_set() or self._startup_error:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop)
        except RuntimeError:
            return
        self.thread.join(timeout=5)

    def connected(self) -> bool:
        return self._current is not None

    def next_turn(self) -> int:
        # One number per accepted request (PROTOCOL.md). The loop copies it into the events it
        # publishes for that turn, so a reconnecting phone reads one turn at a time.
        with self._state_lock:
            self.turn += 1
            return self.turn

    def notify(self, kind: str, **fields) -> None:
        # Thread-safe event publisher. With no phone connected the Conversation record still
        # advances, so a phone that reconnects mid-turn gets the truth.
        turn = fields.pop("turn", self.turn)
        event = make_event(kind, turn, **fields)
        self.conversation.record(event)
        if kind == "screenshot":
            with self._state_lock:
                self.screenshot_id += 1
                event["id"] = self.screenshot_id
        frames = serialize_event(event)
        try:  # a notify racing stop() would find the loop gone; the phone already left anyway
            asyncio.run_coroutine_threadsafe(self._broadcast(frames), self.loop)
        except RuntimeError:
            pass

    # --- loop and connection handling -----------------------------------------------------------

    async def _shutdown(self) -> None:
        self._stop_event.set()
        if self._current is not None:
            try:
                await self._current.close()
            except Exception:
                pass

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._main())
        except Exception as e:  # most likely the port is taken: shown by start()
            self._startup_error = e
        finally:
            self._ready.set()

    async def _main(self) -> None:
        self._send_lock = asyncio.Lock()
        self._stop_event = asyncio.Event()  # an Event belongs to the loop that awaits it
        # max_size: a recording can be big (a minute of 16 kHz PCM16 is ~2 MB); the library's
        # 1 MiB default would close the socket mid-voice-request with code 1009.
        async with serve(self._handle, self.host, self.port, max_size=32 * 1024 * 1024) as server:
            if self.port == 0 and server.sockets:  # tests bind an ephemeral port
                self.bound_port = server.sockets[0].getsockname()[1]
            self._ready.set()
            await self._stop_event.wait()

    async def _handle(self, ws: ServerConnection) -> None:
        # A new TCP connection: hello first (PROTOCOL.md), then frames until either side closes.
        try:
            frame = await asyncio.wait_for(ws.recv(), HELLO_TIMEOUT)
        except TimeoutError:
            await self._refuse(ws, CLOSE_TIMEOUT, "hello never arrived")
            return
        try:
            command = parse_client(frame)
        except ProtocolError as e:
            await self._refuse(ws, CLOSE_FRAME, str(e))
            return
        if command["type"] != "hello":
            await self._refuse(ws, CLOSE_FRAME, "the first message must be hello")
            return
        if not self.token or not secrets.compare_digest(command["token"].encode(), self.token.encode()):
            await self._refuse(ws, CLOSE_TOKEN, "unknown token")
            return
        with self._state_lock:  # one phone at a time: this one takes over
            current, self._current = self._current, ws
        if current is not None and current.state is State.OPEN:
            await current.close(CLOSE_TAKEN, "another phone just took over")
        try:
            self._send_lock = self._send_lock or asyncio.Lock()
            await self._broadcast([json.dumps(self.conversation.welcome())])
            await self._receive(ws)
        except ConnectionClosed:  # the phone left, or a takeover closed this one; that is normal
            pass
        finally:  # only the owner clears the seat (a replaced connection must not)
            with self._state_lock:
                if self._current is ws:
                    self._current = None
                    self._last_voice = None
                    self._endpointer = None
                    self._streaming = False
                    self.commands.put({"type": "call_end"})  # a phone that left cannot be on a call

    async def _refuse(self, ws: ServerConnection, code: int, reason: str) -> None:
        try:
            await ws.send(json.dumps(make_event("error", 0, text=reason)))
            await ws.close(code, reason)
        except Exception:
            pass

    async def _receive(self, ws: ServerConnection) -> None:
        # The phone's frames of one session. A voice recording parks in _last_voice until the
        # request that uses it (PROTOCOL.md: its WAV frame directly precedes request voice).
        async for frame in ws:
            if isinstance(frame, bytes) and self._streaming:
                # Between listen_start and listen_end, binary frames are raw PCM16 mono chunks. Once the request
                # has ended, chunks already on their way are dropped here, not treated as broken frames.
                if len(frame) > MAX_CHUNK_BYTES:
                    await self._refuse(ws, CLOSE_FRAME, "an audio chunk is too long")
                    return
                if self._endpointer is not None:
                    utterance = self._endpointer.feed(frame)
                    if utterance is not None:
                        self._endpointer = None
                        self._utterance_finished(utterance)
                continue
            try:
                command = parse_client(frame)
            except ProtocolError as e:
                if isinstance(frame, bytes):   # a recording that cannot be read (a tap too short to record, a half-written file) is no reason to drop the phone
                    self.notify("error", text=f"the recording could not be used ({e}): hold the button a little longer")
                    continue
                await self._refuse(ws, CLOSE_FRAME, str(e))
                return
            if command["type"] == "audio":
                with self._state_lock:
                    self._last_voice = (command["samples"], command["rate"])
                continue
            if command["type"] == "request" and command["source"] == "voice":
                with self._state_lock:
                    voice, self._last_voice = self._last_voice, None
                if voice is None:   # its recording was unreadable (told above) or never came: say so, keep the phone connected
                    self.notify("error", text="no recording came with that request: hold the button and try again")
                    self.notify("turn_done")
                    continue
                command["samples"], command["rate"] = voice
            if command["type"] == "listen_start":
                self._endpointer = self._new_endpointer(command["rate"])
                self._streaming = True
                continue
            if command["type"] == "listen_end":
                self._endpointer = None
                self._streaming = False
                continue
            if command["type"] in ("request", "call_start"):
                command["turn"] = self.next_turn()  # the greeting of a call is a turn of its own
            elif command["type"] == "interrupt":
                self.conversation.clear_pending()
            elif command["type"] == "new_session":
                self.conversation.reset()   # at once, so a reconnect right after cannot replay the old chat
            self.commands.put(command)

    def _new_endpointer(self, rate: int):
        from cornet.voice.endpoint import Endpointer  # imported here: tests of the plain protocol never load the voice model
        return (self._endpointer_factory or Endpointer)(silence_end=self.silence_end(), rate=rate)

    def _utterance_finished(self, samples: np.ndarray) -> None:
        # The speaker stopped: it is a voice request, exactly as if the phone had uploaded the recording.
        self.commands.put({"type": "request", "source": "voice", "samples": samples, "rate": 16000,
                           "turn": self.next_turn()})
        self.notify("heard")  # the phone stops streaming and waits for the answer

    async def _broadcast(self, frames: list) -> None:
        # Fire-and-forget from the voice loop; a broken socket just means the phone left.
        client = self._current
        if client is None or self._send_lock is None:
            return
        async with self._send_lock:
            for frame in frames:
                try:
                    await client.send(frame)
                except Exception:
                    return  # the handler for that socket cleans the seat up after its close
