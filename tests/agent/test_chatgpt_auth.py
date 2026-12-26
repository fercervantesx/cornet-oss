"""Signing in with ChatGPT and using the plan (agent/chatgpt_auth.py): OpenAI's token endpoint, ID-token keys, browser and Keychain are all fakes.
Nothing here reaches the network (the callback listener is on 127.0.0.1), opens a browser or touches the real Keychain."""

import base64
import hashlib
import io
import json
import threading
import time
import urllib.request
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from cornet.agent import chatgpt_auth as A
from cornet.errors import PLAN_SENTENCES, PlanError, UserError

SECRETS = ("access-1", "refresh-1", "access-2", "refresh-2")   # what must never show in an output, a log or an error
NONCE = {"value": "N"}   # the nonce of the attempt in progress: the browser fake reads it from the sign-in address, and the ID token the fake OpenAI issues carries it
PLAN = " ".join(("openid", "profile", "email", "offline_access", "resource.invoke", A.PLAN_SCOPE))


@pytest.fixture
def vault(monkeypatch):
    """The Keychain as a dict, and nothing remembered from an earlier test."""
    kept = {}
    monkeypatch.setattr(A.keys, "get_key", kept.get)
    monkeypatch.setattr(A.keys, "read_key", kept.get)
    monkeypatch.setattr(A.keys, "set_key", kept.__setitem__)
    monkeypatch.setattr(A.keys, "delete_key", lambda name: kept.pop(name, None))
    monkeypatch.setattr(A, "_cache", A._UNREAD)
    monkeypatch.setattr(A.time, "sleep", lambda seconds: None)
    return kept


