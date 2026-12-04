"""Per-frame parameter tracks: idle life (blink, breath, sway, look-around), speech from audio, acts.

``performance_tracks`` is the one entry point: idle first, the voice on top
(mouth shape per syllable, head bob, brow lift on loud syllables), then any
scripted acts (arm pose plus expression), and hair physics last so it reacts
to the final head motion. Random choices come from a seeded generator, so the
same inputs always give the same performance.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from content_farm.assembly.edit.presenter import mouth_track
from content_farm.assembly.edit.presenter_live2d import VOWELS
from content_farm.puppet.physics import hair_tracks
from content_farm.puppet.rig import PARAMS

Tracks = dict[str, np.ndarray]

BLINK_GAP_S = (2.0, 5.5)
DOUBLE_BLINK_P = 0.15
BLINK_CLOSE_S, BLINK_HOLD_S, BLINK_OPEN_S = 0.06, 0.03, 0.11
LOOK_GAP_S = (1.2, 3.5)
EYE_TAU_S, HEAD_TAU_S = 0.05, 0.45


@dataclass(frozen=True)
class Act:
    """A scripted moment: hold ``params`` (e.g. ParamArmR=1 and a smile) from ``start`` to ``end``."""
    start: float
    end: float
    params: dict[str, float] = field(default_factory=dict)
    ramp: float = 0.25          # seconds to blend in and out (arm poses switch, they do not blend)


def _times(n: int, fps: int) -> np.ndarray:
    return np.arange(n) / fps


def blink_track(n: int, fps: int, rng: np.random.Generator) -> np.ndarray:
    """Eye openness 1..0 with randomly spaced blinks and the occasional double blink."""
    t = _times(n, fps)
    closure = np.zeros(n)
    at, end = rng.uniform(0.6, 2.0), n / fps
    while at < end:
        starts = [at, at + 0.28] if rng.random() < DOUBLE_BLINK_P else [at]
        for s in starts:
            closing = np.clip((t - s) / BLINK_CLOSE_S, 0, 1)
            opening = np.clip((t - s - BLINK_CLOSE_S - BLINK_HOLD_S) / BLINK_OPEN_S, 0, 1)
            closure = np.maximum(closure, closing * (1 - opening))
        at = starts[-1] + rng.uniform(*BLINK_GAP_S)
    return 1 - closure


def smooth_noise(n: int, fps: int, rng: np.random.Generator, period_s: float) -> np.ndarray:
    """Sum of three detuned sines with random phases, roughly in -1..1."""
    t = _times(n, fps)
    out = np.zeros(n)
    for ratio, amp in ((1.0, 0.6), (1.7, 0.3), (2.9, 0.15)):
        out += amp * np.sin(2 * np.pi * t * ratio / period_s + rng.uniform(0, 2 * np.pi))
    return out / 1.05


def follow(target: np.ndarray, fps: int, tau: float) -> np.ndarray:
    """First-order lag towards ``target`` with time constant ``tau``."""
    k = 1 - np.exp(-1.0 / (fps * tau))
    out = np.empty(len(target))
    value = float(target[0]) if len(target) else 0.0
    for i, goal in enumerate(target):
        value += k * (goal - value)
        out[i] = value
    return out


def gaze_targets(n: int, fps: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Step functions of where the character looks; about 40% of glances return to the viewer."""
    gx, gy = np.zeros(n), np.zeros(n)
    i = 0
    while i < n:
        hold = int(rng.uniform(*LOOK_GAP_S) * fps)
        if rng.random() >= 0.4:
            gx[i: i + hold] = rng.uniform(-0.7, 0.7)
            gy[i: i + hold] = rng.uniform(-0.4, 0.35)
        i += max(hold, 1)
    return gx, gy


def idle_tracks(n: int, fps: int, seed: int = 7) -> Tracks:
    """Breathing, blinking, slow sway and glances; every other parameter at its default."""
    rng = np.random.default_rng(seed)
    t = _times(n, fps)
    tracks: Tracks = {name: np.full(n, spec[1], dtype=float) for name, spec in PARAMS.items()}
    eyes = blink_track(n, fps, rng)
    gx, gy = gaze_targets(n, fps, rng)
    tracks.update({
        "ParamEyeLOpen": eyes, "ParamEyeROpen": eyes.copy(),
        "ParamBreath": 0.5 + 0.5 * np.sin(2 * np.pi * t / 3.6),
        "ParamBodyAngleZ": 3.0 * smooth_noise(n, fps, rng, 7.0),
        "ParamBodyAngleX": 2.0 * smooth_noise(n, fps, rng, 9.0),
        "ParamEyeBallX": follow(gx, fps, EYE_TAU_S), "ParamEyeBallY": follow(gy, fps, EYE_TAU_S),
        "ParamAngleX": follow(gx * 14, fps, HEAD_TAU_S) + 2.0 * smooth_noise(n, fps, rng, 6.0),
        "ParamAngleY": follow(gy * 10, fps, HEAD_TAU_S) + 1.5 * smooth_noise(n, fps, rng, 5.0),
        "ParamAngleZ": 3.0 * smooth_noise(n, fps, rng, 8.0),
    })
    return tracks


