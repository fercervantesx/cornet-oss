"""The Keychain helper stores values of any length (the `security` prompt alone cuts them at 128 characters)."""

import secrets
import subprocess

import pytest

from cornet import keys

pytestmark = pytest.mark.skipif(subprocess.run(["security", "list-keychains"], capture_output=True).returncode != 0,
                                reason="needs the macOS Keychain")


def test_short_and_long_values_round_trip_and_clean_up():
    name = "zz-test-" + secrets.token_hex(4)
    try:
        for size in (5, 100, 101, 128, 129, 700):
            value = secrets.token_urlsafe(size)[:size]
            keys.set_key(name, value)
            assert keys.get_key(name) == value, size
        keys.set_key(name, "x" * 700)
        keys.set_key(name, "short")                     # a shorter value must not leave stale pieces readable
        assert keys.get_key(name) == "short"
        assert keys._read(f"{name}#0") is None
    finally:
        keys.delete_key(name)
    assert keys.get_key(name) is None and keys._read(f"{name}#0") is None


def test_write_replaces_an_item_that_security_says_already_exists(monkeypatch):
    import subprocess
    from cornet import keys
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd[1])
        code = 45 if cmd[1] == "add-generic-password" and calls.count("add-generic-password") == 1 else 0
        return subprocess.CompletedProcess(cmd, code, "", "")
    monkeypatch.setattr(keys.subprocess, "run", fake)
    keys._write("entitlement_seen", "1")
    assert calls == ["add-generic-password", "delete-generic-password", "add-generic-password"]
