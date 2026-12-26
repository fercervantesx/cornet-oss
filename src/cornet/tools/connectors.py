"""Connectors: MCP servers whose tools Cornet may use. A person adds one in Settings > Connectors; this module keeps the list,
connects, and decides which connectors a request needs, so a server's many tools are loaded only when they are relevant (the prompt stays small).

The list is a plain JSON file in Application Support (secrets are not in it: a connector's access token is in the Keychain). Remote servers are
reached over HTTPS (or localhost) with an optional bearer token; a server that runs a program on this Mac is allowed only in developer builds.
Whatever a connector returns is untrusted text, and a tool that can change something asks first (agent/gate.py)."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cornet import keys

FILE = Path.home() / "Library/Application Support/Cornet/connectors.json"
TIMEOUT = 20   # seconds to connect and list a server's tools

@dataclass
class Connector:
    id: str
    name: str
    url: str = ""                       # https:// (or http://localhost) address of a remote server
    command: str = ""                   # developer builds only: a program to run, with args, instead of a url
    args: list[str] = field(default_factory=list)
    apps: list[str] = field(default_factory=list)       # apps it belongs to: its tools load while one of these is in front
    keywords: list[str] = field(default_factory=list)   # words in a request that bring it in
    enabled: bool = True
    note: str = ""

    @property
    def secret_account(self) -> str:
        return f"connector-{self.id}"

    def forget(self) -> None:
        """Delete everything kept in the Keychain for this connector (its token and its browser sign-in)."""
        keys.delete_key(self.secret_account)
        keys.delete_key(f"{self.secret_account}-oauth")

    def token(self) -> str | None:
        return keys.get_key(self.secret_account)


def slug(name: str, taken: set[str] = frozenset()) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "connector"
    found, n = base, 2
    while found in taken:
        found, n = f"{base}_{n}", n + 1
    return found


def load(path: Path | None = None) -> list[Connector]:
    try:
        raw = json.loads((path or FILE).read_text())
    except (OSError, ValueError):
        return []
    out = []
    for item in raw if isinstance(raw, list) else []:
        try:
            out.append(Connector(**{k: v for k, v in item.items() if k in Connector.__dataclass_fields__}))
        except TypeError:
            continue
    return out


def save(connectors: list[Connector], path: Path | None = None) -> None:
    target = path or FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps([asdict(c) for c in connectors], indent=1, ensure_ascii=False))


def check_address(url: str, dev: bool = False) -> str | None:
    """Why this address cannot be a connector, or None. HTTPS only, except a server on this Mac."""
    if re.match(r"^https://[^/\s]+", url):
        return None
    if re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?(/|$)", url):
        return None
    return "Use an https:// address (or http://localhost for a server on this Mac)."


def relevant(connectors: list[Connector], request: str, front_app: str | None) -> list[Connector]:
    """The enabled connectors this request needs: the app in front is one of theirs, or the request names the connector or one of its keywords."""
    text, app = request.lower(), (front_app or "").lower()
    found = []
    for c in connectors:
        if not c.enabled:
            continue
        names = [c.name.lower(), *[k.lower() for k in c.keywords]]
        if (app and app in [a.lower() for a in c.apps]) or any(n and re.search(rf"\b{re.escape(n)}\b", text) for n in names):
            found.append(c)
    return found


def effect(tool) -> str:
    """"read", "write" or "destructive" from the server's own hints. A hint is only a hint: a tool that does not say it only reads is treated as a change."""
    notes = getattr(getattr(tool, "mcp_tool", None), "annotations", None)
    if notes is not None and getattr(notes, "read_only_hint", None) is True:
        return "read"
    if notes is not None and getattr(notes, "destructive_hint", None) is True:
        return "destructive"
    return "write"


def listing(connectors: list[Connector]) -> str:
    """One line per enabled connector for the model: what it can load (its tools are not in the prompt until then)."""
    lines = [f"- {c.name}" + (f": {c.note}" if c.note else "") for c in connectors if c.enabled]
    return ("\nConnectors you can bring in with use_connector (their tools are not loaded until you do):\n" + "\n".join(lines)) if lines else ""


def reason(problem: BaseException) -> str:
    """What went wrong, in words: the connection library wraps the real error ("the client initialization failed", "unhandled errors in a TaskGroup"),
    so the innermost message is used."""
    inner = getattr(problem, "exceptions", None)
    if inner:
        return "; ".join(dict.fromkeys(reason(i) for i in inner))
    below = problem.__cause__ or problem.__context__
    if below is not None:
        return reason(below)
    return str(problem) or type(problem).__name__


