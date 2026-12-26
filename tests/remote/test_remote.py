import asyncio
import contextlib
import io
import json
import wave

import numpy as np
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from cornet.remote import server as remote
from cornet.remote.server import (
    Conversation,
    ProtocolError,
    RemoteServer,
    make_event,
    new_token,
    pairing_payload,
    parse_client,
    parse_pairing_payload,
    serialize_event,
)

# --- pure protocol pieces ------------------------------------------------------------------------


def test_token_is_long_hex_and_unique():
    a, b = new_token(), new_token()
    assert a == a.lower() and len(a) == 64 and int(a, 16) >= 0
    assert a != b


def test_pairing_payload_round_trip():
    url, token = parse_pairing_payload(pairing_payload("ws://100.64.0.1:8567", new_token()))
    assert url == "ws://100.64.0.1:8567" and len(token) == 64
    with pytest.raises(ProtocolError):
        parse_pairing_payload("just a url")


def test_decode_voice_accepts_mono_pcm16():
    # A short mono PCM16 WAV like the phone records.
    samples_in = np.array([0, 12000, -12000, 32767, -32768], dtype=np.int16)
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(samples_in.tobytes())
        wav = buffer.getvalue()
    samples, rate = remote.decode_voice(wav)
    assert rate == 16000
    assert samples.dtype == np.float32 and len(samples) == len(samples_in)
    assert np.allclose(samples[:3], [0.0, 12000 / 32768, -12000 / 32768]) and samples[4] < -0.99


def test_decode_voice_rejects_wrong_shape_and_garbage():
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as w:  # stereo is not a phone recording
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(np.zeros(4, dtype=np.int16).tobytes())
        stereo = buffer.getvalue()
    with pytest.raises(ProtocolError):
        remote.decode_voice(stereo)
    with pytest.raises(ProtocolError):
        remote.decode_voice(b"not a wav file at all")


def test_parse_client_commands():
    assert parse_client('{"type": "hello", "token": "ab"}') == {"type": "hello", "token": "ab"}
    text = parse_client('{"type": "request", "source": "text", "text": "  save and quit  "}')
    assert text == {"type": "request", "source": "text", "text": "save and quit"}
    assert parse_client('{"type": "request", "source": "voice"}') == {"type": "request", "source": "voice"}
    assert parse_client('{"type": "confirm", "yes": true}') == {"type": "confirm", "yes": True}
    assert parse_client('{"type": "confirm", "yes": false}') == {"type": "confirm", "yes": False}
    assert parse_client('{"type": "interrupt"}') == {"type": "interrupt"}


def test_parse_client_rejects_broken_messages():
    bad = [
        b"",                    # empty json frame
        "not json",
        "[]",                   # json but not an object
        '{"type": "nonsense"}',
        '{"type": "hello"}',                              # no token
        '{"type": "hello", "token": 7}',                  # token not a string
        '{"type": "request"}',                            # no source
        '{"type": "request", "source": "spotify"}',
        '{"type": "request", "source": "text", "text": ""}',
        '{"type": "request", "source": "text", "text": "   "}',
        '{"type": "confirm"}',                            # no yes
        '{"type": "confirm", "yes": "yes"}',
    ]
    for frame in bad:
        if isinstance(frame, bytes):
            frame = frame.decode("utf-8", errors="replace")
        with pytest.raises(ProtocolError):
            parse_client(frame)


def test_parse_client_rejects_oversize_text():
    long_text = "a" * (remote.MAX_TEXT_CHARS + 1)
    with pytest.raises(ProtocolError):
        parse_client(f'{{"type": "request", "source": "text", "text": "{long_text}"}}')


def test_parse_client_binary_frames_are_voice():
    # Binary frames must be WAV; a JPEG sent by the phone (or any junk) breaks the connection rules.
    with pytest.raises(ProtocolError):
        parse_client(b"\xff\xd8\xffjunkjpeg")
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(np.array([160, -160], dtype=np.int16).tobytes())
        wav = buffer.getvalue()
    command = parse_client(wav)
    assert command["type"] == "audio" and command["rate"] == 16000
    assert np.allclose(command["samples"], [160 / 32768, -160 / 32768])


