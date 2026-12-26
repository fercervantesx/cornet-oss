"""Shared test setup.

The tests mirror the package: tests/agent tests cornet.agent, tests/app cornet.app, tests/loop cornet.loop, and so on; the tests
of the small shared modules (keys, counts) and of the top-level num2words shim sit in tests/ itself. pyproject.toml puts src/ on
the import path (pytest's `pythonpath`), so a test imports the code as `from cornet.agent import core`, and the editable install
is not needed to run them. Test file names are unique across folders: pytest imports them by base name.

Tests that need a file of the repository (a script, the vendored Sparkle) or the sibling cornet-api checkout find it from their
own path, `Path(__file__).resolve().parents[n]`; the tests that need cornet-api skip without it.
"""


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _the_ledger_is_in_a_temporary_folder(tmp_path_factory, monkeypatch):
    """Tests run the agent's hooks, and every tool call writes a ledger row: never into the real ledger (a test is not something Cornet did)."""
    from cornet.agent import ledger
    monkeypatch.setattr(ledger, "DIR", tmp_path_factory.mktemp("ledger"))


@pytest.fixture(autouse=True)
def _the_screen_is_unlocked(monkeypatch):
    """The gate refuses every click and key while the real Mac is locked: a test must not pass or fail on whether someone is at the Mac."""
    from cornet.tools import screenstate
    monkeypatch.setattr(screenstate, "screen_locked", lambda: False)
