"""Puppet I/O: decode audio, stage the web page, capture frames in headless Chromium, encode an mp4.

Reuses the presenter layer's localhost server and Chromium flags
(``presenter_render``). Frames go straight from the page to ffmpeg's stdin as
JPEG/PNG images, so nothing per-frame touches the disk.
"""

from __future__ import annotations

import base64
import json
import logging
import shutil
import subprocess
import wave
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np

from content_farm.assembly.edit.presenter_render import CHROMIUM_ARGS, LOAD_TIMEOUT_MS, serve
from content_farm.puppet.behavior import Tracks, frame_params

logger = logging.getLogger(__name__)

WEB_SRC = Path(__file__).with_name("web")
WEB_FILES = ("index.html", "puppet.js")
SAMPLE_RATE = 48000


def _ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if path is None:
        raise FileNotFoundError("ffmpeg not found (brew install ffmpeg)")
    return path


def decode_audio(path: Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Mono float32 samples of any audio file ffmpeg can read."""
    if not path.is_file():
        raise FileNotFoundError(f"audio not found: {path}")
    cmd = [_ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-"]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg could not decode {path.name}: {result.stderr.decode()[-300:]}")
    return np.frombuffer(result.stdout, dtype=np.float32)


def join_audio(clips: Sequence[np.ndarray], lead_in: float, gap: float, tail: float,
               sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Clips separated by ``gap`` seconds of silence, with silence before and after."""
    def silence(s: float) -> np.ndarray:
        return np.zeros(int(round(s * sample_rate)), np.float32)

    parts = [silence(lead_in)]
    for k, clip in enumerate(clips):
        parts += [clip] if k == 0 else [silence(gap), clip]
    return np.concatenate(parts + [silence(tail)])


def write_wav(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> Path:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    return path


def write_track(path: Path, tracks: Tracks, fps: int) -> Path:
    """Tracks as JSON for the page's live mode: {fps, n, params: {id: [values]}}."""
    n = len(next(iter(tracks.values())))
    doc = {"fps": fps, "n": n, "params": {k: [round(float(x), 4) for x in v] for k, v in tracks.items()}}
    path.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    return path


def stage_page(stage: Path, bundle_dir: Path) -> Path:
    """Copy the page and the puppet bundle into ``stage`` (bundle under ``stage/bundle``)."""
    stage.mkdir(parents=True, exist_ok=True)
    for name in WEB_FILES:
        shutil.copy2(WEB_SRC / name, stage / name)
    target = stage / "bundle"
    if target.resolve() != bundle_dir.resolve():
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(bundle_dir, target)
    return stage


def _encoder(out: Path, fps: int, audio: Path | None, codec: str) -> subprocess.Popen:
    cmd = [_ffmpeg(), "-v", "error", "-y", "-f", "image2pipe", "-c:v", codec, "-framerate", str(fps), "-i", "-"]
    if audio is not None:
        cmd += ["-i", str(audio), "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart", str(out)]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def _page_url(port: int, size: tuple[int, int], options: Mapping[str, str]) -> str:
    query = "&".join(f"{k}={v}" for k, v in {"width": size[0], "height": size[1], **options}.items())
    return f"http://127.0.0.1:{port}/index.html?{query}"


def render_video(*, stage: Path, tracks: Tracks, fps: int, out: Path, audio: Path | None,
                 size: tuple[int, int] = (1080, 1920), background: str = "%23d9dde3") -> Path:
    """Render every frame of ``tracks`` through the staged page and encode ``out`` (mp4)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("the puppet renderer needs Playwright: pip install -e '.[browser]'") from exc
    n = len(next(iter(tracks.values())))
    encoder = _encoder(out, fps, audio, "mjpeg")
    try:
        with serve(stage) as port, sync_playwright() as pw:
            browser = pw.chromium.launch(args=CHROMIUM_ARGS)
            try:
                page = browser.new_page(viewport={"width": size[0], "height": size[1]})
                page.goto(_page_url(port, size, {"framing": "upper", "bg": background, "format": "jpeg"}))
                page.wait_for_function("window.ready || window.loadError", timeout=LOAD_TIMEOUT_MS)
                error = page.evaluate("window.loadError")
                if error:
                    raise RuntimeError(f"puppet page failed to load: {error}")
                for i in range(n):
                    url = page.evaluate("a => window.renderFrame(a)", {"t": i / fps, "params": frame_params(tracks, i)})
                    encoder.stdin.write(base64.b64decode(url.split(",", 1)[1]))
                    if i and i % (fps * 5) == 0:
                        logger.info("puppet: %d / %d frames", i, n)
            finally:
                browser.close()
    finally:
        encoder.stdin.close()
        code = encoder.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg failed encoding {out} (exit {code})")
    return out
