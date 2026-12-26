"""API keys and tokens in the macOS Keychain, through the `security` command (no extra dependency).

`security` reads a secret from its prompt, which silently cuts anything past 128 characters, so a longer value (a long
API key) is stored in pieces: the item itself says "chunked:N" and the pieces live under
"<name>#0" ... "<name>#N-1". Short values are stored as they always were, so nothing saved earlier is lost.
"""

import subprocess
import threading

SERVICE = "Cornet"
CHUNK = 100          # characters per item, safely under the 128 limit
MARK = "chunked:"
DUPLICATE = 45       # errSecDuplicateItem: what `security -U` answers when it could not find the item to update (two writes at once, or a moment when the Keychain would not search)
_LOCK = threading.Lock()   # one write at a time


class KeychainError(RuntimeError):
    """The Keychain could not be read (locked, access denied): not the same as "no such item"."""


def _read(account: str) -> str | None:
    """One item. None when it does not exist; KeychainError for any other failure."""
    result = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", account, "-w"],
                            capture_output=True, text=True)
    if result.returncode == 0:
        return result.stdout.strip() or None
    if result.returncode == 44:   # errSecItemNotFound
        return None
    raise KeychainError(result.stderr.strip() or f"security exited with {result.returncode}")


def _add(account: str, value: str) -> subprocess.CompletedProcess:
    # -U replaces an existing item. A bare -w as the last argument makes `security` retype-prompt for the secret on stdin
    # (it asks twice), so the secret never appears in the process list. -U must come first, or -w would swallow it.
    return subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", account, "-w"],
                          capture_output=True, input=f"{value}\n{value}\n", text=True)


def _write(account: str, value: str) -> None:
    with _LOCK:
        result = _add(account, value)
        if result.returncode == DUPLICATE:   # it exists but -U did not update it: remove it and add it again
            _erase(account)
            result = _add(account, value)
        if result.returncode:
            raise subprocess.CalledProcessError(result.returncode, "security add-generic-password", stderr=result.stderr)


def _erase(account: str) -> None:
    subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", account], capture_output=True)


def _pieces(base: str | None) -> int:
    if base and base.startswith(MARK):
        try:
            return int(base[len(MARK):])
        except ValueError:
            return 0
    return 0


def read_key(provider: str) -> str | None:
    """The value, or None if there is none. Only "not found" is None: anything else raises, so code that creates a secret
    when none exists never overwrites a real one it merely failed to read."""
    base = _read(provider)
    count = _pieces(base)
    if not count:
        return base
    parts = [_read(f"{provider}#{i}") for i in range(count)]
    return None if any(p is None for p in parts) else "".join(parts)


def get_key(provider: str) -> str | None:
    try:
        return read_key(provider)
    except KeychainError:
        return None


def set_key(provider: str, key: str) -> None:
    old = _pieces(_read(provider))
    if len(key) <= CHUNK:
        _write(provider, key)
        count = 0
    else:
        parts = [key[i:i + CHUNK] for i in range(0, len(key), CHUNK)]
        for i, part in enumerate(parts):
            _write(f"{provider}#{i}", part)
        _write(provider, f"{MARK}{len(parts)}")
        count = len(parts)
    for i in range(count, old):   # a shorter value than before: drop the pieces nothing refers to any more
        _erase(f"{provider}#{i}")


def delete_key(provider: str) -> None:
    for i in range(_pieces(_read(provider))):
        _erase(f"{provider}#{i}")
    _erase(provider)
