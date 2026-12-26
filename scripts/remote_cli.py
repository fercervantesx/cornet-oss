"""A mock phone in a terminal: it pairs with a running Cornet and sends what the real app will.

The Mac app hosts the remote server (Settings > Remote, once its toggle is on and a token exists).
Find the token on this Mac with:
  security find-generic-password -s Cornet -a remote -w

Interactive mode:
  uv run python scripts/remote_cli.py --token <hex>
    t <text>       typed request
    v <file.wav>   voice request (the file: WAV, PCM16, mono - expect phone-quality nonsense)
    y / n          approve or decline the confirm card
    stop           stop the agent like Esc does on the Mac
    q              quit

One-shot mode (sends the request, prints events until the turn is done):
  uv run python scripts/remote_cli.py --token <hex> --text "what is on my screen"
  uv run python scripts/remote_cli.py --token <hex> --voice voice.wav --auto-confirm
"""

import argparse
import asyncio
import json
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from cornet.remote import server as remote

TMP = Path("/tmp/cornet-remote")  # screenshots land here; there is nothing to scroll in a terminal


class MockPhone:
    """The behaviors of the future mobile app, printed as lines instead of drawn as screens."""

    def __init__(self, url: str, token: str, auto_confirm: bool) -> None:
        self.url, self.token = url, token
        self.auto_confirm = auto_confirm
        self.ws = None
        self.pending_jpeg = None      # set by a screenshot event, consumed by its binary frame
        self.start_request = None     # one-shot mode: the request to send on joining
        self.timeout = 180.0

    async def chat(self) -> None:
        async with connect(self.url) as ws:
            self.ws = ws
            await ws.send(json.dumps({"type": "hello", "token": self.token}))
            reader = asyncio.create_task(self.read())
            try:
                if self.start_request is not None:
                    kind, value = self.start_request
                    if kind == "voice":
                        await self.request_voice(value)
                    else:
                        await self.request_text(value)
                    await self.read_until_done()
                else:
                    await self.interact()
            finally:
                reader.cancel()
                try:
                    await reader
                except (asyncio.CancelledError, ConnectionClosed):
                    pass

    # --- output --------------------------------------------------------------------------------

    async def read(self) -> None:
        while True:
            message = await self.ws.recv()
            if isinstance(message, bytes):
                self.jpeg_frame(message)
            else:
                self.event(json.loads(message))

    def event(self, event: dict) -> None:
        kind = event["type"]
        if kind == "welcome":
            lines = event.get("transcript", [])
            print(f"— welcome (protocol {event.get('protocol')}); {len(lines)} transcript lines")
            for line in lines:
                print(f"    {line['role']} (turn {line['turn']}): {line['text']}")
            if "confirm_request" in event:
                self.event(event["confirm_request"])
            if "status" in event:
                print(f"    [status] {event['status']}")  # welcome carries the status line's words only
        elif kind == "screenshot":
            note = f"    [screenshot {event['id']}] turn {event['turn']} — JPEG follows"
            print(note)
            self.pending_jpeg = event["id"]
        elif kind == "confirm_request":
            print(f"    [confirm] {event['text']}  (reply y or n)")
            if self.auto_confirm:  # the CLI approves immediately, like the phone's button
                asyncio.create_task(self.confirm(True))
        elif kind == "speech":
            print(f"    [speech] {event['text']}  (WAV follows)")
        elif kind in ("status", "caption", "transcript", "turn_done", "error"):
            role = f" {event['role']}:" if kind == "transcript" else ""
            print(f"    [{kind}{role}] {event.get('text', '')}")

    def jpeg_frame(self, blob: bytes) -> None:
        # The one binary frame awaited by the last screenshot event (PROTOCOL.md: framing).
        TMP.mkdir(parents=True, exist_ok=True)
        if blob[:4] == b"RIFF":  # spoken audio, not a screenshot
            self.speech_count = getattr(self, "speech_count", 0) + 1
            path = TMP / f"speech-{self.speech_count}.wav"
            path.write_bytes(blob)
            print(f"        saved {path} ({len(blob)} bytes)")
            return
        if self.pending_jpeg is None:
            print(f"    [binary frame] {len(blob)} bytes (unsolicited)")
            return
        path = TMP / f"screenshot-{self.pending_jpeg}.jpg"
        path.write_bytes(blob)
        print(f"        saved {path} ({len(blob)} bytes)")
        self.pending_jpeg = None

    # --- input ---------------------------------------------------------------------------------

    async def interact(self) -> None:
        while True:
            line = await asyncio.to_thread(input)
            head, _, tail = line.strip().partition(" ")
            try:
                if head in ("q", "quit"):
                    return
                elif head == "t":
                    await self.request_text(tail)
                elif head == "v":
                    await self.request_voice(Path(tail))
                elif head in ("y", "n"):
                    await self.confirm(head == "y")
                elif head == "stop":
                    await self.stop()
                else:
                    print("commands: t <text> | v <file.wav> | y | n | stop")
            except remote.ProtocolError as e:
                print(f"! {e}")

    async def read_until_done(self) -> None:
        try:
            await asyncio.wait_for(self.read(), timeout=self.timeout)
        except (ConnectionClosed, TimeoutError):
            pass

    async def request_text(self, text: str) -> None:
        if not text.strip():
            print("! t needs the request text")
            return
        await self.ws.send(json.dumps({"type": "request", "source": "text", "text": text.strip()}))

    async def request_voice(self, path: Path) -> None:
        # Read before sending: the Mac accepts one recording per request.
        blob = path.read_bytes()
        if not remote.looks_like_wav(blob):
            print(f"! {path} is not a WAV recording")
            return
        await self.ws.send(blob)
        await self.ws.send(json.dumps({"type": "request", "source": "voice"}))
        print(f"— sent {path} ({len(blob)} bytes) as a voice request")

    async def confirm(self, yes: bool) -> None:
        await self.ws.send(json.dumps({"type": "confirm", "yes": yes}))

    async def stop(self) -> None:
        await self.ws.send(json.dumps({"type": "interrupt"}))


def main() -> None:
    parser = argparse.ArgumentParser(description="Drive Cornet like the mobile app will. (PROTOCOL.md)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=remote.PORT)
    parser.add_argument("--token", help="the pairing token; also the first thing Settings shows")
    parser.add_argument("--text", help="one typed request, then leave")
    parser.add_argument("--voice", help="one voice recording (WAV), then leave")
    parser.add_argument("--auto-confirm", action="store_true", help="approve confirm cards by itself")
    parser.add_argument("--timeout", type=float, default=180.0, help="seconds to wait in one-shot mode")
    args = parser.parse_args()
    phone = MockPhone(f"ws://{args.host}:{args.port}", args.token or "", args.auto_confirm)
    if args.text or args.voice:
        phone.start_request = ("voice" if args.voice else "text", args.voice or args.text)
        phone.timeout = args.timeout
    try:
        asyncio.run(phone.chat())
    except ConnectionClosed as closed:
        reason = closed.rcvd
        print(f"— connection closed {reason and reason.code} {reason and reason.reason!r}")


if __name__ == "__main__":
    main()
