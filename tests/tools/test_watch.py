import io

from PIL import Image

from cornet.tools import ocr, watch


def jpeg(shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (320, 200), (shade, shade, shade)).save(out, "JPEG")
    return out.getvalue()


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_it_returns_when_the_words_appear_and_only_then(monkeypatch):
    clock, looks = Clock(), []
    monkeypatch.setattr(ocr, "find", lambda image, text, limit=1: [("Download", 0.5, 0.5)] if len(looks) >= 3 else [])
    result = watch.watch(lambda: looks.append(1) or jpeg(10), text="Download", sleep=clock.sleep, clock=clock)
    assert result.startswith("done after 6 s") and "Download" in result and len(looks) == 3


def test_it_waits_for_words_to_go_and_gives_up_at_the_time_limit(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(ocr, "find", lambda image, text, limit=1: [("Generating", 0.5, 0.5)])   # never goes
    result = watch.watch(lambda: jpeg(10), text="Generating", gone=True, seconds=20, sleep=clock.sleep, clock=clock)
    assert result.startswith("not done after 20 s") and "still on the screen" in result and "decide" in result


def test_it_returns_when_the_screen_stops_changing(monkeypatch):
    clock, frames = Clock(), iter([jpeg(10), jpeg(200), jpeg(10), jpeg(10), jpeg(10), jpeg(10), jpeg(10), jpeg(10)])
    result = watch.watch(lambda: next(frames), still=True, seconds=60, sleep=clock.sleep, clock=clock)
    assert "stopped changing" in result and clock.now >= 12   # the changes at the start do not count, the quiet that follows does


def test_esc_ends_the_wait():
    assert watch.watch(lambda: jpeg(10), text="x", stopped=lambda: True).startswith("stopped")
