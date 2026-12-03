"""Presenter gestures and meme expressions as per-frame tracks (pure).

Explicit presenter cues win; otherwise beats pick a gesture automatically.
Between gestures the renderer keeps a gentle idle sway, so ``None`` means idle.
"""

from __future__ import annotations

from collections.abc import Sequence

from content_farm.assembly.edit.motion import clamp01
from content_farm.assembly.edit.plan import ResolvedBeat, ResolvedCue

EASE_S = 0.25          # gesture fade in / out
STAT_THINK_SHARE = 0.6  # stat cards: think for this share of the span, then nod
AUTO_ACTIONS = {"section_title": "wave", "duo_card": "shrug", "sticker": "clap"}
ACTION_MEMES = {"serious_study": "serious"}  # a gesture's default meme when the cue names none

Segment = tuple[float, float, str]


def _smooth(x: float) -> float:
    x = clamp01(x)
    return x * x * (3 - 2 * x)


def _auto_segments(beats: Sequence[ResolvedBeat]) -> list[Segment]:
    segments: list[Segment] = []
    for rb in beats:
        kind = rb.beat.type
        if kind == "stat_card":
            split = rb.start + STAT_THINK_SHARE * (rb.end - rb.start)
            segments += [(rb.start, split, "think"), (split, rb.end, "nod")]
        elif kind in AUTO_ACTIONS:
            segments.append((rb.start, rb.end, AUTO_ACTIONS[kind]))
    return segments


def _paint(segments: Sequence[Segment], n: int, fps: int, eased: bool = True):
    """Name, weight and phase per frame; later segments overwrite earlier ones."""
    name: list[str | None] = [None] * n
    weight = [0.0] * n
    phase = [0.0] * n
    for start, end, label in segments:
        first, last = max(0, round(start * fps)), min(n, round(end * fps))
        span = max(end - start, 1e-6)
        for i in range(first, last):
            t = i / fps
            name[i] = label
            weight[i] = _smooth(min(t - start, end - t) / EASE_S) if eased else 1.0
            phase[i] = clamp01((t - start) / span)
    return name, weight, phase


def action_track(cues: Sequence[ResolvedCue], beats: Sequence[ResolvedBeat], n: int, fps: int):
    """Gesture name (``None`` = idle), weight 0..1 and phase 0..1 per frame."""
    explicit = [(c.start, c.end, c.cue.action) for c in cues if c.cue.action is not None]
    return _paint(_auto_segments(beats) + explicit, n, fps)


def meme_track(cues: Sequence[ResolvedCue], n: int, fps: int):
    """Meme expression name and weight per frame, from cues (or a gesture's default meme)."""
    segments = []
    for c in cues:
        meme = c.cue.expression or ACTION_MEMES.get(c.cue.action or "")
        if meme is not None:
            segments.append((c.start, c.end, meme))
    name, weight, _ = _paint(segments, n, fps)
    return name, weight
