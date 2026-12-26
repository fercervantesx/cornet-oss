"""A support bundle the user can attach to an email: recent logs and basic facts, with secrets removed.

Nothing is sent anywhere. `make_bundle()` writes one zip into a folder the user chooses and returns its path; the user
reads it (it is plain text) and decides whether to share it. Prompts, screenshots, audio and settings values are never
included; logs are scrubbed for keys and tokens, and the home folder name is replaced.
"""

from __future__ import annotations

import platform
import plistlib
import re
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

SUPPORT = Path.home() / "Library/Application Support/Cornet"
LOGS = ("startup.log", "errors.log", "crash.log")
TAIL_BYTES = 200_000   # per log: the end of a log is what a problem looks like

# Things that look like credentials. Over-matching is the safe direction here.
SECRETS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{30,}"), "[google-key]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "[api-key]"),
    (re.compile(r"\bABSK[A-Za-z0-9+/=_\-]{20,}"), "[bedrock-key]"),
    (re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*"), "[jwt]"),
    (re.compile(r"(?i)\b(bearer|token|api[_-]?key|x-goog-api-key|authorization|secret|password|hello_token|static_priv)\b(\W{0,4})([A-Za-z0-9_\-+/=.]{8,})"),
     r"\1\2[redacted]"),
    (re.compile(r"\b[0-9a-fA-F]{40,}\b"), "[hex-secret]"),
    (re.compile(r"\b[A-Za-z0-9_\-]{43}\b"), "[token]"),   # url-safe tokens (32 random bytes)
]
HOME = re.compile(r"/Users/[^/\s]+")


def redact(text: str) -> str:
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return HOME.sub("/Users/[user]", text)


def tail(path: Path, limit: int = TAIL_BYTES) -> str:
    if not path.exists():
        return "(no such log)"
    with path.open("rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - limit))
        data = f.read()
    return data.decode("utf-8", "replace")


def app_version() -> str:
    # Inside the app bundle: Contents/MacOS/Cornet -> Contents/Info.plist. From source: the project's version.
    try:
        plist = Path(sys.executable).resolve().parents[1] / "Info.plist"
        info = plistlib.loads(plist.read_bytes())
        return f"{info['CFBundleShortVersionString']} ({info['CFBundleVersion']})"
    except (OSError, KeyError, plistlib.InvalidFileException):
        return "from source"


def hardware_model() -> str:
    try:
        return subprocess.run(["sysctl", "-n", "hw.model"], capture_output=True, text=True, timeout=5).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def facts() -> str:
    return "\n".join([
        f"Cornet: {app_version()}",
        f"macOS: {platform.mac_ver()[0]} ({platform.machine()})",
        f"Hardware: {hardware_model()}",
        f"Python: {platform.python_version()}",
        f"Created: {datetime.now().isoformat(timespec='seconds')}",
    ])


def make_bundle(dest: Path, support: Path = SUPPORT) -> Path:
    """Writes Cornet-diagnostics-<time>.zip into dest and returns its path."""
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"Cornet-diagnostics-{datetime.now():%Y%m%d-%H%M%S}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("about.txt", facts() + "\n\nSecrets and your user name are removed from these files. "
                                               "Nothing was sent anywhere: you choose whether to share this.\n")
        for name in LOGS:
            bundle.writestr(name, redact(tail(support / name)))
    return path
