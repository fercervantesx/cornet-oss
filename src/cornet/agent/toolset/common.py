"""Small helpers the tools share: reading the coordinates and references models send, which links may be opened."""

import re
from cornet.agent import exclusions


def coords(x, y) -> tuple[int, int]:
    # The model sometimes sends "874, 62" or [874, 62] as x: accept that form too.
    if isinstance(x, (str, list)):
        nums = re.findall(r"-?\d+(?:\.\d+)?", str(x))
        if len(nums) >= 2:
            return round(float(nums[0])), round(float(nums[1]))
    return round(float(x)), round(float(y))


OPEN_SCHEMES = ("http://", "https://", "x-apple.systempreferences:")


def allowed_url(url: str) -> bool:
    """Other schemes start other programs (tel:, facetime:, a chat app's own link...): not opened without being asked for by name."""
    return url.strip().lower().startswith(OPEN_SCHEMES) and "\n" not in url


def qualified(ref: str) -> str:
    """A reference as the accessibility tool wants it: with its leading @ (models often drop it)."""
    ref = ref.strip()
    return ref if not ref or ref.startswith("@") else "@" + ref


def no_browser(cornet) -> str | None:
    return "browser tools are not available here: use the screen and the app's controls" if cornet.browser_fn is None else None


def excluded_app(cornet, app: str = "") -> str | None:
    """The refusal when the app named (or, with no name, the one in front) is excluded in Settings > Privacy."""
    name = app or cornet.front_app() or ""
    return exclusions.REFUSE_APP.format(name) if exclusions.blocked(name) else None


def unavailable(cornet) -> str | None:
    if cornet.desk is None or not cornet.desk.available():
        return "accessibility tools are not available on this Mac: use the screenshot, point and click"
    return None
