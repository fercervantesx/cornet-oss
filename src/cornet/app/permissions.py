"""The four macOS permissions Cornet needs: status, first-time requests, and links to the System Settings panes."""

import subprocess
import sys
from pathlib import Path

from ApplicationServices import AXIsProcessTrusted, AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
from Quartz import (
    CGPreflightListenEventAccess,
    CGPreflightScreenCaptureAccess,
    CGRequestListenEventAccess,
    CGRequestScreenCaptureAccess,
)

# name -> (label shown in settings, System Settings privacy pane, why Cornet needs it)
PERMISSIONS = {
    "microphone": ("Microphone", "Privacy_Microphone", "to hear you after you press the talk key"),
    "screen": ("Screen Recording", "Privacy_ScreenCapture",
               "to see your screen, not just the wallpaper"),
    "accessibility": ("Accessibility", "Privacy_Accessibility", "to click, type and press keys"),
    "input": ("Input Monitoring", "Privacy_ListenEvent", "to hear the talk key while another app is active"),
}

_requested_this_launch: set[str] = set()  # each system prompt is shown at most once per launch


def is_granted(name: str) -> bool:
    if name == "microphone":
        return AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 3  # 3 = authorized
    if name == "screen":
        return bool(CGPreflightScreenCaptureAccess())
    if name == "accessibility":
        return bool(AXIsProcessTrusted())
    if name == "input":
        return bool(CGPreflightListenEventAccess())
    raise KeyError(name)


def missing() -> list[str]:
    return [name for name in PERMISSIONS if not is_granted(name)]


def denied(name: str) -> bool:
    """Said no before. Only the microphone can tell: the other three look the same never asked and refused."""
    return name == "microphone" and AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 2   # 2 = denied


def request(name: str) -> None:
    # The first request in a launch shows the system prompt. Later requests open the System Settings pane,
    # because macOS shows no prompt again once it has answered.
    if name not in _requested_this_launch and not denied(name):
        _requested_this_launch.add(name)
        if name == "microphone":
            AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, lambda granted: None)
        elif name == "screen":
            CGRequestScreenCaptureAccess()
        elif name == "accessibility":
            AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})
        elif name == "input":
            CGRequestListenEventAccess()
        return
    open_settings_pane(name)


def settings_link(name: str) -> tuple[str, str]:
    """(the label, the address) of the row that opens the permission's pane in System Settings."""
    return (f"Open {PERMISSIONS[name][0]} settings", f"x-apple.systempreferences:com.apple.preference.security?{PERMISSIONS[name][1]}")


def open_settings_pane(name: str) -> None:
    pane = PERMISSIONS[name][1]
    subprocess.run(["open", f"x-apple.systempreferences:com.apple.preference.security?{pane}"], check=False)


def relaunch_command(pid: int, frozen: bool, executable: str) -> list[str]:
    """A shell line that waits for this process to end, then starts Cornet again (Screen Recording counts only from the next launch)."""
    import shlex
    start = f"open {shlex.quote(str(Path(executable).resolve().parents[2]))}" if frozen else f"{shlex.quote(executable)} -m cornet"
    return ["/bin/sh", "-c", f"while kill -0 {pid} 2>/dev/null; do sleep 0.2; done; {start}"]


def relaunch() -> None:
    import os
    from AppKit import NSApp
    subprocess.Popen(relaunch_command(os.getpid(), bool(getattr(sys, "frozen", False)), sys.executable), start_new_session=True)
    NSApp.terminate_(None)


def reveal_app() -> None:
    # Selects Cornet in Finder, so it can be dragged into a privacy list that does not show it yet.
    app_path = Path(sys.executable).resolve().parents[2] if getattr(sys, "frozen", False) else Path.cwd()
    subprocess.run(["open", "-R", str(app_path)], check=False)


def screen_problem() -> str | None:
    # Shown instead of a screenshot of only the desktop.
    if is_granted("screen"):
        return None
    return ("Cornet can't see your screen yet. Turn on Screen Recording for Cornet in System Settings > Privacy & Security, "
            "then quit and reopen Cornet.")
