"""Objects every part of the loop shares, made once per process: INTERRUPT (Esc: stop speaking and acting) and DESK (the
accessibility tool, shared so the names it gave controls persist)."""

import threading

from cornet.tools.desktop import Desktop


DESK = Desktop()   # reads and operates apps through their accessibility trees (agent-desktop); shared so its names persist
INTERRUPT = threading.Event()  # set by Esc to stop speech and the current action sequence