def speech_tracks(samples: np.ndarray, sample_rate: int, n: int, fps: int) -> Tracks:
    """Mouth open/form per frame from loudness and syllable onsets, plus a head bob and brow lift."""
    level, vowel = mouth_track(samples, sample_rate, fps, n)
    shape = np.array([VOWELS[v % len(VOWELS)] for v in vowel]) if n else np.zeros((0, 2))
    talk = follow(level, fps, 0.12)
    return {
        "ParamMouthOpenY": level * shape[:, 0],
        # the syllable's shape holds while the mouth is open (it only picks which open mouth shows)
        "ParamMouthForm": shape[:, 1] * np.clip(level * 3, 0, 1),
        "nod": 7.0 * talk,                             # added to ParamAngleY
        "brow": np.clip(follow(level, fps, 0.3) * 1.2 - 0.3, 0, 0.6),
        "talk": talk,
    }


def apply_speech(tracks: Tracks, speech: Tracks) -> Tracks:
    out = dict(tracks)
    out["ParamMouthOpenY"] = speech["ParamMouthOpenY"]
    out["ParamMouthForm"] = tracks["ParamMouthForm"] + speech["ParamMouthForm"]
    out["ParamAngleY"] = tracks["ParamAngleY"] + speech["nod"]
    focus = np.clip(speech["talk"] * 2, 0, 1)          # look at the viewer while talking
    for name in ("ParamEyeBallX", "ParamEyeBallY"):
        out[name] = tracks[name] * (1 - 0.6 * focus)
    out["ParamAngleX"] = tracks["ParamAngleX"] * (1 - 0.4 * focus)
    for name in ("ParamBrowLY", "ParamBrowRY"):
        out[name] = tracks[name] + speech["brow"]
    return out


def act_weight(act: Act, n: int, fps: int) -> np.ndarray:
    t = _times(n, fps)
    ramp = max(act.ramp, 1e-3)
    return np.clip(np.minimum((t - act.start) / ramp, (act.end - t) / ramp), 0, 1)


SWITCHED = frozenset({"ParamArmR", "ParamArmL", "ParamMug"})


def apply_acts(tracks: Tracks, acts: Sequence[Act], fps: int) -> Tracks:
    """Blend each act's parameters in; switched (pose) parameters jump at the act's midpoint ramp."""
    out = dict(tracks)
    n = len(next(iter(tracks.values()))) if tracks else 0
    for act in acts:
        w = act_weight(act, n, fps)
        for name, value in act.params.items():
            base = out.get(name, np.zeros(n))
            out[name] = np.where(w >= 0.5, value, base) if name in SWITCHED else base * (1 - w) + value * w
    return out


WAVE_HZ = 2.2


def hand_wave_track(arm_r: np.ndarray, fps: int) -> np.ndarray:
    """ParamHandWave: rock the hand while the wave pose (ParamArmR = 1) is up, easing in and out."""
    t = _times(len(arm_r), fps)
    raised = follow((arm_r >= 0.9).astype(float), fps, 0.15)
    return np.sin(2 * np.pi * WAVE_HZ * t) * raised


def clamp(tracks: Tracks) -> Tracks:
    return {k: np.clip(v, PARAMS[k][0], PARAMS[k][2]) for k, v in tracks.items() if k in PARAMS}


def performance_tracks(n: int, fps: int, samples: np.ndarray | None = None, sample_rate: int = 48000,
                       acts: Sequence[Act] = (), seed: int = 7) -> Tracks:
    """Every puppet parameter for ``n`` frames: idle + speech + acts, then hair physics."""
    tracks = idle_tracks(n, fps, seed)
    if samples is not None and len(samples):
        tracks = apply_speech(tracks, speech_tracks(samples, sample_rate, n, fps))
    tracks = apply_acts(tracks, acts, fps)
    tracks["ParamHandWave"] = hand_wave_track(tracks["ParamArmR"], fps)
    tracks = clamp(tracks)
    tracks.update(hair_tracks(tracks, fps))
    return tracks


def frame_params(tracks: Tracks, i: int) -> dict[str, float]:
    return {name: round(float(values[i]), 4) for name, values in tracks.items()}
