"""The picture for a request that was spoken while pointing: a crop of the screen around where the pointer went, with the places it rested
numbered and its path drawn, plus a small picture of the whole screen with the crop outlined (so the model never takes the crop for the
whole screen). The crop is captured like a framed region (cornet.capture_region), so every coordinate the model gives is mapped back by the
same code. See pointer_trail.py for what counts as pointing."""

from __future__ import annotations

from PIL import Image, ImageDraw

from cornet.tools import pointer_trail

ACCENT = (64, 140, 255)
OVERVIEW_EDGE = 640


def mark(image: Image.Image, points: list[tuple[float, float]], rest: list[tuple[float, float]], scale: float) -> Image.Image:
    """The path as a thin line and the resting places as numbered discs. `points` and `rest` are in pixels of `image`."""
    drawn = image.convert("RGB")
    pen = ImageDraw.Draw(drawn)
    if len(points) >= 2:
        pen.line(points, fill=ACCENT, width=max(2, round(2 * scale)), joint="curve")
    radius = max(11, round(13 * scale))
    for number, (x, y) in enumerate(rest, start=1):
        pen.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ACCENT, outline=(255, 255, 255), width=2)
        pen.text((x - radius * 0.28, y - radius * 0.55), str(number), fill=(255, 255, 255))
    return drawn


def annotate(crop: Image.Image, samples, rect: tuple[float, float, float, float], origin: tuple[float, float], scale: float) -> Image.Image:
    """`rect` is the crop in points relative to its display, `origin` the display's top-left in global points, `scale` pixels per point."""
    def to_pixels(x: float, y: float) -> tuple[float, float]:
        return (x - origin[0] - rect[0]) * scale, (y - origin[1] - rect[1]) * scale
    path = [to_pixels(s[1], s[2]) for s in samples]
    rest = [to_pixels(x, y) for x, y, _ in pointer_trail.dwells(samples)]
    return mark(crop, path, rest, scale)


def overview(full: Image.Image, rect: tuple[float, float, float, float], screen: tuple[float, float], samples, origin: tuple[float, float]) -> bytes:
    """The whole screen, small, with the crop outlined and the path on it."""
    import io
    small = full.convert("RGB")
    small.thumbnail((OVERVIEW_EDGE, OVERVIEW_EDGE))
    k = small.width / screen[0]
    pen = ImageDraw.Draw(small)
    pen.rectangle((rect[0] * k, rect[1] * k, (rect[0] + rect[2]) * k, (rect[1] + rect[3]) * k), outline=ACCENT, width=3)
    pen.line([((s[1] - origin[0]) * k, (s[2] - origin[1]) * k) for s in samples], fill=ACCENT, width=1)
    out = io.BytesIO()
    small.save(out, format="JPEG", quality=80)
    return out.getvalue()


def note(marks: int) -> str:
    return ("The user spoke while moving the pointer over the screen. The first picture is a crop of the screen around where it went; the line is its "
            "path" + (f" and the numbered discs 1 to {marks} are the places it rested, in order (\"this\" and \"that\" mean those places)" if marks else "")
            + ". The second, small picture is the whole screen with that crop outlined, so you know what the crop leaves out. Your coordinates are for "
            "the first picture.")
