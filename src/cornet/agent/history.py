"""The conversation as the model sees it: one round's message, and old screenshots and control lists dropped from the history."""



IDLE_RESET = 1800  # seconds of silence before the conversation starts again (the card keeps the same window)


def build_message(image: bytes | None, overview: bytes | None, text: str) -> list:
    """What goes to the model for one round: the screenshot (none when the person sent the request as text only), a second small picture
    when there is one (the whole screen beside a crop), and the words."""
    return ([{"image": {"format": "jpeg", "source": {"bytes": image}}}] if image else []) \
        + ([{"image": {"format": "jpeg", "source": {"bytes": overview}}}] if overview else []) + [{"text": text}]


CONTROLS_MARK = "\n\nControls of the front app, for press_control and type_into"


def strip_old_images(messages: list) -> None:
    # Keep the text history, drop earlier screenshots and earlier lists of controls so the context stays small: a reference only
    # works for the snapshot that listed it, so an old list is dead weight (it was most of every call's input).
    for message in messages:
        for i, block in enumerate(message.get("content", [])):
            if "image" in block:
                message["content"][i] = {"text": "[earlier screenshot omitted]"}
            elif isinstance(block.get("text"), str) and CONTROLS_MARK in block["text"]:
                message["content"][i] = {"text": block["text"].split(CONTROLS_MARK, 1)[0] + "\n[earlier list of controls omitted]"}


def is_idle(last: float, now: float) -> bool:
    return last > 0 and now - last > IDLE_RESET
