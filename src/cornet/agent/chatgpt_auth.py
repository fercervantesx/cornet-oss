"""Using the person's ChatGPT plan: OpenAI's "Sign in with ChatGPT" for open-source apps (developers.openai.com/siwc/token-sharing-open-source).

The person signs in in the browser (no key; Cornet never sees the password); Cornet registers itself with OpenAI the first time (dynamic client, no secret),
gets an access token for the Responses API, refreshes it, and lists the models the plan has. The tokens live in the Keychain as one item (never in settings,
never logged, never in an error text). It is an OpenAI preview: when it changes, the failure is one plain sentence (errors.PLAN_SENTENCES)."""

from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
import webbrowser
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from cornet import keys
from cornet.errors import PLAN_SENTENCES, PlanError, UserError
from cornet.tools.connectors_oauth import Callback

ISSUER = "https://auth.openai.com"
AUTHORIZE, TOKEN, REVOKE, JWKS = (f"{ISSUER}{path}" for path in ("/api/accounts/authorize", "/api/accounts/oauth/token", "/api/accounts/oauth/revoke", "/.well-known/jwks.json"))   # as the OpenID configuration lists them
API = "https://api.openai.com/v1"   # the resource asked for, the Responses API and the model list
PLAN_SCOPE = "chatgpt.tokens.use.direct"   # the permission to use the plan: a valid ID token alone does not mean it
SCOPE = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
DYNAMIC = "dynamic_agent_client"   # the first sign-in registers Cornet; the callback brings the client id OpenAI issues
USAGE_PAGE = "https://chatgpt.com/settings/usage"
SIGN_IN = "Sign in with ChatGPT"   # the button's words (OpenAI's UI guidelines)
PORT, PATH = 1455, "/auth/callback"   # 127.0.0.1, never localhost; another free port when 1455 is taken (only the port may vary)
SIGN_IN_WAIT = 300   # seconds the person has in the browser
REFRESH_BEFORE = 120   # seconds before expiry that the access token is replaced
ACCOUNT, HOST_ACCOUNT = "chatgpt", "chatgpt-host"   # Keychain items: the tokens, and what stays after signing out (the host id and the registration)
DEAD = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}
STATUS_LINES = {"out": "Not signed in", "ready": "Signed in. Using your ChatGPT plan.", "no_plan": "Signed in, but your plan can't be used by apps."}

_lock = threading.Lock()   # the cached record
_refresh_lock = threading.Lock()   # one refresh at a time: the refresh token rotates
_UNREAD = object()
_cache = _UNREAD


def _json(body: bytes) -> dict:
    try:
        found = json.loads(body)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _code(body: dict) -> str:
    error = body.get("error")
    return str(error.get("code") if isinstance(error, dict) else error or body.get("code") or "")


def _post(url: str, form: dict) -> tuple[int, dict]:
    """(HTTP status, JSON answer). A network failure is an OSError."""
    request = Request(url, urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=15) as reply:
            return reply.status, _json(reply.read())
    except HTTPError as problem:
        return problem.code, _json(problem.read())


# --- what is kept ------------------------------------------------------------------------------------------------------------------------------------------

def _record() -> dict | None:
    global _cache
    with _lock:
        if _cache is _UNREAD:
            try:
                found = json.loads(keys.get_key(ACCOUNT) or "null")
            except ValueError:
                found = None
            _cache = found if isinstance(found, dict) and found.get("access_token") else None   # reading the Keychain takes a moment: once
        return _cache


def _save(record: dict, strict: bool = False) -> None:
    global _cache
    try:
        keys.set_key(ACCOUNT, json.dumps(record))
    except Exception:
        if strict:
            raise UserError("I couldn't keep your sign-in in your Mac's Keychain. Try again.") from None   # a refresh whose write failed still works until Cornet quits: the old refresh token is already spent
    with _lock:
        _cache = record


def _registration() -> dict:
    """What stays after signing out: this Mac's host id, and the client OpenAI issued (so signing in again is not a new connection in ChatGPT)."""
    try:
        found = json.loads(keys.read_key(HOST_ACCOUNT) or "{}")
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def _remember(**part) -> None:
    try:
        keys.set_key(HOST_ACCOUNT, json.dumps({**_registration(), **part}))
    except Exception:
        pass   # not kept: the next sign-in registers Cornet again (one more connection listed in ChatGPT), nothing else


def _forget(registration: bool = False) -> None:
    """The tokens go; so does the link to the client OpenAI issued when asked (a different account, or OpenAI says the client is invalid). The host id stays."""
    global _cache
    with _lock:
        _cache = None
        keys.delete_key(ACCOUNT)
    if registration:
        keys.set_key(HOST_ACCOUNT, json.dumps({"host_id": host_id()}))


def host_id() -> str:
    """A stable, opaque id of this installation (RFC 9562 UUID as a urn), made once and kept; never an email or a user id."""
    found = _registration().get("host_id")
    if not found:
        found = f"urn:uuid:{uuid.uuid4()}"
        _remember(host_id=found)
    return found


