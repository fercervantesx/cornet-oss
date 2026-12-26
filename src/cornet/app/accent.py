"""The accent colour: the colour of the buddy dot and of the trail it leaves (Settings > General). Kept as a hex string in the settings."""

from __future__ import annotations

DEFAULT_HEX = "#408CFF"
current: tuple[float, float, float] = (0x40 / 255, 0x8C / 255, 0xFF / 255)
_listeners: list = []


def parse(text: str) -> tuple[float, float, float]:
    """(r, g, b) from "#RRGGBB"; the default for anything else."""
    try:
        value = str(text).strip().lstrip("#")
        if len(value) != 6:
            raise ValueError
        return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))   # type: ignore[return-value]
    except ValueError:
        return parse(DEFAULT_HEX) if text != DEFAULT_HEX else current


def to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, c)) * 255):02X}" for c in rgb)


def listen(callback) -> None:
    """Call `callback(rgb)` whenever the accent changes, and once now with the current one."""
    _listeners.append(callback)
    callback(current)


def apply(settings: dict) -> None:
    global current
    rgb = parse(settings.get("accent", DEFAULT_HEX))
    if rgb != current:
        current = rgb
        for callback in list(_listeners):
            callback(rgb)
