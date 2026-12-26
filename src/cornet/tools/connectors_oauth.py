"""Signing in to a connector in the browser (OAuth), the way MCP servers such as Figma's ask for it. Cornet registers itself with the server by itself,
opens the sign-in page, receives the answer on a page of its own at 127.0.0.1, and keeps the tokens in the Keychain (never in the connectors list).

Only Settings > Connectors may open the browser. During a request an expired sign-in just says so (a page opening in the middle of a task would be a surprise)."""

from __future__ import annotations

import asyncio
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from cornet import keys

PORT = 53682           # fixed, so the address Cornet registered with the server stays valid
SIGN_IN_WAIT = 180     # seconds the person has to finish signing in
PAGE = b"<html><body style='font:16px -apple-system;margin:4em'><h3>Cornet is connected.</h3>You can close this tab and go back to Cornet.</body></html>"


class NeedsSignIn(RuntimeError):
    pass


class KeychainStorage:
    """The tokens and the registration Cornet got from the server, as one Keychain item per connector."""

    def __init__(self, account: str) -> None:
        self.account = account

    def read(self) -> dict:
        try:
            return json.loads(keys.get_key(self.account) or "{}")
        except ValueError:
            return {}

    def write(self, **part) -> None:
        keys.set_key(self.account, json.dumps({**self.read(), **part}))

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        data = self.read().get("tokens")
        return OAuthToken.model_validate(data) if data else None

    async def set_tokens(self, tokens) -> None:
        self.write(tokens=tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        data = self.read().get("client")
        return OAuthClientInformationFull.model_validate(data) if data else None

    async def set_client_info(self, client_info) -> None:
        self.write(client=client_info.model_dump(mode="json", exclude_none=True))

    def signed_in(self) -> bool:
        return bool(self.read().get("tokens"))


class Callback:
    """A one-visit web server on 127.0.0.1 that catches the browser's return from the sign-in page."""

    def __init__(self, port: int = PORT, path: str = "/callback") -> None:   # a port of 0 is any free one (read it back from .port)
        self.result: dict = {}
        self.done = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                if urlparse(self.path).path == path and ("code" in query or "error" in query):
                    outer.result = query
                    outer.done.set()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(PAGE)

            def log_message(self, *args):
                pass
        self.server = HTTPServer(("127.0.0.1", port), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True, name="oauth-callback").start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def provider(url: str, name: str, account: str, interactive: bool):
    """An httpx auth for MCPClient: it does nothing until the server answers 401, then refreshes the stored sign-in or (interactive only) opens the browser.
    Returns (auth, close) where close() must be called when the connection attempt is over."""
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata
    callback = Callback() if interactive else None

    async def redirect(address: str) -> None:
        if callback is None:
            raise NeedsSignIn(f"{name} needs you to sign in again: open Settings > Connectors and add it again.")
        webbrowser.open(address)

    async def wait() -> AuthorizationCodeResult:
        if callback is None:
            raise NeedsSignIn(f"{name} needs you to sign in again.")
        if not await asyncio.get_running_loop().run_in_executor(None, callback.done.wait, SIGN_IN_WAIT):
            raise NeedsSignIn(f"Signing in to {name} took too long.")
        if "error" in callback.result:
            raise NeedsSignIn(f"{name} refused the sign-in: {callback.result.get('error_description') or callback.result['error']}")
        return AuthorizationCodeResult(code=callback.result["code"], state=callback.result.get("state"))

    metadata = OAuthClientMetadata(client_name="Cornet", redirect_uris=[f"http://127.0.0.1:{PORT}/callback"], grant_types=["authorization_code", "refresh_token"],
                                   response_types=["code"], token_endpoint_auth_method="none")
    auth = OAuthClientProvider(server_url=url, client_metadata=metadata, storage=KeychainStorage(account), redirect_handler=redirect, callback_handler=wait)
    return auth, (callback.close if callback else (lambda: None))


def preregister(account: str, client_id: str, client_secret: str = "") -> None:
    """Developer builds: use an app made by hand on the service's side, for servers that do not let Cornet register itself."""
    KeychainStorage(account).write(client={"client_id": client_id, **({"client_secret": client_secret} if client_secret else {}),
                                           "redirect_uris": [f"http://127.0.0.1:{PORT}/callback"], "client_name": "Cornet",
                                           "token_endpoint_auth_method": "client_secret_post" if client_secret else "none",
                                           "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]})
