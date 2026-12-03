"""Per-frame image operations for the edit pass (numpy + Pillow, RGB uint8 frames).

Every function returns a new array; inputs are never modified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

POP_S = 0.22          # pop-in scale animation length
FADE_IN_S = 0.08      # overlay alpha ramp
SLIDE_S = 0.25        # tag slide-in length
SLIDE_FROM = -0.55    # tag slide start offset, share of frame width
BOB_AMPLITUDE = 6 / 720
BOB_HZ = 1.2


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def ease_out_back(x: float) -> float:
    c1 = 1.70158
    return 1 + (c1 + 1) * (x - 1) ** 3 + c1 * (x - 1) ** 2


def ease_out_cubic(x: float) -> float:
    return 1 - (1 - x) ** 3


@dataclass(frozen=True)
class OverlayState:
    """Scale, opacity and offset of an overlay. ``dx``/``dy`` are shares of frame width/height."""

    scale: float
    alpha: float
    dx: float
    dy: float


def overlay_state(anim: str, t: float) -> OverlayState:
    """State of an overlay ``t`` seconds after it appears."""
    if anim == "slide":
        offset = (1 - ease_out_cubic(clamp01(t / SLIDE_S))) * SLIDE_FROM
        return OverlayState(1.0, clamp01(t / 0.1), offset, 0.0)
    if anim not in ("pop", "pop_bob"):
        raise ValueError(f"unknown overlay animation {anim!r}")
    scale = 0.55 + 0.45 * ease_out_back(clamp01(t / POP_S))
    dy = BOB_AMPLITUDE * math.sin(2 * math.pi * BOB_HZ * t) if anim == "pop_bob" else 0.0
    return OverlayState(scale, clamp01(t / FADE_IN_S), 0.0, dy)


def push_in(frame: np.ndarray, progress: float, amount: float = 0.06) -> np.ndarray:
    """Slow centre zoom: crop by ``1 + amount * progress`` and scale back to full size."""
    h, w = frame.shape[:2]
    zoom = 1 + amount * clamp01(progress)
    cw, ch = max(1, round(w / zoom)), max(1, round(h / zoom))
    x0, y0 = (w - cw) // 2, (h - ch) // 2
    crop = Image.fromarray(frame[y0:y0 + ch, x0:x0 + cw])
    return np.asarray(crop.resize((w, h), Image.BILINEAR))


def blur_dark(frame: np.ndarray, sigma: float, dark: float) -> np.ndarray:
    """Gaussian blur (computed at quarter size for speed) then multiply brightness by ``dark``."""
    out = frame
    if sigma > 0.5:
        h, w = frame.shape[:2]
        small = Image.fromarray(frame).resize((max(1, w // 4), max(1, h // 4)), Image.BOX)
        small = small.filter(ImageFilter.GaussianBlur(sigma / 4))
        out = np.asarray(small.resize((w, h), Image.BILINEAR))
    if dark < 0.999:
        return (out.astype(np.float32) * dark).astype(np.uint8)
    return out.copy()


def fade(frame: np.ndarray, level: float) -> np.ndarray:
    return (frame.astype(np.float32) * clamp01(level)).astype(np.uint8)


def blit(
    frame: np.ndarray,
    rgba: np.ndarray,
    cx: float,
    cy: float,
    scale: float,
    alpha: float,
) -> np.ndarray:
    """Return a copy of ``frame`` with ``rgba`` alpha-composited, centred at pixel (cx, cy)."""
    if alpha <= 0 or scale <= 0.01:
        return frame
    sprite = _scaled(rgba, scale)
    fh, fw = frame.shape[:2]
    sh, sw = sprite.shape[:2]
    x0, y0 = int(cx - sw / 2), int(cy - sh / 2)
    fx0, fy0 = max(0, x0), max(0, y0)
    fx1, fy1 = min(fw, x0 + sw), min(fh, y0 + sh)
    if fx0 >= fx1 or fy0 >= fy1:
        return frame
    patch = sprite[fy0 - y0:fy1 - y0, fx0 - x0:fx1 - x0].astype(np.float32)
    a = patch[..., 3:4] / 255 * alpha
    out = frame.copy()
    region = out[fy0:fy1, fx0:fx1].astype(np.float32)
    out[fy0:fy1, fx0:fx1] = (region * (1 - a) + patch[..., :3] * a + 0.5).astype(np.uint8)
    return out


def _scaled(rgba: np.ndarray, scale: float) -> np.ndarray:
    if abs(scale - 1) < 1e-3:
        return rgba
    h, w = rgba.shape[:2]
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return np.asarray(Image.fromarray(rgba).resize(size, Image.BILINEAR))
