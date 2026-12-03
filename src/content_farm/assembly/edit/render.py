"""Edit pass: timeline base video + edit plan beats → edited video with SFX and subtitles.

Frames are decoded from the base video through an ffmpeg pipe, composited in
numpy (push-in per clip, blurred/darkened background behind cards and titles,
animated overlays, closing fade) and piped into a second ffmpeg encoder.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from PIL import Image

from content_farm.assembly.edit import graphics, presenter_render
from content_farm.assembly.edit.layers import (
    ClipBound,
    Layers,
    build_layers,
    clip_progress,
    window_strength,
)
from content_farm.assembly.edit.motion import blit, blur_dark, clamp01, fade, overlay_state, push_in
from content_farm.assembly.edit.plan import PresenterSpec, ResolvedBeat, ResolvedCue
from content_farm.assembly.edit.presenter import build_tracks, presenter_placement
from content_farm.assembly.edit.sfx import decode_audio, mix, write_wav
from content_farm.assembly.timeline_assembly import (
    _burn_subtitles,
    _merge_audio,
    build_timeline_base,
    preset_for,
)
from content_farm.types import Orientation

logger = logging.getLogger(__name__)

FADE_OUT_S = 0.5
OVERLAY_EXIT_S = 0.12


@dataclass(frozen=True)
class PresenterFrames:
    """Rendered presenter PNG sequence (square ``size`` px, one per output frame)."""

    frame_dir: Path
    count: int
    side: str
    size: int


@dataclass(frozen=True)
class RenderSpec:
    layers: Layers
    assets: Mapping[int, np.ndarray]
    bounds: tuple[ClipBound, ...]
    total: float
    width: int
    height: int
    fps: int
    presenter: PresenterFrames | None = None


def make_assets(beats: Sequence[ResolvedBeat], width: int, height: int) -> dict[int, np.ndarray]:
    """Render each beat's graphic once, keyed by plan index."""
    return {rb.index: _asset_for(rb, width, height) for rb in beats}


def _asset_for(rb: ResolvedBeat, width: int, height: int) -> np.ndarray:
    beat = rb.beat
    if beat.type == "section_title":
        return graphics.gradient_title(beat.text, height=height, max_width=int(width * 0.9))
    if beat.type == "stat_card":
        return graphics.stat_card(beat.label, beat.value, beat.sub, height=height)
    if beat.type == "duo_card":
        return graphics.duo_card(beat.label, beat.left, beat.right, height=height)
    if beat.type == "tag":
        return graphics.label_tag(beat.text, height=height)
    if beat.type == "sticker":
        return graphics.emoji_sticker(beat.emoji, height=height)
    raise ValueError(f"beat {rb.index}: unknown type {beat.type!r}")


def compose_frame(frame: np.ndarray, t: float, spec: RenderSpec) -> np.ndarray:
    """Apply push-in, background windows, overlays and the closing fade to one frame."""
    out = push_in(frame, clip_progress(spec.bounds, t))
    out = _background(out, t, spec)
    if spec.presenter is not None:
        out = _draw_presenter(out, t, spec, spec.presenter)
    for ov in spec.layers.overlays:
        if not ov.start <= t < ov.end:
            continue
        state = overlay_state(ov.anim, t - ov.start)
        exit_alpha = clamp01((ov.end - t) / OVERLAY_EXIT_S)
        out = blit(
            out, spec.assets[ov.asset],
            (ov.cx + state.dx) * spec.width, (ov.cy + state.dy) * spec.height,
            state.scale, state.alpha * exit_alpha,
        )
    level = clamp01((spec.total - t) / FADE_OUT_S)
    return fade(out, level) if level < 1 else out


def _draw_presenter(frame: np.ndarray, t: float, spec: RenderSpec, pf: PresenterFrames) -> np.ndarray:
    index = min(pf.count - 1, round(t * spec.fps))
    sprite = np.asarray(Image.open(pf.frame_dir / f"p_{index:05d}.png").convert("RGBA"))
    place = presenter_placement(spec.layers.windows, t, pf.side, spec.width, spec.height, pf.size)
    return blit(frame, sprite, place.cx, place.cy, 1.0, place.alpha)


def _background(frame: np.ndarray, t: float, spec: RenderSpec) -> np.ndarray:
    k = spec.height / 720
    best_kind, best = "", 0.0
    for window in spec.layers.windows:
        strength = window_strength(window, t)
        if strength > best:
            best_kind, best = window.kind, strength
    if best <= 0:
        return frame
    if best_kind == "title_bg":
        return blur_dark(frame, 18 * k, 0.45)
    return blur_dark(frame, 14 * k * best, 1 - 0.45 * best)


