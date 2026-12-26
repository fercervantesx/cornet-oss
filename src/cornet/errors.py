"""Errors whose message is written for the person using Cornet, shown as it is (no Python class name in front)."""


class UserError(RuntimeError):
    pass


class SettingsNeeded(UserError, ValueError):
    """Something to set in Settings > Model before Cornet can answer (a key, a model, a server). A ValueError too, as it always was."""


class Refused(UserError):
    """The model service turned the request down (its key, its limit): the sentence already says whose it is and what to do."""


class PermissionNeeded(UserError):
    """A macOS permission Cornet was not given (name: "screen", "accessibility" or "input"). Shown as its sentence, with a row that opens its pane."""

    def __init__(self, name: str, sentence: str) -> None:
        super().__init__(sentence)
        self.name = name


def _timed_out(error: BaseException | None) -> bool:
    seen = set()
    while error is not None and id(error) not in seen:   # the model library wraps the network error
        seen.add(id(error))
        if "Timeout" in type(error).__name__:
            return True
        error = error.__cause__ or error.__context__
    return False


def is_transient(error: BaseException | None) -> bool:
    """A model-service hiccup worth trying again in a moment: a timeout, or the service reporting itself unavailable or overloaded."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        text = f"{type(error).__name__} {error}"
        if "Timeout" in text or any(word in text for word in ("503", "UNAVAILABLE", "overloaded", "529", "502", "504")):
            return True
        error = error.__cause__ or error.__context__
    return False


def describe(error: BaseException) -> str:
    if isinstance(error, UserError):
        return str(error)
    if is_transient(error) and not _timed_out(error):
        return "The AI service is temporarily unavailable. Try again in a moment."
    if _timed_out(error):
        return "The AI service did not answer in time. Try again in a moment."
    return f"{type(error).__name__}: {error}"


KEY_REFUSED = "Google didn't accept your key. Check it in Settings > Model."
RATE_LIMITED = "Google is limiting requests on your key for a minute. Wait a little and try again (free keys have low limits)."


SIGN_IN_AGAIN = "Sign in with ChatGPT again in Settings > Model."
PLAN_REFUSED = "ChatGPT's plan route turned this request down. It is a preview that OpenAI can change; if it keeps happening, use another provider in Settings > Model."
PLAN_SENTENCES = {   # the ChatGPT plan: OpenAI's own codes (errors-and-recovery docs) and Cornet's (sign_in_needed, no_plan, unreachable, interrupted) -> what the person reads
    "subscription_sharing_usage_limit_exceeded": "Your ChatGPT plan's limit for apps is used up for now. You can raise it in ChatGPT under Settings > Usage, or wait.",
    "subscription_sharing_usage_unavailable": "ChatGPT couldn't check your plan's usage just now. Try again in a moment.",
    "subscription_sharing_user_unavailable": "ChatGPT couldn't check your plan's usage just now. Try again in a moment.",
    "subscription_sharing_user_not_eligible": "Your ChatGPT account or workspace doesn't let apps use its plan. Check ChatGPT under Settings > Usage, or use another provider in Settings > Model.",
    "subscription_sharing_unsupported_capability": "ChatGPT's plan can't answer part of this request. Choose another model in Settings > Model, or use another provider.",
    "subscription_sharing_invalid_user": SIGN_IN_AGAIN,
    "sign_in_needed": SIGN_IN_AGAIN,
    "no_plan": "You're signed in, but your ChatGPT plan can't be used by apps. Switch it on in ChatGPT under Settings > Usage (it needs Go, Plus, Pro or Business), or use another provider in Settings > Model.",
    "unreachable": "I can't reach ChatGPT right now. Check your internet and try again.",
    "interrupted": "ChatGPT's answer stopped before it was finished. Try again.",
    "subscription_sharing_route_not_supported": PLAN_REFUSED, "chatpass_v2_scope_not_authorized": PLAN_REFUSED, "chatpass_v2_invalid_authorization_context": PLAN_REFUSED,
    "forbidden": PLAN_REFUSED,
}


class PlanError(RuntimeError):
    """The ChatGPT plan cannot answer. `code` is a key of PLAN_SENTENCES; provider_refusal says it in a sentence. Never carries a token."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


SERVICE_NAMES = {"gemini": "Google", "anthropic": "Anthropic", "openai": "OpenAI", "openrouter": "OpenRouter", "custom": "The server"}


def key_refused(provider: str | None, engine: str = "") -> str:
    """The sentence for a key the service did not accept. `provider` is the one in use; None says Google, as it did before there were others.
    `engine` names the app that serves a model on this Mac (Strata, LM Studio...)."""
    if provider == "local":   # a model on this Mac asks for a key only when an app (Strata, LM Studio...) serves it
        return f"{engine or 'The app serving the model'} didn't accept its API key. Paste the current one in Settings > Model."
    if provider == "chatgpt":
        return SIGN_IN_AGAIN
    return KEY_REFUSED if provider in (None, "gemini") else f"{SERVICE_NAMES.get(provider, 'The AI service')} didn't accept your key. Check it in Settings > Model."


def rate_limited(provider: str | None, engine: str = "") -> str:
    if provider in (None, "gemini"):
        return RATE_LIMITED
    who = (engine or "The app serving the model") if provider == "local" else SERVICE_NAMES.get(provider, "The AI service")
    return f"{who} is limiting requests on your key for a minute. Wait a little and try again."


def provider_refusal(error: BaseException | None, provider: str | None = None, engine: str = "") -> str | None:
    """The sentence for a model service that refused the person's key or is limiting it (retrying cannot help, or only time can), else None.
    The model library may wrap the original error, so the whole chain is read. A Refused already carries its sentence."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, Refused):
            return str(error)
        code = getattr(error, "code", None)
        if isinstance(code, str) and code in PLAN_SENTENCES:
            return PLAN_SENTENCES[code]
        if not isinstance(code, int):
            code = getattr(error, "status_code", None)
        if code in (401, 403) or "API key not valid" in str(error):
            return key_refused(provider, engine)
        if code == 429 or type(error).__name__ == "ModelThrottledException":
            return rate_limited(provider, engine)
        error = error.__cause__ or error.__context__
    return None
