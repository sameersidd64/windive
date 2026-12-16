"""Draws the app and tray icons: the orb, a smoked ball half full of lit water."""

import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "assets"


def ramp(n: int, stops: list[tuple[float, tuple[int, int, int]]]) -> Image.Image:
    im = Image.new("RGB", (1, n))
    for y in range(n):
        t = y / (n - 1)
        for (a, ca), (b, cb) in zip(stops, stops[1:]):
            if a <= t <= b:
                k = (t - a) / (b - a)
                im.putpixel((0, y), tuple(round(p + (q - p) * k) for p, q in zip(ca, cb)))
                break
    return im.resize((n, n))


def orb(size: int, active: bool = False) -> Image.Image:
    n = size * 4
    small = size < 40
    body = ramp(n, [(0, (72, 82, 87)), (0.4, (20, 25, 28)), (1, (10, 14, 16))])
    water = ramp(n, [(0, (233, 255, 250)), (0.5, (233, 255, 250)), (0.6, (156, 233, 220)), (0.8, (63, 154, 148)), (1, (30, 96, 98))])
    height = 0.02 if small else 0.085
    edge = [(x, n * (0.52 + height * math.sin(x / n * 6.6 - 0.5))) for x in range(0, n + 1, 4)]
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).polygon([*edge, (n, n), (0, n)], fill=255)
    body.paste(water, mask=mask)
    draw = ImageDraw.Draw(body)
    draw.line(edge, fill=(255, 255, 255), width=max(4, n // 26))
    if not small:
        shine = Image.new("L", (n, n), 0)
        ImageDraw.Draw(shine).ellipse((n * 0.2, -n * 0.22, n * 0.8, n * 0.2), fill=150)
        body.paste((255, 255, 255), mask=shine.filter(ImageFilter.GaussianBlur(n * 0.06)))
    ball = Image.new("L", (n, n), 0)
    ImageDraw.Draw(ball).ellipse((2, 2, n - 3, n - 3), fill=255)
    out = Image.new("RGBA", (n, n))
    out.paste(body, mask=ball)
    rim = Image.new("L", (n, n), 0)
    ImageDraw.Draw(rim).ellipse((2, 2, n - 3, n - 3), outline=235 if small else 130, width=max(4, n // (14 if small else 70)))
    out.paste((215, 232, 232, 255), mask=ImageChops.multiply(rim, ball))
    if active:
        r = n * 0.42
        ImageDraw.Draw(out).ellipse((n - r, n - r, n - 1, n - 1), fill=(134, 224, 211, 255), outline=(18, 23, 26, 255), width=n // 14)
    return out.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    orb(512).save(OUT / "icon.png")
    orb(256).save(OUT / "icon.ico", sizes=[(s, s) for s in sizes], append_images=[orb(s) for s in sizes[:-1]])
    for name, active in (("tray", False), ("tray-active", True)):
        for scale, size in (("", 16), ("@1.25x", 20), ("@1.5x", 24), ("@2x", 32)):
            orb(size, active).save(OUT / f"{name}{scale}.png")
    sys.exit(0)
