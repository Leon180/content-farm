"""Tests for per-frame motion helpers (numpy + Pillow)."""

from __future__ import annotations

import numpy as np
import pytest

from content_farm.assembly.edit.motion import (
    blit,
    blur_dark,
    ease_out_back,
    fade,
    overlay_state,
    push_in,
)


def _frame(h: int = 72, w: int = 128, value: int = 100) -> np.ndarray:
    return np.full((h, w, 3), value, dtype=np.uint8)


def test_ease_out_back_endpoints() -> None:
    assert ease_out_back(0.0) == pytest.approx(0.0)
    assert ease_out_back(1.0) == pytest.approx(1.0)


def test_pop_starts_small_and_transparent_then_settles() -> None:
    start = overlay_state("pop", 0.0)
    assert start.alpha == pytest.approx(0.0)
    assert start.scale < 0.6
    settled = overlay_state("pop", 1.0)
    assert (settled.scale, settled.alpha, settled.dx, settled.dy) == pytest.approx((1.0, 1.0, 0.0, 0.0))


def test_slide_comes_from_the_left_and_lands() -> None:
    assert overlay_state("slide", 0.0).dx < -0.3
    assert overlay_state("slide", 1.0).dx == pytest.approx(0.0)


def test_pop_bob_keeps_moving_vertically() -> None:
    dys = {round(overlay_state("pop_bob", t).dy, 5) for t in (0.5, 0.7, 0.9)}
    assert len(dys) > 1


def test_unknown_animation_raises() -> None:
    with pytest.raises(ValueError):
        overlay_state("spin", 0.1)


def test_push_in_keeps_shape_and_does_not_mutate() -> None:
    frame = np.zeros((72, 128, 3), dtype=np.uint8)
    frame[:, :10] = 255  # bright left edge, cropped away by zoom
    out = push_in(frame, 1.0, amount=0.2)
    assert out.shape == frame.shape
    assert out[:, 0].mean() < frame[:, 0].mean()
    assert frame[:, :10].min() == 255


def test_blur_dark_darkens() -> None:
    out = blur_dark(_frame(), sigma=4.0, dark=0.5)
    assert out.shape == (72, 128, 3)
    assert out.mean() == pytest.approx(50, abs=2)


def test_blur_dark_noop_returns_equal_copy() -> None:
    frame = _frame()
    out = blur_dark(frame, sigma=0.0, dark=1.0)
    assert np.array_equal(out, frame)
    assert out is not frame


def test_blit_composites_with_alpha_and_leaves_input_alone() -> None:
    frame = _frame(value=0)
    sprite = np.zeros((10, 10, 4), dtype=np.uint8)
    sprite[..., :3] = 200
    sprite[..., 3] = 255
    out = blit(frame, sprite, cx=64, cy=36, scale=1.0, alpha=0.5)
    assert out[36, 64, 0] == pytest.approx(100, abs=1)
    assert out[0, 0, 0] == 0
    assert frame.max() == 0


def test_blit_clips_at_frame_edges() -> None:
    sprite = np.full((20, 20, 4), 255, dtype=np.uint8)
    out = blit(_frame(value=0), sprite, cx=0, cy=0, scale=1.0, alpha=1.0)
    assert out[0, 0, 0] == 255
    assert out[15, 15, 0] == 0


def test_blit_off_screen_or_invisible_is_noop() -> None:
    sprite = np.full((20, 20, 4), 255, dtype=np.uint8)
    frame = _frame(value=0)
    assert blit(frame, sprite, cx=-500, cy=-500, scale=1.0, alpha=1.0).max() == 0
    assert blit(frame, sprite, cx=64, cy=36, scale=1.0, alpha=0.0).max() == 0


def test_blit_scales_sprite() -> None:
    sprite = np.full((20, 20, 4), 255, dtype=np.uint8)
    out = blit(_frame(value=0), sprite, cx=64, cy=36, scale=2.0, alpha=1.0)
    assert out[36, 64 + 15, 0] == 255


def test_fade_scales_brightness() -> None:
    assert fade(_frame(value=200), 0.25).mean() == pytest.approx(50, abs=1)
