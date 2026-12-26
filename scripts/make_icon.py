"""Builds icon/Cornet.icns from icon/mark.png (the asterisk, on a transparent background): the mark centred on a black rounded square that
follows macOS's icon grid (a 824-point body in a 1024-point canvas). Run it after changing the mark:  .venv/bin/python scripts/make_icon.py"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BODY, RADIUS, MARK = 824, 185, 0.62   # the rounded square, its corner radius, and the mark's share of the body


def master() -> Image.Image:
    size, scale = 1024, 4   # drawn four times larger and shrunk, so the corners are smooth
    mask = Image.new("L", (size * scale, size * scale), 0)
    margin = (size - BODY) // 2 * scale
    ImageDraw.Draw(mask).rounded_rectangle((margin, margin, (size - (size - BODY) // 2) * scale, (size - (size - BODY) // 2) * scale), RADIUS * scale, fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(Image.new("RGBA", (size, size), (8, 8, 10, 255)), (0, 0), mask)
    mark = Image.open(ROOT / "icon/mark.png").convert("RGBA")
    side = int(BODY * MARK)
    mark = mark.resize((side, side), Image.LANCZOS)
    canvas.alpha_composite(mark, ((size - side) // 2, (size - side) // 2))
    return canvas


def main() -> None:
    image = master()
    image.save(ROOT / "icon/Cornet-1024.png")
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Cornet.iconset"
        iconset.mkdir()
        for base in (16, 32, 128, 256, 512):
            image.resize((base, base), Image.LANCZOS).save(iconset / f"icon_{base}x{base}.png")
            image.resize((base * 2, base * 2), Image.LANCZOS).save(iconset / f"icon_{base}x{base}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ROOT / "icon/Cornet.icns")], check=True)
    print("icon/Cornet.icns written")


if __name__ == "__main__":
    main()
