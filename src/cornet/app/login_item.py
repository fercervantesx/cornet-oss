"""Start Cornet when the user logs in, with macOS's own login-item API (SMAppService, macOS 13+).

It works only from the installed app bundle: a script run from source reports `unavailable`. macOS shows its own
"Cornet added a login item" notice, and the user can also switch it off in System Settings > General > Login Items,
so `status()` always asks the system and never trusts a saved flag.

    login_item.status()            -> "enabled" | "disabled" | "needs_approval" | "unavailable"
    login_item.set_enabled(True)   -> the new status (raises LoginItemError with a plain message on failure)
"""

from __future__ import annotations

from typing import Protocol


class LoginItemError(RuntimeError):
    pass


class _Service(Protocol):
    def status(self) -> int: ...
    def registerAndReturnError_(self, error) -> tuple[bool, object]: ...
    def unregisterAndReturnError_(self, error) -> tuple[bool, object]: ...


def _main_app_service() -> tuple[_Service, dict[int, str]]:
    import ServiceManagement as sm

    names = {sm.SMAppServiceStatusEnabled: "enabled", sm.SMAppServiceStatusNotRegistered: "disabled",
             sm.SMAppServiceStatusRequiresApproval: "needs_approval", sm.SMAppServiceStatusNotFound: "unavailable"}
    return sm.SMAppService.mainAppService(), names


def status(service: tuple[_Service, dict[int, str]] | None = None) -> str:
    try:
        svc, names = service or _main_app_service()
        return names.get(svc.status(), "unavailable")
    except ImportError:
        return "unavailable"   # a build without the ServiceManagement bindings


def set_enabled(enabled: bool, service: tuple[_Service, dict[int, str]] | None = None) -> str:
    try:
        svc, names = service or _main_app_service()
    except ImportError as problem:
        raise LoginItemError("this build cannot manage login items") from problem
    current = names.get(svc.status(), "unavailable")
    if current == "unavailable":
        raise LoginItemError("Cornet can only start at login when it is installed as an app (not run from source)")
    if enabled and current != "enabled":
        ok, error = svc.registerAndReturnError_(None)
    elif not enabled and current in ("enabled", "needs_approval"):
        ok, error = svc.unregisterAndReturnError_(None)
    else:
        return current
    if not ok:
        raise LoginItemError(f"macOS refused the change: {error.localizedDescription() if error else 'unknown reason'}")
    return names.get(svc.status(), "unavailable")
