"""HyperFrames edit backend: write a HyperFrames project from the edit layers and render it.

Same inputs and output path as the native renderer (``render.assemble_edit``):
timeline clips in ``visual/``, the voice track, the SRT and resolved beats →
``output_dir/edited.mp4``. Captions are drawn by HyperFrames, not burned by ffmpeg.
The project stays in ``output_dir/_hyperframes`` so it can be opened and edited
in HyperFrames afterwards. Needs Node (``npx``); the CLI version is pinned.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from content_farm.assembly.edit import graphics
from content_farm.assembly.edit.hf_markup import FONT_FILES, Canvas, captions_html, index_html, overlays_html
from content_farm.assembly.edit.layers import ClipBound, Layers, build_layers
from content_farm.assembly.edit.plan import ResolvedBeat
from content_farm.assembly.edit.sfx import decode_audio, mix, write_wav
from content_farm.assembly.timeline_assembly import build_timeline_base, preset_for
from content_farm.types import Orientation

logger = logging.getLogger(__name__)

HYPERFRAMES_VERSION = "0.9.59"
RENDER_TIMEOUT_S = 3600


def render_project(project_dir: Path, out_path: Path, *, quality: str = "looks") -> Path:
    """Render ``project_dir`` with the pinned HyperFrames CLI; telemetry off."""
    npx = shutil.which("npx")
    if npx is None:
        raise FileNotFoundError("npx not found: the HyperFrames backend needs Node.js")
    cmd = [npx, "--yes", f"hyperframes@{HYPERFRAMES_VERSION}", "render", str(project_dir),
           "-o", str(out_path), "--quality", quality, "--quiet"]
    env = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=RENDER_TIMEOUT_S)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "")[-800:]
        raise RuntimeError(f"hyperframes render failed (exit {result.returncode}): {detail}")
    if not out_path.is_file():
        raise RuntimeError(f"hyperframes render produced no output at {out_path}")
    return out_path


async def _encode_base(src: Path, dst: Path, fps: int, ffmpeg_path: str) -> None:
    """Re-encode with a keyframe every second so frame seeking never freezes."""
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_path, "-v", "error", "-y", "-i", str(src), "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-g", str(fps),
        "-pix_fmt", "yuv420p", str(dst),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg base re-encode failed: {err.decode(errors='replace')[-500:]}")


def _copy_fonts(project: Path) -> None:
    fonts = graphics.find_fonts()
    if fonts is None:
        raise FileNotFoundError("no CJK font found for HyperFrames captions and graphics")
    for weight, src in ((900, fonts.black), (700, fonts.bold)):
        dst = project / FONT_FILES[weight]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def write_project(
    project: Path,
    *,
    canvas: Canvas,
    bounds: Sequence[ClipBound],
    beats: Sequence[ResolvedBeat],
    layers: Layers,
    srt_entries: Sequence[tuple[float, float, str]],
) -> None:
    """Write the HTML and fonts; ``assets/base.mp4`` and ``assets/mix.wav`` are written by the caller."""
    (project / "compositions").mkdir(parents=True, exist_ok=True)
    _copy_fonts(project)
    (project / "index.html").write_text(index_html(canvas, bounds), encoding="utf-8")
    (project / "compositions" / "overlays.html").write_text(
        overlays_html(canvas, beats, layers), encoding="utf-8",
    )
    (project / "compositions" / "captions.html").write_text(
        captions_html(canvas, srt_entries), encoding="utf-8",
    )


async def assemble_edit_hyperframes(
    *,
    visual_dir: Path,
    audio_path: Path,
    subtitle_entries: Sequence[tuple[float, float, str]],
    output_dir: Path,
    beats: Sequence[ResolvedBeat],
    orientation: Orientation = Orientation.LANDSCAPE,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
) -> Path:
    """Timeline base + edit layers → HyperFrames project → ``output_dir/edited.mp4``."""
    preset = preset_for(orientation)
    project = output_dir / "_hyperframes"
    assets = project / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    base = await build_timeline_base(
        visual_dir=visual_dir, tmp_dir=output_dir / "_edit", ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path, width=preset.width, height=preset.height, fps=preset.fps,
    )
    bounds = tuple(ClipBound(c.start_seconds, c.end_seconds) for c in base.clips)
    canvas = Canvas(width=preset.width, height=preset.height, fps=preset.fps, total=bounds[-1].end)
    layers = build_layers(beats, canvas.total)

    await _encode_base(base.video_path, assets / "base.mp4", preset.fps, ffmpeg_path)
    voice = await asyncio.to_thread(decode_audio, audio_path, ffmpeg_path)
    write_wav(assets / "mix.wav", mix(voice, layers.sfx))
    write_project(project, canvas=canvas, bounds=bounds, beats=beats, layers=layers, srt_entries=subtitle_entries)

    out = output_dir / "edited.mp4"
    await asyncio.to_thread(render_project, project, out)
    logger.info("HyperFrames edit complete: %d overlays, %d sfx -> %s", len(layers.overlays), len(layers.sfx), out)
    return out
