"""Where Jev questions go: to TypeSafe, with the person's own key from the Keychain (account "typesafe"). Without a key nothing is asked and
the rule-based checks decide."""

from __future__ import annotations

import base64
import io
import json
import time
import urllib.request
from typing import Callable

TYPESAFE_URL = "https://api.typesafe.ai/v1/systemone"
FRESH = 30.0   # seconds a credential is reused: reading the Keychain for every question would cost more than the question


_cache: list = []   # [when, key] of the last read


def credential(typesafe_key: Callable[[], str | None], now: Callable[[], float] = time.monotonic) -> str | None:
    """The person's own TypeSafe key (Keychain account "typesafe"), or None: the rules decide then."""
    if _cache and now() - _cache[0] < FRESH:
        return _cache[1]
    found = typesafe_key() or None
    _cache[:] = [now(), found]
    return found


def forget() -> None:
    _cache.clear()


IMAGE_WIDTH = 1024   # a screenshot sent with a question is shrunk to this width: Jev is priced per input token and the decision does not need more


def attach(body: dict, jpeg: bytes | None) -> dict:
    """Adds the screen to a question as `state.screen` plus an image asset, so the instructions can say "as `screen` shows". Without a picture the
    question is unchanged. Callers pass None when an excluded app is showing or no screenshot could be taken."""
    if not jpeg:
        return body
    from PIL import Image
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    if image.width > IMAGE_WIDTH:
        image = image.resize((IMAGE_WIDTH, round(image.height * IMAGE_WIDTH / image.width)))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=70)
    body["state"]["screen"] = "screen-1"
    body["assets"] = {"screen-1": {"type": "image", "format": "jpg", "data_base64": base64.b64encode(out.getvalue()).decode()}}
    return body


def post(body: dict, key, url: str, timeout: float) -> dict:
    """The answers to one question body. Images need TypeSafe's `TypeSafe-Danger-Zone-Images: true` header (docs.typesafe.ai/images: images are "dreamer-ready", not yet production-grade, and the format and accuracy can change), so it is sent only with one."""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", **({"TypeSafe-Danger-Zone-Images": "true"} if body.get("assets") else {})}
    with urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), headers), timeout=timeout) as reply:
        return json.load(reply)["answers"]
