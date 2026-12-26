"""The connectors Cornet offers by name (Settings > Connectors and the first-run guide). Each one is a hosted MCP server whose address was checked when it
was added. Each one registers itself with its service when the person signs in (connectors_oauth.py): Cornet ships no sign-in app, secret or Google
project of its own. The Keychain holds the tokens."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    url: str
    blurb: str
    keywords: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()
    tested: bool = False       # signed in and used end to end


CATALOG = (
    Entry("canva", "Canva", "https://mcp.canva.com/mcp", "Make and edit designs, and export them.", ("design", "canva"), ("Canva",), tested=True),
    Entry("notion", "Notion", "https://mcp.notion.com/mcp", "Search and edit your pages and notes.", ("notion", "wiki", "notes"), ("Notion",)),
    Entry("linear", "Linear", "https://mcp.linear.app/mcp", "Find and create issues.", ("linear", "issue", "ticket"), ("Linear",)),
)


def find(entry_id: str) -> Entry | None:
    return next((e for e in CATALOG if e.id == entry_id), None)
