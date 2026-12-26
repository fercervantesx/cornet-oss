import json
import socket
import threading
import time

import pytest
import uvicorn

from cornet.tools import connectors as C


@pytest.fixture
def fake_server():
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations
    mcp = MCPServer("fake-design")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def get_frame(name: str) -> str:
        """Read a frame by name."""
        return f"frame {name}: 3 layers"

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
    def delete_frame(name: str) -> str:
        """Delete a frame."""
        return f"deleted {name}"

    @mcp.tool()
    def rename_frame(name: str, new: str) -> str:
        """Rename a frame."""
        return f"renamed {name} to {new}"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(), port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True


def test_the_list_round_trips_and_ids_are_unique(tmp_path):
    path = tmp_path / "c.json"
    assert C.load(path) == []
    a = C.Connector(C.slug("My Figma!"), "My Figma!", url="https://x.example/mcp", apps=["Figma"])
    b = C.Connector(C.slug("My Figma!", {a.id}), "Again", url="https://y.example/mcp")
    C.save([a, b], path)
    assert [c.id for c in C.load(path)] == ["my_figma", "my_figma_2"] and C.load(path)[0].apps == ["Figma"]


def test_only_https_or_a_server_on_this_mac_is_accepted():
    assert C.check_address("https://mcp.example.com/mcp") is None and C.check_address("http://localhost:3845/mcp") is None
    assert C.check_address("http://127.0.0.1:3845/mcp") is None
    assert C.check_address("http://evil.example/mcp") and C.check_address("file:///etc/passwd") and C.check_address("javascript:alert(1)")


def test_a_connector_is_relevant_when_its_app_is_in_front_or_the_request_names_it():
    figma = C.Connector("figma", "Figma", url="https://f.example/mcp", apps=["Figma"])
    notion = C.Connector("notion", "Notion", url="https://n.example/mcp", keywords=["wiki"])
    off = C.Connector("slack", "Slack", url="https://s.example/mcp", enabled=False)
    both = [figma, notion, off]
    assert C.relevant(both, "make this bigger", "Figma") == [figma]
    assert C.relevant(both, "add it to the wiki", "Safari") == [notion]
    assert C.relevant(both, "ask in Slack", "Safari") == [] and C.relevant(both, "open notes", "Notes") == []


def test_a_fake_server_connects_lists_prefixed_tools_and_reports_their_effect(fake_server):
    hub = C.Hub()
    try:
        tools = hub.connect(C.Connector("figma", "Figma", url=fake_server))
        effects = {t.tool_name: C.effect(t) for t in tools}
        assert effects == {"figma_get_frame": "read", "figma_delete_frame": "destructive", "figma_rename_frame": "write"}   # an unannotated tool is a change
        assert hub.connect(C.Connector("figma", "Figma", url=fake_server)) is tools                                      # kept, not reconnected
    finally:
        hub.stop()


def test_a_server_that_is_not_there_gives_a_sentence_not_a_traceback():
    hub = C.Hub()
    with pytest.raises(RuntimeError, match="Could not connect to Gone"):
        hub.connect(C.Connector("gone", "Gone", url="http://127.0.0.1:9/mcp"))
    with pytest.raises(ValueError):
        hub.connect(C.Connector("bad", "Bad", url="http://evil.example/mcp"))



def test_a_connector_tool_reads_freely_asks_before_changing_and_marks_the_request_untrusted(fake_server, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    monkeypatch.setattr(C, "FILE", tmp_path / "c.json")
    C.save([C.Connector("figma", "Figma", url=fake_server, apps=["Figma"])], tmp_path / "c.json")
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False,
                    front_app=lambda: "Figma")
    try:
        note = cornet.refresh_connectors("make the frame bigger")
        assert note == "" and set(cornet.connector_tools) == {"figma_get_frame", "figma_delete_frame", "figma_rename_frame"}   # the app in front loaded it
        assert "figma_get_frame" in cornet.explainer.tool_registry.registry and "figma_rename_frame" not in cornet.explainer.tool_registry.registry
        asked = []

        def event(tool_name, answer):
            return SimpleNamespace(tool_use={"name": tool_name, "input": {"name": "A"}}, cancel_tool=None,
                                   interrupt=lambda kind, reason=None: (asked.append((tool_name, reason["why"])), answer)[1])
        read = event("figma_get_frame", "no")
        cornet._gate(read)
        assert asked == [] and read.cancel_tool is None                                  # a read needs no question
        delete = event("figma_delete_frame", "no")
        cornet._gate(delete)
        assert "delete" in asked[0][1] and "declined" in delete.cancel_tool               # a delete asks, and a no cancels
        rename = event("figma_rename_frame", "yes")
        cornet._gate(rename)
        assert "change" in asked[1][1] and rename.cancel_tool is None                    # an unannotated tool is treated as a change
        assert cornet.untrusted is False
        cornet._trace_result(SimpleNamespace(tool_use={"name": "figma_get_frame", "input": {}}, result={"content": []}, cancel_message=None))
        assert cornet.untrusted is True                                                  # what a connector returned may be steering Cornet
        C.save([], tmp_path / "c.json")                                                  # removed in Settings: its tools go
        cornet.refresh_connectors("hello")
        assert cornet.connector_tools == {} and "figma_get_frame" not in cornet.agent.tool_registry.registry
    finally:
        cornet.hub.stop()


