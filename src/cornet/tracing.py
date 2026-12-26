"""Developer tracing: a record of what Cornet saw and did, so its behaviour can be evaluated instead of guessed at.

Off unless settings.json has "trace": "local" (a folder per request) or "phoenix" (also sends OpenTelemetry spans to a Phoenix
server on this Mac, http://127.0.0.1:6006). There is no switch in Settings on purpose: a trace holds the user's screenshots, so
it is a developer tool that stays on this Mac (Phoenix is refused unless it is a local address). Read a folder with
scripts/trace_report.py.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path.home() / "Library/Application Support/Cornet/traces"
PHOENIX = "http://127.0.0.1:6006"
MAX_TEXT = 1500          # characters of any one value kept in the record

mode = ""                # "", "local" or "phoenix"
session = ""             # the conversation this request belongs to (agent/core.py Cornet.set_session): also the Phoenix session.id of its spans
folder: Path | None = None
_count = 0
_exporting = False
_heard: bytes | None = None   # the last recording, kept until the request it started opens its folder
_heard_at = 0.0
HEARD_FRESH = 60.0            # a recording older than this belongs to no request (a typed one must not inherit it)


def configure(setting: str) -> None:
    """Called with settings["trace"] before each request."""
    global mode, _exporting
    mode = setting if setting in ("local", "phoenix") else ""
    if mode == "phoenix" and not _exporting:
        _exporting = True
        host = urlsplit(PHOENIX).hostname
        if host not in ("127.0.0.1", "localhost"):
            raise RuntimeError("traces may only go to a Phoenix server on this Mac")
        import os
        os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = PHOENIX
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from strands.telemetry import StrandsTelemetry
        # Strands records messages as span events, which Phoenix does not show; the exporter copies them into the attributes it reads.
        StrandsTelemetry().tracer_provider.add_span_processor(BatchSpanProcessor(OpenInferenceExporter(OTLPSpanExporter())))


MAX_VALUE = 4000


def _blocks_text(raw) -> str:
    """The words of one Strands message (a JSON list of content blocks, or plain text): text, tool calls and results, reasoning; images as a marker."""
    try:
        blocks = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return str(raw)[:MAX_VALUE]
    if isinstance(blocks, dict):
        blocks = [blocks]
    if not isinstance(blocks, list):
        return str(raw)[:MAX_VALUE]
    parts = []
    for block in blocks:
        if not isinstance(block, dict):
            parts.append(str(block))
        elif "text" in block:
            parts.append(str(block["text"]))
        elif "toolUse" in block:
            use = block["toolUse"]
            parts.append(f"-> {use.get('name')}({json.dumps(use.get('input'), ensure_ascii=False)})")
        elif "toolResult" in block:
            parts.append(" ".join(str(c.get("text", "[image]")) for c in block["toolResult"].get("content", []) if isinstance(c, dict)))
        elif "reasoningContent" in block:
            parts.append("(thinking) " + str(block["reasoningContent"].get("reasoningText", {}).get("text", "")))
        elif "image" in block:
            parts.append("[image]")
    return "\n".join(p for p in parts if p)[:MAX_VALUE]


_ROLE = {"gen_ai.system.message": "system", "gen_ai.user.message": "user", "gen_ai.assistant.message": "assistant", "gen_ai.tool.message": "tool"}


def to_openinference(span):
    """The same span with the messages Strands keeps in events also written as the attributes Phoenix shows: input.value, output.value,
    llm.input_messages and llm.output_messages, tool.name. Anything unexpected leaves the span as it was."""
    try:
        events = list(span.events or ())
        attrs = dict(span.attributes or {})
        said = [(_ROLE[e.name], _blocks_text(e.attributes.get("content", ""))) for e in events if e.name in _ROLE]
        choice = next((_blocks_text(e.attributes.get("message", "")) for e in reversed(events) if e.name == "gen_ai.choice"), "")
        asked = [text for role, text in said if role in ("user", "tool")]
        if span.name == "chat":
            conversation = [(role, text) for role, text in said if role != "system"][-20:]
            for i, (role, text) in enumerate(conversation):
                attrs[f"llm.input_messages.{i}.message.role"] = role
                attrs[f"llm.input_messages.{i}.message.content"] = text
            if choice:
                attrs["llm.output_messages.0.message.role"] = "assistant"
                attrs["llm.output_messages.0.message.content"] = choice
        if span.name.startswith("execute_tool "):
            attrs["tool.name"] = span.name[len("execute_tool "):]
        if asked:
            attrs["input.value"] = asked[-1]
        if choice:
            attrs["output.value"] = choice
        from opentelemetry.sdk.trace import ReadableSpan
        return ReadableSpan(name=span.name, context=span.context, parent=span.parent, resource=span.resource, attributes=attrs, events=span.events,
                            links=span.links, kind=span.kind, status=span.status, start_time=span.start_time, end_time=span.end_time,
                            instrumentation_scope=span.instrumentation_scope)
    except Exception:
        return span


class OpenInferenceExporter:
    """Wraps an OpenTelemetry span exporter: every span goes out through to_openinference."""

    def __init__(self, inner):
        self.inner = inner

    def export(self, spans):
        return self.inner.export([to_openinference(span) for span in spans])

    def shutdown(self):
        return self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000):
        return self.inner.force_flush(timeout_millis) if hasattr(self.inner, "force_flush") else True


def hold_audio(samples, rate: int = 16000) -> None:
    """The spoken request, to be saved with the trace that follows (to judge speech recognition on real recordings)."""
    global _heard, _heard_at
    if not mode:
        return
    import io
    import wave

    import numpy as np
    pcm = (np.clip(np.asarray(samples, dtype="float32"), -1, 1) * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate); wav.writeframes(pcm)
    _heard, _heard_at = out.getvalue(), time.time()


_early_at = 0.0               # when start(early=True) opened this request's folder; the agent's own start() then joins it
EARLY_FRESH = 30.0


def start(request: str, early: bool = False) -> None:
    """A new request: a new folder. Follow-up rounds of the same request keep adding to it. early=True opens it before the agent runs
    (so the intent and fast-path decisions are in it); the agent's later start() for the same request then reuses that folder."""
    global folder, _count, _early_at
    if not mode:
        return
    if not early and time.time() - _early_at < EARLY_FRESH:
        _early_at = 0.0
        return
    _early_at = time.time() if early else 0.0
    folder = ROOT / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    _count = 0
    event("request", text=request, session=session)
    global _heard
    if _heard is not None and time.time() - _heard_at < HEARD_FRESH:
        (folder / "00-heard.wav").write_bytes(_heard)
    _heard = None