def render_edit(base_video: Path, out_path: Path, spec: RenderSpec, ffmpeg_path: str = "ffmpeg") -> int:
    """Composite every frame of ``base_video`` into ``out_path``; returns the frame count."""
    size = f"{spec.width}x{spec.height}"
    decoder = subprocess.Popen(
        [ffmpeg_path, "-v", "error", "-i", str(base_video),
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", size, "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    encoder = subprocess.Popen(
        [ffmpeg_path, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", size, "-r", str(spec.fps), "-i", "-",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(out_path)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        frames = _pump(decoder, encoder, spec)
    except BaseException:
        decoder.kill()
        encoder.kill()
        raise
    finally:
        encoder.stdin.close()
        decoder.stdout.close()
    _check(decoder, "decode")
    _check(encoder, "encode")
    if frames == 0:
        raise RuntimeError(f"no frames decoded from {base_video}")
    return frames


def _pump(decoder: subprocess.Popen, encoder: subprocess.Popen, spec: RenderSpec) -> int:
    frame_bytes = spec.width * spec.height * 3
    n = 0
    while True:
        buf = decoder.stdout.read(frame_bytes)
        if len(buf) < frame_bytes:
            return n
        frame = np.frombuffer(buf, dtype=np.uint8).reshape(spec.height, spec.width, 3)
        encoder.stdin.write(compose_frame(frame, n / spec.fps, spec).tobytes())
        n += 1
        if n % (spec.fps * 30) == 0:
            logger.info("edit render: %.0fs / %.0fs", n / spec.fps, spec.total)


def _check(proc: subprocess.Popen, what: str) -> None:
    code = proc.wait()
    if code != 0:
        detail = proc.stderr.read().decode(errors="replace")[-500:] if proc.stderr else ""
        raise RuntimeError(f"ffmpeg {what} failed (exit {code}): {detail}")


async def assemble_edit(
    *,
    visual_dir: Path,
    audio_path: Path,
    subtitle_path: Path | None,
    output_dir: Path,
    beats: Sequence[ResolvedBeat],
    orientation: Orientation = Orientation.LANDSCAPE,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
    presenter: PresenterSpec | None = None,
    presenter_cues: Sequence[ResolvedCue] = (),
) -> Path:
    """Build the timeline base, apply the edit pass, mix SFX, burn subtitles → ``edited.mp4``.

    ``presenter`` (model path already resolved) adds the lip-synced VRM character;
    ``presenter_cues`` are its resolved gestures and meme expressions.
    """
    preset = preset_for(orientation)
    work = output_dir / "_edit"
    work.mkdir(parents=True, exist_ok=True)
    base = await build_timeline_base(
        visual_dir=visual_dir, tmp_dir=work, ffmpeg_path=ffmpeg_path, ffprobe_path=ffprobe_path,
        width=preset.width, height=preset.height, fps=preset.fps,
    )
    bounds = tuple(ClipBound(c.start_seconds, c.end_seconds) for c in base.clips)
    total = bounds[-1].end
    layers = build_layers(beats, total, presenter_side=presenter.side if presenter else None)
    voice = await asyncio.to_thread(decode_audio, audio_path, ffmpeg_path)
    frames_pf = None
    if presenter is not None:
        frames_pf = await _render_presenter(
            presenter, voice, beats, presenter_cues, total, work, preset.height, preset.fps,
        )
    spec = RenderSpec(
        layers=layers, assets=make_assets(beats, preset.width, preset.height), bounds=bounds,
        total=total, width=preset.width, height=preset.height, fps=preset.fps, presenter=frames_pf,
    )
    edited_video = work / "edited_video.mp4"
    frames = await asyncio.to_thread(render_edit, base.video_path, edited_video, spec, ffmpeg_path)

    mix_path = work / "mix.wav"
    write_wav(mix_path, mix(voice, layers.sfx))

    merged = work / "merged.mp4"
    await _merge_audio(edited_video, mix_path, merged, ffmpeg_path)
    out = output_dir / "edited.mp4"
    if subtitle_path and subtitle_path.is_file():
        await _burn_subtitles(
            merged, subtitle_path, out, ffmpeg_path,
            width=preset.width, height=preset.height, preset=preset,
        )
    else:
        shutil.copy2(merged, out)
    logger.info(
        "Edit assembly complete: %d frames, %d overlays, %d sfx -> %s",
        frames, len(layers.overlays), len(layers.sfx), out,
    )
    return out


async def _render_presenter(
    spec: PresenterSpec, voice: np.ndarray, beats: Sequence[ResolvedBeat],
    cues: Sequence[ResolvedCue], total: float, work: Path, frame_height: int, fps: int,
) -> PresenterFrames:
    n = max(1, round(total * fps))
    size = 2 * round(spec.height * frame_height / 2)
    tracks = build_tracks(voice, beats, n, fps, cues=cues)
    frame_dir = await asyncio.to_thread(
        presenter_render.render_presenter_frames,
        model=Path(spec.model), work_dir=work, tracks=tracks, size=size, framing=spec.framing, fps=fps,
        side=spec.side, kind=spec.kind,
    )
    return PresenterFrames(frame_dir=frame_dir, count=n, side=spec.side, size=size)
