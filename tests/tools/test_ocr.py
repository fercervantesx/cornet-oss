import io
from PIL import Image, ImageDraw, ImageFont


def test_a_word_is_found_where_it_was_drawn():
    from cornet.tools import ocr
    img = Image.new("RGB", (800, 400), "white")
    ImageDraw.Draw(img).text((560, 300), "Save", fill="black", font=ImageFont.load_default(size=40))
    buf = io.BytesIO(); img.save(buf, format="JPEG")
    (line, x, y), = ocr.find(buf.getvalue(), "save")
    assert line == "Save" and 0.7 < x < 0.85 and 0.75 < y < 0.9
    assert ocr.find(buf.getvalue(), "Cancel") == []
