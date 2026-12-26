from PIL import Image

from cornet.tools import pointer_trail
from cornet.tools import spatial


def test_marks_land_on_the_resting_places_in_pixels_of_the_crop():
    crop = Image.new("RGB", (1000, 600), (30, 30, 30))
    rest = [(0.0, 300.0, 200.0)] + [(0.05 * i, 300.0, 200.0) for i in range(1, 12)]           # rested at (300, 200) points
    travel = [(0.6 + 0.03 * i, 300.0 + 40 * i, 200.0) for i in range(1, 8)]
    samples = rest + travel
    out = spatial.annotate(crop, samples, rect=(100.0, 50.0, 500.0, 300.0), origin=(0.0, 0.0), scale=2.0)
    assert out.size == crop.size
    assert out.getpixel((400, 300)) != (30, 30, 30)       # (300-100)*2, (200-50)*2: the first disc, drawn there
    assert out.getpixel((900, 550)) == (30, 30, 30)       # far from the path: untouched


def test_the_overview_shows_the_whole_screen_small_with_the_crop_outlined():
    import io
    full = Image.new("RGB", (2560, 1440), (10, 10, 10))
    data = spatial.overview(full, (800.0, 400.0, 600.0, 400.0), (2560.0, 1440.0), [(0, 900.0, 500.0), (0.1, 1200.0, 700.0)], (0.0, 0.0))
    picture = Image.open(io.BytesIO(data))
    assert max(picture.size) == spatial.OVERVIEW_EDGE and picture.size[0] / picture.size[1] > 1.7


def test_the_note_says_what_the_crop_is_and_how_the_marks_read():
    assert "numbered discs 1 to 2" in spatial.note(2) and "whole screen" in spatial.note(0) and "discs" not in spatial.note(0)