def test_parse_client_rejects_oversize_voice(monkeypatch):
    monkeypatch.setattr(remote, "MAX_VOICE_BYTES", 8)
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(np.zeros(64, dtype=np.int16).tobytes())
        wav = buffer.getvalue()
    with pytest.raises(ProtocolError):
        parse_client(wav)


def test_make_event_shape_and_errors():
    assert make_event("status", 2, text="thinking") == {"type": "status", "turn": 2, "text": "thinking"}
    assert make_event("turn_done", 2) == {"type": "turn_done", "turn": 2}
    with pytest.raises(ValueError):  # unknown kind
        make_event("thumb", 1)
    with pytest.raises(ValueError):  # missing required field
        make_event("caption", 1)
    with pytest.raises(ValueError):  # fields the wire contract does not allow
        make_event("status", 1, text="x", volume=11)
    screenshot = make_event("screenshot", 1, jpeg=b"jpg")  # the bytes ride on the event, outside the JSON
    assert screenshot == {"type": "screenshot", "turn": 1, "jpeg": b"jpg"}  # id is assigned by the server later
    assert "jpg" not in serialize_event(screenshot)[0]


def test_serialize_event_frames():
    frames = serialize_event(make_event("transcript", 1, role="cornet", text="Done."))
    assert len(frames) == 1 and '"role": "cornet"' in frames[0]
    screenshot = {"type": "screenshot", "turn": 1, "id": 7, "jpeg": b"\xff\xd8\xffbytes"}
    frames = serialize_event(screenshot)
    assert len(frames) == 2 and frames[1] == b"\xff\xd8\xffbytes"
    assert "jpeg" not in frames[0] and '"id": 7' in frames[0] and isinstance(frames[0], str)


def test_conversation_welcome_shows_history_and_pending_work():
    talk = Conversation()
    talk.record(make_event("status", 0, text="thinking"))
    talk.record(make_event("caption", 1, text="You: hi"))
    talk.record(make_event("transcript", 1, role="user", text="hi"))
    talk.record(make_event("transcript", 1, role="cornet", text="Hello."))
    talk.record({**make_event("screenshot", 1, jpeg=b"jpg"), "id": 4})
    talk.record(make_event("confirm_request", 1, text="I am about to click Save."))
    welcome = talk.welcome()
    assert welcome["protocol"] == remote.PROTOCOL_VERSION
    assert welcome["transcript"] == [
        {"type": "transcript", "turn": 1, "role": "user", "text": "hi"},
        {"type": "transcript", "turn": 1, "role": "cornet", "text": "Hello.",
     }]
    assert welcome["confirm_request"]["text"] == "I am about to click Save."
    assert welcome["status"] == "thinking"  # the status line's words only (PROTOCOL.md)
    assert "screenshot" not in welcome  # screenshots are not replayed
    # A finished turn leaves nothing pending.
    talk.record(make_event("turn_done", 1))
    talk.record(make_event("status", 1, text="ready"))
    welcome = talk.welcome()
    assert "confirm_request" not in welcome and welcome["status"] == "ready"
    # The phone stopping the agent clears the card too.
    talk.record(make_event("confirm_request", 2, text="again"))
    talk.clear_pending()
    assert "confirm_request" not in talk.welcome()


def test_conversation_transcript_is_capped():
    talk = Conversation()
    total = remote.TRANSCRIPT_TURNS + 9
    for turn in range(1, total + 1):
        talk.record(make_event("transcript", turn, role="user", text=f"line {turn}"))
    welcome = talk.welcome()
    assert len(welcome["transcript"]) == remote.TRANSCRIPT_TURNS
    assert welcome["transcript"][0]["text"] == f"line {total - remote.TRANSCRIPT_TURNS + 1}"


def test_parse_client_call_messages():
    assert parse_client(json.dumps({"type": "call_start"})) == {"type": "call_start", "language": "es", "greeting": ""}
    assert parse_client(json.dumps({"type": "call_start", "language": "en"}))["language"] == "en"
    assert parse_client(json.dumps({"type": "call_end"})) == {"type": "call_end"}
    with pytest.raises(ProtocolError):
        parse_client(json.dumps({"type": "call_start", "language": "xx"}))


def test_encode_wav_round_trips_through_decode_voice():
    samples = np.array([0.0, 0.5, -0.5, 1.0], dtype=np.float32)
    decoded, rate = remote.decode_voice(remote.encode_wav(samples, 24000))
    assert rate == 24000 and np.allclose(decoded, samples, atol=1e-3)