class Hub:
    """The open connections. A connection is made the first time a connector is needed and kept for the session."""

    def __init__(self) -> None:
        self.clients: dict[str, object] = {}
        self.tools: dict[str, list] = {}
        self.closers: dict[str, object] = {}   # what to close when a connection attempt is over (the sign-in page's local server)
        self.lock = threading.Lock()

    def make_client(self, c: Connector, interactive: bool = False):
        """interactive: the person is in Settings and may be sent to the browser to sign in; during a request an expired sign-in only says so."""
        from strands.tools.mcp import MCPClient
        if c.url:
            error = check_address(c.url)
            if error:
                raise ValueError(error)
            token = c.token()
            if token:
                return MCPClient(url=c.url, headers={"Authorization": f"Bearer {token}"}, startup_timeout=TIMEOUT, prefix=c.id)
            from cornet.tools import connectors_oauth   # no token: a server that asks to sign in gets the browser sign-in; one that does not never notices
            auth, self.closers[c.id] = connectors_oauth.provider(c.url, c.name, f"{c.secret_account}-oauth", interactive)
            return MCPClient(url=c.url, auth_provider=auth, startup_timeout=connectors_oauth.SIGN_IN_WAIT + 10 if interactive else TIMEOUT, prefix=c.id)
        if c.command:
            from cornet import launch
            if not launch.DEV_PROVIDERS:
                raise ValueError("Running a program as a connector is only available in developer builds.")
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client
            return MCPClient(lambda: stdio_client(StdioServerParameters(command=c.command, args=list(c.args))), startup_timeout=TIMEOUT, prefix=c.id)
        raise ValueError("This connector has no address.")

    @staticmethod
    def signed_in(c: Connector) -> bool:
        """Whether Cornet holds a sign-in for this connector: an access token the person gave, or the browser sign-in kept in the Keychain."""
        from cornet.tools import connectors_oauth
        return bool(c.token()) or connectors_oauth.KeychainStorage(f"{c.secret_account}-oauth").signed_in()

    @staticmethod
    def ensure_signed_in(client, c: Connector, tools: list) -> None:
        """Some servers (Google's) list their tools to anyone and ask for a sign-in only at the first real call, which a request is not allowed to make in the
        browser. So the first call is made here, where the browser may open: a read-only tool with nothing to fill in, its answer ignored. Only the sign-in matters."""
        from datetime import timedelta
        from cornet.tools import connectors_oauth
        if c.token() or not c.url or connectors_oauth.KeychainStorage(f"{c.secret_account}-oauth").signed_in():
            return
        reads = [t for t in tools if effect(t) == "read"]
        schema = lambda t: getattr(t.mcp_tool, "input_schema", None) or getattr(t.mcp_tool, "inputSchema", None) or {}   # snake case in the current library, camel case in older ones
        probe = next((t for t in reads if not schema(t).get("required")), reads[0] if reads else None)
        if probe is None:
            return
        try:
            answer = client.call_tool_sync("sign-in-check", probe.mcp_tool.name, {}, read_timeout_seconds=timedelta(seconds=connectors_oauth.SIGN_IN_WAIT + 15)) or {}
        except Exception as problem:
            answer = {"status": "error", "content": [{"text": str(problem)}]}
        said = " ".join(part.get("text", "") for part in answer.get("content", []) if isinstance(part, dict)).lower()
        dropped = any(w in said for w in ("closed", "not running", "401", "unauthor", "sign in", "sign-in"))
        if answer.get("status") == "error" and dropped and not connectors_oauth.KeychainStorage(f"{c.secret_account}-oauth").signed_in():
            raise RuntimeError(f"{c.name} did not finish signing in (the browser page was closed, or it took too long)")   # a server that needs no sign-in just answers

    def connect(self, c: Connector, interactive: bool = False) -> list:
        """The connector's tools (connecting first if needed). Raises with a sentence for the person when it cannot."""
        with self.lock:
            if c.id in self.tools:
                return self.tools[c.id]
            client = self.make_client(c, interactive)
            try:
                try:
                    client.start()
                    tools = list(client.list_tools_sync())
                    if interactive:
                        self.ensure_signed_in(client, c, tools)
                finally:
                    close = self.closers.pop(c.id, None)
                    if close:
                        close()   # the sign-in page's local server is only needed while connecting
            except Exception as problem:
                try:
                    client.stop(None, None, None)
                except Exception:
                    pass
                try:
                    from cornet.error_log import log_exception   # the whole traceback goes to errors.log (Settings > Troubleshooting)
                    log_exception(f"connector {c.name}")
                except Exception:
                    pass
                raise RuntimeError(f"Could not connect to {c.name}: {reason(problem)[:300]}") from problem
            self.clients[c.id], self.tools[c.id] = client, tools
            return tools

    def drop(self, connector_id: str) -> None:
        with self.lock:
            client = self.clients.pop(connector_id, None)
            self.tools.pop(connector_id, None)
        if client is not None:
            try:
                client.stop(None, None, None)
            except Exception:
                pass

    def stop(self) -> None:
        for connector_id in list(self.clients):
            self.drop(connector_id)


INTRO = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"Cornet","version":"1"}}}'


def probe(url: str) -> str | None:
    """Why this address is not an MCP server, or None when it answers like one: it either replies to an initialize request or asks to sign in
    (401 with a Bearer challenge). Checked before anything is offered to the person, so a page or a wrong address from a web search never reaches the card."""
    import urllib.error
    import urllib.request
    problem = check_address(url)
    if problem:
        return problem
    request = urllib.request.Request(url, data=INTRO.encode(), method="POST", headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            body = answer.read(4000).decode("utf-8", "ignore")
            return None if '"jsonrpc"' in body else "That address does not answer like an MCP server."
    except urllib.error.HTTPError as http:
        if http.code in (401, 403) and "bearer" in (http.headers.get("WWW-Authenticate") or "").lower():
            return None
        return f"That address does not answer like an MCP server (it said {http.code})."
    except OSError as problem:
        return f"Could not reach that address: {problem}"


def discover(site: str) -> str | None:
    """The MCP address of a service from its website's domain (canva.com, notion.so): the usual places are tried and the first that answers like an MCP
    server wins. None when no usual address answers. A full https:// address is returned as it is when it passes."""
    site = re.sub(r"^https?://", "", site.strip().lower()).split("/")[0].removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", site):
        return None
    for url in (f"https://mcp.{site}/mcp", f"https://{site}/mcp", f"https://mcp.{site}/sse", f"https://api.{site}/mcp", f"https://mcp.{site}"):
        if probe(url) is None:
            return url
    return None
