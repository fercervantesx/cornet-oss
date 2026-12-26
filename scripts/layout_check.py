"""Builds the real Settings window off screen and reports layout problems in every tab: controls that overlap, controls that fall
outside their tab, and text (or a button title) that needs more room than its frame gives. Used by test_settings_layout.py.

    python scripts/layout_check.py [--dev | --release] [--png DIR]

prints {"tab": ["problem", ...]} as JSON; --png also renders each tab to DIR/<tab>.png. It runs as its own process because the
tab list and the developer-only controls are fixed when settings_window is imported. The Keychain and the settings file are
never touched: every Keychain read answers "no such item", and settings go to a temporary file.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))   # run as a script: the cornet package is in src/

SLACK = 0.5         # points: frames that only touch, or text a hair taller than its frame after rounding, are fine
MARGIN = 24         # the Settings tabs' side margin
BUTTON_INSET = 6    # how far a push button's bezel sits inside its frame


def isolate(dev: bool) -> None:
    from cornet import keys
    from cornet import launch
    from cornet import settings
    keys._read = lambda account: None          # no keys: no Keychain prompt, nothing secret read
    keys._write = lambda account, value: None
    keys._erase = lambda account: None
    settings.SETTINGS = Path(tempfile.mkdtemp()) / "settings.json"
    launch.DEV_PROVIDERS = dev


def describe(view) -> str:
    from AppKit import NSButton, NSPopUpButton, NSTextField
    name = type(view).__name__
    text = ""
    if isinstance(view, NSPopUpButton):
        text = str(view.titleOfSelectedItem() or "")
    elif isinstance(view, NSButton):
        text = str(view.title())
    elif isinstance(view, NSTextField):
        text = str(view.stringValue() or view.placeholderString() or "")
    text = text.replace("\n", " ")
    return f"{name} '{text[:40]}'" if text else name


def is_leaf(view) -> bool:
    """A control a person sees as one thing; plain NSViews (and boxes) are containers whose children are checked instead."""
    from AppKit import NSBox, NSClipView, NSScrollView, NSView
    if type(view) is NSView or isinstance(view, NSBox) or isinstance(view, NSClipView):
        return False
    if isinstance(view, NSScrollView):   # a scrolling tab is a container; a scrolling text box is one control
        return view.documentView() is not None and type(view.documentView()) is not NSView
    return True


def leaves(view, panel):
    """(control, frame in the panel's coordinates) for every visible control under `view`."""
    from AppKit import NSIntersectionRect, NSScrollView
    out = []
    for sub in view.subviews():
        if sub.isHidden():
            continue
        if is_leaf(sub):
            out.append((sub, sub.convertRect_toView_(sub.bounds(), panel)))
        elif isinstance(sub, NSScrollView):
            # What is scrolled out of sight is not on the page: keep only what shows inside the scroll view, cut to its edge.
            window = sub.convertRect_toView_(sub.bounds(), panel)
            for control, frame in leaves(sub.documentView(), panel):
                shown = NSIntersectionRect(frame, window)
                if shown.size.width > 0 and shown.size.height > 0:
                    out.append((control, shown))
        else:
            out.extend(leaves(sub, panel))
    return out


def text_problem(view, frame) -> str | None:
    from AppKit import NSButton, NSMakeRect, NSPopUpButton, NSTextField
    if isinstance(view, NSTextField) and not view.isEditable() and str(view.stringValue()):
        need = view.cell().cellSizeForBounds_(NSMakeRect(0, 0, frame.size.width, 10_000)).height
        if need > frame.size.height + SLACK:
            return f"text needs {need:.0f} pt, has {frame.size.height:.0f}"
        width = view.cell().cellSizeForBounds_(NSMakeRect(0, 0, 10_000, frame.size.height)).width
        if view.maximumNumberOfLines() == 1 and width > frame.size.width + SLACK:
            return f"text needs {width:.0f} pt wide, has {frame.size.width:.0f}"
    elif isinstance(view, NSButton) and not isinstance(view, NSPopUpButton) and str(view.title()):
        need = view.cell().cellSize().width
        if need > frame.size.width + SLACK:
            return f"title needs {need:.0f} pt wide, has {frame.size.width:.0f}"
    return None


def panel_problems(panel, margin: float = 0) -> list[str]:
    """Problems in one tab. With a margin, controls must also stay inside it on the left and right (a push button's frame may
    reach BUTTON_INSET past it: its bezel sits that far inside)."""
    from AppKit import NSIntersectionRect, NSScrollView
    problems = []
    # A scrolling tab's area is its document view; anything else, its own bounds.
    area_view = panel.documentView() if isinstance(panel, NSScrollView) else panel
    area = area_view.bounds()
    controls = leaves(area_view, area_view)
    for i, (a, fa) in enumerate(controls):
        if (fa.origin.x < area.origin.x - SLACK or fa.origin.y < area.origin.y - SLACK
                or fa.origin.x + fa.size.width > area.origin.x + area.size.width + SLACK
                or fa.origin.y + fa.size.height > area.origin.y + area.size.height + SLACK):
            problems.append(f"outside the tab: {describe(a)} at {rect(fa)}")
        elif margin and (fa.origin.x < margin - BUTTON_INSET - SLACK
                         or fa.origin.x + fa.size.width > area.size.width - margin + BUTTON_INSET + SLACK):
            problems.append(f"past the margin: {describe(a)} at {rect(fa)}")
        text = text_problem(a, fa)
        if text:
            problems.append(f"clipped: {describe(a)} at {rect(fa)}: {text}")
        for b, fb in controls[i + 1:]:
            overlap = NSIntersectionRect(fa, fb)
            if overlap.size.width > SLACK and overlap.size.height > SLACK:
                problems.append(f"overlap: {describe(a)} at {rect(fa)} and {describe(b)} at {rect(fb)}")
    return problems


def rect(r) -> str:
    return f"({r.origin.x:.0f},{r.origin.y:.0f} {r.size.width:.0f}x{r.size.height:.0f})"


def states(w, name):
    """The arrangements a tab can show: the Model tab shows other rows for each provider."""
    if name == "Model":
        from cornet.settings import PROVIDERS
        yield " (not chosen)", lambda: (w.provider_popup.selectItemAtIndex_(-1), w.update_provider_section(None))
        for index, (_, code) in enumerate(PROVIDERS):
            yield f" ({code})", lambda index=index: (w.provider_popup.selectItemAtIndex_(index), w.update_provider_section(None))
        from cornet.app.settings_window.tab_model import SIGNED_OUT
        chatgpt = [code for _, code in PROVIDERS].index("chatgpt")
        for name, state, line, waiting in (("signed out", "out", "", False), ("signed in", "ready", "", False), ("signed in, no plan", "no_plan", "", False),
                                           ("waiting", "out", "", True), ("just signed out", "out", SIGNED_OUT + " I couldn't reach ChatGPT to end it from here, so do disconnect it there.", False)):
            def arrange(state=state, line=line, waiting=waiting):
                w.provider_popup.selectItemAtIndex_(chatgpt)
                w.update_provider_section(None)
                w.chatgpt_waiting = waiting
                w.chatgpt_popup.removeAllItems()
                w.chatgpt_popup.addItemsWithTitles_(["GPT-5.5 (a model name)"] if state == "ready" else [])
                w.show_chatgpt(state, line)
            yield f" (chatgpt, {name})", arrange
    elif name == "Permissions":
        from cornet.app.settings_window import tab_permissions as permissions_tab   # refreshPermissions_ reads is_granted there
        real = permissions_tab.is_granted
        for suffix, granted in ((" (none granted)", False), (" (all granted)", True)):
            def arrange(granted=granted):
                permissions_tab.is_granted = lambda permission: granted
                w.refreshPermissions_(None)
                permissions_tab.is_granted = real
            yield suffix, arrange
    else:
        yield "", lambda: None


def render(w, path: Path) -> None:
    from AppKit import NSBitmapImageFileTypePNG
    frame_view = w.window.contentView().superview()   # the whole window, title bar included
    frame_view.layoutSubtreeIfNeeded()
    rep = frame_view.bitmapImageRepForCachingDisplayInRect_(frame_view.bounds())
    frame_view.cacheDisplayInRect_toBitmapImageRep_(frame_view.bounds(), rep)
    rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(path), True)