def test_binary_fields_belong_to_one_event_kind():
    shot = make_event("screenshot", 1, jpeg=b"\xff\xd8\xffx")
    assert shot["jpeg"] == b"\xff\xd8\xffx"
    speech = make_event("speech", 1, text="Hola", wav=b"RIFFxxxxWAVE")
    frames = serialize_event(speech)
    assert len(frames) == 2 and frames[1] == b"RIFFxxxxWAVE" and "wav" not in frames[0]
    with pytest.raises(ValueError):
        make_event("speech", 1, text="x", jpeg=b"1")  # a JPEG rides only on screenshots


# --- server behaviour, over real localhost sockets -----------------------------------------------

@contextlib.contextmanager
def running_server(token, **kwargs):
    server = RemoteServer(token, port=0, host="127.0.0.1", **kwargs)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def url_of(server: RemoteServer) -> str:
    return f"ws://127.0.0.1:{server.bound_port}"


def hello(token: str) -> str:
    return json.dumps({"type": "hello", "token": token})


def test_server_welcomes_a_paired_phone():
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                return json.loads(await asyncio.wait_for(ws.recv(), 2))
        welcome = asyncio.run(session())
        assert welcome["type"] == "welcome" and welcome["protocol"] == remote.PROTOCOL_VERSION
        assert welcome["transcript"] == [] and "confirm_request" not in welcome


def test_server_replays_transcript_on_reconnect():
    token = new_token()
    with running_server(token) as server:
        # The real publisher needs the server's asyncio loop; seed the durable record directly.
        server.conversation.record(make_event("transcript", 1, role="cornet", text="Saved."))
        server.conversation.record(make_event("confirm_request", 1, text="I am about to click Save."))
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                return json.loads(await asyncio.wait_for(ws.recv(), 2))
        welcome = asyncio.run(session())
        assert welcome["transcript"][0]["text"] == "Saved."
        assert welcome["confirm_request"]["text"] == "I am about to click Save."


def wav_of(samples: np.ndarray, rate: int) -> bytes:
    with io.BytesIO() as buffer:
        with wave.open(buffer, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(samples.astype(np.int16).tobytes())
        return buffer.getvalue()


def test_server_rejects_unknown_token():
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello("0" * 64))
                await ws.recv()  # the error line, then the close
                await ws.recv()
        with pytest.raises(ConnectionClosed) as info:
            asyncio.run(session())
        assert info.value.rcvd.code == remote.CLOSE_TOKEN


def test_server_closes_a_phone_that_stalls_before_hello(monkeypatch):
    monkeypatch.setattr(remote, "HELLO_TIMEOUT", 0.3)  # keep the suite fast
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                try:
                    error = json.loads(await asyncio.wait_for(ws.recv(), 3))
                except ConnectionClosed as closed:  # some sockets deliver the close first
                    return None, closed.rcvd.code
                try:
                    await ws.recv()
                except ConnectionClosed:
                    pass
                return error, remote.CLOSE_TIMEOUT
        error, code = asyncio.run(session())
        assert code == remote.CLOSE_TIMEOUT
        if error is not None:
            assert error["type"] == "error" and "hello" in error["text"]


def test_server_kicks_the_old_phone_when_a_second_one_helloes():
    # The old phone's welcome and its takeover close can arrive in either order; both count.
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as first, connect(url_of(server)) as second:
                await first.send(hello(token))
                await second.send(hello(token))
                await asyncio.wait_for(second.recv(), 2)  # the second phone's welcome
                seen, code = 0, None
                for _ in range(2):
                    try:
                        await asyncio.wait_for(first.recv(), 2)
                        seen += 1
                    except ConnectionClosed as closed:
                        code = closed.rcvd.code
                        break
                return code, seen
        code, seen = asyncio.run(session())
        assert code == remote.CLOSE_TAKEN and seen >= 1


def test_server_delivers_commands_and_assigns_turns():
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                await ws.recv()  # welcome
                await ws.send(json.dumps({"type": "interrupt"}))
                await ws.send(json.dumps({"type": "request", "source": "text", "text": " open notes "}))
        asyncio.run(session())
        assert server.commands.get(timeout=2) == {"type": "interrupt"}
        assert server.commands.get(timeout=2) == {"type": "request", "source": "text",
                                                  "text": "open notes", "turn": 1}
        assert server.turn == 1