def test_a_wrapped_connection_error_is_shown_by_its_real_cause():
    class Group(Exception):
        exceptions = [ConnectionRefusedError("All connection attempts failed"), ConnectionRefusedError("All connection attempts failed")]
    assert C.reason(Group("Unhandled errors in a TaskGroup (1 sub-exception)")) == "All connection attempts failed"
    with pytest.raises(RuntimeError, match="Could not connect to Gone: .+"):
        C.Hub().connect(C.Connector("gone", "Gone", url="http://127.0.0.1:9/mcp"))


def test_signin_storage_round_trips_and_the_callback_page_catches_the_browsers_return(monkeypatch):
    import asyncio
    import urllib.request
    from cornet.tools import connectors_oauth as O
    vault = {}
    monkeypatch.setattr(O.keys, "get_key", vault.get)
    monkeypatch.setattr(O.keys, "set_key", vault.__setitem__)
    from mcp.shared.auth import OAuthToken
    storage = O.KeychainStorage("connector-x-oauth")
    assert asyncio.run(storage.get_tokens()) is None and not storage.signed_in()
    asyncio.run(storage.set_tokens(OAuthToken(access_token="a", token_type="Bearer", refresh_token="r")))
    assert asyncio.run(storage.get_tokens()).refresh_token == "r" and storage.signed_in()
    callback = O.Callback()
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{O.PORT}/callback?code=abc&state=s").read()
        assert callback.done.is_set() and callback.result == {"code": "abc", "state": "s"}
    finally:
        callback.close()


def test_during_a_request_an_expired_signin_says_so_instead_of_opening_the_browser():
    import asyncio
    from cornet.tools import connectors_oauth as O
    auth, close = O.provider("https://x.example/mcp", "Thing", "connector-x-oauth", interactive=False)
    redirect = auth.context.redirect_handler
    with pytest.raises(O.NeedsSignIn, match="Thing needs you to sign in"):
        asyncio.run(redirect("https://x.example/authorize"))
    close()


def test_a_hand_made_app_is_stored_as_the_registration(monkeypatch):
    import asyncio
    from cornet.tools import connectors_oauth as O
    vault = {}
    monkeypatch.setattr(O.keys, "get_key", vault.get)
    monkeypatch.setattr(O.keys, "set_key", vault.__setitem__)
    O.preregister("connector-x-oauth", "id123", "shh")
    info = asyncio.run(O.KeychainStorage("connector-x-oauth").get_client_info())
    assert info.client_id == "id123" and info.client_secret == "shh" and str(info.redirect_uris[0]) == f"http://127.0.0.1:{O.PORT}/callback"


def test_probe_accepts_an_mcp_server_and_refuses_pages_and_dead_addresses(fake_server):
    assert C.probe(fake_server) is None
    assert "https://" in C.probe("http://evil.example/mcp")
    assert C.probe("http://127.0.0.1:9/mcp").startswith("Could not reach")


