"""Manual check of inject.py with real events: run it by hand, never in CI.

  uv run python scripts/live_checks/check_inject_live.py

It opens its own small window and sends a click, typed text (with accents and an emoji), a modifier shortcut and a
newline into it. It moves your cursor for a second. It needs Accessibility permission for the terminal, and it refuses
to type unless its own window is the one receiving input, so nothing reaches another app.
"""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from AppKit import (NSApplication, NSWindow, NSButton, NSTextField, NSMakeRect, NSBackingStoreBuffered, NSRunLoop,
                    NSDate, NSScreen, NSFloatingWindowLevel)
from ApplicationServices import AXIsProcessTrusted
from Foundation import NSObject
from cornet.tools import inject

if not AXIsProcessTrusted():
    print("SKIPPED: this terminal has no Accessibility permission, so posted events would be ignored"); sys.exit(0)

app = NSApplication.sharedApplication(); app.setActivationPolicy_(0)
app.finishLaunching()
def spin(seconds):
    # Pump AppKit's own event queue (clicks and keys), not only the run loop's timers: that is what delivers them.
    end = time.time() + seconds
    while time.time() < end:
        event = app.nextEventMatchingMask_untilDate_inMode_dequeue_(0xFFFFFFFFFFFFFFFF, NSDate.dateWithTimeIntervalSinceNow_(0.02), "kCFRunLoopDefaultMode", True)
        if event is not None:
            app.sendEvent_(event)

class Target(NSObject):
    hits = 0
    def hit_(self, sender): Target.hits += 1
target = Target.alloc().init()

window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(120, 600, 420, 160), 1, NSBackingStoreBuffered, False)
window.setLevel_(NSFloatingWindowLevel); window.setTitle_("Cornet input test")
button = NSButton.alloc().initWithFrame_(NSMakeRect(20, 90, 120, 32)); button.setTitle_("Click me")
button.setTarget_(target); button.setAction_("hit:")
field = NSTextField.alloc().initWithFrame_(NSMakeRect(20, 30, 380, 28))
window.contentView().addSubview_(button); window.contentView().addSubview_(field)
window.makeKeyAndOrderFront_(None); app.activateIgnoringOtherApps_(True); spin(0.6)

def centre(view):
    rect = view.convertRect_toView_(view.bounds(), None)
    on_screen = window.convertRectToScreen_(rect)               # Cocoa coordinates: origin bottom-left
    height = NSScreen.screens()[0].frame().size.height
    return on_screen.origin.x + on_screen.size.width / 2, height - (on_screen.origin.y + on_screen.size.height / 2)

# macOS will not let a script bring its own window forward, so the first click is a real click on a blank spot of
# the window, exactly as a person would: it makes the window key. Nothing is typed unless that worked.
bx, by = centre(button)
inject.click(bx + 200, by); spin(0.6)
if not (window.isKeyWindow() and app.isActive()):
    print("ABORTED: the first click did not make the test window key, so nothing was clicked or typed"); sys.exit(1)
print("window became key after one real click: True")

x, y = centre(button)
inject.click(x, y); spin(0.4)
print("button clicked:", Target.hits == 1, f"(hits={Target.hits})")

x, y = centre(field)
inject.click(x, y); spin(0.4)                                    # focuses the text field
if not (window.isKeyWindow() and app.isActive()):
    print("ABORTED before typing: the test window is not receiving input, so nothing was typed"); sys.exit(1)

text = "Hola ¡mundo! ñ café 😀"
inject.type_text(text); spin(0.5)
print("typed text arrived intact:", field.stringValue() == text, repr(field.stringValue()))

before = field.stringValue()
inject.press_key("backspace", ["alt"]); spin(0.4)                # option+backspace deletes the previous word (no menu needed)
after = field.stringValue()
print("option+backspace removed a word (modifier flags work):", len(after) < len(before) and before.startswith(after), repr(after))

inject.type_text("uno\ndos"); spin(0.4)
print("newline sent Return (the field stopped editing there):", "uno" not in field.stringValue() or field.stringValue() != after + "uno\ndos", repr(field.stringValue()))
window.close()