def test_server_couples_voice_frames_to_their_request():
    token = new_token()
    with running_server(token) as server:
        wav = wav_of(np.array([320, -320, 320], dtype=np.int16), 16000)
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                await ws.recv()  # welcome
                await ws.send(wav)
                await ws.send(json.dumps({"type": "request", "source": "voice"}))
        asyncio.run(session())
        command = server.commands.get(timeout=2)
        assert command["type"] == "request" and command["source"] == "voice" and command["turn"] == 1
        assert command["rate"] == 16000
        assert np.allclose(command["samples"], [320 / 32768, -320 / 32768, 320 / 32768])


def test_notify_sends_screenshot_and_speech_as_json_then_binary():
    # Through the real notify() path: the bytes must survive make_event and reach the phone.
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                await ws.recv()  # welcome
                server.notify("screenshot", jpeg=b"\xff\xd8\xffshot")
                server.notify("speech", text="Hola", wav=b"RIFFxxxxWAVE")
                return [await asyncio.wait_for(ws.recv(), 2) for _ in range(4)]
        frames = asyncio.run(session())
    assert json.loads(frames[0])["type"] == "screenshot" and frames[1] == b"\xff\xd8\xffshot"
    assert json.loads(frames[2]) == {"type": "speech", "turn": 0, "text": "Hola"} and frames[3] == b"RIFFxxxxWAVE"


def test_call_start_gets_a_turn_and_leaving_ends_the_call():
    token = new_token()
    with running_server(token) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                await ws.recv()  # welcome
                await ws.send(json.dumps({"type": "call_start", "language": "es"}))
        asyncio.run(session())
        assert server.commands.get(timeout=2) == {"type": "call_start", "language": "es", "greeting": "", "turn": 1}
        assert server.commands.get(timeout=2) == {"type": "call_end"}  # the phone closed the socket


def test_commands_the_running_turn_waits_for_do_not_queue_behind_it():
    seen = []
    route = lambda command: remote.dispatch_command(  # noqa: E731
        command, lambda c: seen.append(("now", c["type"])), lambda: seen.append(("stop", "")),
        lambda c: seen.append(("later", c["type"])))
    route({"type": "confirm", "yes": True})
    route({"type": "interrupt"})
    route({"type": "new_session"})
    route({"type": "request", "source": "text", "text": "hi"})
    assert seen == [("now", "confirm"), ("now", "interrupt"), ("stop", ""), ("later", "new_session"),
                    ("later", "request")]


def test_parse_client_new_session_and_reset_forgets_the_conversation():
    assert parse_client(json.dumps({"type": "new_session"})) == {"type": "new_session"}
    talk = Conversation()
    talk.record(make_event("transcript", 1, role="user", text="hi"))
    talk.record(make_event("confirm_request", 1, text="click?"))
    talk.record(make_event("status", 1, text="thinking"))
    talk.reset()
    welcome = talk.welcome()
    assert welcome["transcript"] == [] and "confirm_request" not in welcome and "status" not in welcome


def test_parse_client_listen_messages():
    assert parse_client(json.dumps({"type": "listen_start"})) == {"type": "listen_start", "rate": 16000}
    assert parse_client(json.dumps({"type": "listen_start", "rate": 48000}))["rate"] == 48000
    assert parse_client(json.dumps({"type": "listen_end"})) == {"type": "listen_end"}
    for bad in (100, 96000, "16000", True):
        with pytest.raises(ProtocolError):
            parse_client(json.dumps({"type": "listen_start", "rate": bad}))


def stream_chunk(level: float, seconds: float = 0.1, rate: int = 16000) -> bytes:
    return (np.full(int(seconds * rate), level, dtype=np.float32) * 32767).astype("<i2").tobytes()


def stand_in_endpointer(silence_end, rate):
    from cornet.voice.endpoint import WINDOW, Endpointer
    loud = lambda segment: (np.abs(segment.reshape(-1, WINDOW)).mean(axis=1) > 0.05).astype(np.float32)  # noqa: E731
    return Endpointer(silence_end=silence_end, rate=rate, vad=loud)


