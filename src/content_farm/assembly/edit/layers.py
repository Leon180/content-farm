"""Turn resolved beats into overlays, background-effect windows and SFX hits.

Pure functions: no I/O, no images. Positions are shares of frame width/height.
Cards sit centred and tags left, above the subtitle band, so the bottom subtitles stay readable.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from content_farm.assembly.edit.motion import clamp01
from content_farm.assembly.edit.plan import ResolvedBeat
from content_farm.assembly.edit.sfx import SfxEvent

WINDOW_RAMP_S = 0.15


@dataclass(frozen=True)
class ClipBound:
    """One source clip's span on the output timeline (drives the per-clip push-in)."""

    start: float
    end: float


@dataclass(frozen=True)
class Overlay:
    start: float
    end: float
    asset: int       # plan index of the beat whose graphic this shows
    anim: str        # pop | slide | pop_bob
    cx: float
    cy: float


@dataclass(frozen=True)
class Window:
    """Span during which the background is blurred and darkened."""

    start: float
    end: float
    kind: str        # title_bg (full strength) | blur_in (ramps in and out)


@dataclass(frozen=True)
class Layers:
    overlays: tuple[Overlay, ...]
    windows: tuple[Window, ...]
    sfx: tuple[SfxEvent, ...]


def build_layers(
    beats: Sequence[ResolvedBeat],
    total: float,
    presenter_side: str | None = None,
) -> Layers:
    """Layers for every beat that starts before ``total``, ends clamped to ``total``.

    With a presenter on ``presenter_side``, stickers and tags move to the other side.
    """
    overlays: list[Overlay] = []
    windows: list[Window] = []
    sfx: list[SfxEvent] = []
    for rb in beats:
        if rb.start >= total:
            continue
        start, end = rb.start, min(rb.end, total)
        o, w, s = _beat_layers(rb.beat.type, rb.index, start, end)
        overlays += [_clear_of_presenter(ov, presenter_side) for ov in o]
        windows += w
        sfx += [SfxEvent(max(0.0, e.time), e.name) for e in s]
    return Layers(tuple(overlays), tuple(windows), tuple(sorted(sfx, key=lambda e: e.time)))


def _beat_layers(
    kind: str, index: int, start: float, end: float,
) -> tuple[list[Overlay], list[Window], list[SfxEvent]]:
    if kind == "section_title":
        return (
            [Overlay(start, end, index, "pop", 0.5, 0.45)],
            [Window(start, end, "title_bg")],
            [SfxEvent(start - 0.08, "whoosh")],
        )
    if kind in ("stat_card", "duo_card"):
        return (
            [Overlay(start + 0.06, end, index, "pop", 0.5, 0.44)],
            [Window(start, end, "blur_in")],
            [SfxEvent(start - 0.05, "whoosh"), SfxEvent(start + 0.08, "pop")],
        )
    if kind == "tag":
        return [Overlay(start, end, index, "slide", 0.27, 0.64)], [], [SfxEvent(start + 0.05, "click")]
    if kind == "sticker":
        return [Overlay(start, end, index, "pop_bob", 0.8, 0.3)], [], [SfxEvent(start + 0.05, "pop")]
    raise ValueError(f"unknown beat type {kind!r}")


def _clear_of_presenter(overlay: Overlay, side: str | None) -> Overlay:
    if side == "right" and overlay.anim == "pop_bob" and overlay.cx > 0.5:
        return replace(overlay, cx=round(1 - overlay.cx, 4))
    if side == "left" and overlay.anim == "slide" and overlay.cx < 0.5:
        return replace(overlay, cx=round(1 - overlay.cx, 4))
    return overlay


def clip_progress(bounds: Sequence[ClipBound], t: float) -> float:
    """How far (0..1) time ``t`` is through the clip that contains it."""
    for bound in bounds:
        if bound.start <= t < bound.end:
            return clamp01((t - bound.start) / max(0.1, bound.end - bound.start))
    return 1.0 if bounds else 0.0


def window_strength(window: Window, t: float) -> float:
    """Effect strength 0..1 of ``window`` at time ``t``."""
    if not window.start <= t < window.end:
        return 0.0
    if window.kind == "title_bg":
        return 1.0
    edge = min(t - window.start, window.end - t)
    return clamp01(edge / WINDOW_RAMP_S)
