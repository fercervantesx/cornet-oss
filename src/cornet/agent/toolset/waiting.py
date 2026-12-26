"""The tool that waits for something to finish on the screen, so the model is not called while nothing happens."""

from strands import tool

from cornet.agent import exclusions
from cornet.tools import watch


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def wait_until(text: str = "", gone: bool = False, still: bool = False, seconds: int = 60) -> str:
        """Wait for something slow to finish (an image or a file being made, a download, an upload, an install, a page loading) without using
        any model calls: the screen is checked every few seconds and you are called back when it is done or the time is up. text: words that
        will show when it is done (a button such as "Download"), or with gone=true words that disappear when it is done ("Generating"). still=true:
        done when the screen stops changing. seconds: how long to wait, at most 180. Say first, in a few words, what you are waiting for. When it
        returns "not done", decide: wait again, look at the screen, or tell the person what is taking so long."""
        if cornet.screen is None:
            return "the screen cannot be watched here"
        if not (text.strip() or still):
            return "say what to wait for: words that will appear or disappear, or still=true"
        try:
            return watch.watch(cornet.screen, text.strip(), gone, still, seconds, lambda: cornet.stopped() or bool(cornet.steer_inbox), progress=cornet.activity_fn)
        except exclusions.AppShowing as hidden:
            return exclusions.REFUSE_LOOK.format(hidden.app)

    return [wait_until]
