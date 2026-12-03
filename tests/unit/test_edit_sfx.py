"""Tests for synthesized SFX and the voice + SFX mix."""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from content_farm.assembly.edit.sfx import (
    SAMPLE_RATE,
    SfxEvent,
    decode_audio,
    mix,
    synth,
    write_wav,
)


@pytest.mark.parametrize("name", ["whoosh", "pop", "click"])
def test_synth_returns_short_bounded_read_only_clip(name: str) -> None:
    clip = synth(name)
    assert 0 < len(clip) < SAMPLE_RATE
    assert np.abs(clip).max() <= 1.0
    assert not clip.flags.writeable


def test_synth_unknown_name_raises() -> None:
    with pytest.raises(ValueError):
        synth("boom")


def test_mix_keeps_voice_length_and_places_events() -> None:
    voice = np.zeros(SAMPLE_RATE * 2, dtype=np.float32)
    out = mix(voice, (SfxEvent(time=1.0, name="click"),))
    assert len(out) == len(voice)
    assert np.abs(out[: SAMPLE_RATE - 10]).max() == 0.0
    assert np.abs(out[SAMPLE_RATE : SAMPLE_RATE + 500]).max() > 0.0


def test_mix_drops_events_past_the_end_and_does_not_mutate_voice() -> None:
    voice = np.full(SAMPLE_RATE, 0.1, dtype=np.float32)
    out = mix(voice, (SfxEvent(time=5.0, name="pop"),))
    assert np.allclose(out, 0.1)
    assert np.allclose(voice, 0.1)


def test_mix_only_turns_down_when_it_would_clip() -> None:
    quiet = np.full(SAMPLE_RATE, 0.2, dtype=np.float32)
    assert np.allclose(mix(quiet, ()), 0.2)
    loud = np.full(SAMPLE_RATE, 0.95, dtype=np.float32)
    assert np.abs(mix(loud, (SfxEvent(0.1, "pop"),))).max() <= 0.891


def test_write_wav_is_48k_mono_16bit(tmp_path: Path) -> None:
    path = tmp_path / "x.wav"
    write_wav(path, np.zeros(480, dtype=np.float32))
    with wave.open(str(path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (48000, 1, 2, 480)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_decode_audio_reads_file_as_48k_mono(tmp_path: Path) -> None:
    src = tmp_path / "tone.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(src)],
        check=True,
    )
    samples = decode_audio(src)
    assert samples.dtype == np.float32
    assert abs(len(samples) - SAMPLE_RATE) < SAMPLE_RATE * 0.1


def test_decode_audio_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        decode_audio(tmp_path / "nope.mp3")
