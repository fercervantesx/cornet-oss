"""The answer card and the typed flow: import AskOverlay from here.

The class itself (its state, picking a region, the typed request) is in core.py. The conversation, the progress shown while
Cornet works and the card's layout are added to the class by conversation.py, progress.py, preview.py and layout.py, as Objective-C
categories (objc.Category), so the card's button actions stay real Objective-C methods. Those modules must be imported before a
card is shown: this module imports them all.
"""

from cornet.app.card import conversation, files, layout, preview, progress  # noqa: F401 (each one adds its methods to AskOverlay)
from cornet.app.card.core import AskOverlay

__all__ = ["AskOverlay"]
