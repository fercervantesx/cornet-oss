"""Where the pointer went while the person talked (spatial context): a request that says "this" or "here" can then be answered from a
picture of that part of the screen. Pure functions on samples (seconds, x, y in screen points, top-left origin); the overlay records the
samples (draw_overlay.py) and loop/request.py uses the result. Only a pointer that really moved counts: a cursor left resting somewhere says
nothing, and the request stays a full-screen one."""

from __future__ import annotations

import math

MIN_PATH = 150.0        # points the pointer must travel while the key is held before the trail counts at all
MIN_REACH = 80.0        # and it must get at least this far from where it started
DWELL_SECONDS = 0.35    # resting this long in one spot is a mark ("this one")
DWELL_RADIUS = 40.0
MARGIN = 90.0           # around the marks, in points
MIN_BOX = (520.0, 340.0)
WHOLE_SCREEN_SHARE = 0.7   # a box this much of the screen is not worth cropping to

Sample = tuple[float, float, float]   # (seconds, x, y)


def path_length(samples: list[Sample]) -> float:
    return sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(samples, samples[1:]))


def moved(samples: list[Sample]) -> bool:
    """The pointer was really moved around: far enough in total, and away from where it began."""
    if len(samples) < 3:
        return False
    first = samples[0]
    reach = max(math.hypot(s[1] - first[1], s[2] - first[2]) for s in samples)
    return path_length(samples) >= MIN_PATH and reach >= MIN_REACH


def dwells(samples: list[Sample]) -> list[tuple[float, float, float]]:
    """Where the pointer rested, in the order it did: (x, y, seconds). A resting place is a run of samples that stays within
    DWELL_RADIUS of where the run began for at least DWELL_SECONDS."""
    found: list[tuple[float, float, float]] = []
    i = 0
    while i < len(samples):
        t0, x0, y0 = samples[i]
        j = i
        while j + 1 < len(samples) and math.hypot(samples[j + 1][1] - x0, samples[j + 1][2] - y0) <= DWELL_RADIUS:
            j += 1
        if samples[j][0] - t0 >= DWELL_SECONDS:
            run = samples[i:j + 1]
            found.append((sum(s[1] for s in run) / len(run), sum(s[2] for s in run) / len(run), samples[j][0] - t0))
            i = j + 1
        else:
            i += 1
    return found


def box(samples: list[Sample], screen: tuple[float, float], origin: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float, float, float] | None:
    """The part of the display to show: around the whole path, with a margin and a sensible minimum size, as (x, y, w, h) in points
    relative to the display. None when it would be most of the screen anyway."""
    xs, ys = [s[1] - origin[0] for s in samples], [s[2] - origin[1] for s in samples]
    x0, x1, y0, y1 = min(xs) - MARGIN, max(xs) + MARGIN, min(ys) - MARGIN, max(ys) + MARGIN
    w, h = max(x1 - x0, MIN_BOX[0]), max(y1 - y0, MIN_BOX[1])
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = min(w, screen[0]), min(h, screen[1])
    x, y = min(max(cx - w / 2, 0.0), screen[0] - w), min(max(cy - h / 2, 0.0), screen[1] - h)
    if w * h >= WHOLE_SCREEN_SHARE * screen[0] * screen[1]:
        return None
    return round(x), round(y), round(w), round(h)