def status() -> str:
    """"out" (not signed in), "ready" (signed in, the plan can be used) or "no_plan" (signed in, but the plan was not shared: a free account, or it was declined)."""
    record = _record()
    return "out" if record is None else "ready" if PLAN_SCOPE in record.get("scopes", []) else "no_plan"


# --- signing in --------------------------------------------------------------------------------------------------------------------------------------------

def pkce() -> tuple[str, str]:
    """(verifier, S256 challenge) of one attempt."""
    verifier = secrets.token_urlsafe(64)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def authorize_url(client_id: str, host: str, redirect: str, state: str, nonce: str, challenge: str, id_token: str = "", reconsent: bool = False) -> str:
    query = {"client_id": client_id, "response_type": "code", "redirect_uri": redirect, "scope": SCOPE, "resource": API, "state": state, "nonce": nonce,
             "code_challenge_method": "S256", "code_challenge": challenge, "ext_agent_host_id": host}
    if client_id == DYNAMIC:
        query["agent_name_hint"] = "Cornet"   # only the first sign-in: the name the person sees and can edit
    else:
        if id_token:
            query["id_token_hint"] = id_token   # skips the account chooser; only ever sent to OpenAI's authorize page
        if reconsent:
            query["prompt"] = "consent"   # the person chose to switch the plan on after an earlier "no"
    return f"{AUTHORIZE}?{urlencode(query, quote_via=quote)}"


@functools.cache
def _jwks():
    import jwt
    return jwt.PyJWKClient(JWKS, timeout=5)   # keys of OpenAI's own address only; it caches them


def verify_id_token(id_token: str, client_id: str, nonce: str) -> dict:
    """The ID token's claims once its signature (OpenAI's keys), issuer, audience (the issued client id), expiry and nonce check out; jwt.PyJWTError otherwise."""
    import jwt
    header = jwt.get_unverified_header(id_token)
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise jwt.InvalidTokenError("unexpected signing header")
    claims = jwt.decode(id_token, _jwks().get_signing_key_from_jwt(id_token).key, algorithms=["RS256"], issuer=ISSUER, audience=client_id, leeway=5,
                        options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]})
    if not isinstance(claims["nonce"], str) or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode()) or not isinstance(claims["sub"], str) or not claims["sub"]:
        raise jwt.InvalidTokenError("nonce or subject")
    return claims


def _listener() -> Callback:
    try:
        return Callback(PORT, PATH)
    except OSError:   # taken (another app, or a Codex sign-in): any free port, same address and path
        return Callback(0, PATH)


def _wait(callback: Callback, cancel: threading.Event | None, seconds: float) -> dict:
    end = time.monotonic() + seconds
    while not callback.done.wait(0.25):
        if cancel is not None and cancel.is_set():
            raise UserError("Sign-in cancelled.")
        if time.monotonic() > end:
            raise UserError("I waited for you in the browser, but nothing came back. Press Sign in with ChatGPT to try again.")
    return callback.result


def sign_in(cancel: threading.Event | None = None, wait: float = SIGN_IN_WAIT, open_browser=webbrowser.open) -> str:
    """Opens the browser and waits for the person (call it off the main thread). Returns status(); a UserError says in a sentence why it did not work."""
    host = host_id()
    saved = _record()
    registered = _registration()
    client_id = (saved or registered).get("client_id") or DYNAMIC   # signing in again to the same account reuses its client
    verifier, challenge = pkce()
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    callback = _listener()   # listening before the browser opens
    try:
        redirect = f"http://127.0.0.1:{callback.port}{PATH}"
        open_browser(authorize_url(client_id, host, redirect, state, nonce, challenge, (saved or {}).get("id_token", ""), bool(saved) and PLAN_SCOPE not in saved.get("scopes", [])))
        answer = _wait(callback, cancel, wait)
    finally:
        callback.close()
    if not hmac.compare_digest(answer.get("state", "").encode(), state.encode()):
        raise UserError("That answer didn't belong to this sign-in, so I ignored it. Press Sign in with ChatGPT to try again.")
    if answer.get("error"):
        raise UserError("You didn't allow Cornet to use your ChatGPT plan. Press Sign in with ChatGPT to try again and choose Allow." if answer["error"] == "access_denied"
                        else "ChatGPT didn't finish the sign-in. Press Sign in with ChatGPT to try again.")
    issued = answer.get("client_id") or (client_id if client_id != DYNAMIC else "")
    if not issued or issued == DYNAMIC or (client_id != DYNAMIC and issued != client_id):
        raise UserError("ChatGPT didn't finish registering Cornet. Press Sign in with ChatGPT to try again.")
    try:
        code, reply = _post(TOKEN, {"grant_type": "authorization_code", "client_id": issued, "code": answer.get("code", ""), "code_verifier": verifier,
                                    "redirect_uri": redirect, "resource": API})
    except OSError:
        raise UserError(PLAN_SENTENCES["unreachable"]) from None
    if code != 200 or not reply.get("access_token") or not reply.get("id_token"):
        why = f"HTTP {code}" + (f", {_code(reply)}" if _code(reply) else "") + ("" if code != 200 else ", no " + " or ".join(k for k in ("access_token", "id_token") if not reply.get(k)))
        raise UserError(f"ChatGPT didn't accept that sign-in ({why}). Press Sign in with ChatGPT to try again.")   # status and OpenAI's error code only: never a token
    try:
        claims = verify_id_token(reply["id_token"], issued, nonce)
    except Exception:   # a bad signature, issuer, audience, expiry or nonce, or OpenAI's keys not reachable: nothing of it is used
        raise UserError("I couldn't check ChatGPT's answer, so I didn't use it. Press Sign in with ChatGPT to try again.") from None
    known = saved or registered
    if known.get("subject") and known.get("client_id") == issued and known["subject"] != claims["sub"]:   # another ChatGPT account than the one this client belongs to
        if saved:
            raise UserError("That is a different ChatGPT account than the one Cornet is signed in to. Sign out first, then sign in again.")
        _forget(registration=True)   # signed out earlier: the next sign-in registers anew
        raise UserError("That is a different ChatGPT account than before. Press Sign in with ChatGPT again to use it.")
    scopes = sorted(set((reply.get("scope") or answer.get("scope") or "").split()))
    _save({"client_id": issued, "subject": claims["sub"], "host_id": host, "id_token": reply["id_token"], "access_token": reply["access_token"],
           "refresh_token": reply.get("refresh_token", ""), "token_type": "Bearer", "scopes": scopes, "saved_at": time.time(),
           "expires_at": time.time() + float(reply.get("expires_in") or 3600)}, strict=True)
    _remember(client_id=issued, subject=claims["sub"])
    return status()


