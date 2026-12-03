"""Presenter layer, pure parts: per-frame animation tracks and on-screen placement.

The presenter is a VRM character rendered to a transparent PNG sequence
(``presenter_render``). Its mouth follows the voice loudness, it blinks on a
fixed schedule, reacts to beats with an expression, and ducks out of the way
while cards and titles are on screen.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from content_farm.assembly.edit.layers import Window, window_strength
from content_farm.assembly.edit.motion import clamp01
from content_farm.assembly.edit.plan import PresenterSpec, ResolvedBeat, ResolvedCue
from content_farm.assembly.edit.presenter_actions import action_track, meme_track

QUIET_DB, LOUD_DB = -45.0, -20.0   # mouth closed .. fully open
ATTACK, RELEASE = 0.7, 0.35        # smoothing toward louder / quieter
ONSET_LEVEL = 0.35                 # a new syllable starts when the mouth opens past this
BLINK_FIRST_S, BLINK_PERIOD_S, BLINK_HALF_S = 1.2, 3.5, 0.08
SURPRISE_S = 0.6                   # cards: surprised first, then relaxed
REACT_RAMP_S = 0.2
CENTER_X = {"right": 0.86, "left": 0.14}
DUCK_SHIFT = 0.4                   # share of sprite width slid toward the edge
DUCK_ALPHA = 0.65                  # opacity removed at full duck


@dataclass(frozen=True)
class PresenterTracks:
    mouth: tuple[float, ...]
    vowel: tuple[int, ...]
    blink: tuple[float, ...]
    expr: tuple[str | None, ...]
    expr_weight: tuple[float, ...]
    action: tuple[str | None, ...] = ()
    action_weight: tuple[float, ...] = ()
    action_phase: tuple[float, ...] = ()
    meme: tuple[str | None, ...] = ()
    meme_weight: tuple[float, ...] = ()


@dataclass(frozen=True)
class Placement:
    cx: float      # sprite centre, pixels
    cy: float
    alpha: float


def resolve_model(spec: PresenterSpec, *, run_dir: Path, root: Path) -> Path:
    """Find the model file: absolute, else relative to the run dir, else to the repo root."""
    raw = Path(spec.model).expanduser()
    candidates = [raw] if raw.is_absolute() else [run_dir / raw, root / raw]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    tried = ", ".join(str(p) for p in candidates)
    raise FileNotFoundError(f"presenter model not found: {spec.model} (tried {tried})")


def mouth_track(samples: np.ndarray, sample_rate: int, fps: int, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Per-frame mouth opening 0..1 (smoothed RMS) and a vowel index that advances per syllable."""
    hop = sample_rate // fps
    padded = np.zeros(n * hop, np.float32)
    usable = samples[: n * hop]
    padded[: len(usable)] = usable
    rms = np.sqrt(np.mean(padded.reshape(n, hop) ** 2, axis=1) + 1e-12)
    level = np.clip((20 * np.log10(rms) - QUIET_DB) / (LOUD_DB - QUIET_DB), 0, 1)
    smooth = np.zeros(n)
    previous = 0.0
    for i, target in enumerate(level):
        k = ATTACK if target > previous else RELEASE
        previous = previous + k * (target - previous)
        smooth[i] = previous
    opened = (smooth > ONSET_LEVEL).astype(int)
    onsets = np.cumsum(np.diff(np.concatenate([[0], opened])) == 1)
    return smooth, onsets


def blink_track(n: int, fps: int) -> np.ndarray:
    """Eyelid closure 0..1 per frame; blinks at a fixed rhythm with a little built-in variation."""
    t = np.arange(n) / fps
    out = np.zeros(n)
    k, at = 0, BLINK_FIRST_S
    while at < n / fps + BLINK_HALF_S:
        out = np.maximum(out, np.clip(1 - np.abs(t - at) / BLINK_HALF_S, 0, 1))
        k += 1
        at = BLINK_FIRST_S + k * BLINK_PERIOD_S + (k % 3) * 0.4
    return out


def _reaction(kind: str, since_start: float) -> str | None:
    if kind in ("section_title", "sticker"):
        return "happy"
    if kind in ("stat_card", "duo_card"):
        return "surprised" if since_start < SURPRISE_S else "relaxed"
    return None


def reaction_track(beats: Sequence[ResolvedBeat], n: int, fps: int) -> tuple[list[str | None], list[float]]:
    """Expression name and weight per frame; later beats win where beats overlap."""
    expr: list[str | None] = [None] * n
    weight = [0.0] * n
    for rb in beats:
        first, last = max(0, int(rb.start * fps)), min(n, int(np.ceil(rb.end * fps)))
        for i in range(first, last):
            t = i / fps
            name = _reaction(rb.beat.type, t - rb.start)
            if name is None:
                continue
            expr[i] = name
            weight[i] = clamp01(min(t - rb.start, rb.end - t) / REACT_RAMP_S)
    return expr, weight


def build_tracks(samples: np.ndarray, beats: Sequence[ResolvedBeat], n: int, fps: int,
                 sample_rate: int = 48000, cues: Sequence[ResolvedCue] = ()) -> PresenterTracks:
    mouth, vowel = mouth_track(samples, sample_rate, fps, n)
    expr, weight = reaction_track(beats, n, fps)
    action, action_weight, action_phase = action_track(cues, beats, n, fps)
    meme, meme_weight = meme_track(cues, n, fps)
    return PresenterTracks(
        mouth=tuple(float(x) for x in mouth),
        vowel=tuple(int(x) for x in vowel),
        blink=tuple(float(x) for x in blink_track(n, fps)),
        expr=tuple(expr),
        expr_weight=tuple(weight),
        action=tuple(action),
        action_weight=tuple(action_weight),
        action_phase=tuple(action_phase),
        meme=tuple(meme),
        meme_weight=tuple(meme_weight),
    )


def presenter_placement(
    windows: Sequence[Window], t: float, side: str, width: int, height: int, sprite: int,
) -> Placement:
    """Bottom-corner placement for a square ``sprite``; slides out and fades during windows."""
    duck = max((window_strength(w, t) for w in windows), default=0.0)
    outward = 1 if side == "right" else -1
    cx = CENTER_X[side] * width + outward * DUCK_SHIFT * sprite * duck
    return Placement(cx=cx, cy=height - sprite / 2, alpha=1 - DUCK_ALPHA * duck)
