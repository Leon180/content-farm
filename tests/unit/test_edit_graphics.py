"""Tests for overlay graphics. Skipped when no CJK font is installed."""

from __future__ import annotations

import numpy as np
import pytest

from content_farm.assembly.edit import graphics

pytestmark = pytest.mark.skipif(graphics.find_fonts() is None, reason="no CJK font available")


def _assert_rgba_with_content(img: np.ndarray) -> None:
    assert img.ndim == 3 and img.shape[2] == 4
    assert img.dtype == np.uint8
    assert img[..., 3].max() == 255


def test_each_asset_is_rgba_with_visible_pixels() -> None:
    for img in (
        graphics.gradient_title("基本資訊", height=720, max_width=1200),
        graphics.stat_card("發售日", "2026.11.19", "PS5", height=720),
        graphics.duo_card("主角", ("LUCIA", "露西亞"), ("JASON", "傑森"), height=720),
        graphics.label_tag("罪惡城・VICE CITY", height=720),
        graphics.emoji_sticker("🔒", height=720),
    ):
        _assert_rgba_with_content(img)


def test_assets_scale_with_frame_height() -> None:
    small = graphics.label_tag("TAG", height=720)
    big = graphics.label_tag("TAG", height=1080)
    assert big.shape[0] == pytest.approx(small.shape[0] * 1.5, rel=0.1)


def test_long_title_is_shrunk_to_fit_width() -> None:
    title = graphics.gradient_title("這是一個非常非常非常長的章節標題文字", height=1080, max_width=1700)
    assert title.shape[1] <= 1700


def test_card_widens_for_long_value() -> None:
    short = graphics.stat_card("L", "1", "", height=720)
    long = graphics.stat_card("L", "1234567890123456", "", height=720)
    assert long.shape[1] > short.shape[1]
