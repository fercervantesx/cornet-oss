"""PROTOCOL.md is the contract with the phone app; these tests fail when it and the code disagree."""

import ast
import inspect
import re
from pathlib import Path

from cornet.remote import server

DOC = Path(__file__).resolve().parents[2] / "PROTOCOL.md"


def table(heading: str) -> dict[str, str]:
    """{first-column name: the row's text} of the table under `## heading`."""
    section = DOC.read_text().split(f"## {heading}", 1)[1].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        match = re.match(r"\| `([a-z_]+)`[^|]*\|", line)
        if match:
            rows[match.group(1)] = rows.get(match.group(1), "") + line
    return rows


def test_every_command_the_parser_accepts_is_documented_and_every_documented_command_is_accepted():
    accepted = {n.comparators[0].value for n in ast.walk(ast.parse(inspect.getsource(server.parse_client)))
                if isinstance(n, ast.Compare) and isinstance(n.left, ast.Name) and n.left.id == "kind" and isinstance(n.comparators[0], ast.Constant)}
    assert set(table("Client to Mac")) == accepted, sorted(set(table("Client to Mac")) ^ accepted)


def test_every_event_the_mac_sends_is_documented_with_its_fields():
    documented = table("Mac to client")
    for kind, fields in server._SPECS.items():
        assert kind in documented, f"{kind} is not in PROTOCOL.md"
        assert all(field in documented[kind] for field in fields), (kind, fields)
    assert set(documented) - set(server._SPECS) <= {"welcome", "status"}, sorted(set(documented) - set(server._SPECS))


def test_the_documented_limits_are_the_codes():
    text = DOC.read_text()
    assert f"port {server.PORT}" in text and f"{server.HELLO_TIMEOUT:g} s" in text.replace(" seconds", " s") and f"1..{server.MAX_TEXT_CHARS} chars" in text
    assert f"`protocol: {server.PROTOCOL_VERSION}`" in text
    for code in (server.CLOSE_TIMEOUT, server.CLOSE_FRAME, server.CLOSE_TOKEN, server.CLOSE_TAKEN):
        assert str(code) in text
