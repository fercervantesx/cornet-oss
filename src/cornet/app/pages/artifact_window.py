"""The window that shows a page Cornet wrote (artifact.py). Runs on the main thread, like the other windows.

The web view keeps nothing (no cookies, no storage), refuses every navigation after the first load, and refuses to open other windows,
so the only thing a page can do is draw. The network is already shut by the page's own policy (artifact.wrap).
"""

from __future__ import annotations

import objc
from AppKit import (NSApp, NSBackingStoreBuffered, NSMakeRect, NSObject, NSWindow, NSWindowStyleMaskClosable,
                    NSWindowStyleMaskMiniaturizable, NSWindowStyleMaskResizable, NSWindowStyleMaskTitled)
from WebKit import (WKNavigationActionPolicyAllow, WKNavigationActionPolicyCancel, WKWebView, WKWebViewConfiguration,
                    WKWebsiteDataStore)


class Guard(NSObject):
    """Navigation and window rules for the page."""

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, view, action, handler):
        url = action.request().URL()
        first_load = url is None or url.absoluteString() in ("about:blank", "")
        handler(WKNavigationActionPolicyAllow if first_load else WKNavigationActionPolicyCancel)

    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(self, view, config, action, features):
        return None   # window.open and target=_blank do nothing


class PageWindow:
    def __init__(self) -> None:
        self.window = None
        self.view = None
        self.guard = Guard.alloc().init()

    def show(self, title: str, html: str, size: tuple[int, int] = (920, 660)) -> None:
        if self.window is None:
            style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable | NSWindowStyleMaskMiniaturizable
            self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, *size), style, NSBackingStoreBuffered, False)
            self.window.setReleasedWhenClosed_(False)
            self.window.center()
            config = WKWebViewConfiguration.alloc().init()
            config.setWebsiteDataStore_(WKWebsiteDataStore.nonPersistentDataStore())   # nothing the page stores is kept
            self.view = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, *size), config)
            self.view.setNavigationDelegate_(self.guard)
            self.view.setUIDelegate_(self.guard)
            self.view.setAutoresizingMask_(18)   # width and height follow the window
            self.window.setContentView_(self.view)
        self.window.setTitle_(title[:80] or "Cornet")
        self.view.loadHTMLString_baseURL_(html, None)
        NSApp.activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)

    def errors(self, done) -> None:
        """Asks the page what its script got wrong; calls done(list of messages) when it answers (or with [] if it cannot)."""
        import json
        if self.view is None:
            return done([])

        def reply(result, error):
            try:
                done(json.loads(str(result)) if result is not None else [])
            except ValueError:
                done([])
        self.view.evaluateJavaScript_completionHandler_("JSON.stringify(window.__cornet_errors || [])", reply)


_SHARED: list = []


def shared() -> PageWindow:
    """The one page window: a page shown while it is open replaces what it shows. Main thread only."""
    if not _SHARED:
        _SHARED.append(PageWindow())
    return _SHARED[0]
