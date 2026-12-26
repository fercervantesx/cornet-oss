"""The model a profile names (agent/model.py): built from fakes of nothing, because making a Strands model opens no connection."""

from types import SimpleNamespace

import pytest

from cornet.agent import model as agent_model
from cornet.errors import PLAN_SENTENCES


def test_claude_with_the_persons_key_is_anthropics_model_with_no_kept_alive_connections_and_a_cache():
    from strands.models.anthropic import AnthropicModel
    built = agent_model.build_model({"provider": "anthropic", "model_id": "claude-haiku-5-5", "api_key": "sk-ant-1"})
    assert type(built) is AnthropicModel
    assert built.client.api_key == "sk-ant-1" and built.client.timeout == agent_model.CALL_TIMEOUT_MS / 1000 and built.client.max_retries == 0
    assert str(built.client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert built.config["model_id"] == "claude-haiku-5-5" and built.config["max_tokens"] == agent_model.MAX_REPLY
    assert built.config["cache_config"].strategy == "anthropic"
    args = agent_model.anthropic_client_args("k", "https://example.test")
    assert args["max_retries"] == 0 and args["timeout"] == 60 and args["base_url"] == "https://example.test"


@pytest.mark.parametrize("provider, address, limit", [("openai", "https://api.openai.com/v1", "max_completion_tokens"),
                                                      ("openrouter", "https://openrouter.ai/api/v1", "max_tokens")])
def test_openai_and_openrouter_are_the_openai_compatible_model_with_their_own_address_and_the_persons_key(provider, address, limit):
    from strands.models.openai import OpenAIModel
    built = agent_model.build_model({"provider": provider, "model_id": "some-model", "api_key": "sk-1", "base_url": "http://ignored/v1"})
    assert isinstance(built, OpenAIModel) and type(built) is agent_model.compatible_model_class()
    assert str(built.client_args["base_url"]) == address and built.client_args["api_key"] == "sk-1"
    assert built.client_args["timeout"] == agent_model.CALL_TIMEOUT_MS / 1000 and built.client_args["max_retries"] == 0   # turn() retries
    assert built.config["model_id"] == "some-model" and built.config["params"] == {limit: agent_model.MAX_REPLY}


def test_a_custom_server_is_the_same_model_at_the_address_the_person_gave_with_a_key_only_if_it_has_one():
    profile = {"provider": "custom", "model_id": "qwen-vl", "api_key": None, "base_url": " http://localhost:1234/v1 "}
    built = agent_model.build_model(profile)
    assert type(built) is agent_model.compatible_model_class()
    assert built.client_args["base_url"] == "http://localhost:1234/v1" and built.client_args["api_key"] == "no-key"   # never this Mac's OPENAI_API_KEY
    assert built.client_args["timeout"] == 60 and built.client_args["max_retries"] == 0 and built.config["params"] == {"max_tokens": agent_model.MAX_REPLY}
    assert agent_model.build_model({**profile, "api_key": "k"}).client_args["api_key"] == "k"


def test_every_openai_compatible_server_gets_a_picture_without_the_format_field_some_of_them_refuse():
    sent = agent_model.compatible_model_class().format_request_message_content({"image": {"format": "jpeg", "source": {"bytes": b"abc"}}})
    assert sent["type"] == "image_url" and sent["image_url"]["url"].startswith("data:image/jpeg;base64,") and "format" not in sent["image_url"]
    assert agent_model.compatible_model_class().format_request_message_content({"text": "hi"}) == {"text": "hi", "type": "text"}


def test_what_is_missing_is_said_in_a_sentence_before_any_call_is_made():
    for provider in ("anthropic", "openai", "openrouter"):
        with pytest.raises(ValueError, match="key saved"):
            agent_model.build_model({"provider": provider, "model_id": "m", "api_key": None})
        with pytest.raises(ValueError, match="no model chosen"):
            agent_model.build_model({"provider": provider, "model_id": "", "api_key": "k"})
    with pytest.raises(ValueError, match="no model chosen"):
        agent_model.build_model({"provider": "custom", "model_id": "", "api_key": None, "base_url": "http://localhost:1234/v1"})
    for address in ("", "localhost:1234", "ftp://x"):
        with pytest.raises(ValueError, match="server address"):
            agent_model.build_model({"provider": "custom", "model_id": "m", "api_key": None, "base_url": address})
    with pytest.raises(ValueError, match="unknown provider"):
        agent_model.build_model({"provider": "nobody", "model_id": "m"})


# --- the ChatGPT plan (agent/chatgpt_auth.py) -----------------------------------------------------------------------------------------------------------------

NOT_ON_THE_PLAN_ROUTE = {"background", "conversation", "max_output_tokens", "max_tool_calls", "metadata", "moderation", "multi_agent", "previous_response_id", "prompt",
                         "prompt_cache_retention", "safety_identifier", "temperature", "top_logprobs", "top_p", "truncation", "user"}   # OpenAI's preview-limitations page
PLAN_ROUTE_KEYS = {"model", "input", "stream", "store", "instructions", "tools"}


class FakeOpenAI:
    """openai.AsyncOpenAI for one call: remembers how it was made and what was asked, and answers with the scripted stream (or error)."""
    made, asked, script = [], [], []

    def __init__(self, **args):
        FakeOpenAI.made.append(args)
        self.responses = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *error):
        return False

    async def create(self, **request):
        FakeOpenAI.asked.append(request)
        step = FakeOpenAI.script.pop(0) if FakeOpenAI.script else EVENTS_OK
        if isinstance(step, Exception):
            raise step

        async def events():
            for event in step:
                yield event
        return events()


