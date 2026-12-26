"""Connectors (MCP servers) inside a conversation: which ones a request brings in, their tools on both agents, and the use_connector
and add_connector tools."""

import time

from strands import tool

from cornet import tracing
from cornet.agent.request_rules import WANTS_CONNECTOR
from cornet.tools import connectors


class ConnectorsMixin:
    """Connector tools for Cornet (core.py): self.hub connects, self.connector_tools remembers what each tool does."""

    def refresh_connectors(self, request: str) -> str:
        """Called at the start of a request: pick up changes made in Settings, bring in the connectors this request needs (the app in front is theirs,
        or the request names them) and return a line for the model listing the others it can bring in itself. Never raises."""
        try:
            self.connector_list = connectors.load()
            enabled = {c.id for c in self.connector_list if c.enabled}
            for gone in [i for i in self.hub.tools if i not in enabled]:   # switched off or removed: its tools stop working
                self.hub.drop(gone)
                for tool_name in [n for n, v in self.connector_tools.items() if v[2] == gone]:
                    del self.connector_tools[tool_name]
                    for agent in (self.agent, self.explainer):
                        agent.tool_registry.registry.pop(tool_name, None)
            if WANTS_CONNECTOR.search(request) and "add_connector" not in self.agent.tool_registry.registry:
                self.agent.tool_registry.register_tool(self._add_connector_tool())   # only when the person talks about connecting something: it costs prompt for nothing otherwise
            wants = ""
            if WANTS_CONNECTOR.search(request):
                wants = ("\n(The person wants a service connected to Cornet. Do not answer from memory: search the web for the service's official MCP "
                         "server address (web_search, then read_page on the service's own documentation), then call add_connector with it, or just with the "
                         "service's website (canva.com) if you cannot find the address. Only hosted servers work, not npx or local commands. If nothing "
                         "works, say so plainly in one sentence: do not claim you found something you did not add.)")
            if not enabled:
                return wants
            if "use_connector" not in self.agent.tool_registry.registry:
                for agent in (self.agent, self.explainer):
                    agent.tool_registry.register_tool(self._connector_tool())
                    agent.tool_registry.register_tool(self._wait_tool())
            note = ""
            for c in connectors.relevant(self.connector_list, request, self.front_app()):
                try:
                    self.bring_in(c)
                except (RuntimeError, ValueError) as problem:
                    tracing.event("connector_failed", connector=c.name, error=str(problem)[:200])
                    note += f"\n({problem})"
            return connectors.listing([c for c in self.connector_list if c.id not in self.hub.tools]) + note + wants
        except Exception as problem:   # a broken connector must never stop a request that does not need it
            tracing.event("connector_error", error=str(problem)[:200])
            return ""

    def bring_in(self, c) -> list[str]:
        """Connect to a connector and give both agents its tools (the explanation agent only the ones that read). Returns the tool names."""
        tools = self.hub.connect(c)
        names = []
        for t in tools:
            kind = connectors.effect(t)
            self.connector_tools[t.tool_name] = (kind, c.name, c.id)
            names.append(t.tool_name)
            if t.tool_name not in self.agent.tool_registry.registry:
                self.agent.tool_registry.register_tool(t)
            if kind == "read" and t.tool_name not in self.explainer.tool_registry.registry:
                self.explainer.tool_registry.register_tool(t)
        tracing.event("connector_loaded", connector=c.name, tools=len(names))
        return names

    def _wait_tool(self):
        cornet = self

        @tool
        def wait_seconds(seconds: int) -> str:
            """Wait this many seconds (at most 30) before the next step. Use it when a tool says to wait before asking again, such as a job that is
            still being made: polling early only wastes calls and is refused."""
            end = time.time() + max(1, min(int(seconds), 30))
            while time.time() < end and not cornet.stopped():
                time.sleep(0.25)
            return "waited"
        return wait_seconds

    def _connector_tool(self):
        cornet = self

        @tool
        def use_connector(name: str) -> str:
            """Bring in one of the connectors listed in the request (an outside service the person added). Its tools can be called
            on the next step. Use it only when the request needs that service."""
            match = next((c for c in cornet.connector_list if c.enabled and c.name.lower() == name.strip().lower()), None)
            if match is None:
                return "No such connector. Do the task another way or tell the person."
            try:
                return "Loaded. Tools now available: " + ", ".join(cornet.bring_in(match))
            except (RuntimeError, ValueError) as problem:
                return str(problem)
        return use_connector

    def _add_connector_tool(self):
        cornet = self

        @tool
        def add_connector(name: str, address: str) -> str:
            """Add an outside service (an MCP server) as a connector, after the person approves. address is the service's hosted MCP address
            (https://...) if you found it in the service's own documentation, or simply its website (canva.com): Cornet then tries the usual
            places. Only hosted servers work: not ones that need npx, node or a command on this Mac, and not developer-tool servers. The person
            is asked, signs in in their browser, and the connector's tools become available."""
            address = address.strip()
            problem = connectors.probe(address) if "://" in address else "not an address"
            if problem:   # not (or not yet) a working address: try the usual addresses of that website
                found = connectors.discover(address)
                if found is None:
                    return ("Not added: no hosted MCP server answered at the usual addresses of that site. Tell the person plainly that you could not "
                            "find one (do not suggest a local command), or look for the address in the service's own documentation.")
                address = found
            existing = connectors.load()
            held = next((c for c in existing if c.name.lower() == name.strip().lower() or c.url == address), None)
            if held is not None and (cornet.hub.signed_in(held) or held.id in cornet.hub.tools):   # signed in, or already working in this session (a server that needs no sign-in)
                return f"{name} is already a connector."
            if held is not None:   # added earlier but never signed in (or signed out): sign in now instead of saying it exists
                cornet.hub.drop(held.id)
                c, existing = held, [i for i in existing if i.id != held.id]
            else:
                c = connectors.Connector(connectors.slug(name, {i.id for i in existing}), name.strip()[:40], url=address, keywords=[name.strip().lower()[:40]])
            try:
                tools = cornet.hub.connect(c, interactive=True)
            except (RuntimeError, ValueError) as failure:
                c.forget()
                return f"Not added: {failure}"
            connectors.save([*[i for i in connectors.load() if i.id != c.id], c])
            cornet.connector_list = connectors.load()
            try:
                names = cornet.bring_in(c)
            except (RuntimeError, ValueError) as failure:
                return f"{name} was added, but its tools could not be loaded: {failure}"
            return f"Added {name}: {len(tools)} tools are now available ({', '.join(names)[:300]})."
        return add_connector
