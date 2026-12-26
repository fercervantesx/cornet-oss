"""Find words on the screenshot with Apple's Vision text recognition (built into macOS, runs on this Mac, no network).

A model that aims clicks by eye misses by tens of pixels; the position of a word read by OCR is exact. `find(jpeg, text)` returns
the boxes of the lines that contain `text`, as fractions of the picture (0..1, top-left origin).
"""

from __future__ import annotations

import Quartz
import Vision
from Foundation import NSData


def lines(jpeg: bytes) -> list[tuple[str, float, float, float, float]]:
    """Every recognised line: (text, left, top, right, bottom) as fractions of the picture."""
    data = NSData.dataWithBytes_length_(jpeg, len(jpeg))
    source = Quartz.CGImageSourceCreateWithData(data, None)
    image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None) if source else None
    if image is None:
        return []
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)   # button labels and file names are not sentences
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, None)
    ok, _error = handler.performRequests_error_([request], None)
    out = []
    for item in (request.results() if ok else None) or []:
        candidate = item.topCandidates_(1)
        if not candidate:
            continue
        box = item.boundingBox()   # origin bottom-left in Vision
        out.append((str(candidate[0].string()), box.origin.x, 1 - box.origin.y - box.size.height,
                    box.origin.x + box.size.width, 1 - box.origin.y))
    return out


def find(jpeg: bytes, text: str, limit: int = 8) -> list[tuple[str, float, float]]:
    """Lines containing `text` (ignoring case): (the line, centre x, centre y) as fractions, top-left origin."""
    needle = text.strip().lower()
    hits = [(line, (l + r) / 2, (t + b) / 2) for line, l, t, r, b in lines(jpeg) if needle and needle in line.lower()]
    return sorted(hits, key=lambda hit: (len(hit[0]), hit[2]))[:limit]   # the tightest match first: a button label over a paragraph


def text_at(jpeg: bytes, x: float, y: float, pad: float = 0.006) -> str:
    """The recognised line under a point (x, y as fractions of the picture), or an empty string."""
    for line, left, top, right, bottom in lines(jpeg):
        if left - pad <= x <= right + pad and top - pad <= y <= bottom + pad:
            return line
    return ""
