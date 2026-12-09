"""Generate the MovieLoad PWA icons (any + maskable) into frontend/public/icons."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

GOLD_LIGHT = (243, 228, 195)
GOLD = (214, 174, 99)
GOLD_DEEP = (124, 90, 46)
INK = (10, 10, 10)


def make(size: int, maskable: bool = False) -> Image.Image:
    scale = 4
    s = size * scale
    img = Image.new("RGB", (s, s), GOLD)
    px = img.load()
    for y in range(s):
        for x in range(s):
            t = (x + y) / (2 * (s - 1))
            if t < 0.5:
                a = t * 2
                color = tuple(int(GOLD_LIGHT[i] * (1 - a) + GOLD[i] * a) for i in range(3))
            else:
                a = (t - 0.5) * 2
                color = tuple(int(GOLD[i] * (1 - a) + GOLD_DEEP[i] * a) for i in range(3))
            px[x, y] = color

    draw = ImageDraw.Draw(img)
    pad = int(s * (0.18 if maskable else 0.06))
    corner = int((s - 2 * pad) * 0.22)
    draw.rounded_rectangle([pad, pad, s - pad, s - pad], radius=corner, fill=INK)

    w = s - 2 * pad
    h = s - 2 * pad
    left = pad + int(w * 0.30)
    right = pad + int(w * 0.72)
    top = pad + int(h * 0.28)
    bottom = pad + int(h * 0.72)
    mid = pad + int(h * 0.50)
    draw.polygon([(left, top), (left, bottom), (right, mid)], fill=GOLD)

    # Small sparkle, kept inside the maskable safe zone.
    sx = pad + int(w * 0.78)
    sy = pad + int(h * 0.22)
    r = max(2, int(s * 0.018))
    draw.polygon(
        [(sx, sy - r), (sx + r // 3, sy - r // 3), (sx + r, sy),
         (sx + r // 3, sy + r // 3), (sx, sy + r),
         (sx - r // 3, sy + r // 3), (sx - r, sy), (sx - r // 3, sy - r // 3)],
        fill=(255, 255, 255),
    )
    return img.resize((size, size), Image.LANCZOS)


for target, mask in (
    ("icon-192.png", False),
    ("icon-512.png", False),
    ("icon-maskable-192.png", True),
    ("icon-maskable-512.png", True),
):
    size = 512 if "512" in target else 192
    make(size, mask).save(OUT / target)
    print(OUT / target)