def check(dev: bool, png: Path | None = None) -> dict[str, list[str]]:
    isolate(dev)
    from AppKit import NSApplication
    NSApplication.sharedApplication()
    from cornet.app.settings_window import core, window
    w = window.SettingsWindow.alloc().init()
    w.build()             # what show() does, without putting the window on screen
    w.refill_audio()
    w.load_values()
    w.refreshPermissions_(None)
    report = {}
    content = w.window.contentView().bounds()
    for index, name in enumerate(core.CATEGORIES):
        w.show_category(index)
        panel = w.panels[index]
        for suffix, arrange in states(w, name):
            arrange()
            found = panel_problems(panel, MARGIN)
            f = panel.frame()
            if (f.origin.x < 0 or f.origin.y < 0 or f.origin.x + f.size.width > content.size.width + SLACK
                    or f.origin.y + f.size.height > content.size.height + SLACK):
                found.append(f"the tab itself is outside the window: {rect(f)}")
            report[name + suffix] = found
            if png is not None:
                render(w, png / f"{'dev' if dev else 'release'}-{(name + suffix).replace(' ', '_')}.png")
        if name == "Model":
            w.load_values()   # back to what was saved
    w.window.orderOut_(None)

    core.as_menu_bar_app()
    return report


if __name__ == "__main__":
    args = sys.argv[1:]
    png = Path(args[args.index("--png") + 1]) if "--png" in args else None
    if png is not None:
        png.mkdir(parents=True, exist_ok=True)
    print(json.dumps(check("--release" not in args, png), indent=1))
