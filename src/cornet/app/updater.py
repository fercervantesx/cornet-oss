"""Automatic updates with Sparkle (MIT). The framework ships inside the app only in builds made with CORNET_SPARKLE=1.

    updater.start()               once at launch, on the main thread: begins the scheduled background checks
    updater.check_for_updates()   for a "Check for Updates…" menu item

Where the update feed lives and the key that signs updates are in the app's Info.plist (SUFeedURL, SUPublicEDKey),
so this module holds no address. From source, or in a build without Sparkle, everything here is a no-op.
"""

from __future__ import annotations

from pathlib import Path

_controller = None


def framework_path() -> Path | None:
    from Foundation import NSBundle

    folder = NSBundle.mainBundle().privateFrameworksPath()
    path = Path(folder) / "Sparkle.framework" if folder else None
    return path if path and path.exists() else None


def available(path: Path | None = None) -> bool:
    return (path or framework_path()) is not None


def start(path: Path | None = None) -> bool:
    """Loads Sparkle and starts its updater. False when this build does not include it."""
    global _controller
    path = path or framework_path()
    if path is None or not path.exists():
        return False
    if _controller is None:
        import objc

        namespace: dict = {}
        objc.loadBundle("Sparkle", namespace, bundle_path=str(path))
        _controller = namespace["SPUStandardUpdaterController"].alloc().initWithStartingUpdater_updaterDelegate_userDriverDelegate_(
            True, None, None)
    return True


def check_for_updates() -> bool:
    if _controller is None:
        return False
    _controller.checkForUpdates_(None)
    return True