def sign_out() -> bool:
    """Ends the session at OpenAI (revoking the refresh token) and deletes the tokens here. False when OpenAI could not be reached: the connection then stays until it is
    disconnected in ChatGPT (Settings > Security and login > Login connections), which is where it stays listed in any case."""
    with _refresh_lock:
        record = _record()
        revoked = True
        if record and record.get("refresh_token"):
            revoked = False
            for pause in (0, 1):   # one more try after a moment
                time.sleep(pause)
                try:
                    revoked = _post(REVOKE, {"token": record["refresh_token"], "token_type_hint": "refresh_token", "client_id": record["client_id"]})[0] == 200
                except OSError:
                    continue
                break
        _forget()
    return revoked


# --- using it ----------------------------------------------------------------------------------------------------------------------------------------------

def _refresh(record: dict) -> dict:
    try:
        code, reply = _post(TOKEN, {"grant_type": "refresh_token", "client_id": record["client_id"], "refresh_token": record.get("refresh_token", ""), "resource": API})
    except OSError:
        code, reply = 0, {}
    if code == 200 and reply.get("access_token"):
        renewed = {**record, "access_token": reply["access_token"], "refresh_token": reply.get("refresh_token", record.get("refresh_token", "")),   # replaced together
                   "expires_at": time.time() + float(reply.get("expires_in") or 3600)}
        if reply.get("scope"):
            renewed["scopes"] = sorted(set(reply["scope"].split()))
        if reply.get("id_token"):
            renewed["id_token"] = reply["id_token"]
        _save(renewed)
        return renewed
    if code in (400, 401) and (_code(reply) in DEAD or not record.get("refresh_token")) or _code(reply) == "invalid_client":
        _forget(registration=_code(reply) == "invalid_client")
        raise PlanError("sign_in_needed")
    if record["expires_at"] - time.time() > 10:   # not reachable now, but the token still works for a moment: credentials are kept either way
        return record
    raise PlanError("unreachable")


def access_token() -> str:
    """The token to send as the bearer, renewed when it is about to end (call it off the main thread). PlanError when the person must sign in or the plan is not shared."""
    record = _record()
    if record is None:
        raise PlanError("sign_in_needed")
    if PLAN_SCOPE not in record.get("scopes", []):
        raise PlanError("no_plan")
    if record["expires_at"] - time.time() < REFRESH_BEFORE:
        with _refresh_lock:
            record = _record()   # another thread may have renewed it while this one waited
            if record is None:
                raise PlanError("sign_in_needed")
            if record["expires_at"] - time.time() < REFRESH_BEFORE:
                record = _refresh(record)
    return record["access_token"]


def models() -> list[tuple[str, str]]:
    """(slug, name) of the models the plan offers, in OpenAI's order: only the ones it lists for people (visibility "list"). The docs name no field for taking pictures, so none is checked."""
    request = Request(f"{API}/models", headers={"Authorization": f"Bearer {access_token()}", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=10) as reply:
            found = _json(reply.read()).get("models", [])
    except HTTPError as problem:
        code = _code(_json(problem.read()))
        raise PlanError(code if code in PLAN_SENTENCES else {401: "sign_in_needed", 403: "forbidden"}.get(problem.code, "unreachable")) from None
    except OSError:
        raise PlanError("unreachable") from None
    return [(entry["slug"], entry.get("display_name") or entry["slug"]) for entry in found if isinstance(entry, dict) and entry.get("visibility") == "list" and entry.get("slug")]