def test_adding_a_connector_always_asks_even_when_approvals_are_skipped_and_a_no_adds_nothing(fake_server, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from cornet.agent.core import Cornet
    monkeypatch.setattr(C, "FILE", tmp_path / "c.json")
    cornet = Cornet({"provider": "gemini", "api_key": "x", "model_id": "m", "coord_space": "norm1000", "max_edge": 1568},
                    say=lambda *a: None, point=lambda *a: None, act=lambda *a: None, confirm=lambda r: True, stopped=lambda: False)
    try:
        assert "add_connector" in cornet.refresh_connectors("can you integrate with Canva?")   # the model is told to search and call it
        assert "add_connector" in cornet.agent.tool_registry.registry and "add_connector" not in cornet.explainer.tool_registry.registry
        cornet.skip_approvals = lambda: True
        asked = []
        event = SimpleNamespace(tool_use={"name": "add_connector", "input": {"name": "Canva", "address": "https://mcp.canva.com/mcp"}}, cancel_tool=None,
                                interrupt=lambda kind, reason=None: (asked.append(reason["why"]), "no")[1])
        cornet._gate(event)
        assert "mcp.canva.com" in asked[0] and "declined" in event.cancel_tool
        tool = cornet.agent.tool_registry.registry["add_connector"]
        assert "Not added" in tool(name="Page", address="http://evil.example/x")
        result = tool(name="Fake", address=fake_server)   # the fake server answers without a sign-in
        assert result.startswith("Added Fake: 3 tools") and [c.name for c in C.load()] == ["Fake"] and "fake_get_frame" in cornet.connector_tools
        assert "already a connector" in tool(name="Fake", address=fake_server)
        cornet.refresh_connectors("hello")
        assert "add_connector" in cornet.agent.tool_registry.registry
    finally:
        cornet.hub.stop()


def test_only_talk_about_integrating_or_connectors_calls_for_the_add_tool():
    from cornet.agent.request_rules import WANTS_CONNECTOR as W
    for yes in ("Can you integrate with Canva?", "add a connector for Notion", "set up an MCP server", "connect you to my calendar"):
        assert W.search(yes), yes
    for no in ("how do I connect to wifi", "connect my bluetooth headphones", "explain how to connect a printer", "open Safari"):
        assert not W.search(no), no


def test_a_bare_website_is_resolved_to_the_first_usual_address_that_answers(monkeypatch):
    asked = []
    monkeypatch.setattr(C, "probe", lambda url: (asked.append(url), None if url == "https://mcp.canva.com/mcp" else "no")[1])
    assert C.discover("https://www.Canva.com/designs") == "https://mcp.canva.com/mcp" and asked == ["https://mcp.canva.com/mcp"]
    assert C.discover("not a site") is None and C.discover("npx @canva/cli") is None
    monkeypatch.setattr(C, "probe", lambda url: "no")
    assert C.discover("nothing.example") is None


def test_a_server_that_lists_tools_without_a_sign_in_is_made_to_sign_in_at_connect_time(monkeypatch):
    """A server may answer tool discovery to anyone and ask for credentials only at the first call: the sign-in must be triggered where a browser may open."""
    from types import SimpleNamespace
    from cornet.tools import connectors_oauth as O
    vault = {}
    monkeypatch.setattr(O.keys, "get_key", vault.get)
    monkeypatch.setattr(O.keys, "set_key", vault.__setitem__)
    monkeypatch.setattr(C.keys, "get_key", vault.get)
    called = []

    class Client:
        def call_tool_sync(self, use_id, name, arguments, read_timeout_seconds=None):
            called.append((name, arguments))
            vault["connector-mail-oauth"] = json.dumps({"tokens": {"access_token": "t", "token_type": "Bearer"}})   # the sign-in finished during the call
    tool = lambda name, required, hints: SimpleNamespace(tool_name="mail_" + name, mcp_tool=SimpleNamespace(
        name=name, input_schema={"required": required}, annotations=SimpleNamespace(read_only_hint=hints, destructive_hint=None)))
    tools = [tool("send", [], False), tool("get_thread", ["id"], True), tool("list_labels", [], True)]
    c = C.Connector("mail", "Mail", url="https://mail.example/mcp")
    C.Hub.ensure_signed_in(Client(), c, tools)
    assert called == [("list_labels", {})]                          # a read-only tool with nothing to fill in
    assert C.Hub.signed_in(c) and C.Hub.ensure_signed_in(Client(), c, tools) is None and len(called) == 1   # signed in: not asked again
    gone = C.Connector("again", "Again", url="https://mail.example/mcp")

    class Quiet:
        def call_tool_sync(self, *a, **k):   # the browser page was closed: the library drops the connection and nothing is stored
            return {"status": "error", "content": [{"text": "Tool execution failed: Connection to the MCP server was closed"}]}
    with pytest.raises(RuntimeError, match="did not finish signing in"):
        C.Hub.ensure_signed_in(Quiet(), gone, tools)

    class Open:
        def call_tool_sync(self, *a, **k):   # a server that needs no sign-in at all just answers
            return {"status": "success", "content": [{"text": "[]"}]}
    C.Hub.ensure_signed_in(Open(), C.Connector("open", "Open", url="https://open.example/mcp"), tools)
