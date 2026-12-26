"""Developer traces (tracing.py)."""


def test_a_trace_records_nothing_unless_it_is_switched_on(tmp_path, monkeypatch):
    from cornet import tracing as trace
    monkeypatch.setattr(trace, "ROOT", tmp_path)
    trace.configure("")
    trace.start("hello"); trace.event("tool_call", name="click"); trace.image(b"x", "seen")
    assert list(tmp_path.iterdir()) == []                       # off: no folder, no screenshots kept
    trace.configure("local")
    trace.start("hello"); trace.image(b"jpeg", "seen"); trace.event("tool_call", name="click", args={"x": 1})
    folder = next(tmp_path.iterdir())
    assert (folder / "01-seen.jpg").read_bytes() == b"jpeg" and "click" in (folder / "events.jsonl").read_text()
    trace.configure("")


def test_a_request_trace_opens_before_the_agent_and_the_agent_joins_it(tmp_path, monkeypatch):
    import json, time
    from cornet import tracing
    monkeypatch.setattr(tracing, "ROOT", tmp_path)
    tracing.configure("local")
    try:
        tracing.start("open spotify", early=True)
        first = tracing.folder
        tracing.event("intent", source="jev")
        tracing.start("open spotify")                   # the agent's own start for the same request: the same folder
        assert tracing.folder == first
        kinds = [json.loads(line)["kind"] for line in (first / "events.jsonl").read_text().splitlines()]
        assert kinds == ["request", "intent"]
        time.sleep(1.1)                                 # folders are named by the second
        tracing.start("another")                        # a request with no early start opens its own folder
        assert tracing.folder != first
    finally:
        tracing.configure("")


def test_a_jev_call_becomes_a_span_in_the_session_when_phoenix_is_the_trace_mode(monkeypatch):
    import time
    from cornet import tracing
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", lambda name, *a, **k: provider.get_tracer(name))
    monkeypatch.setattr(tracing, "session", "conv-7")
    monkeypatch.setattr(tracing, "mode", "local")
    tracing.span("jev.intent", "CHAIN", "open news", {"label": "act"}, time.time(), 150)      # not phoenix: nothing is recorded
    assert exporter.get_finished_spans() == ()
    monkeypatch.setattr(tracing, "mode", "phoenix")
    tracing.span("jev.intent", "CHAIN", "open news", {"label": "act"}, time.time(), 150)
    (finished,) = exporter.get_finished_spans()
    attrs = finished.attributes
    assert finished.name == "jev.intent" and attrs["session.id"] == "conv-7" and attrs["input.value"] == "open news"
    assert attrs["openinference.span.kind"] == "CHAIN" and '"label": "act"' in attrs["output.value"] and attrs["jev.latency_ms"] == 150


def test_strands_messages_are_copied_into_the_attributes_phoenix_shows():
    import json
    from types import SimpleNamespace
    from cornet import tracing

    def event(name, **attributes):
        return SimpleNamespace(name=name, attributes=attributes, timestamp=0)

    class Span(SimpleNamespace):
        pass
    from opentelemetry.sdk.trace import ReadableSpan
    events = (event("gen_ai.system.message", content=json.dumps([{"text": "be helpful"}])),
              event("gen_ai.user.message", content=json.dumps([{"image": {"source": {"bytes": "<replaced>"}}}, {"text": "close Teams"}])),
              event("gen_ai.assistant.message", content=json.dumps([{"toolUse": {"name": "look", "input": {}}}])),
              event("gen_ai.tool.message", content=json.dumps([{"toolResult": {"content": [{"text": "you will see the screen"}]}}])),
              event("gen_ai.choice", message=json.dumps([{"text": "Teams is closed."}]), finish_reason="end_turn"))
    chat = ReadableSpan(name="chat", attributes={"openinference.span.kind": "LLM"}, events=events)
    out = tracing.to_openinference(chat)
    assert out.attributes["output.value"] == "Teams is closed." and out.attributes["input.value"] == "you will see the screen"
    assert out.attributes["llm.input_messages.0.message.role"] == "user" and "[image]" in out.attributes["llm.input_messages.0.message.content"]
    assert out.attributes["llm.output_messages.0.message.content"] == "Teams is closed."
    tool = ReadableSpan(name="execute_tool say", attributes={}, events=(event("gen_ai.tool.message", content='{"text": "hi"}'), event("gen_ai.choice", message='[{"text": "said"}]')))
    done = tracing.to_openinference(tool)
    assert done.attributes["tool.name"] == "say" and done.attributes["output.value"] == "said"
    assert tracing.to_openinference(SimpleNamespace(name="x")).name == "x"      # anything unexpected passes through
