"""Synthesized sound effects and the voice + SFX mix (48 kHz mono float32)."""

from __future__ import annotations

import subprocess
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

SAMPLE_RATE = 48000
SFX_GAIN = 0.5        # effects sit under the voice
PEAK_CEILING = 0.89   # about -1 dBFS


@dataclass(frozen=True)
class SfxEvent:
    time: float
    name: str


def _lowpass_sweep(x: np.ndarray, start_hz: float, end_hz: float) -> np.ndarray:
    """One-pole lowpass whose cutoff glides from ``start_hz`` to ``end_hz``."""
    cut = np.linspace(start_hz, end_hz, len(x))
    alpha = 1 - np.exp(-2 * np.pi * cut / SAMPLE_RATE)
    out = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):
        acc += alpha[i] * (x[i] - acc)
        out[i] = acc
    return out


def _whoosh(duration: float = 0.4) -> np.ndarray:
    n = int(duration * SAMPLE_RATE)
    noise = np.random.default_rng(7).standard_normal(n).astype(np.float32)
    envelope = np.sin(np.linspace(0, np.pi, n)) ** 2
    return 0.9 * _lowpass_sweep(noise, 300, 4000) * envelope


def _pop(duration: float = 0.09) -> np.ndarray:
    t = np.arange(int(duration * SAMPLE_RATE)) / SAMPLE_RATE
    phase = 2 * np.pi * np.cumsum(500 + 900 * t / duration) / SAMPLE_RATE
    return 0.55 * np.sin(phase) * np.exp(-t * 40)


def _click(duration: float = 0.035) -> np.ndarray:
    t = np.arange(int(duration * SAMPLE_RATE)) / SAMPLE_RATE
    return 0.35 * np.sin(2 * np.pi * 2200 * t) * np.exp(-t * 120)


_SYNTHS = {"whoosh": _whoosh, "pop": _pop, "click": _click}


@lru_cache(maxsize=None)
def synth(name: str) -> np.ndarray:
    """Read-only sample buffer for a named effect."""
    if name not in _SYNTHS:
        raise ValueError(f"unknown sound effect {name!r}")
    clip = np.clip(_SYNTHS[name](), -1, 1).astype(np.float32)
    clip.flags.writeable = False
    return clip


def decode_audio(path: Path, ffmpeg_path: str = "ffmpeg") -> np.ndarray:
    """Decode any audio file to 48 kHz mono float32 via ffmpeg."""
    if not path.is_file():
        raise FileNotFoundError(f"audio not found: {path}")
    result = subprocess.run(
        [ffmpeg_path, "-v", "error", "-i", str(path), "-f", "f32le",
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-"],
        capture_output=True, check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace")[-300:]
        raise RuntimeError(f"could not decode {path.name}: {detail}")
    return np.frombuffer(result.stdout, dtype=np.float32).copy()


def mix(voice: np.ndarray, events: tuple[SfxEvent, ...]) -> np.ndarray:
    """Voice plus effects, same length as ``voice``; turned down only if it would clip."""
    track = voice.astype(np.float32, copy=True)
    for event in events:
        clip = synth(event.name)
        i = int(event.time * SAMPLE_RATE)
        if i < 0 or i >= len(track):
            continue
        j = min(len(track), i + len(clip))
        track[i:j] += SFX_GAIN * clip[: j - i]
    peak = float(np.abs(track).max()) if len(track) else 0.0
    if peak > PEAK_CEILING:
        track *= PEAK_CEILING / peak
    return track


def write_wav(path: Path, samples: np.ndarray) -> None:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
