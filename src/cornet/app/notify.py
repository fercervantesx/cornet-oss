"""A Mac notification, with a card as the fallback. Real notifications need the signed app (a bundle with its own identifier); from a checkout or when the person has not allowed them,
the same words appear on a card (app/notice_card.py), so a workflow's result is never lost."""

from __future__ import annotations

import itertools
import threading

_ids = itertools.count(1)


def in_bundle() -> bool:
    """Whether this process is the signed .app (UNUserNotificationCenter needs one)."""
    try:
        from Foundation import NSBundle
        return bool(NSBundle.mainBundle().bundleIdentifier()) and str(NSBundle.mainBundle().bundlePath()).endswith(".app")
    except Exception:
        return False


class Notifier:
    def __init__(self, notices=None, run_on_main=lambda fn, *args: fn(*args), real=None) -> None:
        self.notices, self.run_on_main = notices, run_on_main
        self.real = in_bundle() if real is None else real
        self.asked = False
        self.lock = threading.Lock()

    def ensure_permission(self) -> None:
        """Asks macOS once (the first time a workflow is turned on, not at launch)."""
        with self.lock:
            if self.asked or not self.real:
                return
            self.asked = True
        try:
            from UserNotifications import UNAuthorizationOptionAlert, UNAuthorizationOptionSound, UNUserNotificationCenter
            self.run_on_main(lambda: UNUserNotificationCenter.currentNotificationCenter().requestAuthorizationWithOptions_completionHandler_(
                UNAuthorizationOptionAlert | UNAuthorizationOptionSound, lambda granted, error: None))
        except Exception:
            self.real = False

    def post(self, title: str, body: str) -> None:
        """A notification; a card when notifications are not available."""
        if self.real:
            try:
                from UserNotifications import UNMutableNotificationContent, UNNotificationRequest, UNUserNotificationCenter

                def send() -> None:
                    content = UNMutableNotificationContent.alloc().init()
                    content.setTitle_(title[:80])
                    content.setBody_(body[:240])
                    request = UNNotificationRequest.requestWithIdentifier_content_trigger_(f"cornet-{next(_ids)}", content, None)
                    UNUserNotificationCenter.currentNotificationCenter().addNotificationRequest_withCompletionHandler_(request, None)
                self.run_on_main(send)
                return
            except Exception:
                self.real = False
        if self.notices is not None:
            self.run_on_main(self.notices.show, f"workflow-{next(_ids)}", title, body, False)
