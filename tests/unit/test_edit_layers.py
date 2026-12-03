"""Tests for turning resolved beats into overlays, effect windows and SFX hits."""

from __future__ import annotations

import pytest

from content_farm.assembly.edit.layers import (
    ClipBound,
    build_layers,
    clip_progress,
    window_strength,
)
from content_farm.assembly.edit.plan import (
    Anchor,
    DuoCard,
    ResolvedBeat,
    SectionTitle,
    StatCard,
    Sticker,
    Tag,
)

BOUNDS = (ClipBound(0.0, 4.0), ClipBound(4.0, 10.0))


def _rb(beat, start: float, end: float) -> ResolvedBeat:
    return ResolvedBeat(index=0, beat=beat, start=start, end=end)


def test_card_blurs_background_with_whoosh_and_pop() -> None:
    card = StatCard(label="L", value="V", at=Anchor(seconds=2.0))
    layers = build_layers((_rb(card, 2.0, 5.0),), total=10.0)
    assert [(w.kind, w.start, w.end) for w in layers.windows] == [("blur_in", 2.0, 5.0)]
    (ov,) = layers.overlays
    assert ov.anim == "pop" and ov.start > 2.0 and ov.end == 5.0
    assert sorted(e.name for e in layers.sfx) == ["pop", "whoosh"]


def test_duo_card_behaves_like_card() -> None:
    duo = DuoCard(label="L", left=("A", "a"), right=("B", "b"), at=Anchor(seconds=1.0))
    layers = build_layers((_rb(duo, 1.0, 3.0),), total=10.0)
    assert layers.windows[0].kind == "blur_in"


def test_section_title_uses_title_background_and_whoosh_before_it() -> None:
    title = SectionTitle(text="T", at=Anchor(seconds=4.0))
    layers = build_layers((_rb(title, 4.0, 6.5),), total=10.0)
    assert layers.windows[0].kind == "title_bg"
    assert layers.overlays[0].cx == pytest.approx(0.5)
    (hit,) = layers.sfx
    assert hit.name == "whoosh" and hit.time < 4.0


def test_tag_slides_in_low_with_click_and_no_window() -> None:
    tag = Tag(text="T", at=Anchor(seconds=1.0))
    layers = build_layers((_rb(tag, 1.0, 4.0),), total=10.0)
    assert layers.windows == ()
    assert layers.overlays[0].anim == "slide"
    assert layers.overlays[0].cy > 0.6
    assert [e.name for e in layers.sfx] == ["click"]


def test_sticker_bobs_with_pop() -> None:
    sticker = Sticker(emoji="🔒", at=Anchor(seconds=1.0))
    layers = build_layers((_rb(sticker, 1.0, 3.0),), total=10.0)
    assert layers.overlays[0].anim == "pop_bob"
    assert [e.name for e in layers.sfx] == ["pop"]


def test_overlay_is_clamped_to_total_and_late_beats_dropped() -> None:
    tag = Tag(text="T", at=Anchor(seconds=8.0))
    late = Tag(text="L", at=Anchor(seconds=12.0))
    layers = build_layers((_rb(tag, 8.0, 11.0), _rb(late, 12.0, 14.0)), total=10.0)
    assert len(layers.overlays) == 1
    assert layers.overlays[0].end == pytest.approx(10.0)


def test_sfx_never_negative() -> None:
    title = SectionTitle(text="T", at=Anchor(seconds=0.0))
    layers = build_layers((_rb(title, 0.0, 2.0),), total=10.0)
    assert min(e.time for e in layers.sfx) >= 0.0


def test_clip_progress_runs_zero_to_one_within_each_clip() -> None:
    assert clip_progress(BOUNDS, 0.0) == pytest.approx(0.0)
    assert clip_progress(BOUNDS, 2.0) == pytest.approx(0.5)
    assert clip_progress(BOUNDS, 7.0) == pytest.approx(0.5)
    assert clip_progress(BOUNDS, 99.0) == pytest.approx(1.0)
    assert clip_progress((), 1.0) == pytest.approx(0.0)


def test_window_strength_ramps_in_and_out() -> None:
    from content_farm.assembly.edit.layers import Window

    w = Window(start=2.0, end=4.0, kind="blur_in")
    assert window_strength(w, 1.9) == 0.0
    assert window_strength(w, 2.0) == pytest.approx(0.0)
    assert window_strength(w, 3.0) == pytest.approx(1.0)
    assert 0.0 < window_strength(w, 3.95) < 1.0
    assert window_strength(Window(start=2.0, end=4.0, kind="title_bg"), 2.0) == pytest.approx(1.0)


def test_presenter_side_moves_stickers_and_tags_out_of_its_way() -> None:
    beats = (
        _rb(Sticker(emoji="🔒", at=Anchor(seconds=1.0)), 1.0, 3.0),
        _rb(Tag(text="t", at=Anchor(seconds=1.0)), 1.0, 3.0),
    )
    default = {o.anim: o.cx for o in build_layers(beats, total=10.0).overlays}
    right = {o.anim: o.cx for o in build_layers(beats, total=10.0, presenter_side="right").overlays}
    left = {o.anim: o.cx for o in build_layers(beats, total=10.0, presenter_side="left").overlays}
    assert default == {"pop_bob": 0.8, "slide": 0.27}
    assert right == {"pop_bob": 0.2, "slide": 0.27}
    assert left == {"pop_bob": 0.8, "slide": 0.73}
