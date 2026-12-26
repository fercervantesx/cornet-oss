"""Watch the talk key, the request key, Esc and Enter via a listen-only event tap on the main run loop.

pynput's listener runs on its own thread and calls macOS keyboard-layout APIs there, which aborts the app.
A tap added to the main run loop receives the events on the main thread instead.

Option keys announce press and release as flags changes; every other key sends key down and key up.
With macOS's default media-key setting, function keys reach apps as media keys: turn on
System Settings > Keyboard > "Use F1, F2, etc. as standard function keys" for an F-key.
"""

import Quartz as Q

# Cornet's own key presses carry this mark in the event's user data, so the listener below can tell them from the person's keys:
# without it, Cornet pressing Esc to close a dialog would stop its own task as if the user had pressed Esc.
INJECTED = 0x436F726E


def listen_allowed() -> bool:
    """Whether the keyboard tap may be made now. Making it without Input Monitoring is what makes macOS ask, so the tap waits until the
    welcome window's Input Monitoring step is granted (the voice loop looks again every 2 s)."""
    return bool(Q.CGPreflightListenEventAccess())
ESCAPE_KEYCODE = 53
RETURN_KEYCODE = 36
AUTOREPEAT = Q.kCGKeyboardEventAutorepeat

# key name -> (keycode, flags-style). Both Option modifiers share the Alternate flag, so they are
# told apart by the keycode of the flags-changed event.
KEYS = {
    "left option": (58, True),
    "right option": (61, True),
    "F1": (122, False), "F2": (120, False), "F3": (99, False), "F4": (118, False),
    "F5": (96, False), "F6": (97, False), "F7": (98, False), "F8": (100, False),
    "F9": (101, False), "F10": (109, False), "F11": (103, False), "F12": (111, False),
}
DEFAULT_TALK = "left option"
DEFAULT_REQUEST = "F4"


class TalkKeyWatcher:
    def __init__(self, talk: str, request: str, on_talk_pressed, on_talk_released,
                 on_request_pressed, on_escape, on_return=None):
        # A role is wired to a key by its keycode; flags-style keys report via flags changes, the rest
        # via key down and key up.
        self.triggers = {}
        for role, name in (("talk", talk), ("request", request)):
            if name and name in KEYS:
                self.triggers[KEYS[name][0]] = (role, KEYS[name][1])
        self.on_talk_pressed = on_talk_pressed
        self.on_talk_released = on_talk_released
        self.on_request_pressed = on_request_pressed
        self.on_escape = on_escape
        self.on_return = on_return
        self.down = {}  # keycode -> whether the key is currently down (flags-style press/release)
        self.tap = None
        self.source = None

    def start(self) -> None:
        mask = (Q.CGEventMaskBit(Q.kCGEventFlagsChanged) | Q.CGEventMaskBit(Q.kCGEventKeyDown)
                | Q.CGEventMaskBit(Q.kCGEventKeyUp))
        self.tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap,
                                      Q.kCGEventTapOptionListenOnly, mask, self._handle, None)
        if self.tap is None:
            raise RuntimeError("could not watch the keyboard: switch Cornet under Privacy & Security > "
                               "Input Monitoring on, then quit and reopen Cornet")
        self.source = Q.CFMachPortCreateRunLoopSource(None, self.tap, 0)
        Q.CFRunLoopAddSource(Q.CFRunLoopGetMain(), self.source, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(self.tap, True)

    def stop(self) -> None:
        # The watcher is rebuilt when the user changes the keys in Settings.
        if self.tap is None:
            return
        Q.CGEventTapEnable(self.tap, False)
        Q.CFRunLoopRemoveSource(Q.CFRunLoopGetMain(), self.source, Q.kCFRunLoopCommonModes)
        Q.CFMachPortInvalidate(self.tap)
        self.tap = None
        self.source = None

    def _handle(self, proxy, event_type, event, refcon):
        if event_type in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
            Q.CGEventTapEnable(self.tap, True)  # macOS turns taps off when they are slow; turn it back on
            return event
        if Q.CGEventGetIntegerValueField(event, Q.kCGEventSourceUserData) == INJECTED:
            return event   # Cornet's own key: not a talk key, not Esc
        keycode = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode)
        role, flags_style = self.triggers.get(keycode, (None, None))
        if event_type == Q.kCGEventFlagsChanged and flags_style:
            # Option produces a flags change on both press and release; the flag tells which.
            is_down = bool(Q.CGEventGetFlags(event) & Q.kCGEventFlagMaskAlternate)
            if is_down and not self.down.get(keycode):
                self.down[keycode] = True
                self._pressed(role)
            elif not is_down and self.down.get(keycode):
                self.down[keycode] = False
                self._released(role)
        elif event_type == Q.kCGEventKeyDown:
            if keycode in self.triggers and not flags_style and not Q.CGEventGetIntegerValueField(event, AUTOREPEAT):
                self._pressed(role)
            elif keycode == ESCAPE_KEYCODE:
                self.down[keycode] = True
                self.on_escape()
            elif keycode == RETURN_KEYCODE and not Q.CGEventGetIntegerValueField(event, AUTOREPEAT):
                self.down[keycode] = True
                self.on_return()
        elif event_type == Q.kCGEventKeyUp:
            if keycode in self.triggers and not flags_style and role == "talk":
                self.down[keycode] = False
                self._released(role)
        return event  # listen-only: the event always continues to the focused app

    def _pressed(self, role: str) -> None:
        if role == "talk":
            self.on_talk_pressed()
        elif role == "request":
            self.on_request_pressed()

    def _released(self, role: str) -> None:
        if role == "talk":
            self.on_talk_released()
