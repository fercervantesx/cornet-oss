"""Cornet's typefaces: Geist Serif for display text (titles, the wordmark) and Geist Sans for everything small.

Geist Serif is a high-contrast display face with a single Regular weight, so it is kept for large text; at body size its
hairlines get hard to read and bold would be faked. Geist Sans has the same metrics and is made to sit beside it.
Both are SIL Open Font License 1.1 (Vercel); fonts/OFL.txt travels with them. Set ALL_SERIF to use the serif everywhere.
If the files cannot be loaded, the system font is used and nothing else changes.
"""

from __future__ import annotations

from cornet.paths import ROOT

from AppKit import NSFont
from CoreText import CTFontManagerRegisterFontsForURL, kCTFontManagerScopeProcess
from Foundation import NSURL

ALL_SERIF = False

FILES = ("GeistSerif-Regular.ttf", "Geist-Regular.ttf", "Geist-Medium.ttf", "Geist-SemiBold.ttf")
SANS = {"regular": "Geist-Regular", "medium": "Geist-Medium", "semibold": "Geist-SemiBold"}
SERIF = "GeistSerif-Regular"

_registered = False


def register() -> None:
    """Makes the bundled fonts available to this process only (nothing is installed on the Mac). Safe to call again."""
    global _registered
    if _registered:
        return
    _registered = True
    for name in FILES:
        path = ROOT / "fonts" / name
        if path.exists():
            CTFontManagerRegisterFontsForURL(NSURL.fileURLWithPath_(str(path)), kCTFontManagerScopeProcess, None)


def _font(postscript: str, size: float, fallback_weight: float):
    register()
    return NSFont.fontWithName_size_(postscript, size) or NSFont.systemFontOfSize_weight_(size, fallback_weight)


def serif(size: float):
    return _font(SERIF, size, 0.0)


def sans(size: float, weight: str = "regular"):
    if ALL_SERIF:
        return serif(size)
    return _font(SANS[weight], size, {"regular": 0.0, "medium": 0.23, "semibold": 0.3}[weight])