def event(kind, **fields):
    return SimpleNamespace(type=kind, **fields)


EVENTS_OK = [event("response.created", response=SimpleNamespace(id="r1")), event("response.output_text.delta", delta="Hi"),
             event("response.completed", response=SimpleNamespace())]
MESSAGES = [{"role": "user", "content": [{"text": "open notes"}, {"image": {"format": "jpeg", "source": {"bytes": b"abc"}}}]},
            {"role": "assistant", "content": [{"toolUse": {"toolUseId": "c1", "name": "click", "input": {"x": 1}}}]},
            {"role": "user", "content": [{"toolResult": {"toolUseId": "c1", "status": "success", "content": [{"text": "done"}]}}]}]
SPECS = [{"name": "click", "description": "Click.", "inputSchema": {"json": {"type": "object", "properties": {"x": {"type": "number"}}}}}]


@pytest.fixture
def plan(monkeypatch):
    """A model for the ChatGPT plan whose OpenAI client is the fake above and whose sign-in gives the token "tok-1" (renewing it is chatgpt_auth's own test)."""
    from cornet.agent import chatgpt_auth
    monkeypatch.setattr("strands.models.openai_responses.openai.AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(chatgpt_auth, "access_token", lambda: "tok-1")
    FakeOpenAI.made, FakeOpenAI.asked, FakeOpenAI.script = [], [], []
    return agent_model.build_model({"provider": "chatgpt", "model_id": "gpt-x", "api_key": None})


def run(model, messages=MESSAGES, specs=SPECS):
    import asyncio

    async def collect():
        return [chunk async for chunk in model.stream(messages, specs, "You are Cornet.")]
    return asyncio.run(collect())


def test_the_chatgpt_plan_is_the_responses_model_at_openais_address_with_no_key_and_no_parameters(plan):
    from strands.models.openai_responses import OpenAIResponsesModel
    assert isinstance(plan, OpenAIResponsesModel) and type(plan) is agent_model.chatgpt_model_class()
    assert plan.client_args["base_url"] == "https://api.openai.com/v1" and plan.client_args["max_retries"] == 0 and plan.client_args["timeout"] == 60
    assert plan.config["model_id"] == "gpt-x" and plan.config["params"] == {} and not plan.config.get("stateful")
    assert agent_model.chatgpt_model_class() is agent_model.chatgpt_model_class()
    with pytest.raises(ValueError, match="no model chosen"):
        agent_model.build_model({"provider": "chatgpt", "model_id": "", "api_key": None})


def test_the_request_to_the_plan_carries_only_what_the_route_accepts_and_the_token_of_that_moment(plan):
    run(plan)
    (request,) = FakeOpenAI.asked
    assert set(request) == PLAN_ROUTE_KEYS and not set(request) & NOT_ON_THE_PLAN_ROUTE
    assert request["store"] is False and request["stream"] is True and request["model"] == "gpt-x" and request["instructions"] == "You are Cornet."   # the system text is not an input item
    assert all(item.get("role") != "system" for item in request["input"]) and "previous_response_id" not in request
    assert request["input"][0]["content"] == [{"type": "input_text", "text": "open notes"}, {"type": "input_image", "image_url": "data:image/jpeg;base64,YWJj"}]
    assert request["input"][1:] == [{"type": "function_call", "call_id": "c1", "name": "click", "arguments": '{"x": 1}', "namespace": "cornet"},
                                    {"type": "function_call_output", "call_id": "c1", "output": "done"}]   # the whole history is sent each time
    (namespace,) = request["tools"]
    assert namespace["type"] == "namespace" and namespace["name"] == "cornet" and namespace["description"]
    assert [(tool["type"], tool["name"]) for tool in namespace["tools"]] == [("function", "click")]
    assert FakeOpenAI.made == [{"api_key": "tok-1", "base_url": "https://api.openai.com/v1", "timeout": 60, "max_retries": 0}]   # the signed-in person's token, not a key
    assert "tok-1" not in str(plan.config)
    assert set(plan._format_request(MESSAGES, SPECS, "x", {"auto": {}})) == PLAN_ROUTE_KEYS | {"tool_choice"}   # an asked-for tool choice is sent (the route does not refuse it)
    assert "tools" not in plan._format_request(MESSAGES, None, "x") and "instructions" not in plan._format_request(MESSAGES, None, None)


def test_a_cache_setting_or_a_parameter_that_the_route_rejects_never_reaches_it(plan):
    plan.config["params"] = {"temperature": 0.2, "max_output_tokens": 50, "metadata": {"a": "b"}, "user": "u", "truncation": "auto"}   # whatever put them there
    assert not set(plan._format_request(MESSAGES, SPECS, "x")) & NOT_ON_THE_PLAN_ROUTE


def test_the_answer_is_read_through_response_completed_and_a_stream_that_just_stops_is_an_interrupted_answer(plan):
    from cornet.errors import PlanError
    kinds = [list(chunk)[0] for chunk in run(plan)]
    assert kinds[0] == "messageStart" and kinds[-1] == "messageStop"
    FakeOpenAI.script = [EVENTS_OK[:2]]   # no terminal event
    with pytest.raises(PlanError) as cut:
        run(plan)
    assert cut.value.code == "interrupted"
    FakeOpenAI.script = [[*EVENTS_OK[:2], event("response.incomplete", response=SimpleNamespace(usage=None, incomplete_details=None))]]
    assert list(run(plan)[-1]) == ["messageStop"]   # an incomplete one is a terminal event too: it is the model's own cut-off, handled as Strands does


def test_the_watched_stream_is_closed_the_way_strands_closes_it():
    import asyncio
    from cornet.agent.model import _Ended

    class WithClose:
        closed = False
        def __aiter__(self): return self
        async def close(self): self.closed = True

    class WithAclose(WithClose):
        close = None
        async def aclose(self): self.closed = True

    for stream in (WithClose(), WithAclose()):
        asyncio.run(_Ended(stream).close())
        assert stream.closed


def test_a_plan_that_refuses_is_said_in_a_sentence_and_not_one_retry_is_made(plan):
    import httpx
    import openai
    from cornet.errors import PlanError, provider_refusal
    from strands import Agent

    def refused(code, status=429):
        request = httpx.Request("POST", "https://api.openai.com/v1/responses")
        return openai.APIStatusError("limit", response=httpx.Response(status, request=request), body={"code": code, "message": "no"})
    failed = lambda code: [event("response.created", response=SimpleNamespace(id="r")),   # noqa: E731
                           event("response.failed", response=SimpleNamespace(error=SimpleNamespace(code=code, message="used up")))]
    for step in (refused("subscription_sharing_usage_limit_exceeded"), failed("subscription_sharing_usage_limit_exceeded"),   # a 429 before the stream, and a failure inside it
                 refused("subscription_sharing_usage_unavailable", 503), failed("subscription_sharing_user_not_eligible")):
        FakeOpenAI.asked, FakeOpenAI.script = [], [step]
        with pytest.raises(PlanError) as limit:
            Agent(model=plan, callback_handler=None)("hello")   # Strands would retry a throttled call for minutes: this is not one
        assert len(FakeOpenAI.asked) == 1
        assert provider_refusal(limit.value) in PLAN_SENTENCES.values() and "retry" not in str(limit.value)
    FakeOpenAI.script = [refused("subscription_sharing_usage_limit_exceeded")]
    with pytest.raises(PlanError) as limit:
        run(plan)
    assert provider_refusal(limit.value) == "Your ChatGPT plan's limit for apps is used up for now. You can raise it in ChatGPT under Settings > Usage, or wait."


def test_a_sign_in_that_openai_does_not_accept_and_a_missing_sign_in_ask_for_a_new_one(plan, monkeypatch):
    import httpx
    import openai
    from cornet.agent import chatgpt_auth
    from cornet.errors import PlanError, provider_refusal
    for status, said in ((401, "sign_in_needed"), (403, "forbidden")):   # {"detail": ...}: no code to read
        request = httpx.Request("POST", "https://api.openai.com/v1/responses")
        FakeOpenAI.script = [openai.APIStatusError("no", response=httpx.Response(status, request=request), body={"detail": "no"})]
        with pytest.raises(PlanError) as refused:
            run(plan)
        assert refused.value.code == said
    assert provider_refusal(refused.value) and "Google" not in provider_refusal(refused.value)   # not the Gemini key sentence the 401 and 403 numbers give elsewhere

    def nobody():
        raise PlanError("sign_in_needed")
    monkeypatch.setattr(chatgpt_auth, "access_token", nobody)
    FakeOpenAI.made = []
    with pytest.raises(PlanError, match="sign_in_needed"):
        run(plan)
    assert FakeOpenAI.made == []   # nothing was sent


def test_a_failure_that_is_not_the_plans_passes_through_untouched():
    assert agent_model.plan_error(ValueError("x")) is None and agent_model.plan_error(None) is None
    wrapped = RuntimeError("outer")
    wrapped.__cause__ = ValueError("inner")
    assert agent_model.plan_error(wrapped) is None
    assert agent_model.plan_error(type("E", (Exception,), {"code": "rate_limit_exceeded", "status_code": 429})()) is None   # an ordinary rate limit is Strands' to retry
    chained = RuntimeError("throttled")
    chained.__cause__ = type("E", (Exception,), {"code": "subscription_sharing_usage_limit_exceeded"})()
    assert agent_model.plan_error(chained).code == "subscription_sharing_usage_limit_exceeded"
