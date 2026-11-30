"""A small image captcha so scripts can't trigger paid analyses.

Drawn with Pillow, which ships with Streamlit, so there is nothing extra to install and
no outside service. It stops casual bots. The run limits in app.py are the real spend cap.
"""
from __future__ import annotations

import io
import random

from PIL import Image, ImageDraw, ImageFont

_rng = random.SystemRandom()
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I look-alikes
INK = [(20, 33, 61), (37, 125, 224), (74, 85, 104)]


def new_code(n: int = 5) -> str:
    return "".join(_rng.choice(ALPHABET) for _ in range(n))


def captcha_png(code: str) -> bytes:
    """Each letter is drawn on its own tile, rotated, then pasted with jitter. Lines and dots add noise."""
    w, h = 60 + 40 * len(code), 84
    img = Image.new("RGB", (w, h), (246, 248, 251))
    font = ImageFont.load_default(size=44)
    for i, ch in enumerate(code):
        tile = Image.new("RGBA", (60, 64), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((12, 4), ch, font=font, fill=_rng.choice(INK) + (255,))
        tile = tile.rotate(_rng.uniform(-25, 25), expand=True, resample=Image.BICUBIC)
        img.paste(tile, (10 + i * 40 + _rng.randint(-3, 3), _rng.randint(0, 10)), tile)
    draw = ImageDraw.Draw(img)
    for _ in range(5):
        draw.line([(_rng.randint(0, w), _rng.randint(0, h)), (_rng.randint(0, w), _rng.randint(0, h))],
                  fill=_rng.choice(INK), width=2)
    for _ in range(150):
        draw.point((_rng.randint(0, w - 1), _rng.randint(0, h - 1)), fill=_rng.choice(INK))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