@pytest.fixture
def signing(monkeypatch):
    """OpenAI's signing key (a fake pair) and a function that makes ID tokens with it (made when OpenAI answers, so they carry the attempt's nonce)."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(A, "_jwks", lambda: SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=private.public_key())))

    def make(client="oaiapp_1", key=private, algorithm="RS256", **claims):
        def token():
            body = {"iss": A.ISSUER, "aud": client, "sub": "user-1", "iat": time.time(), "exp": time.time() + 600, "nonce": NONCE["value"], "email": "someone@example.com", **claims}
            return jwt.encode({k: v for k, v in body.items() if v is not None}, key, algorithm=algorithm, headers={"kid": "k1"})
        return token
    return make


class OpenAI:
    """The token endpoint: records every form posted, answers from a script (a status and a body), or a network failure."""

    def __init__(self, monkeypatch, *answers):
        self.sent, self.answers = [], list(answers)
        monkeypatch.setattr(A, "_post", self.post)

    def post(self, url, form):
        self.sent.append((url, dict(form)))
        answer = self.answers.pop(0) if self.answers else (200, {})
        if isinstance(answer, Exception):
            raise answer
        return answer() if callable(answer) else answer


def tokens(id_token, scope=PLAN, access="access-1", refresh="refresh-1", **more):
    return lambda: (200, {"access_token": access, "refresh_token": refresh, "id_token": id_token(), "token_type": "Bearer", "expires_in": 3600, "scope": scope, **more})


def browser(callback, **answer):
    """The person's browser: reads the sign-in address, remembers it, and sends the answer to Cornet's own callback (what OpenAI's page redirects to)."""
    seen = {}

    def open_browser(url):
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        seen.update(url=url, query=query)
        NONCE["value"] = query["nonce"]
        reply = {"state": query["state"], **callback(query)}
        urllib.request.urlopen(f"{query['redirect_uri']}?{'&'.join(f'{k}={v}' for k, v in reply.items() if v is not None)}").read()
        seen["reply"] = reply
    return open_browser, seen


def signed_in(vault, monkeypatch, signing, scope=PLAN, **more):
    """A first sign-in that worked; the OpenAI fake is returned."""
    server = OpenAI(monkeypatch, tokens(signing(), scope=scope, **more))
    A.sign_in(open_browser=browser(lambda q: {"code": "c1", "client_id": "oaiapp_1"})[0])
    return server


def test_the_pkce_challenge_is_the_s256_of_a_fresh_verifier():
    verifier, challenge = A.pkce()
    assert challenge == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=") and "=" not in challenge
    assert len(verifier) >= 43 and A.pkce()[0] != verifier


def test_the_first_sign_in_registers_cornet_and_a_later_one_uses_the_client_it_was_issued():
    first = A.authorize_url(A.DYNAMIC, "urn:uuid:h", "http://127.0.0.1:1455/auth/callback", "S", "N", "C", id_token="ID", reconsent=True)
    parts = urlsplit(first)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://auth.openai.com/api/accounts/authorize"
    assert {k: v[0] for k, v in parse_qs(parts.query).items()} == {
        "client_id": "dynamic_agent_client", "agent_name_hint": "Cornet", "ext_agent_host_id": "urn:uuid:h", "response_type": "code",
        "redirect_uri": "http://127.0.0.1:1455/auth/callback", "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct",
        "resource": "https://api.openai.com/v1", "state": "S", "nonce": "N", "code_challenge_method": "S256", "code_challenge": "C"}   # no secret, no hints at a registration
    assert "client_secret" not in first and "%20" in first   # the scope is encoded, never sent with a space
    again = {k: v[0] for k, v in parse_qs(urlsplit(A.authorize_url("oaiapp_1", "urn:uuid:h", "http://127.0.0.1:55555/auth/callback", "S", "N", "C", id_token="ID")).query).items()}
    assert again["client_id"] == "oaiapp_1" and again["id_token_hint"] == "ID" and "agent_name_hint" not in again and "prompt" not in again
    assert parse_qs(urlsplit(A.authorize_url("oaiapp_1", "h", "r", "S", "N", "C", reconsent=True)).query)["prompt"] == ["consent"]


def test_a_sign_in_exchanges_the_code_with_the_issued_client_checks_the_id_token_and_keeps_one_protected_record(vault, signing, monkeypatch, capsys, caplog):
    caplog.set_level("DEBUG")
    server = OpenAI(monkeypatch, tokens(signing()))
    open_browser, seen = browser(lambda q: {"code": "code-1", "client_id": "oaiapp_1", "scope": PLAN.replace(" ", "+")})
    assert A.sign_in(open_browser=open_browser) == "ready"
    query = seen["query"]
    assert query["redirect_uri"].startswith("http://127.0.0.1:") and query["redirect_uri"].endswith("/auth/callback")
    (url, form), = server.sent
    assert url == A.TOKEN
    assert form == {"grant_type": "authorization_code", "client_id": "oaiapp_1", "code": "code-1", "redirect_uri": query["redirect_uri"], "resource": A.API,
                    "code_verifier": form["code_verifier"]}   # the issued client, never dynamic_agent_client; no secret
    assert base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=") == query["code_challenge"]
    record = json.loads(vault[A.ACCOUNT])
    assert set(record) == {"client_id", "subject", "host_id", "id_token", "access_token", "refresh_token", "token_type", "scopes", "saved_at", "expires_at"}   # no email, no name
    assert record["client_id"] == "oaiapp_1" and record["subject"] == "user-1" and record["host_id"] == query["ext_agent_host_id"] and A.PLAN_SCOPE in record["scopes"]
    assert record["expires_at"] - time.time() > 3000
    assert json.loads(vault[A.HOST_ACCOUNT]) == {"host_id": record["host_id"], "client_id": "oaiapp_1", "subject": "user-1"}   # what survives signing out
    assert A.status() == "ready" and A.access_token() == "access-1"
    shown = capsys.readouterr()
    assert not any(secret in shown.out + shown.err + caplog.text for secret in SECRETS + ("someone@example.com",))


def test_the_host_id_is_made_once_as_an_opaque_uuid_and_a_keychain_that_cannot_be_read_never_makes_a_second_one(vault, monkeypatch):
    first = A.host_id()
    assert first.startswith("urn:uuid:") and len(first) == len("urn:uuid:") + 36 and A.host_id() == first
    assert json.loads(vault[A.HOST_ACCOUNT])["host_id"] == first
    vault.clear()

    def locked(name):
        raise A.keys.KeychainError("locked")
    monkeypatch.setattr(A.keys, "read_key", locked)
    with pytest.raises(A.keys.KeychainError):
        A.host_id()
    assert vault == {}


def test_an_answer_that_is_not_for_this_attempt_or_a_refusal_is_not_exchanged(vault, signing, monkeypatch):
    server = OpenAI(monkeypatch, tokens(signing()))
    with pytest.raises(UserError, match="didn't belong to this sign-in"):
        A.sign_in(open_browser=browser(lambda q: {"state": "someone-elses", "code": "c1", "client_id": "oaiapp_1"})[0])
    with pytest.raises(UserError, match="didn't allow Cornet to use your ChatGPT plan"):
        A.sign_in(open_browser=browser(lambda q: {"error": "access_denied"})[0])
    with pytest.raises(UserError, match="didn't finish"):
        A.sign_in(open_browser=browser(lambda q: {"error": "server_error"})[0])
    with pytest.raises(UserError, match="registering Cornet"):   # a new registration whose answer brings no issued client
        A.sign_in(open_browser=browser(lambda q: {"code": "c1"})[0])
    with pytest.raises(UserError, match="registering Cornet"):
        A.sign_in(open_browser=browser(lambda q: {"code": "c1", "client_id": "dynamic_agent_client"})[0])
    assert server.sent == [] and A.status() == "out" and A.ACCOUNT not in vault


def test_an_id_token_that_does_not_check_out_signs_nobody_in(vault, signing, monkeypatch):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad = {"another key": signing(key=other), "wrong audience": signing(client="oaiapp_other"), "expired": signing(exp=time.time() - 3600), "wrong issuer": signing(iss="https://evil.example"),
           "wrong nonce": signing(nonce="not-this-one"), "no nonce": signing(nonce=None), "no subject": signing(sub=None),
           "not RS256": lambda: jwt.encode({"iss": A.ISSUER, "aud": "oaiapp_1", "sub": "u", "exp": time.time() + 60, "iat": time.time(), "nonce": NONCE["value"]}, "x" * 32, algorithm="HS256", headers={"kid": "k1"})}
    for why, token in bad.items():
        with pytest.raises(UserError, match="couldn't check ChatGPT's answer"):
            OpenAI(monkeypatch, tokens(token))
            A.sign_in(open_browser=browser(lambda q: {"code": "c1", "client_id": "oaiapp_1"})[0])
        assert A.status() == "out", why
    assert A.ACCOUNT not in vault


def test_the_nonce_of_the_attempt_is_what_the_id_token_must_carry(signing):
    assert A.verify_id_token(signing(nonce="abc")(), "oaiapp_1", "abc")["sub"] == "user-1"
    with pytest.raises(jwt.PyJWTError):
        A.verify_id_token(signing(nonce="abc")(), "oaiapp_1", "abd")


def test_a_sign_in_without_the_plan_scope_is_signed_in_but_cannot_use_the_plan(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing, scope="openid profile email offline_access")
    assert A.status() == "no_plan" and json.loads(vault[A.ACCOUNT])["client_id"] == "oaiapp_1"   # the sign-in is kept
    with pytest.raises(PlanError) as refused:
        A.access_token()
    assert refused.value.code == "no_plan"
    server = OpenAI(monkeypatch, tokens(signing(), access="access-2"))   # the person chooses to switch it on: the same client, asked for consent again
    sent = browser(lambda q: {"code": "c2"})
    assert A.sign_in(open_browser=sent[0]) == "ready"
    assert sent[1]["query"]["client_id"] == "oaiapp_1" and sent[1]["query"]["prompt"] == "consent" and "agent_name_hint" not in sent[1]["query"]
    assert sent[1]["query"]["id_token_hint"] and server.sent[0][1]["client_id"] == "oaiapp_1"


def test_a_second_sign_in_to_the_same_account_reuses_its_client_and_another_account_does_not_replace_it(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    OpenAI(monkeypatch, tokens(signing(client="oaiapp_2"), access="access-2"))
    with pytest.raises(UserError, match="registering Cornet"):   # the answer names another client than the one asked for
        A.sign_in(open_browser=browser(lambda q: {"code": "c", "client_id": "oaiapp_2"})[0])
    OpenAI(monkeypatch, tokens(signing(sub="user-2"), access="access-2"))
    with pytest.raises(UserError, match="different ChatGPT account than the one Cornet is signed in to"):
        A.sign_in(open_browser=browser(lambda q: {"code": "c"})[0])
    assert A.access_token() == "access-1"   # untouched
    server = OpenAI(monkeypatch, tokens(signing(), access="access-2", refresh="refresh-2"))
    sent = browser(lambda q: {"code": "c"})
    A.sign_in(open_browser=sent[0])
    assert sent[1]["query"]["client_id"] == "oaiapp_1" and server.sent[0][1]["client_id"] == "oaiapp_1" and A.access_token() == "access-2"


def test_a_token_that_has_time_left_is_used_as_it_is_and_one_about_to_end_is_replaced_together_with_its_refresh_token(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    server = OpenAI(monkeypatch)
    assert A.access_token() == "access-1" and server.sent == []
    record = json.loads(vault[A.ACCOUNT])
    vault[A.ACCOUNT] = json.dumps({**record, "expires_at": time.time() + 30})
    monkeypatch.setattr(A, "_cache", A._UNREAD)
    server = OpenAI(monkeypatch, (200, {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600, "scope": PLAN}))
    assert A.access_token() == "access-2"
    (url, form), = server.sent
    assert url == A.TOKEN and form == {"grant_type": "refresh_token", "client_id": "oaiapp_1", "refresh_token": "refresh-1", "resource": A.API}   # no scope: the grant stays
    renewed = json.loads(vault[A.ACCOUNT])
    assert (renewed["access_token"], renewed["refresh_token"]) == ("access-2", "refresh-2") and renewed["expires_at"] - time.time() > 3000
    assert renewed["id_token"] == record["id_token"] and renewed["subject"] == "user-1"


def test_two_threads_that_need_a_new_token_make_one_refresh(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    A._cache["expires_at"] = time.time() + 10
    server = OpenAI(monkeypatch, (200, {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600}))
    gate = threading.Barrier(4)
    got = []

    def ask():
        gate.wait()
        got.append(A.access_token())
    threads = [threading.Thread(target=ask) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert got == ["access-2"] * 4 and len(server.sent) == 1


def test_a_refresh_token_that_is_gone_asks_for_a_new_sign_in_and_a_hiccup_keeps_the_sign_in(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    expiring = lambda: A._cache.update(expires_at=time.time() + 30)   # noqa: E731   # about to end (refresh is tried) but not yet over
    for code in ("invalid_grant", "refresh_token_reused", "refresh_token_expired", "refresh_token_invalidated", "invalid_refresh_token", "token_expired"):
        signed_in(vault, monkeypatch, signing)
        expiring()
        OpenAI(monkeypatch, (400, {"error": code}))
        with pytest.raises(PlanError) as refused:
            A.access_token()
        assert refused.value.code == "sign_in_needed" and A.status() == "out" and A.ACCOUNT not in vault
        assert json.loads(vault[A.HOST_ACCOUNT])["client_id"] == "oaiapp_1"   # signing in again reuses it
    signed_in(vault, monkeypatch, signing)
    for trouble in ((503, {}), (500, {"error": "server_error"}), OSError("offline")):   # the token still has half a minute: used
        expiring()
        OpenAI(monkeypatch, trouble)
        assert A.access_token() == "access-1" and A.status() == "ready"
    A._cache["expires_at"] = time.time() - 5   # not any more
    OpenAI(monkeypatch, OSError("offline"))
    with pytest.raises(PlanError) as refused:
        A.access_token()
    assert refused.value.code == "unreachable" and A.status() == "ready"   # nothing was erased because the network was down
    OpenAI(monkeypatch, (401, {"error": "invalid_client"}))
    with pytest.raises(PlanError):
        A.access_token()
    assert json.loads(vault[A.HOST_ACCOUNT]).get("client_id") is None and "host_id" in json.loads(vault[A.HOST_ACCOUNT])


def test_a_refresh_whose_write_to_the_keychain_failed_still_works_until_cornet_quits(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    A._cache["expires_at"] = time.time() + 10
    OpenAI(monkeypatch, (200, {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600}))
    monkeypatch.setattr(A.keys, "set_key", lambda name, value: (_ for _ in ()).throw(RuntimeError("keychain busy")))
    assert A.access_token() == "access-2" and A.access_token() == "access-2"


def test_signing_out_revokes_the_refresh_token_deletes_the_tokens_and_keeps_the_host_and_client(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    server = OpenAI(monkeypatch, (200, {}))
    assert A.sign_out() is True
    assert server.sent == [(A.REVOKE, {"token": "refresh-1", "token_type_hint": "refresh_token", "client_id": "oaiapp_1"})]
    assert A.ACCOUNT not in vault and A.status() == "out"
    assert json.loads(vault[A.HOST_ACCOUNT]) == {"host_id": json.loads(vault[A.HOST_ACCOUNT])["host_id"], "client_id": "oaiapp_1", "subject": "user-1"}
    signed_in(vault, monkeypatch, signing)
    server = OpenAI(monkeypatch, OSError("offline"), (503, {}))   # not confirmed: the tokens go anyway, and the person is told
    assert A.sign_out() is False and len(server.sent) == 2 and A.status() == "out"


def test_the_models_are_the_ones_the_plan_lists_for_people_in_openais_order(vault, signing, monkeypatch):
    signed_in(vault, monkeypatch, signing)
    asked = []

    def urlopen(request, timeout):
        asked.append((request.full_url, request.get_header("Authorization"), timeout))
        return io.BytesIO(json.dumps({"models": [{"slug": "gpt-b", "display_name": "GPT B", "visibility": "list"}, {"slug": "hidden", "visibility": "hide"},
                                                 {"slug": "gpt-a", "visibility": "list"}, {"display_name": "no slug", "visibility": "list"}, "junk"]}).encode())
    monkeypatch.setattr(A, "urlopen", urlopen)
    assert A.models() == [("gpt-b", "GPT B"), ("gpt-a", "gpt-a")]
    assert asked == [("https://api.openai.com/v1/models", "Bearer access-1", 10)]
    for status, code, said in ((401, "", "sign_in_needed"), (403, "", "forbidden"), (503, "", "unreachable"), (429, "subscription_sharing_usage_limit_exceeded", "subscription_sharing_usage_limit_exceeded")):
        def refuse(request, timeout, status=status, code=code):
            raise HTTPError("u", status, "x", {}, io.BytesIO(json.dumps({"error": {"code": code}} if code else {"detail": "x"}).encode()))
        monkeypatch.setattr(A, "urlopen", refuse)
        with pytest.raises(PlanError) as refused:
            A.models()
        assert refused.value.code == said
    monkeypatch.setattr(A, "urlopen", lambda request, timeout: (_ for _ in ()).throw(OSError("offline")))
    with pytest.raises(PlanError, match="unreachable"):
        A.models()


def test_without_a_sign_in_nothing_is_sent_and_every_failure_has_a_sentence_for_the_person(vault):
    with pytest.raises(PlanError) as refused:
        A.access_token()
    assert refused.value.code == "sign_in_needed" and A.status() == "out"
    assert set(A.STATUS_LINES) == {"out", "ready", "no_plan"} and "can't be used by apps" in A.STATUS_LINES["no_plan"]
    assert all(PLAN_SENTENCES[code] for code in ("sign_in_needed", "no_plan", "unreachable", "interrupted"))
    assert "Settings > Model" in PLAN_SENTENCES["sign_in_needed"] and "Settings > Usage" in PLAN_SENTENCES["subscription_sharing_usage_limit_exceeded"]


def test_a_waiting_sign_in_can_be_cancelled_and_ends_by_itself(vault, monkeypatch):
    OpenAI(monkeypatch)
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(UserError, match="cancelled"):
        A.sign_in(cancel, open_browser=lambda url: None)
    with pytest.raises(UserError, match="nothing came back"):
        A.sign_in(wait=0.3, open_browser=lambda url: None)
