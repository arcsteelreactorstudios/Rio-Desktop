"""Draw RioFlow's arc-reactor logo (desktop/web/rio.svg) as packaging/rio.ico for the EXE and installer."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024                     # drawn at 1024 px (16x the 64-unit SVG), then scaled down to each icon size
K = S / 64
CYAN = (76, 201, 240)


def ring_arcs(d: ImageDraw.ImageDraw):
    r, w = 21 * K, 5 * K
    box = [32 * K - r, 32 * K - r, 32 * K + r, 32 * K + r]
    # the SVG's five segments, as angles clockwise from 3 o'clock; the last one is dimmer
    for a0, a1, alpha in [(-90, -30, 255), (-15.4, 41.7, 255), (57.4, 122.6, 255), (138.3, 195.4, 255), (210, 270, 140)]:
        col = CYAN + (alpha,)
        d.arc(box, a0, a1, fill=col, width=int(w))
        for a in (a0, a1):                                   # round caps
            x = 32 * K + (r - w / 2) * math.cos(math.radians(a))
            y = 32 * K + (r - w / 2) * math.sin(math.radians(a))
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=col)


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(14 * K), fill=(16, 20, 24, 255))
    d.ellipse([5 * K, 5 * K, 59 * K, 59 * K], outline=CYAN + (90,), width=int(3 * K))
    ring_arcs(d)
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))           # the core: a soft cyan glow under a white centre
    g = ImageDraw.Draw(glow)
    g.ellipse([20 * K, 20 * K, 44 * K, 44 * K], fill=(127, 227, 255, 230))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(4 * K)))
    d = ImageDraw.Draw(img)
    d.ellipse([26 * K, 26 * K, 38 * K, 38 * K], fill=(244, 254, 255, 255))
    return img


if __name__ == "__main__":
    out = Path(__file__).with_name("rio.ico")
    big = draw()
    big.resize((256, 256), Image.LANCZOS).save(out, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    big.resize((256, 256), Image.LANCZOS).save(out.with_name("rio.png"))
    print(out)
