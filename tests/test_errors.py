"""Errors as the person reads them (errors.py) and the full traceback kept in errors.log (error_log.py)."""


def test_failures_keep_their_traceback(tmp_path, monkeypatch):
    from cornet import error_log
    monkeypatch.setattr(error_log, "ERROR_LOG", tmp_path / "errors.log")
    try:
        [][0]
    except IndexError:
        error_log.log_exception("phone turn")
    text = (tmp_path / "errors.log").read_text()
    assert "phone turn" in text and "IndexError: list index out of range" in text and "test_failures_keep_their_traceback" in text


def test_a_model_call_that_timed_out_is_explained_plainly():
    import httpx
    from cornet.errors import describe
    try:
        try:
            raise httpx.ReadTimeout("slow")
        except httpx.ReadTimeout as inner:
            raise RuntimeError("event loop failed") from inner   # the model library wraps it
    except RuntimeError as wrapped:
        assert describe(wrapped) == "The AI service did not answer in time. Try again in a moment."
    assert describe(ValueError("x")) == "ValueError: x"


def test_a_service_outage_is_explained_plainly_and_is_retryable():
    from cornet.errors import describe, is_transient
    outage = RuntimeError("ServerError: 503 UNAVAILABLE. The service is currently unavailable.")
    assert is_transient(outage) and describe(outage) == "The AI service is temporarily unavailable. Try again in a moment."
    assert not is_transient(ValueError("bad coordinates"))


def test_a_chatgpt_plan_refusal_is_a_sentence_for_the_person_however_the_model_library_wraps_it():
    from cornet.errors import PLAN_SENTENCES, PlanError, provider_refusal, SIGN_IN_AGAIN
    assert provider_refusal(PlanError("subscription_sharing_usage_limit_exceeded")) == (
        "Your ChatGPT plan's limit for apps is used up for now. You can raise it in ChatGPT under Settings > Usage, or wait.")
    assert provider_refusal(PlanError("sign_in_needed")) == SIGN_IN_AGAIN == "Sign in with ChatGPT again in Settings > Model."
    assert "couldn't check your plan's usage" in provider_refusal(PlanError("subscription_sharing_usage_unavailable"))
    assert "can't be used by apps" in provider_refusal(PlanError("no_plan"))
    assert all(provider_refusal(PlanError(code)) == sentence for code, sentence in PLAN_SENTENCES.items())
    wrapped = RuntimeError("the model library's own words")
    wrapped.__cause__ = PlanError("subscription_sharing_usage_limit_exceeded")
    assert "used up for now" in provider_refusal(wrapped)
    assert "token" not in " ".join(PLAN_SENTENCES.values()).lower().replace("tokens", "")   # the sentences name no credential
    assert provider_refusal(type("E", (Exception,), {"code": 401})()) == "Google didn't accept your key. Check it in Settings > Model."   # the other providers are as they were
    assert provider_refusal(type("E", (Exception,), {"code": "some_other_code"})()) is None


def test_a_refused_key_names_the_service_in_use_and_a_settings_problem_is_a_value_error():
    from cornet.errors import SettingsNeeded, UserError, provider_refusal
    refused = type("E", (Exception,), {"status_code": 401})()
    assert provider_refusal(refused, "local", "Strata") == "Strata didn't accept its API key. Paste the current one in Settings > Model."
    assert provider_refusal(refused, "local", "LM Studio").startswith("LM Studio didn't accept its API key")
    assert "is limiting requests" in provider_refusal(type("E", (Exception,), {"status_code": 429})(), "local", "Jan") and provider_refusal(type("E", (Exception,), {"status_code": 429})(), "local", "Jan").startswith("Jan")
    assert provider_refusal(refused, "anthropic") == "Anthropic didn't accept your key. Check it in Settings > Model."
    assert provider_refusal(refused) == "Google didn't accept your key. Check it in Settings > Model."
    assert provider_refusal(refused, "openai").startswith("OpenAI didn't accept")
    assert issubclass(SettingsNeeded, UserError) and issubclass(SettingsNeeded, ValueError)
