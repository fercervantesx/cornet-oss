"""Whether the Mac is locked. Nothing may be typed or clicked then: a key sent to a locked Mac can land in the login window's password field."""


def screen_locked() -> bool:
    """True when the login session reports a locked screen (False when it cannot be read)."""
    try:
        import Quartz
        session = Quartz.CGSessionCopyCurrentDictionary()
        return bool(session and session.get("CGSSessionScreenIsLocked"))
    except Exception:
        return False


def idle_seconds() -> float:
    """Seconds since the person last touched the keyboard, mouse or trackpad (large when it cannot be read: nothing is then held back)."""
    try:
        import Quartz
        return float(Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateCombinedSessionState, Quartz.kCGAnyInputEventType))
    except Exception:
        return 1e9
