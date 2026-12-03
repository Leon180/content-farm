"""Overlay graphics for the edit pass. Every function returns an RGBA uint8 array.

Sizes are designed at 720p and scaled by ``height / 720``. Fonts: Noto Sans CJK
TC (Black/Bold/Medium) from ``~/Library/Fonts`` when installed, otherwise the
first system CJK font from ``drawtext.find_cjk_font``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from content_farm.assembly.drawtext import find_cjk_font

_NOTO_DIR = Path.home() / "Library" / "Fonts"
_EMOJI_FONT = Path("/System/Library/Fonts/Apple Color Emoji.ttc")
_EMOJI_NATIVE_SIZE = 160  # Apple Color Emoji only ships fixed bitmap sizes

PINK = (255, 70, 165)
ORANGE = (255, 175, 60)
CREAM = (250, 228, 175)
INK = (22, 22, 26)
GREY = (120, 120, 128)


@dataclass(frozen=True)
class Fonts:
    black: str
    bold: str
    medium: str


@lru_cache(maxsize=1)
def find_fonts() -> Fonts | None:
    noto = [_NOTO_DIR / f"NotoSansCJKtc-{w}.otf" for w in ("Black", "Bold", "Medium")]
    if all(p.is_file() for p in noto):
        return Fonts(*(str(p) for p in noto))
    fallback = find_cjk_font()
    return Fonts(fallback, fallback, fallback) if fallback else None


def _fonts() -> Fonts:
    fonts = find_fonts()
    if fonts is None:
        raise FileNotFoundError("no CJK font found for edit graphics")
    return fonts


def _font(path: str, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, max(8, round(size)))


def _text_width(font: ImageFont.FreeTypeFont, text: str) -> int:
    x0, _, x1, _ = font.getbbox(text)
    return x1 - x0


def _to_array(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGBA")).copy()


def _with_shadow(img: Image.Image, k: float, radius: float = 14, offset: float = 8) -> Image.Image:
    r, off = max(1, round(radius * k)), round(offset * k)
    pad = r * 2 + off
    canvas = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 255))
    shadow.putalpha(img.getchannel("A").point(lambda a: a * 170 // 255))
    canvas.paste(shadow, (pad + off, pad + off), shadow)
    canvas = canvas.filter(ImageFilter.GaussianBlur(r))
    canvas.alpha_composite(img, (pad, pad))
    return canvas


def gradient_title(text: str, *, height: int, max_width: int) -> np.ndarray:
    """Heavy pink→orange gradient text with a dark outline, shrunk to fit ``max_width``."""
    k = height / 720
    margin = round(20 * k)
    size = 150 * k
    font = _font(_fonts().black, size)
    while _text_width(font, text) + margin * 6 > max_width and size > 24:
        size *= 0.92
        font = _font(_fonts().black, size)
    x0, y0, x1, y1 = font.getbbox(text)
    w, h = x1 - x0 + margin * 2, y1 - y0 + margin * 2
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((margin - x0, margin - y0), text, font=font, fill=255)
    ramp = np.linspace(0, 1, w)[None, :, None]
    grad = (np.array(PINK) * (1 - ramp) + np.array(ORANGE) * ramp).repeat(h, axis=0)
    fill = Image.fromarray(grad.astype(np.uint8)).convert("RGBA")
    fill.putalpha(mask)
    outline = Image.new("RGBA", (w, h), (*INK, 0))
    outline.putalpha(mask.filter(ImageFilter.MaxFilter(_odd(9 * k))))
    outline.alpha_composite(fill)
    return _to_array(_with_shadow(outline, k))


def _odd(x: float) -> int:
    n = max(3, round(x))
    return n if n % 2 else n + 1


def _card(w: int, h: int, k: float) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=round(28 * k), fill=(255, 255, 255, 255))
    draw.rounded_rectangle((0, 0, round(14 * k), h - 1), radius=round(7 * k), fill=(*PINK, 255))
    return card, draw


def stat_card(label: str, value: str, sub: str, *, height: int) -> np.ndarray:
    """White card: small grey label, big value, optional pink sub line. Widens to fit."""
    k = height / 720
    f = _fonts()
    label_font, value_font, sub_font = _font(f.medium, 30 * k), _font(f.black, 96 * k), _font(f.bold, 32 * k)
    content = max(_text_width(label_font, label), _text_width(value_font, value), _text_width(sub_font, sub))
    w = max(round(620 * k), content + round(100 * k))
    h = round((300 if sub else 236) * k)
    card, draw = _card(w, h, k)
    draw.text((50 * k, 36 * k), label, font=label_font, fill=GREY)
    draw.text((48 * k, 86 * k), value, font=value_font, fill=INK)
    if sub:
        draw.text((50 * k, 222 * k), sub, font=sub_font, fill=PINK)
    return _to_array(_with_shadow(card, k))


def duo_card(
    label: str, left: tuple[str, str], right: tuple[str, str], *, height: int,
) -> np.ndarray:
    """White card with two columns, each a headline over a caption."""
    k = height / 720
    f = _fonts()
    label_font, head_font, cap_font = _font(f.medium, 30 * k), _font(f.black, 70 * k), _font(f.bold, 40 * k)
    col_w = max(
        round(270 * k),
        *(_text_width(head_font, s[0]) for s in (left, right)),
        *(_text_width(cap_font, s[1]) for s in (left, right)),
    )
    gap = round(60 * k)
    x_left = round(50 * k)
    w = x_left * 2 + col_w * 2 + gap
    card, draw = _card(w, round(320 * k), k)
    draw.text((x_left, 30 * k), label, font=label_font, fill=GREY)
    for x, (head, caption), color in ((x_left, left, PINK), (x_left + col_w + gap, right, ORANGE)):
        draw.rounded_rectangle((x, 100 * k, x + col_w, 108 * k), radius=round(4 * k), fill=(*color, 255))
        draw.text((x, 122 * k), head, font=head_font, fill=INK)
        draw.text((x, 222 * k), caption, font=cap_font, fill=(90, 90, 98))
    return _to_array(_with_shadow(card, k))


def label_tag(text: str, *, height: int, angle: float = -3.0) -> np.ndarray:
    """Cream pill with heavy dark text, slightly tilted."""
    k = height / 720
    font = _font(_fonts().black, 40 * k)
    x0, y0, x1, y1 = font.getbbox(text)
    pad_x, pad_y = round(28 * k), round(15 * k)
    w, h = x1 - x0 + pad_x * 2, y1 - y0 + pad_y * 2
    tag = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tag)
    draw.rounded_rectangle(
        (0, 0, w - 1, h - 1), radius=h // 2, fill=(*CREAM, 255), outline=(*INK, 255), width=max(2, round(4 * k)),
    )
    draw.text((pad_x - x0, pad_y - y0), text, font=font, fill=INK)
    tag = tag.rotate(angle, expand=True, resample=Image.BICUBIC)
    return _to_array(_with_shadow(tag, k, radius=8, offset=5))


def emoji_sticker(char: str, *, height: int) -> np.ndarray:
    """Colour emoji with a thick white die-cut border, about 220 px tall at 720p."""
    k = height / 720
    img = _render_emoji(char)
    pad = 18
    canvas = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
    canvas.paste(img, (pad, pad), img)
    white = Image.new("RGBA", canvas.size, (255, 255, 255, 255))
    white.putalpha(canvas.getchannel("A").filter(ImageFilter.MaxFilter(17)))
    white.alpha_composite(canvas)
    scale = 220 * k / max(white.size)
    white = white.resize((max(1, round(white.width * scale)), max(1, round(white.height * scale))), Image.LANCZOS)
    return _to_array(_with_shadow(white, k, radius=8, offset=5))


def _render_emoji(char: str) -> Image.Image:
    side = _EMOJI_NATIVE_SIZE + 60
    img = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if _EMOJI_FONT.is_file():
        font = ImageFont.truetype(str(_EMOJI_FONT), _EMOJI_NATIVE_SIZE)
        draw.text((30, 30), char, font=font, embedded_color=True)
    else:
        draw.text((30, 30), char, font=_font(_fonts().black, 140), fill=INK)
    box = img.getbbox()
    if box is None:
        raise ValueError(f"emoji {char!r} rendered empty")
    return img.crop(box)