def span(name: str, kind: str, text: str, output: dict, started: float, ms: float, **attributes) -> None:
    """A finished call to a decision model (Jev) as an OpenTelemetry span, so Phoenix shows it in the session beside the Strands spans.
    `started` is time.time() when the call began. No-op unless the trace mode is "phoenix". Never raises."""
    if mode != "phoenix":
        return
    try:
        from opentelemetry import trace
        s = trace.get_tracer("cornet").start_span(
            name, start_time=int(started * 1e9),
            attributes={"openinference.span.kind": kind, "session.id": session, "input.value": text[:MAX_TEXT],
                        "output.value": json.dumps(output, ensure_ascii=False, default=str)[:MAX_TEXT], "jev.latency_ms": round(ms), **attributes})
        s.end(end_time=int((started + ms / 1000) * 1e9))
    except Exception:
        pass


def event(kind: str, **data) -> None:
    if not mode or folder is None:
        return
    clipped = {k: (v if not isinstance(v, str) or len(v) <= MAX_TEXT else v[:MAX_TEXT] + f"... [{len(v)} chars]") for k, v in data.items()}
    with open(folder / "events.jsonl", "a") as out:
        out.write(json.dumps({"t": round(time.time(), 2), "kind": kind, **clipped}, ensure_ascii=False, default=str) + "\n")


def image(jpeg: bytes, label: str) -> None:
    """Keeps a screenshot the model was shown (or that checked its work) beside the events."""
    global _count
    if not mode or folder is None:
        return
    _count += 1
    name = f"{_count:02d}-{label}.jpg"
    (folder / name).write_bytes(jpeg)
    event("image", file=name, label=label)