def test_streamed_speech_becomes_a_voice_request():
    token = new_token()
    with running_server(token, silence_end=lambda: 0.5, endpointer=stand_in_endpointer) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                await ws.recv()  # welcome
                await ws.send(json.dumps({"type": "listen_start", "rate": 16000}))
                for level, count in ((0.0, 3), (0.3, 8), (0.0, 12)):  # quiet, someone talking, a pause
                    for _ in range(count):
                        await ws.send(stream_chunk(level))
                return json.loads(await asyncio.wait_for(ws.recv(), 2))
        event = asyncio.run(session())
        assert event == {"type": "heard", "turn": 1}
        command = server.commands.get(timeout=2)
        assert command["type"] == "request" and command["source"] == "voice" and command["turn"] == 1
        assert command["rate"] == 16000 and 0.8 <= len(command["samples"]) / 16000 <= 2.0


def test_listen_end_stops_the_stream_without_a_request():
    token = new_token()
    with running_server(token, silence_end=lambda: 0.5, endpointer=stand_in_endpointer) as server:
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                await ws.recv()  # welcome
                await ws.send(json.dumps({"type": "listen_start"}))
                for _ in range(5):
                    await ws.send(stream_chunk(0.3))   # talking, but the phone hangs up before a pause
                await ws.send(json.dumps({"type": "listen_end"}))
                await ws.send(json.dumps({"type": "interrupt"}))   # a plain message, to prove the socket is still fine
        asyncio.run(session())
        assert server.commands.get(timeout=2) == {"type": "interrupt"}  # no voice request was queued before it


def test_new_session_clears_what_a_reconnecting_phone_is_told():
    token = new_token()
    with running_server(token) as server:
        server.notify("transcript", role="user", text="old question")
        async def session():
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                before = json.loads(await asyncio.wait_for(ws.recv(), 2))
                await ws.send(json.dumps({"type": "new_session"}))
                assert (await asyncio.to_thread(server.commands.get, True, 2)) == {"type": "new_session"}
            async with connect(url_of(server)) as ws:
                await ws.send(hello(token))
                after = json.loads(await asyncio.wait_for(ws.recv(), 2))
            return before, after
        before, after = asyncio.run(session())
        assert [line["text"] for line in before["transcript"]] == ["old question"]
        assert after["transcript"] == []


def test_a_suggestions_event_carries_its_options_and_nothing_else():
    import pytest
    from cornet.remote import server as remote
    event = remote.make_event("suggestions", 3, options=["Use Ghostty", "Stop here"])
    assert event == {"type": "suggestions", "turn": 3, "options": ["Use Ghostty", "Stop here"]}
    with pytest.raises(ValueError):
        remote.make_event("suggestions", 3, text="x")


def test_call_start_takes_a_language_and_an_optional_greeting():
    import json
    import pytest
    from cornet.remote import server as remote
    assert remote.parse_client(json.dumps({"type": "call_start", "language": "en", "greeting": " Hi there "})) == {"type": "call_start", "language": "en", "greeting": "Hi there"}
    assert remote.parse_client(json.dumps({"type": "call_start"}))["greeting"] == ""
    with pytest.raises(remote.ProtocolError):
        remote.parse_client(json.dumps({"type": "call_start", "greeting": "x" * 201}))


def test_a_refused_key_or_a_rate_limit_reaches_the_phone_in_plain_words():
    from cornet.loop import remote_turns

    class Refused(Exception):
        def __init__(self, status): self.status_code = status
    assert "Settings > Model" in remote_turns.phone_failure_text(Refused(403))
    assert "limiting requests" in remote_turns.phone_failure_text(Refused(429))
    assert remote_turns.phone_failure_text(ValueError("boom")) == "ValueError: boom"             # anything else keeps its own words


def test_a_browser_preview_is_a_two_frame_event_and_take_over_is_a_command():
    event = make_event("preview", 3, jpeg=b"\xff\xd8jpeg")
    frames = serialize_event(event)
    assert frames[1] == b"\xff\xd8jpeg" and json.loads(frames[0]) == {"type": "preview", "turn": 3}   # JSON first, the picture right after
    with pytest.raises(ValueError):
        make_event("page", 3, jpeg=b"x", url="https://shop.example/")   # only screenshots and previews carry a picture
    assert json.loads(serialize_event(make_event("page", 3, url="https://shop.example/"))[0])["url"] == "https://shop.example/"
    assert parse_client('{"type": "take_over"}') == {"type": "take_over"}
