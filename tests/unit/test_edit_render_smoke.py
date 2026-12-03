"""End-to-end smoke test of the edit render: real ffmpeg, tiny inputs."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from content_farm.assembly.edit import graphics
from content_farm.assembly.edit.plan import (
    Anchor, PresenterSpec, ResolvedBeat, SectionTitle, StatCard, Sticker, Tag,
)
from content_farm.assembly.edit.render import assemble_edit
from content_farm.types import Orientation

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or graphics.find_fonts() is None,
    reason="needs ffmpeg and a CJK font",
)


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_type",
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)


def test_assemble_edit_renders_landscape_video_with_audio(tmp_path: Path) -> None:
    visual = tmp_path / "visual"
    visual.mkdir()
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=1.5", f"file:{visual / '00:00~00:01.50.mp4'}")
    _ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=320x180", "-frames:v", "1", f"file:{visual / '00:01.50~00:03.png'}")
    audio = tmp_path / "full.mp3"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=300:duration=3", str(audio))
    srt = tmp_path / "subs.srt"
    srt.write_text("1\n00:00:00,100 --> 00:00:02,900\n測試字幕\n", encoding="utf-8")

    beats = (
        ResolvedBeat(0, SectionTitle(text="章節", at=Anchor(seconds=0.0)), 0.0, 1.0),
        ResolvedBeat(1, StatCard(label="L", value="42", at=Anchor(seconds=1.0)), 1.0, 2.0),
        ResolvedBeat(2, Tag(text="TAG", at=Anchor(seconds=1.6)), 1.6, 2.8),
        ResolvedBeat(3, Sticker(emoji="🔒", at=Anchor(seconds=2.0)), 2.0, 3.0),
    )
    out = asyncio.run(assemble_edit(
        visual_dir=visual,
        audio_path=audio,
        subtitle_path=srt,
        output_dir=tmp_path / "assembly",
        beats=beats,
        orientation=Orientation.LANDSCAPE,
    ))

    assert out == tmp_path / "assembly" / "edited.mp4"
    info = _probe(out)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1920, 1080)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert float(info["format"]["duration"]) == pytest.approx(3.0, abs=0.3)
    assert (tmp_path / "assembly" / "_edit" / "mix.wav").is_file()


def _frame_at(video: Path, seconds: float, tmp: Path) -> np.ndarray:
    png = tmp / f"f_{seconds}.png"
    _ffmpeg("-ss", str(seconds), "-i", str(video), "-frames:v", "1", str(png))
    return np.asarray(Image.open(png).convert("RGB")).astype(int)


def test_presenter_is_composited_in_its_corner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from content_farm.assembly.edit import presenter_render

    def fake_render(*, work_dir: Path, tracks, size: int, **_kwargs) -> Path:
        out = work_dir / "presenter_frames"
        out.mkdir(parents=True)
        sprite = Image.new("RGBA", (size, size), (255, 0, 255, 255))
        for i in range(len(tracks.mouth)):
            sprite.save(out / f"p_{i:05d}.png")
        return out

    monkeypatch.setattr(presenter_render, "render_presenter_frames", fake_render)
    visual = tmp_path / "visual"
    visual.mkdir()
    _ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=320x180", "-frames:v", "1", f"file:{visual / '00:00~00:02.png'}")
    audio = tmp_path / "full.mp3"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=300:duration=2", str(audio))
    model = tmp_path / "m.vrm"
    model.write_bytes(b"vrm")

    out = asyncio.run(assemble_edit(
        visual_dir=visual, audio_path=audio, subtitle_path=None, output_dir=tmp_path / "assembly",
        beats=(), presenter=PresenterSpec(model=str(model), side="right", height=0.4),
    ))

    frame = _frame_at(out, 1.0, tmp_path)
    corner = frame[-100:, int(1920 * 0.86) - 20:int(1920 * 0.86) + 20]
    far = frame[-100:, 100:140]
    assert corner[..., 0].mean() > 200 and corner[..., 1].mean() < 60   # magenta sprite
    assert abs(far[..., 0].mean() - far[..., 1].mean()) < 10              # untouched grey
